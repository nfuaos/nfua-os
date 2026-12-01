""""What to play?" picks on synthetic libraries (no screen): the same seed gives the same draw,
what is never picked, how the weights lean, shuffling again, Not this one for a month, small
libraries, the reasons in plain words, and --pick on the command line."""
import json
import os
import subprocess
import sys
import time
from collections import Counter

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_games import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

import fixtures  # noqa: E402

W = os.environ["W"]
P = fixtures.build(os.path.join(W, "lib-p"))
fixtures.apply(P)
os.environ.pop("NFUA_GAMES_PICK_SEED", None)
from nfua_games import picks  # noqa: E402

t = Checks("picks")
NOW = 1_800_000_000
DAY = 86400


def game(i, **kw):
    g = {"id": "g:%d" % i, "name": "Game %d" % i, "playtime": 0, "last_played": 0, "installed": True,
         "hidden": False, "running": False, "available": True}
    g.update(kw)
    return g


def library():
    out = []
    for i in range(40):
        out.append(game(i, playtime=600, last_played=NOW - 200 * DAY))            # ordinary
    out.append(game(100, name="Never Played"))
    out.append(game(101, name="Left Behind", playtime=90, last_played=NOW - 300 * DAY))
    out.append(game(102, name="Played To Death", playtime=900 * 60, last_played=NOW - 30 * DAY))
    out.append(game(103, name="Just Played", playtime=600, last_played=NOW - DAY))
    out.append(game(104, name="Hidden One", hidden=True))
    out.append(game(105, name="Running One", running=True))
    out.append(game(106, name="Not Installed", installed=False))
    out.append(game(107, name="Offline Drive", available=False))
    return out


def test_rules():
    lib = library()
    a = picks.pick(lib, 4, seed=7, now=NOW)
    t.eq(a, picks.pick(lib, 4, seed=7, now=NOW), "the same seed: the same picks")
    t.ok(a != picks.pick(lib, 4, seed=8, now=NOW), "another seed: other picks")
    t.eq(len(a), 4, "four picks")
    t.eq(len({p["id"] for p in a}), 4, "no game twice")
    seen = Counter()
    for s in range(1500):
        for p in picks.pick(lib, 4, seed=s, now=NOW):
            seen[p["name"]] += 1
    for name in ("Hidden One", "Running One", "Not Installed", "Offline Drive", "Just Played"):
        t.eq(seen[name], 0, "never picked: %s" % name)
    avg = sum(seen["Game %d" % i] for i in range(40)) / 40.0
    t.ok(seen["Never Played"] > 1.3 * avg, "never played comes up more often (%d vs %.0f)" % (seen["Never Played"], avg))
    t.ok(seen["Left Behind"] > 1.15 * avg, "started and left comes up more often (%d vs %.0f)" % (seen["Left Behind"], avg))
    t.ok(seen["Played To Death"] < 0.3 * avg, "played to death seldom (%d vs %.0f)" % (seen["Played To Death"], avg))
    with_all = Counter()
    for s in range(800):
        for p in picks.pick(lib, 4, seed=s, include_not_installed=True, now=NOW):
            with_all[p["name"]] += 1
    t.ok(with_all["Not Installed"] > 0, "with the box: games not installed can come up (%d)" % with_all["Not Installed"])
    t.eq(with_all["Hidden One"] + with_all["Offline Drive"], 0, "... hidden / unreachable still never")


def test_mixed_first_installed():
    owned = [game(500 + i, name="Owned %d" % i, installed=False) for i in range(60)]
    ready = [game(600 + i, name="Ready %d" % i, playtime=600, last_played=NOW - 100 * DAY) for i in range(2)]
    lib = owned + ready
    firsts = [picks.pick(lib, 4, seed=s, include_not_installed=True, now=NOW)[0] for s in range(300)]
    t.ok(all(p["installed"] for p in firsts), "games not installed included: the first pick is installed (300 draws)")
    rest = Counter(p["installed"] for s in range(300)
                   for p in picks.pick(lib, 4, seed=s, include_not_installed=True, now=NOW)[1:])
    t.ok(rest[False] > rest[True], "... the others mostly from the owned list (%s)" % dict(rest))
    only_owned = picks.pick(owned, 4, seed=1, include_not_installed=True, now=NOW)
    t.eq((len(only_owned), any(p["installed"] for p in only_owned)), (4, False), "nothing installed: still four picks")
    t.ok(picks.pick(lib, 1, seed=3, include_not_installed=True, now=NOW), "one pick asked: drawn from all")
    t.ok(all(p["installed"] for s in range(50) for p in picks.pick(lib, 4, seed=s, now=NOW)),
         "installed only: never one that is not")


def test_reasons():
    h = picks.heavy_limit(library())
    t.eq(h, 100.0, "played to death: 100 h here")
    t.eq(picks.weigh(game(1), NOW, h)[1], "Never played", "reason: never played")
    t.eq(picks.weigh(game(1, playtime=90, last_played=NOW - 300 * DAY), NOW, h)[1], "Started (1.5 h), left 10 months ago",
         "reason: started and left")
    t.eq(picks.weigh(game(1, playtime=600, last_played=NOW - 400 * DAY), NOW, h)[1], "Not played for a year",
         "reason: a year")
    t.eq(picks.weigh(game(1, playtime=600, last_played=NOW - 20 * DAY), NOW, h)[1], "Last played 2 weeks ago",
         "reason: weeks")
    t.eq(picks.weigh(game(1, installed=False), NOW, h)[1], "Never played · not installed", "reason: not installed")
    big = [game(i, playtime=(i + 1) * 60 * 30) for i in range(100)]          # up to 3000 h
    t.ok(picks.heavy_limit(big) > 1000, "a library of long players: the limit follows its top tenth")


def test_shuffle_snooze_small():
    lib = library()
    a = picks.pick(lib, 4, seed=1, now=NOW)
    b = picks.pick(lib, 4, seed=2, exclude=[p["id"] for p in a], now=NOW)
    t.eq(set(p["id"] for p in a) & set(p["id"] for p in b), set(), "Shuffle again: none of the shown ones")
    gid = a[0]["id"]
    until = picks.snooze(gid, now=NOW)
    t.eq(until, NOW + 30 * DAY, "Not this one: for a month")
    t.ok(all(gid not in [p["id"] for p in picks.pick(lib, 4, seed=s, now=NOW)] for s in range(300)),
         "... never picked meanwhile")
    t.ok(any(gid in [p["id"] for p in picks.pick(lib, 4, seed=s, now=NOW + 31 * DAY)] for s in range(300)),
         "... and back after the month")
    picks.forget_snoozed()
    small = [game(1), game(2, playtime=60, last_played=NOW - DAY)]
    got = picks.pick(small, 4, seed=3, exclude=["g:1"], now=NOW)
    t.eq(sorted(p["id"] for p in got), ["g:1", "g:2"], "a tiny library: shown and recent ones may come again")
    t.eq(picks.pick([], 4, seed=1, now=NOW), [], "no games: no picks")


def test_cli():
    r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--pick", "2", "--seed", "5"],
                       capture_output=True, text=True, timeout=60)
    d = json.loads(r.stdout)
    t.eq((r.returncode, len(d)), (0, 2), "--pick 2 --seed 5")
    r2 = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--pick", "2", "--seed", "5"],
                        capture_output=True, text=True, timeout=60)
    t.eq(json.loads(r2.stdout), d, "... the same again")
    t.ok(all(set(p) >= {"id", "name", "why", "installed"} for p in d), "... id, name, why, installed")
    run = lambda *a: json.loads(subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--pick"] + list(a),  # noqa: E731
                                               capture_output=True, text=True, timeout=60).stdout)
    plain = run("20", "--seed", "1")
    t.ok(any(not p["installed"] for p in plain), "--pick: games not installed included by default")
    t.ok(plain[0]["installed"], "... the first pick installed")
    t.eq(run("--all", "20", "--seed", "1"), plain, "--all (the old word) changes nothing")
    t.ok(all(p["installed"] for p in run("--installed", "20", "--seed", "1")), "--installed: installed ones only")
    r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--pick", "--bogus"], capture_output=True,
                       text=True, timeout=60)
    t.eq(r.returncode, 2, "--pick with a bad word: 2")
    _ = time


for fn in (test_rules, test_mixed_first_installed, test_reasons, test_shuffle_snooze_small, test_cli):
    t.section(fn)
sys.exit(t.finish())
