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
            from app.integration.windows import show_startup_error

            show_startup_error(error)
        exit_code = 1
    sys.exit(exit_code)
