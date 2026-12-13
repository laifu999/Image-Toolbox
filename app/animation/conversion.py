from __future__ import annotations
from .runtime import database

from fractions import Fraction
import hashlib
from pathlib import Path
import shutil
import struct
import os
import sys

from PIL import Image,features
from app.core.paths import save_new
from .models import FORMATS, valid_output_name
from .runtime import MediaError, Token, run, space_check
from .source import VideoReader, fingerprint, process_image, validate_color
from .timing import make_plan, loop_total
from .animation import APNGWriter, WebPWriter, validate


def rewrite_gif(source,destination,plan,plays,token,pixel_aspect_byte=0):
    """Replace nominal FFmpeg GIF delays with cumulative-quantized source timing."""
    def subblocks(f,out):
        while True:
            length = f.read(1)
            if not length:
                raise MediaError("Truncated GIF data.")
            out.write(length)
            if length == b"\0":
                return
            data = f.read(length[0])
            if len(data) != length[0]:
                raise MediaError("Truncated GIF sub-block.")
            out.write(data)
    rows = iter(plan.rows())
    count = 0
    with open(source,"rb") as f, open(destination,"wb") as out:
        header = f.read(13)
        if header[:3] != b"GIF":
            raise MediaError("Invalid GIF encoder output.")
        header = header[:12]+bytes([pixel_aspect_byte])
        out.write(header)
        if header[10]&128:
            out.write(f.read(3*(2**((header[10]&7)+1))))
        if plays != 1:
            repeats = 0 if plays == 0 else plays-1
            out.write(b"\x21\xff\x0bNETSCAPE2.0\x03\x01"+struct.pack("<H",repeats)+b"\0")
        pending = b"\x04\x00\x00\x00\x00\x00"
        while marker := f.read(1):
            token.check()
            if marker == b";":
                out.write(marker)
                break
            if marker == b"!":
                kind = f.read(1)
                if kind == b"\xf9":
                    pending = f.read(6)
                elif kind == b"\xff":
                    import io
                    subblocks(f,io.BytesIO())
                else:
                    out.write(marker+kind)
                    subblocks(f,out)
            elif marker == b",":
                row = next(rows,None)
                if row is None:
                    raise MediaError("GIF encoder added unexpected frames.")
                delay = int(Fraction(row[2],row[3])*100)
                out.write(b"!\xf9"+pending[:2]+struct.pack("<H",delay)+pending[4:])
                desc = f.read(9)
                out.write(marker+desc)
                if desc[8]&128:
                    out.write(f.read(3*(2**((desc[8]&7)+1))))
                out.write(f.read(1))
                subblocks(f,out)
                count += 1
            else:
                raise MediaError("Unexpected GIF block.")
        if next(rows,None) is not None or count != plan.count():
            raise MediaError("GIF encoder merged or removed frames; requested frame preservation failed.")


def convert(source,config,directory,token=None,progress=lambda *a:None):
    token = token or Token()
    token.check()
    source.check_unchanged()
    validate_color(source)
    if config.output_format == "GIF":
        encoders = run([token.tool("ffmpeg"),"-hide_banner","-encoders"],token).decode("utf-8","replace")
        if not any(len(line.split())>1 and line.split()[1]=="gif" for line in encoders.splitlines()):
            raise MediaError("The configured FFmpeg does not include the GIF encoder.")
    if config.output_format == "WebP" and not features.check("webp"):
        raise MediaError("This Pillow installation does not include libwebp encoding support.")
    pixel_aspect = Fraction(1)
    gif_aspect = 0
    if config.settings.resolution == "Original" and source.info.display_aspect:
        pixel_aspect = Fraction(str(source.info.display_aspect*source.info.height/source.info.width)).limit_denominator(65535)
        if pixel_aspect != 1:
            if config.output_format == "WebP":
                raise MediaError("WebP cannot store non-square pixel aspect metadata. Choose an explicit resolution to resample to the source display aspect ratio.")
            if config.output_format == "GIF":
                encoded = pixel_aspect*64-15
                if encoded.denominator != 1 or not 1 <= encoded <= 255:
                    raise MediaError("GIF cannot exactly represent this source pixel aspect ratio. Choose an explicit resolution to preserve display geometry.")
                gif_aspect = int(encoded)
    progress('Reading video',0,1)
    if fingerprint(source.info.path,token) != source.signature:
        raise MediaError("The source video changed. Reopen it before converting.")
    progress('Reading video',1,1)
    progress('Processing frames',0,1)
    plan,size = make_plan(source,config,directory,token)
    progress('Processing frames',1,1)
    output = Path(directory)/("animation"+FORMATS[config.output_format])
    count = plan.count()
    space_check(directory,max(64*1024*1024,size[0]*size[1]*12))
    from .pipeline import encode_ordered
    from .runtime import run_stream
    has_alpha = False
    frames_dir = Path(directory)/"frames"
    reverse = config.settings.reverse
    if reverse:
        frames_dir.mkdir()
        # Random access/reverse keeps a compressed disk spool, never all RAM.
        reader=VideoReader(source)
        try:
            with database(plan.path) as db:
                unique=db.execute('SELECT count(DISTINCT source) FROM plan').fetchone()[0]
                indices=db.execute("SELECT DISTINCT source FROM plan ORDER BY source")
                progress("Processing frames",0,unique)
                for done,(index,) in enumerate(indices,1):
                    token.check();space_check(directory,max(16*1024*1024,size[0]*size[1]*4))
                    image=process_image(reader.read(index, copy=False, token=token),size)
                    image.save(frames_dir/f"{index:012}.png",compress_level=1)
                    progress("Processing frames",done,unique)
        finally:reader.close()

    def frames(hash_pixels=True,check_alpha=False):
        nonlocal has_alpha
        reader=None if reverse else VideoReader(source)
        try:
            with database(plan.path) as db:
                for i,index,n,d,_ in plan.rows():
                    token.check()
                    if reverse:
                        with Image.open(frames_dir/f"{index:012}.png") as png:image=png.copy()
                    else:image=process_image(reader.read(index, copy=False, token=token),size)
                    if check_alpha:
                        alpha=image.getchannel('A');histogram=alpha.histogram()
                        has_alpha=has_alpha or histogram[0]>0
                        if any(histogram[1:255]):raise MediaError('GIF cannot preserve partial transparency. Select APNG or lossless WebP.')
                    if hash_pixels:
                        db.execute('UPDATE plan SET hash=? WHERE i=?',(hashlib.sha256(image.tobytes()).hexdigest(),i))
                    yield image,Fraction(n,d)
        finally:
            if reader:reader.close()

    plays = loop_total(config.settings)
    pipeline_stats={}
    if config.output_format == 'GIF':
        # Preserve exactly the old palette policy, including whether a transparent
        # entry is reserved. Preflight avoids guessing from a codec's alpha flag.
        progress('Processing frames',0,count)
        for done,_ in enumerate(frames(True,True),1):progress('Processing frames',done,count)
        s=config.settings;colors=int(s.colors)
        stats='diff' if s.gif_quality=='Standard Quality' else 'full'
        dither={'Sierra':'sierra2_4a','Floyd-Steinberg':'floyd_steinberg','Bayer':'bayer','None':'none'}[s.dithering]
        threads=os.environ.get('IMAGE_TOOLBOX_ANIMATION_GIF_THREADS','1')
        base=[token.tool('ffmpeg'),'-hide_banner','-v','error','-y','-threads',threads,'-filter_complex_threads',threads,
              '-f','rawvideo','-pixel_format','rgba','-video_size',f'{size[0]}x{size[1]}','-framerate','25','-i','pipe:0']
        nominal=Path(directory)/'nominal.gif';palette=Path(directory)/'palette.png'
        def raw_frames():
            for image,_ in frames(False):yield image.tobytes()
        if s.palette=='Global Palette':
            progress('Generating palette',0,count)
            run_stream(base+['-vf',f'palettegen=max_colors={colors}:reserve_transparent={int(has_alpha)}:stats_mode={stats}',
                             '-frames:v','1',str(palette)],raw_frames(),token)
            progress('Generating palette',count,count)
            filters=f'[0:v][1:v]paletteuse=dither={dither}'
            args=base+['-i',str(palette),'-lavfi',filters,'-global_palette','1']
        else:
            filters=f'[0:v]split[a][b];[a]palettegen=max_colors={colors}:reserve_transparent={int(has_alpha)}:stats_mode=single[p];[b][p]paletteuse=dither={dither}:new=1'
            args=base+['-lavfi',filters,'-global_palette','0']
        progress('Encoding frames',0,count)
        # Transparent input retains the established disposal behavior. Opaque
        # GIFs can safely use the encoder's lossless rectangle/difference tools.
        flags='0' if has_alpha else os.environ.get('IMAGE_TOOLBOX_ANIMATION_GIF_FLAGS','+offsetting+transdiff')
        run_stream(args+['-fps_mode','passthrough','-gifflags',flags,'-loop','-1',str(nominal)],raw_frames(),token,
                   progress=lambda done,total:progress('Encoding frames',done,total),total=count)
        rewrite_gif(nominal,output,plan,plays,token,gif_aspect)
    else:
        writer=APNGWriter(output,size,count,plays,config.settings.apng_effort,pixel_aspect) if config.output_format=='APNG' else WebPWriter(output,size,count,plays,config.settings)
        progress('Encoding frames',0,count)
        try:
            regions=(config.output_format=='APNG' or config.settings.webp_mode=='Lossless') and os.environ.get('IMAGE_TOOLBOX_ANIMATION_REGIONS','1')!='0'
            pipeline_stats=encode_ordered(frames(),writer,count,size,token,progress,regions)
        finally:writer.close()
    token.check()
    result = validate(output,plan,size,config.output_format,plays,config.output_format=="APNG" or config.output_format=="WebP" and config.settings.webp_mode=="Lossless",token,progress)
    if config.output_format == "GIF":
        result["quantization_ms"] = plan.quantization_ms
    result["pixel_aspect"] = float(pixel_aspect)
    result["pipeline"] = pipeline_stats
    if fingerprint(source.info.path,token) != source.signature:
        raise MediaError("The source video changed during conversion; output was not accepted.")
    # Keep only the validated animation and its compact timing/hash plan.
    if frames_dir.exists():shutil.rmtree(frames_dir)
    for path in (Path(directory)/"nominal.gif",Path(directory)/"palette.png",Path(directory)/"frames.txt"):
        path.unlink(missing_ok=True)
    return output,plan,result


def export_artifact(artifact, destination, source_path, token=None, progress=lambda *a: None,
                    *, source_check=lambda: None):
    """Verify the copy and publish through Image Toolbox's atomic, no-replace output path."""
    token = token or Token()
    token.check()
    artifact = Path(artifact)
    requested = Path(destination)
    destination = requested.parent.resolve() / requested.name
    source_path = Path(source_path).resolve()
    if destination.resolve() == source_path or destination.exists() and destination.samefile(source_path):
        raise MediaError("The source video can never be overwritten.")
    if not valid_output_name(destination.stem):
        raise MediaError("Invalid output file name.")
    if not destination.parent.is_dir():
        raise MediaError("Output folder does not exist.")
    size = artifact.stat().st_size
    space_check(destination.parent, size + 1024 * 1024)

    def check_publish():
        token.check()
        source_check()

    def copy_verified(stream):
        done = 0
        digest = hashlib.sha256()
        copied = hashlib.sha256()
        with artifact.open("rb") as original:
            while block := original.read(1024 * 1024):
                token.check()
                stream.write(block)
                digest.update(block)
                done += len(block)
                progress("Saving file", done, size * 2)
        stream.flush()
        os.fsync(stream.fileno())
        stream.seek(0)
        while block := stream.read(1024 * 1024):
            token.check()
            copied.update(block)
            done += len(block)
            progress("Saving file", min(done, max(0, size * 2 - 1)), size * 2)
        if copied.digest() != digest.digest() or done != size * 2:
            raise MediaError("Export copy verification failed.")

    def filename(index):
        if index == 0:
            return destination.name
        trailer = f"_{index}{destination.suffix}"
        if os.name == "nt":
            encoding, limit = "utf-16-le", 510
        else:
            encoding, limit = sys.getfilesystemencoding(), os.pathconf(destination.parent, "PC_NAME_MAX")
        stem = destination.stem.encode(encoding)
        if limit > 0:
            remaining = max(0, limit - len(trailer.encode(encoding)))
            stem = stem[:remaining]
        return stem.decode(encoding, errors="ignore") + trailer

    progress("Saving file", 0, size * 2)
    published, _, _ = save_new(destination.parent, filename, copy_verified, check_publish,
                               number_on_conflict=True)
    progress("Saving file", size * 2, size * 2)
    return published
