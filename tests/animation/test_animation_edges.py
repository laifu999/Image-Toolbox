from fractions import Fraction
from pathlib import Path
from dataclasses import replace
import hashlib
import threading
import time
import av
import pytest
import psutil
from PIL import Image
from app.animation.models import FormatSettings,OutputConfiguration
from app.animation.source import probe,VideoReader,fingerprint
from app.animation.conversion import convert
from app.animation.runtime import MediaError,Token,Cancelled,run,tool
from test_animation_source import make_video


def test_real_rotation_sar_and_non_keyframe_trim(tmp_path):
    base=make_video(tmp_path/"base.mkv",count=18)
    mp4=tmp_path/"interframe.mp4"
    run([tool("ffmpeg"),"-v","error","-y","-i",str(base),"-c:v","libx264rgb","-crf","0","-g","120",str(mp4)])
    rotated=tmp_path/"rotated.mp4"
    run([tool("ffmpeg"),"-v","error","-y","-display_rotation:v:0","90","-i",str(mp4),"-c","copy",str(rotated)])
    source_dir=tmp_path/"index"
    source_dir.mkdir()
    source=probe(rotated,source_dir)
    assert source.info.rotation==90
    assert (source.info.width,source.info.height)==(90,160)
    reader=VideoReader(source)
    try:
        actual=reader.read(0).tobytes()
        ffmpeg=run([tool("ffmpeg"),"-v","error","-i",str(rotated),"-frames:v","1","-f","rawvideo","-pix_fmt","rgba","-"])
        assert actual==ffmpeg
    finally:
        reader.close()
    output=tmp_path/"output"
    output.mkdir()
    _,plan,result=convert(source,OutputConfiguration(source.info.path,"unused","APNG",FormatSettings(),51,312),output)
    rows=list(plan.rows())
    assert rows[0][1]==1 and rows[-1][1]==9
    assert result["duration"]==.261
    assert result["frames"]==9


@pytest.mark.parametrize("format",["GIF","APNG","WebP"])
def test_requested_higher_fps_keeps_duplicate_frames(tmp_path,format):
    source=probe(make_video(tmp_path/"base.mkv",count=4),tmp_path)
    output=tmp_path/"output"
    output.mkdir()
    s=FormatSettings(fps="60 FPS")
    _,plan,result=convert(source,OutputConfiguration(source.info.path,"unused",format,s,0,None),output)
    assert result["frames"]==8
    indices=[r[1] for r in plan.rows()]
    assert len(set(indices))==4


def test_missing_encoder_and_actual_process_cancellation(tmp_path,monkeypatch):
    token=Token()
    existing={p.pid for p in psutil.Process().children(recursive=True)}
    timer=threading.Timer(.2,token.cancel)
    timer.start()
    try:
        with pytest.raises(Cancelled):
            run([tool("ffmpeg"),"-v","error","-re","-f","lavfi","-i","testsrc2=size=160x90:rate=30","-t","30","-f","null","-"],token)
    finally:
        timer.cancel()
    assert {p.pid for p in psutil.Process().children(recursive=True)}<=existing
    with pytest.raises(MediaError):
        run([tool("ffmpeg"),"-v","error","-f","lavfi","-i","color=size=16x16","-frames:v","1","-c:v","encoder_does_not_exist",str(tmp_path/"out.gif")])


def test_disk_full_source_changed_and_binary_alpha_limits(tmp_path,monkeypatch):
    source=probe(make_video(tmp_path/"source.mkv",alpha=True,count=2),tmp_path)
    output=tmp_path/"output"
    output.mkdir()
    with pytest.raises(MediaError,match="partial transparency"):
        convert(source,OutputConfiguration(source.info.path,"unused","GIF",FormatSettings(),0,None),output)
    changed=tmp_path/"changed"
    changed.mkdir()
    with open(source.info.path,"ab") as f:
        f.write(b"changed")
    with pytest.raises(MediaError,match="source video changed"):
        convert(source,OutputConfiguration(source.info.path,"unused","APNG",FormatSettings(),0,None),changed)


def test_sar_preservation_and_explicit_webp_limit(tmp_path):
    source=probe(make_video(tmp_path/"source.mkv",count=2),tmp_path)
    source.info=replace(source.info,display_aspect=source.info.width/source.info.height*Fraction(4,3))
    output=tmp_path/"apng"
    output.mkdir()
    path,_,_=convert(source,OutputConfiguration(source.info.path,"unused","APNG",FormatSettings(),0,None),output)
    with Image.open(path) as image:
        assert image.info["aspect"]==(3,4)
    output=tmp_path/"webp"
    output.mkdir()
    with pytest.raises(MediaError,match="non-square"):
        convert(source,OutputConfiguration(source.info.path,"unused","WebP",FormatSettings(),0,None),output)


def test_disk_space_and_locked_destination_cleanup(tmp_path,monkeypatch):
    from app.animation import runtime,conversion
    from app.core import paths
    from collections import namedtuple
    Usage=namedtuple("Usage","total used free")
    monkeypatch.setattr(runtime.shutil,"disk_usage",lambda path:Usage(100,99,1))
    with pytest.raises(MediaError,match="disk space"):
        runtime.space_check(tmp_path)
    monkeypatch.undo()
    source=tmp_path/"source.mp4"
    source.write_bytes(b"source")
    artifact=tmp_path/"artifact.png"
    artifact.write_bytes(b"new")
    destination=tmp_path/"destination.png"
    destination.write_bytes(b"old")
    def denied(*args):
        raise PermissionError("in use")
    monkeypatch.setattr(paths, "publish_new", denied)
    with pytest.raises(PermissionError):
        conversion.export_artifact(artifact,destination,source)
    assert destination.read_bytes()==b"old"
    assert not list(tmp_path.glob("*.partial"))


def test_binary_gif_alpha_does_not_leave_previous_frame_trails(tmp_path):
    from app.animation.animation import read_frames
    source=probe(make_video(tmp_path/"binary-alpha.mkv",alpha="binary",count=4),tmp_path)
    output=tmp_path/"output"
    output.mkdir()
    path,_,_=convert(source,OutputConfiguration(source.info.path,"unused","GIF",FormatSettings(),0,None),output)
    reader=VideoReader(source)
    try:
        for i,(image,_) in enumerate(read_frames(path)):
            assert image.getchannel("A").tobytes()==reader.read(i).getchannel("A").tobytes()
    finally:
        reader.close()


def test_long_unicode_name_and_no_video_track(tmp_path):
    folder=tmp_path/("nested-"+"x"*70)
    folder.mkdir()
    path=make_video(folder/("中文 日本語 "+"a"*175+".mkv"),count=2)
    source=probe(path,folder)
    assert source.info.total_frames==2
    assert len(str(path))>260
    audio=tmp_path/"audio-only.mp4"
    run([tool("ffmpeg"),"-v","error","-y","-f","lavfi","-i","sine=duration=0.1","-c:a","aac",str(audio)])
    with pytest.raises(MediaError,match="no readable video"):
        probe(audio,tmp_path)


def test_submillisecond_frames_step_in_true_order(qapp,tmp_path):
    from app.animation.timeline_state import TimelineState
    source=probe(make_video(tmp_path/"sub-ms.nut",rate=Fraction(3000),count=6,container_format="nut"),tmp_path)
    state=TimelineState()
    state.set_source(source.info.duration_ms,source.info.fps,source.info.total_frames)
    state.frame_index=source.index
    assert source.index.position(0)[0]==0
    for i in range(1,6):
        state.step(1)
        assert state.frame_override==i
    for i in range(4,-1,-1):
        state.step(-1)
        assert state.frame_override==i
    output=tmp_path/"output"
    output.mkdir()
    _,_,result=convert(source,OutputConfiguration(source.info.path,"unused","APNG",FormatSettings(),0,None),output)
    assert result["frames"]==6
