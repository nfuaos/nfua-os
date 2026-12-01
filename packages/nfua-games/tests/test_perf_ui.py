"""Perf P1-24 unit tests: CoverLoader byte-capped LRU cache and pausing the 4 s rescan
(and file-watcher debounce) while the Game Library window is hidden, minimized, or covered."""
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(os.path.dirname(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_games import wire  # noqa: E402,F401
from nfua_common import scale, testing  # noqa: E402

testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402
import fixtures  # noqa: E402

W = os.environ["W"]
P = fixtures.build(os.path.join(W, "lib-perf-ui"))
fixtures.apply(P)

scale.qt_scaling_off("nfua-games")
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QColor, QImage  # noqa: E402
from PyQt6.QtWidgets import QWidget  # noqa: E402
from nfua_games.ui import app as appmod, widgets  # noqa: E402

t = Checks("perf-ui")
sh = appmod.Shell(scale_factor=2)
qa = sh.app
win = sh.win
win.worker.sync = True
win.loader.sync = True


def spin(ms=60):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        qa.processEvents()
        time.sleep(0.005)


def test_cover_cache_byte_cap():
    # Create 4 tiny PNG files on disk; decoded at 64x64 ARGB32 = 16,384 bytes each.
    cov_dir = os.path.join(W, "covers-cap")
    os.makedirs(cov_dir, exist_ok=True)
    paths_list = []
    for i in range(4):
        p = os.path.join(cov_dir, "c%d.png" % i)
        img = QImage(64, 64, QImage.Format.Format_ARGB32)
        img.fill(QColor(40 * i, 80, 120))
        img.save(p, "PNG")
        paths_list.append(p)

    # Default byte cap is 48 MiB (never unbounded ~325 MB)
    t.eq(widgets.CoverLoader().max_bytes, 48 * 1024 * 1024, "default CoverLoader byte cap is 48 MiB")

    # Small cap: 40,000 bytes fits 2 x 16,384-byte images (32,768 <= 40,000), evicts on 3rd
    loader = widgets.CoverLoader(max_bytes=40000)
    loader.sync = True
    try:
        im0 = loader.get(paths_list[0], 64, 64, "crop")
        im1 = loader.get(paths_list[1], 64, 64, "crop")
        t.ok(im0 is not None and not im0.isNull() and im1 is not None, "first two covers cached")
        t.eq(loader.cache_bytes, 2 * 16384, "tracked cache_bytes matches decoded images")
        # Touch entry 0 so entry 1 becomes LRU
        t.ok(loader.get(paths_list[0], 64, 64, "crop") is not None, "LRU hit on cover 0")
        loader.get(paths_list[2], 64, 64, "crop")
        t.ok(loader.cache_bytes <= loader.max_bytes, "cache_bytes stays within byte cap (%d <= %d)"
             % (loader.cache_bytes, loader.max_bytes))
        t.eq(len(loader.cache), 2, "LRU evicted oldest entry to stay under byte cap")
        k0 = loader.key(paths_list[0], 64, 64, "crop")
        k1 = loader.key(paths_list[1], 64, 64, "crop")
        k2 = loader.key(paths_list[2], 64, 64, "crop")
        t.ok(k0 in loader.cache and k2 in loader.cache and k1 not in loader.cache,
             "LRU kept recently accessed cover 0 and evicted cover 1", list(loader.cache))
        # Oversized single decode must not blow past max_bytes in cache
        big = loader.get(paths_list[3], 256, 256, "crop")
        t.ok(big is not None and not big.isNull(), "oversized image still decoded for caller")
        t.ok(loader.cache_bytes <= loader.max_bytes, "oversized image not retained above byte cap")
        loader.clear()
        t.eq((len(loader.cache), loader.cache_bytes), (0, 0), "clear() drops all entries and resets cache_bytes")
    finally:
        loader.shutdown()


def test_poll_paused_when_hidden_or_covered():
    sh.show("")
    spin(250)
    scans = [0]
    orig_scan = win.worker.scan

    def counted_scan():
        scans[0] += 1
        return orig_scan()

    win.worker.scan = counted_scan
    try:
        # Simulate a running game while window is visible and active
        win.started["local:epsilon"] = time.monotonic()
        win.activateWindow()
        spin(120)
        win._update_poll()
        t.ok(win._window_in_front(), "window is in front when visible and active")
        t.ok(win.poll.isActive(), "4 s poll active while window is in front and a game runs")

        # Cover / deactivate the Game Library with another window (e.g. a fullscreen game)
        blocker = QWidget()
        blocker.setWindowTitle("Fullscreen Game")
        blocker.resize(800, 600)
        blocker.show()
        blocker.activateWindow()
        spin(150)
        t.ok(not win.isActiveWindow(), "blocker window took active focus")
        t.ok(not win._window_in_front(), "_window_in_front() is False when covered/inactive")
        t.ok(not win.poll.isActive(), "4 s poll pauses immediately when covered/inactive")

        # Calling _poll() or triggering file-watcher while covered must NOT scan
        scans_before = scans[0]
        win._poll()
        win._fsw_event("changed")
        spin(80)
        t.eq(scans[0], scans_before, "covered window does not scan on poll or fsw event")
        t.ok(not win.fsw_timer.isActive(), "fsw_timer stays stopped while covered")
        t.ok(win._fsw_dirty, "_fsw_dirty marks pending filesystem change for catch-up")

        # Bring Game Library back to front -> catches up once and resumes poll
        blocker.hide()
        win.activateWindow()
        spin(150)
        t.ok(scans[0] > scans_before, "returning to front triggers catch-up scan for deferred fsw change")
        t.ok(not win._fsw_dirty, "_fsw_dirty cleared after catch-up")

        # Minimizing stops poll
        win.showMinimized()
        spin(150)
        t.ok(not win.poll.isActive(), "4 s poll paused while minimized")
        win.showNormal()
        win.activateWindow()
        spin(150)

        # Hiding stops poll and clears decoded cover cache
        sample_cov = os.path.join(W, "covers-cap", "c0.png")
        if os.path.isfile(sample_cov):
            win.loader.get(sample_cov, 100, 150, "crop")
            t.ok(win.loader.cache_bytes > 0, "cover decoded into window loader before hide")
        win.hide()
        spin(120)
        t.ok(not win.poll.isActive(), "4 s poll stopped on hide")
        t.eq((len(win.loader.cache), win.loader.cache_bytes), (0, 0), "cover cache cleared on hide")
    finally:
        win.worker.scan = orig_scan
        win.started.clear()


def test_gameactive_in_front_pauses_poll_and_clears_covers():
    import json
    from nfua_common import gameactive
    sh.show("")
    spin(200)
    win.started["local:epsilon"] = time.monotonic()
    scans = [0]
    orig_scan = win.worker.scan
    win.worker.scan = lambda: scans.__setitem__(0, scans[0] + 1)
    gm_dir = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua", "gamemode")
    os.makedirs(gm_dir, exist_ok=True)
    gm_state = os.path.join(gm_dir, "state.json")
    try:
        win.activateWindow()
        win._update_poll()
        spin(150)
        t.ok(win._window_in_front() and win.poll.isActive(),
             "window is in front and 4s poll active before gameactive triggers")
        sample_cov = os.path.join(W, "covers-cap", "c0.png")
        if os.path.isfile(sample_cov):
            win.loader.get(sample_cov, 100, 150, "crop")
            t.ok(win.loader.cache_bytes > 0, "cover decoded before game goes in front")

        with open(gm_state, "w", encoding="utf-8") as f:
            json.dump({"active": True, "pid": os.getpid()}, f)
        gameactive.clear_cache()

        t.ok(not win._window_in_front(), "_window_in_front() returns False when gameactive.is_game_in_front() is True")
        scans_before = scans[0]
        win._poll()
        t.eq((len(win.loader.cache), win.loader.cache_bytes), (0, 0),
             "decoded cover cache cleared when game goes in front during poll")
        win._fsw_event("changed")
        spin(80)
        t.eq(scans[0], scans_before, "gameactive pauses _poll and _fsw_event scans")
        t.ok(not win.poll.isActive(), "poll timer stopped when game goes in front")
        t.eq(win.fetch_covers(), False, "fetch_covers() skipped while game is in front")
    finally:
        if os.path.exists(gm_state):
            os.unlink(gm_state)
        gameactive.clear_cache()
        win.worker.scan = orig_scan
        win.started.clear()


for fn in (test_cover_cache_byte_cap, test_poll_paused_when_hidden_or_covered,
           test_gameactive_in_front_pauses_poll_and_clears_covers):
    t.section(fn)
sys.exit(t.finish())
