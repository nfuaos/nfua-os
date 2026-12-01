"""Dialogs of both windows: the Turn on dialog (what turning on blocks, the allow rules asked
first), the New Rule wizard, a rule's Properties, Add an app, Network types, a network's
category, the firewall's Properties (wf.msc root) and messages.

Every dialog only collects; the change itself is sent by the controller (ctrl.change), so the
polkit prompt, the waiting state and the outcome are handled in one place."""

import os

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen
from PyQt6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout,
                             QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit,
                             QPushButton, QRadioButton, QScrollArea, QStackedWidget, QTabWidget, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)

import icons
import model
from nfua_common.qt import filedialog     # Browse: the shell's own dialog (portal), Qt's as fallback

fs = model.fs


# --------------------------------------------------------------------------- small parts
class Strip(QWidget):
    """The grey button strip at the bottom of a dialog."""

    def __init__(self, look, buttons, left=None):
        super().__init__()
        self.setObjectName("strip")
        lay = QHBoxLayout(self)
        px = look.px
        lay.setContentsMargins(px(10), px(10), px(10), px(10))
        lay.setSpacing(px(8))
        if left is not None:
            lay.addWidget(left)
        lay.addStretch(1)
        self.buttons = {}
        for key, text in buttons:
            b = QPushButton(text)
            b.setObjectName("btn_" + key)
            lay.addWidget(b)
            self.buttons[key] = b


def label(text, name=None, wrap=False, select=False, rich=False):
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    if rich:
        lab.setTextFormat(Qt.TextFormat.RichText)
    else:
        lab.setTextFormat(Qt.TextFormat.PlainText)
    if select:
        lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lab


def hline():
    f = QFrame()
    f.setObjectName("rule")
    f.setFixedHeight(1)
    return f


def shield_button(look, text, name):
    b = QPushButton(text)
    b.setObjectName(name)
    b.setIcon(icons.icon("shield_uac", look.px(16)))
    b.setIconSize(QSize(look.px(16), look.px(16)))
    return b


def ports_from_ui(text):
    """'80, 443, 5000-5010' -> '80,443,5000:5010' (the service checks the rest)."""
    t = (text or "").replace(" ", "")
    if t.lower() in ("", "any", "all"):
        return ""
    return t.replace("-", ":")


def ports_to_ui(text):
    return (text or "").replace(":", "-").replace(",", ", ")


class ToggleSwitch(QAbstractButton):
    """Toggle switch (44 x 20 at 100 %): a pill with a knob, accent-filled when on.
    Not checkable by itself: `on` is the firewall's state; a click only asks (the page decides), and
    `set_pending(target)` shows the asked-for position, dimmed, while polkit waits."""

    def __init__(self, look, on, parent=None):
        super().__init__(parent)
        self.look = look
        self.on = bool(on)
        self.pending = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(look.px(44), look.px(20))
        self.setAccessibleName("NFUA Firewall")

    def set_pending(self, target):
        self.pending = bool(target)
        self.setEnabled(False)
        self.update()

    def paintEvent(self, _e):
        import look as looks
        c = looks.C
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        px = self.look.px
        on = self.on if self.pending is None else self.pending
        b = max(1.0, self.look.s * 1.0) * 2
        r = QRectF(b / 2, b / 2, self.width() - b, self.height() - b)
        hover = self.underMouse() and self.isEnabled()
        if self.pending is not None:
            p.setOpacity(0.55)
        if not self.isEnabled() and self.pending is None:
            col = QColor(c["disabled_text"])
            p.setPen(QPen(col, b))
            p.setBrush(QColor(col) if on else Qt.BrushStyle.NoBrush)
        elif on:
            fill = QColor(c["accent"])
            if hover:
                fill = fill.lighter(115)
            p.setPen(QPen(fill, b))
            p.setBrush(fill)
        else:
            col = QColor(c["cp_text"])
            p.setPen(QPen(col, b))
            p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        knob = px(10)
        y = (self.height() - knob) / 2
        x = self.width() - px(5) - knob if on else px(5)
        p.setPen(Qt.PenStyle.NoPen)
        if on and (self.isEnabled() or self.pending is not None):
            p.setBrush(QColor("#ffffff"))
        elif not self.isEnabled() and self.pending is None:
            p.setBrush(QColor("#ffffff") if on else QColor(c["disabled_text"]))
        else:
            p.setBrush(QColor(c["cp_text"]))
        p.drawEllipse(QRectF(x, y, knob, knob))
        if self.hasFocus():
            p.setOpacity(1.0)
            pen = QPen(QColor(c["cp_text"]), 1, Qt.PenStyle.DotLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1))
        p.end()

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)


def gate_tip(widget, reason):
    """Grey a shield button with the reason as its tooltip."""
    widget.setEnabled(reason is None)
    widget.setToolTip(reason or "")


class Message(QDialog):
    """A message box with the app's look: icon, text, buttons (key, text); `answer` is the key pressed."""
    answered = pyqtSignal(str)

    def __init__(self, look, parent, title, text, buttons=(("ok", "OK"),), icon="info", name="message", default=None,
                 detail=None):
        super().__init__(parent)
        self.setObjectName(name)
        self.setWindowTitle(title)
        self.answer = None
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        body = QWidget()
        body.setObjectName("page")
        bl = QHBoxLayout(body)
        bl.setContentsMargins(px(14), px(14), px(14), px(14))
        bl.setSpacing(px(12))
        ic = QLabel()
        ic.setPixmap(icons.pixmap(icon, px(32)))
        ic.setAlignment(Qt.AlignmentFlag.AlignTop)
        bl.addWidget(ic)
        col = QVBoxLayout()
        col.setSpacing(px(8))
        self.text = label(text, "messageText", wrap=True, select=True)
        self.text.setMinimumWidth(px(380))
        col.addWidget(self.text)
        if detail:
            d = label(detail, "dim", wrap=True, select=True)
            col.addWidget(d)
        bl.addLayout(col, 1)
        lay.addWidget(body, 1)
        self.strip = Strip(look, buttons)
        lay.addWidget(self.strip)
        for key, b in self.strip.buttons.items():
            b.clicked.connect(lambda _c=False, k=key: self.press(k))
        d = self.strip.buttons.get(default or buttons[-1][0])
        if d is not None:
            d.setDefault(True)
            d.setFocus()

    def press(self, key):
        self.answer = key
        self.answered.emit(key)
        self.done(1 if key in ("ok", "yes") else 0)


class Base(QDialog):
    """Body (objectName page) + strip."""

    def __init__(self, look, parent, title, name, buttons):
        super().__init__(parent)
        self.look = look
        self.setObjectName(name)
        self.setWindowTitle(title)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.body = QWidget()
        self.body.setObjectName("page")
        self.bl = QVBoxLayout(self.body)
        px = look.px
        self.bl.setContentsMargins(px(14), px(12), px(14), px(12))
        self.bl.setSpacing(px(8))
        lay.addWidget(self.body, 1)
        self.strip = Strip(look, buttons)
        lay.addWidget(self.strip)


# --------------------------------------------------------------------------- Turn on
class TurnOn(Base):
    """'Before NFUA Firewall turns on': the allow rules asked first (check boxes, each
    spelled out with the exact ufw command), every listening socket with what the firewall will do
    to it (updated as boxes change), and the details of what else ufw changes (its sysctl file)."""

    def __init__(self, look, parent, ctrl, trusted=model.DEFAULT_TRUSTED, sysctl=None):
        super().__init__(look, parent, "Turn on NFUA Firewall", "turnOn", (("on", "Turn on"),
                                                                                      ("cancel", "Cancel")))
        px = look.px
        self.ctrl = ctrl
        st = ctrl.state
        self.plan = model.turn_on_plan(st, trusted)
        self.socks = model.listeners()
        self.sysctl = sysctl if sysctl is not None else model.sysctl_effects()
        self.bl.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setObjectName("turnOnScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("page")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(px(14), px(12), px(14), px(12))
        lay.setSpacing(px(8))
        scroll.setWidget(inner)
        self.bl.addWidget(scroll, 1)
        head = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(icons.pixmap("shield_on", px(32)))
        ic.setAlignment(Qt.AlignmentFlag.AlignTop)
        head.addWidget(ic)
        col = QVBoxLayout()
        col.addWidget(label("Before NFUA Firewall turns on", "cpH2"))
        iface, lan = model.private_lan(st)
        col.addWidget(label("New incoming connections that no rule allows will be blocked on every network%s. "
                            "Outgoing connections and their answers stay allowed." %
                            (" (private network: %s, %s)" % (iface, lan) if iface else ""), wrap=True))
        head.addLayout(col, 1)
        lay.addLayout(head)
        box = QGroupBox("Allow these first")
        bx = QVBoxLayout(box)
        bx.setSpacing(px(1))
        self.checks = {}
        for p in self.plan:
            # X3: the title carries names the user chose (trusted hosts): "&" is text, not a mnemonic
            cb = QCheckBox(p["title"].replace("&", "&&") + ("   (already allowed)" if p["exists"] else ""))
            cb.setObjectName("plan_" + p["key"].replace(":", "_").replace(".", "_"))
            cb.setChecked(p["on"] or p["exists"])
            cb.setEnabled(not p["exists"])
            cb.toggled.connect(self.update_verdicts)
            bx.addWidget(cb)
            why = label(p["why"], "dim", wrap=True)
            why.setContentsMargins(px(22), 0, 0, 0)
            bx.addWidget(why)
            for c in p.get("commands", []):
                cmd = label(c, "cmdLine", wrap=True, select=True)
                cmd.setObjectName("cmd_" + p["key"].replace(":", "_").replace(".", "_"))
                cmd.setContentsMargins(px(22), 0, 0, 0)
                cmd.setProperty("cmd", True)
                bx.addWidget(cmd)
            bx.addSpacing(px(5))
            self.checks[p["key"]] = cb
        if not self.plan:
            bx.addWidget(label("No private network is connected: nothing to ask about.", "dim"))
        lay.addWidget(box)
        lbox = QGroupBox("What is listening on this PC now")
        ll = QVBoxLayout(lbox)
        self.tree = QTreeWidget()
        self.tree.setObjectName("listeners")
        self.tree.setRootIsDecorated(False)
        self.tree.setHeaderLabels(["Program", "Protocol", "Port", "Address", "With the firewall on"])
        self.tree.setIconSize(QSize(px(16), px(16)))
        for i, w in enumerate((130, 60, 60, 110, 330)):
            self.tree.setColumnWidth(i, px(w))
        self.tree.setMinimumHeight(px(150))
        ll.addWidget(self.tree)
        lay.addWidget(lbox)
        lay.addWidget(label("Not affected: everything this PC starts itself and the answers (file shares on other "
                            "computers, ssh, the web, games, remote desktop), loopback, DHCP, ping and mDNS.",
                            "dim", wrap=True))
        self.details_btn = QPushButton("\u25b8  Details: what else turning on changes")
        self.details_btn.setObjectName("turnOnDetails")
        self.details_btn.setProperty("cpExpand", True)
        self.details_btn.setFlat(True)
        self.details_btn.clicked.connect(self.toggle_details)
        lay.addWidget(self.details_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.details = QWidget()
        dl = QVBoxLayout(self.details)
        dl.setContentsMargins(px(14), 0, 0, 0)
        keys = self.sysctl.get("keys", [])
        changing = [k for k in keys if k["changes"]]
        if self.sysctl.get("file"):
            dl.addWidget(label("ufw applies %s every time it starts: at every boot while the firewall is on, and at "
                               "every Turn on or reload, so these values hold while the firewall is on. %d of its %d "
                               "settings differ from this PC's values now. Turning the firewall off does not set them "
                               "back; they return at the next boot after it is off." % (
                                   self.sysctl["file"], len(changing), len(keys)), wrap=True))
            self.sysctl_tree = QTreeWidget()
            self.sysctl_tree.setObjectName("listeners")
            self.sysctl_tree.setRootIsDecorated(False)
            self.sysctl_tree.setHeaderLabels(["Setting", "Now", "With ufw", "Also set in"])
            for i, w in enumerate((290, 50, 70, 250)):
                self.sysctl_tree.setColumnWidth(i, px(w))
            for k in keys:
                also = "; ".join("%s (= %s)" % (src, v) for src, v in k["also"]) or "nowhere else"
                it = QTreeWidgetItem(self.sysctl_tree, [k["key"], k["now"], k["ufw"], also])
                it.setIcon(0, icons.icon("warning" if k["changes"] else "allow_off", px(16)))
            self.sysctl_tree.setMinimumHeight(px(19) * (len(keys) + 1) + px(8))
            dl.addWidget(self.sysctl_tree)
            overlap = [k for k in keys if k["also"]]
            if overlap:
                dl.addWidget(label("Set in two places: %s. At boot ufw's ufw-init and systemd-sysctl are not ordered "
                                   "against each other; after any Turn on or ufw reload, ufw's value stands." %
                                   ", ".join(k["key"] for k in overlap), "error", wrap=True))
            else:
                dl.addWidget(label("No other sysctl file sets these keys: your own tuning (/etc/sysctl.d/90-94) sets "
                                   "only vm.* and kernel.* keys, so nothing of it is overridden.", "dim", wrap=True))
        else:
            dl.addWidget(label("IPT_SYSCTL is empty in /etc/default/ufw: ufw changes no kernel setting.", "dim",
                               wrap=True))
        dl.addWidget(label("Blocked packets are logged as [UFW BLOCK] lines in the kernel log (level low, "
                           "rate-limited); the Event Viewer shows them.", "dim", wrap=True))
        self.details.hide()
        lay.addWidget(self.details)
        lay.addStretch(1)
        b = self.strip.buttons["on"]
        b.setIcon(icons.icon("shield_uac", px(16)))
        b.setIconSize(QSize(px(16), px(16)))
        b.setDefault(True)
        gate_tip(b, ctrl.gate())
        b.clicked.connect(self.accept)
        self.strip.buttons["cancel"].clicked.connect(self.reject)
        self.setMinimumWidth(px(820))
        self.update_verdicts()
        inner.setFixedWidth(px(820) - px(2))
        want = inner.sizeHint().height() + self.strip.sizeHint().height()
        inner.setMinimumWidth(0)
        inner.setMaximumWidth(16777215)
        scr = (parent.screen() if parent is not None else None) or QApplication.primaryScreen()
        room = scr.availableGeometry().height() - px(40) if scr is not None else px(920)   # X5: the frame's title bar
        self.resize(px(820), max(px(300), min(px(920), want, room)))

    def toggle_details(self):
        on = not self.details.isVisible()
        self.details.setVisible(on)
        self.details_btn.setText(("\u25be" if on else "\u25b8") + "  Details: what else turning on changes")

    def chosen(self):
        return {k for k, cb in self.checks.items() if cb.isChecked()}

    def rules(self):
        return model.plan_rules(self.plan, self.chosen())

    def update_verdicts(self, *_):
        st = self.ctrl.state
        known = {p["name"] for p in st.get("profiles", [])}
        extra = []
        for f in self.rules():
            try:
                extra.append(dict(fs.validate_rule(f, known), id="plan", status="active"))
            except fs.Invalid:
                pass
        px = self.look.px
        self.tree.clear()
        self.verdicts = model.verdicts(st, self.socks, extra)
        for v in sorted(self.verdicts, key=lambda x: (x["scope"] == "loopback", x["verdict"] != "blocked", x["port"])):
            it = QTreeWidgetItem(self.tree, [v["process"] or "(another user's program)", v["proto"].upper(),
                                             str(v["port"]), v["address"], "%s: %s" % (v["verdict"].capitalize(), v["why"])])
            it.setIcon(0, icons.icon("block" if v["verdict"].startswith("blocked") else
                                     ("allow" if v["verdict"] == "allowed" else "allow_off"), px(16)))
            it.setToolTip(4, v["why"])


# --------------------------------------------------------------------------- New Rule wizard
STEP_TITLES = {"type": "Rule Type", "program": "Program", "protocol": "Protocol and Ports", "predefined": "Predefined Rules",
               "scope": "Scope", "action": "Action", "profile": "Profile", "name": "Name"}
STEP_TEXT = {"type": "Select the type of firewall rule to create.",
             "program": "Specify the full program path and executable name of the program that this rule matches.",
             "protocol": "Specify the protocols and ports to which this rule applies.",
             "predefined": "Select the rules to be created for this experience.",
             "scope": "Specify the local and remote IP addresses to which this rule applies.",
             "action": "Specify the action to be taken when a connection matches the conditions specified in the rule.",
             "profile": "Specify the profiles for which this rule applies.",
             "name": "Specify the name and description of this rule."}
FLOWS = {"program": ["type", "program", "protocol", "action", "profile", "name"],
         "port": ["type", "protocol", "action", "profile", "name"],
         "predefined": ["type", "predefined", "action", "profile", "name"],
         "custom": ["type", "program", "protocol", "scope", "action", "profile", "name"]}


def program_ports(path):
    """(protocol, ports) a program listens on now (own processes only; ss shows no others)."""
    if not path:
        return "any", ""
    tcp, udp = set(), set()
    for s in model.listeners():
        if not s["pid"] or s["scope"] == "loopback":
            continue
        try:
            exe = os.readlink("/proc/%d/exe" % s["pid"])
        except OSError:
            exe = ""
        if exe == path or os.path.basename(path) == s["process"]:
            (tcp if s["proto"] == "tcp" else udp).add(s["port"])
    if tcp and udp and tcp == udp:
        return "any", ",".join(str(p) for p in sorted(tcp))
    if tcp and not udp:
        return "tcp", ",".join(str(p) for p in sorted(tcp))
    if udp and not tcp:
        return "udp", ",".join(str(p) for p in sorted(udp))
    if tcp or udp:
        return "any", ",".join(str(p) for p in sorted(tcp | udp))
    return "any", ""


class Wizard(QDialog):
    """New Inbound / Outbound Rule Wizard."""

    def __init__(self, look, parent, ctrl, direction="in"):
        super().__init__(parent)
        self.look = look
        self.ctrl = ctrl
        self.direction = direction
        self.setObjectName("wizard")
        self.setWindowTitle("New %s Rule Wizard" % ("Inbound" if direction == "in" else "Outbound"))
        px = look.px
        self.kind = "program"
        self.at = 0
        self.fields = None
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        head = QWidget()
        head.setObjectName("wizHead")
        hl = QVBoxLayout(head)
        hl.setContentsMargins(px(14), px(8), px(14), px(8))
        self.title = label("", "wizTitle")
        self.sub = label("", wrap=True)
        hl.addWidget(self.title)
        hl.addWidget(self.sub)
        root.addWidget(head)
        mid = QHBoxLayout()
        mid.setSpacing(0)
        self.steps_w = QWidget()
        self.steps_w.setObjectName("steps")
        self.steps_l = QVBoxLayout(self.steps_w)
        self.steps_l.setContentsMargins(px(6), px(10), px(6), px(10))
        self.steps_w.setFixedWidth(px(150))
        mid.addWidget(self.steps_w)
        page = QWidget()
        page.setObjectName("page")
        pl = QVBoxLayout(page)
        pl.setContentsMargins(px(18), px(14), px(18), px(14))
        self.stack = QStackedWidget()
        pl.addWidget(self.stack)
        self.error = label("", "error", wrap=True)
        pl.addWidget(self.error)
        mid.addWidget(page, 1)
        root.addLayout(mid, 1)
        self.strip = Strip(look, (("back", "< Back"), ("next", "Next >"), ("finish", "Finish"), ("cancel", "Cancel")))
        root.addWidget(self.strip)
        b = self.strip.buttons
        b["back"].clicked.connect(lambda: self.go(-1))
        b["next"].clicked.connect(lambda: self.go(1))
        b["finish"].clicked.connect(self.finish)
        b["cancel"].clicked.connect(self.reject)
        b["finish"].setIcon(icons.icon("shield_uac", px(16)))
        b["finish"].setIconSize(QSize(px(16), px(16)))
        gate_tip(b["finish"], ctrl.gate())
        self.pages = {}
        for key in ("type", "program", "protocol", "predefined", "scope", "action", "profile", "name"):
            w = getattr(self, "_page_" + key)()
            w.setObjectName("wizPage_" + key)
            self.pages[key] = w
            self.stack.addWidget(w)
        self.setMinimumSize(px(700), px(520))
        self.show_step()

    # ---- pages
    def _radio_page(self, items, group_name):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(self.look.px(4))
        lay.addWidget(label("What type of rule would you like to create?" if group_name == "type" else
                            "What action should be taken when a connection matches the specified conditions?"))
        grp = QButtonGroup(w)
        radios = {}
        for key, text, sub in items:
            r = QRadioButton(text)
            r.setObjectName("%s_%s" % (group_name, key))
            grp.addButton(r)
            lay.addWidget(r)
            if sub:
                s = label(sub, "dim", wrap=True)
                s.setContentsMargins(self.look.px(22), 0, 0, self.look.px(6))
                lay.addWidget(s)
            radios[key] = r
        lay.addStretch(1)
        return w, grp, radios

    def _page_type(self):
        profs = [p for p in self.ctrl.state.get("profiles", [])]
        w, grp, self.type_radios = self._radio_page(
            (("program", "Program", "Rule for the ports a program uses (ufw filters by port, not by program)."),
             ("port", "Port", "Rule that controls connections for a TCP or UDP port."),
             ("predefined", "Predefined:", None),
             ("custom", "Custom", "Custom rule.")), "type")
        self.predef = QComboBox()
        self.predef.setObjectName("predefinedCombo")
        for p in profs:
            self.predef.addItem(p["title"], p["name"])
        self.predef.setEnabled(False)
        lay = w.layout()
        lay.insertWidget(lay.indexOf(self.type_radios["predefined"]) + 1, self.predef)
        self.type_radios["program"].setChecked(True)
        for k, r in self.type_radios.items():
            r.toggled.connect(lambda on, k=k: on and self.set_kind(k))
        if not profs:
            self.type_radios["predefined"].setEnabled(False)
        return w

    def _page_program(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(label("Does this rule apply to all programs or a specific program?"))
        self.all_programs = QRadioButton("All programs")
        self.all_programs.setObjectName("allPrograms")
        self.this_program = QRadioButton("This program path:")
        self.this_program.setObjectName("thisProgram")
        grp = QButtonGroup(w)
        grp.addButton(self.all_programs)
        grp.addButton(self.this_program)
        lay.addWidget(self.all_programs)
        lay.addWidget(label("Rule applies to all connections on the computer that match other rule properties.",
                            "dim", wrap=True))
        lay.addWidget(self.this_program)
        row = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setObjectName("programPath")
        self.path.setPlaceholderText("/usr/bin/program")
        browse = QPushButton("Browse...")
        browse.setObjectName("browse")
        browse.clicked.connect(self.browse)
        row.addWidget(self.path, 1)
        row.addWidget(browse)
        lay.addLayout(row)
        lay.addWidget(label("ufw cannot match a program: it filters by port. The next page lists the ports this "
                            "program listens on now (your own programs only), and the rule is made for those ports.",
                            "dim", wrap=True))
        lay.addStretch(1)
        self.this_program.setChecked(True)
        self.path.textEdited.connect(lambda: self.this_program.setChecked(True))
        return w

    def browse(self):
        f = filedialog.open(self, "Open", folder="/usr/bin")
        if f:
            self.path.setText(f)
            self.this_program.setChecked(True)

    def _page_protocol(self):
        w = QWidget()
        g = QGridLayout(w)
        g.setVerticalSpacing(self.look.px(8))
        g.addWidget(label("Protocol type:"), 0, 0)
        self.proto = QComboBox()
        self.proto.setObjectName("protocol")
        for k, t in (("any", "Any"), ("tcp", "TCP"), ("udp", "UDP")):
            self.proto.addItem(t, k)
        g.addWidget(self.proto, 0, 1)
        g.addWidget(label("Local port:"), 1, 0)
        self.lport = QLineEdit()
        self.lport.setObjectName("localPort")
        self.lport.setPlaceholderText("All Ports")
        g.addWidget(self.lport, 1, 1)
        g.addWidget(label("Remote port:"), 2, 0)
        self.rport = QLineEdit()
        self.rport.setObjectName("remotePort")
        self.rport.setPlaceholderText("All Ports")
        g.addWidget(self.rport, 2, 1)
        g.addWidget(label("Example: 80, 443, 5000-5010  (empty = all ports; at most 15 ports, a range counts 2)",
                          "dim", wrap=True), 3, 1)
        self.listen_note = label("", "dim", wrap=True)
        self.listen_note.setObjectName("listenNote")
        g.addWidget(self.listen_note, 4, 0, 1, 2)
        g.setRowStretch(5, 1)
        g.setColumnStretch(1, 1)
        return w

    def _page_predefined(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(label("The following rules define network connectivity requirements for the selected feature "
                            "(from its ufw application profile).", wrap=True))
        self.predef_list = QTreeWidget()
        self.predef_list.setObjectName("rules")
        self.predef_list.setRootIsDecorated(False)
        self.predef_list.setHeaderLabels(["Rule", "Profile file", "Ports", "Description"])
        lay.addWidget(self.predef_list, 1)
        return w

    def _page_scope(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.scope = {}
        for which, title in (("local", "Which local IP addresses does this rule apply to?"),
                             ("remote", "Which remote IP addresses does this rule apply to?")):
            box = QGroupBox(title)
            bl = QVBoxLayout(box)
            anyr = QRadioButton("Any IP address")
            anyr.setObjectName(which + "Any")
            these = QRadioButton("These IP addresses:")
            these.setObjectName(which + "These")
            grp = QButtonGroup(box)
            grp.addButton(anyr)
            grp.addButton(these)
            anyr.setChecked(True)
            ed = QLineEdit()
            ed.setObjectName(which + "Addresses")
            ed.setPlaceholderText("10.0.0.20, 10.0.0.0/24, fe80::1")
            ed.textEdited.connect(lambda _t, r=these: r.setChecked(True))
            bl.addWidget(anyr)
            bl.addWidget(these)
            row = QHBoxLayout()
            row.addWidget(ed, 1)
            if which == "remote":
                sub = QPushButton("Local subnet")
                sub.setObjectName("localSubnet")
                sub.clicked.connect(self.fill_subnet)
                row.addWidget(sub)
            bl.addLayout(row)
            lay.addWidget(box)
            self.scope[which] = (anyr, these, ed)
        lay.addStretch(1)
        return w

    def fill_subnet(self):
        _iface, lan = self.ctrl.lan()
        if lan:
            anyr, these, ed = self.scope["remote"]
            ed.setText(lan)
            these.setChecked(True)

    def _page_action(self):
        w, grp, self.action_radios = self._radio_page(
            (("allow", "Allow the connection", "This includes connections that are protected with IPsec as well as "
              "those that are not."),
             ("limit", "Allow the connection, rate-limited", "ufw limit: a remote address that opens 6 or more "
              "connections in 30 seconds is blocked for a while (incoming only)."),
             ("deny", "Block the connection", "The packet is dropped. Block rules are put first, so they win over "
              "allow rules.")), "action")
        self.action_radios["allow"].setChecked(True)
        return w

    def _page_profile(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(label("When does this rule apply?"))
        self.prof = {}
        dom = QCheckBox("Domain")
        dom.setEnabled(False)
        lay.addWidget(dom)
        lay.addWidget(label("Not here: this PC is not joined to a domain.", "dim"))
        st = self.ctrl.state
        priv = [n["name"] for n in st.get("networks", []) if n.get("category") == "private"]
        pub = [n["name"] for n in st.get("networks", []) if n.get("category") != "private"]
        for key, text, sub in (("private", "Private", "Applies when a computer is connected to a private network "
                                "location, such as a home or work place. Here: %s." % (", ".join(priv) or "none")),
                               ("public", "Public", "Applies when a computer is connected to a public network "
                                "location. Here: %s." % (", ".join(pub) or "none"))):
            cb = QCheckBox(text)
            cb.setObjectName("profile_" + key)
            cb.setChecked(True)
            lay.addWidget(cb)
            s = label(sub, "dim", wrap=True)
            s.setContentsMargins(self.look.px(22), 0, 0, self.look.px(6))
            lay.addWidget(s)
            self.prof[key] = cb
        lay.addStretch(1)
        return w

    def _page_name(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(label("Name:"))
        self.name = QLineEdit()
        self.name.setObjectName("ruleName")
        lay.addWidget(self.name)
        lay.addWidget(label("Description (optional):"))
        self.desc = QPlainTextEdit()
        self.desc.setObjectName("ruleDescription")
        self.desc.setMaximumHeight(self.look.px(90))
        lay.addWidget(self.desc)
        lay.addStretch(1)
        return w

    # ---- flow
    def set_kind(self, k):
        self.kind = k
        self.predef.setEnabled(k == "predefined")
        self.show_step()

    def flow(self):
        return FLOWS[self.kind]

    def show_step(self):
        flow = self.flow()
        self.at = max(0, min(self.at, len(flow) - 1))
        key = flow[self.at]
        while self.steps_l.count():
            w = self.steps_l.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.steps_l.addWidget(label("Steps:", "dim"))
        for i, k in enumerate(flow):
            self.steps_l.addWidget(label("• " + STEP_TITLES[k], "stepNow" if i == self.at else "step"))
        self.steps_l.addStretch(1)
        self.title.setText(STEP_TITLES[key])
        self.sub.setText(STEP_TEXT[key])
        self.stack.setCurrentWidget(self.pages[key])
        b = self.strip.buttons
        b["back"].setEnabled(self.at > 0)
        last = self.at == len(flow) - 1
        b["next"].setVisible(not last)
        b["finish"].setVisible(last)
        (b["finish"] if last else b["next"]).setDefault(True)
        self.error.setText("")
        if key == "protocol":
            self.prepare_protocol()
        if key == "predefined":
            self.fill_predefined()
        if key == "name" and not self.name.text().strip():
            self.name.setText(self.suggest_name())

    def prepare_protocol(self):
        port_kind = self.kind == "port"
        self.rport.setEnabled(not port_kind)
        if self.kind == "program" and self.this_program.isChecked():
            proto, ports = program_ports(self.path.text().strip())
            if ports and not self.lport.text().strip():
                self.lport.setText(ports_to_ui(ports))
                self.proto.setCurrentIndex(self.proto.findData(proto))
            self.listen_note.setText("%s listens on: %s" % (os.path.basename(self.path.text().strip()), ports_to_ui(ports))
                                     if ports else "This program is not listening now: type the ports it uses.")
        else:
            self.listen_note.setText("")

    def fill_predefined(self):
        self.predef_list.clear()
        name = self.predef.currentData()
        for p in self.ctrl.state.get("profiles", []):
            if p["name"] == name:
                QTreeWidgetItem(self.predef_list, [p["title"], p["file"], p["ports"].replace("|", ", "), p["description"]])

    def suggest_name(self):
        if self.kind == "predefined":
            return self.predef.currentText()
        if self.kind == "program" and self.path.text().strip():
            return os.path.basename(self.path.text().strip())
        if self.kind == "port" and self.lport.text().strip():
            return "%s %s" % (self.proto.currentText() if self.proto.currentData() != "any" else "Port",
                              self.lport.text().strip())
        return ""

    def go(self, step):
        if step > 0 and not self.check_page():
            return
        self.at += step
        self.show_step()

    def check_page(self):
        key = self.flow()[self.at]
        if key == "program" and self.this_program.isChecked() and not self.path.text().strip().startswith("/"):
            self.error.setText("Enter the full path of the program (or choose All programs).")
            return False
        if key == "protocol":
            try:
                fs.check_ports(ports_from_ui(self.lport.text()))
                fs.check_ports(ports_from_ui(self.rport.text()))
            except fs.Invalid as e:
                self.error.setText(str(e))
                return False
            if self.kind == "port" and self.proto.currentData() == "any" and not self.lport.text().strip():
                self.error.setText("A port rule needs TCP or UDP and the ports (or use Custom).")
                return False
        if key == "scope":
            for which in ("local", "remote"):
                anyr, these, ed = self.scope[which]
                if these.isChecked():
                    try:
                        fs.check_addresses(ed.text())
                    except fs.Invalid as e:
                        self.error.setText(str(e))
                        return False
        if key == "profile" and not any(cb.isChecked() for cb in self.prof.values()):
            self.error.setText("Choose at least one profile.")
            return False
        return True

    def collect(self):
        f = {"name": self.name.text().strip(), "description": self.desc.toPlainText().strip(),
             "direction": self.direction,
             "action": next(k for k, r in self.action_radios.items() if r.isChecked()),
             "profiles": [k for k, cb in self.prof.items() if cb.isChecked()]}
        if f["action"] == "limit" and self.direction == "out":
            f["action"] = "allow"
        if self.kind == "predefined":
            f["app"] = self.predef.currentData()
            f["group"] = self.predef.currentText()
            return f
        if self.kind in ("program", "custom") and self.this_program.isChecked():
            f["program"] = self.path.text().strip()
        f["protocol"] = self.proto.currentData()
        f["local_ports"] = ports_from_ui(self.lport.text())
        if self.kind != "port":
            f["remote_ports"] = ports_from_ui(self.rport.text())
        if self.kind == "custom":
            for which in ("local", "remote"):
                anyr, these, ed = self.scope[which]
                if these.isChecked():
                    f[which + "_addresses"] = ed.text().strip()
        return f

    def finish(self):
        if not self.check_page():
            return
        f = self.collect()
        try:
            fs.validate_rule(f, {p["name"] for p in self.ctrl.state.get("profiles", [])})
        except fs.Invalid as e:
            self.error.setText(str(e))
            return
        self.fields = f
        self.accept()


# --------------------------------------------------------------------------- Properties
class RuleProperties(QDialog):
    """<name> Properties: General, Programs and Services, Protocols and Ports, Scope, Advanced."""

    def __init__(self, look, parent, ctrl, rule):
        super().__init__(parent)
        self.look = look
        self.ctrl = ctrl
        self.rule = rule
        self.fields = None
        self.setObjectName("properties")
        self.setWindowTitle("%s Properties" % rule["name"])
        px = look.px
        self.readonly = bool(rule.get("route")) or rule.get("origin") == "builtin"
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(8), px(8), px(8), 0)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("propTabs")
        lay.addWidget(self.tabs, 1)
        self.tabs.addTab(self._general(), "General")
        self.tabs.addTab(self._programs(), "Programs and Services")
        self.tabs.addTab(self._ports(), "Protocols and Ports")
        self.tabs.addTab(self._scope(), "Scope")
        self.tabs.addTab(self._advanced(), "Advanced")
        self.error = label("", "error", wrap=True)
        lay.addWidget(self.error)
        self.strip = Strip(look, (("ok", "OK"), ("cancel", "Cancel"), ("apply", "Apply")))
        lay.addWidget(self.strip)
        b = self.strip.buttons
        b["ok"].setDefault(True)
        b["ok"].clicked.connect(self.ok)
        b["cancel"].clicked.connect(self.reject)
        b["apply"].clicked.connect(self.apply)
        for k in ("ok", "apply"):
            b[k].setIcon(icons.icon("shield_uac", px(16)))
            b[k].setIconSize(QSize(px(16), px(16)))
        g = ctrl.gate()
        if self.readonly:
            for w in self.findChildren((QLineEdit, QPlainTextEdit, QComboBox, QCheckBox, QRadioButton)):
                w.setEnabled(False)
            b["apply"].setEnabled(False)
            b["ok"].setIcon(QIcon())
        elif g:
            b["apply"].setEnabled(False)
            b["apply"].setToolTip(g)
        self.setMinimumSize(px(470), px(540))
        self.applied = 0

    def _page(self):
        w = QWidget()
        w.setObjectName("page")
        lay = QVBoxLayout(w)
        px = self.look.px
        lay.setContentsMargins(px(12), px(12), px(12), px(12))
        lay.setSpacing(px(8))
        return w, lay

    def _general(self):
        r = self.rule
        w, lay = self._page()
        box = QGroupBox("General")
        g = QGridLayout(box)
        g.addWidget(label("Name:"), 0, 0)
        self.name = QLineEdit(r["name"])
        self.name.setObjectName("propName")
        g.addWidget(self.name, 0, 1)
        g.addWidget(label("Description:"), 1, 0, Qt.AlignmentFlag.AlignTop)
        self.desc = QPlainTextEdit(r.get("description", ""))
        self.desc.setObjectName("propDescription")
        self.desc.setMaximumHeight(self.look.px(70))
        g.addWidget(self.desc, 1, 1)
        self.enabled = QCheckBox("Enabled")
        self.enabled.setObjectName("propEnabled")
        self.enabled.setChecked(bool(r.get("enabled", True)))
        g.addWidget(self.enabled, 2, 1)
        lay.addWidget(box)
        abox = QGroupBox("Action")
        al = QVBoxLayout(abox)
        grp = QButtonGroup(abox)
        self.actions = {}
        for k, t in (("allow", "Allow the connection"), ("limit", "Allow the connection, rate-limited"),
                     ("deny", "Block the connection"), ("reject", "Block the connection and send a refusal")):
            rb = QRadioButton(t)
            rb.setObjectName("propAction_" + k)
            grp.addButton(rb)
            al.addWidget(rb)
            self.actions[k] = rb
        self.actions.get(r["action"], self.actions["allow"]).setChecked(True)
        if r["direction"] == "out":
            self.actions["limit"].setEnabled(False)
        lay.addWidget(abox)
        if r.get("group"):
            lay.addWidget(label("Group: %s" % r["group"], "dim"))
        note = {"ufw": "Made with the ufw command. Saving a change here makes it this window's rule.",
                "builtin": "Part of ufw's before.rules: always allowed, shown read-only."}.get(r.get("origin"), "")
        if r.get("route"):
            note = "A routed rule (ufw route): shown only."
        if r.get("status") in model.STATUS_WORDS and model.STATUS_WORDS[r["status"]]:
            note = (note + "\n" if note else "") + "Now: " + model.STATUS_WORDS[r["status"]]
        if note:
            lay.addWidget(label(note, "dim", wrap=True))
        lay.addStretch(1)
        return w

    def _programs(self):
        w, lay = self._page()
        box = QGroupBox("Programs")
        bl = QVBoxLayout(box)
        self.p_all = QRadioButton("All programs that meet the specified conditions")
        self.p_this = QRadioButton("This program:")
        grp = QButtonGroup(box)
        grp.addButton(self.p_all)
        grp.addButton(self.p_this)
        self.p_path = QLineEdit(self.rule.get("program", ""))
        self.p_path.setObjectName("propProgram")
        (self.p_this if self.rule.get("program") else self.p_all).setChecked(True)
        self.p_path.textEdited.connect(lambda _t: self.p_this.setChecked(True))
        bl.addWidget(self.p_all)
        bl.addWidget(self.p_this)
        bl.addWidget(self.p_path)
        lay.addWidget(box)
        lay.addWidget(label("ufw filters by port, not by program: the program is kept as a note on the rule; "
                            "the ports on Protocols and Ports are what is enforced.", "dim", wrap=True))
        if self.rule.get("app"):
            lay.addWidget(label("Application profile: %s" % self.rule["app"], wrap=True))
        lay.addStretch(1)
        return w

    def _ports(self):
        r = self.rule
        w, lay = self._page()
        box = QGroupBox("Protocols and ports")
        g = QGridLayout(box)
        g.addWidget(label("Protocol type:"), 0, 0)
        self.proto = QComboBox()
        self.proto.setObjectName("propProtocol")
        for k, t in (("any", "Any"), ("tcp", "TCP"), ("udp", "UDP")):
            self.proto.addItem(t, k)
        self.proto.setCurrentIndex(max(0, self.proto.findData(r.get("protocol", "any"))))
        g.addWidget(self.proto, 0, 1)
        g.addWidget(label("Local port:"), 1, 0)
        self.lport = QLineEdit(ports_to_ui(r.get("local_ports", "")))
        self.lport.setObjectName("propLocalPort")
        self.lport.setPlaceholderText("All Ports")
        g.addWidget(self.lport, 1, 1)
        g.addWidget(label("Remote port:"), 2, 0)
        self.rport = QLineEdit(ports_to_ui(r.get("remote_ports", "")))
        self.rport.setObjectName("propRemotePort")
        self.rport.setPlaceholderText("All Ports")
        g.addWidget(self.rport, 2, 1)
        g.addWidget(label("Example: 80, 443, 5000-5010", "dim"), 3, 1)
        g.setColumnStretch(1, 1)
        lay.addWidget(box)
        if r.get("app"):
            for x in (self.proto, self.lport, self.rport):
                x.setEnabled(False)
            ports = next((p["ports"] for p in self.ctrl.state.get("profiles", []) if p["name"] == r["app"]), "")
            lay.addWidget(label("The ports come from the ufw application profile “%s”: %s" %
                                (r["app"], ports.replace("|", ", ")), wrap=True))
        lay.addStretch(1)
        return w

    def _scope(self):
        w, lay = self._page()
        self.scope = {}
        for which, title in (("local", "Local IP address"), ("remote", "Remote IP address")):
            box = QGroupBox(title)
            bl = QVBoxLayout(box)
            anyr = QRadioButton("Any IP address")
            these = QRadioButton("These IP addresses:")
            grp = QButtonGroup(box)
            grp.addButton(anyr)
            grp.addButton(these)
            vals = self.rule.get(which + "_addresses") or []
            ed = QLineEdit(", ".join(vals))
            ed.setObjectName("prop_%sAddresses" % which)
            (these if vals else anyr).setChecked(True)
            ed.textEdited.connect(lambda _t, r=these: r.setChecked(True))
            bl.addWidget(anyr)
            bl.addWidget(these)
            bl.addWidget(ed)
            lay.addWidget(box)
            self.scope[which] = (anyr, these, ed)
        lay.addStretch(1)
        return w

    def _advanced(self):
        w, lay = self._page()
        box = QGroupBox("Profiles")
        bl = QVBoxLayout(box)
        dom = QCheckBox("Domain")
        dom.setEnabled(False)
        bl.addWidget(dom)
        self.prof = {}
        for k, t in (("private", "Private"), ("public", "Public")):
            cb = QCheckBox(t)
            cb.setObjectName("propProfile_" + k)
            cb.setChecked(k in (self.rule.get("profiles") or []))
            bl.addWidget(cb)
            self.prof[k] = cb
        lay.addWidget(box)
        ibox = QGroupBox("Interface")
        il = QVBoxLayout(ibox)
        self.iface = QComboBox()
        self.iface.setObjectName("propInterface")
        self.iface.addItem("All interfaces of the chosen profiles", "")
        for n in self.ctrl.state.get("networks", []):
            self.iface.addItem("%s only (%s)" % (n["name"], model.PROFILE_WORDS.get(n.get("category"), "")), n["name"])
        cur = self.rule.get("interface", "")
        if cur and self.iface.findData(cur) < 0:
            self.iface.addItem("%s only" % cur, cur)
        self.iface.setCurrentIndex(max(0, self.iface.findData(cur)))
        il.addWidget(self.iface)
        il.addWidget(label("Private = the interfaces whose network is Private; Public = every other interface. "
                           "Domain does not exist here.", "dim", wrap=True))
        lay.addWidget(ibox)
        lay.addStretch(1)
        return w

    def collect(self):
        r = self.rule
        f = {"name": self.name.text().strip(), "description": self.desc.toPlainText().strip(),
             "group": r.get("group", ""), "direction": r["direction"],
             "action": next(k for k, rb in self.actions.items() if rb.isChecked()),
             "enabled": self.enabled.isChecked(),
             "profiles": [k for k, cb in self.prof.items() if cb.isChecked()]}
        if self.p_this.isChecked() and self.p_path.text().strip():
            f["program"] = self.p_path.text().strip()
        if r.get("app"):
            f["app"] = r["app"]
        else:
            f["protocol"] = self.proto.currentData()
            f["local_ports"] = ports_from_ui(self.lport.text())
            f["remote_ports"] = ports_from_ui(self.rport.text())
        for which in ("local", "remote"):
            anyr, these, ed = self.scope[which]
            if these.isChecked() and ed.text().strip():
                f[which + "_addresses"] = ed.text().strip()
        if self.iface.currentData():
            f["interface"] = self.iface.currentData()
        return f

    def check(self):
        if self.readonly:
            return None
        f = self.collect()
        try:
            fs.validate_rule(f, {p["name"] for p in self.ctrl.state.get("profiles", [])})
        except fs.Invalid as e:
            self.error.setText(str(e))
            return None
        self.error.setText("")
        return f

    def apply(self):
        f = self.check()
        if f is None:
            return
        self.fields = f
        self.applied += 1
        self.parent().apply_properties(self, f)

    def ok(self):
        if self.readonly:
            self.reject()
            return
        f = self.check()
        if f is None:
            return
        self.fields = f
        self.accept()


# --------------------------------------------------------------------------- Allowed apps
class NetworkTypes(Base):
    def __init__(self, look, parent, private=True, public=False):
        super().__init__(look, parent, "Choose Network Types", "networkTypes", (("ok", "OK"), ("cancel", "Cancel")))
        self.bl.addWidget(label("Allow this app or port to communicate through NFUA Firewall on:", wrap=True))
        self.private = QCheckBox("Private: Networks at home or work where you know and trust the people and devices "
                                 "on the network")
        self.private.setObjectName("ntPrivate")
        self.public = QCheckBox("Public: Networks in public places such as airports or coffee shops")
        self.public.setObjectName("ntPublic")
        self.private.setChecked(private)
        self.public.setChecked(public)
        self.bl.addWidget(self.private)
        self.bl.addWidget(self.public)
        self.strip.buttons["ok"].setDefault(True)
        self.strip.buttons["ok"].clicked.connect(self.accept)
        self.strip.buttons["cancel"].clicked.connect(self.reject)


class AddApp(Base):
    """Add an app: a program (listening now, or a path) and its ports."""

    def __init__(self, look, parent, ctrl, prefill=None):
        super().__init__(look, parent, "Add an app", "addApp", (("add", "Add"), ("cancel", "Cancel")))
        px = look.px
        self.ctrl = ctrl
        self.private, self.public = True, False
        self.fields = None
        self.prefill = prefill
        # a request for exactly the ports of one of our LAN-only profiles (NFUA Phone Link's "Allow
        # through firewall"): Add ticks that profile, allowed from the local subnets only
        self.lan_kind, self.lan = model.lan_profile_for(ctrl.state, prefill["proto"], prefill["port"]) \
            if prefill else (None, None)
        if prefill:
            what = "%s %s" % ({"any": "TCP and UDP"}.get(prefill["proto"], prefill["proto"].upper()),
                              ports_to_ui(prefill["port"]))
            who = prefill.get("name") or "this app"
            if self.lan_kind:
                head = label("%s uses %s. NFUA Firewall allows it from your local network only. Choose the "
                             "network types and press Add to allow it." % (who, what), wrap=True)
            else:
                head = label("NFUA Firewall has blocked some features of %s (%s). Choose the network types "
                             "and press Add to allow it." % (who, what), wrap=True)
            head.setObjectName("addAppBlocked")
            self.bl.addWidget(head)
            if self.lan_kind == "installed":
                lan = label("Local network only: the app profile \u201c%s\u201d, allowed only from the "
                            "subnets of the networks of the types you choose, never from anywhere." %
                            self.lan["title"], "dim", wrap=True)
            elif self.lan_kind == "missing":
                lan = label("The app profile \u201c%s\u201d is not installed yet (it comes with NFUA "
                            "Firewall's install.py --helper). Until it is, these ports cannot be limited to your "
                            "local network, so Add is off." % self.lan, "error", wrap=True)
            if self.lan_kind:
                lan.setObjectName("addAppLanOnly")
                self.bl.addWidget(lan)
            covered = self._covered(prefill)
            if covered:
                note = label("Already allowed by the rule \u201c%s\u201d." % covered, "dim", wrap=True)
                note.setObjectName("addAppCovered")
                self.bl.addWidget(note)
        self.bl.addWidget(label("Apps listening on the network now (your own programs):"))
        self.apps = QListWidget()
        self.apps.setObjectName("addAppList")
        self.apps.setIconSize(QSize(px(16), px(16)))
        seen = {}
        for s in model.listeners():
            if s["scope"] == "loopback" or not s["pid"]:
                continue
            try:
                exe = os.readlink("/proc/%d/exe" % s["pid"])
            except OSError:
                continue
            seen.setdefault(exe, (s["process"], set()))[1].add((s["proto"], s["port"]))
        for exe, (name, ports) in sorted(seen.items()):
            it = QListWidgetItem(icons.icon("program", px(16)), "%s   (%s)" % (
                name, ", ".join("%s %d" % (p.upper(), n) for p, n in sorted(ports))))
            it.setData(Qt.ItemDataRole.UserRole, exe)
            self.apps.addItem(it)
        if not seen:
            self.apps.addItem("(none of your programs listens on the network now)")
            self.apps.setEnabled(False)
        self.apps.setMaximumHeight(px(110))
        self.apps.currentItemChanged.connect(self.picked)
        self.bl.addWidget(self.apps)
        g = QGridLayout()
        g.addWidget(label("Path:"), 0, 0)
        self.path = QLineEdit()
        self.path.setObjectName("addAppPath")
        browse = QPushButton("Browse...")
        browse.setObjectName("addAppBrowse")
        browse.clicked.connect(self.browse)
        g.addWidget(self.path, 0, 1)
        g.addWidget(browse, 0, 2)
        g.addWidget(label("Name:"), 1, 0)
        self.name = QLineEdit()
        self.name.setObjectName("addAppName")
        g.addWidget(self.name, 1, 1, 1, 2)
        g.addWidget(label("Protocol:"), 2, 0)
        self.proto = QComboBox()
        self.proto.setObjectName("addAppProtocol")
        for k, t in (("any", "TCP and UDP"), ("tcp", "TCP"), ("udp", "UDP")):
            self.proto.addItem(t, k)
        g.addWidget(self.proto, 2, 1, 1, 2)
        g.addWidget(label("Ports:"), 3, 0)
        self.ports = QLineEdit()
        self.ports.setObjectName("addAppPorts")
        self.ports.setPlaceholderText("e.g. 51413 or 27031-27036")
        g.addWidget(self.ports, 3, 1, 1, 2)
        g.setColumnStretch(1, 1)
        self.bl.addLayout(g)
        self.bl.addWidget(label("ufw filters by port: the ports are what is allowed. A program that is running is "
                                "looked up for you.", "dim", wrap=True))
        nt = QPushButton("Network types...")
        nt.setObjectName("networkTypesButton")
        nt.clicked.connect(self.network_types)
        row = QHBoxLayout()
        row.addWidget(nt)
        row.addStretch(1)
        self.bl.addLayout(row)
        self.error = label("", "error", wrap=True)
        self.bl.addWidget(self.error)
        b = self.strip.buttons["add"]
        b.setDefault(True)
        b.setIcon(icons.icon("shield_uac", px(16)))
        b.setIconSize(QSize(px(16), px(16)))
        gate_tip(b, ctrl.gate())
        b.clicked.connect(self.add)
        self.strip.buttons["cancel"].clicked.connect(self.reject)
        self.setMinimumWidth(px(520))
        if prefill:
            if prefill.get("program"):
                self.set_path(prefill["program"])
            if prefill.get("name"):
                self.name.setText(prefill["name"])
            self.proto.setCurrentIndex(max(0, self.proto.findData(prefill["proto"])))
            self.ports.setText(ports_to_ui(prefill["port"]))
        if self.lan_kind:           # the profile's ports, as asked: nothing to edit but the network types
            for w in (self.path, self.name, self.ports):
                w.setReadOnly(True)
            for w in (self.proto, self.apps, browse):
                w.setEnabled(False)
        if self.lan_kind == "missing":
            b.setEnabled(False)

    def _covered(self, pf):
        st = self.ctrl.state
        if self.lan_kind == "installed":
            row = next((a for a in model.allowed_apps(st) if a.get("profile") == self.lan["name"]), {})
            return row.get("name") if row.get("private") or row.get("public") else None
        for r in st.get("rules") or []:
            if not r.get("enabled") or r.get("remote_addresses"):
                continue
            for part in pf["port"].split(","):
                lo = int(part.split(":")[0])
                protos = ("tcp", "udp") if pf["proto"] == "any" else (pf["proto"],)
                if all(model.rule_lets_in(r, p, lo, st.get("profiles", [])) for p in protos):
                    return r["name"]
        return None

    def picked(self, it, _prev=None):
        if it is None or it.data(Qt.ItemDataRole.UserRole) is None:
            return
        self.set_path(it.data(Qt.ItemDataRole.UserRole))

    def set_path(self, path):
        self.path.setText(path)
        if not self.name.text().strip():
            self.name.setText(os.path.basename(path))
        proto, ports = program_ports(path)
        if ports:
            self.ports.setText(ports_to_ui(ports))
            self.proto.setCurrentIndex(max(0, self.proto.findData(proto)))

    def browse(self):
        f = filedialog.open(self, "Browse", folder="/usr/bin")
        if f:
            self.set_path(f)

    def network_types(self):
        d = NetworkTypes(self.look, self, self.private, self.public)
        if d.exec():
            self.private, self.public = d.private.isChecked(), d.public.isChecked()

    def add(self):
        if self.lan_kind == "missing":
            return
        if self.lan_kind == "installed":
            if not (self.private or self.public):
                self.error.setText("Choose at least one network type.")
                return
            self.fields = {"name": self.lan["title"], "app_key": "app:" + self.lan["name"],
                           "private": self.private, "public": self.public}
            self.accept()
            return
        f = {"name": self.name.text().strip() or os.path.basename(self.path.text().strip()), "group": "Allowed apps",
             "protocol": self.proto.currentData(), "local_ports": ports_from_ui(self.ports.text()),
             "profiles": [k for k, on in (("private", self.private), ("public", self.public)) if on]}
        if self.path.text().strip():
            f["program"] = self.path.text().strip()
        if not f["local_ports"]:
            self.error.setText("Which ports does it use? ufw allows ports, not programs.")
            return
        try:
            fs.validate_rule(f, set())
        except fs.Invalid as e:
            self.error.setText(str(e))
            return
        self.fields = f
        self.accept()


class AppDetails(Base):
    def __init__(self, look, parent, app):
        super().__init__(look, parent, "Edit an App" if app.get("profile") else "Details", "appDetails", (("ok", "OK"),))
        g = QGridLayout()
        rows = (("Name:", app["name"]), ("Description:", app.get("description") or ""),
                ("Ports:", (app.get("ports") or "").replace("|", ", ").replace(":", "-")),
                ("ufw profile:", "%s (%s)" % (app["profile"], app["file"]) if app.get("profile") else "-"),
                ("Program:", app.get("program") or "-"),
                ("Allowed from some hosts only:", ", ".join(app.get("restricted") or []) or "-"))
        for i, (k, v) in enumerate(rows):
            g.addWidget(label(k, "dim"), i, 0, Qt.AlignmentFlag.AlignTop)
            g.addWidget(label(v, wrap=True, select=True), i, 1)
        g.setColumnStretch(1, 1)
        self.bl.addLayout(g)
        self.strip.buttons["ok"].clicked.connect(self.accept)
        self.setMinimumWidth(look.px(460))


class NetworkCategory(Base):
    """A network's type (Network profile Private / Public)."""

    def __init__(self, look, parent, ctrl, iface):
        super().__init__(look, parent, "Network profile", "networkCategory", (("ok", "OK"), ("cancel", "Cancel")))
        self.iface = iface
        cur = ctrl.state.get("categories", {}).get(iface, "public")
        self.bl.addWidget(label("Network profile of %s" % iface, "cpH2"))
        self.pub = QRadioButton("Public\nYour PC is hidden from other devices on the network.")
        self.pub.setObjectName("catPublic")
        self.priv = QRadioButton("Private\nFor a network you trust, such as at home or work.")
        self.priv.setObjectName("catPrivate")
        grp = QButtonGroup(self)
        grp.addButton(self.pub)
        grp.addButton(self.priv)
        (self.priv if cur == "private" else self.pub).setChecked(True)
        self.bl.addWidget(self.pub)
        self.bl.addWidget(self.priv)
        self.bl.addWidget(label("Rules made for Private apply on the Private networks' interfaces; for Public, on "
                                "every other interface. Changing this makes those rules again.", "dim", wrap=True))
        b = self.strip.buttons["ok"]
        b.setIcon(icons.icon("shield_uac", look.px(16)))
        gate_tip(b, ctrl.gate())
        b.setDefault(True)
        b.clicked.connect(self.accept)
        self.strip.buttons["cancel"].clicked.connect(self.reject)

    def category(self):
        return "private" if self.priv.isChecked() else "public"


class FirewallProperties(QDialog):
    """NFUA Firewall with Advanced Security on Local Computer Properties."""

    def __init__(self, look, parent, ctrl):
        super().__init__(parent)
        self.look = look
        self.ctrl = ctrl
        self.setObjectName("fwProperties")
        self.setWindowTitle("NFUA Firewall with Advanced Security on Local Computer Properties")
        px = look.px
        st = ctrl.state
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(8), px(8), px(8), 0)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)
        self.state_box = {}
        self.inbound = {}
        for prof, title in (("private", "Private Profile"), ("public", "Public Profile")):
            w = QWidget()
            w.setObjectName("page")
            g = QVBoxLayout(w)
            g.setContentsMargins(px(12), px(12), px(12), px(12))
            g.addWidget(label("Specify behavior for when a computer is connected to its %s network location." %
                              ("private" if prof == "private" else "public"), wrap=True))
            box = QGroupBox("State")
            bg = QGridLayout(box)
            bg.addWidget(label("Firewall state:"), 0, 0)
            sc = QComboBox()
            sc.setObjectName("state_" + prof)
            sc.addItem("On (recommended)", True)
            sc.addItem("Off", False)
            sc.setCurrentIndex(0 if st.get("enabled") else 1)
            sc.currentIndexChanged.connect(lambda i, p=prof: self.link_state(p, i))
            bg.addWidget(sc, 0, 1)
            bg.addWidget(label("Inbound connections:"), 1, 0)
            ic = QComboBox()
            ic.setObjectName("inbound_" + prof)
            ic.addItem("Block (default)", False)
            ic.addItem("Block all connections", True)
            ic.setCurrentIndex(1 if st.get("block_all", {}).get(prof) else 0)
            bg.addWidget(ic, 1, 1)
            bg.addWidget(label("Outbound connections:"), 2, 0)
            oc = QComboBox()
            oc.addItem({"accept": "Allow (default)", "drop": "Block", "reject": "Block"}.get(
                st.get("defaults", {}).get("outgoing", "accept"), "Allow (default)"))
            oc.setEnabled(False)
            oc.setToolTip("Set in /etc/default/ufw; not changed from here")
            bg.addWidget(oc, 2, 1)
            bg.setColumnStretch(1, 1)
            g.addWidget(box)
            g.addWidget(label("ufw has one switch for every network: the state of both profiles changes together.",
                              "dim", wrap=True))
            g.addStretch(1)
            self.tabs.addTab(w, title)
            self.state_box[prof] = sc
            self.inbound[prof] = ic
        w = QWidget()
        w.setObjectName("page")
        g = QVBoxLayout(w)
        g.setContentsMargins(px(12), px(12), px(12), px(12))
        box = QGroupBox("Logging")
        bg = QGridLayout(box)
        bg.addWidget(label("Log blocked packets (kernel log, [UFW BLOCK]):"), 0, 0)
        self.logging = QComboBox()
        self.logging.setObjectName("logging")
        for lv, t in (("off", "Off"), ("low", "Low (default): blocked packets, rate-limited"),
                      ("medium", "Medium: also invalid and new connections allowed"), ("high", "High"),
                      ("full", "Full: everything, not rate-limited")):
            self.logging.addItem(t, lv)
        self.logging.setCurrentIndex(max(0, self.logging.findData(st.get("logging", "low"))))
        bg.addWidget(self.logging, 0, 1)
        g.addWidget(box)
        g.addWidget(label("Defaults (from /etc/default/ufw): incoming %s, outgoing %s, routed %s. IPv6: %s." % (
            st.get("defaults", {}).get("incoming", "?"), st.get("defaults", {}).get("outgoing", "?"),
            st.get("defaults", {}).get("routed", "?"), "yes" if st.get("ipv6") else "no"), "dim", wrap=True))
        g.addStretch(1)
        self.tabs.addTab(w, "Settings")
        self.strip = Strip(look, (("ok", "OK"), ("cancel", "Cancel")))
        lay.addWidget(self.strip)
        self.strip.buttons["ok"].setIcon(icons.icon("shield_uac", px(16)))
        self.strip.buttons["ok"].setDefault(True)
        gate_tip(self.strip.buttons["ok"], ctrl.gate())
        self.strip.buttons["ok"].clicked.connect(self.accept)
        self.strip.buttons["cancel"].clicked.connect(self.reject)
        self.setMinimumSize(px(500), px(420))

    def link_state(self, prof, i):
        for p, sc in self.state_box.items():
            if p != prof and sc.currentIndex() != i:
                sc.blockSignals(True)
                sc.setCurrentIndex(i)
                sc.blockSignals(False)

    def wanted(self):
        return {"enabled": self.state_box["private"].currentData(),
                "block_all": {p: c.currentData() for p, c in self.inbound.items()},
                "logging": self.logging.currentData()}


class TextView(Base):
    def __init__(self, look, parent, title, text, name="textView"):
        super().__init__(look, parent, title, name, (("close", "Close"),))
        ed = QPlainTextEdit(text)
        ed.setObjectName("ruleset")
        ed.setReadOnly(True)
        self.bl.addWidget(ed)
        self.strip.buttons["close"].clicked.connect(self.accept)
        self.setMinimumSize(look.px(720), look.px(480))


__all__ = ["Message", "TurnOn", "Wizard", "RuleProperties", "AddApp", "AppDetails", "NetworkTypes",
           "NetworkCategory", "FirewallProperties", "TextView", "QScrollArea"]
