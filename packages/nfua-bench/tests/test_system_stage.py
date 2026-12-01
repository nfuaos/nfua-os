#!/usr/bin/env python3
"""Contract K1 staged-install test for nfua-bench (`install.py --system --destdir DIR`)."""
import os
import sys

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
from nfua_bench import wire  # noqa: E402,F401
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-bench"
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
t = Checks("system stage")


def icon(z):
    return "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP)


runs = [stage.run(os.path.join(ROOT, "install.py")) for _ in range(2)]
run = runs[0]
must = [
    "/usr/bin/" + APP,
    "/usr/share/applications/%s.desktop" % APP,
    LIB + "/run.py",
    LIB + "/nfua-bench-core",
    LIB + "/nfua_bench/__init__.py",
    LIB + "/nfua_bench/benchmarks.py",
    LIB + "/nfua_bench/card.py",
    LIB + "/nfua_bench/ui/app.py",
    LIB + "/assets/nfua-bench.svg",
]
must += [LIB + "/assets/icons/nfua-bench-%d.png" % z for z in SIZES]
must += [LIB + "/assets/tiers/tiers.json", LIB + "/assets/parts/parts.json"]
for sz in ("png36", "png64", "png256"):
    for t_png in ("potato-pc.png", "wooden-pc.png", "toaster.png", "office-pc.png", "gaming-pc.png", "esports-pc.png", "supercomputer.png"):
        must.append(LIB + "/assets/tiers/%s/%s" % (sz, t_png))
    for p_png in ("cpu-single.png", "cpu-multi.png", "memory-ram.png", "graphics-3d.png", "primary-storage.png", "desktop-media.png"):
        must.append(LIB + "/assets/parts/%s/%s" % (sz, p_png))
must += [icon(z) for z in SIZES]
stage.check(t, run, arch="amd64", must=must)
staged = set(run.staged)
t.ok(all("primary-storage-d2" not in p for p in staged), "no unused primary-storage-d2 asset staged")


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
        (m.get("Exec"), m.get("Icon"), m.get("StartupWMClass"), m.get("Categories")),
        (APP, APP, APP, "System;Utility;Qt;"),
        "desktop menu entry keys",
        m,
    )
    if runs[1].rc == 0:
        t.ok(
            all(text(run, icon(z), "rb") == text(runs[1], icon(z), "rb") for z in SIZES),
            "two staged builds emit identical icon bytes",
        )
        t.eq(sorted(run.files), sorted(runs[1].files), "two staged builds emit identical file lists")
    t.eq([p for p in staged if "/autostart/" in p], [], "no autostart entry (on-demand app)")
    repo_only = [
        p for p in staged
        if p.startswith(LIB + "/") and p[len(LIB) + 1:].split("/")[0]
        in ("shots", "tests", "packaging", "native", "build", "install.py", ".git", "README.md")
    ]
    t.eq(repo_only, [], "no repo-only files staged")

for r in runs:
    r.cleanup()

sys.exit(t.finish())
