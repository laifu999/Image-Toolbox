from __future__ import annotations
from .runtime import database

from dataclasses import dataclass
from fractions import Fraction
import hashlib
import json
from math import ceil
from pathlib import Path
import os
import uuid
from PIL import Image

from .models import MediaInfo
from .runtime import MediaError, Token, run, space_check
from .dependencies import require_python_packages


def av_module():
    require_python_packages()
    # RGBA transport uses NumPy arrays without BLAS operations. Avoid keeping
    # OpenBLAS workers and scratch memory for the rest of a Windows GUI session.
    if os.name == "nt":
        os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    try:
        import av
        import numpy  # PyAV needs NumPy for the alpha-preserving RGBA frame path.
    except ImportError as error:
        raise MediaError("無法載入 PyAV 或 NumPy 原生函式庫。") from error
    return av


def file_identity(path):
    info = Path(path).stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def fingerprint(path, token=None):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        while block := stream.read(1024 * 1024):
            if token:
                token.check()
            digest.update(block)
    return digest.hexdigest()


class FrameIndex:
    """Presentation-order timestamps on disk; pixels and full index never live in RAM."""
    def __init__(self, path):
        self.path = str(path)
        self._count = None

    def rows(self):
        last = -1
        while True:
            with database(self.path) as db:
                rows = db.execute("SELECT i,pts,t,d FROM frames WHERE i>? ORDER BY i LIMIT 256",(last,)).fetchall()
            if not rows:
                return
            yield from rows
            last = rows[-1][0]

    def at(self, i):
        with database(self.path) as db:
            if self._count is None:self._count = db.execute("SELECT count(*) FROM frames").fetchone()[0]
            count = self._count
            return db.execute("SELECT i,pts,t,d FROM frames WHERE i=?", (min(count-1, max(0, i)),)).fetchone()

    def position(self, ms):
        with database(self.path) as db:
            return db.execute("SELECT i,pts,t,d FROM frames WHERE t<=? ORDER BY t DESC LIMIT 1", (float(ms) / 1000,)).fetchone() or self.at(0)


@dataclass
class Source:
    info: MediaInfo
    index: FrameIndex
    time_base: Fraction
    origin: int
    duration: Fraction
    signature: str
    stream_index: int = 0
    identity: tuple[int, ...] | None = None

    def check_unchanged(self):
        if self.identity is None:
            return
        try:
            unchanged = self.identity == file_identity(self.info.path)
        except OSError:
            unchanged = False
        if not unchanged:
            raise MediaError("The source video changed or is unavailable. Reopen it before continuing.")


def probe(path, directory, token=None, progress=lambda *a: None):
    token = token or Token()
    token.check()
    path = Path(path).resolve(strict=True)
    if not path.is_file():
        raise MediaError("請選取本機影片檔案。")
    initial_stat = file_identity(path)
    av = av_module()
    raw = json.loads(run([token.tool("ffprobe"), "-v", "error", "-protocol_whitelist", "file",
                          "-show_streams", "-show_format", "-of", "json", str(path)], token))
    video = next((s for s in raw.get("streams", []) if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    if video is None:
        raise MediaError("The file has no readable video track.")
    rotation = round(float(next((s.get("rotation", 0) for s in video.get("side_data_list", []) if "rotation" in s), video.get("tags", {}).get("rotate", 0)))) % 360
    if rotation not in (0, 90, 180, 270):
        raise MediaError("This version supports only 0°, 90°, 180° and 270° rotation metadata.")
    dbpath = Path(directory) / f"frames-{uuid.uuid4().hex}.sqlite"
    space_check(directory)
    timing_note = ""
    with database(dbpath) as db, av.open(str(path), options={"protocol_whitelist": "file"}) as container:
        stream = container.streams[int(video["index"])]
        tb = Fraction(stream.time_base)
        db.execute("CREATE TABLE frames(i INTEGER PRIMARY KEY,pts INTEGER,t REAL,d REAL)")
        origin = previous = None
        count = 0
        last_duration = None
        for frame in container.decode(stream):
            token.check()
            if frame.pts is None:
                raise MediaError("Video contains a frame without a presentation timestamp.")
            if origin is None:
                origin = frame.pts
            if previous is not None and frame.pts <= previous:
                raise MediaError("Non-increasing presentation timestamps cannot be preserved safely.")
            if previous is not None:
                db.execute("UPDATE frames SET d=? WHERE i=?", (float((frame.pts-previous)*tb), count-1))
            db.execute("INSERT INTO frames VALUES(?,?,?,?)", (count, frame.pts, float((frame.pts-origin)*tb), 0))
            previous = frame.pts
            last_duration = Fraction(frame.duration) * tb if frame.duration else None
            count += 1
            if count % 100 == 0:
                progress("Reading video", count, 0)
                space_check(directory)
        if not count:
            raise MediaError("No decodable video frames were found.")
        if not last_duration or last_duration <= 0:
            last_duration = tb * (stream.duration - (previous-origin)) if stream.duration and stream.duration > previous-origin else None
        if not last_duration:
            last_duration = 1 / Fraction(stream.average_rate or 25)
            timing_note = "Final frame duration estimated from stream rate (not present in source)."
        duration = (previous-origin)*tb + last_duration
        db.execute("UPDATE frames SET d=? WHERE i=?", (float(last_duration), count-1))
        db.execute("CREATE INDEX time_lookup ON frames(t)")
        minimum,maximum = db.execute("SELECT min(d),max(d) FROM frames").fetchone()
        rate = float(stream.average_rate) if stream.average_rate else count/float(duration)
    width, height = int(video["width"]), int(video["height"])
    sar = video.get("sample_aspect_ratio", "1:1")
    try:
        sn, sd = map(int, sar.split(":"))
        aspect = width / height * (sn/sd if sn and sd else 1)
    except (ValueError, ZeroDivisionError):
        aspect = width / height
    if rotation in (90, 270):
        width, height = height, width
        aspect = 1/aspect
    color = "/".join(str(video.get(k, "unknown")) for k in ("color_space", "color_transfer", "color_primaries", "color_range"))
    info = MediaInfo(str(Path(path).resolve()), width, height, rate, ceil(float(duration)*1000), count,
        Path(path).stat().st_size, False, raw.get("format", {}).get("format_name", ""), video.get("codec_name", ""),
        video.get("pix_fmt", ""), str(tb), rotation, aspect, color, maximum-minimum > float(tb)*1.01, timing_note)
    signature = fingerprint(path, token)
    if initial_stat != file_identity(path):
        raise MediaError("The source video changed while being indexed. Reopen it after writing has finished.")
    return Source(info, FrameIndex(dbpath), tb, origin, duration, signature, int(video["index"]), initial_stat)


def validate_color(source):
    pix = source.info.pixel_format
    try:
        high_depth = any(component.bits > 8 for component in av_module().VideoFormat(pix).components)
    except ValueError as error:
        raise MediaError(f"Unsupported source pixel format: {pix}") from error
    if high_depth or any(x in source.info.color_space for x in ("smpte2084", "arib-std-b67", "bt2020", "smpte431", "smpte432")):
        raise MediaError("HDR, wide-gamut or high-bit-depth input requires an explicit color conversion policy. No automatic SDR/8-bit conversion was performed.")


class VideoReader:
    def __init__(self, source):
        self.source = source
        self.container = av_module().open(source.info.path, options={"protocol_whitelist": "file"})
        try:
            self.stream = self.container.streams[source.stream_index]
        except BaseException:
            self.container.close()
            raise
        self.iterator = None
        self.last_pts = None
        self.last_image = None

    def close(self):
        try:
            if self.iterator is not None:
                self.iterator.close()
        finally:
            self.iterator = self.last_image = None
            self.container.close()

    def read(self, index, *, copy=True, token=None):
        if token is not None:
            token.check()
        row = self.source.index.at(index)
        target = row[1]
        if target == self.last_pts and self.last_image is not None:
            return self.last_image.copy() if copy else self.last_image
        # Decode sequentially when adjacent; seek only for discontinuities.
        if self.iterator is None or self.last_pts is None or target < self.last_pts or target-self.last_pts > 2/float(self.source.time_base):
            self.container.seek(target, stream=self.stream, backward=True, any_frame=False)
            self.iterator = self.container.decode(self.stream)
        for frame in self.iterator:
            if token is not None:
                token.check()
            if frame.pts == target:
                # VideoFrame.to_image() produces RGB and discards source alpha.
                # Request RGBA explicitly from libswscale before creating PIL.
                image = Image.fromarray(frame.to_ndarray(format="rgba"))
                if self.source.info.rotation:
                    image = image.rotate(self.source.info.rotation, expand=True)
                self.last_pts, self.last_image = target, image
                return image.copy() if copy else image
            if frame.pts is not None and frame.pts > target:
                break
        raise MediaError(f"Unable to decode presentation frame {index + 1}.")


def process_image(image, dimensions):
    return image if image.size == dimensions else image.resize(dimensions, Image.Resampling.LANCZOS)
