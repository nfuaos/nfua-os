#!/usr/bin/env python3
"""The window shows at once, whatever the tray programs do. Offscreen, on a PRIVATE session bus
(its own runtime folder) with stand-ins (tests/fakeitems.py): a watcher, a taskbar, two quick
tray items, one with a 4 MB picture and one that answers only after 3 s. The real bus, the real
taskbar and the real tray are never asked.

    python3 tests/test_start.py            Last line: N passed, M failed.
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.environ.get("NFUA_COMMON") or os.path.join(os.path.dirname(ROOT), "nfua-common"))

from nfua_common import automation  # noqa: E402

if "--inner" not in sys.argv:                   # 1st step: a private bus with a runtime folder of its own
    import tempfile
    run = tempfile.mkdtemp(prefix="nfua-tray-bus.")
    env = {k: v for k, v in os.environ.items() if k not in ("DBUS_SESSION_BUS_ADDRESS", "DISPLAY", "SESSION_MANAGER")
           and not automation.is_marker(k)}
    env.update(XDG_RUNTIME_DIR=run, QT_NO_XDG_DESKTOP_PORTAL="1", QT_QPA_PLATFORM="offscreen")
    import signal
    # the whole run is bounded: after 100 s its process group (only our own children) is ended
    child = subprocess.Popen(["dbus-run-session", "--", sys.executable, os.path.abspath(__file__), "--inner"], env=env,
                             start_new_session=True)
    try:
        rc = child.wait(timeout=100)
    except subprocess.TimeoutExpired:
        os.killpg(child.pid, signal.SIGKILL)
        child.wait()
        print("FAIL  the test did not end within 100 s\n\n0 passed, 1 failed", flush=True)
        rc = 1
    import shutil
    shutil.rmtree(run, ignore_errors=True)
    sys.exit(rc)

from nfua_common.testing import offscreen  # noqa: E402

BUS = os.environ["DBUS_SESSION_BUS_ADDRESS"]
assert "/run/user/" not in BUS, "this must be the private bus"
TMP = offscreen.setup(app="nfua-tray", keep_bus=True)
os.environ.update(NFUA_TRAY_TEST_BUS=BUS, NFUA_TASKBAR_APP_ID="io.github.nfuaos.TaskbarTrayTest",
                  NFUA_TRAY_CONFIG_DIR=os.path.join(TMP, "tray"), NFUA_SHELL_THEME="dark")
SLOW_MS = 3000
import threading  # noqa: E402


def _too_long():
    print("FAIL  the test did not end within 80 s\n\n0 passed, 1 failed", flush=True)
    os._exit(1)


_guard = threading.Timer(80, _too_long)        # every wait below is bounded; this bounds the sum
_guard.daemon = True
_guard.start()
fake = subprocess.Popen([sys.executable, os.path.join(HERE, "fakeitems.py")], stdout=subprocess.PIPE, text=True,
                        env=dict(os.environ, SLOW_MS=str(SLOW_MS), ACTIONS_LOG=os.path.join(TMP, "actions.log")))
assert fake.stdout.readline().strip() == "ready", "the stand-ins did not start"

from PyQt6.QtCore import QEventLoop, QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
import app as tray  # noqa: E402
import traycore  # noqa: E402

passed = failed = 0
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))


def report():
    global passed, failed
    for name, ok, detail in results:
        passed, failed = passed + ok, failed + (not ok)
        print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "   [%s]" % (detail,) if detail and not ok else ""), flush=True)


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end and not cond():
        spin(10)
    return cond()


def row(w, sid):
    return next((a for a in w.apps if a["id"] == sid), None)


def scenario(attempt):
    # fresh saved records for every attempt
    traycore.CONF_DIR = os.path.join(TMP, "tray-%d" % attempt)
    traycore.CONFIG = os.path.join(traycore.CONF_DIR, "config.json")
    gaps, last = [], [time.monotonic()]          # how long the window's thread ever stood still

    def beat():
        now = time.monotonic()
        gaps.append(now - last[0])
        last[0] = now
    pulse = QTimer()
    pulse.timeout.connect(beat)
    pulse.start(10)

    t0 = time.monotonic()
    w = tray.Window()
    w.show()
    qapp.processEvents()
    shown = (time.monotonic() - t0) * 1000
    check("the window is on screen in under 300 ms (%.0f ms), before any tray program has answered" % shown,
          w.isVisible() and shown < 300 and not w.live, (shown, list(w.live)))
    quick = until(lambda: all(row(w, n) and row(w, n)["running"] for n in ("fast1", "fast2")) and w.state, 2000)
    done = (time.monotonic() - t0) * 1000
    check("the rows of the quick programs are complete in under 300 ms (%.0f ms): name, picture, place" % done,
          quick and done < 300 and row(w, "fast1")["title"] == "Fast1 program" and row(w, "fast1")["choice"] == "show"
          and row(w, "fast2")["choice"] == "notify" and row(w, "fast1")["pixmap"] is not None,
          (done, bool(w.state), sorted(w.live), [(a["id"], a["running"], a["choice"]) for a in w.apps]))
    big_row = until(lambda: (row(w, "big") or {}).get("pixmap"), 2000)
    check("the program with the 4 MB picture follows within 2 s (%.0f ms), as one 1024 px picture" % ((time.monotonic() - t0) * 1000),
          bool(big_row) and row(w, "big")["pixmap"][:2] == (1024, 1024))
    check("the slow program has no live row yet, and the window is usable meanwhile",
          not (row(w, "slow") or {}).get("running") and "slow" not in w.live)
    w.show_all.set_on(False)                     # paint and handle events while the slow one is out
    spin(600)
    late = until(lambda: (row(w, "slow") or {}).get("running"), SLOW_MS + 2500)
    took = (time.monotonic() - t0) * 1000
    check("the slow program's row is filled in when its answer comes (after %.1f s)" % (took / 1000),
          late and took >= SLOW_MS - 200 and row(w, "slow")["title"] == "Slow program", (took, sorted(w.live)))
    spin(3000)                                   # one more round of the 2.5 s refresh, slow item asked again
    worst = max(gaps) * 1000
    check("the window's thread never stood still for more than 150 ms in all that time (longest %.0f ms)" % worst,
          worst < 150 and len(gaps) > 300, (worst, len(gaps)))
    check("the saved records hold all four programs", set(traycore.load_config()["apps"]) >= {"fast1", "fast2", "big", "slow"},
          list(traycore.load_config()["apps"]))
    # a second window (saved records there): everything but "running" is on screen at once
    w.close()
    t1 = time.monotonic()
    w2 = tray.Window()
    w2.show()
    qapp.processEvents()
    again = (time.monotonic() - t1) * 1000
    check("opened again: all four rows are there at once from the saved records (%.0f ms)" % again,
          again < 300 and all(row(w2, n) for n in ("fast1", "fast2", "big", "slow")), (again, [a["id"] for a in w2.apps]))
    t = time.monotonic()
    p = traycore.sni_props([e for e in traycore.registered_items() if e.endswith("/big")][0])
    big = (time.monotonic() - t) * 1000
    check("reading the item with the 4 MB picture takes under 300 ms (%.0f ms)" % big, p is not None and big < 300, big)
    w2.close()
    pulse.stop()


try:
    qapp = QApplication(sys.argv[:1])
    tray.restyle(None, "dark")
    # The bounds are times on a machine that may be busy with other suites: up to three
    # attempts, the first one with every check right counts; else the last one is reported.
    for attempt in range(3):
        results.clear()
        scenario(attempt)
        if all(ok for _n, ok, _d in results):
            break
        if attempt < 2:
            print("(attempt %d: %s; once more)" % (attempt + 1, "; ".join(n[:60] for n, ok, _d in results if not ok)), flush=True)
            spin(SLOW_MS + 800)                  # the slow stand-in has answered the old window's question
    # a change made in the window reaches the taskbar as its own action ("tray-set"), on its bus name
    st = traycore.tray_state()
    traycore.tray_write(st, hideNew=False)
    try:
        with open(os.path.join(TMP, "actions.log")) as f:
            asked = f.read()
    except OSError:
        asked = ""
    check("a change in the window is sent to the taskbar as its tray-set action (new icons on the bar)",
          asked.startswith("tray-set ") and '\\"new_icons\\": \\"bar\\"' in asked, asked[:200])
    check("agent markers cover CLAUDE*, ANTIGRAVITY_* and AGY_* (M-110)",
          automation.is_marker("CLAUDECODE") and automation.is_marker("ANTIGRAVITY_AGENT")
          and automation.is_marker("AGY_ACCOUNT") and not automation.is_marker("HOME"))
    report()
finally:
    fake.terminate()

print("\n%d passed, %d failed" % (passed, failed), flush=True)
os._exit(1 if failed else 0)
