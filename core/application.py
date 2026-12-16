#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Application core; video delivery requires private-network and certificate validation."""
import asyncio, argparse, base64, json, os, signal, socketserver, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from transfer import Transfers
from ledger import record_preview, media_name, record_failure
from failure_reasons import safe_reason, run_private

from capabilities import capabilities
from diagnostics import event as diagnostic
FAIL={'success':False,'code':9001,'reason':'Unsupported or invalid conversion request'}
WORKER=Path(__file__).parent/'media'/'media_worker.py'
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*_): pass
    def setup(self):
        super().setup(); self.connection.settimeout(15)
    def preview(self,f,meta):
        with self.server.workers:
            started=time.monotonic()
            p=subprocess.Popen([sys.executable,str(WORKER),'dataurl','--fd',str(f.fileno())],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,pass_fds=(f.fileno(),),start_new_session=True)
            try: out,err=p.communicate(timeout=180)
            except subprocess.TimeoutExpired:
                try: os.killpg(p.pid,signal.SIGKILL)
                except ProcessLookupError: pass
                p.communicate(); raise ValueError("Preview worker timed out") from None
            if p.returncode or len(out)>32*1024**2:
                reason='Preview resource limit or decoder failure'
                for line in err.decode(errors='replace').splitlines():
                    if line.startswith('Preview failure: '): reason=safe_reason(line[17:],reason)
                raise ValueError(reason)
            result=json.loads(out); fmt=result.pop('_decoded_format',None); result['success']=True
            if self.server.delivery:
                try: record_preview(self.server.delivery.db,fmt,media_name(meta),os.fstat(f.fileno()).st_size,time.monotonic()-started)
                except Exception: print('Preview history write failed',flush=True)
            diagnostic('preview_generated',format=str(fmt).upper(),bytes=os.fstat(f.fileno()).st_size,duration_ms=int((time.monotonic()-started)*1000),success=True)
            print('Preview generated; NAS persistence not confirmed',flush=True)
        return result
    def do_GET(self):
        if self.path != '/control/status': self.send_error(404); return
        self.reply(self.server.admission.status())
    def reply(self,result,status=200):
        data=json.dumps(result).encode(); self.send_response(status); self.send_header('Content-Length',str(len(data))); self.end_headers(); self.wfile.write(data)
    def do_POST(self):
        if self.path == '/control/clear_completed_history':
            try:
                from ledger import clear_completed_history
                clear_completed_history(self.server.delivery.db)
                self.reply({'success':True})
            except Exception as exc:
                print('History clear failed:', type(exc).__name__, flush=True)
                self.reply({'success':False,'reason':'History clear failed'},409)
            return
        if self.path == '/control/reset_statistics':
            try:
                from preferences import reset_statistics
                reset_statistics(self.server.delivery.db); self.reply({'success':True})
            except Exception: self.reply({'success':False,'reason':'Statistics reset failed'},409)
            return
        if self.path in ('/control/pause','/control/resume'):
            self.reply(self.server.admission.set_paused(self.path.endswith('/pause'))); return
        if self.path == '/request' and self.headers.get('X-Event') != 'capability':
            if not self.server.admission.enter():
                self.reply({'success':False,'code':2026,'reason':'Processing paused'}); return
            try: self.handle_post()
            finally: self.server.admission.leave()
        else: self.handle_post()
    def handle_post(self):
        if self.path=='/control/discard':
            try:
                n=int(self.headers['Content-Length'])
                if not 0<n<=1024 or self.server.delivery is None: raise ValueError('Control unavailable')
                result=self.server.delivery.discard(json.loads(self.rfile.read(n))['id']); status=200
            except (ValueError,TypeError,KeyError,OSError) as exc:
                result={'success':False,'reason':str(exc) if isinstance(exc,ValueError) and str(exc) in ('Invalid job ID','Video engine busy; try when idle','Job is not discardable','Control unavailable') else 'Local cleanup failed'}; status=409
            data=json.dumps(result).encode(); self.send_response(status); self.send_header('Content-Length',str(len(data))); self.end_headers(); self.wfile.write(data); return
        result=FAIL; meta={}; event=None
        try:
            if self.path!='/request': raise ValueError()
            size=int(self.headers['Content-Length']); encoded=self.headers['X-Metadata']
            if not 0<=size<=32*1024**2 or len(encoded)>16384: raise ValueError()
            meta=json.loads(base64.b64decode(encoded,validate=True)); event=self.headers['X-Event']
            if not isinstance(meta,dict): raise ValueError()
            if event=='capability' and size==0: result=dict(self.server.capabilities)
            elif event=="slice_upload" and self.server.delivery and meta.get("keepFile") is True and type(meta.get("convertThumbnail")) is bool:
                info=meta.get("sliceInfo")
                _,token=self.server.transfers.receive(self.rfile,size,info,retain=True)
                result={"success":True,"tempFileName":token}
                diagnostic('source_retained',bytes=size)
                if meta['convertThumbnail'] and (not info or info.get('lastSlice') is True or 'totalSize' in info):
                    f,n=self.server.transfers.claim_ready(token)
                    try:
                        result=self.preview(f,meta)
                        result['tempFileName']=self.server.transfers.retain_download(f,n); f=None
                    finally:
                        if f is not None: self.server.transfers.release(f)
            elif event in ('upload','slice_upload') and meta.get('convertThumbnail') is True and meta.get('keepFile',False) is False:
                f,token=self.server.transfers.receive(self.rfile,size,meta.get('sliceInfo') if event=='slice_upload' else None)
                if f is None: result={'success':True,'tempFileName':token}
                else:
                    try: result=self.preview(f,meta)
                    finally: self.server.transfers.release(f)
            elif event=='download' and self.server.delivery and not self.server.delivery.request_trust and size==0:
                from download import fetch, validate_url
                if type(meta.get('convertThumbnail')) is not bool or type(meta.get('keepFile')) is not bool or not (meta['convertThumbnail'] or meta['keepFile']): raise ValueError('Invalid download flags')
                try: validate_url(meta['downloadUrl'],self.server.delivery.endpoint)
                except ValueError:
                    print('Download refused: URL outside approved NAS read API contract',flush=True); raise
                f=self.server.transfers.allocate_download()
                try:
                    n=run_private(fetch(meta['downloadUrl'],self.server.delivery.endpoint,self.server.delivery.tls,f,self.server.transfers))
                    result=self.preview(f,meta) if meta['convertThumbnail'] else {'success':True}
                    if meta['keepFile']:
                        result['tempFileName']=self.server.transfers.retain_download(f,n); f=None
                finally:
                    if f is not None: self.server.transfers.release(f)
            elif event=='video_upload' and self.server.delivery and size==0:
                try: self.server.delivery.validate(meta)
                except (ValueError,TypeError,KeyError):
                    if hasattr(self.server.delivery.request_trust,'warn'): self.server.delivery.request_trust.warn('Video delivery blocked: invalid Synology upload request.')
                    raise
                try: f=self.server.transfers.claim(meta['tempFileName'],meta['fileSize'])
                except (ValueError,TypeError,KeyError,OSError):
                    if hasattr(self.server.delivery.request_trust,'warn'): self.server.delivery.request_trust.warn('Video delivery blocked: invalid retained media.')
                    raise
                try: result=self.server.delivery.process(meta,f)
                finally: self.server.transfers.release(f)
            elif event=='video_upload': result={'success':False,'code':2023,'reason':'NAS delivery is disabled in this milestone'}
        except Exception as exc:
            # Never log exception repr, traceback, request headers, or authenticated URLs.
            reason=safe_reason(str(exc)) if isinstance(exc,ValueError) else 'Invalid media request'
            diagnostic('request_finished',operation=event,success=False,reason='request_invalid',detail=reason)
            result=dict(FAIL); print('Request failed: '+reason+' ('+type(exc).__name__+')',flush=True)
            if self.server.delivery and event in ('download','upload','slice_upload') and isinstance(meta,dict):
                try: record_failure(self.server.delivery.db,media_name(meta),reason)
                except Exception: print('Preview history write failed',flush=True)
        try:
            data=json.dumps(result,separators=(',',':')).encode(); self.send_response(200); self.send_header('Content-Length',str(len(data))); self.end_headers(); self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError): pass
class Admission:
    def __init__(self):
        self.lock=threading.Lock(); self.paused=False; self.active=0
    def enter(self):
        with self.lock:
            if self.paused: return False
            self.active+=1; return True
    def leave(self):
        with self.lock: self.active-=1
    def status(self):
        with self.lock: return {'success':True,'paused':self.paused,'active':self.active}
    def set_paused(self,value):
        with self.lock:
            self.paused=value
            return {'success':True,'paused':self.paused,'active':self.active}
class Server(socketserver.ThreadingMixIn,socketserver.UnixStreamServer):
    daemon_threads=False
    def __init__(self,*args):
        self.admission=Admission(); self.slots=threading.BoundedSemaphore(8); super().__init__(*args)
    def handle_error(self,request,address):
        print("Private core request failed",flush=True)
    def process_request(self,request,address):
        if not self.slots.acquire(blocking=False): self.shutdown_request(request); return
        try: super().process_request(request,address)
        except BaseException: self.slots.release(); raise
    def process_request_thread(self,*args):
        try: super().process_request_thread(*args)
        finally: self.slots.release()
def main():
    parser=argparse.ArgumentParser(); parser.add_argument('socket',type=Path); parser.add_argument('--spool',type=Path); a=parser.parse_args()
    parent=a.socket.parent
    if parent.stat().st_uid!=os.getuid() or parent.stat().st_mode&0o077: raise SystemExit('Private socket directory required')
    spool=a.spool or parent
    if spool.stat().st_uid!=os.getuid() or spool.stat().st_mode&0o077: raise SystemExit('Private spool directory required')
    os.umask(0o077)
    with Server(str(a.socket),Handler) as server:
        server.delivery=None
        if os.environ.get("ASSISTANT_MODE")=="delivery":
            from delivery import Delivery
            from local_policy import LocalRequestTrust
            from preferences import directory
            state=Path(os.environ["ASSISTANT_STATE"])
            trust=LocalRequestTrust(directory(),state,os.environ.get("ASSISTANT_ENDPOINT"))
            server.delivery=Delivery(state,None,request_trust=trust)
        from control import publish
        from preferences import private
        state=Path(os.environ["ASSISTANT_STATE"]) if os.environ.get("ASSISTANT_STATE") else (server.delivery.root if server.delivery else None)
        if state is not None:
            state.mkdir(mode=0o700,parents=True,exist_ok=True); private(state)
            publish(state,a.socket.absolute())
        server.capabilities=capabilities(server.delivery is not None)
        server.capabilities["featureDownload"]=False # Not emitted by Firefox extension 1.0.33
        os.environ["ASSISTANT_IMAGE_LOCK"]=str(spool/"image.lock")
        server.transfers=Transfers(spool); server.workers=threading.BoundedSemaphore(server.delivery.preferences['preview_workers'] if server.delivery else 2)
        signal.signal(signal.SIGTERM,lambda *_: threading.Thread(target=server.shutdown,daemon=True).start())
        diagnostic('core_started')
        try: server.serve_forever()
        finally:
            diagnostic('core_stopped'); server.server_close(); server.transfers.close(); a.socket.unlink(missing_ok=True)
            if state is not None: (state/'control.json').unlink(missing_ok=True)
            if server.delivery: server.delivery.lockfile.close()
if __name__=='__main__':
    try: main()
    except Exception:
        diagnostic('core_failed',reason='startup_failed')
        raise SystemExit('Private core startup or shutdown failed; check configuration and permissions') from None
