"""Flatpak, opt-in, on the stand-in flatpak (which works only after the fake `flatpak` package is installed and
refuses anything that is not --user): off, Flathub only on request, search, permissions in plain words,
install / update / remove for the user only, application ids checked, the command line."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.testing.check import Checks       # noqa: E402

import fixture                                     # noqa: E402

t = Checks("flatpak")
W = tempfile.mkdtemp(prefix="nfua-install-flatpak-")
fx = fixture.build(W)
fx.apply_env()
from nfua_install import flatpak                   # noqa: E402


def cli(*args):
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py")] + list(args), capture_output=True, text=True,
                       env=fx.env(), timeout=60)
    return r.returncode, json.loads(r.stdout) if "--json" in args else r.stdout


t.eq(flatpak.available(), False, "off while the flatpak package is not installed")
t.eq(cli("--flatpak", "--json")[1], {"on": False, "flathub": False, "remotes": [], "installed": []}, "--flatpak: off")
w = fx.world()
w["packages"]["flatpak"]["installed"] = "1.16.6-1"
fx._write(w)
t.eq(flatpak.available(), True, "on once the package is there")
t.eq((flatpak.remotes(), flatpak.has_flathub()), ([], False), "no remote until the user adds one")
t.eq(flatpak.search("paint"), [], "nothing to search without Flathub")
t.ok(flatpak.add_flathub(), "Add Flathub")
t.ok(flatpak.has_flathub(), "Flathub is there (user remote)")
rows = flatpak.search("paint")
t.eq([(r["id"], r["name"], r["version"]) for r in rows], [("org.example.Painter", "Painter", "2.0")], "search")
p = flatpak.permissions("org.example.Painter")
for w_ in ("Internet and local network", "shows windows", "sound and microphone", "the graphics card",
           "your Pictures folder", "your whole home folder"):
    t.ok(w_ in p, "permission in plain words: " + w_, p)
t.eq(flatpak.permissions("org.example.Notes"), ["no extra permissions (it only sees its own sandbox)"], "none")
lines = []
r = flatpak.install("org.example.Painter", on_line=lines.append)
t.ok(r["ok"] and any("Installation complete" in l for l in lines), "install for the user", r)
t.eq([(a["id"], a["version"]) for a in flatpak.installed()], [("org.example.Painter", "2.0")], "listed")
t.eq(flatpak.updates(), [], "no update yet")
fp_path = os.path.join(fx.root, "standin", "flatpak.json")
fp = json.load(open(fp_path))
fp["catalog"]["org.example.Painter"]["version"] = "2.1"
json.dump(fp, open(fp_path, "w"))
t.eq(flatpak.updates(), [{"id": "org.example.Painter", "version": "2.1"}], "an update is found (only asked)")
t.eq(flatpak.installed()[0]["version"], "2.0", "... and not installed by asking")
t.ok(flatpak.update()["ok"] and flatpak.installed()[0]["version"] == "2.1", "Update all")
rc, d = cli("--flatpak", "--json")
t.ok(d["on"] and d["flathub"] and d["installed"][0]["id"] == "org.example.Painter", "--flatpak", d)
t.ok(flatpak.remove("org.example.Painter")["ok"] and flatpak.installed() == [], "remove")
for bad in ("../etc", "-y", "org.x", "org.example.Painter;rm", ""):
    for fn in (flatpak.install, flatpak.remove, flatpak.permissions):
        try:
            fn(bad)
            t.ok(False, "refused id %r" % bad)
        except flatpak.Problem:
            pass
t.ok(True, "bad application ids are refused before flatpak runs")
calls = [c["args"] for c in fx.calls("flatpak")]
t.ok(calls and all(("--user" in c or "--system" in c) for c in calls if c != ["--version"]),
     "every flatpak call specifies --user or --system")

# --system Flathub remote (Hardware P1-3): works identically when configured system-wide (as in ISO)
cat_sys = json.loads(json.dumps(fp["catalog"]))
cat_sys["org.example.Painter"]["version"] = "2.0"
with open(fp_path, "w") as f:
    json.dump({
        "remotes": {},
        "system_remotes": {"flathub": "https://dl.flathub.org/repo/"},
        "catalog": cat_sys,
        "installed": {},
        "system_installed": {},
    }, f)
t.ok(flatpak.has_flathub(), "system Flathub remote is detected")
t.eq([(r["id"], r["name"]) for r in flatpak.search("paint")], [("org.example.Painter", "Painter")],
     "search finds apps from --system Flathub")
t.ok(len(flatpak.permissions("org.example.Painter")) >= 1, "permissions read from --system Flathub")
r = flatpak.install("org.example.Painter")
t.ok(r["ok"], "install succeeds against --system Flathub")
t.eq([(a["id"], a["version"]) for a in flatpak.installed()], [("org.example.Painter", "2.0")],
     "--system installed app detected by installed()")
fp_now = json.load(open(fp_path))
fp_now["catalog"]["org.example.Painter"]["version"] = "2.2"
json.dump(fp_now, open(fp_path, "w"))
t.eq(flatpak.updates(), [{"id": "org.example.Painter", "version": "2.2"}], "updates() finds --system app update")
t.ok(flatpak.update("org.example.Painter")["ok"] and flatpak.installed()[0]["version"] == "2.2",
     "update(appid) updates --system app")
t.ok(flatpak.remove("org.example.Painter")["ok"] and flatpak.installed() == [],
     "remove(appid) removes --system app")

# Preinstalled Mozilla .deb firefox detected as Installed + stale "Flatpak page" message gone
from nfua_install import programs as _P  # noqa: E402
real_progs = _P.load(_P.FILE)
ff = _P.entry("firefox", real_progs)
t.ok(ff and ff["route"].get("package") == "firefox", "firefox entry names .deb package fallback")
st_ff_deb = _P.state(ff, show=lambda _n: {"firefox": {"name": "firefox", "installed": "148.0~build1",
                                                       "snap_wrapper": False}},
                     flatpak_state=lambda: (False, False, set()))
t.ok(st_ff_deb["installed"] == "148.0~build1" and st_ff_deb["available"],
     "preinstalled Mozilla .deb firefox shows as Installed even when Flatpak is off", st_ff_deb)
st_ff_snap = _P.state(ff, show=lambda _n: {"firefox": {"name": "firefox", "installed": "1:1snap1",
                                                        "snap_wrapper": True}},
                      flatpak_state=lambda: (False, False, set()))
t.ok(not st_ff_snap["installed"] and "Flatpak page" not in st_ff_snap["how"] and
     "Sources & History" in st_ff_snap["how"],
     "snap wrapper firefox is not treated as installed and stale 'Flatpak page' text is fixed", st_ff_snap)
# ---------------------------------------------------------------- M-16: a Chromium-based browser from Flathub
from nfua_install import browserflags, programs   # noqa: E402

real = programs.load(programs.FILE)
t.eq(programs.problems(real), [], "the real catalog with browser_flags passes its own checks")
fl = {r["route"]["id"]: r["route"].get("browser_flags") for r in real["programs"] if r["route"]["via"] == "flathub"}
t.ok(sum(1 for v in fl.values() if v) >= 2 and all(v.endswith("-flags.conf") for v in fl.values() if v),
     "the catalog's Chromium-based Flathub browsers name their flags file", fl)
bad = {"programs": [{"id": "x", "title": "X", "names": ["x"], "publisher": "P", "about": "A",
                     "route": {"via": "flathub", "id": "org.example.X", "browser_flags": "../../etc/x"}}]}
t.ok(any("browser_flags" in p_ for p_ in programs.problems(bad)), "a bad browser_flags name is a catalog problem")
cat = {"programs": [{"id": "webby", "title": "Webby", "names": ["webby"], "publisher": "P", "about": "A browser",
                     "route": {"via": "flathub", "id": "org.example.Webby", "browser_flags": "webby-flags.conf"}}]}
t.eq(programs.browser_flags("org.example.Webby", cat), "webby-flags.conf", "browser_flags of a listed browser")
t.eq(programs.browser_flags("org.example.Painter", cat), None, "an app that is no listed browser: none")
lines = []
r = browserflags.setup("org.example.Webby", lines.append, flags="webby-flags.conf")
calls = fx.hwsetup_calls()
t.ok(r["ran"] and r["ok"] and calls and calls[-1]["argv"] == ["--user", "--browser", "org.example.Webby=webby-flags.conf"],
     "Hardware setup runs --user --browser APP-ID=NAME-flags.conf", (r, calls))
t.eq(calls[-1]["claude"], [], "... without CLAUDE* variables in its environment")
t.ok(any("stand-in hardware setup" in l for l in lines), "its lines go to the job window", lines)
n = len(fx.hwsetup_calls())
t.eq(browserflags.setup("org.example.Painter", lines.append, flags=None)["ran"], False, "not a browser: nothing runs")
t.eq(browserflags.after_flatpak_install("org.example.Webby", {"ok": False, "rc": 1}, lines.append),
     {"ok": False, "rc": 1}, "a failed install: Hardware setup is not run")
t.eq(len(fx.hwsetup_calls()), n, "... (no call)")
with open(os.path.join(fx.hwsetup, "exit-code"), "w") as f:
    f.write("1")
lines = []
r = browserflags.setup("org.example.Webby", lines.append, flags="webby-flags.conf")
t.ok(r["ran"] and not r["ok"] and any("not changed" in l and "is installed" in l for l in lines),
     "Hardware setup refuses: one clear line, the browser stays installed", lines)
os.unlink(os.path.join(fx.hwsetup, "exit-code"))
os.environ["NFUA_INSTALL_HWSETUP"] = os.path.join(W, "no-such-folder")
lines = []
r = browserflags.setup("org.example.Webby", lines.append, flags="webby-flags.conf")
t.ok(not r["ran"] and r["ok"] and "not installed" in " ".join(lines), "no Hardware setup here: one line", lines)
os.environ["NFUA_INSTALL_HWSETUP"] = fx.hwsetup

fixture.remove(W)
sys.exit(t.finish())
