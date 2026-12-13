"""Explicit user actions for a successfully published animation."""

import os
from pathlib import Path
import sys

from PySide6.QtCore import QProcess, QUrl
from PySide6.QtGui import QDesktopServices


def browser_command(uri):
    if sys.platform == "darwin":
        return "/usr/bin/open", ["-a", "Safari", uri]
    if sys.platform == "win32":
        registered = windows_browser_command(uri)
        if registered:
            return registered
        for key, location in (
            ("PROGRAMFILES", "Google/Chrome/Application/chrome.exe"),
            ("PROGRAMFILES(X86)", "Microsoft/Edge/Application/msedge.exe"),
            ("PROGRAMFILES", "Mozilla Firefox/firefox.exe"),
            ("LOCALAPPDATA", "Google/Chrome/Application/chrome.exe"),
        ):
            root = os.environ.get(key)
            if root:
                path = Path(root) / location
                if path.is_file():
                    return str(path), [uri]
        raise OSError("找不到可開啟本機動圖的瀏覽器。")
    raise OSError("目前平台沒有可用的瀏覽器動作。")


def windows_browser_command(uri):
    """Use the registered web handler without changing the association."""
    import ctypes
    import winreg

    association = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, association) as key:
            prog_id = winreg.QueryValueEx(key, "ProgId")[0]
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog_id + r"\shell\open\command") as key:
            command = os.path.expandvars(winreg.QueryValueEx(key, None)[0])
    except OSError:
        return None
    split = ctypes.windll.shell32.CommandLineToArgvW
    split.argtypes = (ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int))
    split.restype = ctypes.POINTER(ctypes.c_wchar_p)
    free = ctypes.windll.kernel32.LocalFree
    free.argtypes = (ctypes.c_void_p,)
    free.restype = ctypes.c_void_p
    count = ctypes.c_int()
    args = split(command, ctypes.byref(count))
    if not args:
        return None
    try:
        values = [args[i] for i in range(count.value)]
    finally:
        free(args)
    if not values or not Path(values[0]).is_file():
        return None
    parameters = [uri if value.casefold() in ("%1", "%l", "%u") else value
                  for value in values[1:] if value != "%*"]
    if uri not in parameters:
        parameters.append(uri)
    return values[0], parameters


def open_location(folder):
    folder = Path(folder)
    if not folder.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
        raise OSError("無法開啟輸出資料夾。")


def open_result(path, action):
    path = Path(path).resolve()
    if not path.is_file():
        raise OSError("輸出檔案已移除或移動。")
    url = QUrl.fromLocalFile(str(path))
    if action == "file":
        if not QDesktopServices.openUrl(url):
            raise OSError("無法開啟輸出檔案。")
        return
    if action == "browser":
        command, arguments = browser_command(url.toString(QUrl.ComponentFormattingOption.FullyEncoded))
    elif sys.platform == "darwin":
        command, arguments = "/usr/bin/open", ["-R", str(path)]
    elif sys.platform == "win32":
        command, arguments = "explorer.exe", ["/select,", str(path)]
    else:
        open_location(path.parent)
        return
    started, _pid = QProcess.startDetached(command, arguments)
    if not started:
        raise OSError("無法開啟所選的輸出動作。")
