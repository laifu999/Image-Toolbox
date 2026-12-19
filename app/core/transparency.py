"""Static transparency operations shared by preview and export."""

from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageMath

from app.core.conversion import ConversionResult
from app.core.errors import ConversionCancelled, ConversionSkipped, ProcessingFailure, failure_reason
from app.core.images import check_preservation, image_orientation, open_image, orient_pixels
from app.core.paths import save_unique


@dataclass(frozen=True)
class KeyOptions:
    color: tuple[int, int, int]
    tolerance: int
    connected: bool
    format: str
    folder: Path | None
    mode: str = "remove"
    feather: int = 0
    shrink: int = 0
    padding: int = 12
    fill: tuple[int, int, int] = (244, 223, 186)


def read_rgba(path):
    with ExitStack() as stack:
        source = stack.enter_context(open_image(path))
        if getattr(source, "n_frames", 1) != 1 or getattr(source, "is_animated", False):
            raise ConversionSkipped("目前僅支援單張靜態圖片。")
        check_preservation(source, path)
        view = orient_pixels(source, image_orientation(source), True, stack.enter_context)
        rgba = view.convert("RGBA")
        rgba.info.clear()  # Do not carry an EXIF orientation into already rotated pixels.
        return rgba


def boundary_mask(mask, check):
    # A connected rim outside the image seeds all four edges in one scanline flood.
    width, height = mask.size
    stride = width + 2
    with Image.new("L", (stride, height + 2), 255) as padded:
        padded.paste(mask, (1, 1))
        pixels = bytearray(padded.tobytes())
    pending = [0]
    while pending:
        check()
        seed = pending.pop()
        if pixels[seed] != 255:
            continue
        start = seed - seed % stride
        left = pixels.rfind(b"\0", start, seed)
        left = start if left < 0 else left + 1
        right = pixels.find(b"\0", seed, start + stride)
        if right < 0:
            right = start + stride
        pixels[left:right] = bytes(right - left)
        for offset in (-stride, stride):
            pos, end = left + offset, right + offset
            if pos < 0 or end > len(pixels):
                continue
            while pos < end:
                pos = pixels.find(b"\xff", pos, end)
                if pos < 0:
                    break
                pending.append(pos)
                pos = pixels.find(b"\0", pos, end)
                if pos < 0:
                    break
    # Unvisited matches remain 255. Subtract them from the original candidates.
    remaining = Image.frombytes("L", (stride, height + 2), bytes(pixels))
    return ImageChops.subtract(mask, remaining.crop((1, 1, width + 1, height + 1)))


def remove_color(rgba, options, check=lambda: None):
    # Squared Euclidean RGB distance, with 100 spanning the RGB cube diagonal.
    limit = 3 * 255**2 * options.tolerance**2 // 10000
    tables = [[(v - target)**2 for v in range(256)] for target in options.color]
    mask = Image.new("L", rgba.size)
    rows = max(1, 512000 // rgba.width)
    for y in range(0, rgba.height, rows):
        check()
        strip = rgba.crop((0, y, rgba.width, min(y + rows, rgba.height)))
        r, g, b = (strip.getchannel(i).point(table, "I") for i, table in enumerate(tables))
        matches = ImageMath.lambda_eval(
            lambda p: p["convert"]((p["r"] + p["g"] + p["b"] <= limit) * 255, "L"),
            r=r, g=g, b=b,
        )
        mask.paste(matches, (0, y))
    if options.connected:
        mask = boundary_mask(mask, check)
    keep = refine_alpha(ImageChops.invert(mask), options, check)
    rgba.putalpha(ImageChops.multiply(rgba.getchannel("A"), keep))


def refine_alpha(alpha, options, check):
    for _ in range(options.shrink):
        check()
        alpha = alpha.filter(ImageFilter.MinFilter(3))
    if options.feather:
        check()
        # Only soften inward. Never expose RGB hidden beneath transparent pixels.
        blurred = alpha.filter(ImageFilter.GaussianBlur(options.feather))
        alpha = ImageChops.darker(alpha, blurred)
    return alpha


def process_rgba(rgba, options, check=lambda: None):
    """Consume a working RGBA image and return the result and any preview note."""
    check()
    if options.mode == "remove":
        remove_color(rgba, options, check)
    elif options.mode == "edge":
        rgba.putalpha(refine_alpha(rgba.getchannel("A"), options, check))
    elif options.mode == "crop":
        bounds = rgba.getchannel("A").getbbox()
        if bounds is None:
            return rgba, "沒有不透明像素，保留原始尺寸。"
        left, top, right, bottom = bounds
        pad = options.padding
        rgba = rgba.crop((max(0, left - pad), max(0, top - pad),
                          min(rgba.width, right + pad), min(rgba.height, bottom + pad)))
    elif options.mode == "fill":
        with Image.new("RGBA", rgba.size, (*options.fill, 255)) as background:
            rgba = Image.alpha_composite(background, rgba)
    else:
        raise ProcessingFailure("不支援的透明背景處理模式。")
    return rgba, ""


def export_key(path, options, cancelled=lambda: False):
    def check():
        if cancelled():
            raise ConversionCancelled()

    stage = "read"
    try:
        check()
        if options.format == "JPEG" and options.mode != "fill":
            raise ProcessingFailure("JPEG 不支援透明度，僅限填色模式使用。")
        with read_rgba(path) as source:
            rgba, note = process_rgba(source, options, check)
            check()
            stage = "write"
            suffix = {"PNG": ".png", "WebP": ".webp", "TIFF": ".tiff", "JPEG": ".jpg"}[options.format]

            def write(stream):
                if options.format == "JPEG":
                    with rgba.convert("RGB") as rgb:
                        rgb.save(stream, format="JPEG", quality=95, subsampling=0)
                    return
                settings = {"lossless": True, "exact": True} if options.format == "WebP" else {}
                rgba.save(stream, format=options.format.upper(), **settings)

            output, size, _ = save_unique(options.folder or path.parent, path.stem + "_transparent",
                                          suffix, write, check)
            return ConversionResult("success", note or "處理完成", output, size, source.size, rgba.size, 1)
    except ConversionCancelled:
        return ConversionResult("skipped", "已取消，未輸出檔案。")
    except ConversionSkipped as error:
        return ConversionResult("skipped", str(error))
    except ProcessingFailure as error:
        return ConversionResult("failed", str(error))
    except Exception as error:
        return ConversionResult("failed", failure_reason(error, stage))
