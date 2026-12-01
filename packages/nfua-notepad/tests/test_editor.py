"""Behaviour tests for the editor and the Notepad window (offscreen).

    QT_QPA_PLATFORM=offscreen python3 tests/test_editor.py
"""

import errno
import os
import random
import re
import stat
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

os.environ["QT_QPA_PLATFORM"] = "offscreen"     # never the real desktop (the Xfce session exports xcb + DISPLAY)
os.environ.pop("DISPLAY", None)
os.environ["NFUA_NOTEPAD_SETTINGS"] = os.path.join(C.SANDBOX, "settings-editor.json")
if os.path.exists(os.environ["NFUA_NOTEPAD_SETTINGS"]):      # every run starts from the defaults (a leftover zoom changed the counts)
    os.unlink(C.fenced(os.environ["NFUA_NOTEPAD_SETTINGS"]))

from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

import dialogs as D
import editor as E
import notepad as N
from nfua_common import testing
import textio as T

K = Qt.Key
M = Qt.KeyboardModifier
FAIL = []
PASSED = [0]


def _rb(path):
    with open(path, "rb") as f:
        return f.read()


def check(cond, msg):
    if cond:
        PASSED[0] += 1
    else:
        FAIL.append(msg)
        print("FAIL:", msg)


qa = QApplication.instance() or QApplication(["np"])
app = N.NotepadApp(qa)
app.set_style(False)
SB = C.fresh_dir("editor")

# scripted answers for prompts / messages
ANSWERS = []
SEEN = []


def fake_ask(self):
    title = self.findChild(D.QLabel, "PromptInstruction")
    SEEN.append(title.text() if title else self.windowTitle())
    return ANSWERS.pop(0) if ANSWERS else self.cancel_index


D.Prompt.ask = fake_ask
D.message = lambda parent, title, text, icon=None: SEEN.append(text)


def window(text=None, wrap=False, size=(800, 500)):
    w = app.new_window(show=False)
    w.resize(*size)
    w.show()
    w.ed.set_wrap(wrap)
    if text is not None:
        w.ed.insert_text(text)
        w.ed.set_clean()
        w.ed.undo_stack.clear()
        w.ed.undo_idx = w.ed.clean_idx = 0
        w.ed.set_cursor((0, 0))
    qa.processEvents()
    w.ed.setFocus()
    return w


def done(w):
    w.ed.clean_idx = w.ed.undo_idx
    w.close()
    qa.processEvents()


def type_text(widget, s):
    from PyQt6.QtGui import QKeyEvent
    from PyQt6.QtCore import QEvent
    for ch in s:
        if ch == " ":
            QTest.keyClick(widget, K.Key_Space)
            continue
        if ch.isascii() and ch.isalnum():
            QTest.keyClicks(widget, ch)
            continue
        for t in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QApplication.sendEvent(widget, QKeyEvent(t, 0, M.NoModifier, ch))


def keys(w, *seq):
    for item in seq:
        if isinstance(item, str):
            type_text(w.ed, item)
        elif isinstance(item, tuple):
            QTest.keyClick(w.ed, item[0], item[1])
        else:
            QTest.keyClick(w.ed, item)
        w.ed.viewport().repaint()


def text(w):
    return w.ed.buf.full_text()


def load(w, path):
    w.open_path(path, confirmed=True)
    while w.loader is not None:
        qa.processEvents()
    qa.processEvents()


# ------------------------------------------------------------------------------------------
def test_typing_and_undo():
    w = window()
    keys(w, "hello", K.Key_Space, "world", K.Key_Return, "Привіт")
    check(text(w) == "hello world\nПривіт", f"typing: {text(w)!r}")
    check(w.windowTitle() == "*Untitled - Notepad", "title shows *")
    check(w.ed.line_col() == (2, 7), f"Ln/Col {w.ed.line_col()}")
    n = 0
    while w.ed.can_undo():
        w.ed.undo()
        n += 1
    check(text(w) == "", "undo all empties")
    check(2 <= n <= 6, f"typing undo groups: {n}")
    check(w.windowTitle() == "Untitled - Notepad", "title clean after undo")
    while w.ed.can_redo():
        w.ed.redo()
    check(text(w) == "hello world\nПривіт", "redo all")
    keys(w, (K.Key_Backspace, M.ControlModifier))
    check(text(w) == "hello world\n", f"ctrl+backspace: {text(w)!r}")
    keys(w, K.Key_Backspace)
    check(text(w) == "hello world", "backspace joins lines")
    keys(w, (K.Key_Home, M.ControlModifier), (K.Key_Delete, M.ControlModifier))
    check(text(w) == "world", f"ctrl+delete: {text(w)!r}")
    keys(w, (K.Key_End, M.ShiftModifier), "X")
    check(text(w) == "X", "typing replaces selection")
    keys(w, K.Key_Tab)
    check(text(w) == "X\t", "tab inserts a tab")
    done(w)


def test_navigation():
    w = window("one two  three\nfour\n\nfive six")
    ed = w.ed
    keys(w, (K.Key_Right, M.ControlModifier))
    check(ed.cur == (0, 4), f"ctrl+right {ed.cur}")
    keys(w, (K.Key_Right, M.ControlModifier))
    check(ed.cur == (0, 9), f"ctrl+right skips spaces {ed.cur}")
    keys(w, (K.Key_Left, M.ControlModifier))
    check(ed.cur == (0, 4), f"ctrl+left {ed.cur}")
    keys(w, K.Key_End)
    check(ed.cur == (0, 14), "end")
    keys(w, K.Key_Down)
    check(ed.cur == (1, 4), f"down clamps to short line {ed.cur}")
    keys(w, K.Key_Down, K.Key_Down)
    check(ed.cur[0] == 3 and ed.cur[1] >= 8, f"down keeps the column {ed.cur}")
    keys(w, (K.Key_Home, M.ControlModifier | M.ShiftModifier))
    check(ed.selection() == ((0, 0), ed.anc), "ctrl+shift+home selects to start")
    check(ed.selected_text() == "one two  three\nfour\n\nfive six"[:len(ed.selected_text())], "selected text")
    keys(w, K.Key_Right)
    check(not ed.has_selection(), "right collapses selection")
    ed.select_all()
    check(ed.selected_text() == "one two  three\nfour\n\nfive six", "select all")
    done(w)


def test_mixed_eol_editing():
    p = C.write(os.path.join(SB, "mixed.txt"), b"a\r\nb\nc\rd")
    w = window()
    load(w, p)
    ed = w.ed
    ed.set_cursor((0, 1))
    keys(w, K.Key_Delete)                         # joins line a and b (removes CRLF)
    check(ed.buf.full_text() == "ab\nc\rd", f"delete joins: {ed.buf.full_text()!r}")
    keys(w, K.Key_Return)                         # new break uses the dominant/default EOL
    ed.undo()
    ed.undo()
    check(ed.buf.full_text() == "a\r\nb\nc\rd", "undo restores the original EOLs")
    check(not ed.is_modified(), "clean after undo")
    ed.convert_eol("\r\n")
    check(ed.buf.full_text() == "a\r\nb\r\nc\r\nd", "convert all EOLs")
    w.file_save()
    check(_rb(p) == b"a\r\nb\r\nc\r\nd", "converted file saved")
    ed.undo()
    check(ed.buf.full_text() == "a\r\nb\nc\rd" and ed.is_modified(), "EOL conversion undo")
    done(w)


def test_clipboard():
    w = window("first line\nsecond")
    ed = w.ed
    ed.select((0, 0), (1, 3))
    w.copy()
    check(QApplication.clipboard().text() == "first line\nsec", "copy")
    w.cut()
    check(text(w) == "ond", "cut")
    ed.set_cursor((0, 3))
    w.paste()
    check(text(w) == "ondfirst line\nsec", "paste")
    QApplication.clipboard().setText("x\r\ny\rz")
    w.paste()
    check(text(w) == "ondfirst line\nsecx\ny\nz", f"paste normalises newlines {text(w)!r}")
    ed.undo()
    ed.undo()
    ed.undo()
    check(text(w) == "first line\nsecond", f"undo cut/paste {text(w)!r}")
    done(w)


def test_find_replace():
    w = window("Alpha beta ALPHA gamma\nalpha\nПРИВІТ привіт")
    st = app.settings["find"]
    st.update(what="alpha", case=False, wrap=False, down=True)
    SEEN.clear()
    w.ed.set_cursor((0, 0))
    check(w.find_next(True) and w.ed.selection() == ((0, 0), (0, 5)), "find 1")
    check(w.find_next(True) and w.ed.selection() == ((0, 11), (0, 16)), "find 2")
    check(w.find_next(True) and w.ed.selection() == ((1, 0), (1, 5)), "find 3")
    check(not w.find_next(True) and SEEN and "Cannot find" in SEEN[-1], "not found message")
    st["wrap"] = True
    check(w.find_next(True) and w.ed.selection() == ((0, 0), (0, 5)), "wrap around")
    check(w.find_next(False) and w.ed.selection() == ((1, 0), (1, 5)), "find previous wraps")
    st.update(case=True, wrap=False)
    w.ed.set_cursor((0, 0))
    check(w.find_next(True) and w.ed.selection() == ((1, 0), (1, 5)), "match case")
    st.update(what="привіт", case=False)
    w.ed.set_cursor((0, 0))
    check(w.find_next(True) and w.ed.selection() == ((2, 0), (2, 6)), "Cyrillic case-insensitive")
    st.update(what="alpha", repl="Ω", case=False)
    w.ed.set_cursor((0, 0))
    w.replace_open()
    w.repl_dlg.what.setText("alpha")
    w.repl_dlg.repl.setText("Ω")
    w.repl_dlg.case.setChecked(False)
    w.repl_dlg.b_next.click()
    w.repl_dlg.b_rep.click()
    check(text(w).startswith("Ω beta ALPHA"), f"replace one {text(w)!r}")
    w.repl_dlg.b_all.click()
    check(text(w) == "Ω beta Ω gamma\nΩ\nПРИВІТ привіт", f"replace all {text(w)!r}")
    w.ed.undo()
    check(text(w).startswith("Ω beta ALPHA gamma\nalpha"), "undo replace all")
    w.repl_dlg.close()
    done(w)


def test_matcher_windows():
    rnd = random.Random(3)
    E.TextView._Matcher.WIN = 7
    try:
        for _ in range(400):
            s = "".join(rnd.choice("abAB İıx") for _ in range(rnd.randint(0, 60)))
            what = "".join(rnd.choice("abAB") for _ in range(rnd.randint(1, 3)))
            case = rnd.random() < 0.5
            mt = E.TextView._Matcher(what, case)
            rx = re.compile(re.escape(what), 0 if case else re.I)
            start = rnd.randint(0, len(s))
            m = rx.search(s, start)
            got = mt.search(s, start)
            # str.lower and re.I agree on these letters; both find the same first match
            check(got == ((m.start(), m.end()) if m else None), f"matcher fwd {s!r} {what!r} {start} {got} {m}")
            ms = [x for x in rx.finditer(s, 0, start)]
            got = mt.rsearch(s, start)
            exp = (ms[-1].start(), ms[-1].end()) if ms else None
            if got != exp and exp is not None and got is not None:
                # overlapping matches: rfind returns the last start, finditer the last non-overlapping
                check(s[got[0]:got[1]].lower() == what.lower() and got[1] <= start, f"matcher back {s!r}")
            else:
                check(got == exp, f"matcher back {s!r} {what!r} {start} {got} {exp}")
    finally:
        E.TextView._Matcher.WIN = 1 << 20


def test_goto_and_timedate():
    w = window("1\n2\n3\n4")
    w.ed.set_cursor((3, 0))
    d = D.GoToDialog(w, 4, 4)
    d.edit.setText("2")
    d._go()
    check(d.line == 2, "goto valid")
    SEEN.clear()
    d = D.GoToDialog(w, 1, 4)
    d.edit.setText("9")
    d._go()
    check(d.line is None and SEEN and "beyond" in SEEN[-1], "goto beyond total")
    w.ed.set_cursor((0, 1))
    w.time_date()
    check(re.search(r"\d", w.ed.buf.line(0)[1:]) is not None, f"time/date inserted {w.ed.buf.line(0)!r}")
    done(w)


def test_wrap_navigation():
    words = " ".join(f"word{i}" for i in range(400))
    body = "\n".join([words, "short", words + " end", "x" * 20000, "last"])
    for wrap, zoom in ((True, 100), (False, 100), (True, 130), (False, 130)):     # 130 % was an accident of a leftover settings file
        w = window(body, wrap=wrap, size=(600, 400))
        w.ed.set_zoom(zoom)
        qa.processEvents()
        ed = w.ed
        seen_lines = set()
        prev = ed.cur
        steps = 0
        while steps < 5000:
            keys(w, K.Key_Down)
            steps += 1
            seen_lines.add(ed.cur[0])
            check(ed.cur >= prev, f"down never goes back (wrap={wrap} zoom={zoom}) {prev}->{ed.cur}")
            if ed.cur == prev:
                break
            prev = ed.cur
        check(ed.cur[0] == 4, f"down reaches the last line (wrap={wrap} zoom={zoom}) {ed.cur}")
        check(seen_lines >= {1, 2, 3, 4}, f"down visits every line (wrap={wrap} zoom={zoom})")
        up_steps = 0
        while ed.cur != (0, 0) and up_steps < 5000:
            keys(w, K.Key_Up)
            up_steps += 1
        check(ed.cur == (0, 0) or ed.cur[0] == 0, f"up reaches the top (wrap={wrap} zoom={zoom})")
        check(abs(up_steps - steps) <= 2, f"up/down step counts match (wrap={wrap} zoom={zoom}) {up_steps} vs {steps}")
        # caret must stay visible when moving to the end
        keys(w, (K.Key_End, M.ControlModifier))
        check(ed.caret_rect() is not None, f"caret visible after ctrl+end (wrap={wrap} zoom={zoom})")
        # right arrow through a segment boundary of the 20000-char line
        ed.set_cursor((3, E.SEG - 3))
        cols = []
        for _ in range(8):
            keys(w, K.Key_Right)
            cols.append(ed.cur[1])
        check(cols == list(range(E.SEG - 2, E.SEG + 6)), f"right across a segment boundary {cols}")
        # click maps back to the caret position
        rc = ed.caret_rect()
        if rc is not None:
            pos = ed.pos_at(rc.x() + 0.5, rc.y() + ed.row_h / 2)
            check(pos == ed.cur, f"click at caret gives caret pos (wrap={wrap} zoom={zoom}) {pos} vs {ed.cur}")
        done(w)
    app.settings["zoom"] = 100


def test_editor_fuzz():
    rnd = random.Random(9)
    w = window("start\r\nline two\r\n", size=(500, 300))
    ed = w.ed
    ed.buf.default_eol = "\r\n"
    original = ed.buf.full_text()
    for step in range(600):
        op = rnd.random()
        n = len(ed.buf)
        l = rnd.randrange(n)
        c = rnd.randint(0, len(ed.buf.line(l)))
        ed.set_cursor((l, c))
        if op < 0.3:
            keys(w, rnd.choice(["a", "ї", " ", "😀", "\t"]))
        elif op < 0.4:
            keys(w, K.Key_Return)
        elif op < 0.55:
            keys(w, K.Key_Backspace)
        elif op < 0.65:
            keys(w, K.Key_Delete)
        elif op < 0.75:
            l2 = rnd.randrange(n)
            ed.select((l, c), (l2, rnd.randint(0, len(ed.buf.line(l2)))))
            ed.insert_text(rnd.choice(["", "X", "multi\nline\r\ntext", "\n"]))
        elif op < 0.85:
            ed.set_wrap(rnd.random() < 0.5)
        elif op < 0.95:
            ed.undo()
        else:
            ed.redo()
    final = ed.buf.full_text()
    while ed.can_undo():
        ed.undo()
    check(ed.buf.full_text() == original, "fuzz: undo everything returns the original")
    check(not ed.is_modified(), "fuzz: clean at the original")
    while ed.can_redo():
        ed.redo()
    check(ed.buf.full_text() == final, "fuzz: redo everything returns the final text")
    done(w)


def test_save_prompts_and_files():
    p = C.write(os.path.join(SB, "prompt.txt"), b"abc")
    w = window()
    load(w, p)
    keys(w, "X")
    SEEN.clear()
    ANSWERS[:] = [2]                      # Cancel
    w.close()
    qa.processEvents()
    check(w in app.windows, "cancel keeps the window")
    ANSWERS[:] = [0]                      # Save
    w.close()
    qa.processEvents()
    check(w not in app.windows and _rb(p) == b"Xabc", "save on close")
    w = window()
    load(w, p)
    keys(w, "Y")
    ANSWERS[:] = [1]                      # Don't Save
    w.close()
    qa.processEvents()
    check(w not in app.windows and _rb(p) == b"Xabc", "don't save on close")


def test_unencodable_and_readonly():
    p = C.write(os.path.join(SB, "cp.txt"), "Привіт світ".encode("cp1251"))
    w = window()
    load(w, p)
    check(w.enc.key == "cp1251", "cp1251 detected")
    w.ed.set_cursor(w.ed.doc_end())
    keys(w, "😀")
    SEEN.clear()
    ANSWERS[:] = [0]                      # Save as UTF-8
    check(w.file_save(), "save after choosing UTF-8")
    check(SEEN and "can't be saved as CP1251" in SEEN[0], f"unencodable prompt {SEEN}")
    check(_rb(p) == "Привіт світ😀".encode("utf-8") and w.enc.key == "utf-8", "saved as UTF-8")
    done(w)
    # read-only file: save fails with a message, nothing changes, Save As is offered
    ro = C.write(os.path.join(SB, "ro.txt"), b"read only\n")
    os.chmod(ro, 0o444)
    w = window()
    load(w, ro)
    keys(w, "Z")
    SEEN.clear()
    opened = []
    orig_fd = D.FileDialog.exec
    D.FileDialog.exec = lambda self: opened.append(1) or 0
    try:
        ok = w.file_save()
    finally:
        D.FileDialog.exec = orig_fd
    check(not ok and SEEN and "Access is denied" in SEEN[0] and opened, f"read-only save {SEEN} {opened}")
    check(_rb(ro) == b"read only\n", "read-only file untouched")
    os.chmod(ro, 0o644)
    done(w)


def test_disk_changed():
    p = C.write(os.path.join(SB, "changed.txt"), b"v1")
    w = window()
    load(w, p)
    keys(w, "A")
    time.sleep(0.01)
    C.write(p, b"v2 from another program")
    SEEN.clear()
    ANSWERS[:] = [1]                       # Cancel
    check(not w.file_save(), "changed file: cancel")
    check(SEEN and "changed by another program" in SEEN[0], "changed prompt shown")
    check(_rb(p) == b"v2 from another program", "other program's data kept")
    ANSWERS[:] = [0]
    check(w.file_save() and _rb(p) == b"Av1", "save anyway")
    done(w)


def test_atomic_save():
    buf = T.Buffer(["new", "content"], ["\n", "\n"], "\n")
    e = T.BY_KEY["utf-8"]
    p = C.write(os.path.join(SB, "perm.txt"), b"old")
    os.chmod(p, 0o640)
    T.save_file(p, buf, e)
    check(stat.S_IMODE(os.stat(p).st_mode) == 0o640 and _rb(p) == b"new\ncontent", "permissions kept")
    # symlink stays a symlink
    target = C.write(os.path.join(SB, "target.txt"), b"old")
    link = os.path.join(SB, "link.txt")
    os.symlink("target.txt", C.fenced(link))
    T.save_file(link, buf, e)
    check(os.path.islink(link) and _rb(target) == b"new\ncontent", "write through symlink")
    # hard link: written in place so both names see the new text
    h1 = C.write(os.path.join(SB, "h1.txt"), b"old")
    h2 = os.path.join(SB, "h2.txt")
    os.link(h1, C.fenced(h2))
    T.save_file(h1, buf, e)
    check(_rb(h2) == b"new\ncontent", "hard link updated in place")
    # a failing rename leaves the old file and no temp files
    p2 = C.write(os.path.join(SB, "fail.txt"), b"precious")
    real = os.replace

    def boom(a, b):
        raise OSError(errno.ENOSPC, "No space left on device")
    os.replace = boom
    try:
        try:
            T.save_file(p2, buf, e)
            check(False, "failing save raised")
        except OSError:
            pass
    finally:
        os.replace = real
    check(_rb(p2) == b"precious", "failed save keeps the old file")
    check(not [n for n in os.listdir(SB) if n.endswith(".nptmp")], "no temp files left")
    # a failing write (unencodable) leaves the old file too
    bad = T.Buffer(["ok", "😀"], ["\n", "\n"], "\n")
    try:
        T.save_file(p2, bad, T.BY_KEY["cp1251"])
        check(False, "unencodable raises")
    except UnicodeEncodeError:
        pass
    check(_rb(p2) == b"precious", "unencodable save keeps the old file")
    check(not [n for n in os.listdir(SB) if n.endswith(".nptmp")], "no temp files left (encode error)")
    # read-only folder: in place with a backup
    d = os.path.join(SB, "rofolder")
    os.makedirs(d)
    f = C.write(os.path.join(d, "x.txt"), b"old")
    os.chmod(d, 0o555)
    try:
        T.save_file(f, buf, e)
        check(_rb(f) == b"new\ncontent", "read-only folder: saved in place")
    finally:
        os.chmod(d, 0o755)


def test_misc_window():
    w = window("zoom me")
    z = w.ed.zoom
    ev = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, 120), Qt.MouseButton.NoButton,
                     M.ControlModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(w.ed.viewport(), ev)
    check(w.ed.zoom == z + 10 and w.status.cells["zoom"] == f"{z + 10}%", "ctrl+wheel zoom")
    w.set_zoom(100)
    w.a_wrap.setChecked(True)
    check(w.ed.wrap and app.settings["wrap"], "word wrap setting")
    w.a_wrap.setChecked(False)
    # drop a file
    p = C.write(os.path.join(SB, "dropped.txt"), "dropped ✓\r\n".encode())
    w.ed.set_clean()
    w._dropped([p])
    while w.loader is not None:
        qa.processEvents()
    check(w.path == p and text(w) == "dropped ✓\r\n" and w.status.cells["eol"] == "CRLF", "drop opens")
    done(w)
    # standard input
    w = window()
    w.open_bytes("з stdin\n".encode("utf-8"))
    while w.loader is not None:
        qa.processEvents()
    check(text(w) == "з stdin\n" and w.ed.is_modified() and w.path is None, "stdin opens as unsaved")
    done(w)
    # missing file from the command line: offer to create
    SEEN.clear()
    ANSWERS[:] = [0]
    missing = os.path.join(SB, "new-file.txt")
    w = window()
    w.open_path(missing, confirmed=True, create_missing_ask=True)
    check(w.path == missing and SEEN and "Cannot find" in SEEN[0], "create missing file prompt")
    keys(w, "hi")
    w.file_save()
    check(_rb(missing) == b"hi", "missing file created on save")
    done(w)


def test_settings_saved():
    w = window()
    w.set_zoom(130)
    w.close()
    qa.processEvents()
    import json
    data = json.loads(_rb(os.environ["NFUA_NOTEPAD_SETTINGS"]))
    check(data["zoom"] == 130 and data["width"] == 800, f"settings saved {data['zoom']} {data['width']}")
    app.settings["zoom"] = 100


def test_window_place_on_screen():
    """A place saved on a screen that is gone (nfua_common winstate.fit) comes back on screen."""
    s = app.settings
    keep, wins = dict(x=s["x"], y=s["y"], width=s["width"], height=s["height"]), list(app.windows)
    try:
        app.windows[:] = []
        for x, y in ((50000, 50000), (-30000, -30000), (None, None)):
            s["x"], s["y"], s["width"], s["height"] = x, y, 500, 400
            w = app.new_window(show=False)
            w.show()
            qa.processEvents()
            a = w.screen().availableGeometry()
            if x is not None:
                inside = a.x() <= w.x() < a.right() - 40 and a.y() <= w.y() < a.bottom() - 20
                check(inside, f"saved place ({x},{y}) not brought on screen: {w.x()},{w.y()} in {a}")
            check(w.width() <= a.width() and w.height() <= a.height(), "size larger than the screen")
            w.ed.clean_idx = w.ed.undo_idx
            w._force_close = True
            w.close()
            app.windows[:] = []
        s["x"], s["y"] = 100, 100
        s["width"], s["height"] = 500, 400
        w = app.new_window(show=False)
        check((w.width(), w.height()) == (500, 400), "normal place changed size")
        w._force_close = True
        w.close()
    finally:
        app.windows[:] = wins
        s["x"], s["y"], s["width"], s["height"] = keep["x"], keep["y"], keep["width"], keep["height"]


def test_print_pdf():
    from PyQt6.QtGui import QPdfWriter, QPageSize
    from PyQt6.QtPrintSupport import QPrinter
    buf = T.Buffer([f"line {i} " + "word " * 30 for i in range(200)], None, "\n")
    out = os.path.join(SB, "print.pdf")
    pr = QPrinter(QPrinter.PrinterMode.HighResolution)
    pr.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    pr.setOutputFileName(C.fenced(out))
    pages = D.print_document(pr, buf, "Liberation Mono", 11, "", dict(D.DEFAULT_PAGE), "test.txt")
    data = _rb(out)
    check(data.startswith(b"%PDF") and pages >= 5 and data.count(b"/Type /Page\n") + data.count(b"/Type /Page\r") + data.count(b"/Type /Page ") >= 1,
          f"print to PDF: {pages} pages, {len(data)} bytes")
    check(D.expand_codes("&lFile &f&rPage &p &&", "a.txt", 3) == ("File a.txt", "", "Page 3 &"), "header codes")


def test_load_cancel_and_binary_prompt():
    big = C.write(os.path.join(SB, "big.txt"), b"0123456789abcdef\n" * (3 << 20))       # 51 MB
    w = window()
    w.open_path(big, confirmed=True)
    check(w.loader is not None and w.ed.read_only, "loading in the background")
    qa.processEvents()
    w.close()                                      # closing while loading cancels it
    for _ in range(50):
        qa.processEvents()
        time.sleep(0.01)
    check(w not in app.windows, "window closes during a load")
    binp = C.write(os.path.join(SB, "bin.dat"), bytes(range(256)) * 50)
    w = window()
    SEEN.clear()
    ANSWERS[:] = [1]                               # Cancel at the binary warning
    check(w.open_path(binp, confirmed=True) is False and w.loader is None and SEEN, "binary prompt cancel")
    ANSWERS[:] = [0]
    w.open_path(binp, confirmed=True)
    while w.loader is not None:
        qa.processEvents()
    check(w.enc.key == "latin-1" and len(w.ed.buf.full_text()) == 256 * 50 - 0, f"binary opened byte-exact {w.enc.key}")
    w.file_save()
    check(_rb(binp) == bytes(range(256)) * 50, "binary saved unchanged")
    done(w)


def test_edit_menu_shortcuts_after_menu():
    w = window("abc def")
    em = w.menuBar().actions()[1].menu()
    em.aboutToShow.emit()                          # nothing selected: Copy is greyed out in the menu
    check(not w.a_copy.isEnabled(), "copy greyed in the menu without a selection")
    em.aboutToHide.emit()
    w.ed.select((0, 0), (0, 3))
    QApplication.clipboard().setText("")
    w.a_copy.trigger()
    check(QApplication.clipboard().text() == "abc", "Ctrl+C works after the menu was opened")
    done(w)


def test_super_mode():
    import syntax as SX
    p = C.write(os.path.join(SB, "code.py"), b'import os\n\ndef f(x):\n    """doc\n    more"""\n    if x:\n        return (x + 1)\n    return [x]\n')
    w = window()
    load(w, p)
    m0 = w.ed.margin_l
    w.a_super.setChecked(True)
    w.ed.viewport().repaint()
    check(w.ed.lang.name == "Python" and w.status.cells.get("lang") == "Python", "language detected + status cell")
    check(w.ed.margin_l > m0 and w.ed.gutter_w > 0, "line-number gutter")
    check(w.ed.unit == 4, f"indent unit {w.ed.unit}")
    hl = w.ed.hl
    check(hl.state_at(4) == ('"""', "string"), f"state inside docstring {hl.state_at(4)}")
    check(hl.state_at(5) is None, "state after docstring")
    w.ed.select((3, 4), (3, 7))                    # break the opening quotes
    w.ed.insert_text("x = ")
    check(hl.state_at(4) is None and hl.state_at(5) == ('"""', "string"), f"states follow edits {hl.state_at(4)} {hl.state_at(5)}")
    w.ed.undo()
    check(hl.state_at(5) is None, "states after undo")
    # typing that opens a string must repaint the lines below, not just its own line
    upd = []
    orig_update = w.ed.viewport().update
    w.ed.set_cursor((0, 0))
    w.ed.viewport().update = lambda *a: upd.append(a)
    w.ed.insert_text('"""', typing="type")
    w.ed.viewport().update = orig_update
    check(any(len(a) == 0 for a in upd), f"full repaint when the state changes {upd[:3]}")
    w.ed.undo()
    w.ed.set_cursor((6, 15))
    br = w.ed._find_brackets()
    check(br in (((6, 15), (6, 21)), ((6, 14), (6, 21))), f"bracket match {br}")
    w.choose_language(SX.BY_NAME["JSON"])
    check(w.ed.lang.name == "JSON" and w.status.cells["lang"] == "JSON", "language chooser")
    w.choose_language(None)
    check(w.ed.lang.name == "Python", "back to auto-detect")
    w.ed.viewport().repaint()
    w.a_super.setChecked(False)
    check(w.ed.margin_l == m0 and not w.status.cells.get("lang") and app.settings["super"] is False, "toggle off")
    for name, first, lang in [("a.cpp", "", "C / C++"), ("x.json", "", "JSON"), ("Makefile", "", "Makefile"),
                              ("run", "#!/bin/bash", "Shell"), ("page.html", "", "XML / HTML"),
                              ("helpers.rc", "", "INI / Config"), ("notes.txt", "hello", "Plain Text"),
                              ("q.qml", "", "JavaScript / TypeScript"), ("x.log", "", "Log"), ("README.md", "", "Markdown")]:
        got = SX.detect(name, [first]).name
        check(got == lang, f"detect {name}: {got}")
    done(w)


def test_highlighter_consistency():
    import syntax as SX
    rnd = random.Random(5)
    pieces = ["/* a", "b */", "x = 1;", '"str"', "// c", "int f() {", "}", "", "  y /* z */ w", '"""', "'''",
              "<!-- x", "y -->", "<a href='x'", "```", "# h"]
    for lang_name in ("C / C++", "Python", "XML / HTML", "Markdown", "JavaScript / TypeScript"):
        lang = SX.BY_NAME[lang_name]
        buf = T.Buffer([rnd.choice(pieces) for _ in range(700)], None, "\n")
        hl = SX.Highlighter(buf, lang)
        for step in range(40):
            buf.set_line(rnd.randrange(len(buf)), rnd.choice(pieces))
            if rnd.random() < 0.3:
                i = rnd.randrange(len(buf))
                buf.replace((i, 0), (i, 0), "new\nline")
            j = rnd.randrange(len(buf))
            st = None
            for s in buf.lines_iter(0, j):
                st = lang.tokenize(s, st)[1]
            check(hl.state_at(j) == st, f"{lang_name}: checkpointed state = full scan (line {j})")


def test_xfce_session_args_and_logout_restore():
    import session as SS
    # Xfce / any XSMP session manager relaunches with "-session <id>": Qt's, not files
    qt, files = N.split_args(["notepad", "-session", "10abc", "a.txt", "--", "-session"])
    check(qt == ["notepad", "-session", "10abc"] and files == ["a.txt", "-session"], f"split_args {qt} {files}")
    qt, files = N.split_args(["notepad", "-", "b.txt"])
    check(qt == ["notepad"] and files == ["-", "b.txt"], f"split_args stdin {qt} {files}")
    # an entry left by a logout is offered as such
    d = SS.SESSIONS
    w = SS.Writer(d)
    buf = T.Buffer(["from xfce"], None, "\n")
    w.submit("logoutentry0001", {"path": None, "enc": "utf-8", "default_eol": "\n", "reason": "logout"}, SS.snapshot(buf))
    w.flush()
    import json
    p = os.path.join(d, "logoutentry0001.json")
    with open(p) as f:
        meta = json.load(f)
    meta["owner"] = {"pid": 1, "start": -1, "boot": SS.BOOT}            # owner gone
    with open(p, "w") as f:
        json.dump(meta, f)
    SEEN.clear()
    ANSWERS[:] = [0]
    n = app.restore_orphans(None)
    for _ in range(100):
        qa.processEvents()
        if all(x.loader is None for x in app.windows):
            break
        time.sleep(0.01)
    check(n == 1 and SEEN and "before you logged out" in SEEN[0], f"logout restore prompt {SEEN}")
    restored = [x for x in app.windows if x.ed.buf.full_text() == "from xfce"]
    check(len(restored) == 1 and restored[0].ed.is_modified(), "logout entry restored, unsaved")
    for x in restored:
        x.ed.set_clean()
        x.session_delete()
        done(x)
    app.writer.flush()
    check(not os.path.exists(p), "entry removed after the restored window closed clean")


def test_file_chooser():
    """Open / Save As go through the shell's chooser (nfua_common.qt.filedialog.portal_ask, a
    stand-in here) with the Encoding box as a portal choice; no portal -> Notepad's own dialog."""
    from nfua_common.qt import filedialog as F
    calls, own = [], []
    answer = {}

    def fake_portal(mode, parent=None, title="", **kw):
        calls.append(dict(kw, mode=mode, title=title))
        a = answer.get("r")
        if isinstance(a, Exception):
            raise a
        return a
    real_portal, real_exec, real_path, real_enc = F.portal_ask, D.FileDialog.exec, D.FileDialog.path, D.FileDialog.encoding
    F.portal_ask = fake_portal
    D.FileDialog.exec = lambda self: own.append(self.acceptMode()) or answer.get("own_ok", 0)
    D.FileDialog.path = lambda self: answer.get("own_path")
    D.FileDialog.encoding = lambda self: answer.get("own_enc")
    old_env = os.environ.pop("NFUA_COMMON_FILEDIALOG", None)
    try:
        cyr = C.write(os.path.join(SB, "cyr.txt"), "Привіт".encode("cp1251"))
        # Open, chosen, with a forced encoding
        w = window()
        answer["r"] = F.Result(paths=[cyr], filter="All Files", choices={"encoding": "cp1251"})
        w.file_open()
        while w.loader is not None:
            qa.processEvents()
        qa.processEvents()
        c = calls[-1] if calls else {}
        check(c.get("mode") == "open" and c.get("title") == "Open", f"Open asks the shell's chooser {c}")
        ch = (c.get("choices") or [[None, None, [], None]])[0]
        check(ch[0] == "encoding" and ch[3] == "auto" and ch[2][0] == ("auto", "Auto-Detect")
              and ("cp1251", "CP1251 (Cyrillic ANSI)") in ch[2], f"Open's Encoding choice {ch[:2]} {ch[3]}")
        check("Text Documents (*.txt)" in (c.get("filters") or "") and c.get("current_filter") == "Text Documents",
              f"Open's filters {c.get('filters')} {c.get('current_filter')}")
        check(w.path == cyr and w.enc.key == "cp1251" and text(w) == "Привіт", f"opened with CP1251 {w.path} {w.enc}")
        check(not own, "the own dialog stayed closed")
        # Open, cancelled
        answer["r"] = F.Result(cancelled=True)
        n = len(calls)
        w.file_open()
        check(len(calls) == n + 1 and w.path == cyr and not own, "Open cancelled: nothing changes")
        # Open, Auto-Detect
        u8 = C.write(os.path.join(SB, "u8.txt"), "добре".encode("utf-8"))
        answer["r"] = F.Result(paths=[u8], choices={"encoding": "auto"})
        w.file_open()
        while w.loader is not None:
            qa.processEvents()
        check(w.path == u8 and w.enc.key == "utf-8" and text(w) == "добре", f"Auto-Detect: UTF-8 found {w.enc}")
        done(w)
        # Save As, chosen: name without an extension + Text Documents -> .txt, encoding from the choice
        w = window("Save me")
        w.ed.insert_text("!")
        target = os.path.join(SB, "saved-as")
        answer["r"] = F.Result(paths=[target], filter="Text Documents", choices={"encoding": "utf-16-le"})
        ok = w.file_save_as()
        c = calls[-1]
        ch = c["choices"][0]
        check(c["mode"] == "save" and c["title"] == "Save As" and ch[3] == "utf-8"
              and "auto" not in [v for v, _l in ch[2]], f"Save As choice defaults to the document's {ch[3]}")
        check(ok and os.path.isfile(target + ".txt") and _rb(target + ".txt").startswith(b"\xff\xfe")
              and w.enc.key == "utf-16-le", f"saved as UTF-16 LE into .txt {ok} {w.enc}")
        # Save As, cancelled
        answer["r"] = F.Result(cancelled=True)
        w.ed.insert_text("?")
        check(w.file_save_as() is False and not own, "Save As cancelled: False, nothing written")
        # a portal that ignores the choice: Save As keeps the document's encoding
        answer["r"] = F.Result(paths=[os.path.join(SB, "nochoice.log")], filter="All Files")
        check(w.file_save_as() and w.enc.key == "utf-16-le" and w.path.endswith("nochoice.log"),
              f"no choice handed back: the document's encoding stays {w.enc}")
        check(calls[-1]["name"] == "saved-as.txt" and calls[-1]["current_filter"] == "Text Documents",
              f"Save As starts with the file's name {calls[-1]['name']} {calls[-1]['current_filter']}")
        # no portal: Notepad's own dialog, its Encoding box counts
        answer.update(r=F.PortalMissing("none"), own_ok=1, own_path=os.path.join(SB, "own.txt"), own_enc="koi8-u")
        w.ed.insert_text("к")
        ok = w.file_save_as()
        got = _rb(os.path.join(SB, "own.txt")) if ok else b""
        check(ok and own and w.enc.key == "koi8-u" and "к".encode("koi8_u") in got and got == text(w).encode("koi8_u"),
              f"no portal: the own dialog with its Encoding box {own} {w.enc} {got!r}")
        # the library's switch: qt = the own dialog only, portal = never the own dialog
        os.environ["NFUA_COMMON_FILEDIALOG"] = "qt"
        n, m = len(calls), len(own)
        answer.update(own_ok=0)
        check(w.file_save_as() is False and len(calls) == n and len(own) == m + 1, "NFUA_COMMON_FILEDIALOG=qt: own dialog")
        # Save As post-dialog .txt append overwrite confirmation (portal + own dialog)
        os.environ["NFUA_COMMON_FILEDIALOG"] = "auto"
        existing_txt = C.write(os.path.join(SB, "already-here.txt"), b"KEEP ME")
        existing_base = os.path.join(SB, "already-here")
        SEEN.clear()
        ANSWERS[:] = [1]                      # No: do not overwrite
        answer["r"] = F.Result(paths=[existing_base], filter="Text Documents", choices={"encoding": "utf-8"})
        check(w.file_save_as() is False and _rb(existing_txt) == b"KEEP ME"
              and any("already exists" in s for s in SEEN),
              f"portal Save As appended .txt overwrite declined {SEEN}")
        SEEN.clear()
        ANSWERS[:] = [0]                      # Yes: replace
        check(w.file_save_as() is True and _rb(existing_txt) != b"KEEP ME",
              "portal Save As appended .txt overwrite confirmed")
        # Own fallback FileDialog with appended .txt
        C.write(existing_txt, b"KEEP OWN")
        os.environ["NFUA_COMMON_FILEDIALOG"] = "qt"
        real_sel = D.FileDialog.selectedFiles
        D.FileDialog.selectedFiles = lambda self: [existing_base]
        try:
            SEEN.clear()
            ANSWERS[:] = [1]                  # No
            answer.update(own_ok=1, own_path=existing_txt, own_enc="utf-8")
            check(w.file_save_as() is False and _rb(existing_txt) == b"KEEP OWN"
                  and any("already exists" in s for s in SEEN),
                  f"own FileDialog appended .txt overwrite declined {SEEN}")
        finally:
            D.FileDialog.selectedFiles = real_sel
        os.environ["NFUA_COMMON_FILEDIALOG"] = "portal"
        answer.update(r=F.PortalMissing("none"))
        m = len(own)
        check(w.file_save_as() is False and len(own) == m, "NFUA_COMMON_FILEDIALOG=portal: no own dialog")
        w.ed.set_clean()
        done(w)
    finally:
        F.portal_ask, D.FileDialog.exec, D.FileDialog.path, D.FileDialog.encoding = real_portal, real_exec, real_path, real_enc
        os.environ.pop("NFUA_COMMON_FILEDIALOG", None)
        if old_env is not None:
            os.environ["NFUA_COMMON_FILEDIALOG"] = old_env


def test_recent_history():
    import pwd
    from nfua_common import recent
    real_xbel = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".local", "share", "recently-used.xbel")
    real_before = open(real_xbel, "rb").read() if os.path.exists(real_xbel) else None
    xdg_dir = os.path.join(SB, "recent_xdg")
    os.makedirs(xdg_dir, exist_ok=True)
    old_xdg = os.environ.get("XDG_DATA_HOME")
    os.environ["XDG_DATA_HOME"] = xdg_dir
    try:
        sb_xbel = recent.default_path()
        check(os.path.realpath(sb_xbel).startswith(os.path.realpath(xdg_dir) + os.sep),
              f"isolated xbel path: {sb_xbel}")
        f_open = C.write(os.path.join(SB, "recent_open.txt"), b"hello recent\n")
        w = window()
        check(w.open_path(f_open, confirmed=True), "open_path succeeds")
        while w.loader is not None:
            qa.processEvents()
        qa.processEvents()
        items_open = recent.read(limit=10)
        check(any(it["path"] == os.path.realpath(f_open) and any(a["name"] == "nfua-notepad" for a in it["apps"])
                  for it in items_open), f"M-141 open recorded: {items_open}")

        w.ed.insert_text("more ")
        check(w.file_save(), "file_save succeeds")
        items_save = recent.read(limit=10)
        open_entry = next((it for it in items_save if it["path"] == os.path.realpath(f_open)), None)
        check(open_entry is not None and any(a["name"] == "nfua-notepad" and a["count"] >= 2 for a in open_entry["apps"]),
              f"M-141 save bumped recent count: {open_entry}")

        f_save = os.path.join(SB, "recent_saved_as.txt")
        w.ed.insert_text("!")
        orig_ask = D.ask_file
        D.ask_file = lambda *a, **k: (f_save, "utf-8")
        try:
            check(w.file_save_as(), "file_save_as succeeds")
        finally:
            D.ask_file = orig_ask
        items_as = recent.read(limit=10)
        check(any(it["path"] == os.path.realpath(f_save) and any(a["name"] == "nfua-notepad" for a in it["apps"])
                  for it in items_as), f"M-141 save-as recorded: {items_as}")

        w.ed.set_clean()
        w.open_bytes(b"stdin only\n")
        while w.loader is not None:
            qa.processEvents()
        qa.processEvents()
        check(len(recent.read(limit=10)) == 2, "M-141 open_bytes does not add bogus entry")
        done(w)
    finally:
        if old_xdg is None:
            os.environ.pop("XDG_DATA_HOME", None)
        else:
            os.environ["XDG_DATA_HOME"] = old_xdg
    real_after = open(real_xbel, "rb").read() if os.path.exists(real_xbel) else None
    check(real_before == real_after, "M-141 real home recently-used.xbel untouched")


def test_about_dialog():
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QDialog
    from nfua_common import fonts
    w = window()
    orig_theme = w.settings["theme"]
    mono_fam = fonts.family("mono") or "monospace"
    try:
        for mode, want_dark in (("dark", True), ("light", False)):
            w.set_theme(mode)
            seen = []

            def inspect_and_close():
                for d in QApplication.topLevelWidgets():
                    if isinstance(d, D.AboutDialog) and d.isVisible():
                        d.ensurePolished()
                        d.title_label.ensurePolished()
                        d.keycap_labels[0].ensurePolished()
                        seen.append({
                            "title": d.windowTitle(),
                            "hdr": d.title_label.text(),
                            "ver": d.version_label.text() if d.version_label is not None else None,
                            "dark": d.dark,
                            "feats": len(d.features_list),
                            "keys": len(d.keycap_labels),
                            "title_pt": d.title_label.font().pointSizeF(),
                            "title_bold": d.title_label.font().bold(),
                            "key_fam": d.keycap_labels[0].font().family(),
                            "has_icon": d.icon_label is not None and not d.icon_label.pixmap().isNull(),
                            "has_scroll": d.shortcuts_scroll is not None,
                            "has_extra": d.extra_label is not None,
                        })
                        d.ok_button.click()

            QTimer.singleShot(20, inspect_and_close)
            w.about()
            check(len(seen) == 1, f"w.about() opened AboutDialog in {mode} mode: {seen}")
            if seen:
                s = seen[0]
                check(s["title"] == "About Notepad" and s["hdr"] == "Notepad", f"about titles ({mode}): {s}")
                check(s["ver"] == N.VERSION and s["dark"] is want_dark, f"about version/dark ({mode}): {s}")
                check(s["feats"] >= 3 and s["keys"] == len(D.NOTEPAD_SHORTCUTS), f"about counts ({mode}): {s}")
                check(s["title_pt"] > 11.0 and s["title_bold"], f"about title font ({mode}): {s}")
                check(s["key_fam"] == mono_fam, f"about keycap mono font ({mode}): {s['key_fam']!r} vs {mono_fam!r}")
                check(s["has_icon"] and s["has_scroll"] and s["has_extra"], f"about icon/scroll/extra ({mode}): {s}")
    finally:
        w.set_theme(orig_theme)
    done(w)


def test_wide_raw_escape_and_save_with_encoding_guards():
    # 1. UTF-8 with raw byte escape 0xFF -> Save with Encoding > UTF-16 LE must prompt, never byte-shift
    raw_u8 = "Привіт ".encode("utf-8") * 3 + b"\xff\nImportant text"
    p = C.write(os.path.join(SB, "raw_u8.log"), raw_u8)
    w = window()
    load(w, p)
    check(w.enc.key == "utf-8", f"detected utf-8 with raw escape: {w.enc}")
    SEEN.clear()
    ANSWERS[:] = [2]                          # Cancel
    check(w.save_with_encoding("utf-16-le") is False and _rb(p) == raw_u8 and w.enc.key == "utf-8"
          and any("can't be saved as UTF-16 LE" in s for s in SEEN),
          f"wide save cancel keeps UTF-8 bytes {SEEN}")
    SEEN.clear()
    ANSWERS[:] = [0]                          # Save as UTF-8
    check(w.save_with_encoding("utf-16-le") is True and _rb(p) == raw_u8 and w.enc.key == "utf-8",
          "wide save Save as UTF-8 keeps bytes lossless")
    SEEN.clear()
    ANSWERS[:] = [1]                          # Replace with ?
    check(w.save_with_encoding("utf-16-le") is True and w.enc.key == "utf-16-le",
          "wide save Replace with ? converts cleanly")
    saved = _rb(p)
    expected = b"\xff\xfe" + ("Привіт " * 3 + "?\nImportant text").encode("utf-16-le")
    check(saved == expected, f"no 1-byte shift corruption on Replace with ? ({len(saved)} vs {len(expected)})")
    done(w)

    # 2. Odd-length UTF-16 file edited after trailing raw byte -> prompts instead of corrupting appended text
    odd_p = C.write(os.path.join(SB, "odd16.txt"), b"\xff\xfe" + "abc".encode("utf-16-le") + b"\x00")
    w = window()
    load(w, odd_p)
    check(w.enc.key == "utf-16-le", "odd UTF-16 opened as utf-16-le")
    w.ed.set_cursor(w.ed.doc_end())
    keys(w, "d")
    SEEN.clear()
    ANSWERS[:] = [2]                          # Cancel
    check(w.file_save() is False and _rb(odd_p) == b"\xff\xfe" + "abc".encode("utf-16-le") + b"\x00",
          "edited odd UTF-16 refuses unaligned mid-stream raw byte")
    w.ed.undo()
    w.ed.set_clean()
    done(w)

    # 3. save_with_encoding guards against active loader AND external disk modifications
    p2 = C.write(os.path.join(SB, "swe.txt"), b"v1\n")
    w = window()
    load(w, p2)
    # Active loader guard (with path and without path)
    saved_loader = w.loader
    w.loader = object()
    try:
        check(w.save_with_encoding("utf-16-le") is False and _rb(p2) == b"v1\n" and w.enc.key == "utf-8",
              "save_with_encoding blocked while loader active (with path)")
    finally:
        w.loader = saved_loader
    done(w)
    w_un = window("untitled")
    w_un.loader = object()
    try:
        check(w_un.save_with_encoding("cp1251") is False and w_un.enc.key == "utf-8",
              "save_with_encoding blocked while loader active (untitled)")
    finally:
        w_un.loader = None
    done(w_un)

    # External disk change guard
    w = window()
    load(w, p2)
    time.sleep(0.01)
    C.write(p2, b"v2 external\n")
    SEEN.clear()
    ANSWERS[:] = [1]                          # Cancel external overwrite
    check(w.save_with_encoding("utf-16-le") is False and _rb(p2) == b"v2 external\n"
          and any("changed by another program" in s for s in SEEN),
          f"save_with_encoding warns on external disk change {SEEN}")
    ANSWERS[:] = [0]                          # Save Anyway
    check(w.save_with_encoding("utf-16-le") is True and _rb(p2) == b"\xff\xfe" + "v1\n".encode("utf-16-le"),
          "save_with_encoding Save Anyway proceeds")
    done(w)


def test_restore_entry_preserved_during_async_load():
    import session as SS
    import threading
    d = SS.SESSIONS
    wr = SS.Writer(d)
    buf = T.Buffer(["precious crash text"], None, "\n")
    sid = "asyncguard000001"
    wr.submit(sid, {"path": None, "enc": "utf-8", "default_eol": "\n"}, SS.snapshot(buf))
    wr.flush()
    entry = next(e for e in SS.list_entries(d) if e.sid == sid)

    gate = threading.Event()
    orig_load = entry.load

    def slow_load():
        gate.wait(5)
        return orig_load()

    entry.load = slow_load
    w = window()
    w.restore_entry(entry)
    check(w.loader is not None and not w._sess_entry and w.sid != sid,
          "session id not attached before async restore finishes")
    # Attempting File > New during load prompts and Keep for Later preserves the crash session on disk
    SEEN.clear()
    ANSWERS[:] = [0]                          # Keep for Later
    w.file_new()
    check(any("Restoring unsaved text" in s for s in SEEN), f"restore prompt shown on file_new: {SEEN}")
    check(any(e.sid == sid for e in SS.list_entries(d)), "crash session preserved on disk (Keep for Later)")
    gate.set()
    for _ in range(50):
        qa.processEvents()
        time.sleep(0.005)
    app.writer.flush()
    check(any(e.sid == sid for e in SS.list_entries(d)), "crash session still on disk after cancel")
    done(w)

    # Restore completes normally -> attaches sid, then Cancel on close keeps it, Discard removes it
    gate2 = threading.Event()
    entry2 = next(e for e in SS.list_entries(d) if e.sid == sid)
    orig_load2 = entry2.load
    entry2.load = lambda: (gate2.wait(5), orig_load2())[1]
    w2 = window()
    w2.restore_entry(entry2)
    SEEN.clear()
    ANSWERS[:] = [2]                          # Cancel close
    w2.close()
    qa.processEvents()
    check(w2 in app.windows and any(e.sid == sid for e in SS.list_entries(d)),
          "Cancel close during async restore keeps window and session")
    gate2.set()
    while w2.loader is not None:
        qa.processEvents()
    check(w2.sid == sid and w2._sess_entry and w2.ed.buf.full_text() == "precious crash text",
          "after async restore completes, window owns session and has restored text")
    w2.ed.set_clean()
    w2.session_delete()
    done(w2)
    app.writer.flush()
    check(not any(e.sid == sid for e in SS.list_entries(d)), "session cleaned up after normal finish + delete")


TESTS = [test_about_dialog, test_recent_history, test_file_chooser, test_wide_raw_escape_and_save_with_encoding_guards, test_restore_entry_preserved_during_async_load, test_xfce_session_args_and_logout_restore, test_super_mode, test_highlighter_consistency, test_print_pdf, test_load_cancel_and_binary_prompt, test_edit_menu_shortcuts_after_menu, test_typing_and_undo, test_navigation, test_mixed_eol_editing, test_clipboard, test_find_replace,
         test_matcher_windows, test_goto_and_timedate, test_wrap_navigation, test_editor_fuzz,
         test_save_prompts_and_files, test_unencodable_and_readonly, test_disk_changed, test_atomic_save,
         test_misc_window, test_settings_saved, test_window_place_on_screen]

if __name__ == "__main__":
    for t in TESTS:
        t0 = time.perf_counter()
        n = len(FAIL); p0 = PASSED[0]
        try:
            t()
        except Exception:
            import traceback
            traceback.print_exc()
            FAIL.append(f"{t.__name__} crashed")
        print(f"{'ok  ' if len(FAIL) == n else 'FAIL'} {t.__name__} ({time.perf_counter() - t0:.2f}s) +{PASSED[0] - p0}")
    import shutil
    shutil.rmtree(C.fenced(SB))
    print(f"{PASSED[0]} checks passed, {len(FAIL)} failed")
    testing.qt_exit(1 if FAIL else 0)
