"""Backend B: gpu-screen-recorder (user-space build, `tools/gsr-build.sh`).

On X11 gpu-screen-recorder records the FOCUSED WINDOW (XComposite -> the X screen's card: CUDA ->
NVENC on NVIDIA, VAAPI on AMD / Intel; it picks that itself) and keeps the
replay in its own RAM buffer. The overlay drives it with signals:
    SIGUSR1           save the whole replay        SIGRTMIN+1..6  save 10 s, 30 s, 1, 5, 10, 30 min
    SIGRTMIN          start / stop a recording (-ro folder) beside the replay
    SIGINT            stop (a running recording is saved first)
Every saved file's path comes on its stdout; the overlay then gives it its game name and track
titles (a copy without re-encoding) and files it under <Videos>/<Game>/.

It has no live per-track mute, so the microphone track is recorded from the overlay's own
PipeWire loopback node "nfua-overlay-mic" (made only while the capture runs); muting mutes that
node, never the real microphone."""
import os
import shutil
import signal
import subprocess
import threading
import time

from . import audio, gate

SAVE_SIGNALS = ((10, 1), (30, 2), (60, 3), (300, 4), (600, 5), (1800, 6))      # seconds -> SIGRTMIN+n
MIC_NODE = "nfua-overlay-mic"
CODECS = {"hevc": "hevc", "h264": "h264", "av1": "av1"}


def binary(env=None):
    """The gpu-screen-recorder program, or None."""
    env = os.environ if env is None else env
    if env.get("NFUA_OVERLAY_GSR"):
        p = env["NFUA_OVERLAY_GSR"]
        return p if os.access(p, os.X_OK) else None
    p = shutil.which("gpu-screen-recorder")
    if p:
        return p
    home = env.get("HOME") or os.path.expanduser("~")
    p = os.path.join(home, ".local", "bin", "gpu-screen-recorder")
    return p if os.access(p, os.X_OK) else None


def save_signal(seconds, whole):
    """The signal that saves at least `seconds` (the whole buffer when that is shorter or asked)."""
    if seconds is None or seconds >= whole:
        return signal.SIGUSR1
    for limit, n in SAVE_SIGNALS:
        if seconds <= limit and limit < whole:
            return signal.SIGRTMIN + n
    return signal.SIGUSR1


def argv(s, size, outdir, recdir, tracks, exe, replay_seconds, vendor=None):
    """The command line (pure). `vendor` = the card gsr encodes on (it takes the X screen's card
    and picks NVENC / VAAPI itself): None / 'nvidia' = the line as it always was; 'amd' / 'intel'
    (VAAPI) may fall back to the processor; 'none' = processor encoding (H.264 only)."""
    from . import plan
    w, h = plan.out_size(size, s["resolution"])
    codec = "h264" if vendor == "none" else CODECS.get(s["codec"], "hevc")
    a = [exe, "-w", "focused", "-s", "%dx%d" % (w, h), "-f", str(int(s["fps"])),
         "-k", codec, "-bm", "cbr", "-q", str(int(s["bitrate_now"]) * 1000),
         "-c", s["container"], "-r", str(max(2, int(replay_seconds))), "-o", outdir, "-ro", recdir,
         "-cursor", "yes" if s["cursor"] else "no", "-v", "no"]
    if vendor in ("amd", "intel"):
        a += ["-fallback-cpu-encoding", "yes"]
    elif vendor == "none":
        a += ["-encoder", "cpu"]
    for t in tracks:
        a += ["-a", t]
    if tracks:
        a += ["-ac", "aac"]
    return a


class MicNode:
    """The overlay's own microphone node (pw-loopback): the gsr mic track records from it, mute
    = mute this node only. Commands from $NFUA_OVERLAY_PW_LOOPBACK / $NFUA_OVERLAY_PACTL (tests)."""

    def __init__(self, spawn, source=""):
        self.spawn, self.source = spawn, source
        self.proc = None
        self.muted = False

    def commands(self):
        env = os.environ
        return (env.get("NFUA_OVERLAY_PW_LOOPBACK") or shutil.which("pw-loopback"),
                env.get("NFUA_OVERLAY_PACTL") or shutil.which("pactl"))

    def start(self):
        loop, _pactl = self.commands()
        if not loop:
            return False
        cap = "node.passive=true stream.dont-remix=true" + (" target.object=%s" % self.source if self.source else "")
        play = ("media.class=Audio/Source node.name=%s node.virtual=true "
                "node.description=\"NFUA Overlay microphone\"" % MIC_NODE)
        try:
            self.proc = self.spawn([loop, "-n", MIC_NODE, "--capture-props=" + cap, "--playback-props=" + play],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   preexec_fn=audio._child_setup, close_fds=True)
        except OSError:
            self.proc = None
            return False
        time.sleep(0.3)                                  # the node appears before gsr looks for it
        return self.proc.poll() is None

    def set_gain(self, db):
        """The boost of the overlay's own microphone node (a software volume above 100 %; the
        real microphone's level is never touched)."""
        _loop, pactl = self.commands()
        if not pactl or not self.proc:
            return False
        try:
            r = subprocess.run([pactl, "set-source-volume", MIC_NODE, "%ddB" % int(db or 0)],
                               capture_output=True, timeout=5)
            return r.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def set_muted(self, muted):
        self.muted = bool(muted)
        _loop, pactl = self.commands()
        if not pactl or not self.proc:
            return False
        try:
            r = subprocess.run([pactl, "set-source-mute", MIC_NODE, "1" if muted else "0"],
                               capture_output=True, timeout=5)
            return r.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def stop(self, timeout=3.0):
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                p.kill()
                try:
                    p.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    pass

    def alive(self):
        return self.proc is not None and self.proc.poll() is None


class GsrBackend:
    name = "gsr"

    def __init__(self, spawner, on_file):
        self.spawn = spawner.popen if spawner else subprocess.Popen
        self.on_file = on_file
        self.proc = None
        self.mic = None
        self.reader = None
        self.err_tail = []
        self.plan = None
        self.replay_seconds = 0
        self.outdir = self.recdir = None

    def start(self, s, display, size, incoming, replay_seconds, log):
        exe = binary()
        if not exe:
            raise RuntimeError("gpu-screen-recorder is not installed")
        self.outdir = os.path.join(incoming, "replay")
        self.recdir = os.path.join(incoming, "recording")
        for d in (self.outdir, self.recdir):
            os.makedirs(d, mode=0o700, exist_ok=True)
        if gate.in_harness() and not os.environ.get("NFUA_OVERLAY_GSR"):
            raise RuntimeError("test harness: gpu-screen-recorder needs a stand-in ($NFUA_OVERLAY_GSR)")
        tracks, names = [], []
        if s["desktop_audio"]:
            tracks.append(s["desktop_source"] or "default_output")
            names.append("desktop")
        if s["mic"]:
            self.mic = MicNode(self.spawn, s["mic_source"])
            harness = gate.in_harness() and not os.environ.get("NFUA_OVERLAY_PW_LOOPBACK")
            if not harness and self.mic.start():
                tracks.append(MIC_NODE)
            else:
                self.mic = None
                tracks.append(s["mic_source"] or "default_input")
            names.append("mic")
        if len(tracks) == 2:                              # track 1 = both mixed; separate: + desktop, + mic
            tracks = ["%s|%s" % (tracks[0], tracks[1])] + (tracks if s.get("separate_tracks") else [])
        from . import plan as _plan
        titles = _plan.output_titles(s, names)
        if self.mic:
            self.mic.set_gain(s.get("mic_gain_db", 0))
        self.replay_seconds = replay_seconds
        from . import gpuinfo
        vendor = gpuinfo.capture_vendor()
        cmd = argv(s, size, self.outdir, self.recdir, tracks, exe, replay_seconds, vendor=vendor)
        env = dict(os.environ, DISPLAY=display)
        with open(log, "w") as f:
            f.write(" ".join(cmd) + "\n")
        self.proc = self.spawn(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                               preexec_fn=audio._child_setup_kill, close_fds=True)
        self.log = log
        self.recording = False
        self.rec_changed = threading.Condition()
        self.reader = threading.Thread(target=self._read, name="gsr-out", daemon=True)
        self.reader.start()
        self.err_reader = threading.Thread(target=self._read_err, name="gsr-err", daemon=True)
        self.err_reader.start()
        # a gsr that cannot capture here exits at once: let the engine fall back
        end = time.monotonic() + float(os.environ.get("NFUA_OVERLAY_GSR_SETTLE", "1.5"))
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                why = self.last_error() or "exit %s" % self.proc.returncode
                self.stop()
                raise RuntimeError("gpu-screen-recorder stopped at once: %s" % why)
            time.sleep(0.05)
        api = {"amd": ", VAAPI", "intel": ", VAAPI", "none": ", processor"}.get(vendor, "")
        self.plan = {"encoder": "gpu-screen-recorder (%s%s)" % (cmd[cmd.index("-k") + 1], api), "codec": s["codec"],
                     "gpu_vendor": vendor,
                     "size": list(cmd[cmd.index("-s") + 1].split("x")), "fps": int(s["fps"]), "tracks": names,
                     "titles": titles, "source": "focused window", "mic_node": bool(self.mic)}
        if s["mic_muted"]:
            self.set_muted("mic", True)

    def _read(self):
        p = self.proc
        for line in p.stdout:
            path = line.decode("utf-8", "replace").strip()
            if path and os.path.isabs(path):
                try:
                    self.on_file(path, "recording" if os.path.dirname(path) == self.recdir else "replay")
                except Exception:                        # noqa: BLE001
                    pass

    def _read_err(self):
        """gsr's messages: kept in capture.log; its own "Started / Stopped recording" lines are
        the truth about the recording (a toggle it did not take never counts)."""
        p = self.proc
        with open(self.log, "ab") as logf:
            for raw in p.stderr:
                logf.write(raw)
                logf.flush()
                line = raw.decode("utf-8", "replace")
                state = True if "Started recording" in line else False if "Stopped recording" in line else None
                if state is not None:
                    with self.rec_changed:
                        self.recording = state
                        self.rec_changed.notify_all()

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def signal(self, sig):
        if self.alive():
            os.kill(self.proc.pid, sig)
            return True
        return False

    def save(self, seconds):
        return self.signal(save_signal(seconds, self.replay_seconds))

    def toggle_record(self, want=None, wait=None):
        """Start / stop the recording beside the replay; with `want`, wait until gsr says it did
        (False when it does not within `wait` s: nothing is counted then)."""
        if want is not None and self.recording == want:
            return True
        if not self.signal(signal.SIGRTMIN):
            return False
        if want is None:
            return True
        wait = float(os.environ.get("NFUA_OVERLAY_GSR_CONFIRM", "3")) if wait is None else wait
        end = time.monotonic() + wait
        with self.rec_changed:
            while self.recording != want and time.monotonic() < end and self.alive():
                self.rec_changed.wait(0.1)
        return self.recording == want

    def set_muted(self, name, muted):
        if name == "mic" and self.mic:
            return self.mic.set_muted(muted)
        return False

    def set_gain(self, db):
        return bool(self.mic and self.mic.set_gain(db))

    def mute_supported(self):
        return self.mic is not None

    def stop(self, timeout=5):
        p, self.proc = self.proc, None
        if p is not None and p.poll() is None:
            try:
                p.send_signal(signal.SIGINT)
                p.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                p.kill()
                try:
                    p.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
        if self.mic:                                     # the microphone is released every time
            self.mic.stop(timeout=min(3.0, timeout))
            self.mic = None
        if self.reader:
            self.reader.join(timeout=min(5.0, timeout))
        if getattr(self, "err_reader", None):
            self.err_reader.join(timeout=min(2.0, timeout))

    def last_error(self):
        try:
            with open(self.log, encoding="utf-8", errors="replace") as f:
                lines = [ln.strip() for ln in f.read().splitlines()[1:] if ln.strip()]
            return lines[-1] if lines else ""
        except (OSError, AttributeError):
            return ""

    def info(self):
        d = {"backend": self.name, "pid": self.proc.pid if self.proc else None}
        d.update(self.plan or {})
        return d
