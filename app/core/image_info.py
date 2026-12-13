"""Read only reported image and camera information."""

from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from math import gcd, isfinite
from fractions import Fraction
from pathlib import Path

from PIL import ImageCms

from app.core.images import open_image

EXIF_IFD = 34665
GPS_IFD = 34853
ORIENTATION = 274
NO_DATA = "無資料"
CAMERA_TAGS = frozenset({
    271, 272, 306, 33434, 33437, 34850, 34855, 34856, 34864, 34865, 34866, 34867, 34868,
    34869, 36867, 36868, 36880, 36881, 36882, 37121, 37377, 37378, 37379, 37380, 37381,
    37382, 37383, 37384, 37385, 37386, 37500, 37520, 37521, 37522, 41486, 41487, 41488,
    41495, 41728, 41729, 41985, 41986, 41987, 41988, 41989, 41990, 41991, 41992, 41993,
    41994, 41995, 41996, 42016, 42032, 42033, 42034, 42035, 42036, 42037, 42080,
})
LABELS = {
    "name": "檔案名稱", "path": "完整路徑", "format": "實際格式", "bytes": "檔案大小",
    "size": "寬度 × 高度", "pixels": "總像素", "ratio": "長寬比例", "dpi": "DPI",
    "mode": "色彩模式", "bits": "位元深度", "alpha": "透明通道／透明資料",
    "icc": "ICC 色彩描述檔", "frames": "影格／頁數", "make": "相機品牌", "model": "相機型號",
    "lens": "鏡頭型號", "date": "拍攝日期及時間", "iso": "ISO", "aperture": "光圈",
    "shutter": "快門速度", "focal": "焦距", "exposure": "曝光補償", "orientation": "EXIF 方向", "gps": "GPS 座標",
}
PHOTO_KEYS = ("make", "model", "lens", "date", "iso", "aperture", "shutter", "focal", "exposure", "orientation", "gps")
ORIENTATIONS = {
    1: "正常", 2: "水平鏡像", 3: "旋轉 180°", 4: "垂直鏡像",
    5: "轉置", 6: "順時針 90°", 7: "反轉置", 8: "逆時針 90°",
}


@dataclass(frozen=True)
class ImageInformation:
    values: dict
    date_taken: datetime | None = None
    error: str = ""

    def as_text(self):
        return "\n".join(f"{title}　{self.values.get(key, NO_DATA)}" for key, title in LABELS.items())


def text_value(value):
    if value is None:
        return NO_DATA
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    return str(value).strip(" \x00") or NO_DATA


def finite_number(value):
    try:
        number = float(value)
    except (ValueError, TypeError, ZeroDivisionError, OverflowError):
        return None
    return number if isfinite(number) else None


def bit_depth(image, path):
    if image.format == "PNG":
        with path.open("rb") as stream:
            stream.seek(24)
            return int.from_bytes(stream.read(1), "big") or None
    if image.format == "TIFF":
        value = image.tag_v2.get(258)
        return " / ".join(map(str, value)) if isinstance(value, tuple) else value
    if image.format == "HEIF":
        return image.info.get("bit_depth")
    if image.format == "JPEG":
        return getattr(image, "bits", None)
    if image.format in ("WEBP", "GIF"):
        return 8
    if image.format == "BMP":
        with path.open("rb") as stream:
            stream.seek(28)
            packed = int.from_bytes(stream.read(2), "little")
        return packed if packed in (1, 4, 8) else getattr(image, "bits", None)
    return None


def read_dpi(image, exif):
    if image.format == "JPEG" and image.info.get("jfif_unit") in (1, 2):
        density = image.info["jfif_density"]
        factor = 2.54 if image.info["jfif_unit"] == 2 else 1
        return f"{density[0] * factor:g} × {density[1] * factor:g}" if all(density) else NO_DATA
    x, y = finite_number(exif.get(282)), finite_number(exif.get(283))
    units = exif.get(296)
    if units in (2, 3) and x and y and x > 0 and y > 0:
        factor = 2.54 if units == 3 else 1
        return f"{x * factor:.5g} × {y * factor:.5g}"
    if image.format in ("PNG", "BMP"):
        density = image.info.get("dpi")
        if density and all(density):
            return f"{density[0]:.5g} × {density[1]:.5g}"
    return NO_DATA


def gps_position(gps):
    def axis(value, ref, valid, limit):
        if not isinstance(value, (tuple, list)) or len(value) != 3 or ref not in valid:
            return None
        d, m, s = map(finite_number, value)
        if any(part is None for part in (d, m, s)) or not (0 <= d <= limit and 0 <= m < 60 and 0 <= s < 60):
            return None
        result = d + m / 60 + s / 3600
        return result * (-1 if ref in ("S", "W") else 1) if result <= limit else None

    lat = axis(gps.get(2), text_value(gps.get(1)), ("N", "S"), 90)
    lon = axis(gps.get(4), text_value(gps.get(3)), ("E", "W"), 180)
    return f"{lat:.6f}, {lon:.6f}" if lat is not None and lon is not None else NO_DATA


def read_image_information(path):
    path = Path(path)
    values = dict.fromkeys(LABELS, NO_DATA)
    values.update(name=path.name, path=str(path.absolute()))
    try:
        values["bytes"] = f"{path.stat().st_size:,} B"
        with open_image(path) as image:
            exif = image.getexif()
            photo = exif.get_ifd(EXIF_IFD)
            gps = exif.get_ifd(GPS_IFD)
            reported = dict(exif) | photo
            width, height = image.size
            divisor = gcd(width, height) or 1
            frames = len(image.ico.sizes()) if image.format == "ICO" else getattr(image, "n_frames", 1)
            if frames > 1 and image.format == "PNG" and image.info.get("default_image"):
                frames -= 1
            kind = "頁" if image.format == "TIFF" else "個尺寸" if image.format == "ICO" else "張"
            profile = image.info.get("icc_profile")
            description = NO_DATA
            if profile:
                try:
                    description = ImageCms.getProfileDescription(BytesIO(profile)).strip()
                except (ImageCms.PyCMSError, OSError, ValueError):
                    description = "內嵌描述檔無法解析"
                description = f"{description or '內嵌 ICC'}（{len(profile):,} B）"
            orientation = image.info.get("original_orientation") or exif.get(ORIENTATION)
            date = text_value(reported.get(36867))
            try:
                captured = datetime.strptime(date, "%Y:%m:%d %H:%M:%S")
            except ValueError:
                captured = None
            aperture, focal, exposure = (finite_number(reported.get(tag)) for tag in (33437, 37386, 37380))
            speed = finite_number(reported.get(33434))
            bits = bit_depth(image, path)
            values.update(
                format=image.format, size=f"{width} × {height} px", pixels=f"{width * height:,}",
                ratio=f"{width // divisor}:{height // divisor}", dpi=read_dpi(image, exif), mode=image.mode,
                bits=f"{bits} bit" if bits else NO_DATA, alpha="有" if image.has_transparency_data else "無",
                icc=description, frames=f"{frames} {kind}", make=text_value(exif.get(271)),
                model=text_value(exif.get(272)), lens=text_value(reported.get(42036)), date=date,
                iso=text_value(reported.get(34855) or reported.get(34867)),
                aperture=f"f/{aperture:g}" if aperture is not None else NO_DATA,
                shutter=f"{Fraction(speed).limit_denominator(1000000)} 秒" if speed and speed > 0 else NO_DATA,
                focal=f"{focal:g} mm" if focal is not None else NO_DATA,
                exposure=f"{exposure:+g} EV" if exposure is not None else NO_DATA,
                orientation=f"{orientation}（{ORIENTATIONS[orientation]}）" if orientation in ORIENTATIONS else NO_DATA,
                gps=gps_position(gps),
            )
            return ImageInformation(values, captured)
    except (OSError, ValueError, TypeError, RuntimeError, SyntaxError, KeyError, EOFError, ZeroDivisionError):
        return ImageInformation(values, error="無法讀取完整圖片資訊，請確認檔案格式及完整性。")
