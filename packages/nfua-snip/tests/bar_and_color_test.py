#!/usr/bin/env python3
"""Offscreen unit tests for M-122 #6 (post-capture micro-bar & pin window), M-123 #2 (color formatting),
and M-110 (clean env stripping CLAUDE/ANTIGRAVITY_/AGY_)."""
import os
import shutil
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("DISPLAY", None)
os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
TMP = tempfile.mkdtemp(prefix="snip-bar-test.")
os.environ["SNIP_CONFIG"] = os.path.join(TMP, "settings.json")
os.environ["SNIP_DIR"] = os.path.join(TMP, "shots")
os.environ["SNIP_LOG"] = os.path.join(TMP, "snip.log")
os.environ["SNIP_NO_DAEMON"] = "1"
os.environ["XDG_DATA_HOME"] = os.path.join(TMP, "xdg-data")
os.makedirs(os.environ["XDG_DATA_HOME"], exist_ok=True)
sys.path.insert(0, ROOT)

from PyQt6.QtCore import QRect  # noqa: E402
from PyQt6.QtGui import QColor, QImage  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])
import snip  # noqa: E402
from nfua_common import testing  # noqa: E402

passed = failed = 0


def check(cond, msg, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"PASS {msg}")
    else:
        failed += 1
        print(f"FAIL {msg}" + (f" ({detail})" if detail != "" else ""))


# 1. format_color (#RRGGBB / rgb / hsl)
c_red = QColor(255, 0, 0)
check(snip.format_color(c_red, 0) == "#FF0000", "format_color hex red")
check(snip.format_color(c_red, 1) == "rgb(255, 0, 0)", "format_color rgb red")
check(snip.format_color(c_red, 2) == "hsl(0, 100%, 50%)", "format_color hsl red", snip.format_color(c_red, 2))
c_gray = QColor(128, 128, 128)
check(snip.format_color(c_gray, 2) == "hsl(0, 0%, 50%)", "format_color hsl gray (no -1 hue)", snip.format_color(c_gray, 2))
c_teal = QColor(0, 128, 128)
check(snip.format_color(c_teal, 0) == "#008080", "format_color hex teal")
check(snip.format_color(c_teal, 2) == "hsl(180, 100%, 25%)", "format_color hsl teal", snip.format_color(c_teal, 2))

# 2. _clean_launch_env strips CLAUDE*, ANTIGRAVITY_*, AGY_*
saved = dict(os.environ)
try:
    os.environ["CLAUDECODE"] = "1"
    os.environ["ANTIGRAVITY_AGENT"] = "1"
    os.environ["AGY_TOKEN"] = "x"
    clean = snip._clean_launch_env()
    bad = [k for k in clean if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]
    check(not bad, "_clean_launch_env drops CLAUDE*, ANTIGRAVITY_*, AGY_*", bad)
finally:
    os.environ.clear()
    os.environ.update(saved)

# 3. PostCaptureBar + PinnedWindow + Annotate + missing tesseract graceful fallback
class DummyHost:
    def __init__(self):
        self.wins = set()
        self.ended_calls = 0

    def register_window(self, w):
        self.wins.add(w)

    def unregister_window(self, w):
        self.wins.discard(w)

    def painted(self, s):
        pass

    def ended(self, s):
        self.ended_calls += 1

    def release(self):
        pass

    def delivered(self, s, m):
        pass


host = DummyHost()
sn = snip.Snipper(host)
img = QImage(160, 100, QImage.Format.Format_RGB32)
img.fill(QColor("#112233"))
os.makedirs(os.environ["SNIP_DIR"], exist_ok=True)
shot_path = os.path.join(os.environ["SNIP_DIR"], "Snip_test_1.png")
img.save(shot_path, "PNG")

bar = snip.PostCaptureBar(sn, img, 1.0, shot_path, QRect(50, 50, 160, 100))
app.processEvents()
labels = [b.text() for b in bar._btns]
check(labels[:4] == ["Pin on screen", "Copy text (OCR)", "Annotate", "Show in folder"],
      "PostCaptureBar has all 4 action buttons", labels)
check(bar in host.wins, "PostCaptureBar registered in host active_windows")

# Pin on screen
bar._pin()
app.processEvents()
pins = [w for w in host.wins if isinstance(w, snip.PinnedWindow)]
check(len(pins) == 1, "Pin on screen opens floating always-on-top PinnedWindow", len(pins))
check(bool(pins[0].windowFlags() & pins[0].windowFlags().WindowStaysOnTopHint), "PinnedWindow has WindowStaysOnTopHint")
pins[0].close()
app.processEvents()
check(not any(isinstance(w, snip.PinnedWindow) for w in host.wins), "PinnedWindow unregisters cleanly on close")

# OCR missing binary graceful message (PATH empty)
old_path = os.environ.get("PATH", "")
old_ocr = snip.OCR_LANGS
snip.OCR_LANGS = None
os.environ["PATH"] = TMP
try:
    bar2 = snip.PostCaptureBar(sn, img, 1.0, shot_path, QRect(50, 50, 160, 100))
    bar2._ocr()
    app.processEvents()
    toast_texts = [t.text for t in snip.Toast.LIVE]
    check(any("tesseract" in t.lower() for t in toast_texts),
          "Copy text (OCR) shows graceful message when tesseract missing", toast_texts)
    for t in list(snip.Toast.LIVE):
        t._end()
finally:
    os.environ["PATH"] = old_path
    snip.OCR_LANGS = old_ocr

# Annotate opens Editor
bar3 = snip.PostCaptureBar(sn, img, 1.0, shot_path, QRect(50, 50, 160, 100))
bar3._annotate()
app.processEvents()
check(sn.editor is not None, "Annotate button opens snip Editor")
sn.editor.close()
app.processEvents()

# 4. ocr_langs timeout handling + Snipper.ocr() QTimer watchdog
import subprocess as _sub
old_ocr_langs = snip.OCR_LANGS
snip.OCR_LANGS = None
fake_tess_dir = os.path.join(TMP, "fake-tess")
os.makedirs(fake_tess_dir, exist_ok=True)
fake_tess = os.path.join(fake_tess_dir, "tesseract")
with open(fake_tess, "w") as f:
    f.write('#!/usr/bin/env python3\nimport sys, time\nif "--list-langs" in sys.argv:\n    print("List of available languages (1):\\neng")\nelse:\n    time.sleep(5)\n')
os.chmod(fake_tess, 0o755)
old_run = _sub.run
try:
    def _boom(*a, **kw):
        assert kw.get("timeout") == 5, f"expected timeout=5, got {kw}"
        raise _sub.TimeoutExpired(a[0], 5)
    _sub.run = _boom
    os.environ["PATH"] = fake_tess_dir + ":" + old_path
    check(snip.ocr_langs() == "", "ocr_langs catches TimeoutExpired gracefully and enforces timeout=5")
finally:
    _sub.run = old_run

old_timeout = os.environ.get("SNIP_OCR_TIMEOUT_MS")
try:
    snip.OCR_LANGS = "eng"
    os.environ["PATH"] = fake_tess_dir + ":" + old_path
    os.environ["SNIP_OCR_TIMEOUT_MS"] = "60"
    sn.ocr(img, keep_open=True)
    deadline = __import__("time").monotonic() + 2.0
    while sn.ocr_proc is not None and __import__("time").monotonic() < deadline:
        app.processEvents()
        __import__("time").sleep(0.01)
    app.processEvents()
    toasts = [t.text for t in snip.Toast.LIVE]
    check(sn.ocr_proc is None and any("timed out" in t.lower() for t in toasts),
          "Snipper.ocr watchdog kills hung tesseract and shows timeout toast", (sn.ocr_proc, toasts))
    for t in list(snip.Toast.LIVE):
        t._end()
finally:
    os.environ["PATH"] = old_path
    snip.OCR_LANGS = old_ocr_langs
    if old_timeout is None:
        os.environ.pop("SNIP_OCR_TIMEOUT_MS", None)
    else:
        os.environ["SNIP_OCR_TIMEOUT_MS"] = old_timeout

# 5. Overlay cached QImage in _sample_color + closeEvent calls releaseKeyboard
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QPixmap
pm = QPixmap.fromImage(img)
ov = snip.Overlay(sn, pm, QRect(0, 0, 160, 100), color_mode=True)
_, _, _, img_a = ov._sample_color(QPointF(10, 10))
_, _, _, img_b = ov._sample_color(QPointF(20, 20))
check(img_a is img_b, "Overlay._sample_color caches shot QImage across moves")
released = []
ov.releaseKeyboard = lambda: released.append(True)
ov.close()
app.processEvents()
check(len(released) == 1 and ov.finished, "Overlay.closeEvent calls releaseKeyboard on unexpected close", (released, ov.finished))

# 6. M-141: saving a snip records into isolated XDG_DATA_HOME/recently-used.xbel
import pwd
from nfua_common import recent as _recent
real_xbel = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".local", "share", "recently-used.xbel")
real_before = open(real_xbel, "rb").read() if os.path.exists(real_xbel) else None
sb_xbel = _recent.default_path()
check(os.path.realpath(sb_xbel).startswith(os.path.realpath(os.environ["XDG_DATA_HOME"]) + os.sep),
      "M-141 isolated XDG_DATA_HOME xbel path", sb_xbel)
if os.path.exists(sb_xbel):
    os.unlink(sb_xbel)
saved_path = snip.write_new_file(snip.SnipMime(img).png())
items = _recent.read(limit=10)
check(os.path.isfile(saved_path)
      and any(it["path"] == os.path.realpath(saved_path)
              and it["mime"] == "image/png"
              and any(a["name"] == "nfua-snip" for a in it["apps"])
              for it in items),
      "M-141 write_new_file records saved PNG with app_name='nfua-snip'", (saved_path, items))
real_after = open(real_xbel, "rb").read() if os.path.exists(real_xbel) else None
check(real_before == real_after, "M-141 real home recently-used.xbel untouched")

# 7. snip-print-watch session_locked() fail-closed & marker checks
import subprocess as _subp
import time as _time
watch_bin = os.path.join(ROOT, "snip-print-watch")
if not os.path.exists(watch_bin):
    watch_bin = os.path.join(TMP, "snip-print-watch")
    _subp.run(["gcc", "-O2", "-Wall", "-Wno-format-truncation", "-o", watch_bin,
               os.path.join(ROOT, "snip-print-watch.c"), "-lX11", "-lXi"], check=True)

fake_bin = os.path.join(TMP, "fakebin")
os.makedirs(fake_bin, exist_ok=True)
lock_rt = os.path.join(TMP, "lockrt")
os.makedirs(lock_rt, mode=0o700, exist_ok=True)
base_watch_env = {"PATH": fake_bin + ":/usr/bin:/bin", "HOME": TMP, "XDG_RUNTIME_DIR": lock_rt}


def _write_exe(name, body):
    p = os.path.join(fake_bin, name)
    with open(p, "w") as f:
        f.write("#!/bin/sh\n" + body + "\n")
    os.chmod(p, 0o755)
    return p


def _run_watch_check(extra_env=None):
    env = dict(base_watch_env)
    if extra_env:
        env.update(extra_env)
    return _subp.run([watch_bin, "--check-locked"], env=env, capture_output=True, text=True, timeout=5)


r = _run_watch_check({"SNIP_TEST": "1", "SNIP_LOCKED": "1"})
check((r.returncode, r.stdout.strip()) == (1, "1"), "snip-print-watch: SNIP_TEST=1 SNIP_LOCKED=1 -> locked", (r.returncode, r.stdout))
r = _run_watch_check({"SNIP_TEST": "1", "SNIP_LOCKED": "0"})
check((r.returncode, r.stdout.strip()) == (0, "0"), "snip-print-watch: SNIP_TEST=1 SNIP_LOCKED=0 -> unlocked", (r.returncode, r.stdout))

_write_exe("busctl", "exit 1")
_write_exe("gdbus", "exit 1")
r = _run_watch_check({"SNIP_LOCKED": "0"})
check((r.returncode, r.stdout.strip()) == (1, "1"),
      "snip-print-watch: SNIP_LOCKED=0 ignored without SNIP_TEST=1 and D-Bus failure fails closed", (r.returncode, r.stdout))

_write_exe("busctl", "echo 'b false'; exit 0")
_write_exe("gdbus", "exit 1")
r = _run_watch_check()
check((r.returncode, r.stdout.strip()) == (0, "0"),
      "snip-print-watch: busctl b false -> unlocked", (r.returncode, r.stdout))

_write_exe("busctl", "exit 1")
_write_exe("gdbus", "echo '(<false>,)'; exit 0")
r = _run_watch_check()
check((r.returncode, r.stdout.strip()) == (0, "0"),
      "snip-print-watch: gdbus fallback (<false>,) -> unlocked", (r.returncode, r.stdout))

_write_exe("busctl", "sleep 0.5; echo 'b false'; exit 0")
_write_exe("gdbus", "sleep 0.5; echo '(<false>,)'; exit 0")
t0_w = _time.monotonic()
r = _run_watch_check()
dt_w = _time.monotonic() - t0_w
check((r.returncode, r.stdout.strip()) == (1, "1") and dt_w < 0.6,
      "snip-print-watch: 120 ms timeout on hung busctl/gdbus fails closed", (r.returncode, r.stdout, round(dt_w, 3)))

_write_exe("busctl", "echo 'b false'; exit 0")
_write_exe("gdbus", "echo '(<false>,)'; exit 0")
mdir = os.path.join(lock_rt, "nfua", "lockscreen")
os.makedirs(mdir, mode=0o700, exist_ok=True)
live_marker = os.path.join(mdir, f"locked-{os.getpid()}")
open(live_marker, "w").close()
try:
    r = _run_watch_check()
    check((r.returncode, r.stdout.strip()) == (1, "1"),
          "snip-print-watch: live lockscreen marker -> locked", (r.returncode, r.stdout))
finally:
    os.unlink(live_marker)

dead_marker = os.path.join(mdir, "locked-999999")
open(dead_marker, "w").close()
try:
    r = _run_watch_check()
    check((r.returncode, r.stdout.strip()) == (0, "0"),
          "snip-print-watch: dead PID marker ignored -> unlocked", (r.returncode, r.stdout))
finally:
    os.unlink(dead_marker)

# 8. Overlay._grab_keys() 20-retry cap stops polling cleanly without cancelling overlay
sn2 = snip.Snipper(host)
ov2 = snip.Overlay(sn2, pm, QRect(0, 0, 160, 100))
sn2.overlay = ov2
ov2.windowHandle = lambda: type("_FakeWin", (), {"setKeyboardGrabEnabled": lambda _self, _on: False})()
ov2_rel = []
ov2_hid = []
ov2.releaseKeyboard = lambda: ov2_rel.append(True)
ov2.hide = lambda: ov2_hid.append(True)
host.ended_calls = 0
orig_single_shot = snip.QTimer.singleShot
retry_delays = []
log_mark = len(open(snip.LOG).read()) if os.path.exists(snip.LOG) else 0
try:
    snip.QTimer.singleShot = staticmethod(lambda ms, fn: (retry_delays.append(ms), fn()))
    ov2._grab_keys()
finally:
    snip.QTimer.singleShot = orig_single_shot
log_after = open(snip.LOG).read()[log_mark:] if os.path.exists(snip.LOG) else ""
check(ov2.grab_tries == 20 and not ov2.finished and len(ov2_rel) == 0 and len(ov2_hid) == 0
      and host.ended_calls == 0 and sn2.overlay is ov2 and len(retry_delays) == 19
      and all(ms == 50 for ms in retry_delays)
      and "keyboard still held after 20 retries; continuing via XQueryKeymap" in log_after,
      "Overlay._grab_keys() stops retrying after 20 retries without cancelling overlay",
      (ov2.grab_tries, ov2.finished, ov2_rel, ov2_hid, host.ended_calls, len(retry_delays), log_after[-120:]))
check(snip.DEFAULTS["long_delay"] == 9
      and snip.Overlay.QT_KEYS.get(snip.Qt.Key.Key_9) == "9" and snip.Qt.Key.Key_0 not in snip.Overlay.QT_KEYS
      and snip.XPointer.KEYSYMS.get("9") == 0x39 and "0" not in snip.XPointer.KEYSYMS,
      "long_delay defaults to 9 and overlay delay key is 9 (not 0)",
      (snip.DEFAULTS["long_delay"], snip.Overlay.QT_KEYS, snip.XPointer.KEYSYMS))
ov2.deleteLater()

# 9. Daemon + LockWatch: cancels active overlay and gates _command / _press when locked
old_sock = snip.SOCK
snip.SOCK = os.path.join(TMP, "daemon-lock-test.sock")
old_snip_test = os.environ.get("SNIP_TEST")
old_snip_locked = os.environ.get("SNIP_LOCKED")
old_lock_state = os.environ.get("NFUA_LOCK_STATE")
try:
    os.environ.pop("SNIP_TEST", None)
    os.environ.pop("SNIP_LOCKED", None)
    os.environ["NFUA_LOCK_STATE"] = "0"
    d = snip.Daemon(app)
    try:
        sn3 = snip.Snipper(d)
        ov3 = snip.Overlay(sn3, pm, QRect(0, 0, 160, 100))
        sn3.overlay = ov3
        d.snipper = sn3
        ov3_rel = []
        ov3_hid = []
        ov3.releaseKeyboard = lambda: ov3_rel.append(True)
        ov3.hide = lambda: ov3_hid.append(True)

        d.lockwatch.alive = True
        d.lockwatch._emit_lock("Session.Lock")
        deadline = _time.monotonic() + 1.5
        while _time.monotonic() < deadline and (not ov3.finished or d.snipper is not None):
            app.processEvents()
            _time.sleep(0.01)
        check(ov3.finished and len(ov3_rel) == 1 and len(ov3_hid) == 1 and d.snipper is None,
              "Daemon LockWatch lock signal immediately cancels active Overlay",
              (ov3.finished, ov3_rel, ov3_hid, d.snipper))
        check(d._command("snip test -", 0) == "ERR locked" and d._press("test", None) == "ERR locked",
              "Daemon._command and Daemon._press refuse when lockwatch.locked is True")

        d.lockwatch._set_locked(False)
        os.environ["NFUA_LOCK_STATE"] = "1"
        check(d._command("snip test -", 0) == "ERR locked" and d._press("test", None) == "ERR locked",
              "Daemon._command and Daemon._press refuse when is_session_locked() is True")

        # 10. Delayed-capture timer races: lock during 150ms Countdown.now() or 0ms delay() never opens UI
        sn4 = snip.Snipper(d)
        sn4.overlay = snip.Overlay(sn4, pm, QRect(0, 0, 160, 100))
        sn4.overlay.finished = True
        d.snipper = sn4
        d._on_lock("Session.Lock")
        sn4.delay(3)
        check(sn4.cancelled and sn4.countdown is None and d.snipper is None,
              "Lock during 0ms delay transition aborts Snipper.delay cleanly")
        sn5 = snip.Snipper(d)
        d.snipper = sn5
        sn5.start()
        check(sn5.overlay is None and d.snipper is None,
              "Lock during 150ms Countdown.now transition aborts Snipper.start cleanly")

        # 11. Editor.save() keeps Editor open & surfaces ENOSPC/EACCES before deliver()
        import errno as _errno
        from PyQt6.QtWidgets import QMessageBox as _QMB
        sn6 = snip.Snipper(d)
        d.snipper = sn6
        ed_img = QImage(64, 48, QImage.Format.Format_RGB32)
        ed_img.fill(QColor("#336699"))
        sn6.edit(ed_img, 1.0)
        ed = sn6.editor
        orig_wnf = snip.write_new_file
        orig_warn = _QMB.warning
        warned = []
        _QMB.warning = lambda *a, **kw: warned.append(a[2] if len(a) > 2 else "")
        snip.Toast.LIVE.clear()
        try:
            def fail_enospc(_png):
                raise OSError(_errno.ENOSPC, "No space left on device")
            snip.write_new_file = fail_enospc
            ok = ed.save(open_in_paint=True)
            app.processEvents()
            check(ok is False and not ed.saved and ed.isVisible() and sn6.editor is ed,
                  "Editor stays open and unsaved when ENOSPC occurs")
            check(len(warned) == 1 and "No space left on device" in warned[0]
                  and any("No space left on device" in t.text for t in snip.Toast.LIVE),
                  "ENOSPC error surfaced via dialog and toast", (warned, [t.text for t in snip.Toast.LIVE]))
            # Quick-capture deliver() also surfaces OSError via Toast
            snip.Toast.LIVE.clear()
            sn7 = snip.Snipper(d)
            d.snipper = sn7
            def fail_eacces(_png):
                raise OSError(_errno.EACCES, "Permission denied")
            snip.write_new_file = fail_eacces
            sn7.deliver(ed_img, open_in_paint=False, show_bar=False)
            check(any("Permission denied" in t.text for t in snip.Toast.LIVE),
                  "deliver() surfaces EACCES via Toast", [t.text for t in snip.Toast.LIVE])
            # Retry Editor.save() once writable succeeds and closes editor
            snip.Toast.LIVE.clear()
            saved_out = os.path.join(TMP, "editor_ok.png")
            snip.write_new_file = lambda png: (open(saved_out, "wb").write(png), saved_out)[1]
            ok2 = ed.save(open_in_paint=False)
            app.processEvents()
            _time.sleep(0.05)
            app.processEvents()
            check(ok2 is True and ed.saved and os.path.exists(saved_out),
                  "Editor.save() succeeds and closes on retry")
        finally:
            snip.write_new_file = orig_wnf
            _QMB.warning = orig_warn
            try:
                if ed is not None and ed.isVisible():
                    ed.close()
            except RuntimeError:
                pass
            for t in list(snip.Toast.LIVE):
                try:
                    t.hide()
                except RuntimeError:
                    pass
            snip.Toast.LIVE.clear()

        # 12. full_shot() uses xp.grab_root() on mixed_screens() and crops exact physical monitor coords
        orig_mixed = snip.mixed_screens
        orig_xp = snip.xpointer
        orig_mons = snip.list_monitors
        orig_rec = snip._record_recent
        try:
            root_img = QImage(3840, 2160, QImage.Format.Format_RGB32)
            root_img.fill(QColor("#111111"))
            from PyQt6.QtGui import QPainter as _QP
            _qp = _QP(root_img)
            _qp.fillRect(1920, 0, 1920, 2160, QColor("#2288cc"))
            _qp.end()
            class _FakeXP:
                def root_size(self):
                    return (3840, 2160)
                def query(self):
                    return ((2500, 500), 0)
                def grab_root(self):
                    return root_img
            snip.mixed_screens = lambda: True
            snip.xpointer = lambda: _FakeXP()
            snip.list_monitors = lambda: [("LEFT", 0, 0, 1920, 1080), ("RIGHT", 1920, 0, 1920, 2160)]
            snip._record_recent = lambda _p: False
            out_r = os.path.join(TMP, "mixed_right.png")
            ok_r, msg_r = snip.full_shot(None, "RIGHT", out_r)
            got_r = QImage(out_r)
            check(ok_r and (got_r.width(), got_r.height()) == (1920, 2160)
                  and got_r.pixelColor(10, 10) == QColor("#2288cc"),
                  "full_shot crops physical RIGHT monitor on mixed_screens()",
                  (ok_r, msg_r, got_r.width(), got_r.height()))
        finally:
            snip.mixed_screens = orig_mixed
            snip.xpointer = orig_xp
            snip.list_monitors = orig_mons
            snip._record_recent = orig_rec
    finally:
        d.close()
        d.server.close()
    check(d.lockwatch._closed and not d.lockwatch.alive, "Daemon.close() cleanly closes LockWatch")
finally:
    snip.SOCK = old_sock
    for k, v in (("SNIP_TEST", old_snip_test), ("SNIP_LOCKED", old_snip_locked), ("NFUA_LOCK_STATE", old_lock_state)):
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v

shutil.rmtree(TMP, ignore_errors=True)
print(f"\nbar_and_color: {passed} passed, {failed} failed")
testing.qt_exit(1 if failed else 0)
