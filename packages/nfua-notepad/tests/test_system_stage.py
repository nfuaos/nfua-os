#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 3, contract K1) and this PC's user install.

`install.py --system --destdir DIR` into a fresh folder with a fresh HOME (nfua_common.testing.stage):
the layout lint (desktop-file-validate included), nothing outside DIR, the wrapper, the menu entry
(Exec = the /usr/bin wrapper %F, the text types, the New Window action), the icons byte for byte, no autostart, no repo-only part, executable
bits only on scripts, two builds give the same bytes; the staged copy answers --keys with the
library alone (--keys); packaging/package.toml passes the K2 check; the user install (install, --status, a
second install, --undo) prints and leaves exactly what the base commit's did (tests/userinstall.py,
record in tests/data). Record the base again: python3 tests/test_system_stage.py --record"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
sys.path.insert(0, TESTS)
import wire  # noqa: E402,F401  (the library)
import userinstall  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-notepad"
BASE = "8cef686"                 # the last commit before the packaging mode
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 24, 32, 48, 64, 128, 256)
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
must = ["/usr/bin/" + APP, "/usr/share/applications/%s.desktop" % APP, LIB + "/notepad.py", LIB + "/npui.py",
        LIB + "/editor.py", LIB + "/textio.py", LIB + "/ctl.py", LIB + "/wire.py", LIB + "/oldnames.py",
        LIB + "/appicon.py", LIB + "/assets/slots.json"]
must += ["/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP) for z in SIZES]
stage.check(t, run, arch="all", must=must)
staged = set(run.staged)
if run.rc == 0:
    t.eq(text(run, "/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/notepad.py "$@"\n' % LIB,
         "the wrapper runs the installed notepad.py")
    entry = text(run, "/usr/share/applications/%s.desktop" % APP)
    m = dict(line.split("=", 1) for line in entry.split("\n\n")[0].splitlines() if "=" in line)
    import install
    t.eq((m.get("Exec"), m.get("Icon"), m.get("StartupWMClass"), m.get("Categories"), m.get("MimeType")),
         (APP + " %F", APP, APP, "Utility;TextEditor;", install.MIME),
         "menu entry: the wrapper (%F), the icon, the window class, the text types", m)
    mimes = {x for x in (m.get("MimeType") or "").split(";") if x}
    t.ok("text/x-python" in mimes and "text/x-python3" in mimes,
         "N-22: desktop entry MimeType includes Python types (text/x-python, text/x-python3)", m.get("MimeType"))
    t.ok("[Desktop Action new-window]\nName=New Window\nExec=nfua-notepad\n" in entry,
         "menu entry: the New Window action runs the wrapper", entry)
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
    with tempfile.TemporaryDirectory(prefix="nfua-notepad-staged-") as h:
        env = {"PATH": "/usr/bin:/bin", "HOME": h, "LANG": "C.UTF-8", "XDG_CONFIG_HOME": h + "/.config",
               "XDG_RUNTIME_DIR": h, "NFUA_COMMON": os.environ.get("NFUA_COMMON", "")}
        r = subprocess.run(["/usr/bin/python3", "-B", run.dest + LIB + "/notepad.py", "--keys"], env=env,
                           capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        t.ok(r.returncode == 0 and "theme" in r.stdout, "the staged copy answers --keys (no window)",
             (r.stdout + r.stderr)[-300:])
        # Staged --status via /usr/bin/nfua-notepad wrapper (directed at staged LIB) & notepad.py:
        # unset DISPLAY, closed stdin, fast (< 1 s), valid JSON, zero PyQt6 import, nothing written to HOME
        wrapper_sh = text(run, "/usr/bin/" + APP).replace(LIB, run.dest + LIB)
        t0 = time.monotonic()
        rs = subprocess.run(["/bin/sh", "-c", wrapper_sh, APP, "--status"], env=env,
                            capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
        dt = time.monotonic() - t0
        try:
            js = json.loads(rs.stdout) if rs.returncode == 0 else None
        except ValueError:
            js = None
        t.ok(rs.returncode == 0 and isinstance(js, dict) and js.get("app") == APP and js.get("running") is False,
             "staged /usr/bin/nfua-notepad --status exits 0 with valid JSON (no DISPLAY, closed stdin)",
             (rs.stderr or rs.stdout)[-300:])
        t.ok(dt < 1.0, "staged --status finishes in < 1 s (%.3f s)" % dt)
        no_qt = ("import sys, runpy; sys.modules['PyQt6'] = None; p = sys.argv[1]; "
                 "sys.argv = [p, '--status']; runpy.run_path(p, run_name='__main__')")
        rq = subprocess.run(["/usr/bin/python3", "-B", "-c", no_qt, run.dest + LIB + "/notepad.py"], env=env,
                            capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
        t.ok(rq.returncode == 0 and '"app": "nfua-notepad"' in rq.stdout,
             "staged --status imports zero PyQt6", (rq.stderr or rq.stdout)[-300:])
        left = [os.path.join(d, n) for d, _x, ns in os.walk(h) for n in ns]
        t.eq(left, [], "staged --status writes nothing into HOME")
for r in runs:
    r.cleanup()

r = subprocess.run([sys.executable, "-m", "nfua_common.packaging", "check", ROOT], capture_output=True, text=True,
                   env=dict(os.environ, PYTHONPATH=os.environ.get("NFUA_COMMON", "")), timeout=60)
t.eq(r.returncode, 0, "packaging/package.toml passes the K2 check", (r.stdout + r.stderr)[-500:])
userinstall.check(t, ROOT, TESTS, BASE, APP)
sys.exit(t.finish())
