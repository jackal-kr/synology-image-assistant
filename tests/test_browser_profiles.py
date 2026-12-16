import json, tempfile, unittest, sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'core'))
from browser_discovery import origins, EXTENSION
class ProfileTests(unittest.TestCase):
    def make(self,root,uuid,absolute=False):
        root.mkdir(parents=True,exist_ok=True); p=root/'Profile 1'; p.mkdir(); (root/'profiles.ini').write_text('[Profile0]\nIsRelative='+str(int(not absolute))+'\nPath='+str(p if absolute else p.name)+'\n'); (p/'prefs.js').write_text('user_pref("extensions.webextensions.uuids", '+json.dumps(json.dumps({EXTENSION:uuid}))+');\n')
    def test_xdg_and_legacy_deduplicate(self):
        with tempfile.TemporaryDirectory() as d:
            h=Path(d); a='a8557567-869d-4770-b361-76cc0b6ebfe0'; self.make(h/'custom/mozilla/firefox',a,True); self.make(h/'.mozilla/firefox',a)
            with patch('browser_discovery.Path.home',return_value=h),patch.dict('os.environ',{'XDG_CONFIG_HOME':str(h/'custom')}): self.assertEqual(origins(),['moz-extension://'+a])
    def test_multiple(self):
        with tempfile.TemporaryDirectory() as d:
            h=Path(d); self.make(h/'.mozilla/firefox','a8557567-869d-4770-b361-76cc0b6ebfe0'); self.make(h/'snap/firefox/common/.mozilla/firefox','b8557567-869d-4770-b361-76cc0b6ebfe0')
            with patch('browser_discovery.Path.home',return_value=h),patch.dict('os.environ',{'XDG_CONFIG_HOME':str(h/'config')}): self.assertEqual(len(origins()),2)
