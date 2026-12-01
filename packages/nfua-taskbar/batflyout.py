"""The battery flyout: what a click on the battery part opens (laptops only; a desktop has no battery part).

  Profiles       the power mode daemon over D-Bus: org.freedesktop.UPower.PowerProfiles, else the older
                 name net.hadess.PowerProfiles (whichever the system bus has): the profiles it offers and
                 the active one; switching = its ActiveProfile property (allowed for the active session)
  Brightness     the screen brightness slider through the OSD's command line (nfua-osd, never written to
                 sysfs here): `--get-brightness --json` reads, `brightness N --device ID --no-show` sets
  BatteryFlyout  the charge, the state and the time left / until full (battery.py, the H-37 rule: no
                 time until full from a controller that makes its numbers up), the power mode slider,
                 the brightness slider and the "Battery settings" link

What is shown:
  power mode   only while the daemon runs (a name on the bus; never started, never installed) and
               offers at least two of power-saver / balanced / performance; only the ones it offers
  brightness   only when /sys/class/backlight holds a panel AND the OSD names it as its default
               device (backlight:<name>); a desktop (no panel) has no slider. External monitors
               (DDC/CI) are left to the Action Center's slider and the brightness keys.
  link         only while the program of `battery.settings` is there

Nothing is read before the first click: the D-Bus connection, the OSD call and the sysfs look happen
when the flyout opens. Stand-ins for tests: NFUA_TASKBAR_PROFILES_BUS (the address of a private bus
that holds a stand-in daemon), NFUA_TASKBAR_OSD (a stand-in OSD program), NFUA_TASKBAR_SYSFS (a /sys
folder). From an automation session or a test harness the real daemon and the real OSD are only read: a
switch or a brightness change is written down (`last_set`, `sent`), never done.
"""
import json
import os

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk, Pango   # noqa: E402

import apps                                                   # noqa: E402
import battery                                                # noqa: E402
from widgets import Cell, Flyout, screen_rect                 # noqa: E402

DAEMONS = (("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles"),
           ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles"))
PROPS = "org.freedesktop.DBus.Properties"
ORDER = ("power-saver", "balanced", "performance")             # left to right on the slider
MIN_BRIGHTNESS = 5       # the slider's lowest stop: a laptop panel stays readable (the OSD floors it at 5 % too)
LABELS = {"power-saver": "Best battery life", "balanced": "Balanced", "performance": "Best performance"}
SEND_MS = 120                                                  # brightness: one OSD call per pause
MODE_MS = 250                                                  # power mode: switched when the slider rests


def log(text):
    print("battery: %s" % text, flush=True)


def _automation_session():
    from drives import _automation_session as gate         # one gate for the whole bar
    return gate()


def sysfs():
    return os.environ.get("NFUA_TASKBAR_SYSFS") or "/sys"


def panel_present(root=None):
    """True when the kernel lists a backlight (a laptop panel) under <sys>/class/backlight."""
    try:
        return bool(os.listdir(os.path.join(root or sysfs(), "class", "backlight")))
    except OSError:
        return False


def osd_command(cfg):
    """The OSD's program: NFUA_TASKBAR_OSD (tests: used only when it is there and runnable), else
    `battery.osd` (a name through the common library's app table, or a full path); None when missing."""
    over = os.environ.get("NFUA_TASKBAR_OSD")
    if over:
        return over if os.access(over, os.X_OK) else None
    name = (cfg or {}).get("osd") or "nfua-osd"
    if os.path.isabs(name):
        return name if os.access(name, os.X_OK) else None
    try:
        import wire  # noqa: F401
        from nfua_common import apps as common_apps
        found = common_apps.command(name)
        if found:
            return found
    except Exception:
        pass
    import shutil
    return shutil.which(name)


def status_line(info):
    """The line under the big percentage: the time left, the time until full, or the state in words."""
    if not info:
        return "No battery"
    state, mins = info["state"], info["minutes"]
    if state == "discharging":
        return "%s remaining" % battery._span(mins) if mins else "On battery"
    if state == "charging":
        return "Charging · %s until full" % battery._span(mins) if mins else "Charging"
    if state == "full":
        return "Fully charged"
    return "Plugged in, not charging"


def watts_line(info, watts=None):
    """Live wattage text under status_line while discharging or charging, or "" when unavailable."""
    if not info or watts is None or watts <= 0:
        return ""
    if info["state"] == "discharging":
        return "Using %.1f W" % watts
    if info["state"] == "charging":
        return "Charging %.1f W" % watts
    return ""


# ------------------------------------------------------------------------------------------
class Profiles:
    """The power mode daemon, read on demand. `offered` = the known profiles it offers, in slider
    order; `active` = its ActiveProfile; `name` = the bus name in use (None: no daemon)."""

    def __init__(self, on_change):
        self.on_change = on_change
        addr = os.environ.get("NFUA_TASKBAR_PROFILES_BUS")
        self.real = not addr
        self.conn = None
        self.name = self.path = None
        self.offered, self.active = [], None
        self.error = ""
        self.last_set = None           # the last switch asked for ("refused:<profile>" from an automation session)
        self._subs = []
        try:
            if addr:
                self.conn = Gio.DBusConnection.new_for_address_sync(
                    addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
                    | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
            else:
                self.conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error as e:
            log("no system bus for the power mode: %s" % e.message)
            return
        for name, path in DAEMONS:
            self._subs.append(self.conn.signal_subscribe(None, PROPS, "PropertiesChanged", path, None,
                                                         Gio.DBusSignalFlags.NONE, self._changed))
            # the daemon starting or ending (an update, a crash) while the flyout is open
            self._subs.append(self.conn.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus",
                                                         "NameOwnerChanged", "/org/freedesktop/DBus", name,
                                                         Gio.DBusSignalFlags.NONE, self._owner))

    def close(self):
        if self.conn is not None:
            for s in self._subs:
                self.conn.signal_unsubscribe(s)
        self._subs = []
        self.on_change = lambda: None

    def _changed(self, _conn, _sender, _path, _iface, _member, params):
        try:
            iface = params.unpack()[0]
        except Exception:
            return
        if iface == self.name:
            self.refresh()

    def _owner(self, *_a):
        self.refresh()

    def refresh(self):
        """Ask which daemon runs (ListNames: a name that is only activatable is not started), then
        its properties. on_change() follows."""
        if self.conn is None:
            self._clear()
            return
        self.conn.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames",
                       None, GLib.VariantType("(as)"), Gio.DBusCallFlags.NONE, 2000, None, self._names)

    def _clear(self, why=""):
        self.name = self.path = None
        self.offered, self.active = [], None
        if why:
            log(why)
        self.on_change()

    def _names(self, conn, res):
        try:
            names = set(conn.call_finish(res).unpack()[0])
        except GLib.Error as e:
            self._clear("bus names not read: %s" % e.message)
            return
        found = next(((n, p) for n, p in DAEMONS if n in names), None)
        if found is None:
            self._clear()
            return
        self.name, self.path = found
        conn.call(self.name, self.path, PROPS, "GetAll", GLib.Variant("(s)", (self.name,)),
                  GLib.VariantType("(a{sv})"), Gio.DBusCallFlags.NONE, 2000, None, self._props)

    def _props(self, conn, res):
        try:
            props = conn.call_finish(res).unpack()[0]
        except GLib.Error as e:
            self._clear("power modes not read: %s" % e.message)
            return
        have = set()
        for p in props.get("Profiles") or []:
            if isinstance(p, dict) and isinstance(p.get("Profile"), str):
                have.add(p["Profile"])
        self.offered = [p for p in ORDER if p in have]
        active = props.get("ActiveProfile")
        self.active = active if isinstance(active, str) else None
        self.on_change()

    def usable(self):
        return self.name is not None and len(self.offered) >= 2

    def set(self, profile):
        """Switch to `profile` (one the daemon offers). False when refused or not possible."""
        if self.conn is None or self.name is None or profile not in self.offered:
            return False
        if self.real and _automation_session():
            self.last_set = "refused:" + profile
            log("would switch the power mode to %s (an automation session / test harness only reads it)" % profile)
            return False
        self.last_set = profile
        self.error = ""
        self.active = profile          # shown at once; _set_done reads the daemon's answer back
        self.conn.call(self.name, self.path, PROPS, "Set",
                       GLib.Variant("(ssv)", (self.name, "ActiveProfile", GLib.Variant("s", profile))),
                       None, Gio.DBusCallFlags.NONE, 5000, None, self._set_done)
        return True

    def _set_done(self, conn, res):
        try:
            conn.call_finish(res)
        except GLib.Error as e:
            self.error = "The power mode was not changed: %s" % (e.message.split(":")[-1].strip() or "refused")
            log(self.error)
        self.refresh()


# ------------------------------------------------------------------------------------------
class Brightness:
    """The laptop panel's brightness through the OSD. `device` = its id (backlight:<name>), None: no
    slider. Writes are bunched: the newest level goes out when the slider pauses, one call at a time."""

    def __init__(self, cfg, on_change):
        self.cfg, self.on_change = cfg, on_change
        self.real = not os.environ.get("NFUA_TASKBAR_OSD")
        self.device, self.level = None, None
        self.sent = []                 # levels handed to the OSD (("refused", N) from an automation session)
        self._want = None
        self._timer = 0
        self._proc = None
        self._alive = True

    def close(self):
        self._alive = False
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        self.on_change = lambda: None

    def refresh(self):
        osd = osd_command(self.cfg)
        if not osd or not panel_present():
            self.device = self.level = None
            self.on_change()
            return
        try:
            p = Gio.Subprocess.new([osd, "--get-brightness", "--json"],
                                   Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error as e:
            log("brightness not read: %s" % e.message)
            self.device = self.level = None
            self.on_change()
            return
        p.communicate_utf8_async(None, None, self._read)

    def _read(self, proc, res):
        try:
            _ok, out, _err = proc.communicate_utf8_finish(res)
            data = json.loads(out or "") if proc.get_exit_status() == 0 else {}
        except (GLib.Error, ValueError):
            data = {}
        dev = data.get("default") if isinstance(data, dict) else None
        level = data.get("level") if isinstance(data, dict) else None
        if isinstance(dev, str) and dev.startswith("backlight:") and isinstance(level, (int, float)):
            self.device, self.level = dev, max(0, min(100, int(round(level))))
        else:
            self.device = self.level = None
        if self._alive:
            self.on_change()

    def set(self, level):
        if self.device is None:
            return
        self._want = max(MIN_BRIGHTNESS, min(100, int(level)))
        self.level = self._want
        if not self._timer:
            self._timer = GLib.timeout_add(SEND_MS, self._send)

    def _send(self):
        self._timer = 0
        if self._want is None or not self._alive:
            return False
        if self._proc is not None:                    # the call before is still running: once it ends
            self._timer = GLib.timeout_add(SEND_MS // 2, self._send)
            return False
        level, self._want = self._want, None
        if self.real and _automation_session():
            self.sent.append(("refused", level))
            log("would set the brightness to %d (an automation session / test harness only reads it)" % level)
            return False
        osd = osd_command(self.cfg)
        if not osd:
            return False
        try:
            self._proc = Gio.Subprocess.new([osd, "brightness", str(level), "--device", self.device, "--no-show"],
                                            Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error as e:
            log("brightness not set: %s" % e.message)
            return False
        self.sent.append(level)
        self._proc.wait_async(None, self._sent)
        return False

    def _sent(self, proc, res):
        try:
            proc.wait_finish(res)
        except GLib.Error:
            pass
        self._proc = None


# ------------------------------------------------------------------------------------------
class BatteryFlyout(Flyout):
    WIDTH = 360

    def __init__(self, part):
        super().__init__(part, "battery-flyout")
        self.part = part
        self.profiles = Profiles(self.sync)
        self.light = Brightness(part.cfg, self.sync)
        self._mode_timer = 0
        self._mode_shown = []          # the profiles the slider holds now
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        outer.set_size_request(self.WIDTH, -1)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        body.get_style_context().add_class("body")
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        self.percent = self._label("", "percent")
        self.percent.set_valign(Gtk.Align.CENTER)
        head.pack_start(self.percent, False, False, 0)
        head_info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        head_info.set_valign(Gtk.Align.CENTER)
        self.status = self._label("", "status")
        head_info.pack_start(self.status, False, False, 0)
        self.watts = self._label("", "dim")
        self.watts.set_no_show_all(True)
        head_info.pack_start(self.watts, False, False, 0)
        head.pack_start(head_info, True, True, 0)
        body.pack_start(head, False, False, 0)

        # power mode: title, slider, the names of both ends
        self.mode_box = self._section()
        inner = self.mode_box.inner
        self.mode_title = self._label("", "section-title")
        inner.pack_start(self.mode_title, False, False, 0)
        self.mode_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 2, 1)
        self.mode_scale.set_draw_value(False)
        self.mode_scale.set_round_digits(0)
        self.mode_scale.get_style_context().add_class("mode")
        self.mode_scale.set_size_request(300, -1)
        self._mode_sid = self.mode_scale.connect("value-changed", self._mode_moved)
        inner.pack_start(self.mode_scale, False, False, 0)
        ends = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.mode_low, self.mode_high = self._label("", "dim"), self._label("", "dim")
        self.mode_high.set_xalign(1)
        ends.pack_start(self.mode_low, True, True, 0)
        ends.pack_end(self.mode_high, True, True, 0)
        inner.pack_start(ends, False, False, 0)
        inner.show_all()
        body.pack_start(self.mode_box, False, False, 0)

        # brightness: title, slider, number
        self.light_box = self._section()
        inner = self.light_box.inner
        inner.pack_start(self._label("Brightness", "section-title"), False, False, 0)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.light_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, MIN_BRIGHTNESS, 100, 1)
        self.light_scale.set_draw_value(False)
        self.light_scale.set_round_digits(0)
        self.light_scale.set_increments(5, 10)
        self.light_scale.set_size_request(260, -1)
        self._light_sid = self.light_scale.connect("value-changed", self._light_moved)
        row.pack_start(self.light_scale, True, True, 0)
        self.light_number = self._label("0", "number")
        self.light_number.set_xalign(1)
        self.light_number.set_width_chars(3)
        row.pack_start(self.light_number, False, False, 0)
        inner.pack_start(row, False, False, 0)
        inner.show_all()
        body.pack_start(self.light_box, False, False, 0)

        self.note = self._label("", "note", wrap=True)
        self.note.set_no_show_all(True)
        body.pack_start(self.note, False, False, 0)
        outer.pack_start(body, False, False, 0)

        # Battery settings
        self.link_box = self._section()
        inner = self.link_box.inner
        line = Gtk.Box()
        line.get_style_context().add_class("line")
        inner.pack_start(line, False, False, 0)
        self.link = Cell("battery-link", on_click=lambda _c, ev: ev.button == 1 and self.open_settings())
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        text.pack_start(self._label("Battery settings", "link"), False, False, 0)
        self.link.add(text)
        inner.pack_start(self.link, False, False, 0)
        inner.show_all()
        outer.pack_start(self.link_box, False, False, 0)
        self.add(outer)
        self.connect("destroy", self._gone)

    # ---- building
    @staticmethod
    def _label(text, *classes, wrap=False):
        lab = Gtk.Label(label=text, xalign=0)
        if wrap:
            lab.set_line_wrap(True)
            lab.set_max_width_chars(40)
        else:
            lab.set_ellipsize(Pango.EllipsizeMode.END)
        for c in classes:
            lab.get_style_context().add_class(c)
        return lab

    @staticmethod
    def _section():
        """A part that show_all() leaves alone: shown only by sync() when it has something to show."""
        holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        holder.set_no_show_all(True)
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        holder.inner = inner
        holder.pack_start(inner, False, False, 0)
        return holder

    def _gone(self, *_a):
        if self._mode_timer:
            GLib.source_remove(self._mode_timer)
            self._mode_timer = 0
        self.profiles.close()
        self.light.close()

    # ---- opening and filling
    def open_above(self, anchor, align="center", grab=True):
        self.profiles.error = ""
        self.sync()
        super().open_above(anchor, align, grab)
        self.profiles.refresh()
        self.light.refresh()

    def settings_command(self):
        import power
        cmd = self.part.cfg.get("settings") or ""
        return cmd if power.available(cmd) else None

    def open_settings(self):
        cmd = self.settings_command()
        Flyout.dismiss()
        if cmd:
            apps.spawn(cmd)

    def sync(self):
        info = self.part.info
        self.percent.set_text("%d%%" % info["percent"] if info else "")
        self.status.set_text(status_line(info))
        w_text = watts_line(info, battery.watts()) if info and info.get("state") in ("discharging", "charging") else ""
        self.watts.set_text(w_text)
        self.watts.set_visible(bool(w_text))
        self._sync_mode()
        self._sync_light()
        err = self.profiles.error
        self.note.set_text(err)
        self.note.set_visible(bool(err))
        self.link_box.set_visible(self.settings_command() is not None)
        self.refit()

    def _sync_mode(self):
        pr = self.profiles
        if not pr.usable():
            self.mode_box.set_visible(False)
            self._mode_shown = []
            return
        if self._mode_timer:                 # the user's choice is about to go out: leave the slider be
            self.mode_box.set_visible(True)
            return
        offered = list(pr.offered)
        self.mode_scale.handler_block(self._mode_sid)
        if offered != self._mode_shown:
            self._mode_shown = offered
            self.mode_scale.set_range(0, len(offered) - 1)
            self.mode_scale.clear_marks()
            for n in range(len(offered)):
                self.mode_scale.add_mark(n, Gtk.PositionType.BOTTOM, None)
            self.mode_low.set_text(LABELS[offered[0]])
            self.mode_high.set_text(LABELS[offered[-1]])
        idx = offered.index(pr.active) if pr.active in offered else \
            (offered.index("balanced") if "balanced" in offered else 0)
        self.mode_scale.set_value(idx)
        self.mode_scale.handler_unblock(self._mode_sid)
        self.mode_title.set_text("Power mode: " + LABELS[offered[idx]])
        self.mode_box.set_visible(True)

    def _sync_light(self):
        lt = self.light
        if lt.device is None or lt.level is None:
            self.light_box.set_visible(False)
            return
        if not lt._timer and lt._want is None:            # not while the user moves it
            self.light_scale.handler_block(self._light_sid)
            self.light_scale.set_value(lt.level)
            self.light_scale.handler_unblock(self._light_sid)
            self.light_number.set_text(str(lt.level))
        self.light_box.set_visible(True)

    # ---- what the sliders do
    def _mode_moved(self, scale):
        if not self._mode_shown:
            return
        idx = max(0, min(len(self._mode_shown) - 1, int(round(scale.get_value()))))
        self.mode_title.set_text("Power mode: " + LABELS[self._mode_shown[idx]])
        if self._mode_timer:
            GLib.source_remove(self._mode_timer)
        self._mode_timer = GLib.timeout_add(MODE_MS, self._mode_commit)

    def _mode_commit(self):
        self._mode_timer = 0
        if not self._mode_shown:
            return False
        idx = max(0, min(len(self._mode_shown) - 1, int(round(self.mode_scale.get_value()))))
        want = self._mode_shown[idx]
        if want != self.profiles.active:
            self.profiles.set(want)
        self.sync()
        return False

    def _light_moved(self, scale):
        v = int(round(scale.get_value()))
        self.light_number.set_text(str(v))
        self.light.set(v)

    def state(self):
        pr, lt = self.profiles, self.light
        return {"rect": screen_rect(self), "percent": self.percent.get_text(), "status": self.status.get_text(),
                "watts": self.watts.get_text() if self.watts.get_visible() else None,
                "mode": {"shown": self.mode_box.get_visible(), "daemon": pr.name, "offered": list(pr.offered),
                         "active": pr.active, "slider": list(self._mode_shown),
                         "value": int(round(self.mode_scale.get_value())) if self._mode_shown else None,
                         "title": self.mode_title.get_text() if self.mode_box.get_visible() else None,
                         "ends": [self.mode_low.get_text(), self.mode_high.get_text()] if self._mode_shown else [],
                         "rect": screen_rect(self.mode_scale), "last_set": pr.last_set, "real": pr.real},
                "brightness": {"shown": self.light_box.get_visible(), "device": lt.device, "level": lt.level,
                               "value": int(round(self.light_scale.get_value())), "sent": list(lt.sent),
                               "rect": screen_rect(self.light_scale), "real": lt.real},
                "note": self.note.get_text() if self.note.get_visible() else None,
                "link": screen_rect(self.link) if self.link_box.get_visible() else None}
