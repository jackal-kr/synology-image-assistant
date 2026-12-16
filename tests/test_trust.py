import json, os, ssl, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'core'))
from trust import tls_policy, fingerprint, endpoint_check
import aiohttp
class TrustTests(unittest.TestCase):
    def test_pin(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'trust.json'; ep='https://nas.example/webapi/entry.cgi'; p.write_text(json.dumps({ep:'ab'*32})); p.chmod(0o600)
            self.assertEqual(tls_policy(ep,trust_file=p).fingerprint,bytes.fromhex('ab'*32))
            self.assertIsInstance(tls_policy('https://other.example/webapi/entry.cgi',trust_file=p),ssl.SSLContext)
            with self.assertRaises(ValueError): tls_policy(ep,ca='foo',trust_file=p)
            p.chmod(0o644)
            with self.assertRaises(ValueError): tls_policy(ep,trust_file=p)
    def test_validation(self):
        with self.assertRaises(ValueError): fingerprint('ab')
        with self.assertRaises(ValueError): endpoint_check('http://nas.example/webapi/entry.cgi')
        self.assertEqual(fingerprint('AB:'*31+'AB'),'ab'*32)
    def test_live_tls_pin(self):
        import asyncio, hashlib, subprocess
        from aiohttp import web
        from trust import preflight
        async def run(d):
            cert=Path(d)/'cert.pem'; key=Path(d)/'key.pem'
            subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-keyout',str(key),'-out',str(cert)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(cert,key)
            app=web.Application()
            async def handler(request): return web.Response(text='ok')
            app.router.add_get('/webapi/entry.cgi',handler)
            runner=web.AppRunner(app); await runner.setup()
            try:
                site=web.TCPSite(runner,'127.0.0.1',0,ssl_context=ctx); await site.start()
                ep=f'https://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/webapi/entry.cgi'
                pin=hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).digest()
                await preflight(ep,aiohttp.Fingerprint(pin))
                with self.assertRaises(aiohttp.ServerFingerprintMismatch): await preflight(ep,aiohttp.Fingerprint(bytes(32)))
            finally: await runner.cleanup()
        with tempfile.TemporaryDirectory() as d: asyncio.run(run(d))
