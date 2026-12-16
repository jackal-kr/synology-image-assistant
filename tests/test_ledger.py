import sys,sqlite3,tempfile,unittest
from contextlib import closing
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'core'))
from ledger import migrate,snapshot
class LedgerTests(unittest.TestCase):
    def test_existing_database(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'jobs.sqlite3'
            with closing(sqlite3.connect(p)) as db, db:
                db.execute('CREATE TABLE jobs (id TEXT PRIMARY KEY, unit INTEGER, source_bytes INTEGER, status TEXT, output_bytes INTEGER DEFAULT 0, encoder TEXT, updated REAL, transaction_hash TEXT)')
                db.execute("INSERT INTO jobs VALUES ('key',123,10,'confirmed',5,'cpu',1,'secret')")
                migrate(db); migrate(db)
            s=snapshot(p); self.assertEqual(s['counts'],{'confirmed':1}); self.assertEqual(s['jobs'][0]['unit'],123); self.assertNotIn('transaction_hash',s['jobs'][0]); self.assertIsNone(s['jobs'][0]['filename'])
    def test_preview_history(self):
        from ledger import record_preview,media_name
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'jobs.sqlite3'
            db=sqlite3.connect(p)
            with db: migrate(db)
            db.close()
            record_preview(p,'JPEG',media_name({'fileName':'photo.jpg'}),123,0.2)
            self.assertEqual(snapshot(p)['preview_counts'],{'JPEG':1})
            self.assertEqual(snapshot(p)['previews'][0]['filename'],'photo.jpg')
            self.assertIsNone(media_name({'fileName':'../photo.jpg'}))

    def test_statistics_periods(self):
        import time
        from datetime import datetime, timedelta
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'jobs.sqlite3'
            today=datetime.now().replace(hour=0,minute=0,second=0,microsecond=0)
            with closing(sqlite3.connect(p)) as db, db:
                migrate(db)
                for at in (time.time(), (today-timedelta(days=2)).timestamp(), (today-timedelta(days=9)).timestamp()):
                    db.execute("INSERT INTO previews(format,at) VALUES ('JPEG',?)",(at,))
                db.execute("INSERT INTO jobs(id,status,updated) VALUES ('confirmed','confirmed',?)",(time.time(),))
            periods=snapshot(p)['periods']
            self.assertEqual([periods[k]['previews']['JPEG'] for k in ('Today','Last 7 days','Lifetime')],[1,2,3])
            self.assertEqual(periods['Today']['delivered'],1)

    def test_lightweight_tray_counts(self):
        from ledger import status_counts
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'jobs.sqlite3'
            self.assertEqual(status_counts(p),{'counts':{}})
            with closing(sqlite3.connect(p)) as db, db:
                migrate(db)
                db.execute("INSERT INTO jobs(id,status) VALUES ('a','waiting'),('b','confirmed'),('c','waiting')")
                db.execute("INSERT INTO previews(format,at) VALUES ('JPEG',1)")
            self.assertEqual(status_counts(p),{'counts':snapshot(p)['counts']})
            self.assertEqual(status_counts(p),{'counts':{'waiting':2,'confirmed':1}})

    def test_old_pending_jobs_visible(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'jobs.sqlite3'
            with closing(sqlite3.connect(p)) as db, db:
                migrate(db)
                db.execute("INSERT INTO jobs(id,status,updated) VALUES ('old-waiting','waiting',0)")
                db.execute("INSERT INTO jobs(id,status,updated) VALUES ('old-uncertain','uncertain',0)")
                db.executemany("INSERT INTO jobs(id,status,updated) VALUES (?,'confirmed',?)",((str(i),i+1) for i in range(501)))
            s=snapshot(p)
            self.assertEqual(len(s['jobs']),500)
            self.assertEqual({r['id'] for r in s['pending_jobs']},{'old-waiting','old-uncertain'})
            self.assertNotIn('old-waiting',{r['id'] for r in s['jobs']})
