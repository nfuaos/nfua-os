"""User Profiles: each account's home folder with its size (counted in a thread). Delete and
Change Type open User Accounts (nfua-accounts --page delete|type NAME: its own question, polkit,
keep-files choice); a double-click opens the account's page (--page user NAME). Usable only
while ~/.local/bin/nfua-accounts exists. The signed-in account's Delete stays greyed (it would
break the running session; nfua-accounts blocks it too). Copy To is greyed: not offered here."""

import os
import socket

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QAbstractItemView, QHBoxLayout, QPushButton, QTreeWidget, QTreeWidgetItem

from nfua_common import fmt

import sysinfo
import ui

NO_ACCOUNTS = "Done through User Accounts (nfua-accounts), which is not installed yet."
SIGNED_IN = "This is the account you are signed in with; it cannot be deleted while it is in use."
NO_COPY = "Copying a profile to another place is not offered on this PC (copy the home folder in the Explorer)."
PAGES = {"delete": "delete", "type": "type"}


class Profiles(ui.Base):
    def __init__(self, look, parent, app):
        super().__init__(look, parent, "User Profiles", "profiles")
        self.app = app
        px = look.px
        self.bl.addWidget(ui.label("User profiles contain settings for desktops and other information related to your "
                                   "sign-in. A different profile can be created on each computer you use, or you can "
                                   "select a roaming profile that is the same on every computer you use.", wrap=True))
        self.bl.addWidget(ui.label("Profiles stored on this computer:"))
        t = QTreeWidget()
        t.setObjectName("profileTable")
        t.setColumnCount(5)
        t.setHeaderLabels(["Name", "Size", "Type", "Status", "Modified"])
        t.setRootIsDecorated(False)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setMinimumSize(px(440), px(150))
        for i, wdt in enumerate((150, 80, 60, 60, 110)):
            t.setColumnWidth(i, px(wdt))
        self.table = t
        self.bl.addWidget(t, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.btn = {}
        for key, text in (("type", "C&hange Type"), ("delete", "&Delete"), ("copy", "&Copy To")):
            b = ui.button(look, text, "btn_" + key, width=85)
            row.addWidget(b)
            self.btn[key] = b
            if key in PAGES:
                b.clicked.connect(lambda _c=False, k=key: self.open_page(PAGES[k]))
        self.bl.addLayout(row)
        accounts = sysinfo.tool("nfua-accounts")
        link = ui.link_button("To create new user accounts, open User Accounts in Control Panel.", "btn_accounts")
        link.clicked.connect(lambda: app.launch("nfua-accounts"))
        if not accounts:
            ui.greyed(link, "User Accounts (nfua-accounts) is not installed yet.")
        self.bl.addWidget(link, 0, Qt.AlignmentFlag.AlignLeft)
        self.strip.buttons["ok"].clicked.connect(self.accept)
        t.itemSelectionChanged.connect(self.sync)
        t.itemDoubleClicked.connect(lambda *_: self.open_page("user"))
        self.rows = sysinfo.profiles()
        host = (sysinfo.read("/proc/sys/kernel/hostname").strip() or socket.gethostname()).upper()
        for r in self.rows:
            it = QTreeWidgetItem(["%s\\%s" % (host, r["name"]), "Calculating...", r["type"], r["status"],
                                  fmt.date(r["modified"]) if r["modified"] else ""])
            it.setToolTip(0, r["home"])
            t.addTopLevelItem(it)
            ui.Job(lambda h=r["home"]: sysinfo.du(h), lambda n, e, item=it, row=r: self.counted(item, row, n), "du",
                   owner=self)
        if t.topLevelItemCount():
            t.setCurrentItem(t.topLevelItem(0))
        self.sync()

    def counted(self, item, row, n):
        row["size"] = n
        try:
            item.setText(1, fmt.size(n) if n is not None else "?")
        except RuntimeError:
            pass

    def selected(self):
        i = self.table.indexOfTopLevelItem(self.table.currentItem()) if self.table.currentItem() else -1
        return self.rows[i] if 0 <= i < len(self.rows) else None

    def sync(self):
        r = self.selected()
        has = bool(sysinfo.tool("nfua-accounts"))
        for k, b in self.btn.items():
            if r is None:
                b.setEnabled(False)
            elif k == "copy":
                ui.greyed(b, NO_COPY)
            elif k == "delete" and r["current"]:
                ui.greyed(b, SIGNED_IN)
            elif not has:
                ui.greyed(b, NO_ACCOUNTS)
            else:
                b.setEnabled(True)
                b.setToolTip({"delete": "Delete the account %s in User Accounts (it asks whether to keep the files)",
                              "type": "Change the account type of %s in User Accounts"}[k] % r["name"])

    def open_page(self, page):
        """User Accounts on that account's page; it hands over to a running copy."""
        r = self.selected()
        if r is None or not sysinfo.tool("nfua-accounts"):
            return
        if page == "delete" and r["current"]:
            return
        self.app.launch("nfua-accounts", ["--page", page, r["name"]])
