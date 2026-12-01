#!/usr/bin/env python3
"""Stage 7b tests (M-19 startup fstab auto-mount + M-101 UUID-keyed letters & 1-click swap).

Runs completely offscreen on a private test D-Bus + fake sysroot + stand-in lsblk/explorer.
Never modifies real /etc/fstab, real /var/backups/nfua-diskmgmt, or real user settings.
"""

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests"), os.path.join(HERE, "service")]
import wire  # noqa: E402,F401

from nfua_common import testing  # noqa: E402
from nfua_common.testing import offscreen  # noqa: E402

offscreen.setup(app="nfua-diskmgmt")

W = os.environ.get("W") or tempfile.mkdtemp(prefix="nfua-dm-s7b-")
REGION = os.path.join(W, "region.json")
with open(REGION, "w") as f:
    json.dump({"numbers": "en_US", "dates": "en_US"}, f)
os.environ["NFUA_SHELL_REGION"] = ""
os.environ["NFUA_SHELL_REGION_FILE"] = REGION
os.environ["NFUA_COMMON_LEAVE"] = "return"
os.environ["NFUA_DISKMGMT_CONFIRM"] = "0"


def real_state():
    out = {}
    for p in ("/etc/fstab", "/var/backups/nfua-diskmgmt", "/mnt/nfua-disks"):
        try:
            with open(p, "rb") as f:
                out[p] = hashlib.sha256(f.read()).hexdigest()
        except IsADirectoryError:
            out[p] = sorted(os.listdir(p))
        except OSError:
            out[p] = None
    return out


REAL_BEFORE = real_state()

import fixture  # noqa: E402
from PyQt6.QtWidgets import QApplication, QCheckBox, QLabel  # noqa: E402
from nfua_common.testing import clipcheck  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

import actions    # noqa: E402
import app as dmapp  # noqa: E402
import automount  # noqa: E402
import dialogs    # noqa: E402
import disks      # noqa: E402
import dmservice  # noqa: E402
import look as looks  # noqa: E402
import ntfs       # noqa: E402
import props      # noqa: E402
import udisks     # noqa: E402

t = Checks("stage7b")
F = fixture.setup(os.path.join(W, "extra"), "extra")
BUS = fixture.Bus(F, helper=True)
SYSROOT = os.path.join(F, "sysroot")
FAKE_FSTAB = os.path.join(SYSROOT, "etc", "fstab")
FAKE_BK = os.path.join(SYSROOT, "var", "backups", "nfua-diskmgmt")
os.makedirs(os.path.dirname(FAKE_FSTAB), exist_ok=True)
with open(FAKE_FSTAB, "w") as f:
    f.write("UUID=30000000-0000-4000-8000-000000000001  /  ext4  defaults,noatime  0  1\n"
            "UUID=F000-0003  /boot/efi  vfat  defaults  0  2\n"
            "/swapfile  none  swap  sw  0  0\n"
            "UUID=uuid-fstab  /mnt/data  ext4  defaults  0  2\n")
os.environ["NFUA_DISKMGMT_SERVER"] = os.path.join(W, "dm-s7b.sock")


def run_unit_tests():
    print("== M-19: dmservice validation, atomic backup, write_atomic, verify/rollback", flush=True)
    # 1) Strict UUID & mountpoint validation
    for bad_u in ("", "abc def", "abc\ndef", "abc\rdef", "abc#comment", "../etc", "abc;rm", "---", "-abc", "a/b"):
        t.raises(dmservice.Invalid, lambda u=bad_u: dmservice.validate_uuid(u), "reject bad uuid %r" % bad_u)
    t.eq(dmservice.validate_uuid("A000000000000001"), "A000000000000001", "valid NTFS UUID accepted")
    t.eq(dmservice.validate_uuid("30000000-0000-4000-8000-000000000001"), "30000000-0000-4000-8000-000000000001",
         "valid ext4 UUID accepted")

    for bad_mp in ("", "/mnt/other/x", "/mnt/nfua-disks", "/mnt/nfua-disks/", "/mnt/nfua-disks/../etc",
                   "/mnt/nfua-disks/a/b", "/mnt/nfua-disks/a b", "/mnt/nfua-disks/a\nb", "/mnt/nfua-disks/#bad",
                   "/"):
        t.raises(dmservice.Invalid, lambda m=bad_mp: dmservice.validate_mountpoint(m, root=SYSROOT,
                 automount_dir=os.path.join(SYSROOT, "mnt", "nfua-disks")), "reject bad mountpoint %r" % bad_mp)

    # Symlink rejection along mountpoint and fstab
    sym_root = os.path.join(W, "symroot")
    os.makedirs(os.path.join(sym_root, "etc"), exist_ok=True)
    os.makedirs(os.path.join(sym_root, "mnt"), exist_ok=True)
    evil = os.path.join(W, "evil")
    os.makedirs(evil, exist_ok=True)
    os.symlink(evil, os.path.join(sym_root, "mnt", "nfua-disks"))
    t.raises(dmservice.Invalid,
             lambda: dmservice.validate_mountpoint("/mnt/nfua-disks/test", root=sym_root,
                                                   automount_dir=os.path.join(sym_root, "mnt", "nfua-disks")),
             "symlink at /mnt/nfua-disks rejected")
    sym_fstab = os.path.join(sym_root, "etc", "fstab")
    os.symlink(os.path.join(evil, "target"), sym_fstab)
    t.raises(dmservice.Invalid, lambda: dmservice.write_atomic(sym_fstab, "x\n"), "write_atomic refuses symlink target")

    # 2) Pre-replace verification failure: fstab untouched, NO backup, NO orphan mount dir
    rb_root = os.path.join(W, "rbroot")
    os.makedirs(os.path.join(rb_root, "etc"), exist_ok=True)
    rb_fstab = os.path.join(rb_root, "etc", "fstab")
    orig_txt = "UUID=30000000-0000-4000-8000-000000000001  /  ext4  defaults  0  1\n"
    with open(rb_fstab, "w") as f:
        f.write(orig_txt)

    def fail_verify(_p, _mp):
        raise dmservice.Failed("simulated findmnt failure")

    dm_rb = dmservice.DiskMgmt(dmservice.Paths.under(rb_root, None), verify_fstab=fail_verify)
    st_rb = dm_rb.fstab_state("A000000000000001")
    t.raises(dmservice.Failed,
             lambda: dm_rb.set_fstab_automount("A000000000000001", "/mnt/nfua-disks/Torrent", True, st_rb["base"]),
             "pre-replace verification failure raises Failed")
    t.eq(open(rb_fstab).read(), orig_txt, "fstab completely untouched on pre-replace verify error")
    t.ok(not os.path.exists(os.path.join(rb_root, "var", "backups", "nfua-diskmgmt")),
         "no unnecessary backup created when pre-replace verification fails")
    t.ok(not os.path.exists(os.path.join(rb_root, "mnt", "nfua-disks", "Torrent")),
         "no orphan mount dir left when pre-replace verification fails")

    # 2b) Non-zero findmnt exit in real-root mode (root="") fails even on enabled=False (disable)
    fake_findmnt = os.path.join(W, "fake-findmnt")
    with open(fake_findmnt, "w") as f:
        f.write("#!/bin/sh\necho '/mnt/x: [W] non-zero verify failure'\nexit 1\n")
    os.chmod(fake_findmnt, 0o755)
    dis_root = os.path.join(W, "disroot")
    os.makedirs(os.path.join(dis_root, "etc"), exist_ok=True)
    dis_fstab = os.path.join(dis_root, "etc", "fstab")
    dis_txt = ("UUID=30000000-0000-4000-8000-000000000001  /  ext4  defaults  0  1\n"
               "UUID=A000000000000001  /mnt/nfua-disks/Torrent  auto  nofail,nosuid,nodev,x-systemd.device-timeout=5s,x-gvfs-show  0  0\n")
    with open(dis_fstab, "w") as f:
        f.write(dis_txt)
    dm_dis = dmservice.DiskMgmt(
        dmservice.Paths(fstab=dis_fstab, fstab_backups=os.path.join(dis_root, "var/backups/nfua-diskmgmt"),
                        automount_dir=os.path.join(dis_root, "mnt/nfua-disks"), root=""),
        findmnt_cmd=fake_findmnt,
    )
    t.raises(dmservice.Failed,
             lambda: dm_dis.set_fstab_automount("A000000000000001", "", False, dmservice.sha256_file(dis_fstab)),
             "findmnt non-zero exit on disable fails before os.replace")
    t.eq(open(dis_fstab).read(), dis_txt, "fstab untouched when disable verification fails")

    # 2c) Non-empty existing unmounted dir refused; mountinfo active critical mount refused
    ne_dir = os.path.join(SYSROOT, "mnt", "nfua-disks", "NonEmpty")
    os.makedirs(ne_dir, exist_ok=True)
    with open(os.path.join(ne_dir, "keep.txt"), "w") as f:
        f.write("data\n")
    dm_ne = dmservice.DiskMgmt(dmservice.Paths.under(SYSROOT, None))
    t.raises(dmservice.Invalid,
             lambda: dm_ne.set_fstab_automount("A000000000000001", "/mnt/nfua-disks/NonEmpty", True,
                                               dmservice.sha256_file(FAKE_FSTAB)),
             "non-empty existing unmounted mountpoint refused")
    shutil.rmtree(ne_dir)

    # 3) Real helper over private D-Bus (fake root + polkit + Claude gate)
    print("== M-19: D-Bus helper SetFstabAutomount + polkit + Claude gate", flush=True)
    lay = disks.Layout(read_smart=False, read_ntfs=False)
    v_tor = lay.find("sda2")
    st0 = automount.status(v_tor)
    t.ok(st0["eligible"] and not st0["enabled"] and st0["mountpoint"] == "/mnt/nfua-disks/Torrent",
         "Torrent eligible & proposed mountpoint /mnt/nfua-disks/Torrent", st0)

    # Polkit dismiss & deny
    with open(os.path.join(F, "helper-polkit.json"), "w") as f:
        json.dump({"dismiss": [dmservice.ACTION_FSTAB]}, f)
    ok, msg = automount.set_automount(v_tor, True)
    t.ok(not ok and msg == udisks.ERRORS["NotAuthorizedDismissed"], "polkit dismiss refused (%s)" % msg)
    with open(os.path.join(F, "helper-polkit.json"), "w") as f:
        json.dump({"deny": [dmservice.ACTION_FSTAB]}, f)
    ok, msg = automount.set_automount(v_tor, True)
    t.ok(not ok and msg == udisks.ERRORS["NotAuthorized"], "polkit deny refused (%s)" % msg)
    with open(os.path.join(F, "helper-polkit.json"), "w") as f:
        json.dump({}, f)

    # Enable via helper
    ok, msg = automount.set_automount(v_tor, True)
    t.ok(ok and "/mnt/nfua-disks/Torrent" in msg, "SetFstabAutomount enable succeeded: %s" % msg)
    txt = open(FAKE_FSTAB).read()
    expected_line = "UUID=A000000000000001  /mnt/nfua-disks/Torrent  auto  nofail,nosuid,nodev,x-systemd.device-timeout=5s,x-gvfs-show  0  0"
    t.ok(expected_line in txt, "exact UUID fstab line written", txt)
    dm_idem = dmservice.DiskMgmt(dmservice.Paths.under(SYSROOT, None))
    idem_res = dm_idem.set_fstab_automount("A000000000000001", "/mnt/nfua-disks/Torrent", True,
                                           dmservice.sha256_file(FAKE_FSTAB))
    t.eq(idem_res["changed"], False, "re-enabling identical automount is idempotent")
    t.ok(os.path.isdir(os.path.join(SYSROOT, "mnt", "nfua-disks", "Torrent")), "mountpoint dir created")
    bks = os.listdir(FAKE_BK)
    t.ok(len(bks) >= 1, "timestamped backup created in fake /var/backups/nfua-diskmgmt")
    t.eq(stat.S_IMODE(os.stat(FAKE_BK).st_mode), 0o700, "backup dir permissions 0700")
    t.eq(stat.S_IMODE(os.stat(os.path.join(FAKE_BK, bks[0])).st_mode), 0o600, "backup file permissions 0600")

    # Critical system mounts / custom fstab refused
    t.ok(automount.eligible_why(lay.find("nvme0n1p2")), "root / refused")
    t.ok(automount.eligible_why(lay.find("nvme0n1p1")), "EFI refused")
    t.ok(automount.eligible_why(lay.find("sdf6")), "swap refused")
    t.raises(ntfs.HelperError,
             lambda: ntfs.helper_call("SetFstabAutomount",
                                      ("30000000-0000-4000-8000-000000000001", "/mnt/nfua-disks/root", True,
                                       dmservice.sha256_file(FAKE_FSTAB)), "(ssbs)"),
             "helper refuses root UUID even directly over D-Bus")
    t.ok(not automount.status(lay.find("sdg2"))["eligible"], "custom /mnt/data entry not overwritten")

    # Agent session markers refused by helper itself
    code = ("import sys; sys.path[:0]=%r; import automount, disks; "
            "v=disks.Layout(read_smart=False, read_ntfs=False).find('sdb1'); "
            "print(automount.set_automount(v, True))") % ([HERE, os.path.join(HERE, "service")],)
    for var in ("CLAUDE_TEST_MARK", "ANTIGRAVITY_AGENT", "AGY_TEST"):
        r_cl = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                              env=dict(os.environ, **{var: "1"}))
        t.ok(("AutomationSession" in r_cl.stdout or "automation session" in r_cl.stdout)
             and "A000000000000002" not in open(FAKE_FSTAB).read(),
             "%s caller refused by helper" % var, r_cl.stdout + r_cl.stderr)

    # Gate without helper bus & NFUA_DISKMGMT_READONLY precedence over helper_address()
    os.environ["NFUA_DISKMGMT_READONLY"] = "1"
    try:
        t.ok("Read-only" in (automount.gate() or ""), "NFUA_DISKMGMT_READONLY blocks even with stand-in helper")
        t.ok("Read-only" in (ntfs.driver_gate() or ""), "NFUA_DISKMGMT_READONLY blocks driver_gate even with stand-in")
    finally:
        os.environ.pop("NFUA_DISKMGMT_READONLY", None)
    saved_bus = os.environ.pop("NFUA_DISKMGMT_HELPER_BUS")
    try:
        t.ok(automount.gate() is not None, "automount.gate() blocks inside harness without stand-in")
    finally:
        os.environ["NFUA_DISKMGMT_HELPER_BUS"] = saved_bus

    # Disable / undo path
    ok_off, msg_off = automount.set_automount(v_tor, False)
    t.ok(ok_off and "Removed" in msg_off, "SetFstabAutomount disable succeeded: %s" % msg_off)
    txt2 = open(FAKE_FSTAB).read()
    t.ok("A000000000000001" not in txt2 and "/mnt/data" in txt2 and "/boot/efi" in txt2,
         "managed line removed cleanly, other fstab entries untouched", txt2)
    t.ok(not os.path.exists(os.path.join(SYSROOT, "mnt", "nfua-disks", "Torrent")),
         "empty mount directory cleaned up on toggle off")

    # --plan automount dry-run
    p_am = actions.make_plan(lay, "automount", "sda2", {"enabled": True})
    t.ok(p_am.tier == "C" and "SetFstabAutomount" in p_am.dry_run()[0], "--plan automount dry run", p_am.dry_run())


def run_m101_tests():
    print("== M-101: UUID-keyed letters + legacy migration + 1-click swap + NO_LETTER '-'", flush=True)
    import letters
    cfg_p = os.environ["NFUA_DISKMGMT_EXPLORER_CONFIG"]
    orig_cfg = open(cfg_p).read()
    try:
        # 1) disks.py reads UUID-keyed explorer.json AND falls back to legacy label key
        with open(cfg_p, "w") as f:
            json.dump({"letters": {"/": "C", "A000000000000001": "Q", "Data": "R"}}, f)
        lay = disks.Layout(read_smart=False, read_ntfs=False)
        t.eq(lay.find("sda2").letter, "Q", "disks.py reads UUID-keyed letter Q:")
        t.eq(lay.find("sdb1").letter, "R", "disks.py falls back to legacy label key R:")

        # 2) UUID-configured entry (even NO_LETTER '-') takes priority over stale legacy label key
        with open(cfg_p, "w") as f:
            json.dump({"letters": {"/": "C", "Torrent": "D", "A000000000000002": "D", "A000000000000001": "-"}}, f)
        lay2 = disks.Layout(read_smart=False, read_ntfs=False)
        t.eq(lay2.find("sda2").letter, "", "UUID NO_LETTER '-' stays unassigned and ignores stale label key")
        t.eq(lay2.find("sdb1").letter, "D", "UUID-configured D: not stolen by stale label key")

        # 3) NO_LETTER '-' parity in Source.letters(), _plan_letter, and standin/explorer
        src_letters = disks.Source().letters()
        t.eq(src_letters.get("A000000000000001"), "", "Source.letters() normalizes '-' to ''")
        p_add = actions.make_plan(lay2, "letter", "sda2", {"letter": "K"})
        t.eq(p_add.question, "", "removing '-' means volume has no letter to remove (adding K asks no question)")

        # 4) Swap target validation: network shares, mapped folders (dev=None), optical drives filtered/refused
        fake_info = {
            "free": ["K"],
            "drives": [
                {"letter": "C", "key": "/", "label": "OS", "mount": "/", "dev": "/dev/nvme0n1p2", "network": False, "mounted": True, "kind": "os", "configured": True},
                {"letter": "X", "key": "//nas/Photos", "label": "Photos", "mount": "", "dev": "//nas/Photos", "network": True, "mounted": True, "kind": "net", "configured": True},
                {"letter": "M", "key": "folder:/tmp/share", "label": "Share", "mount": "/tmp/share", "dev": None, "network": False, "mounted": True, "kind": "folder", "configured": True},
                {"letter": "O", "key": "uuid-dvd", "label": "DVD", "mount": "", "dev": "/dev/sr0", "network": False, "mounted": False, "kind": "optical", "configured": True},
                {"letter": "D", "key": "A000000000000002", "label": "Data", "mount": "/run/media/user/Data", "dev": "/dev/sdb1", "network": False, "mounted": True, "kind": "fixed", "configured": True},
            ],
        }
        sw = dialogs._swappable_drives(lay2.find("sda2"), fake_info)
        t.eq([let for let, _o in sw], ["D"], "_swappable_drives filters out C:, network, dev=None, and optical")
        ok_bad, msg_bad = letters.swap_letters("/dev/sda2", "D", "", "G")
        t.ok(not ok_bad and "Invalid swap" in msg_bad, "swap_letters rejects empty target before calling CLI")
        ok_bad2, _ = letters.swap_letters("/dev/sda2", "D", "/dev/sda2", "G")
        t.ok(not ok_bad2, "swap_letters rejects self-swap")

        # _plan_letter refuses swap with network/optical/dev=None
        orig_read = letters.read
        letters.read = lambda: fake_info
        try:
            for bad_let in ("X", "M", "O"):
                t.raises(actions.Refused,
                         lambda bl=bad_let: actions.make_plan(lay2, "letter", "sda2", {"letter": bl, "swap": True}),
                         "_plan_letter refuses swap with %s:" % bad_let)
        finally:
            letters.read = orig_read
    finally:
        with open(cfg_p, "w") as f:
            f.write(orig_cfg)


def until(cond, secs=5):
    end = time.monotonic() + secs
    qa = QApplication.instance()
    while time.monotonic() < end:
        if qa is not None:
            qa.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return bool(cond())


def run_gui_and_clip_tests():
    print("== M-19 & M-101 GUI + multi-scale clipcheck", flush=True)
    qa = QApplication.instance()
    if qa is None:
        qa, _w = dmapp.build(1.0)
        _w.hide()

    qa_w, win = dmapp.build(1.0)
    win.load_now()
    lay = win.lay

    # VolumeProperties: 1-click Mount automatically at startup toggle + status display
    dlg = win.open_properties("sda2")
    chk = dlg.findChild(QCheckBox, "automount")
    st_lab = dlg.findChild(QLabel, "automount_status")
    t.ok(chk is not None and chk.isEnabled() and not chk.isChecked(), "VolumeProperties has enabled unchecked automount")
    t.ok(st_lab is not None and "/mnt/nfua-disks/Torrent" in st_lab.text() and "nofail" in st_lab.text(),
         "status shows proposed mountpoint and options: %r" % (st_lab.text() if st_lab else ""))

    # self.busy guard on toggle_automount
    win.busy["sda2"] = "automount"
    n_msgs = len(win.messages)
    t.eq(win.toggle_automount("sda2", True, dlg), False, "toggle_automount blocked while sda2 is busy")
    t.ok(len(win.messages) > n_msgs and "Already working" in win.messages[-1], "busy guard shows message")
    win.busy.pop("sda2", None)
    win.last_automount = None

    chk.click()
    t.ok(until(lambda: not win.busy and getattr(win, "last_automount", None) and
               win.last_automount["volume"] == "sda2", 8), "1-click toggle executed async")
    t.ok(win.last_automount["ok"] and chk.isChecked() and "Active:" in st_lab.text(),
         "toggle ON reflected in checkbox & status", (win.last_automount, st_lab.text()))
    t.ok("UUID=A000000000000001" in open(FAKE_FSTAB).read(), "fstab updated by GUI click")

    # Toggle OFF via GUI click
    win.last_automount = None
    chk.click()
    t.ok(until(lambda: not win.busy and getattr(win, "last_automount", None) is not None, 8),
         "toggle OFF executed async")
    t.ok(win.last_automount["ok"] and not chk.isChecked() and "Off" in st_lab.text(),
         "toggle OFF reflected in checkbox & status", st_lab.text())
    dlg.close()

    # System volume Properties: disabled checkbox
    dlg_sys = win.open_properties("nvme0n1p2")
    chk_sys = dlg_sys.findChild(QCheckBox, "automount")
    t.ok(chk_sys is not None and not chk_sys.isEnabled(), "system partition automount toggle disabled")
    dlg_sys.close()

    # ChangeLetterDialog 1-click swap option
    import letters
    info = letters.read()
    cd = dialogs.ChangeLetterDialog(looks.Look(1.0), lay.find("sda2"), info, win)
    items = [cd.letters.itemText(i) for i in range(cd.letters.count())]
    idx_swap = next((i for i, tx in enumerate(items) if tx.startswith("D:") and "swap" in tx), -1)
    t.ok(idx_swap >= 0, "ChangeLetterDialog offers 1-click swap for D: (Data)", items)
    t.ok(not any(tx.startswith("C:") for tx in items), "ChangeLetterDialog never offers C: for swap", items)
    cd.letters.setCurrentIndex(idx_swap)
    t.ok(cd.is_swap() and cd.selected_letter() == "D", "selected swap D:")
    t.ok("swaps letters" in cd.note.text().lower(), "swap note shown: %s" % cd.note.text())
    cd.close()

    # Clipcheck across scales (1.0, 1.5, 2.0) on VolumeProperties and ChangeLetterDialog
    def make_props(s):
        lk = looks.Look(s)
        qa.setStyleSheet(lk.qss())
        return props.VolumeProperties(lk, lay, lay.find("sda2"), on_automount=win.toggle_automount)

    def make_chlet(s):
        lk = looks.Look(s)
        qa.setStyleSheet(lk.qss())
        d = dialogs.ChangeLetterDialog(lk, lay.find("sda2"), info)
        d.letters.setCurrentIndex(idx_swap)
        return d

    clipcheck.check_no_clipping(t, make_props, scales=(1.0, 1.5, 2.0), label="VolumeProperties(M-19)")
    clipcheck.check_no_clipping(t, make_chlet, scales=(1.0, 1.5, 2.0), label="ChangeLetterDialog(M-101)")
    win.close()


try:
    t.section(run_unit_tests)
    t.section(run_m101_tests)
    t.section(run_gui_and_clip_tests)
    t.eq(fixture.log(F, "traps.log"), [], "no disk tool trap reached")
finally:
    BUS.stop()
    if not os.environ.get("W") and os.path.basename(W).startswith("nfua-dm-s7b-"):
        shutil.rmtree(W, ignore_errors=True)

t.eq(real_state(), REAL_BEFORE, "real /etc/fstab, /var/backups/nfua-diskmgmt, /mnt/nfua-disks untouched")
testing.qt_exit(t, threads=[w for w in dmapp.WORKERS if w.is_alive()])
