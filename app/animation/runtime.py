"""Cancellation, subprocess ownership and SQLite lifetime for media work."""

from contextlib import contextmanager
import errno
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import threading
from time import monotonic

from app.core.errors import ConversionCancelled, ProcessingFailure
from .dependencies import NO_WINDOW, executable


class MediaError(ProcessingFailure):
    """A video feature could not be completed."""


class Cancelled(MediaError, ConversionCancelled):
    """The caller cancelled the active media operation."""


@contextmanager
def database(path):
    connection = sqlite3.connect(path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


class Token:
    def __init__(self, *, tool_dir=None, logger=None):
        self.event = threading.Event()
        self.tool_dir = tool_dir
        self.logger = logger or logging.getLogger(__name__)

    def cancel(self):
        self.event.set()

    def check(self):
        if self.event.is_set():
            raise Cancelled("動圖處理已取消。")

    def tool(self, name):
        return tool(name, self.tool_dir)


@contextmanager
def media_log(path=None):
    """Use a session-owned handler; close it before any test or caller removes its directory."""
    if path is None:
        yield logging.getLogger(__name__)
        return
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.Logger(__name__, level=logging.INFO)
    handler = RotatingFileHandler(path, maxBytes=4_000_000, backupCount=3, encoding="utf-8", delay=True)
    logger.addHandler(handler)
    try:
        yield logger
    finally:
        logger.removeHandler(handler)
        handler.close()


def tool(name, directory=None):
    try:
        return executable(name, directory)
    except ProcessingFailure as error:
        raise MediaError(str(error)) from error


def tool_result(process, errors, token):
    errors.seek(0, 2)
    errors.seek(max(0, errors.tell() - 16_384))
    stderr = errors.read().decode("utf-8", "replace")
    if stderr:
        token.logger.info("%s\n%s", process.args, stderr)
    if process.returncode:
        raise MediaError(f"媒體工具執行失敗：{stderr[-1800:] or process.returncode}")


def reap(process):
    if process.poll() is None:
        try:
            process.kill()
        except ProcessLookupError:
            pass
    process.wait()


def run(args, token=None):
    """Run a probe or a capability check without a shell or a visible window."""
    token = token or Token()
    token.check()
    with tempfile.TemporaryFile() as errors, tempfile.TemporaryFile() as output:
        process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=output,
                                   stderr=errors, creationflags=NO_WINDOW)
        try:
            while process.poll() is None:
                token.check()
                token.event.wait(.05)
            token.check()
            tool_result(process, errors, token)
            output.seek(0)
            return output.read()
        finally:
            reap(process)


def space_check(path, required=64 * 1024 * 1024):
    if shutil.disk_usage(path).free < required:
        raise MediaError("Insufficient temporary disk space. Free disk space or choose another output folder.")


def run_stream(args, frames, token, progress=None, total=0):
    """Stream through the bounded OS pipe and join its producer on every exit."""
    token.check()
    failure = []
    with tempfile.TemporaryDirectory(prefix="image-toolbox-media-pipe-") as temp, tempfile.TemporaryFile() as errors:
        progress_path = Path(temp) / "progress.txt"
        command = [args[0], "-progress", str(progress_path), "-nostats", *args[1:]]
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                   stderr=errors, creationflags=NO_WINDOW)

        def feed():
            try:
                for frame in frames:
                    token.check()
                    process.stdin.write(frame)
            except BaseException as error:
                failure.append(error)
            finally:
                try:
                    close_frames = getattr(frames, "close", None)
                    if close_frames is not None:
                        close_frames()
                except Exception as error:
                    failure.append(error)
                finally:
                    try:
                        process.stdin.close()
                    except OSError:
                        pass

        producer = threading.Thread(target=feed, name="ImageToolboxMediaPipe")
        try:
            producer.start()
            offset = 0
            partial = ""
            last_space_check = 0
            while process.poll() is None:
                token.check()
                if monotonic() - last_space_check > 1:
                    space_check(Path(args[-1]).parent, 16 * 1024 * 1024)
                    last_space_check = monotonic()
                if failure and not isinstance(failure[0], BrokenPipeError):
                    raise failure[0]
                if progress and progress_path.exists():
                    with progress_path.open(encoding="utf-8", errors="replace") as stream:
                        stream.seek(offset)
                        partial += stream.read(65536)
                        offset = stream.tell()
                    lines = partial.split("\n")
                    partial = lines.pop()
                    for line in lines:
                        if line.startswith("frame="):
                            progress(min(total, int(line[6:])), total)
                token.event.wait(.05)
            producer.join()
            token.check()
            tool_result(process, errors, token)
            if failure:
                raise failure[0]
            if progress:
                progress(total, total)
        finally:
            reap(process)
            if producer.ident is not None:
                producer.join()
            elif process.stdin is not None:
                process.stdin.close()


def error_message(error):
    if isinstance(error, MemoryError):
        return "處理影格時記憶體不足。"
    if isinstance(error, PermissionError):
        return "無法存取檔案，請確認權限和檔案是否正在使用。"
    if isinstance(error, OSError) and error.errno == errno.ENOSPC:
        return "儲存空間不足，未完成的輸出已清理。"
    return str(error) or type(error).__name__
