"""Step 1: keyboard layouts and the key that switches between them.

Owner's way, user level first:
* Xfce's keyboard-layout settings (xfconf channel `keyboard-layout`: XkbDisable, XkbLayout,
  XkbVariant, XkbOptions/Group, XkbOptions/Compose), which the settings daemon applies at every
  sign-in;
* plain `setxkbmap` for the running session (other options the session has stay);
* only when the user ticks it: the system default for the sign-in screen and new users through
  systemd-localed's SetX11Keyboard on the system bus with interactive authorization (locale1.py:
  polkit's password dialog asks for the administrator password; no console conversion).

Another layout switcher (an autostart entry or a running program that handles the switch key)
is shown and respected: Welcome then never adds a switch-key option of its own.
"""
import os
import re

from nfua_common import paths

from . import safety

RULES = "/usr/share/X11/xkb/rules/evdev.lst"
SYSTEM_KEYBOARD = "/etc/default/keyboard"      # the system default (the installer and localectl write it)
CHANNEL = "keyboard-layout"
P_DISABLE = "/Default/XkbDisable"
P_LAYOUT = "/Default/XkbLayout"
P_VARIANT = "/Default/XkbVariant"
P_GROUP = "/Default/XkbOptions/Group"
P_COMPOSE = "/Default/XkbOptions/Compose"

# The switch keys offered first (ids are XKB's own; the labels are ours). Any other grp:
# option of the rules file can still be given on the command line.
SWITCH_KEYS = (
    ("grp:alt_shift_toggle", "Alt+Shift"),
    ("grp:ctrl_shift_toggle", "Ctrl+Shift"),
    ("grp:win_space_toggle", "Super+Space"),
    ("grp:caps_toggle", "Caps Lock"),
    ("grp:shifts_toggle", "Both Shift keys together"),
    ("grp:alt_space_toggle", "Alt+Space"),
)
KEEP, NONE = "keep", "none"

# Programs known to switch layouts themselves (process names).
KNOWN_SWITCHERS = ("gxkb", "xxkb", "kbdd", "xkb-switch", "sbxkb", "xneur", "gxneur", "fcitx", "fcitx5",
                   "ibus-daemon", "keyboard-switcher")
SWITCHER_RE = re.compile(r"(switch|toggle|shift|swap)\W*.{0,20}(layout|xkb|kbd|keymap)|"
                         r"(layout|xkb|kbd|keymap)\W*.{0,20}(switch|toggle)", re.I)
TOOL_RE = re.compile(r"(layout|xkb|keymap|setxkbmap)", re.I)


# ------------------------------------------------------------------ the rules file
def rules_path():
    return paths.test_env("NFUA_WELCOME_XKB_RULES") or RULES


POPULAR_LAYOUTS = (
    "us", "ua", "gb", "de", "fr", "es", "it", "pl", "pt", "nl", "tr", "jp", "kr", "cn",
    "br", "ca", "se", "no", "dk", "fi", "cz", "ro", "hu", "gr", "il", "ara", "ch", "at",
    "be", "ie", "au", "in",
)
_NOISE_LAYOUTS = {"custom"}


def ordered_layouts(layouts):
    """Return [(id, name)] with popular layouts first, then remaining alphabetically."""
    rank = {lid: i for i, lid in enumerate(POPULAR_LAYOUTS)}
    pop = sorted((x for x in layouts if x[0] in rank), key=lambda x: rank[x[0]])
    rest = sorted((x for x in layouts if x[0] not in rank), key=lambda x: x[1].lower())
    return pop + rest


def catalog(path=None):
    """{"layouts": [(id, name)], "variants": {layout: [(id, name)]}, "switch": [(id, name)]} from
    the XKB rules list (read only)."""
    out = {"layouts": [], "variants": {}, "switch": []}
    sect = None
    try:
        with open(path or rules_path(), encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.rstrip("\n")
                if line.startswith("! "):
                    sect = line[2:].strip()
                    continue
                if not line.strip():
                    continue
                parts = line.strip().split(None, 1)
                if len(parts) < 2:
                    continue
                key, text = parts
                if sect == "layout":
                    if key in _NOISE_LAYOUTS or "user-defined custom" in text.lower():
                        continue
                    out["layouts"].append((key, text))
                elif sect == "variant" and ":" in text:
                    lay, name = text.split(":", 1)
                    lay = lay.strip()
                    if lay in _NOISE_LAYOUTS or "user-defined custom" in name.lower():
                        continue
                    out["variants"].setdefault(lay, []).append((key, name.strip()))
                elif sect == "option" and key.startswith("grp:"):
                    out["switch"].append((key, text))
    except OSError:
        pass
    return out


def layout_name(lay, var="", cat=None):
    cat = cat or catalog()
    if var:
        for k, n in cat["variants"].get(lay, []):
            if k == var:
                return n
    for k, n in cat["layouts"]:
        if k == lay:
            return n
    return lay + ("(%s)" % var if var else "")


def switch_label(opt):
    for k, n in SWITCH_KEYS:
        if k == opt:
            return n
    return opt


# ------------------------------------------------------------------ reading
def xfconf_now():
    """{property: value} of the keyboard-layout channel ({} when xfconf does not answer)."""
    rc, out, _err = safety.run(["xfconf-query", "-c", CHANNEL, "-lv"], read_only=True, timeout=5)
    props = {}
    if rc != 0:
        return props
    for line in out.splitlines():
        if line.startswith("/"):
            k, _sp, v = line.partition(" ")
            props[k.strip()] = v.strip()
    return props


def session_now():
    """What the running X session uses: {"model", "layouts": [..], "variants": [..], "options": [..]}."""
    rc, out, _err = safety.run(["setxkbmap", "-query"], read_only=True, timeout=5)
    d = {"model": "", "layouts": [], "variants": [], "options": [], "ok": rc == 0}
    for line in out.splitlines() if rc == 0 else []:
        k, _c, v = line.partition(":")
        k, v = k.strip(), v.strip()
        if k == "model":
            d["model"] = v
        elif k == "layout":
            d["layouts"] = v.split(",")
        elif k == "variant":
            d["variants"] = v.split(",")
        elif k == "options":
            d["options"] = [o for o in v.split(",") if o]
    d["variants"] = (d["variants"] + [""] * len(d["layouts"]))[:len(d["layouts"])]
    return d


def system_keyboard_path():
    return paths.test_env("NFUA_WELCOME_SYSTEM_KEYBOARD") or SYSTEM_KEYBOARD


def system_default(path=None):
    """The system default keyboard from /etc/default/keyboard (what the installer wrote):
    {"model", "layouts": [..], "variants": [..], "options": [..]}; empty lists when unreadable."""
    vals = {}
    try:
        with open(path or system_keyboard_path(), encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                v = v.strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                    v = v[1:-1]
                vals[k.strip()] = v
    except OSError:
        pass
    lays = [x.strip() for x in vals.get("XKBLAYOUT", "").split(",")] if vals.get("XKBLAYOUT", "").strip() else []
    var = [x.strip() for x in vals.get("XKBVARIANT", "").split(",")]
    return {"model": vals.get("XKBMODEL", ""), "layouts": lays, "variants": (var + [""] * len(lays))[:len(lays)],
            "options": [o for o in vals.get("XKBOPTIONS", "").split(",") if o]}


def start_layouts(st):
    """(layouts, variants) the keyboard step starts with: while the desktop settings do not manage
    the layouts (a fresh account), the system default the installer wrote; else, or when that
    cannot be read, what the running session uses; else us."""
    sysd = st.get("system") or {}
    if not st.get("xfce_manages") and sysd.get("layouts"):
        return sysd["layouts"], sysd["variants"]
    s = st.get("session") or {}
    if s.get("layouts"):
        return s["layouts"], s.get("variants") or [""] * len(s["layouts"])
    return ["us"], [""]


def _desktop_keys(path):
    keys = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            sect = None
            for line in f:
                line = line.strip()
                if line.startswith("["):
                    sect = line
                    continue
                if sect == "[Desktop Entry]" and "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    keys.setdefault(k.strip(), v.strip())
    except OSError:
        pass
    return keys


def autostart_dirs():
    env = os.environ
    home = env.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    dirs = [os.path.join(home, "autostart")]
    for d in (env.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":"):
        if d:
            dirs.append(os.path.join(d, "autostart"))
    return dirs


def _entries():
    seen = {}
    for d in autostart_dirs():
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            if n.endswith(".desktop") and n not in seen:
                seen[n] = os.path.join(d, n)
    return seen


def _starts(keys):
    if keys.get("Hidden", "").lower() == "true":
        return False
    only = keys.get("OnlyShowIn")
    if only and "XFCE" not in only.upper().split(";"):
        return False
    if "XFCE" in keys.get("NotShowIn", "").upper().split(";"):
        return False
    return True


def proc_root():
    return paths.test_env("NFUA_WELCOME_PROC") or "/proc"


def _processes():
    out = []
    root, uid = proc_root(), os.getuid()
    try:
        names = os.listdir(root)
    except OSError:
        return out
    for n in names:
        if not n.isdigit():
            continue
        p = os.path.join(root, n)
        try:
            if os.stat(p).st_uid != uid:
                continue
            with open(os.path.join(p, "comm"), encoding="utf-8", errors="replace") as f:
                comm = f.read().strip()
        except OSError:
            continue
        out.append((int(n), comm))
    return out


def switchers():
    """Other programs that handle the layout switch or set layouts at sign-in:
    [{"kind": "switcher" | "tool", "where": "autostart" | "running", "name", "file"?, "pid"?}]."""
    found = []
    for n, path in _entries().items():
        if n.startswith("nfua-welcome"):
            continue
        k = _desktop_keys(path)
        if not _starts(k):
            continue
        text = " ".join((n, k.get("Name", ""), k.get("Exec", "")))
        if SWITCHER_RE.search(text) or any(re.search(r"\b%s\b" % re.escape(s), text) for s in KNOWN_SWITCHERS):
            found.append({"kind": "switcher", "where": "autostart", "name": k.get("Name") or n, "file": path})
        elif TOOL_RE.search(text):
            found.append({"kind": "tool", "where": "autostart", "name": k.get("Name") or n, "file": path})
    for pid, comm in _processes():
        if comm in KNOWN_SWITCHERS or SWITCHER_RE.search(comm):
            found.append({"kind": "switcher", "where": "running", "name": comm, "pid": pid})
    return found


def now():
    """Everything the page shows: the session's layouts, the stored settings, other switchers."""
    s = session_now()
    x = xfconf_now()
    sw = switchers()
    grp = [o for o in s["options"] if o.startswith("grp:")]
    return {"session": s, "xfconf": x, "xfce_manages": x.get(P_DISABLE, "false").lower() != "true" and bool(x),
            "system": system_default(),
            "switch": grp[0] if grp else "", "others": sw,
            "other_switcher": [o for o in sw if o["kind"] == "switcher"]}


# ------------------------------------------------------------------ choice -> plan
def normal(choice):
    """Check and complete a keyboard choice: {"layouts": [..], "variants": [..], "switch": KEEP |
    NONE | "grp:...", "system": bool}. Raises ValueError for a bad value."""
    if not isinstance(choice, dict):
        raise ValueError("keyboard choice must be an object")
    lays = [str(x).strip() for x in choice.get("layouts") or []]
    if not lays or len(lays) > 4:
        raise ValueError("between 1 and 4 layouts")
    var = [str(x).strip() for x in choice.get("variants") or []]
    var = (var + [""] * len(lays))[:len(lays)]
    ok = re.compile(r"^[A-Za-z0-9_()+-]{1,40}$")
    for v in lays + [x for x in var if x]:
        if not ok.match(v):
            raise ValueError("not a layout name: %r" % v)
    sw = str(choice.get("switch") or KEEP)
    if sw not in (KEEP, NONE) and not re.match(r"^grp:[a-z0-9_]{1,40}$", sw):
        raise ValueError("not a switch key option: %r" % sw)
    return {"layouts": lays, "variants": var, "switch": sw, "system": bool(choice.get("system"))}


def plan(choice, state=None):
    """What applying `choice` runs: {"steps": [{"what", "argv"}], "notes": [..], "red": [..],
    "switch": the switch option in force after it ("" none)}."""
    c = normal(choice)
    st = state or now()
    s, x = st["session"], st["xfconf"]
    notes, red, steps = [], [], []
    current_grp = st["switch"]
    if st["other_switcher"]:
        if c["switch"] not in (KEEP,):
            notes.append("The switch key is left alone: %s already switches layouts."
                         % ", ".join(o["name"] for o in st["other_switcher"]))
        grp = current_grp
    elif c["switch"] == KEEP:
        grp = current_grp
    elif c["switch"] == NONE:
        grp = ""
    else:
        grp = c["switch"]
    if len(c["layouts"]) > 1 and not grp and not st["other_switcher"]:
        notes.append("No switch key: the layouts can only be changed from the taskbar's layout button.")
    lay, var = ",".join(c["layouts"]), ",".join(c["variants"])

    def xset(prop, kind, value):
        if prop in x:
            return ["xfconf-query", "-c", CHANNEL, "-p", prop, "-s", value]
        return ["xfconf-query", "-c", CHANNEL, "-p", prop, "-n", "-t", kind, "-s", value]

    takeover = not st["xfce_manages"]
    if takeover:
        steps.append({"what": "Let the desktop settings keep the keyboard layouts",
                      "argv": xset(P_DISABLE, "bool", "false")})
    steps.append({"what": "Layouts for every sign-in: %s" % lay, "argv": xset(P_LAYOUT, "string", lay)})
    steps.append({"what": "Layout variants", "argv": xset(P_VARIANT, "string", var)})
    if grp or P_GROUP in x:
        steps.append({"what": "Switch key: %s" % (switch_label(grp) if grp else "none"),
                      "argv": xset(P_GROUP, "string", grp)})
    others = [o for o in s["options"] if not o.startswith("grp:")]
    compose = [o for o in others if o.startswith("compose:")]
    if takeover and compose and P_COMPOSE not in x:
        steps.append({"what": "Keep the Compose key", "argv": xset(P_COMPOSE, "string", compose[0])})
    dropped = [o for o in others if not o.startswith("compose:")]
    if takeover and dropped:
        red.append("The desktop settings keep only the switch key and the Compose key. From the next sign-in "
                   "these keyboard options are no longer set: %s." % ", ".join(dropped))
    live = ["setxkbmap"] + (["-model", s["model"]] if s.get("model") else []) + \
           ["-layout", lay, "-variant", var, "-option", ""]
    opts = others + ([grp] if grp else [])
    if opts:
        live += ["-option", ",".join(opts)]
    steps.append({"what": "Use the layouts now, in this session", "argv": live})
    if c["system"]:
        args = [lay, s.get("model") or "pc105", var, ",".join(([grp] if grp else []))]
        steps.append({"what": "System default for the sign-in screen and new users (administrator password)",
                      "dbus": "locale1.SetX11Keyboard", "args": args,
                      "argv": ["org.freedesktop.locale1", "SetX11Keyboard"] + args})
        red.append("The system default changes the keyboard of the sign-in screen and of every new user on "
                   "this computer. It asks for the administrator password.")
    tools = [o for o in st["others"] if o["kind"] == "tool"]
    if tools:
        notes.append("Other keyboard programs start at sign-in and may set the layouts again: %s."
                     % ", ".join(o["name"] for o in tools))
    return {"steps": steps, "notes": notes, "red": red, "switch": grp, "layouts": c["layouts"],
            "variants": c["variants"], "system": c["system"]}


def apply(choice, state=None, on_step=None):
    """Run the plan (gated). Returns {"ok", "done": [what], "failed": [{"what", "error"}]}."""
    safety.require()
    p = plan(choice, state)
    res = {"ok": True, "done": [], "failed": []}
    for st in p["steps"]:
        if on_step:
            on_step(st["what"])
        if st.get("dbus") == "locale1.SetX11Keyboard":
            from . import locale1
            try:
                kind, text = locale1.set_x11_keyboard(*st["args"])
            except safety.Refused as e:
                kind, text = "error", str(e)
            res["system"] = kind
            if kind == "ok":
                res["done"].append(st["what"])
            else:
                res["ok"] = False
                res["failed"].append({"what": st["what"], "error": text[:300], "kind": kind})
            continue
        rc, _out, err = safety.run(st["argv"], timeout=20)
        if rc == 0:
            res["done"].append(st["what"])
        else:
            res["ok"] = False
            res["failed"].append({"what": st["what"], "error": (err.strip() or "exit %d" % rc)[:300]})
    return res
