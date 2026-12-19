"""Resolve file-specific output formats before handing work to ConversionBatch."""

from dataclasses import dataclass, replace
from pathlib import Path

from app.core.conversion import ConversionResult
from app.core.errors import ConversionSkipped, ProcessingFailure, failure_reason
from app.core.images import check_dimensions, open_image
from app.core.transparency import KeyOptions
from app.core.transparency_animation import export, metadata

KEEP = "保留原格式"
ANIMATION_FORMATS = {"GIF": "GIF", "PNG": "APNG", "WEBP": "動態 WebP"}


@dataclass(frozen=True)
class MediaInfo:
    name: str
    count: int = 0
    plays: int = 1
    size: tuple[int, int] = (0, 0)
    error: str = ""


def inspect_media(path):
    try:
        with open_image(path) as image:
            check_dimensions(image)
            if image.format in ANIMATION_FORMATS and image.is_animated:
                count, plays = metadata(image)
                return MediaInfo(ANIMATION_FORMATS[image.format], count, plays, image.size)
            if getattr(image, "n_frames", 1) != 1:
                return MediaInfo(image.format, error="不支援多頁圖片，未擷取第一頁。")
            return MediaInfo(image.format, size=image.size)
    except (ProcessingFailure, ConversionSkipped) as error:
        return MediaInfo("—", error=str(error))
    except Exception as error:
        return MediaInfo("—", error=failure_reason(error, "read"))


@dataclass(frozen=True)
class BatchOptions:
    settings: KeyOptions
    formats: dict[Path, str]
    skipped: dict[Path, str]

    @property
    def folder(self):
        return self.settings.folder


def plan_batch(settings, animation_format, sources, errors):
    formats, skipped = {}, {}
    for path, info in sources:
        name = settings.format
        reason = info.error
        if info.count:
            name = info.name if animation_format == KEEP else animation_format
            if name in errors:
                reason = errors[name]
            elif name not in ANIMATION_FORMATS.values():
                reason = "請選擇動圖輸出格式。"
            elif info.count < 2:
                reason = "動畫不足兩幀。"
            elif info.plays > {"GIF": 65536, "APNG": 4294967295, "動態 WebP": 65535}[name]:
                reason = "循環次數超出格式上限，請改用 APNG。"
            elif settings.mode != "crop" and max(info.size) > {"GIF": 65535, "動態 WebP": 16383}.get(name, 2**31):
                reason = "畫布超出格式尺寸上限，請改用 APNG。"
        elif not reason and name == "JPEG" and settings.mode != "fill":
            reason = "JPEG 僅限填色模式使用。"
        if reason:
            skipped[path] = reason
        else:
            formats[path] = name
    return BatchOptions(settings, formats, skipped)


def process_entry(path, batch, cancelled):
    if path in batch.skipped:
        return ConversionResult("skipped", f"{path.name}：{batch.skipped[path]}")
    result = export(path, replace(batch.settings, format=batch.formats[path]), cancelled)
    if result.status != "success":
        return replace(result, message=f"{path.name}：{result.message}")
    return result
