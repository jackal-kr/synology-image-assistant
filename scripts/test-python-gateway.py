#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the experimental gateway over the real Engine.IO 4 WebSocket wire.

Uses an isolated mock core, ephemeral loopback port and synthetic data only.
Does not stop the installed service or use NAS settings or credentials.
"""
import asyncio
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import aiohttp
from aiohttp import web

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'core'))
from python_gateway import create_gateway

ORIGIN = 'moz-extension://12345678-1234-1234-1234-123456789abc'


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


async def receive_text(ws):
    while True:
        msg = await ws.receive(timeout=20)
        require(msg.type == aiohttp.WSMsgType.TEXT, 'Expected text protocol frame')
        if msg.data == '2':
            await ws.send_str('3')
            continue
        return msg.data


async def acknowledgment(ws, number):
    frame = await receive_text(ws)
    prefix = f'43{number}'
    require(frame.startswith(prefix + '['), 'Unexpected acknowledgment ID or frame')
    args = json.loads(frame[len(prefix):])
    require(isinstance(args, list) and len(args) == 1 and isinstance(args[0], dict), 'Unexpected acknowledgment payload')
    return args[0]


async def run():
    with tempfile.TemporaryDirectory(prefix='ia-wire-test-') as tmp:
        path = Path(tmp) / 'core.sock'
        lab = subprocess.Popen([sys.executable, str(ROOT / 'tests/support/protocol_lab.py'), str(path), '--simulate'])
        runner = None
        try:
            for _ in range(100):
                if path.is_socket():
                    break
                require(lab.poll() is None, 'Mock core exited')
                await asyncio.sleep(.05)
            require(path.is_socket(), 'Mock core did not start')
            app = create_gateway(ORIGIN, str(path), mode='delivery', ping_interval=2, ping_timeout=5)
            runner = web.AppRunner(app, access_log=None)
            await runner.setup()
            site = web.TCPSite(runner, '127.0.0.1', 0)
            await site.start()
            port = runner.addresses[0][1]
            url = f'http://127.0.0.1:{port}/socket.io/?EIO=4&transport=websocket'
            async with aiohttp.ClientSession(trust_env=False) as session:
                for headers in ({}, {'Origin': 'https://example.invalid'}):
                    try:
                        async with session.ws_connect(url, headers=headers):
                            raise RuntimeError('Unauthorized origin accepted')
                    except aiohttp.WSServerHandshakeError as exc:
                        require(exc.status == 403, 'Wrong origin rejection status')
                print('PASS: missing and incorrect origins rejected', flush=True)
                async with session.get(f'http://127.0.0.1:{port}/health') as response:
                    health = await response.json()
                    require(health['gateway'] == 'python' and health['mode'] == 'delivery', 'Incorrect production mode health')
                print('PASS: Python delivery-mode health', flush=True)
                async with session.ws_connect(url, headers={'Origin': ORIGIN}, max_msg_size=33*1024*1024) as ws:
                    require((await receive_text(ws)).startswith('0{'), 'Missing Engine.IO handshake')
                    await ws.send_str('40')
                    require((await receive_text(ws)).startswith('40'), 'Namespace connection failed')
                    await ws.send_str('420["capability",{}]')
                    initial = await acknowledgment(ws, 0)
                    require(initial.get('version') == '0.0.8', 'Capability protocol mismatch')
                    print('PASS: Engine.IO 4 / Socket.IO connection and ACK 0', flush=True)
                    await ws.send_str('42["video_upload",{}]')
                    await asyncio.sleep(.2)
                    await ws.send_str('421["capability",{}]')
                    next_result = await acknowledgment(ws, 1)
                    require(next_result['lab_request_count'] == initial['lab_request_count'] + 1, 'No-ACK request reached core')
                    print('PASS: unacknowledged video upload suppressed', flush=True)
                    payload = os.urandom(20*1024*1024)
                    await ws.send_str('451-2["slice_upload",{"arrayBuffer":{"_placeholder":true,"num":0}}]')
                    await ws.send_bytes(payload)
                    result = await acknowledgment(ws, 2)
                    require(result.get('sha256') == hashlib.sha256(payload).hexdigest(), 'Binary attachment changed')
                    print('PASS: 20 MiB binary attachment integrity', flush=True)
                    await ws.send_str('423["video_upload",{"code":2023}]')
                    require((await acknowledgment(ws, 3)).get('code') == 2023, 'Error acknowledgment changed')
                    print('PASS: uncertain delivery code preserved (mock only)', flush=True)
                    await ws.send_str('425["download",{}]')
                    require((await acknowledgment(ws, 5)).get('success') is True, 'Download not forwarded in delivery mode')
                    print('PASS: delivery-mode download forwarding (mock only)', flush=True)
                    await ws.send_str('424["video_upload",{"delayMs":4500}]')
                    require((await acknowledgment(ws, 4)).get('success') is True, 'Delayed acknowledgment failed')
                    print('PASS: heartbeat during delayed acknowledgment', flush=True)
        finally:
            if runner is not None:
                await runner.cleanup()
            lab.terminate()
            try:
                lab.wait(timeout=5)
            except subprocess.TimeoutExpired:
                lab.kill()
                lab.wait()


if __name__ == '__main__':
    try:
        import socketio
    except ImportError:
        sys.exit('Missing python-socketio; install python3-socketio and python3-aiohttp from Ubuntu repositories.')
    asyncio.run(run())
    print('All isolated wire-protocol checks passed. Production NAS compatibility is not established.')
