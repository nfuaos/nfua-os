"""R29 .AppImage out-of-the-box support tests (offscreen, throwaway HOME, sandboxed):
- Case-insensitive .AppImage / .appimage detection (non-dir, regular file, safe symlink checks)
- Non-executable .AppImage: native "Allow & Run AppImage" dialog with "Allow & Run" and "Cancel"
  (default/escape = Cancel); Cancel leaves mode untouched and does not launch; Allow & Run sets
  owner +x (mode | 0o100, never 0o777, group/other untouched) and launches detached
- Already-executable .AppImage: launches directly detached without prompting or calling gio open
- Address bar activation routes .AppImage through the same safe handler
- Automation gate refuses real external exec when no test hook is installed
- Error handling: noexec mount (statvfs ST_NOEXEC and runtime EACCES/PermissionError),
  chmod EROFS/EACCES, ENOEXEC, ENOENT/libfuse2, broken/unsafe symlinks, hostile filenames
    python3 tests/appimage_test.py        (exit 1 on failure; V=1 prints every check)"""
import errno
import json
import os
import pwd
import shutil
import stat
import subprocess
import sys

REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
for _env_k in ("DISPLAY", "WAYLAND_DISPLAY", "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER"):
    os.environ.pop(_env_k, None)
sys.path.insert(0, os.environ.get("NFUA_COMMON")
                or os.path.join(REAL_HOME, "Claude", "nfua-common"))
from nfua_common import automation
from nfua_common.testing import offscreen

MARKER_KEY = automation.prefixes()[0] + "TEST"

SB = offscreen.setup(app="nfua-explorer", scale="1", sandbox=True)
H = os.environ["HOME"]
FILES = os.path.join(H, "files")
OUTSIDE = os.path.join(SB, "outside")
os.makedirs(FILES, exist_ok=True)
os.makedirs(OUTSIDE, exist_ok=True)
os.makedirs(os.path.join(H, ".config/nfua/explorer"), exist_ok=True)
os.makedirs(os.path.join(H, ".local/share"), exist_ok=True)
os.makedirs(os.path.join(H, ".cache"), exist_ok=True)
CFGF = os.path.join(SB, "cfg.json")
json.dump({"pins": [FILES], "view": "details"}, open(CFGF, "w"))
os.environ.update(
    XDG_CONFIG_HOME=os.path.join(H, ".config"),
    XDG_DATA_HOME=os.path.join(H, ".local/share"),
    XDG_CACHE_HOME=os.path.join(H, ".cache"),
    NFUA_EXPLORER_CONFIG=CFGF,
    NFUA_EXPLORER_SERVER=os.path.join(SB, "server.sock"),
    NFUA_EXPLORER_FENCE=FILES,
)
sys.path.insert(0, ROOT)

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QMessageBox
import core
import explorer as EX
import look
import widgets as W

app = QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(W.STYLE)
core.init_async()
cfg = core.load_config()
EX.__dict__["CFG"] = cfg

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
        print(msg, flush=True)
        FAILS.append(msg)


def mkfile(path, data=b"#!/bin/sh\nexit 0\n", mode=0o644):
    with open(path, "wb") as f:
        f.write(data)
    os.chmod(path, mode)
    return path


def mode_of(path):
    return stat.S_IMODE(os.stat(path).st_mode)


w = EX.open_window(cfg, ("dir", FILES))
w.resize(900, 560)
app.processEvents()

# Intercept message boxes and core.open_file so nothing real runs
messages = []


def fake_message(self, title, text="", kind="warning", buttons=None, plain=False):
    messages.append((title, text, kind, plain))
    return QMessageBox.StandardButton.Ok


w.message = fake_message.__get__(w, EX.ExplorerWindow)

gio_opens = []
_orig_open_file = core.open_file


def fake_open_file(path, record=True):
    gio_opens.append(path)
    return True


core.open_file = fake_open_file

launches = []


def fake_spawn(args, cwd=None):
    launches.append((list(args), cwd))


core._APPIMAGE_SPAWN = fake_spawn


# ---------------------------------------------------------------------------
# 1. Detection: case-insensitive, non-dir, regular file & symlink safety
# ---------------------------------------------------------------------------
f_mixed = mkfile(os.path.join(FILES, "MyApp.AppImage"), b"X" * 12345, mode=0o640)
f_lower = mkfile(os.path.join(FILES, "tool.appimage"), b"Y" * 512, mode=0o744)
f_upper = mkfile(os.path.join(FILES, "UTIL.APPIMAGE"), b"Z" * 256, mode=0o755)
f_txt = mkfile(os.path.join(FILES, "readme.txt"), b"hello", mode=0o644)
f_bak = mkfile(os.path.join(FILES, "old.AppImage.bak"), b"old", mode=0o644)
f_dot = mkfile(os.path.join(FILES, ".appimage"), b"dot", mode=0o644)
d_fake = os.path.join(FILES, "Folder.AppImage")
os.makedirs(d_fake, exist_ok=True)
fifo_path = os.path.join(FILES, "pipe.AppImage")
os.mkfifo(fifo_path)

check("is_appimage_name matches .AppImage / .appimage / .APPIMAGE",
      core.is_appimage_name("MyApp.AppImage")
      and core.is_appimage_name("tool.appimage")
      and core.is_appimage_name("UTIL.APPIMAGE")
      and core.is_appimage_name("/some/path/Test.Appimage"))
check("is_appimage_name rejects non-AppImage names and bare .appimage",
      not core.is_appimage_name("readme.txt")
      and not core.is_appimage_name("old.AppImage.bak")
      and not core.is_appimage_name(".appimage")
      and not core.is_appimage_name("")
      and not core.is_appimage_name(None))

check("is_appimage True for regular .AppImage/.appimage/.APPIMAGE files",
      core.is_appimage(f_mixed) and core.is_appimage(f_lower) and core.is_appimage(f_upper))
check("is_appimage False for txt, bak, bare dotfile, directory, and FIFO",
      not core.is_appimage(f_txt)
      and not core.is_appimage(f_bak)
      and not core.is_appimage(f_dot)
      and not core.is_appimage(d_fake)
      and not core.is_appimage(fifo_path))

# Activating a directory named Folder.AppImage navigates into it (not prompt/launch)
messages.clear()
launches.clear()
w.open_entry(core.make_entry(d_fake))
app.processEvents()
check("activating Folder.AppImage navigates as a directory, never launches",
      w.loc == ("dir", d_fake) and not launches and not messages,
      (w.loc, launches, messages))
w.navigate(("dir", FILES))
app.processEvents()

# Symlink safety: broken link, non-AppImage target, fence escape, valid in-fence link
broken_link = os.path.join(FILES, "broken.AppImage")
os.symlink(os.path.join(FILES, "does_not_exist.AppImage"), broken_link)
real_sh = mkfile(os.path.join(FILES, "helper.sh"), b"#!/bin/sh\n", mode=0o644)
sneaky_link = os.path.join(FILES, "sneaky.AppImage")
os.symlink(real_sh, sneaky_link)
outside_ai = mkfile(os.path.join(OUTSIDE, "evil.AppImage"), b"X", mode=0o644)
escape_link = os.path.join(FILES, "escape.AppImage")
os.symlink(outside_ai, escape_link)
valid_link = os.path.join(FILES, "alias.AppImage")
os.symlink(f_mixed, valid_link)

check("broken symlink refused cleanly",
      not core.is_appimage(broken_link) and "missing" in core.resolve_appimage(broken_link)[1].lower(),
      core.resolve_appimage(broken_link))
check("symlink to non-AppImage refused cleanly",
      not core.is_appimage(sneaky_link) and "non-appimage" in core.resolve_appimage(sneaky_link)[1].lower(),
      core.resolve_appimage(sneaky_link))
check("symlink escaping fence refused cleanly",
      not core.is_appimage(escape_link) and "outside" in core.resolve_appimage(escape_link)[1].lower(),
      core.resolve_appimage(escape_link))
check("valid symlink to regular .AppImage inside fence resolves to real target",
      core.is_appimage(valid_link) and core.resolve_appimage(valid_link)[0] == os.path.realpath(f_mixed),
      core.resolve_appimage(valid_link))

# Activating sneaky symlink shows error and leaves helper.sh untouched
messages.clear()
launches.clear()
w.open_entry(core.make_entry(sneaky_link))
check("activating sneaky symlink shows error, does not chmod target or launch",
      bool(messages) and mode_of(real_sh) == 0o644 and not launches,
      (messages, oct(mode_of(real_sh)), launches))


# ---------------------------------------------------------------------------
# 2. Non-executable .AppImage: trust prompt dialog, Cancel & Allow & Run
# ---------------------------------------------------------------------------
info_mixed = core.appimage_info(f_mixed)
check("appimage_info reports non-executable regular file accurately",
      info_mixed["error"] == "" and info_mixed["executable"] is False
      and info_mixed["noexec"] is False and info_mixed["size"] == 12345
      and info_mixed["mode"] == 0o640, info_mixed)

# Inspect the actual built QMessageBox in both dark and light looks
for look_mode in ("dark", "light"):
    look.apply(look_mode)
    box, allow_btn, cancel_btn = w.build_appimage_prompt(f_mixed, info_mixed)
    check(f"prompt ({look_mode}): title, PlainText, path, size, Allow & Run + Cancel buttons, default=Cancel",
          box.windowTitle() == "Allow & Run AppImage"
          and box.textFormat() == Qt.TextFormat.PlainText
          and "Run MyApp.AppImage?" in box.text()
          and "sources you trust" in box.text()
          and f_mixed in box.text()
          and core.fmt_size(12345) in box.text()
          and allow_btn.text().replace("&&", "&") == "Allow & Run"
          and allow_btn.accessibleName() == "Allow & Run"
          and cancel_btn.text() == "Cancel"
          and box.defaultButton() is cancel_btn
          and box.escapeButton() is cancel_btn,
          (box.windowTitle(), box.text(), allow_btn.text(), cancel_btn.text()))
    box.deleteLater()
look.apply("dark")

# Valid symlink dialog also displays resolved Target path
info_link = core.appimage_info(valid_link)
box_l, _, _ = w.build_appimage_prompt(valid_link, info_link)
check("symlink prompt displays both Location and resolved Target",
      f"Location: {valid_link}" in box_l.text() and f"Target: {os.path.realpath(f_mixed)}" in box_l.text(),
      box_l.text())
box_l.deleteLater()

# Drive real QMessageBox via monkeypatched QMessageBox.exec clicking Cancel then Allow & Run
_orig_qmb_exec = QMessageBox.exec
prompt_seen = []


def run_with_click(button_label, fn):
    def _fake_exec(box):
        prompt_seen.append({
            "title": box.windowTitle(),
            "text": box.text(),
            "buttons": [b.text().replace("&&", "&") for b in box.buttons()],
            "default": box.defaultButton().text().replace("&&", "&") if box.defaultButton() else "",
        })
        for b in box.buttons():
            if b.text().replace("&&", "&") == button_label:
                b.click()
                break
        return 0

    QMessageBox.exec = _fake_exec
    try:
        return fn()
    finally:
        QMessageBox.exec = _orig_qmb_exec


# 2a. Clicking Cancel leaves file non-executable and does NOT launch
prompt_seen.clear()
launches.clear()
gio_opens.clear()
messages.clear()
res_cancel = run_with_click("Cancel", lambda: w.open_entry(core.make_entry(f_mixed)))
check("non-executable + Cancel: dialog opened with Allow & Run / Cancel (default Cancel)",
      len(prompt_seen) == 1
      and prompt_seen[0]["title"] == "Allow & Run AppImage"
      and "Allow & Run" in prompt_seen[0]["buttons"]
      and "Cancel" in prompt_seen[0]["buttons"]
      and prompt_seen[0]["default"] == "Cancel",
      prompt_seen)
check("non-executable + Cancel: mode unchanged (0o640), nothing launched, no gio open, no error",
      mode_of(f_mixed) == 0o640 and not launches and not gio_opens and not messages,
      (oct(mode_of(f_mixed)), launches, gio_opens, messages))

# 2b. Clicking Allow & Run sets ONLY owner +x (0o640 -> 0o740, never 0o777) and launches detached
prompt_seen.clear()
launches.clear()
gio_opens.clear()
messages.clear()
run_with_click("Allow & Run", lambda: w.open_entry(core.make_entry(f_mixed)))
check("non-executable + Allow & Run: dialog opened once", len(prompt_seen) == 1, prompt_seen)
check("non-executable + Allow & Run: mode becomes 0o740 (0o640 | 0o100, NOT 0o777)",
      mode_of(f_mixed) == 0o740 and mode_of(f_mixed) != 0o777,
      oct(mode_of(f_mixed)))
check("non-executable + Allow & Run: launched detached with real path and parent cwd, never gio open",
      launches == [([os.path.realpath(f_mixed)], os.path.dirname(os.path.realpath(f_mixed)))]
      and not gio_opens and not messages,
      (launches, gio_opens, messages))

# Verify other bit patterns preserve group/other bits cleanly: 0o644 -> 0o744, 0o600 -> 0o700
f_644 = mkfile(os.path.join(FILES, "m644.AppImage"), b"A", mode=0o644)
f_600 = mkfile(os.path.join(FILES, "m600.appimage"), b"B", mode=0o600)
ok1, e1 = core.make_appimage_executable(f_644)
ok2, e2 = core.make_appimage_executable(f_600)
check("make_appimage_executable preserves group/other bits (0o644->0o744, 0o600->0o700)",
      ok1 and not e1 and mode_of(f_644) == 0o744 and ok2 and not e2 and mode_of(f_600) == 0o700,
      (ok1, e1, oct(mode_of(f_644)), ok2, e2, oct(mode_of(f_600))))


# ---------------------------------------------------------------------------
# 3. Already-executable .AppImage launches directly without prompting
# ---------------------------------------------------------------------------
prompt_seen.clear()
launches.clear()
gio_opens.clear()
messages.clear()
run_with_click("Cancel", lambda: w.open_entry(core.make_entry(f_lower)))
check("already-executable .appimage launches directly without prompting or gio open",
      len(prompt_seen) == 0
      and launches == [([os.path.realpath(f_lower)], os.path.dirname(os.path.realpath(f_lower)))]
      and not gio_opens and not messages,
      (prompt_seen, launches, gio_opens, messages))

# Uppercase .APPIMAGE also launches directly
prompt_seen.clear()
launches.clear()
run_with_click("Cancel", lambda: w.open_entry(core.make_entry(f_upper)))
check("already-executable .APPIMAGE launches directly without prompting",
      len(prompt_seen) == 0
      and launches == [([os.path.realpath(f_upper)], os.path.dirname(os.path.realpath(f_upper)))],
      (prompt_seen, launches))

# Address bar path to .AppImage also routes through _open_appimage (not gio open)
launches.clear()
gio_opens.clear()
w.go_typed(f_lower)
check("address bar activation launches .AppImage via AppImage handler, not gio open",
      launches == [([os.path.realpath(f_lower)], os.path.dirname(os.path.realpath(f_lower)))]
      and not gio_opens,
      (launches, gio_opens))


# ---------------------------------------------------------------------------
# 4. Real Popen detached launch args & automation safety gate
# ---------------------------------------------------------------------------
core._APPIMAGE_SPAWN = None
popen_calls = []
_orig_popen = subprocess.Popen


def fake_popen(args, **kw):
    popen_calls.append((list(args), dict(kw)))
    return object()


subprocess.Popen = fake_popen
try:
    # 4a. With automation marker in env and no test spawn hook -> refused cleanly
    saved_env = {k: os.environ.pop(k) for k in list(os.environ) if automation.is_marker(k)}
    try:
        os.environ[MARKER_KEY] = "1"
        ok_auto, err_auto = core.launch_appimage(f_lower, record=False)
        check("automation gate refuses external AppImage exec when no hook is set (no duplicated 'session')",
              not ok_auto and "disabled" in err_auto.lower()
              and "session session" not in err_auto.lower() and not popen_calls,
              (ok_auto, err_auto, popen_calls))

        # 4b. Clean user environment -> calls subprocess.Popen detached cleanly
        os.environ.pop(MARKER_KEY, None)
        ok_pop, err_pop = core.launch_appimage(f_lower, record=False)
        check("real detached launch passes exact Popen args (DEVNULL, start_new_session, close_fds, cwd)",
              ok_pop and not err_pop and len(popen_calls) == 1
              and popen_calls[0][0] == [os.path.realpath(f_lower)]
              and popen_calls[0][1].get("cwd") == os.path.dirname(os.path.realpath(f_lower))
              and popen_calls[0][1].get("stdin") == subprocess.DEVNULL
              and popen_calls[0][1].get("stdout") == subprocess.DEVNULL
              and popen_calls[0][1].get("stderr") == subprocess.DEVNULL
              and popen_calls[0][1].get("start_new_session") is True
              and popen_calls[0][1].get("close_fds") is True,
              (ok_pop, err_pop, popen_calls))
    finally:
        os.environ.pop(MARKER_KEY, None)
        os.environ.update(saved_env)
finally:
    subprocess.Popen = _orig_popen
    core._APPIMAGE_SPAWN = fake_spawn


# ---------------------------------------------------------------------------
# 5. Error handling: noexec mount, fchmod failure, EACCES/ENOEXEC/ENOENT, hostile names
# ---------------------------------------------------------------------------
# 5a. noexec mount reported by fstatvfs (ST_NOEXEC)
_orig_fstatvfs = os.fstatvfs


class _NoExecVfs:
    f_flag = getattr(os, "ST_NOEXEC", 8)


f_noexec = mkfile(os.path.join(FILES, "mounted_noexec.AppImage"), b"N", mode=0o644)
os.fstatvfs = lambda _fd: _NoExecVfs()
try:
    prompt_seen.clear()
    launches.clear()
    messages.clear()
    w.open_entry(core.make_entry(f_noexec))
    check("noexec mount (fstatvfs ST_NOEXEC): refuses immediately with friendly noexec error, no prompt/chmod/launch",
          len(prompt_seen) == 0 and not launches and mode_of(f_noexec) == 0o644
          and len(messages) == 1 and "noexec" in messages[0][1].lower()
          and messages[0][2] == "error" and messages[0][3] is True,
          (prompt_seen, launches, oct(mode_of(f_noexec)), messages))
finally:
    os.fstatvfs = _orig_fstatvfs

# 5b. fchmod failure: EROFS (read-only filesystem) and EACCES (also proves fchmod is used, not os.chmod)
_orig_fchmod = os.fchmod
f_ro = mkfile(os.path.join(FILES, "readonly.AppImage"), b"R", mode=0o644)


def fail_erofs(_fd, _m):
    raise OSError(errno.EROFS, "Read-only file system")


os.fchmod = fail_erofs
try:
    launches.clear()
    messages.clear()
    run_with_click("Allow & Run", lambda: w.open_entry(core.make_entry(f_ro)))
    check("fchmod EROFS: shows clear read-only error without crashing or launching",
          not launches and len(messages) == 1 and "read-only" in messages[0][1].lower()
          and messages[0][2] == "error" and messages[0][3] is True,
          (launches, messages))
finally:
    os.fchmod = _orig_fchmod


def fail_perm(_fd, _m):
    raise PermissionError(errno.EACCES, "Permission denied")


os.fchmod = fail_perm
try:
    launches.clear()
    messages.clear()
    run_with_click("Allow & Run", lambda: w.open_entry(core.make_entry(f_ro)))
    check("fchmod PermissionError: shows clear permission error without crashing or launching",
          not launches and len(messages) == 1 and "permission denied" in messages[0][1].lower()
          and messages[0][2] == "error" and messages[0][3] is True,
          (launches, messages))
finally:
    os.fchmod = _orig_fchmod

# 5c. Runtime exec failure with PermissionError / EACCES -> mentions noexec mount
def raise_eacces(_args, cwd=None):
    raise PermissionError(errno.EACCES, "Permission denied")


core._APPIMAGE_SPAWN = raise_eacces
messages.clear()
w.open_entry(core.make_entry(f_lower))
check("exec PermissionError/EACCES: shows friendly error mentioning noexec mount without crashing",
      len(messages) == 1 and "noexec" in messages[0][1].lower()
      and messages[0][2] == "error" and messages[0][3] is True,
      messages)

# 5d. Runtime exec failure with ENOEXEC and ENOENT (missing loader / libfuse2)
core._APPIMAGE_SPAWN = lambda _a, cwd=None: (_ for _ in ()).throw(OSError(errno.ENOEXEC, "Exec format error"))
messages.clear()
w.open_entry(core.make_entry(f_lower))
check("exec ENOEXEC: shows friendly invalid-executable error without crashing",
      len(messages) == 1 and "not a valid executable" in messages[0][1].lower(),
      messages)

core._APPIMAGE_SPAWN = lambda _a, cwd=None: (_ for _ in ()).throw(OSError(errno.ENOENT, "No such file or directory"))
messages.clear()
w.open_entry(core.make_entry(f_lower))
check("exec ENOENT: shows friendly missing-loader / libfuse2 error without crashing",
      len(messages) == 1 and "libfuse2" in messages[0][1].lower(),
      messages)

# 5e. Hostile filename with HTML & shell metacharacters
core._APPIMAGE_SPAWN = fake_spawn
hostile = mkfile(os.path.join(FILES, "<b>App<i>$(touch pwn).AppImage"), b"H", mode=0o644)
prompt_seen.clear()
launches.clear()
messages.clear()
run_with_click("Allow & Run", lambda: w.open_entry(core.make_entry(hostile)))
check("hostile filename: PlainText prompt, exact argv list without shell, mode 0o744",
      len(prompt_seen) == 1 and "<b>App<i>$(touch pwn).AppImage" in prompt_seen[0]["text"]
      and mode_of(hostile) == 0o744
      and launches == [([os.path.realpath(hostile)], os.path.dirname(os.path.realpath(hostile)))]
      and not messages,
      (prompt_seen, oct(mode_of(hostile)), launches, messages))


# ---------------------------------------------------------------------------
# 6. Security regressions: TOCTOU swaps, O_NOFOLLOW/fchmod, automation chmod fence, PlainText errors
# ---------------------------------------------------------------------------
# 6a. Cross-prompt in-place inode swap refusal
f_swap = mkfile(os.path.join(FILES, "swap_inode.AppImage"), b"ORIG", mode=0o644)
orig_ino = os.stat(f_swap).st_ino


def run_with_swap_then_allow(path_to_swap, swap_fn):
    def _swap_exec(box):
        swap_fn()
        for b in box.buttons():
            if b.text().replace("&&", "&") == "Allow & Run":
                b.click()
                break
        return 0

    QMessageBox.exec = _swap_exec
    try:
        return w.open_entry(core.make_entry(path_to_swap))
    finally:
        QMessageBox.exec = _orig_qmb_exec


def _replace_inode():
    tmp_new = os.path.join(FILES, ".swap_new.tmp")
    mkfile(tmp_new, b"REPLACED_PAYLOAD", mode=0o644)
    os.replace(tmp_new, f_swap)


launches.clear()
messages.clear()
run_with_swap_then_allow(f_swap, _replace_inode)
check("TOCTOU cross-prompt inode swap: refuses chmod and launch, replaced file stays 0o644",
      os.stat(f_swap).st_ino != orig_ino and mode_of(f_swap) == 0o644
      and not launches and len(messages) == 1 and "replaced" in messages[0][1].lower(),
      (os.stat(f_swap).st_ino, orig_ino, oct(mode_of(f_swap)), launches, messages))

# 6b. Cross-prompt symlink target swap refusal
t_a = mkfile(os.path.join(FILES, "target_a.AppImage"), b"A", mode=0o644)
t_b = mkfile(os.path.join(FILES, "target_b.AppImage"), b"B", mode=0o644)
link_swap = os.path.join(FILES, "link_swap.AppImage")
os.symlink(t_a, link_swap)


def _repoint_link():
    os.unlink(link_swap)
    os.symlink(t_b, link_swap)


launches.clear()
messages.clear()
run_with_swap_then_allow(link_swap, _repoint_link)
check("TOCTOU cross-prompt symlink swap: refuses chmod and launch, neither target modified",
      mode_of(t_a) == 0o644 and mode_of(t_b) == 0o644 and not launches
      and len(messages) == 1 and "changed" in messages[0][1].lower(),
      (oct(mode_of(t_a)), oct(mode_of(t_b)), launches, messages))

# 6c. launch_appimage(expected=...) refuses stale inode before exec
st_l = os.stat(f_lower)
launches.clear()
ok_stale, err_stale = core.launch_appimage(
    f_lower, record=False, expected=(os.path.realpath(f_lower), st_l.st_dev, st_l.st_ino + 999999)
)
check("launch_appimage refuses stale expected inode without launching",
      not ok_stale and "replaced" in err_stale.lower() and not launches,
      (ok_stale, err_stale, launches))

# 6d. O_NOFOLLOW / ELOOP symlink swap right at os.open refuses cleanly without os.chmod or launch
f_eloop = mkfile(os.path.join(FILES, "eloop_test.AppImage"), b"E", mode=0o644)
_orig_open = os.open
_orig_chmod_guard = os.chmod
chmod_called = []
os.chmod = lambda *a, **k: chmod_called.append((a, k))


def fake_open_eloop(path, flags, *a, **k):
    if flags & getattr(os, "O_NOFOLLOW", 0):
        raise OSError(errno.ELOOP, "Too many levels of symbolic links")
    return _orig_open(path, flags, *a, **k)


os.open = fake_open_eloop
try:
    ok_el1, err_el1 = core.make_appimage_executable(f_eloop)
    ok_el2, err_el2 = core.launch_appimage(f_lower, record=False)
    check("O_NOFOLLOW ELOOP swap: make_appimage_executable and launch_appimage refuse cleanly without os.chmod",
          not ok_el1 and "symbolic link" in err_el1.lower()
          and not ok_el2 and "symbolic link" in err_el2.lower()
          and not chmod_called,
          (ok_el1, err_el1, ok_el2, err_el2, chmod_called))
finally:
    os.open = _orig_open
    os.chmod = _orig_chmod_guard

# 6e. _automation_blocks_chmod refuses real-HOME targets even under throwaway HOME without FENCE
saved_markers = {k: os.environ.pop(k) for k in list(os.environ) if automation.is_marker(k)}
saved_fence = os.environ.pop("NFUA_EXPLORER_FENCE", None)
saved_home = os.environ.get("HOME")
try:
    os.environ[MARKER_KEY] = "1"
    real_home_target = os.path.join(REAL_HOME, "Downloads", "untrusted.AppImage")
    tmp_target = "/tmp/outside_home.AppImage"
    sandbox_target = os.path.join(FILES, "inside_sandbox.AppImage")
    check("_automation_blocks_chmod refuses real-HOME target under throwaway HOME without FENCE",
          core._automation_blocks_chmod(real_home_target) is True,
          (os.environ.get("HOME"), REAL_HOME, real_home_target))
    check("_automation_blocks_chmod refuses /tmp target outside throwaway HOME without FENCE",
          core._automation_blocks_chmod(tmp_target) is True, tmp_target)
    check("_automation_blocks_chmod allows target strictly inside throwaway HOME",
          core._automation_blocks_chmod(sandbox_target) is False, sandbox_target)
    # When HOME == REAL_HOME and no FENCE, even a file inside HOME is refused (no duplicated 'session')
    os.environ["HOME"] = REAL_HOME
    ok_blk, err_blk = core.make_appimage_executable(f_eloop)
    check("make_appimage_executable under automation + real HOME (no FENCE) refuses cleanly",
          core._automation_blocks_chmod(real_home_target) is True
          and not ok_blk and "disabled" in err_blk.lower()
          and "session session" not in err_blk.lower(),
          (ok_blk, err_blk))
finally:
    os.environ.pop(MARKER_KEY, None)
    if saved_home is not None:
        os.environ["HOME"] = saved_home
    if saved_fence is not None:
        os.environ["NFUA_EXPLORER_FENCE"] = saved_fence
    os.environ.update(saved_markers)

# 6f. Real ExplorerWindow.message(..., plain=True) renders hostile AppImage error as PlainText
real_error_boxes = []
w.message = EX.ExplorerWindow.message.__get__(w, EX.ExplorerWindow)


def capture_error_box(box):
    real_error_boxes.append({
        "title": box.windowTitle(),
        "text": box.text(),
        "format": box.textFormat(),
    })
    return int(QMessageBox.StandardButton.Ok)


QMessageBox.exec = capture_error_box
try:
    html_link = os.path.join(FILES, '<b><a href="example">x.AppImage')
    os.symlink(os.path.join(FILES, "missing_target.AppImage"), html_link)
    w.open_entry(core.make_entry(html_link))
    check("AppImage error dialog uses Qt.TextFormat.PlainText for hostile HTML filename",
          len(real_error_boxes) == 1
          and real_error_boxes[0]["format"] == Qt.TextFormat.PlainText
          and '<b><a href="example">x.AppImage' in real_error_boxes[0]["text"],
          real_error_boxes)
finally:
    QMessageBox.exec = _orig_qmb_exec
    w.message = fake_message.__get__(w, EX.ExplorerWindow)

# Cleanup
core.open_file = _orig_open_file
core._APPIMAGE_SPAWN = None
for win in list(EX.WINDOWS):
    win.close()
app.processEvents()
shutil.rmtree(SB, ignore_errors=True)

print(f"{COUNT} checks, {len(FAILS)} failed -> {'ALL OK' if not FAILS else 'SOME FAILED'}", flush=True)
os._exit(0 if not FAILS else 1)
