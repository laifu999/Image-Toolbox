"""Manage the optional, platform-specific FFmpeg tool pair."""

import argparse
from hashlib import file_digest
from importlib.metadata import PackageNotFoundError, version
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile

from app.core.errors import ProcessingFailure
from app.utils.paths import PROJECT_ROOT

WINDOWS_VERSION = "8.1.2"
WINDOWS_BUILD = f"ffmpeg-{WINDOWS_VERSION}-essentials_build"
WINDOWS_URL = f"https://github.com/GyanD/codexffmpeg/releases/download/{WINDOWS_VERSION}/{WINDOWS_BUILD}.zip"
WINDOWS_SHA256 = "db580001caa24ac104c8cb856cd113a87b0a443f7bdf47d8c12b1d740584a2ec"
TOOLS = ("ffmpeg", "ffprobe")
PYTHON_VERSIONS = {"av": "18.1.1", "numpy": "2.4.6"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def platform_key():
    machine = platform.machine().casefold()
    if sys.platform == "win32" and machine in {"amd64", "x86_64"}:
        return "windows-x64"
    if sys.platform == "darwin" and machine == "arm64":
        macos = platform.mac_ver()[0]
        if macos and int(macos.split(".")[0]) >= 14:
            return "macos-arm64"
        raise ProcessingFailure("動圖轉換需要 macOS 14 以上，原有圖片工具可繼續使用。")
    raise ProcessingFailure("動圖轉換需要 Windows x64 或原生 Apple Silicon macOS。")


def tool_directory():
    return PROJECT_ROOT / ".media-tools" / platform_key()


def executable_name(name):
    if name not in TOOLS:
        raise ValueError(f"Unknown media tool: {name}")
    return name + (".exe" if sys.platform == "win32" else "")


def executable(name, directory=None):
    folder = tool_directory() if directory is None else Path(directory)
    path = folder.resolve() / executable_name(name)
    if not path.is_file():
        raise ProcessingFailure(f"找不到 {name}。請先安裝 Image Toolbox 的動圖依賴。")
    return str(path)


def require_python_packages():
    platform_key()
    for package, expected in PYTHON_VERSIONS.items():
        try:
            installed = version(package)
        except PackageNotFoundError:
            installed = None
        if installed != expected:
            raise ProcessingFailure(f"動圖轉換需要 {package} {expected}。請安裝 requirements-animation.txt。")


def command_output(args):
    result = subprocess.run(args, capture_output=True, encoding="utf-8", errors="replace",
                            check=True, timeout=15, creationflags=NO_WINDOW)
    return result.stdout


def check_architecture(path, key):
    if key == "windows-x64":
        with open(path, "rb") as stream:
            if stream.read(2) == b"MZ":
                stream.seek(60)
                offset = stream.read(4)
                if len(offset) == 4:
                    stream.seek(struct.unpack("<I", offset)[0])
                    if stream.read(6) == b"PE\0\0\x64\x86":
                        return
        raise ProcessingFailure(f"媒體工具不是 Windows x64 PE：{path}")
    command_output(["/usr/bin/lipo", "-verify_arch", "arm64", path])


def verify_tools(directory=None):
    key = platform_key()
    versions = {}
    for name in TOOLS:
        path = executable(name, directory)
        check_architecture(path, key)
        text = command_output([path, "-version"])
        match = re.match(rf"{name} version (\d+\.\d+\.\d+)(?=[^\d.]|$)", text)
        if not match or (key == "windows-x64" and match[1] != WINDOWS_VERSION) or (
            key == "macos-arm64" and not match[1].startswith("8.1.")
        ):
            raise ProcessingFailure(f"無法使用此 {name} 版本：{text.splitlines()[:1]}")
        versions[name] = match[1]
    if len(set(versions.values())) != 1:
        raise ProcessingFailure("FFmpeg 與 FFprobe 必須使用相同版本。")
    ffmpeg = executable("ffmpeg", directory)
    encoders = command_output([ffmpeg, "-hide_banner", "-encoders"])
    filters = command_output([ffmpeg, "-hide_banner", "-filters"])
    if not re.search(r"\bgif\s", encoders) or not all(name in filters for name in ("palettegen", "paletteuse")):
        raise ProcessingFailure("FFmpeg 缺少 GIF 編碼器或必要的色盤濾鏡。")
    return versions


def verify_digest(path, expected):
    if not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
        raise ValueError("Expected a 64-character SHA-256 checksum.")
    with open(path, "rb") as stream:
        actual = file_digest(stream, "sha256").hexdigest()
    if actual != expected.lower():
        raise ProcessingFailure(f"SHA-256 不符：{path}")


def install_tools(*, archive=None, mac_pair=None):
    key = platform_key()
    target = tool_directory()
    if target.exists():
        return verify_tools(target)
    if key == "macos-arm64" and mac_pair is None:
        raise ProcessingFailure("請提供原生 ARM64 的 ffmpeg、ffprobe 與各自的 SHA-256。")

    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="install-", dir=target.parent) as temp:
        staging = Path(temp) / "tools"
        staging.mkdir()
        if key == "windows-x64":
            if archive is None:
                archive = Path(temp) / "ffmpeg.zip"
                with urlopen(WINDOWS_URL, timeout=60) as response, archive.open("wb") as stream:
                    shutil.copyfileobj(response, stream)
            verify_digest(archive, WINDOWS_SHA256)
            with ZipFile(archive) as bundle:
                for name in TOOLS:
                    filename = executable_name(name)
                    with bundle.open(f"{WINDOWS_BUILD}/bin/{filename}") as binary:
                        with (staging / filename).open("wb") as output:
                            shutil.copyfileobj(binary, output)
                with bundle.open(f"{WINDOWS_BUILD}/LICENSE") as license_text:
                    (staging / "LICENSE").write_bytes(license_text.read())
        else:
            for name, (binary, checksum) in zip(TOOLS, mac_pair):
                verify_digest(binary, checksum)
                path = staging / executable_name(name)
                shutil.copyfile(binary, path)
                path.chmod(0o755)

        versions = verify_tools(staging)
        try:
            staging.rename(target)
        except OSError:
            if target.is_dir():  # An independent installer published first.
                return verify_tools(target)
            raise
        return versions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--windows-archive", type=Path)
    parser.add_argument("--mac-ffmpeg", nargs=2, metavar=("PATH", "SHA256"))
    parser.add_argument("--mac-ffprobe", nargs=2, metavar=("PATH", "SHA256"))
    args = parser.parse_args()
    if bool(args.mac_ffmpeg) != bool(args.mac_ffprobe):
        parser.error("Supply both macOS tools and their checksums.")
    try:
        require_python_packages()
        pair = (args.mac_ffmpeg, args.mac_ffprobe) if args.mac_ffmpeg else None
        versions = install_tools(archive=args.windows_archive, mac_pair=pair) if args.install else verify_tools()
    except (OSError, ProcessingFailure, ValueError, subprocess.SubprocessError, KeyError) as error:
        print(error, file=sys.stderr)
        return 1
    for name, value in {**PYTHON_VERSIONS, **versions}.items():
        print(f"{name} {value}")
    print(tool_directory())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
