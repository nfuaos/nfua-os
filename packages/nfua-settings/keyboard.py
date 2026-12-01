"""Time & language > Keyboard: layouts, variants, the third-level (AltGr) key, the Compose key (no Qt).

Catalogue: every layout and variant of the XKB rules (evdev.xml + evdev.extras.xml), with the languages
and countries XKB gives them, and the option groups lv3 (third level), Compose key and grp (switch key).

Same rules as Welcome's keyboard step (nfua-welcome keyboard.py):
* the user's layouts live in Xfce's keyboard-layout settings (xfconf: XkbDisable, XkbLayout, XkbVariant,
  XkbOptions/Group, XkbOptions/Compose; xfsettingsd applies them at every sign-in and keeps every other
  option the X server started with), `setxkbmap` applies them to the running session at once;
* the third-level key (lv3:…) has no per-user place in Xfce: it is kept through the system keyboard
  default (localectl set-x11-keymap, administrator password), else it lasts until sign-out;
* another layout switcher (an autostart entry or running program) is respected: no switch key is ever
  added on top of it; programs that set layouts at sign-in are named on the page.
Before a change the previous state is kept in ~/.local/share/nfua/settings/backup/keyboard.previous.json
(undo()). In a test run ($NFUA_SETTINGS_CALLS) only stand-in tools inside $W are run.
Tests: $NFUA_SETTINGS_XKB_RULES = folder with evdev.xml (and evdev.extras.xml).
"""
import json
import os
import re
import xml.etree.ElementTree as ET

import langdata
import store
import sysdbus

RULES_DIR = "/usr/share/X11/xkb/rules"
CHANNEL = "keyboard-layout"
P_DISABLE = "/Default/XkbDisable"
P_LAYOUT = "/Default/XkbLayout"
P_VARIANT = "/Default/XkbVariant"
P_GROUP = "/Default/XkbOptions/Group"
P_COMPOSE = "/Default/XkbOptions/Compose"
KEEP, NONE = "keep", "none"
KNOWN_SWITCHERS = ("gxkb", "xxkb", "kbdd", "xkb-switch", "sbxkb", "xneur", "gxneur", "fcitx", "fcitx5",
                   "ibus-daemon", "keyboard-switcher", "ctrl-shift-layout")
SWITCHER_RE = re.compile(r"(switch|toggle|shift|swap)\W*.{0,20}(layout|xkb|kbd|keymap)|"
                         r"(layout|xkb|kbd|keymap)\W*.{0,20}(switch|toggle)", re.I)
TOOL_RE = re.compile(r"(layout|xkb|keymap|setxkbmap|keyboard-setup)", re.I)
_cache = {}


class KeyboardError(Exception):
    pass


# ------------------------------------------------------------------ the catalogue
def rules_dir():
    return os.environ.get("NFUA_SETTINGS_XKB_RULES") or RULES_DIR


def _codes(ci, tag):
    return {x.text.strip() for x in ci.findall("%sList/%s" % tag) if x.text}


def catalog():
    """{"layouts": [{"id","name","short","langs","countries","variants":[{"id","name","langs","countries"}]}],
        "lv3": [(id, text)], "compose": [(id, text)], "grp": [(id, text)]} (cached)."""
    key = rules_dir()
    if _cache.get("key") == key:
        return _cache["cat"]
    cat = {"layouts": [], "lv3": [], "compose": [], "grp": []}
    seen = set()
    for fname in ("evdev.xml", "evdev.extras.xml"):
        try:
            root = ET.parse(os.path.join(key, fname)).getroot()
        except (OSError, ET.ParseError):
            continue
        for lay in root.findall("layoutList/layout"):
            ci = lay.find("configItem")
            lid = (ci.findtext("name") or "").strip()
            if not lid or lid in seen:
                continue
            seen.add(lid)
            entry = {"id": lid, "name": (ci.findtext("description") or lid).strip(),
                     "short": (ci.findtext("shortDescription") or lid).strip(),
                     "langs": _codes(ci, ("language", "iso639Id")), "countries": _codes(ci, ("country", "iso3166Id")),
                     "extra": fname != "evdev.xml", "variants": []}
            for v in lay.findall("variantList/variant"):
                vc = v.find("configItem")
                vid = (vc.findtext("name") or "").strip()
                if vid:
                    entry["variants"].append({"id": vid, "name": (vc.findtext("description") or vid).strip(),
                                              "langs": _codes(vc, ("language", "iso639Id")) or entry["langs"],
                                              "countries": _codes(vc, ("country", "iso3166Id")) or entry["countries"]})
            cat["layouts"].append(entry)
        for g in root.findall("optionList/group"):
            gid = (g.findtext("configItem/name") or "").strip()
            target = {"lv3": "lv3", "Compose key": "compose", "grp": "grp"}.get(gid)
            if not target:
                continue
            for o in g.findall("option"):
                oid = (o.findtext("configItem/name") or "").strip()
                if oid and oid not in [x for x, _t in cat[target]]:
                    cat[target].append((oid, (o.findtext("configItem/description") or oid).strip()))
    cat["layouts"].sort(key=lambda e: e["name"].lower())
    _cache.update(key=key, cat=cat)
    return cat


def _layout(lid):
    for e in catalog()["layouts"]:
        if e["id"] == lid:
            return e
    return None


def name(lid, var=""):
    e = _layout(lid)
    if not e:
        return lid + ("(%s)" % var if var else "")
    for v in e["variants"]:
        if v["id"] == var:
            return v["name"]
    return e["name"]


def dead_keys(lid, var=""):
    """'dead keys' / 'AltGr dead keys' / 'no dead keys' / '' for a hint beside the name."""
    text = ("%s %s" % (var, name(lid, var))).lower()
    if "nodead" in text or "no dead" in text:
        return "no dead keys"
    if "altgr" in text and ("dead" in text or "intl" in text):
        return "AltGr dead keys"
    if "dead" in text or re.search(r"\bintl\b|-intl|international", text):
        return "dead keys"
    return ""


def all_entries():
    """[{"layout","variant","name","langs","countries","dead"}] of every layout and variant."""
    out = []
    for e in catalog()["layouts"]:
        out.append({"layout": e["id"], "variant": "", "name": e["name"], "langs": e["langs"],
                    "countries": e["countries"], "dead": dead_keys(e["id"])})
        for v in e["variants"]:
            out.append({"layout": e["id"], "variant": v["id"], "name": v["name"], "langs": v["langs"],
                        "countries": v["countries"], "dead": dead_keys(e["id"], v["id"])})
    return out


def _lang_codes(locale):
    lang = langdata.split_name(locale)[0]
    codes = {lang}
    for e in langdata.supported():
        if e.lang == lang:
            codes |= e.codes
    return codes


def for_language(locale, limit=60):
    """Keyboards XKB gives the language of `locale` (de_AT -> German, German (Austria) …): the layout of the
    locale's country first, then the language's plain layouts, then their variants."""
    codes = _lang_codes(locale)
    terr = langdata.split_name(locale)[1]
    out = []
    for x in all_entries():
        if not (codes & x["langs"]):
            continue
        single = len(x["langs"]) == 1
        rank = (0 if terr in x["countries"] else 1 if single else 2) + (3 if x["variant"] else 0)
        out.append((rank, x["name"].lower(), x))
    out.sort(key=lambda r: (r[0], r[1]))
    return [x for _r, _n, x in out[:limit]]


def search(text, entries=None):
    words = [w for w in (text or "").lower().split() if w]
    res = []
    for x in entries if entries is not None else all_entries():
        hay = " ".join((x["name"], x["layout"], x["variant"], " ".join(x["langs"]), " ".join(x["countries"]),
                        x["dead"])).lower()
        if all(w in hay for w in words):
            res.append(x)
    return res


# ------------------------------------------------------------------ tools (fenced in tests)
def tool(prog):
    exe = store.which(prog)
    if not exe:
        raise KeyboardError("%s is not installed" % prog)
    if os.environ.get("NFUA_SETTINGS_CALLS"):
        w = os.environ.get("W", "")
        if not w or not os.path.realpath(exe).startswith(os.path.realpath(w) + "/"):
            raise KeyboardError("a test run uses only stand-in tools (%s is the real one)" % exe)
    return exe


def _run(argv, timeout=10):
    try:
        exe = tool(argv[0])
    except KeyboardError as e:
        return -1, "", str(e)
    return store.run_split([exe] + list(argv[1:]), timeout=timeout)


# ------------------------------------------------------------------ the state
def session_now():
    rc, out, err = _run(["setxkbmap", "-query"], timeout=5)
    d = {"model": "", "layouts": [], "variants": [], "options": [], "ok": rc == 0, "error": "" if rc == 0 else err}
    for line in out.splitlines() if rc == 0 else []:
        k, _c, v = line.partition(":")
        k, v = k.strip(), v.strip()
        if k == "model":
            d["model"] = v
        elif k == "layout":
            d["layouts"] = [x for x in v.split(",")]
        elif k == "variant":
            d["variants"] = v.split(",")
        elif k == "options":
            d["options"] = [o for o in v.split(",") if o]
    d["variants"] = (d["variants"] + [""] * len(d["layouts"]))[:len(d["layouts"])]
    return d


def xfconf_now():
    rc, out, _err = _run(["xfconf-query", "-c", CHANNEL, "-lv"], timeout=5)
    props = {}
    for line in out.splitlines() if rc == 0 else []:
        if line.startswith("/"):
            k, _sp, v = line.partition(" ")
            props[k.strip()] = v.strip()
    return props


def _desktop_keys(path):
    keys = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            sect = None
            for line in f:
                line = line.strip()
                if line.startswith("["):
                    sect = line
                elif sect == "[Desktop Entry]" and "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    keys.setdefault(k.strip(), v.strip())
    except OSError:
        pass
    return keys


def _autostart():
    dirs = [store.config_home("autostart")]
    dirs += [os.path.join(d, "autostart") for d in (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":") if d]
    seen = {}
    for d in dirs:
        try:
            for n in sorted(os.listdir(d)):
                if n.endswith(".desktop") and n not in seen:
                    seen[n] = os.path.join(d, n)
        except OSError:
            continue
    return seen


def _starts(k):
    if k.get("Hidden", "").lower() == "true":
        return False
    only = k.get("OnlyShowIn")
    if only and "XFCE" not in only.upper().split(";"):
        return False
    return "XFCE" not in k.get("NotShowIn", "").upper().split(";")


def _processes():
    root = os.environ.get("NFUA_SETTINGS_PROC") or "/proc"
    out = []
    try:
        names = os.listdir(root)
    except OSError:
        return out
    for n in names:
        if not n.isdigit():
            continue
        try:
            if os.stat(os.path.join(root, n)).st_uid != os.getuid():
                continue
            with open(os.path.join(root, n, "comm"), encoding="utf-8", errors="replace") as f:
                out.append((int(n), f.read().strip()))
        except OSError:
            continue
    return out


def switchers():
    """[{"kind": "switcher"|"tool", "where": "autostart"|"running", "name", ...}]."""
    found = []
    for n, path in _autostart().items():
        if n.startswith(("nfua-welcome",) + tuple(store.names("nfua-settings"))):
            continue
        k = _desktop_keys(path)
        if not _starts(k):
            continue
        text = " ".join((n, k.get("Name", ""), k.get("Exec", "")))
        if SWITCHER_RE.search(text) or any(re.search(r"\b%s\b" % re.escape(s), text) for s in KNOWN_SWITCHERS):
            found.append({"kind": "switcher", "where": "autostart", "name": k.get("Name") or n, "file": path})
        elif TOOL_RE.search(text):
            found.append({"kind": "tool", "where": "autostart", "name": k.get("Name") or n, "file": path})
    names = {f["name"] for f in found}
    for pid, comm in _processes():
        if (comm in KNOWN_SWITCHERS or SWITCHER_RE.search(comm)) and comm not in names:
            found.append({"kind": "switcher", "where": "running", "name": comm, "pid": pid})
            names.add(comm)
    return found


def now():
    s = session_now()
    x = xfconf_now()
    sw = switchers()
    opts = s["options"]
    return {"session": s, "xfconf": x, "xfce_manages": bool(x) and x.get(P_DISABLE, "false").lower() != "true",
            "switch": next((o for o in opts if o.startswith("grp:")), ""),
            "lv3": next((o for o in opts if o.startswith("lv3:")), ""),
            "compose": next((o for o in opts if o.startswith("compose:")), ""),
            "others": sw, "other_switcher": [o for o in sw if o["kind"] == "switcher"],
            "tools": [o for o in sw if o["kind"] == "tool"]}


# ------------------------------------------------------------------ choice -> plan -> apply
def normal(choice, st):
    lays = [str(x).strip() for x in choice.get("layouts") or []]
    if not lays or len(lays) > 4:
        raise KeyboardError("between 1 and 4 keyboards (XKB has 4 groups)")
    var = [str(x).strip() for x in choice.get("variants") or []]
    var = (var + [""] * len(lays))[:len(lays)]
    ok = re.compile(r"^[A-Za-z0-9_()+-]{1,40}$")
    known = {e["id"]: {v["id"] for v in e["variants"]} for e in catalog()["layouts"]}
    for i, lay in enumerate(lays):
        if not ok.match(lay) or lay not in known:
            raise KeyboardError("not a keyboard layout: %r" % lay)
        if var[i] and (not ok.match(var[i]) or var[i] not in known[lay]):
            raise KeyboardError("not a variant of %s: %r" % (lay, var[i]))
    out = {"layouts": lays, "variants": var, "system": bool(choice.get("system"))}
    for key, prefix in (("lv3", "lv3:"), ("compose", "compose:"), ("switch", "grp:")):
        v = str(choice.get(key) or KEEP)
        if v not in (KEEP, NONE) and not (v.startswith(prefix) and v in [o for o, _t in catalog()[key if key != "switch" else "grp"]]):
            raise KeyboardError("not a %s option: %r" % (key, v))
        out[key] = v
    if out["switch"] not in (KEEP,) and st["other_switcher"]:
        out["switch"] = KEEP                       # never on top of another switcher
    return out


def _resolve(v, current):
    return current if v == KEEP else "" if v == NONE else v


def plan(choice, state=None):
    """{"steps": [{"what","argv"}], "notes": [..], "red": [..], "options": [...], "changes": [...]}"""
    st = state or now()
    c = normal(choice, st)
    s, x = st["session"], st["xfconf"]
    notes, red, steps = [], [], []
    grp = _resolve(c["switch"], st["switch"])
    lv3 = _resolve(c["lv3"], st["lv3"])
    compose = _resolve(c["compose"], st["compose"])
    if st["other_switcher"] and choice.get("switch") not in (None, KEEP):
        notes.append("The switch key is left alone: %s already switches layouts."
                     % ", ".join(o["name"] for o in st["other_switcher"]))
    if len(c["layouts"]) > 1 and not grp and not st["other_switcher"]:
        notes.append("No switch key: change the keyboard with the taskbar's layout button.")
    lay, var = ",".join(c["layouts"]), ",".join(c["variants"])

    def xset(prop, kind, value):
        if prop in x:
            return ["xfconf-query", "-c", CHANNEL, "-p", prop, "-s", value]
        return ["xfconf-query", "-c", CHANNEL, "-p", prop, "-n", "-t", kind, "-s", value]

    if not st["xfce_manages"]:
        steps.append({"what": "Let the desktop settings keep the keyboards", "argv": xset(P_DISABLE, "bool", "false")})
        if st["tools"]:
            red.append("%s set%s the keyboard at every sign-in and would undo this; turn %s off in Session and "
                       "Startup (Application Autostart) if the change should stay." % (
                           ", ".join(t["name"] for t in st["tools"]), "s" if len(st["tools"]) == 1 else "",
                           "it" if len(st["tools"]) == 1 else "them"))
    steps.append({"what": "Keyboards for every sign-in: %s" % lay, "argv": xset(P_LAYOUT, "string", lay)})
    steps.append({"what": "Their variants", "argv": xset(P_VARIANT, "string", var)})
    if (grp or P_GROUP in x) and grp != st["switch"]:
        steps.append({"what": "Switch key: %s" % (grp or "none"), "argv": xset(P_GROUP, "string", grp)})
    if compose != st["compose"] or (compose and P_COMPOSE not in x and not st["xfce_manages"]):
        steps.append({"what": "Compose key: %s" % (compose or "none"), "argv": xset(P_COMPOSE, "string", compose)})
    others = [o for o in s["options"] if not o.startswith(("grp:", "lv3:", "compose:"))]
    opts = others + [o for o in (lv3, compose, grp) if o]
    live = ["setxkbmap"] + (["-model", s["model"]] if s.get("model") else []) + \
           ["-layout", lay, "-variant", var, "-option", ""] + (["-option", ",".join(opts)] if opts else [])
    steps.append({"what": "Use them now, in this session", "argv": live})
    if lv3 != st["lv3"] and not c["system"]:
        notes.append("The third-level key lasts until you sign out: the desktop settings keep only keyboards, the "
                     "switch key and the Compose key. Tick \"Also the system default\" to keep it.")
    if c["system"]:
        steps.append({"what": "System default for the sign-in screen and new users (administrator password)",
                      "argv": ["localectl", "--no-convert", "set-x11-keymap", lay, s.get("model") or "pc105", var,
                               ",".join(opts)]})
        red.append("The system default changes the keyboard of the sign-in screen and of every new user on this "
                   "computer. It asks for the administrator password.")
    changes = []
    old = list(zip(s["layouts"], s["variants"]))
    new = list(zip(c["layouts"], c["variants"]))
    if old != new:
        changes.append("Keyboards: %s → %s" % (", ".join(name(a, b) for a, b in old) or "(none)",
                                               ", ".join(name(a, b) for a, b in new)))
    for label, a, b in (("Third-level key", st["lv3"], lv3), ("Compose key", st["compose"], compose),
                        ("Switch key", st["switch"], grp)):
        if a != b:
            changes.append("%s: %s → %s" % (label, option_name(a), option_name(b)))
    return {"steps": steps, "notes": notes, "red": red, "options": opts, "changes": changes,
            "layouts": c["layouts"], "variants": c["variants"], "system": c["system"]}


def option_name(opt):
    if not opt:
        return "none"
    cat = catalog()
    for group in ("lv3", "compose", "grp"):
        for o, t in cat[group]:
            if o == opt:
                return t
    return opt


def backup_file():
    return os.path.join(store.BACKUP_DIR(), "keyboard.previous.json")


def previous():
    try:
        with open(backup_file(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def apply(choice, state=None):
    """Run the plan (gated). Returns {"ok", "done": [what], "failed": [{"what", "error"}]}."""
    why = sysdbus.gate()
    if why:
        raise KeyboardError(why)
    st = state or now()
    p = plan(choice, st)
    os.makedirs(store.BACKUP_DIR(), exist_ok=True)
    with open(backup_file(), "w", encoding="utf-8") as f:
        json.dump({"session": st["session"], "xfconf": {k: v for k, v in st["xfconf"].items()
                                                       if k in (P_DISABLE, P_LAYOUT, P_VARIANT, P_GROUP, P_COMPOSE)}},
                  f, indent=1)
    return _steps(p["steps"], "keyboard")


def _steps(steps, what):
    res = {"ok": True, "done": [], "failed": []}
    for stp in steps:
        rc, _out, err = _run(stp["argv"], timeout=120 if stp["argv"][0] == "localectl" else 20)
        if rc == 0:
            res["done"].append(stp["what"])
        else:
            res["ok"] = False
            res["failed"].append({"what": stp["what"], "error": (err.strip() or "exit %d" % rc)[:300]})
            break
    store.log_change(what, None, [s["argv"] for s in steps], "xfconf keyboard-layout + setxkbmap")
    return res


def undo():
    """Put back the desktop settings and the session's keyboards from before the last change."""
    why = sysdbus.gate()
    if why:
        raise KeyboardError(why)
    prev = previous()
    if not prev:
        raise KeyboardError("there is no earlier keyboard state to put back")
    x = xfconf_now()
    steps = []
    for prop in (P_DISABLE, P_LAYOUT, P_VARIANT, P_GROUP, P_COMPOSE):
        old = prev["xfconf"].get(prop)
        if old is None and prop in x:
            steps.append({"what": "Remove %s" % prop, "argv": ["xfconf-query", "-c", CHANNEL, "-p", prop, "-r"]})
        elif old is not None and old != x.get(prop):
            kind = "bool" if prop == P_DISABLE else "string"
            steps.append({"what": "Put back %s" % prop, "argv": ["xfconf-query", "-c", CHANNEL, "-p", prop] +
                          (["-s", old] if prop in x else ["-n", "-t", kind, "-s", old])})
    s = prev["session"]
    steps.append({"what": "Keyboards of the session as before", "argv":
                  ["setxkbmap"] + (["-model", s["model"]] if s.get("model") else []) +
                  ["-layout", ",".join(s["layouts"]), "-variant", ",".join(s["variants"]), "-option", ""] +
                  (["-option", ",".join(s["options"])] if s["options"] else [])})
    res = _steps(steps, "keyboard (undo)")
    if res["ok"]:
        os.unlink(backup_file())
    return res
