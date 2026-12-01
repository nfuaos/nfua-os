"""Wave B2: fonts by role, '&' in menu entries, the tray menu after a live Dark <-> Light switch.

* X2: the panel's, the toasts' and the menus' font is the shell's "ui" role (nfua_common.fonts),
  never a fixed family name: a private roles file picks another family and everything follows;
* X3: an app name, a link or a tile title with '&' shows its '&' in the gear menu, the card's and
  the toast's right-click menus, the "+ Add" menu and the tray's "Turned-off apps" (Qt took it as
  an access key and hid it);
* X4: the tray menu, built once, takes the current mode's colours when it opens and at a live
  switch (it kept the first mode's style).
    python3 tests/test_b2.py"""
import json
import os
import sys

import common
from common import check
from nfua_common import testing

FAMILY = "DejaVu Sans"                       # any installed family that is not the default role
ROLES = os.path.join(common.TMP, "font-roles.json")
json.dump({"ui": FAMILY}, open(ROLES, "w"))
os.environ["NFUA_SHELL_FONT_ROLES_FILE"] = ROLES

from PyQt6.QtCore import QPoint   # noqa: E402
from PyQt6.QtWidgets import QApplication, QMenu   # noqa: E402

app = QApplication(sys.argv[:1])
from nfua_common import fonts   # noqa: E402
import crisp   # noqa: E402
import look   # noqa: E402

installed = fonts.installed(FAMILY)
check(fonts.family("ui") == FAMILY or not installed, "the private roles file picks the ui family", fonts.family("ui"))
cfam = getattr(crisp, "family", lambda: None)()
check(cfam == fonts.family("ui"), "crisp's family is the ui role", cfam)
check(crisp.font(13).family() == fonts.family("ui"), "panel / toast fonts use it", crisp.font(13).family())
check(crisp.font(12, bold=True).bold(), "bold still bold")
check('font-family:"%s"' % fonts.family("ui") in look.menu_style("dark"), "the menu style names the ui family")
src = "".join(open(os.path.join(common.ROOT, n)).read() for n in ("crisp.py", "look.py", "actioncenter.py",
                                                                    "panel.py", "toasts.py", "xfce/make_icons.py"))
FIXED = "".join(("A", "rial"))              # the old fixed family, spelled so this file is clean too
check(FIXED not in src, "no fixed font family name in the code")

import actioncenter   # noqa: E402
import panel as P   # noqa: E402

d = actioncenter.Daemon(app)
p = d.panel


def texts(m):
    out = []
    for a in m.actions():
        if a.menu():
            out += texts(a.menu())
        elif not a.isSeparator():
            out.append(a.text())
    return out


def shown(t):
    """What Qt draws for a menu entry: '&&' -> '&', a lone '&' marks an access key and is hidden."""
    return t.replace("&&", "\0").replace("&", "").replace("\0", "&")


# ---- X3: the card / group menu items ----
m = QMenu()
p._app_items(m, "tj", "Tom & Jerry")
got = [shown(t) for t in texts(m)]
check(got == ["Clear all from Tom & Jerry", "Deliver quietly from Tom & Jerry",
              "Turn off all notifications for Tom & Jerry"], "card menu keeps the app's '&'", got)

# the card menu with a link: capture the built menu instead of running it
captured = []
p._run_menu = lambda menu, gpos: captured.append(texts(menu))
d.on_notify(common.notif(900, app="R & D", summary="Build done", body="see https://example.org/a?x=1&y=2"))
d.toggle()
p.relayout()
QApplication.processEvents()
row = next((r for r in p.rows if r.kind == "card" and r.entry["summary"] == "Build done"), None)
check(row is not None, "the card with a link is listed")
if row is not None:
    p._context(("card", row.entry["uid"]), QPoint(0, 0))
    menu = [shown(t) for t in (captured[-1] if captured else [])]
    check("Open example.org/a?x=1&y=2" in menu, "a link with '&' shows it in the card menu", menu)
    check("Turn off all notifications for R & D" in menu, "and the app's name with '&'", menu)
if p.isVisible():
    d.toggle()

# ---- the "+ Add" menu ----
hid = p.hidden_tiles()
if hid:
    old = hid[0].title
    hid[0].title = "Tom & Jerry"
    p._context_add = None
    p._run_menu = lambda menu, gpos: captured.append(texts(menu))
    p._add_tile_menu()
    check("Tom & Jerry" in [shown(t) for t in captured[-1]], "a tile title with '&' in the + Add menu", captured[-1])
    hid[0].title = old

# ---- the gear menu and the tray's Turned-off apps ----
d.settings["muted"] = [["tj", "Tom & Jerry"]]
d.settings["quiet"] = [["rd", "R & D"]]
real_exec = QMenu.exec
seen = []
QMenu.exec = lambda self, *a, **k: seen.append(texts(self))
try:
    d.manage_menu(QPoint(0, 0))
finally:
    QMenu.exec = real_exec
gear = [shown(t) for t in (seen[-1] if seen else [])]
check("Turn on Tom & Jerry" in gear, "gear menu: Turned-off apps keeps the '&'", gear)
check("Show toasts from R & D again" in gear, "gear menu: Quiet apps keeps the '&'", gear)

# ---- the toast's right-click menu ----
from PyQt6.QtCore import QEvent, QPointF, Qt   # noqa: E402
from PyQt6.QtGui import QMouseEvent   # noqa: E402
d.settings["muted"], d.settings["quiet"] = [], []
d.on_notify(common.notif(901, app="Tom & Jerry", summary="Toast with a name"))
QApplication.processEvents()
shown_toasts = [t for t in getattr(d.toasts, "shown", []) if t.entry and t.entry.get("summary") == "Toast with a name"]
check(shown_toasts, "the toast shows")
if shown_toasts:
    seen.clear()
    QMenu.exec = lambda self, *a, **k: seen.append(texts(self))
    try:
        ev = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(5, 5), QPointF(5, 5), Qt.MouseButton.RightButton,
                         Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier)
        shown_toasts[0].mousePressEvent(ev)
    finally:
        QMenu.exec = real_exec
    tmenu = [shown(t) for t in (seen[-1] if seen else [])]
    check("Deliver quietly from Tom & Jerry" in tmenu and "Turn off all notifications for Tom & Jerry" in tmenu,
          "the toast's menu keeps the app's '&'", tmenu)

# ---- X4 + X3: the tray menu ----
d.settings["muted"] = [["tj", "Tom & Jerry"]]
d.settings["tray_icon"] = True
os.environ.pop("NFUA_AC_NO_TRAY", None)
try:
    d.make_tray()
except Exception as e:                       # no tray host on the private bus: build the menu only
    check(d._tray_menu is not None, "tray menu built without a tray host", e)
tm = d._tray_menu
if tm is not None:
    d._fill_muted_menu()
    check("Turn on Tom & Jerry" in [shown(t) for t in texts(d._muted_menu)], "tray: Turned-off apps keeps the '&'",
          texts(d._muted_menu))
    check("background:#2b2b2b" in tm.styleSheet(), "tray menu dark at first")
    d.restyle({}, "light")
    check("background:#f2f2f2" in tm.styleSheet() and "background:#f2f2f2" in d._muted_menu.styleSheet(),
          "a live switch to Light restyles the tray menu", tm.styleSheet()[:80])
    look.apply("dark")
    P.MENU_STYLE = look.menu_style("dark")
    tm.aboutToShow.emit()
    check("background:#2b2b2b" in tm.styleSheet(), "opening it takes the current mode's style")
    d.restyle({}, "dark")
else:
    check(False, "the tray menu was not built")

# ---- M-80(a): deduplicate network tile when wifi is shown and active is wireless
import tiles as T  # noqa: E402
wifi_tile = d.all_tiles["wifi"]
orig_wifi_present = wifi_tile.present
orig_tiles = list(p.tiles)
try:
    wifi_tile.present = lambda: True
    p.tiles = [d.all_tiles["settings"], d.all_tiles["network"], wifi_tile, d.all_tiles["airplane"]]
    p.tile_states["network"] = {"icon": "net:wifi-4", "label": "HomeNet", "on": True, "available": True}
    check("network" not in [t.id for t in p.shown_tiles()] and "wifi" in [t.id for t in p.shown_tiles()],
          "M-80(a): network hidden when wifi shown and connection is wireless", [t.id for t in p.shown_tiles()])
    p.tile_states["network"] = {"icon": "net:wired", "label": "Ethernet", "on": True, "available": True}
    check("network" in [t.id for t in p.shown_tiles()] and "wifi" in [t.id for t in p.shown_tiles()],
          "M-80(a): network shown when connection is wired", [t.id for t in p.shown_tiles()])
    p.edit_tiles = True
    p.tile_states["network"] = {"icon": "net:wifi-4", "label": "HomeNet", "on": True, "available": True}
    check("network" in [t.id for t in p.shown_tiles()], "M-80(a): network still shown while editing tiles")
finally:
    p.edit_tiles = False
    wifi_tile.present = orig_wifi_present
    p.tiles = orig_tiles

# ---- M-80(b): Airplane mode wraps to 2 lines without truncation
tw = (P.WIDTH - 2 * P.TILE_SIDE - (P.TILE_COLS - 1) * P.TILE_GAP) // P.TILE_COLS
lines = crisp.wrap("Airplane mode", P.F_TILE, p.dpr(), tw - 12, 2)
check(lines == ["Airplane", "mode"] and not any("\u2026" in ln for ln in lines),
      "M-80(b): Airplane mode wraps cleanly without ellipsis", lines)

# ---- M-81: Toast long action buttons wrap onto >=2 rows without clipping or ellipsizing
import toasts as TO  # noqa: E402
tbox = TO.Toast((lambda _e: None, lambda _e: None))
tbox.set_entry({
    "uid": 999, "app": "Devices", "summary": "USB Drive", "body": "Choose action", "urgency": 1,
    "actions": [("open", "Open folder to view files"), ("always", "Always open the folder"), ("none", "Take no action")],
}, 5000, False)
rects = tbox._btn_rects()
btns = tbox.layout_[3]
check(len(rects) == 3 and len({r.y() for r in rects}) >= 2,
      "M-81: long toast buttons wrap onto >=2 rows", [r.getRect() for r in rects])
check(all(0 <= r.x() and r.right() < TO.WIDTH and r.bottom() < tbox.height() and
          crisp.width(lbl, TO.F_BODY, tbox.dpr()) <= r.width() - 12
          for (_k, lbl), r in zip(btns, rects)),
      "M-81: every wrapped button fits without clipping or ellipsizing",
      [(lbl, crisp.width(lbl, TO.F_BODY, tbox.dpr()), r.width()) for (_k, lbl), r in zip(btns, rects)])
tbox.close()

# ---- AUD-30: _launch_desktop prefers Gio.DesktopAppInfo and falls back to gtk-launch
from gi.repository import Gio  # noqa: E402
orig_stub = T.STUB
orig_spawn = T.spawn
orig_new = Gio.DesktopAppInfo.new
spawned = []
launched_ctx = []
try:
    T.STUB = ""
    T.spawn = lambda argv: spawned.append(argv) or True

    class _FakeInfo:
        def launch(self, files, ctx):
            launched_ctx.append((files, ctx))
            return True

    Gio.DesktopAppInfo.new = classmethod(lambda cls, did: _FakeInfo())
    check(actioncenter._launch_desktop("demo.desktop") is True and len(launched_ctx) == 1 and spawned == [],
          "AUD-30: Gio.DesktopAppInfo launches desktop entry without gtk-launch")
    Gio.DesktopAppInfo.new = classmethod(lambda cls, did: None)
    check(actioncenter._launch_desktop("missing.desktop") is True and spawned == [["gtk-launch", "missing.desktop"]],
          "AUD-30: missing Gio desktop entry falls back to gtk-launch", spawned)
finally:
    T.STUB = orig_stub
    T.spawn = orig_spawn
    Gio.DesktopAppInfo.new = orig_new

testing.qt_exit(common.done("b2"))
