#!/usr/bin/env python3
"""Voice Commands daemon: Menu key -> listen -> Whisper -> command.

One press of the Menu key (`nfua-voice --toggle`) starts listening at once (parec, 16 kHz mono).
Silero VAD (shipped with faster-whisper) watches the audio: listening ends by itself 0.8 s after
you stop speaking (or after 12 s, or 5 s with no speech at all); a second press ends it at once.
The audio then goes through faster-whisper (large-v3-turbo on CUDA, English, primed with the app
names), the text through parse.plan(), and the plan through actions.Executor. A small pill at the
top of the screen shows Listening / Working / the result.

Runs in Dictation's venv (faster-whisper + CUDA libs): the client starts it with that venv's
python (`nfua-voice` finds it in Dictation's folder, wire.whisper_python). Started on demand as
the user unit `nfua-voice`; by default the process ends right after each command, which gives the
~2.3 GB of VRAM back at once ($NFUA_VOICE_IDLE_S: seconds to stay after a command, default 0;
-1 = stay resident). Nothing is lost: a cold start has the model ready ~1.4 s after the key,
while listening alone takes ~1.9 s (speech + 0.8 s of silence), so the next command is as fast.
Socket: $XDG_RUNTIME_DIR/nfua-voice.sock, one JSON request per line.
Log: ~/.cache/nfua/voice/voice.log (every heard sentence and what was done).
"""

import ctypes
import glob
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time

import numpy as np

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)
import wire  # noqa: E402  (first: finds the library)
import actions  # noqa: E402
import catalog  # noqa: E402
import settings  # noqa: E402
import uk  # noqa: E402

SAMPLE_RATE = 16000
CHUNK = 1600 * 2                       # 100 ms of s16le
# faster_whisper is imported by two threads at once (model loader, VAD of the first session):
# without one lock Python's per-module import locks deadlock ("deadlock detected by _ModuleLock").
IMPORT_LOCK = threading.Lock()
HALLUCINATIONS = {"", "you", "thank you", "thanks for watching", "thank you for watching", "bye", "okay",
                  "thanks", "so", "the end", "subtitles by the amara org community"}


def _env_f(name, default):
    """A number setting: settings.py's key table (file + $NFUA_VOICE_<NAME>) when it has the key."""
    if name.lower() in settings.KEYS:
        return float(settings.value(name.lower()))
    try:
        return float(wire.env(name, default))
    except ValueError:
        return float(default)


LOG_PATH = wire.log_path()
END_SILENCE = _env_f("END_SILENCE_S", 0.8)
MAX_LISTEN = _env_f("MAX_S", 12)
NO_SPEECH = _env_f("NO_SPEECH_S", 5)
IDLE_S = _env_f("IDLE_S", 0)
FIRST_PRESS_S = 30          # a fresh daemon that never got a command waits this long for one
CONFIRM_S = _env_f("CONFIRM_S", 8)      # a "did you mean" offer waits this long for the second press
# Command words Whisper is pointed at (faster-whisper hotwords), besides the prompt's examples.
HOTWORDS = ("Open Close Quit Switch Minimize Maximize Volume Louder Quieter Lower Mute Unmute Brightness "
            "Screenshot Desktop Pause Next Previous Game Mode")


def log(msg):
    try:
        parent = os.path.dirname(LOG_PATH)
        if parent:
            os.makedirs(parent, mode=0o700, exist_ok=True)
            os.chmod(parent, 0o700)
        fd = os.open(LOG_PATH, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


def sock_path():
    return wire.sock_path()


def _preload_cuda_libs():
    pat = os.path.join(sys.prefix, "lib", "python*", "site-packages", "nvidia", "*", "lib", "*.so*")
    for lib in sorted(glob.glob(pat)):
        try:
            ctypes.CDLL(lib, mode=ctypes.RTLD_GLOBAL)
        except OSError:
            pass


def engine_socks():
    """Dictation's socket (the shared speech engine): $NFUA_VOICE_ENGINE_SOCK (tests), else
    $XDG_RUNTIME_DIR/<Dictation's name>.sock, new name first (nfua_common.apps)."""
    given = wire.env("ENGINE_SOCK")
    if given:
        return [given]
    from nfua_common import apps
    return [os.path.join(wire.runtime_dir(), n + ".sock") for n in apps.names(wire.DICTATE, "command")]


def _engine_ask(line, timeout):
    for path in engine_socks():
        if not os.path.exists(path):
            continue
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        try:
            s.connect(path)
            s.sendall((line + "\n").encode())
            data = b""
            while not data.endswith(b"\n"):
                part = s.recv(65536)
                if not part:
                    break
                data += part
            return json.loads(data.decode() or "{}")
        except (OSError, ValueError):
            continue
        finally:
            s.close()
    return None


def engine_ready():
    """True when Dictation runs with its model loaded (then Voice uses it, no second model)."""
    st = _engine_ask("status", 1.0)
    return bool(st and st.get("ok") and st.get("model_loaded") and not st.get("busy"))


def engine_transcribe(audio, options):
    """Text from Dictation's loaded model, None when it cannot (Voice then loads its own). The audio
    goes through a private file in the runtime folder, deleted at once."""
    import tempfile
    fd, path = tempfile.mkstemp(prefix="nfua-voice-", suffix=".raw", dir=wire.runtime_dir())
    try:
        with os.fdopen(fd, "wb") as f:
            f.write((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
        r = _engine_ask("transcribe " + json.dumps(dict(options, audio=path)), 60.0)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    return r.get("text", "") if r and r.get("ok") else None


class Osd:
    """The status pill (osd.py in the system python3, which has PyQt6), fed over stdin."""

    def __init__(self):
        self.proc = None
        self.lock = threading.Lock()

    def send(self, line):
        if wire.env("NO_OSD") == "1" or not os.environ.get("DISPLAY"):
            return
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                try:
                    self.proc = subprocess.Popen(["/usr/bin/python3", os.path.join(BASE_DIR, "osd.py")],
                                                 stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                                 stderr=subprocess.DEVNULL, text=True, bufsize=1)
                except OSError as exc:
                    log("osd failed: %s" % exc)
                    return
            try:
                self.proc.stdin.write(line.replace("\n", " ") + "\n")
                self.proc.stdin.flush()
            except (OSError, ValueError):
                self.proc = None

    def close(self):
        """Let the pill finish showing the result (it ends itself when its timer runs out)."""
        with self.lock:
            if self.proc is not None and self.proc.poll() is None:
                try:
                    self.proc.stdin.close()
                except OSError:
                    pass
            self.proc = None


class VoiceDaemon:
    def __init__(self):
        self.model_name = settings.value("model")
        self.device = settings.value("device")             # auto (GPU, else CPU) / cuda / cpu
        self.compute = wire.env("COMPUTE", "float16")
        self.beam = max(1, int(_env_f("BEAM_SIZE", 5)))
        self.lang_setting = wire.env("LANG") or settings.value("language")  # layout (default) / auto / a code
        self.language = None                # the language of the session running (None = detect)
        self.allowed = None                 # the languages detection may choose from (the layouts set up)
        self.model = None
        self.model_error = None
        self.model_ready = threading.Event()
        self.osd = Osd()
        self.lock = threading.Lock()
        self.state = "idle"                 # idle / listening / working
        self.stop_now = threading.Event()
        self.running = True
        self.last_active = time.monotonic()
        self.last = {}
        self.sessions = 0
        self.started = time.monotonic()
        self.pending = None                 # {"text", "until"}: a "did you mean" offer
        self.context = None                 # "clock": this session was started by the Clock's mic button
        self.engine = "own"                 # "dictate": Dictation's model is loaded, use it (no second model)
        self._loading = False
        if settings.value("engine") == "auto" and engine_ready():
            self.engine = "dictate"
            log("using Dictation's loaded model (no second model)")
        elif wire.env("NO_MODEL") != "1":
            self._start_loading()
        else:
            self.model_ready.set()

    def _start_loading(self):
        if not self._loading:
            self._loading = True
            threading.Thread(target=self._load_model, daemon=True).start()

    # ------------------------------------------------------------------------- model --

    def _load_model(self):
        """The model on the GPU when it works, else on the CPU (int8, the cpu_model setting first,
        then the main model): device "auto" (default), "cuda" or "cpu"."""
        try:
            with IMPORT_LOCK:
                from faster_whisper import WhisperModel
            tries = []
            if self.device in ("auto", "cuda"):
                tries.append(("cuda", self.compute, self.model_name))
            if self.device in ("auto", "cpu"):
                cpu_model = settings.value("cpu_model")
                tries += [("cpu", "int8", cpu_model)] + ([("cpu", "int8", self.model_name)] if cpu_model != self.model_name else [])
            last = None
            for dev, compute, name in tries:
                t0 = time.monotonic()
                try:
                    if dev == "cuda":
                        if wire.env("TEST_FAIL_CUDA") == "1":
                            raise RuntimeError("no CUDA (test)")
                        with IMPORT_LOCK:
                            _preload_cuda_libs()
                    model = WhisperModel(name, device=dev, compute_type=compute)
                    # one pass over a second of faint noise while the user is still speaking: the first
                    # real command then runs at full speed (kernels and buffers are ready)
                    noise = (np.random.default_rng(1).standard_normal(SAMPLE_RATE) * 0.001).astype(np.float32)
                    list(model.transcribe(noise, language="en", beam_size=self.beam, vad_filter=False,
                                          without_timestamps=True)[0])
                except Exception as exc:                    # noqa: BLE001 - the next device is tried
                    last = exc
                    log("model %s on %s did not load: %s" % (name, dev, exc))
                    continue
                self.model, self.device, self.compute, self.model_name = model, dev, compute, name
                log("model %s (%s/%s) loaded in %.2fs" % (name, dev, compute, time.monotonic() - t0))
                return
            self.model_error = last or RuntimeError("no device to load the model on")
            log("model load error: %s" % self.model_error)
        finally:
            self.model_ready.set()

    def transcribe(self, audio, cat):
        prompt, lang = self._prompt(cat, audio)
        if self.engine == "dictate":
            text = engine_transcribe(audio, {"language": lang, "initial_prompt": prompt, "beam_size": self.beam,
                                             "hotwords": HOTWORDS if lang in (None, "en") else None, "vad": True})
            if text is not None:
                return text
            log("Dictation's model did not answer: loading our own")
            self.engine = "own"
            if wire.env("NO_MODEL") != "1":
                self._start_loading()
            else:
                self.model_ready.set()
        self.model_ready.wait()
        if self.model_error is not None:
            raise RuntimeError("Whisper model failed to load: %s" % self.model_error)
        if self.model is None:
            return wire.env("FAKE_TEXT", "")
        if lang is None and self.allowed and len(self.allowed) > 1:      # detect, but only among the layouts set up
            _lang, _p, probs = self.model.detect_language(audio)
            lang = max(self.allowed, key=lambda code: dict(probs).get(code, 0.0))
            self.language = lang
            prompt, lang = self._prompt(cat, audio, lang)
        segments, _info = self.model.transcribe(
            audio, language=lang, beam_size=self.beam, vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500, "speech_pad_ms": 200},
            condition_on_previous_text=False, initial_prompt=prompt, without_timestamps=True, temperature=0.0,
            hotwords=HOTWORDS if lang in (None, "en") else None)
        return " ".join(s.text.strip() for s in segments if s.text.strip()).strip()

    def _prompt(self, cat, audio, lang=None):
        """(Whisper's prompt, the language) for this session: the layout's language, or the only
        allowed one; None = detect (the own model detects among the allowed ones)."""
        if lang is None:
            lang = self.language
            if lang is None and self.allowed and len(self.allowed) == 1:
                lang = self.allowed[0]
        self.language = lang
        words = cat.vocabulary()
        if lang == "uk":
            return ("Голосові команди: Відкрий Chrome. Закрий Paint. Гучніше. Тихіше. Гучність 60. Перейди до Steam. "
                    "Постав таймер на 5 хвилин. Програми: " + ", ".join(words) + "."), lang
        return ("Voice commands for a desktop PC: Open Chrome. Close Paint. Open Dota 2. Search YouTube for "
                "music. Volume up. Louder. More silent. Set sound to 60. Switch to Steam. Apps: " +
                ", ".join(words) + "."), lang

    # ------------------------------------------------------------------------- audio --

    def _vad(self):
        with IMPORT_LOCK:
            from faster_whisper.vad import VadOptions, get_speech_timestamps
        opts = VadOptions(threshold=0.5, min_speech_duration_ms=150, min_silence_duration_ms=300, speech_pad_ms=30)
        return lambda audio: get_speech_timestamps(audio, opts)

    def _audio_cmd(self):
        cmd = wire.env("AUDIO_CMD")
        if cmd:
            return ["/bin/sh", "-c", cmd]
        return ["parec", "--format=s16le", "--rate=%d" % SAMPLE_RATE, "--channels=1", "--latency-msec=30",
                "--client-name=" + wire.APP]

    def listen(self):
        """Record until the speaker stops; returns (float32 audio, speech seen)."""
        vad = self._vad()
        proc = subprocess.Popen(self._audio_cmd(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        chunks, t0, last_check, speech = [], time.monotonic(), 0.0, False
        reason = "eof"
        try:
            while True:
                buf = proc.stdout.read(CHUNK)
                if not buf:
                    break
                chunks.append(buf)
                n = sum(len(c) for c in chunks) // 2
                dur = n / SAMPLE_RATE
                if self.stop_now.is_set():
                    reason = "key"
                    break
                if dur >= MAX_LISTEN:
                    reason = "max"
                    break
                if dur - last_check >= 0.2 and dur >= 0.4:
                    last_check = dur
                    audio = np.frombuffer(b"".join(chunks), dtype=np.int16).astype(np.float32) / 32768.0
                    segs = vad(audio)
                    if segs:
                        speech = True
                        if (n - segs[-1]["end"]) / SAMPLE_RATE >= END_SILENCE:
                            reason = "silence"
                            break
                    elif dur >= NO_SPEECH:
                        reason = "no speech"
                        break
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        raw = b"".join(chunks)
        audio = np.frombuffer(raw[:len(raw) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768.0
        if not speech and audio.size:
            speech = bool(vad(audio))
        log("listened %.1fs (%s), speech=%s, %.0f ms after the key" % (
            audio.size / SAMPLE_RATE, reason, speech, (time.monotonic() - t0) * 1000))
        return audio, speech

    # ----------------------------------------------------------------------- session --

    def session(self):
        result = {"ok": False, "say": "", "text": ""}
        try:
            self.language, self.allowed = wire.language_now(self.lang_setting)    # the layout at the key press
            log("press: language %s (setting %s, choices %s)" % (
                self.language or "detect", self.lang_setting, ",".join(self.allowed or []) or "any"))
            self.osd.send("listening")
            audio, speech = self.listen()
            if not speech:
                result["say"] = "Didn't hear a command"
                self.osd.send("fail " + result["say"])
                return
            with self.lock:
                self.state = "working"
            self.osd.send("working")
            cat = catalog.Catalog.load()
            t0 = time.monotonic()
            text = self.transcribe(audio, cat)
            ms = (time.monotonic() - t0) * 1000
            if catalog.norm(text) in HALLUCINATIONS and not uk.has_cyrillic(text):    # norm() keeps Latin letters only
                result.update(say="Didn't catch a command", text=text)
                log("heard %r in %.0f ms: ignored" % (text, ms))
                self.osd.send("fail " + result["say"])
                return
            if self.context == "name":                    # the name editor's "Say it": the words only
                result = {"ok": bool(text.strip()), "text": text.strip().rstrip("."), "say": 'Heard "%s"' % text.strip(),
                          "did": [], "lang": self.language}
                log("heard a name %r in %.0f ms" % (text, ms))
                self.osd.send(("ok " if result["ok"] else "fail ") + result["say"])
                return
            result = actions.run_text(text, cat, context=self.context)
            result["lang"] = self.language
            log("heard %r in %.0f ms [%s] -> %s: %s%s%s" % (
                text, ms, self.language or "?", "OK" if result["ok"] else "NO", result["say"],
                " (fixed: %r)" % result["fixed"] if result.get("fixed") else "",
                " (dry run)" if result.get("dry_run") else ""))
            for d in result.get("did", []):
                log("   %s" % json.dumps(d))
            if not result["ok"] and result.get("suggest"):
                with self.lock:
                    self.pending = {"text": result["suggest"], "until": time.monotonic() + CONFIRM_S,
                                    "context": self.context}
                self.osd.send('ask "%s"  %s' % (text.strip().rstrip("."), result["say"]))
                return
            self.osd.send(("ok " if result["ok"] else "fail ") + '"%s"  %s' % (text.strip().rstrip("."), result["say"]))
        except Exception as exc:                            # noqa: BLE001 - shown and logged
            result["say"] = "Error: %s" % exc
            log("session error: %r" % exc)
            self.osd.send("fail " + result["say"])
        finally:
            self.last = result
            with self.lock:
                self.sessions += 1
                self.state = "idle"
                self.last_active = time.monotonic()

    def confirm(self, text, context=None):
        """The second press after "did you mean": run the offered command (no listening)."""
        result = {"ok": False, "say": "", "text": text}
        try:
            cat = catalog.Catalog.load()
            result = actions.run_text(text, cat, context=context)
            log("confirmed %r -> %s: %s%s" % (text, "OK" if result["ok"] else "NO", result["say"],
                                             " (dry run)" if result.get("dry_run") else ""))
            for d in result.get("did", []):
                log("   %s" % json.dumps(d))
            self.osd.send(("ok " if result["ok"] else "fail ") + '"%s"  %s' % (text, result["say"]))
        except Exception as exc:                            # noqa: BLE001 - shown and logged
            result["say"] = "Error: %s" % exc
            log("confirm error: %r" % exc)
            self.osd.send("fail " + result["say"])
        finally:
            self.last = result
            with self.lock:
                self.sessions += 1
                self.state = "idle"
                self.last_active = time.monotonic()

    # ------------------------------------------------------------------------ server --

    def handle(self, req):
        cmd = req.get("cmd")
        if cmd == "toggle":
            with self.lock:
                offer, self.pending = self.pending, None
                if self.state == "idle" and offer and time.monotonic() < offer["until"]:
                    self.state = "working"
                    threading.Thread(target=self.confirm, args=(offer["text"], offer.get("context")), daemon=True).start()
                    return {"ok": True, "state": "confirming", "text": offer["text"]}
                if self.state == "idle":
                    self.state = "listening"
                    self.context = req.get("for") if req.get("for") in ("clock", "name") else None
                    self.stop_now.clear()
                    threading.Thread(target=self.session, daemon=True).start()
                    return {"ok": True, "state": "listening"}
                if self.state == "listening":
                    self.stop_now.set()
                    return {"ok": True, "state": "stopping"}
                return {"ok": True, "state": self.state}
        if cmd == "status":
            with self.lock:
                return {"ok": True, "state": self.state, "model": self.model_name, "device": self.device,
                        "language": self.lang_setting, "engine": self.engine,
                        "model_loaded": self.model is not None, "model_error": str(self.model_error or ""),
                        "idle_s": IDLE_S, "pid": os.getpid(), "dry_run": actions.forced_dry_run(), "last": self.last,
                        "offer": (self.pending or {}).get("text") if self.pending and time.monotonic() < self.pending["until"] else None}
        if cmd == "wait":                                    # tests: until the current session ends
            deadline = time.monotonic() + float(req.get("timeout", 60))
            while time.monotonic() < deadline:
                with self.lock:
                    if self.state == "idle":
                        return {"ok": True, "last": self.last}
                time.sleep(0.05)
            return {"ok": False, "error": "timeout"}
        if cmd == "quit":
            self.stop_now.set()
            self.running = False
            return {"ok": True}
        return {"ok": False, "error": "unknown command %r" % cmd}

    def _client(self, conn):
        with conn:
            try:
                conn.settimeout(5)
                data = b""
                while not data.endswith(b"\n") and len(data) < 65536:
                    part = conn.recv(4096)
                    if not part:
                        break
                    data += part
                conn.settimeout(None)
                try:
                    req = json.loads(data.decode("utf-8", "replace") or "{}")
                except ValueError:
                    req = {"cmd": data.decode("utf-8", "replace").strip()}
                resp = self.handle(req)
                conn.sendall((json.dumps(resp) + "\n").encode())
            except OSError:
                pass

    def serve(self):
        path = sock_path()
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(path)
        os.chmod(path, 0o600)
        srv.listen(8)
        srv.settimeout(0.2)
        signal.signal(signal.SIGTERM, lambda *_: setattr(self, "running", False))
        signal.signal(signal.SIGINT, lambda *_: setattr(self, "running", False))
        log("listening on %s (model %s, idle exit %.0fs, dry run %s)" % (
            path, self.model_name, IDLE_S, actions.forced_dry_run()))
        try:
            while self.running:
                try:
                    conn, _ = srv.accept()
                except socket.timeout:
                    with self.lock:
                        idle = time.monotonic() - self.last_active if self.state == "idle" else None
                        waited = self.sessions or time.monotonic() - self.started >= FIRST_PRESS_S
                        if self.pending and time.monotonic() < self.pending["until"]:
                            idle = None                  # waiting for the second press of an offer
                    if IDLE_S >= 0 and idle is not None and waited and idle >= IDLE_S:
                        log("idle %.0fs after a command: exiting to free the GPU" % idle)
                        self.running = False
                        try:
                            os.unlink(path)          # the next press starts a new daemon at once
                        except OSError:
                            pass
                    continue
                with self.lock:
                    self.last_active = time.monotonic()
                threading.Thread(target=self._client, args=(conn,), daemon=True).start()
        finally:
            self.osd.close()
            srv.close()
            try:
                if os.path.exists(path):
                    os.unlink(path)
            except OSError:
                pass
            log("stopped")


if __name__ == "__main__":
    VoiceDaemon().serve()
