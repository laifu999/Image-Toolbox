"""Animation workspace, connected to the existing media service on demand."""

from copy import deepcopy
from pathlib import Path
import time

from PySide6.QtCore import Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QMenu, QSizePolicy, QVBoxLayout, QWidget

from app.animation.controller import MediaBackend, config_key
from app.animation.dependencies import executable, require_python_packages
from app.animation.models import AppSettings, FORMATS, MediaInfo, OutputConfiguration, VIDEO_EXTENSIONS, valid_output_name
from app.animation.timeline_state import TimelineState
from app.config.metrics import GAP, PADDING, SMALL_GAP, metric
from app.core.errors import ProcessingFailure
from app.widgets.common import WorkspaceSplitter, button, label, scroll_area

from .actions import open_location, open_result
from .parameters import AnimationOutput, AnimationParameters
from .preview import DualPreview
from .text import STAGES, media_error, timestamp
from .timeline import TimelinePanel


class AnimationPage(QWidget):
    changed = Signal()

    def __init__(self, stored, output_default=""):
        super().__init__()
        self.settings = AppSettings.from_dict(stored)
        if "output_folder" not in stored:
            self.settings.output_folder = output_default
        self.media = MediaInfo()
        self.state = TimelineState(self)
        self.service = self.disposing = None
        self.active = False
        self.dependency_error = ""
        self.source_generation = None
        self.frame_ticket = 0
        self.frame_pending = False
        self.next_position = None
        self.artifact = None
        self.export_path = None
        self.demo = False
        self.cancelling = False
        self.last_progress = None
        self.work_start = None
        self.fullscreen_state = None

        self.release_timer = QTimer(self)
        self.release_timer.setInterval(40)
        self.release_timer.timeout.connect(self.finish_release)
        self.elapsed_timer = QTimer(self)
        self.elapsed_timer.setInterval(250)
        self.elapsed_timer.timeout.connect(self.render_elapsed)

        layout = QVBoxLayout(self)
        metric(layout, "setContentsMargins", PADDING, PADDING, PADDING, PADDING)
        metric(layout, "setSpacing", SMALL_GAP)
        toolbar = QHBoxLayout()
        metric(toolbar, "setSpacing", SMALL_GAP)
        self.open_button = button("開啟影片…", "folder")
        self.clear_button = button("關閉影片")
        self.filename = label("尚未開啟影片", "muted")
        self.filename.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.fullscreen = button("全螢幕", "fullscreen")
        self.fullscreen.setToolTip("F11 切換全螢幕，Esc 離開")
        self.options = button("更多")
        menu = QMenu(self.options)
        self.demo_action = menu.addAction("播放示範影片")
        self.demo_action.triggered.connect(self.open_demo)
        menu.addAction("重設頁面設定", self.reset_preferences)
        self.options.setMenu(menu)
        toolbar.addWidget(self.open_button)
        toolbar.addWidget(self.clear_button)
        toolbar.addWidget(self.filename, 1)
        toolbar.addWidget(self.fullscreen)
        toolbar.addWidget(self.options)
        layout.addLayout(toolbar)
        self.dependency_row = QWidget()
        row = QHBoxLayout(self.dependency_row)
        row.setContentsMargins(0, 0, 0, 0)
        metric(row, "setSpacing", SMALL_GAP)
        self.dependency_text = label("", "muted", True)
        row.addWidget(self.dependency_text, 1)
        retry = button("重新檢查")
        retry.clicked.connect(self.check_dependencies)
        row.addWidget(retry)
        layout.addWidget(self.dependency_row)
        self.dependency_row.hide()

        central = QWidget()
        metric(central, "setMinimumWidth", 475)
        middle = QVBoxLayout(central)
        middle.setContentsMargins(0, 0, 0, 0)
        metric(middle, "setSpacing", GAP)
        self.preview = DualPreview()
        middle.addWidget(self.preview, 1)
        self.timeline = TimelinePanel(self.state)
        middle.addWidget(self.timeline)
        self.parameters = AnimationParameters(self.settings, self.media)
        self.splitter = WorkspaceSplitter(Qt.Orientation.Horizontal)
        self.media_scroll = scroll_area(central)
        self.media_scroll.setAccessibleName("動圖預覽及時間軸")
        metric(self.media_scroll, "setMinimumSize", 485, 200)
        self.splitter.addWidget(self.media_scroll)
        self.splitter.addWidget(self.parameters)
        self.splitter.setStretchFactor(0, 5)
        self.splitter.setStretchFactor(1, 2)
        self.splitter.setSizes(self.settings.splitter)
        self.splitter.splitterMoved.connect(self.changed)
        layout.addWidget(self.splitter, 1)
        self.output = AnimationOutput(self.settings.output_folder)
        layout.addWidget(self.output)

        self.open_button.clicked.connect(self.open_dialog)
        self.clear_button.clicked.connect(self.clear_source)
        self.fullscreen.clicked.connect(self.toggle_fullscreen)
        self.preview.fileDropped.connect(self.load_source)
        self.timeline.canvas.thumbnailRequested.connect(self.request_thumbnails)
        self.state.positionChanged.connect(self.position_changed)
        self.state.rangeChanged.connect(self.refresh_settings)
        self.state.preferencesChanged.connect(self.save_transport)
        self.parameters.changed.connect(self.parameters_changed)
        self.parameters.preferenceChanged.connect(self.changed)
        self.output.folderChanged.connect(self.change_folder)
        self.output.actionRequested.connect(self.output_action)
        self.output.cancel.clicked.connect(self.cancel)
        self.output.preview.clicked.connect(lambda: self.start_job(False))
        self.output.export.clicked.connect(lambda: self.start_job(True))
        self.restore_transport()
        self.refresh_settings()
        self.refresh_controls()

    def preferences(self):
        state = self.settings.to_dict()
        state["splitter"] = self.splitter.sizes()
        return state

    def save_transport(self):
        self.settings.preview_speed = self.state.preview_speed
        self.settings.loop_preview = self.state.loop_preview
        self.settings.play_selected_range = self.state.play_selected_range
        self.changed.emit()

    def restore_transport(self):
        self.state.preview_speed = self.settings.preview_speed
        self.state.loop_preview = self.settings.loop_preview
        self.state.play_selected_range = self.settings.play_selected_range
        self.timeline.refresh()

    def reset_preferences(self, output_default=None):
        if output_default is None:
            output_default = self.window().settings.data["output"]
        self.settings = AppSettings(output_folder=output_default)
        self.parameters.settings = self.settings
        self.parameters.basic_section.set_expanded(self.settings.basic_expanded)
        self.parameters.advanced_section.set_expanded(self.settings.advanced_expanded)
        self.parameters.source_section.set_expanded(False)
        self.parameters.result_section.set_expanded(False)
        self.output.folder.setText(output_default)
        self.output.name.setText(Path(self.media.path).stem if self.media.path and not self.demo else "")
        self.restore_transport()
        self.state.pause()
        self.state.reset_range()
        self.state.fit()
        self.preview.display_mode.setCurrentIndex(0)
        self.preview.sync.setChecked(True)
        self.preview.fit_all()
        self.splitter.setSizes(self.settings.splitter)
        self.parameters.load()
        self.parameters_changed()

    def change_folder(self, value):
        self.settings.output_folder = value
        self.output.folder.setToolTip(value)
        self.refresh_controls()
        self.changed.emit()

    def apply_global_output(self, old, new):
        if self.settings.output_folder == old:
            self.output.folder.setText(new)

    def activate(self):
        self.active = True
        self.check_dependencies()

    def check_dependencies(self):
        try:
            require_python_packages()
            executable("ffmpeg")
            executable("ffprobe")
        except (OSError, ProcessingFailure) as error:
            self.dependency_error = str(error)
        else:
            self.dependency_error = ""
        self.dependency_text.setText(self.dependency_error)
        self.dependency_row.setVisible(bool(self.dependency_error))
        self.refresh_controls()

    def deactivate(self):
        self.leave_fullscreen()
        if self.active:
            self.active = False
            self.clear_source()

    def release_service(self):
        if self.service is None:
            return
        self.disposing, self.service = self.service, None
        self.disposing.close_async()
        self.release_timer.start()
        self.finish_release()

    def finish_release(self):
        service = self.disposing
        if service is None or not service.shutdown_done.is_set():
            return
        self.disposing = None
        self.release_timer.stop()
        if service.shutdown_error and self.active:
            self.output.set_status("影片已關閉，但部分暫存可能需要稍後清理。")
        service.deleteLater()
        self.refresh_controls()

    def clear_source(self):
        self.state.pause()
        self.release_service()
        self.reset_source_ui()
        self.output.set_status("")
        self.refresh_controls()

    def reset_source_ui(self, reading=False):
        self.frame_pending = False
        self.next_position = None
        self.source_generation = None
        self.frame_ticket += 1
        self.state.set_source()
        self.media = MediaInfo()
        self.demo = False
        self.artifact = None
        self.export_path = None
        self.last_progress = None
        self.work_start = None
        self.cancelling = False
        self.elapsed_timer.stop()
        self.output.times.hide()
        self.output.set_progress(0)
        self.filename.setText("尚未開啟影片")
        self.filename.setToolTip("")
        self.output.name.clear()
        self.preview.clear(reading)
        self.parameters.set_media(self.media)
        self.refresh_settings()

    def service_for_source(self):
        if self.service is not None:
            return self.service
        service = self.service = MediaBackend()
        service.setParent(self)
        events = service.events
        events.sourceReady.connect(self.source_ready)
        events.sourceInvalidated.connect(self.source_invalidated)
        events.frameReady.connect(self.frame_ready)
        events.frameLocated.connect(self.frame_located)
        events.thumbnailsReady.connect(self.thumbnails_ready)
        events.progressUpdated.connect(self.progress_updated)
        events.completed.connect(self.completed)
        events.failed.connect(self.failed)
        events.previewFailed.connect(self.preview_failed)
        events.busyChanged.connect(self.on_busy)
        events.sourceBusyChanged.connect(self.on_busy)
        return service

    def current_signal(self):
        return self.active and self.service is not None and self.sender() is self.service.events

    def open_dialog(self):
        if not self.open_button.isEnabled():
            return
        filters = "影片檔案 (" + " ".join("*" + suffix for suffix in sorted(VIDEO_EXTENSIONS)) + ")"
        path, _filter = QFileDialog.getOpenFileName(self, "開啟影片",
                                                    self.media.path or self.settings.output_folder, filters)
        if path:
            self.load_source(path)

    def load_source(self, path):
        try:
            candidate = Path(path).resolve(strict=True)
            if candidate.suffix.casefold() not in VIDEO_EXTENSIONS or not candidate.is_file():
                raise ValueError("unsupported local video")
        except (OSError, ValueError, RuntimeError):
            self.output.set_status("請選擇可讀取的 MP4、AVI、MOV、MKV、WebM、WMV 或 M4V 影片。")
            return False
        return self.start_source(candidate)

    def open_demo(self):
        return self.start_source(None)

    def start_source(self, path):
        if not self.active or self.dependency_error or self.disposing or self.busy:
            return False
        self.reset_source_ui(reading=True)
        self.demo = path is None
        title = "示範影片" if self.demo else path.name
        self.filename.setText(title)
        self.filename.setToolTip(str(path) if path is not None else "由 FFmpeg 建立並解碼的實際短片")
        self.output.set_status("正在建立示範影片…" if self.demo else "正在讀取影片和建立時間索引…")
        self.start_clock()
        try:
            service = self.service_for_source()
            self.source_generation = service.open_source(path)
        except (OSError, ProcessingFailure) as error:
            self.reset_source_ui()
            self.output.set_status(media_error(str(error)))
            self.refresh_controls()
            return False
        self.refresh_controls()
        return True

    @Slot(object, object)
    def source_ready(self, generation, source):
        if not self.current_signal() or generation != self.source_generation:
            return
        self.media = source.info
        self.preview.views[0].set_pixel_aspect(self.media.display_aspect * self.media.height / self.media.width
                                               if self.media.display_aspect else 1.)
        self.timeline.canvas.set_aspect(self.media.display_aspect)
        self.parameters.set_media(self.media)
        self.output.name.setText("" if self.demo else Path(self.media.path).stem)
        self.state.set_source(self.media.duration_ms, self.media.fps, self.media.total_frames)
        self.state.frame_index = source.index
        self.finish_clock()
        self.output.set_progress(0)
        self.output.set_status("示範影片可播放及裁切。" if self.demo else "可播放影片、選取片段或產生預覽。")
        self.refresh_controls()

    @Slot(object, str)
    def source_invalidated(self, generation, message):
        if self.current_signal() and generation == self.source_generation:
            self.clear_source()
            self.output.set_status(media_error(message))

    def request_thumbnails(self, request):
        if self.active and self.service is not None:
            self.service.request_thumbnails(request)

    @Slot(object, object)
    def thumbnails_ready(self, ticket, frames):
        if self.current_signal():
            self.timeline.canvas.set_thumbnails(ticket, frames)

    def position_changed(self, position):
        # Let a slow pair finish. Keep just the newest clock tick while decoding.
        if self.state.playing and self.frame_pending and self.state.frame_override is None:
            self.next_position = position
        else:
            self.request_frame(position)

    def request_frame(self, position):
        self.next_position = None
        if self.active and self.service is not None and self.state.loaded:
            self.frame_pending = True
            self.frame_ticket += 1
            self.service.request_frame(position, self.frame_ticket, self.artifact is not None and not self.stale,
                                       self.state.frame_override)

    @Slot(object, object, object)
    def frame_ready(self, ticket, original, result):
        if not self.current_signal() or ticket != self.frame_ticket:
            return
        self.preview.views[0].update_frame(original)
        output = self.preview.views[1]
        if result is not None:
            output.set_notice("")
            output.update_frame(result)
        elif self.artifact is not None and not self.stale:
            outside = not self.state.start <= self.state.position <= self.state.end
            output.set_notice("播放位置在輸出片段之外" if outside else "")

    @Slot(object, int)
    def frame_located(self, ticket, index):
        if self.current_signal() and ticket == self.frame_ticket:
            self.timeline.set_frame(index)
            self.frame_pending = False
            if self.next_position is not None:
                self.request_frame(self.next_position)

    @property
    def busy(self):
        return bool(self.service and (self.service.busy or self.service.probing))

    @property
    def stale(self):
        return self.artifact is None or config_key(self.artifact.configuration) != config_key(self.configuration())

    def output_folder(self):
        folder = self.output.folder.text()
        if folder:
            return Path(folder)
        if self.media.path and not self.demo:
            return Path(self.media.path).parent
        return None

    def configuration(self, destination=""):
        return OutputConfiguration(self.media.path, str(destination), self.settings.output_format,
                                   deepcopy(self.settings.current), self.state.start, self.state.end)

    def refresh_settings(self, *_):
        self.output.extension.setText(FORMATS[self.settings.output_format])
        if self.artifact:
            self.preview.views[1].set_notice("設定已變更，請重新產生預覽" if self.stale else "")
        self.parameters.update_result(self.artifact, self.stale, self.state.selected_duration)
        self.request_frame(self.state.position)

    def parameters_changed(self):
        self.refresh_settings()
        self.changed.emit()

    def refresh_controls(self):
        ready = self.active and not self.dependency_error and self.disposing is None
        self.open_button.setEnabled(ready and not self.busy)
        self.demo_action.setEnabled(self.open_button.isEnabled())
        self.clear_button.setEnabled(self.service is not None)
        can_encode = ready and self.state.loaded and not self.busy and not self.demo
        self.output.preview.setEnabled(can_encode)
        self.output.export.setEnabled(can_encode)
        self.output.cancel.setEnabled(self.active and self.busy and not self.cancelling)
        self.output.result_actions.setEnabled(self.export_path is not None)
        self.output.open_folder.setEnabled(self.output_folder() is not None)

    def start_job(self, export):
        if not (self.output.export if export else self.output.preview).isEnabled():
            return False
        destination = ""
        if export:
            folder = self.output_folder()
            name = self.output.name.text() or Path(self.media.path).stem
            if not valid_output_name(name):
                self.output.set_status("請輸入有效檔名。副檔名會依格式自動加入。")
                return False
            if folder is None or not folder.is_dir():
                self.output.set_status("請選擇有效的輸出資料夾。")
                return False
            destination = folder / (name + FORMATS[self.settings.output_format])
        self.state.pause()
        self.output.set_progress(0)
        self.output.set_status("準備匯出…" if export else "準備編碼預覽…")
        self.start_clock()
        try:
            (self.service.export if export else self.service.generate_preview)(self.configuration(destination))
        except (OSError, ProcessingFailure) as error:
            self.finish_clock()
            self.output.set_status(media_error(str(error)))
            return False
        self.refresh_controls()
        return True

    def cancel(self):
        if self.busy and not self.cancelling:
            self.cancelling = True
            self.service.cancel()
            self.output.set_status("正在取消並清理暫存…")
            self.refresh_controls()

    @Slot(bool)
    def on_busy(self, _value):
        if self.current_signal():
            if not self.busy:
                self.cancelling = False
            self.refresh_controls()

    def start_clock(self):
        self.work_start = time.monotonic()
        self.last_progress = None
        self.output.times.show()
        self.elapsed_timer.start()
        self.render_elapsed()

    def finish_clock(self):
        self.render_elapsed()
        self.elapsed_timer.stop()
        self.work_start = None

    def render_elapsed(self):
        if self.work_start is None:
            return
        elapsed = time.monotonic() - self.work_start
        last = self.last_progress
        remaining = last.remaining_seconds if last else None
        eta = timestamp(remaining * 1000)[:-4] if remaining is not None else "估算中"
        rate = f"　{last.encoding_fps:.1f} FPS" if last and last.encoding_fps else ""
        self.output.times.setText(f"耗時 {timestamp(elapsed * 1000)[:-4]}　剩餘 {eta}{rate}")

    @Slot(object)
    def progress_updated(self, progress):
        if not self.current_signal():
            return
        self.last_progress = progress
        self.output.set_progress(progress.overall_percent, progress.stage_fraction)
        if not self.cancelling:
            stage = STAGES.get(progress.stage, "處理動圖")
            count = f"　{progress.done}／{progress.total}" if progress.total else ""
            self.output.set_status(stage + count)
        self.render_elapsed()

    @Slot(str, object)
    def completed(self, kind, artifact):
        if not self.current_signal():
            return
        self.artifact = artifact
        self.preview.views[1].set_pixel_aspect(artifact.result.get("pixel_aspect", 1.))
        if kind == "export":
            self.export_path = Path(artifact.result["export_path"])
            self.output.set_status(f"已匯出 {self.export_path.name}")
        else:
            self.output.set_status("實際輸出預覽已完成。")
        self.output.set_progress(100, 1.)
        self.finish_clock()
        self.refresh_settings()
        self.refresh_controls()

    @Slot(str)
    def failed(self, message):
        if self.current_signal():
            if not self.state.loaded:
                self.preview.clear()
                self.filename.setText("未開啟影片")
            self.finish_clock()
            self.output.times.hide()
            self.output.set_progress(0)
            self.output.set_status(media_error(message))
            self.refresh_controls()

    @Slot(str)
    def preview_failed(self, message):
        if self.current_signal():
            self.frame_pending = False
            self.next_position = None
            self.preview.views[1].set_notice(media_error(message))

    def output_action(self, action):
        try:
            if action == "location":
                folder = self.output_folder()
                if folder is not None:
                    open_location(folder)
            elif self.export_path is not None:
                open_result(self.export_path, action)
        except OSError as error:
            self.output.set_status(str(error))

    def toggle_fullscreen(self):
        window = self.window()
        if self.fullscreen_state is not None:
            self.leave_fullscreen()
        else:
            self.fullscreen_state = window.windowState()
            window.setWindowState(self.fullscreen_state | Qt.WindowState.WindowFullScreen)
            self.fullscreen.setText("離開全螢幕")

    def leave_fullscreen(self):
        if self.fullscreen_state is not None:
            self.window().setWindowState(self.fullscreen_state)
            self.fullscreen_state = None
            self.fullscreen.setText("全螢幕")

    def handle_key(self, event, editing):
        key, modifiers = event.key(), event.modifiers()
        if key == Qt.Key.Key_Escape and modifiers == Qt.KeyboardModifier.NoModifier:
            if self.fullscreen_state is not None:
                self.leave_fullscreen()
                return True
            if self.busy:
                self.cancel()
                return True
        if editing:
            return False
        if modifiers == Qt.KeyboardModifier.ControlModifier:
            if key == Qt.Key.Key_O:
                self.open_dialog()
                return True
            if key == Qt.Key.Key_S:
                self.start_job(True)
                return True
        if modifiers != Qt.KeyboardModifier.NoModifier:
            return False
        if key == Qt.Key.Key_F11:
            if not event.isAutoRepeat():
                self.toggle_fullscreen()
            return True
        if not self.state.loaded:
            return False
        if key == Qt.Key.Key_Space:
            if not event.isAutoRepeat():
                self.state.toggle_play()
            return True
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self.state.step(-1 if key == Qt.Key.Key_Left else 1)
            return True
        return False
