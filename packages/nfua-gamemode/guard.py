"""The watcher's loop while Game Mode is on (GLib main loop; started by `run.py --watch`).

Every 2 s `core.tick()` (game quit -> off, new game threads get their half, the reminder). Game
Mode is also turned off, so nothing stays frozen, when:

  - the screen is locked (logind's LockedHint of the user's graphical session, set by the lock
    screen; setting "off_on_lock"),
  - the session signs out (the Xfce session manager enters its shutdown state: frozen apps would
    never answer its "save yourself" request and sign-out would hang),
  - the computer shuts down or goes to sleep (logind PrepareForShutdown / PrepareForSleep, with a
    delay inhibitor so the apps are thawed before that happens).

Buses: the session bus of the environment; the system bus, or $NFUA_GAMEMODE_SYSTEM_BUS (the
tests' private stand-in of logind). A test run (test root set) never talks to the real system
bus.
"""

import os
import signal
import sys

import core

LOGIN = "org.freedesktop.login1"
XFSM = "org.xfce.SessionManager"
XFSM_SHUTDOWN = 3                     # XFSM_MANAGER_SHUTDOWN; 4 = shutdown phase 2


class Guard:
    def __init__(self, token, interval=2.0):
        from gi.repository import GLib
        self.GLib = GLib
        self.token = token
        self.interval = interval
        self.loop = GLib.MainLoop()
        self.inhibit_fd = None
        self.system = None
        self.session = None
        self.session_path = None
        self.reason = None
        self.focus = None                   # (name, path, interface, cookie) of the focus assist hold

    # ---------------------------------------------------------------- buses
    def _system_bus(self):
        from gi.repository import Gio
        addr = os.environ.get("NFUA_GAMEMODE_SYSTEM_BUS")
        try:
            if addr:
                return Gio.DBusConnection.new_for_address_sync(
                    addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                    None, None)
            if core.test_root() is not None:
                return None
            return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except Exception as e:             # noqa: BLE001
            self.log("no system bus: %s" % e)
            return None

    def log(self, text):
        print("nfua-gamemode watcher: %s" % text, file=sys.stderr, flush=True)

    def setup_logind(self):
        from gi.repository import Gio, GLib
        bus = self.system = self._system_bus()
        if bus is None:
            return
        path = "/org/freedesktop/login1"
        try:
            r, fds = bus.call_with_unix_fd_list_sync(
                LOGIN, path, LOGIN + ".Manager", "Inhibit",
                GLib.Variant("(ssss)", ("shutdown:sleep", "Game Mode",
                                        "Unfreezing the apps Game Mode froze", "delay")),
                GLib.VariantType("(h)"), Gio.DBusCallFlags.NONE, 5000, None, None)
            self.inhibit_fd = fds.get(r.unpack()[0])
        except Exception as e:             # noqa: BLE001
            self.log("no delay inhibitor: %s" % e)
        for sig in ("PrepareForShutdown", "PrepareForSleep"):
            bus.signal_subscribe(LOGIN, LOGIN + ".Manager", sig, path, None,
                                 Gio.DBusSignalFlags.NONE, self.on_prepare, None)
        try:
            r = bus.call_sync(LOGIN, path, LOGIN + ".Manager", "GetUser", GLib.Variant("(u)", (os.getuid(),)),
                              GLib.VariantType("(o)"), Gio.DBusCallFlags.NONE, 5000, None)
            user = r.unpack()[0]
            r = bus.call_sync(LOGIN, user, "org.freedesktop.DBus.Properties", "Get",
                              GLib.Variant("(ss)", (LOGIN + ".User", "Display")), GLib.VariantType("(v)"),
                              Gio.DBusCallFlags.NONE, 5000, None)
            self.session_path = r.unpack()[0][1]
        except Exception as e:             # noqa: BLE001
            self.log("no graphical session found: %s" % e)
        if self.session_path and self.session_path != "/":
            bus.signal_subscribe(LOGIN, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                                 self.session_path, None, Gio.DBusSignalFlags.NONE, self.on_session_props, None)
            bus.signal_subscribe(LOGIN, LOGIN + ".Session", "Lock", self.session_path, None,
                                 Gio.DBusSignalFlags.NONE, lambda *a: self.locked(), None)
            if self.locked_hint():
                self.locked()

    def locked_hint(self):
        from gi.repository import Gio, GLib
        try:
            r = self.system.call_sync(LOGIN, self.session_path, "org.freedesktop.DBus.Properties", "Get",
                                      GLib.Variant("(ss)", (LOGIN + ".Session", "LockedHint")),
                                      GLib.VariantType("(v)"), Gio.DBusCallFlags.NONE, 5000, None)
            return bool(r.unpack()[0])
        except Exception:                  # noqa: BLE001
            return False

    def setup_session(self):
        from gi.repository import Gio
        try:
            self.session = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except Exception as e:             # noqa: BLE001
            self.log("no session bus: %s" % e)
            return
        self.session.signal_subscribe(XFSM, "org.xfce.Session.Manager", "StateChanged", "/org/xfce/SessionManager",
                                      None, Gio.DBusSignalFlags.NONE, self.on_xfsm_state, None)
        if core.read_settings().get("focus_assist", True):
            self.hold_focus()

    @staticmethod
    def focus_candidates():
        """The Notification Center's bus names: the new one, its older ones, and the one it has
        before its own rename."""
        out = []
        try:
            from nfua_common import dbus
            for n, p in zip(dbus.all_bus_names("ActionCenter"), dbus.all_object_paths("ActionCenter")):
                out.append((n, p, n))
        except Exception:                  # noqa: BLE001
            pass
        out.append(("net.local.ActionCenter", "/ActionCenter", "net.local.ActionCenter"))
        return out

    def hold_focus(self):
        """Focus assist on while Game Mode is on, through the Notification Center's own D-Bus
        API. The hold belongs to this process's bus connection, so it ends with it."""
        from gi.repository import Gio, GLib
        for name, path, iface in self.focus_candidates():
            try:
                r = self.session.call_sync(name, path, iface, "HoldFocusAssist", GLib.Variant("(s)", ("Game Mode",)),
                                           GLib.VariantType("(u)"), Gio.DBusCallFlags.NO_AUTO_START, 3000, None)
                self.focus = (name, path, iface, r.unpack()[0])
                return True
            except Exception:              # noqa: BLE001 - not there, or no such method yet
                continue
        self.log("focus assist not held: the Notification Center has no HoldFocusAssist")
        return False

    # ---------------------------------------------------------------- events
    def end(self, reason):
        """Game Mode off for `reason` (only the Game Mode this watcher belongs to)."""
        if self.reason is None and core.read_state().get("watch_token") == self.token:
            self.reason = reason
            core.off(reason)
        self.release()
        self.loop.quit()

    def release(self):
        if self.focus is not None and self.session is not None:
            from gi.repository import Gio, GLib
            name, path, iface, cookie = self.focus
            try:
                self.session.call_sync(name, path, iface, "ReleaseFocusAssist", GLib.Variant("(u)", (cookie,)),
                                       None, Gio.DBusCallFlags.NO_AUTO_START, 3000, None)
            except Exception:              # noqa: BLE001 - the connection's end releases it anyway
                pass
            self.focus = None
        if self.inhibit_fd is not None:
            try:
                os.close(self.inhibit_fd)
            except OSError:
                pass
            self.inhibit_fd = None

    def on_prepare(self, _c, _s, _p, _i, name, params, _u):
        if params.unpack()[0]:
            self.end("the computer shuts down" if name == "PrepareForShutdown" else "the computer goes to sleep")

    def on_session_props(self, _c, _s, _p, _i, _n, params, _u):
        _iface, changed, invalid = params.unpack()
        if changed.get("LockedHint") or ("LockedHint" in invalid and self.locked_hint()):
            self.locked()

    def locked(self):
        if core.read_settings().get("off_on_lock", True):
            self.end("the screen was locked")

    def on_xfsm_state(self, _c, _s, _p, _i, _n, params, _u):
        _old, new = params.unpack()
        if new >= XFSM_SHUTDOWN:
            self.end("signing out")

    def on_tick(self):
        st = core.tick()
        if not st.get("on") or st.get("watch_token") != self.token:
            self.release()
            self.loop.quit()
            return False
        return True

    # ---------------------------------------------------------------- run
    def run(self):
        GLib = self.GLib
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            GLib.unix_signal_add(GLib.PRIORITY_HIGH, sig, lambda: self.end("the watcher was stopped") or False)
        self.setup_session()
        self.setup_logind()
        if self.reason is None:
            self.GLib.timeout_add(int(self.interval * 1000), self.on_tick)
            self.loop.run()
        return 0


def set_parent_death_signal():
    """The loop gets SIGTERM when its supervisor dies, even by SIGKILL (prctl PR_SET_PDEATHSIG)."""
    try:
        import ctypes
        ctypes.CDLL(None).prctl(1, signal.SIGTERM, 0, 0, 0)
    except Exception:                      # noqa: BLE001
        pass


def main(token):
    set_parent_death_signal()
    sup = os.environ.get("NFUA_GAMEMODE_SUPERVISOR", "")
    if sup.isdigit() and os.getppid() != int(sup):     # the supervisor died before prctl
        core.off_if_token(token, "the watcher stopped")
        return 0
    return Guard(token).run()
