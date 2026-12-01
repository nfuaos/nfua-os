"""Tray settings: shared back end of the "Notification Area Icons" window (no Qt).

The tray itself belongs to the taskbar: ../nfua-taskbar while it runs (tasktray.py), else
xfce4-panel's Status Tray (xfcetray.py, the taskbar's undo path).  This module picks that back end,
lists the StatusNotifier items that are registered, finds the desktop entry of the app behind each
one and keeps this project's own small record of every icon ever seen (config.json).

Choices ("Select which icons appear on the taskbar"):
    app icons      show   = icon on the bar
                   notify = icon in the ^ overflow
    system icons   show / off (a part of the bar, or a panel plugin, switched on or off)
"""

import json
import os
import re
import time

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

HOME = os.path.expanduser("~")


def lib():
    """Put the shared library on sys.path when present via $NFUA_COMMON or beside this folder."""
    import sys
    here = os.path.dirname(os.path.realpath(__file__))
    for cand in (
        os.environ.get("NFUA_COMMON"),
        os.path.join(os.path.dirname(here), "nfua-common"),
    ):
        if cand and os.path.isfile(os.path.join(cand, "nfua_common", "__init__.py")):
            if cand not in sys.path:
                sys.path.insert(0, cand)
            return cand
    return None


lib()
from nfua_common import apps, legacy, paths  # noqa: E402

APP = "tray"
_OLD_NAMES = apps.names("nfua-tray", "folder")[1:]
_CFG_BASE = os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config")
OLD_CONF_DIR = os.path.join(_CFG_BASE, _OLD_NAMES[0]) if _OLD_NAMES else ""
_OWN_DIR = legacy.getenv("NFUA_TRAY_CONFIG_DIR")   # tests: their own
CONF_DIR = _OWN_DIR or paths.config_dir(APP)
CONFIG = os.path.join(CONF_DIR, "config.json")
_FOLDER = {}


def migrated_ok():
    return os.path.lexists(os.path.join(CONF_DIR, paths.MARK))


def migrate_folder():
    """~/.config/<old name> (before the rename) copied to ~/.config/nfua/tray once, file for file
    (nfua_common.paths.migrate; install.py --files then renames the old one <old>.migrated-<date>).
    A test's own folder is never migrated. Runs once per process."""
    if not _FOLDER:
        if _OWN_DIR:
            _FOLDER.update(done=False, why="own folder")
        elif not OLD_CONF_DIR:
            _FOLDER.update(done=False, why="no legacy folder")
        else:
            try:
                _FOLDER.update(paths.migrate(APP, OLD_CONF_DIR))
            except (OSError, RuntimeError) as e:          # the next start tries again
                _FOLDER.update(done=False, why="failed: %s" % e)
    return _FOLDER

_bus = None


def bus():
    global _bus
    if _bus is None:
        _bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    return _bus


def call(name, path, iface, method, args=None, reply=None, timeout=3000):
    v = bus().call_sync(name, path, iface, method, args,
                        GLib.VariantType.new(reply) if reply else None,
                        Gio.DBusCallFlags.NO_AUTO_START, timeout, None)
    return v.unpack() if v is not None else None


def has_owner(name):
    try:
        return bool(call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                         "NameHasOwner", GLib.Variant("(s)", (name,)), "(b)")[0])
    except GLib.Error:
        return False


def pid_of(name):
    try:
        return int(call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                        "GetConnectionUnixProcessID", GLib.Variant("(s)", (name,)), "(u)")[0])
    except GLib.Error:
        return 0


# ------------------------------------------------------------------ the tray's owner
class TrayUnavailable(Exception):
    pass


def backend():
    """The user's own taskbar (nfua-taskbar) while it runs, else xfce4-panel."""
    import tasktray
    if tasktray.running():
        return tasktray
    import xfcetray
    return xfcetray


def system_icons():
    return backend().SYSTEM_ICONS


def system_icons_for(state):
    """The same for a state already read: no question to the bus (the window's thread uses this)."""
    import tasktray
    import xfcetray
    return tasktray.SYSTEM_ICONS if state and state.get("backend") == "nfua-taskbar" else xfcetray.SYSTEM_ICONS


def app_gone(app):
    """A recorded tray app that can't come back: its program and its menu entry are both gone
    (removed package)."""
    exe = app.get("exe") or ""
    did = app.get("desktop")
    return bool(exe) and not os.path.exists(exe) and not (did and find_desktop(did))


def tray_state():
    """Live state from the taskbar (or xfce4-panel); None when neither answers."""
    import xfcetray
    try:
        return backend().state()
    except xfcetray.XfceUnavailable:
        return None


def tray_write(state=None, **keys):
    """Apply changes live (shown / hidden / order lists, hideNew, extra).  Returns True when
    xfce4-panel must reload for a system-icon change (never with nfua-taskbar)."""
    import xfcetray
    try:
        if state and state.get("backend") == "nfua-taskbar":
            import tasktray
            return tasktray.write(state, **keys)
        back = backend()
        return back.write(state or back.state(), **keys)
    except xfcetray.XfceUnavailable as e:
        raise TrayUnavailable(str(e)) from e


def set_choice(state, item_id, choice, system=False):
    """Return the key changes (dict for tray_write) that give ``item_id`` the ``choice``."""
    if system:                                      # bar parts / panel plugins: only on / off
        extra = [x for x in state["extra"] if x != item_id]
        if choice != "off":
            extra.append(item_id)
        return {"extra": extra} if set(extra) != set(state["extra"]) else {}
    shown = [x for x in state["shown"] if x != item_id]
    hidden = [x for x in state["hidden"] if x != item_id]
    ch = {}
    if choice == "show":
        shown.append(item_id)
    elif choice in ("notify", "overflow"):
        hidden.append(item_id)
    if shown != state["shown"]:
        ch["shown"] = shown
    if hidden != state["hidden"]:
        ch["hidden"] = hidden
    return ch


def choice_of(state, item_id, system=False):
    if system:
        return "show" if item_id in state["extra"] else "off"
    if item_id in state["shown"]:
        return "show"
    if item_id in state["hidden"] or state.get("hideNew"):
        return "notify"               # a new icon goes to the overflow the moment it appears
    return "auto"


# ------------------------------------------------------------------ StatusNotifier items
def registered_items():
    try:
        v = call("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher", "org.freedesktop.DBus.Properties",
                 "Get", GLib.Variant("(ss)", ("org.kde.StatusNotifierWatcher", "RegisteredStatusNotifierItems")),
                 "(v)")
        return list(v[0])
    except GLib.Error:
        return []


def split_entry(entry):
    if "/" in entry:
        svc, _, path = entry.partition("/")
        return svc, "/" + path
    return entry, "/StatusNotifierItem"


WANTED = ("Id", "Title", "Status", "IconName", "IconThemePath")      # short texts, taken as they are


def _pick_pixmap(v, want=64):
    """[(w, h, bytes)] with the one picture of an a(iiay) value closest to `want` px. Only that
    picture's bytes are copied (once, as bytes): unpacking a program's whole picture list into
    Python numbers took seconds for a big icon."""
    best = None
    for i in range(v.n_children()):
        c = v.get_child_value(i)
        w, h = c.get_child_value(0).get_int32(), c.get_child_value(1).get_int32()
        if w <= 0 or h <= 0 or c.get_child_value(2).n_children() < w * h * 4:
            continue
        score = abs(w - want) + (0 if w >= want else 1000)
        if best is None or score < best[0]:
            best = (score, w, h, c)
    if best is None:
        return []
    return [(best[1], best[2], bytes(best[3].get_child_value(2).get_data_as_bytes().get_data()))]


def sni_props(entry, timeout=1500):
    """What the window needs to know of one tray item, or None when its program does not answer
    within `timeout` ms: WANTED, the ToolTip's title (as ToolTip = ("", [], title, "")) and the
    best IconPixmap. One GetAll call (not every program answers single Gets); of the answer only
    these are looked at. BLOCKS: call it from a worker thread, never from the window's thread."""
    svc, path = split_entry(entry)
    try:
        reply = bus().call_sync(svc, path, "org.freedesktop.DBus.Properties", "GetAll",
                                GLib.Variant("(s)", ("org.kde.StatusNotifierItem",)),
                                GLib.VariantType.new("(a{sv})"), Gio.DBusCallFlags.NO_AUTO_START, timeout, None)
    except GLib.Error:
        return None
    props = {}
    table = reply.get_child_value(0)
    for i in range(table.n_children()):
        pair = table.get_child_value(i)
        key, val = pair.get_child_value(0).get_string(), pair.get_child_value(1).get_variant()
        kind = val.get_type_string()
        if key in WANTED and kind == "s":
            props[key] = val.get_string()
        elif key == "IconPixmap" and kind == "a(iiay)":
            props[key] = _pick_pixmap(val)
        elif key == "ToolTip" and kind == "(sa(iiay)ss)":
            props[key] = ("", [], val.get_child_value(2).get_string(), "")
    props["_service"] = svc
    props["_path"] = path
    props["_pid"] = pid_of(svc)
    return props


def best_pixmap(pixmaps, want=64):
    """(w, h, ARGB32 big-endian bytes) closest to ``want`` px from an SNI IconPixmap list."""
    best = None
    for w, h, data in pixmaps or []:
        if w <= 0 or h <= 0 or len(data) < w * h * 4:
            continue
        score = abs(w - want) + (0 if w >= want else 1000)
        if best is None or score < best[0]:
            best = (score, w, h, bytes(data))
    return best[1:] if best else None


def item_title(props, desktop_name=None):
    t = props.get("Title") or ""
    tip = props.get("ToolTip")
    if not t and tip and len(tip) >= 3:
        t = tip[2] or ""
    return (t or desktop_name or props.get("Id") or "?").strip()


# ------------------------------------------------------------------ desktop entries
APP_DIRS = [os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local/share"), "applications")] + \
    [os.path.join(d, "applications") for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
AUTOSTART = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config"), "autostart")


def find_desktop(desktop_id):
    for d in APP_DIRS + [AUTOSTART]:
        p = os.path.join(d, desktop_id + ".desktop")
        if os.path.isfile(p):
            return p
    return None


_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,199}$")


def safe_id(name):
    """A tray id that can be a desktop entry's name (no path parts, no spaces)."""
    return bool(name) and bool(_SAFE_ID.match(name))


def desktop_icon_for(item_id):
    """The Icon= of the menu (or autostart) entry named like the tray id, or None. For icons
    that bring no picture of their own the window can show (old-style XEmbed icons)."""
    if not safe_id(item_id):
        return None
    p = find_desktop(item_id)
    return (read_desktop(p).get("Icon") or None) if p else None


def read_desktop(path):
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            sec = None
            for line in f:
                line = line.strip()
                if line.startswith("["):
                    sec = line
                    continue
                if sec == "[Desktop Entry]" and "=" in line:
                    k, _, v = line.partition("=")
                    out.setdefault(k.strip(), v.strip())
    except OSError:
        pass
    return out


def _unescape(s):
    return re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), s)


_SKIP = ("python3", "python", "bash", "sh", "env", "flatpak", "exec", "perl", "node")
_SKIP_RE = re.compile(r"^(python|pypy|perl|ruby|node)[0-9.]*$")


def _proc_keys(pid):
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            argv = [x.decode(errors="replace") for x in f.read().split(b"\0") if x]
        exe = os.readlink(f"/proc/{pid}/exe")
    except OSError:
        return set()
    keys = {os.path.basename(x) for x in argv[:3] if x and not x.startswith("-")} | {os.path.basename(exe)}
    keys |= {x for x in argv[:3] if "/" in x}
    return {k for k in keys if k and k not in _SKIP and not _SKIP_RE.match(k)}


def _exec_matches(path, pid):
    """The desktop entry really starts this process (an app started from a terminal sits in the
    terminal's unit, so the unit name alone is not enough)."""
    ex = read_desktop(path).get("Exec", "")
    toks = [t.strip('"') for t in ex.split() if t and not t.startswith("%") and "=" not in t]
    toks = [t for t in toks if os.path.basename(t) not in _SKIP and not _SKIP_RE.match(os.path.basename(t)) and not t.startswith("-")]
    if not toks:
        return False
    keys = _proc_keys(pid)
    return any(t in keys or os.path.basename(t) in keys for t in toks)


def desktop_for_pid(pid):
    """Desktop id of the app that runs ``pid``: from its systemd unit (app-<id>@....service /
    app-<id>-<n>.scope) when that entry's Exec matches the process, else by
    matching the command line to the Exec= lines of all menu entries."""
    if not pid:
        return None
    try:
        with open(f"/proc/{pid}/cgroup") as f:
            cg = f.read()
    except OSError:
        cg = ""
    m = re.search(r"/app-([^/]+?)(?:@[^/]*)?\.service\s*$", cg, re.M) or \
        re.search(r"/app-([^/]+?)-[0-9a-f]+\.scope\s*$", cg, re.M)
    if m:
        did = _unescape(m.group(1))
        cands = [did]
        if "-" in did:                       # app-<launcher>-<id> form
            cands.append(did.split("-", 1)[1])
        for c in cands:
            for alt in ("net.local." + c, c):   # prefer the menu entry over the autostart file
                p = find_desktop(alt)
                if p and _exec_matches(p, pid) and not p.startswith(AUTOSTART):
                    return alt
            p = find_desktop(c)
            if p and _exec_matches(p, pid):
                return c
    if not _proc_keys(pid):
        return None
    for d in APP_DIRS:
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            if n.endswith(".desktop") and _exec_matches(os.path.join(d, n), pid):
                return n[:-8]
    return None


# ------------------------------------------------------------------ own record of icons
def load_config():
    migrate_folder()
    try:
        with open(CONFIG) as f:
            c = json.load(f)
        if isinstance(c, dict):
            c.setdefault("apps", {})
            return c
    except (OSError, ValueError):
        pass
    return {"apps": {}}


def save_config(c):
    migrate_folder()
    os.makedirs(CONF_DIR, exist_ok=True)
    tmp = f"{CONFIG}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(c, f, indent=1, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, CONFIG)


def record(c, props):
    """Remember an SNI (id, title, icon, desktop entry, exe). Returns the app record."""
    sid = props.get("Id") or ""
    app = c["apps"].setdefault(sid, {"first_seen": int(time.time())})
    pid = props.get("_pid") or 0
    if pid and not app.get("desktop"):
        did = desktop_for_pid(pid)
        if did:
            app["desktop"] = did
    if pid:
        try:
            app["exe"] = os.readlink(f"/proc/{pid}/exe")
        except OSError:
            pass
    dname = None
    if app.get("desktop"):
        de = read_desktop(find_desktop(app["desktop"]) or "")
        dname = de.get("Name")
        if de.get("Icon"):
            app["desktop_icon"] = de["Icon"]
        if dname:
            app["desktop_name"] = dname
    app["title"] = item_title(props, dname)
    if props.get("IconName"):
        app["icon"] = props["IconName"]
    if props.get("IconThemePath"):
        app["icon_path"] = props["IconThemePath"]
    app["last_seen"] = int(time.time())
    return app
