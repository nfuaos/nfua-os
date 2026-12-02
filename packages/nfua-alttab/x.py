"""X11 through ctypes on the switcher's own X connection (no extra packages).

Key grabs, window properties, client messages, Composite / Render / Damage for the thumbnails.
GTK keeps its own connection for the panel window; X errors on OUR connection (a window that
just closed, a key somebody else holds) are counted and ignored, GTK's go to GTK as before.
"""
import ctypes
import ctypes.util
import struct
from ctypes import POINTER, byref, c_char, c_char_p, c_int, c_long, c_ubyte, c_uint, c_ulong, c_void_p


def _lib(name, soname):
    return ctypes.CDLL(ctypes.util.find_library(name) or soname)


_x = _lib("X11", "libX11.so.6")


class XKeyEvent(ctypes.Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("window", c_ulong), ("root", c_ulong), ("subwindow", c_ulong), ("time", c_ulong),
                ("x", c_int), ("y", c_int), ("x_root", c_int), ("y_root", c_int),
                ("state", c_uint), ("keycode", c_uint), ("same_screen", c_int)]


class XPropertyEvent(ctypes.Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("window", c_ulong), ("atom", c_ulong), ("time", c_ulong), ("state", c_int)]


class XClientMessageEvent(ctypes.Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("window", c_ulong), ("message_type", c_ulong), ("format", c_int), ("l", c_long * 5)]


class XDamageNotifyEvent(ctypes.Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("drawable", c_ulong), ("damage", c_ulong), ("level", c_int), ("more", c_int)]


class XAnyEvent(ctypes.Structure):
    """The head every event shares. For ConfigureNotify / UnmapNotify / DestroyNotify selected
    with StructureNotifyMask on a window itself, `window` is that window (the event's "event"
    field, which equals its "window" field there)."""
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("window", c_ulong)]


class XEvent(ctypes.Union):
    _fields_ = [("type", c_int), ("xany", XAnyEvent), ("xkey", XKeyEvent), ("xproperty", XPropertyEvent),
                ("xclient", XClientMessageEvent), ("xdamage", XDamageNotifyEvent), ("pad", c_long * 24)]


class XRRMonitorInfo(ctypes.Structure):
    _fields_ = [("name", c_ulong), ("primary", c_int), ("automatic", c_int), ("noutput", c_int),
                ("x", c_int), ("y", c_int), ("width", c_int), ("height", c_int),
                ("mwidth", c_int), ("mheight", c_int), ("outputs", c_void_p)]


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


class XModifierKeymap(ctypes.Structure):
    _fields_ = [("max_keypermod", c_int), ("modifiermap", POINTER(c_ubyte))]


def _sig(lib, name, res, *args):
    f = getattr(lib, name)
    f.restype = res
    f.argtypes = list(args)


D, W, A = c_void_p, c_ulong, c_ulong
_sig(_x, "XOpenDisplay", D, c_char_p)
_sig(_x, "XCloseDisplay", c_int, D)
_sig(_x, "XDefaultRootWindow", W, D)
_sig(_x, "XInternAtom", A, D, c_char_p, c_int)
_sig(_x, "XGetWindowProperty", c_int, D, W, A, c_long, c_long, c_int, A, POINTER(A), POINTER(c_int),
     POINTER(c_ulong), POINTER(c_ulong), POINTER(c_void_p))
_sig(_x, "XFree", c_int, c_void_p)
_sig(_x, "XFlush", c_int, D)
_sig(_x, "XSync", c_int, D, c_int)
_sig(_x, "XPending", c_int, D)
_sig(_x, "XEventsQueued", c_int, D, c_int)
_sig(_x, "XNextEvent", c_int, D, c_void_p)
_sig(_x, "XConnectionNumber", c_int, D)
_sig(_x, "XKeysymToKeycode", c_ubyte, D, c_ulong)
_sig(_x, "XkbKeycodeToKeysym", c_ulong, D, c_ubyte, c_uint, c_uint)
_sig(_x, "XGrabKey", c_int, D, c_int, c_uint, W, c_int, c_int, c_int)
_sig(_x, "XUngrabKey", c_int, D, c_int, c_uint, W)
_sig(_x, "XGrabKeyboard", c_int, D, W, c_int, c_int, c_int, c_ulong)
_sig(_x, "XUngrabKeyboard", c_int, D, c_ulong)
_sig(_x, "XAllowEvents", c_int, D, c_int, c_ulong)
_sig(_x, "XQueryKeymap", c_int, D, c_char * 32)
_sig(_x, "XGetModifierMapping", POINTER(XModifierKeymap), D)
_sig(_x, "XFreeModifiermap", c_int, POINTER(XModifierKeymap))
_sig(_x, "XSelectInput", c_int, D, W, c_long)
_sig(_x, "XRefreshKeyboardMapping", c_int, c_void_p)
_sig(_x, "XSendEvent", c_int, D, W, c_int, c_long, POINTER(XEvent))
_sig(_x, "XQueryTree", c_int, D, W, POINTER(W), POINTER(W), POINTER(c_void_p), POINTER(c_uint))
_sig(_x, "XGetWindowAttributes", c_int, D, W, POINTER(XWindowAttributes))
_sig(_x, "XCreatePixmap", c_ulong, D, W, c_uint, c_uint, c_uint)
_sig(_x, "XFreePixmap", c_int, D, c_ulong)
_sig(_x, "XClearArea", c_int, D, W, c_int, c_int, c_uint, c_uint, c_int)
_sig(_x, "XGetImage", POINTER(XImage), D, c_ulong, c_int, c_int, c_uint, c_uint, c_ulong, c_int)
_sig(_x, "XDestroyImage", c_int, POINTER(XImage))
_sig(_x, "XGetSelectionOwner", W, D, A)

_ERRFUNC = ctypes.CFUNCTYPE(c_int, c_void_p, c_void_p)
_x.XSetErrorHandler.restype = _ERRFUNC
_x.XSetErrorHandler.argtypes = [_ERRFUNC]

try:
    _xc = _lib("Xcomposite", "libXcomposite.so.1")
    _xr = _lib("Xrender", "libXrender.so.1")
    _sig(_xc, "XCompositeQueryExtension", c_int, D, POINTER(c_int), POINTER(c_int))
    _sig(_xc, "XCompositeRedirectWindow", None, D, W, c_int)
    _sig(_xc, "XCompositeUnredirectWindow", None, D, W, c_int)
    _sig(_xc, "XCompositeNameWindowPixmap", c_ulong, D, W)
    _sig(_xr, "XRenderFindVisualFormat", c_void_p, D, c_void_p)
    _sig(_xr, "XRenderFindStandardFormat", c_void_p, D, c_int)
    _sig(_xr, "XRenderCreatePicture", c_ulong, D, c_ulong, c_void_p, c_ulong, POINTER(XRenderPictureAttributes))
    _sig(_xr, "XRenderFreePicture", None, D, c_ulong)
    _sig(_xr, "XRenderSetPictureTransform", None, D, c_ulong, c_void_p)
    _sig(_xr, "XRenderSetPictureFilter", None, D, c_ulong, c_char_p, c_void_p, c_int)
    _sig(_xr, "XRenderComposite", None, D, c_int, c_ulong, c_ulong, c_ulong, c_int, c_int, c_int, c_int,
         c_int, c_int, c_uint, c_uint)
except (OSError, AttributeError):
    _xc = _xr = None
try:
    _xrr = _lib("Xrandr", "libXrandr.so.2")
    _sig(_xrr, "XRRGetMonitors", POINTER(XRRMonitorInfo), D, W, c_int, POINTER(c_int))
    _sig(_xrr, "XRRFreeMonitors", None, POINTER(XRRMonitorInfo))
    _sig(_xrr, "XRRQueryExtension", c_int, D, POINTER(c_int), POINTER(c_int))
    _sig(_xrr, "XRRQueryVersion", c_int, D, POINTER(c_int), POINTER(c_int))
except (OSError, AttributeError):
    _xrr = None
try:
    _xd = _lib("Xdamage", "libXdamage.so.1")
    _sig(_xd, "XDamageQueryExtension", c_int, D, POINTER(c_int), POINTER(c_int))
    _sig(_xd, "XDamageCreate", c_ulong, D, c_ulong, c_int)
    _sig(_xd, "XDamageDestroy", None, D, c_ulong)
    _sig(_xd, "XDamageSubtract", None, D, c_ulong, c_ulong, c_ulong)
except (OSError, AttributeError):
    _xd = None

KEY_PRESS, KEY_RELEASE, PROPERTY_NOTIFY, MAPPING_NOTIFY = 2, 3, 28, 34
DESTROY_NOTIFY, UNMAP_NOTIFY, CONFIGURE_NOTIFY = 17, 18, 22
STRUCTURE_NOTIFY_MASK = 1 << 17
SHIFT, LOCK, CONTROL, MOD1 = 1, 2, 4, 8
GRAB_MODE_SYNC, GRAB_MODE_ASYNC = 0, 1
ASYNC_KEYBOARD = 3
CURRENT_TIME = 0
PROPERTY_CHANGE_MASK = 1 << 22
SUBSTRUCTURE = (1 << 19) | (1 << 20)          # SubstructureNotify | SubstructureRedirect
XK = {"Tab": 0xff09, "ISO_Left_Tab": 0xfe20, "Escape": 0xff1b, "Return": 0xff0d, "KP_Enter": 0xff8d,
      "space": 0x20, "Delete": 0xffff, "KP_Delete": 0xff9f, "Left": 0xff51, "Up": 0xff52, "Right": 0xff53,
      "Down": 0xff54, "Home": 0xff50, "End": 0xff57, "Num_Lock": 0xff7f, "Scroll_Lock": 0xff14,
      "Alt_L": 0xffe9, "Alt_R": 0xffea, "Meta_L": 0xffe7, "Meta_R": 0xffe8,
      "Super_L": 0xffeb, "Super_R": 0xffec, "d": 0x64, "D": 0x44, "F2": 0xffbf, "F4": 0xffc1, "F10": 0xffc7,
      "Menu": 0xff67}

_own_displays = set()
_previous_handler = None


def _on_error(dpy, ev):
    if dpy in _own_displays or not _previous_handler:
        X.errors += 1
        try:                                    # XErrorEvent: error code, request code, minor code
            raw = ctypes.string_at(ev, 35)
            X.last_error = (raw[32], raw[33], raw[34])
        except Exception:
            pass
        return 0
    return _previous_handler(dpy, ev)


_error_handler = _ERRFUNC(_on_error)


class X:
    errors = 0
    last_error = None

    def __init__(self, display=None):
        self.d = _x.XOpenDisplay(display.encode() if display else None)
        if not self.d:
            raise RuntimeError("cannot open the X display")
        global _previous_handler
        _own_displays.add(self.d)
        prev = _x.XSetErrorHandler(_error_handler)
        if _previous_handler is None and prev and ctypes.cast(prev, c_void_p).value != \
                ctypes.cast(_error_handler, c_void_p).value:
            _previous_handler = prev
        self.root = _x.XDefaultRootWindow(self.d)
        self.fd = _x.XConnectionNumber(self.d)
        self._atoms = {}
        self.keyboard_grabbed = False
        self.grab_window = 0
        ev, er = c_int(), c_int()
        self.composite = bool(_xc and _xr and _xc.XCompositeQueryExtension(self.d, byref(ev), byref(er)))
        self.render = bool(_xr)
        self.damage_event = None
        if _xd and _xd.XDamageQueryExtension(self.d, byref(ev), byref(er)):
            self.damage_event = ev.value
        self.randr15 = False                    # RandR 1.5 monitors (one per output / --setmonitor)
        if _xrr and _xrr.XRRQueryExtension(self.d, byref(ev), byref(er)):
            ma, mi = c_int(), c_int()
            if _xrr.XRRQueryVersion(self.d, byref(ma), byref(mi)):
                self.randr15 = (ma.value, mi.value) >= (1, 5)

    # ---- basics
    def atom(self, name):
        a = self._atoms.get(name)
        if a is None:
            a = self._atoms[name] = _x.XInternAtom(self.d, name.encode(), 0)
        return a

    def sync(self):
        _x.XSync(self.d, 0)

    def flush(self):
        _x.XFlush(self.d)

    def clear_root_area(self, x, y, w, h):
        """Clear a rectangle of the root window with exposures=True so uncomposited root
        content repaints cleanly after an override-redirect overlay hides."""
        _x.XClearArea(self.d, self.root, int(x), int(y), max(1, int(w)), max(1, int(h)), 1)
        _x.XFlush(self.d)

    def events(self):
        """Every waiting event (the XEvent object is reused: use it before the next one)."""
        ev = XEvent()
        while _x.XPending(self.d):
            _x.XNextEvent(self.d, byref(ev))
            yield ev

    def refresh_mapping(self, ev):
        _x.XRefreshKeyboardMapping(byref(ev))

    def queued(self):
        return _x.XEventsQueued(self.d, 0)

    def select_root_properties(self):
        _x.XSelectInput(self.d, self.root, PROPERTY_CHANGE_MASK)

    def select_input(self, xid, mask):
        """Events of one more window on this connection (0 = none again)."""
        _x.XSelectInput(self.d, xid, mask)
        _x.XFlush(self.d)

    def compositor_running(self, screen=0):
        """True when a compositing manager owns `_NET_WM_CM_S<screen>`."""
        return bool(_x.XGetSelectionOwner(self.d, self.atom("_NET_WM_CM_S%d" % screen)))

    # ---- properties
    def _get(self, xid, prop, length=1024):
        """(type atom, format, bytes) of a property, or None."""
        t, fmt, n, left, data = A(), c_int(), c_ulong(), c_ulong(), c_void_p()
        if _x.XGetWindowProperty(self.d, xid, self.atom(prop), 0, length, 0, 0, byref(t), byref(fmt),
                                 byref(n), byref(left), byref(data)) != 0 or not data.value:
            return None
        try:
            if fmt.value == 32:
                raw = ctypes.string_at(data.value, n.value * ctypes.sizeof(c_long))
            else:
                raw = ctypes.string_at(data.value, n.value * (fmt.value // 8))
        finally:
            _x.XFree(data)
        return t.value, fmt.value, raw

    def longs(self, xid, prop, length=1024):
        got = self._get(xid, prop, length)
        if not got or got[1] != 32:
            return []
        return list(struct.unpack("%dL" % (len(got[2]) // 8), got[2]))

    def text(self, xid, prop):
        got = self._get(xid, prop)
        if not got or got[1] != 8:
            return ""
        raw = got[2]
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.decode("latin-1")

    def icon_data(self, xid, limit=1 << 20):
        """_NET_WM_ICON as a list of unsigned 32-bit values (width, height, ARGB pixels, ...)."""
        got = self._get(xid, "_NET_WM_ICON", limit)
        if not got or got[1] != 32:
            return None
        return got[2]                           # 8 bytes per value (C long), low 4 are the data

    def root_message(self, name, window, values):
        ev = XEvent()
        ev.xclient.type = 33
        ev.xclient.window = window
        ev.xclient.message_type = self.atom(name)
        ev.xclient.format = 32
        for i, v in enumerate(values[:5]):
            ev.xclient.l[i] = v
        _x.XSendEvent(self.d, self.root, 0, SUBSTRUCTURE, byref(ev))
        _x.XFlush(self.d)

    # ---- windows
    def frame_of(self, xid):
        """The top-level X window that holds the whole window (the window manager's frame)."""
        w = xid
        for _ in range(8):
            root, parent, kids, n = W(), W(), c_void_p(), c_uint()
            if not _x.XQueryTree(self.d, w, byref(root), byref(parent), byref(kids), byref(n)):
                return None
            if kids.value:
                _x.XFree(kids)
            if parent.value in (0, root.value):
                return w
            w = parent.value
        return None

    def attributes(self, xid):
        a = XWindowAttributes()
        return a if _x.XGetWindowAttributes(self.d, xid, byref(a)) else None

    def monitors(self):
        """[(x, y, w, h)] of the active monitors in device px (RandR 1.5), [] if unknown."""
        if not self.randr15:
            return []
        n = c_int()
        m = _xrr.XRRGetMonitors(self.d, self.root, 1, byref(n))
        if not m:
            return []
        try:
            return [(m[i].x, m[i].y, m[i].width, m[i].height) for i in range(n.value)
                    if m[i].width > 0 and m[i].height > 0]
        finally:
            _xrr.XRRFreeMonitors(m)

    # ---- keyboard
    def keycode(self, keysym):
        return _x.XKeysymToKeycode(self.d, keysym)

    def keysym(self, keycode):
        """The key's first symbol on the first layout: the same answer on any layout."""
        return _x.XkbKeycodeToKeysym(self.d, keycode, 0, 0)

    def modifier_keys(self):
        """{modifier index 0..7: [keycodes]}"""
        out = {}
        m = _x.XGetModifierMapping(self.d)
        if not m:
            return out
        per = m.contents.max_keypermod
        for mod in range(8):
            out[mod] = [m.contents.modifiermap[mod * per + i] for i in range(per)
                        if m.contents.modifiermap[mod * per + i]]
        _x.XFreeModifiermap(m)
        return out

    def keys_down(self):
        """Set of keycodes that are physically down now."""
        buf = (c_char * 32)()
        _x.XQueryKeymap(self.d, buf)
        raw = buf.raw
        return {i * 8 + b for i in range(32) if raw[i] for b in range(8) if raw[i] & (1 << b)}

    def grab_key(self, keycode, mods):
        _x.XGrabKey(self.d, keycode, mods, self.root, 0, GRAB_MODE_ASYNC, GRAB_MODE_ASYNC)

    def ungrab_key(self, keycode, mods):
        _x.XUngrabKey(self.d, keycode, mods, self.root)

    def grab_keyboard(self, time=CURRENT_TIME, win=None):
        """True when the whole keyboard is ours until ungrab_keyboard().
        Checks X.errors around XGrabKeyboard because libX11 returns GrabSuccess (0) when _XReply
        fails due to a protocol error such as BadWindow."""
        if win:
            before = X.errors
            rc = _x.XGrabKeyboard(self.d, win, 0, GRAB_MODE_ASYNC, GRAB_MODE_ASYNC, time)
            if rc == 0 and X.errors == before:
                self.keyboard_grabbed = True
                self.grab_window = int(win)
                return True
        before = X.errors
        rc = _x.XGrabKeyboard(self.d, self.root, 0, GRAB_MODE_ASYNC, GRAB_MODE_ASYNC, time)
        if rc == 0 and X.errors == before:
            self.keyboard_grabbed = True
            self.grab_window = int(self.root)
            return True
        return False

    def allow_keyboard(self, time=CURRENT_TIME):
        """Thaw any frozen keyboard queue on this connection."""
        if not self.d:
            return
        _x.XAllowEvents(self.d, ASYNC_KEYBOARD, time)

    def ungrab_keyboard(self, time=CURRENT_TIME):
        """Unconditionally thaw queued keyboard events, release any active/passive keyboard grab,
        and sync so the X server has applied the ungrab before returning."""
        if not self.d:
            self.keyboard_grabbed = False
            self.grab_window = 0
            return
        try:
            _x.XAllowEvents(self.d, ASYNC_KEYBOARD, CURRENT_TIME)
            _x.XUngrabKeyboard(self.d, time)
            if time != CURRENT_TIME:
                _x.XUngrabKeyboard(self.d, CURRENT_TIME)
            _x.XSync(self.d, 0)
            _x.XFlush(self.d)
        finally:
            self.keyboard_grabbed = False
            self.grab_window = 0

    def close(self):
        """Release any keyboard grab and close this X connection."""
        d, self.d = self.d, None
        if not d:
            return
        try:
            _x.XAllowEvents(d, ASYNC_KEYBOARD, CURRENT_TIME)
            _x.XUngrabKeyboard(d, CURRENT_TIME)
            _x.XSync(d, 0)
        finally:
            self.keyboard_grabbed = False
            self.grab_window = 0
            _own_displays.discard(d)
            _x.XCloseDisplay(d)

    # ---- pictures of windows
    def redirect(self, frame):
        _xc.XCompositeRedirectWindow(self.d, frame, 0)          # 0 = automatic: still drawn as usual

    def unredirect(self, frame):
        _xc.XCompositeUnredirectWindow(self.d, frame, 0)

    def damage_create(self, drawable):
        return _xd.XDamageCreate(self.d, drawable, 3)           # 3 = one event when it turns non-empty

    def damage_destroy(self, damage):
        _xd.XDamageDestroy(self.d, damage)

    def damage_reset(self, damage):
        _xd.XDamageSubtract(self.d, damage, 0, 0)

    def shrink(self, frame, tw, th, named=False):
        """The window's picture shrunk by the X server to tw x th screen px.
        Returns (bytearray BGRX, stride) or None. named: read the window's off-screen picture
        (it must be redirected) instead of what the screen shows of it."""
        before = X.errors
        a = self.attributes(frame)
        if a is None or a.map_state != 2 or a.width < 8 or a.height < 8:
            return None
        fmt = _xr.XRenderFindVisualFormat(self.d, a.visual)
        rgb = _xr.XRenderFindStandardFormat(self.d, 1)          # PictStandardRGB24
        if not fmt or not rgb:
            return None
        pixmap = _xc.XCompositeNameWindowPixmap(self.d, frame) if named else 0
        pa = XRenderPictureAttributes()
        pa.subwindow_mode = 1                                   # include child windows
        pictures, pixmaps = [], []
        src = _xr.XRenderCreatePicture(self.d, pixmap or frame, fmt, 1 << 8, byref(pa))
        pictures.append(src)
        sw, sh = a.width, a.height
        image = None
        try:
            while True:                                         # halving steps = clean downscale
                last = sw <= tw * 2 and sh <= th * 2
                dw, dh = (tw, th) if last else ((sw + 1) // 2, (sh + 1) // 2)
                pm = _x.XCreatePixmap(self.d, self.root, dw, dh, 24)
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
            image = _x.XGetImage(self.d, pixmaps[-1], 0, 0, tw, th, 0xFFFFFFFF, 2)      # ZPixmap
            if not image or X.errors != before:
                return None
            im = image.contents
            if (im.bits_per_pixel != 32 or im.width != tw or im.height != th
                    or im.bytes_per_line < tw * 4 or not im.data):
                return None
            return bytearray(ctypes.string_at(im.data, im.bytes_per_line * im.height)), im.bytes_per_line
        finally:
            if image:
                _x.XDestroyImage(image)
            for p in pictures:
                _xr.XRenderFreePicture(self.d, p)
            for pm in pixmaps:
                _x.XFreePixmap(self.d, pm)
            if pixmap:
                _x.XFreePixmap(self.d, pixmap)
            _x.XFlush(self.d)
