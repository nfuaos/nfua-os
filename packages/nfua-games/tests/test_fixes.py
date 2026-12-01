"""Widescreen / 4K fixes on stand-ins only: a local stand-in for ThirteenAG's release list and its
downloads (never the network), a game installed by the stand-in tool into a throwaway Games
folder. Matching, the checksum rule, unsafe archives, backups, the loader DLL in launch.sh,
removing the fix, the Claude gate."""
import hashlib
import io
import json
import os
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_games import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

import fixtures  # noqa: E402
import setupkit as K  # noqa: E402
import standin_fixes  # noqa: E402

W = os.environ["W"]
P = fixtures.build(os.path.join(W, "lib-f"))
fixtures.apply(P)
K.wire(P)
GAMES = os.environ["NFUA_GAMES_DIR"]
E = K.exe
t = Checks("fixes")
RUN = [sys.executable, os.path.join(HERE, "run.py")]


def zipped(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, data in files.items():
            z.writestr(n, data)
    return b.getvalue()


def sha(b):
    return hashlib.sha256(b).hexdigest()


GOOD = zipped({"d3d8.dll": b"loader-d3d8", "dinput8.dll": b"loader-dinput8",
               "scripts/MaxPayne2.WidescreenFix.asi": b"asi", "scripts/MaxPayne2.WidescreenFix.ini": b"[MAIN]"})
TOPPED = zipped({"Lambda.WidescreenFix/scripts/Lambda.WidescreenFix.asi": b"asi",
                 "Lambda.WidescreenFix/dinput8.dll": b"l"})
EVIL = zipped({"../../escape.txt": b"x"})
BAD = zipped({"x.asi": b"x"})


def rel(tag, name, assets):
    return {"tag_name": tag, "name": name, "html_url": "https://example.invalid/%s" % tag, "assets": assets}


def asset(name, data, digest=True, wrong=False):
    d = "sha256:" + (sha(b"other") if wrong else sha(data)) if digest else None
    return {"name": name, "size": len(data), "digest": d,
            "browser_download_url": "https://github.com/ThirteenAG/WidescreenFixesPack/releases/download/x/" + name}


FILLER = [rel("f%d" % i, "Filler Game %d Fix" % i, [asset("Filler%d.zip" % i, b"f")]) for i in range(100)]
RELEASES = FILLER + [
    rel("mp2", "Max Payne 2: The Fall of Max Payne Widescreen Fix", [asset("MaxPayne2.WidescreenFix.zip", GOOD)]),
    rel("mp3", "Max Payne 3 Widescreen Fix", [asset("MaxPayne3.WidescreenFix.zip", GOOD)]),
    rel("lambda", "Lambda Land Widescreen Fix", [asset("Lambda.WidescreenFix.zip", TOPPED)]),
    rel("nod", "Nodigest Racer Widescreen Fix", [asset("Nod.WidescreenFix.zip", GOOD, digest=False)]),
    rel("bad", "Badsum Racer Widescreen Fix", [asset("Bad.WidescreenFix.zip", BAD, wrong=True)]),
    rel("evil", "Evil Racer Widescreen Fix", [asset("Evil.WidescreenFix.zip", EVIL)]),
]
FILES = {"MaxPayne2.WidescreenFix.zip": GOOD, "MaxPayne3.WidescreenFix.zip": GOOD, "Lambda.WidescreenFix.zip": TOPPED,
         "Nod.WidescreenFix.zip": GOOD, "Bad.WidescreenFix.zip": BAD, "Evil.WidescreenFix.zip": EVIL}
srv = standin_fixes.start(RELEASES, FILES)
os.environ["NFUA_GAMES_FIXES_API"] = srv.url

from nfua_games import local  # noqa: E402
from nfua_games.setup import fixes, write  # noqa: E402


def cli(*args, env=None):
    e = dict(os.environ)
    if env:
        e.update(env)
    return subprocess.run(RUN + list(args), capture_output=True, text=True, env=e, timeout=90)


def install(name, files):
    f = K.setup_file(os.path.join(W, "setups"), name, "inno", files, company="Studio")
    r = cli("--setup", f, "--no-desktop", "--no-menu")
    assert r.returncode == 0, r.stderr
    return os.path.join(GAMES, name)


MP2 = install("Max Payne 2", {"MaxPayne2.exe": E(32, "Max Payne 2", pad=300000), "d3d8.dll": "the game's own d3d8"})
GAME_DIR = os.path.join(MP2, "game")


def test_list_and_match():
    rels = fixes.releases()
    t.eq(len(rels), len(RELEASES), "the whole list (two pages of 100)")
    t.ok(any("page=2" in r for r in srv.requests), "... page 2 asked for")
    m = fixes.match("Max Payne 2", os.path.join(GAME_DIR, "MaxPayne2.exe"), rels)
    t.eq([x["tag"] for x in m][:1], ["mp2"], "Max Payne 2 -> its own fix first")
    t.ok("mp3" not in [x["tag"] for x in m], "... never Max Payne 3's", m)
    t.eq(m[0]["asset"]["sha256"], sha(GOOD), "the published sha256 is carried")
    t.eq(fixes.match("Completely Unknown Thing", None, rels), [], "no match -> nothing")
    t.eq(fixes.match("", None, rels), [], "no name -> nothing")
    t.ok(fixes.wiki_url("Max Payne 2").startswith("https://www.pcgamingwiki.com/") and "Max%20Payne%202" in
         fixes.wiki_url("Max Payne 2"), "PCGamingWiki: a search link only")


def test_cli_look():
    r = cli("--fix", "local:max-payne-2", "--look")
    d = json.loads(r.stdout)
    t.eq((r.returncode, d["matches"][0]["tag"]), (0, "mp2"), "--fix GAME --look")
    r = cli("--fix", "local:max-payne-2", "--look", env={"CLAUDECODE": "1"})
    t.eq(r.returncode, 1, "a Claude session never looks (no network)")
    t.eq(cli("--fix", "local:max-payne-2").returncode, 2, "--fix without a word: 2")
    t.eq(cli("--fix", "local:max-payne-2", "--add").returncode, 2, "--add without a tag: 2")
    r = cli("--fix", "local:max-payne-2", "--add", "nonesuch")
    t.eq(r.returncode, 1, "--add of a tag that does not match: 1")


def test_add_and_remove():
    before = {n: open(os.path.join(GAME_DIR, n), "rb").read() for n in ("d3d8.dll",)}
    r = cli("--fix", "local:max-payne-2", "--add", "mp2")
    t.eq(r.returncode, 0, "--add mp2", r.stderr[-300:])
    e = json.loads(r.stdout) if r.returncode == 0 else {}
    t.eq(sorted(e.get("added") or []), sorted(["dinput8.dll", "scripts/MaxPayne2.WidescreenFix.asi",
                                               "scripts/MaxPayne2.WidescreenFix.ini"]), "files added next to the program")
    t.eq(e.get("replaced"), ["d3d8.dll"], "the game's own d3d8.dll replaced ...")
    t.eq(open(os.path.join(e["backup"], "d3d8.dll"), "rb").read(), before["d3d8.dll"], "... after a backup")
    t.eq(open(os.path.join(GAME_DIR, "d3d8.dll"), "rb").read(), b"loader-d3d8", "the fix's file is in place")
    t.eq(e.get("dlls"), ["d3d8", "dinput8"], "loader DLLs found")
    text = open(os.path.join(MP2, "launch.sh")).read()
    t.ok('export WINEDLLOVERRIDES="${WINEDLLOVERRIDES:-d3d8=n,b;dinput8=n,b}"' in text, "launch.sh loads them first")
    g = {x["id"]: x for x in local.folder_games()}["local:max-payne-2"]
    t.ok(any(f.endswith("MaxPayne2.WidescreenFix.asi") for f in g["fixes"]), "the library lists the fix", g["fixes"])
    t.ok(not any(".nfua-fix-backup" in f for f in g["fixes"]), "... not its backup")
    open(P["calls"], "w").close()
    subprocess.run(["bash", os.path.join(MP2, "launch.sh")], capture_output=True, timeout=30)
    pr = K.calls(P["calls"], "proton")
    t.ok(pr and pr[0]["dlls"] == "d3d8=n,b;dinput8=n,b", "the game starts with the overrides", pr[:1])
    open(P["calls"], "w").close()
    subprocess.run(["bash", os.path.join(MP2, "launch.sh")], capture_output=True, timeout=30,
                   env=dict(os.environ, WINEDLLOVERRIDES="mine=n"))
    pr = K.calls(P["calls"], "proton")
    t.ok(pr and pr[0]["dlls"] == "mine=n", "a WINEDLLOVERRIDES set before it wins")
    r = cli("--fix", "local:max-payne-2", "--remove")
    t.eq(r.returncode, 0, "--remove")
    t.eq(open(os.path.join(GAME_DIR, "d3d8.dll"), "rb").read(), before["d3d8.dll"], "the game's own file is back")
    t.ok(not os.path.exists(os.path.join(GAME_DIR, "dinput8.dll")) and
         not os.path.exists(os.path.join(GAME_DIR, "scripts", "MaxPayne2.WidescreenFix.asi")), "added files gone")
    t.ok(not os.path.exists(os.path.join(MP2, ".nfua-fix-backup")), "backup folder gone")
    t.ok("WINEDLLOVERRIDES" not in open(os.path.join(MP2, "launch.sh")).read(), "launch.sh without the override")
    t.eq(write.read_record(MP2)["fixes"], [], "record: no fixes")
    t.eq(cli("--fix", "local:max-payne-2", "--remove").returncode, 1, "--remove again: nothing to remove (1)")


def test_refusals():
    lam = install("Lambda Land", {"Lambda.exe": E(64, "Lambda Land")})
    m = fixes.match("Lambda Land", None, fixes.releases())
    e = fixes.add(lam, fixes.download(m[0]["asset"]), m[0]["release"])
    t.eq(sorted(e["added"]), ["dinput8.dll", "scripts/Lambda.WidescreenFix.asi"], "one folder around it: unpacked inside")
    snap = sorted(os.listdir(GAME_DIR))
    nod = [x for x in fixes.releases() if x["tag"] == "nod"][0]["assets"][0]
    try:
        fixes.download(nod)
        t.ok(False, "no published checksum: refused")
    except fixes.Error as ex:
        t.ok("no checksum" in str(ex), "no published checksum: refused", str(ex))
    bad = [x for x in fixes.releases() if x["tag"] == "bad"][0]["assets"][0]
    try:
        fixes.download(bad)
        t.ok(False, "wrong checksum: refused")
    except fixes.Error as ex:
        t.ok("does not match" in str(ex), "wrong checksum: refused", str(ex))
    evil = [x for x in fixes.releases() if x["tag"] == "evil"][0]["assets"][0]
    try:
        fixes.add(MP2, fixes.download(evil), "Evil")
        t.ok(False, "a path leaving the folder: refused")
    except fixes.Error as ex:
        t.ok("unsafe path" in str(ex), "a path leaving the folder: refused", str(ex))
    t.ok(not os.path.exists(os.path.join(W, "escape.txt")) and not os.path.exists(os.path.join(GAMES, "escape.txt")),
         "... nothing written outside")
    t.eq(sorted(os.listdir(GAME_DIR)), snap, "... nothing written at all")
    try:
        fixes.add(MP2, b"not a zip", "x")
        t.ok(False, "not a zip: refused")
    except fixes.Error as ex:
        t.ok("not a zip" in str(ex), "not a zip: refused")
    other = os.path.join(GAMES, "Hand Made")
    os.makedirs(other, exist_ok=True)
    try:
        fixes.add(other, GOOD, "x")
        t.ok(False, "a game not added here: refused")
    except fixes.Error:
        t.ok(True, "a game not added here: refused")
    old = os.environ.pop("NFUA_GAMES_FIXES_API")
    try:
        fixes.releases(max_age=0)
        t.ok(False, "no stand-in list in the harness: no network")
    except fixes.Error as ex:
        t.ok("no network" in str(ex), "no stand-in list in the harness: no network")
    finally:
        os.environ["NFUA_GAMES_FIXES_API"] = old


for fn in (test_list_and_match, test_cli_look, test_add_and_remove, test_refusals):
    t.section(fn)
srv.stop()
sys.exit(t.finish())
