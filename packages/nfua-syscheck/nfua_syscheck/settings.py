"""Settings, ignore list, and watchdog history for System Check (`nfua_common.cli` + `paths`)."""
import json
import os
import time

from nfua_common import cli, config, paths

from . import CFG_APP, STATE_APP, safety

KEYS = {
    "theme": cli.Word("follow", ("follow", "light", "dark"), "look: follow the apps setting, or light / dark"),
    "watchdog_enabled": cli.Bool(False, "opt-in 2-3 hour background watchdog timer (disabled by default)"),
    "watchdog_mode": cli.Word("notify", ("notify", "autoclose"), "watchdog action: notify in Action Center or auto-close stuck hidden GPU apps"),
    "watchdog_hours": cli.Int(2, 2, 3, "watchdog check cadence in hours (2 or 3)"),
    "idle_minutes": cli.Int(30, 5, 240, "minutes idle with 0 mapped windows before flagging hidden GPU process"),
}


def path():
    return os.path.join(paths.config_dir(CFG_APP), "settings.json")


def ignore_path():
    return os.path.join(paths.config_dir(CFG_APP), "ignore.json")


def history_path():
    return os.path.join(paths.state_dir(STATE_APP), "history.json")


def load():
    return cli.effective(KEYS, config.read(path()))


def save(changes):
    vals = {k: cli.parse(KEYS, k, v) for k, v in changes.items()}
    p = path()
    if not safety.can_write_config(p):
        raise PermissionError(safety.gate() or "Refused in read-only session.")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    config.merge_write(p, vals, replace_broken=True)
    return vals


def load_ignore():
    p = ignore_path()
    data = config.read(p)
    if isinstance(data, dict) and isinstance(data.get("apps"), list):
        return sorted({str(x).strip().lower() for x in data["apps"] if str(x).strip()})
    if isinstance(data, list):
        return sorted({str(x).strip().lower() for x in data if str(x).strip()})
    return []


def add_ignore(app_key):
    key = str(app_key or "").strip().lower()
    if not key:
        return load_ignore()
    p = ignore_path()
    if not safety.can_write_config(p):
        raise PermissionError(safety.gate() or "Refused in read-only session.")
    cur = set(load_ignore())
    cur.add(key)
    items = sorted(cur)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    config.atomic_write(p, json.dumps({"apps": items}, indent=2) + "\n")
    return items


def remove_ignore(app_key):
    key = str(app_key or "").strip().lower()
    p = ignore_path()
    if not safety.can_write_config(p):
        raise PermissionError(safety.gate() or "Refused in read-only session.")
    items = [x for x in load_ignore() if x != key]
    os.makedirs(os.path.dirname(p), exist_ok=True)
    config.atomic_write(p, json.dumps({"apps": items}, indent=2) + "\n")
    return items


def load_history(limit=100):
    p = history_path()
    data = config.read(p)
    if isinstance(data, list):
        return data[-limit:]
    return []


def append_history(entry):
    p = history_path()
    if not safety.can_write_config(p):
        return False
    rows = load_history(limit=200)
    rec = dict(entry)
    rec.setdefault("ts", int(time.time()))
    rec.setdefault("time", time.strftime("%Y-%m-%d %H:%M:%S"))
    rows.append(rec)
    rows = rows[-200:]
    os.makedirs(os.path.dirname(p), exist_ok=True)
    config.atomic_write(p, json.dumps(rows, indent=2) + "\n")
    return True
