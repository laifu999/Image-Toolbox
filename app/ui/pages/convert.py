from pathlib import Path

from app.config.settings import OUTPUT_FORMATS
from app.core.conversion import ICO_SIZES, ConversionOptions
from app.widgets.common import label
from app.widgets.parameters import Parameters


class ConvertParameters(Parameters):
    def __init__(self, defaults):
        super().__init__()
        self.section("輸出規格")
        self.format = self.choice("format", "輸出格式", OUTPUT_FORMATS, defaults["format"])
        self.quality = self.number("quality", "JPG／WebP 畫質", defaults["quality"], 1, 100, " %")
        sizes = tuple(map(str, ICO_SIZES))
        self.ico = self.choice("ico", "ICO 輸出尺寸", sizes + ("全部尺寸", "自訂多尺寸"), "64")
        self.icon_sizes = self.text("icon_sizes", "多尺寸（以逗號分隔）", "16, 32, 48, 256")
        self.section("圖片與中繼資料")
        self.check("orient", "自動修正圖片方向", True)
        self.exif = self.choice("exif", "EXIF 資訊", ("保留 EXIF 資訊", "移除 EXIF 資訊"))
        self.transparency = self.choice("transparency", "透明背景填色", ("填入白色", "填入黑色"))
        self.section("來源相容性")
        self.check("primary", "允許略過 HEIF／JPEG 輔助影像", True)
        self.frame_mode = self.choice("frames", "多影格／多頁來源", ("第一張（HEIF 主影像）", "指定影格／頁面", "全部分開輸出"))
        self.frame_index = self.number("frame_index", "影格／頁碼（從 1 開始）", 1, 1, 1000000)
        self.number("ico_source", "ICO 來源尺寸（px）", 0, 0, 256).setSpecialValueText("最大尺寸")
        self.check("allow_16bit", "SDR 16-bit 灰階轉 8-bit")
        self.form.addWidget(label("輔助影像、未選取的影格與原動畫時序不會隨輸出保留。此處的 8-bit 選項只適用於 SDR 灰階。", "muted", True))
        self.finish()

    def update_controls(self):
        output = self.format.currentText()
        if output in ("JPG", "WebP"):
            self.rename_field("quality", f"{output} 畫質")
        self.show_fields(output in ("JPG", "WebP"), self.quality)
        self.show_fields(output == "ICO", self.ico)
        self.show_fields(output == "ICO" and self.ico.currentText() == "自訂多尺寸", self.icon_sizes)
        self.show_fields(output in ("JPG", "BMP"), self.transparency)
        self.show_fields(output not in ("ICO", "BMP"), self.exif)
        self.show_fields(self.frame_mode.currentIndex() == 1, self.frame_index)

    def options(self, folder):
        icon_sizes = (64,)
        name = self.format.currentText()
        if name == "ICO":
            size = self.ico.currentText()
            if size == "全部尺寸":
                icon_sizes = ICO_SIZES
            elif size == "自訂多尺寸":
                text = self.icon_sizes.text().replace("，", ",").replace("、", ",")
                try:
                    icon_sizes = tuple(int(item.strip()) for item in text.split(","))
                except ValueError:
                    icon_sizes = ()
                if not icon_sizes or any(size not in ICO_SIZES for size in icon_sizes):
                    raise ValueError("請以逗號分隔，並選用 16、24、32、48、64、128、256 的 ICO 尺寸。") from None
            else:
                icon_sizes = (int(size),)
        values = self.values()
        return ConversionOptions(
            name, Path(folder) if folder else None, self.quality.value(),
            values["orient"], self.exif.currentIndex() == 0,
            255 if self.transparency.currentIndex() == 0 else 0, icon_sizes,
            heif_primary=values["primary"], allow_16bit=values["allow_16bit"],
            frames=("first", "index", "all")[self.frame_mode.currentIndex()],
            frame_index=values["frame_index"],
            input_icon_size=values["ico_source"],
        )
