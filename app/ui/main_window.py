import sys
from copy import deepcopy

from PySide6.QtCore import QByteArray, Qt, QThreadPool, QTimer
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QHBoxLayout, QMainWindow, QSizePolicy, QStackedWidget, QToolButton,
    QVBoxLayout, QWidget,
)

from app.config.metrics import (
    CONTROL, ICON, NAV_HEIGHT, PADDING, SIDEBAR, SIDEBAR_COMPACT, SIDEBAR_THRESHOLD, SMALL_GAP,
    TIGHT_GAP, metric, refresh_metrics, scaled,
)
from app.config.settings import VERSION
from app.config.theme import apply_theme
from app.ui.pages.settings_page import SettingsPage
from app.ui.pages.tool_page import TOOLS
from app.ui.pages.processing_page import ImageProcessingPage
from app.ui.pages.transparency_page import TRANSPARENCY, TransparencyPage
from app.ui.pages.information_page import InformationPage
from app.ui.pages.rename_page import RenamePage
from app.ui.window_actions import WindowActions
from app.widgets.common import button, label, line, scroll_area, tool_button
from app.widgets.icons import refresh_icons, set_icon
from app.widgets.preview_cache import PreviewCache


class WorkspaceLayout(QVBoxLayout):
    def hasHeightForWidth(self):
        # The column and settings viewports handle vertical overflow independently.
        return False


class Sidebar(QWidget):
    def __init__(self, navigate, toggle):
        super().__init__()
        self.setObjectName("sidebar")
        metric(self, "setFixedWidth", SIDEBAR)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.links = {}
        self.compact = None
        self.layout = QVBoxLayout(self)
        metric(self.layout, "setContentsMargins", SMALL_GAP, SMALL_GAP, SMALL_GAP, SMALL_GAP)
        metric(self.layout, "setSpacing", TIGHT_GAP)
        brand_row = QHBoxLayout()
        metric(brand_row, "setSpacing", TIGHT_GAP)
        self.brand = label("Image Toolbox", "brand")
        metric(self.brand, "setIndent", SMALL_GAP)
        brand_row.addWidget(self.brand, 1)
        self.collapse = tool_button("sidebar", "收合或展開導覽列")
        self.collapse.setObjectName("collapse")
        metric(self.collapse, "setFixedSize", CONTROL, CONTROL)
        self.collapse.clicked.connect(toggle)
        brand_row.addWidget(self.collapse)
        self.layout.addLayout(brand_row)
        self.layout.addWidget(line())
        links = QWidget()
        self.links_layout = QVBoxLayout(links)
        self.links_layout.setContentsMargins(0, 0, 0, 0)
        metric(self.links_layout, "setSpacing", TIGHT_GAP)
        self.layout.addWidget(scroll_area(links), 1)
        for tool in TOOLS:
            self.links_layout.addWidget(self.add_link(tool.key, tool.title, tool.icon, navigate))
        self.links_layout.addWidget(self.add_link("animation", "動圖轉換", "film", navigate))
        self.links_layout.addWidget(self.add_link("pdf", "PDF 轉 Markdown", "document", navigate))
        self.links_layout.addWidget(self.add_link(TRANSPARENCY.key, TRANSPARENCY.title, TRANSPARENCY.icon, navigate))
        self.links_layout.addStretch()
        self.layout.addWidget(line())
        self.layout.addWidget(self.add_link("settings", "設定", "settings", navigate))
        self.version = label(VERSION, "muted")
        self.version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.version.setToolTip(f"Image Toolbox {VERSION}")
        self.layout.addWidget(self.version)

    def add_link(self, key, title, glyph, navigate):
        control = QToolButton()
        control.setObjectName("nav")
        control.setText(title)
        control.setAccessibleName(title)
        control.setToolTip(title)
        set_icon(control, glyph, "accent")
        metric(control, "setIconSize", ICON, ICON)
        control.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        control.setCheckable(True)
        metric(control, "setFixedHeight", NAV_HEIGHT)
        control.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        control.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        control.clicked.connect(lambda _checked=False: navigate(key))
        self.group.addButton(control)
        self.links[key] = control
        return control

    def set_compact(self, compact):
        if self.compact == compact:
            return
        self.compact = compact
        self.brand.setVisible(not compact)
        self.version.setVisible(not compact)
        metric(self, "setFixedWidth", SIDEBAR_COMPACT if compact else SIDEBAR)
        for control in self.links.values():
            control.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly if compact else Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            control.setProperty("compact", compact)
            control.style().unpolish(control)
            control.style().polish(control)


class MainWindow(QMainWindow):
    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.pages = {}
        self.animation_page = None
        self.pdf_page = None
        self.actions = WindowActions(self)
        self.image_pool = QThreadPool(self)
        self.image_pool.setMaxThreadCount(1)
        self.preview_cache = PreviewCache()
        self.close_retry = QTimer(self)
        self.close_retry.setSingleShot(True)
        self.close_retry.setInterval(100)
        self.close_retry.timeout.connect(self.close)
        self.tools = {tool.key: tool for tool in (*TOOLS, TRANSPARENCY)}
        self.cached_states = deepcopy(settings.data["pages"]) if settings.data["remember"] else {}
        self.active_key = ""
        self.saving = True
        self.dark = False
        self.theme_choice = None
        QApplication.instance().setProperty("interfaceZoom", self.settings.data["zoom"])
        self.setWindowTitle("Image Toolbox")
        self.setMinimumSize(800, 555)
        self.resize(1280, 800)

        root = QWidget()
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.sidebar = Sidebar(self.navigate, self.toggle_sidebar)
        outer.addWidget(self.sidebar)
        workspace = QWidget()
        workspace.setObjectName("workspace")
        workspace.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        body = WorkspaceLayout(workspace)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.workspace_scroll = scroll_area(workspace)
        self.workspace_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        outer.addWidget(self.workspace_scroll, 1)
        self.setCentralWidget(root)

        toolbar = QWidget()
        toolbar.setObjectName("toolbar")
        toolbar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        header = QHBoxLayout(toolbar)
        metric(header, "setContentsMargins", PADDING, SMALL_GAP, PADDING, SMALL_GAP)
        metric(header, "setSpacing", SMALL_GAP)
        self.title = label("", "pageTitle")
        header.addWidget(self.title, 1)
        self.actions.add_header(header)
        self.engine_status = label("● 解析引擎未就緒", "muted")
        self.manage_engine = button("管理引擎", "settings")
        self.manage_engine.setObjectName("toolbarAction")
        self.manage_engine.clicked.connect(lambda: self.pdf_page.manage_engine())
        header.addWidget(self.engine_status)
        header.addWidget(self.manage_engine)
        self.theme_button = tool_button("moon", "切換深色模式")
        metric(self.theme_button, "setFixedSize", CONTROL, CONTROL)
        self.theme_button.clicked.connect(self.toggle_theme)
        header.addWidget(self.theme_button)
        body.addWidget(toolbar)
        self.stack = QStackedWidget()
        body.addWidget(self.stack, 1)
        self.warning = label("設定無法儲存。請確認目前帳戶可寫入應用程式設定資料夾。", "muted", True)
        self.warning.hide()
        body.addWidget(self.warning)

        self.settings_page = SettingsPage()
        self.settings_page.changed.connect(self.change_settings)
        self.settings_page.preset_save.connect(self.save_preset)
        self.settings_page.preset_apply.connect(self.apply_preset)
        self.settings_page.preset_delete.connect(self.delete_preset)
        self.settings_page.reset_requested.connect(self.reset_settings)
        self.stack.addWidget(self.settings_page)

        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(350)
        self.save_timer.timeout.connect(self.save)
        QApplication.styleHints().colorSchemeChanged.connect(
            self.system_theme_changed, Qt.ConnectionType.QueuedConnection
        )
        self.refresh_theme()
        if self.settings.data["geometry"]:
            self.restoreGeometry(QByteArray.fromBase64(self.settings.data["geometry"].encode("ascii", "ignore")))
        self.update_sidebar()
        self.navigate("convert")

    def navigate(self, key):
        if self.active_key == TRANSPARENCY.key and key != self.active_key:
            self.pages[self.active_key].pause()
        if self.active_key == "animation" and key != "animation":
            self.animation_page.deactivate()
        if key == "animation":
            if self.animation_page is None:
                from app.ui.animation.page import AnimationPage

                self.animation_page = AnimationPage(self.settings.data["animation"], self.settings.data["output"])
                self.animation_page.changed.connect(self.queue_save)
                self.stack.addWidget(self.animation_page)
            page = self.animation_page
            self.title.setText("動圖轉換")
            description = "將選取片段轉成 GIF、APNG 或動態 WebP。"
        elif key == "pdf":
            if self.pdf_page is None:
                from app.ui.pages.pdf_page import PdfPage

                self.pdf_page = PdfPage(self.settings.data["output"])
                self.pdf_page.engine_status.connect(self.engine_status.setText)
                self.stack.addWidget(self.pdf_page)
            page = self.pdf_page
            page.refresh_engine()
            self.title.setText("PDF 轉 Markdown")
            description = "在本機依序將清單內的 PDF 轉成 Markdown、ZIP 或 JSON。"
        elif key == "settings":
            self.settings_page.load(self.settings.data)
            self.title.setText("設定")
            description = (
                "管理介面偏好、預設輸出與 Windows 桌面捷徑。" if sys.platform == "win32"
                else "管理介面偏好、預設輸出與常用預設集。"
            )
            page = self.settings_page
        else:
            tool = self.tools[key]
            if key not in self.pages:
                page_type = {
                    "info": InformationPage, "rename": RenamePage, TRANSPARENCY.key: TransparencyPage,
                }.get(key, ImageProcessingPage)
                page = page_type(tool, self.settings.data, self.image_pool, self.preview_cache)
                page.restore(self.cached_states.get(key))
                page.changed.connect(self.queue_save)
                self.pages[key] = page
                self.stack.addWidget(page)
                self.actions.attach(page)
                self.restore_splitters(key, page)
            page = self.pages[key]
            self.title.setText(tool.title)
            description = tool.description
        self.title.setToolTip(description)
        self.title.setAccessibleDescription(description)
        self.active_key = key
        self.stack.setCurrentWidget(page)
        self.engine_status.setVisible(key == "pdf")
        self.manage_engine.setVisible(key == "pdf")
        if key == "animation":
            page.activate()
        self.sidebar.links[key].setChecked(True)
        self.actions.refresh_buttons()

    def restore_splitters(self, key, page):
        state = self.settings.data["splitters"].get(key)
        for name, splitter in (("columns", page.splitter), ("preview", page.preview.splitter)):
            stored = state.get(name) if isinstance(state, dict) else None
            if isinstance(stored, str):
                splitter.restoreState(QByteArray.fromBase64(stored.encode("ascii", "ignore")))
                splitter.setHandleWidth(scaled(SMALL_GAP))
            splitter.splitterMoved.connect(self.queue_save)

    def toggle_sidebar(self):
        self.settings.data["collapsed"] = not self.sidebar.compact
        self.update_sidebar()
        self.queue_save()

    def update_sidebar(self):
        narrow = self.width() < scaled(SIDEBAR_THRESHOLD)
        self.sidebar.set_compact(self.settings.data["collapsed"] or narrow)
        self.sidebar.collapse.setEnabled(not narrow)
        self.sidebar.collapse.setToolTip("窄視窗會自動收合導覽列" if narrow else "收合或展開導覽列")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_sidebar()
        self.queue_save()

    def moveEvent(self, event):
        super().moveEvent(event)
        self.queue_save()

    def showEvent(self, event):
        super().showEvent(event)
        self.apply_native_title()

    def refresh_theme(self):
        choice = self.settings.data["theme"]
        hints = QApplication.styleHints()
        if choice != self.theme_choice:
            self.theme_choice = choice
            # Keep the platform window appearance in sync with the widget palette.
            hints.setColorScheme({
                "system": Qt.ColorScheme.Unknown, "dark": Qt.ColorScheme.Dark,
            }.get(choice, Qt.ColorScheme.Light))
        scheme = hints.colorScheme()
        self.dark = choice == "dark" or (choice == "system" and scheme == Qt.ColorScheme.Dark)
        apply_theme(QApplication.instance(), self.dark, self.settings.data["zoom"])
        refresh_metrics(self)
        refresh_icons(self)
        self.update_sidebar()
        self.settings_page.update_columns()
        if self.animation_page is not None:
            self.animation_page.timeline.canvas.view_changed()
            for view in self.animation_page.preview.views:
                view.viewport().update()
        for page in self.pages.values():
            page.files.update_toolbar()
        if self.pdf_page is not None:
            self.pdf_page.files.update_toolbar()
        self.apply_native_title()
        action = "切換淺色模式" if self.dark else "切換深色模式"
        set_icon(self.theme_button, "sun" if self.dark else "moon")
        self.theme_button.setToolTip(action)
        self.theme_button.setAccessibleName(action)

    def apply_native_title(self):
        if sys.platform == "win32" and self.isVisible() and QApplication.platformName() != "offscreen":
            from app.integration.windows import set_title_dark

            set_title_dark(int(self.winId()), self.dark)

    def system_theme_changed(self, _scheme):
        system_dark = QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
        if self.settings.data["theme"] == "system" and self.dark != system_dark:
            self.refresh_theme()

    def toggle_theme(self):
        self.change_settings({"theme": "light" if self.dark else "dark"})
        if self.active_key == "settings":
            self.settings_page.load(self.settings.data)

    def change_settings(self, values):
        old = self.settings.data.copy()
        self.settings.data.update(values)
        if self.animation_page is not None and old["output"] != self.settings.data["output"]:
            self.animation_page.apply_global_output(old["output"], self.settings.data["output"])
        if any(key in values and values[key] != old[key] for key in ("format", "quality", "output")):
            for page in self.pages.values():
                page.update_global_defaults(old, self.settings.data)
            for key, state in self.cached_states.items():
                if key in self.pages or not isinstance(state, dict):
                    continue
                params = state.get("parameters")
                if isinstance(params, dict):
                    for name in ("format", "quality"):
                        uses_default = key == "convert" or (key == "compress" and name == "quality")
                        if uses_default and params.get(name) == old[name]:
                            params[name] = self.settings.data[name]
        if any(self.settings.data[key] != old[key] for key in ("theme", "zoom")):
            self.refresh_theme()
        if old["remember"] and not self.settings.data["remember"]:
            self.cached_states.clear()
        self.queue_save()

    def queue_save(self):
        if self.saving and hasattr(self, "save_timer"):
            self.save_timer.start()

    def save(self):
        data = self.settings.data
        data["geometry"] = bytes(self.saveGeometry().toBase64()).decode("ascii")
        for key, page in self.pages.items():
            data["splitters"][key] = {
                name: bytes(splitter.saveState().toBase64()).decode("ascii")
                for name, splitter in (("columns", page.splitter), ("preview", page.preview.splitter))
            }
        if data["remember"]:
            self.cached_states.update({key: page.state() for key, page in self.pages.items()})
            data["pages"] = deepcopy(self.cached_states)
            if self.animation_page is not None:
                data["animation"] = self.animation_page.preferences()
        else:
            data["pages"] = {}
            data["animation"] = {}
        self.warning.setVisible(not self.settings.save())

    def save_preset(self, name):
        state = {key: page.parameters.values() for key, page in self.pages.items()}
        for key, tool in self.tools.items():
            if key not in state:
                parameters = tool.parameters(self.settings.data)
                cached = self.cached_states.get(key, {})
                if isinstance(cached, dict):
                    parameters.set_values(cached.get("parameters", {}))
                state[key] = parameters.values()
                parameters.deleteLater()
        self.settings.data["presets"][name] = state
        self.settings_page.load_presets(self.settings.data["presets"], name)
        self.save()

    def apply_preset(self, name):
        state = self.settings.data["presets"].get(name)
        if not isinstance(state, dict):
            return
        for key, params in state.items():
            if key in self.pages:
                self.pages[key].parameters.set_values(params)
            elif key in self.tools:
                self.cached_states[key] = {"parameters": params}
        self.save()

    def delete_preset(self, name):
        self.settings.data["presets"].pop(name, None)
        self.settings_page.load_presets(self.settings.data["presets"])
        self.save()

    def reset_settings(self):
        self.saving = False
        old = self.settings.data.copy()
        self.settings.reset()
        self.cached_states.clear()
        if self.animation_page is not None:
            self.animation_page.reset_preferences(self.settings.data["output"])
        for page in self.pages.values():
            page.update_global_defaults(old, self.settings.data, reset=True)
        self.settings_page.load(self.settings.data)
        self.update_sidebar()
        self.refresh_theme()
        self.saving = True
        self.save()

    def closeEvent(self, event):
        self.actions.launch_timer.stop()
        if self.pdf_page is not None and not self.pdf_page.shutdown():
            event.ignore()
            self.close_retry.start()
            return
        animation_releasing = False
        if self.animation_page is not None:
            self.animation_page.deactivate()
            animation_releasing = self.animation_page.disposing is not None
        for page in self.pages.values():
            page.preview_waiting.clear()
        active = [page for page in self.pages.values() if isinstance(page, ImageProcessingPage) and page.batch is not None]
        for page in active:
            page.cancel()
        quick = self.actions.quick
        if quick is not None:
            quick.close()
        quick_running = self.actions.quick is not None and self.actions.quick.batch is not None
        if not active and not quick_running:
            self.image_pool.clear()
        if animation_releasing or active or quick_running or self.image_pool.activeThreadCount():
            event.ignore()
            self.close_retry.start()
            return
        self.close_retry.stop()
        self.save_timer.stop()
        self.actions.clipboard.close()
        self.preview_cache.clear()
        self.save()
        super().closeEvent(event)
