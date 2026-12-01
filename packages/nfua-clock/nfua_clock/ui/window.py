"""The Clock window: Timer, Stopwatch, Focus and Alarm tabs over the holder (`service.Holder`).

Every button goes through `holder.try_do(op)`, the path the command socket uses too. The window
repaints only while it is visible and something runs (5 per second; 25 per second for a running
stopwatch on its own tab); nothing ticks while it is hidden.
"""
import datetime as _dt
import os

from PyQt6.QtCore import QRectF, QSize, Qt, QTime, QTimer
from PyQt6.QtGui import QAction, QColor, QIcon, QKeySequence, QPainter, QPen, QShortcut
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFrame, QGridLayout, QGroupBox,
                             QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPushButton,
                             QScrollArea, QSizePolicy, QSpinBox, QTabWidget, QTimeEdit, QToolButton,
                             QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from nfua_common import assets, config, fmt, theme
from nfua_common.qt import about, accesskeys, crisp, widgets
from nfua_common.qt import assets as qassets
from nfua_common.qt import mode as qmode

from .. import APP, DISPLAY_NAME, TAB_TITLES, TABS, VERSION, durations, engine, outputs, store
from . import look

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
MANIFEST = os.path.join(HERE, "assets", "slots.json")
THEMES = (("follow", "&Follow the apps setting"), ("light", "&Light"), ("dark", "&Dark"))
REPEATS = (("once", "Once"), ("daily", "Every day"), ("weekdays", "Weekdays"), ("weekends", "Weekends"))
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


def app_icon():
    ic = QIcon()
    for s in (16, 24, 32, 48):
        pm = slot_pixmap("clock.app", s, look.C.get("accent"))
        if pm is not None and not pm.isNull():
            ic.addPixmap(pm)
    return ic


def slot_icon(slot, size):
    pm = slot_pixmap(slot, size)
    return QIcon(pm) if pm is not None and not pm.isNull() else QIcon()


class Ring(QWidget):
    """A progress ring with the time left in the middle (and a second line under it)."""

    def __init__(self, lk, diameter, text_px, parent=None):
        super().__init__(parent)
        self.lk = lk
        self.d = lk.px(diameter)
        self.text_px = text_px
        self.frac, self.text, self.sub, self.role = 0.0, "", "", "accent"
        self.setFixedSize(self.d, self.d)

    def set(self, frac, text, sub="", role="accent"):
        frac = max(0.0, min(1.0, frac))
        if (frac, text, sub, role) != (self.frac, self.text, self.sub, self.role):
            self.frac, self.text, self.sub, self.role = frac, text, sub, role
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        w = max(2, self.lk.px(6 if self.d > self.lk.px(120) else 4))
        r = QRectF(w / 2 + 1, w / 2 + 1, self.d - w - 2, self.d - w - 2)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(look.C["ring_track"]), w)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.setPen(pen)
        p.drawEllipse(r)
        if self.frac > 0:
            pen.setColor(QColor(look.C[self.role]))
            p.setPen(pen)
            p.drawArc(r, 90 * 16, -int(round(self.frac * 360 * 16)))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        f = self.lk.font(self.text_px)
        th = int(round(crisp.line_height(f, self))) if self.sub else 0
        box = self.rect().adjusted(0, -th // 2 if self.sub else 0, 0, -th // 2 if self.sub else 0)
        crisp.draw_text(p, box, Qt.AlignmentFlag.AlignCenter, self.text, QColor(look.C["big_text"]), f)
        if self.sub:
            sf = self.lk.font(11)
            sb = self.rect().adjusted(0, th, 0, th)
            crisp.draw_text(p, sb, Qt.AlignmentFlag.AlignCenter, self.sub, QColor(look.C["note_text"]), sf)
        p.end()


def _btn(text, slot, name=None, tip=None):
    b = QPushButton(text)
    b.clicked.connect(slot)
    if name:
        b.setObjectName(name)
    if tip:
        b.setToolTip(tip)
    return b


class TimerCard(QFrame):
    def __init__(self, win, tid):
        super().__init__()
        self.win, self.tid = win, tid
        lk = win.lk
        self.setObjectName("card")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(lk.px(10), lk.px(10), lk.px(10), lk.px(10))
        lay.setSpacing(lk.px(12))
        self.ring = Ring(lk, 96, 20)
        lay.addWidget(self.ring)
        col = QVBoxLayout()
        col.setSpacing(lk.px(4))
        top = QHBoxLayout()
        self.title = QLabel()
        self.title.setFont(lk.font(14, bold=True))
        top.addWidget(self.title, 1)
        self.close_b = QToolButton()
        self.close_b.setObjectName("mic")
        self.close_b.setIcon(slot_icon("clock.remove", lk.px(12)))
        self.close_b.setIconSize(QSize(lk.px(12), lk.px(12)))
        self.close_b.setToolTip("Remove this timer")
        self.close_b.clicked.connect(lambda: win.act({"op": "timer_action", "what": "remove", "ref": tid}))
        top.addWidget(self.close_b)
        col.addLayout(top)
        self.line = QLabel()
        self.line.setObjectName("note")
        col.addWidget(self.line)
        row = QHBoxLayout()
        row.setSpacing(lk.px(6))
        self.b_main = _btn("", self.main_clicked, "primary")
        self.b_plus = _btn("+1 min", lambda: win.act({"op": "timer_action", "what": "plus", "ref": tid, "seconds": 60}))
        self.b_reset = _btn("Reset", lambda: win.act({"op": "timer_action", "what": "reset", "ref": tid}))
        self.b_snooze = _btn("Snooze", lambda: win.act({"op": "timer_action", "what": "snooze", "ref": tid}))
        for b in (self.b_main, self.b_plus, self.b_snooze, self.b_reset):
            row.addWidget(b)
        row.addStretch(1)
        col.addLayout(row)
        lay.addLayout(col, 1)
        self.state = None
        self.ringing = False

    def main_clicked(self):
        if self.ringing:
            self.win.act({"op": "stop", "ref": self.tid})
            return
        what = {"running": "pause", "paused": "resume", "idle": "resume", "done": "restart"}[self.state]
        self.win.act({"op": "timer_action", "what": what, "ref": self.tid})

    def mousePressEvent(self, e):
        # one click anywhere on a ringing card stops it
        if self.ringing and e.button() == Qt.MouseButton.LeftButton:
            self.win.act({"op": "stop", "ref": self.tid})
            return
        super().mousePressEvent(e)

    def refresh(self, t, now, ringing):
        e = self.win.holder.eng
        left = e.left(t, now)
        self.state = t["state"]
        self.title.setText(t["label"])
        total = t["total"] or 1.0
        if t["state"] == "done":
            self.ring.set(1.0, "0:00", "", "ring_done")
            self.line.setText(("Ended at %s" % fmt.time(t["done_at"])) + (" (missed)" if t["missed"] else "")
                              + (" · ringing" if ringing else ""))
        else:
            role = "accent" if t["state"] == "running" else "ring_paused"
            self.ring.set(1.0 - left / total, durations.clock_text(left), "", role)
            if t["state"] == "running":
                self.line.setText("Ends at %s · %s" % (fmt.time(t["ends_at"], long=True), durations.human(t["total"])))
            elif t["state"] == "paused":
                self.line.setText("Paused · %s" % durations.human(t["total"]))
            else:
                self.line.setText("Ready · %s" % durations.human(t["total"]))
        self.ringing = ringing
        main = {"running": "Pause", "paused": "Resume", "idle": "Start", "done": "Restart"}[t["state"]]
        self.b_main.setText("Stop" if ringing else main)
        self.b_main.setToolTip("Stop the sound and the reminder (Esc, or click the card)" if ringing else "")
        self.b_main.setMinimumWidth(self.win.lk.px(120) if ringing else 0)
        f = self.b_main.font()
        f.setBold(ringing)
        self.b_main.setFont(f)
        self.b_snooze.setVisible(t["state"] == "done")
        self.b_snooze.setText("Snooze %d min" % store.settings()["snooze_minutes"])
        self.b_reset.setVisible(t["state"] in ("running", "paused", "done"))
        reset_what = "restart" if ringing else "reset"
        self.b_reset.setText("Restart" if ringing else "Reset")
        try:
            self.b_reset.clicked.disconnect()
        except TypeError:
            pass
        self.b_reset.clicked.connect(lambda _c=False, w=reset_what: self.win.act(
            {"op": "timer_action", "what": w, "ref": self.tid}))


class TimerTab(QWidget):
    name = "timer"

    def __init__(self, win):
        super().__init__()
        self.win = win
        lk = win.lk
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(lk.px(12), lk.px(12), lk.px(12), lk.px(12))
        lay.setSpacing(lk.px(8))
        self.presets_row = QHBoxLayout()
        self.presets_row.setSpacing(lk.px(6))
        lay.addLayout(self.presets_row)
        add = QHBoxLayout()
        add.setSpacing(lk.px(6))
        self.length = QLineEdit()
        self.length.setPlaceholderText("Length: 5m, 1:30, 90s")
        self.length.returnPressed.connect(self.start_new)
        self.label = QLineEdit()
        self.label.setPlaceholderText("Name (optional)")
        self.label.returnPressed.connect(self.start_new)
        self.start_b = _btn("&Start", self.start_new, "primary")
        self.save_b = _btn("Save as &preset", self.save_preset, tip="Add this length to the buttons above")
        add.addWidget(self.length, 2)
        add.addWidget(self.label, 3)
        add.addWidget(self.start_b)
        add.addWidget(self.save_b)
        lay.addLayout(add)
        self.msg = QLabel()
        self.msg.setObjectName("warn")
        self.msg.hide()
        lay.addWidget(self.msg)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("cards")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        inner.setObjectName("cardsInner")
        self.cards_lay = QVBoxLayout(inner)
        self.cards_lay.setContentsMargins(0, 0, 0, 0)
        self.cards_lay.setSpacing(lk.px(8))
        self.empty = QLabel("No timers yet. Pick a length above or type one.")
        self.empty.setObjectName("note")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cards_lay.addWidget(self.empty)
        self.cards_lay.addStretch(1)
        self.scroll.setWidget(inner)
        lay.addWidget(self.scroll, 1)
        self.cards = {}
        self.preset_buttons = []
        self.build_presets()

    def build_presets(self):
        for b in self.preset_buttons:
            b.setParent(None)
            b.deleteLater()
        self.preset_buttons = []
        while self.presets_row.count():
            it = self.presets_row.takeAt(0)
            if it.widget():
                it.widget().setParent(None)
        for secs in store.settings()["presets"]:
            b = QPushButton(durations.human(secs))
            b.setObjectName("preset")
            b.setProperty("seconds", secs)
            b.setToolTip("Start a %s timer (right-click: remove this preset)" % durations.human(secs))
            b.clicked.connect(lambda _c=False, s=secs: self.win.act({"op": "timer", "length": s,
                                                                      "label": self.label.text().strip() or None},
                                                                     then=self.label.clear))
            b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda _p, s=secs, bb=b: self.preset_menu(s, bb))
            self.presets_row.addWidget(b)
            self.preset_buttons.append(b)
        self.presets_row.addStretch(1)

    def preset_menu(self, secs, b):
        m = QMenu(self)
        a = m.addAction("&Remove preset")
        if m.exec(b.mapToGlobal(b.rect().bottomLeft())) is a:
            self.win.set_presets([s for s in store.settings()["presets"] if s != secs])

    def show_msg(self, text):
        self.msg.setText(text or "")
        self.msg.setVisible(bool(text))

    def start_new(self):
        text = self.length.text().strip()
        if not text:
            self.show_msg("Type a length first, e.g. 5m or 1:30.")
            return
        try:
            secs = durations.parse(text)
        except ValueError as ex:
            self.show_msg(str(ex))
            return
        if self.win.act({"op": "timer", "length": secs, "label": self.label.text().strip() or None}):
            self.length.clear()
            self.label.clear()
            self.show_msg("")

    def save_preset(self):
        try:
            secs = durations.parse(self.length.text().strip())
        except ValueError as ex:
            self.show_msg(str(ex))
            return
        cur = store.settings()["presets"]
        if secs not in cur:
            if len(cur) >= store.MAX_PRESETS:      # a 13th raised ValueError in the slot (crash)
                self.show_msg("At most %d presets: right-click one to remove it first." % store.MAX_PRESETS)
                return
            try:
                self.win.set_presets(cur + [secs])
            except ValueError as ex:
                self.show_msg(str(ex))
                return
        self.show_msg("")

    def refresh(self, now):
        e = self.win.holder.eng
        ringing = {t["id"] for t in e.ringing(now)}
        ids = [t["id"] for t in e.timers]
        for tid in list(self.cards):
            if tid not in ids:
                c = self.cards.pop(tid)
                c.setParent(None)
                c.deleteLater()
        for i, t in enumerate(e.timers):
            c = self.cards.get(t["id"])
            if c is None:
                c = self.cards[t["id"]] = TimerCard(self.win, t["id"])
                self.cards_lay.insertWidget(self.cards_lay.count() - 1, c)
            c.refresh(t, now, t["id"] in ringing)
        self.empty.setVisible(not e.timers)

    def running(self):
        return any(t["state"] == "running" for t in self.win.holder.eng.timers)


class StopwatchTab(QWidget):
    name = "stopwatch"

    def __init__(self, win):
        super().__init__()
        self.win = win
        lk = win.lk
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(lk.px(12), lk.px(16), lk.px(12), lk.px(12))
        lay.setSpacing(lk.px(10))
        self.big = QLabel("0:00.00")
        self.big.setObjectName("big")
        self.big.setFont(lk.font(48))
        self.big.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.big)
        row = QHBoxLayout()
        row.addStretch(1)
        self.b_go = _btn("&Start", self.go, "primary")
        self.b_lap = _btn("&Lap", self.lap)
        self.b_copy = QPushButton("&Copy laps")
        self.b_copy.setIcon(slot_icon("clock.copy", lk.px(16)))
        self.b_copy.setIconSize(QSize(lk.px(16), lk.px(16)))
        self.b_copy.clicked.connect(self.copy)
        for b in (self.b_go, self.b_lap, self.b_copy):
            b.setMinimumWidth(lk.px(96))
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.list = QTreeWidget()
        self.list.setHeaderLabels(["Lap", "Lap time", "Total"])
        self.list.setRootIsDecorated(False)
        self.list.setFont(lk.font(12))
        self.list.header().setStretchLastSection(True)
        self.list.setColumnWidth(0, lk.px(80))
        self.list.setColumnWidth(1, lk.px(160))
        lay.addWidget(self.list, 1)
        self.shown_laps = None

    def go(self):
        self.win.act({"op": "stopwatch", "what": "toggle"})

    def lap(self):
        e = self.win.holder.eng
        self.win.act({"op": "stopwatch", "what": "lap" if e.stopwatch["running"] else "reset"})

    def copy(self):
        QApplication.clipboard().setText(self.win.holder.eng.laps_text())

    def refresh(self, now):
        e = self.win.holder.eng
        sw = e.stopwatch
        self.big.setText(durations.stopwatch_text(e.sw_elapsed(now)))
        self.b_go.setText("&Stop" if sw["running"] else ("&Resume" if sw["base"] > 0 else "&Start"))
        self.b_lap.setText("&Lap" if sw["running"] or sw["base"] == 0 else "&Reset")
        self.b_lap.setEnabled(sw["running"] or sw["base"] > 0)
        self.b_copy.setEnabled(bool(sw["laps"]))
        key = (tuple(sw["laps"]), look.MODE["now"])
        if key == self.shown_laps:
            return
        self.shown_laps = key
        rows, best, worst = e.laps()
        self.list.clear()
        for n, lp, tot in reversed(rows):
            it = QTreeWidgetItem(["%d" % n, durations.stopwatch_text(lp), durations.stopwatch_text(tot)])
            if n == best:
                it.setForeground(1, QColor(look.C["best"]))
                it.setToolTip(1, "Fastest lap")
                it.setText(0, "%d  best" % n)
            elif n == worst:
                it.setForeground(1, QColor(look.C["worst"]))
                it.setToolTip(1, "Slowest lap")
                it.setText(0, "%d  worst" % n)
            self.list.addTopLevelItem(it)

    def running(self):
        return self.win.holder.eng.stopwatch["running"]


class FocusTab(QWidget):
    name = "focus"

    def __init__(self, win):
        super().__init__()
        self.win = win
        lk = win.lk
        self.setObjectName("page")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(lk.px(16), lk.px(16), lk.px(16), lk.px(16))
        lay.setSpacing(lk.px(20))
        left = QVBoxLayout()
        left.setSpacing(lk.px(10))
        self.ring = Ring(lk, 220, 40)
        left.addWidget(self.ring, 0, Qt.AlignmentFlag.AlignHCenter)
        self.phase = QLabel()
        self.phase.setFont(lk.font(14, bold=True))
        self.phase.setAlignment(Qt.AlignmentFlag.AlignCenter)
        left.addWidget(self.phase)
        row = QHBoxLayout()
        self.b_main = _btn("&Start focus", self.main_clicked, "primary")
        self.b_skip = _btn("S&kip", lambda: win.act({"op": "focus", "what": "skip"}))
        self.b_stop = _btn("Sto&p", lambda: win.act({"op": "focus", "what": "stop"}))
        for b in (self.b_main, self.b_skip, self.b_stop):
            row.addWidget(b)
        left.addLayout(row)
        self.today = QLabel()
        self.today.setObjectName("note")
        self.today.setAlignment(Qt.AlignmentFlag.AlignCenter)
        left.addWidget(self.today)
        left.addStretch(1)
        lay.addLayout(left, 3)
        box = QGroupBox("Lengths")
        g = QGridLayout(box)
        g.setVerticalSpacing(lk.px(6))
        self.spins = {}
        for r, (key, text, hi) in enumerate((("focus_minutes", "&Focus (minutes)", 180),
                                             ("short_break_minutes", "S&hort break (minutes)", 60),
                                             ("long_break_minutes", "L&ong break (minutes)", 120),
                                             ("rounds_before_long", "&Rounds before a long break", 12))):
            lab = QLabel(text)
            sp = QSpinBox()
            sp.setRange(1, hi)
            sp.setObjectName(key)
            lab.setBuddy(sp)
            sp.valueChanged.connect(lambda v, k=key: win.set_setting(k, v))
            g.addWidget(lab, r, 0)
            g.addWidget(sp, r, 1)
            self.spins[key] = sp
        self.auto = QCheckBox("Start the next phase &automatically")
        self.auto.toggled.connect(lambda v: win.set_setting("focus_auto_start", v))
        g.addWidget(self.auto, 4, 0, 1, 2)
        self.dnd = QCheckBox("Do &not disturb while focusing")
        self.dnd.setToolTip("Turns on focus assist of the Notification Center for each focus round")
        self.dnd.toggled.connect(lambda v: win.set_setting("focus_dnd", v))
        g.addWidget(self.dnd, 5, 0, 1, 2)
        self.dnd_note = QLabel()
        self.dnd_note.setObjectName("note")
        self.dnd_note.setWordWrap(True)
        g.addWidget(self.dnd_note, 6, 0, 1, 2)
        side = QVBoxLayout()
        side.addWidget(box)
        side.addStretch(1)
        lay.addLayout(side, 2)
        self.load_settings()

    def load_settings(self):
        s = store.settings()
        for k, sp in self.spins.items():
            sp.blockSignals(True)
            sp.setValue(int(s[k]))
            sp.blockSignals(False)
        for cb, k in ((self.auto, "focus_auto_start"), (self.dnd, "focus_dnd")):
            cb.blockSignals(True)
            cb.setChecked(bool(s[k]))
            cb.blockSignals(False)
        has = outputs.dnd_argv(1) is not None
        self.dnd.setEnabled(has or self.dnd.isChecked())
        self.dnd_note.setText("" if has else "The Notification Center is not installed.")
        self.dnd_note.setVisible(not has)

    def main_clicked(self):
        st = self.win.holder.eng.focus["state"]
        what = {"running": "pause", "paused": "resume", "waiting": "start", "idle": "start"}[st]
        self.win.act({"op": "focus", "what": what})

    def refresh(self, now):
        e = self.win.holder.eng
        fs = e.focus_status(now)
        st = fs["state"]
        if st == "idle":
            total = e.phase_length("focus")
            self.ring.set(0.0, durations.clock_text(total), "Ready")
            self.phase.setText("Focus · %d rounds, then a long break" % fs["rounds_before_long"])
        else:
            role = "break" if fs["phase"] in ("short", "long") else "accent"
            if st != "running":
                role = "ring_paused"
            frac = 1.0 - fs["left"] / (fs["total"] or 1.0)
            sub = {"running": "", "paused": "Paused", "waiting": "Next up"}[st]
            self.ring.set(frac, durations.clock_text(fs["left"]), sub, role)
            self.phase.setText("%s · round %d of %d" % (fs["phase_name"],
                                                          (fs["round"] - 1) % fs["rounds_before_long"] + 1,
                                                          fs["rounds_before_long"]))
        self.b_main.setText({"running": "&Pause", "paused": "&Resume", "idle": "&Start focus",
                             "waiting": "&Start %s" % fs["phase_name"].lower()}[st])
        self.b_skip.setEnabled(st != "idle")
        self.b_stop.setEnabled(st != "idle")
        n = fs["today"]
        self.today.setText("Today: %s focus round%s" % (fmt.num(n), "" if n == 1 else "s"))

    def running(self):
        return self.win.holder.eng.focus["state"] == "running"


class AlarmTab(QWidget):
    name = "alarm"

    def __init__(self, win):
        super().__init__()
        self.win = win
        lk = win.lk
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(lk.px(12), lk.px(12), lk.px(12), lk.px(12))
        lay.setSpacing(lk.px(8))
        add = QHBoxLayout()
        add.setSpacing(lk.px(6))
        self.time = QTimeEdit()
        self.time.setDisplayFormat("HH:mm")
        self.time.setTime(QTime(7, 0))
        self.label = QLineEdit()
        self.label.setPlaceholderText("Name (optional)")
        self.repeat = QComboBox()
        for key, text in REPEATS:
            self.repeat.addItem(text, key)
        add.addWidget(self.time)
        add.addWidget(self.label, 2)
        add.addWidget(self.repeat)
        add.addWidget(_btn("&Add alarm", self.add, "primary"))
        lay.addLayout(add)
        # a rung alarm: Stop / Snooze here too (the notification may be off, closed or missed)
        self.ring_box = QFrame()
        self.ring_box.setObjectName("card")
        self.ring_lay = QVBoxLayout(self.ring_box)
        self.ring_lay.setContentsMargins(lk.px(10), lk.px(8), lk.px(10), lk.px(8))
        self.ring_lay.setSpacing(lk.px(6))
        self.ring_box.hide()
        self.ring_rows = {}
        lay.addWidget(self.ring_box)
        self.list = QTreeWidget()
        self.list.setHeaderLabels(["On", "Time", "Name", "Repeat", "Next"])
        self.list.setRootIsDecorated(False)
        self.list.setColumnWidth(0, lk.px(50))
        self.list.setColumnWidth(1, lk.px(80))
        self.list.setColumnWidth(2, lk.px(200))
        self.list.setColumnWidth(3, lk.px(110))
        self.list.itemChanged.connect(self.item_changed)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.menu)
        lay.addWidget(self.list, 1)
        note = QLabel("Alarms ring while Clock runs in the background; it starts again at sign-in when "
                      "an alarm is on.")
        note.setObjectName("note")
        note.setWordWrap(True)
        lay.addWidget(note)
        self.shown = None

    def add(self):
        t = self.time.time()
        self.win.act({"op": "alarm", "time": "%02d:%02d" % (t.hour(), t.minute()),
                      "label": self.label.text().strip() or None, "days": self.repeat.currentData()},
                     then=self.label.clear)

    def item_changed(self, it, col):
        if col == 0 and it.data(0, Qt.ItemDataRole.UserRole):
            on = it.checkState(0) == Qt.CheckState.Checked
            self.win.act({"op": "alarm_action", "what": "on" if on else "off",
                          "ref": it.data(0, Qt.ItemDataRole.UserRole)})

    def menu(self, pos):
        it = self.list.itemAt(pos)
        if not it:
            return
        m = QMenu(self)
        a = m.addAction("&Remove alarm")
        if m.exec(self.list.viewport().mapToGlobal(pos)) is a:
            self.win.act({"op": "alarm_action", "what": "remove", "ref": it.data(0, Qt.ItemDataRole.UserRole)})

    @staticmethod
    def days_text(days):
        for key, text in REPEATS:
            if engine.DAY_SETS[key] == list(days):
                return text
        names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        return ", ".join(names[d] for d in days)

    def ring_row(self, a):
        """One rung alarm: its name, when it rang, a big Stop and Snooze N min."""
        lk = self.win.lk
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(lk.px(8))
        name = QLabel(a["label"])
        name.setFont(lk.font(14, bold=True))
        when = QLabel(("Rang at %s" % fmt.time(a["at"])) + (" (missed)" if a.get("missed") else ""))
        when.setObjectName("note")
        ref = a["id"]
        row.b_stop = _btn("Stop", lambda: self.win.act({"op": "alarm_action", "what": "stop", "ref": ref}),
                          "primary", tip="Stop the sound and the reminder (Esc)")
        row.b_stop.setMinimumWidth(lk.px(120))
        f = row.b_stop.font()
        f.setBold(True)
        row.b_stop.setFont(f)
        row.b_snooze = _btn("Snooze %d min" % store.settings()["snooze_minutes"],
                            lambda: self.win.act({"op": "alarm_action", "what": "snooze", "ref": ref}),
                            tip="Ring again in a few minutes (a timer)")
        h.addWidget(name)
        h.addWidget(when, 1)
        h.addWidget(row.b_stop)
        h.addWidget(row.b_snooze)
        return row

    def refresh_ringing(self, now):
        ring = self.win.holder.ringing_alarms(now)
        key = (tuple((a["id"], a["label"], a["at"]) for a in ring), store.settings()["snooze_minutes"])
        if key == getattr(self, "ring_shown", None):
            return
        self.ring_shown = key
        for w in self.ring_rows.values():
            w.setParent(None)
            w.deleteLater()
        self.ring_rows = {}
        for a in ring:
            self.ring_rows[a["id"]] = self.ring_row(a)
            self.ring_lay.addWidget(self.ring_rows[a["id"]])
        self.ring_box.setVisible(bool(ring))

    def refresh(self, now):
        e = self.win.holder.eng
        self.refresh_ringing(now)
        key = (repr(e.alarms), look.MODE["now"])
        if key == self.shown:
            return
        self.shown = key
        self.list.blockSignals(True)
        self.list.clear()
        for a in e.alarms:
            h, m = (int(x) for x in a["time"].split(":"))
            it = QTreeWidgetItem(["", fmt.time(_dt.datetime(2000, 1, 1, h, m)), a["label"],
                                  self.days_text(a["days"]), fmt.datetime(a["next"]) if a["next"] else "off"])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(0, Qt.CheckState.Checked if a["on"] else Qt.CheckState.Unchecked)
            it.setData(0, Qt.ItemDataRole.UserRole, a["id"])
            self.list.addTopLevelItem(it)
        self.list.blockSignals(False)

    def running(self):
        return False


TAB_CLASSES = (TimerTab, StopwatchTab, FocusTab, AlarmTab)


class ClockWindow(QMainWindow):
    def __init__(self, holder, lk, follow=None):
        super().__init__()
        self.holder, self.lk, self.follow = holder, lk, follow
        self.setWindowTitle(DISPLAY_NAME)
        self.setObjectName(APP)
        self.paint_watch = widgets.PaintWatch(self) if hasattr(widgets, "PaintWatch") else None
        mb = self.menuBar()
        m = mb.addMenu("&File")
        x = QAction("&Close window", self)
        x.triggered.connect(self.close)
        m.addAction(x)
        m = mb.addMenu("&View")
        tm = m.addMenu("&Theme")
        self.theme_actions = {}
        for key, text in THEMES:
            a = tm.addAction(text)
            a.setCheckable(True)
            a.triggered.connect(lambda _c=False, k=key: self.set_theme(k))
            self.theme_actions[key] = a
        m = mb.addMenu("&Help")
        a = m.addAction("&About %s" % DISPLAY_NAME)
        a.triggered.connect(self.about)
        central = QWidget()
        central.setObjectName("central")
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, lk.px(4), 0, 0)
        self.gate_label = QLabel(outputs.gate() or "")
        self.gate_label.setObjectName("warn")
        self.gate_label.setWordWrap(True)
        self.gate_label.setContentsMargins(lk.px(12), lk.px(4), lk.px(12), lk.px(4))
        self.gate_label.setVisible(bool(outputs.gate()))
        lay.addWidget(self.gate_label)
        self.tabs = QTabWidget()
        self.tabs.setIconSize(QSize(lk.px(20), lk.px(20)))
        self.pages = []
        for cls in TAB_CLASSES:
            p = cls(self)
            self.pages.append(p)
            self.tabs.addTab(p, slot_icon("clock.tab." + cls.name, lk.px(20)), TAB_TITLES[cls.name])
        self.mic = QToolButton()
        self.mic.setObjectName("mic")
        self.mic.setIcon(slot_icon("clock.voice", lk.px(20)))
        self.mic.setIconSize(QSize(lk.px(20), lk.px(20)))
        self.mic.clicked.connect(self.listen)
        self.tabs.setCornerWidget(self.mic, Qt.Corner.TopRightCorner)
        self.tabs.currentChanged.connect(lambda _i: self.refresh())
        lay.addWidget(self.tabs, 1)
        self.setCentralWidget(central)
        self.ticker = QTimer(self)
        self.ticker.timeout.connect(self.refresh)
        self.esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self.esc.setContext(Qt.ShortcutContext.WindowShortcut)
        self.esc.activated.connect(self.stop_ringing)
        holder.changed.connect(self.refresh)
        holder.show_requested.connect(self.show_tab)
        self.last_error = ""
        self._check_theme()
        self.update_mic()
        self.resize(lk.px(640), lk.px(560))
        self.refresh()

    # ---- actions ------------------------------------------------------------------------
    def act(self, op, then=None):
        ok, res = self.holder.try_do(op)
        if not ok:
            self.last_error = res
            self.pages[0].show_msg(res) if self.tabs.currentIndex() == 0 else \
                QMessageBox.warning(self, DISPLAY_NAME, res)
            return False
        self.last_error = ""
        if then:
            then()
        return True

    def stop_ringing(self):
        """Esc: stop everything that rings (nothing happens when nothing rings)."""
        h = self.holder
        if h.eng.ringing() or h.ringing_sound() or h.note_of or h.ringing_alarms():
            self.act({"op": "stop"})

    def set_setting(self, key, value):
        if outputs.gate():
            return
        v = store.KEYS[key].parse(value)
        config.merge_write(store.settings_path(), {key: v})
        self.apply_setting(key, v)

    def apply_setting(self, key, value):
        if key == "presets":
            self.pages[0].build_presets()
        elif key == "theme":
            self._check_theme()
            if self.follow:
                self.follow.set_pin(value)
        elif key in store.KEYS and key not in ("theme",):
            self.pages[2].load_settings()
        self.holder.after_change()

    def set_presets(self, secs_list):
        self.set_setting("presets", secs_list)

    def set_theme(self, key):
        self.set_setting("theme", key)

    def _check_theme(self):
        cur = store.settings()["theme"]
        for k, a in self.theme_actions.items():
            a.setChecked(k == cur)

    def update_mic(self):
        argv = outputs.voice_argv()
        why = outputs.gate()
        self.mic.setEnabled(bool(argv) and not why)
        self.mic.setToolTip("Voice command: say e.g. \"start a 5 minute timer\"" if argv and not why else
                            (why or "Voice Commands is not installed"))

    def listen(self):
        argv = outputs.voice_argv()
        if not argv or outputs.gate():
            return
        from nfua_common import restart
        restart.launch(argv)

    def show_tab(self, tab):
        if tab in TABS:
            self.tabs.setCurrentIndex(TABS.index(tab))
        if self.isMinimized():
            self.showNormal()
        self.show()
        widgets.raise_window(self)

    def about(self):
        t = store.settings()["theme"]
        about.show_about(
            self,
            title=DISPLAY_NAME,
            version=VERSION,
            summary="Named timers, a stopwatch with laps, focus rounds, and alarms for NFUA OS.",
            features=(
                "Named countdown timers with presets, +1 min, pause/resume, and snooze",
                "Stopwatch with hundredths precision, best/worst lap highlights, and clipboard copy",
                "Focus rounds with configurable work/break lengths and optional Do Not Disturb",
                "Repeating alarms that run in the background and resume at sign-in when armed",
            ),
            shortcuts=(
                ("Esc", "Stop ringing timers or alarms"),
            ),
            icon=app_icon(),
            dark=None if t == "follow" else (t == "dark"),
            scale=self.lk.s,
        )

    def retheme(self):
        """After a dark <-> light switch: the tinted icons again in the new text colour (they were
        made once in the old one: white on the light page) and every page redrawn at once (lap
        colours of a stopped stopwatch stayed in the old mode's colours until the next change)."""
        lk = self.lk
        self.tabs.setIconSize(QSize(lk.px(20), lk.px(20)))
        for idx, p in enumerate(self.pages):
            self.tabs.setTabIcon(idx, slot_icon("clock.tab." + p.name, lk.px(20)))
        self.mic.setIcon(slot_icon("clock.voice", lk.px(20)))
        self.pages[1].b_copy.setIcon(slot_icon("clock.copy", lk.px(16)))
        for c in self.pages[0].cards.values():
            c.close_b.setIcon(slot_icon("clock.remove", lk.px(12)))
        now = self.holder.eng.now()
        for p in self.pages:
            p.refresh(now)
        self.refresh()

    # ---- painting ------------------------------------------------------------------------
    def refresh(self):
        now = self.holder.eng.now()
        page = self.tabs.currentWidget()
        if self.isVisible():
            page.refresh(now)
        fast = isinstance(page, StopwatchTab) and page.running()
        busy = fast or any(p.running() for p in self.pages)
        if self.isVisible() and busy:
            want = 40 if fast else 200
            if self.ticker.interval() != want or not self.ticker.isActive():
                self.ticker.start(want)
        else:
            self.ticker.stop()
        # the title shows the soonest running item while the window is open
        items = self.holder.eng.live_items(now)
        run = [i for i in items if not i["paused"]]
        if run:
            self.setWindowTitle("%s · %s left · %s" % (run[0]["label"], durations.clock_text(run[0]["left"]),
                                                       DISPLAY_NAME))
        else:
            self.setWindowTitle(DISPLAY_NAME)

    def showEvent(self, e):
        super().showEvent(e)
        for p in self.pages:
            p.refresh(self.holder.eng.now())
        self.refresh()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.ticker.stop()

    def closeEvent(self, e):
        # the window goes; the holder stays while something runs, else quits
        e.accept()
        self.ticker.stop()
        QTimer.singleShot(0, self.holder.maybe_quit)

    def status(self):
        st = self.holder.status()
        st["visible"] = self.isVisible()
        st["tab"] = TABS[self.tabs.currentIndex()]
        if self.paint_watch is not None:
            st["painted"] = self.paint_watch.painted
        return st
