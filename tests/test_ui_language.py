import tempfile, unittest, string
from pathlib import Path
from ui_language import LANGUAGES, CATALOG, resolve, save_language, selected, tr
class LanguageTests(unittest.TestCase):
    def test_complete(self):
        for key,row in CATALOG.items():
            self.assertEqual(set(row),set(LANGUAGES)-{'auto'})
            for value in row.values():
                self.assertEqual({x[1] for x in string.Formatter().parse(key) if x[1]}, {x[1] for x in string.Formatter().parse(value) if x[1]})
    def test_locale(self):
        self.assertEqual(resolve('auto',{'LANG':'cs_CZ.UTF-8'}),'cs')
        self.assertEqual(resolve('auto',{'LANG':'xx'}),'en')
        self.assertEqual(resolve('uk',{'LANG':'en'}),'uk')
    def test_save(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(selected(d),'auto'); save_language('pl',d); self.assertEqual(selected(d),'pl')
            self.assertEqual(tr('Settings','pl'),'Ustawienia')
    def test_security_warnings_translated(self):
        from local_policy import MESSAGES
        for message in MESSAGES.values():
            self.assertIn(message,CATALOG)
