"""R18 Ambient Wallpaper Hue Shift tests (offscreen, private HOME, zero real changes):
  1. Rodrigues 3x3 RGB hue-rotation matrix math (neutral invariance, 0/360 identity, 120/240 cycle,
     orthogonality & luminance preservation)
  2. Non-black bbox fast path (cropped bbox vs full frame vs pure black, odd-width QImage roundtrip)
  3. Worker-thread execution, main-thread delivery, in-flight cancellation on "off", wallpaper change
  4. All 4 auto-pause conditions (Game Mode, fullscreen, maximized, session locked, DPMS off) + resume
  5. CLI --keys / --get / --set / --status & config validation
  6. DesktopView integration & Personalize UI ("Ambient hue shift" buttons + hint + live sync)
      python3 tests/test_hueshift.py
"""
import atexit
import json
import math
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import threading
import time

for k in ("DISPLAY", "WAYLAND_DISPLAY", "SESSION_MANAGER", "QT_SCREEN_SCALE_FACTORS", "QT_SCALE_FACTOR",
          "NFUA_SHELL_THEME", "NFUA_SHELL_THEME_FILE", "NFUA_SHELL_ACCENT"):
    os.environ.pop(k, None)

REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix="nfd-hue-", dir=os.path.join(REAL_HOME, ".cache"))
H = os.path.join(SB, "home")
RT = os.path.join(SB, "run")
DCFG = os.path.join(SB, "dcfg")
EXCFG = os.path.join(SB, "excfg.json")
for d in (".local/share/Trash/files", ".local/share/Trash/info", ".config", ".cache", ".local/state", "Desktop"):
    os.makedirs(os.path.join(H, d))
os.makedirs(RT, mode=0o700)
json.dump({"view": "details"}, open(EXCFG, "w"))

os.environ.update(
    HOME=H,
    XDG_DATA_HOME=os.path.join(H, ".local/share"),
    XDG_CONFIG_HOME=os.path.join(H, ".config"),
    XDG_CACHE_HOME=os.path.join(H, ".cache"),
    XDG_STATE_HOME=os.path.join(H, ".local/state"),
    XDG_RUNTIME_DIR=RT,
    QT_QPA_PLATFORM="offscreen",
    QT_NO_XDG_DESKTOP_PORTAL="1",
    NFUA_EXPLORER_CONFIG=EXCFG,
    NFUA_EXPLORER_SERVER=os.path.join(RT, "ex.sock"),
    NFUA_DESKTOP_CONFIG_DIR=DCFG,
    NFUA_DESKTOP_SERVER=os.path.join(RT, "desk.sock"),
    NFUA_DESKTOP_FENCE=H,
    NFUA_DESKTOP_DEFAULT_PICTURE=os.path.join(SB, "absent.jpg"),
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import wire  # noqa: E402
wire.setup()

atexit.register(lambda: shutil.rmtree(SB, ignore_errors=True))
fails, count = [], [0]


def check(name, cond, extra=""):
    count[0] += 1
    if not cond or os.environ.get("V"):
        print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  " + repr(extra)[:500]), flush=True)
    if not cond:
        fails.append(name)


def finish():
    shutil.rmtree(SB, ignore_errors=True)
    print("test_hueshift: %d checks, %d failed%s" % (
        count[0], len(fails), (": " + "; ".join(fails)) if fails else ""), flush=True)
    os._exit(1 if fails else 0)


from PIL import Image  # noqa: E402
import config as C  # noqa: E402
import deskhooks as HK  # noqa: E402
import hueshift as HS  # noqa: E402

# =============================================================================================
# 1. Rodrigues RGB hue-rotation matrix math
# =============================================================================================
m0 = HS.hue_matrix(0.0)
m360 = HS.hue_matrix(360.0)
ident = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
check("0 deg matrix is exact identity",
      all(abs(m0[i][j] - ident[i][j]) < 1e-12 for i in range(3) for j in range(3)), m0)
check("360 deg matrix is exact identity",
      all(abs(m360[i][j] - ident[i][j]) < 1e-12 for i in range(3) for j in range(3)), m360)

# Neutral invariance (#000000, #808080, #ffffff and every 0..255 grey) in math & Pillow
math_neutral_ok = True
for deg in (0, 15, 37, 60, 90, 120, 180, 240, 313, 360):
    for v in (0.0, 64.0, 128.0, 200.0, 255.0):
        rr, gg, bb = HS.apply_matrix_rgb(v, v, v, deg)
        if max(abs(rr - v), abs(gg - v), abs(bb - v)) > 1e-10:
            math_neutral_ok = False
check("math: #000000, #808080, #ffffff and greys invariant across all angles", math_neutral_ok)

grey_strip = Image.new("RGB", (256, 1))
for i in range(256):
    grey_strip.putpixel((i, 0), (i, i, i))
pil_neutral_err = 0
for deg in (0, 23, 60, 120, 180, 240, 305, 360):
    rot = grey_strip.convert("RGB", HS.hue_matrix12(deg))
    for i in range(256):
        px = rot.getpixel((i, 0))
        pil_neutral_err = max(pil_neutral_err, abs(px[0] - i), abs(px[1] - i), abs(px[2] - i))
check("Pillow convert: all 256 neutral greys (0..255) have 0 pixel drift", pil_neutral_err == 0, pil_neutral_err)

# 120 deg R -> G -> B -> R and 240 deg R -> B -> G -> R
rgb_img = Image.new("RGB", (3, 1))
rgb_img.putpixel((0, 0), (255, 0, 0))
rgb_img.putpixel((1, 0), (0, 255, 0))
rgb_img.putpixel((2, 0), (0, 0, 255))
r120 = rgb_img.convert("RGB", HS.hue_matrix12(120.0))
r240 = rgb_img.convert("RGB", HS.hue_matrix12(240.0))
r360 = rgb_img.convert("RGB", HS.hue_matrix12(360.0))
check("120 deg cycles R->G->B->R exactly",
      [r120.getpixel((i, 0)) for i in range(3)] == [(0, 255, 0), (0, 0, 255), (255, 0, 0)],
      [r120.getpixel((i, 0)) for i in range(3)])
check("240 deg cycles R->B->G->R exactly",
      [r240.getpixel((i, 0)) for i in range(3)] == [(0, 0, 255), (255, 0, 0), (0, 255, 0)],
      [r240.getpixel((i, 0)) for i in range(3)])
check("360 deg restores exact RGB",
      [r360.getpixel((i, 0)) for i in range(3)] == [(255, 0, 0), (0, 255, 0), (0, 0, 255)])

# Orthogonality + luminance preservation (row sums == 1, col sums == 1, M^T M == I, mean preserved)
ortho_ok = lum_ok = True
for deg in (17, 45, 73, 120, 180, 235, 311):
    M = HS.hue_matrix(deg)
    for i in range(3):
        if abs(sum(M[i]) - 1.0) > 1e-12 or abs(sum(M[r][i] for r in range(3)) - 1.0) > 1e-12:
            lum_ok = False
        for j in range(3):
            dot = sum(M[k][i] * M[k][j] for k in range(3))
            if abs(dot - (1.0 if i == j else 0.0)) > 1e-12:
                ortho_ok = False
    for rgb in ((220, 40, 60), (30, 180, 90), (50, 90, 210), (160, 140, 80)):
        rr, gg, bb = HS.apply_matrix_rgb(*rgb, deg)
        if abs((rr + gg + bb) - sum(rgb)) > 1e-10:
            lum_ok = False
        if abs(math.hypot(rr, gg, bb) - math.hypot(*rgb)) > 1e-10:
            ortho_ok = False
check("Rodrigues matrix is strictly orthogonal (norm-preserving) across angles", ortho_ok)
check("Rodrigues matrix preserves row/col sums and mean channel luminance", lum_ok)

# =============================================================================================
# 2. Non-black bbox fast path
# =============================================================================================
dark = Image.new("RGB", (200, 120), (0, 0, 0))
for y in range(40, 70):
    for x in range(60, 110):
        dark.putpixel((x, y), (200, 30, 50))
base_dark = HS.HueBase(dark)
check("dark wallpaper: HueBase precomputes tight non-black bbox",
      base_dark.bbox == (60, 40, 110, 70) and not base_dark.full_frame and base_dark.crop is not None
      and base_dark.crop.size == (50, 30),
      (base_dark.bbox, base_dark.full_frame, base_dark.crop.size if base_dark.crop else None))

bbox_match = True
for deg in (0, 30, 120, 210, 360):
    fast_out = HS.rotate_base(base_dark, deg)
    full_out = dark.convert("RGB", HS.hue_matrix12(deg))
    if fast_out.tobytes() != full_out.tobytes():
        bbox_match = False
check("bbox fast-path produces byte-identical output to full-frame convert", bbox_match)
check("bbox fast-path keeps black border #000000 untouched",
      HS.rotate_base(base_dark, 120).getpixel((0, 0)) == (0, 0, 0)
      and HS.rotate_base(base_dark, 120).getpixel((70, 50)) == (50, 200, 30))

full_im = Image.new("RGB", (32, 24), (10, 20, 180))
base_full = HS.HueBase(full_im)
check("full-frame wallpaper: full_frame=True, crop=None, rotates cleanly",
      base_full.full_frame and base_full.crop is None
      and HS.rotate_base(base_full, 120).getpixel((0, 0)) == (180, 10, 20))

black_im = Image.new("RGB", (32, 24), (0, 0, 0))
base_black = HS.HueBase(black_im)
check("pure-black wallpaper: bbox is None, returns unmodified black copy",
      base_black.bbox is None and HS.rotate_base(base_black, 90).getpixel((5, 5)) == (0, 0, 0))

# =============================================================================================
# 3. Auto-pause pure helpers (Game Mode, Fullscreen, Maximized, Locked, DPMS)
# =============================================================================================
# 3a. Game Mode
gm_dir = os.path.join(RT, "nfua", "gamemode")
os.makedirs(gm_dir, exist_ok=True)
gm_file = os.path.join(gm_dir, "state.json")
check("Game Mode: missing state file -> False", not HS.check_game_mode(state_file=gm_file))
open(gm_file, "w").write("{not json")
check("Game Mode: corrupt state file -> False (fail-open)", not HS.check_game_mode(state_file=gm_file))
json.dump({"active": True}, open(gm_file, "w"))
check("Game Mode: active=True -> True", HS.check_game_mode(state_file=gm_file))
json.dump({"active": False}, open(gm_file, "w"))
check("Game Mode: active=False -> False", not HS.check_game_mode(state_file=gm_file))

# 3b. Session locked (nfua-lockscreen state)
lock_file = os.path.join(SB, "lock-state.json")
HS.clear_lock_cache()
check("Lockscreen: missing state file -> False", not HS.is_session_locked(state_file=lock_file))
open(lock_file, "w").write("corrupt{")
check("Lockscreen: corrupt state file -> False", not HS.is_session_locked(state_file=lock_file))
json.dump({"locked": True, "locking": False}, open(lock_file, "w"))
check("Lockscreen: locked=True -> True", HS.is_session_locked(state_file=lock_file))
json.dump({"locked": False, "locking": True}, open(lock_file, "w"))
check("Lockscreen: locking=True -> True", HS.is_session_locked(state_file=lock_file))
json.dump({"locked": False, "locking": False}, open(lock_file, "w"))
check("Lockscreen: locked=False, locking=False -> False", not HS.is_session_locked(state_file=lock_file))

# 3c. DPMS off
check("DPMS: On (0, True) -> False", not HS.is_dpms_off(dpms_query=lambda: (0, True)))
check("DPMS: Standby (1, True) -> True", HS.is_dpms_off(dpms_query=lambda: (1, True)))
check("DPMS: Suspend (2, True) -> True", HS.is_dpms_off(dpms_query=lambda: (2, True)))
check("DPMS: Off (3, True) -> True", HS.is_dpms_off(dpms_query=lambda: (3, True)))
check("DPMS: Off but DPMS disabled (3, False) -> False", not HS.is_dpms_off(dpms_query=lambda: (3, False)))
check("DPMS: unavailable (None) -> False (fail-open)", not HS.is_dpms_off(dpms_query=lambda: None))
check("DPMS: offscreen/headless real query -> False (safe)", not HS.is_dpms_off())

# 3d. Fullscreen & Maximized X11 EWMH inspection via fake XWins
ATOMS = {
    "_NET_WM_WINDOW_TYPE_DESKTOP": 10,
    "_NET_WM_WINDOW_TYPE_DOCK": 11,
    "_NET_WM_STATE_FULLSCREEN": 20,
    "_NET_WM_STATE_MAXIMIZED_HORZ": 21,
    "_NET_WM_STATE_MAXIMIZED_VERT": 22,
    "_NET_WM_STATE_HIDDEN": 23,
}


class FakeXWins:
    def __init__(self, monitors=None, active=0, clients=None, cur_desk=0, windows=None, ok=True):
        self.ok = ok
        self.root = 1
        self._monitors = monitors if monitors is not None else [(0, 0, 1920, 1080)]
        self._active = active
        self._clients = list(clients or [])
        self._cur_desk = cur_desk
        self._windows = dict(windows or {})

    def atom(self, name):
        return ATOMS.get(name, 0)

    def monitors(self):
        return list(self._monitors)

    def active_window(self):
        return self._active

    def wm_class(self, wid):
        w = self._windows.get(wid) or {}
        return w.get("wm_class", ("app", "App"))

    def window_geometry(self, wid):
        w = self._windows.get(wid) or {}
        return w.get("geom")

    def cardinals(self, wid, prop):
        if wid == self.root:
            if prop == "_NET_CLIENT_LIST":
                return list(self._clients)
            if prop == "_NET_CURRENT_DESKTOP":
                return [self._cur_desk] if self._cur_desk is not None else []
            return []
        w = self._windows.get(wid) or {}
        if prop == "_NET_WM_STATE":
            return list(w.get("state", []))
        if prop == "_NET_WM_WINDOW_TYPE":
            return list(w.get("wtype", []))
        if prop == "_NET_WM_DESKTOP":
            return [w["desk"]] if "desk" in w else []
        return []


W1, W2 = 0x200001, 0x200002
check("EWMH: offscreen/headless real query -> None (safe)", HS.window_cover_reason() is None)
check("EWMH: disconnected XWins -> None", HS.window_cover_reason(FakeXWins(ok=False)) is None)
check("EWMH: normal floating window -> None",
      HS.window_cover_reason(FakeXWins(
          active=W1, clients=[W1],
          windows={W1: {"geom": (100, 100, 800, 600, True), "state": []}})) is None)
check("EWMH: active fullscreen window -> 'fullscreen'",
      HS.window_cover_reason(FakeXWins(
          active=W1, clients=[W1],
          windows={W1: {"geom": (0, 0, 1920, 1080, True), "state": [ATOMS["_NET_WM_STATE_FULLSCREEN"]]}})) == "fullscreen")
check("EWMH: active maximized (H+V) on single monitor -> 'maximized'",
      HS.window_cover_reason(FakeXWins(
          active=W1, clients=[W1],
          windows={W1: {"geom": (0, 0, 1920, 1040, True),
                        "state": [ATOMS["_NET_WM_STATE_MAXIMIZED_HORZ"], ATOMS["_NET_WM_STATE_MAXIMIZED_VERT"]]}})) == "maximized")
check("EWMH: maximized window behind a small active dialog -> 'maximized' via _NET_CLIENT_LIST",
      HS.window_cover_reason(FakeXWins(
          active=W2, clients=[W1, W2],
          windows={
              W1: {"geom": (0, 0, 1920, 1040, True),
                   "state": [ATOMS["_NET_WM_STATE_MAXIMIZED_HORZ"], ATOMS["_NET_WM_STATE_MAXIMIZED_VERT"]]},
              W2: {"geom": (400, 300, 400, 200, True), "state": []},
          })) == "maximized")
check("EWMH: minimized (HIDDEN) maximized window -> None",
      HS.window_cover_reason(FakeXWins(
          active=W1, clients=[W1],
          windows={W1: {"geom": (0, 0, 1920, 1040, True),
                        "state": [ATOMS["_NET_WM_STATE_MAXIMIZED_HORZ"],
                                  ATOMS["_NET_WM_STATE_MAXIMIZED_VERT"],
                                  ATOMS["_NET_WM_STATE_HIDDEN"]]}})) is None)
check("EWMH: maximized window on another virtual desktop -> None",
      HS.window_cover_reason(FakeXWins(
          active=0, clients=[W1], cur_desk=0,
          windows={W1: {"geom": (0, 0, 1920, 1040, True), "desk": 1,
                        "state": [ATOMS["_NET_WM_STATE_MAXIMIZED_HORZ"],
                                  ATOMS["_NET_WM_STATE_MAXIMIZED_VERT"]]}})) is None)
check("EWMH: desktop / dock excluded even if covering monitor -> None",
      HS.window_cover_reason(FakeXWins(
          active=W1, clients=[W1],
          windows={W1: {"geom": (0, 0, 1920, 1080, True), "wm_class": ("nfua-desktop", "nfua-desktop"),
                        "wtype": [ATOMS["_NET_WM_WINDOW_TYPE_DESKTOP"]]}})) is None)
check("EWMH: multi-monitor with only 1 of 2 monitors maximized -> None",
      HS.window_cover_reason(FakeXWins(
          monitors=[(0, 0, 1920, 1080), (1920, 0, 1920, 1080)],
          active=W1, clients=[W1],
          windows={W1: {"geom": (0, 0, 1920, 1040, True),
                        "state": [ATOMS["_NET_WM_STATE_MAXIMIZED_HORZ"],
                                  ATOMS["_NET_WM_STATE_MAXIMIZED_VERT"]]}})) is None)
check("EWMH: multi-monitor with both monitors maximized -> 'maximized'",
      HS.window_cover_reason(FakeXWins(
          monitors=[(0, 0, 1920, 1080), (1920, 0, 1920, 1080)],
          active=W1, clients=[W1, W2],
          windows={
              W1: {"geom": (0, 0, 1920, 1040, True),
                   "state": [ATOMS["_NET_WM_STATE_MAXIMIZED_HORZ"], ATOMS["_NET_WM_STATE_MAXIMIZED_VERT"]]},
              W2: {"geom": (1920, 0, 1920, 1040, True),
                   "state": [ATOMS["_NET_WM_STATE_MAXIMIZED_HORZ"], ATOMS["_NET_WM_STATE_MAXIMIZED_VERT"]]},
          })) == "maximized")

# 3e. Combined pause_reason precedence
check("pause_reason: none active -> None",
      HS.pause_reason(lambda: False, lambda: False, lambda: False, lambda: None) is None)
check("pause_reason: game_mode -> 'game_mode'",
      HS.pause_reason(lambda: True, lambda: False, lambda: False, lambda: None) == "game_mode")
check("pause_reason: locked -> 'locked'",
      HS.pause_reason(lambda: False, lambda: True, lambda: False, lambda: None) == "locked")
check("pause_reason: dpms_off -> 'dpms_off'",
      HS.pause_reason(lambda: False, lambda: False, lambda: True, lambda: None) == "dpms_off")
check("pause_reason: fullscreen -> 'fullscreen'",
      HS.pause_reason(lambda: False, lambda: False, lambda: False, lambda: "fullscreen") == "fullscreen")
check("pause_reason: maximized -> 'maximized'",
      HS.pause_reason(lambda: False, lambda: False, lambda: False, lambda: "maximized") == "maximized")

# =============================================================================================
# 4. Qt Controller: worker thread, odd-width roundtrip, cancellation on "off", pause/resume
# =============================================================================================
from PyQt6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PyQt6.QtGui import QColor, QImage  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])


def pump(sec=0.2, cond=None):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        if cond and cond():
            return True
        time.sleep(0.005)
    return bool(cond and cond())


# Odd-width QImage <-> PIL roundtrip
odd_qi = QImage(37, 19, QImage.Format.Format_RGB32)
odd_qi.fill(QColor(0, 0, 0))
odd_qi.setPixelColor(0, 0, QColor(240, 15, 25))
odd_qi.setPixelColor(36, 18, QColor(12, 34, 210))
odd_rt = HS.pil_to_qimage(HS.qimage_to_pil(odd_qi))
c_a, c_b = odd_rt.pixelColor(0, 0), odd_rt.pixelColor(36, 18)
check("odd-width QImage <-> PIL roundtrip exact",
      odd_rt.width() == 37 and odd_rt.height() == 19
      and (c_a.red(), c_a.green(), c_a.blue()) == (240, 15, 25)
      and (c_b.red(), c_b.green(), c_b.blue()) == (12, 34, 210))

# Build a small red-on-black test wallpaper QImage
src_qi = QImage(64, 48, QImage.Format.Format_RGB32)
src_qi.fill(QColor(0, 0, 0))
for y in range(16, 32):
    for x in range(20, 44):
        src_qi.setPixelColor(x, y, QColor(255, 0, 0))

main_tid = threading.get_ident()
worker_tids = []
delivery_tids = []
frames = []
restores = []
pause_box = [None]

orig_rotate = HS.rotate_base


def spy_rotate(base, deg):
    worker_tids.append(threading.get_ident())
    return orig_rotate(base, deg)


HS.rotate_base = spy_rotate
fast_cadence = {"slow": (120.0, 25), "medium": (120.0, 20), "fast": (120.0, 15)}
ctrl = HS.HueShiftController(pause_fn=lambda: pause_box[0], cadence=fast_cadence, pause_recheck_ms=25)
ctrl.frameReady.connect(lambda img, dpr, ang: (delivery_tids.append(threading.get_ident()), frames.append((img, dpr, ang))))
ctrl.restoreOriginal.connect(lambda: restores.append(True))

ctrl.set_mode("fast")
ctrl.set_source(src_qi, dpr=2.0)
ok = pump(1.5, lambda: len(frames) >= 1)
check("controller renders shifted frame asynchronously", ok and len(frames) >= 1, len(frames))
check("Pillow transform ran on background worker thread (not main UI thread)",
      bool(worker_tids) and all(t != main_tid for t in worker_tids), (main_tid, worker_tids))
check("frameReady delivered on main GUI thread",
      bool(delivery_tids) and all(t == main_tid for t in delivery_tids), (main_tid, delivery_tids))
if frames:
    img1, dpr1, ang1 = frames[0]
    px_col = img1.pixelColor(25, 20)
    px_blk = img1.pixelColor(0, 0)
    check("120 deg step turned red box pure green and kept black border pure black",
          ang1 == 120.0 and dpr1 == 2.0
          and (px_col.red(), px_col.green(), px_col.blue()) == (0, 255, 0)
          and (px_blk.red(), px_blk.green(), px_blk.blue()) == (0, 0, 0),
          (ang1, dpr1, px_col.name(), px_blk.name()))

# Pause tests across every pause reason: ZERO worker dispatches while paused!
for reason in ("game_mode", "fullscreen", "maximized", "locked", "dpms_off"):
    pause_box[0] = reason
    pump(0.08)
    before_calls = len(worker_tids)
    before_angle = ctrl.angle
    pump(0.12)
    st = ctrl.status()
    check("auto-pause (%s): 0 worker calls while paused, angle frozen, status reports reason" % reason,
          len(worker_tids) == before_calls and ctrl.angle == before_angle
          and st["paused"] is True and st["active"] is False and st["pause_reason"] == reason,
          (len(worker_tids) - before_calls, st))

# Resume when pause clears
pause_box[0] = None
before_frames = len(frames)
resumed = pump(1.0, lambda: len(frames) > before_frames)
check("auto-resume after pause clears: renders next frame cleanly",
      resumed and ctrl.status()["active"] is True and ctrl.status()["paused"] is False, ctrl.status())

# In-flight cancellation when switching to "off"
entered = threading.Event()
release = threading.Event()


def blocking_rotate(base, deg):
    entered.set()
    release.wait(timeout=2.0)
    return orig_rotate(base, deg)


HS.rotate_base = blocking_rotate
frames_before_cancel = len(frames)
restores.clear()
# Wait until a worker enters blocking_rotate
got_in = pump(1.0, lambda: entered.is_set())
check("in-flight test: worker thread started frame", got_in)
ctrl.set_mode("off")
check("setting 'off' resets angle=0, stops timer, emits restoreOriginal, drops PIL base",
      ctrl.angle == 0.0 and not ctrl.timer.isActive() and len(restores) == 1 and ctrl._base is None,
      (ctrl.angle, ctrl.timer.isActive(), restores, ctrl._base))
release.set()
pump(0.15)
check("stale in-flight worker result ignored after 'off' (no frameReady, angle stays 0)",
      len(frames) == frames_before_cancel and ctrl.angle == 0.0 and not ctrl.timer.isActive(),
      (len(frames) - frames_before_cancel, ctrl.angle, ctrl.timer.isActive()))

HS.rotate_base = orig_rotate

# Solid color / None source pauses cleanly and stops timer
ctrl.set_mode("slow")
ctrl.set_source(None)
st_none = ctrl.status()
check("no image (solid color): timer stopped, paused=True, pause_reason='no_image'",
      not ctrl.timer.isActive() and st_none["paused"] is True and st_none["pause_reason"] == "no_image", st_none)

# Wallpaper change rebuilds base + bbox and continues cleanly
blue_qi = QImage(40, 30, QImage.Format.Format_RGB32)
blue_qi.fill(QColor(0, 0, 255))
frames.clear()
ctrl.set_source(blue_qi, dpr=1.0)
ok2 = pump(1.0, lambda: len(frames) >= 1)
check("wallpaper change rebuilds base + bbox and continues hue shifting on new image",
      ok2 and ctrl.status()["bbox"] == [0, 0, 40, 30]
      and frames[0][0].pixelColor(10, 10).getRgb()[:3] == (255, 0, 0),
      (ctrl.status(), frames[0][0].pixelColor(10, 10).getRgb()[:3] if frames else None))
ctrl.set_mode("off")

# =============================================================================================
# 5. CLI (--keys, --get, --set, --status) & config validation
# =============================================================================================
cli_env = dict(os.environ)


def desk_cli(*args):
    return subprocess.run([sys.executable, os.path.join(ROOT, "desktop.py")] + list(args),
                          env=cli_env, cwd=ROOT, capture_output=True, text=True, timeout=30)


r_keys = desk_cli("--keys", "--json")
keys_json = json.loads(r_keys.stdout) if r_keys.returncode == 0 else {}
check("CLI --keys --json includes wallpaper_hue_shift with choices and default 'off'",
      r_keys.returncode == 0
      and keys_json.get("wallpaper_hue_shift", {}).get("default") == "off"
      and keys_json.get("wallpaper_hue_shift", {}).get("choices") == ["off", "slow", "medium", "fast"],
      keys_json.get("wallpaper_hue_shift"))

r_get0 = desk_cli("--get", "wallpaper_hue_shift")
check("CLI --get wallpaper_hue_shift defaults to 'off'",
      r_get0.returncode == 0 and json.loads(r_get0.stdout) == "off", (r_get0.returncode, r_get0.stdout))

for mode in ("slow", "medium", "fast", "off"):
    rs = desk_cli("--set", "wallpaper_hue_shift=" + mode)
    rg = desk_cli("--get", "wallpaper_hue_shift")
    rst = desk_cli("--status")
    st_j = json.loads(rst.stdout) if rst.returncode == 0 else {}
    check("CLI --set wallpaper_hue_shift=%s -> --get and --status report %s" % (mode, mode),
          rs.returncode == 0 and rg.returncode == 0 and json.loads(rg.stdout) == mode
          and rst.returncode == 0 and (st_j.get("settings") or {}).get("wallpaper_hue_shift") == mode,
          (rs.returncode, rs.stderr, rg.stdout, st_j.get("settings")))

r_bad = desk_cli("--set", "wallpaper_hue_shift=turbo")
check("CLI --set wallpaper_hue_shift=turbo rejected with non-zero exit and clear error",
      r_bad.returncode != 0 and "must be one of" in r_bad.stderr, (r_bad.returncode, r_bad.stderr))

# Config validation accepts valid modes and rejects invalid mode
cfg_ok = C._valid(C.merged(C.defaults(), {"wallpaper_hue_shift": "medium"}))
check("config._valid accepts valid wallpaper_hue_shift", cfg_ok["wallpaper_hue_shift"] == "medium")
bad_raised = False
try:
    C._valid(C.merged(C.defaults(), {"wallpaper_hue_shift": "ludicrous"}))
except ValueError:
    bad_raised = True
check("config._valid rejects invalid wallpaper_hue_shift", bad_raised)

# =============================================================================================
# 6. DesktopView integration & Personalize UI
# =============================================================================================
import bridge  # noqa: E402
import layout as L  # noqa: E402
import personalize as P  # noqa: E402
from view import DesktopView  # noqa: E402

pic_path = os.path.join(SB, "test_red.png")
pic_im = Image.new("RGB", (64, 48), (0, 0, 0))
for y in range(8, 40):
    for x in range(8, 56):
        pic_im.putpixel((x, y), (220, 20, 30))
pic_im.save(pic_path)

ex_cfg = bridge.setup(app)
settings, _err = C.load()
host = bridge.Host(ex_cfg, os.path.join(H, "Desktop"))
view = DesktopView(host, settings, L.Store(C.POSITIONS))
view.hue_shift._cadence = {"slow": (120.0, 25), "medium": (120.0, 20), "fast": (120.0, 15)}
view.hue_shift._pause_fn = lambda: None
view.resize(64, 48)
view.show()
view.change({"wallpaper": {"image": pic_path, "mode": "picture", "style": "stretch"}})
loaded = pump(1.5, lambda: view._wall_orig is not None)
check("DesktopView loads test picture wallpaper", loaded and view._wall is view._wall_orig)

# Open Personalize and verify Ambient hue shift UI
dlg = P.show(view)
pump(0.2)
check("Personalize shows 'Ambient hue shift' label and hint",
      dlg.hue_shift_part.isVisible()
      and dlg.hue_shift_label.text() == "Ambient hue shift"
      and dlg.hue_shift_hint.text() == "Subtle zero-compositor colour cycle; auto-pauses in games & fullscreen"
      and set(dlg.hue_shift_btns) == {"off", "slow", "medium", "fast"}
      and dlg.hue_shift_btns["off"].isChecked(),
      (dlg.hue_shift_label.text(), dlg.hue_shift_hint.text(), sorted(dlg.hue_shift_btns)))

# Click Fast in Personalize -> writes config, starts hue shifting, updates _wall
dlg.hue_shift_btns["fast"].click()
shifted = pump(1.5, lambda: view.hue_shift.angle > 0.0 and view._wall is not view._wall_orig)
st_v = view.status()
check("Personalize 'Fast' click enables live hue shift and updates wallpaper pixmap",
      shifted and view.cfg["wallpaper_hue_shift"] == "fast"
      and dlg.hue_shift_btns["fast"].isChecked()
      and st_v["hue_shift"]["mode"] == "fast"
      and st_v["hue_shift"]["active"] is True
      and st_v["hue_shift"]["angle"] > 0.0
      and st_v["wallpaper"]["hue_shift"]["mode"] == "fast",
      st_v["hue_shift"])

# External config change updates Personalize buttons live
view.change({"wallpaper_hue_shift": "medium"})
pump(0.1)
check("External wallpaper_hue_shift='medium' syncs Personalize button live",
      dlg.hue_shift_btns["medium"].isChecked() and not dlg.hue_shift_btns["fast"].isChecked())

# Click Off in Personalize -> resets angle to 0 and restores exact unmodified wallpaper
dlg.hue_shift_btns["off"].click()
pump(0.15)
st_off = view.status()
check("Personalize 'Off' click restores original unmodified wallpaper and angle=0",
      view.cfg["wallpaper_hue_shift"] == "off"
      and view._wall is view._wall_orig
      and st_off["hue_shift"]["mode"] == "off"
      and st_off["hue_shift"]["angle"] == 0.0
      and not view.hue_shift.timer.isActive(),
      st_off["hue_shift"])

# Switching to Solid color hides hue_shift_part; back to Picture shows it
view.change({"wallpaper": {"image": "", "mode": "color", "color": "#102030"}})
pump(0.1)
check("Solid color mode hides Ambient hue shift control", not dlg.hue_shift_part.isVisible())
view.change({"wallpaper": {"image": pic_path, "mode": "picture"}})
pump(0.2)
check("Picture mode shows Ambient hue shift control again", dlg.hue_shift_part.isVisible())

dlg.close()
pump(0.1)
finish()
