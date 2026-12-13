import argparse
from dataclasses import dataclass
from pathlib import Path

PAGES = ("convert", "compress", "resize", "rename", "info", "settings")
QUICK_FORMATS = ("PNG", "JPG", "WebP")


@dataclass(frozen=True)
class LaunchRequest:
    page: str = ""
    quick: str = ""
    paths: tuple[str, ...] = ()

    @classmethod
    def from_message(cls, data):
        page, quick, paths = data["page"], data["quick"], data["paths"]
        if page not in ("", *PAGES) or quick not in ("", *QUICK_FORMATS):
            raise ValueError("未知的啟動方式。")
        if not isinstance(paths, (list, tuple)) or any(not isinstance(path, str) or not path or "\x00" in path for path in paths):
            raise ValueError("檔案參數無效。")
        if quick and (page not in ("", "convert") or not paths):
            raise ValueError("快速轉換需要至少一個檔案，且只能使用格式轉換功能。")
        if page == "settings" and paths:
            raise ValueError("設定頁面無法匯入檔案。")
        absolute = tuple(str(Path(path).absolute()) for path in paths)
        return cls(page, quick, absolute)


def parse_launch(arguments):
    parser = argparse.ArgumentParser(prog="Image Toolbox", add_help=False, exit_on_error=False)
    parser.add_argument("--page", choices=PAGES, default="")
    parser.add_argument("--quick", choices=QUICK_FORMATS, default="")
    parser.add_argument("--shell-single", action="store_true")
    parser.add_argument("paths", nargs="*")
    try:
        parsed, unknown = parser.parse_known_args(arguments)
    except argparse.ArgumentError as error:
        raise ValueError("啟動參數無效。") from error
    if unknown:
        raise ValueError("啟動參數無效。")
    if parsed.shell_single and len(parsed.paths) != 1:
        raise ValueError("檔案總管右鍵入口一次只接受一個檔案。")
    return LaunchRequest.from_message(vars(parsed))
