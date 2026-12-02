"""Notification area: the icons applications put in the tray (StatusNotifierItem protocol).

  Watcher    the D-Bus service applications register their icons with (org.kde.StatusNotifierWatcher).
             If another program already provides it, we just listen to that one.
  Item       one application's icon: its properties, clicks, menu
  Tray       the bar part: icons kept on the bar + the ^ button with the overflow flyout.
             Drag an icon onto ^ / the flyout to tuck it away, drag it out to keep it on the bar.

Old XEmbed icons are hosted by the taskbar itself (xembed.py) and show as normal icons here.
"""
import os
import shutil

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango   # noqa: E402

import look
from dbusmenu import DBusMenu
from widgets import Cell, Flyout, set_icon, collect_soon

WATCHER, WATCHER_PATH = "org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher"
MAX_ITEMS, MAX_PER_SENDER = 64, 8       # tray icons in all / from one program
MAX_ORDER = 300                         # remembered icon names (programs seen at some time)
_THEME_PATHS = set()                    # icon folders already given to GTK (once per process)
_FILES = {}                             # (IconThemePath, IconName) -> [(px or None for SVG, file)]
SNI = "org.kde.StatusNotifierItem"
PROPS = "org.freedesktop.DBus.Properties"
DND_TARGET = "application/x-nfua-taskbar-tray-icon"
WATCHER_XML = """<node><interface name="org.kde.StatusNotifierWatcher">
<method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method>
<method name="RegisterStatusNotifierHost"><arg type="s" direction="in"/></method>
<property name="RegisteredStatusNotifierItems" type="as" access="read"/>
<property name="IsStatusNotifierHostRegistered" type="b" access="read"/>
<property name="ProtocolVersion" type="i" access="read"/>
<signal name="StatusNotifierItemRegistered"><arg type="s"/></signal>
<signal name="StatusNotifierItemUnregistered"><arg type="s"/></signal>
<signal name="StatusNotifierHostRegistered"/>
<signal name="StatusNotifierHostUnregistered"/>
</interface></node>"""


class Watcher:
    """Keeps the list of registered icons. on_added(service) / on_removed(service) are called
    for every icon, whether we are the watcher ourselves or follow somebody else's."""

    def __init__(self, on_added, on_removed):
        self.on_added, self.on_removed = on_added, on_removed
        self.conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.items = {}
        self.owners = {}           # item -> the connection that registered it            # service -> name-watch id (own mode)
        self.own = False
        self._remote_sub = []
        # The object must exist before we ask for the name: applications call
        # RegisterStatusNotifierItem the instant the name appears.
        info = Gio.DBusNodeInfo.new_for_xml(WATCHER_XML).interfaces[0]
        self._reg = self.conn.register_object(WATCHER_PATH, info, self._method, self._get, None)
        self._owner_id = Gio.bus_own_name_on_connection(
            self.conn, WATCHER, Gio.BusNameOwnerFlags.NONE, self._acquired, self._lost)

    def stop(self):
        Gio.bus_unown_name(self._owner_id)
        for wid in self.items.values():
            if wid:
                Gio.bus_unwatch_name(wid)
        self.items.clear()
        self._drop_remote()
        if self._reg:
            self.conn.unregister_object(self._reg)
            self._reg = 0

    # ---- we are the watcher
    def _acquired(self, conn, _name):
        self._drop_remote()
        for s in list(self.items):
            self._remove(s)
        self.own = True
        conn.emit_signal(None, WATCHER_PATH, WATCHER, "StatusNotifierHostRegistered", None)

    def _method(self, conn, sender, _path, _iface, method, params, invocation):
        if method == "RegisterStatusNotifierItem":
            service = params.unpack()[0]
            if service.startswith("/"):
                full = sender + service
            elif service.startswith(":") or "." in service:
                full = service + "/StatusNotifierItem"
            else:
                full = sender + "/StatusNotifierItem"
            bus, _, path = full.partition("/")
            mine = sum(1 for s in self.owners.values() if s == sender)
            if (len(full) > 512 or not Gio.dbus_is_name(bus) or not GLib.Variant.is_object_path("/" + path)
                    or len(self.items) >= MAX_ITEMS or mine >= MAX_PER_SENDER):
                # nonsense, or one program flooding the tray: answered politely, not shown
                invocation.return_value(None)
                return
            if full not in self.items:
                self.owners[full] = sender
                self.items[full] = Gio.bus_watch_name_on_connection(
                    conn, bus, Gio.BusNameWatcherFlags.NONE, None,
                    lambda _c, _n, full=full: self._remove(full))
                conn.emit_signal(None, WATCHER_PATH, WATCHER, "StatusNotifierItemRegistered",
                                 GLib.Variant("(s)", (full,)))
                self.on_added(full)
        invocation.return_value(None)

    def _get(self, _conn, _sender, _path, _iface, prop):
        if prop == "RegisteredStatusNotifierItems":
            return GLib.Variant("as", list(self.items))
        if prop == "IsStatusNotifierHostRegistered":
            return GLib.Variant("b", True)
        return GLib.Variant("i", 0)

    def _remove(self, full):
        self.owners.pop(full, None)
        wid = self.items.pop(full, None)
        if wid:
            Gio.bus_unwatch_name(wid)
        if self.own:
            self.conn.emit_signal(None, WATCHER_PATH, WATCHER, "StatusNotifierItemUnregistered",
                                  GLib.Variant("(s)", (full,)))
        self.on_removed(full)

    # ---- somebody else is the watcher (e.g. xfce4-panel still running)
    def _lost(self, conn, _name):
        self.own = False
        if conn is None or conn.is_closed():        # the session bus itself went away (logout)
            return
        for s in list(self.items):
            self._remove(s)
        if self._remote_sub:
            return

        def registered(_c, _s, _p, _i, _sig, params):
            full = self._normal(params.unpack()[0])
            if full not in self.items:
                self.items[full] = 0
                self.on_added(full)

        def unregistered(_c, _s, _p, _i, _sig, params):
            full = self._normal(params.unpack()[0])
            if full in self.items:
                self._remove(full)
        self._remote_sub = [
            conn.signal_subscribe(WATCHER, WATCHER, "StatusNotifierItemRegistered", WATCHER_PATH, None,
                                  Gio.DBusSignalFlags.NONE, registered),
            conn.signal_subscribe(WATCHER, WATCHER, "StatusNotifierItemUnregistered", WATCHER_PATH, None,
                                  Gio.DBusSignalFlags.NONE, unregistered),
        ]

        def got(c, res):
            try:
                names = c.call_finish(res).unpack()[0]
            except GLib.Error:
                return
            for s in names:
                full = self._normal(s)
                if full not in self.items and not self.own:
                    self.items[full] = 0
                    self.on_added(full)
        conn.call(WATCHER, WATCHER_PATH, PROPS, "Get",
                  GLib.Variant("(ss)", (WATCHER, "RegisteredStatusNotifierItems")),
                  GLib.VariantType("(v)"), Gio.DBusCallFlags.NONE, 3000, None, got)
        conn.call(WATCHER, WATCHER_PATH, WATCHER, "RegisterStatusNotifierHost",
                  GLib.Variant("(s)", (conn.get_unique_name(),)), None, Gio.DBusCallFlags.NONE, 3000, None, None)

    @staticmethod
    def _normal(s):
        return s if "/" in s else s + "/StatusNotifierItem"

    def _drop_remote(self):
        for sid in self._remote_sub:
            self.conn.signal_unsubscribe(sid)
        self._remote_sub = []


def icon_files(folder, name):
    """The picture files an app means with IconThemePath + IconName: [(px, path)], px = None for
    an SVG. Looked up directly (folder/name.png|svg, folder/hicolor/<size>[@scale]/apps/name.*),
    without touching GTK's icon theme."""
    if not folder or not name or not os.path.isabs(folder) or "/" in name or len(folder) > 1024 or len(name) > 255:
        return []
    if folder.startswith(("/mnt/", "/media/", "/net/", "/run/media/", "/proc/", "/sys/")):
        return []                                      # never wait on a sleeping network share
    key = (folder, name)
    if key in _FILES:
        return _FILES[key]
    found = []
    try:
        for ext in (".png", ".svg"):
            f = os.path.join(folder, name + ext)
            if os.path.isfile(f):
                found.append((None if ext == ".svg" else _png_px(f), f))
        base = os.path.join(folder, "hicolor")
        for sub in (os.listdir(base) if os.path.isdir(base) else [])[:40]:
            for ext in (".png", ".svg"):
                f = os.path.join(base, sub, "apps", name + ext)
                if not os.path.isfile(f):
                    continue
                if ext == ".svg":
                    found.append((None, f))
                    continue
                size, _, mult = sub.partition("@")       # "22x22", "16x16@2"
                n = size.split("x")[0]
                if n.isdigit():
                    found.append((int(n) * (int(mult) if mult.isdigit() and int(mult) > 0 else 1), f))
    except OSError:
        found = []
    if len(_FILES) > 400:
        _FILES.clear()
    _FILES[key] = found
    return found


def _png_px(path):
    """Width of a PNG file from its header (0 if unreadable)."""
    try:
        with open(path, "rb") as f:
            head = f.read(24)
        return int.from_bytes(head[16:20], "big") if head[:8] == b"\x89PNG\r\n\x1a\n" else 0
    except OSError:
        return 0


CUT = 16                                # alpha above this is a picture's visible content
MAX_TRIES = 8                           # pictures looked at per icon at most


def content_box(pb):
    """(x, y, w, h) of the pixels of `pb` with alpha > CUT (the artwork without its transparent
    margin); the whole picture when it has no alpha; None when nothing is visible."""
    w, h = pb.get_width(), pb.get_height()
    if w <= 0 or h <= 0:
        return None
    if not pb.get_has_alpha() or pb.get_n_channels() != 4 or pb.get_bits_per_sample() != 8:
        return (0, 0, w, h)
    rs, px = pb.get_rowstride(), pb.read_pixel_bytes().get_data()
    alpha = b"".join(px[y * rs + 3:y * rs + w * 4:4] for y in range(h))
    rows = [y for y in range(h) if max(alpha[y * w:(y + 1) * w]) > CUT]
    if not rows:
        return None
    band = alpha[rows[0] * w:(rows[-1] + 1) * w]
    cols = [x for x in range(w) if max(band[x::w]) > CUT]
    return (cols[0], rows[0], cols[-1] - cols[0] + 1, rows[-1] - rows[0] + 1)


def fit(pb, want, content):
    """The visible content of `pb` (content_box) scaled so its longer side is `content` px
    (smoothly down; up only when no larger picture was there), aspect kept, centred on a
    transparent want x want square. None when nothing is visible."""
    if pb is None:
        return None
    box = content_box(pb)
    if box is None:
        return None
    x, y, w, h = box
    if not pb.get_has_alpha():
        pb = pb.add_alpha(False, 0, 0, 0)
    part = pb if (w, h) == (pb.get_width(), pb.get_height()) else pb.new_subpixbuf(x, y, w, h)
    content = max(1, min(content, want))
    if max(w, h) != content:
        k = content / float(max(w, h))
        tw, th = max(1, int(round(w * k))), max(1, int(round(h * k)))
        part = part.scale_simple(tw, th, GdkPixbuf.InterpType.HYPER if k < 1 else GdkPixbuf.InterpType.BILINEAR)
        w, h = tw, th
    if w == want and h == want:
        return part
    out = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, want, want)
    out.fill(0)
    w, h = min(w, want), min(h, want)
    part.copy_area(0, 0, w, h, out, (want - w) // 2, (want - h) // 2)
    return out


def square(pb, want, content=None):
    """`pb` fitted into want x want by its visible content (fit); content defaults to want."""
    return fit(pb, want, want if content is None else content)


def _order(px, want):
    """Which picture to try first for `want` px (lowest first): the exact size, then an SVG, then
    the larger ones from the nearest up (scaled down), then the smaller ones from the largest."""
    if px == want:
        return (0, 0)
    if px is None:
        return (1, 0)
    return (2, px) if px > want else (3, -px)


def pick(cands, want, content):
    """The icon from the pictures an app offers: cands = [(px or None for an SVG, source order,
    load(at) -> pixbuf or None)]. Pictures carry transparent margins, so what counts is the size of
    their visible content: the first one in _order whose content is at least `content` px on its
    longer side is cropped to it and scaled down to `content` px (an exact-size picture with no
    margin stays 1:1); an SVG whose content is smaller is drawn 4x larger and scaled down; when
    no picture holds that much, the one with the largest content is scaled up. Centred on a
    want x want square; None when nothing could be loaded."""
    fallback = None                                  # (content px, pixbuf)
    for px, _o, load in sorted(cands, key=lambda c: _order(c[0], want) + (c[1],))[:MAX_TRIES]:
        pb = load(want)
        box = content_box(pb) if pb is not None else None
        if box is None:
            continue
        long = max(box[2], box[3])
        if long >= content:
            return fit(pb, want, content)
        if px is None:
            big = load(min(want * 4, 512))
            if big is not None and content_box(big) is not None:
                return fit(big, want, content)
        if fallback is None or long > fallback[0]:
            fallback = (long, pb)
    return fit(fallback[1], want, content) if fallback else None


def load_file(path, svg, at):
    """A picture file as a pixbuf (an SVG drawn at `at` px), or None."""
    try:
        if svg or path.lower().endswith(".svg"):
            return GdkPixbuf.Pixbuf.new_from_file_at_size(path, at, at)
        return GdkPixbuf.Pixbuf.new_from_file(path)
    except GLib.Error:
        return None


def theme_candidates(name, want):
    """[(px or None, 1, load)] for an icon name of the icon theme (one per size it has)."""
    theme = Gtk.IconTheme.get_default()
    if not theme.has_icon(name):
        return []
    sizes = sorted({(None if n < 0 else n) for n in (theme.get_icon_sizes(name) or []) if n != 0},
                   key=lambda n: _order(n, want))

    def loader(px):
        def load(at):
            flags = Gtk.IconLookupFlags.FORCE_SVG if px is None else 0
            info = theme.lookup_icon(name, at if px is None else px, flags)
            f = info.get_filename() if info is not None else None
            if f:
                pb = load_file(f, px is None, at)
                if pb is not None:
                    return pb
            info = theme.lookup_icon(name, at if px is None else px, Gtk.IconLookupFlags.FORCE_SIZE)
            try:
                return info.load_icon() if info is not None else None
            except GLib.Error:
                return None
        return load
    if not sizes:                                    # an unthemed picture: GTK scales it
        return [(want, 1, loader(want))]
    return [(px, 1, loader(px)) for px in sizes]


_SIGNAL_PROPS = {
    "NewTitle": ("Title",),
    "NewToolTip": ("ToolTip",),
    "NewStatus": ("Status",),
    "NewIcon": ("IconName", "IconPixmap", "IconThemePath"),
    "NewAttentionIcon": ("AttentionIconName", "AttentionIconPixmap"),
    "NewOverlayIcon": (),
}
_ICON_PROPS = frozenset(("Status", "IconName", "IconPixmap", "IconThemePath",
                         "AttentionIconName", "AttentionIconPixmap"))


# ------------------------------------------------------------------------------------------
class Item:
    def __init__(self, tray, service):
        self.tray = tray
        self.service = service
        self.bus, path = service.split("/", 1)
        self.path = "/" + path
        self.conn = tray.watcher.conn
        self.props = {}            # name -> GLib.Variant
        self.pid = None            # owning PID on the session bus (cached asynchronously)
        self.ready = False
        self.dead = False
        self.icon = TrayIcon(tray, self)
        self._fetch_timer = 0
        self._dirty_props = set()
        self._dirty_all = False
        self._deferred_props = set()
        self._deferred_all = False
        self._sub = self.conn.signal_subscribe(self.bus, SNI, None, self.path, None,
                                               Gio.DBusSignalFlags.NONE, self._signal)
        self._fetch_pid()
        self.fetch()

    def _fetch_pid(self):
        if not self.bus:
            return
        def got(conn, res):
            if self.dead:
                return
            try:
                self.pid = int(conn.call_finish(res).unpack()[0])
            except Exception:
                self.pid = None
        self.conn.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                       "GetConnectionUnixProcessID", GLib.Variant("(s)", (self.bus,)),
                       GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, 2000, None, got)

    def destroy(self):
        self.dead = True
        self.conn.signal_unsubscribe(self._sub)
        if self._fetch_timer:
            GLib.source_remove(self._fetch_timer)
            self._fetch_timer = 0
        self.icon.destroy()

    def is_hidden(self):
        """True when this item sits in the overflow grid and the overflow flyout is closed."""
        return (getattr(self.tray, "grid", None) is not None
                and self.icon.get_parent() is self.tray.grid
                and not self.tray.flyout.get_visible())

    # ---- properties
    def _signal(self, _conn=None, _sender=None, _path=None, _iface=None, signal=None, _params=None):
        if self.dead:
            return
        if not self.ready:
            self._dirty_all = True
            if not self._fetch_timer:
                self._fetch_timer = GLib.timeout_add(40, self._fetch_now)
            return
        props = _SIGNAL_PROPS.get(signal)
        if props == ():
            return
        if self.is_hidden():
            if props is None:
                self._deferred_all = True
                return
            if signal == "NewStatus":
                self._dirty_props.update(props)
            else:
                self._deferred_props.update(props)
                return
        else:
            if props is None:
                self._dirty_all = True
            else:
                self._dirty_props.update(props)
        if not self._fetch_timer:
            self._fetch_timer = GLib.timeout_add(40, self._fetch_now)

    def _fetch_now(self):
        self._fetch_timer = 0
        if not self.ready or self._dirty_all:
            self._dirty_all = False
            self._dirty_props.clear()
            self.fetch()
        elif self._dirty_props:
            names = sorted(self._dirty_props)
            self._dirty_props.clear()
            self._fetch_props(names)
        return False

    def flush_deferred(self):
        """Fetch any SNI properties deferred while this item was hidden in the closed overflow."""
        if self.dead or not self.ready or (not self._deferred_all and not self._deferred_props):
            return
        if self._deferred_all:
            self._dirty_all = True
            self._deferred_all = False
            self._deferred_props.clear()
        else:
            self._dirty_props.update(self._deferred_props)
            self._deferred_props.clear()
        if not self._fetch_timer:
            self._fetch_timer = GLib.timeout_add(1, self._fetch_now)

    def fetch(self):
        self.conn.call(self.bus, self.path, PROPS, "GetAll", GLib.Variant("(s)", (SNI,)),
                       GLib.VariantType("(a{sv})"), Gio.DBusCallFlags.NONE, 5000, None, self._got_all)

    def _fetch_props(self, names):
        """Fetch only the SNI properties named in `names` via Properties.Get."""
        left = [len(names)]
        got_vals = {}
        missing = set()

        def got(conn, res, name):
            try:
                got_vals[name] = conn.call_finish(res).get_child_value(0).get_variant()
            except GLib.Error as e:
                msg = str(e)
                if "InvalidArgs" in msg or "UnknownProperty" in msg:
                    missing.add(name)
            left[0] -= 1
            if left[0] == 0 and not self.dead:
                for k, v in got_vals.items():
                    self.props[k] = v
                for k in missing:
                    self.props.pop(k, None)
                self._changed(set(names))

        for n in names:
            self.conn.call(self.bus, self.path, PROPS, "Get", GLib.Variant("(ss)", (SNI, n)),
                           GLib.VariantType("(v)"), Gio.DBusCallFlags.NONE, 5000, None, got, n)

    def _got_all(self, conn, res):
        try:
            d = conn.call_finish(res).get_child_value(0)
        except GLib.Error:
            if not self.dead:
                self._fetch_each()
            return
        if self.dead:                                 # the answer came after the icon was removed
            return
        props = {}
        for i in range(d.n_children()):
            e = d.get_child_value(i)
            props[e.get_child_value(0).get_string()] = e.get_child_value(1).get_variant()
        self.props = props
        self._changed()

    def _fetch_each(self):
        """Some apps fail GetAll because of one broken property: read the ones we need one by one."""
        names = ["Id", "Title", "Status", "IconName", "IconThemePath", "IconPixmap", "ToolTip",
                 "Menu", "ItemIsMenu", "AttentionIconName", "AttentionIconPixmap"]
        left = [len(names)]
        props = {}

        def got(conn, res, name):
            try:
                props[name] = conn.call_finish(res).get_child_value(0).get_variant()
            except GLib.Error:
                pass
            left[0] -= 1
            if left[0] == 0 and props and not self.dead:
                self.props = props
                self._changed()
        for n in names:
            self.conn.call(self.bus, self.path, PROPS, "Get", GLib.Variant("(ss)", (SNI, n)),
                           GLib.VariantType("(v)"), Gio.DBusCallFlags.NONE, 5000, None, got, n)

    def text(self, name):
        v = self.props.get(name)
        try:
            return v.get_string() if v is not None and v.get_type_string() in ("s", "o") else ""
        except Exception:
            return ""

    @property
    def id(self):
        return self.text("Id") or self.text("Title") or self.bus

    @property
    def title(self):
        v = self.props.get("ToolTip")
        if v is not None and v.get_type_string() == "(sa(iiay)ss)":
            title = v.get_child_value(2).get_string()
            body = v.get_child_value(3).get_string()
            if title or body:
                return title, body
        return self.text("Title") or self.text("Id"), ""

    def _changed(self, changed=None):
        first = not self.ready
        self.ready = True
        if (changed is None or (changed & _ICON_PROPS)) and not self.is_hidden():
            self.icon.refresh()
        if first:
            self.tray.item_ready(self)
        elif self.tray.cfg["hide_passive"] and (changed is None or "Status" in changed):
            self.tray.arrange()
        else:
            self.tray.update_chevron()

    # ---- actions
    def _point(self, event):
        s = self.icon.get_scale_factor()
        return int(event.x_root * s), int(event.y_root * s)

    def call(self, method, params, on_error=None):
        def done(conn, res):
            try:
                conn.call_finish(res)
            except GLib.Error:
                if on_error:
                    on_error()
        self.conn.call(self.bus, self.path, SNI, method, params, None,
                       Gio.DBusCallFlags.NONE, 3000, None, done)

    def has_menu(self):
        p = self.text("Menu")
        return bool(p) and p not in ("/", "/NO_DBUSMENU")

    def activate(self, event):
        v = self.props.get("ItemIsMenu")
        is_menu = v is not None and v.get_type_string() == "b" and v.get_boolean()
        if is_menu:
            self.menu(event)
            return
        ev = event.copy()
        self.call("Activate", GLib.Variant("(ii)", self._point(event)), lambda: self.menu(ev))

    def secondary(self, event):
        self.call("SecondaryActivate", GLib.Variant("(ii)", self._point(event)))

    def scroll(self, delta, orientation):
        self.call("Scroll", GLib.Variant("(is)", (delta, orientation)))

    def menu(self, event):
        x, y = self._point(event)
        fallback = lambda: self.call("ContextMenu", GLib.Variant("(ii)", (x, y)))   # noqa: E731
        if self.has_menu():
            in_flyout = self.icon.get_toplevel() is self.tray.flyout
            DBusMenu(self.conn, self.bus, self.text("Menu")).popup(
                self.icon, event, on_closed=self.tray.flyout.close if in_flyout else None,
                on_failed=fallback)
        else:
            fallback()


class TrayIcon(Cell):
    def __init__(self, tray, item):
        super().__init__("item", "trayicon")
        self.tray, self.item = tray, item
        self.image = Gtk.Image()
        size, pad = tray.cfg["icon_size"], tray.cfg["padding"]
        self.image.set_size_request(size, size)
        from widgets import BAR, vertical
        if vertical():                              # stacked on a side bar: the room above and below
            self.image.set_margin_top(pad)
            self.image.set_margin_bottom(pad)
        else:
            self.image.set_margin_start(pad)
            self.image.set_margin_end(pad)
        self.add(self.image)
        if BAR.get("w11"):                          # the modern look: in a rounded tile
            from widgets import tile_part
            tile_part(self)
        self._press = None
        self._sig = None
        self.set_has_tooltip(True)
        self.connect("query-tooltip", self._tooltip)
        self.connect("motion-notify-event", self._motion)
        self.connect("drag-begin", self._drag_begin)
        self.connect("drag-data-get", self._drag_get)
        self.connect("drag-end", lambda *_: self.tray.drag_ended())

    def _tooltip(self, _w, _x, _y, _kbd, tooltip):
        title, body = self.item.title
        if not title and not body:
            return False
        title, body = title[:300], body[:1000]
        if body and body != title:
            try:                                      # the body may carry simple markup; if it is not
                Pango.parse_markup(body, -1, "\0")    # valid markup it is shown as plain text
                tooltip.set_markup("%s\n%s" % (GLib.markup_escape_text(title), body) if title else body)
            except GLib.Error:
                tooltip.set_text("%s\n%s" % (title, body) if title else body)
        else:
            tooltip.set_text(title)
        return True

    def refresh(self):
        it = self.item
        if hasattr(it, "render"):                   # an old-style icon: its picture comes from xembed.py
            self.set_class("attention", False)
            it.render(self)
            return
        if hasattr(it, "is_hidden") and it.is_hidden():
            return
        size, scale = self.tray.cfg["icon_size"], self.get_scale_factor()
        want = size * scale                       # 16 logical px = 32 screen px at 200 %
        content = self.tray.content_px(want)      # the artwork's longer side (tray.icon_content)
        attention = it.text("Status") == "NeedsAttention"
        self.set_class("attention", attention)
        self.tray.add_icon_path(it.text("IconThemePath"))
        pairs = ((("AttentionIconName", "AttentionIconPixmap"),) if attention else ()) + (("IconName", "IconPixmap"),)
        for name_key, pix_key in pairs:
            # every picture the app offers for this state (its name: in its own folder or the
            # icon theme; its pixmaps): its visible content fitted to `content` px (pick)
            name, pix = it.text(name_key), it.props.get(pix_key)
            if pix is not None and (pix.get_type_string() != "a(iiay)" or not pix.n_children()):
                pix = None
            if not name and pix is None:
                continue
            raw = pix.get_data_as_bytes() if pix is not None else None
            sig = (name, it.text("IconThemePath"), want, content, look.is_light(), self.tray.theme_serial,
                   raw.get_size() if raw is not None else 0, hash(raw.get_data()) if raw is not None else 0)
            if sig == self._sig:
                return
            cands = []
            if name:
                for px, path in icon_files(it.text("IconThemePath"), name):
                    cands.append((px, 0, lambda at, px=px, path=path: load_file(look.glyph(path), px is None, at)))
                if not cands:
                    cands = theme_candidates(name, want)
            if pix is not None:
                cands += self._pixmap_candidates(pix)
            pb = pick(cands, want, content)
            if pb is not None and set_icon(self.image, pb, size):
                self._sig = sig
                return
        self._sig = None
        set_icon(self.image, "application-x-executable", size)

    @staticmethod
    def _pixmap_candidates(pix):
        """[(px, 2, load)] for the pictures of an IconPixmap list."""
        out = []
        for i in range(min(pix.n_children(), 32)):
            c = pix.get_child_value(i)
            w, h = c.get_child_value(0).get_int32(), c.get_child_value(1).get_int32()
            if w <= 0 or h <= 0 or w > 4096 or h > 4096:
                continue

            def load(_at, c=c, w=w, h=h):
                data = c.get_child_value(2).get_data_as_bytes().get_data()
                if len(data) < w * h * 4:
                    return None
                rgba = bytearray(w * h * 4)                 # network-order ARGB -> RGBA
                rgba[0::4], rgba[1::4], rgba[2::4], rgba[3::4] = data[1::4], data[2::4], data[3::4], data[0::4]
                pb = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(bytes(rgba)), GdkPixbuf.Colorspace.RGB,
                                                     True, 8, w, h, w * 4)
                return look.ink(pb)
            out.append((max(w, h), 2, load))
        return out

    # ---- clicks
    def pressed(self, event):
        self._press = (event.x_root, event.y_root, event.copy()) if event.button == 1 else None

    def released(self, event, is_click):
        self._press = None
        return False

    def clicked(self, event):
        in_flyout = self.get_toplevel() is self.tray.flyout
        if event.button == 1:
            v = self.item.props.get("ItemIsMenu")
            is_menu = v is not None and v.get_type_string() == "b" and v.get_boolean()
            self.item.activate(event)
            if in_flyout and not is_menu:                 # the app comes up: the flyout is done
                self.tray.flyout.close()
        elif event.button == 2:
            self.item.secondary(event)
        elif event.button == 3:
            self.item.menu(event)

    def scrolled(self, direction, event):
        d = {Gdk.ScrollDirection.UP: (-120, "vertical"), Gdk.ScrollDirection.DOWN: (120, "vertical"),
             Gdk.ScrollDirection.LEFT: (-120, "horizontal"), Gdk.ScrollDirection.RIGHT: (120, "horizontal")}
        if direction in d:
            self.item.scroll(*d[direction])

    # ---- drag between the bar and the overflow
    def _motion(self, _w, ev):
        if self._press and ev.state & Gdk.ModifierType.BUTTON1_MASK:
            if abs(ev.x_root - self._press[0]) + abs(ev.y_root - self._press[1]) > 8:
                press_event = self._press[2]
                self._press = None
                self._pressed = 0
                self.unset_state_flags(Gtk.StateFlags.ACTIVE)
                targets = Gtk.TargetList.new([Gtk.TargetEntry.new(DND_TARGET, Gtk.TargetFlags.SAME_APP, 0)])
                self.drag_begin_with_coordinates(targets, Gdk.DragAction.MOVE, 1, press_event, -1, -1)
        return False

    def _drag_begin(self, _w, context):
        g = self.image.get_property("gicon")
        if g is not None:
            Gtk.drag_set_icon_gicon(context, g, 0, 0)
        self.tray.drag_started(self)
        self.tray._drag_context = context

    def _drag_get(self, _w, _context, data, _info, _time):
        data.set(Gdk.Atom.intern(DND_TARGET, False), 8, self.item.id.encode())

# ------------------------------------------------------------------------------------------
class Chevron(Cell):
    """The ^ button that opens the overflow flyout."""

    def __init__(self, tray):
        super().__init__("item", "chevron")
        self.tray = tray
        from widgets import vertical
        # as wide as a tray icon's slot (the row's even pitch: 24 px; icon + 2 x padding, + the modern tiles' 2 + 2)
        from widgets import BAR
        c = tray.cfg
        pitch = int(c.get("icon_size", 16)) + 2 * int(c.get("padding", 4)) + (4 if BAR.get("w11") else 0)
        self.pitch = pitch
        self.set_size_request(*((-1, pitch) if vertical() else (pitch, -1)))   # the glyph: a CSS background (style.css)
        bar = tray.bar
        import widgets
        self.drawn = None
        if widgets.glyphs_drawn(bar):
            # drawn in code, crisp at every scale (glyphs.py, M-36): a picture of exactly the screen size; the
            # style sheets' picture layer is switched off for class "drawn" (the generated sheet), the line stays
            import glyphs
            import look
            edge = BAR.get("edge", "bottom")
            direction = {"bottom": "up", "top": "down", "left": "right", "right": "left"}[edge]
            m = float(bar.cfg.get("_scale_mult") or 1.0)
            lw, lh = (int(round(14 * m)), int(round(8 * m)))
            if direction in ("left", "right"):
                lw, lh = lh, lw
            gs = widgets.screen_scale()
            self.drawn = widgets.Picture(lw, lh)
            self.drawn.set_png(glyphs.chevron(lw * gs, lh * gs, direction, look.is_light()))
            self.add(self.drawn)
            self.drawn.show()      # Tray sets no_show_all on the ^: bar.show_all() never reaches this child
            self.set_class("drawn", True)
        self.set_tooltip_text("Show hidden icons")
        self._spring = 0
        self.drag_dest_set(Gtk.DestDefaults.ALL, [Gtk.TargetEntry.new(DND_TARGET, Gtk.TargetFlags.SAME_APP, 0)],
                           Gdk.DragAction.MOVE)
        self.connect("drag-motion", self._drag_motion)
        self.connect("drag-leave", self._drag_leave)
        self.connect("drag-data-received", self._drop)
        self.connect("destroy", lambda *_: self._drag_leave())

    def clicked(self, event):
        if event.button == 1:
            self.tray.toggle_flyout()
        elif event.button == 3:
            self.tray.bar.context_menu(self, event)

    def _drag_motion(self, *_a):
        if not self._spring and not self.tray.flyout.get_visible():
            self._spring = GLib.timeout_add(250, self._open)
        return False

    def _open(self):
        self._spring = 0
        self.tray.open_flyout()
        return False

    def _drag_leave(self, *_a):
        if self._spring:
            GLib.source_remove(self._spring)
            self._spring = 0

    def _drop(self, _w, context, _x, _y, data, _info, time):
        raw = data.get_data()
        self.tray.move_icon(raw.decode("utf-8", "replace") if raw else "", shown=False)
        Gtk.drag_finish(context, True, False, time)


class WrapBox(Gtk.Box):
    """The bar's tray icons on a taller (multi-row) bar: laid out column by column over the bar's rows, each
    cell one row high, so they wrap into a grid instead of one row of icons as tall as the whole bar (whose
    empty rows were a hit box of several hundred px; M-50). Still a Gtk.Box: the tray's own code (order,
    the free slot of a drag) works on it unchanged."""

    def __init__(self, rows, row_h):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.rows, self.row_h = max(1, int(rows)), max(1, int(row_h))

    def _cols(self):
        kids = [c for c in self.get_children() if c.get_visible()]
        cols = [kids[i:i + self.rows] for i in range(0, len(kids), self.rows)]
        return cols, [max(c.get_preferred_width()[1] for c in col) for col in cols]

    def do_get_preferred_width(self):
        _cols, widths = self._cols()
        return sum(widths), sum(widths)

    def do_get_preferred_height(self):
        return self.row_h, self.row_h * self.rows

    def do_size_allocate(self, alloc):
        self.set_allocation(alloc)
        cols, widths = self._cols()
        x = alloc.x
        for col, w in zip(cols, widths):
            for r, child in enumerate(col):
                rect = Gdk.Rectangle()
                rect.x, rect.y, rect.width, rect.height = x, alloc.y + r * self.row_h, w, self.row_h
                child.size_allocate(rect)
            x += w

    def rect_rows(self):
        """(tests) how many rows the icons take."""
        return min(self.rows, len([c for c in self.get_children() if c.get_visible()]))


class Tray(Gtk.Box):
    def __init__(self, bar, name, cfg):
        from widgets import vertical
        self.vertical = vertical()     # on a left / right bar the icons are stacked
        orient = Gtk.Orientation.VERTICAL if self.vertical else Gtk.Orientation.HORIZONTAL
        super().__init__(orientation=orient, spacing=0)
        self.bar, self.cfg = bar, cfg
        self.renamed = []                           # [old id, new id] of icons that came back renamed (tests)
        self.get_style_context().add_class("tray")
        self.items = {}            # service -> Item
        self._themes = {}
        self._dragging = None      # the TrayIcon being dragged
        self._gap_at = None
        self._gap_home = 0
        self._slot = None          # the widget that marks the free slot during a drag
        self.gap = Gtk.Box()       # the space that opens where a dragged icon would land
        self.gap.get_style_context().add_class("tray-gap")
        slot = cfg["icon_size"] + 2 * cfg["padding"]
        self.gap.set_size_request(*((-1, slot) if self.vertical else (slot, -1)))
        self.chevron = Chevron(self)
        self.chevron.set_no_show_all(True)
        self.pack_start(self.chevron, False, False, 0)
        rows = 1 if self.vertical else bar.rows()
        self.rows = rows
        if rows > 1:                   # a multi-row bar: the icons wrap into a grid of row-high cells,
            row_h = int(bar.cfg["height"])     # the ^ is one row high at the top (no tall empty hit box)
            self.icons = WrapBox(rows, row_h)
            self.chevron.set_valign(Gtk.Align.START)
            self.chevron.set_size_request(self.chevron.pitch, row_h)
        else:
            self.icons = Gtk.Box(orientation=orient, spacing=0)
        self.pack_start(self.icons, False, False, 0)
        self.flyout = Flyout(self.chevron, "tray-flyout")
        self.grid = Gtk.Grid()
        self.empty = Gtk.Label(label="Drag icons here to hide them")
        self.empty.get_style_context().add_class("hint")
        holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        holder.pack_start(self.grid, False, False, 0)
        holder.pack_start(self.empty, False, False, 0)
        self.flyout.add(holder)
        target = [Gtk.TargetEntry.new(DND_TARGET, Gtk.TargetFlags.SAME_APP, 0)]
        self.flyout.drag_dest_set(Gtk.DestDefaults.ALL, target, Gdk.DragAction.MOVE)
        self.flyout.connect("drag-motion", lambda *_a: self.flyout.get_style_context().add_class("drop"))
        self.flyout.connect("drag-leave", lambda *_a: self.flyout.get_style_context().remove_class("drop"))
        self.flyout.connect("drag-data-received", self._drop_flyout)
        self.drag_dest_set(Gtk.DestDefaults.ALL, target, Gdk.DragAction.MOVE)
        self.connect("drag-motion", self._drag_motion_bar)
        self.connect("drag-leave", lambda *_a: self._set_gap(None))
        self.connect("drag-data-received", self._drop_bar)
        if cfg["shown"] is None:
            self._seed_from_xfce()
        self.watcher = Watcher(self._added, self._removed)
        # the icons are pictures made here (always icon_size x scale px): made again when the
        # icon theme changes (dark / light, another theme, new icons installed)
        self.theme_serial = 0
        self._theme_handler = Gtk.IconTheme.get_default().connect("changed", self._theme_changed)
        self.connect("destroy", self._destroyed)
        self.xembed = None
        if cfg.get("xembed", True) and cfg.get("xembed_proxy", True):     # second name: older configs
            import xembed
            self.xembed = xembed.HOST
            self.connect("realize", lambda *_: self.xembed.attach(self))
        self.drives = None
        dcfg = bar.cfg["drives"]
        if dcfg.get("enabled", True):                  # Safely Remove Hardware + AutoPlay (drives.py)
            import drives
            self.drives = drives.Drives(self, dcfg)

    def state(self):
        from widgets import screen_rect
        ready = [it for it in self.items.values() if it.ready]
        return {"own_watcher": self.watcher.own, "rows": self.rows,
                "shown": [c.item.id for c in self.icons.get_children() if c is not self.gap],   # left to right
                "hidden": [c.item.id for c in self.grid.get_children()[::-1]],
                "icons": {it.id: screen_rect(it.icon) for it in ready},
                "chevron": screen_rect(self.chevron), "flyout": self.flyout.get_visible(),
                "chevron_attention": self.chevron.has_class("attention"),
                # the drawn ^ picture (glyphs "drawn"): None with the pictures set
                "chevron_drawn": None if self.chevron.drawn is None else self.chevron.drawn.get_visible(),
                "gap": self._gap_at if self._dragging is not None else None,
                # the saved choices, including icons of apps that are not running right now
                "cfg_shown": list(self.cfg["shown"] or []), "cfg_order": list(self.cfg["order"] or []),
                "renamed": list(self.renamed),
                "new_icons": self.cfg["new_icons"],
                "xembed": self.xembed.state() if self.xembed is not None else {"host": False, "why": "off"},
                "drives": self.drives.state() if self.drives is not None else None}

    def live_owners(self):
        """Metadata of currently live SNI and XEmbed tray icons (used by Taskbar Wall)."""
        owners = []
        for it in list(self.items.values()):
            if getattr(it, "dead", False):
                continue
            if hasattr(it, "dock"):
                d = it.dock
                owners.append({
                    "kind": "xembed",
                    "id": d.id,
                    "title": d.title,
                    "pid": getattr(d, "pid", None),
                    "wm_class": getattr(d, "wm_class", ()),
                    "icon_name": "",
                })
            else:
                pid = getattr(it, "pid", None)
                if pid is None and getattr(it, "bus", None) and getattr(it, "conn", None) is not None:
                    try:
                        res = it.conn.call_sync(
                            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                            "GetConnectionUnixProcessID", GLib.Variant("(s)", (it.bus,)),
                            GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, 150, None,
                        )
                        pid = it.pid = int(res.unpack()[0])
                    except Exception:
                        pid = None
                owners.append({
                    "kind": "sni",
                    "id": it.id,
                    "title": it.text("Title") if hasattr(it, "text") else "",
                    "pid": pid,
                    "wm_class": (),
                    "icon_name": it.text("IconName") if hasattr(it, "text") else "",
                })
        return owners

    def apply(self, data):
        """Set the tray layout from outside (the "Notification Area Icons" window does this):
        any of  shown: [ids kept on the bar]  order: [all known ids, left to right]
        new_icons: "overflow" | "bar".  Applied at once, without rebuilding the bar, and saved."""
        def names(value):                         # icon names: short texts, not too many
            return list(dict.fromkeys(x for x in value if isinstance(x, str) and 0 < len(x) <= 200))[:MAX_ORDER]
        if not isinstance(data, dict) or self.bar.cfg.error:
            return
        if isinstance(data.get("order"), list):
            self.cfg["order"] = names(data["order"])
        if isinstance(data.get("shown"), list):
            self.cfg["shown"] = names(data["shown"])
            for x in self.cfg["shown"]:
                if x not in self.cfg["order"]:
                    self.cfg["order"].append(x)
        if data.get("new_icons") in ("overflow", "bar"):
            self.cfg["new_icons"] = data["new_icons"]
            self.bar.cfg.user.setdefault("tray", {})["new_icons"] = data["new_icons"]
        self._save()
        for it in self.items.values():          # an icon dropped from the lists counts as new again
            if it.ready and it.id not in self.cfg["order"]:
                self.item_ready(it)
        self.arrange()

    def content_px(self, want):
        """Longer side of an icon's visible artwork in screen px: tray.icon_content is given in px
        of a 32 px slot (32 = fill the slot), scaled to `want`."""
        try:
            c = int(self.cfg.get("icon_content", 32))
        except (TypeError, ValueError):
            c = 32
        return max(1, min(want, int(round(want * max(1, min(c, 32)) / 32.0))))

    def _theme_changed(self, *_a):
        self.theme_serial += 1
        for it in list(self.items.values()):
            if it.ready:
                it.icon.refresh()

    def _destroyed(self, *_a):
        if self.drives is not None:
            self.drives.stop()
        if self._theme_handler:
            Gtk.IconTheme.get_default().disconnect(self._theme_handler)
            self._theme_handler = 0
        self.watcher.stop()
        for it in list(self.items.values()):
            it.destroy()
        self.items.clear()
        self.flyout.destroy()
        if self.xembed is not None:
            self.xembed.detach(self)

    def _seed_from_xfce(self):
        """First run: keep on the bar what the Xfce panel's tray showed there."""
        shown, order = [], []
        try:
            gi.require_version("Xfconf", "0")
            from gi.repository import Xfconf
            Xfconf.init()
            ch = Xfconf.Channel.get("xfce4-panel")
            for prop in ch.get_properties("/plugins") or {}:
                if prop.endswith("/known-items"):
                    base = prop.rsplit("/", 1)[0]
                    order = list(ch.get_string_list(prop) or [])
                    hidden = set(ch.get_string_list(base + "/hidden-items") or [])
                    shown = [i for i in order if i not in hidden]
                    break
        except Exception:
            pass
        self.cfg["shown"], self.cfg["order"] = shown, order
        if not self.bar.cfg.error:
            self.bar.cfg.user.setdefault("tray", {}).update(shown=shown, order=order)
            self.bar.cfg.save()

    def add_icon_path(self, path):
        """Let GTK also look in an app's own icon folder (IconThemePath). Only real, lasting
        folders: every added folder makes GTK re-read its icon theme, and Chromium/Electron apps
        name a new temporary folder on each icon change (their file is loaded directly instead)."""
        if not path or path in _THEME_PATHS or len(_THEME_PATHS) >= 24 or not os.path.isabs(path):
            return
        tmp = (os.environ.get("XDG_RUNTIME_DIR") or "/run/user", "/tmp/", "/var/tmp/", "/dev/shm/")
        if path.startswith(tmp) or path.startswith(("/mnt/", "/media/", "/net/", "/run/media/", "/proc/", "/sys/")):
            return
        _THEME_PATHS.add(path)
        if os.path.isdir(path):
            Gtk.IconTheme.get_default().append_search_path(path)

    # ---- items come and go
    def _added(self, service):
        if service not in self.items:
            self.items[service] = Item(self, service)

    def _removed(self, service):
        it = self.items.pop(service, None)
        if it is not None:
            if it.icon is self._dragging:             # its program quit while the icon was being
                # dragged: no drag-end will come. End GTK's drag too: it holds the pointer until the
                # button is let go and would then take the grab away from an overflow list that the
                # drag had sprung open, leaving it open with neither Esc nor a click closing it.
                ctx = getattr(self, "_drag_context", None)
                if ctx is not None:
                    try:
                        Gtk.drag_cancel(ctx)
                    except Exception as e:           # the log is the taskbar's standard output
                        print("drag of a vanished tray icon could not be cancelled: %r" % (e,), flush=True)
                if self._dragging is not None:
                    self.drag_ended()
            parent = it.icon.get_parent()
            if parent is not None:
                parent.remove(it.icon)
            it.destroy()
            self.arrange()
            collect_soon(3000)

    def item_ready(self, item):
        iid = item.id
        if self.items.get(item.service) is not item:  # a late answer for an icon that is gone
            return
        # a renamed program's icon (old id -> nfua-*): its new id takes the old
        # one's place on the bar and in the order (saved once), so it stays where the user had it
        import apps
        olds = [o for o in apps.other_names(iid) if o in self.cfg["order"] or o in self.cfg["shown"]]
        if olds and not iid.startswith(":"):
            for lst in (self.cfg["shown"], self.cfg["order"]):
                for o in olds:
                    if o in lst:
                        if iid in lst:
                            lst.remove(iid)
                        lst[lst.index(o)] = iid
            self.renamed.append([olds[0], iid])
            self._save()
        # a nameless icon is known by its connection number, new on every start: not remembered
        if iid not in self.cfg["order"] and not iid.startswith(":") and len(iid) <= 200:
            self.cfg["order"].append(iid)
            if self.cfg["new_icons"] == "bar" and iid not in self.cfg["shown"]:
                self.cfg["shown"].append(iid)
            if len(self.cfg["order"]) > MAX_ORDER:    # forget the oldest names that are neither kept
                live = {it.id for it in self.items.values()}        # on the bar nor running now
                keep = set(self.cfg["shown"]) | live
                extra = len(self.cfg["order"]) - MAX_ORDER
                for name in [n for n in self.cfg["order"] if n not in keep][:extra]:
                    self.cfg["order"].remove(name)
            self._save()
        self.arrange()

    def _save(self):
        if self.bar.cfg.error:
            return
        self.bar.cfg.user.setdefault("tray", {}).update(shown=list(self.cfg["shown"]),
                                                        order=list(self.cfg["order"]))
        self.bar.cfg.save()

    def _is_shown(self, item):
        if self.cfg.get("show_all"):                 # Always show all icons in the notification area
            return True
        if item.id not in self.cfg["shown"]:
            import apps                             # a renamed program back under its other name
            if not apps.other_names(item.id) & set(self.cfg["shown"]):
                return False
        return not (self.cfg["hide_passive"] and item.text("Status") == "Passive")

    def arrange(self):
        """Put every ready icon where it belongs: on the bar or in the flyout grid."""
        order = self.cfg["order"]
        ready = sorted((it for it in self.items.values() if it.ready),
                       key=lambda it: order.index(it.id) if it.id in order else len(order))
        bar_icons = [it.icon for it in ready if self._is_shown(it)]
        hidden = [it.icon for it in ready if not self._is_shown(it)]
        if [c for c in self.icons.get_children() if c is not self.gap] != bar_icons:
            for c in self.icons.get_children():
                self.icons.remove(c)
            for icon in bar_icons:
                if icon.get_parent() is not None:
                    icon.get_parent().remove(icon)
                self.icons.pack_start(icon, False, False, 0)
                icon.show_all()
        cols = max(1, int(self.cfg["flyout_columns"]))
        grid_kids = self.grid.get_children()
        if hasattr(self.grid, "child_get_property"):
            grid_ok = (len(grid_kids) == len(hidden)
                       and all(icon.get_parent() is self.grid
                               and self.grid.child_get_property(icon, "left-attach") == i % cols
                               and self.grid.child_get_property(icon, "top-attach") == i // cols
                               for i, icon in enumerate(hidden)))
        else:
            grid_ok = (grid_kids[::-1] == hidden
                       and getattr(self, "_placed_cols", cols) == cols)
        if not grid_ok:
            for c in grid_kids:
                self.grid.remove(c)
            for i, icon in enumerate(hidden):
                if icon.get_parent() is not None:
                    icon.get_parent().remove(icon)
                self.grid.attach(icon, i % cols, i // cols, 1, 1)
                icon.show_all()
            self._placed_cols = cols
        self.empty.set_visible(not hidden)
        self.empty.set_no_show_all(bool(hidden))
        self.chevron.set_visible(bool(hidden) or self._dragging is not None)
        self.update_chevron()
        for it in ready:
            if it.icon.get_parent() is self.icons or self.flyout.get_visible():
                if hasattr(it, "flush_deferred"):
                    it.flush_deferred()
                if hasattr(it.icon, "refresh"):
                    it.icon.refresh()
        if self.flyout.get_visible():
            if not hidden and self._dragging is None:
                self.flyout.close()
            else:
                self.flyout.resize(1, 1)
                GLib.idle_add(self._replace_flyout)

    def update_chevron(self):
        """A hidden icon that asks for attention shows on the ^ button."""
        alert = any(it.ready and it.text("Status") == "NeedsAttention" and it.icon.get_parent() is self.grid
                    for it in self.items.values())
        self.chevron.set_class("attention", alert)

    # ---- flyout
    def _replace_flyout(self):
        if self.flyout.get_visible():
            self.flyout.open_above(self.chevron, grab=self._dragging is None)
        return False

    def open_flyout(self):
        self.flyout.open_above(self.chevron, grab=self._dragging is None)
        for it in list(self.items.values()):
            if it.ready and it.icon.get_parent() is self.grid:
                if hasattr(it, "flush_deferred"):
                    it.flush_deferred()
                if hasattr(it.icon, "refresh"):
                    it.icon.refresh()

    def toggle_flyout(self):
        if self.flyout.get_visible():
            self.flyout.close()
        else:
            self.open_flyout()

    # ---- drag and drop of icons: a gap opens on the bar where the icon would land
    def drag_started(self, icon):
        """While an icon is dragged the bar keeps one free slot, so nothing jumps around under the
        pointer. For an icon from the bar the slot is the icon's own (emptied) place; for one from
        the overflow an extra slot is added at the end. The slot follows the pointer along the bar."""
        self._dragging = icon
        self.chevron.set_visible(True)
        if icon.get_parent() is self.icons:
            self._slot = icon                      # stays in the box (hiding it would cancel the drag)
            icon.set_class("dragging", True)
        else:
            self._slot = self.gap
            self.icons.pack_start(self.gap, False, False, 0)
            self.gap.show()
        self._gap_home = self.icons.get_children().index(self._slot)
        self._gap_at = self._gap_home

    def drag_ended(self):
        icon, self._dragging = self._dragging, None
        self._drag_context = None
        if self.gap.get_parent() is not None:
            self.icons.remove(self.gap)
        self._slot = None
        self._gap_at = None
        if icon is not None:
            icon.set_class("dragging", False)
        self.flyout.get_style_context().remove_class("drop")
        self.arrange()
        if self.flyout.get_visible():
            self.flyout.grab()

    def _bar_icons(self):
        """Icons on the bar, left to right, without the free slot / the dragged icon."""
        return [c for c in self.icons.get_children() if c is not self.gap and c is not self._dragging]

    def _index_at(self, x):
        """Which position on the bar an icon dropped at x (relative to the tray; on a side bar: y)
        would take."""
        pos = (lambda a: (a.y, a.height)) if self.vertical else (lambda a: (a.x, a.width))
        ox = pos(self.icons.get_allocation())[0] - pos(self.get_allocation())[0]
        idx = 0
        for i, c in enumerate(self._bar_icons()):
            start, size = pos(c.get_allocation())
            if x - ox > start - pos(self.icons.get_allocation())[0] + size / 2:
                idx = i + 1
        return idx

    def _set_gap(self, index):
        """Move the free slot to `index` among the bar's icons (None = back to where it started)."""
        if self._dragging is None or self._slot is None:
            return
        if index is None:
            index = self._gap_home
        index = max(0, min(index, len(self._bar_icons())))
        if index != self._gap_at:
            self._gap_at = index
            self.icons.reorder_child(self._slot, index)

    def _drag_motion_bar(self, _w, _context, x, y, _time):
        self._set_gap(self._index_at(y if self.vertical else x))
        return False

    def move_icon(self, iid, shown, index=None):
        """Put icon `iid` on the bar (at position `index` among the bar's icons) or in the overflow."""
        if not iid:
            return
        order, vis = self.cfg["order"], self.cfg["shown"]
        bar_ids = [c.item.id for c in self._bar_icons() if c.item.id != iid]
        if iid in order:
            order.remove(iid)
        if shown and index is not None and index < len(bar_ids) and bar_ids[index] in order:
            order.insert(order.index(bar_ids[index]), iid)           # just before the icon now at that spot
        elif shown and bar_ids and bar_ids[-1] in order:
            order.insert(order.index(bar_ids[-1]) + 1, iid)          # after the last icon on the bar
        else:
            order.append(iid)
        if shown and iid not in vis:
            vis.append(iid)
        elif not shown and iid in vis:
            vis.remove(iid)
        self._save()
        self.arrange()

    def _dropped_id(self, data):
        raw = data.get_data()
        return raw.decode("utf-8", "replace") if raw else ""

    def _drop_flyout(self, _w, context, _x, _y, data, _info, time):
        self.move_icon(self._dropped_id(data), shown=False)
        Gtk.drag_finish(context, True, False, time)

    def _drop_bar(self, _w, context, x, y, data, _info, time):
        # GTK sends "leave" just before a drop, which has put the slot back: go by the drop position
        self.move_icon(self._dropped_id(data), shown=True, index=self._index_at(y if self.vertical else x))
        Gtk.drag_finish(context, True, False, time)
