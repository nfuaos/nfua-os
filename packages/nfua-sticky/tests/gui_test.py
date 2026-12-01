"""Notes and the notes list on a hidden 4K screen at 200 % (dark or light, argv[1]): typing is
saved after the pause, formatting, colours, keep on top, close / reopen with place and size,
delete to "Recently deleted", restore, delete for good, search, the gate, quit keeps open notes.
Pictures go to shots/ (not tracked)."""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_sticky import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
MODE = sys.argv[1] if len(sys.argv) > 1 else "dark"
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)

from nfua_common import config, scale  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

scale.qt_scaling_off("nfua-sticky")
from PyQt6.QtCore import QMimeData, QPoint, QTimer  # noqa: E402
from PyQt6.QtGui import QColor, QTextCursor  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
from nfua_common.qt import widgets  # noqa: E402
from nfua_common.testing import keys, mouse  # noqa: E402
from nfua_sticky import store  # noqa: E402
from nfua_sticky.ui import app as appmod, look, trayicon  # noqa: E402

config.merge_write(store.settings_path(), {"theme": MODE, "tray": False})
t = Checks("gui-" + MODE)
sh = appmod.Shell(scale_factor=2)
qa = sh.app
sh.quit_fn = lambda: None          # the test decides when the loop ends


def spin(ms=60):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        qa.processEvents()
        time.sleep(0.005)


def wait(cond, secs=3.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if cond():
            return True
        spin(20)
    return cond()


def shot(w, name):
    spin(100)
    w.grab().save(os.path.join(SHOTS, "%s-%s.png" % (name, MODE)))


def disk(nid):
    return store.load(nid)


S = {}


def first_start():
    r = sh.show_all()
    t.eq(r, "new", "no notes at all: the plain start makes a new note")
    t.eq(len(sh.windows), 1, "one note window")
    w = next(iter(sh.windows.values()))
    S["w"] = w
    t.ok(wait(lambda: w.paint_watch.painted), "note painted")
    t.eq(w.width(), 600, "default width 300 px x 2")
    t.ok(disk(w.nid) is not None, "the new note is on disk at once")
    st = sh.status()
    t.eq((st["visible_notes"], st["theme"]), (1, MODE), "status: one note, look " + MODE)
    t.eq(w.strip.height(), 56, "strip 28 px x 2")
    t.eq(w.edit.font().pixelSize(), 24, "text 12 px x 2")


def typing():
    w = S["w"]
    w.edit.setFocus()
    w.edit.insertPlainText("Shopping\nmilk")
    t.ok(w.dirty, "typing marks the note changed")
    t.eq(disk(w.nid)["text"], "", "not written at every key")
    t.ok(wait(lambda: disk(w.nid)["text"] == "Shopping\nmilk", 2), "written after the pause")
    t.ok(not w.dirty, "clean after the save")
    md = QMimeData()
    md.setHtml("<b style='color:red;font-size:40px'>pasted</b>")
    md.setText("pasted")
    w.edit.moveCursor(QTextCursor.MoveOperation.End)
    w.edit.insertFromMimeData(md)
    t.ok("color:red" not in w.edit.toHtml() and "40px" not in w.edit.toHtml(), "a paste comes in as plain text")
    w.edit.undo()
    t.eq(w.edit.toPlainText(), "Shopping\nmilk", "Ctrl+Z takes the paste back")


def formatting():
    w = S["w"]
    c = w.edit.textCursor()
    c.movePosition(QTextCursor.MoveOperation.Start)
    c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
    w.edit.setTextCursor(c)
    for k in ("bold", "italic", "underline", "strike"):
        w.toggle(k)
        t.ok(w.fmt[k].isChecked(), k + " button on")
    w.flush(force=True)
    h = disk(w.nid)["html"]
    for want in ("font-weight:700", "font-style:italic", "underline", "line-through"):
        t.ok(want in h, "saved: " + want)
    t.ok("font-size:24px" not in h, "the 200 % size is not saved into the note")
    w.toggle("bold")
    t.ok(not w.fmt["bold"].isChecked(), "bold off again")
    c = w.edit.textCursor()
    c.movePosition(QTextCursor.MoveOperation.End)
    w.edit.setTextCursor(c)
    w.toggle("bullets")
    t.ok(w.edit.textCursor().currentList() is not None and w.fmt["bullets"].isChecked(), "bullets on")
    w.flush(force=True)
    t.ok("<li" in disk(w.nid)["html"], "saved as a list")
    w.toggle("bullets")
    t.ok(w.edit.textCursor().currentList() is None, "bullets off")
    w.edit.undo()
    t.ok(w.edit.textCursor().currentList() is not None, "Ctrl+Z brings the bullet back")


def clipboard():
    """What a separate X client on this screen gets from the clipboard."""
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "tests", "clip_read.py")],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    end = time.monotonic() + 10
    while p.poll() is None and time.monotonic() < end:
        spin(20)                       # this process serves the selection meanwhile
    out, err = p.communicate(timeout=5)
    try:
        return json.loads(out)
    except ValueError:
        return {"text": None, "html": None, "err": err}


def right_click(widget, pos, pick):
    """A real right click (XTest) at `pos` of `widget`; inside the menu `pick(menu)` runs, then
    the menu closes. Returns the item texts seen."""
    seen = {}

    def look_for(tries=[0]):
        m = QApplication.activePopupWidget()
        if m is None and tries[0] < 100:
            tries[0] += 1
            QTimer.singleShot(30, look_for)
            return
        if m is None:
            return
        seen["items"] = [a.text().split("\t")[0].replace("&", "") for a in m.actions() if not a.isSeparator()]
        seen["enabled"] = {a.text().split("\t")[0].replace("&", ""): a.isEnabled() for a in m.actions()}
        seen["menu"] = m
        act = pick(m)
        m.close()
        if act is not None:
            act.trigger()

    widgets.raise_window(widget.window())
    keys.wait_active(int(widget.window().winId()), 3)
    spin(100)
    g = widget.mapToGlobal(pos)
    QTimer.singleShot(50, look_for)
    mouse.click(g.x(), g.y(), button=3)
    end = time.monotonic() + 5
    while "items" not in seen and time.monotonic() < end:
        spin(20)
    spin(50)
    return seen


def by_text(m, text):
    for a in m.actions():
        if a.text().split("\t")[0].replace("&", "") == text:
            return a
    return None


def context_menu():
    w = S["w"]
    w.edit.moveCursor(QTextCursor.MoveOperation.End)       # nothing selected
    seen = right_click(w.edit, w.edit.rect().center(), lambda m: by_text(m, "Copy note"))
    items = seen.get("items", [])
    t.eq(items[:2], ["Copy note", "Copy note with formatting"], "text menu: Copy note first", items)
    for want in ("Cut", "Copy", "Paste", "Paste as plain text", "Select all", "Undo", "Redo", "Colour",
                 "Keep on top", "New note", "Notes list", "Delete note"):
        t.ok(want in items, "text menu has " + want)
    t.ok(not seen["enabled"]["Cut"] and not seen["enabled"]["Copy"], "Cut / Copy off with nothing selected")
    t.ok(seen["enabled"]["Copy note"], "Copy note works with nothing selected")
    t.ok(w.hint.isVisible() and w.hint.text() == "Copied", "Copied hint in the strip")
    shot(w, "copied")
    got = clipboard()
    t.eq(got["text"], "Shopping\nmilk", "the whole note on the clipboard as plain text", got)
    t.ok(wait(lambda: not w.hint.isVisible(), 3), "the hint goes away")
    seen = right_click(w.edit, w.edit.rect().center(), lambda m: by_text(m, "Copy note with formatting"))
    got = clipboard()
    t.eq(got["text"], "Shopping\nmilk", "with formatting: plain text too")
    t.ok("line-through" in (got["html"] or "") and "font-size:24px" not in got["html"], "...and the HTML (no 200 % size)")
    seen = right_click(w.strip, w.strip.rect().center() + QPoint(-w.lk.px(40), 0), lambda m: None)
    items = seen.get("items", [])
    t.eq(items[:2], ["Copy note", "Copy note with formatting"], "strip menu: Copy note first", items)
    t.ok("Cut" not in items and "Paste" not in items and "Delete note" in items and "Colour" in items,
         "strip menu: no text items, the note items")
    # paste: formatting kept to bold / italic / underline / strike; plain paste drops it
    md = QMimeData()
    md.setHtml("<b style='color:red;font-size:40px'>Rich</b> <i>it</i>")
    md.setText("Rich it")
    QApplication.clipboard().setMimeData(md)
    spin(50)
    w.edit.moveCursor(QTextCursor.MoveOperation.End)
    w.edit.insertPlainText("\n")
    seen = right_click(w.edit, w.edit.rect().center(), lambda m: by_text(m, "Paste"))
    h = w.edit.toHtml()
    t.ok(w.edit.toPlainText().endswith("\nRich it"), "Paste from the menu", w.edit.toPlainText())
    t.ok("font-weight:700" in h.split("Rich")[0].rsplit("<span", 1)[-1] and "color:" not in h and "40px" not in h,
         "Paste keeps bold, drops colour and size")
    seen = right_click(w.edit, w.edit.rect().center(), lambda m: by_text(m, "Paste as plain text"))
    t.ok(w.edit.toPlainText().endswith("Rich itRich it"), "Paste as plain text")
    last = w.edit.document().lastBlock()
    it = last.begin()
    fr = None
    while not it.atEnd():
        fr = it.fragment()
        it += 1
    t.ok(fr is not None and fr.text().endswith("Rich it") and fr.charFormat().fontWeight() <= 400, "...without the bold of the source", fr and fr.text())
    seen = right_click(w.edit, w.edit.rect().center(), lambda m: by_text(m, "Undo"))
    seen = right_click(w.edit, w.edit.rect().center(), lambda m: by_text(m, "Undo"))
    w.edit.undo()
    t.eq(w.edit.toPlainText(), "Shopping\nmilk", "Undo from the menu takes the pastes back")
    seen = right_click(w.edit, w.edit.rect().center(), lambda m: by_text(m, "Select all"))
    t.eq(w.edit.textCursor().selectedText().replace("\u2029", "\n"), "Shopping\nmilk", "Select all")
    seen = right_click(w.edit, w.edit.rect().center(), lambda m: by_text(m, "Copy"))
    t.eq(clipboard()["text"], "Shopping\nmilk", "Copy of the selection")
    w.edit.moveCursor(QTextCursor.MoveOperation.End)
    w.flush(force=True)


def colours():
    w = S["w"]
    img = w.grab().toImage()
    strip = img.pixelColor(w.width() // 2, w.strip.geometry().center().y()).name()
    body = img.pixelColor(w.width() // 2, w.edit.geometry().bottom() - 10).name()
    want = look.note_colours("yellow")
    t.eq(strip, want["strip"], "strip in the note's colour")
    t.eq(body, want["body"], "body colour (%s look)" % MODE)
    if MODE == "dark":
        t.ok(QColor(body).lightness() < 60, "dark body by default")
    shot(w, "note-yellow")
    w.set_colour("blue")
    img = w.grab().toImage()
    t.eq(img.pixelColor(w.width() // 2, w.strip.geometry().center().y()).name(), look.note_colours("blue")["strip"],
         "colour change repaints")
    t.eq(disk(w.nid)["colour"], "blue", "colour saved at once")
    m = w.make_colour_menu()
    t.eq([a.text().replace("&", "") for a in m.actions()], [store.COLOUR_NAMES[c] for c in store.COLOURS],
         "colour menu: six colours")
    t.eq([a.isChecked() for a in m.actions()].index(True), store.COLOURS.index("blue"), "current colour ticked")
    shot(w, "note-blue")
    w.set_on_top(True)
    t.ok(disk(w.nid)["on_top"] and w.isVisible(), "keep on top saved, note still shown")
    w.set_on_top(False)


def place_and_reopen():
    w = S["w"]
    w.move(900, 300)
    w.resize(700, 500)
    spin(50)
    t.ok(wait(lambda: disk(w.nid)["geometry"] == [900, 300, 700, 500], 2), "place and size saved after a move",
         disk(w.nid)["geometry"])
    nid = w.nid
    w2 = sh.new_note(near=w)
    t.eq(w2.x(), 900 + 700 + 24, "+ puts the new note beside the old one")
    w2.edit.insertPlainText("second")
    w2.flush(force=True)
    w.close()
    spin(50)
    t.ok(nid not in sh.windows, "x closes the note window")
    d = disk(nid)
    t.ok(d is not None and d["open"] is False and d["deleted"] is None, "a closed note is kept, marked closed")
    t.ok(not sh.maybe_quit(), "still running: another note is open")
    w = sh.open_note(nid)
    spin(50)
    t.eq([w.x(), w.y(), w.width(), w.height()], [900, 300, 700, 500], "reopened at its place and size")
    t.eq(w.edit.toPlainText(), "Shopping\nmilk", "with its text")
    S["w"] = w
    e = sh.new_note()
    eid = e.nid
    e.close()
    spin(50)
    t.ok(disk(eid) is None, "an empty note closed is not kept")


def notes_list():
    lst = sh.show_list()
    t.ok(wait(lambda: lst.paint_watch.painted), "list painted")
    spin(250)
    t.eq(lst.view.count(), 2, "two notes in the list")
    titles = [store.title(lst.view.item(i).data(appmod_role())) for i in range(lst.view.count())]
    t.eq(sorted(titles), ["Shopping", "second"], "titles", titles)
    lst.search.setText("milk")
    spin(50)
    t.eq(lst.view.count(), 1, "search finds the text of a note")
    t.ok("1 found" in lst.foot.text(), "foot says how many", lst.foot.text())
    shot(lst, "list")
    lst.search.setText("")
    spin(50)
    sid = S["w"].nid
    row = [i for i in range(lst.view.count()) if lst.view.item(i).data(appmod_role())["id"] == sid][0]
    lst.view.setCurrentRow(row)
    t.eq(lst.delete_selected(), 1, "Delete in the list")
    spin(250)
    t.ok(sid not in sh.windows, "its window closed")
    t.ok(disk(sid)["deleted"] is not None, "moved to Recently deleted")
    t.eq(lst.view.count(), 1, "one note left in the list")
    lst.tabs.setCurrentIndex(1)
    spin(50)
    t.eq(lst.view.count(), 1, "Recently deleted shows it")
    shot(lst, "list-deleted")
    lst.view.setCurrentRow(0)
    t.eq(sh.restore_notes(lst.ids()), 1, "Restore")
    spin(250)
    t.ok(disk(sid)["deleted"] is None, "back among the notes")
    t.eq(lst.view.count(), 0, "Recently deleted empty")
    sh.delete_notes([sid])
    spin(250)
    lst.view.setCurrentRow(0)
    t.eq(lst.delete_selected(ask=False), 1, "Delete for good")
    t.ok(disk(sid) is None, "file gone")
    lst.tabs.setCurrentIndex(0)
    spin(50)


def _lum(h):
    h = h.lstrip("#")[:6]
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4   # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def inks(img, rect=None):
    """{colour: count} of the opaque pixels of a QImage (in rect)."""
    from PyQt6.QtCore import QRect
    rect = rect or QRect(0, 0, img.width(), img.height())
    seen = {}
    for y in range(rect.top(), rect.bottom() + 1):
        for x in range(rect.left(), rect.right() + 1):
            c = img.pixelColor(x, y)
            if c.alpha() > 200:
                seen[c.name()] = seen.get(c.name(), 0) + 1
    return seen


def best_contrast(img, bg, rect=None):
    return max((contrast(c, bg) for c in inks(img, rect)), default=0.0)


def swatches():
    """Colour swatches stand out in both looks: the Colour menu dots and the list's colour bar
    (the pale light-look colours alone were 1.0-1.4:1 on the light menu / card)."""
    from PyQt6.QtCore import QRect
    from PyQt6.QtGui import QImage, QPainter
    from PyQt6.QtWidgets import QStyleOptionViewItem
    w = next(iter(sh.windows.values()))
    m = w.make_colour_menu()
    z = sh.lk.px(16)
    for a, c in zip(m.actions(), store.COLOURS):
        img = a.icon().pixmap(z, z).toImage()
        worst = min(best_contrast(img, look.C["bar"]), best_contrast(img, look.C["hover"]))   # menu, hovered row
        t.ok(worst >= 3.0, "Colour menu: the %s dot is visible in the %s look" % (c, MODE), round(worst, 2))
    lst = sh.show_list()
    spin(100)
    deleg = lst.view.itemDelegate()
    for c in store.COLOURS:
        img = QImage(sh.lk.px(300), sh.lk.px(58), QImage.Format.Format_ARGB32)
        img.fill(QColor(look.C["window"]))
        opt = QStyleOptionViewItem()
        opt.rect = QRect(0, 0, img.width(), img.height())
        idx = lst.view.model().index(0, 0)
        old = idx.data(appmod_role())
        lst.view.item(0).setData(appmod_role(), dict(old, colour=c))
        p = QPainter(img)
        deleg.paint(p, opt, lst.view.model().index(0, 0))
        p.end()
        lst.view.item(0).setData(appmod_role(), old)
        bar = QRect(sh.lk.px(6), sh.lk.px(3), sh.lk.px(5), img.height() - sh.lk.px(6))
        got = best_contrast(img, look.C["card"], bar)
        t.ok(got >= 3.0, "notes list: the %s bar is visible on the %s card" % (c, MODE), round(got, 2))


def theme_live():
    """A dark <-> light switch while the list is open re-tints the search glass at once (it kept
    the old dim colour: 2.4:1 on the new field). The shell-wide switch: follow's restyle only."""
    lst = sh.show_list()
    spin(100)
    z = sh.lk.px(16)
    old_env = os.environ.get("NFUA_SHELL_THEME")
    sh.follow.set_pin("follow")
    for mode in ("light" if MODE == "dark" else "dark", MODE):
        os.environ["NFUA_SHELL_THEME"] = mode
        sh.follow.apply()
        spin(150)
        C = look.table(mode)
        t.eq(look.MODE["now"], mode, "switched to %s" % mode)
        seen = inks(lst.search_act.icon().pixmap(z, z).toImage())
        ink = max(seen, key=seen.get) if seen else None
        t.eq(ink, C["text_dim"], "search glass in the %s dim text colour" % mode)
        t.ok(ink and contrast(ink, C["field"]) >= 4.5, "search glass readable on the %s field" % mode,
             "%s on %s" % (ink, C["field"]))
    if old_env is None:
        os.environ.pop("NFUA_SHELL_THEME", None)
    else:
        os.environ["NFUA_SHELL_THEME"] = old_env
    sh.follow.set_pin(MODE)
    spin(100)
    t.eq(look.MODE["now"], MODE, "back to %s" % MODE)
    # 1366x768 at 100 %: the list's smallest size fits a work area with a 40 px bar
    mh = lst.minimumSizeHint()
    t.ok(mh.width() / sh.lk.s <= 1366 and mh.height() / sh.lk.s <= 728, "notes list fits 1366x768 at 100 %",
         (mh.width() / sh.lk.s, mh.height() / sh.lk.s))


def appmod_role():
    from nfua_sticky.ui import notes_list
    return notes_list.ROLE


def gate():
    w = next(iter(sh.windows.values()))
    before = disk(w.nid)
    n = len(os.listdir(store.notes_dir()))
    for var, val in (("CLAUDE_GUI_TEST", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "work")):
        os.environ[var] = val
        try:
            w.edit.insertPlainText(" gated")
            t.ok(not w.flush(), "gated (%s): the save is refused" % var)
            t.ok(store.GATE_TEXT in w.last_error, "gated (%s): reason kept" % var, w.last_error)
            t.eq(sh.new_note(), None, "gated (%s): no new note" % var)
            t.eq(sh.delete_notes([w.nid]), 0, "gated (%s): no delete" % var)
            t.eq(json.loads(sh.command("STATUS", None))["visible_notes"], 1, "STATUS still answers (%s)" % var)
            t.eq(disk(w.nid), before, "gated (%s): the file is unchanged" % var)
            t.eq(len(os.listdir(store.notes_dir())), n, "gated (%s): no file made" % var)
        finally:
            del os.environ[var]
    t.ok(w.flush(), "after the gate the save goes through")
    # M-116: unified 16 px monochrome tray icon renders cleanly in dark (#ffffff) and light (#1a1a1a)
    for mode, want_hex in (("dark", "#ffffff"), ("light", "#1a1a1a")):
        img = trayicon.tray_pixmap(16, mode=mode).toImage()
        opaque = {img.pixelColor(x, y).name() for y in range(16) for x in range(16)
                  if img.pixelColor(x, y).alpha() == 255}
        gray = all(max(c.red(), c.green(), c.blue()) - min(c.red(), c.green(), c.blue()) <= 1
                   and abs(c.red() - QColor(want_hex).red()) <= 10
                   for y in range(16) for x in range(16)
                   for c in (img.pixelColor(x, y),) if c.alpha() > 0)
        t.ok(opaque == {want_hex} and gray, "M-116 tray icon %s monochrome ink" % mode, opaque)


def close_save_error():
    """ENOSPC / save failure on closeEvent must warn and keep the note open without losing content."""
    import errno
    from PyQt6.QtWidgets import QMessageBox
    w = sh.new_note("keep on disk failure")
    t.ok(w is not None and w.nid in sh.windows, "note created for close error test")
    nid = w.nid
    w.edit.moveCursor(QTextCursor.MoveOperation.End)
    w.edit.insertPlainText(" + unsaved edit")
    warnings = []
    real_save = store.save
    real_warn = QMessageBox.warning

    def fail_save(_note):
        raise OSError(errno.ENOSPC, "No space left on device")

    store.save = fail_save
    QMessageBox.warning = lambda parent, title, text, *a, **kw: warnings.append((title, text)) or QMessageBox.StandardButton.Ok
    try:
        w.close()
        spin(50)
        t.ok(nid in sh.windows and w.isVisible(), "closeEvent ENOSPC: note stays open")
        t.ok(w.dirty, "closeEvent ENOSPC: note stays dirty")
        t.eq(w.edit.toPlainText(), "keep on disk failure + unsaved edit", "closeEvent ENOSPC: content intact")
        t.ok("No space left on device" in w.last_error, "closeEvent ENOSPC: last_error recorded", w.last_error)
        t.ok(warnings and "No space left on device" in warnings[-1][1], "closeEvent ENOSPC: warning shown", warnings)
        # Delete when save fails also refuses to discard the note
        warnings.clear()
        w.delete()
        spin(50)
        t.ok(nid in sh.windows and w.isVisible() and not w.deleting and warnings,
             "delete ENOSPC: note stays open and deleting reset")
    finally:
        store.save = real_save
        QMessageBox.warning = real_warn
    w.flush(force=True)
    t.eq(disk(nid)["text"], "keep on disk failure + unsaved edit", "after error clears, flush saves content")
    w.delete()
    spin(50)
    sh.forget_notes([nid])


def quitting():
    w = next(iter(sh.windows.values()))
    nid = w.nid
    w.edit.insertPlainText(" last words")
    sh.quit()
    spin(50)
    d = disk(nid)
    t.ok(d["text"].endswith("last words"), "quit saves what was typed in the pause")
    t.ok(d["open"], "quit keeps the note open for the next start")
    sh.quitting = False
    t.eq(sh.open_saved(), 1, "the next start opens it again")
    w = sh.windows[nid]
    spin(50)
    t.eq(w.edit.toPlainText(), d["text"], "with its text")
    sh.lk.s = 1.0
    w.restyle()
    t.eq(w.edit.font().pixelSize(), 12, "at 100 % the same note has 12 px text (no size saved in it)")
    sh.lk.s = 2.0
    w.restyle()


for fn in (first_start, typing, formatting, context_menu, colours, place_and_reopen, notes_list, swatches, theme_live,
           gate, close_save_error, quitting):
    t.section(fn)
testing.qt_exit(t)
