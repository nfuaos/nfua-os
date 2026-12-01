"""Storage Sense (M-23): opt-in automatic Trash cleanup (>30 days) and low-space Action Center notice.

Off by default (`storage_sense = False`). All deletions go through `guard.Fence` (no symlink
following, no crossing mount boundaries). Agent sessions (`gate.refusal`) always dry-run/plan.
"""

import json
import os
import stat

from nfua_cleanup import base, gate, guard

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


def save_settings(ctx, updates):
    why = gate.refusal(ctx.env)
    if why:
        raise ValueError(why)
    parsed = {k: parse_value(k, v) for k, v in updates.items()}
    cur = load_settings(ctx)
    cur.update(parsed)
    path = settings_path(ctx)
    d = os.path.dirname(path)
    os.makedirs(d, mode=0o700, exist_ok=True)
    tmp = "%s.tmp.%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cur, f, indent=1, sort_keys=True)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return cur


def trash_root(ctx):
    return os.path.join(ctx.data_home(), "Trash")


def _entry_age_size(entry_path, trash_dev):
    """(newest_mtime, total_allocated_bytes) without following links or crossing mounts."""
    st = os.lstat(entry_path)
    if st.st_dev != trash_dev:
        return None, 0
    newest = st.st_mtime
    total = guard.allocated(st)
    if not stat.S_ISDIR(st.st_mode):
        return newest, total
    for top, dirs, files in guard.walk(entry_path, trash_dev):
        for name in dirs + files:
            p = os.path.join(top, name)
            try:
                cst = os.lstat(p)
            except OSError:
                continue
            if cst.st_dev != trash_dev:
                continue
            if cst.st_mtime > newest:
                newest = cst.st_mtime
            if not stat.S_ISDIR(cst.st_mode):
                total += guard.allocated(cst)
    return newest, total


def scan_old_trash(ctx, days=30):
    """Return Recycle Bin entries whose mtime is >= `days` days old (safe, mount-bounded)."""
    root = trash_root(ctx)
    files_dir = os.path.join(root, "files")
    info_dir = os.path.join(root, "info")
    if not os.path.isdir(files_dir) or guard.has_link(root) or guard.has_link(files_dir):
        return []
    try:
        trash_dev = os.lstat(files_dir).st_dev
    except OSError:
        return []
    cutoff = days * base.DAY
    out = []
    try:
        entries = sorted(os.scandir(files_dir), key=lambda e: e.name)
    except OSError:
        return []
    for entry in entries:
        try:
            newest, size = _entry_age_size(entry.path, trash_dev)
        except OSError:
            continue
        if newest is None:
            continue
        age_s = ctx.now - newest
        if age_s < cutoff:
            continue
        info_p = os.path.join(info_dir, entry.name + ".trashinfo")
        if not (os.path.isfile(info_p) and not os.path.islink(info_p)):
            info_p = None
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
