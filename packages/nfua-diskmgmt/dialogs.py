"""The Disk Management dialogs for the changes, and the confirmations of the three tiers.

    FormatDialog, ShrinkDialog, ExtendDialog, NewVolumeWizard, PathsDialog / AddPathDialog,
    InitializeDialog         collect the parameters (nothing is changed by them)
    ConfirmB                 tier B: red band, what is on it, before / after, the exact udisks calls
                             (dry run), the label or model typed, OK after 5 s; Cancel is the default
    question_c()             tier C: the usual question with the dry run under Show Details
    in_use_box()             a mounted volume is unmounted first: its own question
"""

import os
import time

from PyQt6.QtCore import QRect, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame,
                             QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QRadioButton,
                             QSizePolicy, QSpacerItem, QSpinBox, QStyle, QVBoxLayout, QWidget, QWizard,
                             QWizardPage)

import actions
import disks
import look as looks
from nfua_common import paths
from nfua_common.qt import filedialog     # Browse: the shell's own dialog (portal), Qt's as fallback

MiB = 1024 * 1024
FS_NAMES = {"ntfs": "NTFS", "exfat": "exFAT", "vfat": "FAT32", "ext4": "ext4"}
LETTER_WHY = ("Drive letters belong to the Explorer, which does not answer for them yet "
              "(explorer --letters). Mount folders work here.")


def key_note(v):
    if v.uuid:
        return "The letter follows the volume's UUID (%s), not its label or partition." % v.uuid
    return "This volume has no UUID: its letter follows its label (%s), not the partition." % (v.label or v.path)


def _swappable_drives(v, info):
    """Non-system physical drives holding a drive letter that can be swapped in 1 click (never C:,
    network shares, mapped folders, or optical drives)."""
    if not info:
        return []
    cur = (v.letter or "").upper()
    seen = set(info.get("free", []))
    out = []
    for other in info.get("drives", []):
        let = str(other.get("letter") or "").strip().rstrip(":").upper()
        if not let or let == "-" or len(let) != 1 or not ("A" <= let <= "Z") or let == "C" or let == cur or let in seen:
            continue
        if other.get("key") == "/" or other.get("kind") in ("os", "optical") or other.get("mount") == "/":
            continue
        dev = other.get("dev")
        if other.get("network") or not dev or str(dev).startswith("/dev/sr"):
            continue
        if dev == v.path:
            continue
        seen.add(let)
        out.append((let, other))
    return out


def _populate_letter_combo(combo, v, info):
    """Fill `combo` with free letters first, then swappable in-use non-system letters."""
    combo.clear()
    for x in (info or {}).get("free", []):
        combo.addItem(x, (x, None))
    for let, other in _swappable_drives(v, info):
        oname = other.get("label") or other.get("key") or let
        combo.addItem("%s:  (in use by %s — swap)" % (let, oname), (let, other))


def _swap_note_text(v, combo):
    data = combo.currentData()
    if isinstance(data, tuple) and len(data) == 2 and data[1] is not None:
        letter, other = data
        oname = other.get("label") or other.get("key") or letter
        if v.letter:
            return "Clicking OK swaps letters: %s gets %s:, and %s gets %s:." % (v.name, letter, oname, v.letter)
        return "Clicking OK moves %s: to %s and leaves %s without a drive letter." % (letter, v.name, oname)
    return key_note(v)
COMPRESS_WHY = "NTFS compression is not available on Linux."
ALLOC_WHY = "The file system's default cluster size is used."
NOFORMAT_WHY = "udisks creates and formats a new partition in one step."


def confirm_delay():
    try:
        return max(0.0, float(paths.test_env("NFUA_DISKMGMT_CONFIRM_DELAY", "5")))
    except ValueError:
        return 5.0


def mb(n):
    return int(n // MiB)


def _buttons(ok_text="OK", cancel_text="Cancel", default_ok=True):
    row = QHBoxLayout()
    row.addStretch(1)
    ok = QPushButton(ok_text)
    cancel = QPushButton(cancel_text)
    ok.setDefault(default_ok)
    ok.setAutoDefault(default_ok)
    cancel.setDefault(not default_ok)
    cancel.setAutoDefault(not default_ok)
    row.addWidget(ok)
    row.addWidget(cancel)
    return row, ok, cancel


class _Dialog(QDialog):
    def __init__(self, look, title, parent=None):
        super().__init__(parent)
        self.look = look
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        px = look.px
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(px(11), px(11), px(11), px(11))
        self.v.setSpacing(px(8))

    def grid(self):
        g = QGridLayout()
        g.setHorizontalSpacing(self.look.px(10))
        g.setVerticalSpacing(self.look.px(7))
        self.v.addLayout(g)
        return g

    def finish(self, ok_text="OK", default_ok=True):
        row, self.ok, self.cancel = _buttons(ok_text, default_ok=default_ok)
        self.ok.clicked.connect(self.accept)
        self.cancel.clicked.connect(self.reject)
        self.v.addStretch(1)
        self.v.addLayout(row)


def _disabled(w, why):
    w.setEnabled(False)
    w.setToolTip("<qt>%s</qt>" % why)
    w.setStatusTip(why)
    return w


def _build_danger_band(look, d):
    band = QFrame()
    band.setObjectName("dangerband")
    bl = QVBoxLayout(band)
    px = look.px
    bl.setContentsMargins(px(10), px(7), px(10), px(7))
    head = QLabel("This erases the whole USB drive: %s (%s)." % (d.display_model, disks.gb(d.size)))
    head.setObjectName("dangertitle")
    head.setWordWrap(True)
    bl.addWidget(head)
    gone = ["%s - %s, %s" % (x.name, x.fs_name or "no file system", disks.gb(x.size)) for x in d.volumes]
    sub = QLabel(("Every partition on it goes:\n" + "\n".join("\u2022 " + x for x in gone)) if gone else
                 "Everything on it goes.")
    sub.setObjectName("dangertext")
    sub.setWordWrap(True)
    bl.addWidget(sub)
    bl.addWidget(_dlabel("It gets a new partition table and one volume over the full size.", "dangertext"))
    return band, gone


class FormatDialog(_Dialog):
    """The 'Format G:' dialog. Given a DISK (a removable drive, Clean and Format), the whole-drive
    form: it says plainly that the whole USB drive is erased and lists what goes."""

    def __init__(self, look, v, parent=None):
        self.item = v
        self.whole = v.kind == "disk"
        self.disk = v if self.whole else getattr(v, "disk", None)
        title = ("Format USB Drive - %s" % v.display_model) if self.whole else \
            "Format %s" % ("%s:" % v.letter if v.letter else v.name)
        super().__init__(look, title, parent)
        self.band = None
        self.erased = []
        d = self.disk
        reclaimable = (
            not self.whole
            and d is not None
            and actions.removable(d)
            and not actions.wipe_why(d)
            and (len(d.volumes) > 1 or (d.size > 0 and v.size * 10 < d.size * 9))
        )
        if self.whole:
            self.setObjectName("formatwhole")
            self.band, self.erased = _build_danger_band(look, d)
            self.v.addWidget(self.band)
        elif reclaimable:
            self.band, self.erased = _build_danger_band(look, d)
            self.band.setVisible(False)
            self.v.addWidget(self.band)
        g = self.grid()
        self.cap = QLabel(disks.gb(v.size))
        self.label = QLineEdit("USB" if self.whole else v.label)
        self.fs = QComboBox()
        cur = "exfat" if self.whole else (v.fstype if v.fstype in actions.FS_CHOICES else "ntfs")
        self._populate_fs(v.size, cur)
        self.alloc = _disabled(QComboBox(), ALLOC_WHY)
        self.alloc.addItem("Default")
        rows = [("Capacity:", self.cap), ("&Volume label:", self.label), ("&File system:", self.fs),
                ("&Allocation unit size:", self.alloc)]
        for r, (name, w) in enumerate(rows):
            lab = QLabel(name)
            lab.setBuddy(w)
            g.addWidget(lab, r, 0)
            g.addWidget(w, r, 1)
        g.setColumnStretch(1, 1)
        self.quick = QCheckBox("&Perform a quick format")
        self.quick.setChecked(True)
        self.quick.setToolTip("Unticked: udisks writes zeros over the whole volume first (slow).")
        self.compress = _disabled(QCheckBox("&Enable file and folder compression"), COMPRESS_WHY)
        self.v.addWidget(self.quick)
        self.v.addWidget(self.compress)
        self.reclaim_check = None
        if reclaimable:
            self.reclaim_check = QCheckBox("Reclaim full USB drive capacity (erase all partitions into one volume)")
            self.reclaim_check.setChecked(False)
            self.reclaim_check.toggled.connect(self._on_reclaim_toggled)
            self.v.addWidget(self.reclaim_check)
        self.finish("&Erase and Format" if self.whole else "OK", default_ok=not self.whole)
        self.defaults_btn = QPushButton("Restore device defaults")
        self.defaults_btn.setAutoDefault(False)
        self.defaults_btn.setDefault(False)
        self.defaults_btn.clicked.connect(self.restore_defaults)
        btn_row = self.v.itemAt(self.v.count() - 1).layout()
        btn_row.insertWidget(0, self.defaults_btn)
        if self.whole:
            self.ok.setObjectName("dangerok")
        hint = self.sizeHint()
        self.resize(max(look.px(420 if self.whole else 380), hint.width()), hint.height())

    def _populate_fs(self, size, prefer=None):
        self.fs.clear()
        for f in actions.fs_choices(size):
            self.fs.addItem(FS_NAMES[f], f)
        idx = self.fs.findData(prefer) if prefer else -1
        if idx < 0 and self.is_reclaim_whole():
            idx = self.fs.findData("exfat")
        self.fs.setCurrentIndex(max(0, idx))

    def is_reclaim_whole(self):
        return bool(self.reclaim_check is not None and self.reclaim_check.isChecked())

    def active_size(self):
        if self.whole or self.is_reclaim_whole():
            return self.disk.size
        return self.item.size

    def restore_defaults(self):
        want = "vfat" if self.active_size() <= actions.FAT32_MAX else "exfat"
        idx = self.fs.findData(want)
        self.fs.setCurrentIndex(max(0, idx))
        self.alloc.setCurrentIndex(0)
        self.label.setText("")
        self.quick.setChecked(True)

    def _on_reclaim_toggled(self, checked):
        prev_fs = self.fs.currentData()
        if self.band is not None:
            self.band.setVisible(checked)
        self.cap.setText(disks.gb(self.active_size()))
        self._populate_fs(self.active_size(), prev_fs)
        self.ok.setText("&Erase and Format" if checked else "OK")
        self.ok.setObjectName("dangerok" if checked else "")
        self.ok.setDefault(not checked)
        self.ok.setAutoDefault(not checked)
        self.cancel.setDefault(checked)
        self.cancel.setAutoDefault(checked)
        self.ok.style().unpolish(self.ok)
        self.ok.style().polish(self.ok)
        self.ok.update()
        self.v.activate()
        hint = self.sizeHint()
        self.resize(max(self.width(), hint.width()), hint.height())

    def values(self):
        reclaim = self.is_reclaim_whole()
        out = {
            "label": self.label.text(),
            "fs": self.fs.currentData(),
            "quick": self.quick.isChecked(),
            "reclaim_whole": reclaim,
        }
        if self.disk is not None:
            out["disk"] = self.disk.path
            out["disk_id"] = self.disk.id
        return out


def _dlabel(text, name):
    w = QLabel(text)
    w.setObjectName(name)
    w.setWordWrap(True)
    return w


class ShrinkDialog(_Dialog):
    """The 'Shrink G:' dialog with the real (or estimated) minimum."""

    def __init__(self, look, v, room, parent=None):
        super().__init__(look, "Shrink %s" % ("%s:" % v.letter if v.letter else v.name), parent)
        self.room = room
        g = self.grid()
        self.before = QLabel(str(mb(room["size"])))
        self.avail = QLabel(str(mb(room["max"])))
        self.amount = QSpinBox()
        self.amount.setRange(0 if room["max"] < MiB else 1, max(0, mb(room["max"])))
        self.amount.setValue(mb(room["max"]))
        self.amount.setGroupSeparatorShown(False)
        self.after = QLabel()
        rows = (("Total size before shrink in MB:", self.before), ("Size of available shrink space in MB:", self.avail),
                ("Enter the amount of space to shrink in MB:", self.amount), ("Total size after shrink in MB:", self.after))
        for r, (name, w) in enumerate(rows):
            g.addWidget(QLabel(name), r, 0)
            g.addWidget(w, r, 1, Qt.AlignmentFlag.AlignRight if not isinstance(w, QSpinBox) else Qt.AlignmentFlag.AlignLeft)
        g.setColumnStretch(0, 1)
        note = QLabel("You cannot shrink a volume beyond the space its files need. The minimum here comes %s." %
                      ("from the file system's own tool (%s)" % room["how"][5:] if room["how"].startswith("from ")
                       else "as an %s" % room["how"]))
        note.setWordWrap(True)
        note.setObjectName("reason")
        self.v.addWidget(note)
        self.amount.valueChanged.connect(self.update_after)
        self.update_after()
        self.finish("&Shrink")
        self.ok.setEnabled(room["max"] >= MiB)
        self.resize(look.px(440), self.sizeHint().height())

    def update_after(self, *_a):
        self.after.setText(str(mb(self.room["size"]) - self.amount.value()))

    def values(self):
        return {"amount": self.amount.value() * MiB}


class ExtendDialog(_Dialog):
    def __init__(self, look, v, gap, parent=None):
        super().__init__(look, "Extend Volume Wizard", parent)
        self.v.addWidget(QLabel("You can extend %s into the unallocated space after it on %s." % (v.name, v.disk.name)))
        g = self.grid()
        self.amount = QSpinBox()
        self.amount.setRange(1, max(1, mb(gap.size)))
        self.amount.setValue(mb(gap.size))
        self.amount.setGroupSeparatorShown(False)
        rows = (("Total volume size in megabytes (MB):", QLabel(str(mb(v.size)))),
                ("Maximum available space in MB:", QLabel(str(mb(gap.size)))),
                ("Select the amount of space in MB:", self.amount))
        for r, (name, w) in enumerate(rows):
            g.addWidget(QLabel(name), r, 0)
            g.addWidget(w, r, 1)
        g.setColumnStretch(0, 1)
        self.finish("&Finish")
        self.resize(look.px(420), self.sizeHint().height())

    def values(self):
        return {"amount": self.amount.value() * MiB}


class AddPathDialog(_Dialog):
    """'Add Drive Letter or Path': the letter is the Explorer's (greyed), a mount folder works."""

    def __init__(self, look, v, parent=None, browse=True, info=None):
        super().__init__(look, "Add Drive Letter or Path", parent)
        self.v.addWidget(QLabel("Add a new drive letter or path for %s." % v.name))
        self.r_letter = QRadioButton("&Assign the following drive letter:")
        self.letters = QComboBox()
        _populate_letter_combo(self.letters, v, info)
        why = ""
        if info is None:
            why = LETTER_WHY
        elif v.letter:
            why = "%s already has the letter %s: (use Change)." % (v.name, v.letter)
        elif v.is_efi:
            why = "An EFI System Partition gets no drive letter."
        elif not self.letters.count():
            why = "No drive letter is free."
        if why:
            _disabled(self.r_letter, why)
            _disabled(self.letters, why)
        row = QHBoxLayout()
        row.addWidget(self.r_letter)
        row.addWidget(self.letters)
        row.addStretch(1)
        self.v.addLayout(row)
        if not why:
            note = QLabel(_swap_note_text(v, self.letters))
            note.setObjectName("reason")
            note.setWordWrap(True)
            self.v.addWidget(note)
            self.letters.currentIndexChanged.connect(lambda *_: note.setText(_swap_note_text(v, self.letters)))
            self.letters.activated.connect(lambda *_: self.r_letter.setChecked(True))
        self.r_path = QRadioButton("&Mount in the following empty folder:")
        self.r_path.setChecked(True)
        self.v.addWidget(self.r_path)
        row = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setPlaceholderText("/mnt/data")
        row.addWidget(self.path, 1)
        b = QPushButton("B&rowse...")
        b.clicked.connect(self.browse)
        b.setEnabled(browse)
        row.addWidget(b)
        self.v.addLayout(row)
        self.finish()
        self.resize(look.px(400), self.sizeHint().height())

    def browse(self):
        d = filedialog.folder(self, "Browse for Drive Path", folder=self.path.text() or "/mnt")
        if d:
            self.path.setText(d)

    def values(self):
        if self.r_letter.isChecked() and self.r_letter.isEnabled():
            data = self.letters.currentData()
            if isinstance(data, tuple) and len(data) == 2:
                return {"op": "letter", "letter": data[0], "swap": data[1] is not None}
            return {"op": "letter", "letter": self.letters.currentText(), "swap": False}
        return {"op": "add", "path": self.path.text().strip()}


class PathsDialog(_Dialog):
    """'Change Drive Letter and Paths for G: (Torrent)'. Each Add / Remove becomes one change
    (planned, confirmed, then sent): `request(op, path)`."""
    request = pyqtSignal(str, str)

    def __init__(self, look, v, paths, parent=None, info=None):
        super().__init__(look, "Change Drive Letter and Paths for %s" % v.name, parent)
        self.vol = v
        self.info = info
        self.swap_pending = False
        self.v.addWidget(QLabel("Allow access to this volume by using the following drive letter and paths:"))
        self.list = QListWidget()
        self.list.setObjectName("paths")
        if v.letter:
            it = QListWidgetItem("%s:" % v.letter)
            it.setData(Qt.ItemDataRole.UserRole, ("letter", v.letter))
            self.list.addItem(it)
        for p in paths:
            it = QListWidgetItem(p)
            it.setData(Qt.ItemDataRole.UserRole, ("path", p))
            self.list.addItem(it)
        for m in v.mounts:
            if m not in paths:
                it = QListWidgetItem("%s  (mounted now, by udisks)" % m)
                it.setData(Qt.ItemDataRole.UserRole, ("mount", m))
                self.list.addItem(it)
        self.list.setMinimumHeight(look.px(90))
        self.v.addWidget(self.list)
        row = QHBoxLayout()
        self.add = QPushButton("&Add...")
        self.change = QPushButton("&Change...")
        self.remove = QPushButton("&Remove")
        for b in (self.add, self.change, self.remove):
            row.addWidget(b)
        row.addStretch(1)
        self.v.addLayout(row)
        if v.letter or info is not None:
            note = QLabel(key_note(v) if info is not None else LETTER_WHY)
            note.setObjectName("reason")
            note.setWordWrap(True)
            self.v.addWidget(note)
        self.add.clicked.connect(self.do_add)
        self.change.clicked.connect(self.do_change)
        self.remove.clicked.connect(self.do_remove)
        self.list.currentItemChanged.connect(self.selection)
        if self.list.count():
            self.list.setCurrentRow(0)
        self.selection()
        self.finish()
        self.resize(look.px(470), look.px(260))

    def selection(self, *_a):
        it = self.list.currentItem()
        kind = it.data(Qt.ItemDataRole.UserRole)[0] if it else ""
        for b in (self.change, self.remove):
            b.setEnabled(False)
            b.setToolTip("")
        if kind == "letter":
            if self.info is None:
                for b in (self.change, self.remove):
                    _disabled(b, LETTER_WHY)
            else:
                for b in (self.change, self.remove):
                    b.setEnabled(True)
                if not self.info.get("free") and not _swappable_drives(self.vol, self.info):
                    _disabled(self.change, "No drive letter is free.")
        elif kind == "mount":
            for b in (self.change, self.remove):
                _disabled(b, "This is where udisks mounted it now (no fstab entry): use Unmount instead.")
        elif kind == "path":
            self.remove.setEnabled(True)
            _disabled(self.change, "Remove the path, then add the new one.")

    def do_add(self):
        d = AddPathDialog(self.look, self.vol, self, info=self.info)
        self.sub = d

        def done(r):
            if r != QDialog.DialogCode.Accepted:
                return
            vals = d.values()
            if vals["op"] == "letter":
                self.swap_pending = bool(vals.get("swap"))
                self.request.emit("letter", vals["letter"])
                self.accept()
            elif vals["path"]:
                self.swap_pending = False
                self.request.emit("add", vals["path"])
                self.accept()
        d.finished.connect(done)
        d.open()
        return d

    def do_change(self):
        d = ChangeLetterDialog(self.look, self.vol, self.info or {}, self)
        self.sub = d

        def done(r):
            if r == QDialog.DialogCode.Accepted:
                self.swap_pending = d.is_swap()
                self.request.emit("letter", d.selected_letter())
                self.accept()
        d.finished.connect(done)
        d.open()
        return d

    def do_remove(self):
        it = self.list.currentItem()
        if it and it.data(Qt.ItemDataRole.UserRole)[0] == "letter":
            self.swap_pending = False
            self.request.emit("letter", "none")
            self.accept()
            return
        if it and it.data(Qt.ItemDataRole.UserRole)[0] == "path":
            self.swap_pending = False
            self.request.emit("remove", it.data(Qt.ItemDataRole.UserRole)[1])
            self.accept()


class ChangeLetterDialog(_Dialog):
    """'Change Drive Letter or Path': a free or swappable letter for the volume."""

    def __init__(self, look, v, info, parent=None):
        super().__init__(look, "Change Drive Letter or Path", parent)
        self.vol = v
        self.v.addWidget(QLabel("Enter a new drive letter or path for %s." % v.name))
        row = QHBoxLayout()
        r = QRadioButton("&Assign the following drive letter:")
        r.setChecked(True)
        self.letters = QComboBox()
        _populate_letter_combo(self.letters, v, info)
        row.addWidget(r)
        row.addWidget(self.letters)
        row.addStretch(1)
        self.v.addLayout(row)
        self.note = QLabel(_swap_note_text(v, self.letters))
        self.note.setObjectName("reason")
        self.note.setWordWrap(True)
        self.v.addWidget(self.note)
        self.letters.currentIndexChanged.connect(lambda *_: self.note.setText(_swap_note_text(self.vol, self.letters)))
        self.finish()
        self.ok.setEnabled(self.letters.count() > 0)
        self.resize(look.px(440), self.sizeHint().height())

    def selected_letter(self):
        data = self.letters.currentData()
        if isinstance(data, tuple) and len(data) == 2:
            return data[0]
        return self.letters.currentText()

    def is_swap(self):
        data = self.letters.currentData()
        return isinstance(data, tuple) and len(data) == 2 and data[1] is not None


class InitializeDialog(_Dialog):
    def __init__(self, look, d, parent=None):
        super().__init__(look, "Initialize Disk", parent)
        lab = QLabel("You must initialize a disk before Logical Disk Manager can access it.")
        lab.setWordWrap(True)
        self.v.addWidget(lab)
        sel = QLabel("&Select disks:")
        self.v.addWidget(sel)
        lst = QListWidget()
        sel.setBuddy(lst)
        it = QListWidgetItem("%s (%s)" % (d.name, d.display_model))
        it.setFlags(Qt.ItemFlag.ItemIsEnabled)
        it.setCheckState(Qt.CheckState.Checked)
        lst.addItem(it)
        lst.setMaximumHeight(look.px(60))
        self.v.addWidget(lst)
        self.v.addWidget(QLabel("Use the following partition style for the selected disks:"))
        self.mbr = QRadioButton("&MBR (Master Boot Record)")
        self.gpt = QRadioButton("&GPT (GUID Partition Table)")
        self.gpt.setChecked(True)
        grp = QButtonGroup(self)
        grp.addButton(self.mbr)
        grp.addButton(self.gpt)
        self.v.addWidget(self.mbr)
        self.v.addWidget(self.gpt)
        note = QLabel("Note: The GPT partition style is not recognized by some older operating systems.")
        note.setWordWrap(True)
        note.setObjectName("reason")
        self.v.addWidget(note)
        self.finish()
        self.resize(look.px(380), self.sizeHint().height())

    def values(self):
        return {"style": "gpt" if self.gpt.isChecked() else "dos"}


class NewVolumeWizard(QWizard):
    """New Simple Volume Wizard: size, letter or path, format, finish."""

    def __init__(self, look, gap, parent=None):
        super().__init__(parent)
        self.look = look
        self.gap = gap
        self.setWindowTitle("New Simple Volume Wizard")
        self.setWizardStyle(QWizard.WizardStyle.ClassicStyle)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        px = look.px
        # welcome
        p = QWizardPage()
        p.setTitle("Welcome to the New Simple Volume Wizard")
        lay = QVBoxLayout(p)
        t = QLabel("This wizard helps you create a simple volume on a disk.\n\nA simple volume can only be on a "
                   "single disk.\n\nTo continue, click Next.")
        t.setWordWrap(True)
        lay.addWidget(t)
        self.addPage(p)
        # size
        p = QWizardPage()
        p.setTitle("Specify Volume Size")
        p.setSubTitle("Choose a volume size that is between the maximum and minimum sizes.")
        g = QGridLayout(p)
        self.size = QSpinBox()
        self.size.setRange(8, max(8, mb(gap.size)))
        self.size.setValue(mb(gap.size))
        self.size.setGroupSeparatorShown(False)
        for r, (name, w) in enumerate((("Maximum disk space in MB:", QLabel(str(mb(gap.size)))),
                                       ("Minimum disk space in MB:", QLabel("8")),
                                       ("&Simple volume size in MB:", self.size))):
            lab = QLabel(name)
            if w is self.size:
                lab.setBuddy(w)
            g.addWidget(lab, r, 0)
            g.addWidget(w, r, 1)
        g.setRowStretch(3, 1)
        self.addPage(p)
        # letter or path
        p = QWizardPage()
        p.setTitle("Assign Drive Letter or Path")
        p.setSubTitle("For easier access, you can assign a drive letter or drive path to your partition.")
        lay = QVBoxLayout(p)
        self.r_letter = _disabled(QRadioButton("&Assign the following drive letter:"),
                                  "Give it a letter after it exists, in Change Drive Letter and Paths: the "
                                  "Explorer keys letters by the volume's UUID.")
        self.r_path = QRadioButton("&Mount in the following empty folder:")
        self.path = QLineEdit()
        self.path.setPlaceholderText("/mnt/data")
        self.r_none = QRadioButton("&Do not assign a drive letter or drive path (udisks mounts it under /run/media)")
        self.r_none.setChecked(True)
        lay.addWidget(self.r_letter)
        lay.addWidget(self.r_path)
        lay.addWidget(self.path)
        lay.addWidget(self.r_none)
        lay.addStretch(1)
        self.path.textEdited.connect(lambda *_: self.r_path.setChecked(True))
        self.addPage(p)
        # format
        p = QWizardPage()
        p.setTitle("Format Partition")
        p.setSubTitle("To store data on this partition, you must format it first.")
        lay = QVBoxLayout(p)
        lay.addWidget(_disabled(QRadioButton("D&o not format this volume"), NOFORMAT_WHY))
        rf = QRadioButton("&Format this volume with the following settings:")
        rf.setChecked(True)
        lay.addWidget(rf)
        g = QGridLayout()
        self.fs = QComboBox()
        for f in actions.fs_choices(gap.size):
            self.fs.addItem(FS_NAMES[f], f)
        self.size.valueChanged.connect(self.fs_list)
        alloc = _disabled(QComboBox(), ALLOC_WHY)
        alloc.addItem("Default")
        self.label = QLineEdit("New Volume")
        for r, (name, w) in enumerate((("&File system:", self.fs), ("&Allocation unit size:", alloc),
                                       ("&Volume label:", self.label))):
            lab = QLabel(name)
            lab.setBuddy(w)
            g.addWidget(lab, r, 0)
            g.addWidget(w, r, 1)
        g.setContentsMargins(px(20), 0, 0, 0)
        lay.addLayout(g)
        self.quick = QCheckBox("&Perform a quick format")
        self.quick.setChecked(True)
        lay.addWidget(self.quick)
        lay.addWidget(_disabled(QCheckBox("&Enable file and folder compression"), COMPRESS_WHY))
        lay.addStretch(1)
        self.addPage(p)
        # finish
        p = QWizardPage()
        p.setTitle("Completing the New Simple Volume Wizard")
        lay = QVBoxLayout(p)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)
        lay.addStretch(1)
        p.initializePage = self.fill_summary
        self.addPage(p)
        self.resize(px(520), px(400))

    def fs_list(self, *_a):
        cur = self.fs.currentData()
        self.fs.clear()
        for f in actions.fs_choices(self.size.value() * MiB):
            self.fs.addItem(FS_NAMES[f], f)
        i = self.fs.findData(cur)
        self.fs.setCurrentIndex(max(0, i))

    def fill_summary(self):
        v = self.values()
        self.summary.setText("You have successfully completed the New Simple Volume Wizard.\n\nYou selected the "
                             "following settings:\n\nVolume type: Simple Volume\nDisk selected: %s\nVolume size: %d MB\n"
                             "Drive letter or path: %s\nFile system: %s\nAllocation unit size: Default\nVolume label: %s\n"
                             "Quick format: %s\n\nTo close this wizard, click Finish." % (
                                 self.gap.disk.name, v["size"] // MiB, v["path"] or "None", FS_NAMES[v["fs"]],
                                 v["label"], "Yes" if v["quick"] else "No"))

    def values(self):
        return {"size": self.size.value() * MiB, "fs": self.fs.currentData(), "label": self.label.text(),
                "quick": self.quick.isChecked(), "path": self.path.text().strip() if self.r_path.isChecked() else ""}


# --------------------------------------------------------------------------------- the strip
class MiniMap(QWidget):
    """One disk as boxes (as in the graphical view) from a plan's before / after list."""

    def __init__(self, look, segs, parent=None):
        super().__init__(parent)
        self.look = look
        self.segs = segs
        self.setMinimumHeight(look.px(48))
        self.setMaximumHeight(look.px(48))

    def paintEvent(self, ev):
        c = looks.C
        px = self.look.px
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(c["map_bg"]))
        p.setFont(self.look.font())
        fm = p.fontMetrics()
        one = max(1, px(1))
        segs = self.segs or [{"kind": "none", "title": "(the disk is gone: powered off)", "size": 1}]
        n = len(segs)
        sep = px(3)
        room = self.width() - sep * (n - 1)
        minw = min(px(70), room // n)
        rest = room - minw * n
        total = sum(max(1, s["size"]) for s in segs) or 1
        x = 0
        for i, s in enumerate(segs):
            w = minw + int(rest * max(1, s["size"]) / total) if i < n - 1 else self.width() - x
            r = QRect(x, 0, w, self.height())
            gap = s["kind"] != "volume"
            p.setPen(QPen(QColor(c["part_line"]), one))
            p.setBrush(QColor(c["part_bg"]))
            p.drawRect(r.adjusted(0, 0, -one, -one))
            p.fillRect(QRect(r.x(), r.y(), r.width(), px(10)), QColor(c["band_free"] if gap else c["band_primary"]))
            if s.get("hl"):
                step = max(4, px(6))
                p.save()
                body = r.adjusted(one, px(10), -one, -one)
                p.setClipRect(body)
                p.setPen(QPen(QColor(c["hatch"]), one))
                h = body.height()
                for k in range(-h, body.width() + step, step):
                    p.drawLine(body.x() + k, body.bottom(), body.x() + k + h, body.bottom() - h)
                p.restore()
            p.setPen(QColor(c["part_text"]))
            lines = [s["title"], ("%s %s" % (disks.gb(s["size"]), s.get("fs", ""))).strip()] if s["kind"] != "none" else [s["title"]]
            y = px(12)
            for ln in lines:
                p.drawText(r.x() + px(4), y + fm.ascent(), fm.elidedText(ln, Qt.TextElideMode.ElideRight, r.width() - px(8)))
                y += fm.height()
            x += w + sep
        p.end()


# --------------------------------------------------------------------------------- tier B
class ConfirmB(QDialog):
    """The red confirmation for another system's disk, a kept backup, or wiping a whole disk."""

    def __init__(self, look, plan, parent=None):
        super().__init__(parent)
        self.look = look
        self.plan = plan
        self.setObjectName("confirmb")
        self.setWindowTitle(plan.title)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        px = look.px
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        band = QFrame()
        band.setObjectName("dangerband")
        bl = QHBoxLayout(band)
        bl.setContentsMargins(px(14), px(10), px(14), px(10))
        ic = QLabel()
        ic.setPixmap(self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxWarning).pixmap(px(32), px(32)))
        bl.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        t = QLabel("%s: %s" % (plan.title, plan.item.name if plan.item.kind != "gap" else plan.disk.name))
        t.setObjectName("dangertitle")
        sub = QLabel("on %s (%s). This cannot be undone." % (plan.disk.name, plan.disk.display_model)
                     if plan.item.kind == "volume" else "%s. This cannot be undone." % plan.disk.display_model)
        sub.setObjectName("dangertext")
        col.addWidget(t)
        col.addWidget(sub)
        bl.addLayout(col, 1)
        outer.addWidget(band)
        body = QWidget()
        body.setObjectName("dangerbody")
        v = QVBoxLayout(body)
        v.setContentsMargins(px(14), px(10), px(14), px(10))
        v.setSpacing(px(7))
        if plan.question:
            q = QLabel(plan.question)
            q.setWordWrap(True)
            v.addWidget(q)
        if plan.warnings:
            h = QLabel("<b>What is on it:</b>")
            v.addWidget(h)
            items = "".join("<tr><td valign='top'>&#8226;&nbsp;</td><td>%s</td></tr>" % _esc(w) for w in plan.warnings)
            w = QLabel("<table cellspacing='0' cellpadding='%d'>%s</table>" % (px(1), items))
            w.setObjectName("warnings")
            w.setWordWrap(True)
            w.setTextFormat(Qt.TextFormat.RichText)
            v.addWidget(w)
        if plan.busy:
            b = QLabel("In use now: " + ", ".join("%s (pid %d)" % (n, pid) for pid, n, _vol in plan.busy))
            b.setWordWrap(True)
            v.addWidget(b)
        g = QGridLayout()
        g.setHorizontalSpacing(px(8))
        g.setVerticalSpacing(px(4))
        g.addWidget(QLabel("Before:"), 0, 0)
        self.before = MiniMap(look, plan.before)
        g.addWidget(self.before, 0, 1)
        g.addWidget(QLabel("After:"), 1, 0)
        self.after = MiniMap(look, plan.after)
        g.addWidget(self.after, 1, 1)
        g.setColumnStretch(1, 1)
        v.addLayout(g)
        v.addWidget(QLabel("Dry run: the exact udisks calls (the administrator password is asked for each):"))
        self.calls = QPlainTextEdit("\n".join("%d. %s" % (i + 1, s) for i, s in enumerate(plan.dry_run())))
        self.calls.setReadOnly(True)
        self.calls.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.calls.setFixedHeight(px(18) * min(5, len(plan.steps) + 1) + px(8))
        v.addWidget(self.calls)
        self.prompt = QLabel("To continue, type <b>%s</b> below:" % _esc(plan.confirm_word))
        v.addWidget(self.prompt)
        self.typed = QLineEdit()
        self.typed.setObjectName("typed")
        self.typed.setPlaceholderText(plan.confirm_word)
        self.typed.textChanged.connect(self.check)
        self.typed.installEventFilter(self)            # Enter in the field neither confirms nor cancels
        v.addWidget(self.typed)
        row, self.ok, self.cancel = _buttons(self.verb(), default_ok=False)
        self.ok.setObjectName("dangerok")
        self.ok.clicked.connect(self.accept)
        self.cancel.clicked.connect(self.reject)
        v.addLayout(row)
        outer.addWidget(body, 1)
        self.delay = confirm_delay()
        self.t0 = time.monotonic()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check)
        self.timer.start(100)
        self.check()
        self.resize(px(620), self.sizeHint().height())
        self.typed.setFocus()

    def eventFilter(self, obj, ev):
        if obj is self.typed and ev.type() == ev.Type.KeyPress and ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return True
        return super().eventFilter(obj, ev)

    def verb(self):
        return {"delete": "&Delete", "format": "&Format", "convert": "&Convert", "unmount": "&Unmount",
                "shrink": "&Shrink", "extend": "&Extend", "label": "&Rename", "offline": "&Offline",
                "paths": "&Change", "active": "&Mark Active"}.get(self.plan.action, "&OK")

    @property
    def left(self):
        return max(0.0, self.delay - (time.monotonic() - self.t0))

    def matches(self):
        return self.typed.text() == self.plan.confirm_word

    def check(self, *_a):
        left = self.left
        if left <= 0:
            self.timer.stop()
        secs = int(-(-left // 1)) if left > 0 else 0
        self.ok.setText(self.verb() + (" (%d)" % secs if secs else ""))
        self.ok.setEnabled(left <= 0 and self.matches())

    def accept(self):
        if self.left > 0 or not self.matches():        # Enter in the field must not get past the checks
            return
        super().accept()


def _esc(s):
    import html
    return html.escape(str(s))


# --------------------------------------------------------------------------------- tier C
def _plain_box(box, parent):
    """Plain buttons (no theme icons) and room for 'Show Details...'."""
    for b in box.buttons():
        b.setIcon(QIcon())
    look = getattr(parent, "look", None)
    if look is not None:
        lay = box.layout()
        lay.addItem(QSpacerItem(look.px(440), 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed),
                    lay.rowCount(), 0, 1, lay.columnCount())
    return box


def question_c(parent, plan):
    """The usual question (Yes / No, No default) with the dry run under Show Details."""
    box = QMessageBox(QMessageBox.Icon.Warning, plan.title, plan.question,
                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, parent)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    info = [w for w in plan.warnings]
    if info:
        box.setInformativeText("\n".join(info))
    box.setDetailedText("Dry run, the udisks calls:\n" + "\n".join("%d. %s" % (i + 1, s) for i, s in enumerate(plan.dry_run()))
                        + "\n\nBefore: " + actions._brief(plan.before) + "\nAfter:  " + actions._brief(plan.after))
    box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    return _plain_box(box, parent)


def in_use_box(parent, plan):
    vols = [v for v in plan.unmounts]
    names = ", ".join("%s (%s)" % (v.name, v.mount_point) for v in vols)
    text = ("%s %s mounted. %s unmounted first; programs using files on %s lose access to them." % (
        names, "is" if len(vols) == 1 else "are", "It is" if len(vols) == 1 else "They are",
        "it" if len(vols) == 1 else "them"))
    if plan.busy:
        text += "\n\nPrograms with files open there now: " + ", ".join("%s (pid %d)" % (n, pid) for pid, n, _v in plan.busy)
    text += "\n\nDo you want to continue?"
    box = QMessageBox(QMessageBox.Icon.Warning, plan.title, text,
                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, parent)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    return _plain_box(box, parent)


class NtfsDriverDialog(_Dialog):
    """Action > NTFS Driver: which driver udisks mounts NTFS volumes with (for every program:
    the Explorer, this window, the sign-in mounts). Written by the root helper (password)."""

    TEXT = {"ntfs3": "ntfs3 (in the kernel, faster) – recommended",
            "ntfs-3g": "ntfs-3g (FUSE, slower; the older driver, a fallback when ntfs3 has trouble with a drive)"}

    def __init__(self, look, info, parent=None):
        super().__init__(look, "NTFS Driver", parent)
        self.info = info
        intro = QLabel("Choose the driver that mounts NTFS volumes on this computer. Volumes "
                       "that are mounted now keep their driver until they are mounted again. A volume "
                       "left in Fast Startup always opens read-only, with either driver.")
        intro.setWordWrap(True)
        self.v.addWidget(intro)
        self.group = QButtonGroup(self)
        self.radios = {}
        for key in ("ntfs3", "ntfs-3g"):
            r = QRadioButton(self.TEXT[key])
            r.setObjectName("driver-" + key)
            if key == "ntfs-3g" and not info.get("ntfs3g"):
                _disabled(r, "ntfs-3g is not installed (package ntfs-3g).")
            self.group.addButton(r)
            self.radios[key] = r
            self.v.addWidget(r)
        self.radios.get(info.get("driver"), self.radios["ntfs3"]).setChecked(True)
        where = QLabel("Saved in %s (udisks reads it at every mount)." % info.get("file", ""))
        where.setWordWrap(True)
        self.v.addWidget(where)
        if info.get("gate"):
            g = QLabel(info["gate"])
            g.setWordWrap(True)
            self.v.addWidget(g)
        self.finish()
        self.ok.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_VistaShield))
        if info.get("gate"):
            _disabled(self.ok, info["gate"])
        self.setMinimumWidth(look.px(460))

    def values(self):
        return {"driver": next(k for k, r in self.radios.items() if r.isChecked()), "base": self.info.get("base", "")}


def ntfs_notice(parent, plan, repair=None):
    """After a mount: the other OS did not shut down (read-only) or the drive needs a check. The box
    has the "How to turn Fast Startup off" button (read-only) or "Check and Repair..." (dirty)."""
    import ntfs
    ro = plan.read_only
    box = QMessageBox(QMessageBox.Icon.Warning if ro else QMessageBox.Icon.Information,
                      ntfs.TITLE_FAST if ro else "Disk Management", plan.notice, QMessageBox.StandardButton.Ok, parent)
    box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    if ro:
        how = box.addButton(ntfs.LINK_FAST, QMessageBox.ButtonRole.HelpRole)
        how.setObjectName("how-to")
        how.clicked.connect(lambda: _how_to_box(parent, plan.how_to))
    elif repair is not None:
        b = box.addButton("Check and Repair...", QMessageBox.ButtonRole.ActionRole)
        b.setObjectName("repair")
        b.clicked.connect(lambda _checked=False: repair())
    box.setDefaultButton(QMessageBox.StandardButton.Ok)
    return box


def _how_to_box(parent, text):
    import ntfs
    box = QMessageBox(QMessageBox.Icon.Information, ntfs.LINK_FAST, text or ntfs.HOW_TO,
                      QMessageBox.StandardButton.Ok, parent)
    box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    box.setObjectName("how-to-box")
    if parent is not None and hasattr(parent, "confirms"):
        parent.confirms.append(("how-to", box))
    box.open()
    return box
