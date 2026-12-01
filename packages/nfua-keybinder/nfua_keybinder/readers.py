"""Readers: every key binding of this desktop, with its source. Read-only."""
import os
import shutil
import subprocess
import xml.etree.ElementTree as ET

from . import catalog, combo, names, xkb
from .model import Binding

CHANNEL = "xfce4-keyboard-shortcuts"
ENV_XFCONF = "NFUA_KEYBINDER_XFCONF"        # auto (default) | query | files
ENV_APPS_TOML = "NFUA_KEYBINDER_APPS_TOML"  # tests: a stand-in for the shell's apps.toml

SOURCE_LABELS = {
    "xfconf-commands": "Keyboard shortcuts (commands)",
    "xfconf-wm": "Window manager shortcuts",
    "xkb": "Keyboard map option",
    "shell": "Shell app (expected key)",
    "remaps": "Key Binder key remap",
}


# ---------------------------------------------------------------- xfconf

def parse_query_output(text):
    """`xfconf-query -c … -lv` -> {path: value}."""
    out = {}
    for line in text.splitlines():
        if not line.startswith("/"):
            continue
        parts = line.split(None, 1)
        out[parts[0]] = parts[1].strip() if len(parts) > 1 else ""
    return out


def query_channel(channel=CHANNEL, timeout=4):
    exe = shutil.which("xfconf-query")
    if not exe or not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return None
    try:
        r = subprocess.run([exe, "-c", channel, "-lv"], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    return parse_query_output(r.stdout)


def channel_files(channel=CHANNEL):
    """The channel's files, lowest priority first (system dirs, then the user's)."""
    rel = os.path.join("xfce4", "xfconf", "xfce-perchannel-xml", channel + ".xml")
    dirs = [d for d in (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":") if d]
    user = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    out = [os.path.join(d, rel) for d in reversed(dirs)] + [os.path.join(user, rel)]
    return [p for p in out if os.path.isfile(p)]


def parse_channel_xml(path, into=None):
    """Values of one channel file merged INTO a dict (a node without a value hides nothing)."""
    out = {} if into is None else into
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return out

    def walk(node, prefix):
        for p in node.findall("property"):
            name = p.get("name")
            if name is None:
                continue
            path = prefix + "/" + name
            t = p.get("type", "empty")
            if t not in ("empty", "array") and p.get("value") is not None:
                out[path] = p.get("value")
            elif t not in ("empty", "array"):
                out[path] = ""
            walk(p, path)
    walk(root, "")
    return out


def file_channel(channel=CHANNEL):
    vals = {}
    files = channel_files(channel)
    for f in files:
        parse_channel_xml(f, vals)
    return vals, files


def read_channel():
    """({path: value}, how, files): live values through xfconf-query, else the channel files."""
    mode = (os.environ.get(ENV_XFCONF) or "auto").lower()
    if mode in ("auto", "query"):
        v = query_channel()
        if v is not None:
            return v, "xfconf-query", []
        if mode == "query":
            return {}, "xfconf-query failed", []
    vals, files = file_channel()
    return vals, "files", files


def _sets(values, group):
    sets = {"custom": {}, "default": {}}
    for path, v in values.items():
        parts = path.split("/")
        if len(parts) < 4 or parts[1] != group or parts[2] not in sets:
            continue
        accel = parts[3]
        if len(parts) == 4:
            if accel == "override":
                continue
            sets[parts[2]].setdefault(accel, {})["value"] = v
        elif len(parts) == 5:
            sets[parts[2]].setdefault(accel, {})[parts[4]] = v
    for s in sets.values():
        for accel in [a for a, d in s.items() if "value" not in d]:
            del s[accel]
    return sets


def _command_binding(src, setname, accel, entry, state, where):
    v = entry["value"]
    action = {"type": "command", "value": v}
    if "startup-notify" in entry:
        action["startup_notify"] = entry["startup-notify"].lower() == "true"
    if v == "":
        kind, label = "disabled", "Does nothing (disabled)"
    else:
        a = catalog.shell_action(v)
        if a:
            kind, label = "shell", a["label"]
            action["shell"] = a["id"]
        else:
            kind = "program"
            label, did = catalog.program_label(v)
            if did:
                action["desktop"] = did
    return kind, label, action


def _wm_binding(v):
    action = {"type": "wm", "value": v}
    if v in ("", "none"):
        return "disabled", "Does nothing (disabled)", action, ""
    return "window", catalog.wm_label(v), action, ("only while moving, resizing or switching windows"
                                                    if catalog.wm_modal(v) else "")


def xfconf_bindings(values):
    out = []
    for group, src in (("commands", "xfconf-commands"), ("xfwm4", "xfconf-wm")):
        override = values.get("/%s/custom/override" % group, "false").lower() == "true"
        sets = _sets(values, group)
        live_name = "custom" if override else "default"
        other_name = "default" if override else "custom"
        live, other = sets[live_name], sets[other_name]
        for setname, entries, state in ((live_name, live, "active"),
                                        (other_name, {a: e for a, e in other.items() if a not in live}, "inactive")):
            for accel, entry in sorted(entries.items()):
                where = "%s /%s/%s/%s" % (CHANNEL, group, setname, accel)
                note = ""
                if group == "commands":
                    kind, label, action = _command_binding(src, setname, accel, entry, state, where)
                else:
                    kind, label, action, note = _wm_binding(entry["value"])
                parsed = combo.parse_accel(accel)
                if parsed is None:
                    mods, keysym = frozenset(), accel
                    note = (note + "; " if note else "") + "shortcut text not understood"
                else:
                    mods, keysym = parsed
                default = None
                changed = False
                if state == "active" and setname == "custom":
                    d = sets["default"].get(accel)
                    if d is None:
                        changed = True
                    elif d["value"] != entry["value"]:
                        changed = True
                        if group == "commands":
                            dk, dl, da = _command_binding(src, "default", accel, d, state, where)
                        else:
                            dk, dl, da, _ = _wm_binding(d["value"])
                        default = {"kind": dk, "label": dl, "action": da}
                if state == "inactive":
                    note = (note + "; " if note else "") + (
                        "a default: your own list replaces the defaults" if setname == "default"
                        else "your own list is switched off (override = false)")
                out.append(Binding("%s:%s:%s" % (src, setname, accel), mods, keysym, kind, label,
                                   {"id": src, "label": SOURCE_LABELS[src]}, where, action,
                                   state=state, default=default, changed=changed, editable=True,
                                   note=note, accel=accel))
    return out


# ---------------------------------------------------------------- XKB options

def xkb_bindings(spec, km):
    out = []
    desc = xkb.option_descriptions(spec.rules)
    changed_keys = set()
    for opt, key, g, lv, before, after in xkb.option_changes(spec):
        if key is None:
            continue
        if lv == 1 and (opt, key) in changed_keys:
            continue
        changed_keys.add((opt, key))
        b = Binding("xkb:%s:%s:%d" % (opt, key, lv), {"shift"} if lv else set(), before or after,
                    "remap", "%s gives %s" % (physical_name(km, key), combo.key_text(after) if after else "nothing"),
                    {"id": "xkb", "label": SOURCE_LABELS["xkb"]}, "XKB option %s" % opt,
                    {"type": "remap", "option": opt, "key": key, "from": before, "to": after},
                    editable=True, note=desc.get(opt, ""))
        b.keys = [key]
        b.display = physical_name(km, key) + (" (with Shift)" if lv else "")
        b.accel = None
        out.append(b)
    return out


PHYSICAL = {"CAPS": "Caps Lock", "COMP": "Menu key", "MENU": "Menu key", "LWIN": "Left Super",
            "RWIN": "Right Super", "LALT": "Left Alt", "RALT": "Right Alt", "LCTL": "Left Ctrl",
            "RCTL": "Right Ctrl", "LFSH": "Left Shift", "RTSH": "Right Shift", "ESC": "Esc",
            "BKSP": "Backspace", "TAB": "Tab", "RTRN": "Enter", "SPCE": "Space", "PRSC": "Print Screen",
            "SCLK": "Scroll Lock", "PAUS": "Pause", "INS": "Insert", "DELE": "Delete", "HOME": "Home",
            "END": "End", "PGUP": "Page Up", "PGDN": "Page Down", "NMLK": "Num Lock", "LSGT": "< > key"}


def physical_name(km, key):
    if key in PHYSICAL:
        return PHYSICAL[key]
    sym = km.sym(key, 0, 0) if km else None
    return combo.key_text(sym) if sym else key


# ---------------------------------------------------------------- own key -> key remaps

def own_remap_bindings(km):
    from . import store
    out = []
    for key, sym in sorted(store.read_remaps().items()):
        b = Binding("remaps:%s" % key, set(), (km.sym(key, 0, 0) if km else None) or key, "remap",
                    "%s gives %s" % (physical_name(km, key), combo.key_text(sym)),
                    {"id": "remaps", "label": SOURCE_LABELS["remaps"]}, store.remaps_file(),
                    {"type": "remap", "key": key, "to": sym, "own": True}, editable=True,
                    note="applied by Key Binder at sign-in, after the keyboard setup")
        b.keys = [key]
        b.display = physical_name(km, key)
        b.accel = None
        out.append(b)
    return out


# ---------------------------------------------------------------- key watchers

def autostart_dirs():
    user = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    dirs = [d for d in (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":") if d]
    return [os.path.join(user, "autostart")] + [os.path.join(d, "autostart") for d in dirs]


def autostart_state(program):
    """('active' | 'inactive', path) of the program's autostart entry, or (None, None). The user's
    folder hides the system's entry of the same name."""
    for d in autostart_dirs():
        for alias in names.aliases(program):
            p = os.path.join(d, alias + ".desktop")
            if os.path.isfile(p):
                hidden = False
                try:
                    with open(p, encoding="utf-8", errors="replace") as f:
                        for line in f:
                            if line.strip().replace(" ", "").lower() == "hidden=true":
                                hidden = True
                except OSError:
                    pass
                return ("inactive" if hidden else "active"), p
    return None, None


def watcher_bindings():
    out = []
    for w in catalog.data("watchers.json")["watchers"]:
        state, path = autostart_state(w["program"])
        if state is None:
            # a program still being built: its keys are reserved ("planned") until it is installed
            if not w.get("planned") or names.command(w["program"])[0]:
                continue
            state, path = "planned", "planned: %s is not installed yet" % w["program"]
        for i, b in enumerate(w["bindings"]):
            shell = catalog.action_by_id(b["shell"]) if b.get("shell") else None
            kind = w.get("kind", "shell")
            label = b.get("label") or (shell or {}).get("label", "")
            action = {"type": "watcher", "value": w["program"], "watcher": w["id"]}
            if shell:
                action["shell"] = shell["id"]
            note = b.get("note", "")
            if state == "inactive":
                note = (note + "; " if note else "") + "its autostart entry is hidden"
            elif state == "planned":
                note = (note + "; " if note else "") + "planned: reserved until %s is installed" % w["program"]
            src = {"id": "watcher:" + w["id"], "label": w["source"]}
            if "chord" in b:
                chord = frozenset(b["chord"])
                for m in combo.MODS:
                    if m not in chord:
                        continue
                    bb = Binding("watcher:%s:%d:%s" % (w["id"], i, m), chord - {m}, combo.MOD_KEYSYMS[m][0],
                                 kind, label, src, path, action, trigger=b.get("trigger"), state=state,
                                 note=note)
                    bb.chord = chord
                    bb.place_syms = list(combo.MOD_KEYSYMS[m])
                    out.append(bb)
            else:
                out.append(Binding("watcher:%s:%d" % (w["id"], i), b.get("mods", []), b["keysym"], kind,
                                   label, src, path, action, trigger=b.get("trigger"), state=state,
                                   note=note))
    return out


# ---------------------------------------------------------------- the shell's expected keys

def apps_toml_path():
    p = os.environ.get(ENV_APPS_TOML)
    if p:
        return p
    d = names.shell_dir()
    return os.path.join(d, "apps.toml") if d else None


def shell_expectations():
    """[(app id, accel)] of the shell's apps.toml `hotkeys`."""
    p = apps_toml_path()
    if not p or not os.path.isfile(p):
        return []
    try:
        import tomllib
        with open(p, "rb") as f:
            d = tomllib.load(f)
    except Exception:
        return []
    out = []
    for app in d.get("app", []):
        for hk in app.get("hotkeys", []) or []:
            out.append((app.get("id", "?"), hk))
    return out


def _accel_key(accel):
    p = combo.parse_accel(accel)
    if p is None:
        return None
    mods, k = p
    return mods, (k.lower() if len(k) == 1 else k)


def apply_expectations(bindings):
    extra = []
    for app, hk in shell_expectations():
        want = _accel_key(hk)
        hit = [b for b in bindings if b.state == "active" and b.source["id"] == "xfconf-commands"
               and b.accel and _accel_key(b.accel) == want]
        for b in hit:
            b.expected_by.append(app)
        if not hit and want is not None:
            mods, keysym = want
            b = Binding("shell:%s:%s" % (app, hk), mods, keysym, "shell",
                        "Expected by the shell app '%s', but not bound" % app,
                        {"id": "shell", "label": SOURCE_LABELS["shell"]}, apps_toml_path() or "",
                        {"type": "expected", "value": hk}, state="missing")
            b.expected_by.append(app)
            extra.append(b)
    return extra


# ---------------------------------------------------------------- all of it

def place(bindings, km, known_keys=()):
    """Fill each binding's physical keys from the keymap."""
    known = set(known_keys)
    for b in bindings:
        if b.keys:
            continue
        syms = getattr(b, "place_syms", None) or ([b.keysym] if b.keysym else [])
        keys = []
        for s in syms:
            ks = km.find(s) if km else []
            if not ks and km and not s.startswith("XF86"):
                ks = km.find("XF86" + s)
            inside = [k for k in ks if k in known]
            keys.extend(inside or ks)
        b.keys = sorted(set(keys)) or ["sym:" + (b.keysym or "?")]
    return bindings


def conflicts(bindings):
    """Two or more ACTIVE bindings with different actions on one key + layer + trigger. A planned
    watcher's key counts too (a clash to settle before that program is installed): `planned`."""
    groups = {}
    for b in bindings:
        if b.state not in ("active", "planned") or b.source["id"] in ("xkb", "remaps"):   # a remap is what the key gives, not an action on it
            continue
        for k in b.keys:
            groups.setdefault((k, b.mods, b.trigger), []).append(b)
    out = []
    for (k, mods, trig), bs in sorted(groups.items(), key=lambda x: (x[0][0], sorted(x[0][1]), x[0][2] or "")):
        meanings = {b.action.get("shell") or (b.action.get("type"), b.action.get("value")) for b in bs}
        if len(bs) > 1 and len(meanings) > 1:
            out.append({"key": k, "layer": combo.layer_name(mods), "combo": bs[0].combo,
                        "bindings": [b.id for b in bs], "labels": [b.label for b in bs],
                        "planned": any(b.state == "planned" for b in bs)})
    return out


class Result:
    def __init__(self):
        self.spec = None
        self.keymap = None
        self.bindings = []
        self.sources = []
        self.conflicts = []
        self.errors = []
        self.values = {}

    def active(self):
        return [b for b in self.bindings if b.state == "active"]

    def on_key(self, key, layer=None, states=("active",)):
        return [b for b in self.bindings if key in b.keys and b.state in states
                and (layer is None or b.mods == layer)]

    def as_dict(self):
        from . import APP, VERSION
        counts = {}
        for b in self.bindings:
            counts.setdefault(b.state, 0)
            counts[b.state] += 1
        kinds = {}
        for b in self.active():
            kinds[b.kind] = kinds.get(b.kind, 0) + 1
        return {"app": APP, "version": VERSION, "xkb": self.spec.as_dict() if self.spec else None,
                "layouts": self.keymap.layout_names if self.keymap else [],
                "sources": self.sources, "counts": {"bindings": len(self.bindings), "by_state": counts,
                                                    "active_by_kind": kinds,
                                                    "conflicts": len(self.conflicts)},
                "bindings": [b.as_dict() for b in self.bindings], "conflicts": self.conflicts,
                "errors": self.errors}


def collect(known_keys=None):
    if known_keys is None:
        from . import keyboard
        known_keys = keyboard.all_keys()
    r = Result()
    r.spec = xkb.query_names()
    try:
        r.keymap = xkb.keymap(r.spec)
    except Exception as e:  # a broken spec still lists the shortcuts
        r.errors.append("keymap: %s" % e)
        try:
            r.keymap = xkb.keymap(xkb.Spec())
        except Exception:
            r.keymap = None

    values, how, files = read_channel()
    r.values = values
    xb = xfconf_bindings(values)
    r.sources.append({"id": "xfconf-commands", "label": SOURCE_LABELS["xfconf-commands"], "how": how,
                      "files": files, "count": sum(1 for b in xb if b.source["id"] == "xfconf-commands")})
    r.sources.append({"id": "xfconf-wm", "label": SOURCE_LABELS["xfconf-wm"], "how": how,
                      "files": files, "count": sum(1 for b in xb if b.source["id"] == "xfconf-wm")})
    kb = []
    if r.keymap is not None:
        try:
            kb = xkb_bindings(r.spec, r.keymap)
        except Exception as e:
            r.errors.append("xkb options: %s" % e)
    r.sources.append({"id": "xkb", "label": SOURCE_LABELS["xkb"], "how": r.spec.origin,
                      "options": r.spec.option_list, "count": len(kb)})
    wb = watcher_bindings()
    seen = {}
    for b in wb:
        seen.setdefault(b.source["id"], [b.source["label"], b.where, 0])[2] += 1
    for sid, (label, where, n) in seen.items():
        r.sources.append({"id": sid, "label": label, "how": "autostart", "files": [where], "count": n})
    ob = own_remap_bindings(r.keymap)
    if ob:
        r.sources.append({"id": "remaps", "label": SOURCE_LABELS["remaps"], "how": "own file",
                          "files": [ob[0].where], "count": len(ob)})
    r.bindings = xb + kb + ob + wb
    missing = apply_expectations(r.bindings)
    r.bindings += missing
    r.sources.append({"id": "shell", "label": SOURCE_LABELS["shell"], "how": "apps.toml",
                      "files": [apps_toml_path()] if apps_toml_path() else [],
                      "count": len(shell_expectations()), "missing": len(missing)})
    place(r.bindings, r.keymap, known_keys)
    r.conflicts = conflicts(r.bindings)
    return r
