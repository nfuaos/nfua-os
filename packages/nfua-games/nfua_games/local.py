"""Games outside Steam, read only: the folders in ~/Games (each with its own Proton prefix and a
launcher), game menu entries / desktop shortcuts (Categories=Game), and the games added in the
Game Library itself (`games.json` in its config folder).

Where: $NFUA_GAMES_DIR (else ~/Games); menu entries in $NFUA_GAMES_DESKTOP_DIRS (os.pathsep
separated; else ~/.local/share/applications and the desktop folder).
"""
import configparser
import glob
import json
import os
import re
import shlex

from nfua_common import config, paths

from . import SHORT

EXE_SKIP = re.compile(r"(unins\d*|setup|install|vcredist|dxsetup|dotnet|crash|report|redist|ue4prereq|launcherpatcher)",
                      re.I)
TOOL_IN_TEXT = re.compile(r"(GE-Proton[\w.\-]*|Proton(?: -)? (?:Experimental|\d+\.\d+)|proton-ge[\w.\-]*)", re.I)
STEAM_ID_IN_TEXT = re.compile(r"(?:rungameid/|-applaunch\s+|APP_ID=[\"']?)(\d{2,10})")
FIX_FILES = re.compile(r"\.asi$|widescreen|fusionfix|ultrawide", re.I)
FIX_SKIP_EXT = (".ini", ".cfg", ".txt", ".log", ".json", ".md", ".bak")
NOT_GAME_CATS = {"Utility", "System", "Network", "Settings", "AudioVideo", "Development", "Office", "Recorder"}


def games_dir(environ=None):
    env = os.environ if environ is None else environ
    return env.get("NFUA_GAMES_DIR") or os.path.join(os.path.expanduser("~"), "Games")


def desktop_dirs(environ=None):
    env = os.environ if environ is None else environ
    given = env.get("NFUA_GAMES_DESKTOP_DIRS")
    if given is not None:
        return [d for d in given.split(os.pathsep) if d]
    home = os.path.expanduser("~")
    out = [os.path.join(env.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share"), "applications")]
    out.append(_xdg_desktop(home, env))
    return out


def _xdg_desktop(home, env):
    f = os.path.join(env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "user-dirs.dirs")
    try:
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                m = re.match(r'\s*XDG_DESKTOP_DIR="([^"]*)"', line)
                if m:
                    return m.group(1).replace("$HOME", home)
    except OSError:
        pass
    return os.path.join(home, "Desktop")


def own_file():
    """The games added in the Game Library (the only file of games it writes)."""
    return os.path.join(paths.config_dir(SHORT), "games.json")


def own_entries():
    data = config.read(own_file()) or {}
    items = data.get("games") if isinstance(data, dict) else None
    return [g for g in (items or []) if isinstance(g, dict) and g.get("id") and g.get("name")]


def slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")
    return s or "game"


def _read_text(path, limit=65536):
    try:
        with open(path, "rb") as f:
            return f.read(limit).decode("utf-8", "replace")
    except OSError:
        return ""


def find_prefix(folder):
    """(compat folder or "", wine prefix or "") inside a game folder: `prefix/` or `pfx/` holding
    Proton's `pfx/`, or a plain wine prefix (`drive_c`)."""
    for name in ("prefix", "pfx", "compatdata", "proton-prefix", "wineprefix"):
        d = os.path.join(folder, name)
        if os.path.isdir(os.path.join(d, "pfx", "drive_c")) or os.path.isdir(os.path.join(d, "pfx")):
            return d, os.path.join(d, "pfx")
        if os.path.isdir(os.path.join(d, "drive_c")):
            parent = os.path.dirname(d)
            if os.path.basename(d) == "pfx" and os.path.isfile(os.path.join(parent, "version")):
                return parent, d
            return "", d
    return "", ""


def find_launcher(folder, games_root):
    name = os.path.basename(folder.rstrip("/"))
    for cand in (os.path.join(games_root, name + ".sh"), os.path.join(folder, "launch.sh"),
                 os.path.join(folder, "run.sh"), os.path.join(folder, "start.sh")):
        if os.path.isfile(cand):
            return cand
    shs = sorted(glob.glob(os.path.join(folder, "*.sh")))
    return shs[0] if shs else ""


def find_exes(folder, depth=2):
    out = []
    base = folder.rstrip(os.sep).count(os.sep)
    for dirpath, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d.lower() not in ("prefix", "pfx", "compatdata", "drive_c", "_commonredist",
                                                       "redist", "directx", "support")]
        if dirpath.count(os.sep) - base >= depth:
            dirs[:] = []
        for f in files:
            if f.lower().endswith(".exe") and not EXE_SKIP.search(f):
                out.append(os.path.join(dirpath, f))
    return sorted(out, key=lambda p: (p.count(os.sep), p.lower()))


def find_fixes(folder):
    """Resolution / widescreen fixes in the game folder (ASI plugins and fix files)."""
    out = []
    for sub in ("", "scripts", "plugins", "update", "bin", "system"):
        d = os.path.join(folder, sub) if sub else folder
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for n in sorted(names):
            if FIX_FILES.search(n) and not n.lower().endswith(FIX_SKIP_EXT) and os.path.isfile(os.path.join(d, n)):
                out.append(os.path.join(sub, n) if sub else n)
    return out[:20]


def script_facts(text):
    """What a launcher script tells: the Proton build, a bwrap sandbox, a Steam app id
    (comment lines are left out)."""
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    m = TOOL_IN_TEXT.search(text)
    tool = m.group(1) if m else ""
    if not tool and re.search(r"\bproton\b", text):
        tool = "Proton"
    if re.search(r"GE-Proton\*", text):
        tool = "GE-Proton (newest)"
    sid = STEAM_ID_IN_TEXT.search(text)
    return {"tool": tool, "sandboxed": bool(re.search(r"\bbwrap\b", text)),
            "steam_appid": sid.group(1) if sid else ""}


def _base(gid, name, folder):
    return {"id": gid, "source": "local", "appid": "", "name": name, "sort_name": _sort_name(name),
            "folder": folder, "library": "", "library_label": "", "available": bool(folder) and os.path.isdir(folder),
            "installed": True, "updating": False, "size": 0, "updated": 0,
            "playtime": 0, "playtime_2wks": 0, "last_played": 0, "launch_options": "",
            "tool": "", "tool_why": "", "tool_internal": "", "tool_last": "", "tool_last_version": "",
            "compat": "", "prefix": "", "covers": {}, "launch": [], "sandboxed": False, "fixes": [],
            "launcher": "", "desktop": "", "exe": ""}


def _sort_name(name):
    n = re.sub(r"[®™©℠]", "", name).strip().lower()
    return re.sub(r"^(the|a|an)\s+", "", n)


def folder_games(environ=None):
    root = games_dir(environ)
    out = []
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return out
    for n in names:
        folder = os.path.join(root, n)
        if n.startswith(".") or not os.path.isdir(folder):
            continue
        if setup_unfinished(folder):
            continue                     # a setup is still running there (or stopped half way)
        compat, pfx = find_prefix(folder)
        launcher = find_launcher(folder, root)
        exes = find_exes(folder) if not launcher else []
        if not (pfx or launcher or exes):
            continue
        g = _base("local:" + slug(n), n, folder)
        fixes = find_fixes(folder)
        rec = install_record(folder)
        if rec and rec.get("exe"):                  # a game added here: its program's own folder too
            exe_dir = os.path.dirname(rec["exe"])
            if os.path.realpath(exe_dir) != os.path.realpath(folder):
                fixes += [os.path.join(os.path.relpath(exe_dir, folder), f) for f in find_fixes(exe_dir)]
        g.update(compat=compat, prefix=pfx, launcher=launcher, fixes=fixes[:20])
        if launcher:
            facts = script_facts(_read_text(launcher))
            g.update(tool=facts["tool"], sandboxed=facts["sandboxed"],
                     tool_why="from the launcher" if facts["tool"] else "")
            g["launch"] = [launcher] if os.access(launcher, os.X_OK) else ["/bin/sh", launcher]
        elif exes:
            g["exe"] = exes[0]
        g["covers"] = _folder_covers(folder)
        out.append(g)
    return out


INSTALL_RECORD = ".nfua-install.json"      # written by setup.write (kept in step with it)


def install_record(folder):
    try:
        with open(os.path.join(folder, INSTALL_RECORD), encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def setup_unfinished(folder):
    rec = install_record(folder)
    return rec is not None and rec.get("state") != "done"


def _folder_covers(folder):
    out = {}
    for kind, names in (("portrait", ("cover", "poster", "grid", "capsule")), ("hero", ("hero", "background")),
                        ("icon", ("icon",)), ("logo", ("logo",))):
        for nm in names:
            for ext in ("png", "jpg", "jpeg", "webp"):
                p = os.path.join(folder, "%s.%s" % (nm, ext))
                if os.path.isfile(p):
                    out.setdefault(kind, p)
    return out


def parse_desktop(path):
    cp = configparser.RawConfigParser(strict=False, interpolation=None)
    cp.optionxform = str
    try:
        cp.read_string(_read_text(path, 262144))
    except configparser.Error:
        return None
    if not cp.has_section("Desktop Entry"):
        return None
    return dict(cp.items("Desktop Entry"))


def exec_argv(exec_line):
    try:
        parts = shlex.split(exec_line)
    except ValueError:
        return []
    return [p for p in parts if not re.fullmatch(r"%[fFuUdDnNickvm]", p)]


def desktop_games(environ=None, own_desktop="nfua-games.desktop"):
    """(local games, {steam appid: desktop file}) from menu entries / desktop shortcuts."""
    out = []
    steam_links = {}
    seen = set()
    for d in desktop_dirs(environ):
        for path in sorted(glob.glob(os.path.join(d, "*.desktop"))):
            if os.path.basename(path) == own_desktop:
                continue
            e = parse_desktop(path)
            if not e or e.get("Type", "Application") != "Application":
                continue
            if e.get("NoDisplay", "").lower() == "true" or e.get("Hidden", "").lower() == "true":
                continue
            cats = [c for c in e.get("Categories", "").split(";") if c]
            if "Game" not in cats or NOT_GAME_CATS.intersection(cats):
                continue
            argv = exec_argv(e.get("Exec", ""))
            if not argv or _shell_program(argv[0]):
                continue
            text = e.get("Exec", "")
            prog = argv[0]
            if os.path.isfile(prog) and not prog.endswith((".exe", ".EXE")):
                text += "\n" + _read_text(prog)
            facts = script_facts(text)
            wmclass = e.get("StartupWMClass", "")
            m = re.fullmatch(r"steam_app_(\d+)", wmclass)
            sid = facts["steam_appid"] or (m.group(1) if m else "")
            if sid or os.path.basename(prog) == "steam":
                if sid:
                    steam_links.setdefault(sid, path)
                continue
            name = e.get("Name", "") or os.path.splitext(os.path.basename(path))[0]
            folder = e.get("Path", "") or (os.path.dirname(prog) if os.path.isabs(prog) else "")
            key = os.path.realpath(folder) if folder else path
            if key in seen:
                continue
            seen.add(key)
            g = _base("desktop:" + slug(name), name, folder)
            compat, pfx = find_prefix(folder) if folder else ("", "")
            g.update(desktop=path, launch=argv, compat=compat, prefix=pfx, sandboxed=facts["sandboxed"],
                     tool=facts["tool"], tool_why="from the launcher" if facts["tool"] else "",
                     fixes=find_fixes(folder) if folder else [], covers=_folder_covers(folder) if folder else {})
            if os.path.isfile(prog) and prog.endswith(".sh"):
                g["launcher"] = prog
            icon = e.get("Icon", "")
            if icon and os.path.isabs(icon) and os.path.isfile(icon):
                g["covers"].setdefault("icon", icon)
            elif icon:
                g["icon_name"] = icon
            out.append(g)
    return out, steam_links


def _shell_program(prog):
    """A program of the shell itself (Game Mode, the overlay ...), never a game."""
    base = os.path.basename(prog)
    if base.startswith("nfua-"):
        return True
    try:
        from nfua_common import apps
        names = set()
        for table in apps.table().values():
            for new, olds in table.items():
                names.add(new)
                names.update(olds)
        return base in names
    except Exception:
        return False


def own_games():
    out = []
    for e in own_entries():
        folder = e.get("folder") or (os.path.dirname(e.get("exe", "")) if e.get("exe") else "")
        g = _base(str(e["id"]), str(e["name"]), folder)
        compat = e.get("compat") or ""
        pfx = os.path.join(compat, "pfx") if compat else ""
        g.update(exe=e.get("exe", ""), compat=compat, prefix=pfx if pfx and os.path.isdir(pfx) else "",
                 tool=e.get("tool", ""), tool_why="chosen in the Game Library" if e.get("tool") else "",
                 launch_options=e.get("args", ""), sandboxed=bool(e.get("sandbox")),
                 fixes=find_fixes(folder) if folder else [], covers=_folder_covers(folder) if folder else {})
        g["own"] = True
        out.append(g)
    return out


def save_own(entries):
    """Write the Game Library's own list of added games (the only games file it writes)."""
    config.atomic_write(own_file(), json.dumps({"format": 1, "games": entries}, indent=1, ensure_ascii=False) + "\n")


def games(environ=None):
    """(local games, {steam appid: desktop file}) without duplicates: own entries first, then
    ~/Games folders, then menu entries / shortcuts whose folder is not already listed."""
    own = own_games()
    folders = folder_games(environ)
    desk, links = desktop_games(environ)
    out = []
    seen_ids = set()
    seen_dirs = set()
    for g in own + folders + desk:
        key = os.path.realpath(g["folder"]) if g["folder"] else None
        if g["id"] in seen_ids or (key and key in seen_dirs):
            if key and key in seen_dirs and g.get("desktop"):
                for o in out:          # a shortcut of a listed folder: remember it
                    if o["folder"] and os.path.realpath(o["folder"]) == key:
                        o.setdefault("desktop", g["desktop"])
                        if not o["desktop"]:
                            o["desktop"] = g["desktop"]
            continue
        seen_ids.add(g["id"])
        if key:
            seen_dirs.add(key)
        out.append(g)
    return out, links
