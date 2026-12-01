"""Media players (MPRIS) for the panel's "now playing" card.  No Qt: Gio sync calls, run in
the daemon's worker threads only while the panel is open.

    players()            [{"bus", "name", "status", "title", "artist", "art", "can_next",
                           "can_prev", "can_play"}], playing ones first
    command(bus, what)   what = PlayPause | Next | Previous | Raise
    art_file(url)        local path of a cover (file:// as is, http(s) fetched once into
                         ~/.cache/nfua/actioncenter/art/, max 3 MB), '' if none

Test stub (NFUA_AC_STUB=<dir>): players come from <dir>/media.json, commands are appended
to <dir>/actions.log.
"""

import hashlib
import json
import os
import time
import urllib.request

STUB = os.environ.get("NFUA_AC_STUB") or ""
PREFIX = "org.mpris.MediaPlayer2."
OPATH = "/org/mpris/MediaPlayer2"
ART_DIR = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"),
                       "nfua", "actioncenter", "art")
_bus = None


def _conn():
    global _bus
    if _bus is None:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
        _bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    return _bus


def _call(dest, iface, method, args=None, timeout=700):
    from gi.repository import Gio, GLib
    v = _conn().call_sync(dest, OPATH if dest.startswith(PREFIX) else "/org/freedesktop/DBus", iface, method,
                          args, None, Gio.DBusCallFlags.NO_AUTO_START, timeout, None)
    return v.unpack() if v is not None else ()


def players():
    if STUB:
        try:
            with open(os.path.join(STUB, "media.json")) as f:
                return json.load(f)
        except (OSError, ValueError):
            return []
    from gi.repository import GLib
    out = []
    try:
        names = _call("org.freedesktop.DBus", "org.freedesktop.DBus", "ListNames")[0]
    except Exception:
        return []
    for n in names:
        if not n.startswith(PREFIX):
            continue
        try:
            p = _call(n, "org.freedesktop.DBus.Properties", "GetAll",
                      GLib.Variant("(s)", ("org.mpris.MediaPlayer2.Player",)))[0]
        except Exception:
            continue
        md = p.get("Metadata") or {}
        title = str(md.get("xesam:title") or "")
        artist = md.get("xesam:artist") or ""
        if isinstance(artist, (list, tuple)):
            artist = ", ".join(str(a) for a in artist)
        status = str(p.get("PlaybackStatus") or "Stopped")
        if not title and status == "Stopped":
            continue                              # an idle browser: nothing to show
        if status != "Playing" and not artist and ".chrom" in n:
            continue                              # a paused clip on some web page, not music
        try:
            ident = _call(n, "org.freedesktop.DBus.Properties", "Get",
                          GLib.Variant("(ss)", ("org.mpris.MediaPlayer2", "Identity")))[0]
        except Exception:
            ident = n[len(PREFIX):].split(".")[0].capitalize()
        out.append({"bus": n, "name": str(ident), "status": status, "title": title or str(ident),
                    "artist": str(artist), "art": str(md.get("mpris:artUrl") or ""),
                    "can_next": bool(p.get("CanGoNext")), "can_prev": bool(p.get("CanGoPrevious")),
                    "can_play": bool(p.get("CanPlay") or p.get("CanPause"))})
    out.sort(key=lambda d: (d["status"] != "Playing", d["status"] != "Paused", d["name"]))
    return out


def command(bus, what):
    if STUB:
        with open(os.path.join(STUB, "actions.log"), "a") as f:
            f.write(time.strftime("%T ") + f"media {what} {bus}\n")
        return True
    if what not in ("PlayPause", "Next", "Previous", "Raise") or not bus.startswith(PREFIX):
        return False
    iface = "org.mpris.MediaPlayer2" if what == "Raise" else "org.mpris.MediaPlayer2.Player"
    try:
        _call(bus, iface, what)
        return True
    except Exception:
        return False


def art_file(url):
    if not url:
        return ""
    if url.startswith("file://"):
        p = urllib.request.url2pathname(url[7:])
        return p if os.path.isfile(p) else ""
    if url.startswith("/"):
        return url if os.path.isfile(url) else ""
    if not url.startswith(("http://", "https://")) or STUB:
        return ""
    os.makedirs(ART_DIR, exist_ok=True)
    path = os.path.join(ART_DIR, hashlib.sha1(url.encode()).hexdigest()[:20])
    if os.path.isfile(path):
        return path
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}),
                                    timeout=3) as r:
            data = r.read(3 << 20)
        with open(path + ".tmp", "wb") as f:
            f.write(data)
        os.replace(path + ".tmp", path)
        old = sorted((os.path.join(ART_DIR, n) for n in os.listdir(ART_DIR)), key=os.path.getmtime)
        for p in old[:-40]:                       # keep the newest 40 covers
            os.unlink(p)
        return path
    except Exception:
        return ""
