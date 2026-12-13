"""Coordinate a single GUI instance with a user-scoped local pipe."""

from dataclasses import asdict
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import sys
from time import monotonic, sleep

from PySide6.QtCore import QObject, QLockFile, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from app.integration.launch import LaunchRequest

MAX_MESSAGE = 1024 * 1024


def private_socket_directory(root, uid):
    directory = root / f"image-toolbox-{uid}"
    directory.mkdir(mode=0o700, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or stat.S_IMODE(info.st_mode) != 0o700:
        raise OSError("無法安全使用本機視窗轉送資料夾。")
    return directory


class SingleInstance(QObject):
    received = Signal(object)

    def __init__(self, directory, identity):
        super().__init__()
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        scope = f"{directory.resolve()}|{identity}"
        if sys.platform == "win32":
            scope = scope.casefold()
        key = sha256(scope.encode()).hexdigest()[:28]
        self.name = f"ImageToolbox-{key}"
        self.endpoint = self.name
        if sys.platform == "darwin":
            # macOS ignores Unix socket file permission flags. Protect it with
            # a short, private directory rather than putting it in long TMPDIR paths.
            directory_path = private_socket_directory(Path("/tmp"), os.getuid())
            self.endpoint = str(directory_path / f"{key}.sock")
        self.lock = QLockFile(str(directory / f"{self.name}.lock"))
        self.lock.setStaleLockTime(0)
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self.accept_connections)
        self.owns_lock = False

    def start_or_forward(self, request, timeout=9):
        message = json.dumps(asdict(request), ensure_ascii=False).encode("utf-8") + b"\n"
        if len(message) > MAX_MESSAGE:
            raise ValueError("匯入的路徑總長度過大，請分批匯入。")
        end = monotonic() + timeout
        while monotonic() < end:
            if self.lock.tryLock(0):
                self.owns_lock = True
                QLocalServer.removeServer(self.endpoint)
                if not self.server.listen(self.endpoint):
                    self.close()
                    raise OSError("無法啟動本機視窗轉送服務。")
                return True
            socket = QLocalSocket()
            socket.connectToServer(self.endpoint)
            if socket.waitForConnected(200):
                try:
                    if socket.write(message) != len(message):
                        raise OSError("無法送出檔案清單。")
                    socket.flush()
                    response = bytearray(socket.readAll())
                    while len(response) < 2 and monotonic() < end:
                        socket.waitForReadyRead(max(1, min(250, round((end - monotonic()) * 1000))))
                        response.extend(socket.readAll())
                        if socket.state() == QLocalSocket.LocalSocketState.UnconnectedState:
                            break
                    if response == b"OK":
                        return False
                    # An acknowledged or uncertain write is never replayed.
                    raise OSError("既有視窗未確認接收，請檢查該視窗後再試。")
                finally:
                    socket.abort()
            socket.abort()
            sleep(0.05)
        raise OSError("無法連線至既有的 Image Toolbox 視窗。")

    def accept_connections(self):
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            socket.setReadBufferSize(MAX_MESSAGE + 1)
            buffer = bytearray()
            socket.readyRead.connect(lambda s=socket, b=buffer: self.read_message(s, b))
            socket.disconnected.connect(socket.deleteLater)
            timer = QTimer(socket)
            timer.setSingleShot(True)
            timer.timeout.connect(socket.abort)
            timer.start(10000)
            self.read_message(socket, buffer)

    def read_message(self, socket, buffer):
        if socket.property("handled"):
            return
        buffer.extend(socket.readAll())
        if len(buffer) <= MAX_MESSAGE and b"\n" not in buffer:
            return
        socket.setProperty("handled", True)
        try:
            if len(buffer) > MAX_MESSAGE or not buffer.endswith(b"\n"):
                raise ValueError()
            launch = LaunchRequest.from_message(json.loads(buffer))
        except (ValueError, TypeError, KeyError):
            socket.write(b"ERR")
        else:
            self.received.emit(launch)
            socket.write(b"OK")
        socket.flush()
        socket.disconnectFromServer()

    def close(self):
        if self.owns_lock:
            self.server.close()
            self.lock.unlock()
            self.owns_lock = False
