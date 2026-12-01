"""Drive letters through the Explorer, which owns them (no Qt, no udisks, no polkit: a letter is a
display name only).

    read()                      the Explorer's `run.py --letters --json`, or None when it fails or
                                lacks the agreed keys (the letter part then stays greyed)
    set_letter(device, letter)  `run.py --set-letter DEVICE LETTER|none` → (ok, text)
    gate()                      None when a REAL letter may be set, else the reason

The command is $NFUA_DISKMGMT_EXPLORER (tests: a stand-in), else the Explorer's command or its
run.py, both found through nfua_common.apps (new name first, then the old one).
Inside the test harness the real Explorer is never called, not even to read.
"""

import json
import os
import shlex
import subprocess

import udisks
from nfua_common import paths

DRIVE_KEYS = ("letter", "key", "label", "mount", "dev", "network", "mounted", "kind", "configured")
UNAVAILABLE = ("The Explorer does not answer for drive letters yet (explorer --letters): "
               "letters are shown but cannot be changed here.")


def command():
    c = paths.test_env("NFUA_DISKMGMT_EXPLORER", "")
    if c:
        return shlex.split(c), True
    from nfua_common import apps
    argv = apps.run_args("nfua-explorer")
    if argv:
        return argv, False
    d = apps.folder("nfua-explorer")
    return ["python3", os.path.join(d or "explorer-not-found", "run.py")], False


def _run(args, timeout=15):
    argv, standin = command()
    if not standin and udisks.in_harness():
        return None
    try:
        return subprocess.run(argv + args, capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None


def read():
    r = _run(["--letters", "--json"])
    if r is None or r.returncode != 0:
        return None
    try:
        d = json.loads(r.stdout)
    except ValueError:
        return None
    if not isinstance(d, dict) or not isinstance(d.get("drives"), list) or not isinstance(d.get("free"), list):
        return None
    if any(not isinstance(x, dict) or any(k not in x for k in DRIVE_KEYS) for x in d["drives"]):
        return None
    d["free"] = [x.strip().rstrip(":").upper() for x in d["free"] if isinstance(x, str) and x.strip()]
    return d


def gate():
    """Letters follow udisks' gate, but the stand-in here is the Explorer command."""
    if paths.test_env("NFUA_DISKMGMT_EXPLORER", "") and udisks.in_harness():
        return None
    if os.environ.get("NFUA_DISKMGMT_READONLY"):
        return "Read-only mode ($NFUA_DISKMGMT_READONLY): nothing is changed."
    if udisks.in_harness():
        return "Inside a test harness only the stand-in Explorer may be changed."
    if udisks.agent_ancestry():
        return udisks.AGENT_GATE
    return None


def refusal_text(err, letter):
    """The Explorer's one-line refusal in the classic words where there are some."""
    e = (err or "").strip().splitlines()[-1] if (err or "").strip() else "the Explorer refused"
    low = e.lower()
    if "in use" in low and letter and letter != "none":
        return "Drive letter %s: is already taken: pick a free one. (%s)" % (letter, e)
    if "system" in low:
        return "Disk Management cannot modify the drive letter of your system volume or boot volume. (%s)" % e
    if "restart" in low:
        return "The running Explorer is older than this change: restart it, then try again. (%s)" % e
    return e[:1].upper() + e[1:]


def set_letter(device, letter):
    r = _run(["--set-letter", device, letter])
    if r is None:
        return False, UNAVAILABLE
    if r.returncode == 0:
        return True, (r.stdout.strip().splitlines() or [""])[-1]
    if r.returncode == 2:
        return False, "The Explorer did not understand the request: %s" % (r.stderr.strip() or "bad arguments")
    return False, refusal_text(r.stderr, letter)


def _valid_target(target):
    return isinstance(target, str) and bool(target.strip()) and not any(c in target for c in "\r\n\t\0")


def swap_letters(device, letter, other_target, other_old_letter=""):
    """1-click swap of `letter` held by `other_target` onto `device` (never C:)."""
    letter = str(letter or "").strip().rstrip(":").upper()
    old = str(other_old_letter or "").strip().rstrip(":").upper()
    if old == "-":
        old = ""
    if letter == "C" or old == "C":
        return False, "Disk Management cannot modify or swap the drive letter of your system volume (C:)."
    if (not _valid_target(device) or not _valid_target(other_target)
            or device.strip() == other_target.strip()
            or len(letter) != 1 or not ("A" <= letter <= "Z")):
        return False, "Invalid swap target."
    if old and (len(old) != 1 or not ("A" <= old <= "Z")):
        return False, "Invalid swap source letter."
    ok1, msg1 = set_letter(other_target, "none")
    if not ok1:
        return False, msg1
    ok2, msg2 = set_letter(device, letter)
    if not ok2:
        rb_ok, rb_msg = set_letter(other_target, letter)
        if not rb_ok:
            return False, "%s (rollback of %s failed: %s)" % (msg2, other_target, rb_msg)
        return False, msg2
    if old:
        ok3, msg3 = set_letter(other_target, old)
        if not ok3:
            rb1_ok, rb1_msg = set_letter(device, old)
            rb2_ok, rb2_msg = set_letter(other_target, letter)
            if not (rb1_ok and rb2_ok):
                return False, "%s (rollback failed: %s; %s)" % (msg3, rb1_msg, rb2_msg)
            return False, msg3
    return True, msg2
