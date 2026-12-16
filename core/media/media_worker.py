#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline image or video-frame preview worker; no transcoding or upload."""
import json, sys, tempfile, subprocess, resource, time, os
from pathlib import Path
from image_engine import convert, MAX_INPUT
from heif_limits import HIGH_AS, HIGH_FILE
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from failure_reasons import safe_reason
from PIL import Image
from video_engine import probe, video_stream, FORMATS, hdr_input_filter

HEIF_BRANDS=(b'heic',b'heix',b'hevc',b'hevx',b'mif1',b'msf1',b'heim',b'heis',b'avif',b'avis')
def video_candidate(raw):
    return ((len(raw)>12 and raw[4:8]==b'ftyp' and raw[8:12] not in HEIF_BRANDS)
            or raw.startswith(b'\x1aE\xdf\xa3') or (raw.startswith(b'RIFF') and raw[8:12]==b'AVI ')
            or raw.startswith(bytes.fromhex('3026b2758e66cf11a6d900aa0062ce6c'))
            or raw.startswith(b'\x00\x00\x01\xba') or raw.startswith(b'FLV')
            or raw[4:8] in (b'moov',b'mdat',b'wide'))

def media_preview_fd(fd,mode):
    size=os.fstat(fd).st_size
    if not size: raise ValueError('Invalid input size')
    if video_candidate(os.pread(fd,32,0)):
        return video_preview(Path(f'/proc/self/fd/{fd}'),mode,(fd,))
    if size>MAX_INPUT: raise ValueError('Invalid input size')
    with os.fdopen(os.dup(fd),'rb') as f:
        f.seek(0); return convert(f.read(MAX_INPUT+1),mode,diagnostics=True,metadata=True)

def video_preview(src,mode,fds=()):
    print('Preview route: video decoder',file=sys.stderr)
    started=time.monotonic()
    print("Video preview stage: probing container",file=sys.stderr)
    info=json.loads(subprocess.run(['ffprobe','-v','error','-protocol_whitelist','file','-format_whitelist',FORMATS,'-show_streams','-show_format','-of','json','-i',str(src)],stdin=subprocess.DEVNULL,capture_output=True,timeout=30,check=True,pass_fds=fds).stdout); stream=video_stream(info)
    if not stream: raise ValueError('No video stream')
    if not 0<int(stream['width'])*int(stream['height'])<=7680*4320: raise ValueError('Unsupported dimensions')
    transfer=stream.get('color_transfer','unknown')
    hdr=transfer in ('smpte2084','arib-std-b67')
    dovi=any('DOVI' in x.get('side_data_type','').upper() for x in stream.get('side_data_list',[]))
    # Only log fixed classifications, not arbitrary metadata from the file.
    print(f'Video preview stage: stream {stream["width"]}x{stream["height"]}; HDR={hdr}; Dolby Vision={dovi}',file=sys.stderr)
    if dovi: raise ValueError('Dolby Vision preview not validated')
    scale="scale=w='min(iw,3840)':h='min(ih,3840)':force_original_aspect_ratio=decrease:flags=lanczos,setsar=1"
    if hdr:
        if any(stream.get(k) in (None,'','unknown','unspecified','reserved') for k in ('color_primaries','color_space','color_range')): print('HDR metadata incomplete: assuming BT.2020 and limited range for unspecified fields',file=sys.stderr)
        scale += ','+hdr_input_filter(stream)+',format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=mobius:desat=2,zscale=t=iec61966-2-1:m=gbr:r=full,format=rgb24'
    print('Video preview stage: extracting '+('HDR-to-SDR' if hdr else 'SDR')+' frame',file=sys.stderr)
    # Prefer an early representative frame, fall back to first frame for short clips.
    try: duration=float(info.get('format',{}).get('duration',0))
    except (ValueError,TypeError): duration=0
    seek=min(1,max(0,duration/10))
    for at in dict.fromkeys((seek,0)):
        cmd=['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-threads','2','-protocol_whitelist','file','-format_whitelist',FORMATS,'-ss',str(at),'-i',str(src),'-map',f'0:{stream["index"]}','-frames:v','1','-an','-sn','-dn','-filter_threads','1','-vf',scale,'-threads:v','1','-c:v','png','-f','image2pipe','pipe:1']
        p=subprocess.run(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=12,pass_fds=fds)
        if p.returncode:
            err=p.stderr.lower()
            categories=((b'cannot allocate memory','memory allocation'),(b'resource temporarily unavailable','resource unavailable'),(b'no such filter','missing filter'),(b'no path between colorspaces','color metadata'),(b'invalid data','invalid media'),(b'decoder','decoder error'),(b'error while filtering','filter error'))
            reason=next((label for key,label in categories if key in err),'unclassified FFmpeg error')
            print(f'Video extraction failed: exit={p.returncode}; category={reason}',file=sys.stderr)
        if p.returncode==0 and p.stdout and len(p.stdout)<=MAX_INPUT: break
    else: raise ValueError('Frame extraction failed')
    print(f'Video frame: {stream.get("codec_name","unknown")}; source {stream["width"]}x{stream["height"]}; seek {at:.3f}s',file=sys.stderr)
    result=convert(p.stdout,mode,diagnostics=True,metadata=True); result['_decoded_format']='VIDEO'
    print(f'Video preview duration: {time.monotonic()-started:.3f}s',file=sys.stderr)
    return result
if __name__=='__main__':
    os.environ["ASSISTANT_IMAGE_WORKER"]="1"
    resource.setrlimit(resource.RLIMIT_AS,(1536*1024**2,HIGH_AS))
    resource.setrlimit(resource.RLIMIT_CPU,(35,150))
    resource.setrlimit(resource.RLIMIT_FSIZE,(256*1024**2,HIGH_FILE))
    try: print(json.dumps(media_preview_fd(int(sys.argv[3]),sys.argv[1]),separators=(',',':')))
    except Exception as exc:
        reason=safe_reason(str(exc), 'Preview decoder failed') if isinstance(exc,ValueError) else 'Preview decoder failed'
        if isinstance(exc,subprocess.TimeoutExpired): reason='Preview worker timed out'
        if isinstance(exc,(Image.DecompressionBombWarning,Image.DecompressionBombError)): reason='Image resolution exceeds limit'
        if isinstance(exc,MemoryError): reason='Preview resource limit or decoder failure'
        print(f'Preview failure: {reason}',file=sys.stderr); sys.exit(1)
