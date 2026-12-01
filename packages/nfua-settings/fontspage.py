"""Personalization > Fonts (`nfua-settings --page fonts`; the Fonts folder's "Adjust ClearType text" link).

The "Smooth edges of screen fonts" switch for the whole shell, through the library's command
(nfua-common 0.1.22): `nfua-fonts --smoothing on|off` switches fontconfig, xsettings (live), the Xft
X resources and the shell-wide setting together and backs up what it overwrites; `nfua-fonts
--status` (JSON) says what each layer holds and whether they agree. The switch runs the command
only when the user clicks it; the page then shows the command's own report, which names the
running programs that change only after a restart. Settings never writes those files itself.
"""
import json

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout, QWidget

import controls
import store

LAYERS = (("setting", "Shell-wide setting", "~/.config/nfua/shell/fonts.json: what the shell's own apps follow"),
          ("fontconfig", "fontconfig", "~/.config/fontconfig/fonts.conf: most programs, at their next start"),
          ("xsettings", "Xfce xsettings", "GTK programs, live"),
          ("xresources", "X resources (Xft)", "Qt programs under Xfce, at their next start"))
KEEP_OWN = "Some programs draw text with their own renderer and keep their own setting."


def tool():
    """The library's font smoothing command (nfua_common.apps.command, through store.tool)."""
    return store.tool("nfua-fonts")


def status():
    """nfua-fonts --status as a dict; raises store.Missing with the reason."""
    exe = tool()
    if not exe:
        raise store.Missing("font smoothing is not installed (it needs a newer shared library)")
    rc, out = store.run([exe, "--status"], timeout=15)
    if rc != 0:
        raise store.Missing("nfua-fonts --status failed: %s" % (out.strip().splitlines() or ["exit %s" % rc])[-1])
    try:
        return json.loads(out[out.index("{"):])
    except ValueError as e:
        raise store.Missing("nfua-fonts --status gave no JSON (%s)" % e)


def gate():
    """None, or why this process may not switch font smoothing (full-control rule: an automation session only reads; a test
    may run its own sandbox stand-in nfua-fonts when its process carries no automation-session marker)."""
    import netedit
    return netedit.session_gate("font smoothing is switched", sandbox=netedit.sandboxed(tool() or ""))


def smoothing_on(st):
    return (st.get("setting") or {}).get("smoothing") == "on"


def layer_text(name, st):
    """'Smooth' / 'Hard pixels' / 'mixed' + the values, for one layer of --status."""
    if name == "setting":
        s = st.get("setting") or {}
        return "%s%s" % ("Smooth" if s.get("smoothing") == "on" else "Hard pixels",
                         "" if s.get("written") else " (never switched here: the default)"), True
    lay = st.get(name) or {}
    vals = lay.get("values") or {}
    aa = next((v for k, v in vals.items() if k.lower().endswith("antialias")), None)
    word = {"true": "Smooth", "1": "Smooth", "false": "Hard pixels", "0": "Hard pixels"}.get(str(aa).lower(), "not set")
    detail = ", ".join("%s %s" % (k.split(".")[-1], v) for k, v in vals.items())
    return "%s   (%s)" % (word, detail) if detail else word, bool(lay.get("agree", True))


class FontsWidget(QWidget):
    done = pyqtSignal()                 # after a switch was run and the page shows the new state (tests)

    def __init__(self, win):
        super().__init__()
        import app as appmod
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(self._label("Smooth edges of screen fonts"))
        row = QHBoxLayout()
        self.switch = appmod.Toggle()
        self.switch.setAccessibleName("Smooth edges of screen fonts")
        self.switch.toggled.connect(self.flip)
        self.state = QLabel("")
        row.addWidget(self.switch)
        row.addSpacing(12)
        row.addWidget(self.state)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(self._label("Off: hard pixels, every letter in whole screen pixels (this desktop's look). On: "
                                  "grey-scale smoothing.", "dim"))
        lay.addSpacing(8)
        self.message = self._label("", "ok")
        lay.addWidget(self.message)
        lay.addWidget(self._label(KEEP_OWN, "dim"))
        lay.addSpacing(10)
        self.undo = QPushButton("Undo the last change")
        self.undo.setToolTip("Puts back exactly what the last switch overwrote")
        self.undo.clicked.connect(self.undo_last)
        lay.addWidget(self.undo, 0, Qt.AlignmentFlag.AlignLeft)
        # the developer's view, collapsed: where each layer is set and where it is stored
        self.details_button = QToolButton()
        self.details_button.setObjectName("expander")
        self.details_button.setText("Details")
        self.details_button.setCheckable(True)
        self.details_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.details_button.setArrowType(Qt.ArrowType.RightArrow)
        self.details_button.setStyleSheet("QToolButton { border:none; font-size:15px; }")
        lay.addSpacing(8)
        lay.addWidget(self.details_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.details = QWidget()
        dlay = QVBoxLayout(self.details)
        dlay.setContentsMargins(22, 4, 0, 0)
        self.details.hide()
        self.details_button.toggled.connect(lambda on: (self.details.setVisible(on), self.details_button.setArrowType(
            Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)))
        lay.addWidget(self.details)
        dlay.addWidget(self._label("Where it is set", "header"))
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(24)
        self.grid.setVerticalSpacing(6)
        self.rows = {}
        for i, (key, title, where) in enumerate(LAYERS):
            t = self._label(title)
            v = controls.selectable(self._label(""))
            d = self._label(where, "dim")
            self.grid.addWidget(t, i * 2, 0)
            self.grid.addWidget(v, i * 2, 1)
            self.grid.addWidget(d, i * 2 + 1, 1)
            self.rows[key] = v
        dlay.addLayout(self.grid)
        self.agree = self._label("", "dim")
        dlay.addWidget(self.agree)
        dlay.addWidget(self._label("Stored: ~/.config/nfua/shell/fonts.json, fontconfig, xsettings and the Xft X "
                                   "resources, all through nfua-fonts (nfua-common); backups in "
                                   "~/.local/state/nfua/shell/fonts-backup/.", "stored"))
        self.fill()

    def _label(self, text, name=None):
        lab = QLabel(text)
        if name:
            lab.setObjectName(name)
        lab.setWordWrap(True)
        return lab

    def fill(self):
        try:
            st = status()
        except store.Missing as e:
            self.switch.setEnabled(False)
            self.undo.setEnabled(False)
            self.state.setText("")
            self._say(str(e), False)
            for v in self.rows.values():
                v.setText("")
            self.agree.setText("")
            return None
        self.switch.blockSignals(True)
        self.switch.setChecked(smoothing_on(st))
        self.switch.blockSignals(False)
        why = gate()                                 # an automation session: the state is shown, nothing can be switched
        self.switch.setEnabled(why is None)
        self.undo.setEnabled(why is None)
        if why:
            self._say("Only shown here: %s." % why, False)
        self.state.setText("On" if smoothing_on(st) else "Off")
        for key, v in self.rows.items():
            text, ok = layer_text(key, st)
            v.setText(text + ("" if ok else "   ← does not agree"))
        self.agree.setText("Every layer agrees." if st.get("agree") else
                           "The layers do not agree: switch once to set them all the same way.")
        return st

    def _say(self, text, ok=True):
        self.message.setObjectName("ok" if ok else "err")
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)
        self.message.setText(text)

    def _run(self, args):
        why = gate()
        if why:
            self._say("Not changed: %s" % why, False)
            self.fill()
            self.done.emit()
            return
        exe = tool()
        if not exe:
            self._say("Font smoothing is not installed (it needs a newer shared library)", False)
            return
        rc, out = store.run([exe] + args, timeout=60)
        lines = [ln for ln in out.strip().splitlines() if ln.strip()]
        if rc == 0:
            self._say("\n".join(lines[-8:]) or "Done.", True)
        else:
            self._say("nfua-fonts %s failed (exit %s): %s" % (" ".join(args), rc, "\n".join(lines[-4:])), False)
        store.log_change("font smoothing " + " ".join(args), None, rc, "nfua-fonts")
        self.fill()
        self.done.emit()

    def flip(self, on):
        """Only from the user's click on the switch."""
        self._run(["--smoothing", "on" if on else "off"])

    def undo_last(self):
        self._run(["--undo"])
