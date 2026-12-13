from pathlib import Path
from threading import Event

import pytest
from PIL import Image
from PySide6.QtCore import QPoint, QPointF, Qt, QUrl
from PySide6.QtCore import QMimeData
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QApplication

from app.animation import controller
from app.animation.animation import read_frames
from app.application import configure_application
from app.config.metrics import scaled
from app.config.settings import Settings
from app.core.errors import ProcessingFailure
from app.ui.main_window import MainWindow
from app.ui.animation import page as workspace
from test_animation_source import make_video


@pytest.fixture
def window(qapp, qtbot, tmp_path):
    assert qapp.platformName() == "offscreen"
    configure_application(qapp)
    qapp.setQuitOnLastWindowClosed(False)
    window = MainWindow(Settings(tmp_path / "settings.ini"))
    window.show()
    qapp.processEvents()
    yield window
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=10_000)
    window.deleteLater()


def enter(window):
    window.sidebar.links["animation"].click()
    QApplication.processEvents()
    return window.animation_page


def opened(page, path, qtbot):
    assert page.load_source(path)
    qtbot.waitUntil(lambda: page.state.loaded and not page.busy, timeout=15_000)
    qtbot.waitUntil(lambda: page.preview.views[0].item is not None, timeout=12_000)


def select(field, data):
    assert field.findData(data) >= 0
    field.setCurrentIndex(field.findData(data))


def test_lazy_navigation_and_missing_dependencies_preserve_image_tools(window, qtbot, tmp_path, monkeypatch):
    assert window.animation_page is None
    assert tuple(window.sidebar.links) == ("convert", "compress", "resize", "rename", "info", "animation", "settings")
    for key in ("compress", "resize", "rename", "info", "convert"):
        window.navigate(key)
        assert window.stack.currentWidget() is window.pages[key]
    assert window.animation_page is None

    def missing():
        raise ProcessingFailure("動圖轉換需要選用的影片依賴。")

    monkeypatch.setattr(workspace, "require_python_packages", missing)
    page = enter(window)
    assert window.stack.currentWidget() is page and page.dependency_row.isVisible()
    assert not page.open_button.isEnabled() and page.service is None
    window.navigate("convert")
    image = tmp_path / "source.png"
    with Image.new("RGB", (20, 30), "blue") as contents:
        contents.save(image)
    image_page = window.pages["convert"]
    assert image_page.files.import_files([image]) == 1
    image_page.parameters.set_values({"format": "JPG"})
    image_page.start()
    qtbot.waitUntil(lambda: image_page.batch is None, timeout=8_000)
    assert (tmp_path / "source.jpg").is_file()


def test_drag_load_real_transport_thumbnails_and_timeline(window, tmp_path, qtbot):
    page = enter(window)
    assert page.service is None and not page.state.loaded
    path = make_video(tmp_path / "實際影片.mkv", count=30)
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path))])
    viewport = page.preview.views[0].viewport()
    action = Qt.DropAction.CopyAction
    press = QDragEnterEvent(QPoint(10, 10), action, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(viewport, press)
    assert press.isAccepted()
    target = QDropEvent(QPointF(10, 10), action, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(viewport, target)
    assert target.isAccepted()
    qtbot.waitUntil(lambda: page.state.loaded, timeout=15_000)
    qtbot.waitUntil(lambda: bool(page.timeline.canvas.frames), timeout=10_000)

    page.timeline.start_edit.lineEdit().setText("00:00:00.200")
    page.timeline.start_edit.commit()
    page.timeline.end_edit.lineEdit().setText("00:00:00.700")
    page.timeline.end_edit.commit()
    assert (page.state.start, page.state.end) == (200, 700)
    page.timeline.zoom_in.click()
    assert page.state.zoom > 1 and page.timeline.scroll.isEnabled()
    page.timeline.scroll.setValue(400000)
    assert page.state.visible_start > 0
    page.timeline.fit_button.click()
    assert page.state.zoom == 1

    page.state.seek(300)
    page.timeline.next.click()
    qtbot.waitUntil(lambda: page.state.frame_override is not None)
    initial = page.state.frame_override
    page.timeline.previous.click()
    assert page.state.frame_override == initial - 1
    qtbot.waitUntil(lambda: f"影格 {initial}" in page.timeline.frame.text())

    page.timeline.selected.setChecked(True)
    page.timeline.loop.setChecked(True)
    page.state.seek(690)
    page.timeline.play.click()
    assert page.state.playing
    page.state.timer.stop()
    page.state.advance(50)
    assert page.state.position == 240
    page.timeline.play.click()
    assert not page.state.playing


@pytest.mark.parametrize("fmt,extension", [("GIF", ".gif"), ("APNG", ".png"), ("WebP", ".webp")])
def test_actual_preview_and_export_options(window, qtbot, tmp_path, fmt, extension):
    page = enter(window)
    opened(page, make_video(tmp_path / "source.mkv", count=12), qtbot)
    params = page.parameters
    select(params.fields["format"], fmt)
    select(params.fields["resolution"], "Custom")
    params.fields["width"].setValue(80)
    assert params.fields["height"].value() == 45
    select(params.fields["fps"], "20 FPS")
    select(params.fields["speed"], "2x")
    select(params.fields["loop"], "Custom")
    params.fields["loop_count"].setValue(2)
    params.fields["reverse"].setChecked(True)
    params.advanced_section.set_expanded(True)
    if fmt == "GIF":
        select(params.fields["gif_quality"], "Standard Quality")
        select(params.fields["dithering"], "Bayer")
        assert params.fields["gif_quality"].currentData() == "Custom"
    elif fmt == "APNG":
        select(params.fields["apng_effort"], "Maximum")
    else:
        select(params.fields["webp_mode"], "Lossy")
        params.fields["webp_quality"].setValue(73)
        assert params.fields["webp_quality"].isVisible()
    page.state.set_trim(0, 300)
    page.state.seek(100)
    with qtbot.waitSignal(page.service.events.completed, timeout=15_000):
        page.output.preview.click()
    qtbot.waitUntil(lambda: page.preview.views[1].item is not None, timeout=10_000)
    assert page.artifact.result["frames"] == 3
    assert page.artifact.result["plays"] == 2
    assert page.artifact.result["width"] == 80 and page.artifact.result["height"] == 45
    assert page.output.progress.value() == 100

    left, right = page.preview.views
    left.apply_view(2.5, QPointF(.4, .5))
    left.viewChanged.emit(left.zoom, left.center())
    assert right.zoom == left.zoom == 2.5
    page.preview.display_mode.setCurrentIndex(1)
    assert left.isVisible() and not right.isVisible()
    page.preview.display_mode.setCurrentIndex(2)
    assert right.isVisible() and not left.isVisible()
    page.preview.display_mode.setCurrentIndex(0)
    assert right.isVisible() and left.isVisible()
    page.preview.fit_button.click()
    assert left.fit_mode and right.fit_mode

    params.fields["reverse"].setChecked(False)
    assert page.stale and "變更" in right.notice
    params.fields["reverse"].setChecked(True)
    assert not page.stale
    path = tmp_path / ("匯出" + extension)
    path.write_bytes(b"existing")
    page.output.folder.setText(str(tmp_path))
    page.output.name.setText("匯出")
    qtbot.waitUntil(lambda: page.output.export.isEnabled())
    with qtbot.waitSignal(page.service.events.completed, timeout=15_000):
        page.output.export.click()
    assert page.export_path.name == "匯出_1" + extension and page.artifact.result["reused"]
    assert len(list(read_frames(page.export_path))) == 3 and path.read_bytes() == b"existing"
    assert page.output.result_actions.isEnabled()
    assert "耗時" in page.output.times.text()


def test_settings_per_format_theme_zoom_and_resource_release(window, qtbot, tmp_path):
    page = enter(window)
    select(page.parameters.fields["format"], "WebP")
    select(page.parameters.fields["webp_mode"], "Lossy")
    page.parameters.fields["webp_quality"].setValue(77)
    select(page.parameters.fields["format"], "GIF")
    select(page.parameters.fields["palette"], "Per-Frame Palette")
    select(page.parameters.fields["format"], "WebP")
    assert page.parameters.fields["webp_quality"].value() == 77
    window.save()
    saved = Settings(tmp_path / "settings.ini").data["animation"]
    assert saved["formats"]["GIF"]["palette"] == "Per-Frame Palette"
    assert saved["formats"]["WebP"]["webp_quality"] == 77
    path = make_video(tmp_path / "source.mkv", count=10)
    opened(page, path, qtbot)
    session = page.service.session
    canvas = page.timeline.canvas
    for theme, zoom in (("dark", 150), ("light", 85), ("system", 100)):
        window.change_settings({"theme": theme, "zoom": zoom})
        QApplication.processEvents()
        assert canvas.height() == scaled(91)
        assert page.preview.views[0].item is not None
        assert page.output.export.isVisible()
        assert page.output.export.mapTo(window, QPoint()).y() + page.output.export.height() <= window.height()
        if theme != "system":
            assert window.dark == (theme == "dark")
    page.state.toggle_play()
    window.navigate("info")
    assert not page.state.playing and not page.state.loaded and page.service is None
    qtbot.waitUntil(lambda: page.disposing is None, timeout=12_000)
    assert not session.exists()
    assert all(view.item is None for view in page.preview.views)
    assert not page.timeline.canvas.frames


def test_demo_uses_an_actual_video_and_closes(window, qtbot):
    page = enter(window)
    page.demo_action.trigger()
    qtbot.waitUntil(lambda: page.state.loaded and not page.busy, timeout=15_000)
    qtbot.waitUntil(lambda: page.preview.views[0].item is not None)
    assert page.demo and Path(page.media.path).is_file() and page.media.total_frames == 96
    assert not page.output.preview.isEnabled() and not page.output.export.isEnabled()
    media = Path(page.media.path)
    page.clear_button.click()
    qtbot.waitUntil(lambda: page.disposing is None, timeout=12_000)
    assert not media.exists()


def test_cancel_and_window_close_wait_for_cleanup(window, qtbot, tmp_path, monkeypatch):
    page = enter(window)
    opened(page, make_video(tmp_path / "source.mkv", count=8), qtbot)
    session = page.service.session
    started = Event()

    def active_work(_source, _config, directory, token, _progress):
        (directory / "pending.gif").write_bytes(b"pending")
        started.set()
        assert token.event.wait(10)
        token.check()

    monkeypatch.setattr(controller, "convert", active_work)
    page.output.preview.click()
    assert started.wait(5)
    page.output.cancel.click()
    qtbot.waitUntil(lambda: not page.busy, timeout=10_000)
    assert not list(session.glob("job-*"))
    assert "取消" in page.output.status.text()
    started.clear()
    page.output.export.click()
    assert started.wait(5)
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=12_000)
    assert not session.exists()
    assert not (tmp_path / "source.gif").exists()


def test_shortcuts_and_output_actions_remain_in_the_main_window(window, qtbot, tmp_path, monkeypatch):
    page = enter(window)
    opens = []
    actions = []
    monkeypatch.setattr(page, "open_dialog", lambda: opens.append("open"))
    monkeypatch.setattr(workspace, "open_result", lambda path, action: actions.append((path, action)))
    clip = make_video(tmp_path / "keyboard.mkv", count=8)
    opened(page, clip, qtbot)
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent

    canvas = page.timeline.canvas
    canvas.setFocus()
    control = Qt.KeyboardModifier.ControlModifier
    QApplication.sendEvent(canvas, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_O, control))
    assert opens == ["open"]
    QApplication.sendEvent(canvas, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier))
    assert page.state.playing
    page.state.pause()
    page.fullscreen.click()
    assert window.isFullScreen()
    QApplication.sendEvent(canvas, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    assert not window.isFullScreen()
    result = tmp_path / "result.gif"
    result.write_bytes(b"result")
    page.export_path = result
    page.refresh_controls()
    for item in page.output.result_actions.menu().actions():
        item.trigger()
    assert actions == [(result, "file"), (result, "browser"), (result, "reveal")]


def test_playback_coalesces_ticks_but_seek_supersedes_pending_pair(window, qtbot, tmp_path, monkeypatch):
    page = enter(window)
    opened(page, make_video(tmp_path / "clock.mkv", count=30), qtbot)
    qtbot.waitUntil(lambda: not page.frame_pending)
    requests = []
    monkeypatch.setattr(page.service, "request_frame", lambda *args: requests.append(args))
    page.state.toggle_play()
    page.state.timer.stop()
    for _ in range(3):
        page.state.advance(16)
    assert [request[0] for request in requests] == [16]
    page.service.events.frameLocated.emit(page.frame_ticket, 0)
    assert [request[0] for request in requests] == [16, 48]
    page.state.advance(16)
    page.state.seek(500)
    assert requests[-1][0] == 500
    assert page.next_position is None


@pytest.mark.parametrize("fmt", ["GIF", "APNG", "WebP"])
def test_preview_speed_independent_of_encoded_delays(window, qtbot, tmp_path, fmt):
    page = enter(window)
    opened(page, make_video(tmp_path / "speed.mkv", count=30), qtbot)
    select(page.parameters.fields["format"], fmt)
    page.state.set_speed(.5)
    assert page.configuration().settings.playback_speed == 1
    for fps, speed in ((15, .5), (60, 1), (30, 2)):
        select(page.parameters.fields["fps"], f"{fps} FPS")
        select(page.parameters.fields["speed"], f"{speed}x")
        assert page.state.preview_speed == .5
        with qtbot.waitSignal(page.service.events.completed, timeout=15_000) as signal:
            page.output.preview.click()
        qtbot.waitUntil(lambda: not page.busy)
        delays = [float(delay) for _, delay in read_frames(signal.args[1].path)]
        assert len(delays) == round(fps / speed)
        assert sum(delays) == pytest.approx(1 / speed, abs=.001)
        if fmt == "GIF" and fps == 60:
            assert set(delays) == {.01, .02}
