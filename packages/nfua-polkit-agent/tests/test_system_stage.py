#!/usr/bin/env python3
"""Contract K1 staged-install test for nfua-polkit-agent (`install.py --system --destdir DIR`)."""
import os
import sys

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
from nfua_polkit_agent import wire  # noqa: E402,F401
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-polkit-agent"
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 24, 32, 48, 64, 128, 256)
t = Checks("system stage")


def icon(z):
    return "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP)


runs = [stage.run(os.path.join(ROOT, "install.py")) for _ in range(2)]
run = runs[0]
must = [
    "/usr/bin/" + APP,
    LIB + "/run.py",
    LIB + "/nfua_polkit_agent/__init__.py",
    LIB + "/nfua_polkit_agent/agent.py",
    LIB + "/nfua_polkit_agent/classify.py",
    LIB + "/nfua_polkit_agent/helper.py",
    LIB + "/nfua_polkit_agent/ui/app.py",
    LIB + "/nfua_polkit_agent/ui/dialog.py",
    LIB + "/nfua_polkit_agent/ui/kbd.py",
    LIB + "/nfua_polkit_agent/ui/look.py",
    LIB + "/nfua_polkit_agent/ui/shield.py",
    LIB + "/assets/nfua-polkit-agent.svg",
    "/etc/xdg/xdg-nfua/autostart/polkit-mate-authentication-agent-1.desktop",
]
must += [icon(z) for z in SIZES]
stage.check(t, run, arch="all", must=must, autostart=[APP])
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
    auto = dict(
        line.split("=", 1)
        for line in text(run, "/etc/xdg/xdg-nfua/autostart/%s.desktop" % APP).splitlines()
        if "=" in line
    )
    t.eq(
        (auto.get("Exec"), auto.get("Icon"), auto.get("OnlyShowIn"), auto.get("NoDisplay")),
        ("%s --daemon" % APP, APP, "XFCE;", "true"),
        "autostart entry keys match NFUA session contract",
        auto,
    )
    hide = dict(
        line.split("=", 1)
        for line in text(run, "/etc/xdg/xdg-nfua/autostart/polkit-mate-authentication-agent-1.desktop").splitlines()
        if "=" in line
    )
    t.eq(
        (hide.get("Type"), hide.get("Hidden"), hide.get("OnlyShowIn")),
        ("Application", "true", "XFCE;"),
        "mate-polkit autostart override hides fallback agent inside NFUA sessions",
        hide,
    )
    if runs[1].rc == 0:
        t.ok(
            all(text(run, icon(z), "rb") == text(runs[1], icon(z), "rb") for z in SIZES),
            "two staged builds emit identical icon bytes",
        )
        t.eq(sorted(run.files), sorted(runs[1].files), "two staged builds emit identical file lists")
    repo_only = [
        p for p in staged
        if p.startswith(LIB + "/") and p[len(LIB) + 1:].split("/")[0]
        in ("shots", "tests", "packaging", "build", "install.py", ".git", "README.md")
    ]
    t.eq(repo_only, [], "no repo-only files staged")

for r in runs:
    r.cleanup()

sys.exit(t.finish())
