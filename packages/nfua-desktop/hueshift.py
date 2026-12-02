"""Slow ambient wallpaper hue shift: luminance-preserving Rodrigues RGB hue rotation on a
background worker thread, with non-black bounding-box fast path and zero-overhead auto-pause.

Pure math / Pillow helpers and auto-pause checks need no Qt; `HueShiftController` owns the
single-shot QTimer and daemon worker dispatch for `DesktopView`.
"""
import ctypes
import ctypes.util
import json
import math
import os
import threading

try:
    from PIL import Image
except ImportError:
    Image = None

MODES = ("off", "slow", "medium", "fast")

# (step_deg, interval_ms): smooth 2.0-degree steps around the 360-degree hue circle:
#   slow   = 180 * 1.667 s ~= 300 s (~5 min full cycle)
#   medium = 180 * 0.667 s ~= 120 s (~2 min full cycle)
#   fast   = 180 * 0.333 s ~=  60 s (~1 min full cycle)
CADENCE = {
    "slow": (2.0, 1667),
    "medium": (2.0, 667),
    "fast": (2.0, 333),
}

PAUSE_RECHECK_MS = 3000
DPMS_MODE_ON = 0
EXCLUDED_COVER_CLASSES = frozenset({"nfua-desktop", "xfdesktop", "nfua-taskbar", "xfce4-panel"})
_SQRT3 = math.sqrt(3.0)
_MAX_STATE_BYTES = 1 << 20
_LOCK_CACHE_LIMIT = 16

_lock_cache_lock = threading.Lock()
_lock_state_cache = {}          # path -> ((dev, ino, mtime_ns, size), bool)

_xext_lock = threading.Lock()
_xext_lib = None
_xext_loaded = False
_dpms_ext_cache = {}            # display pointer int -> bool


# =============================================================================================
# Pure Rodrigues RGB hue-rotation math & Pillow fast path
# =============================================================================================
def hue_matrix(deg):
    """3x3 Rodrigues rotation matrix around the unit neutral (1, 1, 1) / sqrt(3) axis.

    Properties:
      - Row sums == 1.0 and column sums == 1.0, so every neutral grey (c, c, c) including
        #000000 black, #808080 grey, and #ffffff white is an exact fixed point, and mean
        channel luminance (R + G + B) / 3 is preserved.
      - 0 deg and 360 deg give the exact identity matrix.
      - +120 deg cycles R -> G -> B -> R; +240 deg cycles R -> B -> G -> R.
    """
    rad = math.radians(float(deg) % 360.0)
    c = math.cos(rad)
    s = math.sin(rad)
    a = (1.0 - c) / 3.0
    b = s / _SQRT3
    d = c + a
    p = a + b
    m = a - b
    return (
        (d, m, p),
        (p, d, m),
        (m, p, d),
    )


def hue_matrix12(deg):
    """12-tuple matrix for Pillow's fast C `Image.convert('RGB', matrix12)`."""
    r, g, b = hue_matrix(deg)
    return (
        r[0], r[1], r[2], 0.0,
        g[0], g[1], g[2], 0.0,
        b[0], b[1], b[2], 0.0,
    )


def apply_matrix_rgb(r, g, b, deg):
    """Apply the 3x3 Rodrigues hue matrix to an (r, g, b) triple -> float (r', g', b')."""
    row_r, row_g, row_b = hue_matrix(deg)
    return (
        row_r[0] * r + row_r[1] * g + row_r[2] * b,
        row_g[0] * r + row_g[1] * g + row_g[2] * b,
        row_b[0] * r + row_b[1] * g + row_b[2] * b,
    )


class HueBase:
    """Cached scaled RGB Pillow image and its precomputed non-black bounding box."""
    __slots__ = ("image", "size", "bbox", "crop", "full_frame")

    def __init__(self, pil_img):
        rgb = pil_img if pil_img.mode == "RGB" else pil_img.convert("RGB")
        self.image = rgb
        self.size = rgb.size
        w, h = self.size
        bbox = rgb.getbbox()
        self.bbox = bbox
        self.full_frame = (bbox == (0, 0, w, h))
        if bbox is None or self.full_frame:
            self.crop = None
        else:
            self.crop = rgb.crop(bbox)


def rotate_base(base, deg):
    """Hue-rotate a precomputed `HueBase` by `deg` degrees -> new RGB `PIL.Image`.

    When the non-black `bbox` is smaller than the full frame, rotates only the cropped bbox
    in C and pastes it onto a clean copy of the base image.
    """
    angle = float(deg) % 360.0
    if angle == 0.0 or base.bbox is None:
        return base.image.copy()
    mat12 = hue_matrix12(angle)
    if base.crop is not None:
        rot_crop = base.crop.convert("RGB", mat12)
        out = base.image.copy()
        out.paste(rot_crop, base.bbox[:2])
        return out
    return base.image.convert("RGB", mat12)


def qimage_to_pil(qimg):
    """Convert a Qt `QImage` into an owned RGB `PIL.Image` (handles row stride padding)."""
    if Image is None:
        raise RuntimeError("Pillow is not installed")
    from PyQt6.QtGui import QImage
    rgb_qi = qimg if qimg.format() == QImage.Format.Format_RGB888 else \
        qimg.convertToFormat(QImage.Format.Format_RGB888)
    w, h = rgb_qi.width(), rgb_qi.height()
    if w <= 0 or h <= 0:
        raise ValueError("empty QImage")
    ptr = rgb_qi.constBits()
    ptr.setsize(rgb_qi.sizeInBytes())
    bpl = rgb_qi.bytesPerLine()
    return Image.frombuffer("RGB", (w, h), bytes(ptr), "raw", "RGB", bpl, 1).copy()


def pil_to_qimage(pil_img):
    """Convert a `PIL.Image` into an owned `QImage` (Format_RGB888)."""
    from PyQt6.QtGui import QImage
    rgb = pil_img if pil_img.mode == "RGB" else pil_img.convert("RGB")
    w, h = rgb.size
    if w <= 0 or h <= 0:
        return QImage()
    raw = rgb.tobytes("raw", "RGB")
    return QImage(raw, w, h, w * 3, QImage.Format.Format_RGB888).copy()


# =============================================================================================
# Zero-overhead auto-pause checks (pure, fail-open, injectable for unit tests)
# =============================================================================================
def check_game_mode(environ=None, state_file=None):
    """True when `nfua-gamemode`'s runtime state file reports Game Mode active."""
    try:
        from nfua_common import gameactive
        return bool(gameactive.is_game_mode_active(environ=environ, state_file=state_file))
    except Exception:
        return False


def lockscreen_state_path(environ=None, state_file=None):
    """Path to `nfua-lockscreen`'s state.json, or None when unavailable."""
    if state_file is not None:
        return state_file or None
    try:
        from nfua_common import paths
        return paths.state_dir("lockscreen", "state.json", environ=environ)
    except Exception:
        env = os.environ if environ is None else environ
        base = env.get("XDG_STATE_HOME")
        if not base:
            home = env.get("HOME") or os.path.expanduser("~")
            base = os.path.join(home, ".local", "state")
        return os.path.join(base, "nfua", "lockscreen", "state.json")


def is_session_locked(environ=None, state_file=None):
    """True when `nfua-lockscreen`'s state file reports the session is locked or locking."""
    path = lockscreen_state_path(environ=environ, state_file=state_file)
    if not path:
        return False
    try:
        st = os.stat(path)
    except OSError:
        with _lock_cache_lock:
            _lock_state_cache.pop(path, None)
        return False
    sig = (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)
    with _lock_cache_lock:
        cached = _lock_state_cache.get(path)
        if cached is not None and cached[0] == sig:
            return cached[1]
    locked = False
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            raw = f.read(_MAX_STATE_BYTES)
        data = json.loads(raw) if raw.strip() else None
        if isinstance(data, dict):
            locked = bool(data.get("locked") is True or data.get("locking") is True)
    except (OSError, ValueError, TypeError):
        locked = False
    with _lock_cache_lock:
        if len(_lock_state_cache) >= _LOCK_CACHE_LIMIT:
            _lock_state_cache.clear()
        _lock_state_cache[path] = (sig, locked)
    return locked


def clear_lock_cache():
    """Clear the stat cache for lockscreen state reads."""
    with _lock_cache_lock:
        _lock_state_cache.clear()


def _xext():
    global _xext_lib, _xext_loaded
    with _xext_lock:
        if _xext_loaded:
            return _xext_lib
        _xext_loaded = True
        try:
            name = ctypes.util.find_library("Xext") or "libXext.so.6"
            lib = ctypes.CDLL(name)
            lib.DPMSQueryExtension.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_int),
            ]
            lib.DPMSQueryExtension.restype = ctypes.c_int
            lib.DPMSInfo.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_uint16),
                ctypes.POINTER(ctypes.c_ubyte),
            ]
            lib.DPMSInfo.restype = ctypes.c_int
            _xext_lib = lib
        except OSError:
            _xext_lib = None
        return _xext_lib


def query_dpms_x11(xw=None, display=None):
    """Query X11 DPMSInfo -> (power_level, enabled) or None if unavailable / offscreen."""
    if xw is None:
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen" or not os.environ.get("DISPLAY"):
            return None
        try:
            from nfua_common import x11
            if not x11.platform_is_x11():
                return None
            xw = x11.cached_wins(display)
        except Exception:
            return None
    if xw is None or not getattr(xw, "ok", False) or not getattr(xw, "d", None):
        return None
    lib = _xext()
    if lib is None:
        return None
    lock = getattr(xw, "_lock", None)
    try:
        if lock is not None:
            lock.acquire()
        try:
            dpy = xw.d
            if not dpy:
                return None
            key = int(dpy)
            supported = _dpms_ext_cache.get(key)
            if supported is None:
                ev, er = ctypes.c_int(), ctypes.c_int()
                supported = bool(lib.DPMSQueryExtension(dpy, ctypes.byref(ev), ctypes.byref(er)))
                if len(_dpms_ext_cache) > 16:
                    _dpms_ext_cache.clear()
                _dpms_ext_cache[key] = supported
            if not supported:
                return None
            level = ctypes.c_uint16(0)
            state = ctypes.c_ubyte(0)
            if not lib.DPMSInfo(dpy, ctypes.byref(level), ctypes.byref(state)):
                return None
            return int(level.value), bool(state.value)
        finally:
            if lock is not None:
                lock.release()
    except Exception:
        return None


def is_dpms_off(xw=None, display=None, dpms_query=None):
    """True when X11 DPMS is enabled and power_level != DPMSModeOn; fail-open if unavailable."""
    try:
        res = dpms_query() if dpms_query is not None else query_dpms_x11(xw=xw, display=display)
    except Exception:
        return False
    if res is None:
        return False
    level, enabled = res
    return bool(enabled) and int(level) != DPMS_MODE_ON


def _overlap_ratio_pct(wx, wy, ww, wh, mx, my, mw, mh):
    if mw <= 0 or mh <= 0 or ww <= 0 or wh <= 0:
        return 0
    ix1 = max(wx, mx)
    iy1 = max(wy, my)
    ix2 = min(wx + ww, mx + mw)
    iy2 = min(wy + wh, my + mh)
    if ix2 <= ix1 or iy2 <= iy1:
        return 0
    return ((ix2 - ix1) * (iy2 - iy1) * 100) // (mw * mh)


def window_cover_reason(xw=None, display=None, exclude_classes=None):
    """Return 'fullscreen', 'maximized', or None by inspecting X11 EWMH window states.

    Handles headless/offscreen/missing X safely (returns None). Accepts an injectable `xw`
    object matching `nfua_common.x11.XWins` for unit tests.
    """
    min_xid = 0x100000
    all_desktops = 0xFFFFFFFF
    if xw is None:
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen" or not os.environ.get("DISPLAY"):
            return None
        try:
            from nfua_common import x11
            if not x11.platform_is_x11():
                return None
            min_xid = x11.MIN_CLIENT_XID
            all_desktops = x11.ALL_DESKTOPS
            xw = x11.cached_wins(display)
        except Exception:
            return None
    if xw is None or not getattr(xw, "ok", False):
        return None
    try:
        excl = EXCLUDED_COVER_CLASSES if exclude_classes is None else frozenset(
            str(c).strip().lower() for c in exclude_classes if c and str(c).strip()
        )
        mons = list(xw.monitors() or [])
        root = getattr(xw, "root", 0)
        cur_desks = xw.cardinals(root, "_NET_CURRENT_DESKTOP") if root else []
        cur_desk = cur_desks[0] if cur_desks else None

        a_desktop = xw.atom("_NET_WM_WINDOW_TYPE_DESKTOP")
        a_dock = xw.atom("_NET_WM_WINDOW_TYPE_DOCK")
        a_fs = xw.atom("_NET_WM_STATE_FULLSCREEN")
        a_max_h = xw.atom("_NET_WM_STATE_MAXIMIZED_HORZ")
        a_max_v = xw.atom("_NET_WM_STATE_MAXIMIZED_VERT")
        a_hidden = xw.atom("_NET_WM_STATE_HIDDEN")

        def inspect_win(wid):
            if not wid or wid < min_xid:
                return None, None
            wtypes = xw.cardinals(wid, "_NET_WM_WINDOW_TYPE")
            if wtypes and ((a_desktop and a_desktop in wtypes) or (a_dock and a_dock in wtypes)):
                return None, None
            res_name, res_class = xw.wm_class(wid)
            if res_name.lower() in excl or res_class.lower() in excl:
                return None, None
            if cur_desk is not None:
                wdesk = xw.cardinals(wid, "_NET_WM_DESKTOP")
                if wdesk and wdesk[0] != cur_desk and wdesk[0] != all_desktops:
                    return None, None
            geom = xw.window_geometry(wid)
            if geom is None:
                return None, None
            wx, wy, ww, wh, viewable = geom
            if not viewable or ww <= 0 or wh <= 0:
                return None, None
            states = xw.cardinals(wid, "_NET_WM_STATE") or []
            if a_hidden and a_hidden in states:
                return None, None
            if a_fs and a_fs in states:
                return "fullscreen", geom
            for mx, my, mw, mh in mons:
                if _overlap_ratio_pct(wx, wy, ww, wh, mx, my, mw, mh) >= 99:
                    return "fullscreen", geom
            if a_max_h and a_max_v and a_max_h in states and a_max_v in states:
                return "maximized", geom
            return None, geom

        # Fast path: active window first
        act = xw.active_window()
        covered_mons = set()
        seen = set()
        if act:
            seen.add(act)
            kind, geom = inspect_win(act)
            if kind == "fullscreen":
                return "fullscreen"
            if kind == "maximized":
                if len(mons) <= 1:
                    return "maximized"
                wx, wy, ww, wh, _v = geom
                for idx, (mx, my, mw, mh) in enumerate(mons):
                    if _overlap_ratio_pct(wx, wy, ww, wh, mx, my, mw, mh) >= 80:
                        covered_mons.add(idx)
                if len(covered_mons) >= len(mons):
                    return "maximized"

        # Client list check (catches maximized/fullscreen windows behind small dialogs)
        clients = xw.cardinals(root, "_NET_CLIENT_LIST") if root else []
        for wid in clients:
            if wid in seen:
                continue
            seen.add(wid)
            kind, geom = inspect_win(wid)
            if kind == "fullscreen":
                return "fullscreen"
            if kind == "maximized":
                if len(mons) <= 1:
                    return "maximized"
                wx, wy, ww, wh, _v = geom
                for idx, (mx, my, mw, mh) in enumerate(mons):
                    if _overlap_ratio_pct(wx, wy, ww, wh, mx, my, mw, mh) >= 80:
                        covered_mons.add(idx)
                if len(covered_mons) >= len(mons):
                    return "maximized"
    except Exception:
        return None
    return None


def pause_reason(game_mode_fn=None, locked_fn=None, dpms_off_fn=None, window_cover_fn=None):
    """Evaluate all auto-pause conditions in cheapest-first order -> reason string or None."""
    checks = (
        ("game_mode", game_mode_fn or check_game_mode),
        ("locked", locked_fn or is_session_locked),
        ("dpms_off", dpms_off_fn or is_dpms_off),
    )
    for reason, fn in checks:
        try:
            if fn():
                return reason
        except Exception:
            pass
    try:
        cover = (window_cover_fn or window_cover_reason)()
        if cover:
            return str(cover)
    except Exception:
        pass
    return None


# =============================================================================================
# Qt Controller (single-shot timer + background worker thread)
# =============================================================================================
def _make_controller_class():
    from PyQt6 import sip
    from PyQt6.QtCore import QObject, QTimer, pyqtSignal

    class HueShiftController(QObject):
        """Drives ambient wallpaper hue shifting on a background worker thread.

        Emits `frameReady(QImage, dpr, angle)` on the main GUI thread for each rendered step
        and `restoreOriginal()` when turned off so the unmodified wallpaper is restored.
        """
        frameReady = pyqtSignal(object, float, float)
        restoreOriginal = pyqtSignal()
        _workerBaseReady = pyqtSignal(int, object)
        _workerFrameReady = pyqtSignal(int, float, object)

        def __init__(self, parent=None, pause_fn=None, cadence=None,
                     pause_recheck_ms=PAUSE_RECHECK_MS, has_pillow=None):
            super().__init__(parent)
            self.mode = "off"
            self.angle = 0.0
            self.paused = False
            self.pause_reason = None
            self._dpr = 1.0
            self._base = None
            self._has_source = False
            self._building_base = False
            self._busy = False
            self._gen = 0
            self._pause_fn = pause_fn or pause_reason
            self._cadence = cadence or CADENCE
            self._pause_recheck_ms = int(pause_recheck_ms)
            self._has_pillow = (Image is not None) if has_pillow is None else bool(has_pillow)
            self.timer = QTimer(self)
            self.timer.setSingleShot(True)
            self.timer.timeout.connect(self._tick)
            self._workerBaseReady.connect(self._on_base_ready)
            self._workerFrameReady.connect(self._on_frame_ready)

        def needs_source(self):
            return self.mode != "off" and self._base is None and not self._building_base

        def _check_pause(self):
            try:
                return self._pause_fn()
            except Exception:
                return None

        def invalidate_base(self):
            """Cancel any in-flight worker work because a new wallpaper is starting to load."""
            self._gen += 1
            self._base = None
            self._building_base = False
            self._busy = False
            self.timer.stop()

        def set_mode(self, mode):
            mode = mode if mode in MODES else "off"
            if mode == "off":
                was_on = (self.mode != "off") or (self.angle != 0.0) or (self._base is not None)
                self.mode = "off"
                self._gen += 1
                self.timer.stop()
                self._busy = False
                self._building_base = False
                self._base = None
                self.angle = 0.0
                self.paused = False
                self.pause_reason = None
                if was_on:
                    self.restoreOriginal.emit()
                return
            changed = (mode != self.mode)
            self.mode = mode
            if not self._has_pillow:
                self.timer.stop()
                self.paused = True
                self.pause_reason = "no_pillow"
                return
            if not self._has_source:
                self.timer.stop()
                self.paused = True
                self.pause_reason = "no_image"
                return
            if self._base is not None and (changed or (not self.timer.isActive() and not self._busy)):
                self._schedule_next()

        def set_source(self, qimg, dpr=1.0):
            """Update the base wallpaper image (or None for solid color / no picture)."""
            self._gen += 1
            self._busy = False
            self._building_base = False
            self._base = None
            self.angle = 0.0
            self._dpr = float(dpr or 1.0)
            self.timer.stop()
            if qimg is None or qimg.isNull() or qimg.width() <= 0 or qimg.height() <= 0:
                self._has_source = False
                if self.mode != "off":
                    self.paused = True
                    self.pause_reason = "no_image"
                else:
                    self.paused = False
                    self.pause_reason = None
                return
            self._has_source = True
            if self.mode == "off":
                self.paused = False
                self.pause_reason = None
                return
            if not self._has_pillow:
                self.paused = True
                self.pause_reason = "no_pillow"
                return
            img_copy = qimg.copy()
            gen = self._gen
            self._building_base = True

            def work():
                try:
                    base = HueBase(qimage_to_pil(img_copy))
                except Exception as ex:
                    base = ex
                try:
                    self._workerBaseReady.emit(gen, base)
                except RuntimeError:
                    pass

            threading.Thread(target=work, name="nfua-hueshift-base", daemon=True).start()

        def _on_base_ready(self, gen, result):
            if sip.isdeleted(self) or gen != self._gen or self.mode == "off":
                return
            self._building_base = False
            if isinstance(result, Exception) or result is None:
                self._base = None
                self.paused = True
                self.pause_reason = "error"
                return
            self._base = result
            if self._base.bbox is None:
                self.paused = True
                self.pause_reason = "solid_black"
                self.timer.stop()
                return
            self._schedule_next()

        def _schedule_next(self):
            if self.mode == "off" or self._base is None or self._base.bbox is None:
                self.timer.stop()
                return
            why = self._check_pause()
            if why:
                self.paused = True
                self.pause_reason = why
                self.timer.start(self._pause_recheck_ms)
                return
            self.paused = False
            self.pause_reason = None
            _step, iv = self._cadence[self.mode]
            self.timer.start(iv)

        def _tick(self):
            if self.mode == "off" or self._base is None or self._base.bbox is None or self._busy:
                return
            why = self._check_pause()
            if why:
                self.paused = True
                self.pause_reason = why
                self.timer.start(self._pause_recheck_ms)
                return
            self.paused = False
            self.pause_reason = None
            step, _iv = self._cadence[self.mode]
            next_angle = (self.angle + step) % 360.0
            gen = self._gen
            base = self._base
            self._busy = True

            def work():
                try:
                    rotated = rotate_base(base, next_angle)
                    out = pil_to_qimage(rotated)
                except Exception as ex:
                    out = ex
                try:
                    self._workerFrameReady.emit(gen, next_angle, out)
                except RuntimeError:
                    pass

            threading.Thread(target=work, name="nfua-hueshift-step", daemon=True).start()

        def _on_frame_ready(self, gen, angle, result):
            if sip.isdeleted(self):
                return
            if gen != self._gen or self.mode == "off":
                return
            self._busy = False
            if isinstance(result, Exception) or result is None:
                self._schedule_next()
                return
            why = self._check_pause()
            if why:
                self.paused = True
                self.pause_reason = why
                self.timer.start(self._pause_recheck_ms)
                return
            self.angle = angle
            self.frameReady.emit(result, self._dpr, angle)
            self._schedule_next()

        def status(self):
            step, iv = self._cadence.get(self.mode, (0.0, 0))
            active = (self.mode != "off" and not self.paused and self._base is not None
                      and self._base.bbox is not None)
            return {
                "mode": self.mode,
                "active": active,
                "paused": bool(self.mode != "off" and self.paused),
                "pause_reason": self.pause_reason if self.mode != "off" else None,
                "angle": round(self.angle, 2),
                "step_deg": step,
                "interval_ms": iv,
                "bbox": list(self._base.bbox) if (self._base is not None and self._base.bbox is not None) else None,
            }

    return HueShiftController


_ControllerClass = None


def HueShiftController(*args, **kwargs):
    """Instantiate the Qt `HueShiftController` (lazily imports PyQt6 so math helpers stay headless)."""
    global _ControllerClass
    if _ControllerClass is None:
        _ControllerClass = _make_controller_class()
    return _ControllerClass(*args, **kwargs)
