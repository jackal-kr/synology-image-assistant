# SPDX-License-Identifier: GPL-3.0-or-later
import base64, io, os, sqlite3, sys, tempfile, unittest, threading
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'core'),str(ROOT/'core/media')]
from heif_limits import check_dimensions, image_slot, primary_dimensions
from image_engine import convert
from failure_reasons import safe_reason
from ledger import migrate, snapshot, record_failure, record_preview
from presentation import filtered_history

class LargePreviewTests(unittest.TestCase):
    def test_pixel_boundary(self):
        self.assertFalse(check_dimensions(8160,4592))
        self.assertTrue(check_dimensions(16320,9180))
        self.assertTrue(check_dimensions(20000,12500))
        for w,h in [(20000,12501),(32769,1),(0,100),(-1,200)]:
            with self.assertRaisesRegex(ValueError,'Image resolution exceeds limit'): check_dimensions(w,h)

    def test_resources_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{},clear=True):
            with patch('heif_limits.available_memory',return_value=1024**3):
                with self.assertRaisesRegex(ValueError,'Insufficient memory'):
                    with image_slot(True,tmp): self.fail('unexpected admission')
            with image_slot(False,tmp): pass

    def test_large_exclusive_slot(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{'ASSISTANT_IMAGE_LOCK':str(Path(tmp)/'image.lock')}), patch('heif_limits.available_memory',return_value=8*1024**3):
            attempting=threading.Event(); entered=threading.Event()
            def large():
                attempting.set()
                with image_slot(True,tmp): entered.set()
            with image_slot(False,tmp):
                thread=threading.Thread(target=large,daemon=True); thread.start()
                self.assertTrue(attempting.wait(2))
                self.assertFalse(entered.wait(.1))
            self.assertTrue(entered.wait(2)); thread.join(2)

    def test_large_path_simulated_heif(self):
        # Simulate the external decoder with a small PNG. Verify classification,
        # timeout and decoder options, not real high-resolution HEVC decoding.
        def decoder(cmd,**kwargs):
            self.assertIn('--png-compression-level',cmd)
            self.assertEqual(kwargs['timeout'],120)
            Image.new('RGB',(800,400),'red').save(cmd[-1])
        with patch('image_engine.primary_dimensions',return_value=(16320,9180)), patch('heif_limits.available_memory',return_value=8*1024**3), patch('image_engine.subprocess.run',side_effect=decoder):
            result=convert(b'\x00\x00\x00\x18ftypheic'+b'fixture',metadata=True)
        self.assertEqual(result['_decoded_format'],'HEIF')
        self.assertEqual(set(result),{'xl','m','sm','_decoded_format'})

    def test_reject_before_decoder(self):
        with patch('image_engine.primary_dimensions',return_value=(20000,20000)),patch('image_engine.subprocess.run') as decoder:
            with self.assertRaisesRegex(ValueError,'Image resolution exceeds limit'):
                convert(b'\x00\x00\x00\x18ftypheic'+b'fixture')
            decoder.assert_not_called()

    def test_bad_heif_metadata(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'broken.heic';p.write_bytes(b'bad data')
            with self.assertRaisesRegex(ValueError,'HEIC metadata unavailable'): primary_dimensions(p)

    def test_failure_history_no_credentials_or_count(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'jobs.sqlite3'
            with closing(sqlite3.connect(p)) as db, db: migrate(db)
            secret='https://nas.invalid/?password=SECRET&tid=SECRET'
            record_failure(p,'photo.heic',secret)
            record_failure(p,'large.heic','Image resolution exceeds limit')
            record_preview(p,'JPEG','ok.jpg',100,1)
            data=snapshot(p)
            self.assertEqual(data['preview_counts'],{'JPEG':1})
            self.assertEqual(len(filtered_history(data,'Failed')),2)
            self.assertNotIn('SECRET',repr(data))
            self.assertEqual(safe_reason(secret),'Invalid media request')
