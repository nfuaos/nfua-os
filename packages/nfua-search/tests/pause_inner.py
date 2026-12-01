#!/usr/bin/env python3
"""Runs inside tests/hidden.sh: background indexing pauses while a full-screen window is in front
and while the CPU is busy; live name updates keep working meanwhile.

    tests/hidden.sh <sandbox> python3 tests/pause_inner.py
"""
import json
import os
import subprocess
import sys
import time

TESTS = os.path.dirname(os.path.realpath(__file__))
W = os.path.dirname(TESTS)
sys.path.insert(0, TESTS)
sys.path.insert(0, W)
from harness import Check

check = Check()
SB = os.environ["SEARCH_TEST_SANDBOX"]
HOME = os.environ["HOME"]
PY = sys.executable
assert os.environ.get("DISPLAY") not in (None, ":0", ":0.0")
CFG = os.path.join(SB, "cfg", "config.json")


def config(**pause):
    with open(CFG + ".tmp", "w") as f:
        json.dump({"locations": ["~"], "pause": pause, "nightly": ""}, f)
    os.replace(CFG + ".tmp", CFG)


def wait(fn, timeout=15):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.2)
    return False


def main():
    import client
    config(fullscreen=True, cpu_percent=0, resume_after_s=1)
    wm = subprocess.Popen(["xfwm4", "--compositor=off"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.5)
    sd = subprocess.Popen([PY, os.path.join(W, "searchd.py")])
    assert wait(lambda: client.call("ping"), 15)
    status = lambda: (client.call("status") or {}).get("indexer") or {}
    names = lambda q: [i["name"] for g in [client.call("search", q=q, flat=True) or {}] for i in g.get("items") or []]
    content = lambda q: [i["name"] for i in (client.call("search", q=q, flat=True) or {}).get("items") or []
                         if i.get("match") == "content"]
    check(wait(lambda: status().get("state") == "idle", 120), "index built, nothing in front: not paused")
    check(not status().get("paused"), "no pause reason while the desktop is idle", status().get("paused"))

    check.section("full-screen window")
    code = ("import sys\nfrom PyQt6.QtWidgets import QApplication, QWidget\napp = QApplication([])\nw = QWidget()\n"
            "w.setWindowTitle('game')\nw.showFullScreen()\nw.activateWindow()\napp.exec()\n")
    env = dict(os.environ)
    env.pop("QT_SCALE_FACTOR", None)
    game = subprocess.Popen([PY, "-c", code], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # an idle service does not look at the screen (no wake-ups); the first change it has to handle
    # makes it look, before any file content is read.  First the game window must be in front:
    sys.path.insert(0, W)
    import sysmon
    fs = sysmon.Fullscreen()
    check(wait(fs.active, 20), "the test's full-screen window is in front")
    # a starting program may write into the watched home (seen: the check came 3 s late), which
    # keeps the service busy and checking every 3 s: give it one full round to see the window
    time.sleep(3.5)
    with open(os.path.join(HOME, "Documents", "made while gaming okapi.txt"), "w") as f:
        f.write("gamingwordokapi")
    check(wait(lambda: "full-screen" in (status().get("paused") or ""), 20), "a full-screen window in front pauses indexing",
          status().get("paused"))
    check(wait(lambda: "made while gaming okapi.txt" in names("okapi"), 10), "paused: a new file's name is still found")
    time.sleep(2.5)
    check(not content("gamingwordokapi"), "paused: file contents are not read")
    check(status().get("state") == "paused", "the state says paused", status().get("state"))
    client.call("rescan")
    time.sleep(2.0)
    jobs = status().get("jobs") or []
    check(jobs and jobs[0]["done"] == 0, "paused: a re-check waits in the queue", jobs)
    # searchd restarted while the game is still in front: the light catch-up runs anyway, so new
    # files keep being noticed live for the whole gaming session
    client.call("quit")
    sd.wait(15)
    with open(os.path.join(HOME, "Documents", "made while searchd was down ibis.txt"), "w") as f:
        f.write("x")
    sd = subprocess.Popen([PY, os.path.join(W, "searchd.py")])
    assert wait(lambda: client.call("ping"), 15)
    check(wait(lambda: "full-screen" in (status().get("paused") or ""), 20), "restarted during the game: paused again")
    check(wait(lambda: "made while searchd was down ibis.txt" in names("ibis"), 15),
          "... the catch-up after a start still runs (what changed while it was down is found)")
    with open(os.path.join(HOME, "Documents", "second gaming file quail.txt"), "w") as f:
        f.write("x")
    check(wait(lambda: "second gaming file quail.txt" in names("quail"), 10), "... and live updates work again")
    check(status().get("watches", 0) > 10, "... because the folders are watched", status().get("watches"))
    game.terminate()
    game.wait(10)
    check(wait(lambda: not status().get("paused"), 20), "window gone: the pause ends")
    check(wait(lambda: content("gamingwordokapi"), 20), "... the contents are read")
    check(wait(lambda: status().get("state") == "idle", 60), "... and the queued re-check runs")

    check.section("busy CPU")
    burn = subprocess.Popen([PY, "-c", "while True: pass"])
    config(fullscreen=False, cpu_percent=1, resume_after_s=1)
    # the CPU is measured only while there is work (an idle service never wakes up for it), so
    # give it some: a re-check, and a new file whose contents are to be read
    time.sleep(1.0)
    with open(os.path.join(HOME, "Documents", "while the cpu is busy marten.txt"), "w") as f:
        f.write("busywordmarten")
    client.call("rescan")
    check(wait(lambda: "CPU is busy" in (status().get("paused") or ""), 25), "a busy CPU pauses indexing",
          status().get("paused"))
    burn.terminate()
    burn.wait(5)
    config(fullscreen=False, cpu_percent=0, resume_after_s=1)
    check(wait(lambda: not status().get("paused"), 25), "threshold off: indexing continues")
    check(wait(lambda: content("busywordmarten"), 20), "... and the waiting contents are read")

    check.section("manual pause")
    client.call("pause", on=True)
    check(wait(lambda: status().get("paused") == "paused by you"), "Pause from the settings / flyout menu")
    client.call("pause", on=False)
    check(wait(lambda: not status().get("paused")), "Resume")
    client.call("quit")
    sd.wait(15)
    wm.terminate()
    return check.done()


if __name__ == "__main__":
    sys.exit(main())
