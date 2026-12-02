"""R8 tests: Right-click 'Convert for DaVinci Resolve...' in File Explorer.

Uses fake ffmpeg / ffprobe scripts and a throwaway sandbox HOME (never real Resolve or real files).
Covers:
- Menu visibility under resolve_convert_menu = auto | always | off + /opt/resolve/bin/resolve presence
- Single & multi-selection video context menu, non-video exclusion, CLI --keys / --set validation
- Exact ffmpeg arguments for Audio-Only Fix (stream copy + pcm_s16le) and Full DNxHR SQ + pcm_s16le
- Non-destructive output naming (<stem>_resolve_audio.mov, <stem>_resolve.mov, collision (2),
  Resolve Ready/ subfolder, never overwrites source)
- Live progress parsing (ffmpeg -progress pipe:1 out_time_us vs ffprobe duration, file i of N)
- Cancel terminates ffmpeg cleanly and deletes the incomplete partial .mov file
- Missing ffmpeg friendly error, automation-gate refusal, Dark/Light theme + 1366x768 fit
- Hidden Xvfb (:100+) real GUI smoke check via nfua_common.testing.hidden
    python3 tests/resolve_convert_test.py     (exit 1 on failure; V=1 prints every check)
"""
import json
import os
import pwd
import shutil
import stat
import subprocess
import sys
import tempfile
import time

REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.environ.get("NFUA_COMMON") or os.path.join(REAL_HOME, "Claude", "nfua-common")
sys.path.insert(0, LIB)
sys.path.insert(0, ROOT)

# Hidden Xvfb inner mode (invoked by the bottom check via nfua_common.testing.hidden)
if "--hidden-inner" in sys.argv:
    from PyQt6.QtWidgets import QApplication
    import core, look, resolve_convert as RC
    app = QApplication([])
    core.init_async()
    v = sys.argv[sys.argv.index("--hidden-inner") + 1]
    look.apply("dark", app)
    dlg = RC.ResolveConvertDialog([v])
    dlg.show()
    app.processEvents()
    sz_dark = (dlg.width(), dlg.height())
    pm_dark = dlg.grab().toImage()
    look.apply("light", app)
    app.processEvents()
    pm_light = dlg.grab().toImage()
    dlg.close()
    assert sz_dark[0] <= 1366 and sz_dark[1] <= 768, sz_dark
    assert not pm_dark.isNull() and pm_dark != pm_light
    print("HIDDEN_R8_OK", sz_dark, flush=True)
    sys.exit(0)

from nfua_common.testing import offscreen, hidden  # noqa: E402
SB = offscreen.setup(app="nfua-explorer", scale="1", sandbox=True)
H = os.environ["HOME"]
os.makedirs(H + "/.config/nfua/explorer", exist_ok=True)
os.makedirs(H + "/.local/share", exist_ok=True)
os.makedirs(H + "/.cache", exist_ok=True)
VID_DIR = os.path.join(H, "videos")
os.makedirs(VID_DIR, exist_ok=True)
BIN_DIR = os.path.join(SB, "bin")
os.makedirs(BIN_DIR, exist_ok=True)
CFGF = os.path.join(SB, "cfg.json")
json.dump({"pins": [VID_DIR], "view": "details"}, open(CFGF, "w"))
os.environ.update(
    XDG_CONFIG_HOME=H + "/.config",
    XDG_DATA_HOME=H + "/.local/share",
    XDG_CACHE_HOME=H + "/.cache",
    NFUA_EXPLORER_CONFIG=CFGF,
    NFUA_EXPLORER_SERVER=os.path.join(SB, "server.sock"),
    NFUA_EXPLORER_FENCE=VID_DIR,
)

from PyQt6.QtCore import QPoint  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMenu  # noqa: E402
import core  # noqa: E402
import explorer as X  # noqa: E402
import hooks as HK  # noqa: E402
import look  # noqa: E402
import resolve_convert as RC  # noqa: E402
import widgets as W  # noqa: E402

app = QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(W.STYLE)
core.init_async()
W.THUMB_DIR = os.path.join(SB, "thumbs")

ok = True
count = 0
failed = []


def check(name, cond, detail=""):
    global ok, count
    ok &= bool(cond)
    count += 1
    if not cond:
        failed.append(name)
    if not cond or os.environ.get("V"):
        print("PASS" if cond else "FAIL", name, "" if cond else repr(detail)[:500], flush=True)


def pump(sec=0.2, cond=None):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
        if cond and cond():
            break


def write_script(path, body):
    with open(path, "w", encoding="utf-8") as f:
        f.write("#!/usr/bin/env python3\n" + body)
    os.chmod(path, stat.S_IRWXU)
    return path


# Create sample video and non-video files
v_mp4 = os.path.join(VID_DIR, "clip.mp4")
v_mkv = os.path.join(VID_DIR, "clip.mkv")
v_mov = os.path.join(VID_DIR, "scene.MOV")
v_ts = os.path.join(VID_DIR, "stream.ts")
f_txt = os.path.join(VID_DIR, "notes.txt")
for p, data in ((v_mp4, b"MP4-ORIG-BYTES"), (v_mkv, b"MKV-ORIG-BYTES"),
                (v_mov, b"MOV-ORIG-BYTES"), (v_ts, b"TS-ORIG-BYTES"), (f_txt, b"TEXT")):
    open(p, "wb").write(data)

# Fake Resolve binary
fake_resolve = os.path.join(BIN_DIR, "resolve")
open(fake_resolve, "w").write("#!/bin/sh\n")
os.chmod(fake_resolve, 0o755)

# 1. Extensions, menu_enabled, hooks key validation
check("supported video extensions accepted (.mp4/.mkv/.MOV/.ts)",
      all(RC.is_video_file(p) for p in (v_mp4, v_mkv, v_mov, v_ts)) and not RC.is_video_file(f_txt))
check("menu_enabled auto: True when resolve bin exists, False when missing",
      RC.menu_enabled({"resolve_convert_menu": "auto"}, bin_path=fake_resolve)
      and not RC.menu_enabled({"resolve_convert_menu": "auto"}, bin_path=os.path.join(BIN_DIR, "nope")))
check("menu_enabled always: True even without resolve bin",
      RC.menu_enabled({"resolve_convert_menu": "always"}, bin_path=os.path.join(BIN_DIR, "nope")))
check("menu_enabled off: False even when resolve bin exists",
      not RC.menu_enabled({"resolve_convert_menu": "off"}, bin_path=fake_resolve))
check("hooks.KEYS has resolve_convert_menu (auto/always/off)",
      "resolve_convert_menu" in HK.KEYS
      and HK.parse("resolve_convert_menu", "auto") == "auto"
      and HK.parse("resolve_convert_menu", "always") == "always"
      and HK.parse("resolve_convert_menu", "off") == "off")
bad_val = False
try:
    HK.parse("resolve_convert_menu", "bogus")
except ValueError:
    bad_val = True
check("hooks.parse rejects invalid resolve_convert_menu value", bad_val)

# 2. Context menu integration in ExplorerWindow
shown_menus = []
_orig_exec = QMenu.exec
QMenu.exec = lambda self, *a: shown_menus.append([act.text() for act in self.actions()])
os.environ["NFUA_RESOLVE_BIN"] = fake_resolve
cfg = core.load_config()
X.__dict__["CFG"] = cfg
w = X.open_window(cfg, ("dir", VID_DIR))
w.resize(1000, 600)
pump(0.6)


def open_ctx_for(paths):
    shown_menus.clear()
    w.select_paths(paths)
    pump(0.05)
    row = w.model.row_of(paths[0])
    rc = w.file_view().visualRect(w.model.index(row, 0))
    w._view_context(w.file_view(), rc.center())
    return shown_menus[-1] if shown_menus else []


m_single = open_ctx_for([v_mp4])
check("context menu: single .mp4 shows Convert for DaVinci Resolve... (auto + resolve present)",
      "Convert for DaVinci Resolve..." in m_single, m_single)

m_multi = open_ctx_for([v_mp4, v_mkv, v_ts])
check("context menu: multi-selection of video files shows Convert for DaVinci Resolve...",
      "Convert for DaVinci Resolve..." in m_multi, m_multi)

m_mixed = open_ctx_for([v_mp4, f_txt])
check("context menu: mixed video + txt selection hides Convert for DaVinci Resolve...",
      "Convert for DaVinci Resolve..." not in m_mixed, m_mixed)

cfg["resolve_convert_menu"] = "off"
m_off = open_ctx_for([v_mp4])
check("context menu: resolve_convert_menu=off hides action",
      "Convert for DaVinci Resolve..." not in m_off, m_off)

os.environ["NFUA_RESOLVE_BIN"] = os.path.join(BIN_DIR, "missing-resolve")
cfg["resolve_convert_menu"] = "auto"
m_auto_missing = open_ctx_for([v_mp4])
check("context menu: resolve_convert_menu=auto without Resolve hides action",
      "Convert for DaVinci Resolve..." not in m_auto_missing, m_auto_missing)

cfg["resolve_convert_menu"] = "always"
m_always = open_ctx_for([v_mp4])
check("context menu: resolve_convert_menu=always shows action even without Resolve binary",
      "Convert for DaVinci Resolve..." in m_always, m_always)

QMenu.exec = _orig_exec
w.close()
pump(0.2)

# 3. Non-destructive naming & ffmpeg argv verification
out_audio = RC.output_path_for(v_mp4, mode="audio", subfolder=False)
out_full = RC.output_path_for(v_mp4, mode="full", subfolder=False)
check("output_path_for default names (_resolve_audio.mov / _resolve.mov)",
      out_audio == os.path.join(VID_DIR, "clip_resolve_audio.mov")
      and out_full == os.path.join(VID_DIR, "clip_resolve.mov"), (out_audio, out_full))

open(out_full, "wb").write(b"EXISTING")
out_full2 = RC.output_path_for(v_mp4, mode="full", subfolder=False)
check("output_path_for collision safety -> ' (2).mov' (never overwrites existing)",
      out_full2 == os.path.join(VID_DIR, "clip_resolve (2).mov"), out_full2)
os.unlink(out_full)

batch_plan = RC.plan_batch([v_mp4, v_mkv], mode="audio", subfolder=False)
check("plan_batch same-stem multi-file produces distinct non-colliding outputs",
      len({d for _s, d in batch_plan}) == 2
      and batch_plan[0][1].endswith("clip_resolve_audio.mov")
      and batch_plan[1][1].endswith("clip_resolve_audio (2).mov"), batch_plan)

out_sub = RC.output_path_for(v_mp4, mode="full", subfolder=True)
check("output_path_for subfolder option -> Resolve Ready/",
      out_sub == os.path.join(VID_DIR, "Resolve Ready", "clip_resolve.mov"), out_sub)

args_audio = RC.build_ffmpeg_args(v_mp4, out_audio, mode="audio", ffmpeg_bin="/fake/ffmpeg")
check("Audio-Only Fix argv: -y -protocol_whitelist file -i <abs> -map 0:v? -map 0:a? -c:v copy -c:a pcm_s16le <out.mov>",
      "-y" in args_audio
      and "-protocol_whitelist" in args_audio
      and args_audio[args_audio.index("-protocol_whitelist") + 1] == "file"
      and args_audio[args_audio.index("-protocol_whitelist") + 2] == "-i"
      and args_audio[args_audio.index("-c:v") + 1] == "copy"
      and args_audio[args_audio.index("-c:a") + 1] == "pcm_s16le"
      and "-map" in args_audio and "0:v?" in args_audio and "0:a?" in args_audio
      and "-progress" in args_audio and "pipe:1" in args_audio and args_audio[-1] == out_audio, args_audio)

args_full = RC.build_ffmpeg_args(v_mp4, out_full, mode="full", ffmpeg_bin="/fake/ffmpeg")
check("Full Resolve Free Ready argv: dnxhd + dnxhr_sq + yuv422p + pcm_s16le",
      args_full[args_full.index("-c:v") + 1] == "dnxhd"
      and args_full[args_full.index("-profile:v") + 1] == "dnxhr_sq"
      and args_full[args_full.index("-pix_fmt") + 1] == "yuv422p"
      and args_full[args_full.index("-c:a") + 1] == "pcm_s16le"
      and args_full[-1] == out_full, args_full)

# P1 #5: Hostile filenames (-clip.mp4, a:b.mp4) normalized to abs paths + -- in ffprobe + -protocol_whitelist file
v_dash = os.path.join(VID_DIR, "-clip.mp4")
v_colon = os.path.join(VID_DIR, "a:b.mp4")
open(v_dash, "wb").write(b"DASH-ORIG")
open(v_colon, "wb").write(b"COLON-ORIG")
cwd_save = os.getcwd()
os.chdir(VID_DIR)
try:
    a_dash = RC.build_ffmpeg_args("-clip.mp4", "-out.mov", mode="audio", ffmpeg_bin="/fake/ffmpeg")
    a_colon = RC.build_ffmpeg_args("a:b.mp4", "x:y.mov", mode="audio", ffmpeg_bin="/fake/ffmpeg")
    p_dash = RC.build_ffprobe_args("-clip.mp4", ffprobe_bin="/fake/ffprobe")
    p_colon = RC.build_ffprobe_args("a:b.mp4", ffprobe_bin="/fake/ffprobe")
finally:
    os.chdir(cwd_save)
check("P1 #5: hostile names (-clip.mp4, a:b.mp4) normalized to abs paths & -- in ffprobe",
      a_dash[a_dash.index("-i") + 1].startswith("/") and a_dash[-1].startswith("/")
      and a_colon[a_colon.index("-i") + 1].startswith("/") and a_colon[-1].startswith("/")
      and p_dash[-2] == "--" and p_dash[-1] == v_dash
      and p_colon[-2] == "--" and p_colon[-1] == v_colon,
      (a_dash, a_colon, p_dash, p_colon))

# 4. Live conversion with fake ffprobe + fake ffmpeg scripts
LOG_FILE = os.path.join(SB, "ffmpeg_calls.jsonl")
fake_ffprobe = write_script(os.path.join(BIN_DIR, "ffprobe"), "print('10.0')\n")
fake_ffmpeg = write_script(os.path.join(BIN_DIR, "ffmpeg"), f"""
import json, sys, time
args = sys.argv[1:]
with open({LOG_FILE!r}, 'a') as lf:
    lf.write(json.dumps(args) + '\\n')
dest = args[-1]
for us in (2500000, 5000000, 10000000):
    print(f'out_time_us={{us}}', flush=True)
    print('progress=continue', flush=True)
    time.sleep(0.02)
with open(dest, 'wb') as out:
    out.write(b'FAKE-MOV:' + ' '.join(args).encode())
print('progress=end', flush=True)
""")

os.environ["NFUA_RESOLVE_FFMPEG"] = fake_ffmpeg
os.environ["NFUA_RESOLVE_FFPROBE"] = fake_ffprobe

# 4a. Audio-Only Fix multi-file conversion via dialog
dlg_a = RC.ResolveConvertDialog([v_mp4, v_mkv], ffmpeg_bin=fake_ffmpeg, ffprobe_bin=fake_ffprobe)
seen_pcts = []
dlg_a.bar.valueChanged.connect(lambda v: seen_pcts.append(v))
dlg_a.start_conversion()
pump(5.0, cond=lambda: dlg_a.last_result is not None)
check("Audio-Only Fix batch conversion succeeds and emits live progress",
      dlg_a.last_result and dlg_a.last_result["ok"] and len(dlg_a.outputs) == 2
      and any(0 < p < 100 for p in seen_pcts) and 100 in seen_pcts,
      (dlg_a.last_result, seen_pcts))
check("Audio-Only Fix created both non-destructive .mov outputs and kept originals untouched",
      all(os.path.isfile(p) for p in dlg_a.outputs)
      and open(v_mp4, "rb").read() == b"MP4-ORIG-BYTES"
      and open(v_mkv, "rb").read() == b"MKV-ORIG-BYTES", dlg_a.outputs)

# 4b. Full DNxHR SQ conversion into Resolve Ready/ subfolder
dlg_f = RC.ResolveConvertDialog([v_mov], ffmpeg_bin=fake_ffmpeg, ffprobe_bin=fake_ffprobe)
dlg_f.rb_full.setChecked(True)
dlg_f.chk_subfolder.setChecked(True)
dlg_f.start_conversion()
pump(5.0, cond=lambda: dlg_f.last_result is not None)
want_sub = os.path.join(VID_DIR, "Resolve Ready", "scene_resolve.mov")
check("Full DNxHR SQ + Resolve Ready/ subfolder creates output cleanly",
      dlg_f.last_result and dlg_f.last_result["ok"]
      and dlg_f.outputs == [want_sub] and os.path.isfile(want_sub),
      (dlg_f.last_result, dlg_f.outputs))
calls = [json.loads(ln) for ln in open(LOG_FILE)]
check("Full mode passed dnxhd / dnxhr_sq / yuv422p / pcm_s16le to ffmpeg (into private temp .mov)",
      len(calls) == 3 and "dnxhd" in calls[2] and "dnxhr_sq" in calls[2] and "yuv422p" in calls[2]
      and os.path.basename(calls[2][-1]).startswith(".nfua-resolve-"),
      calls[-1] if calls else None)

# 4c. P1 #4: Symlinked Resolve Ready/ refused + TOCTOU rename_noreplace protection
sym_dir = os.path.join(VID_DIR, "sym_case")
outside_dir = os.path.join(SB, "outside_target")
os.makedirs(sym_dir, exist_ok=True)
os.makedirs(outside_dir, exist_ok=True)
v_sym = os.path.join(sym_dir, "v.mp4")
open(v_sym, "wb").write(b"SYM-SRC")
os.symlink(outside_dir, os.path.join(sym_dir, "Resolve Ready"))
dlg_sym = RC.ResolveConvertDialog([v_sym], ffmpeg_bin=fake_ffmpeg, ffprobe_bin=fake_ffprobe)
dlg_sym.chk_subfolder.setChecked(True)
dlg_sym.start_conversion()
pump(5.0, cond=lambda: dlg_sym.last_result is not None)
check("P1 #4: symlinked Resolve Ready/ folder is refused (nothing written outside)",
      dlg_sym.last_result and not dlg_sym.last_result["ok"]
      and "symlink" in (dlg_sym.last_result.get("error") or "").lower()
      and not os.listdir(outside_dir),
      (dlg_sym.last_result, os.listdir(outside_dir)))

# TOCTOU race: fake ffmpeg plants a file at planned final dest DURING encode
toctou_dir = os.path.join(VID_DIR, "toctou_case")
os.makedirs(toctou_dir, exist_ok=True)
v_race = os.path.join(toctou_dir, "race.mp4")
open(v_race, "wb").write(b"RACE-SRC")
planned_race = os.path.join(toctou_dir, "race_resolve_audio.mov")
race_ffmpeg = write_script(os.path.join(BIN_DIR, "ffmpeg_race"), f"""
import sys
tmp = sys.argv[-1]
# Plant an existing file at the planned final dest mid-encode (TOCTOU!)
open({planned_race!r}, 'wb').write(b'PLANTED-USER-FILE')
open(tmp, 'wb').write(b'ENCODED-OUTPUT')
print('progress=end', flush=True)
""")
dlg_race = RC.ResolveConvertDialog([v_race], ffmpeg_bin=race_ffmpeg, ffprobe_bin=fake_ffprobe)
dlg_race.start_conversion()
pump(5.0, cond=lambda: dlg_race.last_result is not None)
check("P1 #4: TOCTOU race at final dest never overwrites; atomically advances to (2).mov",
      dlg_race.last_result and dlg_race.last_result["ok"]
      and open(planned_race, "rb").read() == b"PLANTED-USER-FILE"
      and dlg_race.outputs == [os.path.join(toctou_dir, "race_resolve_audio (2).mov")]
      and open(dlg_race.outputs[0], "rb").read() == b"ENCODED-OUTPUT",
      (dlg_race.last_result, dlg_race.outputs))

# 5. Cancellation terminates ffmpeg cleanly (including SIGTERM-ignoring -> SIGKILL!) and deletes partial temp .mov
PID_FILE = os.path.join(SB, "slow_ffmpeg.pid")
TMP_RECORD = os.path.join(SB, "slow_tmp.txt")
slow_ffmpeg = write_script(os.path.join(BIN_DIR, "ffmpeg_slow"), f"""
import os, signal, sys, time
dest = sys.argv[-1]
open({PID_FILE!r}, 'w').write(str(os.getpid()))
open({TMP_RECORD!r}, 'w').write(dest)
with open(dest, 'wb') as f:
    f.write(b'PARTIAL-INCOMPLETE-DATA')
    f.flush()
print('out_time_us=1500000', flush=True)
print('progress=continue', flush=True)
signal.signal(signal.SIGTERM, signal.SIG_IGN)  # ignore SIGTERM -> must escalate to SIGKILL!
for _ in range(400):
    time.sleep(0.05)
""")
dlg_c = RC.ResolveConvertDialog([v_ts], ffmpeg_bin=slow_ffmpeg, ffprobe_bin=fake_ffprobe)
dlg_c.rb_full.setChecked(True)
dlg_c.start_conversion()
pump(3.0, cond=lambda: os.path.isfile(TMP_RECORD) and os.path.isfile(PID_FILE))
tmp_used = open(TMP_RECORD).read().strip() if os.path.isfile(TMP_RECORD) else ""
partial_existed = bool(tmp_used and os.path.isfile(tmp_used))
ff_pid = int(open(PID_FILE).read().strip()) if os.path.isfile(PID_FILE) else 0
dlg_c._on_cancel()
pump(1.0)
pid_alive = False
if ff_pid > 0:
    try:
        os.kill(ff_pid, 0)
        pid_alive = True
    except OSError:
        pid_alive = False
check("P1 #6: Cancel escalates SIGTERM->SIGKILL on stalled ffmpeg and deletes partial temp .mov",
      partial_existed and not pid_alive and not os.path.exists(tmp_used)
      and not os.path.exists(os.path.join(VID_DIR, "stream_resolve.mov"))
      and open(v_ts, "rb").read() == b"TS-ORIG-BYTES",
      (partial_existed, pid_alive, tmp_used, os.path.exists(tmp_used) if tmp_used else None))

# 5b. P1 #6: Cancellable slow ffprobe interrupted immediately on Cancel
PROBE_PID = os.path.join(SB, "slow_probe.pid")
slow_ffprobe = write_script(os.path.join(BIN_DIR, "ffprobe_slow"), f"""
import os, sys, time
open({PROBE_PID!r}, 'w').write(str(os.getpid()))
time.sleep(30)
print('10.0')
""")
dlg_p = RC.ResolveConvertDialog([v_ts], ffmpeg_bin=fake_ffmpeg, ffprobe_bin=slow_ffprobe)
t0 = time.monotonic()
dlg_p.start_conversion()
pump(2.0, cond=lambda: os.path.isfile(PROBE_PID))
dlg_p._on_cancel()
dt_probe = time.monotonic() - t0
check("P1 #6: Cancel interrupts stalled ffprobe immediately (< 4 s)",
      dt_probe < 4.0 and not os.path.exists(os.path.join(VID_DIR, "stream_resolve_audio.mov")),
      dt_probe)

# 6. Missing ffmpeg & fail-closed automation gate (including path outside FENCE / sandbox HOME)
os.environ["NFUA_RESOLVE_FFMPEG"] = ""
dlg_miss = RC.ResolveConvertDialog([v_mp4])
check("missing ffmpeg shows friendly message and disables Convert button",
      not dlg_miss.btn_convert.isEnabled() and "ffmpeg" in dlg_miss.err_lbl.text().lower(),
      (dlg_miss.btn_convert.isEnabled(), dlg_miss.err_lbl.text()))
os.environ["NFUA_RESOLVE_FFMPEG"] = fake_ffmpeg

from nfua_common import automation as _auto  # noqa: E402
marker_key = _auto.prefixes()[0] + "R8_TEST"
outside_vid = os.path.join(SB, "outside_sandbox.mp4")
open(outside_vid, "wb").write(b"OUT")
os.environ[marker_key] = "1"
try:
    # P0 #1: path outside FENCE and sandbox HOME refused even without ENFORCE_GATE!
    why_out = RC.automation_problem(paths=[outside_vid])
    check("P0 #1: automation gate refuses target video outside FENCE and sandbox HOME",
          bool(why_out) and "sandbox" in why_out.lower(), why_out)

    # P0 #1: fail-closed when automation guard raises an exception
    _orig_in_env = _auto.in_environ
    def _boom(*_a, **_k):
        raise RuntimeError("broken guard")
    _auto.in_environ = _boom
    try:
        why_fc = RC.automation_problem(paths=[v_mp4])
        check("P0 #1: automation_problem fails closed on exception",
              bool(why_fc) and "unavailable" in why_fc.lower(), why_fc)
    finally:
        _auto.in_environ = _orig_in_env

    os.environ["NFUA_RESOLVE_ENFORCE_GATE"] = "1"
    dlg_gate = RC.ResolveConvertDialog([v_mp4], ffmpeg_bin=fake_ffmpeg, ffprobe_bin=fake_ffprobe)
    check("automation gate blocks conversion and disables Convert button",
          not dlg_gate.btn_convert.isEnabled() and "automated" in dlg_gate.err_lbl.text().lower(),
          (dlg_gate.btn_convert.isEnabled(), dlg_gate.err_lbl.text()))
finally:
    os.environ.pop(marker_key, None)
    os.environ.pop("NFUA_RESOLVE_ENFORCE_GATE", None)

# 7. Dark / Light theme + 1366x768 fit + hidden Xvfb (:100+) real GUI check
for mode in ("dark", "light"):
    look.apply(mode, app)
    d_fit = RC.ResolveConvertDialog([v_mp4], ffmpeg_bin=fake_ffmpeg, ffprobe_bin=fake_ffprobe)
    d_fit.show()
    pump(0.1)
    check("dialog fits 1366x768 in %s mode" % mode,
          d_fit.width() <= 1366 and d_fit.height() <= 768, (d_fit.width(), d_fit.height()))
    d_fit.close()
look.apply("dark", app)

with hidden.Session(app="nfua-explorer-r8", screen="1366x768", scale="1", wm=False, bus=False) as sess:
    r = subprocess.run(
        [sys.executable, os.path.abspath(__file__), "--hidden-inner", v_mp4],
        env=dict(sess.env, NFUA_RESOLVE_FFMPEG=fake_ffmpeg, NFUA_RESOLVE_FFPROBE=fake_ffprobe),
        capture_output=True, text=True, timeout=30,
    )
    check("hidden Xvfb (:100+) UI smoke test passes",
          r.returncode == 0 and "HIDDEN_R8_OK" in r.stdout, (r.returncode, r.stdout, r.stderr))

shutil.rmtree(SB, ignore_errors=True)
print("resolve_convert_test: %d checks, %d failed%s"
      % (count, len(failed), (": " + "; ".join(failed)) if failed else ""), flush=True)
sys.exit(0 if ok else 1)
