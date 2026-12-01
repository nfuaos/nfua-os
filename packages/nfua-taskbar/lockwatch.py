"""Before the screen locks: let go of the keyboard and the pointer.

The lock screen (xsecurelock under nfua-lockscreen) must grab the keyboard and the pointer. While a
taskbar flyout, a taskbar menu or the Shut Down box holds them, it cannot: on a laptop it failed five
times on a lid close and the machine woke up unlocked. So the taskbar (and a Shut Down box started on its
own, `nfua-taskbar --shutdown-dialog`) closes every flyout, menu and the Shut Down box and lets the
keyboard and pointer go when any of these arrives:

  system bus  org.freedesktop.login1.Manager.PrepareForSleep(true)   path /org/freedesktop/login1
              (sender org.freedesktop.login1: suspend / hibernate / lid close; false = woke up: ignored)
  system bus  org.freedesktop.login1.Session.Lock                    path = this session's object
              (Win+L, `loginctl lock-session`; this session's path from Manager.GetSession($XDG_SESSION_ID),
              else GetSessionByPID; when neither answers, a Lock of any session counts)
  session bus io.github.nfuaos.LockScreen.Locking()                  any path, any sender
              (a signal the lock screen may send just before it grabs, for every shell app at once)

and when asked directly (the lock screen can wait for the answer, then grab):

  session bus io.github.nfuaos.Taskbar  /io/github/nfuaos/Taskbar  io.github.nfuaos.Taskbar.Hooks.ReleaseGrabs(s why)
              -> as: what was closed; returns after the X server has the grabs back

    Watch(on_lock)          subscribe; on_lock(why) is called on the main loop. .close() unsubscribes.
    release(why="")         close everything that holds a grab, ungrab, flush + sync; returns the names

NFUA_TASKBAR_LOGIND_BUS = a D-Bus address used instead of the system bus (tests: a stand-in logind).
"""
import os

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk   # noqa: E402

LOGIND = "org.freedesktop.login1"
MANAGER = "/org/freedesktop/login1"
SHELL_IFACE = "io.github.nfuaos.LockScreen"
SHELL_SIGNAL = "Locking"
released = []                     # (why, [names]) of every release (tests, --status)


def _say(text):
    print("nfua-taskbar: %s" % text, flush=True)


def release(why=""):
    """Close every taskbar flyout, menu and the Shut Down box of this process, then let the keyboard and
    the pointer go. Returns the names of what was closed (empty when nothing was open)."""
    from widgets import Flyout
    closed = []
    for w in Gtk.Window.list_toplevels():
        if not w.get_visible():
            continue
        if isinstance(w, Flyout):
            w.close()
            closed.append(type(w).__name__)
            continue
        child = w.get_child() if isinstance(w, Gtk.Bin) else None
        if isinstance(child, Gtk.Menu):
            child.cancel()
            closed.append("menu")
    for w in Gtk.Window.list_toplevels():         # a drag / resize of the (unlocked) bar ends as with Esc: the
        mover = getattr(w, "mover", None)           # grab goes below, and a pointer still "holding" the bar
        if mover is not None and mover.kind is not None:     # would move it on the next motion after the lock
            mover.cancel()
            closed.append("bar-%s" % ("drag" if mover.last_kind == "move" else "resize"))
    import power
    if power._dialog is not None:
        power._dialog.finish(None)                  # closed without running anything
        closed.append("shutdown-dialog")
    d = Gdk.Display.get_default()
    if d is not None:
        seat = d.get_default_seat()                 # None on a display without input devices (or going away)
        if seat is not None:
            seat.ungrab()                           # whatever is left (a drag of the bar, a menu's grab)
        d.flush()
        d.sync()
    released.append((why, closed))
    del released[:-20]
    _say("grabs released (%s): %s" % (why or "asked", ", ".join(closed) or "nothing was open"))
    return closed


class Watch:
    def __init__(self, on_lock):
        self.on_lock = on_lock
        self.system = self.session = None
        self.session_path = None
        self.subs = []                               # (connection, subscription id)
        self.alive = True
        self.error = None
        addr = os.environ.get("NFUA_TASKBAR_LOGIND_BUS")
        if addr:
            Gio.DBusConnection.new_for_address(
                addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                None, None, self._system_up)
        else:
            Gio.bus_get(Gio.BusType.SYSTEM, None, self._system_up)
        Gio.bus_get(Gio.BusType.SESSION, None, self._session_up)

    def _sub(self, conn, sender, iface, member, path, cb):
        self.subs.append((conn, conn.signal_subscribe(sender, iface, member, path, None,
                                                      Gio.DBusSignalFlags.NONE, cb)))

    # ---- the system bus: logind
    def _system_up(self, _src, res):
        try:
            conn = (Gio.DBusConnection.new_for_address_finish(res) if os.environ.get("NFUA_TASKBAR_LOGIND_BUS")
                    else Gio.bus_get_finish(res))
        except GLib.Error as e:
            self.error = "logind not reachable: %s" % e.message
            _say("lock watch: %s (flyouts are still closed on the lock screen's own signal)" % self.error)
            return
        if not self.alive:
            return
        self.system = conn
        self._sub(conn, LOGIND, LOGIND + ".Manager", "PrepareForSleep", MANAGER, self._sleep)
        sid = os.environ.get("XDG_SESSION_ID")
        method, args = ("GetSession", GLib.Variant("(s)", (sid,))) if sid else \
            ("GetSessionByPID", GLib.Variant("(u)", (os.getpid(),)))
        conn.call(LOGIND, MANAGER, LOGIND + ".Manager", method, args, GLib.VariantType("(o)"),
                  Gio.DBusCallFlags.NONE, 3000, None, self._got_session)

    def _got_session(self, conn, res):
        try:
            self.session_path = conn.call_finish(res).unpack()[0]
        except GLib.Error as e:
            self.session_path = None
            _say("lock watch: this session's logind object not found (%s): a Lock of any session counts" % e.message)
        if self.alive:
            self._sub(conn, LOGIND, LOGIND + ".Session", "Lock", self.session_path, self._lock)

    def _sleep(self, _conn, _sender, _path, _iface, _member, params):
        try:
            going = bool(params.unpack()[0])
        except (TypeError, IndexError, ValueError):
            return
        if going:
            self.on_lock("sleep")

    def _lock(self, _conn, _sender, path, _iface, _member, _params):
        if self.session_path is None or path == self.session_path:
            self.on_lock("logind Lock")

    # ---- the session bus: the lock screen's own signal
    def _session_up(self, _src, res):
        try:
            conn = Gio.bus_get_finish(res)
        except GLib.Error:
            return
        if not self.alive:
            return
        self.session = conn
        self._sub(conn, None, SHELL_IFACE, SHELL_SIGNAL, None, lambda *_a: self.on_lock("lock screen"))

    def state(self):
        return {"logind": self.system is not None, "session_path": self.session_path, "error": self.error,
                "lock_screen_signal": self.session is not None,
                "released": [{"why": w, "closed": c} for w, c in released[-5:]]}

    def close(self):
        self.alive = False
        for conn, sid in self.subs:
            conn.signal_unsubscribe(sid)
        self.subs = []
