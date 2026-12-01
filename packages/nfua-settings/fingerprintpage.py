"""Accounts > Sign-in options > Fingerprint (optional; fingerprint.py is the back end).

Shown only where fprintd runs or can be started AND reports a reader (fingerprint.shown, the row's shown_if). The
reader's name, the fingers enrolled for this account (each with Remove), "Add a fingerprint" for a chosen finger,
and Remove all. Every change talks to fprintd on ONE connection: Claim(""), then EnrollStart(finger) and its
EnrollStatus signals until done (EnrollStop, Release), or DeleteEnrolledFinger / DeleteEnrolledFingers2 and
Release. Calls are asynchronous with interactive authorization, so fprintd's own polkit prompt can ask for the
password while the window keeps drawing. An automation session (sysdbus.gate) only reads: the buttons are greyed.
Leaving the page (the widget is deleted) unsubscribes, stops a running enrollment and releases the reader (leave()).
"""
import functools

from PyQt6.QtCore import QTimer, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

import controls
import fingerprint as fp
import sysdbus


class _Hold:
    """What the widget holds on fprintd (a plain object, no Qt): the page's widget is deleted when the page is left
    (another page, Back, a rebuild), and leave() still knows what to give back then."""
    def __init__(self):
        self.conn = None
        self.reader = None
        self.claimed = False
        self.enrolling = None            # the finger being enrolled
        self.sub = None                  # the EnrollStatus subscription


def _quiet(conn, path, method, then=None):
    """One call with no window to answer to (the page is gone): errors are dropped, `then()` runs either way."""
    def finished(c, res):
        try:
            c.call_finish(res)
        except Exception:                                   # noqa: BLE001  (already released, the service left)
            pass
        if then:
            then()
    try:
        conn.call(fp.NAME, path, fp.DIFACE, method, None, None, 0, 30000, None, finished)
    except Exception:                                       # noqa: BLE001
        if then:
            then()


def leave(hold):
    """The page was left: stop listening, end a running enrollment and release the reader, so the reader is free
    for the sign-in screen, the lock screen and other programs at once (not only when Settings quits)."""
    if hold.conn is None:
        return
    if hold.sub is not None:
        try:
            hold.conn.signal_unsubscribe(hold.sub)
        except Exception:                                   # noqa: BLE001
            pass
        hold.sub = None
    path = (hold.reader or {}).get("path")
    if not path:
        return
    enrolling, claimed = hold.enrolling, hold.claimed
    hold.enrolling, hold.claimed = None, False

    def release():
        _quiet(hold.conn, path, "Release")
    if enrolling is not None:
        _quiet(hold.conn, path, "EnrollStop", release)
    elif claimed:
        release()


def _held(name):
    return property(lambda self: getattr(self.hold, name), lambda self, v: setattr(self.hold, name, v))


class FingerprintWidget(QWidget):
    done = pyqtSignal()                  # after an enrollment / removal ended and the list was read again (tests)
    conn, reader, claimed, enrolling, sub = (_held(n) for n in ("conn", "reader", "claimed", "enrolling", "sub"))

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.hold = _Hold()
        self.destroyed.connect(functools.partial(leave, self.hold))     # never `self` here: the widget is gone then
        self.stage = 0
        self.rows, self.enrolled = {}, []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.readerline = self._label("", "dim")
        lay.addWidget(self.readerline)
        self.listbox = QVBoxLayout()
        self.listbox.setSpacing(4)
        lay.addLayout(self.listbox)
        row = QHBoxLayout()
        self.finger = controls.Combo()
        self.add = QPushButton("Add a fingerprint")
        self.add.clicked.connect(self.start_enroll)
        self.cancel = QPushButton("Cancel")
        self.cancel.clicked.connect(self.cancel_enroll)
        row.addWidget(self.finger)
        row.addSpacing(8)
        row.addWidget(self.add)
        row.addWidget(self.cancel)
        row.addStretch(1)
        lay.addLayout(row)
        self.progress = self._label("")
        lay.addWidget(self.progress)
        self.remove_all = QPushButton("Remove all fingerprints")
        self.remove_all.clicked.connect(lambda: self.delete(None))
        r2 = QHBoxLayout()
        r2.addWidget(self.remove_all)
        r2.addStretch(1)
        lay.addLayout(r2)
        self.message = self._label("", "ok")
        lay.addWidget(self.message)
        self.why = sysdbus.gate()
        if fp.shown():                   # nothing is asked where the row is not shown
            self.fill()

    def _label(self, text, name=None):
        lab = QLabel(text)
        if name:
            lab.setObjectName(name)
        lab.setWordWrap(True)
        return lab

    def say(self, text, ok=True):
        self.message.setObjectName("ok" if ok else "err")
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)
        self.message.setText(text)

    # ------------------------------------------------------------------ reading
    def fill(self):
        try:
            if self.conn is None:
                self.conn = sysdbus.bus()
            self.reader = fp.reader(self.conn)
            fingers = fp.enrolled(self.conn, self.reader["path"])
        except sysdbus.BusError as e:
            self.readerline.setText("The fingerprint service did not answer: %s" % e)
            self.reader, fingers = None, []
        while self.listbox.count():
            it = self.listbox.takeAt(0)
            w = it.widget() or (it.layout() and None)
            if it.layout() is not None:
                while it.layout().count():
                    c = it.layout().takeAt(0).widget()
                    if c is not None:
                        c.deleteLater()
            if w is not None:
                w.deleteLater()
        self.rows = {}
        if self.reader:
            self.readerline.setText("Reader: %s" % self.reader["name"])
            if not fingers:
                self.listbox.addWidget(self._label("No fingerprint is enrolled for your account yet."))
            for f in fingers:
                row = QHBoxLayout()
                row.addWidget(QLabel(fp.FINGER_NAMES.get(f, f)))
                b = QPushButton("Remove")
                b.setObjectName("remove-" + f)
                b.clicked.connect(lambda _c=False, f=f: self.delete(f))
                self.rows[f] = b
                row.addSpacing(12)
                row.addWidget(b)
                row.addStretch(1)
                self.listbox.addLayout(row)
        self.enrolled = fingers
        self.finger.clear()
        for f, title in fp.FINGERS:
            if f not in fingers:
                self.finger.addItem(title, f)
        self._buttons()

    def _buttons(self):
        idle = self.enrolling is None and not self.claimed and self.reader is not None and not self.why
        self.add.setEnabled(idle and self.finger.count() > 0)
        self.finger.setEnabled(idle)
        self.remove_all.setEnabled(idle and bool(getattr(self, "enrolled", [])))
        self.remove_all.setVisible(bool(getattr(self, "enrolled", [])))
        for b in getattr(self, "rows", {}).values():
            b.setEnabled(idle)
        self.cancel.setVisible(self.enrolling is not None)
        if self.why:
            self.progress.setText("Only shown here: %s." % self.why)

    # ------------------------------------------------------------------ talking to fprintd
    def _call(self, method, sig, args, then, fail=None):
        from gi.repository import Gio, GLib

        hold = self.hold

        def finished(c, res):
            # the next step runs after this GLib callback has returned (QTimer 0): a synchronous bus call made
            # inside the callback itself upsets GLib's thread-default context stack
            try:
                r = c.call_finish(res)
            except Exception as e:                              # noqa: BLE001
                name = sysdbus.error_name(e)
                text = fp.error_words(name, sysdbus.short(e))
                QTimer.singleShot(0, controls.if_alive(self, lambda: (fail or self._failed)(text, name)))
                return
            if not controls.alive(self):                        # the page was left while the call was out
                if method == "Claim":                           # claimed for nobody: give it back at once
                    _quiet(c, hold.reader["path"], "Release")
                return
            v = r.unpack() if r is not None else None
            QTimer.singleShot(0, controls.if_alive(self, lambda: then(v)))
        self.conn.call(fp.NAME, self.reader["path"], fp.DIFACE, method, GLib.Variant(sig, tuple(args)) if sig else None,
                       None, Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION, 120000, None, finished)

    def _failed(self, text, _name=None):
        self._release(lambda: self._end(text, ok=False))

    def _release(self, then):
        if not self.claimed:
            then()
            return

        def released(_r=None, *_a):
            self.claimed = False
            then()
        self._call("Release", None, (), released, fail=lambda *_a: released())

    def _end(self, text, ok=True):
        self.enrolling = None
        self.progress.setText("")
        self.fill()
        self.say(text, ok)
        self.done.emit()

    def _claim(self, then):
        def claimed(_r):
            self.claimed = True
            then()
        self._call("Claim", "(s)", ("",), claimed, fail=lambda text, _n=None: self._end(text, ok=False))

    def start_enroll(self):
        f = self.finger.currentData()
        if not f or self.reader is None or self.why:
            return
        self.enrolling, self.stage = f, 0
        self.say("")
        self._prompt()
        self._buttons()

        def go():
            self.sub = self.conn.signal_subscribe(fp.NAME, fp.DIFACE, "EnrollStatus", self.reader["path"], None, 0,
                                                  self._status)
            self._call("EnrollStart", "(s)", (f,), lambda _r: None, fail=self._enroll_failed)
        self._claim(go)

    def _prompt(self, extra=""):
        n = self.reader["stages"] if self.reader else 0
        what = fp.FINGER_NAMES.get(self.enrolling, "your finger").lower()
        how = "Swipe your %s across the reader" % what if self.reader and self.reader["scan"] == "swipe" else \
            "Touch the reader with your %s, then lift it" % what
        step = " (%d of %d)" % (min(self.stage + 1, n), n) if n > 0 else ""
        self.progress.setText((extra + " " if extra else "") + how + step + ".")

    def _unsubscribe(self):
        if self.sub is not None:
            self.conn.signal_unsubscribe(self.sub)
            self.sub = None

    def _enroll_failed(self, text, _name=None):
        self._unsubscribe()
        self._failed(text)

    def _status(self, conn, sender, path, iface, signal, params):
        result, last = params.unpack()
        QTimer.singleShot(0, controls.if_alive(self, lambda: self._on_status(result, last)))   # out of GLib's callback

    def _on_status(self, result, last):
        if self.enrolling is None:
            return
        if not last:
            if result == "enroll-stage-passed":
                self.stage += 1
                self._prompt()
            else:
                self._prompt(fp.ENROLL_WORDS.get(result, result))
            return
        self._unsubscribe()
        ok = result == "enroll-completed"
        text = fp.ENROLL_WORDS.get(result, "Enrolling ended: %s" % result)
        self._call("EnrollStop", None, (), lambda _r: self._release(lambda: self._end(text, ok)),
                   fail=lambda *_a: self._release(lambda: self._end(text, ok)))

    def cancel_enroll(self):
        if self.enrolling is None:
            return
        self._unsubscribe()
        words = "Cancelled. Nothing was added."
        self._call("EnrollStop", None, (), lambda _r: self._release(lambda: self._end(words, ok=True)),
                   fail=lambda *_a: self._release(lambda: self._end(words, ok=True)))

    def delete(self, finger):
        """One finger (DeleteEnrolledFinger), or every finger of this account (finger None: DeleteEnrolledFingers2)."""
        if self.reader is None or self.why or self.enrolling is not None:
            return
        self.say("")
        self.claimed = False
        self._buttons()
        name = fp.FINGER_NAMES.get(finger, finger)

        def gone(_r):
            self._release(lambda: self._end("%s removed." % name if finger else "All fingerprints removed."))

        def refused(text, ename=None):
            if finger and (ename or "").endswith("UnknownMethod"):
                text = "This version of the fingerprint service can only remove all fingerprints at once."
            self._failed(text)

        def go():
            if finger:
                self._call("DeleteEnrolledFinger", "(s)", (finger,), gone, fail=refused)
            else:
                self._call("DeleteEnrolledFingers2", None, (), gone, fail=refused)
        self._claim(go)
