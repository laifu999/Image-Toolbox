from pathlib import Path

from app.config.settings import OUTPUT_FORMATS
from app.core.compression import COMPRESS_CODECS, CompressionSpec
from app.core.codecs import FORMAT_BY_NAME
from app.core.conversion import ConversionOptions
from app.widgets.common import label
from app.widgets.parameters import Parameters, combo, spin


class CompressParameters(Parameters):
    def __init__(self, defaults):
        super().__init__()
        self.section("壓縮方式")
        formats = tuple(name for name in OUTPUT_FORMATS if FORMAT_BY_NAME[name].codec in COMPRESS_CODECS)
        self.format = self.choice("format", "輸出格式", formats, defaults["format"])
        self.mode = self.choice("mode", "設定方式", ("自訂畫質", "目標檔案大小", "優先保留畫質與解析度"))
        self.quality = self.number("quality", "畫質", defaults["quality"], 1, 100, " %")
        self.target = spin(500, 1, 999999)
        self.units = combo(("KB", "MB"))
        self.target_row = self.pair((("target", "目標大小", self.target), ("unit", "單位", self.units)))
        self.shrink = self.check("shrink", "允許降低解析度")
        self.hint = label("", "muted", True)
        self.form.addWidget(self.hint)
        self.finish()

    def update_controls(self):
        target = self.mode.currentIndex() == 1
        lossless = self.format.currentText() == "PNG"
        self.show_fields(self.mode.currentIndex() == 0 and not lossless, self.quality)
        self.target_row.setVisible(target)
        self.show_fields(target, self.shrink)
        if target:
            self.hint.setText("先以原始解析度測試壓縮。允許縮小時，才會嘗試降低解析度。")
        elif lossless:
            self.hint.setText("PNG 使用無損最佳化，保留解碼後的像素。")
        elif self.mode.currentIndex() == 2:
            self.hint.setText("維持解析度。WebP 使用無損編碼，JPG 使用高畫質編碼。")
        else:
            self.hint.setText("維持原始解析度。")

    def options(self, folder):
        mode = ("quality", "target", "preserve")[self.mode.currentIndex()]
        unit = 1024 ** (self.units.currentIndex() + 1)
        policy = CompressionSpec(mode, self.target.value() * unit if mode == "target" else None,
                                 self.shrink.isChecked() if mode == "target" else False)
        return ConversionOptions(self.format.currentText(), Path(folder) if folder else None,
                                 self.quality.value(), compression=policy)
