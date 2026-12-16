import tempfile, unittest, threading
from pathlib import Path
from unittest.mock import patch
from application import Admission
from lifecycle import command

class LifecycleTests(unittest.TestCase):
    def test_pause_drains_and_resume(self):
        a=Admission(); self.assertTrue(a.enter()); self.assertEqual(a.set_paused(True)['active'],1)
        self.assertFalse(a.enter()); a.leave(); self.assertEqual(a.status()['active'],0)
        a.set_paused(False); self.assertTrue(a.enter()); a.leave()
    def test_stop_waits_for_active(self):
        with tempfile.TemporaryDirectory() as root, patch('lifecycle.request',side_effect=[{'paused':True,'active':1},{'active':1},{'active':0}]) as req, patch('lifecycle.subprocess.run') as run, patch('lifecycle.time.sleep'):
            command(root,'stop'); self.assertEqual([x.args[1] for x in req.call_args_list],['pause','status','status']); run.assert_called_once()
    def test_failed_drain_does_not_stop(self):
        with tempfile.TemporaryDirectory() as root, patch('lifecycle.request',side_effect=[{'paused':True,'active':1},{'active':1}]), patch('lifecycle.subprocess.run') as run:
            with self.assertRaises(TimeoutError): command(root,'restart',timeout=0)
            run.assert_not_called()
    def test_failed_control_does_not_stop(self):
        with tempfile.TemporaryDirectory() as root, patch('lifecycle.request',side_effect=OSError('unavailable')), patch('lifecycle.subprocess.run') as run:
            with self.assertRaises(OSError): command(root,'stop')
            run.assert_not_called()
    def test_private_admission_http(self):
        from application import Server,Handler
        from control import publish,request
        import os
        with tempfile.TemporaryDirectory() as root:
            addr=Path(root)/'core.sock'
            with Server(str(addr),Handler) as server:
                os.chmod(addr,0o600); publish(root,addr)
                t=threading.Thread(target=server.serve_forever); t.start()
                try:
                    self.assertTrue(server.admission.enter())
                    self.assertEqual(request(root,'pause')['active'],1)
                    self.assertFalse(server.admission.enter()); server.admission.leave()
                    self.assertEqual(request(root,'status')['active'],0)
                    self.assertFalse(request(root,'resume')['paused'])
                finally: server.shutdown(); t.join()

    def test_exit_inactive(self):
        from lifecycle import stop_for_exit
        with tempfile.TemporaryDirectory() as root, patch('lifecycle.subprocess.run') as run, patch('lifecycle.request') as req:
            run.return_value.stdout='inactive\n'; stop_for_exit(root)
            self.assertEqual(run.call_count,1); req.assert_not_called()
    def test_exit_active(self):
        from lifecycle import stop_for_exit
        with tempfile.TemporaryDirectory() as root, patch('lifecycle.subprocess.run') as run, patch('lifecycle.request',side_effect=[{'active':0},{'active':0}]) as req:
            run.return_value.stdout='active\n'; stop_for_exit(root)
            self.assertEqual([x.args[1] for x in req.call_args_list],['pause','status'])
            self.assertEqual(run.call_args.args[0][-2:],['stop','synology-image-assistant.service'])
    def test_exit_failed(self):
        from lifecycle import stop_for_exit
        with tempfile.TemporaryDirectory() as root, patch('lifecycle.subprocess.run') as run, patch('lifecycle.request') as req:
            run.return_value.stdout='failed\n'; stop_for_exit(root)
            req.assert_not_called(); self.assertEqual(run.call_count,2)
            self.assertEqual(run.call_args.args[0][-2:],['stop','synology-image-assistant.service'])
    def test_exit_transition_refused(self):
        from lifecycle import stop_for_exit
        with tempfile.TemporaryDirectory() as root, patch('lifecycle.subprocess.run') as run, patch('lifecycle.request') as req:
            run.return_value.stdout='activating\n'
            with self.assertRaises(ValueError): stop_for_exit(root)
            req.assert_not_called(); self.assertEqual(run.call_count,1)
