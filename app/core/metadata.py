"""Verified metadata edits. Lossless edits retain the compressed image payload."""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from struct import error as StructError
from xml.etree import ElementTree as ET

from PIL import Image

from app.core.conversion import ConversionResult, READ_ERRORS
from app.core.errors import ConversionCancelled, ConversionSkipped, ProcessingFailure, failure_reason
from app.core.image_info import CAMERA_TAGS, EXIF_IFD, GPS_IFD, ORIENTATION
from app.core.images import TRANSFORMS, check_preservation, open_image
from app.core.metadata_containers import (
    CODECS, EXIF_MARK, MAX_FILE, MAX_TEXT, Chunk, metadata_kind, png_text, read_chunks, read_xmp,
    write_chunks, write_xmp,
)
from app.core.paths import save_unique

GPS_NAMES = {"latitude", "longitude", "altitude", "locationgpslatitude", "locationgpslongitude"}
CAMERA_NAMES = {
    "make", "model", "lens", "lensmodel", "lensmake", "lensserialnumber", "lensspecification",
    "datetimeoriginal", "datetimedigitized", "createdate", "subsectimeoriginal", "offsettimeoriginal",
    "exposuretime", "fnumber", "shutterspeedvalue", "aperturevalue", "exposurebiasvalue", "focallength",
    "focallengthin35mmfilm", "iso", "isospeed", "isospeedratings", "photographicsensitivity",
    "whitebalance", "meteringmode", "flash", "exposureprogram", "exposuremode", "brightnessvalue",
    "lightsource", "serialnumber", "bodyserialnumber", "cameraserialnumber", "ownername",
    "cameraownername", "makernote", "digitalzoomratio", "sensingmethod",
}


@dataclass(frozen=True)
class MetadataOptions:
    folder: Path | None = None
    scope: str = "gps"
    remove_other: bool = False
    keep_icc: bool = True
    allow_reencode: bool = False

    @property
    def has_changes(self):
        return self.scope != "none" or self.remove_other or not self.keep_icc


def clean_metadata(path, options, cancelled=lambda: False):
    path = Path(path)
    size = None
    stage = "read"

    def check_cancelled():
        if cancelled():
            raise ConversionCancelled()

    try:
        check_cancelled()
        if not options.has_changes:
            raise ProcessingFailure("請選擇至少一項要移除的中繼資料。")
        with open_image(path) as source:
            codec, size = source.format, source.size
            if codec not in CODECS:
                raise ConversionSkipped("此格式僅支援讀取資訊。中繼資料移除支援 JPG、PNG、WebP。")
            if path.stat().st_size > MAX_FILE:
                raise ConversionSkipped("檔案超過 128 MiB，已略過以限制記憶體用量。")
            with path.open("rb") as stream:
                blob = stream.read(MAX_FILE + 1)
            if len(blob) > MAX_FILE:
                raise ConversionSkipped("檔案超過 128 MiB，已略過以限制記憶體用量。")
            chunks = read_chunks(blob, codec)
            edited, before_orientation, after_orientation = edit_chunks(chunks, codec, options)
            if edited == chunks:
                raise ConversionSkipped("未找到選取的中繼資料。")
            check_cancelled()
            stage = "write"
            reencoded = before_orientation != after_orientation
            expected_size = size
            if reencoded:
                if after_orientation != 1:
                    raise ProcessingFailure("EXIF 與 XMP 的方向互相衝突，無法保證顯示方向。")
                if not options.allow_reencode:
                    raise ConversionSkipped("移除此方向資訊會改變顯示方向。請允許重排像素並重新編碼。")
                if getattr(source, "n_frames", 1) != 1:
                    raise ConversionSkipped("多影格圖片需要重排像素，無法安全保留所有影格及方向。")
                if any(metadata_kind(codec, chunk) in ("ext_xmp", "raw_exif") for chunk in edited):
                    raise ConversionSkipped("來源含無法安全校正的延伸方向資料。")
                check_preservation(source, path)
                source.load()
                with source.transpose(TRANSFORMS[before_orientation]) as pixels:
                    expected_size = pixels.size
                    edited = rebuild_with_pixels(codec, pixels, edited)
            expected_icc = tuple(chunk.data for chunk in chunks if metadata_kind(codec, chunk) == "icc") if options.keep_icc else ()

            def encode(stream):
                write_chunks(stream, codec, edited)
                check_cancelled()
                stream.seek(0)
                verify_edit(stream, codec, options, expected_icc, expected_size, after_orientation)
                return expected_size

            output, length, dimensions = save_unique(options.folder or path.parent, path.stem, path.suffix,
                                                    encode, check_cancelled)
        message = ("已重排並重新編碼（JPG 有損），已驗證所選資料移除" if reencoded and codec == "JPEG"
                   else "已無損重排像素，已驗證所選資料移除" if reencoded
                   else "已驗證所選資料移除，保留原始壓縮影像")
        return ConversionResult("success", message, output, length, size, dimensions, 1)
    except ConversionSkipped as error:
        return ConversionResult("skipped", str(error), source_size=size)
    except ConversionCancelled:
        return ConversionResult("skipped", "已取消，未輸出檔案。", source_size=size)
    except ProcessingFailure as error:
        return ConversionResult("failed", str(error), source_size=size)
    except (*READ_ERRORS, ET.ParseError, StructError, OverflowError) as error:
        return ConversionResult("failed", failure_reason(error, stage), source_size=size)


def read_exif(data):
    exif = Image.Exif()
    exif.load(data)
    if EXIF_IFD in exif:
        exif.get_ifd(EXIF_IFD)
    if GPS_IFD in exif:
        exif.get_ifd(GPS_IFD)
    return exif


def local_tag(tag):
    return tag.split("}")[-1].lower()


def match_tag(scope, tag):
    name = local_tag(tag)
    if scope == "gps":
        return name.startswith("gps") or name in GPS_NAMES
    return scope == "camera" and name in CAMERA_NAMES


def read_xml(xml):
    if (len(xml) > MAX_TEXT or b"\x00" in xml.rstrip(b"\x00")
            or b"<!doctype" in xml.lower() or b"<!entity" in xml.lower()):
        raise ProcessingFailure("XMP 資料使用未支援的結構，無法安全選擇性移除。")
    return ET.fromstring(xml.rstrip(b"\x00").strip())


def edit_xml(root, scope):
    changed = False
    for element in root.iter():
        for attr in tuple(element.attrib):
            if match_tag(scope, attr):
                del element.attrib[attr]
                changed = True
        for child in list(element):
            if match_tag(scope, child.tag):
                element.remove(child)
                changed = True
    return changed


def xml_orientations(root):
    values = []
    for element in root.iter():
        if local_tag(element.tag) == "orientation":
            values.append(element.text or "")
        values.extend(value for attr, value in element.attrib.items() if local_tag(attr) == "orientation")
    return {int(value.strip()) for value in values if value.strip() in "12345678" and len(value.strip()) == 1}


def effective_orientation(exif, xmp):
    if len(exif) > 1 or (not exif and len(xmp) > 1):
        raise ProcessingFailure("來源包含互相衝突的方向標記。")
    return next(iter(exif or xmp), 1)


def edit_chunks(chunks, codec, options):
    retained = []
    exif_before, exif_after, xmp_before, xmp_after = set(), set(), set(), set()
    for chunk in chunks:
        kind = metadata_kind(codec, chunk)
        if kind == "exif":
            exif = read_exif(chunk.data)
            orientation = exif.get(ORIENTATION)
            if orientation in ORIENT_VALUES:
                exif_before.add(orientation)
            if options.scope == "all":
                continue
            if orientation in ORIENT_VALUES:
                exif_after.add(orientation)
            remove = {GPS_IFD} if options.scope == "gps" else CAMERA_TAGS | {EXIF_IFD} if options.scope == "camera" else ()
            present = set(exif).intersection(remove)
            if present:
                for tag in present:
                    del exif[tag]
                if not exif:
                    continue
                data = exif.tobytes()
                chunk = Chunk(chunk.tag, data if chunk.data.startswith(EXIF_MARK) else data[len(EXIF_MARK):])
        elif kind == "raw_exif":
            # ImageMagick's raw textual EXIF may include the only orientation.
            if options.scope != "none" or options.remove_other:
                raise ConversionSkipped("含舊式文字 EXIF，無法安全確認方向與指定欄位。")
        elif kind == "xmp":
            root = read_xml(read_xmp(codec, chunk))
            orientations = xml_orientations(root)
            xmp_before.update(orientations)
            if options.remove_other:
                continue
            xmp_after.update(orientations)
            if edit_xml(root, options.scope):
                chunk = write_xmp(codec, chunk, ET.tostring(root, encoding="utf-8"))
        elif kind == "ext_xmp":
            if options.remove_other or options.scope != "none":
                raise ConversionSkipped("含延伸 XMP，無法安全驗證其中的方向或指定欄位。")
        elif kind == "other":
            if options.remove_other:
                continue
            if codec == "PNG" and match_tag(options.scope, png_text(chunk)[0].decode("latin-1")):
                continue
        elif kind == "icc" and not options.keep_icc:
            continue
        retained.append(chunk)
    before = effective_orientation(exif_before, xmp_before)
    after = effective_orientation(exif_after, xmp_after)
    # EXIF-aware viewers may stop applying a transform even if XMP still declares it.
    if before in TRANSFORMS and exif_before and not exif_after and xmp_after and after == before:
        retained = normalize_xmp(retained, codec)
        after = 1
    return retained, before, after


ORIENT_VALUES = {1, *TRANSFORMS}


def normalize_xmp(chunks, codec):
    output = []
    for chunk in chunks:
        kind = metadata_kind(codec, chunk)
        if kind == "xmp":
            root = read_xml(read_xmp(codec, chunk))
            for element in root.iter():
                if local_tag(element.tag) == "orientation":
                    element.text = "1"
                for attr in element.attrib:
                    if local_tag(attr) == "orientation":
                        element.attrib[attr] = "1"
            chunk = write_xmp(codec, chunk, ET.tostring(root, encoding="utf-8"))
        output.append(chunk)
    return output


def rebuild_with_pixels(codec, pixels, selected):
    with BytesIO() as stream:
        options = {"quality": 95, "subsampling": 0} if codec == "JPEG" else {"lossless": True, "exact": True} if codec == "WEBP" else {}
        if codec == "PNG" and "transparency" in pixels.info:
            options["transparency"] = pixels.info["transparency"]
        pixels.info.clear()
        pixels.save(stream, format=codec, **options)
        base = [chunk for chunk in read_chunks(stream.getvalue(), codec) if metadata_kind(codec, chunk) is None]
    selected = normalize_xmp(selected, codec)
    extras = [chunk for chunk in selected if metadata_kind(codec, chunk) is not None]
    if codec == "PNG":
        extras.extend(chunk for chunk in selected if chunk.tag in (b"pHYs", b"gAMA", b"cHRM", b"sRGB", b"sBIT", b"cICP"))
        return [base[0], *extras, *base[1:]]
    if codec == "WEBP":
        if extras and base[0].tag != b"VP8X":
            width, height = pixels.size
            flags = 0x10 if pixels.has_transparency_data else 0
            base.insert(0, Chunk(b"VP8X", bytes([flags, 0, 0, 0]) + (width - 1).to_bytes(3, "little")
                                 + (height - 1).to_bytes(3, "little")))
        color = [chunk for chunk in extras if chunk.tag == b"ICCP"]
        return [base[0], *color, *base[1:], *(chunk for chunk in extras if chunk.tag != b"ICCP")]
    jfif = next((chunk for chunk in selected if chunk.tag == 0xE0 and chunk.data.startswith(b"JFIF\x00")), None)
    if jfif and base[0].tag == 0xE0 and len(jfif.data) >= 14:
        # Preserve the density while dropping any unrotated embedded thumbnail.
        base[0] = Chunk(0xE0, base[0].data[:7] + jfif.data[7:12] + base[0].data[12:])
    return [base[0], *extras, *base[1:]]


def verify_edit(stream, codec, options, expected_icc, expected_size, orientation):
    stream.seek(0)
    chunks = read_chunks(stream.read(), codec)
    checked, actual_orientation, _ = edit_chunks(chunks, codec, options)
    icc = tuple(chunk.data for chunk in chunks if metadata_kind(codec, chunk) == "icc")
    if chunks != checked or icc != expected_icc or actual_orientation != orientation:
        raise ProcessingFailure("輸出驗證失敗，未發佈檔案。")
    stream.seek(0)
    with Image.open(stream, formats=[codec]) as image:
        if image.size != expected_size:
            raise ProcessingFailure("輸出的顯示尺寸驗證失敗，未發佈檔案。")
