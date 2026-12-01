"""NFUA Firewall with Advanced Security (wf.msc): the console tree (root overview,
Inbound Rules, Outbound Rules, Monitoring > Firewall), the rule lists in classic columns, the
Actions pane, filters, New Rule, Properties, Enable / Disable / Delete, Export List, Export /
Import Policy, Restore Default Policy and the firewall's Properties."""

import json
import os

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QAction, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QMainWindow, QMenu, QPushButton,
                             QScrollArea, QSplitter, QStackedWidget, QToolBar, QToolButton, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget)

import dialogs
import icons
import look as looks
import model
from dialogs import label
from nfua_common.qt import about, filedialog     # Export / Import: the shell's own dialog (portal), Qt's as fallback

ROLE = Qt.ItemDataRole.UserRole
TITLE = "NFUA Firewall with Advanced Security"
ROOT_TEXT = "NFUA Firewall with Advanced Security on Local Computer"
NODES = (("root", ROOT_TEXT, "app", None), ("in", "Inbound Rules", "inbound", "root"),
         ("out", "Outbound Rules", "outbound", "root"), ("monitoring", "Monitoring", "monitor", "root"),
         ("monitor_fw", "Firewall", "wall", "monitoring"))
COLUMNS = (("name", "Name", 230), ("group", "Group", 150), ("profile", "Profile", 70), ("enabled", "Enabled", 60),
           ("action", "Action", 90), ("program", "Program", 120), ("local_address", "Local Address", 100),
           ("remote_address", "Remote Address", 110), ("protocol", "Protocol", 70), ("local_port", "Local Port", 80),
           ("remote_port", "Remote Port", 80), ("interface", "Interface", 70))


class SortItem(QTreeWidgetItem):
    def __lt__(self, other):
        col = self.treeWidget().sortColumn() if self.treeWidget() else 0
        a, b = self.text(col).lower(), other.text(col).lower()
        return (a, self.text(0).lower()) < (b, other.text(0).lower())


class ActionsPane(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("actionsPane")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(0)
        t = QLabel("Actions")
        t.setObjectName("actionsTitle")
        self.lay.addWidget(t)
        self.body = QVBoxLayout()
        self.body.setSpacing(0)
        self.lay.addLayout(self.body)
        self.lay.addStretch(1)
        self.collapsed = set()
        self.rows = {}

    def set_sections(self, sections):
        while self.body.count():
            w = self.body.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.rows = {}
        px = self.win.look.px
        for title, items in sections:
            # X3: a section is titled with the selected rule's own name ("A & B" stays text)
            h = QPushButton(("\u25b8  " if title in self.collapsed else "\u25be  ") + title.replace("&", "&&"))
            h.setObjectName("sectionHead")
            h.setFlat(True)
            h.clicked.connect(lambda _c=False, t=title: self._toggle(t))
            self.body.addWidget(h)
            if title in self.collapsed:
                continue
            for key, text, icon_name, enabled in items:
                b = QToolButton()
                b.setObjectName("action")
                b.setProperty("key", key)
                b.setText(text)
                if icon_name:
                    b.setIcon(icons.icon(icon_name, px(16)))
                b.setIconSize(QSize(px(16), px(16)))
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
                b.setSizePolicy(b.sizePolicy().horizontalPolicy().Expanding, b.sizePolicy().verticalPolicy())
                b.setEnabled(enabled)
                b.setAutoRaise(True)
                b.clicked.connect(lambda _c=False, k=key, btn=b: self.win.do_action(k, btn))
                self.body.addWidget(b)
                self.rows[key] = b

    def _toggle(self, title):
        self.collapsed ^= {title}
        self.win.update_actions()


class Advanced(QMainWindow):
    def __init__(self, look, ctrl, app):
        super().__init__()
        self.look = look
        self.ctrl = ctrl
        self.app = app
        self.node = "root"
        self.setObjectName("advanced")
        self.setWindowTitle(TITLE)
        self.filters = dict({"profile": "", "state": "", "group": ""}, **(app.cfg.data.get("filters") or {}))
        self.build()
        ctrl.changed.connect(self.fill)
        ctrl.busy.connect(self.show_busy)

    # ---------------------------------------------------------------- UI
    def build(self):
        px = self.look.px
        a = self.acts = {}

        def act(key, text, slot=None, shortcut=None, icon=None, checkable=False):
            x = QAction(text, self)
            if slot:
                x.triggered.connect(slot)
            if shortcut:
                x.setShortcut(QKeySequence(shortcut))
            if icon:
                x.setIcon(icons.icon(icon, px(16)))
                x.setData(icon)
            x.setCheckable(checkable)
            a[key] = x
            return x

        act("exit", "E&xit", self.close)
        act("new", "&New Rule...", lambda: self.do_action("new"), icon="new")
        act("enable", "&Enable Rule", lambda: self.do_action("enable"), icon="enable")
        act("disable", "Disa&ble Rule", lambda: self.do_action("disable"), icon="disable")
        act("delete", "&Delete", lambda: self.do_action("delete"), icon="delete")
        act("properties", "P&roperties", lambda: self.do_action("properties"), icon="properties")
        act("refresh", "Re&fresh", self.ctrl.refresh, icon="refresh")
        act("export_list", "Export &List...", lambda: self.do_action("export_list"), icon="export")
        act("import_policy", "&Import Policy...", lambda: self.do_action("import_policy"), icon="import")
        act("export_policy", "E&xport Policy...", lambda: self.do_action("export_policy"), icon="export")
        act("restore", "Restore &Default Policy", lambda: self.do_action("restore"), icon="restore")
        act("help", "&Help Topics", self.about, icon="help")
        act("about", "&About NFUA Firewall", self.about)
        act("back", "Back", icon="back")
        act("forward", "Forward", icon="forward")
        a["back"].setEnabled(False)
        a["forward"].setEnabled(False)
        act("tree", "Show/Hide Console Tree", self.toggle_tree, icon="tree", checkable=True)
        act("pane", "&Action Pane", lambda c: self.set_actions_pane(c), icon="pane", checkable=True)
        a["tree"].setChecked(True)
        a["pane"].setChecked(bool(self.app.cfg.data.get("actions_pane", True)))
        mb = self.menuBar()
        m = mb.addMenu("&File")
        m.addAction(a["exit"])
        self.action_menu = mb.addMenu("&Action")
        self.action_menu.aboutToShow.connect(lambda: self.fill_menu(self.action_menu))
        m = mb.addMenu("&View")
        m.addAction(a["pane"])
        m.addAction(a["tree"])
        tm = m.addMenu("&Theme")
        for k, t in (("follow", "&Follow the Shell"), ("dark", "&Dark"), ("light", "&Light")):
            x = act("theme_" + k, t, lambda _c=False, k=k: self.app.set_theme(k), checkable=True)
            tm.addAction(x)
        m.addSeparator()
        m.addAction(a["refresh"])
        m = mb.addMenu("&Help")
        m.addAction(a["help"])
        m.addSeparator()
        m.addAction(a["about"])
        self.sync_checks()

        tb = QToolBar("Standard")
        tb.setObjectName("toolbar")
        tb.setMovable(False)
        tb.setIconSize(QSize(px(16), px(16)))
        for k in ("back", "forward", None, "tree", "properties", "refresh", "export_list", None, "help", "pane"):
            if k is None:
                tb.addSeparator()
            else:
                tb.addAction(a[k])
        self.addToolBar(tb)

        central = QWidget()
        central.setObjectName("central")
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        self.busy_bar = QWidget()
        self.busy_bar.setObjectName("cpBusy")
        bb = QHBoxLayout(self.busy_bar)
        bb.setContentsMargins(px(10), px(4), px(10), px(4))
        self.busy_icon = QLabel()
        self.busy_icon.setPixmap(icons.pixmap("shield_uac", px(16)))
        bb.addWidget(self.busy_icon)
        self.busy_text = label("", "cpBusyText", wrap=True)
        bb.addWidget(self.busy_text, 1)
        self.busy_bar.hide()
        cl.addWidget(self.busy_bar)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(max(1, px(1)))
        cl.addWidget(self.split, 1)
        self.setCentralWidget(central)

        self.nav = QTreeWidget()
        self.nav.setObjectName("nav")
        self.nav.setHeaderHidden(True)
        self.nav.setIconSize(QSize(px(16), px(16)))
        self.nav.setIndentation(px(19))
        self.nav_items = {}
        for key, text, icon, parent in NODES:
            it = QTreeWidgetItem(self.nav_items[parent] if parent else self.nav, [text])
            it.setData(0, ROLE, key)
            it.setIcon(0, icons.icon(icon, px(16)))
            self.nav_items[key] = it
        self.nav.expandAll()
        self.nav.currentItemChanged.connect(self._nav_changed)
        self.split.addWidget(self.nav)

        self.middle = QWidget()
        self.middle.setObjectName("middle")
        ml = QVBoxLayout(self.middle)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(0)
        self.head = QLabel()
        self.head.setObjectName("paneTitle")
        ml.addWidget(self.head)
        self.stack = QStackedWidget()
        ml.addWidget(self.stack, 1)
        self.overview = QScrollArea()
        self.overview.setObjectName("overviewScroll")
        self.overview.setWidgetResizable(True)
        self.overview.setFrameShape(QScrollArea.Shape.NoFrame)
        self.stack.addWidget(self.overview)
        self.list = QTreeWidget()
        self.list.setObjectName("rules")
        self.list.setRootIsDecorated(False)
        self.list.setHeaderLabels([c[1] for c in COLUMNS])
        self.list.setIconSize(QSize(px(16), px(16)))
        self.list.setSortingEnabled(True)
        self.list.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setAllColumnsShowFocus(True)
        self.list.itemSelectionChanged.connect(self.update_actions)
        self.list.itemDoubleClicked.connect(lambda *_: self.do_action("properties"))
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._list_menu)
        for i, c in enumerate(COLUMNS):
            self.list.setColumnWidth(i, px(c[2]))
        self.stack.addWidget(self.list)
        self.split.addWidget(self.middle)

        self.pane = ActionsPane(self)
        self.pane_scroll = QScrollArea()
        self.pane_scroll.setWidgetResizable(True)
        self.pane_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.pane_scroll.setWidget(self.pane)
        self.split.addWidget(self.pane_scroll)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setStretchFactor(2, 0)
        self.split.setSizes([px(250), px(830), px(210)])
        self.pane_scroll.setVisible(a["pane"].isChecked())
        for seq, fn in (("Return", lambda: self.do_action("properties")), ("Delete", lambda: self.do_action("delete"))):
            sc = QShortcut(QKeySequence(seq), self.list)
            sc.setContext(Qt.ShortcutContext.WidgetShortcut)
            sc.activated.connect(fn)
        QShortcut(QKeySequence("F5"), self).activated.connect(self.ctrl.refresh)
        self.nav.setCurrentItem(self.nav_items["root"])

    def sync_checks(self):
        cur = self.app.cfg.data.get("theme", "follow")
        for k in ("follow", "dark", "light"):
            self.acts["theme_" + k].setChecked(k == cur)

    def restyle_glyphs(self):
        px = self.look.px
        for x in self.acts.values():
            if x.data():
                x.setIcon(icons.icon(x.data(), px(16)))
        for key, text, icon, parent in NODES:
            self.nav_items[key].setIcon(0, icons.icon(icon, px(16)))
        self.busy_icon.setPixmap(icons.pixmap("shield_uac", px(16)))
        self.sync_checks()
        self.fill()

    def show_busy(self, title):
        if title:
            self.busy_text.setText("%s: waiting for your permission (an administrator password prompt)\u2026" % title)
            self.busy_bar.show()
        else:
            self.busy_bar.hide()

    def toggle_tree(self, on):
        self.nav.setVisible(on)

    def set_actions_pane(self, on, save=True):
        self.pane_scroll.setVisible(bool(on))
        self.acts["pane"].setChecked(bool(on))
        if save:
            self.app.cfg.set("actions_pane", bool(on))

    # ---------------------------------------------------------------- content
    def _nav_changed(self, cur, _prev):
        if cur is None:
            return
        self.node = cur.data(0, ROLE)
        self.fill()

    def select_node(self, key):
        self.nav.setCurrentItem(self.nav_items[key])

    def fill(self):
        st = self.ctrl.state
        if self.node in ("in", "out"):
            self.head.setText({"in": "Inbound Rules", "out": "Outbound Rules"}[self.node] + self.filter_text())
            self.fill_rules()
            self.stack.setCurrentWidget(self.list)
        elif self.node == "monitor_fw":
            self.head.setText("Firewall")
            self.fill_active()
            self.stack.setCurrentWidget(self.list)
        else:
            self.head.setText(ROOT_TEXT if self.node == "root" else "Monitoring")
            self.overview.setWidget(self.build_overview(st))
            self.stack.setCurrentWidget(self.overview)
        self.update_actions()

    def filter_text(self):
        parts = []
        if self.filters.get("profile"):
            parts.append("Filtered by: %s profile" % model.PROFILE_WORDS[self.filters["profile"]])
        if self.filters.get("state"):
            parts.append("Filtered by: %s" % self.filters["state"].capitalize())
        if self.filters.get("group"):
            parts.append("Filtered by: %s" % self.filters["group"])
        return ("    " + "; ".join(parts)) if parts else ""

    def visible_rows(self):
        out = []
        for r in model.rows(self.ctrl.state, self.node):
            f = self.filters
            if f.get("profile") and r["profile"] not in ("All", model.PROFILE_WORDS[f["profile"]]):
                continue
            if f.get("state") == "enabled" and r["enabled"] != "Yes":
                continue
            if f.get("state") == "disabled" and r["enabled"] != "No":
                continue
            if f.get("group") and r["group"] != f["group"]:
                continue
            out.append(r)
        return out

    def fill_rules(self):
        px = self.look.px
        keep = {it.data(0, ROLE) for it in self.list.selectedItems()}
        self.list.setHeaderLabels([c[1] for c in COLUMNS])
        self.list.setSortingEnabled(False)
        self.list.clear()
        self.rows_by_id = {}
        for r in self.visible_rows():
            it = SortItem(self.list, [r[k] for k, _t, _w in COLUMNS])
            it.setData(0, ROLE, r["id"])
            on = r["enabled"] == "Yes"
            it.setIcon(0, icons.icon(r["kind"] + ("" if on else "_off"), px(16)))
            tip = r["note"] or ""
            if r["origin"] == "ufw":
                tip = ("Made with the ufw command. " + tip).strip()
            if tip:
                it.setToolTip(0, tip)
            if r["status"] in ("missing", "stale", "waiting"):
                it.setText(3, "Yes (%s)" % {"missing": "missing", "stale": "re-apply", "waiting": "no network"}[r["status"]])
            self.rows_by_id[r["id"]] = r
            if r["id"] in keep:
                it.setSelected(True)
        self.list.setSortingEnabled(True)
        if self.ctrl.state.get("rules") is None:
            it = QTreeWidgetItem(self.list, ["(%s)" % (self.ctrl.state.get("note") or "rules not readable")])
            it.setFlags(Qt.ItemFlag.NoItemFlags)

    def fill_active(self):
        px = self.look.px
        self.list.setSortingEnabled(False)
        self.list.clear()
        self.rows_by_id = {}
        self.list.setHeaderLabels(["Name", "Direction", "Profile", "Action", "Protocol", "Local Port", "Remote Address",
                                   "Remote Port", "Program", "Interface", "", ""])
        rows = [dict(r, direction="Inbound") for r in model.rows(self.ctrl.state, "in")]
        rows += [dict(r, direction="Outbound") for r in model.rows(self.ctrl.state, "out")]
        on = self.ctrl.state.get("enabled")
        for r in rows:
            if r["enabled"] != "Yes" or r["status"] not in ("active",):
                continue
            it = SortItem(self.list, [r["name"], r["direction"], r["profile"], r["action"], r["protocol"],
                                      r["local_port"], r["remote_address"], r["remote_port"], r["program"],
                                      r["interface"], "", ""])
            it.setData(0, ROLE, r["id"])
            it.setIcon(0, icons.icon(r["kind"] + ("" if on else "_off"), px(16)))
            self.rows_by_id[r["id"]] = r
        self.list.setSortingEnabled(True)

    def build_overview(self, st):
        px = self.look.px
        w = QWidget()
        w.setObjectName("overview")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(px(14), px(12), px(14), px(12))
        lay.setSpacing(px(8))
        on = bool(st.get("enabled"))
        nets = st.get("networks", [])
        cats = st.get("categories", {})
        if self.node == "root":
            lay.addWidget(label("NFUA Firewall with Advanced Security provides network security for this "
                                "computer (ufw %s)." % ("rules read through the firewall service" if st.get("service")
                                                         else "\u2014 the firewall service is not installed"), "ovText",
                                wrap=True))
        lay.addWidget(label("Overview" if self.node == "root" else "Firewall State", "ovHead"))
        for prof, title in (("private", "Private Profile"), ("public", "Public Profile")):
            active = [n["name"] for n in nets if cats.get(n["name"], "public") == prof and n.get("state") == "up"]
            box = QWidget()
            box.setObjectName("ovBox")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 0, 0, px(6))
            bl.addWidget(label("%s%s" % (title, " is Active" if active else ""), "ovBoxHead"))
            items = [("shield_on" if on else "shield_off", "NFUA Firewall is %s." % ("on" if on else "off"))]
            if st.get("block_all", {}).get(prof):
                items.append(("block", "All inbound connections are blocked, including those that match a rule."))
            else:
                items.append(("block", "Inbound connections that do not match a rule are blocked."
                              if st.get("defaults", {}).get("incoming") != "accept" else
                              "Inbound connections that do not match a rule are allowed."))
            items.append(("allow" if st.get("defaults", {}).get("outgoing") == "accept" else "block",
                          "Outbound connections that do not match a rule are %s." % (
                              "allowed" if st.get("defaults", {}).get("outgoing") == "accept" else "blocked")))
            items.append(("lan", "Networks: %s" % (", ".join(active) or "none connected")))
            for icon, text in items:
                row = QHBoxLayout()
                row.setContentsMargins(px(10), 0, px(6), 0)
                ic = QLabel()
                ic.setPixmap(icons.pixmap(icon, px(16)))
                row.addWidget(ic)
                row.addWidget(label(text, "ovText", wrap=True), 1)
                bl.addLayout(row)
            lay.addWidget(box)
        if self.node == "root":
            pl = label('<a href="props" style="color:%s">NFUA Firewall Properties</a>' % looks.C["link"],
                       "ovLink", rich=True)
            pl.linkActivated.connect(lambda _h: self.do_action("fw_properties"))
            lay.addWidget(pl)
            lay.addWidget(label("Getting Started", "ovHead"))
            lay.addWidget(label("View and create firewall rules", "ovText"))
            lay.addWidget(label("Create firewall rules to allow or block connections to specified programs or ports. "
                                "You can also allow a connection only from some computers. Block rules win over allow "
                                "rules.", "ovText", wrap=True))
            for key, text in (("in", "Inbound Rules"), ("out", "Outbound Rules"), ("monitoring", "Monitoring")):
                ll = label('<a href="%s" style="color:%s">%s</a>' % (key, looks.C["link"], text), "ovLink", rich=True)
                ll.linkActivated.connect(self.select_node)
                lay.addWidget(ll)
        else:
            lay.addWidget(label("General Settings", "ovHead"))
            lay.addWidget(label("Logging: %s (kernel log, lines [UFW BLOCK]: Event Viewer, or journalctl -k)." %
                                st.get("logging"), "ovText", wrap=True))
            lay.addWidget(label("Defaults (/etc/default/ufw): incoming %s, outgoing %s, routed %s; IPv6 %s." % (
                st.get("defaults", {}).get("incoming"), st.get("defaults", {}).get("outgoing"),
                st.get("defaults", {}).get("routed"), "on" if st.get("ipv6") else "off"), "ovText", wrap=True))
            n_active = len([r for r in (st.get("rules") or []) if r.get("enabled") and r.get("status") == "active"])
            lay.addWidget(label("Active rules: %d (plus %d built-in Core Networking rules)." % (
                n_active, len(st.get("builtin", []))), "ovText"))
            rl = label('<a href="ruleset" style="color:%s">Show the current ruleset (ufw status verbose, show added, '
                       'show raw)</a>' % looks.C["link"], "ovLink", rich=True)
            rl.linkActivated.connect(lambda _h: self.do_action("ruleset"))
            lay.addWidget(rl)
        lay.addStretch(1)
        return w

    # ---------------------------------------------------------------- actions
    def selected(self):
        out = []
        for it in self.list.selectedItems():
            r = getattr(self, "rows_by_id", {}).get(it.data(0, ROLE))
            if r:
                out.append(r)
        return out

    def rule(self, rid):
        for r in self.ctrl.state.get("rules") or []:
            if r["id"] == rid:
                return r
        for b in self.ctrl.state.get("builtin", []):
            if "builtin:" + b["name"] == rid:
                return {"id": rid, "name": b["name"], "origin": "builtin", "direction": "in", "action": "allow",
                        "protocol": "any", "profiles": ["private", "public"], "enabled": True,
                        "description": "Always allowed by ufw's %s:\n%s" % (b["file"], b["raw"]),
                        "local_ports": "", "remote_ports": "", "group": "Core Networking (ufw before.rules)"}
        return None

    def update_actions(self):
        if not hasattr(self, "pane"):
            return
        sel = self.selected() if self.node in ("in", "out", "monitor_fw") else []
        g = self.ctrl.gate()
        rules_ok = self.ctrl.state.get("rules") is not None
        editable = [r for r in sel if not r["readonly"]]
        for k in ("enable", "disable", "delete"):
            self.acts[k].setEnabled(bool(editable) and g is None)
        self.acts["properties"].setEnabled(len(sel) == 1 or self.node == "root")
        self.acts["new"].setEnabled(self.node in ("in", "out") and g is None and rules_ok)
        sections = []
        if self.node == "root":
            sections.append((ROOT_TEXT, [("import_policy", "Import Policy...", "import", g is None),
                                         ("export_policy", "Export Policy...", "export", rules_ok),
                                         ("restore", "Restore Default Policy", "restore", g is None),
                                         ("refresh", "Refresh", "refresh", True),
                                         ("fw_properties", "Properties", "properties", True),
                                         ("help", "Help", "help", True)]))
        elif self.node in ("in", "out"):
            sections.append(({"in": "Inbound Rules", "out": "Outbound Rules"}[self.node], [
                ("new", "New Rule...", "new", g is None and rules_ok),
                ("filter_profile", "Filter by Profile", "filter", True),
                ("filter_state", "Filter by State", "filter", True),
                ("filter_group", "Filter by Group", "filter", True),
                ("refresh", "Refresh", "refresh", True), ("export_list", "Export List...", "export", True),
                ("help", "Help", "help", True)]))
        else:
            sections.append(("Monitoring" if self.node == "monitoring" else "Firewall", [
                ("refresh", "Refresh", "refresh", True), ("ruleset", "Show Ruleset", "properties", rules_ok),
                ("export_list", "Export List...", "export", self.node == "monitor_fw"),
                ("help", "Help", "help", True)]))
        if sel:
            title = sel[0]["name"] if len(sel) == 1 else "%d rules" % len(sel)
            items = []
            if self.node in ("in", "out"):
                any_on = any(r["enabled"] == "Yes" for r in editable)
                any_off = any(r["enabled"] == "No" for r in editable)
                if any_on:
                    items.append(("disable", "Disable Rule", "disable", g is None))
                if any_off:
                    items.append(("enable", "Enable Rule", "enable", g is None))
                items.append(("delete", "Delete", "delete", g is None and bool(editable)))
            items += [("properties", "Properties", "properties", len(sel) == 1), ("help", "Help", "help", True)]
            sections.append((title, items))
        self.pane.set_sections(sections)

    def fill_menu(self, m, context=False):
        m.clear()
        if self.node in ("in", "out"):
            m.addAction(self.acts["new"])
            m.addSeparator()
            m.addAction(self.acts["enable"])
            m.addAction(self.acts["disable"])
            m.addAction(self.acts["delete"])
            m.addSeparator()
        if self.node == "root":
            for k in ("import_policy", "export_policy", "restore"):
                m.addAction(self.acts[k])
            m.addSeparator()
        m.addAction(self.acts["refresh"])
        if not context:
            m.addAction(self.acts["export_list"])
        m.addSeparator()
        m.addAction(self.acts["properties"])
        m.addAction(self.acts["help"])

    def _list_menu(self, pos):
        m = QMenu(self)
        self.fill_menu(m, context=True)
        m.exec(self.list.viewport().mapToGlobal(pos))

    def do_action(self, key, anchor=None):
        sel = self.selected()
        if key == "refresh":
            self.ctrl.refresh()
        elif key == "help":
            self.about()
        elif key == "new":
            self.new_rule()
        elif key in ("enable", "disable"):
            ids = [r["id"] for r in sel if not r["readonly"]]
            if ids:
                on = key == "enable"
                self.ctrl.change("%s %s" % ("Enable" if on else "Disable", sel[0]["name"] if len(ids) == 1 else
                                            "%d rules" % len(ids)), lambda c: c.set_rules_enabled(ids, on), quiet_ok=True)
        elif key == "delete":
            ids = [r["id"] for r in sel if not r["readonly"]]
            if ids:
                self.app.ask(self, "Delete Rule", "Are you sure you want to delete %s?" % (
                    "the rule \u201c%s\u201d" % sel[0]["name"] if len(ids) == 1 else "these %d rules" % len(ids)),
                    lambda: self.ctrl.change("Delete %s" % (sel[0]["name"] if len(ids) == 1 else "%d rules" % len(ids)),
                                             lambda c: c.delete_rules(ids), quiet_ok=True))
        elif key == "properties":
            if self.node == "root":
                self.fw_properties()
            elif len(sel) == 1:
                self.properties(sel[0]["id"])
        elif key == "fw_properties":
            self.fw_properties()
        elif key in ("filter_profile", "filter_state", "filter_group"):
            self.filter_menu(key[7:], anchor)
        elif key == "export_list":
            f = filedialog.save(self, "Export List", folder=os.path.expanduser("~"), name="%s.txt" % (
                "Inbound Rules" if self.node == "in" else "Outbound Rules" if self.node == "out" else "Firewall"),
                filters="Text (Tab Delimited) (*.txt);;CSV (Comma Delimited) (*.csv)")
            if f:
                self.export_list_to(f)
        elif key == "export_policy":
            f = filedialog.save(self, "Export Policy", folder=os.path.expanduser("~"), name="firewall-policy.json",
                                filters="Firewall policy (*.json)")
            if f:
                self.export_policy_to(f)
        elif key == "import_policy":
            f = filedialog.open(self, "Import Policy", folder=os.path.expanduser("~"), filters="Firewall policy (*.json)")
            if f:
                self.import_policy_from(f)
        elif key == "restore":
            self.app.ask(self, "NFUA Firewall with Advanced Security",
                         "Restoring the default policy will remove every firewall rule and turn the firewall off "
                         "(ufw reset). An export of the rules is saved first. Are you sure?",
                         lambda: self.ctrl.change("Restore Default Policy", lambda c: c.restore_defaults(), quiet_ok=True))
        elif key == "ruleset":
            self.show_ruleset()

    def filter_menu(self, which, anchor=None):
        m = QMenu(self)
        m.setObjectName("filterMenu_" + which)
        if which == "profile":
            opts = (("private", "Filter by Private Profile"), ("public", "Filter by Public Profile"))
        elif which == "state":
            opts = (("enabled", "Filter by Enabled"), ("disabled", "Filter by Disabled"))
        else:
            groups = sorted({r["group"] for r in model.rows(self.ctrl.state, self.node) if r["group"]})
            opts = tuple((g, "Filter by %s" % g.replace("&", "&&")) for g in groups)   # X3: group names are text
        for v, t in opts:
            x = m.addAction(t)
            x.setCheckable(True)
            x.setChecked(self.filters.get(which) == v)
            x.triggered.connect(lambda _c=False, v=v: self.set_filter(which, v))
        m.addSeparator()
        m.addAction("Clear All Filters").triggered.connect(self.clear_filters)
        self.last_menu = m
        pos = anchor.mapToGlobal(anchor.rect().bottomLeft()) if anchor is not None else self.mapToGlobal(self.rect().center())
        m.popup(pos)

    def set_filter(self, which, value):
        self.filters[which] = value
        self.app.cfg.set("filters", dict(self.filters))
        self.fill()

    def clear_filters(self):
        self.filters = {"profile": "", "state": "", "group": ""}
        self.app.cfg.set("filters", dict(self.filters))
        self.fill()

    def new_rule(self):
        d = dialogs.Wizard(self.look, self, self.ctrl, "out" if self.node == "out" else "in")

        def finished(r):
            if r and d.fields:
                f = d.fields
                self.ctrl.change("New Rule \u201c%s\u201d" % f["name"], lambda c: c.add_rule(f), quiet_ok=True)
        self.app.run_dialog(d, finished)
        return d

    def properties(self, rid):
        r = self.rule(rid)
        if r is None:
            return None
        d = dialogs.RuleProperties(self.look, self, self.ctrl, r)

        def finished(ok):
            if ok and d.fields and not d.readonly:
                self.apply_properties(d, d.fields)
        self.app.run_dialog(d, finished)
        return d

    def apply_properties(self, d, f):
        rid = d.rule["id"]

        def done(kind, value):
            if kind == "ok" and value:
                d.rule = dict(d.rule, id=value)
        self.ctrl.change("Change \u201c%s\u201d" % f["name"], lambda c: c.update_rule(rid, f), done=done, quiet_ok=True)

    def fw_properties(self):
        d = dialogs.FirewallProperties(self.look, self, self.ctrl)

        def finished(ok):
            if not ok:
                return
            want = d.wanted()
            st = self.ctrl.state
            block = [(p, v) for p, v in want["block_all"].items() if bool(v) != bool(st.get("block_all", {}).get(p))]
            log = want["logging"] if want["logging"] != st.get("logging") else None
            if want["enabled"] and not st.get("enabled"):
                self.app.turn_on(self, then_block=block, then_logging=log)
                return
            if not want["enabled"] and st.get("enabled"):
                def off(c):
                    c.set_enabled(False)
                    if log:
                        c.set_logging(log)
                self.ctrl.change("Turn off NFUA Firewall", off, quiet_ok=True)
                return
            if block or log:
                def work(c):
                    for p, v in block:
                        c.set_block_all(p, v)
                    if log:
                        c.set_logging(log)
                self.ctrl.change("Firewall Properties", work, quiet_ok=True)
        self.app.run_dialog(d, finished)
        return d

    def show_ruleset(self):
        try:
            text = self.ctrl.client.ruleset()
        except model.ServiceError as e:
            text = "Could not read the ruleset: %s" % e.message
        d = dialogs.TextView(self.look, self, "Current ruleset", text)
        self.app.run_dialog(d)
        return d

    def export_list_to(self, path):
        sep = "," if path.lower().endswith(".csv") else "\t"
        cols = [self.list.headerItem().text(i) for i in range(self.list.columnCount()) if self.list.headerItem().text(i)]
        lines = [sep.join(cols)]
        for i in range(self.list.topLevelItemCount()):
            it = self.list.topLevelItem(i)
            vals = [it.text(k) for k in range(len(cols))]
            if sep == ",":
                vals = ['"%s"' % v.replace('"', '""') if ("," in v or '"' in v) else v for v in vals]
            lines.append(sep.join(vals))
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        return len(lines) - 1

    def export_policy_to(self, path):
        try:
            text = self.ctrl.client.export()
        except model.ServiceError as e:
            self.app.message("Export Policy", "Could not export: %s" % e.message, "error", parent=self)
            return False
        with open(path, "w", encoding="utf-8") as f:
            f.write(text if text.endswith("\n") else text + "\n")
        self.app.message("Export Policy", "Policy successfully exported to %s." % path, "info", parent=self)
        return True

    def import_policy_from(self, path):
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
            pol = json.loads(text)
            n = len(pol.get("rules", []))
        except (OSError, ValueError, AttributeError) as e:
            self.app.message("Import Policy", "That is not a firewall policy file: %s" % e, "error", parent=self)
            return
        self.app.ask(self, "NFUA Firewall with Advanced Security",
                     "Importing a policy will overwrite all current firewall rules (%d rules in the file; the current "
                     "ones are exported first). Do you want to continue?" % n,
                     lambda: self.ctrl.change("Import Policy", lambda c: c.import_policy(text), quiet_ok=True))

    def about(self):
        pin = self.app.cfg.data.get("theme", "follow")
        dark = None if pin == "follow" else (pin == "dark")
        extra = "Changes are applied by the root firewall service and require administrator authentication (polkit)."
        gate = self.ctrl.gate()
        if gate:
            extra = "%s\n%s" % (extra, gate)
        return about.show_about(
            self,
            title="NFUA Firewall",
            summary="Manage ufw firewall rules, profiles, and policies for this desktop.",
            features=(
                "View and filter inbound rules, outbound rules, and live ruleset monitoring.",
                "Create rules with the New Rule wizard, edit properties, and enable, disable, or delete rules.",
                "Export rule lists (TSV/CSV), export or import full firewall policies, and restore defaults.",
                "Shares state with the NFUA Firewall Control Panel window.",
            ),
            shortcuts=(
                ("Enter", "Open Properties for selected rule"),
                ("Del", "Delete selected rule(s)"),
                ("F5", "Refresh firewall state"),
            ),
            icon=icons.app_icon(),
            extra=extra,
            dark=dark,
            which="apps",
            scale=self.look.s,
        )

    def status(self):
        return {"node": self.node, "rows": self.list.topLevelItemCount() if self.node in ("in", "out", "monitor_fw") else 0,
                "selected": [r["id"] for r in self.selected()], "filters": dict(self.filters),
                "actions_pane": self.pane_scroll.isVisible()}
