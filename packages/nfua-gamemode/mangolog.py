"""MangoHud frame-time logs: read, measure, compare. Standard library only.

MangoHud writes `<game>_<YYYY-MM-DD_HH-MM-SS>.csv` (plus a `_summary.csv` we skip) into its
`output_folder`. The frame part starts with a header line beginning `fps,frametime`; frametime is
in milliseconds. A run is labelled Game Mode or Normal from the mode journal at its start time
(core.mode_at); the user may relabel a run, kept in labels.json next to the logs. Results typed
by hand (for example the console result of a benchmark map) live in manual.json.

Labels: every run has a `label`. Two are built in: "normal" and "game" (Game Mode), the same as
the run's `mode`. Any other text is a free label ("cap 156", "V-Sync on", "power 200 W") so runs
can be compared by any setting; such a run keeps `mode` = what the journal says (Game Mode on or
off at its start). `compare(runs, game, a, b)` compares label A with label B (default Normal
against Game Mode, with the same answer as before).
"""

import csv
import json
import os
import re
import statistics
import time

NAME_TIME = re.compile(r"(\d{4}-\d{2}-\d{2})_(\d{2}-\d{2}-\d{2})")


def read_frames(path):
    """Frame times in ms, in order."""
    out = []
    with open(path, newline="", errors="replace") as f:
        rows = csv.reader(f)
        col = None
        for row in rows:
            if col is None:
                if row and row[0].strip() == "fps" and "frametime" in [c.strip() for c in row]:
                    col = [c.strip() for c in row].index("frametime")
                continue
            if len(row) > col:
                try:
                    v = float(row[col])
                except ValueError:
                    continue
                if v > 0:
                    out.append(v)
    return out


def stats(frames):
    """avg fps (frames / time), 1% and 0.1% low (average fps over the slowest 1% / 0.1% of the
    frames, the usual benchmark meaning), worst frame, stutters (frames over 2x the median)."""
    if len(frames) < 10:
        return None
    total_ms = sum(frames)
    s = sorted(frames)
    n = len(s)

    def low(share):                    # fps over the slowest `share` of the frames
        k = max(1, int(round(n * share)))
        worst = s[-k:]
        return 1000.0 * len(worst) / sum(worst)

    med = statistics.median(s)
    return {"frames": n, "seconds": round(total_ms / 1000.0, 1),
            "avg_fps": round(n * 1000.0 / total_ms, 1),
            "low1_fps": round(low(0.01), 1),
            "low01_fps": round(low(0.001), 1),
            "median_ms": round(med, 2), "worst_ms": round(s[-1], 1),
            "stdev_ms": round(statistics.pstdev(s), 2),
            "stutters": sum(1 for v in s if v > 2 * med)}


def start_time(path):
    m = NAME_TIME.search(os.path.basename(path))
    if m:
        try:
            return time.mktime(time.strptime(m.group(1) + " " + m.group(2), "%Y-%m-%d %H-%M-%S"))
        except ValueError:
            pass
    return os.path.getmtime(path)


def _json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save(path, d):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, indent=1)
    os.replace(tmp, path)


def labels_path(folder):
    return os.path.join(folder, "labels.json")


def manual_path(folder):
    return os.path.join(folder, "manual.json")


BUILTIN = ("normal", "game")
TITLES = {"normal": "Normal", "game": "Game Mode"}
RESERVED = ("hidden", "auto")
MAX_LABEL = 40


def clean_label(label):
    """The label as stored: a built-in id, a free text (1..40 characters), or None (automatic).
    The built-ins' titles count as the built-ins ("Game Mode" -> "game")."""
    if label is None:
        return None
    t = " ".join(str(label).split())[:MAX_LABEL]
    if not t or t.lower() in RESERVED:
        return None
    for k, title in TITLES.items():
        if t.lower() in (k, title.lower()):
            return k
    return t


def label_title(label):
    """What a label is called on screen."""
    return TITLES.get(label, label or "")


def set_label(folder, run_id, mode):
    """Give a logged run a label (built-in or free text); None / "" / "auto" = automatic again."""
    d = _json(labels_path(folder), {})
    lab = clean_label(mode)
    if lab is not None:
        d[run_id] = lab
    else:
        d.pop(run_id, None)
    _save(labels_path(folder), d)


def set_manual_label(folder, run_id, label):
    """Change the label of a typed result (it has no automatic one: None keeps the old)."""
    lab = clean_label(label)
    if lab is None:
        return False
    d = _json(manual_path(folder), [])
    hit = False
    for r in d:
        if r.get("id") == run_id:
            if lab in BUILTIN:
                r["mode"] = lab
                r.pop("label", None)
            else:
                r["label"] = lab
            hit = True
    if hit:
        _save(manual_path(folder), d)
    return hit


def game_of(name):
    """MangoHud names a log <program>_<date>_<time>.csv: the program is the game."""
    m = NAME_TIME.search(name)
    return (name[:m.start()].rstrip("_") if m else os.path.splitext(name)[0]) or "unknown"


def add_manual(folder, mode, avg_fps, low1_fps=None, note="", game="", label=None):
    """A typed result. MODE: "game" / "normal" (or a free label, then `mode` is "normal");
    LABEL: a free label besides the mode."""
    lab = clean_label(label) or clean_label(mode)
    if mode not in BUILTIN:
        mode = lab if lab in BUILTIN else "normal"
    rec = {"id": "manual-%d" % int(time.time() * 1000), "t": time.time(), "mode": mode,
           "avg_fps": float(avg_fps), "low1_fps": float(low1_fps) if low1_fps else None,
           "note": note, "game": game}
    if lab and lab not in BUILTIN:
        rec["label"] = lab
    elif lab in BUILTIN:
        rec["mode"] = lab
    d = _json(manual_path(folder), [])
    d.append(rec)
    _save(manual_path(folder), d)


def remove(folder, run_id):
    """Forget a run: a typed one is deleted, a log is hidden (the CSV itself stays)."""
    d = _json(manual_path(folder), [])
    nd = [r for r in d if r.get("id") != run_id]
    if len(nd) != len(d):
        _save(manual_path(folder), nd)
        return
    h = _json(labels_path(folder), {})
    h[run_id] = "hidden"
    _save(labels_path(folder), h)


_CACHE = {}


def runs(folder, mode_at):
    """All runs, newest first: logs and typed results."""
    labels = _json(labels_path(folder), {})
    out = []
    try:
        names = os.listdir(folder)
    except OSError:
        names = []
    for name in names:
        if not name.endswith(".csv") or name.endswith("_summary.csv"):
            continue
        path = os.path.join(folder, name)
        if labels.get(name) == "hidden":
            continue
        try:
            st = os.stat(path)
        except OSError:
            continue
        key = (path, st.st_mtime, st.st_size)
        if key not in _CACHE:
            try:
                _CACHE[key] = stats(read_frames(path))
            except OSError:
                _CACHE[key] = None
        s = _CACHE[key]
        if not s:
            continue
        t = start_time(path)
        auto = mode_at(t + 1)
        lab = clean_label(labels.get(name))
        out.append(dict(s, id=name, t=t, mode=lab if lab in BUILTIN else auto, label=lab or auto,
                        auto=lab is None, source="log", game=game_of(name), path=path))
    for r in _json(manual_path(folder), []):
        out.append({"id": r["id"], "t": r["t"], "mode": r["mode"], "label": clean_label(r.get("label")) or r["mode"],
                    "auto": False, "source": "typed",
                    "avg_fps": r["avg_fps"], "low1_fps": r.get("low1_fps"), "low01_fps": None,
                    "frames": None, "seconds": None, "worst_ms": None, "stutters": None,
                    "game": r.get("game") or r.get("note") or "typed", "note": r.get("note", ""), "path": None})
    out.sort(key=lambda r: r["t"], reverse=True)
    return out


FIELDS = ("avg_fps", "low1_fps", "low01_fps", "worst_ms", "stutters")
HIGHER_BETTER = {"avg_fps": True, "low1_fps": True, "low01_fps": True, "worst_ms": False, "stutters": False}


def games(run_list):
    """[(game, number of runs)], most runs first."""
    n = {}
    for r in run_list:
        n[r["game"]] = n.get(r["game"], 0) + 1
    return sorted(n.items(), key=lambda kv: (-kv[1], kv[0]))


def labels(run_list, game=None):
    """[(label, number of runs)]: Normal and Game Mode first (also with 0 runs), then the free
    labels, most runs first."""
    n = {}
    for r in run_list:
        if game is None or r["game"] == game:
            lab = r.get("label") or r["mode"]
            n[lab] = n.get(lab, 0) + 1
    free = sorted(((k, v) for k, v in n.items() if k not in BUILTIN), key=lambda kv: (-kv[1], kv[0].lower()))
    return [(k, n.get(k, 0)) for k in BUILTIN] + free


def compare(run_list, game=None, a="normal", b="game"):
    """Label B against label A (default Game Mode against Normal): per label mean, spread
    (sample standard deviation) and count of each measure; B's change against A in %; and a
    verdict per measure:
      "better" / "worse"  the difference is larger than twice its standard error (about 95 %),
      "noise"             it is not,
      "more runs"         fewer than 2 runs of a label (no spread to judge by).
    Only runs of `game` when given: compare like with like.
    The answer: "a", "b" (the labels), "groups" {label: {measure: mean}}, "counts", "spread", "n"
    (keyed by label), "change", "verdict" (per measure), "game_name"; the built-in labels'
    means also stay at the top keys "game" and "normal", as before free labels existed."""
    a, b = clean_label(a) or "normal", clean_label(b) or "game"
    if game is not None:
        run_list = [r for r in run_list if r["game"] == game]
    by = {b: [], a: []}
    for r in run_list:
        lab = r.get("label") or r["mode"]
        if lab in by:
            by[lab].append(r)
    out = {"counts": {k: len(v) for k, v in by.items()}, "game": game, "spread": {}, "n": {},
           "verdict": {}, "change": {}, "a": a, "b": b, "groups": {}}
    for k, rs in by.items():
        g, out["spread"][k], out["n"][k] = {}, {}, {}
        for f in FIELDS:
            vals = [r[f] for r in rs if r.get(f) is not None]
            g[f] = round(statistics.mean(vals), 1) if vals else None
            out["spread"][k][f] = round(statistics.stdev(vals), 2) if len(vals) >= 2 else None
            out["n"][k][f] = len(vals)
        out["groups"][k] = g
    for k in BUILTIN:                                  # the form callers knew (game / normal at the top)
        out[k] = out["groups"].get(k, {f: None for f in FIELDS})
    out["game_name"] = game
    for f in FIELDS:
        gb, ga = out["groups"][b].get(f), out["groups"][a].get(f)
        out["change"][f] = round((gb - ga) * 100.0 / ga, 1) if gb is not None and ga else None
        out["verdict"][f] = _verdict(f, out)
    return out


def _verdict(f, c):
    a, b = c["a"], c["b"]
    g, n = c["groups"][b].get(f), c["groups"][a].get(f)
    sg, sn = c["spread"][b].get(f), c["spread"][a].get(f)
    ng, nn = c["n"][b].get(f, 0), c["n"][a].get(f, 0)
    if g is None or n is None or ng < 2 or nn < 2 or sg is None or sn is None:
        return "more runs"
    se = (sg * sg / ng + sn * sn / nn) ** 0.5
    diff = g - n
    if abs(diff) <= 2 * se:
        return "noise"
    good = diff > 0 if HIGHER_BETTER[f] else diff < 0
    return "better" if good else "worse"


def next_mode(run_list, game, per_mode, since):
    """The guided comparison: which mode the next run of `game` should use, alternating and
    starting with Normal, until `per_mode` runs of each since `since`. None when done."""
    rs = [r for r in run_list if r["game"] == game and r["t"] >= since and r["source"] == "log"]
    ng = sum(1 for r in rs if (r.get("label") or r["mode"]) == "game")
    nn = sum(1 for r in rs if (r.get("label") or r["mode"]) == "normal")
    if ng >= per_mode and nn >= per_mode:
        return None
    if nn <= ng and nn < per_mode:
        return "normal"
    return "game" if ng < per_mode else "normal"


def frames_of(run):
    """Frame times of a logged run (for the chart); [] for a typed one."""
    if not run.get("path"):
        return []
    try:
        return read_frames(run["path"])
    except OSError:
        return []


def launch_option(folder, seconds=60, wrapper=""):
    """The Steam launch option: hidden HUD, Shift+F2 starts a recording of `seconds`; with
    `wrapper` (".../nfua-gamemode --run") the game also runs with Game Mode on. `read_cfg` comes
    first so MangoHud also reads its config file (Performance Presets' live frame cap)."""
    cfg = "read_cfg,no_display,output_folder=%s,log_duration=%d,toggle_logging=Shift_L+F2,log_interval=0" % (
        folder, seconds)
    return "MANGOHUD=1 MANGOHUD_CONFIG=%s %s%%command%%" % (cfg, wrapper + " " if wrapper else "")
