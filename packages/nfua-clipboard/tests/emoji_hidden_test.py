#!/usr/bin/env python3
"""Hidden-screen driver for the emoji picker: opens it through the launcher, picks with real keys,
checks what the paste target received and that the clipboard and history are untouched."""
import json
import os
import subprocess
import sys
import time

OUT, HERE = sys.argv[1], sys.argv[2]
assert os.environ.get("DISPLAY", ":0") not in (":0", ""), "never on the real desktop"
sys.path.insert(0, HERE)
from PyQt6.QtCore import QMimeData
from PyQt6.QtWidgets import QApplication

import run
from nfua_common import testing
from nfua_common.testing import keys

app = QApplication(sys.argv[:1])
TARGET_LOG = os.path.join(OUT, "target.json")
XDO = "/usr/bin/xdotool"
CLIENT = os.environ["EMOJI_CLIENT"]
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""), flush=True)


def pump(sec, until=None):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.004)
    return until() if until is not None else True


def ask(cmd):
    import socket
    try:
        c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        c.settimeout(0.3)
        c.connect(run.server_path())
        c.sendall(cmd.encode() + b"\n")
        c.setblocking(False)
        data, end = b"", time.time() + 5
        while not data.endswith(b"\n") and time.time() < end:
            try:
                ch = c.recv(65536)
                if not ch:
                    break
                data += ch
            except BlockingIOError:
                app.processEvents()
                time.sleep(0.002)
        c.close()
        return data.decode()
    except OSError:
        return None


def stats():
    try:
        return json.loads(ask("STATS"))
    except (TypeError, ValueError):
        return None


def tlog():
    try:
        return json.load(open(TARGET_LOG))
    except (OSError, ValueError):
        return []


def launcher(*a):
    subprocess.run([CLIENT, *a], check=False, timeout=20)


def open_picker():
    launcher("--emoji")
    return pump(8, lambda: (lambda s: s and s["emoji_visible"] and s["emoji_grabbed"])(stats()))


tgt = subprocess.Popen([sys.executable, os.path.join(HERE, "tests", "target.py"), TARGET_LOG])
pump(3, lambda: subprocess.run([XDO, "search", "--name", "Paste target"], capture_output=True).returncode == 0)
ids = subprocess.run([XDO, "search", "--name", "Paste target"], capture_output=True, text=True).stdout.split()
subprocess.run([XDO, "windowactivate", "--sync", ids[0]], check=False)
pump(0.5)

# the user's clipboard before: something with html too
md = QMimeData(); md.setText("KEEP ME"); md.setHtml("<b>KEEP ME</b>")
app.clipboard().setMimeData(md)
pump(0.3)

daemon_proc = subprocess.Popen([CLIENT, "--emoji"])     # no daemon yet: the launcher becomes it
ok = pump(15, lambda: (lambda s: s and s["emoji_visible"] and s["emoji_grabbed"])(stats()))   # cold start: the launcher starts the daemon
check("launcher --emoji with no daemon starts it and opens the picker", ok)
s = stats()
g = s["emoji_geometry"]
check("the picker is on screen and not over the clipboard flyout", g[0] >= 0 and g[1] >= 0 and not s["visible"] or s["emoji_visible"], g)
pump(1.5, lambda: len(s) and stats()["items"] >= 1)    # the daemon records KEEP ME
n_items = stats()["items"]
keys.press("Return")                    # first emoji: grinning face
check("Enter inserts the emoji into the focused app", pump(6, lambda: len(tlog()) >= 1)
      and tlog()[-1].get("editor_tail", "").endswith("😀"), tlog()[-1:] )
check("the picker closed", not stats()["emoji_visible"])
pump(1.2)
cb = app.clipboard().mimeData()
check("the clipboard is back (text and html)", cb.text() == "KEEP ME" and "KEEP ME" in cb.html(), cb.formats()[:5])
check("the history gained nothing from the insert", stats()["items"] == n_items and
      not any("😀" in p[2] for p in stats()["previews"]), stats()["previews"])
check("inserts counted", stats()["inserts"] == 1)

# search + a flag
subprocess.run([XDO, "windowactivate", "--sync", ids[0]], check=False)
pump(0.3)
check("opens again (toggle form closes it)", open_picker())
launcher("--emoji", "--toggle")
check("--emoji --toggle closes it", pump(3, lambda: not stats()["emoji_visible"]))
open_picker()
keys.type_text("ukraine")
pump(0.3)
keys.press("Return")
check("search 'ukraine' + Enter inserts the flag", pump(6, lambda: len(tlog()) >= 2) and tlog()[-1]["editor_tail"].endswith("🇺🇦"),
      tlog()[-1:])
pump(1.2)
check("clipboard back again", app.clipboard().text() == "KEEP ME")

# tabs: kaomoji, a symbol by mouse-free keys
open_picker()
keys.press("Tab")
keys.press("Down")
keys.press("Return")
import symbolsdata
check("Kaomoji tab inserts the second face", pump(6, lambda: len(tlog()) >= 3)
      and tlog()[-1]["editor_tail"].endswith(symbolsdata.KAOMOJI[1][0]), tlog()[-1:])
pump(1.2)

# empty clipboard stays empty
app.clipboard().clear()
pump(0.8)
subprocess.run([XDO, "windowactivate", "--sync", ids[0]], check=False)
open_picker()
keys.press("Return")
pump(2.0)
cb = app.clipboard().mimeData()
check("an empty clipboard is left empty", cb is None or not cb.formats() or cb.text() == "", cb.formats()[:3] if cb else None)

# a click outside closes it (G14: the picker's own mouse handler swallowed it)
for button in ("1", "3"):
    open_picker()
    g = stats()["emoji_geometry"]
    x, y = (g[0] - 40, g[1] + 20) if g[0] >= 80 else (g[0] + g[2] + 40, g[1] + 20)
    subprocess.run([XDO, "mousemove", str(x), str(y), "click", button], check=False)
    check("a click outside (button %s) closes the picker" % button, pump(3, lambda: not stats()["emoji_visible"]),
          (g, x, y))
    pump(0.3)

# Esc and the clipboard flyout exclude each other
open_picker()
keys.press("Escape")
check("Esc closes the picker", pump(3, lambda: not stats()["emoji_visible"]))
launcher()
pump(2, lambda: stats()["visible"])
launcher("--emoji")
pump(2, lambda: stats()["emoji_visible"])
s = stats()
check("opening the picker closes the clipboard flyout", s["emoji_visible"] and not s["visible"], (s["visible"], s["emoji_visible"]))
keys.press("Escape")
tgt.terminate()
print(f"{sum(results)}/{len(results)} passed")
testing.qt_exit(0 if all(results) else 1)
