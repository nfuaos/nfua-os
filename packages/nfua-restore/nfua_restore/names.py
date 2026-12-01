"""Names, places and request checks of Restore points. Standard library only: the root helper loads it.

Every place is written for the real system ("/var/lib/nfua-restore"); code always puts the context's root in
front (ROOT + path), so tests run the very same code on a fake root tree in their own folder."""

import os
import re

APP = "nfua-restore"
NAME = "Restore points"                 # the program's display name (the user may rename it: only here)
WIZARD = "System Restore"               # the wizard's title (the familiar wording the brief allows)
VERSION = "0.1.0"

STATE_DIR = "/var/lib/nfua-restore"     # 0755: points/ (readable index), pending.json, last-result.json, logs
SNAP_DIR = STATE_DIR + "/snapshots"     # 0700 root: the copies themselves (they hold /etc/shadow)
POINTS_DIR = STATE_DIR + "/points"      # 0755: <id>/point.json + packages.tsv, readable by every user
CONF_DIR = "/etc/nfua-restore"
CONF_FILE = CONF_DIR + "/restore.json"
LOCAL_LIBEXEC = "/usr/local/libexec/nfua-restore"   # a development PC's copy (install.py --helper)
PACKAGED_LIBEXEC = "/usr/libexec/nfua/nfua-restore"  # the NFUA OS package's helper folder
PACKAGED_TREES = ("/usr/lib/nfua/", "/usr/libexec/nfua/")


def libexec_for(here):
    """The restore helper's folder for code loaded from HERE: the package's when this file is the package's
    (the window in /usr/lib/nfua, the helper's own copy in /usr/libexec/nfua), else this PC's /usr/local one."""
    return PACKAGED_LIBEXEC if os.path.realpath(here).startswith(PACKAGED_TREES) else LOCAL_LIBEXEC


LIBEXEC = libexec_for(__file__)
HELPER = LIBEXEC + "/nfua-restore-helper"
APT_HOOK = LIBEXEC + "/nfua-restore-apt-hook"
APT_CONF = "/etc/apt/apt.conf.d/80nfua-restore"
TIMER = "nfua-restore-scheduled.timer"
TIMER_DROPIN = "/etc/systemd/system/nfua-restore-scheduled.timer.d/10-schedule.conf"
BOOT_UNIT = "nfua-restore-boot.service"
SKIP_PARAM = "nfua-restore.skip"        # kernel parameter: leave a scheduled restore alone at this boot

MANUAL = "Manual"
TYPES = ("Manual", "Install", "Update", "Driver", "Settings", "Scheduled", "Undo")
AUTOMATIC = tuple(t for t in TYPES if t != MANUAL)
TYPE_WORDS = {"Manual": "Manual", "Install": "Install", "Update": "Update", "Driver": "Driver",
              "Settings": "Settings", "Scheduled": "Scheduled", "Undo": "Undo"}

ID_RE = re.compile(r"\A\d{8}-\d{6}(-\d{1,3})?\Z")
TOKEN_RE = re.compile(r"\A[A-Za-z0-9_.-]{1,64}\Z")
DESC_MAX = 120


def agent_prefixes():
    """Load automation-session env prefixes from automation.txt (fail closed if absent)."""
    libexec = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    candidates = [
        os.path.join(libexec, "automation.txt"),
        "/usr/lib/python3/dist-packages/nfua_common/data/automation.txt",
        "/usr/local/lib/python3/dist-packages/nfua_common/data/automation.txt",
        "/usr/share/nfua/automation.txt",
    ]
    if os.geteuid() != 0:
        env_lib = os.environ.get("NFUA_COMMON")
        if env_lib:
            candidates.insert(0, os.path.join(env_lib, "nfua_common", "data", "automation.txt"))
        apps_dir = os.path.dirname(libexec)
        for sub in ("nfua-common", "nfua-common-dev"):
            candidates.append(os.path.join(apps_dir, sub, "nfua_common", "data", "automation.txt"))
    for path in candidates:
        if not os.path.isfile(path):
            continue
        prefixes = []
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    body = line.split("#", 1)[0].strip()
                    word, _sep, rest = body.partition(" ")
                    if word == "prefix" and rest.strip():
                        prefixes.append(rest.strip())
        except (OSError, UnicodeDecodeError):
            continue
        if prefixes:
            return tuple(prefixes)
    return ()


def agent_bprefixes():
    """Byte prefixes from automation.txt (empty tuple when absent -> fail closed)."""
    return tuple(p.encode() for p in agent_prefixes())


class Invalid(ValueError):
    pass


def check_id(v):
    if not isinstance(v, str) or not ID_RE.fullmatch(v):
        raise Invalid("not a restore point id: %r" % (str(v)[:40],))
    return v


def check_token(req):
    t = req.get("token", "")
    if not isinstance(t, str) or not TOKEN_RE.fullmatch(t):
        raise Invalid("token missing or not valid")
    return t


def clean_description(v):
    """One line of plain text, at most DESC_MAX characters, no control characters."""
    if not isinstance(v, str):
        raise Invalid("description must be text")
    v = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", v).split())
    if not v:
        raise Invalid("the restore point needs a description")
    return v[:DESC_MAX]


def _obj(req):
    if not isinstance(req, dict):
        raise Invalid("request must be a JSON object")
    return req


def check_create(req):
    req = _obj(req)
    t = req.get("type", MANUAL)
    if t not in TYPES or t == "Undo":
        raise Invalid("unknown restore point type %r" % (str(t)[:40],))
    return {"token": check_token(req), "description": clean_description(req.get("description")), "type": t,
            "pinned": bool(req.get("pinned", False))}


def check_delete(req):
    req = _obj(req)
    ids = req.get("ids")
    if not isinstance(ids, list) or not ids or len(ids) > 500:
        raise Invalid("ids must be a list of restore point ids")
    return {"token": check_token(req), "ids": [check_id(i) for i in ids]}


def check_restore(req):
    req = _obj(req)
    return {"token": check_token(req), "id": check_id(req.get("id"))}


def check_pin(req):
    req = _obj(req)
    return {"token": check_token(req), "id": check_id(req.get("id")), "pinned": bool(req.get("pinned"))}


def check_configure(req):
    from nfua_restore import config
    req = _obj(req)
    s = req.get("settings")
    if not isinstance(s, dict) or not s:
        raise Invalid("settings must be an object")
    return {"token": check_token(req), "settings": config.check(s)}
