"""Maintenance regression coverage without a running GNOME session."""
import asyncio
import importlib.util
import os
import signal
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from browser_presence import BrowserPresence
from tray_registration import Registration, contains_item
import diagnostics

ROOT=Path(__file__).resolve().parents[1]

class BrowserPresenceTests(unittest.TestCase):
    def test_30_second_reconnects_are_coalesced(self):
        events=[]; pending=[]
        class Timer:
            def __init__(self, cb): self.callback=cb; self.cancelled=False
            def cancel(self): self.cancelled=True
            def fire(self):
                if not self.cancelled: self.callback()
        def schedule(delay, callback):
            self.assertEqual(delay,90); timer=Timer(callback); pending.append(timer); return timer
        presence=BrowserPresence(events.append,schedule)
        for i in range(50):
            presence.connected(str(i)); presence.connected('brief'); presence.disconnected('brief'); presence.disconnected(str(i))
        for timer in pending[:-1]: timer.fire()
        self.assertEqual(events,['browser_connected'])
        pending[-1].fire(); self.assertEqual(events,['browser_connected','browser_disconnected'])
        presence.connected('new'); self.assertEqual(events[-1],'browser_connected')
        presence.disconnected('new'); presence.close(); pending[-1].fire()
        self.assertEqual(events.count('browser_disconnected'),1)
    def test_disconnect_unknown_and_other_active_session(self):
        schedule=Mock(); events=[]; p=BrowserPresence(events.append,schedule)
        p.connected('a'); p.connected('b'); p.disconnected('unknown'); p.disconnected('a')
        schedule.assert_not_called(); self.assertEqual(events,['browser_connected'])

class RegistrationTests(unittest.TestCase):
    def test_watcher_item_formats(self):
        name='org.kde.StatusNotifierItem.ImageAssistant'; unique=':1.55'; path='/StatusNotifierItem'
        for item in (name,name+path,unique,unique+path): self.assertTrue(contains_item([item],name,unique,path))
        self.assertFalse(contains_item(['/StatusNotifierItem',':1.56/StatusNotifierItem','other'],name,unique,path))
    def test_registration_transition_logging(self):
        events=[]; state=Registration(events.append)
        state.confirmed(); state.confirmed(); state.missing(); state.failed(); state.failed(); state.confirmed(); state.confirmed()
        self.assertEqual(events,['tray_registered','tray_registration_failed','tray_registration_restored'])

class FakeVariant:
    def __init__(self, signature, value): self.signature=signature; self.value=value
    def unpack(self): return self.value

class FakeBus:
    def __init__(self): self.calls=[]
    def call(self,*args): self.calls.append(args)
    def call_finish(self,result):
        if isinstance(result,Exception): raise result
        return FakeVariant('',result)
    def get_unique_name(self): return ':1.55'
    def finish(self,index,result):
        args=self.calls[index]; args[-2](self,result,args[-1])

class TrayRecoveryTests(unittest.TestCase):
    def setUp(self):
        # Use the real tray callbacks and simulated asynchronous D-Bus replies.
        class Error(Exception): pass
        gi=types.ModuleType('gi'); gi.require_version=lambda *_:None
        repository=types.ModuleType('gi.repository')
        repository.Gio=types.SimpleNamespace(DBusCallFlags=types.SimpleNamespace(NONE=0))
        repository.GLib=types.SimpleNamespace(Variant=FakeVariant,VariantType=types.SimpleNamespace(new=lambda t:t),Error=Error)
        repository.GLibUnix=repository.GdkPixbuf=types.SimpleNamespace()
        gi.repository=repository
        spec=importlib.util.spec_from_file_location('maintenance_test_tray',ROOT/'desktop/tray.py')
        module=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,{'gi':gi,'gi.repository':repository}): spec.loader.exec_module(module)
        self.module=module; self.Error=Error
        self.events=[]; t=module.Tray.__new__(module.Tray); self.tray=t; t.bus=FakeBus()
        t.registration=Registration(self.events.append); t.registration_generation=0; t.registration_pending=False; t.watcher_owner=None
        t.name_owned=False; t.stopping=t.busy=False; t.exit_code=0
    def test_startup_waits_for_both_names_and_recovers_missing_item(self):
        t=self.tray; bus=t.bus; t.watcher_up(None,'watcher',':1.28'); self.assertEqual(bus.calls,[])
        t.acquired(); self.assertEqual(bus.calls[-1][3],'Get'); bus.finish(0,(['other'],))
        self.assertEqual(bus.calls[-1][3],'RegisterStatusNotifierItem'); bus.finish(1,())
        bus.finish(2,([self.module.NAME],)); self.assertEqual(self.events,['tray_registered'])
        t.verification_tick(); bus.finish(3,([],)); self.assertEqual(self.events[-1],'tray_registration_failed')
        bus.finish(4,()); bus.finish(5,([self.module.NAME],)); self.assertEqual(self.events[-1],'tray_registration_restored')
        t.verification_tick(); bus.finish(6,([self.module.NAME],)); self.assertEqual(len(bus.calls),7)
        self.assertEqual(len(self.events),3)
    def test_watcher_replacement_ignores_stale_callback(self):
        t=self.tray; bus=t.bus; t.acquired(); t.watcher_up(None,'watcher',':1.28'); t.watcher_down(); t.watcher_up(None,'watcher',':1.90')
        bus.finish(0,([self.module.NAME],)); self.assertFalse(t.registration.registered)
        self.assertTrue(t.registration_pending); bus.finish(1,([],)); self.assertEqual(bus.calls[-1][0],':1.90')
        bus.finish(2,self.Error('failed')); self.assertEqual(self.events,['tray_registration_failed'])
        t.verification_tick(); bus.finish(3,([self.module.NAME],)); self.assertEqual(self.events[-1],'tray_registration_restored')
    def test_no_registration_during_explicit_exit(self):
        t=self.tray; t.acquired(); t.watcher_up(None,'watcher',':1.28'); t.busy=True
        t.bus.finish(0,([],)); self.assertEqual(len(t.bus.calls),1)
        t.verification_tick(); self.assertEqual(len(t.bus.calls),1)

    def test_bus_name_loss_is_failure_but_intentional_exit_is_not(self):
        t=self.tray; t.name_owned=True; t.loop=Mock()
        with patch.object(self.module,'diagnostic'), patch.object(t,'notify'):
            t.busy=True; t.lost(); self.assertFalse(t.stopping)
            t.exit_done(); self.assertTrue(t.stopping); self.assertEqual(t.exit_code,0)
            t.busy=t.stopping=False; t.name_owned=True; t.lost()
            self.assertTrue(t.stopping); self.assertEqual(t.exit_code,1)


class GatewayShutdownTests(unittest.IsolatedAsyncioTestCase):
    async def test_idle_websocket_closes_without_heartbeat_delay(self):
        # Real aiohttp transport, simulated Socket.IO server. The separate
        # wire lab must still be run against the installed Socket.IO version.
        import aiohttp
        from aiohttp import web
        import python_gateway
        class FakeEngine:
            def __init__(self): self.disconnected=False
            async def disconnect(self): self.disconnected=True
        class FakeSocketIO:
            instance=None
            def __init__(self,**kwargs):
                FakeSocketIO.instance=self; self.eio=FakeEngine(); self.handlers={}; self.stopped=False
            async def _handle_event(self,eio_sid,namespace,id,data): pass
            def on(self,event,handler): self.handlers[event]=handler
            def attach(self,app):
                async def websocket(request):
                    ws=web.WebSocketResponse(); await ws.prepare(request)
                    await self.handlers['connect']('sid',{'HTTP_ORIGIN':request.headers['Origin']})
                    await ws.send_str('connected')
                    async for msg in ws: pass
                    await self.handlers['disconnect']('sid')
                    return ws
                app.router.add_get('/socket.io/',websocket)
            async def shutdown(self): self.stopped=True
        origin='moz-extension://12345678-1234-1234-1234-123456789abc'
        module=types.ModuleType('socketio'); module.AsyncServer=FakeSocketIO
        with tempfile.TemporaryDirectory() as temp, patch.dict(sys.modules,{'socketio':module}), patch.object(python_gateway,'diagnostic'):
            app=python_gateway.create_gateway(origin,str(Path(temp)/'unused.sock'))
            runner=web.AppRunner(app,shutdown_timeout=5); await runner.setup()
            try:
                site=web.TCPSite(runner,'127.0.0.1',0); await site.start()
                port=runner.addresses[0][1]
                async with aiohttp.ClientSession() as session:
                    async with session.ws_connect(f'http://127.0.0.1:{port}/socket.io/?transport=websocket',headers={'Origin':origin}) as ws:
                        self.assertEqual((await ws.receive()).data,'connected')
                        # Keep the websocket open. Shutdown must close it.
                        await asyncio.wait_for(runner.cleanup(),timeout=3)
                        self.assertTrue(FakeSocketIO.instance.eio.disconnected)
                        self.assertTrue(FakeSocketIO.instance.stopped)
            finally: await runner.cleanup()

class RestartDiagnosticsTests(unittest.TestCase):
    def test_restart_counter_is_sanitized(self):
        with patch('diagnostics.subprocess.run') as run, patch('diagnostics.event') as event:
            run.return_value.stdout='2\n'; diagnostics.record_restart('tray')
            event.assert_called_once_with('service_restarted',component='tray',count=2)
            event.reset_mock(); run.return_value.stdout='0\n'; diagnostics.record_restart('backend'); event.assert_not_called()
            run.return_value.stdout='secret'; diagnostics.record_restart('tray'); event.assert_not_called()
            diagnostics.record_restart('invalid'); self.assertEqual(run.call_count,3)

class SupervisorTests(unittest.TestCase):
    def simulate(self, unexpected=False):
        # Run the actual shell supervisor with minimal fake child processes.
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); (root/'core').mkdir(); (root/'scripts').mkdir(); (root/'runtime').mkdir(); (root/'cache').mkdir()
            run=root/'scripts/run.sh'; run.write_text((ROOT/'scripts/run.sh').read_text().replace('/usr/bin/python3',sys.executable))
            (root/'socketio.py').write_text('')  # test-only preflight stub
            (root/'core/diagnostics.py').write_text('def event(name, **fields):\n    import json, os\n    with open(os.environ["TEST_EVENTS"],"a") as f: f.write(json.dumps([name,fields])+"\\n")\n')
            (root/'core/application.py').write_text('import sys,socket,signal,time\ns=socket.socket(socket.AF_UNIX); s.bind(sys.argv[1]); s.listen()\nsignal.signal(signal.SIGTERM,lambda *_:sys.exit(0))\nwhile True: time.sleep(.1)\n')
            (root/'core/python_gateway.py').write_text('import os,signal,sys,time\nsignal.signal(signal.SIGTERM,lambda *_:sys.exit(0))\nopen(os.environ["TEST_READY"],"w").close()\nif os.environ["TEST_UNEXPECTED"]=="1": sys.exit(0)\nwhile True: time.sleep(.1)\n')
            ready=root/'ready'; events=root/'events'; env=os.environ.copy(); env.update(ASSISTANT_ORIGIN='moz-extension://12345678-1234-1234-1234-123456789abc',XDG_RUNTIME_DIR=str(root/'runtime'),XDG_CACHE_HOME=str(root/'cache'),PYTHONPATH=str(root),TEST_READY=str(ready),TEST_EVENTS=str(events),TEST_UNEXPECTED=str(int(unexpected)))
            p=subprocess.Popen(['bash',str(run)],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,start_new_session=True)
            try:
                deadline=time.monotonic()+8
                while not ready.exists() and p.poll() is None and time.monotonic()<deadline: time.sleep(.02)
                self.assertTrue(ready.exists(), 'Gateway stub did not start')
                if not unexpected: p.send_signal(signal.SIGTERM)
                out,err=p.communicate(timeout=5)
                self.assertEqual(p.returncode,1 if unexpected else 0, (out,err))
                self.assertEqual(list((root/'runtime').iterdir()),[])
                self.assertEqual(list((root/'cache'/'synology-image-assistant').iterdir()),[])
                if unexpected: self.assertIn('child_exited',events.read_text())
                else: self.assertFalse(events.exists())
            finally:
                if p.poll() is None: os.killpg(p.pid,signal.SIGKILL); p.communicate()
    def test_normal_termination_returns_success(self): self.simulate()
    def test_unexpected_clean_child_exit_is_failure(self): self.simulate(unexpected=True)

if __name__=='__main__': unittest.main()
