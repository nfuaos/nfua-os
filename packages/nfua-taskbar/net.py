"""The network part: an icon in the notification area and its flyout.

  NetState     what NetworkManager says right now (read with `nmcli`, no GTK)
  Network      the bar icon (wired / Wi-Fi strength / no internet / disconnected / airplane)
  NetFlyout    the list of networks, the settings link and the quick tiles

NetworkManager manages the network (wired and / or Wi-Fi devices; the list follows what it reports). State is read
with `nmcli -t` whenever `nmcli monitor` (one resident child, like `pactl subscribe` for the
volume) reports a change: no polling while the flyout is closed. While it is open and a Wi-Fi
device exists, the list is read again every few seconds (signal strength).

Only what the quick flyout offers is done here: connect / disconnect a listed network, Wi-Fi
on / off, Airplane mode. Nothing here edits a connection, DNS, routes or the gateway.
Airplane mode is the shell's one implementation, nfua_common.airplane (0.2.34; the Action Center and
Network Settings use the same, with one shared snapshot): its state from the kernel's radios
(/sys/class/rfkill; the folder can be pointed elsewhere for tests with NFUA_TASKBAR_SYSFS), else from
NetworkManager's Wi-Fi / mobile broadband switches (read from the same `nmcli general status` as the
rest, no extra program); on / off through airplane.set_mode() on a worker thread.
Every action goes through act(): with NFUA_TASKBAR_NET_DRYRUN=<file> it is only written to that
file (tests). Disconnecting the only active connection asks first.
"""
import fcntl
import io
import os
import re
import socket
import struct
import threading

import cairo
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango   # noqa: E402

import apps
import wire  # noqa: F401  (puts the common library on sys.path)
import nfua_common
from nfua_common import airplane as lib_airplane
from widgets import Cell, Flyout, menu_item, popup_menu, screen_rect, set_icon

nfua_common.require(1, "0.2.34")                    # nfua_common.airplane

HERE = os.path.dirname(os.path.realpath(__file__))
SLOTS = os.path.join(HERE, "assets", "slots.json")
READ = ("nmcli -t -f STATE,CONNECTIVITY,WIFI-HW,WIFI,WWAN-HW,WWAN general status; echo ---; "
        "nmcli -t -f DEVICE,TYPE,STATE,CONNECTION,DBUS-PATH device status; echo ---; "
        "nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY,DEVICE,DBUS-PATH device wifi list --rescan no; echo ---; "
        "nmcli -t -f NAME,TYPE,UUID,ACTIVE,STATE connection show")
LAST_ONE = ("This is the only connection. Without it this PC is off the network: "
            "no internet and no shared folders or other devices at home.")
AUTH_ERROR = "Incorrect password — try again"
_AUTH_ERR_RE = re.compile(
    r"secrets were required|no secrets|no agents were available|"
    r"password for ['\"]?802-11-wireless-security\.|password for .* not given|"
    r"authentication failed|invalid (?:psk|password|key)|"
    r"passwords? or encryption keys? are required",
    re.IGNORECASE,
)


def is_auth_error(text):
    """True when nmcli / NetworkManager failed due to missing, invalid, or rejected Wi-Fi secrets."""
    return bool(_AUTH_ERR_RE.search(text or ""))


def _key_mgmt(security):
    """Return NM 802-11-wireless-security.key-mgmt ('sae' for pure WPA3/SAE, else 'wpa-psk')."""
    tokens = set((security or "").upper().split())
    if ("WPA3" in tokens or "SAE" in tokens) and "WPA2" not in tokens and "WPA1" not in tokens:
        return "sae"
    return "wpa-psk"


def humanize_error(text):
    """Turn a raw nmcli / D-Bus error line into a concise, human-readable message."""
    if is_auth_error(text):
        return AUTH_ERROR
    line = next((ln.strip() for ln in (text or "").splitlines() if ln.strip()), "")
    if not line:
        return "That did not work"
    low = line.lower()
    if "no network with ssid" in low:
        return "That network is out of range"
    if "timed out" in low or "timeout" in low:
        return "Could not connect — timed out"
    line = re.sub(r"^(?:Error|Warning):\s*", "", line)
    line = re.sub(r"^Connection activation failed:\s*(?:\(\d+\)\s*)?", "", line)
    line = re.sub(r"^GDBus\.Error:[^:]+:\s*", "", line)
    return (line.strip() or "That did not work")[:180]


INK = {"dark": "#ffffff", "light": "#1a1a1a"}     # the bar's glyph ink in each look
_manifest = None
_pixbufs = {}                                       # (slot file, its mtime, px, ink) -> GdkPixbuf


def _slots():
    global _manifest
    if _manifest is None:
        __import__("wire")
        from nfua_common import assets
        _manifest = assets.load(SLOTS)
    return _manifest


def icon_source(name, px):
    """(path, step) of the picture of network icon `name` (slot taskbar.net.<name>): the user's
    choice, the slot's source or the program's own SVG (assets/slots.json); (None, None) if none."""
    try:
        r = _slots().resolve("taskbar.net." + name, px)
    except Exception:
        return None, None
    return (r.path, r.step) if r.kind == "file" and r.path else (None, None)


def icon_pixbuf(name, px):
    """Network icon `name` drawn at exactly px x px screen pixels in the look's ink (white on the
    dark bar, black on the light one): the user's one-colour (currentColor) SVG with the ink
    written in, rendered at that size (never a scaled picture). None if it cannot be drawn."""
    import look
    from gi.repository import GdkPixbuf
    path, _step = icon_source(name, px)
    if path is None:
        return None
    ink = INK["light" if look.is_light() else "dark"]
    try:
        key = (path, os.path.getmtime(path), px, ink)
    except OSError:
        return None
    pb = _pixbufs.get(key)
    if pb is None:
        try:
            if path.endswith(".svg"):
                with open(path, encoding="utf-8") as f:
                    data = f.read().replace("currentColor", ink).encode("utf-8")
                loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
                loader.set_size(px, px)
                loader.write(data)
                loader.close()
                pb = loader.get_pixbuf()
            else:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_size(path, px, px)
        except Exception:
            return None
        if pb is None:
            return None
        if len(_pixbufs) > 200:
            _pixbufs.clear()
        _pixbufs[key] = pb
    return pb


def _svg_pixbuf(path, size, ink, crisp=False):
    """The one-colour SVG at PATH rendered at SIZE x SIZE in INK (currentColor replaced); crisp = no
    antialiasing (shape-rendering crispEdges put on the root element, the file itself unchanged)."""
    from gi.repository import GdkPixbuf
    with open(path, encoding="utf-8") as f:
        data = f.read().replace("currentColor", ink)
    if crisp:
        data = data.replace("<svg ", '<svg shape-rendering="crispEdges" ', 1)
    loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
    loader.set_size(size, size)
    loader.write(data.encode("utf-8"))
    loader.close()
    return loader.get_pixbuf()


def ink_bounds(pb):
    """(x, y, w, h) of the painted pixels (alpha > 0) of a GdkPixbuf with alpha, None when empty."""
    if pb is None or not pb.get_has_alpha():
        return None
    w, h, rs, n = pb.get_width(), pb.get_height(), pb.get_rowstride(), pb.get_n_channels()
    data = pb.get_pixels()
    rows = [y for y in range(h) if any(data[y * rs + x * n + 3] for x in range(w))]
    if not rows:
        return None
    cols = [x for x in range(w) if any(data[y * rs + x * n + 3] for y in rows)]
    return cols[0], rows[0], cols[-1] - cols[0] + 1, rows[-1] - rows[0] + 1


def glyph_pixbuf(name, px, h, light=False):
    """Network icon NAME for the bar's drawn glyphs (config "glyphs": "drawn"): the user's approved SVG of
    slot taskbar.net.<name> (icons/net/, or user icon-pack override via nfua_common.assets), rendered smooth
    so that what it paints is H device px high (widgets.glyph_height), centred on whole pixels in a PX x PX
    picture. Preserves non-SVG user pack overrides by falling back to icon_pixbuf()."""
    from gi.repository import GdkPixbuf
    path, step = icon_source(name, px)
    if path is None:
        return None
    if not path.lower().endswith(".svg"):
        return icon_pixbuf(name, px) if step == "user" else None
    ink = INK["light" if light else "dark"]
    h = max(1, min(int(h), int(px)))
    try:
        key = ("glyph", path, os.path.getmtime(path), px, h, ink)
    except OSError:
        return None
    pb = _pixbufs.get(key)
    if pb is not None:
        return pb
    try:
        best = None
        crisp = name == "wired"
        probe = ink_bounds(_svg_pixbuf(path, h, ink, crisp))
        start = h if not probe else max(1, int(round(h * h / float(probe[3]))))
        for size in sorted(range(max(1, start - 4), start + 5), key=lambda z: (abs(z - start), z)):
            r = _svg_pixbuf(path, size, ink, crisp)
            b = ink_bounds(r)
            if b is None or b[2] > px:
                continue
            if best is None or abs(b[3] - h) < abs(best[1][3] - h):
                best = (r, b)
            if b[3] == h:
                break
        if best is None:
            return None
        r, (bx, by, bw, bh) = best
        pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, px, px)
        pb.fill(0)
        dx, dy = (px - bw) // 2, (px - bh) // 2
        r.copy_area(bx, by, bw, min(bh, px), pb, dx, max(0, dy))
    except Exception:
        return None
    if len(_pixbufs) > 200:
        _pixbufs.clear()
    _pixbufs[key] = pb
    return pb


def _vpn_shield_surface(px, active=True, light=False):
    """Crisp 16 px logical shield+lock glyph for the VPN card icon."""
    px = max(8, int(px))
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, px, px)
    cr = cairo.Context(s)
    cr.set_antialias(cairo.ANTIALIAS_BEST)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    lw = max(1.0, 1.5 * px / 16.0)
    pad = px * 0.14
    cx = px / 2.0
    if active:
        cr.set_source_rgb(*(0x18 / 255.0, 0x80 / 255.0, 0x48 / 255.0) if light else (0x3b / 255.0, 0xb2 / 255.0, 0xff / 255.0))
    else:
        rgb = (0x1a / 255.0, 0x1a / 255.0, 0x1a / 255.0) if light else (1.0, 1.0, 1.0)
        cr.set_source_rgba(rgb[0], rgb[1], rgb[2], 0.85)
    cr.move_to(cx, pad)
    cr.line_to(px - pad, pad + px * 0.14)
    cr.curve_to(px - pad, px * 0.62, cx + px * 0.18, px * 0.84, cx, px - pad)
    cr.curve_to(cx - px * 0.18, px * 0.84, pad, px * 0.62, pad, pad + px * 0.14)
    cr.close_path()
    if active:
        cr.fill()
    else:
        cr.set_line_width(lw)
        cr.stroke()
    s.flush()
    return s


def _vpn_icon_pixbuf(px, active=True, light=False):
    import widgets
    out = io.BytesIO()
    _vpn_shield_surface(px, active, light).write_to_png(out)
    return widgets.png_pixbuf(out.getvalue())


def with_vpn_badge(pb, light=False):
    """Return a copy of tray network pixbuf PB with a subtle corner shield badge when a VPN is active."""
    if pb is None:
        return None
    import widgets
    _ok, raw = pb.save_to_bufferv("png", [], [])
    src = cairo.ImageSurface.create_from_png(io.BytesIO(raw))
    w, h = src.get_width(), src.get_height()
    if src.get_format() == cairo.FORMAT_ARGB32:
        s = src
        cr = cairo.Context(s)
    else:
        s = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        cr = cairo.Context(s)
        cr.set_source_surface(src, 0, 0)
        cr.paint()
    cr.set_antialias(cairo.ANTIALIAS_BEST)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    bs = max(6, int(round(h * 0.42)))
    bx, by = w - bs, 0
    # clear a narrow margin under the shield so it stays legible over any network stroke
    cr.set_operator(cairo.OPERATOR_CLEAR)
    pad = max(1.0, bs * 0.18)
    cr.rectangle(bx - pad, by, bs + pad, bs + pad)
    cr.fill()
    cr.set_operator(cairo.OPERATOR_OVER)
    cx = bx + bs / 2.0
    cr.set_source_rgb(*(0x0d / 255.0, 0x6e / 255.0, 0xc9 / 255.0) if light else (0x3b / 255.0, 0xb2 / 255.0, 0xff / 255.0))
    cr.move_to(cx, by + 0.5)
    cr.line_to(bx + bs - 0.5, by + bs * 0.24)
    cr.curve_to(bx + bs - 0.5, by + bs * 0.68, cx + bs * 0.18, by + bs * 0.88, cx, by + bs - 0.5)
    cr.curve_to(cx - bs * 0.18, by + bs * 0.88, bx + 0.5, by + bs * 0.68, bx + 0.5, by + bs * 0.24)
    cr.close_path()
    cr.fill()
    # tiny inner checkmark in high contrast
    cr.set_source_rgb(1.0, 1.0, 1.0)
    lw = max(1.0, bs * 0.16)
    cr.set_line_width(lw)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.move_to(cx - bs * 0.18, by + bs * 0.50)
    cr.line_to(cx - bs * 0.02, by + bs * 0.66)
    cr.line_to(cx + bs * 0.22, by + bs * 0.36)
    cr.stroke()
    s.flush()
    out = io.BytesIO()
    s.write_to_png(out)
    return widgets.png_pixbuf(out.getvalue())


def _iface_ipv4(iface):
    """Active IPv4 address for IFACE via SIOCGIFADDR, else None."""
    if not iface or len(iface) > 15:
        return None
    s = None
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        res = fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", iface.encode("utf-8")))
        ip = socket.inet_ntoa(res[20:24])
        if ip and not ip.startswith(("127.", "169.254.")):
            return ip
    except OSError:
        return None
    finally:
        if s is not None:
            s.close()
    return None


def local_ipv4(ifaces=None):
    """Best active LAN IPv4 address (test override NFUA_TASKBAR_LOCAL_IP, else non-tunnel active iface)."""
    over = os.environ.get("NFUA_TASKBAR_LOCAL_IP")
    if over is not None:
        return over.strip() or None
    for name in (ifaces or ()):
        ip = _iface_ipv4(name)
        if ip:
            return ip
    skip = ("lo", "tun", "tap", "wg", "tailscale", "proton", "mullvad", "nord", "docker", "veth", "virbr", "br-")
    try:
        for _idx, name in socket.if_nameindex():
            if not name.startswith(skip):
                ip = _iface_ipv4(name)
                if ip:
                    return ip
    except OSError:
        pass
    return None


def split(line):
    """One line of `nmcli -t`: fields separated by ':' with '\\:' and '\\\\' escapes."""
    out, cur, esc = [], [], False
    for ch in line:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur))
    return out


def sysfs():
    """The /sys folder the airplane state is read from: NFUA_TASKBAR_SYSFS (tests), else the library's."""
    return os.environ.get("NFUA_TASKBAR_SYSFS") or None


class ParsedSwitches:
    """NetworkManager's radio switches as the library's `nm=` reader, from a NetState already read
    (`nmcli general status` WIFI / WWAN: the same words `nmcli radio wifi|wwan` prints). Read only."""

    def __init__(self, st):
        self.st = st

    def get(self, kind):
        v = {"wifi": self.st.wifi_switch, "wwan": self.st.wwan_switch}.get(kind)
        return v if v in ("enabled", "disabled") else None


def airplane_state(st, sysfs_dir=None):
    """True / False / None (unknown) from nfua_common.airplane.state(): the kernel's radios, else the
    switches in `st`. Only small /sys files are read: fine on the UI thread."""
    try:
        return lib_airplane.state(sysfs_dir or sysfs(), nm=ParsedSwitches(st) if st.ok else None)
    except Exception:
        return None


def switch_airplane(want, **kw):
    """Airplane mode on (want true) or off through the library (blocking: run it off the UI thread).
    kw goes to airplane.set_mode (sysfs=, run=, nm=, data_dir= in tests). Returns (ok, result)."""
    kw.setdefault("sysfs", sysfs())
    kw.setdefault("nm", lib_airplane.Nmcli(kw.get("run")))
    res = lib_airplane.set_mode(bool(want), **kw)
    if want:
        ok = bool(res.get("rfkill") or res.get("nm"))
    else:
        ok = res.get("on") is not True
    return ok, res


def bars(signal):
    """Wi-Fi strength 0-100 -> 1-4 bars."""
    return 4 if signal >= 75 else 3 if signal >= 50 else 2 if signal >= 25 else 1


class NetState:
    def __init__(self):
        self.ok = False                # NetworkManager answered
        self.connectivity = "unknown"  # full / limited / portal / none / unknown
        self.wifi_hw = False           # a Wi-Fi device exists
        self.wifi_on = False
        self.wifi_switch = None        # NetworkManager's switches: "enabled" / "disabled" / None
        self.wwan_switch = None
        self.plane = None              # airplane mode (nfua_common.airplane.state): True / False / None
        self.devices = []              # {iface, type, state, connection, path}; ethernet and wifi only
        self.aps = []                  # {ssid, signal, secure, active, device, path, known}
        self.known = set()             # names of saved Wi-Fi profiles
        self.wifi_uuids = {}           # {ssid: [uuid, ...]} of 802-11-wireless profiles only
        self.has_uuids = False
        self.vpns = []                 # [{name, type, uuid, active, busy, state}] of vpn / wireguard profiles

    @classmethod
    def parse(cls, text):
        st = cls()
        parts = [p.strip("\n").split("\n") for p in (text or "").split("---\n")]
        if len(parts) < 4 or not parts[0] or len(split(parts[0][0])) < 4:
            return st
        g = split(parts[0][0])
        st.ok = True
        st.connectivity = g[1] or "unknown"
        st.wifi_on = g[3] == "enabled"
        st.wifi_switch = g[3]
        st.wwan_switch = g[5] if len(g) > 5 else None
        wg_active = set()
        for ln in parts[1]:
            f = split(ln)
            if len(f) >= 5 and f[1] in ("ethernet", "wifi"):
                st.devices.append({"iface": f[0], "type": f[1], "state": f[2], "connection": f[3], "path": f[4]})
            elif len(f) >= 4 and f[1] == "wireguard" and f[2].startswith("connected") and f[3]:
                wg_active.add(f[3])
        st.wifi_hw = any(d["type"] == "wifi" for d in st.devices)
        vpns = []
        for ln in parts[3]:
            f = split(ln)
            if len(f) >= 3 and f[2]:
                st.has_uuids = True
            if len(f) >= 2 and f[1] == "802-11-wireless":
                st.known.add(f[0])
                if len(f) >= 3 and f[2]:
                    st.wifi_uuids.setdefault(f[0], []).append(f[2])
            elif len(f) >= 2 and f[1] in ("vpn", "wireguard") and f[0]:
                uuid = f[2] if len(f) >= 3 else ""
                act_col = f[3].strip().lower() if len(f) >= 4 else ""
                st_col = f[4].strip().lower() if len(f) >= 5 else ""
                is_up = (act_col == "yes") or (st_col == "activated") or (f[1] == "wireguard" and f[0] in wg_active)
                is_busy = st_col in ("activating", "deactivating")
                vpns.append({"name": f[0], "type": f[1], "uuid": uuid, "active": is_up,
                             "busy": is_busy, "state": st_col or ("activated" if is_up else "")})
        st.vpns = sorted(vpns, key=lambda v: (not v["active"], v["name"].lower(), v["uuid"]))
        best = {}
        for ln in parts[2]:
            f = split(ln)
            if len(f) < 6 or not f[1]:
                continue                               # hidden networks have no name to show
            try:
                signal = max(0, min(100, int(f[2])))
            except ValueError:
                signal = 0
            ap = {"ssid": f[1][:64], "signal": signal, "secure": f[3] not in ("", "--"), "security": f[3],
                  "active": f[0] == "*", "device": f[4], "path": f[5], "known": f[1] in st.known}
            old = best.get(ap["ssid"])
            if old is None or (ap["active"], ap["signal"]) > (old["active"], old["signal"]):
                best[ap["ssid"]] = ap
        st.aps = sorted(best.values(), key=lambda a: (not a["active"], -a["signal"], a["ssid"]))[:40]
        return st

    # ---- what it means
    @staticmethod
    def up(dev):
        return dev["state"].startswith("connected")

    @staticmethod
    def busy(dev):
        return dev["state"].startswith("connecting") or dev["state"].startswith("deactivating")

    def shown_devices(self):
        """Wired devices worth a row: cable in (an unplugged one is not listed)."""
        return [d for d in self.devices if d["type"] == "ethernet"
                and not d["state"].startswith(("unavailable", "unmanaged"))]

    def active(self):
        return [d for d in self.devices if self.up(d)]

    def internet(self):
        return self.connectivity in ("full", "unknown")      # unknown = NetworkManager does not check

    def airplane(self):
        """Airplane mode is on (the library's state, set by Network.read; unknown = off)."""
        return self.plane is True

    def vpn_active(self):
        return any(v["active"] for v in self.vpns)

    def icon(self):
        act = self.active()
        if any(d["type"] == "ethernet" for d in act):
            return "wired" if self.internet() else "wired-warn"
        if act:
            ap = next((a for a in self.aps if a["active"]), None)
            return "wifi-%d%s" % (bars(ap["signal"]) if ap else 4, "" if self.internet() else "-warn")
        if self.airplane():
            return "airplane"
        return "disconnected"

    def tooltip(self):
        if not self.ok:
            return "Network: no information"
        act = self.active()
        if not act:
            base = "Airplane mode" if self.airplane() else "Not connected"
        else:
            names = ", ".join(d["connection"] or d["iface"] for d in act)
            base = "%s\n%s" % (names, "Internet access" if self.internet() else "No internet access")
        active_vpns = [v["name"] for v in self.vpns if v["active"]]
        if active_vpns:
            base += "\nVPN: " + ", ".join(active_vpns)
        return base


def run(argv, flags=Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE):
    launcher = Gio.SubprocessLauncher.new(flags)
    launcher.setenv("LC_ALL", "C", True)
    return launcher.spawnv(argv)


# ------------------------------------------------------------------------------------------
class Network(Cell):
    def __init__(self, bar, name, cfg):
        super().__init__("item", "network")
        self.bar, self.cfg = bar, cfg
        self.net = NetState()
        self.image = Gtk.Image()
        self.image.set_margin_start(cfg["padding"])
        self.image.set_margin_end(cfg["padding"])
        self.image.set_size_request(cfg["icon_size"], cfg["icon_size"])
        self.add(self.image)
        self._icon = None
        self._mon = None
        self._alive = True
        self._retry = 0
        self._retry_wait = 5           # seconds; grows while nmcli keeps failing (no NetworkManager)
        self._started = 0
        self._read_timer = 0
        self._reading = False
        self._again = False
        self._last_read_done = 0
        self.flyout = None
        self.settings_ok = False       # the Settings window has a network page (checked, see below)
        self.last_action = None        # for --status
        self.error = ""
        self._deleting = set()         # SSIDs whose broken/forgotten profile is being deleted
        self._airplane_busy = False
        self._pending_new = None
        self._dbus_bus = None
        self._dbus_sub = 0
        self._dbus_active_sub = 0
        self._pending_timer = 0
        self._copied_ip = None
        self._copy_tip_timer = 0
        self.last_copied_ip = None
        self.connect("realize", lambda *_: self._draw())
        self.connect("destroy", self._destroyed)
        self._monitor()
        self.read()
        self.check_settings()

    def _clear_pending_new(self):
        if self._pending_timer:
            GLib.source_remove(self._pending_timer)
            self._pending_timer = 0
        for attr in ("_dbus_sub", "_dbus_active_sub"):
            sub = getattr(self, attr, 0)
            if sub and self._dbus_bus is not None:
                try:
                    self._dbus_bus.signal_unsubscribe(sub)
                except Exception:
                    pass
            setattr(self, attr, 0)
        self._pending_new = None

    def _destroyed(self, *_a):
        self._alive = False
        self._clear_pending_new()
        for attr in ("_retry", "_read_timer", "_copy_tip_timer"):
            if getattr(self, attr):
                GLib.source_remove(getattr(self, attr))
                setattr(self, attr, 0)
        if self._mon is not None:
            self._mon.force_exit()
        if self.flyout is not None:
            self.flyout.destroy()

    def local_ip(self):
        """Active LAN IPv4 address for right-click Copy local IP, or None when offline."""
        act = self.net.active()
        if not act and os.environ.get("NFUA_TASKBAR_LOCAL_IP") is None:
            return None
        return local_ipv4([d["iface"] for d in act])

    def copy_local_ip(self, ip=None):
        ip = ip or self.local_ip()
        if not ip:
            return None
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(ip, -1)
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).store()
        self.last_copied_ip = ip
        self._copied_ip = ip
        self.set_tooltip_text("Copied local IP: %s" % ip)
        if self._copy_tip_timer:
            GLib.source_remove(self._copy_tip_timer)

        def reset():
            self._copy_tip_timer = 0
            self._copied_ip = None
            if self._alive:
                self.set_tooltip_text(self.net.tooltip())
            return False

        self._copy_tip_timer = GLib.timeout_add(2500, reset)
        return ip

    def state(self):
        n = self.net
        px = self.cfg["icon_size"] * self.image.get_scale_factor()
        src, step = icon_source(self._icon, px) if self._icon else (None, None)
        st = {"icon": self._icon, "icon_file": src, "icon_step": step, "icon_px": px, "tooltip": n.tooltip(), "ok": n.ok, "connectivity": n.connectivity,
              "wifi_device": n.wifi_hw, "wifi_on": n.wifi_on, "airplane": n.airplane(),
              "vpn_active": n.vpn_active(), "vpns": n.vpns, "local_ip": self.local_ip(),
              "copied_ip": self.last_copied_ip,
              "active": [d["iface"] for d in n.active()], "settings_link": self.settings_ok,
              "last_action": self.last_action, "error": self.error,
              "dry_run": bool(os.environ.get("NFUA_TASKBAR_NET_DRYRUN")),
              "flyout": self.flyout.state() if self.flyout is not None and self.flyout.get_visible() else None}
        return st

    # ---- following NetworkManager
    @staticmethod
    def _monitor_line_relevant(line):
        """Skip empty lines and p2p-dev-* Wi-Fi Direct churn from nmcli monitor."""
        text = (line or "").strip()
        if not text or "p2p-dev-" in text:
            return False
        return True

    def _monitor(self):
        self._started = GLib.get_monotonic_time()
        try:
            self._mon = run(apps.helper_argv(["nmcli", "monitor"]))
        except GLib.Error:
            self._mon = None
            return
        stream = Gio.DataInputStream.new(self._mon.get_stdout_pipe())

        def got(s, res):
            try:
                line, _n = s.read_line_finish_utf8(res)
            except GLib.Error:
                line = None
            if not self._alive:
                return
            if line is None:                        # nmcli went away: try again later
                self._mon = None
                lived = (GLib.get_monotonic_time() - self._started) / 1e6
                self._retry_wait = 5 if lived > 60 else min(600, self._retry_wait * 3)
                if not self._retry:
                    self._retry = GLib.timeout_add_seconds(self._retry_wait, self._remonitor)
                return
            if self._monitor_line_relevant(line):
                fly_open = self.flyout is not None and self.flyout.get_visible()
                recent = self._last_read_done and (GLib.get_monotonic_time() - self._last_read_done) < 1_000_000
                self.read_soon(400 if (recent and not fly_open) else 150)
            s.read_line_async(GLib.PRIORITY_DEFAULT, None, got)
        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, got)

    def _remonitor(self):
        self._retry = 0
        if self._alive:
            self._monitor()
            self.read()
        return False

    def read_soon(self, ms=150):
        if not self._read_timer:
            self._read_timer = GLib.timeout_add(ms, self._read_now)

    def _read_now(self):
        self._read_timer = 0
        self.read()
        return False

    def read(self):
        if self._reading:                           # one reader at a time; read once more after it
            self._again = True
            return
        try:
            p = run(["/bin/sh", "-c", READ])
        except GLib.Error:
            return
        self._reading = True

        def done(proc, res):
            self._reading = False
            try:
                _ok, out, _err = proc.communicate_utf8_finish(res)
            except GLib.Error:
                out = ""
            if not self._alive:
                return
            st = NetState.parse(out)
            for s in list(self._deleting):
                st.known.discard(s)
                for ap in st.aps:
                    if ap["ssid"] == s:
                        ap["known"] = False
            st.plane = airplane_state(st)
            self.net = st
            self._last_read_done = GLib.get_monotonic_time()
            self._draw()
            if self._again:
                self._again = False
                self.read_soon(50)
        p.communicate_utf8_async(None, None, done)

    def _draw(self):
        if not self.get_realized():
            return
        import look
        name = self.net.icon()
        vpn = self.net.vpn_active() if hasattr(self.net, "vpn_active") else False
        size = self.cfg["icon_size"]
        px = size * self.image.get_scale_factor()         # drawn at exactly the screen size (48 px at 200 %)
        import widgets
        code = widgets.glyphs_drawn(self.bar)
        drawn = (name, vpn, px, look.is_light(), code)
        if drawn != getattr(self, "_drawn", None):
            self._icon, self._drawn = name, drawn
            if code:
                # the user's approved SVG (icons/net/), or glyphs.network fallback; add VPN shield if active
                h = min(px, widgets.glyph_height(self.bar))
                pb = glyph_pixbuf(name, px, h, look.is_light())
                if pb is None:
                    import glyphs
                    pb = widgets.png_pixbuf(glyphs.network(px, name, look.is_light(), h))
            else:
                pb = icon_pixbuf(name, px)
            if pb is not None and vpn:
                pb = with_vpn_badge(pb, look.is_light())
            set_icon(self.image, pb, size, "network-wired-symbolic")
        self.set_tooltip_text("Copied local IP: %s" % getattr(self, "_copied_ip", None)
                              if getattr(self, "_copied_ip", None) else self.net.tooltip())
        if self.flyout is not None and self.flyout.get_visible():
            self.flyout.fill()

    # ---- the settings link: the Network Settings app (network.app, nfua-network) when it is
    # installed, else only when the Settings window really has the page of network.settings
    def app_argv(self, *args):
        """[command, *args] of the Network Settings app, or None when it is not installed."""
        name = self.cfg.get("app") or ""
        if not name:
            return None
        try:
            __import__("wire")                   # puts the common library on sys.path
            from nfua_common import apps as common_apps
            return common_apps.run_args(name, *args)
        except Exception:
            return None

    def check_settings(self):
        import power
        if self.app_argv("--page", "status") is not None:
            self.settings_ok = True
            return
        command = self.cfg.get("settings") or ""
        words = command.split()
        if not power.available(command):
            self.settings_ok = False
            return
        if "--page" not in words[:-1]:
            self.settings_ok = True
            return
        page = words[words.index("--page") + 1]
        try:
            p = run([words[0], "--list-pages"])
        except GLib.Error:
            self.settings_ok = False
            return

        def done(proc, res):
            try:
                _ok, out, _err = proc.communicate_utf8_finish(res)
            except GLib.Error:
                out = ""
            names = set()
            for ln in (out or "").split("\n"):
                if ln.startswith(" "):
                    names.add(ln.split()[0])
                    if "(also:" in ln:
                        names.update(x.strip() for x in ln.split("(also:")[1].rstrip(") ").split(","))
            self.settings_ok = page in names
            if self._alive and self.flyout is not None and self.flyout.get_visible():
                self.flyout.fill()
        p.communicate_utf8_async(None, None, done)

    def open_settings(self, page="status", refresh=False):
        """The Network Settings app on `page` (refresh: its --do refresh first: Troubleshoot
        problems), else the Settings window's network page."""
        Flyout.dismiss()
        argv = self.app_argv("--page", page)
        if argv is None:
            apps.spawn(self.cfg.get("settings"))
        elif refresh:
            apps.spawn(["/bin/sh", "-c", '"$0" --do refresh; exec "$0" --page "$1"', argv[0], page])
        else:
            apps.spawn(argv)

    # ---- actions (the only place anything is changed)
    def act(self, kind, *args, secret=None):
        """kind: disconnect IFACE | connect IFACE | wifi-connect SSID | wifi-connect-new SSID (+secret)
        | wifi-forget SSID | wifi on/off | airplane on/off."""
        self.last_action = [kind, *args]
        self.error = ""
        dry = os.environ.get("NFUA_TASKBAR_NET_DRYRUN")
        if dry:
            try:
                with open(dry, "a") as f:
                    f.write(" ".join([kind, *args]) + (" (password given)" if secret else "") + "\n")
            except OSError:
                pass
            if kind == "wifi-forget" and args:
                self._drop_known(args[0])
            self.read_soon()
            return
        if kind == "wifi-connect-new":
            self._connect_new(args[0], secret)
            return
        if kind == "wifi-forget":
            uuids = list(self.net.wifi_uuids.get(args[0], ()))
            self._drop_known(args[0])
            self._delete_profile(args[0], report_err=True, uuids=uuids)
            return
        if kind == "airplane":
            self._airplane(args[0] == "on")
            return
        argv = {"disconnect": ["nmcli", "device", "disconnect"], "connect": ["nmcli", "device", "connect"],
                "wifi-connect": ["nmcli", "device", "wifi", "connect"], "wifi": ["nmcli", "radio", "wifi"],
                "vpn-up": ["nmcli", "connection", "up"], "vpn-down": ["nmcli", "connection", "down"]}[kind] + list(args)
        try:
            p = run(argv, Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE)
        except GLib.Error as e:
            self._failed(e.message)
            return

        def done(proc, res):
            try:
                _ok, out, err = proc.communicate_utf8_finish(res)
            except GLib.Error:
                out, err = "", ""
            if not getattr(self, "_alive", True):
                return
            msg = (err or "").strip() or (out or "").strip()
            if proc.get_exit_status() != 0:
                if kind == "wifi-connect" and args and is_auth_error(msg):
                    self._auth_failed(args[0])
                    return
                self._failed(msg)
            self.read_soon()
        p.communicate_utf8_async(None, None, done)

    def _drop_known(self, ssid):
        self.net.known.discard(ssid)
        self.net.wifi_uuids.pop(ssid, None)
        for ap in self.net.aps:
            if ap["ssid"] == ssid:
                ap["known"] = False

    def _delete_profile(self, ssid, report_err=False, profile_path=None, uuids=None):
        if uuids is None:
            uuids = list(self.net.wifi_uuids.get(ssid, ()))
        else:
            uuids = list(uuids)
        if profile_path and profile_path != "/":
            try:
                bus = self._dbus_bus or Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
                self._dbus_bus = bus
                self._deleting.add(ssid)

                def db_done(b, r):
                    self._deleting.discard(ssid)
                    ok = False
                    try:
                        b.call_finish(r)
                        ok = True
                    except GLib.Error:
                        pass
                    if not ok and self._alive and uuids:
                        self._delete_profile(ssid, report_err=report_err)
                        return
                    if self._alive:
                        self.read_soon(50)

                bus.call("org.freedesktop.NetworkManager", profile_path,
                         "org.freedesktop.NetworkManager.Settings.Connection", "Delete",
                         None, None, Gio.DBusCallFlags.NONE, 10000, None, db_done)
                return
            except GLib.Error:
                self._deleting.discard(ssid)
        if uuids:
            cmd = ["nmcli", "connection", "delete", "uuid", *uuids]
        elif not self.net.has_uuids and report_err:
            cmd = ["nmcli", "connection", "delete", "id", ssid]
        else:
            return
        self._deleting.add(ssid)
        try:
            p = run(cmd, Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE)
        except GLib.Error as e:
            self._deleting.discard(ssid)
            if report_err:
                self._failed(e.message)
            return

        def done(proc, res):
            self._deleting.discard(ssid)
            try:
                _ok, out, err = proc.communicate_utf8_finish(res)
            except GLib.Error:
                out, err = "", ""
            if not self._alive:
                return
            if report_err and proc.get_exit_status() != 0:
                self._failed((err or "").strip() or (out or "").strip())
            self.read_soon(50)
        p.communicate_utf8_async(None, None, done)

    def _auth_failed(self, ssid, profile_path=None):
        """Remove a broken saved Wi-Fi profile and reopen the password prompt with a clean error."""
        if not self._alive:
            return
        uuids = list(self.net.wifi_uuids.get(ssid, ()))
        self._drop_known(ssid)
        self.error = AUTH_ERROR
        if self.flyout is not None and self.flyout.confirm is None and self.flyout.selected in (None, "wifi:" + ssid):
            self.flyout.selected = "wifi:" + ssid
            self.flyout.ask_password = ssid
        self._delete_profile(ssid, report_err=False, profile_path=profile_path, uuids=uuids)
        if self._alive and self.flyout is not None and self.flyout.get_visible():
            self.flyout.fill()
        self.read_soon()

    def _airplane(self, want, **kw):
        """Airplane mode through nfua_common.airplane on a worker thread (it runs rfkill / nmcli and
        waits); the result comes back to the UI thread. kw: the library's injection points (tests)."""
        if getattr(self, "_airplane_busy", False):
            return None
        self._airplane_busy = True

        def work():
            try:
                ok, _res = switch_airplane(want, **kw)
                err = "" if ok else "Airplane mode could not be turned %s" % ("on" if want else "off")
            except Exception as e:                   # nm.set / nm.all errors reach the caller
                err = str(e) or "That did not work"
            GLib.idle_add(finish, err)

        def finish(err):
            self._airplane_busy = False
            if not getattr(self, "_alive", True):
                return False
            if err:
                self._failed(err)
            self.read_soon()
            return False
        t = threading.Thread(target=work, name="airplane", daemon=True)
        t.start()
        return t

    def _failed(self, text):
        self.error = humanize_error(text)
        if self._alive and self.flyout is not None and self.flyout.get_visible():
            self.flyout.fill()

    def _device_active_conn(self, dev_path):
        """Return the D-Bus object path of the device's current ActiveConnection, or '' if unavailable."""
        if not dev_path or dev_path == "/" or self._dbus_bus is None:
            return ""
        try:
            ret = self._dbus_bus.call_sync(
                "org.freedesktop.NetworkManager", dev_path,
                "org.freedesktop.DBus.Properties", "Get",
                GLib.Variant("(ss)", ("org.freedesktop.NetworkManager.Device", "ActiveConnection")),
                GLib.VariantType("(v)"), Gio.DBusCallFlags.NONE, 1000, None,
            )
            val = ret.unpack()[0] if ret is not None else ""
            return val if isinstance(val, str) else ""
        except Exception:
            return ""

    def _on_new_active_state(self, _bus, _sender, path, _iface, _signal, params):
        if not self._alive or not self._pending_new:
            return
        pend = self._pending_new
        if pend.get("active") and path and path != pend["active"]:
            return
        state, reason = params.unpack()
        if state == 1:                               # ACTIVATING
            pend["seen_connecting"] = True
        elif state == 2:                             # ACTIVATED
            self._clear_pending_new()
        elif state == 4 and reason in (9, 10):       # DEACTIVATED: NO_SECRETS / LOGIN_FAILED
            ssid, prof = pend["ssid"], pend["profile"]
            self._clear_pending_new()
            self._auth_failed(ssid, profile_path=prof)

    def _on_new_dev_state(self, _bus, _sender, _path, _iface, _signal, params):
        if not self._alive or not self._pending_new:
            return
        new_st, old_st, reason = params.unpack()
        pend = self._pending_new
        if new_st in (40, 50):                       # PREPARE / CONFIG
            cur = self._device_active_conn(pend["dev"])
            if not pend["active"] or cur == pend["active"]:
                pend["seen_connecting"] = True
            return
        if new_st == 100:                            # ACTIVATED
            self._clear_pending_new()
            return
        if not pend["seen_connecting"]:
            return
        cur = self._device_active_conn(pend["dev"])
        if pend["active"] and cur not in (pend["active"], "/", ""):
            return
        if (new_st == 120 and reason in (7, 8, 9, 10)) or (
            new_st == 30 and old_st in (60, 120) and reason in (7, 9, 10)
        ):
            ssid, prof = pend["ssid"], pend["profile"]
            self._clear_pending_new()
            self._auth_failed(ssid, profile_path=prof)
        elif new_st == 120:                          # FAILED (non-auth, including reason 11 timeout)
            self._clear_pending_new()

    def _connect_new(self, ssid, secret):
        """A secured network without a saved profile: NetworkManager makes the profile itself from
        the access point; only the password is added (sent over D-Bus, never on a command line)."""
        self._clear_pending_new()
        ap = next((a for a in self.net.aps if a["ssid"] == ssid), None)
        dev = next((d for d in self.net.devices if ap and d["iface"] == ap["device"]), None)
        if ap is None or dev is None:
            self._failed("That network is gone")
            return
        settings = {}
        if secret:
            settings["802-11-wireless-security"] = {
                "key-mgmt": GLib.Variant("s", _key_mgmt(ap.get("security", ""))),
                "psk": GLib.Variant("s", secret),
                "psk-flags": GLib.Variant("u", 0),
            }
        try:
            bus = self._dbus_bus or Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            self._dbus_bus = bus
            bus.call("org.freedesktop.NetworkManager", "/org/freedesktop/NetworkManager",
                     "org.freedesktop.NetworkManager", "AddAndActivateConnection",
                     GLib.Variant("(a{sa{sv}}oo)", (settings, dev["path"], ap["path"])), None,
                     Gio.DBusCallFlags.NONE, 30000, None,
                     lambda b, r, s=ssid, dp=dev["path"], has_sec=bool(secret): self._new_done(b, r, s, dp, has_sec))
        except GLib.Error as e:
            if is_auth_error(e.message):
                self._auth_failed(ssid)
            else:
                self._failed(e.message)

    def _new_done(self, bus, res, ssid="", dev_path="", has_sec=False):
        try:
            ret = bus.call_finish(res)
        except GLib.Error as e:
            if not self._alive:
                return
            if ssid and is_auth_error(e.message):
                self._auth_failed(ssid)
                return
            self._failed(e.message)
            self.read_soon()
            return
        if not self._alive:
            return
        if has_sec and ssid and dev_path and ret is not None:
            vals = ret.unpack()
            prof = vals[0] if len(vals) >= 1 else None
            active_path = vals[1] if len(vals) >= 2 else ""
            bus_conn = self._dbus_bus or bus
            if prof and bus_conn is not None:
                self._clear_pending_new()
                self._dbus_bus = bus_conn
                self._pending_new = {
                    "ssid": ssid,
                    "dev": dev_path,
                    "profile": prof,
                    "active": active_path,
                    "seen_connecting": False,
                }
                self._dbus_sub = bus_conn.signal_subscribe(
                    "org.freedesktop.NetworkManager", "org.freedesktop.NetworkManager.Device",
                    "StateChanged", dev_path, None, Gio.DBusSignalFlags.NONE, self._on_new_dev_state)
                if active_path and active_path != "/":
                    self._dbus_active_sub = bus_conn.signal_subscribe(
                        "org.freedesktop.NetworkManager", "org.freedesktop.NetworkManager.Connection.Active",
                        "StateChanged", active_path, None, Gio.DBusSignalFlags.NONE, self._on_new_active_state)
                self._pending_timer = GLib.timeout_add_seconds(45, lambda: self._clear_pending_new() or False)
        self.read_soon()

    # ---- input
    def clicked(self, event):
        if event.button == 1:
            if self.flyout is not None and self.flyout.get_visible():
                self.flyout.close()
                return
            if self.flyout is None:
                self.flyout = NetFlyout(self)
            self.error = ""
            self.check_settings()
            self.read()
            self.flyout.open_above(self, "right")
        elif event.button == 3:
            menu = Gtk.Menu()
            menu.set_reserve_toggle_size(False)
            ip = self.local_ip()
            if self.app_argv("--page", "status") is not None:      # status rows + the adapters
                menu.append(menu_item("Troubleshoot problems", lambda: self.open_settings("status", refresh=True)))
                menu.append(menu_item("Open Network & Internet settings", lambda: self.open_settings("status")))
                menu.append(menu_item("Network connections", lambda: self.open_settings("adapters")))
            elif self.settings_ok:
                menu.append(menu_item("Open Network & Internet settings", self.open_settings))
            if menu.get_children() or ip:
                if menu.get_children():
                    menu.append(Gtk.SeparatorMenuItem())
                copy_it = menu_item("Copy local IP", (lambda ip=ip: self.copy_local_ip(ip)) if ip else None,
                                    enabled=bool(ip))
                copy_it.set_tooltip_text("Copy %s to clipboard" % ip if ip else "No active local IPv4 address")
                menu.append(copy_it)
                popup_menu(menu, self, event)
            else:                                    # nothing of its own to offer: the bar's menu
                self.bar.context_menu(self, event)


# ------------------------------------------------------------------------------------------
class ListCell(Cell):
    """A row (or a row's button) of the network list: the wheel goes on to the list's scrolled window
    (a plain Cell keeps every wheel turn for itself)."""

    def _scroll(self, _w, _ev):
        return False


class NetFlyout(Flyout):
    WIDTH = 360

    def __init__(self, part):
        super().__init__(part, "net-flyout")
        self.part = part
        self.selected = None           # id of the expanded row
        self.confirm = None            # (text, action) waiting for Yes / No
        self.ask_password = None       # ssid whose password is being typed
        self._timer = 0
        self._rows = []
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.box.set_size_request(self.WIDTH, -1)
        self.add(self.box)
        self.scroll = None             # the list of networks (scrolls when it would not fit the screen)
        self.entry = None
        self.on_closed = self._closed
        self.connect("destroy", lambda *_: self._closed())

    def open_above(self, anchor, align="center", grab=True):
        self.selected = self.confirm = self.ask_password = None
        self.fill()
        super().open_above(anchor, align, grab)
        if self.part.net.wifi_hw and not self._timer:      # signal strength, only while open
            self._timer = GLib.timeout_add_seconds(5, self._tick)

    def _tick(self):
        self.part.read()
        return True

    def _closed(self):
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    # ---- building
    @staticmethod
    def _label(text, *classes, wrap=False):
        lab = Gtk.Label(label=text, xalign=0)
        if wrap:
            lab.set_line_wrap(True)
            lab.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
            lab.set_max_width_chars(36)
        else:
            lab.set_ellipsize(Pango.EllipsizeMode.END)
            lab.set_max_width_chars(34)
        for c in classes:
            lab.get_style_context().add_class(c)
        return lab

    def _button(self, text, callback, name):
        b = ListCell("net-button", on_click=lambda _c, ev: ev.button == 1 and callback())
        b.add(Gtk.Label(label=text))
        b.name = name
        return b

    def _row_click(self, row, ev, rid, on_menu):
        if ev.button == 1:
            self._select(rid)
        elif ev.button == 3 and on_menu is not None:
            on_menu(row, ev)

    def _row(self, rid, icon, title, sub, on_menu=None):
        row = ListCell("net-row", on_click=lambda c, ev: self._row_click(c, ev, rid, on_menu))
        row.rid, row.title, row.sub, row.buttons, row.note = rid, title, sub, [], None
        row.set_class("selected", self.selected == rid)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        img = Gtk.Image()
        img.set_valign(Gtk.Align.START)
        set_icon(img, icon_pixbuf(icon, 24 * img.get_scale_factor()), 24)
        row.icon = icon
        line.pack_start(img, False, False, 0)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text.pack_start(self._label(title, "title"), False, False, 0)
        text.pack_start(self._label(sub, "dim"), False, False, 0)
        line.pack_start(text, True, True, 0)
        outer.pack_start(line, False, False, 0)
        row.extra = outer
        row.add(outer)
        self._rows.append(row)
        return row

    def _buttons(self, row, *buttons):
        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        line.set_halign(Gtk.Align.END)
        line.set_margin_top(12)
        for b in buttons:
            line.pack_start(b, False, False, 0)
            row.buttons.append(b)
        row.extra.pack_start(line, False, False, 0)

    def _note(self, row, text):
        lab = self._label(text, "note", wrap=True)
        lab.set_margin_top(10)
        row.note = text
        row.extra.pack_start(lab, False, False, 0)

    def fill(self):
        part, net = self.part, self.part.net
        typed = self.entry.get_text() if self.entry is not None else ""
        offset = self.scroll.get_vadjustment().get_value() if self.scroll is not None else 0.0
        for child in self.box.get_children():
            child.destroy()
        self.scroll = None
        self._rows, self.vpn_cards, self.entry = [], [], None
        self.tiles, self.link = {}, None
        lst = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        lst.get_style_context().add_class("net-list")
        ids = set()
        for d in net.shown_devices():
            rid = "eth:" + d["iface"]
            ids.add(rid)
            up = net.up(d)
            word = ("Connected" if net.internet() else "No internet") if up else \
                "Connecting" if d["state"].startswith("connecting") else \
                "Disconnecting" if d["state"].startswith("deactivating") else "Not connected"
            icon = ("wired" if net.internet() else "wired-warn") if up else "disconnected"
            row = self._row(rid, icon, d["connection"] or "Ethernet (%s)" % d["iface"], "Ethernet — " + word)
            if self.selected == rid:
                self._expand(row, up, lambda d=d: part.act("disconnect", d["iface"]),
                             lambda d=d: part.act("connect", d["iface"]), busy=net.busy(d))
            lst.pack_start(row, False, False, 0)
        shown_in_row = False
        if net.wifi_hw and net.wifi_on:
            for ap in net.aps:
                rid = "wifi:" + ap["ssid"]
                ids.add(rid)
                word = ("Connected" if net.internet() else "No internet") if ap["active"] else \
                    ("Secured" if ap["secure"] else "Open")
                if ap["active"] and ap["secure"]:
                    word += ", secured"
                icon = "wifi-%d%s" % (bars(ap["signal"]), "-lock" if ap["secure"] else "")
                on_menu = (lambda w, ev, ap=ap: self._row_menu(w, ev, ap)) if ap["known"] else None
                row = self._row(rid, icon, ap["ssid"], word, on_menu=on_menu)
                row.signal = ap["signal"]
                if self.selected == rid:
                    dev = next((d for d in net.devices if d["iface"] == ap["device"]), None)
                    if self.ask_password == ap["ssid"] and not ap["active"]:
                        self._password(row, ap, typed, error=part.error)
                        shown_in_row = bool(part.error)
                    else:
                        forget = (lambda ap=ap: self._forget(ap)) if ap["known"] else None
                        self._expand(row, ap["active"],
                                     lambda ap=ap: part.act("disconnect", ap["device"]),
                                     lambda ap=ap: self._connect(ap), busy=bool(dev and net.busy(dev)),
                                     forget=forget)
                lst.pack_start(row, False, False, 0)
        if not self._rows:
            text = "No information from NetworkManager" if not net.ok else \
                "Wi-Fi is turned off" if net.wifi_hw and not net.wifi_on else \
                "Ethernet cable unplugged" if not net.wifi_hw else "No networks found"
            empty = self._label(text, "dim", "net-empty")
            lst.pack_start(empty, False, False, 0)
        if self.selected is not None and self.selected not in ids:      # that network is gone
            self.selected = self.confirm = self.ask_password = None
        self.empty_text = None if self._rows else text
        # the list scrolls once it would not fit the screen (40 networks are far taller than a
        # 1080 px work area); a short list is exactly as before: no scroll bar, no frame
        self.scroll = Gtk.ScrolledWindow()
        self.scroll.get_style_context().add_class("net-scroll")
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroll.set_shadow_type(Gtk.ShadowType.NONE)
        self.scroll.set_propagate_natural_height(True)
        view = Gtk.Viewport()
        view.set_shadow_type(Gtk.ShadowType.NONE)
        view.add(lst)
        self.scroll.add(view)
        self.box.pack_start(self.scroll, False, False, 0)
        if part.error and not shown_in_row:
            err = self._label(part.error, "net-error", wrap=True)
            self.box.pack_start(err, False, False, 0)
        if self.confirm and not self.selected:           # asked by a tile
            ask = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            ask.get_style_context().add_class("net-ask")
            holder = Cell("net-row", "selected")
            holder.rid, holder.title, holder.sub, holder.buttons, holder.note = "ask", "", "", [], None
            holder.extra = ask
            holder.add(ask)
            self._ask(holder)
            self._rows.append(holder)
            self.box.pack_start(holder, False, False, 0)
        if net.vpns:
            import look
            line = Gtk.Box()
            line.get_style_context().add_class("line")
            self.box.pack_start(line, False, False, 0)
            sec = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            sec.get_style_context().add_class("net-vpn-section")
            for v in net.vpns:
                card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                card.get_style_context().add_class("net-vpn-card")
                if v["active"]:
                    card.get_style_context().add_class("on")
                img = Gtk.Image()
                set_icon(img, _vpn_icon_pixbuf(16 * img.get_scale_factor(), v["active"], look.is_light()), 16)
                card.pack_start(img, False, False, 0)
                txt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
                t_lbl = self._label(v["name"], "title")
                t_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                txt.pack_start(t_lbl, False, False, 0)
                kind_lbl = "WireGuard" if v["type"] == "wireguard" else "VPN"
                sub_text = ("Connecting..." if v["state"] == "activating" else
                            "Disconnecting..." if v["state"] == "deactivating" else
                            "%s — Connected" % kind_lbl if v["active"] else kind_lbl)
                s_lbl = self._label(sub_text, "dim")
                s_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                txt.pack_start(s_lbl, False, False, 0)
                card.pack_start(txt, True, True, 0)
                ref = v["uuid"] or v["name"]
                btn = ListCell("net-button", "net-vpn-btn",
                               on_click=(lambda _c, ev, a=v["active"], r=ref:
                                         ev.button == 1 and part.act("vpn-down" if a else "vpn-up", r)))
                btn.set_valign(Gtk.Align.CENTER)
                btn.set_sensitive(not v["busy"])
                btn.add(Gtk.Label(label="Disconnect" if v["active"] else "Connect"))
                card.pack_end(btn, False, False, 0)
                card._vpn = v
                card._btn = btn
                self.vpn_cards.append(card)
                sec.pack_start(card, False, False, 0)
            self.box.pack_start(sec, False, False, 0)
        if part.settings_ok:
            line = Gtk.Box()
            line.get_style_context().add_class("line")
            self.box.pack_start(line, False, False, 0)
            self.link = Cell("net-link", on_click=lambda _c, ev: ev.button == 1 and part.open_settings("status"))
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            text.pack_start(self._label("Network & Internet settings", "link"), False, False, 0)
            text.pack_start(self._label("Change settings, such as making a connection metered.", "dim"), False, False, 0)
            self.link.add(text)
            self.box.pack_start(self.link, False, False, 0)
        if net.wifi_hw:
            tiles = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            tiles.get_style_context().add_class("net-tiles")
            for name, label, icon, on, cb in (
                    ("wifi", "Wi-Fi", "wifi-4", net.wifi_on, self._toggle_wifi),
                    ("airplane", "Airplane mode", "airplane", net.airplane(), self._toggle_airplane)):
                t = Cell("net-tile", on_click=lambda _c, ev, cb=cb, page=name: self._tile_click(ev, cb, page))
                t.set_class("on", on)
                t.on = on
                inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
                img = Gtk.Image()
                img.set_halign(Gtk.Align.START)
                set_icon(img, icon_pixbuf(icon, 16 * img.get_scale_factor()), 16)
                inner.pack_start(img, False, False, 0)
                inner.pack_end(self._label(label), False, False, 0)
                t.add(inner)
                t.set_size_request(86, 64)
                tiles.pack_start(t, False, False, 0)
                self.tiles[name] = t
            self.box.pack_start(tiles, False, False, 0)
        self.box.show_all()
        self._fit_list(lst, offset)
        if self.entry is not None:
            self.entry.grab_focus()
            self.entry.set_position(-1)
        self.refit()

    def room(self):
        """Logical px the flyout may be high: its monitor less the bar (a side bar takes no height)."""
        import widgets
        _mx, _my, _mw, mh = widgets.monitor_rect(self.part)
        rect, edge = widgets.BAR.get("rect"), widgets.BAR.get("edge", "bottom")
        return mh - (rect[3] if rect and edge in ("bottom", "top") else 0)

    def _fit_list(self, lst, offset):
        """The list's height cap: what the screen leaves after the flyout's other lines. The scroll
        position stays where it was across the refills of the 5 s signal update and the clicks."""
        if self.scroll is None:
            return
        other = self.box.get_preferred_height()[1] - lst.get_preferred_height()[1]
        cap = max(120, self.room() - other)
        if lst.get_preferred_height()[1] > cap:
            self.scroll.set_max_content_height(cap)
        if offset:
            adj = self.scroll.get_vadjustment()
            GLib.idle_add(lambda: self.scroll is not None and self.scroll.get_vadjustment() is adj
                          and adj.set_value(min(offset, max(0.0, adj.get_upper() - adj.get_page_size()))) and False)

    def _tile_click(self, ev, toggle, page):
        """A quick tile: click = switch; right click = "Go to Settings" (that page of the
        Network Settings app, when it is installed)."""
        if ev.button == 1:
            toggle()
        elif ev.button == 3 and self.part.app_argv("--page", page) is not None:
            menu = Gtk.Menu()
            menu.set_reserve_toggle_size(False)
            menu.append(menu_item("Go to Settings", lambda: self.part.open_settings(page)))
            popup_menu(menu, self.tiles.get(page) or self, ev)

    def _row_menu(self, row, ev, ap):
        if not ap["known"]:
            return
        menu = Gtk.Menu()
        menu.set_reserve_toggle_size(False)
        menu.append(menu_item("Forget", lambda ap=ap: self._forget(ap)))
        popup_menu(menu, row, ev)

    def _expand(self, row, connected, disconnect, connect, busy=False, forget=None):
        if self.confirm:
            self._ask(row)
        elif busy:
            pass
        elif connected:
            btns = [self._button("Disconnect", lambda: self._disconnect(disconnect), "disconnect")]
            if forget is not None:
                btns.append(self._button("Forget", forget, "forget"))
            self._buttons(row, *btns)
        else:
            btns = [self._button("Connect", lambda: self._done(connect), "connect")]
            if forget is not None:
                btns.append(self._button("Forget", forget, "forget"))
            self._buttons(row, *btns)

    def _ask(self, row):
        text, action = self.confirm
        self._note(row, text)
        self._buttons(row, self._button("Disconnect anyway", lambda: self._done(action), "yes"),
                      self._button("Cancel", self._cancel, "no"))

    def _password(self, row, ap, typed, error=""):
        if error:
            lab = self._label(error, "net-error", wrap=True)
            lab.set_margin_top(10)
            row.note = error
            row.extra.pack_start(lab, False, False, 0)
        self.entry = Gtk.Entry()
        self.entry.set_visibility(False)
        self.entry.set_placeholder_text("Enter the network security key")
        self.entry.set_max_length(63)
        self.entry.set_text(typed)
        self.entry.set_margin_top(12)
        self.entry.connect("activate", lambda *_: self._send_password(ap))
        row.extra.pack_start(self.entry, False, False, 0)
        self._buttons(row, self._button("Next", lambda: self._send_password(ap), "next"),
                      self._button("Cancel", self._cancel, "no"))

    # ---- what the clicks do
    def _select(self, rid):
        if rid == self.selected:
            return
        self.selected, self.confirm, self.ask_password = rid, None, None
        self.part.error = ""
        self.fill()

    def _cancel(self):
        self.confirm = self.ask_password = None
        self.fill()

    def _done(self, action):
        self.confirm = self.ask_password = None
        action()
        self.fill()

    def _guard(self, cuts_off, action):
        """Run `action`, or ask first when it would take the only active connection down."""
        if cuts_off and len(self.part.net.active()) <= 1:
            self.confirm = (LAST_ONE, action)
            self.fill()
        else:
            self._done(action)

    def _disconnect(self, action):
        self._guard(True, action)

    def _forget(self, ap):
        self.selected = "wifi:" + ap["ssid"]
        self.ask_password = None
        self._guard(ap["active"], lambda: self.part.act("wifi-forget", ap["ssid"]))

    def _connect(self, ap):
        if ap["secure"] and not ap["known"]:
            self.ask_password = ap["ssid"]
            self.fill()
        elif ap["known"]:
            self._done(lambda: self.part.act("wifi-connect", ap["ssid"]))
        else:
            self._done(lambda: self.part.act("wifi-connect-new", ap["ssid"]))

    def _send_password(self, ap):
        secret = self.entry.get_text() if self.entry is not None else ""
        if len(secret) < 8:
            return
        self.part.error = ""
        self.entry.set_text("")
        self._done(lambda: self.part.act("wifi-connect-new", ap["ssid"], secret=secret))

    def _wifi_carries_all(self):
        act = self.part.net.active()
        return bool(act) and all(d["type"] == "wifi" for d in act)

    def _toggle_wifi(self):
        self.selected = None
        on = self.part.net.wifi_on
        self._guard(on and self._wifi_carries_all(), lambda: self.part.act("wifi", "off" if on else "on"))

    def _toggle_airplane(self):
        self.selected = None
        on = self.part.net.airplane()
        self._guard(not on and self._wifi_carries_all(), lambda: self.part.act("airplane", "off" if on else "on"))

    def _key(self, _w, ev):
        if ev.keyval == Gdk.KEY_Escape and (self.confirm or self.ask_password):
            self._cancel()
            return True
        return super()._key(_w, ev)

    def state(self):
        adj = self.scroll.get_vadjustment() if self.scroll is not None else None
        return {"rect": screen_rect(self),
                "list": None if adj is None else {"rect": screen_rect(self.scroll), "max": self.scroll.get_max_content_height(),
                                                  "scroll": adj.get_value(), "upper": adj.get_upper(), "page": adj.get_page_size(),
                                                  "bar": self.scroll.get_vscrollbar().get_visible() and adj.get_upper() > adj.get_page_size()},
                "rows": [{"id": r.rid, "title": r.title, "sub": r.sub, "icon": getattr(r, "icon", None),
                          "selected": r.has_class("selected"), "rect": screen_rect(r), "note": r.note,
                          "buttons": {b.name: screen_rect(b) for b in r.buttons}} for r in self._rows],
                "empty": self.empty_text, "selected": self.selected, "asking": bool(self.confirm),
                "password": screen_rect(self.entry) if self.entry is not None else None,
                "password_typed": len(self.entry.get_text()) if self.entry is not None else 0,
                "link": screen_rect(self.link) if self.link is not None else None,
                "vpn_cards": [{"name": c._vpn["name"], "type": c._vpn["type"], "uuid": c._vpn["uuid"],
                               "active": c._vpn["active"], "busy": c._vpn["busy"],
                               "rect": screen_rect(c), "button": screen_rect(c._btn)}
                              for c in getattr(self, "vpn_cards", ())],
                "tiles": {n: {"rect": screen_rect(t), "on": t.on} for n, t in self.tiles.items()}}
