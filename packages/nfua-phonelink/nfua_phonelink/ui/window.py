"""The Phone Link window (PyQt6, model B: Qt's own scaling off, sizes x the session scale).

Left: the devices (paired ones and phones nearby that are not paired), Look for phones,
Settings, How to connect. Right, one page at a time:
  help      how to connect a phone (the phone app's name, the stores, this PC's name, the key),
            the limits of some phones, the firewall button
  device    a phone: pairing with the key (asked here or by the phone), Send files / Send
            clipboard / Ring phone, transfers, Unpair
  settings  this PC's name, the switches, the folder for received files, the firewall button
  offline   the daemon is not running: Start Phone Link (the real program starts it by itself
            when the window opens: start_on_open)
The window talks to the daemon only through D-Bus (ui.client), never waits for it, and is
read-only in an automation session (the daemon refuses such callers too)."""
import os
import sys

from PyQt6.QtCore import QSize, Qt, QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QApplication, QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QMainWindow, QMessageBox, QProgressBar, QPushButton, QStackedWidget,
                             QVBoxLayout, QWidget)

from nfua_common import assets, fmt, scale
from nfua_common.qt import accesskeys, widgets
from nfua_common.qt import assets as qassets
from nfua_common.qt import mode as qmode

from .. import APP, COMMAND, DISPLAY_NAME, interop, safety
from ..texts import _
from . import look
from .client import Client

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
MANIFEST = os.path.join(HERE, "assets", "slots.json")
PAGES = ("help", "device", "settings", "offline")
_manifest = []

OPTION_TEXTS = (
    ("notifications", _("Show the phone's notifications on this PC")),
    ("dismiss_on_phone", _("Dismissing a notification here dismisses it on the phone too")),
    ("files", _("Receive files from the phone")),
    ("open_links", _("Open links from the phone at once")),
    ("clipboard_from_phone", _("Copy text from the phone's clipboard to this PC")),
    ("clipboard_to_phone", _("Send text copied on this PC to the phone (never a password manager's secrets)")),
    ("battery_low", _("Tell me when the phone's battery runs low")),
)


def slot_pixmap(slot, size, colour=None):
    try:
        if not _manifest:
            _manifest.append(assets.load(MANIFEST))
        r = _manifest[0].resolve(slot, size)
        return qassets.pixmap(r, size, colour=colour or look.C.get("text"))
    except Exception:
        return None


def slot_icon(slot, size, colour=None):
    pm = slot_pixmap(slot, size, colour)
    return QIcon(pm) if pm is not None and not pm.isNull() else QIcon()


def app_icon():
    ic = QIcon()
    for s in (16, 24, 32, 48):
        pm = slot_pixmap("phonelink.app", s, look.C.get("accent"))
        if pm is not None and not pm.isNull():
            ic.addPixmap(pm)
    return ic


def label(text="", name=None, wrap=False):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)    # names come from phones and file names: never read as HTML
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse if wrap else
                              Qt.TextInteractionFlag.NoTextInteraction)
    return w


def link(text, slot):
    b = QPushButton(text)
    b.setObjectName("link")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFlat(True)
    b.clicked.connect(slot)
    return b


def card():
    f = QFrame()
    f.setObjectName("card")
    return f


def state_text(d):
    st = d.get("state")
    if st == "requested":
        return _("Pairing...")
    if st == "requested-by-peer":
        return _("Wants to pair")
    if not d.get("paired"):
        return _("Not paired")
    if not d.get("reachable"):
        return _("Not connected")
    text = _("Connected")
    b = d.get("battery")
    if b and b.get("charge", -1) >= 0:
        text += " · " + fmt.percent(b["charge"])
        if b.get("charging"):
            text += " " + _("(charging)")
    return text


class Main(QMainWindow):
    def __init__(self, lk, client=None, start_on_open=False):
        super().__init__()
        self.lk = lk
        self.c = client or Client()
        # start_on_open (the real program): the daemon starts on demand when the window opens and
        # finds none running (`--start` at sign-in starts it only once a phone is paired)
        self.start_on_open = start_on_open
        self.selected = None
        self.page = None
        self.transfers = {}               # tag -> (QListWidgetItem, widget, bar, label)
        self.leaving = False
        self.painted = False
        self.last_error = ""
        self.setWindowTitle(DISPLAY_NAME)
        self.setObjectName(APP)
        central = QWidget()
        central.setObjectName("central")
        row = QHBoxLayout(central)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._side())
        right = QVBoxLayout()
        right.setContentsMargins(lk.px(24), lk.px(18), lk.px(24), lk.px(18))
        right.setSpacing(lk.px(10))
        self.banner = label("", "banner", wrap=True)
        self.banner.hide()
        right.addWidget(self.banner)
        self.stack = QStackedWidget()
        self.pages = {}
        for name, build in (("help", self._help_page), ("device", self._device_page),
                            ("settings", self._settings_page), ("offline", self._offline_page)):
            w = build()
            w.setObjectName("page")
            self.pages[name] = w
            self.stack.addWidget(w)
        right.addWidget(self.stack, 1)
        self.error = label("", "warn", wrap=True)
        self.error.hide()
        right.addWidget(self.error)
        row.addLayout(right, 1)
        self.setCentralWidget(central)
        self.c.changed.connect(self.update_all)
        self.c.daemon_event.connect(self.on_event)
        self.c.running_changed.connect(lambda _r: self.update_all())
        self.c.running_changed.connect(self._first_answer)
        self.apply_gate()
        self.show_page("offline" if not self.c.running else "help")

    # ---------------------------------------------------------------- building
    def _side(self):
        lk = self.lk
        w = QWidget()
        w.setObjectName("side")
        w.setFixedWidth(lk.px(270))
        v = QVBoxLayout(w)
        v.setContentsMargins(lk.px(10), lk.px(18), lk.px(10), lk.px(12))
        v.setSpacing(lk.px(8))
        h = label(_("Devices"), "h2")
        h.setContentsMargins(lk.px(6), 0, 0, 0)
        v.addWidget(h)
        self.list = QListWidget()
        self.list.setObjectName("devices")
        self.list.setIconSize(QSize(lk.px(32), lk.px(32)))
        self.list.itemSelectionChanged.connect(self._picked)
        v.addWidget(self.list, 1)
        self.empty_note = label(_("No phone yet."), "dim", wrap=True)
        self.empty_note.setContentsMargins(lk.px(6), 0, 0, 0)
        v.addWidget(self.empty_note)
        self.look_btn = link(_("&Look for phones"), self.look_for_phones)
        self.look_btn.setIcon(slot_icon("phonelink.refresh", lk.px(16)))
        self.howto_btn = link(_("&How to connect"), lambda: self.show_page("help"))
        self.settings_btn = link(_("&Settings"), lambda: self.show_page("settings"))
        self.settings_btn.setIcon(slot_icon("phonelink.settings", lk.px(16)))
        for b in (self.look_btn, self.howto_btn, self.settings_btn):
            b.setIconSize(QSize(lk.px(16), lk.px(16)))
            v.addWidget(b)
        return w

    def _help_page(self):
        lk = self.lk
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(lk.px(10))
        v.addWidget(label(_("Connect your phone"), "h1"))
        stores = ", ".join(interop.PHONE_APP_STORES)
        self.help_steps = []
        texts = [
            _("On the phone, install the free app %(app)s (%(stores)s).") % {"app": interop.PHONE_APP_NAME,
                                                                             "stores": stores},
            _("Connect the phone to the same network as this PC."),
            "",                                                   # filled with this PC's name
            _("Check that both screens show the same key, then accept on the other side."),
        ]
        for i, text in enumerate(texts):
            row = QHBoxLayout()
            n = label("%d." % (i + 1), "h2")
            n.setFixedWidth(lk.px(26))
            n.setAlignment(Qt.AlignmentFlag.AlignTop)
            t = label(text, wrap=True)
            row.addWidget(n)
            row.addWidget(t, 1)
            v.addLayout(row)
            self.help_steps.append(t)
        v.addSpacing(lk.px(6))
        self.iphone_note = label(_("Some phones let the app send files, links and text to this PC only while it is "
                                   "open, and their system lets no app share the phone's notifications or messages."),
                                 "dim", wrap=True)
        v.addWidget(self.iphone_note)
        v.addSpacing(lk.px(6))
        ar = QHBoxLayout()
        ar.addWidget(label(_("Phone's address on this network:")))
        self.addr_edit = QLineEdit()
        self.addr_edit.setPlaceholderText(_("the IP address the phone app shows"))
        self.addr_edit.setMaxLength(45)
        self.addr_edit.returnPressed.connect(self.connect_address)
        self.addr_btn = QPushButton(_("Co&nnect"))
        self.addr_btn.clicked.connect(self.connect_address)
        ar.addWidget(self.addr_edit, 1)
        ar.addWidget(self.addr_btn)
        v.addLayout(ar)
        v.addWidget(label(_("If the phone and this PC do not see each other, type the address the phone app "
                            "shows for the phone (or the one the router lists for it)."), "dim", wrap=True))
        fw = QHBoxLayout()
        fw.addWidget(label(_("Does the phone not find this PC?"), wrap=True), 1)
        self.fw_btn_help = QPushButton(_("Allow through the &firewall..."))
        self.fw_btn_help.setIcon(slot_icon("phonelink.firewall", lk.px(16)))
        self.fw_btn_help.setIconSize(QSize(lk.px(16), lk.px(16)))
        self.fw_btn_help.clicked.connect(self.open_firewall)
        fw.addWidget(self.fw_btn_help)
        v.addLayout(fw)
        v.addStretch(1)
        return w

    def _device_page(self):
        lk = self.lk
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(lk.px(12))
        head = QHBoxLayout()
        self.dev_icon = QLabel()
        self.dev_icon.setFixedSize(lk.px(48), lk.px(48))
        head.addWidget(self.dev_icon)
        names = QVBoxLayout()
        names.setSpacing(lk.px(2))
        self.dev_name = label("", "h1")
        self.dev_state = label("", "dim")
        names.addWidget(self.dev_name)
        names.addWidget(self.dev_state)
        head.addLayout(names, 1)
        v.addLayout(head)

        # pairing
        self.pair_card = card()
        pv = QVBoxLayout(self.pair_card)
        pv.setContentsMargins(lk.px(14), lk.px(12), lk.px(14), lk.px(12))
        pv.setSpacing(lk.px(8))
        self.pair_text = label("", wrap=True)
        pv.addWidget(self.pair_text)
        self.key_label = label("", "key")
        self.key_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        kr = QHBoxLayout()
        kr.addWidget(self.key_label)
        kr.addStretch(1)
        pv.addLayout(kr)
        br = QHBoxLayout()
        self.pair_btn = QPushButton(_("&Pair"))
        self.pair_btn.clicked.connect(self.pair)
        self.refuse_btn = QPushButton(_("&Refuse"))
        self.refuse_btn.clicked.connect(self.refuse)
        self.cancel_btn = QPushButton(_("&Cancel"))
        self.cancel_btn.clicked.connect(self.refuse)
        for b in (self.pair_btn, self.refuse_btn, self.cancel_btn):
            br.addWidget(b)
        br.addStretch(1)
        pv.addLayout(br)
        v.addWidget(self.pair_card)

        # actions
        self.act_card = card()
        av = QVBoxLayout(self.act_card)
        av.setContentsMargins(lk.px(14), lk.px(12), lk.px(14), lk.px(12))
        av.setSpacing(lk.px(8))
        ar = QHBoxLayout()
        self.send_btn = QPushButton(_("Send &files..."))
        self.send_btn.setIcon(slot_icon("phonelink.send", lk.px(16)))
        self.send_btn.clicked.connect(self.choose_files)
        self.clip_btn = QPushButton(_("Send c&lipboard"))
        self.clip_btn.setIcon(slot_icon("phonelink.clipboard", lk.px(16)))
        self.clip_btn.clicked.connect(self.send_clipboard)
        self.ring_btn = QPushButton(_("R&ing phone"))
        self.ring_btn.setIcon(slot_icon("phonelink.ring", lk.px(16)))
        self.ring_btn.clicked.connect(self.ring)
        for b in (self.send_btn, self.clip_btn, self.ring_btn):
            b.setIconSize(QSize(lk.px(16), lk.px(16)))
            ar.addWidget(b)
        ar.addStretch(1)
        av.addLayout(ar)
        self.away_note = label(_("The phone is not connected. Open the phone app with the phone on the same "
                                 "network as this PC."), "dim", wrap=True)
        av.addWidget(self.away_note)
        v.addWidget(self.act_card)

        # transfers
        self.tr_title = label(_("Transfers"), "h2")
        v.addWidget(self.tr_title)
        self.tr_list = QListWidget()
        self.tr_list.setObjectName("transfers")
        self.tr_list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.tr_list.setMaximumHeight(lk.px(170))
        v.addWidget(self.tr_list)
        v.addStretch(1)
        self.unpair_btn = link(_("&Unpair this phone"), self.unpair)
        v.addWidget(self.unpair_btn)
        return w

    def _settings_page(self):
        lk = self.lk
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(lk.px(10))
        v.addWidget(label(_("Settings"), "h1"))
        v.addWidget(label(_("This PC's name on the phone"), "h2"))
        nr = QHBoxLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setMaxLength(32)
        self.rename_btn = QPushButton(_("Re&name"))
        self.rename_btn.clicked.connect(self.rename)
        nr.addWidget(self.name_edit, 1)
        nr.addWidget(self.rename_btn)
        v.addLayout(nr)
        v.addSpacing(lk.px(4))
        v.addWidget(label(_("What Phone Link does"), "h2"))
        self.checks = {}
        for key, text in OPTION_TEXTS:
            cb = QCheckBox(text)
            cb.toggled.connect(lambda on, k=key: self.set_option(k, on))
            self.checks[key] = cb
            v.addWidget(cb)
        fr = QHBoxLayout()
        self.folder_label = label("", "dim")
        self.folder_btn = QPushButton(_("C&hange..."))
        self.folder_btn.clicked.connect(self.choose_folder)
        fr.addWidget(label(_("Received files go to:")))
        fr.addWidget(self.folder_label, 1)
        fr.addWidget(self.folder_btn)
        v.addLayout(fr)
        v.addSpacing(lk.px(4))
        fw = QHBoxLayout()
        fw.addWidget(label(_("The firewall must let phones on this network reach Phone Link."), wrap=True), 1)
        self.fw_btn = QPushButton(_("Allow through the &firewall..."))
        self.fw_btn.setIcon(slot_icon("phonelink.firewall", lk.px(16)))
        self.fw_btn.setIconSize(QSize(lk.px(16), lk.px(16)))
        self.fw_btn.clicked.connect(self.open_firewall)
        fw.addWidget(self.fw_btn)
        v.addLayout(fw)
        self.fingerprint = label("", "dim", wrap=True)
        v.addWidget(self.fingerprint)
        v.addStretch(1)
        return w

    def _offline_page(self):
        lk = self.lk
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(lk.px(10))
        v.addWidget(label(_("Phone Link is not running"), "h1"))
        v.addWidget(label(_("The part of Phone Link that talks to your phones runs in the background. "
                            "It starts when you open Phone Link, and by itself when you sign in once a "
                            "phone is paired."), wrap=True))
        r = QHBoxLayout()
        self.start_btn = QPushButton(_("&Start Phone Link"))
        self.start_btn.clicked.connect(self.start_daemon)
        r.addWidget(self.start_btn)
        r.addStretch(1)
        v.addLayout(r)
        v.addStretch(1)
        return w

    def restyle_icons(self):
        """The icons are drawn in the text colour: draw them again after a dark / light switch."""
        lk = self.lk
        for b, slot in ((self.look_btn, "refresh"), (self.settings_btn, "settings"), (self.fw_btn_help, "firewall"),
                        (self.fw_btn, "firewall"), (self.send_btn, "send"), (self.clip_btn, "clipboard"),
                        (self.ring_btn, "ring")):
            b.setIcon(slot_icon("phonelink." + slot, lk.px(16)))
        self.fill_list()
        if self.page == "device":
            self.fill_device()

    # ---------------------------------------------------------------- state
    def gate(self):
        return safety.gate()

    def apply_gate(self):
        why = self.gate()
        self.banner.setText(why or "")
        self.banner.setVisible(bool(why))
        self.update_buttons()

    def show_page(self, name):
        if name not in PAGES:
            return
        if not self.c.running and name != "offline":
            name = "offline"
        self.page = name
        self.stack.setCurrentWidget(self.pages[name])
        if name != "device":
            self.list.blockSignals(True)
            self.list.clearSelection()
            self.list.blockSignals(False)
        self.update_page()

    def update_all(self):
        if not self.c.running:
            self.show_page("offline")
            self.fill_list()
            return
        if self.page == "offline":
            self.page = None
            self.show_page("help")
        self.fill_list()
        if self.page == "device" and self.c.device(self.selected) is None:
            self.selected = None
            self.show_page("help")
            return
        self.update_page()

    def fill_list(self):
        lk = self.lk
        devs = sorted(self.c.devices, key=lambda d: (not d.get("paired"), (d.get("name") or "").lower()))
        self.list.blockSignals(True)
        self.list.clear()
        for d in devs:
            it = QListWidgetItem(slot_icon("phonelink.tablet" if d.get("type") == "tablet" else "phonelink.phone",
                                           lk.px(32)),
                                 "%s\n%s" % (d.get("name") or d["id"][:8], state_text(d)))
            it.setData(Qt.ItemDataRole.UserRole, d["id"])
            it.setSizeHint(QSize(0, lk.px(52)))
            self.list.addItem(it)
            if d["id"] == self.selected and self.page == "device":
                it.setSelected(True)
                self.list.setCurrentItem(it)
        self.list.blockSignals(False)
        self.empty_note.setVisible(not devs)

    def _picked(self):
        items = self.list.selectedItems()
        if not items:
            return
        self.selected = items[0].data(Qt.ItemDataRole.UserRole)
        self.show_page("device")

    def update_page(self):
        st = self.c.status or {}
        name = st.get("name") or ""
        self.help_steps[2].setText(_("Open the app: this PC shows up as “%s”. Pick it there and tap Pair, "
                                     "or pick the phone in the list here.") % (name or COMMAND))
        if self.page == "settings":
            self.fill_settings()
        if self.page == "device":
            self.fill_device()
        self.update_buttons()

    def fill_settings(self):
        st = self.c.status or {}
        opts = st.get("settings", {})
        if not self.name_edit.hasFocus():
            self.name_edit.setText(st.get("name", ""))
        for key, cb in self.checks.items():
            cb.blockSignals(True)
            cb.setChecked(bool(opts.get(key, True)))
            cb.blockSignals(False)
        self.folder_label.setText(opts.get("downloads") or _("the Downloads folder"))
        fp = st.get("fingerprint") or ""
        self.fingerprint.setText(_("This PC's key: %s") % fp if fp else "")

    def fill_device(self):
        d = self.c.device(self.selected)
        if d is None:
            return
        lk = self.lk
        pm = slot_pixmap("phonelink.tablet" if d.get("type") == "tablet" else "phonelink.phone", lk.px(48))
        if pm is not None:
            self.dev_icon.setPixmap(pm)
        self.dev_name.setText(d.get("name") or d["id"][:8])
        self.dev_state.setText(state_text(d))
        state = d.get("state")
        paired = bool(d.get("paired"))
        self.pair_card.setVisible(not paired)
        self.act_card.setVisible(paired)
        self.unpair_btn.setVisible(paired)
        self.tr_title.setVisible(paired and self.tr_list.count() > 0)
        self.tr_list.setVisible(paired and self.tr_list.count() > 0)
        key = d.get("key")
        self.key_label.setVisible(bool(key) and state in ("requested", "requested-by-peer"))
        self.key_label.setText(key or "")
        self.pair_btn.setVisible(state in ("unpaired", "requested-by-peer"))
        self.refuse_btn.setVisible(state == "requested-by-peer")
        self.cancel_btn.setVisible(state == "requested")
        if state == "requested":
            self.pair_text.setText(_("Check that the phone shows this key, then accept there:"))
        elif state == "requested-by-peer":
            self.pair_text.setText(_("%s wants to pair with this PC. Pair only if the phone shows this key:")
                                   % (d.get("name") or ""))
        elif not d.get("reachable"):
            self.pair_text.setText(_("The phone is not connected."))
        else:
            self.pair_text.setText(_("This phone is not paired with this PC. Pairing lets it share notifications, "
                                     "files, links and the clipboard with this PC."))
        self.away_note.setVisible(paired and not d.get("reachable"))

    def update_buttons(self):
        ro = self.gate() is not None
        d = self.c.device(self.selected) if self.selected else None
        up = bool(d and d.get("reachable"))
        for b in (self.pair_btn, self.refuse_btn, self.cancel_btn):
            b.setEnabled(not ro and up)
        caps = set((d or {}).get("incoming") or [])
        from ..proto import names
        self.send_btn.setEnabled(not ro and up and names.T_SHARE in caps)
        self.clip_btn.setEnabled(not ro and up and names.T_SHARE in caps)
        self.ring_btn.setEnabled(not ro and up and names.T_FINDMYPHONE in caps)
        self.unpair_btn.setEnabled(not ro)
        for w in list(self.checks.values()) + [self.name_edit, self.rename_btn, self.folder_btn, self.start_btn,
                                               self.look_btn, self.addr_edit, self.addr_btn]:
            w.setEnabled(not ro)

    # ---------------------------------------------------------------- events
    def on_event(self, kind, info):
        if kind == "transfer":
            self.show_transfer(info)
        elif kind == "pair-request" and self.isVisible() and self.page in (None, "help"):
            self.selected = info.get("device")
            self.show_page("device")

    def show_transfer(self, info):
        tag = info.get("tag")
        if not tag:
            return
        lk = self.lk
        row = self.transfers.get(tag)
        if row is None:
            it = QListWidgetItem()
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(lk.px(2), lk.px(2), lk.px(2), lk.px(2))
            lab = label("")
            bar = QProgressBar()
            bar.setRange(0, 1000)
            bar.setTextVisible(False)
            bar.setFixedWidth(lk.px(160))
            h.addWidget(lab, 1)
            h.addWidget(bar)
            it.setSizeHint(QSize(0, lk.px(30)))
            self.tr_list.insertItem(0, it)
            self.tr_list.setItemWidget(it, w)
            row = self.transfers[tag] = (it, w, bar, lab)
            while self.tr_list.count() > 6:
                old = self.tr_list.takeItem(self.tr_list.count() - 1)
                for k, v in list(self.transfers.items()):
                    if v[0] is old:
                        del self.transfers[k]
        _it, _w, bar, lab = row
        total = max(1, int(info.get("total") or 0))
        done = int(info.get("done") or 0)
        arrow = "→" if info.get("direction") == "out" else "←"
        name = info.get("name", "")
        if info.get("ok") is True:
            bar.setValue(1000)
            lab.setText("%s %s — %s" % (arrow, name, _("sent") if info.get("direction") == "out" else _("received")))
        elif info.get("ok") is False:
            lab.setObjectName("warn")
            lab.setText("%s %s — %s" % (arrow, name, info.get("why") or _("failed")))
            lab.style().polish(lab)
        else:
            bar.setValue(int(1000 * done / total))
            lab.setText("%s %s — %s" % (arrow, name, fmt.size(total)))
        if self.page == "device":
            self.fill_device()

    # ---------------------------------------------------------------- actions
    def _err(self, method):
        def show(name, msg):
            self.last_error = "%s: %s" % (method, msg)
            self.error.setText(msg)
            self.error.show()
            QTimer.singleShot(8000, self.error.hide)
        return show

    def _call(self, method, args=None, sig=None, refresh=True):
        if self.gate():
            return False
        self.error.hide()
        self.c.call(method, args, sig, on_ok=lambda _r: self.c.refresh() if refresh else None,
                    on_err=self._err(method))
        return True

    def look_for_phones(self):
        self._call("Refresh", refresh=False)

    def connect_address(self):
        addr = self.addr_edit.text().strip()
        if not addr:
            return
        self._call("AddAddress", [addr], "(s)", refresh=False)

    def pair(self):
        d = self.c.device(self.selected)
        if d is None:
            return
        self._call("AcceptPair" if d.get("state") == "requested-by-peer" else "Pair", [d["id"]], "(s)")

    def refuse(self):
        if self.selected:
            self._call("RefusePair", [self.selected], "(s)")

    def unpair(self):
        d = self.c.device(self.selected)
        if d is None or self.gate():
            return
        box = QMessageBox(QMessageBox.Icon.Question, DISPLAY_NAME,
                          _("Unpair %s? It can no longer reach this PC until you pair it again.") % d.get("name"),
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        self._unpair_box = box
        box.finished.connect(lambda r: self._call("Unpair", [d["id"]], "(s)")
                             if box.clickedButton() is box.button(QMessageBox.StandardButton.Yes) else None)
        box.open()

    def ring(self):
        if self.selected:
            self._call("Ring", [self.selected], "(s)", refresh=False)

    def send_clipboard(self):
        if self.selected:
            self._call("SendClipboard", [self.selected], "(s)", refresh=False)

    def choose_files(self):
        if not self.selected or self.gate():
            return
        from nfua_common.qt import filedialog
        paths = filedialog.open(self, _("Send files to the phone"), os.path.expanduser("~"), None, multiple=True)
        if paths:
            self.send_files(paths)

    def send_files(self, paths):
        if self.selected:
            self._call("SendFiles", [self.selected, list(paths)], "(sas)", refresh=False)

    def set_option(self, key, on):
        from gi.repository import GLib
        self._call("SetOption", [key, GLib.Variant("b", bool(on))], "(sv)")

    def choose_folder(self):
        if self.gate():
            return
        from nfua_common.qt import filedialog
        path = filedialog.folder(self, _("Folder for received files"), os.path.expanduser("~"))
        if path:
            from gi.repository import GLib
            self._call("SetOption", ["downloads", GLib.Variant("s", path)], "(sv)")

    def rename(self):
        name = self.name_edit.text().strip()
        if name:
            self._call("SetName", [name], "(s)")

    def open_firewall(self):
        """Only opens the firewall's Allowed apps page, filled in: nothing changes until the user
        clicks Add there (and gives the password)."""
        if self.gate():
            return
        from nfua_common import apps, restart
        try:
            argv = apps.run_args("nfua-firewall", "--page", "apps", "--allow-port", "any/1714-1764", "--name",
                                 DISPLAY_NAME)
        except Exception:
            argv = None
        if not argv:
            self._err("firewall")("", _("The firewall program was not found."))
            return
        try:
            restart.launch(argv)
        except OSError as e:
            self._err("firewall")("", str(e))

    def _first_answer(self, running):
        """The bus's first answer about the daemon: none running and start_on_open -> start it once
        (not from an automation session or read-only mode: the offline page and its Start stay)."""
        if not self.start_on_open:
            return
        self.start_on_open = False
        if not running and not self.gate():
            self.start_daemon()

    def start_daemon(self):
        if self.gate():
            return
        from nfua_common import restart
        here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
        try:
            restart.start_unit([sys.executable, os.path.join(here, "run.py"), "--daemon"], "nfua-phonelink",
                               restart_on_failure=True, description=DISPLAY_NAME)
        except Exception as e:
            self._err("start")("", str(e))

    # ---------------------------------------------------------------- for the command socket and tests
    def state(self):
        return {"page": self.page, "selected": self.selected, "running": self.c.running, "painted": self.painted,
                "devices": len(self.c.devices), "read_only": self.gate() is not None, "error": self.last_error}

    def paintEvent(self, e):
        super().paintEvent(e)
        self.painted = True

    def closeEvent(self, e):
        self.c.close()
        super().closeEvent(e)


def build(scale_factor=None, client=None, start_on_open=False):
    app, lk = build_app(scale_factor)
    win = Main(lk, client, start_on_open=start_on_open)
    # back at its last place and size (~/.config/nfua/phonelink/windows.json, key "main"); the first
    # time centred on the screen under the pointer
    from nfua_common.qt import winstate as qws
    win.saver = qws.remember(win, "nfua/" + APP, "main", default=(lk.px(900), lk.px(600)))
    return app, win


def build_app(scale_factor=None):
    app = QApplication.instance()
    if app is None:
        with widgets.plain_platform_theme():
            app = QApplication([COMMAND])
    app.setApplicationName(COMMAND)
    app.setApplicationDisplayName("")
    app.setDesktopFileName(COMMAND)
    if not getattr(app, "_nfua_common_accesskey_style", None):
        accesskeys.install(app)
    s = scale_factor or scale.app_scale(COMMAND)
    if not s or s < 1:
        s = 1.0
    lk = look.Look(s)
    app.setFont(lk.font())

    def restyle(c, m):                  # the ONE place that applies colours (dark / light)
        look.use(m)
        app.setStyleSheet(lk.qss())
        for w in app.topLevelWidgets():
            if hasattr(w, "restyle_icons"):
                w.restyle_icons()
            w.update()
    app._phonelink_follow = qmode.follow(app, restyle, which="apps", colours=look.table)
    app.setWindowIcon(app_icon())
    return app, lk
