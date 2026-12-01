"""Solar clock, built into the taskbar: a small sky with the sun (or the moon, in its real phase)
on its arc, and the time left to the next sunrise / sunset. Click = details flyout.

This is the genmon script solar-clock's xfce/solarclock.py redone as a taskbar part:
same sun and moon maths (NOAA solar calculator, -0.833° horizon), same picture (the QPainter code translated call by call to cairo), same texts and sizes.
No separate process, no picture files, nothing polled from outside: one timer that wakes exactly
when the countdown's minute changes (once a minute, never a 10 s refresh; `refresh` is only the longest
wait, never below 60 s), and the picture is redrawn only when the sun or moon has moved a visible step.
The tooltip's time is worked out when the tooltip shows, so it needs no wake-up of its own.

Settings ("solarclock" in config.json): lat, lon (default null: approximated from the time zone,
see location()), refresh, sky_width, sky_height, pad_left, gap, pad_right (logical px).
"""
import io
import math
import os
import time
from datetime import datetime, timedelta, timezone

import cairo
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk   # noqa: E402

import look
from widgets import Cell, Flyout, Picture, screen_rect

RAD = math.pi / 180


# ---------------------------------------------------------------- sun / moon
def solar_params(jd):
    T = (jd - 2451545) / 36525
    L0 = (280.46646 + T * (36000.76983 + T * 0.0003032)) % 360
    M = 357.52911 + T * (35999.05029 - 0.0001537 * T)
    e = 0.016708634 - T * (0.000042037 + 0.0000001267 * T)
    C = (math.sin(M * RAD) * (1.914602 - T * (0.004817 + 0.000014 * T))
         + math.sin(2 * M * RAD) * (0.019993 - 0.000101 * T)
         + math.sin(3 * M * RAD) * 0.000289)
    om = 125.04 - 1934.136 * T
    lam = L0 + C - 0.00569 - 0.00478 * math.sin(om * RAD)
    eps = (23 + (26 + (21.448 - T * (46.815 + T * (0.00059 - T * 0.001813))) / 60) / 60
           + 0.00256 * math.cos(om * RAD))
    dec = math.asin(math.sin(eps * RAD) * math.sin(lam * RAD))
    y = math.tan(eps * RAD / 2) ** 2
    eot = 4 / RAD * (y * math.sin(2 * L0 * RAD) - 2 * e * math.sin(M * RAD)
                     + 4 * e * y * math.sin(M * RAD) * math.cos(2 * L0 * RAD)
                     - 0.5 * y * y * math.sin(4 * L0 * RAD) - 1.25 * e * e * math.sin(2 * M * RAD))
    return dec, eot


ZONE_TAB = "/usr/share/zoneinfo/zone1970.tab"
_ZONE = {}


def _zone_name():
    """The system time zone's name (TZ, /etc/timezone, or the /etc/localtime link), or None."""
    tz = os.environ.get("TZ", "").lstrip(":")
    if tz and "/" in tz and not tz.startswith("/"):
        return tz
    try:
        with open("/etc/timezone") as f:
            name = f.read().strip()
        if name:
            return name
    except OSError:
        pass
    try:
        link = os.readlink("/etc/localtime")
    except OSError:
        return None
    return link.split("zoneinfo/", 1)[1] if "zoneinfo/" in link else None


def _parse_coord(text, deg_digits):
    """'+4950' / '-0733' / '+495043' (ISO 6709 as in zone1970.tab) -> degrees."""
    sign = -1 if text[0] == "-" else 1
    d = text[1:]
    deg, rest = int(d[:deg_digits]), d[deg_digits:]
    mins = int(rest[:2])
    secs = int(rest[2:4]) if len(rest) >= 4 else 0
    return sign * (deg + mins / 60.0 + secs / 3600.0)


def zone_coords(name, tab=ZONE_TAB):
    """(lat, lon) of a time zone's own city from zone1970.tab, or None."""
    if not name:
        return None
    key = (name, tab)
    if key not in _ZONE:
        _ZONE[key] = None
        try:
            with open(tab, encoding="utf-8") as f:
                for line in f:
                    if line.startswith("#"):
                        continue
                    parts = line.rstrip("\n").split("\t")
                    if len(parts) >= 3 and parts[2] == name:
                        c = parts[1]
                        cut = max(c.rfind("+"), c.rfind("-"))
                        lat_t, lon_t = c[:cut], c[cut:]
                        _ZONE[key] = (_parse_coord(lat_t, 2), _parse_coord(lon_t, 3))
                        break
        except (OSError, ValueError, IndexError):
            _ZONE[key] = None
    return _ZONE[key]


def location(cfg):
    """(lat, lon, where it came from): the configured place, else the time zone's city, else
    the equator at the time zone's offset (15° per hour). Nothing personal is built in."""
    lat, lon = cfg.get("lat"), cfg.get("lon")
    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and not isinstance(lat, bool):
        return float(lat), float(lon), "settings"
    name = _zone_name()
    c = zone_coords(name)
    if c is not None:
        return c[0], c[1], "time zone %s" % name
    off = -time.altzone if time.daylight and time.localtime().tm_isdst else -time.timezone
    return 0.0, off / 240.0, "time zone offset"


def sun_event(utc0, rise, lat, lon):
    """utc0 = UTC midnight (epoch seconds) of the civil date; returns epoch seconds or None."""
    jd0 = utc0 / 86400 + 2440587.5
    mins = 720 - 4 * lon
    for _ in range(4):
        dec, eot = solar_params(jd0 + mins / 1440)
        cos_h = (math.cos(90.833 * RAD) / (math.cos(lat * RAD) * math.cos(dec))
                 - math.tan(lat * RAD) * math.tan(dec))
        if cos_h < -1 or cos_h > 1:
            return None
        ha = math.acos(cos_h) / RAD
        mins = 720 - 4 * (lon + (ha if rise else -ha)) - eot
    return utc0 + mins * 60


def sun_times(day, lat, lon):
    """day = local date; (rise, set) in epoch seconds, or None (polar day / night)."""
    utc0 = datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp()
    r, s = sun_event(utc0, True, lat, lon), sun_event(utc0, False, lat, lon)
    return (r, s) if r and s else None


class State:
    """Where the sun and moon are right now, and the next sunrise / sunset."""

    def __init__(self, lat, lon, now=None):
        self.now = now if now is not None else time.time()
        today = datetime.fromtimestamp(self.now).date()
        self.next_rise = self.next_set = None
        for k in range(-1, 3):
            t = sun_times(today + timedelta(days=k), lat, lon)
            if not t:
                continue
            if self.next_rise is None and t[0] > self.now:
                self.next_rise = t[0]
            if self.next_set is None and t[1] > self.now:
                self.next_set = t[1]
            if self.next_rise and self.next_set:
                break
        self.rise_next = bool(self.next_rise) and (not self.next_set or self.next_rise < self.next_set)
        t = sun_times(today, lat, lon)
        self.today_rise = self.today_set = None
        if not t:
            self.day, self.phase, self.twilight = False, 0.5, 0.0
        else:
            self.today_rise, self.today_set = t
            if t[0] <= self.now < t[1]:
                self.day, prev, nxt = True, t[0], t[1]
            else:
                self.day = False
                if self.now < t[0]:
                    y = sun_times(today - timedelta(days=1), lat, lon)
                    prev = y[1] if y else t[0] - 43200
                else:
                    prev = t[1]
                nxt = self.next_rise or t[0]
            self.phase = max(0.0, min(1.0, (self.now - prev) / (nxt - prev)))
            k = max(0.0, 1 - min(self.now - prev, nxt - self.now) / (45 * 60))
            self.twilight = k * k * (3 - 2 * k)
        d = (self.now / 86400 + 2440587.5 - 2451550.26) / 29.530588853
        self.moon_phase = d - math.floor(d)
        self.moon_lit = round((1 - math.cos(2 * math.pi * self.moon_phase)) * 50)

    @property
    def moon_name(self):
        f = self.moon_phase
        if f < 0.03 or f > 0.97:
            return "New moon"
        if f < 0.22:
            return "Waxing crescent"
        if f < 0.28:
            return "First quarter"
        if f < 0.47:
            return "Waxing gibbous"
        if f < 0.53:
            return "Full moon"
        if f < 0.72:
            return "Waning gibbous"
        if f < 0.78:
            return "Last quarter"
        return "Waning crescent"

    def until(self, t):
        if not t:
            return "--"
        mins = int((t - self.now) // 60)
        return "%d:%02d" % (mins // 60, mins % 60)

    def until_nice(self, t):
        if not t:
            return "--"
        mins = int((t - self.now) // 60)
        h, m = mins // 60, mins % 60
        return ("%dh %02dm" % (h, m)) if h > 0 else "%dm" % m

    def key(self):
        """Changes whenever the picture would look different."""
        return (self.day, round(self.phase * 120), round(self.twilight * 12), round(self.moon_phase * 60))


def hhmm(t):
    return datetime.fromtimestamp(t).strftime("%H:%M") if t else "--"


def span(sec):
    mins = round(sec / 60)
    return "%dh %02dm" % (mins // 60, mins % 60)


# ---------------------------------------------------------------- drawing
def _mix(a, b, t):
    return [a[i] + (b[i] - a[i]) * t for i in range(3)]


def _rgba(c, a=1.0):
    return c[0] / 255, c[1] / 255, c[2] / 255, max(0.0, min(1.0, a))


def _rounded(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def paint_sky(cr, w, h, day, phase, twilight, moon_phase, flat, radius=None, light=False):
    """flat = the small taskbar picture (transparent, arc + horizon line only);
    not flat = the framed sky of the details flyout (gradient sky, stars, ground).
    light = the flat picture for a light bar: dark path and horizon, sun and moon with a dark rim
    and no glow (the pale glows and white lines of the dark bar cannot be seen on light grey)."""
    ink = light and flat
    if w < 4 or h < 4:
        return
    if radius is None:
        radius = min(h * 0.26, 10)
    tw = max(0.0, min(1.0, twilight))
    night = 0 if day else 1
    hy = h * (0.84 if flat else 0.80)
    cr.save()
    if flat:
        cr.rectangle(0, 0, w, hy)
    else:
        _rounded(cr, 0, 0, w, h, radius)
    cr.clip()

    N = [[6, 10, 30], [14, 24, 62], [30, 44, 96]]
    D = [[28, 104, 204], [78, 158, 232], [156, 212, 247]]
    T = [[44, 38, 104], [196, 86, 124], [255, 176, 92]]
    B = D if day else N
    if not flat:
        g = cairo.LinearGradient(0, 0, 0, h)
        g.add_color_stop_rgba(0, *_rgba(_mix(B[0], T[0], tw)))
        g.add_color_stop_rgba(0.55, *_rgba(_mix(B[1], T[1], tw)))
        g.add_color_stop_rgba(1, *_rgba(_mix(B[2], T[2], tw)))
        cr.set_source(g)
        cr.rectangle(0, 0, w, h)
        cr.fill()
        sa = night * (1 - tw)
        if sa > 0.02:
            stars = [[0.08, 0.30, 1.0], [0.20, 0.14, 0.7], [0.33, 0.40, 0.6], [0.46, 0.16, 1.0],
                     [0.60, 0.34, 0.7], [0.72, 0.12, 0.9], [0.84, 0.36, 0.6], [0.93, 0.18, 1.0],
                     [0.14, 0.52, 0.5], [0.54, 0.54, 0.5], [0.78, 0.56, 0.5]]
            sr = max(0.45, h * 0.016)
            for sx, sy, sb in stars:
                cr.set_source_rgba(1, 1, 1, sa * sb * 0.75)
                cr.arc(sx * w, sy * h, sr * (0.7 + 0.5 * sb), 0, 2 * math.pi)
                cr.fill()

    cx = w / 2
    br = max(3, h * (0.14 if flat else 0.155))
    sun_glow = br * (2.3 if flat else 3.4)
    moon_glow = br * (2.0 if flat else 2.8)
    rx = (w / 2 - sun_glow - 1) if flat else (w / 2 - h * 0.34)
    ry = (hy - sun_glow - 1) if flat else (hy - h * 0.27)
    ph = max(0.0, min(1.0, phase))

    def px(t):
        return cx - rx * math.cos(math.pi * t)

    def py(t):
        return hy - ry * math.sin(math.pi * t)

    lw = max(1.0, h / 24)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    # the part of the arc still to go: dotted
    dot = min(lw, 2.0)
    cr.set_source_rgba(*((0, 0, 0, 0.78) if ink else (1, 1, 1, 0.34)))
    cr.set_line_width(dot)
    cr.set_dash([0.1 * dot, 3.2 * dot])
    for k in range(33):
        t1 = ph + (1 - ph) * k / 32
        (cr.move_to if k == 0 else cr.line_to)(px(t1), py(t1))
    cr.stroke()
    cr.set_dash([])
    # already travelled: solid, fading in from the horizon
    if ph > 0.01:
        trail = [255, 226, 140] if day else [196, 210, 255]
        if ink:
            trail = [128, 64, 0] if day else [38, 52, 110]
        tg = cairo.LinearGradient(px(0), 0, px(ph), 0)
        tg.add_color_stop_rgba(0, *_rgba(trail, 0.35 if ink else 0.05))
        tg.add_color_stop_rgba(1, *_rgba(trail, 1.0 if ink else 0.9))
        cr.set_source(tg)
        cr.set_line_width(lw)
        for m in range(33):
            t2 = ph * m / 32
            (cr.move_to if m == 0 else cr.line_to)(px(t2), py(t2))
        cr.stroke()

    x, y = px(ph), py(ph)
    rim = max(1.0, br * 0.3)
    if day and ink:
        sg = cairo.RadialGradient(x - br * 0.25, y - br * 0.25, 0, x, y, br)
        sg.add_color_stop_rgba(0, *_rgba(_mix([255, 228, 110], [255, 200, 110], tw)))
        sg.add_color_stop_rgba(1, *_rgba(_mix([245, 160, 20], [240, 120, 40], tw)))
        cr.set_source(sg)
        cr.arc(x, y, br, 0, 2 * math.pi)
        cr.fill()
        cr.set_source_rgba(*_rgba([118, 58, 0]))
        cr.set_line_width(rim)
        cr.arc(x, y, br - rim / 2, 0, 2 * math.pi)
        cr.stroke()
    elif day:
        sun_edge = _mix([255, 196, 50], [255, 132, 56], tw)
        sun_core = _mix([255, 250, 214], [255, 226, 160], tw)
        gl = cairo.RadialGradient(x, y, br * 0.6, x, y, sun_glow)
        gl.add_color_stop_rgba(0, *_rgba(_mix([255, 236, 150], [255, 170, 90], tw), 0.75))
        gl.add_color_stop_rgba(0.45, *_rgba(_mix([255, 226, 130], [255, 150, 80], tw), 0.22))
        gl.add_color_stop_rgba(1, *_rgba(sun_edge, 0))
        cr.set_source(gl)
        cr.arc(x, y, sun_glow, 0, 2 * math.pi)
        cr.fill()
        sg = cairo.RadialGradient(x - br * 0.25, y - br * 0.25, 0, x, y, br)
        sg.add_color_stop_rgba(0, *_rgba(sun_core))
        sg.add_color_stop_rgba(1, *_rgba(sun_edge))
        cr.set_source(sg)
        cr.arc(x, y, br, 0, 2 * math.pi)
        cr.fill()
    else:
        if ink:                                   # the dark side of the moon, solid
            cr.set_source_rgba(*_rgba([38, 50, 98]))
        else:
            gl = cairo.RadialGradient(x, y, br * 0.6, x, y, moon_glow)
            gl.add_color_stop_rgba(0, 190 / 255, 208 / 255, 1, 0.42)
            gl.add_color_stop_rgba(1, 190 / 255, 208 / 255, 1, 0)
            cr.set_source(gl)
            cr.arc(x, y, moon_glow, 0, 2 * math.pi)
            cr.fill()
            cr.set_source_rgba(150 / 255, 168 / 255, 214 / 255, 0.34)
        cr.arc(x, y, br, 0, 2 * math.pi)
        cr.fill()
        f = moon_phase - math.floor(moon_phase)
        s = 1 if f < 0.5 else -1
        q = min(math.cos(2 * math.pi * f), 0.55)
        for n in range(25):                       # the lit limb …
            a = -math.pi / 2 + math.pi * n / 24
            (cr.move_to if n == 0 else cr.line_to)(x + s * br * math.cos(a), y + br * math.sin(a))
        for n in range(25):                       # … back along the terminator
            a = math.pi / 2 - math.pi * n / 24
            cr.line_to(x + s * br * q * math.cos(a), y + br * math.sin(a))
        cr.close_path()
        cr.set_source_rgba(0xf4 / 255, 0xf7 / 255, 1, 1)
        cr.fill()
        if ink:                                   # a rim, so a nearly full moon is not a white disc on light grey
            cr.set_source_rgba(*_rgba([38, 50, 98]))
            cr.set_line_width(rim)
            cr.arc(x, y, br - rim / 2, 0, 2 * math.pi)
            cr.stroke()

    if not flat:
        G = _mix([26, 74, 62] if day else [4, 7, 20], [34, 22, 48], tw)
        gg = cairo.LinearGradient(0, hy - h * 0.06, 0, h)
        gg.add_color_stop_rgba(0, *_rgba(_mix(G, [255, 255, 255], 0.10)))
        gg.add_color_stop_rgba(1, *_rgba(_mix(G, [0, 0, 0], 0.35)))

        def quad_to(x0, y0, qx, qy, x1, y1):      # cairo only has cubic curves
            cr.curve_to(x0 + 2 / 3 * (qx - x0), y0 + 2 / 3 * (qy - y0),
                        x1 + 2 / 3 * (qx - x1), y1 + 2 / 3 * (qy - y1), x1, y1)
        cr.move_to(0, hy + h * 0.02)
        quad_to(0, hy + h * 0.02, w * 0.22, hy - h * 0.07, w * 0.48, hy + h * 0.02)
        quad_to(w * 0.48, hy + h * 0.02, w * 0.76, hy + h * 0.10, w, hy - h * 0.04)
        cr.line_to(w, h)
        cr.line_to(0, h)
        cr.close_path()
        cr.set_source(gg)
        cr.fill()
    cr.restore()

    if flat:                                      # horizon: one sharp pixel row, fading at the ends
        hg = cairo.LinearGradient(0, 0, w, 0)
        v, a = (0, 0.72) if ink else (1, 128 / 255)
        hg.add_color_stop_rgba(0, v, v, v, 0)
        hg.add_color_stop_rgba(0.2, v, v, v, a)
        hg.add_color_stop_rgba(0.8, v, v, v, a)
        hg.add_color_stop_rgba(1, v, v, v, 0)
        cr.set_source(hg)
        cr.rectangle(0, round(hy), w, 1)
        cr.fill()
    else:
        cr.set_source_rgba(1, 1, 1, 36 / 255)
        cr.set_line_width(1)
        _rounded(cr, 0.5, 0.5, w - 1, h - 1, radius)
        cr.stroke()


def sky_png(w, h, st, flat, radius=None, zoom=1, light=False):
    """The sky as PNG bytes. The drawing is laid out for w x h and rendered `zoom` times that
    size (the flyout's sky is laid out in logical px and rendered at the screen scale)."""
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w * zoom, h * zoom)
    cr = cairo.Context(surface)
    cr.scale(zoom, zoom)
    paint_sky(cr, w, h, st.day, st.phase, st.twilight, st.moon_phase, flat, radius, light)
    buf = io.BytesIO()
    surface.write_to_png(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- the taskbar part
class SolarClock(Cell):
    def __init__(self, bar, name, cfg):
        super().__init__("item", "solarclock")
        self.bar, self.cfg = bar, cfg
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.sky = Picture(cfg["sky_width"], cfg["sky_height"])
        self.sky.set_margin_start(cfg["pad_left"])
        box.pack_start(self.sky, False, False, 0)
        self.label = Gtk.Label()
        self.label.set_margin_start(cfg["gap"])
        self.label.set_margin_end(cfg["pad_right"])
        box.pack_start(self.label, False, False, 0)
        self.add(box)
        self.st = None
        self._key = None
        self.flyout = None
        self._timer = 0
        self.waits = []                            # the last few timer waits in ms (--status, tests)
        self.set_has_tooltip(True)                 # the tooltip is made when it shows (query-tooltip)
        self.connect("query-tooltip", self._query_tooltip)
        self.connect("destroy", self._destroyed)
        self.connect("realize", lambda *_: self.update(force=True))
        self.update()
        self._schedule()

    def _destroyed(self, *_a):
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        if self.flyout is not None:
            self.flyout.destroy()

    def now_state(self):
        lat, lon, _src = location(self.cfg)
        return State(lat, lon)

    def _tick(self):
        self._timer = 0
        self.update()
        self._schedule()
        return False

    def next_wait(self, now=None):
        """ms until the countdown text changes (its minutes, or the sun event passing), at most `refresh`
        seconds, never below a minute for that cap; +40 ms so the new minute has begun."""
        st = self.st
        now = time.time() if now is None else now
        cap = max(60.0, float(self.cfg.get("refresh") or 60))
        nxt = (st.next_rise if st.rise_next else st.next_set) if st is not None else None
        if not nxt:
            return int(cap * 1000)
        left = (nxt - now) % 60.0                  # until the shown minutes step down
        if left < 0.05:
            left += 60.0
        return int(min(left, cap) * 1000) + 40

    def _schedule(self):
        if self._timer:
            GLib.source_remove(self._timer)
        ms = self.next_wait()
        self.waits = (self.waits + [ms])[-5:]
        self._timer = GLib.timeout_add(ms, self._tick)

    def tooltip_text(self):
        st = self.st
        local = datetime.fromtimestamp(time.time())
        return "%s  ·  %s\nSunrise %s (in %s)\nSunset %s (in %s)\nMoon: %s, %d%% lit" % (
            local.strftime("%H:%M"), local.strftime("%A, %d.%m.%Y"),
            hhmm(st.next_rise), st.until(st.next_rise), hhmm(st.next_set), st.until(st.next_set),
            st.moon_name, st.moon_lit)

    def _query_tooltip(self, _w, _x, _y, _kb, tooltip):
        self.st = self.now_state()                 # fresh numbers for "in 2:41"
        tooltip.set_text(self.tooltip_text())
        return True

    def run(self):                                 # `nfua-taskbar --refresh solarclock`
        self.update(force=True)

    def update(self, force=False):
        st = self.st = self.now_state()
        nxt = st.next_rise if st.rise_next else st.next_set
        text = st.until_nice(nxt)
        if self.label.get_text() != text:          # (an unchanged text costs no new layout)
            self.label.set_text(text)
        scale = self.get_scale_factor()
        key = (st.key(), scale, look.is_light())
        if force or key != self._key:
            self._key = key
            w, h = self.cfg["sky_width"], self.cfg["sky_height"]
            self.sky.set_png(sky_png(w * scale, h * scale, st, True, light=look.is_light()))

    def state(self):
        st = self.st
        return {"text": self.label.get_text(), "tooltip": self.tooltip_text(), "waits_ms": list(self.waits), "day": st.day,
                "location": location(self.cfg)[2],
                "phase": round(st.phase, 4), "moon": st.moon_name, "sky": screen_rect(self.sky),
                "flyout": bool(self.flyout is not None and self.flyout.get_visible())}

    def clicked(self, event):
        if event.button == 3:                      # switch to the system clock, Google Calendar…
            import cal
            self.bar.context_menu(self, event, cal.clock_items(self.bar))
            return
        if event.button != 1:
            return
        if self.flyout is not None and self.flyout.get_visible():
            self.flyout.close()
            return
        if self.flyout is None:
            self.flyout = SolarFlyout(self)
        self.flyout.refresh()
        self.flyout.open_above(self)


class SolarFlyout(Flyout):
    """Details: the framed sky, the time and date, sunrise / sunset / daylight / moon."""
    SKY_W, SKY_H = 312, 140

    def __init__(self, clock):
        super().__init__(clock, "solar-flyout")
        self.clock = clock
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.sky = Picture(self.SKY_W, self.SKY_H)
        box.pack_start(self.sky, False, False, 0)
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.time = Gtk.Label(xalign=0)
        self.time.get_style_context().add_class("time")
        self.date = Gtk.Label(xalign=1, valign=Gtk.Align.END)
        self.date.get_style_context().add_class("dim")
        top.pack_start(self.time, False, False, 0)
        top.pack_end(self.date, False, False, 0)
        box.pack_start(top, False, False, 0)
        sep = Gtk.Box()
        sep.get_style_context().add_class("line")
        sep.set_size_request(-1, 1)
        box.pack_start(sep, False, False, 0)
        grid = Gtk.Grid(column_spacing=14, row_spacing=5)
        self.cells = []
        for r, name in enumerate(("Sunrise", "Sunset", "Daylight", "Moon")):
            a, b, c = Gtk.Label(label=name, xalign=0), Gtk.Label(xalign=0), Gtk.Label(xalign=1, hexpand=True)
            a.get_style_context().add_class("dim")
            b.get_style_context().add_class("bold")
            c.get_style_context().add_class("dim")
            grid.attach(a, 0, r, 1, 1)
            grid.attach(b, 1, r, 1, 1)
            grid.attach(c, 2, r, 1, 1)
            self.cells.append((b, c))
        box.pack_start(grid, False, False, 0)
        self.add(box)
        self._timer = 0
        self._key = None
        self.connect("show", self._shown)
        self.connect("hide", self._hidden)
        self.connect("destroy", self._hidden)

    def _shown(self, *_a):
        if not self._timer:
            self._timer = GLib.timeout_add(5000, self._tick)

    def _hidden(self, *_a):
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    def _tick(self):
        self.refresh()
        return True

    def refresh(self):
        st = self.clock.now_state()
        scale = self.clock.get_scale_factor()
        if (st.key(), scale) != self._key:
            self._key = (st.key(), scale)
            self.sky.set_png(sky_png(self.SKY_W, self.SKY_H, st, False, radius=8, zoom=scale))
        local = datetime.fromtimestamp(st.now)
        self.time.set_text(local.strftime("%H:%M"))
        self.date.set_text(local.strftime("%A, %d.%m.%Y"))
        vals = [(hhmm(st.next_rise), "in " + st.until_nice(st.next_rise)),
                (hhmm(st.next_set), "in " + st.until_nice(st.next_set)),
                (span(st.today_set - st.today_rise) if st.today_rise else "--", "today"),
                (st.moon_name, "%d%% lit" % st.moon_lit)]
        for (b, c), (vb, vc) in zip(self.cells, vals):
            b.set_text(vb)
            c.set_text(vc)
