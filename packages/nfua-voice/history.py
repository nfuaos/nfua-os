"""The recent voice commands, read from the daemon's log (standard library only).

    history.read(limit=30)   # [{"time", "heard", "ok", "say", "dry_run"}], newest first

Log lines it understands (voiced.py writes them):
    [2026-11-19 11:30:00] heard 'Open Paint.' in 120 ms -> OK: Opening Paint
    [2026-11-19 11:31:00] confirmed 'next track' -> OK: Next track (dry run)
"""
import ast
import os
import re

import wire  # first: finds the library

LINE = re.compile(r"^\[([0-9: -]{19})\] (heard|confirmed) (.+?)(?: in \d+ ms)?(?: \[[a-z?]+\])? -> (OK|NO): (.*)$")


def log_files():
    """The new log, else the old-named one (before the first command under the new name)."""
    new = wire.log_path()
    if os.path.exists(new):
        return [new]
    return [p for p in wire.old_log_paths() if os.path.exists(p)]


def parse_line(line):
    m = LINE.match(line.rstrip("\n"))
    if not m:
        return None
    try:
        heard = ast.literal_eval(m.group(3))
    except (ValueError, SyntaxError):
        return None
    if not isinstance(heard, str):
        return None
    say = m.group(5)
    dry = say.endswith(" (dry run)")
    say = re.sub(r"( \(fixed: .*?\))?( \(dry run\))?$", "", say)
    return {"time": m.group(1), "heard": heard.strip(), "ok": m.group(4) == "OK", "say": say, "dry_run": dry,
            "kind": m.group(2)}


def read(limit=30, files=None):
    out = []
    for path in files or log_files():
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    e = parse_line(line)
                    if e:
                        out.append(e)
        except OSError:
            continue
    return list(reversed(out))[:limit]
