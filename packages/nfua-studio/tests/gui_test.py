"""The window on a private hidden screen (run through nfua_hidden, 3840x2160 at scale 2), in the
stand-in world: grid, areas, search, filter, details, Change icon (file and folder), Reset,
Undo, Reset all, import / export, guide, restart, outside changes, theme, the Claude gate.

    gui_test.py dark|light
Every dialog is answered through the window's run_dialog (no real input). Never touches :0 or
the real user files (checked at the end)."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
PASS = sys.argv[1] if len(sys.argv) > 1 else "dark"
os.environ["NFUA_SHELL_THEME"] = PASS
import fixtures   # noqa: E402
from nfua_common.testing import require_harness   # noqa: E402
require_harness()

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtWidgets import QDialog, QMessageBox   # noqa: E402

from nfua_common.testing import hidden   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

W = fixtures.World()
bar_cfg = W.make_hook_app("nfua-fakebar")
from nfua_studio import presets, scene, userlayer   # noqa: E402
REAL_PARTS = list(presets.HOOK_PARTS)
presets.HOOK_PARTS[:] = [("bar", "Bar", "nfua-fakebar", ("height", "colour", "lock"), {"one_per_call": True})]
from nfua_studio.ui import app as appmod, dialogs, look, presetspage   # noqa: E402

t = Checks("gui-" + PASS)
SHOTS = os.path.join(fixtures.HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(50)
    return bool(cond())


# an icon families file with one stand-in set (Icon look box on the Presets page)
from nfua_studio import iconlook   # noqa: E402
_blue = os.path.join(W.base, "concepts", "Blue", "svg")
os.makedirs(_blue, exist_ok=True)
with open(os.path.join(_blue, "app-calculator.svg"), "w") as _f:
    _f.write(fixtures.SVG_GOOD)
os.makedirs(os.path.dirname(iconlook.user_file()), exist_ok=True)
with open(iconlook.user_file(), "w") as _f:
    json.dump({"format": 1, "roots": [os.path.join(W.base, "concepts")], "families": {
        "apps": {"title": "Apps (test)", "kind": "slots", "map": {"app-calculator": "calc.app"},
                 "variants": {"default": {"title": "The apps' own"}, "blue": {"title": "Blue", "folder": "Blue"},
                              "gone": {"title": "Gone", "folder": "Nowhere"}}}}}, _f)
app, win = appmod.build(dev=True)
P = W.make_pictures()
seen = []
answers = {"change": True, "folder": "star", "confirm": True, "import": True, "text": "Mine"}


def answer(dlg):
    """The test's hand: looks at each dialog, records it, answers it."""
    seen.append(dlg)
    dlg.show()
    spin(80)
    if isinstance(dlg, dialogs.ChangeDialog):
        seen_change.append({"msgs": list(dlg.msgs), "save": dlg.save_btn.isEnabled(), "drawn": dlg.preview.drawn, "now": dlg.current.drawn,
                            "items": dlg.messages.count()})
        if answers.get("shot_change"):
            hidden.shot(os.path.join(SHOTS, "change-%s.png" % PASS), int(dlg.winId()))
            answers["shot_change"] = False
        if answers.get("untick"):
            dlg.tint.setChecked(False)
        dlg.hide()
        return QDialog.DialogCode.Accepted if answers["change"] else QDialog.DialogCode.Rejected
    if isinstance(dlg, dialogs.FolderDialog):
        names = [i.name for i in dlg.model.icons]
        seen_folder.append(names)
        if answers["folder"] in names:
            dlg.view.setCurrentIndex(dlg.model.index(names.index(answers["folder"])))
        dlg.hide()
        return QDialog.DialogCode.Accepted
    if isinstance(dlg, dialogs.ImportDialog):
        seen_import.append(dlg.list.count())
        dlg.hide()
        return QDialog.DialogCode.Accepted if answers["import"] else QDialog.DialogCode.Rejected
    if isinstance(dlg, presetspage.EditDialog):
        tree = dlg.tree
        for i in range(tree.topLevelItemCount()):
            top = tree.topLevelItem(i)
            for j in range(top.childCount()):
                if top.data(0, 256) == "bar" and top.child(j).data(0, 256) == "height":
                    top.child(j).setText(1, answers.get("height", "64"))
        dlg.try_accept()
        dlg.hide()
        return dlg.result()
    if isinstance(dlg, QMessageBox):
        dlg.hide()
        return QMessageBox.StandardButton.Yes if answers["confirm"] else QMessageBox.StandardButton.No
    dlg.hide()
    return QDialog.DialogCode.Rejected


seen_change, seen_folder, seen_import = [], [], []
win.run_dialog = answer
dialogs.ask_text = lambda *_a, **_k: answers["text"]
try:
    win.resize(1500, 950)
    win.show()
    t.ok(until(lambda: win.paint_watch.painted, 8), "the window paints")
    t.ok(until(lambda: win.grid.tiles.painted > 0, 5), "icon tiles are drawn")
    st = win.status()
    t.ok(st["slots"] >= 39 and st["shown"] == st["slots"], "all icons shown at first (%d)" % st["slots"])
    t.eq(st["theme"] if "theme" in st else PASS, PASS, "the look follows the shell's mode")
    t.eq(look.MODE["now"], PASS, "the colours of the %s mode are in use" % PASS)
    t.ok(win.banner.isVisible() and "broken" in win.banner.text(), "a broken manifest shows in the banner")
    hidden.shot(os.path.join(SHOTS, "grid-%s.png" % PASS), int(win.winId()))

    # ------------------------------------------------ areas, search, filter
    top = [win.tree.topLevelItem(i).text(0) for i in range(win.tree.topLevelItemCount())]
    t.ok(top[0].startswith("All icons") and any(x.startswith("Apps") for x in top)
         and top[-1].startswith("Shared symbols"), "the area list: All, ..., Apps, ..., Shared symbols", top)
    apps_item = next(win.tree.topLevelItem(i) for i in range(win.tree.topLevelItemCount())
                     if win.tree.topLevelItem(i).text(0).startswith("Apps"))
    win.tree.setCurrentItem(apps_item)
    spin(50)
    t.eq(sorted(s.id for s in win.grid.model_.slots), ["calc.app", "calc.menu", "calc.old"], "Apps shows the calculator's icons")
    win.tree.setCurrentItem(win.tree.topLevelItem(0))
    win.search.setText("alpha glyph")
    spin(50)
    t.eq([s.id for s in win.grid.model_.slots], ["alpha.glyph"], "search finds by words")
    win.search.clear()
    win.filter.setCurrentIndex(win.filter.findData("thirdparty"))
    spin(50)
    t.eq([s.id for s in win.grid.model_.slots], ["calc.old"], "filter: old third-party pictures")
    win.filter.setCurrentIndex(win.filter.findData("all"))
    spin(50)

    # ------------------------------------------------ details
    t.ok(win.select("alpha.app"), "select an icon by id")
    dp = win.detail
    t.eq(dp.title.text(), "alpha.app", "the details show it")
    t.ok("Free stand-in" in dp.state.text(), "its state: free stand-in")
    t.ok(until(lambda: dp.preview.drawn >= 8, 3), "the preview draws 4 sizes x 100/200 %% on light and dark (%d)" % dp.preview.drawn)
    t.ok("Drawn at" in dp.guide.text() and "200 %" in dp.guide.text(), "the guidelines are shown")
    t.ok(dp.restart_btn.isVisible() and "Alpha" in dp.restart_btn.text(), "a resident app gets a Restart button")
    t.ok("drawn by the apps once" not in dp.apply_note.text() and "restart it" in dp.apply_note.text(),
         "the library reads choices now: the note says a restart shows it", dp.apply_note.text())
    from nfua_studio import apply as applymod   # noqa: E402
    t.eq("Start menu and pins update after the next library update" in dp.apply_note.text(),
         not applymod.library_renders_launchers(), "an app icon: says launchers wait for the library (until it renders them)")
    hidden.shot(os.path.join(SHOTS, "details-%s.png" % PASS), int(win.winId()))

    # ------------------------------------------------ change from a file
    answers["shot_change"] = True
    t.ok(win.pick_file(P["set_star"]), "Change icon with a set's SVG saves")
    t.ok(win.last_launchers is not None and "Launcher icons" in (win.statusBar().currentMessage() or ""),
         "an app icon saved: its launcher step runs and says so", win.statusBar().currentMessage())
    t.ok(seen_change and seen_change[-1]["save"] and seen_change[-1]["drawn"] >= 8, "the dialog: Save on, preview drawn")
    t.eq(userlayer.user_choices().get("alpha.app", {}).get("source", "")[:1], "/", "the choice is in the user file (store copy)")
    t.ok("Chosen by you" in dp.state.text(), "the details say Chosen by you")
    t.eq(win.status()["counts"]["user"], 1, "the counts follow")
    win.grid.tiles.painted = 0
    win.grid.viewport().repaint()
    t.ok(win.grid.tiles.painted > 0, "the grid repaints with the new picture")
    t.ok(seen_change[-1]["now"] >= 8, "the Change dialog shows the icon NOW next to the new one (%d)" % seen_change[-1]["now"])
    win.grid.tiles.badges = 0
    win.grid.viewport().repaint()
    t.eq(win.grid.tiles.badges, 1, "one tile carries the Modified badge")
    t.ok(dp.reset_btn.isEnabled(), "Reset is on for a chosen icon")

    t.ok(win.select("alpha.glyph"), "select the tinted glyph")
    t.ok(not win.pick_file(P["script.svg"]), "a scripted SVG is not saved")
    t.ok(seen_change and not seen_change[-1]["save"], "its dialog had Save off")
    t.ok(any(lv == "error" for lv, _x in seen_change[-1]["msgs"]), "and showed the error")
    t.ok("alpha.glyph" not in userlayer.user_choices(), "nothing was saved")
    answers["untick"] = True
    t.ok(win.pick_file(P["colour.svg"]), "a colour SVG with Recolour unticked saves")
    answers["untick"] = False
    t.eq(userlayer.user_choices()["alpha.glyph"].get("tint"), False, "the tint override is saved")

    # ------------------------------------------------ from a folder
    t.ok(win.select("calc.menu"), "select calc.menu")
    t.ok(win.pick_folder(os.path.join(W.pics, "MySet")), "Pick from a folder saves")
    t.eq(seen_folder[-1], ["moon", "star"], "the folder dialog lists the set's icons")
    t.ok("calc.menu" in userlayer.user_choices(), "calc.menu is chosen")

    # ------------------------------------------------ reset, undo, reset all
    t.ok(win.reset_slot(), "Reset one icon")
    t.ok("calc.menu" not in userlayer.user_choices(), "it is gone from the file")
    t.eq(win.undo(), "Reset calc.menu", "Undo brings it back")
    t.ok("calc.menu" in userlayer.user_choices(), "it is back")
    answers["confirm"] = False
    t.ok(not win.reset_all(), "Reset all asks first: No keeps everything")
    t.eq(len(userlayer.user_choices()), 3, "three choices kept")
    win.area, win.app_filter = None, "calc"
    t.eq(win.group_title(), "Calculator", "the group chosen on the left: the Calculator app")
    answers["confirm"] = False
    t.ok(not win.reset_area(), "Reset icons in this group asks first: No")
    answers["confirm"] = True
    t.ok(win.reset_area(), "Yes: the group's icons are reset")
    t.ok("calc.menu" not in userlayer.user_choices() and "alpha.app" in userlayer.user_choices(),
         "only the Calc icons; the others are kept")
    t.eq(win.undo(), "Reset 1 icon in Calculator", "Undo brings them back")
    win.area, win.app_filter = None, None
    t.eq(len(userlayer.user_choices()), 3, "three choices again")
    out = os.path.join(W.base, "gui-out")
    os.makedirs(out, exist_ok=True)
    res = win.export_pack(os.path.join(out, "mine.zip"))
    t.ok(res and res["slots"] == 3, "Export my icons as a pack")
    answers["confirm"] = True
    t.ok(win.reset_all(), "Reset all: Yes")
    t.eq(userlayer.user_choices(), {}, "no choices left")

    # ------------------------------------------------ import, guide, restart
    res = win.import_pack(os.path.join(out, "mine.zip"))
    t.ok(res and len(res["set"]) == 3 and seen_import == [3], "Import icon pack: previewed, 3 icons set")
    t.eq(len(userlayer.user_choices()), 3, "the imported choices are saved")
    g = win.save_guide(os.path.join(out, "guide.html"))
    t.ok(g and os.path.getsize(g) > 1000, "Save the icon pack guide")
    win.select("alpha.app")
    argv = win.restart_app()
    t.ok(argv and argv[-2:] == ["--restart", "alpha"], "Restart Alpha runs the shell tool's restart")
    t.ok(until(lambda: os.path.exists(W.shell_log), 5), "the stand-in shell tool was called")

    # ------------------------------------------------ an outside change is picked up
    userlayer.write_user_choices({"zeta.thing": {"source": P["set_star"]}})
    t.ok(until(lambda: "zeta.thing" in win.choices, 5), "a change of the file from outside is picked up")
    t.eq(win.watch_how, "library", "through the library's icon-change signal (assets.on_change)")

    # ------------------------------------------------ theme pin
    other = "light" if PASS == "dark" else "dark"
    win.set_theme(other)
    t.ok(until(lambda: look.MODE["now"] == other, 3), "View > Theme pins the %s look" % other)
    hidden.shot(os.path.join(SHOTS, "pinned-%s.png" % other), int(win.winId()))
    win.set_theme("follow")
    t.ok(until(lambda: look.MODE["now"] == PASS, 3), "Follow goes back to the shell's mode")

    # ------------------------------------------------ presets page
    import json   # noqa: E402
    pp = win.presets_page
    win.pages.setCurrentIndex(1)
    spin(100)
    t.eq(win.status()["page"], "presets", "the Presets page")
    t.ok(pp.list.item(0).text().startswith("NFUA default"), "the built-in preset is first")
    pp.new_from_now("Test look")
    t.ok(until(lambda: not pp.busy, 20), "New from the look now: done on a worker thread")
    names = [pp.list.item(i).text() for i in range(pp.list.count())]
    t.ok("Test look" in names and pp.current()[1].get("name") == "Test look", "the new preset is listed and selected")
    t.eq(pp.current()[1]["parts"]["bar"]["height"], 40, "it holds the stand-in bar's settings")
    pp.compare()
    t.ok(until(lambda: not pp.busy, 20), "Compare with now")
    bar_item = next(pp.tree.topLevelItem(i) for i in range(pp.tree.topLevelItemCount()) if pp.tree.topLevelItem(i).text(0) == "Bar")
    t.ok(any(bar_item.child(j).text(2) for j in range(bar_item.childCount())), "the Now column is filled")
    hidden.shot(os.path.join(SHOTS, "presets-%s.png" % PASS), int(win.winId()))
    edited = pp.edit_current()
    t.ok(edited and edited["parts"]["bar"]["height"] == 64, "Edit: the height is changed to 64")
    answers["height"] = "tall"
    t.ok(pp.edit_current() is None, "Edit refuses a word where a number belongs")
    answers["height"] = "64"
    answers["confirm"] = True
    pp.apply_current()
    t.ok(until(lambda: not pp.busy, 30), "Apply runs on a worker thread")
    t.eq(json.load(open(bar_cfg)).get("height"), 64, "the stand-in bar got height 64 through its own --set")
    t.ok(pp.status.text().startswith("Applied"), "the page says what was applied")
    t.ok(pp.rollback_btn.isEnabled(), "Roll back is on")
    pp.roll_back()
    t.ok(until(lambda: not pp.busy, 30), "Roll back runs")
    t.eq(json.load(open(bar_cfg)).get("height"), 40, "the height is back to 40")
    t.eq(pp.duplicate(), "Test look copy", "Duplicate")
    t.eq(pp.rename("Renamed"), "Renamed", "Rename")
    dest = pp.export_current(os.path.join(out, "renamed" + presets.EXT))
    t.ok(dest and os.path.isfile(dest), "Export a .nfua-theme")
    t.ok(pp.delete_current(), "Delete (asked first)")
    imp = pp.import_file(dest)
    t.ok(imp and "Renamed" in [pp.list.item(i).text() for i in range(pp.list.count())], "Import it back")
    win.pages.setCurrentIndex(0)

    # ------------------------------------------------ Desktop page (live editor)
    from PyQt6.QtCore import QEvent, QPointF   # noqa: E402
    from PyQt6.QtGui import QMouseEvent   # noqa: E402
    from PyQt6.QtWidgets import QApplication   # noqa: E402
    presets.HOOK_PARTS[:] = REAL_PARTS          # the real part table, served by stand-ins on this PATH
    F = W.make_desktop_standins()
    lp = win.live_page
    cv = lp.canvas
    from nfua_studio.ui.canvas import WIN as WIN_TR   # noqa: E402
    win.pages.setCurrentIndex(2)
    t.ok(until(lambda: lp.loaded, 30), "the Desktop page reads the (stand-in) desktop")
    t.ok(until(lambda: cv.paints > 0, 5), "the miniature desktop is drawn")
    # the miniature follows the REAL primary screen (4K at 200 % here = the old fixed 1920 x 1080)
    from nfua_studio.ui import canvas as CV   # noqa: E402
    t.eq((CV.SCREEN.width(), CV.SCREEN.height(), CV.SCALE[0]), (1920, 1080, 2.0),
         "the canvas screen is the hidden 4K screen at 200 % (logical 1920 x 1080)")
    t.eq((WIN_TR.x(), WIN_TR.y(), WIN_TR.width(), WIN_TR.height()), (330, 150, 980, 600),
         "the active window keeps its place on this screen")
    for (sw, sh, sc) in ((1366, 768, 1.0), (1280, 800, 1.0), (2560, 1440, 1.5)):
        CV.use_screen(CV.QSize(sw, sh), sc)
        inside = all(0 <= r.left() and r.right() < sw and 0 <= r.top() and r.bottom() < sh
                     for r in (CV.WIN, CV.BACK))
        t.ok(inside and CV.SCREEN.width() == sw and CV.SCALE[0] == sc,
             "a %dx%d screen at %d %%: both windows inside the miniature" % (sw, sh, sc * 100))
        t.eq(cv.title_h(), max(10, int(int(cv.v("frames", "title_height")) / sc)),
             "  title bar height = the device value / %.1f" % sc)
    CV.use_screen()
    t.eq((CV.SCREEN.width(), CV.SCALE[0], WIN_TR.width()), (1920, 2.0, 980), "back to the real screen")
    t.eq(win.status()["live"]["pending"], {}, "nothing pending")

    def jval(path, key):
        try:
            with open(path) as f:
                return json.load(f).get(key)
        except (OSError, ValueError):
            return None

    def mouse(kind, sp, buttons=True):
        wp = cv.to_widget(sp)
        types = {"press": QEvent.Type.MouseButtonPress, "move": QEvent.Type.MouseMove,
                 "release": QEvent.Type.MouseButtonRelease}
        btn = Qt.MouseButton.LeftButton
        ev = QMouseEvent(types[kind], QPointF(wp), QPointF(cv.mapToGlobal(wp.toPoint())),
                         Qt.MouseButton.NoButton if kind == "move" else btn,
                         btn if (buttons and kind != "release") else Qt.MouseButton.NoButton,
                         Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(cv, ev)
        spin(20)

    def click(sp):
        mouse("press", sp)
        mouse("release", sp)

    from PyQt6.QtCore import Qt   # noqa: E402
    tr = cv.title_rect()
    click(QPointF(tr.center().x(), tr.center().y()))
    t.eq(cv.selected, "title", "a click on the title bar picks the title bar")
    t.ok(("frames", "title_active") in lp.editors, "its colours are in the panel")
    click(QPointF(cv.bar_rect().right() - 300, cv.bar_rect().center().y()))
    t.eq(cv.selected, "taskbar", "a click on the taskbar picks the taskbar")
    click(QPointF(1700, 300))
    t.eq(cv.selected, "wallpaper", "a click on the empty desktop picks the background")
    ir = cv.desktop_icon_rects()[1][0]
    click(QPointF(ir.center().x(), ir.center().y()))
    t.eq(cv.selected, "desktopicons", "a click on a desktop icon picks the desktop icons")
    lp.editors[("desktop", "icon_size")].setValue(96)
    spin(20)
    t.eq((lp.scene.get("desktop", "icon_size"), cv.desktop_icon_rects()[0][0].width()), (96, 96),
         "icon size 96: the miniature's icons are 96 px")
    lp.undo()
    t.eq(cv.desktop_icon_rects()[0][0].width(), 48, "Undo: 48 again")
    lp.scene.set("taskbar", "edge", "top")
    t.ok(cv.desktop_icon_rects()[0][0].top() > cv.bar_rect().bottom(), "with the bar at the top the icons start below it")
    lp.undo()
    hp = cv.handle_points()
    mouse("press", hp["title"])
    for dy in (5, 10, 15, 20):
        mouse("move", QPointF(hp["title"].x(), hp["title"].y() + dy))
    mouse("release", QPointF(hp["title"].x(), hp["title"].y() + 20))
    t.eq(lp.scene.get("frames", "title_height"), 100, "dragging the title bar's edge 20 px down: 60 -> 100 device px")
    t.eq(len(lp.scene.undo_stack), 1, "the whole drag is one undo step")
    hp = cv.handle_points()
    mouse("press", hp["bar-size"])
    mouse("move", QPointF(hp["bar-size"].x(), hp["bar-size"].y() - 16))
    mouse("release", QPointF(hp["bar-size"].x(), hp["bar-size"].y() - 16))
    t.eq(lp.scene.get("taskbar", "height"), 56, "dragging the taskbar's inner edge up 16 px: 40 -> 56")
    hp = cv.handle_points()
    mouse("press", hp["gap"])
    mouse("move", QPointF(hp["gap"].x() + 10, hp["gap"].y()))
    mouse("release", QPointF(hp["gap"].x() + 10, hp["gap"].y()))
    t.eq(lp.scene.get("taskbar", "tasks.gap"), 12, "dragging the button marker: gap 2 -> 12")
    bar = cv.bar_rect()
    mouse("press", QPointF(bar.center().x() + 300, bar.center().y()))
    mouse("move", QPointF(960, 300))
    mouse("move", QPointF(960, 10))
    mouse("release", QPointF(960, 10))
    t.eq(lp.scene.get("taskbar", "edge"), "top", "dragging the taskbar to the top edge")
    t.ok(cv.bar_rect().top() == 0, "it is drawn at the top")
    hidden.shot(os.path.join(SHOTS, "desktop-%s.png" % PASS), int(win.winId()))
    lp.undo()
    t.eq(lp.scene.get("taskbar", "edge"), "bottom", "Undo: back at the bottom")
    win.undo_any()
    t.eq(lp.scene.get("taskbar", "tasks.gap"), 2, "Edit > Undo on this page undoes the editor's step")
    lp.redo()
    t.eq(lp.scene.get("taskbar", "tasks.gap"), 12, "Redo")

    click(QPointF(tr.center().x(), tr.center().y()))
    ce = lp.editors[("frames", "title_active")]
    ce.hex.setText("#3366cc")
    ce.hex.editingFinished.emit()
    spin(20)
    t.eq(lp.scene.get("frames", "title_active"), "#3366cc", "a typed hex colour")
    t.eq((ce.sliders["h"].value(), ce.sliders["s"].value(), ce.sliders["l"].value()), (220, 60, 50),
         "the sliders show its hue / saturation / lightness")
    ce.sliders["l"].setValue(30)
    spin(20)
    from PyQt6.QtGui import QColor   # noqa: E402
    t.ok(QColor(lp.scene.get("frames", "title_active")).lightness() < QColor("#3366cc").lightness()
         and QColor(lp.scene.get("frames", "title_active")).hslHue() in range(218, 223), "the lightness slider darkens it, same hue")
    t.ok(not ce.sliders["a"].isEnabled(), "opacity is off: no setting takes it yet")
    lp.start_eyedrop("frames", "title_active")
    t.ok(cv.eyedropper, "the eyedropper waits for a click")
    click(QPointF(1750, 120))
    t.eq(lp.scene.get("frames", "title_active"), "#203040", "the eyedropper takes the background colour from the drawing")
    img = cv.image()
    tp = cv.to_widget(QPointF(tr.center().x() + 200, tr.center().y()))
    px = img.pixelColor(int(tp.x() * img.devicePixelRatio()), int(tp.y() * img.devicePixelRatio())).name()
    t.eq(px, "#203040", "the title bar is drawn in the new colour")
    hidden.shot(os.path.join(SHOTS, "desktop-colour-%s.png" % PASS), int(win.winId()))

    pend = lp.scene.pending()
    t.ok(set(pend) == {"frames", "taskbar"}, "pending: frames and taskbar", pend)
    lp.sync()
    t.ok(until(lambda: not lp.syncing, 30), "Apply to desktop")
    fr = json.load(open(F["frames"]))
    t.eq((fr.get("title_height"), fr.get("title_active")), (100, "#203040"), "the stand-in frames got the new title bar")
    t.eq(json.load(open(F["taskbar"])).get("height"), 56, "the stand-in taskbar got height 56")
    lp.live.setChecked(True)
    lp.scene.set("alttab", "thumb_height", 240)
    t.ok(until(lambda: jval(F["alttab"], "thumb_height") == 240 and not lp.syncing, 15),
         "Live sync: a change reaches the desktop by itself")
    lp.live.setChecked(False)
    path = lp.save_preset("From the editor")
    t.ok(path and "From the editor" in [win.presets_page.list.item(i).text() for i in range(win.presets_page.list.count())],
         "Save as preset: listed on the Presets page")
    lp.roll_back()
    t.ok(until(lambda: not lp.syncing and lp.loaded, 30), "Roll back")
    t.eq(json.load(open(F["frames"])).get("title_height"), 60, "the frames are back as before editing")
    t.eq(jval(F["alttab"], "thumb_height"), 180, "the task switcher too")
    t.eq(lp.scene.get("frames", "title_height"), 60, "and the page shows it")
    # up / down buttons of the number boxes (spin_check): the taskbar's first number box
    import spin_check   # noqa: E402
    from PyQt6.QtWidgets import QSpinBox   # noqa: E402
    click(QPointF(cv.bar_rect().right() - 300, cv.bar_rect().center().y()))
    boxes = [(k, w) for k, w in lp.editors.items() if isinstance(w, QSpinBox)]
    t.ok(boxes, "the taskbar has number boxes", list(lp.editors))
    if boxes:
        n0 = len(lp.scene.undo_stack)
        (bpart, bkey), box = boxes[0]
        from PyQt6.QtWidgets import QScrollArea   # noqa: E402
        up_w = box.parentWidget()
        while up_w is not None and not isinstance(up_w, QScrollArea):
            up_w = up_w.parentWidget()
        if up_w is not None:
            up_w.ensureWidgetVisible(box)
        spin(100)
        spin_check.check(t, box, win, look.table(PASS), 1.0, QApplication.instance().setStyleSheet,
                         look.qss(spin=False), look.qss(), SHOTS, "%s-%s" % (bkey, PASS), spin,
                         "%s number box" % bkey)
        while len(lp.scene.undo_stack) > n0:
            lp.undo()
        t.eq(lp.scene.pending(), {}, "the clicks are undone: nothing pending")
    # check boxes (box_check): the library's accent form, unticked boxes with a clear border
    import box_check   # noqa: E402
    lp.pick("taskbar")
    spin(50)

    def quiet(w):
        def toggle(on):
            w.blockSignals(True)
            w.setChecked(on)
            w.blockSignals(False)
            w.update()
        return toggle
    own = lp.editors[("taskbar", "colors.background")].own
    for bx, tag, tog in ((lp.show_notes, "notifications", quiet(lp.show_notes)), (lp.live, "live", None),
                         (own, "look-own", quiet(own))):
        box_check.check(t, bx, win, look.table(PASS), QApplication.instance().setStyleSheet,
                        look.qss(indicators=False), look.qss(), SHOTS, "%s-%s" % (tag, PASS), spin,
                        "%s check box" % tag, toggle=tog)
    t.eq(lp.scene.pending(), {}, "the box checks changed nothing")
    hp = cv.handle_points()
    mouse("press", hp["corner"])
    for dx in (-8, -16, -24, -32):
        mouse("move", QPointF(hp["corner"].x() + dx, hp["corner"].y()))
    mouse("release", QPointF(hp["corner"].x() - 32, hp["corner"].y()))
    t.eq((cv.selected, lp.scene.get("frames", "corner_radius")), ("title", 8),
         "dragging the corner marker 32 px left: rounded corners 0 -> 8")
    t.ok(abs(cv.corner_point().x() - (hp["corner"].x() - 32)) < 1, "the marker stays under the mouse")
    img = cv.image()
    cw = cv.to_widget(QPointF(WIN_TR.right() - 1, WIN_TR.top() + 1))
    t.ok(img.pixelColor(int(cw.x() * img.devicePixelRatio()), int(cw.y() * img.devicePixelRatio())).name()
         != lp.scene.get("frames", "border_color"), "the corner pixel is cut away (rounded)")
    lp.pick("border")
    lp.editors[("frames", "border")].setValue(8)           # 4 logical px: wide enough to read a pixel
    lp.editors[("frames", "accent_border")].setChecked(True)
    lp.editors[("frames", "accent_color")].hex.setText("#00ff00")
    lp.editors[("frames", "accent_color")].hex.editingFinished.emit()
    spin(30)
    lp.pick("close")                 # the selection outline is drawn elsewhere now
    img = cv.image()
    bw = cv.to_widget(QPointF(WIN_TR.left() + 2, WIN_TR.center().y()))
    t.eq(img.pixelColor(int(bw.x() * img.devicePixelRatio()), int(bw.y() * img.devicePixelRatio())).name(), "#00ff00",
         "the active window's border is drawn in the accent colour")
    lp.pick("close")
    lp.editors[("frames", "button_style")].setCurrentIndex(lp.editors[("frames", "button_style")].findData("outline"))
    spin(20)
    t.eq(lp.scene.get("frames", "button_style"), "outline", "button style: outline")
    lp.pick("titletext")
    lp.editors[("frames", "title_font_size")].setValue(12)
    spin(20)
    t.eq(lp.scene.get("frames", "title_font_size"), 12, "title font size 12 pt")
    hidden.shot(os.path.join(SHOTS, "desktop-frames-%s.png" % PASS), int(win.winId()))
    fcalls = os.path.join(W.base, "nfua-frames-calls.txt")
    before = len(open(fcalls).read().splitlines()) if os.path.exists(fcalls) else 0
    lp.sync()
    t.ok(until(lambda: not lp.syncing, 30), "Apply the frame changes")
    new_calls = open(fcalls).read().splitlines()[before:]
    t.eq(len([c for c in new_calls if c.startswith("--set")]), 1, "the frames got ONE --set-json for all of it")
    fr = json.load(open(F["frames"]))
    t.eq((fr.get("corner_radius"), fr.get("accent_border"), fr.get("accent_color"), fr.get("button_style"),
          fr.get("title_font_size")), (8, True, "#00ff00", "outline", 12), "and holds every value")
    lp.show_start.setChecked(True)
    spin(50)
    hp = cv.handle_points()
    t.ok("menu-w" in hp and "menu-h" in hp, "the open Start menu has its two size handles")
    mouse("press", hp["menu-w"])
    mouse("move", QPointF(hp["menu-w"].x() + 60, hp["menu-w"].y()))
    mouse("release", QPointF(hp["menu-w"].x() + 60, hp["menu-w"].y()))
    t.eq((cv.selected, lp.scene.get("startmenu", "width")), ("startmenu", 467), "dragging its side edge 60 px: width 407 -> 467")
    hp = cv.handle_points()
    mouse("press", hp["menu-h"])
    mouse("move", QPointF(hp["menu-h"].x(), hp["menu-h"].y() - 100))
    mouse("release", QPointF(hp["menu-h"].x(), hp["menu-h"].y() - 100))
    t.eq(lp.scene.get("startmenu", "height"), 543, "dragging its top edge up 100 px: height 443 -> 543")
    t.eq(cv.start_menu_rect().size().width(), 467, "it is drawn at the new size")
    ed = lp.editors[("startmenu", "icon_size")]
    ed.setValue(40)
    spin(20)
    t.eq(lp.scene.get("startmenu", "icon_size"), 24, "an icon larger than the row - 2 is refused")
    t.ok("at most the row height" in lp.status.text(), "and the page says why")
    t.eq(ed.value(), 24, "the field shows the kept value")
    lp.editors[("startmenu", "row_height")].setValue(44)
    ed.setValue(40)
    spin(20)
    t.eq(lp.scene.get("startmenu", "icon_size"), 40, "after a taller row the bigger icon fits")
    lp.sync()
    t.ok(until(lambda: not lp.syncing, 30), "Apply the Start menu sizes")
    sm = json.load(open(F["startmenu"]))
    t.eq((sm.get("width"), sm.get("height"), sm.get("row_height"), sm.get("icon_size")), (467, 543, 44, 40),
         "the stand-in Start menu got width, height, row and icon size")
    # taskbar colours (colors.*: a colour of the user's or the look's own = null)
    tb0 = cv.task_buttons()[0]
    click(QPointF(tb0.left() + 12, tb0.center().y()))
    t.eq(cv.selected, "taskbuttons", "a click on a task button picks the taskbar buttons")
    ae = lp.editors.get(("taskbar", "colors.active"))
    t.ok(ae is not None and ae.own.isChecked() and not ae.editor.isEnabled(),
         "the active button's colour: the look's own (ticked, editor greyed)")
    t.eq(ae.editor.value, scene.BAR_LOOK[lp.scene.get("mode", "shell")]["active"], "showing the look's colour")
    calls = os.path.join(W.base, "nfua-taskbar-calls.txt")
    before = len(open(calls).read().splitlines()) if os.path.exists(calls) else 0
    ae.own.setChecked(False)
    ae.editor.hex.setText("#ff8000")
    ae.editor.hex.editingFinished.emit()
    spin(20)
    t.eq(lp.scene.get("taskbar", "colors.active"), "#ff8000", "unticked and typed: an own colour")
    lp.pick("wallpaper")             # no selection outline over the button
    img = cv.image()
    bp = cv.to_widget(QPointF(tb0.left() + 6, tb0.center().y() + 12))
    t.eq(img.pixelColor(int(bp.x() * img.devicePixelRatio()), int(bp.y() * img.devicePixelRatio())).name(), "#ff8000",
         "the active task button is drawn in it")
    lp.pick("taskbar")
    be = lp.editors[("taskbar", "colors.background")]
    be.own.setChecked(False)
    be.editor.hex.setText("#204020")
    be.editor.hex.editingFinished.emit()
    spin(20)
    lp.pick("wallpaper")
    img = cv.image()
    bb = cv.to_widget(QPointF(cv.bar_rect().right() - 300, cv.bar_rect().center().y() - 10))
    t.eq(img.pixelColor(int(bb.x() * img.devicePixelRatio()), int(bb.y() * img.devicePixelRatio())).name(), "#204020",
         "the bar is drawn in its new colour")
    t.eq(len(open(calls).read().splitlines()) if os.path.exists(calls) else 0, before,
         "nothing written yet: Studio only previews until Apply")
    hidden.shot(os.path.join(SHOTS, "desktop-taskbar-colours-%s.png" % PASS), int(win.winId()))
    lp.sync()
    t.ok(until(lambda: not lp.syncing, 30), "Apply the taskbar colours")
    sets = [c for c in open(calls).read().splitlines()[before:] if c.startswith("--set")]
    t.eq(sets, ["--set colors.active=#ff8000 colors.background=#204020"], "ONE --set with both colours (one rebuild)")
    tbj = json.load(open(F["taskbar"])).get("colors", {})
    t.eq((tbj.get("active"), tbj.get("background")), ("#ff8000", "#204020"), "the stand-in holds them")
    lp.pick("taskbar")
    lp.editors[("taskbar", "colors.background")].own.setChecked(True)
    spin(20)
    t.eq(lp.scene.get("taskbar", "colors.background"), None, "ticked again: the look's own colour")
    t.eq(lp.editors[("taskbar", "colors.background")].editor.value,
         scene.BAR_LOOK[lp.scene.get("mode", "shell")]["background"], "and the editor shows the look's colour")
    lp.sync()
    t.ok(until(lambda: not lp.syncing, 30), "Apply")
    t.eq(json.load(open(F["taskbar"])).get("colors", {}).get("background", "missing"), None, "written as null")
    # the Notification Center: panel width handle, quick actions, toast corner
    lp.show_start.setChecked(False)
    lp.show_notes.setChecked(True)
    spin(50)
    nr = cv.notes_rect()
    t.eq(nr.width(), 396, "the panel is panel_width wide")
    click(QPointF(nr.center().x(), nr.top() + 200))
    t.eq(cv.selected, "notes", "a click on the panel picks the Notification Center")
    t.ok(("notes", "tile_columns") in lp.editors and ("mode", "shell") in lp.editors,
         "its look keys and the dark / light mode are in the panel")
    hp = cv.handle_points()
    mouse("press", hp["notes-w"])
    mouse("move", QPointF(hp["notes-w"].x() - 40, hp["notes-w"].y()))
    mouse("move", QPointF(hp["notes-w"].x() - 84, hp["notes-w"].y()))
    mouse("release", QPointF(hp["notes-w"].x() - 84, hp["notes-w"].y()))
    t.eq((lp.scene.get("notes", "panel_width"), cv.notes_rect().width()), (480, 480),
         "dragging its inner edge 84 px: panel width 396 -> 480")
    lp.editors[("notes", "tile_columns")].setValue(5)
    spin(20)
    tiles = cv.notes_tiles()
    t.eq((len(tiles), tiles[0].top() == tiles[4].top()), (10, True), "5 quick actions per row")
    img = cv.image()
    lp.pick("wallpaper")
    img = cv.image()
    tp = cv.to_widget(QPointF(tiles[0].left() + 4, tiles[0].top() + 4))
    t.eq(img.pixelColor(int(tp.x() * img.devicePixelRatio()), int(tp.y() * img.devicePixelRatio())).name(),
         lp.scene.accent(), "a lit quick action in the accent colour")
    lp.pick("notes")
    lp.editors[("notes", "accent_tiles")].setChecked(False)
    spin(20)
    lp.pick("wallpaper")
    img = cv.image()
    t.ok(img.pixelColor(int(tp.x() * img.devicePixelRatio()), int(tp.y() * img.devicePixelRatio())).name() != lp.scene.accent(),
         "accent tiles off: grey")
    hidden.shot(os.path.join(SHOTS, "desktop-notes-%s.png" % PASS), int(win.winId()))
    lp.show_notes.setChecked(False)
    lp.pick("notes")
    w = lp.editors[("notes", "toast_corner")]
    w.setCurrentIndex(w.findData("top-left"))
    spin(30)
    t.eq(cv.toast_rect().topLeft().x() < 100 and cv.toast_rect().top() < 100, True, "the toast is drawn top left")
    hidden.shot(os.path.join(SHOTS, "desktop-toast-%s.png" % PASS), int(win.winId()))
    calls = os.path.join(W.base, "nfua-actioncenter-calls.txt")
    before = len(open(calls).read().splitlines()) if os.path.exists(calls) else 0
    lp.sync()
    t.ok(until(lambda: not lp.syncing, 30), "Apply the Notification Center")
    sets = [c for c in open(calls).read().splitlines()[before:] if c.startswith("--set")]
    t.eq(sets, ["--set accent_tiles=off panel_width=480 tile_columns=5 toast_corner=top-left"], "ONE --set")
    lp.show_start.setChecked(True)
    lp.show_alttab.setChecked(True)
    spin(50)
    hidden.shot(os.path.join(SHOTS, "desktop-overlays-%s.png" % PASS), int(win.winId()))
    lp.show_alttab.setChecked(False)
    lp.show_start.setChecked(False)
    win.pages.setCurrentIndex(0)

    # ------------------------------------------------ icon look (Presets page)
    pp = win.presets_page
    win.pages.setCurrentIndex(1)
    t.ok(until(lambda: not pp.busy and pp.look_now is not None, 15), "the Icon look box read the look now")
    lc = pp.look_combos.get("apps")
    t.ok(lc is not None and lc.currentData() == "default", "Apps (test): the apps' own pictures in force")
    gi = lc.findData("gone")
    t.ok(not lc.model().item(gi).isEnabled(), "a variant whose set folder is missing cannot be chosen")
    t.ok("startbutton" in pp.look_combos and not pp.look_combos["startbutton"].isEnabled(),
         "a family whose app is not here is shown greyed")
    choices_before = dict(userlayer.user_choices())
    lc.setCurrentIndex(lc.findData("blue"))
    pp.apply_look()
    t.ok(until(lambda: not pp.busy and pp.look_now and pp.look_now.get("apps") == "blue", 20), "Apply icon look: blue")
    t.ok(userlayer.user_choices().get("calc.app", {}).get("source", "").endswith("Blue/app-calculator"),
         "calc.app now draws the set's picture")
    t.ok("Launcher icons" in pp.status.text(), "the result names the launcher icon step", pp.status.text())
    hidden.shot(os.path.join(SHOTS, "presets-iconlook-%s.png" % PASS), int(win.winId()))
    t.ok(pp.save_look("Blue icons") == "Blue icons", "Save as preset")
    t.ok(any("Blue icons" == pp.list.item(i).text() for i in range(pp.list.count())), "listed")
    pp.roll_back()
    t.ok(until(lambda: not pp.busy, 20), "Roll back the last apply")
    t.eq(userlayer.user_choices(), choices_before, "the icon file is as before the look")
    pp.read_look()
    t.ok(until(lambda: not pp.busy and pp.look_now and pp.look_now.get("apps") == lc.currentData() or
               (not pp.busy and pp.look_now and pp.look_now.get("apps") != "blue"), 15), "the box reads it again")
    win.pages.setCurrentIndex(0)

    # ------------------------------------------------ About dialog
    from PyQt6.QtWidgets import QApplication as _QApp   # noqa: E402
    from nfua_common.qt import about as _about   # noqa: E402
    about_seen = []

    def _accept_about():
        w = _QApp.activeModalWidget()
        if isinstance(w, _about.AboutDialog) and w.isVisible():
            about_seen.append((
                w.title_label.text(),
                w.version_label.text() if w.version_label else "",
                list(w.features_list),
                list(w.shortcuts_list),
            ))
            w.ok_button.click()

    QTimer.singleShot(80, _accept_about)
    win.actions["about"].trigger()
    spin(50)
    t.ok(len(about_seen) == 1, "Help > About opens shared AboutDialog", about_seen)
    if about_seen:
        t.eq(about_seen[0][0], "NFUA Studio", "AboutDialog title")
        t.eq([k for k, _d in about_seen[0][3]], ["Ctrl+F", "Ctrl+Z", "Ctrl+Y", "F5"],
             "AboutDialog lists verified Studio shortcuts")

    # ------------------------------------------------ the Claude gate
    os.environ["CLAUDE_TEST_GATE"] = "1"
    w2 = appmod.Studio()
    w2.run_dialog = answer
    n = len(seen)
    w2.show()
    spin(100)
    w2.select("alpha.glyph")
    t.ok(w2.gate_text and w2.banner.isVisible() and "automation session" in w2.banner.text(), "an automation session: read-only banner")
    t.ok(not w2.detail.change_btn.isEnabled() and not w2.actions["import"].isEnabled(), "changing controls are off")
    before = open(userlayer.user_file()).read()
    t.ok(not w2.pick_file(P["good.svg"]) and len(seen) == n, "Change icon does nothing (no dialog)")
    t.ok(w2.undo() == "" and open(userlayer.user_file()).read() == before, "Undo is refused, the file unchanged")
    p2 = w2.presets_page
    t.ok(not p2.apply_btn.isEnabled() and not p2.new_btn.isEnabled() and p2.export_btn.isEnabled(),
         "presets: Apply / New off, Export on (read only)")
    t.eq(p2.apply_current(), None, "Apply does nothing in a Claude session")
    l2 = w2.live_page
    t.ok(not l2.live.isEnabled() and not l2.save_btn.isEnabled(), "Desktop page: Live sync and Save off")
    t.eq(l2.sync(), None, "Apply to desktop does nothing in a Claude session")
    w2.close()
    del os.environ["CLAUDE_TEST_GATE"]

    # ------------------------------------------------ public Studio mode (dev=False)
    w_pub = appmod.Studio(dev=False)
    w_pub.run_dialog = answer
    w_pub.show()
    spin(100)
    tabs = [w_pub.pages.tabText(i).replace("&&", "&") for i in range(w_pub.pages.count())]
    t.eq(tabs, ["&Themes & Presets", "&Desktop & Bar", "&Icons"], "public Studio: 3 clean tabs", tabs)
    t.eq(w_pub.status()["page"], "presets", "public Studio opens on Themes & Presets")
    t.ok(not w_pub.banner.isVisible(), "public Studio hides internal manifest problems banner", w_pub.banner.text())
    t.ok("stand-in" not in w_pub.count.text() and "not assigned yet" not in w_pub.count.text(),
         "public Studio hides dev count strings", w_pub.count.text())
    w_pub.select("alpha.app")
    t.ok("Fluent" not in w_pub.detail.state.text() and "stand-in" not in w_pub.detail.state.text(),
         "public Studio hides dev/brand detail strings", w_pub.detail.state.text())
    t.ok(not w_pub.detail.guide.isVisible(), "public Studio hides dev guidelines table")
    w_pub.close()

    t.eq(W.real_unchanged(), [], "the real user's icon files were not touched")
finally:
    pass
from nfua_common import testing   # noqa: E402
testing.qt_exit(t)
