"""One `pactl subscribe` for the whole taskbar process.

The speaker icon (items.Volume), the Start logo's microphone rule (logostate.MicWatch) and the Volume
Mixer window (mixer.Audio) all want to hear when the sound server changes something. Each used to run
its own `pactl subscribe`, so every event of the sound server (a stream starting, a volume step, a
level change while something plays) woke two or three resident children and the taskbar once per
child. Now they share one:

    listen(callback)       callback(line) for every event line; callback(None) when the sound server
                           came back after it was gone (read your state again). Starts the child on the
                           first listener. Returns a token for unlisten().
    unlisten(token)        the child stops with the last listener.
    state()                {"running", "listeners", "restarts"} (--status, tests)

No GTK here (GLib / Gio only).
"""
from gi.repository import Gio, GLib

import apps

RETRY_S = 3                 # the sound server went away: try again after this long


class _Subscription:
    def __init__(self):
        self.listeners = {}          # token -> callback
        self._next = 1
        self.sub = None              # the Gio.Subprocess of `pactl subscribe`
        self.retry = 0
        self.restarts = 0
        self._gen = 0                # a stale reader of an old child must not touch the new one

    def listen(self, cb):
        token = self._next
        self._next += 1
        self.listeners[token] = cb
        if self.sub is None and not self.retry:
            self._start()
        return token

    def unlisten(self, token):
        self.listeners.pop(token, None)
        if not self.listeners:
            self._stop()

    def state(self):
        return {"running": self.sub is not None, "listeners": len(self.listeners), "restarts": self.restarts}

    def _stop(self):
        self._gen += 1
        if self.retry:
            GLib.source_remove(self.retry)
            self.retry = 0
        if self.sub is not None:
            self.sub.force_exit()
            self.sub = None

    def _start(self):
        self._gen += 1
        gen = self._gen
        launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        launcher.setenv("LC_ALL", "C", True)
        try:
            self.sub = launcher.spawnv(apps.helper_argv(["pactl", "subscribe"]))
        except GLib.Error:
            self.sub = None
            self._retry_later()
            return False
        stream = Gio.DataInputStream.new(self.sub.get_stdout_pipe())

        def got(s, res):
            try:
                line, _n = s.read_line_finish_utf8(res)
            except GLib.Error:
                line = None
            if gen != self._gen:                     # stopped or restarted meanwhile
                return
            if line is None:                         # the sound server went away: try again later
                self.sub = None
                self._retry_later()
                return
            for cb in list(self.listeners.values()):
                try:
                    cb(line)
                except Exception:
                    import traceback
                    traceback.print_exc()
            s.read_line_async(GLib.PRIORITY_DEFAULT, None, got)
        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, got)
        return True

    def _retry_later(self):
        if self.listeners and not self.retry:
            self.retry = GLib.timeout_add_seconds(RETRY_S, self._again)

    def _again(self):
        self.retry = 0
        if self.listeners and self._start():
            self.restarts += 1
            for cb in list(self.listeners.values()):
                try:
                    cb(None)                         # back: read your state again
                except Exception:
                    import traceback
                    traceback.print_exc()
        return False


SUBSCRIPTION = _Subscription()


def listen(cb):
    return SUBSCRIPTION.listen(cb)


def unlisten(token):
    SUBSCRIPTION.unlisten(token)


def state():
    return SUBSCRIPTION.state()
