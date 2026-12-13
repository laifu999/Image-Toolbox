"""Validate a naming plan and execute it without replacing existing files."""

import hashlib
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from tempfile import mkdtemp
from unicodedata import normalize

from app.core.errors import ConversionCancelled, ProcessingFailure
from app.core.paths import move_new, save_exact

INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED = re.compile(r"(?i)(con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[1-9¹²³])")
TOKENS = re.compile(r"\{(name|date|number)\}")


@dataclass(frozen=True)
class RenameRules:
    prefix: str = ""
    suffix: str = ""
    template: str = ""
    find: str = ""
    replace: str = ""
    remove: str = ""
    date_prefix: bool = False
    sequence: bool = False
    start: int = 1
    step: int = 1
    digits: int = 3
    extension_case: str = "keep"

    @property
    def needs_date(self):
        return self.date_prefix or "{date}" in self.template

    def name_for(self, path, row, captured=None):
        name = path.stem
        if self.find:
            name = name.replace(self.find, self.replace)
        if self.remove:
            name = name.replace(self.remove, "")
        date = captured.strftime("%Y%m%d_%H%M%S") if captured else ""
        if self.needs_date and not date:
            raise ProcessingFailure("來源沒有可用的 EXIF 拍攝日期。")
        number = f"{self.start + row * self.step:0{self.digits}d}"
        values = {"name": name, "date": date, "number": number}
        stem = TOKENS.sub(lambda token: values[token[1]], self.template) if self.template else name
        if not stem.strip():
            raise ProcessingFailure("新檔名不能是空白。")
        if self.date_prefix and "{date}" not in self.template:
            stem = f"{date}_{stem}"
        stem = f"{self.prefix}{stem}{self.suffix}"
        if self.sequence and "{number}" not in self.template:
            stem += number
        suffix = path.suffix
        suffix = {"upper": suffix.upper, "lower": suffix.lower}.get(self.extension_case, lambda: suffix)()
        validate_name(stem, suffix)
        return stem + suffix


def validate_name(stem, suffix):
    name = stem + suffix
    if not stem or stem.endswith((" ", ".")) or INVALID.search(name):
        raise ProcessingFailure("新檔名包含 Windows 不允許的字元或結尾。")
    if RESERVED.fullmatch(name.split(".", 1)[0].rstrip()):
        raise ProcessingFailure("新檔名是 Windows 保留名稱。")
    try:
        length = len(name.encode("utf-16-le")) // 2
    except UnicodeError:
        length = 256
    if length > 255:
        raise ProcessingFailure("新檔名超過可攜式檔名長度限制。")


@dataclass(frozen=True)
class RenameItem:
    source: Path
    target: Path


@dataclass(frozen=True)
class UndoItem:
    source: Path
    target: Path
    signature: tuple
    digest: bytes | None = None


@dataclass(frozen=True)
class RenameJournal:
    copied: bool
    items: tuple[UndoItem, ...]


@dataclass(frozen=True)
class RenameOutcome:
    status: str
    message: str
    journal: RenameJournal | None = None


def path_key(path, directory_entries):
    parent = path.parent.resolve()
    if sys.platform != "darwin":
        return os.path.normcase(str(parent / path.name))

    # APFS can be case-sensitive or case-insensitive. Keep distinct entries,
    # but resolve existing aliases to the actual directory entry.
    directory = parent.stat()
    directory_id = directory.st_dev, directory.st_ino
    name = normalize("NFC", path.name)
    if directory_id not in directory_entries:
        names = {}
        with os.scandir(parent) as entries:
            for entry in entries:
                normalized = normalize("NFC", entry.name)
                names.setdefault(normalized.casefold(), []).append((normalized, entry.inode()))
        directory_entries[directory_id] = names
    candidates = directory_entries[directory_id].get(name.casefold(), ())
    if not any(candidate == name for candidate, _ in candidates):
        try:
            inode = path.lstat().st_ino
        except FileNotFoundError:
            pass
        else:
            matches = [candidate for candidate, number in candidates if number == inode]
            if len(matches) == 1:
                name = matches[0]
    return directory_id, name


def signature(path):
    if path.is_symlink() or not path.is_file():
        raise ProcessingFailure(f"檔案已不存在或已被替換：{path.name}")
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def validate_plan(items, copied):
    directory_entries = {}
    sources = {path_key(item.source, directory_entries) for item in items}
    if len(sources) != len(items):
        raise ProcessingFailure("來源清單包含重複檔案。")
    targets = set()
    for item in items:
        validate_name(item.target.stem, item.target.suffix)
        if item.source.suffix.casefold() != item.target.suffix.casefold():
            raise ProcessingFailure("只能調整副檔名的大小寫。")
        if not item.target.parent.is_dir():
            raise ProcessingFailure(f"目的資料夾不存在：{item.target.parent}")
        key = path_key(item.target, directory_entries)
        if key in targets:
            raise ProcessingFailure(f"多個項目使用同一個新檔名：{item.target.name}")
        targets.add(key)
        if (item.target.exists() or item.target.is_symlink()) and (copied or key not in sources):
            raise ProcessingFailure(f"目的檔名已存在：{item.target.name}")
    return {item.source: signature(item.source) for item in items}


def check_stable(path, expected):
    if signature(path) != expected:
        raise ProcessingFailure(f"檔案已變更，已保留目前檔案：{path.name}")


def run_rename(items, copied, cancelled=lambda: False, progress=lambda done, total: None):
    items = tuple(items)
    try:
        check_cancelled(cancelled)
        if not copied:
            items = tuple(item for item in items if str(item.source) != str(item.target))
        if not items:
            return RenameOutcome("skipped", "清單中沒有需要更改的檔名。")
        fingerprints = validate_plan(items, copied)
    except (ProcessingFailure, OSError, ConversionCancelled) as error:
        return transaction_error(error, ())
    if copied:
        return copy_items(items, fingerprints, cancelled, progress)
    outcome = move_items(items, fingerprints, cancelled, progress)
    if outcome.status != "success":
        return outcome
    moved = tuple(UndoItem(item.source, item.target, fingerprints[item.source]) for item in items)
    return RenameOutcome("success", f"已重新命名 {len(moved)} 個檔案。", RenameJournal(False, moved))


def check_cancelled(cancelled):
    if cancelled():
        raise ConversionCancelled()


def transfer(source, target, cancelled):
    digest = hashlib.sha256()
    while block := source.read(1024 * 1024):
        check_cancelled(cancelled)
        digest.update(block)
        if target is not None:
            target.write(block)
    return digest.digest()


def copy_items(items, fingerprints, cancelled, progress):
    completed = []
    try:
        for index, item in enumerate(items, 1):
            check_cancelled(cancelled)

            def write(stream):
                with item.source.open("rb") as source:
                    result = transfer(source, stream, cancelled)
                check_stable(item.source, fingerprints[item.source])
                return result

            result, _, digest = save_exact(item.target, write, lambda: check_cancelled(cancelled))
            completed.append(UndoItem(item.source, result, signature(result), digest))
            progress(index, len(items))
    except (OSError, ProcessingFailure, ConversionCancelled) as error:
        leftovers = delete_copies(completed)
        return transaction_error(error, leftovers)
    return RenameOutcome("success", f"已複製並重新命名 {len(completed)} 個檔案。",
                         RenameJournal(True, tuple(completed)))


def stage_folders(items, directories):
    staged = []
    for index, item in enumerate(items):
        parent = item.source.parent
        if parent not in directories:
            directories[parent] = Path(mkdtemp(prefix=".image-toolbox-rename-", dir=parent))
        staged.append(directories[parent] / str(index))
    return staged


def move_items(items, fingerprints, cancelled, progress):
    directories = {}
    positions = [item.source for item in items]
    staged = []
    try:
        staged = stage_folders(items, directories)
        for index, item in enumerate(items):
            check_cancelled(cancelled)
            check_stable(item.source, fingerprints[item.source])
            move_new(item.source, staged[index])
            positions[index] = staged[index]
            progress(index + 1, 2 * len(items))
        for index, item in enumerate(items):
            check_cancelled(cancelled)
            move_new(staged[index], item.target)
            positions[index] = item.target
            progress(len(items) + index + 1, 2 * len(items))
    except (OSError, ProcessingFailure, ConversionCancelled) as error:
        leftovers = rollback_moves(items, positions, staged, fingerprints) if staged else ()
        return transaction_error(error, leftovers)
    finally:
        remove_empty_dirs(directories)
    return RenameOutcome("success", "")


def rollback_moves(items, positions, staged, fingerprints):
    # Free target names first, including targets that were other items' source names.
    for index in reversed(range(len(items))):
        item = items[index]
        if positions[index] is item.target:
            try:
                check_stable(item.target, fingerprints[item.source])
                move_new(item.target, staged[index])
                positions[index] = staged[index]
            except (OSError, ProcessingFailure):
                pass
    for index in reversed(range(len(items))):
        if positions[index] is staged[index]:
            try:
                item = items[index]
                check_stable(staged[index], fingerprints[item.source])
                move_new(staged[index], item.source)
                positions[index] = item.source
            except (OSError, ProcessingFailure):
                pass
    return tuple(str(path) for path, item in zip(positions, items) if path is not item.source)


def remove_empty_dirs(directories):
    for directory in directories.values():
        try:
            directory.rmdir()
        except OSError:
            pass


def transaction_error(error, leftovers):
    if isinstance(error, ConversionCancelled):
        message = "操作已取消。"
    elif isinstance(error, ProcessingFailure):
        message = f"{error}"
    elif isinstance(error, FileExistsError):
        message = "目的檔名已存在。"
    else:
        message = f"檔案操作失敗，請檢查權限、檔案占用或磁碟空間（{getattr(error, 'winerror', None) or error.errno or '—'}）。"
    if leftovers:
        return RenameOutcome("failed", message + "\n無法自動回復以下位置，已保留檔案：\n" + "\n".join(leftovers))
    return RenameOutcome("skipped" if isinstance(error, ConversionCancelled) else "failed",
                         message + " 本批次未留下已改名檔案。")


def verify_copy(item, path, cancelled):
    check_stable(path, item.signature)
    with path.open("rb") as stream:
        if transfer(stream, None, cancelled) != item.digest:
            raise ProcessingFailure(f"副本內容已修改：{item.target.name}")
    check_stable(path, item.signature)


def delete_copies(items):
    leftovers = []
    for item in reversed(items):
        try:
            verify_copy(item, item.target, lambda: False)
            item.target.unlink()
        except (OSError, ProcessingFailure):
            leftovers.append(str(item.target))
    return leftovers


def undo_rename(journal, cancelled=lambda: False, progress=lambda done, total: None):
    if journal.copied:
        return undo_copies(journal.items, cancelled, progress)
    items = tuple(RenameItem(item.target, item.source) for item in journal.items)
    try:
        fingerprints = validate_plan(items, False)
        for item in journal.items:
            check_stable(item.target, item.signature)
    except (OSError, ProcessingFailure) as error:
        return RenameOutcome("failed", f"無法復原，檔案維持目前狀態。{error}")
    outcome = move_items(items, fingerprints, cancelled, progress)
    if outcome.status == "success":
        return RenameOutcome("success", f"已復原 {len(items)} 個原始檔名。")
    return RenameOutcome(outcome.status, f"復原未完成。{outcome.message}")


def undo_copies(items, cancelled, progress):
    directories = {}
    moved = []
    try:
        for item in items:
            check_cancelled(cancelled)
            verify_copy(item, item.target, cancelled)
        staged = stage_folders(tuple(RenameItem(item.target, item.target) for item in items), directories)
        for index, (item, path) in enumerate(zip(items, staged), 1):
            check_cancelled(cancelled)
            check_stable(item.target, item.signature)
            move_new(item.target, path)
            moved.append((item, path))
            progress(index, len(items))
        check_cancelled(cancelled)
    except (OSError, ProcessingFailure, ConversionCancelled) as error:
        leftovers = restore_copies(moved)
        remove_empty_dirs(directories)
        return RenameOutcome("failed" if leftovers or not isinstance(error, ConversionCancelled) else "skipped",
                             f"未完成復原：{error or '已取消'}"
                             + ("\n副本保留在：\n" + "\n".join(leftovers) if leftovers else "。副本已保留。"))
    leftovers = []
    for item, path in moved:
        try:
            check_stable(path, item.signature)
            path.unlink()
        except (OSError, ProcessingFailure):
            leftovers.extend(restore_copies(((item, path),), include_restored=True))
    remove_empty_dirs(directories)
    if leftovers:
        return RenameOutcome("failed", "部分副本無法移除，已保留在：\n" + "\n".join(leftovers))
    return RenameOutcome("success", f"已移除本批次建立的 {len(items)} 個未修改副本。")


def restore_copies(moved, include_restored=False):
    leftovers = []
    for item, path in reversed(moved):
        try:
            check_stable(path, item.signature)
            move_new(path, item.target)
            if include_restored:
                leftovers.append(str(item.target))
        except (OSError, ProcessingFailure):
            leftovers.append(str(path))
    return leftovers
