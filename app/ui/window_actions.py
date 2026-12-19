from collections import deque
import sys

from PySide6.QtCore import QByteArray, QEvent, QObject, QSize, Qt, QTimer, QUrl, Slot
from PySide6.QtGui import QDesktopServices, QImage
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QComboBox, QDialog, QLabel, QLineEdit, QPlainTextEdit, QTextEdit, QVBoxLayout, QWidget,
)

from app.integration.clipboard import ClipboardImages, set_clipboard_image
from app.ui.quick_conversion import QuickConversion
from app.widgets.common import button
from app.widgets.preview import PreviewCanvas
from app.workers.image_preview import ClipboardImageJob, ImagePreviewJob

KEYS = (
    ("Ctrl+O", "新增檔案"), ("Ctrl+Shift+O", "新增資料夾"), ("Ctrl+V", "從剪貼簿匯入圖片"),
    ("Ctrl+C", "複製選取的結果圖片或圖片資訊"), ("Ctrl+A", "全選檔案清單"),
    ("Delete", "在清單移除選取項目"), ("Ctrl+Z", "復原本次重新命名"), ("Esc", "取消目前頁面工作或關閉對話框"),
)


def shortcut_labels():
    if sys.platform == "darwin":
        return tuple((key.replace("Ctrl", "Command").replace("Delete", "Delete / ⌫"), description)
                     for key, description in KEYS)
    return KEYS


class ImageDialog(QDialog):
    def __init__(self, parent, path):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(path.name)
        self.resize(860, 620)
        layout = QVBoxLayout(self)
        self.canvas = PreviewCanvas()
        self.canvas.show_image(QImage(), QSize(), "正在載入圖片…")
        layout.addWidget(self.canvas, 1)

    @Slot(object, QImage, QSize)
    def loaded(self, _token, image, size):
        self.canvas.show_image(image, size, "無法預覽此圖片。")


class WindowActions(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.clipboard = ClipboardImages()
        self.launches = deque()
        self.quick = None
        self.launch_timer = QTimer(self)
        self.launch_timer.setInterval(150)
        self.launch_timer.timeout.connect(self.route_launches)
        self.feedback_timer = QTimer(self)
        self.feedback_timer.setSingleShot(True)
        self.feedback_timer.timeout.connect(self.hide_feedback)
        QApplication.instance().installEventFilter(self)

    def add_header(self, layout):
        self.paste_button = button("從剪貼簿匯入", "clipboard")
        self.copy_button = button("複製結果圖片", "copy")
        self.paste_button.clicked.connect(self.paste)
        self.copy_button.clicked.connect(self.copy)
        for action in (self.paste_button, self.copy_button):
            action.setObjectName("toolbarAction")
            layout.addWidget(action)

    def page(self):
        return self.window.pages.get(self.window.active_key)

    def attach(self, page):
        page.clipboard_paths = self.clipboard.paths
        page.files.file_action.connect(self.file_action)
        page.files.selected.connect(self.refresh_buttons)
        page.files.updated.connect(self.release_images)
        page.files.model.dataChanged.connect(self.refresh_buttons)

    def refresh_buttons(self, *_):
        page = self.page()
        self.paste_button.setVisible(page is not None)
        self.copy_button.setVisible(page is not None)
        if page is not None:
            entry = page.files.current_entry()
            self.copy_button.setEnabled(bool(entry and entry.result and entry.result.output
                                             and getattr(entry.result, "copyable", True)))

    def release_images(self):
        if self.clipboard.paths:
            active = {entry.path for page in self.window.pages.values() for entry in page.files.model.entries}
            self.clipboard.release_unused(active)
        self.refresh_buttons()

    def feedback(self, message):
        self.window.statusBar().show()
        self.window.statusBar().showMessage(message)
        self.feedback_timer.start(6000)

    def hide_feedback(self):
        self.window.statusBar().hide()

    def paste(self):
        page = self.page()
        if not page:
            return
        if not page.files.editable:
            self.feedback("請等待目前頁面的工作完成，再匯入剪貼簿。")
            return
        try:
            paths = self.clipboard.add(QApplication.clipboard().mimeData())
        except (OSError, ValueError) as error:
            self.feedback(str(error))
            return
        count = page.files.import_files(paths)
        self.release_images()
        self.feedback(f"已匯入 {count} 個剪貼簿圖片。" if count else "剪貼簿中沒有可新增的支援圖片，或檔案已在清單。")

    def copy(self):
        page = self.page()
        if page:
            self.file_action("copy_result", page.files.current_entry())

    def file_action(self, action, entry):
        if entry is None:
            self.feedback("請先選取圖片。")
            return
        output = entry.result.output if entry.result else None
        if action == "copy_path":
            QApplication.clipboard().setText(str(entry.path))
            self.feedback("已複製完整檔案路徑。")
        elif action in ("source_folder", "result_folder"):
            path = entry.path if action == "source_folder" else output
            if not path or not path.parent.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent))):
                self.feedback("無法開啟資料夾。")
        elif action == "copy_result":
            if not getattr(entry.result, "copyable", True):
                self.feedback("動圖無法完整複製到圖片剪貼簿。")
                return
            if not output or not output.is_file():
                self.feedback("所選項目沒有可複製的輸出圖片。")
                return
            job = ClipboardImageJob(output)
            job.encoded.ready.connect(self.copy_ready)
            self.feedback("正在讀取完整輸出圖片…")
            self.window.image_pool.start(job, 3)
        elif action == "preview":
            self.open_preview(entry.path)

    @Slot(QImage, QByteArray)
    def copy_ready(self, image, png):
        if set_clipboard_image(image, png):
            self.feedback(f"已複製實際輸出圖片（{image.width()} × {image.height()}）。")
        else:
            self.feedback("無法讀取所選輸出圖片。")

    def open_preview(self, path):
        dialog = ImageDialog(self.window, path)
        job = ImagePreviewJob(None, path, 1800)
        job.signals.ready.connect(dialog.loaded)
        self.window.image_pool.start(job, 3)
        dialog.show()

    def receive_launch(self, request):
        if self.window.isMinimized():
            self.window.setWindowState(self.window.windowState() & ~Qt.WindowState.WindowMinimized)
        self.window.raise_()
        self.window.activateWindow()
        if request.page or request.quick or request.paths:
            self.launches.append(request)
            self.launch_timer.start()

    def route_launches(self):
        if self.quick is not None or QApplication.activeModalWidget():
            return
        if not self.launches:
            self.launch_timer.stop()
            return
        request = self.launches[0]
        if request.quick:
            self.launches.popleft()
            self.quick = QuickConversion(self.window, request, self.window.settings.data, self.window.image_pool)
            self.quick.finished.connect(self.quick_finished)
            self.quick.show()
            return
        page_key = request.page or "convert"
        existing = self.window.pages.get(page_key)
        if request.paths and existing is not None and not existing.files.editable:
            return
        self.launches.popleft()
        self.window.navigate(page_key)
        if request.paths:
            page = self.page()
            count = page.files.import_files(request.paths)
            self.feedback(f"已匯入 {count}／{len(request.paths)} 個啟動項目。")

    def quick_finished(self):
        self.quick = None

    def eventFilter(self, target, event):
        if (event.type() != QEvent.Type.KeyPress or not isinstance(target, QWidget)
                or target.window() is not self.window or not self.window.isVisible()):
            return False
        if self.window.active_key == "animation":
            focus = QApplication.focusWidget() or target
            return self.window.animation_page.handle_key(event, self.editing(focus) or isinstance(focus, QComboBox))
        page = self.page()
        key, modifiers = event.key(), event.modifiers()
        # Qt maps ControlModifier to the physical Command key on macOS.
        control = Qt.KeyboardModifier.ControlModifier
        shift = Qt.KeyboardModifier.ShiftModifier
        if key == Qt.Key.Key_Escape and modifiers == Qt.KeyboardModifier.NoModifier and page and page.batch:
            page.cancel()
            return True
        if not page:
            return False
        if key == Qt.Key.Key_O and modifiers in (control, control | shift):
            if page.files.editable:
                (page.files.open_folder if modifiers & shift else page.files.open_files)()
            return True
        focus = QApplication.focusWidget() or target
        if self.editing(focus):
            return False
        list_has_focus = focus is page.files.table or page.files.table.isAncestorOf(focus)
        remove_key = key == Qt.Key.Key_Delete or (sys.platform == "darwin" and key == Qt.Key.Key_Backspace)
        if remove_key and modifiers == Qt.KeyboardModifier.NoModifier and list_has_focus:
            page.files.remove_selection()
            return True
        if modifiers != control:
            return False
        if key == Qt.Key.Key_V:
            self.paste()
        elif key == Qt.Key.Key_C:
            if page.key == "info" and (not list_has_focus or not (
                page.files.current_entry() and page.files.current_entry().result and page.files.current_entry().result.output
            )):
                if page.parameters.report:
                    page.parameters.copy_report()
                else:
                    self.feedback("請先選取圖片以複製資訊。")
            else:
                self.copy()
        elif key == Qt.Key.Key_A:
            page.files.table.selectAll()
        elif key == Qt.Key.Key_Z and page.key == "rename" and page.undo.isEnabled():
            page.undo.click()
        else:
            return False
        return True

    def editing(self, widget):
        while widget is not None and widget is not self.window:
            if isinstance(widget, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)):
                return True
            if isinstance(widget, QLabel) and widget.hasSelectedText():
                return True
            widget = widget.parentWidget()
        return False
