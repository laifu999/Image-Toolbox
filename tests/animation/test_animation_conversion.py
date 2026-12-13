from copy import deepcopy
from fractions import Fraction
from pathlib import Path
import pytest
from app.animation.models import FormatSettings, OutputConfiguration
from app.animation.conversion import convert, export_artifact
from app.animation.animation import read_frames
from app.animation.runtime import Token, MediaError
from app.animation.source import probe,VideoReader
from test_animation_source import make_video, real_source


@pytest.mark.parametrize("format",["GIF","APNG","WebP"])
@pytest.mark.parametrize("loop",["Infinite","Play Once","Custom"])
def test_actual_animation_timing_pixels_and_loops(real_source,tmp_path,format,loop):
    s = FormatSettings(loop=loop,loop_count=3)
    config = OutputConfiguration(real_source.info.path,"unused",format,s,0,None)
    directory = tmp_path/f"{format}-{loop}"
    directory.mkdir()
    path,plan,result = convert(real_source,config,directory)
    assert result["frames"] == 12
    assert abs(result["duration"]-.4) < .011
    assert result["width"] == 160
    assert result["plays"] == {"Infinite":0,"Play Once":1,"Custom":3}[loop]
    assert len(list(read_frames(path))) == 12
    if format != "GIF":
        reader=VideoReader(real_source)
        try:
            for i,(image,_) in enumerate(read_frames(path)):
                assert image.tobytes()==reader.read(i).tobytes()
        finally:
            reader.close()


@pytest.mark.parametrize("format",["GIF","APNG","WebP"])
def test_reverse_trim_speed_and_custom_fps(real_source,tmp_path,format):
    s = FormatSettings(reverse=True,speed="2x",fps="Custom",custom_fps=60)
    directory = tmp_path/format
    directory.mkdir()
    config = OutputConfiguration(real_source.info.path,"unused",format,s,50,350)
    path,plan,result = convert(real_source,config,directory)
    assert result["frames"] == 9
    assert abs(result["duration"]-.15) <= .01
    rows = list(plan.rows())
    assert rows[0][1] > rows[-1][1]
    if format=="GIF":
        decoded=[image for image,_ in read_frames(path)]
        # The synthetic source has a frame-dependent green channel. Verify
        # actual decoded GIF order, independently of the plan's row order.
        assert decoded[0].getpixel((150,80))[1]>decoded[-1].getpixel((150,80))[1]


def test_gif_per_frame_and_representability(real_source,tmp_path):
    s = FormatSettings(palette="Per-Frame Palette",colors="16",dithering="None")
    folder = tmp_path/"per-frame"
    folder.mkdir()
    convert(real_source,OutputConfiguration(real_source.info.path,"unused","GIF",s,0,None),folder)
    s.speed="5x"
    bad = tmp_path/"unrepresentable"
    bad.mkdir()
    with pytest.raises(MediaError,match="cannot represent"):
        convert(real_source,OutputConfiguration(real_source.info.path,"unused","GIF",s,0,None),bad)


def test_export_preserves_source_and_existing_output(real_source, tmp_path):
    artifact = tmp_path / "validated.png"
    artifact.write_bytes(b"validated output")
    source = Path(real_source.info.path)
    original = source.read_bytes()
    with pytest.raises(MediaError, match="source video"):
        export_artifact(artifact, source, source)
    alias = tmp_path / "alias.png"
    alias.hardlink_to(source)
    with pytest.raises(MediaError, match="source video"):
        export_artifact(artifact, alias, source)
    destination = tmp_path / "saved.png"
    destination.write_bytes(b"old")
    saved = export_artifact(artifact, destination, source)
    assert saved.name == "saved_1.png" and saved.read_bytes() == artifact.read_bytes()
    assert destination.read_bytes() == b"old" and source.read_bytes() == original
    assert not list(tmp_path.glob("*.partial"))
