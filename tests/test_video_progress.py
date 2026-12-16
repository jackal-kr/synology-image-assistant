import sys, time, unittest, tempfile, subprocess, shutil
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'core'))
from media.video_engine import progress_values, convert

class VideoProgressTests(unittest.TestCase):
    def test_values(self):
        p=progress_values({'out_time_us':'5000000','speed':'2x'},10,time.monotonic(),'cpu')
        self.assertEqual(p['percent'],50); self.assertEqual(p['eta'],2.5)
        p=progress_values({'out_time_us':'20000000','speed':'nan'},10,time.monotonic(),'vaapi')
        self.assertEqual(p['percent'],99.9); self.assertIsNone(p['speed']); self.assertIsNone(p['eta'])
        self.assertIsNone(progress_values({},None,time.monotonic(),'cpu')['percent'])
    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg required')
    def test_real_conversion(self):
        with tempfile.TemporaryDirectory() as d:
            src=Path(d)/'source.mp4'; dst=Path(d)/'out.mp4'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=size=128x128:rate=10','-t','2','-c:v','libx264',str(src)],check=True)
            reports=[]
            result=convert(src,dst,encoder='cpu',progress_callback=reports.append)
            self.assertEqual(result['encoder'],'cpu'); self.assertTrue(dst.is_file())
            self.assertTrue(any(r['percent'] is not None for r in reports)); self.assertTrue(all(r['encoder']=='cpu' for r in reports))
    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg required')
    def test_kernel_rendition_limit(self):
        with tempfile.TemporaryDirectory() as d:
            src=Path(d)/'source.mp4'; dst=Path(d)/'out.mp4'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=128x128:rate=10','-t','2','-c:v','libx264',str(src)],check=True)
            with self.assertRaises(RuntimeError):
                convert(src,dst,encoder='cpu',progress_callback=lambda _:None,max_output_bytes=1024)
            self.assertFalse(dst.exists())
            reports=[]
            with src.open('rb') as f:
                result=convert(None,dst,encoder='cpu',source_fd=f.fileno(),progress_callback=reports.append,max_output_bytes=1024**2)
            self.assertTrue(0<result['output_bytes']<1024**2)
