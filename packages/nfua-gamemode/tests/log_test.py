#!/usr/bin/env python3
"""MangoHud log reading, stats, labels, typed results and the comparison (no screen)."""
import os, sys, time, json
HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds the shared library)
from nfua_common.testing import require_harness, check
require_harness()
import mangolog, tempfile, shutil, atexit

t = check.Checks("log")
D = tempfile.mkdtemp(prefix="nfua-gamemode-logtest-")     # never the real HOME (nfua_noscreen keeps it)
atexit.register(shutil.rmtree, D, True)


def write(name, frames):
    with open(os.path.join(D, name), "w") as f:
        f.write("os,cpu,gpu,ram,kernel,driver,cpuscheduler\nLinux,5950X,4070 Ti,64GB,7.0,595,\n")
        f.write("fps,frametime,cpu_load,gpu_load,cpu_temp,gpu_temp,elapsed\n")
        e = 0
        for ft in frames:
            e += int(ft * 1e6)
            f.write("%.1f,%.4f,10,90,50,60,%d\n" % (1000 / ft, ft, e))


# normal: 1000 frames at 4 ms with 10 spikes of 20 ms; game: 1000 at 3.8 ms with 2 spikes
normal = [4.0] * 990 + [20.0] * 10
game = [3.8] * 998 + [20.0] * 2
write("cs2_2026-11-17_20-00-00.csv", normal)
write("cs2_2026-11-17_21-00-00.csv", game)
with open(os.path.join(D, "cs2_2026-11-17_21-00-00_summary.csv"), "w") as f:
    f.write("junk\n")

s = mangolog.stats(mangolog.read_frames(os.path.join(D, "cs2_2026-11-17_20-00-00.csv")))
t.eq(s["frames"], 1000, "all frames read")
t.eq(s["avg_fps"], round(1000 * 1000 / (990 * 4 + 200), 1), "average fps = frames / time")
t.eq(s["low1_fps"], 50.0, "1% low = fps over the slowest 1% of frames")
t.eq(s["stutters"], 10, "stutters = frames over 2x median")
t.eq(s["worst_ms"], 20.0, "worst frame")
t.ok(mangolog.stats([4.0] * 5) is None, "too short a log gives no result")

cut = time.mktime(time.strptime("2026-11-17 20-30-00", "%Y-%m-%d %H-%M-%S"))
mode_at = lambda when: "game" if when > cut else "normal"
rs = mangolog.runs(D, mode_at)
t.eq(len(rs), 2, "two runs, the summary file skipped")
t.eq([r["mode"] for r in rs], ["game", "normal"], "runs labelled from the mode journal, newest first")
c = mangolog.compare(rs)
t.ok(c["change"]["avg_fps"] > 0, "game mode shows higher average", c["change"])
t.ok(c["change"]["stutters"] < 0, "game mode shows fewer stutters", c["change"])

mangolog.set_label(D, "cs2_2026-11-17_21-00-00.csv", "normal")
rs = mangolog.runs(D, mode_at)
t.eq([r["mode"] for r in rs], ["normal", "normal"], "a run can be relabelled")
t.eq(mangolog.compare(rs)["counts"], {"game": 0, "normal": 2}, "counts follow the label")
mangolog.set_label(D, "cs2_2026-11-17_21-00-00.csv", None)
t.eq(mangolog.runs(D, mode_at)[0]["mode"], "game", "back to automatic")

mangolog.add_manual(D, "game", 412.5, 210, "benchmark map")
rs = mangolog.runs(D, mode_at)
m = [r for r in rs if r["source"] == "typed"]
t.ok(len(m) == 1 and m[0]["avg_fps"] == 412.5 and m[0]["low1_fps"] == 210.0, "typed result kept")
mangolog.remove(D, m[0]["id"])
t.ok(not [r for r in mangolog.runs(D, mode_at) if r["source"] == "typed"], "typed result removed")
mangolog.remove(D, "cs2_2026-11-17_20-00-00.csv")
t.eq(len(mangolog.runs(D, mode_at)), 1, "a removed log is hidden")
t.ok(os.path.exists(os.path.join(D, "cs2_2026-11-17_20-00-00.csv")), "the CSV itself stays")

opt = mangolog.launch_option("/x/logs")
t.ok(opt.startswith("MANGOHUD=1 ") and opt.endswith("%command%") and "output_folder=/x/logs" in opt
     and "toggle_logging=Shift_L+F2" in opt, "launch option", opt)
t.ok("MANGOHUD_CONFIG=read_cfg,no_display," in opt, "read_cfg first: MangoHud also reads its config file", opt)
opt = mangolog.launch_option("/x/logs", wrapper="/x/bin/nfua-gamemode --run")
t.ok(opt.endswith("/x/bin/nfua-gamemode --run %command%"), "launch option with the wrapper", opt)

# ---- per game, spread, verdict, guided order (synthetic runs)
t.eq(mangolog.game_of("Cyberpunk2077_2026-11-18_10-00-00.csv"), "Cyberpunk2077", "game from the log name")
t.eq(mangolog.game_of("my_game_2026-11-18_10-00-00.csv"), "my_game", "a game name with underscores")


def R(game, mode, avg, low=None, t0=0.0, src="log"):
    return {"game": game, "mode": mode, "avg_fps": avg, "low1_fps": low, "low01_fps": None,
            "worst_ms": None, "stutters": None, "t": t0, "source": src}


rs = [R("a", "normal", v) for v in (300, 302, 298, 301, 299)] + [R("a", "game", v) for v in (320, 318, 322, 321, 319)]
rs += [R("b", "normal", v) for v in (100, 140, 110, 130, 120)] + [R("b", "game", v) for v in (120, 125, 118, 122, 121)]
c = mangolog.compare(rs, "a")
t.eq(c["counts"], {"game": 5, "normal": 5}, "only the chosen game's runs are compared")
t.eq(c["verdict"]["avg_fps"], "better", "a clear gain beyond the scatter (5+ runs, t-adjusted): better")
t.ok(c["spread"]["normal"]["avg_fps"] and c["spread"]["normal"]["avg_fps"] < 3, "spread computed", c["spread"])
t.eq(mangolog.compare(rs, "b")["verdict"]["avg_fps"], "noise", "a gain smaller than the scatter: within noise")
t.eq(mangolog.compare(rs, "a")["verdict"]["low1_fps"], "more runs", "no values: more runs needed")
rs4 = [R("a", "normal", v) for v in (300, 301, 299, 300)] + [R("a", "game", v) for v in (350, 351, 349, 350)]
t.eq(mangolog.compare(rs4)["verdict"]["avg_fps"], "more runs", "fewer than 5 runs per side: more runs needed")
w = [R("a", "normal", v) for v in (300, 301, 299, 300, 300)] + [R("a", "game", v) for v in (280, 281, 279, 280, 280)]
t.eq(mangolog.compare(w)["verdict"]["avg_fps"], "worse", "a clear loss: worse")

# Student's t critical value + multiple-metric Holm-Bonferroni adjustment (P1-26)
t.ok(abs(mangolog.t_crit(0.05, 1) - 12.7062) < 0.001, "t_crit(0.05, df=1)")
t.ok(abs(mangolog.t_crit(0.05, 4) - 2.7764) < 0.001, "t_crit(0.05, df=4)")
t.ok(abs(mangolog.t_crit(0.05, 8) - 2.3060) < 0.001, "t_crit(0.05, df=8)")
# Difference ~2.12 * SE at df=8: flat 2*SE would falsely say "better", exact t(df=8)=2.306 says "noise"
# normal: mean=100, sd=10 (n=5 -> v=20); game: mean=113.4, sd=10 (n=5 -> v=20); SE=sqrt(40)=6.3245; t=2.119 < 2.306
border = ([R("t", "normal", v) for v in (90, 95, 100, 105, 110)]
          + [R("t", "game", v) for v in (103.4, 108.4, 113.4, 118.4, 123.4)])
# note: stdev([90,95,100,105,110]) = 7.9057, SE=5.0, t = 13.4/5 = 2.68 -> scale diff for t=2.12: diff=10.6
border = ([R("t", "normal", v) for v in (90, 95, 100, 105, 110)]
          + [R("t", "game", v) for v in (100.6, 105.6, 110.6, 115.6, 120.6)])
t.eq(mangolog.compare(border, "t")["verdict"]["avg_fps"], "noise",
     "2.12 * SE at df=8: rejected by Student's t critical value (not 2*SE)")

# Multiple-metric Holm-Bonferroni adjustment: 5 metrics tested; one borderline p~0.03 is noise at alpha/5=0.01
def RM(mode, vals):
    return {"game": "m", "mode": mode, "t": 0.0, "source": "log",
            "avg_fps": vals[0], "low1_fps": vals[1], "low01_fps": vals[2], "worst_ms": vals[3], "stutters": vals[4]}
# avg_fps has t ~ 2.68 (p ~ 0.028 < 0.05, > 0.01); other 4 metrics identical means -> 5 tested metrics
multi = ([RM("normal", (100 + d, 80 + d, 60 + d, 20 + d * 0.1, 10 + d * 0.1)) for d in (-10, -5, 0, 5, 10)]
         + [RM("game", (113.4 + d, 80 + d, 60 + d, 20 + d * 0.1, 10 + d * 0.1)) for d in (-10, -5, 0, 5, 10)])
t.eq(mangolog.compare(multi, "m")["verdict"]["avg_fps"], "noise",
     "multiple metrics (5 tested): Holm-Bonferroni rejects borderline p~0.028 > 0.01")

# Mid-run mode switch rejection across the whole run window (P1-26)
M = tempfile.mkdtemp(prefix="nfua-gamemode-mixtest-")
atexit.register(shutil.rmtree, M, True)
D0 = D; D = M
# 60s run: 1500 frames * 40ms = 60s
write("mixgame_2026-11-18_10-00-00.csv", [40.0] * 1500)
write("mixgame_2026-11-18_11-00-00.csv", [40.0] * 1500)
D = D0
t_run1 = time.mktime(time.strptime("2026-11-18 10-00-00", "%Y-%m-%d %H-%M-%S"))
t_run2 = time.mktime(time.strptime("2026-11-18 11-00-00", "%Y-%m-%d %H-%M-%S"))
# Mode switched at t_run1 + 25s (mid-run!), stayed constant throughout run2
mid_switch = lambda when: "game" if when >= t_run1 + 25 else "normal"
rs_mix = mangolog.runs(M, mid_switch)
t.eq([r["id"] for r in rs_mix], ["mixgame_2026-11-18_11-00-00.csv"],
     "mid-run Game Mode switch excludes contaminated run", [r["id"] for r in rs_mix])
# Also test core.mode_at.between directly with a journal file
jpath = os.path.join(M, "modes.log")
with open(jpath, "w") as f:
    f.write("%.3f on {}\n%.3f off {}\n" % (t_run1 + 25, t_run2 - 10))
import core as _core_mod
old_modes_path = _core_mod.modes_path
_core_mod.modes_path = lambda: jpath
try:
    rs_j = mangolog.runs(M, _core_mod.mode_at)
finally:
    _core_mod.modes_path = old_modes_path
t.eq([r["id"] for r in rs_j], ["mixgame_2026-11-18_11-00-00.csv"],
     "core.mode_at.between rejects mid-run switch and keeps clean run", [r["id"] for r in rs_j])
t.eq(mangolog.games(rs), [("a", 10), ("b", 10)], "games, most runs first")
seq = []
done = []
for _ in range(7):
    m = mangolog.next_mode(done, "a", 3, 10.0)
    seq.append(m)
    if m:
        done.append(R("a", m, 300, t0=20.0))
t.eq(seq, ["normal", "game", "normal", "game", "normal", "game", None], "guided order alternates, Normal first, then done")
t.eq(mangolog.next_mode([R("a", "game", 1, t0=5.0)], "a", 1, 10.0), "normal", "runs before the start do not count")
t.eq(mangolog.next_mode([R("a", "game", 1, t0=50.0, src="typed")], "a", 1, 10.0), "normal", "typed results do not count")

# ---- free run labels (any setting can be compared) ----------------------------------------
t.eq((mangolog.clean_label("  cap   156 "), mangolog.clean_label("Game Mode"), mangolog.clean_label("NORMAL"),
      mangolog.clean_label("hidden"), mangolog.clean_label(""), mangolog.clean_label("x" * 60)),
     ("cap 156", "game", "normal", None, None, "x" * 40), "labels cleaned: spaces, built-in titles, reserved words, length")
t.eq(mangolog.label_title("game"), "Game Mode", "built-in title")
L = tempfile.mkdtemp(prefix="nfua-gamemode-labeltest-")
atexit.register(shutil.rmtree, L, True)
D0 = D
D = L
write("hl2_2026-11-18_10-00-00.csv", normal)
write("hl2_2026-11-18_11-00-00.csv", game)
write("hl2_2026-11-18_12-00-00.csv", game)
D = D0
late = lambda when: "game"
rs = mangolog.runs(L, late)
t.eq([r["label"] for r in rs], ["game", "game", "game"], "unlabelled runs: label = the journal's mode")
mangolog.set_label(L, "hl2_2026-11-18_11-00-00.csv", "cap 156")
mangolog.set_label(L, "hl2_2026-11-18_12-00-00.csv", "cap 156")
mangolog.set_label(L, "hl2_2026-11-18_10-00-00.csv", "Normal")
rs = mangolog.runs(L, late)
by = {r["id"]: r for r in rs}
t.eq((by["hl2_2026-11-18_11-00-00.csv"]["label"], by["hl2_2026-11-18_11-00-00.csv"]["mode"],
      by["hl2_2026-11-18_11-00-00.csv"]["auto"]), ("cap 156", "game", False),
     "a free label is kept; mode stays the journal's (Game Mode on)")
t.eq(by["hl2_2026-11-18_10-00-00.csv"]["mode"], "normal", "a built-in label still sets the mode")
t.eq(json.load(open(os.path.join(L, "labels.json")))["hl2_2026-11-18_10-00-00.csv"], "normal", "stored as the built-in id")
t.eq(mangolog.labels(rs), [("normal", 1), ("game", 0), ("cap 156", 2)], "labels: built-ins first, then free ones")
c = mangolog.compare(rs, "hl2", "normal", "cap 156")
t.eq((c["a"], c["b"], c["counts"]), ("normal", "cap 156", {"cap 156": 2, "normal": 1}), "compare by any two labels")
t.ok(c["change"]["avg_fps"] is not None and c["change"]["avg_fps"] > 0, "change of cap 156 against Normal")
t.eq(c["groups"]["cap 156"]["avg_fps"], round(1000 * 1000 / (998 * 3.8 + 40), 1), "the label's mean")
t.eq(mangolog.compare(rs)["counts"], {"game": 0, "normal": 1}, "default compare: free-labelled runs are not Game Mode runs")
t.ok(isinstance(mangolog.compare(rs, "hl2")["game"], dict), "default compare keeps its old keys (game = the Game Mode means)")
t.eq(mangolog.next_mode(rs, "hl2", 1, 0.0), "game", "the guided comparison counts built-in labels only")
mangolog.set_label(L, "hl2_2026-11-18_11-00-00.csv", "auto")
t.eq({r["id"]: r for r in mangolog.runs(L, late)}["hl2_2026-11-18_11-00-00.csv"]["auto"], True, "'auto' = automatic again")
mangolog.add_manual(L, "game", 500, None, "", "hl2", label="V-Sync on")
mangolog.add_manual(L, "power 200 W", 450, None, "", "hl2")
ty = [r for r in mangolog.runs(L, late) if r["source"] == "typed"]
t.eq(sorted((r["label"], r["mode"]) for r in ty), [("V-Sync on", "game"), ("power 200 W", "normal")],
     "typed results take a free label (as label= or in place of the mode)")
t.ok(mangolog.set_manual_label(L, ty[0]["id"], "cap 141"), "a typed result relabelled")
t.ok("cap 141" in [r["label"] for r in mangolog.runs(L, late)], "its new label")
old = [{"id": "manual-1", "t": 1.0, "mode": "game", "avg_fps": 1.0, "low1_fps": None, "note": "", "game": "x"}]
json.dump(old, open(os.path.join(L, "manual.json"), "w"))
json.dump({"hl2_2026-11-18_11-00-00.csv": "normal"}, open(os.path.join(L, "labels.json"), "w"))
rs = mangolog.runs(L, late)
t.eq(sorted((r["id"], r["label"], r["mode"]) for r in rs if r["id"] in ("manual-1", "hl2_2026-11-18_11-00-00.csv")),
     [("hl2_2026-11-18_11-00-00.csv", "normal", "normal"), ("manual-1", "game", "game")], "old files read as before")
sys.exit(t.finish())
