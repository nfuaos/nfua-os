"""Small live pictures of windows for the hover previews.

The compositor is off on this desktop, so a window's content only exists on the screen where it
is not covered. For the windows being previewed the X server is therefore asked to keep each one
in its own off-screen picture (Composite "redirect", automatic mode; undone when the preview
closes). The picture is shrunk by the X server itself (Render, halving steps = clean downscale)
and only the small result is read back, so a 4K window costs about as much as a small one.

Minimized windows have no content at all: for them the last picture taken earlier is shown (one
is taken whenever a window has been in front for a moment), else the preview shows the app icon.
"""
import ctypes
import ctypes.util
from ctypes import POINTER, byref, c_char_p, c_int, c_long, c_uint, c_ulong, c_void_p

import gi
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib   # noqa: E402

import xutil

_x = xutil._x


class XWindowAttributes(ctypes.Structure):
    _fields_ = [("x", c_int), ("y", c_int), ("width", c_int), ("height", c_int), ("border_width", c_int),
                ("depth", c_int), ("visual", c_void_p), ("root", c_ulong), ("c_class", c_int),
                ("bit_gravity", c_int), ("win_gravity", c_int), ("backing_store", c_int),
                ("backing_planes", c_ulong), ("backing_pixel", c_ulong), ("save_under", c_int),
                ("colormap", c_ulong), ("map_installed", c_int), ("map_state", c_int),
                ("all_event_masks", c_long), ("your_event_mask", c_long), ("do_not_propagate_mask", c_long),
                ("override_redirect", c_int), ("screen", c_void_p)]


class XImage(ctypes.Structure):
    _fields_ = [("width", c_int), ("height", c_int), ("xoffset", c_int), ("format", c_int),
                ("data", c_void_p), ("byte_order", c_int), ("bitmap_unit", c_int),
                ("bitmap_bit_order", c_int), ("bitmap_pad", c_int), ("depth", c_int),
                ("bytes_per_line", c_int), ("bits_per_pixel", c_int)]


class XRenderPictureAttributes(ctypes.Structure):
    _fields_ = [("repeat", c_int), ("alpha_map", c_ulong), ("alpha_x_origin", c_int), ("alpha_y_origin", c_int),
                ("clip_x_origin", c_int), ("clip_y_origin", c_int), ("clip_mask", c_ulong),
                ("graphics_exposures", c_int), ("subwindow_mode", c_int), ("poly_edge", c_int),
                ("poly_mode", c_int), ("dither", c_ulong), ("component_alpha", c_int)]


_x.XQueryTree.argtypes = [c_void_p, c_ulong, POINTER(c_ulong), POINTER(c_ulong), POINTER(c_void_p), POINTER(c_uint)]
_x.XGetWindowAttributes.argtypes = [c_void_p, c_ulong, POINTER(XWindowAttributes)]
_x.XCreatePixmap.restype = c_ulong
_x.XCreatePixmap.argtypes = [c_void_p, c_ulong, c_uint, c_uint, c_uint]
_x.XFreePixmap.argtypes = [c_void_p, c_ulong]
_x.XGetImage.restype = POINTER(XImage)
_x.XGetImage.argtypes = [c_void_p, c_ulong, c_int, c_int, c_uint, c_uint, c_ulong, c_int]
_x.XDestroyImage.argtypes = [POINTER(XImage)]

try:
    _xc = ctypes.CDLL(ctypes.util.find_library("Xcomposite") or "libXcomposite.so.1")
    _xr = ctypes.CDLL(ctypes.util.find_library("Xrender") or "libXrender.so.1")
    _xc.XCompositeQueryExtension.argtypes = [c_void_p, POINTER(c_int), POINTER(c_int)]
    _xc.XCompositeRedirectWindow.argtypes = [c_void_p, c_ulong, c_int]
    _xc.XCompositeUnredirectWindow.argtypes = [c_void_p, c_ulong, c_int]
    _xc.XCompositeNameWindowPixmap.restype = c_ulong
    _xc.XCompositeNameWindowPixmap.argtypes = [c_void_p, c_ulong]
    _xr.XRenderFindVisualFormat.restype = c_void_p
    _xr.XRenderFindVisualFormat.argtypes = [c_void_p, c_void_p]
    _xr.XRenderFindStandardFormat.restype = c_void_p
    _xr.XRenderFindStandardFormat.argtypes = [c_void_p, c_int]
    _xr.XRenderCreatePicture.restype = c_ulong
    _xr.XRenderCreatePicture.argtypes = [c_void_p, c_ulong, c_void_p, c_ulong, POINTER(XRenderPictureAttributes)]
    _xr.XRenderFreePicture.argtypes = [c_void_p, c_ulong]
    _xr.XRenderSetPictureTransform.argtypes = [c_void_p, c_ulong, c_void_p]
    _xr.XRenderSetPictureFilter.argtypes = [c_void_p, c_ulong, c_char_p, c_void_p, c_int]
    _xr.XRenderComposite.argtypes = [c_void_p, c_int, c_ulong, c_ulong, c_ulong, c_int, c_int, c_int, c_int,
                                     c_int, c_int, c_uint, c_uint]
except OSError:
    _xc = _xr = None


class Thumbs:
    def __init__(self, x):
        self.x = x
        self.d = x.d
        self.redirected = {}       # client xid -> frame window we asked the server to keep off-screen
        self.cache = {}            # client xid -> (png bytes, w, h): the last picture taken
        ev, er = c_int(), c_int()
        self.live = bool(_xc and _xr and _xc.XCompositeQueryExtension(self.d, byref(ev), byref(er)))
        self.ok = bool(_xr)

    # ---- which X window holds the whole window (frame + content)
    def frame_of(self, xid):
        w = xid
        for _ in range(8):
            root, parent, kids, n = c_ulong(), c_ulong(), c_void_p(), c_uint()
            if not _x.XQueryTree(self.d, w, byref(root), byref(parent), byref(kids), byref(n)):
                return None
            if kids.value:
                _x.XFree(kids)
            if parent.value in (0, root.value):
                return w
            w = parent.value
        return None

    # ---- off-screen keeping, only while a preview shows
    def watch(self, xid):
        if not self.live or xid in self.redirected:
            return
        frame = self.frame_of(xid)
        if frame:
            _xc.XCompositeRedirectWindow(self.d, frame, 0)          # 0 = automatic: still shown as usual
            _x.XSync(self.d, 0)
            self.redirected[xid] = frame

    def release(self, keep=()):
        for xid, frame in list(self.redirected.items()):
            if xid not in keep:
                _xc.XCompositeUnredirectWindow(self.d, frame, 0)
                del self.redirected[xid]
        _x.XSync(self.d, 0)

    def forget(self, xid):
        frame = self.redirected.pop(xid, None)
        if frame:                               # gone from the taskbar but maybe still alive (it changed
            _xc.XCompositeUnredirectWindow(self.d, frame, 0)        # class or workspace); an error on a
            _x.XSync(self.d, 0)                                     # dead window is ignored
        self.cache.pop(xid, None)

    # ---- taking a picture
    def capture(self, xid, max_w, max_h):
        """(png bytes, width, height) of the window, at most max_w x max_h screen px, or the last
        picture taken if it can't be read now (minimized), or None."""
        got = self._grab(xid, max_w, max_h) if self.ok else None
        if got is not None:
            self.cache[xid] = got
        return got or self.cache.get(xid)

    def _grab(self, xid, max_w, max_h):
        before = xutil.X.errors
        frame = self.redirected.get(xid) or self.frame_of(xid)
        if not frame:
            return None
        a = XWindowAttributes()
        if not _x.XGetWindowAttributes(self.d, frame, byref(a)) or a.map_state != 2 or a.width < 8 or a.height < 8:
            return None                                             # not on screen (minimized)
        fmt = _xr.XRenderFindVisualFormat(self.d, a.visual)
        rgb = _xr.XRenderFindStandardFormat(self.d, 1)              # PictStandardRGB24
        if not fmt or not rgb:
            return None
        k = min(max_w / a.width, max_h / a.height, 1.0)
        tw, th = max(1, round(a.width * k)), max(1, round(a.height * k))
        source = frame
        named = 0
        if xid in self.redirected:
            named = _xc.XCompositeNameWindowPixmap(self.d, frame)
            source = named or frame
        pa = XRenderPictureAttributes()
        pa.subwindow_mode = 1                                       # include child windows
        pictures, pixmaps = [], []
        src = _xr.XRenderCreatePicture(self.d, source, fmt, 1 << 8, byref(pa))
        pictures.append(src)
        sw, sh = a.width, a.height
        image = None
        try:
            while True:                                             # halve until the last step is <= 2x
                last = sw <= tw * 2 and sh <= th * 2
                dw, dh = (tw, th) if last else ((sw + 1) // 2, (sh + 1) // 2)
                pm = _x.XCreatePixmap(self.d, self.x.root, dw, dh, 24)
                pixmaps.append(pm)
                dst = _xr.XRenderCreatePicture(self.d, pm, rgb, 0, None)
                pictures.append(dst)
                m = (c_int * 9)(int(sw / dw * 65536), 0, 0, 0, int(sh / dh * 65536), 0, 0, 0, 65536)
                _xr.XRenderSetPictureTransform(self.d, src, m)
                _xr.XRenderSetPictureFilter(self.d, src, b"bilinear", None, 0)
                _xr.XRenderComposite(self.d, 1, src, 0, dst, 0, 0, 0, 0, 0, 0, dw, dh)
                src, sw, sh = dst, dw, dh
                if last:
                    break
            _x.XSync(self.d, 0)
            if xutil.X.errors != before:
                return None
            image = _x.XGetImage(self.d, pixmaps[-1], 0, 0, tw, th, 0xFFFFFFFF, 2)     # ZPixmap
            if not image or xutil.X.errors != before:
                return None
            im = image.contents
            raw = ctypes.string_at(im.data, im.bytes_per_line * im.height)
            if im.bits_per_pixel != 32:
                return None
            rgbb = bytearray(tw * th * 3)
            stride = im.bytes_per_line
            if stride == tw * 4:
                rgbb[0::3], rgbb[1::3], rgbb[2::3] = raw[2::4], raw[1::4], raw[0::4]    # BGRX -> RGB
            else:
                for y in range(th):
                    row = raw[y * stride:y * stride + tw * 4]
                    o = y * tw * 3
                    rgbb[o:o + tw * 3:3], rgbb[o + 1:o + tw * 3:3], rgbb[o + 2:o + tw * 3:3] = \
                        row[2::4], row[1::4], row[0::4]
            pb = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(bytes(rgbb)), GdkPixbuf.Colorspace.RGB,
                                                 False, 8, tw, th, tw * 3)
            ok, png = pb.save_to_bufferv("png", ["compression"], ["1"])
            return (bytes(png), tw, th) if ok else None
        finally:
            if image:
                _x.XDestroyImage(image)
            for p in pictures:
                _xr.XRenderFreePicture(self.d, p)
            for pm in pixmaps:
                _x.XFreePixmap(self.d, pm)
            if named:
                _x.XFreePixmap(self.d, named)
            _x.XSync(self.d, 0)
