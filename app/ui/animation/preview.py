import sys

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap, QTransform
from PySide6.QtWidgets import QApplication, QCheckBox, QGraphicsScene, QGraphicsView, QHBoxLayout, QVBoxLayout, QWidget

from app.config.metrics import GAP, SMALL_GAP, metric, scaled
from app.config.theme import colors_for
from app.widgets.common import button, label, section
from app.widgets.parameters import combo

ORIGINAL_HINT = "開啟影片，或將影片拖曳至此"
RESULT_HINT = "按「產生預覽」查看實際編碼結果"


class PreviewView(QGraphicsView):
    viewChanged = Signal(float, object)
    fileDropped = Signal(str)

    def __init__(self, hint):
        super().__init__()
        self.scene_data = QGraphicsScene(self)
        self.setScene(self.scene_data)
        self.item = None
        self.hint = hint
        self.notice = ""
        self.zoom = 1.
        self.pixel_aspect = 1.
        self.fit_mode = True
        self.pan_point = None
        self.setObjectName("canvas")
        metric(self, "setMinimumSize", 125, 108)
        self.setAcceptDrops(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        modifier = "Command" if sys.platform == "darwin" else "Ctrl"
        self.setToolTip(f"滾輪縮放，按住 {modifier} 並拖曳可平移")

    def clear(self, hint):
        self.item = None
        self.scene_data.clear()
        self.hint = hint
        self.notice = ""
        self.fit()
        self.viewport().update()

    def set_notice(self, notice):
        if notice != self.notice:
            self.notice = notice
            self.viewport().update()

    def center(self):
        if self.item is None:
            return QPointF(.5, .5)
        center = self.mapToScene(self.viewport().rect().center())
        rect = self.item.sceneBoundingRect()
        return QPointF(center.x() / rect.width(), center.y() / rect.height())

    def set_pixel_aspect(self, ratio):
        self.pixel_aspect = ratio
        if self.item is not None:
            center = self.center()
            self._adjust_scene()
            if self.fit_mode:
                self.fit()
            else:
                self.apply_view(self.zoom, center)

    def _adjust_scene(self):
        self.item.setTransform(QTransform.fromScale(self.pixel_aspect, 1))
        rect = self.item.sceneBoundingRect()
        self.scene_data.setSceneRect(rect.adjusted(-rect.width(), -rect.height(), rect.width(), rect.height()))

    def update_frame(self, image: QImage):
        if self.item is not None and self.frame_key == image.cacheKey():
            return
        pixmap = QPixmap.fromImage(image)
        if pixmap.isNull():
            return
        self.frame_key = image.cacheKey()
        if self.item is None:
            self.item = self.scene_data.addPixmap(pixmap)
            self._adjust_scene()
            self.fit()
        elif pixmap.size() == self.item.pixmap().size():
            # Re-centering same-size frames accumulates rounding drift at fractional DPI.
            self.item.setPixmap(pixmap)
        else:
            center = self.center()
            self.item.setPixmap(pixmap)
            self._adjust_scene()
            if self.fit_mode:
                self.fit()
            else:
                self.apply_view(self.zoom, center)
        self.viewport().update()

    def fit(self):
        self.fit_mode = True
        self.resetTransform()
        if self.item is not None:
            rect = self.item.sceneBoundingRect()
            pad = scaled(12)
            self.zoom = min(max(1, self.viewport().width() - pad) / rect.width(),
                            max(1, self.viewport().height() - pad) / rect.height())
            self.scale(self.zoom, self.zoom)
            self.centerOn(rect.center())
        else:
            self.zoom = 1.

    def apply_view(self, zoom, center):
        if self.item is None:
            return
        self.fit_mode = False
        self.zoom = max(.02, min(32., zoom))
        self.resetTransform()
        self.scale(self.zoom, self.zoom)
        rect = self.item.sceneBoundingRect()
        self.centerOn(center.x() * rect.width(), center.y() * rect.height())
        self.viewport().update()

    def wheelEvent(self, event):
        if self.item is not None:
            delta = event.angleDelta().y() or event.pixelDelta().y()
            self.apply_view(self.zoom * 1.2 ** (delta / 120), self.center())
            self.viewChanged.emit(self.zoom, self.center())
        event.accept()

    def mousePressEvent(self, event):
        if (self.item is not None and event.button() == Qt.MouseButton.LeftButton
                and event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.pan_point = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.pan_point is None:
            super().mouseMoveEvent(event)
            return
        delta = (event.position() - self.pan_point) / self.zoom
        self.centerOn(self.mapToScene(self.viewport().rect().center()) - delta)
        self.pan_point = event.position()
        self.fit_mode = False
        self.viewChanged.emit(self.zoom, self.center())
        event.accept()

    def mouseReleaseEvent(self, event):
        if self.pan_point is not None:
            self.pan_point = None
            self.unsetCursor()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def resizeEvent(self, event):
        center = self.center()
        super().resizeEvent(event)
        if self.fit_mode:
            self.fit()
        else:
            self.apply_view(self.zoom, center)

    def drawBackground(self, painter, rect):
        painter.fillRect(rect, QColor(colors_for(QApplication.instance())["canvas"]))

    def paintEvent(self, event):
        super().paintEvent(event)
        colors = colors_for(QApplication.instance())
        painter = QPainter(self.viewport())
        painter.setPen(QColor(colors["muted"]))
        margin = scaled(SMALL_GAP)
        panel = self.viewport().rect().adjusted(margin, margin, -margin, -margin)
        if self.item is None:
            painter.drawText(panel, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.hint)
        else:
            text = f"{self.zoom * 100:.0f}%"
            size = self.fontMetrics()
            badge = panel.adjusted(0, 0, size.horizontalAdvance(text) + 2 * margin - panel.width(),
                                    size.height() + margin - panel.height())
            painter.fillRect(badge, QColor(colors["chrome"]))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)
        if self.notice:
            panel.setTop(max(panel.top(), panel.bottom() - self.fontMetrics().height() - margin))
            painter.fillRect(panel, QColor(colors["chrome"]))
            painter.setPen(QColor(colors["text"]))
            text = self.fontMetrics().elidedText(self.notice, Qt.TextElideMode.ElideRight,
                                                  max(0, panel.width() - 2 * margin))
            painter.drawText(panel, Qt.AlignmentFlag.AlignCenter, text)
        painter.end()

    def dragEnterEvent(self, event):
        if any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        self.dragEnterEvent(event)

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            if url.isLocalFile():
                self.fileDropped.emit(url.toLocalFile())
                event.acceptProposedAction()
                return


class DualPreview(QWidget):
    fileDropped = Signal(str)

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        metric(layout, "setSpacing", SMALL_GAP)
        controls = QHBoxLayout()
        metric(controls, "setSpacing", SMALL_GAP)
        self.display_mode = combo(("並排檢視", "僅原始影片", "僅輸出預覽"))
        self.display_mode.setAccessibleName("預覽版面")
        self.sync = QCheckBox("同步檢視")
        self.sync.setChecked(True)
        self.sync.setToolTip("同步縮放倍率與畫面中心")
        self.fit_button = button("適應視窗")
        self.actual_button = button("100%")
        self.actual_button.setToolTip("以原尺寸檢視")
        controls.addWidget(self.display_mode)
        controls.addWidget(self.sync)
        controls.addStretch(1)
        controls.addWidget(self.fit_button)
        controls.addWidget(self.actual_button)
        layout.addLayout(controls)
        panels = QHBoxLayout()
        metric(panels, "setSpacing", GAP)
        self.views = []
        self.panes = []
        for title, hint in (("原始影片", ORIGINAL_HINT), ("輸出動圖", RESULT_HINT)):
            pane, column = section(margin=0)
            metric(column, "setSpacing", SMALL_GAP)
            column.addWidget(label(title, "subheading"))
            view = PreviewView(hint)
            view.setAccessibleName(title)
            view.fileDropped.connect(self.fileDropped)
            column.addWidget(view, 1)
            panels.addWidget(pane, 1)
            self.views.append(view)
            self.panes.append(pane)
        layout.addLayout(panels, 1)
        for index, view in enumerate(self.views):
            view.viewChanged.connect(lambda zoom, center, source=index: self._sync_view(source, zoom, center))
        self.display_mode.currentIndexChanged.connect(self.set_display)
        self.sync.toggled.connect(self.sync_now)
        self.fit_button.clicked.connect(self.fit_all)
        self.actual_button.clicked.connect(self.actual_size)

    def _sync_view(self, source, zoom, center):
        if self.sync.isChecked():
            self.views[1 - source].apply_view(zoom, center)

    def sync_now(self, checked):
        if checked:
            source = 1 if self.display_mode.currentIndex() == 2 else 0
            self._sync_view(source, self.views[source].zoom, self.views[source].center())

    def fit_all(self):
        for view in self.views:
            view.fit()
            view.viewport().update()

    def actual_size(self):
        for view in self.views:
            view.apply_view(1., QPointF(.5, .5))

    def set_display(self, index):
        self.panes[0].setVisible(index != 2)
        self.panes[1].setVisible(index != 1)

    def clear(self, reading=False):
        for view, hint in zip(self.views, ("正在讀取影片…" if reading else ORIGINAL_HINT, RESULT_HINT)):
            view.pixel_aspect = 1.
            view.clear(hint)
