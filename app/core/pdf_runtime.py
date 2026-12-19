"""Pinned local resources. Also runs as a standalone installer under isolated Python."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import sysconfig
from tempfile import NamedTemporaryFile
import urllib.request

VERSION = "4.4.6"
BASE = Path(__file__).resolve().parents[2]
WINDOWS_X64 = (sys.platform == "win32" and sysconfig.get_platform() == "win-amd64"
               and sys.version_info[:2] == (3, 11) and not getattr(sys, "frozen", False))


def user_root():
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    else:
        local = Path.home() / "Library/Application Support"
    return local / "Image Toolbox" / "MinerU" / VERSION


def select_root(base, user):
    # Keep a working legacy installation in place. A venv cannot safely be relocated.
    legacy = base / ".mineru" / VERSION
    if sys.platform == "win32" and not getattr(sys, "frozen", False):
        try:
            if legacy.resolve() == legacy and any((legacy / item).exists() for item in
                                                   ("venv", "models", "active-venv", "active-models")):
                with NamedTemporaryFile(dir=legacy, prefix=".write-check-"):
                    return legacy
        except OSError:
            pass
    return user


ROOT = select_root(BASE, user_root())
LOCK = BASE / "docs" / "mineru-win-py311.lock"
MODELS = json.loads(Path(__file__).with_name("pdf_models.json").read_bytes())
WORKER = BASE / "app/workers/pdf_worker.py"
MODEL_BYTES = sum(sum(pin["files"].values()) for pin in MODELS.values())


def active_path(root, kind):
    # Existing installations use venv/ and models/. Never move a new Python venv.
    pointer = root / ("active-" + kind)
    if pointer.is_file():
        name = pointer.read_text("ascii").strip()
        if not re.fullmatch(kind + "-[a-f0-9]{32}", name):
            raise ValueError("引擎路徑紀錄無效")
        return root / name
    return root / kind


def python_path(folder):
    return folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def engine_status(folder):
    if not WINDOWS_X64:
        return False, "此平台尚無已驗證的引擎安裝清單"
    if not folder.exists():
        return False, "未安裝"
    if not python_path(folder).is_file() or not (folder / "pyvenv.cfg").is_file():
        return False, "錯誤，Python 環境不完整"
    lib = folder / "Lib" / "site-packages" if os.name == "nt" else next(
        (folder / "lib").glob("python*/site-packages"), folder / "lib")
    installed = {path.name[:-10].lower().replace("_", "-") for path in lib.glob("*.dist-info")
                 if (path / "METADATA").is_file()}
    versions = [key[7:] for key in installed if re.fullmatch(r"mineru-\d.*", key)]
    if not versions:
        return False, "錯誤，找不到 MinerU"
    if versions != [VERSION]:
        return False, "版本不符，已安裝 " + ", ".join(versions)
    for line in LOCK.read_text("utf8").splitlines():
        pin = line.split()[0].lower().replace("_", "-").replace("==", "-")
        if pin not in installed:
            return False, f"{VERSION} · 依賴缺少或版本不符：{pin}"
    if not (lib / "mineru/parser/__init__.py").is_file():
        return False, f"{VERSION} · 缺少解析程式"
    return True, f"{VERSION} · 已安裝"


def model_status(folder, pin):
    if not folder.exists():
        return False, "未下載"
    try:
        if (folder / "revision.txt").read_text("ascii").strip() != pin["revision"]:
            return False, "錯誤，版本不符"
        if json.loads((folder / ".mineru_complete").read_bytes()) != {"version": 1, "files": pin["files"]}:
            return False, "錯誤，模型清單不符"
        for name, size in pin["files"].items():
            path = folder / name
            if not path.is_file() or path.stat().st_size != size:
                return False, f"錯誤，缺少或損壞：{path.name}"
        return True, "已就緒"
    except (OSError, ValueError):
        return False, "錯誤，模型清單不完整"


def install_engine(folder):
    if not WINDOWS_X64:
        raise RuntimeError("此安裝清單需要 Windows x64 與 Python 3.11")
    print("建立獨立 Python 環境…")
    import venv
    venv.EnvBuilder(with_pip=True).create(folder)
    python = str(python_path(folder))
    pip = [python, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check"]
    subprocess.run([*pip, "install", "--no-input", "--index-url", "https://pypi.org/simple",
                    "--no-cache-dir", "--retries", "1", "--timeout", "60", "--no-deps",
                    "--require-hashes", "-r", str(LOCK)], check=True)
    subprocess.run([*pip, "check"], check=True)
    subprocess.run([python, "-I", "-c", "import mineru.parser, pypdfium2, onnxruntime, PIL.Image"], check=True)
    ready, message = engine_status(folder)
    if not ready:
        raise RuntimeError(message)


def install_models(folder):
    received = 0
    for name, pin in MODELS.items():
        directory = folder / name
        for key, size in pin["files"].items():
            target = directory / key
            target.parent.mkdir(parents=True, exist_ok=True)
            url = f"https://huggingface.co/{pin['repo']}/resolve/{pin['revision']}/{key}"
            digest = hashlib.sha256()
            print(f"下載中 · {name} · {target.name}")
            with urllib.request.urlopen(url, timeout=90) as response, target.open("xb") as stream:
                while chunk := response.read(1024 * 1024):
                    if stream.tell() + len(chunk) > size:
                        raise ValueError(f"模型大小不符：{key}")
                    stream.write(chunk)
                    digest.update(chunk)
                    received += len(chunk)
                    print(f"BYTES {received}")
            if target.stat().st_size != size or digest.hexdigest() != pin["sha256"][key]:
                raise ValueError(f"模型校驗失敗：{key}")
        (directory / "revision.txt").write_text(pin["revision"], "ascii")
        (directory / ".mineru_complete").write_text(json.dumps({"version": 1, "files": pin["files"]}), "utf8")
        print(f"READY {name}")


if __name__ == "__main__":
    import runpy

    runpy.run_path(str(WORKER))["isolate_process_tree"]()
    kind, name = sys.argv[1:]
    if kind not in ("venv", "models") or not re.fullmatch(kind + "-[a-f0-9]{32}", name):
        sys.exit("無效的安裝位置")
    destination = ROOT / name
    if destination.resolve() != destination or not destination.is_dir() or any(destination.iterdir()):
        sys.exit("安裝目錄無效或已被使用")
    try:
        (install_engine if kind == "venv" else install_models)(destination)
    except subprocess.CalledProcessError as exc:
        sys.exit(f"安裝或檢查失敗，代碼 {exc.returncode}")
    except (OSError, ValueError, RuntimeError) as exc:
        sys.exit(str(exc))
