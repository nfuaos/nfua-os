"""Step 3: optional components, through App Installer only.

The list and the plan come from `nfua-install --extras --json` / `nfua-install --extras ID...
--json`. Welcome installs nothing itself: on Finish it opens App Installer's Components & Extras
page and hands it the ticked ids (`--select ID...` when App Installer has it; else the page
opens and the result page names what to tick).

The step also opens the photo import (`nfua-import`), which has no menu entry of its own on NFUA OS
(M3 W-DEFAULTS): `open_import()`, gated like everything else (no automation session, stand-ins in tests).

When speech/dictation (`voice`, `dictate`, `speech`, `nfua-voice`, `nfua-dictate`) is picked here,
Welcome binds its free Xfce shortcuts (`<Super>c`, `Menu` -> `nfua-voice`; `<Super>h`, `Scroll_Lock`
-> `nfua-dictate`) at Finish so speech works once installed, while fresh installs without speech
leave `Menu` unbound.
"""
import json
import os
import re
import shlex
import subprocess

from . import safety

SELECT_FLAG = "--select"
SPEECH_CHANNEL = "xfce4-keyboard-shortcuts"
SPEECH_SCAN_PREFIXES = ("/commands/custom/", "/commands/default/", "/xfwm4/custom/", "/xfwm4/default/")
VOICE_HOTKEYS = (("<Super>c", "nfua-voice"), ("Menu", "nfua-voice"))
DICTATE_HOTKEYS = (("<Super>h", "nfua-dictate"), ("Scroll_Lock", "nfua-dictate"))
_MODS = {"super": "Super", "mod4": "Super", "primary": "Primary", "control": "Primary", "ctrl": "Primary",
         "alt": "Alt", "mod1": "Alt", "shift": "Shift"}
_MOD_ORDER = ("Primary", "Shift", "Alt", "Super")
_ACCEL_RE = re.compile(r"^((?:<[A-Za-z0-9]+>)*)([A-Za-z0-9_]+)$")


def command():
    from nfua_common import apps
    return apps.command("nfua-install")


def now():
    """{"available", "components": [{id, name, state, detail}], "bundles": [{id, name, parts}], "error"?}."""
    cmd = command()
    d = {"available": bool(cmd), "components": [], "bundles": []}
    if not cmd:
        d["error"] = "App Installer is not installed."
        return d
    rc, out, err = safety.run([cmd, "--extras", "--json"], read_only=True, timeout=60)
    try:
        if rc != 0:
            raise ValueError(err.strip() or "exit %d" % rc)
        j = json.loads(out)
        d["components"] = [c for c in j.get("components", []) if c.get("id")]
        d["bundles"] = [b for b in j.get("bundles", []) if b.get("id")]
    except (ValueError, AttributeError) as e:
        d["error"] = "App Installer gave no list: %s" % str(e)[:200]
    return d


def normal(ids):
    if isinstance(ids, str):
        ids = [x for x in ids.replace(",", " ").split() if x]
    out = []
    for i in ids or []:
        i = str(i).strip()
        if not i or not all(ch.isalnum() or ch in "-_." for ch in i):
            raise ValueError("not a component id: %r" % i)
        if i not in out:
            out.append(i)
    return out


def plan(ids):
    """App Installer's own plan for the ids: {"apt", "steps", "unavailable", "already"} (+ "error")."""
    ids = normal(ids)
    if not ids:
        return {"nothing": True}
    cmd = command()
    if not cmd:
        return {"error": "App Installer is not installed."}
    rc, out, err = safety.run([cmd, "--extras"] + ids + ["--json"], read_only=True, timeout=60)
    try:
        if rc != 0:
            raise ValueError(err.strip() or "exit %d" % rc)
        return json.loads(out)
    except ValueError as e:
        return {"error": "App Installer gave no plan: %s" % str(e)[:200]}


def can_select():
    cmd = command()
    if not cmd:
        return False
    rc, out, _err = safety.run([cmd, "--help"], read_only=True, timeout=20)
    return rc == 0 and SELECT_FLAG in out


def launch_argv(ids, select=None):
    cmd = command()
    if not cmd:
        return None
    argv = [cmd, "--page", "extras"]
    ids = normal(ids)
    if ids and (can_select() if select is None else select):
        argv += [SELECT_FLAG] + ids
    return argv


def launch(ids):
    """Open App Installer with the ticked ids (gated). {"ok", "argv", "handed": bool, "error"?}."""
    safety.require()
    ids = normal(ids)
    if not ids:
        return {"ok": True, "argv": None, "handed": False}
    argv = launch_argv(ids)
    if not argv:
        return {"ok": False, "argv": None, "handed": False, "error": "App Installer is not installed."}
    safety.check_program(argv[0])
    try:
        from nfua_common import scale
        env = scale.child_env(drop_prefixes=("NFUA_WELCOME_",)) if not safety.in_harness() else dict(os.environ)
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env=env, start_new_session=True, cwd=os.path.expanduser("~"))
    except OSError as e:
        return {"ok": False, "argv": argv, "handed": False, "error": str(e)}
    return {"ok": True, "argv": argv, "handed": SELECT_FLAG in argv}


IMPORT = "nfua-import"


def import_command():
    """The photo import's command (nfua-import), or None when it is not installed."""
    from nfua_common import apps
    return apps.command(IMPORT)


def open_import():
    """Start the photo import now (gated). {"ok", "argv", "error"?}."""
    safety.require()
    cmd = import_command()
    if not cmd:
        return {"ok": False, "argv": None, "error": "Import photos and videos is not installed."}
    safety.check_program(cmd)
    argv = [cmd]
    try:
        from nfua_common import scale
        env = scale.child_env(drop_prefixes=("NFUA_WELCOME_",)) if not safety.in_harness() else dict(os.environ)
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env=env, start_new_session=True, cwd=os.path.expanduser("~"))
    except OSError as e:
        return {"ok": False, "argv": argv, "error": str(e)}
    return {"ok": True, "argv": argv}


def _canon_accel(accel):
    one = re.sub(r"\s+", "", accel or "")
    m = _ACCEL_RE.match(one)
    if not m:
        return one
    mods = {_MODS[x.lower()] for x in re.findall(r"<([A-Za-z0-9]+)>", m.group(1)) if x.lower() in _MODS}
    key = m.group(2)
    return "".join("<%s>" % x for x in _MOD_ORDER if x in mods) + (key.lower() if len(key) == 1 else key)


def _runs_command(value, cmd):
    try:
        words = shlex.split(value or "")
    except ValueError:
        words = (value or "").split()
    return any(os.path.basename(w) == cmd for w in words if not ("=" in w and not w.startswith("/")))


def speech_hotkeys_for(ids, catalog=None):
    """[(accel, command), ...] to bind for speech/dictation ids, or [] when none are speech-related."""
    ids = normal(ids)
    if not ids:
        return []
    cat = catalog or {}
    bundles = {b.get("id"): b for b in cat.get("bundles", []) if b.get("id")}
    comps = {c.get("id"): c for c in cat.get("components", []) if c.get("id")}
    expanded = []
    for cid in ids:
        if cid in bundles:
            for part in bundles[cid].get("parts", []):
                if not str(part).startswith("apt:") and part not in expanded:
                    expanded.append(part)
        if cid not in expanded:
            expanded.append(cid)
    want_voice = False
    want_dictate = False
    for cid in expanded:
        low = cid.lower()
        comp = comps.get(cid) or {}
        mods = {str(s.get("module", "")).lower() for s in comp.get("steps", []) if isinstance(s, dict)}
        if low in ("voice", "speech"):
            want_voice = True
            want_dictate = True
        elif low == "nfua-voice" or "nfua-voice" in mods:
            want_voice = True
        if low in ("dictate", "nfua-dictate") or "nfua-dictate" in mods:
            want_dictate = True
    out = []
    if want_voice:
        out.extend(VOICE_HOTKEYS)
    if want_dictate:
        out.extend(DICTATE_HOTKEYS)
    dedup = []
    seen = set()
    for accel, cmd in out:
        if accel not in seen:
            seen.add(accel)
            dedup.append((accel, cmd))
    return dedup


def _xfconf_shortcuts():
    rc, out, _err = safety.run(["xfconf-query", "-c", SPEECH_CHANNEL, "-lv"], read_only=True, timeout=5)
    if rc != 0:
        return None
    bindings = {}
    for line in out.splitlines():
        prop, _, val = line.partition(" ")
        val = val.strip()
        if not val:
            continue
        for prefix in SPEECH_SCAN_PREFIXES:
            if prop.startswith(prefix):
                rest = prop[len(prefix):]
                if "/" not in rest and rest != "override":
                    bindings.setdefault(_canon_accel(rest), (prop, val))
                break
    return bindings


def plan_speech_hotkeys(ids, catalog=None):
    """Read-only plan for speech hotkeys implied by `ids`."""
    wanted = speech_hotkeys_for(ids, catalog)
    if not wanted:
        return []
    now = _xfconf_shortcuts()
    if now is None:
        return [{"keys": k, "command": c, "do": "skipped", "why": "no Xfce settings service"} for k, c in wanted]
    out = []
    for accel, cmd in wanted:
        hit = now.get(_canon_accel(accel))
        prop = "/commands/custom/" + accel
        if hit is None:
            out.append({"keys": accel, "command": cmd, "do": "bind", "prop": prop})
        elif hit[0].startswith("/commands/") and _runs_command(hit[1], cmd):
            out.append({"keys": accel, "command": cmd, "do": "keep", "now": hit[1], "prop": hit[0]})
        else:
            out.append({"keys": accel, "command": cmd, "do": "taken", "now": hit[1], "prop": hit[0]})
    return out


def _xfconf_set(prop, value, kind):
    rc_q, _o, _e = safety.run(["xfconf-query", "-c", SPEECH_CHANNEL, "-p", prop], read_only=True, timeout=5)
    if rc_q == 0:
        return safety.run(["xfconf-query", "-c", SPEECH_CHANNEL, "-p", prop, "-s", value], read_only=False, timeout=5)
    return safety.run(["xfconf-query", "-c", SPEECH_CHANNEL, "-p", prop, "-n", "-t", kind, "-s", value],
                      read_only=False, timeout=5)


def bind_speech_hotkeys(ids, catalog=None):
    """Bind free speech hotkeys for `ids` via xfconf-query (gated)."""
    safety.require()
    items = plan_speech_hotkeys(ids, catalog)
    res = {"ok": True, "bound": [], "kept": [], "taken": [], "skipped": [], "failed": []}
    for item in items:
        do = item["do"]
        if do == "bind":
            rc, _o, err = _xfconf_set(item["prop"], item["command"], "string")
            if rc == 0:
                rc2, _o2, err2 = _xfconf_set(item["prop"] + "/startup-notify", "false", "bool")
                if rc2 == 0:
                    res["bound"].append(item)
                else:
                    res["failed"].append(dict(item, error=err2.strip() or "exit %d" % rc2))
            else:
                res["failed"].append(dict(item, error=err.strip() or "exit %d" % rc))
        elif do == "keep":
            res["kept"].append(item)
        elif do == "taken":
            res["taken"].append(item)
        else:
            res["skipped"].append(item)
    res["ok"] = not res["failed"]
    return res
