import sys, tempfile, time, threading, unittest, ssl, json
from pathlib import Path
from unittest.mock import patch, AsyncMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'core'))
from request_trust import RequestTrust, endpoint_for, pending_request, respond, atomic
from delivery import Delivery, API
from transfer import Transfers

class RequestTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.config=self.root/'config'; self.state=self.root/'state'; self.state.mkdir(mode=0o700)
        self.trust=RequestTrust(self.config,self.state)
        self.ep='https://nas.example:5001/webapi/entry.cgi'
    def test_endpoint(self):
        self.assertEqual(endpoint_for(self.ep+'?tid=secret'),self.ep)
        self.assertEqual(endpoint_for('https://NAS.example:443/webapi/entry.cgi?tid=secret'),'https://nas.example/webapi/entry.cgi')
        for url in ('http://nas/webapi/entry.cgi','https://user@nas/webapi/entry.cgi','https://nas/other','https://nas/webapi/entry.cgi#x','https://nas:0/webapi/entry.cgi','https://nas\\evil/webapi/entry.cgi'):
            with self.assertRaises(ValueError): endpoint_for(url)
    def test_no_trust_until_approved(self):
        self.assertIsNone(self.trust.policy(self.ep)); self.assertIsNone(self.trust.policy('https://other.example/webapi/entry.cgi'))
        got=[]
        t=threading.Thread(target=lambda:got.append(self.trust.authorize(self.ep,3))); t.start()
        for _ in range(100):
            req=pending_request(self.state)
            if req: break
            time.sleep(.02)
        self.assertEqual(set(req),{'endpoint','nonce','expires'}); self.assertEqual(req['endpoint'],self.ep)
        self.assertTrue(respond(self.config,self.state,req,True,'a'*64)); t.join(4)
        self.assertEqual(got[0].fingerprint,bytes.fromhex('a'*64)); self.assertIsNone(self.trust.policy('https://other.example/webapi/entry.cgi'))
        self.assertIsNone(pending_request(self.state)); self.assertEqual(self.trust.authorize(self.ep).fingerprint,bytes.fromhex('a'*64))
    def test_timeout_does_not_approve(self):
        with self.assertRaises(ValueError): self.trust.authorize(self.ep,.02)
        self.assertIsNone(self.trust.policy(self.ep)); self.assertIsNone(pending_request(self.state))
    def test_legacy_pin(self):
        atomic(self.config/'trust.json',{self.ep:'b'*64})
        trust=RequestTrust(self.config,self.state,self.ep)
        self.assertEqual(trust.policy(self.ep).fingerprint,bytes.fromhex('b'*64))
        self.assertIsNone(trust.policy('https://other.example/webapi/entry.cgi'))
    def meta(self,ep):
        return {'apiURL':ep+'?api='+API+'&method=upload&version=3&tid=test','formData':{'api':API,'method':'upload','version':3,'unit_id':123,'_dataField':'film_h264'},'fileSize':3,'excludeVideoCodecs':['h264']}
    def test_refused_before_conversion_or_send(self):
        d=Delivery(self.state,None,request_trust=self.trust); self.addCleanup(d.lockfile.close)
        with tempfile.TemporaryFile() as f,patch.object(self.trust,'authorize',side_effect=ValueError),patch('delivery.convert') as convert,patch.object(d,'send',new_callable=AsyncMock) as send:
            f.write(b'abc'); f.flush(); self.assertFalse(d.process(self.meta(self.ep),f)['success']); convert.assert_not_called(); send.assert_not_called()
    def test_endpoint_isolation(self):
        other='https://other.example/webapi/entry.cgi'; atomic(self.config/'destinations.json',{self.ep:'a'*64,other:'b'*64})
        d=Delivery(self.state,None,request_trust=self.trust); self.addCleanup(d.lockfile.close)
        def conv(source,path,**kw): path.write_bytes(b'converted'); return {'output_bytes':9,'encoder':'cpu'}
        with tempfile.TemporaryFile() as f,patch('delivery.convert',side_effect=conv),patch.object(d,'send',new_callable=AsyncMock,side_effect=[2023,0]) as send:
            f.write(b'abc'); f.flush(); self.assertEqual(d.process(self.meta(self.ep),f)['code'],2023); self.assertEqual(d.process(self.meta(other),f),{'success':True}); self.assertEqual(send.call_count,2); self.assertEqual(send.call_args.kwargs['tls'].fingerprint,bytes.fromhex('b'*64))
    def test_bad_contract_before_authorization(self):
        d=Delivery(self.state,None,request_trust=self.trust); self.addCleanup(d.lockfile.close)
        m=self.meta(self.ep); m['apiURL']+='&tid=duplicate'
        with tempfile.TemporaryFile() as f,patch.object(self.trust,'authorize') as auth:
            with self.assertRaises(ValueError): d.process(m,f)
            auth.assert_not_called()
    def test_combined_retention_token(self):
        import io
        t=Transfers(self.state,reserve=0); self.addCleanup(t.close)
        _,token=t.receive(io.BytesIO(b'abc'),3,retain=True)
        f,n=t.claim_ready(token); self.assertEqual(f.read(),b'abc'); new=t.retain_download(f,n); f=t.claim(new,3); self.assertEqual(f.read(),b'abc'); t.release(f)
    def test_real_https_upload(self):
        import hashlib, ssl, subprocess, shutil
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from email.parser import BytesParser
        from email.policy import default
        if not all(shutil.which(x) for x in ('openssl','ffmpeg','ffprobe')): self.skipTest('Media and TLS tools required')
        cert=self.root/'cert.pem'; key=self.root/'key.pem'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-keyout',str(key),'-out',str(cert)],check=True,capture_output=True,timeout=15)
        seen=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*a): pass
            def do_POST(self):
                raw=self.rfile.read(int(self.headers['Content-Length']))
                msg=BytesParser(policy=default).parsebytes(b'Content-Type: '+self.headers['Content-Type'].encode()+b'\r\n\r\n'+raw)
                parts={part.get_param('name',header='content-disposition'):part.get_payload(decode=True) for part in msg.iter_parts()}
                seen.append(parts)
                payload=b'{"success":true}'
                self.send_response(200); self.send_header('Content-Length',str(len(payload))); self.end_headers(); self.wfile.write(payload)
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(cert,key); server.socket=ctx.wrap_socket(server.socket,server_side=True)
        thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
        try:
            from local_policy import LocalRequestTrust
            # Loopback is forbidden in production; bypass only the route predicate in this isolated integration test.
            local_route=patch('local_policy.route_info',return_value={'destination':'127.0.0.1','route':'routed','interface':'test'}); local_route.start(); self.addCleanup(local_route.stop)
            self.trust=LocalRequestTrust(self.config,self.state)
            ep=f'https://127.0.0.1:{server.server_port}/webapi/entry.cgi'; pin=hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
            browser_pin=patch('firefox_trust.candidates',return_value={ep:pin}); browser_pin.start(); self.addCleanup(browser_pin.stop)
            d=Delivery(self.state,None,request_trust=self.trust); self.addCleanup(d.lockfile.close); d.preferences['encoder']='cpu'
            source=self.root/'source.mp4'
            subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-f','lavfi','-i','testsrc2=size=128x96:rate=5','-t','1','-c:v','libx265','-threads','2','-x265-params','pools=1:log-level=error',str(source)],check=True,capture_output=True,timeout=30)
            m=self.meta(ep); m['fileSize']=source.stat().st_size
            with source.open('rb') as f: self.assertEqual(d.process(m,f),{'success':True})
            self.assertEqual(json.loads((self.config/'destinations.json').read_text())[ep],pin)
            self.assertEqual(len(seen),1); self.assertEqual(seen[0]['unit_id'],b'123'); self.assertEqual(seen[0]['api'],API.encode()); output=self.root/'received.mp4'; output.write_bytes(seen[0]['film_h264'])
            info=subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=codec_name','-of','default=nw=1:nk=1',str(output)],text=True,timeout=10).strip(); self.assertEqual(info,'h264')
            # Wrong pin: no multipart request may reach the server.
            atomic(self.config/'destinations.json',{ep:'0'*64}); m['formData']['unit_id']=124
            with source.open('rb') as f: self.assertFalse(d.process(m,f)['success'])
            self.assertEqual(len(seen),1)
        finally: server.shutdown(); server.server_close(); thread.join(3)
