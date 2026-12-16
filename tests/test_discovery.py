import json,struct,subprocess,sys,threading,unittest
from http.server import BaseHTTPRequestHandler,HTTPServer
from pathlib import Path
HOST=Path(__file__).resolve().parents[1]/'native-host/discovery.py'
class DiscoveryTests(unittest.TestCase):
    def test_release_independent_discovery(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*a): pass
            def do_GET(self):
                self.send_response(200); self.end_headers(); self.wfile.write(json.dumps(self.server.health).encode())
        # Isolated ephemeral server; replace only endpoint in a temporary test copy.
        import tempfile
        with HTTPServer(('127.0.0.1',0),Handler) as server, tempfile.TemporaryDirectory() as d:
            path=Path(d)/'discovery.py'; path.write_text(HOST.read_text().replace('127.0.0.1:18766/health',f'127.0.0.1:{server.server_port}/health'))
            thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
            try:
                for build,service,protocol,expected in [('0.1.0-alpha.4.2','image-assistant',1,True),('future','image-assistant',1,True),('future','wrong',1,False),('future','image-assistant',2,False)]:
                    server.health=dict(build=build,service=service,protocol=protocol,mode='delivery')
                    payload=b'{}'; result=subprocess.check_output([sys.executable,str(path)],input=struct.pack('=I',len(payload))+payload,timeout=5)
                    self.assertEqual(struct.unpack('=I',result[:4])[0],len(result)-4)
                    self.assertEqual(json.loads(result[4:])['success'],expected)
                server.health=dict(service='image-assistant',protocol=1,mode='delivery',padding='x'*4096)
                result=subprocess.check_output([sys.executable,str(path)],input=struct.pack('=I',2)+b'{}',timeout=5)
                self.assertFalse(json.loads(result[4:])['success'])
            finally: server.shutdown(); thread.join()
