"""The Fonts folder and the Font Viewer on a private hidden screen (nfua_hidden with xfwm4), in
the fixture world. Qt events go to the app's own widgets; message boxes are answered by a timer
that presses their buttons. Pictures in shots/ (suffix = the look: dark / light).

    gui_test.py [dark|light]

Never touches :0, the real fonts, the real fontconfig folder or the real trash."""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
LOOK = sys.argv[1] if len(sys.argv) > 1 else "dark"
os.environ["NFUA_SHELL_THEME"] = LOOK

import fixture   # noqa: E402

W = os.environ["W"]
FX = fixture.build(W)
os.environ["NFUA_FONTMGR_DEBOUNCE_MS"] = "150"

from nfua_common import scale   # noqa: E402
scale.qt_scaling_off("nfua-fontmgr")

from PyQt6.QtCore import QMimeData, QPoint, QPointF, Qt, QTimer, QUrl   # noqa: E402
from PyQt6.QtGui import QDragEnterEvent, QDropEvent   # noqa: E402
from PyQt6.QtTest import QTest   # noqa: E402
from PyQt6.QtWidgets import QApplication   # noqa: E402

from nfua_common.testing.check import Checks   # noqa: E402

import app   # noqa: E402
import dialogs   # noqa: E402
import fontdb   # noqa: E402

t = Checks("gui-%s" % LOOK)
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)
qa, host = app.build(2.0)
ANSWERS = []          # (button key, picture name or None)
SEEN = []             # (title, text) of every box that was answered


def spin(s=0.2):
    end = time.time() + s
    while time.time() < end:
        qa.processEvents()
        time.sleep(0.01)


def wait(cond, s=8.0):
    end = time.time() + s
    while time.time() < end:
        qa.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return cond()


def shot(widget, name):
    spin(0.3)
    widget.grab().save(os.path.join(SHOTS, "fontmgr-%s-%s.png" % (name, LOOK)))


def answerer():
    if dialogs.OPEN and ANSWERS:
        box = dialogs.OPEN[-1]
        if not box.isVisible():
            return
        key, pic = ANSWERS.pop(0)
        SEEN.append((box.windowTitle(), box.label.text()))
        if pic:
            box.grab().save(os.path.join(SHOTS, "fontmgr-%s-%s.png" % (pic, LOOK)))
            if host.folder is not None and box.parent() is host.folder:
                composite(host.folder, box, pic + "-window")
        if key.startswith("toggle+") and box.check is not None:
            box.check.setChecked(not box.check.isChecked())
            key = key[len("toggle+"):]
        b = box.buttons.get(key)
        if b is None:
            box.reject()
        else:
            b.click()


def composite(win, box, name):
    """The window with the box over its middle, as on the screen."""
    from PyQt6.QtGui import QPainter
    win.tiles.doItemsLayout()
    win.details.doItemsLayout()
    img = win.grab().toImage()
    p = QPainter(img)
    bi = box.grab().toImage()
    p.drawImage(QPoint((img.width() - bi.width()) // 2, (img.height() - bi.height()) // 3), bi)
    p.end()
    img.save(os.path.join(SHOTS, "fontmgr-%s-%s.png" % (name, LOOK)))


timer = QTimer()
timer.setInterval(150)
timer.timeout.connect(answerer)
timer.start()


def names():
    return [host.folder.proxy.index(r, 0).data(Qt.ItemDataRole.UserRole).name
            for r in range(host.folder.proxy.rowCount())]


def select(name):
    f = host.folder
    f.select_names([name])
    spin(0.1)
    return f.selected_names() == [name]


# ------------------------------------------------------------------------------ sections
def opening():
    f = host.show_folder()
    t.ok(wait(lambda: f.isVisible()), "the Fonts folder opens")
    f.resize(1800, 1240)
    spin(0.5)
    t.eq(f.windowTitle(), "Fonts", "title Fonts")
    t.eq(names(), ["DejaVu Sans", "DejaVu Serif", "Lato", "Liberation Mono", "Noto Sans Thai"], "families as tiles, by name")
    t.ok("Appearance and Personalization" in f.address.text() and f.address.text().endswith("Fonts"), "address: Control Panel > Appearance and Personalization > Fonts")
    st = f.status()
    t.eq(st["view"], "icons", "Large icons by default")
    t.eq(st["commands"]["delete"], ["Delete", False], "Delete off without a selection")
    t.ok("charmap" not in st["links"], "no character map installed: 'Find a character' left out")
    t.ok({"home", "settings", "cleartype", "size"} <= set(st["links"]), "task links")
    t.ok("font smoothing off" in f.dsmooth.text(), "the window says which smoothing is shown")
    shot(f, "icons")
    select("Lato")
    t.ok(f.dname.text() == "Lato" and "Designed for:" in [k.text() for k, v in f.dfields], "details pane for Lato")
    shot(f, "icons-selected")


def sample_rendering():
    """The tiles are drawn the way this PC draws text: with smoothing off, hard pixels only."""
    from nfua_common.qt import crisp
    import icons
    face = host.folder.fams["Lato"].regular()
    img = icons.tile_pixmap(face, 144, False, False, 2.0).toImage()
    greys = crisp.grey_levels(img) if hasattr(crisp, "grey_levels") else None
    t.ok(greys is not None and greys <= 4, "tile sample: hard pixels (grey levels %s)" % greys)
    face2 = host.folder.fams["Noto Sans Thai"].regular()
    t.ok(icons.sample_for(face2) not in ("", "Abg"), "a Thai-only font shows Thai letters", icons.sample_for(face2))


def details_view():
    f = host.folder
    f.set_view("details")
    spin(0.3)
    t.eq(f.status()["view"], "details", "Details view")
    m = f.proxy
    hdr = [m.headerData(i, Qt.Orientation.Horizontal) for i in range(m.columnCount())]
    t.eq(hdr, ["Name", "Font style", "Show/hide", "Designed for", "Category", "Designer/foundry", "Font embeddability"], "the Details columns")
    row = names().index("Lato")
    texts = [m.index(row, c).data() for c in range(7)]
    t.eq(texts[1], "Regular; Italic; Bold; Bold Italic", "Lato's styles in one cell")
    t.ok("Latin" in texts[3] and texts[4] == "Text" and "Dziedzic" in texts[5] and texts[6] == "Installable", "designed for, category, designer, embedding", texts)
    with open(os.environ["NFUA_FONTMGR_CONFIG"]) as fh:
        t.eq(json.load(fh).get("view"), "details", "the view is saved")
    f.details.sortByColumn(0, Qt.SortOrder.DescendingOrder)
    spin(0.2)
    t.eq(names()[0], "Noto Sans Thai", "sorting by Name, descending")
    f.details.sortByColumn(0, Qt.SortOrder.AscendingOrder)
    select("Lato")
    shot(f, "details")
    f.set_view("icons")


def family_and_search():
    f = host.folder
    f.search.setText("dejavu")
    spin(0.3)
    t.eq(names(), ["DejaVu Sans", "DejaVu Serif"], "search filters the families")
    t.eq(f.count.text(), "2 items", "item count follows the search")
    f.search.setText("bold italic")
    spin(0.2)
    t.eq(names(), ["Lato"], "search also matches style names")
    f.search.clear()
    spin(0.2)
    idx = f.proxy.index(names().index("Lato"), 0)
    f.open_index(idx)
    spin(0.3)
    t.eq(f.level, "Lato", "double-click on a family opens it")
    t.eq(names(), ["Lato", "Lato Italic", "Lato Bold", "Lato Bold Italic"], "a family's styles, face names")
    t.ok(f.address.text().endswith("Fonts  ›  Lato"), "address shows the family")
    t.ok(f.nav["back"].isEnabled(), "Back is on inside a family")
    select("Lato Bold")
    shot(f, "family")
    QTest.keyClick(f.tiles, Qt.Key.Key_Backspace)
    spin(0.2)
    t.eq(f.level, None, "Backspace goes back to all fonts")
    f.go_forward()
    spin(0.2)
    t.eq(f.level, "Lato", "Forward returns to Lato")
    f.go_up()
    spin(0.2)
    t.ok(f.level is None and f.selected_names() == ["Lato"], "Up: all fonts, Lato selected")


def preview():
    f = host.folder
    select("Liberation Mono")
    f.preview()
    t.ok(wait(lambda: len(host.viewers) == 1), "Preview opens a Font Viewer")
    v = host.viewers[0]
    st = v.status()
    t.eq(st["face"], "Liberation Mono", "the viewer shows Liberation Mono")
    t.ok(not st["install_enabled"] and st["state"] == "Installed", "an installed font: Install greyed out")
    sized = [ln for ln in v.sheet.lines if ln[0] == "sized"]
    t.eq([ln[6] for ln in sized], ["12", "18", "24", "36", "48", "60", "72"], "samples at 12 to 72 pt")
    t.eq(sized[0][2].pixelSize(), 32, "12 pt = 32 device px at 200 %")
    t.eq(sized[-1][2].pixelSize(), 192, "72 pt = 192 device px at 200 %")
    t.ok(any("The quick brown fox jumps over the lazy dog." in (ln[1] or "") for ln in sized), "the pangram")
    t.ok(any("abcdefghijklmnopqrstuvwxyz" == ln[1] for ln in v.sheet.lines), "the alphabet")
    t.ok(any("font smoothing off" in (ln[1] or "") for ln in v.sheet.lines), "the viewer names the smoothing mode")
    v.close()
    spin(0.2)
    t.eq(len(host.viewers), 0, "the viewer closes")
    select("Lato")
    f.preview()
    t.ok(wait(lambda: len(host.viewers) == 4), "Preview on a family: one viewer per style (4)")
    for v in list(host.viewers):
        v.close()
    spin(0.2)


def hide_show():
    f = host.folder
    select("DejaVu Serif")
    t.eq(f.cmd["hide"].text(), "Hide", "button says Hide")
    f.cmd["hide"].click()
    spin(0.3)
    t.ok(fontdb.hidden_files(), "the hidden list has the file")
    t.ok(f.selected_names() == ["DejaVu Serif"] and f.cmd["hide"].text() == "Show", "still selected, button says Show")
    e = f.selected_entries()[0]
    t.ok(e.hidden and f.model.texts(e)[2] == "Hide", "Show/hide column says Hide")
    t.ok(f.note.isVisible() and "programs started from now on" in f.note.text(), "a plain note about what hiding does")
    shot(f, "hidden")
    f.cmd["hide"].click()
    spin(0.3)
    t.eq(fontdb.hidden_files(), [], "Show: nothing hidden")
    select("Lato")
    ANSWERS.append(("no", "hide-ui-font"))
    f.cmd["hide"].click()
    spin(0.5)
    t.ok(SEEN and SEEN[-1][0] == "Hide Font" and "shell" in SEEN[-1][1], "hiding Lato (the shell's font) asks first")
    t.eq(fontdb.hidden_files(), [], "answered No: Lato stays shown")


def refused_delete():
    f = host.folder
    select("Lato")
    ANSWERS.append(("ok", "delete-refused"))
    f.cmd["delete"].click()
    spin(0.6)
    t.ok(SEEN and SEEN[-1][0] == "Delete Font", "a message box for a system font")
    la = f.last_action
    t.ok(la and la[0] == "delete-refused" and la[2] == ["fonts-lato"], "refused, the package named", la)
    t.ok(os.path.exists(os.path.join(FX["sys"], "Lato-Regular.ttf")), "the system file is untouched")


def drop(paths):
    f = host.folder
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(p) for p in paths])
    pos = f.tiles.mapTo(f, f.tiles.rect().center())
    enter = QDragEnterEvent(pos, Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(f, enter)
    accepted = enter.isAccepted()
    ev = QDropEvent(QPointF(pos), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(f, ev)
    return accepted


def drop_install():
    f = host.folder
    dl = FX["downloads"]
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(os.path.join(dl, "readme.txt"))])
    e = QDragEnterEvent(QPoint(50, 50), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(f, e)
    t.ok(not e.isAccepted(), "a text file is not taken")
    paths = [os.path.join(dl, n) for n in ("LiberationSerif-Regular.ttf", "LiberationSerif-Bold.ttf",
                                           "LiberationSerif-Italic.ttf", "DejaVuSans.ttf", "pack")]
    ANSWERS.append(("skip", "install-duplicate"))       # DejaVu Sans is a system font: No
    t.ok(drop(paths), "font files and a folder are taken by drag and drop")
    t.ok(wait(lambda: f.drops == 1), "the drop arrived")
    t.ok(wait(lambda: f.last_action and f.last_action[0] == "installed", 20), "installed", f.last_action)
    res = dict(f.last_action[1]) if f.last_action else {}
    t.eq(res.get("DejaVuSans.ttf"), "skipped", "the system duplicate: No = skipped")
    t.eq(sorted(v for k, v in res.items() if k != "DejaVuSans.ttf"), ["installed"] * 5, "5 files installed")
    t.ok(SEEN and SEEN[-1][0] == "Font Already Installed" and "fonts-dejavu-core" in SEEN[-1][1], "the duplicate question names the package", SEEN[-1:])
    t.ok("Liberation Serif" in names() and "Liberation Sans" in names(), "the list shows the new families")
    t.eq(sorted(f.selected_names()), ["Liberation Sans", "Liberation Serif"], "the new families are selected")
    t.ok(os.path.isfile(os.path.join(FX["user"], "Liberation Serif", "LiberationSerif-Bold.ttf")), "copied to ~/.local/share/fonts/Liberation Serif/")
    t.ok("Installed:" in f.note.text(), "a note says what was installed", f.note.text())
    shot(f, "installed")
    # drop the same again: your own copy -> Replace? Yes for all
    ANSWERS.append(("replace", None))
    drop([os.path.join(dl, "LiberationSerif-Regular.ttf")])
    t.ok(wait(lambda: f.drops == 2 and not f.installing and f.last_action[0] == "installed"
              and dict(f.last_action[1]).get("LiberationSerif-Regular.ttf") == "replaced", 20), "dropping it again: Yes = replaced", f.last_action)
    t.ok("Do you want to replace it?" in SEEN[-1][1], "the replace question", SEEN[-1])
    # an invalid file
    ANSWERS.append(("ok", "install-invalid"))
    drop([os.path.join(dl, "broken.ttf")])
    t.ok(wait(lambda: f.drops == 3 and not f.installing and len(SEEN) and "valid font" in SEEN[-1][1], 20), "a broken file: 'does not appear to be a valid font'", SEEN[-1:])


def delete_user_font():
    f = host.folder
    select("Liberation Serif")
    t.eq(f.cmd["delete"].isEnabled(), True, "Delete on for your own font")
    ANSWERS.append(("yes", "delete-confirm"))
    f.cmd["delete"].click()
    t.ok(wait(lambda: "Liberation Serif" not in names(), 10), "deleted: gone from the list")
    t.ok("Recycle Bin" in SEEN[-1][1], "the confirmation says Recycle Bin", SEEN[-1])
    t.ok(any(n.startswith("LiberationSerif") for n in os.listdir(os.path.join(fontdb.trash_dir(), "files"))), "the files are in the trash")


def viewer_install():
    src = os.path.join(FX["downloads"], "NotoSansArmenian-Regular.ttf")
    v = host.open_viewer(src)
    t.ok(wait(lambda: v.isVisible()), "the viewer opens a font file that is not installed")
    st = v.status()
    t.ok(st["install_enabled"] and st["state"] == "Not installed", "Install is on", st)
    t.ok(any(ln[0] == "sized" and "Ա" <= (ln[1] or " ")[0] <= "֏" for ln in v.sheet.lines), "an Armenian font shows Armenian samples")
    v.resize(1520, 1280)
    shot(v, "viewer-armenian")
    v.install_btn.click()
    t.ok(wait(lambda: v.status()["installs"] == 1, 20), "Install pressed: installed")
    t.ok(not v.install_btn.isEnabled() and v.status()["state"] == "Installed", "Install greys out")
    t.ok(wait(lambda: "Noto Sans Armenian" in names(), 5), "the open folder lists it at once")
    v.close()
    v2 = host.open_viewer(os.path.join(FX["sys"], "Lato-Regular.ttf"))
    v2.resize(1520, 1280)
    shot(v2, "viewer")
    v2.close()
    spin(0.2)


def outside_change():
    """A font installed by the command line while the window is open: the list follows."""
    import subprocess
    r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--install",
                        os.path.join(FX["downloads"], "LiberationSerif-Italic.ttf")], capture_output=True, text=True)
    t.eq(r.returncode, 0, "--install from outside", r.stderr)
    t.ok(wait(lambda: "Liberation Serif" in names(), 10), "the open folder follows (watcher)")


def task_links():
    f = host.folder
    logp = os.environ["NFUA_FONTMGR_LAUNCH_LOG"]
    f.links["size"].click()
    f.links["home"].click()
    spin(0.2)
    with open(logp) as fh:
        calls = [json.loads(x) for x in fh]
    t.ok(["nfua-settings", "--page", "display"] in calls, "Change font size -> Settings > Display")
    t.ok(["nfua-settings", "--page", "control"] in calls, "Control Panel Home -> Control Panel")
    # Adjust text smoothing: the command missing -> plain words + Open Settings, never a dead end
    os.environ.pop("NFUA_FONTMGR_STANDIN_NFUA_FONTS", None)
    ANSWERS.append(("settings", "cleartype-missing"))
    f.links["cleartype"].click()
    spin(0.5)
    t.ok(SEEN and SEEN[-1][0] == "Adjust text smoothing" and "not installed" in SEEN[-1][1],
         "smoothing: a missing nfua-fonts is said in plain words", SEEN[-1:])
    with open(logp) as fh:
        t.ok(["nfua-settings", "--page", "fonts"] in [json.loads(x) for x in fh],
             "smoothing: Open Settings -> Settings > Personalization > Fonts")
    # a stand-in nfua-fonts (never the real one): state off, switch on, report shown
    state = os.path.join(os.environ["W"], "smooth-state")
    calls_f = os.path.join(os.environ["W"], "nfua-fonts-calls")
    stand = os.path.join(os.environ["W"], "nfua-fonts")
    with open(state, "w") as fh:
        fh.write("off")
    with open(stand, "w") as fh:
        fh.write("#!%s\nimport json, sys\nst, log = %r, %r\n"
                 "open(log, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
                 "if sys.argv[1:2] == ['--status']:\n"
                 "    print(json.dumps({'setting': {'smoothing': open(st).read().strip()}}))\n"
                 "elif sys.argv[1:2] == ['--smoothing']:\n"
                 "    open(st, 'w').write(sys.argv[2]); print('fontconfig: antialias ' + sys.argv[2])\n"
                 "else:\n    sys.exit(2)\n" % (sys.executable, state, calls_f))
    os.chmod(stand, 0o755)
    os.environ["NFUA_FONTMGR_STANDIN_NFUA_FONTS"] = stand
    ANSWERS.append(("cancel", "cleartype"))
    f.links["cleartype"].click()
    spin(0.5)
    t.ok(SEEN[-1][0] == "Adjust text smoothing" and f.last_action == ("cleartype", "cancel"), "smoothing: Cancel changes nothing")
    ANSWERS.append(("toggle+ok", None))
    ANSWERS.append(("ok", "cleartype-done"))
    f.links["cleartype"].click()
    spin(0.8)
    with open(calls_f) as fh:
        calls2 = fh.read().split("\n")
    t.ok("--smoothing on" in calls2, "smoothing: ticking the box runs nfua-fonts --smoothing on", calls2)
    t.ok(SEEN[-1][1].startswith("Font smoothing is now on") and f.last_action == ("cleartype", "on"),
         "smoothing: says what changed", SEEN[-1:])
    ANSWERS.append(("ok", None))
    f.links["cleartype"].click()
    spin(0.5)
    t.eq(f.last_action, ("cleartype", "unchanged"), "smoothing: OK without a change runs nothing")
    os.environ.pop("NFUA_FONTMGR_STANDIN_NFUA_FONTS", None)
    # every other link and the pane: Personalization, Text Services
    f.links["personal"].click()
    f.links["language"].click()
    spin(0.2)
    with open(logp) as fh:
        calls = [json.loads(x) for x in fh]
    t.ok(["nfua-settings", "--page", "colours"] in calls and ["nfua-settings", "--page", "language"] in calls,
         "See also links -> Settings pages")
    fontdb.hide([os.path.join(FX["sys"], "DejaVuSerif.ttf")])
    ANSWERS.append(("restore", "font-settings"))
    f.links["settings"].click()
    spin(0.6)
    t.eq(fontdb.hidden_files(), [], "Font settings > Restore default font settings shows every font")


def address():
    f = host.folder
    logp = os.environ["NFUA_FONTMGR_LAUNCH_LOG"]
    f.navigate(None)
    spin(0.2)
    t.eq([b.text() for b in f.address.buttons], ["Control Panel", "Appearance and Personalization", "Fonts"], "address: three path segments")
    f.address.buttons[1].click()
    f.address.buttons[0].click()
    spin(0.2)
    with open(logp) as fh:
        calls = [json.loads(x) for x in fh]
    t.ok(["nfua-settings", "--control", "appearance"] in calls, "segment Appearance and Personalization -> its Control Panel page")
    t.ok(calls[-1] == ["nfua-settings", "--page", "control"], "segment Control Panel -> Control Panel")
    f.address.edit()
    spin(0.1)
    t.ok(f.address.editing() and f.address.field.text() == "Control Panel\\Appearance and Personalization\\Fonts", "a click on the bar shows the path to type")
    f.address.field.setText("lato")
    QTest.keyClick(f.address.field, Qt.Key.Key_Return)
    spin(0.3)
    t.eq(f.level, "Lato", "typing a family name opens it")
    t.eq([b.text() for b in f.address.buttons][-1], "Lato", "address: the family as a fourth segment")
    f.address.buttons[2].click()
    spin(0.2)
    t.eq(f.level, None, "segment Fonts -> all fonts")
    t.ok(f.nav["down"].isEnabled(), "Recent locations is on after moving")
    os.environ["NFUA_FONTMGR_NO_MENU"] = "1"
    f.recent_menu()
    t.ok("Lato" in f.last_menu, "Recent locations lists Lato", f.last_menu)
    # X3 (wave B2): a family whose name holds "&" stays that text in Recent locations and the address bar
    f.fams["Tom & Jerry"] = f.fams["Lato"]
    f.history.append(("Tom & Jerry", ""))
    f.recent_menu()
    t.ok("Tom && Jerry" in f.last_menu, "X3 Recent locations: 'Tom & Jerry' keeps its & (escaped)", f.last_menu)
    f.history.pop()
    del f.fams["Tom & Jerry"]
    crumbs = list(f.address.crumbs)
    f.address.set_crumbs(crumbs + ["Tom & Jerry"])
    t.eq(f.address.buttons[-1].text(), "Tom && Jerry", "X3 address bar: a family segment keeps its &")
    f.address.set_crumbs(crumbs)
    f.go_typed("Control Panel\\Appearance and Personalization\\Fonts\\Lato")
    spin(0.2)
    t.eq(f.level, "Lato", "typing the full path of a family")
    f.go_typed("shell:fonts")
    spin(0.2)
    t.eq(f.level, None, "shell:fonts -> all fonts")
    f.go_typed(os.environ["W"])
    spin(0.2)
    with open(logp) as fh:
        calls = [json.loads(x) for x in fh]
    t.ok(calls[-1] == ["nfua-explorer", os.environ["W"]], "typing a folder opens it in the Explorer")
    ANSWERS.append(("ok", None))
    t.ok(f.go_typed("no such place 123") is False and "Can't find" in SEEN[-1][1], "an unknown place: Can't find")
    f.go_up()
    spin(0.2)
    with open(logp) as fh:
        calls = [json.loads(x) for x in fh]
    t.ok(calls[-1] == ["nfua-settings", "--control", "appearance"], "Up from Fonts -> Appearance and Personalization")
    f.search.setText("lato")
    spin(0.2)
    t.ok(names() and all("lato" in n.lower() for n in names()), "the search box filters")
    f.search.clear()
    spin(0.2)


def context_menu_reset():
    f = host.folder
    f.navigate(None)
    spin(0.2)
    idx = f.proxy.index(names().index("Lato"), 0)
    pos = f.tiles.visualRect(idx).center()
    m = f.context_menu(f.tiles, pos)
    t.ok(m is not None, "context menu opens on a family tile")
    open_act = next((a for a in m.actions() if a.text() == "&Open"), None)
    t.ok(open_act is not None, "context menu has Open action for multi-face family")
    saved_rows = list(f.model.rows)
    f.model.set_rows([])
    spin(0.1)
    open_act.trigger()
    spin(0.1)
    t.eq(f.level, None, "AUD-24: Open after model reset safely ignores stale index")
    for act in m.actions():
        if act.text() in ("Pre&view", "P&roperties"):
            act.trigger()
    m.close()
    spin(0.1)
    t.eq(len(host.viewers), 0, "AUD-24: sibling actions after model reset open nothing")
    f.model.set_rows(saved_rows)
    f.show_level()
    spin(0.2)
    idx2 = f.proxy.index(names().index("Lato"), 0)
    m2 = f.context_menu(f.tiles, f.tiles.visualRect(idx2).center())
    open_act2 = next(a for a in m2.actions() if a.text() == "&Open")
    open_act2.trigger()
    m2.close()
    spin(0.2)
    t.eq(f.level, "Lato", "context menu Open enters family when index is still valid")
    f.go_up()
    spin(0.2)


def socket():
    from nfua_common import instance
    from nfua_common.qt.instance import QtLineServer
    server = QtLineServer(app.SOCK, app.command_handler(host), parent=qa)
    server.listen()
    import subprocess
    import threading
    out = {}

    def ask():
        out["st"] = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--status"], capture_output=True, text=True).stdout
        out["view"] = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--view",
                                      os.path.join(FX["sys"], "DejaVuSans.ttf")], capture_output=True, text=True).returncode
    th = threading.Thread(target=ask)
    th.start()
    while th.is_alive():
        spin(0.05)
    st = json.loads(out["st"])
    t.ok(st.get("running") and st.get("folder", {}).get("visible"), "--status of the running window", out["st"][:200])
    t.eq(st.get("font_smoothing"), "off", "--status: font smoothing")
    t.eq(out["view"], 0, "--view hands the file to the running copy")
    t.ok(wait(lambda: any(v.path.endswith("DejaVuSans.ttf") for v in host.viewers)), "a viewer opened in the running copy")
    for v in list(host.viewers):
        v.close()
    server.close()
    del instance


for fn in (opening, sample_rendering, details_view, family_and_search, preview, hide_show,
           refused_delete, drop_install, delete_user_font, viewer_install, outside_change,
           task_links, address, context_menu_reset, socket):
    t.section(fn)
t.eq(ANSWERS, [], "every expected message box came")
real_conf = os.path.join(fixture.REAL_HOME, ".config", "fontconfig", "conf.d", fontdb.HIDDEN_NAME)
t.ok(not os.path.exists(real_conf), "the real fontconfig folder has no hidden list")
from nfua_common import testing   # noqa: E402
testing.qt_exit(t)                # windows deleted while the app stands, then os._exit: no PyQt teardown
