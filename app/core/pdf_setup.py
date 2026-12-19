"""Transactional management of the two optional local PDF components."""
import csv
import os
from pathlib import Path
import re
import signal
import sys
from uuid import uuid4

from PySide6.QtCore import QFile, QLockFile, QObject, QProcess, QProcessEnvironment, Signal

from app.core import pdf_runtime as runtime
from app.core.pdf_engine import windows_job


def check_root(root):
    if not runtime.WINDOWS_X64:
        raise ValueError("目前的 PDF 引擎安裝清單僅適用於 Windows x64 Python 3.11")
    allowed = (runtime.BASE / ".mineru" / runtime.VERSION, runtime.user_root())
    if root != root.resolve() or root not in allowed:
        raise ValueError("引擎目錄不是預期的本機路徑")


def check_component(path, kind):
    """Reject foreign environments, junctions and untracked files before recycling."""
    if path.resolve() != path or path.is_symlink():
        raise ValueError("無法移除連結目錄")
    if kind == "venv":
        lib = path / "Lib/site-packages"
        if not (path / "pyvenv.cfg").is_file() or not any(lib.glob("mineru-[0-9]*.dist-info")):
            raise ValueError("無法確認為 MinerU 獨立環境，已保留原目錄")
        known = {"pyvenv.cfg", *("Scripts/" + n for n in (
            "activate", "activate.bat", "Activate.ps1", "deactivate.bat", "python.exe", "pythonw.exe"))}
        for record in lib.glob("*.dist-info/RECORD"):
            with record.open(encoding="utf8", newline="") as stream:
                for row in csv.reader(stream):
                    if row:
                        known.add(Path(os.path.normpath("Lib/site-packages/" + row[0])).as_posix())
    else:
        known = set()
        for name, pin in runtime.MODELS.items():
            known.update(name + "/" + f for f in (*pin["files"], "revision.txt", ".mineru_complete", ".gitattributes"))
    def fail(error):
        raise error
    for base, dirs, files in os.walk(path, onerror=fail):
        for item in dirs + files:
            entry = Path(base) / item
            if getattr(entry.lstat(), "st_file_attributes", 0) & 0x400 or entry.is_symlink():
                raise ValueError(f"發現連結，保留目錄：{entry}")
        for filename in files:
            key = (Path(base) / filename).relative_to(path).as_posix()
            if kind == "models" and re.fullmatch(r"\.derived/ocr-rec/ctc-ids-scores-v1-[a-f0-9]{64}\.(json|onnx)", key):
                continue
            if kind == "venv" and "/__pycache__/" in key and key.endswith(".pyc"):
                continue
            if key not in known:
                raise ValueError(f"找到非管理檔案，保留原目錄：{key}")


def recycle(path):
    if path.exists() and not QFile.moveToTrash(str(path))[0]:
        raise OSError(f"無法移到資源回收筒，已保留：{path}")


class PdfSetup(QObject):
    message = Signal(str)
    progress = Signal(int)
    downloaded = Signal(str)
    done = Signal(bool, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.process = None
        self.job = None
        self.lock = None
        self.cancelled = False

    def acquire(self, kind, old):
        check_root(runtime.ROOT)
        try:
            runtime.ROOT.mkdir(parents=True, exist_ok=True)
        except PermissionError as exc:
            raise ValueError(f"無法建立引擎目錄，請檢查寫入權限：{runtime.ROOT}") from exc
        self.lock = QLockFile(str(runtime.ROOT / "management.lock"))
        if not self.lock.tryLock(0):
            if self.lock.error() == QLockFile.LockError.LockFailedError:
                raise ValueError("另一個視窗正在管理引擎")
            raise ValueError(f"引擎目錄無法寫入，請檢查權限：{runtime.ROOT}")
        if runtime.active_path(runtime.ROOT, kind) != old:
            raise ValueError("安裝位置已變更，請重新整理")

    def remove(self, kind, old):
        try:
            self.acquire(kind, old)
            check_component(old, kind)
            recycle(old)
        finally:
            self.lock = None

    def start(self, kind, old, destination):
        self.cancelled = False
        self.kind, self.old, self.destination = kind, old, destination
        self.pending = self.last_error = ""
        try:
            self.acquire(kind, old)
            if destination.parent != runtime.ROOT or not re.fullmatch(kind + "-[0-9a-f]{32}", destination.name):
                raise ValueError("安裝位置無效")
            env = QProcessEnvironment.systemEnvironment()
            for key in env.keys():
                if key.upper().startswith(("PIP_", "PYTHON", "MINERU_", "VIRTUAL_ENV")):
                    env.remove(key)
            env.insert("PIP_CONFIG_FILE", os.devnull)
            env.insert("MINERU_HOME", str(runtime.ROOT))
            env.insert("HF_HUB_OFFLINE", "1")
            if os.name == "nt":
                name, self.job = windows_job()
                env.insert("ITB_PDF_JOB", name)
            destination.mkdir()
        except (ValueError, OSError):
            self.release()
            raise
        proc = self.process = QProcess(self)
        proc.setProcessEnvironment(env)
        proc.setWorkingDirectory(str(runtime.ROOT))
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.readyReadStandardOutput.connect(self.read)
        proc.finished.connect(self.complete)
        proc.errorOccurred.connect(self.error)
        python = Path(sys._base_executable)
        if os.name == "nt":
            python = python.with_name("python.exe")
        proc.start(str(python), ["-I", "-u", "-X", "utf8", runtime.__file__, kind, destination.name])

    def read(self):
        self.pending += bytes(self.process.readAllStandardOutput()).decode("utf8", "replace")
        *lines, self.pending = self.pending.split("\n")
        for line in lines:
            line = line.strip()
            if line.startswith("BYTES ") and line[6:].isdigit():
                self.progress.emit(int(line[6:]) * 100 // runtime.MODEL_BYTES)
            elif line.startswith("READY "):
                self.downloaded.emit(line[6:])
            elif line.startswith(("下載中", "建立獨立", "Collecting ", "Installing collected")):
                self.message.emit(line[:90])
            elif line and "CalledProcessError" not in line:
                if line.startswith("ERROR:") or not self.last_error.startswith("ERROR:"):
                    self.last_error = line[:220]

    def error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.last_error = self.process.errorString()
            self.complete(-1, QProcess.ExitStatus.CrashExit)

    def cancel(self):
        if not self.process or self.cancelled:
            return
        self.cancelled = True
        if self.job:
            self.job()
            self.job = None
        elif self.process.processId() > 0:
            try:
                os.killpg(self.process.processId(), signal.SIGKILL)
            except ProcessLookupError:
                self.process.kill()

    def release(self):
        if self.job:
            self.job()
            self.job = None
        self.lock = None

    def complete(self, code, status):
        self.read()
        self.process.deleteLater()
        self.process = None
        installed = False
        try:
            if self.cancelled:
                message = "已取消，原有安裝未變更。"
            elif code or status != QProcess.ExitStatus.NormalExit:
                message = "安裝失敗，請檢查網路或磁碟空間後重試。\n" + (self.last_error or f"代碼 {code}")
            else:
                self.activate()
                installed = True
                message = "已完成安裝。"
                if self.old.exists():
                    check_component(self.old, self.kind)
                    recycle(self.old)
        except (OSError, ValueError) as exc:
            message = ("已啟用新版本，舊目錄保留。 " if installed else "安裝失敗，可重試。 ") + str(exc)
        finally:
            if not installed:
                try:
                    recycle(self.destination)
                except OSError as exc:
                    message += "\n" + str(exc)
            self.release()
        self.done.emit(installed, message)

    def activate(self):
        folder = self.destination
        if self.kind == "venv":
            checks = [runtime.engine_status(folder)]
        else:
            checks = [runtime.model_status(folder / key, pin) for key, pin in runtime.MODELS.items()]
        for ok, message in checks:
            if not ok:
                raise ValueError(message)
        pointer = runtime.ROOT / ("active-" + self.kind)
        temp = pointer.with_suffix("." + uuid4().hex)
        temp.write_text(folder.name, encoding="ascii")
        temp.replace(pointer)
