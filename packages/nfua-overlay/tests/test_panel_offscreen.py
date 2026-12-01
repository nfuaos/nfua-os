"""Offscreen Qt tests for the redesigned top gaming strip Panel:
- collapsed geometry (~820 x <=240 logical px)
- single-window inline drawers (expand/collapse, zero child popup windows, zero QMenu)
- Esc two-step behavior (drawer first, then panel) and clean reopen
- 1-click FPS Cap live toggle (auto Hz-3 & remembered cap) + cap picker drawer + custom QSpinBox
- 1-click V-Sync live cycle (game -> off -> on -> game)
- Replay, Record, HUD & Bench, Clips drawers, Mic green/red state, GPU pill visibility
- raw_key navigation across main tiles, utility buttons, and drawer controls
- readonly / agent-session gating on all write and live controls.
"""
import os
import sys

for _k in ("DISPLAY", "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER"):
    os.environ.pop(_k, None)
os.environ["QT_QPA_PLATFORM"] = "offscreen"

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_overlay import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
from nfua_common import instance  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

for _k in [k for k in os.environ if k.startswith("CLAUDE")]:
    del os.environ[_k]

W = os.environ["W"]
os.environ["NFUA_OVERLAY_BENCH"] = os.path.join(W, "Benchmarks")

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QKeyEvent  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMenu  # noqa: E402

from nfua_overlay import bench, settings, stats  # noqa: E402
from nfua_overlay.ui import look  # noqa: E402
from nfua_overlay.ui import panel as panel_mod  # noqa: E402
from nfua_overlay.ui import splash as splash_mod  # noqa: E402

t = Checks("panel offscreen")


class FakeActions:
    flag = os.path.join(W, "panel.open")

    def __init__(self):
        self.sent = []
        self.opened_settings = []
        self.opened_bench = 0
        self.opened_folder = 0
        self.opened_last = 0
        self.shots = 0
        self.benches = 0
        self.bench_on = False
        self.clip = "/tmp/fake-clip.mkv"
        self.gpu_data = {"name": "Test Graphics 1000", "temp": 55, "load": 42, "power": 135}
        self.panel = None

    def send(self, line):
        self.sent.append(line)
        return 0, {}

    def screenshot(self):
        self.shots += 1

    def open_folder(self):
        self.opened_folder += 1

    def open_last(self):
        self.opened_last += 1

    def last_clip(self):
        return self.clip

    def settings(self, page=None):
        self.opened_settings.append(page)

    def benchmarks(self):
        self.opened_bench += 1

    def bench_toggle(self):
        self.benches += 1
        self.bench_on = not self.bench_on

    def bench_state(self):
        return {"since": 1} if self.bench_on else None

    def gpu(self):
        return self.gpu_data

    def close_panel(self):
        if self.panel:
            self.panel.close_panel()


app = QApplication.instance() or QApplication(["nfua-overlay-test"])
lk = look.Look(1.0)
app.setFont(lk.font())
app.setStyleSheet(lk.qss())

# Stub daemon STATUS query so refresh() never waits on a socket timeout, while letting
# SETMANY fall back to config.merge_write on settings.json.
real_ask = instance.ask
fake_status = {"replay": False, "recording": False, "capturing": False, "mic_muted": False, "record": {"seconds": 0}}
instance.ask = lambda sock, line, timeout=0.5: (
    __import__("json").dumps(fake_status) if line == "STATUS" else None
)

try:
    act = FakeActions()
    p = panel_mod.Panel(lk, act)
    act.panel = p
    p._monitor_hz = lambda: 160.0

    # 1. Collapsed geometry & zero popup windows
    p.open()
    app.processEvents()
    t.ok(p.isVisible(), "panel opens")
    t.eq(p.open_drawer, None, "starts with no open drawer")
    t.ok(780 <= p.width() <= 860, "collapsed width ~820 logical px", p.width())
    t.ok(p.height() <= 240, "collapsed height <= 240 logical px", p.height())
    collapsed_h = p.height()
    t.eq(p.findChildren(QMenu), [], "zero child QMenu instances")
    t.eq([w for w in app.topLevelWidgets() if w.isVisible()], [p], "single visible top-level window only")
    for k in ("replay", "record", "fps_cap", "fps_cap_menu", "vsync", "hud", "clips", "mic", "shot", "settings"):
        t.ok(not p.tiles[k].icon().isNull(), "tile %s has a crisp icon" % k)
    # Repolished Alt+Z layout: fps_cap_menu is a full-width inline bottom pill (not a narrow side sliver)
    cap_g = p.tiles["fps_cap"].geometry()
    sub_g = p.tiles["fps_cap_menu"].geometry()
    t.ok(sub_g.width() == cap_g.width() and sub_g.y() >= cap_g.y() + cap_g.height(),
         "FPS Cap Presets pill sits cleanly below FPS Cap at full tile width (no side sliver)",
         ((cap_g.x(), cap_g.y(), cap_g.width(), cap_g.height()),
          (sub_g.x(), sub_g.y(), sub_g.width(), sub_g.height())))
    t.ok("&&" in p.tiles["hud"].text() and "  " not in p.tiles["hud"].text().splitlines()[0],
         "HUD & Bench escapes ampersand cleanly (no double-space mnemonic glitch)", p.tiles["hud"].text())
    t.eq(p.tile_hints["record"][0].text(), "Alt+F9", "Record tile shows configured Alt+F9 hotkey hint")
    t.eq(p.tile_hints["replay"][0].text(), "Alt+F10", "Replay tile shows configured Alt+F10 hotkey hint")
    t.eq(p.tile_hints["hud"][0].text(), "Alt+R", "HUD tile shows configured Alt+R hotkey hint")

    # 2. GPU stats pill visibility toggle
    t.ok(p.gpu_badge.isVisible() and "55 \u00b0C" in p.stats.text() and "42 %" in p.stats.text() and "135 W" in p.stats.text(),
         "compact GPU pill shown", p.stats.text())
    settings.apply_many({"gpu_stats": False})
    p.refresh_gpu()
    t.ok(not p.gpu_badge.isVisible(), "GPU pill hidden cleanly when gpu_stats is off")
    settings.apply_many({"gpu_stats": True})
    p.refresh_gpu()
    t.ok(p.gpu_badge.isVisible(), "GPU pill shown again when gpu_stats is on")

    # 3. Single-window inline drawers & Esc two-step
    p.press("replay")
    app.processEvents()
    t.eq(p.open_drawer, "replay", "replay tile opens replay inline drawer")
    t.ok(p.drawer_host.isVisible() and p.drawers["replay"].isVisible(), "replay drawer visible inside Panel")
    t.ok(p.height() > collapsed_h, "panel expands downward for inline drawer", (collapsed_h, p.height()))
    t.eq([w for w in app.topLevelWidgets() if w.isVisible()], [p], "still single top-level window with drawer open")
    p.raw_key("Escape")
    app.processEvents()
    t.ok(p.isVisible() and p.open_drawer is None, "first raw Escape closes drawer only, keeps panel open")
    t.eq(p.height(), collapsed_h, "panel collapses back to original height")
    p.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    app.processEvents()
    t.ok(not p.isVisible(), "second Escape closes the panel")

    # Reopen clears any drawer state cleanly
    p.open()
    p.press("hud")
    t.eq(p.open_drawer, "hud", "hud drawer open")
    p.close_panel()
    t.eq(p.open_drawer, None, "close_panel clears open drawer")
    p.open()
    t.eq(p.open_drawer, None, "reopening starts collapsed")

    # 4. 1-click FPS Cap live toggle (auto Hz-3 = 157 on 160 Hz) + cap picker drawer
    t.eq(stats.bench_settings()["fps_limit"], 0, "initial fps_limit is 0")
    p.press("fps_cap")
    t.eq(stats.bench_settings()["fps_limit"], 157, "1-click FPS Cap defaults to round(160)-3 = 157")
    t.eq(p.tiles["fps_cap"].text(), "FPS Cap\n157 FPS", "tile shows 157 FPS")
    p.press("fps_cap")
    t.eq(stats.bench_settings()["fps_limit"], 0, "second click toggles back to 0")
    t.eq(p.tiles["fps_cap"].text(), "FPS Cap\nOff", "tile shows Off")

    p.press("fps_cap_menu")
    t.eq(p.open_drawer, "fps_cap", "chevron sub-button opens FPS Cap picker drawer")
    t.eq(p.tiles["fps_cap_auto"].text(), "Auto (157)", "Auto preset shows Hz-3")
    p.press("fps_cap_120")
    t.eq(stats.bench_settings()["fps_limit"], 120, "120 preset sets live cap to 120")
    p.press("fps_cap")
    t.eq(stats.bench_settings()["fps_limit"], 0, "1-click toggles 120 -> 0")
    p.press("fps_cap")
    t.eq(stats.bench_settings()["fps_limit"], 120, "1-click remembers last non-zero cap 120")
    p.fps_cap_spin.setValue(90)
    p.press("fps_cap_apply")
    t.eq(stats.bench_settings()["fps_limit"], 90, "custom spinbox Apply sets live cap to 90")
    p.press("fps_cap_0")
    t.eq(stats.bench_settings()["fps_limit"], 0, "Off preset sets live cap to 0")
    p.press("fps_cap")
    t.eq(stats.bench_settings()["fps_limit"], 90, "1-click remembers custom cap 90")

    # 5. 1-click V-Sync cycle (game -> off -> on -> game)
    t.eq(stats.bench_settings()["vsync"], "game", "initial vsync is game")
    p.press("vsync")
    t.eq(stats.bench_settings()["vsync"], "off", "vsync cycles game -> off")
    t.eq(p.tiles["vsync"].text(), "V-Sync\nOff", "vsync tile says Off")
    p.press("vsync")
    t.eq(stats.bench_settings()["vsync"], "on", "vsync cycles off -> on")
    t.eq(p.tiles["vsync"].text(), "V-Sync\nOn", "vsync tile says On")
    p.press("vsync")
    t.eq(stats.bench_settings()["vsync"], "game", "vsync cycles on -> game")
    t.eq(p.tiles["vsync"].text(), "V-Sync\nGame", "vsync tile says Game")

    # 6. Replay, Record, HUD & Bench, Clips drawers & Mic green/red state
    p.press("replay")
    p.press("replay_toggle")
    t.ok("REPLAY toggle" in act.sent, "replay_toggle sends REPLAY toggle")
    fake_status.update({"replay": True, "capturing": True})
    p.refresh()
    t.eq(p.tiles["replay"].text(), "Instant Replay\nOn \u00b7 2m", "replay tile shows On · 2m")
    t.ok(p.tiles["s120"].isEnabled() and not p.tiles["s300"].isEnabled(), "save chips respect replay length")
    p.press("s60")
    t.ok("SAVE 60" in act.sent and not p.isVisible(), "s60 sends SAVE 60 and closes panel")

    p.open()
    p.press("record")
    t.eq(p.open_drawer, "record", "record drawer opens")
    p.press("record_settings")
    t.ok(act.opened_settings[-1] == "recording" and not p.isVisible(), "Recording settings opens recording page")

    p.open()
    p.press("hud")
    t.eq(p.open_drawer, "hud", "HUD & Bench drawer opens")
    p.press("p_detailed")
    t.eq(settings.load()["hud_preset"], "detailed", "preset pill switches to detailed")
    p.press("toggle_hud")
    t.eq(settings.load()["hud_start"], "shown", "Toggle HUD flips hud_start")
    p.press("bench")
    t.eq(act.benches, 1, "Benchmark Start/Stop triggers bench_toggle")
    p.press("results")
    t.ok(act.opened_bench == 1 and not p.isVisible(), "Results opens benchmarks window and closes panel")
    p.open()
    p.press("hud")
    p.press("hud_customise")
    t.ok(act.opened_settings[-1] == "perf" and not p.isVisible(), "Customize HUD opens perf page")

    p.open()
    p.press("clips")
    t.eq(p.open_drawer, "clips", "Clips drawer opens")
    p.press("open")
    t.ok(act.opened_last == 1 and not p.isVisible(), "Open Last Clip invokes open_last")
    p.open()
    p.press("clips")
    p.press("folder")
    t.ok(act.opened_folder == 1 and not p.isVisible(), "Show in Folder invokes open_folder")

    p.open()
    t.eq(p.tiles["mic"].property("mic"), "on", "Mic starts in green 'on' state")
    fake_status["mic_muted"] = True
    p.refresh()
    t.eq(p.tiles["mic"].property("mic"), "off", "Mic switches to red 'off' state when muted")
    fake_status["mic_muted"] = False

    # 7. raw_key navigation across main row, utility row, and open drawer (including QSpinBox)
    p.open()
    p.press("fps_cap_menu")
    p.raw_key("Down")
    t.eq(p.focus(), "fps_cap_0", "Down enters fps_cap drawer")
    for _ in range(5):
        p.raw_key("Right")
    t.eq(p.focus(), "fps_cap_spin", "Right reaches custom QSpinBox")
    p.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier))
    p.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_7, Qt.KeyboardModifier.NoModifier, "7"))
    p.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_5, Qt.KeyboardModifier.NoModifier, "5"))
    t.eq(p.fps_cap_spin.value(), 75, "typing digits while focused on fps_cap_spin updates value")
    p.raw_key("Return")
    t.eq(stats.bench_settings()["fps_limit"], 75, "Return on fps_cap_spin applies 75 FPS")
    p.raw_key("Up")
    t.eq(p.focus(), "fps_cap_menu", "Up from drawer returns to its opener tile")
    QTest.mouseClick(p.fps_cap_spin.lineEdit(), Qt.MouseButton.LeftButton)
    t.eq(p.focus(), "fps_cap_spin", "clicking spinbox lineEdit selects fps_cap_spin")
    p.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier))
    p.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_8, Qt.KeyboardModifier.NoModifier, "8"))
    p.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_8, Qt.KeyboardModifier.NoModifier, "8"))
    t.eq(p.fps_cap_spin.value(), 88, "digit keys after clicking spinbox lineEdit update value")

    # 8. Readonly / offline safety gating
    os.environ["NFUA_OVERLAY_READONLY"] = "1"
    p_ro = panel_mod.Panel(lk, act)
    p_ro.open()
    app.processEvents()
    t.ok(bool(p_ro.readonly), "NFUA_OVERLAY_READONLY activates readonly gate")
    for gk in ("replay_toggle", "s30", "record_toggle", "fps_cap", "fps_cap_0", "fps_cap_auto",
               "fps_cap_60", "fps_cap_120", "fps_cap_141", "fps_cap_spin", "fps_cap_apply",
               "vsync", "p_minimal", "p_pro", "toggle_hud", "bench", "mic", "shot"):
        t.ok(not p_ro.tiles[gk].isEnabled(), "readonly disables %s" % gk)
    sent_before = len(act.sent)
    shots_before = act.shots
    cap_before = stats.bench_settings()["fps_limit"]
    vs_before = stats.bench_settings()["vsync"]
    for gk in ("fps_cap", "vsync", "replay_toggle", "record_toggle", "mic", "shot", "bench"):
        p_ro.press(gk)
    t.eq(len(act.sent), sent_before, "readonly blocks send() even if press() is called directly")
    t.eq(act.shots, shots_before, "readonly blocks screenshot even if press('shot') is called directly")
    t.eq(stats.bench_settings()["fps_limit"], cap_before, "readonly blocks live fps_cap writes")
    t.eq(stats.bench_settings()["vsync"], vs_before, "readonly blocks live vsync writes")
    p_ro.close_panel()
    p.close_panel()

    # 9. Corner Splash Cards (click-through, non-focus-stealing, all 10 event cards + auto-dismiss)
    sm = splash_mod.SplashManager(lk)
    samples = [
        ("recording_started", {"game": "Test Game"}, "Recording started", "Alt+F9"),
        ("recording_saved", {"path": "/tmp/Test Game 2026.mkv", "seconds": 42}, "Recording saved", "0:42"),
        ("replay_saved", {"path": "/tmp/Test Game replay.mkv", "seconds": 120}, "Instant Replay saved", "2 min"),
        ("replay_on", {"waiting": False}, "Instant Replay ON", "2 min"),
        ("replay_off", {}, "Instant Replay OFF", "stopped"),
        ("screenshot_saved", {"path": "/tmp/Shot.png"}, "Screenshot saved", "Shot.png"),
        ("mic_muted", {}, "Mic muted", "Alt+F8"),
        ("mic_live", {}, "Mic live", "Microphone active"),
        ("bench_started", {"label": "no cap"}, "Benchmark started", "Alt+Shift+F2"),
        ("bench_saved", {"avg_fps": "144", "low1_fps": "112"}, "Benchmark saved", "144 avg"),
    ]
    for kind, kw, want_title, want_sub in samples:
        spec = sm.show_event(kind, duration_ms=120, **kw)
        app.processEvents()
        st_sp = sm.state()
        t.ok(st_sp["visible"] and st_sp["title"] == want_title and want_sub in st_sp["subtitle"],
             "splash %s shows %r / %r" % (kind, want_title, want_sub), (spec, st_sp))
        t.ok(bool(sm.card.windowFlags() & Qt.WindowType.WindowTransparentForInput)
             and bool(sm.card.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
             and sm.card.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
             and sm.card.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents),
             "splash %s is click-through and non-focus-stealing" % kind)
    import time as _time
    _time.sleep(0.20)
    app.processEvents()
    t.ok(not sm.state()["visible"], "splash card auto-dismisses cleanly after timer")
    sm.hide_now()

    # 10. Actions.bench_toggle() uses direct in-process SplashManager (never instance.ask self-deadlock)
    from nfua_overlay import hotkeys as _hk  # noqa: E402
    from nfua_overlay.ui import app as app_mod  # noqa: E402
    ask_calls = []

    def spy_ask(sock, line, timeout=0.5):
        ask_calls.append((sock, line))
        return None

    instance.ask = spy_ask
    os.makedirs(os.path.dirname(_hk.panel_sock()), exist_ok=True)
    open(_hk.panel_sock(), "w").close()
    try:
        class _DummyShell:
            splash = sm

            def splash_for_command(self, line, res):
                app_mod.Shell.splash_for_command(self, line, res)

        dsh = _DummyShell()
        actions = app_mod.Actions(dsh)
        os.makedirs(stats.bench_logs_dir(), exist_ok=True)
        # Start benchmark via Actions.bench_toggle() -> bench_started splash without instance.ask
        actions.bench_toggle()
        app.processEvents()
        t.eq(sm.state()["kind"], "bench_started", "Actions.bench_toggle() shows bench_started splash directly")
        t.eq([c for c in ask_calls if "SPLASH" in c[1]], [],
             "Actions.bench_toggle() never calls instance.ask(panel_sock, SPLASH) on Qt main thread", ask_calls)
        # Drop a fake MangoHud frame log and stop benchmark -> bench_saved splash directly
        log_csv = os.path.join(stats.bench_logs_dir(), "TestGame_2026-12-01_12-00-00.csv")
        with open(log_csv, "w") as f:
            f.write("os,cpu\nLinux,CPU\nfps,frametime,elapsed\n" + "".join("120.0,8.333,0\n" for _ in range(20)))
        actions.bench_toggle()
        app.processEvents()
        t.eq(sm.state()["kind"], "bench_saved", "Actions.bench_toggle() stop shows bench_saved splash directly")
        t.eq([c for c in ask_calls if "SPLASH" in c[1]], [],
             "Actions.bench_toggle() stop never calls instance.ask(panel_sock, SPLASH)", ask_calls)
        # splash_for_command uses effective_replay_seconds when capped
        dsh.splash_for_command("REPLAY on", {"replay": True, "effective_replay_seconds": 60, "replay_capped": True})
        app.processEvents()
        t.ok("1 min" in sm.state()["subtitle"],
             "splash_for_command('REPLAY on') uses effective capped seconds", sm.state())
        sm.hide_now()
    finally:
        try:
            os.unlink(_hk.panel_sock())
        except OSError:
            pass
finally:
    instance.ask = real_ask
    os.environ.pop("NFUA_OVERLAY_READONLY", None)

testing.qt_exit(t)
