"""The tray on the user's own taskbar (../nfua-taskbar), used under Xfce while it runs.

The taskbar keeps the tray layout itself (its config.json: tray.shown, tray.order, tray.new_icons)
and has drag-and-drop on the bar; this back end lets the "Notification Area Icons" window show and
change the same thing.  It talks to the running taskbar over D-Bus (its application actions):
    Status     -> everything it shows, as JSON (what `nfua-taskbar --status` prints; the hook
                  `io.github.nfuaos.Taskbar.Hooks.Status` on the same object, not an action)
    tray-set   -> {"shown": [...], "order": [...], "new_icons": "overflow"|"bar"}, applied at once
    items-set  -> the list of bar parts, for turning a system icon on or off (the bar rebuilds)
It gives the same state dict and write() as xfcetray (kind "xfce": icons can be reordered, system
icons are only on/off), so app.py needs nothing special.  When the taskbar is not running,
traycore falls back to xfcetray (xfce4-panel).
"""
import json
import os

from gi.repository import GLib

from xfcetray import XfceUnavailable

# The taskbar's bus name (its wire.py).
_OWN_ID = os.environ.get("NFUA_TASKBAR_APP_ID")
APP_ID = _OWN_ID or "io.github.nfuaos.Taskbar"


def _names():
    """(bus name, object path, hooks interface) of the running taskbar."""
    return APP_ID, "/" + APP_ID.replace(".", "/"), APP_ID + ".Hooks"

# system icons = parts of the bar that can be switched on and off here (NFUA slot / glyph ids)
SYSTEM_ICONS = {
    "bar:network": ("Network", "symbol.ethernet"),
    "bar:volume": ("Volume", "symbol.volume-3"),
    "bar:layout": ("Input indicator", "symbol.keyboard"),
    "bar:clock": ("Clock (time and date)", "symbol.date-time"),
    "bar:solarclock": ("Sunrise / sunset clock", "symbol.brightness"),
    "bar:actioncenter": ("Action Center", "nfua:actioncenter"),
}
# where a part goes when it is switched on (left to right)
ORDER = ["start", "tasks", "tray", "network", "volume", "layout", "clock", "solarclock", "actioncenter", "peek"]


def _tc():
    import traycore
    return traycore


def running():
    return _tc().has_owner(APP_ID)


def _action(name, param):
    try:
        bus, path, _hooks = _names()
        _tc().call(bus, path, "org.gtk.Actions", "Activate",
                   GLib.Variant("(sava{sv})", (name, [param], {})), None, timeout=10000)
    except GLib.Error as e:
        raise XfceUnavailable(str(e)) from e


def _dump():
    """What the taskbar shows, straight from its `Status` hook (no file in between)."""
    try:
        name, path, hooks = _names()
        text = _tc().call(name, path, hooks, "Status", None, "(s)", timeout=10000)[0]
        return json.loads(text)
    except (GLib.Error, ValueError) as e:
        raise XfceUnavailable("no answer from the taskbar: %s" % e) from e


def state():
    if not running():
        raise XfceUnavailable("the taskbar is not running")
    bar = _dump()
    tray = bar.get("tray")
    if not isinstance(tray, dict) or "cfg_order" not in tray:
        raise XfceUnavailable("the taskbar has no tray part (or is an older version)")
    known = list(tray["cfg_order"])
    for x in tray["cfg_shown"]:
        if x not in known:
            known.append(x)
    shown = [x for x in known if x in tray["cfg_shown"]]
    hidden = [x for x in known if x not in tray["cfg_shown"]]
    present = ["bar:" + n for n in bar.get("items", []) if "bar:" + n in SYSTEM_ICONS]
    # the icons on the tray right now (bar and overflow), StatusNotifier and old-style XEmbed ones
    # alike: an XEmbed icon is no StatusNotifier item, the window learns it is running only here
    on_tray = [x for x in list(tray.get("shown") or []) + list(tray.get("hidden") or []) if isinstance(x, str)]
    xe = tray.get("xembed") if isinstance(tray.get("xembed"), dict) else {}
    xembed = {i["id"]: (i.get("title") or i["id"]) for i in xe.get("icons") or []
              if isinstance(i, dict) and isinstance(i.get("id"), str)}
    return {"kind": "xfce", "backend": "nfua-taskbar", "live": True, "known": known, "hidden": hidden,
            "shown": shown, "extra": present, "showAll": False, "running": on_tray, "xembed": xembed,
            "hideNew": tray.get("new_icons", "bar") == "overflow",
            "items": list(bar.get("items", [])), "available": list(bar.get("available", []))}


def write(st, **keys):
    """Apply generic changes (shown / hidden / order lists, hideNew, extra).  Always returns False:
    the taskbar applies everything itself, nothing has to be reloaded by the caller."""
    req = {}
    if "shown" in keys or "hidden" in keys or "order" in keys:
        shown = list(keys.get("shown", st["shown"]))
        hidden = list(keys.get("hidden", st["hidden"]))
        if "shown" in keys:
            hidden = [x for x in hidden if x not in shown]
        if "hidden" in keys:
            shown = [x for x in shown if x not in hidden]
        base = list(keys["order"]) + [x for x in st["known"] if x not in keys["order"]] \
            if "order" in keys else list(st["known"])
        keep = set(shown) | set(hidden)                  # an id in neither list is forgotten
        order = [x for x in base if x in keep] + [x for x in shown + hidden if x not in base]
        req["shown"], req["order"] = shown, order
    if "hideNew" in keys:
        req["new_icons"] = "overflow" if keys["hideNew"] else "bar"
    if req:
        _action("tray-set", GLib.Variant("s", json.dumps(req)))
    if "extra" in keys:
        wanted = {w[4:] for w in keys["extra"] if w.startswith("bar:")}
        ours = {k[4:] for k in SYSTEM_ICONS}
        items = [n for n in st["items"] if n not in ours or n in wanted]
        for name in ORDER:
            if name in wanted and name not in items and name in st.get("available", ORDER):
                pos = 0
                for j, have in enumerate(items):
                    if have in ORDER and ORDER.index(have) < ORDER.index(name):
                        pos = j + 1
                items.insert(pos, name)
        if items != st["items"]:
            _action("items-set", GLib.Variant("s", json.dumps(items)))
    return False
