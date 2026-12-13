"""Bounded, ordered frame compression. Only the coordinator writes containers."""
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from dataclasses import dataclass
import hashlib
import os
import time

from PIL import ImageChops
from .runtime import space_check


def available_memory():
    try:
        import ctypes
        class Status(ctypes.Structure):
            _fields_ = [('length',ctypes.c_ulong),('load',ctypes.c_ulong),
                        *[(name,ctypes.c_ulonglong) for name in ('total','available','page_total','page_available','virtual_total','virtual_available','extended')]]
        status=Status();status.length=ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return status.available
    except (AttributeError,OSError):
        pass
    return 512*1024*1024


def worker_count(size, count):
    # A frame can coexist with its predecessor, difference, codec workspace and
    # encoded result. This is a conservative working estimate, not a hard RSS cap.
    frame_bytes=size[0]*size[1]*4
    memory_workers=max(1,min(1024*1024*1024,available_memory()//8)//max(1,frame_bytes*16))
    requested=int(os.environ.get('IMAGE_TOOLBOX_ANIMATION_WORKERS','0'))
    automatic=max(1,min(4,(os.cpu_count() or 2)//2))
    return max(1,min(requested or automatic,memory_workers,count,6))


@dataclass
class Encoded:
    data: bytes
    size: tuple
    alpha: bool=False


class ExactCache:
    """Byte bounded collision-checked cache, local to one format/settings job."""
    def __init__(self,limit=32*1024*1024):
        self.limit=limit;self.bytes=0;self.items=OrderedDict();self.hits=0

    def get(self,key,raw):
        item=self.items.get(key)
        if item and item[0]==raw:
            self.items.move_to_end(key);self.hits+=1;return item[1]

    def put(self,key,raw,value):
        cost=len(raw)+len(value.data)
        if cost>self.limit:return
        if key in self.items:
            previous=self.items.pop(key);self.bytes-=len(previous[0])+len(previous[1].data)
        while self.bytes+cost>self.limit:
            _,previous=self.items.popitem(last=False);self.bytes-=len(previous[0])+len(previous[1].data)
        self.items[key]=(raw,value);self.bytes+=cost


def region(image,previous,webp=False):
    if previous is None:return image,(0,0)
    box=ImageChops.difference(image,previous).getbbox(alpha_only=False)
    if box is None:box=(0,0,1,1)  # retain an actual frame and its original delay
    if webp:box=(box[0]//2*2,box[1]//2*2,box[2],box[3])
    return image.crop(box),(box[0],box[1])


def encode_ordered(frames, writer, count, size, token, progress, regions=True):
    workers=worker_count(size,count);cache=ExactCache();pending=deque();inflight={}
    previous=None;completed=0;max_pending=0;last_space_check=0
    def receive():
        nonlocal completed,last_space_check
        future,cached,key,raw,offset,delay=pending.popleft()
        if cached is None:
            while True:
                token.check()
                try:cached=future.result(timeout=.05);break
                except TimeoutError:continue
            cache.put(key,raw,cached)
            if inflight.get(key,(None,))[0] is future:inflight.pop(key,None)
        token.check()
        if time.monotonic()-last_space_check>1:
            space_check(os.path.dirname(writer.file.name),max(16*1024*1024,len(cached.data)*2));last_space_check=time.monotonic()
        writer.add_encoded(cached,delay,offset)
        completed+=1;progress('Encoding frames',completed,count)
    with ThreadPoolExecutor(max_workers=workers,thread_name_prefix='ImageToolboxAnimationEncode') as pool:
        try:
            for image,delay in frames:
                token.check()
                part,offset=region(image,previous,writer.kind=='WebP') if regions else (image,(0,0))
                previous=image if regions else None
                raw=part.tobytes();key=(part.size,part.mode,hashlib.sha256(raw).digest(),writer.cache_parameters)
                cached=cache.get(key,raw);future=None
                if cached is None:
                    item=inflight.get(key)
                    if item and item[1]==raw:future=item[0];cache.hits+=1
                    else:
                        future=pool.submit(writer.encode,part);inflight[key]=(future,raw)
                pending.append((future,cached,key,raw,offset,delay));max_pending=max(max_pending,len(pending))
                if len(pending)>=workers:receive()  # backpressure, including reorder buffer
            while pending:receive()
        finally:
            for future,*_ in pending:
                if future:future.cancel()
    return {'workers':workers,'cache_hits':cache.hits,'max_pending':max_pending,'cache_bytes':cache.bytes}
