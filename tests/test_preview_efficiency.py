import base64, io, sys, unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image, ImageOps
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'core/media'))
from image_engine import convert, SIZES, target_size

class PreviewEfficiencyTests(unittest.TestCase):
    def test_identity_orientation_does_not_copy(self):
        im=Image.new('RGB',(960,640),'blue'); buf=io.BytesIO(); im.save(buf,'PNG')
        with patch('image_engine.ImageOps.exif_transpose',side_effect=AssertionError('unnecessary copy')):
            actual=convert(buf.getvalue())
        with Image.open(io.BytesIO(buf.getvalue())) as src:
            old=ImageOps.exif_transpose(src).convert('RGB')
            for key,edge in SIZES.items():
                size=target_size(*old.size,edge)
                thumb=old.resize(size,Image.Resampling.LANCZOS) if size!=old.size else old
                out=io.BytesIO(); thumb.save(out,'JPEG',quality=90,subsampling=2,progressive=False,optimize=True)
                self.assertEqual(base64.b64decode(actual[key].split(',')[1]),out.getvalue())
    def test_orientation_transform_retained(self):
        im=Image.new('RGB',(800,400),'red'); exif=im.getexif(); exif[274]=6
        buf=io.BytesIO(); im.save(buf,'JPEG',exif=exif)
        result=convert(buf.getvalue())
        with Image.open(io.BytesIO(base64.b64decode(result['xl'].split(',')[1]))) as out:
            self.assertEqual(out.size,(400,800))
