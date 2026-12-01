#!/usr/bin/env python3
"""The Control Panel's item icons (the user's own set, 2026-11-19: Control Panel/png-full, 11 sizes) on a
private screen (run by tests/all.sh): every picture is drawn as its file, pixel for pixel, at the device size
of each view (Large icons 32, Small icons 16, Category view 48, the item list of a category 32: at 2x 64 / 32 /
96 / 64 device px; at 1x, 1.25x and 1.5x the 16 / 20 / 24 / 32 / 40 / 48 px files), never resampled.
The slots (assets/slots.json) name the user's source folder and pass the library's check.
"""
import json
import os
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import fixtures  # noqa: E402
fixtures.seed(W)
fixtures.seed_control(W)
from PyQt6.QtCore import QPoint, QSize, Qt  # noqa: E402
from PyQt6.QtGui import QImage, QPainter, QRegion  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel, QWidget  # noqa: E402
import controlpanel  # noqa: E402
import wire  # noqa: E402,F401
from nfua_common import assets  # noqa: E402

fails, checks = 0, 0
OURS = ("backup", "datetime", "defaults", "devmgr", "ease", "explorer", "firewall", "fonts", "indexing", "keyboard", "mouse",
        "network", "power", "programs", "region", "sound", "system", "taskbar", "tools", "tray", "users",
        "uninstall", "netconn", "welcome")          # the last three: the user's own pictures since 2026-11-20 14:28
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256)
CATS = {"cat-appearance": "cat-appearance", "cat-clock": "cat-clock-region", "cat-ease": "cat-ease-of-access",
        "cat-hardware": "cat-hardware-sound", "cat-network": "cat-network-internet", "cat-programs": "cat-programs",
        "cat-system": "cat-system-security"}
# the user's picks that replace a Categories picture: (folder under Control Panel, file name)
CAT_PICKS = {"cat-network": ("Network Pill Variants", "net-pill-01-carbon-globe-cables")}      # 2026-11-20 13:3x


def cat_source(n, z, cp):
    folder, name = CAT_PICKS.get(n, ("Categories", CATS[n]))
    return os.path.join(cp, folder, "png-full", "%s_%d.png" % (name, z))
ICONS = os.path.join(ROOT, "assets", "cpicons")      # the user's set: NFUA art (CC0) under assets/


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def norm(img):
    return img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


def same(a, b):
    a, b = norm(a), norm(b)
    return a.size() == b.size() and a.constBits().asstring(a.sizeInBytes()) == b.constBits().asstring(b.sizeInBytes())


def file_img(name, size):
    return QImage(os.path.join(ICONS, "%s-%d.png" % (name, size)))


def drawn(pm, size):
    """What painting PM at its place gives, in device pixels, on a transparent page."""
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    img.setDevicePixelRatio(pm.devicePixelRatio())
    p = QPainter(img)
    p.drawPixmap(QPoint(0, 0), pm)
    p.end()
    return img


# ---------------------------------------------------------------- the items' own pictures (user 2026-11-20 15:5x)
import cpitems  # noqa: E402
icon_of = {it[0]: it[2] for it in cpitems.ITEMS} if hasattr(cpitems, "ITEMS") else {}
check("Uninstall a program, Network Connections and Getting Started use their own pictures",
      icon_of.get("programs") == "uninstall" and icon_of.get("netconn") == "netconn" and icon_of.get("welcome") == "welcome",
      str({k: icon_of.get(k) for k in ("programs", "netconn", "welcome")}))
# ---------------------------------------------------------------- files and slots
check("every one of the %d icons in all 11 sizes, each exactly its size" % len(OURS), all(
    file_img(n, z).width() == z and file_img(n, z).height() == z for n in OURS for z in SIZES))
import pwd  # noqa: E402
src = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "Desktop", "NFUA concepts", "Control Panel", "png-full")   # read only, when present
if os.path.isdir(src):
    m = {"defaults": "cp-default-programs", "devmgr": "cp-device-manager", "ease": "cp-ease-of-access",
         "explorer": "cp-explorer-options", "network": "cp-network-sharing", "tools": "cp-system-tools",
         "tray": "cp-tray-icons", "users": "cp-user-accounts", "uninstall": "cp-uninstall-program",
         "netconn": "cp-network-connections", "welcome": "cp-getting-started"}
    diff = [(n, z) for n in OURS for z in SIZES
            if open(os.path.join(ICONS, "%s-%d.png" % (n, z)), "rb").read() !=
            open(os.path.join(src, "%s_%d.png" % (m.get(n, "cp-" + n), z)), "rb").read()]
    check("each file is the user's picture byte for byte (copied as is)", diff == [], str(diff[:5]))
man = assets.load(os.path.join(ROOT, "assets", "slots.json"))
rep = assets.check(os.path.join(ROOT, "assets", "slots.json"))
check("slots.json: one item slot settings.cp.* per picture, ours, no tint, the user's source, no problems",
      rep["problems"] == [] and len([s for s in json.load(open(os.path.join(ROOT, "assets", "slots.json")))["slots"]
                                     if s["id"].startswith("settings.cp.") and s["id"][12:] in OURS]) == len(OURS)
      and all(s["source"].startswith("Control Panel/png-full/cp-") and s["tint"] is False and s["origin"] == "ours"
              for s in json.load(open(os.path.join(ROOT, "assets", "slots.json")))["slots"]
              if s["id"].startswith("settings.cp.") and s["id"][12:] in OURS),
      str(rep["problems"]))
check("the Category view's 7 pictures: the user's Categories set, all 11 sizes, each exactly its size", all(
    file_img(n, z).width() == z for n in CATS for z in SIZES))
if os.path.isdir(src):
    cdiff = [(n, z) for n in CATS for z in SIZES
             if open(os.path.join(ICONS, "%s-%d.png" % (n, z)), "rb").read() !=
             open(cat_source(n, z, os.path.dirname(src)), "rb").read()]
    check("... each the user's file byte for byte (Network and Internet: net-pill-01-carbon-globe-cables)", cdiff == [],
          str(cdiff[:5]))
check("no old extracted picture is left (the cpicons/ folder is gone)", not os.path.exists(os.path.join(ROOT, "cpicons")))
check("the Control Panel's own icon: the user's cp-control-panel in all 11 sizes", all(file_img("control", z).width() == z for z in SIZES))
if os.path.isdir(src):
    check("... each the user's file byte for byte", all(open(os.path.join(ICONS, "control-%d.png" % z), "rb").read() ==
          open(os.path.join(src, "cp-control-panel_%d.png" % z), "rb").read() for z in SIZES))
slots = {x["id"]: x for x in json.load(open(os.path.join(ROOT, "assets", "slots.json")))["slots"]}
check("slots: 7 category slots from the Categories set and the Control Panel icon from cp-control-panel, all ours; no microsoft slot left",
      all(slots["settings.cp." + n]["source"] == ("Control Panel/%s/%s" % CAT_PICKS[n] if n in CAT_PICKS else
                                                  "Control Panel/Categories/png-full/" + CATS[n])
          and slots["settings.cp." + n]["origin"] == "ours" for n in CATS) and slots["settings.cp.control"]["origin"] == "ours"
      and slots["settings.cp.control"]["source"] == "Control Panel/png-full/cp-control-panel"
      and not [s for s in slots.values() if s["origin"] != "ours"])
check("the old Windows pictures of these names are gone (only the 11 new sizes)", all(
    sorted(int(f.rsplit("-", 1)[1][:-4]) for f in os.listdir(ICONS) if f.startswith(n + "-") and f.endswith(".png")) == list(SIZES)
    for n in OURS))

app = controlpanel.make_app()

# ---------------------------------------------------------------- every scale: the exact file, never scaled
for dpr in (1.0, 1.25, 1.5, 2.0):
    bad = []
    for n in OURS:
        for px in (16, 32, 48):
            want = int(round(px * dpr))
            if want not in SIZES:
                continue
            pm = controlpanel.icon_pixmap(n, px, dpr)
            if not same(drawn(pm, want), file_img(n, want)):
                bad.append((n, px))
    check("%.2gx: icons at 16 / 32 / 48 logical px are drawn as the %s px files" % (
        dpr, "/".join(str(int(round(px * dpr))) for px in (16, 32, 48) if int(round(px * dpr)) in SIZES)), bad == [], str(bad[:5]))

# ---------------------------------------------------------------- the real window at this screen's scale
dpr_screen = app.primaryScreen().devicePixelRatio()
win = controlpanel.ControlPanel("all", app._follow)
win.resize(926, 700)
win.show()
QTest.qWaitForWindowExposed(win)
for _ in range(10):
    QTest.qWait(30)


def cells_ok(px):
    bad, n = [], 0
    for c in win.grid.cells:
        icon = c.entry.get("icon") if hasattr(c, "entry") else None
        if icon not in OURS:
            continue
        n += 1
        d = c.devicePixelRatioF()
        want = int(round(px * d))
        img = QImage(int(round(c.width() * d)), int(round(c.height() * d)), QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        img.setDevicePixelRatio(d)
        c.render(img, QPoint(0, 0), QRegion(), QWidget.RenderFlag.DrawChildren)     # no background: the icon alone
        x, y = int(round(4 * d)), int(round(((c.height() - px) // 2) * d))
        if not same(img.copy(x, y, want, want), file_img(icon, want)):
            bad.append(icon)
    return n, bad


win.set_view("large")
win.navigate("all")
QTest.qWait(100)
n, bad = cells_ok(32)
check("Large icons: every item drawn as its %d px file, pixel for pixel" % int(round(32 * dpr_screen)), n >= 15 and bad == [],
      "%d %s" % (n, bad))
win.set_view("small")
win.navigate("all")
QTest.qWait(100)
n, bad = cells_ok(16)
check("Small icons: every item drawn as its %d px file" % int(round(16 * dpr_screen)), n >= 15 and bad == [], "%d %s" % (n, bad))


def label_icons(size):
    out = []
    for lab in win.findChildren(QLabel):
        pm = lab.pixmap()
        if pm is None or pm.isNull() or int(round(pm.width())) != int(round(size * dpr_screen)):
            continue
        out.append(pm.toImage())
    return out


win.set_view("category")
win.navigate("home")
QTest.qWait(100)
users48 = file_img("users", int(round(48 * dpr_screen)))
sys48 = file_img("cat-system", int(round(48 * dpr_screen)))
check("Category view: the User Accounts picture at 48 is its %d px file" % int(round(48 * dpr_screen)),
      any(same(i, users48) for i in label_icons(48)))
check("Category view: System and Security is the user's cat-system-security at its %d px file" % int(round(48 * dpr_screen)),
      any(same(i, sys48) for i in label_icons(48)))
win.navigate("cat:system")
QTest.qWait(100)
imgs = label_icons(32)
check("a category's item list at 32: System drawn as its %d px file" % int(round(32 * dpr_screen)),
      any(same(i, file_img("system", int(round(32 * dpr_screen)))) for i in imgs) and len(imgs) >= 2, str(len(imgs)))
crumb = [l for l in win.findChildren(QLabel) if l.pixmap() is not None and not l.pixmap().isNull()
         and l.pixmap().width() == int(round(16 * dpr_screen))]
check("the address bar's Control Panel icon is the user's %d px file" % int(round(16 * dpr_screen)),
      any(same(l.pixmap().toImage(), file_img("control", int(round(16 * dpr_screen)))) for l in crumb))
check("the window icon carries the user's picture", same(win.windowIcon().pixmap(QSize(48, 48), 1.0).toImage(), file_img("control", 48)))
win.close()
print("cpicons: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
sys.stdout.flush()
sys.stderr.flush()
os._exit(1 if fails else 0)      # as the apps leave (nfua_common.qt.leave): PyQt's teardown at exit crashed once (run 20261120-105203)
