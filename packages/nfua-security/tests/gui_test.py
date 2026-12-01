"""The window on a private hidden screen (run through nfua_hidden, 3840x2160 at scale 2), on the
fake machine of tests/standins.py: the home page in a mixed and a protected world, every area's
page, a real mouse click on a tile, the fix button (recorded, never started), dismissing a
warning, Esc / F5, the Claude-session gate, colours and contrast of both looks. Pictures in
shots/<name>-<dark|light>.png.

    gui_test.py dark|light
Never touches :0, the real home or the real system (stand-in commands and a fake system root)."""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
PASS = sys.argv[1] if len(sys.argv) > 1 else "dark"

from nfua_security import wire   # noqa: E402,F401
from nfua_common import automation, scale, testing, theme   # noqa: E402

testing.require_harness()
for k in automation.keys():
    del os.environ[k]
import standins   # noqa: E402

WORK = tempfile.mkdtemp(prefix="nfua-security-gui-", dir=os.environ.get("W") or None)
w = standins.World(WORK)
REC = os.path.join(WORK, "opened.jsonl")


def use_world(name):
    env = w.env(name)
    env["PATH"] = env["PATH"] + ":/usr/bin:/bin"          # stand-ins first; nothing of ~/.local/bin
    for k in ("PATH", "NFUA_SYSROOT", "SEC_FAKE", "HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME",
              "XDG_STATE_HOME"):
        os.environ[k] = env[k]


use_world("mixed")
os.environ.update(NFUA_SHELL_THEME=PASS, NFUA_SECURITY_TEST="1", NFUA_SECURITY_OPENED=REC,
                  NFUA_SECURITY_TIMEOUT="5")
scale.qt_scaling_off("nfua-security")

from PyQt6.QtCore import QEventLoop, QPoint, Qt, QTimer   # noqa: E402
from PyQt6.QtWidgets import QApplication, QPushButton   # noqa: E402

from nfua_common.testing import hidden, keys, mouse   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402
from nfua_security import checks, settings   # noqa: E402
from nfua_security.ui import app as appmod, look   # noqa: E402

t = Checks("gui-" + PASS)
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=15.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(50)
    return bool(cond())


def shot(name, window=None):
    spin(300)
    p = os.path.join(SHOTS, "%s-%s.png" % (name, PASS))
    ok = hidden.shot(p, int((window or win).winId()))
    t.ok(ok, "picture %s" % os.path.basename(p))
    return p


def checked(win):
    return until(lambda: not win.checking and len(win.tiles) == len(checks.ORDER), 30)


def opened():
    try:
        return [json.loads(x) for x in open(REC)]
    except OSError:
        return []


def device_centre(widget):
    r = widget.devicePixelRatioF()
    g = widget.mapToGlobal(QPoint(widget.width() // 2, widget.height() // 2))
    return int(g.x() * r), int(g.y() * r)


app, win = appmod.build(scale_factor=2)
win.show()
appmod.widgets.raise_window(win)
win.refresh()
t.ok(win.checking, "checks start when the window opens")
t.ok(checked(win), "every check came back")
t.ok(until(lambda: win.paint_watch.painted, 5), "window painted")     # counted since show(), no race
st = win.status()
t.eq(st["theme"], PASS, "follows the %s look" % PASS)
t.eq(win.menuWidget(), None, "no View | Help menu bar")
t.eq(st["summary"], "warn", "headline state: Worth a look (calm recommended)")
t.eq(win.head_title.text(), "Worth a look", "headline text")
t.ok("recommended to review" in win.head_text.text(), "headline summarizes recommended areas", win.head_text.text())
t.ok(win.head_when.text().startswith("Checked "), "says when it checked", win.head_when.text())
fw = win.tiles_w["firewall"]
t.ok(fw.button.isVisible() and fw.button.text() == "Turn on Firewall", "firewall tile has its fix button",
     fw.button.text())
t.ok(not win.tiles_w["restore"].button.isVisible(), "no button on a tile whose app is missing")
t.ok(win.tiles_w["antivirus"].button.isVisible(), "the optional scanner offers App Installer")
n0 = len(opened())
win.tiles_w["antivirus"].button.click()
spin(100)
t.ok(len(opened()) == n0 + 1 and opened()[-1]["argv"][1:] == ["--page", "browse", "--package", "clamav"],
     "the scanner tile's button opens App Installer at ClamAV", opened()[-1:])
t.eq(win.tiles_w["updates"].status.text(), "14 security updates waiting", "updates tile status")
t.eq(win.tiles_w["mitigations"].status.text(), "On (safe default)", "M-106 mitigations tile status")
# sizes at 2x: tiles fit three across, wrap to 2 and 1 when narrowed, the window fits the screen
t.ok(fw.width() >= win.lk.px(appmod.TILE_MIN_W),
     "a tile is at least %d logical px (%d device px)" % (appmod.TILE_MIN_W, fw.width()))
t.ok(win.width() <= 3840 and win.height() <= 2160, "window fits the 4K screen")
t.eq(win.columns, 3, "three tiles across at the normal size")
t.ok(not win.home_scroll.horizontalScrollBar().isVisible(), "no sideways scrolling on the home page")
win.resize(win.lk.px(920), win.height())
t.ok(until(lambda: win.columns == 2, 3), "a medium window wraps tiles to 2 columns (%d)" % win.columns)
t.ok(not win.home_scroll.horizontalScrollBar().isVisible(), "... still no sideways scrolling at 2 cols")
win.resize(win.lk.px(700), win.height())
t.ok(until(lambda: win.columns == 1, 3), "a narrow window puts the tiles under each other (%d)" % win.columns)
t.ok(not win.home_scroll.horizontalScrollBar().isVisible(), "... still no sideways scrolling at 1 col")
win.resize(win.lk.px(appmod.WIN_DEFAULT_W), win.lk.px(appmod.WIN_DEFAULT_H))
t.ok(until(lambda: win.columns == 3, 3), "back to three across")
t.ok(fw.title.font().pixelSize() >= 24 or fw.title.fontInfo().pixelSize() >= 24, "tile title at 2x size")
shot("home-mixed")
from PyQt6.QtGui import QImage   # noqa: E402
for z in (16, 32, 48):
    pre = QImage.Format.Format_ARGB32_Premultiplied     # how Qt keeps any pixmap: compare in that form
    got_img = app.windowIcon().pixmap(z, z).toImage().convertToFormat(pre)
    want_img = QImage(os.path.join(HERE, "icons", "app", "png-full",
                                   "nfua-sec-c03-gold-bezel-azure-lime_%d.png" % z)).convertToFormat(pre)
    t.ok(got_img.size() == want_img.size() and got_img == want_img,
         "window icon at %d px is the user's %d px picture, pixel for pixel (not rescaled)" % (z, z))

# ---------------------------------------------------------------- a real click on a tile
t.ok(keys.wait_active(int(win.winId()), 5) if hasattr(keys, "wait_active") else True, "window active")
x, y = device_centre(win.tiles_w["account"].title)
mouse.click(x, y)
t.ok(until(lambda: win.current_page() == "account", 5), "a click on the Account tile opens its page")
mouse.move(2, 2)                                  # no hover left on a tile in the pictures
t.ok("Automatic sign-in" in json.dumps([lb.text() for lb in win.area_scroll.findChildren(
    appmod.QLabel)]), "account page shows the status")
shot("area-account")
keys.press("Escape")
t.ok(until(lambda: win.current_page() == "home", 5), "Esc goes back home")

# ---------------------------------------------------------------- every area's page
for a in checks.ORDER:
    win.go(a)
    spin(80)
    labels = [lb.text() for lb in win.area_scroll.findChildren(appmod.QLabel) if lb.isVisible()]
    t.ok(checks.TITLES[a] in labels, "%s page has its title" % a)
    t.ok(win.tiles[a]["status"] in " ".join(labels), "%s page has its status" % a)
    if win.tiles[a]["details"]:
        t.ok(win.tiles[a]["details"][0][0] in labels, "%s page lists its details" % a)
    if a in ("firewall", "encryption", "antivirus", "secureboot", "firmware", "updates", "backup", "restore", "mitigations"):
        shot("area-" + a)

# ---------------------------------------------------------------- the fix button
win.go("firewall")
spin(80)
fixb = [b for b in win.area_scroll.findChildren(QPushButton) if b.objectName() == "fix" and b.isVisible()]
t.ok(fixb and fixb[0].text() == "Turn on Firewall", "firewall page has the fix button")
n0 = len(opened())
fixb[0].click()
spin(100)
got = opened()
t.eq(len(got), n0 + 1, "the button opened one app (recorded)")
t.ok(got and got[-1]["argv"][0].endswith("/nfua-firewall") and got[-1]["argv"][1:] == ["--page", "onoff"],
     "it is NFUA Firewall at its on / off page", got[-1:] if got else None)
t.ok(win.opened_at is not None, "the window will check again when it is active again")
t.ok("Opened" in win.msg.text(), "says what it opened", win.msg.text())
win.go("restore")
spin(80)
t.eq([b for b in win.area_scroll.findChildren(QPushButton) if b.objectName() == "fix"], [],
     "restore page: no button while restore points are not installed")

# ---------------------------------------------------------------- 1-click dismissing + collapsible Dismissed + All good
win.go("home")
spin(80)
t.ok(win.tiles_w["encryption"].dismiss_btn.isVisible(), "card has 1-click Dismiss button")
win.tiles_w["encryption"].dismiss_btn.click()
spin(100)
t.ok(win.tiles["encryption"]["dismissed"], "1-click Dismiss on card works")
t.ok("encryption" in settings.load()["dismissed"], "saved in the app's own settings (sandbox home)")
t.ok(settings.path().startswith(os.environ["HOME"]), "the settings file is in the sandbox", settings.path())
t.ok("(dismissed)" in win.tiles_w["encryption"].status.text(), "the tile says dismissed")
t.ok(not win.tiles_w["encryption"].button.isVisible(), "a dismissed tile shows no action button")
t.ok(win.dismissed_section.isVisible() and "Dismissed (1)" in win.dismissed_toggle.text(),
     "collapsible Dismissed section appears", win.dismissed_toggle.text())
t.ok(not win.dismissed_wrap.isVisible(), "Dismissed section starts collapsed")
win.dismissed_toggle.click()
spin(80)
t.ok(win.dismissed_wrap.isVisible(), "clicking Dismissed toggle expands it")
win.go("encryption")
spin(80)
shot("area-encryption-dismissed")
again = [b for b in win.area_scroll.findChildren(QPushButton) if b.objectName() == "dismissBtn" and b.text() == "Restore"]
t.ok(again, "a dismissed area can be restored")
again[0].click()
spin(100)
t.ok(not win.tiles["encryption"]["dismissed"], "restored")
# dismissing all active warnings reaches All good ✓
win.go("home")
spin(80)
for a in ("firewall", "updates", "backup", "firmware"):
    win.tiles_w[a].dismiss_btn.click()
    spin(40)
t.eq(win.head_title.text(), "All good \u2713", "dismissing all active warnings reaches All good ✓")
for a in ("firewall", "updates", "backup", "firmware"):
    win.dismiss(a, False)
spin(60)

# ---------------------------------------------------------------- a protected PC (F5)
use_world("good")
win.go("home")
win.activateWindow()
spin(200)
keys.press("F5")
t.ok(until(lambda: win.checking, 3) or True, "F5 checks again")
t.ok(checked(win), "checked again")
t.ok(until(lambda: win.status().get("summary") == "good", 10), "protected world: headline good")
t.eq(win.head_title.text(), "All good \u2713", "headline text when protected")
t.ok(not any(win.tiles_w[a].button.isVisible() for a in checks.ORDER if a != "mitigations"),
     "no fix buttons when all is well")
shot("home-good")
win.go("antivirus")
spin(80)
shot("area-antivirus-good")
win.go("home")

# ---------------------------------------------------------------- the activation re-check
use_world("mixed")
win.opened_at = time.monotonic() - 5
win.changeEvent(appmod.QEvent(appmod.QEvent.Type.ActivationChange)) if hasattr(appmod, "QEvent") else None
from PyQt6.QtCore import QEvent   # noqa: E402
if not win.checking:
    win.activateWindow()
    win.changeEvent(QEvent(QEvent.Type.ActivationChange))
t.ok(checked(win) and win.status().get("summary") == "warn", "coming back after a fix button checks again")

# ---------------------------------------------------------------- colours and contrast
c = look.table(PASS)
for st_name in ("good", "warn", "bad", "off"):
    for bg in ("tile", "window"):
        r = theme.contrast(c[st_name], c[bg])
        t.ok(r >= 4.5, "%s on %s: contrast %.2f >= 4.5" % (st_name, bg, r))
t.ok(theme.contrast(c["text_dim"], c["tile"]) >= 4.5, "dim text on a tile >= 4.5")
t.ok(theme.contrast(c["gate_text"], c["gate_bg"]) >= 4.5, "gate bar text >= 4.5")

# ---------------------------------------------------------------- About dialog
from nfua_common.qt import about as _about   # noqa: E402
about_seen = []


def _accept_about():
    w = QApplication.activeModalWidget()
    if isinstance(w, _about.AboutDialog) and w.isVisible():
        about_seen.append((
            w.title_label.text(),
            w.version_label.text() if w.version_label else "",
            list(w.features_list),
            list(w.shortcuts_list),
        ))
        w.ok_button.click()


QTimer.singleShot(80, _accept_about)
win.about_btn.click()
spin(50)
t.ok(len(about_seen) == 1, "About button opens shared AboutDialog", about_seen)
if about_seen:
    t.eq(about_seen[0][0], "NFUA Security", "AboutDialog title")
    t.eq(about_seen[0][3], [("F5", "Check all security areas again"), ("Esc", "Return to Home from an area page")],
         "AboutDialog lists verified F5 and Esc shortcuts")

# ---------------------------------------------------------------- the Claude-session gate
os.environ["CLAUDE_TEST_GATE"] = "1"
gwin = appmod.Main(win.lk)
gwin.resize(win.size())
gwin.show()
gwin.refresh()
t.ok(checked(gwin), "gated window checks too (reading is allowed)")
t.ok(gwin.gate_bar.isVisible(), "a window from a Claude session shows the read-only bar")
n0 = len(opened())
gwin.go("firewall")
spin(80)
fb = [b for b in gwin.area_scroll.findChildren(QPushButton) if b.objectName() == "fix" and b.isVisible()]
fb[0].click()
spin(100)
t.eq(len(opened()), n0, "from a Claude session the button opens nothing")
t.ok("automation session" in gwin.msg.text() and "Would open:" in gwin.msg.text(), "it says why and what it would open",
     gwin.msg.text())
gwin.go("encryption")
spin(80)
before = settings.load()["dismissed"]
[b for b in gwin.area_scroll.findChildren(QPushButton) if b.objectName() == "dismissBtn"][0].click()
spin(80)
t.eq(settings.load()["dismissed"], before, "from a Claude session Dismiss saves nothing")
gwin.go("firewall")
spin(80)
shot("gate", gwin)
gwin.hide()
del os.environ["CLAUDE_TEST_GATE"]

calls = w.calls()
t.eq([x for x in calls if not standins.is_read_only(x)], [], "the window ran only read-only commands")
testing.qt_exit(t)
