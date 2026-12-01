#!/usr/bin/env python3
"""The app icon (M-167): bundled multi-size PNGs in assets/icons/, slot `network.app` resolution,
install.py byte-for-byte copy into hicolor, static-icon follow() no-op on accent changes, and refusals
in automation sessions or outside a test's own throwaway home."""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from nfua_network import wire  # noqa: E402,F401
from nfua_common.testing import require_harness  # noqa: E402
require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

W = os.environ["W"]
assert (os.path.realpath(os.environ["HOME"]) + os.sep).startswith(os.path.realpath(W) + os.sep), "HOME must be the test's own"
os.environ.pop("NFUA_SHELL_ACCENT", None)
os.environ.pop("NFUA_SHELL_THEME_FILE", None)

from PyQt6.QtGui import QColor, QImage  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
from nfua_common import automation, testing, theme  # noqa: E402
from nfua_network import appicon  # noqa: E402
from nfua_network.ui import look  # noqa: E402

from nfua_common.qt import widgets as qw  # noqa: E402
with qw.plain_platform_theme():
    qa = QApplication(sys.argv[:1])
t = Checks("nfua-network appicon")


def appicon_assets():
    paths = appicon.icon_paths()
    t.eq(tuple(sorted(paths)), appicon.SIZES, "all M-167 sizes bundled", sorted(paths))
    for z, p in paths.items():
        with open(p, "rb") as f:
            raw = f.read()
        t.ok(raw[:8] == b"\x89PNG\r\n\x1a\n", "%d px is a PNG" % z)
        img = QImage(p)
        t.ok(not img.isNull() and (img.width(), img.height()) == (z, z),
             "%d px loads at exact %dx%d" % (z, z, z), (img.width(), img.height()))
        t.ok(img.hasAlphaChannel() and img.pixelColor(0, 0).alpha() == 0,
             "%d px has transparent corner" % z)
        pm = appicon.pixmap(z)
        t.ok(not pm.isNull() and (pm.width(), pm.height()) == (z, z),
             "appicon.pixmap(%d) matches size" % z)
        r = look.manifest().resolve("network.app", z)
        t.eq((r.kind, os.path.realpath(r.path), r.tint), ("file", os.path.realpath(p), False),
             "slot network.app resolves %d px to bundled PNG without tint" % z)
    pm2 = appicon.pixmap(24, ratio=2.0)
    t.eq((pm2.width(), pm2.height(), pm2.devicePixelRatio()), (48, 48, 2.0), "24 px @ 2x picks 48 px")
    ic = appicon.icon()
    t.ok(not ic.isNull(), "appicon.icon() is non-null")
    avail = {s.width() for s in ic.availableSizes()}
    t.ok(set(appicon.SIZES) <= avail, "QIcon carries every size", sorted(avail))


def appicon_refusals():
    base = dict(os.environ)
    t.eq(appicon.refused(base), None, "the test's own home inside $W may be written")
    t.ok(appicon.refused(dict(base, HOME="/home/someone")), "a harness with a real home is refused")
    plain = {k: v for k, v in base.items() if not k.startswith("NFUA_") and k != "W"}
    for pfx in automation.prefixes():
        msg = appicon.refused(dict(plain, **{pfx + "TEST": "1"}))
        t.ok(bool(msg) and automation.label() in msg, "automation prefix %s is refused" % pfx, msg)
    t.eq(appicon.refused({"HOME": "/home/someone", "PATH": "/usr/bin"}), None, "the user's own session may")


def appicon_install():
    theme.set_accent("#0078d7")
    env = dict(os.environ, NFUA_COMMON_INSTALL_FENCE=os.environ["HOME"])
    r = subprocess.run([sys.executable, os.path.join(ROOT, "install.py")], env=env, capture_output=True, text=True, timeout=120)
    t.eq(r.returncode, 0, "install.py installs", r.stderr[-400:])
    have = appicon.installed_icons()
    t.eq(sorted(have), list(appicon.SIZES), "every size 16-512 installed", sorted(have))
    src_bytes = appicon.png_files()
    for z in appicon.SIZES:
        with open(have[z], "rb") as f:
            t.ok(f.read() == src_bytes[z], "installed %d px equals bundled asset byte-for-byte" % z)
    seen = []
    stop = appicon.follow(seen.append)
    t.eq(seen[-1].get("changed"), 0, "follow(): static icon reports changed=0", seen[-1])
    theme.set_accent("#8e44ad")
    qa.processEvents()
    for z in appicon.SIZES:
        with open(have[z], "rb") as f:
            t.ok(f.read() == src_bytes[z], "accent change preserves bundled %d px icon" % z)
    st = subprocess.run([sys.executable, os.path.join(ROOT, "install.py"), "--status"], env=env, capture_output=True,
                        text=True, timeout=60)
    t.eq(st.returncode, 0, "install.py --status says installed", st.stdout[-600:])
    stop()
    u = subprocess.run([sys.executable, os.path.join(ROOT, "install.py"), "--undo"], env=env, capture_output=True, text=True,
                       timeout=60)
    t.eq(u.returncode, 0, "install.py --undo", u.stderr[-400:])
    t.ok(not any(os.path.exists(p) for p in have.values()), "--undo removes all installed icons")
    t.eq(appicon.sync().get("why"), "not installed", "sync() after --undo reports not installed", appicon.sync())
    with open(os.path.join(W, "appicon-sync.json"), "w") as f:
        json.dump(seen, f)


def appicon_sheet():
    """Look sheet: all bundled icon sizes on dark and light backgrounds."""
    from PyQt6.QtGui import QPainter
    shots = os.environ.get("NFUA_NETWORK_SHOTS") or os.path.join(W, "shots")
    os.makedirs(shots, exist_ok=True)
    pad = 12
    row_h = 512 + 2 * pad
    width = pad + sum(z + pad for z in appicon.SIZES)
    img = QImage(width, row_h * 2, QImage.Format.Format_ARGB32)
    p = QPainter(img)
    y = 0
    for bg in (appicon.DARK_BG, appicon.LIGHT_BG):
        p.fillRect(0, y, width, row_h, QColor(bg))
        x = pad
        for z in appicon.SIZES:
            p.drawPixmap(x, y + pad + 512 - z, appicon.pixmap(z))
            x += z + pad
        y += row_h
    p.end()
    path = os.path.join(shots, "appicon-sheet.png")
    t.ok(img.save(path), "look sheet saved", path)
    print("look sheet: %s" % path)


for fn in (appicon_assets, appicon_refusals, appicon_install, appicon_sheet):
    t.section(fn)
testing.qt_exit(t)
