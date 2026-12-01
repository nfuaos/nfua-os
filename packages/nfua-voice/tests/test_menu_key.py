"""The Menu key's way in, on the harness's private X display (never :0).

The client starts voiced the way a Menu key press does (nfua-voice's own start_daemon(): Dictation's
venv python, voiced.py, DISPLAY set as in the unit, the model loading on its thread when it is
cached), then presses. A press reads the REAL keyboard layout through XKB on the session thread,
and the daemon must still answer seconds later and after the next press.

Regression of 2026-11-19: every Menu key press died within 0.5 s with SIGSEGV in XkbGetState. The
XKB functions had no ctypes argument types, so the Display pointer went over as a 32-bit int: fine
while the display was opened on the main thread (low heap), cut in half on the session thread
(whose malloc arena sits high). The daemon test runs with no DISPLAY, so it never took this path.
Audio is endless silence from a stand-in command, never the microphone.
"""
from nfua_common.testing import require_harness; require_harness()  # noqa: E702

import importlib.machinery
import importlib.util
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from nfua_common import restart, x11  # noqa: E402
from nfua_common.testing import keys as tkeys  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("voice menu key")
DISPLAY = tkeys.check_display()                  # refuses anything but the harness's private screen
WORK = tempfile.mkdtemp(prefix="nfua-voice-menukey-")
SOCK = os.path.join(WORK, "v.sock")
LOG = os.path.join(WORK, "cache", "nfua", "voice", "voice.log")
REAL_HOME = restart.real_home()
use_model = (os.environ.get("NFUA_VOICE_TEST_MODEL", "1") != "0" and shutil.which("nvidia-smi")
             and os.path.isdir(os.path.join(REAL_HOME, ".cache/huggingface/hub/models--mobiuslabsgmbh--faster-whisper-large-v3-turbo")))

# the environment a Menu key press gives the client (the unit gets DISPLAY and the session's
# variables), with the test socket, homes and a stand-in microphone
for k in [k for k in os.environ if k.startswith("NFUA_VOICE_")]:
    del os.environ[k]                            # no NFUA_VOICE_LAYOUT: the real XKB path
os.environ.update(HOME=WORK, XDG_CACHE_HOME=os.path.join(WORK, "cache"), XDG_CONFIG_HOME=os.path.join(WORK, "config"),
                  NFUA_VOICE_SOCK=SOCK, NFUA_VOICE_NO_OSD="1", NFUA_VOICE_NO_SPEECH_S="2", NFUA_VOICE_IDLE_S="-1",
                  NFUA_VOICE_AUDIO_CMD="while :; do head -c 3200 /dev/zero; sleep 0.1; done",
                  HF_HOME=os.path.join(REAL_HOME, ".cache", "huggingface"), HF_HUB_OFFLINE="1")
if not use_model:
    os.environ["NFUA_VOICE_NO_MODEL"] = "1"

_loader = importlib.machinery.SourceFileLoader("nfua_voice_client", os.path.join(ROOT, "nfua-voice"))
client = importlib.util.module_from_spec(importlib.util.spec_from_loader(_loader.name, _loader))
_loader.exec_module(client)


def send(req, timeout=10):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect(SOCK)
    s.sendall((json.dumps(req) + "\n").encode())
    data = b""
    while not data.endswith(b"\n"):
        part = s.recv(65536)
        if not part:
            break
        data += part
    s.close()
    return json.loads(data.decode())


def alive(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().split(") ", 1)[1][:1] not in ("Z", "X")
    except (OSError, IndexError):
        return False


def log_text():
    try:
        with open(LOG, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


t.ok(tkeys.layouts("us,ua"), "the private screen has the us,ua layouts", DISPLAY)
pid = None
try:
    client.start_daemon()                        # the Menu key's start (detached: a test socket)
    st = send({"cmd": "status"})
    pid = st["pid"]
    t.ok(st["dry_run"], "the daemon is a dry run inside the harness", st)
    t.eq(send({"cmd": "toggle"})["state"], "listening", "the press starts listening")
    time.sleep(1.5)                              # the crash came within 0.5 s of the press
    t.ok(alive(pid), "the daemon is still up 1.5 s after the press (it read the layout through XKB)", pid)
    t.ok("language en" in log_text(), "the press took English from the active layout (us)", log_text()[-400:])
    r = send({"cmd": "wait", "timeout": 30}, timeout=35)
    t.eq((r.get("last") or {}).get("say"), "Didn't hear a command", "silence -> didn't hear, no crash", r)

    tkeys.group(1)                               # the user switches to Ukrainian, presses again
    t.eq(send({"cmd": "toggle"})["state"], "listening", "the second press starts listening")
    time.sleep(1.5)
    t.ok(alive(pid), "the daemon is still up after the second press", pid)
    t.ok("language uk" in log_text(), "the second press took Ukrainian from the layout (ua)", log_text()[-400:])
    send({"cmd": "wait", "timeout": 30}, timeout=35)
    if use_model:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and not send({"cmd": "status"}).get("model_loaded"):
            time.sleep(0.2)
        st = send({"cmd": "status"})
        t.ok(st.get("model_loaded") and alive(pid), "the model loaded on its thread beside the presses", st)
    time.sleep(1.0)
    t.ok(alive(pid) and send({"cmd": "status"})["ok"], "the daemon still answers after both presses", pid)

    # the session thread also switches layouts ("switch layout"): XkbLockGroup off the main thread
    os.environ["NFUA_VOICE_TEST_REAL_X"] = "1"    # window and layout requests are real on the private screen
    import actions
    out = {}

    def say():
        with x11.Display() as d:                 # opened on this thread, as the daemon's session does
            out["opened"] = d.ok
        out["r"] = actions.Executor().do_layout({"do": "layout"}, None)     # the next one: XkbGetState + XkbLockGroup

    th = threading.Thread(target=say)
    th.start()
    th.join(20)
    t.ok(out.get("opened") and "r" in out and out["r"] is None and tkeys.group() == 0,
         "switch layout on another thread works (ua -> us)", (out, tkeys.group()))
finally:
    try:
        send({"cmd": "quit"}, timeout=2)
    except OSError:
        pass
    if pid:
        deadline = time.monotonic() + 10
        while alive(pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        if alive(pid):
            os.kill(pid, 9)                      # our own daemon, by pid
    shutil.rmtree(WORK, ignore_errors=True)
sys.exit(t.finish())
