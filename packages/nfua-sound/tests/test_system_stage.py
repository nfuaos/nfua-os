#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 1, contract K1): `install.py --system --destdir DIR` into a fresh
folder with a fresh HOME (nfua_common.testing.stage): the layout lint (desktop-file-validate included), the wrapper,
the menu entry, the icons drawn off screen (the same bytes on every build), no autostart (on demand), no repo-only
part, no folder move; the user install's menu entry keys are the ones it always wrote."""
import os
import sys

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
import wire  # noqa: E402,F401  (the library)
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-sound"
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)
t = Checks("system stage")

runs = [stage.run(os.path.join(ROOT, "install.py")) for _ in range(2)]
run = runs[0]
must = ["/usr/bin/" + APP, "/usr/share/applications/%s.desktop" % APP, LIB + "/run.py", LIB + "/app.py", LIB + "/pa.py",
        LIB + "/sounds.py", LIB + "/data/sounds/nfua-default/index.theme",
        LIB + "/data/sounds/nfua-default/stereo/message.wav"]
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
    t.eq(m.get("Categories"), "Settings;HardwareSettings;AudioVideo;Audio;",
         "the package's categories pass desktop-file-validate (Audio with its main category)")
    t.ok("mmsys.cpl;" in m.get("Keywords", ""), "the Run box / search keyword mmsys.cpl")
    pngs = [text(run, "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb") for z in SIZES]
    t.ok(all(p[:8] == b"\x89PNG\r\n\x1a\n" for p in pngs), "every icon size is a PNG")
    if runs[1].rc == 0:
        again = [text(runs[1], "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb") for z in SIZES]
        t.ok(again == pngs, "two builds draw the same icon bytes")
    t.eq([p for p in staged if "/autostart/" in p], [], "no autostart entry (an on-demand dialog)")
    repo_only = [p for p in staged if p.startswith(LIB + "/") and p[len(LIB) + 1:].split("/")[0] in
                 ("shots", "tests", "packaging", "install.py", ".git", "README.md")]
    t.eq(repo_only, [], "no repo-only part is staged (shots, tests, the installer, docs)")
for r in runs:
    r.cleanup()

import install  # noqa: E402
cmd = "/home/u/.local/bin/" + APP
t.eq(install.menu_keys(cmd), dict(Name="Sound", GenericName="Sound",
                                  Comment="Change system sound devices: playback, recording, profiles and connectors",
                                  Exec=cmd, Icon=APP, Terminal=False, StartupNotify=False,
                                  Categories="Settings;HardwareSettings;Audio;",
                                  Keywords="sound;audio;mmsys;mmsys.cpl;playback;recording;speakers;microphone;profile;",
                                  StartupWMClass=APP), "the user install's menu entry keys are unchanged")
sys.exit(t.finish())
