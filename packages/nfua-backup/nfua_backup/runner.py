"""One backup run as its own process (`nfua-backup --run` from the window or a person,
`--scheduled` from the timer): one at a time (a lock), progress and the result in the state file
(`~/.local/state/nfua/backup/state.json`), which the window reads.

A scheduled run waits (up to `wait_minutes`) for the drive to be connected and for Game Mode /
power saving to end; a run started by hand does not wait: it says why it cannot run, and
`--anyway` skips the Game Mode / power check (the window asks first).
"""
import fcntl
import json
import os
import signal
import time

from nfua_common import config, paths

from . import CFG_APP, conditions, drives, engine, keyring, notify, safety, schedule, settings

HISTORY = 30


def state_path():
    return os.path.join(paths.state_dir(CFG_APP), "state.json")


def read_state():
    try:
        with open(state_path(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(**changes):
    os.makedirs(os.path.dirname(state_path()), exist_ok=True)
    d = read_state()
    for k, v in changes.items():
        if v is None:
            d.pop(k, None)
        else:
            d[k] = v
    config.atomic_write(state_path(), d)
    return d


def lock_path():
    try:
        d = paths.runtime_dir(CFG_APP, create=True)
    except RuntimeError:
        d = paths.state_dir(CFG_APP, create=True)
    return os.path.join(d, "run.lock")


def take_lock():
    fd = os.open(lock_path(), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    os.ftruncate(fd, 0)
    os.write(fd, str(os.getpid()).encode())
    return fd


def running_pid():
    """The pid of a run in progress, or None (the lock is held only while a run lives)."""
    p = lock_path()
    try:
        fd = os.open(p, os.O_RDONLY)
    except OSError:
        return None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            fcntl.flock(fd, fcntl.LOCK_UN)
            return None
        except OSError:
            pass
        try:
            return int(os.read(fd, 32).decode().strip() or 0) or None
        except ValueError:
            return None
    finally:
        os.close(fd)


def is_our_run(pid):
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            argv = f.read().split(b"\0")
    except OSError:
        return False
    return any(a in (b"--run", b"--scheduled") for a in argv) and \
        any(a.endswith((b"run.py", b"nfua-backup")) for a in argv)


def cancel():
    safety.require()
    pid = running_pid()
    if not pid:
        return "no backup is running"
    if not is_our_run(pid):
        return "process %d is not a backup run" % pid
    os.kill(pid, signal.SIGTERM)
    return None


def remembered():
    return config.read(settings.drive_path()) or {}


def remember(target):
    """Store the drive identity of a newly chosen target."""
    info = drives.identify(target)
    keep = {k: info.get(k) for k in ("uuid", "label", "source", "fstype", "subpath", "mount", "network")}
    keep["path"] = os.path.realpath(target)
    os.makedirs(os.path.dirname(settings.drive_path()), exist_ok=True)
    config.atomic_write(settings.drive_path(), keep)
    return keep


def set_target(path):
    """Choose a backup location (checks it, remembers its drive)."""
    if not path:
        settings.save({"target": ""})
        try:
            os.unlink(settings.drive_path())
        except OSError:
            pass
        return None
    real = os.path.realpath(os.path.expanduser(path))
    if not os.path.isdir(real):
        raise safety.Refused("not a folder: %s" % path)
    if not os.access(real, os.W_OK):
        raise safety.Refused("this folder cannot be written: %s" % path)
    h = settings.home()
    if real in ("/", h):
        raise safety.Refused("pick a folder or drive of its own, not %s itself" % real)
    settings.save({"target": real})
    return remember(real)


def where(s=None):
    """(target folder now, None) or (None, why)."""
    s = s or settings.load()
    rem = remembered()
    if s.get("target") and rem.get("path") and os.path.realpath(s["target"]) != rem["path"]:
        rem = {}                     # the file was edited by hand: trust the path
    return drives.resolve(s.get("target"), rem)


def _try_mount(rem):
    """Ask udisks to mount a remembered USB drive (no root: udisks' own rules)."""
    if safety.in_harness() or not rem.get("uuid") or rem.get("network"):
        return
    import shutil
    import subprocess
    b = shutil.which("udisksctl")
    if b:
        subprocess.run([b, "mount", "--no-user-interaction", "-b", "/dev/disk/by-uuid/" + rem["uuid"]],
                       capture_output=True, timeout=30)


def run(scheduled=False, anyway=False, out=None):
    """The whole run. Returns (exit code, result dict)."""
    say = out or (lambda d: None)
    from . import repo as repomod
    why = safety.gate()
    if why:
        return 1, {"done": False, "why": why}
    try:
        schedule.migrate_legacy(settings.load())
    except (OSError, safety.Refused, ValueError):
        pass
    fd = take_lock()
    if fd is None:
        return 1, {"done": False, "why": "a backup is already running"}
    stop = {"now": False}
    bk = {"obj": None}

    def on_term(*_):
        stop["now"] = True
        if bk["obj"]:
            bk["obj"].cancel()
    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)
    s = settings.load()
    started = time.time()
    write_state(running={"pid": os.getpid(), "started": started, "phase": "starting", "percent": 0,
                         "scheduled": scheduled})
    result = {"done": False, "started": started, "scheduled": scheduled}
    try:
        deadline = time.time() + 60 * (s.get("wait_minutes", 120) if scheduled else 0)
        tried_mount = False
        while True:
            target, why = where(s)
            if target is None and not tried_mount:
                tried_mount = True
                _try_mount(remembered())
                target, why = where(s)
            waits = [] if anyway else conditions.reasons()
            if target and not waits:
                break
            reason = why or ("Waiting: " + ", ".join(waits))
            if not scheduled:
                if target and waits:
                    reason = "Not started: %s. Choose Back up now again to back up anyway." % ", ".join(waits)
                    result.update(why=reason, waiting=waits)
                else:
                    result.update(why=reason)
                return 1, result
            if time.time() >= deadline or stop["now"]:
                result.update(why=reason + " (gave up waiting)", skipped=True)
                return 1, result
            write_state(running={"pid": os.getpid(), "started": started, "phase": "waiting", "percent": 0,
                                 "scheduled": True, "why": reason})
            for _ in range(60):
                if stop["now"]:
                    break
                time.sleep(1)
        rem = remembered()
        if not rem and s.get("target"):
            try:
                remember(target)
            except OSError:
                pass
        from . import repo as repomod
        rp = repomod.open_repo(s, target)
        if rp.kind == "encrypted":
            if not repomod.restic_bin():
                raise engine.Failed(repomod.MISSING_RESTIC)
            rp.password()                        # NeedPassword before any counting
        write_state(running={"pid": os.getpid(), "started": started, "phase": "counting", "percent": 0,
                             "scheduled": scheduled, "target": target})
        est = rp.plan()
        if est.get("error"):
            result.update(why=est["error"])
            return 1, result
        free = drives.free_bytes(target)
        need = rp.need_room(est)
        if free is not None and free < need:
            from nfua_common import fmt
            result.update(why="Not enough room on the backup drive: %s needed, %s free. Remove older versions "
                              "or pick a bigger drive." % (fmt.size(need), fmt.size(free)))
            return 1, result

        def progress(d):
            d = dict(d, pid=os.getpid(), started=started, scheduled=scheduled, target=target,
                     bytes_total=est["bytes"], bytes_new=est["bytes_new"])
            write_state(running=d)
            say(d)
        bk["obj"] = rp
        if stop["now"]:
            result.update(why="cancelled")
            return 1, result
        res = rp.backup(est, progress, lambda: stop["now"])
        res.pop("warning_list", None)
        result.update(done=True, target=target, kind=rp.kind, **res)
        return 0, result
    except repomod.NeedPassword as e:
        result.update(why=str(e), need_password=True)
        return 1, result
    except (keyring.Unavailable, engine.Failed, safety.Refused) as e:
        result.update(why=str(e))
        return 1, result
    except OSError as e:
        result.update(why="%s" % e)
        return 1, result
    except Exception as e:                     # keyring missing, restic gone: said, never a traceback
        result.update(why="%s" % e)
        return 1, result
    finally:
        result["finished"] = time.time()
        st = read_state()
        hist = ([result] + st.get("history", []))[:HISTORY]
        changes = {"running": None, "history": hist}
        if not result.get("skipped") or result.get("done"):
            changes["last"] = result
        if result.get("done"):
            changes["last_ok"] = result
        write_state(**changes)
        _tell(s, result)
        os.close(fd)


def _tell(s, r):
    if not s.get("notify", True):
        return
    if r.get("done"):
        from nfua_common import fmt
        body = "%s files, %s new" % (fmt.num(r.get("files", 0)), fmt.size(r.get("bytes_new", 0)))
        if r.get("warnings"):
            body += "; %d could not be read" % r["warnings"]
        notify.send("Backup finished", body)
    elif r.get("why") and r.get("why") != "cancelled" and (r.get("scheduled") or not r.get("waiting")):
        notify.send("Backup did not run" if r.get("skipped") else "Backup failed", r["why"], urgent=True)
