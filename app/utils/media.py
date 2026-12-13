import os
import stat
from pathlib import Path


def collect_files(inputs, allowed):
    """Expand folders recursively. Do not traverse linked subdirectories."""
    for source in map(Path, inputs):
        try:
            directory = source.is_dir()
        except OSError:
            directory = False  # The caller can account for this inaccessible input.
        if directory:
            for folder, subfolders, files in os.walk(source):
                subfolders[:] = sorted(
                    (name for name in subfolders if not is_link(Path(folder) / name)),
                    key=str.casefold,
                )
                for name in sorted(files, key=str.casefold):
                    path = Path(folder) / name
                    if path.suffix.lower() in allowed:
                        yield path
        else:
            yield source


def is_link(path):
    try:
        info = path.lstat()
    except OSError:
        return True
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def file_size(size):
    if size >= 1024 * 1024:
        return f"{size / 1024**2:,.1f} MB"
    if size >= 1024:
        return f"{size / 1024:,.1f} KB"
    return f"{size:,} B"


def resolution(size):
    return f"{size.width()} × {size.height()}" if size.isValid() else "—"
