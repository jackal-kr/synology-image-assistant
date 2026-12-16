#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
import json,struct,sys,urllib.request

def main():
    header=sys.stdin.buffer.read(4)
    if len(header)!=4: return
    n=struct.unpack('=I',header)[0]
    if n>65536: return
    raw=sys.stdin.buffer.read(n)
    try:
        if len(raw)!=n or not isinstance(json.loads(raw),dict): raise ValueError()
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open('http://127.0.0.1:18766/health',timeout=1) as r:
            raw_health=r.read(4097)
            if len(raw_health)>4096: raise ValueError()
            health=json.loads(raw_health)
        if health.get('service')!='image-assistant' or health.get('protocol')!=1 or health.get('mode') not in ('preview','delivery'): raise ValueError()
        result={'success':True,'payload':{'host':'127.0.0.1','port':18766,'protocol':'http'}}
    except Exception: result={'success':False,'notInstalled':False,'error':'Assistant service unavailable'}
    data=json.dumps(result).encode(); sys.stdout.buffer.write(struct.pack('=I',len(data))+data); sys.stdout.buffer.flush()
if __name__=='__main__': main()
