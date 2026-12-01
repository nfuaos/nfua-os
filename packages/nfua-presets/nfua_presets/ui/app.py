"""The running copy: the hidden pre-built wheel (resident, no timers while idle), the editor
window, and the command socket (WHEEL, EDIT, QUIT, the hook words).

A preset chosen on the wheel is applied by a separate short process (`run.py --apply ID`), so
the wheel never waits for Game Mode, a password prompt or a slow file system."""
import os
import signal
import subprocess
import sys
import time

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication

from nfua_common import assets, cli, config, fonts, instance, scale, theme
from nfua_common.qt import accesskeys, assets as qassets, crash, leave, mode as qmode, widgets
from nfua_common.qt.instance import QtLineServer
from nfua_presets import APP, ID, store
from nfua_presets.ui.wheel import Wheel

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
MANIFEST = os.path.join(HERE, "assets", "slots.json")
SOCK = instance.socket_path(APP)
_manifest = []


def slot_pixmap(slot, size, colour=None):
    try:
        if not _manifest:
            _manifest.append(assets.load(MANIFEST))
        r = _manifest[0].resolve(slot, size) if slot.startswith("presets.") else assets.resolve(slot, size)
        app = QApplication.instance()
        ratio = app.devicePixelRatio() if app else 1.0
        return qassets.pixmap(r, size, colour=colour or "text", ratio=ratio)
    except Exception:
        return None


def app_icon():
    from PyQt6.QtGui import QIcon
    ic = QIcon()
    for s in (16, 24, 32, 48):
        pm = slot_pixmap("presets.app", s, "accent")
        if pm is not None and not pm.isNull():
            ic.addPixmap(pm)
    return ic


def open_configurator(on_apply=None, tab="wheel"):
    """The "Start button & wheel" window, back at its last place and size
    (nfua_common.qt.winstate.remember: ~/.config/nfua/presets/windows.json, key "configurator";
    the first time 1180 x 800 centred on the pointer's screen). The wheel is a popup: never remembered."""
    from nfua_common.qt import winstate as qws
    from nfua_presets.ui.configurator import Configurator
    win = Configurator(pixmap_for=slot_pixmap, on_apply=on_apply, tab=tab)
    win.setWindowIcon(app_icon())
    win.saver = qws.remember(win, "nfua/" + ID, "configurator", default=(win.width(), win.height()))
    return win


QSS = """
QLabel#note { color: %(dim_text)s; }
QLabel#status { color: %(text)s; font-weight: 600; }
QLabel#cardTitle {
    color: %(text)s;
    font-weight: 600;
    background: transparent;
}
QLabel#cardTitle:disabled { color: %(dim_text)s; }
QFrame#surfaceCard, QFrame#effectsCard, QFrame#heroCard {
    border: 1px solid rgba(128, 128, 128, 48);
    border-radius: 8px;
    background: %(pane)s;
}
QFrame#segBar {
    border: 1px solid rgba(128, 128, 128, 56);
    border-radius: 6px;
    background: %(window)s;
    padding: 2px;
}
QListWidget#presetList, QListWidget#patList, QListWidget#ruleList {
    border: 1px solid rgba(128, 128, 128, 48);
    border-radius: 6px;
    background: %(window)s;
    padding: 4px;
}
QListWidget#presetList::item, QListWidget#patList::item, QListWidget#ruleList::item {
    padding: 5px 8px;
    border-radius: 4px;
    color: %(text)s;
}
QListWidget#presetList::item:hover, QListWidget#patList::item:hover, QListWidget#ruleList::item:hover {
    background: %(hover)s;
    color: %(text)s;
}
QListWidget#presetList::item:selected, QListWidget#patList::item:selected, QListWidget#ruleList::item:selected {
    background: %(selection)s;
    color: %(text)s;
}
QPushButton#segBtn {
    border: none;
    background: transparent;
    color: %(dim_text)s;
    padding: 4px 12px;
    border-radius: 4px;
    min-width: 0;
}
QPushButton#segBtn:hover {
    color: %(text)s;
    background: rgba(128, 128, 128, 32);
}
QPushButton#segBtn:checked {
    background: %(accent_text_bg)s;
    color: %(accent_text)s;
    font-weight: 600;
}
QPushButton#layerToggle {
    text-align: left;
    border: none;
    background: transparent;
    color: %(dim_text)s;
    padding: 3px 0;
}
QPushButton#layerToggle:hover { color: %(text)s; }
QPushButton#brushBtn {
    padding: 3px 8px;
    border-radius: 4px;
    border: 1px solid rgba(128, 128, 128, 56);
    min-width: 0;
}
QPushButton#brushBtn:checked {
    border: 2px solid %(accent)s;
    background: rgba(128, 128, 128, 28);
}
QPushButton#brushSwatch {
    padding: 0;
    border-radius: 3px;
    border: 1px solid rgba(128, 128, 128, 72);
    min-width: 0;
    min-height: 0;
}
QPushButton#brushSwatch:checked {
    border: 2px solid %(accent)s;
}
QPushButton#listBtn {
    min-width: 0;
    padding: 4px 8px;
}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QCheckBox:disabled, QPushButton:disabled, QLabel:disabled {
    color: %(dim_text)s;
}
"""


class Main:
    def __init__(self, app, keep):
        self.app = app
        self.keep = keep                     # stay resident after the editor closes
        self.cfg = config.Config(os.path.join(os.path.dirname(store.settings_path()), "settings.json"),
                                 {"osd": True, "theme": "follow"})
        self.wheel = Wheel(pixmap_for=slot_pixmap)
        self.wheel.chosen.connect(self.chosen)
        self.wheel.cancelled.connect(self._wheel_cancelled)
        self.editor = None
        self.applied = []                    # [(id, pid)] started by this copy
        self.started = time.time()
        self.follow_apps = qmode.follow(app, self.restyle, which="apps",
                                        pin=lambda: self.cfg.fresh().get("theme", "follow"))
        self.wheel.set_mode(theme.mode("shell"))
        self._stop_shell = theme.on_change(lambda *_a: self.wheel.set_mode(theme.mode("shell")))
        self.wheel.ensurePolished()
        self.wheel.winId()                   # the native window exists before the first WHEEL

    def restyle(self, c, m):
        named = theme.named(m)
        self.app.setStyleSheet(theme.style_sheet(font=fonts.family("ui"), light=(m == "light"), indicators=True)
                               + QSS % named)

    # -- actions -------------------------------------------------------------------------------
    def show_wheel(self, asked_at=None):
        items, _err = store.load()
        st = store.read_state()
        self.wheel.popup(store.wheel_order(items), st.get("active"), asked_at=asked_at)

    def show_editor(self, tab="wheel"):
        if self.editor is None or not self.editor.isVisible():
            self.editor = open_configurator(on_apply=self.chosen, tab=tab)
            self.editor.destroyed.connect(self._editor_gone)
            self.editor.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            self.editor.show()
        else:
            self.editor.show_tab(tab)
        widgets.raise_window(self.editor)

    def _wheel_cancelled(self, why):
        if why == "right button":                 # the wheel's right click: cancel + customise it
            self.show_editor("wheel")

    def _editor_gone(self, *_a):
        self.editor = None
        if not self.keep:
            QTimer.singleShot(0, self.quit)

    def chosen(self, preset):
        """Apply in a separate process (the session's environment, never agent-session markers)."""
        argv = [sys.executable, os.path.join(HERE, "run.py"), "--apply", preset["id"]]
        env = scale.child_env()
        try:
            p = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True, cwd=os.path.expanduser("~"))
            self.applied.append((preset["id"], p.pid))
            self.applied = self.applied[-20:]
            QTimer.singleShot(30000, p.poll)            # reap it later (no zombie)
        except OSError:
            pass

    def quit(self):
        self.wheel.cancel("quit")
        if self.editor is not None:
            self.editor.quiet_close = True
            self.editor.close()
        leave.quit_loop(0)

    def status(self):
        st = {"visible": bool(self.editor and self.editor.isVisible()), "wheel": self.wheel.state(),
              "editor": self.editor.state() if self.editor else None, "keep": self.keep,
              "applied": [list(a) for a in self.applied], "uptime_s": round(time.time() - self.started, 1)}
        s = store.read_state()
        st.update(active=s.get("active"), snapshot=bool(s.get("snapshot")))
        st.update(self.follow_apps.status_fields())
        return st

    def apply_setting(self, key, value):
        self.cfg.set(key, value)
        if key == "theme":
            self.follow_apps.set_pin(value)

    def command(self, line, pid):
        from run import KEYS
        if line.startswith("WHEEL"):
            self.show_wheel(asked_at=time.time())
            return "OK"
        if line == "CLOSE-EDITOR":                 # tests: close the window without asking
            if self.editor is not None:
                self.editor.quiet_close = True
                self.editor.close()
            return "OK"
        if line == "EDIT" or line.startswith("EDIT "):
            self.show_editor(line[5:].strip() or "wheel")
            return "OK"
        if line == "QUIT":
            return "OK", self.quit
        if line == "CANCEL":
            self.wheel.cancel("asked")
            return "OK"
        r = cli.serve_hook(line, KEYS, settings=lambda: dict(self.cfg.data), apply=self.apply_setting,
                           state=self.status)
        if r is not None:
            return r
        if line == "PING":
            return "OK"
        return "ERR unknown command"


def wake_on_signals(app, quit_fn, signals=(signal.SIGTERM, signal.SIGINT)):
    """Quit at once on SIGTERM / SIGINT. Python runs a signal handler only when the interpreter
    gets control, and the hidden wheel's loop sleeps in C (no timers while idle: systemd waited
    up to 90 s and then killed the unit), so the C-level handler also writes a byte into a socket
    pair that Qt's loop watches: the loop wakes, the Python handler runs. Nothing while idle.
    (Same as nfua-sticky's; a library version will replace both.)"""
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


def main(show):
    lock = instance.lock(APP)
    if lock is None:
        word = {"wheel": "WHEEL", "editor": "EDIT"}.get(show, "PING")
        if show and show.startswith("editor:"):
            word = "EDIT " + show[7:]
        return 0 if instance.hand_over(SOCK, word, wait=8) else 1
    with widgets.plain_platform_theme():
        app = QApplication(sys.argv[:1])
    crash.install(app, APP)
    accesskeys.install(app)
    app.setApplicationName(APP)
    app.setDesktopFileName(APP)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(app_icon())
    m = Main(app, keep=not (show or "").startswith("editor"))
    server = QtLineServer(SOCK, m.command, parent=app)
    server.listen()
    if show == "wheel":
        m.show_wheel(asked_at=time.time())
    elif (show or "").startswith("editor"):
        m.show_editor(show[7:] if show.startswith("editor:") else "wheel")
    m.wake = wake_on_signals(app, m.quit)
    app.exec()
    server.close()
    return leave.leave(0)
