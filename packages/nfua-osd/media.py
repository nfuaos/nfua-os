"""Media players over MPRIS for the wide panel (no Qt; Gio calls, run in a worker thread).

    current()            the player to show, or None:
                         {"bus", "name", "status", "title", "artist", "art", "can_prev",
                          "can_next", "can_play"}  (Playing first, then Paused)
    target()             the player the media keys act on: current(), else the first player
                         on the bus at all (a stopped one, one without a title), else None
    command(bus, what)   what = PlayPause | Previous | Next | Stop | Pause | Play

Stand-in for tests: NFUA_OSD_MEDIA_STUB=<dir> reads <dir>/media.json (a list of such dicts)
and appends every command to <dir>/actions.log; the bus is never asked then."""

import json
import os
import time

STUB = os.environ.get("NFUA_OSD_MEDIA_STUB") or ""
PREFIX = "org.mpris.MediaPlayer2."
OPATH = "/org/mpris/MediaPlayer2"
_bus = None


def _conn():
    global _bus
    if _bus is None:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
        _bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    return _bus


def _call(dest, path, iface, method, args=None, timeout=500):
    from gi.repository import Gio
    return _conn().call_sync(dest, path, iface, method, args, None,
                             Gio.DBusCallFlags.NO_AUTO_START, timeout, None).unpack()


def _text(v):
    if isinstance(v, (list, tuple)):
        return ", ".join(str(a) for a in v if a)
    return str(v or "")


def players(everyone=False):
    """The MPRIS players with something to show; EVERYONE: also stopped ones and those without
    a title (the media keys' fallback)."""
    if STUB:
        try:
            with open(os.path.join(STUB, "media.json")) as f:
                out = json.load(f)
        except (OSError, ValueError):
            return []
        return [p for p in out if isinstance(p, dict) and
                (everyone or (p.get("status") != "Stopped" and p.get("title")))]
    from gi.repository import GLib
    try:
        names = _call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                      "ListNames")[0]
    except Exception:
        return []
    out = []
    for n in names:
        if not n.startswith(PREFIX):
            continue
        try:
            p = _call(n, OPATH, "org.freedesktop.DBus.Properties", "GetAll",
                      GLib.Variant("(s)", ("org.mpris.MediaPlayer2.Player",)))[0]
        except Exception:
            continue
        md = p.get("Metadata") or {}
        status = str(p.get("PlaybackStatus") or "Stopped")
        title = _text(md.get("xesam:title"))
        if not everyone and (status == "Stopped" or not title):
            continue
        try:
            ident = str(_call(n, OPATH, "org.freedesktop.DBus.Properties", "Get",
                              GLib.Variant("(ss)", ("org.mpris.MediaPlayer2", "Identity")))[0])
        except Exception:
            ident = n[len(PREFIX):].split(".")[0].capitalize()
        out.append({"bus": n, "name": ident, "status": status, "title": title,
                    "artist": _text(md.get("xesam:artist")), "art": str(md.get("mpris:artUrl") or ""),
                    "can_prev": bool(p.get("CanGoPrevious")), "can_next": bool(p.get("CanGoNext")),
                    "can_play": bool(p.get("CanPlay") or p.get("CanPause"))})
    return out


def current():
    ps = [p for p in players() if p.get("status") in ("Playing", "Paused") and p.get("title")]
    ps.sort(key=lambda d: d.get("status") != "Playing")
    return ps[0] if ps else None


def target():
    """The player the media keys act on (see the module text), or None."""
    return current() or next(iter(players(everyone=True)), None)


METHODS = ("PlayPause", "Previous", "Next", "Stop", "Pause", "Play")


def command(bus, what):
    if what not in METHODS:
        return False
    if STUB:
        with open(os.path.join(STUB, "actions.log"), "a") as f:
            f.write("%s %s %s\n" % (time.strftime("%T"), what, bus))
        return True
    if not bus.startswith(PREFIX):
        return False
    try:
        _call(bus, OPATH, "org.mpris.MediaPlayer2.Player", what)
        return True
    except Exception:
        return False


def art_path(url):
    """A local cover file (file:// only: Chrome and mpv write theirs to /tmp), else ''."""
    if url.startswith("file://"):
        from urllib.parse import unquote
        path = unquote(url[7:])
        return path if os.path.isfile(path) else ""
    return ""
