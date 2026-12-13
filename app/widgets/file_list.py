import os
import stat
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import (
    QAbstractTableModel, QMimeData, QModelIndex, QSize, Qt, Signal,
)
from PySide6.QtGui import QDrag, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QMenu, QStackedWidget,
    QTableView, QVBoxLayout, QWidget,
)

from app.utils.media import collect_files, file_size, resolution
from app.widgets.common import IconLabel, button, card, label, tool_button
from app.widgets.icons import icon
from app.config.metrics import ICON, SMALL_GAP, metric, scaled


@dataclass(eq=False)
class Entry:
    path: Path
    bytes: int
    image_size: QSize | None = None
    status: str = "已匯入"
    reason: str = ""
    result: object = None
    modified_ns: int = 0


class FileModel(QAbstractTableModel):
    HEADERS = ("檔案名稱", "大小", "解析度", "狀態")
    THUMBNAIL_LIMIT = 192
    THUMBNAIL_QUEUE_LIMIT = 32
    thumbnail_requested = Signal(object)

    def __init__(self, parent=None, reorderable=False):
        super().__init__(parent)
        self.entries = []
        self.reorderable = reorderable
        self.rows_by_entry = {}
        self.thumbnails = OrderedDict()
        self.thumbnail_jobs = set()
        self.thumbnail_deferred = False

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.entries)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.HEADERS[section]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        entry = self.entries[index.row()]
        column = index.column()
        if role == Qt.ItemDataRole.DecorationRole and column == 0:
            if entry in self.thumbnails:
                self.thumbnails.move_to_end(entry)
                return self.thumbnails[entry]
            token = (entry, entry.path)
            if token not in self.thumbnail_jobs:
                if len(self.thumbnail_jobs) < self.THUMBNAIL_QUEUE_LIMIT:
                    self.thumbnail_jobs.add(token)
                    self.thumbnail_requested.emit(token)
                else:
                    self.thumbnail_deferred = True
            return icon("image")
        if role == Qt.ItemDataRole.ToolTipRole:
            if column == 0:
                return str(entry.path)
            if column == 1:
                return f"{entry.bytes:,} B"
            if column == 3 and entry.reason:
                return entry.reason
            return self.data(index)
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if column == 0:
            return entry.path.name
        if column == 1:
            return file_size(entry.bytes)
        if column == 2:
            return resolution(entry.image_size) if entry.image_size is not None else "—"
        return entry.status

    def finish_thumbnail(self, token, image, size):
        self.thumbnail_jobs.discard(token)
        entry, path = token
        deferred, self.thumbnail_deferred = self.thumbnail_deferred, False
        if entry in self.rows_by_entry and entry.path == path:
            self.thumbnails[entry] = icon("image") if image.isNull() else QIcon(QPixmap.fromImage(image))
            if len(self.thumbnails) > self.THUMBNAIL_LIMIT:
                self.thumbnails.popitem(last=False)
            if size.isValid():
                entry.image_size = size
            self.refresh_entry(entry, 0, 2)
        return deferred

    def refresh_entry(self, entry, first=0, last=3):
        row = self.rows_by_entry.get(entry)
        if row is not None:
            self.dataChanged.emit(self.index(row, first), self.index(row, last))

    def flags(self, index):
        flags = super().flags(index)
        return flags | Qt.ItemFlag.ItemIsDragEnabled if self.reorderable and index.isValid() else flags

    def order(self, entries):
        self.beginResetModel()
        self.entries[:] = entries
        self.rows_by_entry = {entry: row for row, entry in enumerate(self.entries)}
        self.endResetModel()

    def append(self, entries):
        first = len(self.entries)
        self.beginInsertRows(QModelIndex(), first, first + len(entries) - 1)
        self.entries.extend(entries)
        self.rows_by_entry.update({entry: row for row, entry in enumerate(entries, first)})
        self.endInsertRows()

    def remove(self, rows):
        for row in sorted(set(rows), reverse=True):
            self.beginRemoveRows(QModelIndex(), row, row)
            self.thumbnails.pop(self.entries.pop(row), None)
            self.endRemoveRows()
        self.rows_by_entry = {entry: row for row, entry in enumerate(self.entries)}

    def clear(self):
        self.beginResetModel()
        self.entries.clear()
        self.rows_by_entry.clear()
        self.thumbnails.clear()
        self.thumbnail_deferred = False
        self.endResetModel()

def local_paths(event):
    return [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]


class FilesTable(QTableView):
    files_dropped = Signal(list)
    rows_moved = Signal(list, int)
    ROW_MIME = "application/x-image-toolbox-row-order"

    def startDrag(self, _supported):
        rows = [str(index.row()) for index in self.selectionModel().selectedRows()]
        if rows:
            mime = QMimeData()
            mime.setData(self.ROW_MIME, ",".join(rows).encode("ascii"))
            drag = QDrag(self)
            drag.setMimeData(mime)
            drag.exec(Qt.DropAction.MoveAction)

    def internal_drag(self, event):
        return event.source() is self and self.dragEnabled() and event.mimeData().hasFormat(self.ROW_MIME)

    def dragEnterEvent(self, event):
        if local_paths(event) or self.internal_drag(event):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if local_paths(event) or self.internal_drag(event):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        paths = local_paths(event)
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()
        elif self.internal_drag(event):
            rows = [int(row) for row in bytes(event.mimeData().data(self.ROW_MIME)).split(b",")]
            index = self.indexAt(event.position().toPoint())
            before = index.row() if index.isValid() else self.model().rowCount()
            if index.isValid() and event.position().y() > self.visualRect(index).center().y():
                before += 1
            self.rows_moved.emit(rows, before)
            event.acceptProposedAction()
        else:
            event.ignore()


class DropZone(QFrame):
    files_dropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("drop")
        self.setAcceptDrops(True)
        layout = QVBoxLayout(self)
        metric(layout, "setContentsMargins", 8, 10, 8, 10)
        metric(layout, "setSpacing", 5)
        mark = IconLabel("upload")
        layout.addWidget(mark, 0, Qt.AlignmentFlag.AlignHCenter)
        title = label("拖曳檔案或資料夾", "subheading", True)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        hint = label("PNG、JPG、WebP 等圖片格式", "muted", True)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(hint)

    def set_dragging(self, dragging):
        self.setProperty("dragging", dragging)
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, event):
        if local_paths(event):
            event.acceptProposedAction()
            self.set_dragging(True)

    def dragLeaveEvent(self, event):
        self.set_dragging(False)
        event.accept()

    def dropEvent(self, event):
        self.set_dragging(False)
        paths = local_paths(event)
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()


class FileList(QWidget):
    selected = Signal(object)
    updated = Signal()
    reordered = Signal()
    file_action = Signal(str, object)

    def __init__(self, allowed, parent=None, reorderable=False):
        super().__init__(parent)
        self.allowed = allowed
        self.model = FileModel(self, reorderable)
        self.reorderable = reorderable
        self.editable = True
        self.last_folder = ""
        self.setMinimumWidth(244)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        panel, body = card()
        layout.addWidget(panel)
        heading = QHBoxLayout()
        heading.addWidget(label("檔案清單", "heading"))
        heading.addStretch()
        self.count = label("0 個檔案", "count")
        heading.addWidget(self.count)
        body.addLayout(heading)
        self.drop_zone = DropZone()
        self.drop_zone.files_dropped.connect(self.import_files)
        body.addWidget(self.drop_zone)

        toolbar = QGridLayout()
        metric(toolbar, "setSpacing", SMALL_GAP)
        self.add_files_button = button("新增檔案", "plus")
        self.add_files_button.setObjectName("fileAction")
        self.add_files_button.clicked.connect(self.open_files)
        self.add_folder_button = button("新增資料夾", "folder")
        self.add_folder_button.setObjectName("fileAction")
        self.add_folder_button.clicked.connect(self.open_folder)
        self.remove_button = tool_button("remove", "移除選取項目")
        self.remove_button.clicked.connect(self.remove_selection)
        self.clear_button = tool_button("trash", "清空清單")
        self.clear_button.clicked.connect(self.clear)
        self.toolbar = toolbar
        self.toolbar_buttons = (self.add_files_button, self.add_folder_button, self.remove_button, self.clear_button)
        toolbar.setColumnStretch(4, 1)
        body.addLayout(toolbar)

        self.table = FilesTable()
        self.table.setModel(self.model)
        metric(self.table, "setIconSize", ICON, ICON)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop if reorderable else QAbstractItemView.DragDropMode.DropOnly)
        self.table.setDragEnabled(reorderable)
        self.table.files_dropped.connect(self.import_files)
        self.table.rows_moved.connect(self.move_rows)
        self.table.verticalHeader().hide()
        metric(self.table.verticalHeader(), "setDefaultSectionSize", 44)
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(49)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in range(1, self.model.columnCount()):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.table.selectionModel().selectionChanged.connect(self.selection_changed)
        self.table.selectionModel().currentRowChanged.connect(self.selection_changed)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.context_menu)
        self.table.doubleClicked.connect(lambda index: self.file_action.emit("preview", self.model.entries[index.row()]))

        self.table_area = QStackedWidget()
        empty = QFrame()
        empty.setObjectName("canvas")
        empty_layout = QVBoxLayout(empty)
        metric(empty_layout, "setSpacing", SMALL_GAP)
        empty_layout.addStretch()
        mark = IconLabel("image", 30)
        empty_layout.addWidget(mark, alignment=Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addWidget(label("目前沒有檔案", "muted"), alignment=Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addStretch()
        self.table_area.addWidget(empty)
        self.table_area.addWidget(self.table)
        body.addWidget(self.table_area, 1)
        self.notice = label("", "muted", True)
        self.notice.hide()
        body.addWidget(self.notice)
        self.selection_changed()
        self.clear_button.setEnabled(False)
        self.toolbar_mode = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_toolbar()

    def update_toolbar(self):
        wrapped = self.width() < scaled(230)
        mode = "wrapped" if wrapped else "icons" if self.width() < scaled(315) else "text" if self.width() < scaled(385) else "both"
        if mode == self.toolbar_mode:
            return
        self.toolbar_mode = mode
        for index, button in enumerate(self.toolbar_buttons):
            self.toolbar.removeWidget(button)
            row, column = divmod(index, 2) if wrapped else (0, index)
            self.toolbar.addWidget(button, row, column)
        for button, glyph, text in (
            (self.add_files_button, "plus", "新增檔案"), (self.add_folder_button, "folder", "新增資料夾")
        ):
            button.setIcon(QIcon() if mode == "text" else icon(glyph))
            button.setAccessibleName(text)
            button.setToolTip(text)
            button.setText("" if mode in ("icons", "wrapped") else text)
        self.toolbar.parentWidget().layout().activate()

    def open_files(self):
        patterns = " ".join(f"*{item}" for item in sorted(self.allowed))
        name = "圖片檔案"
        paths, _ = QFileDialog.getOpenFileNames(self, "新增檔案", self.last_folder, f"{name} ({patterns})")
        if paths:
            self.last_folder = str(Path(paths[0]).parent)
            self.import_files(paths)

    def open_folder(self):
        path = QFileDialog.getExistingDirectory(self, "新增資料夾", self.last_folder)
        if path:
            self.last_folder = path
            self.import_files([path])

    def import_files(self, paths):
        if not self.editable:
            return 0
        keys = {os.path.normcase(str(entry.path)) for entry in self.model.entries}
        new = []
        skipped = 0
        for candidate in collect_files(paths, self.allowed):
            if candidate.suffix.lower() not in self.allowed:
                skipped += 1
                continue
            try:
                path = candidate.resolve(strict=True)
                info = path.stat()
            except (OSError, RuntimeError):
                skipped += 1
                continue
            key = os.path.normcase(str(path))
            if key in keys or not stat.S_ISREG(info.st_mode):
                skipped += 1
                continue
            keys.add(key)
            new.append(Entry(path, info.st_size, modified_ns=info.st_mtime_ns))
        if new:
            first = self.model.rowCount()
            self.model.append(new)
            self.refresh()
            if not self.table.selectionModel().hasSelection():
                self.table.selectRow(first)
        if skipped:
            message = f"已匯入 {len(new)} 個，略過 {skipped} 個重複、不支援或無法讀取的項目。"
        elif not new:
            message = "找不到符合此功能的檔案。"
        else:
            message = ""
        self.notice.setText(message)
        self.notice.setVisible(bool(message))
        return len(new)

    def current_entry(self):
        index = self.table.currentIndex()
        selection = self.table.selectionModel()
        if index.isValid() and selection.isRowSelected(index.row()):
            return self.model.entries[index.row()]
        selected = selection.selectedRows()
        return self.model.entries[selected[0].row()] if selected else None

    def context_menu(self, position):
        index = self.table.indexAt(position)
        if not index.isValid():
            return
        if not self.table.selectionModel().isRowSelected(index.row()):
            self.table.selectRow(index.row())
        entry = self.model.entries[index.row()]
        menu = QMenu(self.table)
        for action, title in (
            ("preview", "預覽原始圖片"), ("source_folder", "開啟原始圖片所在資料夾"),
            ("result_folder", "開啟輸出圖片所在資料夾"), ("copy_path", "複製完整檔案路徑"),
            ("copy_result", "複製結果圖片"),
        ):
            item = menu.addAction(title)
            if action in ("result_folder", "copy_result"):
                item.setEnabled(bool(entry.result and entry.result.output))
            item.triggered.connect(lambda _checked=False, key=action: self.file_action.emit(key, entry))
        menu.addSeparator()
        remove = menu.addAction("從清單移除選取項目")
        remove.setEnabled(self.editable)
        remove.triggered.connect(self.remove_selection)
        menu.exec(self.table.viewport().mapToGlobal(position))
        menu.deleteLater()

    def selection_changed(self, *_):
        selection = self.table.selectionModel()
        self.remove_button.setEnabled(self.editable and selection.hasSelection())
        self.selected.emit(self.current_entry())

    def remove_selection(self):
        if not self.editable:
            return
        rows = [index.row() for index in self.table.selectionModel().selectedRows()]
        if rows:
            self.model.remove(rows)
            self.refresh()
            if self.model.rowCount() and not self.table.selectionModel().hasSelection():
                self.table.selectRow(min(rows[0], self.model.rowCount() - 1))
            self.selection_changed()

    def clear(self):
        if not self.editable:
            return
        self.model.clear()
        self.refresh()
        self.selection_changed()

    def refresh(self):
        size = self.model.rowCount()
        self.count.setText(f"{size} 個檔案")
        self.table_area.setCurrentIndex(int(bool(size)))
        self.clear_button.setEnabled(self.editable and bool(size))
        self.updated.emit()

    def set_editable(self, enabled):
        self.editable = enabled
        self.add_files_button.setEnabled(enabled)
        self.add_folder_button.setEnabled(enabled)
        self.remove_button.setEnabled(enabled and self.table.selectionModel().hasSelection())
        self.clear_button.setEnabled(enabled and bool(self.model.rowCount()))
        self.drop_zone.setAcceptDrops(enabled)
        self.table.setAcceptDrops(enabled)
        self.table.setDragEnabled(enabled and self.reorderable)
        self.table.viewport().setAcceptDrops(enabled)

    def order(self, entries):
        selected = next(iter(self.table.selectionModel().selectedRows()), None)
        initial = self.model.entries[selected.row()] if selected is not None else None
        self.model.order(entries)
        if initial in self.model.rows_by_entry:
            self.table.selectRow(self.model.rows_by_entry[initial])
        elif entries:
            self.table.selectRow(0)

    def move_rows(self, rows, before):
        if not self.editable or not self.reorderable:
            return
        selected = set(rows)
        moved = [entry for row, entry in enumerate(self.model.entries) if row in selected]
        kept = [entry for row, entry in enumerate(self.model.entries) if row not in selected]
        at = before - sum(row < before for row in selected)
        self.order(kept[:at] + moved + kept[at:])
        self.reordered.emit()
