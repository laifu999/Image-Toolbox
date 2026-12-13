from threading import Event

from PySide6.QtCore import QObject, QRunnable, Signal

from app.core.image_info import ImageInformation, read_image_information
from app.core.rename import RenameOutcome, run_rename, undo_rename


class InspectionSignals(QObject):
    ready = Signal(object, object)


class InspectionJob(QRunnable):
    def __init__(self, token, path):
        super().__init__()
        self.token, self.path = token, path
        self.signals = InspectionSignals()

    def run(self):
        try:
            report = read_image_information(self.path)
        except Exception:
            report = ImageInformation({}, error="無法讀取圖片資訊。")
        self.signals.ready.emit(self.token, report)


class RenameSignals(QObject):
    progress = Signal(int, int)
    finished = Signal(object)


class RenameJob(QRunnable):
    def __init__(self, items=(), copied=True, journal=None):
        super().__init__()
        self.items, self.copied, self.journal = items, copied, journal
        self.stop = Event()
        self.signals = RenameSignals()

    def run(self):
        try:
            controls = (self.stop.is_set, self.signals.progress.emit)
            if self.journal is None:
                result = run_rename(self.items, self.copied, *controls)
            else:
                result = undo_rename(self.journal, *controls)
        except Exception:
            result = RenameOutcome("failed", "發生未預期的檔案錯誤，請確認來源及輸出位置。")
        self.signals.finished.emit(result)
