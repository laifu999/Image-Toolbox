"""Lossless container rewrites for JPEG, PNG and WebP metadata."""

import re
import zlib
from dataclasses import dataclass
from struct import pack, unpack

from app.core.errors import ProcessingFailure

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JPEG_SCAN = re.compile(rb"\xff+([^\xff])")
CODECS = frozenset({"JPEG", "PNG", "WEBP"})
EXIF_MARK = b"Exif\x00\x00"
XMP_MARK = b"http://ns.adobe.com/xap/1.0/\x00"
EXT_XMP = b"http://ns.adobe.com/xmp/extension/\x00"
ICC_MARK = b"ICC_PROFILE\x00"
MAX_FILE = 128 * 1024 * 1024
MAX_TEXT = 4 * 1024 * 1024


@dataclass(frozen=True)
class Chunk:
    tag: int | bytes | None
    data: bytes


def invalid():
    return ProcessingFailure("圖片容器不完整或含未支援的結構，無法安全處理。")


def jpeg_chunks(blob):
    if not blob.startswith(b"\xff\xd8"):
        raise invalid()
    pos = 2
    scanned = False
    while pos < len(blob):
        if blob[pos] != 255:
            raise invalid()
        marker = JPEG_SCAN.match(blob, pos)
        if not marker:
            raise invalid()
        tag = marker[1][0]
        pos = marker.end()
        if tag == 0xD9:
            if not scanned or blob[pos:].strip(b"\x00\xff\r\n\t "):
                raise invalid()
            yield Chunk(None, b"\xff\xd9" + blob[pos:])
            return
        length = int.from_bytes(blob[pos:pos + 2], "big")
        if length < 2 or pos + length > len(blob) or tag in (0, 0xD8) or 0xD0 <= tag <= 0xD7:
            raise invalid()
        yield Chunk(tag, blob[pos + 2:pos + length])
        pos += length
        if tag == 0xDA:
            for found in JPEG_SCAN.finditer(blob, pos):
                code = found[1][0]
                if code and not 0xD0 <= code <= 0xD7:
                    yield Chunk(None, blob[pos:found.start()])
                    pos = found.start()
                    scanned = True
                    break
            else:
                raise invalid()
    raise invalid()


def png_chunks(blob):
    if not blob.startswith(PNG_SIGNATURE):
        raise invalid()
    pos = 8
    while pos + 12 <= len(blob):
        length, tag = unpack(">I4s", blob[pos:pos + 8])
        end = pos + 12 + length
        if end > len(blob):
            raise invalid()
        payload = blob[pos + 8:end - 4]
        crc = zlib.crc32(payload, zlib.crc32(tag))
        if crc != int.from_bytes(blob[end - 4:end], "big"):
            raise invalid()
        yield Chunk(tag, payload)
        pos = end
        if tag == b"IEND":
            if pos != len(blob):
                raise invalid()
            return
    raise invalid()


def webp_chunks(blob):
    if blob[:4] != b"RIFF" or blob[8:12] != b"WEBP" or int.from_bytes(blob[4:8], "little") + 8 != len(blob):
        raise invalid()
    pos = 12
    while pos + 8 <= len(blob):
        tag, size = unpack("<4sI", blob[pos:pos + 8])
        end = pos + 8 + size
        if end + (size & 1) > len(blob):
            raise invalid()
        yield Chunk(tag, blob[pos + 8:end])
        pos = end + (size & 1)
    if pos != len(blob):
        raise invalid()


def read_chunks(blob, codec):
    return list({"JPEG": jpeg_chunks, "PNG": png_chunks, "WEBP": webp_chunks}[codec](blob))


def write_chunks(stream, codec, chunks):
    if codec == "JPEG":
        stream.write(b"\xff\xd8")
        for chunk in chunks:
            if chunk.tag is not None:
                if len(chunk.data) > 65533:
                    raise ProcessingFailure("修改後的 JPEG 中繼資料超出區段容量。")
                stream.write(pack(">BBH", 255, chunk.tag, len(chunk.data) + 2))
            stream.write(chunk.data)
    elif codec == "PNG":
        stream.write(PNG_SIGNATURE)
        for chunk in chunks:
            stream.write(pack(">I4s", len(chunk.data), chunk.tag))
            stream.write(chunk.data)
            stream.write(pack(">I", zlib.crc32(chunk.data, zlib.crc32(chunk.tag))))
    else:
        flags = {b"ICCP": 0x20, b"EXIF": 0x08, b"XMP ": 0x04}
        active = sum(value for tag, value in flags.items() if any(chunk.tag == tag for chunk in chunks))
        size = 4 + sum(8 + len(chunk.data) + (len(chunk.data) & 1) for chunk in chunks)
        stream.write(pack("<4sI4s", b"RIFF", size, b"WEBP"))
        for chunk in chunks:
            data = chunk.data
            if chunk.tag == b"VP8X":
                if len(data) != 10:
                    raise invalid()
                data = bytes([(data[0] & ~0x2C) | active]) + data[1:]
            stream.write(pack("<4sI", chunk.tag, len(data)))
            stream.write(data)
            if len(data) & 1:
                stream.write(b"\x00")


def png_text(chunk):
    key, sep, payload = chunk.data.partition(b"\x00")
    if not sep:
        raise invalid()
    return key.lower(), payload


def metadata_kind(codec, chunk):
    tag, data = chunk.tag, chunk.data
    if codec == "JPEG":
        if tag == 0xE1:
            for prefix, kind in ((EXIF_MARK, "exif"), (XMP_MARK, "xmp"), (EXT_XMP, "ext_xmp")):
                if data.startswith(prefix):
                    return kind
        if tag == 0xE2 and data.startswith(ICC_MARK):
            return "icc"
        if tag in (0xED, 0xFE):
            return "other"
    elif codec == "WEBP":
        return {b"EXIF": "exif", b"XMP ": "xmp", b"ICCP": "icc"}.get(tag)
    else:
        if tag in (b"eXIf", b"iCCP"):
            return "exif" if tag == b"eXIf" else "icc"
        if tag in (b"tEXt", b"zTXt", b"iTXt"):
            key, _ = png_text(chunk)
            if key == b"xml:com.adobe.xmp":
                return "xmp"
            if key == b"raw profile type exif":
                return "raw_exif"
            if key == b"raw profile type xmp":
                return "ext_xmp"
            return "other"
    return None


def read_xmp(codec, chunk):
    if codec == "JPEG":
        return chunk.data[len(XMP_MARK):]
    if codec == "WEBP":
        return chunk.data
    _, body = png_text(chunk)
    if chunk.tag == b"tEXt":
        return body
    if chunk.tag == b"zTXt":
        if not body.startswith(b"\x00"):
            raise invalid()
        return inflate(body[1:])
    if len(body) < 2 or body[0] not in (0, 1) or body[1] != 0:
        raise invalid()
    fields = body[2:].split(b"\x00", 2)
    if len(fields) != 3:
        raise invalid()
    return inflate(fields[2]) if body[0] else fields[2]


def inflate(blob):
    decoder = zlib.decompressobj()
    result = decoder.decompress(blob, MAX_TEXT + 1)
    if len(result) > MAX_TEXT or not decoder.eof:
        raise invalid()
    return result


def write_xmp(codec, chunk, xml):
    if codec == "JPEG":
        return Chunk(chunk.tag, XMP_MARK + xml)
    if codec == "WEBP":
        return Chunk(chunk.tag, xml)
    return Chunk(b"iTXt", b"XML:com.adobe.xmp\x00\x00\x00\x00\x00" + xml)
