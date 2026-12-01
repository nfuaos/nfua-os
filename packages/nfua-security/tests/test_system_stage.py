#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 2, contract K1): `install.py --system --destdir DIR` into a fresh
folder with a fresh HOME (nfua_common.testing.stage): the layout lint (desktop-file-validate included), the wrapper,
the menu entry, the icon sizes (the user's pictures byte for byte, the same bytes on every build), no autostart
(on demand), no repo-only part; the user install's menu entry keys are the ones it always wrote."""
import os
import sys

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
from nfua_security import wire  # noqa: E402,F401  (the library)
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-security"
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 24, 32, 48, 64, 128, 256)
PICTURE = os.path.join(ROOT, "icons", "app", "png-full", "nfua-sec-c03-gold-bezel-azure-lime_%d.png")
t = Checks("system stage")


def icon(z):
    return "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP)


runs = [stage.run(os.path.join(ROOT, "install.py")) for _ in range(2)]
run = runs[0]
must = ["/usr/bin/" + APP, "/usr/share/applications/%s.desktop" % APP, LIB + "/run.py",
        LIB + "/nfua_security/checks.py", LIB + "/nfua_security/ui/app.py", LIB + "/assets/slots.json"]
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
         (APP, APP, APP, "System;Security;Qt;"), "menu entry", m)
    for z in SIZES:
        with open(PICTURE % z, "rb") as f:
            t.ok(text(run, icon(z), "rb") == f.read(), "the %d px icon is the user's picture, byte for byte" % z)
    if runs[1].rc == 0:
        t.ok(all(text(run, icon(z), "rb") == text(runs[1], icon(z), "rb") for z in SIZES),
             "two builds stage the same icon bytes")
        t.eq(sorted(run.files), sorted(runs[1].files), "two builds stage the same files")
    t.eq([p for p in staged if "/autostart/" in p], [], "no autostart entry (an on-demand app)")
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
    Name="NFUA Security", GenericName="Security overview",
    Comment="See whether this PC is protected and open the app that fixes each part",
    Exec=cmd, Icon=APP, Terminal=False, StartupWMClass=APP,
    Categories=["System", "Security", "Qt"],
    Keywords=["security", "protection", "firewall", "updates", "encryption", "secure boot",
              "antivirus", "virus", "backup", "restore", "firmware", "account", "password"]),
    "the user install's menu entry keys are unchanged")
sys.exit(t.finish())
