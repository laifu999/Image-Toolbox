"""Pillow codec registration and format capability discovery."""

from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO

from PIL import Image


@dataclass(frozen=True)
class ImageFormat:
    name: str
    codec: str
    suffixes: tuple[str, ...]


FORMATS = (
    ImageFormat("PNG", "PNG", (".png",)),
    ImageFormat("JPG", "JPEG", (".jpg", ".jpeg")),
    ImageFormat("WebP", "WEBP", (".webp",)),
    ImageFormat("BMP", "BMP", (".bmp",)),
    ImageFormat("TIFF", "TIFF", (".tiff", ".tif")),
    ImageFormat("ICO", "ICO", (".ico",)),
    ImageFormat("HEIC", "HEIF", (".heic",)),
    ImageFormat("HEIF", "HEIF", (".heif",)),
)
FORMAT_BY_NAME = {info.name: info for info in FORMATS}
READ_ONLY = {"GIF": (".gif",)}
EXIF_CODECS = frozenset({"PNG", "JPEG", "WEBP", "TIFF", "HEIF"})
ICC_CODECS = EXIF_CODECS


@lru_cache(maxsize=1)
def read_codecs():
    Image.init()
    try:
        import pillow_heif

        pillow_heif.register_heif_opener(decode_threads=2)
        heif_decoder = any("HEVC" in name for name in pillow_heif.libheif_info()["decoders"].values())
    except (ImportError, OSError, RuntimeError):
        heif_decoder = False
    writable = tuple(dict.fromkeys(
        info.codec for info in FORMATS if info.codec in Image.OPEN and (info.codec != "HEIF" or heif_decoder)
    ))
    return writable + tuple(codec for codec in READ_ONLY if codec in Image.OPEN)


def input_suffixes():
    supported = read_codecs()
    formats = ((info.codec, info.suffixes) for info in FORMATS)
    return frozenset(suffix for codec, suffixes in (*formats, *READ_ONLY.items())
                     if codec in supported for suffix in suffixes)


@lru_cache(maxsize=1)
def output_formats():
    """Check the writer and decoder together using real in-memory files."""
    usable = set()
    with Image.new("RGB", (64, 64), "#2365a3") as sample:
        for codec in (codec for codec in read_codecs() if codec not in READ_ONLY):
            if codec not in Image.SAVE:
                continue
            try:
                with BytesIO() as file:
                    sample.save(file, format=codec)
                    file.seek(0)
                    with Image.open(file, formats=[codec]) as decoded:
                        decoded.load()
                        if decoded.size == sample.size:
                            usable.add(codec)
            except (OSError, ValueError, RuntimeError, SyntaxError):
                continue
    return tuple(info.name for info in FORMATS if info.codec in usable)
