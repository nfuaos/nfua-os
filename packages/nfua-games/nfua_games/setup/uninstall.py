"""Removing a game that lives in the Games folder: its folder and the shortcuts that start it go to
the trash (recoverable), after the user confirmed. Games elsewhere (a program added where it was
unpacked, menu entries, Steam) are never touched here: for a program added where it was, only its
~/Games/<Name> folder (launcher, icon, prefix) goes, its own files stay."""
import os
import shutil
import subprocess

from .. import launch, local
from . import write


class Refused(Exception):
    pass


def plan(game, environ=None):
    """{"trash": [paths], "keeps": [paths kept], "name", "folder"}; Refused when it cannot be removed here."""
    folder = game.get("folder") or ""
    root = os.path.realpath(local.games_dir(environ))
    real = os.path.realpath(folder) if folder else ""
    if game.get("source") != "local" or not real or real == root or not (real + os.sep).startswith(root + os.sep):
        raise Refused("only games in the Games folder (%s) are removed here" % root)
    if not os.path.isdir(real):
        raise Refused("the folder %s is gone already" % folder)
    rec = write.read_record(real) or {}
    trash = [real]
    for s in rec.get("shortcuts") or []:
        if os.path.isfile(s) and write.read_record_shortcut(s) in (folder, real):
            trash.append(s)
    for s in [game.get("desktop")] + _shortcuts_for(real, environ):
        if s and os.path.isfile(s) and s not in trash:
            trash.append(s)
    root_launcher = os.path.join(root, os.path.basename(real) + ".sh")
    if os.path.isfile(root_launcher):
        trash.append(root_launcher)
    keeps = []
    gd = rec.get("game_dir")
    if gd and not (os.path.realpath(gd) + os.sep).startswith(real + os.sep) and os.path.isdir(gd):
        keeps.append(gd)
    return {"name": game.get("name"), "folder": real, "trash": trash, "keeps": keeps}


def _shortcuts_for(folder, environ=None):
    """Our shortcuts (written for this folder) in the menu and desktop folders."""
    env = os.environ if environ is None else environ
    home = os.path.expanduser("~")
    dirs = [os.path.join(env.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share"), "applications"),
            local._xdg_desktop(home, env)]
    out = []
    for d in dirs:
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            p = os.path.join(d, n)
            if n.startswith("nfua-game-") and n.endswith(".desktop") and \
                    os.path.realpath(write.read_record_shortcut(p) or "/nonexistent") == folder:
                out.append(p)
    return out


def run(pl, environ=None):
    """Trash every path of the plan (gio trash). Returns {"trashed": [...], "failed": {path: why}}."""
    why = launch.gate(environ)
    if why:
        raise Refused(why)
    gio = shutil.which("gio") or "gio"
    argv0 = [gio, "trash"]
    f = launch.fenced(argv0, environ)
    if f:
        raise Refused("refused in the test harness: %s" % f)
    out = {"trashed": [], "failed": {}}
    for p in pl["trash"]:
        r = subprocess.run(argv0 + ["--", p], capture_output=True, text=True, timeout=120)
        if r.returncode == 0 and not os.path.lexists(p):
            out["trashed"].append(p)
        else:
            out["failed"][p] = (r.stderr or r.stdout or "gio trash failed").strip()[-300:]
    return out
