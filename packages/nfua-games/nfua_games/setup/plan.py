"""The plan of adding a game: every choice of the install page with its default, and the steps
that would run, as plain data (what --setup FILE --dry-run prints). Nothing here runs or writes.

Folder of one game (what the library's own reader finds):
    ~/Games/<Name>/launch.sh     the launcher (outside the writable folders of the sandbox)
    ~/Games/<Name>/icon.png      the program's icon
    ~/Games/<Name>/install.log   what the setup steps did
    ~/Games/<Name>/prefix/       the compatibility layer's data (STEAM_COMPAT_DATA_PATH; prefix/pfx)
    ~/Games/<Name>/game/         the game's files (the setup's target folder)
A program that is already unpacked (no setup) stays where it is; only the launcher, icon and
prefix folder are made under ~/Games/<Name>.
"""
import os
import re
import shutil
import time

from nfua_common import paths

from .. import SHORT, local, steam
from . import detect

MODES = ("install", "run-once", "add")


def _ver_key(name):
    return [int(x) for x in re.findall(r"\d+", name)]


def tools(environ=None):
    """[{"name", "path", "kind"}] of the compatibility tools found, best first: the newest
    GE-Proton, then Steam's own Proton builds (newest number first, Experimental last)."""
    env = os.environ if environ is None else environ
    sroot = steam.root(env)
    found = {}
    if sroot:
        found.update(steam.compat_tools(sroot))
    elif env.get("NFUA_GAMES_STEAM_ROOT") is None:
        # Standalone GE-Proton installs (when Steam itself is not installed yet)
        home = os.path.expanduser("~")
        for rel in (".steam/root", ".steam/steam", ".local/share/Steam"):
            d = os.path.join(home, rel)
            if os.path.isdir(os.path.join(d, "compatibilitytools.d")):
                found.update(steam.compat_tools(d, libs=[]))
    items = [dict(v, internal=k) for k, v in found.items() if os.path.isfile(os.path.join(v["path"], "proton"))]

    def rank(t):
        n = os.path.basename(t["path"])
        ge = n.lower().startswith("ge-proton") or "ge-proton" in t["name"].lower()
        exp = "experimental" in n.lower()
        return (0 if ge else (2 if exp else 1), [-x for x in _ver_key(n)])
    return sorted(items, key=rank)


def pick_tool(wanted=None, environ=None):
    """The tool named (folder name or shown name, case-insensitive prefix), else the best one."""
    ts = tools(environ)
    if wanted:
        w = wanted.lower()
        for t in ts:
            if os.path.basename(t["path"]).lower() == w or t["name"].lower() == w or t["internal"].lower() == w:
                return t
        for t in ts:
            if os.path.basename(t["path"]).lower().startswith(w) or t["name"].lower().startswith(w):
                return t
        return None
    return ts[0] if ts else None


def run_once_dir(name, environ=None):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return paths.cache_dir(SHORT, "run-once", "%s-%s" % (local.slug(name), stamp), environ=environ)


def _env(prefix, environ=None):
    sroot = steam.root(environ) or os.path.join(os.path.expanduser("~"), ".steam", "steam")
    return {"STEAM_COMPAT_DATA_PATH": prefix, "STEAM_COMPAT_CLIENT_INSTALL_PATH": sroot}


def make(path, mode=None, name=None, folder=None, tool=None, sandbox=None, network=False,
         desktop=True, menu=True, quiet=None, environ=None):
    """The plan for one file. mode: "install" (a setup, or the default for a setup file), "add"
    (a program that is already unpacked: the default for a plain program), "run-once" (a
    temporary prefix, nothing kept). Errors are listed in plan["problems"] (empty = can run)."""
    env = os.environ if environ is None else environ
    facts = detect.inspect(path)
    problems = []
    if facts.get("error"):
        problems.append(facts["error"])
    if mode is None:
        mode = "install" if facts.get("is_setup") else "add"
    if mode not in MODES:
        problems.append("unknown mode %r" % mode)
    name = (name or facts.get("name") or "New game").strip()
    org, org_why = detect.origin(path, env)
    if sandbox is None:
        sandbox = org in ("torrent", "downloads")

    t = pick_tool(tool, env)
    missing_tool = False
    if t is None:
        if tool:
            problems.append("compatibility tool %r not found" % tool)
        else:
            missing_tool = True
            problems.append("no compatibility tool found: install GE-Proton (compatibilitytools.d) or Proton in Steam")
    proton = os.path.join(t["path"], "proton") if t else "proton"

    if mode == "run-once":
        folder = run_once_dir(name, env)
        prefix = folder
        game_dir = os.path.dirname(os.path.abspath(path))
    else:
        root = local.games_dir(env)
        folder = os.path.abspath(os.path.expanduser(folder)) if folder else detect.unique_folder(root, name)
        prefix = os.path.join(folder, "prefix")
        game_dir = os.path.join(folder, "game") if mode == "install" else os.path.dirname(os.path.abspath(path))
        if mode == "install" and os.path.exists(folder) and os.listdir(folder):
            problems.append("the folder %s is not empty" % folder)
    if sandbox and not shutil.which("bwrap"):
        problems.append("the sandbox needs bwrap, which is not installed")
    log = os.path.join(folder, "install.log") if mode != "run-once" else os.path.join(folder, "run.log")

    kind = facts.get("kind")
    if quiet is None:
        quiet = mode == "install" and kind in detect.QUIET_KINDS
    args = []
    if mode == "install" and quiet:
        args, quiet = detect.quiet_args(kind, game_dir, os.path.join(folder, "setup-own.log"))
    env_add = _env(prefix, env)
    file_abs = os.path.abspath(path)
    if kind == "msi":
        run_argv = [proton, "run", "msiexec", "/i", detect.win_path(file_abs)] + (args if mode == "install" else [])
    else:
        run_argv = [proton, "run", file_abs] + args

    steps = [{"what": "Make the folder %s" % folder, "op": "mkdir", "path": folder}]
    steps.append({"what": "Prepare the compatibility layer (%s)" % (t["name"] if t else "none"), "op": "run",
                  "argv": [proton, "run", "wineboot", "-u"], "env": env_add, "sandbox": sandbox})
    if mode == "install":
        steps.append({"what": ("Run the setup quietly into %s" % game_dir) if quiet else
                      "Open the setup's own window (choose %s as the folder when it asks)" % detect.win_path(game_dir),
                      "op": "run", "argv": run_argv, "env": env_add, "sandbox": sandbox, "setup": True})
        steps.append({"what": "Find the game's program among the new files", "op": "pick", "path": game_dir})
    if mode in ("install", "add"):
        steps.append({"what": "Write the launcher, icon and library entry", "op": "write",
                      "files": [os.path.join(folder, "launch.sh"), os.path.join(folder, "icon.png")]})
        if desktop:
            steps.append({"what": "Desktop shortcut", "op": "shortcut", "where": "desktop"})
        if menu:
            steps.append({"what": "Start menu entry (Games)", "op": "shortcut", "where": "menu"})
    if mode == "run-once":
        steps.append({"what": "Run %s once" % facts.get("file"), "op": "run", "argv": run_argv, "env": env_add,
                      "sandbox": sandbox})
        steps.append({"what": "Remove the temporary prefix %s" % folder, "op": "remove", "path": folder})

    return {
        "mode": mode, "file": file_abs, "name": name, "folder": folder, "prefix": prefix, "game_dir": game_dir,
        "log": log, "kind": kind, "kind_label": facts.get("kind_label"), "quiet": bool(quiet),
        "exe": file_abs if mode == "add" else None,
        "tool": {"name": t["name"], "path": t["path"]} if t else None, "tools": [x["name"] for x in tools(env)],
        "sandbox": {"on": bool(sandbox), "network": bool(network), "writable": [prefix, game_dir] if mode != "run-once"
                    else [prefix]},
        "shortcuts": {"desktop": bool(desktop) and mode != "run-once", "menu": bool(menu) and mode != "run-once"},
        "confirm": {"file": facts.get("file"), "where": os.path.dirname(file_abs), "size": facts.get("size"),
                    "publisher": facts.get("publisher"), "version": facts.get("version"),
                    "origin": org, "origin_why": org_why, "arch": facts.get("arch")},
        "facts": {k: facts.get(k) for k in ("type", "kind", "arch", "gui", "icon", "info")},
        "missing_tool": missing_tool,
        "steps": steps, "problems": problems,
    }
