"""The whole library: Steam games + local games, with the Game Library's own play time for games
it started, the per-game choices (favourite, hidden, cover), and what runs now.

  ~/.local/state/nfua/games/playtime.json   {"<game id>": {"seconds", "last", "sessions"}}
  $XDG_RUNTIME_DIR/nfua/games/running.json  {"<game id>": {"pid", "since"}} (games it started)
"""
import os
import time

from nfua_common import config, paths

from . import SHORT, local, profiles, steam

GAME_FIELDS = ("id", "source", "appid", "name", "sort_name", "folder", "library", "library_label", "available",
               "installed", "updating", "size", "updated", "playtime", "playtime_2wks", "last_played",
               "launch_options", "tool", "tool_why", "tool_internal", "tool_last", "tool_last_version",
               "compat", "prefix", "covers", "launch", "sandboxed", "fixes")
SOURCES = {"steam": "Steam", "shortcut": "Steam shortcut", "local": "Other"}
SHOW = ("installed", "not_installed", "all")
SHOW_TITLES = {"installed": "Installed", "not_installed": "Not installed", "all": "Installed and not installed"}


def playtime_file():
    return os.path.join(paths.state_dir(SHORT), "playtime.json")


def running_file():
    return os.path.join(paths.runtime_dir(SHORT), "running.json")


def own_playtime():
    d = config.read(playtime_file()) or {}
    return d if isinstance(d, dict) else {}


def add_session(game_id, seconds, end=None):
    """Count one finished session of a game the Game Library started."""
    d = own_playtime()
    e = d.get(game_id) if isinstance(d.get(game_id), dict) else {}
    e = {"seconds": int(e.get("seconds", 0)) + max(0, int(seconds)), "last": int(end or time.time()),
         "sessions": int(e.get("sessions", 0)) + 1}
    d[game_id] = e
    config.atomic_write(playtime_file(), d)
    return e


def _alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def running_own():
    d = config.read(running_file()) or {}
    return {k: v for k, v in d.items() if isinstance(v, dict) and _alive(v.get("pid"))} if isinstance(d, dict) else {}


def mark_running(game_id, pid, on=True):
    d = running_own()
    if on:
        d[game_id] = {"pid": int(pid), "since": int(time.time())}
    else:
        d.pop(game_id, None)
    config.atomic_write(running_file(), d)


def scan(environ=None, with_running=True):
    """{"games": [...], "steam": {...}, "counts": {...}}: every game, newest played first."""
    t0 = time.monotonic()
    sgames = steam.games(environ)
    lgames, links = local.games(environ)
    sroot = steam.root(environ)
    own_pt = own_playtime()
    profs = profiles.all_profiles()
    run_steam = steam.running_appids() if with_running else set()
    run_own = running_own() if with_running else {}
    out = []
    for g in sgames + lgames:
        if g["source"] == "steam" and g["appid"] in links:
            g["desktop"] = links[g["appid"]]
        g.setdefault("desktop", "")
        g.setdefault("launcher", "")
        g.setdefault("exe", "")
        if g["source"] != "steam":
            pt = own_pt.get(g["id"]) or {}
            g["playtime"] = max(g["playtime"], int(pt.get("seconds", 0)) // 60)
            g["last_played"] = max(g["last_played"], int(pt.get("last", 0)))
        p = profs.get(g["id"]) or profiles.DEFAULTS
        g["favourite"] = bool(p.get("favourite"))
        g["hidden"] = bool(p.get("hidden"))
        if p.get("cover") and os.path.isfile(p["cover"]):
            g["covers"] = dict(g["covers"], portrait=p["cover"], chosen=p["cover"])
        g["running"] = (g["source"] == "steam" and g["appid"] in run_steam) or g["id"] in run_own
        g["needs_setup"] = g["source"] == "local" and not g["launch"] and not (g.get("exe") and g.get("tool"))
        g.setdefault("installing", False)
        g.setdefault("progress", None)
        g.setdefault("oslist", "")
        g["main_exe"], g["arch"] = None, None
        if g.get("installed", True) and g.get("available", True) and g.get("tool_why") != "native" and (
                g.get("prefix") or g.get("compat") or g.get("tool") or g.get("exe")):
            from . import wow64
            g["main_exe"] = wow64.main_exe(g, g.get("exes"))
            g["arch"] = wow64.pe_arch(g["main_exe"]) if g["main_exe"] else None
        out.append(g)
    out.sort(key=lambda g: (-g["last_played"], g["sort_name"]))
    inst = [g for g in out if is_installed(g)]
    counts = {"all": sum(1 for g in inst if not g["hidden"]), "steam": sum(1 for g in inst if g["source"] != "local" and not g["hidden"]),
              "local": sum(1 for g in inst if g["source"] == "local" and not g["hidden"]),
              "favourites": sum(1 for g in inst if g["favourite"] and not g["hidden"]),
              "hidden": sum(1 for g in out if g["hidden"]), "running": sum(1 for g in out if g["running"]),
              "not_installed": sum(1 for g in out if not is_installed(g) and not g["hidden"])}
    info = {"root": sroot or "", "running": steam.steam_running() if with_running and sroot else False,
            "libraries": [{k: l[k] for k in ("path", "label", "available")} for l in steam.libraries(sroot)] if sroot else [],
            "tools": sorted(t["name"] for t in steam.compat_tools(sroot).values()) if sroot else []}
    return {"games": out, "steam": info, "counts": counts, "games_dir": local.games_dir(environ),
            "scan_ms": int((time.monotonic() - t0) * 1000)}


def find(lib, game_id):
    for g in lib["games"]:
        if g["id"] == game_id:
            return g
    # by number, appid or name (command line)
    for g in lib["games"]:
        if game_id in (g["appid"], g["name"]) or game_id.lower() == g["name"].lower():
            return g
    return None


def is_installed(g):
    """Installed (or being installed, or on a drive that is not connected now)."""
    return bool(g.get("installed", True)) or bool(g.get("installing"))


def matches(g, view, text="", show="installed"):
    if show == "installed" and not is_installed(g):
        return False
    if show == "not_installed" and is_installed(g):
        return False
    if view == "hidden":
        ok = g["hidden"]
    else:
        ok = not g["hidden"] and (
            view == "all" or (view == "steam" and g["source"] != "local") or (view == "local" and g["source"] == "local")
            or (view == "favourites" and g["favourite"]) or (view == "recent" and g["last_played"] > 0)
            or (view == "running" and g["running"]))
    if ok and text:
        t = text.lower().strip()
        ok = t in g["name"].lower() or t == g["appid"]
    return ok
