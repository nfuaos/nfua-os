"""Dialogs: Filter Current Log, Find, Log Properties, Event Properties, custom time range."""

import os
import time

from PyQt6.QtCore import QDateTime, Qt, pyqtSignal
from PyQt6.QtGui import QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDateTimeEdit, QDialog, QDialogButtonBox, QFormLayout,
                             QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                             QPushButton, QRadioButton, QTabWidget, QVBoxLayout, QWidget)

import journal as J
import style as S

RANGES = [("Any time", None), ("Last hour", 3600), ("Last 12 hours", 12 * 3600), ("Last 24 hours", 86400),
          ("Last 7 days", 7 * 86400), ("Last 30 days", 30 * 86400), ("Custom range...", "custom")]


class CheckCombo(QComboBox):
    """Combo box with check boxes; shows the checked items joined, or a placeholder."""

    def __init__(self, placeholder, items, checked=(), parent=None):
        super().__init__(parent)
        self.placeholder = placeholder
        self.model_ = QStandardItemModel(self)
        for text in items:
            it = QStandardItem(text)
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            it.setData(Qt.CheckState.Checked if text in checked else Qt.CheckState.Unchecked,
                       Qt.ItemDataRole.CheckStateRole)
            self.model_.appendRow(it)
        self.setModel(self.model_)
        self.setMaxVisibleItems(18)
        self.view().pressed.connect(self._toggle)
        self._keep_open = False
        self.setEditable(True)
        self.lineEdit().setReadOnly(True)
        self.lineEdit().installEventFilter(self)
        self._refresh_text()

    def eventFilter(self, obj, e):
        if obj is self.lineEdit() and e.type() == e.Type.MouseButtonPress:
            self.showPopup()
            return True
        return False

    def _toggle(self, index):
        it = self.model_.itemFromIndex(index)
        it.setCheckState(Qt.CheckState.Unchecked if it.checkState() == Qt.CheckState.Checked
                         else Qt.CheckState.Checked)
        self._keep_open = True
        self._refresh_text()

    def hidePopup(self):
        if self._keep_open:
            self._keep_open = False
            return
        super().hidePopup()
        self._refresh_text()

    def checked(self):
        return [self.model_.item(i).text() for i in range(self.model_.rowCount())
                if self.model_.item(i).checkState() == Qt.CheckState.Checked]

    def clear_checks(self):
        for i in range(self.model_.rowCount()):
            self.model_.item(i).setCheckState(Qt.CheckState.Unchecked)
        self._refresh_text()

    def _refresh_text(self):
        c = self.checked()
        self.lineEdit().setText(", ".join(c) if c else self.placeholder)
        self.lineEdit().setCursorPosition(0)


class RangeDialog(QDialog):
    def __init__(self, since, until, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Custom Range")
        lay = QFormLayout(self)
        now = QDateTime.currentDateTime()
        self.a = QDateTimeEdit(QDateTime.fromMSecsSinceEpoch(since // 1000) if since else now.addDays(-1))
        self.b = QDateTimeEdit(QDateTime.fromMSecsSinceEpoch(until // 1000) if until else now)
        for w in (self.a, self.b):
            w.setDisplayFormat("dd.MM.yyyy HH:mm:ss")
            w.setCalendarPopup(True)
        lay.addRow("From:", self.a)
        lay.addRow("To:", self.b)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addRow(bb)

    def values(self):
        return self.a.dateTime().toMSecsSinceEpoch() * 1000, self.b.dateTime().toMSecsSinceEpoch() * 1000 + 999999


class FilterDialog(QDialog):
    """The "Filter Current Log" dialog (Filter tab)."""

    def __init__(self, flt, log_name, sources, categories, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Filter Current Log")
        self.flt = flt.copy()
        # a custom range ("From A to B" from Custom range..., or "From A" from --since) has fixed times and
        # no "Last N" length; "Any time" has no times: only the first comes back as the custom row
        custom = (self.flt.since is not None or self.flt.until is not None) and not self.flt.range_secs
        self.custom = (self.flt.since, self.flt.until) if custom else (None, None)
        outer = QVBoxLayout(self)
        tabs = QTabWidget()
        outer.addWidget(tabs)
        page = QWidget()
        tabs.addTab(page, "Filter")
        g = QGridLayout(page)
        g.setContentsMargins(12, 12, 12, 12)
        g.setVerticalSpacing(8)
        g.setColumnMinimumWidth(1, 330)
        r = 0
        g.addWidget(QLabel("Logged:"), r, 0)
        self.when = QComboBox()
        for name, _ in RANGES:
            self.when.addItem(name)
        idx = next((i for i, (n, _) in enumerate(RANGES) if n == self.flt.range_name), 0)
        if custom:
            idx = len(RANGES) - 1
            self.when.setItemText(idx, self._custom_name())
        self.when.setCurrentIndex(idx)
        self.when.activated.connect(self._when_changed)
        g.addWidget(self.when, r, 1)
        r += 1
        g.addWidget(QLabel("Event level:"), r, 0, Qt.AlignmentFlag.AlignTop)
        lv = QGridLayout()
        lv.setVerticalSpacing(6)
        lv.setHorizontalSpacing(18)
        self.lvl = {}
        for (row, col), (level, text) in zip(((0, 0), (1, 0), (0, 1), (1, 1)),
                                            ((J.CRITICAL, "Critical"), (J.ERROR, "Error"),
                                             (J.WARNING, "Warning"), (J.INFORMATION, "Information"))):
            cb = QCheckBox(text)
            cb.setChecked(level in self.flt.levels)
            cb.setIcon(S.level_icon(level))
            self.lvl[level] = cb
            lv.addWidget(cb, row, col)
        verbose = QCheckBox("Verbose")
        verbose.setEnabled(False)
        verbose.setToolTip("The journal's debug messages are shown as Information")
        lv.addWidget(verbose, 0, 2)
        g.addLayout(lv, r, 1)
        r += 1
        line = QFrame()
        line.setObjectName("line")
        line.setFixedHeight(1)
        g.addWidget(line, r, 0, 1, 2)
        r += 1
        g.addWidget(QLabel("Event log:"), r, 0)
        logs = QLineEdit(log_name)
        logs.setEnabled(False)
        g.addWidget(logs, r, 1)
        r += 1
        g.addWidget(QLabel("Event sources:"), r, 0)
        self.sources = CheckCombo("<All Sources>", sorted(set(sources), key=str.lower), self.flt.sources)
        g.addWidget(self.sources, r, 1)
        r += 1
        hint = QLabel("Includes/Excludes Event IDs: Enter ID numbers and/or ID ranges separated by commas. "
                      "To exclude criteria, type a minus sign first. For example 1,3,5-99,-76")
        hint.setWordWrap(True)
        hint.setMinimumHeight(hint.fontMetrics().lineSpacing() * 2 + 6)
        g.addWidget(hint, r, 0, 1, 2)
        r += 1
        self.ids = QLineEdit(self.flt.ids_text)
        self.ids.setPlaceholderText("<All Event IDs>")
        g.addWidget(self.ids, r, 0, 1, 2)
        r += 1
        g.addWidget(QLabel("Task category:"), r, 0)
        self.cats = CheckCombo("", sorted(set(categories)), self.flt.categories)
        g.addWidget(self.cats, r, 1)
        r += 1
        g.addWidget(QLabel("Keywords:"), r, 0)
        self.kw = QLineEdit(self.flt.keywords)
        self.kw.setPlaceholderText("Words that must appear in the message")
        g.addWidget(self.kw, r, 1)
        r += 1
        g.addWidget(QLabel("User:"), r, 0)
        self.user = QLineEdit(", ".join(J.user_name(u) for u in sorted(self.flt.users)))
        self.user.setPlaceholderText("<All Users>")
        g.addWidget(self.user, r, 1)
        r += 1
        g.addWidget(QLabel("Computer(s):"), r, 0)
        comp = QLineEdit()
        comp.setPlaceholderText("<All Computers>")
        comp.setEnabled(False)
        g.addWidget(comp, r, 1)
        r += 1
        g.setRowStretch(r, 1)
        clear = QPushButton("Clear")
        clear.clicked.connect(self._clear)
        hb = QHBoxLayout()
        hb.addStretch(1)
        hb.addWidget(clear)
        g.addLayout(hb, r + 1, 0, 1, 2)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        outer.addWidget(bb)

    def _when_changed(self, idx):
        name, secs = RANGES[idx]
        if secs == "custom":
            d = RangeDialog(*self.custom, parent=self)
            if d.exec() == QDialog.DialogCode.Accepted:
                self.custom = d.values()
                self.when.setItemText(idx, self._custom_name())
            elif self.custom == (None, None):
                self.when.setCurrentIndex(0)

    def _custom_name(self):
        a, b = self.custom
        if b is None:                     # --since: open-ended
            return f"From {J.fmt_time(a)}"
        if a is None:
            return f"To {J.fmt_time(b)}"
        return f"From {J.fmt_time(a)} to {J.fmt_time(b)}"

    def _clear(self):
        self.when.setCurrentIndex(0)
        for cb in self.lvl.values():
            cb.setChecked(False)
        self.sources.clear_checks()
        self.cats.clear_checks()
        self.ids.clear()
        self.kw.clear()
        self.user.clear()

    def _ok(self):
        f = J.Filter()
        f.levels = {lv for lv, cb in self.lvl.items() if cb.isChecked()}
        idx = self.when.currentIndex()
        name, secs = RANGES[idx]
        if secs == "custom" and self.custom != (None, None):
            f.since, f.until = self.custom
            f.range_name = self._custom_name()
        elif isinstance(secs, int):
            f.since = int((time.time() - secs) * 1_000_000)
            f.range_name = name
            f.range_secs = secs
        f.sources = set(self.sources.checked())
        f.categories = set(self.cats.checked())
        f.keywords = self.kw.text().strip()
        ids = self.ids.text().strip()
        if ids:
            try:
                J.parse_ids(ids)
            except ValueError:
                QMessageBox.warning(self, "Event Viewer",
                                    "The event ID list is not valid. Use numbers 0-65535 and ranges separated "
                                    "by commas, for example 1,3,5-99,-76.")
                return
        f.ids_text = ids
        users = set()
        for name in [u.strip() for u in self.user.text().split(",") if u.strip()]:
            if name.isdigit():
                users.add(int(name))
                continue
            try:
                import pwd
                users.add(pwd.getpwnam(name).pw_uid)
            except KeyError:
                QMessageBox.warning(self, "Event Viewer", f"There is no user named \"{name}\".")
                return
        f.users = users
        self.flt = f
        self.accept()


class FindDialog(QDialog):
    find = pyqtSignal(str, bool, bool)      # text, match case, down

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Find")
        self.setModal(False)
        g = QGridLayout(self)
        g.addWidget(QLabel("Find what:"), 0, 0)
        self.text = QLineEdit()
        self.text.setMinimumWidth(260)
        g.addWidget(self.text, 0, 1, 1, 2)
        self.next = QPushButton("Find Next")
        self.next.setDefault(True)
        self.next.clicked.connect(self._go)
        g.addWidget(self.next, 0, 3)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.close)
        g.addWidget(cancel, 1, 3)
        self.case = QCheckBox("Match case")
        g.addWidget(self.case, 1, 0, 1, 2)
        box = QGroupBox("Direction")
        hb = QHBoxLayout(box)
        self.up = QRadioButton("Up")
        self.down = QRadioButton("Down")
        self.down.setChecked(True)
        hb.addWidget(self.up)
        hb.addWidget(self.down)
        g.addWidget(box, 1, 2, 2, 1)
        self.status = QLabel("")
        self.status.setProperty("role", "dim")
        g.addWidget(self.status, 3, 0, 1, 4)

    def _go(self):
        if self.text.text():
            self.find.emit(self.text.text(), self.case.isChecked(), self.down.isChecked())


def _grid(rows):
    w = QWidget()
    g = QGridLayout(w)
    g.setContentsMargins(0, 0, 0, 0)
    g.setHorizontalSpacing(14)
    g.setVerticalSpacing(6)
    for r, (k, v) in enumerate(rows):
        a = QLabel(k)
        a.setProperty("role", "dim")
        b = QLabel(v)
        b.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        b.setWordWrap(True)
        g.addWidget(a, r, 0, Qt.AlignmentFlag.AlignTop)
        g.addWidget(b, r, 1)
    g.setColumnStretch(1, 1)
    return w


def _size(n):
    if n < 1024:
        return f"{J.fmt.num(n)} bytes"
    for k, unit in enumerate(("KB", "MB", "GB", "TB"), 1):
        if n < 1024 ** (k + 1) or unit == "TB":
            return f"{J.fmt.num(n / 1024 ** k, 1)} {unit} ({J.fmt.num(n)} bytes)"


class LogPropertiesDialog(QDialog):
    def __init__(self, spec, store, boot_text, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Log Properties - {spec.name} (Type: Administrative)")
        self.setMinimumWidth(700)
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        lay.addWidget(tabs)
        size, nfiles, newest, oldest = J.journal_size(spec)
        if spec.kind == "setup":
            where = "/var/log/apt/history.log*, /var/log/dpkg.log*"
            source = "apt and dpkg log files"
        elif spec.kind == "crashes":
            where = J._test_env_path("EVENTVIEWER_COREDUMP_DIR") or "/var/lib/systemd/coredump"
            source = "systemd-coredump (coredumpctl and core dump files)"
        elif spec.files:
            where = ", ".join(spec.files)
            source = "Saved journal files"
        else:
            where = "/var/log/journal/" + (os.listdir("/var/log/journal")[0] if os.path.isdir("/var/log/journal")
                                            and os.listdir("/var/log/journal") else "")
            source = {J.CURRENT_USER: "Journal files of the current user (user-%d)" % os.getuid(),
                      J.SYSTEM: "System journal files"}.get(spec.flags, "All local journal files")
        shown = J.fmt.num(store.n) + ("" if store.history_done else " (still loading)")
        rows = [("Full Name:", spec.path or spec.name), ("Log path:", where), ("Read from:", source)]
        if spec.matches:
            m = " ".join(spec.matches)
            rows.append(("Journal match:", m if len(m) < 400 else m[:400] + " ..."))
        rows += [("Log size:", _size(size) + (f" in {nfiles} files" if nfiles else "")),
                 ("Modified:", J.fmt_time(newest * 1e6) if newest else "-"),
                 ("Oldest file:", J.fmt_time(oldest * 1e6) if oldest else "-"),
                 ("Number of events:", shown + (f"   ({boot_text})" if boot_text else ""))]
        if store.n:
            rows.append(("Time span:", f"{J.fmt_time(min(store.rt[store.n - 1], store.rt[0]))} - "
                                       f"{J.fmt_time(max(store.rt[0], store.rt[store.n - 1]))}"))
        if spec.kind not in ("setup", "crashes"):
            rows += [("Maximum log size:", J.journald_max_use()),
                     ("When full:", "Overwrite events as needed (oldest events first, by journald)")]
        page = QWidget()
        v = QVBoxLayout(page)
        v.addWidget(_grid(rows))
        en = QCheckBox("Enable logging")
        en.setChecked(True)
        en.setEnabled(False)
        v.addWidget(en)
        v.addStretch(1)
        tabs.addTab(page, "General")
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
