# SPDX-License-Identifier: GPL-3.0-or-later
"""Endpoint-bound explicit certificate trust; no insecure mode."""
import argparse, asyncio, json, os, re, ssl, tempfile
from pathlib import Path
from urllib.parse import urlsplit
import aiohttp

def endpoint_check(endpoint):
    p=urlsplit(endpoint)
    if p.scheme!='https' or not p.hostname or '@' in p.netloc or p.username or p.password or p.query or p.fragment or p.path!='/webapi/entry.cgi' or any(ord(c)<33 or ord(c)==127 for c in endpoint):
        raise ValueError('Exact HTTPS entry.cgi endpoint required')
    if '\\' in endpoint or (p.port is not None and not 1 <= p.port <= 65535):
        raise ValueError('Invalid endpoint port or character')
    return endpoint

def endpoint_matches(url, endpoint):
    try:
        endpoint_check(endpoint)
        if any(ord(c)<33 or ord(c)==127 for c in url): return False
        p, expected = urlsplit(url), urlsplit(endpoint)
        return (not p.username and not p.password and not p.fragment
                and p.scheme == expected.scheme and p.hostname == expected.hostname
                and (443 if p.port is None else p.port) == (443 if expected.port is None else expected.port) and p.path == expected.path
                and '@' not in p.netloc)
    except (ValueError, TypeError):
        return False

def fingerprint(value):
    value=value.replace(':','').lower()
    if not re.fullmatch('[0-9a-f]{64}',value): raise ValueError('Expected SHA-256 certificate fingerprint')
    return value

def tls_policy(endpoint,ca=None,trust_file=None):
    endpoint_check(endpoint)
    if trust_file:
        p=Path(trust_file)
        if p.is_symlink() or not p.is_file() or p.stat().st_uid!=os.getuid() or p.stat().st_mode&0o077: raise ValueError('Private trust file required')
        records=json.loads(p.read_text())
        if endpoint in records:
            if ca: raise ValueError('Select either explicit CA or certificate pin')
            return aiohttp.Fingerprint(bytes.fromhex(fingerprint(records[endpoint])))
    return ssl.create_default_context(cafile=ca)

async def preflight(endpoint,tls):
    endpoint_check(endpoint)
    async with aiohttp.ClientSession(trust_env=False,connector=aiohttp.TCPConnector(ssl=tls),timeout=aiohttp.ClientTimeout(total=15)) as session:
        async with session.get(endpoint,allow_redirects=False) as response:
            print('TLS preflight passed; HTTP status:',response.status)

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('action',choices=['approve','check']); parser.add_argument('endpoint'); parser.add_argument('--fingerprint'); parser.add_argument('--file',required=True); parser.add_argument('--ca'); a=parser.parse_args()
    endpoint_check(a.endpoint); p=Path(a.file)
    try:
        if a.action=='approve':
            pin=fingerprint(a.fingerprint or '')
            if a.ca: raise ValueError('Cannot combine CA and pin')
            asyncio.run(preflight(a.endpoint,aiohttp.Fingerprint(bytes.fromhex(pin))))
            records={}
            if p.exists() or p.is_symlink():
                tls_policy(a.endpoint,trust_file=p); records=json.loads(p.read_text())
            records[a.endpoint]=pin
            p.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            if p.parent.is_symlink() or p.parent.stat().st_uid!=os.getuid() or p.parent.stat().st_mode&0o077: raise ValueError('Private trust directory required')
            fd,tmp=tempfile.mkstemp(dir=p.parent,prefix='.trust-')
            try:
                with os.fdopen(fd,'w') as f: json.dump(records,f,indent=2); f.flush(); os.fsync(f.fileno())
                os.replace(tmp,p)
            finally: Path(tmp).unlink(missing_ok=True)
            print('Explicit certificate pin saved:',a.endpoint)
        else: asyncio.run(preflight(a.endpoint,tls_policy(a.endpoint,a.ca,p if p.exists() or p.is_symlink() else None)))
    except (aiohttp.ClientError, OSError, ValueError, asyncio.TimeoutError) as e: raise SystemExit('TLS trust check failed: '+type(e).__name__)
if __name__=='__main__': main()
