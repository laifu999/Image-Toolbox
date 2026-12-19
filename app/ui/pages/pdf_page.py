import re
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile

from PySide6.QtCore import QProcess, QSize, Qt, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QButtonGroup, QHBoxLayout, QPlainTextEdit, QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)

from app.core.pdf_engine import PdfBatch, PdfEngine, PdfOptions, io_path
from app.core.pdf_runtime import WINDOWS_X64
from app.widgets.preview import PreviewCanvas
from app.config.metrics import SMALL_GAP, TIGHT_GAP, metric
from app.utils.media import file_size
from app.widgets.common import WorkspaceSplitter, button, label, scroll_area, section, tool_button
from app.widgets.file_list import FileList, FileModel
from app.widgets.icons import icon
from app.widgets.output import OutputPanel
from app.widgets.parameters import Parameters


def output_image(name):
    path = PurePosixPath(name)
    return (path.parent == PurePosixPath("images") and not path.name.startswith(".")
            and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"})


class PdfFileModel(FileModel):
    HEADERS = ("檔案名稱", "大小", "頁數", "狀態")

    def append(self, entries):
        for entry in entries:
            entry.status = "待處理"
        super().append(entries)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and index.column() == 0:
            if role == Qt.ItemDataRole.DecorationRole:
                return icon("document", "accent")
            if role == Qt.ItemDataRole.DisplayRole:
                entry = self.entries[index.row()]
                return f"{entry.path.name}\n{getattr(entry, 'pages', '—')} 頁 · {file_size(entry.bytes)}"
        return super().data(index, role)


class PdfFileList(FileList):
    model_type = PdfFileModel
    filter_name = "PDF 檔案"
    drop_title = "拖曳 PDF 檔案或資料夾"

    def __init__(self):
        super().__init__({".pdf"})
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.table.horizontalHeader().hide()
        self.table.hideColumn(1)
        self.table.hideColumn(2)
        metric(self.table.verticalHeader(), "setDefaultSectionSize", 58)

    def import_files(self, paths):
        return super().import_files([io_path(path) for path in paths])


class PdfParameters(Parameters):
    DESCRIPTIONS = (
        "適合論文、數學公式及複雜版面。",
        "適合快速擷取一般文件內容。",
        "使用小型模型，適合低資源裝置。",
        "針對較困難的內容增加解析運算。",
    )

    def __init__(self):
        super().__init__()
        self.section("輸出規格")
        self.output_format = self.choice("format", "輸出格式", ["Markdown (.md)", "ZIP 壓縮檔（含圖片）", "JSON (.json)"])
        self.check("images", "保留圖片資源", True)
        self.image_format = self.choice("image_format", "圖片輸出格式", ["PNG", "JPEG", "WebP"])

        self.section("解析設定")
        self.quality = self.choice("quality", "解析品質", [
            "標準（Standard）", "快速（Flash）", "基本（Basic）", "進階（Advanced）",
        ])
        self.note = label("", "muted", True)
        self.form.addWidget(self.note)
        self.page_range = self.choice("range", "頁碼範圍", ["全部頁面", "指定頁碼"])
        self.pages = self.text("pages", "頁碼", placeholder="例如 1-5")
        self.validation = label("", "muted", True)
        self.form.addWidget(self.validation)
        self.check("ocr", "強制 OCR 文字辨識")

        self.section("運算設定")
        self.device = self.choice("device", "運算裝置", ["自動選擇", "GPU（若支援）", "CPU"])
        self.engine = label("", "muted", True)
        self.form.addWidget(self.engine)
        self.form.addStretch()
        self.update_controls()

    def update_controls(self):
        self.note.setText(self.DESCRIPTIONS[self.quality.currentIndex()])
        self.show_fields(self.page_range.currentIndex() == 1, self.pages)
        keep = self.fields["images"].isChecked()
        self.rows["image_format"].setEnabled(keep)
        title = "ZIP 壓縮檔（含圖片）" if keep else "ZIP 壓縮檔（僅文字）"
        if self.output_format.itemText(1) != title:
            self.output_format.setItemText(1, title)
        try:
            self.options()
            message = ""
        except ValueError as exc:
            message = str(exc)
        self.validation.setText(message)
        self.validation.setVisible(bool(message))

    def options(self):
        pages = ""
        if self.page_range.currentIndex():
            pages = re.sub(r"\s*-\s*", "-", self.pages.text().strip())
            if not pages:
                raise ValueError("請填寫指定頁碼，例如 2 或 1-5")
        return PdfOptions(
            tier=("standard", "flash", "basic", "advanced")[self.quality.currentIndex()],
            format=("md", "zip", "json")[self.output_format.currentIndex()],
            images=self.fields["images"].isChecked(), pages=pages,
            image_format=self.image_format.currentText(),
            ocr=self.fields["ocr"].isChecked(),
            device=("auto", "gpu", "cpu")[self.device.currentIndex()],
        )


class PdfPreview(WorkspaceSplitter):
    def __init__(self):
        super().__init__(Qt.Orientation.Vertical)
        metric(self, "setMinimumWidth", 268)
        original, body = section("原始預覽")
        self.source = PreviewCanvas()
        self.source.message = "尚未選取檔案"
        self.viewport = scroll_area(self.source)
        self.viewport.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        body.addWidget(self.viewport, 1)
        navigation = QHBoxLayout()
        metric(navigation, "setSpacing", TIGHT_GAP)
        previous = self.previous = tool_button("previous", "上一頁")
        following = self.following = tool_button("next", "下一頁")
        fit = self.fit = button("適合頁面", "fullscreen")
        fit.setToolTip("切換適合頁面與原始像素大小")
        fit.clicked.connect(self.toggle_fit)
        for control in (previous, following, fit):
            control.setEnabled(False)
        navigation.addWidget(previous)
        self.page_number = label("第 — / — 頁", "muted")
        navigation.addWidget(self.page_number)
        navigation.addWidget(following)
        navigation.addStretch()
        navigation.addWidget(fit)
        body.addLayout(navigation)
        self.addWidget(original)

        result, body = section()
        heading = QHBoxLayout()
        heading.addWidget(label("處理結果", "heading"), 1)
        self.status = label("", "muted")
        heading.addWidget(self.status)
        body.addLayout(heading)
        tabs = QHBoxLayout()
        metric(tabs, "setSpacing", TIGHT_GAP)
        self.tabs = group = QButtonGroup(result)
        self.results = QStackedWidget()
        for index, title in enumerate(("輸出檔案", "Markdown")):
            tab = QToolButton()
            tab.setObjectName("nav")
            tab.setText(title)
            tab.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            tab.setCheckable(True)
            group.addButton(tab, index)
            tab.setChecked(index == 0)
            tabs.addWidget(tab)
            view = QPlainTextEdit()
            view.setReadOnly(True)
            view.setAccessibleName(title)
            view.setPlaceholderText(f"處理完成後顯示 {title}")
            self.results.addWidget(view)
        group.idClicked.connect(self.results.setCurrentIndex)
        tabs.addStretch()
        body.addLayout(tabs)
        body.addWidget(self.results, 1)
        self.addWidget(result)
        self.setSizes([340, 260])

    def toggle_fit(self):
        fit = not self.viewport.widgetResizable()
        self.viewport.setWidgetResizable(fit)
        if not fit:
            self.source.resize(self.source.image.size())
        self.fit.setText("適合頁面" if not fit else "原始大小")

    def show_result(self, entry):
        self.status.setText(entry.status if entry else "")
        self.status.setToolTip(entry.reason if entry else "")
        output, markdown = self.results.widget(0), self.results.widget(1)
        self.tabs.button(1).setText("Markdown")
        markdown.setAccessibleName("Markdown")
        output.clear()
        markdown.clear()
        if not entry:
            return
        if entry.status in ("失敗", "略過", "已取消"):
            reason = entry.reason.strip() if entry.status == "失敗" else entry.status
            output.setPlainText(reason.splitlines()[-1] + "\n\n" + reason if "\n" in reason else reason)
            self.tabs.button(0).click()
        elif entry.result:
            path = entry.result.output
            try:
                files = [path.parent.name + "/", "  " + path.name]
                limit = 1024 * 1024
                if path.suffix == ".zip":
                    with ZipFile(path) as archive:
                        files.extend("    " + name for name in archive.namelist()
                                     if name == path.stem + ".md" or output_image(name))
                        with archive.open(path.stem + ".md") as stream:
                            data = stream.read(limit + 1)
                else:
                    images = path.parent / "images"
                    if images.is_dir():
                        files.append("  images/")
                        files.extend("    " + p.name for p in sorted(images.iterdir())
                                     if output_image("images/" + p.name) and p.is_file())
                    with path.open("rb") as stream:
                        data = stream.read(limit + 1)
                if path.suffix == ".json":
                    self.tabs.button(1).setText("JSON")
                    markdown.setAccessibleName("JSON")
                output.setPlainText("\n".join(files) + "\n\n執行紀錄\n" + entry.result.log)
                text = data[:limit].decode("utf-8", "replace")
                markdown.setPlainText(text + ("\n…僅預覽前 1 MiB" if len(data) > limit else ""))
            except (OSError, BadZipFile, KeyError, RuntimeError) as exc:
                output.setPlainText(f"無法讀取輸出資料：{exc}")


class PdfPage(QWidget):
    engine_status = Signal(str)

    def __init__(self, output):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.files = PdfFileList()
        self.engine = PdfEngine(self)
        self.batch = PdfBatch(self.engine)
        self.selected = None
        self.renderer = None
        self.ready = False
        self.preview = PdfPreview()
        self.parameters = PdfParameters()
        panel, body = section("參數設定")
        metric(panel, "setMinimumWidth", 242)
        metric(body, "setSpacing", SMALL_GAP)
        body.addWidget(scroll_area(self.parameters), 1)

        self.splitter = WorkspaceSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.files)
        self.splitter.addWidget(self.preview)
        self.splitter.addWidget(panel)
        self.splitter.setSizes([360, 378, 324])
        columns = scroll_area(self.splitter)
        columns.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        layout.addWidget(columns, 1)
        self.output = OutputPanel(self, output, lambda: None)
        layout.addWidget(self.output.widget)
        self.output.start.clicked.connect(self.start)
        self.output.cancel.clicked.connect(self.cancel)
        self.batch.updated.connect(self.update_entry)
        self.batch.progress.connect(self.report)
        self.batch.finished.connect(self.finished)
        self.files.selected.connect(self.select_entry)
        self.files.updated.connect(self.update_start)
        self.parameters.changed.connect(self.update_start)
        self.preview.previous.clicked.connect(lambda: self.render_page(self.number - 1))
        self.preview.following.clicked.connect(lambda: self.render_page(self.number + 1))
        self.number = 1
        self.manager = None

    def manage_engine(self):
        from app.ui.pages.pdf_manager import EngineDialog

        self.manager = EngineDialog(self)
        self.manager.exec()
        self.manager.deleteLater()
        self.manager = None
        self.refresh_engine()

    def refresh_engine(self):
        self.ready = self.engine.ready()
        state = "已就緒" if self.ready else "未就緒"
        self.engine_status.emit("● 解析引擎" + state)
        hint = "" if self.ready else "，請開啟「管理引擎」檢查安裝與模型。"
        if not WINDOWS_X64:
            hint = "，本平台尚待相容性驗證。"
        self.parameters.engine.setText("● MinerU 本地引擎" + state + hint)
        self.update_start()

    def update_start(self):
        count = self.files.model.rowCount()
        valid = not self.parameters.validation.text()
        self.output.start.setEnabled(bool(self.ready and count and valid and not self.batch.active))
        hint = f"依序處理清單內全部 {count} 份 PDF" if count else "請先新增 PDF"
        self.output.start.setToolTip((self.parameters.validation.text() or hint) if self.ready else "解析引擎未就緒")

    def select_entry(self, entry):
        if self.selected is entry:
            return
        self.selected = entry
        self.output.select_entry(entry)
        self.preview.show_result(entry)
        self.render_page(1)

    def render_page(self, number):
        entry = self.selected
        if self.renderer is not None:
            self.renderer.kill()
            self.renderer = None
        self.number = number
        self.preview.viewport.setWidgetResizable(True)
        self.preview.fit.setText("原始大小" if entry else "適合頁面")
        for control in (self.preview.previous, self.preview.following, self.preview.fit):
            control.setEnabled(False)
        self.preview.page_number.setText("第 — / — 頁")
        try:
            available = self.engine.python.is_file()
        except (ValueError, OSError):
            available = False
        if WINDOWS_X64 and entry and available:
            process = self.renderer = self.engine.worker("preview", entry.path, str(number))
            process.finished.connect(lambda *_: self.rendered(process, entry))
            process.errorOccurred.connect(lambda error: self.rendered(process, entry)
                                          if error == QProcess.ProcessError.FailedToStart else None)
            self.preview.source.show_image(QImage(), QSize(), f"正在載入第 {number} 頁…")
            process.start()
        else:
            message = "尚未選取檔案" if not entry else "無法使用 PDF 預覽元件"
            self.preview.source.show_image(QImage(), QSize(), message)

    def rendered(self, process, entry):
        process.deleteLater()
        if self.renderer is not process:
            return
        self.renderer = None
        pages, _, png = bytes(process.readAllStandardOutput()).partition(b"\n")
        image = QImage.fromData(png)
        if pages.strip().isdigit() and not image.isNull():
            entry.pages = int(pages)
            self.preview.page_number.setText(f"第 {self.number} / {entry.pages} 頁")
            self.preview.fit.setEnabled(True)
            self.files.model.refresh_entry(entry)
        self.preview.previous.setEnabled(self.number > 1)
        self.preview.following.setEnabled(self.number < getattr(entry, "pages", 0))
        self.preview.source.show_image(image, image.size(), "無法預覽，請確認 PDF 可讀取且未加密")

    def set_busy(self, busy):
        self.files.set_editable(not busy)
        self.parameters.setEnabled(not busy)
        for control in self.output.location_widgets:
            control.setEnabled(not busy)
        self.output.cancel.setEnabled(busy)
        self.update_start()

    def start(self):
        if not self.output.start.isEnabled():
            return
        self.batch.start(self.files.model.entries, self.output.field.text(), self.parameters.options())
        self.set_busy(True)

    def cancel(self):
        self.output.cancel.setEnabled(False)
        self.batch.cancel()

    def update_entry(self, entry):
        self.files.model.refresh_entry(entry)
        if entry is self.selected:
            self.preview.show_result(entry)
            self.output.select_entry(entry)

    def report(self, success, failed, skipped, total):
        processed = success + failed
        self.output.progress.setRange(0, total)
        self.output.progress.setValue(processed)
        self.output.progress.setToolTip(f"已處理 {processed} / {total} 份 PDF")
        self.output.counts.setText(f"成功 {success}　失敗 {failed}　略過 {skipped}")

    def finished(self):
        self.set_busy(False)
        self.refresh_engine()

    def shutdown(self):
        if self.manager is not None:
            self.manager.reject()
            return False
        self.batch.cancel()
        for process in self.engine.findChildren(QProcess):
            if process.state() != QProcess.ProcessState.NotRunning:
                if process is not self.engine.process:
                    process.kill()
                return False
        return not self.batch.active
