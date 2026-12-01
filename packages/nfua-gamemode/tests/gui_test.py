#!/usr/bin/env python3
"""The window on the hidden screen: lists a stand-in app, the switch freezes and thaws it, runs
and the comparison show. Only this test's own children are touched (NFUA_GAMEMODE_TEST_ROOT)."""
import os, subprocess, sys, time
HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds the shared library)
from nfua_common.testing import require_harness, check, qt_exit
require_harness()
W = os.environ.get("W") or os.environ["HOME"]
os.environ["NFUA_GAMEMODE_LOGS"] = os.path.join(W, "logs")
os.environ["NFUA_GAMEMODE_TEST_ROOT"] = str(os.getpid())
os.environ["NFUA_GAMEMODE_NO_SYSTEMD"] = "1"
os.makedirs(os.environ["NFUA_GAMEMODE_LOGS"], exist_ok=True)

from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt
import core, app as gm

t = check.Checks("gui")
kids = []
src = os.path.join(W, "standin2.py")
with open(src, "w") as f:
    f.write("from PyQt6.QtWidgets import QApplication, QLabel\n"
            "a = QApplication(['standin2']); w = QLabel('x'); w.setWindowTitle('Stand-in two'); w.show(); a.exec()\n")
kids.append(subprocess.Popen([sys.executable, src]))
kids.append(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"], env=dict(os.environ, SteamGameId="730")))

for name, ft in (("cs2_2026-11-17_20-00-00.csv", 4.0), ("cs2_2026-11-17_21-00-00.csv", 3.9)):
    with open(os.path.join(os.environ["NFUA_GAMEMODE_LOGS"], name), "w") as f:
        f.write("fps,frametime,elapsed\n" + "".join("%.1f,%.2f,0\n" % (1000 / ft, ft) for _ in range(500)))
mangolog = gm.mangolog
mangolog.set_label(os.environ["NFUA_GAMEMODE_LOGS"], "cs2_2026-11-17_21-00-00.csv", "game")

app, win = gm.build(scale_factor=2)
win.show()
for _ in range(60):
    app.processEvents(); time.sleep(0.1)
    win.refresh_plan()
    if any(kids[0].pid in a["pids"] for a in win.plan["apps"]):
        break

items = [win.list.item(i, 0).text() for i in range(win.list.rowCount()) if win.list.item(i, 0)]
t.ok(any("standin2" in s.lower() or "stand-in two" in s.lower() for s in items), "stand-in app listed", items)
meta0 = win.list.item(0, 0).data(Qt.ItemDataRole.UserRole)
t.ok(isinstance(meta0, dict) and ("1 process" in meta0["subtitle"] or "processes" in meta0["subtitle"]),
     "singular/plural process count in subtitle", meta0)
t.eq(gm._proc_count_text(1), "1 process", "singular: 1 process")
t.eq(gm._proc_count_text(2), "2 processes", "plural: 2 processes")
ic0 = win.list.item(0, 0).icon()
t.ok(not ic0.isNull() and not ic0.pixmap(win.look.px(24), win.look.px(24)).isNull(), "app row has 24x24 icon")
t.ok(not win.guard.isVisible() or not win.guard.text(), "no Claude-session warning with a test root", win.guard.text())
win.poll(); app.processEvents()
t.ok("game running" in win.state_text.text(), "game detected", win.state_text.text())
t.eq(win.game_chip.text(), "Game running", "hero status chip reflects live game")
t.eq(win.tbl.rowCount(), 2, "two runs in the table")
t.ok("Game Mode against Normal" in win.cmp.text() and "+2.6" in win.cmp.text(), "comparison shown", win.cmp.text())

t.eq(win.combos["standin2"].currentData(), "lower", "the stand-in starts on Lower priority")
win.combos["standin2"].setCurrentIndex(0)                 # Freeze
t.eq(core.read_settings()["tiers"].get("standin2"), "freeze", "the choice is saved per app")
win.switch.click(); app.processEvents(); time.sleep(0.3)
def st(pid):
    s = open("/proc/%d/stat" % pid).read(); return s[s.rindex(")") + 2]
t.ok(core.read_state().get("on"), "switch turns Game Mode on")
t.eq(st(kids[0].pid), "T", "the stand-in app is frozen")
t.ok(win.switch.text() == "On" and win.hero_title.text() == "Game Mode is On", "switch & hero title say On")
shot = os.path.join(W, "shots"); os.makedirs(shot, exist_ok=True)
try:
    from nfua_common.testing import hidden
    hidden.shot(os.path.join(shot, "on.png"), int(win.winId()))
except Exception as e:
    print("no shot:", e)
win.switch.click(); app.processEvents(); time.sleep(0.3)
t.ok(not core.read_state().get("on"), "switch turns it off")
t.ok(st(kids[0].pid) != "T", "the stand-in app runs again")

d = gm.Manual(win, win.look, "normal", ["cs2"])
t.eq(d.values()[0], "normal", "the Add dialog starts on the current mode")
t.eq(d.values()[4], "cs2", "...and offers the known games")

# ---- the left sidebar & Benchmark page
t.eq([b.text() for b in win.nav_btns], ["Overview", "CPU Split", "Background Jobs", "Benchmark"], "four sidebar pages")
BENCH = 3
t.eq(win.game_pick.currentData(), "cs2", "the game picker shows the game with runs")
t.ok("within noise" in win.cmp.text() or "needs 2+ runs" in win.cmp.text(), "a verdict is shown", win.cmp.text())
# a setting changed from outside (--set) shows in the open window and survives its next save
RUN = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "run.py")
import subprocess as _sp, json
r = _sp.run([sys.executable, RUN, "--set", "cpu_mode=off"], capture_output=True, text=True, timeout=30)
t.eq((r.returncode, json.loads(r.stdout).get("cpu_mode")), (0, "off"), "--set cpu_mode=off", r.stderr)
win.poll(); app.processEvents()
t.eq(win.cpu_mode.currentData(), "off", "the open window follows the outside change")
win.save(osd=core.read_settings().get("osd", True))
t.eq(core.read_settings()["cpu_mode"], "off", "a later save of the window keeps it")
r = _sp.run([sys.executable, RUN, "--get", "cpu_mode"], capture_output=True, text=True, timeout=30)
t.eq(json.loads(r.stdout), "off", "--get cpu_mode")
r = _sp.run([sys.executable, RUN, "--set", "cpu_mode=turbo"], capture_output=True, text=True, timeout=30)
t.eq(r.returncode, 1, "--set with a value not allowed: exit 1")
r = _sp.run([sys.executable, RUN, "--set", "tiers=x"], capture_output=True, text=True, timeout=30)
t.eq(r.returncode, 1, "--set of a key not offered: exit 1")
_sp.run([sys.executable, RUN, "--set", "cpu_mode=auto"], capture_output=True, timeout=30)
win.poll(); app.processEvents()
t.eq(win.cpu_mode.currentData(), "auto", "back to auto")

# free labels: label a run, compare by label, then back to Game Mode
LOGS = os.environ["NFUA_GAMEMODE_LOGS"]
t.eq([win.cmp_b.currentData(), win.cmp_a.currentData()], ["game", "normal"], "compare pickers start on Game Mode against Normal")
win.relabel("cs2_2026-11-17_21-00-00.csv", "cap 156"); app.processEvents()
t.ok(win.cmp_b.findData("cap 156") >= 0, "a free label appears in the compare picker")
t.ok(any(win.tbl.item(i, 2).text().startswith("cap 156") for i in range(win.tbl.rowCount())), "the table shows the label")
win.cmp_b.setCurrentIndex(win.cmp_b.findData("cap 156")); app.processEvents()
t.ok("cap 156 against Normal" in win.cmp.text() and "+2.6" in win.cmp.text(), "compared by label", win.cmp.text())
win.cmp_a.setCurrentIndex(win.cmp_a.findData("cap 156")); app.processEvents()
t.ok("two different labels" in win.cmp.text(), "the same label twice: asks for two", win.cmp.text())
d = gm.Manual(win, win.look, "normal", ["cs2"], win.free_labels())
t.ok(d.label.findText("cap 156") >= 0 and d.label_text() is None, "the Add dialog offers the free labels (empty = none)")
win.relabel("cs2_2026-11-17_21-00-00.csv", "game")
win.cmp_a.setCurrentIndex(win.cmp_a.findData("normal")); win.cmp_b.setCurrentIndex(win.cmp_b.findData("game"))
app.processEvents()
t.ok("Game Mode against Normal" in win.cmp.text(), "back to Game Mode against Normal", win.cmp.text())
win.tbl.selectRow(0); app.processEvents()
t.ok(len(win.chart.frames) == 500 and "cs2" in win.chart.title, "the chart shows the selected run's frames", win.chart.title)
win.select_page(BENCH); app.processEvents()
try:
    hidden.shot(os.path.join(shot, "bench.png"), int(win.winId()))
except Exception as e:
    print("no shot:", e)
win.guide_begin("cs2", 1)
t.ok(win.guide_next.isVisible() and "next run <b>Normal</b>" in win.guide.text(), "guided: Normal first", win.guide.text())
core.on(win.settings); app.processEvents()
win.guide_setup()
t.ok(not core.read_state().get("on"), "guided: Set up turns Game Mode off for a Normal run")
logs = os.environ["NFUA_GAMEMODE_LOGS"]
with open(os.path.join(logs, "cs2_%s.csv" % time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(time.time() + 1))), "w") as f:
    f.write("fps,frametime\n" + "250,4\n" * 200)
win.load_runs(force=True)
t.ok("next run <b>Game Mode</b>" in win.guide.text(), "after a Normal run: Game Mode next", win.guide.text())
win.guide_setup()
t.ok(core.read_state().get("on"), "guided: Set up turns Game Mode on")
core.off()
win.guide_stop()
t.ok(not win.guide_next.isVisible() and core.read_settings().get("bench") is None, "End stops the guided comparison")
# ---- the CPU Split page
win.select_page(1); app.processEvents()
auto = core.cpu_choice(dict(core.DEFAULTS))
t.eq(win.cpu_reason.text().split(".")[0], auto.reason.split(".")[0], "the CPUs tab says what Automatic chose", win.cpu_reason.text())
t.ok(win.cpu_line.text().startswith("CPUs: "), "the Overview hero chip shows it in one line", win.cpu_line.text())
t.ok(win.cpu_boxes and not any(cb.isEnabled() for cb in win.cpu_boxes.values()), "Automatic: the map is shown, not editable")
if auto.split:
    t.ok(any(cb._role == "game" for cb in win.cpu_boxes.values())
         and any(cb._role in ("rest", "low") for cb in win.cpu_boxes.values()),
         "Automatic: core tiles are color-coded by game vs background role")
try:
    hidden.shot(os.path.join(shot, "cpus.png"), int(win.winId()))
except Exception as e:
    print("no shot:", e)
win.cpu_mode.setCurrentIndex(win.cpu_mode.findData("manual")); app.processEvents()
key = win.layout_info.machine_key()
t.ok(all(cb.isEnabled() for cb in win.cpu_boxes.values()), "Manual: the map can be edited")
t.eq(sorted(core.read_settings()["manual_game"].get(key, [])), sorted(auto.game) if auto.split else [],
     "Manual starts from what Automatic chose")
first = sorted(win.cpu_boxes, key=min)[0]
want = not win.cpu_boxes[first].isChecked()
win.cpu_boxes[first].setChecked(want); app.processEvents()
saved = set(core.read_settings()["manual_game"][key])
t.ok((first <= saved) == want, "ticking a core saves it for this machine", sorted(saved))
# ticking the last unticked core keeps every tick (it unchecked all of them before) and says why
# there is no split; unticking one again splits
for cb in sorted(win.cpu_boxes.values(), key=lambda b: b.text()):
    if not cb.isChecked():
        cb.setChecked(True); app.processEvents()
allcpus = set().union(*win.cpu_boxes)
t.ok(all(cb.isChecked() for cb in win.cpu_boxes.values()), "Manual: every core ticked stays ticked",
     [cb.text() for cb in win.cpu_boxes.values() if not cb.isChecked()])
t.eq(set(core.read_settings()["manual_game"][key]) & allcpus, allcpus, "...and is saved as ticked")
t.ok("every core is ticked" in win.cpu_reason.text() and not core.cpu_choice(core.read_settings()).split,
     "...no split, the reason says why", win.cpu_reason.text())
last = sorted(win.cpu_boxes, key=min)[-1]
if len(win.cpu_boxes) > 1:
    win.cpu_boxes[last].setChecked(False); app.processEvents()
    t.ok(not win.cpu_boxes[last].isChecked() and sum(cb.isChecked() for cb in win.cpu_boxes.values()) == len(win.cpu_boxes) - 1,
         "unticking one core again keeps the others ticked")
    t.ok(core.cpu_choice(core.read_settings()).split, "...and splits again", win.cpu_reason.text())

# ---- the CPU map lines up: every column's boxes at one x, in every row and group ------------
def columns_line_up(boxes, what):
    by_col = {}
    for c, cb in boxes.items():
        pos = cb.mapTo(cb.window(), cb.rect().topLeft())
        by_col.setdefault(cb.parentWidget().layout().getItemPosition(cb.parentWidget().layout().indexOf(cb))[1],
                          set()).add((pos.x(), cb.width()))
    ok = by_col and all(len(v) == 1 for v in by_col.values())
    xs = sorted(next(iter(v))[0] for v in by_col.values()) if ok else []
    t.ok(ok and xs == sorted(set(xs)), "%s: every column's boxes at one x and one width" % what,
         {k: sorted(v) for k, v in sorted(by_col.items())})


columns_line_up(win.cpu_boxes, "this machine's CPU map")
labels = sorted(cb.text() for cb in win.cpu_boxes.values())
t.ok(len({len(x) for x in labels}) > 1 or len(labels) < 9, "the map has labels of different widths", labels[:4])

# a fake SMT machine (32 threads: core i = CPUs i and i+16, two cache groups): "0,16" ... "15,31"
import tempfile  # noqa: E402
from PyQt6.QtWidgets import QWidget, QVBoxLayout  # noqa: E402
fake = tempfile.mkdtemp(prefix="gm-smt-", dir=W)
cpud = os.path.join(fake, "devices", "system", "cpu")
os.makedirs(cpud)
open(os.path.join(cpud, "online"), "w").write("0-31\n")
for cpu in range(32):
    core_i = cpu % 16
    sib = "%d,%d" % (core_i, core_i + 16)
    group = "0-7,16-23" if core_i < 8 else "8-15,24-31"
    tdir = os.path.join(cpud, "cpu%d" % cpu, "topology")
    os.makedirs(tdir)
    for name in ("thread_siblings_list", "core_cpus_list"):
        open(os.path.join(tdir, name), "w").write(sib + "\n")
    cdir = os.path.join(cpud, "cpu%d" % cpu, "cache", "index3")
    os.makedirs(cdir)
    for k, v in (("level", "3"), ("shared_cpu_list", group), ("size", "32768K")):
        open(os.path.join(cdir, k), "w").write(v + "\n")
os.environ["NFUA_GAMEMODE_SYS"] = fake
try:
    lay = core.topo.Layout()
    holder = QWidget()
    QVBoxLayout(holder).addWidget(gm.cpu_grid(lay, lambda n: n * 2, lambda _on: None)[0])
    grid = holder.findChild(QWidget, "cpu_grid")
    holder.show(); app.processEvents(); time.sleep(0.2); app.processEvents()
    smt_boxes = {i: cb for i, cb in enumerate(grid.findChildren(gm.QCheckBox))}
    t.eq(len(smt_boxes), 16, "fake SMT machine: 16 cores in the map", sorted(cb.text() for cb in smt_boxes.values())[:3])
    t.ok(any("," in cb.text() or "–" in cb.text() for cb in smt_boxes.values()), "…labelled with both threads",
         [cb.text() for cb in smt_boxes.values()][:3])
    columns_line_up(smt_boxes, "SMT on")
    try:
        hidden.shot(os.path.join(shot, "cpus-smt.png"), int(holder.winId()))
    except Exception as e:
        print("no shot:", e)
    holder.close()
finally:
    os.environ.pop("NFUA_GAMEMODE_SYS")
win.cpu_mode.setCurrentIndex(win.cpu_mode.findData("off")); app.processEvents()
t.eq(core.cpu_choice(core.read_settings()).kind, "off", "Off is saved")
from nfua_common.testing import clipcheck  # noqa: E402
for idx, pname in enumerate(("Overview", "CPU Split", "Background Jobs", "Benchmark")):
    win.select_page(idx); app.processEvents()
    bad = clipcheck.find_clipped(win, include_labels=False)
    t.eq(bad, [], "%s page: zero clipped controls" % pname, bad)
for k in kids:
    k.kill()
qt_exit(t)
