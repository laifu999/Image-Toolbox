import os
from pathlib import Path
import subprocess
import sys


def test_image_launch_and_conversion_without_video_dependencies(tmp_path):
    command = r"""
import importlib.abc
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading

class BlockMedia(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, *args):
        if fullname.split(".")[0] in {"av", "numpy"}:
            raise AssertionError("Attempted to import optional decoder: " + fullname)

sys.meta_path.insert(0, BlockMedia())
qt_platform = os.environ["QT_QPA_PLATFORM"]
assert qt_platform == "offscreen"
root = Path(sys.argv[1])
sys.argv = ["main.py"]
from PIL import Image
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from app import application
from app.config.settings import Settings
from app.animation.controller import MediaBackend

real_popen = subprocess.Popen
def guarded_popen(args, *extra, **options):
    if "ffmpeg" in str(args).lower() or "ffprobe" in str(args).lower():
        raise AssertionError("Media subprocess started")
    return real_popen(args, *extra, **options)
subprocess.Popen = guarded_popen

def no_index(*args, **options):
    raise AssertionError("SQLite index opened")
sqlite3.connect = no_index
original_start = threading.Thread.start
def guarded_start(thread):
    if thread.name.startswith("ImageToolbox"):
        raise AssertionError("Animation worker started")
    return original_start(thread)
threading.Thread.start = guarded_start

with MediaBackend(tool_dir=root / "missing-tools", temp_dir=root, log_path=root / "no.log") as service:
    assert service.session is None
assert not (root / "no.log").exists()
source = root / "image.png"
with Image.new("RGB", (20, 30), "blue") as image:
    image.save(source)
original_window = application.MainWindow
application.Settings = lambda: Settings(root / "settings.ini")
def make_window(settings):
    window = original_window(settings)
    def start():
        page = window.pages["convert"]
        assert QApplication.platformName() == "offscreen"
        assert page.files.import_files([source]) == 1
        page.parameters.set_values({"format": "JPG"})
        page.start()
        def finished():
            if page.batch is not None:
                QTimer.singleShot(10, finished)
                return
            assert page.tallies["success"] == 1
            assert "av" not in sys.modules and "numpy" not in sys.modules
            window.close()
        QTimer.singleShot(10, finished)
    QTimer.singleShot(0, start)
    return window
application.MainWindow = make_window
raise SystemExit(application.run())
"""
    env = os.environ.copy()
    env.update(QT_QPA_PLATFORM="offscreen", PYTHONDONTWRITEBYTECODE="1", TMP=str(tmp_path), TEMP=str(tmp_path))
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run([sys.executable, "-B", "-c", command, str(tmp_path)],
                            cwd=root, env=env, capture_output=True, text=True, timeout=35,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "image.jpg").is_file()
