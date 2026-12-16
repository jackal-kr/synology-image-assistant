import asyncio, hashlib, ssl, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from aiohttp import web, Fingerprint
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'core'))
from capabilities import capabilities
from download import fetch, validate_url
from transfer import Transfers
from ledger import media_name

class CapabilityTests(unittest.TestCase):
    def test_flags(self):
        listing=' VFS..D hevc HEVC\n V....D vc1 SMPTE\n VFS..D vp9 VP9\n V.S.BD mpeg2video MPEG\n'
        with patch('capabilities.probe',side_effect=[listing,'- libde265 HEVC decoder']):
            c=capabilities(True)
        for k in ('supportHevc','supportVc1','supportVp9','supportMpeg2','featureDownload','featureVideoTranscoding'): self.assertTrue(c[k])
        self.assertEqual(c['suggestedBatchSize'],2)
        with patch('capabilities.probe',return_value=''):
            c=capabilities(False)
        for k in ('supportHevc','supportVc1','supportVp9','supportMpeg2','featureDownload','featureVideoTranscoding'): self.assertFalse(c[k])
        self.assertEqual(media_name({'name':'test.heic'}),'test.heic')
    def test_allowlist(self):
        ep='https://nas.example:5001/webapi/entry.cgi'; suffix='?api=SYNO.FotoTeam.Download&method=download'
        self.assertEqual(validate_url(ep+suffix,ep),ep+suffix)
        for url in ('http://nas.example:5001/webapi/entry.cgi'+suffix,'https://other.example/webapi/entry.cgi'+suffix,ep+'?api=SYNO.FotoTeam.Download&method=delete',ep+suffix+'&method=get',ep+suffix+'#bad'):
            with self.assertRaises(ValueError): validate_url(url,ep)
    def test_https_download(self):
        async def run(d):
            cert=d/'cert.pem'; key=d/'key.pem'
            subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-keyout',str(key),'-out',str(cert)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(cert,key)
            app=web.Application(); attempts=[]
            async def handler(request):
                if 'retry' in request.query:
                    attempts.append(1)
                    if len(attempts)==1: return web.Response(status=503)
                if 'auth' in request.query: return web.Response(status=403,text='secret from response')
                if 'redirect' in request.query: raise web.HTTPFound('https://example.invalid/')
                if 'json' in request.query: return web.json_response({'success':False})
                if 'big' in request.query: return web.Response(body=b'x'*32)
                return web.Response(body=b'media bytes')
            app.router.add_get('/webapi/entry.cgi',handler); runner=web.AppRunner(app); await runner.setup()
            spool=Transfers(d,maximum=1,limit=16,reserve=0)
            try:
                site=web.TCPSite(runner,'127.0.0.1',0,ssl_context=ctx); await site.start()
                ep=f'https://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/webapi/entry.cgi'; url=ep+'?api=SYNO.FotoTeam.Download&method=download'
                tls=Fingerprint(hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).digest())
                f=spool.allocate_download(); n=await fetch(url,ep,tls,f,spool); token=spool.retain_download(f,n)
                f=spool.claim(token,n); self.assertEqual(f.read(),b'media bytes'); spool.release(f)
                for target,policy,reason in [(url+'&redirect=1',tls,'NAS download rejected'),(url+'&json=1',tls,'NAS download returned non-media response'),(url+'&big=1',tls,'Download exceeds spool limit'),(url+'&auth=1&password=SECRET',tls,'NAS download authorization refused'),(url,Fingerprint(bytes(32)),'NAS download TLS verification failed')]:
                    f=spool.allocate_download()
                    try:
                        with self.assertRaises(ValueError) as error: await fetch(target,ep,policy,f,spool)
                        self.assertEqual(str(error.exception),reason)
                    finally: spool.release(f)
                f=spool.allocate_download()
                try:
                    self.assertEqual(await fetch(url+'&retry=1',ep,tls,f,spool),11)
                    self.assertEqual(f.read(),b'media bytes'); self.assertEqual(len(attempts),2)
                finally: spool.release(f)
                self.assertEqual(spool.active,0)
            finally: spool.close(); await runner.cleanup()
        with tempfile.TemporaryDirectory() as d: asyncio.run(run(Path(d)))
