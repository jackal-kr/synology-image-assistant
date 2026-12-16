#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Python Socket.IO gateway. Guard dispatch against unacknowledged requests."""
import asyncio
import base64
import json
import inspect
import os
import re
import time
from pathlib import Path

import aiohttp
from aiohttp import web
from browser_discovery import ORIGIN_PATTERN
from diagnostics import event as diagnostic

LIMIT = 32 * 1024 * 1024
EVENTS = ('capability', 'upload', 'slice_upload', 'download', 'video_upload')
SAFE_META = ('convertThumbnail', 'keepFile', 'sliceInfo', 'name', 'filename')


def failure(code=9001):
    return {'success': False, 'code': code, 'reason': 'Processing service unavailable or request unsupported'}


def split_request(args):
    if len(args) > 1 or (args and not isinstance(args[0], dict)):
        raise ValueError('Invalid event arguments')
    meta = dict(args[0]) if args else {}
    body = meta.pop('arrayBuffer', b'')
    if not isinstance(body, bytes) or len(body) > LIMIT:
        raise ValueError('Invalid binary attachment')
    encoded = json.dumps(meta, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
    if len(encoded) > 12288:
        raise ValueError('Metadata too large')
    return meta, body


async def forward(session, event, meta, body):
    encoded = base64.b64encode(json.dumps(meta, ensure_ascii=False, separators=(',', ':')).encode()).decode('ascii')
    timeout = aiohttp.ClientTimeout(total=1350 if event == 'video_upload' else 1100)
    headers = {'X-Event': event, 'X-Metadata': encoded}
    async with session.post('http://localhost/request', headers=headers, data=body,
                            timeout=timeout, allow_redirects=False) as response:
        if response.status != 200:
            raise ValueError('Core rejected request')
        data = bytearray()
        async for part in response.content.iter_chunked(65536):
            data.extend(part)
            if len(data) > LIMIT:
                raise ValueError('Core response too large')
        result = json.loads(data)
        if not isinstance(result, dict):
            raise ValueError('Invalid core response')
        return result


def acknowledged_server_class(base):
    """Guard the dispatch boundary before any application handler runs.

    This is a private python-socketio 5.x interface; reject unknown signatures
    instead of silently forwarding an unacknowledged request.
    """
    expected = ('self', 'eio_sid', 'namespace', 'id', 'data')
    hook = getattr(base, '_handle_event', None)
    if not inspect.iscoroutinefunction(hook) or tuple(inspect.signature(hook).parameters) != expected:
        raise RuntimeError('Unsupported Socket.IO event dispatch interface')

    class AcknowledgedServer(base):
        async def _handle_event(self, eio_sid, namespace, id, data):
            if namespace not in (None, '/') or type(id) is not int or id < 0:
                return
            if not isinstance(data, list) or not data or not isinstance(data[0], str) or data[0] not in EVENTS:
                return
            return await super()._handle_event(eio_sid, namespace, id, data)

    return AcknowledgedServer


def create_gateway(origin, core_path, *, mode='preview', ping_interval=25, ping_timeout=20):
    import socketio

    if not re.fullmatch(ORIGIN_PATTERN, origin or ''):
        raise ValueError('Explicit Firefox extension origin required')
    if not core_path or not Path(core_path).is_absolute():
        raise ValueError('Private core socket required')
    if mode not in ('preview', 'protocol-lab', 'delivery'):
        raise ValueError('Invalid gateway mode')
    active = 0
    connections = 0
    last_capability = None
    last_request = None
    build = (Path(__file__).resolve().parents[1] / 'VERSION').read_text().strip()
    # Middleware rejects before the websocket is established, including clients
    # that never complete the Socket.IO namespace handshake.
    @web.middleware
    async def restrict(request, handler):
        nonlocal connections
        if request.path != '/socket.io/':
            return await handler(request)
        if (request.method != 'GET' or request.headers.getall('Origin', []) != [origin]
                or request.query.get('transport') != 'websocket'
                or request.headers.get('Upgrade', '').lower() != 'websocket'):
            diagnostic('browser_rejected',reason='invalid_origin')
            return web.Response(status=403)
        if connections >= 4:
            return web.Response(status=503)
        connections += 1
        try:
            return await handler(request)
        finally:
            connections -= 1

    app = web.Application(middlewares=[restrict], client_max_size=LIMIT + 65536)
    sio = acknowledged_server_class(socketio.AsyncServer)(async_mode='aiohttp', transports=['websocket'],
                               cors_allowed_origins=[origin],
                               max_http_buffer_size=LIMIT + 65536,
                               ping_interval=ping_interval, ping_timeout=ping_timeout,
                               logger=False, engineio_logger=False)
    sio.attach(app)
    session = None

    async def startup(_):
        nonlocal session
        diagnostic('gateway_started')
        session = aiohttp.ClientSession(connector=aiohttp.UnixConnector(path=str(core_path), limit=4), trust_env=False)

    async def cleanup(_):
        if session is not None:
            await session.close()
        diagnostic('gateway_stopped')

    app.on_startup.append(startup)
    app.on_cleanup.append(cleanup)

    async def health(_):
        return web.json_response({'service': 'image-assistant', 'build': build,
                                  'protocol': 1, 'mode': mode, 'active_requests': active,
                                  'last_capability_ms': last_capability, 'last_request_ms': last_request,
                                  'gateway': 'python'})
    app.router.add_get('/health', health)

    async def connect(sid, environ, auth=None):
        accepted=environ.get('HTTP_ORIGIN') == origin
        diagnostic('browser_connected' if accepted else 'browser_rejected')
        return accepted
    sio.on('connect', connect)
    async def disconnect(sid, *args):
        diagnostic('browser_disconnected')
    sio.on('disconnect', disconnect)

    def handler_for(event):
        async def handler(sid, *args):
            nonlocal active, last_capability, last_request
            try:
                meta, body = split_request(args)
            except (TypeError, ValueError, UnicodeError, RecursionError):
                diagnostic('request_finished',operation=event,success=False,reason='request_invalid')
                return failure()
            if mode == 'preview':
                if event == 'video_upload':
                    return {'success': False, 'code': 2023, 'reason': 'NAS delivery disabled'}
                if event == 'download':
                    return failure()
                meta = {key: meta[key] for key in SAFE_META if key in meta}
            if active >= 4:
                diagnostic('request_finished',operation=event,success=False,reason='busy',code=2026)
                return failure(2026)
            active += 1
            started = int(time.time() * 1000)
            if event != 'capability':
                last_request = started
                diagnostic('request_started',operation=event,bytes=len(body))
            try:
                result = await forward(session, event, meta, body)
                if event == 'capability' and result.get('featureImageConversion') is True:
                    last_capability = int(time.time() * 1000)
                if event!='capability': diagnostic('request_finished',operation=event,success=result.get('success') is True,code=result.get('code'),duration_ms=max(0,int(time.time()*1000)-started))
                return result
            except (aiohttp.ClientError, OSError, asyncio.TimeoutError, ValueError, TypeError) as exc:
                diagnostic('request_finished',operation=event,success=False,reason='transport_failed')
                print('Core request failed:', type(exc).__name__, flush=True)
                return failure(2023 if event == 'video_upload' else 9001)
            finally:
                active -= 1
        return handler
    for event in EVENTS:
        sio.on(event, handler_for(event))
    return app


def main():
    port = int(os.environ.get('PORT', '18766'))
    if not 1 <= port <= 65535 or port == 18765:
        raise SystemExit('Invalid gateway port')
    app = create_gateway(os.environ.get('ASSISTANT_ORIGIN'), os.environ.get('ASSISTANT_CORE_SOCKET'),
                         mode=os.environ.get('ASSISTANT_MODE', 'preview'))
    web.run_app(app, host='127.0.0.1', port=port, access_log=None, print=None)


if __name__ == '__main__':
    main()
