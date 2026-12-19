from pathlib import Path
from threading import Event
from weakref import WeakKeyDictionary

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, QRunnable, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QHBoxLayout, QMessageBox, QSlider, QVBoxLayout, QWidget,
)

from app.config.metrics import SMALL_GAP, TIGHT_GAP, metric
from app.core.transparency_batch import ANIMATION_FORMATS, KEEP, inspect_media, plan_batch, process_entry
from app.core.transparency import KeyOptions
from app.core.transparency_animation import capabilities
from app.widgets.icons import set_icon
from app.workers.transparency import FramePreviewJob, FrameSession, KeyPreviewJob
from app.ui.pages.processing_page import ImageProcessingPage
from app.ui.pages.tool_page import Tool
from app.widgets.common import button, label, line, tool_button
from app.widgets.file_list import FileList, FileModel
from app.widgets.parameters import Parameters, combo
from app.widgets.preview import Preview


def disabled(control, reason="目前僅供檢視介面"):
    control.setEnabled(False)
    control.setToolTip(reason)
    return control


def row():
    layout = QHBoxLayout()
    metric(layout, "setSpacing", SMALL_GAP)
    return layout


def group(form, title):
    widget = QWidget()
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    metric(layout, "setSpacing", SMALL_GAP)
    layout.addWidget(line())
    layout.addWidget(label(title, "subheading"))
    form.addWidget(widget)
    return widget, layout


def slider(layout, title, maximum, initial, unit=" px"):
    heading = row()
    heading.addWidget(label(title), 1)
    value = label("", "muted")
    heading.addWidget(value)
    layout.addLayout(heading)
    control = QSlider(Qt.Orientation.Horizontal)
    control.setAccessibleName(title)
    control.setRange(0, maximum)
    control.valueChanged.connect(lambda n: value.setText(f"{n}{unit}"))
    control.setValue(initial)
    value.setText(f"{initial}{unit}")
    layout.addWidget(control)
    return control


def color_field(layout, title, initial, picker=None, changed=None):
    layout.addWidget(label(title, "muted"))
    controls = row()
    swatch = button("")
    swatch.setObjectName("transparencySwatch")
    metric(swatch, "setFixedSize", 36, 28)
    swatch.setAccessibleName(title)
    code = label(initial)
    code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

    def set_color(color):
        code.setText(color)
        swatch.setStyleSheet(f"QPushButton#transparencySwatch {{ background-color: {color}; }}")
        swatch.setToolTip(f"選擇{title} · {color}")
        if changed is not None:
            changed.emit()

    def choose():
        # Inherit the window theme without inheriting the swatch's background.
        color = QColorDialog.getColor(
            QColor(code.text()), swatch.window(), title,
            QColorDialog.ColorDialogOption.DontUseNativeDialog,
        )
        if color.isValid():
            set_color(color.name().upper())

    set_color(initial)
    swatch.clicked.connect(choose)
    controls.addWidget(swatch)
    controls.addWidget(code, 1)
    if picker is not None:
        controls.addWidget(picker)
    layout.addLayout(controls)
    return code, set_color


class TransparencyParameters(Parameters):
    color_changed = Signal()

    def __init__(self, defaults):
        super().__init__()
        self.section("處理模式")
        self.form.addWidget(label("操作方式", "muted"))
        self.mode = combo(["指定顏色去背", "裁切透明區域", "透明背景填色", "去背邊緣修正"])
        self.mode.setAccessibleName("操作方式")
        self.form.addWidget(self.mode)

        self.remove_group, remove = group(self.form, "去背設定")
        self.pick = button("取色", "pipette")
        self.background, self.set_color = color_field(remove, "背景顏色", "#FFFFFF", self.pick, self.color_changed)
        self.tolerance = slider(remove, "顏色容差", 100, 25, "")
        self.connected = QCheckBox("僅移除相連背景")
        self.connected.setChecked(True)
        remove.addWidget(self.connected)

        self.edge_group, edges = group(self.form, "邊緣設定")
        self.feather = slider(edges, "邊緣柔化", 10, 1)
        self.shrink = slider(edges, "邊緣收縮", 5, 0)
        self.crop_group, crop = group(self.form, "裁切設定")
        self.padding = slider(crop, "保留邊距", 60, 12)
        self.fill_group, fill = group(self.form, "填色設定")
        self.fill_color, self.set_fill = color_field(fill, "填入顏色", "#F4DFBA", changed=self.color_changed)

        self.animation_group, animation = group(self.form, "動圖設定")
        for title in ("套用去背設定至所有影格", "保留原始影格延遲", "保留原始循環設定"):
            check = QCheckBox(title)
            check.setChecked(True)
            animation.addWidget(disabled(check, "動圖處理的固定設定"))

        self.section("輸出規格")
        self.static_caption = label("靜態圖片格式", "muted")
        self.animation_caption = label("動圖格式", "muted")
        self.mixed = False
        self.static_format = combo(["PNG", "WebP", "TIFF", "JPEG"])
        self.animation_format = combo([KEEP, *ANIMATION_FORMATS.values()])
        self.errors = capabilities()
        for name, reason in self.errors.items():
            item = self.animation_format.model().item(self.animation_format.findText(name))
            item.setEnabled(False)
            item.setToolTip(reason)
        for caption, field in ((self.static_caption, self.static_format),
                               (self.animation_caption, self.animation_format)):
            field.setAccessibleName(caption.text())
            self.form.addWidget(caption)
            self.form.addWidget(field)
        self.note = label("", "muted", True)
        self.form.addWidget(self.note)
        self.form.addWidget(line())
        self.live = QCheckBox("即時預覽")
        self.live.setChecked(True)
        self.form.addWidget(self.live)
        self.refresh = button("更新預覽")
        self.form.addWidget(self.refresh)
        self.key_hint = label("依 RGB 色距去背，複雜背景或與背景相連的同色區域可能誤刪。", "muted", True)
        self.form.addWidget(self.key_hint)
        self.set_animation(None)
        for name in ("mode", "tolerance", "connected", "feather", "shrink", "padding",
                     "static_format", "animation_format", "live"):
            field = getattr(self, name)
            self.bind(field, name, field.text() if isinstance(field, QCheckBox) else field.accessibleName())
        self.color_changed.connect(self.notify)
        self.form.addStretch()

    def values(self):
        return dict(super().values(), background=self.background.text(), fill=self.fill_color.text())

    def set_values(self, values):
        if not isinstance(values, dict) or not values:
            return
        self.restoring = True
        try:
            for key in ("tolerance", "feather", "shrink", "padding"):
                value = values.get(key)
                if type(value) is int:
                    field = self.fields[key]
                    field.setValue(max(field.minimum(), min(field.maximum(), value)))
            for key, setter in (("background", self.set_color), ("fill", self.set_fill)):
                color = values.get(key)
                if isinstance(color, str) and len(color) == 7 and color.startswith("#") and QColor(color).isValid():
                    setter(QColor(color).name().upper())
        finally:
            self.restoring = False
        super().set_values(values)

    def animation_output(self):
        name = self.animation_format.currentText()
        return self.source_format if name == KEEP else name

    def options(self, folder, *, preview=False):
        return KeyOptions(QColor(self.background.text()).getRgb()[:3], self.tolerance.value(),
                          self.connected.isChecked(),
                          self.animation_output() if preview and self.animated else self.static_format.currentText(),
                          Path(folder.strip()) if folder.strip() else None,
                          mode=("remove", "crop", "fill", "edge")[self.mode.currentIndex()],
                          feather=self.feather.value(), shrink=self.shrink.value(),
                          padding=self.padding.value(), fill=QColor(self.fill_color.text()).getRgb()[:3])

    def set_animation(self, source_format):
        self.source_format = source_format
        self.animated = bool(source_format)
        self.update_controls()

    def update_controls(self):
        mode = self.mode.currentIndex()
        self.animation_group.setVisible(self.animated)
        for field in (self.static_caption, self.static_format):
            field.setVisible(self.mixed or not self.animated)
        for field in (self.animation_caption, self.animation_format):
            field.setVisible(self.mixed or self.animated)
        self.remove_group.setVisible(mode == 0)
        self.key_hint.setVisible(mode == 0)
        self.edge_group.setVisible(mode in (0, 3))
        self.crop_group.setVisible(mode == 1)
        self.fill_group.setVisible(mode == 2)
        self.static_format.model().item(3).setEnabled(mode == 2)
        if mode != 2 and self.static_format.currentText() == "JPEG":
            with QSignalBlocker(self.static_format):
                self.static_format.setCurrentIndex(0)
        if (self.animated or self.mixed) and self.animation_output() == "GIF":
            note = "GIF 僅支援全透明或不透明像素（Alpha 門檻 128），延遲精度為 10 ms。"
        elif mode == 2:
            note = "填色後的背景為不透明純色。"
        elif self.animated:
            note = "支援多階透明度。"
        else:
            note = "JPEG 不支援透明度，僅限填色模式使用。"
        if self.animated or self.mixed:
            note += " 播放器可能調整極短延遲。"
            if self.animation_output() == "動態 WebP":
                note += " WebP 延遲精度為 1 ms。"
            if self.errors:
                note += " " + " ".join(self.errors.values())
        if self.mixed:
            note = "靜態圖片與動圖分別輸出，共用處理參數。" + note
        self.note.setText(note)


TRANSPARENCY = Tool("transparency", "透明背景處理", "圖片與動圖去背、裁切透明區域、填色或修正邊緣。", "eraser",
                    TransparencyParameters)


class TransparencyPreview(Preview):
    def __init__(self, mode):
        super().__init__(mode)
        self.original_layout.removeWidget(self.details)
        source = row()
        source.addWidget(self.details, 1)
        self.pick = button("滴管取色", "pipette")
        source.addWidget(self.pick)
        self.original_layout.addLayout(source)

        self.timeline = QWidget()
        layout = QVBoxLayout(self.timeline)
        layout.setContentsMargins(0, 0, 0, 0)
        metric(layout, "setSpacing", TIGHT_GAP)
        controls = row()
        self.buttons = []
        for icon, title in (("step_back", "上一幀"), ("play", "播放／暫停"), ("step_next", "下一幀")):
            self.buttons.append(tool_button(icon, title))
            controls.addWidget(self.buttons[-1])
        self.frame = label("", "muted", True)
        controls.addWidget(self.frame, 1)
        layout.addLayout(controls)
        self.position = QSlider(Qt.Orientation.Horizontal)
        self.position.setAccessibleName("影格位置")
        layout.addWidget(self.position)
        self.original_layout.addWidget(self.timeline)
        self.timeline.hide()

        self.result_layout.removeWidget(self.result_details)
        result = row()
        result.addWidget(self.result_details, 1)
        self.background = combo(["棋盤格", "白色", "黑色"])
        self.background.setAccessibleName("原圖與結果預覽背景")
        self.background.setToolTip("只變更原圖與結果的檢視背景，不影響輸出")
        metric(self.background, "setMinimumWidth", 92)
        self.background.currentIndexChanged.connect(self.change_background)
        result.addWidget(self.background)
        self.result_layout.addLayout(result)

    def change_background(self, index):
        color = (None, QColor("white"), QColor("black"))[index]
        for canvas in (self.canvas, self.result_canvas):
            canvas.preview_background = color
            canvas.update()

    def set_frames(self, count):
        self.timeline.setVisible(count > 0)
        if count:
            self.position.blockSignals(True)
            self.position.setRange(1, count)
            self.position.setValue(1)
            self.position.blockSignals(False)
            self.frame.setText(f"正在讀取 · 共 {count} 幀")


class TransparencyModel(FileModel):
    HEADERS = ("檔案名稱", "格式", "解析度", "狀態")

    def __init__(self, parent, reorderable):
        super().__init__(parent, reorderable)
        self.media = WeakKeyDictionary()

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and index.column() == 1 and role in (
            Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole,
        ):
            info = self.media.get(self.entries[index.row()])
            if not info:
                return "—"
            return f"{info.name} · {info.count} 幀" if info.count else info.name
        return super().data(index, role)


class TransparencyFiles(FileList):
    model_type = TransparencyModel

    def __init__(self, allowed, **kwargs):
        super().__init__(allowed | {".apng"}, **kwargs)


class MediaSignals(QObject):
    ready = Signal(object, object)


class MediaInfoJob(QRunnable):
    """Read display metadata off the UI thread. GIF frame counting may scan the file."""

    def __init__(self, entry):
        super().__init__()
        self.entry = entry
        self.signals = MediaSignals()

    def run(self):
        self.signals.ready.emit(self.entry, inspect_media(self.entry.path))


class TransparencyPage(ImageProcessingPage):
    process = staticmethod(process_entry)
    file_list_type = TransparencyFiles
    preview_type = TransparencyPreview

    def __init__(self, tool, defaults, pool, preview_cache):
        super().__init__(tool, defaults, pool, preview_cache)
        self.session = None
        self.playing = False
        self.frame_index = 0
        self.displayed = -1
        self.play_timer = QTimer(self)
        self.play_timer.setSingleShot(True)
        self.play_timer.timeout.connect(lambda: self.step(1))
        previous, play, following = self.preview.buttons
        previous.clicked.connect(lambda: self.step(-1, True))
        following.clicked.connect(lambda: self.step(1, True))
        play.clicked.connect(self.toggle_play)
        self.preview.position.valueChanged.connect(self.seek_frame)
        self.generation = 0
        self.show_export = False
        self.stop_preview = Event()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.render)
        self.pending_info = set()
        self.preview.canvas.installEventFilter(self)
        self.picking = False
        params = self.parameters
        for control in (params.pick, self.preview.pick):
            control.setCheckable(True)
            control.clicked.connect(self.set_picking)
        params.changed.connect(self.update_actions)
        params.changed.connect(self.invalidate)
        params.refresh.clicked.connect(self.render)
        self.files.updated.connect(self.list_updated)
        self.update_actions()

    def list_updated(self):
        model = self.files.model
        self.pending_info.intersection_update(model.rows_by_entry)
        for entry in model.entries:
            self.request_info(entry)
        self.update_formats()
        self.output.progress.setRange(0, max(1, model.rowCount()))
        self.output.progress.setValue(0)
        self.output.progress.setToolTip("尚未開始處理")
        self.output.counts.setText("成功 0　失敗 0　略過 0")

    def update_formats(self):
        if not self.pending_info:
            model = self.files.model
            kinds = {bool(model.media[e].count) for e in model.entries if model.media.get(e)}
            self.parameters.mixed = len(kinds) == 2
            self.parameters.update_controls()
        self.update_actions()

    def is_static(self):
        entry = self.preview.entry
        info = self.files.model.media.get(entry) if entry else None
        return bool(info and not info.error and not info.count)

    def has_options(self):
        return bool(self.files.model.entries) and not self.pending_info

    def batch_options(self):
        params = self.parameters
        model = self.files.model
        settings = params.options(self.output.field.text())
        batch = plan_batch(settings, params.animation_format.currentText(),
                           ((e.path, model.media[e]) for e in model.entries), params.errors)
        if batch.skipped:
            reasons = [f"{path.name}：{reason}" for path, reason in batch.skipped.items()]
            details = "\n".join(reasons[:5])
            if len(reasons) > 5:
                details += f"\n另有 {len(reasons)-5} 個檔案"
            if not batch.formats:
                QMessageBox.warning(self, "無法處理清單", details)
                return None
            answer = QMessageBox.question(self, "部分檔案無法處理",
                f"{details}\n\n是否略過這 {len(reasons)} 個檔案並處理其餘檔案？")
            if answer != QMessageBox.StandardButton.Yes:
                return None
        return batch

    def update_actions(self):
        ready = (self.is_static() or self.session is not None) and self.batch is None
        self.preview.timeline.setEnabled(ready)
        self.parameters.refresh.setEnabled(ready)
        can_pick = (ready and self.parameters.mode.currentIndex() == 0 and not self.preview.canvas.image.isNull()
                    and (not self.session or self.displayed == self.frame_index))
        for control in (self.parameters.pick, self.preview.pick):
            control.setEnabled(can_pick)
        if not can_pick:
            self.set_picking(False)
        self.refresh_start()
        if self.batch is None:
            self.output.start.setToolTip("正在讀取檔案資訊…" if self.pending_info else "處理清單內全部圖片及動圖")

    def set_picking(self, enabled):
        if enabled:
            self.pause()
        self.picking = enabled
        for control in (self.parameters.pick, self.preview.pick):
            control.setChecked(enabled)
        self.preview.canvas.setCursor(Qt.CursorShape.CrossCursor if enabled else Qt.CursorShape.ArrowCursor)

    def eventFilter(self, target, event):
        if self.picking and event.type() == QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.RightButton:
                self.set_picking(False)
                return True
            if event.button() == Qt.MouseButton.LeftButton:
                # Both positions are logical widget coordinates, including on high-DPI displays.
                rect = self.preview.canvas.image_rect()
                pos = event.position()
                if not rect.isEmpty() and rect.contains(pos):
                    x = (pos.x() - rect.left()) / rect.width()
                    y = (pos.y() - rect.top()) / rect.height()
                    if 0 <= x < 1 and 0 <= y < 1:
                        self.set_picking(False)
                        self.request_render((x, y))
                return True
        return super().eventFilter(target, event)

    def pause(self):
        self.play_timer.stop()
        self.playing = False
        set_icon(self.preview.buttons[1], "play")

    def toggle_play(self):
        if self.playing:
            self.pause()
        elif self.session:
            self.set_picking(False)
            self.playing = True
            set_icon(self.preview.buttons[1], "pause")
            self.render()

    def step(self, offset, manual=False):
        if manual:
            self.pause()
        if self.session:
            self.frame_index = (self.frame_index + offset) % self.preview.position.maximum()
            self.render()

    def seek_frame(self, number):
        self.pause()
        self.frame_index = number - 1
        self.cancel_render()
        self.update_actions()
        self.timer.start(45)

    def show_frame(self, value):
        source, size, result, output_size, delay, note, index = value
        self.displayed = index
        self.preview.canvas.show_image(source, QSize(*size), "")
        self.preview.details.setText(f"{size[0]} × {size[1]} px")
        self.preview.result_canvas.show_image(result, QSize(*output_size), "")
        self.preview.result_details.setText(f"{output_size[0]} × {output_size[1]} px  {note}")
        self.preview.result_details.show()
        slider = self.preview.position
        slider.blockSignals(True)
        slider.setValue(index + 1)
        slider.blockSignals(False)
        ms = float(delay * 1000) if delay is not None else None
        timing = f"{ms:g} ms" if ms is not None else "— ms"
        self.preview.frame.setText(f"第 {index+1} / {slider.maximum()} 幀 · {timing}")
        self.update_actions()
        if self.playing:
            self.play_timer.start(max(10, round(ms or 0)))

    def cancel_render(self):
        self.show_export = False
        self.timer.stop()
        self.stop_preview.set()
        self.generation += 1

    def invalidate(self):
        self.pause()
        self.cancel_render()
        if (not self.session and not self.is_static()) or self.batch is not None:
            return
        self.preview.result_details.setText("預覽目前檔案，開始處理會套用至整份清單")
        self.preview.result_details.show()
        live = self.parameters.live.isChecked()
        self.preview.result_canvas.show_image(QImage(), QSize(), "正在預覽…" if live else "請按「更新預覽」")
        if live:
            self.timer.start(200)

    def render(self):
        self.request_render(None)

    def request_render(self, point):
        if (not self.session and not self.is_static()) or self.batch is not None:
            return
        self.cancel_render()
        self.stop_preview = Event()
        if self.session:
            self.play_timer.stop()
            self.update_actions()
            job = FramePreviewJob(self.generation, self.session, self.parameters.options("", preview=True),
                                  point, self.stop_preview, self.frame_index)
            job.signals.ready.connect(self.render_ready)
            self.pool.start(job, 3)
            return
        self.preview.result_canvas.show_image(QImage(), QSize(), "正在取色…" if point else "正在預覽…")
        job = KeyPreviewJob(self.generation, self.preview.entry.path, self.parameters.options("", preview=True),
                            point, self.stop_preview)
        job.signals.ready.connect(self.render_ready)
        self.pool.start(job, 3)

    @Slot(int, object, str)
    def render_ready(self, generation, value, message):
        if generation != self.generation:
            return
        if message:
            self.pause()
            self.preview.result_canvas.show_image(QImage(), QSize(), message)
        elif value is None:
            return
        elif len(value) == 7:
            self.show_frame(value)
        elif len(value) == 3:
            self.parameters.set_color("#%02X%02X%02X" % value)
        else:
            image, size, mode, note = value
            self.preview.result_canvas.show_image(image, QSize(*size), "")
            detail = "不透明填色" if mode == "fill" else "RGBA"
            if note:
                detail += f"\n{note}"
            self.preview.result_details.setText(f"{size[0]} × {size[1]} px · {detail}")
            self.preview.result_details.show()

    def display_preview(self, token, image, size):
        if self.session or (token[0] == "output" and not self.show_export):
            return
        super().display_preview(token, image, size)
        self.update_actions()

    def start(self):
        if self.has_options() and self.batch is None:
            super().start()
            if self.batch is not None:
                for widget in self.output.location_widgets:
                    widget.setEnabled(False)
                self.pause()
                self.cancel_render()
                self.update_actions()

    @Slot()
    def batch_finished(self):
        # Let the shared output preview display the actual file until settings change.
        self.show_export = True
        super().batch_finished()
        for widget in self.output.location_widgets:
            widget.setEnabled(True)
        if self.session and self.displayed < 0 and self.preview.entry.result and self.preview.entry.result.output:
            self.render()
        self.update_actions()

    def queue_preview(self, token, path):
        if token[0] == "output" and not getattr(token[2], "copyable", True):
            self.preview.result_canvas.show_image(QImage(), QSize(), "動圖已輸出，按更新預覽可繼續檢視")
            return
        super().queue_preview(token, path)

    def queue_thumbnail(self, token):
        super().queue_thumbnail(token)
        self.request_info(token[0])

    def request_info(self, entry):
        media = self.files.model.media
        if entry not in media:
            self.pending_info.add(entry)
            media[entry] = None
            job = MediaInfoJob(entry)
            job.signals.ready.connect(self.info_ready)
            self.pool.start(job, 1 if entry is self.preview.entry else 0)

    @Slot(object, object)
    def info_ready(self, entry, info):
        model = self.files.model
        if entry not in model.rows_by_entry:
            return
        self.pending_info.discard(entry)
        model.media[entry] = info
        if info.error:
            entry.status = "無法處理"
            entry.reason = f"{entry.path.name}：{info.error}"
        model.refresh_entry(entry, 1, 3)
        if not self.pending_info:
            self.update_formats()
        if entry is self.preview.entry:
            self.show_media(info)

    def select_file(self, entry):
        if entry is self.preview.entry:
            return
        self.pause()
        self.cancel_render()
        self.session = None
        self.set_picking(False)
        super().select_file(entry)
        if entry:
            self.request_info(entry)
        self.show_media(self.files.model.media.get(entry) if entry else None)

    def show_media(self, info):
        count = info.count if info else 0
        self.frame_index = 0
        self.displayed = -1
        self.session = FrameSession(self.preview.entry.path) if count else None
        self.parameters.set_animation(info.name if count else None)
        self.preview.set_frames(count)
        self.update_actions()
        entry = self.preview.entry
        if entry and (self.batch is not None or (entry.result and not entry.result.output)):
            self.show_result(entry)
            if count:
                self.preview.frame.setText(f"共 {count} 幀")
        elif info and info.error:
            self.preview.result_canvas.show_image(QImage(), QSize(), info.error)
        elif count:
            self.preview.canvas.show_image(QImage(), QSize(), "正在載入影格…")
            self.preview.result_canvas.show_image(QImage(), QSize(), "正在載入影格…")
            self.render()
        elif self.preview.entry and self.batch is None:
            self.invalidate()
