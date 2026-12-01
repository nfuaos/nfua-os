"""The window on a private hidden screen, inside tests/sandbox.sh (private xfconfd with channel
copies, private dconf-service, stand-in app CLIs).

    gui_test.py dark|light    everything in that look (pinned), screenshots at 200 % in shots/
    gui_test.py live          the mode from a PRIVATE theme file, changed while the window is open
Never touches :0, the real settings or the real theme file. Message boxes and edit boxes are
answered by timers that find the open dialog (the real exec() paths run)."""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0") or "/run/user/" in os.environ.get("DBUS_SESSION_BUS_ADDRESS", "/run/user/"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
PASS = sys.argv[1] if len(sys.argv) > 1 else "dark"
W = os.environ["W"]
os.environ["NFUA_REGEDIT_JOURNAL"] = os.path.join(W, "gui-journal.jsonl")
THEME = os.path.join(W, "theme-%s.json" % PASS)
if PASS == "live":
    with open(THEME, "w") as f:
        json.dump({"apps": "dark", "shell": "dark"}, f)
    os.environ["NFUA_SHELL_THEME"] = ""
    os.environ["NFUA_SHELL_THEME_FILE"] = THEME
else:
    os.environ["NFUA_SHELL_THEME"] = PASS

from nfua_common import scale, theme   # noqa: E402
scale.qt_scaling_off("nfua-regedit")

from PyQt6.QtCore import QEventLoop, Qt, QTimer   # noqa: E402
from PyQt6.QtTest import QTest   # noqa: E402
from PyQt6.QtWidgets import QApplication, QDialog   # noqa: E402

from nfua_common.testing.check import Checks   # noqa: E402

import app   # noqa: E402
import dialogs   # noqa: E402
import registry as R   # noqa: E402
import values as V   # noqa: E402

t = Checks("gui-" + PASS)
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)
XF = (R.HKCU, "Software", "Xfce")
TT = XF + ("regedit-test", "types")
GEN = XF + ("xfwm4", "general")
APPS = (R.HKCU, "Software", "NFUA")


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return cond()


SEEN = []


def when_dialog(act, kind=QDialog, seconds=60.0):
    """Once a dialog of `kind` is the active modal one, call act(dialog). Returns nothing; the
    dialog's text is recorded in SEEN."""
    end = time.monotonic() + seconds

    def poll():
        w = QApplication.activeModalWidget()
        if isinstance(w, kind) and w.isVisible():
            SEEN.append((type(w).__name__, getattr(w, "text", w.windowTitle())))
            act(w)
            return
        if time.monotonic() < end:
            QTimer.singleShot(40, poll)
    QTimer.singleShot(40, poll)


ENTER = []


def press_enter():
    """Press Enter in the next message box, the way a user would (audit E3): notes which button had
    the focus and which was the default, then sends the key to the focused widget."""
    def act(m):
        fw = m.focusWidget()
        ENTER.append((fw.text() if hasattr(fw, "text") else None,
                      [a for a, b in m.button.items() if b.isDefault()]))
        QTest.keyClick(fw or m, Qt.Key.Key_Return)
    when_dialog(act, dialogs.Message)


def click(word):
    """Click a message box button for real (QPushButton.click: the clicked(bool) signal), not _done()."""
    when_dialog(lambda m: m.button[word].click(), dialogs.Message)


def answer(word, shot_name=None):
    def act(m):
        if shot_name:
            shot_screen(shot_name, m)
        m._done(word)
    when_dialog(act, dialogs.Message)


def rows():
    v = win.vals
    return [tuple(v.topLevelItem(i).text(c) for c in range(3)) for i in range(v.topLevelItemCount())]


def row(name):
    for r in rows():
        if r[0] == name:
            return r
    return None


def shot(name, widget=None):
    spin(150)
    p = os.path.join(SHOTS, "regedit-%s-%s.png" % (app.MODE["now"], name))
    t.ok((widget or win).grab().save(p), "screenshot %s" % os.path.basename(p))


def shot_screen(name, dlg):
    """The window with a dialog over it, as on screen (private Xvfb)."""
    spin(200)
    r = win.frameGeometry().united(dlg.frameGeometry())
    img = QApplication.primaryScreen().grabWindow(0, r.x(), r.y(), r.width(), r.height())
    p = os.path.join(SHOTS, "regedit-%s-%s.png" % (app.MODE["now"], name))
    t.ok(img.save(p), "screenshot %s" % os.path.basename(p))


qa, win = app.build(scale_factor=2)
win.show()
t.ok(until(lambda: win.isVisible()), "window up")
win.move(win.look.px(40), win.look.px(30))
win.resize(win.look.px(980), win.look.px(600))
win.split.setSizes([win.look.px(330), win.look.px(650)])
spin(200)


def check_colours(mode):
    c = app.C
    t.eq(app.MODE["now"], mode, "look in force: %s" % mode)
    t.eq(win.status()["theme"], mode, "--status theme %s" % mode)
    for fg, bg, what in (("table_text", "table", "list text"), ("text", "window", "menu text"),
                         ("text", "address", "address bar"), ("field_text", "field", "edit boxes"),
                         ("text_dim", "table", "column headers"), ("text", "status", "status bar")):
        r = theme.contrast(c[fg], c[bg])
        t.ok(r >= 4.5, "%s: %s contrast %.1f >= 4.5" % (mode, what, r))
    img = win.grab().toImage()
    pt = win.vals.mapTo(win, win.vals.rect().bottomRight())
    t.eq(img.pixelColor(pt.x() - win.look.px(20), pt.y() - win.look.px(8)).name(), c["table"],
         "%s: the value list is painted in its colour" % mode)


def s_layout():
    t.eq([a.text() for a in win.menuBar().actions()], ["&File", "&Edit", "&View", "F&avorites", "&Help"],
         "menus File Edit View Favorites Help")
    t.eq(win.root.text(0), "Computer", "root: Computer")
    t.eq([win.root.child(i).text(0) for i in range(win.root.childCount())], [R.HKCU, R.HKLM], "two hives")
    t.eq([win.vals.headerItem().text(i) for i in range(3)], ["Name", "Type", "Data"], "Name / Type / Data")
    new = [a.text() for a in win.new_menu.actions() if a.text()]
    t.eq(new[:7], ["&Key", "&String Value", "&Binary Value", "&DWORD (32-bit) Value", "&QWORD (64-bit) Value",
                   "&Multi-String Value", "&Expandable String Value"], "Edit > New as in regedit")
    t.ok(not win.actions["new_binary"].isEnabled() and not win.actions["modifybin"].isEnabled()
         and not win.actions["loadhive"].isEnabled(), "binary data and hives greyed")
    t.eq(win.address.isVisible(), True, "address bar shown")


def s_tree():
    t.ok(win.go(GEN), "go to xfwm4\\general")
    t.eq(win.current_path(), GEN, "current key")
    t.eq(win.address.text(), "Computer\\HKEY_CURRENT_USER\\Software\\Xfce\\xfwm4\\general", "address bar shows the path")
    t.eq(rows()[0], ("(Default)", "REG_SZ", "(value not set)"), "(Default) row first")
    t.eq(row("use_compositing"), ("use_compositing", "REG_DWORD", "0x00000000 (0)"), "compositor value shown (copy)")
    t.ok(row("theme") and row("theme")[1] == "REG_SZ", "theme REG_SZ")
    it = win.select_value("use_compositing")
    t.ok("Protected" in it.toolTip(0) and "boolean" in it.toolTip(0), "tooltip: boolean + protected")
    win.items[XF + ("xfwm4",)].setExpanded(True)
    win.tree.setFocus()
    win.select_value("theme")
    check_colours(app.MODE["now"])
    shot("xfwm4")
    win.address.setText("hkcu/software/XFCE/regedit-test/types")
    t.ok(win.address_go() and win.current_path() == TT, "address bar: abbreviation, / and case")
    win.address.setText("HKCU\\Software\\Xfce\\regedit-test\\nosuch")
    t.ok(not win.address_go() and win.current_path() == XF + ("regedit-test",)
         and "Cannot find nosuch" in win.status_label.text(), "address bar: missing key -> nearest + note")
    win.go(TT)
    t.eq(row("a_double")[1:], ("REG_SZ (double)", "1.25"), "double as REG_SZ (double)")
    t.eq(row("mixed")[1], "REG_MULTI_SZ", "mixed array as REG_MULTI_SZ")
    t.eq(row("a_uint64")[1:], ("REG_QWORD", "0xf9ccd8a1c5080000 (18000000000000000000)"), "uint64 as REG_QWORD")


def s_modify():
    win.go(TT)
    dlg = win.edit_dialog("an_int")
    t.ok(isinstance(dlg, dialogs.EditValue) and dlg.windowTitle() == "Edit DWORD (32-bit) Value", "Edit DWORD box")
    t.eq((dlg.data.text(), dlg.hex.isChecked()), ("fffffffb", True), "shows hex of -5")
    dlg.dec.setChecked(True)
    t.eq(dlg.data.text(), "-5", "Decimal shows -5")
    dlg.close()
    # the real path: double-click -> box -> OK
    win.select_value("an_int")

    def edit(d):
        d.dec.setChecked(True)
        d.data.setText("1234")
        shot_screen("modify-dword", d)
        d.ok()
    when_dialog(edit, dialogs.EditValue)
    t.ok(win.modify("an_int"), "Modify (exec) returns done")
    t.eq(row("an_int")[2], "0x000004d2 (1234)", "new value shown")
    t.eq(win.reg.xfconf.read_one(("regedit-test", "types"), "an_int"), V.Val.new("i", 1234), "... and in xfconfd")
    # a bad value: the box stays open with a message
    when_dialog(lambda d: (d.data.setText("99999999999"), answer("ok"), d.ok(),
                           QTimer.singleShot(400, d.reject)), dialogs.EditValue)
    t.ok(not win.modify("an_int"), "a too big DWORD is refused")
    t.ok(any("between" in str(s[1]) for s in SEEN), "... with the range message")
    # bool
    when_dialog(lambda d: (t.ok("boolean" in d.findChild(type(win.status_label), "note").text(), "bool box says boolean"),
                           d.data.setText("0"), d.ok()), dialogs.EditValue)
    win.modify("a_bool")
    t.eq(row("a_bool")[2], "0x00000000 (0)", "bool set to 0")
    # string, double, multi
    when_dialog(lambda d: (d.data.setText("edited"), d.ok()), dialogs.EditValue)
    win.modify("a_string")
    t.eq(row("a_string")[2], "edited", "string edited")
    when_dialog(lambda d: (d.data.setText("2.5"), d.ok()), dialogs.EditValue)
    win.modify("a_double")
    t.eq(row("a_double")[2], "2.5", "double edited")
    when_dialog(lambda d: (t.eq(d.windowTitle(), "Edit Multi-String", "Edit Multi-String box"),
                           d.data.setPlainText("one\ntwo\nthree"), d.ok()), dialogs.EditValue)
    win.modify("strings")
    t.eq(row("strings")[2], "one two three", "multi-string edited")
    answer("ok")
    t.ok(not win.modify("mixed") and "cannot be edited" in SEEN[-1][1], "mixed array: read-only message")


RED = []


def answer_red(word, typed=None, shot_name=None):
    """Answer the next message box, noting how it looked: (kind, confirm word, Yes enabled
    before typing, Export offered, Yes enabled after typing)."""
    def act(m):
        yes = m.button.get("yes")
        before = yes.isEnabled() if yes is not None else None
        if typed is not None and m.typed is not None:
            m.typed.setText(typed)
        RED.append((m.kind, m.confirm_word, before, "export" in m.button, yes.isEnabled() if yes is not None else None))
        if shot_name:
            shot_screen(shot_name, m)
        m._done(word)
    when_dialog(act, dialogs.Message)


def s_guards():
    win.go(GEN)
    xf = win.reg.xfconf
    t.ok(win.edit_dialog("use_compositing") is not None, "compositor: the edit box opens (no hard lock)")
    # critical: red, typed confirmation, Export key first offered
    answer_red("no", typed="use_compositin")
    t.ok(not win.commit_value("use_compositing", V.Val.new("b", True)), "compositor: No = not changed")
    kind, word, before, export, after = RED[-1]
    t.ok(kind == "danger" and word == "use_compositing" and export, "... red warning, typed word, Export key first", RED[-1])
    t.ok(before is False and after is False, "... Yes stays disabled until the exact word is typed", RED[-1])
    t.ok("break this PC" in SEEN[-1][1], "... says what it can do", SEEN[-1][1])
    t.eq(row("use_compositing")[2], "0x00000000 (0)", "... value unchanged")
    answer_red("yes", typed="use_compositing", shot_name="guard-red-typed")
    t.ok(win.commit_value("use_compositing", V.Val.new("b", True)), "typed + Yes: changed (sandbox copy)")
    t.ok(RED[-1][4] is True, "... Yes enabled after typing the word")
    t.ok(xf.read_one(("xfwm4", "general"), "use_compositing") == V.Val.new("b", True), "... in the store")
    answer_red("yes", typed="use_compositing")
    t.ok(win.undo_last() is not None, "Undo of the protected change: red warning again, then undone")
    t.ok(RED[-1][0] == "danger" and RED[-1][1] == "use_compositing", "... with the typed confirmation", RED[-1])
    t.ok(xf.read_one(("xfwm4", "general"), "use_compositing") == V.Val.new("b", False), "... back to off")
    # danger: red, Yes / No, No is the default
    path = XF + ("xfce4-keyboard-shortcuts", "xfwm4", "custom")
    t.ok(win.go(path), "shortcuts key (sandbox copy)")
    names = [r[0] for r in rows()[1:]]
    t.ok(names, "shortcut values present", names[:3])
    target = names[0]
    old = row(target)[2]
    answer_red("no", shot_name="guard-red")
    when_dialog(lambda d: (d.data.setText("maximize_window_key"), d.ok()), dialogs.EditValue)
    win.modify(target)
    t.ok(RED[-1][0] == "danger" and RED[-1][1] is None and RED[-1][2] is True and RED[-1][3],
         "shortcut: red warning, Yes / No, Export key first", RED[-1])
    t.eq(row(target)[2], old, "No = nothing changed")
    # warn (yellow): xfwm4 theme
    win.go(GEN)
    answer("no", "guard-warning")
    t.ok(not win.commit_value("theme", V.Val.new("s", "Other")), "theme: yellow 'are you sure?', No")
    t.ok("are you sure" in SEEN[-1][1], "... are you sure?", SEEN[-1][1])
    # deleting a critical key: red + typed key name
    answer_red("no", typed="displays")
    t.ok(not win.delete_key(XF + ("displays",)), "delete displays: red warning, No")
    t.ok(RED[-1][0] == "danger" and RED[-1][1] == "displays" and RED[-1][4] is True, "... typed key name", RED[-1])
    t.ok(win.reg.exists(XF + ("displays",)), "displays still there")


def s_new_rename_delete():
    key = XF + ("regedit-test",)
    win.go(key)
    win.tree.setFocus()
    p = win.new_key()
    t.eq(p, key + ("New_Key_1",), "New Key -> New_Key_1, in rename mode")
    t.ok(win.tree.isPersistentEditorOpen(win.items[p]) or win._renaming is not None, "rename editor open")
    win.items[p].setText(0, "fresh")
    spin(150)
    t.eq(win.current_path(), key + ("fresh",), "key renamed in place")
    win.vals.setFocus()
    name = win.new_value("dword", "i")
    t.eq(name, "New_Value_1", "New DWORD -> New_Value_1")
    it = win.select_value("New_Value_1")
    win._renaming = ("value", win.current_path(), "New_Value_1")
    it.setText(0, "count")
    spin(150)
    t.ok(row("count") and row("count")[1] == "REG_DWORD", "value renamed in place")
    t.ok(win.reg.xfconf.read_one(("regedit-test", "fresh"), "count") is not None, "key now real in xfconfd")
    # delete value: Enter in the question deletes nothing (No is the default and has the focus)
    win.select_value("count")
    press_enter()
    t.ok(not win.delete_values(["count"]), "delete value: Enter = No")
    t.eq(ENTER[-1], ("No", ["no"]), "... the focus and the default are on No", ENTER[-1])
    t.ok(row("count") is not None and win.reg.xfconf.read_one(("regedit-test", "fresh"), "count") is not None,
         "... the value is still there (window and store)")
    win.select_value("count")
    click("yes")
    t.ok(win.delete_values(["count"]), "delete value (a real click on Yes)")
    t.ok("permanently delete this value" in SEEN[-1][1], "regedit's delete question")
    # delete key: Enter deletes nothing either
    win.go(key + ("scratch",))
    press_enter()
    t.ok(not win.delete_key(key + ("scratch",)), "delete key: Enter = No")
    t.eq(ENTER[-1], ("No", ["no"]), "... the focus and the default are on No", ENTER[-1])
    t.ok(win.reg.exists(key + ("scratch",)), "... the key is still there")
    # delete key with Export first
    win.go(key + ("scratch",))
    exported = os.path.join(W, "scratch-%s.reg" % PASS)
    orig = win.export_dialog
    win.export_dialog = lambda path=None: win.export_to(exported, path)
    answers = ["export", "yes"]

    def nxt(m):
        m._done(answers.pop(0))
        if answers:
            when_dialog(nxt, dialogs.Message)
    when_dialog(nxt, dialogs.Message)
    t.ok(win.delete_key(key + ("scratch",)), "delete key after Export first")
    win.export_dialog = orig
    t.ok(os.path.isfile(exported) and '"one"=i:1' in open(exported).read(), "Export first wrote the key")
    t.ok((os.stat(exported).st_mode & 0o777) == 0o600, "Export first .reg file has 0600 mode",
         oct(os.stat(exported).st_mode & 0o777))
    t.ok(not win.reg.exists(key + ("scratch",)), "key gone")
    t.eq(win.current_path(), key, "parent selected after delete")
    # import it back through the preview
    when_dialog(lambda d: (shot_screen("import", d), d.accept()), dialogs.ImportPreview)
    answer("ok")
    t.ok(win.import_file(exported), "import the exported key back")
    t.ok(win.reg.exists(key + ("scratch",)), "key back")
    # undo
    answer("yes")
    t.ok(win.undo_last() is not None and not win.reg.exists(key + ("scratch",)), "Edit > Undo removes the import")


def s_find():
    win.go(())
    win.tree.setFocus()

    def fill(d):
        d.what.setText("needle")
        d.keys.setChecked(False)
        shot_screen("find", d)
        d.next_btn.click()
    when_dialog(fill, dialogs.FindDialog)
    hit = win.find_dialog()
    t.eq(hit, ("value", XF + ("regedit-test", "nested", "deeper"), "leaf"), "Find: the data match")
    t.eq(win.selected_names(), ["leaf"], "... selected")
    answer("ok")
    t.eq(win.find_next(), None, "F3: no more -> Finished searching")
    t.ok("Finished searching" in SEEN[-1][1], "regedit's finished message")
    win.find_opts.update(text="deeper", keys=True, values=False, data=False)
    win.go(())
    win.tree.setFocus()
    t.eq(win.find_next(), ("key", XF + ("regedit-test", "nested", "deeper"), None), "Find a key")


def s_apps():
    t.ok(win.go(APPS + ("Test Taskbar",)), "NFUA\\Test Taskbar")
    t.eq(row("height")[1:], ("REG_DWORD", "0x00000028 (40)"), "app int")
    t.eq(row("layout")[1], "REG_SZ (JSON)", "app object as JSON")
    win.select_value("height")
    shot("shell-apps")
    when_dialog(lambda d: (d.dec.setChecked(True), d.data.setText("55"), d.ok()), dialogs.EditValue)
    t.ok(win.modify("height"), "app value through --set")
    t.eq(row("height")[2], "0x00000037 (55)", "... shown")
    when_dialog(lambda d: (d.dec.setChecked(True), d.data.setText("500"), d.ok()), dialogs.EditValue)
    answer("ok")
    t.ok(not win.modify("height"), "the app refuses 500")
    t.ok("30 to 80" in SEEN[-1][1], "... its own message shown", SEEN[-1])
    win.vals.setFocus()
    answer("ok")
    t.eq(win.new_value("string", "s"), None, "no new values in an app key")


def s_misc():
    win.go(GEN)
    t.eq(win.copy_key_name(), "Computer\\HKEY_CURRENT_USER\\Software\\Xfce\\xfwm4\\general", "Copy Key Name")
    t.eq(win.add_favorite("xfwm4 general"), "xfwm4 general", "Add to Favorites")
    win.go(())
    fav = [a for a in win.fav_menu.actions() if a.text() == "xfwm4 general"]
    t.ok(fav, "favorite in the menu")
    fav[0].trigger()
    t.eq(win.current_path(), GEN, "favorite opens the key")
    win.remove_favorites(["xfwm4 general"])
    t.ok(not [a for a in win.fav_menu.actions() if a.text() == "xfwm4 general"], "Remove Favorite")
    win.go(XF + ("regedit-test", "types"))
    win.reg.xfconf.set(("regedit-test", "types"), "outside", V.Val.new("s", "x"))
    win.refresh()
    t.ok(row("outside") is not None, "View > Refresh shows an outside change")
    t.eq(win.current_path(), TT, "Refresh keeps the key")
    win.go((R.HKLM, "SOFTWARE", "Xfce", "xsettings", "Net"))
    answer("ok")
    t.ok(win.edit_dialog("ThemeName") is None and "root" in SEEN[-1][1], "HKLM: read-only message")
    st = win.status()
    t.ok(st["key"].endswith("xsettings\\Net") and st["values"] >= 5, "status: key and value count", st)
    when_dialog(lambda d: d.reject(), dialogs.ChangesDialog)
    win.changes_dialog()
    t.ok(len(R.journal_read()) >= 8, "Changes list has the journal")
    from nfua_common.qt import about as _about
    about_seen = []

    def check_about(d):
        about_seen.append((d.windowTitle(), len(d.shortcuts_list)))
        d.accept()

    when_dialog(check_about, _about.AboutDialog)
    win.about()
    t.ok(about_seen and about_seen[-1][0] == "About Registry Editor" and about_seen[-1][1] == 6,
         "About dialog shows title and shortcuts", about_seen)


def s_live():
    win.go(GEN)
    for m in ("light", "dark", "light"):
        with open(THEME, "w") as f:
            json.dump({"apps": m, "shell": "dark"}, f)
        t.ok(until(lambda: app.MODE["now"] == m, 5), "file -> %s: the open window follows" % m)
        check_colours(m)
        t.eq(win.current_path(), GEN, "file -> %s: key kept" % m)
        t.ok(("branch-closed-%s.png" % m) in qa.styleSheet(), "file -> %s: chevrons of this mode" % m)


if PASS == "live":
    t.section(s_live, "section live ran to the end")
else:
    for fn in (s_layout, s_tree, s_modify, s_guards, s_new_rename_delete, s_find, s_apps, s_misc):
        t.section(fn, "section %s ran to the end" % fn.__name__[2:])
win.close()
from nfua_common.qt import leave   # noqa: E402
leave.leave(t.finish())            # through os._exit: no PyQt teardown crash at exit
