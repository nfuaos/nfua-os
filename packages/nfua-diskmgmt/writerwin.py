"""USB Image Writer: the window (PyQt6). Started by `nfua-diskmgmt --write-image [IMAGE] [--to DISK]`
or the `nfua-usbwriter` launcher. One window per user: a second start hands its image over.

Image → drive → Start: the plan on a fresh reading (imagewriter.plan), the red question
("Everything on <model> (<size>) will be erased", Cancel is the default; drives over 64 GB need
the model typed), then a worker: unmount, Block.OpenForRestore (polkit asks the password), copy
with progress / speed / time left, flush, read back and compare, offer to eject. Cancel asks
first and says the drive is not usable until written again. From an automation session nothing is
written: the plan is shown instead (udisks.gate)."""

import os
import sys
import threading
import time

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout,
                             QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressBar,
                             QPushButton, QRadioButton, QStyle, QVBoxLayout, QWidget)

import wire
from nfua_common import instance
from nfua_common.qt import accesskeys, leave, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt.instance import QtLineServer

import disks
import icons
import imagewriter
import look as looks
import udisks
from look import Look

APP = "nfua-usbwriter"
TITLE = "USB Image Writer"
SOCK = instance.socket_path(APP)
FILES_WHY = ("Writing an ISO's files to a new FAT32 drive (for ISOs without a USB boot record) is "
             "not in this version.")
FILTERS = ["Disk images (*.iso *.img *.raw *.bin *.xz *.gz *.bz2 *.zst)", "All files (*)"]
WORKERS = []


def _esc(s):
    import html
    return html.escape(str(s))


def rate_text(done, secs):
    if secs <= 0.2 or not done:
        return ""
    return "%s/s" % disks.gb(done / secs)


def left_text(done, total, secs):
    if secs <= 1 or not done or total <= done:
        return ""
    rest = (total - done) / (done / secs)
    m, s = divmod(int(rest), 60)
    return ("%d min %d s left" % (m, s)) if m else ("%d s left" % s)


class _Relay(QObject):
    progress = pyqtSignal(str, float, float, float)
    finished = pyqtSignal(object)
    hashed = pyqtSignal(str, str)
    ejected = pyqtSignal(bool, str)


class ConfirmErase(QDialog):
    """The red question before a write. Cancel is the default; big drives need the model typed."""

    def __init__(self, look, plan, parent=None):
        super().__init__(parent)
        self.plan = plan
        self.setObjectName("confirmb")
        self.setWindowTitle("Write Image")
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
        t = QLabel(plan.question)
        t.setObjectName("dangertitle")
        t.setWordWrap(True)
        sub = QLabel("%s, %s. This cannot be undone." % (plan.disk.name, plan.disk.device_type))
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
        v.addWidget(QLabel("Image: <b>%s</b> (%s, %s)" % (_esc(plan.info["name"]), _esc(plan.info["kind_text"]),
                                                          disks.gb(plan.info["size"]) if plan.info["size"] else "size unknown")))
        lines = ["%s" % _esc(x) for x in plan.erased] or ["(no volumes)"]
        lines += ["<i>%s</i>" % _esc(x) for x in plan.warnings + plan.notes]
        if plan.busy:
            lines.append("In use now: " + _esc(", ".join("%s (pid %d)" % (n, pid) for pid, n, _v in plan.busy)))
        w = QLabel("<b>Erased:</b><table cellspacing='0' cellpadding='%d'>%s</table>" % (
            px(1), "".join("<tr><td valign='top'>&#8226;&nbsp;</td><td>%s</td></tr>" % x for x in lines)))
        w.setObjectName("warnings")
        w.setWordWrap(True)
        v.addWidget(w)
        self.typed = None
        if plan.typed:
            v.addWidget(QLabel("This drive is larger than 64 GB. To continue, type <b>%s</b> below:" %
                               _esc(plan.confirm_word)))
            self.typed = QLineEdit()
            self.typed.setObjectName("typed")
            self.typed.setPlaceholderText(plan.confirm_word)
            self.typed.textChanged.connect(self.check)
            v.addWidget(self.typed)
        row = QHBoxLayout()
        row.addStretch(1)
        self.ok = QPushButton("&Erase and Write")
        self.ok.setObjectName("dangerok")
        self.ok.setAutoDefault(False)
        self.cancel = QPushButton("Cancel")
        self.cancel.setDefault(True)
        self.cancel.setAutoDefault(True)
        self.ok.clicked.connect(self.accept)
        self.cancel.clicked.connect(self.reject)
        row.addWidget(self.ok)
        row.addWidget(self.cancel)
        v.addLayout(row)
        outer.addWidget(body, 1)
        self.check()
        self.resize(px(520), self.sizeHint().height())
        (self.typed or self.cancel).setFocus()

    def matches(self):
        return self.typed is None or self.typed.text() == self.plan.confirm_word

    def check(self, *_a):
        self.ok.setEnabled(self.matches())

    def accept(self):
        if not self.matches():
            return
        super().accept()


class WriterWindow(QWidget):
    def __init__(self, look):
        super().__init__()
        self.look = look
        self.setObjectName("central")
        self.setWindowTitle(TITLE)
        self.info = None
        self.lay = None
        self.plan = None
        self.result = None
        self.writing = False
        self.cancel_ev = None
        self.messages = []
        self.boxes = []
        self.phase = ""
        self.client = udisks.Client()
        self._relay = r = _Relay()
        r.progress.connect(self._progress)
        r.finished.connect(self._finished)
        r.hashed.connect(self._hashed)
        r.ejected.connect(self._ejected)
        self.build()
        self.read_drives()

    # ---------------------------------------------------------------- layout
    def build(self):
        px = self.look.px
        v = QVBoxLayout(self)
        v.setContentsMargins(px(11), px(11), px(11), px(11))
        v.setSpacing(px(8))
        gi = QGroupBox("Image")
        g = QGridLayout(gi)
        g.setContentsMargins(px(10), px(8), px(10), px(10))
        g.setHorizontalSpacing(px(8))
        g.setVerticalSpacing(px(8))
        self.path = QLineEdit()
        self.path.setObjectName("imagepath")
        self.path.setPlaceholderText("An .iso or .img file (also .xz .gz .bz2 .zst)")
        self.path.editingFinished.connect(lambda: self.set_image(self.path.text().strip()))
        self.browse = QPushButton("&Browse...")
        self.browse.clicked.connect(self.pick_image)
        g.addWidget(self.path, 0, 0)
        g.addWidget(self.browse, 0, 1)
        self.image_text = QLabel("No image chosen.")
        self.image_text.setObjectName("imagetext")
        self.image_text.setWordWrap(True)
        g.addWidget(self.image_text, 1, 0, 1, 2)
        self.sha_btn = QPushButton("Show &SHA-256")
        self.sha_btn.setEnabled(False)
        self.sha_btn.clicked.connect(self.hash_image)
        self.sha_text = QLineEdit()
        self.sha_text.setObjectName("sha")
        self.sha_text.setReadOnly(True)
        self.sha_text.setPlaceholderText("Compare it with the one on the download page")
        g.addWidget(self.sha_text, 2, 0)
        g.addWidget(self.sha_btn, 2, 1)
        g.setColumnStretch(0, 1)
        v.addWidget(gi)

        gd = QGroupBox("Drive")
        g = QGridLayout(gd)
        g.setContentsMargins(px(10), px(8), px(10), px(10))
        g.setHorizontalSpacing(px(8))
        g.setVerticalSpacing(px(8))
        self.drive = QComboBox()
        self.drive.setObjectName("drive")
        self.model = QStandardItemModel(self.drive)
        self.drive.setModel(self.model)
        self.drive.currentIndexChanged.connect(self.drive_changed)
        self.refresh = QPushButton("&Refresh")
        self.refresh.clicked.connect(self.read_drives)
        g.addWidget(self.drive, 0, 0)
        g.addWidget(self.refresh, 0, 1)
        self.drive_text = QLabel("")
        self.drive_text.setObjectName("drivetext")
        self.drive_text.setWordWrap(True)
        g.addWidget(self.drive_text, 1, 0, 1, 2)
        g.setColumnStretch(0, 1)
        v.addWidget(gd)

        go = QGroupBox("Options")
        o = QVBoxLayout(go)
        o.setContentsMargins(px(10), px(8), px(10), px(10))
        o.setSpacing(px(6))
        self.mode_image = QRadioButton("&Image (exact copy): hybrid ISOs and disk images")
        self.mode_image.setChecked(True)
        self.mode_files = QRadioButton("&Files (for ISOs that are not hybrid)")
        self.mode_files.setEnabled(False)
        self.mode_files.setToolTip("<qt>%s</qt>" % FILES_WHY)
        self.verify = QCheckBox("&Verify after writing (read it back and compare)")
        self.verify.setChecked(True)
        for w in (self.mode_image, self.mode_files, self.verify):
            o.addWidget(w)
        v.addWidget(go)

        self.bar = QProgressBar()
        self.bar.setObjectName("progress")
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        v.addWidget(self.bar)
        self.status = QLabel("Ready.")
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        v.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.start_btn = QPushButton("&Start")
        self.start_btn.setDefault(True)
        self.start_btn.clicked.connect(self.start)
        self.eject_btn = QPushButton("E&ject")
        self.eject_btn.setEnabled(False)
        self.eject_btn.clicked.connect(self.eject)
        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.close_or_cancel)
        for b in (self.start_btn, self.eject_btn, self.close_btn):
            row.addWidget(b)
        v.addLayout(row)
        min_h = max(px(25), self.sha_text.fontMetrics().height() + px(11))
        btn_min = max(px(17), min_h - 2 * px(3) - 2)
        for w in (self.path, self.sha_text, self.drive):
            w.setMinimumHeight(min_h)
        for b in (self.browse, self.sha_btn, self.refresh, self.start_btn, self.eject_btn, self.close_btn):
            b.setMinimumHeight(min_h)
            b.setStyleSheet("QPushButton { min-height: %dpx; }" % btn_min)
        self.resize(max(px(520), self.sizeHint().width()), self.sizeHint().height())
        self.update_buttons()

    # ---------------------------------------------------------------- image
    def pick_image(self):
        from nfua_common.qt import filedialog
        start = os.path.dirname(self.path.text()) or os.path.expanduser("~/Downloads")
        r = filedialog.open(self, "Choose an image", folder=start, filters=FILTERS)
        p = r[0] if isinstance(r, (list, tuple)) and r else r
        p = getattr(p, "path", p)
        if p:
            self.set_image(str(p))

    def set_image(self, path):
        if self.writing:
            return False
        self.path.setText(path)
        self.sha_text.clear()
        self.info = None
        if not path:
            self.image_text.setText("No image chosen.")
        else:
            try:
                self.info = imagewriter.inspect(path)
            except imagewriter.Refused as e:
                self.image_text.setText(str(e))
            else:
                i = self.info
                bits = [i["kind_text"], disks.gb(i["size"]) if i["size"] else "unpacked size unknown"]
                if i["compression"]:
                    bits.append(".%s packed (%s)" % (i["compression"], disks.gb(i["file_size"])))
                if i["label"]:
                    bits.append("label %s" % i["label"])
                if i["efi"]:
                    bits.append("UEFI boot")
                if i["kind"] == "iso":
                    bits.append(FILES_WHY)
                self.image_text.setText(", ".join(bits))
        self.sha_btn.setEnabled(self.info is not None)
        self.update_buttons()
        return self.info is not None

    def hash_image(self):
        if not self.info:
            return
        self.sha_btn.setEnabled(False)
        self.sha_text.setText("Calculating...")
        relay, path = self._relay, self.info["path"]

        def work():
            try:
                h = imagewriter.sha256(path)
            except OSError as e:
                h = "error: %s" % e
            try:
                relay.hashed.emit(path, h or "")
            except RuntimeError:
                pass
        self._thread(work)

    def _hashed(self, path, h):
        if self.info and self.info["path"] == path:
            self.sha_text.setText(h)
            self.sha_btn.setEnabled(True)

    # ---------------------------------------------------------------- drives
    def read_drives(self, select=None):
        if self.writing:
            return
        want = select or self.drive.currentData()
        try:
            self.lay = disks.Layout(disks.Source(), read_smart=False, read_ntfs=False)
            rows = imagewriter.targets(self.lay)
        except Exception as e:                       # noqa: BLE001 - shown
            self.lay, rows = None, []
            self.drive_text.setText("Could not read the disks: %s" % e)
        self.drive.blockSignals(True)
        self.model.clear()
        first = None
        for d, why in sorted(rows, key=lambda r: (bool(r[1]), r[0].number)):
            it = QStandardItem("%s - %s (%s, %s)" % (d.name, d.display_model, disks.gb(d.size), d.device_type))
            it.setData(d.path, Qt.ItemDataRole.UserRole)
            if why:
                it.setEnabled(False)
                it.setToolTip(why)
            elif first is None:
                first = d.path
            self.model.appendRow(it)
        if not rows or first is None:
            it = QStandardItem("No USB drive found: plug one in, then Refresh")
            it.setData("", Qt.ItemDataRole.UserRole)
            self.model.insertRow(0, it)
        pick = want if want and any(d.path == want and not w for d, w in rows) else (first or "")
        i = self.drive.findData(pick)
        self.drive.setCurrentIndex(max(0, i))
        self.drive.blockSignals(False)
        self.drive_changed()

    def drive_changed(self, *_a):
        d = self.current_disk()
        if d is None:
            self.drive_text.setText("Only removable and USB drives can be written. The system disk and "
                                    "protected disks are never offered.")
        else:
            vols = imagewriter.volume_lines(d)
            self.drive_text.setText("Now on it: %s" % ("; ".join(vols) if vols else "no volumes"))
        self.update_buttons()

    def current_disk(self):
        dev = self.drive.currentData()
        if not dev or self.lay is None:
            return None
        d = self.lay.find(dev)
        return d if d is not None and d.kind == "disk" and not imagewriter.target_why(d) else None

    def select_drive(self, dev):
        self.read_drives(select=dev)
        return self.drive.currentData() == dev

    def update_buttons(self):
        busy = self.writing
        ready = self.info is not None and self.current_disk() is not None and self.info["kind"] != "iso"
        self.start_btn.setEnabled(ready and not busy)
        for w in (self.path, self.browse, self.drive, self.refresh, self.verify):
            w.setEnabled(not busy)
        self.close_btn.setText("Cancel" if busy else "Close")
        if busy:
            self.eject_btn.setEnabled(False)

    # ---------------------------------------------------------------- write
    def start(self):
        if self.writing or not self.info:
            return False
        try:
            lay = disks.Layout(disks.Source(), read_smart=False, read_ntfs=False)
            self.plan = imagewriter.plan(lay, self.info, self.drive.currentData() or "",
                                         verify=self.verify.isChecked())
        except imagewriter.Refused as e:
            self.message("Write Image", str(e), True)
            self.read_drives()
            return False
        why = udisks.gate(self.client)
        if why:                                   # an automation session: the plan, never the question
            box = QMessageBox(QMessageBox.Icon.Information, "Write Image", why, QMessageBox.StandardButton.Ok, self)
            box.setDetailedText(imagewriter.plan_text(self.plan))
            box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            self.messages.append(why)
            self.boxes.append(("gate", box))
            box.open()
            return False
        dlg = ConfirmErase(self.look, self.plan, self)
        self.boxes.append(("confirm", dlg))
        self.confirm = dlg
        dlg.accepted.connect(self.run_plan)
        dlg.rejected.connect(lambda: self.status.setText("Not written."))
        dlg.open()
        return dlg

    def run_plan(self):
        p = self.plan
        self.writing = True
        self.result = None
        self.cancel_ev = threading.Event()
        self.bar.setValue(0)
        self.status.setText("Unmounting..." if p.unmounts else "Waiting for the password prompt...")
        self.update_buttons()
        relay, client, ev = self._relay, self.client, self.cancel_ev

        def say(phase, done, total, secs=0.0):
            try:
                relay.progress.emit(phase, float(done), float(total), float(secs))
            except RuntimeError:
                pass

        def work():
            try:
                r = imagewriter.execute(p, client, progress=say, cancel=ev)
            except Exception as e:                # noqa: BLE001 - shown to the user
                r = imagewriter.Result()
                r.message = "Failed: %s" % e
            try:
                relay.finished.emit(r)
            except RuntimeError:
                pass
        self._thread(work)

    def _progress(self, phase, done, total, secs):
        self.phase = phase
        if phase == "unmount":
            self.status.setText("Unmounting...")
            return
        if total:
            self.bar.setValue(int(1000 * done / total))
        verb = {"write": "Writing", "flush": "Finishing the write (flushing)", "verify": "Verifying"}.get(phase, phase)
        bits = ["%s %s of %s" % (verb, disks.gb(done), disks.gb(total))] if phase != "flush" else [verb + "..."]
        rate, left = rate_text(done, secs), left_text(done, total, secs)
        bits += [x for x in (rate, left) if x]
        self.status.setText(" · ".join(bits))

    def _finished(self, r):
        self.writing = False
        self.result = r
        self.cancel_ev = None
        cb = getattr(self, "cancel_box", None)
        if cb is not None:
            try:
                cb.close()
            except RuntimeError:
                pass
            self.cancel_box = None
        self.status.setText(r.message)
        if r.ok:
            self.bar.setValue(1000)
        self.update_buttons()
        self.read_drives(select=self.plan.device if self.plan else None)
        d = self.lay.find(self.plan.device) if self.lay and self.plan else None
        self.eject_btn.setEnabled(bool(r.ok and d is not None))
        if r.ok:
            box = QMessageBox(QMessageBox.Icon.Information, TITLE,
                              "%s\n\nEject the drive now?" % r.message,
                              QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
            box.setInformativeText("Safely unmounts partitions so you can unplug the drive.")
            box.button(QMessageBox.StandardButton.Yes).setText("Eject")
            box.button(QMessageBox.StandardButton.No).setText("Not now")
            box.setDefaultButton(QMessageBox.StandardButton.Yes)
            box.setMinimumWidth(400)
            box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            box.finished.connect(lambda res: self.eject() if res == QMessageBox.StandardButton.Yes else None)
            self.boxes.append(("done", box))
            self.messages.append(r.message)
            box.open()
        elif r.cancelled and not r.unusable:
            self.messages.append(r.message)
        else:
            self.message("Write Image", r.message, True)

    def close_or_cancel(self):
        if not self.writing:
            self.close()
            return
        self.ask_cancel()

    def ask_cancel(self):
        if not self.writing or getattr(self, "cancel_box", None) is not None:
            return None
        box = QMessageBox(QMessageBox.Icon.Warning, TITLE,
                          "Stop writing? " + imagewriter.NOT_USABLE,
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        box.button(QMessageBox.StandardButton.Yes).setText("&Stop")
        box.button(QMessageBox.StandardButton.No).setText("&Keep writing")
        box.setDefaultButton(QMessageBox.StandardButton.No)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)

        def done(res):
            self.cancel_box = None
            if res == QMessageBox.StandardButton.Yes and self.cancel_ev is not None:
                self.cancel_ev.set()
                self.status.setText("Stopping...")
        box.finished.connect(done)
        self.cancel_box = box
        self.boxes.append(("cancel", box))
        box.open()
        return box

    # ---------------------------------------------------------------- eject
    def eject(self):
        dev = self.plan.device if self.plan else self.drive.currentData()
        if not dev or self.writing:
            return
        self.eject_btn.setEnabled(False)
        self.status.setText("Ejecting...")
        relay, client = self._relay, self.client

        def work():
            ok, msg = imagewriter.eject(dev, client)
            try:
                relay.ejected.emit(ok, msg)
            except RuntimeError:
                pass
        self._thread(work)

    def _ejected(self, ok, msg):
        self.status.setText(msg)
        if not ok:
            self.message("Eject", msg, True)
        self.read_drives()

    # ---------------------------------------------------------------- bits
    def message(self, title, text, warn=False):
        self.messages.append(text)
        box = QMessageBox(QMessageBox.Icon.Warning if warn else QMessageBox.Icon.Information, title, text,
                          QMessageBox.StandardButton.Ok, self)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.boxes.append(("message", box))
        self.last_box = box
        box.open()
        return box

    def _thread(self, fn):
        th = threading.Thread(target=fn, daemon=True)
        WORKERS[:] = [w for w in WORKERS if w.is_alive()] + [th]
        th.start()
        return th

    def changeEvent(self, ev):
        if ev.type() == ev.Type.ActivationChange and self.isActiveWindow() and not self.writing:
            QTimer.singleShot(0, self.read_drives)           # a stick plugged in meanwhile
        super().changeEvent(ev)

    def closeEvent(self, ev):
        if self.writing:
            ev.ignore()
            self.ask_cancel()
            return
        super().closeEvent(ev)

    def status_dict(self):
        return {"visible": self.isVisible(), "image": self.info["path"] if self.info else "",
                "drive": self.drive.currentData() or "", "writing": self.writing, "phase": self.phase,
                "result": self.result.as_dict() if self.result else None}


def build(scale_factor=None):
    from nfua_common import scale
    from nfua_common.qt import widgets as w
    app = QApplication.instance()
    if app is None:
        with w.plain_platform_theme():
            app = QApplication([APP])
    app.setApplicationName(APP)
    app.setApplicationDisplayName("")
    app.setDesktopFileName(APP)
    if not getattr(app, "_nfua_common_accesskey_style", None):
        accesskeys.install(app)
    s = scale_factor or scale.app_scale(wire.APP)
    if not s or s < 1:
        s = 1.0
    look = Look(s)
    app.setFont(look.font())
    holder = {}

    def restyle(c, m):
        looks.use(m)
        app.setStyleSheet(look.qss())

    app._writer_follow = qmode.follow(app, restyle, which="apps", colours=looks.table)
    app.setWindowIcon(icons.app_icon())
    win = holder["win"] = WriterWindow(look)
    return app, win


def main(image="", to=""):
    lock = instance.lock(APP)
    if lock is None:
        line = "IMAGE\t%s\t%s" % (image, to)
        return 0 if instance.hand_over(SOCK, line, wait=8) else 1
    app, win = build()

    def command(line, pid):
        if line.startswith("IMAGE\t"):
            _c, img, dev = (line.split("\t") + ["", ""])[:3]
            if win.writing:
                widgets.raise_window(win)
                return "ERR busy writing"
            if img:
                win.set_image(img)
            if dev:
                win.select_drive(dev)
            widgets.raise_window(win)
            return "OK"
        if line == "STATUS":
            import json
            return json.dumps(win.status_dict())
        if line in ("PING", "SHOW"):
            widgets.raise_window(win)
            return "OK"
        if line == "QUIT":
            return "OK", win.close
        return "ERR unknown command"

    server = QtLineServer(SOCK, command, parent=app)
    server.listen()
    if image:
        win.set_image(image)
    if to:
        win.select_drive(to)
    win.show()
    widgets.raise_window(win)
    app.exec()
    server.close()
    return leave.leave(0, threads=[w for w in WORKERS if w.is_alive()])


if __name__ == "__main__":
    sys.exit(main(*(sys.argv[1:3])))
