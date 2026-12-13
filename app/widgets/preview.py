from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QImage, QPainter, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QHeaderView, QSizePolicy, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from app.widgets.common import WorkspaceSplitter, card, label
from app.widgets.icons import icon
from app.config.metrics import metric, scaled


class PreviewCanvas(QFrame):

    def __init__(self):
        super().__init__()
        self.setObjectName("canvas")
        metric(self, "setMinimumHeight", 76)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.image = QImage()
        self.source = QSize()
        self.message = "匯入檔案後可在此預覽"

    def show_image(self, image, source, message):
        self.image = image
        self.source = source
        self.message = message
        self.update()

    def image_rect(self):
        if self.image.isNull():
            return QRectF()
        area = QRectF(self.rect()).adjusted(12, 12, -12, -12)
        pixels = self.source if not self.source.isEmpty() else self.image.size()
        size = pixels.scaled(area.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio)
        return QRectF(QPointF(area.center().x() - size.width() / 2, area.center().y() - size.height() / 2), size)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self.image.isNull():
            center = self.rect().center()
            size = scaled(30)
            icon("image").paint(painter, QRect(center.x() - size // 2, center.y() - size - scaled(2), size, size))
            painter.setPen(self.palette().color(QPalette.ColorRole.PlaceholderText))
            painter.drawText(self.rect().adjusted(10, center.y() + 6, -10, -5),
                             Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap, self.message)
            return
        target = self.image_rect()
        self.paint_checkerboard(painter, target)
        painter.drawImage(target, self.image)
    def paint_checkerboard(self, painter, target):
        tile = 10
        painter.save()
        painter.setClipRect(target)
        painter.fillRect(target, self.palette().color(QPalette.ColorRole.Base))
        shade = self.palette().color(QPalette.ColorRole.AlternateBase)
        for row, y in enumerate(range(int(target.top()), int(target.bottom()) + 1, tile)):
            for x in range(int(target.left()) + (row % 2) * tile, int(target.right()) + 1, tile * 2):
                painter.fillRect(QRect(x, y, tile, tile), shade)
        painter.restore()

class Preview(QWidget):
    def __init__(self, mode, parent=None):
        super().__init__(parent)
        self.setMinimumWidth(184)
        self.entry = None
        self.source_size = QSize()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        split = WorkspaceSplitter(Qt.Orientation.Vertical)
        self.splitter = split
        outer.addWidget(split)
        original, original_layout = card("原始預覽")
        self.canvas = PreviewCanvas()
        original_layout.addWidget(self.canvas, 1)
        self.details = label("尚未選取檔案", "muted", True)
        original_layout.addWidget(self.details)
        split.addWidget(original)

        title = "更名前後對照" if mode == "rename" else "處理結果"
        result, result_layout = card(title)
        if mode == "rename":
            self.names = self.rename_table()
            result_layout.addWidget(self.names)
        else:
            self.result_canvas = PreviewCanvas()
            self.result_canvas.message = "處理完成後顯示輸出預覽"
            result_layout.addWidget(self.result_canvas, 1)
            self.result_details = label("", "muted", True)
            self.result_details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.result_details.hide()
            result_layout.addWidget(self.result_details)
        split.addWidget(result)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1 if mode != "rename" else 2)
        split.setSizes([370, 158 if mode != "rename" else 220])

    def rename_table(self):
        table = QTableWidget(0, 2)
        table.setHorizontalHeaderLabels(("原始名稱", "預覽名稱"))
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.verticalHeader().hide()
        metric(table.verticalHeader(), "setDefaultSectionSize", 38)
        table.setAlternatingRowColors(True)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setShowGrid(False)
        return table

    def show_names(self, entries, proposed_name):
        self.names.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            for column, name in enumerate((entry.path.name, proposed_name(entry.path, row))):
                item = QTableWidgetItem(name)
                item.setToolTip(name)
                self.names.setItem(row, column, item)
