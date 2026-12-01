"""Storage Sense (M-23): opt-in automatic Trash cleanup (>30 days) and low-space Action Center notice.

Off by default (`storage_sense = False`). All deletions go through `guard.Fence` (no symlink
following, no crossing mount boundaries). Agent sessions (`gate.refusal`) always dry-run/plan.
"""

import datetime
import json
import os
import shutil
import stat

from nfua_cleanup import base, gate, guard

TIMER_UNIT = "nfua-cleanup-sense"
HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))

KEYS = {
    "storage_sense": {
        "type": "bool",
        "default": False,
        "allowed": [True, False],
        "about": "automatically empty Recycle Bin items older than 30 days and notify on low disk space",
    },
    "trash_days": {
        "type": "int",
        "default": 30,
        "min": 1,
        "max": 365,
        "about": "age in days before Recycle Bin items are automatically removed",
    },
    "low_space_percent": {
        "type": "int",
        "default": 10,
        "min": 1,
        "max": 50,
        "about": "notify in Action Center when free space on / drops below this percent",
    },
}


def settings_path(ctx):
    return os.path.join(ctx.config_home(), "nfua", "cleanup", "settings.json")


def parse_value(key, value):
    if key not in KEYS:
        raise ValueError("unknown setting %r" % (key,))
    spec = KEYS[key]
    if spec["type"] == "bool":
        if isinstance(value, bool):
            return value
        s = str(value).strip().lower()
        if s in ("true", "1", "yes", "on"):
            return True
        if s in ("false", "0", "no", "off"):
            return False
        raise ValueError("%s: expected true or false" % key)
    if isinstance(value, bool):
        raise ValueError("%s: expected an integer" % key)
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError("%s: expected an integer" % key)
    if not spec["min"] <= n <= spec["max"]:
        raise ValueError("%s: must be %d..%d" % (key, spec["min"], spec["max"]))
    return n


def load_settings(ctx):
    out = {k: v["default"] for k, v in KEYS.items()}
    try:
        with open(settings_path(ctx), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return out
    if not isinstance(data, dict):
        return out
    for k in KEYS:
        if k in data:
            try:
                out[k] = parse_value(k, data[k])
            except ValueError:
                pass
    return out


def _write_json_atomic(path, data):
    d = os.path.dirname(path)
    os.makedirs(d, mode=0o700, exist_ok=True)
    tmp = "%s.tmp.%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _in_harness(env):
    return any(env.get(k) for k in ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY",
                                    "NFUA_COMMON_RESTART_TEST", "NFUA_TEST_NO_ROOT"))


def unit_dir(ctx):
    return os.path.join(ctx.config_home(), "systemd", "user")


def timer_paths(ctx):
    d = unit_dir(ctx)
    return os.path.join(d, TIMER_UNIT + ".service"), os.path.join(d, TIMER_UNIT + ".timer")


def _command(ctx):
    try:
        from nfua_common import apps
        c = apps.command("nfua-cleanup", environ=ctx.env)
    except Exception:
        c = None
    return [c] if c else ["/usr/bin/python3", os.path.join(HERE, "run.py")]


def unit_texts(ctx):
    cmd = " ".join('"%s"' % a if " " in a else a for a in _command(ctx) + ["--storage-sense"])
    service = (
        "[Unit]\n"
        "Description=Disk Cleanup: Storage Sense automatic Recycle Bin cleanup\n\n"
        "[Service]\n"
        "Type=oneshot\n"
        "ExecStart=%s\n"
        "Nice=10\n"
        "IOSchedulingClass=best-effort\n"
        "IOSchedulingPriority=7\n" % cmd
    )
    timer = (
        "[Unit]\n"
        "Description=Disk Cleanup: daily Storage Sense schedule\n\n"
        "[Timer]\n"
        "OnCalendar=daily\n"
        "Persistent=true\n"
        "RandomizedDelaySec=1h\n\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )
    return service, timer


def _systemctl_bin(ctx):
    v = ctx.env.get("NFUA_CLEANUP_SYSTEMCTL")
    if v:
        return [v]
    if ctx.runner is not base.default_run:
        return ["systemctl"]
    if _in_harness(ctx.env):
        return None
    b = shutil.which("systemctl", path=ctx.env.get("PATH"))
    return [b] if b else None


def _ctl(ctx, *args):
    sc = _systemctl_bin(ctx)
    if not sc:
        return (None, "") if _in_harness(ctx.env) else (False, "systemctl is not available")
    rc, out, err = ctx.run(sc + ["--user"] + list(args), timeout=30)
    if rc == 0:
        return True, out.strip()
    return False, (err.strip() or out.strip() or "systemctl failed (%d)" % rc)


def sync_timer(ctx, enabled):
    """Create/enable or disable/remove the Storage Sense systemd user timer. Returns None or error text."""
    why = gate.refusal(ctx.env)
    if why:
        raise ValueError(why)
    d = unit_dir(ctx)
    if not ctx.home or not guard.inside(d, ctx.home) or d == ctx.home:
        raise guard.Refused("outside user config home: %s" % d)
    svc, tmr = timer_paths(ctx)
    if enabled:
        os.makedirs(d, mode=0o755, exist_ok=True)
        if guard.has_link(d):
            raise guard.Refused("symlink in systemd user dir: %s" % d)
        service_txt, timer_txt = unit_texts(ctx)
        for p, text in ((svc, service_txt), (tmr, timer_txt)):
            if os.path.islink(p):
                raise guard.Refused("refusing symlink unit path: %s" % p)
            tmp = "%s.tmp.%d" % (p, os.getpid())
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(tmp, p)
        ok, msg = _ctl(ctx, "daemon-reload")
        if ok is False:
            return msg
        ok, msg = _ctl(ctx, "enable", "--now", TIMER_UNIT + ".timer")
        if ok is False:
            return msg
        return None
    if not os.path.lexists(tmr) and not os.path.lexists(svc):
        return None
    if guard.has_link(d):
        raise guard.Refused("symlink in systemd user dir: %s" % d)
    ok, msg = _ctl(ctx, "disable", "--now", TIMER_UNIT + ".timer")
    for p in (tmr, svc):
        if os.path.islink(p):
            raise guard.Refused("refusing symlink unit path: %s" % p)
        if os.path.exists(p):
            os.unlink(p)
    ok2, msg2 = _ctl(ctx, "daemon-reload")
    if ok2 is False:
        return msg2
    if ok is False and "not loaded" not in msg and "does not exist" not in msg and "No such file" not in msg:
        return msg
    return None


def timer_status(ctx):
    """Status dict for the Storage Sense user timer."""
    svc, tmr = timer_paths(ctx)
    installed = (
        os.path.isfile(svc) and not os.path.islink(svc)
        and os.path.isfile(tmr) and not os.path.islink(tmr)
    )
    if not installed:
        return {
            "unit": TIMER_UNIT + ".timer",
            "installed": False,
            "enabled": False,
            "active": False,
            "simulated": False,
        }
    if not _systemctl_bin(ctx):
        return {
            "unit": TIMER_UNIT + ".timer",
            "installed": True,
            "enabled": True,
            "active": True,
            "simulated": True,
        }
    ok_en, out_en = _ctl(ctx, "is-enabled", TIMER_UNIT + ".timer")
    ok_ac, out_ac = _ctl(ctx, "is-active", TIMER_UNIT + ".timer")
    return {
        "unit": TIMER_UNIT + ".timer",
        "installed": True,
        "enabled": bool(ok_en and out_en.strip() in ("enabled", "enabled-runtime", "static")),
        "active": bool(ok_ac and out_ac.strip() == "active"),
        "simulated": False,
    }


def save_settings(ctx, updates):
    why = gate.refusal(ctx.env)
    if why:
        raise ValueError(why)
    parsed = {k: parse_value(k, v) for k, v in updates.items()}
    prev = load_settings(ctx)
    cur = dict(prev)
    cur.update(parsed)
    path = settings_path(ctx)
    _write_json_atomic(path, cur)
    if "storage_sense" in parsed:
        err = sync_timer(ctx, cur["storage_sense"])
        if err:
            try:
                _write_json_atomic(path, prev)
            except OSError:
                pass
            raise RuntimeError(err)
    return cur


def trash_root(ctx):
    return os.path.join(ctx.data_home(), "Trash")


def _trash_deletion_time(info_p):
    """Parse DeletionDate= from a .trashinfo file as epoch seconds, else None."""
    try:
        with open(info_p, encoding="utf-8", errors="replace") as f:
            text = f.read(8192)
    except OSError:
        return None
    in_section = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            in_section = (line == "[Trash Info]")
            continue
        if in_section and line.startswith("DeletionDate="):
            val = line[len("DeletionDate="):].strip()
            if "T" not in val:
                return None
            try:
                dt = datetime.datetime.strptime(val, "%Y-%m-%dT%H:%M:%S")
            except ValueError:
                try:
                    dt = datetime.datetime.fromisoformat(val)
                except ValueError:
                    return None
            return dt.timestamp()
    return None


def _entry_size(entry_path, trash_dev):
    """Total allocated bytes of `entry_path` without following links or crossing mounts, or None."""
    st = os.lstat(entry_path)
    if st.st_dev != trash_dev:
        return None
    total = guard.allocated(st)
    if not stat.S_ISDIR(st.st_mode):
        return total
    for top, dirs, files in guard.walk(entry_path, trash_dev):
        for name in dirs + files:
            p = os.path.join(top, name)
            try:
                cst = os.lstat(p)
            except OSError:
                continue
            if cst.st_dev != trash_dev:
                continue
            if not stat.S_ISDIR(cst.st_mode):
                total += guard.allocated(cst)
    return total


def scan_old_trash(ctx, days=30):
    """Return Recycle Bin entries whose .trashinfo DeletionDate is >= `days` days old (safe, mount-bounded)."""
    root = trash_root(ctx)
    files_dir = os.path.join(root, "files")
    info_dir = os.path.join(root, "info")
    if (not os.path.isdir(files_dir) or not os.path.isdir(info_dir)
            or guard.has_link(root) or guard.has_link(files_dir) or guard.has_link(info_dir)):
        return []
    try:
        trash_dev = os.lstat(files_dir).st_dev
        if os.lstat(info_dir).st_dev != trash_dev:
            return []
    except OSError:
        return []
    cutoff = days * base.DAY
    out = []
    try:
        entries = sorted(os.scandir(files_dir), key=lambda e: e.name)
    except OSError:
        return []
    for entry in entries:
        info_p = os.path.join(info_dir, entry.name + ".trashinfo")
        try:
            ist = os.lstat(info_p)
        except OSError:
            continue
        if not stat.S_ISREG(ist.st_mode) or ist.st_dev != trash_dev:
            continue
        deleted_at = _trash_deletion_time(info_p)
        if deleted_at is None:
            continue
        age_s = ctx.now - deleted_at
        if age_s < cutoff:
            continue
        try:
            size = _entry_size(entry.path, trash_dev)
        except OSError:
            continue
        if size is None:
            continue
        out.append({
            "name": entry.name,
            "path": entry.path,
            "info": info_p,
            "size": size,
            "age_days": round(age_s / base.DAY, 1),
        })
    return out


def check_low_space(ctx, threshold_pct=10):
    """Free space check on `/` (honors NFUA_CLEANUP_TEST_ROOT_FREE_PCT only under NFUA_HARNESS)."""
    test_pct = ctx.env.get("NFUA_CLEANUP_TEST_ROOT_FREE_PCT") if ctx.env.get("NFUA_HARNESS") else None
    if test_pct is not None:
        try:
            pct = float(test_pct)
            total = 100 * 1024 ** 3
            avail = int(total * max(0.0, min(100.0, pct)) / 100.0)
            return {
                "mount": "/",
                "free_percent": round(pct, 1),
                "free_bytes": avail,
                "total_bytes": total,
                "threshold_percent": threshold_pct,
                "low": pct < threshold_pct,
            }
        except ValueError:
            pass
    try:
        sv = os.statvfs(ctx.at("/"))
        total = sv.f_blocks * sv.f_frsize
        avail = sv.f_bavail * sv.f_frsize
        pct = (avail * 100.0 / total) if total > 0 else 100.0
    except OSError:
        total = avail = 0
        pct = 100.0
    return {
        "mount": "/",
        "free_percent": round(pct, 1),
        "free_bytes": avail,
        "total_bytes": total,
        "threshold_percent": threshold_pct,
        "low": total > 0 and pct < threshold_pct,
    }


def run(ctx, dry_run=False, force=False):
    """Run Storage Sense: dry-run/plan in agent mode or when --plan/--dry-run is passed."""
    cfg = load_settings(ctx)
    agent_why = gate.refusal(ctx.env)
    if agent_why:
        dry_run = True
    if not cfg["storage_sense"] and not force and not dry_run:
        return {
            "ok": True,
            "enabled": False,
            "ran": False,
            "skipped": True,
            "dry_run": False,
            "read_only": bool(agent_why),
            "settings": cfg,
            "reason": "Storage Sense is disabled",
        }
    items = scan_old_trash(ctx, cfg["trash_days"])
    disk = check_low_space(ctx, cfg["low_space_percent"])
    planned_bytes = sum(i["size"] for i in items)
    if dry_run:
        return {
            "ok": True,
            "enabled": cfg["storage_sense"],
            "ran": False,
            "dry_run": True,
            "read_only": bool(agent_why),
            "gate": agent_why,
            "settings": cfg,
            "planned_items": len(items),
            "planned_bytes": planned_bytes,
            "items": items,
            "disk": disk,
            "would_notify": bool(disk["low"] and (cfg["storage_sense"] or force)),
        }
    freed = 0
    files_removed = 0
    items_removed = 0
    problems = []
    root = trash_root(ctx)
    if items and os.path.isdir(root):
        try:
            fence = ctx.fence([root])
        except guard.Refused as e:
            problems.append(str(e))
            fence = None
        if fence is not None:
            for it in items:
                f_bytes, f_count, probs = fence.remove_tree(it["path"])
                freed += f_bytes
                files_removed += f_count
                problems.extend(probs)
                if not probs:
                    items_removed += 1
                    if it.get("info"):
                        try:
                            ib = fence.remove_file(it["info"])
                            freed += ib
                        except (guard.Refused, OSError) as e:
                            problems.append("%s: %s" % (it["info"], e))
    notified = False
    if disk["low"]:
        msg = "System drive (/) has %.1f%% free space remaining." % disk["free_percent"]
        rc, _o, _e = ctx.run([
            "notify-send", "-a", "Storage Sense", "-u", "normal",
            "-h", "string:x-canonical-private-synchronous:nfua-storage-sense",
            "Low disk space", msg,
        ], timeout=5)
        notified = (rc == 0)
    return {
        "ok": not problems,
        "enabled": cfg["storage_sense"],
        "ran": True,
        "dry_run": False,
        "read_only": False,
        "settings": cfg,
        "freed": freed,
        "files": files_removed,
        "items_removed": items_removed,
        "problems": problems,
        "disk": disk,
        "notified": notified,
    }
