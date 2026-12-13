"""Timeline and transport views backed by the existing millisecond state."""

from math import ceil, floor, log10
import re
import sys

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF, QValidator
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QCheckBox, QHBoxLayout, QScrollBar, QVBoxLayout, QWidget

from app.animation.controller import ThumbnailRequest
from app.animation.models import SPEEDS
from app.config.metrics import CONTROL, SMALL_GAP, TIGHT_GAP, metric, scaled
from app.config.theme import colors_for
from app.widgets.common import button, label, tool_button
from app.widgets.icons import set_icon
from app.widgets.parameters import combo

from .text import timestamp


class TimelineCanvas(QWidget):
    thumbnailRequested = Signal(object)

    def __init__(self, state):
        super().__init__()
        self.state = state
        self.aspect = 16 / 9
        self.frames = {}
        self.drag = None
        self.ticket = 0
        self.last_request = None
        self.request_timer = QTimer(self)
        self.request_timer.setSingleShot(True)
        self.request_timer.setInterval(20)
        self.request_timer.timeout.connect(self.request_thumbnails)
        metric(self, "setFixedHeight", 91)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("影片時間軸與裁切把手")
        modifier = "Command" if sys.platform == "darwin" else "Ctrl"
        self.setToolTip(f"點擊尺規定位，拖曳把手裁切。滾輪平移，{modifier}＋滾輪縮放。")
        state.sourceChanged.connect(self.reset)
        state.viewChanged.connect(self.view_changed)
        state.rangeChanged.connect(self.update)
        state.positionChanged.connect(self.update)

    @property
    def track(self):
        margin = scaled(16)
        return QRectF(margin, scaled(24), max(1, self.width() - 2 * margin), scaled(64))

    def x_for(self, time_ms):
        return self.track.left() + (time_ms - self.state.visible_start) * self.track.width() / max(1., self.state.visible_span)

    def time_for(self, x):
        time = self.state.visible_start + (x - self.track.left()) * self.state.visible_span / self.track.width()
        return max(0, min(self.state.duration, round(time)))

    def handle_rect(self, edge):
        position = self.state.start if edge == "start" else self.state.end
        return QRectF(self.x_for(position) - scaled(12 if edge == "start" else 3),
                      self.track.top(), scaled(15), self.track.height())

    def thumbnail_layout(self):
        if not self.state.loaded:
            return []
        track = self.track
        count = min(128, max(1, ceil(track.width() / (track.height() * self.aspect))))
        width = track.width() / count
        return [
            (round(self.state.visible_start + (i + .5) * self.state.visible_span / count),
             QRectF(track.left() + i * width, track.top(), width, track.height()))
            for i in range(count)
        ]

    def reset(self):
        self.frames.clear()
        self.last_request = None
        self.ticket += 1
        self.drag = None
        self.unsetCursor()
        self.view_changed()

    def view_changed(self):
        self.update()
        if not self.request_timer.isActive():
            self.request_timer.start()

    def request_thumbnails(self):
        if not self.state.loaded or not self.isVisible():
            return
        layout = tuple(time for time, _ in self.thumbnail_layout())
        key = (self.state.source_generation, layout, round(self.track.height()))
        if key == self.last_request:
            return
        self.last_request = key
        self.ticket += 1
        self.thumbnailRequested.emit(ThumbnailRequest(self.ticket, layout, key[2]))

    def set_thumbnails(self, ticket, frames):
        if ticket != self.ticket or not self.state.loaded:
            return
        self.frames = {frame.timestamp_ms: frame.image for frame in frames if not frame.image.isNull()}
        self.update()

    def set_aspect(self, aspect):
        self.aspect = max(.1, aspect or 16 / 9)
        self.view_changed()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.view_changed()

    def showEvent(self, event):
        super().showEvent(event)
        self.view_changed()

    def ruler_ticks(self):
        if not self.state.loaded:
            return []
        metrics = self.fontMetrics()
        span = self.state.visible_span
        track = self.track
        required = span / track.width() * (metrics.horizontalAdvance(timestamp(self.state.visible_end)) + scaled(12))
        steps = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 15000, 30000,
                 60000, 120000, 300000, 600000, 900000, 1800000, 3600000, 7200000, 18000000, 36000000, 86400000]
        if required > steps[-1]:
            power = 10 ** floor(log10(required))
            steps += [power * multiple for multiple in (1, 2, 5, 10)]
        step = min(candidate for candidate in steps if candidate >= required)
        first = ceil(self.state.visible_start / step)
        ticks = []
        previous = -1000.
        for i in range(first, floor(self.state.visible_end / step) + 1):
            x = self.x_for(i * step)
            text = timestamp(i * step)
            if step >= 1000:
                text = text[:-4]
            width = metrics.horizontalAdvance(text)
            left = max(track.left(), min(track.right() - width, x - width / 2))
            if left > previous + scaled(TIGHT_GAP):
                ticks.append((x, text, QRectF(left, 0, width, scaled(17))))
                previous = left + width
        return ticks

    def paintEvent(self, event):
        painter = QPainter(self)
        colors = {name: QColor(color) for name, color in colors_for(QApplication.instance()).items()}
        painter.fillRect(self.rect(), colors["canvas"])
        painter.setPen(colors["muted"])
        if not self.state.loaded:
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "開啟影片後可使用時間軸")
            painter.end()
            return
        track = self.track
        for x, text, rect in self.ruler_ticks():
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
            painter.drawLine(QPointF(x, scaled(18)), QPointF(x, track.top()))
        painter.save()
        painter.setClipRect(track)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for time_ms, rect in self.thumbnail_layout():
            painter.fillRect(rect, colors["alternate"])
            image = self.frames.get(time_ms)
            if image is not None:
                size = image.size().scaled(rect.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio)
                target = QRectF(rect.center().x() - size.width() / 2, rect.center().y() - size.height() / 2,
                                 size.width(), size.height())
                painter.drawImage(target, image)
            painter.setPen(colors["line"])
            painter.drawRect(rect)
            caption = rect.adjusted(0, rect.height() - scaled(18), 0, 0)
            painter.fillRect(caption, colors["chrome"])
            painter.setPen(colors["muted"])
            text = self.fontMetrics().elidedText(timestamp(time_ms), Qt.TextElideMode.ElideRight,
                                                 max(1, round(caption.width()) - scaled(4)))
            painter.drawText(caption, Qt.AlignmentFlag.AlignCenter, text)
        start, stop = (max(track.left(), min(track.right(), self.x_for(value)))
                       for value in (self.state.start, self.state.end))
        mask = QColor(colors["canvas"])
        mask.setAlpha(185)
        painter.fillRect(QRectF(track.left(), track.top(), start - track.left(), track.height()), mask)
        painter.fillRect(QRectF(stop, track.top(), track.right() - stop, track.height()), mask)
        painter.setPen(QPen(colors["accent"], scaled(2)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if stop > start:
            painter.drawRect(QRectF(start, track.top() + 1, stop - start, track.height() - 2))
        painter.restore()
        for edge in ("start", "end"):
            rect = self.handle_rect(edge)
            if rect.right() >= track.left() - scaled(12) and rect.left() <= track.right() + scaled(12):
                painter.fillRect(rect, colors["primary"])
                painter.setPen(colors["on_primary"])
                for dx in (-scaled(2), scaled(2)):
                    x = rect.center().x() + dx
                    painter.drawLine(QPointF(x, rect.center().y() - scaled(8)), QPointF(x, rect.center().y() + scaled(8)))
        x = self.x_for(self.state.position)
        if track.left() <= x <= track.right():
            painter.setPen(QPen(colors["text"], scaled(2)))
            painter.drawLine(QPointF(x, scaled(16)), QPointF(x, track.bottom() + scaled(1)))
            painter.setBrush(colors["text"])
            painter.drawPolygon(QPolygonF([QPointF(x - scaled(5), scaled(15)),
                                           QPointF(x + scaled(5), scaled(15)), QPointF(x, track.top())]))
        painter.end()

    def hit_test(self, point):
        if point.y() < self.track.top():
            return "playhead"
        start = self.handle_rect("start").contains(point)
        end = self.handle_rect("end").contains(point)
        if start and end:
            return "start" if point.y() < self.track.center().y() else "end"
        return "start" if start else "end" if end else "playhead"

    def mousePressEvent(self, event):
        if not self.state.loaded or event.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus()
        self.state.pause()
        edge = self.hit_test(event.position())
        if edge == "playhead":
            self.state.seek(self.time_for(event.position().x()))
        origin = {"start": self.state.start, "end": self.state.end, "playhead": self.state.position}[edge]
        self.drag = (edge, event.position().x(), origin)
        event.accept()

    def mouseMoveEvent(self, event):
        if self.drag is not None:
            edge, x, origin = self.drag
            delta = (event.position().x() - x) / self.track.width() * self.state.visible_span
            if edge == "playhead":
                self.state.seek(origin + round(delta))
            elif edge == "start":
                self.state.set_start(origin + round(delta), seek=True)
            else:
                self.state.set_end(origin + round(delta), seek=True)
        elif self.state.loaded:
            edge = self.hit_test(event.position())
            self.setCursor(Qt.CursorShape.PointingHandCursor if edge == "playhead" else Qt.CursorShape.SizeHorCursor)
        event.accept()

    def mouseReleaseEvent(self, event):
        if self.drag is not None:
            self.mouseMoveEvent(event)
            self.drag = None
        event.accept()

    def wheelEvent(self, event):
        if self.state.loaded:
            delta = event.angleDelta().y() or event.angleDelta().x() or event.pixelDelta().y() or event.pixelDelta().x()
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                ratio = (event.position().x() - self.track.left()) / self.track.width()
                self.state.zoom_by(1.4 ** (delta / 120), ratio)
            else:
                self.state.pan(-delta / 120 * self.state.visible_span * .15)
        event.accept()


class TimeEdit(QAbstractSpinBox):
    timeChanged = Signal(object)

    def __init__(self, name):
        super().__init__()
        self.setAccessibleName(name)
        self.setProperty('timeEditor', True)
        self.value = self.minimum = self.maximum = 0
        metric(self, "setMinimumWidth", 106)
        self.lineEdit().setText(timestamp(0))
        self.editingFinished.connect(self.commit)
        self.setToolTip("格式為 時:分:秒.毫秒，按 Enter 套用")

    def validate(self, text, position):
        if re.fullmatch(r"\d{1,7}:[0-5]\d:[0-5]\d\.\d{3}", text):
            return QValidator.State.Acceptable, text, position
        if len(text) <= 20 and re.fullmatch(r"[0-9:.]*", text):
            return QValidator.State.Intermediate, text, position
        return QValidator.State.Invalid, text, position

    def fixup(self, text):
        return timestamp(self.value)

    def commit(self):
        text = self.lineEdit().text()
        if self.validate(text, 0)[0] == QValidator.State.Acceptable:
            hours, minutes, seconds, millis = map(int, re.split("[:.]", text))
            self.set_value(((hours * 60 + minutes) * 60 + seconds) * 1000 + millis)
        self.lineEdit().setText(timestamp(self.value))

    def set_range(self, minimum, maximum):
        self.minimum, self.maximum = minimum, maximum
        self.set_value(self.value)

    def set_value(self, value):
        value = max(self.minimum, min(self.maximum, value))
        changed = value != self.value
        self.value = value
        self.lineEdit().setText(timestamp(value))
        if changed:
            self.timeChanged.emit(value)

    def stepBy(self, steps):
        text = self.lineEdit().text()
        pos = self.lineEdit().cursorPosition()
        step = 3_600_000 if pos <= text.find(":") else 60_000 if pos <= text.rfind(":") else (
            1000 if pos <= text.find(".") else 1)
        self.set_value(self.value + steps * step)
        self.lineEdit().setCursorPosition(pos)

    def stepEnabled(self):
        flags = QAbstractSpinBox.StepEnabledFlag.StepNone
        if self.value > self.minimum:
            flags |= QAbstractSpinBox.StepEnabledFlag.StepDownEnabled
        if self.value < self.maximum:
            flags |= QAbstractSpinBox.StepEnabledFlag.StepUpEnabled
        return flags

    def wheelEvent(self, event):
        event.ignore()


class TimelinePanel(QWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        metric(layout, "setSpacing", TIGHT_GAP)
        transport = QHBoxLayout()
        metric(transport, "setSpacing", TIGHT_GAP)
        self.previous = tool_button("step_back", "前一格（←）")
        self.play = tool_button("play", "播放（空白鍵）")
        self.next = tool_button("step_next", "後一格（→）")
        for control in (self.previous, self.play, self.next):
            metric(control, "setFixedSize", CONTROL, CONTROL)
            transport.addWidget(control)
        self.position = label("", "muted")
        self.frame = label("", "muted")
        transport.addWidget(self.position)
        transport.addWidget(self.frame)
        transport.addStretch(1)
        self.speed = combo([f"{value:g}×" for value in SPEEDS])
        self.speed.setAccessibleName("預覽播放速度")
        transport.addWidget(label("預覽速度", "muted"))
        transport.addWidget(self.speed)
        layout.addLayout(transport)
        self.previous.clicked.connect(lambda: state.step(-1))
        self.play.clicked.connect(state.toggle_play)
        self.next.clicked.connect(lambda: state.step(1))
        self.speed.currentIndexChanged.connect(lambda index: state.set_speed(SPEEDS[index]))
        controls = QHBoxLayout()
        metric(controls, "setSpacing", TIGHT_GAP)
        self.selected = QCheckBox("只播放選取範圍")
        self.loop = QCheckBox("循環預覽")
        self.loop.setToolTip("獨立於輸出檔案的循環次數")
        controls.addWidget(self.selected)
        controls.addWidget(self.loop)
        controls.addStretch(1)
        self.zoom = label("1×", "muted")
        controls.addWidget(self.zoom)
        self.zoom_out = button("−")
        self.zoom_out.setAccessibleName("縮小時間軸")
        self.zoom_in = button("+")
        self.zoom_in.setAccessibleName("放大時間軸")
        self.fit_button = button("全片時間軸")
        for control in (self.zoom_out, self.zoom_in, self.fit_button):
            controls.addWidget(control)
        layout.addLayout(controls)
        self.selected.toggled.connect(state.set_play_selected)
        self.loop.toggled.connect(state.set_loop_preview)
        self.zoom_out.clicked.connect(lambda: state.zoom_by(1 / 1.6))
        self.zoom_in.clicked.connect(lambda: state.zoom_by(1.6))
        self.fit_button.clicked.connect(state.fit)
        self.canvas = TimelineCanvas(state)
        layout.addWidget(self.canvas)
        self.scroll = QScrollBar(Qt.Orientation.Horizontal)
        self.scroll.setAccessibleName("平移可見時間範圍")
        self.scroll.valueChanged.connect(self.scroll_changed)
        layout.addWidget(self.scroll)
        trim = QHBoxLayout()
        metric(trim, "setSpacing", TIGHT_GAP)
        self.start_edit = TimeEdit("起始時間")
        self.end_edit = TimeEdit("結束時間")
        for title, field in (("起始", self.start_edit), ("結束", self.end_edit)):
            caption = label(title, "muted")
            caption.setBuddy(field)
            trim.addWidget(caption)
            trim.addWidget(field)
        self.duration = label("", "muted")
        trim.addWidget(self.duration)
        trim.addStretch(1)
        layout.addLayout(trim)
        self.start_edit.timeChanged.connect(state.set_start)
        self.end_edit.timeChanged.connect(state.set_end)
        edges = QHBoxLayout()
        metric(edges, "setSpacing", TIGHT_GAP)
        self.set_start = button("從此處開始")
        self.set_end = button("在此處結束")
        self.reset = button("重設範圍")
        self.set_start.clicked.connect(lambda: state.set_start(state.position))
        self.set_end.clicked.connect(lambda: state.set_end(state.position))
        self.reset.clicked.connect(state.reset_range)
        for control in (self.set_start, self.set_end, self.reset):
            edges.addWidget(control)
        edges.addStretch(1)
        layout.addLayout(edges)
        state.sourceChanged.connect(self.refresh)
        state.rangeChanged.connect(self.refresh)
        state.viewChanged.connect(self.refresh_view)
        state.playbackChanged.connect(self.refresh_playback)
        state.positionChanged.connect(self.refresh_position)
        state.preferencesChanged.connect(self.refresh)
        self.refresh()

    def scroll_changed(self, value):
        extent = max(0, self.state.duration - self.state.visible_span)
        self.state.set_view(value / 1_000_000 * extent, self.state.visible_span)

    def refresh_position(self, *_):
        self.position.setText(timestamp(self.state.position) if self.state.loaded else "—")
        if self.state.frame_override is not None:
            self.set_frame(self.state.frame_override)
        elif not self.state.loaded:
            self.set_frame(None)

    def set_frame(self, index):
        self.frame.setText(f"影格 {index + 1}／{self.state.total_frames}" if index is not None else "")

    def refresh_view(self):
        self.zoom.setText(f"{self.state.zoom:.2g}×")
        extent = max(0, self.state.duration - self.state.visible_span)
        with QSignalBlocker(self.scroll):
            self.scroll.setRange(0, 1_000_000 if extent else 0)
            self.scroll.setPageStep(min(1_000_000, max(1, round(self.state.visible_span * 1_000_000 / max(1, extent)))))
            self.scroll.setValue(round(self.state.visible_start / extent * 1_000_000) if extent else 0)
        self.scroll.setEnabled(bool(extent))

    def refresh_playback(self):
        playing = self.state.playing
        set_icon(self.play, "pause" if playing else "play")
        self.play.setAccessibleName("暫停（空白鍵）" if playing else "播放（空白鍵）")
        self.play.setToolTip(self.play.accessibleName())

    def refresh(self, *_):
        state = self.state
        for control in (self.previous, self.play, self.next, self.speed, self.selected, self.loop, self.zoom_out,
                        self.zoom_in, self.fit_button, self.start_edit, self.end_edit, self.set_start, self.set_end, self.reset):
            control.setEnabled(state.loaded)
        with QSignalBlocker(self.start_edit), QSignalBlocker(self.end_edit):
            self.start_edit.set_range(0, max(0, state.end - 1))
            self.end_edit.set_range(state.start + 1 if state.loaded else 0, state.duration)
            self.start_edit.set_value(state.start)
            self.end_edit.set_value(state.end)
        with QSignalBlocker(self.selected), QSignalBlocker(self.loop), QSignalBlocker(self.speed):
            self.selected.setChecked(state.play_selected_range)
            self.loop.setChecked(state.loop_preview)
            self.speed.setCurrentIndex(SPEEDS.index(state.preview_speed))
        self.duration.setText(f"片段 {timestamp(state.selected_duration)}" if state.loaded else "")
        self.refresh_position()
        self.refresh_view()
        self.refresh_playback()
