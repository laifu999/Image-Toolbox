"""Output settings and commands using the image workspace controls."""

from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QHBoxLayout, QLineEdit, QMenu, QProgressBar,
    QSizePolicy, QVBoxLayout, QWidget,
)

from app.animation.models import FPS_CHOICES, FORMATS, RESOLUTIONS, SPEEDS, output_resolution, target_fps
from app.config.metrics import GAP, SMALL_GAP, TIGHT_GAP, metric
from app.utils.media import file_size
from app.widgets.common import button, label, line, scroll_area, section
from app.widgets.output import folder_field
from app.widgets.parameters import Parameters, combo, spin

from .text import timestamp

LABELS = {
    "Original": "原始", "Custom": "自訂", "WebP": "動態 WebP",
    "Infinite": "無限循環", "Play Once": "播放一次",
    "Maximum Quality": "最高畫質", "Standard Quality": "標準畫質",
    "Global Palette": "全域色盤", "Per-Frame Palette": "每格色盤",
    "None": "無抖色", "Fast": "快速", "Balanced": "平衡", "Maximum": "最大壓縮",
    "Lossless": "無損", "Lossy": "有損",
}


def choices(values):
    field = combo(())
    for value in values:
        field.addItem(LABELS.get(value, value), value)
    return field


def decimal(low, high):
    field = QDoubleSpinBox()
    field.setDecimals(3)
    field.setRange(low, high)
    field.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    metric(field, "setMinimumWidth", 65)
    return field


class Disclosure(QWidget):
    def __init__(self, title, content, opened=True):
        super().__init__()
        self.title = title
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        metric(layout, "setSpacing", SMALL_GAP)
        self.toggle = button(title)
        self.toggle.setCheckable(True)
        self.toggle.setAccessibleName(title)
        self.content = content
        self.toggle.toggled.connect(self.set_expanded)
        layout.addWidget(self.toggle)
        layout.addWidget(content)
        self.set_expanded(opened)

    def set_expanded(self, visible):
        with QSignalBlocker(self.toggle):
            self.toggle.setChecked(visible)
        self.toggle.setText(("▾  " if visible else "▸  ") + self.title)
        self.content.setVisible(visible)


class AnimationParameters(QWidget):
    changed = Signal()
    preferenceChanged = Signal()

    def __init__(self, settings, media):
        super().__init__()
        self.settings = settings
        self.media = media
        self.fields = {}
        basic, advanced = self.basic, self.advanced = Parameters(), Parameters()
        self.add(basic, "format", "輸出格式", choices(FORMATS))
        self.add(basic, "resolution", "解析度", choices(RESOLUTIONS))
        width, height = spin(1920, 1, 32768, " px"), spin(1080, 1, 32768, " px")
        self.size_row = basic.pair((("width", "寬度", width), ("height", "高度", height)))
        self.connect_field("width", width)
        self.connect_field("height", height)
        self.connect_field("lock_aspect", basic.check("lock_aspect", "鎖定顯示比例", True))
        self.add(basic, "fps", "輸出影格率", choices(FPS_CHOICES))
        self.add(basic, "custom_fps", "自訂影格率（FPS）", decimal(.001, 1000))
        self.add(basic, "speed", "輸出播放速度", choices([f"{value:g}x" for value in SPEEDS] + ["Custom"]))
        self.add(basic, "custom_speed", "自訂播放倍速", decimal(.001, 100))
        self.connect_field("reverse", basic.check("reverse", "倒放"))
        self.add(basic, "loop", "輸出循環", choices(("Infinite", "Play Once", "Custom")))
        self.add(basic, "loop_count", "總播放次數", spin(1, 1, 999999))
        self.hint = label("GIF 以 10 毫秒為單位。部分播放器會延長短影格，造成慢播。可選 30 FPS 保留片長，或改用 APNG。", "muted", True)
        basic.form.addWidget(self.hint)
        self.gif_fields = (
            self.add(advanced, "gif_quality", "GIF 畫質", choices(("Maximum Quality", "Standard Quality", "Custom"))),
            self.add(advanced, "palette", "色盤模式", choices(("Global Palette", "Per-Frame Palette"))),
            self.add(advanced, "colors", "最大色數", choices(("256", "128", "64", "32", "16"))),
            self.add(advanced, "dithering", "抖色方式", choices(("Sierra", "Floyd-Steinberg", "Bayer", "None"))),
        )
        efforts = ("Fast", "Balanced", "Maximum")
        self.png_fields = (self.add(advanced, "apng_effort", "APNG 壓縮等級", choices(efforts)),)
        self.webp_fields = (
            self.add(advanced, "webp_mode", "WebP 編碼模式", choices(("Lossless", "Lossy"))),
            self.add(advanced, "webp_effort", "WebP 壓縮等級", choices(efforts)),
        )
        self.webp_quality = self.add(advanced, "webp_quality", "WebP 有損畫質", spin(100, 1, 100))
        self.webp_quality.setToolTip("有損畫質 100 仍會改變像素")
        self.basic_section = Disclosure("輸出設定", basic, settings.basic_expanded)
        self.advanced_section = Disclosure("編碼與壓縮", advanced, settings.advanced_expanded)
        self.original_text = label("尚未開啟影片", "muted", True)
        self.output_text = label("尚未產生輸出", "muted", True)
        container = QWidget()
        layout = QVBoxLayout(container)
        metric(layout, "setContentsMargins", SMALL_GAP, SMALL_GAP, SMALL_GAP, SMALL_GAP)
        metric(layout, "setSpacing", GAP)
        self.source_section = Disclosure("原始影片資訊", self.original_text, False)
        self.result_section = Disclosure("輸出資訊", self.output_text, False)
        for block in (self.basic_section, self.advanced_section, self.source_section, self.result_section):
            layout.addWidget(block)
        layout.addStretch(1)
        self.scroll = scroll_area(container)
        self.scroll.setAccessibleName("動圖輸出參數")
        metric(self.scroll, "setMinimumWidth", 230)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.scroll)
        self.basic_section.toggle.toggled.connect(lambda opened: self.set_expanded("basic_expanded", opened))
        self.advanced_section.toggle.toggled.connect(lambda opened: self.set_expanded("advanced_expanded", opened))
        self.load()

    def add(self, parameters, name, title, field):
        parameters.field(field, name, title)
        return self.connect_field(name, field)

    def connect_field(self, name, field):
        self.fields[name] = field
        if isinstance(field, QComboBox):
            field.currentIndexChanged.connect(lambda _index: self.change(name, field.currentData()))
        elif isinstance(field, QCheckBox):
            field.toggled.connect(lambda value: self.change(name, value))
        else:
            field.valueChanged.connect(lambda value: self.change(name, value))
        return field

    def set_expanded(self, name, opened):
        setattr(self.settings, name, opened)
        self.preferenceChanged.emit()

    def change(self, name, value):
        settings = self.settings.current
        if name == "format":
            self.settings.output_format = value
        elif name == "gif_quality":
            self.settings.formats[self.settings.output_format] = settings.with_gif_quality(value)
        elif name in ("width", "height"):
            self.settings.formats[self.settings.output_format] = settings.resize_custom(self.media, name, value)
        else:
            setattr(settings, name, value)
            if name in ("palette", "colors", "dithering"):
                settings.gif_quality = "Custom"
        self.load()
        self.changed.emit()

    def load(self):
        fmt = self.settings.output_format
        settings = self.settings.current
        for name, field in self.fields.items():
            value = fmt if name == "format" else getattr(settings, name)
            with QSignalBlocker(field):
                if isinstance(field, QComboBox):
                    field.setCurrentIndex(field.findData(value))
                elif isinstance(field, QCheckBox):
                    field.setChecked(value)
                else:
                    field.setValue(value)
        self.size_row.setVisible(settings.resolution == "Custom")
        self.basic.show_fields(settings.resolution == "Custom", self.fields["lock_aspect"])
        self.basic.show_fields(settings.fps == "Custom", self.fields["custom_fps"])
        self.basic.show_fields(settings.speed == "Custom", self.fields["custom_speed"])
        self.basic.show_fields(settings.loop == "Custom", self.fields["loop_count"])
        self.advanced.show_fields(fmt == "GIF", *self.gif_fields)
        self.advanced.show_fields(fmt == "APNG", *self.png_fields)
        self.advanced.show_fields(fmt == "WebP", *self.webp_fields)
        self.advanced.show_fields(fmt == "WebP" and settings.webp_mode == "Lossy", self.webp_quality)
        rate = target_fps(settings, self.media) or 0
        if settings.fps == "Original":
            rate *= settings.playback_speed
        self.hint.setVisible(fmt == "GIF" and rate > 30)

    def set_media(self, media):
        self.media = media
        if media.duration_ms is None:
            self.original_text.setText("尚未開啟影片")
        else:
            rate = f"{media.fps:.3g} FPS" if media.fps else "未知影格率"
            if media.variable_rate:
                rate += "（可變）"
            self.original_text.setText(
                f"{Path(media.path).name}\n{media.width} × {media.height}　{rate}\n"
                f"{timestamp(media.duration_ms)}　{media.total_frames} 格　{file_size(media.file_size)}\n"
                f"{media.container} · {media.codec} · {media.pixel_format}\n"
                f"旋轉 {media.rotation}°　時間基準 {media.time_base}\n{media.color_space}"
                + ("\n末格延遲依影格率估算" if media.timing_note else "")
            )
        self.load()

    def update_result(self, artifact, stale, duration):
        if artifact:
            result = artifact.result
            plays = f"播放 {result['plays']} 次" if result["plays"] else "無限循環"
            fmt = artifact.configuration.output_format
            message = (
                f"{LABELS.get(fmt, fmt)}　{result['width']} × {result['height']}　{result['frames']} 格\n"
                f"實際片長 {timestamp(result['duration'] * 1000)}　{file_size(result['bytes'])}\n{plays}"
            )
            if delta := result.get("quantization_ms"):
                message += f"\nGIF 片長量化差異 {delta:+.3f} 毫秒"
            if stale:
                message += "\n目前參數已變更，此處仍顯示上一次結果。"
        elif self.media.duration_ms is not None:
            settings = self.settings.current
            size = output_resolution(settings, self.media)
            rate = target_fps(settings, self.media)
            message = (f"預計 {size[0]} × {size[1]}　{rate:.3g} FPS\n"
                       f"估計片長 {timestamp(duration / settings.playback_speed)}") if size and rate else "尚未產生輸出"
        else:
            message = "尚未產生輸出"
        self.output_text.setText(message)


class AnimationOutput(QWidget):
    folderChanged = Signal(str)
    actionRequested = Signal(str)

    def __init__(self, value):
        super().__init__()
        block, layout = section(role="output")
        metric(layout, "setSpacing", TIGHT_GAP)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(block)
        row, self.folder = folder_field(self, value)
        caption = label("輸出資料夾", "subheading")
        caption.setBuddy(self.folder)
        row.insertWidget(0, caption)
        self.folder.setPlaceholderText("使用原始影片資料夾")
        self.use_source = button("用原資料夾")
        self.use_source.clicked.connect(self.folder.clear)
        row.addWidget(self.use_source)
        self.open_folder = button("開啟資料夾", "folder")
        self.open_folder.clicked.connect(lambda: self.actionRequested.emit("location"))
        row.addWidget(self.open_folder)
        layout.addLayout(row)
        filenames = QHBoxLayout()
        metric(filenames, "setSpacing", SMALL_GAP)
        caption = label("檔名", "subheading")
        self.name = QLineEdit()
        self.name.setAccessibleName("輸出檔名")
        self.name.setPlaceholderText("與原始影片同名")
        caption.setBuddy(self.name)
        self.extension = label(".gif", "muted")
        filenames.addWidget(caption)
        filenames.addWidget(self.name, 1)
        filenames.addWidget(self.extension)
        self.result_actions = button("輸出結果")
        self.result_actions.setEnabled(False)
        menu = QMenu(self.result_actions)
        for text, action in (("開啟輸出檔", "file"), ("在瀏覽器開啟", "browser"), ("在資料夾顯示", "reveal")):
            item = menu.addAction(text)
            item.triggered.connect(lambda _checked=False, name=action: self.actionRequested.emit(name))
        self.result_actions.setMenu(menu)
        filenames.addWidget(self.result_actions)
        layout.addLayout(filenames)
        layout.addWidget(line())
        self.status = label("", "muted", True)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.status)
        self.times = label("", "muted")
        layout.addWidget(self.times)
        actions = QHBoxLayout()
        metric(actions, "setSpacing", SMALL_GAP)
        meters = QVBoxLayout()
        metric(meters, "setSpacing", TIGHT_GAP)
        self.progress = self.meter("整體進度")
        self.stage_progress = self.meter("階段進度")
        meters.addWidget(self.progress)
        meters.addWidget(self.stage_progress)
        actions.addLayout(meters, 1)
        self.percent = label("0%", "muted")
        actions.addWidget(self.percent)
        self.cancel = button("取消")
        self.preview = button("產生預覽")
        self.export = button("匯出動圖", primary=True)
        for item in (self.cancel, self.preview, self.export):
            actions.addWidget(item)
        layout.addLayout(actions)
        self.folder.textChanged.connect(self.folderChanged)
        self.times.hide()

    @staticmethod
    def meter(title):
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(0)
        bar.setTextVisible(False)
        bar.setAccessibleName(title)
        bar.setToolTip(title)
        bar.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        metric(bar, "setMinimumWidth", 36)
        metric(bar, "setFixedHeight", 6)
        return bar

    def set_status(self, text):
        self.status.setText(text)
        self.status.setToolTip(text)

    def set_progress(self, percent, stage_fraction=0.):
        self.progress.setValue(percent)
        self.percent.setText(f"{percent}%")
        self.stage_progress.setRange(0, 0 if stage_fraction is None else 100)
        if stage_fraction is not None:
            self.stage_progress.setValue(round(100 * stage_fraction))
