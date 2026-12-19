"""Process boundary for the optional local PDF engine."""
import json
import os
import re
import signal
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal

from app.core.pdf_runtime import MODELS, ROOT, WORKER, active_path, engine_status, model_status, python_path


def io_path(path, reserve=0):
    """Use absolute extended paths for Windows file I/O, including UNC shares."""
    path = Path(path)
    if os.name != "nt":
        return path
    text = os.path.abspath(path)
    if not text.startswith(("\\\\?\\", "\\\\.\\")) and len(text.encode("utf-16-le")) // 2 + reserve >= 248:
        text = "\\\\?\\UNC\\" + text[2:] if text.startswith("\\\\") else "\\\\?\\" + text
    return Path(text)


def output_stem(source):
    # Reserve room for the file extension and the conflict suffix in one NTFS component.
    name = source.stem
    if os.name == "nt":
        name = name.encode("utf-16-le")[:490].decode("utf-16-le", "ignore").rstrip(" .")
    return name if name not in ("", ".", "..") else "PDF"


def windows_job():
    """The UI keeps the only persistent handle, even with a venv launcher."""
    import ctypes
    from ctypes import wintypes as wt
    from uuid import uuid4

    class Limits(ctypes.Structure):
        _fields_ = [
            ("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
            ("flags", wt.DWORD), ("min_ws", ctypes.c_size_t), ("max_ws", ctypes.c_size_t),
            ("active", wt.DWORD), ("affinity", ctypes.c_size_t), ("priority", wt.DWORD),
            ("scheduling", wt.DWORD), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wt.LPCWSTR]
    kernel.CreateJobObjectW.restype = wt.HANDLE
    kernel.SetInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    name = "ImageToolbox-PDF-" + uuid4().hex
    handle = kernel.CreateJobObjectW(None, name)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    limits = Limits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not kernel.SetInformationJobObject(handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
        error = ctypes.WinError(ctypes.get_last_error())
        kernel.CloseHandle(handle)
        raise error
    return name, lambda: kernel.CloseHandle(handle)


@dataclass(frozen=True)
class PdfOptions:
    tier: str = "standard"
    format: str = "md"
    pages: str = ""
    images: bool = True
    ocr: bool = False
    device: str = "auto"
    image_format: str = "PNG"

    def __post_init__(self):
        if self.image_format not in ("PNG", "JPEG", "WebP"):
            raise ValueError("不支援此圖片輸出格式")
        if self.tier not in ("standard", "flash", "basic", "advanced"):
            raise ValueError("不支援此解析品質")
        if self.format not in ("md", "zip", "json") or self.device not in ("auto", "gpu", "cpu"):
            raise ValueError("不支援此輸出格式或運算裝置")
        if self.pages:
            if not re.fullmatch(r"[1-9][0-9]{0,8}(-[1-9][0-9]{0,8})?", self.pages):
                raise ValueError("請輸入從 1 起算的單頁或連續頁碼，例如 2 或 1-5")
            first, _, last = self.pages.partition("-")
            if last and int(first) > int(last):
                raise ValueError("結束頁碼不可小於起始頁碼")


@dataclass(frozen=True)
class PdfResult:
    output: Path
    log: str


class PdfEngine(QObject):
    finished = Signal(object, str, str)

    def __init__(self, parent=None, root=ROOT):
        super().__init__(parent)
        self.root = Path(root).absolute()
        self.last_device = ""
        self.process = None
        self.temp = None
        self.close_job = None

    @property
    def python(self):
        return python_path(active_path(self.root, "venv"))

    def status(self):
        env = active_path(self.root, "venv")
        models = active_path(self.root, "models")
        return {"venv": engine_status(env), **{
            name: model_status(models / name, pin) for name, pin in MODELS.items()
        }}

    def ready(self):
        try:
            return all(ok for ok, _ in self.status().values())
        except (OSError, ValueError):
            return False

    def worker(self, operation, source, *args):
        process = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        for key in env.keys():
            if key.upper().startswith(("MINERU_", "PYTHON", "VIRTUAL_ENV")):
                env.remove(key)
        for key, value in {
            "MINERU_HOME": self.root, "MINERU_CONFIG": WORKER.with_name("pdf_local.yaml"),
            "MINERU_MODEL_BASE_DIR": active_path(self.root, "models"),
            "MINERU_MODEL_SOURCE": "local", "MINERU_TELEMETRY_DISABLED": "1",
            "HF_HOME": self.root / "cache/hf", "HF_HUB_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
        }.items():
            env.insert(key, str(value))
        process.setProcessEnvironment(env)
        process.setWorkingDirectory(str(self.root))
        process.setProgram(str(self.python))
        source_arg = source if operation == "device" else io_path(source)
        process.setArguments(["-I", "-X", "utf8", "-u", str(WORKER), operation, str(source_arg), *args])
        return process

    def start(self, source, folder, options):
        if self.process is not None:
            raise RuntimeError("正在處理其他檔案")
        if not self.ready():
            raise RuntimeError("本機引擎或模型未就緒")
        self.options = options
        self.cancelled = False
        self.log = b""
        self.pages = None
        self.name = output_stem(source)
        reserve = max(120, len(self.name.encode("utf-16-le")) // 2 + 90)
        self.temp = TemporaryDirectory(prefix=".image-toolbox-pdf-", dir=io_path(folder, reserve),
                                       ignore_cleanup_errors=True)
        work = Path(self.temp.name)
        config = work / "local.yaml"
        try:
            (work / "output").mkdir()
            config.write_bytes(WORKER.with_name("pdf_local.yaml").read_bytes())
            if os.name == "nt":
                job_name, self.close_job = windows_job()
        except OSError:
            self.temp.cleanup()
            raise
        settings = asdict(options) | {"output_name": self.name}
        process = self.process = self.worker("parse", source, str(work / "output"), json.dumps(settings))
        env = process.processEnvironment()
        if os.name == "nt":
            env.insert("ITB_PDF_JOB", job_name)
        env.insert("MINERU_CONFIG", str(config))
        env.insert("MINERU_MODEL_ONNX_DEVICE", options.device)
        process.setProcessEnvironment(env)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(self.read_log)
        process.errorOccurred.connect(self.error)
        process.finished.connect(self.complete)
        process.start()

    def read_log(self):
        data = self.log + bytes(self.process.readAllStandardOutput())
        if not self.pages and (match := re.search(rb"^PDF_PAGES=(\d+)\r?\n", data, re.M)):
            self.pages = int(match[1])
        if match := re.search(rb"^ITB_DEVICE=(.+?)\r?\n", data, re.M):
            self.last_device = match[1].decode("utf8", "replace")
        self.log = data[-16384:]

    def error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.log = self.process.errorString().encode()
            self.complete(-1, QProcess.ExitStatus.CrashExit)

    def release_job(self):
        if self.close_job:
            self.close_job()
            self.close_job = None

    def cancel(self):
        if self.process is not None:
            self.cancelled = True
            if os.name == "nt":
                self.release_job()
                # Wait for the launcher to reap the interpreter before cleanup.
                return
            if self.process.processId() > 0:
                try:
                    os.killpg(self.process.processId(), signal.SIGKILL)
                except ProcessLookupError:
                    pass
            self.process.kill()

    def publish(self, log):
        stage = Path(self.temp.name) / "output"
        name = self.name
        output = stage / (name + "." + self.options.format)
        if not output.stat().st_size:
            raise ValueError("輸出不完整")
        for index in range(1, 10001):
            target = stage.parent.parent / (name if index == 1 else f"{name} ({index})")
            if target.exists() or target.is_symlink():
                continue
            try:
                stage.rename(target)
            except FileExistsError:
                continue
            return PdfResult(target / output.name, log)
        raise ValueError("無法建立新的輸出資料夾")

    def complete(self, code, status):
        self.read_log()
        details = self.log.decode("utf-8", "replace").strip()
        result = None
        if self.cancelled:
            state = "已取消"
        elif code or status != QProcess.ExitStatus.NormalExit:
            state = "失敗"
            details = details or f"解析引擎結束，代碼 {code}"
        else:
            try:
                result = self.publish(details)
                state = "已完成"
            except (OSError, ValueError) as exc:
                state, details = "失敗", str(exc)
        self.release_job()
        self.process.deleteLater()
        self.process = None
        self.cleanup(result, state, details)

    def cleanup(self, result, state, details, attempt=0):
        # Windows may release locked files shortly after process exit.
        self.temp.cleanup()
        if Path(self.temp.name).exists():
            if attempt < 4:
                QTimer.singleShot(100 * (attempt + 1), lambda: self.cleanup(result, state, details, attempt + 1))
                return
            details += f"\n暫存資料夾仍在使用中：{self.temp.name}"
        self.temp = None
        self.finished.emit(result, state, details)


class PdfBatch(QObject):
    updated = Signal(object)
    progress = Signal(int, int, int, int)
    finished = Signal()

    def __init__(self, engine):
        super().__init__(engine)
        self.engine = engine
        self.engine.finished.connect(self.complete)
        self.pending = deque()
        self.current = None
        self.active = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.advance)

    def start(self, entries, folder, options):
        if self.active or not entries:
            return
        self.active = True
        self.folder = folder
        self.options = options
        self.total = len(entries)
        self.success = self.failed = self.skipped = 0
        self.pending.extend(entries)
        for entry in entries:
            entry.status, entry.result, entry.reason = "待處理", None, ""
            self.updated.emit(entry)
        self.report()
        self.timer.start(0)

    def advance(self):
        if not self.pending:
            self.active = False
            self.finished.emit()
            return
        entry = self.current = self.pending.popleft()
        entry.status = "處理中"
        self.updated.emit(entry)
        self.engine.pages = None
        try:
            folder = io_path(self.folder or entry.path.parent).resolve()
            try:
                with io_path(entry.path).open("rb"):
                    pass
            except PermissionError as exc:
                raise ValueError("沒有讀取來源 PDF 的權限，請確認檔案權限或占用狀態。") from exc
            except FileNotFoundError as exc:
                raise ValueError("找不到來源 PDF，請重新加入檔案。") from exc
            folder.mkdir(parents=True, exist_ok=True)
            self.engine.start(entry.path, folder, self.options)
        except PermissionError:
            self.complete(None, "失敗", "無法寫入輸出位置，請選擇有寫入權限的資料夾。")
        except OSError as exc:
            message = "路徑過長，請縮短檔名或選擇較短的輸出路徑。" if getattr(exc, "winerror", None) == 206 else str(exc)
            self.complete(None, "失敗", message)
        except (RuntimeError, ValueError) as exc:
            self.complete(None, "失敗", str(exc))

    def complete(self, result, state, details):
        entry, self.current = self.current, None
        entry.result, entry.status, entry.reason = result, state, details
        if self.engine.pages:
            entry.pages = self.engine.pages
        if result:
            self.success += 1
        elif state == "失敗":
            self.failed += 1
        else:
            self.skipped += 1
        self.updated.emit(entry)
        self.report()
        self.timer.start(0)

    def report(self):
        self.progress.emit(self.success, self.failed, self.skipped, self.total)

    def cancel(self):
        if not self.active:
            return
        while self.pending:
            entry = self.pending.popleft()
            entry.status = "略過"
            entry.reason = "已取消等待中的工作"
            self.skipped += 1
            self.updated.emit(entry)
        self.report()
        self.engine.cancel()
