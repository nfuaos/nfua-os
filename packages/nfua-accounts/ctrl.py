"""The one controller every window shares: the accounts as last read (a worker thread reads), the
changes (each one in a worker thread, since polkit's prompt can stay open a long time), the
outcome of each. No polling: AccountsService's UserAdded / UserDeleted / Changed signals and
logind's SessionNew / SessionRemoved start a read after 250 ms of quiet."""

import threading

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

import accounts as A
import changes as C

RESULT_WORDS = {"NotAuthorized": "The change was not made: permission was not given.",
                "Dismissed": "The permission prompt was closed: nothing was changed.",
                "NoReply": "AccountsService did not answer in time.",
                "ServiceUnknown": "The service is not installed.",
                "Failed": "The change failed:"}


class _Relay(QObject):
    read = pyqtSignal(object)
    done = pyqtSignal(object, object, object, object)     # title, kind, text, then-callback


class Controller(QObject):
    changed = pyqtSignal()                  # a new state was read
    busy = pyqtSignal(str)                  # "" when idle, else what is waiting
    result = pyqtSignal(str, str, str)      # kind, title, text

    def __init__(self, bus=None, parent=None):
        super().__init__(parent)
        self.bus = bus or A.Bus()
        self.changes = C.Changes(self.bus)
        self.state = A.State()
        self.reads = 0
        self.reading = False
        self.again = False
        self.working = None
        self.history = []                  # [(title, kind, text)] (tests, --status)
        self.workers = []
        self.helper = False
        self.subs = []
        self._relay = _Relay()
        self._relay.read.connect(self._got_state)
        self._relay.done.connect(self._finished)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self.refresh)
        self._gate = None

    # ---------------------------------------------------------------- reading
    def gate(self):
        return self._gate

    def load_now(self):
        """First read on the main thread (the windows open with real content)."""
        self._apply(self._read())
        self.watch()

    def _read(self):
        st = A.read_state(self.bus)
        try:
            import helperclient
            helper = helperclient.installed(self.bus)
            desc = helperclient.descriptions(self.bus) if helper else {"users": {}, "groups": {}}
        except A.AccountsError:
            helper, desc = False, {"users": {}, "groups": {}}
        st.helper = helper
        st.descriptions = desc
        st.gate = C.gate(self.bus)
        return st

    def refresh(self):
        if self.reading:
            self.again = True
            return
        self.reading = True

        def work():
            try:
                st = self._read()
            except Exception as e:                                      # noqa: BLE001
                st = A.State()
                st.errors.append(str(e))
                st.helper, st.descriptions, st.gate = False, {"users": {}, "groups": {}}, str(e)
            self._relay.read.emit(st)
        th = threading.Thread(target=work, daemon=True)
        self.workers.append(th)
        th.start()

    def _got_state(self, st):
        self.reading = False
        self._apply(st)
        if self.again:
            self.again = False
            self.refresh()

    def _apply(self, st):
        self.state = st
        self.helper = getattr(st, "helper", False)
        self._gate = getattr(st, "gate", None)
        self.reads += 1
        self.workers = [w for w in self.workers if w.is_alive()]
        self.changed.emit()

    def soon(self, *_):
        self._timer.start()

    def watch(self):
        """Subscribe to AccountsService's and logind's signals (main thread: Qt runs GLib's loop)."""
        if self.subs:
            return
        try:
            from gi.repository import Gio
            conn = self.bus.conn
            for sender, iface, member in ((A.ACC, A.ACC, None), (A.ACC, A.USER_IFACE, "Changed"),
                                          (A.LOGIN1, "org.freedesktop.login1.Manager", None)):
                self.subs.append(conn.signal_subscribe(sender, iface, member, None, None,
                                                       Gio.DBusSignalFlags.NONE,
                                                       lambda *a: self.soon(), None))
        except Exception:                                               # noqa: BLE001
            pass

    def stop(self):
        try:
            conn = self.bus.conn
            for s in self.subs:
                conn.signal_unsubscribe(s)
        except Exception:                                               # noqa: BLE001
            pass
        self.subs = []

    # ---------------------------------------------------------------- changes
    def change(self, title, fn, then=None, quiet_ok=False, expect=None):
        """fn(changes) runs in a worker thread; then(kind, value) on the main thread afterwards. EXPECT
        ([(name, uid)], a verdict's target) binds the change to the accounts the user confirmed: its own
        fresh read refuses when one of them is no longer the same account."""
        if self.working:
            self.result.emit("Busy", title, "Another change is waiting for permission: %s." % self.working)
            return False
        why = self.gate()
        if why:
            self.result.emit("Refused", title, why)
            if then:
                then("Refused", why)
            return False
        self.working = title
        self.busy.emit(title)

        def work():
            try:
                with self.changes.expecting(expect):
                    v = fn(self.changes)
                kind, text = "ok", v
            except C.Refused as e:
                kind, text = "Refused", str(e)
            except C.Failed as e:
                kind, text = e.kind, e.text
            except A.AccountsError as e:
                kind, text = "Failed", str(e)
            except Exception as e:                                      # noqa: BLE001
                kind, text = "Failed", "%s: %s" % (type(e).__name__, e)
            self._relay.done.emit(title, kind, text, (then, quiet_ok))
        th = threading.Thread(target=work, daemon=True)
        self.workers.append(th)
        th.start()
        return True

    def _finished(self, title, kind, value, extra):
        then, quiet_ok = extra
        self.working = None
        self.busy.emit("")
        text = value if isinstance(value, str) else (getattr(value, "note", None) or "")
        self.history.append((title, kind, text))
        if kind != "ok" or not quiet_ok:
            if kind == "ok":
                pass
            elif kind in RESULT_WORDS and kind != "Failed":
                self.result.emit(kind, title, RESULT_WORDS[kind])
            else:
                self.result.emit(kind, title, "%s\n\n%s" % (RESULT_WORDS.get("Failed"), text))
        if then:
            then(kind, value)
        self.refresh()
