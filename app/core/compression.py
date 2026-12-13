"""Bounded compression search. Trial encodes reuse the unpublished output stream."""

from dataclasses import dataclass
from math import sqrt
from typing import Literal

from PIL import Image

from app.core.errors import ProcessingFailure

COMPRESS_CODECS = frozenset({"JPEG", "WEBP", "PNG"})


@dataclass(frozen=True)
class CompressionSpec:
    mode: Literal["quality", "target", "preserve"] = "quality"
    target_bytes: int | None = None
    allow_shrink: bool = False


def compress_to(stream, image, codec, params, spec, source_bytes, check_cancelled, notes):
    if codec not in COMPRESS_CODECS:
        raise ProcessingFailure("壓縮輸出支援 JPG、WebP 與 PNG。")
    options = dict(params)
    if codec in ("PNG", "JPEG"):
        options["optimize"] = True
    if spec.mode == "preserve":
        if codec == "WEBP":
            options.update(lossless=True, quality=100, method=6, exact=True)
        elif codec == "JPEG":
            options.update(quality=95, subsampling=0)
            notes.append("JPG 已以高畫質重新編碼")

    def encode(pixels, quality=None):
        check_cancelled()
        stream.seek(0)
        stream.truncate()
        settings = options if quality is None else options | {"quality": quality}
        pixels.save(stream, format=codec, **settings)
        check_cancelled()
        return stream.tell()

    if spec.mode != "target":
        byte_count = encode(image)
        if spec.mode == "preserve" and byte_count >= source_bytes:
            raise ProcessingFailure("維持解析度及所選畫質時，輸出未比原檔小。")
        return
    if spec.target_bytes is None or spec.target_bytes < 1:
        raise ProcessingFailure("請設定大於零的目標大小。")

    target = spec.target_bytes
    candidate = image
    try:
        for _ in range(10):
            if codec == "PNG":
                size = encode(candidate)
                fits = size <= target
            else:
                fits, size = search_quality(lambda value: encode(candidate, value), target)
            if fits:
                if candidate is not image:
                    notes.append("為達到目標大小已縮小解析度")
                return
            if not spec.allow_shrink or candidate.size == (1, 1):
                break
            factor = min(0.85, sqrt(target / size) * 0.92)
            dimensions = tuple(max(1, int(length * factor)) for length in candidate.size)
            if dimensions == candidate.size:
                break
            if candidate is not image:
                candidate.close()
            candidate = image.resize(dimensions, Image.Resampling.LANCZOS)
    finally:
        if candidate is not image:
            candidate.close()
    extra = "目前設定禁止降低解析度。" if not spec.allow_shrink else "縮小後仍無法符合目標大小。"
    raise ProcessingFailure(f"無法在 {target:,} 位元組以內完成壓縮。{extra}")


def search_quality(encode, target):
    if encode(100) <= target:
        return True, 0
    smallest = encode(1)
    if smallest > target:
        return False, smallest
    low, high = 1, 99
    while low < high:
        test = (low + high + 1) // 2
        if encode(test) <= target:
            low = test
        else:
            high = test - 1
    # Encoded sizes are not strictly monotonic; verify nearby higher qualities.
    for test in range(min(99, low + 4), low - 1, -1):
        size = encode(test)
        if size <= target:
            return True, size
    return False, encode(1)
