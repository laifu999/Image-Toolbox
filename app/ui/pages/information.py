from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QHBoxLayout

from app.core.image_info import LABELS, NO_DATA, PHOTO_KEYS
from app.core.metadata import MetadataOptions
from app.widgets.common import button, label
from app.widgets.parameters import Parameters


class InformationParameters(Parameters):
    def __init__(self, defaults):
        super().__init__()
        self.report = None
        self.section("中繼資料移除")
        self.scope = self.choice("metadata_scope", "EXIF 處理",
                                 ("僅移除 GPS 定位資訊", "移除相機及拍攝資訊", "移除全部 EXIF 資訊", "保留 EXIF"))
        self.check("remove_other", "移除 XMP／IPTC 等資料")
        self.check("keep_icc", "保留 ICC 色彩描述檔", True)
        self.check("allow_reencode", "需要校正方向時允許重編")
        self.form.addWidget(label("JPG、PNG、WebP 支援移除並輸出新檔。遇到必須重排方向的 JPG 時，重新編碼會有畫質損失。", "muted", True))
        self.section("檔案資訊")
        self.copy_all = button("複製全部資訊")
        self.copy_all.setEnabled(False)
        self.copy_all.clicked.connect(self.copy_report)
        self.form.addWidget(self.copy_all)
        self.notice = label("請選取圖片", "muted", True)
        self.form.addWidget(self.notice)
        self.values_display = {}
        self.copy_buttons = []
        for key, title in LABELS.items():
            if key == PHOTO_KEYS[0]:
                self.section("拍攝資訊")
            row = QHBoxLayout()
            row.addWidget(label(title, "muted", True), 1)
            copy = button("複製")
            copy.setAccessibleName(f"複製{title}")
            copy.setEnabled(False)
            copy.clicked.connect(lambda _checked=False, field=key: self.copy_field(field))
            self.copy_buttons.append(copy)
            row.addWidget(copy)
            self.form.addLayout(row)
            value = label(NO_DATA, wrap=True)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.form.addWidget(value)
            self.values_display[key] = value
        self.finish()

    def set_report(self, report, loading=False):
        self.report = report
        self.notice.setText("正在讀取圖片資訊…" if loading else report.error if report else "請選取圖片")
        self.notice.setVisible(loading or report is None or bool(report.error))
        self.copy_all.setEnabled(report is not None)
        for button, (key, display) in zip(self.copy_buttons, self.values_display.items()):
            value = report.values.get(key, NO_DATA) if report else NO_DATA
            display.setText(value)
            button.setEnabled(report is not None)

    def copy_field(self, key):
        if self.report:
            QApplication.clipboard().setText(self.report.values.get(key, NO_DATA))

    def copy_report(self):
        if self.report:
            QApplication.clipboard().setText(self.report.as_text())

    def options(self, folder):
        values = self.values()
        options = MetadataOptions(Path(folder) if folder else None, ("gps", "camera", "all", "none")[self.scope.currentIndex()],
                                  values["remove_other"], values["keep_icc"], values["allow_reencode"])
        if not options.has_changes:
            raise ValueError("請選擇至少一項要移除的中繼資料。")
        return options
