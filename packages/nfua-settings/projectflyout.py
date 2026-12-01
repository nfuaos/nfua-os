"""Project (Win+P): the side flyout with PC screen only / Duplicate / Extend / Second screen only
(project.py does the reading and the changing; this file draws).

    nfua-settings --project              show the flyout; while it is shown: select the next choice
                                         (as pressing Win+P again does)
    nfua-settings --project --resident   the resident copy started at login: the flyout is built once
                                         and waits hidden (it opens at once), and when a display is
                                         connected it shows the choices by itself (setting "auto_show"
                                         in ~/.config/nfua/settings/project.json, default on). Showing
                                         never changes anything: only Enter or a click does.
    nfua-settings --project --quit | --status

Keys: Up / Down / Tab / Win+P move, Enter or Space applies, Esc closes. A click outside closes it.
A choice is applied with the revert helper armed first, then "Keep these display settings?" asks
for 15 s; without an answer (a black screen) the old layout comes back by itself.
With one display: "Only one display found" and a Detect button (asks the connectors again).
The flyout opens on the screen showing the pointer, at its right edge, full height.
"""
import os
import shutil
import sys

from PyQt6.QtCore import QPointF, QProcess, QRectF, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QFont, QGuiApplication, QPainter, QPen
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

import display
import look
import project
import store
import wire
from displaypage import Job, KeepDialog
from nfua_common import cli, instance
from nfua_common.qt.instance import QtLineServer

APP = wire.PROJECT_APP
SOCK = instance.socket_path(APP)          # $XDG_RUNTIME_DIR/…-project-UID.sock, or $NFUA_SETTINGS_PROJECT_SERVER
WIDTH = 360                               # logical px, flyout pane width
TILE_H = 72
HOTPLUG_SETTLE_MS = 1500                  # a connector sends several events while it comes up
_threads = set()


def ink_on(colour):
    """The number on a filled monitor: black on a light fill, white on a dark one (the fill is the text colour of
    the mode: white in dark, black in light, white on the accent of the layout in force)."""
    c = QColor(colour)
    return QColor("#000000") if 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue() >= 128 else QColor("#ffffff")


def paint_glyph(p, rect, choice, colour):
    """Two monitors, drawn: filled = shows the picture, outline = off (own drawing)."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    pen = QPen(QColor(colour))
    pen.setWidthF(1.0)
    p.setPen(pen)
    w, h = rect.width(), rect.height()
    mw, mh = w * 0.42, h * 0.34
    top = rect.top() + h * 0.30

    def monitor(x, on, mark=""):
        r = QRectF(x, top, mw, mh)
        if on:
            p.fillRect(r, QColor(colour))
        else:
            p.drawRect(r)
        p.drawLine(QPointF(x + mw / 2, top + mh), QPointF(x + mw / 2, top + mh + h * 0.08))
        p.drawLine(QPointF(x + mw * 0.3, top + mh + h * 0.08), QPointF(x + mw * 0.7, top + mh + h * 0.08))
        if mark:
            f = QFont(p.font())
            f.setPixelSize(max(6, int(mh * 0.55)))
            f.setBold(True)
            p.setFont(f)
            p.setPen(ink_on(colour) if on else QColor(colour))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, mark)
            p.setPen(pen)

    left, right = rect.left() + w * 0.04, rect.left() + w * 0.54
    if choice == "pc":
        monitor(left, True, "1")
        monitor(right, False, "2")
    elif choice == "duplicate":
        monitor(left, True, "1")
        monitor(right, True, "1")
    elif choice == "extend":
        monitor(left, True, "1")
        monitor(right, True, "2")
    else:
        monitor(left, False, "1")
        monitor(right, True, "2")
    p.restore()


class Tile(QWidget):
    clicked = pyqtSignal(str)

    def __init__(self, choice, parent):
        super().__init__(parent)
        self.choice = choice
        self.setObjectName("tile-" + choice)
        self.setFixedHeight(TILE_H)
        self.current = False                # the layout in force
        self.selected = False               # where the keyboard is
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def paintEvent(self, _e):
        p = QPainter(self)
        r = self.rect()
        on = self.isEnabled()
        if self.current:
            p.fillRect(r, QColor(look.col("s_accent")))
        elif self.underMouse() and on:
            p.fillRect(r, QColor(look.col("s_hover")))
        text = look.col("s_sel_text") if self.current else look.col("s_text" if on else "s_disabled")
        paint_glyph(p, QRectF(20, 8, 56, TILE_H - 16), self.choice, text)
        f = QFont(self.font())
        f.setPixelSize(15)
        p.setFont(f)
        p.setPen(QColor(text))
        p.drawText(QRectF(92, 0, r.width() - 100, r.height()), Qt.AlignmentFlag.AlignVCenter, project.TITLES[self.choice])
        if self.selected and on:
            pen = QPen(QColor(look.col("s_text") if not self.current else "#ffffff"))
            pen.setWidth(2)
            p.setPen(pen)
            p.drawRect(r.adjusted(1, 1, -2, -2))
        p.end()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.isEnabled() and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.choice)

    def enterEvent(self, _e):
        self.update()

    def leaveEvent(self, _e):
        self.update()


class Flyout(QWidget):
    """The pane. One instance per process; hidden between uses when resident."""
    settled = pyqtSignal(str)               # what one apply ended with: "kept", "reverted", "same", "error: …", "failed: …"

    def __init__(self, resident=False):
        super().__init__(None, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("project-flyout")
        self.resident = resident
        self.busy = False                   # a change is on its way: no second one
        self.dialog = None
        self.folder = None
        self.reading = None
        self.info = {"outs": [], "main": None, "choice": None}
        self.sel = 0
        self.result = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 24, 0, 16)
        lay.setSpacing(0)
        self.title = QLabel("Project")
        self.title.setObjectName("project-title")
        self.title.setContentsMargins(20, 0, 20, 16)
        lay.addWidget(self.title)
        self.tiles = []
        for c in project.CHOICES:
            t = Tile(c, self)
            t.clicked.connect(self.apply)
            self.tiles.append(t)
            lay.addWidget(t)
        self.rate_box = QWidget()
        rate_v = QVBoxLayout(self.rate_box)
        rate_v.setContentsMargins(20, 12, 20, 4)
        rate_v.setSpacing(6)
        self.rate_head = QLabel("Refresh rate")
        self.rate_head.setObjectName("project-rate-head")
        rate_v.addWidget(self.rate_head)
        self.rate_row = QHBoxLayout()
        self.rate_row.setContentsMargins(0, 0, 0, 0)
        self.rate_row.setSpacing(6)
        rate_v.addLayout(self.rate_row)
        self.rate_btns = []
        self.rate_info = {"output": None, "mode": None, "current": None, "rates": []}
        self.rate_box.hide()
        lay.addWidget(self.rate_box)
        self.one = QLabel("Only one display found.")
        self.one.setObjectName("project-one")
        self.one.setWordWrap(True)
        self.one.setContentsMargins(20, 16, 20, 4)
        lay.addWidget(self.one)
        self.detect = QPushButton("Detect")
        self.detect.setObjectName("project-detect")
        self.detect.clicked.connect(lambda: self.reread(probe=True))
        row = QVBoxLayout()
        row.setContentsMargins(20, 4, 20, 0)
        row.addWidget(self.detect, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addLayout(row)
        self.msg = QLabel("")
        self.msg.setObjectName("project-msg")
        self.msg.setWordWrap(True)
        self.msg.setContentsMargins(20, 12, 20, 0)
        lay.addWidget(self.msg)
        lay.addStretch(1)
        self.more = QPushButton("Display settings")
        self.more.setObjectName("project-more")
        self.more.setFlat(True)
        self.more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more.clicked.connect(self.open_settings)
        row2 = QVBoxLayout()
        row2.setContentsMargins(14, 0, 20, 0)
        row2.addWidget(self.more, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addLayout(row2)
        self.restyle()
        look.on_restyle(self.restyle)
        self._one(False)

    # ---- look
    def restyle(self):
        self.setStyleSheet(
            "#project-flyout { background: %(s_nav)s; border-left: 1px solid %(s_popup_border)s; }"
            "#project-title { color: %(s_text)s; font-size: 20px; }"
            "#project-one, #project-msg { color: %(s_text)s; font-size: 14px; }"
            "#project-msg[err=\"1\"] { color: %(s_err)s; }"
            "#project-detect { color: %(s_text)s; background: %(s_control)s; border: 2px solid transparent; padding: 4px 18px;"
            " font-size: 14px; }"
            "#project-detect:hover { border-color: %(s_button_hover)s; }"
            "#project-more { color: %(s_link)s; background: transparent; border: none; font-size: 14px; padding: 6px; text-align: left; }"
            "#project-more:hover { color: %(s_link_hover)s; }"
            "#project-rate-head { color: %(s_dim)s; font-size: 12px; }"
            "QPushButton#project-rate { color: %(s_text)s; background: %(s_control)s; border: 1px solid transparent;"
            " border-radius: 3px; padding: 4px 10px; font-size: 13px; }"
            "QPushButton#project-rate:hover { border-color: %(s_button_hover)s; }"
            "QPushButton#project-rate[current=\"1\"] { background: %(s_sel)s; color: %(s_sel_text)s; }" % look.K)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        for t in self.tiles:
            t.update()

    def _one(self, one):
        self.one.setVisible(one)
        self.detect.setVisible(one)
        for t in self.tiles:
            t.setEnabled(not one and not self.busy)
        for b in self.rate_btns:
            b.setEnabled(not self.busy)

    def _fill_rates(self):
        info = project.rate_choices(self.info)
        self.rate_info = info
        rates = info.get("rates") or []
        cur = info.get("current")
        while self.rate_row.count():
            item = self.rate_row.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self.rate_btns = []
        for hz in rates:
            b = QPushButton("%d Hz" % hz)
            b.setObjectName("project-rate")
            b.setProperty("current", "1" if hz == cur else "0")
            b.setEnabled(not self.busy)
            b.clicked.connect(lambda _c=False, r=hz: self.apply_rate(r))
            self.rate_row.addWidget(b)
            self.rate_btns.append(b)
        if rates:
            self.rate_row.addStretch(1)
        self.rate_box.setVisible(bool(rates))

    def say(self, text, err=False):
        self.msg.setText(text)
        self.msg.setProperty("err", "1" if err else "0")
        self.msg.style().unpolish(self.msg)
        self.msg.style().polish(self.msg)

    def _mark(self):
        for i, t in enumerate(self.tiles):
            t.current = t.choice == self.info.get("choice")
            t.selected = i == self.sel
            t.update()

    # ---- showing
    def place(self):
        scr = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        g = scr.availableGeometry() if scr else None
        if g is None:
            self.resize(WIDTH, 600)
            return
        self.setGeometry(g.right() - WIDTH + 1, g.top(), WIDTH, g.height())

    def show_now(self):
        """Show it (or, when it is shown, select the next choice: Win+P again)."""
        if self.isVisible():
            self.step(1)
            return
        if self.dialog is not None:                       # the keep question is open: that is the window to answer
            self.dialog.raise_()
            self.dialog.activateWindow()
            return
        self.say("")
        self.sel = max(0, project.CHOICES.index(self.info["choice"])) if self.info.get("choice") in project.CHOICES else 0
        self._mark()
        self.place()
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()
        self.reread()

    def step(self, d):
        if self.one.isVisible():
            return
        self.sel = (self.sel + d) % len(self.tiles)
        self._mark()

    def keyPressEvent(self, e):
        k, mods = e.key(), e.modifiers()
        if k == Qt.Key.Key_Escape:
            self.result = "closed"                        # no re-show after the user closed it
            self.close()
        elif k in (Qt.Key.Key_Down, Qt.Key.Key_Right, Qt.Key.Key_Tab) or (k == Qt.Key.Key_P and mods & Qt.KeyboardModifier.MetaModifier):
            self.step(1)
        elif k in (Qt.Key.Key_Up, Qt.Key.Key_Left, Qt.Key.Key_Backtab):
            self.step(-1)
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            if self.one.isVisible():
                self.reread(probe=True)
            else:
                self.apply(project.CHOICES[self.sel])
        else:
            super().keyPressEvent(e)

    def focusNextPrevChild(self, nxt):                    # Tab stays inside: it moves the selection
        return False

    # ---- reading (off the window's thread)
    def _job(self, tag, fn):
        j = Job(tag, fn)
        _threads.add(j)
        j.done.connect(self._done)
        j.finished.connect(lambda j=j: _threads.discard(j))
        j.start()
        return j

    def reread(self, probe=False):
        if self.reading is not None:
            return
        self.reading = self._job("read", lambda: project.read(probe=probe))

    def _done(self, tag, result, error):
        if tag == "read":
            self.reading = None
            if error is not None:
                self.say("The displays could not be read: %s" % error, err=True)
                return
            self.info = result
            self._one(len(result["outs"]) < 2)
            self._fill_rates()
            self._mark()
        elif tag == "apply":
            if error is not None:
                self.busy = False
                self._one(len(self.info["outs"]) < 2)
                self.say(error, err=True)
                self.end("error: %s" % error, show=True)
                return
            if result is None:                            # already so
                self.busy = False
                self._one(False)
                self.end("same")
                return
            self.folder = result
            self.dialog = KeepDialog(None, display.KEEP_SECONDS)
            self.dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
            self.dialog.setObjectName("project-keep")
            self.dialog.answered.connect(self._answered)
            self.dialog.open()
            self.dialog.raise_()
            self.dialog.activateWindow()
        elif tag == "result":
            self.busy = False
            self.folder = None
            self._one(len(self.info["outs"]) < 2)
            self.reread()
            self.end(result or "failed: no answer from the revert helper")

    # ---- the change
    def apply(self, choice):
        if self.busy or choice not in project.CHOICES:
            return
        self.busy = True
        self.sel = project.CHOICES.index(choice)
        for t in self.tiles:
            t.setEnabled(False)
        for b in self.rate_btns:
            b.setEnabled(False)
        self.hide()
        self._job("apply", lambda: project.guarded_apply(choice))

    def apply_rate(self, rate):
        if self.busy:
            return
        self.busy = True
        for t in self.tiles:
            t.setEnabled(False)
        for b in self.rate_btns:
            b.setEnabled(False)
        self.hide()
        out = self.rate_info.get("output")
        self._job("apply", lambda: project.guarded_set_rate(rate, output=out))

    def _answered(self, word):
        folder, self.dialog = self.folder, None
        display.guard_answer(folder, word)
        self._job("result", lambda: display.guard_result(folder))

    def end(self, result, show=False):
        """One apply is over: show the error in the pane, or (one-shot copy) quit."""
        self.result = result
        self.settled.emit(result)
        if show:                                          # after the event that ended the job (a popup shown
            QTimer.singleShot(0, self._show_again)        # inside it can be closed again by Qt at once)
            return
        if not self.resident and not self.isVisible():
            QTimer.singleShot(0, QApplication.instance().quit)

    def _show_again(self, tries=5):
        """Show the pane with the error again. Qt can close a popup at once when it is shown while the
        click that ended the job is still being handled (seen under load): look again shortly, and
        show it once more, a few times at most."""
        self.place()
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()
        if tries > 1:
            QTimer.singleShot(150, lambda: None if (self.isVisible() or self.busy or not self.result.startswith("error"))
                              else self._show_again(tries - 1))

    def open_settings(self):
        self.close()
        store.spawn([sys.executable or "/usr/bin/python3", os.path.join(store.HERE, "run.py"), "--page", "display"])

    def hideEvent(self, e):
        super().hideEvent(e)
        if not self.resident and not self.busy and self.dialog is None:
            QTimer.singleShot(0, QApplication.instance().quit)

    def state(self):
        return {"visible": self.isVisible(), "choice": self.info.get("choice"), "displays": len(self.info.get("outs") or []),
                "busy": self.busy, "resident": self.resident, "auto_show": project.auto_show(), "last": self.result}


class Hotplug:
    """Shows the flyout when a display gets connected (udev's drm events; `udevadm monitor`, a
    child of the resident copy). Never changes anything."""

    def __init__(self, flyout):
        self.flyout = flyout
        self.known = None
        self.proc = None
        self.timer = QTimer()
        self.timer.setSingleShot(True)
        self.timer.setInterval(HOTPLUG_SETTLE_MS)
        self.timer.timeout.connect(self.look)
        self.job = None

    def start(self):
        self.look(first=True)
        exe = display.tool("udevadm")
        if not exe:
            return False
        self.proc = QProcess()
        args = ["monitor", "--udev", "--subsystem-match=drm"]
        setpriv = shutil.which("setpriv")
        if setpriv:                                     # dies with the switcher, however it ends (SIGKILL too):
            self.proc.setProgram(setpriv)               # never an orphan udevadm under the user manager
            self.proc.setArguments(["--pdeathsig", "TERM", "--", exe] + args)
        else:
            self.proc.setProgram(exe)
            self.proc.setArguments(args)
        self.proc.readyReadStandardOutput.connect(self._lines)
        self.proc.start()
        return True

    def _lines(self):
        text = bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace")
        if any(" change " in ln or ln.rstrip().endswith("(drm)") for ln in text.splitlines()):
            self.timer.start()

    def look(self, first=False):
        if self.job is not None:
            return
        j = Job("hotplug", lambda: [o["output"] for o in display.outputs(current=True)])
        self.job = j
        _threads.add(j)
        j.done.connect(lambda _t, names, err, first=first: self._seen(names, err, first))
        j.finished.connect(lambda j=j: _threads.discard(j))
        j.start()

    def _seen(self, names, err, first):
        self.job = None
        if err is not None or names is None:
            return
        new = set(names) - (self.known or set())
        had = self.known
        self.known = set(names)
        if first or had is None or not new:
            return
        if len(names) >= 2 and project.auto_show() and not self.flyout.busy:
            self.flyout.show_now()

    def stop(self):
        if self.proc is not None and self.proc.state() != QProcess.ProcessState.NotRunning:
            self.proc.terminate()
            if not self.proc.waitForFinished(1000):
                self.proc.kill()
                self.proc.waitForFinished(1000)
        self.proc = None

    def child_pid(self):
        return int(self.proc.processId()) if self.proc is not None else 0


def make_app():
    from nfua_common.qt import crash, widgets
    QApplication.setDesktopFileName("nfua-settings")    # a name with a .desktop file: the portal knows it
    with widgets.plain_platform_theme():
        app = QApplication([APP])
    crash.install(app, "nfua-settings")
    app.setApplicationName(APP)
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    look.start(app, palette=True)
    from nfua_common import fonts
    try:
        fam = fonts.resolve("ui").get("family")           # fonts by role (nfua_common.fonts)
    except Exception:
        fam = None
    if fam:
        app.setFont(QFont(fam))
    return app


def main(resident=False):
    lock = instance.lock(APP)
    if lock is None:
        return 0 if instance.hand_over(SOCK, "SHOW", wait=8) else 1
    app = make_app()
    fly = Flyout(resident=resident)
    plug = Hotplug(fly) if resident else None

    def quit_():
        if plug:
            plug.stop()
        delay = int(os.environ.get("NFUA_SETTINGS_PROJECT_QUIT_DELAY_MS") or 0)    # tests: a copy that quits slowly
        if delay:
            QTimer.singleShot(delay, app.quit)
        else:
            app.quit()

    def command(line, pid):
        r = cli.serve_hook(line, wire.KEYS, settings=dict, apply=lambda k, v: None,
                           state=lambda: {**look.status_fields(), **fly.state(),
                                          "hotplug_pid": plug.child_pid() if plug else 0})
        if r is not None:
            return r
        word = line.strip()
        if word == "QUIT":
            return "OK", quit_
        if word == "SHOW":
            return "OK", fly.show_now
        return "OK"

    import signal
    from nfua_common.qt import quit_on_signals
    # systemctl stop / kill: the same tidy end as QUIT. The loop wakes on the signal itself (a wakeup fd), so the
    # resident copy sleeps while hidden (Wave B2: no 4 Hz timer that ran only to let Python see a signal)
    quit_on_signals(app, quit_, (signal.SIGTERM, signal.SIGINT))

    server = QtLineServer(SOCK, command, parent=app)
    if not server.listen():
        return 0 if instance.hand_over(SOCK, "SHOW", wait=3) else 1
    if plug:
        plug.start()
        fly.reread()                                     # the first look while hidden: the next show is quick
    else:
        fly.show_now()
    rc = app.exec()
    server.close()
    from nfua_common.qt import leave
    return leave.leave(rc)             # never returns: Qt is not taken apart (the lock goes with the process)
