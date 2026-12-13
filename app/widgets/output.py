from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLineEdit, QMessageBox, QProgressBar, QSizePolicy

from app.widgets.common import button, label, section
from app.config.metrics import SMALL_GAP, metric


def folder_field(parent, value="", prompt="選擇輸出資料夾"):
    field = QLineEdit(value)
    field.setReadOnly(True)
    field.setAccessibleName(prompt)
    field.setPlaceholderText("尚未選擇")
    pick = button("瀏覽…")

    def browse():
        old = field.text()
        path = QFileDialog.getExistingDirectory(parent, prompt, old if Path(old).is_dir() else "")
        if path:
            field.setText(path)

    pick.clicked.connect(browse)
    layout = QHBoxLayout()
    metric(layout, "setSpacing", SMALL_GAP)
    layout.addWidget(field, 1)
    layout.addWidget(pick)
    return layout, field


class OutputPanel:
    def __init__(self, parent, output, output_changed):
        self.entry = None
        self.widget, layout = section(role="output")
        metric(layout, "setSpacing", SMALL_GAP)
        row, self.field = folder_field(parent, output)
        self.location_widgets = [row.itemAt(i).widget() for i in range(row.count())]
        self.source_only = False
        caption = label("輸出資料夾", "subheading")
        caption.setBuddy(self.field)
        row.insertWidget(0, caption)
        self.field.setPlaceholderText("原始檔案所在資料夾")
        source = button("用原資料夾")
        source.clicked.connect(self.field.clear)
        row.addWidget(source)
        self.location_widgets.append(source)
        self.open = button("開啟資料夾", "folder")
        self.open.clicked.connect(lambda: self.open_folder(parent))
        row.addWidget(self.open)
        layout.addLayout(row)
        actions = self.actions = QHBoxLayout()
        metric(actions, "setSpacing", SMALL_GAP)
        progress = self.progress = QProgressBar()
        progress.setRange(0, 100)
        progress.setValue(0)
        progress.setTextVisible(False)
        progress.setAccessibleName("整體處理進度")
        progress.setToolTip("已完成 0 個檔案")
        progress.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        metric(progress, "setMinimumWidth", 36)
        metric(progress, "setFixedHeight", 6)
        actions.addWidget(progress, 1)
        self.counts = label("成功 0　失敗 0　略過 0", "muted")
        actions.addWidget(self.counts)
        cancel = self.cancel = button("取消處理")
        cancel.setEnabled(False)
        self.start = button("開始處理", primary=True)
        metric(self.start, "setMinimumWidth", 96)
        self.start.setEnabled(False)
        self.start.setToolTip("處理清單內全部圖片")
        actions.addWidget(cancel)
        actions.addWidget(self.start)
        layout.addLayout(actions)
        self.field.textChanged.connect(self.update_folder)
        self.field.textChanged.connect(lambda _path: output_changed())
        self.update_folder(output)

    def update_folder(self, output):
        self.field.setToolTip(output)
        folder = self.open_path()
        self.open.setEnabled(folder is not None and folder.is_dir())

    def open_path(self):
        if self.entry and self.entry.result and self.entry.result.output:
            return self.entry.result.output.parent
        if not self.source_only and self.field.text():
            return Path(self.field.text())
        if self.entry:
            return self.entry.path.parent
        return None

    def use_source_only(self, enabled):
        self.source_only = enabled
        for widget in self.location_widgets:
            widget.setEnabled(not enabled)
        self.update_folder(self.field.text())

    def select_entry(self, entry):
        self.entry = entry
        self.update_folder(self.field.text())

    def set_path(self, path):
        with QSignalBlocker(self.field):
            self.field.setText(path)
        self.update_folder(path)

    def open_folder(self, parent):
        path = self.open_path()
        if path is None or not path.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.warning(parent, "無法開啟資料夾", "請確認輸出資料夾仍然存在。")
