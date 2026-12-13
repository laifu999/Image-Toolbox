from fractions import Fraction
from pathlib import Path
import threading
import time
import pytest
from PIL import Image

from app.animation.models import AppSettings,FormatSettings,OutputConfiguration
from app.animation.animation import APNGWriter,WebPWriter,read_frames
from app.animation.pipeline import ExactCache,Encoded,encode_ordered,region,worker_count
from app.animation.runtime import Token,Cancelled
from app.animation.conversion import convert
from app.animation.presentation import JobProgress,file_size,elapsed_text
from test_animation_source import make_video,real_source


@pytest.mark.parametrize('fmt',['APNG','WebP'])
@pytest.mark.parametrize('workers',[1,2,3,4,6])
def test_parallel_regions_exact_pixels_times_and_independent_decode(tmp_path,monkeypatch,fmt,workers):
    monkeypatch.setenv('IMAGE_TOOLBOX_ANIMATION_WORKERS',str(workers))
    images=[]
    for i in range(7):
        image=Image.new('RGBA',(32,24),(71,19,83,0))
        image.paste((200,40,i*20,127),(5+i,3,11+i,9))
        images.append(image)
    images.insert(3,images[2].copy())
    path=tmp_path/('animation.png' if fmt=='APNG' else 'animation.webp')
    writer=APNGWriter(path,(32,24),len(images),3,'Balanced') if fmt=='APNG' else WebPWriter(path,(32,24),len(images),3,FormatSettings())
    try:stats=encode_ordered(((im,Fraction(17,1000)) for im in images),writer,len(images),(32,24),Token(),lambda *a:None)
    finally:writer.close()
    decoded=list(read_frames(path))
    assert len(decoded)==len(images)
    for (actual,delay),expected in zip(decoded,images):
        assert actual.tobytes()==expected.tobytes()
        assert delay==Fraction(17,1000)
    assert stats['max_pending']<=stats['workers']<=workers
    with Image.open(path) as independent:
        assert independent.n_frames==len(images)
        for i,expected in enumerate(images):
            independent.seek(i)
            actual=independent.convert('RGBA')
            # Some animation compositors normalize invisible RGB. Visible RGB
            # and full alpha are checked independently; our stream decoder also
            # checks all hidden RGB values above.
            assert actual.getchannel('A').tobytes()==expected.getchannel('A').tobytes()
            for p,q in zip(actual.get_flattened_data(),expected.get_flattened_data()):
                if q[3]:assert p==q


def test_cache_byte_bound_collision_and_parameters():
    cache=ExactCache(20);value=Encoded(b'encoded',(1,1))
    cache.put(('format','options'),b'pixels',value)
    assert cache.get(('format','options'),b'pixels') is value
    assert cache.get(('format','options'),b'other') is None
    assert cache.get(('other','options'),b'pixels') is None
    cache.put('large',b'x'*21,value)
    assert cache.bytes<=20


@pytest.mark.parametrize('fmt',['APNG','WebP'])
def test_cache_reuses_identical_full_frames_without_merging(tmp_path,monkeypatch,fmt):
    monkeypatch.setenv('IMAGE_TOOLBOX_ANIMATION_WORKERS','2')
    image=Image.new('RGBA',(32,24),(14,39,73,255));path=tmp_path/('x.png' if fmt=='APNG' else 'x.webp')
    writer=APNGWriter(path,image.size,12,0,'Fast') if fmt=='APNG' else WebPWriter(path,image.size,12,0,FormatSettings())
    calls=[];original=writer.encode
    def encode(image):calls.append(1);return original(image)
    writer.encode=encode
    try:stats=encode_ordered(((image,Fraction(1,20)) for _ in range(12)),writer,12,image.size,Token(),lambda *a:None,False)
    finally:writer.close()
    assert len(calls)==1 and stats['cache_hits']==11
    assert len(list(read_frames(path)))==12


def test_region_hidden_rgb_even_offsets_and_no_merge():
    before=Image.new('RGBA',(20,20),(1,2,3,0));after=before.copy();after.putpixel((7,9),(4,5,6,0))
    part,offset=region(after,before,True)
    assert offset==(6,8) and part.size==(2,2)
    identical,offset=region(before,before)
    assert identical.size==(1,1)


def test_cancel_joins_encoder_workers(tmp_path,monkeypatch):
    monkeypatch.setenv('IMAGE_TOOLBOX_ANIMATION_WORKERS','3');token=Token();image=Image.new('RGBA',(32,32),'red')
    writer=APNGWriter(tmp_path/'cancel.png',image.size,30,0,'Balanced')
    def progress(*args):token.cancel()
    try:
        with pytest.raises(Cancelled):encode_ordered(((image,Fraction(1,30)) for _ in range(30)),writer,30,image.size,token,progress)
    finally:writer.close()
    assert not [t for t in threading.enumerate() if t.name.startswith('ImageToolboxAnimationEncode')]


def test_worker_memory_budget(monkeypatch):
    from app.animation import pipeline
    monkeypatch.setenv('IMAGE_TOOLBOX_ANIMATION_WORKERS','6');monkeypatch.setattr(pipeline,'available_memory',lambda:128*1024*1024)
    assert worker_count((3840,2160),100)==1


def test_defaults_preserve_saved_effort():
    assert AppSettings().formats['WebP'].webp_effort=='Fast'
    assert AppSettings.from_dict({'formats':{'WebP':{'webp_effort':'Balanced'}}}).formats['WebP'].webp_effort=='Balanced'


@pytest.mark.parametrize('size,text',[(42,'42 B'),(1000,'1.00 KB'),(142868254,'142.87 MB'),(1000000000,'1.00 GB')])
def test_decimal_size(size,text):assert file_size(size)==text


def test_progress_work_only_and_unknown_future(monkeypatch):
    now=[0.];monkeypatch.setattr('app.animation.presentation.time.monotonic',lambda:now[0])
    meter=JobProgress(['Reading video','Encoding frames','Validating output','Saving file'])
    meter.update('Reading video',0,1);now[0]=1;meter.update('Reading video',1,1)
    meter.update('Encoding frames',0,100);now[0]=11
    overall,stage,elapsed,eta,speed=meter.update('Encoding frames',10,100)
    assert overall<100 and stage==.1 and eta is None and speed==1
    now[0]=20
    assert meter.overall==overall  # time alone cannot advance progress
    assert elapsed_text(272)=='4m 32s'


def test_parallel_completion_burst_cannot_invent_encoding_speed(monkeypatch):
    now=[0.];monkeypatch.setattr('app.animation.presentation.time.monotonic',lambda:now[0])
    meter=JobProgress(['Encoding frames','Validating output'])
    meter.update('Encoding frames',0,100)
    now[0]=10;meter.update('Encoding frames',1,100)
    for done in (2,3,4):
        now[0]+=.001
        *_,speed=meter.update('Encoding frames',done,100)
        assert speed<.5  # four actual frames in ten seconds, regardless of burst


def test_no_png_spool_forward(real_source,tmp_path):
    for fmt in ('GIF','APNG','WebP'):
        out=tmp_path/fmt;out.mkdir()
        _,_,result=convert(real_source,OutputConfiguration(real_source.info.path,'unused',fmt,FormatSettings(),0,None),out)
        assert not (out/'frames').exists()
        if fmt!='GIF':assert result['pipeline']['max_pending']<=result['pipeline']['workers']


@pytest.mark.parametrize('fmt',['APNG','WebP'])
@pytest.mark.parametrize('effort',['Fast','Balanced','Maximum'])
def test_all_lossless_efforts_are_valid(real_source,tmp_path,fmt,effort):
    settings=FormatSettings(apng_effort=effort,webp_effort=effort)
    folder=tmp_path/(fmt+effort);folder.mkdir()
    _,_,result=convert(real_source,OutputConfiguration(real_source.info.path,'unused',fmt,settings,0,100),folder)
    assert result['pixel_validation'].startswith('Exact RGBA')


def test_raw_pipe_cancel_reaps_owned_process():
    import psutil
    from app.animation.runtime import run_stream,tool
    token=Token();before={p.pid for p in psutil.Process().children(recursive=True)}
    timer=threading.Timer(.2,token.cancel);timer.start()
    def frames():
        while True:yield b'\0'*(16*16*4)
    try:
        with pytest.raises(Cancelled):
            run_stream([tool('ffmpeg'),'-v','error','-re','-f','rawvideo','-pixel_format','rgba','-video_size','16x16','-framerate','30','-i','pipe:0','-f','null','-'],frames(),token)
    finally:timer.cancel()
    assert {p.pid for p in psutil.Process().children(recursive=True)}<=before


def test_encoder_failure_joins_workers(tmp_path,monkeypatch):
    monkeypatch.setenv('IMAGE_TOOLBOX_ANIMATION_WORKERS','4');image=Image.new('RGBA',(32,24),'red')
    writer=APNGWriter(tmp_path/'failed.png',image.size,10,0,'Fast')
    def fail(*args):raise OSError('encoder failure')
    writer.encode=fail
    try:
        with pytest.raises(OSError,match='encoder failure'):
            encode_ordered(((image,Fraction(1,30)) for _ in range(10)),writer,10,image.size,Token(),lambda *a:None)
    finally:writer.close()
    assert not [t for t in threading.enumerate() if t.name.startswith('ImageToolboxAnimationEncode')]


def test_sqlite_source_index_and_cached_plan_count(real_source,tmp_path,monkeypatch):
    from app.animation import timing
    from app.animation.runtime import database
    folder=tmp_path/'index';folder.mkdir()
    plan,_=timing.make_plan(real_source,OutputConfiguration(real_source.info.path,'unused','APNG',FormatSettings(),0,None),folder)
    with database(plan.path) as db:assert 'plan_source' in {row[1] for row in db.execute('PRAGMA index_list(plan)')}
    assert plan.count()==12
    def fail(*args):raise AssertionError('count re-opened SQLite')
    monkeypatch.setattr(timing,'database',fail)
    assert plan.count()==12
