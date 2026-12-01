#!/usr/bin/env python3
"""Contract K1 staged-install test for nfua-syscheck (`install.py --system --destdir DIR`)."""
import os
import sys

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
from nfua_syscheck import wire  # noqa: E402,F401
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-syscheck"
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 24, 32, 48, 64, 128, 256)
t = Checks("system stage")


def icon(z):
    return "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP)


runs = [stage.run(os.path.join(ROOT, "install.py")) for _ in range(2)]
run = runs[0]
must = [
    "/usr/bin/" + APP,
    "/usr/share/applications/%s.desktop" % APP,
    "/usr/lib/systemd/user/nfua-syscheck.service",
    "/usr/lib/systemd/user/nfua-syscheck.timer",
    LIB + "/run.py",
    LIB + "/nfua_syscheck/__init__.py",
    LIB + "/nfua_syscheck/hw_audit.py",
    LIB + "/nfua_syscheck/gpu_display.py",
    LIB + "/nfua_syscheck/audio_net.py",
    LIB + "/nfua_syscheck/storage_mem.py",
    LIB + "/nfua_syscheck/shell_report.py",
    LIB + "/nfua_syscheck/processes.py",
    LIB + "/nfua_syscheck/watchdog.py",
    LIB + "/nfua_syscheck/ui/app.py",
    LIB + "/assets/nfua-syscheck.svg",
]
must += [icon(z) for z in SIZES]
stage.check(t, run, arch="amd64", must=must)
staged = set(run.staged)


def text(r, p, mode="r"):
    with open(r.dest + p, mode) as f:
        return f.read()


if run.rc == 0:
    t.eq(
        text(run, "/usr/bin/" + APP),
        '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB,
        "wrapper executes installed run.py",
    )
    m = dict(line.split("=", 1) for line in text(run, "/usr/share/applications/%s.desktop" % APP).splitlines()
             if "=" in line)
    t.eq(
        (m.get("Exec"), m.get("Icon"), m.get("StartupWMClass"), m.get("Categories"), m.get("Keywords")),
        (APP, APP, APP, "System;Utility;Qt;",
         "doctor;troubleshoot;repair;diagnostics;health;gpu;audio;network;"),
        "desktop menu entry keys & search keywords",
        m,
    )
    if runs[1].rc == 0:
        t.ok(
            all(text(run, icon(z), "rb") == text(runs[1], icon(z), "rb") for z in SIZES),
            "two staged builds emit identical icon bytes",
        )
        t.eq(sorted(run.files), sorted(runs[1].files), "two staged builds emit identical file lists")
    t.eq([p for p in staged if "/autostart/" in p], [], "no autostart entry (on-demand app)")
    t.eq([p for p in staged if ".wants/" in p], [], "systemd timer shipped DISABLED by default (no .wants symlink)")
    repo_only = [
        p for p in staged
        if p.startswith(LIB + "/") and p[len(LIB) + 1:].split("/")[0]
        in ("shots", "tests", "packaging", "build", "install.py", ".git", "README.md")
    ]
    t.eq(repo_only, [], "no repo-only files staged")

for r in runs:
    r.cleanup()

sys.exit(t.finish())
