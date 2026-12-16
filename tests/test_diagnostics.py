import json, os, tempfile, unittest, threading
from pathlib import Path
from unittest.mock import patch
import diagnostics

class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.root=Path(t.name)/'state'/'diagnostics'; p=patch('diagnostics.directory',return_value=self.root); p.start(); self.addCleanup(p.stop)
    def test_export_and_redaction(self):
        diagnostics.event('security_blocked',reason='certificate_untrusted_routed',destination='192.168.1.7',port=5001,url='https://nas/?tid=secret',token='secret',detail='secret',interface='tun0',format='secret')
        report=diagnostics.export_text(); self.assertNotIn('secret',report); row=json.loads(report)
        self.assertEqual(row['destination'],'192.168.1.7'); self.assertEqual(row['reason'],'certificate_untrusted_routed'); self.assertIn('Verify NAS identity',row['guidance'])
        self.assertEqual(self.root.stat().st_mode&0o777,0o700)
        self.assertEqual((self.root/'events.jsonl').stat().st_mode&0o777,0o600)
        p=self.root.parent/'report.txt'; diagnostics.write_report(p,report); self.assertEqual(p.stat().st_mode&0o777,0o600); self.assertEqual(p.read_text(),report)
    def test_rotation_and_concurrency(self):
        with patch('diagnostics.MAX_BYTES',256):
            def write():
                for i in range(20): diagnostics.event('request_finished',operation='upload',duration_ms=i,success=True)
            threads=[threading.Thread(target=write) for _ in range(3)]
            for t in threads:t.start()
            for t in threads:t.join()
            self.assertLessEqual(len(list(self.root.glob('events.jsonl*'))),5)
            self.assertTrue(all(p.stat().st_size<=256 for p in self.root.glob('events.jsonl*')))
            rows=[json.loads(line) for line in diagnostics.export_text().splitlines()]; self.assertTrue(rows); self.assertTrue(all(r['event']=='request_finished' for r in rows))
    def test_empty_and_unsafe_file(self):
        self.assertIn('No diagnostic events',diagnostics.export_text())
        diagnostics.event('core_started'); path=self.root/'events.jsonl'; path.unlink(); outside=self.root.parent/'other'; outside.write_text('secret'); path.symlink_to(outside)
        diagnostics.event('core_stopped'); self.assertEqual(outside.read_text(),'secret'); self.assertNotIn('secret',diagnostics.export_text())
    def test_export_validates_stored_fields(self):
        diagnostics.event('core_started'); path=self.root/'events.jsonl'
        with path.open('a') as f: f.write('{"time":"2026-01-01T00:00:00+00:00","event":"security_blocked","reason":"invalid_upload","url":"secret","guidance":"secret"}\n')
        self.assertNotIn('secret',diagnostics.export_text())
    def test_clear_all_rotations_and_resume(self):
        diagnostics.clear_logs()
        with patch('diagnostics.MAX_BYTES',256):
            for i in range(30): diagnostics.event('request_finished',operation='upload',duration_ms=i)
            self.assertEqual(len(list(self.root.glob('events.jsonl*'))),5)
            other=self.root/'unrelated'; other.write_text('keep')
            diagnostics.clear_logs()
            self.assertFalse(list(self.root.glob('events.jsonl*')))
            self.assertEqual(other.read_text(),'keep')
            self.assertTrue((self.root/'lock').exists())
            self.assertIn('No diagnostic events',diagnostics.export_text())
            diagnostics.clear_logs()
            diagnostics.event('core_started')
            self.assertEqual(json.loads(diagnostics.export_text())['event'],'core_started')
    def test_clear_refuses_unsafe_file_before_deleting(self):
        diagnostics.event('core_started')
        outside=self.root.parent/'other'; outside.write_text('keep')
        (self.root/'events.jsonl.1').symlink_to(outside)
        with self.assertRaises(ValueError): diagnostics.clear_logs()
        self.assertTrue((self.root/'events.jsonl').exists())
        self.assertEqual(outside.read_text(),'keep')
    def test_clear_concurrent_writer(self):
        def write():
            for i in range(100): diagnostics.event('request_finished',duration_ms=i)
        t=threading.Thread(target=write); t.start()
        for _ in range(10): diagnostics.clear_logs()
        t.join(); diagnostics.clear_logs(); diagnostics.event('core_stopped')
        self.assertEqual(json.loads(diagnostics.export_text())['event'],'core_stopped')
