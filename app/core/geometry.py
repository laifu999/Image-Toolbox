"""Pixel and print dimensions for the resize operation."""

from dataclasses import dataclass
from typing import Literal

from PIL import Image

from app.core.errors import ProcessingFailure
from app.core.images import MAX_PIXELS

DPI_CODECS = frozenset({"JPEG", "PNG", "TIFF", "BMP"})
DPI_ONLY_CODECS = frozenset({"PNG", "TIFF"})
RESAMPLING = {
    "Nearest Neighbor": Image.Resampling.NEAREST,
    "Bilinear": Image.Resampling.BILINEAR,
    "Bicubic": Image.Resampling.BICUBIC,
    "Lanczos": Image.Resampling.LANCZOS,
}


@dataclass(frozen=True)
class ResizeSpec:
    mode: Literal["dimensions", "percent", "longest", "shortest", "dpi", "print"]
    width: int = 1920
    height: int = 1080
    amount: int = 100
    lock_ratio: bool = True
    only_shrink: bool = True
    method: str = "Lanczos"
    dpi: int | None = None


def resize_dimensions(size, spec):
    width, height = size
    if spec.mode == "dpi":
        return size, False
    if spec.mode == "percent":
        factors = (spec.amount / 100,) * 2
    elif spec.mode in ("longest", "shortest"):
        edge = max(size) if spec.mode == "longest" else min(size)
        factors = (spec.amount / edge,) * 2
    else:
        target = spec.width, spec.height
        if spec.mode == "print":
            if not spec.dpi:
                raise ProcessingFailure("依列印尺寸調整時，請指定 DPI。")
            target = tuple(round(mm * spec.dpi / 25.4) for mm in target)
        factors = target[0] / width, target[1] / height
        if spec.lock_ratio:
            factors = (min(factors),) * 2
    limited = spec.only_shrink and max(factors) > 1
    if limited:
        factors = tuple(min(value, 1) for value in factors)
    dimensions = tuple(max(1, round(length * factor)) for length, factor in zip(size, factors))
    if dimensions[0] * dimensions[1] > MAX_PIXELS:
        raise ProcessingFailure("調整後會超過 6,400 萬像素，請降低尺寸或 DPI。")
    return dimensions, limited


def resize_image(image, spec, codec, own, notes):
    if spec.mode == "dpi" and (codec not in DPI_ONLY_CODECS or (codec == "PNG" and image.mode == "CMYK")):
        raise ProcessingFailure("僅修改 DPI 時請選 PNG 或 TIFF；CMYK 來源請選 TIFF，以保留像素色彩。")
    if spec.dpi and codec not in DPI_CODECS:
        raise ProcessingFailure("此輸出格式不支援寫入 DPI，請選 PNG、JPG、TIFF 或 BMP。")
    dimensions, limited = resize_dimensions(image.size, spec)
    if limited:
        notes.append("已套用僅縮小限制")
    return own(image.resize(dimensions, RESAMPLING[spec.method])) if dimensions != image.size else image
