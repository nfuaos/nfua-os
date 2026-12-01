"""What a command does, in words: shell actions (data/actions.json), installed programs
(desktop files), window manager actions (data/wm-actions.json)."""
import json
import os
import re
import shlex

from . import names

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "data")
_cache = {}


def data(name):
    if name not in _cache:
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            _cache[name] = json.load(f)
    return _cache[name]


def split(command):
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


_SKIP = re.compile(r"^(env|nice|ionice|setsid|exec|nohup|python[0-9.]*|bash|sh)$")


def program_and_args(command):
    """('nfua-run', ['--x']) from a command line: wrappers (env, python3, VAR=x) skipped, a
    `run.py` / `main.py` / `app.py` is named by its folder, old names become NFUA names."""
    words = split(command)
    i, wrapper = 0, False
    while i < len(words):
        w = words[i]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w):
            i += 1
            continue
        if _SKIP.match(os.path.basename(w)):
            wrapper = True
            i += 1
            continue
        if wrapper and w.startswith("-"):
            i += 1
            continue
        break
    if i >= len(words):
        return None, []
    w = words[i]
    base = os.path.basename(w)
    if base in ("run.py", "main.py", "app.py") and "/" in w:
        base = os.path.basename(os.path.dirname(w))
    elif base.endswith(".py"):
        base = base[:-3]
    return names.canonical(base), words[i + 1:]


def shell_action(command):
    """The catalog entry for COMMAND, or None."""
    prog, args = program_and_args(command)
    if not prog:
        return None
    best, best_len = None, -1
    for a in data("actions.json")["actions"]:
        if a["program"] != prog:
            continue
        want = a.get("args", [])
        if args[:len(want)] == want and len(want) > best_len:
            best, best_len = a, len(want)
    return best


def action_by_id(aid):
    for a in data("actions.json")["actions"]:
        if a["id"] == aid:
            return a
    return None


def wm_label(action):
    d = data("wm-actions.json")
    if action in d["actions"]:
        return d["actions"][action]
    for pat, text in d.get("patterns", {}).items():
        m = re.match(pat, action)
        if m:
            return text.format(*m.groups())
    return action.replace("_key", "").replace("_", " ").capitalize()


def wm_modal(action):
    return action in data("wm-actions.json").get("modal", [])


# ---- installed programs (desktop files)

def application_dirs():
    home = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    dirs = [home] + [d for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    return [os.path.join(d, "applications") for d in dirs]


def _read_desktop(path):
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            group = None
            for line in f:
                line = line.strip()
                if line.startswith("["):
                    group = line
                    continue
                if group == "[Desktop Entry]" and "=" in line:
                    k, v = line.split("=", 1)
                    out.setdefault(k.strip(), v.strip())
    except OSError:
        return None
    return out


_programs = None


def programs(reload=False):
    """[{id, name, exec, program, icon, path}] of the installed desktop files (first one of an id
    wins, like the menu)."""
    global _programs
    if _programs is not None and not reload:
        return _programs
    seen, out = set(), []
    for d in application_dirs():
        if not os.path.isdir(d):
            continue
        for root, _dirs, files in os.walk(d):
            for fn in sorted(files):
                if not fn.endswith(".desktop"):
                    continue
                did = os.path.relpath(os.path.join(root, fn), d).replace("/", "-")
                if did in seen:
                    continue
                seen.add(did)
                e = _read_desktop(os.path.join(root, fn))
                if not e or e.get("Type", "Application") != "Application" or not e.get("Exec"):
                    continue
                exe = re.sub(r"\s*%[fFuUdDnNickvm]", "", e["Exec"]).strip()
                prog, _ = program_and_args(exe)
                out.append({"id": did, "name": e.get("Name", did), "exec": exe, "program": prog,
                            "icon": e.get("Icon", ""), "path": os.path.join(root, fn),
                            "hidden": e.get("NoDisplay") == "true" or e.get("Hidden") == "true"})
    _programs = out
    return out


def _norm(cmd):
    return " ".join(split(cmd))


def program_label(command):
    """(label, desktop id or None) for a command: a desktop file with the same Exec, else the one
    desktop file of the same program, else the program's file name."""
    n = _norm(command)
    prog, args = program_and_args(command)
    if prog in ("xdg-open", "gio", "kde-open", "exo-open") and args:
        from urllib.parse import unquote
        target = unquote(args[-1])
        return "Open " + (target if len(target) <= 60 else target[:57] + "..."), None
    same_prog = []
    for p in programs():
        if _norm(p["exec"]) == n:
            return p["name"], p["id"]
        if prog and p["program"] == prog:
            same_prog.append(p)
    visible = [p for p in same_prog if not p["hidden"]] or same_prog
    plain = [p for p in visible if not program_and_args(p["exec"])[1]] or visible
    if plain and not args:
        return plain[0]["name"], plain[0]["id"]
    plain = [p for p in visible if not program_and_args(p["exec"])[1]]
    if len(plain) == 1:
        return plain[0]["name"] + " " + " ".join(args), plain[0]["id"]
    if not prog:
        return command, None
    return (prog + (" " + " ".join(args) if args else "")).strip(), None
