"""The window's own list of finished jobs (History page): ~/.local/state/nfua/install/history.jsonl,
one JSON object per line, newest last. The root helper keeps its own log as root."""

import json
import os
import time

KEEP = 500


def path():
    try:
        from nfua_common import paths
        d = paths.state_dir("install")
    except Exception:
        d = os.path.join(os.path.expanduser("~"), ".local", "state", "nfua", "install")
    return os.path.join(d, "history.jsonl")


def add(op, packages, result, extra=None):
    e = {"t": time.time(), "op": op, "packages": list(packages)[:200], "ok": bool(result.get("ok")),
         "rc": result.get("rc"), "cancelled": bool(result.get("cancelled"))}
    e.update(extra or {})
    p = path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    rows = read()
    rows.append(e)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for r in rows[-KEEP:]:
            f.write(json.dumps(r) + "\n")
    os.replace(tmp, p)
    return e


def read():
    try:
        with open(path(), encoding="utf-8") as f:
            out = []
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
            return out
    except OSError:
        return []
