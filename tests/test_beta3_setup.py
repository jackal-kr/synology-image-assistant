import importlib.util, json, tempfile, unittest, sys
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('setup_beta3',ROOT/'scripts/setup.py'); setup=importlib.util.module_from_spec(spec); spec.loader.exec_module(setup)
class SetupTests(unittest.TestCase):
    def test_preview_setup_without_tls(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); config=root/'config'; manifests=[root/'legacy/host.json',root/'xdg/host.json']; origin='moz-extension://a8557567-869d-4770-b361-76cc0b6ebfe0'
            with patch.object(setup,'directory',return_value=config),patch.object(setup,'MANIFESTS',manifests),patch.object(setup,'AUTOSTART',root/'autostart'),patch.object(setup,'origins',return_value=[origin]),patch.object(setup.os,'getuid',return_value=123),patch.object(setup,'private'),patch.object(sys,'argv',['setup.py']),patch.object(setup.subprocess,'run',return_value=SimpleNamespace(returncode=1)) as run,patch.object(setup.subprocess,'check_output',return_value=''):
                setup.main()
                self.assertEqual(json.loads((config/'service.json').read_text()),{'origin':origin,'endpoint':''})
                self.assertTrue(all(json.loads(m.read_text())['allowed_extensions']==[setup.EXT] for m in manifests))
                self.assertFalse(any('trust.py' in ' '.join(x.args[0]) for x in run.call_args_list))
    def test_refuse_conflicting_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); manifest=root/'host.json'; manifest.write_text('{}')
            with patch.object(setup,'directory',return_value=root/'config'),patch.object(setup,'MANIFESTS',[manifest]),patch.object(setup,'origins',return_value=['moz-extension://a8557567-869d-4770-b361-76cc0b6ebfe0']),patch.object(setup.os,'getuid',return_value=123),patch.object(setup,'private'),patch.object(sys,'argv',['setup.py']),patch.object(setup.subprocess,'run') as run:
                with self.assertRaises(SystemExit): setup.main()
                run.assert_not_called(); self.assertEqual(manifest.read_text(),'{}')
