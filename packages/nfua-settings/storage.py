"""No UI: what the Storage page shows. Everything here only READS.

  drives    lsblk -J -b (one call); drives are matched to their role by serial number or
            file-system label (storage_roles.json = neutral defaults, the user's own table in
            ~/.config/nfua/settings/storage.json "roles"), never by sdX letters
  health    sudo -n smartctl -j -n standby -i -H -A <by-id path>   (read-only attributes; a
            sleeping disk is not woken); "not available" when smartctl or sudo -n is missing
  shares    cifs / nfs lines of /etc/fstab + /proc/mounts; used / free through `stat -f` in a
            child process that is abandoned after a timeout, so a hung share cannot block
  backups   the user's own list in ~/.config/nfua/settings/storage.json "backups" (none by default):
              {"kind": "dated-folders", "name", "label": VOLUME LABEL, "folder": SUBFOLDER}
                  newest YYYY-MM-DD folder inside SUBFOLDER of the mounted volume with that label
              {"kind": "dated-folders", "name", "path": FOLDER}      the same for a fixed folder
              {"kind": "log", "name", "path": FILE, "done": TEXT, "note": TEXT}
                  the file's date; whether its tail holds TEXT
              {"kind": "status-json", "name", "path": FILE}
                  {"time", "result", "detail"} as a backup tool writes it ("ok" = good)
            paths may start with ~

collect() is meant to run in a worker thread; every step has its own timeout.
Test hooks (environment): NFUA_SETTINGS_LSBLK (JSON file instead of lsblk), NFUA_SETTINGS_MOUNTS
(file instead of /proc/mounts), NFUA_SETTINGS_ROOT (prefix for /etc and /dev/disk/by-id).
"""

import json
import os
import re
import subprocess
import time

import store
import wire  # noqa: F401  (finds nfua-common)
from nfua_common import fmt

HERE = os.path.dirname(os.path.realpath(__file__))
STAT_TIMEOUT = 4.0
SMART_TIMEOUT = 8.0
SMART_EVERY = 300          # seconds between SMART reads (they change slowly)
NEARLY_FULL = 0.90         # bar turns red from here

_root = lambda p: os.environ.get("NFUA_SETTINGS_ROOT", "") + p


def human(n):
    """Binary units, three significant digits (1.36 TB, 931 GB, 512 MB)."""
    return "?" if n is None else fmt.size(n)


def run_abandon(cmd, timeout):
    """(rc, text). On timeout the child is killed and NOT waited for (a process stuck in a
    dead network mount cannot always be reaped); rc is then None."""
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             start_new_session=True)
    except OSError as e:
        return -1, str(e)
    try:
        out, _ = p.communicate(timeout=timeout)
        return p.returncode, out.decode("utf-8", "replace").strip()
    except subprocess.TimeoutExpired:
        try:
            p.kill()
        except OSError:
            pass
        return None, "no answer within %s s" % fmt.num(timeout)


# ---------------------------------------------------------------- roles

USER_FILE = lambda: store.own_config("storage.json")    # noqa: E731


def _json(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def user_setup():
    """The user's own Storage set-up ({"roles": {...}, "backups": [...]}), {} when there is none."""
    return _json(USER_FILE())


def roles(setup=None):
    """The shipped neutral table with the user's own roles on top (by_serial / by_label merged)."""
    table = _json(os.path.join(HERE, "storage_roles.json"))
    mine = (user_setup() if setup is None else setup).get("roles")
    if isinstance(mine, dict):
        for k, v in mine.items():
            if isinstance(v, dict):
                table[k] = dict(table.get(k) or {}, **v)
            elif isinstance(v, str):
                table[k] = v
    return table


def role_of(disk, table):
    """(role text, True when it is the running system)."""
    vols = disk["volumes"]
    if any("/" in v["mounts"] for v in vols):
        return table.get("system", "Active system"), True
    r = table.get("by_serial", {}).get(disk["serial"] or "")
    if r:
        return r, False
    for v in vols:
        r = table.get("by_label", {}).get(v["label"] or "")
        if r:
            return r, False
    return table.get("other", "Data drive"), False


# ---------------------------------------------------------------- drives

LSBLK_COLS = "NAME,KNAME,PATH,TYPE,SIZE,MODEL,SERIAL,TRAN,ROTA,RM,FSTYPE,LABEL,PARTLABEL,UUID,MOUNTPOINTS,FSUSED,FSAVAIL,FSSIZE,WWN"


def _lsblk():
    fake = os.environ.get("NFUA_SETTINGS_LSBLK")
    if fake:
        with open(fake, encoding="utf-8") as f:
            return json.load(f)
    exe = store.which("lsblk")
    if not exe:
        raise store.Missing("lsblk is not installed")
    rc, out = run_abandon([exe, "-J", "-b", "-o", LSBLK_COLS], 8)
    if rc != 0:
        raise store.Missing("lsblk failed: %s" % out[-200:])
    return json.loads(out)


def _by_id():
    """{kernel name: /dev/disk/by-id/... path}, preferring the readable ata-/nvme- names."""
    d = _root("/dev/disk/by-id")
    out = {}
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return out
    for n in names:
        if "-part" in n:
            continue
        try:
            k = os.path.basename(os.path.realpath(os.path.join(d, n)))
        except OSError:
            continue
        better = n.startswith(("ata-", "nvme-")) and not n.startswith("nvme-nvme.") and not n.endswith("_1")
        if k not in out or (better and not out[k][1]):
            out[k] = (os.path.join("/dev/disk/by-id", n), better)
    return {k: v[0] for k, v in out.items()}


def _num(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


CONTAINERS = ("swap", "crypto_LUKS", "LVM2_member", "linux_raid_member", "zfs_member", "bcache")


def _nested(b):
    """A disk itself (when it holds a file system) and every child, grandchild … (an encrypted partition's
    opened volume, the logical volumes of an LVM group): a LUKS / LVM root is found like a plain one."""
    out = [b] if b.get("fstype") else []
    todo = list(b.get("children") or [])
    while todo:
        c = todo.pop(0)
        out.append(c)
        todo[0:0] = list(c.get("children") or [])
    return out


def drives():
    table = roles()
    ids = _by_id()
    out = []
    for b in _lsblk().get("blockdevices", []):
        if b.get("type") != "disk" or (b.get("name") or "").startswith(("zram", "loop", "ram")):
            continue
        vols = []
        for p in _nested(b):                         # partitions, and what LUKS / LVM hold inside them
            if not p.get("fstype") or p.get("fstype") in CONTAINERS:
                continue
            mounts = [m for m in (p.get("mountpoints") or []) if m]
            size, used, avail = _num(p.get("fssize")), _num(p.get("fsused")), _num(p.get("fsavail"))
            vols.append({
                "label": p.get("label") or "", "partlabel": p.get("partlabel") or "", "fstype": p.get("fstype"),
                "uuid": p.get("uuid") or "", "size": _num(p.get("size")), "mounts": mounts,
                "mount": mounts[0] if mounts else "", "total": size, "used": used,
                "free": avail if avail is not None else (size - used if size and used is not None else None),
            })
        tran = (b.get("tran") or "").lower()
        disk = {
            "kname": b.get("kname") or b.get("name"), "model": (b.get("model") or "Unknown drive").strip(),
            "serial": (b.get("serial") or "").strip(), "size": _num(b.get("size")),
            "interface": {"nvme": "NVMe", "sata": "SATA", "usb": "USB"}.get(tran, tran.upper() or "?"),
            "kind": "HDD" if b.get("rota") else "SSD", "removable": bool(b.get("rm")),
            "volumes": vols,
        }
        disk["id"] = ids.get(disk["kname"]) or b.get("path") or "/dev/" + disk["kname"]
        disk["role"], disk["system"] = role_of(disk, table)
        out.append(disk)
    out.sort(key=lambda d: (not d["system"], d["role"] == table.get("other", "Data drive"), d["role"], d["model"]))
    return out


# ---------------------------------------------------------------- SMART

def smart_tool():
    for p in (store.which("smartctl"), "/usr/sbin/smartctl"):
        if p and os.access(p, os.X_OK):
            return p
    return None


def smart(dev):
    """{'ok', 'temp', 'hours', 'wear', 'error'} for one drive; never raises."""
    exe = smart_tool()
    if not exe:
        return {"error": "not available (smartmontools is not installed)"}
    sudo, why = store.sudo_for("smartctl")
    if not sudo:
        return {"error": "not available (%s)" % why}
    rc, out = run_abandon([sudo, "-n", exe, "-j", "-n", "standby", "-i", "-H", "-A", dev], SMART_TIMEOUT)
    if rc is None:
        return {"error": "not available (%s)" % out}
    try:
        d = json.loads(out)
    except ValueError:
        return {"error": "not available (%s)" % (out.splitlines()[-1][:120] if out else "no output")}
    if "smart_status" not in d:
        msgs = [m.get("string", "") for m in d.get("smartctl", {}).get("messages", [])]
        return {"error": "not available (%s)" % (msgs[0][:120] if msgs else "the drive gave no SMART status")}
    r = {"ok": bool(d["smart_status"].get("passed")), "temp": (d.get("temperature") or {}).get("current"),
         "hours": (d.get("power_on_time") or {}).get("hours"), "wear": None, "error": None}
    nv = d.get("nvme_smart_health_information_log")
    if isinstance(nv, dict) and nv.get("percentage_used") is not None:
        r["wear"] = int(nv["percentage_used"])
    else:
        for a in (d.get("ata_smart_attributes") or {}).get("table", []):
            if a.get("id") in (177, 231, 233, 202) and isinstance(a.get("value"), int):
                r["wear"] = max(0, min(100, 100 - a["value"]))     # normalised value counts down from 100
                break
    return r


# ---------------------------------------------------------------- network shares

def _unescape(s):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)


def _mounts():
    path = os.environ.get("NFUA_SETTINGS_MOUNTS") or "/proc/mounts"
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                p = line.split()
                if len(p) >= 3:
                    out.setdefault(_unescape(p[1]), []).append(p[2])
    except OSError:
        pass
    return out


def shares():
    """Network shares listed in /etc/fstab, with state and (if they answer) used / free."""
    wanted = []
    try:
        with open(_root("/etc/fstab"), encoding="utf-8", errors="replace") as f:
            for line in f:
                p = line.split()
                if len(p) >= 3 and not p[0].startswith("#") and p[2] in ("cifs", "smb3", "nfs", "nfs4"):
                    wanted.append((_unescape(p[0]), _unescape(p[1]), p[2]))
    except OSError:
        pass
    mounted = _mounts()
    out = []
    for source, mp, fstype in wanted:
        types = mounted.get(mp, [])
        s = {"source": source, "mount": mp, "name": os.path.basename(mp.rstrip("/")) or mp, "fstype": fstype,
             "mounted": any(t == fstype or t.startswith(("cifs", "smb", "nfs")) for t in types),
             "automount": "autofs" in types, "reachable": None, "total": None, "used": None, "free": None,
             "note": ""}
        if s["mounted"]:
            # only a share that is ALREADY mounted is asked: asking an automount point would mount it
            rc, text = run_abandon(["stat", "-f", "-c", "%S %b %a", mp], STAT_TIMEOUT)
            nums = text.split()
            if rc == 0 and len(nums) == 3 and all(n.isdigit() for n in nums):
                bs, blocks, avail = (int(n) for n in nums)
                s.update(reachable=True, total=bs * blocks, free=bs * avail, used=bs * (blocks - avail))
            else:
                s.update(reachable=False, note="Not reachable (%s)" % (text.splitlines()[-1][:80] if text else "error"))
        else:
            s["note"] = "Not mounted" + (" (mounts by itself when opened)" if s["automount"] else "")
        out.append(s)
    return out


# ---------------------------------------------------------------- backups

def _dated_folders(item, disks):
    name = str(item.get("name") or "Backup")
    row = {"name": name, "where": "", "when": "", "detail": ""}
    if item.get("path"):
        folder = os.path.expanduser(str(item["path"]))
    else:
        label = str(item.get("label") or "")
        mount = next((v["mount"] for d in disks for v in d["volumes"] if label and v["label"] == label and v["mount"]), "")
        if not mount:
            row.update(when="Not available", detail="the %s volume is not mounted" % (label or "backup"))
            return row
        folder = os.path.join(mount, str(item.get("folder") or ""))
    row["where"] = folder
    try:
        days = sorted(n for n in os.listdir(folder) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", n))
        if days:
            row.update(when=days[-1], detail="%d daily snapshots kept" % len(days))
        else:
            row.update(when="None yet")
    except OSError as e:
        row.update(when="Not available", detail=e.strerror or str(e))
    return row


def _log(item):
    log = os.path.expanduser(str(item.get("path") or ""))
    row = {"name": str(item.get("name") or "Backup"), "where": log, "when": "", "detail": ""}
    done = str(item.get("done") or "")
    try:
        st = os.stat(log)
        with open(log, "rb") as f:
            f.seek(max(0, st.st_size - 400))
            tail = f.read().decode("utf-8", "replace")
        detail = "date of the log"
        if done:
            detail += "; it %s %s" % ("ends with" if done in tail else "does NOT end with", done)
        if item.get("note"):
            detail += ". " + str(item["note"])
        row.update(when=time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)), detail=detail)
    except OSError:
        row.update(when="Not recorded", detail="no log found")
    return row


def _status_json(item):
    st_file = os.path.expanduser(str(item.get("path") or ""))
    row = {"name": str(item.get("name") or "Backup"), "where": st_file, "when": "", "detail": ""}
    try:
        with open(st_file, encoding="utf-8") as f:
            d = json.load(f)
        when = str(d.get("time", ""))[:16].replace("T", " ")
        row.update(when="%s (%s)" % (when, d.get("result", "?")), detail=str(d.get("detail", ""))[:160],
                   bad=d.get("result") != "ok")
    except (OSError, ValueError, AttributeError):
        row.update(when="No run recorded")
    return row


def backups(disks, setup=None):
    """One row per entry of the user's "backups" list (module doc); [] when none is set up."""
    items = (user_setup() if setup is None else setup).get("backups")
    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        kind = item.get("kind")
        if kind == "dated-folders":
            out.append(_dated_folders(item, disks))
        elif kind == "log":
            out.append(_log(item))
        elif kind == "status-json":
            out.append(_status_json(item))
        else:
            out.append({"name": str(item.get("name") or "Backup"), "where": "", "when": "Not available",
                        "detail": "unknown kind %r in %s" % (kind, store.tilde(USER_FILE()))})
    return out


# ---------------------------------------------------------------- everything

_smart_cache = {}          # by-id path -> (time, result)


def collect(with_smart=True):
    """One full reading: {'drives', 'shares', 'backups', 'error', 'time'}. Never raises."""
    data = {"drives": [], "shares": [], "backups": [], "error": None, "time": time.time()}
    try:
        data["drives"] = drives()
    except (store.Missing, OSError, ValueError) as e:
        data["error"] = "The drive list could not be read: %s" % e
    for d in data["drives"]:
        cached = _smart_cache.get(d["id"])
        if with_smart and (not cached or time.time() - cached[0] > SMART_EVERY):
            cached = (time.time(), smart(d["id"]))
            _smart_cache[d["id"]] = cached
        d["smart"] = cached[1] if cached else {"error": "not read yet"}
    try:
        data["shares"] = shares()
    except Exception as e:                      # a share must never take the page down
        data["shares"] = []
        data["error"] = (data["error"] or "") + " Shares could not be read: %s" % e
    try:
        data["backups"] = backups(data["drives"])
    except Exception as e:
        data["backups"] = [{"name": "Backups", "when": "Not available", "detail": str(e), "where": ""}]
    return data


def health_text(s):
    if not s or s.get("error"):
        return "Health: " + ((s or {}).get("error") or "not available")
    bits = ["Health: " + ("OK" if s["ok"] else "FAILING (SMART)")]
    if s.get("temp") is not None:
        bits.append("%d °C" % s["temp"])
    if s.get("hours") is not None:
        bits.append("%s hours powered on" % format(s["hours"], ","))
    if s.get("wear") is not None:
        bits.append("%d %% of rated life used" % s["wear"])
    return "   ·   ".join(bits)
