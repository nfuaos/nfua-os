"""`--list --json` and the `--plan` dry runs: what an agent session (or any script) may read."""
import datetime
import os
import time

from . import APP, VERSION, conditions, engine, keyring, restore, runner, safety, schedule, settings


def _iso(t):
    return datetime.datetime.fromtimestamp(t).isoformat(timespec="seconds") if t else None


def snapshot_row(v, sizes=False):
    row = {"name": v["name"], "id": v["id"], "time": _iso(v["time"]), "status": v["status"], "files": v["files"],
           "bytes": v["bytes"], "bytes_new": v["bytes_new"], "mode": v["mode"], "warnings": v["warnings"]}
    if v.get("path"):
        row["parts"] = sorted(p for p in ("home", "root") if os.path.isdir(os.path.join(v["path"], p)))
        if sizes:
            row["own_bytes"], row["all_bytes"] = engine.snapshot_size(v["path"])
    return row


def snapshot_list(sizes=False):
    """(backup folder or repository, why missing, rows, password needed)."""
    from . import repo
    s = settings.load()
    target, why = runner.where(s)
    if not target:
        return None, why, [], False
    rp = repo.open_repo(s, target)
    where_ = rp.sdir if rp.kind == "folders" else rp.repo
    try:
        return where_, None, [snapshot_row(v, sizes) for v in rp.versions()], False
    except repo.NeedPassword as e:
        return where_, str(e), [], True
    except Exception as e:
        return where_, str(e), [], False


def everything(sizes=False):
    s = settings.load()
    sdir, why, snaps, need_pw = snapshot_list(sizes)
    st = runner.read_state()
    nxt = schedule.next_run(s)
    from . import drives
    target, _ = runner.where(s)
    return {
        "app": APP, "version": VERSION, "settings": s, "drive": runner.remembered(),
        "kind": s["kind"], "password_needed": need_pw,
        "target_now": target, "target_missing": why, "backup_folder": sdir,
        "free_bytes": drives.free_bytes(target) if target else None,
        "sources": [{"kind": k, "path": p} for k, p in settings.sources(s)],
        "excludes": settings.excludes(s),
        "versions": snaps,
        "schedule": {"setting": s["schedule"], "text": schedule.describe(s), "timer_installed": schedule.installed(),
                     "next": nxt.isoformat(timespec="minutes") if nxt else None},
        "running": st.get("running") if runner.running_pid() else None,
        "last": st.get("last"), "last_ok": st.get("last_ok"),
        "waits": conditions.reasons(),
        "tools": {"rsync": engine.rsync_version(), "restic": _restic_version()},
        "gate": safety.gate(),
    }


def _restic_version():
    from . import repo
    return repo.restic_version()


def plan_backup():
    from . import drives, repo
    s = settings.load()
    target, why = runner.where(s)
    if not target:
        return {"would_run": False, "why": why}
    rp = repo.open_repo(s, target)
    try:
        if rp.kind == "encrypted":
            if not repo.restic_bin():
                return {"would_run": False, "why": repo.MISSING_RESTIC, "kind": rp.kind}
            rp.password()
        est = rp.plan()
        gone = rp.prune_plan()
    except repo.NeedPassword as e:
        return {"would_run": False, "why": str(e), "password_needed": True, "kind": rp.kind}
    except (keyring.Unavailable, engine.Failed) as e:
        return {"would_run": False, "why": str(e), "kind": rp.kind}
    free = drives.free_bytes(target)
    est.update(would_run=not est.get("error"), kind=rp.kind, target=target,
               backup_folder=rp.sdir if rp.kind == "folders" else rp.repo, free_bytes=free,
               enough_room=free is None or free >= rp.need_room(est), links=rp.links(),
               would_remove=gone, waits=conditions.reasons(), gate=safety.gate())
    return est


def plan_restore(name, items, to=None, conflict="keep_both"):
    from . import repo
    s = settings.load()
    target, why = runner.where(s)
    if not target:
        return {"why": why}
    rp = repo.open_repo(s, target)
    try:
        v = rp.find(name)
        if not v:
            return {"why": "no version %r" % name}
        items = items or default_items(rp, v)
        with rp.opened(v, items) as view:
            r = restore.run(view, items, to=to, conflict=conflict, dry=True)
    except repo.NeedPassword as e:
        return {"why": str(e), "password_needed": True}
    except (keyring.Unavailable, engine.Failed) as e:
        return {"why": str(e)}
    r.update(version=v["name"], items=items, to=to or "original place", conflict=conflict, gate=safety.gate())
    return r


def default_items(rp, v):
    return [p for p in ("home", "root") if rp.exists(v, p)]
