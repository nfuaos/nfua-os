"""The one Sticky Notes process: the note windows, the notes list, the tray entry and the command
socket. It quits when no note and no list is open and the tray entry is off.

Socket lines (besides the hook words STATUS / GET / SET): SHOW, NEW\t<text>, LIST, RESTORE,
LISTJSON, PING, QUIT, CLOSEALL. A client from an agent session may only read (STATUS, GET, LISTJSON, PING).
"""
import json
import os
import signal

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QMenu

from nfua_common import assets, cli, config, instance, scale, theme
from nfua_common.qt import accesskeys, leave, widgets
from nfua_common.qt import assets as qassets
from nfua_common.qt import mode as qmode

from .. import APP, DISPLAY_NAME, store
from . import look, trayicon

SOCK = instance.socket_path(APP)
HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
MANIFEST = os.path.join(HERE, "assets", "slots.json")
READ_ONLY_LINES = ("STATUS", "GET", "LISTJSON", "PING")
_manifest = []


def slot_pixmap(slot, size, colour=None):
    """A picture by slot name (the app's manifest)."""
    try:
        if not _manifest:
            _manifest.append(assets.load(MANIFEST))
        r = _manifest[0].resolve(slot, size)
        return qassets.pixmap(r, size, colour=colour or look.C.get("text"))
    except Exception:
        return None


def app_icon(colour=None):
    ic = QIcon()
    for s in (16, 24, 32, 48, 64):
        pm = slot_pixmap("sticky.app", s, colour or look.NOTE_DARK["yellow"][0])
        if pm is not None and not pm.isNull():
            ic.addPixmap(pm)
    return ic


class Shell:
    def __init__(self, scale_factor=None):
        app = QApplication.instance()
        if app is None:
            with widgets.plain_platform_theme():
                app = QApplication([APP])
        from nfua_common.qt import crash
        crash.install(app, APP)
        self.app = app
        app.setApplicationName(APP)
        app.setApplicationDisplayName("")
        app.setDesktopFileName(APP)
        app.setQuitOnLastWindowClosed(False)
        if not getattr(app, "_nfua_common_accesskey_style", None):
            accesskeys.install(app)
        s = scale_factor or scale.app_scale(APP)
        self.lk = look.Look(s if s and s >= 1 else 1.0)
        app.setFont(self.lk.font())
        self.quitting = False
        self.windows = {}             # id -> NoteWindow
        self.list = None
        self.last_error = ""
        self.quit_fn = None
        self.icon = app_icon()
        app.setWindowIcon(self.icon)
        self.tray = None
        self.tray_menu = None
        self.shell_mode = theme.mode("shell")
        self.follow = qmode.follow(app, self.restyle, which="apps", colours=look.table,
                                   pin=lambda: store.settings()["theme"])
        self.follow_shell = qmode.follow(app, self.restyle_shell, which="shell", set_palette=False)
        self.make_tray(store.settings()["tray"])

    # ---- look ----------------------------------------------------------------------------------
    def slot_icon(self, slot, size, colour=None):
        pm = slot_pixmap(slot, size, colour)
        return QIcon(pm) if pm is not None and not pm.isNull() else QIcon()

    def font_size(self):
        return store.settings()["font_size"]

    def restyle(self, _colours=None, mode=None):
        if mode:
            look.use(mode)
        self.app.setStyleSheet(self.lk.qss())
        for w in list(self.windows.values()):
            w.restyle()
        if self.list is not None:
            self.list.restyle()

    def restyle_shell(self, _colours=None, mode=None):
        """The tray glyph sits on the taskbar, so its monochrome ink follows the shell mode."""
        self.shell_mode = "light" if mode == "light" else "dark"
        if self.tray is not None:
            self.tray.refresh()

    # ---- tray ----------------------------------------------------------------------------------
    def make_tray(self, on):
        if self.tray is None and not on:
            return
        if self.tray is None:
            from nfua_common.qt.tray import TrayIcon
            m = QMenu()
            m.addAction("&New note", lambda: self.new_note())
            m.addAction("Notes &list", self.show_list)
            m.addAction("&Show all notes", self.show_all)
            m.addSeparator()
            m.addAction("&Quit " + DISPLAY_NAME, self.quit)
            self.tray_menu = m
            self.tray = TrayIcon(icon=lambda: trayicon.icon(self.shell_mode),
                                 tooltip=DISPLAY_NAME + " · click for a new note",
                                 menu=m, on_click=lambda: self.new_note(), on_middle_click=self.show_list,
                                 parent=self.app, visible=on)
        else:
            self.tray.set_visible(on)

    def tray_on(self):
        return bool(self.tray is not None and self.tray.visible)

    # ---- notes ---------------------------------------------------------------------------------
    def flush_all(self):
        for w in list(self.windows.values()):
            w.flush()

    def all_notes(self):
        self.flush_all()
        notes, bad = store.load_all()
        return notes, bad

    def open_window(self, note):
        from .note import NoteWindow
        w = NoteWindow(self, note)
        self.windows[note["id"]] = w
        w.show()
        return w

    def new_place(self, near=None):
        """[x, y, w, h] for a new note: beside the note it came from, else a cascade from the
        top right of the screen."""
        px = self.lk.px
        w, h = px(300), px(280)
        scr = (near.screen() if near is not None else None) or self.app.primaryScreen()
        a = scr.availableGeometry()
        gap = px(12)
        if near is not None:
            g = near.geometry()
            if g.x() + g.width() + gap + w <= a.x() + a.width():
                return [g.x() + g.width() + gap, g.y(), w, h]
            if g.x() - gap - w >= a.x():
                return [g.x() - gap - w, g.y(), w, h]
            return [min(g.x() + px(28), a.right() - w), min(g.y() + px(28), a.bottom() - h), w, h]
        n = len([x for x in self.windows.values() if x.isVisible()])
        step = px(28) * (n % 8)
        return [a.right() - w - px(40) - step, a.y() + px(40) + step, w, h]

    def refused(self):
        why = store.gate()
        if why:
            self.last_error = why
        return why

    def new_note(self, text="", near=None):
        if self.refused():
            return None
        note = store.new_note(text, geometry=self.new_place(near))
        try:
            store.save(note)
        except (OSError, ValueError) as ex:
            self.last_error = str(ex)
            return None
        w = self.open_window(note)
        widgets.raise_window(w)
        w.edit.setFocus()
        self.refresh_list()
        return w

    def open_note(self, nid):
        w = self.windows.get(nid)
        if w is not None:
            widgets.raise_window(w)
            return w
        if self.refused():
            return None
        d = store.load(nid)
        if d is None or d["deleted"] is not None:
            return None
        d["open"] = True
        try:
            store.save(d)
        except (OSError, ValueError) as ex:
            self.last_error = str(ex)
            return None
        w = self.open_window(d)
        widgets.raise_window(w)
        self.refresh_list()
        return w

    def open_saved(self):
        """Open every note that was open when the program ended; returns how many."""
        notes, _bad = store.load_all()
        store.purge(notes)
        n = 0
        for d in sorted(notes, key=lambda d: d["created"]):
            if d["open"] and d["deleted"] is None and d["id"] not in self.windows:
                self.open_window(d)
                n += 1
        return n

    def delete_notes(self, ids):
        if self.refused():
            return 0
        n = 0
        for nid in ids:
            w = self.windows.get(nid)
            if w is not None:
                n += bool(w.delete())
                continue
            d = store.load(nid)
            if d is None:
                continue
            if store.is_empty(d):
                store.remove_file(nid)
            else:
                import time
                d.update(deleted=time.time(), open=False)
                store.save(d)
            n += 1
        self.refresh_list()
        return n

    def restore_notes(self, ids):
        if self.refused():
            return 0
        n = 0
        for nid in ids:
            d = store.load(nid)
            if d is None or d["deleted"] is None:
                continue
            d.update(deleted=None, open=False)
            store.save(d)
            n += 1
        self.refresh_list()
        return n

    def forget_notes(self, ids):
        """Remove notes for good; only notes already in "Recently deleted"."""
        if self.refused():
            return 0
        n = 0
        for nid in ids:
            d = store.load(nid)
            if d is not None and d["deleted"] is not None and nid not in self.windows:
                n += bool(store.remove_file(nid))
        self.refresh_list()
        return n

    # ---- what the windows tell -----------------------------------------------------------------
    def note_saved(self, _w):
        self.refresh_list()

    def note_closed(self, w):
        if self.windows.get(w.nid) is w:
            del self.windows[w.nid]
        self.refresh_list()
        QTimer.singleShot(0, self.maybe_quit)

    def refresh_list(self):
        if self.list is not None:
            self.list.refresh()

    # ---- windows -------------------------------------------------------------------------------
    def show_list(self):
        if self.list is None:
            from .notes_list import NotesList
            self.list = NotesList(self)
        self.list.show()
        widgets.raise_window(self.list)
        self.list.search.setFocus()
        return self.list

    def show_all(self):
        """The plain start: the open notes come up; with none open the list, with no notes at all
        a new note."""
        if not self.windows:
            self.open_saved()
        if self.windows:
            for w in self.windows.values():
                w.show()
                widgets.raise_window(w)
            return "notes"
        notes, _bad = store.load_all()
        if any(d["deleted"] is None for d in notes) or self.refused():
            self.show_list()
            return "list"
        self.new_note()
        return "new"

    def anything_open(self):
        return any(w.isVisible() for w in self.windows.values()) or (
            self.list is not None and self.list.isVisible())

    def maybe_quit(self):
        if self.quitting or self.tray_on() or self.anything_open():
            return False
        self.quit()
        return True

    def quit(self):
        """Save every note as it is (open ones stay open for the next start) and leave."""
        if self.quitting:
            return
        self.quitting = True
        for w in list(self.windows.values()):
            w.close()
        if self.list is not None:
            self.list.close()
        if self.tray is not None:
            self.tray.hide()
        if self.quit_fn:
            self.quit_fn()
        else:
            self.app.quit()

    # ---- settings and the socket ---------------------------------------------------------------
    def apply_setting(self, key, value):
        if key == "theme":
            self.follow.set_pin(value)
        elif key == "tray":
            self.make_tray(bool(value))
            QTimer.singleShot(0, self.maybe_quit)
        elif key == "font_size":
            for w in self.windows.values():
                w.restyle()

    def status(self):
        st = {"visible_notes": sum(1 for w in self.windows.values() if w.isVisible()),
              "notes": [w.status() for w in self.windows.values()],
              "list": self.list.status() if self.list is not None else {"visible": False},
              "tray": self.tray_on(), "tray_shown": bool(self.tray is not None and self.tray.tray is not None),
              "painted": all(w.paint_watch.painted for w in self.windows.values() if w.isVisible()),
              "last_error": self.last_error}
        st.update(self.follow.status_fields())
        return st

    def command(self, line, pid):
        word = line.split("\t", 1)[0].split(" ", 1)[0]
        if word not in READ_ONLY_LINES:
            why = store.peer_gate(pid)
            if why:
                return "ERR " + why

        def set_one(k, v):
            config.merge_write(store.settings_path(), {k: v})
            self.apply_setting(k, v)

        r = cli.serve_hook(line, store.KEYS, settings=lambda: config.read(store.settings_path()),
                           apply=set_one, state=self.status, pid=None)
        if r is not None:
            return r
        if line == "PING":
            return "OK"
        if line == "SHOW":
            return "OK " + self.show_all()
        if line.startswith("NEW"):
            text = line[4:] if "\t" in line else ""
            w = self.new_note(text.replace("\\n", "\n"))
            return ("OK " + w.nid) if w is not None else "ERR " + (self.last_error or "not made")
        if line == "LIST":
            self.show_list()
            return "OK"
        if line == "RESTORE":
            return "OK %d" % self.open_saved()
        if line == "LISTJSON":
            return "OK " + json.dumps(store.listing(*self.all_notes()), ensure_ascii=False)
        if line == "CLOSEALL":
            for w in list(self.windows.values()):
                w.close()
            return "OK"
        if line == "QUIT":
            return "OK", self.quit
        return "ERR unknown command"


def wake_on_signals(app, quit_fn, signals=(signal.SIGTERM, signal.SIGINT)):
    """Quit at once on SIGTERM / SIGINT. Python runs a signal handler only when the interpreter
    gets control, and Qt's loop may sleep in C for a long time (a unit restart waited 41 s), so
    the C-level handler also writes a byte into a socket pair that Qt's loop watches: the loop
    wakes, the Python handler runs. No timer, nothing while idle."""
    import socket
    from PyQt6.QtCore import QSocketNotifier
    r, w = socket.socketpair()
    r.setblocking(False)
    w.setblocking(False)
    signal.set_wakeup_fd(w.fileno(), warn_on_full_buffer=False)

    def drain():
        try:
            while r.recv(64):
                pass
        except OSError:
            pass

    note = QSocketNotifier(r.fileno(), QSocketNotifier.Type.Read, app)
    note.activated.connect(lambda *_: drain())
    for sig in signals:
        signal.signal(sig, lambda *_: QTimer.singleShot(0, quit_fn))
    return r, w, note


def main(mode="show", text=""):
    """mode: show (the plain start), new, list, restore (sign-in: the open notes only)."""
    lock = instance.lock(APP)
    first = {"show": "SHOW", "new": "NEW\t" + text.replace("\n", "\\n"), "list": "LIST", "restore": "RESTORE"}[mode]
    if lock is None:
        return 0 if instance.hand_over(SOCK, first, wait=8) else 1
    from nfua_common.qt.instance import QtLineServer
    sh = Shell()
    sh.quit_fn = sh.app.quit
    server = QtLineServer(SOCK, sh.command, parent=sh.app)
    server.listen()
    if mode == "restore":
        if store.settings()["restore"]:
            sh.open_saved()
        QTimer.singleShot(0, sh.maybe_quit)
    elif mode == "new":
        sh.open_saved()
        sh.new_note(text)
    elif mode == "list":
        sh.open_saved()
        sh.show_list()
    else:
        sh.show_all()
    sh.wake = wake_on_signals(sh.app, sh.quit)
    sh.app.exec()
    if not sh.quitting:
        sh.quitting = True
        sh.flush_all()
    server.close()
    return leave.leave(0)
