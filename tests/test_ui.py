import builtins
import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import QLocale, QMimeData, QPoint, QPointF, QRect, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDragEnterEvent, QDropEvent, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QScrollArea

from gain_map_fixture import write_gain_map_jpeg

from app.application import configure_application
from app.config.metrics import TITLE_PT, ZOOM_LEVELS
from app.config.settings import Settings
from app.core.conversion import convert_image
from app.integration.clipboard import set_clipboard_image
from app.integration.launch import LaunchRequest
from app.ui.main_window import MainWindow
from app.widgets.preview_cache import PreviewCache


class InterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        config = Path(__file__).with_name("offscreen.json")
        os.environ.setdefault("QT_QPA_PLATFORM", f"offscreen:configfile={config}")
        cls.app = QApplication.instance() or QApplication([])
        if cls.app.platformName() != "offscreen":
            raise RuntimeError("Interface tests require QT_QPA_PLATFORM=offscreen")
        cls.app.setQuitOnLastWindowClosed(False)
        configure_application(cls.app)

    @classmethod
    def tearDownClass(cls):
        if cls.app.platformName() == "offscreen":
            # Qt's offscreen clipboard must release Python-owned MIME data before QApplication teardown.
            cls.app.clipboard().clear()
            cls.app.processEvents()

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        # Imported paths are resolved, including macOS's /var symlink.
        self.root = Path(self.temp.name).resolve()
        self.settings_path = self.root / "settings.ini"
        self.errors = []
        original_hook = sys.excepthook
        sys.excepthook = lambda _type, error, _trace: self.errors.append(error)
        self.addCleanup(setattr, sys, "excepthook", original_hook)
        self.window = MainWindow(Settings(self.settings_path))
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.close_window)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.assertEqual(self.errors, [], "Qt slot raised an exception")

    def close_window(self):
        self.window.close()
        # A deferred close may still be waiting for a preview to release its source file.
        self.wait_for(lambda: not self.window.isVisible() and not self.window.image_pool.activeThreadCount(),
                      seconds=10)

    def wait_for(self, predicate, seconds=8):
        deadline = monotonic() + seconds
        while not predicate() and monotonic() < deadline:
            QTest.qWait(15)
        self.assertTrue(predicate(), "逾時：GUI 尚未收到背景工作的預期結果")

    def open_page(self, key):
        QTest.mouseClick(self.window.sidebar.links[key], Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertEqual(self.window.active_key, key)
        return self.window.stack.currentWidget()

    @unittest.skipUnless(sys.platform in ("win32", "darwin"), "macOS settings compatibility")
    def test_macos_settings_hide_windows_integrations_and_show_command(self):
        from app.ui.pages.settings_page import SettingsPage
        from PySide6.QtWidgets import QPushButton, QCheckBox

        import_module = builtins.__import__

        def reject_windows_import(name, *args, **kwargs):
            if name in {"app.integration.explorer", "app.integration.windows", "winreg"}:
                self.fail(f"Unexpected Windows import: {name}")
            return import_module(name, *args, **kwargs)

        with patch("sys.platform", "darwin"), patch("builtins.__import__", reject_windows_import):
            page = SettingsPage()
            self.addCleanup(page.deleteLater)
            page.load(self.window.settings.data)
            page.check_integration()
            page.set_integration(True)
            page.create_shortcut()
        self.assertNotIn("建立桌面捷徑", [widget.text() for widget in page.findChildren(QPushButton)])
        self.assertNotIn("Windows 右鍵選單整合", [widget.text() for widget in page.findChildren(QCheckBox)])
        self.assertTrue(any(widget.text().startswith("Command+O") for widget in page.findChildren(QLabel)))

    def image(self, relative="sample.png", size=(640, 480)):
        path = self.root / relative
        path.parent.mkdir(exist_ok=True, parents=True)
        exif = Image.Exif()
        exif[271] = "Test camera"
        exif[34665] = {36867: "2026:12:10 15:00:00"}
        with Image.new("RGB", size, "#2563ae") as image:
            image.save(path, dpi=(300, 300), exif=exif)
        return path

    def capture(self, name):
        folder = os.environ.get("IMAGE_TOOLBOX_TEST_SCREENSHOTS")
        if folder:
            path = Path(folder)
            path.mkdir(exist_ok=True, parents=True)
            self.assertTrue(self.window.grab().save(str(path / f"{name}.png")))

    def preserve_clipboard(self):
        clipboard = QApplication.clipboard()
        current = clipboard.mimeData()
        formats = current.formats() if current else []
        if formats:
            restore = QMimeData()
            for kind in formats:
                restore.setData(kind, current.data(kind))
            self.addCleanup(clipboard.setMimeData, restore)
        else:
            self.addCleanup(clipboard.clear)
        return clipboard

    def test_pages_and_responsive_layout(self):
        available = self.window.screen().availableSize()
        frame_width = self.window.frameGeometry().width() - self.window.width()
        frame_height = self.window.frameGeometry().height() - self.window.height()
        if available.width() >= 1280 + frame_width:
            self.assertEqual(self.window.width(), 1280)
        if available.height() >= 800 + frame_height:
            self.assertEqual(self.window.height(), 800)
        self.assertLessEqual(self.window.width(), 1280)
        self.assertLessEqual(self.window.height(), 800)
        for theme, dimensions in (("light", (1280, 800)), ("dark", (800, 555))):
            self.window.change_settings({"theme": theme})
            if dimensions[0] < 980:
                self.window.resize(1010, 600)
                self.app.processEvents()
            self.window.resize(*dimensions)
            self.app.processEvents()
            self.assertEqual(self.window.sidebar.compact, dimensions[0] < 980)
            for key in (*self.window.tools, "settings"):
                page = self.open_page(key)
                workspace = self.window.workspace_scroll.widget()
                self.assertTrue(workspace.rect().contains(
                    QRect(page.mapTo(workspace, QPoint()), page.size())
                ))
                if key != "settings":
                    pane = page.splitter
                    bounds = [pane.widget(index).geometry() for index in range(pane.count())]
                    self.assertTrue(all(pane.rect().contains(rect) for rect in bounds))
                    self.assertFalse(any(a.intersects(b) for a, b in zip(bounds, bounds[1:])))
                    self.assertFalse(page.output.start.isEnabled())
                    drop_title = page.files.drop_zone.layout().itemAt(1).widget()
                    self.assertGreaterEqual(drop_title.width(), drop_title.minimumSizeHint().width())
                    area = pane.widget(2).findChild(QScrollArea)
                    self.assertLessEqual(page.parameters.width(), area.viewport().width(), key)
                    for button in (page.files.add_files_button, page.files.add_folder_button):
                        self.assertGreaterEqual(button.width(), button.sizeHint().width(), key)
                self.capture(f"{theme}-{key}")
        self.window.resize(1280, 800)
        self.wait_for(lambda: self.window.width() >= 1010 and self.window.sidebar.collapse.isEnabled())
        self.window.toggle_sidebar()
        self.assertTrue(self.window.sidebar.compact)
        self.window.toggle_sidebar()
        self.assertFalse(self.window.sidebar.compact)

    def test_zoom_layout_matrix(self):
        for zoom in ZOOM_LEVELS:
            self.window.change_settings({"zoom": zoom, "theme": "dark" if zoom >= 125 else "light"})
            for width, height in ((1280, 800), (1920, 1080), (2560, 1440)):
                self.window.setFixedSize(width, height)
                for key in (*self.window.tools, "settings"):
                    self.window.navigate(key)
                    self.app.processEvents()
                    with self.subTest(size=(width, height), zoom=zoom, page=key):
                        self.assertEqual(self.window.size().toTuple(), (width, height))
                        self.assertEqual(self.window.workspace_scroll.horizontalScrollBar().maximum(), 0)
                        if key == "settings":
                            continue
                        page = self.window.pages[key]
                        self.assertEqual(page.columns.horizontalScrollBar().maximum(), 0)
                        self.assertTrue(self.window.workspace_scroll.viewport().rect().contains(
                            QRect(page.output.widget.mapTo(self.window.workspace_scroll.viewport(), QPoint()),
                                  page.output.widget.size())
                        ))
                        splitter = page.splitter
                        self.assertEqual(splitter.count(), 3)
                        bounds = [splitter.widget(index).geometry() for index in range(3)]
                        self.assertTrue(all(splitter.rect().contains(rect) for rect in bounds))
                        self.assertFalse(any(a.intersects(b) for a, b in zip(bounds, bounds[1:])))
                        area = splitter.widget(2).findChild(QScrollArea)
                        self.assertLessEqual(page.parameters.width(), area.viewport().width())
                        for action in (page.files.add_files_button, page.files.add_folder_button,
                                       page.files.remove_button, page.files.clear_button):
                            self.assertGreaterEqual(action.width(), action.sizeHint().width(),
                                                    (page.files.width(), page.files.toolbar_mode, action.accessibleName()))
                if zoom in (100, 150) and width == 1280:
                    self.capture(f"settings-{zoom}")
                    self.window.navigate("convert")
                    self.app.processEvents()
                    self.capture(f"convert-{zoom}")

    def test_zoom_and_contextual_parameters(self):
        page = self.open_page("convert")
        for format, states in {
            "PNG": (False, False, False), "JPG": (True, False, True),
            "WebP": (True, False, False), "ICO": (False, True, False),
        }.items():
            page.parameters.format.setCurrentText(format)
            self.assertEqual(tuple(page.parameters.rows[key].isVisible()
                                   for key in ("quality", "ico", "transparency")), states)
        page = self.open_page("settings")
        original_button = self.window.sidebar.links["settings"].height()
        original_icon = self.window.sidebar.links["settings"].iconSize().width()
        page.controls.fields["zoom"].setCurrentText("150%")
        self.app.processEvents()
        self.assertGreater(self.window.sidebar.links["settings"].height(), original_button)
        self.assertGreater(self.window.sidebar.links["settings"].iconSize().width(), original_icon)
        self.assertAlmostEqual(self.window.title.font().pointSizeF(), TITLE_PT * 1.5)
        self.window.save()
        self.assertEqual(Settings(self.settings_path).data["zoom"], 150)

    def test_startup_locale_and_icon(self):
        self.assertEqual(QLocale().name(), "zh_TW")
        self.assertEqual(self.window.windowTitle(), "Image Toolbox")
        self.assertTrue(self.window.isVisible())
        self.assertFalse(self.window.windowIcon().isNull())

    def test_image_import_and_list_management(self):
        page = self.open_page("convert")
        original = self.image("a.png")
        self.image("nested/b.jpg")
        (self.root / "ignored.txt").write_text("ignored")
        before = original.read_bytes()
        page.files.import_files([str(self.root), str(original)])
        self.assertEqual(page.files.model.rowCount(), 2)
        self.wait_for(lambda: not page.preview.canvas.image.isNull())
        self.assertEqual(page.preview.source_size.toTuple(), (640, 480))
        self.assertIn("略過 1 個", page.files.notice.text())
        QTest.mouseClick(page.files.remove_button, Qt.MouseButton.LeftButton)
        self.assertEqual(page.files.model.rowCount(), 1)
        QTest.mouseClick(page.files.clear_button, Qt.MouseButton.LeftButton)
        self.assertEqual(page.files.model.rowCount(), 0)
        self.assertIsNone(page.preview.entry)
        self.assertEqual(original.read_bytes(), before)
        self.assertEqual(self.open_page("compress").files.model.rowCount(), 0)

    def test_real_batch_conversion_with_progress_and_previews(self):
        page = self.open_page("convert")
        heic = self.root / "手機相片.heic"
        with Image.new("RGB", (320, 180), "#aa5055") as image:
            image.save(heic, format="HEIF")
        broken = self.root / "損毀.png"
        broken.write_bytes(b"bad image")
        png = self.image("大量像素.png", size=(4000, 3000))
        target = self.root / "自訂輸出"
        target.mkdir()
        page.files.import_files([str(heic), str(broken), str(png)])
        self.wait_for(lambda: not page.preview.canvas.image.isNull())
        self.assertEqual(page.preview.source_size.toTuple(), (320, 180))
        page.output.field.setText(str(target))
        page.parameters.format.setCurrentText("JPG")
        self.assertTrue(page.output.start.isEnabled())
        ticks = []
        timer = QTimer()
        timer.setInterval(2)
        timer.timeout.connect(lambda: ticks.append(page.output.progress.value()))
        timer.start()
        try:
            QTest.mouseClick(page.output.start, Qt.MouseButton.LeftButton)
            self.wait_for(lambda: page.batch is None and page.output.progress.value() == 3)
        finally:
            timer.stop()
        self.assertGreater(len(ticks), 1)
        self.assertEqual([entry.status for entry in page.files.model.entries], ["成功", "失敗", "成功"])
        self.assertIn("檔案可能已損毀", page.files.model.entries[1].reason)
        self.assertEqual(page.output.counts.text(), "成功 2　失敗 1　略過 0")
        self.wait_for(lambda: not page.preview.result_canvas.image.isNull())
        self.assertIn("320 × 180", page.preview.result_details.text())
        self.assertEqual(page.output.open_path(), target)
        self.assertCountEqual([path.name for path in target.iterdir()], ["大量像素.jpg", "手機相片.jpg"])
        page.files.table.selectRow(1)
        self.assertIn("已損毀", page.preview.result_details.text())

    def test_cancel_worker_stops_queued_images_without_blocking_gui(self):
        page = self.open_page("convert")
        images = [self.image(f"取消 {number}.png") for number in range(4)]
        page.files.import_files([str(path) for path in images])
        page.parameters.format.setCurrentText("JPG")
        began, release = Event(), Event()
        calls = []

        def delayed(path, options, cancelled):
            calls.append(path)
            began.set()
            release.wait(5)
            return convert_image(path, options, cancelled)

        with patch("app.workers.conversion.convert_image", side_effect=delayed):
            try:
                QTest.mouseClick(page.output.start, Qt.MouseButton.LeftButton)
                self.wait_for(lambda: began.is_set() and page.files.model.entries[0].status == "處理中")
                switched = self.open_page("settings")
                self.assertIs(switched, self.window.settings_page)
                self.open_page("convert")
                QTest.keyClick(page.files.table, Qt.Key.Key_Escape)
            finally:
                release.set()
            self.wait_for(lambda: page.batch is None and page.output.progress.value() == 4)
        self.assertEqual(calls, [images[0]])
        self.assertEqual(page.output.counts.text(), "成功 0　失敗 0　略過 4")
        self.assertFalse(list(self.root.glob("*.jpg")))
        self.assertFalse(list(self.root.glob("*.partial")))

    def test_navigation_pages_and_retired_settings_are_removed(self):
        self.assertEqual(tuple(self.window.sidebar.links), ("convert", "compress", "resize", "rename", "info", "animation", "settings"))
        settings = Settings(self.root / "older.ini")
        settings.data["pages"] = {"convert": {"output": "retired path", "parameters": {"format": "PNG"}},
                                  "crop": {"x": 8}, "pdf_to_image": {}}
        settings.data["presets"] = {"mixed": {"convert": {"format": "PNG"}, "rotate": {"angle": 90}},
                                    "retired": {"image_to_pdf": {}}}
        settings.save()
        reloaded = Settings(self.root / "older.ini")
        self.assertEqual(reloaded.data["pages"], {"convert": {"parameters": {"format": "PNG"}}})
        self.assertEqual(reloaded.data["presets"], {"mixed": {"convert": {"format": "PNG"}}})

    def test_corrupt_settings_recover_and_can_be_saved_again(self):
        path = self.root / "corrupt.ini"
        path.write_text("[General]\napplication={broken-json\n", encoding="utf-8")
        recovered = Settings(path)
        self.assertEqual(recovered.data["zoom"], 100)
        self.assertEqual(recovered.data["pages"], {})
        recovered.data["zoom"] = 125
        self.assertTrue(recovered.save())
        self.assertEqual(Settings(path).data["zoom"], 125)

    def test_release_version_and_legacy_collision_settings(self):
        settings = Settings(self.root / "legacy.ini")
        for legacy in ("略過同名檔案", "每次詢問"):
            with self.subTest(policy=legacy):
                settings.store.setValue("application", json.dumps({"collision": legacy, "quality": 72}))
                settings.store.sync()
                migrated = Settings(self.root / "legacy.ini")
                self.assertNotIn("collision", migrated.data)
                self.assertEqual(migrated.data["quality"], 72)
                page = self.open_page("settings")
                page.load(migrated.data)
                self.assertNotIn("collision", page.output_controls.fields)
                self.assertTrue(migrated.save())
                persisted = json.loads(migrated.store.value("application", type=str))
                self.assertNotIn("collision", persisted)
        self.assertEqual(self.window.sidebar.version.text(), "v1.0.0-rc1")
        self.assertEqual(self.app.applicationVersion(), "v1.0.0-rc1")
        self.assertIn("Image Toolbox  ·  v1.0.0-rc1",
                      [label.text() for label in page.findChildren(QLabel)])

    def test_preview_caches_and_queues_are_bounded_on_repeated_import(self):
        page = self.open_page("convert")
        model = page.files.model
        model.THUMBNAIL_LIMIT = 8
        model.THUMBNAIL_QUEUE_LIMIT = 4
        # Exercise eviction using real images without depending on host RSS accounting.
        page.preview_cache = PreviewCache(limit=6 * 1024 * 1024)
        paths = [self.image(f"預覽 {row}.jpg", size=(1920, 1080)) for row in range(12)]
        for _ in range(2):
            self.assertEqual(page.files.import_files(paths), len(paths))
            for row in range(len(paths)):
                page.files.table.selectRow(row)
                model.data(model.index(row, 0), Qt.ItemDataRole.DecorationRole)
                self.assertLessEqual(len(model.thumbnail_jobs), 4)
                self.assertLessEqual(len(page.preview_waiting), 2)
            self.wait_for(lambda: not page.preview_active and not model.thumbnail_jobs)
            self.assertEqual(page.preview.entry.path, paths[-1])
            self.assertFalse(page.preview.canvas.image.isNull())
            self.assertLessEqual(page.preview_cache.total, page.preview_cache.limit)
            self.assertLessEqual(len(model.thumbnails), 8)
            page.files.clear()
            self.assertFalse(model.thumbnails)
            self.assertTrue(page.preview.canvas.image.isNull())

    def test_close_cancels_running_conversion_and_waits_for_worker(self):
        page = self.open_page("convert")
        paths = [self.image(f"關閉 {row}.png") for row in range(3)]
        page.files.import_files(paths)
        page.parameters.format.setCurrentText("JPG")
        began, release = Event(), Event()

        def delayed(path, options, cancelled):
            began.set()
            release.wait(8)
            return convert_image(path, options, cancelled)

        with patch("app.workers.conversion.convert_image", side_effect=delayed) as process:
            page.start()
            try:
                self.wait_for(began.is_set)
                self.assertFalse(self.window.close())
                self.assertTrue(page.batch.stop.is_set())
                self.assertTrue(self.window.isVisible())
            finally:
                release.set()
            self.wait_for(lambda: not self.window.isVisible())
            self.assertEqual(process.call_count, 1)
        self.assertEqual(self.window.image_pool.activeThreadCount(), 0)
        self.assertFalse(list(self.root.glob("*.jpg")))
        self.assertFalse(list(self.root.glob("*.partial")))

    def test_compression_and_resize_batch_use_shared_pool_and_show_results(self):
        paths = [self.image(f"原圖 {item}.png", size=(560, 320)) for item in range(2)]
        target = self.root / "輸出"
        target.mkdir()
        compress = self.open_page("compress")
        compress.files.import_files([str(path) for path in paths])
        compress.output.field.setText(str(target))
        compress.parameters.set_values({"format": "JPG", "mode": "目標檔案大小", "target": 15, "unit": "KB"})
        QTest.mouseClick(compress.output.start, Qt.MouseButton.LeftButton)
        resize = self.open_page("resize")
        self.assertIs(compress.pool, resize.pool)
        self.assertEqual(resize.pool.maxThreadCount(), 1)
        resize.files.import_files([str(path) for path in paths])
        resize.output.field.setText(str(target))
        resize.parameters.set_values({"format": "PNG", "mode": "指定最短邊", "shortest": 80})
        QTest.mouseClick(resize.output.start, Qt.MouseButton.LeftButton)
        self.wait_for(lambda: resize.batch is None and compress.batch is None
                      and resize.output.progress.value() == compress.output.progress.value() == 2)
        self.wait_for(lambda: not resize.preview.result_canvas.image.isNull())
        self.assertEqual(resize.preview.result_canvas.image.size().toTuple(), (140, 80))
        self.assertIn("140 × 80", resize.preview.result_details.text())
        self.open_page("compress")
        self.wait_for(lambda: not compress.preview.result_canvas.image.isNull())
        self.assertTrue(any(word in compress.preview.result_details.text() for word in ("減少", "增加")))
        for entry in compress.files.model.entries:
            self.assertEqual(entry.status, "成功")
            self.assertLessEqual(entry.result.output_bytes, 15 * 1024)
        self.assertEqual(len(list(target.iterdir())), 4)

    def test_drop_event_imports_local_files(self):
        page = self.open_page("resize")
        image = self.image()
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(image)), QUrl("https://example.invalid/image.png")])
        target = page.files.drop_zone
        action = Qt.DropAction.CopyAction
        enter = QDragEnterEvent(QPoint(10, 10), action, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        drop = QDropEvent(QPointF(10, 10), action, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        self.app.sendEvent(target, enter)
        self.assertTrue(enter.isAccepted())
        self.assertTrue(target.property("dragging"))
        self.app.sendEvent(target, drop)
        self.assertTrue(drop.isAccepted())
        self.assertFalse(target.property("dragging"))
        self.assertEqual(page.files.model.entries[0].path, image)

        self.app.processEvents()
        self.assertTrue(page.files.table.isVisible())
        next_image = self.image("second.png")
        mime.setUrls([QUrl.fromLocalFile(str(next_image))])
        target = page.files.table.viewport()
        enter = QDragEnterEvent(QPoint(10, 10), action, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        self.app.sendEvent(target, enter)
        self.assertTrue(enter.isAccepted())
        drop = QDropEvent(QPointF(10, 10), action, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        self.app.sendEvent(target, drop)
        self.assertTrue(drop.isAccepted())
        self.assertEqual([entry.path for entry in page.files.model.entries], [image, next_image])

    def test_dropped_gain_map_jpeg_and_original_heic_preview_and_convert(self):
        page = self.open_page("convert")
        original = self.root / "原始相片.heic"
        with Image.new("RGB", (64, 48), "blue") as photo:
            photo.save(original, format="HEIF")
        drop_directory = self.root / "拖曳替代檔"
        drop_directory.mkdir()
        rendered = write_gain_map_jpeg(drop_directory / "相片.JPG")
        self.assertEqual(page.files.import_files([str(original)]), 1)

        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(rendered))])
        target = page.files.drop_zone
        action = Qt.DropAction.CopyAction
        enter = QDragEnterEvent(QPoint(10, 10), action, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        drop = QDropEvent(QPointF(10, 10), action, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        self.app.sendEvent(target, enter)
        self.app.sendEvent(target, drop)
        self.assertTrue(drop.isAccepted())
        self.assertEqual([entry.path for entry in page.files.model.entries], [original, rendered])
        page.files.table.selectRow(1)
        self.wait_for(lambda: page.preview.source_size.toTuple() == (48, 64)
                      and not page.preview.canvas.image.isNull())

        page.parameters.format.setCurrentText("PNG")
        page.output.set_path(str(self.root))
        page.output.start.click()
        self.wait_for(lambda: page.batch is None and page.output.progress.value() == 2)
        self.assertEqual([entry.status for entry in page.files.model.entries], ["成功", "成功"])
        with Image.open(self.root / "相片.png") as exported:
            self.assertEqual(exported.size, (48, 64))

    def test_rename_preview(self):
        paths = [str(self.image(name)) for name in ("a.png", "b.png", "c.png")]
        page = self.open_page("rename")
        page.files.import_files(paths)
        page.parameters.set_values({"prefix": "旅遊_", "find": "a", "replace": "相片", "sequence": True, "start": 7})
        self.assertEqual(page.preview.names.item(0, 1).text(), "旅遊_相片007.png")
        self.assertEqual(sorted(path.name for path in self.root.glob("*.png")), ["a.png", "b.png", "c.png"])

    def test_image_information(self):
        path = self.image("camera.jpg")
        page = self.open_page("info")
        page.files.import_files([str(path)])
        self.wait_for(lambda: page.parameters.report is not None)
        self.assertEqual(page.parameters.values_display["mode"].text(), "RGB")
        self.assertIn("300", page.parameters.values_display["dpi"].text())
        self.assertEqual(page.parameters.values_display["make"].text(), "Test camera")
        self.assertIn("2026:12:10", page.parameters.values_display["date"].text())

    def test_rename_sort_copy_and_undo_from_window(self):
        paths = [self.image("乙.png"), self.image("甲.png"), self.image("丙.png")]
        copies = self.root / "副本"
        copies.mkdir()
        page = self.open_page("rename")
        page.files.import_files([str(path) for path in paths])
        page.parameters.set_values({"order": "檔名", "template": "{name}_{date}_{number}", "step": 3})
        self.wait_for(lambda: page.output.start.isEnabled())
        expected = sorted(paths, key=lambda path: path.name.casefold())
        self.assertEqual([entry.path for entry in page.files.model.entries], expected)
        page.files.move_rows([0], 3)
        expected = [*expected[1:], expected[0]]
        self.assertEqual([entry.path for entry in page.files.model.entries], expected)
        self.assertEqual(page.parameters.order.currentText(), "手動順序")
        self.assertIn("20261210_150000_004", page.preview.names.item(1, 1).text())
        page.output.field.setText(str(copies))
        QTest.mouseClick(page.output.start, Qt.MouseButton.LeftButton)
        self.wait_for(lambda: page.journal is not None and page.batch is None)
        self.assertCountEqual([file.read_bytes() for file in copies.iterdir()], [file.read_bytes() for file in paths])
        with patch.object(page, "confirm", return_value=True) as confirm:
            QTest.mouseClick(page.undo, Qt.MouseButton.LeftButton)
            self.wait_for(lambda: page.batch is None and page.journal is None)
        confirm.assert_called_once()
        self.assertEqual(list(copies.iterdir()), [])

    def test_direct_rename_requires_confirmation_and_restores_paths(self):
        path = self.image("原檔.png")
        original = path.read_bytes()
        page = self.open_page("rename")
        page.files.import_files([str(path)])
        page.parameters.set_values({"prefix": "更名_", "rename_mode": "直接重新命名"})
        with patch.object(page, "confirm", return_value=False) as confirm:
            QTest.mouseClick(page.output.start, Qt.MouseButton.LeftButton)
        confirm.assert_called_once()
        self.assertIsNone(page.batch)
        self.assertTrue(path.exists())
        with patch.object(page, "confirm", return_value=True):
            QTest.mouseClick(page.output.start, Qt.MouseButton.LeftButton)
        self.wait_for(lambda: page.journal is not None and page.batch is None)
        renamed = path.with_name("更名_原檔.png")
        self.assertEqual(page.files.model.entries[0].path, renamed)
        self.assertEqual(renamed.read_bytes(), original)
        page.files.table.setFocus()
        QTest.keyClick(page.files.table, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.wait_for(lambda: page.batch is None and page.journal is None)
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse(renamed.exists())

    def test_information_clipboard_and_batch_metadata_cleaning(self):
        paths = [self.image("有日期.png"), self.image("相機.jpg")]
        target = self.root / "移除結果"
        target.mkdir()
        page = self.open_page("info")
        page.files.import_files([str(path) for path in paths])
        self.wait_for(lambda: page.parameters.report is not None)
        clipboard = self.preserve_clipboard()
        page.parameters.copy_field("name")
        self.assertEqual(clipboard.text(), paths[0].name)
        QTest.mouseClick(page.parameters.copy_all, Qt.MouseButton.LeftButton)
        self.assertIn("完整路徑", clipboard.text())
        self.assertIn("Test camera", clipboard.text())
        page.output.field.setText(str(target))
        page.parameters.scope.setCurrentText("移除全部 EXIF 資訊")
        QTest.mouseClick(page.output.start, Qt.MouseButton.LeftButton)
        self.wait_for(lambda: page.batch is None and page.output.progress.value() == 2)
        self.wait_for(lambda: not page.preview.result_canvas.image.isNull())
        for path in paths:
            with Image.open(target / path.name) as cleaned:
                self.assertFalse(cleaned.getexif())
            with Image.open(path) as original:
                self.assertIn(271, original.getexif())
        self.assertIn("保留原始壓縮影像", page.preview.result_details.text())

    def test_theme_parameters_and_presets_persist(self):
        convert = self.open_page("convert")
        convert.parameters.set_values({"format": "WebP", "quality": 78})
        self.assertTrue(convert.parameters.quality.isEnabled())
        self.assertFalse(convert.parameters.rows["ico"].isVisible())
        convert.output.field.setText(str(self.root))
        self.assertTrue(convert.output.open.isEnabled())
        self.open_page("settings")
        self.window.change_settings({"theme": "dark"})
        self.window.save_preset("網頁")
        convert.parameters.format.setCurrentText("ICO")
        self.assertFalse(convert.parameters.rows["ico"].isHidden())
        self.window.apply_preset("網頁")
        source = self.image("預設集.png")
        convert.files.import_files([str(source)])
        convert.output.field.clear()
        QTest.mouseClick(convert.output.start, Qt.MouseButton.LeftButton)
        self.wait_for(lambda: convert.batch is None and source.with_suffix(".webp").is_file())
        with Image.open(source.with_suffix(".webp")) as output:
            self.assertEqual(output.format, "WEBP")
        self.window.close()
        saved = Settings(self.settings_path)
        self.assertEqual(saved.data["theme"], "dark")
        self.assertEqual(saved.data["pages"]["convert"]["parameters"]["format"], "WebP")
        self.assertNotIn("output", saved.data["pages"]["convert"])
        self.assertIn("網頁", saved.data["presets"])
        reopened = MainWindow(saved)
        try:
            self.assertTrue(reopened.dark)
            self.assertEqual(reopened.pages["convert"].parameters.quality.value(), 78)
            reopened.change_settings({"remember": False})
            reopened.save()
            self.assertEqual(Settings(self.settings_path).data["pages"], {})
        finally:
            reopened.close()
            reopened.deleteLater()

    def test_clipboard_bitmap_transparency_full_output_and_temporary_cleanup(self):
        page = self.open_page("convert")
        clipboard = self.preserve_clipboard()
        image = QImage(1560, 70, QImage.Format.Format_RGBA8888)
        image.fill(QColor(30, 100, 150, 89))
        self.assertTrue(set_clipboard_image(image))
        page.files.table.setFocus()
        QTest.keyClick(page.files.table, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(page.files.model.rowCount(), 1)
        temporary = page.files.model.entries[0].path
        self.assertTrue(temporary.is_file())
        with Image.open(temporary) as source:
            self.assertEqual(source.getpixel((0, 0))[3], 89)
        with self.assertRaisesRegex(ValueError, "輸出資料夾"):
            page.validate_clipboard_destination(None)
        page.output.set_path(str(self.root))
        page.parameters.format.setCurrentText("PNG")
        QTest.mouseClick(page.output.start, Qt.MouseButton.LeftButton)
        self.wait_for(lambda: page.batch is None and bool(page.files.model.entries[0].result))
        clipboard.setText("old clipboard")
        page.files.table.setFocus()
        QTest.keyClick(page.files.table, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        self.wait_for(lambda: clipboard.mimeData().hasFormat("image/png"))
        result = QImage.fromData(clipboard.mimeData().data("image/png"), "PNG")
        self.assertEqual(result.size().toTuple(), (1560, 70))
        self.assertEqual(result.pixelColor(0, 0).alpha(), 89)
        page.files.table.setFocus()
        QTest.keyClick(page.files.table, Qt.Key.Key_Delete)
        self.wait_for(lambda: not temporary.exists())
        self.assertEqual(page.files.model.rowCount(), 0)
        self.assertTrue(next(self.root.glob("剪貼簿_*.png")).is_file())

    def test_clipboard_multiple_file_urls_and_editing_shortcuts(self):
        clipboard = self.preserve_clipboard()
        paths = [self.image("一張 & 空格.png"), self.image("第二張.jpg")]
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
        clipboard.setMimeData(mime)
        page = self.open_page("rename")
        page.files.table.setFocus()
        QTest.keyClick(page.files.table, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual([entry.path for entry in page.files.model.entries], paths)
        field = page.parameters.fields["template"]
        field.setFocus()
        field.setText("只選文字")
        QTest.keyClick(field, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(field.selectedText(), "只選文字")
        QTest.keyClick(field, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(clipboard.text(), "只選文字")
        clipboard.setText("文字貼上")
        QTest.keyClick(field, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(field.text(), "文字貼上")
        QTest.keyClick(field, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(field.text(), "只選文字")
        QTest.keyClick(field, Qt.Key.Key_Delete)
        self.assertEqual(page.files.model.rowCount(), 2)
        with patch.object(page.files, "open_files") as files, patch.object(page.files, "open_folder") as folder:
            QTest.keyClick(field, Qt.Key.Key_O, Qt.KeyboardModifier.ControlModifier)
            QTest.keyClick(field, Qt.Key.Key_O, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        files.assert_called_once()
        folder.assert_called_once()
        page.files.table.setFocus()
        QTest.keyClick(page.files.table, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(len(page.files.table.selectionModel().selectedRows()), 2)
        QTest.keyClick(page.files.table, Qt.Key.Key_Delete)
        self.assertEqual(page.files.model.rowCount(), 0)
        self.assertTrue(all(path.is_file() for path in paths))

    def test_launch_target_page_multi_import_and_visible_quick_confirmation(self):
        paths = [self.image("啟動 & 相片.png"), self.image("快速 測試.png")]
        self.window.actions.receive_launch(LaunchRequest("resize", "", tuple(map(str, paths))))
        self.wait_for(lambda: self.window.active_key == "resize"
                      and self.window.pages["resize"].files.model.rowCount() == 2)
        self.window.actions.receive_launch(LaunchRequest("", "JPG", tuple(map(str, paths))))
        self.wait_for(lambda: self.window.actions.quick is not None)
        quick = self.window.actions.quick
        self.assertFalse(list(self.root.glob("*.jpg")))
        self.assertEqual(quick.items.count(), 2)
        self.assertIn("等待確認", quick.summary.text())
        QTest.mouseClick(quick.start, Qt.MouseButton.LeftButton)
        self.wait_for(lambda: quick.batch is None and quick.progress.value() == 2)
        self.assertEqual(quick.counts, {"success": 2, "failed": 0, "skipped": 0})
        self.assertTrue(all(path.with_suffix(".jpg").is_file() for path in paths))
        quick.reject()

    def test_geometry_splitters_and_privacy_after_reopen(self):
        page = self.open_page("convert")
        source = self.image("保密測試.png")
        page.files.import_files([str(source)])
        available = self.window.screen().availableSize()
        frame = self.window.frameGeometry().size() - self.window.size()
        self.window.resize(QSize(1210, 765).boundedTo(available - frame))
        self.app.processEvents()
        page.splitter.setSizes([330, 300, 340])
        page.preview.splitter.setSizes([190, 195])
        page.output.field.setText(str(self.root / "工作輸出資料夾"))
        page.parameters.set_values({"format": "WebP", "quality": 49})
        self.app.processEvents()
        self.window.save()
        saved = Settings(self.settings_path)
        self.assertTrue(saved.data["geometry"])
        self.assertEqual(set(saved.data["splitters"]["convert"]), {"columns", "preview"})
        self.assertNotIn("保密測試", self.settings_path.read_text(encoding="utf-8"))
        self.assertNotIn("工作輸出資料夾", self.settings_path.read_text(encoding="utf-8"))
        other = MainWindow(saved)
        try:
            other.show()
            self.app.processEvents()
            self.assertEqual(other.size(), self.window.size())
            self.assertEqual(other.pages["convert"].splitter.sizes(), page.splitter.sizes())
            self.assertEqual(other.pages["convert"].parameters.quality.value(), 49)
            self.assertEqual(other.pages["convert"].files.model.rowCount(), 0)
        finally:
            other.close()
            other.deleteLater()


if __name__ == "__main__":
    unittest.main()
