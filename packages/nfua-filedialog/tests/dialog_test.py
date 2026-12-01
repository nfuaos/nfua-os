#!/usr/bin/env python3
"""The dialog offscreen (no screen, no bus, throwaway HOME): every mode driven through its own
code paths, the answers checked, and the Explorer's settings file proven untouched."""
import json
import os
import pwd
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import fdwire                                         # noqa: E402  (library path)
fdwire.setup()
from nfua_common import testing                      # noqa: E402
from nfua_common.testing import offscreen            # noqa: E402
TMP = offscreen.setup(app="nfua-filedialog")
from nfua_common.testing.check import Checks          # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

t = Checks("nfua-filedialog dialog")
HOME = os.path.expanduser("~")
t.ok(HOME != pwd.getpwuid(os.getuid()).pw_dir, "throwaway HOME", HOME)
DOCS = os.path.join(HOME, "Documents")
os.makedirs(os.path.join(DOCS, "Sub folder"))
os.makedirs(os.path.join(DOCS, "Other"))
for n in ("a.txt", "b.txt", "c.md", "d.png", "notes.TXT"):
    with open(os.path.join(DOCS, n), "w") as f:
        f.write("x")
# a known Explorer settings file in the sandbox: it must stay byte-identical (its path from the
# Explorer's own name: no Qt in exwire)
fdwire.explorer_on_path()
import exwire                                         # noqa: E402
from nfua_common import config as _config            # noqa: E402
EXCFG = _config.path(exwire.APP)
os.makedirs(os.path.dirname(EXCFG))
with open(EXCFG, "w") as f:
    json.dump({"pins": [DOCS], "view": "details", "show_hidden": False}, f)
before = open(EXCFG, "rb").read(), os.stat(EXCFG).st_mtime_ns

app = QApplication(sys.argv[:1])
import chooser as CH                                  # noqa: E402
import fdcore as C                                    # noqa: E402
CH.setup(app)
pins_handed = []
CH.hand_pins = lambda pins: pins_handed.append(list(pins))
spawned = []
CH._spawn = lambda argv: spawned.append(argv)

ASKED = []
ANSWER = {"yes": True}


def fake_box(self, title, text, kind="warning", yes_no=False):
    ASKED.append((title, text, yes_no))
    if yes_no:
        return QMessageBox.StandardButton.Yes if ANSWER["yes"] else QMessageBox.StandardButton.No
    return QMessageBox.StandardButton.Ok


CH.Chooser._box = fake_box


def pump(sec=0.3):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


def wait_rows(d, sec=3.0):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents()
        if not d.loading and d.loc and d.loc[0] == "dir":
            pump(0.05)
            return
        time.sleep(0.01)


def make(kind, opts=None, title="", app_id="org.test.App"):
    req = C.Request(kind, title, opts or {}, app_id, "")
    d = CH.Chooser(req)
    got = []
    d.finished.connect(lambda code, res: got.append((code, res)))
    d.show()
    wait_rows(d)
    return d, got


def rows(d):
    return sorted(e.name for e in d.model.rows)


def uris(res):
    return [C.path_from_uri(u) for u in res.get("uris", [])]


TXT = ("Text files", [(0, "*.txt")])
ALL = ("All files", [(0, "*")])

# ---------------------------------------------------------------- Open
d, got = make("open", {"filters": [TXT, ALL], "current_folder": DOCS.encode() + b"\0",
                       "choices": [("enc", "Encoding", [("u", "UTF-8"), ("l", "Latin-1")], "u"),
                                   ("ro", "Open read-only", [], "false")]})
t.eq(d.windowTitle(), "Open", "Open: window title")
t.eq(d.current_dir(), DOCS, "Open: starts in current_folder")
t.eq(rows(d), ["Other", "Sub folder", "a.txt", "b.txt", "notes.TXT"], "Open: Text filter shows folders + *.txt (any case)")
t.ok(not d.header.isVisible() and not d.status.isVisible() and d.cmdbar.isVisible() and d.bottom.isVisible(),
     "Open: ribbon and status bar hidden, command bar and bottom panel shown")
t.eq((d.name_label.text(), d.b_accept.text(), d.types.isVisible()), ("File &name:", "&Open", True), "Open: labels and type box")
t.eq([d.types.itemText(i) for i in range(d.types.count())], ["Text files (*.txt)", "All files (*)"], "Open: type list")
d.types.setCurrentIndex(1)
pump()
t.eq(rows(d), ["Other", "Sub folder", "a.txt", "b.txt", "c.md", "d.png", "notes.TXT"], "Open: All files shows all")
d.name.setEditText("*.md")
d.accept()
pump()
t.eq(rows(d), ["Other", "Sub folder", "c.md"], "Open: typing *.md filters (classic)")
t.eq(got, [], "Open: a pattern does not answer")
d.name.setEditText("Sub folder")
d.accept()
wait_rows(d)
t.eq((d.current_dir(), d.name.currentText()), (os.path.join(DOCS, "Sub folder"), ""), "Open: typing a folder name enters it")
d.go_back()
wait_rows(d)
t.eq(d.current_dir(), DOCS, "Open: Back")
d.name.setEditText("missing.txt")
d.accept()
t.ok(ASKED and "File not found." in ASKED[-1][1] and ASKED[-1][0] == "Open", "Open: missing file -> the classic message", ASKED[-1:])
t.eq(got, [], "Open: ... and no answer")
d.types.setCurrentIndex(0)
pump()
d.select_paths([os.path.join(DOCS, "b.txt")])
pump()
t.eq(d.name.currentText(), "b.txt", "Open: selecting a file fills File name")
d.choice_widgets["ro"].setChecked(True)
d.choice_widgets["enc"].setCurrentIndex(1)
d.accept()
pump()
t.eq(len(got), 1, "Open: one answer")
code, res = got[0]
t.eq((code, uris(res)), (0, [os.path.join(DOCS, "b.txt")]), "Open: answer is the file")
t.eq(res.get("choices"), [("enc", "l"), ("ro", "true")], "Open: choices as set")
t.eq(res.get("current_filter"), ("Text files", [(0, "*.txt")]), "Open: current_filter")
pump()
from PyQt6 import sip  # noqa: E402
t.ok(sip.isdeleted(d) or not d.isVisible(), "Open: dialog closed (and deleted) after the answer")

# double-click: folder enters, file answers
d, got = make("open", {"current_folder": DOCS.encode() + b"\0"})
e_dir = next(e for e in d.model.rows if e.name == "Other")
d.open_entry(e_dir)
wait_rows(d)
t.eq(d.current_dir(), os.path.join(DOCS, "Other"), "double-click a folder enters it")
d.go_up()
wait_rows(d)
e_file = next(e for e in d.model.rows if e.name == "c.md")
d.open_entry(e_file)
pump()
t.eq([(c, uris(r)) for c, r in got], [(0, [os.path.join(DOCS, "c.md")])], "double-click a file chooses it")

# multiple
d, got = make("open", {"multiple": True, "current_folder": DOCS.encode() + b"\0"})
d.select_paths([os.path.join(DOCS, "a.txt"), os.path.join(DOCS, "c.md")])
pump()
t.eq(d.name.currentText(), '"a.txt" "c.md"', "multiple: names in quotes")
d.accept()
pump()
t.eq(sorted(uris(got[0][1])) if got else None, [os.path.join(DOCS, "a.txt"), os.path.join(DOCS, "c.md")], "multiple: both chosen")

# cancel, Esc, close, caller's Close
d, got = make("open", {"current_folder": DOCS.encode() + b"\0"})
d.cancel()
pump()
t.eq(got, [(1, {})], "Cancel answers 1")
d, got = make("open", {"current_folder": DOCS.encode() + b"\0"})
d._escape()
pump()
t.eq(got, [(1, {})], "Esc answers 1")
d, got = make("open", {"current_folder": DOCS.encode() + b"\0"})
d.close()
pump()
t.eq(got, [(1, {})], "closing the window answers 1")
d, got = make("open", {"current_folder": DOCS.encode() + b"\0"})
d.close_by_caller()
pump()
t.eq(got, [(2, {})], "the caller's Close answers 2, once")

# ---------------------------------------------------------------- Save As
ASKED.clear()
d, got = make("save", {"filters": [TXT, ("Markdown", [(0, "*.md")])], "current_name": "report",
                       "current_folder": DOCS.encode() + b"\0"}, title="Save As")
t.eq((d.windowTitle(), d.b_accept.text(), d.name.currentText(), d.types_label.isVisible()),
     ("Save As", "&Save", "report", True), "Save: title, button, current_name, Save as type row")
t.ok(d.b_hide is not None and d.b_hide.text() == "Hide Folders", "Save: Hide Folders button")
d.types.setCurrentIndex(1)
pump()
t.eq(d.name.currentText(), "report.md", "Save: changing the type adds / swaps the extension")
d.types.setCurrentIndex(0)
pump()
t.eq(d.name.currentText(), "report.txt", "Save: back to Text swaps it again")
d.name.setEditText("a")
ANSWER["yes"] = False
d.accept()
pump()
t.eq((ASKED[-1][0], ASKED[-1][1], ASKED[-1][2]) if ASKED else None,
     ("Confirm Save As", "a.txt already exists.\nDo you want to replace it?", True), "Save: replace question (classic wording)")
t.eq(got, [], "Save: No keeps the dialog open")
ANSWER["yes"] = True
d.accept()
pump()
t.eq([(c, uris(r)) for c, r in got], [(0, [os.path.join(DOCS, "a.txt")])], "Save: Yes answers the file")

d, got = make("save", {"filters": [TXT], "current_folder": DOCS.encode() + b"\0"})
d.name.setEditText("fresh")
d.accept()
pump()
t.eq(uris(got[0][1]) if got else None, [os.path.join(DOCS, "fresh.txt")], "Save: new name gets the type's extension")
t.ok(not os.path.exists(os.path.join(DOCS, "fresh.txt")), "Save: the dialog creates no file itself")

d, got = make("save", {"current_folder": DOCS.encode() + b"\0"})
d.set_collapsed(True)
pump()
t.ok(d.collapsed and not d.split.isVisible() and not d.cmdbar.isVisible() and d.b_hide.text() == "Browse Folders",
     "Save: Hide Folders collapses the panes")
d.set_collapsed(False)
pump()
t.ok(not d.collapsed and d.split.isVisible(), "Save: Browse Folders brings them back")
d.navigate(("pc",))
pump()
d.name.setEditText("x.txt")
d.accept()
t.ok(ASKED and "can't save here" in ASKED[-1][1], "Save on This PC: the classic message", ASKED[-1:])
d.cancel()
pump()

# ---------------------------------------------------------------- Select Folder
d, got = make("open", {"directory": True, "current_folder": DOCS.encode() + b"\0"})
t.eq((d.windowTitle(), d.name_label.text(), d.b_accept.text()), ("Select Folder", "&Folder:", "Select Folder"),
     "Folder: title, label, button")
t.eq(rows(d), ["Other", "Sub folder"], "Folder: only folders listed")
d.select_paths([os.path.join(DOCS, "Other")])
pump()
t.eq(d.name.currentText(), "Other", "Folder: a selected folder fills the box")
d.name.setEditText("")
d.accept()
pump()
t.eq(uris(got[0][1]) if got else None, [os.path.join(DOCS, "Other")], "Folder: the selected folder")
d, got = make("open", {"directory": True, "current_folder": DOCS.encode() + b"\0"})
d.clearFocus()
d.details.clearSelection()
d.name.setEditText("")
d.accept()
pump()
t.eq(uris(got[0][1]) if got else None, [DOCS], "Folder: nothing selected = the folder shown")

# ---------------------------------------------------------------- SaveFiles
ASKED.clear()
ANSWER["yes"] = True
d, got = make("savefiles", {"files": [b"a.txt\0", b"new.bin\0"], "current_folder": DOCS.encode() + b"\0"})
d.details.clearSelection()
d.name.setEditText("")
d.accept()
pump()
t.eq((len(ASKED), sorted(uris(got[0][1])) if got else None),
     (1, [os.path.join(DOCS, "a.txt"), os.path.join(DOCS, "new.bin")]), "SaveFiles: one replace question, both paths")

# ---------------------------------------------------------------- memory, pins, Explorer settings untouched
st = json.load(open(os.path.join(HOME, ".config", "nfua", "filedialog", "config.json")))
t.eq(st.get("last_folder", {}).get("org.test.App"), DOCS, "last folder remembered per app")
d, got = make("open", {})
t.eq(d.current_dir(), DOCS, "next dialog of the app starts there")
d.pin(os.path.join(DOCS, "Other"))
pump()
t.eq(pins_handed[-1:], [[DOCS, os.path.join(DOCS, "Other")]], "pinning hands the list to the Explorer (run.py --set pins)")
d.set_view("large")
pump()
d.cancel()
pump()
t.eq(json.load(open(os.path.join(HOME, ".config", "nfua", "filedialog", "config.json"))).get("view"), "large",
     "the view choice is the dialog's own setting")
t.eq((open(EXCFG, "rb").read(), os.stat(EXCFG).st_mtime_ns), before, "the Explorer's config.json is untouched")
d, got = make("open", {"current_folder": DOCS.encode() + b"\0"})
t.eq(d.view_mode, "large", "the next dialog opens in that view")
d.cancel()
pump()

# ---------------------------------------------------------------- Wave B2 (G14): name box on navigate
d, got = make("open", {"current_folder": DOCS.encode() + b"\0"})
d.select_paths([os.path.join(DOCS, "b.txt")])
pump()
t.eq(d.name.currentText(), "b.txt", "B2 navigate: a selected file fills File name")
d.open_entry(next(e for e in d.model.rows if e.name == "Sub folder"))
wait_rows(d)
t.eq((d.current_dir(), d.name.currentText()), (os.path.join(DOCS, "Sub folder"), ""),
     "B2 navigate: Open clears File name when it enters another folder")
d.name.setEditText("typed-but-unused.txt")
d.go_back()
wait_rows(d)
t.eq((d.current_dir(), d.name.currentText()), (DOCS, ""), "B2 navigate: Back clears a typed, unused name too")
d.name.setEditText("*.md")
d.accept()
pump()
d.open_entry(next(e for e in d.model.rows if e.name == "Other"))
wait_rows(d)
t.eq((d.name.currentText(), d._typed), ("*.md", ["*.md"]), "B2 navigate: a typed pattern that filters stays")
d.name.setEditText("keep.txt")
d.refresh()
wait_rows(d)
t.eq(d.name.currentText(), "keep.txt", "B2 navigate: F5 (same place) keeps the box")
d.cancel()
pump()

d, got = make("open", {"directory": True, "current_folder": DOCS.encode() + b"\0"})
d.select_paths([os.path.join(DOCS, "Other")])
pump()
d.open_entry(next(e for e in d.model.rows if e.name == "Other"))
wait_rows(d)
t.eq(d.name.currentText(), "", "B2 navigate: Select Folder clears the Folder box on entering the folder")
ASKED.clear()
d.accept()
pump()
t.eq((uris(got[0][1]) if got else None, ASKED), ([os.path.join(DOCS, "Other")], []),
     "B2 navigate: ... so Select Folder answers that folder (no 'Path does not exist.')")

d, got = make("save", {"current_name": "report.txt", "current_folder": DOCS.encode() + b"\0"})
d.name.setEditText("my notes.txt")
d.open_entry(next(e for e in d.model.rows if e.name == "Other"))
wait_rows(d)
t.eq((d.current_dir(), d.name.currentText()), (os.path.join(DOCS, "Other"), "my notes.txt"),
     "B2 navigate: Save As keeps the typed name in another folder")
d.cancel()
pump()

# ---------------------------------------------------------------- Wave B2 (G14): access keys
from PyQt6.QtCore import Qt                           # noqa: E402
from PyQt6.QtGui import QShortcut                     # noqa: E402
from PyQt6.QtTest import QTest                        # noqa: E402
from PyQt6.QtWidgets import QAbstractButton, QLabel  # noqa: E402


def owners(d, letter):
    """Everything in the dialog's own parts that answers Alt+<letter>."""
    out = []
    for w in d.bottom.findChildren(QLabel) + d.bottom.findChildren(QAbstractButton) + d.cmdbar.findChildren(QAbstractButton):
        if w.isVisibleTo(d) and C.access_key(w.text()) == letter:
            out.append(w.text())
    for s in d.findChildren(QShortcut):
        if s.key().toString().lower() == "alt+" + letter:
            out.append("QShortcut " + s.key().toString())
    return out


d, got = make("save", {"filters": [TXT], "current_name": "report.txt", "current_folder": DOCS.encode() + b"\0"})
t.eq(owners(d, "n"), ["File &name:"], "B2 Alt+N: one owner (the File name label), no second shortcut", owners(d, "n"))
d.activateWindow()
pump(0.1)
landed = []
for i in range(4):                     # Qt cycles ambiguous shortcuts: every other press did nothing
    d.file_view().setFocus()
    pump(0.05)
    QTest.keyClick(d, Qt.Key.Key_N, Qt.KeyboardModifier.AltModifier)
    pump(0.05)
    le = d.name.lineEdit()
    landed.append(le.hasFocus() and le.selectedText() == le.text())
t.eq(landed, [True] * 4, "B2 Alt+N: every press puts the focus into File name with the text selected")
QTest.keyClick(d, Qt.Key.Key_N, Qt.KeyboardModifier.AltModifier)
pump(0.05)
t.ok(d.name.lineEdit().selectedText() == "report.txt", "B2 Alt+N: also selects all when File name already has the focus")
d.file_view().setFocus()
pump(0.05)
QTest.keyClick(d, Qt.Key.Key_T, Qt.KeyboardModifier.AltModifier)
pump(0.05)
t.ok(d.types.hasFocus(), "B2 Alt+T: Save as type")
d.cancel()
pump()
d, got = make("open", {"accept_label": "_New", "current_folder": DOCS.encode() + b"\0",
                       "choices": [("x", "Fish & Chips", [], "false"), ("y", "Salt & Pepper", [("a", "A")], "a")]})
t.eq((d.b_accept.text(), owners(d, "n")), ("New", ["File &name:"]),
     "B2 Alt+N: an app's accept label asking for Alt+N shows no access key")
t.eq((d.choice_widgets["x"].text(),), ("Fish && Chips",), "B2 X3: a check box choice shows a real & (no access key)")
labs = [w.text() for w in d.bottom.findChildren(QLabel) if "Pepper" in w.text()]
t.eq(labs, ["Salt && Pepper:"], "B2 X3: a combo choice's label shows a real &")
t.eq(owners(d, "c") + owners(d, "p"), [], "B2 X3: the choices' & makes no access key")
d.cancel()
pump()
d, got = make("open", {"current_folder": DOCS.encode() + b"\0",
                       "choices": [("h", "<b>Evil</b>", [("a", "A")], "a")]})
hlabs = [w for w in d.bottom.findChildren(QLabel) if "<b>Evil</b>" in w.text()]
t.ok(bool(hlabs) and all(w.textFormat() == Qt.TextFormat.PlainText for w in hlabs),
     "choice QLabel uses PlainText for HTML choice labels")
t.eq([w.text() for w in hlabs], ["<b>Evil</b>:"], "choice QLabel preserves HTML literally")
d.cancel()
pump()
d, got = make("open", {"directory": True, "accept_label": "_New", "current_folder": DOCS.encode() + b"\0"})
t.eq((owners(d, "n"), owners(d, "f"), d.b_accept.text()), (["QShortcut Alt+N"], ["&Folder:"], "New"),
     "B2 Select Folder: Alt+F is the label's, Alt+N one shortcut, no accept label on N")
d.activateWindow()
pump(0.1)
landed = []
for key in (Qt.Key.Key_N, Qt.Key.Key_N, Qt.Key.Key_F, Qt.Key.Key_F):
    d.file_view().setFocus()
    pump(0.05)
    QTest.keyClick(d, key, Qt.KeyboardModifier.AltModifier)
    pump(0.05)
    landed.append(d.name.lineEdit().hasFocus())
t.eq(landed, [True] * 4, "B2 Select Folder: Alt+N and Alt+F both reach the Folder box, every press")
d.cancel()
pump()
d, got = make("open", {"accept_label": "_Import", "current_folder": DOCS.encode() + b"\0"})
t.eq(d.b_accept.text(), "&Import", "B2 Alt+N: a free access key of the app's label stays")
d.cancel()
pump()

# ---------------------------------------------------------------- Wave B2 (G14): New folder on This PC
NO_HERE = []
d, got = make("open", {"current_folder": DOCS.encode() + b"\0"})
t.ok(d.b_newfolder.isEnabled(), "B2 New folder: on in a folder")
d.navigate(("pc",))
pump()
before_pc = sorted(os.listdir(HOME)), sorted(os.listdir(DOCS))
t.ok(not d.b_newfolder.isEnabled() and "can't create a folder here" in d.b_newfolder.toolTip(),
     "B2 New folder: off on This PC, the tooltip says why", (d.b_newfolder.isEnabled(), d.b_newfolder.toolTip()))
ASKED.clear()
d.new_folder()                         # Ctrl+Shift+N / a click that got through
pump()
t.ok(ASKED and "can't create a folder here" in ASKED[-1][1], "B2 New folder: on This PC a clear message, not silence", ASKED[-1:])
t.eq((sorted(os.listdir(HOME)), sorted(os.listdir(DOCS))), before_pc, "B2 New folder: nothing created anywhere")
for loc in (("qa",), ("trash",)):
    d.navigate(loc)
    pump()
    t.ok(not d.b_newfolder.isEnabled(), "B2 New folder: off in %s" % loc[0])
d.go_back()
d.navigate(("dir", DOCS))
wait_rows(d)
t.ok(d.b_newfolder.isEnabled(), "B2 New folder: back on in a folder")
d.cancel()
pump()

# ---------------------------------------------------------------- light look
import look                                           # noqa: E402
look.apply("light", app)
d, got = make("save", {"current_folder": DOCS.encode() + b"\0"})
img = d.bottom.grab().toImage()
c = img.pixelColor(5, img.height() - 5)
t.ok(c.lightness() > 200, "light look: bottom panel is light", c.name())
look.apply("dark", app)
pump()
img = d.bottom.grab().toImage()
c = img.pixelColor(5, img.height() - 5)
t.ok(c.lightness() < 60, "dark look: bottom panel is dark", c.name())


def glyph_contrast(w, x, y):
    """Lightness of the view button's drawn glyph against the command bar behind it."""
    bar = w.parentWidget()
    img = bar.grab().toImage()
    r = bar.devicePixelRatioF()
    o = w.pos()
    return (img.pixelColor(int((o.x() + x + 1) * r), int((o.y() + y + 1) * r)).lightness(),
            img.pixelColor(int((o.x() - 20) * r), int((o.y() + 2) * r)).lightness())


g_dark, bg_dark = glyph_contrast(d.b_views, 8, 7)
look.apply("light", app)
pump()
g_light, bg_light = glyph_contrast(d.b_views, 8, 7)
bar = d.cmdbar.grab().toImage()
t.ok(g_dark - bg_dark > 120 and bg_light - g_light > 120,
     "B2 X4: the views glyph keeps its contrast on a live switch (dark: light on dark, light: dark on light)",
     (g_dark, bg_dark, g_light, bg_light))
t.ok(bar.pixelColor(3, 3).lightness() > 200, "B2 X4: the command bar repaints light on a live switch",
     bar.pixelColor(3, 3).name())
look.apply("dark", app)
pump()
d.cancel()
pump()

# ---------------------------------------------------------------- AUD-42: portal SaveFile current_name & name_edited
for untrusted, expected_name in [
    ("../.config/autostart/x.desktop", "x.desktop"),
    ("~/.bashrc", ".bashrc"),
    ("/etc/passwd", "passwd"),
    ("a\\b\\c.txt", "c.txt"),
]:
    d, got = make("save", {"current_name": untrusted, "current_folder": DOCS.encode() + b"\0"})
    t.eq((d.name.currentText(), d.name_edited), (expected_name, False),
         "AUD-42 SaveFile sanitizes portal current_name %r" % untrusted)
    d.accept()
    pump()
    t.eq(uris(got[0][1]) if got else None, [os.path.join(DOCS, expected_name)],
         "AUD-42 SaveFile stays inside current_folder for %r" % untrusted)

# Even if untrusted text were placed in the edit box without user edit, allow_path=False keeps it in DOCS;
# when the user actually types via textEdited (name_edited=True), relative / ~ paths are honoured.
d, got = make("save", {"current_folder": DOCS.encode() + b"\0"})
d.name.setEditText("../.config/autostart/x.desktop")
t.ok(not d.name_edited, "AUD-42 programmatic setEditText leaves name_edited=False")
d.accept()
pump()
t.eq(uris(got[0][1]) if got else None, [os.path.join(DOCS, "x.desktop")],
     "AUD-42 non-user-edited path prefix stripped at accept()")

d, got = make("save", {"current_folder": DOCS.encode() + b"\0"})
d.name.lineEdit().setFocus()
QTest.keyClicks(d.name.lineEdit(), "Sub folder/manual.txt")
t.ok(d.name_edited, "AUD-42 manual typing sets name_edited=True")
d.accept()
pump()
t.eq(uris(got[0][1]) if got else None, [os.path.join(DOCS, "Sub folder", "manual.txt")],
     "AUD-42 manual typing honours relative path")

testing.qt_exit(t)
