"""The Scroll Lock press on the harness's private X display (never :0).

dictated.py starts as the client starts it (Dictation's venv python, DISPLAY set as in the unit),
the model loading on its thread; a press starts recording on the connection thread, which reads the
REAL keyboard layout through XKB. The daemon must still answer after the press, after the stop and
after the next press with the other layout. Super+Enter (the flush key a laptop has) is pressed
for real (XTest) while recording.

Regression of 2026-11-19 (found through Voice Commands' Menu key): the XKB call had no ctypes
argument types, so the Display pointer went over as a 32-bit int and XkbGetState crashed with
SIGSEGV whenever the display was opened off the main thread. test_daemon runs with no DISPLAY,
so it never took this path. Audio is endless silence from a stand-in command, never the
microphone; nothing is pasted.
"""
from nfua_common.testing import require_harness; require_harness()  # noqa: E702

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
from nfua_common import restart  # noqa: E402
from nfua_common.testing import keys as tkeys  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("dictate press")
DISPLAY = tkeys.check_display()                  # refuses anything but the harness's private screen
REAL_HOME = restart.real_home()
WORK = tempfile.mkdtemp(prefix="nfua-dictate-press-")
SOCK = os.path.join(WORK, "d.sock")


def send(cmd, timeout=10):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect(SOCK)
    s.sendall((cmd + "\n").encode())
    data = b""
    while not data.endswith(b"\n"):
        part = s.recv(65536)
        if not part:
            break
        data += part
    s.close()
    return json.loads(data.decode())


def alive(p):
    return p.poll() is None


def log_text():
    try:
        with open(os.path.join(WORK, "cache", "nfua", "dictate", "dictate.log"), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


t.ok(tkeys.layouts("us,ua"), "the private screen has the us,ua layouts", DISPLAY)
env = {k: v for k, v in os.environ.items() if not k.startswith("NFUA_DICTATE_")}   # no NFUA_DICTATE_LAYOUT: real XKB
env.update(HOME=WORK, XDG_CACHE_HOME=os.path.join(WORK, "cache"), XDG_CONFIG_HOME=os.path.join(WORK, "config"),
           NFUA_DICTATE_SOCK=SOCK, NFUA_DICTATE_NO_OSD="1", NFUA_DICTATE_NO_PASTE="1", NFUA_DICTATE_IDLE_S="0",
           NFUA_DICTATE_AUDIO_CMD="while :; do head -c 3200 /dev/zero; sleep 0.1; done",
           HF_HOME=os.path.join(REAL_HOME, ".cache", "huggingface"), HF_HUB_OFFLINE="1")
p = subprocess.Popen([sys.executable, os.path.join(ROOT, "dictated.py")], env=env,     # all.sh runs us in the venv
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
try:
    end = time.monotonic() + 30
    while not os.path.exists(SOCK) and time.monotonic() < end and alive(p):
        time.sleep(0.05)
    t.eq(send("toggle").get("state"), "listening", "the Scroll Lock press starts recording")
    time.sleep(1.5)                              # the voice daemon died within 0.5 s of the press
    t.ok(alive(p), "the daemon is still up 1.5 s after the press (it read the layout through XKB)", p.returncode)
    st = send("status")
    t.eq(st.get("session_language"), "en", "the press took English from the active layout (us)", st)
    tkeys.press("super+Return")                  # the flush key a laptop has (no number pad)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and "Queued flush" not in log_text():
        time.sleep(0.1)
    t.ok("Queued flush" in log_text(), "Super+Enter while recording sends what was said so far (flush)", log_text()[-300:])
    r = send("toggle", timeout=180)              # stop: the final transcription of silence, nothing pasted
    t.ok(r.get("ok") and alive(p), "the second press stops and transcribes, no crash", r)

    tkeys.group(1)                               # the user switches to Ukrainian, presses again
    t.eq(send("toggle").get("state"), "listening", "the next press starts recording")
    time.sleep(1.5)
    t.ok(alive(p), "the daemon is still up after the next press", p.returncode)
    t.eq(send("status").get("session_language"), "uk", "that press took Ukrainian from the layout (ua)")
    send("toggle", timeout=180)
    t.ok(alive(p) and send("status").get("ok"), "the daemon still answers after both sessions", p.returncode)
finally:
    try:
        send("quit", timeout=30)
    except (OSError, ValueError):
        pass
    try:
        p.wait(timeout=15)
    except subprocess.TimeoutExpired:
        p.kill()                                 # our own child, by its Popen handle
        p.wait()
    tkeys.group(0)
    shutil.rmtree(WORK, ignore_errors=True)
sys.exit(t.finish())
