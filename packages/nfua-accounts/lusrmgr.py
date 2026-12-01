"""Local Users and Groups (lusrmgr.msc), the MMC look of the house's consoles: menu, toolbar, the
tree "Local Users and Groups (Local)" > Users / Groups, the list in the middle (Name | Full Name |
Description, Name | Description) and the Actions pane on the right.

Users: New User…, Set Password…, Delete, Rename, Properties (General: full name, description,
the four flags; Member Of; Profile). Groups: New Group…, Delete, Rename, Properties (description,
members). Everything a group needs goes through the stage 2 helper and is greyed with "needs the
accounts helper (install.py)" until the user installs it. Computer Management can show this
window as its snap-in later (its --embed-into hook)."""

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import (QHBoxLayout, QInputDialog, QLabel, QMainWindow, QMenu, QSplitter, QToolBar,
                             QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from nfua_common.qt import about

import accountdialogs as AD
import accounts as A
import dialogs
import icons
import names
import rules
from dialogs import label


class Lusrmgr(QMainWindow):
    def __init__(self, look, ctrl, app):
        super().__init__()
        self.look = look
        self.ctrl = ctrl
        self.app = app
        self.node = "users"
        self.setObjectName("lusrmgr")
        self.setWindowTitle("lusrmgr - [Local Users and Groups (Local)\\Users]")
        self.build()
        ctrl.changed.connect(self.fill)
        self.fill()

    # ---------------------------------------------------------------- frame
    def build(self):
        px = self.look.px
        mb = self.menuBar()
        f = mb.addMenu("&File")
        f.addAction("E&xit", self.close)
        self.action_menu = mb.addMenu("&Action")
        self.action_menu.aboutToShow.connect(lambda: self.fill_actions_menu(self.action_menu))
        v = mb.addMenu("&View")
        self.show_all = QAction("Show all groups", self, checkable=True)
        self.show_all.setChecked(bool(self.app.cfg.data.get("show_all_groups")))
        self.show_all.toggled.connect(lambda b: (self.app.cfg.set("show_all_groups", b), self.fill()))
        v.addAction(self.show_all)
        self.show_sys = QAction("Show system accounts", self, checkable=True)
        self.show_sys.setChecked(bool(self.app.cfg.data.get("show_system_accounts")))
        self.show_sys.toggled.connect(lambda b: (self.app.cfg.set("show_system_accounts", b), self.fill()))
        v.addAction(self.show_sys)
        v.addSeparator()
        v.addAction("&Refresh", "F5", self.ctrl.refresh)
        h = mb.addMenu("&Help")
        h.addAction("About Local Users and Groups", self.about)
        tb = QToolBar()
        tb.setObjectName("toolbar")
        tb.setMovable(False)
        tb.setIconSize(QSize(px(16), px(16)))
        self.addToolBar(tb)
        self.toolbar = tb
        self.tb = {}                     # key -> QAction (real actions: Computer Management shows them in its own bar)
        for key, text, fn in (("back", "Back", lambda: None), ("forward", "Forward", lambda: None),
                              ("tree", "Show/Hide Console Tree", self.toggle_tree), ("refresh", "Refresh", self.ctrl.refresh),
                              ("properties", "Properties", self.properties), ("help", "Help", lambda: None)):
            a = QAction(icons.icon(key, px(16)), text, self)
            a.setObjectName("tb_" + key)
            a.setToolTip(text)
            a.triggered.connect(fn)
            tb.addAction(a)
            tb.widgetForAction(a).setObjectName("tb_" + key)
            self.tb[key] = a
        self.tb["back"].setEnabled(False)
        self.tb["forward"].setEnabled(False)
        self.tb["help"].setEnabled(False)
        self.split = QSplitter()
        self.split.setObjectName("split")
        self.tree = QTreeWidget()
        self.tree.setObjectName("nav")
        self.tree.setHeaderHidden(True)
        self.tree.setIconSize(QSize(px(16), px(16)))
        root = QTreeWidgetItem(["Local Users and Groups (Local)"])
        root.setIcon(0, icons.icon("computer", px(16)))
        self.users_item = QTreeWidgetItem(root, ["Users"])
        self.users_item.setIcon(0, icons.icon("folder", px(16)))
        self.groups_item = QTreeWidgetItem(root, ["Groups"])
        self.groups_item.setIcon(0, icons.icon("folder", px(16)))
        self.tree.addTopLevelItem(root)
        root.setExpanded(True)
        self.tree.currentItemChanged.connect(self.node_changed)
        self.split.addWidget(self.tree)
        middle = QWidget()
        middle.setObjectName("middle")
        ml = QVBoxLayout(middle)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(0)
        self.users = QTreeWidget()
        self.users.setObjectName("lusers")
        self.users.setHeaderLabels(["Name", "Full Name", "Description"])
        self.groups = QTreeWidget()
        self.groups.setObjectName("lgroups")
        self.groups.setHeaderLabels(["Name", "Description"])
        for t in (self.users, self.groups):
            t.setRootIsDecorated(False)
            t.setIconSize(QSize(px(16), px(16)))
            t.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            t.customContextMenuRequested.connect(self.context_menu)
            t.itemDoubleClicked.connect(lambda *_: self.properties())
            t.currentItemChanged.connect(lambda *_: self.fill_actions())
            ml.addWidget(t)
        self.users.setColumnWidth(0, px(140))
        self.users.setColumnWidth(1, px(180))
        self.groups.setColumnWidth(0, px(170))
        self.note = label("", "dim", wrap=True)
        self.note.setObjectName("lusrNote")
        self.note.setContentsMargins(px(6), px(4), px(6), px(4))
        ml.addWidget(self.note)
        self.split.addWidget(middle)
        self.actions_pane = QWidget()
        self.actions_pane.setObjectName("actionsPane")
        self.al = QVBoxLayout(self.actions_pane)
        self.al.setContentsMargins(0, 0, 0, 0)
        self.al.setSpacing(0)
        self.split.addWidget(self.actions_pane)
        self.split.setSizes([px(200), px(520), px(200)])
        self.setCentralWidget(self.split)
        self.tree.setCurrentItem(self.users_item)

    def toggle_tree(self):
        self.tree.setVisible(not self.tree.isVisible())

    def restyle_glyphs(self):
        px = self.look.px
        for key, a in self.tb.items():
            a.setIcon(icons.icon(key, px(16)))
        self.fill()

    def show_node(self, node):
        self.tree.setCurrentItem(self.groups_item if node == "groups" else self.users_item)

    def node_changed(self, cur, _prev):
        self.node = "groups" if cur is self.groups_item else "users"
        self.setWindowTitle("lusrmgr - [Local Users and Groups (Local)\\%s]" % ("Groups" if self.node == "groups" else "Users"))
        self.users.setVisible(self.node == "users")
        self.groups.setVisible(self.node == "groups")
        self.fill_actions()
        self.fill_note()

    # ---------------------------------------------------------------- content
    def fill(self):
        st = self.ctrl.state
        px = self.look.px
        desc = (getattr(st, "descriptions", {}) or {})
        sel_u = self.users.currentItem().text(0) if self.users.currentItem() else None
        sel_g = self.groups.currentItem().text(0) if self.groups.currentItem() else None
        self.users.clear()
        rows = list(st.users) + (list(st.system_users) if self.show_sys.isChecked() else [])
        for u in rows:
            d = desc.get("users", {}).get(u.name) or ("Built-in or system account" if u.system or u.uid < A.UID_MIN
                                                      else "")
            it = QTreeWidgetItem([u.name, u.real_name, d])
            it.setIcon(0, icons.icon("user_off" if u.locked else "user", px(16)))
            it.setData(0, Qt.ItemDataRole.UserRole, u.name)
            if u.uid < A.UID_MIN or u.uid > A.UID_MAX:
                it.setForeground(0, self.palette().placeholderText())
            self.users.addTopLevelItem(it)
            if u.name == sel_u:
                self.users.setCurrentItem(it)
        self.groups.clear()
        for g in A.interesting_groups(st.groups, self.show_all.isChecked()):
            it = QTreeWidgetItem([g.name, desc.get("groups", {}).get(g.name) or g.description])
            it.setIcon(0, icons.icon("group", px(16)))
            it.setData(0, Qt.ItemDataRole.UserRole, g.name)
            self.groups.addTopLevelItem(it)
            if g.name == sel_g:
                self.groups.setCurrentItem(it)
        self.fill_actions()
        self.fill_note()

    def fill_note(self):
        notes = []
        g = self.ctrl.gate()
        if g:
            notes.append(g)
        if not self.ctrl.helper:
            notes.append("Groups are shown read-only: creating, deleting and renaming groups and changing members "
                         + rules.HELPER_NEEDED + ".")
        self.note.setText("\n".join(notes))
        self.note.setVisible(bool(notes))

    def current_user(self):
        it = self.users.currentItem()
        return self.ctrl.state.user(it.data(0, Qt.ItemDataRole.UserRole)) if it and self.node == "users" else None

    def current_group(self):
        it = self.groups.currentItem()
        return self.ctrl.state.group(it.data(0, Qt.ItemDataRole.UserRole)) if it and self.node == "groups" else None

    # ---------------------------------------------------------------- actions
    def action_list(self):
        """[(key, text, fn, reason-or-None, shield)] for the node and the selected row."""
        st = self.ctrl.state
        gate = self.ctrl.gate()
        out = []
        if self.node == "users":
            out.append(("newUser", "New User…", self.new_user, gate, True))
            u = self.current_user()
            if u is not None and A.UID_MIN <= u.uid <= A.UID_MAX:
                d = rules.delete(st, u, False)
                rn = rules.rename(st, u)
                out += [("sep", None, None, None, False),
                        ("setPassword", "Set Password…", self.set_password, gate, True),
                        ("delete", "Delete", self.delete, gate or (None if d.ok else d.reason), True),
                        ("rename", "Rename", self.rename, gate or (None if rn.ok else rn.reason), True),
                        ("properties", "Properties", self.properties, None, False)]
            elif u is not None:
                out += [("sep", None, None, None, False),
                        ("properties", "Properties", self.properties, None, False)]
        else:
            hv = rules.group_create(st, self.ctrl.helper)
            out.append(("newGroup", "New Group…", self.new_group, gate or (None if hv.ok else hv.reason), True))
            g = self.current_group()
            if g is not None:
                dv = rules.group_delete(st, g.name, self.ctrl.helper)
                rv = rules.group_rename(st, g.name, self.ctrl.helper)
                out += [("sep", None, None, None, False),
                        ("delete", "Delete", self.delete, gate or (None if dv.ok else dv.reason), True),
                        ("rename", "Rename", self.rename, gate or (None if rv.ok else rv.reason), True),
                        ("properties", "Properties", self.properties, None, False)]
        out += [("sep", None, None, None, False), ("refresh", "Refresh", self.ctrl.refresh, None, False)]
        return out

    def fill_actions(self):
        if not hasattr(self, "al"):
            return
        px = self.look.px
        while self.al.count():
            it = self.al.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        title = label("Actions", "actionsTitle")
        self.al.addWidget(title)
        head = QLabel("Users" if self.node == "users" else "Groups")
        head.setObjectName("actionsTitle")
        self.al.addWidget(head)
        for key, text, fn, why, shield in self.action_list():
            if key == "sep":
                continue
            b = QToolButton()
            b.setObjectName("action_" + key)
            b.setProperty("class", "action")
            b.setText(text)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            if shield:
                b.setIcon(icons.icon("shield_uac", px(16)))
                b.setIconSize(QSize(px(16), px(16)))
            b.clicked.connect(fn)
            b.setEnabled(why is None)
            b.setToolTip(why or "")
            b.setObjectName("action")
            b.setAccessibleName("action_" + key)
            self.al.addWidget(b)
        self.al.addStretch(1)

    def fill_actions_menu(self, menu):
        menu.clear()
        for key, text, fn, why, shield in self.action_list():
            if key == "sep":
                menu.addSeparator()
                continue
            a = menu.addAction(text, fn)
            a.setObjectName("menu_" + key)
            a.setEnabled(why is None)
            a.setToolTip(why or "")
            if shield:
                a.setIcon(icons.icon("shield_uac", self.look.px(16)))
        menu.setToolTipsVisible(True)

    def context_menu(self, pos):
        m = QMenu(self)
        self.fill_actions_menu(m)
        self.context = m
        src = self.users if self.node == "users" else self.groups
        m.popup(src.viewport().mapToGlobal(pos))

    # ---------------------------------------------------------------- commands
    def new_user(self):
        self.app.run_dialog(AD.AddUserDialog(self.look, self, self.ctrl, style="lusrmgr"))

    def new_group(self):
        self.app.run_dialog(AD.GroupDialog(self.look, self, self.ctrl))

    def set_password(self):
        u = self.current_user()
        if u is None:
            return
        if u.me:
            self.app.run_dialog(AD.PasswordDialog(self.look, self, self.ctrl, u))
            return
        w = AD.SetPasswordWarning(self.look, self, u)
        self.app.run_dialog(w, lambda r: r and self.app.run_dialog(AD.PasswordDialog(self.look, self, self.ctrl, u)))

    def delete(self):
        if self.node == "users":
            u = self.current_user()
            if u is not None:
                self.app.run_dialog(AD.DeleteDialog(self.look, self, self.ctrl, u))
            return
        g = self.current_group()
        if g is None:
            return
        v = rules.group_delete(self.ctrl.state, g.name, self.ctrl.helper)
        if not v.ok:
            self.app.message("Local Users and Groups", v.reason, "warning", parent=self)
            return
        d = dialogs.Warn(self.look, self, "Local Users and Groups", v, go_text="Yes")
        self.app.run_dialog(d, lambda r: r and self.ctrl.change("Delete the group %s" % g.name,
                                                                lambda c: c.delete_group(g.name), quiet_ok=True))

    def rename(self):
        st = self.ctrl.state
        if self.node == "users":
            u = self.current_user()
            if u is None:
                return
            v = rules.rename(st, u)
            if not v.ok:
                self.app.message("Local Users and Groups", v.reason, "warning", parent=self)
                return
            new, ok = QInputDialog.getText(self, "Rename", "New sign-in name for %s:" % u.name, text=u.name)
            new = new.strip()
            if not ok or new == u.name:
                return
            p = names.problem(new, [x.name for x in st.users + st.system_users if x.name != u.name],
                              [g.name for g in st.groups if g.name != u.name])
            if p:
                self.app.message("Local Users and Groups", p, "warning", parent=self)
                return
            d = dialogs.Warn(self.look, self, "Rename", v, go_text="Rename", current=lambda: self.ctrl.state)
            self.app.run_dialog(d, lambda r: r and self.ctrl.change(
                "Rename %s" % u.name, lambda c: c.set_user_name(u.name, new), quiet_ok=True, expect=v.target))
            return
        g = self.current_group()
        if g is None:
            return
        v = rules.group_rename(st, g.name, self.ctrl.helper)
        if not v.ok:
            self.app.message("Local Users and Groups", v.reason, "warning", parent=self)
            return
        new, ok = QInputDialog.getText(self, "Rename", "New name for the group %s:" % g.name, text=g.name)
        new = new.strip()
        if ok and new and new != g.name:
            self.ctrl.change("Rename the group %s" % g.name, lambda c: c.rename_group(g.name, new), quiet_ok=True)

    def properties(self):
        if self.node == "groups":
            g = self.current_group()
            if g is not None:
                self.app.run_dialog(AD.GroupDialog(self.look, self, self.ctrl, g))
            return
        u = self.current_user()
        if u is None:
            return
        self.open_props(u, interactive=False)

    def open_props(self, u, interactive):
        """Properties needs the password policy; another account's is read without a prompt when polkit
        still remembers the password, else the dialog offers "Read password settings" (asks)."""
        expiry = None
        if interactive and self.ctrl.gate():
            self.app.message("Local Users and Groups", self.ctrl.gate(), "info", parent=self)
            return
        if A.UID_MIN <= u.uid <= A.UID_MAX:
            try:
                expiry = self.ctrl.changes.get_expiry(u.name, interactive=interactive)
            except Exception:                                           # noqa: BLE001
                expiry = None
        d = AD.LusrUserProps(self.look, self, self.ctrl, u, expiry)

        def done(r):
            if r == 2:
                self.open_props(u, interactive=True)
        self.app.run_dialog(d, done)

    def status(self):
        from nfua_common.qt import embed as qembed
        return {"visible": self.isVisible(), "node": self.node, "embedded": qembed.is_embedded(self),
                "tree_shown": self.tree.isVisible(), "menubar_shown": self.menuBar().isVisible(),
                "users": [self.users.topLevelItem(i).text(0) for i in range(self.users.topLevelItemCount())],
                "groups": [self.groups.topLevelItem(i).text(0) for i in range(self.groups.topLevelItemCount())],
                "actions": [(k, why is None) for k, t, f, why, s in self.action_list() if k != "sep"]}

    def about(self):
        pin = self.app.cfg.data.get("theme", "follow")
        dark = None if pin == "follow" else (pin == "dark")
        parts = [
            "Account changes go through AccountsService; group and flag changes go through the accounts helper. "
            "Every change requires administrator authentication (polkit)."
        ]
        if not self.ctrl.helper:
            parts.append("Groups are read-only until the accounts helper is installed.")
        gate = self.ctrl.gate()
        if gate:
            parts.append(gate)
        return about.show_about(
            self,
            title="Local Users and Groups",
            summary="Manage local user accounts, groups, and group memberships on this PC.",
            features=(
                "Create, rename, delete, and configure local user accounts (full name, description, account flags, group membership, and profile).",
                "Set or reset user passwords and inspect password policy settings.",
                "Create, rename, and delete local groups and edit group members via the accounts helper.",
                "Toggle display of personal/daemon groups and system accounts from the View menu.",
            ),
            shortcuts=(
                ("F5", "Refresh users and groups"),
            ),
            icon=icons.app_icon(),
            extra="\n".join(parts),
            dark=dark,
            which="apps",
            scale=self.look.s,
        )
