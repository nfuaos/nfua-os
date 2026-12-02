#!/usr/bin/env python3
"""Contract K1 staged-install test for nfua-terminal (`install.py --system --destdir DIR`)."""
import os
import sys

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
from nfua_terminal import wire  # noqa: E402,F401
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-terminal"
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
    "/usr/share/xfce4/helpers/%s.desktop" % APP,
    LIB + "/run.py",
    LIB + "/nfua_terminal/__init__.py",
    LIB + "/nfua_terminal/settings.py",
    LIB + "/nfua_terminal/paste_guard.py",
    LIB + "/nfua_terminal/cheatsheet.py",
    LIB + "/nfua_terminal/prompt_state.py",
    LIB + "/nfua_terminal/shell_init.py",
    LIB + "/nfua_terminal/suggestions.py",
    LIB + "/nfua_terminal/split_model.py",
    LIB + "/nfua_terminal/theme_gtk.py",
    LIB + "/nfua_terminal/helpers/edit",
    LIB + "/nfua_terminal/ui/suggest_overlay.py",
    LIB + "/nfua_terminal/ui/window.py",
    LIB + "/assets/nfua-terminal.svg",
]
must += [icon(z) for z in SIZES]
stage.check(t, run, arch="all", must=must)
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
    m = dict(
        line.split("=", 1)
        for line in text(run, "/usr/share/applications/%s.desktop" % APP).splitlines()
        if "=" in line
    )
    t.eq(
        (m.get("Exec"), m.get("Icon"), m.get("StartupWMClass"), m.get("Categories")),
        (APP, APP, APP, "System;TerminalEmulator;"),
        "desktop menu entry keys",
        m,
    )
    h = dict(
        line.split("=", 1)
        for line in text(run, "/usr/share/xfce4/helpers/%s.desktop" % APP).splitlines()
        if "=" in line
    )
    t.eq(
        (
            h.get("Type"),
            h.get("Name"),
            h.get("Icon"),
            h.get("X-XFCE-Category"),
            h.get("X-XFCE-Commands"),
            h.get("X-XFCE-CommandsWithParameter"),
        ),
        (
            "X-XFCE-Helper",
            "NFUA Terminal",
            APP,
            "TerminalEmulator",
            "/usr/bin/%s" % APP,
            '/usr/bin/%s -e "%%s"' % APP,
        ),
        "Xfce preferred TerminalEmulator helper keys",
        h,
    )
    edit_mode = os.stat(run.dest + LIB + "/nfua_terminal/helpers/edit").st_mode & 0o777
    t.eq(edit_mode, 0o755, "helpers/edit has 0755 permissions")
    if runs[1].rc == 0:
        t.ok(
            all(text(run, icon(z), "rb") == text(runs[1], icon(z), "rb") for z in SIZES),
            "two staged builds emit identical icon bytes",
        )
        t.eq(sorted(run.files), sorted(runs[1].files), "two staged builds emit identical file lists")
    t.eq([p for p in staged if "/autostart/" in p], [], "no autostart entry (on-demand app)")
    repo_only = [
        p for p in staged
        if p.startswith(LIB + "/")
        and p[len(LIB) + 1:].split("/")[0]
        in ("shots", "tests", "packaging", "build", "install.py", ".git", "README.md")
    ]
    t.eq(repo_only, [], "no repo-only files staged")

for r in runs:
    r.cleanup()

sys.exit(t.finish())
