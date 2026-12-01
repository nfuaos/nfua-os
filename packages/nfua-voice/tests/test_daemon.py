"""The daemon end to end with recorded speech: socket, VAD endpointing, Whisper, plan (dry run).

Audio comes from tests/fixtures/*.raw (16 kHz s16le, made with piper TTS) through
$NFUA_VOICE_AUDIO_CMD, never from the microphone. The real model (large-v3-turbo on CUDA) is
used when it is cached and a GPU is there; NFUA_VOICE_TEST_MODEL=0 skips those checks.
"""
from nfua_common.testing import require_harness; require_harness()  # noqa: E702

import importlib.machinery
import importlib.util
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
FIX = os.path.join(HERE, "fixtures")
sys.path.insert(0, ROOT)

from nfua_common import restart  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("voice daemon")
REAL_HOME = restart.real_home()
# the client's own lookup of Dictation's venv ($NFUA_VOICE_PYTHON, else Dictation's folder by nfua_common.apps)
_loader = importlib.machinery.SourceFileLoader("nfua_voice_client", os.path.join(ROOT, "nfua-voice"))
_client = importlib.util.module_from_spec(importlib.util.spec_from_loader(_loader.name, _loader))
_loader.exec_module(_client)
PY = _client.PYTHON
t.ok(os.path.exists(PY), "the client finds Dictation's venv python", PY)
WORK = tempfile.mkdtemp(prefix="nfua-voice-daemon-")
SOCK = os.path.join(WORK, "v.sock")
LOG = os.path.join(WORK, "cache", "nfua", "voice", "voice.log")
use_model = (os.environ.get("NFUA_VOICE_TEST_MODEL", "1") != "0" and shutil.which("nvidia-smi")
             and os.path.isdir(os.path.join(REAL_HOME, ".cache/huggingface/hub/models--mobiuslabsgmbh--faster-whisper-large-v3-turbo")))


def send(req, timeout=120):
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


def daemon_env(audio_cmd, model=True):
    env = dict(os.environ)
    env.update(HOME=WORK, XDG_CACHE_HOME=os.path.join(WORK, "cache"), XDG_CONFIG_HOME=os.path.join(WORK, "config"),
               NFUA_VOICE_SOCK=SOCK, NFUA_VOICE_NO_OSD="1", NFUA_VOICE_AUDIO_CMD=audio_cmd, NFUA_VOICE_IDLE_S="-1",
               HF_HOME=os.path.join(REAL_HOME, ".cache", "huggingface"), HF_HUB_OFFLINE="1")
    if not model:
        env["NFUA_VOICE_NO_MODEL"] = "1"
    env.pop("DISPLAY", None)
    return env


def start(audio_cmd, model=True):
    p = subprocess.Popen([PY, os.path.join(ROOT, "voiced.py")], env=daemon_env(audio_cmd, model),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            if send({"cmd": "status"}, timeout=1)["ok"]:
                return p
        except OSError:
            time.sleep(0.05)
    p.kill()
    raise RuntimeError("daemon did not start")


def stop(p):
    try:
        send({"cmd": "quit"}, timeout=2)
    except OSError:
        pass
    try:
        p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()


AUDIO = "cat \"$NFUA_VOICE_TEST_CLIP\""

# 1. silence: no speech -> nothing transcribed, "Didn't hear"
os.environ["NFUA_VOICE_TEST_CLIP"] = os.path.join(FIX, "silence.raw")
p = start(AUDIO, model=False)
try:
    st = send({"cmd": "status"})
    t.ok(st["dry_run"], "the daemon is a dry run inside the harness", st)
    t.eq(send({"cmd": "toggle"})["state"], "listening", "toggle starts listening")
    r = send({"cmd": "wait", "timeout": 30})
    t.eq(r["last"].get("say"), "Didn't hear a command", "silence -> didn't hear", r)
    # a slow endless silent source: the second toggle ends listening at once
    stop(p)
    p = start("while :; do head -c 3200 /dev/zero; sleep 0.1; done", model=False)
    send({"cmd": "toggle"})
    time.sleep(1.0)
    t0 = time.monotonic()
    t.eq(send({"cmd": "toggle"})["state"], "stopping", "second toggle while listening -> stopping")
    send({"cmd": "wait", "timeout": 30})
    t.ok(time.monotonic() - t0 < 1.5, "the second press ends listening at once (not after the 5 s no-speech limit)",
         "%.2fs" % (time.monotonic() - t0))
    # speech endpointing without the model: VAD must end the clip by silence, before EOF
    stop(p)
    os.environ["NFUA_VOICE_TEST_CLIP"] = os.path.join(FIX, "open_dota.raw")
    p = start(AUDIO + "; sleep 20", model=False)
    t0 = time.monotonic()
    send({"cmd": "toggle"})
    send({"cmd": "wait", "timeout": 30})
    log = open(LOG).read()
    t.eq(os.stat(os.path.dirname(LOG)).st_mode & 0o777, 0o700, "voice log parent dir is 0o700")
    t.eq(os.stat(LOG).st_mode & 0o777, 0o600, "voice.log is 0o600")
    t.ok("(silence), speech=True" in log, "speech is found and listening ends 0.8 s after it (not at the end of the source)",
         log.splitlines()[-3:])
    t.ok(time.monotonic() - t0 < 6, "endpointing ended the session early", "%.2fs" % (time.monotonic() - t0))
finally:
    stop(p)

# 1a. step 2: "did you mean" - a misheard command is offered; the second press runs it; it expires
FIXDIR = os.path.join(WORK, "share")
os.makedirs(os.path.join(FIXDIR, "applications"))
with open(os.path.join(FIXDIR, "applications", "google-chrome.desktop"), "w") as f:
    f.write("[Desktop Entry]\nType=Application\nName=Google Chrome\nExec=/usr/bin/google-chrome-stable %U\n"
            "StartupWMClass=google-chrome\n")
os.environ["NFUA_VOICE_TEST_CLIP"] = os.path.join(FIX, "open_dota.raw")      # speech, so the session goes on
env = daemon_env(AUDIO, model=False)
env.update(NFUA_VOICE_FAKE_TEXT="Next trek.", NFUA_VOICE_DATA_DIRS=FIXDIR, NFUA_VOICE_STEAM_LIBS="",
           NFUA_VOICE_IDLE_S="0", NFUA_VOICE_CONFIRM_S="3")
p = subprocess.Popen([PY, os.path.join(ROOT, "voiced.py")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    end = time.monotonic() + 30
    while not os.path.exists(SOCK) and time.monotonic() < end:
        time.sleep(0.05)
    send({"cmd": "toggle"})
    r = send({"cmd": "wait", "timeout": 30})["last"]
    t.ok(not r["ok"] and r.get("suggest") == "next track" and r["did"] == [],
         "misheard 'next trek': offered, nothing done", r)
    t.eq(send({"cmd": "status"}).get("offer"), "next track", "the offer waits for the second press")
    time.sleep(1.0)
    t.ok(p.poll() is None, "IDLE_S=0: the daemon stays while the offer waits")
    t.eq(send({"cmd": "toggle"}).get("state"), "confirming", "second press: the offer runs, no listening")
    r = send({"cmd": "wait", "timeout": 30})["last"]
    t.ok(r["ok"] and r["say"] == "Next track", "the offered command ran (dry run)", r)
    try:
        p.wait(timeout=15)
    except subprocess.TimeoutExpired:
        pass
    t.ok(p.poll() is not None, "then the daemon ends as usual")
finally:
    if p.poll() is None:
        p.kill()
        p.wait()
env["NFUA_VOICE_IDLE_S"] = "-1"
p = subprocess.Popen([PY, os.path.join(ROOT, "voiced.py")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    end = time.monotonic() + 30
    while not os.path.exists(SOCK) and time.monotonic() < end:
        time.sleep(0.05)
    send({"cmd": "toggle"})
    send({"cmd": "wait", "timeout": 30})
    time.sleep(3.5)                                   # the offer (3 s here) expires
    t.eq(send({"cmd": "status"}).get("offer"), None, "an offer expires")
    t.eq(send({"cmd": "toggle"}).get("state"), "listening", "after it expired a press listens again")
    send({"cmd": "wait", "timeout": 30})
finally:
    stop(p)

# 1c. step 4b: the Clock's microphone button: nfua-voice --listen-once --for clock (one listen, then exit)
env = daemon_env(AUDIO, model=False)
env.update(NFUA_VOICE_FAKE_TEXT="5 minutes", NFUA_VOICE_DATA_DIRS=FIXDIR, NFUA_VOICE_STEAM_LIBS="")
p = subprocess.Popen([PY, os.path.join(ROOT, "voiced.py")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    end = time.monotonic() + 30
    while not os.path.exists(SOCK) and time.monotonic() < end:
        time.sleep(0.05)
    client = ["/usr/bin/python3", os.path.join(ROOT, "nfua-voice"), "--listen-once"]
    cenv = dict(os.environ, NFUA_VOICE_SOCK=SOCK)
    r = subprocess.run(client + ["--for", "clock"], env=cenv, capture_output=True, text=True, timeout=90)
    last = json.loads(r.stdout or "{}")
    t.ok(r.returncode == 0 and last.get("ok") and last.get("say") == "Timer for 5 minutes",
         "--listen-once --for clock: '5 minutes' starts a 5 minute timer, then the client exits", (r.returncode, last, r.stderr))
    t.ok(any("5m" in (d.get("argv") or []) or d.get("argv", [""])[0] == "systemd-run" for d in last.get("did", [])),
         "... through nfua-clock --timer 5m (or this app's own timer without the Clock)", last.get("did"))
    r = subprocess.run(client, env=cenv, capture_output=True, text=True, timeout=90)
    t.ok(r.returncode == 1 and not json.loads(r.stdout or "{}").get("ok"),
         "without --for clock a bare '5 minutes' is not a command", r.stdout)
    r = subprocess.run(client + ["--for", "kitchen"], env=cenv, capture_output=True, text=True, timeout=30)
    t.eq(r.returncode, 2, "--for something else: usage error")
    r = subprocess.run(client + ["--for", "name"], env=cenv, capture_output=True, text=True, timeout=90)
    last = json.loads(r.stdout or "{}")
    t.ok(r.returncode == 0 and last.get("text") == "5 minutes" and last.get("did") == [],
         "--for name (the name editor): only the words, nothing runs", last)
finally:
    stop(p)

# 1d. step 5: the language of a session follows the keyboard layout at the press (stand-in layout)
env = daemon_env(AUDIO, model=False)
env.update(NFUA_VOICE_FAKE_TEXT="Відкрий Хром.", NFUA_VOICE_DATA_DIRS=FIXDIR, NFUA_VOICE_STEAM_LIBS="",
           NFUA_VOICE_LAYOUT="us,ua:1")
p = subprocess.Popen([PY, os.path.join(ROOT, "voiced.py")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    end = time.monotonic() + 30
    while not os.path.exists(SOCK) and time.monotonic() < end:
        time.sleep(0.05)
    t.eq(send({"cmd": "status"}).get("language"), "layout", "the language setting is 'layout' by default")
    send({"cmd": "toggle"})
    r = send({"cmd": "wait", "timeout": 30})["last"]
    t.ok(r["ok"] and r.get("lang") == "uk" and r["say"] == "Opening Google Chrome",
         "Ukrainian layout active: a Ukrainian session, 'Відкрий Хром.' opens Chrome", r)
finally:
    stop(p)

# 1e. step 15: Dictation's loaded model is used (stand-in engine socket): no second model is loaded
import threading  # noqa: E402
ENGINE = os.path.join(WORK, "engine.sock")
seen = {}


def engine_server(reply_ok=True):
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(ENGINE)
    srv.listen(4)
    srv.settimeout(0.2)

    def loop():
        while not seen.get("stop"):
            try:
                c, _ = srv.accept()
            except socket.timeout:
                continue
            data = b""
            while not data.endswith(b"\n"):
                part = c.recv(65536)
                if not part:
                    break
                data += part
            line = data.decode().strip()
            if line == "status":
                ans = {"ok": True, "model_loaded": True, "busy": False}
            elif line.startswith("transcribe "):
                req = json.loads(line[len("transcribe "):])
                seen["req"] = req
                seen["file_was_there"] = os.path.isfile(req["audio"])
                ans = {"ok": True, "text": "Open Chrome."} if seen.get("ok", True) else {"ok": False, "error": "no"}
            else:
                ans = {"ok": False}
            c.sendall((json.dumps(ans) + "\n").encode())
            c.close()
        srv.close()
        os.unlink(ENGINE)
    th = threading.Thread(target=loop, daemon=True)
    th.start()
    return th


th = engine_server()
env = daemon_env(AUDIO, model=False)
env.update(NFUA_VOICE_DATA_DIRS=FIXDIR, NFUA_VOICE_STEAM_LIBS="", NFUA_VOICE_ENGINE_SOCK=ENGINE,
           NFUA_VOICE_FAKE_TEXT="should not be used")
env.pop("NFUA_VOICE_NO_MODEL", None)
env["NFUA_VOICE_MODEL"] = "base"                      # not cached: loading our own would fail (offline)
p = subprocess.Popen([PY, os.path.join(ROOT, "voiced.py")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    end = time.monotonic() + 30
    while not os.path.exists(SOCK) and time.monotonic() < end:
        time.sleep(0.05)
    st = send({"cmd": "status"})
    t.ok(st.get("engine") == "dictate" and not st.get("model_loaded"), "Dictation's model is loaded: ours is not", st)
    send({"cmd": "toggle"})
    r = send({"cmd": "wait", "timeout": 30})["last"]
    t.ok(r.get("ok") and r.get("say") == "Opening Google Chrome", "the command was transcribed by Dictation's model", r)
    req = seen.get("req") or {}
    t.ok(seen.get("file_was_there") and not os.path.exists(req.get("audio", "/")) and req.get("initial_prompt")
         and os.path.dirname(req.get("audio", "")) == os.environ.get("XDG_RUNTIME_DIR", "").rstrip("/"),
         "the audio went through a private file in the runtime folder, deleted afterwards; with our prompt", req)
finally:
    stop(p)
    seen["stop"] = True
    th.join(5)

# 1b. default unloading: a fresh daemon waits for its first press, then ends right after the command
os.environ["NFUA_VOICE_TEST_CLIP"] = os.path.join(FIX, "silence.raw")
env = daemon_env(AUDIO, model=False)
env["NFUA_VOICE_IDLE_S"] = "0"
p = subprocess.Popen([PY, os.path.join(ROOT, "voiced.py")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    end = time.monotonic() + 30
    while not os.path.exists(SOCK) and time.monotonic() < end:
        time.sleep(0.05)
    time.sleep(1.5)
    t.ok(p.poll() is None, "IDLE_S=0: a fresh daemon does not quit before its first press")
    send({"cmd": "toggle"})
    t0 = time.monotonic()
    try:
        p.wait(timeout=15)
    except subprocess.TimeoutExpired:
        pass
    t.ok(p.poll() is not None, "IDLE_S=0: the daemon ends after the command (GPU memory freed)",
         "%.1fs" % (time.monotonic() - t0))
    t.ok(not os.path.exists(SOCK), "its socket is gone, so the next press starts a fresh one")
finally:
    if p.poll() is None:
        p.kill()
        p.wait()

# 2. real Whisper on recorded commands
if use_model:
    clips = {
        "open_dota": ("launch", "Dota 2"),
        "close_chrome": ("close", "google-chrome"),
        "open_paint": ("launch", "paint"),         # "paint": the id the catalog's alias finds (below)
        "search_youtube": ("url", "https://www.youtube.com/results?search_query=funny+cats"),
        "volume_up": ("volume", "up"),
        "switch_steam": ("focus", "steam"),
        "louder": ("volume", "up"),
        "more_silent": ("volume", "down"),
        "set_sound_60": ("volume", "set"),
    }
    clipfile = os.path.join(WORK, "clip")
    # a made-up desktop (any PC): the apps the clips name, as menu entries
    REALDIR = os.path.join(WORK, "share-clips")
    os.makedirs(os.path.join(REALDIR, "applications"))
    for did, name, exe, cls in (("Dota 2", "Dota 2", "steam steam://rungameid/570", "dota2"),
                                ("google-chrome", "Google Chrome", "/usr/bin/google-chrome-stable %U", "google-chrome"),
                                ("nfua-paint", "Paint", "/home/x/.local/bin/nfua-paint %f", "nfua-paint"),
                                ("steam", "Steam", "/usr/games/steam %U", "steam")):
        with open(os.path.join(REALDIR, "applications", did + ".desktop"), "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=%s\nExec=%s\nStartupWMClass=%s\n" % (name, exe, cls))
    os.environ["NFUA_VOICE_DATA_DIRS"] = REALDIR
    os.environ["NFUA_VOICE_STEAM_LIBS"] = ""
    import catalog
    import parse
    clips["open_paint"] = ("launch", "nfua-paint")
    log_from = os.path.getsize(LOG) if os.path.exists(LOG) else 0      # only this section's lines below
    p = start('cat "$(cat %s)"' % clipfile)          # one daemon for all clips: warm speed
    try:
        for name, (do, what) in clips.items():
            with open(clipfile, "w") as f:
                f.write(os.path.join(FIX, name + ".raw"))
            t0 = time.monotonic()
            send({"cmd": "toggle"})
            r = send({"cmd": "wait", "timeout": 120})["last"]
            got = [(a.get("kind"), a) for a in r.get("did", [])]
            heard = r.get("text", "")
            # no display in this test: "close" finds no window and says so; the plan is what counts
            ok = bool(heard) and (r.get("dry_run") or "isn't open" in r.get("say", ""))
            plan_ok = False
            if ok:
                pl = parse.plan(heard, catalog.Catalog.load())
                plan_ok = [(a["do"], a.get("app") or a.get("url") or a.get("op")) for a in pl["actions"]] == [(do, what)]
            t.ok(ok and plan_ok, "%-15s heard %-34r -> %s" % (name, heard, r.get("say")),
                 "%.1fs %s" % (time.monotonic() - t0, got))
    finally:
        stop(p)
    log = open(LOG).read()[log_from:]
    print("\n".join(line for line in log.splitlines() if "heard" in line or "loaded" in line))
    warm = [int(x) for x in __import__("re").findall(r"heard '.+?' in (\d+) ms", log)][1:]
    t.ok(warm and max(warm) < 600, "warm transcription under 0.6 s", warm)

    # step 7: a PC without a usable GPU: the model on the CPU (CUDA failure forced; the cached model)
    with open(clipfile, "w") as f:
        f.write(os.path.join(FIX, "open_paint.raw"))
    env = daemon_env('cat "$(cat %s)"' % clipfile)
    env.update(NFUA_VOICE_TEST_FAIL_CUDA="1", NFUA_VOICE_CPU_MODEL="large-v3-turbo", NFUA_VOICE_DEVICE="auto")
    p = subprocess.Popen([PY, os.path.join(ROOT, "voiced.py")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.monotonic() + 30
        while not os.path.exists(SOCK) and time.monotonic() < end:
            time.sleep(0.05)
        send({"cmd": "toggle"})
        r = send({"cmd": "wait", "timeout": 120})["last"]
        st = send({"cmd": "status"})
        t.ok(r.get("ok") and r.get("say") == "Opening Paint" and st.get("device") == "cpu",
             "no GPU: the model runs on the CPU and the command still works", (r.get("say"), st.get("device"), r.get("text")))
    finally:
        stop(p)
else:
    print("SKIP real-model checks (no cached large-v3-turbo / GPU, or NFUA_VOICE_TEST_MODEL=0)")

shutil.rmtree(WORK, ignore_errors=True)
sys.exit(t.finish())
