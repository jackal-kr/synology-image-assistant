# SPDX-License-Identifier: GPL-3.0-or-later
"""Coalesce routine browser connection churn; never suppress request failures."""
class BrowserPresence:
    def __init__(self, emit, schedule, grace=90):
        self.emit, self.schedule, self.grace = emit, schedule, grace
        self.sessions = set()
        self.present = False
        self.pending = None

    def connected(self, sid):
        if self.pending is not None:
            self.pending.cancel()
            self.pending = None
        self.sessions.add(sid)
        if not self.present:
            self.present = True
            self.emit('browser_connected')

    def disconnected(self, sid):
        if sid not in self.sessions:
            return
        self.sessions.remove(sid)
        if not self.sessions and self.pending is None:
            self.pending = self.schedule(self.grace, self.expire)

    def expire(self):
        self.pending = None
        if not self.sessions and self.present:
            self.present = False
            self.emit('browser_disconnected')

    def close(self):
        if self.pending is not None:
            self.pending.cancel()
            self.pending = None
        self.sessions.clear()
        self.present = False
