"""The optional owned list through Steam's Web API, on stand-ins only: a stand-in API and picture
server on 127.0.0.1 and a stand-in keyring in the test folder. The key is checked never to show
up in any output, file or request URL (unless Steam refuses the header)."""
import glob
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_games import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402
import fixtures  # noqa: E402
import standin_api  # noqa: E402

W = os.environ["W"]
P = fixtures.build(os.path.join(W, "lib-web"))
fixtures.apply(P)
KEY = "0123456789ABCDEF0123456789ABCDEF"
SID = "76561197960265730"
GAMES = [{"appid": 710, "name": "Bonus Pack Game", "playtime_forever": 3},     # DLC in Steam's cache, but Steam lists it
         {"appid": 700, "name": "Owned Unplayed", "playtime_forever": 999, "rtime_last_played": 1700000000},
         {"appid": 900, "name": "Web Only Game", "playtime_forever": 42, "rtime_last_played": 1600000000},
         {"appid": 666, "name": "Odd Picture", "playtime_forever": 0},
         {"appid": 100, "name": "Alpha Strike", "playtime_forever": 754}]
srv = standin_api.start(KEY, SID, GAMES)
os.environ["NFUA_GAMES_STEAM_API"] = srv.url
os.environ["NFUA_GAMES_STEAM_CDN"] = srv.cdn
from nfua_games import library, launch, store, webapi  # noqa: E402

t = Checks("webapi")
RUN = [sys.executable, os.path.join(HERE, "run.py")]


def cli(*args, env=None, stdin=None):
    e = dict(os.environ)
    e.update(env or {})
    return subprocess.run(RUN + list(args), capture_output=True, text=True, env=e, timeout=60, input=stdin)


def nowhere_but_ring():
    """The key in no file of the test folder except the stand-in keyring, and in no output."""
    hits = []
    for f in glob.glob(os.path.join(W, "**", "*"), recursive=True) + glob.glob(os.path.join(os.environ["HOME"], "**", "*"),
                                                                             recursive=True):
        if os.path.isfile(f) and not f.endswith("standin-keyring.json"):
            try:
                if KEY.encode() in open(f, "rb").read():
                    hits.append(f)
            except OSError:
                pass
    return hits


def basics():
    t.raises(webapi.Error, lambda: webapi.refresh(force=True), "no key saved: a plain error")
    t.eq(webapi.has_key(), False, "no key")
    t.raises(webapi.Error, lambda: webapi.save_key("not a key"), "a text that is no key is refused")
    t.eq(webapi.steamid64(), SID, "SteamID64 of the account that signed in last")
    r = cli("--steam-library", "--save-key", stdin=KEY + "\n")
    t.eq(r.returncode, 0, "--save-key (the key on standard input)")
    t.eq(json.loads(r.stdout)["owned"], 5, "... and the owned list is loaded")
    t.ok(KEY not in r.stdout + r.stderr, "the key is never printed")
    t.ok(webapi.has_key(), "the key is in the (stand-in) keyring")
    calls = fixtures.calls(P)
    t.ok(any(c.startswith("secret-tool store") for c in calls) and all(KEY not in c for c in calls),
         "stored through secret-tool, the secret only on its standard input")
    req = srv.requests[-1]
    t.ok(req["key_in_header"] and not req["key_in_query"] and req["steamid"] == SID,
         "the key goes in the request header, not in the URL")
    t.eq(store.settings()["steam_online"], True, "connected")
    t.eq(nowhere_but_ring(), [], "the key is in no file (settings, cache, logs) and only in the keyring")
    c = webapi.cached_owned()
    t.eq(sorted(g["appid"] for g in c["games"]), ["100", "666", "700", "710", "900"], "owned list cached (names, ids, play time)")


def merged():
    lib = library.scan()
    g = {x["id"]: x for x in lib["games"]}
    t.ok("steam:900" in g and g["steam:900"]["installed"] is False and g["steam:900"]["origin"] == "web",
         "a game only the Web API knows: listed as not installed")
    t.eq(g["steam:900"]["name"], "Web Only Game", "... with its name from Steam")
    t.eq(g["steam:700"]["playtime"], 999, "a game known on this PC gets the API's play time")
    t.eq(g["steam:100"]["installed"], True, "an installed game stays as it is")
    t.eq(sum(1 for x in lib["games"] if x["id"] == "steam:100"), 1, "... and is not listed twice")
    t.eq(sum(1 for x in lib["games"] if x["id"] == "steam:700"), 1, "known here and from Steam: one tile")
    t.ok("steam:710" in g, "every game of Steam's owned list is shown (Steam's cache type is not used to drop it)")


def daily_and_errors():
    n = len(srv.requests)
    webapi.refresh(force=False)
    t.eq(len(srv.requests), n, "within a day: no new request (cached)")
    srv.mode = "param-only"
    res = webapi.refresh(force=True)
    t.ok(len(res["games"]) == 5 and srv.requests[-1]["key_in_query"], "Steam refuses the header: the key parameter is used")
    srv.mode = "error"
    try:
        webapi.refresh(force=True)
        t.ok(False, "a server error is reported")
    except webapi.Error as e:
        t.ok("500" in str(e) and KEY not in str(e) and "127.0.0.1" not in str(e), "a server error: plain text, no URL or key")
    srv.mode = "header"
    r = cli("--steam-library", "status")
    d = json.loads(r.stdout)
    t.eq((d["connected"], d["owned_cached"], d["key_saved"]), (True, 5, True), "--steam-library status")


def covers():
    t.eq(webapi.fetch_cover("900"), webapi.cover_path("900"), "a cover is downloaded from the picture server")
    lib = library.scan()
    t.eq(library.find(lib, "steam:900")["covers"].get("portrait"), webapi.cover_path("900"), "... and used for the tile")
    t.eq(webapi.fetch_cover("666"), None, "an answer that is not a picture is not kept")
    t.ok(not os.path.exists(webapi.cover_path("666")), "... no file")
    n = len(os.listdir(webapi.cover_dir()))
    webapi.fetch_cover("900")
    t.eq(len(os.listdir(webapi.cover_dir())), n, "a cover is downloaded once")


def gate_and_network():
    r = cli("--steam-library", "status", env={"CLAUDECODE": "1"})
    t.ok(r.returncode == 0 and json.loads(r.stdout)["key_saved"] is None, "a Claude session does not even look up the key")
    t.eq(cli("--steam-library", "refresh", env={"CLAUDECODE": "1"}).returncode, 1, "... and cannot load the list")
    r = cli("--steam-library", "--save-key", env={"CLAUDECODE": "1"}, stdin=KEY)
    t.eq(r.returncode, 1, "... nor save a key")
    r = cli("--list", "--not-installed", "--json", env={"CLAUDECODE": "1"})
    t.ok("steam:900" in r.stdout, "... the cached list (no key) is still shown")
    e = dict(os.environ)
    e.pop("NFUA_GAMES_STEAM_API")
    r = subprocess.run(RUN + ["--steam-library", "refresh"], capture_output=True, text=True, env=e, timeout=60)
    t.ok(r.returncode == 1 and "no network" in r.stderr, "in a test without the stand-in: no network at all")


def forget():
    r = cli("--steam-library", "forget")
    t.eq(r.returncode, 0, "--steam-library forget")
    t.eq(webapi.has_key(), False, "the key is gone from the keyring")
    t.eq(webapi.cached_owned(), None, "the cached list is gone")
    t.eq(store.settings()["steam_online"], False, "not connected")
    t.ok("steam:900" not in [g["id"] for g in library.scan()["games"]], "the Web API's games leave the library")
    t.eq(nowhere_but_ring(), [], "the key is nowhere")


for fn in (basics, merged, daily_and_errors, covers, gate_and_network, forget):
    t.section(fn)
srv.stop()
sys.exit(t.finish())
