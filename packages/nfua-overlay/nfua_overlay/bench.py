"""Benchmark mode: runs logged by MangoHud (the overlay's launch option), saved with the settings
in force, compared on demand.

One engine with Game Mode: the frame-log reading and the measures (average, 1 % and 0.1 % lows,
worst frame, stutters) are Game Mode's own `mangolog` module, loaded read only from its folder
(the same way System Information uses Device Manager's code). Without Game Mode a small copy of
the same arithmetic is used.

The overlay benchmark key defaults to Alt+Shift+F2 (distinct from MangoHud's Shift+F2 frame-log
key, so it never collides with MangoHud or casual chords). One press starts the frame log inside
the game (when shared or configured) AND marks the run here with the settings in force. The log ends
with the second press or by itself (Game Mode's line logs 60 s); the next frame log that appears
after the mark gets the run's label (when the window lists the runs, or at the next press). The logs
stay where MangoHud writes them (Game Mode's logs folder, so its Benchmark tab sees them too); the
overlay's notes (label, game, settings) are in `<Documents>/Benchmarks/runs.json`. Removing a run
here only forgets it: Game Mode's files are never deleted by the overlay."""
import importlib.util
import json
import os
import statistics
import time

from nfua_common import config, paths

from . import SHORT, games, settings, stats

_ENGINE = {}


# ---------------------------------------------------------------- the engine (Game Mode's mangolog)
def engine():
    if "m" in _ENGINE:
        return _ENGINE["m"]
    m = None
    try:
        from nfua_common import apps
        folder = os.environ.get("NFUA_OVERLAY_GAMEMODE_DIR") or apps.folder("nfua-gamemode")
        p = os.path.join(folder, "mangolog.py") if folder else None
        if p and os.path.isfile(p):
            spec = importlib.util.spec_from_file_location("nfua_gamemode_mangolog", p)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
    except Exception:                                    # noqa: BLE001
        m = None
    _ENGINE["m"] = m
    return m


def engine_name():
    return "Game Mode's frame-log engine" if engine() else "built-in frame-log reader"


def read_frames(path):
    m = engine()
    if m:
        return m.read_frames(path)
    out, col = [], None
    with open(path, errors="replace") as f:
        for line in f:
            row = [c.strip() for c in line.split(",")]
            if col is None:
                if row and row[0] == "fps" and "frametime" in row:
                    col = row.index("frametime")
                continue
            try:
                v = float(row[col])
            except (ValueError, IndexError):
                continue
            if v > 0:
                out.append(v)
    return out


def measures(frames):
    m = engine()
    if m:
        return m.stats(frames)
    if len(frames) < 10:
        return None
    s, n, total = sorted(frames), len(frames), sum(frames)

    def low(share):
        k = max(1, int(round(n * share)))
        return 1000.0 * k / sum(s[-k:])
    med = statistics.median(s)
    return {"frames": n, "seconds": round(total / 1000.0, 1), "avg_fps": round(n * 1000.0 / total, 1),
            "low1_fps": round(low(0.01), 1), "low01_fps": round(low(0.001), 1), "median_ms": round(med, 2),
            "worst_ms": round(s[-1], 1), "stdev_ms": round(statistics.pstdev(s), 2),
            "stutters": sum(1 for v in s if v > 2 * med)}


# ---------------------------------------------------------------- files
def root():
    return stats.bench_root()


def runs_path():
    return os.path.join(root(), "runs.json")


def state_path():
    return paths.runtime_dir(SHORT, "bench.json")


def _notes():
    return config.read(runs_path())


def _save_notes(d):
    config.atomic_write(runs_path(), d)


def running():
    try:
        with open(state_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def label_for(snap):
    """A run's automatic label from the settings in force."""
    bits = ["cap %d" % snap["fps_limit"] if snap.get("fps_limit") else "no cap"]
    if snap.get("vsync") in ("on", "off"):
        bits.append("V-Sync " + snap["vsync"])
    if snap.get("power_limit"):
        bits.append("%d W" % snap["power_limit"])
    return " · ".join(bits)


def snapshot():
    b = stats.bench_settings()
    g = stats.gpu() or {}
    return {"fps_limit": b["fps_limit"], "vsync": b["vsync"], "power_limit": g.get("power_limit"),
            "gpu": g.get("name")}


# ---------------------------------------------------------------- start / stop
def start(display=None):
    if running():
        return running()
    try:
        stats.write_mango()
    except OSError:
        pass
    snap = snapshot()
    st = {"since": time.time(), "game": games.current(display)["name"], "settings": snap, "label": label_for(snap)}
    os.makedirs(os.path.dirname(state_path()), exist_ok=True)
    with open(state_path(), "w") as f:
        json.dump(st, f)
    return st


def new_logs(since):
    try:
        names = os.listdir(stats.bench_logs_dir())
    except OSError:
        return []
    out = []
    for n in names:
        if not n.endswith(".csv") or n.endswith("_summary.csv"):
            continue
        p = os.path.join(stats.bench_logs_dir(), n)
        try:
            if os.path.getmtime(p) >= since - 1:
                out.append(p)
        except OSError:
            pass
    return sorted(out, key=os.path.getmtime)


def stop(wait=4.0):
    """End the run: take MangoHud's new frame log(s) and note them. Returns the saved runs."""
    st = running()
    if not st:
        return []
    try:
        os.unlink(state_path())
    except OSError:
        pass
    end = time.monotonic() + wait
    notes = _notes()

    def fresh():
        return [p for p in new_logs(st["since"]) if os.path.basename(p) not in notes]
    logs = fresh()
    while not logs and time.monotonic() < end:
        time.sleep(0.2)
        logs = fresh()
    saved = []
    for p in logs:
        name = os.path.basename(p)
        if name in notes:
            continue
        notes[name] = {"label": st["label"], "game": st["game"], "t": st["since"], "settings": st["settings"]}
        saved.append(name)
    if saved:
        _save_notes(notes)
    return [r for r in runs() if r["id"] in saved]


def settle():
    """A marked run whose frame log already came (MangoHud ended it by itself): note it now."""
    st = running()
    if st:
        notes = _notes()
        old = time.time() - 2           # a log written just now came from THIS press (MangoHud's toggle)
        if [p for p in new_logs(st["since"]) if os.path.basename(p) not in notes and os.path.getmtime(p) < old]:
            return stop(wait=0)
    return []


def _notify_splash(kind, **kw):
    try:
        from . import hotkeys
        hotkeys.splash(kind, **kw)
    except Exception:                                    # noqa: BLE001
        pass


def hotkey(toast, splash_fn=None):
    """The benchmark key (MangoHud logs on the same key inside the game)."""
    key = settings.load()["key_bench"]
    notify = splash_fn if splash_fn is not None else _notify_splash
    done = settle()
    if done:                                             # the last log ended by itself; this press starts a new one
        r = done[-1]
        notify("bench_saved", avg_fps=_n(r["avg_fps"]), low1_fps=_n(r["low1_fps"]))
        toast("Benchmark saved: %s FPS on average; a new run started" % _n(r["avg_fps"]))
        st = start()
        notify("bench_started", label=st["label"])
        return 0
    if running():
        got = stop()
        if got:
            r = got[-1]
            notify("bench_saved", avg_fps=_n(r["avg_fps"]), low1_fps=_n(r["low1_fps"]))
            toast("Benchmark saved: %s FPS on average, 1 %% low %s" % (_n(r["avg_fps"]), _n(r["low1_fps"])))
        else:
            toast("No frame log came: start the game with the overlay's launch option")
        return 0
    st = start()
    notify("bench_started", label=st["label"])
    toast("Benchmark run started (%s): press %s again to end it" % (st["label"], key))
    return 0


def _n(v):
    from nfua_common import fmt
    return fmt.num(v, 0) if v is not None else "?"


# ---------------------------------------------------------------- reading back
def runs():
    """Every frame log in the logs folder, newest first: notes + measures from the frame log."""
    settle()
    notes = _notes()
    out = []
    folder = stats.bench_logs_dir()
    try:
        names = os.listdir(folder)
    except OSError:
        names = []
    for n in names:
        if not n.endswith(".csv") or n.endswith("_summary.csv"):
            continue
        p = os.path.join(folder, n)
        try:
            m = measures(read_frames(p))
        except OSError:
            m = None
        if not m:
            continue
        note = notes.get(n, {})
        if note.get("forgotten"):
            continue
        t = note.get("t") or os.path.getmtime(p)
        out.append(dict(m, id=n, path=p, t=t, label=note.get("label") or "not labelled",
                        game=note.get("game") or n.split("_")[0], settings=note.get("settings", {})))
    out.sort(key=lambda r: r["t"], reverse=True)
    return out


def set_label(run_id, label):
    notes = _notes()
    label = (label or "").strip()[:40]
    notes.setdefault(run_id, {})["label"] = label or None
    _save_notes(notes)


def remove(run_id):
    """Forget a run (hidden here). Its frame log is deleted only when it is in the overlay's own
    logs folder; Game Mode's files stay (its tab may still show the run)."""
    notes = _notes()
    notes[run_id] = {"forgotten": True}
    _save_notes(notes)
    own = os.path.join(stats.bench_root(), "logs")
    if os.path.realpath(stats.bench_logs_dir()) == os.path.realpath(own):
        p = os.path.join(own, os.path.basename(run_id))
        for q in (p, p.replace(".csv", "_summary.csv")):
            try:
                os.unlink(q)
            except OSError:
                pass


def set_live(fps_limit=None, vsync=None):
    """Change the frame cap / V-Sync for the next frames (MangoHud reloads its file)."""
    b = stats.bench_settings()
    if fps_limit is not None:
        b["fps_limit"] = max(0, min(1000, int(fps_limit)))
    if vsync is not None and vsync in ("game", "off", "on"):
        b["vsync"] = vsync
    config.atomic_write(stats.bench_state_path(), b)
    stats.write_mango(live=stats.live_values(b))
    return b


def frame_series(run, points=600):
    """(x seconds, frame time ms) pairs thinned to about `points` for a chart."""
    frames = read_frames(run["path"])
    if not frames:
        return []
    step = max(1, len(frames) // points)
    out, t = [], 0.0
    for i, v in enumerate(frames):
        t += v / 1000.0
        if i % step == 0:
            out.append((t, v))
    return out
