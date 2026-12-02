#!/usr/bin/env python3
"""The taskbar's search box (search.mode "box", M-39) against a stand-in Search flyout socket
(tests/fakesearchbox.py, protocol P1), on a real taskbar on the hidden screen (tests/hidden.sh; never :0,
never the real flyout): a click puts the keyboard in the box and sends BOX with the box's rectangle;
typing sends BOXTEXT, arrows / Return / Esc / Tab BOXKEY; the flyout's CLOSED ends box mode (text cleared,
the window before gets the keyboard back after Esc); a click elsewhere sends BOXCLOSE; a flyout older than
P1 or none at all: the click opens Search as before. Classic and modern (the pill lights up, no tile).
Last line: "N checks, M failed"."""
import json
import os
import subprocess
import sys
import time

if not os.environ.get("NFUA_HIDDEN_DISPLAY") or os.environ.get("DISPLAY") != os.environ["NFUA_HIDDEN_DISPLAY"]:
    print("run through tests/hidden.sh (private screen)")
    sys.exit(2)
HERE = os.path.dirname(os.path.realpath(__file__))
TASKBAR = os.path.join(HERE, "..", "taskbar.py")
W = os.environ["W"]
SOCK = os.path.join(W, "flyout.sock")
LOG = os.path.join(W, "flyout.log")
RAN = os.path.join(W, "search-ran")
os.environ["NFUA_SEARCH_FLYOUT_SOCKET"] = SOCK               # the taskbar started below finds the stand-in
from nfua_common.testing import keys as kb, mouse  # noqa: E402

count = fails = 0
procs = []


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)[:600]), flush=True)
    return ok


def run(*a):
    return subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=30)


def state():
    for _ in range(5):
        try:
            return json.loads(run("--status").stdout)
        except (ValueError, subprocess.TimeoutExpired):
            time.sleep(0.3)
    return {}


def wait(cond, timeout=6.0, step=0.1):
    end = time.time() + timeout
    v = None
    while time.time() < end:
        try:
            v = cond()
        except Exception:
            v = None
        if v:
            return v
        time.sleep(step)
    return v


def got():
    try:
        with open(LOG) as f:
            return [ln.rstrip("\n") for ln in f]
    except OSError:
        return []


def box():
    return (state().get("search") or {}).get("box") or {}


def centre(r):
    return r[0] + r[2] // 2, r[1] + r[3] // 2


def server(mode):
    for p in list(procs):
        if getattr(p, "is_server", False):
            p.terminate()
            p.wait(5)
            procs.remove(p)
    if os.path.exists(LOG):
        os.remove(LOG)
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "fakesearchbox.py"), SOCK, LOG, mode],
                         stdout=subprocess.PIPE, text=True)
    p.is_server = True
    procs.append(p)
    return p.stdout.readline().strip() == "ready"


def active():
    return kb.active_window()


try:
    cmd = os.path.join(W, "fake-search.sh")
    with open(cmd, "w") as f:
        f.write("#!/bin/sh\necho opened >> %s\n" % RAN)
    os.chmod(cmd, 0o755)
    cfg_dir = os.environ["NFUA_TASKBAR_CONFIG_DIR"]
    os.makedirs(cfg_dir, exist_ok=True)
    with open(os.path.join(cfg_dir, "config.json"), "w") as f:
        json.dump({"items": ["start", "tasks", "clock"], "start": {"command": "true"},
                   "search": {"mode": "box", "command": cmd}}, f)
    check("stand-in flyout socket up", server("ok"))
    tb = subprocess.Popen([sys.executable, TASKBAR], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(tb)
    check("taskbar up with the search box", wait(lambda: (state().get("search") or {}).get("mode") == "box", 15),
          state().get("search"))
    other = subprocess.Popen([sys.executable, os.path.join(HERE, "fakewin.py"), "Editor", "an editor"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(other)
    before = wait(lambda: kb.find_window("an editor", 0.5), 6)
    check("another window has the keyboard", bool(before) and wait(lambda: active() == before, 4), (before, active()))

    for style in ("classic", "modern"):
        if style == "modern":
            run("--set", "style", "modern")
            wait(lambda: (state().get("settings") or {}).get("style") == "modern", 6)
            time.sleep(1.0)
        b = box()
        r = b.get("rect")
        if not check("%s: the box is on the bar" % style, bool(r), b):
            continue
        st_geo = state()
        parts_geo = st_geo.get("parts") or {}
        sr_start = parts_geo.get("start")
        sr_search = parts_geo.get("search")
        sr_tv = parts_geo.get("taskview")
        sr_tasks = parts_geo.get("tasks")
        sr_next = sr_tv or sr_tasks
        sr_entry = b.get("entry_rect")
        check("%s: R13 search box flush with Start and next part (no empty hexpand gap)" % style,
              bool(sr_start and sr_search and sr_next)
              and sr_search[0] == sr_start[0] + sr_start[2]
              and sr_next[0] == sr_search[0] + sr_search[2]
              and sr_search[2] == 600,
              (sr_start, sr_search, sr_next))
        check("%s: R13 search entry fills box_width cleanly" % style,
              bool(r and sr_entry)
              and sr_entry[0] > r[0]
              and 0 < (r[0] + r[2]) - (sr_entry[0] + sr_entry[2]) <= 30
              and sr_entry[2] >= r[2] * 0.75,
              (r, sr_entry))
        n0 = len(got())
        mouse.click(*centre(r))
        b = wait(lambda: box().get("typing") and box(), 4) or {}
        check("%s: a click puts the keyboard in the box (typing, entry focused)" % style,
              b.get("typing") and b.get("focus"), b)
        sent = got()[n0:]
        check("%s: BOX with the box's rectangle in root px goes to the flyout" % style,
              bool(sent) and sent[0] == "BOX %d %d %d %d" % tuple(b.get("rect") or r), (sent, b.get("rect")))
        kb.type_text("ab")
        check("%s: typing sends the whole text after every change (BOXTEXT a, BOXTEXT ab)" % style,
              wait(lambda: got()[n0 + 1:n0 + 3] == ["BOXTEXT a", "BOXTEXT ab"], 4) and box().get("text") == "ab",
              (got()[n0:], box().get("text")))
        kb.press("Down")
        kb.press("Left")                                  # the caret moves in the text: not sent
        kb.press("Right")                                 # back at the end: in the text, not sent either
        kb.press("Right")                                 # at the end: the actions pane (BOXKEY Right)
        kb.press("shift+Tab")
        check("%s: Down -> BOXKEY Down, Right at the end of the text -> BOXKEY Right, Shift+Tab -> BOXKEY Shift+Tab; "
              "Left / Right inside the text stay in the box" % style,
              wait(lambda: got()[n0 + 3:] == ["BOXKEY Down", "BOXKEY Right", "BOXKEY Shift+Tab"], 4), got()[n0:])
        if style == "modern":
            se = state().get("search") or {}
            check("modern: the search box is its own pill (no rounded tile behind it), lit while typing",
                  se.get("tiled") is False and "typing" in (se.get("classes") or []), se)
            bar_r = state().get("rect")
            sr_box = b.get("rect")
            check("modern: the search pill has positive top and bottom margins inside the taskbar height",
                  bool(bar_r and sr_box) and sr_box[1] > bar_r[1] and sr_box[1] + sr_box[3] < bar_r[1] + bar_r[3],
                  (bar_r, sr_box))
        kb.press("Escape")
        check("%s: Esc -> BOXKEY Escape; the flyout's CLOSED ends box mode: text cleared, keyboard out of the box" % style,
              wait(lambda: not box().get("typing") and box().get("text") == "" and "BOXKEY Escape" in got()[n0:], 4),
              (box(), got()[n0:]))
        check("%s: ... and the window before has the keyboard again" % style, wait(lambda: active() == before, 4),
              (active(), before))

        # a click elsewhere: BOXCLOSE
        n0 = len(got())
        mouse.click(*centre(box()["rect"]))
        wait(lambda: box().get("typing"), 4)
        kb.type_text("x")
        geo = subprocess.run(["xwininfo", "-id", str(before)], capture_output=True, text=True).stdout
        gx = int(geo.split("Absolute upper-left X:")[1].split()[0]) + 40
        gy = int(geo.split("Absolute upper-left Y:")[1].split()[0]) + 40
        mouse.click(gx, gy)                               # on the other window
        check("%s: a click on another window: BOXCLOSE, box mode over, text cleared" % style,
              wait(lambda: not box().get("typing") and "BOXCLOSE" in got()[n0:] and box().get("text") == "", 5),
              (box(), got()[n0:]))
        # the flyout ends it by itself (a click on a result in the flyout)
        n0 = len(got())
        mouse.click(*centre(box()["rect"]))
        wait(lambda: box().get("typing"), 4)
        with open(LOG + ".cmd", "w") as f:
            f.write("close\n")
        check("%s: CLOSED from the flyout (a result clicked there) ends box mode" % style,
              wait(lambda: not box().get("typing"), 4) and (box().get("ended") or [""])[-1] == "closed", box())

    # box mode lost without a CLOSED reaching the bar: the next BOXTEXT answers "ERR no box open" and typing stops
    mouse.click(*centre(box()["rect"]))
    wait(lambda: box().get("typing"), 4)
    with open(LOG + ".cmd.word", "w") as f:
        f.write("forget\n")
    with open(LOG + ".cmd", "w") as f:
        f.write("x\n")
    wait(lambda: "(forgot the box)" in got(), 3)
    os.remove(LOG + ".cmd.word")
    kb.type_text("q")
    check("\"ERR no box open\" to BOXTEXT: the bar stops typing into nothing (box mode over, keyboard given back)",
          wait(lambda: not box().get("typing"), 4) and (box().get("ended") or [""])[-1] == "no box", box())

    # a flyout without box mode, then none at all: the click opens Search as before
    check("stand-in flyout older than P1", server("old"))
    if os.path.exists(RAN):
        os.remove(RAN)
    mouse.click(*centre(box()["rect"]))
    check("a flyout that does not know BOX: the click opens Search (search.command), no box mode",
          wait(lambda: os.path.exists(RAN), 4) and not box().get("typing"), (box(), os.path.exists(RAN)))
    for p in [p for p in procs if getattr(p, "is_server", False)]:
        p.terminate()
        p.wait(5)
        procs.remove(p)
    if os.path.exists(SOCK):
        os.remove(SOCK)
    os.remove(RAN)
    mouse.click(*centre(box()["rect"]))
    check("no flyout running at all: the click opens Search", wait(lambda: os.path.exists(RAN), 4) and not box().get("typing"),
          box())
finally:
    for p in procs:
        p.terminate()
    for p in procs:
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
print("\n%d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
