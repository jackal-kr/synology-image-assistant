# SPDX-License-Identifier: GPL-3.0-or-later
import base64, io, json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'core'))
from transfer import Transfers

class MediaTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.dir=Path(self.tmp.name)
    def preview(self,source):
        with source.open('rb') as f:
            p=subprocess.run([sys.executable,str(ROOT/'core/media/media_worker.py'),'dataurl','--fd',str(f.fileno())],pass_fds=(f.fileno(),),capture_output=True,timeout=60,check=True)
        result=json.loads(p.stdout)
        return result
    def test_jpeg_orientation(self):
        path=self.dir/'rotated.jpg'; im=Image.new('RGB',(800,400),'red'); exif=im.getexif(); exif[274]=6; im.save(path,exif=exif)
        result=self.preview(path); self.assertEqual(result['_decoded_format'],'JPEG')
        self.assertEqual(set(result),{'xl','m','sm','_decoded_format'})
        with Image.open(io.BytesIO(base64.b64decode(result['xl'].split(',')[1]))) as out: self.assertEqual(out.size,(400,800))
    @unittest.skipUnless(shutil.which('heif-enc') and shutil.which('heif-convert'),'libheif encoder and decoder required')
    def test_heic(self):
        listing=subprocess.check_output(['heif-enc','--list-encoders'],text=True)
        heic=listing.split('HEIC encoders:',1)[-1].split('JPEG encoders:',1)[0]
        if not any(line.lstrip().startswith('- ') for line in heic.splitlines()): self.skipTest('No HEIC encoder plugin installed')
        source=self.dir/'image.png'; target=self.dir/'image.heic'; Image.new('RGB',(320,240),'blue').save(source)
        subprocess.run(['heif-enc',str(source),'-o',str(target)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
        self.assertEqual(self.preview(target)['_decoded_format'],'HEIF')
    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg required')
    def test_video_preview_and_conversion(self):
        source=self.dir/'clip.mp4'; target=self.dir/'converted.mp4'
        subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-f','lavfi','-i','testsrc2=size=320x240:rate=10','-t','1','-c:v','libx265','-threads','2','-x265-params','pools=1:log-level=error',str(source)],check=True,timeout=30)
        self.assertEqual(self.preview(source)['_decoded_format'],'VIDEO')
        sys.path.insert(0,str(ROOT/'core/media'))
        from video_engine import convert
        result=convert(source,target,encoder='cpu',timeout=30)
        self.assertEqual(result['output_codec'],'h264'); self.assertFalse(result['nas_uploaded']); self.assertGreater(target.stat().st_size,0)
    def test_spool(self):
        store=Transfers(self.dir,maximum=1,limit=8,reserve=0); self.addCleanup(store.close)
        _,token=store.receive(io.BytesIO(b'abcd'),4,{'firstSlice':True,'lastSlice':False,'tempFileName':''})
        with self.assertRaises(ValueError): store.receive(io.BytesIO(b'x'),1,{'firstSlice':False,'lastSlice':True,'tempFileName':'../../x'})
        with self.assertRaises(ValueError): store.receive(io.BytesIO(b'x'),1)
        f,_=store.receive(io.BytesIO(b'efgh'),4,{'firstSlice':False,'lastSlice':True,'tempFileName':token})
        self.assertEqual(f.read(),b'abcdefgh'); store.release(f); self.assertEqual(store.active,0)
        with self.assertRaises(ValueError): store.receive(io.BytesIO(b'a'),2)
        self.assertEqual(list(self.dir.iterdir()),[])
if __name__=='__main__': unittest.main()
