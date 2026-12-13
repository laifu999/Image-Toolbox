from pathlib import Path

from PySide6.QtCore import QSignalBlocker

from app.config.settings import OUTPUT_FORMATS
from app.core.codecs import EXIF_CODECS, FORMAT_BY_NAME
from app.core.conversion import ConversionOptions
from app.core.geometry import DPI_CODECS, DPI_ONLY_CODECS, RESAMPLING, ResizeSpec
from app.widgets.common import label
from app.widgets.parameters import Parameters, spin


class ResizeParameters(Parameters):
    MODES = ("dimensions", "percent", "longest", "shortest", "dpi", "print")
    TITLES = ("指定寬度及高度", "百分比縮放", "指定最長邊", "指定最短邊", "僅修改 DPI", "依列印尺寸及 DPI")

    def __init__(self, defaults):
        super().__init__()
        self.section("尺寸規格")
        self.mode = self.choice("mode", "調整方式", self.TITLES)
        self.dimensions = self.pair((("width", "寬度（px）", spin(1920, 1, 99999)),
                                     ("height", "高度（px）", spin(1080, 1, 99999))))
        self.percent = self.number("percent", "縮放百分比", 100, 1, 1000, " %")
        self.longest = self.number("longest", "最長邊", 1920, 1, 99999, " px")
        self.shortest = self.number("shortest", "最短邊", 1080, 1, 99999, " px")
        self.print_size = self.pair((("print_w", "寬度（mm）", spin(150, 1, 3000)),
                                     ("print_h", "高度（mm）", spin(100, 1, 3000))))
        self.lock = self.check("lock", "鎖定長寬比例", True)
        self.only_shrink = self.check("no_upscale", "僅縮小，不放大圖片", True)
        self.resample = self.choice("method", "重新取樣", RESAMPLING, "Lanczos")
        self.hint = label("", "muted", True)
        self.form.addWidget(self.hint)
        self.section("輸出與中繼資料")
        formats = tuple(name for name in OUTPUT_FORMATS if name != "ICO")
        self.format = self.choice("format", "輸出格式", formats, defaults["format"])
        self.custom_dpi = self.check("custom_dpi", "另外設定 DPI")
        self.dpi = self.number("dpi", "DPI", 300, 1, 2400)
        self.exif = self.choice("exif", "EXIF 資訊", ("保留 EXIF 資訊", "移除 EXIF 資訊"))
        self.background = self.choice("background", "透明背景填色", ("白色", "黑色"))
        self.finish()

    def update_controls(self):
        mode = self.MODES[self.mode.currentIndex()]
        dpi_required = mode in ("dpi", "print")
        allowed = DPI_ONLY_CODECS if mode == "dpi" else DPI_CODECS if mode == "print" else None
        with QSignalBlocker(self.format):
            for index in range(self.format.count()):
                codec = FORMAT_BY_NAME[self.format.itemText(index)].codec
                self.format.model().item(index).setEnabled(allowed is None or codec in allowed)
            if allowed is not None and FORMAT_BY_NAME[self.format.currentText()].codec not in allowed:
                self.format.setCurrentText("PNG")
        codec = FORMAT_BY_NAME[self.format.currentText()].codec
        self.dimensions.setVisible(mode == "dimensions")
        self.print_size.setVisible(mode == "print")
        self.show_fields(mode == "percent", self.percent)
        self.show_fields(mode == "longest", self.longest)
        self.show_fields(mode == "shortest", self.shortest)
        self.show_fields(mode in ("dimensions", "print"), self.lock)
        self.show_fields(mode != "dpi", self.only_shrink, self.resample)
        self.show_fields(not dpi_required and codec in DPI_CODECS, self.custom_dpi)
        self.show_fields(dpi_required or (codec in DPI_CODECS and self.custom_dpi.isChecked()), self.dpi)
        self.show_fields(codec in EXIF_CODECS, self.exif)
        self.show_fields(codec in ("JPEG", "BMP"), self.background)
        if mode == "dpi":
            self.hint.setText("只設定列印密度，像素尺寸不變。使用無損 PNG 或 TIFF。")
        elif mode == "print":
            self.hint.setText("依毫米與 DPI 計算像素尺寸。重新取樣不會增加原始影像細節。")
        else:
            self.hint.setText("像素圖可選 Nearest Neighbor。一般照片可使用 Lanczos。")

    def options(self, folder):
        values = self.values()
        mode = self.MODES[self.mode.currentIndex()]
        codec = FORMAT_BY_NAME[self.format.currentText()].codec
        dpi = values["dpi"] if mode in ("dpi", "print") or (values["custom_dpi"] and codec in DPI_CODECS) else None
        width, height = (values["print_w"], values["print_h"]) if mode == "print" else (values["width"], values["height"])
        operation = ResizeSpec(mode, width, height, values.get(mode, 100),
                               values["lock"], values["no_upscale"], values["method"], dpi)
        return ConversionOptions(values["format"], Path(folder) if folder else None,
                                 keep_exif=self.exif.currentIndex() == 0,
                                 background=255 if self.background.currentIndex() == 0 else 0, resize=operation)
