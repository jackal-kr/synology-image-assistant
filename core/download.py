# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded download from the explicitly configured NAS API endpoint only."""
import asyncio, shutil
from urllib.parse import urlsplit, parse_qsl
import aiohttp
from trust import endpoint_matches

def validate_url(url,endpoint):
    if not isinstance(url,str) or not 0<len(url)<=8192 or any(ord(c)<33 or ord(c)==127 for c in url): raise ValueError('Invalid download URL')
    p=urlsplit(url)
    if not endpoint_matches(url,endpoint) or not p.query: raise ValueError('Download endpoint not approved')
    pairs=parse_qsl(p.query,strict_parsing=True,max_num_fields=40)
    q=dict(pairs)
    if len(q)!=len(pairs) or (q.get("api"),q.get("method")) not in {(f"SYNO.{space}.{api}",method) for space in ("Foto","FotoTeam") for api,method in (("Download","download"),("Thumbnail","get"))}:
        raise ValueError("Download API not approved")
    return url

class TemporaryDownloadError(ValueError):
    pass

async def _fetch_once(url,endpoint,tls,f,spool,deadline):
    n=0
    try:
        async with aiohttp.ClientSession(trust_env=False,cookie_jar=aiohttp.DummyCookieJar(),connector=aiohttp.TCPConnector(ssl=tls),timeout=aiohttp.ClientTimeout(total=deadline,connect=15,sock_read=30),auto_decompress=False) as session:
            async with session.get(url,allow_redirects=False,headers={'Accept-Encoding':'identity'}) as response:
                if response.status in (401,403): raise ValueError('NAS download authorization refused')
                if response.status in (408, 502, 503, 504): raise TemporaryDownloadError('NAS download temporarily unavailable')
                if response.status!=200: raise ValueError('NAS download rejected')
                if response.content_type in ('application/json','text/html','text/xml','application/xml') or response.headers.get('Content-Encoding','identity')!='identity': raise ValueError('NAS download returned non-media response')
                async for chunk in response.content.iter_chunked(1024**2):
                    n+=len(chunk)
                    if n>spool.limit or shutil.disk_usage(spool.directory).free<len(chunk)+spool.reserve: raise ValueError('Download exceeds spool limit')
                    f.write(chunk)
                if not n or response.content_length is not None and n!=response.content_length: raise TemporaryDownloadError('Incomplete download')
        f.flush(); f.seek(0); return n
    except (aiohttp.ClientSSLError,aiohttp.ServerFingerprintMismatch): raise ValueError('NAS download TLS verification failed') from None
    except asyncio.TimeoutError: raise TemporaryDownloadError('NAS download timed out') from None
    except (aiohttp.ClientConnectionError, aiohttp.ClientPayloadError): raise TemporaryDownloadError('NAS download failed') from None
    except aiohttp.ClientError: raise ValueError('NAS download failed') from None

async def fetch(url,endpoint,tls,f,spool):
    # Retry only read operations, within the original request and total time budget.
    url=validate_url(url,endpoint)
    loop=asyncio.get_running_loop(); end=loop.time()+240
    for attempt in range(3):
        f.seek(0); f.truncate(0)
        if loop.time()>=end: raise TemporaryDownloadError('NAS download timed out')
        try:
            return await _fetch_once(url,endpoint,tls,f,spool,max(0.001,end-loop.time()))
        except TemporaryDownloadError:
            f.seek(0); f.truncate(0)
            delay=0.5*2**attempt
            if attempt==2 or end-loop.time()<=delay+1: raise
            print('Temporary NAS download failure; retrying read request',flush=True)
            await asyncio.sleep(delay)
        except BaseException:
            f.seek(0); f.truncate(0); raise
