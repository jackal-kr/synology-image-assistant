# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded private structured events. No raw requests, filenames or exceptions."""
import fcntl, json, os, re, stat, ipaddress, tempfile, subprocess
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

MAX_BYTES=1024*1024
FILES=5
EVENTS=frozenset('tray_started tray_stopped tray_failed tray_registered tray_registration_failed tray_registration_restored service_failed service_restarted shutdown_requested shutdown_finished core_started core_stopped core_failed gateway_started gateway_stopped browser_connected browser_disconnected browser_rejected request_started request_finished preview_generated source_retained video_requested conversion_started conversion_finished conversion_failed upload_started upload_finished security_route security_certificate security_blocked service_error'.split())
TEXT={
 'operation':{'capability','upload','slice_upload','download','video_upload'},
 'route':{'direct','routed'},
 'component':{'tray','backend'},
 'verification':{'stored_pin','firefox_exception','system_ca','local_first_use'},
 'reason':{'invalid_destination','private_address_required','route_unavailable','route_invalid','route_changed','trust_revoked','certificate_changed','certificate_expired','certificate_not_yet_valid','firefox_mismatch','certificate_untrusted_routed','certificate_inspection_failed','trust_store_failed','invalid_upload','invalid_media','redirect_refused','upload_certificate_failed','transport_failed','request_invalid','conversion_failed','expired_transaction','delivery_uncertain','busy','startup_failed','invalid_origin','shutdown_failed','dbus_name_lost','child_exited','child_shutdown_failed','unexpected_tray_exit'},
 'format':{'JPEG','JPG','PNG','GIF','WEBP','TIFF','BMP','HEIC','HEIF','AVIF','VIDEO','MPO','ICO','RAW'},
 'encoder':{'cpu','vaapi','libx264','h264_vaapi','software','auto'},
}
NUM={'bytes','duration_ms','port','code','output_bytes','count'}

def directory():
    return Path(os.environ.get('XDG_STATE_HOME',Path.home()/'.local/state'))/'synology-image-assistant'/'diagnostics'

def _private(path):
    s=path.lstat()
    if s.st_uid!=os.getuid() or s.st_mode&0o077 or stat.S_ISLNK(s.st_mode): raise ValueError('Unsafe diagnostics path')
    return s

@contextmanager
def _locked(root):
    root.parent.mkdir(mode=0o700,parents=True,exist_ok=True); _private(root.parent)
    root.mkdir(mode=0o700,exist_ok=True); _private(root)
    fd=os.open(root/'lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        _private(root/'lock'); fcntl.flock(fd,fcntl.LOCK_EX); yield
    finally: os.close(fd)

def _fields(fields):
    out={}
    for key,value in fields.items():
        if key in NUM and type(value) is int and 0<=value<2**63: out[key]=value
        elif key in TEXT and isinstance(value,str) and value in TEXT[key]: out[key]=value
        elif key=='detail':
            from failure_reasons import REASONS
            if isinstance(value,str) and value in REASONS: out[key]=value
        elif key=='success' and type(value) is bool: out[key]=value
        elif key in ('destination','gateway','source') and isinstance(value,str):
            try: out[key]=str(ipaddress.IPv4Address(value))
            except ValueError: pass
        elif key=='interface' and isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,15}',value): out[key]=value
    return out

def event(name,**fields):
    if name not in EVENTS: return
    row={'time':datetime.now(timezone.utc).isoformat(timespec='milliseconds'),'event':name,**_fields(fields)}
    line=(json.dumps(row,separators=(',',':'))+'\n').encode()
    root=directory()
    try:
        with _locked(root):
            path=root/'events.jsonl'
            for i in range(FILES):
                p=root/('events.jsonl' if i==0 else f'events.jsonl.{i}')
                if p.exists() or p.is_symlink():
                    if not stat.S_ISREG(_private(p).st_mode): raise ValueError('Unsafe log file')
            if path.exists() and path.stat().st_size+len(line)>MAX_BYTES:
                for i in range(FILES-1,0,-1):
                    old=root/('events.jsonl' if i==1 else f'events.jsonl.{i-1}')
                    if old.exists(): os.replace(old,root/f'events.jsonl.{i}')
            fd=os.open(path,os.O_WRONLY|os.O_APPEND|os.O_CREAT|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'ab') as f: f.write(line)
    except (OSError,ValueError):
        # A logging failure must never weaken authorization or break processing.
        print('Diagnostic log unavailable; check private state directory permissions',flush=True)

def record_restart(component):
    """Record systemd's restart count without exposing invocation identifiers."""
    units={'backend':'synology-image-assistant.service','tray':'synology-image-assistant-tray.service'}
    if component not in units: return
    try:
        result=subprocess.run(['systemctl','--user','show',units[component],'-p','NRestarts','--value'],capture_output=True,text=True,timeout=2,check=True)
        count=int(result.stdout.strip())
    except (OSError,ValueError,subprocess.SubprocessError): return
    if count>0: event('service_restarted',component=component,count=count)


def clear_logs():
    """Remove only retained diagnostic event files under the writer's lock."""
    root=directory()
    if not root.exists() and not root.is_symlink(): return
    with _locked(root):
        paths=[]
        for i in range(FILES):
            path=root/('events.jsonl' if i==0 else f'events.jsonl.{i}')
            if not path.exists() and not path.is_symlink(): continue
            if not stat.S_ISREG(_private(path).st_mode): raise ValueError('Unsafe log file')
            paths.append(path)
        for path in paths: path.unlink()


def export_text():
    root=directory()
    if not root.exists(): return 'No diagnostic events recorded yet.\n'
    try:
        with _locked(root):
            rows=[]
            for i in reversed(range(FILES)):
                path=root/('events.jsonl' if i==0 else f'events.jsonl.{i}')
                if not path.exists() and not path.is_symlink(): continue
                s=_private(path)
                if not stat.S_ISREG(s.st_mode) or s.st_size>MAX_BYTES: raise ValueError('Invalid diagnostic file')
                with path.open() as f:
                    for line in f:
                        try: row=json.loads(line)
                        except ValueError: continue
                        if not isinstance(row,dict) or not isinstance(row.get('event'),str) or row.get('event') not in EVENTS: continue
                        timestamp=row.get('time','')
                        try: timestamp=datetime.fromisoformat(timestamp).isoformat()
                        except (TypeError,ValueError): continue
                        clean={'time':timestamp,'event':row['event'],**_fields(row)}
                        if clean['event']=='upload_finished' and clean.get('success') is False:
                            clean['guidance']={2025:'Delivery was not confirmed. Resolve any preceding security or connection error, then request regeneration in Synology Photos using a fresh transaction.',2023:'Delivery outcome is uncertain; inspect Synology Photos before retrying. The assistant does not automatically replay uncertain writes.',2026:'The video engine is busy. Retry when idle.'}.get(clean.get('code'),'Check the preceding diagnostic events and NAS connectivity.')
                        if clean['event']=='security_blocked':
                            from local_policy import MESSAGES
                            if clean.get('reason') in MESSAGES: clean['guidance']=MESSAGES[clean['reason']]
                        rows.append(json.dumps(clean,ensure_ascii=True))
            return '\n'.join(rows)+'\n' if rows else 'No diagnostic events recorded yet.\n'
    except (OSError,ValueError): return 'Diagnostic log unavailable; check private state directory permissions.\n'


def write_report(path, text):
    """Export into a private file, replacing the chosen path atomically."""
    path=Path(path)
    fd,tmp=tempfile.mkstemp(prefix='.image-assistant-report-',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f: f.write(text)
        os.replace(tmp,path)
    finally: Path(tmp).unlink(missing_ok=True)
