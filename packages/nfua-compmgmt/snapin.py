"""Hosting another shell app's main window in Computer Management's middle pane (X11).

The app runs as its own process, started as `<app> --embed-into SLOT --embed-top TOP`; its main
window is created inside SLOT, a native child window of ours (proposal/embed.py is the app's
half, DESIGN.md the reasons). We talk over its stdin / stdout (lines):

  to the app   its own socket lines (SHOW, SELECT<TAB>x, STATUS ...), @MENUS / @TOOLBAR / @TREE /
               @TRIGGER id / @TREESEL path / @FOCUS / @KEYS / @QUIT
  from it      EMBED {...} once, R <answer> per line we sent (in order), MENUS / TOOLBAR / TREE /
               TREESEL / KEY pushes

Keyboard focus (all on this side, found in the spike): the hosted window is an XEmbed client to
Qt, so a click into it sends XEMBED_REQUEST_FOCUS to SLOT and we hand it the X focus; a click on
our own widgets takes it back; and while our widgets have the keyboard, the X focus sits on a
1x1 proxy window that is NOT an ancestor of the slot, because with the focus on our top-level X
would deliver every key to the hosted app whenever the pointer is over it."""

import json
import os
import struct
import time

from PyQt6.QtCore import (QAbstractNativeEventFilter, QEvent, QObject, QProcess, QProcessEnvironment,
                          Qt, QTimer, pyqtSignal)
from PyQt6.QtWidgets import QApplication, QWidget

import wire
import xfocus

XEMBED_REQUEST_FOCUS = 3
_FOCUS_IN = 9
_CLIENT_MESSAGE = 33
_TAKE_BACK_DETAILS = (0, 1, 3, 4)          # Ancestor, Virtual, Nonlinear, NonlinearVirtual


def has_hook(folder):
    """True when the app in `folder` takes --embed-into (looked up in its source, never by
    starting it: some apps open a window for any argument they do not know)."""
    try:
        names = [n for n in os.listdir(folder) if n.endswith(".py")]
    except OSError:
        return False
    for n in names:
        try:
            with open(os.path.join(folder, n), encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        if "embed.parse(" in text and "embed.attach(" in text or "--embed-into" in text and "embed.attach(" in text:
            return True
        if "embed.parse(" in text:
            # the parse may sit in run.py and the attach in app.py
            for m in names:
                try:
                    with open(os.path.join(folder, m), encoding="utf-8", errors="replace") as g:
                        if "embed.attach(" in g.read():
                            return True
                except OSError:
                    pass
    return False


class FocusProxy(QWidget):
    """1x1 native window inside our main window, beside (never above) the slots. Keys that X
    delivers here go to our focus widget."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("focusProxy")
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setGeometry(0, 0, 1, 1)

    def event(self, ev):
        if ev.type() in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease, QEvent.Type.ShortcutOverride):
            target = QApplication.focusWidget()
            if target is not None and target is not self:
                return QApplication.sendEvent(target, ev)
            return False
        return super().event(ev)


class _Native(QAbstractNativeEventFilter):
    def __init__(self, manager):
        super().__init__()
        self.m = manager

    def nativeEventFilter(self, etype, message):
        try:
            if bytes(etype) != b"xcb_generic_event_t":
                return False, 0
            raw = message.asstring(32)
            kind = raw[0] & 0x7f
            if kind == _CLIENT_MESSAGE:
                window, mtype, _t, code = struct.unpack_from("=IIII", raw, 4)
                if mtype == self.m.xembed and code == XEMBED_REQUEST_FOCUS:
                    self.m.request_from_slot(window)
            elif kind == _FOCUS_IN:
                window = struct.unpack_from("=I", raw, 4)[0]
                if window == self.m.top and raw[1] in _TAKE_BACK_DETAILS:
                    QTimer.singleShot(0, self.m.restore)
        except Exception:                 # never let a filter error reach Qt's event loop
            pass
        return False, 0


class FocusManager(QObject):
    """Who has the keyboard: our own widgets (owner None) or one hosted app."""

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.hosts = []
        self.owner = None
        self.counts = {"to_app": 0, "to_us": 0, "restore": 0}
        self.enabled = xfocus.available()
        self.proxy = FocusProxy(main)
        self.top = 0
        self.xembed = 0
        if self.enabled:
            self.xembed = xfocus.atom("_XEMBED")
            self.native = _Native(self)
            QApplication.instance().installNativeEventFilter(self.native)
            QApplication.instance().installEventFilter(self)

    def started(self):
        """Call once the main window is shown."""
        self.top = int(self.main.winId())
        self.proxy.winId()
        self.proxy.lower()

    def register(self, host):
        self.hosts.append(host)

    def unregister(self, host):
        if host in self.hosts:
            self.hosts.remove(host)
        if self.owner is host:
            self.give(None)

    def request_from_slot(self, slot_wid):
        for h in self.hosts:
            if h.slot_wid == slot_wid and h.child_wid and h.isVisible():
                self.give(h)
                return

    def give(self, host):
        if not self.enabled:
            return
        self.owner = host
        if host is not None and host.child_wid and host.isVisible():
            self.counts["to_app"] += 1
            xfocus.set_focus(host.child_wid)
        else:
            self.owner = None
            self.counts["to_us"] += 1
            xfocus.set_focus(int(self.proxy.winId()))

    def restore(self):
        self.counts["restore"] += 1
        self.give(self.owner)

    def owner_name(self):
        return self.owner.snap["id"] if self.owner is not None else None

    def x_focus_is_ours(self):
        return self.enabled and xfocus.focus() == int(self.proxy.winId())

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.MouseButtonPress and self.top:
            try:
                from PyQt6.QtGui import QWindow
                if isinstance(obj, QWindow) and int(obj.winId()) == self.top:
                    if self.owner is not None or xfocus.focus() != int(self.proxy.winId()):
                        self.give(None)
            except RuntimeError:
                pass
        return False


class SnapinHost(QWidget):
    """The middle pane's slot for one hosted app."""

    ready = pyqtSignal()
    menusChanged = pyqtSignal()
    toolbarChanged = pyqtSignal()
    treeChanged = pyqtSignal()
    treeSelected = pyqtSignal(str)
    keyForwarded = pyqtSignal(str)
    exited = pyqtSignal(str)

    READY_TIMEOUT_MS = int(wire.env("READY_TIMEOUT_MS") or 15000)

    def __init__(self, snap, focus, command, env=None, log_dir=None, keys=()):
        super().__init__()
        self.snap = snap
        self.focus = focus
        self.command = list(command)
        self.env = env
        self.log_dir = log_dir
        self.keys = list(keys)
        self.setObjectName("snapinHost")
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.slot_wid = 0
        self.child_wid = 0
        self.info = {}
        self.menus = []
        self.toolbar = []
        self.tree = []
        self.replies = []
        self.buf = b""
        self.state = "new"            # new, starting, ready, failed, ended
        self.reason = ""
        self.started_at = None
        self.ready_after = None
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(self._finished)
        self.proc.errorOccurred.connect(self._error)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._timeout)
        focus.register(self)

    # -------------------------------------------------------------- life
    def start(self):
        if self.state in ("starting", "ready"):
            return
        self.slot_wid = int(self.winId())
        top = int(self.window().winId())
        args = self.command[1:] + ["--embed-into", str(self.slot_wid), "--embed-top", str(top)]
        env = QProcessEnvironment()
        for k, v in (self.env if self.env is not None else os.environ).items():
            env.insert(k, v)
        self.proc.setProcessEnvironment(env)
        if self.log_dir:
            os.makedirs(self.log_dir, exist_ok=True)
            self.proc.setStandardErrorFile(os.path.join(self.log_dir, self.snap["id"] + ".log"))
        else:
            self.proc.setStandardErrorFile(QProcess.nullDevice())
        self.state = "starting"
        self.reason = ""
        self.child_wid = 0
        self.buf = b""
        self.replies = []
        self.started_at = time.monotonic()
        self.proc.start(self.command[0], args)
        self.timer.start(self.READY_TIMEOUT_MS)

    def stop(self, wait_ms=2500):
        """Ask the app to leave, then end it by its pid if it does not."""
        if self.proc.state() == QProcess.ProcessState.NotRunning:
            return
        self.send("@QUIT")
        self.proc.closeWriteChannel()             # stdin EOF: the app leaves even if it missed @QUIT
        if not self.proc.waitForFinished(wait_ms):
            self.proc.terminate()                 # SIGTERM to its pid
            if not self.proc.waitForFinished(1500):
                self.proc.kill()
                self.proc.waitForFinished(1000)

    def pid(self):
        return int(self.proc.processId() or 0)

    # -------------------------------------------------------------- talking
    def send(self, line, callback=None):
        if self.proc.state() != QProcess.ProcessState.Running:
            if callback:
                callback(None)
            return False
        expects = not line.startswith(("@MENUS", "@TOOLBAR", "@TREE ", "@KEYS")) and line not in ("@TREE",)
        if expects:
            self.replies.append(callback)
        self.proc.write((line.replace("\n", " ") + "\n").encode("utf-8"))
        return True

    def ask(self, line, timeout_ms=1500):
        """Send and wait for the answer (only for short, rare questions)."""
        box = []
        if not self.send(line, box.append):
            return None
        end = time.monotonic() + timeout_ms / 1000.0
        while not box and time.monotonic() < end and self.proc.state() == QProcess.ProcessState.Running:
            self.proc.waitForReadyRead(50)
            self._read()
        return box[0] if box else None

    def _read(self):
        self.buf += bytes(self.proc.readAllStandardOutput())
        while b"\n" in self.buf:
            raw, self.buf = self.buf.split(b"\n", 1)
            self._line(raw.decode("utf-8", "replace"))

    def _line(self, line):
        verb, _, rest = line.partition(" ")
        try:
            if verb == "EMBED":
                self.info = json.loads(rest)
                self.child_wid = int(self.info.get("wid") or 0)
                self.state = "ready"
                self.ready_after = time.monotonic() - (self.started_at or time.monotonic())
                self.timer.stop()
                self.fit()
                if self.keys:
                    self.send("@KEYS " + " ".join(self.keys))
                self.send("@MENUS 32")
                if self.info.get("toolbar"):
                    self.send("@TOOLBAR 32")
                if self.info.get("tree"):
                    self.send("@TREE 32")
                self.ready.emit()
            elif verb == "R":
                cb = self.replies.pop(0) if self.replies else None
                if cb:
                    cb(rest)
            elif verb == "MENUS":
                self.menus = json.loads(rest)
                self.menusChanged.emit()
            elif verb == "TOOLBAR":
                self.toolbar = json.loads(rest)
                self.toolbarChanged.emit()
            elif verb == "TREE":
                self.tree = json.loads(rest)
                self.treeChanged.emit()
            elif verb == "TREESEL":
                self.treeSelected.emit(rest.strip())
            elif verb == "KEY":
                self.keyForwarded.emit(rest.strip())
        except (ValueError, TypeError):
            pass

    def _timeout(self):
        if self.state == "starting":
            self.state = "failed"
            self.reason = "%s did not show its window within %d seconds." % (
                self.snap["name"], self.READY_TIMEOUT_MS // 1000)
            self.stop(500)
            self.exited.emit(self.reason)

    def _error(self, err):
        if err == QProcess.ProcessError.FailedToStart:
            self.state = "failed"
            self.reason = "%s could not be started." % self.snap["name"]
            self.timer.stop()
            self.exited.emit(self.reason)

    def _finished(self, code, status):
        self.timer.stop()
        was = self.state
        self.child_wid = 0
        if self.focus.owner is self:
            self.focus.give(None)
        if was == "failed":
            return
        self.state = "ended"
        if status == QProcess.ExitStatus.CrashExit:
            self.reason = "%s stopped unexpectedly." % self.snap["name"]
        elif was == "starting":
            self.reason = "%s ended before showing its window (exit code %d)." % (self.snap["name"], code)
        else:
            self.reason = "%s was closed." % self.snap["name"]
        for cb in self.replies:
            if cb:
                cb(None)
        self.replies = []
        self.exited.emit(self.reason)

    # -------------------------------------------------------------- geometry / focus
    def fit(self):
        if self.child_wid and self.width() > 0:
            r = self.devicePixelRatioF()
            xfocus.move_resize(self.child_wid, 0, 0, round(self.width() * r), round(self.height() * r))

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self.fit()

    def showEvent(self, ev):
        super().showEvent(ev)
        self.fit()

    def hideEvent(self, ev):
        super().hideEvent(ev)
        if self.focus.owner is self:
            self.focus.give(None)

    def focusInEvent(self, ev):
        """Tab moved into the pane: the hosted app takes the keyboard."""
        super().focusInEvent(ev)
        if self.state == "ready" and ev.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason):
            self.send("@FOCUS " + ("last" if ev.reason() == Qt.FocusReason.BacktabFocusReason else "first"))
            self.focus.give(self)

    def status(self):
        return {"state": self.state, "pid": self.pid(), "wid": self.child_wid, "reason": self.reason,
                "ready_s": round(self.ready_after, 2) if self.ready_after is not None else None,
                "pane": bool(self.info.get("pane")), "tree": bool(self.info.get("tree")),
                "menus": [m.get("title", "") for m in self.menus]}
