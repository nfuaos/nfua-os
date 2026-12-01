"""The middle pane's own pages: folder lists, notices (not installed, not available, opens in its
own window, stopped), Local Users and Groups (read-only) with Properties, and Performance."""

import os
import time

from PyQt6.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                             QLabel, QLineEdit, QPushButton, QTabWidget, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget)

import icons

SETTINGS_ACCOUNTS = "Use Settings > Accounts to add, remove or change accounts."


class ListPage(QWidget):
    """A details list (Name, Description ...) as MMC shows a node's children."""

    activated = pyqtSignal(str)        # the row's key

    def __init__(self, look, columns, widths=None, sortable=True):
        super().__init__()
        self.look = look
        self.sortable = sortable
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.list = QTreeWidget()
        self.list.setObjectName("list")
        self.list.setRootIsDecorated(False)
        self.list.setUniformRowHeights(True)
        self.list.setHeaderLabels(columns)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setIconSize(QSize(look.px(16), look.px(16)))
        self.list.setSortingEnabled(sortable)
        if sortable:
            self.list.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        for i, w in enumerate(widths or []):
            self.list.setColumnWidth(i, look.px(w))
        self.list.itemActivated.connect(lambda it, _c: self.activated.emit(it.data(0, Qt.ItemDataRole.UserRole) or ""))
        lay.addWidget(self.list)

    ICON_ROLE = Qt.ItemDataRole.UserRole + 1

    def _icon(self, spec):
        """A QIcon as given, or one drawn from its name ("user", or ("disabled", "wmimgmt")): those are
        drawn again by restyle() in the new mode's colours."""
        if spec is None or not isinstance(spec, (str, tuple)):
            return spec
        disabled, name = (True, spec[1]) if isinstance(spec, tuple) else (False, spec)
        return (icons.disabled_icon if disabled else icons.icon)(name, self.look.px(16))

    def restyle(self):
        """X4: the rows' drawn icons in the colours of the mode now in force (a live theme switch)."""
        for i in range(self.list.topLevelItemCount()):
            it = self.list.topLevelItem(i)
            spec = it.data(0, self.ICON_ROLE)
            if spec:
                it.setIcon(0, self._icon(tuple(spec) if isinstance(spec, list) else spec))

    def set_rows(self, rows, keep=True):
        """rows: (key, [texts], icon or None, enabled); icon = a QIcon, or a name (or ("disabled", name))
        that restyle() draws again after a theme switch."""
        cur = self.current_key() if keep else None
        self.list.setSortingEnabled(False)
        self.list.clear()
        for key, texts, icon, enabled in rows:
            it = QTreeWidgetItem(self.list, [str(t) for t in texts])
            it.setData(0, Qt.ItemDataRole.UserRole, key)
            if icon is not None:
                it.setIcon(0, self._icon(icon))
                if isinstance(icon, (str, tuple)):
                    it.setData(0, self.ICON_ROLE, icon)
            if not enabled:
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                if len(texts) == 1 and self.list.columnCount() > 1:
                    it.setFirstColumnSpanned(True)     # a note across the whole row
            if key == cur:
                self.list.setCurrentItem(it)
        self.list.setSortingEnabled(self.sortable)

    def current_key(self):
        it = self.list.currentItem()
        return it.data(0, Qt.ItemDataRole.UserRole) if it else None

    def keys(self):
        return [self.list.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole) for i in range(self.list.topLevelItemCount())]


class NoticePage(QWidget):
    """An icon, a title, a text and up to two buttons, at the top left as MMC's message pages."""

    def __init__(self, look, icon_name, title, text, buttons=(), disabled_icon=False):
        super().__init__()
        self.look = look
        px = look.px
        self.setObjectName("notice")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(16), px(14), px(16), px(16))
        lay.setSpacing(px(8))
        row = QHBoxLayout()
        row.setSpacing(px(10))
        ic = self.icon_label = QLabel()
        self.icon_spec = (icon_name, disabled_icon)
        self.restyle()
        ic.setAlignment(Qt.AlignmentFlag.AlignTop)
        row.addWidget(ic)
        col = QVBoxLayout()
        col.setSpacing(px(6))
        self.title = QLabel(title)
        self.title.setObjectName("noticeTitle")
        self.text = QLabel(text)
        self.text.setObjectName("noticeText")
        self.text.setWordWrap(True)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        col.addWidget(self.title)
        col.addWidget(self.text)
        self.buttons = {}
        for key, label, fn in buttons:
            b = QPushButton(label)
            b.setObjectName("link")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(fn)
            col.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
            self.buttons[key] = b
        row.addLayout(col, 1)
        lay.addLayout(row)
        lay.addStretch(1)

    def restyle(self):
        """X4: the notice's drawn icon in the colours of the mode now in force."""
        px = self.look.px
        name, disabled = self.icon_spec
        maker = icons.disabled_icon if disabled else icons.icon
        self.icon_label.setPixmap(maker(name, px(32)).pixmap(px(32), px(32)))

    def set_text(self, title=None, text=None):
        if title is not None:
            self.title.setText(title)
        if text is not None:
            self.text.setText(text)


# --------------------------------------------------------------------------- Performance
def cpu_times():
    with open("/proc/stat", encoding="ascii") as f:
        parts = f.readline().split()[1:]
    vals = [int(x) for x in parts[:8]]
    idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
    return sum(vals), idle


def meminfo():
    out = {}
    with open("/proc/meminfo", encoding="ascii") as f:
        for line in f:
            k, _, v = line.partition(":")
            v = v.split()
            if v and v[0].isdigit():
                out[k] = int(v[0]) * 1024
    return out


def uptime_s():
    with open("/proc/uptime", encoding="ascii") as f:
        return float(f.read().split()[0])


def fmt_uptime(s):
    d, s = divmod(int(s), 86400)
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return "%d:%02d:%02d:%02d" % (d, h, m, s)


class PerfPage(QWidget):
    """Performance: classic System Monitor overview here. We show the same
    'System Summary' numbers (live while the page is visible) and hand the rest to Task
    Manager's Performance tab."""

    def __init__(self, look, open_taskmgr, fmt):
        super().__init__()
        self.look = look
        self.fmt = fmt
        px = look.px
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(16), px(12), px(16), px(16))
        lay.setSpacing(px(8))
        t = QLabel("Overview of Performance")
        t.setObjectName("noticeTitle")
        lay.addWidget(t)
        intro = QLabel("Computer Management shows a short summary of this computer's processor and memory. "
                       "Task Manager's Performance tab has the graphs for the processor, memory, disks, "
                       "network and graphics card.")
        intro.setObjectName("noticeText")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        b = QPushButton("Open Task Manager's Performance tab")
        b.setObjectName("link")
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(open_taskmgr)
        self.open_button = b
        lay.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        head = QLabel("System Summary")
        head.setObjectName("boxHead")
        lay.addSpacing(px(6))
        lay.addWidget(head)
        self.grid = QTreeWidget()
        self.grid.setObjectName("list")
        self.grid.setRootIsDecorated(False)
        self.grid.setHeaderLabels(["Counter", "Value"])
        self.grid.setColumnWidth(0, px(260))
        self.rows = {}
        for key, name in (("cpu", "Processor: % Processor Time"), ("mem_pct", "Memory: % Committed Bytes In Use"),
                          ("avail", "Memory: Available MBytes"), ("total", "Memory: Physical (MBytes)"),
                          ("swap", "Paging File: % Usage"), ("up", "System: Up Time (d:h:m:s)"),
                          ("procs", "System: Processes")):
            it = QTreeWidgetItem(self.grid, [name, ""])
            self.rows[key] = it
        lay.addWidget(self.grid, 1)
        self.prev = None
        self.values = {}
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.sample)

    def sample(self):
        try:
            total, idle = cpu_times()
            if self.prev:
                dt, di = total - self.prev[0], idle - self.prev[1]
                self.values["cpu"] = 100.0 * (dt - di) / dt if dt > 0 else 0.0
            self.prev = (total, idle)
            m = meminfo()
            avail = m.get("MemAvailable", 0)
            tot = m.get("MemTotal", 1)
            self.values["mem_pct"] = 100.0 * (tot - avail) / tot
            self.values["avail"] = avail // (1024 * 1024)
            self.values["total"] = tot // (1024 * 1024)
            st, sf = m.get("SwapTotal", 0), m.get("SwapFree", 0)
            self.values["swap"] = 100.0 * (st - sf) / st if st else 0.0
            self.values["up"] = uptime_s()
            self.values["procs"] = sum(1 for n in os.listdir("/proc") if n.isdigit())
        except (OSError, ValueError, IndexError):
            return
        f = self.fmt
        for key, it in self.rows.items():
            v = self.values.get(key)
            if v is None:
                it.setText(1, "")
            elif key in ("cpu", "mem_pct", "swap"):
                it.setText(1, f.num(v, 1) if f else "%.1f" % v)
            elif key == "up":
                it.setText(1, fmt_uptime(v))
            else:
                it.setText(1, f.num(v, 0) if f else str(v))

    def showEvent(self, ev):
        super().showEvent(ev)
        self.sample()
        self.timer.start()

    def hideEvent(self, ev):
        super().hideEvent(ev)
        self.timer.stop()


# --------------------------------------------------------------------------- Local Users and Groups
class AccountDialog(QDialog):
    """'<name> Properties' for a user or a group, read-only (lusrmgr's General / Member Of /
    Members tabs) with the pointer to Settings."""

    def __init__(self, look, parent, snap, account=None, group=None, open_settings=None):
        super().__init__(parent)
        px = look.px
        name = account.name if account else group.name
        self.setWindowTitle("%s Properties" % name)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(8), px(8), px(8), px(8))
        tabs = QTabWidget()
        lay.addWidget(tabs)

        def ro(text):
            e = QLineEdit(text)
            e.setReadOnly(True)
            return e

        page = QWidget()
        page.setObjectName("page")
        form = QFormLayout(page)
        form.setContentsMargins(px(10), px(10), px(10), px(10))
        head = QLabel(name)
        head.setObjectName("extName")
        form.addRow(head)
        if account:
            form.addRow("Full name:", ro(account.full))
            form.addRow("Description:", ro(account.description))
            form.addRow("User ID:", ro(str(account.uid)))
            form.addRow("Primary group:", ro(account.primary))
            form.addRow("Home folder:", ro(account.home))
            form.addRow("Shell:", ro(account.shell))
            cb = QCheckBox("Account can't sign in (no login shell)")
            cb.setChecked(not account.can_sign_in)
            cb.setEnabled(False)
            form.addRow(cb)
            ad = QCheckBox("Administrator (member of sudo)")
            ad.setChecked(account.admin)
            ad.setEnabled(False)
            form.addRow(ad)
            tabs.addTab(page, "General")
            mem = QWidget()
            mem.setObjectName("page")
            ml = QVBoxLayout(mem)
            ml.addWidget(QLabel("Member of:"))
            t = QTreeWidget()
            t.setObjectName("members")
            t.setHeaderHidden(True)
            t.setRootIsDecorated(False)
            for g in account.groups:
                it = QTreeWidgetItem(t, [g])
                it.setIcon(0, icons.icon("group", px(16)))
            ml.addWidget(t)
            tabs.addTab(mem, "Member Of")
        else:
            form.addRow("Description:", ro(group.description))
            form.addRow("Group ID:", ro(str(group.gid)))
            form.addRow(QLabel("Members:"))
            t = QTreeWidget()
            t.setObjectName("members")
            t.setHeaderHidden(True)
            t.setRootIsDecorated(False)
            for m in group.all_members():
                it = QTreeWidgetItem(t, [m + ("  (primary group)" if m in group.primary_of and m not in group.members else "")])
                it.setIcon(0, icons.icon("user", px(16)))
            form.addRow(t)
            tabs.addTab(page, "General")
        note = QLabel(SETTINGS_ACCOUNTS + " This list is read-only.")
        note.setObjectName("dim")
        note.setWordWrap(True)
        lay.addWidget(note)
        box = self.box = QDialogButtonBox()
        self.settings_button = None
        self.add_settings_button(open_settings)
        ok = box.addButton(QDialogButtonBox.StandardButton.Ok)
        ok.clicked.connect(self.accept)
        lay.addWidget(box)
        self.resize(px(400), px(470))

    def add_settings_button(self, open_settings):
        """'Open Settings > Accounts' (once: Settings' page list is asked in the background)."""
        if open_settings is None or self.settings_button is not None:
            return
        sb = self.settings_button = self.box.addButton("Open Settings > Accounts", QDialogButtonBox.ButtonRole.ActionRole)
        sb.clicked.connect(open_settings)
