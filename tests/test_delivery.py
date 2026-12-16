import io, os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch, AsyncMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'core'))
from delivery import Delivery, API
from transfer import Transfers

class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.endpoint='https://nas.example/webapi/entry.cgi'
        self.d=Delivery(self.root,self.endpoint); self.addCleanup(self.d.lockfile.close)
        self.meta={'apiURL':self.endpoint+'?api='+API+'&method=upload&version=3&tid=test','formData':{'api':API,'method':'upload','version':3,'unit_id':123,'_dataField':'film_h264'},'fileSize':3,'excludeVideoCodecs':['h264']}
    def fake_convert(self,source,path,**kw):
        path.write_bytes(b'converted'); return {'output_bytes':9,'encoder':'cpu'}
    def run_job(self,code):
        with tempfile.TemporaryFile() as f:
            f.write(b'abc'); f.flush()
            with patch('delivery.convert',side_effect=self.fake_convert) as conv,patch.object(self.d,'send',new_callable=AsyncMock,return_value=code) as send:
                result=self.d.process(self.meta,f); return result,conv.call_count,send.call_count
    def test_conversion_progress(self):
        from ledger import snapshot
        def fake(source,path,**kw):
            kw['progress_callback'](dict(encoder='cpu',percent=50,speed=2,elapsed=3,eta=1.5))
            r=snapshot(self.d.db)['jobs'][0]
            self.assertEqual((r['status'],r['encoder'],r['conversion_percent'],r['conversion_speed'],r['conversion_elapsed'],r['conversion_eta']),('converting','cpu',50,2,3,1.5))
            return self.fake_convert(source,path,**kw)
        with tempfile.TemporaryFile() as f:
            f.write(b'abc'); f.flush()
            with patch('delivery.convert',side_effect=fake),patch.object(self.d,'send',new_callable=AsyncMock,return_value=0):
                self.assertEqual(self.d.process(self.meta,f),{'success':True})

    def test_confirmed(self):
        self.assertEqual(self.run_job(0),({'success':True},1,1)); self.assertFalse(list(self.root.glob('*.mp4')))
        self.assertEqual(self.run_job(0),({'success':True},0,0))
    def test_uncertain_blocks_retry(self):
        self.assertEqual(self.run_job(2023)[0]['code'],2023); self.assertEqual(len(list(self.root.glob('*.mp4'))),1)
        self.assertEqual(self.run_job(0),({'success':False,'code':2023},0,0))
    def test_expired_transaction_reuses(self):
        self.assertEqual(self.run_job(2025)[0]['code'],2025)
        self.meta['apiURL']=self.meta['apiURL'].replace('tid=test','tid=fresh')
        self.assertEqual(self.run_job(0),({'success':True},0,1))
    def test_restart(self):
        self.run_job(2023)
        with self.d.connect() as db: db.execute("UPDATE jobs SET status='uploading'")
        self.d.lockfile.close(); self.d=Delivery(self.root,self.endpoint); self.addCleanup(self.d.lockfile.close)
        self.assertEqual(self.run_job(0),({'success':False,'code':2023},0,0))
    def test_discard_uncertain_preserves_retry_block(self):
        self.run_job(2023)
        with self.d.connect() as db: key=db.execute('SELECT id FROM jobs').fetchone()[0]
        self.assertEqual(self.d.discard(key)['status'],'discarded_uncertain')
        self.assertFalse(list(self.root.glob('*.mp4')))
        self.assertEqual(self.run_job(0),({'success':False,'code':2023},0,0))
    def test_discard_waiting_requires_fresh_transaction(self):
        self.run_job(2025)
        with self.d.connect() as db: key=db.execute('SELECT id FROM jobs').fetchone()[0]
        self.assertEqual(self.d.discard(key)['status'],'cancelled')
        self.assertFalse(list(self.root.glob('*.mp4')))
        self.assertEqual(self.run_job(0),({'success':False,'code':2025},0,0))
        self.meta['apiURL']=self.meta['apiURL'].replace('tid=test','tid=fresh')
        self.assertEqual(self.run_job(0),({'success':True},1,1))
    def test_discard_busy(self):
        self.d.mutex.acquire()
        try:
            with self.assertRaises(ValueError): self.d.discard('a'*64)
        finally: self.d.mutex.release()
    def test_private_control_channel(self):
        import threading
        from application import Server, Handler
        from control import publish, discard
        self.run_job(2023)
        with self.d.connect() as db: key=db.execute('SELECT id FROM jobs').fetchone()[0]
        address=self.root/'core.sock'
        with Server(str(address),Handler) as server:
            address.chmod(0o600); server.delivery=self.d
            publish(self.root,address)
            thread=threading.Thread(target=server.serve_forever); thread.start()
            try:
                self.assertEqual(discard(self.root,key)['status'],'discarded_uncertain')
                with self.assertRaises(ValueError): discard(self.root,key)
            finally: server.shutdown(); thread.join()
    def test_wrong_endpoint(self):
        self.meta['apiURL']=self.meta['apiURL'].replace('nas.example','other.example')
        with self.assertRaises(ValueError): self.d.validate(self.meta)
    def test_retained(self):
        t=Transfers(self.root,reserve=0); self.addCleanup(t.close)
        _,token=t.receive(io.BytesIO(b'a'),1,{'firstSlice':True,'lastSlice':False,'tempFileName':''},retain=True)
        _,token=t.receive(io.BytesIO(b'bc'),2,{'firstSlice':False,'lastSlice':True,'tempFileName':token},retain=True)
        with self.assertRaises(ValueError): t.claim(token,4)
        f=t.claim(token,3); self.assertEqual(f.read(),b'abc'); t.release(f)
