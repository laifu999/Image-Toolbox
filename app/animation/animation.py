"""Streaming full-frame APNG/WebP muxers and bounded decoded-output validation."""
from fractions import Fraction
import hashlib
import io
from pathlib import Path
import struct
import zlib
import os
from PIL import Image
from .runtime import MediaError
from .pipeline import Encoded

# Selected by the reproducible Phase 4.1 parameter sweep. Lossy quality is separate.
WEBP_LOSSLESS = {"Fast": (0, 0), "Balanced": (50, 4), "Maximum": (100, 6)}


PNG = b"\x89PNG\r\n\x1a\n"


def chunk(kind, data):
    return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data)&0xffffffff)


def riff_chunk(kind,data):
    return kind+struct.pack("<I",len(data))+data+(b"\0" if len(data)%2 else b"")


def u24(value):
    return value.to_bytes(3,"little")


def png_chunks(data):
    stream = io.BytesIO(data)
    if stream.read(8) != PNG:
        raise MediaError("Invalid PNG signature.")
    while header := stream.read(8):
        length,kind = struct.unpack(">I4s",header)
        payload = stream.read(length)
        crc = stream.read(4)
        if len(payload) != length or crc != struct.pack(">I",zlib.crc32(kind+payload)&0xffffffff):
            raise MediaError("Invalid PNG chunk/CRC.")
        yield kind,payload


class APNGWriter:
    kind = 'APNG'
    def __init__(self,path,size,count,plays,effort,pixel_aspect=Fraction(1)):
        self.file = open(path,"wb")
        self.size = size
        self.level = {"Fast":1,"Balanced":6,"Maximum":9}[effort]
        self.cache_parameters = ('APNG', self.level, 'RGBA')
        self.sequence = 0
        self.index = 0
        self.file.write(PNG+chunk(b"IHDR",struct.pack(">IIBBBBB",*size,8,6,0,0,0))+chunk(b"acTL",struct.pack(">II",count,plays)))
        if pixel_aspect != 1:
            self.file.write(chunk(b"pHYs",struct.pack(">IIB",pixel_aspect.denominator,pixel_aspect.numerator,0)))

    def add(self,image,delay):
        self.add_encoded(self.encode(image),delay)

    def encode(self,image):
        buffer=io.BytesIO()
        image.save(buffer,format='PNG',compress_level=self.level)
        return Encoded(b''.join(data for kind,data in png_chunks(buffer.getvalue()) if kind==b'IDAT'),image.size)

    def add_encoded(self,encoded,delay,offset=(0,0)):
        self.file.write(chunk(b"fcTL",struct.pack(">IIIIIHHBB",self.sequence,*encoded.size,*offset,delay.numerator,delay.denominator,0,0)))
        self.sequence += 1
        if not self.index:
            self.file.write(chunk(b'IDAT',encoded.data))
        else:
            self.file.write(chunk(b'fdAT',struct.pack('>I',self.sequence)+encoded.data));self.sequence+=1
        self.index += 1

    def close(self):
        self.file.write(chunk(b"IEND",b""))
        self.file.close()


class WebPWriter:
    kind = 'WebP'
    def __init__(self,path,size,count,plays,settings):
        self.file = open(path,"w+b")
        self.size,self.settings = size,settings
        self.has_alpha = False
        self.cache_parameters=('WebP',settings.webp_mode,settings.webp_effort,settings.webp_quality,True)
        self.file.write(b"RIFF\0\0\0\0WEBP")
        self.file.write(riff_chunk(b"VP8X",bytes([0x02,0,0,0])+u24(size[0]-1)+u24(size[1]-1)))
        self.file.write(riff_chunk(b"ANIM",b"\0\0\0\0"+struct.pack("<H",plays)))

    def add(self,image,delay):
        self.add_encoded(self.encode(image),delay)

    def encode(self,image):
        alpha = image.getchannel("A").getextrema()[0] < 255
        buffer = io.BytesIO()
        quality,method=WEBP_LOSSLESS[self.settings.webp_effort] if self.settings.webp_mode=='Lossless' else (self.settings.webp_quality,{'Fast':0,'Balanced':4,'Maximum':6}[self.settings.webp_effort])
        if self.settings.webp_mode=='Lossless' and os.environ.get('IMAGE_TOOLBOX_ANIMATION_LEGACY_WEBP')=='1':quality,method=100,{'Fast':0,'Balanced':4,'Maximum':6}[self.settings.webp_effort]
        image.save(buffer,format="WEBP",lossless=self.settings.webp_mode=="Lossless",exact=True,
            quality=quality,method=method)
        data = buffer.getvalue()
        position = 12
        payload = bytearray()
        while position+8 <= len(data):
            kind,length = struct.unpack_from("<4sI",data,position)
            finish = position+8+length+(length%2)
            if kind in (b"VP8 ",b"VP8L",b"ALPH"):
                payload.extend(data[position:finish])
            position = finish
        return Encoded(bytes(payload),image.size,alpha)

    def add_encoded(self,encoded,delay,offset=(0,0)):
        self.has_alpha = self.has_alpha or encoded.alpha
        payload=encoded.data
        header = u24(offset[0]//2)+u24(offset[1]//2)+u24(encoded.size[0]-1)+u24(encoded.size[1]-1)+u24(int(delay*1000))+b"\x02"
        if self.file.tell()+len(payload)+24 > 0xffffffff:
            raise MediaError("Animated WebP exceeds the RIFF 4 GiB container limit.")
        self.file.write(riff_chunk(b"ANMF",header+payload))

    def close(self):
        size = self.file.tell()-8
        self.file.seek(4)
        self.file.write(struct.pack("<I",size))
        self.file.seek(20)
        self.file.write(bytes([0x12 if self.has_alpha else 0x02]))
        self.file.close()


def read_webp_frames(path):
    with open(path,"rb") as f:
        if f.read(4) != b"RIFF":
            raise MediaError("Invalid WebP container.")
        f.seek(12)
        canvas=None
        while header := f.read(8):
            kind,length = struct.unpack("<4sI",header)
            if kind == b'VP8X':
                data=f.read(length)
                canvas=Image.new('RGBA',(int.from_bytes(data[4:7],'little')+1,int.from_bytes(data[7:10],'little')+1))
            elif kind == b"ANMF":
                data = f.read(length)
                delay = Fraction(int.from_bytes(data[12:15],"little"),1000)
                x,y=int.from_bytes(data[0:3],'little')*2,int.from_bytes(data[3:6],'little')*2
                payload = data[16:]
                # VP8X is necessary for a lossy frame with a separate alpha chunk.
                if payload[:4] == b"ALPH":
                    width = int.from_bytes(data[6:9],"little")+1
                    height = int.from_bytes(data[9:12],"little")+1
                    payload = riff_chunk(b"VP8X",b"\x10\0\0\0"+u24(width-1)+u24(height-1))+payload
                with Image.open(io.BytesIO(b"RIFF"+struct.pack("<I",len(payload)+4)+b"WEBP"+payload)) as image:
                    part=image.convert('RGBA')
                    if canvas is None or x+part.width>canvas.width or y+part.height>canvas.height:
                        raise MediaError('Invalid WebP animation frame bounds.')
                    if data[15]&2:canvas.paste(part,(x,y))
                    else:canvas.alpha_composite(part,(x,y))
                    yield canvas.copy(),delay
                    if data[15]&1:canvas.paste((0,0,0,0),(x,y,x+part.width,y+part.height))
            else:
                f.seek(length,1)
            if length%2:
                f.seek(1,1)


def read_frames(path):
    if Path(path).suffix.lower() == ".webp":
        yield from read_webp_frames(path)
    else:
        with Image.open(path) as image:
            for i in range(image.n_frames):
                image.seek(i)
                yield image.convert("RGBA"), Fraction(str(image.info.get("duration",0)))/1000


def validate(path,plan,size,format,plays,lossless,token,progress):
    count = 0
    duration = Fraction(0)
    if format == "WebP":
        actual_plays = None
        actual_size = None
        with open(path,"rb") as stream:
            stream.seek(12)
            while header := stream.read(8):
                kind,length = struct.unpack("<4sI",header)
                if kind == b"VP8X":
                    data = stream.read(length)
                    actual_size = (int.from_bytes(data[4:7],"little")+1,int.from_bytes(data[7:10],"little")+1)
                elif kind == b"ANIM":
                    data = stream.read(length)
                    actual_plays = int.from_bytes(data[4:6],"little")
                else:
                    stream.seek(length,1)
                if length%2:
                    stream.seek(1,1)
        if actual_plays != plays or actual_size != size:
            raise MediaError("WebP canvas/loop validation failed.")
    else:
      with Image.open(path) as image:
        actual_plays = image.info.get("loop",1)
        if format == "GIF":
            actual_plays = 0 if actual_plays == 0 else actual_plays+1 if "loop" in image.info else 1
        if actual_plays != plays:
            raise MediaError(f"Loop validation failed: expected {plays}, found {actual_plays}.")
        if image.size != size:
            raise MediaError("Output resolution validation failed.")
    rows = iter(plan.rows())
    total=plan.count()
    for image,delay in read_frames(path):
        token.check()
        expected = next(rows,None)
        if expected is None or image.size != size:
            raise MediaError("Output frame count or size validation failed.")
        wanted = Fraction(expected[2],expected[3])
        if abs(delay-wanted) > Fraction(1,1000000):
            raise MediaError(f"Output frame timing validation failed at frame {count+1}: {delay} vs {wanted}.")
        if lossless and hashlib.sha256(image.tobytes()).hexdigest() != expected[4]:
            raise MediaError(f"Lossless pixel validation failed at frame {count+1}.")
        count += 1
        duration += delay
        progress("Validating output",count,total)
    if next(rows,None) is not None or not count:
        raise MediaError("Output contains fewer frames than requested.")
    return {"frames":count,"duration":float(duration),"width":size[0],"height":size[1],"plays":plays,
        "bytes":Path(path).stat().st_size,"pixel_validation":"Exact RGBA SHA-256 match for every frame" if lossless else "Palette/lossy encoding (not pixel lossless)"}
