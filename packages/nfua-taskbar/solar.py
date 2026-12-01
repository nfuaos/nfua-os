"""Solar clock, built into the taskbar: a compact solar horizon arc with the sun (or the moon,
in its real phase) and a 2-line countdown to the next sunrise / sunset. Click = dark-atmospheric
details flyout.

No separate process, no picture files, nothing polled from outside: one timer that wakes exactly
when the countdown's minute changes (once a minute, never a 10 s refresh; `refresh` is only the
longest wait, never below 60 s), and the picture is redrawn only when the sun or moon has moved
a visible step. The tooltip's time is worked out when the tooltip shows, so it needs no wake-up of
its own.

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
import widgets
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
        utc0 = datetime(today.year, today.month, today.day, tzinfo=timezone.utc).timestamp()
        jd = self.now / 86400 + 2440587.5
        dec, eot = solar_params(jd)
        noon_jd = utc0 / 86400 + 2440587.5 + (720 - 4 * lon) / 1440
        _, noon_eot = solar_params(noon_jd)
        self.solar_noon = utc0 + (720 - 4 * lon - noon_eot) * 60
        tst_min = ((self.now - utc0) / 60.0 + eot + 4 * lon) % 1440
        ha_deg = tst_min / 4.0 - 180.0
        sin_alt = (math.sin(lat * RAD) * math.sin(dec)
                   + math.cos(lat * RAD) * math.cos(dec) * math.cos(ha_deg * RAD))
        self.elevation = math.asin(max(-1.0, min(1.0, sin_alt))) / RAD

        t = sun_times(today, lat, lon)
        self.today_rise = self.today_set = None
        self.arc_start = self.arc_end = None
        self.arc_start_label = self.arc_end_label = ""
        if not t:
            self.day = self.elevation >= -0.833
            self.phase, self.twilight = 0.5, 0.0
        else:
            self.today_rise, self.today_set = t
            if t[0] < t[1] and t[0] <= self.now < t[1]:
                self.day, prev, nxt = True, t[0], t[1]
                self.arc_start_label, self.arc_end_label = "Sunrise", "Sunset"
                self.arc_start, self.arc_end = t[0], t[1]
            else:
                self.day = (self.elevation >= -0.833) if t[0] == t[1] else False
                if self.now < t[0]:
                    y = sun_times(today - timedelta(days=1), lat, lon)
                    if y and y[1] < t[0]:
                        prev = y[1]
                        self.arc_start = y[1]
                    else:
                        prev = t[0] - 43200
                        self.arc_start = None
                    nxt = t[0]
                    self.arc_end = nxt
                else:
                    prev = t[1]
                    self.arc_start = t[1]
                    nxt = self.next_rise if (self.next_rise is not None and self.next_rise > prev) else None
                    self.arc_end = nxt
                self.arc_start_label, self.arc_end_label = "Sunset", "Sunrise"
            if nxt is None or nxt <= prev:
                self.phase, self.twilight = 0.5, 0.0
            else:
                self.phase = max(0.0, min(1.0, (self.now - prev) / (nxt - prev)))
                k = max(0.0, 1 - min(self.now - prev, nxt - self.now) / (45 * 60))
                self.twilight = k * k * (3 - 2 * k)

        self.daylight_sec = (self.today_set - self.today_rise) if (self.today_rise and self.today_set) else None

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

    def event_text(self):
        nxt = self.next_rise if self.rise_next else self.next_set
        if not nxt:
            return "Polar day" if self.day else "Polar night"
        return ("%s %s" % ("Sunrise" if self.rise_next else "Sunset", hhmm(nxt)))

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
    r = max(0.0, min(r, w / 2.0, h / 2.0))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def _draw_moon_disc(cr, x, y, r, moon_phase, dark_fill, lit_fill, rim_color=None, rim_w=1.0, glow_rgba=None):
    """Crisp vector moon disc with exact astronomical phase terminator."""
    if glow_rgba is not None:
        glow_r = r * 1.48
        gl = cairo.RadialGradient(x, y, r * 0.55, x, y, glow_r)
        gl.add_color_stop_rgba(0, *glow_rgba)
        gl.add_color_stop_rgba(1, glow_rgba[0], glow_rgba[1], glow_rgba[2], 0.0)
        cr.set_source(gl)
        cr.arc(x, y, glow_r, 0, 2 * math.pi)
        cr.fill()
    cr.set_source_rgba(*dark_fill)
    cr.arc(x, y, r, 0, 2 * math.pi)
    cr.fill()

    f = moon_phase - math.floor(moon_phase)
    s = 1 if f < 0.5 else -1
    q = math.cos(2 * math.pi * f)
    if not (f < 0.02 or f > 0.98):
        if 0.48 < f < 0.52:
            cr.arc(x, y, r, 0, 2 * math.pi)
        else:
            for n in range(33):
                a = -math.pi / 2 + math.pi * n / 32
                (cr.move_to if n == 0 else cr.line_to)(x + s * r * math.cos(a), y + r * math.sin(a))
            for n in range(33):
                a = math.pi / 2 - math.pi * n / 32
                cr.line_to(x + s * r * q * math.cos(a), y + r * math.sin(a))
            cr.close_path()
        cr.set_source_rgba(*lit_fill)
        cr.fill()
    if rim_color is not None:
        cr.set_source_rgba(*rim_color)
        cr.set_line_width(rim_w)
        cr.arc(x, y, max(0.5, r - rim_w / 2.0), 0, 2 * math.pi)
        cr.stroke()


def _paint_compact_sky(cr, w, h, day, phase, twilight, moon_phase, light):
    """Compact crisp taskbar solar horizon arc (~19-21 px logical -> ~38-42 px at 200% scale)."""
    tw = max(0.0, min(1.0, twilight))
    ph = max(0.0, min(1.0, phase))
    hy = round(h * 0.81)
    hl = max(1, round(h * 0.055))
    br = max(2.0, min(w * 0.11, h * 0.14))
    pad = br * 1.25
    cx = w / 2.0
    rx = max(4.0, w / 2.0 - pad)
    ry = max(4.0, min(hy - pad, rx * 1.05))

    def px(t):
        return cx - rx * math.cos(math.pi * t)

    def py(t):
        return hy - ry * math.sin(math.pi * t)

    cr.save()
    cr.rectangle(0, 0, w, hy)
    cr.clip()
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_CAP_ROUND)

    # Subtle remaining path track (from ph to 1)
    track_lw = max(1.0, h / 22.0)
    if ph < 0.99:
        cr.set_source_rgba(*((26 / 255, 26 / 255, 26 / 255, 0.48) if light else (1, 1, 1, 0.24)))
        cr.set_line_width(track_lw)
        for k in range(33):
            t1 = ph + (1.0 - ph) * k / 32.0
            (cr.move_to if k == 0 else cr.line_to)(px(t1), py(t1))
        cr.stroke()

    # Crisp progress arc (from 0 to ph)
    lw = max(1.2, h / 16.0)
    if ph > 0.01:
        if light:
            c0 = [138, 66, 0] if day else [34, 52, 108]
            c1 = [172, 86, 0] if day else [46, 70, 140]
            a0, a1 = 0.58, 1.0
        else:
            c0 = _mix([232, 140, 56], [224, 102, 54], tw) if day else [104, 145, 215]
            c1 = _mix([255, 214, 110], [255, 166, 92], tw) if day else [196, 222, 255]
            a0, a1 = 0.36, 1.0
        tg = cairo.LinearGradient(px(0), 0, px(ph), 0)
        tg.add_color_stop_rgba(0, *_rgba(c0, a0))
        tg.add_color_stop_rgba(1, *_rgba(c1, a1))
        cr.set_source(tg)
        cr.set_line_width(lw)
        for m in range(33):
            t2 = ph * m / 32.0
            (cr.move_to if m == 0 else cr.line_to)(px(t2), py(t2))
        cr.stroke()

    # Crisp sun or moon marker with tight clean halo (no fuzzy yellow bloom)
    x, y = px(ph), py(ph)
    if day and light:
        sg = cairo.RadialGradient(x - br * 0.25, y - br * 0.25, 0, x, y, br)
        sg.add_color_stop_rgba(0, *_rgba(_mix([255, 218, 86], [255, 186, 86], tw)))
        sg.add_color_stop_rgba(1, *_rgba(_mix([235, 140, 14], [224, 108, 28], tw)))
        cr.set_source(sg)
        cr.arc(x, y, br, 0, 2 * math.pi)
        cr.fill()
        rim = max(1.0, br * 0.28)
        cr.set_source_rgba(*_rgba([110, 52, 0]))
        cr.set_line_width(rim)
        cr.arc(x, y, br - rim / 2.0, 0, 2 * math.pi)
        cr.stroke()
    elif day:
        sun_edge = _mix([255, 188, 56], [255, 134, 58], tw)
        sun_core = _mix([255, 248, 216], [255, 224, 162], tw)
        halo_r = br * 1.48
        gl = cairo.RadialGradient(x, y, br * 0.72, x, y, halo_r)
        gl.add_color_stop_rgba(0, *_rgba(_mix([255, 214, 108], [255, 152, 82], tw), 0.36))
        gl.add_color_stop_rgba(1, *_rgba(sun_edge, 0.0))
        cr.set_source(gl)
        cr.arc(x, y, halo_r, 0, 2 * math.pi)
        cr.fill()
        sg = cairo.RadialGradient(x - br * 0.22, y - br * 0.22, 0, x, y, br)
        sg.add_color_stop_rgba(0, *_rgba(sun_core))
        sg.add_color_stop_rgba(1, *_rgba(sun_edge))
        cr.set_source(sg)
        cr.arc(x, y, br, 0, 2 * math.pi)
        cr.fill()
        cr.set_source_rgba(1.0, 250 / 255, 224 / 255, 0.85)
        cr.set_line_width(max(0.6, br * 0.14))
        cr.arc(x, y, br - 0.35, 0, 2 * math.pi)
        cr.stroke()
    elif light:
        rim = max(1.0, br * 0.28)
        _draw_moon_disc(cr, x, y, br, moon_phase,
                        _rgba([34, 48, 92]), _rgba([244, 247, 255]),
                        rim_color=_rgba([26, 36, 72]), rim_w=rim)
    else:
        _draw_moon_disc(cr, x, y, br, moon_phase,
                        (120 / 255, 145 / 255, 195 / 255, 0.28),
                        (242 / 255, 246 / 255, 1.0, 1.0),
                        rim_color=(215 / 255, 230 / 255, 1.0, 0.38),
                        rim_w=max(0.6, br * 0.14),
                        glow_rgba=(185 / 255, 210 / 255, 1.0, 0.26))
    cr.restore()

    # Crisp horizon baseline
    hg = cairo.LinearGradient(0, 0, w, 0)
    v, a = (26 / 255, 0.72) if light else (1.0, 0.45)
    hg.add_color_stop_rgba(0, v, v, v, 0.0)
    hg.add_color_stop_rgba(0.16, v, v, v, a)
    hg.add_color_stop_rgba(0.84, v, v, v, a)
    hg.add_color_stop_rgba(1, v, v, v, 0.0)
    cr.set_source(hg)
    cr.rectangle(0, hy, w, hl)
    cr.fill()


def _paint_flyout_sky(cr, w, h, day, phase, twilight, moon_phase, radius, start_label=None, end_label=None):
    """Dark-atmospheric flyout sky canvas with horizon warmth, stars, arc, and endpoint labels."""
    tw = max(0.0, min(1.0, twilight))
    ph = max(0.0, min(1.0, phase))
    hy = h * 0.76
    cx = w / 2.0
    rx = w * 0.355
    ry = hy - h * 0.21

    def px(t):
        return cx - rx * math.cos(math.pi * t)

    def py(t):
        return hy - ry * math.sin(math.pi * t)

    cr.save()
    _rounded(cr, 0, 0, w, h, radius)
    cr.clip()

    # Deep slate night/day gradient + subtle dawn/dusk horizon warmth tint
    N = [[11, 18, 32], [16, 27, 48], [24, 40, 68]]
    D = [[13, 24, 44], [20, 40, 70], [32, 62, 102]]
    T = [[26, 24, 48], [62, 36, 58], [138, 62, 50]]
    B = D if day else N
    g = cairo.LinearGradient(0, 0, 0, h)
    g.add_color_stop_rgba(0, *_rgba(_mix(B[0], T[0], tw)))
    g.add_color_stop_rgba(0.55, *_rgba(_mix(B[1], T[1], tw)))
    g.add_color_stop_rgba(1, *_rgba(_mix(B[2], T[2], tw)))
    cr.set_source(g)
    cr.rectangle(0, 0, w, h)
    cr.fill()

    # Subtle horizon amber/crimson warmth tint near dawn/dusk or around current solar horizon side
    warm_a = 0.36 * tw if not day else (0.10 + 0.32 * tw)
    if warm_a > 0.02:
        gx = px(ph) if day else (px(0) if ph < 0.5 else px(1))
        wg = cairo.RadialGradient(gx, hy, 4, gx, hy, w * 0.52)
        wg.add_color_stop_rgba(0, 232 / 255, 114 / 255, 62 / 255, warm_a)
        wg.add_color_stop_rgba(0.55, 178 / 255, 66 / 255, 68 / 255, warm_a * 0.42)
        wg.add_color_stop_rgba(1, 30 / 255, 36 / 255, 62 / 255, 0.0)
        cr.set_source(wg)
        cr.rectangle(0, 0, w, h)
        cr.fill()

    # Crisp subtle night stars
    sa = (0.08 * tw) if day else max(0.18, 1.0 - 0.62 * tw)
    if sa > 0.02:
        stars = [
            [0.07, 0.22, 0.95], [0.15, 0.11, 0.70], [0.24, 0.33, 0.55], [0.33, 0.14, 0.85],
            [0.42, 0.26, 0.60], [0.51, 0.10, 1.00], [0.61, 0.23, 0.65], [0.70, 0.13, 0.85],
            [0.79, 0.30, 0.60], [0.88, 0.15, 0.95], [0.94, 0.27, 0.70], [0.11, 0.44, 0.48],
            [0.29, 0.48, 0.42], [0.47, 0.42, 0.45], [0.66, 0.45, 0.48], [0.85, 0.46, 0.45],
        ]
        sr = max(0.55, h * 0.0055)
        for sx, sy, sb in stars:
            cr.set_source_rgba(224 / 255, 236 / 255, 1.0, sa * sb * 0.72)
            cr.arc(sx * w, sy * h, sr * (0.65 + 0.55 * sb), 0, 2 * math.pi)
            cr.fill()

    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_CAP_ROUND)

    # Remaining path: crisp subtle dashed arc
    cr.set_source_rgba(195 / 255, 215 / 255, 245 / 255, 0.26)
    cr.set_line_width(1.4)
    cr.set_dash([2.0, 4.2])
    for k in range(49):
        t1 = ph + (1.0 - ph) * k / 48.0
        (cr.move_to if k == 0 else cr.line_to)(px(t1), py(t1))
    cr.stroke()
    cr.set_dash([])

    # Travelled path: crisp 2.2 px glowing solid arc
    if ph > 0.01:
        c0 = [232, 138, 56] if day else [93, 134, 201]
        c1 = [255, 217, 120] if day else [184, 214, 255]
        tg = cairo.LinearGradient(px(0), 0, px(ph), 0)
        tg.add_color_stop_rgba(0, *_rgba(c0, 0.35))
        tg.add_color_stop_rgba(1, *_rgba(c1, 0.96))
        cr.set_source(tg)
        cr.set_line_width(2.2)
        for m in range(49):
            t2 = ph * m / 48.0
            (cr.move_to if m == 0 else cr.line_to)(px(t2), py(t2))
        cr.stroke()

    # Clean vector sun or moon on the arc
    x, y = px(ph), py(ph)
    br = max(5.5, h * 0.055)
    if day:
        sun_edge = _mix([255, 190, 58], [255, 134, 58], tw)
        sun_core = _mix([255, 248, 220], [255, 224, 162], tw)
        halo_r = br * 2.1
        gl = cairo.RadialGradient(x, y, br * 0.65, x, y, halo_r)
        gl.add_color_stop_rgba(0, *_rgba(_mix([255, 216, 112], [255, 152, 82], tw), 0.34))
        gl.add_color_stop_rgba(0.55, *_rgba(sun_edge, 0.10))
        gl.add_color_stop_rgba(1, *_rgba(sun_edge, 0.0))
        cr.set_source(gl)
        cr.arc(x, y, halo_r, 0, 2 * math.pi)
        cr.fill()
        sg = cairo.RadialGradient(x - br * 0.25, y - br * 0.25, 0, x, y, br)
        sg.add_color_stop_rgba(0, *_rgba(sun_core))
        sg.add_color_stop_rgba(1, *_rgba(sun_edge))
        cr.set_source(sg)
        cr.arc(x, y, br, 0, 2 * math.pi)
        cr.fill()
        cr.set_source_rgba(1.0, 250 / 255, 230 / 255, 0.85)
        cr.set_line_width(0.8)
        cr.arc(x, y, br - 0.4, 0, 2 * math.pi)
        cr.stroke()
    else:
        _draw_moon_disc(cr, x, y, br, moon_phase,
                        _rgba([25, 36, 59]), _rgba([242, 246, 255]),
                        rim_color=(180 / 255, 205 / 255, 245 / 255, 0.38),
                        rim_w=0.85,
                        glow_rgba=(180 / 255, 208 / 255, 1.0, 0.24))

    # Minimal dark horizon silhouette + hairline
    gg = cairo.LinearGradient(0, hy - 4, 0, h)
    gg.add_color_stop_rgba(0, *_rgba(_mix([10, 17, 31], [28, 22, 34], tw * 0.5)))
    gg.add_color_stop_rgba(1, *_rgba([7, 12, 22]))
    cr.move_to(0, hy + 2)
    cr.curve_to(w * 0.22, hy - 3, w * 0.38, hy + 2, w * 0.56, hy + 1)
    cr.curve_to(w * 0.76, hy + 4, w * 0.88, hy - 2, w, hy + 1)
    cr.line_to(w, h)
    cr.line_to(0, h)
    cr.close_path()
    cr.set_source(gg)
    cr.fill()

    hg = cairo.LinearGradient(0, 0, w, 0)
    hc = _mix([180, 205, 240], [245, 168, 92], tw)
    hg.add_color_stop_rgba(0, *_rgba(hc, 0.0))
    hg.add_color_stop_rgba(0.14, *_rgba(hc, 0.22))
    hg.add_color_stop_rgba(0.86, *_rgba(hc, 0.22))
    hg.add_color_stop_rgba(1, *_rgba(hc, 0.0))
    cr.set_source(hg)
    cr.rectangle(0, hy, w, 1)
    cr.fill()

    # Arc endpoint markers
    left_c = [245, 185, 66] if day else [232, 127, 70]
    right_c = [232, 127, 70] if day else [126, 166, 224]
    for ex, col in ((px(0), left_c), (px(1), right_c)):
        cr.set_source_rgba(1, 1, 1, 0.18)
        cr.arc(ex, hy, 4.5, 0, 2 * math.pi)
        cr.fill()
        cr.set_source_rgba(*_rgba(col))
        cr.arc(ex, hy, 2.8, 0, 2 * math.pi)
        cr.fill()

    # Clear Sunrise / Sunset labels directly below the arc endpoints
    if start_label or end_label:
        fam = look.ui_font() or "Sans"
        for ex, lbl, col in ((px(0), start_label, left_c), (px(1), end_label, right_c)):
            if not lbl:
                continue
            tag, tm = lbl if isinstance(lbl, (tuple, list)) else ("", str(lbl))
            cr.select_font_face(fam, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
            cr.set_font_size(9.5)
            tag_ext = cr.text_extents(tag) if tag else None
            cr.select_font_face(fam, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(10.0)
            tm_ext = cr.text_extents(tm)
            gap = 4.0 if tag else 0.0
            tot_w = (tag_ext.width if tag_ext else 0.0) + gap + tm_ext.width
            tx = max(10.0, min(w - tot_w - 10.0, ex - tot_w / 2.0))
            ty = hy + 19.5
            if tag:
                cr.select_font_face(fam, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
                cr.set_font_size(9.5)
                cr.set_source_rgba(*_rgba(col, 0.92))
                cr.move_to(tx, ty)
                cr.show_text(tag)
                tx += tag_ext.width + gap
            cr.select_font_face(fam, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(10.0)
            cr.set_source_rgba(241 / 255, 245 / 255, 249 / 255, 0.96)
            cr.move_to(tx, ty)
            cr.show_text(tm)

    cr.restore()

    # Crisp subtle frame border
    cr.set_source_rgba(1, 1, 1, 0.12)
    cr.set_line_width(1)
    _rounded(cr, 0.5, 0.5, w - 1, h - 1, radius)
    cr.stroke()


def paint_sky(cr, w, h, day, phase, twilight, moon_phase, flat, radius=None, light=False,
              start_label=None, end_label=None):
    """flat = the compact taskbar solar arc (transparent, arc + horizon line only);
    not flat = the dark-atmospheric sky canvas of the details flyout.
    light = the flat picture for a light bar: dark path and horizon, sun and moon with a dark rim."""
    if w < 4 or h < 4:
        return
    if radius is None:
        radius = min(h * 0.26, 10)
    if flat:
        _paint_compact_sky(cr, w, h, day, phase, twilight, moon_phase, light)
    else:
        _paint_flyout_sky(cr, w, h, day, phase, twilight, moon_phase, radius, start_label, end_label)


def sky_png(w, h, st, flat, radius=None, zoom=1, light=False, start_label=None, end_label=None):
    """The sky as PNG bytes. The drawing is laid out for w x h and rendered `zoom` times that
    size (the flyout's sky is laid out in logical px and rendered at the screen scale)."""
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w * zoom, h * zoom)
    cr = cairo.Context(surface)
    cr.scale(zoom, zoom)
    paint_sky(cr, w, h, st.day, st.phase, st.twilight, st.moon_phase, flat, radius, light,
              start_label=start_label, end_label=end_label)
    buf = io.BytesIO()
    surface.write_to_png(buf)
    return buf.getvalue()


def progress_png(w, h, phase, day, zoom=1):
    """Crisp rounded daylight / night progress bar as PNG bytes."""
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w * zoom, h * zoom)
    cr = cairo.Context(surface)
    cr.scale(zoom, zoom)
    r = h / 2.0
    _rounded(cr, 0, 0, w, h, r)
    cr.set_source_rgba(28 / 255, 38 / 255, 56 / 255, 1.0)
    cr.fill()
    ph = max(0.0, min(1.0, phase))
    fw = max(h, w * ph) if ph > 0.0 else 0.0
    if fw > 0.0:
        cr.save()
        _rounded(cr, 0, 0, w, h, r)
        cr.clip()
        _rounded(cr, 0, 0, fw, h, r)
        g = cairo.LinearGradient(0, 0, max(1.0, fw), 0)
        if day:
            g.add_color_stop_rgba(0, 232 / 255, 138 / 255, 56 / 255, 1.0)
            g.add_color_stop_rgba(1, 255 / 255, 209 / 255, 102 / 255, 1.0)
        else:
            g.add_color_stop_rgba(0, 78 / 255, 125 / 255, 196 / 255, 1.0)
            g.add_color_stop_rgba(1, 144 / 255, 190 / 255, 255 / 255, 1.0)
        cr.set_source(g)
        cr.fill()
        cr.restore()
    buf = io.BytesIO()
    surface.write_to_png(buf)
    return buf.getvalue()


def moon_icon_png(size, moon_phase, zoom=1):
    """Cleanly rendered moon-phase icon for the Moon stat card."""
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size * zoom, size * zoom)
    cr = cairo.Context(surface)
    cr.scale(zoom, zoom)
    r = size * 0.38
    _draw_moon_disc(cr, size / 2.0, size / 2.0, r, moon_phase,
                    _rgba([20, 30, 50]),
                    _rgba([238, 244, 255]),
                    rim_color=(148 / 255, 174 / 255, 218 / 255, 0.45),
                    rim_w=1.0,
                    glow_rgba=(165 / 255, 196 / 255, 255 / 255, 0.16))
    buf = io.BytesIO()
    surface.write_to_png(buf)
    return buf.getvalue()


def is_compact(bar_cfg):
    """True when the logical bar height is compact (<= 32 px across 1x and fractional scales)."""
    h = int(bar_cfg.get("height") or 40)
    mult = max(1.0, float(bar_cfg.get("_scale_mult") or 1.0))
    return (h / mult) <= 32.0


# ---------------------------------------------------------------- the taskbar part
class SolarClock(Cell):
    def __init__(self, bar, name, cfg):
        super().__init__("item", "solarclock")
        self.bar, self.cfg = bar, cfg
        if is_compact(bar.cfg):
            self.get_style_context().add_class("compact")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.sky = Picture(cfg["sky_width"], cfg["sky_height"])
        self.sky.set_margin_start(cfg["pad_left"])
        box.pack_start(self.sky, False, False, 0)
        self.text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.text_box.set_valign(Gtk.Align.CENTER)
        self.text_box.set_margin_start(cfg["gap"])
        self.text_box.set_margin_end(cfg["pad_right"])
        self.top_label = Gtk.Label(xalign=0)
        self.top_label.get_style_context().add_class("solar-countdown")
        self.sub_label = Gtk.Label(xalign=0)
        self.sub_label.get_style_context().add_class("solar-event")
        self.text_box.pack_start(self.top_label, False, False, 0)
        self.text_box.pack_start(self.sub_label, False, False, 0)
        box.pack_start(self.text_box, False, False, 0)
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
        top = st.until_nice(nxt)
        sub = st.event_text()
        xa = 0.5 if widgets.vertical() else 0.0
        if self.top_label.get_xalign() != xa:
            self.top_label.set_xalign(xa)
            self.sub_label.set_xalign(xa)
        if self.top_label.get_text() != top:       # (an unchanged text costs no new layout)
            self.top_label.set_text(top)
        if self.sub_label.get_text() != sub:
            self.sub_label.set_text(sub)
        sctx = self.sub_label.get_style_context()
        use_blue = st.rise_next or (not st.next_rise and not st.next_set and not st.day)
        if use_blue:
            sctx.remove_class("sunset")
            sctx.add_class("sunrise")
        else:
            sctx.remove_class("sunrise")
            sctx.add_class("sunset")
        scale = self.get_scale_factor()
        key = (st.key(), scale, look.is_light())
        if force or key != self._key:
            self._key = key
            w, h = self.cfg["sky_width"], self.cfg["sky_height"]
            self.sky.set_png(sky_png(w * scale, h * scale, st, True, light=look.is_light()))

    def state(self):
        st = self.st
        top, sub = self.top_label.get_text(), self.sub_label.get_text()
        out = {"text": "%s\n%s" % (top, sub), "countdown": top, "event": sub,
               "tooltip": self.tooltip_text(), "waits_ms": list(self.waits), "day": st.day,
               "location": location(self.cfg)[2],
               "phase": round(st.phase, 4), "moon": st.moon_name, "sky": screen_rect(self.sky),
               "flyout": bool(self.flyout is not None and self.flyout.get_visible())}
        if out["flyout"]:
            out["flyout_details"] = self.flyout.state()
        return out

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
    """Dark-atmospheric details: sky canvas with arc endpoint labels, daylight progress bar,
    and 2x2 dark stat cards (Sunrise, Sunset, Daylight, Moon with rendered moon-phase icon)."""
    SKY_W, SKY_H = 328, 152
    BAR_H = 6
    MOON_PX = 24

    def __init__(self, clock):
        super().__init__(clock, "solar-flyout")
        self.clock = clock
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)

        self.sky = Picture(self.SKY_W, self.SKY_H)
        box.pack_start(self.sky, False, False, 0)

        # Header: current local time, date & solar elevation
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.time = Gtk.Label(xalign=0)
        self.time.get_style_context().add_class("time")
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        right.set_valign(Gtk.Align.CENTER)
        self.date = Gtk.Label(xalign=1)
        self.date.get_style_context().add_class("dim")
        self.elev = Gtk.Label(xalign=1)
        self.elev.get_style_context().add_class("subdim")
        right.pack_start(self.date, False, False, 0)
        right.pack_start(self.elev, False, False, 0)
        top.pack_start(self.time, False, False, 0)
        top.pack_end(right, False, False, 0)
        box.pack_start(top, False, False, 0)

        # Daylight progress bar + elapsed / remaining summary
        prog_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        prog_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.prog_title = Gtk.Label(xalign=0)
        self.prog_title.get_style_context().add_class("prog-title")
        self.prog_rem = Gtk.Label(xalign=1)
        self.prog_rem.get_style_context().add_class("prog-rem")
        prog_hdr.pack_start(self.prog_title, False, False, 0)
        prog_hdr.pack_end(self.prog_rem, False, False, 0)
        self.prog_bar = Picture(self.SKY_W, self.BAR_H)
        prog_wrap.pack_start(prog_hdr, False, False, 0)
        prog_wrap.pack_start(self.prog_bar, False, False, 0)
        box.pack_start(prog_wrap, False, False, 0)

        # 2x2 dark stat cards
        grid = Gtk.Grid(column_spacing=8, row_spacing=8, column_homogeneous=True)
        self.cards = {}
        self.moon_pic = Picture(self.MOON_PX, self.MOON_PX)
        specs = (
            ("sunrise", 0, 0, "SUNRISE", None),
            ("sunset", 1, 0, "SUNSET", None),
            ("daylight", 0, 1, "DAYLIGHT", None),
            ("moon", 1, 1, "MOON", self.moon_pic),
        )
        for key, col, row, title, icon_w in specs:
            card = Gtk.Box()
            card.get_style_context().add_class("solar-card")
            inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            inner.set_hexpand(True)
            tcol = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            tcol.set_hexpand(True)
            lbl_t = Gtk.Label(label=title, xalign=0)
            lbl_t.get_style_context().add_class("card-title")
            lbl_v = Gtk.Label(xalign=0)
            lbl_v.get_style_context().add_class("card-value")
            lbl_s = Gtk.Label(xalign=0)
            lbl_s.get_style_context().add_class("card-sub")
            tcol.pack_start(lbl_t, False, False, 0)
            tcol.pack_start(lbl_v, False, False, 0)
            tcol.pack_start(lbl_s, False, False, 0)
            inner.pack_start(tcol, True, True, 0)
            if icon_w is not None:
                icon_w.set_valign(Gtk.Align.CENTER)
                inner.pack_end(icon_w, False, False, 0)
            card.add(inner)
            grid.attach(card, col, row, 1, 1)
            self.cards[key] = (lbl_v, lbl_s)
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

    def state(self):
        return {
            "time": self.time.get_text(),
            "date": self.date.get_text(),
            "elevation": self.elev.get_text(),
            "progress_title": self.prog_title.get_text(),
            "progress_rem": self.prog_rem.get_text(),
            "sky": screen_rect(self.sky),
            "progress_bar": screen_rect(self.prog_bar),
            "moon_icon": screen_rect(self.moon_pic),
            "cards": {k: [v.get_text(), s.get_text()] for k, (v, s) in self.cards.items()},
        }

    def refresh(self):
        st = self.clock.now_state()
        scale = self.clock.get_scale_factor()
        start_lbl = (st.arc_start_label, hhmm(st.arc_start)) if st.arc_start_label else None
        end_lbl = (st.arc_end_label, hhmm(st.arc_end)) if st.arc_end_label else None
        polar = st.today_rise is None
        bar_phase = (1.0 if st.day else 0.0) if polar else st.phase
        key = (st.key(), scale, start_lbl, end_lbl, bar_phase)
        if key != self._key:
            self._key = key
            self.sky.set_png(sky_png(self.SKY_W, self.SKY_H, st, False, radius=8, zoom=scale,
                                     start_label=start_lbl, end_label=end_lbl))
            self.prog_bar.set_png(progress_png(self.SKY_W, self.BAR_H, bar_phase, st.day, zoom=scale))
            self.moon_pic.set_png(moon_icon_png(self.MOON_PX, st.moon_phase, zoom=scale))
        local = datetime.fromtimestamp(st.now)
        self.time.set_text(local.strftime("%H:%M"))
        self.date.set_text(local.strftime("%A, %d.%m.%Y"))
        self.elev.set_text("Sun elevation %+.1f°" % st.elevation)

        nxt = st.next_rise if st.rise_next else st.next_set
        target = "sunrise" if st.rise_next else "sunset"
        if polar:
            self.prog_title.set_text("Polar day · 100%" if st.day else "Polar night")
        else:
            self.prog_title.set_text("%s · %d%% elapsed" % ("Daylight" if st.day else "Night", round(st.phase * 100)))
        self.prog_rem.set_text(("%s to %s" % (st.until_nice(nxt), target)) if nxt else ("Always up" if st.day else "Always down"))
        rctx = self.prog_rem.get_style_context()
        if st.day:
            rctx.remove_class("night")
        else:
            rctx.add_class("night")

        self.cards["sunrise"][0].set_text(hhmm(st.next_rise))
        self.cards["sunrise"][1].set_text(("in " + st.until_nice(st.next_rise)) if st.next_rise else "--")
        self.cards["sunrise"][1].get_style_context().add_class("sunrise")
        self.cards["sunset"][0].set_text(hhmm(st.next_set))
        self.cards["sunset"][1].set_text(("in " + st.until_nice(st.next_set)) if st.next_set else "--")
        self.cards["sunset"][1].get_style_context().add_class("sunset")
        if polar:
            self.cards["daylight"][0].set_text("24h 00m" if st.day else "0h 00m")
        else:
            self.cards["daylight"][0].set_text(span(st.daylight_sec) if st.daylight_sec else "--")
        self.cards["daylight"][1].set_text("Solar noon %s" % hhmm(st.solar_noon))
        self.cards["moon"][0].set_text(st.moon_name)
        self.cards["moon"][1].set_text("%d%% illuminated" % st.moon_lit)
