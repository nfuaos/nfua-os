"""Quit at once on SIGTERM / SIGINT / SIGHUP (0.2.5).

Python runs a signal handler only when the interpreter gets control. An idle Qt loop sleeps in C
(poll) for as long as nothing happens, so a plain `signal.signal(SIGTERM, ...)` waited until the
next event: Sticky Notes and the Overlay panel sat 40-135 s on a unit stop until systemd sent
SIGKILL (2026-11-19). Here the C-level handler also writes a byte into a socket pair that the
loop watches (`signal.set_wakeup_fd` + `QSocketNotifier`): the loop wakes, the Python handler
runs, and the app's own quit path is called once, in the GUI thread. No timer, nothing while idle.

    from nfua_common.qt.signals import quit_on_signals
    quit_on_signals(app, self.quit)          # the app's normal quit path (saves, closes, app.quit)

Call it from the main thread after the QApplication exists. Later signals of the set are ignored
once the callback ran (the quit path is under way; systemd's SIGKILL still ends a stuck one).
"""
import signal
import socket

DEFAULT_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)


class SignalQuit:
    """What quit_on_signals set up: `.fired` (the signal number that ran the callback, or None),
    `.off()` puts the old handlers and wakeup fd back."""

    def __init__(self, app, callback, signals):
        from PyQt6.QtCore import QSocketNotifier, QTimer
        self._timer = QTimer
        self.callback, self.signals, self.fired = callback, tuple(signals), None
        self._r, self._w = socket.socketpair()
        self._r.setblocking(False)
        self._w.setblocking(False)
        self._old_fd = signal.set_wakeup_fd(self._w.fileno(), warn_on_full_buffer=False)
        self._old = {s: signal.signal(s, self._handler) for s in self.signals}
        self.notifier = QSocketNotifier(self._r.fileno(), QSocketNotifier.Type.Read, app)
        self.notifier.activated.connect(self._drain)
        app._nfua_signal_quit = self          # keep it alive as long as the app

    def _drain(self, *_):
        try:
            while self._r.recv(64):
                pass
        except OSError:
            pass

    def _handler(self, signum, _frame):
        if self.fired is None:
            self.fired = signum
            self._timer.singleShot(0, self.callback)

    def off(self):
        for s, h in self._old.items():
            signal.signal(s, h if h is not None else signal.SIG_DFL)
        signal.set_wakeup_fd(self._old_fd)
        self.notifier.setEnabled(False)
        self._r.close()
        self._w.close()


def quit_on_signals(app, callback, signals=DEFAULT_SIGNALS):
    """Call CALLBACK (the app's quit path) once, in the GUI thread, as soon as one of SIGNALS
    arrives, even while the Qt loop sleeps. Returns a SignalQuit."""
    return SignalQuit(app, callback, signals)
