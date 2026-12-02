"""Devices > Mouse: the widget (Mouse page). Every control changes the real system at
once through mouse.apply() (the same back end as the classic Mouse Properties window, so both
show the same values): primary button, cursor speed (11 steps), the wheel (nfua-scroll: lines per
notch, its switch, once per notch with a modifier, the per-app rules in a list editor). The two
links open the classic window. What this system lacks is shown locked with the reason.
"""
import os

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
                             QWidget)

import controls
import look
import mouse
import store

HERE = os.path.dirname(os.path.realpath(__file__))
REFRESH_MS = 3000
SLIDER = controls.SLIDER
ONCE_TIP = "So zooming (Ctrl+wheel) and sideways scrolling (Shift+wheel) go one step at a time"


def classic_cmd(tab=None):
    return ["/usr/bin/python3", os.path.join(HERE, "run.py"), "--mouse"] + (["--tab", tab] if tab else [])


class MouseWidget(QWidget):
    updated = pyqtSignal()            # after the real values were shown again (tests wait on it)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.state = mouse.read()
        self._filling = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        lay.addWidget(self._label("Select your primary button"))
        self.primary = controls.Combo()
        self.primary.addItem("Left", False)
        self.primary.addItem("Right", True)
        self.primary.activated.connect(lambda i: self._set({"left_handed": bool(self.primary.itemData(i))}))
        lay.addWidget(self.primary, 0, Qt.AlignmentFlag.AlignLeft)

        lay.addSpacing(18)
        lay.addWidget(self._label("Cursor speed"))
        self.speed = self._slider(1, mouse.NOTCHES)
        self.speed.sliderReleased.connect(self._speed_done)
        self.speed.valueChanged.connect(lambda _v: None if self.speed.isSliderDown() else self._speed_done())
        lay.addWidget(self.speed, 0, Qt.AlignmentFlag.AlignLeft)
        self.speed_text = self._label("", "dim")
        lay.addWidget(self.speed_text)

        lay.addSpacing(18)
        lay.addWidget(self._label("Roll the mouse wheel to scroll"))
        self.mode = controls.Combo()
        self.mode.addItem("Multiple lines at a time")
        self.mode.addItem("One screen at a time")
        self.mode.model().item(1).setEnabled(False)
        self.mode.setItemData(1, mouse_no_screen(), Qt.ItemDataRole.ToolTipRole)
        lay.addWidget(self.mode, 0, Qt.AlignmentFlag.AlignLeft)

        lay.addSpacing(18)
        lay.addWidget(self._label("Choose how many lines to scroll each time"))
        row = QHBoxLayout()
        self.lines = self._slider(mouse.WHEEL_MIN, mouse.WHEEL_MAX)
        self.lines.sliderReleased.connect(self._lines_done)
        self.lines.valueChanged.connect(self._lines_moved)
        self.lines_value = QLabel("")
        row.addWidget(self.lines)
        row.addSpacing(10)
        row.addWidget(self.lines_value)
        row.addStretch(1)
        lay.addLayout(row)

        lay.addSpacing(18)
        lay.addWidget(self._label("Speed up the mouse wheel (lines per notch above)"))
        import app as appmod
        row = QHBoxLayout()
        self.scale = appmod.Toggle()
        self.scale.setAccessibleName("Speed up the mouse wheel")
        self.scale.toggled.connect(lambda on: self._set({"wheel_on": bool(on)}))
        self.scale_text = QLabel("")
        row.addWidget(self.scale)
        row.addSpacing(12)
        row.addWidget(self.scale_text)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(self._label("Off: one notch is one scroll step in every program.", "dim"))
        lay.addSpacing(10)
        self.once = QCheckBox("Scroll once per notch while Ctrl, Shift, Alt or Win is held")
        self.once.setToolTip(ONCE_TIP)
        self.once.toggled.connect(lambda on: self._set({"wheel_once": bool(on)}))
        lay.addWidget(self.once, 0, Qt.AlignmentFlag.AlignLeft)
        self.rules_link = self._link("Wheel speed per app…", self._rules)
        lay.addWidget(self.rules_link, 0, Qt.AlignmentFlag.AlignLeft)
        self.wheel_text = self._label("", "dim")
        lay.addWidget(self.wheel_text)

        lay.addSpacing(18)
        lay.addWidget(self._label("Scroll inactive windows when I hover over them"))
        self.inactive = self._label("On", None)
        lay.addWidget(self.inactive)
        lay.addWidget(self._label("Always on here: the X server sends the wheel to the window under the pointer; "
                                  "there is no switch for it.", "lock"))

        lay.addSpacing(18)
        lay.addWidget(self._label("Middle-click paste"))
        row = QHBoxLayout()
        self.primary_paste = appmod.Toggle()
        self.primary_paste.setAccessibleName("Middle-click paste")
        self.primary_paste.toggled.connect(lambda on: self._set({"primary_paste": bool(on)}))
        self.primary_paste_text = QLabel("")
        row.addWidget(self.primary_paste)
        row.addSpacing(12)
        row.addWidget(self.primary_paste_text)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(self._label("Paste highlighted text when clicking the middle mouse button", "dim"))

        lay.addSpacing(10)
        self.message = self._label("", "ok")
        lay.addWidget(self.message)

        lay.addSpacing(14)
        lay.addWidget(self._label("Related settings", "header"))
        self.size_link = self._link("Adjust mouse && cursor size", lambda: self._open("pointers"))
        self.more_link = self._link("Additional mouse options", lambda: self._open(None))
        lay.addWidget(self.size_link, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.more_link, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self._label(
            "Stored: libinput properties of the mouse + xfconf channel pointers + ~/.config/mouse-flat-guard.conf "
            "(speed, buttons); the wheel helper (nfua-scroll), ~/.config/nfua/scroll/config.json (wheel); "
            "xfconf xsettings /Gtk/EnablePrimaryPaste + ~/.config/gtk-3.0/settings.ini (middle-click paste). "
            "Applied at once and kept at the next sign-in. Undo everything: nfua-settings --mouse-restore", "stored"))
        self.fill()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(REFRESH_MS)

    # ---- parts
    def _label(self, text, name=None):
        lab = QLabel(text)
        if name:
            lab.setObjectName(name)
        lab.setWordWrap(True)
        return lab

    def _slider(self, lo, hi):
        s = controls.Slider(Qt.Orientation.Horizontal)
        s.setRange(lo, hi)
        s.setPageStep(1)
        s.setFixedSize(300, controls.Slider.HIT_HEIGHT)
        look.styled(s, SLIDER)
        return s

    def _link(self, text, action):
        b = QPushButton(text)
        b.setObjectName("link")
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(action)
        return b

    def _open(self, tab):
        if not store.spawn(classic_cmd(tab)):
            self._say("Mouse Properties could not be started.", False)

    def _say(self, text, ok=True):
        self.message.setObjectName("ok" if ok else "err")
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)
        self.message.setText(text)

    # ---- real values -> controls
    def fill(self):
        st, self._filling = self.state, True
        try:
            no_pointer = any("xinput" in e for e in st["errors"])
            self.primary.setCurrentIndex(1 if st["left_handed"] else 0)
            self.speed.setValue(st["notch"])
            for w in (self.primary, self.speed):
                w.setEnabled(not no_pointer)
                w.setToolTip(st["pointer_ok"])
            self.speed_text.setText(st["pointer_ok"] or "Step %d of %d (speed %+.1f, %s)" % (
                st["notch"], mouse.NOTCHES, st["speed"],
                "with acceleration" if st["precision"] else "flat, no acceleration"))
            self.lines.setValue(max(mouse.WHEEL_MIN, min(mouse.WHEEL_MAX, int(st["wheel_lines"]))))
            self.lines_value.setText(str(int(st["wheel_lines"])))
            self.scale.setChecked(bool(st["wheel_on"]))
            self.scale_text.setText("On" if st["wheel_on"] else "Off")
            self.once.setChecked(bool(st["wheel_once"]))
            for w in (self.lines, self.mode, self.scale, self.once, self.rules_link):
                w.setEnabled(not st["wheel_ok"])
                w.setToolTip(st["wheel_ok"] or (ONCE_TIP if w is self.once else ""))
            self.wheel_text.setText(st["wheel_state"])
            self.primary_paste.setChecked(bool(st["primary_paste"]))
            self.primary_paste_text.setText("On" if st["primary_paste"] else "Off")
            self.primary_paste.setEnabled(not st["primary_paste_ok"])
            self.primary_paste.setToolTip(st["primary_paste_ok"])
        finally:
            self._filling = False
        self.updated.emit()

    def refresh(self):
        """Follow changes made elsewhere (the classic window) while the page is open."""
        if not self.isVisible() or self.speed.isSliderDown() or self.lines.isSliderDown():
            return
        new = mouse.read()
        keys = ("left_handed", "speed", "precision", "wheel_lines", "pointer_ok", "wheel_ok", "wheel_on", "wheel_once",
                "wheel_rules", "wheel_state", "primary_paste", "primary_paste_ok", "errors")
        if any(new[k] != self.state[k] for k in keys):
            self.state = new
            self.fill()

    # ---- controls -> the system
    def _set(self, changes):
        if self._filling:
            return
        try:
            notes = mouse.apply(changes)
            self._say(" ".join(notes) or ("Saved." if __import__("tidy").details() else ""))
        except mouse.MouseError as e:
            self._say(str(e), False)
        self.state = mouse.read()
        self.fill()

    def _speed_done(self):
        if self._filling or self.speed.value() == self.state["notch"]:
            return
        self._set({"speed": mouse.notch_to_speed(self.speed.value())})

    def _lines_moved(self, v):
        self.lines_value.setText(str(v))
        if not self.lines.isSliderDown():
            self._lines_done()

    def _lines_done(self):
        if self._filling or self.lines.value() == int(self.state["wheel_lines"]):
            return
        self._set({"wheel_lines": self.lines.value()})


    def _rules(self):
        """The per-app rules in a list editor of their own (nfua-scroll's `rules`, first match wins)."""
        dlg = QDialog(self)
        dlg.setWindowTitle("Wheel speed per app")
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(24, 18, 24, 18)
        lay.addWidget(rules_editor(self.win))
        close = QPushButton("Close")
        close.clicked.connect(dlg.accept)
        lay.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        self._dialog = dlg
        dlg.finished.connect(lambda _r: self.refresh_now())
        dlg.open()

    def refresh_now(self):
        self.state = mouse.read()
        self.fill()


def rule_label(text):
    try:
        expr, lines = mouse.wheel_rule(text)
    except mouse.MouseError:
        return text
    return "%s   →   %s" % (expr, "left alone (the program decides)" if lines == "leave" else
                             "%d line%s per notch" % (lines, "" if lines == 1 else "s"))


def rules_spec():
    import model

    def make(text):
        try:
            expr, lines = mouse.wheel_rule(text)
        except mouse.MouseError as e:
            raise model.SetError(str(e))
        return "%s=%s" % (expr, lines)

    def put(new):
        try:
            mouse.apply({"wheel_rules": new})
        except mouse.MouseError as e:
            raise model.SetError(str(e))

    def get():
        w = mouse.wheel_read()
        if w["ok"] and not w["rules"]:
            raise store.Missing(w["ok"])
        return w["rules"]

    return model.ListSpec(get, put, free=True, order=True, label=rule_label, make=make,
                          ident=lambda r: r.rpartition("=")[0], defaults=list(mouse.WHEEL_DEFAULT_RULES),
                          stored="nfua-scroll, ~/.config/nfua/scroll/config.json key rules",
                          reload="taken over at once by the wheel helper", limit=mouse.WHEEL_RULES_MAX,
                          add_hint="Add a rule: program=LINES or program=leave (for example firefox=5)",
                          empty="No rule: every program scrolls the lines per notch set on the Mouse page.")


def rules_editor(win):
    import listedit
    return listedit.ListEditor(win, "Wheel speed per app", rules_spec(), "mouse.wheel-rules",
                               "The first rule whose expression matches the class or instance of the ACTIVE window "
                               "wins; \"leave\" = one step per notch, the program decides.")


def mouse_no_screen():
    return "The wheel helper sends a fixed number of lines per notch; it cannot send 'one screen'"
