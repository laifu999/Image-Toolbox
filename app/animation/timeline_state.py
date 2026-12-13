"""Shared source-millisecond state. No media reads or processing.

The selected interval is [start, end); seeking can reach the source end.
Python integers avoid Qt slider's 32-bit millisecond limit on long sources.
"""
from math import isfinite
from PySide6.QtCore import QObject, Signal, QTimer, QElapsedTimer


class TimelineState(QObject):
    sourceChanged = Signal()
    positionChanged = Signal(object)
    rangeChanged = Signal(object, object)
    viewChanged = Signal()
    playbackChanged = Signal()
    preferencesChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.duration = self.position = self.start = self.end = 0
        self.fps = self.total_frames = None
        self.simulated = False
        self.source_generation = 0
        self.frame_index = None
        self.frame_override = None
        self.visible_start = self.visible_span = 0.
        self.preview_speed = 1.
        self.play_selected_range = False
        self.loop_preview = True
        self.playing = False
        self._fractional_position = 0.
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.elapsed = QElapsedTimer()
        self.timer.timeout.connect(self._tick)

    def _tick(self):
        now = self.elapsed.nsecsElapsed()
        self.advance((now - self._last_tick_ns) / 1_000_000)
        self._last_tick_ns = now

    loaded = property(lambda self: self.duration > 0)
    selected_duration = property(lambda self: self.end - self.start)
    visible_end = property(lambda self: self.visible_start + self.visible_span)
    zoom = property(lambda self: self.duration / self.visible_span if self.visible_span else 1.)
    preview_range = property(lambda self: (self.start, self.end) if self.play_selected_range else (0, self.duration))

    def set_source(self, duration=None, fps=None, frames=None, simulated=False):
        self.pause()
        self.frame_index = None
        self.frame_override = None
        self.duration = max(0, int(duration or 0))
        self.start, self.end, self.position = 0, self.duration, 0
        self._fractional_position = 0.
        self.fps = fps if fps and isfinite(fps) and fps > 0 else None
        self.total_frames = max(1, int(frames)) if frames and frames > 0 else None
        self.simulated = bool(simulated and self.loaded)
        self.source_generation += 1
        self.visible_start, self.visible_span = 0., float(self.duration)
        self.sourceChanged.emit()
        self.rangeChanged.emit(self.start, self.end)
        self.positionChanged.emit(0)
        self.viewChanged.emit()

    def set_position(self, position):
        self.frame_override = None
        self.position = max(0, min(self.duration, round(position)))
        self._fractional_position = float(self.position)
        self.positionChanged.emit(self.position)

    def seek(self, position):
        self.pause()
        self.set_position(position)

    def set_trim(self, start, end):
        if not self.loaded:
            return
        start = max(0, min(self.duration - 1, round(start)))
        end = max(start + 1, min(self.duration, round(end)))
        if (start, end) != (self.start, self.end):
            self.start, self.end = start, end
            if self.playing and self.play_selected_range and not start <= self.position < end:
                self.set_position(start)
            self.rangeChanged.emit(start, end)

    def set_start(self, value, seek=False):
        if self.loaded:
            self.set_trim(min(round(value), self.end - 1), self.end)
            if seek:
                self.seek(self.start)

    def set_end(self, value, seek=False):
        if self.loaded:
            self.set_trim(self.start, max(round(value), self.start + 1))
            if seek:
                self.seek(self.end)

    def reset_range(self):
        self.set_trim(0, self.duration)

    def set_speed(self, speed):
        if isfinite(speed) and speed > 0:
            self.preview_speed = float(speed)
            self.preferencesChanged.emit()

    def set_play_selected(self, enabled):
        self.play_selected_range = bool(enabled)
        if self.playing and not self.preview_range[0] <= self.position < self.preview_range[1]:
            self.set_position(self.preview_range[0])
        self.preferencesChanged.emit()

    def set_loop_preview(self, enabled):
        self.loop_preview = bool(enabled)
        self.preferencesChanged.emit()

    def toggle_play(self):
        if self.playing:
            self.pause()
        elif self.loaded:
            start, end = self.preview_range
            if not start <= self.position < end:
                self.set_position(start)
            self.playing = True
            self._last_tick_ns = 0
            self.elapsed.start()
            self.timer.start()
            self.playbackChanged.emit()

    def pause(self):
        self.timer.stop()
        if self.playing:
            self.playing = False
            self.playbackChanged.emit()

    def advance(self, elapsed_ms):
        """Deterministic transport update. QTimer supplies measured elapsed time."""
        if not self.playing or not self.loaded:
            return
        start, end = self.preview_range
        position = self._fractional_position + max(0, elapsed_ms) * self.preview_speed
        if position >= end:
            if self.loop_preview:
                position = start + (position - start) % (end - start)
            else:
                self.set_position(end)
                self.pause()
                self.ensure_position_visible()
                return
        self.position = max(start, min(end - 1, round(position)))
        self.frame_override = None
        self._fractional_position = position
        self.positionChanged.emit(self.position)
        self.ensure_position_visible()

    def step(self, direction):
        if not self.loaded or not self.fps:
            return
        self.pause()
        if self.frame_index is not None:
            index = self.frame_override if self.frame_override is not None else self.frame_index.position(self.position)[0]
            row = self.frame_index.at(index + direction)
            self.position = round(row[2]*1000)
            self._fractional_position = float(self.position)
            self.frame_override = row[0]
            self.positionChanged.emit(self.position)
            self.ensure_position_visible()
            return
        frame = round(self.position * self.fps / 1000)
        self.set_position(round((frame + direction) * 1000 / self.fps))
        self.ensure_position_visible()

    def set_view(self, start, span):
        if not self.loaded:
            return
        span = max(1., min(float(self.duration), float(span)))
        start = max(0., min(float(self.duration) - span, float(start)))
        if (start, span) != (self.visible_start, self.visible_span):
            self.visible_start, self.visible_span = start, span
            self.viewChanged.emit()

    def zoom_by(self, factor, anchor_ratio=.5):
        if self.loaded and factor > 0:
            anchor_ratio = max(0., min(1., anchor_ratio))
            anchor = self.visible_start + self.visible_span * anchor_ratio
            span = max(1., min(self.duration, self.visible_span / factor))
            self.set_view(anchor - span * anchor_ratio, span)

    def pan(self, delta_ms):
        self.set_view(self.visible_start + delta_ms, self.visible_span)

    def fit(self):
        self.set_view(0., self.duration)

    def ensure_position_visible(self):
        if self.position < self.visible_start:
            self.set_view(self.position, self.visible_span)
        elif self.position > self.visible_end:
            self.set_view(self.position - self.visible_span * .8, self.visible_span)
