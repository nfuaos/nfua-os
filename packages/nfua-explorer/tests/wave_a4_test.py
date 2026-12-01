"""Wave A4 regression tests (offscreen, throwaway HOME, stand-ins only):
- Apps P0-05: refuse directory copy/move merge and archive extraction through destination symlinks;
              realpath(dst) subfolder-of-self guard
- Apps P0-06: Ctrl+Z undo never trashes edited non-empty created files or modified copies;
              MTP overwrites not marked as created; Extract All targets recorded; zip_open_file not recorded;
              two-phase batch rename undo/redo swaps without collisions
- Apps P0-07: atomic .nfx-part archive creation + -spd -snl to 7z a and -spd to 7z x;
              to_imm permanent deletion always confirms even when confirm_trash=False
- Apps P2-01: QuickLookDialog on .zip lists archive entries
- Apps P1-04: Cyrillic UTF-8 byte truncation in _part_name + case-only rename + openwith._quote escaping
- Apps P2-03: no direct pkexec calls in netmap.py
- Perf P0-8/P1-20/P1-21/P1-22: StopEvent, st_dev-bounded folder_stats skipping /proc|/sys & pausing on fullscreen,
              pending thumbnail cancellation on navigation, byte-budget pacing for <32 MiB copies,
              selection restore with blockSignals, disk thumbnail LRU eviction & process-wide memory budget,
              watcher visibility/fullscreen debounce, active-job restart/quit guards & exact-once fmproxy delivery
    python3 tests/wave_a4_test.py        (exit 1 on failure; V=1 prints every check)"""
import json
import os
import pwd
import sys
import tempfile
import threading
import time
import zipfile

REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
for _env_k in ("DISPLAY", "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER"):
    os.environ.pop(_env_k, None)
sys.path.insert(0, os.environ.get("NFUA_COMMON") or os.environ.get("WIN10COMMON")
                or os.path.join(REAL_HOME, "Claude", "nfua-common"))
from nfua_common.testing import offscreen

SB = offscreen.setup(app="nfua-explorer", scale="1", sandbox=True)
H = os.environ["HOME"]
os.makedirs(H + "/files", exist_ok=True)
os.makedirs(H + "/.config/nfua/explorer", exist_ok=True)
os.makedirs(H + "/.local/share", exist_ok=True)
os.makedirs(H + "/.cache", exist_ok=True)
CFGF = SB + "/cfg.json"
json.dump({"pins": [H + "/files"], "view": "details", "confirm_trash": False}, open(CFGF, "w"))
os.environ.update(
    XDG_CONFIG_HOME=H + "/.config",
    XDG_DATA_HOME=H + "/.local/share",
    XDG_CACHE_HOME=H + "/.cache",
    NFUA_EXPLORER_CONFIG=CFGF,
    NFUA_EXPLORER_SERVER=SB + "/server.sock",
    NFUA_EXPLORER_FENCE=H + "/files",
)
sys.path.insert(0, ROOT)

from PyQt6.QtWidgets import QApplication, QMessageBox
from PyQt6.QtGui import QImage
import core
import archive as AR
import devices as DV
import extras as X
import exwire as EW
import fmproxy as FM
import netmap as NM
import openwith as OW
import panels as P
import run as RN
import widgets as W
import explorer as E

app = QApplication([])
core.init_async()
VERBOSE = os.environ.get("V") == "1"
COUNT = 0
FAILS = []


def check(name, cond, detail=""):
    global COUNT
    COUNT += 1
    if cond:
        if VERBOSE:
            print(f"PASS: {name}")
    else:
        msg = f"FAIL: {name}" + (f" ({detail})" if detail else "")
        print(msg)
        FAILS.append(msg)


# ---------------------------------------------------------------------------
# 1. Apps P0-05: destination symlink & realpath subfolder-of-self guards
# ---------------------------------------------------------------------------
d_p05 = os.path.join(H, "files", "p05")
os.makedirs(d_p05, exist_ok=True)
outside = os.path.join(SB, "outside_p05")
os.makedirs(outside, exist_ok=True)
open(os.path.join(outside, "victim.txt"), "w").write("keep me")

src_dir = os.path.join(d_p05, "src_dir")
os.makedirs(src_dir, exist_ok=True)
open(os.path.join(src_dir, "payload.txt"), "w").write("hello")

dst_parent = os.path.join(d_p05, "dst_parent")
os.makedirs(dst_parent, exist_ok=True)
os.symlink(outside, os.path.join(dst_parent, "src_dir"))

job_sym = core.FileJob("copy", [src_dir], dst_parent)
job_sym.run()
check("P0-05 copy refuses directory merge through destination symlink",
      bool(job_sym.errors) and not os.path.exists(os.path.join(outside, "payload.txt")),
      str(job_sym.errors))

move_sym = core.FileJob("move", [src_dir], dst_parent)
move_sym.run()
check("P0-05 move refuses directory merge through destination symlink",
      bool(move_sym.errors) and os.path.exists(os.path.join(src_dir, "payload.txt")),
      str(move_sym.errors))

# Subfolder-of-self via symlinked destination parent
real_sub = os.path.join(src_dir, "sub")
os.makedirs(real_sub, exist_ok=True)
link_to_sub = os.path.join(d_p05, "link_to_sub")
os.symlink(real_sub, link_to_sub)
job_sub = core.FileJob("copy", [src_dir], link_to_sub)
job_sub.run()
check("P0-05 realpath subfolder-of-self catches symlinked subdir destination",
      any("subfolder" in e.lower() for e in job_sub.errors),
      str(job_sub.errors))

# Archive extraction refuses destination symlink
z_p05 = os.path.join(d_p05, "p05.zip")
with zipfile.ZipFile(z_p05, "w") as zf:
    zf.writestr("sub_arc/inside.txt", "arc_data")
arc_dst = os.path.join(d_p05, "arc_dst")
os.makedirs(arc_dst, exist_ok=True)
os.symlink(outside, os.path.join(arc_dst, "sub_arc"))
try:
    AR.extract(z_p05, arc_dst, members=["sub_arc/inside.txt"])
    extracted_err = ""
except Exception as ex:
    extracted_err = str(ex)
check("P0-05 archive.extract refuses destination symlink",
      bool(extracted_err) and not os.path.exists(os.path.join(outside, "inside.txt")),
      extracted_err)

# Direct file symlink target in archive extract
os.symlink(os.path.join(outside, "victim.txt"), os.path.join(arc_dst, "target_link"))
z_p05b = os.path.join(d_p05, "p05b.zip")
with zipfile.ZipFile(z_p05b, "w") as zf:
    zf.writestr("target_link", "OVERWRITTEN")
try:
    AR.extract(z_p05b, arc_dst)
    err_b = ""
except Exception as ex:
    err_b = str(ex)
check("P0-05 archive.extract refuses direct symlink target file",
      bool(err_b) and open(os.path.join(outside, "victim.txt")).read() == "keep me",
      err_b)

# ArchiveJob._extract_one in exact mode refuses symlink target
sym_folder = os.path.join(d_p05, "sym_exact")
os.symlink(outside, sym_folder)
aj_sym = X.ArchiveJob("extract", [z_p05], sym_folder, "exact")
aj_sym.run()
check("P0-05 ArchiveJob refuses symlink exact target",
      bool(aj_sym.errors) and not os.path.exists(os.path.join(outside, "sub_arc")),
      str(aj_sym.errors))


# ---------------------------------------------------------------------------
# 2. Apps P0-06: Undo safety, MTP overwrite, Extract All & batch rename swap
# ---------------------------------------------------------------------------
d_p06 = os.path.join(H, "files", "p06")
os.makedirs(d_p06, exist_ok=True)
stk = X.UndoStack()
trash_calls = []

def fake_trash(paths):
    trash_calls.append(list(paths))
    return []

# Empty newly created file MAY be trashed
empty_f = os.path.join(d_p06, "empty.txt")
open(empty_f, "w").close()
stk.push("create", [empty_f])
# Edited non-empty created file MUST NOT be trashed
edited_f = os.path.join(d_p06, "notes.txt")
open(edited_f, "w").write("user typed important notes")
stk.push("create", [edited_f])

orig_x_run = X._run
def _fake_x_run(cmd):
    if cmd[:2] == ["gio", "trash"]:
        trash_calls.append(list(cmd[3:]))
        return type("Res", (), {"returncode": 0, "stderr": ""})()
    return orig_x_run(cmd)

X._run = _fake_x_run
try:
    _redo1, _t1, err1 = stk.reverse(stk.done.pop())
    check("P0-06 Undo refuses to trash non-empty user-edited created file",
          os.path.exists(edited_f) and not any(edited_f in p for p in trash_calls) and any("not empty" in e for e in err1),
          f"err={err1!r} calls={trash_calls!r}")
    _redo2, _t2, err2 = stk.reverse(stk.done.pop())
    check("P0-06 Undo still trashes unmodified empty created file",
          not err2 and any(empty_f in p for p in trash_calls),
          f"err={err2!r} calls={trash_calls!r}")

    # Copied file edited after copy MUST NOT be trashed
    trash_calls.clear()
    copied_f = os.path.join(d_p06, "copied.txt")
    open(copied_f, "w").write("v1")
    st_c = os.stat(copied_f)
    stk.push("copy", [copied_f], mtimes={copied_f: st_c.st_mtime_ns})
    open(copied_f, "w").write("v2 edited")
    os.utime(copied_f, ns=(st_c.st_atime_ns, st_c.st_mtime_ns + 5_000_000))
    _redo3, _t3, err3 = stk.reverse(stk.done.pop())
    check("P0-06 Undo skips copied file modified after copy",
          not any(copied_f in p for p in trash_calls) and os.path.exists(copied_f) and any("modified" in e for e in err3),
          f"err={err3!r} calls={trash_calls!r}")
finally:
    X._run = orig_x_run

# CopyOutJob overwritten file must NOT be marked as created
mtp_dst = os.path.join(d_p06, "mtp_dst")
os.makedirs(mtp_dst, exist_ok=True)
existing_mtp = os.path.join(mtp_dst, "already.txt")
open(existing_mtp, "w").write("old")
old_read_to = DV.read_to
DV.read_to = lambda uri, dest, cb=None, cancel=None: (open(dest, "wb").write(b"new"), 3)[1]
try:
    coj = DV.CopyOutJob([("mtp://dev/already.txt", False, 3, 0)], mtp_dst)
    coj._ask = lambda src, dst: "replace"
    coj.run()
finally:
    DV.read_to = old_read_to
check("P0-06 CopyOutJob does not add overwritten file to created",
      existing_mtp not in coj.created and open(existing_mtp).read() == "new",
      f"created={coj.created!r}")

# Extract All (how="exact") records fresh dir in created, zip_open_file (undo=False) does not
fresh_extract = os.path.join(d_p06, "extracted_dir")
job_uz = core.FileJob("unzip", [z_p05], fresh_extract)
job_uz.arc = {"how": "exact", "undo": True}
job_uz.run()
check("P0-06 Extract All (how='exact') records fresh target for Undo",
      fresh_extract in job_uz.created and os.path.exists(os.path.join(fresh_extract, "sub_arc", "inside.txt")),
      f"created={job_uz.created!r}")

no_undo_extract = os.path.join(d_p06, "tmp_open")
job_uz_no = core.FileJob("unzip", [z_p05], no_undo_extract)
job_uz_no.arc = {"how": "exact", "undo": False}
job_uz_no.run()
check("P0-06 undo=False (zip_open_file) sets no_undo and skips Undo recording",
      job_uz_no.no_undo and not job_uz_no.created_mtimes,
      f"no_undo={job_uz_no.no_undo!r} mtimes={job_uz_no.created_mtimes!r}")

# Batch rename undo/redo swap collision: a(1)->b(2), a(2)->b(3) where b(2)==a(2)
f_a = os.path.join(d_p06, "item (2).txt")
f_b = os.path.join(d_p06, "item (3).txt")
f_t1 = os.path.join(d_p06, "item (1).txt")
open(f_a, "w").write("was_2")
open(f_b, "w").write("was_3")
done_ren, err_ren = core.rename_pairs([(f_a, f_t1), (f_b, f_a)])
stk.push("rename", done_ren)
redo_ren, _tr, err_ur = stk.reverse(stk.done.pop())
check("P0-06 Batch rename Undo restores colliding names losslessly",
      not err_ren and not err_ur and open(f_a).read() == "was_2" and open(f_b).read() == "was_3" and not os.path.exists(f_t1),
      f"err={err_ren!r} undo_err={err_ur!r}")
_dt, err_rr = stk.replay(redo_ren)
check("P0-06 Batch rename Redo reapplies colliding names losslessly",
      not err_rr and open(f_t1).read() == "was_2" and open(f_a).read() == "was_3" and not os.path.exists(f_b),
      f"redo_err={err_rr!r}")


# ---------------------------------------------------------------------------
# 3. Apps P0-07: Atomic .nfx-part archive creation, 7z -spd/-snl, to_imm confirm
# ---------------------------------------------------------------------------
d_p07 = os.path.join(H, "files", "p07")
os.makedirs(d_p07, exist_ok=True)
arc_in = os.path.join(d_p07, "a.txt")
open(arc_in, "w").write("archive me")

recorded_cmds = []
orig_popen = __import__("subprocess").Popen

class FakeProc:
    def __init__(self, args, **kw):
        recorded_cmds.append(list(args))
        self.stdout = __import__("io").StringIO("")
        self.stdin = __import__("io").StringIO()
        self.returncode = 0
        # If creating archive, verify temp dest ends with .nfx-part
        if "a" in args:
            # simulate writing failed vs success depending on flag
            if "FAIL_CREATE" in args[-1]:
                self.returncode = 2
            else:
                out_p = [a for a in args if a.endswith(".nfx-part")][0]
                open(out_p, "wb").write(b"7z_bytes")
        elif "x" in args:
            odir = [a[2:] for a in args if a.startswith("-o")][0]
            open(os.path.join(odir, "out.txt"), "w").write("ok")

    def wait(self):
        return self.returncode

    def poll(self):
        return self.returncode

    def kill(self):
        pass

import subprocess
orig_7z = X.SEVENZIP
try:
    subprocess.Popen = FakeProc
    X.SEVENZIP = "7z"

    out_ok = os.path.join(d_p07, "ok.7z")
    aj_ok = X.ArchiveJob("compress", [arc_in], out_ok, "7z")
    aj_ok.run()
    cmd_a = [c for c in recorded_cmds if "a" in c][-1]
    check("P0-07 ArchiveJob passes -spd and -snl to 7z a and creates via .nfx-part",
          "-spd" in cmd_a and "-snl" in cmd_a and any(x.endswith(".nfx-part") for x in cmd_a) and os.path.exists(out_ok),
          str(cmd_a))

    fail_in = os.path.join(d_p07, "FAIL_CREATE.txt")
    open(fail_in, "w").write("x")
    out_fail = os.path.join(d_p07, "fail.7z")
    aj_fail = X.ArchiveJob("compress", [fail_in], out_fail, "7z")
    aj_fail.run()
    leftover_parts = [n for n in os.listdir(d_p07) if ".nfx-part" in n]
    check("P0-07 Failed ArchiveJob leaves no partial .7z or .nfx-part behind",
          bool(aj_fail.errors) and not os.path.exists(out_fail) and not leftover_parts,
          f"errs={aj_fail.errors!r} parts={leftover_parts!r}")

    # Test 7z x receives -spd
    z_fake = os.path.join(d_p07, "fake.7z")
    open(z_fake, "wb").write(b"7z")
    recorded_cmds.clear()
    ext_dir = os.path.join(d_p07, "ext7z")
    orig_inspect = AR.inspect
    AR.inspect = lambda *a, **k: {"bomb": False, "entries": []}
    try:
        aj_x = X.ArchiveJob("extract", [z_fake], ext_dir, "exact")
        aj_x.run()
    finally:
        AR.inspect = orig_inspect
    cmd_x = [c for c in recorded_cmds if "x" in c][-1]
    check("P0-07 ArchiveJob passes -spd to 7z x",
          "-spd" in cmd_x,
          str(cmd_x))
finally:
    subprocess.Popen = orig_popen
    X.SEVENZIP = orig_7z

# Always confirm permanent deletion (to_imm) even with confirm_trash=False
cfg_imm = core.load_config()
cfg_imm["confirm_trash"] = False
cfg_imm["trash_limits"] = {"home": {"immediate": True}}
imm_file = os.path.join(d_p07, "imm.txt")
open(imm_file, "w").write("precious")
win = E.open_window(cfg_imm, ("dir", d_p07))
deadline = time.time() + 4.0
while time.time() < deadline and win.pane.model.rowCount() < 1:
    app.processEvents()
    time.sleep(0.02)
win.select_paths([imm_file])
q_prompts = []
orig_win_msg = win.message
orig_qmb_exec = QMessageBox.exec
win.message = lambda *a, **k: (q_prompts.append(a[:2]), QMessageBox.StandardButton.No)[1]
QMessageBox.exec = lambda self: QMessageBox.StandardButton.No
try:
    win.delete(permanent=False)
finally:
    win.message = orig_win_msg
    QMessageBox.exec = orig_qmb_exec
check("P0-07 to_imm permanent deletion prompts even when confirm_trash=False",
      bool(q_prompts) and os.path.exists(imm_file),
      f"prompts={q_prompts!r}")


# ---------------------------------------------------------------------------
# 4. Apps P2-01, P1-04, P2-03
# ---------------------------------------------------------------------------
from PyQt6.QtWidgets import QListWidget
ql_zip = os.path.join(d_p07, "ql.zip")
with zipfile.ZipFile(ql_zip, "w") as zf:
    zf.writestr("alpha.txt", "hello")
    zf.writestr("folder/beta.txt", "world")
ql = P.QuickLookDialog([ql_zip])
ql.show()
ql_text = ""
deadline = time.time() + 4.0
while time.time() < deadline:
    app.processEvents()
    items = []
    for lw in ql.findChildren(QListWidget):
        items.extend(lw.item(i).text() for i in range(lw.count()))
    ql_text = "\n".join(items)
    if "alpha.txt" in ql_text:
        break
    time.sleep(0.02)
check("P2-01 QuickLookDialog on .zip lists entries instead of 'Empty archive.'",
      "alpha.txt" in ql_text and "folder/beta.txt" in ql_text and "Empty archive." not in ql_text,
      repr(ql_text[:120]))
ql.close()

# P1-04 Cyrillic UTF-8 byte truncation in _part_name
cyr_name = ("Ж" * 130) + ".tar.gz"
part_cyr = AR._part_name(os.path.join(d_p07, cyr_name))
part_base_bytes = len(os.path.basename(part_cyr).encode("utf-8", "surrogateescape"))
check("P1-04 _part_name keeps long Cyrillic filename <= 255 UTF-8 bytes",
      part_base_bytes <= 255 and os.path.basename(part_cyr).endswith(".nfx-part"),
      f"bytes={part_base_bytes} name={os.path.basename(part_cyr)[:30]!r}")

# P1-04 Case-only rename on case-insensitive FS (simulated via lstat fallback) vs ext4 hardlink
ci_dir = os.path.join(d_p07, "ci_dir")
os.makedirs(ci_dir, exist_ok=True)
ci_old = os.path.join(ci_dir, "Report.TXT")
ci_new = os.path.join(ci_dir, "report.txt")
open(ci_old, "w").write("ci")
orig_lstat = os.lstat
def _ci_lstat(p, *a, **k):
    if p == ci_new:
        return orig_lstat(ci_old, *a, **k)
    return orig_lstat(p, *a, **k)
os.lstat = _ci_lstat
try:
    ci_yes = core.is_case_only_rename(ci_old, ci_new)
finally:
    os.lstat = orig_lstat
# Separate hardlink with target entry present in scandir MUST return False
ci_hl = os.path.join(ci_dir, "report.txt")
os.link(ci_old, ci_hl)
ci_no_hl = core.is_case_only_rename(ci_old, ci_hl)
check("P1-04 core.is_case_only_rename detects CI lookup and rejects true hardlink",
      ci_yes and not ci_no_hl and not core.is_case_only_rename(ci_old, os.path.join(ci_dir, "other.txt")),
      f"ci_yes={ci_yes} ci_no_hl={ci_no_hl}")

# P1-04 openwith._quote escaping
quoted_ow = OW._quote('/tmp/100% "weird" $HOME `id`\\path')
check("P1-04 openwith._quote escapes % and Desktop Entry reserved chars",
      "%%" in quoted_ow and '\\"' in quoted_ow and "\\$" in quoted_ow and "\\`" in quoted_ow and "\\\\" in quoted_ow,
      repr(quoted_ow))

# P2-03 zero pkexec in netmap.py
netmap_src = open(os.path.join(ROOT, "netmap.py"), encoding="utf-8").read()
check("P2-03 netmap.py contains zero pkexec references",
      "pkexec" not in netmap_src)
orig_in_test = DV.in_test
try:
    DV.in_test = lambda: False
    dis_msg = NM.remove_cifs_automount("//srv/share", run_priv=None)
    DV.in_test = lambda: True
    try:
        NM.remove_cifs_automount("//srv/share", run_priv=None)
        raised_map = False
    except NM.MapError:
        raised_map = True
finally:
    DV.in_test = orig_in_test
check("P2-03 remove_cifs_automount refuses when run_priv is None",
      isinstance(dis_msg, str) and dis_msg.startswith("Disabled:") and raised_map,
      f"dis_msg={dis_msg!r} raised={raised_map}")


# ---------------------------------------------------------------------------
# 5. Perf P0-8 / P1-20 / P1-21 / P1-22
# ---------------------------------------------------------------------------
# StopEvent compatibility with both bool() and threading.Event
se = core.StopEvent()
check("Perf P0-8 StopEvent is threading.Event and bool(se) reflects is_set()",
      isinstance(se, threading.Event) and (not se) and (se.set() or True) and bool(se))

# folder_stats skips /proc & /sys and pauses on fullscreen hook
stop_fs = core.StopEvent()
orig_hook = core._FULLSCREEN_HOOK
try:
    core._FULLSCREEN_HOOK = lambda: False
    sz_proc, cnt_proc, _ = core.folder_stats(["/proc", "/sys"], stop_fs)
    check("Perf P0-8 folder_stats skips /proc and /sys", sz_proc == 0 and cnt_proc == 0, f"{sz_proc},{cnt_proc}")

    # Pauses while fullscreen active, then completes once released
    fs_flag = [True]
    core._FULLSCREEN_HOOK = lambda: fs_flag[0]
    res_fs = []
    t_fs = threading.Thread(target=lambda: res_fs.append(core.folder_stats([d_p05], stop_fs)))
    t_fs.start()
    time.sleep(0.15)
    paused_ok = t_fs.is_alive()
    fs_flag[0] = False
    t_fs.join(timeout=3.0)
    check("Perf P0-8 folder_stats pauses while fullscreen is active and resumes cleanly",
          paused_ok and not t_fs.is_alive() and len(res_fs) == 1 and res_fs[0][1] >= 1,
          f"paused={paused_ok} res={res_fs!r}")
finally:
    core._FULLSCREEN_HOOK = orig_hook

# Byte pacing for multi-file < STEADY_MIN copies
pace_dir_s = os.path.join(d_p07, "pace_src")
pace_dir_d = os.path.join(d_p07, "pace_dst")
os.makedirs(pace_dir_s, exist_ok=True)
os.makedirs(pace_dir_d, exist_ok=True)
pace_srcs = []
for i in range(4):
    fp = os.path.join(pace_dir_s, f"f{i}.bin")
    open(fp, "wb").write(b"x" * 1024)
    pace_srcs.append(fp)

orig_window, orig_sr = core.FileJob.STEADY_WINDOW, core.sync_range
sr_calls = []
core.FileJob.STEADY_WINDOW = 2048
core.sync_range = lambda fd, off, nb, flags: sr_calls.append((off, nb, flags))
try:
    pj = core.FileJob("copy", pace_srcs, pace_dir_d)
    pj.write_depth = 1
    pj.run()
finally:
    core.FileJob.STEADY_WINDOW = orig_window
    core.sync_range = orig_sr
check("Perf P0-8 FileJob paces across small (<32 MiB) files by cumulative bytes written",
      len(sr_calls) >= 2 and all(os.path.exists(os.path.join(pace_dir_d, f"f{i}.bin")) for i in range(4)),
      f"sr_calls={sr_calls!r}")

# Selection restore blocks intermediate signals
sel_dir = os.path.join(d_p07, "sel_dir")
os.makedirs(sel_dir, exist_ok=True)
sel_paths = []
for i in range(5):
    sp = os.path.join(sel_dir, f"s{i}.txt")
    open(sp, "w").write("s")
    sel_paths.append(sp)
win.navigate(("dir", sel_dir))
# Wait for listing load of sel_dir specifically (not prior folder)
deadline = time.time() + 4.0
while time.time() < deadline and (win.pane.loading or win.pane.model.row_of(sel_paths[0]) < 0):
    app.processEvents()
    time.sleep(0.02)

sel_events = []
sm = win.pane.details.selectionModel()
sm.selectionChanged.connect(lambda *_: sel_events.append(1))
win.select_paths(sel_paths[:4])
check("Perf P0-8 select_paths restores 4 items without emitting per-row selectionChanged signals",
      len(sel_events) == 0 and len(win.selected_entries()) == 4,
      f"signals={len(sel_events)} selected={len(win.selected_entries())}")

# FileModel cancel_pending bumps _thumb_gen & sets _dir_stop
m_test = W.FileModel(cfg_imm)
old_tgen = m_test._thumb_gen
m_test._dir_stop = core.StopEvent()
old_dstop = m_test._dir_stop
m_test.cancel_pending()
check("Perf P0-8/P1-21 FileModel.cancel_pending invalidates pending thumbs and stops folder sizes",
      m_test._thumb_gen > old_tgen and old_dstop.is_set())

# Disk thumbnail LRU cache eviction + process-wide memory budget
td_orig = W.THUMB_DIR
td_max_orig = W.THUMB_DISK_MAX_BYTES
td_tmp = os.path.join(SB, "thumb_lru")
os.makedirs(td_tmp, exist_ok=True)
W.THUMB_DIR = td_tmp
W.THUMB_DISK_MAX_BYTES = 10_000
try:
    for idx, age in enumerate((100, 200, 300, 400)):
        tp = os.path.join(td_tmp, f"k{idx}.png")
        open(tp, "wb").write(b"0" * 4000)
        os.utime(tp, (age, age))
    W.prune_disk_thumb_cache(max_bytes=10_000)
    rem = sorted(os.listdir(td_tmp))
    check("Perf P1-20 prune_disk_thumb_cache evicts oldest LRU thumbnails first",
          rem == ["k2.png", "k3.png"],
          f"remaining={rem!r}")
finally:
    W.THUMB_DIR = td_orig
    W.THUMB_DISK_MAX_BYTES = td_max_orig

# Process-wide thumb budget across two FileModels
orig_budget = W.THUMB_BUDGET
W._PROC_THUMBS.clear()
W._PROC_THUMB_BYTES = 0
img = QImage(32, 32, QImage.Format.Format_ARGB32)
img.fill(0xFF112233)
pm = __import__("PyQt6.QtGui", fromlist=["QPixmap"]).QPixmap.fromImage(img)
one_bytes = 32 * 32 * 4
W.THUMB_BUDGET = one_bytes * 2
try:
    m1, m2 = W.FileModel(cfg_imm), W.FileModel(cfg_imm)
    k_a, k_b, k_c = ("/tmp/a.png", 32, 1), ("/tmp/b.png", 32, 1), ("/tmp/c.png", 32, 1)
    m1._keep_thumb(k_a, pm, one_bytes)
    m1._keep_thumb(k_b, pm, one_bytes)
    m2._keep_thumb(k_c, pm, one_bytes)
    check("Perf P1-20 process-wide thumb cache evicts oldest across multiple FileModels",
          W._PROC_THUMB_BYTES <= W.THUMB_BUDGET and k_a not in m1._thumbs and k_c in m2._thumbs,
          f"bytes={W._PROC_THUMB_BYTES} budget={W.THUMB_BUDGET} m1={list(m1._thumbs)} m2={list(m2._thumbs)}")
finally:
    W.THUMB_BUDGET = orig_budget
    W._PROC_THUMBS.clear()
    W._PROC_THUMB_BYTES = 0
    m1._thumbs.clear()
    m2._thumbs.clear()

# Perf P1-22: active jobs guard on run.to_unit and QUIT
jp = EW.jobs_path()
os.makedirs(os.path.dirname(jp), exist_ok=True)
json.dump({"pid": os.getpid(), "jobs": 1}, open(jp, "w"))
try:
    check("Perf P1-22 exwire.active_jobs reads active job count for live pid",
          EW.active_jobs() == 1)
    check("Perf P1-22 run.to_unit refuses unit restart while file jobs are active",
          RN.to_unit(["--background"]) is True)
    E.JOBS.append(object())
    try:
        res_q = E.command({}, type("FakeSrv", (), {})(), "QUIT")
        check("Perf P1-22 Explorer QUIT refuses while JOBS non-empty unless force",
              isinstance(res_q, str) and res_q.startswith("ERR "))
    finally:
        E.JOBS.clear()
finally:
    try:
        os.unlink(jp)
    except OSError:
        pass

# Perf P1-22: fmproxy delivers exact-once via exwire.deliver without double send on ERR
deliver_calls = []
orig_deliver = EW.deliver
EW.deliver = lambda msg, **kw: (deliver_calls.append(msg), "ERR busy")[1]
try:
    rc_fm = FM.explorer("OPEN\t/tmp")
    check("Perf P1-22 fmproxy.explorer uses exact-once exwire.deliver without retry duplicate",
          len(deliver_calls) == 1 and rc_fm is False,
          f"calls={deliver_calls!r} rc={rc_fm!r}")
finally:
    EW.deliver = orig_deliver

# Perf P1-21: _on_dir_changed marks hidden tab dirty and skips immediate reload during fullscreen
pane = win.pane
pane.reload_timer.stop()
pane._dirty_reload = False
orig_hook2 = core._FULLSCREEN_HOOK
try:
    core._FULLSCREEN_HOOK = lambda: True
    reloads = []
    orig_rel = win.reload
    win.reload = lambda *a, **k: reloads.append(1)
    win._on_dir_changed(pane)
    check("Perf P1-21 watcher defers reload during active fullscreen",
          pane._dirty_reload and not pane.reload_timer.isActive() and not reloads,
          f"dirty={pane._dirty_reload} active={pane.reload_timer.isActive()} reloads={reloads!r}")

    # Also verify _auto_reload defers if timer was armed prior to fullscreen, then _flush_dirty_reloads re-arms
    pane._dirty_reload = False
    win._in(pane, win._auto_reload)
    deferred_ok = pane._dirty_reload and not reloads
    core._FULLSCREEN_HOOK = lambda: False
    win._flush_dirty_reloads()
    flushed_ok = (not pane._dirty_reload) and pane.reload_timer.isActive()
    pane.reload_timer.stop()
    check("Wave C1c _auto_reload defers during fullscreen and _flush_dirty_reloads re-arms after",
          deferred_ok and flushed_ok,
          f"deferred={deferred_ok} flushed={flushed_ok}")
finally:
    core._FULLSCREEN_HOOK = orig_hook2
    win.reload = orig_rel

# Wave C1c: nfua_common.gameactive.is_game_in_front wiring + thumbnail worker pause/resume/cancel
from nfua_common import gameactive as _ga
gm_dir = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua", "gamemode")
os.makedirs(gm_dir, exist_ok=True)
gm_state = os.path.join(gm_dir, "state.json")
orig_hook3 = core._FULLSCREEN_HOOK
try:
    core._FULLSCREEN_HOOK = None
    _ga.clear_cache()
    check("Wave C1c gameactive baseline is False without Game Mode or X11 fullscreen",
          core.is_fullscreen_active() is False and core.is_gamemode_active() is False)
    with open(gm_state, "w", encoding="utf-8") as f:
        json.dump({"active": True, "since": time.time()}, f)
    _ga.clear_cache()
    check("Wave C1c core.is_fullscreen_active detects Game Mode via nfua_common.gameactive",
          core.is_fullscreen_active() is True and core.is_gamemode_active() is True)
    os.unlink(gm_state)
    _ga.clear_cache()
    check("Wave C1c core.is_fullscreen_active clears when Game Mode state file is removed",
          core.is_fullscreen_active() is False)

    # Thumbnail worker pauses while fullscreen/Game Mode is active, then resumes cleanly
    th_dir = os.path.join(d_p07, "thumb_pause_dir")
    os.makedirs(th_dir, exist_ok=True)
    th_img_path = os.path.join(th_dir, "sample.png")
    th_img = QImage(24, 24, QImage.Format.Format_ARGB32)
    th_img.fill(0xFF336699)
    th_img.save(th_img_path)

    th_flag = [True]
    core._FULLSCREEN_HOOK = lambda: th_flag[0]
    th_res = []
    t_th = threading.Thread(target=lambda: th_res.append(W._load_thumb(th_img_path)))
    t_th.start()
    time.sleep(0.15)
    th_paused = t_th.is_alive() and len(th_res) == 0
    th_flag[0] = False
    t_th.join(timeout=3.0)
    th_resumed = (not t_th.is_alive()) and len(th_res) == 1 and th_res[0] is not None and not th_res[0].isNull()
    check("Wave C1c _load_thumb pauses during fullscreen and resumes cleanly",
          th_paused and th_resumed, f"paused={th_paused} res={th_res!r}")

    # Folder thumbnail worker pauses and aborts cleanly on cancel_check while paused
    th_flag[0] = True
    f_cancel = [False]
    f_res = []
    t_ft = threading.Thread(target=lambda: f_res.append(W._load_folder_thumb(th_dir, cancel_check=lambda: f_cancel[0])))
    t_ft.start()
    time.sleep(0.15)
    ft_paused = t_ft.is_alive() and len(f_res) == 0
    f_cancel[0] = True
    t_ft.join(timeout=3.0)
    ft_cancelled = (not t_ft.is_alive()) and f_res == [None]
    check("Wave C1c _load_folder_thumb pauses during fullscreen and aborts on cancel_check",
          ft_paused and ft_cancelled, f"paused={ft_paused} res={f_res!r}")
finally:
    core._FULLSCREEN_HOOK = orig_hook3
    try:
        os.unlink(gm_state)
    except OSError:
        pass
    _ga.clear_cache()

win.close()
app.processEvents()
__import__("shutil").rmtree(SB, ignore_errors=True)

print(f"{COUNT} checks, errors {len(FAILS)} -> {'ALL OK' if not FAILS else 'SOME FAILED'}", flush=True)
os._exit(0 if not FAILS else 1)
