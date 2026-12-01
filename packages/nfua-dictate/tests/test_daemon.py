"""Daemon: requests are served in parallel; a press while the final transcription runs is refused
("busy") at once and never starts a new recording. Recorded speech (tests/fixtures, piper TTS)
through $NFUA_DICTATE_AUDIO_CMD, never the microphone; nothing is pasted; real large-v3 model."""
from nfua_common.testing import require_harness; require_harness()  # noqa: E702

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
from nfua_common import restart  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("dictate daemon")
REAL_HOME = restart.real_home()
WORK = tempfile.mkdtemp(prefix="nfua-dictate-test-")
SOCK = os.path.join(WORK, "d.sock")
CLIP = os.path.join(HERE, "fixtures", "search_youtube.raw")


def send(cmd, timeout=600):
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


import numpy as np  # noqa: E402  (the venv's)

POINTER = os.path.join(WORK, "clip-path")          # the audio command reads the clip this file names
with open(POINTER, "w") as f:
    f.write(CLIP)
speech = np.fromfile(CLIP, dtype=np.int16).astype(np.float32) / 32768.0


def clip(name, audio):
    path = os.path.join(WORK, name + ".raw")
    (np.clip(audio, -1, 1) * 32767).astype(np.int16).tofile(path)
    return path


env = dict(os.environ, HOME=WORK, XDG_CACHE_HOME=os.path.join(WORK, "cache"),
           XDG_CONFIG_HOME=os.path.join(WORK, "config"), XDG_DATA_HOME=os.path.join(WORK, "data"),
           XDG_STATE_HOME=os.path.join(WORK, "state"),
           NFUA_DICTATE_SOCK=SOCK, NFUA_DICTATE_NO_OSD="1", NFUA_DICTATE_NO_GRAB="1",
           NFUA_DICTATE_NO_PASTE="1", NFUA_DICTATE_IDLE_S="0",
           NFUA_DICTATE_AUDIO_CMD='cat "$(cat "%s")"; exec sleep 60' % POINTER,   # exec: the stop ends the sleep too
           HF_HOME=os.path.join(REAL_HOME, ".cache", "huggingface"), HF_HUB_OFFLINE="1")
env.pop("DISPLAY", None)
p = subprocess.Popen([sys.executable, os.path.join(ROOT, "dictated.py")], env=env,   # all.sh runs us in the venv
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    end = time.monotonic() + 30
    while not os.path.exists(SOCK) and time.monotonic() < end:
        time.sleep(0.05)
    t.eq(send("toggle").get("state"), "listening", "first press: recording")
    time.sleep(1.5)                                   # the clip (5 s of audio) is read at once
    stop = {}
    th = threading.Thread(target=lambda: stop.update(send("toggle")))
    th.start()                                        # second press: stop + final transcription
    time.sleep(0.3)
    t0 = time.monotonic()
    r = send("toggle", timeout=5)
    t.eq(r, {"ok": False, "error": "busy"}, "a press during the final transcription is refused")
    t.ok(time.monotonic() - t0 < 1.0, "... at once, not after the transcription", "%.2fs" % (time.monotonic() - t0))
    st = send("status", timeout=5)
    t.ok(st.get("busy") is True, "status answers while transcribing", st)
    th.join(600)
    t.ok("funny cats" in stop.get("text", "").lower(), "the recording was transcribed", stop)
    st = send("status", timeout=5)
    t.ok(st.get("recording") is False and st.get("busy") is False, "afterwards idle: no new recording started", st)
    t.eq(send("toggle").get("state"), "listening", "the next press starts a new recording normally")
    t.eq(send("stop").get("state"), "idle", "stop ends it")
    # step 11: the language follows the keyboard layout at the press (stand-in layout; the clip is English)
    st = send("status", timeout=5)
    t.eq(st.get("language"), "layout", "the language setting is 'layout' by default")
    stop_session = lambda: send("toggle")  # noqa: E731
    os.environ["NFUA_DICTATE_LAYOUT"] = "us,ua:1"
    p.kill()
    p.wait()
    env["NFUA_DICTATE_LAYOUT"] = "us,ua:1"
    p = subprocess.Popen([sys.executable, os.path.join(ROOT, "dictated.py")], env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.monotonic() + 30
    while time.monotonic() < end:
        try:
            send("status", timeout=1)
            break
        except OSError:
            time.sleep(0.05)
    t.eq(send("toggle").get("state"), "listening", "a session with the Ukrainian layout active")
    t.eq(send("status", timeout=5).get("session_language"), "uk", "... is a Ukrainian session")
    time.sleep(1.5)
    stop_session()
    log0 = os.path.join(WORK, "cache", "nfua", "dictate", "dictate.log")
    t.ok("Transcribed (uk," in open(log0).read() and "language=uk" in open(log0).read(),
         "Whisper was asked for Ukrainian", [x for x in open(log0).read().splitlines() if "Transcribed" in x][-1:])
    p.kill()
    p.wait()
    env.pop("NFUA_DICTATE_LAYOUT")
    os.environ.pop("NFUA_DICTATE_LAYOUT")
    p = subprocess.Popen([sys.executable, os.path.join(ROOT, "dictated.py")], env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.monotonic() + 30
    while time.monotonic() < end:
        try:
            send("status", timeout=1)
            break
        except OSError:
            time.sleep(0.05)

    # step 15: the shared speech engine: another app's short recording on the model loaded here
    rt = os.environ.get("XDG_RUNTIME_DIR") or WORK
    piece = os.path.join(rt, "nfua-voice-test.raw")
    shutil.copy(CLIP, piece)
    r = send("transcribe " + json.dumps({"audio": piece}), timeout=30)
    if not send("status", timeout=5).get("model_loaded"):
        t.ok(not r.get("ok") and r.get("error") == "no model loaded", "while the model loads: refused (Voice loads its own)", r)
    end = time.monotonic() + 120
    while not send("status", timeout=5).get("model_loaded") and time.monotonic() < end:
        time.sleep(0.2)
    r = send("transcribe " + json.dumps({"audio": piece, "language": "en", "beam_size": 5, "vad": True}), timeout=120)
    t.ok(r.get("ok") and "funny cats" in r.get("text", "").lower(), "transcribe: another app's recording on this model", r)
    outside = os.path.join(WORK, "outside.raw")
    shutil.copy(CLIP, outside)
    r = send("transcribe " + json.dumps({"audio": outside}), timeout=30)
    t.ok(not r.get("ok") and "runtime folder" in r.get("error", ""), "a file outside the runtime folder is refused", r)
    os.unlink(piece)

    # step 9: never lose dictation
    def session(path, wait=2.0):
        with open(POINTER, "w") as f:
            f.write(path)
        send("toggle")
        time.sleep(wait)
        return send("toggle")

    gap = np.zeros(16000 * 12, dtype=np.float32)
    r = session(clip("pause", np.concatenate([speech, gap, speech])))
    t.ok(r.get("text", "").lower().count("funny cats") == 2, "a 12 s pause in the middle loses nothing", r)
    muted = np.random.default_rng(2).standard_normal(16000 * 10).astype(np.float32) * 0.0002     # about -65 dBFS
    r = session(clip("muted", muted))
    st = send("status", timeout=5)
    t.ok(r.get("text") == "" and st.get("last_empty_long") is True, "10 s from a muted microphone: empty, and remembered", (r, st))
    a = send("again")
    t.ok(not a.get("ok") and a.get("text") == "", "--again on silence: still nothing, no made-up 'Thank you'", a)
    quiet = speech * 0.001                                                                        # about -60 dBFS
    r = session(clip("quiet", np.concatenate([quiet, np.zeros(16000 * 4, dtype=np.float32)])))
    a = send("again")
    t.ok(a.get("ok") and "search youtube for funny cats" in a.get("text", "").lower(),
         "very quiet speech: --again (louder, no speech filter) gets the whole sentence", (r, a))
    pl = send("paste-last")
    t.ok(pl.get("ok") and pl.get("chars", 0) > 10, "--paste-last has the text to paste again", pl)
    with open(POINTER, "w") as f:
        f.write(CLIP)

    log = os.path.join(WORK, "cache", "nfua", "dictate", "dictate.log")
    t.ok(os.path.isfile(log) and "Recording started" in open(log).read(), "the log is in ~/.cache/nfua/dictate")
    t.ok("funny" not in open(log).read().lower() and "chars," in open(log).read(),
         "the real transcription is logged by length only, never its text")
    t.ok("Empty result for 10.0s of audio" in open(log).read() and "dBFS" in open(log).read(),
         "an empty long piece is logged with its loudness (to tell a muted microphone)")
finally:
    try:
        send("quit", timeout=30)
    except OSError:
        pass
    try:
        p.wait(30)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
# step 13: live text while recording (the pill's words; read here from the status)
def daemon(extra):
    proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "dictated.py")], env=dict(env, **extra),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.monotonic() + 120
    while time.monotonic() < end:
        try:
            if send("status", timeout=1).get("model_loaded"):
                break
        except OSError:
            pass
        time.sleep(0.2)
    return proc


def quit_daemon(proc):
    try:
        send("quit", timeout=30)
    except OSError:
        pass
    try:
        proc.wait(30)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


with open(POINTER, "w") as f:
    f.write(CLIP)
p = daemon({})
try:
    send("toggle")
    time.sleep(4.5)
    st = send("status", timeout=5)
    t.ok("funny cats" in (st.get("partial") or "").lower(), "live text: what is said shows while recording", st.get("partial"))
    r = send("toggle")
    t.ok("funny cats" in r.get("text", "").lower(), "... and the real transcription still comes at the end", r)
finally:
    quit_daemon(p)
p = daemon({"NFUA_DICTATE_LIVE_TEXT": "0"})
try:
    send("toggle")
    time.sleep(4.5)
    t.eq(send("status", timeout=5).get("partial"), "", "live_text off: nothing is looked at early")
    send("toggle")
finally:
    quit_daemon(p)

# step 7: a PC without a usable GPU: the model on the CPU (CUDA failure forced; the cached turbo model)
env2 = dict(env, NFUA_DICTATE_TEST_FAIL_CUDA="1", NFUA_DICTATE_CPU_MODEL="large-v3-turbo", NFUA_DICTATE_DEVICE="auto")
with open(POINTER, "w") as f:
    f.write(CLIP)
p = subprocess.Popen([sys.executable, os.path.join(ROOT, "dictated.py")], env=env2,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    end = time.monotonic() + 30
    while not os.path.exists(SOCK) and time.monotonic() < end:
        time.sleep(0.05)
    send("toggle")
    time.sleep(1.5)
    r = send("toggle")
    st = send("status", timeout=5)
    t.ok("funny cats" in r.get("text", "").lower() and st.get("device") == "cpu",
         "no GPU: dictation runs on the CPU", (r, st.get("device")))
finally:
    try:
        send("quit", timeout=30)
    except OSError:
        pass
    try:
        p.wait(30)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
shutil.rmtree(WORK, ignore_errors=True)
sys.exit(t.finish())
