"""A device's Properties dialog: General (controller, jacks, connector, card profile, device
usage), Levels (volume, mute, Balance), Advanced (the format, read-only, and Test), Listen
(recording devices: a loopback module this dialog loads and unloads itself).

Volume, mute and balance apply at once (as in the classic dialog); connector, profile, device usage and
Listen apply with OK / Apply. Every change goes through pa.py (changes.log + undo command)."""

import os

import wire  # noqa: F401,E402  (finds nfua_common first)
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                             QLineEdit, QListWidget, QListWidgetItem, QPushButton, QSlider, QTabWidget,
                             QToolButton, QVBoxLayout, QWidget)

from nfua_common import apps, config, restart, scale  # noqa: E402

import app as appmod
import icons
import pa
import sounds
from look import C


def amp(text):
    """Dynamic text for a plain QLabel / button / menu title: "&" doubled, so the shell's access-key style
    never eats it (a card or jack called "Speakers & Headphones" stays as it is)."""
    return str(text).replace("&", "&&")

CHANNEL_NAMES = {"front-left": "L", "front-right": "R", "mono": "Mono", "front-center": "C", "lfe": "Sub",
                 "rear-left": "Rear L", "rear-right": "Rear R", "side-left": "Side L", "side-right": "Side R",
                 "rear-center": "Rear C"}
AVAIL = {"available": "plugged in", "not available": "unplugged", "availability unknown": "no jack detection"}


def devmgr():
    """The Device Manager launcher in ~/.local/bin, when it is installed (its new command first,
    then an old one, from nfua_common.apps)."""
    for n in apps.names("nfua-devmgr", "command"):
        p = os.path.join(os.path.expanduser("~/.local/bin"), n)
        if os.access(p, os.X_OK):
            return p
    return None


class PropsDialog(QDialog):
    def __init__(self, main, dev):
        super().__init__(main)
        self.main = main
        self.look = main.look
        self.dev = dev
        self.key = dev.key
        self.dirty = set()                   # parts with changes not yet applied
        self.dragging = False
        self.applied = 0
        self.gone = False                    # the device went away (unplugged) while the dialog is open
        self.setWindowTitle("%s Properties" % dev.title)
        self.setObjectName("root")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.vol_timer = QTimer(self)
        self.vol_timer.setSingleShot(True)
        self.vol_timer.setInterval(40)
        self.vol_timer.timeout.connect(self.send_volume)
        self.build()
        self.load(dev)

    # ------------------------------------------------------------ UI
    def page(self):
        w = QWidget()
        w.setObjectName("page")
        v = QVBoxLayout(w)
        px = self.look.px
        v.setContentsMargins(px(12), px(12), px(12), px(12))
        v.setSpacing(px(8))
        return w, v

    def build(self):
        px = self.look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(7), px(7), px(7), px(7))
        lay.setSpacing(px(7))
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)

        # General
        w, v = self.page()
        top = QHBoxLayout()
        self.icon = QLabel()
        top.addWidget(self.icon)
        self.name = QLineEdit()
        self.name.setReadOnly(True)
        self.name.setToolTip("The name comes from the jack and the sound card; it is not changed here.")
        top.addWidget(self.name, 1)
        v.addLayout(top)
        g = QGroupBox("Controller Information")
        gl = QGridLayout(g)
        gl.setContentsMargins(px(10), px(12), px(10), px(10))
        self.ctrl = QLabel("")
        self.vendor = QLabel("")
        self.vendor.setObjectName("note")
        self.devprops = QPushButton("P&roperties")
        self.devprops.setAutoDefault(False)
        self.devprops.clicked.connect(self.open_devmgr)
        gl.addWidget(self.ctrl, 0, 0)
        gl.addWidget(self.devprops, 0, 1, 2, 1, Qt.AlignmentFlag.AlignTop)
        gl.addWidget(self.vendor, 1, 0)
        gl.setColumnStretch(0, 1)
        v.addWidget(g)
        g = QGroupBox("Jack Information")
        gv = QVBoxLayout(g)
        gv.setContentsMargins(px(10), px(12), px(10), px(10))
        self.jacks = QListWidget()
        self.jacks.setObjectName("jacks")
        self.jacks.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.jacks.setMaximumHeight(px(66))
        gv.addWidget(self.jacks)
        v.addWidget(g)
        grid = QGridLayout()
        grid.setHorizontalSpacing(px(8))
        grid.setVerticalSpacing(px(6))
        self.port_label = QLabel("&Connector:")
        self.port = QComboBox()
        self.port_label.setBuddy(self.port)
        self.port.activated.connect(lambda _i: self.mark("port"))
        self.profile_label = QLabel("Pro&file:")
        self.profile = QComboBox()
        self.profile_label.setBuddy(self.profile)
        self.profile.activated.connect(lambda _i: self.profile_chosen())
        self.usage_label = QLabel("Device &usage:")
        self.usage = QComboBox()
        self.usage_label.setBuddy(self.usage)
        self.usage.addItem("Use this device (enable)", True)
        self.usage.addItem("Don't use this device (disable)", False)
        self.usage.activated.connect(lambda _i: self.usage_chosen())
        for i, (l, c) in enumerate(((self.port_label, self.port), (self.profile_label, self.profile),
                                    (self.usage_label, self.usage))):
            grid.addWidget(l, i, 0)
            grid.addWidget(c, i, 1)
        grid.setColumnStretch(1, 1)
        v.addLayout(grid)
        v.addStretch(1)
        self.tabs.addTab(w, "General")

        # Levels
        w, v = self.page()
        self.levels_page = w
        row = QHBoxLayout()
        self.vol_label = QLabel("")
        v.addWidget(self.vol_label)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setPageStep(10)
        self.slider.setFixedHeight(px(24))
        self.slider.valueChanged.connect(self.slider_moved)
        self.slider.sliderPressed.connect(lambda: setattr(self, "dragging", True))
        self.slider.sliderReleased.connect(self.slider_released)
        self.vol_value = QLineEdit("")
        self.vol_value.setFixedWidth(px(36))
        self.vol_value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.vol_value.editingFinished.connect(self.value_typed)
        self.mute = QToolButton()
        self.mute.setObjectName("mute")
        self.mute.setCheckable(True)
        self.mute.setFixedSize(px(28), px(26))
        self.mute.toggled.connect(self.mute_clicked)
        self.balance = QPushButton("&Balance…")
        self.balance.setAutoDefault(False)
        self.balance.clicked.connect(self.open_balance)
        for x in (self.slider,):
            row.addWidget(x, 1)
        row.addWidget(self.vol_value)
        row.addWidget(self.mute)
        row.addWidget(self.balance)
        v.addLayout(row)
        self.bal_box = QGroupBox("Balance")
        self.bal_grid = QGridLayout(self.bal_box)
        self.bal_grid.setContentsMargins(px(10), px(12), px(10), px(10))
        self.bal_box.hide()
        self.bal_sliders = []
        v.addWidget(self.bal_box)
        v.addStretch(1)
        self.tabs.addTab(w, "Levels")

        # Advanced
        w, v = self.page()
        self.adv_page = w
        g = QGroupBox("Default Format")
        gv = QVBoxLayout(g)
        gv.setContentsMargins(px(10), px(12), px(10), px(10))
        gv.addWidget(QLabel("The sample rate and bit depth used by the sound server:"))
        row = QHBoxLayout()
        self.format = QComboBox()
        self.format.setEnabled(False)
        row.addWidget(self.format, 1)
        self.test = QPushButton("&Test")
        self.test.setAutoDefault(False)
        self.test.clicked.connect(self.test_sound)
        row.addWidget(self.test)
        gv.addLayout(row)
        n = QLabel("Shown, not changed: PipeWire runs every device at the graph's rate and chooses the "
                   "format itself. A fixed format for one device needs a WirePlumber rule and a restart "
                   "of the sound server, which this dialog does not do.")
        n.setObjectName("note")
        n.setWordWrap(True)
        gv.addWidget(n)
        v.addWidget(g)
        self.adv_info = QLabel("")
        self.adv_info.setObjectName("note")
        self.adv_info.setWordWrap(True)
        v.addWidget(self.adv_info)
        v.addStretch(1)
        self.tabs.addTab(w, "Advanced")

        # Listen (recording only)
        w, v = self.page()
        self.listen_page = w
        self.listen = QCheckBox("&Listen to this device")
        self.listen.toggled.connect(lambda _c: (self.mark("listen"), self.sync_listen()))
        v.addWidget(self.listen)
        self.through_label = QLabel("&Playback through this device:")
        v.addWidget(self.through_label)
        self.through = QComboBox()
        self.through_label.setBuddy(self.through)
        self.through.activated.connect(lambda _i: self.mark("listen"))
        v.addWidget(self.through)
        n = QLabel("Plays this device through a playback device with a loopback module that this dialog loads "
                   "and unloads itself (it never touches modules it did not load). It lasts until it is "
                   "switched off here or the sound server restarts.")
        n.setObjectName("note")
        n.setWordWrap(True)
        v.addWidget(n)
        v.addStretch(1)
        self.listen_index = self.tabs.addTab(w, "Listen")

        self.message = QLabel("")
        self.message.setObjectName("note")
        self.message.setWordWrap(True)
        self.message.hide()
        lay.addWidget(self.message)
        row = QHBoxLayout()
        row.addStretch(1)
        self.ok = QPushButton("OK")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.ok_clicked)
        self.cancel = QPushButton("Cancel")
        self.cancel.clicked.connect(self.reject)
        self.apply_btn = QPushButton("&Apply")
        self.apply_btn.clicked.connect(self.apply)
        for b in (self.ok, self.cancel, self.apply_btn):
            b.setMinimumWidth(px(75))
            row.addWidget(b)
        lay.addLayout(row)
        self.resize(px(412), px(456))

    def restyle(self):
        px = self.look.px
        d = self.dev
        self.icon.setPixmap(self.main.pixmap(d.icon, px(32), d.status))
        self.mute.setIcon(QIcon(icons.speaker_glyph(px(22), C["text"], self.mute.isChecked())))
        self.mute.setIconSize(self.mute.size() * 0.8)

    # ------------------------------------------------------------ filling
    def load(self, dev, keep_dirty=False):
        self.dev = dev
        self.setWindowTitle("%s Properties" % dev.title)
        self.name.setText(dev.title)
        card = dev.card
        self.ctrl.setText(amp(dev.controller))
        bits = []
        if card:
            v = card.props.get("device.vendor.name")
            if v:
                bits.append(v)
            if card.props.get("alsa.card_name"):
                bits.append("ALSA: %s" % card.props["alsa.card_name"])
        self.vendor.setText(amp("\n".join(bits)))
        self.devprops.setEnabled(bool(card and card.sysfs and devmgr()))
        self.devprops.setToolTip("Opens the sound card in Device Manager" if self.devprops.isEnabled()
                                 else "Device Manager is not installed or the card has no hardware path")
        self.jacks.clear()
        for p in dev.ports:
            cp = (card.ports.get(p.get("name")) if card else None) or {}
            text = "%s (%s)" % (p.get("description") or p.get("name"), AVAIL.get(p.get("availability"), p.get("availability", "")))
            prod = (cp.get("properties") or {}).get("device.product.name")
            if prod:
                text += ": " + prod
            self.jacks.addItem(QListWidgetItem(text))
        if not dev.ports:
            self.jacks.addItem(QListWidgetItem("No jack information"))
        if "port" not in self.dirty or not keep_dirty:
            self.port.clear()
            for p in dev.ports:
                label = p.get("description") or p.get("name")
                if p.get("availability") == "not available":
                    label += " (unplugged)"
                self.port.addItem(label, p.get("name"))
                if p.get("name") == dev.active_port:
                    self.port.setCurrentIndex(self.port.count() - 1)
        show_port = len(dev.ports) > 1 and not dev.disabled
        self.port_label.setVisible(show_port)
        self.port.setVisible(show_port)
        if "profile" not in self.dirty or not keep_dirty:
            self.profile.clear()
            if card:
                for n, p in card.profiles:
                    self.profile.addItem(p.get("description") or n, n)
                    i = self.profile.count() - 1
                    if p.get("available") is False:
                        self.profile.model().item(i).setEnabled(False)
                        self.profile.setItemText(i, (p.get("description") or n) + " (unavailable)")
                    if n == card.active:
                        self.profile.setCurrentIndex(i)
            self.sync_usage()
        self.profile_label.setVisible(card is not None)
        self.profile.setVisible(card is not None)
        self.usage_label.setVisible(card is not None)
        self.usage.setVisible(card is not None)
        live = not dev.disabled
        self.tabs.setTabVisible(1, live)
        self.tabs.setTabVisible(2, live)
        self.tabs.setTabVisible(self.listen_index, live and dev.direction == "recording")
        if live:
            self.fill_levels(dev)
            self.format.clear()
            self.format.addItem(pa.format_text(dev.spec))
            self.test.setVisible(dev.direction == "playback")
            self.test.setEnabled(not dev.unplugged)
            srv = self.main.snap.spec if self.main.snap else ""
            self.adv_info.setText(amp("Device: %s\nSound server default: %s\nState: %s" % (
                dev.spec or "unknown", srv or "unknown", (dev.state or "unknown").lower())))
            if dev.direction == "recording" and ("listen" not in self.dirty or not keep_dirty):
                self.fill_listen(dev)
        if not keep_dirty:
            self.dirty.clear()
        self.restyle()
        self.sync_apply()

    def fill_levels(self, dev):
        self.vol_label.setText(amp(dev.title))
        if not self.dragging and not self.vol_timer.isActive():
            self.slider.blockSignals(True)
            self.slider.setValue(min(100, dev.volume))
            self.slider.blockSignals(False)
            self.vol_value.setText(str(dev.volume))
            self.real = [v for _c, v in dev.channels]       # the server's levels, also above 100 %
            over = dev.volume > 100
            self.vol_value.setToolTip("Above 100 %% (%d %%, set elsewhere): the slider shows its end; moving "
                                      "it sets 100 %% or less" % dev.volume if over else "")
        self.mute.blockSignals(True)
        self.mute.setChecked(dev.mute)
        self.mute.blockSignals(False)
        self.mute.setToolTip("Unmute" if dev.mute else "Mute")
        self.balance.setEnabled(len(dev.channels) > 1)
        names = [c for c, _v in dev.channels]
        if [s.property("channel") for s in self.bal_sliders] != names:
            while self.bal_grid.count():
                it = self.bal_grid.takeAt(0)
                if it.widget():
                    it.widget().deleteLater()
            self.bal_sliders = []
            for i, ch in enumerate(names):
                lab = QLabel(CHANNEL_NAMES.get(ch, ch))
                s = QSlider(Qt.Orientation.Horizontal)
                s.setRange(0, 100)
                s.setProperty("channel", ch)
                s.valueChanged.connect(lambda _v: self.balance_moved())
                s.sliderPressed.connect(lambda: setattr(self, "dragging", True))
                s.sliderReleased.connect(self.slider_released)
                val = QLabel("")
                self.bal_grid.addWidget(lab, i, 0)
                self.bal_grid.addWidget(s, i, 1)
                self.bal_grid.addWidget(val, i, 2)
                s.setProperty("value_label", val)
                self.bal_sliders.append(s)
        if not self.dragging and not self.vol_timer.isActive():
            for s, (_c, v) in zip(self.bal_sliders, dev.channels):
                s.blockSignals(True)
                s.setValue(min(100, v))
                s.blockSignals(False)
                s.property("value_label").setText(str(v))

    def fill_listen(self, dev):
        snap = self.main.snap
        m = snap.loopback(dev.name) if snap else None
        self.listen.blockSignals(True)
        self.listen.setChecked(m is not None)
        self.listen.blockSignals(False)
        self.through.clear()
        self.through.addItem("Default Playback Device", "")
        cur = pa.arg_value(m.get("argument", ""), "sink") if m else None
        for d in (snap.devices["playback"] if snap else []):
            if d.disabled:
                continue
            self.through.addItem("%s (%s)" % (d.title, d.controller), d.name)
            if d.name == cur:
                self.through.setCurrentIndex(self.through.count() - 1)
        self.sync_listen()

    def sync_listen(self):
        self.through.setEnabled(self.listen.isChecked())
        self.through_label.setEnabled(self.listen.isChecked())

    GONE = "This device is gone (unplugged or switched off elsewhere): nothing here can be changed until it is back."

    def set_gone(self, gone):
        """Hot-unplug: while the device is away every page is greyed, pending edits and a pending volume
        step are dropped and nothing is sent (they used to go to pactl for a device that no longer exists
        and came back as errors); when it is back the pages wake up and the message goes."""
        if gone:
            self.vol_timer.stop()
            self.dragging = False
            self.dirty.clear()
            self.message.setText(self.GONE)
            self.message.show()
        elif self.gone and self.message.text() == self.GONE:
            self.message.hide()
            self.message.setText("")
        self.gone = gone
        for i in range(self.tabs.count()):
            self.tabs.widget(i).setEnabled(not gone)
        self.sync_apply()

    def update_from(self, snap):
        """A re-read arrived (a change here or elsewhere, a jack plugged in)."""
        dev = snap.device(self.key) if snap else None
        if dev is None and snap is not None and self.dev.card is not None:
            # the device came or went with a profile change: follow it to its new form
            for d in snap.devices[self.dev.direction]:
                if d.card is not None and d.card.name == self.dev.card.name:
                    dev = d
                    break
        if dev is None:
            self.set_gone(True)
            return
        if self.gone:
            self.set_gone(False)
        if dev.key != self.key:
            self.main.props.pop(self.key, None)
            self.key = dev.key
            self.main.props[self.key] = self
        self.load(dev, keep_dirty=True)

    # ------------------------------------------------------------ edits
    def mark(self, part):
        if self.gone:
            return
        self.dirty.add(part)
        self.sync_apply()

    def sync_apply(self):
        self.apply_btn.setEnabled(bool(self.dirty) and not self.gone)

    def sync_usage(self):
        card = self.dev.card
        name = self.profile.currentData()
        on = bool(card and name and card.has(self.dev.direction, name))
        self.usage.setCurrentIndex(0 if on else 1)

    def profile_chosen(self):
        self.mark("profile")
        self.sync_usage()

    def usage_chosen(self):
        card = self.dev.card
        if card is None:
            return
        want = self.usage.currentData()
        cur = self.profile.currentData()
        if bool(cur and card.has(self.dev.direction, cur)) == want:
            return
        if want:
            mem = (config.read(appmod.state_path()).get("before_disable") or {}).get(card.name + ":" + self.dev.direction)
            target = pa.enable_profile(card, self.dev.direction, mem)
        else:
            target = pa.disable_profile(card, self.dev.direction)
        i = self.profile.findData(target) if target else -1
        if i >= 0:
            self.profile.setCurrentIndex(i)
        self.mark("profile")
        self.sync_usage()

    def slider_moved(self, v):
        self.vol_value.setText(str(v))
        for s, nv in zip(self.bal_sliders, self.balanced(v)):      # the balance moves with it
            s.blockSignals(True)
            s.setValue(min(100, nv))
            s.blockSignals(False)
            s.property("value_label").setText(str(nv))
        self.vol_timer.start()

    def _levels(self):
        """The balance as it stands: a channel slider the user has not moved keeps the server's level, also
        one above 100 % (the slider can only show 100); a moved one gives its own value."""
        real = getattr(self, "real", None) or [v for _c, v in self.dev.channels]
        if len(real) != len(self.bal_sliders):
            return [s.value() for s in self.bal_sliders] or list(real)
        return [r if s.value() == min(100, r) else s.value() for s, r in zip(self.bal_sliders, real)]

    def balanced(self, master):
        """Per-channel values for the master value, keeping the balance shown (from the real levels: a
        channel above 100 % used to count as 100 and the balance was lost)."""
        cur = self._levels()
        top = max(cur or [0])
        if top <= 0:
            return [master] * len(cur)
        return [int(round(x * master / float(top))) for x in cur]

    def slider_released(self):
        self.dragging = False
        self.vol_timer.stop()
        self.send_volume()

    def value_typed(self):
        try:
            v = max(0, min(100, int(self.vol_value.text())))
        except ValueError:
            self.vol_value.setText(str(self.slider.value()))
            return
        if v != self.slider.value():
            self.slider.setValue(v)
            self.send_volume()

    def send_volume(self, values=None):
        dev = self.dev
        if dev.disabled or self.gone:
            return
        vals = values or (self.balanced(self.slider.value()) if self.bal_sliders else pa.scaled_volumes(dev, self.slider.value()))
        self.main.jobs.add(lambda: pa.set_volume(dev, vals), self._done, tag="vol:" + dev.name)

    def balance_moved(self):
        # the other channels keep their level, also above 100 % (they were pulled down to 100 % by
        # moving one channel: a level set elsewhere above 100 % was cut without a word)
        vals = self._levels()
        self.real = list(vals)
        for s in self.bal_sliders:
            s.property("value_label").setText(str(s.value()))
        self.slider.blockSignals(True)
        self.slider.setValue(max(vals or [0]))
        self.slider.blockSignals(False)
        self.vol_value.setText(str(max(vals or [0])))
        self.pending_balance = vals
        self.vol_timer.stop()
        self.send_volume(vals)

    def open_balance(self):
        self.bal_box.setVisible(not self.bal_box.isVisible())

    def mute_clicked(self, on):
        dev = self.dev
        self.restyle()
        if self.gone:
            return
        self.main.jobs.add(lambda: pa.set_mute(dev, on), self._done)

    def _done(self, _r, error):
        if error:
            self.message.setText(amp("Could not change it: %s" % error))
            self.message.show()
        self.main.reread()

    def test_sound(self):
        st = self.main.sound_theme if self.main.sound_theme is not None else (sounds.read() or {})
        self.main.play(st.get("test"), self.dev.name)

    def open_devmgr(self):
        card = self.dev.card
        exe = devmgr()
        if card and card.sysfs and exe:
            restart.launch([exe, "--device", card.sysfs], drop_prefixes=("NFUA_SOUND_",))

    # ------------------------------------------------------------ apply
    def apply(self):
        dev, card = self.dev, self.dev.card
        todo = []
        if self.gone:
            self.dirty.clear()
            self.sync_apply()
            return 0
        if "port" in self.dirty and not dev.disabled:
            p = self.port.currentData()
            if p and p != dev.active_port:
                todo.append(lambda: pa.set_port(dev, p))
        if "profile" in self.dirty and card is not None:
            prof = self.profile.currentData()
            if prof and prof != card.active:
                if card.has(dev.direction) and not card.has(dev.direction, prof):
                    st = config.read(appmod.state_path())
                    config.merge_write(appmod.state_path(), {"before_disable": dict(
                        st.get("before_disable") or {}, **{card.name + ":" + dev.direction: card.active})})
                todo.append(lambda: pa.set_profile(card, prof))
        if "listen" in self.dirty and dev.direction == "recording" and not dev.disabled:
            snap = self.main.snap
            m = snap.loopback(dev.name) if snap else None
            on = self.listen.isChecked()
            sink = self.through.currentData() or None
            cur = pa.arg_value(m.get("argument", ""), "sink") if m else None
            if m is not None and (not on or cur != sink):
                todo.append(lambda: pa.listen_off(snap, dev))
            if on and (m is None or cur != sink):
                todo.append(lambda: pa.listen_on(dev, sink))
        self.dirty.clear()
        self.sync_apply()
        for fn in todo:
            self.main.jobs.add(fn, self._done)
        self.applied += len(todo)
        return len(todo)

    def ok_clicked(self):
        self.apply()
        self.accept()
