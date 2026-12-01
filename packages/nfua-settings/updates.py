"""Settings > Update & security > Update: the front of App Installer's update engine (no Qt here).

ONE engine (brief notes/briefs/nfua-updates.md): `nfua-install --updates ACTION … [--json | --json-progress]`
does every check, install, undo, clean and the automatic-update switch, through its root helper and
password prompt; Settings never runs apt itself. Started through nfua_common.apps.run_args.

    state()            `--updates list --json`: last_checked, sections (NFUA OS / Ubuntu) with their updates,
                       counts, held, auto {enabled, installed, schedule, day, time, what, mode}, sets, helper.can
    history()          `--updates history --json`: sets [{id, time, source, changes, undoable}], apt
    clean_plan()       `--updates clean --plan --json`: {items: [{kind, name, bytes}], bytes}
    job_args(action…)  the argv of a job whose JSON lines the page follows (check, install, undo ID, clean)
    auto_set(on) / auto_option(key, value)   `--updates auto on|off` / `--updates auto set KEY=VALUE`
"""
import json

import store
import wire  # noqa: F401  (finds the library)
from model import SetError

APP = "nfua-install"
EXIT_OK, EXIT_FAILED, EXIT_USAGE, EXIT_CONFIRM, EXIT_REFUSED = 0, 1, 2, 3, 4
SCHEDULES = [("daily", "Every day"), ("weekly", "Every week")]
WHATS = [("security", "Security updates only"), ("all", "All updates")]
MODES = [("notify", "Check and tell me"), ("install", "Check and install")]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def command(*args):
    """[nfua-install, --updates, *args] or None when App Installer is not installed."""
    from nfua_common import apps
    return apps.run_args(APP, "--updates", *args)


def installed():
    from nfua_common import apps
    return apps.run_args(APP) is not None


def _json(*args, timeout=60):
    argv = command(*args)
    if not argv:
        raise store.Missing("App Installer (nfua-install) is not installed")
    rc, out, err = store.run_split(argv, timeout=timeout)
    try:
        return json.loads(out)
    except ValueError:
        line = (err or out).strip().splitlines()
        raise store.Missing("nfua-install --updates %s gave no answer (%s)" % (
            " ".join(args), line[-1] if line else "exit code %s" % rc))


CACHE_S = 3.0
_cache = {"at": 0.0, "data": None}


def state(fresh=False):
    """One reading serves a whole page build (its items each ask): kept CACHE_S seconds."""
    import time
    now = time.monotonic()
    if not fresh and _cache["data"] is not None and now - _cache["at"] < CACHE_S:
        return _cache["data"]
    d = _json("list", "--json")
    _cache.update(at=now, data=d)
    return d


def forget():
    _cache["data"] = None


def history():
    return _json("history", "--json")


def clean_plan():
    return _json("clean", "--plan", "--json", timeout=120)


def job_args(*args):
    argv = command(*args, "--json-progress")
    if not argv:
        raise SetError("App Installer (nfua-install) is not installed")
    return argv


def _run_change(*args):
    argv = command(*args)
    if not argv:
        raise SetError("App Installer (nfua-install) is not installed")
    rc, out, err = store.run_split(argv, timeout=120)
    if rc != 0:
        line = (err or out).strip().splitlines()
        try:
            j = json.loads(out.strip().splitlines()[-1])
            msg = j.get("message")
        except (ValueError, IndexError, AttributeError):
            msg = None
        raise SetError(msg or (line[-1] if line else "nfua-install refused (exit code %s)" % rc))
    forget()
    store.log_change("automatic updates", "", " ".join(args), "nfua-install --updates")


def auto_set(on):
    _run_change("auto", "on" if on else "off")


def auto_option(key, value):
    _run_change("auto", "set", "%s=%s" % (key, value))


def human_bytes(n):
    n = float(n or 0)
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "bytes" else ("%.1f %s" % (n, unit))
        n /= 1024.0


def when(ts):
    """'Last checked' text: today / yesterday / a date, from a Unix time (None: never)."""
    if not ts:
        return "never"
    import time
    t = time.localtime(ts)
    today = time.localtime()
    from nfua_common import fmt
    try:
        clock = fmt.time_text(t) if hasattr(fmt, "time_text") else time.strftime("%H:%M", t)
    except Exception:
        clock = time.strftime("%H:%M", t)
    if t.tm_yday == today.tm_yday and t.tm_year == today.tm_year:
        return "today, %s" % clock
    return "%s, %s" % (time.strftime("%d.%m.%Y", t), clock)
