"""Convert video files for DaVinci Resolve (R8): fast Audio-Only PCM fix and Full DNxHR SQ + PCM.

Non-destructive: never overwrites source files or pre-existing destinations; encodes to a private
O_CREAT|O_EXCL|O_NOFOLLOW temp `.mov` in the target directory and atomically finalizes with
`core.rename_noreplace` (advancing `(2)/(3)...` on collision), refusing symlinked `Resolve Ready/`
folders. Live per-file progress via `ffmpeg -progress pipe:1` against cancellable `ffprobe`
duration, with race-free cancellation + SIGKILL escalation and safe QThread lifecycle handling.
"""
import errno
import os
import pwd
import re
import secrets
import shutil
import subprocess
import threading

import core
import exwire
import look

from PyQt6.QtCore import QThread, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
)

VIDEO_EXT = frozenset({"mp4", "mkv", "mov", "webm", "avi", "ts"})
RESOLVE_BIN = "/opt/resolve/bin/resolve"
MODES = ("audio", "full")
MENU_MODES = ("auto", "always", "off")

_TIME_RE = re.compile(r"^(\d+):(\d+):(\d+(?:\.\d+)?)$")
_DETACHED_WORKERS = set()


def resolve_available(bin_path=None):
    """True when DaVinci Resolve is installed at RESOLVE_BIN (or $NFUA_RESOLVE_BIN)."""
    p = bin_path if bin_path is not None else (os.environ.get("NFUA_RESOLVE_BIN") or RESOLVE_BIN)
    return bool(p) and os.path.isfile(p)


def menu_enabled(cfg, bin_path=None):
    """Whether the right-click 'Convert for DaVinci Resolve...' action should be offered."""
    mode = str((cfg or {}).get("resolve_convert_menu", "auto") or "auto").strip().lower()
    if mode == "off":
        return False
    if mode == "always":
        return True
    return resolve_available(bin_path)


def is_video_file(path):
    """True when PATH is an existing regular file with a supported Resolve input extension."""
    if not path or not os.path.isfile(path):
        return False
    base = os.path.basename(path)
    dot = base.rfind(".")
    return dot > 0 and base[dot + 1:].lower() in VIDEO_EXT


def find_ffmpeg():
    """Return the ffmpeg executable path (respecting $NFUA_RESOLVE_FFMPEG for tests), or None."""
    env = os.environ.get("NFUA_RESOLVE_FFMPEG")
    if env is not None:
        return env if env and os.path.isfile(env) and os.access(env, os.X_OK) else None
    return shutil.which("ffmpeg")


def find_ffprobe():
    """Return the ffprobe executable path (respecting $NFUA_RESOLVE_FFPROBE for tests), or None."""
    env = os.environ.get("NFUA_RESOLVE_FFPROBE")
    if env is not None:
        return env if env and os.path.isfile(env) and os.access(env, os.X_OK) else None
    return shutil.which("ffprobe")


def _path_within(root, target):
    """True when canonical TARGET is strictly inside canonical ROOT."""
    try:
        r = os.path.realpath(root)
        t = os.path.realpath(target)
        return os.path.commonpath([r, t]) == r and t != r
    except (OSError, ValueError):
        return False


def automation_problem(paths=None, environ=None):
    """Return a refusal reason when automation blocks converting PATHS, or '' when allowed.

    Fail-closed on any exception. Inside an agent session, refuses any target path outside both
    FENCE and a throwaway sandbox HOME distinct from the user's real HOME (matching
    `core._automation_blocks_chmod`).
    """
    env = os.environ if environ is None else environ
    try:
        from nfua_common import automation
        in_auto = bool(automation.in_environ(env))
        if env.get("NFUA_RESOLVE_ENFORCE_GATE") == "1" and in_auto:
            return "Video conversion is disabled in automated sessions."
        why = automation.session_problem(env)
        if why:
            return why
        if in_auto:
            try:
                real_home = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
            except KeyError:
                return "Video conversion refused: cannot verify user home folder."
            cur_home = os.path.realpath(env.get("HOME") or os.path.expanduser("~"))
            fence = exwire.env("FENCE") if environ is None else env.get("NFUA_EXPLORER_FENCE")
            if paths:
                for p in paths:
                    p_real = os.path.realpath(p)
                    in_fence = bool(fence and _path_within(fence, p_real))
                    in_sandbox_home = bool(cur_home != real_home and _path_within(cur_home, p_real))
                    if not (in_fence or in_sandbox_home):
                        return (
                            "Video conversion is disabled in automated sessions for paths outside the sandbox."
                        )
            elif not fence and cur_home == real_home:
                return "Video conversion is disabled in automated sessions."
        return ""
    except Exception:
        return "Video conversion refused: automation gate unavailable."


def output_path_for(src, mode="audio", subfolder=False, reserved=None):
    """Compute a non-destructive, collision-safe `.mov` destination path for SRC.

    Never returns SRC itself and never collides with existing files or paths in RESERVED.
    """
    if mode not in MODES:
        raise ValueError("unknown conversion mode: %r" % (mode,))
    src_abs = os.path.abspath(src)
    src_real = os.path.realpath(src_abs)
    folder = os.path.dirname(src_abs)
    stem = os.path.splitext(os.path.basename(src_abs))[0]
    out_dir = os.path.join(folder, "Resolve Ready") if subfolder else folder
    suffix = "_resolve_audio" if mode == "audio" else "_resolve"
    base = stem + suffix
    res = reserved if reserved is not None else set()

    def _taken(candidate):
        if candidate in res:
            return True
        if os.path.lexists(candidate):
            return True
        try:
            if os.path.realpath(candidate) == src_real:
                return True
        except OSError:
            pass
        return False

    cand = os.path.join(out_dir, base + ".mov")
    n = 2
    while _taken(cand):
        cand = os.path.join(out_dir, "%s (%d).mov" % (base, n))
        n += 1
    res.add(cand)
    return cand


def plan_batch(paths, mode="audio", subfolder=False):
    """Return [(src, dest), ...] with guaranteed non-colliding, non-destructive output paths."""
    reserved = set()
    return [(p, output_path_for(p, mode=mode, subfolder=subfolder, reserved=reserved)) for p in paths]


def build_ffmpeg_args(src, dest, mode="audio", ffmpeg_bin=None):
    """Build the ffmpeg argv list for the selected DaVinci Resolve conversion mode.

    Normalizes SRC and DEST with `os.path.abspath` (never starts with '-') and scopes
    `-protocol_whitelist file` to the input so hostile names like `-clip.mp4` or `a:b.mp4`
    cannot inject options or protocols while `-progress pipe:1` continues to work.
    """
    ff = ffmpeg_bin or find_ffmpeg() or "ffmpeg"
    src_abs = os.path.abspath(src)
    dest_abs = os.path.abspath(dest)
    if mode == "audio":
        return [
            ff, "-y", "-nostdin",
            "-protocol_whitelist", "file",
            "-i", src_abs,
            "-map", "0:v?", "-map", "0:a?",
            "-c:v", "copy", "-c:a", "pcm_s16le",
            "-progress", "pipe:1", "-nostats",
            dest_abs,
        ]
    if mode == "full":
        return [
            ff, "-y", "-nostdin",
            "-protocol_whitelist", "file",
            "-i", src_abs,
            "-map", "0:v?", "-map", "0:a?",
            "-c:v", "dnxhd", "-profile:v", "dnxhr_sq", "-pix_fmt", "yuv422p",
            "-c:a", "pcm_s16le",
            "-progress", "pipe:1", "-nostats",
            dest_abs,
        ]
    raise ValueError("unknown conversion mode: %r" % (mode,))


def build_ffprobe_args(src, ffprobe_bin=None):
    """Build the ffprobe argv list with normalized absolute path after `--`."""
    fp = ffprobe_bin or find_ffprobe() or "ffprobe"
    return [
        fp, "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        "--", os.path.abspath(src),
    ]


def probe_duration_us(src, ffprobe_bin=None):
    """Return media duration in microseconds using ffprobe, or 0 if unavailable."""
    fp = ffprobe_bin or find_ffprobe()
    if not fp or not src:
        return 0
    try:
        r = subprocess.run(
            build_ffprobe_args(src, ffprobe_bin=fp),
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10,
        )
        if r.returncode != 0:
            return 0
        lines = (r.stdout or "").strip().splitlines()
        if not lines:
            return 0
        val = float(lines[0])
        if val > 0:
            return int(round(val * 1_000_000))
    except Exception:
        pass
    return 0


def parse_progress_line(line):
    """Parse one line from `ffmpeg -progress pipe:1`.

    Returns ("time_us", int), ("progress", str), or None.
    """
    if not line or "=" not in line:
        return None
    key, _, val = line.strip().partition("=")
    val = val.strip()
    if key in ("out_time_us", "out_time_ms"):
        try:
            n = int(val)
            if n >= 0:
                return ("time_us", n)
        except ValueError:
            return None
    elif key == "out_time":
        m = _TIME_RE.match(val)
        if m:
            hrs, mins, secs = int(m.group(1)), int(m.group(2)), float(m.group(3))
            return ("time_us", int(round((hrs * 3600 + mins * 60 + secs) * 1_000_000)))
    elif key == "progress":
        return ("progress", val)
    return None


def _safe_remove_partial(src, path):
    """Delete an incomplete temp/output file PATH, strictly refusing if it resolves to SRC."""
    if not path:
        return
    try:
        if os.path.realpath(path) == os.path.realpath(src):
            return
    except OSError:
        return
    try:
        if os.path.lexists(path):
            os.unlink(path)
    except OSError:
        pass


def _reserve_temp_mov(out_dir):
    """Atomically reserve a private `.mov` temp file in OUT_DIR via O_CREAT|O_EXCL|O_NOFOLLOW."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    for _ in range(32):
        name = ".nfua-resolve-%d-%s.mov" % (os.getpid(), secrets.token_hex(6))
        tmp = os.path.join(out_dir, name)
        try:
            fd = os.open(tmp, flags, 0o600)
            os.close(fd)
            return tmp
        except FileExistsError:
            continue
    raise OSError(errno.EEXIST, "Could not reserve temporary output file")


def _finalize_atomic(tmp_path, src, mode, subfolder, preferred_dest):
    """Atomically rename TMP_PATH to a non-colliding final destination using RENAME_NOREPLACE."""
    if os.path.islink(tmp_path):
        raise OSError(errno.ELOOP, "Refusing to finalize symlinked temporary output")
    src_real = os.path.realpath(src)
    tried = set()
    cand = preferred_dest
    for _ in range(1000):
        if os.path.realpath(cand) != src_real:
            try:
                core.rename_noreplace(tmp_path, cand)
                return cand
            except FileExistsError:
                pass
        tried.add(cand)
        cand = output_path_for(src, mode=mode, subfolder=subfolder, reserved=tried)
    raise OSError(errno.EEXIST, "Could not allocate a unique destination filename")


def _kill_with_escalation(proc, grace=1.5):
    """Terminate PROC cleanly, escalating to SIGKILL if it does not exit within GRACE seconds."""
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
    except OSError:
        return
    try:
        proc.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
            proc.wait(timeout=1.0)
        except Exception:
            pass


class ResolveConvertWorker(QThread):
    """Sequential background ffmpeg conversion worker with live progress and safe cancellation."""

    fileStarted = pyqtSignal(int, int, str, str)           # idx (1-based), total, src, dest
    progressChanged = pyqtSignal(int, int, int, int, str)  # idx, total, file_pct (-1=indet), overall_pct, status
    finishedAll = pyqtSignal(dict)

    def __init__(self, paths, mode="audio", subfolder=False, ffmpeg_bin=None, ffprobe_bin=None, parent=None):
        super().__init__(parent)
        self.paths = list(paths)
        self.mode = mode
        self.subfolder = bool(subfolder)
        self.ffmpeg_bin = ffmpeg_bin
        self.ffprobe_bin = ffprobe_bin
        self._cancel = threading.Event()
        self._proc_lock = threading.Lock()
        self._proc = None

    def cancel(self):
        """Signal cancellation and terminate + SIGKILL-escalate any active ffprobe/ffmpeg process."""
        self._cancel.set()
        with self._proc_lock:
            proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
            # Escalate to SIGKILL in a daemon watchdog so stalled/SIGTERM-ignoring ffmpeg unblocks stdout
            threading.Thread(
                target=_kill_with_escalation, args=(proc, 1.5), daemon=True, name="nfx-resolve-kill"
            ).start()

    def _spawn_tracked(self, args, **popen_kw):
        """Spawn subprocess under _proc_lock so cancel() can never race past _proc assignment."""
        with self._proc_lock:
            if self._cancel.is_set():
                return None
            proc = subprocess.Popen(args, **popen_kw)
            self._proc = proc
            return proc

    def _clear_tracked(self, proc):
        with self._proc_lock:
            if self._proc is proc:
                self._proc = None

    def _probe_duration_cancellable(self, src, ffprobe_bin):
        """Cancellable ffprobe duration probe tracked in self._proc."""
        if not ffprobe_bin or not src or self._cancel.is_set():
            return 0
        proc = None
        try:
            proc = self._spawn_tracked(
                build_ffprobe_args(src, ffprobe_bin=ffprobe_bin),
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, errors="replace",
            )
            if proc is None:
                return 0
            try:
                out, _err = proc.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                _kill_with_escalation(proc, 0.5)
                return 0
            if self._cancel.is_set() or proc.returncode != 0:
                return 0
            lines = (out or "").strip().splitlines()
            if not lines:
                return 0
            val = float(lines[0])
            return int(round(val * 1_000_000)) if val > 0 else 0
        except Exception:
            return 0
        finally:
            if proc is not None:
                self._clear_tracked(proc)

    def run(self):
        why = automation_problem(paths=self.paths)
        if why:
            self.finishedAll.emit({
                "ok": False, "cancelled": False, "completed": [],
                "failed": [(self.paths[0] if self.paths else "", why)],
                "error": why,
            })
            return

        ff = self.ffmpeg_bin or find_ffmpeg()
        if not ff:
            err = "FFmpeg is not installed. Install the ffmpeg package and try again."
            self.finishedAll.emit({
                "ok": False, "cancelled": False, "completed": [],
                "failed": [(self.paths[0] if self.paths else "", err)],
                "error": err,
            })
            return

        fp = self.ffprobe_bin or find_ffprobe()
        plan = plan_batch(self.paths, mode=self.mode, subfolder=self.subfolder)
        total = len(plan)
        completed = []
        failed = []
        created_dirs = []

        for idx, (src, dest) in enumerate(plan, 1):
            if self._cancel.is_set():
                break
            self.fileStarted.emit(idx, total, src, dest)
            out_dir = os.path.dirname(dest)

            # Refuse symlinked Resolve Ready/ directory (TOCTOU / symlink escape guard)
            if self.subfolder:
                if os.path.islink(out_dir):
                    failed.append((src, "Refusing to write into symlinked 'Resolve Ready' folder."))
                    continue
                if os.path.lexists(out_dir) and not os.path.isdir(out_dir):
                    failed.append((src, "'Resolve Ready' already exists and is not a folder."))
                    continue
                if not os.path.isdir(out_dir):
                    try:
                        os.mkdir(out_dir)
                        created_dirs.append(out_dir)
                    except FileExistsError:
                        if os.path.islink(out_dir) or not os.path.isdir(out_dir):
                            failed.append((src, "Refusing to write into symlinked 'Resolve Ready' folder."))
                            continue
                    except OSError as ex:
                        failed.append((src, str(ex)))
                        continue

            dur_us = self._probe_duration_cancellable(src, fp)
            if self._cancel.is_set():
                break

            base_overall = int(((idx - 1) / max(total, 1)) * 100)
            self.progressChanged.emit(
                idx, total, 0 if dur_us > 0 else -1, base_overall,
                "Converting file %d of %d: %s" % (idx, total, os.path.basename(src)),
            )

            try:
                tmp_dest = _reserve_temp_mov(out_dir)
            except OSError as ex:
                failed.append((src, str(ex)))
                continue

            args = build_ffmpeg_args(src, tmp_dest, mode=self.mode, ffmpeg_bin=ff)
            stderr_lines = []
            proc = None
            try:
                proc = self._spawn_tracked(
                    args, stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    text=True, errors="replace", bufsize=1,
                )
            except OSError as ex:
                _safe_remove_partial(src, tmp_dest)
                failed.append((src, str(ex)))
                continue

            if proc is None:
                _safe_remove_partial(src, tmp_dest)
                break

            def _drain_stderr(stream, bucket):
                try:
                    for ln in stream:
                        s = ln.strip()
                        if s:
                            bucket.append(s)
                            if len(bucket) > 40:
                                del bucket[:20]
                except Exception:
                    pass

            t_err = threading.Thread(target=_drain_stderr, args=(proc.stderr, stderr_lines), daemon=True)
            t_err.start()

            try:
                assert proc.stdout is not None
                for raw in proc.stdout:
                    if self._cancel.is_set():
                        _kill_with_escalation(proc, 1.5)
                        break
                    parsed = parse_progress_line(raw)
                    if not parsed:
                        continue
                    kind, val = parsed
                    if kind == "time_us" and dur_us > 0:
                        frac = min(max(val / float(dur_us), 0.0), 1.0)
                        fpct = int(round(frac * 100))
                        opct = int(round(((idx - 1) + frac) / max(total, 1) * 100))
                        self.progressChanged.emit(
                            idx, total, fpct, opct,
                            "Converting file %d of %d: %s (%d%%)" % (idx, total, os.path.basename(src), fpct),
                        )
                    elif kind == "progress" and val == "end":
                        opct = int(round((idx / max(total, 1)) * 100))
                        self.progressChanged.emit(
                            idx, total, 100, opct,
                            "Finished file %d of %d: %s" % (idx, total, os.path.basename(src)),
                        )
            finally:
                if self._cancel.is_set():
                    _kill_with_escalation(proc, 1.5)
                try:
                    proc.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    _kill_with_escalation(proc, 0.5)
                t_err.join(timeout=1.0)
                self._clear_tracked(proc)

            if self._cancel.is_set():
                _safe_remove_partial(src, tmp_dest)
                break

            if proc.returncode == 0 and os.path.isfile(tmp_dest) and not os.path.islink(tmp_dest):
                try:
                    final_dest = _finalize_atomic(tmp_dest, src, self.mode, self.subfolder, dest)
                    completed.append((src, final_dest))
                    opct = int(round((idx / max(total, 1)) * 100))
                    self.progressChanged.emit(
                        idx, total, 100, opct,
                        "Converted %d of %d: %s" % (idx, total, os.path.basename(final_dest)),
                    )
                except OSError as ex:
                    _safe_remove_partial(src, tmp_dest)
                    failed.append((src, str(ex)))
            else:
                _safe_remove_partial(src, tmp_dest)
                msg = stderr_lines[-1] if stderr_lines else ("ffmpeg failed (exit code %s)" % proc.returncode)
                failed.append((src, msg))

        cancelled = self._cancel.is_set()
        if cancelled and not completed:
            for d in reversed(created_dirs):
                try:
                    if os.path.isdir(d) and not os.path.islink(d) and not os.listdir(d):
                        os.rmdir(d)
                except OSError:
                    pass

        self.finishedAll.emit({
            "ok": not cancelled and not failed and bool(completed),
            "cancelled": cancelled,
            "completed": completed,
            "failed": failed,
            "error": failed[0][1] if failed else None,
        })


class ResolveConvertDialog(QDialog):
    """Native dialog to convert video files for DaVinci Resolve with live progress and Cancel."""

    def __init__(self, paths, parent=None, ffmpeg_bin=None, ffprobe_bin=None):
        super().__init__(parent)
        self.paths = [p for p in (paths or []) if p]
        self.ffmpeg_bin = ffmpeg_bin
        self.ffprobe_bin = ffprobe_bin
        self.worker = None
        self.outputs = []
        self.last_result = None

        self.setWindowTitle("Convert for DaVinci Resolve")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumWidth(480)
        self.setMaximumWidth(620)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)

        if len(self.paths) == 1:
            hdr_text = "Source: %s" % os.path.basename(self.paths[0])
        else:
            hdr_text = "Source: %d video files selected" % len(self.paths)
        self.src_lbl = QLabel(hdr_text)
        self.src_lbl.setWordWrap(True)
        lay.addWidget(self.src_lbl)

        mode_box = QFrame()
        mode_lay = QVBoxLayout(mode_box)
        mode_lay.setContentsMargins(10, 8, 10, 8)
        mode_lay.setSpacing(6)
        look.styled(mode_box, "QFrame{background:%(field)s;border:1px solid %(border)s;}")

        self.mode_group = QButtonGroup(self)
        self.rb_audio = QRadioButton("Audio-Only Fix (Fast, ~2 s)")
        self.rb_audio.setChecked(True)
        self.audio_desc = QLabel(
            "Lossless video stream copy + uncompressed PCM audio (.mov). "
            "Fixes silent AAC/Opus audio without re-encoding video."
        )
        self.audio_desc.setWordWrap(True)
        self.audio_desc.setContentsMargins(20, 0, 0, 4)
        look.styled(self.audio_desc, "color:%(note)s;border:none;background:transparent;")

        self.rb_full = QRadioButton("Full Resolve Free Ready (Video + Audio)")
        self.full_desc = QLabel(
            "Converts to native DNxHR SQ + uncompressed PCM (.mov) for smooth timeline "
            "scrubbing in DaVinci Resolve Free."
        )
        self.full_desc.setWordWrap(True)
        self.full_desc.setContentsMargins(20, 0, 0, 0)
        look.styled(self.full_desc, "color:%(note)s;border:none;background:transparent;")

        self.mode_group.addButton(self.rb_audio, 0)
        self.mode_group.addButton(self.rb_full, 1)
        mode_lay.addWidget(self.rb_audio)
        mode_lay.addWidget(self.audio_desc)
        mode_lay.addWidget(self.rb_full)
        mode_lay.addWidget(self.full_desc)
        lay.addWidget(mode_box)

        self.chk_subfolder = QCheckBox('Save converted files in a "Resolve Ready" subfolder')
        self.chk_subfolder.setChecked(False)
        lay.addWidget(self.chk_subfolder)

        self.dest_preview = QLabel("")
        self.dest_preview.setWordWrap(True)
        look.styled(self.dest_preview, "color:%(dim)s;")
        lay.addWidget(self.dest_preview)

        self.progress_wrap = QFrame()
        pl = QVBoxLayout(self.progress_wrap)
        pl.setContentsMargins(0, 4, 0, 0)
        pl.setSpacing(5)
        self.status_lbl = QLabel("")
        self.status_lbl.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(True)
        pl.addWidget(self.status_lbl)
        pl.addWidget(self.bar)
        self.progress_wrap.hide()
        lay.addWidget(self.progress_wrap)

        self.err_lbl = QLabel("")
        self.err_lbl.setWordWrap(True)
        look.styled(self.err_lbl, "color:%(warn_note)s;")
        self.err_lbl.hide()
        lay.addWidget(self.err_lbl)

        bot = QHBoxLayout()
        bot.addStretch(1)
        self.btn_convert = QPushButton("Convert")
        self.btn_convert.setDefault(True)
        self.btn_cancel = QPushButton("Cancel")
        bot.addWidget(self.btn_convert)
        bot.addWidget(self.btn_cancel)
        lay.addLayout(bot)

        self.rb_audio.toggled.connect(self._update_preview)
        self.rb_full.toggled.connect(self._update_preview)
        self.chk_subfolder.toggled.connect(self._update_preview)
        self.btn_convert.clicked.connect(self.start_conversion)
        self.btn_cancel.clicked.connect(self._on_cancel)

        self._update_preview()
        self._check_prereqs()

    def selected_mode(self):
        return "audio" if self.rb_audio.isChecked() else "full"

    def _check_prereqs(self):
        ff = self.ffmpeg_bin or find_ffmpeg()
        if not ff:
            self.err_lbl.setText(
                "FFmpeg was not found. Install the ffmpeg package to convert videos for DaVinci Resolve."
            )
            self.err_lbl.show()
            self.btn_convert.setEnabled(False)
            return False
        why = automation_problem(paths=self.paths)
        if why:
            self.err_lbl.setText(why)
            self.err_lbl.show()
            self.btn_convert.setEnabled(False)
            return False
        return True

    def _update_preview(self):
        if not self.paths:
            self.dest_preview.setText("")
            return
        mode = self.selected_mode()
        sub = self.chk_subfolder.isChecked()
        first_dest = output_path_for(self.paths[0], mode=mode, subfolder=sub)
        if len(self.paths) == 1:
            self.dest_preview.setText("Output: %s" % first_dest)
        else:
            self.dest_preview.setText(
                "First output: %s (+ %d more; originals are never modified)"
                % (first_dest, len(self.paths) - 1)
            )

    def _set_controls_enabled(self, enabled):
        self.rb_audio.setEnabled(enabled)
        self.rb_full.setEnabled(enabled)
        self.chk_subfolder.setEnabled(enabled)
        self.btn_convert.setEnabled(enabled)

    def start_conversion(self):
        if self.worker is not None and self.worker.isRunning():
            return
        if not self.paths:
            return
        if not self._check_prereqs():
            return
        self.err_lbl.hide()
        self.err_lbl.setText("")
        self._set_controls_enabled(False)
        self.progress_wrap.show()
        self.status_lbl.setText("Preparing conversion...")
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.btn_cancel.setText("Cancel")

        self.worker = ResolveConvertWorker(
            self.paths,
            mode=self.selected_mode(),
            subfolder=self.chk_subfolder.isChecked(),
            ffmpeg_bin=self.ffmpeg_bin,
            ffprobe_bin=self.ffprobe_bin,
            parent=self,
        )
        self.worker.fileStarted.connect(self._on_file_started)
        self.worker.progressChanged.connect(self._on_progress)
        self.worker.finishedAll.connect(self._on_finished)
        self.worker.start()

    def _on_file_started(self, idx, total, src, _dest):
        self.status_lbl.setText("Converting file %d of %d: %s" % (idx, total, os.path.basename(src)))

    def _on_progress(self, _idx, _total, file_pct, overall_pct, status):
        self.status_lbl.setText(status)
        if file_pct < 0:
            self.bar.setRange(0, 0)
        else:
            if self.bar.maximum() == 0:
                self.bar.setRange(0, 100)
            self.bar.setValue(overall_pct if len(self.paths) > 1 else file_pct)

    def _on_finished(self, res):
        self.last_result = res
        self.outputs = [dest for _src, dest in res.get("completed", [])]
        if self.bar.maximum() == 0:
            self.bar.setRange(0, 100)
        if res.get("cancelled"):
            self.bar.setValue(0)
            self.status_lbl.setText("Cancelled. Partial output was removed.")
            self._set_controls_enabled(True)
            self.btn_cancel.setText("Close")
            return
        if res.get("ok"):
            self.bar.setValue(100)
            n = len(self.outputs)
            self.status_lbl.setText(
                "Converted %d %s for DaVinci Resolve." % (n, "file" if n == 1 else "files")
            )
            self.accept()
            return
        err = res.get("error") or "Conversion failed."
        self.err_lbl.setText(err)
        self.err_lbl.show()
        self._set_controls_enabled(True)
        self.btn_cancel.setText("Close")

    def _stop_or_detach_worker(self):
        w = self.worker
        if w is None or not w.isRunning():
            return
        w.cancel()
        if w.wait(2500):
            return
        # Still finishing: detach from dialog so Qt never aborts on destruction of a running QThread
        for sig in (w.fileStarted, w.progressChanged, w.finishedAll):
            try:
                sig.disconnect()
            except TypeError:
                pass
        w.setParent(None)
        _DETACHED_WORKERS.add(w)
        w.finished.connect(lambda worker=w: (_DETACHED_WORKERS.discard(worker), worker.deleteLater()))
        self.worker = None

    def _on_cancel(self):
        if self.worker is not None and self.worker.isRunning():
            self.status_lbl.setText("Cancelling...")
            self.btn_cancel.setEnabled(False)
            self._stop_or_detach_worker()
            self.btn_cancel.setEnabled(True)
            self.reject()
            return
        self.reject()

    def reject(self):
        self._stop_or_detach_worker()
        super().reject()
