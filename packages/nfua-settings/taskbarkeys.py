"""The taskbar's own table of settings (`nfua-taskbar --keys`), read once per page build.

    keys()       [{"key", "values", "default", "what"}] in the taskbar's order (its Markdown table)
    kind(row)    ("toggle",) / ("choice", [values]) / ("number", lo, hi) / ("float", lo, hi) /
                 ("text",) / ("json",)

The launcher did not pass --keys on before (2026-11-16): then `python3 <apps>/nfua-taskbar/
taskbar.py --keys` is asked instead. Nothing here writes; the page writes through --set.
"""
import re

import store

_cache = {}


def _commands():
    exe = store.tool("nfua-taskbar")
    if exe:
        yield [exe, "--keys"]
    import os
    path = store.project("nfua-taskbar", "taskbar.py")
    if os.path.isfile(path):
        yield ["/usr/bin/python3", path, "--keys"]


def parse(text):
    rows = []
    for ln in text.splitlines():
        if not ln.startswith("| `"):
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", ln.strip().strip("|"))]
        if len(cells) < 4:
            continue
        key = cells[0].strip("`")
        default = cells[2]
        if default.startswith("`") and default.endswith("`"):
            default = default[1:-1]
        rows.append({"key": key, "values": cells[1].replace("\\|", "|"), "default": default,
                     "what": cells[3].replace("\\|", "|")})
    return rows


def keys(fresh=False):
    """The table, or raises store.Missing with the reason."""
    if "rows" in _cache and not fresh:
        return _cache["rows"]
    why = "nfua-taskbar is not installed"
    for cmd in _commands():
        rc, out = store.run(cmd, timeout=10)
        rows = parse(out) if rc == 0 else []
        if rows:
            _cache["rows"] = rows
            return rows
        why = "`%s` printed no table" % " ".join(cmd[-2:])
    raise store.Missing(why)


def kind(row):
    v = row["values"]
    if v == "true / false":
        return ("toggle",)
    m = re.match(r"whole number (-?\d+) to (-?\d+)$", v)
    if m:
        return ("number", int(m.group(1)), int(m.group(2)))
    m = re.match(r"number (-?[\d.]+) to (-?[\d.]+)$", v)
    if m:
        return ("float", float(m.group(1)), float(m.group(2)))
    if re.match(r"^[a-z_]+( / [a-z_]+)+$", v):
        return ("choice", [x.strip() for x in v.split("/")])
    if v.startswith("JSON"):
        return ("json",)
    return ("text",)
