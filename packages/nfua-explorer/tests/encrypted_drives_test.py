"""R10 tests: Show & Unlock Encrypted Drives (BitLocker / LUKS) in This PC.

Uses fake `lsblk`, fake `cryptsetup bitlkDump`, and mock unlock backends only — NEVER invokes real
UDisks2, real polkit, or real sudo.
Covers:
- Detection of locked BitLocker (standard + clear-key) and LUKS partitions (>= 64 MB) in core.py
- Skipping tiny (< 64 MB) partitions and skipping already-unlocked containers (ZERO duplicate entry!)
- Locked drives do not pollute cfg["letters"] or letter_table
- Padlock drive icon compositing (distinct from unlocked drive icon) & This PC tile subtitles
- 48-digit BitLocker recovery key validation (with/without hyphens) & clear-key bitlkDump parsing
- UnlockDriveDialog: clear-key BitLocker (no key needed + manage-bde note), 48-digit BitLocker
  (defaults Read-Only), LUKS (masked passphrase + Show/Hide + defaults Read-Write), collapsible
  brand-clean "How to unlock this drive" guide, error display
- Strict nfua_common.automation gate refusal (never touches UDisks2/polkit in agent sessions)
- ExplorerWindow double-click, right-click menu, Drive Tools tab, Properties dialog, navigation
- Hidden Xvfb (:100+) real GUI smoke check via nfua_common.testing.hidden
    python3 tests/encrypted_drives_test.py     (exit 1 on failure; V=1 prints every check)
"""
import json
import os
import pwd
import re
import shutil
import stat
import subprocess
import sys
import time

REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.environ.get("NFUA_COMMON") or os.path.join(REAL_HOME, "Claude", "nfua-common")
sys.path.insert(0, LIB)
sys.path.insert(0, ROOT)

# Hidden Xvfb inner mode (invoked by the bottom check via nfua_common.testing.hidden)
if "--hidden-inner" in sys.argv:
    from PyQt6.QtWidgets import QApplication
    import core, encrypted_drives as ED, look
    app = QApplication([])
    core.init_async()
    drive_bit = {
        "key": "uuid-bit-1", "label": "Work OS", "name": "Work OS", "dev": "/dev/nvme0n1p3",
        "kind": "fixed", "fstype": "BitLocker", "total": int(378.6 * 1024**3), "free": None,
        "mount": None, "mounted": False, "network": False,
        "encrypted": True, "locked": True, "enc_type": "bitlocker", "clear_key": True,
    }
    look.apply("dark", app)
    dlg = ED.UnlockDriveDialog(drive_bit, fmt_size_fn=core.fmt_size, icon_fn=core.icon)
    dlg.show()
    app.processEvents()
    dlg.guide_btn.click()
    app.processEvents()
    sz_exp = (dlg.width(), dlg.height())
    pm_dark = dlg.grab().toImage()
    look.apply("light", app)
    app.processEvents()
    pm_light = dlg.grab().toImage()
    dlg.close()
    assert sz_exp[0] <= 1366 and sz_exp[1] <= 768, sz_exp
    assert not pm_dark.isNull() and pm_dark != pm_light
    print("HIDDEN_R10_OK", sz_exp, flush=True)
    sys.exit(0)

from nfua_common.testing import offscreen, hidden  # noqa: E402
SB = offscreen.setup(app="nfua-explorer", scale="1", sandbox=True)
H = os.environ["HOME"]
os.makedirs(H + "/.config/nfua/explorer", exist_ok=True)
os.makedirs(H + "/.local/share", exist_ok=True)
os.makedirs(H + "/.cache", exist_ok=True)
BIN_DIR = os.path.join(SB, "bin")
MNT_UNLOCKED = os.path.join(SB, "mnt_unlocked")
MNT_LUKS_EXISTING = os.path.join(SB, "mnt_luks_existing")
for d in (BIN_DIR, MNT_UNLOCKED, MNT_LUKS_EXISTING):
    os.makedirs(d, exist_ok=True)
open(os.path.join(MNT_UNLOCKED, "unlocked_file.txt"), "w").write("hello")

CFGF = os.path.join(SB, "cfg.json")
json.dump({"pins": [H], "view": "details"}, open(CFGF, "w"))
os.environ.update(
    XDG_CONFIG_HOME=H + "/.config",
    XDG_DATA_HOME=H + "/.local/share",
    XDG_CACHE_HOME=H + "/.cache",
    NFUA_EXPLORER_CONFIG=CFGF,
    NFUA_EXPLORER_SERVER=os.path.join(SB, "server.sock"),
    PATH=BIN_DIR + ":" + os.environ.get("PATH", ""),
)

from PyQt6.QtCore import QPoint  # noqa: E402
from PyQt6.QtWidgets import QApplication, QLineEdit, QMenu, QPushButton  # noqa: E402
import core  # noqa: E402
import encrypted_drives as ED  # noqa: E402
import explorer as X  # noqa: E402
import look  # noqa: E402
import widgets as W  # noqa: E402

app = QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(W.STYLE)
core.init_async()
W.THUMB_DIR = os.path.join(SB, "thumbs")

ok = True
count = 0
failed = []


def check(name, cond, detail=""):
    global ok, count
    ok &= bool(cond)
    count += 1
    if not cond:
        failed.append(name)
    if not cond or os.environ.get("V"):
        print("PASS" if cond else "FAIL", name, "" if cond else repr(detail)[:500], flush=True)


def pump(sec=0.2, cond=None):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
        if cond and cond():
            break


def write_script(path, body):
    with open(path, "w", encoding="utf-8") as f:
        f.write("#!/usr/bin/env python3\n" + body)
    os.chmod(path, stat.S_IRWXU)
    return path


# ---------------------------------------------------------------------------
# 1. Detection via fake lsblk + fake cryptsetup bitlkDump
# ---------------------------------------------------------------------------
FAKE_LSBLK_DATA = {
    "blockdevices": [
        {
            "name": "nvme0n1", "path": "/dev/nvme0n1", "label": None, "fstype": None,
            "size": 1000 * 1024**3, "mountpoints": [None], "rm": False,
            "parttype": None, "type": "disk", "uuid": None, "tran": "nvme",
            "children": [
                # Active OS root
                {
                    "name": "nvme0n1p1", "path": "/dev/nvme0n1p1", "label": "System",
                    "fstype": "ext4", "size": 500 * 1024**3, "mountpoints": ["/"],
                    "rm": False, "parttype": "0fc63daf-8483-4772-8e79-3d69d8477de4",
                    "type": "part", "uuid": "uuid-root", "tran": None,
                },
                # Locked BitLocker (standard 48-digit recovery key)
                {
                    "name": "nvme0n1p2", "path": "/dev/nvme0n1p2", "label": "DataVault",
                    "fstype": "BitLocker", "size": int(378.6 * 1024**3), "mountpoints": [None],
                    "rm": False, "parttype": "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7",
                    "type": "part", "uuid": "uuid-bit-std", "tran": None,
                },
                # Locked BitLocker (clear-key / waiting for activation)
                {
                    "name": "nvme0n1p3", "path": "/dev/nvme0n1p3", "label": None,
                    "fstype": "BitLocker", "size": 250 * 1024**3, "mountpoints": [None],
                    "rm": False, "parttype": "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7",
                    "type": "part", "uuid": "uuid-bit-clear", "tran": None,
                },
                # Tiny BitLocker (< 64 MB) -> must be skipped
                {
                    "name": "nvme0n1p4", "path": "/dev/nvme0n1p4", "label": "Tiny",
                    "fstype": "BitLocker", "size": 32 * 1024**2, "mountpoints": [None],
                    "rm": False, "parttype": "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7",
                    "type": "part", "uuid": "uuid-bit-tiny", "tran": None,
                },
                # Already-unlocked LUKS partition -> locked container MUST NOT duplicate!
                {
                    "name": "nvme0n1p5", "path": "/dev/nvme0n1p5", "label": "OpenLuksOuter",
                    "fstype": "crypto_LUKS", "size": 120 * 1024**3, "mountpoints": [None],
                    "rm": False, "parttype": "0fc63daf-8483-4772-8e79-3d69d8477de4",
                    "type": "part", "uuid": "uuid-luks-open-outer", "tran": None,
                    "children": [
                        {
                            "name": "luks-open", "path": "/dev/mapper/luks-open", "label": "UnlockedData",
                            "fstype": "ext4", "size": 120 * 1024**3, "mountpoints": [MNT_LUKS_EXISTING],
                            "rm": False, "parttype": None, "type": "crypt",
                            "uuid": "uuid-luks-open-inner", "tran": None,
                        }
                    ],
                },
            ],
        },
        # Locked USB LUKS stick
        {
            "name": "sdb", "path": "/dev/sdb", "label": None, "fstype": None,
            "size": 64 * 1024**3, "mountpoints": [None], "rm": True,
            "parttype": None, "type": "disk", "uuid": None, "tran": "usb",
            "children": [
                {
                    "name": "sdb1", "path": "/dev/sdb1", "label": "SecureUSB",
                    "fstype": "crypto_LUKS", "size": 64 * 1024**3, "mountpoints": [None],
                    "rm": True, "parttype": "0fc63daf-8483-4772-8e79-3d69d8477de4",
                    "type": "part", "uuid": "uuid-usb-luks", "tran": None,
                }
            ],
        },
    ]
}

LSBLK_JSON = os.path.join(SB, "lsblk.json")
json.dump(FAKE_LSBLK_DATA, open(LSBLK_JSON, "w"))
write_script(os.path.join(BIN_DIR, "lsblk"), f"import sys\nsys.stdout.write(open({LSBLK_JSON!r}).read())\n")

CS_LOG = os.path.join(SB, "cryptsetup_calls.jsonl")
fake_cs = write_script(os.path.join(BIN_DIR, "cryptsetup"), f"""
import json, sys
with open({CS_LOG!r}, "a") as lf:
    lf.write(json.dumps(sys.argv[1:]) + "\\n")
if len(sys.argv) >= 4 and sys.argv[1] == "bitlkDump" and sys.argv[2] == "--":
    dev = sys.argv[3]
    if dev == "/dev/nvme0n1p3":
        print("Info for BITLK device /dev/nvme0n1p3.")
        print("Keyslots:")
        print("  0: VMK")
        print("        Protection type: Clear key")
        sys.exit(0)
    elif dev == "/dev/nvme0n1p2":
        print("Info for BITLK device /dev/nvme0n1p2.")
        print("Keyslots:")
        print("  0: VMK")
        print("        Protection type: Recovery passphrase")
        sys.exit(0)
sys.exit(1)
""")
os.environ["NFUA_CRYPTSETUP_BIN"] = fake_cs
ED.clear_probe_cache()

cfg = core.load_config()
X.__dict__["CFG"] = cfg
local, _net = core.list_drives(cfg)
by_dev = {d.get("dev"): d for d in local}

# P2: probe_bitlocker_clear_key passes '--' and caches per (dev, uuid) across repeated refreshes
cs_calls_before = len(open(CS_LOG).read().splitlines()) if os.path.isfile(CS_LOG) else 0
core.list_drives(cfg)
cs_calls_after = len(open(CS_LOG).read().splitlines()) if os.path.isfile(CS_LOG) else 0
cs_entries = [json.loads(ln) for ln in open(CS_LOG)] if os.path.isfile(CS_LOG) else []
check("P2: cryptsetup bitlkDump passes '--' before dev and caches across repeated drive refreshes",
      cs_calls_before == 2 and cs_calls_after == 2
      and all(c[:2] == ["bitlkDump", "--"] for c in cs_entries),
      (cs_calls_before, cs_calls_after, cs_entries))

check("locked BitLocker (standard) detected",
      "/dev/nvme0n1p2" in by_dev and by_dev["/dev/nvme0n1p2"]["locked"] is True
      and by_dev["/dev/nvme0n1p2"]["enc_type"] == "bitlocker"
      and by_dev["/dev/nvme0n1p2"]["clear_key"] is False
      and by_dev["/dev/nvme0n1p2"]["fstype"] == "BitLocker", by_dev.get("/dev/nvme0n1p2"))

check("locked BitLocker (clear-key) detected via bitlkDump probe",
      "/dev/nvme0n1p3" in by_dev and by_dev["/dev/nvme0n1p3"]["locked"] is True
      and by_dev["/dev/nvme0n1p3"]["clear_key"] is True, by_dev.get("/dev/nvme0n1p3"))

check("locked USB LUKS detected with kind='usb'",
      "/dev/sdb1" in by_dev and by_dev["/dev/sdb1"]["locked"] is True
      and by_dev["/dev/sdb1"]["enc_type"] == "luks"
      and by_dev["/dev/sdb1"]["kind"] == "usb", by_dev.get("/dev/sdb1"))

check("tiny encrypted partition (< 64 MB) skipped", "/dev/nvme0n1p4" not in by_dev, list(by_dev))

check("already-unlocked LUKS shows cleartext volume ONLY (zero duplicate locked entry)",
      "/dev/mapper/luks-open" in by_dev and not by_dev["/dev/mapper/luks-open"].get("locked")
      and "/dev/nvme0n1p5" not in by_dev, list(by_dev))

# Locked drives do not pollute cfg['letters'] or letter_table
lt = core.letter_table(cfg)
check("locked drives do not steal drive letters or pollute letter_table",
      not any(d["dev"] in ("/dev/nvme0n1p2", "/dev/nvme0n1p3", "/dev/sdb1") for d in lt["drives"])
      and "uuid-bit-std" not in cfg["letters"] and "uuid-usb-luks" not in cfg["letters"],
      (lt["drives"], cfg["letters"]))

# ---------------------------------------------------------------------------
# 2. Padlock icon & subtitle lines
# ---------------------------------------------------------------------------
d_bit_std = by_dev["/dev/nvme0n1p2"]
d_bit_clr = by_dev["/dev/nvme0n1p3"]
d_usb_luks = by_dev["/dev/sdb1"]

check("core.drive_icon_name returns padlock icons for locked fixed & USB drives",
      core.drive_icon_name(d_bit_std) == "drive_locked"
      and core.drive_icon_name(d_usb_luks) == "drive_usb_locked"
      and core.drive_icon_name(by_dev["/dev/nvme0n1p1"]) == "drive_os")

pm_plain = core.icon("drive").pixmap(48, 48).toImage()
pm_locked = core.icon("drive_locked").pixmap(48, 48).toImage()
pm_usb_locked = core.icon("drive_usb_locked").pixmap(48, 48).toImage()
check("padlock drive icon renders non-null and visibly overlays padlock onto base drive",
      not pm_locked.isNull() and not pm_usb_locked.isNull() and pm_locked != pm_plain)

s1, s2 = ED.subtitle_lines(d_bit_std, core.fmt_size)
c1, c2 = ED.subtitle_lines(d_bit_clr, core.fmt_size)
u1, u2 = ED.subtitle_lines(d_usb_luks, core.fmt_size)
check("This PC subtitles clearly show size + Encrypted (BitLocker/LUKS) + clear-key indicator",
      "Encrypted (BitLocker)" in s1 and "GB" in s1 and "Locked" in s2
      and "Clear key" in c2 and "Encrypted (LUKS)" in u1, ((s1, s2), (c1, c2), (u1, u2)))

# ---------------------------------------------------------------------------
# 3. 48-digit BitLocker recovery key normalization & bitlkDump parser
# ---------------------------------------------------------------------------
raw48 = "123456" * 8
fmt48, err48 = ED.normalize_bitlocker_key(raw48)
want48 = "-".join(["123456"] * 8)
check("normalize_bitlocker_key accepts 48 digits without hyphens and formats into 8x6 groups",
      err48 is None and fmt48 == want48, (fmt48, err48))

fmt48b, err48b = ED.normalize_bitlocker_key("  " + want48 + "  ")
check("normalize_bitlocker_key accepts 48 digits with hyphens and whitespace",
      err48b is None and fmt48b == want48, (fmt48b, err48b))

bad_keys = ("", "12345", "123456" * 7 + "12345A", "123456" * 9)
check("normalize_bitlocker_key rejects empty / wrong length / non-digits",
      all(ED.normalize_bitlocker_key(k)[0] is None for k in bad_keys))

check("parse_bitlk_dump distinguishes Clear key vs Recovery passphrase",
      ED.parse_bitlk_dump("Keyslots:\n  0: VMK\n    Protection type: Clear key\n")
      and not ED.parse_bitlk_dump("Keyslots:\n  0: VMK\n    Protection type: Recovery passphrase\n"))

# ---------------------------------------------------------------------------
# 4. Automation gate refusal (P0 #1: fail-closed + agent_in_tree check!)
# ---------------------------------------------------------------------------
from nfua_common import automation as _auto  # noqa: E402
marker_key = _auto.prefixes()[0] + "R10_GATE_TEST"
os.environ[marker_key] = "1"
try:
    ok_g, mp_g, msg_g = ED.unlock_and_mount("/dev/nvme0n1p2", "bitlocker", passphrase=raw48, read_only=True)
    check("automation gate refuses real unlock_and_mount in agent sessions (no UDisks2/polkit called)",
          ok_g is False and mp_g is None and "automated" in (msg_g or "").lower(), (ok_g, mp_g, msg_g))
finally:
    os.environ.pop(marker_key, None)

# P0 #1: fail closed on exception in automation guard, and check agent_in_tree when environ is None
_orig_in_env = _auto.in_environ
_orig_in_tree = _auto.agent_in_tree
try:
    _auto.in_environ = lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("boom"))
    check("P0 #1: automation_blocked fails closed (returns True) on exception",
          ED.automation_blocked() is True)
    _auto.in_environ = lambda *_a, **_k: False
    _auto.agent_in_tree = lambda *_a, **_k: 12345
    check("P0 #1: automation_blocked catches ancestor agent via agent_in_tree() even if env scrubbed",
          ED.automation_blocked() is True)
    _auto.agent_in_tree = lambda *_a, **_k: None
    check("P0 #1: automation_blocked returns False only when both env and tree are clean",
          ED.automation_blocked() is False)
finally:
    _auto.in_environ = _orig_in_env
    _auto.agent_in_tree = _orig_in_tree

# ---------------------------------------------------------------------------
# 4b. P0 #2: Zero-disk _udisksctl_unlock_and_mount fallback tests
# ---------------------------------------------------------------------------
UCTL_LOG = os.path.join(SB, "udisksctl_calls.jsonl")
fake_uctl = write_script(os.path.join(BIN_DIR, "fake_udisksctl"), f"""
import json, os, sys
args = sys.argv[1:]
stdin_data = sys.stdin.read() if not sys.stdin.isatty() else None
with open({UCTL_LOG!r}, "a") as lf:
    lf.write(json.dumps({{"args": args, "stdin": stdin_data}}) + "\\n")
if args[0] == "unlock":
    assert "--key-file" in args and args[args.index("--key-file") + 1] == "/dev/stdin", args
    print("Unlocked /dev/nvme0n1p2 as /dev/dm-9.")
    sys.exit(0)
if args[0] == "mount":
    # Simulate hibernation failure when mounting read-write; succeed when -o ro is passed
    if "-o" in args and "ro" in args:
        print("Mounted /dev/dm-9 at {MNT_UNLOCKED}.")
        sys.exit(0)
    if os.environ.get("SIMULATE_HIBERNATE") == "1":
        sys.stderr.write("Error mounting /dev/dm-9: NTFS partition is hibernated, refused to mount.\\n")
        sys.exit(1)
    print("Mounted /dev/dm-9 at {MNT_UNLOCKED}.")
    sys.exit(0)
sys.exit(1)
""")

# 4b-1: 48-digit BitLocker key via /dev/stdin, zero secret in argv
ok_u1, mp_u1, note_u1 = ED._udisksctl_unlock_and_mount(
    "/dev/nvme0n1p2", want48, read_only=True, udisksctl_bin=fake_uctl
)
u_calls = [json.loads(ln) for ln in open(UCTL_LOG)]
check("P0 #2: udisksctl fallback passes 48-digit key via /dev/stdin (zero disk, zero secret in argv)",
      ok_u1 and mp_u1 == MNT_UNLOCKED and note_u1 is None
      and u_calls[0]["stdin"] == want48
      and want48 not in " ".join(u_calls[0]["args"])
      and "--read-only" in u_calls[0]["args"]
      and "-o" in u_calls[1]["args"] and "ro" in u_calls[1]["args"],
      (ok_u1, mp_u1, u_calls[:2]))

# 4b-2: Clear-key '' passed cleanly via --key-file /dev/stdin (no TTY hang)
ok_u2, mp_u2, note_u2 = ED._udisksctl_unlock_and_mount(
    "/dev/nvme0n1p3", "", read_only=True, udisksctl_bin=fake_uctl
)
u_calls = [json.loads(ln) for ln in open(UCTL_LOG)]
check("P0 #2: udisksctl fallback passes clear-key '' via --key-file /dev/stdin without hanging",
      ok_u2 and mp_u2 == MNT_UNLOCKED and u_calls[2]["stdin"] == ""
      and "--key-file" in u_calls[2]["args"],
      (ok_u2, mp_u2, u_calls[2]))

# 4b-3: Hibernation error on RW mount automatically retries with -o ro + notice
os.environ["SIMULATE_HIBERNATE"] = "1"
try:
    ok_u3, mp_u3, note_u3 = ED._udisksctl_unlock_and_mount(
        "/dev/nvme0n1p2", want48, read_only=False, udisksctl_bin=fake_uctl
    )
finally:
    os.environ.pop("SIMULATE_HIBERNATE", None)
u_calls = [json.loads(ln) for ln in open(UCTL_LOG)]
check("P0 #2: udisksctl fallback retries mount -o ro on hibernation error with notice",
      ok_u3 and mp_u3 == MNT_UNLOCKED and "read-only" in (note_u3 or "").lower()
      and "-o" in u_calls[-1]["args"] and "ro" in u_calls[-1]["args"],
      (ok_u3, mp_u3, note_u3, u_calls[-2:]))

# ---------------------------------------------------------------------------
# 5. UnlockDriveDialog tests (Clear-key BitLocker, 48-digit BitLocker, LUKS, Guide)
# ---------------------------------------------------------------------------
calls = []


def mock_backend(dev, enc, key, ro, ck):
    calls.append((dev, enc, key, ro, ck))
    if key == "wrongpass":
        return False, None, "Could not unlock the drive. Check your passphrase."
    return True, MNT_UNLOCKED, None


# 5a. Clear-key BitLocker
dlg_clr = ED.UnlockDriveDialog(d_bit_clr, backend=mock_backend, fmt_size_fn=core.fmt_size, icon_fn=core.icon)
check("clear-key BitLocker dialog: banner shown, no-key checked, Read-Only default",
      dlg_clr.clear_key_banner is not None and dlg_clr.is_clear_key_selected()
      and dlg_clr.is_read_only() and not dlg_clr.key_edit.isVisible())
dlg_clr.start_unlock()
pump(2.0, cond=lambda: dlg_clr.mount_path is not None)
check("clear-key BitLocker unlock sends empty passphrase + read_only=True + clear_key=True",
      dlg_clr.mount_path == MNT_UNLOCKED
      and calls[-1] == ("/dev/nvme0n1p3", "bitlocker", "", True, True), (dlg_clr.mount_path, calls))

# 5b. Standard 48-digit BitLocker
dlg_std = ED.UnlockDriveDialog(d_bit_std, backend=mock_backend, fmt_size_fn=core.fmt_size, icon_fn=core.icon)
check("standard BitLocker dialog: Read-Only checked by default, key input visible",
      dlg_std.is_read_only() and not dlg_std.is_clear_key_selected())
dlg_std.key_edit.setText("12345")
dlg_std.start_unlock()
check("standard BitLocker rejects short key inline without calling backend",
      "48 digits" in dlg_std.err_lbl.text() and len(calls) == 1, (dlg_std.err_lbl.text(), len(calls)))
dlg_std.key_edit.setText(raw48)
dlg_std.rb_rw.setChecked(True)
dlg_std.start_unlock()
pump(2.0, cond=lambda: dlg_std.mount_path is not None)
check("standard BitLocker formats 48-digit key with hyphens and passes read_only=False when chosen",
      dlg_std.mount_path == MNT_UNLOCKED
      and calls[-1] == ("/dev/nvme0n1p2", "bitlocker", want48, False, False), (dlg_std.mount_path, calls))

# 5c. LUKS dialog (masked + Show/Hide + Read-Write default + error handling)
dlg_luks = ED.UnlockDriveDialog(d_usb_luks, backend=mock_backend, fmt_size_fn=core.fmt_size, icon_fn=core.icon)
check("LUKS dialog: masked passphrase, Read-Write default",
      dlg_luks.pass_edit.echoMode() == QLineEdit.EchoMode.Password and not dlg_luks.is_read_only())
dlg_luks.btn_show_pass.setChecked(True)
check("LUKS Show/Hide toggle switches echoMode cleanly",
      dlg_luks.pass_edit.echoMode() == QLineEdit.EchoMode.Normal and dlg_luks.btn_show_pass.text() == "Hide")
dlg_luks.btn_show_pass.setChecked(False)
dlg_luks.pass_edit.setText("wrongpass")
dlg_luks.start_unlock()
pump(2.0, cond=lambda: bool(dlg_luks.err_lbl.text()))
check("LUKS failed unlock displays error and keeps dialog open",
      "Check your passphrase" in dlg_luks.err_lbl.text() and dlg_luks.mount_path is None, dlg_luks.err_lbl.text())
dlg_luks.pass_edit.setText("correct-horse-battery")
dlg_luks.start_unlock()
pump(2.0, cond=lambda: dlg_luks.mount_path is not None)
check("LUKS valid passphrase unlocks cleanly and clears secret fields + worker passphrase",
      dlg_luks.mount_path == MNT_UNLOCKED
      and calls[-1] == ("/dev/sdb1", "luks", "correct-horse-battery", False, False)
      and dlg_luks.pass_edit.text() == ""
      and dlg_luks._worker.passphrase == "",
      (dlg_luks.mount_path, calls, dlg_luks.pass_edit.text(), dlg_luks._worker.passphrase))

# 5c-2. P0 #3: Closing/rejecting UnlockDriveDialog while worker is blocked detaches safely (no QThread SIGABRT!)
import threading as _th
gate_ev = _th.Event()


def blocking_backend(dev, enc, key, ro, ck):
    gate_ev.wait(timeout=3.0)
    return False, None, "cancelled"


dlg_blk = ED.UnlockDriveDialog(d_usb_luks, backend=blocking_backend, fmt_size_fn=core.fmt_size, icon_fn=core.icon)
dlg_blk.pass_edit.setText("ephemeral-secret")
dlg_blk.start_unlock()
pump(0.1)
dlg_blk.reject()
cleared_on_reject = (dlg_blk.pass_edit.text() == "")
detached_count = len(ED._DETACHED_WORKERS)
dlg_blk.deleteLater()
pump(0.1)
gate_ev.set()
pump(2.0, cond=lambda: not ED._DETACHED_WORKERS)
check("P0 #3: reject() clears secrets, detaches still-running worker cleanly (zero QThread SIGABRT), and frees on finish",
      cleared_on_reject and detached_count >= 1 and not ED._DETACHED_WORKERS,
      (cleared_on_reject, detached_count, len(ED._DETACHED_WORKERS)))

# 5d. Built-in collapsible guide & 100% brand-clean verification
dlg_std.show()
pump(0.1)
check("collapsible guide starts hidden and expands on click",
      not dlg_std.guide_scroll.isVisible())
dlg_std.guide_btn.click()
pump(0.1)
guide_text = "\n".join(lbl.text() for lbl in dlg_std.guide_labels)
BANNED = re.compile(r"\b(" + "|".join(("Win" + "dows", "Micro" + "soft", "Seg" + "oe", "Win" + "11", "Win" + "10")) + r")\b", re.I)
check("guide expands, has clear-key/manage-bde/Option A/Option B/LUKS, and 0 brand hits",
      dlg_std.guide_scroll.isVisible()
      and "manage-bde -off C:" in guide_text
      and "Option A" in guide_text and "Option B" in guide_text and "LUKS" in guide_text
      and not BANNED.search(guide_text), guide_text)
dlg_std.close()

# ---------------------------------------------------------------------------
# 6. ExplorerWindow integration: This PC, context menu, Drive Tools, Properties, unlock -> navigate
# ---------------------------------------------------------------------------
shown_menus = []
_orig_exec = QMenu.exec
QMenu.exec = lambda self, *a: shown_menus.append([act.text() for act in self.actions()])

w = X.open_window(cfg, X.PC)
w.resize(1100, 650)
w.show()
w._refreshing = False
w.refresh_drives(force=True)
pump(1.0)

# Paint This PC in both dark and light modes with locked drives present
for m in ("dark", "light"):
    look.apply(m, app)
    pump(0.1)
    img = w.pc.canvas.grab().toImage()
    check("This PC canvas paints locked BitLocker & LUKS tiles cleanly in %s mode" % m, not img.isNull())
look.apply("dark", app)

# Right-click menu on locked drive
shown_menus.clear()
w._pc_context(d_bit_std, QPoint(100, 100))
ctx = shown_menus[-1] if shown_menus else []
check("locked drive context menu offers Unlock Drive... and Properties (no Mount/Eject/Paste)",
      "Unlock Drive..." in ctx and "Properties" in ctx
      and "Mount" not in ctx and "Eject" not in ctx and "Paste" not in ctx, ctx)

# Drive Tools tab for locked drive
w.pc.canvas.select(d_bit_std["key"])
pump(0.1)
shown_menus.clear()
w.tab_menu("Drive Tools", QPoint(0, 0))
dt_menu = shown_menus[-1] if shown_menus else []
check("Drive Tools tab for locked drive offers Unlock Drive... and Properties",
      "Unlock Drive..." in dt_menu and "Properties" in dt_menu, dt_menu)

# PropertiesDialog for locked drive
pd = W.PropertiesDialog([], drive=d_bit_std, parent=w)
pd.show()
pump(0.1)
prop_labels = [l.text() for l in pd.findChildren(W.QLabel)]
prop_btns = [b.text() for b in pd.findChildren(QPushButton)]
check("PropertiesDialog for locked drive shows Locked status and Unlock Drive... button",
      "BitLocker" in prop_labels and any("Locked" in t for t in prop_labels)
      and "Unlock Drive..." in prop_btns, (prop_labels, prop_btns))
pd.close()

# Double-click (open_drive) -> UnlockDriveDialog -> navigates to unlocked mount point
_orig_dlg_exec = ED.UnlockDriveDialog.exec


def _auto_unlock_exec(self):
    self.backend = mock_backend
    self.start_unlock()
    pump(2.0, cond=lambda: self.mount_path is not None)
    return int(self.DialogCode.Accepted) if self.mount_path else int(self.DialogCode.Rejected)


ED.UnlockDriveDialog.exec = _auto_unlock_exec
try:
    w.open_drive(d_bit_clr)
    pump(0.8)
    check("double-clicking locked drive unlocks and navigates Explorer to unlocked mount path",
          w.loc == ("dir", MNT_UNLOCKED), w.loc)
finally:
    ED.UnlockDriveDialog.exec = _orig_dlg_exec

QMenu.exec = _orig_exec
w.close()
pump(0.2)

# ---------------------------------------------------------------------------
# 7. Hidden Xvfb (:100+) real GUI check
# ---------------------------------------------------------------------------
with hidden.Session(app="nfua-explorer-r10", screen="1366x768", scale="1", wm=False, bus=False) as sess:
    r = subprocess.run(
        [sys.executable, os.path.abspath(__file__), "--hidden-inner"],
        env=dict(sess.env),
        capture_output=True, text=True, timeout=30,
    )
    check("hidden Xvfb (:100+) UI smoke test passes",
          r.returncode == 0 and "HIDDEN_R10_OK" in r.stdout, (r.returncode, r.stdout, r.stderr))

shutil.rmtree(SB, ignore_errors=True)
print("encrypted_drives_test: %d checks, %d failed%s"
      % (count, len(failed), (": " + "; ".join(failed)) if failed else ""), flush=True)
sys.exit(0 if ok else 1)
