# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure state for the StatusNotifierWatcher registration recovery loop."""

class Registration:
    def __init__(self, emit):
        self.emit = emit
        self.registered = False
        self.degraded = False

    def missing(self):
        if self.registered:
            self.registered = False
            self.failed()

    def failed(self):
        if not self.degraded:
            self.degraded = True
            self.emit('tray_registration_failed')

    def confirmed(self):
        if not self.registered:
            self.emit('tray_registration_restored' if self.degraded else 'tray_registered')
        self.registered = True
        self.degraded = False


def contains_item(items, name, unique, path):
    # The watcher may normalize the well-known name to its unique owner/path.
    candidates = {name, name + path}
    if unique:
        candidates.update((unique, unique + path))
    return any(item in candidates for item in items)
