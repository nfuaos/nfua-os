"""The app buttons: pinned apps and running windows, one button per application.

  Group        one application: its launcher (if known) and its open windows
  TaskButton   the button of a group (click, drag to reorder, drop target, right-click menu)
  TaskStrip    the row of buttons; follows the window manager through libwnck
  Pager        the two small arrows at the row's right end, shown when the buttons need pages
  WindowList   the pop-up listing a group's windows (hover or click)

Paging (when buttons fill the bar): buttons shrink down to icon + 4 px first; when
even that does not fit, the row shows one page of buttons and the Pager switches pages. Buttons of
other pages are hidden, never drawn under the next part. Win+number counts over the whole row.
"""
import json
import os
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Wnck", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango, Wnck   # noqa: E402

import wire
from nfua_common import gameactive
import apps
import xutil
import jump
import wall
from thumbs import Thumbs
from widgets import Cell, Flyout, Picture, beside_bar, collect_soon, fill_ratio, filled_pixbuf, menu_item, monitor_rect, native_size, popup_menu, root_rect, set_icon
import iconsnap

ATTENTION = Wnck.WindowState.DEMANDS_ATTENTION | Wnck.WindowState.URGENT
URI_TARGETS = ("text/uri-list", "text/x-moz-url", "_NETSCAPE_URL")
# A LauncherEntry key of our own (download progress): paused (yellow) / error (red)
# fill, or a size not known yet (the moving block). Other apps never send it: normal green.
STATE_KEY = "x-nfua-state"
PROGRESS_STATES = ("normal", "paused", "error", "indeterminate")
PAGER_WIDTH = 17               # logical px
import look  # noqa: E402
ICONS = os.path.join(os.path.dirname(os.path.realpath(__file__)), "icons")


# The user's "No Margins" app icons (edge to edge, drawn for the taskbar only): icons/apps/<folder>/
# <folder>_<size>.png + <folder>.svg, names.json: theme icon name (a launcher's Icon=, or a window's
# class) -> folder. A button of such an app draws the file of exactly the screen size, no fill or
# optical step; every other place keeps the icon with margins.
NO_MARGINS = os.path.join(ICONS, "apps")
_no_margins = {}


def no_margins(names, px, mult=1.0):
    """(a px x px picture, its folder, "file" | "svg" | "smaller") of the first name that has a No
    Margins icon, or None. The exact-size PNG when there is one (never resampled), else the SVG
    drawn at that size, else the next bigger PNG made smaller. At a fractional shell scale (MULT
    != 1) px first moves to the nearest PNG size the folder has (iconsnap: 30 -> 32, 42 -> 48), so
    the user's own exact-size file is drawn; the picture is then that size."""
    path = os.path.join(NO_MARGINS, "names.json")
    try:
        mt = os.path.getmtime(path)
        if _no_margins.get("mtime") != mt:
            with open(path, encoding="utf-8") as f:
                _no_margins.update(mtime=mt, names=json.load(f))
    except (OSError, ValueError):
        return None
    table = _no_margins.get("names") or {}
    folder = next((table[n] for n in names if n in table), None)
    if folder is None:
        try:
            __import__("wire")
            from nfua_common import apps as common_apps
            folder = next((table[nn] for n in names for nn in (common_apps.new_name(n),) if nn in table), None)
        except Exception:
            folder = None
    if folder is None or "/" in folder:
        return None
    d = os.path.join(NO_MARGINS, folder)
    if mult and float(mult) != 1.0:
        try:
            have = [int(f[len(folder) + 1:-4]) for f in os.listdir(d)
                    if f.startswith(folder + "_") and f.endswith(".png") and f[len(folder) + 1:-4].isdigit()]
        except OSError:
            have = []
        px = iconsnap.snap(px, have, mult)
    exact = os.path.join(d, "%s_%d.png" % (folder, px))
    try:
        if os.path.exists(exact):
            pb = GdkPixbuf.Pixbuf.new_from_file(exact)
            if pb.get_width() == px and pb.get_height() == px:
                return pb, folder, "file"
        svg = os.path.join(d, folder + ".svg")
        if os.path.exists(svg):
            return GdkPixbuf.Pixbuf.new_from_file_at_size(svg, px, px), folder, "svg"
        sizes = sorted(int(f[len(folder) + 1:-4]) for f in os.listdir(d)
                       if f.startswith(folder + "_") and f.endswith(".png") and f[len(folder) + 1:-4].isdigit())
        big = [n for n in sizes if n >= px] or sizes[-1:]
        if big:
            pb = GdkPixbuf.Pixbuf.new_from_file(os.path.join(d, "%s_%d.png" % (folder, big[0])))
            return unscaled(pb, px), folder, "smaller"
    except GLib.Error:
        return None
    return None


def icon_names(app, window=None):
    """The theme names an app button answers to: its launcher's icon (theme names, or a file's
    name without extension), then its window's class (instance, class), all lower case."""
    out = []
    icon = app.get_icon() if app is not None else None
    if isinstance(icon, Gio.ThemedIcon):
        out += [n for n in icon.get_names()]
    elif isinstance(icon, Gio.FileIcon) and icon.get_file() is not None:
        out.append(os.path.splitext(os.path.basename(icon.get_file().get_path() or ""))[0])
    if window is not None:
        out += [window.get_class_instance_name() or "", window.get_class_group_name() or ""]
    return [n.lower() for n in out if n]


def unscaled(pb, px):
    """A picture for a px x px slot: itself at px, made smaller (HYPER) when bigger, and when
    smaller kept at its own size, centred on a transparent px x px square (never blown up)."""
    w, h = pb.get_width(), pb.get_height()
    if max(w, h) >= px:
        if max(w, h) == px:
            return pb
        k = px / float(max(w, h))
        return pb.scale_simple(max(1, round(w * k)), max(1, round(h * k)), GdkPixbuf.InterpType.HYPER)
    out = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, px, px)
    out.fill(0)
    src = pb if pb.get_has_alpha() else pb.add_alpha(False, 0, 0, 0)
    src.copy_area(0, 0, w, h, out, (px - w) // 2, (px - h) // 2)
    return out


def window_icon(x, xid, px, mult=1.0):
    """(a px x px picture from the window's _NET_WM_ICON, the size of the entry used): the smallest
    entry at least px big (made smaller), else the biggest one (centred, not blown up). At a
    fractional shell scale (MULT != 1) px first moves to the nearest square entry's size
    (iconsnap), so that entry is drawn 1:1; the picture is then that size."""
    import array
    vals = x.get_cardinals(xid, "_NET_WM_ICON", 1 << 20) if x is not None else []
    entries, i = [], 0
    while i + 2 <= len(vals):
        w, h = vals[i] & 0xffffffff, vals[i + 1] & 0xffffffff
        if not (0 < w <= 1024 and 0 < h <= 1024) or i + 2 + w * h > len(vals):
            break
        entries.append((w, h, i + 2))
        i += 2 + w * h
    if not entries:
        return None, None
    px = iconsnap.snap(px, [e[0] for e in entries if e[0] == e[1]], mult)
    big = [e for e in entries if min(e[0], e[1]) >= px]
    w, h, at = min(big, key=lambda e: e[0] * e[1]) if big else max(entries, key=lambda e: e[0] * e[1])
    raw = array.array("I", [v & 0xffffffff for v in vals[at:at + w * h]]).tobytes()     # B G R A per pixel
    rgba = bytearray(len(raw))
    rgba[0::4], rgba[1::4], rgba[2::4], rgba[3::4] = raw[2::4], raw[1::4], raw[0::4], raw[3::4]
    pb = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(bytes(rgba)), GdkPixbuf.Colorspace.RGB, True, 8, w, h, w * 4)
    return unscaled(pb, px), max(w, h)


class Group:
    def __init__(self, key, app, base=None):
        self.key = key
        self.base = base or key    # the app's key; a window's own button ("never combine") has key "<base>#<xid>"
        self.app = app
        self.windows = []          # in the order they opened
        self.pinned = False
        self.wall = None           # WallEntry while a vanished window's process is still alive (R25)
        self.button = None
        self.last_active = None    # most recently focused window of this group
        self.launching = 0         # timer id while a launch is shown

    @property
    def name(self):
        if self.app:
            return self.app.get_display_name() or self.app.get_name()
        if self.windows:
            return self.windows[0].get_class_group_name() or self.windows[0].get_name()
        if self.wall is not None and self.wall.name:
            return self.wall.name
        return self.key

    def pin_id(self):
        if not self.app:
            return None
        did = self.app.get_id()
        if did and self.app.get_filename():
            try:                                   # a launcher from outside the menus (dropped from the
                Gio.DesktopAppInfo.new(did)        # Desktop): its id finds nothing later, keep the path
            except TypeError:
                return self.app.get_filename()
        return apps.strip_id(did) if did else self.app.get_filename()

    def recent(self):
        """The window to bring up on a plain activation."""
        if self.last_active in self.windows:
            return self.last_active
        return self.windows[-1] if self.windows else None


# ------------------------------------------------------------------------------------------
class TaskButton(Cell):
    def __init__(self, strip, group):
        super().__init__("task")
        self.strip, self.group = strip, group
        self.image = Gtk.Image()
        self.label = None
        self.pill = None
        self.multi_stack = None
        if strip.w11:                      # the modern look: the icon in a rounded tile, a pill on the screen side
            tile = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            tile.get_style_context().add_class("tile")
            tsize = int(__import__("widgets").BAR.get("tile") or 40)
            tile.set_size_request(tsize, tsize)
            tile.set_halign(Gtk.Align.CENTER if not strip.labels else Gtk.Align.FILL)
            tile.set_valign(Gtk.Align.CENTER)
            if strip.vertical:
                tile.set_margin_start(2)
                tile.set_margin_end(2)
            else:
                tile.set_margin_start(2)
                tile.set_margin_end(2)
            self.image.set_halign(Gtk.Align.CENTER)
            tile.pack_start(self.image, not strip.labels, not strip.labels, 0)
            if strip.labels:
                self.image.set_margin_start(8)
                self.label = Gtk.Label(xalign=0)
                self.label.get_style_context().add_class("tasklabel")
                self.label.set_ellipsize(Pango.EllipsizeMode.END)
                self.label.set_no_show_all(True)
                tile.pack_start(self.label, True, True, 0)
            self.box = tile
            ov = Gtk.Overlay()
            ov.add(tile)
            if strip.vertical and not strip.labels:
                # a side bar may be far wider than the tile: the overlay hugs the centred tile, so the pill
                # (on the screen side of the overlay) sits right beside the tile, never at the bar's edge
                # up to half a bar away (M-54)
                ov.set_halign(Gtk.Align.CENTER)
            self.multi_stack = Gtk.Box()
            self.multi_stack.get_style_context().add_class("multi-stack")
            stack_len = max(12, tsize - 8)
            if strip.vertical:
                self.multi_stack.set_size_request(stack_len, 2)
                self.multi_stack.set_halign(Gtk.Align.CENTER)
                self.multi_stack.set_valign(Gtk.Align.END)
            else:
                self.multi_stack.set_size_request(2, stack_len)
                self.multi_stack.set_halign(Gtk.Align.END)
                self.multi_stack.set_valign(Gtk.Align.CENTER)
            self.multi_stack.set_no_show_all(True)
            ov.add_overlay(self.multi_stack)
            ov.set_overlay_pass_through(self.multi_stack, True)
            self.pill = Gtk.Box()
            self.pill.get_style_context().add_class("pill")
            edge = __import__("widgets").BAR["edge"]
            self.pill.set_halign({"left": Gtk.Align.START, "right": Gtk.Align.END}.get(edge, Gtk.Align.CENTER))
            self.pill.set_valign({"bottom": Gtk.Align.END, "top": Gtk.Align.START}.get(edge, Gtk.Align.CENTER))
            self.pill.set_margin_bottom(1 if edge == "bottom" else 0)
            self.pill.set_margin_top(1 if edge == "top" else 0)
            self.pill.set_no_show_all(True)
            ov.add_overlay(self.pill)
            ov.set_overlay_pass_through(self.pill, True)
            self.add(ov)
        elif strip.labels:                 # Combine taskbar buttons: not "always": icon + the window's title
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            self.image.set_margin_start(8)
            box.pack_start(self.image, False, False, 0)
            self.label = Gtk.Label(xalign=0)
            self.label.get_style_context().add_class("tasklabel")
            self.label.set_ellipsize(Pango.EllipsizeMode.END)
            self.label.set_no_show_all(True)
            box.pack_start(self.label, True, True, 0)
            self.box = box
            self.add(box)
        else:
            self.box = None
            self.add(self.image)
        self.badge = None                  # a count an app publishes (Show badges on taskbar buttons)
        self.wall_dot = None               # amber dot indicator while a vanished window's process stays alive (R25)
        self._prog = None                  # (track, fill) once an app has shown progress on this button
        self._prog_geom = (0, 0, 1, 1, 1)
        self._prog_cross = None
        self._pulse = 0
        self.progress = None
        self.connect("destroy", lambda *_: self._stop_pulse())
        self._press_x = None
        self._dragging = False
        self._spring = 0
        self._flash = 0
        self.connect("motion-notify-event", self._motion)
        # anything dragged over the button: bring its window up; dropped files open with the app
        self.drag_dest_set(Gtk.DestDefaults(0), [], Gdk.DragAction.COPY | Gdk.DragAction.MOVE | Gdk.DragAction.LINK)
        self.connect("drag-motion", self._drag_motion)
        self.connect("drag-leave", self._drag_leave)
        self.connect("drag-drop", self._drag_drop)
        self.connect("drag-data-received", self._drag_data)
        self.connect("destroy", lambda *_: self._stop_timers())

    # ---- look
    def refresh(self):
        g, cfg = self.group, self.strip.cfg
        n = len(g.windows)
        withdrawn = n == 0 and g.wall is not None
        self.set_class("running", n > 0)
        self.set_class("multi", n > 1)
        self.set_class("pinned", g.pinned)
        self.set_class("withdrawn", withdrawn)
        active = self.strip.active_window
        self.set_class("active", active is not None and active in g.windows)
        self.set_class("launching", bool(g.launching) and n == 0)
        needs = any(w.needs_attention() and w.get_xid() not in self.strip.seen_alerts for w in g.windows) \
            or self.strip.urgent_for(g)
        if needs and not self.has_class("attention"):
            self.set_class("attention", True)
            self._start_flash(cfg["attention_flashes"])
            self.strip.bar.autohide.reveal("attention")   # an auto-hidden bar shows the flashing app
        elif not needs and self.has_class("attention"):
            self.set_class("attention", False)
            self._stop_flash()
        if withdrawn:
            self.set_tooltip_text(g.wall.tooltip)
        else:
            self.set_tooltip_text(g.name if n == 0 else None)
        if self.pill is not None:          # modern: grey for running, longer and accent for the active app
            tile = int(__import__("widgets").BAR.get("tile") or 40)
            k = tile / 40.0                                                   # 16 / 6 at the 40 px tile
            long_ = int(round((16 if self.has_class("active") or self.has_class("attention") else 6) * k))
            if self.strip.cfg.get("indicator") == "classic":
                long_ = tile                       # the classic indicator: a line under the whole tile
            self.pill.set_size_request(*((3, long_) if self.strip.vertical else (long_, 3)))
            self.pill.set_visible(n > 0 and getattr(self, "progress", None) is None)   # (progress takes its place)
        if self.multi_stack is not None:
            self.multi_stack.set_visible(n > 1)
        self.refresh_wall_dot()
        self.refresh_label()
        self.strip.update_pager()

    def refresh_wall_dot(self):
        """Subtle amber dot indicator while a vanished window's process stays alive (Taskbar Wall)."""
        g = self.group
        show = not g.windows and g.wall is not None
        if not show:
            if self.wall_dot is not None:
                self.wall_dot.hide()
            return
        if self.wall_dot is None:                  # lazy overlay: normal buttons keep their exact widget tree
            child = self.get_child()
            if isinstance(child, Gtk.Overlay):
                ov = child
            else:
                self.remove(child)
                ov = Gtk.Overlay()
                ov.add(child)
                ov.show_all()
                self.add(ov)
            self.wall_dot = Gtk.Box()
            self.wall_dot.get_style_context().add_class("wall-dot")
            self.wall_dot.set_size_request(7, 7)
            self.wall_dot.set_halign(Gtk.Align.END)
            self.wall_dot.set_valign(Gtk.Align.START)
            self.wall_dot.set_margin_top(4)
            self.wall_dot.set_margin_end(5)
            self.wall_dot.set_no_show_all(True)
            ov.add_overlay(self.wall_dot)
            ov.set_overlay_pass_through(self.wall_dot, True)
        self.wall_dot.show()

    def refresh_progress(self):
        """Progress on the button: the button fills along the bar in green behind the
        icon (an app's download or render, tasks.progress); indeterminate = a block that moves.
        Modern look: a thin bar under the icon instead. Made on the first progress, so the
        button looks as before until then."""
        s = self.strip
        val, pulse = s.progress_for(self.group) if s.cfg.get("progress", True) else (None, False)
        was = self.progress
        self.progress = "pulse" if pulse else val
        if self.pill is not None and (was is None) != (self.progress is None):
            self.refresh()                         # modern: the pill gives way to the progress bar
        self.get_style_context().remove_class("progressing")
        if not pulse and (val is None or val <= 0):
            # nothing to show (no value, or 0 %): no fill, no track, no kind. (A kind or a
            # progress-visible without a number draws nothing.)
            self.progress = None
            self.progress_kind = None
            self._stop_pulse()
            if self._prog is not None:                 # gone: no size and see-through (a hidden fill did
                self._place_fill(0, 0)                 # not draw again once shown: it stays, only its
                self._place_track(None)                # size and opacity change)
                ctx = self._prog[1].get_style_context()
                ctx.remove_class("progress-paused")
                ctx.remove_class("progress-error")
            if self.pill is not None and was is not None:
                self.refresh()
            return
        self.get_style_context().add_class("progressing")    # tasks.progress_look plain / ink: the button under it
        if self._prog is None:
            child = self.get_child()
            self.remove(child)
            ov = Gtk.Overlay()
            track = Gtk.Fixed()
            under = Gtk.Box()                          # tasks.progress_look edge: the dark track under the bar
            under.get_style_context().add_class("progress-track")
            under.set_size_request(0, 0)
            track.put(under, 0, 0)
            self._under = under
            fill = Gtk.Box()
            fill.get_style_context().add_class("progress-fill")
            fill.set_size_request(0, 0)
            track.put(fill, 0, 0)
            ov.add(track)
            ov.add_overlay(child)
            ov.set_overlay_pass_through(child, True)
            ov.show_all()
            self.add(ov)
            self._prog = (track, fill)
        track, fill = self._prog
        bw, bh = self.get_size_request()
        bw, bh = max(1, bw), max(1, bh if bh > 0 else self.strip.thick())
        vert = s.vertical
        if s.w11:                                  # a 3 px bar under the tile, on the screen side
            length = int(__import__("widgets").BAR.get("tile") or 40)
            edge = __import__("widgets").BAR["edge"]
            if vert:
                x0 = 0 if edge == "left" else bw - 3
                y0 = (bh - length) // 2
            else:
                x0 = (bw - length) // 2
                y0 = bh - 3 if edge == "bottom" else 0
        else:
            length = bh if vert else bw
            x0 = y0 = 0
        self._prog_cross = None
        if not s.w11:
            # the app's own line stays visible over the fill: the fill leaves its
            # thickness free on the line's side (the screen side in "line", the inner side in "button")
            bar = s.bar
            edge = __import__("widgets").BAR["edge"]
            px = getattr(bar, "running_line", (4, ""))[0]
            t = max(1, int(round(px / float(max(1, self.get_scale_factor())))))
            screen_side = bar.get_style_context().has_class("run-windows")
            line_at_start = {"bottom": not screen_side, "top": screen_side, "left": screen_side, "right": not screen_side}[edge]
            full = bw if vert else bh
            self._prog_cross = (t if line_at_start else 0, full - t)
            if s.cfg.get("progress_look", "plain") == "edge":
                # a thick bar on the screen side, over the running line, on a dark track
                thick = max(4, int(round(int(bar.cfg["height"]) / 8.0)))
                at_end = edge in ("bottom", "right")
                self._prog_cross = (full - thick if at_end else 0, thick)
        self._prog_geom = (x0, y0, length, bw, bh)
        self._place_track(self._prog_cross if s.cfg.get("progress_look", "plain") == "edge" and not s.w11 else None)
        st = s.progress_state(self.group)
        ctx = fill.get_style_context()
        for name in ("paused", "error"):
            (ctx.add_class if st == name else ctx.remove_class)("progress-" + name)
        self.progress_kind = st
        if pulse:
            self._start_pulse()
        else:
            self._stop_pulse()
            self._place_fill(0, max(0.0, min(1.0, val)))

    def _place_track(self, cross):
        under = getattr(self, "_under", None)
        if under is None or self._prog is None:
            return
        track = self._prog[0]
        if cross is None:
            x, y, w, h = 0, 0, 0, 0
        else:
            x0, y0, length, bw, bh = self._prog_geom
            off, thick = cross
            x, y, w, h = (x0 + off, y0, thick, length) if self.strip.vertical else (x0, y0 + off, length, thick)
        under.set_size_request(w, h)
        under.set_opacity(1.0 if w > 0 and h > 0 else 0.0)
        track.move(under, x, y)
        r = Gdk.Rectangle()
        r.x, r.y, r.width, r.height = x, y, w, h
        under.size_allocate(r)

    def _place_fill(self, start, part):
        """The fill from `start` to `start + part` (shares of the button's length along the bar)."""
        track, fill = self._prog
        x0, y0, length, bw, bh = self._prog_geom
        a, n = int(round(start * length)), max(0, int(round(part * length)))
        thin = 3 if self.strip.w11 else None
        off, cross = self._prog_cross if self._prog_cross else (0, None)
        if n <= 0:
            x, y, w, h = 0, 0, 0, 0
        elif self.strip.vertical:
            x, y, w, h = x0 + off, y0 + a, thin or cross or bw, n
        else:
            x, y, w, h = x0 + a, y0 + off, n, thin or cross or bh
        fill.set_size_request(w, h)
        # GTK 3 gives every widget at least 1 x 1 (logical) px: an empty fill would still paint a
        # 2 x 2 px dot of its colour at the button's corner (200 %), so it is see-through instead
        fill.set_opacity(1.0 if w > 0 and h > 0 else 0.0)
        track.move(fill, x, y)
        # placed at once: the button's own size does not change, so GTK would not lay it out again
        r = Gdk.Rectangle()
        r.x, r.y, r.width, r.height = x, y, w, h
        fill.size_allocate(r)
        self.queue_draw()

    def _start_pulse(self):
        if self._pulse:
            return
        self._pulse_at = 0.0

        def step():
            if self._prog is None:
                self._pulse = 0
                return False
            self._pulse_at = (self._pulse_at + 0.04) % 1.3
            start = self._pulse_at - 0.3                   # a block of 30 % sliding through
            self._place_fill(max(0.0, start), min(start + 0.3, 1.0) - max(0.0, start))
            return True
        self._pulse = GLib.timeout_add(40, step)

    def _stop_pulse(self):
        if self._pulse:
            GLib.source_remove(self._pulse)
            self._pulse = 0

    def refresh_badge(self):
        """Small count at the icon's lower right corner, while the app shows one."""
        count = self.strip.badge_for(self.group) if self.strip.cfg.get("badges", True) else None
        if count is None:
            if self.badge is not None:
                self.badge.hide()
            return
        if self.badge is None:                     # made on the first count: the bar looks as before until then
            child = self.get_child()
            self.remove(child)
            ov = Gtk.Overlay()
            ov.add(child)
            self.badge = Gtk.Label()
            self.badge.get_style_context().add_class("badge")
            self.badge.set_halign(Gtk.Align.END)
            self.badge.set_valign(Gtk.Align.END)
            self.badge.set_margin_end(max(2, (self.strip.cfg["button_width"] - self.strip.cfg["icon_size"]) // 2 - 6))
            self.badge.set_margin_bottom(max(2, (self.strip.bar.cfg["height"] - self.strip.cfg["icon_size"]) // 2 - 6))
            self.badge.set_no_show_all(True)
            ov.add_overlay(self.badge)
            ov.show_all()
            self.add(ov)
        self.badge.set_text(str(count) if count < 100 else "99+")
        self.badge.show()

    def refresh_label(self, room=None):
        """The title beside the icon (labels on): the window's own, or the app's for a combined button;
        none for a pinned app without windows or a button too narrow for text."""
        if self.label is None:
            return
        g = self.group
        if room is None:                       # the width relayout gave it (a new button has no allocation yet)
            room = self.get_size_request()[0]
            room = room if room > 0 else self.strip.cfg["label_width"]
        if not g.windows:
            text = g.name if g.wall is not None else ""
        elif len(g.windows) == 1:
            text = g.windows[0].get_name() or g.name
        else:
            text = g.name
        show = bool(text) and room >= self.strip.cfg["icon_size"] + (64 if self.strip.vertical else 48)
        self.label.set_text(text or "")
        self.label.set_visible(show)
        self.image.set_margin_start(8 if show else 0)
        self.box.set_halign(Gtk.Align.FILL if show else Gtk.Align.CENTER)

    def scrolled(self, direction, event):
        self.strip.turn(-1 if direction == Gdk.ScrollDirection.UP else 1)

    def icon_size(self, icon):
        """The app's icon size: tasks.icon_size, times the user's own factor for this app
        (tasks.icon_scale), or, without one, one step smaller (x 0.875: 28 instead of 32) for an icon
        whose content fills its square edge to edge (tasks.optical_size), so that it reads as big
        as the icons with the usual margin."""
        cfg, g = self.strip.cfg, self.group
        size = cfg["icon_size"]
        aid = apps.strip_id(g.app.get_id() or "") if g.app is not None else g.base
        factor = (cfg.get("icon_scale") or {}).get(aid)
        if factor:
            return max(8, int(round(size * float(factor))))
        if cfg.get("optical_size", True) and icon is not None:
            r = fill_ratio(icon, size, self.get_scale_factor())
            if r is not None and r[0] >= 0.9 and r[1] >= 0.9:
                self.optical = True
                return max(8, int(round(size * 0.875)))
        return size

    def fills(self):
        """tasks.icon_fill names this app (its launcher id or its windows' class, any case)."""
        names = set()
        for n in self.strip.cfg.get("icon_fill") or []:
            names |= apps.aliases(n)                   # a renamed launcher counts under both names
        if not names:
            return False
        g = self.group
        ids = {apps.strip_id(g.app.get_id() or "").lower()} if g.app is not None else set()
        ids.add(g.base.split(":", 1)[-1].lower())
        ids.update((w.get_class_group_name() or "").lower() for w in g.windows)
        return bool(ids & names)

    def refresh_icon(self):
        g = self.group
        self.optical = False
        self.filled = False
        self.icon_from = None
        size = self.strip.cfg["icon_size"]
        scale = self.get_scale_factor()
        mult = self.strip.scale_mult()                  # 1.0 at 100 / 200 %: no size moves there
        limit = self.strip.icon_limit()
        px = size * scale
        inames = icon_names(g.app, g.windows[0] if g.windows else None)
        if not g.windows and g.wall is not None:
            inames += [n.lower() for n in g.wall.wm_class if n]
        hit = no_margins(inames, px, mult)
        if hit is not None and set_icon(self.image, hit[0], max(hit[0].get_width(), hit[0].get_height()) // scale):
            self.icon_from = ["nomargins", hit[1], max(hit[0].get_width(), hit[0].get_height()), hit[2]]
            return
        if g.app and g.app.get_icon():
            icon = g.app.get_icon()
            size = self.icon_size(icon)
            if self.fills():
                pb = filled_pixbuf(icon, size, scale)
                if pb is not None and set_icon(self.image, pb, size):
                    self.filled = True
                    return
            snapped = native_size(icon, size, scale, mult, limit)
            if set_icon(self.image, icon, snapped):
                if snapped != size:
                    self.icon_from = ["native", snapped * scale]
                return
        # no launcher: the theme's icon named like the window's class (it has every size), else
        # the window's own picture at the screen size, never blown up (user, 2026-11-20: blurred)
        size = self.strip.cfg["icon_size"]
        w = g.windows[0] if g.windows else None
        if w is not None:
            theme = Gtk.IconTheme.get_default()
            for name in (w.get_class_instance_name() or "", w.get_class_group_name() or ""):
                if name and theme.has_icon(name.lower()) and \
                        set_icon(self.image, name.lower(), native_size(name.lower(), size, scale, mult, limit)):
                    self.icon_from = ["theme", name.lower()]
                    return
            px = size * scale
            pb, have = window_icon(self.strip.x, w.get_xid(), px, mult)
            if pb is not None and set_icon(self.image, pb, max(pb.get_width(), pb.get_height()) // scale):
                self.icon_from = ["window", have, max(pb.get_width(), pb.get_height())]
                return
        elif g.wall is not None:
            theme = Gtk.IconTheme.get_default()
            for name in g.wall.wm_class:
                if name and theme.has_icon(name.lower()) and \
                        set_icon(self.image, name.lower(), native_size(name.lower(), size, scale, mult, limit)):
                    self.icon_from = ["theme", name.lower()]
                    return
            if g.wall.icon_pixbuf is not None:
                pb = unscaled(g.wall.icon_pixbuf, size * scale)
                if set_icon(self.image, pb, max(pb.get_width(), pb.get_height()) // scale):
                    self.icon_from = ["wall", max(pb.get_width(), pb.get_height())]
                    return
        pb = w.get_icon() if w is not None and not w.get_icon_is_fallback() else None
        if pb is not None:
            pb = unscaled(pb, size * self.get_scale_factor())
            self.icon_from = ["wnck", pb.get_width()]
        set_icon(self.image, pb, size, "application-x-executable")

    def _start_flash(self, times):
        self._stop_flash()
        left = [max(0, int(times)) * 2]

        def tick():
            if left[0] <= 0:
                self.set_class("flash-off", False)
                self._flash = 0
                return False
            left[0] -= 1
            self.set_class("flash-off", left[0] % 2 == 1)
            return True
        if left[0]:
            self._flash = GLib.timeout_add(450, tick)

    def _stop_flash(self):
        if self._flash:
            GLib.source_remove(self._flash)
            self._flash = 0
        self.set_class("flash-off", False)

    def _stop_timers(self):
        self._stop_flash()
        self._stop_spring()

    # ---- pointer: click, drag to reorder
    def hover(self, inside, event):
        if not self._dragging:
            self.strip.button_hover(self, inside)

    def pressed(self, event):
        self._press_x = self.strip.along(event) if event.button == 1 else None
        self.strip._cancel_hover()
        if self.strip.list.group is not self.group:     # same group: the click toggles it
            self.strip.list.hide_now()

    def _motion(self, _w, ev):
        if self._press_x is None or not (ev.state & Gdk.ModifierType.BUTTON1_MASK):
            return False
        if not self._dragging:
            if abs(self.strip.along(ev) - self._press_x) < self.strip.cfg["drag_threshold"]:
                return False
            self._dragging = True
            self.strip.drag_begin(self, self._press_x)
        self.strip.drag_move(self, self.strip.along(ev))
        return True

    def released(self, event, is_click):
        self._press_x = None
        if self._dragging:
            self._dragging = False
            self.strip.drag_end(self)
            return True
        return False

    def clicked(self, event):
        s, g = self.strip, self.group
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        if event.button == 1:
            if not g.windows and g.wall is not None and not shift:
                s.wall_bring_to_front(g, event.time)
            elif shift or not g.windows:
                s.launch(g, event.time)
            elif ctrl and len(g.windows) > 1:
                s.cycle(g, event.time)
            else:
                s.activate_group(g, event.time)
        elif event.button == 2:
            how = s.cfg["middle_click"]
            if how == "new" or not g.windows:
                s.launch(g, event.time)
            elif how == "close":
                for w in list(g.windows):
                    w.close(event.time)
        elif event.button == 3:
            s.jump_menu(g, self, event)

    # ---- things dragged over / dropped on the button (files, launchers)
    def _has_uris(self, context):
        names = [t.name() for t in context.list_targets()]
        return next((t for t in URI_TARGETS if t in names), None)

    def _drag_motion(self, _w, context, _x, _y, time):
        g = self.group
        if not self._spring and g.windows:
            self._spring = GLib.timeout_add(self.strip.cfg["spring_ms"], self._spring_fire, time)
        self.set_class("drop", True)
        ok = self._has_uris(context) and (g.app is not None)
        Gdk.drag_status(context, Gdk.DragAction.COPY if ok else Gdk.DragAction(0), time)
        return True

    def _spring_fire(self, time):
        self._spring = 0
        g = self.group
        if len(g.windows) == 1:
            self.strip.activate_window(g.windows[0], time, toggle=False)
        elif g.windows:
            self.strip.list.show_for(g, self, spring=True)
        return False

    def _stop_spring(self):
        if self._spring:
            GLib.source_remove(self._spring)
            self._spring = 0

    def _drag_leave(self, _w, _context, _time):
        self._stop_spring()
        self.set_class("drop", False)
        self.strip.list.leave_soon()

    def _drag_drop(self, _w, context, _x, _y, time):
        target = self._has_uris(context)
        if not target:
            return False
        self.drag_get_data(context, Gdk.Atom.intern(target, False), time)
        return True

    def _drag_data(self, _w, context, _x, _y, data, _info, time):
        uris = data.get_uris() or []
        ok = self.strip.dropped(uris, self.group)
        Gtk.drag_finish(context, ok, False, time)


# ------------------------------------------------------------------------------------------
class Pager(Gtk.Box):
    """Up / down arrows that switch the page of buttons. Flashes (class attention, flash-off while
    blinking) when a window on a page that is not shown asks for attention."""

    def __init__(self, strip):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL if strip.vertical else Gtk.Orientation.VERTICAL)
        self.strip = strip
        self.get_style_context().add_class("pager")
        self.up = Cell("pager-arrow", "up", on_click=lambda _c, ev: ev.button == 1 and strip.turn(-1),
                       on_scroll=self._wheel)
        self.down = Cell("pager-arrow", "down", on_click=lambda _c, ev: ev.button == 1 and strip.turn(1),
                         on_scroll=self._wheel)
        self.pack_start(self.up, True, True, 0)
        self.pack_start(self.down, True, True, 0)
        self._flash = 0
        self.alert = False
        self.connect("destroy", lambda *_: self._stop())
        self.show_all()
        self.hide()
        self.set_no_show_all(True)

    def _wheel(self, _cell, direction, _event=None):
        self.strip.turn(-1 if direction == Gdk.ScrollDirection.UP else 1)

    def _set(self, name, on):
        for c in (self, self.up, self.down):
            ctx = c.get_style_context()
            (ctx.add_class if on else ctx.remove_class)(name)

    def set_alert(self, on, times):
        if on == self.alert:
            return
        self.alert = on
        self._stop()
        self._set("attention", on)
        left = [max(0, int(times)) * 2]

        def tick():
            if left[0] <= 0:
                self._set("flash-off", False)
                self._flash = 0
                return False
            left[0] -= 1
            self._set("flash-off", left[0] % 2 == 1)
            return True
        if on and left[0]:
            self._flash = GLib.timeout_add(450, tick)

    def _stop(self):
        if self._flash:
            GLib.source_remove(self._flash)
            self._flash = 0
        self._set("flash-off", False)


# ------------------------------------------------------------------------------------------
class TaskStrip(Gtk.Fixed):
    """Row of TaskButtons. Positions are set by hand so a dragged button can follow the pointer."""

    def __init__(self, bar):
        super().__init__()
        self.bar = bar
        self.cfg = bar.cfg["tasks"]
        self.x = bar.x
        self.index = bar.index
        self.get_style_context().add_class("tasks")
        from widgets import BAR, vertical
        self.vertical = vertical()     # on a left / right bar the buttons are stacked, top to bottom
        self.w11 = bool(BAR.get("w11"))
        self.centered = bool(BAR.get("center"))
        self._compact = self.w11 or self.centered
        self.set_hexpand(not self.vertical and not self._compact)     # compact: only as long as its buttons
        self.set_vexpand(self.vertical and not self._compact)
        self.rows = bar.rows()         # rows of buttons (a bar made taller while unlocked)
        self.per_row = 0
        self.order = []            # Groups left to right
        self.groups = {}           # key -> Group
        self.by_xid = {}           # window xid -> Group
        self.handlers = {}         # xid -> (window, [signal ids])
        self.active_window = None
        self.thumbs = Thumbs(self.x)
        self._snap_timer = 0
        self.seen_alerts = set()   # windows whose "look at me" the user has already answered
        self.list = WindowList(self)
        self._hover_timer = 0
        self._switch_timer = 0
        self._drag = None          # (button, grab offset inside the button)
        self._width = 0
        self.combine = self.cfg.get("combine", "always")
        self.labels = self.combine != "always"
        self.separate = self.combine == "never"   # a button per window (else one per app)
        self._regrouping = False
        # what apps said through com.canonical.Unity.LauncherEntry is kept by the bar: they say it only
        # when it changes, and the strip is built again on every change of a setting
        self.badges = bar.__dict__.setdefault("_launcher_badges", {})       # desktop id -> count shown
        self.entries = bar.__dict__.setdefault("_launcher_entries", {})     # desktop id -> count, progress, urgent, …
        self.xapp = {}             # window xid -> (progress 0..1 or None, pulse) from its XApp properties
        self._xatoms = (self.x.atom("_NET_WM_XAPP_PROGRESS"), self.x.atom("_NET_WM_XAPP_PROGRESS_PULSE"))
        # XApp progress: the PropertyNotify events of GDK's connection, where libwnck already selected
        # PropertyChangeMask on every tracked window; the bar's own connection selects nothing on other
        # programs' windows (that woke it for every title / user time / state change of every window)
        self._gdkprops = xutil.gdk_properties()
        self._xapp_gdk = all([self._gdkprops.add(a, self._xprop) for a in self._xatoms])
        if not self._xapp_gdk:
            self._gdkprops.remove(self._xprop)
            self.x.listeners.append(self._xevent)
        self._badge_sub = None
        self._bus = None
        self.slots = []            # (x, width) of each button of the page shown, left to right
        self.page, self.pages, self.per_page = 0, 1, 1
        self.pager = Pager(self)
        self.put(self.pager, 0, 0)
        bar.add_events(Gdk.EventMask.SCROLL_MASK)          # wheel over the free part of the row
        self._wheel_sig = bar.connect("scroll-event", self._bar_wheel)

        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK)
        self.connect("size-allocate", self._allocated)
        self.drag_dest_set(Gtk.DestDefaults(0), [], Gdk.DragAction.COPY | Gdk.DragAction.LINK)
        self.connect("drag-motion", self._strip_drag_motion)
        self.connect("drag-drop", self._strip_drag_drop)
        self.connect("drag-data-received", self._strip_drag_data)

        self.jump, self.jump_rows = None, []      # the open jump list and its file rows
        self.wall = wall.TaskbarWall(self)        # R25 Taskbar Wall: vanished windows with live processes
        self.missing_pins = []     # pinned names whose launcher is not installed right now: kept in the config
        self.migrated = self._migrate_ids()
        for name in self.cfg["pinned"] or []:
            app = self.index.lookup(name)
            if app is None:
                self.missing_pins.append(name)
                continue
            g = self._group(apps.app_key(app), app)
            g.pinned = True
            g.button.refresh()

        Wnck.set_client_type(Wnck.ClientType.PAGER)
        Wnck.set_default_icon_size(self.cfg["icon_size"] * 2)
        self.screen = Wnck.Screen.get_default()
        self._sigs = [
            self.screen.connect("window-opened", lambda _s, w: self._track(w)),
            self.screen.connect("window-closed", lambda _s, w: self._untrack(w)),
            self.screen.connect("active-window-changed", lambda *_: self._active_changed()),
            self.screen.connect("active-workspace-changed", lambda *_: self._replace_all()),
        ]
        self.screen.force_update()
        for w in self.screen.get_windows():
            self._track(w)
        # Restore any active Taskbar Wall entries that survived a taskbar reload
        saved_wall = bar.__dict__.pop("_wall_entries", None)
        if saved_wall:
            self.wall.adopt(saved_wall)
        self._active_changed()
        self.index.on_changed = self._apps_changed
        if self.cfg.get("badges", True) or self.cfg.get("progress", True):
            try:
                self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
                self._badge_sub = self._bus.signal_subscribe(None, "com.canonical.Unity.LauncherEntry", "Update", None,
                                                             None, Gio.DBusSignalFlags.NONE, self._launcher_entry)
                self._gone_sub = self._bus.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                                                            "/org/freedesktop/DBus", None, Gio.DBusSignalFlags.NONE,
                                                            self._name_gone)
            except GLib.Error:
                self._bus = None
        if self.cfg["super_number_keys"]:
            for i in range(9):
                self.x.grab_key(Gdk.KEY_1 + i, 64, lambda t, i=i: self.activate_index(i, t))

    def scale_mult(self):
        """The fractional shell scale's factor in force (config._scale_mult): 1.0 at 100 / 200 %."""
        try:
            return float(self.bar.cfg.get("_scale_mult") or 1.0)
        except (TypeError, ValueError):
            return 1.0

    def icon_limit(self):
        """The largest icon an app button takes (logical px): a native size may be a little bigger
        than tasks.icon_size, never bigger than the button / the bar less 8 px."""
        try:
            return max(8, min(int(self.cfg["button_width"]), int(self.bar.cfg["height"])) - 8)
        except (KeyError, TypeError, ValueError):
            return None

    def _launcher_entry(self, _conn, _sender, _path, _iface, _signal, params):
        """An app's badge and progress: Update("application://<id>.desktop", {"count": x,
        "count-visible": b, "progress": 0..1, "progress-visible": b, "urgent": b, …})."""
        try:
            uri, props = params.unpack()
        except (TypeError, ValueError):
            return
        if not isinstance(uri, str) or not isinstance(props, dict):
            return
        did = uri.rsplit("/", 1)[-1]
        did = did[:-8] if did.endswith(".desktop") else did
        if not did or len(did) > 200:
            return
        clean = {}
        try:
            if "count" in props:
                clean["count"] = max(0, int(props["count"]))
            if "progress" in props:
                clean["progress"] = max(0.0, min(1.0, float(props["progress"])))
            for key in ("count-visible", "progress-visible", "urgent"):
                if key in props:
                    if not isinstance(props[key], bool):
                        raise ValueError
                    clean[key] = props[key]
            if STATE_KEY in props:                       # paused / error / unknown size
                if props[STATE_KEY] not in PROGRESS_STATES:
                    raise ValueError
                clean[STATE_KEY] = props[STATE_KEY]
        except (TypeError, ValueError):
            return                                       # nonsense: the whole message is ignored
        if isinstance(_sender, str) and _sender:
            clean["sender"] = _sender
        clean["at"] = time.monotonic()
        old = self.entries.get(did)
        e = self.entries.setdefault(did, {})
        if old is None and "count" in clean and "count-visible" not in clean:
            clean["count-visible"] = False
        if STATE_KEY not in clean:
            e.pop(STATE_KEY, None)                       # the state is the sender's: each message carries it
        if clean.get("progress-visible") is False:       # progress hidden: its value and kind go with it
            e.pop("progress", None)
            e.pop(STATE_KEY, None)
            clean.pop("progress", None)
            clean.pop(STATE_KEY, None)
        e.update(clean)
        if e.get("count-visible") and "count" in e:
            self.badges[did] = e["count"]
        else:
            self.badges.pop(did, None)
        if len(self.entries) > 200:                      # one program flooding: forget the oldest
            self.entries.pop(next(iter(self.entries)))
        for g in self.order:
            if g.app is not None and apps.strip_id(g.app.get_id() or "") == did:
                g.button.refresh_badge()
                g.button.refresh_progress()
                if clean.get("urgent"):
                    self.seen_alerts.difference_update(w.get_xid() for w in g.windows)
                g.button.refresh()

    # a sender that leaves the bus within this time of its last message is a one-shot one (`gdbus
    # emit`, a script): its progress stays. One that stayed longer was the app itself.
    ONE_SHOT_S = 1.0

    def _name_gone(self, _conn, _sender, _path, _iface, _signal, params):
        """A program that showed progress and stayed connected (an app, Master's download helper)
        left the bus (quit, crashed, killed): its progress goes with it, so nothing stays stuck on a
        button. A one-shot sender (`gdbus emit`, a script: gone within ONE_SHOT_S of its message)
        keeps it, unless it sent x-nfua-state (only a staying helper does). Badges stay."""
        try:
            name, _old, new = params.unpack()
        except (TypeError, ValueError):
            return
        if new or not name.startswith(":"):
            return
        for did, e in list(self.entries.items()):
            if e.get("sender") == name and e.get("progress-visible") and (
                    STATE_KEY in e or time.monotonic() - e.get("at", 0) > self.ONE_SHOT_S):
                e["progress-visible"] = False
                e.pop("progress", None)
                e.pop(STATE_KEY, None)
                for g in self.order:
                    if g.app is not None and apps.strip_id(g.app.get_id() or "") == did:
                        g.button.refresh_progress()

    def progress_state(self, g):
        """normal / paused / error of the app's launcher entry (the fill's colour)."""
        if g.app is not None and g.base == g.key:
            e = self.entries.get(apps.strip_id(g.app.get_id() or ""))
            if e and e.get("progress-visible"):
                st = e.get(STATE_KEY, "normal")
                return st if st in ("paused", "error") else "normal"
        return "normal"

    def urgent_for(self, g):
        e = self.entries.get(apps.strip_id(g.app.get_id() or "")) if g.app is not None and g.base == g.key else None
        return bool(e and e.get("urgent"))

    def progress_for(self, g):
        """(share 0..1 or None, indeterminate) of a group: the app's launcher entry (its own button
        only), else the first of its windows with XApp progress."""
        if g.app is not None and g.base == g.key:
            e = self.entries.get(apps.strip_id(g.app.get_id() or ""))
            if e and e.get("progress-visible") and e.get(STATE_KEY) == "indeterminate":
                return None, True                          # the size is not known: the moving block
            if e and e.get("progress-visible") and "progress" in e:
                return e["progress"], False
        for w in g.windows:
            v = self.xapp.get(w.get_xid())
            if v is not None and (v[0] is not None or v[1]):
                return v
        return None, False

    # ---- XApp progress (_NET_WM_XAPP_PROGRESS 0..100, _NET_WM_XAPP_PROGRESS_PULSE 1): Xapp / Cinnamon apps
    def _xapp_read(self, xid):
        prog = self.x.get_cardinals(xid, "_NET_WM_XAPP_PROGRESS") or []
        pulse = self.x.get_cardinals(xid, "_NET_WM_XAPP_PROGRESS_PULSE") or []
        p = max(0, min(100, int(prog[0]))) / 100.0 if prog else None
        state = (p, bool(pulse and pulse[0]))
        if state == (None, False):
            self.xapp.pop(xid, None)
        else:
            self.xapp[xid] = state

    def _xevent(self, ev):
        if ev.type == xutil.PROPERTY_NOTIFY and ev.xproperty.atom in self._xatoms:
            self._xprop(ev.xproperty.window, ev.xproperty.atom)

    def _xprop(self, xid, _atom):
        if xid not in self.by_xid:
            return
        self._xapp_read(xid)
        g = self.by_xid.get(xid)
        if g is not None:
            g.button.refresh_progress()

    def badge_for(self, g):
        if g.app is None or g.base != g.key:             # a window's own button carries no badge
            return None
        return self.badges.get(apps.strip_id(g.app.get_id() or ""))

    def shutdown(self):
        if self._xevent in self.x.listeners:
            self.x.listeners.remove(self._xevent)
        self._gdkprops.remove(self._xprop)
        if self._badge_sub is not None and self._bus is not None:
            self._bus.signal_unsubscribe(self._badge_sub)
            self._badge_sub = None
        if getattr(self, "_gone_sub", None) is not None and self._bus is not None:
            self._bus.signal_unsubscribe(self._gone_sub)
            self._gone_sub = None
        self.bar.disconnect(self._wheel_sig)
        for sid in self._sigs:
            self.screen.disconnect(sid)
        for w, ids in self.handlers.values():
            for sid in ids:
                w.disconnect(sid)
        self.handlers.clear()
        self.index.on_changed = None
        self.list.hide_now()                       # stops its timers, lets previewed windows go
        self._cancel_hover()
        if self._snap_timer:
            GLib.source_remove(self._snap_timer)
            self._snap_timer = 0
        for g in self.groups.values():
            if g.launching:
                GLib.source_remove(g.launching)
                g.launching = 0
        self.bar._wall_entries = self.wall.shutdown()
        self.thumbs.release()
        self.list.destroy()

    def state(self):
        from widgets import screen_rect
        return {
            "page": self.page, "pages": self.pages, "per_page": self.per_page,
            "migrated": getattr(self, "migrated", {}),
            "pager": {"rect": screen_rect(self.pager), "up": screen_rect(self.pager.up),
                      "down": screen_rect(self.pager.down),
                      "up_classes": sorted(self.pager.up.get_style_context().list_classes()),
                      "down_classes": sorted(self.pager.down.get_style_context().list_classes()),
                      "attention": self.pager.alert},
            "pager_last": bool(self.get_children()) and self.get_children()[-1] is self.pager,
            "buttons": [{"key": g.key, "name": g.name, "pinned": g.pinned, "page": i // self.per_page,
                         "classes": sorted(c for c in g.button.get_style_context().list_classes() if c != "cell"),
                         "rect": screen_rect(g.button),
                         "label": g.button.label.get_text() if g.button.label is not None and g.button.label.get_visible() else None,
                         "badge": g.button.badge.get_text() if g.button.badge is not None and g.button.badge.get_visible() else None,
                         "icon_px": g.button.image.get_pixel_size(), "optical": getattr(g.button, "optical", False),
                         "filled": getattr(g.button, "filled", False),
                         "icon_from": getattr(g.button, "icon_from", None),
                         "progress": g.button.progress,
                         "progress_kind": getattr(g.button, "progress_kind", None),
                         "pill": list(g.button.pill.get_size_request()) if g.button.pill is not None and g.button.pill.get_visible() else None,
                         "pill_rect": screen_rect(g.button.pill) if g.button.pill is not None and g.button.pill.get_visible() else None,
                         "tile_rect": screen_rect(g.button.box) if g.button.pill is not None else None,
                         "multi_stack": screen_rect(g.button.multi_stack) if getattr(g.button, "multi_stack", None) is not None and g.button.multi_stack.get_visible() else None,
                         "withdrawn": g.wall is not None and not g.windows,
                         "tooltip": g.button.get_tooltip_text(),
                         "wall_dot": screen_rect(g.button.wall_dot) if getattr(g.button, "wall_dot", None) is not None and g.button.wall_dot.get_visible() else None,
                         "wall": g.wall.to_dict() if g.wall is not None else None,
                         "windows": [{"xid": w.get_xid(), "title": w.get_name()} for w in g.windows]}
                        for i, g in enumerate(self.order)],
            "wall": self.wall.state(),
            "active": self.active_window.get_xid() if self.active_window else None,
            # the open jump list: every row's text ("-" = a line), then its file rows
            "jump_menu": [("-" if isinstance(it, Gtk.SeparatorMenuItem) else self._item_text(it))
                          for it in self.jump.get_children()] if self.jump is not None else None,
            # the file rows of the open jump list; "pin" = where a click (un)pins the file
            "jump": [{"kind": r["kind"], "name": r["name"], "uri": r["uri"], "rect": screen_rect(r["item"]),
                      "pin": (lambda q, z: [q[0] + q[2] - z, q[1], z, q[3]])(
                          screen_rect(r["item"]), self.PIN_ZONE * self.get_scale_factor())}
                     for r in self.jump_rows] if self.jump is not None else None,
            "list": {"visible": self.list.get_visible(), "group": self.list.group.key if self.list.group else None,
                     "rect": screen_rect(self.list),
                     "previews": self.list.previews,
                     "rows": [{"xid": xid, "title": r.label.get_text(), "rect": screen_rect(r),
                               "close": screen_rect(r.close), "thumb": r.thumb}
                              for xid, r in self.list.rows.items()]},
        }

    def _migrate_ids(self):
        """Renamed launchers (apps.new_id) in tasks.pinned and
        tasks.icon_fill take their new id, only once the new launcher is installed, in the same
        place; both written in one save. Returns {key: [(old, new)]} (empty: nothing to do)."""
        if self.bar.cfg.error:
            return {}
        done = {}
        values = {}
        for key in ("pinned", "icon_fill"):
            old = list(self.cfg.get(key) or [])
            new, pairs = [], []
            for name in old:
                n = apps.new_id(name) if isinstance(name, str) else None
                if n and self.index.lookup(n, exact=True) is not None:
                    pairs.append((name, n))
                    name = n
                if name not in new:
                    new.append(name)
            if pairs:
                values[key], done[key] = new, pairs
        if values:
            for key, v in values.items():
                self.cfg[key] = v
            self.bar.cfg.set_many_user("tasks", values)
            print("taskbar: renamed launchers: %s" % ", ".join("%s -> %s" % p for ps in done.values() for p in ps), flush=True)
        return {k: [list(p) for p in v] for k, v in done.items()}

    # ---- size: never ask for more than the bar has; shrink buttons when it gets crowded
    def thick(self):
        """Across the bar: its height, or its width on a side."""
        return self.bar.thickness()

    def do_get_preferred_width(self):
        if self.vertical:
            return self.thick(), self.thick()
        return 0, sum(self._wants()) + len(self.order) * self.cfg["gap"]

    def do_get_preferred_height(self):
        if self.vertical:
            return 0, sum(self._wants()) + len(self.order) * self.cfg["gap"]
        h = self.thick()
        return h, h

    def along(self, event):
        """The pointer's place along the bar (x on a horizontal bar, y on a vertical one)."""
        return event.y_root if self.vertical else event.x_root

    def _allocated(self, _w, alloc):
        length = alloc.height if self.vertical else alloc.width
        if length != self._width:
            self._width = length           # the room along the bar
            self._check_combine()
            self.relayout()
        elif self._compact and not self._drag and self.rows == 1:
            widths, _gap, per, _pages = self._layout()          # the room changed elsewhere on the bar
            first = self.page * per
            if widths[first:first + len(self.slots)] != [s_[1] for s_ in self.slots]:
                GLib.idle_add(lambda: self.relayout() and False)

    def _wants(self):
        """The length each button would like along the bar: labelled (a window's button, labels on)
        or plain. Stacked on a side, every button is one row high."""
        if self.vertical:
            return [self.bar.cfg["height"]] * len(self.order)
        bw, lw = self.cfg["button_width"], self.cfg.get("label_width", 168)
        return [lw if self.labels and (g.windows or g.wall is not None) else bw for g in self.order]

    def _room(self):
        """The length the strip may use along the bar. The classic look: its own allocation (it
        stretches). The modern look: the strip is only as long as its buttons, so its allocation
        is not the room (user, 2026-11-20: buttons squeezed to it overlapped and stayed so): the
        bar's length less every other part's (the centring spacers are free room)."""
        if not self._compact or self.bar.box is None:
            return self._width
        box = self.bar.box
        total = box.get_allocated_height() if self.vertical else box.get_allocated_width()
        if total <= 1:
            return self._width
        spacers = set(self.bar._spacers or ())
        if getattr(self.bar, "_trail", None) is not None:
            spacers.add(self.bar._trail)
        used = 0
        for ch in box.get_children():
            if ch is self or ch in spacers or not ch.get_visible():
                continue
            used += ch.get_allocated_height() if self.vertical else ch.get_allocated_width()
        return max(self._width, total - used)

    def _layout(self):
        """(widths of all buttons, gap, buttons per page, pages). Crowded: labelled buttons narrow
        first, then every button shrinks down to icon + 4 px (the modern look: never below its
        tile), then pages."""
        bw, gap, n = self.cfg["button_width"], self.cfg["gap"], len(self.order)
        wants = self._wants()
        room = self._room()
        if self.rows > 1:              # several rows: every button the same width, row after row, then pages
            w = max(wants) if wants else bw
            self.per_row = max(1, (self._width + gap) // (w + gap)) if self._width else max(1, n)
            per = self.per_row * self.rows
            if n > per:
                self.per_row = max(1, (self._width - PAGER_WIDTH + gap) // (w + gap))
                per = self.per_row * self.rows
            return [w] * n, gap, per, max(1, -(-n // per))
        if not n or not room or sum(wants) + n * gap <= room:
            return wants, gap, max(1, n), 1
        labelled = sum(1 for w in wants if w > bw)
        if labelled:
            lw = (room - n * gap - (n - labelled) * bw) // labelled
            if lw >= bw:
                return [lw if w > bw else bw for w in wants], gap, n, 1
        low = self.cfg["icon_size"] + 4
        if self.w11:                       # a modern button holds its rounded tile: never narrower
            low = max(low, int(__import__("widgets").BAR.get("tile") or 40) + 4)
        fit = room // n - gap
        if fit >= low:
            return [fit] * n, gap, n, 1
        # pages: as many buttons as fit in front of the pager in the length the strip really has (its
        # allocation; the free room of the modern look's centred row can be more than it got), so the
        # last button is never cut off and the pager keeps its own slot
        real = min(room, self._width) if self._width > 1 else room
        per = max(1, (real - PAGER_WIDTH) // (low + gap))
        return [low] * n, gap, per, -(-n // per)

    def relayout(self):
        widths, gap, per, pages = self._layout()
        h = self.thick()
        if (per, pages) != (self.per_page, self.pages) and self.list.get_visible():
            self.list.hide_now()
        self.per_page, self.pages = per, pages
        self.page = max(0, min(self.page, pages - 1))
        first = self.page * per
        x, self.slots = gap // 2, []
        row_h = self.bar.cfg["height"]
        for i, g in enumerate(self.order):
            b, bw = g.button, widths[i]
            if self.rows > 1:                      # row after row
                k = i - first
                if 0 <= k < per:
                    r, c = divmod(k, self.per_row)
                    x = c * (bw + gap) + gap // 2
                    b.set_size_request(bw, row_h)
                    if b.get_visible() is not True:
                        b.set_visible(True)
                    self.slots.append((x, bw, r * row_h))
                    if not (self._drag and self._drag[0] is b):
                        self.move(b, x, r * row_h)
                    b.refresh_label(bw)
                elif not (self._drag and self._drag[0] is b) and b.get_visible():
                    b.set_visible(False)
                continue
            b.set_size_request(*((h, bw) if self.vertical else (bw, h)))
            on_page = first <= i < first + per
            dragged = bool(self._drag and self._drag[0] is b)
            on = dragged or on_page
            if b.get_visible() != on:
                b.set_visible(on)
            if on_page:
                self.slots.append((x, bw))
                if not dragged:
                    self.move(b, *((0, x) if self.vertical else (x, 0)))
                b.refresh_label(h if self.vertical else bw)
                if b.progress is not None:
                    b.refresh_progress()
                x += bw + gap
        if pages > 1:
            if self.vertical:
                self.pager.set_size_request(h, PAGER_WIDTH)
                self.move(self.pager, 0, self._width - PAGER_WIDTH)
            else:
                self.pager.set_size_request(PAGER_WIDTH, h)
                self.move(self.pager, self._width - PAGER_WIDTH, 0)
            kids = self.get_children()
            if kids and kids[-1] is not self.pager:    # drawn last: no button (one being dragged) paints over it
                x0 = self.child_get_property(self.pager, "x")
                y0 = self.child_get_property(self.pager, "y")
                self.remove(self.pager)
                self.put(self.pager, x0, y0)
        if self.pager.get_visible() != (pages > 1):
            self.pager.set_visible(pages > 1)
        self.update_pager()

    def _slot_at(self, x, pitch=None, y=0):
        """Index on the page of the slot that a button whose left edge is at x lands in (drag), or,
        without pitch, where something dropped at x goes. Several rows: y picks the row."""
        gap = self.cfg["gap"]
        if self.rows > 1:
            row_h = self.bar.cfg["height"]
            r = max(0, min(self.rows - 1, int(y // max(1, row_h))))
            w = self.slots[0][1] if self.slots else self.cfg["button_width"]
            c = int((x + (pitch or 0) / 2.0) // (w + gap)) if pitch else int((x + (w + gap) / 2.0) // (w + gap))
            return r * self.per_row + max(0, min(self.per_row - (0 if pitch is None else 1), c))
        if pitch is None:
            return sum(1 for sx, sw in self.slots if sx + sw / 2.0 < x)
        c = x + pitch / 2.0
        return sum(1 for sx, _sw in self.slots[1:] if sx - gap // 2 <= c)

    def _pointer_cross(self):
        """The pointer's place across the strip (y within it on a horizontal bar), logical px."""
        _px, py, _m = self.bar.x.pointer()
        return py / max(1, self.get_scale_factor()) - root_rect(self)[1]

    # ---- combine taskbar buttons
    def _check_combine(self):
        """"When taskbar is full": a button per window while they fit with their labels, else one per
        app. Decided from the counts (not from the buttons shown), so it never flips back and forth."""
        if self.combine != "when_full" or self._regrouping:
            return
        bw, lw, gap = self.cfg["button_width"], self.cfg.get("label_width", 168), self.cfg["gap"]
        if self.vertical:                  # stacked: every button is one row, labelled or not
            bw = lw = self.bar.cfg["height"]
        empty = sum(1 for g in self.order if g.pinned and not g.windows)
        need = len(self.by_xid) * (lw + gap) + empty * (bw + gap)
        want = not self._width or need <= self._width
        if want != self.separate:
            self.separate = want
            self._regroup()

    def _regroup(self):
        """Every window placed again under the current combine mode (pins keep their places)."""
        self._regrouping = True
        try:
            wins = [w for g in list(self.order) for w in g.windows]
            for g in list(self.order):
                for w in list(g.windows):
                    self._remove(w)
            for w in wins:
                self._place(w)
        finally:
            self._regrouping = False
        self.relayout()

    # ---- pages
    def update_pager(self):
        """Arrow states, and the flash for an alert on a page that is not shown."""
        pager = getattr(self, "pager", None)
        if pager is None:
            return
        pager.up.set_class("off", self.page <= 0)
        pager.down.set_class("off", self.page >= self.pages - 1)
        first = self.page * self.per_page
        away = any(g.button is not None and g.button.has_class("attention")
                   for i, g in enumerate(self.order) if not first <= i < first + self.per_page)
        pager.set_alert(self.pages > 1 and away, self.cfg["attention_flashes"])

    def show_page(self, page):
        page = max(0, min(int(page), self.pages - 1))
        if page == self.page or self._drag:
            return False
        self._cancel_hover()
        self.list.hide_now()
        self.page = page
        self.relayout()
        return True

    def turn(self, by):
        """Pager arrows and the wheel: one page back or on (no wrap)."""
        return self.show_page(self.page + by)

    def show_group(self, g):
        if g in self.order:
            self.show_page(self.order.index(g) // self.per_page)

    def _bar_wheel(self, _w, ev):
        d = ev.direction
        if d == Gdk.ScrollDirection.SMOOTH:
            ok, _dx, dy = ev.get_scroll_deltas()
            if not ok or dy == 0:
                return False
            d = Gdk.ScrollDirection.UP if dy < 0 else Gdk.ScrollDirection.DOWN
        if d in (Gdk.ScrollDirection.UP, Gdk.ScrollDirection.DOWN):
            self.turn(-1 if d == Gdk.ScrollDirection.UP else 1)
        return True

    # ---- groups
    def _group(self, key, app, at=None, base=None):
        g = self.groups.get(key)
        if g is None:
            g = self.groups[key] = Group(key, app, base)
            g.button = TaskButton(self, g)
            self.put(g.button, 0, 0)
            g.button.show_all()
            g.button.set_no_show_all(True)             # relayout hides the buttons of other pages
            if at is None or at > len(self.order):
                self.order.append(g)
            else:
                self.order.insert(at, g)
            g.button.refresh_icon()
            g.button.refresh()
            g.button.refresh_badge()
            g.button.refresh_progress()
            self.queue_resize()
            self.relayout()
        return g

    def _drop_group(self, g):
        if g.windows or g.pinned or g.wall is not None:
            return
        if self.list.group is g:
            self.list.hide_now()
        self.groups.pop(g.key, None)
        if g in self.order:
            self.order.remove(g)
        if g.launching:
            GLib.source_remove(g.launching)
            g.launching = 0
        if self._drag and self._drag[0] is g.button:       # its button was being dragged: no release
            self._drag = None                              # will come, hover lists must not stay off
        g.button.destroy()
        self.queue_resize()
        self.relayout()

    def _wanted(self, w):
        if w.is_skip_tasklist():
            return False
        if w.get_window_type() in (Wnck.WindowType.DESKTOP, Wnck.WindowType.DOCK,
                                   Wnck.WindowType.SPLASHSCREEN, Wnck.WindowType.MENU,
                                   Wnck.WindowType.TOOLBAR):
            return False
        if self.cfg["this_workspace_only"]:
            ws = self.screen.get_active_workspace()
            if ws is not None and not (w.is_pinned() or w.is_on_workspace(ws)):
                return False
        return True

    def _track(self, w):
        xid = w.get_xid()
        if xid not in self.handlers and self.cfg.get("progress", True):
            if not self._xapp_gdk:                       # (no GDK filter: the old way, own connection)
                self.x.watch_properties(xid)
            self._xapp_read(xid)                         # XApp progress; changes come as PropertyNotify
        if xid not in self.handlers:
            self.handlers[xid] = (w, [
                w.connect("state-changed", self._state_changed),
                w.connect("class-changed", lambda w: self._place(w)),
                w.connect("icon-changed", self._icon_changed),
                w.connect("name-changed", self._name_changed),
                w.connect("workspace-changed", lambda w: self._place(w)),
            ])
        self._place(w)

    def _untrack(self, w):
        xid = w.get_xid()
        grp = self.by_xid.get(xid)
        was_tracked = grp is not None
        order_hint = self.order.index(grp) if grp in self.order else None
        self.xapp.pop(xid, None)
        ent = self.handlers.pop(xid, None)
        if ent:
            for sid in ent[1]:
                ent[0].disconnect(sid)
        self._remove(w)
        if was_tracked:
            self.wall.on_window_closed(w, grp, order_hint=order_hint)
        else:
            self.wall.snapshots.pop(xid, None)

    def _snapshot_active(self):
        """Keep a picture of the window in front, for its preview once it is minimized."""
        self._snap_timer = 0
        a = self.active_window
        if (a is not None and a.get_xid() in self.by_xid and not a.is_fullscreen()
                and not self.list.get_visible() and not gameactive.is_game_in_front()):
            s = self.get_scale_factor()
            self.thumbs.capture(a.get_xid(), self.cfg["preview_width"] * s, self.cfg["preview_height"] * s)
        return False

    def _remove(self, w):
        self.thumbs.forget(w.get_xid())
        self.seen_alerts.discard(w.get_xid())
        g = self.by_xid.pop(w.get_xid(), None)
        if g is None:
            return
        if w in g.windows:
            g.windows.remove(w)
        if g.last_active is w:
            g.last_active = None
        if self.list.group is g:
            self.list.rebuild()
        if not g.windows and g.key == g.base and not self._regrouping:
            # the app's first button lost its window: the next window of the app moves into it
            other = next((x for x in self.order if x.base == g.key and x is not g and x.windows), None)
            if other is not None:
                for ow in list(other.windows):
                    other.windows.remove(ow)
                    g.windows.append(ow)
                    self.by_xid[ow.get_xid()] = g
                self._drop_group(other)
        if g.windows or g.pinned:
            if not g.app:
                g.button.refresh_icon()
            g.button.refresh()
            if self.labels and not g.windows:
                self.relayout()                        # back to a plain button: narrower
        else:
            self._drop_group(g)
        self._check_combine()

    def _place(self, w):
        xid = w.get_xid()
        if not self._wanted(w):
            self._remove(w)
            return
        hint = self.x.get_text(xid, "_KDE_NET_WM_DESKTOP_FILE") or self.x.get_text(xid, "_GTK_APPLICATION_ID")
        key, app = self.index.match(w.get_class_group_name(), w.get_class_instance_name(), hint)
        old = self.by_xid.get(xid)
        if old is not None and old.base == key:
            old.button.refresh()
            return
        at = None
        if old is not None:
            if old in self.order and not old.pinned and len(old.windows) == 1:
                at = self.order.index(old)             # the new button takes the old one's place
            self._remove(w)
        # Taskbar Wall (R25): if this newly mapped window matches an active wall placeholder,
        # promote it seamlessly back to the live button with zero duplicates.
        wall_entry = self.wall.match_active_for_window(key, w)
        if wall_entry is not None:
            self.wall.clear_active(wall_entry)
            wg = self.groups.get(wall_entry.group_key)
            if wg is None:
                wg = next((x for x in self.order if x.wall is wall_entry), None)
            if wg is not None and wg.wall is wall_entry:
                wg.wall = None
                if wg.key != key and not wg.windows:
                    if not wg.pinned and wg in self.order:
                        if at is None:
                            at = self.order.index(wg)
                        self._drop_group(wg)
                    else:
                        wg.button.refresh_icon()
                        wg.button.refresh()
                elif wg.key == key:
                    wg.button.refresh()
        base = self.groups.get(key)
        if self.separate and base is not None and base.windows:
            # a button of its own ("never combine"), right after the app's other buttons
            at = max(i for i, x in enumerate(self.order) if x.base == key) + 1
            g = self._group("%s#%d" % (key, xid), app, at, base=key)
        else:
            g = self._group(key, app, at)
        g.windows.append(w)
        self.by_xid[xid] = g
        self.wall.note_window(w, g)
        if self.labels and len(g.windows) == 1:
            self.relayout()                            # a labelled button now: wider
        if g.launching:
            GLib.source_remove(g.launching)
            g.launching = 0
        if not g.app and len(g.windows) == 1:
            g.button.refresh_icon()
        g.button.refresh()
        if self.list.group is g:
            self.list.rebuild()
        self._check_combine()

    def _replace_all(self):
        if self.cfg["this_workspace_only"]:
            for w, _ids in list(self.handlers.values()):
                self._place(w)

    def _apps_changed(self):
        """Launchers were installed or removed: windows may now match a different app."""
        for w, _ids in list(self.handlers.values()):
            self._place(w)

    def _state_changed(self, w, changed, _new):
        if changed & Wnck.WindowState.SKIP_TASKLIST:
            self._place(w)
            return
        g = self.by_xid.get(w.get_xid())
        if changed & ATTENTION and not w.needs_attention():
            self.seen_alerts.discard(w.get_xid())
        if g is not None and changed & (ATTENTION | Wnck.WindowState.MINIMIZED):
            g.button.refresh()

    def _icon_changed(self, w):
        g = self.by_xid.get(w.get_xid())
        if g is not None:
            self.wall.note_window(w, g, capture_icon=True)
            if not g.app and g.windows and g.windows[0] is w:
                g.button.refresh_icon()
            if self.list.group is g:
                self.list.rebuild()

    def _name_changed(self, w):
        g = self.by_xid.get(w.get_xid())
        if g is not None:
            self.wall.update_title(w, g)
        if g is not None and self.list.group is g:
            self.list.rename(w)
        if g is not None and self.labels and g.windows and g.windows[0] is w:
            g.button.refresh_label()

    def _active_changed(self):
        a = self.screen.get_active_window()
        self.active_window = a
        g = self.by_xid.get(a.get_xid()) if a is not None else None
        if g is not None:
            g.last_active = a
            if a.needs_attention():          # some apps leave their urgency flag set after a look
                self.seen_alerts.add(a.get_xid())
                g.button.refresh()
            self.show_group(g)               # activated by other means (Alt+Tab, a click): show its page
        if self._snap_timer:
            GLib.source_remove(self._snap_timer)
            self._snap_timer = 0
        for grp in self.order:
            grp.button.set_class("active", grp is g)
            if grp.button.pill is not None:
                grp.button.refresh()
        self.list.mark_active()

    # ---- actions
    def launch(self, g, time, uris=None, action=None):
        if g.app:
            ctx = self.get_display().get_app_launch_context()
            ctx.set_timestamp(time)
            ok = apps.launch(g.app, uris, ctx, action)
        elif g.windows:                                   # no launcher known: run the same program again
            ok = self._respawn(g.windows[0])
        else:
            ok = False
        if ok and not g.windows:
            if g.launching:
                GLib.source_remove(g.launching)

            def done():
                g.launching = 0
                if g.button:
                    g.button.refresh()
                return False
            g.launching = GLib.timeout_add(self.cfg["launch_feedback_ms"], done)
            g.button.refresh()
        return ok

    @staticmethod
    def _respawn(w):
        pid = w.get_pid()
        try:
            with open("/proc/%d/cmdline" % pid, "rb") as f:
                argv = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
            cwd = os.readlink("/proc/%d/cwd" % pid)
        except OSError:
            return False
        return bool(argv) and apps.spawn(argv, cwd)

    def activate_window(self, w, time, toggle=True):
        if toggle and w.is_active() and not w.is_minimized():
            if self.cfg["previews"] and not w.is_fullscreen() and not gameactive.is_game_in_front():
                s = self.get_scale_factor()
                self.thumbs.capture(w.get_xid(), self.cfg["preview_width"] * s, self.cfg["preview_height"] * s)
            w.minimize()
            return
        ws = w.get_workspace()
        if ws is not None and ws is not self.screen.get_active_workspace():
            ws.activate(time)
        w.activate(time)

    def activate_group(self, g, time):
        if len(g.windows) == 1:
            self.activate_window(g.windows[0], time)
            return
        how = self.cfg["group_click"]
        if how == "cycle":
            self.cycle(g, time)
        elif how == "last":
            self.activate_window(g.recent(), time)
        else:
            self.list.toggle_for(g, g.button)

    def cycle(self, g, time):
        if not g.windows:
            return
        if self.active_window in g.windows:
            i = (g.windows.index(self.active_window) + 1) % len(g.windows)
            self.activate_window(g.windows[i], time, toggle=False)
        else:
            self.activate_window(g.recent(), time, toggle=False)

    def activate_index(self, i, time):
        """Win+number."""
        self.bar.autohide.reveal("winkey")
        if i < len(self.order):
            g = self.order[i]
            self.show_group(g)
            if not g.windows:
                if g.wall is not None:
                    self.wall_bring_to_front(g, time)
                else:
                    self.launch(g, time)
            elif len(g.windows) == 1:
                self.activate_window(g.windows[0], time)
            else:
                self.cycle(g, time)

    # ---- Taskbar Wall (R25): vanished windows whose process is still alive
    def tray_owners(self):
        tray = self.bar.parts.get("tray")
        if tray is not None and hasattr(tray, "live_owners"):
            return tray.live_owners()
        return []

    def wall_pin(self, entry):
        """Pin a Taskbar Wall entry onto the strip (reusing its pinned group if one exists)."""
        g = self.groups.get(entry.group_key)
        if g is None and entry.group_base != entry.group_key:
            base = self.groups.get(entry.group_base)
            if base is not None and not base.windows and base.wall is None:
                old_key = entry.group_key
                g = base
                entry.group_key = base.key
                if old_key in self.wall.active:
                    self.wall.active.pop(old_key, None)
                    self.wall.active[entry.group_key] = entry
        if g is not None:
            if g.windows:
                self.wall.clear_active(entry)
                return
            g.wall = entry
            if g.app is None and entry.app is not None:
                g.app = entry.app
        else:
            g = self._group(entry.group_key, entry.app, at=entry.order_hint, base=entry.group_base)
            g.wall = entry
        g.button.refresh_icon()
        g.button.refresh()
        self.relayout()

    def wall_unpin(self, entry):
        """Remove a Taskbar Wall entry once its process exits or owns a live tray icon."""
        g = self.groups.get(entry.group_key)
        if g is None:
            g = next((x for x in self.order if x.wall is entry), None)
        if g is None:
            return
        g.wall = None
        if g.windows or g.pinned:
            g.button.refresh_icon()
            g.button.refresh()
            self.relayout()
        else:
            self._drop_group(g)

    def wall_bring_to_front(self, g, timestamp=0):
        if g.wall is None:
            return False
        return self.wall.bring_to_front(g.wall, timestamp)

    def wall_force_close(self, g):
        if g.wall is None:
            return False
        return self.wall.force_close(g.wall)

    def _make_launcher(self, g):
        """Pin a program that has no launcher: write one from the running program."""
        w = g.windows[0] if g.windows else None
        if w is None:
            return False
        pid = w.get_pid()
        try:
            with open("/proc/%d/cmdline" % pid, "rb") as f:
                argv = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
            cwd = os.readlink("/proc/%d/cwd" % pid)
        except OSError:
            return False
        if not argv:
            return False
        cls, inst = w.get_class_group_name() or "", w.get_class_instance_name() or ""
        match_on = inst if g.key.count(":") == 2 else (cls or inst)      # browser app windows match by instance
        icon = w.get_icon() if not w.get_icon_is_fallback() else None
        app = apps.write_launcher(g.name, argv, cwd, match_on, icon)
        if app is None:
            return False
        self.index.add(app, match_on)
        self.groups.pop(g.key, None)
        g.app, g.key = app, apps.app_key(app)
        self.groups[g.key] = g
        g.button.refresh_icon()
        return True

    def pin_named(self, name):
        """Pin by launcher id or .desktop path (`nfua-taskbar --pin NAME`, the start menu)."""
        app = self.index.lookup(name, strict=True)
        if app is None:
            return False
        did = app.get_id()
        app = (self.index.lookup(did) if did else None) or app
        g = self._group(apps.app_key(app), app)
        if not g.pinned:
            self.set_pinned(g, True)
        return True

    def unpin_named(self, name):
        want = apps.strip_id(os.path.basename(name)).lower()
        for g in list(self.order):
            if g.pinned and (g.pin_id() or "").lower() in (want, name.lower()):
                self.set_pinned(g, False)
                return True
        if name in self.missing_pins:
            self.missing_pins.remove(name)
            self.save_pins()
            return True
        return False

    def set_pinned(self, g, pinned, at=None):
        if g.base != g.key:                                # a window's own button: the app's pin is meant
            g = self.groups.get(g.base) or g
        if pinned and not g.app and not self._make_launcher(g):
            return
        if not pinned and apps.is_generated(g.app):        # our own launcher: goes away with the pin
            app, wins = g.app, list(g.windows)
            g.pinned = False
            apps.remove_launcher(app)
            self.index.forget(app)
            self.save_pins()
            if wins:                                       # back to a plain "window without launcher" button
                w = wins[0]
                key, _none = self.index.match(w.get_class_group_name(), w.get_class_instance_name(), "")
                self.groups.pop(g.key, None)
                g.app, g.key = None, key
                self.groups[key] = g
                g.button.refresh_icon()
                g.button.refresh()
            else:
                self._drop_group(g)
            self.relayout()
            return
        g.pinned = pinned
        if at is not None and g in self.order:
            self.order.remove(g)
            self.order.insert(min(at, len(self.order)), g)
        g.button.refresh()
        self.save_pins()
        if not pinned:
            self._drop_group(g)
        self.relayout()

    def save_pins(self):
        pins = [g.pin_id() for g in self.order if g.pinned and g.pin_id()]
        pins += [m for m in self.missing_pins if m not in pins]
        self.cfg["pinned"] = pins
        if not self.bar.cfg.error:
            self.bar.cfg.set_user("tasks", "pinned", pins)

    def dropped(self, uris, group=None, at=None):
        """Things dropped on a button or the free strip. Launchers get pinned; files open."""
        files = [Gio.File.new_for_uri(u) for u in uris]
        desktop = [f.get_path() for f in files if f.get_path() and f.get_path().endswith(".desktop")]
        if desktop:
            if at is None:
                at = self.order.index(group) + 1 if group in self.order else len(self.order)
            for path in desktop:
                app = self.index.lookup(path)
                if app is None:
                    continue
                did = app.get_id()
                real = self.index.lookup(did) if did else None      # prefer the installed id
                app = real or app
                g = self._group(apps.app_key(app), app, at)
                self.set_pinned(g, True, at)
                self.show_group(g)
                at += 1
            return True
        if group is not None and group.app and uris and self.cfg["drop_files"] == "open":
            return self.launch(group, Gtk.get_current_event_time(), uris=uris)
        return False

    def _strip_drag_motion(self, _w, context, _x, _y, time):
        names = [t.name() for t in context.list_targets()]
        ok = any(t in names for t in URI_TARGETS)
        Gdk.drag_status(context, Gdk.DragAction.LINK if ok else Gdk.DragAction(0), time)
        return True

    def _strip_drag_drop(self, _w, context, _x, _y, time):
        names = [t.name() for t in context.list_targets()]
        target = next((t for t in URI_TARGETS if t in names), None)
        if not target:
            return False
        self.drag_get_data(context, Gdk.Atom.intern(target, False), time)
        return True

    def _strip_drag_data(self, _w, context, x, y, data, _info, time):
        x, y = (y, x) if self.vertical else (x, y)
        at = max(0, min(len(self.order), self.page * self.per_page + self._slot_at(x, y=y)))
        Gtk.drag_finish(context, self.dropped(data.get_uris() or [], None, at), False, time)

    # ---- drag a button to reorder
    def _origin_x(self):
        return root_rect(self)[1 if self.vertical else 0]

    def drag_begin(self, button, press_x_root):
        self._cancel_hover()
        self.list.hide_now()
        i = self.order.index(button.group) - self.page * self.per_page
        slot_x = self.slots[i][0] if 0 <= i < len(self.slots) else 0
        self._drag = (button, press_x_root - self._origin_x() - slot_x)
        button.set_class("dragging", True)
        win = button.get_window()
        if win is not None:
            win.raise_()

    def drag_move(self, button, x_root):
        if not self._drag:
            return
        gap = self.cfg["gap"]
        size = button.get_allocated_height() if self.vertical else button.get_allocated_width()
        pitch = size + gap
        first = self.page * self.per_page                  # a drag stays on its page
        n = max(1, min(self.per_page, len(self.order) - first, len(self.slots)))
        x = int(x_root - self._origin_x() - self._drag[1])
        if self.rows > 1:                              # several rows: the pointer's row and column
            row_h = self.bar.cfg["height"]
            y = self._pointer_cross()
            r = max(0, min(self.rows - 1, int(y // row_h)))
            x = max(gap // 2, min(x, (self.per_row - 1) * pitch + gap // 2))
            self.move(button, x, r * row_h)
            target = first + max(0, min(n - 1, self._slot_at(x, pitch, y)))
        else:
            last = self.slots[n - 1][0] + self.slots[n - 1][1] - size if self.slots else gap // 2
            x = max(gap // 2, min(x, last))
            self.move(button, *((0, x) if self.vertical else (x, 0)))
            target = first + max(0, min(n - 1, self._slot_at(x, pitch)))
        cur = self.order.index(button.group)
        if target != cur:
            self.order.insert(target, self.order.pop(cur))
            self.relayout()

    def drag_end(self, button):
        self._drag = None
        button.set_class("dragging", False)
        self.relayout()
        if any(g.pinned for g in self.order):
            self.save_pins()

    # ---- hover window list
    def button_hover(self, button, inside):
        self._cancel_hover()
        if not self.cfg["hover_list"] or self._drag:
            return
        if not inside:
            self.list.leave_soon()
            return
        self.list.stay()
        g = button.group
        if not g.windows:
            self.list.leave_soon()
            return
        if self.list.get_visible():
            if self.list.group is not g and not self.list.sticky:
                self._switch_timer = GLib.timeout_add(180, self._switch_fire, g, button)
            return
        self._hover_timer = GLib.timeout_add(self.cfg["hover_delay_ms"], self._hover_fire, button)

    def _switch_fire(self, g, button):
        self._switch_timer = 0
        if not (g in self.order and bool(g.windows) and button.get_mapped()):
            self.list.leave_soon()
        elif not Flyout.current and self.list.get_visible() \
                and self.list.group is not g and not self.list.sticky:
            self.list.show_for(g, button)
        return False

    def _hover_fire(self, button):
        self._hover_timer = 0
        if button.group.windows and button.get_mapped() and not Flyout.current and not self.list.get_visible():
            self.list.show_for(button.group, button)
        return False

    def _cancel_switch(self):
        if self._switch_timer:
            GLib.source_remove(self._switch_timer)
            self._switch_timer = 0

    def _cancel_hover(self):
        if self._hover_timer:
            GLib.source_remove(self._hover_timer)
            self._hover_timer = 0
        self._cancel_switch()

    # ---- right-click menu (jump list)
    def jump_menu(self, g, button, event):
        self._cancel_hover()
        self.list.hide_now()
        menu = Gtk.Menu()
        menu.set_reserve_toggle_size(False)      # no empty gutter left of the icons
        actions = g.app.list_actions() if g.app else []
        # extra entries from the config ("tasks" > "jump"): {app id: [[label, command], ...]}
        extra = []
        try:
            jumps = self.cfg.get("jump") or {}
            key = g.pin_id() or g.key
            rows_ = jumps.get(key)
            for other in ([] if rows_ else sorted(apps.aliases(key.split(":", 1)[-1]))):
                rows_ = jumps.get(other)               # a renamed app: its rows under the other name
                if rows_:
                    break
            for row in rows_ or []:
                if len(row) == 2 and all(isinstance(v, str) and v for v in row):
                    extra.append(row)
        except (TypeError, AttributeError):
            extra = []
        def heading(text):
            head = Gtk.MenuItem(label=text)
            head.set_sensitive(False)
            head.get_style_context().add_class("heading")
            menu.append(head)
        # files pinned to this list, then the ones the app opened lately
        self.jump_rows = []
        pinned, recent = self._jump_files(g)
        for title, files, is_pinned in (("Pinned", pinned, True), ("Recent", recent, False)):
            if files:
                heading(title)
            for f in files:
                item = self._file_item(g, button, f, is_pinned)
                menu.append(item)
                self.jump_rows.append({"kind": "pinned" if is_pinned else "recent", "name": f["name"],
                                       "uri": f["uri"], "item": item})
        if pinned or recent:
            menu.connect("button-release-event", self._jump_released, g, button)
        if actions or extra:
            heading("Tasks")
            for a in actions:
                menu.append(menu_item(g.app.get_action_name(a),
                                      lambda a=a: self.launch(g, Gtk.get_current_event_time(), action=a),
                                      indent=True))
            for label, command in extra[:12]:
                menu.append(menu_item(label[:80], lambda c=command: apps.spawn(c), indent=True))
            menu.append(Gtk.SeparatorMenuItem())
        elif pinned or recent:
            menu.append(Gtk.SeparatorMenuItem())
        if not g.windows and g.wall is not None:
            menu.append(menu_item("Bring to front",
                                  lambda: self.wall_bring_to_front(g, Gtk.get_current_event_time()),
                                  indent=True))
            menu.append(menu_item("Force close",
                                  lambda: self.wall_force_close(g),
                                  look.icon(ICONS + "/close.png")))
            if g.pinned or g.app:
                menu.append(Gtk.SeparatorMenuItem())
        if g.app or g.windows:
            icon = g.app.get_icon() if g.app and g.app.get_icon() else \
                g.windows[0].get_mini_icon() if g.windows else None
            menu.append(menu_item(g.name, lambda: self.launch(g, Gtk.get_current_event_time()), icon, indent=True))
        if g.pinned:
            menu.append(menu_item("Unpin from taskbar", lambda: self.set_pinned(g, False), look.icon(ICONS + "/unpin.png")))
        elif g.app or g.windows:
            menu.append(menu_item("Pin to taskbar", lambda: self.set_pinned(g, True), look.icon(ICONS + "/pin.png")))
        if g.windows:
            wins = list(g.windows)
            label = "Close window" if len(wins) == 1 else "Close all windows"

            def close_all():
                t = Gtk.get_current_event_time()
                for w in wins:
                    w.close(t)
            menu.append(menu_item(label, close_all, look.icon(ICONS + "/close.png")))
        self.jump = menu
        menu.connect("deactivate", self._jump_closed)
        popup_menu(menu, button, event)

    @staticmethod
    def _item_text(item):
        if isinstance(item.get_child(), Gtk.Label):
            return item.get_child().get_text()
        for c in (item.get_child().get_children() if isinstance(item.get_child(), Gtk.Container) else []):
            if isinstance(c, Gtk.Label):
                return c.get_text()
        return None

    def _jump_closed(self, menu):
        if self.jump is menu:
            self.jump, self.jump_rows = None, []

    def _jump_key(self, g):
        return g.pin_id() or g.key

    def _jump_pins(self, g):
        store = self.cfg.get("jump_pinned")
        return jump.clean_pins(store.get(self._jump_key(g)) if isinstance(store, dict) else None)

    def _jump_files(self, g):
        """([pinned files], [recent files]) of a group's application; read when the list opens."""
        limit = self.cfg.get("jump_recent", 10)
        limit = limit if isinstance(limit, int) and not isinstance(limit, bool) and 0 <= limit <= 30 else 10
        pins = self._jump_pins(g)
        pinned = [e for e in (jump.entry(u) for u in pins) if e]
        if not g.app or not limit:
            return pinned, []
        try:
            names = [apps.strip_id(g.app.get_id() or ""), g.app.get_name(), g.pin_id()]
            exe = g.app.get_executable() or ""
            types = list(g.app.get_supported_types() or [])
            if "WebBrowser" in (g.app.get_categories() or ""):
                types = []                    # a browser "supports" every picture and page
            return pinned, jump.recent(names, exe, types, limit, skip=pins)
        except Exception as e:                # a broken list must not cost the menu
            print("nfua-taskbar: recent files: %s" % e, flush=True)
            return pinned, []

    def _file_item(self, g, button, f, is_pinned):
        """A file row: its type's icon, its name, and at the right end a pin that shows while the
        pointer is on the row (a click on the pin keeps the file in the list, or lets it go)."""
        icon = None
        if f.get("mime"):
            icon = Gio.content_type_get_icon(f["mime"])
        else:
            kind, _sure = Gio.content_type_guess(f["name"], None)
            icon = Gio.content_type_get_icon(kind) if kind else None
        item = menu_item(f["name"], lambda: self.launch(g, Gtk.get_current_event_time(), uris=[f["uri"]]),
                         icon or "text-x-generic", indent=True)
        item.set_tooltip_text(f["path"])
        item.get_style_context().add_class("jumpfile")
        pin = Gtk.Image()
        pin.set_size_request(16, 16)
        set_icon(pin, look.icon(ICONS + ("/unpin.png" if is_pinned else "/pin.png")), 16)
        pin.get_style_context().add_class("pinmark")
        pin.set_tooltip_text("Unpin from this list" if is_pinned else "Pin to this list")
        item.get_child().pack_end(pin, False, False, 0)
        item.pin_image, item.jump_file, item.jump_pinned = pin, f, is_pinned
        return item

    PIN_ZONE = 48          # px at a file row's right end that belong to its pin (the icon and its margins)

    def _jump_released(self, menu, event, g, button):
        """A click on a row's pin: (un)pin the file and show the list again; the row itself
        (anywhere left of the pin) opens the file as usual."""
        item = Gtk.get_event_widget(event)
        while item is not None and not isinstance(item, Gtk.MenuItem):
            item = item.get_parent()
        if item is None or not hasattr(item, "jump_file") or event.button != 1:
            return False
        ix = item.get_window().get_origin()[1] + item.get_allocation().x
        if event.x_root < ix + item.get_allocated_width() - self.PIN_ZONE:
            return False
        self.jump_pin(g, item.jump_file["uri"], not item.jump_pinned)
        menu.deactivate()
        GLib.idle_add(lambda: self.jump_menu(g, button, None) and False)
        return True

    def jump_pin(self, g, uri, on):
        store = self.cfg.get("jump_pinned")
        store = dict(store) if isinstance(store, dict) else {}
        pins = [u for u in self._jump_pins(g) if u != uri]
        if on:
            pins.append(uri)
        if pins:
            store[self._jump_key(g)] = pins[:jump.PIN_LIMIT]
        else:
            store.pop(self._jump_key(g), None)
        self.cfg["jump_pinned"] = store
        if not self.bar.cfg.error:
            self.bar.cfg.set_user("tasks", "jump_pinned", store)


# ------------------------------------------------------------------------------------------
class WindowRow(Cell):
    """One window in the pop-up. Plain = a line (icon, title, X); preview = the same line above
    a small live picture of the window."""

    def __init__(self, wlist, window, preview=False):
        super().__init__("winrow")
        self.wlist, self.window = wlist, window
        self.picture = self.big_icon = None
        self.thumb = None
        self._png = None
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.icon = Gtk.Image()
        self.icon.set_size_request(16, 16)
        pb = window.get_mini_icon() if not window.get_icon_is_fallback() else None
        g = wlist.group
        set_icon(self.icon, pb, 16, g.app.get_icon() if g is not None and g.app else None)
        box.pack_start(self.icon, False, False, 0)
        self.label = Gtk.Label(label=window.get_name() or "", xalign=0)
        self.label.set_ellipsize(Pango.EllipsizeMode.END)
        box.pack_start(self.label, True, True, 0)
        self.close = Cell("winclose", on_click=self._close)
        x = Gtk.Label(label="✕")
        self.close.add(x)
        self.close.set_tooltip_text("Close")
        box.pack_end(self.close, False, False, 0)
        if preview:
            cfg = wlist.strip.cfg
            self.set_class("preview", True)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            col.pack_start(box, False, False, 0)
            over = Gtk.Overlay()
            self.picture = Picture(cfg["preview_width"], cfg["preview_height"])
            self.picture.get_style_context().add_class("thumb")
            over.add(self.picture)
            self.big_icon = Gtk.Image()                      # shown while there is no picture
            set_icon(self.big_icon, g.app.get_icon() if g is not None and g.app else pb, 48,
                     "application-x-executable")
            self.big_icon.set_halign(Gtk.Align.CENTER)
            self.big_icon.set_valign(Gtk.Align.CENTER)
            over.add_overlay(self.big_icon)
            col.pack_start(over, False, False, 0)
            self.add(col)
            self.set_size_request(cfg["preview_width"] + 16, -1)
        else:
            self.add(box)
        self._spring = 0
        self.drag_dest_set(Gtk.DestDefaults(0), [], Gdk.DragAction.COPY | Gdk.DragAction.MOVE | Gdk.DragAction.LINK)
        self.connect("drag-motion", self._drag_motion)
        self.connect("drag-leave", self._drag_leave)
        self.connect("destroy", lambda *_: self._stop_spring())

    def refresh_picture(self):
        """Take a fresh picture of the window (or keep the last one if it can't be read)."""
        if self.picture is None:
            return
        if (self.window is self.wlist.strip.active_window
                and (self.window.is_fullscreen() or gameactive.is_game_in_front())):
            return
        cfg, scale = self.wlist.strip.cfg, self.get_scale_factor()
        got = self.wlist.strip.thumbs.capture(self.window.get_xid(), cfg["preview_width"] * scale,
                                              cfg["preview_height"] * scale)
        if got is None:
            return
        png, w, h = got
        if png is not self._png:
            self._png, self.thumb = png, [w, h]
            self.picture.set_png(png, (w / scale, h / scale))
            self.big_icon.hide()

    def _close_win(self, timestamp):
        xid = self.window.get_xid() if hasattr(self.window, "get_xid") else 0
        x = getattr(self.wlist.strip, "x", None)
        if x is not None and xid:
            x.close_window(xid, timestamp)
        else:
            self.window.close(timestamp)

    def _close(self, _cell, event):
        if event.button in (1, 2):
            self._close_win(event.time)

    def clicked(self, event):
        if event.button == 1:
            self.wlist.strip.activate_window(self.window, event.time, toggle=False)
            self.wlist.hide_now()
        elif event.button == 2:
            self._close_win(event.time)

    def _drag_motion(self, _w, context, _x, _y, time):
        self.wlist.stay()
        self.set_state_flags(Gtk.StateFlags.PRELIGHT, False)
        if not self._spring:
            self._spring = GLib.timeout_add(self.wlist.strip.cfg["spring_ms"], self._fire, time)
        Gdk.drag_status(context, Gdk.DragAction(0), time)
        return True

    def _fire(self, time):
        self._spring = 0
        self.wlist.strip.activate_window(self.window, time, toggle=False)
        self.wlist.hide_now()
        return False

    def _stop_spring(self):
        if self._spring:
            GLib.source_remove(self._spring)
            self._spring = 0

    def _drag_leave(self, *_a):
        self.unset_state_flags(Gtk.StateFlags.PRELIGHT)
        self._stop_spring()
        self.wlist.leave_soon()


class WindowList(Gtk.Window):
    """Pop-up with one row per window of a group: click = switch to it, X or middle click = close."""

    def __init__(self, strip):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.strip = strip
        self.group = None
        self.button = None
        self.sticky = False        # opened by a click: stays until used or the pointer leaves it
        self.rows = {}
        self._hide_timer = 0
        self._live_timer = 0
        self.previews = False      # showing pictures (side by side) rather than plain lines
        self.set_type_hint(Gdk.WindowTypeHint.TOOLTIP)
        self.get_style_context().add_class("winlist")
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(self.box)
        self.add_events(Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.connect("enter-notify-event", lambda *_: self.stay())
        self.connect("leave-notify-event", self._leave)

    def _leave(self, _w, ev):
        if ev.detail != Gdk.NotifyType.INFERIOR:
            self.leave_soon()
        return False

    def stay(self):
        if self._hide_timer:
            GLib.source_remove(self._hide_timer)
            self._hide_timer = 0
        self.strip._cancel_switch()

    def leave_soon(self, ms=None):
        self.stay()
        if not self.get_visible():
            return
        if ms is None:
            ms = self.strip.cfg["hover_hide_ms"]
        self._hide_timer = GLib.timeout_add(max(1, ms), self._timeout)

    def _timeout(self):
        self._hide_timer = 0
        self.hide_now()
        return False

    def hide_now(self):
        self.stay()
        self.sticky = False
        if self._live_timer:
            GLib.source_remove(self._live_timer)
            self._live_timer = 0
        self.strip.thumbs.release()
        if self.get_visible():
            self.hide()
            collect_soon()
        self.group = self.button = None

    def _refresh_pictures(self):
        for row in self.rows.values():
            row.refresh_picture()
        return True

    def toggle_for(self, group, button):
        if self.get_visible() and self.group is group:
            self.hide_now()
        else:
            self.show_for(group, button, sticky=True)

    def show_for(self, group, button, sticky=False, spring=False):
        self.stay()
        self.group, self.button, self.sticky = group, button, sticky
        self.rebuild()

    def rebuild(self):
        g = self.group
        if g is None:
            return
        if not g.windows:
            self.hide_now()
            return
        for child in self.box.get_children():
            child.destroy()
        self.rows = {}
        cfg, thumbs = self.strip.cfg, self.strip.thumbs
        tile = cfg["preview_width"] + 16
        room = monitor_rect(self.button)[2] if self.button is not None and self.button.get_window() else 0
        # pictures side by side; plain lines when they are off or would not fit the screen
        self.previews = bool(cfg["previews"] and thumbs.ok and len(g.windows) * tile + 2 <= room)
        self.box.set_orientation(Gtk.Orientation.HORIZONTAL if self.previews else Gtk.Orientation.VERTICAL)
        self.set_class_previews()
        for w in g.windows:
            row = WindowRow(self, w, self.previews)
            self.rows[w.get_xid()] = row
            self.box.pack_start(row, False, False, 0)
        self.mark_active()
        self.box.show_all()
        if self.previews:
            thumbs.release(keep=[w.get_xid() for w in g.windows])
            game_front = gameactive.is_game_in_front()
            for w in g.windows:
                if not w.is_minimized() and not w.is_fullscreen() and not (game_front and w is self.strip.active_window):
                    thumbs.watch(w.get_xid())
            self._refresh_pictures()
            if not self._live_timer:
                self._live_timer = GLib.timeout_add(max(100, int(cfg["preview_refresh_ms"])), self._refresh_pictures)
            GLib.timeout_add(150, lambda: self.get_visible() and self._refresh_pictures() and False)
            width = len(g.windows) * tile + 2
        else:
            thumbs.release()
            width = cfg["list_width"]
        self.set_size_request(width, -1)
        self.resize(width, 1)
        _min, nat = self.get_preferred_height()
        self._place(width, nat)
        if not self.get_visible():
            self.show()

    def set_class_previews(self):
        ctx = self.get_style_context()
        (ctx.add_class if self.previews else ctx.remove_class)("previews")

    def _place(self, w, h):
        b = self.button
        if b is None or b.get_window() is None:
            return
        self.move(*beside_bar(b, w, h))

    def rename(self, w):
        row = self.rows.get(w.get_xid())
        if row is not None:
            row.label.set_text(w.get_name() or "")

    def mark_active(self):
        a = self.strip.active_window
        for xid, row in self.rows.items():
            row.set_class("active", a is not None and a.get_xid() == xid)
