#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 2, contract K1): `install.py --system --destdir DIR` into a fresh
folder with a fresh HOME (nfua_common.testing.stage): the layout lint (desktop-file-validate included), the wrapper,
the menu entry with its tab actions, the icons drawn off screen (the same bytes on every build), no autostart (on
demand), no repo-only part; the user install's menu entry is the one it always wrote."""
import os
import sys

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
from nfua_resmon import wire  # noqa: E402,F401  (the library)
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-resmon"
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 24, 32, 48, 64, 128, 256)
t = Checks("system stage")

runs = [stage.run(os.path.join(ROOT, "install.py")) for _ in range(2)]
run = runs[0]
must = ["/usr/bin/" + APP, "/usr/share/applications/%s.desktop" % APP, LIB + "/run.py",
        LIB + "/assets/slots.json", LIB + "/nfua_resmon/__init__.py", LIB + "/nfua_resmon/sampler.py",
        LIB + "/nfua_resmon/ui/app.py"]
must += ["/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP) for z in SIZES]
rep = stage.check(t, run, arch="all", must=must)
staged = set(run.staged)


def text(r, p, mode="r"):
    with open(r.dest + p, mode) as f:
        return f.read()


if run.rc == 0:
    t.eq(text(run, "/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB,
         "the wrapper runs the installed run.py")
    entry = text(run, "/usr/share/applications/%s.desktop" % APP)
    m = dict(line.split("=", 1) for line in entry.split("\n\n")[0].splitlines() if "=" in line)
    t.eq((m.get("Exec"), m.get("Icon"), m.get("StartupWMClass")), (APP, APP, APP), "menu entry", m)
    t.eq(m.get("Actions"), "cpu;memory;disk;network;", "one action per tab")
    t.ok("Exec=%s --tab network" % APP in entry, "a tab action runs the package's command")
    pngs = [text(run, "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb") for z in SIZES]
    t.ok(all(p[:8] == b"\x89PNG\r\n\x1a\n" for p in pngs), "every icon size is a PNG")
    if runs[1].rc == 0:
        t.eq(sorted(runs[1].files), sorted(run.files), "two builds stage the same files")
        same = all(text(run, p, "rb") == text(runs[1], p, "rb") for p in run.staged)
        t.ok(same, "two builds stage the same bytes (icons drawn the same)")
    t.eq([p for p in staged if "/autostart/" in p], [], "no autostart entry (an on-demand app)")
    repo_only = [p for p in staged if p.startswith(LIB + "/") and p[len(LIB) + 1:].split("/")[0] in
                 ("shots", "tests", "packaging", "install.py", ".git", "README.md", "__pycache__")]
    t.eq(repo_only, [], "no repo-only part is staged (shots, tests, packaging, the installer, docs)")
for r in runs:
    r.cleanup()

import install  # noqa: E402
cmd = "/home/u/.local/bin/" + APP
acts, keys = install.menu_entry(cmd)
t.eq(acts, {"cpu": {"Name": "CPU", "Exec": cmd + " --tab cpu"}, "memory": {"Name": "Memory", "Exec": cmd + " --tab memory"},
            "disk": {"Name": "Disk", "Exec": cmd + " --tab disk"}, "network": {"Name": "Network", "Exec": cmd + " --tab network"}},
     "the user install's tab actions are unchanged")
t.eq(keys, dict(Name="Resource Monitor", GenericName="Resource monitor",
                Comment="Processor, memory, disk and network use per process, live",
                Exec=cmd, Icon=APP, Terminal=False, StartupWMClass=APP,
                Categories=["System", "Monitor", "Qt"],
                Keywords=["resource", "monitor", "cpu", "memory", "disk", "network", "process", "handles",
                          "ports", "performance"]), "the user install's menu entry keys are unchanged")
sys.exit(t.finish())
