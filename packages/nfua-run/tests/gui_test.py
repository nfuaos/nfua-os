#!/usr/bin/env python3
"""The Run box in this process, on the harness's private hidden screen (never :0): metrics,
history in the drop-down, OK enabled only with text, inline completion, Enter / Esc, the error
box, Browse..., placement, hard-pixel text. Every launch goes to the NFUA_RUN_DRYRUN stand-in."""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from sandbox import Sandbox, HERE  # noqa: E402

assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "hidden screen only"
sb = Sandbox()
for k, v in sb.env.items():
    if k not in ("PATH",):
        os.environ[k] = v
os.environ["PATH"] = sb.bin + ":" + os.environ.get("PATH", "/usr/bin:/bin")

import launch  # noqa: E402
from nfua_common import scale  # noqa: E402
scale.qt_scaling_off("nfua-run")

from PyQt6.QtCore import Qt, QTimer  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import app as runapp  # noqa: E402
import hooks  # noqa: E402
import resolver  # noqa: E402
from nfua_common import config, testing  # noqa: E402
from nfua_common.qt import crisp  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("run gui")
qapp = None


def make(text=None, items=None, **settings):
    global qapp
    config.atomic_write(hooks.history_file(), {"items": items or []})
    config.atomic_write(hooks.config_file(), settings)
    qapp, d = runapp.build(text)
    d.ctx = sb.ctx()
    d.ctx.env = dict(d.ctx.env, PATH=sb.bin)
    d.show()
    QTest.qWaitForWindowExposed(d)
    QTest.qWait(50)
    return d


def wait(cond, ms=3000):
    for _ in range(ms // 20):
        if cond():
            return True
        QTest.qWait(20)
    return cond()


def type_text(d, text):
    QTest.keyClicks(d.combo.lineEdit(), text)


def metrics():
    d = make("notepad")
    t.eq((d.width(), d.height()), (794, 282), "client area 397 x 141 at 200 %")
    t.eq(d.windowTitle(), "Run", "title 'Run'")
    t.eq(d.description.text(), runapp.DESCRIPTION, "the description text")
    t.eq(d.label.text(), "&Open:", "label 'Open:' with its access key")
    t.eq([b.text() for b in (d.ok, d.cancel, d.browse)], ["OK", "Cancel", "&Browse..."], "buttons OK / Cancel / Browse...")
    t.eq(d.combo.geometry().getRect(), (108, 118, 664, 46), "drop-down at (54, 59) 332 x 23")
    t.eq(d.ok.geometry().getRect(), (298, 22, 150, 46), "OK 75 x 23")
    t.eq(d.browse.geometry().right() + 1, 794 - 22, "Browse... 11 px from the right edge")
    t.eq(d.combo.font().pixelSize(), 24, "Arial 9 pt = 24 device px")
    t.ok(d.combo.font().styleStrategy() & d.combo.font().StyleStrategy.NoAntialias, "text without smoothing")
    img = d.description.grab().toImage()
    levels = crisp.grey_levels(img)
    t.ok(levels <= 3, "hard-pixel text: %d grey levels in the description" % levels, levels)
    t.ok(d.ok.isDefault(), "OK is the default button")
    # placement: bottom left of the work area, 12 px (24 device px) from the edges
    QTest.qWait(300)
    d.fix_place()
    QTest.qWait(200)
    a = QApplication.primaryScreen().availableGeometry()
    fg = d.frameGeometry()
    t.ok(abs(fg.left() - (a.left() + 24)) <= 2, "frame 12 px from the left edge", (fg, a))
    t.ok(abs((a.bottom() - fg.bottom()) - 24) <= 4, "frame 12 px above the work area's bottom", (fg, a))
    d.close()


def history_and_ok():
    d = make(None, ["calc", "notepad ~/notes.txt", "example.com"])
    t.eq(d.text(), "calc", "opens with the last command")
    t.eq(d.combo.lineEdit().selectedText(), "calc", "... selected")
    t.eq([d.combo.itemText(i) for i in range(d.combo.count())], ["calc", "notepad ~/notes.txt", "example.com"],
         "the drop-down lists the history, newest first")
    t.ok(d.ok.isEnabled(), "OK enabled with text")
    QTest.keyClick(d.combo.lineEdit(), Qt.Key.Key_Delete)
    t.eq(d.text(), "", "Delete clears the selected text")
    t.ok(not d.ok.isEnabled(), "OK disabled while the box is empty")
    type_text(d, " ")
    t.ok(not d.ok.isEnabled(), "OK disabled for blanks only")
    d.combo.setEditText("")
    type_text(d, "x")
    t.ok(d.ok.isEnabled(), "OK enabled again after typing")
    d.combo.setCurrentIndex(1)
    t.eq(d.text(), "notepad ~/notes.txt", "picking a history line puts it in the box")
    d.close()
    d = make("given text", ["calc"])
    t.eq(d.text(), "given text", "nfua-run TEXT pre-fills the box")
    d.close()
    d = make(None, ["calc"], history=False)
    t.eq((d.text(), d.combo.count()), ("", 0), "history off: empty box, empty list")
    d.close()


def completion():
    d = make("", ["notepad ~/notes.txt", "calc"])
    e = d.combo.lineEdit()
    type_text(d, "no")
    t.eq((e.text(), e.selectedText()), ("notepad ~/notes.txt", "tepad ~/notes.txt"), "inline completion from history, the rest selected")
    QTest.keyClick(e, Qt.Key.Key_Backspace)
    t.eq(e.text(), "no", "Backspace removes the completion only")
    type_text(d, "T")
    t.eq((e.text(), e.selectedText()), ("noTepad ~/notes.txt", "epad ~/notes.txt"), "typed case kept, completion continues")
    d.combo.setEditText("")
    d.typed = ""
    type_text(d, "msc")
    t.eq(e.text(), "msconfig", "completion from familiar names")
    d.combo.setEditText("")
    d.typed = ""
    type_text(d, "~/Dow")
    t.eq(e.text(), "~/Downloads", "completion from paths")
    type_text(d, "/")
    t.eq(e.text(), "~/Dow/", "typing replaces the selected completion (as the familiar box)")
    d.combo.setEditText("")
    d.typed = ""
    type_text(d, "~/Dow")
    QTest.keyClick(e, Qt.Key.Key_End)
    type_text(d, "/")
    t.eq(e.text(), "~/Downloads/", "End accepts the completion, typing goes on")
    d.combo.setEditText("~/Desktop")
    d.typed = "~/Desktop"
    e.setCursorPosition(len(e.text()))
    type_text(d, "/S")
    t.eq(e.text(), "~/Desktop/Screenshots", "folder contents after '/'")
    d.combo.setEditText("xy")
    d.typed = "xy"
    e.setCursorPosition(1)
    type_text(d, "q")
    t.eq(e.text(), "xqy", "no completion when typing in the middle")
    d.close()
    d = make("", ["notepad"], autocomplete=False)
    type_text(d, "no")
    t.eq(d.combo.lineEdit().text(), "no", "autocomplete off: nothing added")
    d.close()


def run_and_cancel():
    d = make("", ["older"])
    n = len(sb.launches())
    type_text(d, "calc")
    QTest.keyClick(d.combo.lineEdit(), Qt.Key.Key_Return)
    got = sb.launches()
    t.ok(len(got) == n + 1 and got[-1]["argv"] == [sb.app("calc")], "Enter runs the line (stand-in)", got[-1:])
    t.ok(not d.isVisible() and d.result() == d.DialogCode.Accepted, "the box closes after a start")
    t.eq(hooks.load_history(), ["calc", "older"], "the line goes first in the history")
    t.ok(got[-1]["env_has_qt_scale"] and not got[-1]["env_has_highdpi_off"],
         "started programs get the session's Qt scaling back", got[-1])
    d = make("notepad")
    n = len(sb.launches())
    QTest.keyClick(d.combo.lineEdit(), Qt.Key.Key_Escape)
    t.ok(not d.isVisible() and len(sb.launches()) == n, "Esc closes without running")
    d = make("notepad")
    QTest.mouseClick(d.cancel, Qt.MouseButton.LeftButton)
    t.ok(not d.isVisible() and len(sb.launches()) == n, "Cancel closes without running")
    d = make("~/Downloads")
    QTest.mouseClick(d.ok, Qt.MouseButton.LeftButton)
    t.ok(sb.launches()[-1]["argv"][-1] == sb.home + "/Downloads", "OK opens a folder (Explorer stand-in)", sb.launches()[-1:])


def error_box():
    d = make("", ["calc"])
    n = len(sb.launches())
    type_text(d, "xyzzy")
    seen = {}

    def look():
        b = d.error_box
        seen["box"] = b is not None
        if b:
            seen["title"] = b.windowTitle()
            seen["message"] = b.message
            seen["visible"] = b.isVisible()
            seen["focus_ok"] = b.ok.hasFocus()
            b.grab().save(os.path.join(sb.root, "error.png"))
            QTest.keyClick(b, Qt.Key.Key_Return)
    QTimer.singleShot(400, look)
    QTest.keyClick(d.combo.lineEdit(), Qt.Key.Key_Return)
    t.ok(seen.get("box") and seen.get("visible"), "nothing found -> the error box", seen)
    t.eq(seen.get("title"), "xyzzy", "error box title = the name")
    t.eq(seen.get("message"), resolver.NOT_FOUND % "xyzzy", "error box text")
    t.ok(seen.get("focus_ok"), "OK of the error box has the focus")
    t.ok(d.isVisible() and d.text() == "xyzzy" and d.combo.lineEdit().selectedText() == "xyzzy",
         "after the error: the text stays, selected", (d.text(), d.combo.lineEdit().selectedText()))
    t.eq(len(sb.launches()), n, "nothing ran")
    t.eq(hooks.load_history(), ["calc"], "a failed line is not added to the history")
    d.combo.setEditText("gpedit")
    seen.clear()
    QTimer.singleShot(400, look)
    d.run()
    t.ok("Group Policy" in (seen.get("message") or ""), "gpedit -> error box says why", seen)
    # the typed name is shown as typed: no rich text from "<b>", no mnemonic from "&"
    from PyQt6.QtWidgets import QLabel
    typed = "'<b>big</b> & co' was not found."
    eb = runapp.ErrorBox(d.look, "<b>big</b> & co", typed, d)
    lab = eb.findChild(QLabel, "message")
    t.ok(lab is not None and lab.textFormat() == Qt.TextFormat.PlainText and lab.text() == typed,
         "error box: the message is plain text", (lab.textFormat() if lab else None))
    eb.close()
    d.close()


def semantic_and_did_you_mean():
    sb.desktop("qbittorrent", Name="qBittorrent", GenericName="BitTorrent client",
               Keywords="torrent;p2p;download;", Exec="guitool --torrent")
    d = make("", ["calc"])
    e = d.combo.lineEdit()
    type_text(d, "torrent")
    QTest.qWait(40)
    t.ok(d.suggest_popup.isVisible() and d.suggest_popup.count() >= 1,
         "live autocomplete popup shows semantic .desktop match while typing")
    t.ok("qBittorrent" in d.suggest_popup.item(0).text(),
         "popup lists qBittorrent for 'torrent'", d.suggest_popup.item(0).text())
    t.ok(e.hasFocus(), "popup never steals typing focus from input")
    # pressing Enter on unrecognized 'torrent' must NOT auto-launch; must show Did you mean + Search with Win+S
    n = len(sb.launches())
    seen = {}

    def pick_suggestion():
        b = d.error_box
        seen["box"] = b is not None
        if b:
            seen["sugs"] = [btn.text() for btn in b.suggestion_buttons]
            seen["has_search"] = b.search_btn is not None
            b.suggestion_buttons[0].click()
    QTimer.singleShot(250, pick_suggestion)
    QTest.keyClick(e, Qt.Key.Key_Return)
    t.ok(seen.get("box") and 1 <= len(seen.get("sugs", [])) <= 3,
         "unrecognized command shows clickable Did you mean buttons", seen)
    t.ok(any("qBittorrent" in s for s in seen.get("sugs", [])), "suggestion names qBittorrent", seen)
    t.ok(seen.get("has_search"), "Search with Win+S fallback button shown", seen)
    got = sb.launches()
    t.ok(len(got) == n + 1 and "--torrent" in got[-1]["argv"],
         "clicking Did you mean launches the chosen app only after click", got[-1:])
    # Search with Win+S fallback button test
    d2 = make("", ["calc"])
    n2 = len(sb.launches())
    type_text(d2, "xyzzy")

    def click_search():
        b = d2.error_box
        if b and b.search_btn:
            b.search_btn.click()
    QTimer.singleShot(250, click_search)
    QTest.keyClick(d2.combo.lineEdit(), Qt.Key.Key_Return)
    got2 = sb.launches()
    t.ok(len(got2) == n2 + 1 and got2[-1]["argv"] == [sb.app("search"), "--query", "xyzzy"],
         "Search with Win+S launches nfua-search --query", got2[-1:])
    d2.close()


def browse():
    os.environ["NFUA_COMMON_FILEDIALOG"] = "qt"     # Qt's fallback dialog here; the portal: tests/filedialog_test.py
    d = make("")
    target = os.path.join(sb.home, "My Folder", "report.txt")

    def pick():
        fd = QApplication.activeModalWidget()
        if fd is None or fd is d:
            QTimer.singleShot(100, pick)
            return
        pick.dir = fd.directory().absolutePath()
        pick.native = fd.testOption(fd.Option.DontUseNativeDialog)
        from PyQt6.QtWidgets import QLineEdit
        fd.findChild(QLineEdit, "fileNameEdit").setText(target)
        QTimer.singleShot(100, fd.accept)
    pick.dir = None
    QTimer.singleShot(300, pick)
    QTest.mouseClick(d.browse, Qt.MouseButton.LeftButton)
    t.eq(pick.dir, sb.home, "Browse... starts in the home folder")
    t.eq(d.text(), '"%s"' % target, "the chosen path goes in, quoted because of the space")
    r = resolver.resolve(d.text(), d.ctx)
    t.ok(r["kind"] == "file", "the quoted path resolves", r)
    t.eq(runapp.quote_path("/a/b.txt"), "/a/b.txt", "no quotes when not needed")
    d.close()
    os.environ.pop("NFUA_COMMON_FILEDIALOG", None)


def hooks_in_box():
    d = make("calc", ["calc", "notepad"])
    d.do_action("clear_history")
    t.eq((d.combo.count(), hooks.load_history()), (0, []), "clear_history empties the open box's list too")
    d.apply_setting("autocomplete", False)
    t.eq(d.settings["autocomplete"], False, "a setting applies to the open box at once")
    t.eq(config.read(hooks.config_file()).get("autocomplete"), False, "... and is saved")
    d.close()


for fn in [globals()[n] for n in (os.environ.get('ONLY') or 'metrics history_and_ok completion run_and_cancel error_box semantic_and_did_you_mean browse hooks_in_box').split()]:
    t.section(fn)
t.eq(sb.ran(), [], "no stand-in program was started")
sb.cleanup()
testing.qt_exit(t)
