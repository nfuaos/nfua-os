"""Every command the page runs: one table, detached starts, never awaited by the UI.

Shell apps are named by their new command (nfua-taskmgr …); `resolve()` finds them through
`nfua_common.apps.command` (new first; an old command only as the library's fallback).

Test mode (NFUA_CAD_TEST=1): a command runs only when its program resolves into one of the
folders in NFUA_CAD_STANDINS (colon list); anything else is refused and recorded. Every run is
recorded in NFUA_CAD_ACTION_LOG (JSON lines) when that is set.
"""
import json
import os
import pwd
import shlex
import shutil
import subprocess
import threading
import time
from nfua_cad import env as cadenv  # noqa: E402

HOME = pwd.getpwuid(os.getuid()).pw_dir

DEFAULTS = {
    "lock": ["loginctl", "lock-session"],
    "switch": ["dm-tool", "switch-to-greeter"],
    "signout": ["xfce4-session-logout", "--logout"],
    "password": ["nfua-accounts", "--dialog", "password"],
    "taskmgr": ["nfua-taskmgr", "--show"],
    "power:shutdown": ["shutdown-countdown"],
    "power:restart": ["xfce4-session-logout", "--reboot", "--fast"],
    "power:dialog": ["nfua-taskbar", "--shutdown-dialog"],
    "ts:taskbar": ["nfua-shell", "--restart", "taskbar"],
    "ts:desktop": ["nfua-shell", "--restart", "desktop"],
    "ts:explorer": ["nfua-shell", "--restart", "explorer"],
    "ts:wm": ["xfwm4", "--replace"],
    "ts:display": ["display-fix"],
    "status:shell": ["nfua-shell", "--status"],
}
DONE_TEXT = {
    "ts:taskbar": "Restarting the taskbar…", "ts:desktop": "Restarting the desktop…",
    "ts:explorer": "Restarting File Explorer…", "ts:wm": "Restarting the window manager…",
    "ts:display": "Fixing the display…",
}


def taskbar_power():
    """The taskbar's own power commands (its config), so both places do the same thing."""
    out = {}
    try:
        from nfua_common import paths
        path = paths.config_dir("taskbar", "config.json")    # the taskbar's own settings (~/.config/nfua/taskbar)
    except Exception:                                # noqa: BLE001 - no library: the defaults
        return out
    try:
        with open(path, encoding="utf-8") as f:
            p = (json.load(f) or {}).get("power") or {}
        for k in ("shutdown", "restart"):
            if isinstance(p.get(k), str) and p[k].strip():
                out["power:" + k] = shlex.split(p[k])
    except (OSError, ValueError, AttributeError):
        pass
    return out


def table(overrides=None):
    t = dict(DEFAULTS)
    t.update(taskbar_power())
    for k, v in (overrides or {}).items():
        if isinstance(v, str):
            v = shlex.split(v)
        if isinstance(v, list) and v:
            t[k] = [str(a) for a in v]
    return t


def resolve(prog):
    """Full path of a program. Another shell app by its NEW command first (`apps.command`: PATH, then
    ~/.local/bin; its old command only as the library's fallback); any other program on PATH, then
    in ~/.local/bin and the system folders (the session's PATH has them; a unit may not)."""
    if os.sep in prog:
        return prog if os.access(prog, os.X_OK) else None
    try:
        from nfua_common import apps
        p = apps.command(prog)
    except Exception:                                # noqa: BLE001 - no library: plain lookup
        p = shutil.which(prog)
    if p:
        return p
    if cadenv("TEST") == "1":
        return None
    for d in (os.path.join(HOME, ".local", "bin"), "/usr/local/bin", "/usr/bin", "/usr/sbin"):
        c = os.path.join(d, prog)
        if os.access(c, os.X_OK):
            return c
    return None


def _record(entry):
    log = cadenv("ACTION_LOG")
    if not log:
        return
    entry["t"] = round(time.time(), 3)
    try:
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except OSError:
        pass


def allowed(path):
    """Test mode: only stand-ins run."""
    if cadenv("TEST") != "1":
        return True
    dirs = [d for d in cadenv("STANDINS", "").split(":") if d]
    real = os.path.realpath(path)
    return any(real.startswith(os.path.realpath(d) + os.sep) for d in dirs)


def child_env():
    try:
        from nfua_common import scale
        return scale.child_env(drop_prefixes=("NFUA_CAD_",) if cadenv("TEST") != "1" else ())
    except Exception:
        return dict(os.environ)


def start(name, argv, on_exit=None, timeout=None, unit=None):
    """Start argv detached. on_exit(code or None for timeout / not started, detail) is called in
    a worker thread when the program ends or `timeout` seconds pass. Returns (ok, detail)."""
    path = resolve(argv[0])
    if not path:
        _record({"action": name, "argv": argv, "result": "not found"})
        if on_exit:
            threading.Thread(target=on_exit, args=(None, "%s is not installed" % argv[0]), daemon=True).start()
        return False, "%s is not installed" % argv[0]
    if not allowed(path):
        _record({"action": name, "argv": argv, "result": "refused (test mode, not a stand-in)", "path": path})
        return False, "refused in test mode: %s" % path
    full = [path] + list(argv[1:])
    env = child_env()
    if unit:
        try:
            from nfua_common import restart
            ok, detail = restart.start_unit(full, unit, env=env, fixed=False, description="nfua-cad: " + name)
        except Exception as e:                       # noqa: BLE001 - never let an action crash the page
            ok, detail = False, str(e)
        _record({"action": name, "argv": full, "result": "unit" if ok else "failed", "detail": detail})
        if on_exit:
            threading.Thread(target=on_exit, args=(0 if ok else 1, detail), daemon=True).start()
        return ok, detail
    try:
        p = subprocess.Popen(full, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True, cwd=HOME)
    except OSError as e:
        _record({"action": name, "argv": full, "result": "failed", "detail": str(e)})
        return False, str(e)
    _record({"action": name, "argv": full, "result": "started", "pid": p.pid})

    def waiter():
        try:
            code = p.wait(timeout)
        except subprocess.TimeoutExpired:
            code = None
            threading.Thread(target=p.wait, daemon=True).start()     # reaped whenever it ends
        if on_exit:
            on_exit(code, "")
    threading.Thread(target=waiter, daemon=True).start()
    return True, "pid %d" % p.pid
