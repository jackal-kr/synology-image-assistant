#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Isolated protocol lab, not a media processor or NAS client."""
import argparse, base64, hashlib, json, os, socketserver, time, threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_): pass
    def do_POST(self):
        try:
            if self.path != '/request': raise ValueError()
            size = int(self.headers['Content-Length'])
            if not 0 <= size <= 32*1024*1024: raise ValueError()
            meta = json.loads(base64.b64decode(self.headers['X-Metadata'], validate=True))
            event = self.headers['X-Event']
            body = self.rfile.read(size)
            if len(body) != size: raise ValueError()
            with self.server.count_lock:
                self.server.request_count += 1
                count = self.server.request_count
            if event == 'capability':
                result = {'version':'0.0.8','featureImageConversion':False,'featureVideoTranscoding':False,'lab_request_count':count}
            elif self.server.simulate and event in ('upload','slice_upload','video_upload','download'):
                delay = meta.get('delayMs',0)
                code = meta.get('code',0)
                if type(delay) is not int or not 0 <= delay <= 300000 or code not in (0,2023,2025): raise ValueError()
                time.sleep(delay/1000)
                result = {'success':not bool(code),'code':code,'bytes':size,'sha256':hashlib.sha256(body).hexdigest()}
            else:
                result = {'success':False,'code':9001,'reason':'Media processing not implemented'}
            data=json.dumps(result).encode(); self.send_response(200);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
        except (ValueError,TypeError,KeyError): self.send_error(400)
        except (BrokenPipeError,ConnectionResetError): pass
class Server(socketserver.ThreadingMixIn,socketserver.UnixStreamServer):
    daemon_threads=True

def main():
    p=argparse.ArgumentParser();p.add_argument('socket',type=Path);p.add_argument('--simulate',action='store_true');a=p.parse_args()
    parent=a.socket.parent
    if parent.stat().st_uid != os.getuid() or parent.stat().st_mode & 0o077: raise SystemExit('Socket directory must be private and user-owned')
    os.umask(0o077)
    with Server(str(a.socket),Handler) as server:
        server.simulate=a.simulate
        server.request_count=0
        server.count_lock=threading.Lock()
        try: server.serve_forever()
        finally: a.socket.unlink(missing_ok=True)
if __name__=='__main__': main()
