"""Properties of a connection profile: the item list (IPv4, IPv6, LLDP), IPv4 / IPv6 properties with Advanced,
the Ethernet link's Configure dialog; every field is checked before anything is applied, then the change goes
through the warning and the keep-or-revert countdown (controller.apply_change)."""
import ipaddress
import re

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFormLayout, QGridLayout, QGroupBox,
                             QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QRadioButton,
                             QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from .. import actions, appicon, ipconf, journal, model
from .. import consts as K
from ..nm import DELETE, NMError
from . import dialogs, look
from .widgets import label

ITEMS = (("ipv4", "Internet Protocol Version 4 (TCP/IPv4)",
          "The common Internet protocol: addresses like 192.0.2.10. Most networks need it."),
         ("ipv6", "Internet Protocol Version 6 (TCP/IPv6)",
          "The newer Internet protocol with longer addresses like 2001:db8::10. Leave it on unless it causes trouble."),
         ("lldp", "Link-Layer Topology Discovery (LLDP)",
          "Listens for what the switch or router at the other end of the cable says about itself (read-only)."))
MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$")
LINK_CHOICES = (("leave", "Leave as the driver sets it"), ("auto", "Auto negotiation"), ("10/half", "10 Mbps Half Duplex"),
                ("10/full", "10 Mbps Full Duplex"), ("100/half", "100 Mbps Half Duplex"), ("100/full", "100 Mbps Full Duplex"),
                ("1000/full", "1 Gbps Full Duplex"), ("2500/full", "2.5 Gbps Full Duplex"), ("5000/full", "5 Gbps Full Duplex"),
                ("10000/full", "10 Gbps Full Duplex"))


class Editor:
    """The profile being edited and the changes collected so far (no widgets)."""

    def __init__(self, ctl, path):
        self.ctl, self.path = ctl, path
        self.prof = ctl.client.profile(path)
        self.forms = {4: ipconf.form_of(model.ip_settings(self.prof, "ipv4"), 4),
                      6: ipconf.form_of(model.ip_settings(self.prof, "ipv6"), 6)}
        self.extra = {}            # {section: {key: value}} from the other controls
        self.validate_after = False

    def device(self):
        return model.device_of_profile(self.ctl.snap, self.path)

    def link_section(self):
        return K.LINK_SECTION.get(self.prof.type)

    def new_raw(self):
        parts = []
        if self.prof.has("ipv4") or self.prof.type in K.LINK_SECTION:
            parts.append(ipconf.changes_of(self.forms[4], 4))
        if self.prof.has("ipv6") or self.prof.type in K.LINK_SECTION:
            parts.append(ipconf.changes_of(self.forms[6], 6))
        parts.append(self.extra)
        return self.prof.changed(ipconf.merge(*parts))

    def plan(self):
        return ipconf.plan(self.prof, self.new_raw(), self.device(), self.ctl.snap)

    def apply(self, parent, done):
        """Warn (red / yellow), then write with the countdown. done(ok) at the end (False = cancelled / failed)."""
        p = self.plan()
        if not p["diff"]:
            done(True)
            return
        if self.ctl.gate:
            dialogs.info(parent, "Read-only", self.ctl.gate)
            done(False)
            return
        raw = self.new_raw()
        title = {"red": "This can cut the network connection", "yellow": "Change the connection in use?"}.get(p["tier"], "")

        def go(ok):
            if not ok:
                done(False)
                return
            self.ctl.apply_change(parent, "Network settings", actions.apply_profile, self.ctl.client, self.ctl.snap,
                                  self.path, raw, self.ctl.keep_seconds, done=done)
        changes = "\n".join("%s: %s → %s" % row for row in ipconf.describe(p["diff"])[:14])
        dialogs.confirm(parent, p["tier"], title, p["why"], "Apply", details="What changes:\n" + changes, then=go)


def _short(v):
    if v is None or v == [] or v == "":
        return "(none)"
    if isinstance(v, list) and v and isinstance(v[0], int):
        from ..nm import u32_to_ip4
        try:
            return ", ".join(u32_to_ip4(x) for x in v)
        except Exception:
            return str(v)
    if isinstance(v, list) and v and isinstance(v[0], dict):
        return ", ".join("%s/%s" % (x.get("address"), x.get("prefix")) for x in v)
    if isinstance(v, list) and v and isinstance(v[0], (bytes, bytearray)):
        try:
            return ", ".join(str(ipaddress.IPv6Address(bytes(x))) for x in v)
        except ValueError:
            return str(v)
    return str(v)


class Field(QWidget):
    """A line edit with its error / warning line under it."""

    def __init__(self, name, placeholder=""):
        QWidget.__init__(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(1)
        self.edit = QLineEdit()
        self.setFocusProxy(self.edit)          # a form label's buddy is this box: its access key reaches the line
        self.edit.setAccessibleName(name)
        self.edit.setPlaceholderText(placeholder)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        self.msg.setVisible(False)
        lay.addWidget(self.edit)
        lay.addWidget(self.msg)

    def text(self):
        return self.edit.text().strip()

    def set(self, text):
        self.edit.setText(text or "")

    def problem(self, text, level):
        self.msg.setText(text or "")
        self.msg.setObjectName("fieldError" if level == "error" else "fieldWarn")
        self.msg.setStyleSheet("")
        self.msg.setVisible(bool(text))
        self.edit.setProperty("bad", "true" if (text and level == "error") else "false")
        self.edit.style().unpolish(self.edit)
        self.edit.style().polish(self.edit)


def classful_mask(addr):
    try:
        first = int(addr.split(".")[0])
    except (ValueError, IndexError):
        return ""
    if 1 <= first <= 126:
        return "255.0.0.0"
    if 128 <= first <= 191:
        return "255.255.0.0"
    if 192 <= first <= 223:
        return "255.255.255.0"
    return ""


class IpDialog(QDialog):
    """Internet Protocol Version 4 / 6 Properties."""

    def __init__(self, editor, fam, parent=None, standalone=False):
        QDialog.__init__(self, parent)
        self.editor, self.fam, self.standalone = editor, fam, standalone
        self.form = dict(editor.forms[fam])
        self.form["addresses"] = list(self.form["addresses"])
        self.form["dns"] = list(self.form["dns"])
        self.setWindowTitle("Internet Protocol Version %d (TCP/IPv%d) Properties" % (fam, fam))
        tabs = QTabWidget()
        gen = QWidget()
        gl = QVBoxLayout(gen)
        gl.addWidget(label("Settings can come from the network automatically. Otherwise enter the values your "
                           "network uses (ask whoever runs the network).", "dim"))
        if self.form.get("method_other"):
            gl.addWidget(label("This connection uses the mode \"%s\" (set elsewhere). Choosing one of the options below "
                               "replaces it." % self.form["method_other"], "fieldWarn"))
        self.r_auto = QRadioButton("&Obtain an IP address automatically" if fam == 4 else "&Obtain an IPv6 address automatically")
        self.r_man = QRadioButton("U&se the following IP address:" if fam == 4 else "U&se the following IPv6 address:")
        g1 = QButtonGroup(self)
        g1.addButton(self.r_auto)
        g1.addButton(self.r_man)
        gl.addWidget(self.r_auto)
        gl.addWidget(self.r_man)
        box = QGroupBox()
        fl = QFormLayout(box)
        self.f_addr = Field("IP address" if fam == 4 else "IPv6 address")
        self.f_mask = Field("Subnet mask" if fam == 4 else "Subnet prefix length")
        self.f_gw = Field("Default gateway")
        fl.addRow("&IP address:" if fam == 4 else "&IPv6 address:", self.f_addr)
        fl.addRow("S&ubnet mask:" if fam == 4 else "S&ubnet prefix length:", self.f_mask)
        fl.addRow("&Default gateway:", self.f_gw)
        for f, lab in ((self.f_addr, 0), (self.f_mask, 1), (self.f_gw, 2)):
            w = fl.itemAt(lab, QFormLayout.ItemRole.LabelRole).widget()
            if w is not None:
                w.setBuddy(f.edit)
        gl.addWidget(box)
        self.r_dauto = QRadioButton("O&btain DNS server address automatically")
        self.r_dman = QRadioButton("Us&e the following DNS server addresses:")
        g2 = QButtonGroup(self)
        g2.addButton(self.r_dauto)
        g2.addButton(self.r_dman)
        gl.addWidget(self.r_dauto)
        gl.addWidget(self.r_dman)
        box2 = QGroupBox()
        f2 = QFormLayout(box2)
        self.f_dns1 = Field("Preferred DNS server")
        self.f_dns2 = Field("Alternate DNS server")
        f2.addRow("&Preferred DNS server:", self.f_dns1)
        f2.addRow("&Alternate DNS server:", self.f_dns2)
        gl.addWidget(box2)
        self.dns_note = label("", "dim")
        gl.addWidget(self.dns_note)
        row = QHBoxLayout()
        self.validate = QCheckBox("Va&lidate settings upon exit")
        row.addWidget(self.validate)
        row.addStretch(1)
        adv = QPushButton("Ad&vanced…")
        adv.clicked.connect(self.advanced)
        row.addWidget(adv)
        gl.addLayout(row)
        tabs.addTab(gen, "General")
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        self.top_error = label("", "fieldError")
        self.top_error.setVisible(False)
        lay.addWidget(self.top_error)
        r2 = QHBoxLayout()
        r2.addStretch(1)
        self.ok = QPushButton("OK")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept_form)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        r2.addWidget(self.ok)
        r2.addWidget(cancel)
        lay.addLayout(r2)
        self.r_auto.toggled.connect(self._enable)
        self.r_dauto.toggled.connect(self._enable)
        self.r_man.clicked.connect(lambda: self.form.update(method_other=""))
        self.r_auto.clicked.connect(lambda: self.form.update(method_other=""))
        self.f_addr.edit.editingFinished.connect(self._mask_hint)
        self.load()
        if editor.ctl.gate:
            self.ok.setEnabled(not standalone)
            self.top_error.setText(editor.ctl.gate)
            self.top_error.setObjectName("dim")
            self.top_error.setVisible(True)

    def load(self):
        f = self.form
        (self.r_auto if f["auto"] else self.r_man).setChecked(True)
        a = f["addresses"][0] if f["addresses"] else ("", 24 if self.fam == 4 else 64)
        self.f_addr.set(a[0] if not f["auto"] else "")
        self.f_mask.set((model.prefix_to_mask(a[1]) if self.fam == 4 else str(a[1])) if (a[0] and not f["auto"]) else "")
        self.f_gw.set(f["gateway"] if not f["auto"] else "")
        (self.r_dauto if f["dns_auto"] else self.r_dman).setChecked(True)
        self.f_dns1.set(f["dns"][0] if len(f["dns"]) > 0 else "")
        self.f_dns2.set(f["dns"][1] if len(f["dns"]) > 1 else "")
        self._enable()

    def _enable(self):
        man = self.r_man.isChecked()
        for w in (self.f_addr, self.f_mask, self.f_gw):
            w.setEnabled(man)
        if man:
            self.r_dman.setChecked(True)          # a fixed address needs fixed DNS servers too
        self.r_dauto.setEnabled(not man)
        dman = self.r_dman.isChecked()
        for w in (self.f_dns1, self.f_dns2):
            w.setEnabled(dman)
        extra = len([d for d in self.form["dns"] if d]) - 2
        more = len(self.form["addresses"]) - 1
        notes = []
        if dman and extra > 0:
            notes.append("%d more DNS server%s in Advanced." % (extra, "" if extra == 1 else "s"))
        if man and more > 0:
            notes.append("%d more address%s in Advanced." % (more, "" if more == 1 else "es"))
        if self.form.get("dns_also_auto") and dman:
            notes.append("The network's own DNS servers are used as well.")
        self.dns_note.setText(" ".join(notes))
        self.dns_note.setVisible(bool(notes))

    def _mask_hint(self):
        if self.fam == 4 and self.f_addr.text() and not self.f_mask.text():
            self.f_mask.set(classful_mask(self.f_addr.text()))
        if self.fam == 6 and self.f_addr.text() and not self.f_mask.text():
            self.f_mask.set("64")

    def collect(self):
        """The form from the fields; (form, field problems that stop here)."""
        f = dict(self.form)
        f["auto"] = self.r_auto.isChecked()
        f["dns_auto"] = self.r_dauto.isChecked() and f["auto"]
        early = []
        if not f["auto"]:
            pfx = None
            try:
                pfx = ipconf.parse_mask(self.f_mask.text()) if self.fam == 4 else ipconf.parse_prefix6(self.f_mask.text())
            except ValueError as e:
                early.append(("prefix0", str(e), "error"))
            rest = list(f["addresses"][1:]) if f["addresses"] else []
            f["addresses"] = [(self.f_addr.text(), pfx if pfx is not None else 0)] + rest
            f["gateway"] = self.f_gw.text()
        if not f["dns_auto"]:
            extra = [d for d in f["dns"][2:] if d]
            f["dns"] = [self.f_dns1.text(), self.f_dns2.text()] + extra
        return f, early

    def show_problems(self, probs):
        fields = {"address0": self.f_addr, "prefix0": self.f_mask, "gateway": self.f_gw, "dns0": self.f_dns1,
                  "dns1": self.f_dns2}
        for f in fields.values():
            f.problem("", "error")
        other = []
        for field, text, level in probs:
            w = fields.get(field)
            if w is not None and not w.msg.text():
                w.problem(text, level)
            elif w is None:
                other.append(text)
        self.top_error.setText("\n".join(other))
        self.top_error.setObjectName("fieldError")
        self.top_error.setVisible(bool(other))
        self.adjustSize()

    def accept_form(self):
        form, early = self.collect()
        probs = early + [p for p in ipconf.check(form, self.fam) if not (early and p[0] == "prefix0")]
        self.show_problems(probs)
        if ipconf.errors(probs):
            return False
        warns = [p for p in probs if p[2] == "warn"]

        def finish(ok):
            if not ok:
                return
            self.editor.forms[self.fam] = form
            self.editor.validate_after = self.validate.isChecked()
            if self.standalone:
                self.ok.setEnabled(False)
                self.editor.apply(self, self._applied)
            else:
                self.accept()
        if warns:
            dialogs.confirm(self, "yellow", "Continue with these settings?", "\n".join(t for _f, t, _l in warns), "Continue",
                            then=finish)
        else:
            finish(True)
        return True

    def _applied(self, ok):
        self.ok.setEnabled(True)
        if ok:
            if self.editor.validate_after:
                d = self.editor.device()
                if d:
                    self.editor.ctl.shell.open_diagnose(d)
            self.accept()

    def advanced(self):
        form, _early = self.collect()
        dlg = AdvancedDialog(form, self.fam, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.form = dlg.form
            self.load()


class ListBox(QWidget):
    """A small editable list (addresses, DNS servers, suffixes) with Add / Edit / Remove / Up / Down."""

    def __init__(self, title, ask, order=False):
        QWidget.__init__(self)
        self.ask = ask
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(QLabel(title))
        row = QHBoxLayout()
        self.list = QListWidget()
        self.list.setObjectName("addrList")
        self.list.setMinimumHeight(90)
        row.addWidget(self.list, 1)
        if order:
            col = QVBoxLayout()
            up, down = QPushButton("↑"), QPushButton("↓")
            up.setAccessibleName("Move up")
            down.setAccessibleName("Move down")
            up.setFixedWidth(30)
            down.setFixedWidth(30)
            up.clicked.connect(lambda: self.move(-1))
            down.clicked.connect(lambda: self.move(1))
            col.addWidget(up)
            col.addWidget(down)
            col.addStretch(1)
            row.addLayout(col)
        lay.addLayout(row)
        b = QHBoxLayout()
        self.add_b, self.edit_b, self.rem_b = QPushButton("&Add…"), QPushButton("&Edit…"), QPushButton("Re&move")
        self.add_b.clicked.connect(self.add)
        self.edit_b.clicked.connect(self.edit)
        self.rem_b.clicked.connect(lambda: self.list.takeItem(self.list.currentRow()))
        for w in (self.add_b, self.edit_b, self.rem_b):
            b.addWidget(w)
        b.addStretch(1)
        lay.addLayout(b)

    def values(self):
        return [self.list.item(i).text() for i in range(self.list.count())]

    def set_values(self, vals):
        self.list.clear()
        for v in vals:
            self.list.addItem(QListWidgetItem(v))

    def add(self):
        v = self.ask(self, "")
        if v:
            self.list.addItem(v)

    def edit(self):
        it = self.list.currentItem()
        if it:
            v = self.ask(self, it.text())
            if v:
                it.setText(v)

    def move(self, step):
        i = self.list.currentRow()
        j = i + step
        if i < 0 or not 0 <= j < self.list.count():
            return
        it = self.list.takeItem(i)
        self.list.insertItem(j, it)
        self.list.setCurrentRow(j)


class AskDialog(QDialog):
    """One value (with a check) for the Advanced lists."""

    def __init__(self, parent, title, text, initial, check):
        QDialog.__init__(self, parent)
        self.setWindowTitle(title)
        self.check = check
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(text))
        self.edit = QLineEdit(initial)
        lay.addWidget(self.edit)
        self.msg = label("", "fieldError")
        lay.addWidget(self.msg)
        row = QHBoxLayout()
        row.addStretch(1)
        ok, cancel = QPushButton("OK"), QPushButton("Cancel")
        ok.setDefault(True)
        ok.clicked.connect(self._ok)
        cancel.clicked.connect(self.reject)
        row.addWidget(ok)
        row.addWidget(cancel)
        lay.addLayout(row)
        self.value = None

    def _ok(self):
        try:
            self.value = self.check(self.edit.text().strip())
        except ValueError as e:
            self.msg.setText(str(e))
            return
        self.accept()


def ask(parent, title, text, initial, check):
    d = AskDialog(parent, title, text, initial, check)
    return d.value if d.exec() == QDialog.DialogCode.Accepted else None


class AdvancedDialog(QDialog):
    def __init__(self, form, fam, parent=None):
        QDialog.__init__(self, parent)
        self.form, self.fam = dict(form), fam
        self.setWindowTitle("Advanced TCP/IP Settings")
        tabs = QTabWidget()
        ipw = QWidget()
        il = QVBoxLayout(ipw)
        self.addrs = ListBox("IP addresses (address/prefix):", self._ask_addr)
        if form["auto"]:
            self.addrs.set_values([])
            il.addWidget(label("Addresses come from the network (automatic). Extra fixed addresses can be added next to it.", "dim"))
        else:
            self.addrs.set_values(["%s/%s" % (a, p) for a, p in form["addresses"] if a])
        il.addWidget(self.addrs)
        gw = QFormLayout()
        self.gw = QLineEdit(form["gateway"] if not form["auto"] else "")
        self.gw.setEnabled(not form["auto"])
        gw.addRow("Default &gateway:", self.gw)
        il.addLayout(gw)
        mrow = QHBoxLayout()
        self.auto_metric = QCheckBox("A&utomatic metric")
        self.metric = QSpinBox()
        self.metric.setRange(0, 999999)
        m = int(form.get("metric", -1)) if str(form.get("metric", -1)).lstrip("-").isdigit() else -1
        self.auto_metric.setChecked(m < 0)
        self.metric.setValue(max(0, m))
        self.metric.setEnabled(m >= 0)
        self.auto_metric.toggled.connect(lambda on: self.metric.setEnabled(not on))
        mrow.addWidget(self.auto_metric)
        metric_label = QLabel("Interface &metric:")
        metric_label.setBuddy(self.metric)           # the access key had no field (a dead Alt+M)
        mrow.addWidget(metric_label)
        mrow.addWidget(self.metric)
        mrow.addStretch(1)
        il.addLayout(mrow)
        tabs.addTab(ipw, "IP Settings")
        dw = QWidget()
        dl = QVBoxLayout(dw)
        self.dns = ListBox("DNS server addresses, in order of use:", self._ask_dns, order=True)
        self.dns.set_values([d for d in form["dns"] if d] if not form["dns_auto"] else [])
        dl.addWidget(self.dns)
        self.dns_auto = QCheckBox("Use the DNS servers the network gives as well")
        self.dns_auto.setChecked(bool(form.get("dns_auto") or form.get("dns_also_auto")))
        self.dns_auto.setEnabled(form["auto"])
        dl.addWidget(self.dns_auto)
        self.search = ListBox("DNS suffixes to append (in order):", self._ask_suffix, order=True)
        self.search.set_values(form.get("search", []))
        dl.addWidget(self.search)
        tabs.addTab(dw, "DNS")
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        self.err = label("", "fieldError")
        lay.addWidget(self.err)
        row = QHBoxLayout()
        row.addStretch(1)
        ok, cancel = QPushButton("OK"), QPushButton("Cancel")
        ok.setDefault(True)
        ok.clicked.connect(self._ok)
        cancel.clicked.connect(self.reject)
        row.addWidget(ok)
        row.addWidget(cancel)
        lay.addLayout(row)
        self.resize(460, 420)

    def _ask_addr(self, parent, initial):
        def check(text):
            if "/" not in text:
                raise ValueError("Write the address with its prefix, for example %s" % (
                    "192.0.2.10/24" if self.fam == 4 else "2001:db8::10/64"))
            a, p = text.split("/", 1)
            ipconf.check_address(a, self.fam)
            p = ipconf.parse_mask(p) if self.fam == 4 else ipconf.parse_prefix6(p)
            return "%s/%d" % (ipaddress.ip_address(a.strip()), p)
        return ask(parent, "TCP/IP Address", "IP address and prefix (address/prefix):", initial, check)

    def _ask_dns(self, parent, initial):
        return ask(parent, "TCP/IP DNS Server", "DNS server:", initial,
                   lambda t: str(ipconf.check_address(t, self.fam, "DNS server")))

    def _ask_suffix(self, parent, initial):
        def check(t):
            f = {"auto": True, "dns_auto": True, "search": [t], "metric": -1, "enabled": True}
            bad = ipconf.errors(ipconf.check(f, self.fam))
            if bad or not t:
                raise ValueError(bad[0][1] if bad else "Enter a suffix.")
            return t.rstrip(".")
        return ask(parent, "TCP/IP Domain Suffix", "Domain suffix:", initial, check)

    def _ok(self):
        f = self.form
        addrs = []
        for v in self.addrs.values():
            a, p = v.split("/", 1)
            addrs.append((a, int(p)))
        if not f["auto"]:
            f["addresses"] = addrs
            f["gateway"] = self.gw.text().strip()
        elif addrs:
            f["addresses"] = addrs
        f["metric"] = -1 if self.auto_metric.isChecked() else self.metric.value()
        dns = self.dns.values()
        if dns:
            f["dns_auto"] = False
            f["dns"] = dns
            f["dns_also_auto"] = bool(f["auto"] and self.dns_auto.isChecked())
        else:
            f["dns_auto"] = True if f["auto"] else False
            f["dns"] = []
        f["search"] = self.search.values()
        probs = ipconf.errors(ipconf.check(f, self.fam))
        if probs:
            self.err.setText("\n".join(t for _f, t, _l in probs))
            return
        self.accept()


class ConfigureDialog(QDialog):
    """The wired link: speed and duplex, wake on magic packet, MTU, network address override."""

    def __init__(self, editor, parent=None):
        QDialog.__init__(self, parent)
        self.editor = editor
        sec = editor.link_section()
        self.sec = sec
        p = editor.prof
        self.setWindowTitle("%s link settings" % (editor.prof.id))
        lay = QVBoxLayout(self)
        g = QGridLayout()
        row = 0
        self.speed = QComboBox()
        if sec == "802-3-ethernet":
            for key, text in LINK_CHOICES:
                self.speed.addItem(text, key)
            an = p.get(sec, "auto-negotiate", False)
            sp, dx = p.get(sec, "speed", 0) or 0, p.get(sec, "duplex", "") or ""
            cur = "auto" if an else ("%d/%s" % (sp, dx) if sp and dx else "leave")
            i = self.speed.findData(cur)
            self.speed.setCurrentIndex(i if i >= 0 else 0)
            g.addWidget(QLabel("&Speed && Duplex:"), row, 0)
            g.itemAtPosition(row, 0).widget().setBuddy(self.speed)
            g.addWidget(self.speed, row, 1)
            row += 1
            self.wol = QCheckBox("Wake on &magic packet")
            w = int(p.get(sec, "wake-on-lan", K.WOL_DEFAULT) or 0)
            self.wol.setChecked(bool(w & K.WOL_MAGIC))
            self.wol_was = w
            g.addWidget(self.wol, row, 0, 1, 2)
            row += 1
        self.mtu = QSpinBox()
        self.mtu.setRange(0, 65535)
        self.mtu.setSpecialValueText("Automatic")
        self.mtu.setValue(int(p.get(sec, "mtu", 0) or 0))
        g.addWidget(QLabel("M&TU (bytes):"), row, 0)
        g.itemAtPosition(row, 0).widget().setBuddy(self.mtu)
        g.addWidget(self.mtu, row, 1)
        row += 1
        self.mac = QLineEdit(p.get(sec, "cloned-mac-address", "") or "")
        self.mac.setPlaceholderText("Not present (use the adapter's own)")
        g.addWidget(QLabel("&Network address:"), row, 0)
        g.itemAtPosition(row, 0).widget().setBuddy(self.mac)
        g.addWidget(self.mac, row, 1)
        lay.addLayout(g)
        lay.addWidget(label("A wrong speed or duplex setting can stop the link from working: the countdown after OK "
                            "puts the old settings back if nothing answers.", "dim"))
        self.err = label("", "fieldError")
        lay.addWidget(self.err)
        r2 = QHBoxLayout()
        r2.addStretch(1)
        ok, cancel = QPushButton("OK"), QPushButton("Cancel")
        ok.setDefault(True)
        ok.clicked.connect(self._ok)
        cancel.clicked.connect(self.reject)
        r2.addWidget(ok)
        r2.addWidget(cancel)
        lay.addLayout(r2)

    def _ok(self):
        sec = self.sec
        ch = {}
        m = self.mtu.value()
        if m and not 68 <= m <= 65535:
            self.err.setText("The MTU is 68 to 65535 bytes (0 = automatic).")
            return
        mac = self.mac.text().strip()
        if mac and mac.lower() not in ("permanent", "preserve", "random", "stable") and not MAC_RE.match(mac):
            self.err.setText("A network address is six pairs of hexadecimal digits, like 02:00:00:12:34:56.")
            return
        p = self.editor.prof
        if m != int(p.get(sec, "mtu", 0) or 0):
            ch["mtu"] = m
        if mac != (p.get(sec, "cloned-mac-address", "") or ""):
            ch["cloned-mac-address"] = mac.replace("-", ":") if mac else DELETE
        if sec == "802-3-ethernet":
            key = self.speed.currentData()
            an = p.get(sec, "auto-negotiate", False)
            cur = "auto" if an else ("%d/%s" % (p.get(sec, "speed", 0) or 0, p.get(sec, "duplex", "") or "")
                                     if p.get(sec, "speed") and p.get(sec, "duplex") else "leave")
            if key != cur:
                if key == "leave":
                    ch.update({"auto-negotiate": False, "speed": 0, "duplex": DELETE})
                elif key == "auto":
                    ch.update({"auto-negotiate": True, "speed": 0, "duplex": DELETE})
                else:
                    sp, dx = key.split("/")
                    ch.update({"auto-negotiate": False, "speed": int(sp), "duplex": dx})
            w = self.wol_was
            nw = (w | K.WOL_MAGIC) if self.wol.isChecked() else (w & ~K.WOL_MAGIC)
            if self.wol.isChecked() and w & K.WOL_DEFAULT:
                nw = K.WOL_MAGIC
            if not self.wol.isChecked() and nw in (0, K.WOL_DEFAULT) and w == K.WOL_MAGIC:
                nw = K.WOL_IGNORE
            if nw != w:
                ch["wake-on-lan"] = nw
        if ch:
            self.editor.extra.setdefault(sec, {}).update(ch)
        self.accept()


class PropertiesDialog(QDialog):
    def __init__(self, shell, path, parent=None):
        QDialog.__init__(self, parent)
        self.shell, self.ctl = shell, shell.ctl
        self.editor = Editor(self.ctl, path)
        e = self.editor
        self.setWindowTitle("%s Properties" % e.prof.id)
        self.setWindowIcon(appicon.icon())
        tabs = QTabWidget()
        nw = QWidget()
        nl = QVBoxLayout(nw)
        nl.addWidget(QLabel("Connect using:"))
        dev = e.device()
        crow = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(look.pixmap(look.adapter_slot(dev) if dev else "network.adapter-other", 32, "text"))
        crow.addWidget(ic)
        self.using = QLabel(look.amp((dev.get("description") or dev["iface"]) + ("  (%s)" % dev["iface"] if dev.get("description") else "")
                            if dev else (e.prof.get("connection", "interface-name", "") or "any matching adapter")))
        crow.addWidget(self.using, 1)
        nl.addLayout(crow)
        crow2 = QHBoxLayout()
        crow2.addStretch(1)
        self.configure = QPushButton("&Configure…")
        self.configure.clicked.connect(lambda: ConfigureDialog(e, self).exec())
        self.configure.setVisible(e.link_section() is not None)
        crow2.addWidget(self.configure)
        nl.addLayout(crow2)
        nl.addWidget(QLabel("This connection uses the following items:"))
        self.items = QListWidget()
        self.items.setObjectName("items")
        self.items.setMinimumHeight(110)
        for key, text, _desc in ITEMS:
            if key == "lldp" and e.prof.type != "802-3-ethernet":
                continue
            it = QListWidgetItem(text)
            it.setData(Qt.ItemDataRole.UserRole, key)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            on = {"ipv4": e.forms[4]["enabled"], "ipv6": e.forms[6]["enabled"],
                  "lldp": int(e.prof.get("connection", "lldp", -1) or -1) == 1}[key]
            it.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            self.items.addItem(it)
        self.items.currentRowChanged.connect(self._item)
        self.items.itemChanged.connect(self._ticked)
        self.items.itemDoubleClicked.connect(lambda _i: self._item_props())
        nl.addWidget(self.items)
        brow = QHBoxLayout()
        brow.addStretch(1)
        self.item_props = QPushButton("P&roperties")
        self.item_props.clicked.connect(self._item_props)
        brow.addWidget(self.item_props)
        nl.addLayout(brow)
        box = QGroupBox("Description")
        bl = QVBoxLayout(box)
        self.desc = label("", None)
        bl.addWidget(self.desc)
        nl.addWidget(box)
        self.auto = QCheckBox("Connect &automatically")
        self.auto.setChecked(bool(e.prof.get("connection", "autoconnect", True)))
        self.metered = QCheckBox("Set as &metered connection")
        self.metered.setChecked(int(e.prof.get("connection", "metered", 0) or 0) in (K.METERED_YES, K.METERED_GUESS_YES))
        nl.addWidget(self.auto)
        nl.addWidget(self.metered)
        self.restore = QPushButton("Restore &previous settings…")
        self.restore.setObjectName("linkButton")
        self.restore.clicked.connect(self._restore)
        self.restore.setVisible(bool(journal.backups(e.prof.uuid)))
        nl.addWidget(self.restore)
        tabs.addTab(nw, "Networking")
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        self.note = label(self.ctl.gate or "", "dim")
        self.note.setVisible(bool(self.ctl.gate))
        lay.addWidget(self.note)
        r = QHBoxLayout()
        r.addStretch(1)
        self.ok = QPushButton("OK")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self._ok)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        r.addWidget(self.ok)
        r.addWidget(cancel)
        lay.addLayout(r)
        self.ok.setEnabled(self.ctl.gate is None)
        self.items.setCurrentRow(0)
        self.resize(420, 520)

    def _key(self):
        it = self.items.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def _item(self, _row):
        k = self._key()
        self.desc.setText(next((d for key, _t, d in ITEMS if key == k), ""))
        self.item_props.setEnabled(k in ("ipv4", "ipv6"))

    def _ticked(self, it):
        k = it.data(Qt.ItemDataRole.UserRole)
        on = it.checkState() == Qt.CheckState.Checked
        if k == "ipv4":
            self.editor.forms[4]["enabled"] = on
        elif k == "ipv6":
            self.editor.forms[6]["enabled"] = on

    def _item_props(self):
        k = self._key()
        if k in ("ipv4", "ipv6"):
            IpDialog(self.editor, 4 if k == "ipv4" else 6, self).exec()

    def collect(self):
        e = self.editor
        c = e.extra.setdefault("connection", {})
        auto = self.auto.isChecked()
        if auto != bool(e.prof.get("connection", "autoconnect", True)):
            c["autoconnect"] = auto
        was_m = int(e.prof.get("connection", "metered", 0) or 0) in (K.METERED_YES, K.METERED_GUESS_YES)
        if self.metered.isChecked() != was_m:
            c["metered"] = K.METERED_YES if self.metered.isChecked() else K.METERED_NO
        for i in range(self.items.count()):
            it = self.items.item(i)
            if it.data(Qt.ItemDataRole.UserRole) == "lldp":
                on = it.checkState() == Qt.CheckState.Checked
                if on != (int(e.prof.get("connection", "lldp", -1) or -1) == 1):
                    c["lldp"] = 1 if on else 0
        if not c:
            e.extra.pop("connection", None)

    def _ok(self):
        self.collect()
        for fam in (4, 6):
            bad = ipconf.errors(ipconf.check(self.editor.forms[fam], fam))
            if bad:
                dialogs.info(self, "IPv%d settings" % fam, bad[0][1])
                return
        self.ok.setEnabled(False)

        def done(ok):
            self.ok.setEnabled(True)
            if ok:
                if self.editor.validate_after:
                    d = self.editor.device()
                    if d:
                        self.shell.open_diagnose(d)
                self.accept()
        self.editor.apply(self, done)

    def _restore(self):
        e = self.editor
        b = journal.backups(e.prof.uuid)
        if not b:
            return
        path, when = b[0]
        from nfua_common import fmt
        dev = e.device()
        tier = "red" if (dev and dev.get("connection") == e.path and dev.get("primary")) else "none"
        dialogs.confirm(self, tier if tier == "red" else "yellow", "Restore the settings saved on %s?" % fmt.datetime(when),
                        "The connection's settings go back to the copy saved before the last change. The current "
                        "settings are saved as a copy first.", "Restore",
                        then=lambda ok: ok and self._restore_go(path))

    def _restore_go(self, path):
        e = self.editor
        old = journal.load_backup(path, e.path)
        self.ctl.apply_change(self, "Restore previous settings", actions.apply_profile, self.ctl.client, self.ctl.snap,
                              e.path, old.raw, self.ctl.keep_seconds, done=lambda ok: ok and self.reject())


__all__ = ["PropertiesDialog", "IpDialog", "Editor", "NMError"]
