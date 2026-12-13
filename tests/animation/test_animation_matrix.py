from dataclasses import replace
from fractions import Fraction
from pathlib import Path
import hashlib
import io
import struct
import pytest
from PIL import Image
from app.animation.models import FormatSettings, OutputConfiguration
from app.animation.source import probe, VideoReader, validate_color
from app.animation.conversion import convert
from app.animation.animation import read_frames
from app.animation.timing import make_plan
from app.animation.runtime import MediaError, Token, run, tool, Cancelled
from test_animation_source import make_video


def setup_source(tmp_path,**kwargs):
    folder=tmp_path/"source"
    folder.mkdir()
    return probe(make_video(folder/"test.mkv",**kwargs),folder)


@pytest.mark.parametrize("rate",[Fraction(24),Fraction(30000,1001),Fraction(30),Fraction(60000,1001),Fraction(60)])
@pytest.mark.parametrize("format",["GIF","APNG","WebP"])
def test_rates_original_preserves_every_frame(tmp_path,rate,format):
    source=setup_source(tmp_path,rate=rate,count=24)
    folder=tmp_path/"output"
    folder.mkdir()
    config=OutputConfiguration(source.info.path,"unused",format,FormatSettings(),0,None)
    path,plan,result=convert(source,config,folder)
    assert result["frames"]==24
    assert abs(result["duration"]-float(source.duration))<=({"GIF":.0051,"WebP":.00051,"APNG":.000001}[format])
    # Independent Pillow animation decoder supplements the streaming reader.
    with Image.open(path) as decoded:
        assert decoded.n_frames==24
        for i in range(decoded.n_frames):
            decoded.seek(i)
            if format!="GIF":
                assert hashlib.sha256(decoded.convert("RGBA").tobytes()).hexdigest()==list(plan.rows())[i][4]


@pytest.mark.parametrize("format",["GIF","APNG","WebP"])
@pytest.mark.parametrize("speed",["0.5x","2x"])
def test_vfr_trim_and_speed(tmp_path,format,speed):
    source=setup_source(tmp_path,vfr=True,count=15)
    folder=tmp_path/"output"
    folder.mkdir()
    config=OutputConfiguration(source.info.path,"unused",format,FormatSettings(speed=speed,reverse=True),10,360)
    _,plan,result=convert(source,config,folder)
    assert abs(result["duration"]-.350/config.settings.playback_speed)<.006
    rows=list(plan.rows())
    assert rows[0][1]>rows[-1][1]
    assert len(set(row[1] for row in rows))==len(rows)


@pytest.mark.parametrize("format",["APNG","WebP"])
@pytest.mark.parametrize("effort",["Fast","Balanced","Maximum"])
def test_alpha_and_hidden_rgb_exact(tmp_path,format,effort):
    source=setup_source(tmp_path,alpha=True,count=4)
    folder=tmp_path/"output"
    folder.mkdir()
    s=FormatSettings(apng_effort=effort,webp_effort=effort)
    path,plan,result=convert(source,OutputConfiguration(source.info.path,"unused",format,s,0,None),folder)
    reader=VideoReader(source)
    try:
        for i,(image,delay) in enumerate(read_frames(path)):
            assert reader.read(i).getchannel("A").getextrema()==(0,255)
            assert image.tobytes()==reader.read(i).tobytes()
    finally:
        reader.close()
    assert "Exact" in result["pixel_validation"]


@pytest.mark.parametrize("resolution",["Original","2160p","1440p","1080p","720p","480p","360p","Custom"])
def test_resolution_plan_portrait_and_sar(tmp_path,resolution):
    source=setup_source(tmp_path,width=90,height=160,count=1)
    folder=tmp_path/"plan"
    folder.mkdir()
    s=FormatSettings(resolution=resolution,width=50,height=80)
    _,size=make_plan(source,OutputConfiguration(source.info.path,"unused","APNG",s,0,None),folder)
    expected=(90,160) if resolution=="Original" else (50,80) if resolution=="Custom" else (round(90/160*int(resolution[:-1])),int(resolution[:-1]))
    assert size==expected


@pytest.mark.parametrize("quality",[1,70,100])
def test_webp_lossy_is_explicit_not_lossless(tmp_path,quality):
    source=setup_source(tmp_path,count=3)
    folder=tmp_path/"output"
    folder.mkdir()
    s=FormatSettings(webp_mode="Lossy",webp_quality=quality)
    _,_,result=convert(source,OutputConfiguration(source.info.path,"unused","WebP",s,0,None),folder)
    assert "not pixel lossless" in result["pixel_validation"]


@pytest.mark.parametrize("palette",["Global Palette","Per-Frame Palette"])
@pytest.mark.parametrize("colors",["256","128","64","32","16"])
def test_gif_palette_structure_and_color_bound(tmp_path,palette,colors):
    source=setup_source(tmp_path,count=4)
    folder=tmp_path/"output"
    folder.mkdir()
    s=FormatSettings(palette=palette,colors=colors,dithering="None")
    path,_,_=convert(source,OutputConfiguration(source.info.path,"unused","GIF",s,0,None),folder)
    data=path.read_bytes()
    assert bool(data[10]&128)==(palette=="Global Palette")
    with Image.open(path) as image:
        for i in range(image.n_frames):
            image.seek(i)
            assert len(image.convert("RGBA").getcolors(257) or [])<=int(colors)


@pytest.mark.parametrize("dither",["Sierra","Floyd-Steinberg","Bayer","None"])
def test_gif_dithering_real_encode(tmp_path,dither):
    source=setup_source(tmp_path,count=2)
    folder=tmp_path/"output"
    folder.mkdir()
    s=FormatSettings(dithering=dither,colors="16")
    _,_,result=convert(source,OutputConfiguration(source.info.path,"unused","GIF",s,0,None),folder)
    assert result["frames"]==2


def test_silent_color_reduction_prohibited(tmp_path):
    source=setup_source(tmp_path,count=1)
    source.info=replace(source.info,color_space="bt2020/smpte2084")
    with pytest.raises(MediaError,match="HDR"):
        validate_color(source)
    source.info=replace(source.info,color_space="unknown",pixel_format="yuv420p9le")
    with pytest.raises(MediaError,match="high-bit-depth"):
        validate_color(source)


def test_empty_and_subframe_range(tmp_path):
    source=setup_source(tmp_path,count=1)
    for index,(start,end) in enumerate(((5,5),(-1,10),(0,1000))):
        folder=tmp_path/f"bad{index}"
        folder.mkdir()
        with pytest.raises(MediaError,match="Invalid trim"):
            make_plan(source,OutputConfiguration(source.info.path,"unused","APNG",FormatSettings(),start,end),folder)
    folder=tmp_path/"short"
    folder.mkdir()
    _,_,result=convert(source,OutputConfiguration(source.info.path,"unused","APNG",FormatSettings(),1,2),folder)
    assert result["frames"]==1
    assert result["duration"]==.001
