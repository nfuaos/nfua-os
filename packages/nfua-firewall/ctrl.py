"""The one controller both windows share: the current state, reads in a worker thread, changes
(each one asks polkit through the root service) in a worker thread, the outcome of each change.

No polling: the service's Changed signal, and a folder watch on /etc/ufw (made by the ufw
command outside this app) start a read; 250 ms of quiet first."""

import os
import threading
import time

from PyQt6.QtCore import QFileSystemWatcher, QObject, QTimer, pyqtSignal

import model
import wire

RESULT_WORDS = {"NotAuthorized": "NFUA Firewall could not make the change: permission was not given.",
                "Dismissed": "The permission prompt was closed: nothing was changed.",
                "AutomationSession": "Changes are refused in a window started from an automation session.",
                "NotInstalled": "The firewall service is not installed: run  python3 %s --helper" % os.path.join(model.HERE, "install.py"),
                "Refused": "Changes are refused here (test harness).",
                "Invalid": "The firewall refused the request:", "Failed": "ufw could not make the change:",
                "NoReply": "The firewall service did not answer:", "Bus": "The system bus refused the call:"}


def data_dir():
    from nfua_common import paths
    return paths.data_dir(wire.FILES)


def log_change(what, result, detail=""):
    try:
        os.makedirs(data_dir(), exist_ok=True)
        with open(os.path.join(data_dir(), "changes.log"), "a") as f:
            f.write("%s\t%s\t%s%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), what, result,
                                        ("\t" + detail.replace("\n", " ")) if detail else ""))
    except OSError:
        pass


class _Relay(QObject):
    read = pyqtSignal(object, object, object)
    done = pyqtSignal(object)


class Controller(QObject):
    changed = pyqtSignal()                  # a new state was read
    busy = pyqtSignal(str)                  # "" when idle, else what is waiting
    result = pyqtSignal(str, str, str)      # kind, title, text

    def __init__(self, client=None, parent=None):
        super().__init__(parent)
        self.client = client or model.Client()
        self.state = model.fallback_state(note="reading…")
        self.error = None
        self.installed = None
        self.outdated = None                # the installed root service differs from this folder's copy
        self.reads = 0
        self.reading = False
        self.again = False
        self.working = None                 # title of the change in progress
        self.history = []                   # [(title, kind, text)] of every change (tests, --status)
        self.workers = []
        self._relay = _Relay()
        self._relay.read.connect(self._read_done)
        self._relay.done.connect(self._change_done)
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(250)
        self.debounce.timeout.connect(self.refresh)
        self.unsub = None
        self.fswatch = None
        self.watched = []
        self.outside_events = 0
        self.activations = 0
        self.last_read = 0.0

    # ---------------------------------------------------------------- gate
    def gate(self):
        """None when a change may be sent, else the reason (shown on the greyed shield buttons)."""
        g = model.gate()
        if g:
            return g
        if self.installed is False:
            return RESULT_WORDS["NotInstalled"]
        return None

    # ---------------------------------------------------------------- reading
    def _read(self):
        try:
            inst = self.client.installed()
        except Exception:
            inst = False
        st, err = model.read_state(self.client)
        self.outdated = None if self.client.fake else model.service_outdated()
        return st, err, inst

    def load_now(self):
        self._read_done(*self._read())

    def refresh(self):
        if self.reading:
            self.again = True
            return
        self.reading = True

        def work():
            try:
                r = self._read()
            except Exception as e:                        # a read must end
                r = (model.fallback_state(note=repr(e)), "Failed", False)
            self._relay.read.emit(*r)
        th = threading.Thread(target=work, name="read", daemon=True)
        self.workers = [w for w in self.workers if w.is_alive()] + [th]
        th.start()

    def soon(self):
        self.debounce.start()

    def _read_done(self, st, err, inst):
        self.reading = False
        self.state, self.error, self.installed = st, err, inst
        self.reads += 1
        self.last_read = time.monotonic()
        if self.reads == 1:
            self.watch()
        self.changed.emit()
        if self.again:
            self.again = False
            self.refresh()

    def watch_paths(self):
        """What to watch for changes made outside this window (`sudo ufw disable`, `ufw allow`):
        ufw.conf and /etc/default/ufw are world-readable files ufw rewrites in place (inotify on the
        file), the folders catch the rest. Tests point it at the sandbox's copy."""
        if self.client.fake:
            d = wire.env("WATCH_DIR")
            return ([d, os.path.join(d, "ufw.conf")] if d else [])
        if model.in_harness():
            return []
        return ["/etc/ufw", "/etc/ufw/ufw.conf", "/etc/default", "/etc/default/ufw"]

    def watch(self):
        if self.unsub is None:
            self.unsub = self.client.subscribe(lambda what: self.soon())
        if self.fswatch is None:
            paths = [p for p in self.watch_paths() if os.path.exists(p)]
            if paths:
                self.fswatch = QFileSystemWatcher(self)
                self.fswatch.addPaths(paths)
                self.watched = paths
                self.fswatch.directoryChanged.connect(lambda _p: self.outside())
                self.fswatch.fileChanged.connect(lambda _p: self.outside())

    def outside(self):
        """A watched file or folder changed: read again; put back a file watch inotify dropped
        (a file replaced by rename)."""
        self.outside_events += 1
        have = set(self.fswatch.files()) | set(self.fswatch.directories())
        for p in self.watched:
            if p not in have and os.path.exists(p):
                self.fswatch.addPath(p)
        self.soon()

    def activated(self):
        """A window came to the front: read again, at most every 2 s (a change made in a terminal
        that no watch saw, e.g. to the root-only rules files)."""
        if time.monotonic() - self.last_read > 2.0 and not self.working:
            self.activations += 1
            self.soon()

    def stop(self):
        if self.unsub:
            self.unsub()
            self.unsub = None

    # ---------------------------------------------------------------- changes
    def change(self, title, fn, done=None, quiet_ok=False):
        """Run fn(client) in a worker after the gate; polkit's prompt appears meanwhile."""
        g = self.gate()
        if g:
            self.history.append((title, "refused", g))
            log_change(title, "refused", g)
            self.result.emit("refused", title, g)
            return False
        if self.working:
            self.result.emit("refused", title, "Another change is still waiting: %s" % self.working)
            return False
        self.working = title
        self.busy.emit(title)

        def work():
            try:
                r = ("ok", fn(self.client))
            except model.ServiceError as e:
                r = (e.kind, e.message)
            except Exception as e:
                r = ("Failed", "%s: %s" % (type(e).__name__, e))
            self._relay.done.emit((title, r, done, quiet_ok))
        th = threading.Thread(target=work, name="change", daemon=True)
        self.workers = [w for w in self.workers if w.is_alive()] + [th]
        th.start()
        return True

    def _change_done(self, payload):
        title, (kind, value), done, quiet_ok = payload
        self.working = None
        self.busy.emit("")
        if kind == "ok":
            self.history.append((title, "ok", ""))
            log_change(title, "done")
            if not quiet_ok:
                self.result.emit("ok", title, "")
        else:
            words = RESULT_WORDS.get(kind, "")
            text = words if kind in ("NotAuthorized", "Dismissed", "AutomationSession", "NotInstalled", "Refused") \
                else ("%s\n\n%s" % (words, value)).strip()
            self.history.append((title, kind, value))
            log_change(title, {"NotAuthorized": "denied", "Dismissed": "cancelled"}.get(kind, "failed"), value)
            self.result.emit(kind, title, text)
        if done:
            done(kind, value)
        self.refresh()

    # ---------------------------------------------------------------- shorthands
    @property
    def on(self):
        return bool(self.state.get("enabled"))

    def lan(self):
        return model.private_lan(self.state)
