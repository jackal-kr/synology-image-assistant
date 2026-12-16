import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'core'))
from python_gateway import acknowledged_server_class


class FakeServer:
    def __init__(self):
        self.calls = []

    async def _handle_event(self, eio_sid, namespace, id, data):
        self.calls.append((eio_sid, namespace, id, data))


class AckGateTests(unittest.TestCase):
    def test_only_acknowledged_known_events_reach_dispatch(self):
        async def check():
            server = acknowledged_server_class(FakeServer)()
            for id in (None, True, -1, '1'):
                await server._handle_event('sid', '/', id, ['video_upload', {}])
            await server._handle_event('sid', '/other', 1, ['upload', {}])
            await server._handle_event('sid', '/', 1, ['unknown'])
            await server._handle_event('sid', '/', 1, [])
            self.assertEqual(server.calls, [])
            for id, event in enumerate(('capability', 'upload', 'slice_upload', 'download', 'video_upload')):
                await server._handle_event('sid', '/', id, [event, {}])
            self.assertEqual(len(server.calls), 5)
            self.assertEqual(server.calls[0][2], 0)
        asyncio.run(check())

    def test_unknown_dispatch_interface_fails_closed(self):
        class Incompatible:
            async def _handle_event(self, sid, namespace, data):
                pass
        with self.assertRaises(RuntimeError):
            acknowledged_server_class(Incompatible)
        with self.assertRaises(RuntimeError):
            acknowledged_server_class(object)
