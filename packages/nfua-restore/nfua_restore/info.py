"""What any user may read without the helper: settings, the points' index, space, the scheduled restore, the
last result, and what a restore would change (scan) or what an action would do (plan). Standard library only.
Nothing here writes anything."""

import os

from nfua_restore import boot, config, engine, excludes, names, packages

GB = engine.GB


def user_ctx(env=None):
    """A read-only context for the user side: $NFUA_RESTORE_ROOT (tests) or the real system."""
    e = os.environ if env is None else env
    return engine.Ctx(root=e.get("NFUA_RESTORE_ROOT", ""), env=dict(e), proc=e.get("NFUA_RESTORE_PROC", "/proc"),
                      uname=e.get("NFUA_RESTORE_UNAME") or None)


def floor(cfg, total):
    return max(int(cfg["floor_gb"]) * GB, int(total * 0.02))


def points(ctx):
    """Newest first."""
    return list(reversed(engine.Index(ctx).all()))


def status(ctx, helper=None):
    cfg = config.load(ctx.root)
    cls, why = engine.detect(ctx)
    pts = engine.Index(ctx).all()
    total, free = ctx.disk()
    usage = engine.read_json(os.path.join(ctx.p(names.STATE_DIR), "usage.json")) or {}
    return {
        "app": names.APP, "name": names.NAME, "version": names.VERSION,
        "protection": bool(cfg["enabled"]), "settings": cfg, "engine": cls.kind, "engine_why": why,
        "points": len(pts), "newest": pts[-1] if pts else None,
        "disk": {"total": total, "free": free, "floor": floor(cfg, total),
                 "limit": int(total * cfg["max_percent"] / 100) if cfg["max_percent"] else None},
        "used_bytes": usage.get("bytes"), "used_measured": usage.get("time"),
        "pending": boot.pending(ctx), "running": boot.running(ctx), "last_result": boot.last_result(ctx),
        "helper": helper,
    }


def scan(ctx, pid):
    """Scan for affected programs: what a restore to `pid` adds back, removes and changes."""
    idx = engine.Index(ctx)
    m = idx.get(names.check_id(pid))
    if m is None:
        raise engine.Failure("NotFound", "there is no restore point %s" % pid)
    then = idx.packages(pid)
    now = packages.read_status(ctx.tree())
    d = packages.diff(now or {}, then or {}) if now is not None and then is not None else None
    k_now, k_then = packages.kernels(ctx.tree()), m.get("kernels", [])
    notes = ["Programs and drivers installed after this point are removed; ones removed after it come back.",
             "Your personal files (documents, pictures, settings in your home folder) are not changed.",
             "The computer restarts, restores the system files at the start, then restarts once more.",
             "A restore point of the current system is made first, so you can undo the restore."]
    running = ctx.uname()
    if k_then and running not in k_then:
        notes.append("The kernel you run now (%s) is not in this point: after the restore the computer starts "
                     "with %s." % (running, k_then[-1]))
    if d is None:
        notes.append("The package list of this point could not be read; the files are restored all the same.")
    if m.get("nested_subvolumes"):
        notes.append("Not in the point and kept as they are now (separate subvolumes, e.g. container data): %s."
                     % ", ".join("/" + x for x in m["nested_subvolumes"]))
    return {"id": pid, "point": m, "packages": d,
            "counts": {k: len(v) for k, v in (d or {}).items()},
            "kernels": {"now": k_now, "then": k_then, "running": running},
            "boot_loader": "The boot loader and the EFI system partition stay as they are now.",
            "never_changed": excludes.describe(), "notes": notes}


def plan(ctx, op, args):
    """A dry run of a change: what it would do and whether it would be allowed now."""
    cfg = config.load(ctx.root)
    total, free = ctx.disk()
    fl = floor(cfg, total)
    idx = engine.Index(ctx)
    pts = idx.all()
    if op == "create":
        why = None
        if not cfg["enabled"]:
            why = "system protection is off"
        elif free < fl + GB:
            auto = [m for m in pts if m.get("type") != names.MANUAL and not m.get("pinned")]
            why = None if auto else "not enough free space (%.1f GB free, %.1f GB must stay free)" % (free / GB, fl / GB)
        return {"op": "create", "allowed": why is None, "why": why, "first_point": not pts,
                "engine": engine.detect(ctx)[0].kind, "free": free, "floor": fl,
                "note": ("the first point is a full copy of the system (everything but personal folders)" if not pts
                         else "only files changed since %s are stored" % pts[-1]["id"]),
                "would_prune_after": _would_prune(cfg, pts)}
    if op == "restore":
        if len(args) != 1:
            raise names.Invalid("--plan restore takes one restore point id")
        s = scan(ctx, args[0])
        s.update(op="restore", allowed=free >= GB, why=None if free >= GB else "less than 1 GB free",
                 pending=boot.pending(ctx))
        return s
    if op == "delete":
        if not args:
            raise names.Invalid("--plan delete takes restore point ids")
        out = []
        for i in args:
            m = idx.get(names.check_id(i))
            out.append({"id": i, "exists": m is not None, "pinned": bool(m and m.get("pinned")),
                        "description": m.get("description") if m else None,
                        "scheduled_restore": bool((boot.pending(ctx) or {}).get("id") == i)})
        return {"op": "delete", "points": out, "allowed": all(x["exists"] for x in out)}
    if op == "configure":
        changes = {}
        for a in args:
            k, sep, v = a.partition("=")
            if not sep:
                raise names.Invalid("--plan configure takes KEY=VALUE")
            changes[k] = config.parse_value(k, v)
        new = dict(cfg)
        new.pop("error", None)
        new.update(config.check(changes))
        return {"op": "configure", "changes": changes, "settings": new,
                "would_prune_after": _would_prune(new, pts)}
    raise names.Invalid("--plan takes create, restore ID, delete ID... or configure KEY=VALUE...")


def _would_prune(cfg, pts):
    extra = len(pts) + 1 - int(cfg["keep_count"])
    if extra <= 0:
        return []
    c = [m for m in pts if not m.get("pinned")]
    c = [m for m in c if m.get("type") != names.MANUAL] + [m for m in c if m.get("type") == names.MANUAL]
    return [m["id"] for m in c[:extra]]


# ---------------------------------------------------------------------------- the result after a restore
def seen_file():
    from nfua_common import paths
    return os.path.join(paths.config_dir("restore"), "seen.json")


def unseen_result(ctx):
    """The last restore's result when this user has not seen it yet (--after-sign-in), else None."""
    from nfua_common import config as nconfig
    r = boot.last_result(ctx)
    if not r or not r.get("result_id"):
        return None
    if (nconfig.read(seen_file()) or {}).get("result_id") == r["result_id"]:
        return None
    return r


def mark_seen(r):
    import time
    from nfua_common import config as nconfig
    os.makedirs(os.path.dirname(seen_file()), exist_ok=True)
    nconfig.atomic_write(seen_file(), {"result_id": r["result_id"], "time": time.time()})
