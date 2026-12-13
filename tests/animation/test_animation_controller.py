from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import logging
from pathlib import Path
from threading import Event, enumerate as threads
from weakref import ref

import pytest
from PySide6.QtCore import QObject
from app.animation import controller, dependencies
from app.animation.animation import read_frames
from app.animation.controller import LatestWorker, MediaBackend, ThumbnailRequest
from app.animation.conversion import export_artifact
from app.animation.models import FormatSettings, MediaInfo, OutputConfiguration
from app.animation.runtime import Cancelled, Token
from app.core import paths
from app.core.errors import ProcessingFailure
from test_animation_source import make_video


def open_source(backend, qtbot, path):
    with qtbot.waitSignal(backend.events.sourceReady, timeout=12_000) as signal:
        generation = backend.open_source(path)
    qtbot.waitUntil(lambda: not backend.probing, timeout=5_000)
    assert signal.args[0] == generation
    return signal.args[1]


def complete(backend, qtbot, start):
    with qtbot.waitSignal(backend.events.completed, timeout=12_000) as signal:
        start()
    qtbot.waitUntil(lambda: not backend.busy, timeout=5_000)
    return signal.args[1]


@pytest.mark.parametrize("fmt,extension", [("GIF", ".gif"), ("APNG", ".png"), ("WebP", ".webp")])
def test_real_snapshot_preview_export_reuse_and_settings_invalidation(tmp_path, qtbot, monkeypatch, fmt, extension):
    original = make_video(tmp_path / "source.mkv", count=6)
    requested = tmp_path / ("out" + extension)
    requested.write_bytes(b"existing output")
    real_convert = controller.convert
    conversions = []

    def counted(source, config, *args):
        conversions.append(config)
        return real_convert(source, config, *args)

    monkeypatch.setattr(controller, "convert", counted)
    with MediaBackend(temp_dir=tmp_path) as service:
        source = open_source(service, qtbot, original)
        stages = []
        service.events.progressUpdated.connect(stages.append)
        config = OutputConfiguration(source.info.path, str(requested), fmt, FormatSettings(), 0, None)

        preview = complete(service, qtbot, lambda: service.generate_preview(config))
        assert preview.result["frames"] == 6 and not preview.result["reused"]
        assert not any(stage.kind == "preview" and stage.encoding_fps is not None and stage.encoding_fps <= 0
                       for stage in stages)
        assert stages[-1].overall_percent == 100 and stages[-1].elapsed_seconds > 0

        with qtbot.waitSignal(service.events.frameReady, timeout=8_000) as signal:
            service.request_frame(60, "client-generation")
        generation, source_image, output_image = signal.args
        assert generation == "client-generation"
        assert source_image.width() == output_image.width() == 160
        assert source_image.height() == output_image.height() == 90

        exported = complete(service, qtbot, lambda: service.export(config))
        published = Path(exported.result["export_path"])
        assert published.name == "out_1" + extension
        assert exported.result["reused"] and len(conversions) == 1
        assert published.read_bytes() == preview.path.read_bytes()
        assert len(list(read_frames(published))) == 6
        assert requested.read_bytes() == b"existing output"

        changed = replace(config, settings=replace(config.settings, reverse=True))
        updated = complete(service, qtbot, lambda: service.generate_preview(changed))
        assert not updated.result["reused"] and len(conversions) == 2
        assert updated.configuration.settings.reverse
        # Changing the caller's settings never mutates a queued, validated snapshot.
        changed.settings.reverse = False
        assert updated.configuration.settings.reverse

        workspace = service.session
        service.clear_source()
        qtbot.waitUntil(lambda: not any(workspace.iterdir()), timeout=8_000)
    assert not workspace.exists()
    assert published.exists()


def test_thumbnail_cache_is_on_demand_and_source_change_discards_it(tmp_path, qtbot, monkeypatch):
    original = make_video(tmp_path / "source.mkv", count=6)
    decoder_reads = []
    real_read = controller.VideoReader.read

    def counted(reader, index, **options):
        decoder_reads.append(index)
        return real_read(reader, index, **options)

    monkeypatch.setattr(controller.VideoReader, "read", counted)
    with MediaBackend(temp_dir=tmp_path) as service:
        source = open_source(service, qtbot, original)
        assert decoder_reads == []  # Indexing decodes timestamps, not preview pixels.
        for client_generation in (1, 2):
            with qtbot.waitSignal(service.events.thumbnailsReady, timeout=8_000) as signal:
                service.request_thumbnails(ThumbnailRequest(client_generation, (0, 1, 110), 30))
            generation, frames = signal.args
            assert generation == client_generation
            assert [frame.timestamp_ms for frame in frames] == [0, 1, 110]
            assert all(frame.image.height() == 30 for frame in frames)
        assert decoder_reads == [0, source.index.position(110)[0]]
        with qtbot.waitSignal(service.events.sourceInvalidated, timeout=8_000):
            with original.open("ab") as stream:
                stream.write(b"source changed")
        qtbot.waitUntil(lambda: not any(service.session.iterdir()), timeout=8_000)
        assert service.source is None and service.artifact is None


def test_latest_worker_replaces_queued_seek_requests():
    first_started = Event()
    release_first = Event()
    completed = Event()
    inspected = []
    observed = []

    def process(ticket, value):
        inspected.append(value)
        if value == "first":
            first_started.set()
            assert release_first.wait(5)
        if worker.latest(ticket):
            observed.append(value)
            completed.set()

    worker = LatestWorker("FilmSeekTest", process, logging.getLogger(__name__))
    try:
        worker.submit("first")
        assert first_started.wait(5)
        worker.submit("out of date")
        worker.submit("latest")
        release_first.set()
        assert completed.wait(5)
        assert inspected == ["first", "latest"] and observed == ["latest"]
    finally:
        release_first.set()
        worker.close()


def test_joined_worker_releases_qt_receiver(qapp):
    class Receiver(QObject):
        def __init__(self):
            super().__init__()
            self.done = Event()

        def handle(self, _ticket, _value):
            self.done.set()

    receiver = Receiver()
    reference = ref(receiver)
    worker = LatestWorker("ReleaseReceiverTest", receiver.handle, logging.getLogger(__name__))
    try:
        worker.submit(None)
        assert receiver.done.wait(5)
    finally:
        worker.close()

    assert not worker.thread.is_alive()
    del receiver
    assert reference() is None


def test_cancelled_controller_cleans_failed_work_and_closes_log(tmp_path, qtbot, monkeypatch):
    media = make_video(tmp_path / "source.mkv", count=3)
    logs = tmp_path / "log-test"
    work = tmp_path / "work"
    work.mkdir()
    started = Event()

    def losing_conversion(_source, _config, directory, token, _progress):
        (directory / "partial.gif").write_bytes(b"partial")
        started.set()
        assert token.event.wait(8)
        token.check()

    monkeypatch.setattr(controller, "convert", losing_conversion)
    with MediaBackend(temp_dir=work, log_path=logs / "media.log") as service:
        assert list(work.iterdir()) == [] and not logs.exists()
        with qtbot.waitSignal(service.events.failed, timeout=8_000):
            service.open_source(tmp_path / "missing.mkv")
        qtbot.waitUntil(lambda: not service.probing)
        assert (logs / "media.log").is_file()
        source = open_source(service, qtbot, media)
        output = tmp_path / "never-created.gif"
        config = OutputConfiguration(source.info.path, str(output), "GIF", FormatSettings(), 0, None)
        service.export(config)
        assert started.wait(5)
        with qtbot.waitSignal(service.events.failed, timeout=8_000):
            service.cancel()
        qtbot.waitUntil(lambda: not service.busy)
        assert not output.exists()
        assert not list(service.session.glob("job-*"))
        assert service.source is source and not service.source_token.event.is_set()
    assert not list(work.iterdir())
    (logs / "media.log").unlink()  # Windows exposes a leaked file handler here.
    logs.rmdir()
    assert not [worker for worker in threads() if worker.name.startswith("ImageToolbox")]


def test_export_race_gets_unique_names_and_cancel_drops_partial(tmp_path, monkeypatch):
    source = tmp_path / "source.mkv"
    artifact = tmp_path / "internal.png"
    source.write_bytes(b"source")
    artifact.write_bytes(b"verified bytes" * 200_000)
    requested = tmp_path / "animation.png"
    publish_new = paths.publish_new
    race = Event()

    def insert_competitor(partial, destination):
        if destination == requested and not race.is_set():
            requested.write_bytes(b"concurrent writer")
            race.set()
        publish_new(partial, destination)

    monkeypatch.setattr(paths, "publish_new", insert_competitor)
    saved = export_artifact(artifact, requested, source)
    assert saved.name == "animation_1.png"
    monkeypatch.undo()
    with ThreadPoolExecutor(max_workers=3) as pool:
        others = list(pool.map(lambda _: export_artifact(artifact, requested, source), range(3)))
    assert {path.name for path in others} == {"animation_2.png", "animation_3.png", "animation_4.png"}
    assert all(item.read_bytes() == artifact.read_bytes() for item in others)
    assert requested.read_bytes() == b"concurrent writer"
    assert not list(tmp_path.glob(".image-toolbox-*.partial"))

    cancel = Token()
    cancelled_path = tmp_path / "cancelled.png"

    def cancel_during_copy(_stage, done, _total):
        if done:
            cancel.cancel()

    with pytest.raises(Cancelled):
        export_artifact(artifact, cancelled_path, source, cancel, cancel_during_copy)
    assert not cancelled_path.exists()
    assert not list(tmp_path.glob(".image-toolbox-*.partial"))


def test_auto_numbering_keeps_a_maximum_length_name_publishable(tmp_path):
    source = tmp_path / "source.mkv"
    verified = tmp_path / "preview.webp"
    source.write_bytes(b"source")
    verified.write_bytes(b"verified")
    requested = tmp_path / ("x" * 250 + ".webp")
    requested.write_bytes(b"existing")
    saved = export_artifact(verified, requested, source)
    assert len(saved.name) == 255 and saved.name.endswith("_1.webp")
    assert saved.read_bytes() == b"verified" and requested.read_bytes() == b"existing"


def test_resize_lock_uses_display_aspect_and_gif_presets():
    info = MediaInfo(width=720, height=480, display_aspect=16 / 9)
    settings = FormatSettings(resolution="Custom")
    resized = settings.resize_custom(info, "width", 640)
    assert (resized.width, resized.height) == (640, 360)
    resized = resized.resize_custom(info, "height", 1080)
    assert (resized.width, resized.height) == (1920, 1080)
    unlocked = replace(resized, lock_aspect=False).resize_custom(info, "width", 640)
    assert (unlocked.width, unlocked.height) == (640, 1080)
    assert settings.with_gif_quality("Standard Quality").dithering == "Floyd-Steinberg"


def test_macos13_feature_gate(monkeypatch):
    monkeypatch.setattr(dependencies.sys, "platform", "darwin")
    monkeypatch.setattr(dependencies.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(dependencies.platform, "mac_ver", lambda: ("13.7", (), "arm64"))
    with pytest.raises(ProcessingFailure, match="macOS 14"):
        dependencies.platform_key()
    monkeypatch.setattr(dependencies.platform, "mac_ver", lambda: ("14.0", (), "arm64"))
    assert dependencies.platform_key() == "macos-arm64"
