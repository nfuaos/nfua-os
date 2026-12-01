"""Properties dialogs: a volume (General with the usage pie and the editable label, Tools,
Hardware, Details) and a disk (General, Volumes, Health = read-only SMART from udisks, Details).
The only change here is the volume label (Apply / OK), which goes through the same plan and tier
confirmation as every other change; Check and Optimize stay greyed with the reason. General has a
Disk Cleanup button beside the pie for a mounted volume (it starts nfua-cleanup --drive MOUNT);
a volume without a mount point has none."""

import html
import threading

from PyQt6 import sip
from PyQt6.QtCore import QObject, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QFrame, QGridLayout,
                             QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTabWidget,
                             QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

import automount
import disks
import icons
import look as looks
import ntfs
import wire  # noqa: F401
from nfua_common import fmt  # noqa: E402

CHECK_TIP = ("Not available in this version: checking a file system needs it unmounted and "
             "administrator rights (fsck / ntfsfix), so it is left to the system.")
OPTIMIZE_TIP = ("Not needed here: the system trims SSDs on a schedule (fstrim.timer); hard disks "
                "with ext4 / NTFS are not defragmented from this window.")


def rule(parent=None):
    f = QFrame(parent)
    f.setObjectName("rule")
    f.setFixedHeight(1)
    return f


def reason(text):
    lab = QLabel(text)
    lab.setObjectName("reason")
    lab.setWordWrap(True)
    return lab


class Pie(QWidget):
    """The usage pie of a drive's General tab (used blue, free light grey, a thin edge)."""

    def __init__(self, look, used, free, parent=None):
        super().__init__(parent)
        self.look, self.used, self.free = look, used or 0, free or 0
        self.setFixedSize(QSize(look.px(110), look.px(70)))

    def paintEvent(self, ev):
        c = looks.C
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        px = self.look.px
        w, h = self.width() - px(4), px(52)
        depth = px(10)
        r = QRectF(px(2), px(2), w, h - depth)
        total = (self.used + self.free) or 1
        span = int(round(360 * 16 * self.used / total))
        line = QPen(QColor(c["pie_line"]), max(1, px(1)))
        # the rim (a flat 3D pie)
        for k in range(depth, 0, -1):
            rr = r.translated(0, k)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c["pie_free"]).darker(125))
            p.drawEllipse(rr)
        p.setPen(line)
        p.setBrush(QColor(c["pie_free"]))
        p.drawEllipse(r)
        if self.used:
            p.setBrush(QColor(c["pie_used"]))
            p.drawPie(r, 90 * 16, -span)
        p.end()


def _swatch(colour, look):
    lab = QLabel()
    lab.setFixedSize(look.px(14), look.px(14))
    lab.setStyleSheet("background:%s; border:1px solid %s;" % (colour, looks.C["pie_line"]))
    return lab


TIER_TEXT = {"A": "Refused (tier A): %s. Disk Management does not change it.",
             "B": "Tier B: %s. Every change asks with a red warning, a dry run and the label typed.",
             "C": "Data volume (tier C): the usual warnings before a change."}


def tier_line(item):
    if item.tier == "A":
        return TIER_TEXT["A"] % item.refuse
    if item.tier == "B":
        dz = item.danger or ["it holds volumes"]
        return TIER_TEXT["B"] % "; ".join(dz)
    return TIER_TEXT["C"]


def _header(look, icon_key, title, locked, editable_text=None, label_why=None):
    row = QHBoxLayout()
    ic = QLabel()
    ic.setPixmap(icons.icon(icon_key, look.px(32), locked=locked).pixmap(look.px(32)))
    row.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
    row.addSpacing(look.px(12))
    if editable_text is not None:
        e = QLineEdit(editable_text)
        e.setObjectName("label")
        if label_why:
            e.setReadOnly(True)
            e.setToolTip("<qt>%s</qt>" % label_why)
        row.addWidget(e, 1)
    else:
        lab = QLabel(title)
        lab.setWordWrap(True)
        row.addWidget(lab, 1)
    return row


def _table(look, headers, rows, widths=None):
    t = QTreeWidget()
    t.setObjectName("table")
    t.setRootIsDecorated(False)
    t.setHeaderLabels(headers)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    t.setUniformRowHeights(True)
    for r in rows:
        it = QTreeWidgetItem([str(x) for x in r])
        t.addTopLevelItem(it)
    for i, w in enumerate((widths or [])[:-1]):         # the last column fills the rest
        t.setColumnWidth(i, look.px(w))
    t.header().setStretchLastSection(True)
    t.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    t.setTextElideMode(Qt.TextElideMode.ElideRight)
    return t


def _grid(look, pairs):
    g = QGridLayout()
    g.setHorizontalSpacing(look.px(14))
    g.setVerticalSpacing(look.px(6))
    for i, (k, v) in enumerate(pairs):
        if k is None:
            g.addWidget(rule(), i, 0, 1, 2)
            continue
        a = QLabel(k)
        b = QLabel(v)
        b.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        b.setWordWrap(True)
        g.addWidget(a, i, 0, Qt.AlignmentFlag.AlignTop)
        g.addWidget(b, i, 1, Qt.AlignmentFlag.AlignTop)
    g.setColumnStretch(1, 1)
    return g


UNRELIABLE = ("This drive's health data looks unreliable: some of its SMART values cannot be true "
              "(often the doing of a USB adapter), so no verdict is given.")


def device_status(d):
    """The Device status line of a disk's General / Hardware page."""
    s = d.smart or {}
    health = s.get("health") if s.get("available") else None
    if health == "Unreliable":
        return UNRELIABLE
    return ("This device is working properly." if health in (None, "OK") else
            "SMART reports a problem with this drive: back it up.")


def smart_rows(d):
    s = d.smart or {}
    if not s.get("available"):
        return [("SMART status", "Not available: %s" % s.get("why", "unknown"))]
    rows = [("SMART status", {"OK": "OK (the drive reports no problems)",
                              "Warning": "Warning (see the counts below)",
                              "Failing": "FAILING: back up this drive now",
                              "Unreliable": "Unreliable: this drive's health data looks unreliable, "
                                            "so neither OK nor failing can be trusted"}.get(s.get("health"), s.get("health", "")))]
    if s.get("health") == "Unreliable":
        rows.append(("Cannot be true", "; ".join(s.get("unreliable") or [])))
        said = s.get("reported_health")
        rows.append(("The drive itself says", {"OK": "OK", "Warning": "Warning (see the counts below)",
                                               "Failing": "FAILING: back it up to be safe"}.get(said, said or "")))
    if "temperature_c" in s:
        rows.append(("Temperature", "%s °C" % fmt.num(s["temperature_c"], 0)))
    if "power_on_hours" in s:
        h = s["power_on_hours"]
        rows.append(("Powered on", "%s hours (%s days)" % (fmt.num(h, 0), fmt.num(h // 24, 0))))
    if s.get("kind") == "ATA":
        rows.append(("Bad sectors", fmt.num(s.get("bad_sectors", 0), 0)))
        rows.append(("Attributes failing now", fmt.num(s.get("attributes_failing", 0), 0)))
        rows.append(("Attributes failed in the past", fmt.num(s.get("attributes_failed_past", 0), 0)))
    if s.get("kind") == "NVMe":
        rows.append(("Critical warnings", ", ".join(s.get("critical_warnings") or []) or "None"))
    if s.get("selftest"):
        rows.append(("Last self-test", s["selftest"].capitalize()))
    rows.append(("Source", "udisks (read-only, %s)" % s.get("kind", "")))
    return rows


class _Base(QDialog):
    def __init__(self, look, parent=None):
        super().__init__(parent)
        self.look = look
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(7), px(7), px(7), px(7))
        lay.setSpacing(px(7))
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)
        b = QHBoxLayout()
        b.addStretch(1)
        ok = QPushButton("OK")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        apply_ = QPushButton("&Apply")
        apply_.setEnabled(False)
        for x in (ok, cancel, apply_):
            b.addWidget(x)
        self.ok_button, self.apply_button = ok, apply_
        lay.addLayout(b)
        self.resize(px(400), px(470))

    def page(self, title):
        w = QWidget()
        w.setObjectName("page")
        v = QVBoxLayout(w)
        px = self.look.px
        v.setContentsMargins(px(12), px(12), px(12), px(12))
        v.setSpacing(px(8))
        self.tabs.addTab(w, title)
        return v


class _AutomountRelay(QObject):
    loaded = pyqtSignal(object)


class VolumeProperties(_Base):
    def __init__(self, look, lay, vol, parent=None, open_disk=None, change=None, cleanup=None,
                 cleanup_ready=False, on_automount=None, automount_info=None):
        super().__init__(look, parent)
        self.vol = vol
        self.cleanup = cleanup
        self.cleanup_ready = cleanup_ready
        self.cleanup_button = None
        self.open_disk = open_disk
        self.change = change
        self.on_automount = on_automount
        self._am_pending = False
        self._am_relay = _AutomountRelay(self)
        self._am_relay.loaded.connect(self._on_automount_loaded)
        self.automount_info = (automount_info if automount_info is not None
                               else automount.status(vol, allow_helper=False))
        import actions
        self.label_why = actions.available(lay, vol, "label") if change else "Renaming is not offered here."
        title = vol.label or ("Local Disk (%s:)" % vol.letter if vol.letter else vol.name)
        self.setWindowTitle("%s Properties" % (vol.name if vol.letter or vol.label else title))
        self.general(lay, vol)
        self.tools(vol)
        self.hardware(lay, vol)
        self.details(vol)
        px = self.look.px
        hint = self.sizeHint()
        self.resize(max(px(420), hint.width()), max(px(530), hint.height()))
        if automount_info is None and ntfs.helper_address() and not automount.eligible_why(vol):
            self._refresh_automount_async()

    def general(self, lay, v):
        px = self.look.px
        g = self.page("General")
        g.addLayout(_header(self.look, "volume", v.name, bool(v.protected), editable_text=v.label,
                            label_why=self.label_why))
        self.label_edit = self.findChild(QLineEdit, "label")
        if not self.label_why:
            self.label_edit.textEdited.connect(lambda *_: self.apply_button.setEnabled(self.label_edit.text() != v.label))
            self.apply_button.clicked.connect(self.apply_label)
        g.addWidget(rule())
        pairs = [("Type:", "Local Disk" if not v.disk.removable else "Removable Disk"),
                 ("File system:", v.fs_name or "RAW"),
                 ("Location:", v.mount_point or "Not mounted"),
                 ("Device:", v.path)]
        g.addLayout(_grid(self.look, pairs))
        g.addWidget(rule())
        used, free, cap = v.used, v.free, v.capacity
        sizes = QGridLayout()
        sizes.setHorizontalSpacing(px(10))
        sizes.setVerticalSpacing(px(6))

        def size_row(i, swatch, name, n):
            if swatch:
                sizes.addWidget(_swatch(swatch, self.look), i, 0)
            sizes.addWidget(QLabel(name), i, 1)
            sizes.addWidget(QLabel(fmt.byte_count(n) if n is not None else "Unknown (not mounted)"), i, 2,
                            Qt.AlignmentFlag.AlignRight)
            sizes.addWidget(QLabel(fmt.size(n) if n is not None else ""), i, 3, Qt.AlignmentFlag.AlignRight)
        size_row(0, looks.C["pie_used"], "Used space:", used)
        size_row(1, looks.C["pie_free"], "Free space:", free)
        sizes.addWidget(rule(), 2, 0, 1, 4)
        size_row(3, None, "Capacity:", cap)
        sizes.setColumnStretch(2, 1)
        g.addLayout(sizes)
        show_cleanup = bool(v.mount_point) and self.cleanup is not None
        if used is not None or show_cleanup:
            row = QHBoxLayout()
            row.addStretch(1)
            if used is not None:
                col = QVBoxLayout()
                col.addWidget(Pie(self.look, used, free), 0, Qt.AlignmentFlag.AlignHCenter)
                lab = QLabel("Drive %s:" % v.letter if v.letter else (v.label or v.name))
                lab.setAlignment(Qt.AlignmentFlag.AlignHCenter)
                col.addWidget(lab)
                row.addLayout(col)
            row.addStretch(1)
            if show_cleanup:
                b = self.cleanup_button = QPushButton("Disk Clea&nup")
                b.setObjectName("diskcleanup")
                b.setEnabled(bool(self.cleanup_ready))
                b.setToolTip("Free space on %s: temporary files, caches, the Recycle Bin..." % v.mount_point
                             if self.cleanup_ready else "Disk Cleanup is not installed.")
                b.clicked.connect(lambda *_a: self.cleanup(v.id))
                row.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
            g.addLayout(row)
        am_box = QGroupBox("Startup mounting")
        aml = QVBoxLayout(am_box)
        aml.setSpacing(px(4))
        self.automount_check = QCheckBox("&Mount automatically at startup")
        self.automount_check.setObjectName("automount")
        self.automount_status = reason("")
        self.automount_status.setObjectName("automount_status")
        aml.addWidget(self.automount_check)
        aml.addWidget(self.automount_status)
        self.automount_check.clicked.connect(self._on_automount_clicked)
        self._apply_automount_ui(self.automount_info)
        g.addWidget(am_box)
        g.addWidget(reason(tier_line(v)))
        g.addStretch(1)

    def _refresh_automount_async(self):
        relay = self._am_relay
        vol = self.vol

        def work():
            try:
                st = automount.status(vol, allow_helper=True)
            except Exception:
                return
            try:
                relay.loaded.emit(st)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _on_automount_loaded(self, st):
        if sip.isdeleted(self) or self._am_pending:
            return
        self._apply_automount_ui(st)

    def _apply_automount_ui(self, st):
        self.automount_info = st
        enabled = bool(st.get("enabled"))
        eligible = bool(st.get("eligible"))
        self.automount_check.setChecked(enabled or bool(st.get("custom")))
        dt = getattr(self, "details_table", None)
        if dt is not None and not sip.isdeleted(dt):
            for i in range(dt.topLevelItemCount()):
                it = dt.topLevelItem(i)
                if it.text(0) == "Startup mount":
                    it.setText(1, self._automount_detail())
                    break
        if not eligible:
            why = st.get("why") or "Startup auto-mount is not available for this volume."
            self.automount_check.setEnabled(False)
            self.automount_check.setToolTip("<qt>%s</qt>" % html.escape(why))
            self.automount_status.setText(why)
            return
        self.automount_check.setEnabled(self.on_automount is not None)
        tip = "Configures UUID=%s in /etc/fstab at %s (%s)." % (self.vol.uuid, st["mountpoint"], st["options"])
        self.automount_check.setToolTip("<qt>%s</qt>" % html.escape(tip))
        if enabled:
            self.automount_status.setText("Active: %s (%s)" % (st["mountpoint"], st["options"]))
        else:
            self.automount_status.setText("Off — target %s (%s)" % (st["mountpoint"], st["options"]))

    def _on_automount_clicked(self, checked):
        if self.on_automount is None:
            self._apply_automount_ui(self.automount_info)
            return
        self._am_pending = True
        self.automount_check.setEnabled(False)
        self.automount_status.setText("Updating startup mount...")
        self.on_automount(self.vol.id, bool(checked), self)

    def set_automount_result(self, ok, message, new_status=None):
        self._am_pending = False
        if sip.isdeleted(self):
            return
        st = new_status if new_status is not None else automount.status(self.vol, allow_helper=False)
        self._apply_automount_ui(st)
        if not ok and message:
            self.automount_status.setText(message)

    def apply_label(self):
        if self.label_why or self.label_edit.text() == self.vol.label:
            return False
        self.apply_button.setEnabled(False)
        self.change("label", self.vol.id, {"label": self.label_edit.text()})
        return True

    def accept(self):
        if not self.label_why and self.label_edit is not None and self.label_edit.text() != self.vol.label \
                and self.apply_button.isEnabled():
            self.apply_label()
        super().accept()

    def tools(self, v):
        g = self.page("Tools")
        for title, text, button, tip in (
                ("Error checking", "This option will check the drive for file system errors.", "Check", CHECK_TIP),
                ("Optimize and defragment drive",
                 "Optimizing your computer's drives can help it run more efficiently.", "Optimize", OPTIMIZE_TIP)):
            box = QGroupBox(title)
            bl = QVBoxLayout(box)
            row = QHBoxLayout()
            row.addWidget(QLabel(text), 1)
            b = QPushButton(button)
            b.setEnabled(False)
            b.setToolTip(tip)
            row.addWidget(b, 0, Qt.AlignmentFlag.AlignTop)
            bl.addLayout(row)
            bl.addWidget(reason(tip))
            g.addWidget(box)
        g.addStretch(1)

    def hardware(self, lay, v):
        g = self.page("Hardware")
        g.addWidget(QLabel("All disk drives:"))
        rows = [(d.display_model, "Disk drives") for d in lay.disks] + \
               [(d.display_model, "DVD/CD-ROM drives") for d in lay.roms]
        t = _table(self.look, ["Name", "Type"], rows, (230, 100))
        disks_all = lay.disks + lay.roms
        idx = disks_all.index(v.disk) if v.disk in disks_all else 0
        t.setCurrentItem(t.topLevelItem(idx))
        self.hw_table = t
        g.addWidget(t, 1)
        box = QGroupBox("Device Properties")
        bl = QVBoxLayout(box)
        self.hw_text = QLabel()
        self.hw_text.setWordWrap(True)
        bl.addWidget(self.hw_text)
        row = QHBoxLayout()
        row.addStretch(1)
        b = QPushButton("P&roperties")
        b.clicked.connect(lambda: self.open_disk and self.open_disk(disks_all[t.indexOfTopLevelItem(t.currentItem())].id))
        b.setEnabled(self.open_disk is not None)
        row.addWidget(b)
        bl.addLayout(row)
        g.addWidget(box)

        def show(*_a):
            i = t.indexOfTopLevelItem(t.currentItem()) if t.currentItem() is not None else idx
            d = disks_all[i]
            self.hw_text.setText("Manufacturer: %s\nLocation: %s (%s)\nDevice status: %s" % (
                d.vendor or "(Standard disk drives)", d.device_type, d.path, device_status(d)))
        t.currentItemChanged.connect(show)
        show()

    def details(self, v):
        g = self.page("Details")
        rows = [("Device", v.path), ("Disk", "%s (%s)" % (v.disk.name, v.disk.path)),
                ("Partition", str(v.number) if v.number else "whole disk"),
                ("Label", v.label or "(none)"), ("File system", "%s %s" % (v.fstype or "none", v.fsver)),
                ("UUID", v.uuid or "(none)"), ("Partition UUID", v.partuuid or "(none)"),
                ("Partition type", v.parttypename or v.parttype or "(none)"),
                ("Start sector", fmt.num(int(v.start), 0) if v.start is not None else ""),
                ("Size", fmt.byte_count(v.size)),
                ("Mount points", ", ".join(v.mounts) or "(not mounted)"),
                ("Startup mount", self._automount_detail()),
                ("Status", v.status),
                ("Tier", tier_line(v)),
                ("Mount", "Allowed" if not v.mount_why else v.mount_why),
                ("Unmount", "Allowed" if not v.unmount_why else v.unmount_why)]
        t = _table(self.look, ["Property", "Value"], rows, (120, 260))
        for i in range(t.topLevelItemCount()):
            it = t.topLevelItem(i)
            if it.text(0) == "Mount points" and len(v.mounts) > 1:
                it.setToolTip(1, "\n".join(v.mounts))
        self.details_table = t
        g.addWidget(t, 1)

    def _automount_detail(self):
        st = self.automount_info or {}
        if st.get("enabled"):
            return "%s (%s)" % (st.get("mountpoint"), st.get("options"))
        if st.get("custom"):
            return "%s (custom /etc/fstab)" % st["custom"].get("dir", "")
        return "Off"


class DiskProperties(_Base):
    def __init__(self, look, lay, disk, parent=None):
        super().__init__(look, parent)
        self.disk = disk
        self.setWindowTitle("%s Properties" % disk.display_model)
        d = disk
        g = self.page("General")
        key = "cdrom" if d.kind_word == "rom" else ("removable" if d.removable else "disk")
        g.addLayout(_header(self.look, key, d.display_model, bool(d.protected)))
        g.addWidget(rule())
        g.addLayout(_grid(self.look, [("Device type:", "DVD/CD-ROM drives" if d.kind_word == "rom" else "Disk drives"),
                                      ("Manufacturer:", d.vendor or "(Standard disk drives)"),
                                      ("Location:", "%s (%s)" % (d.device_type, d.path))]))
        box = QGroupBox("Device status")
        bl = QVBoxLayout(box)
        st = self.status_text = QLabel(device_status(d))
        st.setWordWrap(True)
        bl.addWidget(st)
        g.addWidget(box)
        g.addWidget(reason(tier_line(d) if d.tier != "C" else "No volumes: the usual warnings."))
        g.addStretch(1)

        v = self.page("Volumes")
        v.addWidget(QLabel("The volumes contained on this disk are listed below."))
        v.addLayout(_grid(self.look, [("Disk:", d.name), ("Type:", d.dtype), ("Status:", d.status),
                                      ("Partition style:", "GUID Partition Table (GPT)" if d.style == "GPT" else
                                       "Master Boot Record (MBR)" if d.style == "MBR" else d.style),
                                      ("Capacity:", "%s MB" % fmt.num(d.size // disks.MiB, 0)),
                                      ("Unallocated space:", "%s MB" % fmt.num(d.unallocated // disks.MiB, 0)),
                                      ("Reserved space:", "%s MB" % fmt.num(sum(x.size for x in d.hidden_parts) // disks.MiB, 0))]))
        rows = [(x.name, "%s MB" % fmt.num(x.size // disks.MiB, 0)) for x in d.volumes]
        self.volumes_table = _table(self.look, ["Volume", "Capacity"], rows, (230, 100))
        v.addWidget(self.volumes_table, 1)

        h = self.page("Health")
        h.addWidget(QLabel("SMART, as udisks last read it (read-only, no administrator needed):"))
        self.smart_table = _table(self.look, ["Property", "Value"], smart_rows(d), (165, 200))
        h.addWidget(self.smart_table, 1)

        t = self.page("Details")
        rows = [("Device", d.path), ("Model", d.model or "(unknown)"), ("Serial number", d.serial or "(unknown)"),
                ("WWN", d.wwn or "(none)"), ("Firmware", d.rev or "(unknown)"), ("Bus", d.device_type),
                ("Size", fmt.byte_count(d.size)), ("Sector size", "%d bytes" % d.sector),
                ("Rotational", "Yes" if d.rota else "No (SSD)"),
                ("Partition table", d.style + (" " + d.ptuuid if d.ptuuid else "")),
                ("Hidden partitions", ", ".join("%s (%s)" % (x.path, x.parttypename) for x in d.hidden_parts) or "None"),
                ("Tier", tier_line(d))]
        self.details_table = _table(self.look, ["Property", "Value"], rows, (130, 250))
        t.addWidget(self.details_table, 1)
