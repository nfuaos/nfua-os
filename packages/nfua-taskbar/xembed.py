"""Old-style (XEmbed) tray icons, hosted by the taskbar itself, no helper program.

Some programs (Wine / Proton games, old GTK 2 and Java apps) don't speak the StatusNotifier
protocol: they look for the owner of the X selection _NET_SYSTEM_TRAY_S<screen> and ask it to
"dock" a small window of theirs. This module is that owner.

How an icon is shown: its window is put into a private holder window that the X server keeps a
picture of off-screen (Composite, AUTOMATIC redirect). The taskbar reads the picture from it
(transparency is worked out by photographing the icon once on black and once on white) and
shows it in a normal tray icon, so these icons hover, drag, hide and reorder exactly like all
others. The holder itself rests at the bottom of the window stack behind the bar, where nothing
of it shows and it can't catch a click. A click is passed on by moving the holder under the
pointer (the program then opens its menu in the right place) and sending the button events to
the icon's window, or, for programs that only listen to the real mouse (GTK 3), by raising the
holder there for that one moment and letting the X server press the button (XTest).

Never a MANUAL redirect on the holder: it is a direct child of the root window, and only one
client may redirect such a window manually. xfwm4's compositor (F12) redirects every child of
the root manually when it starts; with our manual redirect in place it got BadAccess and quit,
at every respawn, leaving the session without a window manager (2026-11-25). Automatic
redirects of other clients sit beside a compositor's manual one (thumbs.py does the same).

  HOST     one per process, keeps the docked windows across taskbar reloads
  XItem    what the tray sees: same interface as tray.Item
"""
import ctypes
import ctypes.util
import time
import zlib
from ctypes import POINTER, byref, c_int, c_long, c_uint, c_ulong, c_void_p

import gi
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib   # noqa: E402

import thumbs
import xutil
from widgets import set_icon

_x = xutil._x
try:                                    # repaint notices for docked icons (else: a 1 s look)
    _xdamage = ctypes.CDLL(ctypes.util.find_library("Xdamage") or "libXdamage.so.1")
    _xdamage.XDamageCreate.restype = c_ulong
    _xdamage.XDamageCreate.argtypes = [c_void_p, c_ulong, c_int]
    _xdamage.XDamageSubtract.argtypes = [c_void_p, c_ulong, c_ulong, c_ulong]
    _xdamage.XDamageDestroy.argtypes = [c_void_p, c_ulong]
    _xdamage.XDamageQueryExtension.argtypes = [c_void_p, POINTER(c_int), POINTER(c_int)]
except OSError:
    _xdamage = None
_xc = thumbs._xc


class XSetWindowAttributes(ctypes.Structure):
    _fields_ = [("background_pixmap", c_ulong), ("background_pixel", c_ulong), ("border_pixmap", c_ulong),
                ("border_pixel", c_ulong), ("bit_gravity", c_int), ("win_gravity", c_int),
                ("backing_store", c_int), ("backing_planes", c_ulong), ("backing_pixel", c_ulong),
                ("save_under", c_int), ("event_mask", c_long), ("do_not_propagate_mask", c_long),
                ("override_redirect", c_int), ("colormap", c_ulong), ("cursor", c_ulong)]


class XVisualInfo(ctypes.Structure):
    _fields_ = [("visual", c_void_p), ("visualid", c_ulong), ("screen", c_int), ("depth", c_int),
                ("c_class", c_int), ("red_mask", c_ulong), ("green_mask", c_ulong), ("blue_mask", c_ulong),
                ("colormap_size", c_int), ("bits_per_rgb", c_int)]


class XStructEvent(ctypes.Structure):          # DestroyNotify / ReparentNotify / ConfigureNotify
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("event", c_ulong), ("window", c_ulong), ("parent", c_ulong)]


class XConfigureEvent(ctypes.Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("event", c_ulong), ("window", c_ulong), ("x", c_int), ("y", c_int),
                ("width", c_int), ("height", c_int)]


_x.XDefaultScreen.argtypes = [c_void_p]
_x.XGetSelectionOwner.restype = c_ulong
_x.XGetSelectionOwner.argtypes = [c_void_p, c_ulong]
_x.XSetSelectionOwner.argtypes = [c_void_p, c_ulong, c_ulong, c_ulong]
_x.XCreateSimpleWindow.restype = c_ulong
_x.XCreateSimpleWindow.argtypes = [c_void_p, c_ulong, c_int, c_int, c_uint, c_uint, c_uint, c_ulong, c_ulong]
_x.XCreateWindow.restype = c_ulong
_x.XCreateWindow.argtypes = [c_void_p, c_ulong, c_int, c_int, c_uint, c_uint, c_uint, c_int, c_uint,
                             c_void_p, c_ulong, POINTER(XSetWindowAttributes)]
_x.XMatchVisualInfo.argtypes = [c_void_p, c_int, c_int, c_int, POINTER(XVisualInfo)]
_x.XCreateColormap.restype = c_ulong
_x.XCreateColormap.argtypes = [c_void_p, c_ulong, c_void_p, c_int]
_x.XDefaultVisual.restype = c_void_p
_x.XDefaultVisual.argtypes = [c_void_p, c_int]
_x.XVisualIDFromVisual.restype = c_ulong
_x.XVisualIDFromVisual.argtypes = [c_void_p]
for _name in ("XMapWindow", "XUnmapWindow", "XRaiseWindow", "XLowerWindow", "XDestroyWindow", "XAddToSaveSet"):
    getattr(_x, _name).argtypes = [c_void_p, c_ulong]
_x.XReparentWindow.argtypes = [c_void_p, c_ulong, c_ulong, c_int, c_int]
_x.XMoveWindow.argtypes = [c_void_p, c_ulong, c_int, c_int]
_x.XResizeWindow.argtypes = [c_void_p, c_ulong, c_uint, c_uint]
_x.XSelectInput.argtypes = [c_void_p, c_ulong, c_long]
_x.XSetWindowBackground.argtypes = [c_void_p, c_ulong, c_ulong]
_x.XClearArea.argtypes = [c_void_p, c_ulong, c_int, c_int, c_uint, c_uint, c_int]
_x.XDisplayWidth.argtypes = [c_void_p, c_int]
_x.XDisplayHeight.argtypes = [c_void_p, c_int]

try:                                    # XTest: real button events for programs that only take those
    _xt = ctypes.CDLL(ctypes.util.find_library("Xtst") or "libXtst.so.6")
    _xt.XTestFakeButtonEvent.argtypes = [c_void_p, c_uint, c_int, c_ulong]
except OSError:
    _xt = None

DESTROY, REPARENT, CONFIGURE, SELECTION_CLEAR, CLIENT_MESSAGE = 17, 21, 22, 29, 33
STRUCTURE_NOTIFY, SUBSTRUCTURE_NOTIFY = 1 << 17, 1 << 19
BUTTON_PRESS, BUTTON_RELEASE = 4, 5


def log(text):
    print("xembed: %s" % text, flush=True)


class Docked:
    """One docked icon window and its off-screen holder."""
    def __init__(self, win, holder, ident, title, pid=None, wm_class=()):
        self.win, self.holder, self.id, self.title = win, holder, ident, title
        self.pid = pid
        self.wm_class = tuple(wm_class or ())
        self.pixbuf = None
        self.sum = None
        self.tries = 0
        self.matting = False       # a black / white pair is being taken right now
        self.resized = 0
        self.item = None
        self.damage = 0            # XDamage handle: the X server says when the icon repaints
        self.looked = 0.0          # when its picture was last read
        self.later = 0             # timer of the next look
        self.provoked = 0.0        # until then a repaint is the answer to our own clear (matte), no news
        self.looks = 0             # pictures read (--status, tests)
        self.ignored = 0           # repaints we caused ourselves and did not look at (--status, tests)


class XItem:
    """Stands where tray.Item stands for a StatusNotifier icon."""
    props = {}

    def __init__(self, tray, host, dock):
        from tray import TrayIcon
        self.tray, self.host, self.dock = tray, host, dock
        self.service = "xembed:%d" % dock.win
        self.ready = False
        self.icon = TrayIcon(tray, self)

    id = property(lambda self: self.dock.id)
    title = property(lambda self: (self.dock.title or self.dock.id, ""))

    def text(self, _name):
        return ""

    def has_menu(self):
        return False

    def destroy(self):
        if self.dock.item is self:
            self.dock.item = None
        self.icon.destroy()

    def render(self, icon):
        """Called by TrayIcon.refresh(): put the grabbed picture into the icon."""
        size = self.tray.cfg["icon_size"]
        pb = self.dock.pixbuf
        from tray import fit                            # content fitted, centred, like every tray icon
        want = size * icon.get_scale_factor()
        if pb is None or not set_icon(icon.image, fit(pb, want, self.tray.content_px(want)), size):
            set_icon(icon.image, "application-x-executable", size)

    def changed(self):
        first = not self.ready
        self.ready = True
        self.icon.refresh()
        if first:
            self.tray.item_ready(self)

    def _click(self, event, button):
        s = self.icon.get_scale_factor()
        if self.icon.get_toplevel() is self.tray.flyout:      # the flyout holds the pointer: the program
            self.tray.flyout.close()                          # could not open its menu
            self.icon.get_display().sync()                    # ... and the X server must know it let go
                                                              # before the click is passed on
        self.host.click(self.dock, button, int(event.x_root * s), int(event.y_root * s))

    def activate(self, event):
        self._click(event, 1)

    def secondary(self, event):
        self._click(event, 2)

    def menu(self, event):
        self._click(event, 3)

    def scroll(self, delta, orientation):
        if orientation == "vertical":
            x, y = self.host.x.pointer()[:2]
            self.host.click(self.dock, 4 if delta < 0 else 5, x, y)


class Host:
    def __init__(self):
        self.x = None
        self.d = None
        self.owner = 0             # our selection-owner window (0 = we are not the tray)
        self.docks = {}            # icon window -> Docked
        self.tray = None
        self.size = 48
        self.visual = None
        self.colormap = 0
        self.depth = 0
        self._poll = 0
        self._damage = None        # None = not asked yet, 0 = no Damage extension, else its event number
        self._hooked = False
        self._retry = 0
        self._parks = {}
        self.why = "not started"

    # ---- becoming the tray
    def attach(self, tray):
        """The (new) tray widget takes over the icons. Called on every taskbar (re)build."""
        self.tray = tray
        self.x = tray.bar.x
        self.d = self.x.d
        self.size = int(tray.cfg["icon_size"]) * max(1, tray.get_scale_factor())
        if not self._hooked:
            self.x.listeners.append(self._event)
            self._hooked = True
        if not self.owner:
            self._claim()
        for dock in self.docks.values():
            self._fit(dock)
            self._show(dock)
        self.repark_all()

    def repark_all(self):
        """Move every docked icon's hidden holder behind the bar's current spot."""
        if not self.d or not self.docks:
            return
        px, py = self._park_spot()
        for dock in list(self.docks.values()):
            _x.XMoveWindow(self.d, dock.holder, px, py)
            _x.XLowerWindow(self.d, dock.holder)
        _x.XFlush(self.d)

    def detach(self, tray):
        if self.tray is tray:
            self.tray = None

    def _claim(self):
        self._retry = 0
        if self.owner or self.d is None:
            return False
        if not _xc:
            self.why = "no Composite extension"
            return False
        screen = _x.XDefaultScreen(self.d)
        sel = self.x.atom("_NET_SYSTEM_TRAY_S%d" % screen)
        if _x.XGetSelectionOwner(self.d, sel):
            self.why = "another program is the tray"      # e.g. an old helper that is just leaving
            self._tries = getattr(self, "_tries", 0) + 1
            if self._tries <= 20:
                self._retry = GLib.timeout_add(1500, self._claim)
            return False
        vi = XVisualInfo()
        if _x.XMatchVisualInfo(self.d, screen, 32, 4, byref(vi)):          # 4 = TrueColor
            self.visual, self.depth = vi.visual, 32
            visual_id = vi.visualid
        else:
            self.visual, self.depth, self.colormap = None, 0, 0
            visual_id = _x.XVisualIDFromVisual(_x.XDefaultVisual(self.d, screen))
        win = _x.XCreateSimpleWindow(self.d, self.x.root, -10, -10, 1, 1, 0, 0, 0)
        self.x.set_cardinals(win, "_NET_SYSTEM_TRAY_ORIENTATION", [0])
        vid = (c_long * 1)(visual_id)
        _x.XChangeProperty(self.d, win, self.x.atom("_NET_SYSTEM_TRAY_VISUAL"), 4, 32, 0, vid, 1)   # 4 = VISUALID
        _x.XSetSelectionOwner(self.d, sel, win, 0)
        _x.XSync(self.d, 0)
        if _x.XGetSelectionOwner(self.d, sel) != win:
            _x.XDestroyWindow(self.d, win)
            self.why = "could not become the tray"
            return False
        self.owner = win
        self.why = ""
        ev = xutil.XEvent()                                 # tell waiting programs there is a tray now
        ev.xclient.type = CLIENT_MESSAGE
        ev.xclient.window = self.x.root
        ev.xclient.message_type = self.x.atom("MANAGER")
        ev.xclient.format = 32
        ev.xclient.l[0], ev.xclient.l[1], ev.xclient.l[2] = 0, sel, win
        _x.XSendEvent(self.d, self.x.root, 0, STRUCTURE_NOTIFY, byref(ev))
        _x.XFlush(self.d)
        self._poll_start()
        return False

    def state(self):
        return {"host": bool(self.owner), "why": self.why,
                "watch": "damage" if self._damage else "timer" if self._poll else None,
                "icons": [{"id": d.id, "title": d.title, "window": d.win, "picture": d.pixbuf is not None,
                           "sum": d.sum[0] if d.sum else None, "looks": d.looks, "own_repaints": d.ignored}
                          for d in self.docks.values()]}

    # ---- X events of the taskbar's own connection
    def _event(self, ev):
        t = ev.type
        if t == CLIENT_MESSAGE:
            c = ev.xclient
            if self.owner and c.window == self.owner and c.message_type == self.x.atom("_NET_SYSTEM_TRAY_OPCODE") \
                    and c.l[1] == 0:                                    # SYSTEM_TRAY_REQUEST_DOCK
                self._dock(c.l[2] & 0xFFFFFFFF)
        elif t == DESTROY:
            s = ctypes.cast(byref(ev), POINTER(XStructEvent)).contents
            if s.window in self.docks:
                self._undock(s.window, alive=False)
        elif t == REPARENT:
            s = ctypes.cast(byref(ev), POINTER(XStructEvent)).contents
            dock = self.docks.get(s.window)
            if dock is not None and s.parent != dock.holder:            # the program took it back
                self._undock(s.window, alive=False)
        elif t == CONFIGURE:
            s = ctypes.cast(byref(ev), POINTER(XConfigureEvent)).contents
            dock = self.docks.get(s.window)
            if dock is not None and (s.width, s.height) != (self.size, self.size) and dock.resized < 8:
                dock.resized += 1                                        # keep it our size (not forever)
                _x.XResizeWindow(self.d, dock.win, self.size, self.size)
                _x.XFlush(self.d)
        elif self._damage and t == self._damage:                         # XDamageNotify: an icon repainted
            s = ctypes.cast(byref(ev), POINTER(XStructEvent)).contents   # .event is the drawable here
            dock = self.docks.get(s.event)
            if dock is not None and dock.damage:
                _xdamage.XDamageSubtract(self.d, dock.damage, 0, 0)
                _x.XFlush(self.d)
                if dock.matting or time.monotonic() < dock.provoked:
                    # the icon repainting because WE cleared it (the black / white photos): no news. Looking
                    # again would clear it again and so on: once a second for ever with an icon that never
                    # paints quite the same twice (the old 1 Hz XDamageNotify loop)
                    dock.ignored += 1
                else:
                    self._look_soon(dock)
        elif t == SELECTION_CLEAR:
            s = ctypes.cast(byref(ev), POINTER(XStructEvent)).contents
            if self.owner and s.event == self.owner:                     # another tray took over
                log("another program took the tray over")
                self.release()

    # ---- docking
    def _name(self, win):
        cls = self.x.get_text(win, "WM_CLASS").split("\n")
        title = self.x.get_text(win, "_NET_WM_NAME") or self.x.get_text(win, "WM_NAME")
        base = cls[0] if cls and cls[0] else ""
        # a script run by an interpreter reports its file name ("watcher.py") or the interpreter:
        # its title or class says what it is (e.g. the Event Viewer watcher)
        if base.lower().endswith((".py", ".pyw", ".sh", ".pl", ".rb", ".js")) or \
                base.lower().rstrip("0123456789.") in ("python", "perl", "ruby", "node", "sh", "bash"):
            base = title or (cls[1] if len(cls) > 1 and cls[1] else "") or base
        base = (base or title or "icon")[:200]
        ident, n = base, 2
        used = {d.id for d in self.docks.values()}
        while ident in used:
            ident, n = "%s#%d" % (base, n), n + 1
        return ident, title or (cls[-1] if cls else "")

    def _park_spot(self):
        """Behind the bar: there the holder can never catch a click meant for something else."""
        if self.tray is not None:
            from widgets import screen_rect
            try:
                r = screen_rect(self.tray.bar)
                return r[0] + max(0, r[2] - self.size), r[1] + max(0, r[3] - self.size)
            except Exception:
                pass
        screen = _x.XDefaultScreen(self.d)
        return (_x.XDisplayWidth(self.d, screen) - self.size, _x.XDisplayHeight(self.d, screen) - self.size)

    def _own_windows(self):
        own = {self.owner, self.x.root} | {d.holder for d in self.docks.values()}
        try:
            from gi.repository import Gtk
            for top in Gtk.Window.list_toplevels():
                gw = top.get_window()
                if gw is not None and hasattr(gw, "get_xid"):
                    own.add(gw.get_xid())
        except Exception:
            pass
        return own

    def _dock(self, win):
        if not win or win in self.docks or len(self.docks) >= 64 or win in self._own_windows():
            return                                  # also: never swallow one of the taskbar's own windows
        before = xutil.X.errors
        a = XSetWindowAttributes()
        a.override_redirect, a.event_mask = 1, SUBSTRUCTURE_NOTIFY
        mask = (1 << 9) | (1 << 11) | (1 << 1) | (1 << 3)               # override, events, back + border pixel
        px, py = self._park_spot()
        # Default depth, black background: without a compositor the icons are plain windows that
        # show their parent's background where they are transparent (see _matte).
        holder = _x.XCreateWindow(self.d, self.x.root, px, py, self.size, self.size, 0, 0, 1, None, mask, byref(a))
        # 0 = automatic: the server keeps its picture off-screen for XGetImage and still draws the
        # holder where it shows (it never does: lowered behind the bar). NEVER 1 = manual: see the top.
        _xc.XCompositeRedirectWindow(self.d, holder, 0)
        _x.XLowerWindow(self.d, holder)
        _x.XMapWindow(self.d, holder)
        _x.XLowerWindow(self.d, holder)
        ident, title = self._name(win)
        _x.XAddToSaveSet(self.d, win)                                   # if the taskbar dies the icon survives
        _x.XReparentWindow(self.d, win, holder, 0, 0)
        _x.XResizeWindow(self.d, win, self.size, self.size)
        _x.XMapWindow(self.d, win)
        ev = xutil.XEvent()                                             # XEMBED_EMBEDDED_NOTIFY
        ev.xclient.type = CLIENT_MESSAGE
        ev.xclient.window = win
        ev.xclient.message_type = self.x.atom("_XEMBED")
        ev.xclient.format = 32
        ev.xclient.l[0], ev.xclient.l[1], ev.xclient.l[2], ev.xclient.l[3], ev.xclient.l[4] = 0, 0, 0, holder, 0
        _x.XSendEvent(self.d, win, 0, 0, byref(ev))
        _x.XSync(self.d, 0)
        if xutil.X.errors != before:                                    # the window was gone already
            log("window %#x could not be docked (X error %s)" % (win, xutil.X.last_error))
            _x.XUnmapWindow(self.d, win)             # give it back before the holder goes, or a
            _x.XReparentWindow(self.d, win, self.x.root, 0, 0)     # window that did get in dies with it
            _x.XDestroyWindow(self.d, holder)
            _x.XSync(self.d, 0)
            return
        pids = self.x.get_cardinals(win, "_NET_WM_PID") or []
        pid = int(pids[0]) if pids and int(pids[0]) > 1 else None
        wm_cls = tuple(p for p in self.x.get_text(win, "WM_CLASS").split("\n") if p)
        dock = self.docks[win] = Docked(win, holder, ident, title, pid=pid, wm_class=wm_cls)
        if self._damage_event():
            dock.damage = _xdamage.XDamageCreate(self.d, win, 3)          # XDamageReportNonEmpty
        self._poll_start()
        self._show(dock)
        for ms in (120, 400, 1200):
            GLib.timeout_add(ms, self._refresh, win)

    def _fit(self, dock):
        _x.XResizeWindow(self.d, dock.holder, self.size, self.size)
        _x.XResizeWindow(self.d, dock.win, self.size, self.size)
        dock.resized = 0
        _x.XFlush(self.d)

    def _show(self, dock):
        """Give the docked window an icon in the current tray."""
        if self.tray is None or dock.item is not None and dock.item.tray is self.tray:
            return
        item = dock.item = XItem(self.tray, self, dock)
        self.tray.items[item.service] = item
        if dock.pixbuf is not None or dock.tries >= 3:
            item.changed()

    def _undock(self, win, alive=True):
        dock = self.docks.pop(win, None)
        if dock is None:
            return
        timer = self._parks.pop(win, 0)
        if timer:
            GLib.source_remove(timer)
        if dock.later:
            GLib.source_remove(dock.later)
            dock.later = 0
        if alive and dock.damage:                       # (it goes with a destroyed window by itself)
            _xdamage.XDamageDestroy(self.d, dock.damage)
        if alive:
            _x.XUnmapWindow(self.d, win)
            _x.XReparentWindow(self.d, win, self.x.root, 0, 0)
        _x.XDestroyWindow(self.d, dock.holder)
        _x.XSync(self.d, 0)
        if dock.item is not None and self.tray is not None:
            self.tray._removed(dock.item.service)

    def release(self):
        """Stop being the tray: give every window back."""
        for win in list(self.docks):
            self._undock(win)
        if self.owner:
            _x.XDestroyWindow(self.d, self.owner)
            _x.XSync(self.d, 0)
            self.owner = 0
        if self._poll:
            GLib.source_remove(self._poll)
            self._poll = 0
        if self._retry:
            GLib.source_remove(self._retry)
            self._retry = 0
        self.why = "released"

    # ---- pictures
    def _damage_event(self):
        """The event number of XDamageNotify, 0 without the Damage extension."""
        if self._damage is None:
            self._damage = 0
            if _xdamage is not None and self.d:
                ev, err = c_int(), c_int()
                if _xdamage.XDamageQueryExtension(self.d, byref(ev), byref(err)):
                    self._damage = ev.value
        return self._damage

    def _look_soon(self, dock):
        """An icon repainted: read its picture shortly, but never more often than once a second
        (what the timer below did), whatever the program paints."""
        if dock.later:
            return
        wait = 150 if time.monotonic() - dock.looked >= 1.0 else int(1000 * (1.0 - (time.monotonic() - dock.looked))) + 20
        dock.later = GLib.timeout_add(max(150, wait), self._look, dock.win)

    def _look(self, win):
        dock = self.docks.get(win)
        if dock is None:
            return False
        if dock.matting:                                # the two photos are being taken: after them
            return True
        dock.later = 0
        dock.looked = time.monotonic()
        self._refresh(win)
        return False

    def _poll_start(self):
        """Old-style icons do not say when they repaint. With the Damage extension the X server
        says it (no timer at all); without it: look once a second, but only while there is an icon."""
        if self.docks and self.owner and not self._poll and not self._damage_event():
            self._poll = GLib.timeout_add(1000, self._poll_all)

    def _poll_all(self):
        if not self.docks:
            self._poll = 0
            return False
        for win in list(self.docks):
            self._refresh(win)
        return True

    def _refresh(self, win):
        dock = self.docks.get(win)
        if dock is None or dock.matting:
            return False
        dock.tries += 1
        dock.looks += 1
        got = self._raw(win)
        if got is not None and got[0] != dock.sum:
            key, raw, depth, w, h = got
            if depth == 32 and any(raw[3::4]):          # a compositor is on: the icon has real alpha
                dock.sum = key
                self._set(dock, self._pixbuf(raw, raw[3::4], w, h, premultiplied=True))
            else:                                       # take the second photo, on white
                dock.matting = True
                self._background(dock, 0xFFFFFF)
                GLib.timeout_add(130, self._matte, win, got)
        elif dock.item is not None and not dock.item.ready and dock.tries >= 3:
            dock.item.changed()                         # no picture after a second: show a stand-in
        return False

    PROVOKED_S = 0.6           # how long after our own clear a repaint counts as its answer

    def _background(self, dock, pixel):
        """The holder's background for the next photo; the icon (ParentRelative) shows it once cleared.
        One clear, of the icon window only (the holder is covered by it: clearing it too only added a
        repaint), and the repaint that answers it is not taken for a change of the icon."""
        _x.XSetWindowBackground(self.d, dock.holder, pixel)
        _x.XClearArea(self.d, dock.win, 0, 0, 0, 0, 1)                  # 1 = the program repaints it
        _x.XFlush(self.d)
        dock.provoked = time.monotonic() + self.PROVOKED_S

    def _matte(self, win, black):
        """Same picture on black and on white: where the two differ the icon is see-through."""
        dock = self.docks.get(win)
        if dock is None:
            return False
        white = self._raw(win)
        self._background(dock, 0)
        dock.matting = False
        key, raw, _depth, w, h = black
        if white is None or white[3:] != black[3:]:
            # no second photo (gone, resized meanwhile): keep the picture, but remember this one, so the
            # same picture is not matted again and again
            dock.sum = key
            if dock.pixbuf is None:
                self._set(dock, self._pixbuf(raw, b"\xff" * (w * h), w, h))
            return False
        wr = white[1]
        n = w * h
        alpha = bytearray(b"\xff" * n)
        out = bytearray(raw)
        if wr != raw:
            for i in range(n):
                o = i * 4
                diff = max(wr[o] - raw[o], wr[o + 1] - raw[o + 1], wr[o + 2] - raw[o + 2], 0)
                if diff:
                    al = 255 - diff
                    alpha[i] = al
                    if 0 < al:
                        out[o] = min(255, raw[o] * 255 // al)
                        out[o + 1] = min(255, raw[o + 1] * 255 // al)
                        out[o + 2] = min(255, raw[o + 2] * 255 // al)
        dock.sum = key
        self._set(dock, self._pixbuf(bytes(out), bytes(alpha), w, h))
        return False

    def _set(self, dock, pixbuf):
        dock.pixbuf = pixbuf
        if dock.item is not None:
            dock.item.changed()

    def _raw(self, win):
        """(checksum, BGRX bytes, depth, width, height) of what the icon window shows, or None."""
        before = xutil.X.errors
        a = thumbs.XWindowAttributes()
        if not _x.XGetWindowAttributes(self.d, win, byref(a)) or a.map_state != 2 or a.width < 2 or a.height < 2:
            return None
        w, h = min(a.width, 96), min(a.height, 96)       # icons are 48 px; more would only cost time
        image = _x.XGetImage(self.d, win, 0, 0, w, h, 0xFFFFFFFF, 2)
        if not image or xutil.X.errors != before:
            return None
        try:
            im = image.contents
            if im.bits_per_pixel != 32:
                return None
            raw = ctypes.string_at(im.data, im.bytes_per_line * im.height)
            if im.bytes_per_line != w * 4:
                raw = b"".join(raw[y * im.bytes_per_line:y * im.bytes_per_line + w * 4] for y in range(h))
        finally:
            _x.XDestroyImage(image)
        return (zlib.crc32(raw), a.depth, w, h), raw, a.depth, w, h

    @staticmethod
    def _pixbuf(raw, alpha, w, h, premultiplied=False):
        rgba = bytearray(w * h * 4)
        rgba[0::4], rgba[1::4], rgba[2::4], rgba[3::4] = raw[2::4], raw[1::4], raw[0::4], alpha     # BGRA -> RGBA
        if premultiplied and min(alpha) < 255:
            for i in range(0, len(rgba), 4):
                al = rgba[i + 3]
                if 0 < al < 255:
                    rgba[i] = min(255, rgba[i] * 255 // al)
                    rgba[i + 1] = min(255, rgba[i + 1] * 255 // al)
                    rgba[i + 2] = min(255, rgba[i + 2] * 255 // al)
        return GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(bytes(rgba)), GdkPixbuf.Colorspace.RGB,
                                               True, 8, w, h, w * 4)

    # ---- clicks
    def click(self, dock, button, x_root, y_root):
        """Pass a click on: the icon's window is put under the pointer, then gets press + release."""
        if dock.win not in self.docks:
            return
        screen = _x.XDefaultScreen(self.d)
        half = self.size // 2
        hx = max(0, min(x_root - half, _x.XDisplayWidth(self.d, screen) - self.size))
        hy = max(0, min(y_root - half, _x.XDisplayHeight(self.d, screen) - self.size))
        _x.XMoveWindow(self.d, dock.holder, hx, hy)         # (still lowered: under the bar, unseen)
        _x.XSync(self.d, 0)
        a = thumbs.XWindowAttributes()
        listens = _x.XGetWindowAttributes(self.d, dock.win, byref(a)) and a.all_event_masks & (1 << 2)
        px, py = self.x.pointer()[:2]
        if not listens and _xt is not None and abs(px - x_root) <= half and abs(py - y_root) <= half:
            # the program takes only real mouse events: the holder goes on top under the pointer
            # just for this click (over the tray icon it stands for), so a button pressed by the
            # X server lands in the icon; lowered again right after
            _x.XRaiseWindow(self.d, dock.holder)
            _x.XSync(self.d, 0)
            _xt.XTestFakeButtonEvent(self.d, button, 1, 0)
            _xt.XTestFakeButtonEvent(self.d, button, 0, 0)
        else:
            held = {1: 0x100, 2: 0x200, 3: 0x400, 4: 0x800, 5: 0x1000}.get(button, 0)
            for kind, state in ((BUTTON_PRESS, 0), (BUTTON_RELEASE, held)):
                ev = xutil.XEvent()
                k = ev.xkey                             # XButtonEvent has the same layout
                k.type, k.window, k.root, k.subwindow, k.time = kind, dock.win, self.x.root, 0, 0
                k.x, k.y, k.x_root, k.y_root = x_root - hx, y_root - hy, x_root, y_root
                k.state, k.keycode, k.same_screen = state, button, 1
                _x.XSendEvent(self.d, dock.win, 0, 1 << (2 if kind == BUTTON_PRESS else 3), byref(ev))
        _x.XLowerWindow(self.d, dock.holder)
        _x.XSync(self.d, 0)
        old = self._parks.pop(dock.win, 0)
        if old:
            GLib.source_remove(old)
        # the program may still ask where its icon is (to place a menu): go back behind the bar later
        self._parks[dock.win] = GLib.timeout_add(2500, self._park, dock.win)
        for ms in (150, 600):
            GLib.timeout_add(ms, self._refresh, dock.win)

    def _park(self, win):
        self._parks.pop(win, None)
        dock = self.docks.get(win)
        if dock is not None:
            px, py = self._park_spot()
            _x.XMoveWindow(self.d, dock.holder, px, py)
            _x.XLowerWindow(self.d, dock.holder)
            _x.XFlush(self.d)
        return False


HOST = Host()
