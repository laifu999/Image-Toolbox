"""Page-independent animation service with Qt signals for a future frontend."""

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import dataclass, replace
from fractions import Fraction
from math import isfinite
from pathlib import Path
import shutil
import tempfile
import threading
import time

from PIL import Image
from PySide6.QtCore import QFileSystemWatcher, QObject, Qt, Signal, Slot
from PySide6.QtGui import QImage

from .animation import read_frames
from .conversion import convert, export_artifact
from .models import FORMATS, OutputConfiguration
from .presentation import JobProgress
from .runtime import Cancelled, MediaError, Token, error_message, media_log, run
from .source import Source, VideoReader, file_identity, fingerprint, probe, validate_color
from .timing import Plan


@dataclass(frozen=True)
class ThumbnailRequest:
    source_generation: object
    times_ms: tuple[float, ...]
    target_height: int

    def __post_init__(self):
        times = tuple(self.times_ms)
        if len(times) > 256 or any(not isfinite(value) for value in times):
            raise ValueError("Thumbnail requests require at most 256 finite positions.")
        if type(self.target_height) is not int or not 1 <= self.target_height <= 1024:
            raise ValueError("Invalid thumbnail height.")
        object.__setattr__(self, "times_ms", times)


@dataclass(frozen=True)
class ThumbnailFrame:
    timestamp_ms: float
    image: QImage


@dataclass(frozen=True)
class ProgressUpdate:
    kind: str
    stage: str
    done: int
    total: int
    overall_percent: int
    stage_fraction: float | None
    elapsed_seconds: float
    remaining_seconds: float | None
    encoding_fps: float | None


@dataclass(frozen=True)
class Artifact:
    path: Path
    plan: Plan
    result: dict
    configuration: OutputConfiguration
    signature: str
    identity: tuple[int, ...]


class Events(QObject):
    sourceReady = Signal(object, object)
    sourceInvalidated = Signal(object, str)
    frameReady = Signal(object, object, object)
    frameLocated = Signal(object, int)
    thumbnailsReady = Signal(object, object)
    progress = Signal(str, object, object)
    telemetry = Signal(str, object, object, float)
    progressUpdated = Signal(object)
    completed = Signal(str, object)
    failed = Signal(str)
    previewFailed = Signal(str)
    busyChanged = Signal(bool)
    sourceBusyChanged = Signal(bool)


class LatestWorker:
    """One active request and one replaceable pending request."""

    def __init__(self, name, handler, logger):
        self.handler = handler
        self.logger = logger
        self.condition = threading.Condition()
        self.pending = None
        self.ticket = 0
        self.closed = False
        self.thread = None
        self.name = name

    def submit(self, value):
        with self.condition:
            if self.closed:
                return
            self.ticket += 1
            self.pending = (self.ticket, value)
            if self.thread is None:
                self.thread = threading.Thread(target=self.run, name=self.name)
                self.thread.start()
            self.condition.notify()

    def latest(self, ticket):
        with self.condition:
            return not self.closed and self.ticket == ticket

    def run(self):
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or self.pending is not None)
                if self.closed:
                    return
                (ticket, value), self.pending = self.pending, None
            try:
                self.handler(ticket, value)
            except Exception:
                self.logger.exception("Animation worker failed")

    def close(self):
        with self.condition:
            self.closed = True
            self.pending = None
            self.condition.notify()
        if self.thread is not None:
            self.thread.join()
        self.handler = None  # Release the controller's bound method after the worker is joined.


class FrameCache:
    def __init__(self, byte_limit):
        self.byte_limit = byte_limit
        self.clear()

    def clear(self):
        self.items = OrderedDict()
        self.size = 0

    def get(self, key, load):
        if key in self.items:
            self.items.move_to_end(key)
            return self.items[key]
        image = load()
        self.items[key] = image
        self.size += image.sizeInBytes()
        while self.size > self.byte_limit and len(self.items) > 1:
            _, old = self.items.popitem(last=False)
            self.size -= old.sizeInBytes()
        return image


def qimage(image):
    if image.mode != "RGBA":
        image = image.convert("RGBA")
    pixels = image.tobytes()
    return QImage(pixels, image.width, image.height, QImage.Format.Format_RGBA8888).copy()


def config_key(config):
    settings = config.to_dict()
    del settings["output_path"]
    return settings


class MediaBackend(QObject):
    """Own a single video session. Call close() from the owning Qt thread."""

    _watchRequested = Signal(object, object)

    def __init__(self, *, tool_dir=None, temp_dir=None, log_path=None):
        super().__init__()
        self.events = Events(self)
        self.watcher = None
        self._watchRequested.connect(self._watch, Qt.ConnectionType.QueuedConnection)
        self.tool_dir = tool_dir
        self.temp_dir = temp_dir
        self.log_path = log_path
        self.resources = ExitStack()
        self.lock = threading.RLock()
        self.generation = 0
        self.source = self.artifact = None
        self.source_token = self.job_token = None
        self.busy = self.probing = self.closed = False
        self.session = None
        self.shutdown_done = threading.Event()
        self.shutdown_error = None

    def __enter__(self):
        return self

    def __exit__(self, *exception):
        self.close()

    def _activate(self):
        if self.closed:
            raise MediaError("動圖服務已關閉。")
        if self.session is not None:
            return
        with ExitStack() as setup:
            session = setup.enter_context(tempfile.TemporaryDirectory(prefix="image-toolbox-animation-",
                                                                      dir=self.temp_dir))
            self.logger = setup.enter_context(media_log(self.log_path))
            self.probes = LatestWorker("ImageToolboxVideoProbe", self._probe, self.logger)
            self.frames = LatestWorker("ImageToolboxVideoPreview", self._read_frame, self.logger)
            self.thumbnails = LatestWorker("ImageToolboxVideoThumbnails", self._read_thumbnails, self.logger)
            self.jobs = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ImageToolboxAnimationJob")
            self.originals = FrameCache(64 * 1024 * 1024)
            self.small_frames = FrameCache(24 * 1024 * 1024)
            self.retired = set()
            self.reader = self.thumb_reader = self.output_reader = None
            self.reader_source = self.thumb_source = self.export_source = None
            self.output_artifact = self.reading_artifact = self.export_artifact = None
            self.previous_measurement = None
            self.watcher = QFileSystemWatcher(self)
            self.watcher.fileChanged.connect(self._source_modified)
            self.session = Path(session)
            self.resources = setup.pop_all()

    def _token(self):
        return Token(tool_dir=self.tool_dir, logger=self.logger)

    def _emit_progress(self, kind, tracker, stage, done, total, *, complete=False):
        measured_at = time.monotonic()
        overall, fraction, elapsed, remaining, speed = tracker.update(stage, done, total, measured_at)
        if complete:
            overall, fraction, remaining = 100, 1.0, 0.0
        self.events.progress.emit(stage, done, total)
        self.events.telemetry.emit(stage, done, total, measured_at)
        self.events.progressUpdated.emit(ProgressUpdate(kind, stage, done, total, overall, fraction,
                                                        elapsed, remaining, speed))

    def open_source(self, path):
        with self.lock:
            if self.busy:
                raise MediaError("請先完成或取消目前的動圖轉換。")
            self._activate()
            self.clear_source()
            self.source_token = self._token()
            self.probing = True
            self.events.sourceBusyChanged.emit(True)
            self.probes.submit((self.generation, path, self.source_token))
            return self.generation

    def _probe(self, ticket, request):
        generation, path, token = request
        directory = None
        source = None
        tracker = JobProgress(stages=("Reading video",))

        def progress(stage, done, total):
            with self.lock:
                if generation == self.generation and self.probes.latest(ticket):
                    self._emit_progress("source", tracker, stage, done, total)

        try:
            token.check()
            directory = Path(tempfile.mkdtemp(prefix="source-", dir=self.session))
            progress("Reading video", 0, 0)
            if path is None:
                # The tutorial uses a real encoded file and the same decoder
                # and timeline as user videos.
                path = directory / "示範影片.mp4"
                run([token.tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                     "testsrc2=size=384x216:rate=24", "-t", "4", "-c:v", "mpeg4", str(path)], token)
            source = probe(path, directory, token, progress)
            validate_color(source)
            token.check()
            with self.lock:
                if generation == self.generation:
                    self.source = source
                    self._watchRequested.emit(generation, source)
                    self.events.sourceReady.emit(generation, source)
        except Cancelled as error:
            with self.lock:
                if generation == self.generation:
                    self.events.failed.emit(error_message(error))
        except Exception as error:
            self.logger.exception("Video probing failed")
            with self.lock:
                if generation == self.generation:
                    self.events.failed.emit(error_message(error))
        finally:
            with self.lock:
                if directory is not None and (source is None or self.source is not source):
                    self.retired.add(directory)
                self._collect_retired()
                if generation == self.generation:
                    self.probing = False
                    self.events.sourceBusyChanged.emit(False)

    def clear_source(self):
        with self.lock:
            if self.session is None or self.closed:
                return
            self.generation += 1
            if self.source_token is not None:
                self.source_token.cancel()
            if self.job_token is not None:
                self.job_token.cancel()
            if self.artifact is not None:
                self.retired.add(self.artifact.path.parent)
            if self.source is not None:
                self.retired.add(Path(self.source.index.path).parent)
            self.source = self.artifact = None
            self._watchRequested.emit(self.generation, None)
            self.previous_measurement = None
            if self.frames.thread is not None:
                self.frames.submit(None)
            if self.thumbnails.thread is not None:
                self.thumbnails.submit(None)
            if self.probing:
                self.probing = False
                self.events.sourceBusyChanged.emit(False)
            self._collect_retired()

    def _collect_retired(self):
        """Run under the state lock; readers and jobs retain their current workspaces."""
        protected = {
            Path(source.index.path).parent
            for source in (self.source, self.reader_source, self.thumb_source, self.export_source)
            if source is not None
        }
        protected.update(
            artifact.path.parent
            for artifact in (self.artifact, self.output_artifact, self.reading_artifact, self.export_artifact)
            if artifact is not None
        )
        for directory in self.retired - protected:
            try:
                shutil.rmtree(directory)
            except FileNotFoundError:
                pass
            except OSError:
                continue  # Retried when workers exit and by TemporaryDirectory on close.
            self.retired.remove(directory)

    @Slot(object, object)
    def _watch(self, generation, source):
        with self.lock:
            if self.closed or generation != self.generation:
                return
            paths = self.watcher.files()
            if paths:
                self.watcher.removePaths(paths)
            if source is not None:
                self.watcher.addPath(source.info.path)
                self._check_source(source, generation)

    @Slot(str)
    def _source_modified(self, path):
        with self.lock:
            if self.source is not None and self.source.info.path == path:
                self._check_source(self.source, self.generation)

    def _check_source(self, source, generation):
        try:
            source.check_unchanged()
        except MediaError as error:
            with self.lock:
                if self.generation == generation and self.source is source:
                    self.clear_source()
                    self.events.sourceInvalidated.emit(generation, str(error))
            return False
        return True

    def request_frame(self, position, generation, valid_preview=True, frame_index=None):
        if not isfinite(position):
            raise ValueError("Preview time must be finite.")
        with self.lock:
            if not self.closed and self.source is not None:
                artifact = self.artifact if valid_preview else None
                self.frames.submit((self.source, self.generation, self.source_token, generation,
                                    position, artifact, frame_index))

    def _drop_output(self):
        if self.output_reader is not None:
            self.output_reader.close()
        self.output_reader = self.output_artifact = self.output_image = self.output_qimage = None

    def _set_reader(self, source):
        if self.reader_source is not source:
            if self.reader is not None:
                self.reader.close()
            self.reader = self.reader_source = None
            self.originals.clear()
            self._drop_output()
            if source is not None:
                self.reader = VideoReader(source)
                self.reader_source = source

    def _read_frame(self, ticket, request):
        if request is None:
            with self.lock:
                self._set_reader(None)
                self._collect_retired()
            return
        source, generation, token, client_generation, position, requested_artifact, frame_index = request
        try:
            if not self._check_source(source, generation):
                return
            with self.lock:
                if generation != self.generation or not self.frames.latest(ticket):
                    return
                self._set_reader(source)
                self.reading_artifact = requested_artifact if requested_artifact is self.artifact else None
                artifact = self.reading_artifact
                if artifact is None:
                    self._drop_output()
            row = source.index.position(position) if frame_index is None else source.index.at(frame_index)
            if frame_index is not None:
                position = (row[1] - source.origin) * source.time_base * 1000
            image = self.originals.get(row[0], lambda: qimage(self.reader.read(row[0], copy=False, token=token)))
            output = None
            if artifact is not None:
                try:
                    output = self._preview_output(artifact, source, position, token, ticket)
                except Cancelled:
                    raise
                except Exception as error:
                    self.logger.exception("Output preview failed")
                    with self.lock:
                        if generation == self.generation and self.frames.latest(ticket):
                            self.events.previewFailed.emit(error_message(error))
            with self.lock:
                if generation == self.generation and self.frames.latest(ticket):
                    self.events.frameReady.emit(client_generation, image, output)
                    self.events.frameLocated.emit(client_generation, row[0])
        except Cancelled:
            pass
        except Exception as error:
            self.logger.exception("Source preview failed")
            with self.lock:
                if generation == self.generation and self.frames.latest(ticket):
                    self.events.previewFailed.emit(error_message(error))
        finally:
            with self.lock:
                self.reading_artifact = None
                self._collect_retired()

    def _preview_output(self, artifact, source, position, token, ticket):
        config = artifact.configuration
        end = config.end_ms if config.end_ms is not None else source.info.duration_ms
        if not config.start_ms <= position <= end:
            return None
        duration = Fraction(str(artifact.result["duration"]))
        offset = Fraction(position - config.start_ms) / 1000 / Fraction(str(config.settings.playback_speed))
        if config.settings.reverse:
            offset = duration - offset
        offset = max(Fraction(0), min(duration - Fraction(1, 1_000_000_000), offset))
        if self.output_artifact is not artifact or offset < self.output_time:
            with self.lock:
                self._drop_output()
                self.output_reader = read_frames(artifact.path)
                self.output_artifact = artifact
                self.output_time = Fraction(0)
        while self.output_image is None or offset >= self.output_time + self.output_delay:
            token.check()
            if not self.frames.latest(ticket):
                return None
            item = next(self.output_reader, None)
            if item is None:
                break
            if self.output_image is not None:
                self.output_time += self.output_delay
            self.output_image, self.output_delay = item
            self.output_qimage = None
        if self.output_qimage is None and self.output_image is not None:
            self.output_qimage = qimage(self.output_image)
        return self.output_qimage

    def request_thumbnails(self, request: ThumbnailRequest):
        with self.lock:
            if not self.closed and self.source is not None:
                self.thumbnails.submit((self.source, self.generation, self.source_token, request))

    def _set_thumb_reader(self, source):
        if self.thumb_source is not source:
            if self.thumb_reader is not None:
                self.thumb_reader.close()
            self.thumb_reader = self.thumb_source = None
            self.small_frames.clear()
            if source is not None:
                self.thumb_reader = VideoReader(source)
                self.thumb_source = source

    def _read_thumbnails(self, ticket, request):
        if request is None:
            with self.lock:
                self._set_thumb_reader(None)
                self._collect_retired()
            return
        source, generation, token, request = request
        try:
            if not self._check_source(source, generation):
                return
            with self.lock:
                if generation != self.generation or not self.thumbnails.latest(ticket):
                    return
                self._set_thumb_reader(source)
            height = request.target_height
            width = max(1, round(height * source.info.width / source.info.height))

            def load(index):
                with self.thumb_reader.read(index, token=token) as decoded:
                    decoded.thumbnail((width, height), Image.Resampling.LANCZOS)
                    return qimage(decoded)

            frames = []
            for timestamp in request.times_ms:
                token.check()
                if not self.thumbnails.latest(ticket):
                    return
                index = source.index.position(timestamp)[0]
                image = self.small_frames.get((index, height), lambda: load(index))
                frames.append(ThumbnailFrame(timestamp, image))
            with self.lock:
                if generation == self.generation and self.thumbnails.latest(ticket):
                    self.events.thumbnailsReady.emit(request.source_generation, frames)
        except Cancelled:
            pass
        except Exception as error:
            self.logger.exception("Thumbnail decoding failed")
            with self.lock:
                if generation == self.generation and self.thumbnails.latest(ticket):
                    self.events.previewFailed.emit(error_message(error))
        finally:
            with self.lock:
                self._collect_retired()

    def generate_preview(self, configuration):
        self._start("preview", configuration)

    def export(self, configuration):
        self._start("export", configuration)

    def _start(self, kind, configuration):
        with self.lock:
            if self.closed or self.source is None or Path(configuration.source_path).resolve() != Path(self.source.info.path):
                raise MediaError("請先開啟影片並等候索引完成。")
            if self.busy:
                raise MediaError("已有動圖工作進行中。")
            if configuration.output_format not in FORMATS:
                raise MediaError("不支援此動圖輸出格式。")
            if kind == "export" and (not configuration.output_path or
                                     Path(configuration.output_path).suffix.lower() != FORMATS[configuration.output_format]):
                raise MediaError("輸出副檔名必須與所選動圖格式相符。")
            configuration = deepcopy(configuration)
            self.busy = True
            self.job_token = self._token()
            self.export_source = self.source
            self.export_artifact = self.artifact
            self.events.busyChanged.emit(True)
            self.jobs.submit(self._encode, kind, configuration, self.source, self.generation,
                             self.job_token, self.artifact)

    def _encode(self, kind, config, source, generation, token, cached):
        started = time.monotonic()
        tracker = None
        directory = None
        key = config_key(config), source.signature, kind
        last_stage = None
        last_total = 0

        def progress(stage, done, total):
            nonlocal last_stage, last_total
            last_stage, last_total = stage, total
            with self.lock:
                if generation == self.generation:
                    self._emit_progress(kind, tracker, stage, done, total)

        try:
            token.check()
            source.check_unchanged()
            reuse = cached is not None and config_key(cached.configuration) == key[0]
            if reuse:
                try:
                    reuse = file_identity(cached.path) == cached.identity
                except FileNotFoundError:
                    reuse = False
            if reuse:
                reuse = fingerprint(source.info.path, token) == cached.signature
            stages = list(JobProgress.ORDER[:-1])
            if config.output_format != "GIF" or config.settings.palette != "Global Palette":
                stages.remove("Generating palette")
            if kind == "export":
                stages.append("Saving file")
            if reuse:
                stages = ["Saving file"] if kind == "export" else ["Validating output"]
            history = None
            if self.previous_measurement and self.previous_measurement[0] == (key, reuse):
                history = self.previous_measurement[1]
            tracker = JobProgress(stages, history)
            tracker.started = started
            if reuse:
                artifact = cached
            else:
                directory = Path(tempfile.mkdtemp(prefix="job-", dir=self.session))
                path, plan, result = convert(source, config, directory, token, progress)
                artifact = Artifact(path, plan, result, config, source.signature, file_identity(path))
            token.check()
            published = None
            if kind == "export":
                published = export_artifact(artifact.path, config.output_path, source.info.path,
                                            token, progress, source_check=source.check_unchanged)
            with self.lock:
                if generation == self.generation:
                    result = dict(artifact.result, elapsed_seconds=time.monotonic() - started, reused=reuse)
                    result.pop("export_path", None)
                    if published is not None:
                        result["export_path"] = str(published)
                    finished = replace(artifact, result=result, configuration=config)
                    if self.artifact is not None and self.artifact.path != finished.path:
                        self.retired.add(self.artifact.path.parent)
                    self.artifact = finished
                    durations = dict(tracker.durations)
                    if tracker.stage is not None:
                        durations[tracker.stage] = time.monotonic() - tracker.stage_started
                    self.previous_measurement = (key, reuse), durations
                    self._emit_progress(kind, tracker, last_stage or stages[-1],
                                        last_total or 1, last_total or 1, complete=True)
                    self.events.completed.emit(kind, replace(finished, result=deepcopy(result),
                                                             configuration=deepcopy(config)))
        except Cancelled as error:
            with self.lock:
                if generation == self.generation:
                    self.events.failed.emit(error_message(error))
        except Exception as error:
            self.logger.exception("Animation conversion failed")
            if self._check_source(source, generation):
                with self.lock:
                    if generation == self.generation:
                        self.events.failed.emit(error_message(error))
        finally:
            with self.lock:
                self.export_source = self.export_artifact = None
                if directory is not None and (self.artifact is None or self.artifact.path.parent != directory):
                    self.retired.add(directory)
                self._collect_retired()
                self.job_token = None
                self.busy = False
                self.events.busyChanged.emit(False)

    def cancel(self):
        with self.lock:
            if self.job_token is not None:
                self.job_token.cancel()
            if self.probing and self.source_token is not None:
                self.source_token.cancel()

    def _begin_close(self):
        with self.lock:
            if self.closed:
                return False
            self.cancel()
            if self.source_token is not None:
                self.source_token.cancel()
            self.closed = True
            self.generation += 1
            if self.watcher is not None and (paths := self.watcher.files()):
                self.watcher.removePaths(paths)
            return True

    def close_async(self):
        """Cancel from the owning thread, then let native calls drain off the GUI thread."""
        if self._begin_close():
            if self.session is None:
                self.shutdown_done.set()
            else:
                threading.Thread(target=self._finish_close, name="ImageToolboxVideoShutdown").start()

    def close(self):
        if self._begin_close():
            self._finish_close()
        else:
            self.shutdown_done.wait()
        if self.shutdown_error is not None:
            raise self.shutdown_error

    def _finish_close(self):
        try:
            self._release_workers()
        except Exception as error:
            self.shutdown_error = error
        finally:
            self.shutdown_done.set()

    def _release_workers(self):
        if self.session is None:
            return
        try:
            self.probes.close()
            self.frames.close()
            self.thumbnails.close()
            self.jobs.shutdown(wait=True, cancel_futures=True)
            with ExitStack() as readers:
                readers.callback(self._set_thumb_reader, None)
                readers.callback(self._drop_output)
                readers.callback(self._set_reader, None)
        finally:
            self.artifact = self.source = None
            self.source_token = self.job_token = None
            self.probing = self.busy = False
            self.resources.close()
