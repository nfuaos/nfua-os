#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 3, contract K1) and this PC's user install.

`install.py --system --destdir DIR` into a fresh folder with a fresh HOME (nfua_common.testing.stage):
the layout lint (desktop-file-validate included), nothing outside DIR, the wrapper, the menu entry
(Exec = the /usr/bin wrapper), the icons byte for byte, no autostart, no repo-only part, executable
bits only on scripts, two builds give the same bytes; the staged copy answers `--eval` with the
library alone; packaging/package.toml passes the K2 check; the user install (install, --status, a
second install, --undo) prints and leaves exactly what the base commit's did (tests/userinstall.py,
record in tests/data). Record the base again: python3 tests/test_system_stage.py --record"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
sys.path.insert(0, TESTS)
import wire  # noqa: E402,F401  (the library)
import userinstall  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-calc"
BASE = "1a38945"                 # the last commit before the packaging mode
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)
REPO_ONLY = ("shots", "tests", "packaging", "install.py", ".git", "README.md", ".gitignore", "LICENSE")

if sys.argv[1:] == ["--record"]:
    print("recorded", userinstall.record(ROOT, TESTS, BASE, APP))
    sys.exit(0)

t = Checks("system stage")


def text(r, p, mode="r"):
    with open(r.dest + p, mode) as f:
        return f.read()


def digest(r):
    out = {}
    for rel in r.files:
        p = os.path.join(r.dest, rel)
        out[rel] = ("link", os.readlink(p)) if os.path.islink(p) else (
            "%o" % (os.stat(p).st_mode & 0o777), hashlib.sha256(open(p, "rb").read()).hexdigest())
    return out


runs = [stage.run(os.path.join(ROOT, "install.py")) for _ in range(2)]
run = runs[0]
must = ["/usr/bin/" + APP, "/usr/share/applications/%s.desktop" % APP, LIB + "/run.py", LIB + "/app.py",
        LIB + "/engine.py", LIB + "/wire.py", LIB + "/appicon.py", LIB + "/assets/slots.json"]
must += ["/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP) for z in SIZES]
stage.check(t, run, arch="all", must=must)
staged = set(run.staged)
if run.rc == 0:
    t.eq(text(run, "/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB,
         "the wrapper runs the installed run.py")
    entry = text(run, "/usr/share/applications/%s.desktop" % APP)
    m = dict(line.split("=", 1) for line in entry.split("\n\n")[0].splitlines() if "=" in line)
    t.eq((m.get("Exec"), m.get("Icon"), m.get("StartupWMClass"), m.get("Categories")),
         (APP, APP, APP, "Utility;Calculator;"), "menu entry: the wrapper, the icon, the window class", m)
    t.ok("[Desktop Action programmer]\nName=Programmer\nExec=nfua-calc --mode programmer\n" in entry,
         "menu entry: the Programmer action runs the wrapper", entry)
    import appicon
    have = appicon.files()
    t.eq([text(run, "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb") for z in SIZES],
         [open(have[z], "rb").read() for z in SIZES], "every icon size is the carried picture, byte for byte")
    t.eq([p for p in staged if "/autostart/" in p], [], "no autostart entry (on demand)")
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
    with tempfile.TemporaryDirectory(prefix="nfua-calc-staged-") as h:
        env = {"PATH": "/usr/bin:/bin", "HOME": h, "LANG": "C.UTF-8", "XDG_CONFIG_HOME": h + "/.config",
               "XDG_RUNTIME_DIR": h, "NFUA_COMMON": os.environ.get("NFUA_COMMON", ""), "QT_QPA_PLATFORM": "offscreen"}
        r = subprocess.run(["/usr/bin/python3", "-B", run.dest + LIB + "/run.py", "--eval", "6*7"], env=env,
                           capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        try:
            ans = json.loads(r.stdout)
        except ValueError:
            ans = None
        t.eq((r.returncode, (ans or {}).get("exact")), (0, "42"), "the staged copy answers --eval 6*7 = 42",
             (r.stdout + r.stderr)[-300:])
for r in runs:
    r.cleanup()

r = subprocess.run([sys.executable, "-m", "nfua_common.packaging", "check", ROOT], capture_output=True, text=True,
                   env=dict(os.environ, PYTHONPATH=os.environ.get("NFUA_COMMON", "")), timeout=60)
t.eq(r.returncode, 0, "packaging/package.toml passes the K2 check", (r.stdout + r.stderr)[-500:])
userinstall.check(t, ROOT, TESTS, BASE, APP)
sys.exit(t.finish())
