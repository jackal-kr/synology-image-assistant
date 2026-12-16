# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded, anonymous disk spool. Tokens are opaque and never filesystem paths."""
import tempfile, secrets, threading, time, shutil

class Transfers:
    def __init__(self, directory, ttl=180, maximum=4, limit=2*1024**3, reserve=256*1024**2):
        self.directory=directory; self.ttl=ttl; self.maximum=maximum; self.limit=limit; self.reserve=reserve
        self.entries={}; self.active=0; self.lock=threading.Lock()
        self.stop=threading.Event()
        self.thread=threading.Thread(target=self._reap,daemon=True); self.thread.start()
    def _expire(self):
        for token,(f,n,deadline,kind,ready) in list(self.entries.items()):
            if deadline<=time.monotonic():
                f.close(); del self.entries[token]
    def _reap(self):
        while not self.stop.wait(5):
            with self.lock: self._expire()
    def close(self):
        self.stop.set(); self.thread.join()
        with self.lock:
            for f,_,_,_,_ in self.entries.values(): f.close()
            self.entries.clear()
    def receive(self, stream, size, info=None, retain=False):
        if not 0<size<=32*1024**2: raise ValueError('invalid chunk size')
        if info is None or info=={}: first,last,token=True,True,''
        elif isinstance(info,dict) and set(info)=={'offset','size','totalSize'} and all(type(info[k]) is int for k in info) and info['offset']==0 and info['size']==info['totalSize']==size: first,last,token=True,True,''
        elif isinstance(info,dict) and type(info.get('firstSlice')) is bool and type(info.get('lastSlice')) is bool and isinstance(info.get('tempFileName'),str) and len(info['tempFileName'])<=256:
            first,last,token=info['firstSlice'],info['lastSlice'],info['tempFileName']
        else: raise ValueError('invalid slice metadata')
        with self.lock:
            self._expire()
            if self.stop.is_set(): raise ValueError('transfer service closed')
            if first:
                if len(self.entries)+self.active>=self.maximum: raise ValueError('transfer limit')
                f=tempfile.TemporaryFile(dir=self.directory); n=0; token=secrets.token_urlsafe(24)
            else:
                if token not in self.entries: raise ValueError('unknown continuation')
                f,n,_,kind,ready=self.entries.pop(token)
                if kind!=retain or ready: f.close(); raise ValueError("Invalid continuation")
            # Reserve the slot before releasing the lock. A continuation is
            # removed from entries, so no other thread can claim or expire it.
            self.active+=1
        handed_off=False
        try:
            if n+size>self.limit or shutil.disk_usage(self.directory).free<size+self.reserve:
                raise ValueError('spool limit')
            remaining=size
            while remaining:
                data=stream.read(min(remaining,1024*1024))
                if not data or len(data)>remaining: raise ValueError('truncated or invalid body')
                f.write(data); remaining-=len(data)
            f.flush(); n+=size
            with self.lock:
                if self.stop.is_set(): raise ValueError('transfer service closed')
                if last and not retain:
                    f.seek(0); handed_off=True
                    return f,None  # caller releases active slot
                self.entries[token]=(f,n,time.monotonic()+self.ttl,retain,last)
                self.active-=1; handed_off=True
                return None,token
        finally:
            if not handed_off:
                self.release(f)
    def allocate_download(self):
        with self.lock:
            self._expire()
            if self.stop.is_set(): raise ValueError('transfer service closed')
            if len(self.entries)+self.active>=self.maximum: raise ValueError('transfer limit')
            f=tempfile.TemporaryFile(dir=self.directory); self.active+=1; return f
    def retain_download(self,f,size):
        with self.lock:
            if self.stop.is_set(): raise ValueError('transfer service closed')
            token=secrets.token_urlsafe(24)
            self.entries[token]=(f,size,time.monotonic()+self.ttl,True,True)
            self.active-=1
            return token
    def claim_ready(self,token):
        with self.lock:
            self._expire()
            f,n,_,kind,ready=self.entries[token]
            if not kind or not ready: raise ValueError('Invalid retained source')
            del self.entries[token]; self.active+=1; f.seek(0); return f,n
    def claim(self,token,size):
        with self.lock:
            self._expire()
            f,n,_,kind,ready=self.entries[token]
            if not kind or not ready or n!=size: raise ValueError("Invalid retained source")
            del self.entries[token]; self.active+=1; f.seek(0); return f
    def release(self,f):
        try: f.close()
        finally:
            with self.lock: self.active-=1
