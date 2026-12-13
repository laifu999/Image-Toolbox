"""Publish a completed file without ever replacing another directory entry."""

import os
from itertools import count
from pathlib import Path
from tempfile import mkstemp


def save_unique(folder, stem, suffix, write, check_cancelled):
    return save_new(folder, lambda index: (stem if index == 0 else f"{stem}_{index}") + suffix,
                    write, check_cancelled, number_on_conflict=True)


def save_exact(path, write, check_cancelled):
    return save_new(path.parent, lambda _: path.name, write, check_cancelled)


def save_new(folder, filename, write, check_cancelled, number_on_conflict=False):
    folder = Path(folder)
    fd, partial = mkstemp(dir=folder, prefix=".image-toolbox-", suffix=".partial")
    temporary = Path(partial)
    try:
        with os.fdopen(fd, "w+b") as stream:
            details = write(stream)
        size = temporary.stat().st_size
        for sequence in count():
            candidate = folder / filename(sequence)
            check_cancelled()
            try:
                publish_new(temporary, candidate)
            except FileExistsError:
                if not number_on_conflict:
                    raise
                continue
            return candidate, size, details
    finally:
        temporary.unlink(missing_ok=True)


def publish_new(source, destination):
    if os.name == "nt":
        source.rename(destination)
    else:
        os.link(source, destination)


def move_new(source, destination):
    publish_new(source, destination)
    if os.name != "nt":
        try:
            source.unlink()
        except OSError:
            destination.unlink()
            raise
