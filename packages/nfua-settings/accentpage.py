"""Personalisation > Colours: "Choose your accent colour" (settingsicons.set_accent → nfua_common.theme.set_accent):
a grid of swatches with the default blue first, "Custom colour…" and "Reset to default". Shell-wide and live:
Settings' own icons repaint at once; other apps follow through the library's change signal. Locked with the
reason when the library has no accent yet or the change gate refuses (an automation session)."""
from PyQt6.QtCore import QRect, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (QAbstractButton, QColorDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
                             QWidget)

import controls
import look
import settingsicons as si
from model import SetError

# the colour dialog's own fields (QColorShower's HTML box, the spin boxes) in the mode in force
DIALOG = """
QColorDialog { background:%(s_nav)s; }
QColorDialog QLineEdit { background:%(s_field)s; color:%(s_text)s; border:2px solid %(s_field_border)s; padding:2px 6px;
    selection-background-color:%(s_sel)s; selection-color:%(s_sel_text)s; }
QColorDialog QLineEdit:focus { border-color:%(s_accent)s; }
QColorDialog QAbstractSpinBox QLineEdit { border:none; padding:0; background:transparent; }
"""
COLS = 9
SWATCH = 40          # every cell, selected or not: the frame and its gap are drawn INSIDE it
FRAME = 2            # the selection frame (text colour) ...
GAP = 2              # ... and the gap between it and the colour (the page shows through)


class Swatch(QAbstractButton):
    """One colour cell. Painted by itself (no QPushButton style: the window's button padding / min-height and a
    thicker border on the current one made its row taller), so its size never changes on a click."""

    def __init__(self, colour, parent=None):
        super().__init__(parent)
        self.colour = colour
        self.setFixedSize(SWATCH, SWATCH)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def sizeHint(self):
        return self.size()

    def set_current(self, on):
        self.setProperty("current", bool(on))
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        r = QRect(0, 0, SWATCH, SWATCH)
        colour = QColor(self.colour)
        if self.property("current"):                                # the frame ring, the gap left unpainted (the
            self._ring(p, r, QColor(look.col("s_text")))             # page shows through), the colour inside
            p.fillRect(r.adjusted(FRAME + GAP, FRAME + GAP, -FRAME - GAP, -FRAME - GAP), colour)
        else:
            p.fillRect(r, colour)
            if self.underMouse() and self.isEnabled():
                self._ring(p, r, QColor(look.col("s_text")))
            elif self.colour == "#000000" and look.MODE[0] == "dark":
                self._ring(p, r, QColor(look.col("s_disabled_border")), thickness=1)

    @staticmethod
    def _ring(p, r, ink, thickness=FRAME):
        w, h = r.width(), r.height()
        p.fillRect(QRect(0, 0, w, thickness), ink)
        p.fillRect(QRect(0, h - thickness, w, thickness), ink)
        p.fillRect(QRect(0, thickness, thickness, h - 2 * thickness), ink)
        p.fillRect(QRect(w - thickness, thickness, thickness, h - 2 * thickness), ink)

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)


class AccentWidget(QWidget):
    changed = pyqtSignal(str)                    # the accent in force after a click (tests wait on it)

    TARGETS = (
        ("accent", "Accent colour"),
        ("frames", "Window frames"),
        ("taskbar", "Taskbar"),
    )

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.target = "accent"
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 6, 0, 8)
        lay.setSpacing(8)
        head = QLabel("Choose your colour palette")
        head.setObjectName("header")
        lay.addWidget(head)
        self.desc = QLabel("Choose the shell accent colour, active window titlebar colour, or taskbar tint.")
        self.desc.setObjectName("dim")
        self.desc.setWordWrap(True)
        lay.addWidget(self.desc)

        trow = QHBoxLayout()
        trow.setSpacing(6)
        self.target_btns = {}
        for tid, label in self.TARGETS:
            b = QPushButton(label)
            b.setObjectName("paletteTarget_" + tid)
            b.setCheckable(True)
            b.setChecked(tid == self.target)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, k=tid: self.set_target(k))
            trow.addWidget(b)
            self.target_btns[tid] = b
        trow.addStretch(1)
        lay.addLayout(trow)

        self.target_info = QLabel("")
        self.target_info.setObjectName("dim")
        self.target_info.setWordWrap(True)
        lay.addWidget(self.target_info)

        grid = QGridLayout()
        grid.setSpacing(4)
        grid.setColumnMinimumWidth(COLS, 8)
        self.grid = grid
        self.swatches = {}
        for i, c in enumerate(si.SWATCHES):
            b = Swatch(c)
            b.setObjectName("swatch")
            b.setProperty("colour", c)
            b.setToolTip(c + ("   (default)" if c == si.DEFAULT_ACCENT else ""))
            b.setAccessibleName("Accent colour " + c)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, c=c: self.pick(c))
            if i < COLS * 4:
                grid.addWidget(b, i // COLS, i % COLS)
            else:
                grid.addWidget(b, 3, COLS + 1 + (i - COLS * 4))
            self.swatches[c] = b
        row = QHBoxLayout()
        row.addLayout(grid)
        row.addStretch(1)
        lay.addLayout(row)
        btns = QHBoxLayout()
        self.custom = QPushButton("Custom colour…")
        self.follow_btn = QPushButton("Follow accent")
        self.follow_btn.setObjectName("paletteFollow")
        self.follow_btn.hide()
        self.reset = QPushButton("Reset to default")
        btns.addWidget(self.custom)
        btns.addWidget(self.follow_btn)
        btns.addWidget(self.reset)
        btns.addStretch(1)
        lay.addLayout(btns)
        self.custom.clicked.connect(self.ask_custom)
        self.follow_btn.clicked.connect(lambda: self.pick("follow"))
        self.reset.clicked.connect(lambda: self.pick(None))
        self.msg = QLabel("")
        self.msg.setWordWrap(True)
        self.msg.hide()
        lay.addWidget(self.msg)
        self.dialog = None
        self.show_state()

    WAITING = "Accent colours turn on with the next shared-library update."

    def why_locked(self):
        if self.target == "accent":
            if not si.accent_supported():
                return self.WAITING
            return si.accent_gate()
        return None

    def _frames_tool(self):
        import store
        return store.tool("nfua-frames")

    def _taskbar_tool(self):
        import store
        return store.tool("nfua-taskbar")

    def _read_target(self, tid):
        import json
        import store
        if tid == "accent":
            return {"color": si.accent(), "follow": False, "available": si.accent_supported()}
        if tid == "frames":
            exe = self._frames_tool()
            if not exe:
                return {"color": "#000000", "follow": False, "available": False}
            rc, out, _ = store.run_split([exe, "--status"], timeout=4)
            try:
                s = (json.loads(out).get("settings") or {}) if rc == 0 else {}
            except ValueError:
                s = {}
            follow = bool(s.get("title_follow_accent"))
            col = str(s.get("effective_title_active") or s.get("title_active") or "#000000").lower()
            return {"color": col, "follow": follow, "available": bool(s)}
        if tid == "taskbar":
            exe = self._taskbar_tool()
            if not exe:
                return {"color": si.accent(), "follow": True, "accent": False, "custom": False, "available": False}
            rc, out, _ = store.run_split([exe, "--status"], timeout=4)
            try:
                s = (json.loads(out).get("settings") or {}) if rc == 0 else {}
            except ValueError:
                s = {}
            accent_on = bool(s.get("accent"))
            raw = s.get("colors.accent")
            is_null = raw in (None, "", "null")
            follow = accent_on and is_null
            if not accent_on:
                col = str(s.get("colors.background") or "#101010").lower()
            elif follow:
                col = si.accent()
            else:
                col = str(raw).lower()
            return {"color": col, "follow": follow, "accent": accent_on, "custom": not is_null, "available": bool(s)}
        return {"color": si.accent(), "follow": False, "available": False}

    def set_target(self, tid):
        if tid not in dict(self.TARGETS):
            return
        self.target = tid
        self.say("")
        self.show_state()

    def _refresh_target_buttons(self):
        for tid, b in self.target_btns.items():
            info = self._read_target(tid)
            b.setChecked(tid == self.target)
            label = dict(self.TARGETS)[tid]
            col = info["color"] if info["color"].startswith("#") else "#000000"
            if tid == "taskbar" and not info.get("accent"):
                b.setToolTip("%s: default (accent off)" % label)
            else:
                b.setToolTip("%s: %s%s" % (label, col, " (following accent)" if info.get("follow") else ""))
            b.setStyleSheet(
                "QPushButton { border-left: 8px solid %s; padding-left: 8px; padding-right: 10px; }" % col
            )

    def show_state(self):
        self._refresh_target_buttons()
        info = self._read_target(self.target)
        cur = info["color"]
        why = self.why_locked()
        waiting = (self.target == "accent" and not si.accent_supported()) or (self.target != "accent" and not info["available"])
        for w in list(self.swatches.values()) + [self.custom, self.reset]:
            w.setVisible(self.target == "accent" and not waiting or self.target != "accent")
        self.follow_btn.setVisible(self.target != "accent")
        if self.target == "accent":
            self.target_info.setText("Shell accent (%s): controls highlights, links, switches, and Settings icons." % cur)
        elif self.target == "frames":
            self.target_info.setText("Active window titlebar (%s%s)." % (
                cur, " · following shell accent" if info["follow"] else ""))
        elif not info.get("accent"):
            self.target_info.setText("Taskbar colour (default · accent off).")
        else:
            self.target_info.setText("Taskbar colour (%s%s)." % (
                cur, " · following shell accent" if info["follow"] else ""))
        for c, b in self.swatches.items():
            b.set_current(c == cur and (self.target != "taskbar" or info.get("accent", True)))
            b.setEnabled(why is None and info["available"])
        self.custom.setEnabled(why is None and info["available"])
        self.follow_btn.setEnabled(why is None and info["available"] and not info["follow"])
        if self.target == "accent":
            self.reset.setEnabled(why is None and cur != si.DEFAULT_ACCENT)
        elif self.target == "frames":
            self.reset.setEnabled(why is None and info["available"] and (cur != "#000000" or info["follow"]))
        else:
            self.reset.setEnabled(why is None and info["available"] and (info.get("accent") or info.get("custom")))
        if why:
            self.say(why, err=False)
        elif not info["available"]:
            self.say("This target's owner app is not installed.", err=False)

    def say(self, text, err=True):
        self.msg.setText(text)
        self.msg.setObjectName("err" if err else "dim")
        self.msg.style().unpolish(self.msg)
        self.msg.style().polish(self.msg)
        self.msg.setVisible(bool(text))

    def _sync_followers(self):
        import subprocess
        import store
        from nfua_common import scale
        fexe = self._frames_tool()
        if fexe:
            try:
                subprocess.Popen([fexe, "--sync-accent"], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True, env=scale.child_env())
            except Exception:
                pass

    def _apply_frames(self, colour):
        import store
        exe = self._frames_tool()
        if not exe:
            raise SetError("nfua-frames is not installed")
        if colour == "follow":
            args = [exe, "--set", "title_follow_accent", "true"]
        elif colour is None:
            args = [exe, "--set", "title_follow_accent", "false", "title_active", "default"]
        else:
            args = [exe, "--set", "title_follow_accent", "false", "title_active", colour]
        rc, out, err = store.run_split(args, timeout=30)
        if rc != 0:
            raise SetError((err or out).strip() or "nfua-frames refused the change")

    def _apply_taskbar(self, colour):
        import store
        exe = self._taskbar_tool()
        if not exe:
            raise SetError("nfua-taskbar is not installed")
        if colour is None:
            args = [exe, "--set", "accent=false", "colors.accent=null"]
        elif colour == "follow":
            args = [exe, "--set", "accent=true", "colors.accent=null"]
        else:
            args = [exe, "--set", "accent=true", "colors.accent=" + colour]
        rc, out, err = store.run_split(args, timeout=15)
        if rc != 0:
            raise SetError((err or out).strip() or "nfua-taskbar refused the change")

    def pick(self, colour):
        try:
            if self.target == "accent":
                si.set_accent(colour)
                self._sync_followers()
            elif self.target == "frames":
                self._apply_frames(colour)
            elif self.target == "taskbar":
                self._apply_taskbar(colour)
        except SetError as e:
            self.say("Not changed: %s" % e)
            return
        self.say("")
        self.show_state()
        if self.win is not None and hasattr(self.win, "changed"):
            self.win.changed.emit("accent", True)
        self.changed.emit(self._read_target(self.target)["color"])

    def ask_custom(self):
        """One colour dialog at a time, a child of this widget: it closes with the page, and a colour chosen after
        the page was left is never sent to deleted widgets. Its fields wear the window's field look (DIALOG): bare,
        the dark mode's white text sat on the light palette's white base (the HTML box)."""
        cur_col = self._read_target(self.target)["color"]
        if controls.alive(self.dialog):
            self.dialog.setCurrentColor(QColor(cur_col))
            self.dialog.show()
            self.dialog.raise_()
            return
        d = QColorDialog(QColor(cur_col), self)
        d.setWindowFlag(Qt.WindowType.Dialog, True)        # a window of its own, owned by the page
        d.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)
        d.setWindowTitle("Custom %s" % dict(self.TARGETS)[self.target].lower())
        look.styled(d, DIALOG)
        self.dialog = d
        d.colorSelected.connect(controls.if_alive(self, lambda c: self.pick(c.name())))
        d.open()
