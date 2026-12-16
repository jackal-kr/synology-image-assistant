# SPDX-License-Identifier: GPL-3.0-or-later
"""Persistent ledger and explicitly approved, request-derived HTTPS destinations."""
import asyncio, fcntl, hashlib, json, os, re, secrets, shutil, sqlite3, ssl, threading, time
from pathlib import Path
from contextlib import contextmanager
from urllib.parse import urlsplit, parse_qsl
from media.video_engine import convert
from trust import tls_policy, endpoint_matches
from ledger import migrate, media_name
from failure_reasons import run_private
from diagnostics import event

API='SYNO.FotoTeam.Upload.ConvertedFile'
LIMIT=512*1024**2
UPLOAD_IDLE_SECONDS=60
RESPONSE_SECONDS=180
UPLOAD_TOTAL_SECONDS=600
class Delivery:
    def __init__(self, root, endpoint, ca=None, trust_file=None, request_trust=None):
        import aiohttp
        self.root=Path(root); self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
        if self.root.is_symlink() or self.root.stat().st_uid!=os.getuid() or self.root.stat().st_mode&0o077: raise ValueError('Private state directory required')
        self.lockfile=(self.root/'lock').open('a'); fcntl.flock(self.lockfile,fcntl.LOCK_EX|fcntl.LOCK_NB)
        from preferences import load
        self.preferences=load(); self.endpoint=endpoint; self.request_trust=request_trust; p=urlsplit(endpoint or "")
        if not request_trust and (p.scheme!='https' or not p.hostname or p.username or p.password or p.query or p.fragment or p.path!='/webapi/entry.cgi'): raise ValueError('Explicit HTTPS entry.cgi endpoint required')
        self.tls=None if request_trust else tls_policy(endpoint,ca,trust_file); self.mutex=threading.Lock()
        self.db=self.root/'jobs.sqlite3'
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            migrate(db)
            from ledger import prune_history
            prune_history(db)
            # Record recovery transitions, including crashes before publication.
            rows=db.execute('SELECT id,status,output_bytes FROM jobs').fetchall()
            for key,status,size in rows:
                if not re.fullmatch(r'[0-9a-f]{64}',key): raise ValueError('Invalid ledger job ID')
                path=self.root/(key+'.mp4')
                new=status
                if status=='uploading': new='uncertain'
                elif status=='converting': new='conversion_failed'
                if new in ('confirmed','conversion_failed','cancelled','discarded_uncertain'):
                    path.unlink(missing_ok=True)
                elif new=='waiting' and (path.is_symlink() or not path.is_file() or path.stat().st_size!=size):
                    new='missing'
                # An uncertain delivery remains uncertain even if its local file is gone.
                if new!=status:
                    now=time.time()
                    db.execute('UPDATE jobs SET status=?,updated=? WHERE id=?',(new,now,key))
                    db.execute('INSERT INTO events(job_id,status,at) VALUES(?,?,?)',(key,new,now))
            known={r[0] for r in rows}
        # Preserve unexpected files for manual inspection; never silently upload or delete them.
        for path in self.root.glob('*.mp4'):
            if path.stem not in known:
                print('Recovery: untracked rendition retained',flush=True)
        # Only private converter work directories created by this application.
        for p in self.root.glob('.image-assistant-video-*'):
            if p.is_dir() and not p.is_symlink(): shutil.rmtree(p)
    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.db,timeout=10)
        try:
            with db: yield db
        finally: db.close()
    def destination(self,m):
        from request_trust import endpoint_for
        return endpoint_for(m['apiURL']) if self.request_trust else self.endpoint
    def validate(self,m):
        p=urlsplit(m['apiURL']); q=parse_qsl(p.query,strict_parsing=True,max_num_fields=4); form=m['formData']
        if any(ord(c)<33 or ord(c)==127 for c in m['apiURL']) or not endpoint_matches(m['apiURL'],self.destination(m)) or len(q)!=4 or dict(q).keys()!={'api','method','version','tid'}: raise ValueError('Endpoint mismatch')
        q=dict(q)
        if (q['api'],q['method'],q['version'])!=(API,'upload','3') or not q['tid'] or len(q['tid'])>4096: raise ValueError('API mismatch')
        if set(form)!={'api','method','version','unit_id','_dataField'} or (form['api'],form['method'],form['version'],form['_dataField'])!=(API,'upload',3,'film_h264') or type(form['version']) is not int: raise ValueError('Form mismatch')
        if type(form['unit_id']) is not int or not 0<form['unit_id']<2**63 or type(m['fileSize']) is not int or not 0<m['fileSize']<=2*1024**3 or m['excludeVideoCodecs']!=['h264']: raise ValueError('Invalid video contract')
        return form
    def state(self,key,status,**kw):
        with self.connect() as db:
            db.execute('UPDATE jobs SET status=?,updated=?,history_hidden=0 WHERE id=?',(status,time.time(),key))
            db.execute('INSERT INTO events(job_id,status,at) VALUES(?,?,?)',(key,status,time.time()))
            for field in ('output_bytes','encoder','conversion_seconds','delivery_seconds','failure_code'):
                if field in kw: db.execute(f'UPDATE jobs SET {field}=? WHERE id=?',(kw[field],key))
    def process(self,m,f):
        form=self.validate(m); unit=form['unit_id']; size=m['fileSize']; endpoint=self.destination(m)
        if os.fstat(f.fileno()).st_size!=size: raise ValueError('Size mismatch')
        event('video_requested',bytes=size)
        if not self.mutex.acquire(False):
            event('upload_finished',success=False,reason='busy',code=2026); return {'success':False,'code':2026}
        try:
            try: tls=self.request_trust.authorize(endpoint) if self.request_trust else self.tls
            except (ValueError,OSError): return {'success':False,'code':2025,'reason':'NAS destination security check failed'}
            h=hashlib.sha256(); f.seek(0)
            while chunk:=f.read(1024**2): h.update(chunk)
            key=hashlib.sha256(json.dumps([endpoint,unit,size,h.hexdigest(),'alpha3-v1']).encode()).hexdigest()
            with self.connect() as db:
                # Preserve the identity of older jobs created with an explicit :443 or noncanonical host spelling.
                if self.request_trust and self.request_trust.legacy==endpoint and self.request_trust.legacy_raw!=endpoint:
                    old_key=hashlib.sha256(json.dumps([self.request_trust.legacy_raw,unit,size,h.hexdigest(),'alpha3-v1']).encode()).hexdigest()
                    if db.execute('SELECT 1 FROM jobs WHERE id=?',(old_key,)).fetchone(): key=old_key
                path=self.root/(key+'.mp4')
                db.execute('UPDATE jobs SET endpoint=? WHERE id=? AND endpoint IS NULL',(endpoint,key))
                row=db.execute('SELECT status,transaction_hash FROM jobs WHERE id=?',(key,)).fetchone()
                tid_hash=hashlib.sha256(dict(parse_qsl(urlsplit(m['apiURL']).query))['tid'].encode()).hexdigest()
                if row and row[0] in ('waiting','cancelled') and row[1]==tid_hash: return {'success':False,'code':2025}
                if row and row[0]=='confirmed': return {'success':True}
                if row and row[0] in ('uncertain','missing','discarded_uncertain'): return {'success':False,'code':2023}
                if db.execute("SELECT 1 FROM jobs WHERE unit=? AND id!=? AND (endpoint=? OR endpoint IS NULL) AND status IN ('uncertain','uploading','discarded_uncertain','missing')",(unit,key,endpoint)).fetchone(): return {'success':False,'code':2023}
                if (not row or row[0]!='waiting') and (sum(p.stat().st_size for p in self.root.glob('*.mp4'))+LIMIT>self.preferences['cache_gib']*1024**3 or shutil.disk_usage(self.root).free<LIMIT+256*1024**2): return {'success':False,'code':2026}
                if not row: db.execute('INSERT INTO jobs(id,unit,source_bytes,status,updated,created,endpoint) VALUES(?,?,?,?,?,?,?)',(key,unit,size,'converting',time.time(),time.time(),endpoint))
                if media_name(m): db.execute('UPDATE jobs SET filename=? WHERE id=?',(media_name(m),key))
            if row and row[0]=='waiting':
                with self.connect() as db: expected=db.execute('SELECT output_bytes FROM jobs WHERE id=?',(key,)).fetchone()[0]
                if path.is_symlink() or not path.is_file() or path.stat().st_size!=expected:
                    self.state(key,'missing',failure_code=2023); return {'success':False,'code':2023}
            if not row or row[0]!='waiting':
                self.state(key,'converting'); event('conversion_started',bytes=size)
                try:
                    started=time.monotonic()
                    def report(progress):
                        try:
                            with self.connect() as db:
                                db.execute("UPDATE jobs SET encoder=?,conversion_percent=?,conversion_speed=?,conversion_elapsed=?,conversion_eta=? WHERE id=? AND status='converting'",(progress['encoder'],progress['percent'],progress['speed'],progress['elapsed'],progress['eta'],key))
                        except sqlite3.Error: pass # Telemetry must not interrupt conversion.
                    report(dict(encoder=None,percent=None,speed=None,elapsed=0,eta=None))
                    r=convert(None,path,source_fd=f.fileno(),timeout=600,encoder=self.preferences['encoder'],progress_callback=report,max_output_bytes=LIMIT)
                    if path.stat().st_size>LIMIT: raise ValueError('Rendition too large')
                    with path.open('rb') as out: os.fsync(out.fileno())
                    d=os.open(self.root,os.O_DIRECTORY); os.fsync(d); os.close(d)
                    self.state(key,'waiting',output_bytes=r['output_bytes'],encoder=r['encoder'],conversion_seconds=time.monotonic()-started)
                    event('conversion_finished',encoder=r['encoder'],output_bytes=r['output_bytes'],duration_ms=int((time.monotonic()-started)*1000),success=True)
                    print('Video converted:',unit,r['encoder'],r['output_bytes'],flush=True)
                except Exception:
                    event('conversion_failed',reason='conversion_failed',code=2022); self.state(key,'conversion_failed',failure_code=2022); path.unlink(missing_ok=True); return {'success':False,'code':2022}
            with self.connect() as db:
                db.execute("UPDATE jobs SET status='uploading',transaction_hash=?,updated=?,upload_bytes=0,upload_rate=0 WHERE id=?",(tid_hash,time.time(),key))
                db.execute("INSERT INTO events(job_id,status,at) VALUES(?,'uploading',?)",(key,time.time()))
            started=time.monotonic()
            event('upload_started',bytes=path.stat().st_size)
            try: code=run_private(self.send(m,path,tls=tls))
            except Exception: code=2023
            event('upload_finished',success=code==0,code=code,duration_ms=int((time.monotonic()-started)*1000))
            if code==0:
                self.state(key,'confirmed',delivery_seconds=time.monotonic()-started,failure_code=None); path.unlink(missing_ok=True); print('NAS API confirmed:',unit,flush=True); return {'success':True}
            self.state(key,'waiting' if code==2025 else 'uncertain',delivery_seconds=time.monotonic()-started,failure_code=code); print('Delivery not confirmed:',unit,code,flush=True); return {'success':False,'code':code}
        finally: self.mutex.release()
    def discard(self,key):
        """Discard local rendition only, never assert NAS absence or revoke authorization."""
        if not isinstance(key,str) or not re.fullmatch(r'[0-9a-f]{64}',key): raise ValueError('Invalid job ID')
        if not self.mutex.acquire(False): raise ValueError('Video engine busy; try when idle')
        try:
            with self.connect() as db:
                row=db.execute('SELECT status FROM jobs WHERE id=?',(key,)).fetchone()
                if not row or row[0] not in ('waiting','uncertain','missing'): raise ValueError('Job is not discardable')
                status='cancelled' if row[0]=='waiting' else 'discarded_uncertain'
                # Commit state first. Startup removes a file left by a crash after commit.
                db.execute('UPDATE jobs SET status=?,updated=?,history_hidden=0 WHERE id=?',(status,time.time(),key))
                db.execute('INSERT INTO events(job_id,status,at) VALUES(?,?,?)',(key,status,time.time()))
            (self.root/(key+'.mp4')).unlink(missing_ok=True)
            return {'success':True,'status':status}
        finally: self.mutex.release()
    async def send(self,m,path,*,tls=None):
        import aiohttp
        form=self.validate(m)
        if self.request_trust and hasattr(self.request_trust,'recheck'):
            try: self.request_trust.recheck(self.destination(m),tls)
            except (ValueError,OSError): return 2025
        boundary='----ImageAssistant'+secrets.token_hex(24)
        prefix=''.join(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{form[k]}\r\n' for k in ('api','method','version','unit_id'))
        prefix+=(f'--{boundary}\r\nContent-Disposition: form-data; name="film_h264"; filename="converted.mp4"\r\nContent-Type: video/mp4\r\n\r\n'); prefix=prefix.encode(); suffix=f'\r\n--{boundary}--\r\n'.encode(); size=path.stat().st_size
        last=time.monotonic(); start=last; key=path.stem
        body_finished=None
        async def body():
            nonlocal last, body_finished
            yield prefix
            sent=0; report=start
            with path.open('rb') as f:
                while chunk:=f.read(256*1024):
                    yield chunk; sent+=len(chunk); last=time.monotonic()
                    if last-report>=1 or sent==size:
                        rate=sent/max(last-start,.001)
                        with self.connect() as db: db.execute("UPDATE jobs SET upload_bytes=?,upload_rate=? WHERE id=? AND status='uploading'",(sent,rate,key))
                        print(f'Upload transport: {sent}/{size} bytes, {rate/1048576:.2f} MiB/s',flush=True); report=last
            yield suffix
            body_finished=time.monotonic()
        async def request():
            async with aiohttp.ClientSession(trust_env=False,connector=aiohttp.TCPConnector(ssl=tls if tls is not None else self.tls),timeout=aiohttp.ClientTimeout(total=UPLOAD_TOTAL_SECONDS,connect=15,sock_read=RESPONSE_SECONDS)) as s:
                async with s.post(m['apiURL'],data=body(),headers={'Content-Type':'multipart/form-data; boundary='+boundary,'Content-Length':str(len(prefix)+size+len(suffix))},allow_redirects=False) as r:
                    if 300<=r.status<400 and hasattr(self.request_trust,'warn'): self.request_trust.warn('Video delivery blocked: redirect refused.')
                    if r.status!=200:
                        event('upload_finished',success=False,code=r.status,reason='transport_failed'); return 2023
                    data=bytearray()
                    async for chunk in r.content.iter_chunked(8192):
                        data.extend(chunk)
                        if len(data)>65536: return 2023
                    j=json.loads(data)
                    if j.get('success') is True: return 0
                    if j.get('success') is False and j.get('error',{}).get('code')==119:
                        event('upload_finished',success=False,code=2025,reason='expired_transaction'); return 2025
                    return 2023
        task=asyncio.create_task(request())
        try:
            while not task.done():
                await asyncio.wait({task},timeout=1)
                if not task.done():
                    now=time.monotonic()
                    if body_finished is None and now-last>UPLOAD_IDLE_SECONDS: return 2023
                    if body_finished is not None and now-body_finished>RESPONSE_SECONDS: return 2023
            try: return task.result()
            except (aiohttp.ServerFingerprintMismatch, aiohttp.ClientConnectorCertificateError):
                if self.request_trust:
                    if hasattr(self.request_trust,'warn'): self.request_trust.warn('Video delivery blocked: NAS certificate verification failed.')
                print('NAS certificate verification failed',flush=True)
                return 2025
            except aiohttp.ClientConnectorError:
                event('upload_finished',success=False,code=2025,reason='transport_failed'); return 2025
        finally:
            if not task.done(): task.cancel()
            await asyncio.gather(task,return_exceptions=True)
