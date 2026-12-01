"""Personalisation > Colours: "Choose your colour" (Light / Dark / Custom) for the
whole shell. Contract: notes/theme-mode.md. This widget is the ONLY writer of
~/.config/nfua/shell/theme.json, and only through nfua_common.theme.set_mode(); it reads with
theme.modes(). No file = dark for both = the look so far: that is shown without creating the
file; the file appears with the first change the user makes.

"Custom" is a state of this page, not of the file: it shows the two separate choices ("default
shell mode" = key "shell", "default app mode" = key "apps") and writes nothing by itself. It
stays chosen while the page lives, and is shown by itself whenever the two keys differ.
"""
import os

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QRadioButton, QVBoxLayout, QWidget

import controls
import look
import store
from nfua_common import theme

_STATE = {"custom": False}      # "Custom" was picked (kept between visits of the page)

RADIO = """
QRadioButton { color:%(s_text)s; font-size:15px; spacing:10px; padding:4px 0; }
QRadioButton:disabled { color:%(s_locked)s; }
"""


def _sync_gtk_theme(mode):
    """Mirror app dark/light mode to xfconf /Net/ThemeName and gsettings color-scheme (real sessions only)."""
    if mode not in ("dark", "light"):
        return
    import netedit
    xf_exe = store.tool("xfconf-query")
    gs_exe = store.tool("gsettings")
    if os.environ.get("NFUA_SETTINGS_CALLS"):
        if xf_exe and not netedit.sandboxed(xf_exe):
            xf_exe = None
        if gs_exe and not netedit.sandboxed(gs_exe):
            gs_exe = None
    elif os.environ.get("QT_QPA_PLATFORM") == "offscreen" or netedit.session_gate("GTK theme", sandbox=False):
        return
    gtk_theme = "Arc-Dark" if mode == "dark" else "Arc"
    color_scheme = "prefer-dark" if mode == "dark" else "default"
    if xf_exe:
        store.run_split([xf_exe, "-c", "xsettings", "-p", "/Net/ThemeName", "-n", "-t", "string", "-s", gtk_theme],
                        timeout=5)
    if gs_exe:
        store.run_split([gs_exe, "set", "org.gnome.desktop.interface", "color-scheme", color_scheme], timeout=5)


def gate():
    """None, or why this process may not change the shell's colour mode (full-control rule; a test may change its own
    sandbox theme file when its process carries no automation-session marker)."""
    import netedit
    try:
        f = theme.mode_file()
    except Exception:                                     # noqa: BLE001
        f = ""
    return netedit.session_gate("the colour mode is changed", sandbox=netedit.sandboxed(f))


def written():
    """{"apps", "shell"}: what the file says, dark where it says nothing (the contract's default).
    Under a test pin ($NFUA_SHELL_THEME) the library reads no file: the pinned modes are shown."""
    info = theme.modes()
    if info["pinned"]:
        return {k: info[k] for k in theme.WHICH}
    s = info["settings"]
    return {k: (s.get(k) if s.get(k) in theme.MODES else "dark") for k in theme.WHICH}


class Preview(QWidget):
    """Small theme preview: a wallpaper with a taskbar and an open Start menu (shell mode)
    and a window with sample text (app mode). Colours: the nine named ones of the contract."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(356, 200)
        self.apps = self.shell = "dark"

    def set_modes(self, apps, shell):
        if (apps, shell) != (self.apps, self.shell):
            self.apps, self.shell = apps, shell
            self.update()

    def paintEvent(self, _e):
        a, s = theme.named(self.apps), theme.named(self.shell)
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#0063b1"))                        # wallpaper
        bar = 22
        p.fillRect(0, h - bar, w, bar, QColor(s["pane"]))                # taskbar
        p.fillRect(0, h - bar - 96, 120, 96, QColor(s["window"]))         # Start menu
        p.fillRect(7, h - bar + 7, 8, 8, QColor(s["text"]))               # Start button
        for i in range(4):                                                # Start menu rows
            p.fillRect(10, h - bar - 84 + i * 20, 12, 12, QColor(s["accent"]))
            p.fillRect(28, h - bar - 80 + i * 20, 70, 3, QColor(s["text"] if i == 0 else s["dim_text"]))
        for i in range(3):                                                # taskbar buttons
            p.fillRect(34 + i * 22, h - bar + 6, 10, 10, QColor(s["dim_text"]))
        p.fillRect(w - 44, h - bar + 9, 34, 3, QColor(s["text"]))         # clock
        x, y, ww, wh = 148, 22, 190, 132                                  # the window
        p.fillRect(x - 1, y - 1, ww + 2, wh + 2, QColor(a["border"]))
        p.fillRect(x, y, ww, wh, QColor(a["window"]))
        p.fillRect(x, y, 52, wh, QColor(a["pane"]))                       # its navigation pane
        p.setPen(QColor(a["text"]))
        f = p.font()
        f.setPixelSize(13)
        p.setFont(f)
        p.drawText(QRectF(x + 62, y + 8, ww - 66, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "Sample Text")
        for i in range(3):
            p.fillRect(x + 62, y + 40 + i * 12, 108 - i * 22, 3, QColor(a["dim_text"]))
            p.fillRect(x + 8, y + 12 + i * 14, 34, 3, QColor(a["dim_text"]))
        p.fillRect(x + 62, y + wh - 30, 54, 18, QColor(a["accent"]))      # default button
        p.fillRect(x + 122, y + wh - 30, 54, 18, QColor(a["selection"]))
        p.end()


class ColourModeWidget(QWidget):
    updated = pyqtSignal()            # after the values were shown again (tests wait on it)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self._filling = False
        look.styled(self, RADIO)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.preview = Preview()
        lay.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addSpacing(14)
        lay.addWidget(self._label("Choose your colour"))
        self.choice = controls.Combo()
        for text, data in (("Light", "light"), ("Dark", "dark"), ("Custom", "custom")):
            self.choice.addItem(text, data)
        self.choice.activated.connect(lambda i: self._chosen(self.choice.itemData(i)))
        lay.addWidget(self.choice, 0, Qt.AlignmentFlag.AlignLeft)

        self.custom = QWidget()
        cl = QVBoxLayout(self.custom)
        cl.setContentsMargins(0, 14, 0, 0)
        cl.setSpacing(2)
        self.radios = {}
        for which, title, what in (
                ("shell", "Choose your default shell mode", "Taskbar, Start menu, Notification Center, Search"),
                ("apps", "Choose your default app mode", "The windows of the shell's programs, their dialogs and menus")):
            cl.addWidget(self._label(title))
            cl.addWidget(self._label(what, "dim"))
            group, row = QButtonGroup(self), QHBoxLayout()
            row.setSpacing(28)
            for mode, text in (("light", "Light"), ("dark", "Dark")):
                r = QRadioButton(text)
                r.setCursor(Qt.CursorShape.PointingHandCursor)
                r.clicked.connect(lambda _c, w=which, m=mode: self._write(**{w: m}))
                group.addButton(r)
                row.addWidget(r)
                self.radios[which, mode] = r
            row.addStretch(1)
            cl.addLayout(row)
            cl.addSpacing(10)
        lay.addWidget(self.custom)

        lay.addSpacing(6)
        self.message = self._label("", "ok")
        lay.addWidget(self.message)
        self.state_line = self._label("", "dim")
        lay.addWidget(self.state_line)
        self.stored = self._label("", "stored")
        self.stored.hide()                     # where it is stored: a tooltip, not a line on the page
        lay.addWidget(self.stored)
        self.fill()
        self._stop = theme.on_change(self.refresh)        # a change from anywhere else shows at once
        self.destroyed.connect(lambda *_a, stop=self._stop: _stopped(stop))

    def _label(self, text, name=None):
        lab = QLabel(text)
        if name:
            lab.setObjectName(name)
        lab.setWordWrap(True)
        return lab

    def _say(self, text, ok=True):
        self.message.setObjectName("ok" if ok else "err")
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)
        self.message.setText(text)

    # ---- the file -> controls
    def shown_choice(self):
        m = written()
        return "custom" if _STATE["custom"] or m["apps"] != m["shell"] else m["apps"]

    def fill(self):
        self._filling = True
        try:
            m, info = written(), theme.modes()
            self.choice.setCurrentIndex(self.choice.findData(self.shown_choice()))
            self.custom.setVisible(self.shown_choice() == "custom")
            for which in theme.WHICH:
                self.radios[which, m[which]].setChecked(True)
            self.preview.set_modes(m["apps"], m["shell"])
            exists = os.path.exists(info["file"])
            said = info["settings"]
            if info["pinned"]:
                self.state_line.setText("A test pin is in force (NFUA_SHELL_THEME): this session shows shell "
                                        "mode %s, app mode %s, whatever the file says." % (info["shell"], info["apps"]))
            elif not exists:
                self.state_line.setText("Nothing is chosen yet: everything is dark, as before this switch existed. "
                                        "The file is written with your first change.")
            elif any(said.get(k) not in theme.MODES for k in theme.WHICH):
                self.state_line.setText("A mode the file does not name counts as dark.")
            else:
                self.state_line.setText("")
            self.stored.setText("Stored: %s (keys \"shell\" = shell mode, \"apps\" = app mode; written only here). "
                                "Open apps that have both looks change at once; an app without a light look yet "
                                "stays dark." % store.tilde(info["file"]))
            self.choice.setToolTip(self.stored.text())
            why = gate()                       # an automation session: every value shown, nothing can be chosen
            self.choice.setEnabled(why is None)
            for r in self.radios.values():
                r.setEnabled(why is None)
            if why:
                self._say("Only shown here: %s." % why, False)
        finally:
            self._filling = False
        self.updated.emit()

    def refresh(self):
        try:
            self.fill()
        except RuntimeError:              # the page is gone
            pass

    # ---- controls -> the file (only through theme.set_mode)
    def _chosen(self, what):
        if self._filling:
            return
        if what == "custom":
            _STATE["custom"] = True       # shows the two choices; nothing is written
            self._say("")
            self.fill()
            return
        _STATE["custom"] = False
        self._write(apps=what, shell=what)

    def _write(self, apps=None, shell=None):
        if self._filling:
            return
        before = written()
        want = dict(before, **{k: v for k, v in (("apps", apps), ("shell", shell)) if v})
        why = gate()
        if why and want != before:
            self._say("Not saved: %s" % why, False)
            self.fill()
            return
        try:
            if want == before:
                self._say("")             # in force already (also: no file yet and Dark chosen)
            else:
                theme.set_mode(apps=apps, shell=shell)
                if want["apps"] != before["apps"]:
                    _sync_gtk_theme(want["apps"])
                store.log_change("shell colour mode", "apps=%(apps)s shell=%(shell)s" % before,
                                 "apps=%(apps)s shell=%(shell)s" % want, theme.mode_file())
                self._say("Saved." if __import__("tidy").details() else "")
        except (OSError, ValueError) as e:
            self._say("Not saved: %s" % e, False)
        self.fill()


def _stopped(stop):
    try:
        stop()
    except RuntimeError:                  # Qt already deleted the library's file watcher
        pass
