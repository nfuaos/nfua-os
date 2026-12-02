"""Personalize > Colors (2026-11-20, unified 3-button Color Palette M-08):
the shell's light / dark mode and unified 3-button colour palette (Accent colour, Window frames,
Taskbar), matching Settings > Personalisation > Colours and written through the shared theme
library (`nfua_common.theme`) + `nfua-frames` / `nfua-taskbar` CLI tools.  Live both ways via
`theme.on_change`.  Locked with the reason in an agent session (nfua_common.automation),
unless the theme file is a test's own sandbox.

The swatches are a COPY of Settings' list (nfua-settings/iconlook.py SWATCHES, default blue first);
the Desktop never imports Settings' code.  A test compares the two lists."""
import json
import os
import pwd
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import wire  # noqa: E402
wire.setup()

from nfua_common import automation  # noqa: E402
from PyQt6.QtCore import QRect, Qt, pyqtSignal  # noqa: E402
from PyQt6.QtGui import QColor, QPainter  # noqa: E402
from PyQt6.QtWidgets import (QAbstractButton, QButtonGroup, QCheckBox, QColorDialog, QComboBox,  # noqa: E402
                             QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget)

DEFAULT_ACCENT = "#0078d7"
SWATCHES = ["#0078d7", "#0063b1", "#8e8cd8", "#6b69d6", "#8764b8", "#744da9", "#b146c2", "#881798",
            "#e3008c", "#bf0077", "#c30052", "#e81123", "#ea005e", "#d13438", "#ca5010", "#da3b01",
            "#ef6950", "#ff8c00", "#f7630c", "#ffb900", "#10893e", "#107c10", "#00cc6a", "#00b294",
            "#018574", "#038387", "#00b7c3", "#0099bc", "#2d7d9a", "#567c73", "#486860", "#498205",
            "#69797e", "#515c6b", "#4c4a48", "#7a7574", "#000000"]
COLS = 9
SWATCH = 32          # every cell, chosen or not: the frame and its gap are drawn INSIDE it (no row grows)
FRAME = 2
GAP = 2
LOCKED = "started from an %s: colours are changed only from the desktop" % automation.label()

LOOK_PRESETS = (
    ("classic", "Classic Desktop",
     {"style": "classic", "alignment": "left"},
     {"button_side": "right", "corner_radius": 0}),
    ("modern", "Modern Centered",
     {"style": "modern", "alignment": "center"},
     {"button_side": "right", "corner_radius": None}),
    ("left_dock", "Left-Control Dock",
     {"style": "modern", "alignment": "center"},
     {"button_side": "left", "corner_radius": None}),
)


def theme():
    try:
        from nfua_common import theme as t
    except ImportError:
        return None
    return t if hasattr(t, "set_mode") and hasattr(t, "set_accent") else None


def automation_locked(target_path, message):
    """None, or `message` when running from an agent session against the real home."""
    if not automation.in_environ():
        return None
    try:                                     # a test's own sandbox config file is fine
        real = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)  # home-scan: ok (gate compares sandbox vs real home)
        p = target_path() if callable(target_path) else target_path
        f = os.path.realpath(str(p or ""))
        if (f and not f.startswith(real + os.sep)) or os.path.realpath(os.path.expanduser("~")) != real:
            return None
    except Exception:
        pass
    return message


def gate():
    """None, or why this process may not change the shell's colours."""
    t = theme()
    if t is None:
        return "Colours turn on with the next shared-library update."
    return automation_locked(t.mode_file, LOCKED)


DEFAULT_RADIUS = 8             # the user's rounded corners (2026-11-20)


def _app_args(app_name, *args):
    try:
        from nfua_common import apps
        return apps.run_args(app_name, *args)
    except Exception:
        return None


def frames_args(*args):
    return _app_args("nfua-frames", *args)


def taskbar_args(*args):
    return _app_args("nfua-taskbar", *args)


def _run_tool(argv, timeout=10):
    if not argv:
        return None, "", "not installed"
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout, r.stderr
    except (OSError, subprocess.SubprocessError) as ex:
        return -1, "", str(ex)


def _child_env():
    try:
        from nfua_common import scale
        return scale.child_env()
    except Exception:
        return None


def open_app(app_name, *args):
    """Launch an auxiliary shell app detached; return (ok, error_msg)."""
    argv = _app_args(app_name, *args)
    if not argv:
        return False, "%s is not installed." % app_name
    try:
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, env=_child_env())
        return True, None
    except OSError as ex:
        return False, "Could not start %s: %s" % (app_name, ex)


def _read_status(app_name):
    """Return the settings dict from `<app> --status`, or {} if unavailable."""
    rc, out, _ = _run_tool(_app_args(app_name, "--status"), timeout=1.0)
    if rc != 0:
        return {}
    try:
        s = json.loads(out).get("settings")
        return s if isinstance(s, dict) else {}
    except (ValueError, TypeError):
        return {}


def _get_frame_key(key):
    rc, out, _ = _run_tool(frames_args("--get", key), timeout=5)
    return out.strip() if rc == 0 else None


def corner_radius(frames_st=None):
    """The window frames' corner radius now (from status or --get), None = unknown."""
    if frames_st and "corner_radius" in frames_st:
        try:
            return int(frames_st["corner_radius"])
        except (ValueError, TypeError):
            pass
    raw = _get_frame_key("corner_radius")
    try:
        return int(raw) if raw is not None else None
    except (ValueError, TypeError):
        return None


def button_side(frames_st=None):
    """Window button side ('right', 'left', or 'custom'), None = unknown."""
    if frames_st and frames_st.get("button_side"):
        return str(frames_st["button_side"])
    raw = _get_frame_key("button_side")
    return raw if raw else None


def _radius_file():
    import config as C
    return os.path.join(C.CONFIG_DIR, "corners.json")


def remember_radius(value):
    """The last rounded radius, so ticking the box again restores it."""
    import json
    try:
        os.makedirs(os.path.dirname(_radius_file()), exist_ok=True)
        with open(_radius_file(), "w", encoding="utf-8") as f:
            json.dump({"corner_radius": int(value)}, f)
    except OSError:
        pass


def remembered_radius():
    import json
    try:
        with open(_radius_file(), encoding="utf-8") as f:
            v = int(json.load(f).get("corner_radius") or 0)
        return v if 0 < v <= 12 else None
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def make_button_group(parent, layout, items, obj_prefix, on_pick):
    """Build an exclusive checkable button row and return (QButtonGroup, {key: QPushButton})."""
    grp = QButtonGroup(parent)
    grp.setExclusive(True)
    btns = {}
    for key, label in items:
        b = QPushButton(label)
        b.setObjectName(obj_prefix + key)
        b.setCheckable(True)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(lambda _c=False, k=key: on_pick(k))
        grp.addButton(b)
        layout.addWidget(b)
        btns[key] = b
    return grp, btns


def sync_button_group(group, btns, active_key, enabled, accent_hex, extra_styles=None):
    """Update checked/enabled state and active accent border for a checkable button group."""
    group.setExclusive(False)
    base = "QPushButton:checked { border: 2px solid %s; padding: 3px 9px; }" % accent_hex
    extras = extra_styles or {}
    for k, b in btns.items():
        b.setChecked(k == active_key)
        b.setEnabled(enabled)
        extra = extras.get(k, "")
        b.setStyleSheet((extra + " " + base).strip() if extra else base)
    group.setExclusive(True)


class AccentSwatch(QAbstractButton):
    """One colour cell, painted by itself so its size never changes on a click."""

    def __init__(self, colour, ink, parent=None):
        super().__init__(parent)
        self.colour, self.ink = colour, ink
        self.setFixedSize(SWATCH, SWATCH)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        note = "   (default)" if colour == DEFAULT_ACCENT else ("   (Pure Black)" if colour == "#000000" else "")
        self.setToolTip(colour + note)
        self.setAccessibleName("Accent colour " + colour)

    def sizeHint(self):
        return self.size()

    def set_current(self, on):
        self.setProperty("current", bool(on))
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        r = QRect(0, 0, SWATCH, SWATCH)
        colour = QColor(self.colour)
        ink = QColor(self.ink())
        dark_on_dark = colour.lightness() < 32 and ink.lightness() > 128
        if self.property("current"):
            self._ring(p, r, ink)
            inner = r.adjusted(FRAME + GAP, FRAME + GAP, -FRAME - GAP, -FRAME - GAP)
            p.fillRect(inner, colour)
            if dark_on_dark:
                p.setPen(QColor(255, 255, 255, 76))
                p.drawRect(inner.adjusted(0, 0, -1, -1))
        else:
            p.fillRect(r, colour)
            if dark_on_dark:
                p.setPen(QColor(255, 255, 255, 76))
                p.drawRect(r.adjusted(0, 0, -1, -1))
            if self.underMouse() and self.isEnabled():
                self._ring(p, r, ink)
        if not self.isEnabled():
            p.fillRect(r, QColor(128, 128, 128, 110))
        p.end()

    @staticmethod
    def _ring(p, r, ink):
        w, h = r.width(), r.height()
        p.fillRect(QRect(0, 0, w, FRAME), ink)
        p.fillRect(QRect(0, h - FRAME, w, FRAME), ink)
        p.fillRect(QRect(0, FRAME, FRAME, h - 2 * FRAME), ink)
        p.fillRect(QRect(w - FRAME, FRAME, FRAME, h - 2 * FRAME), ink)

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)


class ColorsSection(QWidget):
    """Colors: Choose your color (Light / Dark / Custom), unified 3-button Color Palette
    (Accent colour, Window frames, Taskbar + Follow accent + Custom colour... + Reset to default),
    Rounded window corners, and More color settings."""
    changed = pyqtSignal()                       # after this section wrote something (tests wait on it)
    MODES = ("Light", "Dark", "Custom")
    TARGETS = (
        ("accent", "Accent colour"),
        ("frames", "Window frames"),
        ("taskbar", "Taskbar"),
    )

    def __init__(self, ink=None, parent=None):
        super().__init__(parent)
        self.ink = ink or (lambda: "#ffffff")
        self._stop = None
        self.target = "accent"
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        head = QLabel("Colors")
        head.setStyleSheet("QLabel{font-size:13pt;}")
        lay.addWidget(head)
        lay.addWidget(QLabel("Choose your color"))
        self.mode = QComboBox()
        self.mode.addItems(self.MODES)
        self.mode.setFixedWidth(240)
        lay.addWidget(self.mode)
        self.custom_part = QWidget()
        cl = QVBoxLayout(self.custom_part)
        cl.setContentsMargins(0, 4, 0, 0)
        cl.setSpacing(4)
        self.rows = {}
        for key, text in (("shell", "Choose your default shell mode"), ("apps", "Choose your default app mode")):
            cl.addWidget(QLabel(text))
            c = QComboBox()
            c.addItems(["Light", "Dark"])
            c.setFixedWidth(240)
            cl.addWidget(c)
            self.rows[key] = c
        lay.addWidget(self.custom_part)
        lay.addSpacing(4)
        lay.addWidget(QLabel("Choose your colour palette"))

        trow = QHBoxLayout()
        trow.setSpacing(6)
        self.target_btns = {}
        self._target_group = QButtonGroup(self)
        self._target_group.setExclusive(True)
        for tid, label in self.TARGETS:
            b = QPushButton(label)
            b.setObjectName("paletteTarget_" + tid)
            b.setCheckable(True)
            b.setChecked(tid == self.target)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, k=tid: self.set_target(k))
            self._target_group.addButton(b)
            self.target_btns[tid] = b
            trow.addWidget(b)
        trow.addStretch(1)
        lay.addLayout(trow)

        self.target_info = QLabel("")
        self.target_info.setWordWrap(True)
        lay.addWidget(self.target_info)

        grid = QGridLayout()
        grid.setSpacing(4)
        self.swatches = {}
        for i, c in enumerate(SWATCHES):
            b = AccentSwatch(c, self.ink)
            b.clicked.connect(lambda _c=False, c=c: self.pick(c))
            grid.addWidget(b, i // COLS, i % COLS)
            self.swatches[c] = b
        gw = QWidget()
        gw.setLayout(grid)
        row = QHBoxLayout()
        row.addWidget(gw)
        row.addStretch(1)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.custom = QPushButton("Custom colour…")
        self.follow_btn = QPushButton("Follow accent")
        self.follow_btn.setObjectName("paletteFollow")
        self.follow_btn.hide()
        self.reset = QPushButton("Reset to default")
        row.addWidget(self.custom)
        row.addWidget(self.follow_btn)
        row.addWidget(self.reset)
        row.addStretch(1)
        lay.addLayout(row)
        self.custom.clicked.connect(self.ask_custom)
        self.follow_btn.clicked.connect(lambda: self.pick("follow"))
        self.reset.clicked.connect(lambda: self.pick(None))
        lay.addSpacing(4)
        wrow = QHBoxLayout()
        wrow.setSpacing(14)
        self.corners = QCheckBox("Rounded window corners")          # nfua-frames corner_radius 0 = sharp
        self.corners.setToolTip("Unticked: sharp window corners")
        self.buttons_left = QCheckBox("Window buttons on left")
        self.buttons_left.setObjectName("windowButtonsLeft")
        self.buttons_left.setToolTip("Places window controls on the left side of the titlebar")
        wrow.addWidget(self.corners)
        wrow.addWidget(self.buttons_left)
        wrow.addStretch(1)
        lay.addLayout(wrow)
        self.corners.toggled.connect(self._corners_toggled)
        self.buttons_left.toggled.connect(self._buttons_left_toggled)

        tb_row = QHBoxLayout()
        tb_row.setSpacing(6)
        tb_row.addWidget(QLabel("Taskbar"))
        self._tb_style_group, self.tb_style_btns = self._make_button_group(
            tb_row, (("classic", "Classic"), ("modern", "Modern")), "taskbarStyle_",
            lambda k: self._write(lambda: self._run_taskbar_set("style=" + k)),
        )
        tb_row.addSpacing(6)
        self._tb_align_group, self.tb_align_btns = self._make_button_group(
            tb_row, (("left", "Left"), ("center", "Centered")), "taskbarAlign_",
            lambda k: self._write(lambda: self._run_taskbar_set("alignment=" + k)),
        )
        tb_row.addStretch(1)
        lay.addLayout(tb_row)

        prow = QHBoxLayout()
        prow.setSpacing(6)
        prow.addWidget(QLabel("Look presets"))
        self._preset_group, self.preset_btns = self._make_button_group(
            prow, [(pid, label) for pid, label, _, _ in LOOK_PRESETS], "lookPreset_",
            lambda k: self._write(lambda: self._apply_preset(k)),
        )
        prow.addStretch(1)
        lay.addLayout(prow)

        self.more = QLabel('<a href="#">More color settings</a>')
        self.more.linkActivated.connect(lambda _h: self.open_settings())
        lay.addWidget(self.more)
        self.msg = QLabel("")
        self.msg.setWordWrap(True)
        self.msg.hide()
        lay.addWidget(self.msg)
        self.mode.currentIndexChanged.connect(self._mode_picked)
        for key, c in self.rows.items():
            c.currentIndexChanged.connect(lambda _i, key=key: self._row_picked(key))
        self.refresh()
        t = theme()
        if t is not None and hasattr(t, "on_change"):
            try:
                self._stop = t.on_change(self.refresh)         # Settings' changes show here at once
            except Exception:
                self._stop = None

    def _make_button_group(self, layout, items, obj_prefix, on_pick):
        return make_button_group(self, layout, items, obj_prefix, on_pick)

    def stop(self):
        if self._stop is not None:
            try:
                self._stop()
            except Exception:
                pass
            self._stop = None

    # ---- the file -> the controls
    def modes(self):
        t = theme()
        if t is None:
            return {"apps": "dark", "shell": "dark"}
        return {"apps": t.mode("apps"), "shell": t.mode("shell")}

    def accent(self):
        t = theme()
        try:
            return t.accent() if t is not None and hasattr(t, "accent") else DEFAULT_ACCENT
        except Exception:
            return DEFAULT_ACCENT

    def _read_target(self, tid, frames_st=None, taskbar_st=None):
        if tid == "accent":
            return {"color": self.accent(), "follow": False, "default": False, "available": theme() is not None}
        if tid == "frames":
            s = frames_st if frames_st is not None else _read_status("nfua-frames")
            follow = bool(s.get("title_follow_accent"))
            col = str(s.get("effective_title_active") or s.get("title_active") or "#000000").lower()
            return {"color": col, "follow": follow, "default": (col == "#000000" and not follow),
                    "available": bool(s)}
        if tid == "taskbar":
            s = taskbar_st if taskbar_st is not None else _read_status("nfua-taskbar")
            accent_on = bool(s.get("accent"))
            raw = s.get("colors.accent")
            has_own = raw not in (None, "", "null")
            follow = accent_on and not has_own
            is_default = not accent_on and not has_own
            col = "" if not accent_on else (str(raw).lower() if has_own else self.accent())
            return {"color": col, "follow": follow, "default": is_default,
                    "has_own": has_own, "accent_on": accent_on, "available": bool(s)}
        return {"color": self.accent(), "follow": False, "default": False, "available": False}

    def set_target(self, tid):
        if tid not in dict(self.TARGETS):
            return
        self.target = tid
        self.say("")
        self.refresh()

    def _refresh_target_buttons(self, frames_st, taskbar_st):
        states = {tid: self._read_target(tid, frames_st=frames_st, taskbar_st=taskbar_st)
                  for tid, _label in self.TARGETS}
        acc = self.accent()
        for tid, b in self.target_btns.items():
            info = states[tid]
            b.setChecked(tid == self.target)
            label = dict(self.TARGETS)[tid]
            col = info["color"] if info["color"].startswith("#") else "#333333"
            shown = info["color"] or "default"
            b.setToolTip("%s: %s%s" % (label, shown, " (following accent)" if info.get("follow") else ""))
            b.setStyleSheet(
                "QPushButton { border-left: 8px solid %s; padding: 3px 10px 3px 8px; }"
                "QPushButton:checked { border-top: 2px solid %s; border-right: 2px solid %s; border-bottom: 2px solid %s; }"
                % (col, acc, acc, acc)
            )
        return states[self.target]

    @staticmethod
    def _sync_button_group(group, btns, active_key, enabled, accent_hex):
        sync_button_group(group, btns, active_key, enabled, accent_hex)

    def refresh(self):
        m = self.modes()
        widgets = [self.mode] + list(self.rows.values())
        for w in widgets:
            w.blockSignals(True)
        self._custom = getattr(self, "_custom", False) or m["apps"] != m["shell"]    # Custom stays once chosen
        self.mode.setCurrentIndex(2 if self._custom else (0 if m["apps"] == "light" else 1))
        for key, c in self.rows.items():
            c.setCurrentIndex(0 if m[key] == "light" else 1)
        for w in widgets:
            w.blockSignals(False)
        self.custom_part.setVisible(self._custom)

        frames_st = _read_status("nfua-frames")
        taskbar_st = _read_status("nfua-taskbar")
        info = self._refresh_target_buttons(frames_st, taskbar_st)
        cur = info["color"]
        why = gate()
        acc = self.accent()
        if self.target == "accent":
            self.target_info.setText("Shell accent (%s): highlights, links, switches, and menu icons." % cur)
        elif self.target == "frames":
            self.target_info.setText("Active window titlebar (%s%s)." % (
                cur, " · following shell accent" if info["follow"] else ""))
        else:
            if not info.get("accent_on"):
                self.target_info.setText("Taskbar colour (default · shell theme).")
            else:
                self.target_info.setText("Taskbar colour (%s%s)." % (
                    cur, " · following shell accent" if info["follow"] else ""))
        self.follow_btn.setVisible(self.target != "accent")
        ok = why is None and info["available"]
        for c, b in self.swatches.items():
            b.set_current(bool(cur) and c == cur)
            b.setEnabled(ok)
        for w in [self.mode] + list(self.rows.values()):
            w.setEnabled(why is None)
        self.custom.setEnabled(ok)
        self.follow_btn.setEnabled(ok and not info["follow"])
        if self.target == "accent":
            self.reset.setEnabled(ok and cur != DEFAULT_ACCENT)
        elif self.target == "frames":
            self.reset.setEnabled(ok and (cur != "#000000" or info["follow"]))
        else:
            self.reset.setEnabled(ok and not info["default"])

        r = corner_radius(frames_st)
        self.corners.blockSignals(True)
        self.corners.setChecked(bool(r))
        self.corners.blockSignals(False)
        self.corners.setEnabled(why is None and r is not None)

        side = button_side(frames_st)
        self.buttons_left.blockSignals(True)
        self.buttons_left.setChecked(side == "left")
        self.buttons_left.blockSignals(False)
        self.buttons_left.setEnabled(why is None and side is not None)

        tb_style = str(taskbar_st.get("style") or "")
        tb_align = str(taskbar_st.get("alignment") or "")
        tb_ok = why is None and bool(taskbar_st)
        self._sync_button_group(self._tb_style_group, self.tb_style_btns, tb_style, tb_ok, acc)
        self._sync_button_group(self._tb_align_group, self.tb_align_btns, tb_align, tb_ok, acc)

        active_preset = None
        if tb_style == "classic" and tb_align == "left" and side == "right" and r == 0:
            active_preset = "classic"
        elif tb_style == "modern" and tb_align == "center" and side == "right" and bool(r):
            active_preset = "modern"
        elif tb_style == "modern" and tb_align == "center" and side == "left" and bool(r):
            active_preset = "left_dock"
        self._sync_button_group(self._preset_group, self.preset_btns, active_preset,
                                why is None and bool(frames_st) and bool(taskbar_st), acc)

        if why:
            self.say(why)
        elif not info["available"]:
            self.say("This target's owner app is not installed.")
        else:
            self.say("")

    def say(self, text):
        self.msg.setText(text)
        self.msg.setVisible(bool(text))

    # ---- the controls -> the file (only through the library / owner CLIs)
    def _write(self, fn):
        why = gate()
        if why:
            self.say(why)
            return False
        try:
            fn()
        except Exception as ex:
            self.say("Not changed: %s" % ex)
            return False
        self.refresh()
        self.changed.emit()
        return True

    def _mode_picked(self, i):
        if i == 2:                               # Custom: the two rows, nothing written yet
            self._custom = True
            self.custom_part.setVisible(True)
            return
        self._custom = False
        v = "light" if i == 0 else "dark"
        self._write(lambda: theme().set_mode(apps=v, shell=v))

    def _row_picked(self, key):
        v = "light" if self.rows[key].currentIndex() == 0 else "dark"
        self._custom = True
        self._write(lambda: theme().set_mode(**{key: v}))

    def _sync_followers(self):
        argv = frames_args("--sync-accent")
        if argv:
            try:
                subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True, env=_child_env())
            except OSError:
                pass

    def _run_frames_set(self, *args):
        argv = frames_args("--set", *args)
        if not argv:
            raise RuntimeError("nfua-frames is not installed")
        rc, out, err = _run_tool(argv, timeout=30)
        if rc != 0:
            raise RuntimeError((err or out).strip() or "nfua-frames refused the change")

    def _run_taskbar_set(self, *args):
        argv = taskbar_args("--set", *args)
        if not argv:
            raise RuntimeError("nfua-taskbar is not installed")
        rc, out, err = _run_tool(argv, timeout=15)
        if rc != 0:
            raise RuntimeError((err or out).strip() or "nfua-taskbar refused the change")

    def _apply_frames(self, colour):
        if colour == "follow":
            self._run_frames_set("title_follow_accent", "true")
        elif colour is None:
            self._run_frames_set("title_follow_accent", "false", "title_active", "default")
        else:
            self._run_frames_set("title_follow_accent", "false", "title_active", colour)

    def _apply_taskbar(self, colour):
        if colour is None:
            self._run_taskbar_set("accent=false", "colors.accent=null")
        elif colour == "follow":
            self._run_taskbar_set("accent=true", "colors.accent=null")
        else:
            self._run_taskbar_set("accent=true", "colors.accent=" + colour)

    def _apply_preset(self, preset_id):
        preset = next((p for p in LOOK_PRESETS if p[0] == preset_id), None)
        if preset is None:
            return
        _pid, _label, tb_cfg, fr_cfg = preset
        cur = corner_radius()
        rad = fr_cfg["corner_radius"]
        if rad == 0:
            if cur:
                remember_radius(cur)
        else:
            rad = cur if (cur and 0 < cur <= 12) else (remembered_radius() or DEFAULT_RADIUS)
        self._run_taskbar_set("style=" + tb_cfg["style"], "alignment=" + tb_cfg["alignment"])
        self._run_frames_set("button_side", fr_cfg["button_side"], "corner_radius", str(rad))

    def pick(self, colour):
        if self.target == "accent":
            def do():
                theme().set_accent(colour)
                self._sync_followers()
            self._write(do)
        elif self.target == "frames":
            self._write(lambda: self._apply_frames(colour))
        elif self.target == "taskbar":
            self._write(lambda: self._apply_taskbar(colour))

    def ask_custom(self):
        cur = self._read_target(self.target)["color"] or self.accent()
        c = QColorDialog.getColor(QColor(cur), self, "Custom %s" % dict(self.TARGETS)[self.target].lower())
        if c.isValid():
            self.pick(c.name())

    def _corners_toggled(self, on):
        """Rounded (the last rounded radius, default 8) or sharp (0), through the frames app."""
        cur = corner_radius()
        if not on and cur:
            remember_radius(cur)
        value = (remembered_radius() or DEFAULT_RADIUS) if on else 0
        if not self._write(lambda: self._run_frames_set("corner_radius", str(value))):
            self.refresh()

    def _buttons_left_toggled(self, on):
        """Place window control buttons on the left or right via nfua-frames."""
        if not self._write(lambda: self._run_frames_set("button_side", "left" if on else "right")):
            self.refresh()

    def open_settings(self):
        """Settings at Personalisation > Colours (its own deep link)."""
        ok, err = open_app("nfua-settings", "--page", "colours")
        if not ok:
            self.say("Settings is not installed." if "not installed" in (err or "") else err)
