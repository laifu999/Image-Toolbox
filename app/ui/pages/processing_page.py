from PySide6.QtCore import QSize, Slot
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QMessageBox

from app.ui.pages.tool_page import ToolPage
from app.utils.media import file_size, resolution
from app.workers.conversion import ConversionBatch
from app.workers.image_preview import ImagePreviewJob


class ImageProcessingPage(ToolPage):
    process = None

    def __init__(self, tool, defaults, pool, preview_cache):
        super().__init__(tool, defaults)
        self.pool = pool
        self.preview_cache = preview_cache
        self.preview_active = set()
        self.preview_waiting = {}
        self.batch = None
        self.entries = ()
        self.tallies = {}
        self.output.start.clicked.connect(self.start)
        self.output.cancel.clicked.connect(self.cancel)
        self.files.updated.connect(self.refresh_start)
        self.files.model.thumbnail_requested.connect(self.queue_thumbnail)

    def refresh_start(self):
        self.output.start.setEnabled(self.batch is None and self.files.model.rowCount() > 0
                                     and self.has_options())

    def has_options(self):
        return self.parameters.format.count() > 0

    def batch_options(self):
        return self.parameters.options(self.output.field.text())

    def start(self):
        if self.batch is not None or not self.files.model.entries:
            return
        try:
            options = self.batch_options()
            if options is None:
                return
            self.validate_clipboard_destination(options.folder)
        except ValueError as error:
            QMessageBox.warning(self, "請檢查輸出設定", str(error))
            return
        if options.folder is not None and not options.folder.is_dir():
            QMessageBox.warning(self, "無法使用輸出資料夾", "請選擇有效的資料夾，或使用原資料夾。")
            return
        self.entries = tuple(self.files.model.entries)
        self.tallies = dict.fromkeys(("success", "failed", "skipped"), 0)
        self.batch = ConversionBatch((entry.path for entry in self.entries), options, self.process)
        self.batch.signals.started.connect(self.file_started)
        self.batch.signals.result.connect(self.file_finished)
        self.batch.signals.finished.connect(self.batch_finished)
        self.files.set_editable(False)
        self.parameters.setEnabled(False)
        self.refresh_start()
        self.output.cancel.setEnabled(True)
        self.output.progress.setRange(0, len(self.entries))
        self.update_counts()
        for entry in self.entries:
            entry.result = None
            entry.status = "等待處理"
            entry.reason = ""
        self.files.model.dataChanged.emit(self.files.model.index(0, 3),
                                          self.files.model.index(len(self.entries) - 1, 3))
        self.show_result(self.preview.entry)
        self.pool.start(self.batch, 10)

    def cancel(self):
        if self.batch is not None:
            self.batch.stop.set()
            self.output.cancel.setEnabled(False)
            self.output.cancel.setText("取消中…")

    @Slot(int)
    def file_started(self, row):
        entry = self.entries[row]
        entry.status = "處理中"
        self.files.model.refresh_entry(entry, 3, 3)
        if entry is self.preview.entry:
            self.show_result(entry)

    @Slot(int, object)
    def file_finished(self, row, result):
        entry = self.entries[row]
        entry.result = result
        entry.status = {"success": "成功", "failed": "失敗", "skipped": "略過"}[result.status]
        entry.reason = result.message
        if result.source_size and entry.image_size is None:
            entry.image_size = QSize(*result.source_size)
        self.files.model.refresh_entry(entry, 2, 3)
        self.tallies[result.status] += 1
        self.update_counts()
        if entry is self.preview.entry:
            self.show_result(entry)

    @Slot()
    def batch_finished(self):
        self.batch = None
        self.entries = ()
        self.files.set_editable(True)
        self.parameters.setEnabled(True)
        self.output.cancel.setText("取消處理")
        self.output.cancel.setEnabled(False)
        self.refresh_start()
        self.show_result(self.preview.entry)

    def update_counts(self):
        done = sum(self.tallies.values())
        total = self.output.progress.maximum()
        self.output.progress.setValue(done)
        self.output.progress.setToolTip(f"已結束 {done}／{total} 個項目")
        success, failed, skipped = (self.tallies[key] for key in ("success", "failed", "skipped"))
        self.output.counts.setText(f"成功 {success}　失敗 {failed}　略過 {skipped}")

    def select_file(self, entry):
        if self.preview.entry is entry:
            return
        self.preview.entry = entry
        self.preview_waiting.clear()
        self.preview.source_size = QSize()
        if entry:
            self.preview.details.setText(f"{file_size(entry.bytes)}")
            self.preview.details.setToolTip(str(entry.path))
            self.preview.canvas.show_image(QImage(), QSize(), "正在載入原始圖片…")
            self.queue_preview(("original", entry, entry.path), entry.path)
        else:
            self.preview.details.setText("尚未選取檔案")
            self.preview.details.setToolTip("")
            self.preview.canvas.show_image(QImage(), QSize(), "匯入檔案後可在此預覽")
        self.show_result(entry)

    def show_result(self, entry):
        self.preview_waiting.pop("output", None)
        result = entry.result if entry else None
        self.output.select_entry(entry)
        canvas = self.preview.result_canvas
        details = self.preview.result_details
        details.setVisible(result is not None)
        details.setToolTip("")
        if result is None:
            message = entry.status if entry and self.batch else "處理完成後顯示輸出預覽"
            canvas.show_image(QImage(), QSize(), message)
        elif result.output is None:
            details.setText(result.message)
            canvas.show_image(QImage(), QSize(), entry.status)
        else:
            before = f"{resolution(QSize(*result.source_size))} · {file_size(entry.bytes)}"
            after = f"{resolution(QSize(*result.output_size))} · {file_size(result.output_bytes)}"
            text = f"{result.output.name}\n原始 {before}\n輸出 {after}"
            if self.key == "compress" and entry.bytes:
                change = 100 * (1 - result.output_bytes / entry.bytes)
                direction = "減少" if change >= 0 else "增加"
                text += f"（{direction} {abs(change):.1f}%）"
            if result.output_count > 1:
                text += f"\n預覽第一張，共輸出 {result.output_count} 張"
            if result.message != "轉換完成":
                text += f"\n{result.message}"
            details.setText(text)
            details.setToolTip(str(result.output))
            message = "批次結束後載入輸出預覽" if self.batch else "正在載入輸出圖片…"
            canvas.show_image(QImage(), QSize(), message)
            if self.batch is None:
                self.queue_preview(("output", entry, result), result.output)

    def queue_preview(self, token, path):
        kind = token[0]
        key = self.preview_cache.key(path)
        cached = self.preview_cache.get(key)
        if cached is not None:
            self.display_preview(token, *cached)
            return
        if kind in self.preview_active:
            self.preview_waiting[kind] = (token, path)
            return
        self.preview_active.add(kind)
        job = ImagePreviewJob((token, key), path, 1200)
        job.signals.ready.connect(self.preview_ready)
        self.pool.start(job, 2)

    def queue_thumbnail(self, token):
        job = ImagePreviewJob(token, token[1], 72)
        job.signals.ready.connect(self.thumbnail_ready)
        self.pool.start(job, 0)

    @Slot(object, QImage, QSize)
    def thumbnail_ready(self, token, image, size):
        if self.files.model.finish_thumbnail(token, image, size):
            self.files.table.viewport().update()

    @Slot(object, QImage, QSize)
    def preview_ready(self, token, image, size):
        request, key = token
        kind = request[0]
        self.preview_active.discard(kind)
        self.preview_cache.put(key, image, size)
        self.display_preview(request, image, size)
        pending = self.preview_waiting.pop(kind, None)
        if pending is not None:
            self.queue_preview(*pending)

    def display_preview(self, token, image, size):
        kind, entry, result = token
        if entry is not self.preview.entry:
            return
        if kind == "original":
            if entry.path != result:
                return
            self.preview.source_size = size
            self.preview.details.setText(f"{resolution(size)} · {file_size(entry.bytes)}")
            self.preview.canvas.show_image(image, size, "無法預覽此來源圖片")
        elif entry.result is result:
            self.preview.result_canvas.show_image(image, size, "已輸出檔案，但無法載入預覽")
