#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 2, contract K1): `install.py --system --destdir DIR` into a fresh
folder with a fresh HOME (nfua_common.testing.stage): the layout lint (desktop-file-validate included), the wrapper,
the menu entry, the set pictures of icons/app byte for byte (also kept in the code folder: the window loads them), no autostart (on demand), no repo-only part, no folder copy;
and the user install (install, --status, --undo) writes and prints exactly what it did before the staging
(the reference of tests/userinstall.py)."""
import os
import sys

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
sys.path.insert(0, TESTS)
import wire  # noqa: E402,F401  (the library)
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
import userinstall  # noqa: E402

APP = "nfua-tasksched"
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)
t = Checks("system stage")

run = stage.run(os.path.join(ROOT, "install.py"))
must = ["/usr/bin/" + APP, "/usr/share/applications/%s.desktop" % APP, LIB + "/run.py", LIB + "/app.py",
        LIB + "/sched.py", LIB + "/units.py", LIB + "/model.py", LIB + "/assets/slots.json",
        LIB + "/icons/app/SOURCE.txt", LIB + "/icons/app/admin-tasksched_32.png"]
must += ["/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP) for z in SIZES]
stage.check(t, run, arch="all", must=must)
staged = set(run.staged)


def text(p, mode="r"):
    with open(run.dest + p, mode) as f:
        return f.read()


if run.rc == 0:
    t.eq(text("/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB,
         "the wrapper runs the installed run.py")
    m = dict(line.split("=", 1) for line in text("/usr/share/applications/%s.desktop" % APP).splitlines() if "=" in line)
    t.eq((m.get("Name"), m.get("Exec"), m.get("Icon"), m.get("StartupWMClass")), ("Task Scheduler", APP, APP, APP),
         "menu entry: name, the package's command, icon, window class", m)
    t.eq(m.get("Categories"), "System;Settings;", "menu categories")
    for z in SIZES:
        with open(os.path.join(ROOT, "icons", "app", "admin-tasksched_%d.png" % z), "rb") as f:
            want = f.read()
        t.ok(text("/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb") == want,
             "icon %d is the set picture of icons/app byte for byte" % z)
    t.eq([p for p in staged if "/autostart/" in p], [], "no autostart entry (an on-demand window)")
    repo_only = [p for p in staged if p.startswith(LIB + "/") and p[len(LIB) + 1:].split("/")[0] in
                 ("shots", "tests", "packaging", "tools", "install.py", ".git", "README.md")]
    t.eq(repo_only, [], "no repo-only part is staged (shots, tests, tools/, the installer, docs)")
    t.eq(sorted(p for p in staged if not p.startswith((LIB + "/", "/usr/share/icons/hicolor/"))),
         sorted(["/usr/bin/" + APP, "/usr/share/applications/%s.desktop" % APP]),
         "nothing else outside the code folder and the icons")
run.cleanup()

# the user install: the same files and the same output as at BASE
now = userinstall.collect(ROOT)
ref = userinstall.reference()
t.eq([r[0] for r in now], [r[0] for r in ref], "the same user-install steps as the reference")
for a, b in zip(now, ref):
    t.eq(a[1:], b[1:], "user install %s: exit code, output and files as at %s" % (" ".join(a[0]) or "(install)",
                                                                                 userinstall.BASE))
if userinstall.have_base():
    t.eq(userinstall.collect_base(), ref, "the stored reference is what %s does (made again from git)" % userinstall.BASE)
else:
    t.ok(True, "no git history here (the harness's export): the stored reference is used")
sys.exit(t.finish())
