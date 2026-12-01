"""The window on a private hidden screen (run through nfua_hidden), fed by the stand-in disks
(layout "extra": this PC plus a USB stick, an MBR disk, LUKS, an fstab mount, a blank disk, a
listed disk and a DVD drive). Lists, selection shared by every view, menus and their greyed
entries with reasons, every change through its dialog and its tier's confirmation to the
stand-in udisks2 on a private bus, Open, views, Properties (label), hot-plug through a stand-in
udev monitor. Never touches :0, the system bus or a real disk: every disk tool on PATH is a trap."""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
W = os.environ["W"]
REGION = os.path.join(W, "region.json")
with open(REGION, "w") as f:
    json.dump({"numbers": "en_US", "dates": "en_US"}, f)
os.environ["NFUA_SHELL_REGION"] = ""
os.environ["NFUA_SHELL_REGION_FILE"] = REGION

import wire      # noqa: E402,F401
import fixture   # noqa: E402
F = fixture.setup(os.path.join(W, "fake"), "extra")
BUS = fixture.Bus(F)
os.environ["NFUA_DISKMGMT_SERVER"] = os.path.join(W, "gui.sock")
os.environ["NFUA_DISKMGMT_CONFIRM_DELAY"] = "1"
os.environ["NFUA_DISKMGMT_DEBOUNCE_MS"] = "150"

from nfua_common import config, scale   # noqa: E402
scale.qt_scaling_off("nfua-diskmgmt")

from PyQt6.QtCore import QEventLoop, QPoint, Qt, QTimer   # noqa: E402
from PyQt6.QtTest import QTest   # noqa: E402
from PyQt6.QtWidgets import QApplication, QMenu, QMessageBox, QPushButton   # noqa: E402

from nfua_common.testing.check import Checks   # noqa: E402

import actions   # noqa: E402
import app   # noqa: E402
import dialogs   # noqa: E402
import disks   # noqa: E402
import udisks   # noqa: E402
import props     # noqa: E402

t = Checks("gui")


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return cond()


qa, win = app.build(2.0)
win.load_now()
win.show()
win.start_watch()
until(lambda: win.isVisible(), 3)
spin(300)


def rows(tw):
    return [[tw.topLevelItem(i).text(c) for c in range(tw.columnCount())] for i in range(tw.topLevelItemCount())]


def row_of(tw, ident):
    for i in range(tw.topLevelItemCount()):
        if tw.topLevelItem(i).data(0, app.ROLE) == ident:
            return tw.topLevelItem(i)
    return None


def menu_actions(m):
    out = {}
    for a in m.actions():
        if a.isSeparator():
            continue
        out[a.text().replace("&", "")] = a
    return out


def menu_for(ident):
    win.select(ident)
    m = win.popup_menu(None, win.mapToGlobal(QPoint(50, 50)))
    spin(60)
    acts = menu_actions(m)
    m.close()
    return acts


def close_boxes():
    for w in qa.topLevelWidgets():
        if isinstance(w, QMessageBox) and w.isVisible():
            w.done(QMessageBox.StandardButton.Ok)
    spin(50)


def unbuddied(top):
    """Labels with an & mnemonic (not a literal &&) but no buddy: Alt+letter would do nothing."""
    import re
    from PyQt6.QtWidgets import QLabel
    return [lab.text() for lab in top.findChildren(QLabel)
            if re.search(r"&[^&]", lab.text().replace("&&", "")) and lab.buddy() is None]


# ---------------------------------------------------------------- lists
def lists():
    t.eq([win.volume_list.headerItem().text(i) for i in range(8)],
         ["Volume", "Layout", "Type", "File System", "Status", "Capacity", "Free Space", "% Free"], "volume list columns")
    t.eq([win.disk_list.headerItem().text(i) for i in range(7)],
         ["Disk", "Type", "Capacity", "Unallocated Space", "Status", "Device Type", "Partition Style"], "disk list columns")
    t.eq(win.volume_list.topLevelItemCount(), 15, "15 volumes")
    t.eq(win.disk_list.topLevelItemCount(), 11, "10 disks + 1 DVD drive")
    tor = row_of(win.volume_list, "sda2")
    t.eq([tor.text(i) for i in range(8)][:6], ["Torrent (G:)", "Simple", "Basic", "NTFS",
                                                "Healthy (Basic Data Partition)", "3726.01 GB"], "Torrent row")
    t.eq(tor.text(7), "86 %", "Torrent % Free")
    q = row_of(win.volume_list, "sdd2")
    t.ok("tier B" in q.toolTip(0).lower() or "Tier B" in q.toolTip(0), "clone row tooltip names tier B: %r" % q.toolTip(0)[:60])
    t.eq(row_of(win.volume_list, "sde1").text(6), "", "unmounted: no free space")
    blank = row_of(win.disk_list, "sdh")
    t.eq([blank.text(i) for i in (0, 1, 2, 3, 6)], ["Disk 8", "Basic", "250.00 GB", "250.00 GB", "Not Initialized"], "blank disk row")
    usb = row_of(win.disk_list, "sde")
    t.eq((usb.text(1), usb.text(5)), ("Removable", "USB"), "USB disk row")
    # sorting by capacity is numeric
    win.volume_list.sortByColumn(5, Qt.SortOrder.DescendingOrder)
    caps = [win.volume_list.topLevelItem(i).data(5, app.SORT) for i in range(win.volume_list.topLevelItemCount())]
    t.eq(caps, sorted(caps, reverse=True), "capacity sorts by size, not text")
    t.eq(win.volume_list.topLevelItem(0).data(0, app.ROLE), "sda2", "largest first: Torrent")
    win.volume_list.sortByColumn(0, Qt.SortOrder.AscendingOrder)
    t.eq(len(win.map.rows), 11, "graphical view: a row per disk")
    t.eq(win.map.rows[1], ["sda", "sda2"], "Disk 1 row: header + Torrent (MSR not drawn)")
    t.ok(any(i.endswith("free@%d" % 0) or "free@" in i for i in win.map.rows[8]), "blank disk drawn as unallocated")


t.section(lists)


# ---------------------------------------------------------------- selection
def selection():
    win.volume_list.setCurrentItem(row_of(win.volume_list, "sdb1"))
    spin(50)
    t.eq(win.map.sel, "sdb1", "list → map")
    t.eq(win.disk_list.currentItem().data(0, app.ROLE), "sdb", "list → disk list shows its disk")
    r = win.map.rect_of("sda2")
    win.map_scroll.ensureVisible(r.center().x(), r.center().y())
    spin(50)
    QTest.mouseClick(win.map, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, r.center())
    spin(50)
    t.eq(win.sel, "sda2", "click in the map selects")
    t.eq(win.volume_list.currentItem().data(0, app.ROLE), "sda2", "map → volume list")
    win.map.setFocus()
    QTest.keyClick(win.map, Qt.Key.Key_Left)
    t.eq(win.sel, "sda", "Left: the disk header")
    QTest.keyClick(win.map, Qt.Key.Key_Down)
    t.eq(win.sel, "sdb", "Down: next disk")
    QTest.keyClick(win.map, Qt.Key.Key_End)
    t.eq(win.sel, "sdb1", "End: last box of the row")
    gap = win.map.rows[5][-1]
    win.select(gap)
    t.ok(not win.actions["properties"].isEnabled(), "unallocated: Properties greyed")
    win.select("sda2")
    t.ok(win.actions["properties"].isEnabled(), "volume: Properties on")


t.section(selection)


# ---------------------------------------------------------------- menus
CHANGES = ["Mark Partition as Active", "Change Drive Letter and Paths...", "Format...", "Extend Volume...",
           "Shrink Volume...", "Delete Volume..."]


def menus():
    a = menu_for("sdd2")
    t.eq([k for k in a][:4], ["Open", "Explore", "Mount", "Unmount"], "volume menu starts Open, Explore, Mount, Unmount")
    t.ok(a["Open"].isEnabled() and a["Explore"].isEnabled(), "Linux clone (mounted): Open / Explore on")
    t.ok(a["Unmount"].isEnabled() and a["Unmount"].statusTip().startswith("Tier B: a bootable Linux system"),
         "Linux clone: Unmount offered, its status says tier B")
    for k in ("Format...", "Delete Volume...", "Change Drive Letter and Paths..."):
        t.ok(a[k].isEnabled() and a[k].statusTip().startswith("Tier B"), "Linux clone: %s offered as tier B" % k)
    t.ok(not a["Mark Partition as Active"].isEnabled() and "MBR" in a["Mark Partition as Active"].statusTip(), "GPT: no Mark Active")
    t.ok(not a["Add Mirror..."].isEnabled() and a["Add Mirror..."].statusTip() == actions.NOT_ON_THIS_PC, "Add Mirror: not on this PC")
    t.ok(a["Properties"].isEnabled(), "Properties on")
    a = menu_for("nvme0n1p2")
    for k in ("Mount", "Unmount") + tuple(CHANGES):
        t.ok(not a[k].isEnabled(), "C: (root): %s greyed" % k)
    t.eq(a["Delete Volume..."].statusTip(), "You cannot delete the system partition: Linux runs from it.", "the classic wording for C:")
    t.ok(a["Format..."].toolTip().startswith("<qt>You cannot format this volume: the running Linux system is on it"),
         "the reason as a wrapped tooltip")
    a = menu_for("nvme0n1p1")
    t.eq(a["Delete Volume..."].statusTip(), "You cannot delete the EFI System Partition: the running system started from it.",
         "the running ESP")
    a = menu_for("sde1")
    t.ok(a["Mount"].isEnabled(), "USB stick: Mount on")
    t.ok(not a["Unmount"].isEnabled() and a["Unmount"].statusTip() == "Not mounted.", "USB stick: Unmount greyed (not mounted)")
    t.ok(not a["Open"].isEnabled() and a["Open"].statusTip() == app.NOT_MOUNTED, "USB stick: Open greyed until mounted")
    for k in ("Format...", "Delete Volume...", "Extend Volume...", "Shrink Volume..."):
        t.ok(a[k].isEnabled() and not a[k].statusTip().startswith("Tier B"), "USB stick: %s offered (tier C)" % k)
    a = menu_for("sda2")
    t.ok(a["Unmount"].isEnabled() and not a["Mount"].isEnabled(), "Torrent: Unmount on, Mount greyed")
    t.ok(not a["Extend Volume..."].isEnabled() and "no unallocated space" in a["Extend Volume..."].statusTip(), "Torrent: no Extend")
    a = menu_for("sdg2")
    t.ok(not a["Unmount"].isEnabled() and "/mnt/data" in a["Unmount"].statusTip(), "fstab mount: Unmount greyed with the reason")
    a = menu_for("sdi1")
    t.ok(not a["Shrink Volume..."].isEnabled() and "exFAT" in a["Shrink Volume..."].statusTip(), "exFAT: no Shrink")
    a = menu_for(win.map.rows[5][-1])
    t.ok(a["New Simple Volume..."].isEnabled(), "USB stick's free space: New Simple Volume offered")
    t.ok(not a["New Spanned Volume..."].isEnabled(), "New Spanned Volume: not on this PC")
    a = menu_for("sdh")
    t.ok("Initialize Disk" in a and a["Initialize Disk"].isEnabled(), "blank disk: Initialize Disk offered")
    a = menu_for(win.map.rows[8][-1])
    t.ok(not a["New Simple Volume..."].isEnabled() and "initialize it first" in a["New Simple Volume..."].statusTip(),
         "blank disk's space: initialize first")
    a = menu_for("sdd")
    t.ok(not a["Convert to Dynamic Disk..."].isEnabled(), "Convert to Dynamic: greyed")
    t.ok(a["Convert to MBR Disk"].isEnabled() and a["Convert to MBR Disk"].statusTip().startswith("Tier B"), "clone disk: Convert is B")
    t.ok(not a["Offline"].isEnabled() and "removable" in a["Offline"].statusTip(), "internal disk: no Offline")
    a = menu_for("nvme0n1")
    t.ok(not a["Convert to MBR Disk"].isEnabled() and "disk of the running system" in a["Convert to MBR Disk"].statusTip(),
         "System disk: Convert refused")
    t.ok(menu_for("sde")["Offline"].isEnabled(), "USB disk: Offline offered")
    a = menu_for("sdf")
    t.ok("Convert to GPT Disk" in a and not a["Convert to GPT Disk"].isEnabled(), "MBR disk with active swap: refused")
    win.select("sdd2")
    win.fill_action_menu()
    top = menu_actions(win.action_menu)
    t.ok(all(k in top for k in ("Refresh", "Rescan Disks", "Create VHD", "Attach VHD", "All Tasks", "Help")), "Action menu entries")
    t.ok(not top["Create VHD"].isEnabled(), "Create VHD greyed")
    sub = menu_actions(top["All Tasks"].menu())
    t.ok(sub["Format..."].isEnabled() and sub["Format..."].statusTip().startswith("Tier B"), "All Tasks = the volume's menu")
    view = [m for m in win.menuBar().findChildren(QMenu) if m.title() == "&View"][0]
    t.eq([x.text() for x in view.actions() if not x.isSeparator()][:2], ["&Top", "&Bottom"], "View: Top / Bottom")


t.section(menus)


def last_confirm(kind=None):
    for k, w in reversed(win.confirms):
        if kind is None or k == kind:
            return w
    return None


def wait_confirm(n, seconds=10):
    return until(lambda: len(win.confirms) > n, seconds)


def calls_since(n):
    return [(c["method"], c["device"]) for c in fixture.calls(F)[n:]]


# ---------------------------------------------------------------- mount / unmount
def mounting():
    os.environ["NFUA_DISKMGMT_CONFIRM"] = "1"
    n0 = len(fixture.calls(F))
    t.ok(win.do_action("mount", "sde1"), "Mount started")
    t.ok("sde1" in win.busy, "busy while it runs")
    a = menu_for("sde1")
    t.ok(not a["Mount"].isEnabled() and "Already working" in a["Mount"].statusTip(), "no second Mount while busy")
    t.ok(until(lambda: not win.busy and win.lay.find("sde1").mounted, 8), "the stick is mounted and the window follows")
    t.eq(win.last_action["ok"], True, "last action ok")
    t.eq(row_of(win.volume_list, "sde1").text(7), "33 %", "free space shown after mount")
    a = menu_for("sde1")
    t.ok(a["Open"].isEnabled() and a["Unmount"].isEnabled(), "now Open and Unmount")
    n = len(win.confirms)
    win.do_action("unmount", "sde1")
    t.ok(wait_confirm(n), "Unmount asks")
    box = win.confirm_box
    t.ok(box.isVisible() and "Unmount STICK" in box.text(), "Unmount asks: %r" % box.text()[:40])
    box.done(QMessageBox.StandardButton.No)
    spin(200)
    t.ok(win.lay.find("sde1").mounted and not win.busy, "No: still mounted")
    n = len(win.confirms)
    win.do_action("unmount", "sde1")
    wait_confirm(n)
    win.confirm_box.done(QMessageBox.StandardButton.Yes)
    t.ok(until(lambda: not win.busy and not win.lay.find("sde1").mounted, 8), "Yes: unmounted")
    fixture.polkit(F, busy=["Unmount"])
    os.environ["NFUA_DISKMGMT_CONFIRM"] = "0"
    win.do_action("unmount", "sda2")
    t.ok(until(lambda: not win.busy and getattr(win, "last_action", {}).get("volume") == "sda2", 8), "unmount of a busy volume ends")
    t.eq(win.last_action["ok"], False, "it failed")
    t.ok("in use" in win.messages[-1], "the message says it is in use: %s" % win.messages[-1])
    t.ok(win.lay.find("sda2").mounted, "Torrent still mounted")
    fixture.polkit(F)
    close_boxes()
    t.eq(win.do_action("unmount", "nvme0n1p2"), False, "root: refused before any plan")
    t.ok(win.messages[-1].startswith("Refused: in use by the running system"), "and says why")
    close_boxes()
    m = win.popup_menu("sde1", win.mapToGlobal(QPoint(40, 40)))
    menu_actions(m)["Mount"].trigger()
    m.close()
    t.ok(until(lambda: not win.busy and win.lay.find("sde1").mounted, 8), "Mount from the menu works")
    t.eq(calls_since(n0), [("Mount", "/dev/sde1"), ("Unmount", "/dev/sde1"), ("Unmount", "/dev/sda2"), ("Mount", "/dev/sde1")],
         "exactly these udisks calls")
    os.environ["NFUA_DISKMGMT_CONFIRM"] = "1"


t.section(mounting)


# ---------------------------------------------------------------- changes through the dialogs
def changes():
    n0 = len(fixture.calls(F))
    # C: Format Torrent: Format dialog -> the usual question -> in-use question -> udisks
    win.change("format", "sda2")
    dlg = win.param_dialog
    t.ok(isinstance(dlg, dialogs.FormatDialog) and dlg.windowTitle() == "Format G:", "Format G: dialog")
    t.eq([dlg.fs.itemText(i) for i in range(dlg.fs.count())], ["NTFS", "exFAT", "ext4"], "no FAT32 for 3.6 TB")
    t.ok(not dlg.alloc.isEnabled() and not dlg.compress.isEnabled() and dlg.quick.isChecked(), "the classic fields")
    dlg.label.setText("Torrent")
    n = len(win.confirms)
    dlg.ok.click()
    t.ok(wait_confirm(n), "planned, then asked")
    box = last_confirm("C")
    t.eq(box.text(), actions.WIN_TEXT["format"], "the classic format question")
    t.ok("Block.Format('ntfs'" in box.detailedText(), "Show Details = the dry run")
    t.eq(box.defaultButton(), box.button(QMessageBox.StandardButton.No), "No is the default")
    box.done(QMessageBox.StandardButton.Yes)
    t.ok(wait_confirm(n + 1), "then the in-use question")
    box2 = last_confirm("C")
    t.ok("Torrent (G:) (/run/media/user/Torrent) is mounted" in box2.text(), "names the mount: %r" % box2.text()[:70])
    box2.done(QMessageBox.StandardButton.Yes)
    t.ok(until(lambda: not win.busy and win.last_action.get("action") == "format", 8), "format ran")
    t.eq(calls_since(n0), [("Unmount", "/dev/sda2"), ("Format", "/dev/sda2"), ("Mount", "/dev/sda2")], "unmount, format, mount")
    # C cancelled: nothing sent
    n1 = len(fixture.calls(F))
    n = len(win.confirms)
    win.change("delete", "sdb1")
    wait_confirm(n)
    last_confirm("C").done(QMessageBox.StandardButton.No)
    spin(200)
    t.eq(len(fixture.calls(F)), n1, "No: nothing sent")
    t.ok(open(os.path.join(F, "changes.log")).read().splitlines()[-1].split("\t")[1] == "cancelled", "cancel logged")

    # B: Delete the clone volume: red dialog, typed label, 5 s (1 s in the test), Cancel default
    n = len(win.confirms)
    win.change("delete", "sdd2")
    t.ok(wait_confirm(n), "the clone delete is planned")
    b = last_confirm("B")
    t.ok(isinstance(b, dialogs.ConfirmB), "tier B: the red dialog")
    t.ok(b.cancel.isDefault() and not b.ok.isDefault(), "Cancel is the default button")
    t.ok(not b.ok.isEnabled() and b.ok.text().startswith("&Delete ("), "Delete greyed, counting down: %r" % b.ok.text())
    from PyQt6.QtWidgets import QLabel
    texts = " ".join(l.text() for l in b.findChildren(QLabel))
    t.ok("backups, which you asked to keep" in texts and "restart-to linux" in texts, "names backups and restart-to linux")
    t.ok("Partition.Delete" in b.calls.toPlainText(), "the dry run is shown")
    QTest.keyClicks(b.typed, "linux_CLONE")
    until(lambda: b.left <= 0, 3)
    spin(150)
    t.ok(not b.ok.isEnabled(), "wrong case: still greyed")
    QTest.keyClick(b.typed, Qt.Key.Key_Return)
    spin(100)
    t.ok(b.isVisible() and not b.ok.isEnabled(), "Enter in the field neither confirms nor cancels")
    b.typed.setText("linux_clone")
    spin(150)
    t.ok(b.ok.isEnabled() and b.ok.text() == "&Delete", "exact label + time passed: Delete on")
    b.reject()
    spin(200)
    t.eq(win.lay.find("sdd2") is not None, True, "Cancel: the clone volume is still there")
    # again, and through: typed before the time is up keeps it greyed
    os.environ["NFUA_DISKMGMT_CONFIRM_DELAY"] = "1.5"
    n = len(win.confirms)
    n2 = len(fixture.calls(F))
    win.change("delete", "sdd1")
    wait_confirm(n)
    b = last_confirm("B")
    b.typed.setText("EFI_CLONE")
    spin(100)
    t.ok(not b.ok.isEnabled(), "right text before the delay: still greyed")
    t.ok(until(lambda: b.ok.isEnabled(), 4), "enabled once the time is up")
    b.ok.click()
    t.ok(until(lambda: not win.busy and win.lay.find("sdd1") is None, 8), "the clone's ESP deleted (stand-in)")
    t.eq(calls_since(n2), [("Delete", "/dev/sdd1")], "one udisks call")
    os.environ["NFUA_DISKMGMT_CONFIRM_DELAY"] = "1"

    # A: nothing to confirm, the menu is greyed and change() refuses
    t.eq(win.change("delete", "nvme0n1p2"), False, "A: refused")
    t.eq(win.messages[-1], "You cannot delete the system partition: Linux runs from it.", "with the classic wording")
    t.ok("\trefused\t" in open(os.path.join(F, "changes.log")).read().splitlines()[-1], "the refusal is logged")
    close_boxes()

    # Shrink: the room is queried in a worker, then the classic dialog
    win.change("shrink", "sde1")
    t.ok(until(lambda: isinstance(getattr(win, "param_dialog", None), dialogs.ShrinkDialog), 8), "Shrink dialog")
    sd = win.param_dialog
    t.eq(sd.windowTitle(), "Shrink STICK", "title")
    t.ok(sd.amount.maximum() > 0 and sd.after.text() == str(40 * 1024 - sd.amount.value()), "the four classic numbers")
    sd.amount.setValue(1024)
    t.eq(sd.after.text(), str(39 * 1024), "total after follows the amount")
    n = len(win.confirms)
    n3 = len(fixture.calls(F))
    sd.ok.click()
    t.ok(wait_confirm(n), "mounted stick: the in-use question")
    last_confirm("C").done(QMessageBox.StandardButton.Yes)
    t.ok(until(lambda: not win.busy and win.lay.find("sde1").size == 39 * 1024 ** 3, 8), "shrunk by 1 GB")
    t.eq([m for m, _d in calls_since(n3)], ["Unmount", "Filesystem.Resize", "Partition.Resize", "Mount"], "NTFS shrink calls")

    # Extend into the space after it
    win.change("extend", "sde1")
    ed = win.param_dialog
    t.ok(isinstance(ed, dialogs.ExtendDialog), "Extend Volume Wizard")
    ed.amount.setValue(512)
    n = len(win.confirms)
    ed.ok.click()
    wait_confirm(n)
    last_confirm("C").done(QMessageBox.StandardButton.Yes)
    t.ok(until(lambda: not win.busy and win.lay.find("sde1").size == 39 * 1024 ** 3 + 512 * 1024 ** 2, 8), "extended by 512 MB")

    # Change Drive Letter and Paths: the Explorer is asked first (worker), then the dialog
    win.change("paths", "sda2")
    t.ok(until(lambda: isinstance(getattr(win, "param_dialog", None), dialogs.PathsDialog) and win.param_dialog.vol.id == "sda2", 8),
         "paths dialog after the Explorer answered")
    pd = win.param_dialog
    t.eq(pd.windowTitle(), "Change Drive Letter and Paths for Torrent (G:)", "paths dialog title")
    t.eq(pd.list.item(0).text(), "G:", "the letter is listed")
    t.ok(pd.change.isEnabled() and pd.remove.isEnabled(), "letter: Change and Remove offered")
    cd = pd.do_change()
    t.ok("H" not in [cd.letters.itemText(i) for i in range(cd.letters.count())], "only free letters")
    cd.letters.setCurrentText("K")
    n = len(win.confirms)
    nx = len(fixture.log(F, "explorer.log"))
    cd.ok.click()
    t.ok(wait_confirm(n), "the usual letter question")
    t.eq(last_confirm("C").text(), actions.LETTER_QUESTION, "'Some programs that rely on drive letters...'")
    last_confirm("C").done(QMessageBox.StandardButton.Yes)
    t.ok(until(lambda: not win.busy and win.lay.find("sda2").letter == "K", 8), "Torrent is K: now")
    t.ok("--set-letter /dev/sda2 K" in fixture.log(F, "explorer.log")[nx:], "by device")
    win.change("letter", "sda2", {"letter": "G"})
    n = len(win.confirms)
    t.ok(wait_confirm(n), "and back to G:")
    last_confirm("C").done(QMessageBox.StandardButton.Yes)
    t.ok(until(lambda: not win.busy and win.lay.find("sda2").letter == "G", 8), "Torrent is G: again")
    win.change("letter", "sda2", {"letter": "H"})
    t.ok(until(lambda: win.messages and win.messages[-1].startswith("Drive letter H: is already taken"), 8), "H in use: the classic text")
    close_boxes()
    win.change("paths", "sda2")
    until(lambda: isinstance(getattr(win, "param_dialog", None), dialogs.PathsDialog) and win.param_dialog is not pd, 8)
    pd = win.param_dialog
    ad = pd.do_add()
    t.ok(not ad.r_letter.isEnabled() and "already has the letter G:" in ad.r_letter.toolTip(), "Add: it has a letter: use Change")
    ad.path.setText("/mnt/empty")
    ad.ok.click()
    t.ok(until(lambda: not win.busy and "/mnt/empty" in open(os.path.join(F, "fstab")).read(), 8), "fstab entry added")
    win.change("paths", "sda2")
    until(lambda: win.param_dialog is not pd and isinstance(win.param_dialog, dialogs.PathsDialog), 8)
    pd = win.param_dialog
    t.eq(pd.list.item(1).text(), "/mnt/empty", "the path is listed")
    pd.list.setCurrentRow(1)
    t.ok(pd.remove.isEnabled(), "a path can be removed")
    pd.remove.click()
    t.ok(until(lambda: not win.busy and "/mnt/empty" not in open(os.path.join(F, "fstab")).read(), 8), "removed")
    # the Explorer does not answer (old / failing): the letter part is greyed again
    with open(os.path.join(F, "explorer-mode"), "w") as f:
        f.write("old")
    win.change("paths", "sdb1")
    until(lambda: isinstance(win.param_dialog, dialogs.PathsDialog) and win.param_dialog.vol.id == "sdb1", 8)
    pd = win.param_dialog
    t.ok(not pd.change.isEnabled() and "does not answer" in pd.remove.toolTip(), "no letter interface: greyed, says why")
    pd.reject()
    os.remove(os.path.join(F, "explorer-mode"))

    # Initialize, then New Simple Volume wizard on the blank disk
    win.change("initialize", "sdh")
    idl = win.param_dialog
    t.ok(isinstance(idl, dialogs.InitializeDialog) and idl.gpt.isChecked(), "Initialize Disk: GPT preselected")
    t.eq(unbuddied(idl), [], "Initialize Disk: every & label has a buddy")
    idl.ok.click()
    t.ok(until(lambda: not win.busy and win.lay.find("sdh").style == "GPT", 8), "initialized GPT")
    gap = [s for s in win.lay.find("sdh").segments if s.kind == "gap"][0]
    win.change("new", gap.id)
    wz = win.param_dialog
    t.ok(isinstance(wz, dialogs.NewVolumeWizard), "New Simple Volume Wizard")
    t.eq(unbuddied(wz), [], "New Simple Volume Wizard: every & label has a buddy (size, file system, unit, label)")
    t.ok(any(lab.buddy() is wz.size for lab in wz.findChildren(dialogs.QLabel)), "Alt+S goes to the size box")
    t.ok(not wz.r_letter.isEnabled() and wz.r_none.isChecked(), "letter greyed, 'do not assign' chosen")
    wz.size.setValue(10240)
    wz.fs.setCurrentIndex(wz.fs.findData("ext4"))
    wz.label.setText("work")
    for _ in range(4):
        wz.next()
    t.ok("Volume size: 10240 MB" in wz.summary.text() and "File system: ext4" in wz.summary.text(), "summary page")
    wz.accept()
    t.ok(until(lambda: not win.busy and win.lay.find("sdh1") is not None, 8), "the new volume exists")
    t.eq((win.lay.find("sdh1").fstype, win.lay.find("sdh1").label, win.lay.find("sdh1").size), ("ext4", "work", 10 * 1024 ** 3),
         "ext4 'work' 10 GB")

    # Properties: rename a C volume with Apply
    dlg = win.open_properties("sdb1")
    spin(100)
    t.ok(not dlg.label_edit.isReadOnly(), "the label can be edited")
    dlg.label_edit.setText("Dawn8")
    dlg.label_edit.textEdited.emit("Dawn8")
    t.ok(dlg.apply_button.isEnabled(), "Apply on after an edit")
    n = len(win.confirms)
    dlg.apply_button.click()
    t.ok(wait_confirm(n), "NTFS label: unmounted first, so it asks")
    last_confirm("C").done(QMessageBox.StandardButton.Yes)
    t.ok(until(lambda: not win.busy and win.lay.find("sdb1").label == "Dawn8", 8), "renamed Dawn8")
    try:
        dlg.close()
    except RuntimeError:
        pass
    dlg = win.open_properties("nvme0n1p2")
    spin(80)
    t.ok(dlg.label_edit.isReadOnly(), "C: label read-only (tier A)")
    dlg.close()

    # Offline the USB stick
    n = len(win.confirms)
    win.change("offline", "sde")
    wait_confirm(n)
    last_confirm("C").done(QMessageBox.StandardButton.Yes)
    wait_confirm(n + 1)
    last_confirm("C").done(QMessageBox.StandardButton.Yes)
    t.ok(until(lambda: not win.busy and win.lay.find("sde") is None, 8), "the stick is offline (powered off, gone)")

    # From a Claude session (real udisks, here the harness gate): the dry run, never the real question
    real, win.client = win.client, udisks.Client(address="")
    n = len(win.confirms)
    nc = len(fixture.calls(F))
    win.change("delete", "sdb1")
    t.ok(wait_confirm(n), "planned")
    kind, box = win.confirms[-1]
    t.eq(kind, "gate", "the gate's message, not a confirmation")
    t.ok(box.text().startswith("Inside a test harness") and "Partition.Delete" in box.detailedText(), "says why, shows the dry run")
    box.done(QMessageBox.StandardButton.Ok)
    win.client = real
    t.eq(len(fixture.calls(F)), nc, "nothing sent")
    t.ok(all("nvme0n1" not in c["device"] for c in fixture.calls(F)), "the system disk never got a udisks call")


t.section(changes)


def opening():
    n = len(fixture.log(F, "open.log"))
    t.ok(win.open_volume("sda2"), "Open Torrent")
    t.ok(win.open_volume("sda2", explore=True), "Explore Torrent")
    t.ok(until(lambda: len(fixture.log(F, "open.log")) >= n + 2, 5), "the opener ran twice")
    t.eq(fixture.log(F, "open.log")[-1], "/run/media/user/Torrent", "with the mount point")
    t.eq(win.open_volume("sdc3"), False, "an unmounted ESP: nothing to open")


t.section(opening)


def cleanup():
    from PyQt6.QtWidgets import QPushButton
    dlg = win.open_properties("sda2")
    b = dlg.findChild(QPushButton, "diskcleanup")
    t.ok(b is not None and b.isEnabled() and b.text().replace("&", "") == "Disk Cleanup",
         "Torrent's Properties: a Disk Cleanup button beside the pie")
    n = len(fixture.log(F, "cleanup.log"))
    b.click()
    t.ok(until(lambda: len(fixture.log(F, "cleanup.log")) > n, 5), "the button starts Disk Cleanup")
    t.eq(fixture.log(F, "cleanup.log")[-1], "--drive /run/media/user/Torrent", "nfua-cleanup --drive <mount point>")
    e = win.open_properties("sdc3")      # both stay open: the Properties checks below reuse them
    t.eq(e.findChild(QPushButton, "diskcleanup"), None, "a volume without a mount point: no Disk Cleanup button")
    t.eq(win.disk_cleanup("sdc3"), False, "... and nothing to start for it")
    keep = os.environ.pop("NFUA_DISKMGMT_CLEANUP")
    try:
        t.eq(win.cleanup_argv("/run/media/user/Torrent"), None, "inside the harness the real nfua-cleanup is never used")
        d2 = props.VolumeProperties(win.look, win.lay, win.lay.item("sda2"), win, change=win.change,
                                    cleanup=win.disk_cleanup, cleanup_ready=False)
        b2 = d2.findChild(QPushButton, "diskcleanup")
        t.ok(b2 is not None and not b2.isEnabled() and "not installed" in b2.toolTip(),
             "not installed: the button is greyed with the reason")
        d2.deleteLater()
    finally:
        os.environ["NFUA_DISKMGMT_CLEANUP"] = keep


t.section(cleanup)


# ---------------------------------------------------------------- views
def views():
    t.eq((win.top, win.bottom), ("volumes", "graph"), "default: volume list over graphical view")
    win.set_view("top", "graph")
    t.eq((win.top, win.bottom), ("graph", "volumes"), "Top = Graphical swaps the panes")
    t.ok(win.map_scroll.parent() is win.slots["top"], "the map is in the top pane")
    win.set_view("bottom", "disks")
    t.eq((win.top, win.bottom), ("graph", "disks"), "Bottom = Disk List")
    t.ok(not win.volume_list.isVisible(), "the volume list is not shown")
    win.set_view("bottom", "hidden")
    t.ok(not win.slots["bottom"].isVisible(), "Bottom = Hidden")
    st = config.read(app.state_file())
    t.eq((st.get("top"), st.get("bottom")), ("graph", "hidden"), "saved in the state file")
    t.ok(app.state_file().startswith(os.environ["HOME"]), "the state file is in the throwaway HOME")
    win.set_view("top", "volumes")
    win.set_view("bottom", "graph")
    t.eq((win.top, win.bottom), ("volumes", "graph"), "back to the default")
    t.ok(win.map.isVisible() and win.volume_list.isVisible(), "both shown again")


t.section(views)


# ---------------------------------------------------------------- properties
def properties():
    dlg = win.open_properties("sda2")
    spin(100)
    t.eq([dlg.tabs.tabText(i) for i in range(dlg.tabs.count())], ["General", "Tools", "Hardware", "Details"], "volume tabs")
    t.eq(dlg.windowTitle(), "Torrent (G:) Properties", "title")
    btn = {b.text(): b for b in dlg.findChildren(QPushButton)}
    t.ok(not btn["Check"].isEnabled() and not btn["Optimize"].isEnabled(), "Check / Optimize greyed")
    t.ok(not btn["&Apply"].isEnabled(), "Apply greyed until the label is edited")
    rows_ = {dlg.details_table.topLevelItem(i).text(0): dlg.details_table.topLevelItem(i).text(1)
             for i in range(dlg.details_table.topLevelItemCount())}
    t.eq(rows_["Tier"], "Data volume (tier C): the usual warnings before a change.", "Details: tier")
    t.ok(rows_["UUID"], "Details: UUID")
    t.eq(win.open_properties("sda2"), dlg, "a second open raises the same dialog")
    dlg.hw_table.setCurrentItem(dlg.hw_table.topLevelItem(4))
    t.ok("working properly" in dlg.hw_text.text(), "Hardware tab: status")
    dlg.close()
    spin(100)
    q = win.open_properties("sdd2")
    spin(100)
    from PyQt6.QtWidgets import QLabel
    texts = " ".join(l.text() for l in q.findChildren(QLabel))
    t.ok("Tier B:" in texts and "backups" in texts, "clone General: tier B and why (its ESP was deleted above)")
    q.close()
    dd = win.open_properties("sdd")
    spin(100)
    t.eq([dd.tabs.tabText(i) for i in range(dd.tabs.count())], ["General", "Volumes", "Health", "Details"], "disk tabs")
    sm = {dd.smart_table.topLevelItem(i).text(0): dd.smart_table.topLevelItem(i).text(1)
          for i in range(dd.smart_table.topLevelItemCount())}
    t.ok(sm["SMART status"].startswith("OK"), "Health: SMART OK")
    t.eq(sm["Powered on"], "28,196 hours (1,174 days)", "Health: power-on hours")
    t.eq(dd.volumes_table.topLevelItemCount(), 1, "Volumes tab lists its 1 remaining volume")
    dd.close()
    spin(80)
    # the same drive with a SMART value that cannot be true: neither OK nor failing is shown
    import props
    ap = os.path.join(F, "smart-attrs", "Samsung_SSD_860_EVO_2TB_S000TEST000004D.json")
    keep = open(ap).read()
    a = json.loads(keep)
    for x in a:
        if x[1] == "power-cycle-count":
            x[6] = 0
    with open(ap, "w") as f:
        json.dump(a, f)
    n = win.scans
    win.rescan(user=True)
    until(lambda: win.scans > n)
    du = win.open_properties("sdd")
    spin(100)
    sm = {du.smart_table.topLevelItem(i).text(0): du.smart_table.topLevelItem(i).text(1)
          for i in range(du.smart_table.topLevelItemCount())}
    t.ok(sm["SMART status"].startswith("Unreliable"), "Health: unreliable SMART data is not called OK", sm)
    t.ok("0 power cycles" in sm.get("Cannot be true", ""), "Health: names what cannot be true", sm)
    t.eq(sm.get("The drive itself says"), "OK", "Health: what the drive itself says")
    t.eq(du.status_text.text(), props.UNRELIABLE, "General: Device status says the health data looks unreliable")
    du.close()
    spin(80)
    with open(ap, "w") as f:
        f.write(keep)
    n = win.scans
    win.rescan(user=True)
    until(lambda: win.scans > n)
    t.eq([d.smart.get("health") for d in win.lay.disks if d.kname == "sdd"], ["OK"], "the real shape again: OK as before")
    # double-click in the list and Enter in the map
    it = row_of(win.volume_list, "sdb1")
    win.volume_list.scrollToItem(it)
    spin(80)
    r = win.volume_list.visualItemRect(it)
    QTest.mouseClick(win.volume_list.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, r.center())
    QTest.mouseDClick(win.volume_list.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, r.center())
    spin(150)
    t.ok("sdb1" in win.dialogs, "double-click opens Properties")
    win.dialogs["sdb1"].close()
    spin(80)
    win.select("sdc")
    win.map.setFocus()
    QTest.keyClick(win.map, Qt.Key.Key_Return)
    spin(150)
    t.ok("sdc" in win.dialogs, "Enter in the map opens the disk's Properties")
    win.dialogs["sdc"].close()
    t.eq(win.open_properties(win.map.rows[5][-1]), None, "unallocated has no Properties")
    ab = win.about()
    spin(40)
    ab_txt = " ".join(lbl.text() for lbl in ab.findChildren(app.QLabel))
    t.ok(ab.isVisible() and ab.objectName() == "nfuaAboutDialog" and "F5" in ab_txt,
         "About shows shared AboutDialog with shortcuts", ab_txt)
    ab.close()


t.section(properties)


# ---------------------------------------------------------------- hot-plug
def hotplug():
    n = win.scans
    new = fixture._disk("sdj", 32 * 1024 ** 3, "Kingston DataTraveler", [
        fixture._part("sdj", 1, 2048, 30 * 1024 ** 3 // 512, fstype="vfat", fsver="FAT32", label="KEY",
                      uuid="1111-2222", parttype="0xc")], pttype="dos", tran="usb", rm=True, hotplug=True)
    fixture.edit(F, lambda bd: bd.append(new))
    with open(os.path.join(F, "udev-events"), "a") as f:
        f.write("UDEV  [123.4] add      /devices/pci0000:00/usb1/1-2/block/sdj (block)\n")
    t.ok(until(lambda: win.lay.find("sdj") is not None, 6), "a plugged disk appears (udev event, no polling)")
    t.ok(win.scans > n and win.monitor_events >= 1, "read again once")
    t.ok(row_of(win.disk_list, "sdj") is not None and row_of(win.volume_list, "sdj1") is not None, "in both lists")
    t.ok(menu_for("sdj1")["Mount"].isEnabled(), "its FAT32 volume may be mounted")
    dlg = win.open_properties("sdj1")
    fixture.edit(F, lambda bd: bd.remove(next(x for x in bd if x.get("kname") == "sdj")))
    with open(os.path.join(F, "udev-events"), "a") as f:
        f.write("UDEV  [125.0] remove   /devices/pci0000:00/usb1/1-2/block/sdj (block)\n")
    t.ok(until(lambda: win.lay.find("sdj") is None, 6), "unplugged: gone")
    spin(150)
    t.ok("sdj1" not in win.dialogs, "its open Properties closed")
    m = win.mount_events
    win.mounts_changed()
    t.ok(win.mount_events == m + 1, "a mount table change starts a re-read")


t.section(hotplug)


def status_and_traps():
    st = win.status()
    t.eq((st["disks"], st["volumes"], st["theme"]), (9, 14, "dark"), "status fields (the stick went offline, sdd1 deleted, sdh1 new)")
    t.ok(st["watching"]["udev"], "the udev monitor runs")
    t.eq(fixture.log(F, "traps.log"), [], "no disk tool reached")
    win.close()
    BUS.stop()
    spin(200)
    t.ok(win.monitor is None, "the monitor is stopped on close")


t.section(status_and_traps)
from nfua_common import testing   # noqa: E402
testing.qt_exit(t, threads=[w for w in app.WORKERS if w.is_alive()])
