"""Stage 7a verification suite (M-04, M-19, M-44, M-45, M-100, M-101, M-104, M-105).
Offscreen, throwaway HOME in ~/.cache, mocked external helpers (no real mounts/sudo/pkexec).
    env CLAUDECODE=1 prlimit --core=1:1 python3 tests/stage7a_test.py"""
import errno
import json
import os
import pwd
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import traceback
import zipfile

SB = tempfile.mkdtemp(prefix="nfx-stage7a-", dir=os.path.expanduser("~/.cache"))
H = os.path.join(SB, "home")
for d in (".local/share/Trash/files", ".local/share/Trash/info", ".config", ".cache"):
    os.makedirs(os.path.join(H, d))

LIB = os.environ.get("NFUA_COMMON") or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "Claude", "nfua-common")
sys.path.insert(0, LIB)
from nfua_common import testing  # noqa: E402
from nfua_common.testing import offscreen  # noqa: E402

offscreen.setup(app="nfua-explorer", sandbox=False)
for k in ("DISPLAY", "QT_SCREEN_SCALE_FACTORS", "QT_SCALE_FACTOR", "SESSION_MANAGER"):
    os.environ.pop(k, None)
os.environ.update(
    HOME=H,
    XDG_DATA_HOME=os.path.join(H, ".local/share"),
    XDG_CONFIG_HOME=os.path.join(H, ".config"),
    XDG_CACHE_HOME=os.path.join(H, ".cache"),
    QT_QPA_PLATFORM="offscreen",
    NFUA_EXPLORER_CONFIG=os.path.join(SB, "cfg.json"),
    NFUA_EXPLORER_SERVER="nfx-stage7a",
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

T = os.path.realpath(os.path.join(H, "files"))
os.makedirs(os.path.join(T, "media/sub"))
os.makedirs(os.path.join(T, "empty_sub"))
with open(os.path.join(T, "notes.txt"), "w") as f:
    f.write("hello world\nsecond line\n")
with zipfile.ZipFile(os.path.join(T, "sample.zip"), "w") as z:
    z.writestr("inside.txt", "abc")
for rel in ("media/ep10.mkv", "media/ep2.mp4", "media/sub/ep1.flac", "media/.hidden.mp4"):
    with open(os.path.join(T, rel), "wb") as f:
        f.write(b"\0" * 16)

import core  # noqa: E402
import devices as DV  # noqa: E402
import extras as XT  # noqa: E402
import netmap as NM  # noqa: E402
import options as OPT  # noqa: E402
import panels as PN  # noqa: E402
import widgets as W  # noqa: E402
import explorer as X  # noqa: E402

from PyQt6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PyQt6.QtGui import QColor, QImage, QKeyEvent, QDropEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

json.dump({"pins": [T], "view": "details", "confirm_trash": False}, open(os.path.join(SB, "cfg.json"), "w"))
app = QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(W.style_sheet())
core.init_async()
cfg = core.load_config()
X.__dict__["CFG"] = cfg
W.THUMB_DIR = os.path.join(SB, "thumbs")

# Create a real valid 128x96 PNG photo with text tag (EXIF-like metadata test)
PHOTO = os.path.join(T, "photo.png")
im = QImage(128, 96, QImage.Format.Format_ARGB32)
im.fill(QColor(40, 120, 210))
im.setText("Comment", "secret-exif-note")
im.save(PHOTO, "PNG")

errs = []
sys.excepthook = lambda t, v, tb: (errs.append("".join(traceback.format_exception(t, v, tb))), sys.stderr.write(errs[-1]))
ok, count = True, 0


def check(name, cond, detail=""):
    global ok, count
    ok &= bool(cond)
    count += 1
    if not cond or os.environ.get("V"):
        print(("PASS " if cond else "FAIL ") + name + ((" :: " + repr(detail)) if (not cond or os.environ.get("V")) and detail != "" else ""), flush=True)


def pump(secs=0.25):
    end = time.time() + secs
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


# ---- M-04 & M-101: Mock lsblk probe for empty optical drive + UUID migration + 1-click swap
orig_subproc_run = core.subprocess.run
FAKE_LSBLK = {
    "blockdevices": [
        {"name": "nvme0n1p1", "path": "/dev/nvme0n1p1", "label": "RootFS", "fstype": "ext4",
         "size": 100 << 30, "mountpoint": "/", "rm": False, "parttype": None, "type": "part",
         "uuid": "uuid-root-1", "tran": "nvme"},
        {"name": "sda1", "path": "/dev/sda1", "label": "Games", "fstype": "ext4",
         "size": 500 << 30, "mountpoint": T, "rm": False, "parttype": None, "type": "part",
         "uuid": "uuid-games-2", "tran": "sata"},
        {"name": "sdb1", "path": "/dev/sdb1", "label": "Backup", "fstype": "ext4",
         "size": 500 << 30, "mountpoint": os.path.join(T, "media"), "rm": False, "parttype": None, "type": "part",
         "uuid": "uuid-backup-3", "tran": "sata"},
        {"name": "sr0", "path": "/dev/sr0", "label": None, "fstype": None,
         "size": 0, "mountpoint": None, "rm": True, "parttype": None, "type": "rom",
         "uuid": None, "tran": "sata"},
    ]
}
EJECT_CALLS = []


class _Res:
    def __init__(self, rc=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def fake_core_run(cmd, *a, **kw):
    if cmd and cmd[0] == "lsblk":
        return _Res(0, json.dumps(FAKE_LSBLK))
    if cmd and cmd[0] == "eject":
        EJECT_CALLS.append(cmd)
        return _Res(0, "")
    return orig_subproc_run(cmd, *a, **kw)


core.subprocess.run = fake_core_run
os.environ.pop("NFUA_EXPLORER_FAKE_DRIVES", None)

# Seed legacy label-keyed letter before probing
cfg["letters"] = {"/": "C", "Games": "G", "Backup": "B"}
local, _net = core.list_drives(cfg, unlettered=True)
by_dev = {d.get("dev"): d for d in local}

check("M-04: empty /dev/sr0 optical drive appears in This PC",
      "/dev/sr0" in by_dev and by_dev["/dev/sr0"]["kind"] == "optical" and by_dev["/dev/sr0"].get("optical_empty") is True,
      by_dev.get("/dev/sr0"))
check("M-04: eject_optical works on empty drive",
      core.unmount_drive(by_dev["/dev/sr0"]) is None and EJECT_CALLS == [["eject", "/dev/sr0"]], EJECT_CALLS)
cfg["hide_empty_drives"] = True
local_hid, _ = core.list_drives(cfg, unlettered=True)
check("M-04: hide_empty_drives hides empty optical drive",
      all(d.get("dev") != "/dev/sr0" for d in local_hid))
cfg["hide_empty_drives"] = False

od = OPT.OptionsDialog(cfg, "view")
check("M-04: OptionsDialog carries Hide empty drives",
      "hide_empty_drives" in od.boxes and OPT.current(cfg, "hide_empty_drives") is False)

check("M-101: physical partitions use UUID key and auto-migrate legacy label key",
      by_dev["/dev/sda1"]["key"] == "uuid-games-2"
      and by_dev["/dev/sda1"]["letter"] == "G"
      and "Games" not in cfg["letters"]
      and cfg["letters"].get("uuid-games-2") == "G",
      cfg["letters"])

_refused, err_taken = core.set_drive_letter(cfg, "uuid-games-2", "B", swap=False)
check("M-101: set_drive_letter without swap refuses taken letter", _refused is None and "B:" in err_taken, err_taken)
swapped, err_swap = core.set_drive_letter(cfg, "uuid-games-2", "B", swap=True)
check("M-101: 1-click swap exchanges letters cleanly",
      err_swap is None and swapped["letter"] == "B" and cfg["letters"]["uuid-backup-3"] == "G",
      (swapped, err_swap, cfg["letters"]))
_ref_c, err_c = core.set_drive_letter(cfg, "uuid-games-2", "C", swap=True)
check("M-101: 1-click swap refuses stealing C:", _ref_c is None and "system" in err_c.lower(), err_c)

core.subprocess.run = orig_subproc_run

# ---- M-19: SMB Mount Keeper, credentials 0600, kernel CIFS x-systemd.automount
cred_path = NM.write_creds("//nas/Media", "alice", "s3cr3t-pass", "WORKGROUP")
st_dir = stat.S_IMODE(os.stat(os.path.dirname(cred_path)).st_mode)
st_file = stat.S_IMODE(os.stat(cred_path).st_mode)
cred_body = open(cred_path).read()
check("M-19: SMB creds dir 0700 and file 0600 with credentials",
      st_dir == 0o700 and st_file == 0o600 and "username=alice" in cred_body and "domain=WORKGROUP" in cred_body,
      (oct(st_dir), oct(st_file), cred_body))

# Beta 1: kernel CIFS /etc/fstab automount path is disabled
fake_fstab = os.path.join(SB, "fstab")
priv_calls = []


def mock_priv(cmd):
    priv_calls.append(cmd)
    if cmd[2] == "--fstab-apply":
        key, srv, sh, rest_j, mp, uid_s, gid_s, cf, fpath = cmd[3:]
        line = NM._build_validated_fstab_line(srv, sh, json.loads(rest_j), mp, int(uid_s), int(gid_s), cf or None, key=key)
    else:
        key, mp, fpath = cmd[3:]
        line = None
    cur = open(fpath).read() if os.path.exists(fpath) else ""
    open(fpath, "w").write(NM._fstab_apply_text(cur, key, line, mount_point=mp))
    return _Res(0, "")


res_dis = NM.install_cifs_automount("\\\\nas\\Media", {"user": "alice", "password": "pw"},
                                    fstab_path=fake_fstab, run_priv=mock_priv)
check("Beta 1: install_cifs_automount immediately returns (False, 'Disabled for Beta 1') without invoking helper",
      res_dis == (False, "Disabled for Beta 1") and not priv_calls and not os.path.exists(fake_fstab),
      (res_dis, priv_calls))

# Removal guard: never delete credentials if removal/pkexec fails, delete only when rc == 0
open(fake_fstab, "w").write(NM._build_validated_fstab_line(
    "nas", "Media", [], NM.cifs_mount_point("\\\\nas\\Media"), os.getuid(), os.getgid(), cred_path, key="//nas/Media") + "\n")
check("M-19: has_cifs_automount detects exact fstab entry", NM.has_cifs_automount("\\\\nas\\Media", fake_fstab))
rem_fail = NM.remove_cifs_automount("\\\\nas\\Media", fstab_path=fake_fstab,
                                    run_priv=lambda _c: _Res(1, "", "denied"))
check("Beta 1: remove_cifs_automount keeps credentials when removal fails",
      bool(rem_fail) and os.path.exists(cred_path), (rem_fail, os.path.exists(cred_path)))
rem_ok = NM.remove_cifs_automount("\\\\nas\\Media", fstab_path=fake_fstab, run_priv=mock_priv)
check("M-19: remove_cifs_automount removes entry and credentials on success",
      rem_ok is None and not NM.has_cifs_automount("\\\\nas\\Media", fake_fstab) and not os.path.exists(cred_path))

# P0 #1 adversarial validation checks on _privileged_fstab_cli & write_creds
orig_geteuid = NM.os.geteuid
NM.os.geteuid = lambda: 0
rc_root_arb = NM._privileged_fstab_cli(["--fstab-apply", "//s/a", "s", "a", "[]", "/mnt/nfua-smb/s_a", "1000", "1000", "", fake_fstab])
NM.os.geteuid = orig_geteuid
check("M-19 P0: root mode rejects non-/etc/fstab path", rc_root_arb == 2)
rc_trav = NM._privileged_fstab_cli(["--fstab-apply", "//s/a", "s", "a", "[]", "/mnt/nfua-smb/../etc", "1000", "1000", "", fake_fstab])
rc_nl = NM._privileged_fstab_cli(["--fstab-apply", "//s/a", "s\nevil", "a", "[]", "/mnt/nfua-smb/s_a", "1000", "1000", "", fake_fstab])
check("M-19 P0: rejects .. traversal and newline injection", rc_trav == 2 and rc_nl == 2)
check("M-19 P1: subfolder mount points stay distinct",
      NM.cifs_mount_point("\\\\nas\\Media\\sub1") != NM.cifs_mount_point("\\\\nas\\Media\\sub2"))

# Stale endpoint + MountKeeper event-driven backoff
orig_stat = os.stat


def fake_stat(p, *a, **kw):
    if p == "/fake/stale/gvfs":
        raise OSError(errno.ENOTCONN, "Transport endpoint is not connected")
    return orig_stat(p, *a, **kw)


NM.os.stat = fake_stat
check("M-19: is_stale_endpoint detects ENOTCONN", NM.is_stale_endpoint("/fake/stale/gvfs") is True)
NM.os.stat = orig_stat

NM.add(cfg, "Z", "\\\\nas\\share", reconnect=True)
scheduled = []
reconnect_calls = [0]
orig_recon = NM.reconnect_all
mount_fails = [True]


def fake_recon(_cfg):
    reconnect_calls[0] += 1
    if mount_fails[0]:
        return {"\\\\nas\\share": "timeout"}
    return {}


NM.reconnect_all = fake_recon
online_state = [False]
keeper = NM.MountKeeper(
    cfg,
    schedule_fn=lambda ms, cb: scheduled.append((ms, cb)),
    online_fn=lambda: online_state[0],
    listen_dbus=False,
)
keeper.start()
check("M-19: MountKeeper offline step runs 0 reconnects & keeps 0 background churn",
      len(scheduled) == 1 and (scheduled[0][1](), reconnect_calls[0] == 0)[1])
online_state[0] = True
scheduled.clear()
keeper.on_network_state(70)   # CONNECTED_GLOBAL
check("M-19: NM online signal triggers reconnect", len(scheduled) == 1)
scheduled[0][1]()             # fail -> arms 5s backoff
scheduled[1][1]()             # fail -> arms 15s backoff
scheduled[2][1]()             # fail -> arms 30s backoff
mount_fails[0] = False
scheduled.clear()
keeper.on_prepare_for_sleep(False)   # wake reset -> retry succeeds -> stops completely!
scheduled[0][1]()
check("M-19: logind PrepareForSleep(false) resets backoff and stops idle timer once mounted",
      reconnect_calls[0] >= 4 and len(scheduled) == 1)
keeper.stop()
NM.reconnect_all = orig_recon
NM.remove(cfg, "//nas/share")

# ---- M-100: Modern Arrange menu redesign
dlg_m = PN.MenuOrderDialog("Item menu", ["Open", "---", "Cut", "Copy", "Properties"],
                           ["Open", "---", "Cut", "Copy", "Properties"], None, hidden=["Copy"])
check("M-100: MenuOrderDialog has search, preview, target buttons, minimal preset",
      hasattr(dlg_m, "search") and hasattr(dlg_m, "preview_lay") and len(dlg_m._target_btns) == 3
      and "+ Add divider" in dlg_m.buttons and "Minimal" in dlg_m.buttons)
dlg_m._add_sep()
dlg_m.search.setText("Cut")
cut_it = next(it for it in dlg_m._items() if it.data(Qt.ItemDataRole.UserRole) == "Cut")
open_it = next(it for it in dlg_m._items() if it.data(Qt.ItemDataRole.UserRole) == "Open")
check("M-100: search filter hides non-matching items cleanly",
      not cut_it.isHidden() and open_it.isHidden())

mdlg = PN.MapDriveDialog(["Z", "Y"], [], None)
mdlg.folder.setCurrentText("/tmp")
check("M-101: MapDriveDialog hides kernel automount for local path",
      mdlg.automount.isHidden() and hasattr(mdlg, "lan_btn"))
mdlg.folder.setCurrentText("\\\\nas\\Media")
mdlg.automount.setChecked(True)
check("Beta 1: MapDriveDialog keeps kernel automount permanently hidden and False for SMB",
      mdlg.automount.isHidden() and mdlg.values()["automount"] is False)
mdlg.close()

cldlg = PN.ChangeLetterDialog({"key": "k1", "name": "Data (D:)", "letter": "D"},
                              [{"key": "k1", "name": "Data (D:)", "letter": "D"},
                               {"key": "k2", "name": "Backup (E:)", "letter": "E"}])
idx_e = next(i for i in range(cldlg.combo.count()) if cldlg.combo.itemData(i)[0] == "E")
cldlg.combo.setCurrentIndex(idx_e)
check("M-101: ChangeLetterDialog selects 1-click swap when target letter in use",
      cldlg.selection()["letter"] == "E" and cldlg.selection()["swap"] is True)
cldlg.close()
dlg_m.search.clear()
dlg_m.buttons["Minimal"].click()
check("M-100: Minimal preset updates hidden/preview cleanly", "Copy" not in dlg_m.hidden())

# ---- M-104: Smart Play with mpv / media playlist
check("M-104: folder_has_media True on media folder, False on non-media folder",
      XT.folder_has_media(os.path.join(T, "media")) is True
      and XT.folder_has_media(os.path.join(T, "empty_sub")) is False)
pl_files = XT.collect_media_playlist([os.path.join(T, "media")])
basenames = [os.path.basename(p) for p in pl_files]
check("M-104: collect_media_playlist naturally sorts media & skips hidden dotfiles",
      basenames == ["ep2.mp4", "ep10.mkv", "ep1.flac"], basenames)

# ---- M-44: Recycle Bin Properties + cap eviction
tdir = os.path.join(H, ".local/share/Trash")
for idx, (nm, mtime) in enumerate([("old.bin", 1000), ("mid.bin", 2000), ("new.bin", 3000)]):
    fp = os.path.join(tdir, "files", nm)
    ip = os.path.join(tdir, "info", nm + ".trashinfo")
    open(fp, "wb").write(b"X" * (700 * 1024))
    open(ip, "w").write("[Trash Info]\nPath=/tmp/%s\nDeletionDate=2026-01-0%dT00:00:00\n" % (nm, idx + 1))
    os.utime(fp, (mtime, mtime))

rb = PN.RecycleBinPropertiesDialog(cfg)
rb.max_mb.setValue(1)    # 1 MB cap -> 3x 700KB = 2.1 MB -> evicts 2 oldest, keeps 1 newest (700KB)
rb.imm_radio.setChecked(False)
rb.apply_changes()
kept = sorted(os.listdir(os.path.join(tdir, "files")))
check("M-44: RecycleBinPropertiesDialog enforces max_mb cap by evicting oldest items",
      kept == ["new.bin"] and cfg["trash_limits"]["home"]["max_mb"] == 1, (kept, cfg.get("trash_limits")))

rb.imm_radio.setChecked(True)
rb.apply_changes()
to_tr, to_imm = XT.partition_trash_targets(cfg, [os.path.join(T, "notes.txt")])
check("M-44: immediate-delete toggle routes local deletions past Recycle Bin",
      to_tr == [] and len(to_imm) == 1)
cfg["trash_limits"] = {}

# ---- M-105: All 6 Explorer QoL upgrades
w = X.open_window(cfg, ("dir", T))
w.resize(1100, 650)
pump(0.6)

# #1 Paste clipboard text + image
QApplication.clipboard().setText("clipboard note body")
w.paste()
pump(0.2)
pasted_txt = [n for n in os.listdir(T) if n.startswith("Clipboard_") and n.endswith(".txt")]
check("M-105 #1: Ctrl+V pastes clipboard text as Clipboard_*.txt",
      len(pasted_txt) == 1 and open(os.path.join(T, pasted_txt[0])).read() == "clipboard note body", pasted_txt)

clip_img = QImage(32, 32, QImage.Format.Format_ARGB32)
clip_img.fill(QColor(255, 0, 0))
QApplication.clipboard().setImage(clip_img)
w.paste()
pump(0.2)
pasted_png = [n for n in os.listdir(T) if n.startswith("Clipboard_") and n.endswith(".png")]
check("M-105 #1: Ctrl+V pastes clipboard image as Clipboard_*.png", len(pasted_png) == 1, pasted_png)

# #2 Ctrl+I instant local filter bar
w.open_local_filter()
w.pane.filter_edit.setText("photo")
pump(0.05)
check("M-105 #2: Ctrl+I local filter hides non-matching entries immediately",
      [e.name for e in w.model.rows] == ["photo.png"], [e.name for e in w.model.rows])
w.pane.close_local_filter()
pump(0.05)
check("M-105 #2: closing filter bar restores full folder listing", len(w.model.rows) >= 5)

# #3 Quick Look preview popup (text, zip, image navigation, PDF)
from PyQt6.QtWidgets import QPlainTextEdit
with open(os.path.join(T, "doc.pdf"), "wb") as pf:
    pf.write(b"%PDF-1.4\n")
pdf_cmds = []
_orig_w_popen = W.subprocess.Popen
_orig_pdf_bin = W.PDFTOPPM
W.PDFTOPPM = W.PDFTOPPM or "pdftoppm"
class _FakePdfProc:
    def __init__(self):
        r_fd, w_fd = os.pipe()
        os.close(w_fd)
        self.stdout = os.fdopen(r_fd, "rb")
        self.returncode = 1
    def poll(self):
        return 1
    def wait(self, timeout=None):
        return 1
    def kill(self):
        pass
def fake_pdf_popen(cmd, *a, **kw):
    if cmd and os.path.basename(cmd[0]) == "pdftoppm":
        pdf_cmds.append((list(cmd), kw.get("stdin")))
        return _FakePdfProc()
    return _orig_w_popen(cmd, *a, **kw)
W.subprocess.Popen = fake_pdf_popen
ql = PN.QuickLookDialog([os.path.join(T, "notes.txt"), PHOTO, os.path.join(T, "sample.zip"), os.path.join(T, "doc.pdf")], 0, parent=w)
text_ed = ql.body.findChild(QPlainTextEdit)
ql.step(1)
ql_img_title = ql.title_lbl.text()
ql.step(1)
pump(0.15)
ql_zip_title = ql.title_lbl.text()
ql.step(1)
pump(0.15)
W.subprocess.Popen = _orig_w_popen
W.PDFTOPPM = _orig_pdf_bin
check("M-105 #3: QuickLook populates QPlainTextEdit on notes.txt, steps image/zip, runs pdftoppm with -- & DEVNULL",
      text_ed is not None and "hello world" in text_ed.toPlainText()
      and ql_img_title == "photo.png" and ql_zip_title == "sample.zip"
      and pdf_cmds and "--" in pdf_cmds[0][0] and pdf_cmds[0][1] == subprocess.DEVNULL,
      (text_ed.toPlainText() if text_ed else None, pdf_cmds))
ql.close()

# #4 Busy Unlocker handles parser & dialog (numeric path safety, no +f on regular files, starttime check)
seen_lsof_cmds = []
def fake_lsof_num(cmd):
    seen_lsof_cmds.append(list(cmd))
    if cmd[0] == "lsof":
        return _Res(0, "")
    return _Res(0, "/media/1000/file.txt:  4242c\n")
handles = core.find_open_handles("/media/1000/file.txt", run_cmd=fake_lsof_num, mount_eject=False)
seen_mount_cmds = []
_m_res = core.find_open_handles("/media/1000/usb", run_cmd=lambda cmd: (seen_mount_cmds.append(list(cmd)), _Res(0, ""))[1], mount_eject=True)
killed = []
kres = core.terminate_handle_pids(
    [4242, 4243, 4244], force=False,
    kill_fn=lambda pid, sig: killed.append((pid, sig)),
    expected_starttimes={4242: "999", 4243: "999", 4244: "111"},
    proc_info_fn=lambda pid: {4242: ("mpv", "999"), 4243: ("nfua-desktop", "999"), 4244: ("cat", "222")}.get(pid, (None, None)),
)
seen_me_arg = []
def fake_handles_me(target, mount_eject=False):
    seen_me_arg.append(mount_eject)
    return [{"pid": 4242, "comm": "mpv", "user": "alice", "starttime": "999"}]
bud = PN.BusyUnlockerDialog(T, "Target is busy", handles_fn=fake_handles_me,
                            kill_fn=lambda pids, force=False, expected_starttimes=None: killed.extend(pids),
                            mount_eject=True)
close_disabled_initially = (not bud.close_btn.isEnabled()) and (bud._selected_pids() == [])
bud.table.selectRow(0)
bud.refresh()
check("M-105 #4: fuser omits '--', skips path /1000/, forwards mount_eject, dialog requires selection",
      len(handles) == 1 and handles[0]["pid"] == 4242
      and "+f" not in seen_lsof_cmds[0]
      and "--" not in seen_lsof_cmds[1] and "-m" not in seen_lsof_cmds[1]
      and "--" not in seen_mount_cmds[1] and "-m" in seen_mount_cmds[1]
      and seen_me_arg == [True, True]
      and [k[0] for k in killed] == [4242]
      and "Protected" in (kres[4243] or "") and "reused" in (kres[4244] or "")
      and close_disabled_initially and bud._selected_pids() == [4242],
      (handles, seen_lsof_cmds, seen_mount_cmds, seen_me_arg, killed, kres, close_disabled_initially))
bud.close()

# P1 #4: MapDriveDialog._scan_lan handles discover_hosts list[str] & list_shares list[tuple[str,str]]
lan_rows = PN.MapDriveDialog._scan_lan(
    cfg,
    discover_fn=lambda c, timeout=4: ["10.0.0.5"],
    shares_fn=lambda h: [("Media", "Movies")],
)
check("M-101 P1 #4: MapDriveDialog._scan_lan avoids TypeError & formats UNC cleanly",
      lan_rows == [("\\\\10.0.0.5\\Media", "Media (Movies)")], lan_rows)

# P1/P2: Clipboard URL priority + SVG dimension cap + symlink trash policy + CLAUDE* in_test
md_url_txt = QMimeData()
md_url_txt.setUrls([QUrl.fromLocalFile(PHOTO)])
md_url_txt.setText("should not paste as txt")
QApplication.clipboard().setMimeData(md_url_txt)
check("M-105 P2: _paste_clipboard_content ignores text when clipboard has URLs",
      w._paste_clipboard_content(T) is False)

svg_p = os.path.join(T, "tiny.svg")
open(svg_p, "w").write('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"><rect width="16" height="16" fill="red"/></svg>')
ok_svg, err_svg = XT.convert_image(svg_p, os.path.join(T, "tiny.png"), fmt="png", max_dim=32)
ok_same, _ = XT.convert_image(PHOTO, PHOTO)
check("M-105 P1 #6: SVG converts safely under bounds & same-path overwrite rejected",
      ok_svg and os.path.isfile(os.path.join(T, "tiny.png")) and not ok_same, (ok_svg, err_svg, ok_same))

sym_link = os.path.join(T, "link_to_media")
os.symlink(os.path.join(T, "media", "ep2.mp4"), sym_link)
cfg["trash_limits"] = {os.path.realpath(os.path.join(T, "media")): {"immediate": True, "max_mb": None}}
tr_sym, imm_sym = XT.partition_trash_targets(cfg, [sym_link])
check("M-44 P1 #7: symlink on home targeting immediate drive routes to home Trash (not immediate)",
      tr_sym == [sym_link] and imm_sym == [], (tr_sym, imm_sym))
cfg["trash_limits"] = {}
check("P1 #5: devices.in_test respects agent session env vars", DV.in_test() is True)
for _var in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_ACCOUNT"):
    _r_in = subprocess.run(
        [sys.executable, "-c",
         f"import os, pwd, sys; sys.path.insert(0, {ROOT!r}); import devices as DV; "
         f"pwd.getpwuid = lambda uid: type('P', (), {{'pw_dir': os.path.expanduser('~')}})(); "
         f"print(DV.in_test())"],
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": H, "NFUA_COMMON": LIB, _var: "1"},
        capture_output=True, text=True, timeout=15,
    )
    check(f"M-110: devices.in_test detects {_var}=1 even when HOME matches pw_dir",
          _r_in.returncode == 0 and _r_in.stdout.strip() == "True", (_r_in.returncode, _r_in.stdout, _r_in.stderr))

# #5 Ctrl+Shift+T reopen closed tab + TabStrip / AddressBar drops
sub_dir = os.path.join(T, "empty_sub")
w.new_tab(("dir", sub_dir), switch=True)
pump(0.3)
check("M-105 #5: opened second tab", len(w.tabs) == 2 and w.loc == ("dir", sub_dir))
w.close_tab(1)
pump(0.1)
check("M-105 #5: closed tab pushed to closed_tabs", len(w.tabs) == 1 and len(w.closed_tabs) == 1)
w.reopen_closed_tab()
pump(0.3)
check("M-105 #5: Ctrl+Shift+T reopened closed tab at empty_sub", len(w.tabs) == 2 and w.loc == ("dir", sub_dir))

dropped_calls = []
w.drop_files = lambda paths, dest, mods=None: dropped_calls.append((list(paths), dest))
md = QMimeData()
md.setUrls([QUrl.fromLocalFile(PHOTO)])
w.tabbar.dropped.emit([PHOTO], 1)
w.addr.crumbs = [("files", ("dir", T))]
w.addr._layout()
lbl_rc = next(rc for kind, idx, rc in w.addr._geo if kind == "label" and idx == 0)
ev = QDropEvent(QPointF(lbl_rc.center()), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
w.addr.dropEvent(ev)
check("M-105 #5: TabStrip and AddressBar breadcrumb drops invoke drop_files cleanly",
      dropped_calls == [([PHOTO], sub_dir), ([PHOTO], T)], dropped_calls)

# #6 Convert / Resize image + EXIF strip + context menu entries
conv_jpg = os.path.join(T, "photo_converted.jpg")
conv_png = os.path.join(T, "photo_converted.png")
conv_webp = os.path.join(T, "photo_converted.webp")
ic_dlg = PN.ImageConvertDialog(PHOTO, w)
fmt_labels = [ic_dlg.fmt.itemText(i) for i in range(ic_dlg.fmt.count())]
fmt_data = [ic_dlg.fmt.itemData(i) for i in range(ic_dlg.fmt.count())]
def_idx = ic_dlg.fmt.currentIndex()
def_dest = ic_dlg.dest.text()
def_q_en = ic_dlg.quality.isEnabled()
ic_dlg.resize_preset.setCurrentIndex(1)  # 50% (64 px max)
ic_dlg._run()
rd_jpg = QImage(conv_jpg)
check("M-105 #6: ImageConvertDialog defaults to JPG -> PNG -> WEBP and converts to 64px JPG",
      fmt_labels == ["JPG", "PNG", "WEBP"] and fmt_data == ["jpeg", "png", "webp"]
      and def_idx == 0 and def_dest == conv_jpg and def_q_en
      and os.path.isfile(conv_jpg) and rd_jpg.width() == 64 and rd_jpg.text("Comment") == "",
      (fmt_labels, fmt_data, def_idx, def_dest, def_q_en, rd_jpg.width(), rd_jpg.text("Comment")))

ic_dlg.fmt.setCurrentIndex(1)        # PNG
png_dest = ic_dlg.dest.text()
png_q_en = ic_dlg.quality.isEnabled()
ic_dlg.fmt.setCurrentIndex(2)        # WEBP
webp_dest = ic_dlg.dest.text()
webp_q_en = ic_dlg.quality.isEnabled()
ic_dlg._run()
rd_webp = QImage(conv_webp)
ok_jpg_prog, err_jpg_prog = XT.convert_image(PHOTO, os.path.join(T, "prog_jpg.jpg"), fmt="jpg", max_dim=32)
ok_jpeg_prog, err_jpeg_prog = XT.convert_image(PHOTO, os.path.join(T, "prog_jpeg.jpg"), fmt="jpeg", max_dim=32)
check("M-105 #6: ImageConvertDialog PNG/WEBP toggles + WEBP conversion & convert_image jpg/jpeg",
      png_dest == conv_png and not png_q_en and webp_dest == conv_webp and webp_q_en
      and os.path.isfile(conv_webp) and rd_webp.width() == 64 and rd_webp.text("Comment") == ""
      and ok_jpg_prog and ok_jpeg_prog,
      (png_dest, png_q_en, webp_dest, webp_q_en, rd_webp.width(), ok_jpg_prog, err_jpg_prog, ok_jpeg_prog, err_jpeg_prog))

# Context menu inspection on photo.png and media folder (hooked menu)
MENUS = []
_orig_exec = W.ContextMenu.exec
W.ContextMenu.exec = lambda self, *a: MENUS.append(self)
v = w.file_view()
w.navigate(("dir", T))
pump(0.3)
w.select_paths([PHOTO])
pump(0.1)
r_photo = w.model.row_of(PHOTO)
w._view_context(v, v.visualRect(w.model.index(r_photo, 0)).center())
photo_keys = [a.text().replace("&&", "\0").replace("&", "").replace("\0", "&") for a in MENUS[-1].actions() if not a.isSeparator()]
check("M-105 #3 & #6: image context menu shows Quick Look, Set as desktop background, Convert / Resize image...",
      all(k in photo_keys for k in ("Quick Look", "Set as desktop background", "Convert / Resize image...")), photo_keys)

media_dir = os.path.join(T, "media")
w.select_paths([media_dir])
pump(0.1)
r_med = w.model.row_of(media_dir)
w._view_context(v, v.visualRect(w.model.index(r_med, 0)).center())
med_keys = [a.text().replace("&&", "\0").replace("&", "").replace("\0", "&") for a in MENUS[-1].actions() if not a.isSeparator()]
check("M-104: media folder context menu includes Play with ..., empty folder omits it",
      any(k.startswith("Play with ") for k in med_keys), med_keys)

emp_dir = os.path.join(T, "empty_sub")
w.select_paths([emp_dir])
pump(0.1)
r_emp = w.model.row_of(emp_dir)
w._view_context(v, v.visualRect(w.model.index(r_emp, 0)).center())
emp_keys = [a.text().replace("&&", "\0").replace("&", "").replace("\0", "&") for a in MENUS[-1].actions() if not a.isSeparator()]
check("M-104: empty folder has zero Play with clutter",
      not any(k.startswith("Play with ") for k in emp_keys), emp_keys)

# Trash menu includes Properties (M-44)
w.navigate(("trash",))
pump(0.2)
w._view_context(v, QPoint(5000, 5000))
tr_keys = [a.text().replace("&&", "\0").replace("&", "").replace("\0", "&") for a in MENUS[-1].actions() if not a.isSeparator()]
check("M-44: Trash background context menu includes Properties", "Properties" in tr_keys, tr_keys)
W.ContextMenu.exec = _orig_exec

# ---- M-137: Multi-subvolume btrfs MOUNTPOINTS + root '/' priority + stale UUID pruning
FAKE_LSBLK_BTRFS = {
    "blockdevices": [
        {"name": "nvme0n1p2", "path": "/dev/nvme0n1p2", "label": "NFUA", "fstype": "btrfs",
         "size": 200 << 30, "mountpoints": ["/var/log", "/home", "/var/lib/nfua-restore/snapshots", "/"],
         "rm": False, "parttype": None, "type": "part", "uuid": "uuid-btrfs-root", "tran": "nvme"},
        {"name": "sda1", "path": "/dev/sda1", "label": "Games", "fstype": "ext4",
         "size": 500 << 30, "mountpoints": [T],
         "rm": False, "parttype": None, "type": "part", "uuid": "uuid-games-2", "tran": "sata"},
        {"name": "sdb1", "path": "/dev/sdb1", "label": "Archive", "fstype": "btrfs",
         "size": 500 << 30, "mountpoints": ["/var/lib/nfua-restore/snapshots", os.path.join(T, "media")],
         "rm": False, "parttype": None, "type": "part", "uuid": "uuid-btrfs-data", "tran": "sata"},
    ]
}
lsblk_cols_seen = []


def fake_btrfs_run(cmd, *a, **kw):
    if cmd and cmd[0] == "lsblk":
        lsblk_cols_seen.append(cmd[cmd.index("-o") + 1] if "-o" in cmd else "")
        if "MOUNTPOINTS" in lsblk_cols_seen[-1] and len(lsblk_cols_seen) == 999:
            return _Res(1, "", "unknown column")
        return _Res(0, json.dumps(FAKE_LSBLK_BTRFS))
    return orig_subproc_run(cmd, *a, **kw)


core.subprocess.run = fake_btrfs_run
cfg_b = {"letters": {"/": "C", "uuid-btrfs-root": "D"}, "hosts": {}, "features": {}}
loc_b, _ = core.list_drives(cfg_b, unlettered=True)
by_dev_b = {d.get("dev"): d for d in loc_b}
check("M-137: lsblk queried with MOUNTPOINTS (plural)",
      bool(lsblk_cols_seen) and "MOUNTPOINTS" in lsblk_cols_seen[0], lsblk_cols_seen)
check("M-137: btrfs multi-subvolume root picks '/' -> C:, kind='os', never '/var/log'",
      by_dev_b["/dev/nvme0n1p2"]["mount"] == "/"
      and by_dev_b["/dev/nvme0n1p2"]["letter"] == "C"
      and by_dev_b["/dev/nvme0n1p2"]["kind"] == "os"
      and by_dev_b["/dev/nvme0n1p2"]["key"] == "/",
      by_dev_b.get("/dev/nvme0n1p2"))
check("M-137: stale root UUID->D: mapping pruned so Games gets D: cleanly",
      "uuid-btrfs-root" not in cfg_b["letters"]
      and cfg_b["letters"].get("/") == "C"
      and by_dev_b["/dev/sda1"]["letter"] == "D"
      and by_dev_b["/dev/sdb1"]["mount"] == os.path.join(T, "media"),
      (cfg_b["letters"], by_dev_b))

cfg_b2 = {"letters": {"uuid-btrfs-root": "D"}, "hosts": {}, "features": {}}
loc_b2, _ = core.list_drives(cfg_b2, unlettered=True)
by_dev_b2 = {d.get("dev"): d for d in loc_b2}
check("M-137: missing '/' key in letters still assigns C: to root and prunes stale UUID",
      by_dev_b2["/dev/nvme0n1p2"]["letter"] == "C"
      and cfg_b2["letters"].get("/") == "C"
      and "uuid-btrfs-root" not in cfg_b2["letters"]
      and by_dev_b2["/dev/sda1"]["letter"] == "D",
      (cfg_b2["letters"], by_dev_b2))

# Older lsblk fallback when MOUNTPOINTS fails
fallback_calls = []


def fake_old_lsblk_run(cmd, *a, **kw):
    if cmd and cmd[0] == "lsblk":
        cols = cmd[cmd.index("-o") + 1] if "-o" in cmd else ""
        fallback_calls.append(cols)
        if "MOUNTPOINTS" in cols:
            return _Res(1, "", "lsblk: unknown column: MOUNTPOINTS")
        return _Res(0, json.dumps(FAKE_LSBLK))
    return orig_subproc_run(cmd, *a, **kw)


core.subprocess.run = fake_old_lsblk_run
loc_old, _ = core.list_drives({"letters": {"/": "C"}, "hosts": {}, "features": {}}, unlettered=True)
check("M-137: falls back to MOUNTPOINT if lsblk rejects MOUNTPOINTS",
      len(fallback_calls) == 2 and "MOUNTPOINTS" in fallback_calls[0] and "MOUNTPOINT" in fallback_calls[1]
      and any(d.get("mount") == "/" for d in loc_old), fallback_calls)
core.subprocess.run = orig_subproc_run

# ---- M-145: Arrange menu 4 bugs (preview cleanup/height/no-overlap, QFrame#prevBox, &&, 150% buttons)
import look as _look
from PyQt6.QtWidgets import QFrame, QLabel
dlg_arr = PN.MenuOrderDialog("Item menu", ["Open", "---", "Cut", "Copy", "Properties"],
                             ["Open", "---", "Cut", "Copy", "Properties"], w, hidden=["Copy"])
dlg_arr.show()
pump(0.1)
prev_box = dlg_arr.findChild(QFrame, "prevBox")
prev_card = dlg_arr.findChild(QFrame, "previewCard")
check("M-145: target button escapes ampersand as 'Files && folders'",
      dlg_arr._target_btns["items"].text() == "Files && folders", dlg_arr._target_btns["items"].text())
check("M-145: prevBox & previewCard use scoped QFrame#id QSS",
      prev_box is not None and prev_card is not None
      and "QFrame#prevBox" in str(_look._styled.get(prev_box, ""))
      and "QFrame#previewCard" in str(_look._styled.get(prev_card, "")),
      (_look._styled.get(prev_box), _look._styled.get(prev_card)))

refresh_cnt = [0]
_orig_ref = dlg_arr._refresh_preview
def _counted_ref():
    refresh_cnt[0] += 1
    return _orig_ref()
dlg_arr._refresh_preview = _counted_ref
dlg_arr._fill(["Open", "---", "Cut", "Copy", "Properties"], [])
dlg_arr._refresh_preview = _orig_ref
check("M-145: _fill calls _refresh_preview exactly once (no duplicate rebuild)",
      refresh_cnt[0] == 1, refresh_cnt[0])

dlg_arr._preset_minimal()
dlg_arr._reset()
pump(0.1)
preview_items = [dlg_arr.preview_lay.itemAt(i).widget() for i in range(dlg_arr.preview_lay.count())
                 if dlg_arr.preview_lay.itemAt(i).widget() is not None]
row_widgets = [rw for rw in preview_items if not isinstance(rw, QFrame)]
rects = [rw.geometry() for rw in preview_items]
no_overlap = all(rects[i].bottom() < rects[i + 1].top() for i in range(len(rects) - 1))
row_heights_ok = bool(row_widgets) and all(rw.height() == 26 for rw in row_widgets)
ic_labels = [lbl for rw in row_widgets for lbl in rw.findChildren(QLabel)
             if lbl.width() == 16 and lbl.height() == 16]
ic_qss_ok = bool(ic_labels) and all("border:none" in lbl.styleSheet() and "background:transparent" in lbl.styleSheet()
                                    for lbl in ic_labels)
check("M-145: preview rows have height 26, no vertical overlap, and borderless transparent icons",
      no_overlap and row_heights_ok and ic_qss_ok,
      (no_overlap, [rw.height() for rw in row_widgets], [lbl.styleSheet() for lbl in ic_labels[:2]]))
dlg_arr.close()

# Subprocess 150% scale geometry check for MenuOrderDialog top/toolbar buttons
_scale_script = """
import os, sys
sys.path.insert(0, %r)
from nfua_common.testing import offscreen
offscreen.setup(app="nfua-explorer", sandbox=False)
os.environ["QT_SCALE_FACTOR"] = "1.5"
sys.path.insert(0, %r)
from PyQt6.QtWidgets import QApplication
import widgets as W, panels as PN, look
app = QApplication([])
app.setStyle("Fusion")
app.setFont(W.ui_font(13.5))
look.apply("dark")
dlg = PN.MenuOrderDialog("Item menu", ["Open", "---", "Cut", "Copy", "Properties"],
                         ["Open", "---", "Cut", "Copy", "Properties"], hidden=["Copy"])
dlg.setStyleSheet("* { font-size: 13.5pt; }")
dlg.show()
app.processEvents()
btns = list(dlg._target_btns.values()) + [b for k, b in dlg.buttons.items() if k != "Show"]
bad = [(b.text(), b.sizeHint().width(), b.width()) for b in btns if b.sizeHint().width() > b.width()]
assert not bad, f"clipped buttons at 150%%: {bad}"
items = [dlg.preview_lay.itemAt(i).widget() for i in range(dlg.preview_lay.count())
         if dlg.preview_lay.itemAt(i).widget() is not None]
r = [x.geometry() for x in items]
assert all(r[i].bottom() < r[i + 1].top() for i in range(len(r) - 1)), r
print("SCALE150_OK")
""" % (LIB, ROOT)
_sr = subprocess.run([sys.executable, "-c", _scale_script], capture_output=True, text=True, timeout=30)
check("M-145: MenuOrderDialog top/toolbar buttons fit (sizeHint <= width) & no overlap at 150% scale",
      _sr.returncode == 0 and "SCALE150_OK" in _sr.stdout, (_sr.returncode, _sr.stdout, _sr.stderr))

# ---- M-141: nfua_common.recent integration (isolated temp XDG_DATA_HOME)
from nfua_common import recent as _recent
real_xbel = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".local", "share", "recently-used.xbel")
real_xbel_before = open(real_xbel, "rb").read() if os.path.exists(real_xbel) else None
sb_xbel = _recent.default_path()
if os.path.exists(sb_xbel):
    os.unlink(sb_xbel)

spawn_calls = []
_orig_spawn = core._spawn
core._spawn = lambda args, cwd=None: (spawn_calls.append(list(args)), True)[1]
w.navigate(("dir", T))
pump(0.3)
w.open_entry(core.make_entry(os.path.join(T, "notes.txt")))
items_after_txt = _recent.read(limit=10)
w.open_entry(core.make_entry(os.path.join(T, "sample.zip")))
items_after_zip = _recent.read(limit=10)
tmp_arc_file = os.path.join(SB, "zip_tmp_read.txt")
open(tmp_arc_file, "w").write("tmp")
core.open_file(tmp_arc_file, record=False)
items_after_norec = _recent.read(limit=10)
core._spawn = _orig_spawn

real_xbel_after = open(real_xbel, "rb").read() if os.path.exists(real_xbel) else None
check("M-141: opening regular file records to recently-used.xbel with app_name='nfua-explorer'",
      any(it["path"] == os.path.realpath(os.path.join(T, "notes.txt"))
          and any(a["name"] == "nfua-explorer" for a in it["apps"])
          for it in items_after_txt),
      items_after_txt)
check("M-141: opening native archive (.zip) records to recently-used.xbel",
      any(it["path"] == os.path.realpath(os.path.join(T, "sample.zip")) for it in items_after_zip),
      items_after_zip)
check("M-141: record=False (temp extracted archive/device files) skips recently-used.xbel",
      all(it["path"] != os.path.realpath(tmp_arc_file) for it in items_after_norec),
      items_after_norec)
check("M-141: real home recently-used.xbel untouched",
      real_xbel_before == real_xbel_after)

# ---- Wave 4A Item 2: Untrusted .desktop Extension & Execution Gate
from PyQt6.QtWidgets import QMessageBox as _QMB
_apps_dir = os.path.join(H, ".local", "share", "applications")
_desk_dir = os.path.join(H, "Desktop")
_dl_dir = os.path.join(H, "Downloads")
_xdg_extra = os.path.join(SB, "xdg_extra", "applications")
for _d in (_apps_dir, _desk_dir, os.path.join(_desk_dir, "sub"), _dl_dir, _xdg_extra):
    os.makedirs(_d, exist_ok=True)
_trusted_app = os.path.join(_apps_dir, "trusted.desktop")
_trusted_xdg = os.path.join(_xdg_extra, "xdg_app.desktop")
_trusted_desk = os.path.join(_desk_dir, "desk_ok.desktop")
_untrusted_desk_0644 = os.path.join(_desk_dir, "desk_noexec.desktop")
_untrusted_desk_sub = os.path.join(_desk_dir, "sub", "nested.desktop")
_untrusted_dl = os.path.join(_dl_dir, "evil.desktop")
_untrusted_sym = os.path.join(_desk_dir, "sym.desktop")
_trusted_dir_sym = os.path.join(_apps_dir, "sym_app.desktop")
for _p, _mode, _txt in (
    (_trusted_app, 0o644, "[Desktop Entry]\nType=Application\nName=Trusted\nExec=true\n"),
    (_trusted_xdg, 0o644, "[Desktop Entry]\nType=Application\nName=XDG\nExec=true\n"),
    (_trusted_desk, 0o755, "[Desktop Entry]\nType=Application\nName=DeskOK\nExec=true\n"),
    (_untrusted_desk_0644, 0o644, "[Desktop Entry]\nType=Application\nName=NoExec\nExec=sh -c '<b>pwn</b>'\n"),
    (_untrusted_desk_sub, 0o755, "[Desktop Entry]\nType=Application\nName=Nested\nExec=true\n"),
    (_untrusted_dl, 0o755, "[Desktop Entry]\nType=Application\nName=Evil\nExec=rm -rf /tmp/x <b>html</b>\n"),
):
    open(_p, "w").write(_txt)
    os.chmod(_p, _mode)
os.symlink(_untrusted_dl, _untrusted_sym)
os.symlink(_untrusted_dl, _trusted_dir_sym)
_untrusted_link = os.path.join(_dl_dir, "web.desktop")
open(_untrusted_link, "w").write("[Desktop Entry]\nType=Link\nName=Site\nURL=https://example.com/?a=1&b=2\n")
os.chmod(_untrusted_link, 0o755)

_prev_xdg_dirs = os.environ.get("XDG_DATA_DIRS")
os.environ["XDG_DATA_DIRS"] = os.path.join(SB, "xdg_extra")
check("Wave4A: is_trusted_desktop trusts app dirs, XDG_DATA_DIRS, and +x Desktop files",
      core.is_trusted_desktop(_trusted_app)
      and core.is_trusted_desktop(_trusted_xdg)
      and core.is_trusted_desktop(_trusted_desk))
check("Wave4A: is_trusted_desktop rejects Downloads, non-exec Desktop, nested Desktop, symlinks escaping",
      not core.is_trusted_desktop(_untrusted_dl)
      and not core.is_trusted_desktop(_untrusted_desk_0644)
      and not core.is_trusted_desktop(_untrusted_desk_sub)
      and not core.is_trusted_desktop(_untrusted_sym)
      and not core.is_trusted_desktop(_trusted_dir_sym)
      and not core.is_trusted_desktop(_untrusted_link))
if _prev_xdg_dirs is None:
    os.environ.pop("XDG_DATA_DIRS", None)
else:
    os.environ["XDG_DATA_DIRS"] = _prev_xdg_dirs

_prev_show_ext = cfg["show_ext"]
cfg["show_ext"] = False
_fm = W.FileModel(cfg)
check("Wave4A: FileModel.display_name keeps .desktop visible for untrusted even when show_ext=False",
      _fm.display_name(core.make_entry(_untrusted_dl)) == "evil.desktop"
      and _fm.display_name(core.make_entry(_untrusted_desk_0644)) == "desk_noexec.desktop"
      and _fm.display_name(core.make_entry(_trusted_desk)) == "desk_ok"
      and _fm.display_name(core.make_entry(_trusted_app)) == "trusted")
cfg["show_ext"] = _prev_show_ext

_seen_boxes = []
_orig_box_exec = _QMB.exec
_next_btn_label = ["Cancel"]


def _mock_box_exec(self):
    _seen_boxes.append({
        "fmt": self.textFormat(),
        "text": self.text(),
        "default": self.defaultButton().text() if self.defaultButton() else None,
        "buttons": [b.text() for b in self.buttons()],
    })
    want = _next_btn_label[0]
    if want is not None:
        btn = next((b for b in self.buttons() if b.text() == want), None)
        if btn is not None:
            self.setClickedButton(btn) if hasattr(self, "setClickedButton") else btn.click()
    return 0


_QMB.exec = _mock_box_exec
_dt_spawns = []
core._spawn = lambda args, cwd=None: (_dt_spawns.append(list(args)), True)[1]
_orig_notepad = X.ExplorerWindow.NOTEPAD
X.ExplorerWindow.NOTEPAD = "/bin/true"

# 1. Trusted .desktop runs directly with gio launch and no warning
_seen_boxes.clear(); _dt_spawns.clear()
w.open_entry(core.make_entry(_trusted_desk))
check("Wave4A: trusted .desktop launches directly without warning",
      not _seen_boxes and _dt_spawns == [["gio", "launch", _trusted_desk]], (_seen_boxes, _dt_spawns))

# 2. Untrusted .desktop -> Cancel (default button) does NOT run gio launch; displays PlainText Exec=
_seen_boxes.clear(); _dt_spawns.clear(); _next_btn_label[0] = "Cancel"
w.open_entry(core.make_entry(_untrusted_dl))
check("Wave4A: untrusted .desktop shows PlainText warning with raw Exec= and Cancel default, Cancel blocks launch",
      len(_seen_boxes) == 1
      and _seen_boxes[0]["fmt"] == Qt.TextFormat.PlainText
      and "Exec: rm -rf /tmp/x <b>html</b>" in _seen_boxes[0]["text"]
      and _seen_boxes[0]["default"] == "Cancel"
      and set(_seen_boxes[0]["buttons"]) == {"Run anyway", "Open in Notepad", "Cancel"}
      and not _dt_spawns,
      (_seen_boxes, _dt_spawns))

# 3. Untrusted Type=Link .desktop -> shows URL= in PlainText; Open in Notepad opens Notepad, not gio launch
_seen_boxes.clear(); _dt_spawns.clear(); _next_btn_label[0] = "Open in Notepad"
w.open_entry(core.make_entry(_untrusted_link))
check("Wave4A: untrusted Type=Link shows URL= and 'Open in Notepad' opens editor instead of gio launch",
      len(_seen_boxes) == 1
      and "URL: https://example.com/?a=1&b=2" in _seen_boxes[0]["text"]
      and _dt_spawns == [["/bin/true", _untrusted_link]],
      (_seen_boxes, _dt_spawns))

# 4. Untrusted .desktop -> Run anyway invokes gio launch
_seen_boxes.clear(); _dt_spawns.clear(); _next_btn_label[0] = "Run anyway"
w.open_entry(core.make_entry(_untrusted_dl))
check("Wave4A: 'Run anyway' invokes gio launch",
      len(_seen_boxes) == 1 and _dt_spawns == [["gio", "launch", _untrusted_dl]],
      (_seen_boxes, _dt_spawns))

X.ExplorerWindow.NOTEPAD = _orig_notepad
core._spawn = _orig_spawn
_QMB.exec = _orig_box_exec

check("no uncaught exceptions", not errs, errs[:1])
for win in list(X.WINDOWS):
    win.close()
pump(0.2)
shutil.rmtree(SB, ignore_errors=True)
print("%d checks, errors %d -> %s" % (count, len(errs), "ALL OK" if ok and not errs else "SOME FAILED"), flush=True)
testing.qt_exit(0 if ok and not errs else 1)
