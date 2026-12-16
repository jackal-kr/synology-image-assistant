import sys, tempfile, unittest, sqlite3
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'core'))
from preferences import load, save, DEFAULT, reset_statistics
from ledger import migrate, record_preview, snapshot
class PreferencesTests(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(load(d),DEFAULT)
            cfg=dict(DEFAULT,encoder='cpu',preview_workers=4,cache_gib=10); save(cfg,d); self.assertEqual(load(d),cfg)
            with self.assertRaises(ValueError): save(dict(cfg,cache_gib=0),d)
    def test_reset_preserves_history(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'jobs.sqlite3'
            with sqlite3.connect(p) as db: migrate(db)
            record_preview(p,'JPEG','one.jpg',100,1); reset_statistics(p); record_preview(p,'HEIF','two.heic',100,1)
            s=snapshot(p); self.assertEqual(len(s['previews']),2); self.assertEqual(s['periods']['Lifetime']['previews'],{'HEIF':1})
