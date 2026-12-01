#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 2, contract K1): `install.py --system --destdir DIR` into a fresh
folder with a fresh HOME (nfua_common.testing.stage): the layout lint (desktop-file-validate included), the wrapper,
the menu entry, the icon sizes drawn off screen (the same bytes on every build), no timer and no autostart (the
schedule is the user's switch in the window), no repo-only part; the user install's menu entry keys are the ones
it always wrote."""
import os
import sys

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
from nfua_backup import wire  # noqa: E402,F401  (the library)
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-backup"
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 24, 32, 48, 64, 128, 256)
t = Checks("system stage")


def icon(z):
    return "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP)


runs = [stage.run(os.path.join(ROOT, "install.py")) for _ in range(2)]
run = runs[0]
must = ["/usr/bin/" + APP, "/usr/share/applications/%s.desktop" % APP, LIB + "/run.py",
        LIB + "/nfua_backup/engine.py", LIB + "/nfua_backup/schedule.py", LIB + "/assets/slots.json"]
must += [icon(z) for z in SIZES]
stage.check(t, run, arch="all", must=must)
staged = set(run.staged)


def text(r, p, mode="r"):
    with open(r.dest + p, mode) as f:
        return f.read()


if run.rc == 0:
    t.eq(text(run, "/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB,
         "the wrapper runs the installed run.py (no NFUA_COMMON in front: the package's library is installed)")
    m = dict(line.split("=", 1) for line in text(run, "/usr/share/applications/%s.desktop" % APP).splitlines()
             if "=" in line)
    t.eq((m.get("Exec"), m.get("Icon"), m.get("StartupWMClass"), m.get("Categories")),
         (APP, APP, APP, "System;Archiving;Qt;"), "menu entry", m)
    pngs = [text(run, icon(z), "rb") for z in SIZES]
    t.ok(all(p[:8] == b"\x89PNG\r\n\x1a\n" for p in pngs), "every icon size is a PNG")
    if runs[1].rc == 0:
        t.ok([text(runs[1], icon(z), "rb") for z in SIZES] == pngs, "two builds draw the same icon bytes")
        t.eq(sorted(run.files), sorted(runs[1].files), "two builds stage the same files")
    t.eq([p for p in staged if "/autostart/" in p or "/systemd/" in p], [],
         "no autostart entry and no unit (the schedule's timer is the user's, made in the window)")
    repo_only = [p for p in staged if p.startswith(LIB + "/") and p[len(LIB) + 1:].split("/")[0] in
                 ("shots", "tests", "packaging", "install.py", ".git", "README.md")]
    t.eq(repo_only, [], "no repo-only part is staged (shots, tests, the installer, docs)")
    t.eq([p for p in staged if not p.startswith(("/usr/lib/nfua/", "/usr/bin/", "/usr/share/applications/",
                                                  "/usr/share/icons/hicolor/"))], [],
         "nothing outside the code folder, the wrapper, the menu entry and the icons")
for r in runs:
    r.cleanup()

import install  # noqa: E402
cmd = "/home/u/.local/bin/" + APP
t.eq(install.menu_keys(cmd), dict(
    Name="Backup and Restore", GenericName="Backup",
    Comment="Back up files and settings to a drive or folder, restore them by date",
    Exec=cmd, Icon=APP, Terminal=False, StartupWMClass=APP,
    Categories=["System", "Archiving", "Qt"],
    Keywords=["backup", "restore", "history", "versions", "snapshot", "copy", "drive", "usb"]),
    "the user install's menu entry keys are unchanged")

# the scheduled backup's unit runs the installed command on the distro (PATH has /usr/bin/nfua-backup)
from nfua_backup import schedule  # noqa: E402
import tempfile  # noqa: E402
with tempfile.TemporaryDirectory(prefix="nfua-backup-stage-") as d:
    os.makedirs(os.path.join(d, "usr", "bin"))
    fake = os.path.join(d, "usr", "bin", APP)
    with open(fake, "w") as f:
        f.write("#!/bin/sh\n")
    os.chmod(fake, 0o755)
    old = os.environ.get("PATH")
    os.environ["PATH"] = os.path.join(d, "usr", "bin")
    try:
        svc, _timer = schedule.texts({"schedule": "daily", "schedule_time": "19:00"})
    finally:
        os.environ["PATH"] = old or ""
    t.ok("ExecStart=%s --scheduled\n" % fake in svc, "the timer's service runs the packaged command when it is on PATH",
         svc)
sys.exit(t.finish())
