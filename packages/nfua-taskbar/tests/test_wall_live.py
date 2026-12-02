#!/usr/bin/env python3
"""Live hidden-screen tests for Taskbar Wall (R25) via tests/hidden.sh (never :0).

Covers:
  - Game (STEAM_GAME / steam_app_*) withdraws window while PID alive -> pinned on Taskbar Wall
    with amber dot, dimmed state, exact tooltip "Window hidden — process still running", amber
    pixels verified in screenshot -> disappears automatically when PID exits
  - Non-tray GUI app withdraws window while PID alive -> stays pinned; re-mapping promotes
    seamlessly back to live normal button with zero duplicate buttons
  - Tray-owning app (live SNI icon) and resident --background NFUA shell daemon -> skipped
  - Right-click context menu:
      * Bring to front restores/maps the hidden window back into _NET_CLIENT_LIST
      * Force close sends SIGTERM to verified disposable test child and cleans up button
      * Force close escalates SIGTERM -> SIGKILL for a SIGTERM-ignoring game process
      * Automation gate refuses Force close on a process lacking the safe test target marker

Last line: "N checks, M failed"."""
import json
import os
import signal
import subprocess
import sys
import time

if not os.environ.get("NFUA_HIDDEN_DISPLAY") or os.environ.get("DISPLAY") != os.environ["NFUA_HIDDEN_DISPLAY"]:
    print("run through tests/hidden.sh (private screen)")
    sys.exit(2)

from PIL import Image  # noqa: E402
from nfua_common.testing import keys as kb, mouse  # noqa: E402

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
TASKBAR = os.path.join(ROOT, "taskbar.py")
FAKEWALL = os.path.join(HERE, "fakewall.py")
SHOT = os.path.join(HERE, "shot.py")
W = os.environ["W"]

count = fails = 0
procs = []


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)[:600]), flush=True)
    return bool(ok)


def run_tb(*a, env=None):
    return subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, env=env, timeout=20)


def state(env=None):
    for _ in range(5):
        try:
            out = run_tb("--status", env=env).stdout
            if out.strip():
                return json.loads(out)
        except (ValueError, subprocess.TimeoutExpired):
            time.sleep(0.15)
    return {}


def wait(cond, timeout=8.0, step=0.10):
    end = time.monotonic() + timeout
    v = None
    while time.monotonic() < end:
        try:
            v = cond()
        except Exception:
            v = None
        if v:
            return v
        time.sleep(step)
    return v


def stop_proc(p):
    if p is None:
        return
    if p.poll() is None:
        try:
            p.terminate()
            p.wait(timeout=2)
        except subprocess.TimeoutExpired:
            p.kill()
            try:
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
    if p in procs:
        procs.remove(p)


def spawn_fixture(args, extra_env=None, safe_target=True):
    env = dict(os.environ)
    env.pop("NFUA_TASKBAR_WALL_TEST_TARGET", None)
    if safe_target:
        env["NFUA_TASKBAR_WALL_TEST_TARGET"] = "1"
    if extra_env:
        env.update(extra_env)
    p = subprocess.Popen([sys.executable, FAKEWALL, *args], env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    procs.append(p)
    line = p.stdout.readline().strip()
    assert line.startswith("ready"), "fakewall did not start: %r" % line
    return p


def buttons_for(st, needle):
    low = needle.lower()
    out = []
    for b in (st.get("tasks") or {}).get("buttons") or []:
        key = (b.get("key") or "").lower()
        name = (b.get("name") or "").lower()
        if low in key or low in name:
            out.append(b)
    return out


def open_jump_and_activate(btn, item_label, env):
    r = btn["rect"]
    mouse.click(r[0] + r[2] // 2, r[1] + r[3] // 2, button=3)
    menu = wait(lambda: (state(env).get("tasks") or {}).get("jump_menu"), 4.0)
    if not menu or item_label not in menu:
        kb.press("Escape")
        return menu, False
    # Navigate with Down arrow to the exact menu entry and press Return
    idx = menu.index(item_label)
    # Count non-separator items up to idx
    steps = sum(1 for m in menu[:idx + 1] if m != "-")
    for _ in range(steps):
        kb.press("Down")
        time.sleep(0.05)
    kb.press("Return")
    wait(lambda: not (state(env).get("tasks") or {}).get("jump_menu"), 3.0)
    return menu, True


def has_amber_pixel(rect, name):
    path = os.path.join(W, "%s.png" % name)
    subprocess.run([sys.executable, SHOT, path], check=True, timeout=15)
    im = Image.open(path).convert("RGB")
    x0, y0, w, h = [int(v) for v in rect]
    crop = im.crop((max(0, x0), max(0, y0), min(im.width, x0 + w), min(im.height, y0 + h)))
    pxs = list(crop.get_flattened_data() if hasattr(crop, "get_flattened_data") else crop.getdata())
    # Amber (#f59e0b dark or #b45309 light): red > 140, green 60..200, blue < 60, red > green > blue
    amber = [p for p in pxs if p[0] > 140 and 55 <= p[1] <= 200 and p[2] < 65 and p[0] > p[1] > p[2]]
    return len(amber) > 0, (len(amber), pxs[:8])


env = dict(
    os.environ,
    NFUA_SHELL_SCALE="2.0",
    GDK_SCALE="2",
    NFUA_SHELL_THEME="dark",
    NFUA_TASKBAR_WALL_GRACE_MS="250",
    NFUA_TASKBAR_WALL_POLL_MS="150",
    NFUA_TASKBAR_WALL_KILL_MS="350",
)

cfg_dir = os.environ["NFUA_TASKBAR_CONFIG_DIR"]
os.makedirs(cfg_dir, exist_ok=True)
with open(os.path.join(cfg_dir, "config.json"), "w", encoding="utf-8") as f:
    json.dump({"style": "classic", "size": "normal", "tasks": {"pinned": []}, "start": {"command": "true"}}, f)

tb = None
try:
    tb = subprocess.Popen([sys.executable, TASKBAR], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(tb)
    st0 = wait(lambda: state(env).get("rect") and state(env), 12.0)
    check("taskbar started on hidden screen with Taskbar Wall enabled",
          bool(st0) and (st0.get("wall") or {}).get("enabled") is True and (st0.get("wall") or {}).get("items") == [],
          st0 and st0.get("wall"))

    # ================================================================ 1. Game vanishes -> pinned -> exits
    p_game = spawn_fixture(["--wmclass", "steam_app_1091500", "--title", "Cyber Game"],
                           extra_env={"STEAM_GAME": "1091500"})
    btn_live = wait(lambda: buttons_for(state(env), "steam_app_1091500"), 6.0)
    check("1. game window appears as normal taskbar button",
          bool(btn_live) and not btn_live[0]["withdrawn"] and btn_live[0]["wall_dot"] is None, btn_live)

    p_game.send_signal(signal.SIGUSR1)
    btn_wall = wait(lambda: [b for b in buttons_for(state(env), "steam_app_1091500") if b.get("withdrawn")], 5.0)
    st_wall = state(env)
    check("1. vanished game stays pinned on Taskbar Wall with withdrawn class, amber dot & exact tooltip",
          bool(btn_wall)
          and "withdrawn" in btn_wall[0]["classes"]
          and btn_wall[0]["wall_dot"] is not None
          and btn_wall[0]["wall_dot"][2] > 0 and btn_wall[0]["wall_dot"][3] > 0
          and btn_wall[0]["tooltip"] == "Window hidden — process still running"
          and btn_wall[0]["wall"]["is_game"] is True
          and btn_wall[0]["wall"]["steam_app_id"] == "1091500"
          and btn_wall[0]["wall"]["pid"] == p_game.pid
          and any(i["pid"] == p_game.pid for i in (st_wall.get("wall") or {}).get("items") or []),
          (btn_wall, st_wall.get("wall")))

    if btn_wall and btn_wall[0].get("wall_dot"):
        ok_px, px_info = has_amber_pixel(btn_wall[0]["wall_dot"], "wall-dot-dark")
        check("1. screenshot confirms visible amber pixels inside wall_dot indicator", ok_px, px_info)

    stop_proc(p_game)
    gone = wait(lambda: not buttons_for(state(env), "steam_app_1091500")
                and not (state(env).get("wall") or {}).get("items"), 5.0)
    check("1. game button disappears automatically once game PID exits", bool(gone), state(env).get("wall"))

    # ================================================================ 2. Non-tray GUI app -> pinned -> re-maps cleanly
    p_app = spawn_fixture(["--wmclass", "PlainWallApp", "--title", "Plain Editor"])
    wait(lambda: buttons_for(state(env), "PlainWallApp"), 6.0)
    p_app.send_signal(signal.SIGUSR1)
    btn_app_wall = wait(lambda: [b for b in buttons_for(state(env), "PlainWallApp") if b.get("withdrawn")], 5.0)
    check("2. non-tray GUI app stays pinned on Taskbar Wall when withdrawn",
          bool(btn_app_wall) and btn_app_wall[0]["tooltip"] == "Window hidden — process still running", btn_app_wall)

    p_app.send_signal(signal.SIGUSR2)
    promoted = wait(lambda: (
        (lambda bs: len(bs) == 1 and not bs[0]["withdrawn"] and bs[0]["wall_dot"] is None and len(bs[0]["windows"]) == 1)
        (buttons_for(state(env), "PlainWallApp"))
    ), 5.0)
    check("2. re-mapping promotes withdrawn button back to live normal button with zero duplicates",
          bool(promoted) and not (state(env).get("wall") or {}).get("items"),
          (buttons_for(state(env), "PlainWallApp"), state(env).get("wall")))
    stop_proc(p_app)
    wait(lambda: not buttons_for(state(env), "PlainWallApp"), 4.0)

    # ================================================================ 3. Tray-owning app & resident shell daemon skipped
    p_tray = spawn_fixture(["--wmclass", "TraySkipApp", "--title", "Tray Skip App", "--with-sni", "trayskipapp"])
    tray_ready = wait(lambda: buttons_for(state(env), "TraySkipApp")
                      and "trayskipapp" in (((state(env).get("tray") or {}).get("shown") or [])
                                            + ((state(env).get("tray") or {}).get("hidden") or [])), 6.0)
    check("3. tray-owning app opened with both taskbar button and live SNI icon", bool(tray_ready), state(env).get("tray"))
    p_tray.send_signal(signal.SIGUSR1)
    time.sleep(0.75)  # 3x grace_ms
    st_tray = state(env)
    check("3. tray-owning app is skipped by Taskbar Wall (zero clutter)",
          not buttons_for(st_tray, "TraySkipApp") and not (st_tray.get("wall") or {}).get("items"),
          (buttons_for(st_tray, "TraySkipApp"), st_tray.get("wall")))
    stop_proc(p_tray)

    p_res = spawn_fixture(["--wmclass", "nfua-explorer", "--title", "File Explorer", "--background"])
    wait(lambda: buttons_for(state(env), "nfua-explorer"), 6.0)
    p_res.send_signal(signal.SIGUSR1)
    time.sleep(0.75)
    st_res = state(env)
    check("3. resident --background NFUA shell daemon is skipped by Taskbar Wall",
          not buttons_for(st_res, "nfua-explorer") and not (st_res.get("wall") or {}).get("items"),
          (buttons_for(st_res, "nfua-explorer"), st_res.get("wall")))
    stop_proc(p_res)

    # ================================================================ 4. Right-click: Bring to front & Force close
    p_act = spawn_fixture(["--wmclass", "ActionWallApp", "--title", "Action App", "--x11-withdraw"], safe_target=True)
    wait(lambda: buttons_for(state(env), "ActionWallApp"), 6.0)
    p_act.send_signal(signal.SIGUSR1)
    btn_act = wait(lambda: [b for b in buttons_for(state(env), "ActionWallApp") if b.get("withdrawn")], 5.0)
    check("4. ActionWallApp pinned on Taskbar Wall", bool(btn_act), btn_act)

    menu, clicked = open_jump_and_activate(btn_act[0], "Bring to front", env)
    check("4. right-click menu lists Bring to front and Force close",
          bool(menu) and "Bring to front" in menu and "Force close" in menu and clicked, menu)
    restored = wait(lambda: (
        (lambda bs: len(bs) == 1 and not bs[0]["withdrawn"] and len(bs[0]["windows"]) == 1)
        (buttons_for(state(env), "ActionWallApp"))
    ), 5.0)
    check("4. Bring to front maps/restores withdrawn window and promotes button cleanly",
          bool(restored), (buttons_for(state(env), "ActionWallApp"), (state(env).get("wall") or {}).get("last_action")))

    # Hide again -> Force close via SIGTERM
    p_act.send_signal(signal.SIGUSR1)
    btn_act2 = wait(lambda: [b for b in buttons_for(state(env), "ActionWallApp") if b.get("withdrawn")], 5.0)
    _m2, clicked_fc = open_jump_and_activate(btn_act2[0], "Force close", env)
    dead_term = wait(lambda: p_act.poll() is not None, 4.0)
    cleaned_term = wait(lambda: not buttons_for(state(env), "ActionWallApp"), 4.0)
    la_term = (state(env).get("wall") or {}).get("last_action") or {}
    check("4. Force close terminates disposable child cleanly via SIGTERM and removes wall button",
          clicked_fc and dead_term and cleaned_term and la_term.get("ok") is True
          and "SIGTERM" in (la_term.get("signals") or []),
          (clicked_fc, dead_term, cleaned_term, la_term))
    stop_proc(p_act)

    # SIGTERM -> SIGKILL escalation for SIGTERM-ignoring game
    p_ign = spawn_fixture(["--wmclass", "steam_app_999999", "--title", "Stuck Game", "--ignore-term"],
                          extra_env={"STEAM_GAME": "999999"}, safe_target=True)
    wait(lambda: buttons_for(state(env), "steam_app_999999"), 6.0)
    p_ign.send_signal(signal.SIGUSR1)
    btn_ign = wait(lambda: [b for b in buttons_for(state(env), "steam_app_999999") if b.get("withdrawn")], 5.0)
    _m3, clicked_ign = open_jump_and_activate(btn_ign[0], "Force close", env)
    dead_kill = wait(lambda: p_ign.poll() is not None, 5.0)
    cleaned_kill = wait(lambda: not buttons_for(state(env), "steam_app_999999"), 4.0)
    la_kill = (state(env).get("wall") or {}).get("last_action") or {}
    check("4. Force close escalates SIGTERM -> SIGKILL when game ignores SIGTERM",
          clicked_ign and dead_kill and cleaned_kill
          and la_kill.get("signals") == ["SIGTERM", "SIGKILL"],
          (clicked_ign, dead_kill, cleaned_kill, la_kill))
    stop_proc(p_ign)

    # Automation gate refusal when process lacks the safe test target marker
    p_ref = spawn_fixture(["--wmclass", "RefusedWallApp", "--title", "Untagged App"], safe_target=False)
    wait(lambda: buttons_for(state(env), "RefusedWallApp"), 6.0)
    p_ref.send_signal(signal.SIGUSR1)
    btn_ref = wait(lambda: [b for b in buttons_for(state(env), "RefusedWallApp") if b.get("withdrawn")], 5.0)
    _m4, clicked_ref = open_jump_and_activate(btn_ref[0], "Force close", env)
    time.sleep(0.35)
    la_ref = (state(env).get("wall") or {}).get("last_action") or {}
    check("4. automation gate refuses Force close on non-test-target process (stays alive)",
          clicked_ref and p_ref.poll() is None and la_ref.get("refused") is True,
          (clicked_ref, p_ref.poll(), la_ref))

    # ================================================================ 5. Disabling tasks.wall clears adopted entries on reload
    r_off = run_tb("--set", "tasks.wall", "false", env=env)
    cleared = wait(lambda: (state(env).get("wall") or {}).get("enabled") is False
                   and not (state(env).get("wall") or {}).get("items")
                   and not buttons_for(state(env), "RefusedWallApp"), 5.0)
    check("5. disabling tasks.wall clears active wall entries on reload (adopt respects tasks.wall=False)",
          r_off.returncode == 0 and bool(cleared),
          (r_off.returncode, state(env).get("wall"), buttons_for(state(env), "RefusedWallApp")))
    stop_proc(p_ref)

finally:
    if tb is not None:
        try:
            run_tb("--quit", env=env)
            wait(lambda: tb.poll() is not None, 5.0)
        except Exception:
            pass
    for p in list(procs):
        stop_proc(p)

print("%d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
