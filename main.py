import ctypes
import sys
import traceback


if __name__ == "__main__":
    try:
        from app.application import run

        exit_code = run()
    except Exception:
        error = traceback.format_exc()
        if sys.stderr:
            print(error, file=sys.stderr)
        elif sys.platform == "win32":
            ctypes.windll.user32.MessageBoxW(None, error, "Image Toolbox 啟動錯誤", 0x10)
        exit_code = 1
    sys.exit(exit_code)
