"""Decode bounded previews without touching GUI widgets."""

from contextlib import nullcontext

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QObject, QRunnable, QSize, Qt, Signal
from PySide6.QtGui import QColorSpace, QImage

from app.core.images import TRANSFORMS, check_dimensions, image_orientation, open_image


class PreviewSignals(QObject):
    ready = Signal(object, QImage, QSize)


class ImagePreviewJob(QRunnable):
    def __init__(self, token, path, limit):
        super().__init__()
        self.token = token
        self.path = path
        self.limit = limit
        self.signals = PreviewSignals()

    def run(self):
        image = QImage()
        size = QSize()
        try:
            with open_image(self.path) as source:
                size = QSize(*source.size)
                orientation = image_orientation(source)
                if source.format != "TIFF" and orientation in (5, 6, 7, 8):
                    size.transpose()
                check_dimensions(source)
                if self.limit is not None:
                    source.thumbnail((self.limit, self.limit))
                rotated = source.format != "TIFF" and orientation in TRANSFORMS
                view_context = source.transpose(TRANSFORMS[orientation]) if rotated else nullcontext(source)
                with view_context as view, view.convert("RGBA") as preview:
                    rgba = preview.tobytes()
                    image = QImage(rgba, preview.width, preview.height, preview.width * 4,
                                   QImage.Format.Format_RGBA8888).copy()
                    profile = source.info.get("icc_profile")
                    if profile:
                        space = QColorSpace.fromIccProfile(profile)
                        if space.isValid() and space.colorModel() == QColorSpace.ColorModel.Rgb:
                            image.setColorSpace(space)
        except Exception:
            # Missing, unsupported and damaged preview files are reported by the calling page.
            pass
        self.signals.ready.emit(self.token, image, size)


class ClipboardImageSignals(QObject):
    ready = Signal(QImage, QByteArray)


class ClipboardImageJob(ImagePreviewJob):
    def __init__(self, path):
        super().__init__(None, path, None)
        self.encoded = ClipboardImageSignals()
        self.signals.ready.connect(self.encode, type=Qt.ConnectionType.DirectConnection)

    def encode(self, _token, image, _size):
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not image.isNull():
            image.save(buffer, "PNG")
        self.encoded.ready.emit(image, buffer.data())
