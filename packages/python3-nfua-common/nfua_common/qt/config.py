"""Tell a running Qt app when its settings file was changed from outside.

    from nfua_common import config
    from nfua_common.qt.config import ConfigWatcher
    cfg = config.Config(path, DEFAULTS)
    watch = ConfigWatcher(cfg, on_change=lambda keys: window.apply_settings(keys), parent=app)

Both the folder and the file are watched: an atomic save replaces the file (new inode), which
a file watch alone loses, and a plain editor save rewrites it in place, which a folder watch
alone does not see. The file watch is put back after every replacement. Changes are collected
for 250 ms; the app's own writes through `cfg.change()` are recognised by the file signature
and do not call `on_change`. `poll_ms` adds a stat() poll for file systems without change
notification (network shares).

Model: nfua-desktop/desktop.py (folder watcher + signature check + 250 ms timer).
"""

import os

from PyQt6.QtCore import QFileSystemWatcher, QObject, QTimer


class ConfigWatcher(QObject):
    def __init__(self, cfg, on_change, parent=None, delay_ms=250, poll_ms=0):
        super().__init__(parent)
        self.cfg, self.on_change = cfg, on_change
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(delay_ms)
        self._timer.timeout.connect(self.check)
        self._watcher = QFileSystemWatcher(self)
        folder = os.path.dirname(cfg.path) or "."
        os.makedirs(folder, exist_ok=True)
        self._watcher.addPath(folder)
        self._watcher.directoryChanged.connect(lambda _p: self._timer.start())
        self._watcher.fileChanged.connect(lambda _p: self._timer.start())
        self._watch_file()
        self._poll = None
        if poll_ms:
            self._poll = QTimer(self)
            self._poll.setInterval(poll_ms)
            self._poll.timeout.connect(lambda: self.cfg.changed_on_disk() and self._timer.start())
            self._poll.start()

    def _watch_file(self):
        if os.path.exists(self.cfg.path) and self.cfg.path not in self._watcher.files():
            self._watcher.addPath(self.cfg.path)

    def check(self):
        """Reload when the file differs from what the app last read or wrote; returns the
        changed top-level keys (empty set = nothing to do)."""
        self._watch_file()
        if not self.cfg.changed_on_disk():
            return set()
        changed = self.cfg.reload()
        if changed or self.cfg.error:
            self.on_change(changed)
        return changed
