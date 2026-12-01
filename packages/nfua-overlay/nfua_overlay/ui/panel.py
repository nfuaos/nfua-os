"""The overlay panel: a sleek top gaming strip with single-window inline expandable drawers
(override-redirect, opaque: there is no compositor).

Header: title, live state badge (STANDBY / REPLAY / REC MM:SS / ARMED), compact live GPU stat pill,
and close button.
Main row: 5 icon-first tiles (Instant Replay, Record, FPS Cap + picker, V-Sync, HUD & Bench) plus a
compact right utility column (Clips over Mic / Screenshot / Settings).
Inline drawers: all submenus expand downward inside this same Panel window (never separate popup
windows) so keyboard and pointer grabs stay intact. Esc closes an open drawer first, then the panel.
Nothing ticks while the panel is closed."""
import json
import os

from PyQt6.QtCore import QEvent, QObject, QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QGuiApplication, QIcon
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QSizePolicy, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from nfua_common import fmt, instance, lockwatch

from .. import APP, DISPLAY_NAME, bench, gate, settings, stats
from . import icons, look

PRESET_TILES = {"p_minimal": "minimal", "p_pro": "pro", "p_detailed": "detailed", "p_custom": "custom"}
PRESET_LABELS = {"minimal": "Minimal", "pro": "Pro", "detailed": "Detailed", "custom": "Custom"}
SAVE = {"s30": 30, "s60": 60, "s120": 120, "s300": 300, "sall": None}
VSYNC_CYCLE = ("game", "off", "on")
VSYNC_LABELS = {"game": "Game", "off": "Off", "on": "On"}
DRAWERS = ("replay", "record", "fps_cap", "hud", "clips")
DRAWER_OPENER = {"replay": "replay", "record": "record", "fps_cap": "fps_cap_menu", "hud": "hud", "clips": "clips"}
OPENER_TO_DRAWER = {v: k for k, v in DRAWER_OPENER.items()}
LEAVES = frozenset({
    "s30", "s60", "s120", "s300", "sall",
    "record_toggle", "record_settings",
    "results", "hud_customise",
    "open", "folder", "shot", "settings",
})
READONLY_GATED = frozenset({
    "replay_toggle", "s30", "s60", "s120", "s300", "sall",
    "record_toggle",
    "fps_cap", "fps_cap_0", "fps_cap_auto", "fps_cap_60", "fps_cap_120", "fps_cap_141", "fps_cap_spin", "fps_cap_apply",
    "vsync",
    "p_minimal", "p_pro", "p_detailed", "p_custom", "toggle_hud", "bench",
    "mic", "shot",
})


def mmss(sec):
    sec = int(max(0, sec))
    return "%d:%02d" % (sec // 60, sec % 60) if sec < 3600 else "%d:%02d:%02d" % (sec // 3600, sec // 60 % 60, sec % 60)


def _short_len(sec):
    sec = int(max(0, sec))
    if sec >= 60 and sec % 60 == 0:
        return "%dm" % (sec // 60)
    if sec >= 60:
        return "%dm %ds" % (sec // 60, sec % 60)
    return "%ds" % sec


def _compact_gpu_text(g):
    if g.get("state"):
        return "%s \u00b7 %s" % (g.get("name") or "GPU", g["state"])
    dash = "\u2014"

    def n(key, unit):
        return "%s %s" % (fmt.num(g[key], 0), unit) if g.get(key) is not None else dash
    name = g.get("name") or "GPU"
    bits = [name, n("temp", "\u00b0C"),
            ("%s %%" % fmt.num(g["load"], 0)) if g.get("load") is not None else dash,
            n("power", "W")]
    return " \u00b7 ".join(bits)


class _LockBridge(QObject):
    locked = pyqtSignal(str)


class Panel(QWidget):
    def __init__(self, lk, actions):
        """actions: object with send(line) -> (rc, dict), screenshot(), open_folder(), settings(),
        bench_toggle(), gpu() -> dict | None, close_panel()."""
        flags = (Qt.WindowType.X11BypassWindowManagerHint | Qt.WindowType.FramelessWindowHint
                 | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        super().__init__(None, flags)
        self.lk, self.act = lk, actions
        self.setObjectName("panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setWindowTitle(DISPLAY_NAME)
        self.readonly = gate.gate()
        self.st = {}
        self.live_bench = {"fps_limit": 0, "vsync": "game"}
        self._last_synced_cap = None
        self.grabbed = False
        self.mouse_grabbed = False
        self.tiles = {}
        self.hints = {}
        self.tile_hints = {}
        self.footer_hints = []
        self.drawers = {}
        self.drawer_rows = {}
        self.open_drawer = None
        self.focus_key = "replay"

        px = lk.px
        self.setFixedWidth(px(840))
        s = settings.load()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(px(10), px(8), px(10), px(8))
        outer.setSpacing(px(6))

        # ---- Slim top bar
        header = QFrame()
        header.setObjectName("headerCard")
        top = QHBoxLayout(header)
        top.setContentsMargins(px(10), px(5), px(8), px(5))
        top.setSpacing(px(8))
        bar = QFrame()
        bar.setObjectName("accentBar")
        bar.setFixedSize(max(2, px(3)), px(16))
        top.addWidget(bar)
        self.title = QLabel(DISPLAY_NAME)
        self.title.setObjectName("title")
        self.title.setFont(lk.font(13, bold=True))
        top.addWidget(self.title)
        self.state_badge = QLabel("STANDBY")
        self.state_badge.setObjectName("stateBadge")
        self.state_badge.setFont(lk.heading(9, spacing=0.8))
        self.state_badge.setProperty("state", "off")
        top.addWidget(self.state_badge)
        top.addStretch(1)

        self.gpu_badge = QFrame()
        self.gpu_badge.setObjectName("gpuBadge")
        gb = QHBoxLayout(self.gpu_badge)
        gb.setContentsMargins(px(6), px(2), px(8), px(2))
        gb.setSpacing(px(6))
        gtag = QLabel("GPU")
        gtag.setObjectName("gpuTag")
        gtag.setFont(lk.heading(8, spacing=0.7))
        gb.addWidget(gtag)
        self.stats = QLabel("")
        self.stats.setObjectName("stats")
        self.stats.setFont(lk.font(10))
        gb.addWidget(self.stats)
        top.addWidget(self.gpu_badge)

        self.closeb = QToolButton()
        self.closeb.setObjectName("close")
        self.closeb.setText("\u2715")
        self.closeb.setFont(lk.font(11, bold=True))
        self.closeb.setToolTip("Close (Esc)")
        self.closeb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.closeb.clicked.connect(self.act.close_panel)
        top.addWidget(self.closeb)
        outer.addWidget(header)

        # ---- Main row: 5 unified icon-first tiles + compact right utility column
        main_row = QHBoxLayout()
        main_row.setSpacing(px(8))

        tile_h = px(106)
        pill_h = px(22)
        top_h = tile_h - pill_h
        self._add_main_tile(main_row, "replay", "Instant Replay\nOff", top_h, pill_h, hk_name="save_replay", s=s,
                            checkable=True)
        self._add_main_tile(main_row, "record", "Record\nOff", top_h, pill_h, hk_name="record", s=s)

        # Unified FPS Cap tile: 1-click toggle top + integrated full-width Presets pill bottom
        fps_box = QVBoxLayout()
        fps_box.setContentsMargins(0, 0, 0, 0)
        fps_box.setSpacing(0)
        b_cap = self._make_button("fps_cap", "FPS Cap\nOff", obj="tileTop", min_h=top_h, checkable=True,
                                  tool_style=Qt.ToolButtonStyle.ToolButtonTextUnderIcon, icon_kind="fps_cap")
        b_cap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        b_cap.setFixedHeight(top_h)
        b_sub = self._make_button("fps_cap_menu", "Presets", obj="tilePill", min_h=pill_h,
                                  tool_style=Qt.ToolButtonStyle.ToolButtonTextBesideIcon, icon_kind="chevron",
                                  icon_px=10, font_sz=9)
        b_sub.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        b_sub.setFixedHeight(pill_h)
        b_sub.setToolTip("Choose FPS cap")
        fps_box.addWidget(b_cap)
        fps_box.addWidget(b_sub)
        main_row.addLayout(fps_box, 1)

        self._add_main_tile(main_row, "vsync", "V-Sync\nGame", top_h, pill_h, static_hint="Per-game", checkable=True)
        self._add_main_tile(main_row, "hud", "HUD && Bench\nPro", top_h, pill_h, hk_name="fps", s=s, checkable=True)

        # Right utility column: Clips tile over 3 square icon buttons (Mic · Screenshot · Settings)
        util_col = QVBoxLayout()
        util_col.setContentsMargins(0, 0, 0, 0)
        util_col.setSpacing(px(6))
        sq_w, sq_h = px(46), px(44)
        util_w = sq_w * 3 + px(6) * 2
        b_clips = self._make_button("clips", "Clips\nNo clips", obj="tile", min_h=tile_h - sq_h - px(6),
                                    tool_style=Qt.ToolButtonStyle.ToolButtonTextBesideIcon, icon_kind="clips",
                                    icon_px=18, font_sz=11)
        b_clips.setFixedSize(util_w, tile_h - sq_h - px(6))
        util_col.addWidget(b_clips)

        sq_row = QHBoxLayout()
        sq_row.setContentsMargins(0, 0, 0, 0)
        sq_row.setSpacing(px(6))
        for k, tip in (("mic", "Microphone"), ("shot", "Screenshot"), ("settings", "Settings")):
            ub = self._make_button(k, "", obj="utilBtn", min_w=sq_w, min_h=sq_h, checkable=(k == "mic"),
                                   tool_style=Qt.ToolButtonStyle.ToolButtonIconOnly, icon_kind=k, icon_px=18)
            ub.setFixedSize(sq_w, sq_h)
            ub.setToolTip(tip)
            sq_row.addWidget(ub)
        util_col.addLayout(sq_row)
        main_row.addLayout(util_col, 0)
        outer.addLayout(main_row)

        # ---- Single-window inline expandable drawer host
        self.drawer_host = QFrame()
        self.drawer_host.setObjectName("drawerCard")
        self.drawer_host.setVisible(False)
        dh_lay = QVBoxLayout(self.drawer_host)
        dh_lay.setContentsMargins(px(10), px(8), px(10), px(8))
        dh_lay.setSpacing(px(6))
        self._build_drawers(dh_lay, s)
        outer.addWidget(self.drawer_host)

        # ---- Compact footer strip: active-state indicator + status + clean hotkey pills
        footer = QFrame()
        footer.setObjectName("footerCard")
        fl = QVBoxLayout(footer)
        fl.setContentsMargins(px(10), px(5), px(10), px(5))
        fl.setSpacing(px(2))
        status_row = QHBoxLayout()
        status_row.setSpacing(px(7))
        self.status_dot = QFrame()
        self.status_dot.setObjectName("statusDot")
        self.status_dot.setFixedSize(px(8), px(8))
        self.status_dot.setProperty("state", "off")
        status_row.addWidget(self.status_dot)
        self.status = QLabel("")
        self.status.setFont(lk.font(10))
        self.status.setWordWrap(False)
        status_row.addWidget(self.status, 1)
        self.hotkeys_pill = QLabel("")
        self.hotkeys_pill.setObjectName("keycapPill")
        self.hotkeys_pill.setFont(lk.font(9))
        status_row.addWidget(self.hotkeys_pill)
        for hk_key, lbl in (("record", "Rec"), ("save_replay", "Save"), ("fps", "HUD")):
            p = QLabel("")
            p.setObjectName("keycapPill")
            p.setFont(lk.font(9))
            status_row.addWidget(p)
            self.footer_hints.append((p, hk_key, lbl))
        fl.addLayout(status_row)
        self.note = QLabel("")
        self.note.setObjectName("warn")
        self.note.setFont(lk.font(10))
        self.note.setWordWrap(True)
        self.note.setVisible(False)
        fl.addWidget(self.note)
        outer.addWidget(footer)

        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.refresh)
        self.gpu_timer = QTimer(self)
        self.gpu_timer.setInterval(1000)
        self.gpu_timer.timeout.connect(self.refresh_gpu)
        self._lock_bridge = _LockBridge(self)
        self._lock_bridge.locked.connect(self._on_session_locked)
        self._lock_watch = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._refresh_icons()
        self.select_key("replay")

    # ---- widget builders
    def _make_button(self, key, text, obj="tile", min_w=0, min_h=0, checkable=False,
                     tool_style=Qt.ToolButtonStyle.ToolButtonTextOnly, icon_kind=None, icon_px=20, font_sz=11):
        b = QToolButton()
        b.setObjectName(obj)
        b.setText(text)
        b.setFont(self.lk.font(font_sz, bold=(obj in ("tile", "tileTop"))))
        if min_w or min_h:
            b.setMinimumSize(min_w, min_h)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setCheckable(checkable)
        b.setToolButtonStyle(tool_style)
        if icon_kind:
            b.setProperty("_icon_kind", icon_kind)
            b.setProperty("_icon_px", icon_px)
            b.setIconSize(QSize(self.lk.px(icon_px), self.lk.px(icon_px)))
        b.clicked.connect(lambda _c=False, k=key: (self.select_key(k), self.press(k)))
        self.tiles[key] = b
        return b

    def _add_main_tile(self, parent_layout, key, text, top_h, pill_h, hk_name=None, s=None,
                       static_hint="", checkable=False):
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        b = self._make_button(key, text, obj="tileTop", min_h=top_h, checkable=checkable,
                              tool_style=Qt.ToolButtonStyle.ToolButtonTextUnderIcon, icon_kind=key, icon_px=20, font_sz=11)
        b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        b.setFixedHeight(top_h)
        col.addWidget(b)
        txt = (s.get("key_" + hk_name, "") if (hk_name and s) else "") or static_hint or "\u2014"
        hint = QLabel(txt)
        hint.setObjectName("tileHint")
        hint.setFont(self.lk.font(9))
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setFixedHeight(pill_h)
        col.addWidget(hint)
        if hk_name:
            self.tile_hints[key] = (hint, hk_name)
        parent_layout.addLayout(col, 1)
        return b

    def _keycap(self, lay, key, hk_name, s):
        txt = s.get("key_" + hk_name, "") if hk_name else ""
        h = QLabel(txt)
        h.setObjectName("keycapPill" if txt else "hint")
        h.setFont(self.lk.font(9))
        h.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h.setVisible(bool(txt))
        lay.addWidget(h)
        self.hints[key] = (h, hk_name)

    def _drawer_btn(self, lay, key, text, checkable=False, hk_name=None, s=None):
        b = self._make_button(key, text, obj="drawerBtn", min_h=self.lk.px(28), checkable=checkable, font_sz=11)
        lay.addWidget(b)
        if hk_name and s is not None:
            self._keycap(lay, key, hk_name, s)
        return b

    def _build_drawers(self, host_lay, s):
        px = self.lk.px

        # 1. Instant Replay drawer
        w_rep = QWidget()
        l_rep = QHBoxLayout(w_rep)
        l_rep.setContentsMargins(0, 0, 0, 0)
        l_rep.setSpacing(px(6))
        self._drawer_btn(l_rep, "replay_toggle", "Turn On", checkable=True, hk_name="replay", s=s)
        sep = QLabel("Save:")
        sep.setObjectName("hint")
        sep.setFont(self.lk.font(10, bold=True))
        l_rep.addSpacing(px(6))
        l_rep.addWidget(sep)
        for k, txt in (("s30", "30 s"), ("s60", "1 min"), ("s120", "2 min"), ("s300", "5 min")):
            self._drawer_btn(l_rep, k, txt)
        self._drawer_btn(l_rep, "sall", "All", hk_name="save_replay", s=s)
        l_rep.addStretch(1)
        self._register_drawer("replay", w_rep, [["replay_toggle", "s30", "s60", "s120", "s300", "sall"]], host_lay)

        # 2. Record drawer
        w_rec = QWidget()
        l_rec = QHBoxLayout(w_rec)
        l_rec.setContentsMargins(0, 0, 0, 0)
        l_rec.setSpacing(px(8))
        self._drawer_btn(l_rec, "record_toggle", "Start Recording", hk_name="record", s=s)
        self._drawer_btn(l_rec, "record_settings", "Recording settings\u2026")
        l_rec.addStretch(1)
        self._register_drawer("record", w_rec, [["record_toggle", "record_settings"]], host_lay)

        # 3. FPS Cap picker drawer
        w_fps = QWidget()
        l_fps = QHBoxLayout(w_fps)
        l_fps.setContentsMargins(0, 0, 0, 0)
        l_fps.setSpacing(px(6))
        lbl = QLabel("FPS Cap:")
        lbl.setObjectName("hint")
        lbl.setFont(self.lk.font(10, bold=True))
        l_fps.addWidget(lbl)
        for k, txt in (("fps_cap_0", "Off"), ("fps_cap_auto", "Auto"), ("fps_cap_60", "60"),
                       ("fps_cap_120", "120"), ("fps_cap_141", "141")):
            self._drawer_btn(l_fps, k, txt, checkable=True)
        l_fps.addSpacing(px(4))
        self.fps_cap_spin = QSpinBox()
        self.fps_cap_spin.setObjectName("capSpin")
        self.fps_cap_spin.setFont(self.lk.font(11))
        self.fps_cap_spin.setRange(0, 1000)
        self.fps_cap_spin.setSpecialValueText("Off")
        self.fps_cap_spin.setSuffix(" FPS")
        self.fps_cap_spin.setFixedHeight(px(28))
        self.fps_cap_spin.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.fps_cap_spin.installEventFilter(self)
        if self.fps_cap_spin.lineEdit() is not None:
            self.fps_cap_spin.lineEdit().setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.fps_cap_spin.lineEdit().installEventFilter(self)
        self.tiles["fps_cap_spin"] = self.fps_cap_spin
        l_fps.addWidget(self.fps_cap_spin)
        self._drawer_btn(l_fps, "fps_cap_apply", "Apply")
        l_fps.addStretch(1)
        self._register_drawer(
            "fps_cap", w_fps,
            [["fps_cap_0", "fps_cap_auto", "fps_cap_60", "fps_cap_120", "fps_cap_141", "fps_cap_spin", "fps_cap_apply"]],
            host_lay,
        )

        # 4. HUD & Bench drawer
        w_hud = QWidget()
        l_hud = QVBoxLayout(w_hud)
        l_hud.setContentsMargins(0, 0, 0, 0)
        l_hud.setSpacing(px(6))
        r1 = QHBoxLayout()
        r1.setSpacing(px(6))
        lh = QLabel("HUD:")
        lh.setObjectName("hint")
        lh.setFont(self.lk.font(10, bold=True))
        r1.addWidget(lh)
        for k, txt in (("p_minimal", "Minimal"), ("p_pro", "Pro"), ("p_detailed", "Detailed"), ("p_custom", "Custom")):
            self._drawer_btn(r1, k, txt, checkable=True)
        r1.addSpacing(px(6))
        self._drawer_btn(r1, "toggle_hud", "Toggle HUD", checkable=True, hk_name="fps", s=s)
        r1.addStretch(1)
        l_hud.addLayout(r1)

        r2 = QHBoxLayout()
        r2.setSpacing(px(6))
        lb = QLabel("Benchmark:")
        lb.setObjectName("hint")
        lb.setFont(self.lk.font(10, bold=True))
        r2.addWidget(lb)
        self._drawer_btn(r2, "bench", "Start Benchmark", checkable=True, hk_name="bench", s=s)
        self._drawer_btn(r2, "results", "Results")
        self._drawer_btn(r2, "hud_customise", "Customize HUD\u2026")
        r2.addStretch(1)
        l_hud.addLayout(r2)
        self._register_drawer(
            "hud", w_hud,
            [["p_minimal", "p_pro", "p_detailed", "p_custom", "toggle_hud"],
             ["bench", "results", "hud_customise"]],
            host_lay,
        )

        # 5. Clips drawer
        w_clips = QWidget()
        l_clips = QHBoxLayout(w_clips)
        l_clips.setContentsMargins(0, 0, 0, 0)
        l_clips.setSpacing(px(8))
        self._drawer_btn(l_clips, "open", "Open Last Clip", hk_name="open_last", s=s)
        self._drawer_btn(l_clips, "folder", "Show in Folder")
        l_clips.addStretch(1)
        self._register_drawer("clips", w_clips, [["open", "folder"]], host_lay)

    def _register_drawer(self, name, widget, rows, host_lay):
        widget.setVisible(False)
        host_lay.addWidget(widget)
        self.drawers[name] = widget
        self.drawer_rows[name] = rows

    # ---- icons & theming
    def _refresh_icons(self):
        c_text = look.C.get("text", "#e8edf6")
        c_good = look.C.get("good", "#38f2af")
        c_warn = look.C.get("warn", "#ff6b6b")
        for k, b in self.tiles.items():
            kind = b.property("_icon_kind")
            if not kind:
                continue
            sz = self.lk.px(int(b.property("_icon_px") or 20))
            if k == "mic":
                mic_state = b.property("mic")
                use_kind = "mic_off" if mic_state == "off" else "mic"
                col = c_warn if mic_state == "off" else c_good
                pm = icons.tile_pixmap(use_kind, sz, colour=col)
            elif k == "fps_cap_menu":
                pm = icons.tile_pixmap("chevron", sz, colour=look.C.get("hint", c_text))
            else:
                pm = icons.tile_pixmap(kind, sz, colour=c_text)
            if pm is not None and not pm.isNull():
                b.setIcon(QIcon(pm))

    def restyle(self):
        self._refresh_icons()
        for w in self.tiles.values():
            w.style().unpolish(w)
            w.style().polish(w)

    def _sync_hints(self, s):
        for key, (h, hk) in self.hints.items():
            txt = s.get("key_" + hk, "") if hk else ""
            want_name = "keycapPill" if txt else "hint"
            if h.text() != txt:
                h.setText(txt)
            h.setVisible(bool(txt))
            if h.objectName() != want_name:
                h.setObjectName(want_name)
                h.style().unpolish(h)
                h.style().polish(h)
        for _key, (h, hk) in self.tile_hints.items():
            txt = s.get("key_" + hk, "") or "\u2014"
            if h.text() != txt:
                h.setText(txt)
        hk_on = bool(s.get("hotkeys_enabled", False))
        self.hotkeys_pill.setText("Hotkeys ON" if hk_on else "Hotkeys off")
        for p, hk_key, lbl in self.footer_hints:
            kv = s.get("key_" + hk_key, "")
            p.setText("%s: %s" % (lbl, kv))
            p.setVisible(bool(kv))

    def _set_prop(self, w, name, val):
        if w.property(name) != val:
            w.setProperty(name, val)
            w.style().unpolish(w)
            w.style().polish(w)

    def _set_badge(self, state, text):
        if self.state_badge.text() != text:
            self.state_badge.setText(text)
        self._set_prop(self.state_badge, "state", state)
        if hasattr(self, "status_dot"):
            self._set_prop(self.status_dot, "state", state)

    # ---- navigation & selection
    def _nav_rows(self):
        rows = [
            ["replay", "record", "fps_cap", "fps_cap_menu", "vsync", "hud", "clips"],
            ["mic", "shot", "settings"],
        ]
        if self.open_drawer and self.open_drawer in self.drawer_rows:
            rows.extend(self.drawer_rows[self.open_drawer])
        return rows

    def _nav_order(self):
        return [k for row in self._nav_rows() for k in row]

    def select_key(self, key):
        order = self._nav_order()
        if key not in order:
            key = order[0]
        self.focus_key = key
        for k, w in self.tiles.items():
            self._set_prop(w, "sel", "true" if k == key else "false")

    def select(self, i):
        """Mark navigable item i (an override-redirect window is never 'active', so Qt's own focus
        cannot be used to show or track it)."""
        order = self._nav_order()
        self.select_key(order[i % len(order)])

    def focus(self):
        return self.focus_key

    # ---- inline drawers
    def set_drawer(self, name):
        if name is not None and name not in self.drawers:
            name = None
        if self.open_drawer == name:
            return
        prev = self.open_drawer
        self.open_drawer = name
        for dname, dw in self.drawers.items():
            dw.setVisible(dname == name)
        self.drawer_host.setVisible(name is not None)
        for dname, opener in DRAWER_OPENER.items():
            self._set_prop(self.tiles[opener], "drawer_open", "true" if dname == name else "false")
        if name == "fps_cap":
            self._sync_fps_spin(force=True)
        if name is None and prev and self.focus_key not in self._nav_order():
            self.select_key(DRAWER_OPENER.get(prev, "replay"))
        elif self.focus_key not in self._nav_order():
            self.select_key("replay")
        if self.isVisible():
            self.adjustSize()
            self.place()

    def toggle_drawer(self, name):
        self.set_drawer(None if self.open_drawer == name else name)

    # ---- monitor Hz & live FPS cap / V-Sync
    def _monitor_hz(self):
        scr = QGuiApplication.primaryScreen()
        hz = scr.refreshRate() if scr else 0.0
        return float(hz) if hz and hz > 1.0 else 60.0

    def _auto_fps_cap(self):
        return max(1, int(round(self._monitor_hz())) - 3)

    def _sync_fps_spin(self, force=False):
        lim = int(self.live_bench.get("fps_limit", 0))
        if force or self._last_synced_cap != lim:
            self._last_synced_cap = lim
            self.fps_cap_spin.setValue(lim if lim > 0 else self._auto_fps_cap())

    def _apply_fps_cap(self, val):
        if self.readonly:
            return
        val = max(0, min(1000, int(val)))
        cur = int(self.live_bench.get("fps_limit", 0))
        if val == 0 and cur > 0:
            settings.apply_many({"fps_cap_last": cur})
        elif val > 0:
            settings.apply_many({"fps_cap_last": val})
        bench.set_live(fps_limit=val)
        self._last_synced_cap = None

    def _toggle_fps_cap(self):
        if self.readonly:
            return
        cur = int(self.live_bench.get("fps_limit", 0))
        if cur > 0:
            settings.apply_many({"fps_cap_last": cur})
            bench.set_live(fps_limit=0)
        else:
            last = int(settings.load().get("fps_cap_last", 0) or 0)
            target = last if last > 0 else self._auto_fps_cap()
            if last <= 0:
                settings.apply_many({"fps_cap_last": target})
            bench.set_live(fps_limit=target)
        self._last_synced_cap = None

    def _cycle_vsync(self):
        if self.readonly:
            return
        cur = self.live_bench.get("vsync", "game")
        idx = VSYNC_CYCLE.index(cur) if cur in VSYNC_CYCLE else 0
        nxt = VSYNC_CYCLE[(idx + 1) % len(VSYNC_CYCLE)]
        bench.set_live(vsync=nxt)

    # ---- showing & placement
    def place(self):
        self.adjustSize()
        scr_obj = QGuiApplication.primaryScreen()
        scr = scr_obj.geometry() if scr_obj else QRect(0, 0, 1920, 1080)
        corner = settings.load()["panel_corner"]
        m = self.lk.px(12)
        w, h = self.width(), self.height()
        if corner == "left":
            x, y = scr.x() + m, scr.y() + (scr.height() - h) // 2
        elif corner == "right":
            x, y = scr.right() - w - m, scr.y() + (scr.height() - h) // 2
        else:
            x, y = scr.x() + (scr.width() - w) // 2, scr.y() + m
        self.move(x, y)

    def _start_lock_watch(self):
        if self._lock_watch is not None:
            return
        self._lock_watch = lockwatch.LockWatch(on_lock=self._lock_bridge.locked.emit)

    def close_lock_watch(self):
        w = self._lock_watch
        self._lock_watch = None
        if w is not None:
            w.close()

    def _on_session_locked(self, _reason=""):
        self.close_panel()

    def open(self):
        if lockwatch.is_session_locked():
            return
        self._start_lock_watch()
        self.set_drawer(None)
        self.refresh()
        self.refresh_gpu()
        self.place()
        self.show()
        self.raise_()                                    # no activateWindow(): the game keeps the input focus
        self.select_key("replay")
        self.timer.start()
        if settings.load()["gpu_stats"]:
            self.gpu_timer.start()
        QTimer.singleShot(0, self.try_grab)
        try:
            os.makedirs(os.path.dirname(self.act.flag), exist_ok=True)
            with open(self.act.flag, "w") as f:
                f.write(str(os.getpid()))
        except OSError:
            pass

    def try_grab(self):
        """Take keyboard and pointer like a menu does. A game that holds them keeps them: then
        the panel is driven by the raw keys the helper forwards."""
        if not self.isVisible():
            return
        if lockwatch.is_session_locked():
            self.close_panel()
            return
        self.grabKeyboard()
        # The pointer is grabbed on the WINDOW, not with QWidget.grabMouse(): a widget grab sends
        # every mouse event to the panel itself and no tile ever saw a click (live bug 2026-11-19).
        # With the window grab X still sends all clicks here, and Qt routes each one to the tile
        # under the pointer (hover too); a click outside reaches event() below and closes the panel.
        win = self.windowHandle()
        self.mouse_grabbed = bool(win and win.setMouseGrabEnabled(True))
        self.grabbed = QWidget.keyboardGrabber() is self
        self.update_note()

    def close_panel(self):
        self.timer.stop()
        self.gpu_timer.stop()
        try:
            self.releaseKeyboard()
            self.releaseMouse()
            win = self.windowHandle()
            if win:
                win.setMouseGrabEnabled(False)
        except Exception:                                # noqa: BLE001
            pass
        self.grabbed = False
        self.mouse_grabbed = False
        self.set_drawer(None)
        self.hide()
        self.close_lock_watch()
        if getattr(self, "on_closed", None):
            self.on_closed()
        try:
            os.unlink(self.act.flag)
        except OSError:
            pass

    def closeEvent(self, ev):
        self.close_lock_watch()
        super().closeEvent(ev)

    # ---- state refresh
    def refresh(self):
        r = instance.ask(instance.socket_path(APP), "STATUS", timeout=0.5)
        try:
            self.st = json.loads(r) if r else {}
        except ValueError:
            self.st = {}
        st, s = self.st, settings.load()
        self._sync_hints(s)
        replay, rec = bool(st.get("replay")), bool(st.get("recording"))
        waiting = replay and st.get("waiting")
        secs = st.get("record", {}).get("seconds", 0)
        t = self.tiles
        from ..engine import length_text
        length = s["replay_seconds"]

        # Main tile 1: Instant Replay
        t["replay"].setChecked(replay)
        if not replay:
            t["replay"].setText("Instant Replay\nOff")
        elif waiting:
            t["replay"].setText("Instant Replay\nArmed")
        else:
            t["replay"].setText("Instant Replay\nOn \u00b7 %s" % _short_len(length))
        t["replay_toggle"].setChecked(replay)
        t["replay_toggle"].setText("Turn Off" if replay else "Turn On")
        for k, sec in SAVE.items():
            t[k].setEnabled(replay and bool(st.get("capturing")) and not self.readonly and (sec is None or sec <= length))
        t["sall"].setText("All (%s)" % length_text(length))

        # Main tile 2: Record
        t["record"].setText("Record\n%s" % mmss(secs) if rec else "Record\nOff")
        self._set_prop(t["record"], "rec", "true" if rec else "false")
        t["record_toggle"].setText("Stop Recording (%s)" % mmss(secs) if rec else "Start Recording")
        self._set_prop(t["record_toggle"], "rec", "true" if rec else "false")

        # Top badge
        if rec:
            self._set_badge("rec", "REC %s" % mmss(secs))
        elif waiting:
            self._set_badge("armed", "ARMED")
        elif replay:
            self._set_badge("on", "REPLAY")
        else:
            self._set_badge("off", "STANDBY")

        # Main tile 3 & 4: Live FPS Cap & V-Sync
        self.live_bench = stats.bench_settings()
        lim = self.live_bench["fps_limit"]
        auto_cap = self._auto_fps_cap()
        t["fps_cap"].setChecked(lim > 0)
        t["fps_cap"].setText("FPS Cap\n%d FPS" % lim if lim > 0 else "FPS Cap\nOff")
        t["fps_cap_0"].setChecked(lim == 0)
        t["fps_cap_auto"].setText("Auto (%d)" % auto_cap)
        t["fps_cap_auto"].setChecked(lim == auto_cap)
        t["fps_cap_60"].setChecked(lim == 60)
        t["fps_cap_120"].setChecked(lim == 120)
        t["fps_cap_141"].setChecked(lim == 141)
        self._sync_fps_spin(force=False)

        vs = self.live_bench["vsync"]
        t["vsync"].setChecked(vs != "game")
        t["vsync"].setText("V-Sync\n%s" % VSYNC_LABELS.get(vs, "Game"))
        self._set_prop(t["vsync"], "vsync", vs)

        # Main tile 5: HUD & Bench
        preset = s["hud_preset"]
        pname = PRESET_LABELS.get(preset, "Pro")
        bench_on = bool(self.act.bench_state() if hasattr(self.act, "bench_state") else False)
        t["hud"].setChecked(bench_on)
        t["hud"].setText("HUD && Bench\n%s%s" % (pname, " \u00b7 Bench" if bench_on else ""))
        for k, val in PRESET_TILES.items():
            t[k].setChecked(val == preset)
        t["toggle_hud"].setChecked(s.get("hud_start") == "shown")
        t["bench"].setChecked(bench_on)
        t["bench"].setText("Stop Benchmark" if bench_on else "Start Benchmark")

        # Right utility column: Clips + Mic / Shot / Settings
        has_clip = bool(self.act.last_clip()) if hasattr(self.act, "last_clip") else True
        t["clips"].setText("Clips\nLast clip" if has_clip else "Clips\nNo clips")
        t["open"].setEnabled(has_clip)

        muted = st.get("mic_muted", settings.mic_muted())
        mic_on = not muted and bool(s["mic"])
        t["mic"].setChecked(mic_on)
        self._set_prop(t["mic"], "mic", "on" if mic_on else "off")
        t["mic"].setToolTip("Microphone: %s (%s)" % ("On" if mic_on else "Off", s.get("key_mic") or "no key"))
        t["shot"].setToolTip("Screenshot (%s)" % (s.get("key_screenshot") or "no key"))
        self._refresh_icons()

        for k in READONLY_GATED:
            if k in SAVE:
                if self.readonly:
                    t[k].setEnabled(False)
            else:
                t[k].setEnabled(not self.readonly)

        # Compact status text
        parts = []
        if replay and st.get("waiting"):
            parts.append("Replay armed (starts in game)")
        elif replay:
            what = "front window" if st.get("backend") == "gsr" else "screen"
            if st.get("ring_seconds", 0) < 1:
                parts.append("Replay (%s): starting\u2026" % what)
            else:
                parts.append("Replay (%s): %s (%s)" % (what, mmss(st.get("ring_seconds", 0)),
                                                      fmt.size(st.get("ring_bytes", 0))))
        else:
            parts.append("Replay off")
        if rec:
            parts.append("Rec %s" % mmss(secs))
        if st.get("mic_open"):
            parts.append("mic active")
        if st.get("busy"):
            parts.append("Saving\u2026")
        elif st.get("last_saved"):
            parts.append("Clip: %s" % os.path.basename(st["last_saved"]))
        self.status.setText("  \u00b7  ".join(parts))
        self.update_note()

    def update_note(self):
        notes = []
        if self.readonly:
            notes.append(self.readonly)
        if self.st.get("last_error"):
            notes.append(self.st["last_error"])
        if self.isVisible() and not self.grabbed:
            notes.append("A program holds the keyboard: use the arrow keys, Enter and Esc.")
        text = "\n".join(notes)
        changed = (self.note.text() != text) or (self.note.isVisible() != bool(notes))
        self.note.setText(text)
        self.note.setVisible(bool(notes))
        if changed and self.isVisible():
            self.adjustSize()
            self.place()

    def refresh_gpu(self):
        if not settings.load()["gpu_stats"]:
            self.gpu_badge.setVisible(False)
            self.stats.setVisible(False)
            return
        self.gpu_badge.setVisible(True)
        g = self.act.gpu()
        if not g:
            from .. import gpuinfo
            self.stats.setText("no numbers" if gpuinfo.nvidia_present() else "\u2014")
            self.stats.setVisible(True)
            return
        self.stats.setText(_compact_gpu_text(g))
        self.stats.setVisible(True)

    # ---- acting
    def press(self, key):
        a = self.act
        w = self.tiles.get(key)
        if w is None or not w.isEnabled():
            return
        if key in READONLY_GATED and self.readonly:
            return
        if key in LEAVES:                                # back to the game (or to another window) first
            self.close_panel()

        if key in OPENER_TO_DRAWER:
            self.toggle_drawer(OPENER_TO_DRAWER[key])
            return
        if key == "settings":
            a.settings()
        elif key == "record_settings":
            a.settings("recording")
        elif key == "hud_customise":
            a.settings("perf")
        elif key == "results":
            a.benchmarks()
        elif key == "folder":
            a.open_folder()
        elif key == "open":
            a.open_last()
        elif self.readonly:
            return
        elif key == "shot":
            QTimer.singleShot(150, a.screenshot)         # the panel is gone from the picture
        elif key == "fps_cap":
            self._toggle_fps_cap()
        elif key == "fps_cap_0":
            self._apply_fps_cap(0)
        elif key == "fps_cap_auto":
            self._apply_fps_cap(self._auto_fps_cap())
        elif key == "fps_cap_60":
            self._apply_fps_cap(60)
        elif key == "fps_cap_120":
            self._apply_fps_cap(120)
        elif key == "fps_cap_141":
            self._apply_fps_cap(141)
        elif key in ("fps_cap_apply", "fps_cap_spin"):
            self._apply_fps_cap(self.fps_cap_spin.value())
        elif key == "vsync":
            self._cycle_vsync()
        elif key in PRESET_TILES:
            settings.apply_many({"hud_preset": PRESET_TILES[key]})
        elif key == "toggle_hud":
            if hasattr(a, "toggle_hud"):
                a.toggle_hud()
            else:
                cur_start = settings.load().get("hud_start", "hidden")
                settings.apply_many({"hud_start": "shown" if cur_start == "hidden" else "hidden"})
                if os.environ.get("DISPLAY"):
                    from .. import hotkeys
                    hotkeys.check_hud()
        elif key in SAVE:
            a.send("SAVE" + ("" if SAVE[key] is None else " %d" % SAVE[key]))
        elif key == "replay_toggle":
            a.send("REPLAY toggle")
        elif key == "record_toggle":
            a.send("RECORD toggle")
        elif key == "mic":
            a.send("MIC toggle")
        elif key == "bench":
            a.bench_toggle()
        if self.isVisible():
            self.refresh()

    def raw_key(self, name):
        """A navigation key from the helper (the game holds the keyboard)."""
        if not self.isVisible():
            return
        if name == "Escape":
            if self.open_drawer is not None:
                self.set_drawer(None)
                return
            self.act.close_panel()
            return
        rows = self._nav_rows()
        order = [k for row in rows for k in row]
        if self.focus_key not in order:
            self.select_key(order[0])
        if name in ("Left", "Right", "Tab"):
            idx = order.index(self.focus_key)
            self.select_key(order[(idx + (-1 if name == "Left" else 1)) % len(order)])
        elif name in ("Up", "Down"):
            r = next(i for i, row in enumerate(rows) if self.focus_key in row)
            col = rows[r].index(self.focus_key)
            step = -1 if name == "Up" else 1
            if r == 0 and step == 1:
                if self.focus_key == "clips" and self.open_drawer == "clips" and len(rows) > 2:
                    nr, col = 2, 0
                elif self.focus_key == "clips":
                    nr, col = 1, 0
                elif len(rows) > 2:
                    nr = 2
                else:
                    nr = 1
            elif r == 1 and step == 1:
                nr = 2 if len(rows) > 2 else 0
                if nr == 0:
                    col = len(rows[0]) - 1
            elif r == 1 and step == -1:
                nr, col = 0, len(rows[0]) - 1
            elif r == 2 and step == -1:
                nr = 0
                opener = DRAWER_OPENER.get(self.open_drawer)
                col = rows[0].index(opener) if opener in rows[0] else min(col, len(rows[0]) - 1)
            elif r == 0 and step == -1:
                nr = len(rows) - 1
                if nr == 1:
                    col = min(col, len(rows[1]) - 1)
            else:
                nr = (r + step) % len(rows)
            self.select_key(rows[nr][min(col, len(rows[nr]) - 1)])
        elif name in ("Return", "KP_Enter", "space"):
            self.press(self.focus())

    def keyPressEvent(self, ev):
        k = ev.key()
        if self.focus_key == "fps_cap_spin" and not self.readonly:
            txt = ev.text()
            if txt and txt.isdigit():
                cur = self.fps_cap_spin.value()
                nxt = int(txt) if cur == 0 else int(str(cur) + txt)
                self.fps_cap_spin.setValue(min(1000, nxt))
                ev.accept()
                return
            if k in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
                cur = self.fps_cap_spin.value()
                self.fps_cap_spin.setValue(cur // 10 if k == Qt.Key.Key_Backspace else 0)
                ev.accept()
                return
            if k in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
                self.fps_cap_spin.setValue(min(1000, self.fps_cap_spin.value() + 1))
                ev.accept()
                return
            if k == Qt.Key.Key_Minus:
                self.fps_cap_spin.setValue(max(0, self.fps_cap_spin.value() - 1))
                ev.accept()
                return
        names = {Qt.Key.Key_Escape: "Escape", Qt.Key.Key_Left: "Left", Qt.Key.Key_Right: "Right",
                 Qt.Key.Key_Up: "Up", Qt.Key.Key_Down: "Down", Qt.Key.Key_Return: "Return",
                 Qt.Key.Key_Enter: "Return", Qt.Key.Key_Space: "space", Qt.Key.Key_Tab: "Tab"}
        if k in names:
            self.raw_key(names[k])
            ev.accept()
            return
        super().keyPressEvent(ev)

    def eventFilter(self, obj, ev):
        spin = getattr(self, "fps_cap_spin", None)
        if spin is not None and ev.type() == QEvent.Type.MouseButtonPress:
            if obj is spin or obj is spin.lineEdit():
                self.select_key("fps_cap_spin")
        return super().eventFilter(obj, ev)

    def event(self, ev):
        if ev.type() == QEvent.Type.MouseButtonPress and self.mouse_grabbed:
            # a click outside the panel while it holds the pointer closes it (like a menu)
            p = ev.position().toPoint()
            if not self.rect().contains(p):
                self.act.close_panel()
                return True
        return super().event(ev)
