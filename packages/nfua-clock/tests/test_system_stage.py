#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 3, contract K1) and this PC's user install.

`install.py --system --destdir DIR` into a fresh folder with a fresh HOME (nfua_common.testing.stage):
the layout lint (desktop-file-validate included), nothing outside DIR, the wrapper, the menu entry
(Exec = the /usr/bin wrapper, its actions), the icons drawn off screen (PNG, the same bytes as the user
install draws), the sign-in step in the NFUA session's autostart folder (OnlyShowIn=XFCE;), no repo-only
part, executable bits only on scripts, two builds give the same bytes; the staged copy answers
--version with the library alone; packaging/package.toml passes the K2 check; the user install
(install, --status, a second install, --undo) prints and leaves exactly what the base commit's did
(tests/userinstall.py, record in tests/data). Record the base again: python3 tests/test_system_stage.py --record"""
import hashlib
import os
import subprocess
import sys
import tempfile

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
sys.path.insert(0, TESTS)
from nfua_clock import wire  # noqa: E402,F401  (the library)
import userinstall  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-clock"
BASE = "9627b00"                 # the last commit before the packaging mode
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 24, 32, 48, 64, 128, 256)
REPO_ONLY = ("shots", "tests", "packaging", "install.py", ".git", "README.md", ".gitignore", "dev")

if sys.argv[1:] == ["--record"]:
    print("recorded", userinstall.record(ROOT, TESTS, BASE, APP))
    sys.exit(0)

t = Checks("system stage")


def text(r, p, mode="r"):
    with open(r.dest + p, mode) as f:
        return f.read()


def keys(body):
    return dict(line.split("=", 1) for line in body.split("\n\n")[0].splitlines() if "=" in line)


def digest(r):
    out = {}
    for rel in r.files:
        p = os.path.join(r.dest, rel)
        out[rel] = ("link", os.readlink(p)) if os.path.islink(p) else (
            "%o" % (os.stat(p).st_mode & 0o777), hashlib.sha256(open(p, "rb").read()).hexdigest())
    return out


runs = [stage.run(os.path.join(ROOT, "install.py")) for _ in range(2)]
run = runs[0]
must = ["/usr/bin/" + APP, "/usr/share/applications/%s.desktop" % APP, LIB + "/run.py",
        LIB + "/nfua_clock/__init__.py", LIB + "/nfua_clock/store.py", LIB + "/nfua_clock/ui/app.py", LIB + "/nfua_clock/service.py",
        LIB + "/nfua_clock/wire.py", LIB + "/assets/slots.json"]
must += ["/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP) for z in SIZES]
stage.check(t, run, arch="all", must=must, autostart=[APP])
staged = set(run.staged)
if run.rc == 0:
    t.eq(text(run, "/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB,
         "the wrapper runs the installed run.py")
    entry = text(run, "/usr/share/applications/%s.desktop" % APP)
    m = keys(entry)
    t.eq((m.get("Exec"), m.get("Icon"), m.get("StartupWMClass"), m.get("Categories")),
         (APP, APP, APP, "Utility;Clock;Qt;"), "menu entry: the wrapper, the icon, the window class", m)
    t.ok(all("Exec=nfua-clock --tab %s\n" % tab in entry for tab in ("timer", "stopwatch", "focus", "alarm")),
         "menu entry: one action per tab, each runs the wrapper", entry)
    a = keys(text(run, "/etc/xdg/xdg-nfua/autostart/%s.desktop" % APP))
    t.eq((a.get("Exec"), a.get("OnlyShowIn"), a.get("NoDisplay")), (APP + " --resume-saved", "XFCE;", "true"),
         "sign-in step: resumes saved timers and alarms, only in the NFUA session's folder", a)
    t.eq([p for p in staged if "/autostart/" in p], ["/etc/xdg/xdg-nfua/autostart/%s.desktop" % APP],
         "no other autostart entry (nothing in plain /etc/xdg/autostart)")
    pngs = [text(run, "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb") for z in SIZES]
    t.ok(all(p[:8] == b"\x89PNG\r\n\x1a\n" for p in pngs), "every icon size is a PNG")
    t.eq([p for p in staged if p.startswith(LIB + "/") and p[len(LIB) + 1:].split("/")[0] in REPO_ONLY], [],
         "no repo-only part is staged (tests, shots, the installer, docs, packaging)")
    bad = []
    for p in staged:
        if p.startswith(LIB + "/"):
            with open(run.dest + p, "rb") as f:
                script = f.read(2) == b"#!"
            if bool(os.stat(run.dest + p).st_mode & 0o111) != script:
                bad.append(p)
    t.eq(bad, [], "executable bit exactly on the files that start with #! (lintian)")
    if runs[1].rc == 0:
        t.eq(digest(runs[1]), digest(run), "two builds stage the same files with the same bytes and modes")
    with tempfile.TemporaryDirectory(prefix="nfua-clock-staged-") as h:
        env = {"PATH": "/usr/bin:/bin", "HOME": h, "LANG": "C.UTF-8", "XDG_CONFIG_HOME": h + "/.config",
               "XDG_RUNTIME_DIR": h, "NFUA_COMMON": os.environ.get("NFUA_COMMON", ""), "QT_QPA_PLATFORM": "offscreen"}
        r = subprocess.run(["/usr/bin/python3", "-B", run.dest + LIB + "/run.py", "--version"], env=env,
                           capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        t.eq((r.returncode, r.stdout.split(" ")[0]), (0, APP), "the staged copy answers --version",
             (r.stdout + r.stderr)[-300:])
for r in runs:
    r.cleanup()

r = subprocess.run([sys.executable, "-m", "nfua_common.packaging", "check", ROOT], capture_output=True, text=True,
                   env=dict(os.environ, PYTHONPATH=os.environ.get("NFUA_COMMON", "")), timeout=60)
t.eq(r.returncode, 0, "packaging/package.toml passes the K2 check", (r.stdout + r.stderr)[-500:])
ui = userinstall.check(t, ROOT, TESTS, BASE, APP)
if run.rc == 0 and ui["rows"]:
    home = ui["rows"][0][3]
    user = [home.get(".local/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP)) for z in SIZES]
    t.eq([u[2] if u else None for u in user], [hashlib.sha256(p).hexdigest() for p in pngs],
         "the package's icons are the bytes the user install draws")
sys.exit(t.finish())
