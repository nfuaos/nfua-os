"""A restore runs at the next start, before the desktop and most services (nfua-restore-boot.service, early
in boot). Standard library only.

    schedule()  pending.json {id, requested, by_uid}                      (the helper, after the password)
    run()       at boot: pending.json -> running.json (attempt n), undo point, apply, last-result.json,
                then the caller restarts the computer once more so it starts from the restored system.

A restore that was interrupted (power cut) is found as running.json at the next start and run again (rsync
is repeatable; the undo point made the first time is reused); after the second failed attempt it gives up and
says so. The kernel parameter nfua-restore.skip leaves a pending restore alone for that start."""

import os
import subprocess
import time

from nfua_restore import engine, names

ATTEMPTS = 2
# The NFUA OS package ships the boot step NOT enabled (plan 3.3: system protection stays off until the user turns
# it on); the first scheduled restore enables it. This PC's user install keeps its own unit in /etc/systemd/system,
# enabled by install.py --helper: left as it is.
PACKAGED_BOOT_UNIT = "/usr/lib/systemd/system/" + names.BOOT_UNIT
BOOT_UNIT_LINK = "/etc/systemd/system/sysinit.target.wants/" + names.BOOT_UNIT


def state(ctx, name):
    return os.path.join(ctx.p(names.STATE_DIR), name)


def pending(ctx):
    return engine.read_json(state(ctx, "pending.json"))


def running(ctx):
    return engine.read_json(state(ctx, "running.json"))


def last_result(ctx):
    return engine.read_json(state(ctx, "last-result.json"))


def ensure_boot_step(ctx):
    """Enable the package's nfua-restore-boot.service when it is not enabled yet, so a scheduled restore runs at
    the next start. Nothing when it is enabled already, or when the unit is not the package's (this PC's user
    install). True when it was enabled now; engine.Failure when systemctl cannot enable it."""
    if os.path.lexists(ctx.p(BOOT_UNIT_LINK)) or not os.path.isfile(ctx.p(PACKAGED_BOOT_UNIT)):
        return False
    argv = ["systemctl"] + (["--root=" + ctx.root] if ctx.root else []) + ["enable", names.BOOT_UNIT]
    try:
        r = ctx.run(argv, capture_output=True, text=True, timeout=120)
        why = None if r.returncode == 0 else ((r.stderr or "").strip()[:300] or "exit code %d" % r.returncode)
    except (OSError, subprocess.SubprocessError) as e:
        why = str(e)
    if why:
        raise engine.Failure("Failed", "the restore step at the next start (%s) could not be switched on: %s; "
                             "nothing was scheduled" % (names.BOOT_UNIT, why))
    return True


def schedule(ctx, eng, pid, uid):
    eng.check_point(pid)
    if ensure_boot_step(ctx):
        eng.index.log("%s enabled: the scheduled restore runs at the next start" % names.BOOT_UNIT)
    req = {"id": pid, "requested": ctx.now(), "by_uid": uid, "engine": eng.kind}
    engine.write_json(state(ctx, "pending.json"), req)
    eng.index.log("restore of %s scheduled for the next start (uid %s)" % (pid, uid))
    return req


def cancel(ctx, eng):
    p = pending(ctx)
    if p is None:
        return False
    os.unlink(state(ctx, "pending.json"))
    eng.index.log("scheduled restore of %s cancelled" % p.get("id"))
    return True


def skip_requested(ctx):
    return names.SKIP_PARAM in ctx.read(os.path.join(ctx.proc, "cmdline")).split()


def run(ctx, eng, progress=None, log=print):
    """The boot step. Returns the result dict (also written to last-result.json), or None when nothing was
    pending. result["reboot"] says whether the computer must restart again."""
    p = running(ctx)
    interrupted = p is not None
    if p is None:
        p = pending(ctx)
        if p is None:
            return None
    if skip_requested(ctx):
        log("restore of %s left pending (boot option %s)" % (p.get("id"), names.SKIP_PARAM))
        return {"skipped": True, "id": p.get("id"), "reboot": False}
    p["attempt"] = int(p.get("attempt", 0)) + 1
    p["started"] = ctx.now()
    engine.write_json(state(ctx, "running.json"), p)
    try:
        os.unlink(state(ctx, "pending.json"))
    except OSError:
        pass
    res = None
    if p["attempt"] > ATTEMPTS:
        res = {"id": p.get("id"), "ok": False, "changed": bool(p.get("undo_id")), "undo_id": p.get("undo_id"),
               "message": "The restore was interrupted %d times and was given up. %s" % (
                   ATTEMPTS, ("Undo point %s holds the system as it was before." % p["undo_id"]) if p.get("undo_id")
                   else "Nothing was changed.")}
    else:
        def step(phase, pc, text):
            if phase == "undo-made":
                p["undo_id"] = text
                engine.write_json(state(ctx, "running.json"), p)
            if progress:
                progress(phase, pc, text)
        try:
            res = eng.restore(p["id"], progress=step, log=log, undo_id=p.get("undo_id"))
        except engine.Failure as e:
            if getattr(e, "changed", False):
                res = {"id": p.get("id"), "ok": False, "changed": True, "undo_id": p.get("undo_id"),
                       "message": "The restore did not finish (%s). The system was changed%s." % (
                           e.message, (": undo point %s holds it as it was before" % p["undo_id"])
                           if p.get("undo_id") else "")}
            else:
                res = {"id": p.get("id"), "ok": False, "changed": False, "undo_id": p.get("undo_id"),
                       "message": "The restore did not start (%s). Nothing was changed." % e.message}
    res.update(finished=ctx.now(), requested=p.get("requested"), by_uid=p.get("by_uid"), attempt=p["attempt"],
               interrupted_before=interrupted, result_id="%s@%d" % (p.get("id"), int(ctx.now())))
    where = res.pop("next_state_dir", None) or ctx.p(names.STATE_DIR)
    engine.write_json(os.path.join(where, "last-result.json"), res)
    for d in {where, ctx.p(names.STATE_DIR)}:
        try:
            os.unlink(os.path.join(d, "running.json"))
        except OSError:
            pass
    res["reboot"] = bool(res.get("changed"))
    log("restore of %s: %s" % (p.get("id"), res.get("message")))
    return res


def describe_time(t):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else ""
