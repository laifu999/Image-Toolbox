"""Native Windows operations. Import only from a Windows code path."""

import ctypes
import subprocess

from app.utils.paths import PROJECT_ROOT


def set_app_identity():
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ImageToolbox.Desktop")


def show_startup_error(error):
    ctypes.windll.user32.MessageBoxW(None, error, "Image Toolbox 啟動錯誤", 0x10)


def set_title_dark(window_id, enabled):
    dark = ctypes.c_int(int(enabled))
    ctypes.windll.dwmapi.DwmSetWindowAttribute(
        ctypes.c_void_p(window_id), 20, ctypes.byref(dark), ctypes.sizeof(dark)
    )


def create_desktop_shortcut():
    script = PROJECT_ROOT / "scripts" / "create_shortcut.ps1"
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)],
            capture_output=True, text=True, errors="replace", check=False, timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired as error:
        raise OSError(str(error)) from error
    if result.returncode:
        raise OSError(result.stderr.strip() or "無法寫入 Windows 桌面。")
