"""Optional: the full list of owned Steam games through Steam's Web API, with the user's own key.

- The key: the user makes it on Steam's key page and pastes it into the Game Library. It is kept in
  the desktop keyring (a new item of its own: label "NFUA Game Library: Steam Web API key",
  attributes app=io.github.nfuaos.Games kind=steam-web-api, through `secret-tool`, the secret on
  stdin). It is never printed, logged, shown again or written to a file. "Forget key" removes that
  item only.
- The request: https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/ for the signed-in
  account (SteamID64 from loginusers.vdf), on the user's click or at most once a day. The key goes
  in the `x-webapi-key` header (the `key` parameter only when Steam refuses the header). Nothing
  else is sent anywhere. The answer (names, ids, play time; no key) is cached in
  ~/.cache/nfua/games/owned.json.
- Covers of games that are not installed (only with "download covers" on): Steam's picture server,
  saved once in ~/.cache/nfua/games/covers/.
- An automation session never reads the key (refused) and only lists what is cached; in a test harness
  the hosts are the test's stand-ins ($NFUA_GAMES_STEAM_API / $NFUA_GAMES_STEAM_CDN), never the
  network.
"""
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

from nfua_common import config, paths

from . import SHORT, launch, steam, vdf

API = "https://api.steampowered.com"
CDNS = ("https://shared.cloudflare.steamstatic.com/store_item_assets/steam/apps",
        "https://cdn.cloudflare.steamstatic.com/steam/apps")
KEY_PAGE = "https://steamcommunity.com/dev/apikey"
ATTRS = ["app", "io.github.nfuaos.Games", "kind", "steam-web-api"]
LABEL = "NFUA Game Library: Steam Web API key"
DAY = 24 * 3600
TIMEOUT = 20
KEY_RE = re.compile(r"[0-9A-Fa-f]{32}\Z")


class Error(Exception):
    pass


def _test_host(var):
    v = os.environ.get(var)
    if v and paths.in_test():
        return v.rstrip("/")
    return None


def api_base():
    if paths.in_test():
        b = _test_host("NFUA_GAMES_STEAM_API")
        if not b:
            raise Error("test harness without a stand-in API: no network")
        return b
    return API


def cdn_bases():
    if paths.in_test():
        b = _test_host("NFUA_GAMES_STEAM_CDN")
        if not b:
            raise Error("test harness without a stand-in picture server: no network")
        return (b,)
    return CDNS


def cache_file():
    return os.path.join(paths.cache_dir(SHORT), "owned.json")


def cover_dir():
    return os.path.join(paths.cache_dir(SHORT), "covers")


# ---- the key (keyring) -------------------------------------------------------------------------
def _secret_tool():
    p = shutil.which("secret-tool")
    if not p:
        raise Error("secret-tool is not installed (package libsecret-tools)")
    return p


def has_key():
    """Whether a key is saved (looked up without reading it into anything shown)."""
    try:
        return bool(_lookup())
    except (Error, launch.Refused):
        return False


def _lookup():
    g = launch.gate()
    if g:
        raise launch.Refused(g)
    why = launch.fenced([_secret_tool()])
    if why:
        raise launch.Refused(why)
    r = subprocess.run([_secret_tool(), "lookup"] + ATTRS, capture_output=True, text=True, timeout=15,
                       stdin=subprocess.DEVNULL)
    return r.stdout.strip() if r.returncode == 0 else ""


def save_key(key):
    """Check the form, then store it as a new keyring item (replacing only our own item)."""
    g = launch.gate()
    if g:
        raise launch.Refused(g)
    key = (key or "").strip()
    if not KEY_RE.match(key):
        raise Error("That does not look like a Steam Web API key (32 letters and digits).")
    why = launch.fenced([_secret_tool()])
    if why:
        raise launch.Refused(why)
    r = subprocess.run([_secret_tool(), "store", "--label=" + LABEL] + ATTRS, input=key, capture_output=True,
                       text=True, timeout=30)
    if r.returncode != 0:
        raise Error("The keyring did not take the key: %s" % (r.stderr.strip() or "unknown reason")[:200])
    return True


def forget_key():
    g = launch.gate()
    if g:
        raise launch.Refused(g)
    why = launch.fenced([_secret_tool()])
    if why:
        raise launch.Refused(why)
    subprocess.run([_secret_tool(), "clear"] + ATTRS, capture_output=True, timeout=15, stdin=subprocess.DEVNULL)
    try:
        os.remove(cache_file())
    except OSError:
        pass
    return True


# ---- the owned list ----------------------------------------------------------------------------
def steamid64(sroot=None):
    sroot = sroot or steam.root()
    if not sroot:
        return None
    users = vdf.get(vdf.load(os.path.join(sroot, "config", "loginusers.vdf")), "users", default={}) or {}
    best = None
    for sid, info in users.items():
        if sid.isdigit() and isinstance(info, dict):
            rank = (vdf.get(info, "MostRecent") == "1", int(vdf.get(info, "Timestamp", default="0") or 0))
            if best is None or rank > best[0]:
                best = (rank, sid)
    return best[1] if best else None


def _get(url, key):
    """GET with the key in the header; on refusal once more with the key parameter. Errors never
    carry the URL (it may hold the key)."""
    for mode in ("header", "param"):
        u = url
        req = urllib.request.Request(u, headers={"User-Agent": "nfua-games"})
        if mode == "header":
            req.add_header("x-webapi-key", key)
        else:
            u = url + ("&" if "?" in url else "?") + urllib.parse.urlencode({"key": key})
            req = urllib.request.Request(u, headers={"User-Agent": "nfua-games"})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return json.loads(resp.read(16 * 1024 * 1024).decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code in (401, 403) and mode == "header":
                continue
            raise Error("Steam answered %d%s" % (e.code, " (key refused)" if e.code in (401, 403) else ""))
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise Error("Steam could not be reached (%s)" % type(e).__name__)
    raise Error("Steam refused the key")


def refresh(force=False):
    """Fetch the owned list now (gated; force=False: only when the cache is older than a day)."""
    g = launch.gate()
    if g:
        raise launch.Refused(g)
    cached = cached_owned()
    if not force and cached and time.time() - cached.get("fetched", 0) < DAY:
        return cached
    key = _lookup()
    if not key:
        raise Error("No Steam Web API key saved.")
    sid = steamid64()
    if not sid:
        raise Error("No Steam account found on this PC.")
    url = "%s/IPlayerService/GetOwnedGames/v1/?%s" % (api_base(), urllib.parse.urlencode(
        {"steamid": sid, "include_appinfo": 1, "include_played_free_games": 1, "format": "json"}))
    data = _get(url, key)
    del key
    games = []
    for x in ((data or {}).get("response") or {}).get("games") or []:
        if isinstance(x, dict) and x.get("appid"):
            games.append({"appid": str(x["appid"]), "name": str(x.get("name") or ""),
                          "playtime": int(x.get("playtime_forever") or 0),
                          "last_played": int(x.get("rtime_last_played") or 0)})
    out = {"format": 1, "fetched": int(time.time()), "steamid": sid, "games": games}
    config.atomic_write(cache_file(), out)
    return out


def cached_owned():
    d = config.read(cache_file())
    return d if isinstance(d, dict) and isinstance(d.get("games"), list) else None


# ---- covers of games that are not installed ----------------------------------------------------
def cover_path(appid):
    return os.path.join(cover_dir(), "%s-portrait.jpg" % appid)


def fetch_cover(appid, assets=None):
    """Download a portrait cover once (gated; only when the user switched covers on)."""
    g = launch.gate()
    if g:
        raise launch.Refused(g)
    dest = cover_path(appid)
    if os.path.isfile(dest):
        return dest
    names = []
    if assets and assets.get("portrait"):
        names.append(assets["portrait"])
    names += ["library_600x900_2x.jpg", "library_600x900.jpg", "header.jpg"]
    os.makedirs(cover_dir(), exist_ok=True)
    for base in cdn_bases():
        for n in names:
            url = "%s/%s/%s" % (base, urllib.parse.quote(str(appid)), urllib.parse.quote(n, safe="/._-"))
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "nfua-games"}),
                                            timeout=TIMEOUT) as resp:
                    data = resp.read(8 * 1024 * 1024)
            except (urllib.error.URLError, OSError):
                continue
            if data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n":
                tmp = dest + ".tmp"
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, dest)
                return dest
    return None
