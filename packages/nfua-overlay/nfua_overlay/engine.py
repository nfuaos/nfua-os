"""The capture daemon: instant replay ring, saving, recording, microphone mute, events.

One capture run (a backend: ffmpeg today) writes 2 s segments into the RAM ring while the
instant replay is on OR a recording runs. A recording copies finished segments to a hidden
parts folder next to its final file and joins them at the end, so recording and replay share
one encoder and starting a recording never interrupts the replay. The daemon exits by itself
when nothing has been captured for a while (zero cost while off).

Wire (one line each way, on the socket `nfua-overlay`):
    REPLAY on|off|toggle      SAVE [seconds]      RECORD start|stop|toggle
    MIC mute|unmute|toggle    EVENTS <after seq>  QUIT        + the library's STATUS/GET/SET/DO
Every line that changes something is refused for a client from an agent session."""
import collections
import concurrent.futures
import queue
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time

from nfua_common import cli, instance, paths

from . import APP, SHORT, audio, games, gate, gsr, plan, ring, settings

IDLE_WARN = float(os.environ.get("NFUA_OVERLAY_IDLE_WARN", "600"))     # s with no game in front before the reminder
CAPTURE_KEYS = {"backend", "replay_seconds", "quality", "fps", "resolution", "codec", "bitrate", "cursor", "desktop_audio", "mic",
                "desktop_source", "mic_source"}
RESTART_LIMIT = 3            # crashes of the capture within RESTART_WINDOW s before giving up
RESTART_WINDOW = 60.0
PENDING_LIMIT = 90.0         # s a gpu-screen-recorder save may take before it counts as lost


def _gpu_summary(env):
    try:
        from . import gpuinfo
        g = gpuinfo.summary(env)
        return {"encode": g["encode"], "capture_vendor": g["capture_vendor"], "render_node": g["render_node"],
                "cards": ["%s %s %s" % (c["card"], c["vendor"], c["driver"]) for c in g["cards"]]}
    except Exception:                                    # noqa: BLE001
        return None


def backend_choice(s, env=None):
    """'gsr' or 'ffmpeg' for the settings (auto = gsr when it is installed)."""
    if s.get("backend") == "ffmpeg":
        return "ffmpeg"
    if not gsr.binary(env):
        return "ffmpeg"
    return "gsr" if s.get("backend") == "gsr" or plan.gsr_ok(env) else "ffmpeg"


def mmss(sec):
    sec = int(max(0, sec or 0))
    return "%d:%02d" % (sec // 60, sec % 60) if sec < 3600 else "%d:%02d:%02d" % (sec // 3600, sec // 60 % 60, sec % 60)


def length_text(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return "%d s" % seconds
    return "%d min" % (seconds // 60) if seconds % 60 == 0 else "%d min %d s" % (seconds // 60, seconds % 60)


def stamp(t=None):
    return time.strftime("%Y-%m-%d %H-%M-%S", time.localtime(t))


def state_dir():
    return paths.state_dir(SHORT, create=True)


# ---------------------------------------------------------------- backends
class Backend:
    """A capture program writing the ring. Subclasses: start(), alive(), stop()."""
    name = "none"

    def start(self, s, rng, display, size, start_number):
        raise NotImplementedError

    def alive(self):
        return False

    def stop(self):
        pass

    def info(self):
        return {"backend": self.name}


class Spawner:
    """Starts long-lived children from ONE thread that lives as long as the daemon: the kernel
    sends the parent-death signal when the starting THREAD ends, so a capture started from the
    socket thread died when that thread was stopped at quit."""

    def __init__(self):
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="spawner")

    def popen(self, *args, **kw):
        return self.pool.submit(subprocess.Popen, *args, **kw).result()

    def close(self):
        self.pool.shutdown(wait=True)


class FfmpegBackend(Backend):
    """ffmpeg x11grab -> encoder (graphics card when it can) -> ring segments; sound through pumps."""
    name = "ffmpeg"

    def __init__(self, spawner=None):
        self.spawn = spawner.popen if spawner else subprocess.Popen
        self.proc = None
        self.pumps = []
        self.plan = None
        self.log = os.path.join(state_dir(), "capture.log")

    def start(self, s, rng, display, size, start_number):
        enc, used, note = plan.choose_encoder(s["codec"])
        if not enc:
            raise RuntimeError(note)
        tl = plan.tracks(s)
        why = gate.harness_problem(display, {t["name"]: t["reader"] for t in tl})
        if why:
            raise RuntimeError(why)
        fifos = [os.path.join(rng.dir, t["name"] + ".pcm") for t in tl]
        area = plan.game_area(display)                   # several monitors: only the game's one
        argv = plan.build(s, display, size, rng.dir, enc, fifos, tl, area=area)
        i = argv.index("-segment_list")
        argv[i:i] = ["-segment_start_number", str(start_number)]
        with open(self.log, "w") as f:
            f.write("%s %s\n" % (stamp(), " ".join(argv)))
        self.pumps = [audio.Pump(t, fifo, log=self.log) for t, fifo in zip(tl, fifos)]
        for p in self.pumps:
            p.start()
        err = open(self.log, "ab")
        try:
            self.proc = self.spawn(argv, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err,
                                         preexec_fn=audio._child_setup_kill, close_fds=True)
        finally:
            err.close()
        self.plan = {"encoder": enc, "codec": used, "encoder_note": note,
                     "size": list(plan.out_size(area[2:] if area else size, s["resolution"])),
                     "fps": int(s["fps"]), "tracks": [t["name"] for t in tl],
                     "titles": plan.output_titles(s, [t["name"] for t in tl])}

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def stop(self, timeout=6.0):
        p, self.proc = self.proc, None
        if p is not None and p.poll() is None:
            try:
                p.stdin.write(b"q")                     # ffmpeg's own clean end: the last segment is closed
                p.stdin.flush()
            except OSError:
                pass
            try:
                p.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                try:
                    p.send_signal(signal.SIGINT)
                    p.wait(timeout=min(3.0, timeout))
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait(timeout=3)
            except OSError:
                pass
        if p is not None and p.stdin:
            try:
                p.stdin.close()
            except OSError:
                pass
        for pump in self.pumps:
            pump.stop()
        self.pumps = []

    def set_muted(self, name, muted):
        for p in self.pumps:
            if p.track["name"] == name:
                p.muted = muted

    def info(self):
        d = {"backend": self.name, "pid": self.proc.pid if self.proc else None}
        d.update(self.plan or {})
        return d

    def last_error(self):
        try:
            with open(self.log, encoding="utf-8", errors="replace") as f:
                lines = [ln.strip() for ln in f.read().splitlines()[1:] if ln.strip()]
            return lines[-1] if lines else ""
        except OSError:
            return ""


BACKENDS = {"ffmpeg": FfmpegBackend, "gsr": gsr.GsrBackend}


# ---------------------------------------------------------------- the engine
class Engine:
    def __init__(self, display=None, env=None):
        self.env = os.environ if env is None else env
        self.display = display or self.env.get("DISPLAY", "")
        self.lock = threading.RLock()
        self.cfg = settings.store()
        self.ring = ring.Ring(ring.ram_dir(self.env))
        self.backend = None
        self.replay_on = False
        self.rec = None                  # {'start', 'index', 'next', 'parts', 'out', 'game', 'bytes'}
        self.busy = {}                   # out path -> what (saving / finishing)
        self.holds = {}                  # out path -> lowest segment index a save still needs
        self.finishing = []              # recordings waiting for their last segment
        self.spawner = Spawner()
        self.pending = []                # gsr saves on their way: {'kind', 'out', 'game', 't', 'seconds'}
        self.files_q = queue.Queue()     # (path, kind) from gsr's reader thread: it never takes the lock
        self.stop_when_idle = False
        self.stop_deadline = None        # replay off right after a save: stop the capture by then at the latest
        self.unneeded_since = None       # watchdog: a capture nobody needs
        self.fast = False                # SIGTERM: leave within 3 s
        self.last_replay_change = 0.0
        self.mic_muted = settings.mic_muted(self.env)
        self.game = None                 # {'pid', 'name'}: the game the replay runs for (game mode)
        self.focus_dirty = True          # the window in front changed (focus watch) or not looked at yet
        self.focus_watch = None
        self.front_game = False          # a game window is in front right now
        self.no_game_since = None        # monotonic time since no game is in front (reminder)
        self.warned = False
        self.applies_later = False
        self.events = collections.deque(maxlen=50)
        self.seq = 0
        self.crashes = []
        self.last_error = ""
        self.last_saved = None
        self.idle_since = time.monotonic()
        self.capture_since = None
        self.quit_flag = threading.Event()
        self.wake = threading.Event()
        self.first_run = True
        self._last_state_json = None
        self._last_state_path = None
        self.effective_replay_seconds = None
        self.replay_capped = False

    def _effective_replay_seconds(self, s=None):
        return plan.capped_replay_seconds(s or self.s(), self.env)

    # ---- settings
    def s(self):
        return settings.complete(self.cfg.data)

    def apply_setting(self, key, value):
        with self.lock:
            self.cfg.set(key, value)
            if key == "mic_gain_db" and self.is_gsr() and self.backend.set_gain(value):
                pass                              # gpu-screen-recorder: the node's volume, at once
            elif key in CAPTURE_KEYS and self.backend and self.backend.alive():
                self.applies_later = True        # never cut a running replay: used from the next capture start
            self._write_state()
        from . import stats
        stats.sync([key])                        # the Performance overlay's block in MangoHud.conf

    # ---- events
    def event(self, kind, text, **extra):
        self.seq += 1
        e = {"seq": self.seq, "kind": kind, "text": text, "time": time.time()}
        e.update(extra)
        self.events.append(e)
        self._write_state()
        return e

    def events_after(self, seq):
        return [e for e in self.events if e["seq"] > seq]

    # ---- capture run
    def _needed(self):
        return self.rec is not None or (self.replay_on and self._replay_wants_capture())

    def _replay_wants_capture(self):
        return self.s()["replay_mode"] == "always" or self.game is not None

    def mic_wanted(self, s=None):
        """Is the microphone track wanted now? Recordings: the mic setting. The replay alone:
        never / always / only while a game runs (the mic is never opened on an idle desktop)."""
        s = s or self.s()
        if not s["mic"]:
            return False
        if self.rec is not None:
            return True
        return s["replay_mic"] == "always" or (s["replay_mic"] == "game" and self.game is not None)

    def mic_open(self):
        return bool(self.backend and self.backend.alive() and "mic" in ((self.backend.plan or {}).get("tracks") or []))

    def watch_focus(self):
        """Start the event-driven focus watch (the daemon; tests on the hidden screen too)."""
        from . import focuswatch
        w = focuswatch.FocusWatch(self.display, self._focus_changed)
        if w.start():
            self.focus_watch = w

    def _focus_changed(self):
        self.focus_dirty = True
        self.wake.set()

    def check_game(self):
        """Follow the game: armed replay + a game in front -> capture; the game quits -> stop and
        release the microphone. Looks at the window only when the focus changed (or every tick
        without a focus watch); a game's process is checked through /proc (no program started)."""
        if self.focus_dirty or self.focus_watch is None:
            self.focus_dirty = False
            g = games.focused_game(self.display, self.env) if self.display else None
            self.front_game = g is not None
            self.no_game_since = None if g else (self.no_game_since or time.monotonic())
            if g:
                self.warned = False
            if g and (self.game is None or self.game["pid"] != g["pid"]) and self.replay_on:
                had = self.game
                self.game = g
                if self.s()["replay_mode"] == "game" or had is None:
                    self.event("replay", "%s \u00b7 instant replay running" % g["name"], game=g["name"])
        if self.game and not games.alive(self.game["pid"]):
            name = self.game["name"]
            self.game = None
            self.event("replay", "%s closed \u00b7 instant replay paused, microphone free" % name)

    def reminder(self):
        """Replay on and no game in front for a long time: ask once whether to turn it off."""
        if (self.replay_on and not self.warned and self.no_game_since is not None and self.backend is not None
                and time.monotonic() - self.no_game_since > IDLE_WARN):
            self.warned = True
            self.event("reminder", "Instant replay is still on%s \u00b7 click to turn it off" %
                       (" (microphone in use)" if self.mic_open() else ""), action="replay_off")

    def _start_capture(self):
        why = gate.gate(self.env)
        if why:
            raise RuntimeError(why)
        if not self.display:
            raise RuntimeError("no screen (DISPLAY is not set)")
        size = plan.screen_size(self.display, self.env)
        if not size:
            raise RuntimeError("cannot read the size of screen %s" % self.display)
        if self.first_run:
            self.ring.prepare(clear=True)
            self.first_run = False
        else:
            self.ring.prepare(clear=False)
        self.ring.refresh()
        self.ring.restart_list()
        s = self.s()
        eff_secs, was_capped, _cap = self._effective_replay_seconds(s)
        self.effective_replay_seconds = eff_secs
        self.replay_capped = was_capped
        s = dict(s, mic=self.mic_wanted(s), mic_muted=self.mic_muted)
        if backend_choice(s, self.env) == "gsr":
            b = gsr.GsrBackend(self.spawner, lambda path, kind: self.files_q.put((path, kind)))
            try:
                incoming = os.path.join(settings.clips_root(s, self.env), ".nfua-overlay-incoming")
                b.start(s, self.display, size, incoming, eff_secs,
                        os.path.join(state_dir(), "capture.log"))
                self.backend = b
                self.applies_later = False
            except Exception as e:                       # noqa: BLE001
                if s.get("backend") == "gsr":
                    raise
                self.event("warning", "gpu-screen-recorder did not start (%s); the whole screen is recorded "
                                      "instead" % e)
                b = None
            if b is not None:
                self.capture_since = time.monotonic()
                return
        b = BACKENDS["ffmpeg"](self.spawner)
        b.start(s, self.ring, self.display, size, self.ring.next_number())
        self.backend = b
        self.capture_since = time.monotonic()
        self.applies_later = False
        if self.mic_muted:
            self._mute(True)

    def _stop_capture(self, timeout=None):
        """Stop the capture program and everything it started (gpu-screen-recorder: also the
        microphone loopback), every time; a program that does not stop is killed."""
        b, self.backend = self.backend, None
        if b:
            try:
                if timeout is not None:
                    b.stop(timeout=timeout)
                else:
                    b.stop()
            except TypeError:
                b.stop()
            except Exception:                            # noqa: BLE001
                pass
            self.ring.refresh()
        self.capture_since = None
        self.unneeded_since = None
        self.stop_deadline = None
        self.stop_when_idle = False
        self.effective_replay_seconds = None
        self.replay_capped = False

    def _restart_capture(self, why):
        self._stop_capture()
        try:
            self._start_capture()
        except Exception as e:                           # noqa: BLE001
            self._fail("The capture did not start again (%s): %s" % (why, e))

    def _fail(self, text):
        self.last_error = text
        self.replay_on = False
        if self.rec:
            self._finish_record(reason="error")
        self._stop_capture()
        self.event("error", text)

    def titles(self):
        return list((self.backend.plan or {}).get("titles", [])) if self.backend is not None else []

    def is_gsr(self):
        return isinstance(self.backend, gsr.GsrBackend)

    def _mute(self, muted):
        if self.backend is not None:
            self.backend.set_muted("mic", muted)

    # ---- gpu-screen-recorder: files it saved
    def _gsr_file(self, path, kind):
        """A file gpu-screen-recorder saved (its reader thread): give it the game name and track
        titles (copy without re-encoding) and file it under <clips>/<game>/."""
        with self.lock:
            item = next((p for p in self.pending if p["kind"] == kind), None)
            if item:
                self.pending.remove(item)
            else:                                        # saved without us asking (its own stop): still file it
                g = games.current(self.display, self.env)["name"]
                item = {"kind": kind, "game": g, "t": time.time(), "seconds": None,
                        "out": self._clip_path(g, kind)}
            titles = self.titles()
            s_now = self.s()
            container = s_now["container"]
            min_free = s_now["min_free_gb"] * 1e9
        out = item["out"]
        try:
            os.makedirs(os.path.dirname(out), exist_ok=True)
            ext = os.path.splitext(path)[1].lstrip(".").lower()
            same_ext = ext == container.lower()
            need_copy = True
            if same_ext and (not titles or (container == "mkv" and ring.mkv_set_titles_inplace(path, titles))
                             or ring.titles_match(path, titles, ffmpeg=plan.ffmpeg_bin(self.env))):
                shutil.move(path, out)
                ok, res, need_copy = True, out, False
            elif same_ext:
                try:
                    fsize = os.path.getsize(path)
                    if shutil.disk_usage(os.path.dirname(out)).free < fsize + min_free:
                        shutil.move(path, out)
                        ok, res, need_copy = True, out, False
                except OSError:
                    pass
            if need_copy:
                ok, res = ring.join([path], out, container, ffmpeg=plan.ffmpeg_bin(self.env),
                                    workdir=os.path.dirname(path), titles=titles)
                if ok and os.path.exists(path):
                    os.unlink(path)
                elif not ok:                                 # keep gsr's own file, just move it
                    shutil.move(path, out)
                    ok = True
        except OSError as e:
            ok, res = False, str(e)
        with self.lock:
            self.busy.pop(out, None)
            if ok:
                self.last_saved = out
                self._remember(out)
                if kind == "replay":
                    secs = item.get("seconds")
                    self.event("saved", "Replay saved%s \u00b7 %s" % (" (%s)" % mmss(secs) if secs else "",
                                                                    os.path.basename(out)),
                               path=out, game=item["game"], seconds=secs)
                else:
                    took = item.get("took") or (time.time() - item["t"])
                    self.event("recorded", "Recording stopped \u00b7 saved %s \u00b7 %s" % (mmss(took), os.path.basename(out)),
                               path=out, game=item["game"], seconds=round(took, 1))
            else:
                self.last_error = "Saving failed: %s (the file stays in %s)" % (res, os.path.dirname(path))
                self.event("error", self.last_error)
            if not self._needed() and not self.pending:
                self.stop_when_idle = True
                self.wake.set()

    def _remember(self, path):
        """The last clip, also after the daemon has gone (`--hotkey open_last`)."""
        try:
            with open(os.path.join(state_dir(), "last-clip"), "w", encoding="utf-8") as f:
                f.write(path)
        except OSError:
            pass

    def _clip_path(self, game, kind, t=None):
        s = self.s()
        folder = os.path.join(settings.clips_root(s, self.env), game)
        return _unique(os.path.join(folder, "%s %s%s.%s" % (game, stamp(t), " replay" if kind == "replay" else "",
                                                             s["container"])))

    # ---- commands
    def replay(self, how):
        with self.lock:
            if how == "toggle" and time.monotonic() - self.last_replay_change < 0.5:
                return {"replay": self.replay_on, "ignored": "pressed again within 0.5 s"}
            on = (not self.replay_on) if how == "toggle" else how == "on"
            if on == self.replay_on:
                return {"replay": on}
            self.last_replay_change = time.monotonic()
            if on:
                self.replay_on = True
                self.warned = False
                self.focus_dirty = True
                self.check_game()
                if not self._replay_wants_capture():
                    eff_secs, was_capped, _cap = self._effective_replay_seconds()
                    self.event("replay", "Instant replay ON \u00b7 starts when a game is in front" + self.mic_note())
                    self.wake.set()
                    return {"replay": True, "waiting": True,
                            "effective_replay_seconds": eff_secs, "replay_capped": was_capped}
                if not (self.backend and self.backend.alive()):
                    try:
                        self._start_capture()
                    except Exception as e:               # noqa: BLE001
                        self.replay_on = False
                        self.last_error = str(e)
                        self.event("error", "Instant replay did not start: %s" % e)
                        raise
                eff_secs = self.effective_replay_seconds or self._effective_replay_seconds()[0]
                cap_note = " (5%% RAM cap)" if self.replay_capped else ""
                self.event("replay", "Instant replay ON \u00b7 keeping the last %s%s%s" %
                           (length_text(eff_secs), cap_note, self.mic_note()))
            else:
                self.replay_on = False
                self.game = None
                if self.is_gsr():
                    if not self.rec:
                        young = [p for p in self.pending if p["kind"] == "replay" and time.time() - p["t"] < 3]
                        if young:                        # a save asked for just now gets 3 s to land
                            self.stop_deadline = time.monotonic() + 3
                        else:
                            self._stop_capture()
                elif not self.rec:
                    self._stop_capture()
                    for r in list(self.finishing):
                        self.finishing.remove(r)
                        self._take_rest(r)
                    self._clear_ring()
                self.event("replay", "Instant replay OFF")
            self.wake.set()
            res = {"replay": self.replay_on}
            if self.replay_on:
                res["effective_replay_seconds"] = self.effective_replay_seconds or self._effective_replay_seconds()[0]
                res["replay_capped"] = self.replay_capped
            return res

    def _clear_ring(self):
        if not self.holds:
            self.ring.prepare(clear=True)

    def save(self, seconds=None):
        """Save the replay (the newest `seconds`, default the whole ring) in the background."""
        with self.lock:
            if not (self.backend and self.backend.alive()) or not self.replay_on:
                raise RuntimeError("instant replay is off")
            s = self.s()
            if self.is_gsr():
                g = games.current(self.display, self.env)["name"]
                out = self._clip_path(g, "replay")
                want = float(seconds) if seconds else None
                if not self.backend.save(want):
                    raise RuntimeError("gpu-screen-recorder is not running")
                self.pending.append({"kind": "replay", "out": out, "game": g, "t": time.time(), "seconds": want})
                self.busy[out] = "saving"
                return {"saving": out, "seconds": want, "game": g, "backend": "gsr"}
            eff_secs = self.effective_replay_seconds or self._effective_replay_seconds(s)[0]
            seconds = float(seconds or eff_secs)
            self.ring.refresh()
            idx = self.ring.pick(seconds)
            cur = self.ring.current()
            if not idx and not cur:
                raise RuntimeError("nothing captured yet")
            game = games.current(self.display, self.env)
            folder = os.path.join(settings.clips_root(s, self.env), game["name"])
            out = os.path.join(folder, "%s %s replay.%s" % (game["name"], stamp(), s["container"]))
            out = _unique(out)
            parts = [self.ring.done[i][0] for i in idx]
            if cur:
                part = os.path.join(self.ring.dir, "partial-%d.ts" % self.seq)
                if ring.copy_partial(cur[1], part):
                    parts.append(part)
            self.holds[out] = idx[0] if idx else (cur[0] if cur else 0)
            self.busy[out] = "saving"
            secs = sum(self.ring.done[i][1] for i in idx)
            titles = self.titles()
        threading.Thread(target=self._save_worker, args=(parts, out, folder, s["container"], game["name"], secs, titles),
                         name="save", daemon=True).start()
        return {"saving": out, "seconds": round(secs, 1), "game": game["name"]}

    def _save_worker(self, parts, out, folder, container, game, secs, titles):
        try:
            os.makedirs(folder, exist_ok=True)
            ok, res = ring.join(parts, out, container, ffmpeg=plan.ffmpeg_bin(self.env), workdir=self.ring.dir,
                                titles=titles)
        except OSError as e:
            ok, res = False, str(e)
        with self.lock:
            self.holds.pop(out, None)
            self.busy.pop(out, None)
            for p in parts:
                if os.path.basename(p).startswith("partial-"):
                    try:
                        os.unlink(p)
                    except OSError:
                        pass
            if ok:
                self.last_saved = out
                self._remember(out)
                self.event("saved", "Replay saved (%s) \u00b7 %s" % (mmss(secs), os.path.basename(out)), path=out,
                           game=game, seconds=round(secs, 1))
            else:
                self.last_error = "Saving the replay failed: %s" % res
                self.event("error", self.last_error)

    def record(self, how):
        with self.lock:
            want = (self.rec is None) if how == "toggle" else how == "start"
            if want == (self.rec is not None):
                return {"recording": want, "file": self.rec["out"] if self.rec else None}
            if not want:
                out = self.rec["out"]
                if not self.rec.get("gsr"):
                    self.event("record", "Recording stopped \u00b7 saving %s" % mmss(time.time() - self.rec["start"]))
                if self.rec.get("gsr"):
                    r, self.rec = self.rec, None
                    self.busy[out] = "finishing"
                    self.pending.append({"kind": "recording", "out": out, "game": r["game"], "t": r["start"],
                                         "took": time.time() - r["start"]})
                    if not self.backend.toggle_record(want=False):
                        self.pending.pop()
                        self.busy.pop(out, None)
                        raise RuntimeError("gpu-screen-recorder is not running")
                    self.event("record", "Recording stopped \u00b7 saving %s" % mmss(time.time() - r["start"]))
                    return {"recording": False, "file": out}
                self._finish_record()
                return {"recording": False, "file": out}
            s = self.s()
            game = games.current(self.display, self.env)
            folder = os.path.join(settings.clips_root(s, self.env), game["name"])
            os.makedirs(folder, exist_ok=True)
            free = shutil.disk_usage(folder).free
            if free < s["min_free_gb"] * 1e9:
                raise RuntimeError("only %.1f GB free in %s" % (free / 1e9, folder))
            if self.backend and self.backend.alive() and s["mic"] and not self.mic_open():
                self._stop_capture()                     # the recording wants the microphone track
            if not (self.backend and self.backend.alive()):
                self.rec = {"start": time.time(), "placeholder": True}    # mic_wanted() counts the recording
                try:
                    self._start_capture()
                finally:
                    self.rec = None
            if self.is_gsr():
                t = time.time()
                out = self._clip_path(game["name"], "recording", t)
                if not self.backend.toggle_record(want=True):
                    raise RuntimeError("gpu-screen-recorder did not start the recording (see capture.log)")
                self.rec = {"start": t, "out": out, "game": game["name"], "bytes": 0, "gsr": True}
                self.event("record", "Recording started \u00b7 %s%s" % (game["name"], self.mic_note()), file=out)
                self.wake.set()
                return {"recording": True, "file": out}
            self.ring.refresh()
            cur = self.ring.current()
            first = cur[0] if cur else self.ring.next_number()
            t = time.time()
            out = _unique(os.path.join(folder, "%s %s.%s" % (game["name"], stamp(t), s["container"])))
            parts = os.path.join(folder, ".nfua-overlay-rec-%d-%d" % (os.getpid(), int(t)))
            os.makedirs(parts, mode=0o700)
            self.rec = {"start": t, "index": first, "next": first, "parts": parts, "out": out,
                        "game": game["name"], "bytes": 0, "files": [], "titles": self.titles()}
            self.event("record", "Recording started \u00b7 %s%s" % (game["name"], self.mic_note()), file=out)
            self.wake.set()
            return {"recording": True, "file": out}

    def _copy_parts(self, r, upto=None):
        """Copy finished segments of the recording (up to index `upto`) into its parts folder."""
        self.ring.refresh()
        for i in sorted(self.ring.done):
            if i < r["next"] or (upto is not None and i > upto):
                continue
            src = self.ring.done[i][0]
            dst = os.path.join(r["parts"], "%08d.ts" % i)
            shutil.copyfile(src, dst)
            r["files"].append(dst)
            r["bytes"] += os.path.getsize(dst)
            r["next"] = i + 1

    def _finish_record(self, reason="stop"):
        """End the recording. The segment being written when it ends is still taken: with the
        replay on, the recording is joined once that segment is finished (at most 2 s later);
        otherwise the capture is stopped cleanly first (ffmpeg closes the segment)."""
        r, self.rec = self.rec, None
        if r is None:
            return
        r["ended"] = time.time()
        cur = self.ring.current()
        r["stop_at"] = cur[0] if cur else r["next"] - 1
        r["reason"] = reason
        self.busy[r["out"]] = "finishing"
        if reason in ("error", "disk full"):
            self._join_record(r)
        elif self.replay_on and reason != "quit" and self.backend and self.backend.alive():
            self.finishing.append(r)                   # tick() joins it when stop_at is finished
        else:
            self._stop_capture()
            self._take_rest(r)
            if not self.replay_on:
                self._clear_ring()

    def _take_rest(self, r):
        try:
            self._copy_parts(r, upto=r["stop_at"])
            last = r["stop_at"]
            if r["next"] <= last:                       # its last segment was not closed: take what is there
                for i, path in self.ring.files():
                    if i == last:
                        dst = os.path.join(r["parts"], "%08d.ts" % i)
                        if ring.copy_partial(path, dst):
                            r["files"].append(dst)
                            r["next"] = i + 1
        except OSError as e:
            self.last_error = "Recording: %s" % e
        self._join_record(r)

    def _join_record(self, r):
        threading.Thread(target=self._record_worker, args=(r, r.get("reason", "stop")), name="record-join",
                         daemon=True).start()

    def _record_worker(self, r, reason):
        ok, res = ring.join(sorted(r["files"]), r["out"], self.s()["container"], ffmpeg=plan.ffmpeg_bin(self.env),
                            workdir=r["parts"], titles=r.get("titles"))
        with self.lock:
            self.busy.pop(r["out"], None)
            if ok:
                for p in r["files"]:
                    try:
                        os.unlink(p)
                    except OSError:
                        pass
                try:
                    os.rmdir(r["parts"])
                except OSError:
                    pass
                self.last_saved = r["out"]
                self._remember(r["out"])
                took = (r.get("ended") or time.time()) - r["start"]
                self.event("recorded", "Recording stopped \u00b7 saved %s \u00b7 %s" % (mmss(took), os.path.basename(r["out"])),
                           path=r["out"], game=r["game"], seconds=round(took, 1), reason=reason)
            else:
                self.last_error = "The recording could not be joined (%s); its pieces are kept in %s" % (res, r["parts"])
                self.event("error", self.last_error)

    def mic(self, how):
        """The microphone switch: runtime state (its own file, never settings.json), a toast that
        says the new state, the sign shows MIC / MIC OFF."""
        with self.lock:
            new = (not self.mic_muted) if how == "toggle" else how == "mute"
            self.mic_muted = new
            settings.set_mic_muted(new, self.env)
            self._mute(new)
            if self.is_gsr() and not self.backend.mute_supported() and new:
                self.event("mic", "Microphone OFF from the next capture (no microphone node now)", muted=new)
            else:
                self.event("mic", "Microphone OFF" if new else "Microphone ON", muted=new)
            return {"mic_muted": new}

    def mic_note(self):
        """' · mic off' when the microphone would be recorded but is switched off."""
        s = self.s()
        return " \u00b7 mic off" if s["mic"] and self.mic_muted else ""

    # ---- clean-up of old clips (off by default)
    def cleanup(self, now=None):
        days = self.s()["cleanup_days"]
        if not days or gate.gate(self.env):
            return 0
        from . import storage
        gone = storage.trash(storage.old(days, settings.clips_root(self.s(), self.env), now))
        if gone:
            self.event("cleanup", "%d old clip%s moved to the Trash" % (gone, "" if gone == 1 else "s"))
        return gone

    # ---- the loop
    def _drain_files(self, fast=False):
        """File gpu-screen-recorder's saved files (outside the lock: the remux runs in a thread;
        `fast`: a plain move, for a quick exit)."""
        while True:
            try:
                path, kind = self.files_q.get_nowait()
            except queue.Empty:
                return
            if fast:
                self._gsr_move(path, kind)
            else:
                threading.Thread(target=self._gsr_file, args=(path, kind), name="gsr-file", daemon=True).start()

    def _gsr_move(self, path, kind):
        with self.lock:
            item = next((p for p in self.pending if p["kind"] == kind), None)
            if item:
                self.pending.remove(item)
            out = item["out"] if item else self._clip_path(games.current(self.display, self.env)["name"], kind)
            self.busy.pop(out, None)
        try:
            os.makedirs(os.path.dirname(out), exist_ok=True)
            shutil.move(path, out)
            self._remember(out)
        except OSError:
            pass

    def _watchdog(self):
        """Nothing may capture (or hold the microphone) while neither the replay nor a recording
        needs it: after 2 s such a capture is stopped and the stop is logged."""
        now = time.monotonic()
        alive = self.backend is not None and self.backend.alive()
        if not alive or self._needed():
            self.unneeded_since = None
            if self.backend is None and self.pending and self.files_q.empty():
                for p in list(self.pending):              # gsr is gone: no file can come any more
                    self.pending.remove(p)
                    self.busy.pop(p["out"], None)
                    self.event("error", "Not saved: %s" % ("the replay" if p["kind"] == "replay" else "the recording"))
            return
        if self.stop_deadline and now < self.stop_deadline and self.pending:
            return
        if self.unneeded_since is None:
            self.unneeded_since = now
            if not self.stop_deadline:
                return
        if self.stop_deadline or now - self.unneeded_since >= 2:
            planned = bool(self.stop_deadline)
            self._stop_capture()
            if not planned:
                sys.stderr.write("nfua-overlay: watchdog stopped a capture nobody needed\n")
                self.event("warning", "The capture was still running with the replay off: stopped "
                                      "(the microphone is free)")

    def tick(self):
        self._drain_files()
        now = time.monotonic()
        if now - getattr(self, "_cleaned", -1e9) > 3600:
            self._cleaned = now
            try:
                self.cleanup()
            except OSError:
                pass
        with self.lock:
            if self.backend is not None and not self.backend.alive():
                why = self.backend.last_error() if hasattr(self.backend, "last_error") else ""
                now = time.monotonic()
                self.crashes = [c for c in self.crashes if now - c < RESTART_WINDOW] + [now]
                self._stop_capture()
                if len(self.crashes) > RESTART_LIMIT:
                    self._fail("The capture stopped %d times in a minute: %s" % (len(self.crashes), why or "?"))
                elif self._needed():
                    self.event("warning", "The capture stopped (%s); started again" % (why or "?"))
                    try:
                        self._start_capture()
                    except Exception as e:               # noqa: BLE001
                        self._fail("The capture did not start again: %s" % e)
            if self.replay_on or self.game:
                self.check_game()
                if self.replay_on and self._replay_wants_capture() and self.backend is None and not self.last_error:
                    try:
                        self._start_capture()
                    except Exception as e:               # noqa: BLE001
                        self._fail("Instant replay did not start: %s" % e)
                elif self.backend is not None and not self._needed() and not self.pending and not self.stop_deadline:
                    self._stop_capture()                 # the game quit: stop, release the microphone
                elif (self.backend is not None and self.rec is None and not self.pending
                      and self.mic_open() != self.mic_wanted()):
                    self._stop_capture()                 # the microphone is (no longer) wanted: start again
                    try:
                        self._start_capture()
                    except Exception as e:               # noqa: BLE001
                        self._fail("Instant replay did not start again: %s" % e)
                self.reminder()
            self._watchdog()
            if self.is_gsr() or (self.backend is None and self.pending):
                now = time.time()
                for p in [p for p in self.pending if now - p["t"] > PENDING_LIMIT]:
                    self.pending.remove(p)
                    self.busy.pop(p["out"], None)
                    self.last_error = "gpu-screen-recorder did not save the %s" % (
                        "replay" if p["kind"] == "replay" else "recording")
                    self.event("error", self.last_error)
                if self.rec and shutil.disk_usage(os.path.dirname(self.rec["out"]) if os.path.isdir(
                        os.path.dirname(self.rec["out"])) else "/").free < self.s()["min_free_gb"] * 1e9:
                    self.record("stop")
                    self.last_error = "Recording stopped: the disk is almost full"
                    self.event("error", self.last_error)
                if self.stop_when_idle and not self._needed() and not self.pending:
                    self.stop_when_idle = False
                    self._stop_capture()
                if self._needed() or self.busy or self.pending:
                    self.idle_since = time.monotonic()
                self._write_state()
                return
            self.ring.refresh()
            if self.rec:
                try:
                    self._copy_parts(self.rec)
                    folder = os.path.dirname(self.rec["out"])
                    if shutil.disk_usage(folder).free < self.s()["min_free_gb"] * 1e9:
                        self.last_error = "Recording stopped: the disk is almost full"
                        self._finish_record(reason="disk full")
                        self.event("error", self.last_error)
                except OSError as e:
                    self.last_error = "Recording stopped: %s" % e
                    self._finish_record(reason="error")
                    self.event("error", self.last_error)
            for r in list(self.finishing):
                try:
                    self._copy_parts(r, upto=r["stop_at"])
                except OSError as e:
                    self.last_error = "Recording: %s" % e
                    r["next"] = r["stop_at"] + 1
                if r["next"] > r["stop_at"] or not (self.backend and self.backend.alive()):
                    self.finishing.remove(r)
                    self._join_record(r)
            protect = [self.rec["next"]] if self.rec else []
            protect += [r["next"] for r in self.finishing]
            protect += list(self.holds.values())
            eff_secs = self.effective_replay_seconds or self._effective_replay_seconds()[0]
            keep = eff_secs if self.replay_on else 0
            self.ring.prune(keep + plan.SEGMENT_SECONDS, protect_from=min(protect) if protect else None)
            if self._needed() or self.busy or self.finishing:
                self.idle_since = time.monotonic()
            self._write_state()

    # ---- status
    def status(self):
        if not self.lock.acquire(timeout=0.5):          # busy stopping a capture: answer at once anyway
            return {"replay": self.replay_on, "recording": self.rec is not None, "capturing": False,
                    "busy": dict(self.busy), "stopping": self.quit_flag.is_set(), "seq": self.seq,
                    "last_saved": self.last_saved, "last_error": self.last_error, "note": "busy"}
        try:
            return self._status()
        finally:
            self.lock.release()

    def _status(self):
        s = self.s()
        eff_secs, was_capped, cap_bytes = self._effective_replay_seconds(s)
        eff_secs = self.effective_replay_seconds or eff_secs
        eff_ring_bytes = int(plan.bytes_per_second(s) * (eff_secs + plan.SEGMENT_SECONDS))
        st = {"replay": self.replay_on, "recording": self.rec is not None,
              "capturing": bool(self.backend and self.backend.alive()),
              "mic_muted": self.mic_muted, "display": self.display,
              "ring_seconds": round(self._gsr_ring_seconds() if self.is_gsr() else self.ring.seconds(), 1),
              "ring_bytes": int(eff_ring_bytes * min(1.0, self._gsr_ring_seconds() / max(1, eff_secs)))
              if self.is_gsr() else self.ring.bytes(), "backend": self.backend.name if self.backend else None,
              "backend_choice": backend_choice(s, self.env), "gpu": _gpu_summary(self.env), "applies_later": self.applies_later,
              "game": self.game["name"] if self.game else None, "mic_open": self.mic_open(),
              "waiting": bool(self.replay_on and not self._replay_wants_capture()), "replay_mode": s["replay_mode"],
              "effective_replay_seconds": eff_secs, "replay_capped": bool(self.replay_capped or was_capped),
              "replay_ram_cap_bytes": cap_bytes,
              "hotkeys_enabled": bool(s.get("hotkeys_enabled", False)),
              "ring_dir": self.ring.dir, "busy": dict(self.busy), "last_saved": self.last_saved,
              "last_error": self.last_error, "seq": self.seq, "stopping": self.quit_flag.is_set()}
        if self.rec:
            st["record"] = {"file": self.rec["out"], "since": self.rec["start"], "game": self.rec["game"],
                            "bytes": self.rec["bytes"], "seconds": round(time.time() - self.rec["start"], 1)}
        if self.backend:
            st["capture"] = self.backend.info()
        return st

    def _gsr_ring_seconds(self):
        if not self.capture_since or not self.replay_on:
            return 0.0
        eff_secs = self.effective_replay_seconds or self._effective_replay_seconds()[0]
        return min(time.monotonic() - self.capture_since, eff_secs)

    def _write_state(self):
        """$XDG_RUNTIME_DIR/nfua/overlay/state.json for readers (status dot, taskbar).
        Writes only when the serialized state actually changed (zero steady-state writes/min)."""
        try:
            d = paths.runtime_dir(SHORT, create=True)
            p = os.path.join(d, "state.json")
            s = self.s()
            data = {"replay": self.replay_on, "recording": self.rec is not None,
                    "capturing": bool(self.backend and self.backend.alive()), "mic_open": self.mic_open(),
                    "rec_since": self.rec["start"] if self.rec else 0,
                    "replay_seconds": s["replay_seconds"],
                    "hotkeys_enabled": bool(s.get("hotkeys_enabled", False)),
                    "mic_muted": self.mic_muted, "pid": os.getpid(), "seq": self.seq,
                    "event": self.events[-1] if self.events else None}
            payload = json.dumps(data, ensure_ascii=False)
            if payload == self._last_state_json and p == self._last_state_path:
                return
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(payload)
            os.replace(tmp, p)
            self._last_state_json = payload
            self._last_state_path = p
        except OSError:
            pass

    def shutdown(self):
        """Stop everything. After SIGTERM (`self.fast`): within about 3 s, a running recording is
        saved by the capture program itself and moved without the title copy. After QUIT: the
        recording is finished normally (bounded waits)."""
        fast = self.fast
        t0 = time.monotonic()
        got = self.lock.acquire(timeout=1.0 if fast else 10.0)
        try:
            if self.rec and self.rec.get("gsr") and not fast:
                try:
                    self.record("stop")
                except RuntimeError:
                    self.rec = None
        finally:
            if got:
                self.lock.release()
        end = time.monotonic() + (0 if fast else 10)
        while self.pending and time.monotonic() < end:
            self._drain_files()
            time.sleep(0.1)
        got = self.lock.acquire(timeout=1.0 if fast else 10.0)
        try:
            if self.rec and not self.rec.get("gsr"):
                if fast:
                    self.rec = None
                else:
                    self._finish_record(reason="quit")
            self.rec = None
            self._stop_capture(timeout=1.5 if fast else None)
            if not fast:
                for r in list(self.finishing):
                    self.finishing.remove(r)
                    self._take_rest(r)
            self.replay_on = False
        finally:
            if got:
                self.lock.release()
        self._drain_files(fast=True if fast else False)
        end = time.monotonic() + (max(0.0, 3.0 - (time.monotonic() - t0)) if fast else 60)
        while (self.busy or self.pending) and time.monotonic() < end:
            self._drain_files(fast=fast)
            time.sleep(0.05)
        if not self.holds:
            self.ring.remove_all()
        try:
            os.unlink(os.path.join(paths.runtime_dir(SHORT), "state.json"))
        except OSError:
            pass
        self._last_state_json = None
        self._last_state_path = None
        if not fast:
            self.spawner.close()


def _unique(path):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 2
    while os.path.exists("%s (%d)%s" % (base, n, ext)):
        n += 1
    return "%s (%d)%s" % (base, n, ext)


# ---------------------------------------------------------------- the socket
def handler_for(eng):
    def handle(line, pid):
        verb, _, rest = line.strip().partition(" ")
        changing = verb in ("REPLAY", "SAVE", "RECORD", "MIC", "SET", "SETMANY", "DO", "QUIT")
        if changing:
            why = gate.peer_gate(pid)
            if why:
                return "ERR " + why
            if eng.quit_flag.is_set() and verb != "QUIT":
                return "ERR the overlay is stopping (a recording is being saved)"
        try:
            if verb == "REPLAY" and rest in ("on", "off", "toggle"):
                return "OK " + json.dumps(eng.replay(rest))
            if verb == "SAVE":
                return "OK " + json.dumps(eng.save(float(rest) if rest.strip() else None))
            if verb == "RECORD" and rest in ("start", "stop", "toggle"):
                return "OK " + json.dumps(eng.record(rest))
            if verb == "MIC" and rest in ("mute", "unmute", "toggle"):
                return "OK " + json.dumps(eng.mic(rest))
            if verb == "TESTBREAK" and gate.in_harness():   # tests only: the old bug's state (replay off, capture left)
                with eng.lock:
                    eng.replay_on = False
                return "OK {}"
            if verb == "EVENTS":
                return "OK " + json.dumps(eng.events_after(int(rest or 0)))
            if verb == "QUIT":
                return "OK", eng.quit_flag.set
        except (RuntimeError, ValueError, OSError) as e:
            return "ERR %s" % str(e).replace("\n", " ")
        r = cli.serve_hook(line, settings.KEYS, settings=lambda: eng.cfg.data, apply=eng.apply_setting,
                           state=eng.status, pid=os.getpid())
        if r is not None:
            return r
        if verb == "PING":
            return None
        return "ERR unknown command %r" % verb
    return handle


def idle_limit(env=None):
    env = os.environ if env is None else env
    try:
        return float(env.get("NFUA_OVERLAY_IDLE_EXIT", "30"))
    except ValueError:
        return 30.0


def serve(first=None):
    """Run the daemon (blocks). `first`: a line to run at once (e.g. 'REPLAY on')."""
    import faulthandler
    faulthandler.register(signal.SIGUSR1, all_threads=True)      # thread dump into daemon.log
    lk = instance.lock(APP + "-daemon")
    if lk is None:
        return 0
    sock = instance.socket_path(APP)
    eng = Engine()
    srv = instance.SelectLineServer(sock, handler_for(eng))
    if not srv.listen():
        return 0
    srv.start_thread()
    def on_signal(*_a):
        eng.fast = True                  # a signal: leave quickly, take every child down
        eng.quit_flag.set()
        eng.wake.set()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, on_signal)
    eng.watch_focus()
    if first:
        r = handler_for(eng)(first, os.getpid())
        if isinstance(r, str) and r.startswith("ERR"):
            eng.event("error", r[4:])
    limit = idle_limit()
    try:
        while not eng.quit_flag.is_set():
            eng.tick()
            if (not eng._needed() and not eng.replay_on and not eng.busy and not eng.pending and eng.backend is None
                    and time.monotonic() - eng.idle_since > limit):
                break
            busy = eng._needed() or eng.busy or eng.pending or eng.backend is not None or eng.game is not None
            eng.wake.wait(0.5 if busy else 2.0)
            eng.wake.clear()
    finally:
        eng.quit_flag.set()
        eng.shutdown()              # the socket still answers STATUS ("stopping") meanwhile
        srv.stop()
    return 0
