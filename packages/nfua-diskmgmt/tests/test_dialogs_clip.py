"""M-61 & M-82 unit + offscreen clipcheck tests:
- M-61: WriterWindow Image QGroupBox, Show SHA-256 button, sha_text placeholder & min heights
  across scales (1.0, 1.5, 2.0) under Liberation Sans via nfua_common.testing.clipcheck.
- M-82: FormatDialog Capacity: row, Restore device defaults (<=32 GiB -> FAT32 vs >32 GiB -> exFAT),
  hybrid-ISO / partial-capacity removable USB drive reclaim checkbox & danger banner toggle,
  values(), caller wiring (actions.make_plan & DiskManagement._dialog_accepted -> wipe), and
  zero widget clipping across scales (1.0, 1.5, 2.0) under Liberation Sans.
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
import wire  # noqa: E402,F401

from nfua_common import testing  # noqa: E402
from nfua_common.testing import offscreen  # noqa: E402

offscreen.setup(app="nfua-diskmgmt")

W = os.environ.get("W") or tempfile.mkdtemp(prefix="nfua-dm-clip-")
REGION = os.path.join(W, "region.json")
with open(REGION, "w") as f:
    json.dump({"numbers": "en_US", "dates": "en_US"}, f)
os.environ["NFUA_SHELL_REGION"] = ""
os.environ["NFUA_SHELL_REGION_FILE"] = REGION
os.environ["NFUA_COMMON_LEAVE"] = "return"
os.environ["NFUA_DISKMGMT_CONFIRM"] = "0"

import fixture   # noqa: E402
import isostick  # noqa: E402

F = fixture.setup(os.path.join(W, "extra"), "extra")
GiB = 1024 ** 3
MiB = 1024 * 1024
fixture.edit(
    F,
    lambda bd: bd.extend(
        [
            # Hybrid-ISO 3.5 GB partition on a 32 GB removable USB stick
            isostick.disk(
                "sdz",
                32 * GiB,
                "Test USB 32GB",
                [
                    isostick.part(
                        "sdz",
                        1,
                        2048,
                        3500 * MiB,
                        fstype="vfat",
                        label="PARTIAL",
                    )
                ],
            ),
            # Multi-partition 16 GB removable USB stick
            isostick.disk(
                "sdy",
                16 * GiB,
                "Dual USB 16GB",
                [
                    isostick.part("sdy", 1, 2048, 8 * GiB, fstype="vfat", label="P1"),
                    isostick.part("sdy", 2, 2048 + (8 * GiB) // 512, 7 * GiB, fstype="ext4", label="P2"),
                ],
            ),
            # Full-capacity single-partition 16 GB removable USB stick (should NOT show reclaim)
            isostick.disk(
                "sdx",
                16 * GiB,
                "Full USB 16GB",
                [
                    isostick.part("sdx", 1, 2048, 15 * GiB + 900 * MiB, fstype="exfat", label="FULLUSB"),
                ],
            ),
        ]
    ),
)

BUS = fixture.Bus(F)
os.environ["NFUA_DISKMGMT_SERVER"] = os.path.join(W, "dm-clip.sock")

from PyQt6.QtGui import QFont                           # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel        # noqa: E402
from nfua_common.testing import clipcheck               # noqa: E402
from nfua_common.testing.check import Checks            # noqa: E402

import actions    # noqa: E402
import app as dmapp  # noqa: E402
import dialogs    # noqa: E402
import disks      # noqa: E402
import look as looks  # noqa: E402
import udisks     # noqa: E402
import writerwin  # noqa: E402

t = Checks("dialogs-clip")
CLIENT = udisks.Client()

try:
    qa = QApplication.instance()
    if qa is None:
        qa, _ = dmapp.build(1.0)
        _.hide()

    # ---------------------------------------------------------------- M-61: WriterWindow clipcheck
    print("== M-61: WriterWindow multi-scale clipcheck", flush=True)
    writer_wins = []

    def make_writer(s):
        _a, w = writerwin.build(s)
        writer_wins.append(w)
        # Verify scaled minimum heights and layout padding/spacing
        px = w.look.px
        t.ok(w.sha_text.minimumHeight() >= px(25), f"@{s}x sha_text minHeight >= {px(25)}")
        t.ok(w.sha_btn.minimumSizeHint().height() >= px(25), f"@{s}x sha_btn minSizeHint >= {px(25)}")
        t.ok(w.sha_text.height() >= w.sha_text.fontMetrics().height() + px(8), f"@{s}x sha_text height room for descenders")
        return w

    clipcheck.check_no_clipping(t, make_writer, scales=(1.0, 1.5, 2.0), label="WriterWindow")

    # ---------------------------------------------------------------- M-82: FormatDialog unit + clipcheck
    print("== M-82: FormatDialog unit checks", flush=True)
    lay = disks.Layout(read_smart=False, read_ntfs=False)
    look1 = looks.Look(1.0)
    qa.setStyleSheet(look1.qss())

    # 1) Capacity row unconditional + Restore device defaults (<=32 GiB -> FAT32, >32 GiB -> exFAT)
    v_small = lay.find("sdz1")  # 3.5 GB partition on 32 GB removable stick
    dlg_small = dialogs.FormatDialog(look1, v_small)
    t.ok(hasattr(dlg_small, "cap") and dlg_small.cap.text() == disks.gb(v_small.size),
         "Capacity row shown unconditionally for partition format: %r" % dlg_small.cap.text())
    t.ok(dlg_small.reclaim_check is not None and not dlg_small.reclaim_check.isChecked(),
         "Partial-capacity removable USB shows unchecked reclaim checkbox")
    dlg_small.label.setText("CUSTOM")
    dlg_small.fs.setCurrentIndex(dlg_small.fs.findData("ntfs"))
    dlg_small.quick.setChecked(False)
    dlg_small.defaults_btn.click()
    t.eq(dlg_small.fs.currentData(), "vfat", "Restore defaults <=32 GiB sets FAT32 (vfat)")
    t.eq(dlg_small.alloc.currentIndex(), 0, "Restore defaults sets alloc index 0")
    t.eq(dlg_small.label.text(), "", "Restore defaults clears label")
    t.eq(dlg_small.quick.isChecked(), True, "Restore defaults checks quick format")

    # Toggle reclaim_check on 32 GB stick -> capacity switches to 32.00 GB, danger band shows, button changes
    dlg_small.reclaim_check.setChecked(True)
    t.eq(dlg_small.cap.text(), disks.gb(v_small.disk.size), "Reclaim checked updates Capacity to full disk size")
    t.ok(dlg_small.band.isVisibleTo(dlg_small) or not dlg_small.band.isHidden(), "Danger band shown when reclaim checked")
    t.eq(dlg_small.ok.text(), "&Erase and Format", "OK button text becomes '&Erase and Format'")
    t.eq(dlg_small.ok.objectName(), "dangerok", "OK button styled dangerok")
    t.ok(dlg_small.cancel.isDefault() and not dlg_small.ok.isDefault(), "Cancel becomes default when reclaim checked")
    vals_on = dlg_small.values()
    t.eq(vals_on["reclaim_whole"], True, "values()['reclaim_whole'] is True")
    t.eq(vals_on["disk"], "/dev/sdz", "values()['disk'] identifies whole disk")
    t.eq(vals_on["disk_id"], "sdz", "values()['disk_id'] identifies whole disk id")

    # Uncheck restores partition view
    dlg_small.reclaim_check.setChecked(False)
    t.eq(dlg_small.cap.text(), disks.gb(v_small.size), "Unchecking reclaim restores partition Capacity")
    t.ok(dlg_small.band.isHidden(), "Unchecking reclaim hides danger band")
    t.eq(dlg_small.ok.text(), "OK", "Unchecking restores OK button text")
    t.eq(dlg_small.ok.objectName(), "", "Unchecking clears dangerok style")
    t.ok(dlg_small.ok.isDefault() and not dlg_small.cancel.isDefault(), "Unchecking restores OK default")
    t.eq(dlg_small.values()["reclaim_whole"], False, "values()['reclaim_whole'] is False")
    dlg_small.close()

    # >32 GiB volume defaults to exFAT (sde1 is 40 GiB on 64 GiB USB stick)
    v_big = lay.find("sde1")
    dlg_big = dialogs.FormatDialog(look1, v_big)
    t.ok(dlg_big.reclaim_check is not None, "40 GiB on 64 GiB USB shows reclaim checkbox")
    dlg_big.label.setText("STUFF")
    dlg_big.fs.setCurrentIndex(dlg_big.fs.findData("ntfs"))
    dlg_big.quick.setChecked(False)
    dlg_big.defaults_btn.click()
    t.eq(dlg_big.fs.currentData(), "exfat", "Restore defaults >32 GiB sets exFAT")
    t.eq(dlg_big.label.text(), "", "Restore defaults clears label on >32 GiB")
    t.eq(dlg_big.quick.isChecked(), True, "Restore defaults checks quick format on >32 GiB")
    dlg_big.close()

    # Multi-partition removable USB shows reclaim; full-capacity single-partition & internal disks do NOT
    dlg_multi = dialogs.FormatDialog(look1, lay.find("sdy1"))
    t.ok(dlg_multi.reclaim_check is not None, "Multi-partition removable USB shows reclaim checkbox")
    dlg_multi.close()

    dlg_full = dialogs.FormatDialog(look1, lay.find("sdx1"))
    t.ok(dlg_full.reclaim_check is None, "Full-capacity single-partition removable USB hides reclaim checkbox")
    dlg_full.close()

    dlg_int = dialogs.FormatDialog(look1, lay.find("sda2"))
    t.ok(dlg_int.reclaim_check is None, "Internal disk volume hides reclaim checkbox")
    dlg_int.close()

    # Whole-disk FormatDialog also shows Capacity and Restore device defaults
    dlg_whole = dialogs.FormatDialog(look1, lay.find("sde"))
    t.ok(dlg_whole.cap.text() == disks.gb(lay.find("sde").size), "Whole-disk FormatDialog shows Capacity")
    dlg_whole.fs.setCurrentIndex(dlg_whole.fs.findData("ntfs"))
    dlg_whole.defaults_btn.click()
    t.eq(dlg_whole.fs.currentData(), "exfat", "Whole-disk 64 GiB defaults to exFAT")
    t.eq(dlg_whole.label.text(), "", "Whole-disk defaults clears label")
    dlg_whole.close()

    print("== M-82: FormatDialog multi-scale clipcheck", flush=True)

    def make_fmt(kind, check_reclaim=False):
        def _factory(s):
            lk = looks.Look(s)
            qa.setStyleSheet(lk.qss())
            d = dialogs.FormatDialog(lk, lay.find(kind))
            if check_reclaim and d.reclaim_check is not None:
                d.reclaim_check.setChecked(True)
            return d
        return _factory

    clipcheck.check_no_clipping(t, make_fmt("sda2"), scales=(1.0, 1.5, 2.0), label="FormatDialog(partition)")
    clipcheck.check_no_clipping(t, make_fmt("sde"), scales=(1.0, 1.5, 2.0), label="FormatDialog(whole)")
    clipcheck.check_no_clipping(t, make_fmt("sdz1", False), scales=(1.0, 1.5, 2.0), label="FormatDialog(reclaim-off)")
    clipcheck.check_no_clipping(t, make_fmt("sdz1", True), scales=(1.0, 1.5, 2.0), label="FormatDialog(reclaim-on)")

    print("== M-82: caller wiring (make_plan + execute + DiskManagement._dialog_accepted)", flush=True)
    p = actions.make_plan(lay, "format", "sdz1", {"reclaim_whole": True, "fs": "exfat", "label": "RECLAIM", "quick": True}, client=CLIENT)
    t.eq((p.action, p.target), ("wipe", "sdz"), "make_plan(format, sdz1, reclaim_whole=True) plans wipe on sdz")
    ok, msg = actions.execute(p, CLIENT)
    t.ok(ok, "reclaim_whole wipe plan executed on stand-in: %s" % msg)
    lay2 = disks.Layout(read_smart=False, read_ntfs=False)
    dz = lay2.find("sdz")
    t.eq([(v.fstype, v.label) for v in dz.volumes], [("exfat", "RECLAIM")], "sdz now has one full exfat volume")
    t.ok(dz.volumes[0].size > 31 * GiB, "sdz volume reclaimed full 32 GiB capacity")

    # Test DiskManagement._dialog_accepted routing directly
    _qa2, win = dmapp.build(1.0)
    win.load_now()
    seen = {}
    orig_change = win.change

    def spy_change(action, ident, params=None):
        seen["call"] = (action, ident, params)
        return orig_change(action, ident, params)

    win.change = spy_change
    d_fake = dialogs.FormatDialog(looks.Look(1.0), win.lay.find("sde1"))
    d_fake.reclaim_check.setChecked(True)
    d_fake.fs.setCurrentIndex(d_fake.fs.findData("exfat"))
    d_fake.label.setText("WHOLEUSB")
    win._dialog_accepted(win.lay.find("sde1"), "format", d_fake)
    t.eq(seen.get("call", (None,))[:2], ("wipe", "sde"), "DiskManagement._dialog_accepted routes reclaim_whole to ('wipe', 'sde')")
    d_fake.close()

    # M-137: btrfs multi-subvolume VolumeProperties & volume_tip formatting
    import props as dmprops  # noqa: E402
    fixture.edit(F, lambda bd: [
        c.update(fstype="btrfs", mountpoints=["/var/log", "/home", "/var/lib/nfua-restore/snapshots", "/"])
        for d in bd for c in d.get("children", []) if c.get("kname") == "nvme0n1p2"
    ])
    lay_btrfs = disks.Layout(read_smart=False, read_ntfs=False)
    v_btrfs = lay_btrfs.find("nvme0n1p2")
    t.ok(win.volume_tip(v_btrfs).startswith(
        "/dev/nvme0n1p2  mounted at /, /home, /var/log, /var/lib/nfua-restore/snapshots\n"
    ), "volume_tip lists primary '/' first")
    vp_btrfs = dmprops.VolumeProperties(looks.Look(1.0), lay_btrfs, v_btrfs)
    det = {vp_btrfs.details_table.topLevelItem(i).text(0): vp_btrfs.details_table.topLevelItem(i).text(1)
           for i in range(vp_btrfs.details_table.topLevelItemCount())}
    t.eq(det["Mount points"], "/, /home, /var/log, /var/lib/nfua-restore/snapshots",
         "Details Mount points uses comma-separated single line with '/' first")
    gen_texts = [lbl.text() for lbl in vp_btrfs.findChildren(QLabel)]
    t.ok("/" in gen_texts and "/var/log" not in gen_texts,
         "General Location shows '/' rather than '/var/log'")
    vp_btrfs.close()

    win.close()
finally:
    BUS.stop()
    if not os.environ.get("W") and os.path.basename(W).startswith("nfua-dm-clip-"):
        shutil.rmtree(W, ignore_errors=True)

testing.qt_exit(t, threads=[w for w in dmapp.WORKERS if w.is_alive()])
