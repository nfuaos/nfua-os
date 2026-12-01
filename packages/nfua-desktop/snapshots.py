"""Saved desktop icon layouts (2026-11-20, the user: "someone 20 years stacking them ... he can
restore").  No Qt in here, so it can be tested on its own.

A snapshot = the places of the icons on the desktop for one screen + icon size, the time, the
screen key ("25x10@152x202"), the number of icons, a name (Save icon layout...) or the reason it
was taken by itself ("Before Sort by name", "Daily").  Files: <config dir>/layouts/<stamp>.json,
written atomically.

Taken by themselves: once a day when anything moved, and always just before something that moves
many icons at once (Sort by, Auto arrange on, Align to grid on, another icon size, another screen
size, more than MANY icons coming or going in one go, a restore).  Kept: the newest KEEP automatic
ones + the newest of each month for a year; named ones are never removed; a snapshot equal to the
newest one is not written again.
"""
import json
import math
import os
import time

KEEP = 20
MONTHS = 12
MANY = 10
DAY = 24 * 3600


def folder(config_dir):
    return os.path.join(config_dir, "layouts")


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


MAX_BYTES = 4 * 1024 * 1024        # a layout file is a few KB; anything this big is not one
MAX_CELLS = 10000                  # columns / rows / a cell number beyond this is not a screen
MAX_TEXT = 200                     # name / reason / screen key shown in menus and the list


def _num(v):
    """A finite number (not a bool), else None."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    v = float(v)
    return v if math.isfinite(v) else None


def _text(v):
    """A short one-line text, else None (a menu entry or a list cell must never get anything else)."""
    if not isinstance(v, str):
        return None
    v = "".join(c if c.isprintable() else " " for c in v).strip()
    return v[:MAX_TEXT] or None


def clean(d):
    """A snapshot as read from a file, checked field by field (an imported file can hold anything):
    places that are not [x, y] cell numbers are dropped, sizes and the time are numbers in range,
    texts are short single lines.  Returns the snapshot, or None when no place is usable."""
    if not isinstance(d, dict) or not isinstance(d.get("pos"), dict):
        return None
    places = {}
    for k, v in d["pos"].items():
        if isinstance(k, str) and k and isinstance(v, (list, tuple)) and len(v) == 2:
            x, y = _num(v[0]), _num(v[1])
            if x is not None and y is not None and 0 <= x < MAX_CELLS and 0 <= y < MAX_CELLS:
                places[k] = [x, y]
    if not places:
        return None
    out = {"version": 1, "pos": places, "count": len(places)}
    t = _num(d.get("time"))
    out["time"] = t if t is not None and 0 <= t < 32503680000 else 0.0      # up to the year 3000
    for key, axis in (("cols", 0), ("rows", 1)):
        n = _num(d.get(key))
        out[key] = int(n) if n is not None and 1 <= n <= MAX_CELLS and n == int(n) else \
            int(max(p[axis] for p in places.values())) + 1
    out["screen"] = _text(d.get("screen")) or "%dx%d" % (out["cols"], out["rows"])
    out["reason"] = _text(d.get("reason")) or ""
    name = _text(d.get("name"))
    if name:
        out["name"] = name
    return out


def _read(path):
    try:
        if os.path.getsize(path) > MAX_BYTES:
            return None
        with open(path, encoding="utf-8") as f:
            d = clean(json.load(f))
    except (OSError, ValueError, RecursionError):
        return None
    if d is None:
        return None
    d["file"] = path
    return d


def all_snapshots(config_dir):
    """Every readable snapshot, newest first."""
    d = folder(config_dir)
    try:
        names = [n for n in os.listdir(d) if n.endswith(".json")]
    except OSError:
        return []
    out = [s for s in (_read(os.path.join(d, n)) for n in names) if s is not None]
    return sorted(out, key=lambda s: s.get("time", 0), reverse=True)


def title(s):
    return s.get("name") or s.get("reason") or "Saved layout"


def take(config_dir, key, cols, rows, pos, live, reason="", name=None, now=None):
    """Write a snapshot of `pos` (only the icons in `live`) unless it equals the newest one.
    Returns its path, or None when nothing was written."""
    now = time.time() if now is None else now
    places = {i: [round(pos[i][0], 4), round(pos[i][1], 4)] for i in live if i in pos}
    if not places:
        return None
    if not name:
        newest = all_snapshots(config_dir)
        if newest and newest[0].get("screen") == key and newest[0].get("pos") == places:
            return None                                   # the same as the newest: not again
    snap = {"version": 1, "time": now, "screen": key, "cols": int(cols), "rows": int(rows),
            "count": len(places), "pos": places, "reason": reason}
    if name:
        snap["name"] = name
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + "-%03d" % (int(now * 1000) % 1000)
    path = os.path.join(folder(config_dir), "%s-%s.json" % (stamp, "named" if name else "auto"))
    n = 1
    while os.path.exists(path):
        path = path[:-5] + "-%d.json" % n
        n += 1
    _write(path, snap)
    prune(config_dir, now)
    return path


def prune(config_dir, now=None):
    """Automatic snapshots: the newest KEEP + the newest of each of the last MONTHS months."""
    now = time.time() if now is None else now
    autos = [s for s in all_snapshots(config_dir) if not s.get("name")]
    keep = {s["file"] for s in autos[:KEEP]}
    months = {}
    for s in autos:                                        # newest first: the first per month wins
        t = time.localtime(s.get("time", 0))
        m = (t.tm_year, t.tm_mon)
        if m not in months and now - s.get("time", 0) <= 366 * DAY:
            months[m] = s["file"]
    keep |= set(months.values())
    for s in autos:
        if s["file"] not in keep:
            try:
                os.remove(s["file"])
            except OSError:
                pass


def daily_due(config_dir, key, pos, live, now=None):
    """True when the newest snapshot is older than a day and the layout differs from it."""
    now = time.time() if now is None else now
    snaps = all_snapshots(config_dir)
    if snaps and now - snaps[0].get("time", 0) < DAY:
        return False
    places = {i: [round(pos[i][0], 4), round(pos[i][1], 4)] for i in live if i in pos}
    return not snaps or snaps[0].get("pos") != places


def rename(snap, name):
    s = dict(snap)
    path = s.pop("file")
    s["name"] = name.strip() or None
    if not s["name"]:
        s.pop("name")
    _write(path, s)


def delete(snap):
    try:
        os.remove(snap["file"])
    except OSError:
        pass


def export(snap, path):
    s = dict(snap)
    s.pop("file", None)
    _write(path, s)


def import_file(config_dir, path, now=None):
    """Add a snapshot exported elsewhere (kept as a named one).  Returns it, or None."""
    s = _read(path)
    if s is None:
        return None
    s.pop("file", None)
    s["name"] = s.get("name") or ("Imported " + time.strftime("%Y-%m-%d", time.localtime(now or time.time())))
    s["time"] = time.time() if now is None else now
    dst = os.path.join(folder(config_dir), time.strftime("%Y%m%d-%H%M%S", time.localtime(s["time"])) + "-imported.json")
    _write(dst, s)
    return _read(dst)


def places_for(snap, cols, rows):
    """{id: (gx, gy)} of the snapshot on a grid of cols x rows (another screen size: scaled to the
    nearest cells), and whether it was scaled."""
    sc, sr = int(snap.get("cols") or cols), int(snap.get("rows") or rows)
    scaled = (sc, sr) != (cols, rows)
    out = {}
    for i, (gx, gy) in snap["pos"].items():
        if scaled:
            gx = gx * (cols - 1) / max(sc - 1, 1) if sc > 1 else gx
            gy = gy * (rows - 1) / max(sr - 1, 1) if sr > 1 else gy
            gx, gy = round(gx), round(gy)
        out[i] = (min(max(float(gx), 0.0), cols - 1.0), min(max(float(gy), 0.0), rows - 1.0))
    return out, scaled


def restore(lay, snap, live):
    """Put every icon of `live` that the snapshot knows back in its place (two on one cell: the
    later one to the nearest free cell); icons added since go to the first free cells.  Returns
    (placed, missing, scaled): icons placed from it, icons it had that no longer exist."""
    places, scaled = places_for(snap, lay.cols, lay.rows)
    live = list(live)
    taken = set()
    placed = 0
    for i in live:
        if i in places:
            gx, gy = places[i]
            s = lay.slot_at(gx, gy)
            if s in taken:
                s = lay.nearest_free(taken, (gx, gy))
                gx, gy = s
            taken.add(lay.slot_at(gx, gy))
            lay._set(i, gx, gy)
            placed += 1
    for i in live:
        if i not in places:
            s = lay.first_free(taken)
            taken.add(s)
            lay._set(i, *s)
    missing = len([i for i in places if i not in set(live)])
    lay.take_changed()
    return placed, missing, scaled


def recover(positions_path, config_dir):
    """positions.json damaged (there but not readable): rebuild it from the newest snapshot.
    Returns that snapshot, or None (the file is fine, absent, or there is no snapshot)."""
    if not os.path.exists(positions_path):
        return None
    try:
        with open(positions_path, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("layouts"), dict):
            return None
    except (OSError, ValueError):
        pass
    snaps = all_snapshots(config_dir)
    if not snaps:
        return None
    s = snaps[0]
    try:
        os.replace(positions_path, positions_path + ".damaged-%d" % int(time.time()))
    except OSError:
        pass
    _write(positions_path, {"version": 1, "last": s["screen"],
                            "layouts": {s["screen"]: {"cols": s["cols"], "rows": s["rows"], "pos": s["pos"]}}})
    return s


def moved_many(before_live, after_live):
    """More than MANY icons came or went in one go."""
    return len(set(before_live) ^ set(after_live)) > MANY


def describe(s):
    """"name or reason - date" for a menu entry."""
    return "%s  -  %s" % (title(s), time.strftime("%Y-%m-%d %H:%M", time.localtime(s.get("time", 0))))
