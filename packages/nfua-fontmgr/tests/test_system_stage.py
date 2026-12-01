#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 2, contract K1): `install.py --system --destdir DIR` into a fresh
folder with a fresh HOME (nfua_common.testing.stage): the layout lint (desktop-file-validate included), the wrapper,
the menu entry, the icons byte for byte from icons/app (the same bytes on every build), no autostart (on demand),
no repo-only part, no migration; the user install's menu entry keys are the ones it always wrote."""
import os
import sys

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
import wire  # noqa: E402,F401  (the library)
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-fontmgr"
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)
t = Checks("system stage")

runs = [stage.run(os.path.join(ROOT, "install.py")) for _ in range(2)]
run = runs[0]
must = ["/usr/bin/" + APP, "/usr/share/applications/%s.desktop" % APP, LIB + "/run.py", LIB + "/app.py",
        LIB + "/fontdb.py", LIB + "/viewer.py", LIB + "/wire.py", "/usr/share/applications/nfua-fontview.desktop", LIB + "/assets/slots.json"]
must += ["/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP) for z in SIZES]
rep = stage.check(t, run, arch="all", must=must)
staged = set(run.staged)


def text(r, p, mode="r"):
    with open(r.dest + p, mode) as f:
        return f.read()


if run.rc == 0:
    t.eq(text(run, "/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB,
         "the wrapper runs the installed run.py")
    m = dict(line.split("=", 1) for line in text(run, "/usr/share/applications/%s.desktop" % APP).splitlines()
             if "=" in line)
    t.eq((m.get("Exec"), m.get("Icon"), m.get("StartupWMClass")), (APP, APP, APP), "menu entry", m)
    t.ok("fonts;" in m.get("Keywords", ""), "the search keyword fonts")
    v = dict(line.split("=", 1) for line in text(run, "/usr/share/applications/nfua-fontview.desktop").splitlines()
             if "=" in line)
    t.eq((v.get("Exec"), v.get("NoDisplay"), v.get("Icon")), (APP + " --view %f", "true", APP),
         "the Font Viewer entry opens a file with the package's command, hidden from menus", v)
    t.ok(v.get("MimeType", "").startswith("font/ttf;font/otf;"), "the Font Viewer entry says it opens font files")
    t.eq([p for p in staged if "mimeapps" in p], [], "no mimeapps file (nfua-session's)")
    import appicon
    have = appicon.files()
    for z in SIZES:
        with open(have[z], "rb") as f:
            want = f.read()
        t.ok(text(run, "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb") == want,
             "icon %d px = the carried icons/app file byte for byte" % z)
    if runs[1].rc == 0:
        t.eq(sorted(runs[1].files), sorted(run.files), "two builds stage the same files")
        same = all(text(run, p, "rb") == text(runs[1], p, "rb") for p in run.staged)
        t.ok(same, "two builds stage the same bytes")
    t.eq([p for p in staged if "/autostart/" in p], [], "no autostart entry (an on-demand app)")
    repo_only = [p for p in staged if p.startswith(LIB + "/") and p[len(LIB) + 1:].split("/")[0] in
                 ("shots", "tests", "packaging", "install.py", ".git", "README.md", "__pycache__")]
    t.eq(repo_only, [], "no repo-only part is staged (shots, tests, packaging, the installer, docs)")
    t.eq(sorted(os.listdir(run.home)), [], "no settings folder made (no migration step)")
for r in runs:
    r.cleanup()

import install  # noqa: E402
cmd = "/home/u/.local/bin/" + APP
t.eq(install.menu_keys(cmd), (
    dict(Name="Fonts", GenericName="Fonts",
         Comment="Preview, delete, or show and hide the fonts installed on your computer",
         Exec=cmd, Icon=APP, Terminal=False, StartupNotify=False,
         Categories="Settings;DesktopSettings;",
         Keywords="fonts;font;typeface;fontview;install font;hide font;",
         StartupWMClass=APP),
    dict(Name="Font Viewer", GenericName="Font Viewer",
         Comment="Show a font file: its name, version and samples at 12 to 72 points",
         Exec=cmd + " --view %f", Icon=APP, Terminal=False, StartupNotify=False,
         NoDisplay=True, MimeType=("font/ttf;font/otf;font/collection;font/woff;font/woff2;font/sfnt;application/x-font-ttf;"
                                   "application/x-font-otf;application/x-font-ttc;application/vnd.ms-opentype;"
                                   "application/font-woff;application/x-font-woff;"),
         Categories="Utility;", Keywords="fontview;font viewer;", StartupWMClass=APP)),
     "the user install's menu entry keys are unchanged (both entries)")
sys.exit(t.finish())
