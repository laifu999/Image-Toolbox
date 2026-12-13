"""Sequential batch scheduling with queued Qt notifications."""

from threading import Event

from PySide6.QtCore import QObject, QRunnable, Signal

from app.core.conversion import ConversionResult, convert_image


class BatchSignals(QObject):
    started = Signal(int)
    result = Signal(int, object)
    finished = Signal()


class ConversionBatch(QRunnable):
    def __init__(self, paths, options, process=None):
        super().__init__()
        self.paths = tuple(paths)
        self.options = options
        self.process = process
        self.signals = BatchSignals()
        self.stop = Event()

    def run(self):
        try:
            for row, path in enumerate(self.paths):
                if self.stop.is_set():
                    self.signals.result.emit(row, ConversionResult("skipped", "已取消，未開始處理。"))
                    continue
                self.signals.started.emit(row)
                try:
                    result = (self.process or convert_image)(path, self.options, self.stop.is_set)
                except Exception:
                    result = ConversionResult("failed", "處理圖片時發生未預期的錯誤。")
                self.signals.result.emit(row, result)
        finally:
            self.signals.finished.emit()
