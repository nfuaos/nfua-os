"""The battery part: a battery icon (charge + state) in the notification area of a laptop's bar.

  read()      what the kernel says (/sys/class/power_supply): level, state, time left, health, or None
  present()   True when this machine has a battery (a desktop has none: the part stays out)
  describe()  the tooltip text ("73 % · 2 h 10 min left", "Charging · 40 min until full")
  Battery     the bar part (the icon of batteryicon.py; the percent as text only with battery.show_percent)

No D-Bus and no polling on a desktop: the part is only built when `present()` says so. On a laptop
it reads the same few files again every `poll` seconds (default 30). The folder can be pointed
elsewhere for tests with NFUA_TASKBAR_POWER_SUPPLY.

Untrustworthy controllers: some laptops' embedded controller reports a cycle count of 0 together with a
full capacity exactly equal to the design capacity (energy_full == energy_full_design, or the charge_* pair)
and a charging current that jumps around. On such a battery the charging time is not computed (no "until
full" time), health is unknown (None), and the percentage still shows. The same rule is in the Settings
app's battery page.

The part is a battery icon drawn in code (batteryicon.py: 11 fill steps, a bolt while charging, amber fill
at <= 20 % and red at <= 10 % on battery, white on the dark bar and black on the light one, every edge on a
whole screen pixel at any scale). It is drawn again only when what it shows changes (fill step, charging,
warning, look, size), never on a timer of its own: the same reading every `poll` seconds drives it. The exact
percent and the time stay in the tooltip and the flyout; `battery.show_percent` (default off) adds the
percent as text next to the icon. A click opens the battery flyout (batflyout.py: charge and time, power
mode, brightness, Battery settings); right click = the bar's menu.
"""
import os

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib   # noqa: E402

from widgets import Cell   # noqa: E402

SYSFS = "/sys/class/power_supply"
LOW, CRITICAL = 20, 10          # % at which the part gets the css classes "low" / "critical" (= batteryicon.LOW / CRITICAL)


def _root(root=None):
    return root or os.environ.get("NFUA_TASKBAR_POWER_SUPPLY") or SYSFS


def _text(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return None


def _num(path):
    t = _text(path)
    try:
        return float(t) if t is not None else None
    except ValueError:
        return None


def batteries(root=None):
    """Folders of the real batteries (type Battery, not a device's own cell such as a mouse)."""
    base = _root(root)
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    out = []
    for n in names:
        d = os.path.join(base, n)
        if _text(os.path.join(d, "type")) == "Battery" and _text(os.path.join(d, "scope")) != "Device":
            if _text(os.path.join(d, "present")) != "0":
                out.append(d)
    return out


def present(root=None):
    return bool(batteries(root))


def unreliable(d):
    """True when the battery folder `d` looks made up by the controller: cycle_count reads 0 and the full
    capacity equals the design capacity exactly (energy_* or charge_* pair). A missing cycle_count file is
    not taken as 0."""
    cycles = _num(os.path.join(d, "cycle_count"))
    if cycles is None or cycles != 0:
        return False
    for unit in ("energy", "charge"):
        full, design = _num(os.path.join(d, unit + "_full")), _num(os.path.join(d, unit + "_full_design"))
        if full and design and full == design:
            return True
    return False


def _health(bats):
    """Full capacity as a % of the design capacity for all batteries together, or None (unknown): a
    battery without design numbers, or one whose controller makes the numbers up (unreliable())."""
    full = design = 0.0
    for d in bats:
        if unreliable(d):
            return None
        for unit in ("energy", "charge"):
            f, g = _num(os.path.join(d, unit + "_full")), _num(os.path.join(d, unit + "_full_design"))
            if f and g:
                full, design = full + f, design + g
                break
        else:
            return None
    return int(round(100 * full / design)) if design > 0 else None


def mains_online(root=None):
    """True if any Mains power_supply reports online == 1, False if Mains exist and all report 0, else None."""
    base = _root(root)
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return None
    seen = False
    for n in names:
        d = os.path.join(base, n)
        if _text(os.path.join(d, "type")) == "Mains":
            val = _text(os.path.join(d, "online"))
            if val is not None:
                seen = True
                if val == "1":
                    return True
    return False if seen else None


def read(root=None):
    """{"percent": int, "state": "charging" | "discharging" | "full" | "idle", "minutes": int or None,
    "plugged": bool, "health": % of design or None (unknown), "reliable": bool} for all batteries
    together; None without a battery. "reliable" is False when any battery's controller makes its numbers
    up (unreliable()): then there is no charging time and the health is None."""
    bats = batteries(root)
    if not bats:
        return None
    now = full = rate = 0.0
    have = True
    states = set()
    for d in bats:
        for unit, rate_name in (("energy", "power_now"), ("charge", "current_now")):
            n, f = _num(os.path.join(d, unit + "_now")), _num(os.path.join(d, unit + "_full"))
            if n is not None and f:
                now, full = now + n, full + f
                rate += abs(_num(os.path.join(d, rate_name)) or 0.0)
                break
        else:
            have = False
        states.add((_text(os.path.join(d, "status")) or "").lower())
    if have and full > 0:
        pct = round(100 * now / full)
    else:
        caps = [_num(os.path.join(d, "capacity")) for d in bats]
        caps = [c for c in caps if c is not None]
        if not caps:
            return None
        pct = round(sum(caps) / len(caps))
    pct = max(0, min(100, int(pct)))
    if "charging" in states:
        state = "charging"
    elif "discharging" in states:
        state = "discharging"
    elif "full" in states or pct >= 100:
        state = "full"
    else:
        state = "idle"            # "Not charging": plugged in, held below full (charge limit)
    mains = mains_online(root)
    if mains is True:
        plugged = True
    elif mains is False and state != "charging":
        plugged = False
    else:
        plugged = state != "discharging"
    reliable = not any(unreliable(d) for d in bats)
    minutes = None
    if have and rate > 0:
        if state == "discharging":
            minutes = int(round(60 * now / rate))
        elif state == "charging" and reliable:
            minutes = int(round(60 * max(0.0, full - now) / rate))
    return {"percent": pct, "state": state, "minutes": minutes, "plugged": plugged,
            "health": _health(bats), "reliable": reliable}


def watts(root=None):
    """Live battery power in watts from sysfs (`power_now` / 1e6, else `abs(current_now) *
    voltage_now / 1e12`), or None when unavailable. Read on demand (never during idle polling)."""
    bats = batteries(root)
    if not bats:
        return None
    total = 0.0
    have = False
    for d in bats:
        p = _num(os.path.join(d, "power_now"))
        if p is not None:
            total += abs(p) / 1e6
            have = True
            continue
        c = _num(os.path.join(d, "current_now"))
        v = _num(os.path.join(d, "voltage_now"))
        if c is not None and v is not None and v > 0:
            total += abs(c) * v / 1e12
            have = True
    return total if have else None


def _span(minutes):
    h, m = divmod(int(minutes), 60)
    if h and m:
        return "%d h %d min" % (h, m)
    return "%d h" % h if h else "%d min" % m


def describe(info):
    if not info:
        return "No battery"
    pct, state, mins = info["percent"], info["state"], info["minutes"]
    if state == "discharging":
        return "%d %% · %s left" % (pct, _span(mins)) if mins else "%d %% · on battery" % pct
    if state == "charging":
        return "%d %% · charging, %s until full" % (pct, _span(mins)) if mins else "%d %% · charging" % pct
    if state == "full":
        return "%d %% · fully charged" % pct
    return "%d %% · plugged in, not charging" % pct


def _warn_colour(ctx, name):
    """A colour the style sheets name (battery_low / battery_critical: the old text indicator's colours, dark
    and light sets) as (r, g, b) 0..255, None when no sheet names it."""
    ok, c = ctx.lookup_color(name)
    if not ok:
        return None
    return tuple(int(round(v * 255)) for v in (c.red, c.green, c.blue))


class Battery(Cell):
    """The bar part. Click = the battery flyout (batflyout.py), right click = the bar's menu."""

    def __init__(self, bar, name, cfg):
        super().__init__("item", "battery")
        self.bar, self.cfg = bar, cfg
        from gi.repository import Gtk
        from items import _pad
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=int(cfg.get("gap", 4)))
        _pad(box, cfg.get("padding_left", 6), cfg.get("padding_right", 6))
        self.image = Gtk.Image()
        size = int(cfg.get("icon_size", 24))
        self.image.set_size_request(size, size)
        box.pack_start(self.image, False, False, 0)
        self.label = Gtk.Label()
        self.label.set_no_show_all(True)
        box.pack_start(self.label, False, False, 0)
        self.add(box)
        self.info = None
        self.flyout = None             # built on the first click
        self.draws = 0                 # pictures made (tests: no picture for a reading that changes nothing seen)
        self._drawn = None
        self._timer = 0
        self._bright_busy = False
        self._bright_pending = None
        self._bright_cancel = Gio.Cancellable()
        self.last_brightness_step = None
        self._upower_conn = None
        self._upower_sub = 0
        self._upower_subs = []
        self._upower_paths = set()
        self._upower_plugged = None
        self._upower_charging = None
        self.connect("destroy", self._destroyed)
        self.image.connect("realize", lambda *_: self._draw())
        self.image.connect("notify::scale-factor", lambda *_: self._draw())
        self._subscribe_upower()
        self.update()
        self._timer = GLib.timeout_add_seconds(max(5, int(cfg.get("poll", 30))), self._tick)

    def _subscribe_upower(self):
        addr = os.environ.get("NFUA_TASKBAR_UPOWER_BUS")
        if not addr and os.environ.get("NFUA_TASKBAR_POWER_SUPPLY"):
            return
        try:
            if addr:
                conn = Gio.DBusConnection.new_for_address_sync(
                    addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
                    | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
            else:
                conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error:
            return
        self._upower_conn = conn
        self._subscribe_upower_path("/org/freedesktop/UPower", "org.freedesktop.UPower")
        self._subscribe_upower_path("/org/freedesktop/UPower/devices/DisplayDevice", "org.freedesktop.UPower.Device")
        self._subscribe_upower_path("/org/freedesktop/UPower/devices/line_power_AC", "org.freedesktop.UPower.Device")
        try:
            ps = _root()
            for name in os.listdir(ps):
                if _text(os.path.join(ps, name, "type")) == "Mains":
                    self._subscribe_upower_path("/org/freedesktop/UPower/devices/line_power_" + name,
                                                "org.freedesktop.UPower.Device")
        except OSError:
            pass
        conn.call("org.freedesktop.UPower", "/org/freedesktop/UPower", "org.freedesktop.UPower", "EnumerateDevices",
                  None, GLib.VariantType("(ao)"), Gio.DBusCallFlags.NONE, 1000,
                  self._bright_cancel, self._on_upower_enum)
        conn.call("org.freedesktop.UPower", "/org/freedesktop/UPower", "org.freedesktop.DBus.Properties", "Get",
                  GLib.Variant("(ss)", ("org.freedesktop.UPower", "OnBattery")), GLib.VariantType("(v)"),
                  Gio.DBusCallFlags.NONE, 1000, self._bright_cancel, self._on_upower_init)

    def _subscribe_upower_path(self, path, iface):
        conn = self._upower_conn
        key = (path, iface)
        if conn is None or key in self._upower_paths:
            return
        self._upower_paths.add(key)
        sid = conn.signal_subscribe(
            "org.freedesktop.UPower", "org.freedesktop.DBus.Properties", "PropertiesChanged",
            path, iface, Gio.DBusSignalFlags.NONE, self._on_upower_changed)
        if sid:
            self._upower_subs.append(sid)
            if not self._upower_sub:
                self._upower_sub = sid

    def _on_upower_enum(self, conn, res):
        try:
            paths = conn.call_finish(res).unpack()[0]
        except GLib.Error:
            return
        for path in paths:
            if isinstance(path, str) and path.startswith("/org/freedesktop/UPower/devices/line_power_"):
                self._subscribe_upower_path(path, "org.freedesktop.UPower.Device")

    def _on_upower_init(self, conn, res):
        try:
            v = conn.call_finish(res).unpack()[0]
            if self._upower_plugged is None:
                self._upower_plugged = not bool(v)
                self.update()
        except GLib.Error:
            pass

    @staticmethod
    def _upower_relevant_path(path):
        """True only for the system DisplayDevice, system battery_*, or line_power_* (never peripherals)."""
        if not isinstance(path, str):
            return False
        return (path == "/org/freedesktop/UPower/devices/DisplayDevice"
                or path.startswith(("/org/freedesktop/UPower/devices/battery_",
                                    "/org/freedesktop/UPower/devices/line_power_")))

    def _on_upower_changed(self, _conn, _sender, _path, _iface, _member, params):
        try:
            iface, changed, _invalidated = params.unpack()
        except Exception:
            return
        if iface == "org.freedesktop.UPower" and _path == "/org/freedesktop/UPower":
            if "OnBattery" not in changed:
                return
            self._upower_plugged = not bool(changed["OnBattery"])
        elif iface == "org.freedesktop.UPower.Device" and self._upower_relevant_path(_path):
            if not any(k in changed for k in ("Online", "State", "Percentage", "IsPresent")):
                return
            if "Online" in changed:
                self._upower_plugged = bool(changed["Online"])
            if "State" in changed:
                st = int(changed["State"])
                if st == 1:
                    self._upower_plugged = True
                    self._upower_charging = True
                elif st in (4, 5):
                    self._upower_plugged = True
                    self._upower_charging = False
                elif st in (2, 6):
                    self._upower_plugged = False
                    self._upower_charging = False
                elif st in (0, 3):
                    self._upower_charging = False
        else:
            return
        self.update()

    def _destroyed(self, *_a):
        self._bright_cancel.cancel()
        if self._upower_conn is not None:
            for sid in self._upower_subs:
                self._upower_conn.signal_unsubscribe(sid)
        self._upower_subs.clear()
        self._upower_paths.clear()
        self._upower_sub = 0
        self._upower_conn = None
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        if self.flyout is not None:
            self.flyout.destroy()
            self.flyout = None

    def _tick(self):
        self.update()
        return True

    def look(self):
        """What the icon shows, as the key it is drawn for: (px, fill step, charging, warning, light,
        low colour, critical colour, scale, plugged); None before the image is on a screen."""
        import batteryicon
        import look
        import widgets
        info = self.info
        size = int(self.cfg.get("icon_size", 24))
        px = size * max(1, self.image.get_scale_factor())
        ctx = self.get_style_context()
        charging = bool(info) and info["state"] == "charging"
        plugged = bool(info) and bool(info.get("plugged", info["state"] != "discharging"))
        return (px, batteryicon.step(info["percent"]) if info else 0, charging,
                batteryicon.warning(info), look.is_light(),
                _warn_colour(ctx, "battery_low"), _warn_colour(ctx, "battery_critical"),
                widgets.glyph_scale(self.bar), plugged)

    def _draw(self):
        if not self.image.get_realized() or self.info is None:
            return
        key = self.look()
        if key == self._drawn:
            return
        import batteryicon
        from gi.repository import GdkPixbuf
        from widgets import set_icon
        px, level, charging, warn, light, low, critical, scale, plugged = key
        loader = GdkPixbuf.PixbufLoader.new_with_type("png")
        loader.write(batteryicon.render(px, level, charging, warn, light, low, critical, scale=scale, plugged=plugged))
        loader.close()
        set_icon(self.image, loader.get_pixbuf(), int(self.cfg.get("icon_size", 24)))
        self._drawn = key
        self.draws += 1

    def update(self):
        info = read()
        if info is not None and self._upower_plugged is not None:
            if self._upower_plugged:
                info["plugged"] = True
                if self._upower_charging is True and info["state"] != "charging":
                    info["state"] = "charging"
            else:
                info["plugged"] = False
                if info["state"] == "charging":
                    info["state"] = "discharging"
        self.info = info
        show = bool(self.cfg.get("show_percent", False)) and bool(info)
        self.label.set_text("%d%%" % info["percent"] if info else "")
        self.label.set_visible(show)
        self.set_tooltip_text(describe(info))
        pct = info["percent"] if info else 100
        self.set_class("charging", bool(info) and info["state"] == "charging")
        self.set_class("critical", bool(info) and info["state"] == "discharging" and pct <= CRITICAL)
        self.set_class("low", bool(info) and info["state"] == "discharging" and CRITICAL < pct <= LOW)
        self._draw()
        if self.flyout is not None and self.flyout.get_visible():
            self.flyout.sync()

    def state(self):
        key = self._drawn
        return {"info": self.info, "label": self.label.get_text() if self.label.get_visible() else "",
                "tooltip": self.get_tooltip_text(),
                "classes": [c for c in ("charging", "low", "critical") if self.has_class(c)],
                "icon": None if key is None else {"px": key[0], "step": key[1], "charging": key[2], "warning": key[3],
                                                  "light": key[4], "plugged": key[8]},
                "draws": self.draws,
                "brightness_step": self.last_brightness_step,
                "flyout": self.flyout.state() if self.flyout is not None and self.flyout.get_visible() else None}

    def _step_brightness(self, op):
        from batflyout import _automation_session, osd_command
        cmd = osd_command(self.cfg)
        if not cmd:
            return
        self.last_brightness_step = op
        if not os.environ.get("NFUA_TASKBAR_OSD") and _automation_session():
            return
        if self._bright_busy:
            self._bright_pending = op
            return
        self._bright_busy = True
        try:
            proc = Gio.Subprocess.new([cmd, "brightness", op], Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            self._bright_busy = False
            return

        def done(_p, res):
            try:
                proc.wait_finish(res)
            except GLib.Error:
                pass
            self._bright_busy = False
            nxt, self._bright_pending = self._bright_pending, None
            if nxt is not None and not self._bright_cancel.is_cancelled():
                self._step_brightness(nxt)

        proc.wait_async(self._bright_cancel, done)

    def scrolled(self, direction, _event):
        from gi.repository import Gdk
        from batflyout import panel_present
        if direction == Gdk.ScrollDirection.UP:
            op = "up"
        elif direction == Gdk.ScrollDirection.DOWN:
            op = "down"
        else:
            return
        if not panel_present():
            return
        self._step_brightness(op)

    def clicked(self, event):
        if event.button == 1:
            if self.flyout is not None and self.flyout.get_visible():
                self.flyout.close()
                return
            if self.flyout is None:
                from batflyout import BatteryFlyout
                self.flyout = BatteryFlyout(self)
            self.update()
            self.flyout.open_above(self, "right")
        elif event.button == 3:
            self.bar.context_menu(self, event)
