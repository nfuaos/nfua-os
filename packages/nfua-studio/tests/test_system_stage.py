#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 2, contract K1): `install.py --system --destdir DIR` into a fresh
folder with a fresh HOME (nfua_common.testing.stage): the layout lint (desktop-file-validate included), the wrapper,
the menu entry, the icons drawn off screen (the same bytes on every build), the fresh-user preset as a system
default (a conffile that Studio reads as "NFUA default"), no autostart, no repo-only part; the user install's menu
entry keys are the ones it always wrote and its launcher still names a given library."""
import json
import os
import sys

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
from nfua_studio import wire  # noqa: E402,F401  (the library)
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-studio"
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 24, 32, 48, 64, 128, 256)
PRESET = "/etc/xdg/nfua/studio/default-preset.json"
t = Checks("system stage")

runs = [stage.run(os.path.join(ROOT, "install.py")) for _ in range(2)]
run = runs[0]
must = ["/usr/bin/" + APP, "/usr/share/applications/%s.desktop" % APP, LIB + "/run.py", LIB + "/nfua_studio/presets.py",
        LIB + "/nfua_studio/ui/app.py", LIB + "/nfua_studio/data/icon-families.json", LIB + "/assets/slots.json",
        PRESET]
must += ["/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP) for z in SIZES]
rep = stage.check(t, run, arch="all", must=must)
staged = set(run.staged)


def text(r, p, mode="r"):
    with open(r.dest + p, mode) as f:
        return f.read()


if run.rc == 0:
    t.eq(text(run, "/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB,
         "the wrapper runs the installed run.py (no library path in front)")
    m = dict(line.split("=", 1) for line in text(run, "/usr/share/applications/%s.desktop" % APP).splitlines()
             if "=" in line)
    t.eq((m.get("Exec"), m.get("Icon"), m.get("StartupWMClass")), (APP, APP, APP), "menu entry", m)
    pngs = {z: text(run, "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb") for z in SIZES}
    t.ok(all(p[:8] == b"\x89PNG\r\n\x1a\n" for p in pngs.values()), "every icon size is a PNG")
    if runs[1].rc == 0:
        t.ok(all(text(runs[1], "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb") == pngs[z]
                 for z in SIZES), "two builds draw the same icon bytes")
        t.eq(text(runs[1], PRESET), text(run, PRESET), "two builds write the same preset file")
    from nfua_studio import presets
    data = json.loads(text(run, PRESET))
    t.eq(presets.check(data), [], "the staged fresh-user preset is a valid preset")
    t.eq((data["name"], data["parts"]), (presets.DEFAULT_NAME, presets.fresh_parts()),
         "it holds the built-in fresh-user look", data)
    old = os.environ.get("XDG_CONFIG_DIRS")
    os.environ["XDG_CONFIG_DIRS"] = run.dest + "/etc/xdg"
    try:
        d = presets.builtin_default()
        t.eq(d.get("source"), run.dest + PRESET, "Studio reads it as NFUA default ($XDG_CONFIG_DIRS/nfua/studio)", d)
    finally:
        if old is None:
            os.environ.pop("XDG_CONFIG_DIRS", None)
        else:
            os.environ["XDG_CONFIG_DIRS"] = old
    t.eq([p for p in staged if "/autostart/" in p], [], "no autostart entry (on demand)")
    repo_only = [p for p in staged if p.startswith(LIB + "/") and p[len(LIB) + 1:].split("/")[0] in
                 ("shots", "tests", "packaging", "install.py", ".git", "README.md")]
    t.eq(repo_only, [], "no repo-only part is staged (shots, tests, the installer, docs)")
for r in runs:
    r.cleanup()

import install  # noqa: E402
cmd = "/home/u/.local/bin/" + APP
t.eq(install.menu_keys(cmd), dict(Name="NFUA Studio", GenericName="Personalization",
                                  Comment="Every icon of the desktop in one place: see where it shows, choose your own",
                                  Exec=cmd, Icon=APP, Terminal=False, StartupWMClass=APP,
                                  Categories=["Settings", "DesktopSettings", "Qt"],
                                  Keywords=["icon", "icons", "theme", "personalize", "personalization", "pack", "look"]),
     "the user install's menu entry keys are unchanged")
sys.exit(t.finish())
