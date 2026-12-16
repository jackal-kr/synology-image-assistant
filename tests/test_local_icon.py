import tempfile, unittest, io, json, zipfile, os
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from local_icon import import_icon, EXTENSION, APP
class IconTests(unittest.TestCase):
    def test_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); profile=root/'profile'; (profile/'extensions').mkdir(parents=True)
            (root/'profiles.ini').write_text('[Profile0]\nPath=profile\nIsRelative=1\n')
            raw=io.BytesIO(); Image.new('RGBA',(128,128)).save(raw,format='PNG')
            with zipfile.ZipFile(profile/'extensions'/(EXTENSION+'.xpi'),'w') as z:
                z.writestr('manifest.json',json.dumps({'browser_specific_settings':{'gecko':{'id':EXTENSION}}})); z.writestr('assets/images/extension_128.png',raw.getvalue())
            with patch('local_icon.profile_roots',return_value=[root]), patch('local_icon.directory',return_value=root/'config'), patch.dict(os.environ,{'XDG_DATA_HOME':str(root/'data')}):
                self.assertTrue(import_icon()); self.assertTrue((root/'config/icon.png').is_file()); self.assertFalse(import_icon())
                self.assertTrue((root/'data/icons/hicolor/128x128/apps'/(APP+'.png')).is_file())
