"""The PRIMARY output's size and physical DPI (RandR through ctypes), and the "auto" scale from them.

The whole root window says nothing about one screen: two 1080p monitors side by side or a 3440 px
ultrawide are as wide as a 4K screen. So the scale comes from the primary output alone: its pixels
and its physical size (millimetres from the monitor's EDID). Screens that report no size or a
nonsense one (VMs, projectors) are judged by their height only. Never raises: no RandR = the root.
"""
import ctypes
import ctypes.util
import os
import sys

RR_ROTATE_90, RR_ROTATE_270 = 2, 8
RR_CONNECTED = 0
FIT_MIN_HEIGHT = 720


def _scale_mod():
    try:
        from nfua_common import scale
        return scale
    except ImportError:
        root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
        cand = os.path.join(os.path.dirname(root), "nfua-common")
        if os.path.isdir(os.path.join(cand, "nfua_common")) and cand not in sys.path:
            sys.path.insert(0, cand)
            try:
                from nfua_common import scale
                return scale
            except ImportError:
                return None
        return None


class _Res(ctypes.Structure):
    _fields_ = [("timestamp", ctypes.c_ulong), ("configTimestamp", ctypes.c_ulong),
                ("ncrtc", ctypes.c_int), ("crtcs", ctypes.POINTER(ctypes.c_ulong)),
                ("noutput", ctypes.c_int), ("outputs", ctypes.POINTER(ctypes.c_ulong)),
                ("nmode", ctypes.c_int), ("modes", ctypes.c_void_p)]


class _Output(ctypes.Structure):
    _fields_ = [("timestamp", ctypes.c_ulong), ("crtc", ctypes.c_ulong), ("name", ctypes.c_char_p),
                ("nameLen", ctypes.c_int), ("mm_width", ctypes.c_ulong), ("mm_height", ctypes.c_ulong),
                ("connection", ctypes.c_ushort), ("subpixel_order", ctypes.c_ushort),
                ("ncrtc", ctypes.c_int), ("crtcs", ctypes.c_void_p), ("nclone", ctypes.c_int),
                ("clones", ctypes.c_void_p), ("nmode", ctypes.c_int), ("npreferred", ctypes.c_int),
                ("modes", ctypes.c_void_p)]


class _Crtc(ctypes.Structure):
    _fields_ = [("timestamp", ctypes.c_ulong), ("x", ctypes.c_int), ("y", ctypes.c_int),
                ("width", ctypes.c_uint), ("height", ctypes.c_uint), ("mode", ctypes.c_ulong),
                ("rotation", ctypes.c_ushort), ("noutput", ctypes.c_int), ("outputs", ctypes.c_void_p),
                ("rotations", ctypes.c_ushort), ("npossible", ctypes.c_int), ("possible", ctypes.c_void_p)]


def _lib():
    rr = ctypes.cdll.LoadLibrary(ctypes.util.find_library("Xrandr") or "libXrandr.so.2")
    rr.XRRGetScreenResourcesCurrent.restype = ctypes.POINTER(_Res)
    rr.XRRGetScreenResourcesCurrent.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    rr.XRRGetOutputPrimary.restype = ctypes.c_ulong
    rr.XRRGetOutputPrimary.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    rr.XRRGetOutputInfo.restype = ctypes.POINTER(_Output)
    rr.XRRGetOutputInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(_Res), ctypes.c_ulong]
    rr.XRRGetCrtcInfo.restype = ctypes.POINTER(_Crtc)
    rr.XRRGetCrtcInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(_Res), ctypes.c_ulong]
    for f in ("XRRFreeScreenResources", "XRRFreeOutputInfo", "XRRFreeCrtcInfo"):
        getattr(rr, f).argtypes = [ctypes.c_void_p]
    return rr


def outputs(display, root):
    """[{name, x, y, w, h, mm_w, mm_h, primary}] of the active outputs (rotation applied to mm)."""
    rr = _lib()
    res = rr.XRRGetScreenResourcesCurrent(display, root)
    if not res:
        return []
    out = []
    try:
        primary = rr.XRRGetOutputPrimary(display, root)
        for i in range(res.contents.noutput):
            oid = res.contents.outputs[i]
            o = rr.XRRGetOutputInfo(display, res, oid)
            if not o:
                continue
            try:
                oc = o.contents
                if oc.connection != RR_CONNECTED or not oc.crtc:
                    continue
                c = rr.XRRGetCrtcInfo(display, res, oc.crtc)
                if not c:
                    continue
                try:
                    cc = c.contents
                    mw, mh = oc.mm_width, oc.mm_height
                    if cc.rotation & (RR_ROTATE_90 | RR_ROTATE_270):
                        mw, mh = mh, mw
                    if cc.width and cc.height:
                        out.append({"name": (oc.name or b"").decode(errors="replace"), "x": cc.x, "y": cc.y,
                                    "w": cc.width, "h": cc.height, "mm_w": mw, "mm_h": mh,
                                    "primary": oid == primary})
                finally:
                    rr.XRRFreeCrtcInfo(c)
            finally:
                rr.XRRFreeOutputInfo(o)
    finally:
        rr.XRRFreeScreenResources(res)
    return out


def pick_primary(outs):
    """The primary output; without one (LightDM rarely sets it), the one at 0,0, else the first."""
    mod = _scale_mod()
    if mod is not None:
        return mod.pick_primary(outs)
    for test in (lambda o: o["primary"], lambda o: (o["x"], o["y"]) == (0, 0), lambda o: True):
        for o in outs:
            if test(o):
                return o
    return None


def dpi(o):
    """Physical DPI across the width, or None when the monitor reports no believable size."""
    if not o or not o.get("mm_w") or not o.get("mm_h"):
        return None
    d = o["w"] * 25.4 / o["mm_w"]
    dv = o["h"] * 25.4 / o["mm_h"]
    if not (50 <= d <= 600) or abs(d - dv) > 0.2 * d:        # 160x90 cm "TV" EDIDs, VMs: not believable
        return None
    return d


def auto_scale(o):
    """1 .. 3 in steps of 0.25: shared rule with nfua_common.scale.fit_scale."""
    if not o:
        return 1.0
    mod = _scale_mod()
    if mod is not None:
        return mod.fit_scale(o.get("w", 0), o.get("h", 0), o.get("mm_w", 0), o.get("mm_h", 0))
    d = dpi(o)
    if d is None:
        s = 2.0 if o["h"] >= 2000 else 1.0
    else:
        s = int((d / 96.0 + 0.05) * 4) / 4.0
    s = max(1.0, min(3.0, s))
    while s > 1.0 and o["h"] / s < FIT_MIN_HEIGHT:
        s -= 0.25
    return s


def fit_outputs(outs):
    """Active-CRTC primary-first scale with multi-monitor FIT_MIN_HEIGHT clamp."""
    if not outs:
        return 1.0
    mod = _scale_mod()
    if mod is not None:
        return mod.fit_outputs(outs)
    s = auto_scale(pick_primary(outs))
    while s > 1.0 and any(o["h"] / s < FIT_MIN_HEIGHT for o in outs if o.get("h")):
        s -= 0.25
    return s


def primary_scale(x):
    """(scale, description) for the X connection `x` (vendor x11.X); falls back to the root."""
    try:
        outs = outputs(x.d, x.root)
    except (OSError, AttributeError, ValueError):
        outs = []
    o = pick_primary(outs)
    if o is None:
        _rx, _ry, rw, rh = x.geometry(x.root)
        o = {"name": "root", "x": 0, "y": 0, "w": rw, "h": rh, "mm_w": 0, "mm_h": 0, "primary": False}
        outs = [o]
    d = dpi(o)
    s = fit_outputs(outs)
    return s, "%s %dx%d%s -> %g" % (o["name"], o["w"], o["h"], " %.0f dpi" % d if d else " (no size)", s)
