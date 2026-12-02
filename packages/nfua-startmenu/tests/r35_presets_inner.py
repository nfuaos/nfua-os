#!/usr/bin/env python3
"""Regression test (R35): Start Menu size_preset (compact | normal | large), dynamic ROW_LIST /
ICON_LIST scaling, explicit key interop, and roomier All Programs layout without scrolling.

Runs inside nfua_hidden (tests/sandbox.sh):
    python3 tests/r35_presets_inner.py MENU.py
"""
import importlib.util
import json
import os
import subprocess
import sys
import time

F = sys.argv[1]
HOME, REAL = os.environ["HOME"], os.environ["REAL_HOME"]
assert HOME != REAL and os.environ.get("DISPLAY", ":0").split(".")[0] not in (":0", "")
CONF = os.path.join(HOME, ".config", "nfua", "startmenu", "config.json")
os.environ["NFUA_STARTMENU_DRYRUN"] = "1"
os.environ["QT_NO_XDG_DESKTOP_PORTAL"] = "1"
os.environ["XDG_CURRENT_DESKTOP"] = "XFCE"

ok = bad = 0


def check(name, cond, info=""):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(info)), flush=True)


def run(*a, timeout=15):
    return subprocess.run([sys.executable, F, *a], capture_output=True, text=True, timeout=timeout)


def status():
    return json.loads(run("--status").stdout)


def wait_for(fn, secs=15):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.1)
    return False


# 1. --keys / --keys --json expose size_preset cleanly
kj = json.loads(run("--keys", "--json").stdout)
sp = kj.get("size_preset") or {}
check("--keys --json exposes size_preset with default normal and choices compact/normal/large",
      sp.get("default") == "normal" and sp.get("choices") == ["compact", "normal", "large"], sp)
kt = run("--keys").stdout
check("--keys table includes size_preset", "size_preset" in kt and "compact" in kt and "large" in kt)

# 2. Default (normal) values while stopped (without creating config.json)
check("--get size_preset defaults to normal when stopped", run("--get", "size_preset").stdout.strip() == '"normal"')
st0 = status()
check("stopped default dimensions match normal preset (407x490, row_height=32, icon_size=24, font_px=13)",
      st0["settings"]["size_preset"] == "normal" and st0["settings"]["width"] == 407
      and st0["settings"]["height"] == 490 and st0["settings"]["row_height"] == 32
      and st0["settings"]["icon_size"] == 24 and st0["settings"]["font_px"] == 13
      and not os.path.exists(CONF), st0["settings"])

# 3. Verify normal preset fits >= 13 All Programs folders cleanly in LIST[3] without scrolling
spec = importlib.util.spec_from_file_location("w7_r35", F)
w7 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w7)
check("normal preset layout: H=490, ROW_LIST=28, ICON_LIST=22, LIST[3] fits >= 14 rows without scrolling",
      w7.H == 490 and w7.ROW_LIST == 28 and w7.ICON_LIST == 22 and w7.LIST[3] // w7.ROW_LIST >= 14,
      (w7.H, w7.ROW_LIST, w7.ICON_LIST, w7.LIST))

# 3b. P2 edge cases: invalid hand-edited height falls back to active preset default (compact -> 443),
# and large preset clamped to HEIGHT_MIN (380) never overlaps right-column rows with power button
bad_compact = w7.current_settings({"size_preset": "compact", "height": "bad", "width": 99999})
check("invalid hand-edited height/width with size_preset=compact falls back to compact defaults (443, 407)",
      bad_compact["height"] == 443 and bad_compact["width"] == 407, bad_compact)
bad_large = w7.current_settings({"size_preset": "large", "height": -5})
check("invalid hand-edited height with size_preset=large falls back to large default (560)",
      bad_large["height"] == 560 and bad_large["width"] == 470, bad_large)

from PyQt6.QtWidgets import QApplication  # noqa: E402
_app = QApplication.instance() or QApplication(["nfua-startmenu"])
w7.set_look("dark")
w7.set_icon_theme()
orig_row_home, orig_h = w7.ROW_HOME, w7.H
w7.ROW_HOME = 38
w7._layout(w7.HEIGHT_MIN)
clamped_menu = w7.StartMenu()
right_rows = [r for r in clamped_menu.findChildren(w7.Row)
              if r.pane == "right" and not r.framed and r is not clamped_menu.shut and r is not clamped_menu.shut_more]
max_row_bottom = max(r.geometry().bottom() for r in right_rows)
check("large preset clamped to HEIGHT_MIN (380): right column rows stay above Shut down button (no overlap)",
      max_row_bottom < clamped_menu.shut.geometry().top(),
      (max_row_bottom, clamped_menu.shut.geometry().top()))
clamped_menu.close()
clamped_menu.deleteLater()
_app.processEvents()
w7.ROW_HOME = orig_row_home
w7._layout(orig_h)

# 4. Resident daemon: live switching between compact, normal, large via --set size_preset=...
W = os.environ.get("W", HOME)
log = open(os.path.join(W, "r35-presets.log"), "w")
mp = subprocess.Popen([sys.executable, F, "--daemon"], stdout=log, stderr=subprocess.STDOUT)
try:
    check("menu daemon starts", wait_for(lambda: status()["running"]))
    st = status()
    pid0 = st["pid"]
    d = st["rect"][2] / 407.0
    check("running default normal: 407x490, ROW_LIST=28, ICON_LIST=22",
          st["settings"]["size_preset"] == "normal" and st["height_in_force"] == 490
          and st.get("row_list") == 28 and st.get("icon_list") == 22
          and st["rect"][2:] == [round(407 * d), round(490 * d)],
          (st["settings"], st.get("row_list"), st.get("icon_list"), st["rect"]))

    # Switch to compact
    r = run("--set", "size_preset=compact")
    check("--set size_preset=compact succeeds and restarts in place",
          r.returncode == 0 and wait_for(lambda: status()["running"] and status()["settings"]["size_preset"] == "compact"))
    st = status()
    check("compact preset active: 407x443, row_height=28, icon_size=22, font_px=12, ROW_LIST=24, ICON_LIST=18, same pid",
          st["pid"] == pid0 and st["height_in_force"] == 443 and st["settings"]["width"] == 407
          and st["settings"]["row_height"] == 28 and st["settings"]["icon_size"] == 22
          and st["settings"]["font_px"] == 12 and st.get("row_list") == 24 and st.get("icon_list") == 18
          and st["rect"][2:] == [round(407 * d), round(443 * d)],
          (st["pid"], pid0, st["settings"], st.get("row_list"), st.get("icon_list"), st["rect"]))

    # Switch to large
    r = run("--set", "size_preset=large")
    check("--set size_preset=large succeeds and restarts in place",
          r.returncode == 0 and wait_for(lambda: status()["running"] and status()["settings"]["size_preset"] == "large"))
    st = status()
    check("large preset active: 470x560, row_height=38, icon_size=30, font_px=15, ROW_LIST=34, ICON_LIST=26, same pid",
          st["pid"] == pid0 and st["height_in_force"] == 560 and st["settings"]["width"] == 470
          and st["settings"]["row_height"] == 38 and st["settings"]["icon_size"] == 30
          and st["settings"]["font_px"] == 15 and st.get("row_list") == 34 and st.get("icon_list") == 26
          and st["rect"][2:] == [round(470 * d), round(560 * d)],
          (st["pid"], pid0, st["settings"], st.get("row_list"), st.get("icon_list"), st["rect"]))

    # Explicit height override on top of large keeps size_preset=large and ROW_LIST=34/ICON_LIST=26
    r = run("--set", "height=580")
    check("--set height=580 on top of large applies cleanly",
          r.returncode == 0 and wait_for(lambda: status()["running"] and status()["height_in_force"] == 580))
    st = status()
    check("explicit height=580 keeps size_preset=large, width=470, ROW_LIST=34, ICON_LIST=26",
          st["settings"]["size_preset"] == "large" and st["settings"]["width"] == 470
          and st["settings"]["height"] == 580 and st.get("row_list") == 34 and st.get("icon_list") == 26,
          (st["settings"], st.get("row_list"), st.get("icon_list")))

    # Switching back to normal cleanly resets dimensions back to normal (overriding height=580)
    r = run("--set", "size_preset=normal")
    check("--set size_preset=normal resets back to normal preset",
          r.returncode == 0 and wait_for(lambda: status()["running"] and status()["settings"]["size_preset"] == "normal"))
    st = status()
    check("normal preset restored: 407x490, row_height=32, icon_size=24, font_px=13, ROW_LIST=28, ICON_LIST=22",
          st["pid"] == pid0 and st["height_in_force"] == 490 and st["settings"]["width"] == 407
          and st["settings"]["row_height"] == 32 and st["settings"]["icon_size"] == 24
          and st["settings"]["font_px"] == 13 and st.get("row_list") == 28 and st.get("icon_list") == 22,
          (st["settings"], st.get("row_list"), st.get("icon_list")))

    # Invalid value refused
    r = run("--set", "size_preset=huge")
    check("--set size_preset=huge refused (exit 1)", r.returncode == 1 and status()["settings"]["size_preset"] == "normal")
finally:
    run("--quit")
    try:
        mp.wait(10)
    except subprocess.TimeoutExpired:
        mp.kill()
    log.close()

text = open(os.path.join(W, "r35-presets.log")).read()
check("no tracebacks in r35-presets.log", "Traceback" not in text, text[-800:])
from nfua_common.testing import qt_exit  # noqa: E402
print(f"{ok} passed, {bad} failed")
qt_exit(1 if bad else 0)
