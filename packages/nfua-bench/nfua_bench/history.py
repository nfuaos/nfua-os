"""Local benchmark history & before/after Elo delta comparison (`~/.local/share/nfua/bench/history.json`)."""
import os
import time
import uuid

from nfua_common import config, paths

from . import DATA_APP, scoring

MAX_RUNS = 100


def path():
    return os.path.join(paths.data_dir(DATA_APP, create=False), "history.json")


def _is_valid_run(r):
    return isinstance(r, dict) and ("total_elo" in r or "total_points" in r)


def _is_elo_run(r):
    if not isinstance(r, dict):
        return False
    if "total_elo" in r:
        return True
    ver = str(r.get("index_version") or "")
    if ver.startswith("NFUA-IDX v3"):
        return True
    return int(r.get("total_points") or 0) <= 4500


def load():
    """Return list of saved run dicts (oldest -> newest)."""
    p = path()
    raw = config.read(p)
    if isinstance(raw, dict) and isinstance(raw.get("runs"), list):
        return [r for r in raw["runs"] if _is_valid_run(r)]
    if isinstance(raw, list):
        return [r for r in raw if _is_valid_run(r)]
    return []


def save_run(result):
    """Append RESULT to history.json atomically and return the saved entry."""
    entry = dict(result)
    entry.setdefault("id", uuid.uuid4().hex[:10])
    entry.setdefault("timestamp", int(time.time()))
    entry.setdefault("iso_time", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(entry["timestamp"])))
    runs = load()
    runs.append(entry)
    if len(runs) > MAX_RUNS:
        runs = runs[-MAX_RUNS:]
    p = path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    config.atomic_write(p, {"format": 1, "runs": runs})
    return entry


def update_run(run_id, updates):
    """Update fields on an existing run entry in history.json atomically."""
    if not run_id or not isinstance(updates, dict):
        return None
    runs = load()
    updated = None
    for idx in range(len(runs) - 1, -1, -1):
        if runs[idx].get("id") == run_id:
            runs[idx] = dict(runs[idx], **updates)
            updated = runs[idx]
            break
    if updated is not None:
        p = path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        config.atomic_write(p, {"format": 1, "runs": runs})
    return updated


def clear():
    p = path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    config.atomic_write(p, {"format": 1, "runs": []})


def latest():
    runs = load()
    return runs[-1] if runs else None


def find_run(run_id):
    for r in reversed(load()):
        if r.get("id") == run_id:
            return r
    return None


def _run_elo(r):
    return int(r.get("total_elo") if r.get("total_elo") is not None else (r.get("total_points") or 0))


def _cat_elo(row):
    return int(row.get("elo") if row.get("elo") is not None else (row.get("points") or 0))


def compare_runs(current, baseline):
    """Compute Elo delta and linear % speed delta between CURRENT and BASELINE runs."""
    if not current or not baseline:
        return None
    if _is_elo_run(current) != _is_elo_run(baseline):
        return None
    cur_elo = _run_elo(current)
    base_elo = _run_elo(baseline)
    diff = cur_elo - base_elo
    pct = scoring.elo_delta_pct(diff)
    cats = {}
    cur_c = current.get("categories") or {}
    base_c = baseline.get("categories") or {}
    for k, cur_row in cur_c.items():
        base_row = base_c.get(k) or {}
        cs = _cat_elo(cur_row)
        bs = _cat_elo(base_row)
        cd = cs - bs
        cp = scoring.elo_delta_pct(cd)
        cats[k] = {
            "delta_elo": cd,
            "delta_points": cd,
            "delta_pct": round(cp, 1),
            "delta_text": scoring.format_elo_delta(cd),
        }
    return {
        "current_id": current.get("id"),
        "baseline_id": baseline.get("id"),
        "baseline_time": baseline.get("iso_time", ""),
        "delta_elo": diff,
        "delta_points": diff,
        "delta_pct": round(pct, 1),
        "delta_text": scoring.format_elo_delta(diff),
        "categories": cats,
    }


def compare_latest():
    """Compare the latest run with the immediately preceding compatible run."""
    runs = load()
    if len(runs) < 2:
        return None
    cur = runs[-1]
    cur_is_elo = _is_elo_run(cur)
    for prev in reversed(runs[:-1]):
        if _is_elo_run(prev) == cur_is_elo:
            return compare_runs(cur, prev)
    return None
