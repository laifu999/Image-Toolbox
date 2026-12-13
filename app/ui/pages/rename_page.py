from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, Slot
from PySide6.QtWidgets import QMessageBox

from app.core.conversion import ConversionResult
from app.core.errors import ProcessingFailure
from app.core.rename import RenameItem
from app.ui.pages.processing_page import ImageProcessingPage
from app.widgets.common import button, label
from app.workers.management import InspectionJob, RenameJob


class RenamePage(ImageProcessingPage):
    def __init__(self, tool, defaults, pool, preview_cache):
        self.journal = None
        self.reports = {}
        self.pending = set()
        self.undoing = False
        super().__init__(tool, defaults, pool, preview_cache)
        self.output.start.setText("重新命名")
        self.undo = button("復原本次")
        self.output.actions.insertWidget(self.output.actions.count() - 1, self.undo)
        self.undo.setEnabled(False)
        self.undo.clicked.connect(self.start_undo)
        self.notice = label("", "muted", True)
        self.notice.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.output.widget.layout().addWidget(self.notice)
        self.notice.hide()
        self.files.reordered.connect(self.manual_order)
        self.files.updated.connect(self.refresh_names)
        self.parameters.changed.connect(self.refresh_names)
        self.output.field.textChanged.connect(self.refresh_names)

    def has_options(self):
        return self.batch is None

    def manual_order(self):
        with QSignalBlocker(self.parameters.order):
            self.parameters.order.setCurrentIndex(0)
        self.parameters.notify()

    def refresh_names(self):
        if self.batch is not None:
            return
        self.output.use_source_only(self.parameters.mode.currentIndex() == 1)
        rules = self.parameters.rules()
        order = self.parameters.order.currentIndex()
        entries = self.files.model.entries
        for entry in tuple(self.reports.keys() - set(entries)):
            del self.reports[entry]
        if order == 2 or rules.needs_date:
            for entry in entries:
                if entry not in self.reports and entry not in self.pending:
                    self.pending.add(entry)
                    job = InspectionJob(entry, entry.path)
                    job.signals.ready.connect(self.date_ready)
                    self.pool.start(job, 1)
        descending = self.parameters.descending.isChecked()
        if order == 1:
            sorted_entries = sorted(entries, key=lambda item: item.path.name.casefold(), reverse=descending)
        elif order == 2:
            available = [entry for entry in entries if self.capture_time(entry) is not None]
            sorted_entries = sorted(available, key=self.capture_time, reverse=descending)
            sorted_entries.extend(entry for entry in entries if self.capture_time(entry) is None)
        elif order:
            key = (lambda item: item.modified_ns) if order == 3 else (lambda item: item.bytes)
            sorted_entries = sorted(entries, key=key, reverse=descending)
        else:
            sorted_entries = entries
        if list(entries) != list(sorted_entries):
            self.files.order(sorted_entries)
        errors = []
        names = []
        for row, entry in enumerate(self.files.model.entries):
            try:
                if rules.needs_date and entry in self.pending:
                    raise ProcessingFailure("正在讀取拍攝日期…")
                name = rules.name_for(entry.path, row, self.capture_time(entry))
            except ProcessingFailure as error:
                name = f"— {error}"
                errors.append(str(error))
            names.append(name)
        self.planned_names = tuple(names) if not errors else ()
        self.preview.show_names(self.files.model.entries, lambda _path, row: names[row])
        self.refresh_start()

    def refresh_start(self):
        self.output.start.setEnabled(self.batch is None and bool(getattr(self, "planned_names", ())))

    def capture_time(self, entry):
        report = self.reports.get(entry)
        return report.date_taken if report else None

    @Slot(object, object)
    def date_ready(self, entry, report):
        self.pending.discard(entry)
        if entry in self.files.model.rows_by_entry:
            self.reports[entry] = report
            self.refresh_names()

    def show_result(self, entry):
        self.output.select_entry(entry)

    def confirm(self, title, text):
        dialog = QMessageBox(QMessageBox.Icon.Question, title, text, parent=self)
        yes = dialog.addButton("確認", QMessageBox.ButtonRole.AcceptRole)
        no = dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(no)
        dialog.exec()
        return dialog.clickedButton() is yes

    def start(self):
        if self.batch is not None or not self.planned_names:
            return
        copied = self.parameters.mode.currentIndex() == 0
        folder = self.output.field.text() if copied else ""
        try:
            self.validate_clipboard_destination(folder, copy=copied)
        except ValueError as error:
            QMessageBox.warning(self, "請檢查輸出設定", str(error))
            return
        items = tuple(RenameItem(entry.path, (Path(folder) if folder else entry.path.parent) / name)
                      for entry, name in zip(self.files.model.entries, self.planned_names))
        if not copied and not self.confirm("確認直接重新命名", "將在原資料夾變更原始檔名。確認後會先檢查所有目標衝突，檔案內容會保留。"):
            return
        self.run_job(RenameJob(items, copied), undoing=False)

    def start_undo(self):
        if self.batch is not None or self.journal is None:
            return
        if self.journal.copied and not self.confirm("復原複製", "要移除本批次建立、仍未修改的副本嗎？"):
            return
        self.run_job(RenameJob(journal=self.journal), undoing=True)

    def run_job(self, job, undoing):
        self.batch = job
        self.undoing = undoing
        self.notice.hide()
        self.output.progress.setRange(0, len(job.items) or len(job.journal.items))
        self.output.progress.setValue(0)
        self.output.cancel.setEnabled(True)
        self.output.start.setEnabled(False)
        self.undo.setEnabled(False)
        self.files.set_editable(False)
        self.parameters.setEnabled(False)
        job.signals.progress.connect(self.progress_changed)
        job.signals.finished.connect(self.rename_finished)
        self.pool.start(job, 10)

    @Slot(int, int)
    def progress_changed(self, done, total):
        self.output.progress.setMaximum(total)
        self.output.progress.setValue(done)
        self.output.progress.setToolTip(f"已執行 {done}／{total} 個檔案步驟")

    @Slot(object)
    def rename_finished(self, outcome):
        job = self.batch
        entries = tuple(self.files.model.entries)
        outcome_items = job.journal.items if self.undoing else job.items
        self.batch = None
        self.output.cancel.setText("取消處理")
        self.output.cancel.setEnabled(False)
        self.files.set_editable(True)
        self.parameters.setEnabled(True)
        self.notice.setText(outcome.message)
        self.notice.show()
        count = len(outcome_items)
        if outcome.status == "success":
            if self.undoing:
                self.apply_journal(job.journal, reverse=True)
                self.journal = None
            else:
                self.journal = outcome.journal
                self.apply_journal(outcome.journal, reverse=False)
            successful = count if self.undoing else len(outcome.journal.items)
            self.output.counts.setText(f"成功 {successful}　失敗 0　略過 {count - successful}")
            self.output.progress.setValue(self.output.progress.maximum())
        else:
            failed = count if outcome.status == "failed" else 0
            self.output.counts.setText(f"成功 0　失敗 {failed}　略過 {count - failed}")
            if not self.undoing:
                for entry in entries:
                    entry.status = "未完成" if failed else "略過"
                    entry.reason = outcome.message
                    self.files.model.refresh_entry(entry, 3, 3)
        self.undo.setEnabled(self.journal is not None)
        self.refresh_names()

    def apply_journal(self, journal, reverse):
        by_path = {(item.source if journal.copied or not reverse else item.target): item for item in journal.items}
        for entry in self.files.model.entries:
            item = by_path.get(entry.path)
            if item is None:
                continue
            if journal.copied:
                entry.result = None if reverse else ConversionResult("success", "", item.target)
            else:
                entry.path = item.source if reverse else item.target
                self.files.model.thumbnails.pop(entry, None)
            entry.status = "已復原" if reverse else "已複製" if journal.copied else "已改名"
            entry.reason = ""
            self.files.model.refresh_entry(entry)
        current = self.preview.entry
        self.preview.entry = None
        if current:
            self.select_file(current)
