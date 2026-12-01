#!/usr/bin/env python3
"""Real X11 check on a private hidden screen (private Xvfb of tests/gui.sh, never the desktop :0):
cold start and warm hand-over times (launcher start -> first picture pixel), screenshots.

    tests/hidden_bench.py [out_dir]  (run: tests/gui.sh hidden_bench)

The viewer runs with its own socket, config, trace log and Recycle Bin, so it never
meets the user's own running viewer."""

import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
ROOT = os.path.join(os.environ.get("REAL_HOME") or os.path.expanduser("~"), ".cache", "nfua-photoviewer-test")
OUT = next((a for a in sys.argv[1:] if not a.startswith("--") and not a.startswith(":")),
           os.path.join(ROOT, "hidden"))
DISP = os.environ.get("DISPLAY", "")      # the private screen of nfua_common's harness (tests/gui.sh)
if not os.environ.get("NFUA_COMMON_HIDDEN") or DISP in ("", ":0", ":0.0"):
    sys.exit("run this through tests/gui.sh (private screen); never on the real desktop")
os.makedirs(OUT, exist_ok=True)
BOX = os.path.join(OUT, "run")
shutil.rmtree(BOX, ignore_errors=True)
os.makedirs(BOX)
TRACE = os.path.join(BOX, "trace.log")

sys.path.insert(0, PROJ)
sys.path.insert(0, HERE)
import pids  # noqa: E402
import wire  # noqa: E402,F401  (finds nfua_common)
from nfua_common.testing import hidden, keys  # noqa: E402
env = dict(os.environ)
env.update({
    "DISPLAY": DISP, "QT_QPA_PLATFORM": "xcb", "QT_SCALE_FACTOR": "2",
    "NFUA_PHOTOVIEWER_SERVER": os.path.join(BOX, "viewer.sock"),
    "NFUA_PHOTOVIEWER_CONFIG": os.path.join(BOX, "config.json"),
    "NFUA_PHOTOVIEWER_TRACE": TRACE, "NFUA_PHOTOVIEWER_LOG": os.path.join(BOX, "error.log"),
    "XDG_DATA_HOME": os.path.join(BOX, "xdg-data"),
    "LIBGL_ALWAYS_SOFTWARE": "1", "PULSE_SERVER": "unix:/nonexistent",
})
env.pop("QT_SCREEN_SCALE_FACTORS", None)
assert env["DISPLAY"] != ":0"

RUN = [sys.executable, os.path.join(PROJ, "run.py")]
C = os.path.join(ROOT, "corpus")
F = os.path.join(ROOT, "flip")


def trace_lines():
    try:
        return open(TRACE).read().splitlines()
    except OSError:
        return []


def launch(path, timeout=20):
    n = len(trace_lines())
    t0 = time.time()
    e = dict(env, NFUA_PHOTOVIEWER_T0=f"{t0:.6f}")
    p = subprocess.Popen(RUN + [path], env=e, stdout=subprocess.DEVNULL, stderr=open(os.path.join(BOX, "viewer.err"), "a"))
    end = t0 + timeout
    while time.time() < end:
        lines = trace_lines()
        if len(lines) > n:
            return lines[n].split("\t"), p
        time.sleep(0.005)
    raise SystemExit(f"no picture for {path} within {timeout} s (see {BOX}/viewer.err)")


def shot(name):
    out = os.path.join(OUT, name)
    hidden.shot(out)
    return out


def rss_of(pid):
    try:
        with open(f"/proc/{pid}/statm") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") // (1 << 20)
    except OSError:
        return 0


def clipboard_check():
    """Ctrl+C in the viewer, then another program pastes the picture and the file."""
    rec, p = launch(os.path.join(C, "png_rgba.png"))
    p.wait()
    time.sleep(0.5)
    xe = dict(env)
    wids = subprocess.run(["xdotool", "search", "--class", "nfua-photoviewer"], env=xe, capture_output=True,
                          text=True).stdout.split()
    if not wids:
        print("clipboard: no window found")
        return
    wid = wids[-1]
    subprocess.run(["xdotool", "windowfocus", "--sync", wid], env=xe)
    keys.press("ctrl+c")
    time.sleep(0.6)
    code = (
        "import sys\n"
        "from PyQt6.QtWidgets import QApplication\n"
        "app = QApplication(sys.argv)\n"
        "md = app.clipboard().mimeData()\n"
        "img = app.clipboard().image()\n"
        "print('formats', [f for f in md.formats() if 'image' in f or 'uri' in f][:6])\n"
        "print('urls', [u.toLocalFile() for u in md.urls()])\n"
        "print('image', img.width(), img.height(), img.hasAlphaChannel())\n"
    )
    out = subprocess.run([sys.executable, "-c", code], env=xe, capture_output=True, text=True, timeout=20)
    print("clipboard (pasted by another program):", " | ".join(out.stdout.strip().splitlines()))


def main():
    print(f"display {DISP}, results in {OUT}")
    (rec, proc) = launch(os.path.join(F, "base_00.jpg"))
    print(f"cold start (Python + Qt + window + 12 MP JPEG): {float(rec[1]):7.1f} ms  {rec[2]} {rec[3]}")
    time.sleep(1.5)                       # the spare window is built in the background
    pid = proc.pid
    found = pids.mine(env["NFUA_PHOTOVIEWER_SERVER"], DISP)
    if found:
        pid = max(found)
    shot("01-cold-open.png")
    warm = []
    for name in ("base_01.jpg", "base_04.jpg", "base_09.jpg"):
        rec, p = launch(os.path.join(F, name))
        p.wait()
        warm.append(float(rec[1]))
        print(f"warm open (hand-over to the running viewer): {float(rec[1]):7.1f} ms  {rec[2]} {rec[3]}")
        time.sleep(1.4)
    for name in ("png_rgba.png", "heic_static.heic", "avif_static.avif", "jxl_static.jxl", "raw_full_preview.dng",
                 "psd_rle.psd", "svg.svg", "tiff_multipage.tif"):
        rec, p = launch(os.path.join(C, name))
        p.wait()
        print(f"warm open {name:24s}: {float(rec[1]):7.1f} ms  {rec[3]}")
        time.sleep(1.4)
    shot("02-many-windows.png")
    clipboard_check()
    print(f"viewer RSS with {3 + 8 + 1} windows open: {rss_of(pid)} MB")
    subprocess.run(RUN + ["--quit"], env=env)
    time.sleep(0.5)
    # the background instance started at login: memory while idle
    bg = subprocess.Popen(RUN + ["--background"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(3)
    print(f"background instance (no window, spare window built): {rss_of(bg.pid)} MB RSS")
    subprocess.run(RUN + ["--quit"], env=env)
    bg.wait(timeout=10)
    time.sleep(0.5)
    left = pids.kill_mine(env["NFUA_PHOTOVIEWER_SERVER"], DISP)
    print("quit:", "ok" if not left else f"still running? {left}")
    print(f"{0 if left else 1} passed, {1 if left else 0} failed")      # last line: the run finished and quit cleanly
    if left:
        sys.exit(1)


if __name__ == "__main__":
    main()
