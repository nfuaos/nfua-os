"""Local benchmark history & before/after Elo delta comparison (`~/.local/share/nfua/bench/history.json`)."""
import math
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


def is_compatible(current, baseline):
    """Return True if CURRENT and BASELINE can be compared (same scale and Quick vs Full mode)."""
    if not isinstance(current, dict) or not isinstance(baseline, dict):
        return False
    if _is_elo_run(current) != _is_elo_run(baseline):
        return False
    if bool(current.get("quick")) != bool(baseline.get("quick")):
        return False
    return True


def compare_runs(current, baseline):
    """Compute Elo delta and raw-metric % speed delta between compatible CURRENT and BASELINE runs."""
    if not is_compatible(current, baseline):
        return None
    cur_elo = _run_elo(current)
    base_elo = _run_elo(baseline)
    diff = cur_elo - base_elo

    cats = {}
    cur_c = current.get("categories") or {}
    base_c = baseline.get("categories") or {}
    cur_specs = current.get("specs")
    base_specs = baseline.get("specs")
    weighted_log_sum = 0.0
    weight_sum = 0.0
    all_raw = True
    for k, cur_row in cur_c.items():
        base_row = base_c.get(k) or {}
        cs = _cat_elo(cur_row)
        bs = _cat_elo(base_row)
        cd = cs - bs
        cur_raw = scoring.channel_raw_metric(k, cur_row, specs=cur_specs)
        base_raw = scoring.channel_raw_metric(k, base_row, specs=base_specs)
        if cur_raw and base_raw and cur_raw > 0.0 and base_raw > 0.0:
            ratio = cur_raw / base_raw
            cp = (ratio - 1.0) * 100.0
            w = float(scoring.CHANNEL_WEIGHTS.get(k, 0.0))
            if w > 0.0:
                weighted_log_sum += w * math.log(ratio)
                weight_sum += w
        else:
            all_raw = False
            cp = scoring.elo_delta_pct(cd, channel=k)
        cats[k] = {
            "delta_elo": cd,
            "delta_points": cd,
            "delta_pct": round(cp, 1),
            "delta_text": scoring.format_elo_delta(cd, channel=k, pct_override=cp),
            "elo_per_doubling": scoring.CHANNEL_ELO_DOUBLING.get(k),
            "raw_ratio": round(cur_raw / base_raw, 4) if (cur_raw and base_raw) else None,
        }

    if all_raw and weight_sum > 0.0 and len(cats) == len(scoring.CATEGORY_ORDER):
        pct = (math.exp(weighted_log_sum / weight_sum) - 1.0) * 100.0
    else:
        pct = scoring.elo_delta_pct(diff)

    cur_bh = str(current.get("build_hash") or "")
    base_bh = str(baseline.get("build_hash") or "")
    cur_cc = str(current.get("compiler") or "")
    base_cc = str(baseline.get("compiler") or "")
    build_mismatch = bool(cur_bh and base_bh and cur_bh != base_bh)
    compiler_mismatch = bool(cur_cc and base_cc and cur_cc != base_cc)
    notes = []
    if build_mismatch:
        notes.append("native binary build_hash changed (%s vs %s)" % (base_bh[:8], cur_bh[:8]))
    if compiler_mismatch:
        notes.append("compiler changed (%s vs %s)" % (base_cc, cur_cc))

    return {
        "current_id": current.get("id"),
        "baseline_id": baseline.get("id"),
        "baseline_time": baseline.get("iso_time", ""),
        "quick": bool(current.get("quick")),
        "delta_elo": diff,
        "delta_points": diff,
        "delta_pct": round(pct, 1),
        "delta_text": scoring.format_elo_delta(diff, pct_override=pct),
        "build_mismatch": build_mismatch,
        "compiler_mismatch": compiler_mismatch,
        "notes": notes,
        "categories": cats,
    }


def compare_latest(run_id=None):
    """Compare the latest run (or RUN_ID) with the immediately preceding compatible run."""
    runs = load()
    if len(runs) < 2:
        return None
    if run_id:
        target_idx = None
        for idx in range(len(runs) - 1, -1, -1):
            if runs[idx].get("id") == run_id:
                target_idx = idx
                break
        if target_idx is None or target_idx == 0:
            return None
        cur = runs[target_idx]
        preceding = runs[:target_idx]
    else:
        cur = runs[-1]
        preceding = runs[:-1]
    for prev in reversed(preceding):
        if is_compatible(cur, prev):
            return compare_runs(cur, prev)
    return None
