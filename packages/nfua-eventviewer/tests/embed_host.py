#!/usr/bin/env python3
# nfua-harness: exempt (started only by tests/hidden_embed.sh inside nfua_hidden; writes nothing)
"""A stand-in Computer Management host on the hidden screen: a window with a slot, starts the
viewer with --embed-into SLOT --embed-top TOP, reads its wire and prints PASS / FAIL lines."""
import json
import os
import queue
import subprocess
import sys
import threading
import time

from PyQt6.QtWidgets import QApplication, QWidget

VIEWER = sys.argv[1]
app = QApplication(sys.argv[:1])
top = QWidget()
top.resize(1400, 900)
slot = QWidget(top)
slot.setGeometry(200, 40, 1150, 820)
top.show()
slot.winId()
app.processEvents()
t0 = time.time()
p = subprocess.Popen([sys.executable, VIEWER, "system", "--embed-into", str(int(slot.winId())),
                      "--embed-top", str(int(top.winId()))],
                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
Q = queue.Queue()
threading.Thread(target=lambda: [Q.put(line.rstrip("\n")) for line in p.stdout], daemon=True).start()


def read(until, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        try:
            line = Q.get(timeout=0.02)
        except queue.Empty:
            continue
        if until(line):
            return line
    return None


FAILS = []
CHECKS = []


def check(cond, what):
    CHECKS.append(what)
    if not cond:
        FAILS.append(what)
    print(("PASS " if cond else "FAIL ") + what, flush=True)


hello = read(lambda l: l.startswith("EMBED "))
check(hello is not None, "viewer embedded: EMBED line on the wire (%.1f s)" % (time.time() - t0))
info = json.loads(hello[6:]) if hello else {}
check(info.get("pane") and info.get("tree") and info.get("toolbar"),
      "own Actions pane, tree and toolbar offered to the host (%s)" % {k: info.get(k) for k in ("pane", "tree", "toolbar")})
p.stdin.write("@TREE 16\n"); p.stdin.flush()
tree = read(lambda l: l.startswith("TREE "))
check(tree is not None and "System" in tree, "host gets the console tree (System Logs / System)")
p.stdin.write("@MENUS 16\n"); p.stdin.flush()
menus = read(lambda l: l.startswith("MENUS "))
check(menus is not None and "Action" in menus and "View" in menus, "host gets the hidden menu bar's menus")
p.stdin.write("@PANE 0\n"); p.stdin.flush()
check(read(lambda l: l.startswith("R ")) == "R OK", "@PANE 0 hides the Actions pane")
p.stdin.write("@QUIT\n")
p.stdin.flush()
try:
    rc = p.wait(15)
except subprocess.TimeoutExpired:
    p.kill()
    rc = None
check(rc == 0, "@QUIT ends the embedded viewer with code 0 (rc %s)" % rc)
print("%d passed, %d failed" % (len(CHECKS) - len(FAILS), len(FAILS)), flush=True)
os._exit(1 if FAILS else 0)
