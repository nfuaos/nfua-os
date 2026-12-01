#!/usr/bin/env python3
"""Dictation daemon: local GPU Whisper voice typing (started on demand by nfua-dictate).

One-block mode with seamless flush:
- The start key (the `keys` setting: Super+H, Scroll Lock) starts recording (locks onto the
  active window).
- A flush key (`flush_keys`: Numpad 0 / Numpad Del, Super+Enter) while recording flushes all
  recorded audio so far to the locked window and continues listening seamlessly.
- The start key again flushes any remaining audio and ends the session.

Runs in this project's .venv (faster-whisper + CUDA libs): the client starts it with that
venv's python. Socket $XDG_RUNTIME_DIR/nfua-dictate.sock, log ~/.cache/nfua/dictate/dictate.log,
settings from the environment ($NFUA_DICTATE_*, README).
"""

import ctypes
import glob
import json
import os
import queue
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
import edit  # noqa: E402
import paste  # noqa: E402
import settings  # noqa: E402
import hotkeys  # noqa: E402

LOG_PATH = wire.log_path()
LOG_MAX = 1_000_000                 # bytes; then the log is moved to <log>.1 (one old copy kept)

SAMPLE_RATE = 16000
READ_BYTES = 3200  # 100 ms of 16 kHz mono s16le
PARTIAL_EVERY_S = 2.0      # live text in the pill while recording
KEEP_MAX_S = 600            # the last session's audio kept in memory (never on disk) for --again
EMPTY_ALERT_S = 8.0         # a piece this long that gives no text is reported in the pill
KEEP_AFTER_EMPTY_S = 600    # then the daemon (and the audio) stays loaded this long for --again
QUIET_DBFS = -55.0          # loudest sample below this: the microphone gave (almost) nothing


def empty_hint(dur: float, peak: float) -> str:
    """The pill's text for a long piece that gave no text: whole sentences, so the muted-microphone
    question ends with its "?" (it read "is it muted?. nfua-dictate ..." before)."""
    why = ("The microphone gave almost nothing (loudest %.0f dB): is it muted?" % peak
           if peak < QUIET_DBFS else "Nothing recognised in %.0f s of audio." % dur)
    return why + " nfua-dictate --again tries once more."


# What Whisper makes up from silence when nothing filters it (the --again pass has no VAD).
HALLUCINATIONS = {"thank you", "thank you.", "thanks for watching", "thanks for watching!", "thank you for watching",
                  "you", "bye", "bye.", "so", "okay", "the end", "subtitles by the amara.org community"}


def _made_up(text: str) -> bool:
    """A phrase Whisper makes up from silence, whatever its punctuation ("Thank you for watching.")."""
    import re

    def plain(x):
        return re.sub(r"[\s.!?…,]+", " ", (x or "").lower()).strip()
    return plain(text) in {plain(h) for h in HALLUCINATIONS}


def flush_keys() -> list:
    """(keysym, modifier mask) of each flush_keys entry: an X key name ("KP_0") or a combination
    ("<Super>Return"); unknown names are skipped."""
    out = []
    for name in str(settings.value("flush_keys")).replace(" ", "").split(","):
        try:
            mods, key = hotkeys.split(name)
        except ValueError:
            continue
        sym = hotkeys.keysym(key) if name else 0
        mask = sum(MOD_MASK[m] for m in mods)
        if sym and sym != 1 and (sym, mask) not in out:
            out.append((sym, mask))
    return out


MOD_MASK = {"Shift": 1, "Primary": 4, "Alt": 8, "Super": 64}    # ShiftMask, ControlMask, Mod1Mask, Mod4Mask


def _peak_dbfs(audio: "np.ndarray") -> float:
    return float(20 * np.log10(float(np.abs(audio).max()) + 1e-9)) if audio.size else -200.0


_X_ERROR_CB_TYPE = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
_IGNORE_X_ERROR = _X_ERROR_CB_TYPE(lambda _dpy, _err: 0)


def _log(msg: str) -> None:
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}\n"
    try:
        os.makedirs(os.path.dirname(LOG_PATH), mode=0o700, exist_ok=True)
        try:
            if os.path.getsize(LOG_PATH) > LOG_MAX:
                os.replace(LOG_PATH, LOG_PATH + ".1")
        except OSError:
            pass
        fd = os.open(LOG_PATH, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def _private(text: str) -> str:
    """What the log may say about dictated text or a window title: its length only, unless the
    user switched on log_text (settings file or $NFUA_DICTATE_LOG_TEXT) to debug."""
    if settings.value("log_text"):
        return repr(text)
    return f"<{len(text)} chars, {len(text.split())} words>"


def _preload_cuda_libs() -> None:
    pat = os.path.join(sys.prefix, "lib", "python*", "site-packages", "nvidia", "*", "lib", "*.so*")  # the venv it runs in
    for lib in sorted(glob.glob(pat)):
        try:
            ctypes.CDLL(lib, mode=ctypes.RTLD_GLOBAL)
        except OSError:
            pass


def _runtime_dir() -> str:
    return os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"


def _sock_path() -> str:
    return wire.sock_path()


class OsdClient:
    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def _ensure(self) -> subprocess.Popen | None:
        if wire.env("NO_OSD") == "1" or not os.environ.get("DISPLAY"):
            return None
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        try:
            self._proc = subprocess.Popen(
                ["/usr/bin/python3", os.path.join(BASE_DIR, "osd.py")],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
            return self._proc
        except OSError as exc:
            _log(f"osd launch failed: {exc}")
            self._proc = None
            return None

    def send(self, cmd: str) -> None:
        with self._lock:
            proc = self._ensure()
            if proc is None or proc.stdin is None:
                return
            try:
                proc.stdin.write(cmd + "\n")
                proc.stdin.flush()
            except OSError:
                self._proc = None

    def close(self) -> None:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                try:
                    if self._proc.stdin:
                        self._proc.stdin.write("quit\n")
                        self._proc.stdin.flush()
                    self._proc.wait(timeout=1.0)
                except Exception:
                    self._proc.kill()
            self._proc = None


class DictateDaemon:
    def __init__(self) -> None:
        self.model_name = settings.value("model")
        self.device = settings.value("device")             # auto (GPU, else CPU) / cuda / cpu
        self.compute_type = wire.env("COMPUTE", "float16")
        self.lang_setting = (wire.env("LANG") or settings.value("language")).strip().lower()  # layout / auto / a code
        self.language, self.allowed = None, None    # of the session running (None = detect among allowed)
        self.beam_size = settings.value("beam_size")
        self.best_of = settings.value("best_of")
        self.idle_timeout = float(settings.value("idle_s"))

        self.model = None
        self._model_ready = threading.Event()
        self._model_error: Exception | None = None
        threading.Thread(target=self._load_model, daemon=True).start()

        self.osd = OsdClient()
        self._paste_obj = None
        self._engine_lock = threading.Lock()      # one transcription on the model at a time for other apps
        self._state_lock = threading.Lock()
        self._buf_lock = threading.Lock()
        self._listening = False
        self._stopping = False
        self._running = True
        self._last_active = time.monotonic()

        self._stop_event: threading.Event | None = None
        self._rec_proc: subprocess.Popen | None = None
        self._pcm_chunks: list[bytes] = []
        self._tx_queue: queue.Queue | None = None
        self._cap_thread: threading.Thread | None = None
        self._tx_thread: threading.Thread | None = None
        self._flush_key_thread: threading.Thread | None = None
        self._session_texts: list[str] = []
        self._session_audio: list = []           # float32 pieces of the running session (memory only)
        self._empty_long = False
        self._pasted: list[str] = []
        self._last: dict = {}                     # the last session: audio, texts, empty_long
        self._keep_until = 0.0
        self._target_wid: str | None = None
        self._target_name: str = ""
        self._last_prompt: str = ""

    def _load_model(self) -> None:
        """The model on the GPU when it works, else on the CPU (int8; the cpu_model setting first,
        then the main model): device "auto" (default), "cuda" or "cpu"."""
        try:
            from faster_whisper import WhisperModel
            tries = []
            if self.device in ("auto", "cuda"):
                tries.append(("cuda", self.compute_type, self.model_name))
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
                        _preload_cuda_libs()
                    model = WhisperModel(name, device=dev, compute_type=compute)
                except Exception as exc:
                    last = exc
                    _log(f"Model {name} on {dev} did not load: {exc}")
                    continue
                self.model, self.device, self.compute_type, self.model_name = model, dev, compute, name
                _log(f"Loaded {name} ({dev}/{compute}) in {time.monotonic() - t0:.2f}s")
                return
            self._model_error = last or RuntimeError("no device to load the model on")
            _log(f"Model load error: {self._model_error}")
        finally:
            self._model_ready.set()

    def _get_model(self):
        self._model_ready.wait()
        if self._model_error is not None:
            raise self._model_error
        return self.model

    def _paster(self) -> "paste.Paster":
        if getattr(self, "_paste_obj", None) is None:
            self._paste_obj = paste.Paster(log=_log, osd=self.osd.send)
        return self._paste_obj

    def _get_active_window(self) -> tuple[str | None, str]:
        return self._paster().active_window()

    def _window_exists(self, wid: str) -> bool:
        return self._paster().window_exists(wid)

    def _listening_osd_cmd(self) -> str:
        tag = (self.language or "auto").upper()
        return f"listening {tag} · {self._target_name}" if self._target_name else f"listening {tag}"

    def _lang_for(self, audio) -> str | None:
        """The session's language; with none fixed, detected among the layouts set up."""
        if self.language is None and self.allowed and len(self.allowed) > 1:
            _l, _p, probs = self._get_model().detect_language(audio)
            return max(self.allowed, key=lambda code: dict(probs).get(code, 0.0))
        if self.language is None and self.allowed:
            return self.allowed[0]
        return self.language

    def _start_recording(self) -> dict:
        target_wid, target_name = self._get_active_window()
        self.language, self.allowed = wire.language_now(self.lang_setting)   # the layout at the press
        cmd = ["parec", "--format=s16le", f"--rate={SAMPLE_RATE}", "--channels=1", "--latency-msec=40"]
        if wire.env("AUDIO_CMD"):                          # tests: recorded audio, never the microphone
            cmd = ["/bin/sh", "-c", wire.env("AUDIO_CMD")]
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            self.osd.send(f"error Audio capture failed: {exc}")
            return {"ok": False, "error": str(exc)}

        stop_event = threading.Event()
        tx_q: queue.Queue = queue.Queue()
        with self._buf_lock:
            self._pcm_chunks = []

        self._stop_event = stop_event
        self._rec_proc = proc
        self._tx_queue = tx_q
        self._session_texts = []
        self._pasted = []                     # what this session pasted, piece by piece (for "delete that")
        self._session_audio = []
        self._empty_long = False
        self._target_wid = target_wid
        self._target_name = target_name
        self._last_prompt = ""
        self._listening = True

        self._cap_thread = threading.Thread(
            target=self._capture_loop,
            args=(proc, stop_event),
            daemon=True,
        )
        self._tx_thread = threading.Thread(
            target=self._transcribe_loop,
            args=(stop_event, tx_q, target_wid),
            daemon=True,
        )
        self._cap_thread.start()
        self._tx_thread.start()
        self._partial = ""
        threading.Thread(target=self._partial_loop, args=(stop_event, tx_q), daemon=True).start()

        if wire.env("NO_GRAB") != "1" and os.environ.get("DISPLAY"):
            self._flush_key_thread = threading.Thread(
                target=self._flush_key_grab_loop,
                args=(stop_event,),
                daemon=True,
            )
            self._flush_key_thread.start()
        else:
            self._flush_key_thread = None

        self.osd.send(self._listening_osd_cmd())
        _log(f"Recording started (target_wid={target_wid}, title={_private(target_name)}, language={self.language or 'detect'})")
        return {"ok": True, "state": "listening", "target_wid": target_wid, "target_name": target_name}

    def _capture_loop(self, proc: subprocess.Popen, stop_event: threading.Event) -> None:
        stdout = proc.stdout
        if stdout is None:
            return
        try:
            while not stop_event.is_set():
                buf = stdout.read(READ_BYTES)
                if not buf:
                    break
                with self._buf_lock:
                    self._pcm_chunks.append(buf)
        except Exception as exc:
            _log(f"Capture loop error: {exc}")

    def _flush_key_grab_loop(self, stop_event: threading.Event) -> None:
        """Grab Numpad 0 and Numpad Del only while recording to flush buffer seamlessly."""
        disp = os.environ.get("DISPLAY")
        if not disp:
            return
        try:
            libx11 = ctypes.CDLL("libX11.so.6")
        except OSError as exc:
            _log(f"libX11 load failed for flush key grab: {exc}")
            return

        libx11.XSetErrorHandler.argtypes = [_X_ERROR_CB_TYPE]
        libx11.XSetErrorHandler(_IGNORE_X_ERROR)
        libx11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        libx11.XOpenDisplay.restype = ctypes.c_void_p
        libx11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        libx11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        libx11.XDefaultRootWindow.restype = ctypes.c_ulong
        libx11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        libx11.XKeysymToKeycode.restype = ctypes.c_int
        libx11.XGrabKey.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_uint,
            ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ]
        libx11.XUngrabKey.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_ulong]
        libx11.XPending.argtypes = [ctypes.c_void_p]
        libx11.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        libx11.XFlush.argtypes = [ctypes.c_void_p]
        libx11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]

        dpy = libx11.XOpenDisplay(disp.encode("utf-8"))
        if not dpy:
            _log(f"XOpenDisplay failed for {disp}")
            return

        root = libx11.XDefaultRootWindow(dpy)
        grabs: list[tuple[int, int]] = []
        # the flush keys of the settings (default Numpad 0 / Del and Super+Enter), with and
        # without Caps Lock / NumLock
        for keysym, mask in flush_keys():
            kc = libx11.XKeysymToKeycode(dpy, keysym)
            for extra in (0, 2, 16, 18):  # plain, LockMask, Mod2Mask (NumLock), Lock|Mod2
                if kc and (kc, mask | extra) not in grabs:
                    grabs.append((kc, mask | extra))
        for kc, mod in grabs:
            libx11.XGrabKey(dpy, kc, mod, root, 0, 1, 1)
        libx11.XSync(dpy, 0)

        ev = (ctypes.c_long * 24)()
        ev_type = ctypes.cast(ev, ctypes.POINTER(ctypes.c_int))
        last_flush = 0.0
        try:
            while not stop_event.is_set():
                while libx11.XPending(dpy):
                    libx11.XNextEvent(dpy, ctypes.byref(ev))
                    if ev_type[0] == 2:  # KeyPress (int type at offset 0, ignoring 4-byte padding)
                        now = time.monotonic()
                        if now - last_flush >= 0.30:
                            last_flush = now
                            self.flush_buffer()
                time.sleep(0.015)
        finally:
            for kc, mod in grabs:
                libx11.XUngrabKey(dpy, kc, mod, root)
            libx11.XFlush(dpy)
            libx11.XCloseDisplay(dpy)

    def flush_buffer(self) -> dict:
        with self._state_lock:
            if not self._listening or self._tx_queue is None:
                return {"ok": False, "error": "not recording"}
            tx_q = self._tx_queue

        with self._buf_lock:
            chunks = self._pcm_chunks
            self._pcm_chunks = []

        if not chunks:
            return {"ok": True, "flushed_samples": 0}

        raw = b"".join(chunks)
        audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        if audio.size < 1600:  # < 100 ms
            return {"ok": True, "flushed_samples": int(audio.size)}

        self._keep(audio)
        tx_q.put(audio)
        _log(f"Queued flush ({audio.size / SAMPLE_RATE:.2f}s)")
        return {"ok": True, "flushed_samples": int(audio.size)}

    def _transcribe_loop(
        self,
        stop_event: threading.Event,
        tx_q: queue.Queue,
        target_wid: str | None,
    ) -> None:
        while True:
            audio = tx_q.get()
            if audio is None:
                break
            try:
                self.osd.send("transcribing")
                model = self._get_model()
                t0 = time.monotonic()
                segments, info = model.transcribe(
                    audio,
                    language=self._lang_for(audio),
                    vad_filter=True,
                    vad_parameters={
                        "threshold": 0.35,
                        "min_silence_duration_ms": 2000,
                        "speech_pad_ms": 400,
                    },
                    beam_size=self.beam_size,
                    best_of=self.best_of,
                    condition_on_previous_text=False,
                    initial_prompt=self._last_prompt or None,
                )
                text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
                dt = time.monotonic() - t0
                dur, peak = audio.size / SAMPLE_RATE, _peak_dbfs(audio)
                speech = float(getattr(info, "duration_after_vad", dur) or 0.0)
                _log(f"Transcribed ({info.language}, {dt:.2f}s, audio {dur:.1f}s, speech {speech:.1f}s, "
                     f"peak {peak:.0f} dBFS): {_private(text)}")
                if text and _made_up(text) and speech < 1.5:
                    _log("Dropped a lone made-up phrase from near-silence")
                    text = ""
                if not text and dur >= EMPTY_ALERT_S:
                    self._empty_long = True
                    _log(f"Empty result for {dur:.1f}s of audio (peak {peak:.0f} dBFS)")
                    self.osd.send("error " + empty_hint(dur, peak))
                if text:
                    self._last_prompt = (self._last_prompt + " " + text).strip()[-180:]
                    self._apply(text, target_wid)
            except Exception as exc:
                _log(f"Transcription error: {exc}")
                self.osd.send(f"error {exc}")
            finally:
                if not stop_event.is_set():
                    self.osd.send(self._listening_osd_cmd())

    def _stop_and_transcribe(self, claimed: bool = False) -> dict:
        """End the session. `claimed`: the caller already set _stopping under the lock (toggle).
        Requests are served in parallel, so a second stop while one runs gets "busy" at once."""
        with self._state_lock:
            if not self._listening:
                return {"ok": True, "state": "idle", "text": ""}
            if self._stopping and not claimed:
                return {"ok": False, "error": "busy"}
            self._stopping = True
            stop_event = self._stop_event
            proc = self._rec_proc
            tx_q = self._tx_queue
            cap_thread = self._cap_thread
            tx_thread = self._tx_thread
            flush_key_thread = self._flush_key_thread

        if stop_event is not None:
            stop_event.set()
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=1.0)

        if flush_key_thread is not None:
            flush_key_thread.join(timeout=1.5)
        if cap_thread is not None:
            cap_thread.join(timeout=2.0)

        # Flush any trailing audio before signaling transcriber exit
        with self._buf_lock:
            chunks = self._pcm_chunks
            self._pcm_chunks = []
        if chunks and tx_q is not None:
            raw = b"".join(chunks)
            audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            if audio.size >= 1600:
                self._keep(audio)
                tx_q.put(audio)

        if tx_q is not None:
            tx_q.put(None)
        if tx_thread is not None:
            tx_thread.join(timeout=600.0)

        self.osd.send("done")
        full_text = " ".join(self._session_texts).strip()
        pieces = self._session_audio
        self._last = {"audio": np.concatenate(pieces) if pieces else np.zeros(0, dtype=np.float32),
                      "texts": list(self._session_texts), "empty_long": self._empty_long, "lang": self.language}
        self._session_audio = []
        if self._empty_long:
            self._keep_until = time.monotonic() + KEEP_AFTER_EMPTY_S
        with self._state_lock:
            self._listening = False
            self._stopping = False
            self._rec_proc = None
            self._stop_event = None
            self._tx_queue = None
            self._cap_thread = None
            self._tx_thread = None
            self._flush_key_thread = None
            self._target_wid = None
            self._target_name = ""
            self._last_active = time.monotonic()
        _log(f"Recording stopped (total chars={len(full_text)})")
        return {"ok": True, "state": "idle", "text": full_text}

    def _paste_text(self, text: str, target_wid: str | None) -> None:
        self._paster().paste(text, target_wid)

    def handle_command(self, cmd: str) -> dict:
        if cmd == "status":
            with self._state_lock:
                return {
                    "ok": True,
                    "recording": self._listening,
                    "busy": self._stopping,
                    "model": self.model_name,
                    "model_loaded": self._model_ready.is_set() and self.model is not None,
                    "device": self.device,
                    "language": self.lang_setting,
                    "session_language": self.language,
                    "partial": getattr(self, "_partial", ""),
                    "idle_timeout_s": self.idle_timeout,
                    "mode": "one-block",
                    "target_wid": self._target_wid,
                    "target_name": self._target_name,
                    "last_audio_s": round(self._last.get("audio", np.zeros(0)).size / SAMPLE_RATE, 1),
                    "last_empty_long": bool(self._last.get("empty_long")),
                }
        if cmd == "toggle":
            with self._state_lock:
                if self._stopping:
                    return {"ok": False, "error": "busy"}
                if not self._listening:
                    return self._start_recording()
                self._stopping = True          # claimed here: a press during the transcription is refused
            return self._stop_and_transcribe(claimed=True)
        if cmd == "flush":
            return self.flush_buffer()
        if cmd.startswith("transcribe "):
            return self.transcribe_for(cmd[len("transcribe "):])
        if cmd == "again":
            return self.again()
        if cmd == "paste-last":
            return self.paste_last()
        if cmd == "stop":
            return self._stop_and_transcribe()
        if cmd == "quit":
            self._stop_and_transcribe()
            self._wait_not_stopping()
            self._running = False
            self.osd.close()
            return {"ok": True}
        return {"ok": False, "error": f"unknown command: {cmd}"}

    def transcribe_for(self, request: str) -> dict:
        """The shared speech engine: transcribe a short recording for another app of this user
        (Voice Commands) with the model already loaded here, so a second model is not loaded.
        REQUEST (JSON): {"audio": path of 16 kHz s16le mono in $XDG_RUNTIME_DIR or /dev/shm,
        "language", "initial_prompt", "hotwords", "beam_size", "vad"}. Never while loading."""
        try:
            req = json.loads(request)
            path = os.path.realpath(str(req.get("audio") or ""))
        except (ValueError, TypeError):
            return {"ok": False, "error": "bad request"}
        allowed = [os.path.realpath(d) for d in (wire.runtime_dir(), "/dev/shm") if d]
        if not any(path.startswith(d + os.sep) for d in allowed) or not os.path.isfile(path) \
                or os.stat(path).st_uid != os.getuid():
            return {"ok": False, "error": "the audio must be the caller's own file in the runtime folder"}
        if not self._model_ready.is_set() or self.model is None:
            return {"ok": False, "error": "no model loaded"}
        try:
            audio = np.fromfile(path, dtype=np.int16).astype(np.float32) / 32768.0
            t0 = time.monotonic()
            with self._engine_lock:
                kw = dict(language=req.get("language") or None, beam_size=int(req.get("beam_size") or 5),
                          condition_on_previous_text=False, without_timestamps=True, temperature=0.0,
                          initial_prompt=req.get("initial_prompt") or None, hotwords=req.get("hotwords") or None)
                if req.get("vad", True):
                    kw.update(vad_filter=True, vad_parameters={"min_silence_duration_ms": 500, "speech_pad_ms": 200})
                segments, info = self.model.transcribe(audio, **kw)
                text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
            self._last_active = time.monotonic()
            _log(f"Engine: transcribed {audio.size / SAMPLE_RATE:.1f}s for another app in "
                 f"{time.monotonic() - t0:.2f}s ({info.language}): {_private(text)}")
            return {"ok": True, "text": text, "language": info.language, "model": self.model_name, "device": self.device}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def _partial_loop(self, stop_event: threading.Event, tx_q: queue.Queue) -> None:
        """Live text: about every 2 s while recording, a quick look (beam 1, the last ~12 s not yet
        sent) at what is being said, shown in the pill; skipped while a real transcription runs or
        the model loads. Setting live_text (on by default)."""
        while not stop_event.wait(PARTIAL_EVERY_S):
            if not settings.value("live_text") or not self._model_ready.is_set() or self.model is None:
                continue
            if not tx_q.empty() or self._stopping:
                continue
            with self._buf_lock:
                raw = b"".join(self._pcm_chunks)[-SAMPLE_RATE * 2 * 12:]
            if len(raw) < SAMPLE_RATE * 2:
                continue
            if not self._engine_lock.acquire(blocking=False):
                continue
            try:
                audio = np.frombuffer(raw[:len(raw) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768.0
                segs, _info = self.model.transcribe(audio, language=self._lang_for(audio), beam_size=1, vad_filter=True,
                                                    condition_on_previous_text=False, without_timestamps=True)
                text = " ".join(x.text.strip() for x in segs if x.text.strip()).strip()
            except Exception as exc:
                _log(f"Live text failed: {exc}")
                text = ""
            finally:
                self._engine_lock.release()
            if text and not stop_event.is_set() and not _made_up(text):
                self._partial = text
                self.osd.send("heard " + text[-60:])

    def _apply(self, text: str, target_wid: str | None) -> None:
        """One transcribed piece: paste it shaped by the spoken-editing rules (edit.py), or carry
        out a spoken edit ("delete that" = BackSpace over the last piece, "undo" = Ctrl+Z)."""
        prev = self._pasted[-1] if self._pasted else ""
        step = edit.plan_piece(text, prev)
        live = wire.env("NO_PASTE") != "1"
        if step["kind"] == "delete":
            if self._pasted:
                gone = self._pasted.pop()
                if self._session_texts:
                    self._session_texts.pop()
                if live:
                    self._paster().press("BackSpace", target_wid, len(gone))
            _log(f"Edit: delete the last piece ({step['count']} chars)")
            return
        if step["kind"] == "undo":
            if live:
                self._paster().press("ctrl+z", target_wid)
            _log("Edit: undo")
            return
        if step["backspace"] and self._pasted:
            self._pasted[-1] = self._pasted[-1][:-step["backspace"]]
            if live:
                self._paster().press("BackSpace", target_wid, step["backspace"])
        self._pasted.append(step["text"])
        self._session_texts.append(step["text"].rstrip(" "))
        if live:
            self._paste_text(step["text"], target_wid)

    def _keep(self, audio) -> None:
        """Keep a piece of the session's audio in memory (the last KEEP_MAX_S seconds) for --again."""
        self._session_audio.append(audio)
        while sum(a.size for a in self._session_audio) > KEEP_MAX_S * SAMPLE_RATE and len(self._session_audio) > 1:
            self._session_audio.pop(0)

    def again(self) -> dict:
        """Transcribe the last session's audio once more, louder and without the speech filter
        (what a quiet microphone or a long pause can lose), and paste it into the active window."""
        with self._state_lock:
            if self._listening or self._stopping:
                return {"ok": False, "error": "busy"}
            audio = self._last.get("audio")
            if audio is None or audio.size < 1600:
                return {"ok": False, "error": "no recording to try again (it is kept until the daemon unloads)"}
            self._stopping = True
        try:
            self.osd.send("transcribing")
            peak = float(np.abs(audio).max()) or 1.0
            loud = (audio / peak * 0.7).astype(np.float32)
            segments, info = self._get_model().transcribe(
                loud, language=self._last.get("lang") or self._lang_for(loud), vad_filter=False, beam_size=self.beam_size, best_of=self.best_of,
                condition_on_previous_text=False)
            text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
            if _made_up(text):
                text = ""
            _log(f"Again: audio {audio.size / SAMPLE_RATE:.1f}s, peak {_peak_dbfs(audio):.0f} dBFS: {_private(text)}")
            if not text:
                self.osd.send("error Still nothing recognised")
                return {"ok": False, "error": "nothing recognised", "text": ""}
            self._last["texts"] = [text]
            self._last["empty_long"] = False
            self._keep_until = 0.0
            if wire.env("NO_PASTE") != "1":
                self._paste_text(text + " ", None)
            self.osd.send("done")
            return {"ok": True, "text": text}
        except Exception as exc:
            _log(f"Again failed: {exc}")
            self.osd.send(f"error {exc}")
            return {"ok": False, "error": str(exc)}
        finally:
            with self._state_lock:
                self._stopping = False
                self._last_active = time.monotonic()

    def paste_last(self) -> dict:
        """Paste the last session's text again into the active window."""
        with self._state_lock:
            if self._listening or self._stopping:
                return {"ok": False, "error": "busy"}
            text = " ".join(self._last.get("texts") or []).strip()
        if not text:
            return {"ok": False, "error": "nothing to paste"}
        if wire.env("NO_PASTE") != "1":
            self._paste_text(text + " ", None)
        return {"ok": True, "chars": len(text)}

    def _wait_not_stopping(self, timeout: float = 600.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._state_lock:
                if not self._stopping:
                    return
            time.sleep(0.05)

    def _serve_conn(self, conn: socket.socket) -> None:
        with conn:
            try:
                raw = b""
                while not raw.endswith(b"\n") and len(raw) < 65536:        # one line (a transcribe request is longer)
                    part = conn.recv(4096)
                    if not part:
                        break
                    raw += part
                data = raw.decode("utf-8", errors="replace").strip()
                resp = self.handle_command(data or "toggle")
                self._last_active = time.monotonic()
                conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
            except OSError:
                pass

    def serve(self) -> None:
        sock_path = _sock_path()
        try:
            os.unlink(sock_path)
        except FileNotFoundError:
            pass

        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(sock_path)
        os.chmod(sock_path, 0o600)
        srv.listen(8)
        srv.settimeout(0.5)

        def _sig_handler(_signum, _frame):
            self._running = False

        signal.signal(signal.SIGTERM, _sig_handler)
        signal.signal(signal.SIGINT, _sig_handler)

        _log(f"Listening on {sock_path} (idle_timeout={self.idle_timeout:.0f}s)")
        try:
            while self._running:
                try:
                    conn, _ = srv.accept()
                except socket.timeout:
                    if self.idle_timeout > 0:
                        with self._state_lock:
                            idle_for = time.monotonic() - self._last_active
                            can_unload = (not self._listening and not self._stopping)
                        if can_unload and idle_for >= self.idle_timeout and time.monotonic() >= self._keep_until:
                            _log(f"Idle for {idle_for:.0f}s; unloading model and exiting")
                            self._running = False
                    continue
                # one thread per request: a press while the final transcription runs (up to minutes)
                # gets "busy" at once instead of waiting in the queue and then starting a new recording
                self._last_active = time.monotonic()
                threading.Thread(target=self._serve_conn, args=(conn,), daemon=True).start()
        finally:
            self._wait_not_stopping()
            self._stop_and_transcribe()
            self.osd.close()
            srv.close()
            try:
                os.unlink(sock_path)
            except OSError:
                pass


def main() -> None:
    daemon = DictateDaemon()
    daemon.serve()


if __name__ == "__main__":
    main()
