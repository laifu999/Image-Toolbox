"""Bounded, full-canvas animation processing for the transparency tool."""

from contextlib import closing
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import GifImagePlugin, Image, features

from app.animation.animation import APNGWriter, WebPWriter
from app.animation.models import FormatSettings
from app.core.conversion import ConversionResult
from app.core.errors import ConversionCancelled, ConversionSkipped, ProcessingFailure, failure_reason
from app.core.images import check_dimensions, open_image
from app.core.paths import save_unique
from app.core.transparency import export_key, process_rgba

FORMATS = {"GIF": ".gif", "APNG": ".png", "動態 WebP": ".webp"}


class AnimationResult(ConversionResult):
    copyable = False


def capabilities():
    Image.init()
    errors = {}
    for name, codec in zip(FORMATS, ("GIF", "PNG", "WEBP")):
        if codec not in Image.OPEN or codec not in Image.SAVE or (codec == "WEBP" and not features.check("webp")):
            errors[name] = f"目前 Pillow 缺少 {name} 編解碼器。"
    return errors


def metadata(image):
    check_dimensions(image)
    if image.format not in ("PNG", "GIF", "WEBP") or not image.is_animated:
        raise ProcessingFailure("來源不是支援的動圖。")
    count = image.n_frames - int(bool(image.info.get("default_image")))
    plays = image.info.get("loop", 1)
    if image.format == "GIF" and "loop" in image.info and plays:
        plays += 1  # GIF stores repeats after the first play.
    return count, plays


def frames(path):
    with open_image(path) as image:
        count, _ = metadata(image)
        first = image.n_frames - count
        canvas = Image.new("RGBA", image.size) if image.format == "PNG" else None
        for index in range(first, image.n_frames):
            image.seek(index)
            if canvas is None:
                # GIF and libwebp already decode disposal and local updates.
                frame = image.convert("RGBA")
            else:
                # Decode the local patch without Pillow's masked paste, which
                # would apply partial alpha twice. A poster is never the canvas.
                box = image.dispose_extent
                over, disposal = image.blend_op, image.dispose_op
                image.blend_op = 0
                patch = image.convert("RGBA").crop(box)
                previous = canvas.crop(box) if disposal == 2 else None
                if over:
                    canvas.alpha_composite(patch, box[:2])
                else:
                    canvas.paste(patch, box)
                frame = canvas.copy()
                if disposal == 1:
                    canvas.paste((0, 0, 0, 0), box)
                elif disposal == 2:
                    canvas.paste(previous, box)
            frame.info.clear()
            delay = image.info.get("duration")
            yield frame, Fraction(str(delay)) / 1000 if delay is not None else None


def common_box(path, check):
    bounds = None
    for image, _ in frames(path):
        check()
        box = image.getchannel("A").getbbox()
        if box:
            if bounds:
                l, t, r, b = bounds
                box = min(l, box[0]), min(t, box[1]), max(r, box[2]), max(b, box[3])
            bounds = box
    return bounds


def transform(frame, options, bounds, check):
    if options.mode != "crop":
        return process_rgba(frame, options, check)
    if not bounds:
        return frame, "沒有不透明像素，保留原始尺寸。"
    l, t, r, b = bounds
    p = options.padding
    return frame.crop((max(0, l-p), max(0, t-p), min(frame.width, r+p), min(frame.height, b+p))), ""


def gif_palette(frame):
    transparent = frame.getchannel("A").point([255] * 128 + [0] * 128)
    rgb = frame.convert("RGB")
    rgb.paste((0, 0, 0), mask=transparent)
    indexed = rgb.quantize(colors=255)
    indexed.putpalette(indexed.getpalette()[:765] + [0] * (768 - len(indexed.getpalette()[:765])))
    indexed.paste(255, mask=transparent)
    indexed.info["transparency"] = 255
    return indexed


class GifWriter:
    def __init__(self, path, plays):
        self.file = path.open("wb")
        self.plays = plays

    def add(self, frame, delay):
        indexed = gif_palette(frame)
        first = self.file.tell() == 0
        if first:
            info = dict(background=255, transparency=255, optimize=False)
            if self.plays != 1:
                info["loop"] = max(0, self.plays - 1)
            self.file.writelines(GifImagePlugin.getheader(indexed, info=info)[0])
        self.file.writelines(GifImagePlugin.getdata(
            indexed, duration=int(delay * 1000), transparency=255, disposal=2,
            include_color_table=not first, optimize=False))

    def close(self):
        self.file.write(b";")
        self.file.close()


def writer(path, name, size, count, plays):
    if count < 2:
        raise ProcessingFailure("動圖不足兩幀，無法確保輸出保留動畫。")
    if plays > {"GIF": 65536, "APNG": 4294967295, "動態 WebP": 65535}[name]:
        raise ProcessingFailure("循環次數超出所選格式上限，請改用 APNG。")
    if name == "GIF":
        if max(size) > 65535:
            raise ProcessingFailure("GIF 尺寸不可超過 65535 像素。")
        return GifWriter(path, plays)
    if name == "APNG":
        return APNGWriter(path, size, count, plays, "Balanced")
    if max(size) > 16383:
        raise ProcessingFailure("WebP 尺寸不可超過 16383 像素。")
    return WebPWriter(path, size, count, plays, FormatSettings(webp_effort="Balanced"))


def encode(path, target, options, check):
    with open_image(path) as source:
        count, plays = metadata(source)
        size = source.size
    name = options.format
    bounds = common_box(path, check) if options.mode == "crop" else None
    elapsed = emitted = Fraction()
    rounded = False
    with closing(frames(path)) as decoded:
        frame, delay = next(decoded)
        result, note = transform(frame, options, bounds, check)
        output_size = result.size
        with closing(writer(target, name, output_size, count, plays)) as encoder:
            for index in range(count):
                check()
                if index:
                    frame, delay = next(decoded)
                    result, note = transform(frame, options, bounds, check)
                delay = delay or Fraction()
                elapsed += delay
                if name == "APNG":
                    actual = delay.limit_denominator(65535)
                    if actual.numerator > 65535:
                        actual = delay.limit_denominator(max(1, int(65535 / delay)))
                    if actual.numerator > 65535:
                        raise ProcessingFailure("單幀延遲超出 APNG 上限。")
                else:
                    rate = 100 if name == "GIF" else 1000
                    ticks = max(int(delay > 0), int((elapsed - emitted) * rate + Fraction(1, 2)))
                    if ticks > (65535 if name == "GIF" else 16777215):
                        raise ProcessingFailure("單幀延遲超出所選格式上限。")
                    actual = Fraction(ticks, rate)
                rounded |= abs(actual - delay) > Fraction(1, 10**9)
                emitted += actual
                encoder.add(result, actual)
    check()
    with open_image(target) as output:
        if metadata(output) != (count, plays) or output.size != output_size:
            raise ProcessingFailure("輸出影格數、循環或尺寸不符，未保存檔案。")
    if rounded:
        note += "影格延遲已依輸出格式精度調整。"
    return size, output_size, note


def export(path, options, cancelled=lambda: False):
    if options.format not in FORMATS:
        return export_key(path, options, cancelled)

    def check():
        if cancelled():
            raise ConversionCancelled()

    try:
        check()
        folder = options.folder or path.parent
        suffix = FORMATS[options.format]
        with TemporaryDirectory(dir=folder) as tmp:
            target = Path(tmp) / ("animation" + suffix)
            size, result_size, note = encode(path, target, options, check)

            def write(stream):
                with target.open("rb") as data:
                    while block := data.read(1024 * 1024):
                        check()
                        stream.write(block)

            output, length, _ = save_unique(folder, path.stem + "_transparent", suffix, write, check)
        return AnimationResult("success", note or "動圖處理完成", output, length, size, result_size, 1)
    except ConversionCancelled:
        return AnimationResult("skipped", "已取消，未輸出動圖。")
    except (ProcessingFailure, ConversionSkipped) as error:
        return AnimationResult("failed", str(error))
    except Exception as error:
        return AnimationResult("failed", failure_reason(error, "write"))
