"""The tray on xfce4-panel's own systray plugin (used when nfua-taskbar is not running).

xfce4-panel 4.20's systray keeps, in xfconf (channel xfce4-panel, /plugins/plugin-N/...):
    known-items          SNI ids in display order (new ones are put in front)
    hidden-items         SNI ids shown only after the overflow arrow is clicked
    known-legacy-items   XEmbed icons (by WM class name), display order
    hidden-legacy-items
    hide-new-items       bool: every new item starts hidden ("new icons go to the overflow")
All of these apply LIVE (the plugin listens to xfconf).  Here XEmbed icons are named "legacy:<name>"
so both kinds fit the generic shown/hidden lists of traycore.

"System icons" on XFCE are panel plugins (volume, keyboard layout, power, clock, the Action Center
button).  Adding or removing one changes /panels/panel-N/plugin-ids, which xfce4-panel reads only at
start, so that needs `xfce4-panel -r` (the taskbar reloads for about a second).
"""

import os
import subprocess

from gi.repository import GLib

CHANNEL = "xfce4-panel"
LEGACY = "legacy:"

# system icons = panel plugins, in the bar's order left→right after the tray
SYSTEM_ICONS = {
    "xfce:pulseaudio": ("Volume", "symbol.volume-3"),
    "xfce:xkb": ("Input indicator", "symbol.keyboard"),
    "xfce:power-manager-plugin": ("Power", "symbol.battery"),
    "xfce:clock": ("Clock (Xfce)", "symbol.date-time"),
    "xfce:solarclock": ("Sunrise / sunset clock", "symbol.brightness"),
    "xfce:actioncenter": ("Action Center", "nfua:actioncenter"),
}
ORDER = ["systray", "pulseaudio", "xkb", "power-manager-plugin", "clock", "solarclock", "actioncenter", "showdesktop"]
_APPS = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))     # the shell's programs, next to this one
def _ac_command():
    import traycore
    traycore.lib()
    from nfua_common import apps
    return os.path.join(apps.folder("nfua-actioncenter") or os.path.join(_APPS, "nfua-actioncenter"), "xfce", "panel-button")


def _genmon_kinds():
    import traycore
    traycore.lib()
    from nfua_common import apps
    kinds = {n: "actioncenter" for n in apps.names("nfua-actioncenter", "folder")}
    kinds["solar-clock"] = "solarclock"
    return kinds


AC_COMMAND = _ac_command()
SOLAR_COMMAND = os.path.join(_APPS, "solar-clock", "xfce", "solarclock.py")
# genmon plugins that are really one of our own panel items, by their command
GENMON_KINDS = _genmon_kinds()
# settings a freshly added plugin gets
NEW_PLUGIN_PROPS = {
    "xkb": {"display-type": ("i", 1), "display-name": ("i", 0), "display-scale": ("i", 50),
            "show-notifications": ("b", False)},
    "clock": {"mode": ("u", 2), "digital-layout": ("u", 1), "digital-time-format": ("s", "%H:%M"),
              "digital-date-format": ("s", "%d.%m.%Y")},
    "actioncenter": {"command": ("s", AC_COMMAND), "update-period": ("i", 60000), "use-label": ("b", False),
                     "enable-single-row": ("b", True), "font": ("s", lambda: _panel_font())},
    "solarclock": {"command": ("s", SOLAR_COMMAND), "update-period": ("i", 10000), "use-label": ("b", False),
                   "font": ("s", lambda: _panel_font())},
}


def _panel_font():
    """The panel label font: the UI font by its role (nfua_common.fonts), at 10 pt."""
    _tc()                                   # puts the library on sys.path
    from nfua_common import fonts
    return "%s 10" % (fonts.family("ui") or "Sans")


class XfceUnavailable(Exception):
    pass


def _tc():
    import traycore
    return traycore


# ------------------------------------------------------------------ xfconf over D-Bus
def _xf(method, args, reply):
    tc = _tc()
    try:
        return tc.call("org.xfce.Xfconf", "/org/xfce/Xfconf", "org.xfce.Xfconf", method, args, reply)
    except GLib.Error as e:
        raise XfceUnavailable(str(e)) from e


def _plain(v):
    if isinstance(v, GLib.Variant):
        v = v.unpack()
    if isinstance(v, list):
        return [_plain(x) for x in v]
    return v


def get_all(prefix="/"):
    r = _xf("GetAllProperties", GLib.Variant("(ss)", (CHANNEL, prefix)), "(a{sv})")[0]
    return {k: _plain(v) for k, v in r.items()}


def set_prop(prop, value, vtype="s"):
    """vtype: s/b/i/u, or 'as'/'ai' for arrays (an empty array resets the property)."""
    if vtype.startswith("a"):
        if not value:
            return reset(prop)
        v = GLib.Variant("av", [GLib.Variant(vtype[1:], x) for x in value])
    else:
        v = GLib.Variant(vtype, value)
    _xf("SetProperty", GLib.Variant("(ssv)", (CHANNEL, prop, v)), None)


def reset(prop, recursive=False):
    _xf("ResetProperty", GLib.Variant("(ssb)", (CHANNEL, prop, recursive)), None)


def running():
    tc = _tc()
    return tc.has_owner("org.xfce.Panel") and tc.has_owner("org.xfce.Xfconf")


# ------------------------------------------------------------------ panel model
def _plugins(allp):
    """{id: plugin type} for every /plugins/plugin-N, and the Action Center genmon marked as such."""
    out = {}
    for k, v in allp.items():
        parts = k.split("/")
        if len(parts) == 3 and parts[1] == "plugins" and parts[2].startswith("plugin-"):
            try:
                pid = int(parts[2][7:])
            except ValueError:
                continue
            t = str(v)
            if t == "genmon":
                cmd = str(allp.get(f"{k}/command", ""))
                for needle, kind in GENMON_KINDS.items():
                    if needle in cmd:
                        t = kind
            out[pid] = t
    return out


def _panel_with_systray(allp, plugins):
    for k, v in allp.items():
        if k.startswith("/panels/panel-") and k.endswith("/plugin-ids"):
            ids = [int(x) for x in (v or [])]
            if any(plugins.get(i) == "systray" for i in ids):
                return k, ids
    return None, []


def state():
    if not running():
        raise XfceUnavailable("xfce4-panel is not running")
    allp = get_all("/")
    plugins = _plugins(allp)
    pkey, ids = _panel_with_systray(allp, plugins)
    tray = next((i for i in ids if plugins.get(i) == "systray"), None)
    if tray is None:
        raise XfceUnavailable("no Status Tray plugin on the panel")
    base = f"/plugins/plugin-{tray}"
    lst = lambda k: [str(x) for x in (allp.get(f"{base}/{k}") or [])]  # noqa: E731
    known, hidden = lst("known-items"), lst("hidden-items")
    lknown, lhidden = lst("known-legacy-items"), lst("hidden-legacy-items")
    allk = known + [LEGACY + x for x in lknown]
    allh = [x for x in hidden] + [LEGACY + x for x in lhidden]
    present = ["xfce:" + plugins[i] for i in ids if plugins.get(i) in [o for o in ORDER]]
    return {"kind": "xfce", "live": True, "known": allk, "hidden": allh,
            "shown": [x for x in allk if x not in allh], "extra": present, "showAll": False,
            "hideNew": bool(allp.get(f"{base}/hide-new-items", False)), "tray": tray, "panel_key": pkey,
            "plugin_ids": ids, "plugins": plugins}


def write(st, **keys):
    """Apply generic changes (shown/hidden/order lists, hideNew, extra) to xfconf.
    Returns True when the panel has to reload (plugin list changed) — the caller decides."""
    base = f"/plugins/plugin-{st['tray']}"
    if "hidden" in keys or "shown" in keys:
        hidden = list(keys.get("hidden", st["hidden"]))
        if "shown" in keys:
            hidden = [x for x in hidden if x not in keys["shown"]]
        set_prop(f"{base}/hidden-items", [x for x in hidden if not x.startswith(LEGACY)], "as")
        set_prop(f"{base}/hidden-legacy-items", [x[len(LEGACY):] for x in hidden if x.startswith(LEGACY)], "as")
    if "order" in keys:
        order = [x for x in keys["order"]]
        rest = [x for x in st["known"] if x not in order]
        full = order + rest
        set_prop(f"{base}/known-items", [x for x in full if not x.startswith(LEGACY)], "as")
        set_prop(f"{base}/known-legacy-items", [x[len(LEGACY):] for x in full if x.startswith(LEGACY)], "as")
    if "hideNew" in keys:
        set_prop(f"{base}/hide-new-items", bool(keys["hideNew"]), "b")
    if "extra" in keys:
        return set_plugins(st, keys["extra"])
    return False


def set_plugins(st, wanted):
    """Turn panel plugins (system icons) on/off. Returns True if the plugin list changed."""
    wanted = {w[5:] for w in wanted if w.startswith("xfce:")}
    ids = list(st["plugin_ids"])
    plugins = st["plugins"]
    changed = False
    # remove
    for i in list(ids):
        t = plugins.get(i)
        if t in ORDER and t not in ("systray", "showdesktop") and t not in wanted:
            ids.remove(i)
            reset(f"/plugins/plugin-{i}", recursive=True)
            changed = True
    # add, in the bar's order
    present = {plugins.get(i) for i in ids}
    for t in ORDER:
        if t in wanted and t not in present:
            nid = max(list(plugins) + [0]) + 1
            plugins[nid] = t
            set_prop(f"/plugins/plugin-{nid}", "genmon" if t in GENMON_KINDS.values() else t, "s")
            for k, (vt, v) in NEW_PLUGIN_PROPS.get(t, {}).items():
                set_prop(f"/plugins/plugin-{nid}/{k}", v() if callable(v) else v, vt)
            pos = 0
            for j, i in enumerate(ids):
                if plugins.get(i) in ORDER and ORDER.index(plugins[i]) < ORDER.index(t):
                    pos = j + 1
            ids.insert(pos, nid)
            present.add(t)
            changed = True
    if changed:
        set_prop(st["panel_key"], ids, "ai")
    return changed


def reload_panel():
    import traycore
    traycore.lib()
    from nfua_common import legacy
    extra = (legacy.getenv("NFUA_TRAY_PANEL_ARGS", "") or "").split()      # tests: --disable-wm-check
    subprocess.Popen(["xfce4-panel", "-r"] + extra, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
