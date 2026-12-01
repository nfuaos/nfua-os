"""Kernel file notifications (inotify) for the Desktop folder, without extra packages.

Qt's own folder watcher (which the Explorer uses, and which reloads the desktop when a file is
added or removed) says nothing when a file's CONTENTS change or when a file is renamed, so:
  * a picture saved again keeps its old thumbnail  -> `changed` asks for a re-read;
  * a renamed file would lose its place on the desktop -> `renamed(old, new)` moves the place.
"""
import ctypes
import ctypes.util
import os
import struct

from PyQt6.QtCore import QObject, QSocketNotifier, pyqtSignal

IN_ATTRIB, IN_CLOSE_WRITE, IN_MOVED_FROM, IN_MOVED_TO = 0x4, 0x8, 0x40, 0x80
IN_CREATE, IN_DELETE, IN_DELETE_SELF, IN_MOVE_SELF = 0x100, 0x200, 0x400, 0x800
IN_NONBLOCK, IN_CLOEXEC = 0o4000, 0o2000000
_EVENT = struct.Struct("iIII")


class Watch(QObject):
    changed = pyqtSignal(str)            # a file in the folder was written or its attributes changed
    renamed = pyqtSignal(str, str)       # old name, new name (both inside the folder)
    gone = pyqtSignal()                  # the folder itself was moved or deleted

    def __init__(self, folder, parent=None):
        super().__init__(parent)
        self.folder = folder
        self.fd = -1
        self.wd = -1
        self.notifier = None
        self._from = {}                  # cookie -> old name
        try:
            self.libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6", use_errno=True)
            self.fd = self.libc.inotify_init1(IN_NONBLOCK | IN_CLOEXEC)
        except (OSError, AttributeError):
            self.fd = -1
        if self.fd < 0:
            return
        self.wd = self.libc.inotify_add_watch(
            self.fd, os.fsencode(folder),
            IN_ATTRIB | IN_CLOSE_WRITE | IN_MOVED_FROM | IN_MOVED_TO | IN_DELETE_SELF | IN_MOVE_SELF)
        if self.wd < 0:
            os.close(self.fd)
            self.fd = -1
            return
        self.notifier = QSocketNotifier(self.fd, QSocketNotifier.Type.Read, self)
        self.notifier.activated.connect(self._read)

    def ok(self):
        return self.fd >= 0

    def _read(self, *_):
        try:
            data = os.read(self.fd, 65536)
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            self.close()
            return
        pos = 0
        while pos + _EVENT.size <= len(data):
            _wd, mask, cookie, length = _EVENT.unpack_from(data, pos)
            raw = data[pos + _EVENT.size:pos + _EVENT.size + length]
            pos += _EVENT.size + length
            name = os.fsdecode(raw.split(b"\0", 1)[0])
            if mask & (IN_DELETE_SELF | IN_MOVE_SELF):
                self.gone.emit()
            elif mask & IN_MOVED_FROM:
                if len(self._from) > 200:
                    self._from.clear()
                self._from[cookie] = name
            elif mask & IN_MOVED_TO:
                old = self._from.pop(cookie, None)
                if old is not None and old != name:
                    self.renamed.emit(old, name)
                self.changed.emit(name)
            elif mask & (IN_ATTRIB | IN_CLOSE_WRITE) and name:
                self.changed.emit(name)

    def close(self):
        if self.notifier is not None:
            self.notifier.setEnabled(False)
            self.notifier.deleteLater()
            self.notifier = None
        if self.fd >= 0:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = -1
