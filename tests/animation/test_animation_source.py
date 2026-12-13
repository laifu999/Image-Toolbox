from fractions import Fraction
import tempfile
from pathlib import Path

import av
import numpy as np
from PIL import Image, ImageDraw
import pytest

from app.animation.source import probe, VideoReader
from app.animation.runtime import MediaError, Token, Cancelled


def make_video(path, *, width=160, height=90, rate=Fraction(30), count=12, vfr=False, alpha=False,container_format="matroska"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with av.open(str(path), "w", format=container_format) as out:
        stream = out.add_stream("ffv1", rate=rate)
        stream.width, stream.height = width, height
        stream.pix_fmt = "bgra" if alpha else "bgr0"
        stream.time_base = Fraction(1, 60000)
        pts = 0
        for i in range(count):
            a = np.empty((height, width, 4), dtype=np.uint8)
            a[:,:,0] = np.arange(width, dtype=np.uint16)[None,:] * 255 // max(1,width-1)
            a[:,:,1] = i * 17 % 256
            a[:,:,2] = np.arange(height, dtype=np.uint16)[:,None] * 255 // max(1,height-1)
            a[:,:,3] = 255
            if alpha:
                if alpha=="binary":
                    a[:,:,3]=0
                    a[height//2:,i*10:(i+1)*10,3]=255
                else:
                    a[:height//3,:,3] = np.arange(width, dtype=np.uint16)[None,:] * 255 // max(1,width-1)
            image = Image.fromarray(a)
            draw = ImageDraw.Draw(image)
            draw.rectangle((i*7%width, height//2, min(width-1,i*7%width+12), min(height-1,height//2+12)), fill="white")
            draw.text((2,2), f"Frame {i:04}  {float(pts/60000):.3f}s", fill="white")
            if alpha=="binary":
                image.putalpha(image.getchannel("A").point(lambda value:255 if value>=128 else 0))
            frame = av.VideoFrame.from_ndarray(np.asarray(image),format="rgba")
            frame.pts, frame.time_base = pts, Fraction(1,60000)
            pts += round(60000 / rate) * (2 if vfr and i%3 == 1 else 1)
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    return path


@pytest.fixture
def real_source(tmp_path):
    source_path = make_video(tmp_path / "中文 日本語 path" / "test.mkv")
    return probe(source_path, tmp_path)


def test_real_probe_and_presentation_order(real_source):
    source = real_source
    assert source.info.total_frames == 12
    assert source.info.width == 160
    assert source.info.codec == "ffv1"
    reader = VideoReader(source)
    try:
        a = reader.read(0).tobytes()
        b = reader.read(1).tobytes()
        assert a != b
        assert reader.read(0).tobytes() == a
        assert reader.read(11).size == (160,90)
    finally:
        reader.close()


def test_vfr_index_and_invalid_file(tmp_path):
    path = make_video(tmp_path / "vfr.mkv", vfr=True)
    source = probe(path, tmp_path)
    assert source.info.variable_rate
    assert len({round(r[3],3) for r in source.index.rows()}) > 1
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    with pytest.raises(MediaError):
        probe(bad, tmp_path)


def test_cancel_before_probe(tmp_path):
    token = Token()
    token.cancel()
    with pytest.raises(Cancelled):
        probe(tmp_path / "missing.mp4", tmp_path, token)
