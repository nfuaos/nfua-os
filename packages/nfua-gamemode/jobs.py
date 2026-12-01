"""Background jobs paused while Game Mode is on (every one off by default; the user switches each
on in the window). Only what was running is paused, and only that is started again:

  timers       chosen user timers (`systemctl --user stop X.timer`, started again afterwards;
               a Persistent= timer then catches up the run it missed)
  search       Search's background indexing (its own socket API: `pause` on / off; left alone
               when the user had already paused it)
  qbittorrent  the torrents that are running (qBittorrent's Web API on localhost: stop / start
               only those hashes; needs "Bypass authentication for clients on localhost")

In a test (core.test_env()) each job acts only on the stand-in the test names in the
environment (NFUA_GAMEMODE_TIMERS_OK, NFUA_GAMEMODE_SEARCH_SOCKET, NFUA_GAMEMODE_QBT_URL),
never on the real timers, Search or qBittorrent.
"""

import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

import core

DEFAULT_QBT = "http://127.0.0.1:8080"


# ------------------------------------------------------------------ timers
def _systemctl(*args):
    try:
        r = subprocess.run(["systemctl", "--user"] + list(args), capture_output=True, text=True, timeout=15)
        return r.returncode, r.stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def timers_allowed():
    return not core.test_env() or os.environ.get("NFUA_GAMEMODE_TIMERS_OK") == "1"


def list_timers():
    """[{"unit", "next", "activates"}] of the user's timers (for the window)."""
    if not timers_allowed():
        return []
    rc, out = _systemctl("list-timers", "--all", "--no-pager", "--output=json")
    if rc != 0:
        return []
    try:
        items = json.loads(out or "[]")
    except ValueError:
        return []
    return [{"unit": i.get("unit", ""), "activates": i.get("activates", ""), "next": i.get("next")}
            for i in items if str(i.get("unit", "")).endswith(".timer")]


def pause_timers(names):
    stopped = []
    if not timers_allowed():
        return stopped
    for n in names:
        rc, out = _systemctl("is-active", n)
        if rc == 0 and out.strip() == "active" and _systemctl("stop", n)[0] == 0:
            stopped.append(n)
    return stopped


def resume_timers(names):
    for n in names:
        _systemctl("start", n)


# ------------------------------------------------------------------ Search
def _search_client():
    """Search's own client module (from its folder, through nfua_common.apps); in a test, pointed
    at the test's stand-in socket."""
    sock = os.environ.get("NFUA_GAMEMODE_SEARCH_SOCKET")
    if core.test_env() and not sock:
        return None
    folder = core.shell_apps.folder("nfua-search")
    if not folder or not os.path.isfile(os.path.join(folder, "client.py")):
        return None
    import importlib.util
    spec = importlib.util.spec_from_file_location("nfua_gamemode_search_client", os.path.join(folder, "client.py"))
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception:                       # noqa: BLE001
        return None
    if sock:
        mod.socket_path = lambda: sock
    return mod if callable(getattr(mod, "call", None)) else None


def _search_call(req):
    c = _search_client()
    if c is None:
        return None
    try:
        return c.call(req["op"], **{k: v for k, v in req.items() if k != "op"})
    except Exception:                       # noqa: BLE001
        return None


def pause_search():
    """True when this call paused the indexing (it was not paused before)."""
    st = _search_call({"op": "status"})
    if not isinstance(st, dict):
        return False
    idx = st.get("indexer") or {}
    if idx.get("manual_pause"):             # the user paused it: theirs to resume
        return False
    r = _search_call({"op": "pause", "on": True})
    return isinstance(r, dict) and r.get("ok", True) is not False


def resume_search():
    _search_call({"op": "pause", "on": False})


# ------------------------------------------------------------------ qBittorrent
def qbt_url(settings):
    if core.test_env():
        return os.environ.get("NFUA_GAMEMODE_QBT_URL") or ""
    u = (settings.get("jobs") or {}).get("qbt_url") or DEFAULT_QBT
    host = urllib.parse.urlparse(u).hostname or ""
    return u if host in ("127.0.0.1", "localhost", "::1") else ""     # localhost only


def _qbt(url, path, data=None, timeout=5):
    req = urllib.request.Request(url.rstrip("/") + path,
                                 data=urllib.parse.urlencode(data).encode() if data is not None else None,
                                 headers={"Referer": url})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def pause_qbt(settings):
    """Hashes of the torrents this call stopped ([] when qBittorrent is not reachable)."""
    url = qbt_url(settings)
    if not url:
        return []
    try:
        running = []
        for flt in ("running", "resumed"):              # qBittorrent 5 / 4 names
            try:
                running = [t["hash"] for t in json.loads(_qbt(url, "/api/v2/torrents/info?filter=" + flt))]
                break
            except (urllib.error.HTTPError, ValueError, KeyError):
                continue
        if not running:
            return []
        hashes = "|".join(running)
        try:
            _qbt(url, "/api/v2/torrents/stop", {"hashes": hashes})
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            _qbt(url, "/api/v2/torrents/pause", {"hashes": hashes})
        return running
    except (OSError, urllib.error.URLError) as e:
        print("Game Mode: qBittorrent not paused: %s" % e, file=sys.stderr)
        return []


def resume_qbt(settings, hashes):
    url = qbt_url(settings)
    if not url or not hashes:
        return
    try:
        try:
            _qbt(url, "/api/v2/torrents/start", {"hashes": "|".join(hashes)})
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            _qbt(url, "/api/v2/torrents/resume", {"hashes": "|".join(hashes)})
    except (OSError, urllib.error.URLError) as e:
        print("Game Mode: qBittorrent not resumed: %s" % e, file=sys.stderr)


# ------------------------------------------------------------------ together
def pause_all(settings):
    """Pause what the settings ask for; returns what was paused (kept in the state)."""
    j = settings.get("jobs") or {}
    out = {}
    if j.get("timers"):
        out["timers"] = pause_timers(list(j["timers"]))
    if j.get("search"):
        out["search"] = pause_search()
    if j.get("qbittorrent"):
        out["qbt"] = pause_qbt(settings)
    return out


def resume_all(paused, settings=None):
    settings = settings if settings is not None else core.read_settings()
    if paused.get("timers"):
        resume_timers(paused["timers"])
    if paused.get("search"):
        resume_search()
    if paused.get("qbt"):
        resume_qbt(settings, paused["qbt"])
