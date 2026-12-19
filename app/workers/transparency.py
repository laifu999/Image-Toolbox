from PySide6.QtCore import QObject, QRunnable, Signal
from PySide6.QtGui import QImage

from app.core.errors import ConversionCancelled, ConversionSkipped, ProcessingFailure, failure_reason
from app.core.transparency import process_rgba, read_rgba


class KeySignals(QObject):
    ready = Signal(int, object, str)


class KeyPreviewJob(QRunnable):
    def __init__(self, generation, path, options, point, stop):
        super().__init__()
        self.generation = generation
        self.path = path
        self.options = options
        self.point = point
        self.stop = stop
        self.signals = KeySignals()

    def check(self):
        if self.stop.is_set():
            raise ConversionCancelled()

    def run(self):
        value, message = None, ""
        try:
            self.check()
            with read_rgba(self.path) as rgba:
                self.check()
                if self.point is not None:
                    x, y = self.point
                    value = rgba.getpixel((int(x * rgba.width), int(y * rgba.height)))[:3]
                else:
                    rgba, note = process_rgba(rgba, self.options, self.check)
                    self.check()
                    size = rgba.size
                    rgba.thumbnail((1200, 1200))
                    image = QImage(rgba.tobytes(), rgba.width, rgba.height, rgba.width * 4,
                                   QImage.Format.Format_RGBA8888).copy()
                    value = image, size, self.options.mode, note
        except ConversionCancelled:
            pass
        except (ProcessingFailure, ConversionSkipped) as error:
            message = str(error)
        except Exception as error:
            message = failure_reason(error, "read")
        self.signals.ready.emit(self.generation, value, message)


class FrameSession:
    """One sequential decoder and one source frame, shared by successive preview jobs."""

    def __init__(self, path):
        from threading import Lock

        self.path = path
        self.lock = Lock()
        self.decoder = None
        self.index = -1
        self.bounds_ready = False
        self.bounds = None

    def read(self, index, crop, check):
        from app.core.transparency_animation import common_box, frames

        with self.lock:
            check()
            if crop and not self.bounds_ready:
                self.bounds = common_box(self.path, check)
                self.bounds_ready = True
            if self.decoder is None or index < self.index:
                if self.decoder:
                    self.decoder.close()
                self.decoder = frames(self.path)
                self.index = -1
            while self.index < index:
                check()
                self.current, self.delay = next(self.decoder)
                self.index += 1
            return self.current.copy(), self.delay, self.bounds


def display_image(image):
    from PIL import Image

    image = image.convert("RGBA")
    image.thumbnail((960, 960), Image.Resampling.LANCZOS)
    return QImage(image.tobytes(), image.width, image.height, image.width * 4,
                  QImage.Format.Format_RGBA8888).copy()


class FramePreviewJob(KeyPreviewJob):
    def __init__(self, generation, session, options, point, stop, index):
        super().__init__(generation, session.path, options, point, stop)
        self.session = session
        self.index = index

    def run(self):
        from app.core.transparency_animation import gif_palette, transform

        value, message = None, ""
        try:
            frame, delay, bounds = self.session.read(self.index, self.options.mode == "crop", self.check)
            self.check()
            if self.point is not None:
                x, y = self.point
                value = frame.getpixel((int(x * frame.width), int(y * frame.height)))[:3]
            else:
                source = display_image(frame)
                result, note = transform(frame, self.options, bounds, self.check)
                self.check()
                if self.options.format == "GIF":
                    result = gif_palette(result)
                value = (source, frame.size, display_image(result), result.size, delay, note, self.index)
        except ConversionCancelled:
            pass
        except (ProcessingFailure, ConversionSkipped) as error:
            message = str(error)
        except Exception as error:
            message = failure_reason(error, "read")
        self.signals.ready.emit(self.generation, value, message)
