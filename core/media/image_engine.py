#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded, offline image conversion worker. No NAS access."""
import base64, io, json, os, resource, subprocess, sys, tempfile, warnings, time
from pathlib import Path
from PIL import Image, ImageOps, ImageCms
from heif_limits import primary_dimensions, check_dimensions, image_slot, MAX_PIXELS, HIGH_AS, HIGH_FILE
MAX_INPUT=64*1024*1024
Image.MAX_IMAGE_PIXELS=MAX_PIXELS
warnings.simplefilter('error', Image.DecompressionBombWarning)
SIZES={'xl':1280,'m':320,'sm':240}
MAX_EDGE=8192
# Match measured native thumbnails; extreme panoramas are capped.
def target_size(w,h,edge):
    scale=min(1,edge/min(w,h),MAX_EDGE/max(w,h))
    return max(1,int(w*scale+0.5)),max(1,int(h*scale+0.5))
def convert(raw, mode='dataurl', diagnostics=False, metadata=False):
    start=time.monotonic()
    def log(message):
        if diagnostics: print(message,file=sys.stderr)
    if not raw or len(raw)>MAX_INPUT: raise ValueError('Invalid input size')
    is_heif=len(raw)>12 and raw[4:8]==b'ftyp' and raw[8:12] in (b'heic',b'heix',b'hevc',b'hevx',b'mif1',b'msf1',b'heim',b'heis')
    with tempfile.TemporaryDirectory(prefix='linux-image-assistant-') as tmp:
        high=False
        if is_heif:
            # libheif applies container orientation; PNG intermediate avoids JPEG loss.
            inp=Path(tmp)/'input.heic'; out=Path(tmp)/'decoded.png'; inp.write_bytes(raw)
            w,h=primary_dimensions(inp); high=check_dimensions(w,h)
        else:
            with Image.open(io.BytesIO(raw)) as header: high=check_dimensions(*header.size)
        with image_slot(high,tmp):
            if high and os.environ.get("ASSISTANT_IMAGE_WORKER") == "1":
                resource.setrlimit(resource.RLIMIT_AS,(HIGH_AS,HIGH_AS))
                resource.setrlimit(resource.RLIMIT_FSIZE,(HIGH_FILE,HIGH_FILE))
                resource.setrlimit(resource.RLIMIT_CPU,(150,150))
            if is_heif:
                cmd=['heif-convert','--quiet']
                if high: cmd+=['--png-compression-level','0']
                subprocess.run(cmd+[str(inp),str(out)],check=True,timeout=120 if high else 25,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                if not out.exists():
                    out=Path(tmp)/'decoded-1.png'
                source=out
            else: source=io.BytesIO(raw)
            with Image.open(source) as im:
                if im.format not in ('JPEG','PNG','TIFF','WEBP','BMP','GIF'): raise ValueError('Unsupported image format')
                if check_dimensions(*im.size) and not high: raise ValueError('Image resolution exceeds limit')
                source_format=im.format
                log(f"Input format: {'HEIF' if is_heif else im.format}; decoded dimensions: {im.width}x{im.height}; EXIF orientation: {im.getexif().get(274,1)}")
                # Avoid copying an entire decoded image when no orientation change is needed.
                if im.getexif().get(274,1) in (2,3,4,5,6,7,8):
                    im=ImageOps.exif_transpose(im)
                log(f"Oriented dimensions: {im.width}x{im.height}")
                original_size=im.size
                if high:
                    im=im.resize(target_size(*original_size,SIZES['xl']),Image.Resampling.LANCZOS)
                profile=im.info.get('icc_profile')
                if profile:
                    try:
                        alpha=im.getchannel('A') if 'A' in im.getbands() else None
                        source_profile=ImageCms.ImageCmsProfile(io.BytesIO(profile))
                        if im.mode not in ('RGB','CMYK','L','LAB'): im=im.convert('RGB')
                        im=ImageCms.profileToProfile(im,source_profile,ImageCms.createProfile('sRGB'),outputMode='RGB')
                        if alpha is not None: im.putalpha(alpha)
                        log('ICC: converted to sRGB')
                    except (OSError,ValueError,TypeError,ImageCms.PyCMSError):
                        log('ICC: conversion failed; using decoded colors')
                if 'A' in im.getbands() or 'transparency' in im.info:
                    rgba=im.convert('RGBA'); bg=Image.new('RGB',rgba.size,'white'); bg.paste(rgba,mask=rgba.getchannel('A')); im=bg
                elif im.mode!='RGB': im=im.convert('RGB')
                result={}
                for key, edge in SIZES.items():
                    size=target_size(*original_size,edge)
                    thumb=im.resize(size,Image.Resampling.LANCZOS) if size!=im.size else im
                    buf=io.BytesIO(); thumb.save(buf,'JPEG',quality=90,subsampling=2,progressive=False,optimize=True)
                    log(f"{key.upper()}: {size[0]}x{size[1]}, {buf.tell()} bytes; Q90 4:2:0")
                    encoded=base64.b64encode(buf.getbuffer()).decode('ascii')
                    result[key]=('data:image/jpeg;base64,'+encoded) if mode=='dataurl' else encoded
                log(f"Conversion duration: {time.monotonic()-start:.3f}s")
                if metadata: result["_decoded_format"] = "HEIF" if is_heif else source_format
                return result
