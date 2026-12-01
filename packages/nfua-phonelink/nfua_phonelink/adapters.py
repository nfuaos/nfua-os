"""The real desktop behind the service's adapters (GLib main loop, no Qt):

* DBusNotifier  org.freedesktop.Notifications (Notification Center): cards, buttons, closing;
                only signals from the name's real owner are taken.
* GtkClipboard  the CLIPBOARD selection through GTK 3 (owner-change); a password manager's secret
                mark is read from the targets. Without a display: NullClipboard (feature off).
* Ringer        a sound in a loop through pw-play (or paplay) until stopped or time is up.
* Opener        xdg-open for http(s) links, files and folders, started as the user's own program.
* Launcher      starts Phone Link's reply box (`nfua-phonelink --reply`).

Inside a test harness the outside programs are stand-ins named by $NFUA_PHONELINK_PLAYER,
$NFUA_PHONELINK_OPEN and $NFUA_PHONELINK_LAUNCH; without them nothing is started.
"""
import logging
import os
import sys
import time

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib   # noqa: E402

from . import interop, safety   # noqa: E402

log = logging.getLogger("nfua-phonelink.adapters")
N_NAME, N_PATH, N_IFACE = "org.freedesktop.Notifications", "/org/freedesktop/Notifications", \
    "org.freedesktop.Notifications"


# ---------------------------------------------------------------- notifications
class DBusNotifier:
    def __init__(self, bus=None):
        self.bus = bus or Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.ids = {}                     # tag -> server id
        self.tags = {}                    # server id -> tag
        self.pending_close = set()        # closed before the server answered Notify
        self.on_action = lambda tag, key: None
        self.on_closed = lambda tag, reason: None
        self.subs = [
            self.bus.signal_subscribe(N_NAME, N_IFACE, "ActionInvoked", N_PATH, None, Gio.DBusSignalFlags.NONE,
                                      self._action, None),
            self.bus.signal_subscribe(N_NAME, N_IFACE, "NotificationClosed", N_PATH, None,
                                      Gio.DBusSignalFlags.NONE, self._closed, None),
        ]

    def show(self, tag, app, title, body, icon=None, actions=(), urgency=1, sound=None):
        flat = []
        for key, label in actions:
            flat += [key, label]
        hints = {"urgency": GLib.Variant("y", max(0, min(2, urgency)))}
        app_icon = ""
        if icon:
            app_icon = "file://" + icon           # the group and toast header show the phone app's icon
            hints["image-path"] = GLib.Variant("s", app_icon)
        if sound is False:
            hints["suppress-sound"] = GLib.Variant("b", True)
        if urgency == 2:
            hints["resident"] = GLib.Variant("b", True)
        params = GLib.Variant("(susssasa{sv}i)", (app, self.ids.get(tag, 0), app_icon, title,
                                                  GLib.markup_escape_text(body or ""), flat, hints, -1))
        self.pending_close.discard(tag)
        self.bus.call(N_NAME, N_PATH, N_IFACE, "Notify", params, GLib.VariantType("(u)"),
                      Gio.DBusCallFlags.NONE, 5000, None, self._shown, tag)

    def _shown(self, bus, res, tag):
        try:
            nid = bus.call_finish(res).unpack()[0]
        except GLib.Error as e:
            log.warning("Notify failed: %s", e.message)
            return
        old = self.ids.get(tag)
        if old and old != nid:
            self.tags.pop(old, None)
        self.ids[tag], self.tags[nid] = nid, tag
        if tag in self.pending_close:
            self.close(tag)

    def close(self, tag):
        nid = self.ids.get(tag)
        if nid is None:
            self.pending_close.add(tag)
            return
        self.bus.call(N_NAME, N_PATH, N_IFACE, "CloseNotification", GLib.Variant("(u)", (nid,)), None,
                      Gio.DBusCallFlags.NONE, 5000, None, None, None)

    def _action(self, _bus, _sender, _path, _iface, _sig, params, _data):
        nid, key = params.unpack()
        tag = self.tags.get(nid)
        if tag is not None:
            self.on_action(tag, key)

    def _closed(self, _bus, _sender, _path, _iface, _sig, params, _data):
        nid, reason = params.unpack()
        tag = self.tags.pop(nid, None)
        if tag is None:
            return
        if self.ids.get(tag) == nid:
            del self.ids[tag]
        self.on_closed(tag, reason)

    def stop(self):
        for s in self.subs:
            self.bus.signal_unsubscribe(s)
        self.subs = []


# ---------------------------------------------------------------- clipboard
class NullClipboard:
    """No display: the shared clipboard stays off."""

    def __init__(self):
        self.on_change = None

    def get_text(self):
        return None, False

    def set_text(self, text):
        log.info("clipboard: no display, text from the phone dropped")


class GtkClipboard:
    def __init__(self):
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk
        self.Gdk = Gdk
        self.cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        self.text, self.secret = None, False
        self.on_change = None
        self.cb.connect("owner-change", self._owner_change)
        self._read()

    @classmethod
    def make(cls):
        """A GtkClipboard when there is a display, else a NullClipboard."""
        if not os.environ.get("DISPLAY"):
            return NullClipboard()
        try:
            gi.require_version("Gtk", "3.0")
            from gi.repository import Gtk
            ok, _argv = Gtk.init_check(sys.argv[:1])
            if not ok:
                return NullClipboard()
            return cls()
        except (ValueError, ImportError, RuntimeError) as e:
            log.warning("clipboard unavailable: %r", e)
            return NullClipboard()

    def _owner_change(self, _cb, _event):
        self._read()

    def _read(self):
        # TARGETS through request_contents: request_targets hands PyGObject a NULL array with a
        # length of -1 when nobody owns the clipboard (GLib assertion warnings).
        self.cb.request_contents(self.Gdk.Atom.intern("TARGETS", False), self._targets, None)

    def _targets(self, _cb, sel, _data):
        names = []
        if sel is not None and sel.get_length() > 0:
            ok, atoms = sel.get_targets()
            names = [a.name() for a in atoms] if ok and atoms else []
        if not names:
            self.text, self.secret = None, False
            return
        secret = interop.SECRET_CLIPBOARD_TARGET in names
        self.cb.request_text(self._got_text, secret)

    def _got_text(self, _cb, text, secret):
        self.text, self.secret = text, bool(secret)
        if text and self.on_change:
            self.on_change(text, self.secret)

    def get_text(self):
        return self.text, self.secret

    def set_text(self, text):
        self.text, self.secret = text, False
        self.cb.set_text(text, -1)
        self.cb.store()


# ---------------------------------------------------------------- sound
def sound_file(name="phone-incoming-call"):
    dirs = [os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")]
    dirs += (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    for d in dirs:
        for ext in (".oga", ".ogg", ".wav"):
            p = os.path.join(d, "sounds", "freedesktop", "stereo", name + ext)
            if os.path.isfile(p):
                return p
    return None


def _outside(var, real):
    """The command to run: in a test harness only the stand-in named by $var (else None)."""
    if safety.in_harness():
        v = os.environ.get(var)
        return [v] if v else None
    return real


class Ringer:
    def __init__(self):
        self.ringing = False
        self.proc = None
        self.until = 0
        self.on_end = None
        self.timer = None

    def player(self):
        for cmd in ("pw-play", "paplay"):
            for d in (os.environ.get("PATH") or "/usr/bin:/bin").split(":"):
                if os.access(os.path.join(d, cmd), os.X_OK):
                    return [os.path.join(d, cmd)]
        return None

    def start(self, seconds, on_end=None):
        self.stop(quiet=True)
        self.ringing = True
        self.on_end = on_end
        self.until = time.monotonic() + seconds
        self.timer = GLib.timeout_add(int(seconds * 1000), self._time_up)
        self._play()

    def _play(self):
        if not self.ringing:
            return
        cmd = _outside("NFUA_PHONELINK_PLAYER", self.player())
        snd = sound_file()
        if not cmd or not snd:
            log.warning("ringing without sound: no player or no sound file")
            return
        try:
            self.proc = Gio.Subprocess.new(cmd + [snd], Gio.SubprocessFlags.STDOUT_SILENCE |
                                           Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error as e:
            log.warning("ringing: %s", e.message)
            return
        self.proc.wait_async(None, self._played, self.proc)

    def _played(self, proc, res, _p):
        try:
            proc.wait_finish(res)
        except GLib.Error:
            pass
        if proc is self.proc:
            self.proc = None
            if self.ringing and time.monotonic() < self.until:
                GLib.timeout_add(300, lambda: (self._play(), False)[1])

    def _time_up(self):
        self.timer = None
        self.stop()
        return False

    def stop(self, quiet=False):
        was = self.ringing
        self.ringing = False
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None
        if self.proc is not None:
            self.proc.force_exit()                # our own child, by its pid
            self.proc = None
        if was and not quiet and self.on_end:
            cb, self.on_end = self.on_end, None
            cb()


# ---------------------------------------------------------------- opening things
class Opener:
    def _run(self, *args):
        if safety.gate() is not None:
            log.info("not opening from an automation session")
            return
        cmd = _outside("NFUA_PHONELINK_OPEN", ["xdg-open"])
        if not cmd:
            log.info("test harness without a stand-in: nothing opened")
            return
        from nfua_common import restart
        try:
            restart.launch(cmd + list(args), drop_prefixes=("NFUA_PHONELINK_",))
        except OSError as e:
            log.warning("opening failed: %s", e)

    def open_url(self, url):
        self._run(url)

    def open_path(self, path):
        self._run(path)

    def open_folder(self, path):
        self._run(os.path.dirname(path) if os.path.isfile(path) else path)


class Launcher:
    """Starts Phone Link's own windows (the reply box, the window on a device)."""

    def _start(self, args, what):
        here = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
        cmd = _outside("NFUA_PHONELINK_LAUNCH", [sys.executable, os.path.join(here, "run.py")])
        if not cmd:
            return
        from nfua_common import restart
        try:
            restart.launch(cmd + args, drop_prefixes=("NFUA_PHONELINK_PLAYER", "NFUA_PHONELINK_OPEN"))
        except OSError as e:
            log.warning("%s: %s", what, e)

    def reply_box(self, dev_id, info):
        self._start(["--reply", dev_id, "--reply-id", info["reply"], "--app", info.get("app", ""),
                     "--title", info.get("title", ""), "--text", info.get("text", "")[:2000]], "reply box")

    def open_window(self, dev_id):
        self._start(["--device", dev_id], "window")


def real():
    return {"notifier": DBusNotifier(), "clipboard": GtkClipboard.make(), "ringer": Ringer(),
            "opener": Opener(), "launcher": Launcher()}
