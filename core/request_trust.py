# SPDX-License-Identifier: GPL-3.0-or-later
"""Request-derived destinations. Never contact an unapproved destination.
Only endpoint, timestamp and opaque nonce cross the private approval channel.
"""
import json, os, secrets, tempfile, time, threading, fcntl
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit
from preferences import private
from trust import endpoint_check, tls_policy, fingerprint


def endpoint_for(url):
    if not isinstance(url,str) or len(url)>8192 or '\\' in url or any(ord(c)<33 or ord(c)==127 for c in url):
        raise ValueError('Invalid destination')
    p=urlsplit(url)
    if p.fragment or p.username or p.password or '@' in p.netloc:
        raise ValueError('Invalid destination')
    endpoint_check(p._replace(query='',fragment='').geturl())
    host=p.hostname
    if not host or not host.isascii() or '%' in host or host.endswith('.'):
        raise ValueError('Invalid destination host')
    host='['+host+']' if ':' in host else host
    return endpoint_check(f'https://{host}{":"+str(p.port) if p.port and p.port!=443 else ""}/webapi/entry.cgi')


def read_private(path, default=None):
    if not path.exists() and not path.is_symlink(): return default
    private(path.parent); private(path)
    if not path.is_file() or path.stat().st_size>65536: raise ValueError('Invalid private approval file')
    return json.loads(path.read_text())


def atomic(path,data):
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True); private(path.parent)
    if path.is_symlink(): raise ValueError('Invalid approval path')
    fd,tmp=tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,'w') as f: json.dump(data,f); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally: Path(tmp).unlink(missing_ok=True)


@contextmanager
def store_lock(root):
    root=Path(root); root.mkdir(mode=0o700,parents=True,exist_ok=True); private(root)
    fd=os.open(root/'destinations.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        private(root/'destinations.lock'); fcntl.flock(fd,fcntl.LOCK_EX); yield
    finally: os.close(fd)


def records_for(config):
    config=Path(config); records=read_private(config/'destinations.json',{})
    legacy=read_private(config/'service.json',{}).get('endpoint')
    if legacy:
        ep=endpoint_for(legacy)
        if ep not in records:
            pins=read_private(config/'trust.json',{})
            records[ep]=next((pin for key,pin in pins.items() if endpoint_for(key)==ep),'system')
    return records


def save_destination(config,endpoint,record,expected):
    config=Path(config); endpoint=endpoint_for(endpoint)
    if record not in ('system','forgotten'): record=fingerprint(record)
    with store_lock(config):
        current=records_for(config)
        if current.get(endpoint)!=expected: raise ValueError('Trust record changed; reopen approval')
        path=config/'destinations.json'; records=read_private(path,{})
        if len(records)>=128 and endpoint not in records: raise ValueError('Destination limit')
        records[endpoint]=record; atomic(path,records)


def observe(state,endpoint,changed=False):
    state=Path(state); endpoint=endpoint_for(endpoint)
    with store_lock(state):
        path=state/'observed-destinations.json'; entries=read_private(path,{})
        old=entries.get(endpoint,{})
        entries[endpoint]={'seen':time.time(),'changed':bool(changed or old.get('changed'))}
        entries=dict(sorted(entries.items(),key=lambda item:item[1]['seen'],reverse=True)[:64]); atomic(path,entries)


def visible_destinations(observed, pending=None):
    """Only validated delivery destinations, never browser certificate history."""
    entries=set(observed)
    active=pending['endpoint'] if pending else None
    if active: entries.add(active)
    return sorted(entries,key=lambda ep:(ep!=active,-observed.get(ep,{}).get('seen',0),ep))


def clear_warning(state,endpoint):
    state=Path(state)
    with store_lock(state):
        path=state/'observed-destinations.json'; entries=read_private(path,{})
        if endpoint in entries:
            entries[endpoint]['changed']=False; atomic(path,entries)


class RequestTrust:
    def __init__(self,config,state,legacy=None):
        self.config=Path(config); self.state=Path(state); self.legacy=endpoint_for(legacy) if legacy else None; self.legacy_raw=legacy
        self.pending=self.state/'destination-request.json'; self.response=self.state/'destination-response.json'
        self.lock=threading.Lock(); self.last_prompt=None
    def policy(self,endpoint):
        records=read_private(self.config/'destinations.json',{})
        if endpoint in records:
            record=records[endpoint]
            if record=='forgotten': return None
            if record=='system': return tls_policy(endpoint)
            import aiohttp
            return aiohttp.Fingerprint(bytes.fromhex(fingerprint(record)))
        if endpoint==self.legacy:
            path=self.config/'trust.json'
            # Preserve the old exact spelling for existing pins (including :443).
            records=read_private(path,{})
            for key,pin in records.items():
                if endpoint_for(key)==endpoint:
                    import aiohttp
                    return aiohttp.Fingerprint(bytes.fromhex(fingerprint(pin)))
            return tls_policy(endpoint)
        return None
    def authorize(self,endpoint,timeout=75):
        endpoint=endpoint_for(endpoint)
        observe(self.state,endpoint)
        policy=self.policy(endpoint)
        if policy is not None: return policy
        if not self.lock.acquire(False): raise ValueError('Destination approval pending')
        try:
            policy=self.policy(endpoint)
            if policy is not None: return policy
            if self.last_prompt is not None and time.monotonic()-self.last_prompt<90: raise ValueError('Destination approval cooldown')
            self.last_prompt=time.monotonic(); nonce=secrets.token_hex(16)
            atomic(self.pending,{'endpoint':endpoint,'nonce':nonce,'expires':time.time()+timeout})
            until=time.monotonic()+timeout
            while time.monotonic()<until:
                response=read_private(self.response,{})
                if response.get('nonce')==nonce:
                    if response.get('approved') is True:
                        policy=self.policy(endpoint)
                        if policy is not None: return policy
                    raise ValueError('Destination not approved')
                time.sleep(.25)
            raise ValueError('Destination approval timed out')
        finally:
            self.pending.unlink(missing_ok=True); self.response.unlink(missing_ok=True); self.lock.release()


def pending_request(state):
    p=read_private(Path(state)/'destination-request.json',{})
    if not p or p.get('expires',0)<=time.time(): return None
    if endpoint_for(p['endpoint'])!=p['endpoint']: raise ValueError('Invalid approval endpoint')
    return p


def respond(config,state,request,approved,record=None):
    if pending_request(state)!=request: return False
    if approved:
        if record!='system': record=fingerprint(record)
        save_destination(config,request['endpoint'],record,records_for(config).get(request['endpoint']))
        clear_warning(state,request['endpoint'])
    atomic(Path(state)/'destination-response.json',{'nonce':request['nonce'],'approved':bool(approved)})
    return True
