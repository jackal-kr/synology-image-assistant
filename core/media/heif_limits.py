# SPDX-License-Identifier: GPL-3.0-or-later
"""Read primary HEIF dimensions through libheif without decoding pixels."""
import ctypes as C
import ctypes.util
import os
import fcntl
import shutil
from contextlib import contextmanager

STANDARD_PIXELS=60_000_000
MAX_PIXELS=250_000_000
MAX_DIMENSION=32768
HIGH_AS=3*1024**3
HIGH_FILE=1100*1024**2

class HeifError(C.Structure):
    _fields_=[('code',C.c_int),('subcode',C.c_int),('message',C.c_char_p)]

def check_dimensions(w,h):
    if not (0<w<=MAX_DIMENSION and 0<h<=MAX_DIMENSION and w*h<=MAX_PIXELS):
        raise ValueError('Image resolution exceeds limit')
    return w*h>STANDARD_PIXELS

def primary_dimensions(path):
    lib=C.CDLL(ctypes.util.find_library('heif') or 'libheif.so.1')
    def bind(name,restype,*args):
        f=getattr(lib,name); f.restype=restype; f.argtypes=args; return f
    ptr=C.c_void_p
    alloc=bind('heif_context_alloc',ptr)
    free=bind('heif_context_free',None,ptr)
    read=bind('heif_context_read_from_file',HeifError,ptr,C.c_char_p,ptr)
    primary=bind('heif_context_get_primary_image_handle',HeifError,ptr,C.POINTER(ptr))
    release=bind('heif_image_handle_release',None,ptr)
    width=bind('heif_image_handle_get_width',C.c_int,ptr)
    height=bind('heif_image_handle_get_height',C.c_int,ptr)
    count=bind('heif_context_get_number_of_top_level_images',C.c_int,ptr)
    ctx=alloc(); handle=ptr()
    if not ctx: raise ValueError('HEIC metadata unavailable')
    try:
        if read(ctx,os.fsencode(path),None).code or primary(ctx,C.byref(handle)).code or not handle: raise ValueError('HEIC metadata unavailable')
        w,h=width(handle),height(handle)
        high=check_dimensions(w,h)
        if high and count(ctx)!=1: raise ValueError('Large multi-image HEIC unsupported')
        return w,h
    finally:
        if handle: release(handle)
        free(ctx)

def available_memory():
    try:
        with open('/proc/meminfo') as f:
            available=next(int(line.split()[1])*1024 for line in f if line.startswith('MemAvailable:'))
    except (OSError,StopIteration,ValueError): return 0
    # Respect cgroup v2 memory limits when available, including ancestor limits.
    try:
        from pathlib import Path
        path=Path('/sys/fs/cgroup')
        rel=next(line.split(':',2)[2].strip() for line in Path('/proc/self/cgroup').read_text().splitlines() if line.startswith('0::'))
        current=path/rel.lstrip('/')
        for p in (current,*current.parents):
            if p!=path and path not in p.parents: break
            if (p/'memory.max').exists():
                limit=(p/'memory.max').read_text().strip()
                if limit!='max': available=min(available,max(0,int(limit)-int((p/'memory.current').read_text())))
    except (OSError,StopIteration,ValueError): pass
    return available

@contextmanager
def image_slot(high,tmp):
    # The core supplies a private, shared lock path. Ordinary previews take shared
    # locks; large images run exclusively. Standalone diagnostics are independent.
    lock=os.environ.get('ASSISTANT_IMAGE_LOCK')
    fd=os.open(lock,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600) if lock else None
    try:
        if fd is not None: fcntl.flock(fd,fcntl.LOCK_EX if high else fcntl.LOCK_SH)
        if high:
            if available_memory()<4*1024**3: raise ValueError('Insufficient memory for large image')
            if shutil.disk_usage(tmp).free<2*1024**3: raise ValueError('Insufficient temporary disk space')
        yield
    finally:
        if fd is not None: os.close(fd)
