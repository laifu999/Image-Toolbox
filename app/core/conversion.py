"""Single-image conversion, independent of Qt and background scheduling."""

from contextlib import ExitStack
from dataclasses import dataclass, replace
from pathlib import Path
from struct import error as StructError
from typing import Literal

from PIL import Image

from app.core.codecs import EXIF_CODECS, FORMAT_BY_NAME, ICC_CODECS, output_formats
from app.core.compression import CompressionSpec, compress_to
from app.core.errors import ConversionCancelled, ConversionSkipped, ProcessingFailure, failure_reason
from app.core.images import (
    check_hdr, check_preservation, exif_bytes, grayscale_8bit, has_auxiliary_images, icon_pixels,
    image_orientation, is_apple_gain_map_mpo, open_image, orient_pixels, prepare_pixels,
)
from app.core.paths import save_unique
from app.core.geometry import ResizeSpec, resize_image

ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)


@dataclass(frozen=True)
class ConversionOptions:
    format: str
    folder: Path | None = None
    quality: int = 90
    auto_orient: bool = True
    keep_exif: bool = True
    background: Literal[0, 255] = 255
    icon_sizes: tuple[int, ...] = (64,)
    heif_primary: bool = True
    allow_16bit: bool = False
    frames: Literal["first", "index", "all"] = "first"
    frame_index: int = 1
    input_icon_size: int = 0
    compression: CompressionSpec | None = None
    resize: ResizeSpec | None = None


@dataclass(frozen=True)
class ConversionResult:
    status: Literal["success", "failed", "skipped"]
    message: str
    output: Path | None = None
    output_bytes: int = 0
    source_size: tuple[int, int] | None = None
    output_size: tuple[int, int] | None = None
    output_count: int = 0


READ_ERRORS = (OSError, ValueError, TypeError, RuntimeError, MemoryError, EOFError, SyntaxError,
               KeyError, IndexError, StructError, Image.DecompressionBombError)


def convert_image(path, options, cancelled=lambda: False):
    path = Path(path)
    if cancelled():
        return ConversionResult("skipped", "已取消，未輸出檔案。")
    try:
        with open_image(path) as image:
            frames, variant, notes = select_images(image, options)
    except ConversionSkipped as error:
        return ConversionResult("skipped", str(error))
    except ProcessingFailure as error:
        return ConversionResult("failed", str(error))
    except READ_ERRORS as error:
        return ConversionResult("failed", failure_reason(error, "read"))
    first_output = None
    written = 0
    issues = []
    for number, frame in enumerate(frames, 1):
        if cancelled():
            break
        stem = f"{path.stem}_{number}" if len(frames) > 1 else path.stem
        result = convert_frame(path, stem, frame, variant, options, notes, cancelled)
        if result.output:
            first_output = first_output or result
            written += 1
        else:
            issues.append(result)
        if len(frames) == 1:
            return result
    if written == len(frames):
        return replace(first_output, output_count=written,
                       message=f"已輸出 {written} 張。{first_output.message}。")
    if issues:
        issue = next((item for item in issues if item.status == "failed"), issues[0])
    else:
        issue = ConversionResult("skipped", "已取消剩餘影格")
    if not written:
        return issue
    return replace(first_output, status=issue.status, output_count=written,
                   message=f"已輸出 {written}／{len(frames)} 張。{issue.message}。{first_output.message}。")


def select_images(image, options):
    if image.format == "ICO":
        variants = image.ico.sizes()
        selected = (options.input_icon_size,) * 2 if options.input_icon_size else max(variants, key=lambda size: size[0] * size[1])
        if selected not in variants:
            raise ProcessingFailure("ICO 沒有指定的來源尺寸。")
        notes = [f"讀取 {selected[0]} × {selected[1]} 的 ICO，其他尺寸未保留"] if len(variants) > 1 else []
        return (0,), selected, notes
    if image.format == "MPO":
        if options.frames != "first":
            raise ConversionSkipped("MPO 僅可輸出已確認的 SDR 主影像，請選擇第一張。")
        return (0,), None, []
    if (getattr(image, "custom_mimetype", None) or "").endswith("-sequence"):
        raise ConversionSkipped("來源為影像序列，無法可靠分離靜態照片。")
    count = getattr(image, "n_frames", 1)
    offset = int(count > 1 and image.format == "PNG" and bool(image.info.get("default_image")))
    frames = range(offset, count)
    if options.frames == "index":
        index = options.frame_index - 1
        if not 0 <= index < len(frames):
            raise ProcessingFailure(f"指定的影格或頁面不存在。來源共有 {len(frames)} 張。")
        selection = (frames[index],)
    elif options.frames == "all":
        selection = frames
    else:
        selection = (image.tell() if image.format == "HEIF" else offset,)
    notice = "僅輸出所選影像，其他影像未保留" if len(selection) < len(frames) else "已分開輸出，未保留動畫時序或頁面封裝"
    return selection, None, [notice] if len(frames) > 1 else []


def convert_frame(path, stem, frame, variant, options, selection_notes, cancelled):
    source_size = None
    stage = "read"

    def check_cancelled():
        if cancelled():
            raise ConversionCancelled()

    try:
        check_cancelled()
        if options.format not in output_formats():
            return ConversionResult("failed", "此電腦未提供所選格式的編碼器。")
        target = FORMAT_BY_NAME[options.format]
        with ExitStack() as stack:
            own = stack.enter_context
            container = own(open_image(path))
            notes = list(selection_notes)
            if variant:
                original = own(container.ico.getimage(variant))
            elif container.format == "MPO":
                if not is_apple_gain_map_mpo(container):
                    raise ConversionSkipped("無法確認 MPO 的 SDR 主影像，已略過以保留 HDR 或立體影像。")
                if not options.heif_primary:
                    raise ConversionSkipped("含 JPEG HDR 增益圖，請允許略過輔助影像。")
                # Reopen the same stream so auxiliary XMP and EXIF cannot carry over to the primary JPEG.
                original = own(open_image(container.fp))
                notes.append("僅輸出 SDR 主影像，未保留 HDR 增益圖")
            else:
                original = container
                if original.tell() != frame:
                    original.seek(frame)
            if has_auxiliary_images(original):
                if not options.heif_primary:
                    raise ConversionSkipped("含 HEIF 輔助影像，請允許只輸出主影像或選取的照片。")
                notes.append("輔助影像（例如 HDR 增益圖或深度圖）未保留")
            sdr_base = original.format == "HEIF" and options.heif_primary and original.info.get("bit_depth") == 8 and any(
                "gainmap" in kind.lower() for kind in original.info.get("aux", {})
            )
            lower_depth = check_preservation(original, path, options.allow_16bit, embedded=bool(variant),
                                             ignore_aux_gainmap=sdr_base)
            original_orientation = image_orientation(original)
            source_size = original.size
            original.load()
            check_hdr(original, sdr_base)
            check_cancelled()
            stage = "write"
            auto_orient = options.auto_orient and not (options.resize and options.resize.mode == "dpi")
            pixels = orient_pixels(original, original_orientation, auto_orient, own)
            if lower_depth:
                pixels = grayscale_8bit(pixels, own)
                notes.append("SDR 灰階由 16-bit 轉為 8-bit")
            if options.resize and options.resize.mode == "dpi" and target.codec == "PNG" and pixels.mode == "CMYK":
                raise ProcessingFailure("CMYK 來源僅修改 DPI 時請選 TIFF，以保留色彩模式。")
            pixels, profile, color_notes = prepare_pixels(
                pixels, target.codec, options.background, original.info.get("icc_profile"), own
            )
            notes.extend(color_notes)
            if options.resize:
                pixels = resize_image(pixels, options.resize, target.codec, own, notes)
            sizes = tuple(sorted(set(options.icon_sizes)))
            if target.codec == "ICO":
                if not sizes or any(size not in ICO_SIZES for size in sizes):
                    return ConversionResult("failed", "請選擇有效的 ICO 尺寸。")
                pixels = icon_pixels(pixels, sizes, own)
            params = encode_options(original, target.codec, options, profile, original_orientation,
                                    sizes, notes, auto_orient)
            # Start the encoder with explicit metadata instead of inheriting source-only fields.
            pixels.info.clear()
            pixels.getexif().clear()

            def encode(stream):
                if options.compression:
                    compress_to(stream, pixels, target.codec, params, options.compression,
                                path.stat().st_size, check_cancelled, notes)
                else:
                    pixels.save(stream, format=target.codec, **params)
                check_cancelled()
                stream.seek(0)
                with Image.open(stream, formats=[target.codec]) as output:
                    return output.size

            folder = options.folder if options.folder is not None else path.parent
            output, byte_count, output_size = save_unique(folder, stem, target.suffixes[0], encode, check_cancelled)
            message = "轉換完成" if not notes else "轉換完成，" + "、".join(notes)
            return ConversionResult("success", message, output, byte_count, source_size, output_size, 1)
    except ConversionCancelled:
        return ConversionResult("skipped", "已取消，未輸出檔案。", source_size=source_size)
    except ConversionSkipped as error:
        return ConversionResult("skipped", str(error), source_size=source_size)
    except ProcessingFailure as error:
        return ConversionResult("failed", str(error), source_size=source_size)
    except READ_ERRORS as error:
        return ConversionResult("failed", failure_reason(error, stage), source_size=source_size)


def encode_options(original, codec, options, profile, orientation, sizes, notes, auto_orient):
    params = {}
    if codec in ("JPEG", "WEBP"):
        params["quality"] = options.quality
    if codec == "ICO":
        params["sizes"] = [(edge, edge) for edge in sizes]
    if codec == "HEIF":
        params["quality"] = 90
    nclx = original.info.get("nclx_profile")
    if nclx and not profile:
        if codec == "HEIF":
            params.update(nclx_profile=nclx, save_nclx_profile=True)
        elif nclx.get("color_primaries") not in (1, 2) or nclx.get("transfer_characteristics") not in (1, 2, 13):
            notes.append("輸出未保留來源 NCLX 色彩資訊")
    if profile:
        if codec in ICC_CODECS:
            params["icc_profile"] = profile
        else:
            notes.append("輸出格式未保留 ICC 描述檔")
    if options.keep_exif:
        if codec in EXIF_CODECS:
            exif = exif_bytes(original, auto_orient, orientation, options.resize.dpi if options.resize else None)
            if exif:
                params["exif"] = exif
        elif original.getexif() and original.format != "TIFF":
            notes.append("輸出格式未保留 EXIF")
    dpi = (options.resize.dpi,) * 2 if options.resize and options.resize.dpi else original.info.get("dpi")
    if dpi and codec in ("PNG", "JPEG", "TIFF", "BMP"):
        params["dpi"] = dpi
    return params
