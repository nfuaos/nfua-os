"""The panel of one game: hero picture, Play, numbers, and three cards (Performance, Launch,
Proton and prefix). Every control writes the game's profile through the window (`changed`)."""
import os

from PyQt6.QtCore import QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                             QSizePolicy, QSpinBox, QVBoxLayout, QWidget)

from nfua_common import fmt

from .. import links, profiles
from . import look, widgets
from .look import C, qc

HUD_TEXT = {"off": "Off for this game", "minimal": "Minimal", "pro": "Pro", "detailed": "Detailed", "custom": "Custom"}
CPU_TEXT = {"auto": "Auto (by the CPU's layout)", "manual": "Manual (your CPU map)", "off": "No split"}


class Hero(QWidget):
    """The wide picture at the top of the panel with the game's logo or name over it."""

    def __init__(self, lk, loader, parent=None):
        super().__init__(parent)
        self.lk = lk
        self.loader = loader
        self.loader.loaded.connect(lambda *_: self.update())
        self.game = None
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(self.lk.px(440), self.lk.px(210))

    def minimumSizeHint(self):
        return QSize(self.lk.px(200), self.lk.px(210))

    def set_game(self, g):
        self.game = g
        self.update()

    def paintEvent(self, _e):
        lk = self.lk
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(0, 0, -1, -1)
        path = look.chamfer_path(r, lk.cut(18), "br")
        p.setClipPath(path)
        g = self.game or {}
        cov = g.get("covers") or {}
        src = cov.get("hero") or cov.get("header") or cov.get("portrait")
        img = self.loader.get(src, self.width(), self.height(), "crop") if src else None
        if img is not None and not img.isNull():
            p.drawImage(0, 0, img)
        else:
            p.fillRect(self.rect(), look.carbon_brush(lk.s))
        sh = QLinearGradient(0, 0, 0, self.height())
        sh.setColorAt(0.0, QColor(0, 0, 0, 10))
        sh.setColorAt(0.55, QColor(0, 0, 0, 60))
        sh.setColorAt(1.0, QColor(0, 0, 0, 200))
        p.fillRect(self.rect(), sh)
        logo = cov.get("logo")
        limg = self.loader.get(logo, int(self.width() * 0.6), lk.px(80), "fit") if logo else None
        x, b = lk.px(18), self.height() - lk.px(16)
        if limg is not None and not limg.isNull():
            p.drawImage(x, b - limg.height(), limg)
        elif g:
            p.setFont(lk.heading(22, 1.5))
            p.setPen(QColor("#ffffff"))
            fm = p.fontMetrics()
            text = fm.elidedText(g.get("name", "").upper(), Qt.TextElideMode.ElideRight, self.width() - 2 * x)
            p.drawText(QRect(x, b - fm.height(), self.width() - 2 * x, fm.height()), Qt.AlignmentFlag.AlignLeft, text)
        p.setClipping(False)
        p.setPen(QPen(qc("gold_line"), max(1, lk.px(2))))
        p.drawLine(0, self.height() - max(1, lk.px(1)), int(r.right() - lk.cut(18)), self.height() - max(1, lk.px(1)))
        p.end()


class Stat(QWidget):
    def __init__(self, lk, label, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(lk.px(2))
        self.label = QLabel(label.upper())
        self.label.setObjectName("statLabel")
        self.label.setFont(lk.heading(9, 1.2))
        self.value = QLabel("-")
        self.value.setObjectName("statValue")
        self.value.setFont(lk.font(15, bold=True))
        lay.addWidget(self.label)
        lay.addWidget(self.value)


def _in_games_folder(g):
    from ..setup import uninstall
    try:
        uninstall.plan(g)
        return True
    except uninstall.Refused:
        return False


def section_title(lk, slot, text):
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(lk.px(8))
    ic = QLabel()
    pm = widgets.slot_pixmap(slot, 18, C["gold"], lk.s)
    if pm is not None and not pm.isNull():
        ic.setPixmap(pm)
    t = QLabel(text.upper())
    t.setFont(lk.heading(12, 2))
    h.addWidget(ic)
    h.addWidget(t)
    h.addStretch(1)
    w._icon = ic
    w._slot = slot
    return w


class GamePanel(QWidget):
    changed = pyqtSignal(str, dict)          # game id, {field: value}
    play = pyqtSignal(str)
    tool = pyqtSignal(str, str)              # game id, tool
    copy = pyqtSignal(str)                   # text
    cover = pyqtSignal(str)                  # game id (choose a picture)
    steam_option = pyqtSignal(str, bool)     # game id, write the launch option into Steam
    steam_action = pyqtSignal(str, str)      # game id, "install" / "uninstall" (Steam's dialogs)
    steam_apply_now = pyqtSignal()            # "Close Steam and apply": the pending Steam setup now

    def __init__(self, lk, loader, parent=None):
        super().__init__(parent)
        self.lk = lk
        self.game = None
        self.prof = dict(profiles.DEFAULTS)
        self.snap = {}
        self.all_steam_options = False       # the window's automatic Steam setup
        self.steam_records = {}              # steamopts.records(): what the Game Library wrote
        self.steam_running = False
        self.pending_steam = set()           # app ids whose Steam launch option is wanted but not written yet
        self._filling = False
        px = lk.px
        self.setObjectName("panelInner")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(18), px(18), px(18), px(18))
        lay.setSpacing(px(14))
        self.hero = Hero(lk, loader)
        lay.addWidget(self.hero)
        # Play row
        row = QHBoxLayout()
        row.setSpacing(px(10))
        self.play_btn = PlayButtonRow = widgets.PlayButton(lk)
        self.play_btn.clicked.connect(lambda: self.game and self.play.emit(self.game["id"]))
        row.addWidget(PlayButtonRow, 1)
        self.fav = QPushButton("&Favourite")
        self.fav.setCheckable(True)
        self.fav.toggled.connect(lambda on: self._emit({"favourite": on}))
        row.addWidget(self.fav)
        lay.addLayout(row)
        self.play_note = QLabel("")
        self.play_note.setObjectName("note")
        self.play_note.setWordWrap(True)
        self.play_note.hide()
        lay.addWidget(self.play_note)
        self.pending_box = QWidget()
        pb = QHBoxLayout(self.pending_box)
        pb.setContentsMargins(0, 0, 0, 0)
        pb.setSpacing(px(10))
        self.pending_lbl = QLabel("The performance overlay and per-game settings apply after Steam is closed once.")
        self.pending_lbl.setObjectName("note")
        self.pending_lbl.setWordWrap(True)
        pb.addWidget(self.pending_lbl, 1)
        self.pending_btn = QPushButton("Close Steam and &apply")
        self.pending_btn.setToolTip("Steam closes with its own shutdown (never while a Steam game runs), the setting is "
                                    "written, and Steam opens again")
        self.pending_btn.clicked.connect(self.steam_apply_now.emit)
        pb.addWidget(self.pending_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.pending_box.hide()
        lay.addWidget(self.pending_box)
        # numbers
        stats = QHBoxLayout()
        stats.setSpacing(px(18))
        self.st_time = Stat(lk, "Play time")
        self.st_last = Stat(lk, "Last played")
        self.st_2wk = Stat(lk, "Two weeks")
        self.st_size = Stat(lk, "Size")
        for s in (self.st_time, self.st_last, self.st_2wk, self.st_size):
            stats.addWidget(s)
        stats.addStretch(1)
        lay.addLayout(stats)
        # Performance
        self.perf = widgets.Card(lk)
        g = QGridLayout(self.perf)
        g.setContentsMargins(px(16), px(14), px(16), px(16))
        g.setHorizontalSpacing(px(12))
        g.setVerticalSpacing(px(10))
        self.perf_title = section_title(lk, "games.section.performance", "Performance")
        g.addWidget(self.perf_title, 0, 0, 1, 2)
        self.gm = widgets.Segmented(lk, [("default", "Leave"), ("on", "On"), ("off", "Off")])
        self.gm.changed.connect(lambda v: self._emit({"game_mode": v}))
        self.gm_lbl = self._label("&Game Mode", self.gm)
        g.addWidget(self.gm_lbl, 1, 0)
        g.addWidget(self.gm, 1, 1)
        self.cpu = QComboBox()
        self.cpu.currentIndexChanged.connect(lambda _i: self._emit({"cpu_mode": self.cpu.currentData()}))
        g.addWidget(self._label("&CPUs for the game", self.cpu), 2, 0)
        g.addWidget(self.cpu, 2, 1)
        self.cap = QSpinBox()
        self.cap.setRange(0, profiles.FPS_MAX)
        self.cap.setSingleStep(1)
        self.cap.setSpecialValueText("No cap")
        self.cap.setSuffix(" FPS")
        self.cap.setAccelerated(True)
        self.cap.editingFinished.connect(lambda: self._emit({"fps_cap": self.cap.value() if self.cap.value() >= 10 else 0}))
        g.addWidget(self._label("Frame ca&p", self.cap), 3, 0)
        g.addWidget(self.cap, 3, 1)
        self.hud = QComboBox()
        self.hud.currentIndexChanged.connect(lambda _i: self._emit({"hud": self.hud.currentData()}))
        g.addWidget(self._label("Performance &overlay", self.hud), 4, 0)
        g.addWidget(self.hud, 4, 1)
        self.preset = QComboBox()
        self.preset.currentIndexChanged.connect(lambda _i: self._emit({"preset": self.preset.currentData() or ""}))
        g.addWidget(self._label("Pr&eset at start", self.preset), 5, 0)
        g.addWidget(self.preset, 5, 1)
        self.restore = QCheckBox("Put everything back when the game &quits")
        self.restore.toggled.connect(lambda on: self._emit({"restore_after": on}))
        g.addWidget(self.restore, 6, 0, 1, 2)
        self.perf_note = QLabel("")
        self.perf_note.setObjectName("note")
        self.perf_note.setWordWrap(True)
        g.addWidget(self.perf_note, 7, 0, 1, 2)
        g.setColumnStretch(1, 1)
        lay.addWidget(self.perf)
        # Launch
        self.launch = widgets.Card(lk)
        g2 = QGridLayout(self.launch)
        g2.setContentsMargins(px(16), px(14), px(16), px(16))
        g2.setHorizontalSpacing(px(12))
        g2.setVerticalSpacing(px(8))
        self.launch_title = section_title(lk, "games.section.launch", "Launch")
        g2.addWidget(self.launch_title, 0, 0, 1, 3)
        self.src_lbl = QLabel("Starts with")
        self.src_val = QLabel("")
        self.src_val.setWordWrap(True)
        g2.addWidget(self.src_lbl, 1, 0)
        g2.addWidget(self.src_val, 1, 1, 1, 2)
        self.auto_lo = QCheckBox("&Use Game Library settings for this game")
        self.auto_lo.setToolTip("In Steam: the overlay (Alt+R), Game Mode and this game's settings reach it. "
                                "Off puts the game's own Steam settings back exactly.")
        self.auto_lo.toggled.connect(lambda on: (not self._filling and self.game
                                                 and self.steam_option.emit(self.game["id"], on)))
        g2.addWidget(self.auto_lo, 2, 0, 1, 3)
        self.steam_state = QLabel("")
        self.steam_state.setObjectName("dim")
        self.steam_state.setWordWrap(True)
        g2.addWidget(self.steam_state, 3, 0, 1, 3)
        # everything with raw text lives under Advanced (closed by default)
        from PyQt6.QtWidgets import QToolButton
        self.adv_btn = QToolButton()
        self.adv_btn.setCheckable(True)
        self.adv_btn.setText("\u25b8 Ad&vanced")
        self.adv_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.adv_btn.toggled.connect(self._advanced)
        g2.addWidget(self.adv_btn, 4, 0, 1, 3, Qt.AlignmentFlag.AlignLeft)
        self.adv = QWidget()
        ga = QGridLayout(self.adv)
        ga.setContentsMargins(0, 0, 0, 0)
        ga.setHorizontalSpacing(px(12))
        ga.setVerticalSpacing(px(8))
        self.path_lbl = QLabel("Program")
        self.path_val = QLabel("")
        self.path_val.setObjectName("path")
        self.path_val.setWordWrap(True)
        self.path_val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ga.addWidget(self.path_lbl, 0, 0)
        ga.addWidget(self.path_val, 0, 1, 1, 2)
        self.lo_lbl = QLabel("Steam launch options")
        self.lo_val = QLineEdit()
        self.lo_val.setObjectName("readonly")
        self.lo_val.setReadOnly(True)
        ga.addWidget(self.lo_lbl, 1, 0)
        ga.addWidget(self.lo_val, 1, 1, 1, 2)
        self.wrap_lbl = QLabel("With the Game Library")
        self.wrap_val = QLineEdit()
        self.wrap_val.setObjectName("readonly")
        self.wrap_val.setReadOnly(True)
        self.wrap_copy = QPushButton("Cop&y")
        self.wrap_copy.clicked.connect(lambda: self.copy.emit(self.wrap_val.text()))
        ga.addWidget(self.wrap_lbl, 2, 0)
        ga.addWidget(self.wrap_val, 2, 1)
        ga.addWidget(self.wrap_copy, 2, 2)
        self.wrap_note = QLabel("")
        self.wrap_note.setObjectName("dim")
        self.wrap_note.setWordWrap(True)
        ga.addWidget(self.wrap_note, 3, 0, 1, 3)
        self.env = QLineEdit()
        self.env.setPlaceholderText("NAME=value NAME2=value")
        self.env.editingFinished.connect(self._env_done)
        self.env_lbl = self._label("E&xtra environment", self.env)
        ga.addWidget(self.env_lbl, 4, 0)
        ga.addWidget(self.env, 4, 1, 1, 2)
        ga.setColumnStretch(1, 1)
        self.adv.hide()
        g2.addWidget(self.adv, 5, 0, 1, 3)
        g2.setColumnStretch(1, 1)
        lay.addWidget(self.launch)
        # Proton and prefix
        self.pfx = widgets.Card(lk)
        g3 = QGridLayout(self.pfx)
        g3.setContentsMargins(px(16), px(14), px(16), px(16))
        g3.setHorizontalSpacing(px(12))
        g3.setVerticalSpacing(px(8))
        self.pfx_title = section_title(lk, "games.section.prefix", "Proton and prefix")
        g3.addWidget(self.pfx_title, 0, 0, 1, 2)
        self.tool_val = QLabel("")
        self.tool_val.setWordWrap(True)
        g3.addWidget(QLabel("Proton"), 1, 0)
        g3.addWidget(self.tool_val, 1, 1)
        self.pfx_val = QLabel("")
        self.pfx_val.setObjectName("path")
        self.pfx_val.setWordWrap(True)
        self.pfx_val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        g3.addWidget(QLabel("Prefix"), 2, 0)
        g3.addWidget(self.pfx_val, 2, 1)
        self.fix_lbl = QLabel("Fixes")
        self.fix_val = QLabel("")
        self.fix_val.setObjectName("dim")
        self.fix_val.setWordWrap(True)
        g3.addWidget(self.fix_lbl, 3, 0)
        g3.addWidget(self.fix_val, 3, 1)
        self.wow_box = QCheckBox("Run in &64-bit mode (so the overlay works)")
        self.wow_box.setToolTip("This 32-bit game runs inside Proton's 64-bit mode, where the performance overlay "
                                "can load. Turn it off if the game misbehaves.")
        self.wow_box.toggled.connect(lambda on: self._emit({"wow64": "on" if on else "off"}))
        g3.addWidget(self.wow_box, 5, 0, 1, 2)
        self.wow_note = QLabel("")
        self.wow_note.setObjectName("dim")
        self.wow_note.setWordWrap(True)
        g3.addWidget(self.wow_note, 6, 0, 1, 2)
        btns = QHBoxLayout()
        btns.setSpacing(px(8))
        self.tool_btns = {}
        for key, text, slot in (("folder", "Game fol&der", "games.folder"), ("prefix", "Open pre&fix", "games.folder"),
                                ("winecfg", "&Wine settings", "games.winecfg"), ("logs", "&Logs", "games.logs")):
            b = QPushButton(text)
            b._slot = slot
            b.clicked.connect(lambda _c=False, k=key: self.game and self.tool.emit(self.game["id"], k))
            self.tool_btns[key] = b
            btns.addWidget(b)
        btns.addStretch(1)
        g3.addLayout(btns, 4, 0, 1, 2)
        g3.setColumnStretch(1, 1)
        lay.addWidget(self.pfx)
        # bottom row
        bottom = QHBoxLayout()
        self.cover_btn = QPushButton("C&hoose cover...")
        self.cover_btn.clicked.connect(lambda: self.game and self.cover.emit(self.game["id"]))
        self.hide_btn = QPushButton("&Hide from the library")
        self.hide_btn.setCheckable(True)
        self.hide_btn.toggled.connect(lambda on: self._emit({"hidden": on}))
        self.uninstall_btn = QPushButton("U&ninstall...")
        self.uninstall_btn.setToolTip("Opens Steam's own uninstall dialog")
        self.uninstall_btn.clicked.connect(lambda: self.game and self.steam_action.emit(self.game["id"], "uninstall"))
        bottom.addWidget(self.cover_btn)
        bottom.addWidget(self.hide_btn)
        bottom.addWidget(self.uninstall_btn)
        bottom.addStretch(1)
        lay.addLayout(bottom)
        lay.addStretch(1)
        self.restyle_icons()

    def _label(self, text, buddy):
        lb = QLabel(text)
        lb.setBuddy(buddy)
        return lb

    def restyle_icons(self):
        for w in (self.perf_title, self.launch_title, self.pfx_title):
            pm = widgets.slot_pixmap(w._slot, 18, C["gold"], self.lk.s)
            if pm is not None and not pm.isNull():
                w._icon.setPixmap(pm)
        for b in self.tool_btns.values():
            pm = widgets.slot_pixmap(b._slot, 16, C["text"], self.lk.s)
            if pm is not None and not pm.isNull():
                from PyQt6.QtGui import QIcon
                b.setIcon(QIcon(pm))
                b.setIconSize(pm.size())
        pm = widgets.slot_pixmap("games.copy", 16, C["text"], self.lk.s)
        if pm is not None and not pm.isNull():
            from PyQt6.QtGui import QIcon
            self.wrap_copy.setIcon(QIcon(pm))
            self.wrap_copy.setIconSize(pm.size())

    def _advanced(self, on):
        self.adv.setVisible(on)
        self.adv_btn.setText(("\u25be" if on else "\u25b8") + " Ad&vanced")

    def _emit(self, change):
        if self._filling or not self.game:
            return
        self.changed.emit(self.game["id"], change)

    def _env_done(self):
        t = self.env.text().strip()
        try:
            profiles.parse_env(t)
        except ValueError as e:
            self.perf_note.setText(str(e))
            return
        if t != self.prof.get("env", ""):
            self._emit({"env": t})

    # --- filling
    def set_game(self, g, prof, snap, plan=None):
        self._filling = True
        try:
            self._fill(g, prof, snap or {}, plan)
        finally:
            self._filling = False

    def _fill(self, g, prof, snap, plan):
        self.game, self.prof, self.snap = g, dict(prof), snap
        self.hero.set_game(g)
        if g is None:
            self.setEnabled(False)
            return
        self.setEnabled(True)
        pending_apply = g.get("source") == "steam" and bool(g.get("appid")) and g.get("appid") in self.pending_steam
        if g.get("running"):
            self.play_btn.set_mode("running", "RUNNING")
            self.play_btn.setToolTip("")
        elif g.get("installing"):
            pr = g.get("progress")
            self.play_btn.set_mode("off", "INSTALLING" + (" %d %%" % int(pr * 100) if pr is not None else ""))
            self.play_btn.setToolTip("")
        elif g.get("installed") is False and g.get("source") == "steam":
            self.play_btn.set_mode("install", "INSTALL")
            self.play_btn.setToolTip("")
        elif g.get("needs_setup"):
            self.play_btn.set_mode("setup", "SET UP")
            self.play_btn.setToolTip("")
        elif not g.get("available", True):
            self.play_btn.set_mode("off", "NOT AVAILABLE")
            self.play_btn.setToolTip("")
        elif pending_apply:
            self.play_btn.set_mode("play", "APPLY & PLAY")
            self.play_btn.setToolTip("Cleanly applies pending Steam settings (overlay, Game Mode, launch options) "
                                     "before launching the game.")
        else:
            self.play_btn.set_mode("play", "PLAY")
            self.play_btn.setToolTip("")
        local_removable = g.get("source") == "local" and _in_games_folder(g)
        self.uninstall_btn.setVisible((g.get("source") == "steam" and bool(g.get("installed")) and
                                       g.get("available", True)) or local_removable)
        self.uninstall_btn.setToolTip("Moves the game's folder and shortcuts to the trash" if local_removable
                                      else "Opens Steam's own uninstall dialog")
        self.fav.setChecked(bool(prof.get("favourite")))
        self.hide_btn.setChecked(bool(prof.get("hidden")))
        notes = (plan or {}).get("notes") or []
        if g.get("appid") and g.get("appid") in self.pending_steam:
            # switched on already, only not written yet: the notice below says when (no "switch on" here)
            notes = [n for n in notes if "Use Game Library settings for this game" not in n]
        self.play_note.setText("\n".join(notes))
        self.play_note.setVisible(bool(notes))
        # numbers
        pt = g.get("playtime") or 0
        self.st_time.value.setText(("%s h %d min" % (fmt.num(pt // 60, 0), pt % 60)) if pt >= 60 else ("%d min" % pt if pt else "-"))
        self.st_last.value.setText(fmt.date(g["last_played"]) if g.get("last_played") else "Never")
        p2 = g.get("playtime_2wks") or 0
        self.st_2wk.value.setText(("%s h" % fmt.num(p2 / 60.0, 1)) if p2 >= 60 else ("%d min" % p2 if p2 else "-"))
        self.st_2wk.setVisible(g["source"] == "steam")
        self.st_size.value.setText(fmt.size(g["size"]) if g.get("size") else "-")
        # performance
        av = snap.get("available") or {}
        has_gm = bool(av.get(links.GAMEMODE))
        self.gm.set_value(prof["game_mode"])
        self.gm.setEnabled(has_gm)
        self.gm_lbl.setEnabled(has_gm)
        now_cpu = snap.get("cpu_mode")
        self.cpu.clear()
        self.cpu.addItem("Leave as it is" + (" (now: %s)" % now_cpu if now_cpu else ""), "default")
        for k, t in CPU_TEXT.items():
            self.cpu.addItem(t, k)
        self.cpu.setCurrentIndex(max(0, self.cpu.findData(prof["cpu_mode"])))
        self.cpu.setEnabled(has_gm)
        self.cap.setValue(int(prof["fps_cap"] or 0))
        now_hud = snap.get("hud")
        self.hud.clear()
        self.hud.addItem("Leave as it is" + (" (now: %s)" % now_hud if now_hud else ""), "default")
        for k, t in HUD_TEXT.items():
            self.hud.addItem(t, k)
        self.hud.setCurrentIndex(max(0, self.hud.findData(prof["hud"])))
        self.preset.clear()
        self.preset.addItem("None", "")
        pres = snap.get("presets") or []
        for p in pres:
            if not p["id"]:
                continue
            self.preset.addItem(p["name"], p["id"])
        if prof["preset"] and self.preset.findData(prof["preset"]) < 0:
            self.preset.addItem("%s (not found)" % prof["preset"], prof["preset"])
        self.preset.setCurrentIndex(max(0, self.preset.findData(prof["preset"])))
        self.preset.setEnabled(bool(av.get(links.PRESETS)))
        self.restore.setChecked(bool(prof["restore_after"]))
        missing = [links.NAMES[a] for a in links.NAMES if not av.get(a)]
        pn = []
        if missing:
            pn.append("Not installed: %s." % ", ".join(missing))
        if av.get(links.OVERLAY) and not now_hud:
            pn.append("This overlay version has no Performance overlay setting yet: only Off works.")
        self.perf_note.setText(" ".join(pn))
        self.perf_note.setVisible(bool(pn))
        # launch
        is_steam = g["source"] in ("steam", "shortcut")
        if is_steam:
            self.src_val.setText("Steam")
            self.path_val.setText(" ".join(g["launch"][1:]) or "steam")
        else:
            prog = g.get("launcher") or g.get("exe") or (g.get("launch") or [""])[0]
            self.src_val.setText(os.path.basename(prog) if prog else "Not set up yet")
            self.path_val.setText(prog or g.get("desktop") or "")
        self.lo_lbl.setVisible(is_steam)
        self.lo_val.setVisible(is_steam)
        self.lo_val.setText(g.get("launch_options") or "")
        self.lo_val.setPlaceholderText("none")
        lo = (plan or {}).get("launch_option")
        self.wrap_lbl.setVisible(bool(lo))
        self.wrap_val.setVisible(bool(lo))
        self.wrap_copy.setVisible(bool(lo))
        self.wrap_val.setText(lo or "")
        from ..launch import has_wrapper
        self.wrap_note.setText("Steam starts its games itself: this line in a game's Steam launch options lets the "
                               "Game Library's settings reach it. The switch above writes it for you (Steam closed "
                               "for a moment); you can also paste it yourself." if lo else "")
        self.wrap_note.setVisible(bool(lo))
        so = prof.get("steam_option", "default")
        on = so == "on" or (so == "default" and (self.all_steam_options or has_wrapper(g)))
        self.auto_lo.setVisible(g["source"] == "steam")
        self.auto_lo.setChecked(on)
        self.steam_state.setVisible(g["source"] == "steam")
        self.pending_box.setVisible(g["source"] == "steam" and g.get("appid") in self.pending_steam
                                    and self.steam_running)
        if g["source"] == "steam":
            kept = any(r.get("old") and k.endswith(":" + g["appid"]) for k, r in self.steam_records.items())
            if has_wrapper(g):
                text = "Steam: set up \u2713" + (" \u00b7 your own options kept" if kept else "")
            elif on and self.steam_running:
                text = "Steam: set up as soon as Steam closes"
            elif on:
                text = "Steam: being set up"
            else:
                text = "Steam: not set up" + (" \u00b7 its own options are used" if g.get("launch_options") else "")
            self.steam_state.setText(text)
        self.env.setText(prof.get("env") or "")
        # proton and prefix
        tool = g.get("tool") or ("Native (Linux)" if g.get("tool_why") == "native" else "Not known yet")
        why = g.get("tool_why") or ""
        extra = ""
        if g.get("tool_last") and g["tool_last"] not in (g.get("tool") or "", g.get("tool_internal") or ""):
            extra = "\nLast run with %s" % g["tool_last"]
        self.tool_val.setText(tool + (" · %s" % why if why and why != "native" else "") + extra)
        self.pfx_val.setText(g.get("prefix") or "None")
        fixes = g.get("fixes") or []
        self.fix_val.setText(", ".join(fixes) + (" · runs in a sandbox (bwrap)" if g.get("sandboxed") else "")
                             if fixes or g.get("sandboxed") else "")
        self.fix_lbl.setVisible(bool(fixes) or bool(g.get("sandboxed")))
        self.fix_val.setVisible(bool(fixes) or bool(g.get("sandboxed")))
        is32 = g.get("arch") == "32-bit"
        wow = (plan or {}).get("wow64") or {}
        own = wow.get("why") in ("your own setting is used", "the game's own launcher decides it")
        self.wow_box.setVisible(is32 and not own)
        self.wow_note.setVisible(is32)
        if is32:
            self.wow_box.setChecked(bool(wow.get("set")) or prof.get("wow64") == "on")
            if wow.get("set"):
                self.wow_note.setText("32-bit game: runs in 64-bit mode so the overlay works.")
            else:
                self.wow_note.setText("32-bit game: %s." % (wow.get("why") or "runs as it is")
                                      if wow.get("why") else "32-bit game.")
        self.tool_btns["folder"].setEnabled(bool(g.get("folder")) and g.get("available", True))
        self.tool_btns["prefix"].setEnabled(bool(g.get("prefix")))
        self.tool_btns["winecfg"].setEnabled(bool(g.get("prefix")) and bool(g.get("compat")))
