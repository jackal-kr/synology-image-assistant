#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Local, explicitly invoked video converter; no remote input or NAS upload."""
import argparse, json, math, os, shutil, stat, subprocess, sys, tempfile, time
from pathlib import Path

FORMATS='mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mpeg,mpegts,asf,flv'

def run(cmd, timeout=600, env=None, live=False, fds=()):
    p=subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=None if live else subprocess.PIPE, timeout=timeout, env=env, pass_fds=fds)
    if p.returncode: raise RuntimeError(f'{Path(cmd[0]).name} exited {p.returncode}: '+(p.stderr or b'').decode(errors='replace')[-1200:])
    return p.stdout

def progress_values(record, duration, started, encoder):
    """FFmpeg timestamps are microseconds; never report completion before validation."""
    def number(value):
        try:
            n=float(value)
            return n if math.isfinite(n) and n>=0 else None
        except (ValueError,TypeError): return None
    stamp=number(record.get('out_time_us'))
    speed=number(str(record.get('speed','')).rstrip('x'))
    elapsed=max(0,time.monotonic()-started)
    position=stamp/1e6 if stamp is not None else None
    percent=min(99.9,100*position/duration) if position is not None and duration else None
    eta=max(0,duration-position)/speed if duration and position is not None and speed and speed>=0.01 else None
    return {'encoder':encoder,'percent':percent,'speed':speed,'elapsed':elapsed,'eta':eta}

def bounded_command(cmd, max_output_bytes):
    if max_output_bytes is None: return cmd
    if type(max_output_bytes) is not int or max_output_bytes<=0: raise ValueError('Invalid output limit')
    wrapper="import os,resource,sys; n=int(sys.argv[1]); resource.setrlimit(resource.RLIMIT_FSIZE,(n,n)); os.execvp(sys.argv[2],sys.argv[2:])"
    return [sys.executable,'-c',wrapper,str(max_output_bytes),*cmd]

def run_with_progress(cmd, timeout, env, fds, callback, duration, encoder, max_output_bytes=None):
    # Private temporary file, bounded by the conversion deadline. No raw FFmpeg output in logs.
    started=time.monotonic(); record={}
    with tempfile.TemporaryFile() as output:
        proc=subprocess.Popen(bounded_command(cmd[:1]+['-progress','pipe:1','-nostats']+cmd[1:],max_output_bytes),stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.DEVNULL,env=env,pass_fds=fds)
        offset=0; pending=b''
        try:
            while True:
                remaining=timeout-(time.monotonic()-started)
                if remaining<=0: raise subprocess.TimeoutExpired(cmd,timeout)
                try: proc.wait(timeout=min(1,remaining))
                except subprocess.TimeoutExpired: pass
                chunk=os.pread(output.fileno(),65536,offset); offset+=len(chunk)
                lines=(pending+chunk).split(b'\n'); pending=lines.pop()
                for line in lines:
                    key,sep,value=line.decode('ascii',errors='ignore').partition('=')
                    if sep and key in ('out_time_us','speed'): record[key]=value
                callback(progress_values(record,duration,started,encoder))
                if proc.poll() is not None:
                    if proc.returncode: raise RuntimeError('FFmpeg conversion failed')
                    return
        finally:
            if proc.poll() is None: proc.kill(); proc.wait()


def probe(path, fds=()):
    return json.loads(run(['ffprobe','-v','error','-protocol_whitelist','file','-format_whitelist',FORMATS,'-show_streams','-show_format','-of','json','-i',str(path)],30,fds=fds))

def video_stream(info):
    return next((s for s in info['streams'] if s.get('codec_type')=='video' and not s.get('disposition',{}).get('attached_pic')),None)

def devices():
    found=[]
    for node in sorted(Path('/dev/dri').glob('renderD*')):
        try: vendor=(Path('/sys/class/drm')/node.name/'device/vendor').read_text().strip()
        except OSError: continue
        driver={'0x1002':'radeonsi','0x8086':'iHD'}.get(vendor)
        if driver and os.access(node,os.R_OK|os.W_OK): found.append((str(node),driver))
    return found

def gpu_env(driver):
    env=os.environ.copy(); env['LIBVA_DRIVER_NAME']=driver; return env

def test_gpu(device,driver):
    try:
        run(['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-vaapi_device',device,'-f','lavfi','-i','color=size=128x128:rate=5','-frames:v','2','-vf','format=nv12,hwupload','-c:v','h264_vaapi','-f','null','-'],15,gpu_env(driver)); return True
    except (OSError,RuntimeError,subprocess.TimeoutExpired): return False

def inventory():
    return [{'device':d,'driver':r,'h264_encode_test':test_gpu(d,r)} for d,r in devices()]

def hdr_input_filter(stream):
    transfer=stream.get('color_transfer')
    if transfer not in ('smpte2084','arib-std-b67'): raise ValueError('HDR transfer unknown')
    missing=(None,'','unknown','unspecified','reserved')
    p=stream.get('color_primaries'); m=stream.get('color_space'); r=stream.get('color_range')
    if p in missing: p='bt2020'
    if m in missing: m='bt2020nc'
    if r in missing: r='tv'
    if p!='bt2020' or m not in ('bt2020nc','bt2020c') or r not in ('tv','pc'): raise ValueError('HDR color metadata incomplete or unsupported')
    return 'zscale=pin=2020:min='+('2020_ncl' if m=='bt2020nc' else '2020_cl')+':tin='+transfer+':rin='+('limited' if r=='tv' else 'full')+':p=2020:m=gbr:r=full:t=linear:npl=100'

def convert(source,destination,encoder='auto',max_edge=1920,timeout=600,progress=False, source_fd=None, progress_callback=None,max_output_bytes=None):
    if max_output_bytes is not None and (type(max_output_bytes) is not int or max_output_bytes<=0): raise ValueError('Invalid output limit')
    fds=() if source_fd is None else (source_fd,)
    source=Path(source).expanduser().resolve(strict=True) if source_fd is None else Path(f"/proc/self/fd/{source_fd}"); destination=Path(destination).expanduser().absolute()
    if not stat.S_ISREG(source.stat().st_mode): raise ValueError('Input must be a regular local file')
    if destination.exists() or destination.is_symlink(): raise FileExistsError('Output already exists; refusing to overwrite')
    if destination.suffix.lower()!='.mp4': raise ValueError('Output must have .mp4 extension')
    if not 2<=max_edge<=3840 or max_edge%2: raise ValueError('Maximum edge must be even and 2–3840')
    if not 1<=timeout<=3600: raise ValueError('Timeout must be 1–3600 seconds')
    if encoder not in ('auto','cpu','vaapi'): raise ValueError('Unknown encoder')
    if not all(shutil.which(x) for x in ('ffmpeg','ffprobe')): raise RuntimeError('Install ffmpeg first')
    info=probe(source) if not fds else probe(source,fds); stream=video_stream(info)
    if not stream: raise ValueError('No video stream')
    duration=None
    for value in (stream.get('duration'),info.get('format',{}).get('duration')):
        try:
            candidate=float(value)
            if math.isfinite(candidate) and candidate>0: duration=candidate; break
        except (TypeError,ValueError): pass
    if int(stream['width'])*int(stream['height'])>7680*4320: raise ValueError('Video exceeds supported resolution')
    hdr=stream.get('color_transfer') in ('smpte2084','arib-std-b67')
    if stream.get('codec_tag_string','').lower() in ('dvhe','dvh1','dva1','dvav') or any('DOVI' in x.get('side_data_type','').upper() or 'DOLBY VISION' in x.get('side_data_type','').upper() for x in stream.get('side_data_list',[])): raise ValueError('Dolby Vision unsupported')
    if hdr: hdr_filter=hdr_input_filter(stream)
    choices=[]
    if encoder!='cpu': choices=[(d,r) for d,r in devices() if test_gpu(d,r)]
    if encoder!='vaapi': choices.append((None,None))
    if not choices: raise RuntimeError('No working AMD/Intel VA-API H.264 encoder detected')
    # Scale after FFmpeg autorotation; even output dimensions, no upscaling except rounding odd dimensions down.
    scale=f"scale=w='min(iw,{max_edge})':h='min(ih,{max_edge})':force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos"
    if hdr:
        scale += ','+hdr_filter+',format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=mobius:desat=2,zscale=t=bt709:m=bt709:r=limited,format=yuv420p'
    started=time.monotonic(); failures=[]
    with tempfile.TemporaryDirectory(prefix='.image-assistant-video-',dir=destination.parent) as tmp:
        target=Path(tmp)/'converted.mp4'
        for device,driver in choices:
            target.unlink(missing_ok=True)
            cmd=['ffmpeg','-hide_banner','-loglevel','warning' if progress else 'error','-nostdin','-y','-threads','4']
            if progress: cmd+=['-stats']
            if device: cmd+=['-vaapi_device',device]
            cmd+=['-protocol_whitelist','file','-format_whitelist',FORMATS,'-i',str(source),'-map',f'0:{stream["index"]}','-map','0:a:0?','-map_metadata','-1','-map_chapters','-1','-sn','-dn','-filter_threads','2']
            if device: cmd+=['-vf',scale+',format=nv12,hwupload','-c:v','h264_vaapi','-b:v','5M','-maxrate','8M','-bufsize','16M']
            else: cmd+=['-vf',scale+',format=yuv420p','-c:v','libx264','-preset','fast','-crf','22','-maxrate','8M','-bufsize','16M','-threads:v','4']
            if hdr: cmd+=['-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709','-color_range','tv']
            cmd+=['-c:a','aac','-b:a','160k','-ac','2','-movflags','+faststart',str(target)]
            if progress: print('Encoding with '+(driver+' VA-API' if device else 'libx264 CPU'),file=sys.stderr,flush=True)
            try:
                remaining=timeout-(time.monotonic()-started)
                if remaining<=0: raise TimeoutError('Conversion deadline exceeded')
                if progress_callback:
                    enc='vaapi' if device else 'cpu'
                    progress_callback(progress_values({},duration,time.monotonic(),enc))
                    run_with_progress(cmd,remaining,gpu_env(driver) if device else None,fds,progress_callback,duration,enc,max_output_bytes)
                else: run(bounded_command(cmd,max_output_bytes),remaining,gpu_env(driver) if device else None,live=progress,fds=fds)
                if max_output_bytes is not None and target.stat().st_size>=max_output_bytes: raise RuntimeError('Rendition output limit reached')
                out=probe(target); v=video_stream(out)
                if not v or v.get('codec_name')!='h264' or v.get('pix_fmt')!='yuv420p' or max(v['width'],v['height'])>max_edge or target.stat().st_size==0: raise RuntimeError('Output validation failed')
                if hdr and any(v.get(k) != expected for k,expected in {'color_primaries':'bt709','color_transfer':'bt709','color_space':'bt709','color_range':'tv'}.items()): raise RuntimeError('SDR color metadata validation failed')
                if any(s.get('codec_type')=='audio' and s.get('codec_name')!='aac' for s in out['streams']): raise RuntimeError('Unexpected output audio codec')
                if any(s.get('codec_type')=='audio' for s in info['streams']) and not any(s.get('codec_type')=='audio' for s in out['streams']): raise RuntimeError('Audio missing from output')
            except (OSError,RuntimeError,subprocess.TimeoutExpired,TimeoutError) as exc:
                failures.append(type(exc).__name__)
                if progress: print('Encoder failed; '+('trying fallback' if encoder=='auto' and device else 'conversion stopped'),file=sys.stderr)
                continue
            # Atomic publication without replacing any existing path, even if created during conversion.
            os.link(target,destination)
            return {'input_codec':stream.get('codec_name'),'output_codec':'h264','encoder':'vaapi' if device else 'cpu','driver':driver,'width':v['width'],'height':v['height'],'input_bytes':source.stat().st_size,'output_bytes':destination.stat().st_size,'elapsed_seconds':round(time.monotonic()-started,3),'fallback_attempts':len(failures),'nas_uploaded':False,'hdr_to_sdr':hdr}
        raise RuntimeError('All encoder attempts failed: '+', '.join(failures))

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('source',nargs='?'); p.add_argument('destination',nargs='?'); p.add_argument('--encoder',choices=['auto','cpu','vaapi'],default='auto'); p.add_argument('--max-edge',type=int,default=1920); p.add_argument('--timeout',type=int,default=600); p.add_argument('--probe-gpu',action='store_true'); a=p.parse_args()
    if a.probe_gpu: print(json.dumps(inventory(),indent=2)); return
    if not a.source or not a.destination: p.error('source and destination required')
    try:
        print(json.dumps(convert(a.source,a.destination,a.encoder,a.max_edge,a.timeout,True),indent=2))
    except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as exc:
        p.exit(1,f'Conversion failed: {exc}\n')
    except KeyboardInterrupt:
        p.exit(130,'Conversion cancelled\n')

if __name__=='__main__': main()
