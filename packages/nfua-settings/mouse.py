"""Mouse settings: the reader and the writers behind Devices > Mouse and Mouse Properties. No Qt.

Where each setting lives on this PC and how it is changed (full table: SETTINGS-MAP.md, "Mouse"):
  left-handed        libinput "Left Handed Enabled" of every mouse; xfconf pointers
                     /<device>/Properties/libinput_Left_Handed_Enabled (xfsettingsd: login, hotplug)
  speed, precision   libinput "Accel Speed" / "Accel Profile Enabled"; xfconf pointers (the same way)
                     AND ~/.config/mouse-flat-guard.conf, because ~/.local/bin/mouse-flat-guard puts
                     its wanted values back whenever a device changes
  double-click       xfconf xsettings /Net/DoubleClickTime; qt6ct.conf [Interface] double_click_interval
  wheel              nfua-scroll (patched X input driver + its helper; since 2026-11-16, replaces
                     imwheel): lines per notch, the switch, once-per-notch with a modifier, the
                     per-app rules; read with `nfua-scroll --status`, changed with --set / --enable /
                     --disable (the helper takes a change over at once)
  pointer location   xfconf accessibility /FindCursor (xfsettingsd starts xfce4-find-cursor on Ctrl)
  cursor theme/size  xfconf xsettings /Gtk/CursorThemeName, /Gtk/CursorThemeSize; ~/.xsessionrc
                     XCURSOR_THEME / XCURSOR_SIZE; gtk-3.0 / gtk-4.0 settings.ini, ~/.gtkrc-2.0;
                     ~/.icons/default/index.theme; now also xrdb, the root window's cursor and the
                     environment of programs started over D-Bus / systemd

Before the first change one backup of every file and xfconf value touched is kept in
~/.local/share/nfua/settings/backup/mouse-<date>/ (manifest.json); restore() puts it all back.
Every tool is found on PATH; in a test run (NFUA_SETTINGS_CALLS set) a tool outside the sandbox is
refused, and NFUA_SETTINGS_MOUSE_READONLY=1 refuses every write.
"""
import datetime
import json
import os
import re
import shlex
import shutil
import signal
import time

import store
import xcursor

HERE = os.path.dirname(os.path.realpath(__file__))
SPEED_PROP, PROFILE_PROP, LEFT_PROP = "libinput Accel Speed", "libinput Accel Profile Enabled", "libinput Left Handed Enabled"
NOTCHES = 11                       # pointer speed slider: 1 .. 11, 6 in the middle
DCLICK_MIN, DCLICK_MAX = 200, 900  # double-click range in ms (fast .. slow)
WHEEL_MIN, WHEEL_MAX = 1, 10       # nfua-scroll's range of lines per notch
WHEEL_RULES_MAX = 32
# the wheel helper's own default rules (`nfua-scroll --keys`); File Explorer legacy + current window classes.
# Used only for "Restore defaults": the user's stored rules are never rewritten.
WHEEL_DEFAULT_RULES = ["^(%s)$=2" % "|".join(reversed(store.names("nfua-explorer"))), "cs2|steam_app=leave", "mpv=leave"]
SIZE_MIN, SIZE_MAX = 8, 256

XSESSIONRC = lambda: store.home(".xsessionrc")                                  # noqa: E731
GTK3_SETTINGS = lambda: store.config_home("gtk-3.0", "settings.ini")            # noqa: E731
GTK_FILES = lambda: [GTK3_SETTINGS(),                                           # noqa: E731
                     store.config_home("gtk-4.0", "settings.ini"), store.home(".gtkrc-2.0")]
DEFAULT_THEME = lambda: store.home(".icons", "default", "index.theme")          # noqa: E731
QT6CT = lambda: store.config_home("qt6ct", "qt6ct.conf")                        # noqa: E731
GUARD = lambda: store.home(".local", "bin", "mouse-flat-guard")                 # noqa: E731
GUARD_CONF = lambda: store.config_home("mouse-flat-guard.conf")                 # noqa: E731
GUARD_NEW = os.path.join(HERE, "system", "mouse-flat-guard")
GUARD_MARK = "mouse-flat-guard.conf"


class MouseError(Exception):
    pass


# ------------------------------------------------------------------ tools
def _tool(name):
    p = store.which(name)
    if not p:
        raise MouseError("%s is not installed" % name)
    w = os.environ.get("W") if os.environ.get("NFUA_SETTINGS_CALLS") else None
    if w and not os.path.realpath(p).startswith(os.path.realpath(w) + os.sep):
        raise MouseError("test run: the real %s is never used" % p)
    return p


def _writable():
    if os.environ.get("NFUA_SETTINGS_MOUSE_READONLY"):
        raise MouseError("read-only run: nothing is changed")


def primary_paste_gate():
    """None, or why middle-click paste may not be changed (full-control rule: an automation session only reads;
    a sandboxed test with stand-in xfconf-query and sandbox settings.ini may write when its own env is clean)."""
    import netedit
    xf = store.which("xfconf-query")
    sb = netedit.sandboxed(xf, GTK3_SETTINGS()) if xf else False
    return netedit.session_gate("middle-click paste is changed", sandbox=sb)


def _run(cmd, env=None, timeout=8):
    return store.run_split(cmd, timeout=timeout, env=env)


# ------------------------------------------------------------------ xfconf
def _xf(args):
    return _run([_tool("xfconf-query")] + args, env=dict(os.environ, LC_ALL="C"), timeout=6)


def xf_get(channel, prop):
    """Text of a value, a list of texts for an array, None when not set."""
    rc, out, _err = _xf(["-c", channel, "-p", prop])
    if rc != 0:
        return None
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    if lines and lines[0].startswith("Value is an array"):
        return lines[1:]
    return out.strip()


def xf_list(channel):
    rc, out, _err = _xf(["-c", channel, "-l"])
    return out.split() if rc == 0 else []


def xf_set(channel, prop, kind, value):
    _writable()
    if kind == "ints":
        args = []
        for v in value:
            args += ["-t", "int", "-s", str(int(v))]
    elif kind == "bool":
        args = ["-t", "bool", "-s", "true" if value else "false"]
    elif kind == "double":
        args = ["-t", "double", "-s", "%.6f" % float(value)]
    elif kind == "int":
        args = ["-t", "int", "-s", str(int(value))]
    else:
        args = ["-t", "string", "-s", str(value)]
    rc, out, err = _xf(["-c", channel, "-p", prop, "-n"] + args)
    if rc != 0:
        raise MouseError("xfconf %s %s could not be set (%s)" % (channel, prop, (err or out or "exit %s" % rc).splitlines()[-1]))


def xf_reset(channel, prop):
    _writable()
    _xf(["-c", channel, "-p", prop, "-r"])


def _num(text, default=0.0):
    try:
        return float(str(text).replace(",", "."))
    except (TypeError, ValueError):
        return default


def xf_name(device_name):
    """A device's name in the pointers channel (the rule of xfce4-settings: letters and digits
    stay, a space becomes _, everything else is dropped)."""
    return "".join(c if (c.isascii() and c.isalnum()) else "_" for c in device_name if (c.isascii() and c.isalnum()) or c == " ")


def known_pointer_names():
    """Devices that already have saved properties in the pointers channel."""
    out = []
    for p in xf_list("pointers"):
        m = re.match(r"^/([^/]+)/Properties/", p)
        if m and m.group(1) not in out:
            out.append(m.group(1))
    return out


# ------------------------------------------------------------------ xinput
# a pointer line of `xinput list`: an attached one ("↳ … [slave  pointer  (2)]") or a FLOATING one ("∼ … [floating
# slave]": what X makes of a device whose "Device Enabled" is 0). Without the floating form a touchpad switched
# off here vanished from Settings for good, with no way to switch it back on (H-27).
DEVICE_LINE = re.compile(r"(?:↳|∼)\s*(.*?)\s*\tid=(\d+)\s*\[(slave\s+pointer|floating\s+slave)")
# a floating slave can also be a keyboard: it counts as a pointer only with one of these (X's pointer acceleration,
# libinput's pointer speed, libinput's tapping)
POINTER_PROPS = ("Device Accel Profile", "libinput Accel Speed", "libinput Tapping Enabled")


def devices():
    """Pointer devices: [{"id", "name", "props": {name: text}, "floating": bool}] (the XTEST pointer left out).
    "floating" = switched off ("Device Enabled" 0): still listed, so it can be switched on again."""
    rc, out, err = _run([_tool("xinput"), "list"])
    if rc != 0:
        raise MouseError("xinput list failed (%s)" % ((err or out).splitlines() or ["exit %s" % rc])[-1])
    devs = []
    for line in out.splitlines():
        m = DEVICE_LINE.search(line)
        if not m or "XTEST" in m.group(1):
            continue
        floating = m.group(3).startswith("floating")
        rc2, text, _e = _run([_tool("xinput"), "list-props", m.group(2)])
        props = {}
        if rc2 == 0:
            for ln in text.splitlines():
                pm = re.match(r"^\s+(.+?) \(\d+\):\s*(.*)$", ln)
                if pm:
                    props[pm.group(1)] = pm.group(2).strip()
        if floating and not any(p in props for p in POINTER_PROPS):
            continue                    # a switched-off keyboard (or a device whose properties could not be read)
        devs.append({"id": m.group(2), "name": m.group(1), "props": props, "floating": floating})
    return devs


def _set_prop(dev, prop, values):
    _writable()
    rc, out, err = _run([_tool("xinput"), "set-prop", dev["id"], prop] + [str(v) for v in values])
    if rc != 0:
        raise MouseError("%s: %s could not be set (%s)" % (dev["name"], prop, ((err or out).splitlines() or ["exit %s" % rc])[-1]))


# ------------------------------------------------------------------ speed <-> 11 notches
def speed_to_notch(speed):
    return max(1, min(NOTCHES, int(round(float(speed) * 5)) + 6))


def notch_to_speed(notch):
    return (max(1, min(NOTCHES, int(notch))) - 6) / 5.0


# ------------------------------------------------------------------ the guard
def guard_state():
    path = GUARD()
    text = _text(path)
    return {"installed": bool(text), "config": GUARD_MARK in text, "pids": _guard_pids()}


def _guard_pids():
    path, out = GUARD(), []
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return out
    for p in pids:
        try:
            if os.stat("/proc/" + p).st_uid != os.getuid():
                continue
            with open("/proc/%s/cmdline" % p, "rb") as f:
                argv = f.read().split(b"\0")
        except OSError:
            continue
        if path.encode() in argv and os.path.basename(argv[0]) in (b"bash", b"sh", path.encode()):
            out.append(int(p))
    return out


def guard_conf():
    """(profile text "0 1 0"|"1 0 0", speed) the guard is told to keep; None without a file."""
    text = _text(GUARD_CONF())
    p = re.search(r"^profile=(.*)$", text, re.M)
    s = re.search(r"^speed=(.*)$", text, re.M)
    if not (p and s):
        return None
    return p.group(1).strip(), _num(s.group(1))


def _guard_tell(bk, speed, adaptive):
    """Make the guard keep the new values (else it puts flat / 0 back within a second)."""
    g = guard_state()
    if not g["installed"]:
        return ""
    restart = False
    if not g["config"]:
        bk.keep_file(GUARD())
        with open(GUARD_NEW, encoding="utf-8") as f:
            store.atomic_write(GUARD(), f.read())
        os.chmod(GUARD(), 0o755)
        restart = True
    bk.keep_file(GUARD_CONF())
    store.atomic_write(GUARD_CONF(), "# written by Mouse Properties (nfua-settings); read by ~/.local/bin/mouse-flat-guard\n"
                                     "profile=%s\nspeed=%.6f\n" % ("1 0 0" if adaptive else "0 1 0", speed))
    return _guard_wake(g["pids"], restart)


def _guard_wake(pids, restart):
    if not pids:
        return "The speed guard is not running; the values are kept by Xfce's own settings."
    if not restart:
        for pid in pids:
            try:
                os.kill(pid, signal.SIGUSR1)
            except OSError:
                pass
        return ""
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    end = time.time() + 3
    while time.time() < end and any(p in _guard_pids() for p in pids):
        time.sleep(0.1)
    for pid in pids:
        if pid in _guard_pids():
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    if not store.spawn([GUARD()]):
        return "The speed guard could not be started again; it starts at the next sign-in."
    return ""


# ------------------------------------------------------------------ small file helpers
def _text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _sub_file(bk, path, subs):
    """Apply [(regex, replacement)] to a file when a pattern is in it. True when it was changed."""
    old = _text(path)
    new = old
    for rx, rep in subs:
        new = re.sub(rx, rep, new, flags=re.M)
    if not old or new == old:
        return False
    _writable()
    bk.keep_file(path)
    store.atomic_write(path, new)
    return True


# ------------------------------------------------------------------ the wheel (nfua-scroll)
NO_SCROLL = "Wheel scrolling is not installed: one wheel notch is one scroll step, each program decides the rest"
NO_FACTOR = ("The X input driver has no wheel-factor property (nfua-scroll was undone, or the driver was "
             "replaced by an update): one notch is one scroll step, nothing here can change that")


SCROLL_NAMES = tuple(store.names("nfua-scroll"))       # the wheel helper: its new name, then any legacy name (a link)


def scroll_name():
    """The wheel helper's command that is installed, or None."""
    return next((n for n in SCROLL_NAMES if store.which(n)), None)


def _scroll(*args):
    """Run the wheel helper; (out) or raises MouseError with its own message."""
    name = scroll_name()
    if not name:
        raise MouseError(NO_SCROLL)
    rc, out, err = _run([_tool(name)] + list(args), timeout=10)
    if rc != 0:
        last = ((err or out).strip().splitlines() or ["exit %s" % rc])[-1]
        for n in SCROLL_NAMES:
            last = last.replace(n + ": ", "")
        raise MouseError("the wheel helper: %s" % last)
    return out


def wheel_read():
    """{"lines", "on", "once", "rules", "ok", "state"} from `nfua-scroll --status`. ok: '' or why the
    wheel cannot be changed here (then every wheel control is greyed); state: one plain line."""
    w = {"lines": 1, "on": False, "once": False, "rules": [], "ok": "", "state": ""}
    try:
        st = json.loads(_scroll("--status"))
        s = st["settings"]
        w.update(lines=int(s["lines"]), on=bool(s["enabled"]), once=bool(s["modifier_once"]), rules=list(s["rules"]))
    except MouseError as e:
        w["ok"] = w["state"] = str(e)
        return w
    except (ValueError, KeyError, TypeError) as e:
        w["ok"] = w["state"] = "the wheel helper's status could not be read (%s)" % e
        return w
    driver = (st.get("system") or {}).get("driver_file") or st.get("driver")
    if driver != "patched":
        w["ok"] = NO_FACTOR
    parts = []
    if not w["on"]:
        parts.append("Wheel scaling is off: one notch is one scroll step everywhere")
    if st.get("running"):
        parts.append("Helper running, driver %s" % ("patched" if driver == "patched" else "without the property"))
    else:
        parts.append("The helper is not running: the values are saved and used when it starts")
    if st.get("last_error"):
        parts.append("last error: %s" % st["last_error"])
    w["state"] = w["ok"] or "; ".join(parts)
    return w


def _wheel_change(bk, *args):
    """Back up nfua-scroll's settings once (restore() puts them back through its own setter), then
    change them through `nfua-scroll`."""
    cur = wheel_read()
    if cur["ok"]:
        raise MouseError(cur["ok"])
    bk.keep_scroll({"enabled": cur["on"], "lines": cur["lines"], "modifier_once": cur["once"], "rules": cur["rules"]})
    _scroll(*args)
    return ""


def _wheel_lines(bk, lines):
    lines = int(lines)
    if not WHEEL_MIN <= lines <= WHEEL_MAX:
        raise MouseError("the wheel amount must be %d to %d" % (WHEEL_MIN, WHEEL_MAX))
    return _wheel_change(bk, "--set", "lines=%d" % lines)


def _wheel_rules(bk, rules):
    rules = [str(r) for r in rules]
    if len(rules) > WHEEL_RULES_MAX:
        raise MouseError("at most %d rules" % WHEEL_RULES_MAX)
    for r in rules:
        wheel_rule(r)
    return _wheel_change(bk, "--set", "rules=" + json.dumps(rules))


def wheel_rule(text):
    """'EXPRESSION=LINES' or 'EXPRESSION=leave' -> (expression, lines or "leave"); MouseError if not."""
    expr, sep, lines = str(text).strip().rpartition("=")
    if not sep or not expr.strip():
        raise MouseError("Type a rule as NAME=LINES or NAME=leave, for example firefox=5")
    try:
        re.compile(expr)
    except re.error as e:
        raise MouseError("%r is not a valid expression: %s" % (expr, e))
    if lines.strip().lower() == "leave":
        return expr, "leave"
    if not lines.strip().isdigit() or not WHEEL_MIN <= int(lines) <= WHEEL_MAX:
        raise MouseError("Lines must be %d to %d, or leave" % (WHEEL_MIN, WHEEL_MAX))
    return expr, int(lines)


# ------------------------------------------------------------------ the backup
class Backup:
    """The one copy of everything from before the first change."""

    def __init__(self):
        self.dir = backup_dir()
        self.data = _manifest(self.dir) if self.dir else None

    def _need(self):
        _writable()
        if self.dir is None:
            base = store.BACKUP_DIR()
            self.dir = os.path.join(base, "mouse-" + datetime.date.today().isoformat())
            n = 2
            while os.path.exists(self.dir):
                self.dir = os.path.join(base, "mouse-%s-%d" % (datetime.date.today().isoformat(), n))
                n += 1
            os.makedirs(os.path.join(self.dir, "files"))
            self.data = {"created": time.strftime("%Y-%m-%d %H:%M:%S"), "files": {}, "xfconf": {}}
            self._save()

    def _save(self):
        tmp = os.path.join(self.dir, "manifest.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=1)
        os.replace(tmp, os.path.join(self.dir, "manifest.json"))

    def keep_file(self, path):
        self._need()
        if path in self.data["files"]:
            return
        name = None
        if os.path.isfile(path):
            name = os.path.abspath(path).strip("/").replace("/", "__")
            shutil.copy2(path, os.path.join(self.dir, "files", name))
        self.data["files"][path] = name
        self._save()

    def keep_scroll(self, settings):
        """nfua-scroll's settings before the first change (put back with its own --set)."""
        self._need()
        if "scroll" not in self.data:
            self.data["scroll"] = dict(settings)
            self._save()

    def keep_xf(self, channel, prop, kind):
        self._need()
        key = "%s %s" % (channel, prop)
        if key in self.data["xfconf"]:
            return
        self.data["xfconf"][key] = {"kind": kind, "value": xf_get(channel, prop)}
        self._save()


def backup_dir():
    """The folder of the live backup (mouse-<date> with a manifest), or None."""
    base = store.BACKUP_DIR()
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return None
    for n in names:
        if re.match(r"^mouse-\d{4}-\d\d-\d\d(-\d+)?$", n) and os.path.isfile(os.path.join(base, n, "manifest.json")):
            return os.path.join(base, n)
    return None


def _manifest(folder):
    try:
        with open(os.path.join(folder, "manifest.json"), encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d.get("files"), dict) and isinstance(d.get("xfconf"), dict):
            return d
    except (OSError, ValueError):
        pass
    raise MouseError("the backup in %s cannot be read; nothing was changed" % store.tilde(folder))


def _xf_change(bk, channel, prop, kind, value):
    bk.keep_xf(channel, prop, kind)
    xf_set(channel, prop, kind, value)


# ------------------------------------------------------------------ reading
def read():
    """Everything both views show. Never raises: what could not be read is in "errors"."""
    st = {"errors": [], "devices": [], "left_handed": False, "speed": 0.0, "precision": False, "notch": 6,
          "pointer_ok": "", "double_click_ms": 400, "double_click_ok": "", "wheel_lines": 1, "wheel_ok": "",
          "wheel_on": False, "wheel_once": False, "wheel_rules": [], "wheel_state": "",
          "find_cursor": False, "find_cursor_ok": "", "primary_paste": False, "primary_paste_ok": "",
          "cursor_theme": "", "cursor_size": 24, "cursor_ok": "",
          "themes": [], "sizes": [], "guard": {"installed": False, "config": False, "pids": []}}
    devs = []
    try:
        devs = devices()
    except MouseError as e:
        st["errors"].append(str(e))
        st["pointer_ok"] = str(e)
    mice = [d for d in devs if SPEED_PROP in d["props"]]
    for d in devs:
        st["devices"].append({"id": d["id"], "name": d["name"], "mouse": d in mice,
                              "node": d["props"].get("Device Node", "").strip('"')})
    st["guard"] = guard_state()
    if mice:
        p = mice[0]["props"]
        st["speed"] = max(-1.0, min(1.0, _num(p.get(SPEED_PROP))))
        st["precision"] = p.get(PROFILE_PROP, "").replace(" ", "").startswith("1,")
        st["left_handed"] = any(d["props"].get(LEFT_PROP, "0").strip() == "1" for d in mice)
        st["mixed"] = len(set((d["props"].get(SPEED_PROP), d["props"].get(PROFILE_PROP)) for d in mice)) > 1
    else:
        conf = guard_conf() if st["guard"]["config"] else None
        if conf:
            st["precision"], st["speed"] = conf[0] == "1 0 0", conf[1]
        if not st["pointer_ok"]:
            st["pointer_ok"] = "No mouse is connected: the values are saved and used when one is plugged in"
    st["notch"] = speed_to_notch(st["speed"])
    try:
        v = xf_get("xsettings", "/Net/DoubleClickTime")
        st["double_click_ms"] = int(_num(v, 400)) if v is not None else 400
        st["find_cursor"] = xf_get("accessibility", "/FindCursor") == "true"
        st["primary_paste"] = xf_get("xsettings", "/Gtk/EnablePrimaryPaste") == "true"
        theme = xf_get("xsettings", "/Gtk/CursorThemeName")
        size = xf_get("xsettings", "/Gtk/CursorThemeSize")
        st["cursor_theme"] = theme if isinstance(theme, str) and theme else os.environ.get("XCURSOR_THEME", "")
        st["cursor_size"] = int(_num(size, 0)) or int(_num(os.environ.get("XCURSOR_SIZE"), 24))
    except MouseError as e:
        st["errors"].append(str(e))
        st["double_click_ok"] = st["find_cursor_ok"] = st["primary_paste_ok"] = st["cursor_ok"] = str(e)
    if not st["primary_paste_ok"]:
        why = primary_paste_gate()
        if why:
            st["primary_paste_ok"] = why
    if not st["find_cursor_ok"] and not store.which("xfce4-find-cursor"):
        st["find_cursor_ok"] = "xfce4-find-cursor is not installed"
    w = wheel_read()
    st.update(wheel_lines=w["lines"], wheel_ok=w["ok"], wheel_on=w["on"], wheel_once=w["once"],
              wheel_rules=w["rules"], wheel_state=w["state"])
    st["themes"] = xcursor.themes()
    st["sizes"] = sizes_for(st["cursor_theme"], st["cursor_size"])
    if not st["themes"] and not st["cursor_ok"]:
        st["cursor_ok"] = "No cursor theme is installed"
    return st


def sizes_for(theme, current=None):
    """The sizes a theme's arrow has (plus the size in use, so it can always be shown)."""
    s = set(xcursor.sizes(theme))
    if current:
        s.add(int(current))
    return sorted(s)


# ------------------------------------------------------------------ applying
def _apply_left(bk, on):
    devs = [d for d in devices() if LEFT_PROP in d["props"] and SPEED_PROP in d["props"]]
    names = known_pointer_names()
    for n in [xf_name(d["name"]) for d in devs]:
        if n not in names:
            names.append(n)
    for n in names:
        _xf_change(bk, "pointers", "/%s/Properties/%s" % (n, LEFT_PROP.replace(" ", "_")), "int", 1 if on else 0)
    for d in devs:
        _set_prop(d, LEFT_PROP, [1 if on else 0])
    return "" if devs else "No mouse is connected; saved for the next one."


def _apply_pointer(bk, speed, adaptive):
    speed = max(-1.0, min(1.0, float(speed)))
    mice = [d for d in devices() if SPEED_PROP in d["props"]]
    note = _guard_tell(bk, speed, adaptive)
    names = known_pointer_names()
    for n in [xf_name(d["name"]) for d in mice]:
        if n not in names:
            names.append(n)
    for n in names:
        _xf_change(bk, "pointers", "/%s/Properties/%s" % (n, PROFILE_PROP.replace(" ", "_")), "ints",
                   (1, 0, 0) if adaptive else (0, 1, 0))
        _xf_change(bk, "pointers", "/%s/Properties/%s" % (n, SPEED_PROP.replace(" ", "_")), "double", speed)
    for d in mice:
        if PROFILE_PROP in d["props"]:
            count = len(d["props"][PROFILE_PROP].split(","))
            _set_prop(d, PROFILE_PROP, ((1, 0, 0) if adaptive else (0, 1, 0))[:max(2, count)])
        _set_prop(d, SPEED_PROP, ["%.6f" % speed])
    return note


def _apply_dclick(bk, ms):
    ms = int(ms)
    if not DCLICK_MIN <= ms <= DCLICK_MAX:
        raise MouseError("the double-click time must be %d to %d ms" % (DCLICK_MIN, DCLICK_MAX))
    _xf_change(bk, "xsettings", "/Net/DoubleClickTime", "int", ms)
    _sub_file(bk, QT6CT(), [(r"^(double_click_interval[ \t]*=[ \t]*)\d+[ \t]*$", r"\g<1>%d" % ms)])
    return ""


def _apply_find(bk, on):
    if on and not store.which("xfce4-find-cursor"):
        raise MouseError("xfce4-find-cursor is not installed")
    _xf_change(bk, "accessibility", "/FindCursor", "bool", bool(on))
    return ""


def _apply_primary_paste(bk, on):
    """Toggle middle-click primary-selection paste across xfconf xsettings and gtk-3.0/settings.ini."""
    why = primary_paste_gate()
    if why:
        raise MouseError(why)
    _writable()
    on = bool(on)
    _xf_change(bk, "xsettings", "/Gtk/EnablePrimaryPaste", "bool", on)
    gtk3 = GTK3_SETTINGS()
    bk.keep_file(gtk3)
    store.ini_set(gtk3, "Settings", "gtk-enable-primary-paste", "1" if on else "0", create=True)
    return ""


def check_theme(theme, size):
    """Raise MouseError unless the theme can really draw an arrow at about that size."""
    if theme not in [n for n, _ in xcursor.themes()]:
        raise MouseError("the cursor theme %r is not installed" % theme)
    arrow = xcursor.find(theme, xcursor.ARROW)
    if not arrow or not xcursor.load(arrow, size):
        raise MouseError("the cursor theme %r has no usable arrow" % theme)
    if not SIZE_MIN <= int(size) <= SIZE_MAX:
        raise MouseError("the pointer size must be %d to %d" % (SIZE_MIN, SIZE_MAX))


def _apply_cursor(bk, theme, size):
    size = int(size)
    check_theme(theme, size)
    _writable()
    _xf_change(bk, "xsettings", "/Gtk/CursorThemeName", "string", theme)
    _xf_change(bk, "xsettings", "/Gtk/CursorThemeSize", "int", size)
    quoted = shlex.quote(theme)
    _sub_file(bk, XSESSIONRC(), [(r"""(XCURSOR_THEME=)('[^'\n]*'|"[^"\n]*"|[^\s;'"]+)""", lambda m: m.group(1) + quoted),
                                 (r"(XCURSOR_SIZE=)\d+", r"\g<1>%d" % size)])
    for path in GTK_FILES():
        _sub_file(bk, path, [(r'^(gtk-cursor-theme-name[ \t]*=[ \t]*)("?)[^"\n]*("?)[ \t]*$', lambda m: m.group(1) + m.group(2) + theme + m.group(3)),
                             (r"^(gtk-cursor-theme-size[ \t]*=[ \t]*)\d+[ \t]*$", r"\g<1>%d" % size)])
    path = DEFAULT_THEME()
    old = _text(path)
    if re.search(r"^Inherits\s*=", old, re.M):
        new = re.sub(r"^Inherits\s*=.*$", "Inherits=" + theme, old, flags=re.M)
    elif "[Icon Theme]" in old:
        new = old.replace("[Icon Theme]", "[Icon Theme]\nInherits=" + theme, 1)
    else:
        new = "[Icon Theme]\nName=Default\nComment=Default cursor theme (set by Mouse Properties)\nInherits=%s\n" % theme
    if new != old:
        bk.keep_file(path)
        store.atomic_write(path, new)
    return _cursor_live(theme, size)


def _cursor_live(theme, size):
    """What makes the change show at once: the X resources, the root window's cursor and the
    environment of programs started later over D-Bus / systemd. Failures here are only reported."""
    notes = []
    env = dict(os.environ, XCURSOR_THEME=theme, XCURSOR_SIZE=str(size))
    try:
        res = os.path.join(store.BACKUP_DIR(), ".xcursor-resources")
        os.makedirs(os.path.dirname(res), exist_ok=True)
        with open(res, "w", encoding="utf-8") as f:
            f.write("Xcursor.theme: %s\nXcursor.size: %d\n" % (theme, size))
        rc, out, err = _run([_tool("xrdb"), "-merge", res], timeout=6)
        os.unlink(res)
        if rc != 0:
            notes.append("xrdb: %s" % ((err or out).splitlines() or ["failed"])[-1])
    except (MouseError, OSError) as e:
        notes.append(str(e))
    try:
        rc, out, err = _run([_tool("xsetroot"), "-cursor_name", "left_ptr"], env=env, timeout=6)
        if rc != 0:
            notes.append("xsetroot: %s" % ((err or out).splitlines() or ["failed"])[-1])
    except MouseError as e:
        notes.append(str(e))
    if store.which("dbus-update-activation-environment"):
        try:
            _run([_tool("dbus-update-activation-environment"), "--systemd",
                  "XCURSOR_THEME=%s" % theme, "XCURSOR_SIZE=%d" % size], timeout=6)
        except MouseError:
            pass
    return ("Applied, but: " + "; ".join(notes)) if notes else ""


GROUPS = (("left_handed",), ("speed", "precision"), ("double_click_ms",), ("wheel_lines",), ("wheel_on",),
          ("wheel_once",), ("wheel_rules",), ("find_cursor",), ("primary_paste",), ("cursor_theme", "cursor_size"))


def apply(changes):
    """Apply a dict of changed values (keys as in read()). Returns the lines worth showing;
    raises MouseError naming what failed (what was applied before it stays applied)."""
    _writable()
    unknown = [k for k in changes if not any(k in g for g in GROUPS)]
    if unknown:
        raise MouseError("unknown setting %s" % unknown[0])
    cur = None
    bk = Backup()
    notes, errors = [], []

    def val(key):
        nonlocal cur
        if key in changes:
            return changes[key]
        if cur is None:
            cur = read()
        return cur[key]

    def before(group):
        """The values in force before this group changes (for the log): the cursor's two read cheaply from
        xsettings (as read() does), the rest from a reading already made, else unknown."""
        if group == ("cursor_theme", "cursor_size"):
            theme, size = xf_get("xsettings", "/Gtk/CursorThemeName"), xf_get("xsettings", "/Gtk/CursorThemeSize")
            return {"cursor_theme": theme if isinstance(theme, str) and theme else os.environ.get("XCURSOR_THEME", ""),
                    "cursor_size": int(_num(size, 0)) or int(_num(os.environ.get("XCURSOR_SIZE"), 24))}
        if group == ("primary_paste",):
            return {"primary_paste": xf_get("xsettings", "/Gtk/EnablePrimaryPaste") == "true"}
        return {k: cur.get(k) for k in group} if cur is not None else None

    for group in GROUPS:
        if not any(k in changes for k in group):
            continue
        try:
            old = before(group)
            if group[0] == "left_handed":
                note = _apply_left(bk, bool(val("left_handed")))
            elif group[0] == "speed":
                note = _apply_pointer(bk, val("speed"), bool(val("precision")))
            elif group[0] == "double_click_ms":
                note = _apply_dclick(bk, val("double_click_ms"))
            elif group[0] == "wheel_lines":
                note = _wheel_lines(bk, val("wheel_lines"))
            elif group[0] == "wheel_on":
                note = _wheel_change(bk, "--enable" if val("wheel_on") else "--disable")
            elif group[0] == "wheel_once":
                note = _wheel_change(bk, "--set", "modifier_once=%s" % ("true" if val("wheel_once") else "false"))
            elif group[0] == "wheel_rules":
                note = _wheel_rules(bk, val("wheel_rules"))
            elif group[0] == "find_cursor":
                note = _apply_find(bk, bool(val("find_cursor")))
            elif group[0] == "primary_paste":
                note = _apply_primary_paste(bk, bool(val("primary_paste")))
            else:
                note = _apply_cursor(bk, val("cursor_theme"), val("cursor_size"))
                note = " ".join(x for x in (note, restart_pointer_apps()) if x)
            if note:
                notes.append(note)
            store.log_change("mouse " + "+".join(group), old, {k: val(k) for k in group}, "Mouse Properties")
        except (MouseError, OSError, store.Missing) as e:
            errors.append(str(e))
    if errors:
        raise MouseError("; ".join(errors + notes))
    return notes


# ------------------------------------------------------------------ the new pointer in the shell's own windows

# The shell's residents that show a pointer and keep nothing of the user's (Qt reads the pointer theme once, at its
# start): restarted after a pointer change through `nfua-shell --restart` (each by its own path, the session's
# environment). Not File Explorer or Task Manager (their windows may be open), not Sticky Notes / Photo Viewer /
# Phone Link (the user's content), not the ones without a pointer.
POINTER_APPS = ("startmenu", "actioncenter", "alttab", "cad", "clipboard", "search", "snip", "settings", "presets")
OPEN_NOTE = "Programs that were already open (browsers, games) use the new pointer after you restart them."


def restart_pointer_apps():
    """Restart the running POINTER_APPS (not waited for); returns the line for the page."""
    import wire  # noqa: F401
    from nfua_common import automation
    if automation.in_environ():
        return OPEN_NOTE                                  # an agent session never restarts the user's residents
    exe = store.tool("nfua-shell")
    if not exe:
        return OPEN_NOTE
    import json
    rc, out = store.run([exe, "--units", "--json"], timeout=10)
    try:
        units = json.loads(out) if rc == 0 else []
    except ValueError:
        units = []
    apps = [u.get("app") for u in units if isinstance(u, dict) and u.get("state") == "active"
            and u.get("app") in POINTER_APPS]
    if not apps:
        return OPEN_NOTE
    import subprocess
    try:
        subprocess.Popen([exe, "--restart"] + apps, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return OPEN_NOTE
    return "The shell's menus and flyouts start again to show the new pointer. " + OPEN_NOTE


# ------------------------------------------------------------------ undo
def restore():
    """Put back every file and xfconf value from the backup, apply them now, and retire the
    backup (the next change starts a new one). Returns the lines to print."""
    _writable()
    folder = backup_dir()
    if not folder:
        return ["There is no mouse backup: nothing was ever changed from here."]
    data = _manifest(folder)
    home = os.path.realpath(os.path.expanduser("~")) + os.sep
    lines, guard_before = [], guard_state()
    for path, name in data["files"].items():
        if not os.path.realpath(path).startswith(home):
            lines.append("skipped (outside the home folder): %s" % path)
            continue
        if name is None:
            if os.path.isfile(path):
                os.unlink(path)
                lines.append("removed   %s" % store.tilde(path))
            continue
        src = os.path.join(folder, "files", name)
        tmp = path + ".nfua-settings-restore"
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.copy2(src, tmp)
        os.replace(tmp, path)
        lines.append("restored  %s" % store.tilde(path))
    for key, rec in data["xfconf"].items():
        channel, prop = key.split(" ", 1)
        v = rec.get("value")
        if v is None:
            xf_reset(channel, prop)
        elif rec["kind"] == "ints":
            xf_set(channel, prop, "ints", [int(_num(x)) for x in v])
        elif rec["kind"] == "bool":
            xf_set(channel, prop, "bool", v == "true")
        elif rec["kind"] in ("int", "double"):
            xf_set(channel, prop, rec["kind"], _num(v))
        else:
            xf_set(channel, prop, "string", v)
        lines.append("xfconf    %s %s = %s" % (channel, prop, "(not set)" if v is None else v))
    sc = data.get("scroll")                       # nfua-scroll's settings, through its own setter
    if sc and scroll_name():
        try:
            _scroll("--set", "lines=%d" % int(sc["lines"]), "modifier_once=%s" % ("true" if sc["modifier_once"] else "false"),
                    "rules=" + json.dumps(list(sc["rules"])))
            _scroll("--enable" if sc["enabled"] else "--disable")
            lines.append("wheel     %s: %d lines, %s, once with a modifier %s, %d rules" % (
                scroll_name(), int(sc["lines"]), "on" if sc["enabled"] else "off", "on" if sc["modifier_once"] else "off", len(sc["rules"])))
        except (MouseError, KeyError, TypeError, ValueError) as e:
            lines.append("wheel     not put back: %s" % e)
    lines += _live_from_saved(data, guard_before)
    os.rename(folder, "%s.restored-%s" % (folder, time.strftime("%H%M%S")))
    store.log_change("mouse restore", None, store.tilde(folder), "nfua-settings --mouse-restore")
    lines.append("Done. The backup is kept as %s.restored-…" % store.tilde(folder))
    return lines


def _live_from_saved(data, guard_before):
    """After a restore: make the running system match the restored files and values."""
    out = []
    try:
        if GUARD() in data["files"] or GUARD_CONF() in data["files"]:
            note = _guard_wake(guard_before["pids"], restart=GUARD() in data["files"])
            if note:
                out.append(note)
        for d in devices():
            if SPEED_PROP not in d["props"]:
                continue
            base = "/%s/Properties/" % xf_name(d["name"])
            prof = xf_get("pointers", base + PROFILE_PROP.replace(" ", "_"))
            speed = xf_get("pointers", base + SPEED_PROP.replace(" ", "_"))
            left = xf_get("pointers", base + LEFT_PROP.replace(" ", "_"))
            if isinstance(prof, list) and PROFILE_PROP in d["props"]:
                _set_prop(d, PROFILE_PROP, [int(_num(x)) for x in prof])
            if speed is not None:
                _set_prop(d, SPEED_PROP, ["%.6f" % _num(speed)])
            if LEFT_PROP in d["props"]:
                _set_prop(d, LEFT_PROP, [1 if left == "1" else 0])
        if any(k.startswith("xsettings /Gtk/Cursor") for k in data["xfconf"]):
            theme, size = xf_get("xsettings", "/Gtk/CursorThemeName"), xf_get("xsettings", "/Gtk/CursorThemeSize")
            if isinstance(theme, str) and theme:
                note = _cursor_live(theme, int(_num(size, 24)) or 24)
                if note:
                    out.append(note)
    except (MouseError, OSError) as e:
        out.append("Put back, but not everything could be applied now (%s); it holds from the next sign-in." % e)
    return out


if __name__ == "__main__":
    s = read()
    s["themes"] = [n for n, _ in s["themes"]]
    print(json.dumps(s, indent=1, ensure_ascii=False))
