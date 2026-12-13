from PySide6.QtCore import Slot

from app.core.metadata import clean_metadata
from app.ui.pages.processing_page import ImageProcessingPage
from app.workers.management import InspectionJob


class InformationPage(ImageProcessingPage):
    process = staticmethod(clean_metadata)

    def __init__(self, tool, defaults, pool, preview_cache):
        super().__init__(tool, defaults, pool, preview_cache)
        self.output.start.setText("移除資料")
        self.parameters.changed.connect(self.refresh_start)

    def has_options(self):
        values = self.parameters.values()
        return self.parameters.scope.currentIndex() != 3 or values["remove_other"] or not values["keep_icc"]

    def select_file(self, entry):
        if entry is self.preview.entry:
            return
        super().select_file(entry)
        self.parameters.set_report(None, loading=entry is not None)
        if entry:
            job = InspectionJob(entry, entry.path)
            job.signals.ready.connect(self.report_ready)
            self.pool.start(job, 3)

    @Slot(object, object)
    def report_ready(self, entry, report):
        if entry is self.preview.entry:
            self.parameters.set_report(report)
