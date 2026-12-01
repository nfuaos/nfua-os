"""Shared building blocks: Cell (a hover/press aware box every taskbar part is made of),
Flyout (a pop-up window that closes on an outside click), icon loading and menu helpers."""
import os

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango   # noqa: E402



# ---------------------------------------------------------------- icons
# Pictures are handed to GTK as Gio.Icon + a size in logical px; GTK then renders them at the
# screen's scale itself (a 32 px icon = the theme's native 64 px file at 200 %, drawn 1:1).
# No Python-side cairo is needed (python3-gi-cairo is not installed here).
def fit_pixbuf(pixbuf, size, scale):
    """Scale a pixbuf so its longer side is size*scale screen px (sharp downscale)."""
    want = size * scale
    w, h = pixbuf.get_width(), pixbuf.get_height()
    if max(w, h) == want:
        return pixbuf
    k = want / max(w, h, 1)
    return pixbuf.scale_simple(max(1, round(w * k)), max(1, round(h * k)),
                               GdkPixbuf.InterpType.HYPER if k < 1 else GdkPixbuf.InterpType.BILINEAR)


def to_gicon(icon, size, scale):
    """icon = icon name, file path, Gio.Icon or GdkPixbuf -> Gio.Icon that exists, or None."""
    theme = Gtk.IconTheme.get_default()
    if icon is None or icon == "":
        return None
    if isinstance(icon, GdkPixbuf.Pixbuf):
        return fit_pixbuf(icon, size, scale)
    if isinstance(icon, str):
        if os.path.isabs(icon):
            return Gio.FileIcon.new(Gio.File.new_for_path(icon)) if os.path.exists(icon) else None
        return Gio.ThemedIcon.new(icon) if theme.has_icon(icon) else None
    if isinstance(icon, Gio.ThemedIcon):
        return icon if any(theme.has_icon(n) for n in icon.get_names()) else None
    if isinstance(icon, Gio.FileIcon):
        f = icon.get_file()
        return icon if f is not None and f.query_exists(None) else None
    return icon


_FILL = {}                         # (icon text, px) -> (width, height) share of the canvas its content covers


def fill_ratio(icon, size, scale):
    """How much of its square the icon's visible content covers at that size: (wide, high), 0..1.
    An icon drawn edge to edge (Chrome's circle) reads bigger than one with the usual margin.
    Measured once per icon and size (alpha > 40)."""
    g = to_gicon(icon, size, scale)
    if g is None or isinstance(g, GdkPixbuf.Pixbuf):
        return None
    key = (g.to_string() if hasattr(g, "to_string") else str(g), size * scale)
    if key in _FILL:
        return _FILL[key]
    ratio = None
    try:
        info = Gtk.IconTheme.get_default().lookup_by_gicon_for_scale(g, size, scale, Gtk.IconLookupFlags.FORCE_SIZE)
        pb = info.load_icon() if info is not None else None
        if pb is not None and pb.get_has_alpha() and pb.get_n_channels() == 4:
            w, h, rs, px = pb.get_width(), pb.get_height(), pb.get_rowstride(), pb.get_pixels()
            cols = [x for x in range(w) if any(px[y * rs + x * 4 + 3] > 40 for y in range(0, h, 2))]
            rows = [y for y in range(h) if any(px[y * rs + x * 4 + 3] > 40 for x in range(0, w, 2))]
            if cols and rows:
                ratio = ((cols[-1] - cols[0] + 1) / float(w), (rows[-1] - rows[0] + 1) / float(h))
    except Exception:
        ratio = None
    if len(_FILL) > 500:
        _FILL.clear()
    _FILL[key] = ratio
    return ratio


_FILLED = {}                       # (icon text, size, scale) -> the icon with its margin cut away


def _fill_sources(g, want, scale):
    """The icon's real files from small to large, as pictures at their own size (never scaled up
    before the margin is cut: a 48 px file with 40 px of content blown up to 48 is soft). A
    scalable icon is drawn once at twice the size. The last one is marked: it is used whatever it holds."""
    theme = Gtk.IconTheme.get_default()
    names = list(g.get_names()) if isinstance(g, Gio.ThemedIcon) else []
    sizes = []
    for n in names:
        if theme.has_icon(n):
            sizes = sorted(set(theme.get_icon_sizes(n)))
            break
    found = []
    if sizes and -1 not in sizes and 0 not in sizes:
        for px in sizes:
            info = theme.lookup_by_gicon_for_scale(g, px, 1, 0)
            if info is not None and info.get_base_size() == px:
                found.append(info)
    if not found:
        info = theme.lookup_by_gicon_for_scale(g, want, 2, Gtk.IconLookupFlags.FORCE_SIZE)
        found = [info] if info is not None else []
    for i, info in enumerate(found):
        try:
            pb = info.load_icon()
        except GLib.Error:
            continue
        yield pb, i == len(found) - 1


def filled_pixbuf(icon, size, scale):
    """The icon with its transparent margin cut away (alpha > 16), its content fitted into the
    size x size square keeping its proportions (tasks.icon_fill: a Linux icon with padding baked in
    where padded icons need margin trimming). The content comes from the smallest real file that holds at
    least the wanted pixels and is only ever scaled down, so it stays sharp. None if it cannot be
    done (then the icon is drawn as it is)."""
    g = to_gicon(icon, size, scale)
    if g is None or isinstance(g, GdkPixbuf.Pixbuf):
        return None
    key = (g.to_string() if hasattr(g, "to_string") else str(g), size, scale)
    if key in _FILLED:
        return _FILLED[key]
    out = None
    want = size * scale
    try:
        for pb, last in _fill_sources(g, want, scale):
            if pb is None or not pb.get_has_alpha() or pb.get_n_channels() != 4:
                continue
            w, h, rs, px = pb.get_width(), pb.get_height(), pb.get_rowstride(), pb.get_pixels()
            cols = [x for x in range(w) if any(px[y * rs + x * 4 + 3] > 16 for y in range(h))]
            rows = [y for y in range(h) if any(px[y * rs + x * 4 + 3] > 16 for x in range(w))]
            if not cols or not rows:
                continue
            cw, ch = cols[-1] - cols[0] + 1, rows[-1] - rows[0] + 1
            part = pb.new_subpixbuf(cols[0], rows[0], cw, ch)
            if max(cw, ch) < want and not last:
                continue                            # its content would be blown up: the next larger file
            k = want / float(max(cw, ch))
            tw, th = max(1, int(round(cw * k))), max(1, int(round(ch * k)))
            small = part.scale_simple(tw, th, GdkPixbuf.InterpType.HYPER)
            out = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, want, want)
            out.fill(0x00000000)
            small.copy_area(0, 0, tw, th, out, (want - tw) // 2, (want - th) // 2)
            break
    except Exception:
        out = None
    if len(_FILLED) > 200:
        _FILLED.clear()
    _FILLED[key] = out
    return out


def picture_sizes(icon, size, scale, theme=None):
    """(the device px sizes the icon really exists in as a fixed-size picture, vector) for an icon
    name, a file path, a Gio.ThemedIcon or a Gio.FileIcon: vector = GTK would draw an SVG at this
    size (it is sharp at any size). A theme size counts only when GTK's own lookup at it returns a
    file of exactly that size (an inherited theme may list a size the first theme does not have)."""
    theme = theme or Gtk.IconTheme.get_default()
    g = to_gicon(icon, size, scale) if not isinstance(icon, Gio.Icon) else icon
    if g is None or isinstance(g, GdkPixbuf.Pixbuf):
        return [], False
    if isinstance(g, Gio.FileIcon):
        path = g.get_file().get_path() if g.get_file() is not None else None
        if not path:
            return [], False
        if path.lower().endswith((".svg", ".svgz")):
            return [], True
        info = GdkPixbuf.Pixbuf.get_file_info(path)
        if info is None or info[0] is None:
            return [], False
        return ([max(info[1], info[2])] if info[1] and info[2] and abs(info[1] - info[2]) <= 1 else []), False
    if not isinstance(g, Gio.ThemedIcon):
        return [], False
    try:
        info = theme.lookup_by_gicon_for_scale(g, size, scale, 0)
        if info is not None and (info.get_filename() or "").lower().endswith((".svg", ".svgz")):
            if info.get_base_size() * max(1, info.get_base_scale()) != size * scale:
                return [], True                         # GTK draws the SVG at this very size
        sizes = set()
        for n in g.get_names():
            if theme.has_icon(n):
                sizes = {s for s in (theme.get_icon_sizes(n) or []) if s > 0}
                break
        out = []
        for s in sorted(sizes):
            if s % scale:
                continue
            got = theme.lookup_by_gicon_for_scale(g, s // scale, scale, 0)
            if got is not None and got.get_base_size() * max(1, got.get_base_scale()) == s:
                out.append(s)
        return out, False
    except Exception:
        return [], False


def native_size(icon, size, scale, mult, limit=None, theme=None):
    """The logical size to draw ICON at: SIZE itself at a whole shell scale (MULT 1.0, nothing moves)
    or for a vector picture; at a fractional scale the nearest size a picture of it really has
    (iconsnap.nearest: 30 -> 32, 36 -> 40 / 32, 42 -> 40 / 48), so GTK draws that file 1:1 instead
    of blowing the nearest one up or down. LIMIT: the largest size the slot takes (logical px)."""
    import iconsnap
    if not mult or float(mult) == 1.0:
        return size
    sizes, vector = picture_sizes(icon, size, scale, theme)
    if vector or not sizes:
        return size
    s = iconsnap.nearest(size * scale, sizes, None if limit is None else limit * scale)
    return size if s is None else s // scale


def set_icon(image, icon, size, fallback=None):
    """Show `icon` in a Gtk.Image at `size` logical px. Returns False if nothing could be shown."""
    scale = image.get_scale_factor()
    g = to_gicon(icon, size, scale) or to_gicon(fallback, size, scale)
    if g is None:
        image.clear()
        return False
    image.set_from_gicon(g, Gtk.IconSize.INVALID)
    image.set_pixel_size(size)
    return True


class Picture(Gtk.Box):
    """A picture of any shape (Gtk.Image with an icon is always square), drawn 1:1 on HiDPI.
    The PNG, rendered at screen px, becomes this box's CSS background with its size given in
    logical px. GTK 3 only loads CSS pictures from files, so the PNG is kept as a small file in
    $XDG_RUNTIME_DIR/nfua/taskbar (memory-backed, one file per Picture, replaced on every change)."""
    _count = 0

    def __init__(self, width, height):
        super().__init__()
        self.set_size_request(width, height)
        self.set_valign(Gtk.Align.CENTER)
        self.set_halign(Gtk.Align.CENTER)
        self._size = (width, height)
        self._css = Gtk.CssProvider()
        self.get_style_context().add_provider(self._css, Gtk.STYLE_PROVIDER_PRIORITY_USER + 20)
        Picture._count += 1
        self._id, self._serial, self._file = Picture._count, 0, None
        self.connect("destroy", lambda *_: self._drop_file())

    def _drop_file(self):
        if self._file:
            try:
                os.remove(self._file)
            except OSError:
                pass
            self._file = None

    def set_png(self, data, size=None):
        """size = (w, h) in logical px if the picture is not the box's own size (it is centred)."""
        folder = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or GLib.get_user_cache_dir(), "nfua", "taskbar")
        os.makedirs(folder, mode=0o700, exist_ok=True)
        self._serial += 1                                # a new name each time: GTK caches by file name
        path = os.path.join(folder, "pic-%d-%d-%d.png" % (os.getpid(), self._id, self._serial))
        with open(path, "wb") as f:
            f.write(data)
        w, h = size or self._size
        css = ('* { background-image: url("%s"); background-size: %gpx %gpx; background-repeat: no-repeat; '
               'background-position: center; }' % (GLib.filename_to_uri(path, None), w, h))
        old = self._file
        self._file = path
        try:
            self._css.load_from_data(css.encode("utf-8"))
        except GLib.Error as e:
            print("nfua-taskbar: picture: %s" % e.message, flush=True)
        if old:
            try:
                os.remove(old)
            except OSError:
                pass


_collect = [0]


def collect_soon(ms=1500):
    """Free widgets that were thrown away. A closed preview or tray icon is a small Python object
    holding a big picture; Python's own garbage runs are triggered by object counts, so without
    this such pictures pile up for a long time (22 MB per 18 opened windows was measured)."""
    def run():
        import gc
        _collect[0] = 0
        gc.collect()
        return False
    if not _collect[0]:
        _collect[0] = GLib.timeout_add(ms, run)


# ---------------------------------------------------------------- Cell
class Cell(Gtk.EventBox):
    """A box that knows hover and press. CSS sees :hover and :active like on a button.
    Override clicked(event) / scrolled(direction, event), or pass callbacks."""

    def __init__(self, *classes, on_click=None, on_scroll=None):
        super().__init__()
        ctx = self.get_style_context()
        ctx.add_class("cell")
        for c in classes:
            ctx.add_class(c)
        self._on_click, self._on_scroll = on_click, on_scroll
        self._pressed = 0
        self.add_events(Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK
                        | Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                        | Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.POINTER_MOTION_MASK)
        self.connect("enter-notify-event", self._enter)
        self.connect("leave-notify-event", self._leave)
        self.connect("button-press-event", self._press)
        self.connect("button-release-event", self._release)
        self.connect("scroll-event", self._scroll)

    # state helpers
    def set_class(self, name, on):
        ctx = self.get_style_context()
        if on:
            ctx.add_class(name)
        else:
            ctx.remove_class(name)

    def has_class(self, name):
        return self.get_style_context().has_class(name)

    def _enter(self, _w, ev):
        if ev.detail != Gdk.NotifyType.INFERIOR:
            self.set_state_flags(Gtk.StateFlags.PRELIGHT, False)
            self.hover(True, ev)
        return False

    def _leave(self, _w, ev):
        if ev.detail != Gdk.NotifyType.INFERIOR:
            self.unset_state_flags(Gtk.StateFlags.PRELIGHT)
            self.hover(False, ev)
        return False

    def _press(self, _w, ev):
        if ev.type != Gdk.EventType.BUTTON_PRESS:      # ignore the synthetic double-click events
            return True
        Flyout.dismiss(owner=self)
        self._pressed = ev.button
        self.set_state_flags(Gtk.StateFlags.ACTIVE, False)
        self.pressed(ev)
        return True

    def _release(self, _w, ev):
        self.unset_state_flags(Gtk.StateFlags.ACTIVE)
        was, self._pressed = self._pressed, 0
        a = self.get_allocation()
        inside = 0 <= ev.x < a.width and 0 <= ev.y < a.height
        if self.released(ev, inside and was == ev.button):
            return True
        if inside and was == ev.button:
            self.clicked(ev)
        return True

    def _scroll(self, _w, ev):
        d = ev.direction
        if d == Gdk.ScrollDirection.SMOOTH:
            ok, _dx, dy = ev.get_scroll_deltas()
            if not ok or dy == 0:
                return True
            d = Gdk.ScrollDirection.UP if dy < 0 else Gdk.ScrollDirection.DOWN
        self.scrolled(d, ev)
        return True

    # hooks
    def hover(self, inside, event):
        pass

    def pressed(self, event):
        pass

    def released(self, event, is_click):
        """Return True to swallow the release (no clicked())."""
        return False

    def clicked(self, event):
        if self._on_click:
            self._on_click(self, event)

    def scrolled(self, direction, event):
        if self._on_scroll:
            self._on_scroll(self, direction, event)


def root_rect(widget):
    """(x, y, w, h) of a widget on the screen in logical px."""
    win = widget.get_window()
    _ok, ox, oy = win.get_origin()
    a = widget.get_allocation()
    if widget.get_has_window():
        return ox, oy, a.width, a.height
    return ox + a.x, oy + a.y, a.width, a.height


def screen_rect(widget):
    """[x, y, w, h] in screen px (for --status and tests), or None while not on screen."""
    if not widget.get_mapped() or widget.get_window() is None:
        return None
    if isinstance(widget, Gtk.Window):
        x, y = widget.get_position()
        w, h = widget.get_size()
    else:
        x, y, w, h = root_rect(widget)
    s = widget.get_scale_factor()
    return [x * s, y * s, w * s, h * s]


def monitor_geometry(display, mon=None):
    """(x, y, w, h) logical px of `mon`, else the primary monitor, else the first one; while a
    hot-plug leaves no monitor at all (GDK lists none between removing the old one and adding its
    fallback), the whole screen, so nothing that asks then fails."""
    if display is not None:
        mon = mon or display.get_primary_monitor() or (display.get_monitor(0) if display.get_n_monitors() else None)
    if mon is not None:
        g = mon.get_geometry()
        return g.x, g.y, g.width, g.height
    screen = display.get_default_screen() if display is not None else None
    if screen is not None:
        return 0, 0, max(1, screen.get_width()), max(1, screen.get_height())
    return 0, 0, 1, 1


def monitor_rect(widget):
    display = widget.get_display()
    win = widget.get_window()
    mon = display.get_monitor_at_window(win) if win else None
    return monitor_geometry(display, mon)


# ---------------------------------------------------------------- Flyout
# The edge the bar is on ("bottom", "top", "left", "right"), set by the bar when it places itself.
# Every pop-up of the bar opens away from that edge (beside_bar, menu_gravity).
BAR = {"edge": "bottom"}


def vertical():
    return BAR["edge"] in ("left", "right")


def beside_bar(anchor, w, h, align="center"):
    """Where a pop-up of w x h screen px goes for a part of the bar: next to the bar on its inner
    side (above a bottom bar, below a top one, right of a left one, left of a right one), lined up
    with the part (align "center", or "right" = its far end: right edge / bottom edge), inside the
    monitor."""
    ax, ay, aw, ah = root_rect(anchor)
    mx, my, mw, mh = monitor_rect(anchor)
    win = anchor.get_toplevel().get_window()
    _ok, bx, by = win.get_origin()
    bw, bh = win.get_width(), win.get_height()
    edge = BAR["edge"]
    if edge in ("left", "right"):
        y = ay + ah - h if align == "right" else ay + (ah - h) // 2
        y = max(my, min(y, my + mh - h))
        x = bx + bw if edge == "left" else bx - w
        return x, y
    x = ax + aw - w if align == "right" else ax + (aw - w) // 2
    x = max(mx, min(x, mx + mw - w))
    return x, (by + bh if edge == "top" else by - h)


def menu_gravity(corner=False):
    """(anchor gravity, menu gravity) for a menu opened on a part of the bar: away from the edge,
    centred on the part (corner=True: lined up with the part's start, as the Win+X menu)."""
    edge = BAR["edge"]
    G = Gdk.Gravity
    if corner:
        return {"bottom": (G.NORTH_WEST, G.SOUTH_WEST), "top": (G.SOUTH_WEST, G.NORTH_WEST),
                "left": (G.NORTH_EAST, G.NORTH_WEST), "right": (G.NORTH_WEST, G.NORTH_EAST)}[edge]
    return {"bottom": (G.NORTH, G.SOUTH), "top": (G.SOUTH, G.NORTH),
            "left": (G.EAST, G.WEST), "right": (G.WEST, G.EAST)}[edge]


def tile_part(part, name=""):
    """The modern look: the part's content moves into a rounded tile (class "tile", BAR["tile"] px
    across the bar: 5/6 of its height) that shows hover / press, centred in the part. Start keeps
    its own logo (the NFUA 3 x 3, drawn by startlogo.py as in the classic look)."""
    size = int(BAR.get("tile") or 40)
    child = part.get_child() if isinstance(part, Gtk.Bin) else None
    if child is not None:
        part.remove(child)
    t = Gtk.Box()
    t.get_style_context().add_class("tile")
    t.set_halign(Gtk.Align.CENTER)
    t.set_valign(Gtk.Align.CENTER)
    if vertical():
        t.set_size_request(size, -1)
        t.set_margin_top(2)
        t.set_margin_bottom(2)
    else:
        t.set_size_request(-1, size)
        t.set_margin_start(2)
        t.set_margin_end(2)
    if child is not None:
        child.set_halign(Gtk.Align.CENTER)
        child.set_valign(Gtk.Align.CENTER)
        t.pack_start(child, True, True, 0)
    if name == "start":
        t.set_size_request(size, size)
    part.add(t)
    return t


class Flyout(Gtk.Window):
    """Pop-up above the bar (volume slider, tray overflow). One at a time; a click anywhere
    else or Esc closes it."""
    current = None

    def __init__(self, owner, *classes):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.owner = owner
        self.set_type_hint(Gdk.WindowTypeHint.POPUP_MENU)
        self.set_resizable(False)
        ctx = self.get_style_context()
        ctx.add_class("flyout")
        for c in classes:
            ctx.add_class(c)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.KEY_PRESS_MASK)
        self.connect("button-press-event", self._press)
        self.connect("key-press-event", self._key)
        self.on_closed = None
        self._grabbed = False
        self._foot = None              # (x, bottom edge) while open
        self._tooltip_owner = None

    @classmethod
    def dismiss(cls, owner=None):
        """Close the open flyout unless it belongs to `owner` (which toggles it itself)."""
        f = cls.current
        if f is not None and (owner is None or f.owner is not owner) and not f.contains(owner):
            f.close()

    def contains(self, widget):
        return widget is not None and widget.get_toplevel() is self

    def open_above(self, anchor, align="center", grab=True):
        """Open next to the bar, away from its edge (above a bottom bar: the name stayed).
        grab=False while something is being dragged: taking the pointer would cancel the drag."""
        Flyout.dismiss()
        if anchor is not None and anchor.get_has_tooltip():
            self._tooltip_owner = anchor
            anchor.set_has_tooltip(False)
        self.show_all()
        _min, nat = self.get_preferred_size()
        x, y = beside_bar(anchor, nat.width, nat.height, align)
        self.move(x, y)
        self._foot = (anchor, align)
        Flyout.current = self
        if grab:
            self.grab()

    def refit(self):
        """After the content changed: take the new size, keep the side that touches the bar on it."""
        if not self.get_visible() or self._foot is None:
            return
        _min, nat = self.get_preferred_size()
        self.resize(nat.width, nat.height)
        anchor, align = self._foot
        if anchor.get_window() is not None:
            self.move(*beside_bar(anchor, nat.width, nat.height, align))

    def grab(self):
        seat = self.get_display().get_default_seat()
        st = seat.grab(self.get_window(), Gdk.SeatCapabilities.ALL, True, None, None, None)
        self._grabbed = st == Gdk.GrabStatus.SUCCESS
        if not self._grabbed and not getattr(self, "_regrab_left", 0):
            # Something else holds a grab right now (a drag whose mouse button is still down, a
            # menu): without ours neither Esc nor a click elsewhere would close the flyout. Keep
            # trying while it is open, for half a minute at most; nothing runs once it has it.
            self._regrab_left = 200
            GLib.timeout_add(150, self._regrab)

    def _regrab(self):
        if Flyout.current is not self or self._grabbed or not self.get_visible():
            self._regrab_left = 0
            return False
        seat = self.get_display().get_default_seat()
        st = seat.grab(self.get_window(), Gdk.SeatCapabilities.ALL, True, None, None, None)
        self._grabbed = st == Gdk.GrabStatus.SUCCESS
        self._regrab_left -= 1
        if self._grabbed or self._regrab_left <= 0:
            self._regrab_left = 0
            return False
        return True

    def menu_closed(self):
        """A menu opened from inside this flyout (a tile's right click, the drives list) took the
        pointer and keyboard for itself and let both go when it closed: take them back, or Esc and
        a click elsewhere would no longer close the flyout."""
        if Flyout.current is not self or not self.get_visible() or self.get_window() is None:
            return False
        self._grabbed = False
        self.grab()
        return False

    def ungrab(self):
        if self._grabbed:
            self.get_display().get_default_seat().ungrab()
            self._grabbed = False

    def close(self):
        if Flyout.current is self:
            Flyout.current = None
        self.ungrab()
        self.hide()
        if self._tooltip_owner is not None:
            owner, self._tooltip_owner = self._tooltip_owner, None
            if not owner.in_destruction():
                owner.set_has_tooltip(True)
        if self.on_closed:
            self.on_closed()

    def _press(self, _w, ev):
        if ev.window is None or ev.window.get_toplevel() != self.get_window():
            self.close()
            return True
        w, h = self.get_size()
        if not (0 <= ev.x_root - self.get_position()[0] < w and 0 <= ev.y_root - self.get_position()[1] < h):
            self.close()
            return True
        return False

    def _key(self, _w, ev):
        if ev.keyval == Gdk.KEY_Escape:
            self.close()
            return True
        # the keyboard is ours while open: brightness / volume / media keys go on to their normal
        # handlers (hwkeys.py), they are never swallowed here
        import hwkeys
        if hwkeys.is_hardware(ev.keyval):
            hwkeys.pass_on(self, ev)
            return True
        return False


# ---------------------------------------------------------------- menus
def screen_scale():
    d = Gdk.Display.get_default()
    m = (d.get_primary_monitor() or d.get_monitor(0)) if d is not None else None
    return m.get_scale_factor() if m is not None else 1


def exact_icon(path, size, scale=None):
    """A picture file named <name>_<n>.png drawn 1:1, never scaled (user, 2026-11-20: the Search
    glyph was a stretched 40 px file): the file of exactly size x scale px next to it, else the
    nearest smaller one centred on a size x scale square. Returns (pixbuf, file name) or (None, None)
    for any other kind of icon (left to set_icon as before)."""
    import re
    if not isinstance(path, str) or not os.path.isabs(path):
        return None, None
    m = re.match(r"(.+)_(\d+)\.png$", os.path.basename(path))
    if not m:
        return None, None
    px = size * (scale or screen_scale())
    d, name = os.path.dirname(path), m.group(1)
    sizes = sorted(int(f[len(name) + 1:-4]) for f in (os.listdir(d) if os.path.isdir(d) else [])
                   if f.startswith(name + "_") and f.endswith(".png") and f[len(name) + 1:-4].isdigit())
    pick = px if px in sizes else max([n for n in sizes if n < px] or [0])
    if not pick:
        return None, None
    try:
        pb = GdkPixbuf.Pixbuf.new_from_file(os.path.join(d, "%s_%d.png" % (name, pick)))
    except GLib.Error:
        return None, None
    if pick == px:
        return pb, "%s_%d.png" % (name, pick)
    out = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, px, px)
    out.fill(0)
    src = pb if pb.get_has_alpha() else pb.add_alpha(False, 0, 0, 0)
    src.copy_area(0, 0, pb.get_width(), pb.get_height(), out, (px - pb.get_width()) // 2, (px - pb.get_height()) // 2)
    return out, "%s_%d.png" % (name, pick)


def menu_item(label, callback=None, icon=None, enabled=True, bold=False, indent=False):
    """indent=True keeps the icon column free so the text lines up with entries that have icons."""
    item = Gtk.MenuItem()
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    if icon is not None or indent:
        img = Gtk.Image()
        img.set_size_request(16, 16)
        if icon is not None:
            set_icon(img, icon, 16)
        box.pack_start(img, False, False, 0)
    lab = Gtk.Label(label=label, xalign=0)
    lab.set_ellipsize(Pango.EllipsizeMode.END)
    lab.set_max_width_chars(48)
    if bold:
        lab.get_style_context().add_class("bold")
    box.pack_start(lab, True, True, 0)
    item.add(box)
    item.set_sensitive(enabled)
    if callback:
        item.connect("activate", lambda *_: callback())
    return item


def popup_menu(menu, anchor, event=None):
    """Open a menu above a bar widget."""
    menu.get_style_context().add_class("barmenu")
    menu.show_all()
    menu.attach_to_widget(anchor, None)
    menu.connect("deactivate", lambda m: GLib.idle_add(_detach, m))
    top = anchor.get_toplevel()
    if isinstance(top, Flyout):                          # a menu over a flyout: the flyout's grab back after it
        menu.connect("deactivate", lambda _m: GLib.idle_add(top.menu_closed))
    # Centred above the widget. Not popup_at_widget: for a widget with its own X window
    # (every Cell) GTK adds the widget's position twice, so the menu lands far off to the right.
    top = anchor.get_toplevel()
    pos = anchor.translate_coordinates(top, 0, 0)        # (x, y), or None if it can't be worked out
    rect = Gdk.Rectangle()
    rect.x, rect.y = tuple(pos)[-2:] if pos else (0, 0)
    rect.width, rect.height = anchor.get_allocated_width(), anchor.get_allocated_height()
    menu.popup_at_rect(top.get_window(), rect, *menu_gravity(), event)


def _detach(menu):
    if menu.get_attach_widget() is not None:
        menu.detach()
    menu.destroy()
    return False


# ---- the system glyphs drawn in code (glyphs.py, config "glyphs": "drawn"; M-36)
def _bar_cfg(bar):
    cfg = getattr(bar, "cfg", None)
    return cfg if cfg is not None and hasattr(cfg, "get") else {}


def glyphs_drawn(bar):
    return (_bar_cfg(bar).get("glyphs") or "drawn") != "pictures"


def glyph_scale(bar):
    """Device px per logical px of a 16 px tray icon: the GTK scale x the fractional factor (1, 1.25 ... 2)."""
    return screen_scale() * float(_bar_cfg(bar).get("_scale_mult") or 1.0)


def glyph_height(bar):
    """The one visible height of the network, speaker and bubble glyphs on this bar (glyphs.height)."""
    import glyphs
    return glyphs.height(glyph_scale(bar))


def png_pixbuf(data):
    from gi.repository import GdkPixbuf
    loader = GdkPixbuf.PixbufLoader.new_with_type("png")
    loader.write(data)
    loader.close()
    return loader.get_pixbuf()
