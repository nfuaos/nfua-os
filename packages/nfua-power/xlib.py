"""The X11 parts of the handler, by ctypes (libX11, libXi, libXext):

* XInput 2 RAW key presses, selected ONLY for the devices named like the ACPI buttons
  ("Power Button", "Sleep Button"). Raw events reach every client that selected them, whatever
  window has the focus and also while a game or a menu holds a grab; no key is grabbed, so
  nothing is taken from xfce4-power-manager while it still runs. Ordinary typing on the
  keyboard never wakes this process: the keyboard is not selected.
* XSync IDLETIME alarms for the display and sleep timeouts: the X server wakes us when the
  idle time crosses the limit; nothing polls.
* Hierarchy changes (a device came or went) re-select the button devices."""

import ctypes
import ctypes.util
import os

_x11 = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
_xi = ctypes.CDLL(ctypes.util.find_library("Xi") or "libXi.so.6")
_xext = ctypes.CDLL(ctypes.util.find_library("Xext") or "libXext.so.6")

c_ulong, c_int, c_uint, c_char_p, c_void_p = ctypes.c_ulong, ctypes.c_int, ctypes.c_uint, ctypes.c_char_p, ctypes.c_void_p

GenericEvent = 35
XI_HierarchyChanged = 11
XI_RawKeyPress = 13
XIAllDevices = 0
XISlaveKeyboard = 4
XIFloatingSlave = 5

KEYSYMS = {0x1008FF2A: "power", 0x1008FF2F: "sleep", 0x1008FFA7: "sleep", 0x1008FFA8: "hibernate"}

# XSync
XSyncCACounter, XSyncCAValueType, XSyncCAValue, XSyncCATestType, XSyncCADelta, XSyncCAEvents = 1, 2, 4, 8, 16, 32
XSyncAbsolute, XSyncPositiveTransition = 0, 0
XSyncAlarmNotify = 1


class XEvent(ctypes.Union):
    _fields_ = [("type", c_int), ("pad", ctypes.c_long * 24)]


class XGenericEventCookie(ctypes.Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("extension", c_int), ("evtype", c_int), ("cookie", c_uint), ("data", c_void_p)]


class XIValuatorState(ctypes.Structure):
    _fields_ = [("mask_len", c_int), ("mask", ctypes.POINTER(ctypes.c_ubyte)), ("values", ctypes.POINTER(ctypes.c_double))]


class XIRawEvent(ctypes.Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("extension", c_int), ("evtype", c_int), ("time", c_ulong), ("deviceid", c_int),
                ("sourceid", c_int), ("detail", c_int), ("flags", c_int), ("valuators", XIValuatorState),
                ("raw_values", ctypes.POINTER(ctypes.c_double))]


class XIEventMask(ctypes.Structure):
    _fields_ = [("deviceid", c_int), ("mask_len", c_int), ("mask", ctypes.POINTER(ctypes.c_ubyte))]


class XIDeviceInfo(ctypes.Structure):
    _fields_ = [("deviceid", c_int), ("name", c_char_p), ("use", c_int), ("attachment", c_int),
                ("enabled", c_int), ("num_classes", c_int), ("classes", c_void_p)]


class XSyncValue(ctypes.Structure):
    _fields_ = [("hi", c_int), ("lo", c_uint)]


class XSyncSystemCounter(ctypes.Structure):
    _fields_ = [("name", c_char_p), ("counter", c_ulong), ("resolution", XSyncValue)]


class XSyncTrigger(ctypes.Structure):
    _fields_ = [("counter", c_ulong), ("value_type", c_int), ("wait_value", XSyncValue), ("test_type", c_int)]


class XSyncAlarmAttributes(ctypes.Structure):
    _fields_ = [("trigger", XSyncTrigger), ("delta", XSyncValue), ("events", c_int), ("state", c_int)]


class XSyncAlarmNotifyEvent(ctypes.Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("alarm", c_ulong), ("counter_value", XSyncValue), ("alarm_value", XSyncValue),
                ("time", c_ulong), ("state", c_int)]


def _sig(lib, name, res, args):
    f = getattr(lib, name)
    f.restype, f.argtypes = res, args
    return f


XOpenDisplay = _sig(_x11, "XOpenDisplay", c_void_p, [c_char_p])
XCloseDisplay = _sig(_x11, "XCloseDisplay", c_int, [c_void_p])
XConnectionNumber = _sig(_x11, "XConnectionNumber", c_int, [c_void_p])
XDefaultRootWindow = _sig(_x11, "XDefaultRootWindow", c_ulong, [c_void_p])
XPending = _sig(_x11, "XPending", c_int, [c_void_p])
XNextEvent = _sig(_x11, "XNextEvent", c_int, [c_void_p, ctypes.POINTER(XEvent)])
XFlush = _sig(_x11, "XFlush", c_int, [c_void_p])
XSync = _sig(_x11, "XSync", c_int, [c_void_p, c_int])
XQueryExtension = _sig(_x11, "XQueryExtension", c_int,
                       [c_void_p, c_char_p, ctypes.POINTER(c_int), ctypes.POINTER(c_int), ctypes.POINTER(c_int)])
XGetEventData = _sig(_x11, "XGetEventData", c_int, [c_void_p, ctypes.POINTER(XGenericEventCookie)])
XFreeEventData = _sig(_x11, "XFreeEventData", None, [c_void_p, ctypes.POINTER(XGenericEventCookie)])
XkbKeycodeToKeysym = _sig(_x11, "XkbKeycodeToKeysym", c_ulong, [c_void_p, ctypes.c_ubyte, c_int, c_int])
XIQueryVersion = _sig(_xi, "XIQueryVersion", c_int, [c_void_p, ctypes.POINTER(c_int), ctypes.POINTER(c_int)])
XISelectEvents = _sig(_xi, "XISelectEvents", c_int, [c_void_p, c_ulong, ctypes.POINTER(XIEventMask), c_int])
XIQueryDevice = _sig(_xi, "XIQueryDevice", ctypes.POINTER(XIDeviceInfo), [c_void_p, c_int, ctypes.POINTER(c_int)])
XIFreeDeviceInfo = _sig(_xi, "XIFreeDeviceInfo", None, [ctypes.POINTER(XIDeviceInfo)])
XSyncQueryExtension = _sig(_xext, "XSyncQueryExtension", c_int, [c_void_p, ctypes.POINTER(c_int), ctypes.POINTER(c_int)])
XSyncInitialize = _sig(_xext, "XSyncInitialize", c_int, [c_void_p, ctypes.POINTER(c_int), ctypes.POINTER(c_int)])
XSyncListSystemCounters = _sig(_xext, "XSyncListSystemCounters", ctypes.POINTER(XSyncSystemCounter),
                               [c_void_p, ctypes.POINTER(c_int)])
XSyncFreeSystemCounterList = _sig(_xext, "XSyncFreeSystemCounterList", None, [ctypes.POINTER(XSyncSystemCounter)])
XSyncCreateAlarm = _sig(_xext, "XSyncCreateAlarm", c_ulong, [c_void_p, c_ulong, ctypes.POINTER(XSyncAlarmAttributes)])
XSyncQueryCounter = _sig(_xext, "XSyncQueryCounter", c_int, [c_void_p, c_ulong, ctypes.POINTER(XSyncValue)])
XKeysymToKeycode = _sig(_x11, "XKeysymToKeycode", ctypes.c_ubyte, [c_void_p, c_ulong])
XGrabKey = _sig(_x11, "XGrabKey", c_int, [c_void_p, c_int, ctypes.c_uint, c_ulong, c_int, c_int, c_int])
XUngrabKey = _sig(_x11, "XUngrabKey", c_int, [c_void_p, c_int, ctypes.c_uint, c_ulong])
XSyncDestroyAlarm = _sig(_xext, "XSyncDestroyAlarm", c_int, [c_void_p, c_ulong])

_ERRORS = []
_ERROR_COUNT = [0]
_HANDLER_T = ctypes.CFUNCTYPE(c_int, c_void_p, c_void_p)


@_HANDLER_T
def _on_error(_dpy, ev):
    # XErrorEvent: int type; Display*; XID resourceid; ulong serial; uchar error_code, request_code, minor_code
    try:
        b = ctypes.cast(ev, ctypes.POINTER(ctypes.c_ubyte * 48)).contents
        code = b[32] if len(b) > 32 else 0
    except Exception:
        code = -1
    _ERRORS.append(code)
    del _ERRORS[:-20]
    _ERROR_COUNT[0] += 1
    return 0


_x11.XSetErrorHandler.restype = c_void_p
_x11.XSetErrorHandler.argtypes = [_HANDLER_T]
_x11.XSetErrorHandler(_on_error)          # an X error never ends the handler


def device_patterns():
    """Names of the devices whose keys are watched (case-insensitive parts of the name)."""
    import power
    raw = power.env("KEY_DEVICES")
    if raw:
        return [p.strip().lower() for p in raw.split(",") if p.strip()]
    return ["power button", "sleep button"]


class XKeyEvent(ctypes.Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("window", c_ulong), ("root", c_ulong), ("subwindow", c_ulong), ("time", c_ulong),
                ("x", c_int), ("y", c_int), ("x_root", c_int), ("y_root", c_int),
                ("state", ctypes.c_uint), ("keycode", ctypes.c_uint), ("same_screen", c_int)]


KeyPress = 2
AnyModifier = 1 << 15
GrabModeAsync = 1
BRIGHTNESS_KEYS = {0x1008FF02: "brightness-up", 0x1008FF03: "brightness-down"}   # XF86MonBrightnessUp / Down


class Display:
    def __init__(self, name=None):
        self.dpy = XOpenDisplay(name.encode() if name else None)
        if not self.dpy:
            raise OSError("cannot open display %r" % (name or os.environ.get("DISPLAY")))
        self.root = XDefaultRootWindow(self.dpy)
        op, ev, err = c_int(), c_int(), c_int()
        if not XQueryExtension(self.dpy, b"XInputExtension", ctypes.byref(op), ctypes.byref(ev), ctypes.byref(err)):
            raise OSError("no XInput extension")
        self.xi_opcode = op.value
        major, minor = c_int(2), c_int(2)
        if XIQueryVersion(self.dpy, ctypes.byref(major), ctypes.byref(minor)) != 0:
            raise OSError("XInput 2.2 not available")
        sev, serr = c_int(), c_int()
        self.sync_event = None
        self.idle_counter = None
        if XSyncQueryExtension(self.dpy, ctypes.byref(sev), ctypes.byref(serr)):
            ma, mi = c_int(), c_int()
            XSyncInitialize(self.dpy, ctypes.byref(ma), ctypes.byref(mi))
            self.sync_event = sev.value + XSyncAlarmNotify
            n = c_int()
            lst = XSyncListSystemCounters(self.dpy, ctypes.byref(n))
            for i in range(n.value):
                if lst[i].name == b"IDLETIME":
                    self.idle_counter = lst[i].counter
            if lst:
                XSyncFreeSystemCounterList(lst)
        self.devices = {}          # id -> name of the watched devices
        self.grabbed = {}          # keycode -> "brightness-up" / "brightness-down"
        self.select()

    def fileno(self):
        return XConnectionNumber(self.dpy)

    def keyboards(self):
        n = c_int()
        info = XIQueryDevice(self.dpy, XIAllDevices, ctypes.byref(n))
        out = {}
        for i in range(n.value):
            d = info[i]
            if d.use in (XISlaveKeyboard, XIFloatingSlave):
                out[d.deviceid] = (d.name or b"").decode(errors="replace")
        if info:
            XIFreeDeviceInfo(info)
        return out

    def select(self):
        """Raw key presses of the button devices + hierarchy changes of all devices."""
        pats = device_patterns()
        self.devices = {i: name for i, name in self.keyboards().items()
                        if any(p in name.lower() for p in pats)}
        masks = []
        bufs = []

        def mask(dev, bits):
            arr = (ctypes.c_ubyte * 4)()
            for b in bits:
                arr[b >> 3] |= 1 << (b & 7)
            bufs.append(arr)
            masks.append(XIEventMask(dev, 4, ctypes.cast(arr, ctypes.POINTER(ctypes.c_ubyte))))
        # raw events: only on the root window, per device
        mask(XIAllDevices, [XI_HierarchyChanged])
        for dev in sorted(self.devices):
            mask(dev, [XI_RawKeyPress])
        arr = (XIEventMask * len(masks))(*masks)
        XISelectEvents(self.dpy, self.root, arr, len(masks))
        XFlush(self.dpy)
        return self.devices

    # ---- brightness keys (laptops)
    def grab_brightness(self):
        """Passive grabs of XF86MonBrightnessUp / Down on the root window (any modifier): the handler
        wakes only for those two keys. Returns {name: "grabbed" / "taken" / "no key"}; "taken" =
        another program (xfce4-power-manager, a shortcut) already grabs it."""
        out = {}
        for sym, name in BRIGHTNESS_KEYS.items():
            code = XKeysymToKeycode(self.dpy, sym)
            if not code:
                out[name] = "no key"
                continue
            XSync(self.dpy, 0)
            n = _ERROR_COUNT[0]
            XGrabKey(self.dpy, code, AnyModifier, self.root, 0, GrabModeAsync, GrabModeAsync)
            XSync(self.dpy, 0)
            if _ERROR_COUNT[0] > n:          # BadAccess: someone else grabs it
                out[name] = "taken"
            else:
                self.grabbed[code] = name
                out[name] = "grabbed"
        XFlush(self.dpy)
        return out

    def ungrab_brightness(self):
        for code in list(self.grabbed):
            XUngrabKey(self.dpy, code, AnyModifier, self.root)
        self.grabbed.clear()
        XFlush(self.dpy)

    # ---- idle alarms
    def alarm(self, seconds, old=0, from_now=True):
        """An IDLETIME alarm that fires each time the idle time rises past `seconds`; 0 = none.
        When the screen is already idle longer than that, the time counts from now (a transition
        alarm would otherwise wait for the next input). Returns the alarm id (destroys `old`)."""
        if old:
            XSyncDestroyAlarm(self.dpy, old)
        if not seconds or self.idle_counter is None:
            XFlush(self.dpy)
            return 0
        ms = int(seconds * 1000)
        now = XSyncValue()
        if from_now and XSyncQueryCounter(self.dpy, self.idle_counter, ctypes.byref(now)):
            idle = (now.hi << 32) | now.lo
            if idle >= ms:                  # already idle that long: count from now on
                ms += idle
        a = XSyncAlarmAttributes()
        a.trigger.counter = self.idle_counter
        a.trigger.value_type = XSyncAbsolute
        a.trigger.wait_value = XSyncValue(ms >> 32, ms & 0xFFFFFFFF)
        a.trigger.test_type = XSyncPositiveTransition
        a.delta = XSyncValue(0, 0)
        a.events = 1
        mask = XSyncCACounter | XSyncCAValueType | XSyncCAValue | XSyncCATestType | XSyncCADelta | XSyncCAEvents
        alarm = XSyncCreateAlarm(self.dpy, mask, ctypes.byref(a))
        XFlush(self.dpy)
        return alarm

    # ---- events
    def events(self):
        """Read every waiting event: yields ("key", name, deviceid), ("alarm", id), ("devices",) or
        ("brightness", "brightness-up" / "brightness-down")."""
        ev = XEvent()
        while XPending(self.dpy):
            XNextEvent(self.dpy, ctypes.byref(ev))
            if ev.type == GenericEvent:
                cookie = ctypes.cast(ctypes.byref(ev), ctypes.POINTER(XGenericEventCookie)).contents
                if cookie.extension != self.xi_opcode:
                    continue
                if not XGetEventData(self.dpy, ctypes.byref(cookie)):
                    continue
                try:
                    if cookie.evtype == XI_RawKeyPress:
                        raw = ctypes.cast(cookie.data, ctypes.POINTER(XIRawEvent)).contents
                        if raw.deviceid in self.devices or raw.sourceid in self.devices:
                            sym = XkbKeycodeToKeysym(self.dpy, raw.detail & 0xFF, 0, 0)
                            name = KEYSYMS.get(sym)
                            if name:
                                yield ("key", name, raw.sourceid or raw.deviceid)
                    elif cookie.evtype == XI_HierarchyChanged:
                        yield ("devices",)
                finally:
                    XFreeEventData(self.dpy, ctypes.byref(cookie))
            elif ev.type == KeyPress and self.grabbed:
                k = ctypes.cast(ctypes.byref(ev), ctypes.POINTER(XKeyEvent)).contents
                if k.keycode in self.grabbed:
                    yield ("brightness", self.grabbed[k.keycode])
            elif self.sync_event is not None and ev.type == self.sync_event:
                a = ctypes.cast(ctypes.byref(ev), ctypes.POINTER(XSyncAlarmNotifyEvent)).contents
                yield ("alarm", a.alarm)

    def close(self):
        if self.dpy:
            XCloseDisplay(self.dpy)
            self.dpy = None
