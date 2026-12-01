"""Ref-counted on-disk active-game session record with crash recovery.

Every game start that changes shared state (Game Mode CPUs / on-off, Performance Presets,
global overlay HUD) or overlaps with one that did registers an active session in:

  ~/.local/state/nfua/games/sessions.json   {"format": 1, "active": [...], "restore": {...}}
  ~/.local/state/nfua/games/sessions.lock   flock mutex around session transitions

Only the first game's pre-session originals are stored in `restore` (never overwritten by an
overlapping second game), and restore steps run only once the last active session exits. If a
waiting process dies (SIGKILL / crash / sign-out), dead PIDs are pruned and leftover restore
steps replay on `--recover`, `--steam-watch --start`, or the next game start.
"""
import fcntl
import os
import time

from nfua_common import config, paths

from . import SHORT

_BOOT_ID = None


def session_file():
    return os.path.join(paths.state_dir(SHORT), "sessions.json")


def lock_file():
    return os.path.join(paths.state_dir(SHORT), "sessions.lock")


def _boot_id():
    global _BOOT_ID
    if _BOOT_ID is None:
        try:
            with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as f:
                _BOOT_ID = f.read().strip()
        except OSError:
            _BOOT_ID = ""
    return _BOOT_ID


def _proc_starttime(pid):
    """Process start time from /proc/<pid>/stat, or None if missing/zombie/exiting."""
    try:
        pid_i = int(pid)
    except (ValueError, TypeError):
        return None
    if pid_i <= 0:
        return None
    try:
        with open("/proc/%d/stat" % pid_i, "rb") as f:
            raw = f.read().decode("utf-8", "replace")
    except OSError:
        return None
    idx = raw.rfind(")")
    if idx < 0:
        return None
    fields = raw[idx + 1:].split()
    if len(fields) <= 19 or fields[0] in ("Z", "X"):
        return None
    return fields[19]


def is_alive(entry):
    """True if the recorded session's waiter process is still running (PID + starttime + boot_id)."""
    if not isinstance(entry, dict):
        return False
    bid = entry.get("boot_id") or ""
    cur_bid = _boot_id()
    if bid and cur_bid and bid != cur_bid:
        return False
    st = _proc_starttime(entry.get("pid"))
    if st is None:
        return False
    recorded_st = entry.get("starttime") or ""
    if recorded_st and st != recorded_st:
        return False
    return True


def _with_lock(fn):
    lf = lock_file()
    os.makedirs(os.path.dirname(lf), exist_ok=True)
    fd = os.open(lf, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        return fn()
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _read():
    d = config.read(session_file())
    if not isinstance(d, dict):
        return {"format": 1, "active": [], "restore": {}}
    active = [e for e in (d.get("active") or []) if isinstance(e, dict)]
    restore = {k: v for k, v in (d.get("restore") or {}).items()
               if isinstance(k, str) and isinstance(v, dict) and isinstance(v.get("argv"), list)}
    return {"format": 1, "active": active, "restore": restore}


def _write(data):
    sf = session_file()
    if not data["active"] and not data["restore"]:
        try:
            os.remove(sf)
        except FileNotFoundError:
            pass
        return
    os.makedirs(os.path.dirname(sf), exist_ok=True)
    config.atomic_write(sf, {"format": 1, "active": data["active"], "restore": data["restore"]})


def _is_gamemode_off(step):
    argv = step.get("argv") or []
    return "--off" in argv and any("gamemode" in a for a in argv)


def step_key(step):
    """Stable resource key for deduplicating restore steps across overlapping games."""
    argv = step.get("argv") or []
    joined = " ".join(argv)
    if "--set" in argv and any(a.startswith("cpu_mode=") for a in argv):
        return "cpu_mode"
    if "--set" in argv and any(a.startswith("hud_preset=") for a in argv):
        return "hud_preset"
    if "--restore" in argv:
        return "preset"
    if "--on" in argv and "gamemode" in joined:
        return "gamemode"
    return "step:" + (step.get("what") or joined)


def has_active():
    """Fast read-only check whether any recorded game session is currently alive."""
    if not os.path.isfile(session_file()):
        return False
    return any(is_alive(e) for e in _read()["active"])


def recover(run_steps_fn):
    """Replay leftover restore steps if no active recorded session is alive."""
    if not os.path.isfile(session_file()):
        return []

    def op():
        data = _read()
        alive = [e for e in data["active"] if is_alive(e)]
        if alive:
            if len(alive) != len(data["active"]):
                data["active"] = alive
                _write(data)
            return []
        steps = list(data["restore"].values())
        _write({"format": 1, "active": [], "restore": {}})
        return run_steps_fn(steps) if steps else []

    return _with_lock(op)


def acquire(game_id, before_steps, after_steps, run_steps_fn=None):
    """Register an active game session and persist restore steps before running before_steps.

    Returns (session_id, effective_before_steps, other_active).
    """
    def op():
        data = _read()
        alive = [e for e in data["active"] if is_alive(e)]
        if not alive and data["restore"]:
            stale = list(data["restore"].values())
            data = {"format": 1, "active": [], "restore": {}}
            _write(data)
            if run_steps_fn is not None:
                run_steps_fn(stale)
        other_active = bool(alive)
        eff_before = []
        skipped_gm_off = False
        for s in before_steps:
            if other_active and _is_gamemode_off(s):
                skipped_gm_off = True
                continue
            eff_before.append(s)
        for s in after_steps:
            k = step_key(s)
            if skipped_gm_off and k == "gamemode":
                continue
            data["restore"].setdefault(k, {"what": s["what"], "argv": list(s["argv"])})
        pid = os.getpid()
        sid = "%d-%d" % (pid, time.monotonic_ns())
        alive.append({
            "id": sid,
            "game": game_id,
            "pid": pid,
            "starttime": _proc_starttime(pid) or "",
            "boot_id": _boot_id(),
            "started": int(time.time()),
        })
        data["active"] = alive
        _write(data)
        return sid, eff_before, other_active

    return _with_lock(op)


def release(session_id, run_steps_fn):
    """Unregister SESSION_ID; run restore steps only when the last active session exits."""
    def op():
        data = _read()
        alive = [e for e in data["active"] if e.get("id") != session_id and is_alive(e)]
        data["active"] = alive
        if alive:
            _write(data)
            return []
        steps = list(data["restore"].values())
        _write({"format": 1, "active": [], "restore": {}})
        return run_steps_fn(steps) if steps else []

    return _with_lock(op)
