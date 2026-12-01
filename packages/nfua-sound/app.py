"""The classic Sound dialog (mmsys.cpl), PyQt6. Started by run.py with Qt's own scaling off.

Tabs Playback, Recording, Sounds, Communications. The device lists come from pa.read() in a
worker thread; `pactl subscribe` runs as a child process while the window is open and its
event lines (no polling) start a re-read. Each device on the shown tab has a live level meter
(a passive `parec`, also only while the window is open and that tab is shown). Changes run one
at a time in a worker, only after a click of the user, and are written to changes.log with
their undo command (pa.py). Closing the window ends the program: nothing stays behind."""

import os
import subprocess
import threading

import wire  # noqa: E402  (finds nfua_common first)
from PyQt6.QtCore import QObject, QProcess, QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QActionGroup, QColor, QPainter
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
                             QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
                             QPushButton, QRadioButton, QStyle, QStyledItemDelegate, QTabWidget, QVBoxLayout, QWidget)

from nfua_common import cli, config, instance, scale  # noqa: E402
from nfua_common.qt import accesskeys, crisp, leave, widgets  # noqa: E402
from nfua_common.qt import mode as qmode  # noqa: E402
from nfua_common.qt.instance import QtLineServer  # noqa: E402

import icons
import look as looks
import pa
import sounds
from look import C, Look

APP = wire.APP
TITLE = "Sound"
SOCK = instance.socket_path(APP)
TABS = ("playback", "recording", "sounds", "communications")
TAB_TITLES = {"playback": "Playback", "recording": "Recording", "sounds": "Sounds", "communications": "Communications"}
DEFAULTS = dict(sounds.DEFAULTS, sound_base=sounds.DEFAULT_SCHEME, sound_overrides={})
KEYS = sounds.KEYS
ROLE = Qt.ItemDataRole.UserRole
METER_BARS = 10


def cfg_path():
    return config.path(wire.CFG, "settings.json")


def state_path():
    return config.path(wire.CFG, "state.json")


# ---------------------------------------------------------------- work off the GUI thread

class _Relay(QObject):
    done = pyqtSignal(object, object, object, object)      # job, result, error text, callback


class Jobs(QObject):
    """One job at a time in a plain thread; a job with a tag replaces a waiting one with the same
    tag (a slider sends only its newest value; the value it ends on is always sent)."""
    idle = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.todo = []
        self.running = None
        self.threads = []
        self.relay = _Relay()
        self.relay.done.connect(self._done)

    def add(self, fn, done=None, tag=None):
        if tag is not None:
            self.todo = [j for j in self.todo if j[2] != tag]
        self.todo.append((fn, done, tag))
        self._next()

    def busy(self):
        return self.running is not None or bool(self.todo)

    def _next(self):
        if self.running is not None or not self.todo:
            return
        job = self.running = self.todo.pop(0)

        def work():
            try:
                self.relay.done.emit(job, job[0](), None, job[1])
            except (pa.Missing, pa.Refused) as e:
                self.relay.done.emit(job, None, str(e), job[1])
            except Exception as e:                                  # the dialog survives anything
                self.relay.done.emit(job, None, "failed: %r" % (e,), job[1])
        th = threading.Thread(target=work, name=APP + "-job", daemon=True)
        self.threads = [t for t in self.threads if t.is_alive()] + [th]
        th.start()

    def _done(self, job, result, error, callback):
        self.running = None
        if callback is not None:
            try:
                callback(result, error)
            except RuntimeError:                                    # its window is gone
                pass
        self._next()
        if not self.busy():
            self.idle.emit()


# ---------------------------------------------------------------- the device list

class RowDelegate(QStyledItemDelegate):
    def __init__(self, dlg):
        super().__init__(dlg)
        self.dlg = dlg

    def sizeHint(self, option, index):
        return QSize(self.dlg.look.px(300), self.dlg.look.px(52))

    def paint(self, p, option, index):
        lk = self.dlg.look
        px = lk.px
        r = option.rect
        key = index.data(ROLE)
        dev = self.dlg.snap.device(key) if self.dlg.snap else None
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        p.save()
        if selected:
            p.fillRect(r, QColor(C["row_sel"]))
            p.setPen(QColor(C["row_sel_border"]))
            p.drawRect(r.adjusted(0, 0, -1, -1))
        elif hover:
            p.fillRect(r, QColor(C["row_hover"]))
        if dev is None:
            p.restore()
            return
        isz = px(32)
        pm = self.dlg.pixmap(dev.icon, isz, dev.status)
        p.drawPixmap(r.left() + px(8), r.top() + (r.height() - isz) // 2, pm)
        x = r.left() + px(50)
        w = r.width() - px(50) - px(30)
        lh = px(15)
        y = r.top() + (r.height() - 3 * lh) // 2
        dim = C["list_dim"] if not dev.disabled else C["text_disabled"]
        main = C["list_text"] if not dev.disabled else C["text_disabled"]
        f = lk.font()
        fm_flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        for i, (text, col) in enumerate(((dev.title, main), (dev.controller, dim), (dev.status, dim))):
            t = crisp.elide(text, f, 1.0, w)
            crisp.draw_text(p, QRect(x, y + i * lh, w, lh), fm_flags, t, col, f)
        # the level meter: ten bars bottom up, lit to the level
        bw, bh, gap = px(6), max(1, px(2)), max(1, px(1))
        mx = r.right() - px(18)
        total = METER_BARS * bh + (METER_BARS - 1) * gap
        my = r.top() + (r.height() + total) // 2
        level = self.dlg.levels.get(key, 0.0) if not dev.disabled else 0.0
        lit = int(round(level * METER_BARS))
        for i in range(METER_BARS):
            yy = my - (i + 1) * bh - i * gap
            p.fillRect(mx, yy, bw, bh, QColor(C["meter_on"] if i < lit else C["meter_off"]))
        p.restore()


class DeviceList(QListWidget):
    def __init__(self, dlg, direction):
        super().__init__()
        self.dlg, self.direction = dlg, direction
        self.setObjectName("devices")
        self.setItemDelegate(RowDelegate(dlg))
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.message = ""

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.count() == 0 and self.message:
            p = QPainter(self.viewport())
            crisp.draw_text(p, self.viewport().rect().adjusted(self.dlg.look.px(10), 0, -self.dlg.look.px(10), 0),
                            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.message, C["list_dim"],
                            self.dlg.look.font())
            p.end()


# ---------------------------------------------------------------- the dialog

class SoundDialog(QDialog):
    def __init__(self, look, cfg):
        super().__init__()
        self.look = look
        self.cfg = cfg
        self.setWindowTitle(TITLE)
        self.setObjectName("root")
        self.snap = None
        self.error = None
        self.reads = 0
        self.levels = {}
        self.meters = {}                 # key -> QProcess (parec)
        self.sub = None                  # QProcess: pactl subscribe
        self.sub_lines = 0
        self.props = {}                  # key -> open Properties dialog
        self.want_read = False
        self.reading = False
        self.closing = False
        self._pix = {}
        self.sound_theme = None
        self.players = []
        self.messages = []
        self.jobs = Jobs(self)
        self.relay = _Relay()
        self.paint_watch = widgets.PaintWatch(self)
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(int(os.environ.get("NFUA_SOUND_DEBOUNCE_MS") or 120))
        self.debounce.timeout.connect(self.reread)
        self.retry = QTimer(self)
        self.retry.setSingleShot(True)
        self.retry.setInterval(int(os.environ.get("NFUA_SOUND_RETRY_MS") or 3000))
        self.retry.timeout.connect(self.reread)
        self.build()

    # ------------------------------------------------------------ UI
    def build(self):
        px = self.look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(7), px(7), px(7), px(7))
        lay.setSpacing(px(7))
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(False)
        lay.addWidget(self.tabs, 1)
        self.lists = {}
        self.buttons = {}
        for direction in ("playback", "recording"):
            page = QWidget()
            page.setObjectName("page")
            v = QVBoxLayout(page)
            v.setContentsMargins(px(10), px(10), px(10), px(10))
            v.setSpacing(px(8))
            v.addWidget(QLabel("Select a %s device below to modify its settings:" % direction))
            lst = DeviceList(self, direction)
            lst.itemSelectionChanged.connect(self.sync_buttons)
            lst.itemDoubleClicked.connect(lambda _i, d=direction: self.open_props_selected(d))
            lst.customContextMenuRequested.connect(lambda pos, d=direction: self.context_menu(d, pos))
            self.lists[direction] = lst
            v.addWidget(lst, 1)
            row = QHBoxLayout()
            row.addStretch(1)
            sd = QPushButton("&Set Default")
            sd.clicked.connect(lambda _c=False, d=direction: self.set_default_selected(d))
            pr = QPushButton("&Properties")
            pr.clicked.connect(lambda _c=False, d=direction: self.open_props_selected(d))
            for b in (sd, pr):
                b.setAutoDefault(False)
                b.setMinimumWidth(px(75))
                row.addWidget(b)
            self.buttons[direction] = (sd, pr)
            v.addLayout(row)
            self.tabs.addTab(page, TAB_TITLES[direction])
        self.tabs.addTab(self.build_sounds(), "Sounds")
        self.tabs.addTab(self.build_comms(), "Communications")
        self.tabs.currentChanged.connect(self.tab_changed)
        self.tabs.tabBar().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tabs.tabBar().customContextMenuRequested.connect(lambda pos: self.context_menu(None, pos))
        self.message = QLabel("")
        self.message.setObjectName("note")
        self.message.setWordWrap(True)
        self.message.hide()
        lay.addWidget(self.message)
        row = QHBoxLayout()
        row.addStretch(1)
        self.ok = QPushButton("OK")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.close)
        self.cancel = QPushButton("Cancel")
        self.cancel.clicked.connect(self.close)
        self.apply_btn = QPushButton("&Apply")
        self.apply_btn.setEnabled(False)        # every change here applies at once, as in the classic dialog
        for b in (self.ok, self.cancel, self.apply_btn):
            b.setMinimumWidth(px(75))
            row.addWidget(b)
        lay.addLayout(row)
        self.resize(px(412), px(456))
        self.setMinimumSize(px(360), px(400))
        self.sync_buttons()

    def build_sounds(self):
        px = self.look.px
        page = QWidget()
        page.setObjectName("page")
        v = QVBoxLayout(page)
        v.setContentsMargins(px(10), px(10), px(10), px(10))
        v.setSpacing(px(6))
        intro = QLabel("A sound scheme is a set of sounds applied to events in NFUA OS and programs. "
                       "You can select an existing scheme or customize sounds for individual events.")
        intro.setWordWrap(True)
        v.addWidget(intro)
        self.enable_sounds_cb = QCheckBox("Enable &event sounds")
        self.enable_sounds_cb.setObjectName("enable_sounds")
        self.enable_sounds_cb.setChecked(bool(self.cfg.data.get("enable_event_sounds", True)))
        self.enable_sounds_cb.toggled.connect(self.event_sounds_toggled)
        v.addWidget(self.enable_sounds_cb)
        scheme_label = QLabel("Sound Sc&heme:")
        v.addWidget(scheme_label)
        self.scheme = QComboBox()
        self.scheme.setObjectName("scheme")
        scheme_label.setBuddy(self.scheme)           # the access key had no field (a dead Alt+H)
        self.scheme.activated.connect(self.scheme_chosen)
        v.addWidget(self.scheme)
        self.events_state = QLabel("")
        self.events_state.setObjectName("note")
        self.events_state.setWordWrap(True)
        v.addWidget(self.events_state)
        lbl = QLabel("Program E&vents:")
        v.addWidget(lbl)
        self.events = QListWidget()
        self.events.setObjectName("events")
        lbl.setBuddy(self.events)
        self.events.currentItemChanged.connect(self.event_chosen)
        self.events.itemDoubleClicked.connect(lambda _i: self.test_event())
        v.addWidget(self.events, 1)
        v.addWidget(QLabel("Sounds:"))
        row = QHBoxLayout()
        self.event_file = QLineEdit("")
        self.event_file.setReadOnly(True)
        row.addWidget(self.event_file, 1)
        self.test_btn = QPushButton("&Test")
        self.test_btn.setAutoDefault(False)
        self.test_btn.clicked.connect(self.test_event)
        self.test_btn.setEnabled(False)
        self.test_btn.setMinimumWidth(px(72))
        row.addWidget(self.test_btn)
        v.addLayout(row)
        act_row = QHBoxLayout()
        act_row.addStretch(1)
        self.none_btn = QPushButton("(N&one)")
        self.none_btn.setAutoDefault(False)
        self.none_btn.clicked.connect(self.none_event)
        self.none_btn.setEnabled(False)
        self.none_btn.setMinimumWidth(px(72))
        self.browse_btn = QPushButton("&Browse…")
        self.browse_btn.setAutoDefault(False)
        self.browse_btn.clicked.connect(self.browse_event)
        self.browse_btn.setEnabled(False)
        self.browse_btn.setMinimumWidth(px(78))
        act_row.addWidget(self.none_btn)
        act_row.addWidget(self.browse_btn)
        v.addLayout(act_row)
        return page

    def build_comms(self):
        px = self.look.px
        page = QWidget()
        page.setObjectName("page")
        v = QVBoxLayout(page)
        v.setContentsMargins(px(10), px(10), px(10), px(10))
        v.setSpacing(px(8))
        top = QHBoxLayout()
        self.phone = QLabel()
        top.addWidget(self.phone, 0, Qt.AlignmentFlag.AlignTop)
        t = QLabel("NFUA OS can turn down other sounds on its own while you use this PC to make or "
                   "take calls.")
        t.setWordWrap(True)
        top.addWidget(t, 1)
        v.addLayout(top)
        v.addWidget(QLabel("When the PC detects a call in progress:"))
        self.comms = QButtonGroup(self)
        for i, text in enumerate(("&Mute all other sounds", "&Reduce the volume of other sounds by 80%",
                                  "Re&duce the volume of other sounds by 50%", "D&o nothing")):
            rb = QRadioButton(text)
            rb.setEnabled(i == 3)
            rb.setChecked(i == 3)
            self.comms.addButton(rb, i)
            v.addWidget(rb)
        note = QLabel("Only “Do nothing” is real here: the sound server (PipeWire with its PulseAudio "
                      "side) has no automatic lowering of other sounds during calls (no module-role-ducking), "
                      "and it has one default device per direction, so there is no separate default "
                      "communications device either.")
        note.setObjectName("note")
        note.setWordWrap(True)
        v.addSpacing(px(6))
        v.addWidget(note)
        v.addStretch(1)
        return page

    def pixmap(self, name, size, status=None):
        k = (name, size, status)
        if k not in self._pix:
            self._pix[k] = icons.device_pixmap(name, size, status)
        return self._pix[k]

    def restyle(self):
        self.phone.setPixmap(self.pixmap("phone", self.look.px(32)))
        for lst in self.lists.values():
            lst.viewport().update()
        for d in self.props.values():
            d.restyle()

    # ------------------------------------------------------------ the server
    def start(self):
        self.reread()
        self.start_subscribe()

    def reread(self):
        if self.reading:
            self.want_read = True
            return
        self.reading = True
        self.jobs.add(pa.read, self._read_done)

    def _read_done(self, snap, error):
        self.reading = False
        self.reads += 1
        if error:
            self.error = error
            self.snap = None
            if self.isVisible():             # the server is away: look again in a while (only while open)
                self.retry.start()
        else:
            self.error = None
            self.snap = snap
            if self.isVisible() and self.sub is None:
                self.start_subscribe()
        self.fill()
        for d in list(self.props.values()):
            d.update_from(self.snap)
        if self.want_read:
            self.want_read = False
            self.reread()

    def start_subscribe(self):
        cmd = pa.subscribe_cmd()
        if not cmd or self.sub is not None:
            return
        p = QProcess(self)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        p.readyReadStandardOutput.connect(self._sub_read)
        p.finished.connect(self._sub_ended)
        p.start(cmd[0], cmd[1:])
        self.sub = p

    def _sub_read(self):
        p = self.sub
        if p is None:
            return
        while p.canReadLine():
            line = bytes(p.readLine()).decode("utf-8", "replace")
            self.sub_lines += 1
            if pa.concerns(line):
                self.debounce.start()

    def _sub_ended(self, *_a):
        p, self.sub = self.sub, None
        if p is not None:
            p.deleteLater()
        if self.isVisible() and not self.closing:     # the server went away: show it
            self.reread()

    def stop_children(self):
        self.retry.stop()
        self.debounce.stop()
        for p in [self.sub] + list(self.meters.values()) + self.players:
            if p is not None and p.state() != QProcess.ProcessState.NotRunning:
                p.kill()
                p.waitForFinished(500)
        self.sub = None
        self.meters = {}
        self.players = []

    # ------------------------------------------------------------ meters
    def sync_meters(self):
        direction = self.current_tab()
        want = {}
        if self.snap and direction in ("playback", "recording") and self.isVisible() and not self.isMinimized():
            for d in self.shown(direction):
                cmd = pa.meter_cmd(d)
                if cmd:
                    want[d.key] = cmd
        for key in list(self.meters):
            p = self.meters[key]
            if key not in want or p.arguments() != want[key][1:]:
                p.kill()
                p.waitForFinished(500)
                p.deleteLater()
                del self.meters[key]
                self.levels.pop(key, None)
        for key, cmd in want.items():
            if key in self.meters:
                continue
            p = QProcess(self)
            p.readyReadStandardOutput.connect(lambda k=key, pr=p: self._meter_read(k, pr))
            p.start(cmd[0], cmd[1:])
            self.meters[key] = p

    def _meter_read(self, key, p):
        data = bytes(p.readAllStandardOutput())
        v = pa.peak(data[-800:])
        old = self.levels.get(key, 0.0)
        v = max(v, old * 0.6)                  # falls back smoothly, as the classic meter
        if abs(v - old) < 0.02 and (v > 0) == (old > 0):
            return
        self.levels[key] = v
        lst = self.lists.get(self.current_tab())
        if lst is not None:
            for i in range(lst.count()):
                it = lst.item(i)
                if it.data(ROLE) == key:
                    lst.viewport().update(lst.visualItemRect(it))
                    break

    # ------------------------------------------------------------ lists
    def current_tab(self):
        return TABS[self.tabs.currentIndex()]

    def shown(self, direction):
        if not self.snap:
            return []
        out = []
        for d in self.snap.devices[direction]:
            if d.disabled and not self.cfg.data.get("show_disabled", True):
                continue
            if d.unplugged and not self.cfg.data.get("show_disconnected", True):
                continue
            out.append(d)
        return out

    def fill(self):
        for direction, lst in self.lists.items():
            keep = lst.currentItem().data(ROLE) if lst.currentItem() else None
            lst.blockSignals(True)
            lst.clear()
            for d in self.shown(direction):
                it = QListWidgetItem("")
                it.setData(ROLE, d.key)
                it.setToolTip("%s\n%s" % (d.name or d.card.name, d.status))
                lst.addItem(it)
                if d.key == keep:
                    lst.setCurrentItem(it)
            if self.error:
                lst.message = "The sound server does not answer.\n%s" % self.error
            else:
                lst.message = "No audio devices are installed" if self.snap is not None else "Reading the devices…"
            lst.blockSignals(False)
            lst.viewport().update()
        self.sync_buttons()
        self.sync_meters()

    def selected(self, direction):
        lst = self.lists.get(direction)
        it = lst.currentItem() if lst is not None else None
        if it is None or not it.isSelected() or not self.snap:
            return None
        return self.snap.device(it.data(ROLE))

    def sync_buttons(self):
        for direction, (sd, pr) in self.buttons.items():
            d = self.selected(direction)
            sd.setEnabled(bool(d and not d.disabled and not d.default and not d.unplugged))
            pr.setEnabled(d is not None)

    def tab_changed(self, _i):
        self.sync_meters()
        if self.current_tab() == "sounds" and self.sound_theme is None:
            self.load_sounds()

    def show_tab(self, name):
        if name in TABS:
            self.tabs.setCurrentIndex(TABS.index(name))

    # ------------------------------------------------------------ actions
    def note(self, text):
        self.messages.append(text)
        self.message.setText(text.replace("&", "&&"))      # device names / errors: the access-key style eats a lone &
        self.message.setVisible(bool(text))

    def change(self, fn, what):
        """Run a change the user asked for; the lists follow through `pactl subscribe` (and a
        re-read after the change, for a server whose events are late)."""
        def done(_r, error):
            if error:
                self.note("Could not %s: %s" % (what, error))
            else:
                self.note("")
            self.reread()
        self.jobs.add(fn, done)

    def set_default_selected(self, direction):
        d = self.selected(direction)
        if d is None or d.disabled or d.default:
            return
        old = self.snap.default.get(direction, "")
        self.change(lambda: pa.set_default(d, old), "set the default device")

    def set_enabled(self, dev, on):
        card = dev.card
        if card is None:
            return
        st = config.read(state_path())
        mem = (st.get("before_disable") or {}).get(card.name + ":" + dev.direction)
        target = pa.enable_profile(card, dev.direction, mem) if on else pa.disable_profile(card, dev.direction)
        if not target:
            self.note("Could not enable %s: no available profile of %s has it." % (dev.title, card.description))
            return
        if not on:
            config.merge_write(state_path(), {"before_disable": dict(st.get("before_disable") or {},
                                                                     **{card.name + ":" + dev.direction: card.active})})
        self.change(lambda: pa.set_profile(card, target), "enable the device" if on else "disable the device")

    def context_menu(self, direction, pos):
        """Right-click on a device list (direction) or on the tab bar (None); pos in that widget."""
        m = QMenu(self)
        d = None
        if direction is not None:
            lst = self.lists[direction]
            it = lst.itemAt(pos)
            if it is not None:
                lst.setCurrentItem(it)
                d = self.snap.device(it.data(ROLE)) if self.snap else None
        if d is not None:
            if direction == "playback" and not d.disabled and not d.unplugged:
                m.addAction("&Test", lambda: self.test_device(d))
            if d.card is not None:
                if d.disabled:
                    m.addAction("&Enable", lambda: self.set_enabled(d, True))
                else:
                    m.addAction("&Disable", lambda: self.set_enabled(d, False))
            if not d.disabled and not d.unplugged:
                x = m.addAction("Set as Default &Device", lambda: self.set_default_selected(direction))
                x.setEnabled(not d.default)
            m.addSeparator()
        for key, text in (("show_disabled", "Show Disa&bled Devices"), ("show_disconnected", "Show Dis&connected Devices")):
            x = m.addAction(text, lambda k=key: self.toggle(k))
            x.setCheckable(True)
            x.setChecked(bool(self.cfg.data.get(key, True)))
        tm = m.addMenu("T&heme")
        g = QActionGroup(tm)
        for key, text in (("follow", "&Follow the shell"), ("dark", "&Dark"), ("light", "&Light")):
            x = tm.addAction(text, lambda k=key: self.apply_setting("theme", k))
            x.setCheckable(True)
            x.setChecked(self.cfg.data.get("theme", "follow") == key)
            g.addAction(x)
        if d is not None:
            m.addSeparator()
            x = m.addAction("P&roperties", lambda: self.open_props(d.key))
            m.setDefaultAction(x)
        src = self.tabs.tabBar() if direction is None else self.lists[direction].viewport()
        self.menu = m
        m.popup(src.mapToGlobal(pos))

    def toggle(self, key):
        self.apply_setting(key, not bool(self.cfg.data.get(key, True)))

    def apply_setting(self, key, value):
        """The ONE path for a setting: from the menu and from `--set` alike."""
        if key == "sound_scheme":
            if value not in ("none", "custom"):
                self.cfg.set("sound_base", value)
                self.cfg.set("sound_overrides", {})
            self.cfg.set("sound_scheme", value)
            sounds.sync_xfconf(theme_name=value)
            if self.sound_theme is not None or self.current_tab() == "sounds":
                self.load_sounds()
            return
        if key == "enable_event_sounds":
            self.cfg.set("enable_event_sounds", bool(value))
            sounds.sync_xfconf(enabled=bool(value))
            if self.sound_theme is not None or self.current_tab() == "sounds":
                self.load_sounds()
            return
        self.cfg.set(key, value)
        if key == "theme":
            app = QApplication.instance()
            if getattr(app, "_nfua_sound_follow", None) is not None:
                app._nfua_sound_follow.set_pin(value)
        else:
            self.fill()

    # ------------------------------------------------------------ sounds
    def load_sounds(self, keep_event=None):
        if keep_event is None and self.events.currentItem() is not None:
            data = self.events.currentItem().data(ROLE)
            if isinstance(data, tuple):
                keep_event = data[0]
        try:
            self.sound_theme = sounds.read_scheme(self.cfg.data)
        except Exception as e:                       # a broken theme file must not end the dialog
            self.sound_theme = {}
            self.events_state.setText(("The sound scheme could not be read: %s" % e).replace("&", "&&"))
            return
        st = self.sound_theme
        self.enable_sounds_cb.blockSignals(True)
        self.enable_sounds_cb.setChecked(bool(st.get("enabled", True)))
        self.enable_sounds_cb.blockSignals(False)
        schemes = sounds.available_schemes()
        self.scheme.blockSignals(True)
        self.scheme.clear()
        for sid, title in schemes:
            self.scheme.addItem(title, sid)
        cur_sid = st.get("scheme", sounds.DEFAULT_SCHEME)
        idx = self.scheme.findData(cur_sid)
        if idx < 0:
            self.scheme.addItem(cur_sid, cur_sid)
            idx = self.scheme.count() - 1
        self.scheme.setCurrentIndex(idx)
        self.scheme.blockSignals(False)
        if not st.get("enabled", True):
            self.events_state.setText("Event sounds are turned off.")
        elif cur_sid == "none":
            self.events_state.setText("All desktop event sounds are muted (No Sounds).")
        elif cur_sid == "custom":
            self.events_state.setText("Custom event sound overrides active.")
        else:
            self.events_state.setText("Scheme: %s." % self.scheme.currentText())
        self.events.blockSignals(True)
        self.events.clear()
        sel_row = -1
        for i, (name, ev, path) in enumerate(st["events"]):
            it = QListWidgetItem(name)
            it.setData(ROLE, (ev, path))
            it.setToolTip(ev)
            self.events.addItem(it)
            if ev == keep_event:
                sel_row = i
        self.events.blockSignals(False)
        if sel_row >= 0:
            self.events.setCurrentRow(sel_row)
        else:
            self.event_chosen(None)

    def event_chosen(self, it, _old=None):
        data = it.data(ROLE) if it is not None else None
        path = data[1] if isinstance(data, tuple) else data
        if it is None:
            self.event_file.setText("")
            self.event_file.setToolTip("")
        elif path:
            self.event_file.setText(os.path.basename(path))
            self.event_file.setToolTip(path)
        else:
            self.event_file.setText("(None)")
            self.event_file.setToolTip("")
        self.test_btn.setEnabled(bool(path))
        self.browse_btn.setEnabled(it is not None)
        self.none_btn.setEnabled(it is not None and bool(path))

    def event_sounds_toggled(self, on):
        self.apply_setting("enable_event_sounds", bool(on))

    def scheme_chosen(self, idx):
        sid = self.scheme.itemData(idx)
        if sid:
            self.apply_setting("sound_scheme", sid)

    def _set_event_override(self, eid, path):
        cur_scheme = self.cfg.data.get("sound_scheme", sounds.DEFAULT_SCHEME)
        if cur_scheme != "custom":
            self.cfg.set("sound_base", cur_scheme)
        ov = dict(self.cfg.data.get("sound_overrides") or {})
        ov[eid] = path
        self.cfg.set("sound_overrides", ov)
        self.cfg.set("sound_scheme", "custom")
        self.load_sounds(keep_event=eid)

    def none_event(self):
        it = self.events.currentItem()
        if it is None:
            return
        data = it.data(ROLE)
        eid = data[0] if isinstance(data, tuple) else None
        if eid:
            self._set_event_override(eid, "")

    def browse_event(self):
        it = self.events.currentItem()
        if it is None:
            return
        data = it.data(ROLE)
        if not isinstance(data, tuple):
            return
        eid, cur_path = data
        start = os.path.dirname(cur_path) if cur_path and os.path.isdir(os.path.dirname(cur_path)) else os.path.join(
            sounds.BUILTIN_SOUNDS_DIR, sounds.DEFAULT_SCHEME, "stereo")
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Choose Sound File", start,
            "Sound Files (*.wav *.oga *.ogg *.flac);;All Files (*)")
        if chosen and os.path.isfile(chosen):
            self._set_event_override(eid, chosen)

    def play(self, path, sink=None, channel=None):
        cmd = pa.play_cmd(path, sink, channel)
        if not cmd or not path:
            self.note("Cannot play: paplay is not installed." if not cmd else "")
            return False
        p = QProcess(self)
        p.finished.connect(lambda *_a, pr=p: (self.players.remove(pr) if pr in self.players else None, pr.deleteLater()))
        self.players.append(p)
        p.start(cmd[0], cmd[1:])
        return True

    def test_event(self):
        it = self.events.currentItem()
        if it is not None:
            data = it.data(ROLE)
            path = data[1] if isinstance(data, tuple) else data
            if path:
                self.play(path)

    def test_device(self, dev):
        st = self.sound_theme if self.sound_theme is not None else sounds.read_scheme(self.cfg.data)
        self.play(st.get("test"), dev.name)

    # ------------------------------------------------------------ properties
    def open_props_selected(self, direction):
        d = self.selected(direction)
        if d is not None:
            self.open_props(d.key)

    def forget_props(self, dlg):
        for k, v in list(self.props.items()):
            if v is dlg:
                del self.props[k]

    def open_props(self, key):
        import props
        dlg = self.props.get(key)
        if dlg is None:
            dev = self.snap.device(key) if self.snap else None
            if dev is None:
                return None
            dlg = props.PropsDialog(self, dev)
            from nfua_common.qt import winstate as qws     # back at the last Properties place and size
            dlg.saver = qws.remember(dlg, wire.CFG, "properties", default=(dlg.width(), dlg.height()))
            self.props[key] = dlg
            dlg.finished.connect(lambda _r, d=dlg: self.forget_props(d))      # by identity: the key may
            dlg.destroyed.connect(lambda *_a, d=dlg: self.forget_props(d))    # change when it follows a device
            dlg.show()
        widgets.raise_window(dlg)
        return dlg

    # ------------------------------------------------------------ status, events
    def status(self):
        st = {"visible": self.isVisible(), "painted": self.paint_watch.painted, "tab": self.current_tab(),
              "reads": self.reads, "error": self.error, "subscribed": self.sub is not None,
              "meters": sorted(self.meters), "props_open": sorted(self.props),
              "busy": self.jobs.busy(), "messages": len(self.messages), "last_message": self.message.text()}
        if self.snap:
            st.update(self.snap.counts())
            st["default_playback"] = self.snap.default["playback"]
            st["default_recording"] = self.snap.default["recording"]
            st["shown"] = {d: [x.key for x in self.shown(d)] for d in ("playback", "recording")}
        f = getattr(QApplication.instance(), "_nfua_sound_follow", None)
        if f is not None:
            st.update(f.status_fields(has_light=True))
        return st

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, self.sync_meters)

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == e.Type.WindowStateChange:
            self.sync_meters()                 # no meters while minimized

    def closeEvent(self, e):
        self.closing = True
        for d in list(self.props.values()):
            d.close()
        self.stop_children()
        super().closeEvent(e)
        QApplication.instance().quit()

    def reject(self):                          # Esc
        self.close()


# ---------------------------------------------------------------- the program

def build(scale_factor=None):
    app = QApplication.instance()
    if app is None:
        with widgets.plain_platform_theme():
            app = QApplication([APP])
    app.setApplicationName(APP)
    app.setApplicationDisplayName("")
    app.setDesktopFileName(APP)
    if not getattr(app, "_nfua_common_accesskey_style", None):
        accesskeys.install(app)
    s = scale_factor or scale.app_scale(APP)
    if not s or s < 1:
        s = 1.0
    look = Look(s)
    app.setFont(look.font())
    cfg = config.Config(cfg_path(), DEFAULTS)
    holder = {}

    def restyle(c, m):                         # the ONE place that applies colours
        looks.use(m)
        app.setStyleSheet(look.qss())
        if holder.get("dlg") is not None:
            holder["dlg"].restyle()

    app._nfua_sound_follow = qmode.follow(app, restyle, which="apps", colours=looks.table,
                                          pin=lambda: cfg.data.get("theme", "follow"))
    app.setWindowIcon(icons.app_icon())
    dlg = holder["dlg"] = open_dialog(look, cfg)
    dlg.restyle()
    return app, dlg


def open_dialog(look, cfg):
    """The Sound window, back at its last place and size (nfua_common.qt.winstate.remember:
    ~/.config/nfua/sound/windows.json, key "main"; the first time centred on the pointer's screen)."""
    from nfua_common.qt import winstate as qws
    dlg = SoundDialog(look, cfg)
    dlg.saver = qws.remember(dlg, wire.CFG, "main", default=(dlg.width(), dlg.height()))
    return dlg


def open_device(dlg, name):
    if dlg.snap is None:
        return "ERR the devices are not read yet"
    dev = dlg.snap.find(name)
    if dev is None:
        return "ERR no sound device matches %r" % name
    if dev.disabled and not dlg.cfg.data.get("show_disabled", True):
        dlg.apply_setting("show_disabled", True)
    if dev.unplugged and not dlg.cfg.data.get("show_disconnected", True):
        dlg.apply_setting("show_disconnected", True)
    dlg.show_tab(dev.direction)
    lst = dlg.lists[dev.direction]
    for i in range(lst.count()):
        if lst.item(i).data(ROLE) == dev.key:
            lst.setCurrentRow(i)
    dlg.open_props(dev.key)
    return "OK"


def main(tab=None, device=None):
    lock = instance.lock(APP)
    first = ("DEVICE\t" + device) if device else ("TAB\t" + tab) if tab else "SHOW"
    if lock is None:
        return 0 if instance.hand_over(SOCK, first, wait=8) else 1
    app, dlg = build()
    waiting = []                                 # --device before the first read: answered after it

    def after_read():
        while waiting:
            name = waiting.pop(0)
            open_device(dlg, name)

    dlg.jobs.idle.connect(after_read)

    def command(line, pid):
        r = cli.serve_hook(line, KEYS, settings=lambda: cli.effective(KEYS, dlg.cfg.data),
                           apply=dlg.apply_setting, state=dlg.status)
        if r is not None:
            return r
        if line in ("SHOW", "PING") or line.startswith(("TAB\t", "DEVICE\t")):
            if line == "PING":
                return "OK"
            if dlg.isMinimized():
                dlg.showNormal()
            widgets.raise_window(dlg)
            if line.startswith("TAB\t"):
                if line[4:] not in TABS:
                    return "ERR no tab %r" % line[4:]
                dlg.show_tab(line[4:])
            if line.startswith("DEVICE\t"):
                if dlg.snap is None:
                    waiting.append(line[7:])
                    return "OK"
                return open_device(dlg, line[7:])
            return "OK"
        if line == "QUIT":
            return "OK", dlg.close
        return "ERR unknown command"

    server = QtLineServer(SOCK, command, parent=app)
    server.listen()
    if tab:
        dlg.show_tab(tab)
    if device:
        waiting.append(device)
    dlg.show()
    widgets.raise_window(dlg)
    dlg.start()
    app.exec()
    dlg.stop_children()
    server.close()
    return leave.leave(0, threads=[t for t in dlg.jobs.threads if t.is_alive()])
