from pathlib import Path
import re
from tempfile import mkdtemp
from uuid import uuid4

from PySide6.QtCore import QBuffer, QIODevice, QMimeData
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QApplication

from app.core.images import MAX_PIXELS


class ClipboardImages:
    def __init__(self):
        self.directory = None
        self.root = None
        self.paths = set()

    def recover_session(self, identity, location):
        # The single-instance lock is held when recovering this installation's scratch space.
        self.root = Path(location) / f"{identity}-clipboard"
        if self.root.is_dir() and self.root.resolve() == self.root.parent.resolve() / self.root.name:
            for child in self.root.iterdir():
                if child.is_file() and not child.is_symlink() and re.fullmatch(r"剪貼簿_[0-9a-f]{8}\.png", child.name):
                    try:
                        child.unlink()
                    except OSError:
                        pass

    def add(self, mime):
        if mime is None:
            raise ValueError("剪貼簿沒有可匯入的圖片。")
        if mime.hasUrls():
            paths = [url.toLocalFile() for url in mime.urls() if url.isLocalFile() and Path(url.toLocalFile()).is_file()]
            if paths:
                return paths
            raise ValueError("剪貼簿沒有本機圖片檔案。")
        image = QImage.fromData(mime.data("image/png"), "PNG") if mime.hasFormat("image/png") else QImage()
        if image.isNull() and mime.hasImage():
            data = mime.imageData()
            if isinstance(data, QPixmap):
                image = data.toImage()
            elif isinstance(data, QImage):
                image = data
        if image.isNull():
            raise ValueError("剪貼簿沒有可匯入的圖片。")
        if image.width() * image.height() > MAX_PIXELS:
            raise ValueError("剪貼簿圖片超過 6,400 萬像素。")
        if self.directory is None:
            self.directory = self.root
            if self.directory is None:
                self.directory = Path(mkdtemp(prefix="image-toolbox-clipboard-"))
            else:
                self.directory.mkdir(exist_ok=True)
                if self.directory.resolve() != self.directory.parent.resolve() / self.directory.name:
                    self.directory = None
                    raise OSError("剪貼簿暫存資料夾的位置無法安全確認。")
        path = self.directory / f"剪貼簿_{uuid4().hex[:8]}.png"
        if not image.save(str(path), "PNG"):
            path.unlink(missing_ok=True)
            raise OSError("無法建立剪貼簿暫存圖片。")
        self.paths.add(path.resolve())
        return [str(path)]

    def release_unused(self, active):
        for path in self.paths - set(active):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                # A preview may still have the file open. Retry on the next refresh or on close.
                continue
            self.paths.discard(path)

    def close(self):
        if self.directory is not None:
            self.release_unused(())
            try:
                self.directory.rmdir()
            except OSError:
                pass
            self.directory = None
            self.paths.clear()


def set_clipboard_image(image, png=None):
    if image.isNull():
        return False
    if png is None:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        png = buffer.data()
    mime = QMimeData()
    mime.setImageData(image)
    if png:
        mime.setData("image/png", png)
    QApplication.clipboard().setMimeData(mime)
    return True
