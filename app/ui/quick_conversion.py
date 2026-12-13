from pathlib import Path

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import QDialog, QHBoxLayout, QListWidget, QProgressBar, QVBoxLayout

from app.config.metrics import GAP, PADDING, SMALL_GAP, metric
from app.core.conversion import ConversionOptions
from app.widgets.common import button, label
from app.workers.conversion import ConversionBatch


def quick_options(format, settings):
    # The system verb always uses the original folder and the standard single-image policy.
    return ConversionOptions(format, folder=None, quality=settings["quality"])


class QuickConversion(QDialog):
    def __init__(self, parent, request, settings, pool):
        super().__init__(parent)
        self.setWindowTitle(f"快速轉換成 {request.quick}")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(560, 390)
        self.pool = pool
        self.request = request
        self.options = quick_options(request.quick, settings)
        self.batch = None
        self.counts = dict.fromkeys(("success", "failed", "skipped"), 0)
        layout = QVBoxLayout(self)
        metric(layout, "setContentsMargins", PADDING, PADDING, PADDING, PADDING)
        metric(layout, "setSpacing", GAP)
        loss = "JPG、WebP 會有畫質損失。" if request.quick in ("JPG", "WebP") else ""
        if request.quick == "JPG":
            loss += "透明區域會填白色。"
        layout.addWidget(label(
            f"將 {len(request.paths)} 個檔案輸出到各自的原資料夾，同名會加上編號。"
            "僅轉換第一張或 HEIF 主影像；輔助影像、其他影格及部分中繼資料不會保留。"
            f"{loss} 請確認後開始。", "muted", True))
        self.items = QListWidget()
        self.items.setAlternatingRowColors(True)
        self.items.addItems([Path(path).name for path in request.paths])
        for row, path in enumerate(request.paths):
            self.items.item(row).setToolTip(path)
        layout.addWidget(self.items)
        self.progress = QProgressBar()
        self.progress.setRange(0, len(request.paths))
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.summary = label("等待確認", "muted", True)
        layout.addWidget(self.summary)
        controls = QHBoxLayout()
        metric(controls, "setSpacing", SMALL_GAP)
        controls.addStretch()
        self.start = button("開始轉換", primary=True)
        self.start.clicked.connect(self.start_conversion)
        self.cancel_button = button("取消")
        self.cancel_button.clicked.connect(self.reject)
        controls.addWidget(self.cancel_button)
        controls.addWidget(self.start)
        layout.addLayout(controls)
        self.cancel_button.setFocus()

    def start_conversion(self):
        self.start.setEnabled(False)
        self.cancel_button.setText("取消處理")
        self.summary.setText("正在轉換…")
        self.batch = ConversionBatch(self.request.paths, self.options)
        self.batch.signals.result.connect(self.result)
        self.batch.signals.finished.connect(self.completed)
        self.pool.start(self.batch, 10)

    @Slot(int, object)
    def result(self, row, result):
        self.counts[result.status] += 1
        done = sum(self.counts.values())
        self.progress.setValue(done)
        success, failed, skipped = (self.counts[item] for item in ("success", "failed", "skipped"))
        self.summary.setText(f"已處理 {done}／{len(self.request.paths)}　成功 {success}　失敗 {failed}　略過 {skipped}")
        original = Path(self.request.paths[row])
        item = self.items.item(row)
        item.setText(f"{original.name}　{result.message}")
        item.setToolTip(f"{original}\n{result.message}" + (f"\n輸出：{result.output}" if result.output else ""))

    @Slot()
    def completed(self):
        self.batch = None
        self.cancel_button.setEnabled(True)
        self.cancel_button.setText("關閉")

    def stop(self):
        if self.batch:
            self.batch.stop.set()
            self.cancel_button.setEnabled(False)
            self.cancel_button.setText("取消中…")

    def reject(self):
        if self.batch:
            self.stop()
        else:
            super().reject()

    def closeEvent(self, event):
        if self.batch:
            self.stop()
            event.ignore()
        else:
            super().closeEvent(event)
