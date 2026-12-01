"""M-71 offscreen Qt regression tests for Welcome's Internet / Wi-Fi step and Components offline banner.

Runs under `nfua_offscreen` with stand-ins (`tests/standins/nmcli`, `tests/standins/nfua-network`):
1. Online state: Internet step is auto-skipped, window opens on Keyboard with Back disabled,
   step bar shows Keyboard as step 1, and Components shows no offline banner.
2. Offline state: Internet step is shown first (`step == "network"`), Wi-Fi networks are listed,
   `Open Network Settings...` launches `nfua-network --page wifi`, advancing to Components shows
   the `"Offline — Connect to Wi-Fi"` banner with quick-connect action (`Connect to Wi-Fi` jumps
   to the Internet step), and connecting to Wi-Fi clears the offline banner.
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))

from nfua_welcome import wire  # noqa: E402,F401
from nfua_common import automation, testing  # noqa: E402
from nfua_common.testing import offscreen  # noqa: E402

TMP = offscreen.setup(app="nfua-welcome", model="B", scale="1")
os.environ.setdefault("W", TMP)
testing.require_harness()
import world  # noqa: E402

world.check_harness()
BEFORE = world.fingerprint()
for k in automation.keys():
    del os.environ[k]

from PyQt6.QtCore import QEventLoop, QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
from nfua_common import instance, scale  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
from nfua_welcome.ui import app as appmod, look  # noqa: E402

t = Checks("welcome-network-offscreen")


def spin(ms=40):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=15.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return bool(cond())


def new_win():
    app, win = appmod.build(scale_factor=1.0, first_sign_in=False)
    win.resize(1366, 768)
    win.show()
    until(lambda: all(win.ready.values()), 20)
    spin(40)
    return app, win


# ------------------------------------------------------------------ 1. Online (auto-skip)
w_on = world.World(network={
    "running": True, "state": "connected", "connectivity": "full",
    "wifi_available": True, "wifi_enabled": True,
    "networks": [{"in_use": True, "ssid": "OfficeNet", "signal": 92, "security": "WPA2"}],
}).apply()
world.clear_home_state()
_app, win_on = new_win()
t.eq(win_on.status()["step"], "keyboard", "online: Internet step is auto-skipped to Keyboard")
t.ok(win_on.status()["network"]["auto_skipped"], "online: network.auto_skipped is True")
t.ok(not win_on.back_btn.isEnabled(), "online: Back is disabled on Keyboard (first active step)")
t.ok(not win_on.step_items[0].isVisibleTo(win_on), "online: Internet step label is hidden in step bar")
t.eq(win_on.step_labels[1].text(), "1  Keyboard", "online: Keyboard is numbered step 1")
win_on.go(3)
spin(40)
t.ok(not win_on.ex_offline_banner.isVisibleTo(win_on), "online: no offline banner on Components")
win_on.close()
w_on.clean()

# ------------------------------------------------------------------ 2. Offline (Internet step + Components banner)
w_off = world.World(network={
    "running": True, "state": "disconnected", "connectivity": "none",
    "wifi_available": True, "wifi_enabled": True,
    "networks": [
        {"in_use": False, "ssid": "HomeWiFi", "signal": 88, "security": "WPA2", "password": "pass123"},
        {"in_use": False, "ssid": "GuestOpen", "signal": 50, "security": "Open"},
    ],
}).apply()
world.clear_home_state()
_app, win_off = new_win()
t.eq(win_off.status()["step"], "network", "offline: Welcome starts on Internet step")
t.ok(not win_off.status()["network"]["auto_skipped"], "offline: network.auto_skipped is False")
t.ok(not win_off.back_btn.isEnabled(), "offline: Back is disabled on Internet step")
t.ok(win_off.step_items[0].isVisibleTo(win_off), "offline: Internet step label is visible in step bar")
t.eq(win_off.step_labels[0].text(), "1  Internet", "offline: Internet is numbered step 1")
t.eq(win_off.net_list.count(), 2, "offline: Wi-Fi networks are listed")

# M-127: Step 1 Wi-Fi list item styling (selected/hover QSS + 32px row height) & Password auto-focus
qss = _app.styleSheet()
t.ok("QListWidget::item:selected" in qss and "selection-background-color" in qss,
     "M-127: QListWidget::item:selected and selection-background-color rules present in QSS")
t.ok("QListWidget::item:hover" in qss, "M-127: QListWidget::item:hover rule present in QSS")
t.ok("min-height:32px" in qss and "height:32px" in qss, "M-127: 32px row height rule present in QSS")
it0 = win_off.net_list.item(0)
t.eq(it0.sizeHint().height(), 32, "M-127: Wi-Fi item sizeHint height is 32px")
t.eq(win_off.net_list.visualItemRect(it0).height(), 32, "M-127: Wi-Fi item rendered row height is 32px")
# Select open network -> password disabled; select secured network -> password enabled & auto-focused
QApplication.setActiveWindow(win_off)
win_off.net_list.setCurrentRow(1)
spin(40)
t.ok(not win_off.net_pass_row.isEnabled() and win_off.net_connect_btn.isEnabled(),
     "M-127: selecting Open network disables password field and enables Connect")
win_off.net_list.setCurrentRow(0)
spin(40)
t.ok(win_off.net_pass_row.isEnabled() and win_off.net_pass.isEnabled(),
     "M-127: selecting secured network enables password field")
t.ok(win_off.focusWidget() is win_off.net_pass,
     "M-127: selecting secured Wi-Fi network auto-focuses the Password field", win_off.focusWidget())

# M-185: Empty password on secured WPA2/WPA3 must validate in UI BEFORE invoking nmcli
QApplication.setActiveWindow(win_off)
win_off.net_list.setCurrentRow(0)
spin(40)
win_off.net_pass.clear()
win_off.net_connect_btn.setFocus()
spin(20)
calls_before = len([c for c in w_off.calls("nmcli") if "connect" in c["args"]])
win_off.net_connect_btn.click()
spin(40)
calls_after = len([c for c in w_off.calls("nmcli") if "connect" in c["args"]])
t.eq(calls_after, calls_before, "M-185: empty password on secured SSID does not invoke nmcli")
t.ok(win_off.net_note.isVisibleTo(win_off) and win_off.net_note.objectName() == "warn",
     "M-185: empty password shows friendly warning note")
t.ok("HomeWiFi" in win_off.net_note.text() and "password" in win_off.net_note.text().lower(),
     "M-185: empty password prompt mentions SSID and password", win_off.net_note.text())
t.ok(win_off.focusWidget() is win_off.net_pass,
     "M-185: empty password validation focuses the password input field", win_off.focusWidget())

# M-185: Wrong password shows translated friendly error (not raw nmcli stderr)
win_off.net_last = None
win_off.net_pass.setText("wrongpass")
win_off.net_connect_btn.click()
t.ok(until(lambda: not win_off.net_busy and win_off.net_last is not None, 10),
     "M-185: wrong password connect finishes")
t.ok(win_off.net_note.isVisibleTo(win_off) and win_off.net_note.objectName() == "warn",
     "M-185: wrong password displays warn note")
t.ok("Secrets were required" not in win_off.net_note.text() and "802-11" not in win_off.net_note.text()
     and "password" in win_off.net_note.text().lower(),
     "M-185: UI displays translated friendly password error", win_off.net_note.text())

# Launch Network Settings from Internet step
win_off.net_open_btn.click()
t.ok(until(lambda: w_off.read("network-opened.json") is not None, 10), "Open Network Settings launches nfua-network")
t.eq((w_off.read("network-opened.json") or {}).get("args"), ["--page", "wifi"],
     "nfua-network opened on the Wi-Fi page")

# Advance to Components while still offline -> Offline banner must appear
win_off.next()
t.eq(win_off.status()["step"], "keyboard", "Next from Internet goes to Keyboard")
t.ok(win_off.back_btn.isEnabled(), "offline: Back is enabled on Keyboard to return to Internet")
win_off.next()
win_off.next()
spin(60)
t.eq(win_off.status()["step"], "extras", "reached Components step while offline")
t.ok(win_off.ex_offline_banner.isVisibleTo(win_off), "offline: Offline banner is visible on Components")
t.ok("Offline — Connect to Wi-Fi" in win_off.ex_offline_label.text(),
     "offline banner has exact 'Offline — Connect to Wi-Fi' text", win_off.ex_offline_label.text())

# Quick-connect action jumps back to Internet step and connects
win_off.ex_wifi_btn.click()
spin(40)
t.eq(win_off.status()["step"], "network", "quick-connect action jumps to Internet step")
win_off.net_list.setCurrentRow(0)
win_off.net_pass.setText("pass123")
win_off.net_connect_btn.click()
t.ok(until(lambda: (win_off.net_state or {}).get("online") is True, 15),
     "connecting via Wi-Fi UI transitions Welcome to online", win_off.net_state)
t.ok(not win_off.ex_offline_banner.isVisible(), "after connecting, offline banner on Components clears")
win_off.go(3)
spin(60)
t.ok(not win_off.ex_offline_banner.isVisibleTo(win_off), "Components stays without offline banner once online")

win_off.close()
w_off.clean()

# ------------------------------------------------------------------ 2b. M-184 Cold-boot Wi-Fi scanning + 2s auto-poll
# Case A: 0 networks initially -> calm scanning status (non-error "dim") -> 2s auto-poll populates SSIDs
w_scan = world.World(network={
    "running": True, "state": "disconnected", "connectivity": "none",
    "wifi_available": True, "wifi_enabled": True, "networks": [],
}).apply()
world.clear_home_state()
_app, win_scan = new_win()
t.eq(win_scan.status()["step"], "network", "M-184: cold boot with 0 networks starts on Internet step")
t.eq(win_scan.net_status.text(), "Scanning for Wi-Fi networks...",
     "M-184: calm scanning text shown instead of red offline error")
t.eq(win_scan.net_status.objectName(), "dim",
     "M-184: scanning status uses calm non-error 'dim' style (not 'warn')")
t.ok(win_scan.net_poll_timer.isActive() and win_scan.net_poll_timer.interval() == 2000,
     "M-184: 2000 ms auto-poll QTimer is active when Wi-Fi radio is on and 0 SSIDs found")
w_scan.write("network.json", {
    "running": True, "state": "disconnected", "connectivity": "none",
    "wifi_available": True, "wifi_enabled": True,
    "networks": [{"in_use": False, "ssid": "ColdBootNet", "signal": 80, "security": "WPA3", "password": "pw"}],
})
t.ok(until(lambda: win_scan.net_list.count() == 1, 6.0),
     "M-184: 2s auto-poll populates SSIDs as soon as scan results arrive")
t.ok(not win_scan.net_poll_timer.isActive(),
     "M-184: auto-poll timer stops once SSIDs populate")
t.ok("Pick a Wi-Fi network" in win_scan.net_status.text(),
     "M-184: status updates cleanly after SSIDs populate", win_scan.net_status.text())
win_scan.close()
w_scan.clean()

# Case B: Auto-poll stops when machine goes online
w_online_poll = world.World(network={
    "running": True, "state": "disconnected", "connectivity": "none",
    "wifi_available": True, "wifi_enabled": True, "networks": [],
}).apply()
world.clear_home_state()
_app, win_op = new_win()
t.ok(win_op.net_poll_timer.isActive(), "M-184 online-transition: auto-poll timer starts")
w_online_poll.write("network.json", {
    "running": True, "state": "connected", "connectivity": "full",
    "wifi_available": True, "wifi_enabled": True,
    "networks": [{"in_use": True, "ssid": "AutoNet", "signal": 95, "security": "WPA2"}],
})
t.ok(until(lambda: (win_op.net_state or {}).get("online") is True, 6.0),
     "M-184 online-transition: auto-poll detects online transition")
t.ok(not win_op.net_poll_timer.isActive() and win_op.net_status.objectName() == "good",
     "M-184 online-transition: timer stops and status turns good")
win_op.close()
w_online_poll.clean()

# Case C: Auto-poll stops cleanly on page leave and window close, and respects scan cap/timeout
w_cap = world.World(network={
    "running": True, "state": "disconnected", "connectivity": "none",
    "wifi_available": True, "wifi_enabled": True, "networks": [],
}).apply()
world.clear_home_state()
_app, win_cap = new_win()
t.ok(win_cap.net_poll_timer.isActive(), "M-184 leave/timeout: timer active on step 0")
win_cap.next()
spin(40)
t.eq(win_cap.status()["step"], "keyboard", "M-184 leave: moved to Keyboard")
t.ok(not win_cap.net_poll_timer.isActive(), "M-184 leave: timer stops cleanly when leaving Wi-Fi page")
win_cap.back()
spin(40)
t.ok(win_cap.net_poll_timer.isActive(), "M-184 leave: returning to empty Wi-Fi page resumes scanning")
win_cap.net_poll_timer.setInterval(50)
win_cap.net_scan_deadline = time.monotonic() + 0.12
t.ok(until(lambda: win_cap.net_scan_timed_out, 3.0), "M-184 timeout: scan cap expires cleanly")
t.ok(not win_cap.net_poll_timer.isActive(), "M-184 timeout: timer stops after scan cap")
t.eq(win_cap.net_status.objectName(), "dim", "M-184 timeout: post-timeout message stays calm ('dim', not 'warn')")
t.ok("No Wi-Fi networks" in win_cap.net_status.text(),
     "M-184 timeout: shows calm no-networks message", win_cap.net_status.text())
# Manual Refresh resets scan window and restarts polling; closing stops timer cleanly
win_cap.net_refresh()
t.ok(until(lambda: not win_cap.net_busy, 5.0), "M-184 refresh: manual refresh finishes")
t.ok(win_cap.net_poll_timer.isActive(), "M-184 refresh: resumes polling if still 0 networks")
win_cap.close()
spin(40)
t.ok(not win_cap.net_poll_timer.isActive(), "M-184 close: timer stops cleanly on close")
w_cap.clean()

# Case D: Lifecycle & race regressions (hide/close vs in-flight callbacks, stale poll gen vs refresh/connect)
w_race = world.World(network={
    "running": True, "state": "disconnected", "connectivity": "none",
    "wifi_available": True, "wifi_enabled": True, "networks": [],
}).apply()
world.clear_home_state()
_app, win_race = new_win()
empty_res = dict(win_race.net_state)
t.ok(win_race.net_poll_timer.isActive(), "M-184 race: timer starts active on step 0")

# 1) hideEvent stops timer and prevents in-flight poll/refresh from restarting it; showEvent resumes it
win_race.hide()
spin(30)
t.ok(not win_race.net_poll_timer.isActive(), "M-184 race: hideEvent stops timer")
win_race.net_refreshed(empty_res)
win_race._net_poll_done(empty_res, win_race.net_poll_gen)
t.ok(not win_race.net_poll_timer.isActive(),
     "M-184 race: in-flight refresh/poll does not restart timer while hidden")
win_race.show()
spin(30)
t.ok(win_race.net_poll_timer.isActive(), "M-184 race: showEvent resumes scanning on step 0")

# 2) Stale _net_poll_done() cannot overwrite net_refreshed() or net_connected() results
win_race._net_auto_poll()
stale_gen = win_race.net_poll_gen
w_race.write("network.json", {
    "running": True, "state": "disconnected", "connectivity": "none",
    "wifi_available": True, "wifi_enabled": True,
    "networks": [{"in_use": False, "ssid": "FreshNet", "signal": 85, "security": "WPA2", "password": "pw1"}],
})
win_race.net_refresh()
t.ok(until(lambda: not win_race.net_busy and win_race.net_list.count() == 1, 6.0),
     "M-184 race: manual refresh populates FreshNet")
win_race._net_poll_done(empty_res, stale_gen)
t.eq(win_race.net_list.count(), 1, "M-184 race: stale poll callback does not overwrite net_refreshed()")
t.eq(win_race.net_list.item(0).data(appmod.ROLE_ID), "FreshNet",
     "M-184 race: FreshNet stays in list after stale poll arrives")
t.ok(not win_race.net_poll_timer.isActive(), "M-184 race: stale poll does not restart timer")

# Same generation guard against net_connect()
stale_gen_conn = win_race.net_poll_gen
win_race.net_list.setCurrentRow(0)
win_race.net_pass.setText("pw1")
win_race.net_connect_btn.click()
t.ok(until(lambda: not win_race.net_busy and (win_race.net_state or {}).get("online") is True, 6.0),
     "M-184 race: connect transitions to online")
win_race._net_poll_done(empty_res, stale_gen_conn)
t.ok((win_race.net_state or {}).get("online") is True and win_race.net_list.count() == 1,
     "M-184 race: stale poll callback does not overwrite net_connected()")
win_race.close()
w_race.clean()

# 3) closeEvent while refresh is in-flight prevents net_refreshed() from restarting timer
w_close_race = world.World(network={
    "running": True, "state": "disconnected", "connectivity": "none",
    "wifi_available": True, "wifi_enabled": True, "networks": [],
}).apply()
world.clear_home_state()
_app, win_cr = new_win()
win_cr.net_refresh()
win_cr.close()
t.ok(until(lambda: not win_cr.net_busy, 6.0), "M-184 close-race: in-flight refresh completes after close")
spin(30)
t.ok(win_cr.closing_ok and not win_cr.net_poll_timer.isActive(),
     "M-184 close-race: accepted close prevents in-flight refresh from restarting timer")
win_cr._net_poll_done(dict(win_cr.net_state), win_cr.net_poll_gen)
t.ok(not win_cr.net_poll_timer.isActive(),
     "M-184 close-race: _net_poll_done after close does not restart timer")
w_close_race.clean()

# ------------------------------------------------------------------ 3. M-138 Scaling audit (100% / 150% / 200% + no double-scaling)
t.eq((look.Look(1.0).px(12), look.Look(1.5).px(12), look.Look(2.0).px(12)), (12, 18, 24),
     "M-138: Look.px scales 12px -> 12/18/24 at DPR 1.0")
w_scale = world.World().apply()
for sc_str, exp_px, exp_row, exp_h1 in (("1", 12, 32, 24), ("1.5", 18, 48, 36), ("2", 24, 64, 48)):
    # Model B (qt_scaling_off): dpr=1.0, Look scales cleanly once
    probe_b = """
import os, sys
sys.path.insert(0, %r)
from nfua_welcome import wire
from nfua_common import scale
from nfua_common.qt import crisp, leave
os.environ["QT_SCREEN_SCALE_FACTORS"] = %r
scale.qt_scaling_off("nfua-welcome")
from PyQt6.QtWidgets import QApplication
from nfua_welcome.ui import app as appmod
qa, win = appmod.build()
win.show()
QApplication.processEvents()
print("B", crisp.screen_dpr(), win.lk.s, win.title.fontInfo().pixelSize(), win.net_pass.fontInfo().pixelSize(), win.lk.px(32))
win.close()
leave.leave(0, threads=[t for t in win.worker.threads if t.is_alive()])
""" % (HERE, sc_str)
    env_b = w_scale.child_env(QT_QPA_PLATFORM="offscreen")
    env_b.pop("NFUA_WELCOME_SCALE", None)
    env_b.pop("QT_ENABLE_HIGHDPI_SCALING", None)
    rb = subprocess.run([sys.executable, "-c", probe_b], capture_output=True, text=True, env=env_b, timeout=20)
    parts_b = rb.stdout.strip().splitlines()[-1].split() if rb.stdout.strip() else []
    t.eq((rb.returncode, parts_b),
         (0, ["B", "1.0", str(float(sc_str)), str(exp_h1), str(exp_px), str(exp_row)]),
         "M-138 Model B %sx: clean single scaling (dpr=1.0, h1=%d, body=%d, row=%d)" % (
             sc_str, exp_h1, exp_px, exp_row), rb.stderr)

for sc_str in ("1.5", "2"):
    # Model A (Qt scaling active, qt_scaling_off NOT called): Look must stay 1.0 logical (no 2.25x/4x blowup)
    probe_a = """
import os, sys
sys.path.insert(0, %r)
from nfua_welcome import wire
from nfua_common.qt import crisp, leave
from PyQt6.QtWidgets import QApplication
from nfua_welcome.ui import app as appmod
qa, win = appmod.build()
win.show()
QApplication.processEvents()
print("A", crisp.screen_dpr(), win.lk.s, win.lk.px(12), win.title.fontInfo().pixelSize(), win.card.width())
win.close()
leave.leave(0, threads=[t for t in win.worker.threads if t.is_alive()])
""" % (HERE,)
    env_a = w_scale.child_env(QT_QPA_PLATFORM="offscreen", QT_SCREEN_SCALE_FACTORS=sc_str)
    env_a.pop("NFUA_WELCOME_SCALE", None)
    env_a.pop("QT_ENABLE_HIGHDPI_SCALING", None)
    env_a.pop("NFUA_COMMON_ENV_SAVED", None)
    ra = subprocess.run([sys.executable, "-c", probe_a], capture_output=True, text=True, env=env_a, timeout=20)
    parts_a = ra.stdout.strip().splitlines()[-1].split() if ra.stdout.strip() else []
    t.eq((ra.returncode, parts_a),
         (0, ["A", str(float(sc_str)), "1.0", "12", "24", "860"]),
         "M-138 Qt scaling %sx: Look uses 1.0 logical px (no 2.25x/4x double-scaling)" % sc_str, ra.stderr)

# ------------------------------------------------------------------ 4. M-152 Offscreen real-entrypoint run.py smoke test
world.clear_home_state()
smoke_env = w_scale.child_env(
    QT_QPA_PLATFORM="offscreen",
    QT_NO_XDG_DESKTOP_PORTAL="1",
    QT_SCREEN_SCALE_FACTORS="2",
    NFUA_SHELL_SCALE="2",
)
smoke_env.pop("NFUA_WELCOME_SCALE", None)
smoke_env.pop("QT_ENABLE_HIGHDPI_SCALING", None)
smoke_sock = instance.socket_path("nfua-welcome")
smoke_proc = subprocess.Popen(
    [sys.executable, os.path.join(HERE, "run.py")],
    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    env=smoke_env, stdin=subprocess.DEVNULL,
)
smoke_status = None
deadline = time.monotonic() + 15.0
while time.monotonic() < deadline and smoke_proc.poll() is None:
    rep = instance.ask(smoke_sock, "STATUS", timeout=1.0)
    if rep:
        try:
            smoke_status = json.loads(rep)
            if smoke_status.get("running") and smoke_status.get("painted"):
                break
        except ValueError:
            pass
    time.sleep(0.1)
t.ok(isinstance(smoke_status, dict) and smoke_status.get("running") is True and smoke_status.get("painted") is True,
     "M-152: run.py GUI starts cleanly offscreen and reports running+painted STATUS", smoke_status)
if smoke_proc.poll() is None:
    instance.ask(smoke_sock, "QUIT", timeout=3.0)
try:
    _sout, serr = smoke_proc.communicate(timeout=10)
except subprocess.TimeoutExpired:
    smoke_proc.kill()
    _sout, serr = smoke_proc.communicate(timeout=5)
t.eq(smoke_proc.returncode, 0, "M-152: run.py exits 0 cleanly on QUIT", serr)
t.ok("NameError" not in serr and "AttributeError" not in serr and "Traceback" not in serr,
     "M-152: run.py launch has zero NameError/AttributeError/Traceback", serr)
w_scale.clean()

world.clear_home_state()
t.eq(world.fingerprint(), BEFORE, "the real keyboard settings, Studio files and Welcome marker are unchanged")
testing.qt_exit(t, threads=win_off.worker.threads)
