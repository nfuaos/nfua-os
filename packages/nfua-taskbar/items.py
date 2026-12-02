"""The smaller parts of the bar. Each is a Cell subclass built by make(bar, name).

  start          Start button                    volume        speaker icon, wheel, slider flyout, pop-up
  search         Search button or box            taskview      Task View button (nfua-alttab)
  layout         keyboard layout (EN / UA)       clock         system clock + calendar (cal.py)
  solarclock     sun / moon clock (solar.py)     peek          Show Desktop strip at the far right
  actioncenter   notification bubble with count  network       network icon + flyout (net.py)
  script         your own: any command printing xfce4-genmon style output
  launcher       your own: an icon that runs a command

To add a part: write a class here, add it to BUILTIN, and list its name in config "items".
"""
import json
import os
import re
from datetime import datetime
import time

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango   # noqa: E402

import apps
import pasub
import look
from cal import Clock
from widgets import Cell, Flyout, menu_item, popup_menu, screen_rect, set_icon

KEY_VOL_DOWN, KEY_VOL_MUTE, KEY_VOL_UP = 0x1008FF11, 0x1008FF12, 0x1008FF13


def _pad(widget, left, right):
    widget.set_margin_start(left)
    widget.set_margin_end(right)


# ------------------------------------------------------------------------------------------

def state_files(cfg, envs, name):
    """The state file another app writes "open" / "closed" into, as a one-item list: the config's
    own, else the first variable of ENVS that is set, else the runtime file NAME. Only today's
    name: the start menu and Alt+Tab no longer write the file of their name before the rename
    (audit H-29), so it is not watched (and, being watched, made) any more."""
    own = cfg.get("state_file") or next((os.environ[e] for e in envs if os.environ.get(e)), None)
    if own:
        return [own]
    rt = os.environ.get("XDG_RUNTIME_DIR") or "/nonexistent"
    return [os.path.join(rt, name)]


def newest(files):
    """The file of FILES written last (the first when none is there)."""
    best, when = files[0], -1.0
    for f in files:
        try:
            t = os.stat(f).st_mtime
        except OSError:
            continue
        if t > when:
            best, when = f, t
    return best

class Start(Cell):
    def __init__(self, bar, name, cfg):
        super().__init__("item", "start")
        self.bar, self.cfg = bar, cfg
        self.set_size_request(cfg["width"], -1)
        # hover: "Start", and under it the Clock app's timers while they show on the logo
        self.set_has_tooltip(True)
        self.connect("query-tooltip", self._tooltip)
        self.logo = Gtk.Image()                        # the NFUA logo, drawn square by square (startlogo.py)
        self.logo.set_halign(Gtk.Align.CENTER)
        self.logo.set_valign(Gtk.Align.CENTER)
        self.add(self.logo)
        self.glow_lit = False                          # a neon glow behind the logo on hover (glow.py, CSS)
        self._glow_pulse = 0                           # the breathing timer, only while lit with glow_pulse
        self.connect("destroy", lambda *_: self._glow_pulse and GLib.source_remove(self._glow_pulse))
        self.connect("state-flags-changed", lambda *_: self._update_glow())
        self._draw_logo()
        # The start menu (nfua-startmenu) writes "open" or "closed" into this file whenever it shows
        # or hides; its window is a pop-up the window list never sees. While it says "open" the
        # button looks pressed. Missing file or any other word = closed.
        self.state_files = state_files(cfg, ("NFUA_STARTMENU_STATE_FILE",),
                                       "nfua-startmenu.state")
        self.state_file = self.state_files[0]
        self.menu_open = False
        self._monitors = [OneFileWatch(f, self._read_state) for f in self.state_files]
        self.connect("destroy", lambda *_: [m.close() for m in self._monitors])
        self._read_state()
        # Something dragged (a file, a launcher) and held over the button: the start menu opens so it
        # can be dropped there (pinned). The button itself takes no drop. One opening per visit.
        self._spring = 0               # the timer of the visit under way
        self._sprung = False           # this visit has opened the menu already
        self.springs = 0               # how often a drag has opened the menu (tests)
        self.drag_dest_set(Gtk.DestDefaults(0), [], Gdk.DragAction.COPY | Gdk.DragAction.MOVE | Gdk.DragAction.LINK)
        self.connect("drag-motion", self._drag_motion)
        self.connect("drag-leave", self._drag_leave)
        self.connect("destroy", lambda *_: self._stop_spring())

    # The user's own renders (icons/start-logo/<px>.png) and SVG stay as the reference the drawing is
    # checked against (tests/test_logo.py); the logo itself is drawn by startlogo.py. (Under icons/
    # since NFUA OS M3: the release's licence check classes pictures there as NFUA art.)
    LOGO = os.path.join(os.path.dirname(os.path.realpath(__file__)), "icons", "start-logo", "start-logo.svg")
    LOGO_PX = os.path.join(os.path.dirname(os.path.realpath(__file__)), "icons", "start-logo", "%d.png")

    def _look(self):
        """(9 square specs, off style) to draw now: the base look, the logo states that are on,
        then hover / pressed / menu open."""
        import startlogo
        c = self.cfg
        try:
            base = startlogo.base_look(c.get("logo_pattern", "all"), c.get("logo_colours", "mono"))
        except (ValueError, TypeError):
            base = startlogo.base_look()
        off = c.get("logo_off") if c.get("logo_off") in ("hidden", "dark") else "hidden"
        engine = getattr(self.bar, "logo", None)
        effects = bool(c.get("logo_effects", True))
        squares, off = engine.look(base, off, effects, bool(c.get("logo_privacy", False))) if engine is not None else (base, off)
        squares = ["off" if q == "base" else q for q in squares]
        flags = self.get_state_flags()
        if c.get("logo_hover") == "lit" and flags & (Gtk.StateFlags.PRELIGHT | Gtk.StateFlags.ACTIVE):
            off = "dark"
        if c.get("logo_open") == "all" and getattr(self, "menu_open", False):
            squares = ["ink" if q == "off" else q for q in squares]
        return squares, off

    def _draw_logo(self, *_a):
        """Draw the logo for the exact device size, every pixel fully on or off."""
        import hashlib
        import startlogo
        from gi.repository import GdkPixbuf
        if not hasattr(self, "_logo_key"):
            self._logo_key, self.logo_draws, self.logo_sha1 = None, 0, None
            self.connect("state-flags-changed", self._draw_logo)
            self.connect("notify::scale-factor", self._draw_logo)
        size = int(self.cfg.get("logo") or 16)
        scale = max(1, self.logo.get_scale_factor(), self.get_scale_factor())
        px = int(round(size * scale))
        squares, off = self._look()
        bar = "light" if look.is_light() else "dark"
        gap = "wide" if self.cfg.get("logo_gap") == "wide" else "narrow"
        low = self.cfg.get("logo_low_contrast", "outline")
        key = (px, tuple(squares), off, bar, gap, low)
        if key == self._logo_key:
            return
        self._logo_key = key
        try:
            data = startlogo.render(px, squares, bar, off, low, gap)
        except (ValueError, TypeError):
            return
        self.logo_draws += 1
        self.logo_sha1 = hashlib.sha1(data).hexdigest()
        self.logo_look = (squares, off)
        self.logo.set_size_request(size, size)
        pb = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(data), GdkPixbuf.Colorspace.RGB, True, 8, px, px, px * 4)
        set_icon(self.logo, pb, size)

    def logo_state(self):
        import startlogo
        size = int(self.cfg.get("logo") or 16)
        px = size * max(1, self.get_scale_factor())
        gap = "wide" if self.cfg.get("logo_gap") == "wide" else "narrow"
        squares, off = getattr(self, "logo_look", (None, None))
        engine = getattr(self.bar, "logo", None)
        return {"px": px, "geometry": list(startlogo.geometry(px, gap)), "squares": squares, "off": off,
                "sha1": getattr(self, "logo_sha1", None), "draws": getattr(self, "logo_draws", 0),
                "tooltip": self.tooltip_lines(), "glow": self.glow_state(),
                "engine": engine.state() if engine is not None else None}

    def _read_state(self):
        try:
            with open(newest(self.state_files), "rb") as f:
                word = f.read(16).strip()
        except OSError:
            word = b""
        self.menu_open = word == b"open"
        self.set_class("open", self.menu_open)
        if hasattr(self, "glow_lit"):
            self._update_glow()
        if hasattr(self, "_logo_key"):
            self._draw_logo()
        if self.menu_open and getattr(self.bar, "autohide", None) is not None:
            self.bar.autohide.reveal("start")          # an auto-hidden bar comes out with the start menu

    def state(self):
        return {"menu_open": self.menu_open, "watching": self._monitors[0].watching, "state_files": self.state_files,
                "spring": bool(self._spring), "springs": self.springs, "logo": self.logo_state()}

    # ---- a drag held over the button
    def open_for_drag(self):
        """Open the start menu for a drag under way. The ONE place that knows how: config
        start.drag_command (the menu's `--open-for-drag`: it shows without taking the pointer and
        stays open while the drag lasts). Never the plain start command: that one toggles and its
        pop-up would try to take the pointer away from the drag."""
        cmd = self.cfg.get("drag_command")
        return bool(cmd) and apps.spawn(cmd)

    def _drag_motion(self, _w, context, _x, _y, time):
        if not self._spring and not self._sprung and not self.menu_open and self.cfg.get("drag_command"):
            self._spring = GLib.timeout_add(max(0, int(self.cfg.get("spring_ms", 500))), self._spring_fire)
        Gdk.drag_status(context, Gdk.DragAction(0), time)          # nothing can be dropped on Start itself
        return True

    def _spring_fire(self):
        self._spring = 0
        # the drag may be over without a word (its program quit): only while a button is still held
        # and the pointer is still on the Start button
        x, y, mask = self.bar.x.pointer()
        held = mask & 0x1f00                      # Button1Mask … Button5Mask
        # … and while the drag's program still holds the drag (X's XdndSelection has an owner)
        held = held and Gdk.selection_owner_get_for_display(self.get_display(), Gdk.Atom.intern("XdndSelection", False)) is not None
        r = screen_rect(self)
        inside = r is not None and r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]
        if held and inside and not self.menu_open:
            self._sprung = True
            if self.open_for_drag():
                self.springs += 1
        return False

    def _stop_spring(self):
        if self._spring:
            GLib.source_remove(self._spring)
            self._spring = 0

    def _drag_leave(self, _w, _context, _time):
        self._stop_spring()
        self._sprung = False

    def glow_state(self):
        import glow
        on = self.cfg.get("hover_effect", "none") == "glow"
        return {"effect": self.cfg.get("hover_effect", "none"), "lit": self.glow_lit,
                "colour": glow.colour_of(self.cfg) if on else None,
                "strength": glow.strength_of(self.cfg) if on else None, "pulse": bool(self.cfg.get("glow_pulse")),
                "breathing": bool(self._glow_pulse)}

    def _update_glow(self):
        """Lit only while the pointer is over the button: not while pressed or the menu is open."""
        flags = self.get_state_flags()
        on = (self.cfg.get("hover_effect", "none") == "glow" and bool(flags & Gtk.StateFlags.PRELIGHT)
              and not flags & Gtk.StateFlags.ACTIVE and not getattr(self, "menu_open", False))
        if on != self.glow_lit:
            self.glow_lit = on
            self.set_class("glow", on)
            self.set_class("glow-dim", False)
            if self._glow_pulse:
                GLib.source_remove(self._glow_pulse)
                self._glow_pulse = 0
            if on and self.cfg.get("glow_pulse"):
                import glow
                self._glow_pulse = GLib.timeout_add(int(glow.PULSE_S * 500), self._breathe)

    def _breathe(self):
        """glow_pulse: half a breath dimmer, half brighter (the CSS transition smooths it)."""
        self.set_class("glow-dim", not self.has_class("glow-dim"))
        return True

    def clock_watch(self):
        engine = getattr(self.bar, "logo", None)
        return getattr(engine, "clock", None)

    def tooltip_lines(self):
        clock = self.clock_watch()
        preset = []
        if getattr(self.bar, "preset", None) and hasattr(self.bar, "preset_name"):
            preset = ["Preset: %s" % self.bar.preset_name()]
        return ([self.cfg["tooltip"]] if self.cfg.get("tooltip") else []) + preset + (clock.lines() if clock else [])

    def _tooltip(self, _w, _x, _y, _kbd, tooltip):
        lines = self.tooltip_lines()
        if not lines:
            return False
        tooltip.set_text("\n".join(lines))
        return True

    def clock_argv(self, tab):
        """`nfua-clock --tab TAB` (found through the common library), or None."""
        try:
            __import__("wire")                     # puts the common library on sys.path
            from nfua_common import apps as common_apps
            return common_apps.run_args("nfua-clock", "--tab", tab)
        except Exception:
            return None

    def clicked(self, event):
        if event.button == 1:
            apps.spawn(self.cfg["command"])
        elif event.button == 2:                  # a timer on the logo: the Clock app on its tab
            clock = self.clock_watch()
            tab = clock.tab() if clock is not None else None
            argv = self.clock_argv(tab) if tab else None
            if argv:
                apps.spawn(argv)
        elif event.button == 3:                  # Power User Menu (Win+X); the bar's own menu is
            import power                         # on a right-click anywhere else on the bar
            power.open_menu(self.bar, event)


# ------------------------------------------------------------------------------------------
class OneFileWatch:
    """Calls `changed()` when ONE file is written or replaced, and wakes for nothing else.
    (Gio's file monitor watches the file's whole folder: for the start menu's state file that is
    the runtime folder, where every other program's temp files then woke the taskbar.) The file
    itself is watched (inotify); a program that replaces it by a new file ends that watch, so it is
    set again on the new file. A missing file is NEVER made (H-29: an empty one of our own used to
    be, at every start, also under names nobody writes any more): its folder is watched for the
    moment the file appears (created or moved in), then the file itself again; a file removed
    later (its program quit) puts the watch back on the folder."""
    IN_MODIFY, IN_ATTRIB, IN_CLOSE_WRITE, IN_MOVED_TO, IN_CREATE = 0x2, 0x4, 0x8, 0x80, 0x100
    IN_DELETE_SELF, IN_MOVE_SELF, IN_IGNORED = 0x400, 0x800, 0x8000

    def __init__(self, path, changed):
        import ctypes
        self.path, self.changed = path, changed
        self.watching = None                   # "file", "folder" or None (for --status and the tests)
        self._wd = -1
        self._libc = ctypes.CDLL(None, use_errno=True)
        self.fd = self._libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        self._source = 0
        if self.fd >= 0:
            self._source = GLib.io_add_watch(self.fd, GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN, self._event)
            self._arm()

    def _arm(self):
        if self._wd >= 0:
            self._libc.inotify_rm_watch(self.fd, self._wd)
        mask = self.IN_MODIFY | self.IN_CLOSE_WRITE | self.IN_ATTRIB | self.IN_DELETE_SELF | self.IN_MOVE_SELF
        self._wd = self._libc.inotify_add_watch(self.fd, os.fsencode(self.path), mask)
        self.watching = "file"
        if self._wd < 0:                       # not there (yet): wait for it in its folder, never make it
            self._wd = self._libc.inotify_add_watch(self.fd, os.fsencode(os.path.dirname(self.path) or "."),
                                                    self.IN_CREATE | self.IN_MOVED_TO)
            self.watching = "folder" if self._wd >= 0 else None
            if self.watching and os.path.exists(self.path):          # it appeared in between
                self._arm()

    def _event(self, *_a):
        import struct
        try:
            data = os.read(self.fd, 65536)
        except OSError:
            return True
        hit, gone, at = False, False, 0
        while at + 16 <= len(data):
            wd, mask, _cookie, length = struct.unpack_from("iIII", data, at)
            name = data[at + 16:at + 16 + length].rstrip(b"\0")
            at += 16 + length
            if wd != self._wd:
                continue                       # left over from a watch that was replaced
            if self.watching == "folder":
                hit = hit or name == os.fsencode(os.path.basename(self.path))
            else:
                hit = True
                gone = gone or bool(mask & (self.IN_DELETE_SELF | self.IN_MOVE_SELF | self.IN_IGNORED | self.IN_ATTRIB))
        if hit:
            if self.watching == "folder" or gone:
                self._arm()                    # first the watch, then the look: nothing in between is lost
            self.changed()
        return True

    def close(self):
        if self._source:
            GLib.source_remove(self._source)
            self._source = 0
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1


# ------------------------------------------------------------------------------------------
def _glyph_icon(part, image, icon, size, fallback):
    """A part's glyph: a <name>_<n>.png set drawn at exactly the screen size 1:1 (widgets.exact_icon;
    in the light look each file's black twin, look.glyph), else as before."""
    from widgets import exact_icon
    pb, used = exact_icon(icon, size)
    if pb is not None and used:
        if look.is_light():
            pb = look.ink(pb)                    # a white one-colour glyph: black on the light bar
        part.icon_file = used
        if set_icon(image, pb, size):
            return
    set_icon(image, look.glyph(icon), size, fallback)


class Launcher(Cell):
    def __init__(self, bar, name, cfg):
        super().__init__("item", "launcher", name)
        self.cfg = cfg
        from config import LAUNCHER_DEFAULTS as dflt
        self.image = Gtk.Image()
        _pad(self.image, cfg.get("padding", dflt["padding"]), cfg.get("padding", dflt["padding"]))
        self.add(self.image)
        self.set_tooltip_text(cfg.get("tooltip") or None)
        self.icon_file = None
        _glyph_icon(self, self.image, cfg.get("icon", ""), cfg.get("icon_size", dflt["icon_size"]), "application-x-executable")

    def clicked(self, event):
        if event.button == 1:
            apps.spawn(self.cfg.get("command"))


# ------------------------------------------------------------------------------------------
class TaskView(Cell):
    """Task View button. Click = open Task View, or close it when it is open: both are
    nfua-alttab's (`--taskview` toggles it in its resident process), nothing is started here.
    Right-click = the bar's menu, which also holds "Show Task View button"."""
    # the glyph: taskview_icon.py (the user's concept A), drawn at the exact device size

    def __init__(self, bar, name, cfg):
        super().__init__("item", "taskview")
        self.bar, self.cfg = bar, cfg
        self.clicks = 0                          # how often it ran the command (tests)
        self.image = Gtk.Image()
        pad = cfg.get("padding", 14)
        _pad(self.image, pad, pad)
        self.add(self.image)
        self.set_tooltip_text(cfg.get("tooltip") or None)
        self._drawn = None
        self.draw_icon()
        self.connect("notify::scale-factor", lambda *_: self.draw_icon())
        self.connect("realize", lambda *_: self.draw_icon())
        # nfua-alttab writes "open" or "closed" into this file whenever Task View shows or hides (the
        # Start menu's way, see Start). While it says "open" the button looks pressed.
        # Missing file or any other word = closed. Watched, never polled.
        self.state_files = state_files(cfg, ("NFUA_ALTTAB_TASKVIEW_STATE_FILE",),
                                       "nfua-alttab-taskview.state")
        self.state_file = self.state_files[0]
        self.open = False
        self._monitors = [OneFileWatch(f, self._read_state) for f in self.state_files]
        self.connect("destroy", lambda *_: [m.close() for m in self._monitors])
        self._read_state()

    def draw_icon(self):
        """The Task View glyph at exactly icon_size x scale device px, in the bar's ink."""
        import taskview_icon
        size = int(self.cfg.get("icon_size", 20))
        px = size * max(1, self.get_scale_factor())
        key = (px, look.is_light())
        if key == self._drawn:
            return
        self._drawn = key
        set_icon(self.image, taskview_icon.pixbuf(px, look.is_light()), size, "view-grid-symbolic")

    def _read_state(self):
        try:
            with open(newest(self.state_files), "rb") as f:
                word = f.read(16).strip()
        except OSError:
            word = b""
        self.open = word == b"open"
        self.set_class("open", self.open)

    def state(self):
        return {"clicks": self.clicks, "light": look.is_light(), "icon_px": (self._drawn or (None,))[0],
                "tooltip": self.get_tooltip_text(),
                "open": self.open, "watching": self._monitors[0].watching, "state_files": self.state_files}

    def clicked(self, event):
        if event.button == 1:
            if apps.spawn(self.cfg.get("command")):
                self.clicks += 1
        elif event.button == 3:
            self.bar.context_menu(self, event)


SYSTEM_ICONS = {"clock": ("clock", "solarclock"), "volume": ("volume",), "network": ("network",),
                "layout": ("layout",), "actioncenter": ("actioncenter",), "battery": ("battery",)}


def switched_off(cfg):
    """Parts left out because their system icon is turned off (system_icons)."""
    off = set()
    for key, parts in SYSTEM_ICONS.items():
        if not (cfg.get("system_icons") or {}).get(key, True):
            off.update(parts)
    return off


def merged_items(new, stored, cfg):
    """A parts list a program writes back as config "items" (the Notification Area Icons window
    reads what the bar shows, placed(), changes it and sends it back): parts switched off as system
    icons keep their places in "items" (else turning the icon on again could not bring them back),
    and Search / Task View, which the bar puts in on its own, stay out of "items" when they are
    exactly where the bar would put them anyway."""
    new, stored = [str(n) for n in new], [str(n) for n in stored]
    off = switched_off(cfg)
    out = list(new)
    for i, n in enumerate(stored):
        if n in off and n not in out:
            prev = next((stored[j] for j in range(i - 1, -1, -1) if stored[j] in out), None)
            out.insert(out.index(prev) + 1 if prev else 0, n)
    auto = [n for n in ("search", "taskview", "battery") if n in out and n not in stored]
    if auto:
        bare = [n for n in out if n not in auto]
        if placed(bare, cfg) == placed(out, cfg):
            out = bare
    return out


def with_system_icon(names, key, default_items):
    """`names` with the part of system icon `key` put back when none of its parts is there: the
    one the default "items" has, at its default place (after the nearest part before it)."""
    parts = SYSTEM_ICONS.get(key, ())
    names = list(names)
    if not parts or any(p in names for p in parts):
        return names
    part = next((p for p in parts if p in default_items), parts[0])
    order = list(default_items)
    if part not in order:
        return names + [part]
    at = order.index(part)
    prev = next((order[j] for j in range(at - 1, -1, -1) if order[j] in names), None)
    names.insert(names.index(prev) + 1 if prev else 0, part)
    return names


def placed(names, cfg):
    """The bar's parts, left to right: config "items" with the pinned shell buttons put in their places
    and the system icons that are turned off left out.
      search    right of "start" (Search > Hidden leaves it out)
      taskview  right of "search", else of "start" (Show Task View button off leaves it out)
    Neither needs an entry of its own in "items"; an entry puts it there instead."""
    names = list(names)
    off = switched_off(cfg)
    if (cfg.get("search") or {}).get("mode", "icon") == "hidden":
        off.add("search")
    if not (cfg.get("taskview") or {}).get("shown", True):
        off.add("taskview")
    names = [n for n in names if n not in off]
    for part, after in (("search", ("start",)), ("taskview", ("search", "start"))):
        if part in off or part in names:
            continue
        at = next((names.index(a) + 1 for a in after if a in names), 0)
        names.insert(at, part)
    if "battery" in names or "battery" not in off:
        import battery
        if not battery.present():                              # no battery (a desktop): never a part, named or not
            names = [n for n in names if n != "battery"]
        elif "battery" not in off and "battery" not in names:  # a laptop's battery goes left of the network icon
            at = next((names.index(a) for a in ("network", "volume", "layout") if a in names), None)
            names.insert(len(names) if at is None else at, "battery")
    return names


class Search(Cell):
    """Search: a button with the glyph (mode "icon") or a box saying "Type here to
    search" (mode "box"). Icon: a click opens Search (nfua-search, Win+S). Box (M-39): a click puts the
    keyboard in the box and the Search flyout shows the results right above it (protocol P1,
    searchbox.py); a flyout without box mode: the click opens Search as before. Right click = the bar
    menu."""

    def __init__(self, bar, name, cfg):
        super().__init__("item", "search")
        self.set_hexpand(False)
        self.bar, self.cfg = bar, cfg
        from widgets import vertical
        self.mode = cfg.get("mode", "icon")
        if self.mode == "box" and vertical():          # no search box on a vertical side bar: icon only
            self.mode = "icon"
        self.clicks = 0
        self.entry = None
        self.link = None
        self.typing = False                            # the box holds the keyboard
        self.ended = []                                # why box mode ended, newest last (tests)
        self._before = 0                               # the window that had the keyboard before the box
        self._focus_sig = 0
        self.set_tooltip_text(cfg.get("tooltip") or None)
        glyph = look.glyph(cfg.get("icon") or "")
        if self.mode == "box":
            self.set_class("box", True)
            self.set_tooltip_text(None)
            bar_cfg = getattr(bar, "cfg", None)
            modern = hasattr(bar_cfg, "get") and bar_cfg.get("style") == "modern"
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            box.set_hexpand(False)
            box.get_style_context().add_class("searchbox")
            if modern:
                # M-189: float the Modern search pill centered inside the bar (~7 px inset at 48 px)
                bar_h = int(bar_cfg.get("height") or 48)
                inset = max(3, int(round(bar_h * 7 / 48.0)))
                box_h = max(18, bar_h - 2 * inset)
                box.set_size_request(cfg.get("box_width", 300), box_h)
                box.set_valign(Gtk.Align.CENTER)
                box.set_margin_top(inset)
                box.set_margin_bottom(inset)
            else:
                box.set_size_request(cfg.get("box_width", 300), -1)
                box.set_margin_top(1)                        # the bar's top line stays visible
            img = Gtk.Image()
            import config as _cfg
            import widgets
            raw_icon = (cfg.get("icon") or "").strip()
            if widgets.glyphs_drawn(bar) and raw_icon in ("", _cfg.SEARCH_ICON):
                import glyphs
                px = 16 * widgets.screen_scale()
                pb = widgets.png_pixbuf(glyphs.magnifier(px, look.is_light(), min(px, widgets.glyph_height(bar))))
                if pb is None or not set_icon(img, pb, 16):
                    set_icon(img, glyph, 16, "system-search-symbolic")
            else:
                set_icon(img, glyph, 16, "system-search-symbolic")
            img.set_margin_start(12 if modern else 10)
            img.set_valign(Gtk.Align.CENTER)
            box.pack_start(img, False, False, 0)
            self.entry = Gtk.Entry()
            self.entry.get_style_context().add_class("searchentry")
            self.entry.set_has_frame(False)
            self.entry.set_placeholder_text(cfg.get("box_text") or "")
            self.entry.set_can_focus(True)
            self.entry.set_valign(Gtk.Align.CENTER)
            self.entry.set_margin_end(12 if modern else 6)
            self.entry.connect("changed", self._changed)
            self.entry.connect("key-press-event", self._key)
            self.entry.connect("button-press-event", self._entry_press)
            box.pack_start(self.entry, True, True, 0)
            self.searchbox = box
            self.add(box)
            import searchbox
            self.link = searchbox.Link(self._flyout_closed)
            self.connect("destroy", lambda *_a: self.end("rebuilt", send=True))
        else:
            self.image = Gtk.Image()
            _pad(self.image, cfg.get("padding", 14), cfg.get("padding", 14))
            self.add(self.image)
            self.icon_file = None
            import config as _cfg
            import widgets
            size = cfg.get("icon_size", 20)
            raw_icon = (cfg.get("icon") or "").strip()
            if widgets.glyphs_drawn(bar) and raw_icon in ("", _cfg.SEARCH_ICON):
                # render the unified M-116 magnifier on ALL bar sizes (preserving custom search.icon overrides)
                import glyphs
                px = int(size) * widgets.screen_scale()
                pb = widgets.png_pixbuf(glyphs.magnifier(px, look.is_light(), min(px, widgets.glyph_height(bar))))
                if pb is not None and set_icon(self.image, pb, size):
                    self.icon_file = "glyphs.magnifier:%d" % px
            if self.icon_file is None:
                _glyph_icon(self, self.image, cfg.get("icon") or "", size, "system-search-symbolic")

    def state(self):
        child = self.get_child()
        st = {"mode": self.mode, "clicks": self.clicks, "tooltip": self.get_tooltip_text(),
              "icon_file": getattr(self, "icon_file", None),
              "classes": sorted(self.get_style_context().list_classes()),
              "tiled": child is not None and child.get_style_context().has_class("tile")}
        if self.entry is not None:
            st["box"] = {"typing": self.typing, "text": self.entry.get_text(), "focus": self.entry.has_focus(),
                         "rect": screen_rect(self.searchbox), "entry_rect": screen_rect(self.entry),
                         "link": self.link.open_, "sent": self.link.sent[-12:],
                         "error": self.link.error, "ended": self.ended[-5:]}
        return st

    def clicked(self, event):
        if event.button == 1:
            if self.mode == "box" and self.begin(event.time):
                return
            if apps.spawn(self.cfg.get("command")):
                self.clicks += 1
        elif event.button == 3:
            self.bar.context_menu(self, event)

    def _entry_press(self, _w, event):
        """A click in the text field itself: box mode (the entry takes the press, so it is handled here)."""
        if event.button == 3:                          # the bar menu, not the entry's own (Paste / Select all)
            self.bar.context_menu(self, event)
            return True
        if event.button == 1 and not self.typing:
            if not self.begin(event.time):
                if apps.spawn(self.cfg.get("command")):
                    self.clicks += 1
                return True
        return event.button != 1

    # ---- box mode (P1)
    def begin(self, time_=0):
        """Open the flyout in box mode and put the keyboard in the box. False = no box mode here."""
        if self.typing:
            return True
        rect = screen_rect(self.searchbox)
        if not rect or self.link is None or not self.link.open(rect):
            return False
        bar = self.bar
        try:
            from gi.repository import Wnck
            scr = Wnck.Screen.get_default()
            act = scr.get_active_window() if scr is not None else None
            own = bar.get_window().get_xid() if bar.get_window() is not None else 0
            self._before = act.get_xid() if act is not None and act.get_xid() != own else 0
        except Exception:
            self._before = 0
        self.typing = True
        self.set_class("typing", True)
        self.clicks += 1
        bar.set_accept_focus(True)                     # (a dock never takes the keyboard otherwise)
        win = bar.get_window()
        if win is not None:
            bar.x.set_focus(win.get_xid(), time_ or 0)
        self.entry.grab_focus()
        if not self._focus_sig:
            self._focus_sig = bar.connect("focus-out-event", self._lost_focus)
        if self.entry.get_text():
            self.link.text(self.entry.get_text())
        bar.autohide.reveal("search") if hasattr(bar, "autohide") else None
        return True

    def end(self, why, send=True, give_back=False):
        """Leave box mode: the text cleared, the keyboard given back (to the window before, after Esc)."""
        if not self.typing:
            return
        self.typing = False
        self.set_class("typing", False)
        self.ended = (self.ended + [why])[-10:]
        if self.link is not None:
            self.link.close(send=send)
        bar = self.bar
        if self._focus_sig:
            try:
                bar.disconnect(self._focus_sig)
            except TypeError:
                pass
            self._focus_sig = 0
        try:
            self.entry.handler_block_by_func(self._changed)
            self.entry.set_text("")
            self.entry.handler_unblock_by_func(self._changed)
        except TypeError:
            pass
        # the keyboard goes back to the window that had it, unless something else took it already (a click on
        # another window; a program just started takes it itself when its window comes)
        if self._before and (give_back or bar.is_active()):
            bar.x.activate(self._before)
        bar.set_accept_focus(False)
        self._before = 0

    def _flyout_closed(self, why):
        # CLOSED (a launch, Esc, Win+S ...) or the flyout went away; after our own Esc the window before
        # gets the keyboard back (after a launch the new program takes it itself)
        self.end(why, send=False, give_back=getattr(self, "_esc", False))
        self._esc = False

    def _lost_focus(self, *_a):
        if self.typing:
            GLib.idle_add(lambda: self.typing and not self.bar.is_active() and self.end("focus lost") and False)
        return False

    def _changed(self, entry):
        if self.typing:
            self.link.text(entry.get_text())

    def _key(self, entry, event):
        if not self.typing:
            return False
        k = Gdk.keyval_name(event.keyval) or ""
        k = {"KP_Enter": "Return", "ISO_Left_Tab": "Tab", "KP_Up": "Up", "KP_Down": "Down", "Page_Up": "PageUp",
             "Page_Down": "PageDown"}.get(k, k)
        if k == "Right" and entry.get_position() < len(entry.get_text()):
            return False                               # moves the caret in the text
        if k == "Left" and entry.get_position() > 0:
            return False
        if k not in ("Up", "Down", "Return", "Escape", "Tab", "Right", "Left", "PageUp", "PageDown"):
            return False
        mods = event.state
        pre = ("Ctrl+" if mods & Gdk.ModifierType.CONTROL_MASK else "") + \
              ("Shift+" if mods & Gdk.ModifierType.SHIFT_MASK or Gdk.keyval_name(event.keyval) == "ISO_Left_Tab" else "")
        self._esc = k == "Escape"
        self.link.key(pre + k)
        return True


# ------------------------------------------------------------------------------------------
class Volume(Cell):
    """Speaker icon. Wheel = volume, middle click = mute, click = slider. Talks to PipeWire /
    PulseAudio through pactl; `pactl subscribe` tells it about changes made elsewhere."""

    def __init__(self, bar, name, cfg):
        super().__init__("item", "volume")
        self.bar, self.cfg = bar, cfg
        self.level, self.muted = None, False
        self.image = Gtk.Image()
        _pad(self.image, cfg["padding"], cfg["padding"])
        self.image.set_size_request(cfg["icon_size"], cfg["icon_size"])
        self.add(self.image)
        self._icon = None
        self._sub = None               # the token of the shared `pactl subscribe` (pasub.py)
        self._query_timer = 0
        self._alive = True
        self.flyout = None
        self.menu = None
        self.osd = None
        self._osd_state = None         # what the pop-up last showed (None until the first reading)
        self.connect("realize", lambda *_: self._draw())
        self.connect("destroy", self._destroyed)
        self._subscribe()
        self.query()
        if cfg["media_keys"]:
            x = bar.x
            x.grab_key(KEY_VOL_UP, 0, lambda t: self.step(+1))
            x.grab_key(KEY_VOL_DOWN, 0, lambda t: self.step(-1))
            x.grab_key(KEY_VOL_MUTE, 0, lambda t: self.toggle_mute())

    def _destroyed(self, *_a):
        self._alive = False
        if self._query_timer:
            GLib.source_remove(self._query_timer)
            self._query_timer = 0
        if self._sub is not None:
            pasub.unlisten(self._sub)
            self._sub = None
        if self.flyout is not None:
            self.flyout.destroy()
        if self.osd is not None:
            self.osd.destroy()

    def state(self):
        from widgets import screen_rect
        open_ = bool(self.flyout is not None and self.flyout.get_visible())
        return {"level": self.level, "muted": self.muted, "icon": self._icon, "subscription": pasub.state(), "icon_file": getattr(self, "icon_file", None), "flyout": open_,
                "scale": screen_rect(self.flyout.scale) if open_ else None,
                "device": self.flyout.state() if open_ else None,
                "osd": screen_rect(self.osd) if self.osd is not None and self.osd.get_visible() else None,
                "osd_text": self.osd.text() if self.osd is not None else None,
                "menu": [r.nfua for r in self.menu.get_children()] if self.menu is not None else None,
                "menu_rect": _menu_rect(self.menu) if self.menu is not None else None}

    # ---- pactl
    @staticmethod
    def _run(argv, flags=Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE):
        launcher = Gio.SubprocessLauncher.new(flags)
        launcher.setenv("LC_ALL", "C", True)
        return launcher.spawnv(argv)

    def _subscribe(self):
        """Changes made elsewhere: the taskbar's one shared `pactl subscribe` (pasub.py), also heard by
        the Start logo's microphone rule and the Volume Mixer."""
        def got(line):
            if not self._alive:
                return
            if line is None or "on sink #" in line or "on server" in line:   # None = the sound server is back
                if not self._query_timer:
                    self._query_timer = GLib.timeout_add(0 if line is None else 150, self._query_now)
        self._sub = pasub.listen(got)

    def _query_now(self):
        self._query_timer = 0
        self.query()
        return False

    def query(self):
        try:
            p = self._run(["/bin/sh", "-c",
                           "pactl get-sink-volume @DEFAULT_SINK@; pactl get-sink-mute @DEFAULT_SINK@"])
        except GLib.Error:
            return

        def done(proc, res):
            try:
                _ok, out, _err = proc.communicate_utf8_finish(res)
            except GLib.Error:
                return
            m = re.search(r"(\d+)%", out or "")
            if m and self._alive:
                self.level = int(m.group(1))
                self.muted = "Mute: yes" in out
                self._draw()
        p.communicate_utf8_async(None, None, done)

    def _pactl(self, *args):
        try:
            self._run(["pactl", *args], Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            pass

    def set_level(self, level):
        level = max(0, min(int(self.cfg["max"]), int(level)))
        self.level = level
        self._pactl("set-sink-volume", "@DEFAULT_SINK@", "%d%%" % level)
        self._draw()

    def step(self, direction):
        if self.level is None:
            return
        s = int(self.cfg["step"])
        self.set_level((self.level // s if direction > 0 else -(-self.level // s)) * s + direction * s)

    def toggle_mute(self):
        self.muted = not self.muted
        self._pactl("set-sink-mute", "@DEFAULT_SINK@", "1" if self.muted else "0")
        self._draw()

    def open_mixer(self):
        command = self.cfg.get("mixer")
        if command and command != "@mixer":
            apps.spawn(command)
        else:
            import mixer
            mixer.show(self.bar.cfg, self.bar.index)

    # ---- look
    def icon_name(self):
        if self.level is None or self.muted or self.level == 0:
            return "audio-volume-muted-symbolic"
        if self.level < 34:
            return "audio-volume-low-symbolic"
        return "audio-volume-medium-symbolic" if self.level < 67 else "audio-volume-high-symbolic"

    VOL = {"audio-volume-muted-symbolic": "mute", "audio-volume-low-symbolic": "1",
           "audio-volume-medium-symbolic": "2", "audio-volume-high-symbolic": "3"}

    def vol_state(self):
        """The user's Tray-Audio picture for now: mute / 0 / 1 / 2 / 3."""
        if self.level is None or self.muted:
            return "mute"
        if self.level == 0:
            return "0"                                 # (a speaker without waves, not the muted one)
        return self.VOL[self.icon_name()]

    def _vol_slot_override(self, px):
        """User icon pack override for taskbar.vol.<state> via nfua_common.assets, or (None, None)."""
        try:
            import wire  # noqa: F401
            from nfua_common import assets
            from gi.repository import GdkPixbuf
            slots_path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "assets", "slots.json")
            r = assets.load(slots_path).resolve("taskbar.vol." + self.vol_state(), px)
            if r.step != "user" or r.kind != "file" or not r.path:
                return None, None
            ink = "#1a1a1a" if look.is_light() else "#ffffff"
            if r.path.lower().endswith(".svg"):
                with open(r.path, encoding="utf-8") as f:
                    svg = f.read().replace("currentColor", ink).encode()
                loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
                loader.set_size(px, px)
                loader.write(svg)
                loader.close()
                return loader.get_pixbuf(), os.path.basename(r.path)
            pb = GdkPixbuf.Pixbuf.new_from_file_at_size(r.path, px, px)
            return pb, os.path.basename(r.path)
        except Exception:
            return None, None

    def vol_pixbuf(self, px):
        """icons/vol/vol-<state>_<px>.png 1:1 (white, the dark bar's), in the light look the same
        pixels in #1a1a1a ink (alpha kept: the user's hand-built small sizes stay exact); a size without
        a file: the tintable SVG drawn at px in the ink. (picture, file used)"""
        pb, used = self._vol_slot_override(px)
        if pb is not None:
            return pb, used
        from gi.repository import GdkPixbuf
        d = os.path.join(os.path.dirname(os.path.realpath(__file__)), "icons", "vol")
        name = "vol-" + self.vol_state()
        light = look.is_light()
        exact = os.path.join(d, "%s_%d.png" % (name, px))
        try:
            if os.path.exists(exact):
                pb = GdkPixbuf.Pixbuf.new_from_file(exact)
                if pb.get_width() == px and pb.get_height() == px:
                    if light:
                        data = bytearray(pb.get_pixels())
                        rs, n = pb.get_rowstride(), pb.get_n_channels()
                        for y in range(px):
                            for x in range(px):
                                k = y * rs + x * n
                                data[k:k + 3] = b"\x1a\x1a\x1a"
                        pb = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(bytes(data)), GdkPixbuf.Colorspace.RGB,
                                                             True, 8, px, px, rs)
                    return pb, os.path.basename(exact)
            with open(os.path.join(d, name + ".svg"), encoding="utf-8") as f:
                svg = f.read().replace("currentColor", "#1a1a1a" if light else "#ffffff").encode()
            loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
            loader.set_size(px, px)
            loader.write(svg)
            loader.close()
            return loader.get_pixbuf(), name + ".svg"
        except (GLib.Error, OSError):
            return None, None

    def _draw(self):
        if not self.get_realized():
            return
        now = (self.level, self.muted)
        if self.level is not None and now != self._osd_state:
            first, self._osd_state = self._osd_state is None, now
            flyout_open = self.flyout is not None and self.flyout.get_visible()
            if not first and self.cfg.get("osd", True) and not flyout_open:
                if self.osd is None:
                    self.osd = VolumeOsd(self)
                self.osd.show_state(self.level, self.muted)
        name = self.icon_name()
        size = self.cfg["icon_size"]
        px = size * self.image.get_scale_factor()
        drawn = (name, self.vol_state(), px, look.is_light())
        import widgets
        code = widgets.glyphs_drawn(self.bar)
        drawn = drawn + (code,)
        if drawn != getattr(self, "_drawn", None):
            self._icon, self._drawn = name, drawn
            if code:                                   # user pack override first, else M-116 code-drawn glyph
                pb, self.icon_file = self._vol_slot_override(px)
                if pb is None:
                    import glyphs
                    pb = widgets.png_pixbuf(glyphs.volume(px, self.vol_state(), look.is_light(),
                                                          min(px, widgets.glyph_height(self.bar))))
                    self.icon_file = "glyphs.volume:%s" % self.vol_state()
            else:
                pb, self.icon_file = self.vol_pixbuf(px)
            if pb is None or not set_icon(self.image, pb, size):
                set_icon(self.image, name, size)
        tip = "Volume: no sound device" if self.level is None else \
            "Speakers: muted" if self.muted else "Speakers: %d%%" % self.level
        self.set_tooltip_text(tip)
        if self.flyout is not None and self.flyout.get_visible():
            self.flyout.sync()

    # ---- input
    def scrolled(self, direction, event):
        if direction == Gdk.ScrollDirection.UP:
            self.step(+1)
        elif direction == Gdk.ScrollDirection.DOWN:
            self.step(-1)

    def clicked(self, event):
        if event.button == 1:
            if self.flyout is not None and self.flyout.get_visible():
                self.flyout.close()
            else:
                if self.flyout is None:
                    self.flyout = VolumeFlyout(self)
                self.flyout.sync()
                self.flyout.open_above(self, "right")
        elif event.button == 2:
            self.toggle_mute()
        elif event.button == 3:
            self._open_menu(event)

    # ---- right-click menu: mixer / settings entries, then Mute
    SOUND_TABS = (("Sounds", "sounds"), ("Playback devices", "playback"), ("Recording devices", "recording"))

    def menu_rows(self):
        """[(label, command or callback)] of the right-click menu, "-" for a separator. An entry
        whose program is not there is left out."""
        import power
        rows = [("Open Volume mixer", self.open_mixer)]
        page = self.cfg.get("settings")
        if power.available(page):
            rows.append(("Open Sound settings", page))
        sound = self.cfg.get("sound")
        if power.available(sound):
            tabs = self.SOUND_TABS if self.cfg.get("device_entries", True) else self.SOUND_TABS[:1]
            rows += [(label, "%s --tab %s" % (sound, tab)) for label, tab in tabs]     # fixed tab words only
        return rows + ["-", ("Unmute" if self.muted else "Mute", self.toggle_mute)]

    def _open_menu(self, event=None):
        menu = Gtk.Menu()
        menu.set_reserve_toggle_size(False)          # no empty gutter left of the icons
        for row in self.menu_rows():
            if row == "-":
                it = Gtk.SeparatorMenuItem()
                it.nfua = "-"
            else:
                label, what = row
                it = menu_item(label, what if callable(what) else (lambda c=what: apps.spawn(c)))
                it.nfua = label
            menu.append(it)

        def closed(m):
            if self.menu is m:
                self.menu = None
        menu.connect("deactivate", closed)
        self.menu = menu
        popup_menu(menu, self, event)


class VolumeOsd(Gtk.Window):
    """The small pop-up at the top left of the screen on every volume or mute change, also when
    something else changed the volume. (Was a separate program, xfce-move/bin/volume-osd.py; same
    look: 300 x 64, "Vol" / "Mute", a thin bar with a blue thumb, the number.)"""
    BAR = 170

    def __init__(self, volume):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.volume = volume
        self.set_type_hint(Gdk.WindowTypeHint.NOTIFICATION)
        self.set_accept_focus(False)
        self.get_style_context().add_class("volume-osd")
        self.set_size_request(300, 64)
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.word = Gtk.Label(xalign=0)
        self.word.set_size_request(56, -1)
        self.word.set_margin_start(14)
        box.pack_start(self.word, False, False, 0)
        self.bar = Gtk.Fixed()
        self.bar.set_size_request(self.BAR, 20)
        self.bar.set_valign(Gtk.Align.CENTER)
        self.track, self.fill, self.thumb = Gtk.Box(), Gtk.Box(), Gtk.Box()
        for w, cls in ((self.track, "track"), (self.fill, "fill"), (self.thumb, "thumb")):
            w.get_style_context().add_class(cls)
        self.track.set_size_request(self.BAR, 2)
        self.bar.put(self.track, 0, 9)
        self.bar.put(self.fill, 0, 9)
        self.bar.put(self.thumb, 0, 0)
        self.thumb.set_size_request(6, 20)
        box.pack_start(self.bar, False, False, 0)
        self.number = Gtk.Label(xalign=0)
        self.number.set_margin_start(8)
        box.pack_start(self.number, True, True, 0)
        self.add(box)
        box.show_all()
        self._timer = 0
        self.connect("destroy", lambda *_: self._timer and GLib.source_remove(self._timer))

    def text(self):
        return "%s %s" % (self.word.get_text(), self.number.get_text())

    def show_state(self, level, muted):
        self.word.set_text("Mute" if muted else "Vol")
        self.number.set_text(str(level))
        w = self.BAR * min(level, 100) // 100
        self.fill.set_size_request(max(w, 1), 2)
        self.fill.set_visible(not muted and w > 0)
        self.thumb.set_visible(not muted)
        self.bar.move(self.thumb, max(0, w - 3), 0)
        import widgets                                  # beside a bar on the top or left edge
        gx, gy, _gw, _gh = widgets.monitor_geometry(self.volume.get_display())     # (no monitor mid-hot-plug: the screen)
        _bx, _by, bw, bh = widgets.BAR.get("rect", (0, 0, 0, 0))
        edge = widgets.BAR["edge"]
        self.move(gx + 12 + (bw if edge == "left" else 0), gy + 12 + (bh if edge == "top" else 0))
        self.resize(300, 64)
        self.show()
        if self._timer:
            GLib.source_remove(self._timer)
        self._timer = GLib.timeout_add(int(self.volume.cfg.get("osd_ms", 1500)), self._hide)

    def _hide(self):
        self._timer = 0
        self.hide()
        return False


class VolumeFlyout(Flyout):
    """Device name on top (click it to pick another output device), master mute/slider/number,
    optional Bluetooth A2DP / HFP profile toggle (M-14), and inline per-app volume sliders with
    per-app output routing (M-15). Lazily queries pactl only while open (0 idle CPU/RAM)."""

    def __init__(self, volume):
        super().__init__(volume, "volume-flyout")
        import mixer
        self.volume = volume
        self.sinks, self.default = [], ""          # [(name, description)]
        self.expanded = False
        self.mode = "simple" if volume.cfg.get("flyout_mode") == "simple" else "expanded"
        self.bt_info = None
        self._rows = {}
        self._app_rows = {}
        self._app_menu = None
        self._later = 0
        self.audio = mixer.Audio(self._on_audio)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.box = box
        self.master_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.master_box.get_style_context().add_class("master-section")
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.list.get_style_context().add_class("device-list")
        self.list.set_no_show_all(True)
        self.master_box.pack_start(self.list, False, False, 0)

        self.picker = Cell("device-pick", on_click=lambda _c, ev: ev.button == 1 and self.toggle_list())
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.device = Gtk.Label(label="Speakers", xalign=0)
        self.device.set_ellipsize(Pango.EllipsizeMode.END)
        self.device.set_max_width_chars(40)
        self.device.get_style_context().add_class("device")
        head.pack_start(self.device, True, True, 0)
        self.arrow = Gtk.Image()
        import look
        set_icon(self.arrow, look.icon(os.path.join(look.ICONS, "chevron-up.png")), 10)
        self.arrow.set_no_show_all(True)
        head.pack_end(self.arrow, False, False, 0)
        self.picker.add(head)
        self.master_box.pack_start(self.picker, False, False, 0)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.master_row = row
        self.mute = Cell("mute", on_click=lambda *_: volume.toggle_mute())
        self.mute_image = Gtk.Image()
        self.mute.add(self.mute_image)
        row.pack_start(self.mute, False, False, 0)
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, volume.cfg["max"], 1)
        self.scale.set_draw_value(False)
        self.scale.set_size_request(240, -1)
        self.scale.set_increments(volume.cfg["step"], volume.cfg["step"])
        self._sid = self.scale.connect("value-changed", self._moved)
        row.pack_start(self.scale, True, True, 0)
        self.number = Gtk.Label(label="0", xalign=1)
        self.number.set_width_chars(3)
        self.number.get_style_context().add_class("number")
        row.pack_start(self.number, False, False, 0)
        self.master_box.pack_start(row, False, False, 0)

        # ---- M-14: Quick Bluetooth audio profile toggle (shown only when a BT audio card is active)
        self.bt_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.bt_box.get_style_context().add_class("bt-profile")
        self.bt_box.set_no_show_all(True)
        self.bt_sep = Gtk.Box()
        self.bt_sep.get_style_context().add_class("line")
        self.bt_box.pack_start(self.bt_sep, False, False, 0)
        self.bt_title = Gtk.Label(label="Bluetooth audio profile", xalign=0)
        self.bt_title.set_ellipsize(Pango.EllipsizeMode.END)
        self.bt_title.set_max_width_chars(38)
        self.bt_title.get_style_context().add_class("dim")
        self.bt_box.pack_start(self.bt_title, False, False, 0)
        self.bt_choices = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.bt_hq = Cell("bt-choice", on_click=lambda _c, ev: ev.button == 1 and self._pick_bt("a2dp"))
        self.bt_hq.add(Gtk.Label(label="High Quality Audio (No Mic)", xalign=0))
        self.bt_headset = Cell("bt-choice", on_click=lambda _c, ev: ev.button == 1 and self._pick_bt("headset"))
        self.bt_headset.add(Gtk.Label(label="Headset (With Mic)", xalign=0))
        self.bt_choices.pack_start(self.bt_hq, False, False, 0)
        self.bt_choices.pack_start(self.bt_headset, False, False, 0)
        self.bt_box.pack_start(self.bt_choices, False, False, 0)

        # ---- M-15: Inline Per-App Volume Mixer + Simple / Expanded toggle
        self.apps_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.apps_wrap.get_style_context().add_class("apps-section")
        self.apps_sep = Gtk.Box()
        self.apps_sep.get_style_context().add_class("line")
        self.apps_wrap.pack_start(self.apps_sep, False, False, 0)
        self.apps_head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        apps_title = Gtk.Label(label="Volume Mixer", xalign=0)
        apps_title.get_style_context().add_class("apps-title")
        self.apps_head.pack_start(apps_title, True, True, 0)
        self.mode_btn = Cell("mode-toggle", on_click=lambda _c, ev: ev.button == 1 and self.toggle_mode())
        self.mode_label = Gtk.Label(xalign=1)
        self.mode_label.get_style_context().add_class("link")
        self.mode_btn.add(self.mode_label)
        self.apps_head.pack_end(self.mode_btn, False, False, 0)
        self.apps_wrap.pack_start(self.apps_head, False, False, 0)

        self.apps_scroll = Gtk.ScrolledWindow()
        self.apps_scroll.get_style_context().add_class("apps-scroll")
        self.apps_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.apps_scroll.set_shadow_type(Gtk.ShadowType.NONE)
        self.apps_scroll.set_propagate_natural_height(True)
        self.apps_scroll.set_max_content_height(260)
        self.apps_scroll.set_no_show_all(True)
        self.apps_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.apps_box.get_style_context().add_class("apps-list")
        self.apps_empty = Gtk.Label(label="No application is playing sound", xalign=0)
        self.apps_empty.get_style_context().add_class("dim")
        self.apps_empty.set_no_show_all(True)
        self.apps_box.pack_start(self.apps_empty, False, False, 0)
        self.apps_vp = Gtk.Viewport()
        self.apps_vp.set_shadow_type(Gtk.ShadowType.NONE)
        self.apps_vp.add(self.apps_box)
        self.apps_scroll.add(self.apps_vp)
        self.apps_wrap.pack_start(self.apps_scroll, False, False, 0)

        box.pack_start(self.apps_wrap, False, False, 0)
        box.pack_start(self.bt_box, False, False, 0)
        box.pack_start(self.master_box, False, False, 0)
        self._apply_edge_order()

        self.add(box)
        self._icon = None
        self.connect("destroy", self._destroyed)

    def _apply_edge_order(self):
        """Anchor Master Volume right next to the speaker icon: bottom on bottom/side bar (with
        per-app Volume Mixer stacked above it), flipped to top on top bar (mixer below it)."""
        import look
        import widgets
        top_bar = widgets.BAR.get("edge") == "top"
        set_icon(self.arrow, look.icon(os.path.join(look.ICONS, "chevron-down.png" if top_bar else "chevron-up.png")), 10)
        if top_bar:
            self.box.reorder_child(self.master_box, 0)
            self.box.reorder_child(self.bt_box, 1)
            self.box.reorder_child(self.apps_wrap, 2)
            self.master_box.reorder_child(self.picker, 0)
            self.master_box.reorder_child(self.master_row, 1)
            self.master_box.reorder_child(self.list, 2)
            self.bt_box.reorder_child(self.bt_sep, 0)
            self.bt_box.reorder_child(self.bt_title, 1)
            self.bt_box.reorder_child(self.bt_choices, 2)
            self.apps_wrap.reorder_child(self.apps_sep, 0)
            self.apps_wrap.reorder_child(self.apps_head, 1)
            self.apps_wrap.reorder_child(self.apps_scroll, 2)
        else:
            self.box.reorder_child(self.apps_wrap, 0)
            self.box.reorder_child(self.bt_box, 1)
            self.box.reorder_child(self.master_box, 2)
            self.apps_wrap.reorder_child(self.apps_head, 0)
            self.apps_wrap.reorder_child(self.apps_scroll, 1)
            self.apps_wrap.reorder_child(self.apps_sep, 2)
            self.bt_box.reorder_child(self.bt_title, 0)
            self.bt_box.reorder_child(self.bt_choices, 1)
            self.bt_box.reorder_child(self.bt_sep, 2)
            self.master_box.reorder_child(self.list, 0)
            self.master_box.reorder_child(self.picker, 1)
            self.master_box.reorder_child(self.master_row, 2)

    def _destroyed(self, *_a):
        if self._later:
            GLib.source_remove(self._later)
            self._later = 0
        self.audio.stop()

    def state(self):
        from widgets import screen_rect
        bt = None
        if self.bt_info is not None and self.bt_box.get_visible():
            bt = {"card": self.bt_info["card"], "description": self.bt_info["description"],
                  "mode": self.bt_info["mode"], "active_profile": self.bt_info["active_profile"],
                  "hq": screen_rect(self.bt_hq), "headset": screen_rect(self.bt_headset)}
        apps_state = []
        if self.mode == "expanded":
            for g in self.audio.apps:
                r = self._app_rows.get(g["key"])
                if r is not None:
                    apps_state.append({
                        "key": g["key"], "name": g["name"], "level": r["level"], "muted": r["muted"],
                        "sink": g.get("sink"),
                        "sink_name": r["sink_label"].get_text() if r["sink_cell"].get_visible() else None,
                        "scale": screen_rect(r["scale"]), "mute": screen_rect(r["mute"]),
                        "sink_picker": screen_rect(r["sink_cell"]) if r["sink_cell"].get_visible() else None,
                    })
        return {"name": self.device.get_text(), "picker": screen_rect(self.picker), "expanded": self.expanded,
                "master": screen_rect(self.master_box), "apps_wrap": screen_rect(self.apps_wrap),
                "choices": [d for _n, d in self.sinks] if len(self.sinks) > 1 else [],
                "rows": {d: screen_rect(r) for d, r in self._rows.items()},
                "mode": self.mode, "mode_button": screen_rect(self.mode_btn),
                "apps": apps_state, "bluetooth": bt, "menu": bool(self._app_menu)}

    def _moved(self, scale):
        v = int(round(scale.get_value()))
        if v != self.volume.level:
            if self.volume.muted and v > 0:
                self.volume.toggle_mute()
            self.volume.set_level(v)

    def sync(self):
        v = self.volume
        self.scale.handler_block(self._sid)
        self.scale.set_value(v.level or 0)
        self.scale.handler_unblock(self._sid)
        self.number.set_text(str(v.level or 0))
        name = v.icon_name()
        if name != self._icon:
            self._icon = name
            set_icon(self.mute_image, name, 24)

    def _sync_mode_ui(self):
        exp = self.mode == "expanded"
        self.mode_label.set_text("Simple" if exp else "Per-app")
        if exp:
            self.apps_vp.show()
            self.apps_box.show()
            self.apps_empty.set_visible(not self._app_rows)
            for r in self._app_rows.values():
                r["box"].show_all()
                r["sink_cell"].set_visible(len(self.audio.sinks) > 1)
        self.apps_scroll.set_visible(exp)

    def toggle_mode(self):
        self.mode = "simple" if self.mode == "expanded" else "expanded"
        import settings
        settings.store(self.volume.bar.cfg, "volume.flyout_mode", self.mode)
        self._sync_mode_ui()
        self.refit()

    def open_above(self, anchor, align="center", grab=True):
        self.expanded = False
        self.mode = "simple" if self.volume.cfg.get("flyout_mode") == "simple" else "expanded"
        self._apply_edge_order()
        self._fill_list()
        self._sync_bt()
        self._sync_apps()
        self._sync_mode_ui()
        self.audio.start()
        super().open_above(anchor, align, grab)

    def close(self):
        if self._later:
            GLib.source_remove(self._later)
            self._later = 0
        self.audio.stop()
        super().close()

    # ---- output devices
    def toggle_list(self):
        if len(self.sinks) > 1 or self.expanded:
            self.expanded = not self.expanded
            self._fill_list()

    def _fill_list(self):
        for child in self.list.get_children():
            child.destroy()
        self._rows = {}
        many = len(self.sinks) > 1
        self.arrow.set_visible(many)
        self.picker.set_class("open", self.expanded)
        if self.expanded and many:
            title = Gtk.Label(label="Select playback device", xalign=0)
            title.get_style_context().add_class("dim")
            self.list.pack_start(title, False, False, 0)
            for name, desc in self.sinks:
                r = Cell("device-row", on_click=lambda _c, ev, name=name: ev.button == 1 and self.pick(name))
                r.set_class("active", name == self.default)
                lab = Gtk.Label(label=desc, xalign=0)
                lab.set_ellipsize(Pango.EllipsizeMode.END)
                lab.set_max_width_chars(40)
                r.add(lab)
                self.list.pack_start(r, False, False, 0)
                self._rows[desc] = r
            for child in self.list.get_children():
                child.show_all()
        self.list.set_visible(self.expanded and many)
        self.refit()

    def pick(self, name):
        self.volume._pactl("set-default-sink", name)
        self.expanded = False
        self._fill_list()
        if not self._later:
            self._later = GLib.timeout_add(200, self._describe)

    def _describe(self):
        """Refresh output devices, per-app streams and Bluetooth cards in the background."""
        self._later = 0
        if self.get_visible():
            self.audio.refresh()
        return False

    def _on_audio(self):
        if not self.get_visible():
            return
        a = self.audio
        sinks = [(s["name"], s["description"]) for s in a.sinks]
        self.default = a.default
        desc = next((d for n, d in sinks if n == self.default), "")
        self.device.set_text(desc or "Speakers")
        if sinks != self.sinks:
            self.sinks = sinks
            self._fill_list()
        else:
            for d, r in self._rows.items():
                r.set_class("active", d == desc)
        self._sync_bt()
        self._sync_apps()
        self._sync_mode_ui()
        self.refit()

    # ---- M-14: Bluetooth A2DP / HFP profile toggle
    def _sync_bt(self):
        info = self.audio.bluetooth_card()
        self.bt_info = info
        if info is None:
            self.bt_box.set_visible(False)
            return
        self.bt_title.set_text("Bluetooth · %s" % info["description"])
        self.bt_hq.set_class("active", info["mode"] == "a2dp")
        self.bt_headset.set_class("active", info["mode"] == "headset")
        for c in self.bt_box.get_children():
            c.show_all()
        self.bt_box.set_visible(True)

    def _pick_bt(self, mode):
        info = self.bt_info
        if not info or info["mode"] == mode:
            return
        target = info["a2dp"] if mode == "a2dp" else info["headset"]
        self.audio.set_card_profile(info["card"], target)
        self.bt_info = dict(info, mode=mode, active_profile=target)
        self.bt_hq.set_class("active", mode == "a2dp")
        self.bt_headset.set_class("active", mode == "headset")
        if not self._later:
            self._later = GLib.timeout_add(250, self._describe)

    # ---- M-15: Per-app volume rows & output routing
    def _make_app_row(self, key):
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        outer.get_style_context().add_class("app-row")
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        icon = Gtk.Image()
        icon.set_size_request(16, 16)
        top.pack_start(icon, False, False, 0)
        name = Gtk.Label(xalign=0)
        name.set_ellipsize(Pango.EllipsizeMode.END)
        name.set_max_width_chars(24)
        name.get_style_context().add_class("app-name")
        top.pack_start(name, True, True, 0)
        sink_cell = Cell("app-sink", on_click=lambda c, ev: ev.button == 1 and self._pick_app_sink(key, c, ev))
        sink_inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        sink_label = Gtk.Label(xalign=1)
        sink_label.set_ellipsize(Pango.EllipsizeMode.END)
        sink_label.set_max_width_chars(16)
        sink_label.get_style_context().add_class("dim")
        sink_inner.pack_start(sink_label, False, False, 0)
        arrow = Gtk.Image()
        import look
        set_icon(arrow, look.icon(os.path.join(look.ICONS, "pager-down-16.png")), 8)
        sink_inner.pack_start(arrow, False, False, 0)
        sink_cell.add(sink_inner)
        sink_inner.show_all()
        sink_cell.set_no_show_all(True)
        top.pack_end(sink_cell, False, False, 0)
        outer.pack_start(top, False, False, 0)

        bot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        mute = Cell("app-mute", on_click=lambda _c, ev: ev.button == 1 and self._toggle_app_mute(key))
        mute_img = Gtk.Image()
        mute.add(mute_img)
        bot.pack_start(mute, False, False, 0)
        top_max = int(self.volume.cfg["max"])
        step = int(self.volume.cfg["step"])
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, top_max, 1)
        scale.set_draw_value(False)
        scale.set_increments(step, step)
        bot.pack_start(scale, True, True, 0)
        num = Gtk.Label(label="100", xalign=1)
        num.set_width_chars(3)
        num.get_style_context().add_class("app-number")
        num.get_style_context().add_class("dim")
        bot.pack_start(num, False, False, 0)
        outer.pack_start(bot, False, False, 0)

        row = {"box": outer, "icon": icon, "icon_key": None, "name": name, "name_text": "",
               "sink_cell": sink_cell, "sink_label": sink_label, "mute": mute, "mute_img": mute_img,
               "mute_icon": None, "scale": scale, "num": num, "level": 0, "muted": False, "group": None}
        row["sid"] = scale.connect("value-changed", lambda sc: self._move_app_vol(key, sc))
        return row

    def _sync_apps(self):
        import mixer
        a = self.audio
        seen = set()
        idx_map = getattr(self.volume.bar, "index", None)
        many_sinks = len(a.sinks) > 1
        cur_default = a.sink()
        for pos, g in enumerate(a.apps):
            key = g["key"]
            seen.add(key)
            r = self._app_rows.get(key)
            if r is None:
                r = self._app_rows[key] = self._make_app_row(key)
                self.apps_box.pack_start(r["box"], False, False, 0)
                r["box"].show_all()
            self.apps_box.reorder_child(r["box"], pos + 1)
            r["group"] = g
            if g["name"] != r["name_text"]:
                r["name_text"] = g["name"]
                r["name"].set_text(g["name"])
            ic, fb = mixer.app_icon(g, idx_map)
            ik = (str(ic), fb)
            if ik != r["icon_key"]:
                r["icon_key"] = ik
                set_icon(r["icon"], ic, 16, fb)
            r["level"], r["muted"] = g["level"], g["mute"]
            r["scale"].handler_block(r["sid"])
            r["scale"].set_value(min(g["level"], int(self.volume.cfg["max"])))
            r["scale"].handler_unblock(r["sid"])
            r["num"].set_text(str(g["level"]))
            want = "audio-volume-muted-symbolic" if g["mute"] or g["level"] == 0 else "audio-volume-high-symbolic"
            if want != r["mute_icon"]:
                r["mute_icon"] = want
                set_icon(r["mute_img"], want, 16)
            r["mute"].set_class("muted", g["mute"])
            r["mute"].set_tooltip_text("Unmute" if g["mute"] else "Mute")
            r["sink_cell"].set_visible(many_sinks)
            if many_sinks:
                routed = a.sink_for(g.get("sink")) or cur_default
                r["sink_label"].set_text((routed or {}).get("description") or "Output")
        for key in [k for k in self._app_rows if k not in seen]:
            self._app_rows.pop(key)["box"].destroy()
        self.apps_empty.set_visible(not self._app_rows)

    def _move_app_vol(self, key, scale):
        r = self._app_rows.get(key)
        if not r or not r["group"]:
            return
        v = max(0, min(int(self.volume.cfg["max"]), int(round(scale.get_value()))))
        if v != r["level"]:
            r["level"] = v
            r["num"].set_text(str(v))
            for idx in r["group"]["indexes"]:
                self.volume._pactl("set-sink-input-volume", str(idx), "%d%%" % v)

    def _toggle_app_mute(self, key):
        r = self._app_rows.get(key)
        if not r or not r["group"]:
            return
        new = not r["muted"]
        r["muted"] = new
        r["mute"].set_class("muted", new)
        want = "audio-volume-muted-symbolic" if new or r["level"] == 0 else "audio-volume-high-symbolic"
        r["mute_icon"] = want
        set_icon(r["mute_img"], want, 16)
        for idx in r["group"]["indexes"]:
            self.volume._pactl("set-sink-input-mute", str(idx), "1" if new else "0")

    def _pick_app_sink(self, key, anchor, event):
        r = self._app_rows.get(key)
        if not r or not r["group"] or len(self.audio.sinks) < 2:
            return
        menu = Gtk.Menu()
        menu.set_reserve_toggle_size(False)
        menu.get_style_context().add_class("barmenu")
        cur_idx = r["group"].get("sink")
        for s in self.audio.sinks:
            it = menu_item(s["description"],
                           lambda s=s, g=r["group"]: (self.audio.move_app(g, s["name"]),
                                                      not self._later and setattr(self, "_later", GLib.timeout_add(150, self._describe))),
                           bold=s.get("index") == cur_idx)
            menu.append(it)
        menu.show_all()
        menu.attach_to_widget(anchor, None)
        self._app_menu = menu

        def gone(m):
            if self._app_menu is m:
                self._app_menu = None
            GLib.idle_add(lambda: (m.detach() if m.get_attach_widget() is not None else None, m.destroy()) and False)
            GLib.idle_add(self.menu_closed)
        menu.connect("deactivate", gone)
        pos = anchor.translate_coordinates(self, 0, 0)
        rect = Gdk.Rectangle()
        rect.x, rect.y = tuple(pos)[-2:] if pos else (0, 0)
        rect.width, rect.height = anchor.get_allocated_width(), anchor.get_allocated_height()
        menu.popup_at_rect(self.get_window(), rect, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, event)


# ------------------------------------------------------------------------------------------
class Layout(Cell):
    """Keyboard layout. Click = list of layouts (config "click": "next" switches at once instead),
    wheel / middle click = next, right click = switch layout / Keyboard & Language settings.
    Follows XKB group change events (no polling)."""
    _names = None
    _option_names = None
    GRP_LABELS = {
        "grp:alt_shift_toggle": "Alt+Shift",
        "grp:ctrl_shift_toggle": "Ctrl+Shift",
        "grp:win_space_toggle": "Super+Space",
        "grp:caps_toggle": "Caps Lock",
        "grp:shifts_toggle": "Both Shift keys",
        "grp:alt_space_toggle": "Alt+Space",
        "grp:ctrl_alt_toggle": "Ctrl+Alt",
        "grp:lctrl_lshift_toggle": "Left Ctrl+Shift",
        "grp:rctrl_rshift_toggle": "Right Ctrl+Shift",
        "grp:lalt_lshift_toggle": "Left Alt+Shift",
        "grp:lwin_toggle": "Left Super",
        "grp:rwin_toggle": "Right Super",
        "grp:menu_toggle": "Menu",
        "grp:sclk_toggle": "Scroll Lock",
        "grp:ctrls_toggle": "Both Ctrl keys",
        "grp:alts_toggle": "Both Alt keys",
        "grp:alt_caps_toggle": "Alt+Caps Lock",
        "grp:ctrl_space_toggle": "Ctrl+Space",
    }

    def __init__(self, bar, name, cfg):
        super().__init__("item", "layout")
        self.bar, self.cfg = bar, cfg
        self.label = Gtk.Label()
        _pad(self.label, cfg["padding_left"], cfg["padding_right"])
        self.add(self.label)
        self.flyout = None
        self.menu = None
        bar.x.on_layout = self.update
        self.connect("destroy", self._destroyed)
        self.update()

    def _destroyed(self, *_a):
        self.bar.x.on_layout = None
        if self.flyout is not None:
            self.flyout.destroy()

    @classmethod
    def names(cls):
        """Layout code -> name, from the X keyboard rules (e.g. "ua" -> "Ukrainian")."""
        if cls._names is None:
            cls._names = {}
            try:
                with open("/usr/share/X11/xkb/rules/evdev.lst", encoding="utf-8") as f:
                    inside = False
                    for line in f:
                        if line.startswith("!"):
                            inside = line.strip() == "! layout"
                        elif inside and line.strip():
                            code, _sep, name = line.strip().partition(" ")
                            cls._names.setdefault(code, name.strip())
            except OSError:
                pass
        return cls._names

    @classmethod
    def option_names(cls):
        """Option id -> description from evdev.lst (! option) for grp:* shortcuts."""
        if cls._option_names is None:
            cls._option_names = {}
            try:
                with open("/usr/share/X11/xkb/rules/evdev.lst", encoding="utf-8") as f:
                    inside = False
                    for line in f:
                        if line.startswith("!"):
                            inside = line.strip() == "! option"
                        elif inside and line.strip():
                            code, _sep, desc = line.strip().partition(" ")
                            if code.startswith("grp:"):
                                cls._option_names.setdefault(code, desc.strip())
            except OSError:
                pass
        return cls._option_names

    def _ctrl_shift_running(self):
        """True if `ctrl-shift-layout` is running for this user on this X display."""
        root = os.environ.get("NFUA_TASKBAR_PROC") or "/proc"
        disp = os.environ.get("DISPLAY", "").split(".")[0]
        uid = os.getuid()
        try:
            entries = os.listdir(root)
        except OSError:
            return False
        for pid in entries:
            if not pid.isdigit():
                continue
            try:
                pdir = os.path.join(root, pid)
                if os.stat(pdir).st_uid != uid:
                    continue
                with open(os.path.join(pdir, "comm"), encoding="utf-8", errors="replace") as f:
                    comm = f.read().strip()
                if comm not in ("ctrl-shift-layout", "ctrl-shift-layo"):
                    continue
                if disp:
                    with open(os.path.join(pdir, "environ"), "rb") as f:
                        env = dict(e.split(b"=", 1) for e in f.read().split(b"\0") if b"=" in e)
                    if env.get(b"DISPLAY", b"").decode("utf-8", "replace").split(".")[0] != disp:
                        continue
                return True
            except OSError:
                continue
        return False

    def switch_shortcut(self):
        """Active layout-switching shortcut (from XKB grp:* options or ctrl-shift-layout), or None."""
        override = os.environ.get("NFUA_TASKBAR_XKB_OPTIONS")
        if override is not None:
            opts_str = override
        else:
            raw = self.bar.x.get_text(self.bar.x.root, "_XKB_RULES_NAMES")
            parts = raw.split("\n") if raw else []
            opts_str = parts[4] if len(parts) >= 5 else ""
        for opt in (o.strip() for o in opts_str.split(",") if o.strip()):
            if opt.startswith("grp:"):
                return self.GRP_LABELS.get(opt) or self.option_names().get(opt) or opt
        if self._ctrl_shift_running():
            return "Ctrl+Shift"
        return None

    def _refresh_tooltip(self, codes=None):
        if codes is None:
            codes = self.bar.x.layouts() or ["us"]
        combo = self.switch_shortcut()
        tip = "Keyboard layout (%s)" % combo if combo and len(codes) > 1 else "Keyboard layout"
        self.set_tooltip_text(tip)
        if self.flyout is not None and self.flyout.get_visible():
            self.flyout._tooltip_owner = self
            self.set_has_tooltip(False)
        return tip

    def hover(self, inside, event):
        if inside:
            self._refresh_tooltip()

    def short(self, code):
        return self.cfg["labels"].get(code, code.upper())

    def state(self):
        from widgets import screen_rect
        fly = bool(self.flyout is not None and self.flyout.get_visible())
        return {"label": self.label.get_text(), "group": self.bar.x.layout_group(),
                "tooltip": self.get_tooltip_text(), "switch_shortcut": self.switch_shortcut(),
                "flyout": fly,
                "rows": self.flyout.rects() if fly else [],
                "settings_link": screen_rect(self.flyout.settings_link) if fly and self.flyout.settings_link is not None else None,
                "menu": [r._menu_label for r in self.menu.get_children()] if self.menu is not None else None,
                "menu_rect": _menu_rect(self.menu) if self.menu is not None else None}

    def update(self):
        codes = self.bar.x.layouts() or ["us"]
        g = self.bar.x.layout_group()
        code = codes[g] if g < len(codes) else codes[0]
        self.label.set_text(self.short(code))
        self._refresh_tooltip(codes)
        if self.flyout is not None and self.flyout.get_visible():
            self.flyout.fill()

    def step(self, by=1):
        n = max(1, len(self.bar.x.layouts()))
        self.bar.x.set_layout_group((self.bar.x.layout_group() + by) % n)

    def scrolled(self, direction, event):
        if direction in (Gdk.ScrollDirection.UP, Gdk.ScrollDirection.DOWN):
            self.step(1 if direction == Gdk.ScrollDirection.DOWN else -1)

    def menu_rows(self):
        import power
        codes = self.bar.x.layouts() or ["us"]
        current = self.bar.x.layout_group()
        rows = []
        for i, code in enumerate(codes):
            full = Layout.names().get(code, code)
            label = "%s — %s" % (self.short(code), full)
            rows.append((label, lambda i=i: self.bar.x.set_layout_group(i), i == current))
        settings_rows = []
        for label, key in (("Keyboard & switch key…", "settings_keyboard"),
                           ("Language settings…", "settings_language"),
                           ("Region & format…", "settings_region")):
            cmd = self.cfg.get(key)
            if power.available(cmd):
                settings_rows.append((label, cmd, False))
        if rows and settings_rows:
            rows.append("-")
        return rows + settings_rows

    def _open_menu(self, event=None):
        menu = Gtk.Menu()
        menu.set_reserve_toggle_size(False)
        for row in self.menu_rows():
            if row == "-":
                it = Gtk.SeparatorMenuItem()
                it._menu_label = "-"
            else:
                label, what, bold = row
                it = menu_item(label, what if callable(what) else (lambda c=what: apps.spawn(c)), bold=bold)
                it._menu_label = label
            menu.append(it)

        def closed(m):
            if self.menu is m:
                self.menu = None
        menu.connect("deactivate", closed)
        self.menu = menu
        popup_menu(menu, self, event)

    def clicked(self, event):
        if event.button == 2 or (event.button == 1 and self.cfg.get("click") == "next"):
            self.step()
        elif event.button == 1:
            if self.flyout is not None and self.flyout.get_visible():
                self.flyout.close()
                return
            if self.flyout is None:
                self.flyout = LayoutFlyout(self)
            self.flyout.fill()
            self.flyout.open_above(self)
        elif event.button == 3:
            self._open_menu(event)


class LayoutFlyout(Flyout):
    """Input layout list: one row per layout, the current one marked; click switches, plus
    a footer link to Language & keyboard settings."""

    def __init__(self, layout):
        super().__init__(layout, "layout-flyout")
        self.layout = layout
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(self.box)
        self.rows = []
        self.settings_link = None

    def fill(self):
        import power
        for c in self.box.get_children():
            c.destroy()
        self.rows = []
        self.settings_link = None
        x = self.layout.bar.x
        current = x.layout_group()
        for i, code in enumerate(x.layouts() or ["us"]):
            row = Cell("layout-row", on_click=lambda _c, ev, i=i: self._pick(i, ev))
            line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
            short = Gtk.Label(label=self.layout.short(code), xalign=0)
            short.get_style_context().add_class("short")
            short.set_size_request(34, -1)
            line.pack_start(short, False, False, 0)
            texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            texts.pack_start(Gtk.Label(label=Layout.names().get(code, code), xalign=0), False, False, 0)
            sub = Gtk.Label(label="%s keyboard" % code.upper(), xalign=0)
            sub.get_style_context().add_class("dim")
            texts.pack_start(sub, False, False, 0)
            line.pack_start(texts, True, True, 0)
            row.add(line)
            row.set_class("active", i == current)
            self.box.pack_start(row, False, False, 0)
            self.rows.append(row)
        cmd = self.layout.cfg.get("settings_keyboard")
        if power.available(cmd):
            sep = Gtk.Box()
            sep.get_style_context().add_class("line")
            self.box.pack_start(sep, False, False, 0)
            link_row = Cell("layout-link", on_click=lambda _c, ev, cmd=cmd: ev.button == 1 and (self.close(), apps.spawn(cmd)))
            hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
            lab = Gtk.Label(label="Language & keyboard settings", xalign=0)
            lab.get_style_context().add_class("link")
            hbox.pack_start(lab, True, True, 0)
            link_row.add(hbox)
            self.box.pack_start(link_row, False, False, 0)
            self.settings_link = link_row
        self.box.show_all()

    def rects(self):
        from widgets import screen_rect
        return [screen_rect(r) for r in self.rows]

    def _pick(self, i, event):
        if event.button == 1:
            self.layout.bar.x.set_layout_group(i)
            self.close()


# ------------------------------------------------------------------------------------------
# ------------------------------------------------------------------------------------------
TAG = re.compile(r"<(txt|img|icon|tool|css|click|txtclick|iconclick)>(.*?)</\1>", re.S)


class Script(Cell):
    """Runs a command every `period` seconds and shows what it prints, in the format of the
    xfce4-genmon panel plugin: <txt>text</txt> <img>file</img> <icon>name</icon> <tool>tooltip</tool>
    <click>/<txtclick>/<iconclick>command</...> <css>GTK CSS for .genmon_value</css>.
    Refresh at once from outside:  nfua-taskbar --refresh NAME"""

    def __init__(self, bar, name, cfg):
        super().__init__("item", "script", name)
        self.bar, self.name, self.cfg = bar, name, cfg
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        _pad(box, cfg.get("margin_left", 0), cfg.get("margin_right", 0))
        self.image = Gtk.Image()
        self.image.set_no_show_all(True)
        box.pack_start(self.image, False, False, 0)
        self.label = Gtk.Label()
        self.label.set_no_show_all(True)
        ctx = self.label.get_style_context()
        ctx.add_class("genmon_value")
        ctx.add_class("genmon_valuebutton")
        box.pack_start(self.label, False, False, 0)
        self.add(box)
        self.css = Gtk.CssProvider()
        ctx.add_provider(self.css, Gtk.STYLE_PROVIDER_PRIORITY_USER + 10)
        self._css_text = None
        self._click = self._txtclick = self._iconclick = None
        self._running = False
        self._proc = None
        self._kill = 0
        self._alive = True
        self._last = None
        self._timer = GLib.timeout_add(max(250, int(float(cfg.get("period", 30)) * 1000)), self._again)
        self.connect("destroy", self._destroyed)
        self.run()

    def state(self):
        return {"text": self.label.get_text() if self.label.get_visible() else None,
                "tooltip": self.get_tooltip_text(), "output": self._last}

    def _destroyed(self, *_a):
        self._alive = False
        if self._timer:
            GLib.source_remove(self._timer)
        self._stop()

    def _stop(self):
        """End a script that is still running (hung, or the part is going away)."""
        if self._kill:
            GLib.source_remove(self._kill)
            self._kill = 0
        if self._proc is not None:
            self._proc.force_exit()
            self._proc = None
        self._running = False
        return False

    def hover(self, inside, event):                 # so `.genmon_valuebutton:hover` in <css> works
        if inside:
            self.label.set_state_flags(Gtk.StateFlags.PRELIGHT, False)
        else:
            self.label.unset_state_flags(Gtk.StateFlags.PRELIGHT)

    def _again(self):
        self.run()
        return True

    def run(self):
        if self._running or not self._alive:
            return
        try:
            p = Gio.Subprocess.new(["/bin/sh", "-c", self.cfg["command"]],
                                   Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error as e:
            self.label.set_text("?")
            self.label.show()
            self.set_tooltip_text(e.message)
            return
        self._running = True
        self._proc = p
        # a script gets twice its period (at least 10 s) and 64 KB of output, then it is stopped
        self._kill = GLib.timeout_add_seconds(max(10, int(2 * float(self.cfg.get("period", 30)))), self._stop)
        stream, chunks, size = p.get_stdout_pipe(), [], [0]

        def finish():
            if self._proc is p:
                self._stop()
            out = b"".join(chunks)[:65536].decode("utf-8", "replace")
            if self._alive and out != self._last:
                self._last = out
                self.show_output(out or "")

        def got(s, res):
            try:
                data = s.read_bytes_finish(res).get_data()
            except GLib.Error:
                data = b""
            if data and self._proc is p:
                chunks.append(data)
                size[0] += len(data)
                if size[0] < 65536:
                    s.read_bytes_async(16384, GLib.PRIORITY_DEFAULT, None, got)
                    return
            finish()
        stream.read_bytes_async(16384, GLib.PRIORITY_DEFAULT, None, got)

    def show_output(self, out):
        tags = {k: v for k, v in TAG.findall(out)}
        text = tags.get("txt")
        if text is None and not tags:
            text = out.strip()
        if text is not None:
            self.label.set_markup(text) if "<" in text and self._markup_ok(text) else self.label.set_text(text)
            self.label.show()
        else:
            self.label.hide()
        pic = (tags.get("img") or tags.get("icon") or "").strip()
        if pic and set_icon(self.image, pic, self.cfg.get("icon_size", 24)):
            self.image.show()
        else:
            self.image.hide()
        self.set_tooltip_markup(None)
        tip = tags.get("tool")
        self.set_tooltip_text(tip.strip() if tip else None)
        css = tags.get("css", "")
        if css != self._css_text:
            self._css_text = css
            try:
                self.css.load_from_data(css.encode())
            except GLib.Error as e:
                print("nfua-taskbar: %s: bad <css>: %s" % (self.name, e.message), flush=True)
        self._click = tags.get("click")
        self._txtclick = tags.get("txtclick") or self._click
        self._iconclick = tags.get("iconclick") or self._click

    @staticmethod
    def _markup_ok(text):
        try:
            Pango.parse_markup(text, -1, "\0")
            return True
        except GLib.Error:
            return False

    def clicked(self, event):
        if event.button == 1:
            cmd = self._txtclick or self._iconclick or self.cfg.get("click")
            if cmd:
                apps.spawn(cmd.strip())
                GLib.timeout_add(300, lambda: self.run() and False)


# ------------------------------------------------------------------------------------------
class ActionCenter(Cell):
    """Notification bubble with the unread count; follows the Action Center daemon's D-Bus
    property `Unseen` live. Click toggles the Action Center. No tooltip (the user's wish).
    Right-click: Focus assist > (Off, On, the Action Center's own timers),
    Open action center, Notification settings. Focus assist is read when the menu opens and set
    only through the Action Center's own hooks (config "hooks": `<hooks> --get focus_assist`
    answers {"on": bool, "until": unix time or 0}; `<hooks> --set focus_assist VALUE` with VALUE
    one of FOCUS below). Its config file is never touched from here."""
    BUS, PATH, IFACE = "net.local.ActionCenter", "/ActionCenter", "net.local.ActionCenter"
    FOCUS = (("Off", "off"), ("On", "on"), ("For 30 minutes", "+30"), ("For 1 hour", "+60"),
             ("For 2 hours", "+120"), ("Until 8:00", "08:00"))

    def __init__(self, bar, name, cfg):
        super().__init__("item", "actioncenter")
        self.cfg = cfg
        self.image = Gtk.Image()
        self.image.set_size_request(cfg["icon_size"], cfg["icon_size"])
        _pad(self.image, cfg["padding_left"], cfg["padding_right"])
        self.add(self.image)
        self.proxy = None
        self._icon = None
        self.bar = bar
        self.menu = None
        self._asking = None            # the read of focus assist a right-click is waiting for
        self._focus = None             # what it answered (None = could not be read)
        self._sets = []                # the values this button has asked for (tests)
        self._proxy_sigs = []
        self._gone = False
        self._cancel = Gio.Cancellable()
        self.connect("realize", lambda *_: self.update())
        self.connect("destroy", self._destroyed)
        Gio.DBusProxy.new_for_bus(Gio.BusType.SESSION, Gio.DBusProxyFlags.DO_NOT_AUTO_START, None,
                                  self.BUS, self.PATH, self.IFACE, self._cancel, self._ready)

    def _ready(self, _src, res):
        try:
            proxy = Gio.DBusProxy.new_for_bus_finish(res)
        except GLib.Error:
            return
        if self._gone:                 # the bar was rebuilt before the proxy came: nothing to follow
            return
        self.proxy = proxy
        self._proxy_sigs = [proxy.connect("g-properties-changed", lambda *_: self.update()),
                            proxy.connect("notify::g-name-owner", lambda *_: self.update())]
        self.update()

    def _destroyed(self, *_a):
        """The bar is rebuilt (reload, move, look switch): let go of the Action Center's D-Bus proxy,
        so the old button is not kept alive by its signals and woken on every count change."""
        self._gone = True
        self._cancel.cancel()
        if self.proxy is not None:
            for sig in self._proxy_sigs:
                self.proxy.disconnect(sig)
            self.proxy = None
        self._proxy_sigs = []

    def state(self):
        st = {"unseen": self.unseen(), "icon": self._icon, "shown": getattr(self, "_shown", None),
              "tooltip": self.get_tooltip_text(), "focus": self._focus, "sets": list(self._sets), "menu": None}
        if self.menu is not None:
            st["menu"] = [r.nfua for r in self.menu.get_children()]
            sub = next((r.get_submenu() for r in self.menu.get_children() if r.get_submenu()), None)
            st["focus_rows"] = [r.nfua for r in sub.get_children()] if sub else []
            st["menu_rect"] = _menu_rect(self.menu)
        return st

    def unseen(self):
        if self.proxy is None or not self.proxy.get_name_owner():
            return 0
        v = self.proxy.get_cached_property("Unseen")
        return int(v.unpack()) if v is not None else 0

    def update(self):
        if not self.get_realized():
            return
        n = self.unseen()
        theme = Gtk.IconTheme.get_default()
        base = "nfua-ac-bubble"
        if not theme.has_icon(base):
            base = next((i for i in theme.list_icons(None) if i.endswith("ac-bubble") and not i.endswith("-light")), base)
        name = base if n <= 0 else "%s-%d" % (base, n) if n <= 9 else base + "-9plus"
        import widgets
        if widgets.glyphs_drawn(self.bar):             # drawn in code, crisp at this scale (glyphs.py, M-36)
            import glyphs
            import look
            size = self.cfg["icon_size"]
            px = size * self.image.get_scale_factor()
            key = (n, px, look.is_light())
            if key != getattr(self, "_glyph_key", None) or name != self._icon:
                self._icon, self._glyph_key = name, key
                self._shown = "glyphs.bubble:%d" % n
                pb = widgets.png_pixbuf(glyphs.bubble(px, n, look.is_light(), min(px, widgets.glyph_height(self.bar))))
                if pb is None or not set_icon(self.image, pb, size):
                    set_icon(self.image, name, size, "notification-symbolic")
            return
        if name != self._icon:
            self._icon = name
            import look
            # the Action Center ships each bubble twice: white for the dark bar, "<name>-light"
            # (dark ink) for the light one; the plain name if a light one is missing
            light = name + "-light"
            self._shown = light if look.is_light() and Gtk.IconTheme.get_default().has_icon(light) else name
            shown = self._shown
            set_icon(self.image, shown, self.cfg["icon_size"], "notification-symbolic")

    def clicked(self, event):
        if event.button == 3:
            self._ask_focus()
        elif event.button == 2:
            self.toggle_focus_assist()
        elif event.button == 1:
            self.toggle()

    def toggle_focus_assist(self):
        """Instant Focus Assist / Do Not Disturb toggle via Action Center hooks (async, safe if missing)."""
        if getattr(self, "_gone", False):
            return
        argv = self._hooks()
        if argv is None or getattr(self, "_fa_busy", False):
            return
        self._fa_busy = True
        cancel = getattr(self, "_fa_cancel", None)
        if cancel is None:
            cancel = self._fa_cancel = Gio.Cancellable()
            self.connect("destroy", lambda *_: cancel.cancel())
        try:
            proc = Gio.Subprocess.new(argv + ["--get", "focus_assist"],
                                      Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            self._fa_busy = False
            return

        timer = [0]

        def finish():
            if timer[0]:
                GLib.source_remove(timer[0])
                timer[0] = 0
            self._fa_busy = False

        def late():
            timer[0] = 0
            cancel.cancel()
            self._fa_cancel = Gio.Cancellable()
            self._fa_busy = False
            return False

        def answered(p, res):
            finish()
            if getattr(self, "_gone", False):
                return
            try:
                _ok, out, _err = p.communicate_utf8_finish(res)
                v = json.loads(out or "")
                if isinstance(v, dict) and isinstance(v.get("on"), bool):
                    self._set_focus("off" if v["on"] else "on")
            except (GLib.Error, ValueError, TypeError):
                pass

        timer[0] = GLib.timeout_add(1500, late)
        proc.communicate_utf8_async(None, cancel, answered)

    def toggle(self):
        if self.proxy is not None and self.proxy.get_name_owner():
            self.proxy.call("Toggle", None, Gio.DBusCallFlags.NO_AUTO_START, 2000, None, None)
        else:
            apps.spawn(self.cfg["command"])

    # ---- the right-click menu
    def _hooks(self):
        """The argv of the Action Center's --get / --set program, or None when it is not there."""
        import power
        import shlex
        cmd = self.cfg.get("hooks")
        return [os.path.expanduser(w) for w in shlex.split(cmd)] if power.available(cmd) else None

    def _ask_focus(self):
        """Read focus assist once (no polling), then open the menu; after 1.5 s without an
        answer the menu opens without a tick."""
        if self._asking is not None:
            return
        argv = self._hooks()
        if argv is None:
            self._open_menu(None)
            return
        ask = self._asking = {"timer": 0, "cancel": Gio.Cancellable()}

        def done(state):
            if self._asking is not ask:
                return False
            self._asking = None
            if ask["timer"]:
                GLib.source_remove(ask["timer"])
            ask["cancel"].cancel()
            self._open_menu(state)
            return False

        def answered(proc, res):
            state = None
            try:
                _ok, out, _err = proc.communicate_utf8_finish(res)
                v = json.loads(out or "")
                if isinstance(v, dict) and isinstance(v.get("on"), bool):
                    state = {"on": v["on"], "until": float(v.get("until") or 0)}
            except (GLib.Error, ValueError, TypeError):
                pass
            done(state)

        def late():
            ask["timer"] = 0
            return done(None)
        try:
            proc = Gio.Subprocess.new(argv + ["--get", "focus_assist"],
                                      Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            done(None)
            return
        ask["timer"] = GLib.timeout_add(1500, late)
        proc.communicate_utf8_async(None, ask["cancel"], answered)

    def _set_focus(self, value):
        argv = self._hooks()
        if argv is not None and value in [v for _label, v in self.FOCUS]:      # only our own fixed words
            self._sets.append(value)
            apps.spawn(argv + ["--set", "focus_assist", value])

    def _open_menu(self, focus):
        import cal
        import power
        from nfua_common import fmt
        if not self.get_realized():
            return
        self._focus = focus
        dot = look.icon(cal.DOT)
        menu = Gtk.Menu()
        menu.set_reserve_toggle_size(False)

        def row(label, callback=None, ticked=False, enabled=True):
            it = menu_item(label, callback, dot if ticked else None, enabled=enabled, indent=True)
            it.nfua = [label, ticked, enabled]
            return it
        head = row("Focus assist", enabled=self._hooks() is not None)
        sub = Gtk.Menu()
        sub.set_reserve_toggle_size(False)
        sub.get_style_context().add_class("barmenu")
        for label, value in self.FOCUS:
            ticked = focus is not None and ((value == "off" and not focus["on"]) or (value == "on" and focus["on"]))
            if value == "on" and focus and focus["on"] and focus["until"] > 0:
                label = "On until %s" % fmt.time(datetime.fromtimestamp(focus["until"]))
            sub.append(row(label, lambda v=value: self._set_focus(v), ticked))
        sub.show_all()
        head.set_submenu(sub)
        menu.append(head)
        sep = Gtk.SeparatorMenuItem()
        sep.nfua = ["-", False, True]
        menu.append(sep)
        menu.append(row("Open action center", self.toggle))
        page = self.cfg.get("settings")
        if power.available(page):
            menu.append(row("Notification settings", lambda: apps.spawn(page)))

        def closed(m):
            if self.menu is m:
                self.menu = None
        menu.connect("deactivate", closed)
        self.menu = menu
        popup_menu(menu, self)


def _menu_rect(menu):
    win = menu.get_window()
    if win is None:
        return None
    _w, x, y = win.get_origin()
    k = menu.get_scale_factor()                    # screen px, as every rect of --status
    return [x * k, y * k, win.get_width() * k, win.get_height() * k]


# ------------------------------------------------------------------------------------------
class Peek(Cell):
    """Show desktop (the strip at the far end) with Peek: resting the pointer on it shows the
    desktop until the pointer leaves, then every window is back as it was: the same ones shown
    (minimized ones stay minimized), in the same stacking order, the same one focused.
    The hiding is xfwm4's own show-desktop; the way back does not rely on it alone: xfwm4 drops
    show-desktop by itself when an app raises a window during the peek (a chat, a finished
    download), and then brought back only that window. So the peek keeps its own list and, a
    moment after xfwm4's restore, puts back whatever is still missing or out of order."""
    FIX_MS = 150                   # after leaving: look whether everything is back

    def __init__(self, bar, name, cfg):
        super().__init__("item", "peek")
        self.bar = bar
        self.cfg = cfg
        self.set_size_request(cfg["width"], -1)
        self._timer = 0
        self._fix = 0
        self.peeking = False       # the desktop is shown only because the pointer rests here
        self._saved = None         # (windows shown before the peek, bottom to top; the focused one)
        self.restores = {"plain": 0, "fixed": 0}     # tests: how often the second pass was needed
        self.connect("destroy", lambda *_: self._stop(all_=True))

    def state(self):
        return {"peeking": self.peeking, "showing_desktop": self.bar.x.showing_desktop(),
                "restores": dict(self.restores)}

    def _stop(self, all_=False):
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        if all_ and self._fix:
            GLib.source_remove(self._fix)
            self._fix = 0

    # ---- the windows
    def _shown(self):
        """Client windows shown on the current workspace now, bottom to top (no docks, no desktop)."""
        x = self.bar.x
        hidden = x.atom("_NET_WM_STATE_HIDDEN")
        skip = {x.atom("_NET_WM_WINDOW_TYPE_DOCK"), x.atom("_NET_WM_WINDOW_TYPE_DESKTOP")}
        cur = (x.get_cardinals(x.root, "_NET_CURRENT_DESKTOP") or [0])[0]
        out = []
        for w in x.get_cardinals(x.root, "_NET_CLIENT_LIST_STACKING"):
            w &= 0xffffffff
            if hidden in x.get_cardinals(w, "_NET_WM_STATE") or skip & set(x.get_cardinals(w, "_NET_WM_WINDOW_TYPE")):
                continue
            d = x.get_cardinals(w, "_NET_WM_DESKTOP")
            if d and (d[0] & 0xffffffff) not in (cur, 0xffffffff):
                continue
            out.append(w)
        return out

    def _active(self):
        x = self.bar.x
        return (x.get_cardinals(x.root, "_NET_ACTIVE_WINDOW") or [0])[0] & 0xffffffff

    # ---- pointer in and out
    def hover(self, inside, event):
        self._stop()
        ms = int(self.cfg.get("hover_ms", 0)) if self.cfg.get("use_peek", True) else 0   # Use Peek off: click only
        if inside and ms > 0 and not self.bar.x.showing_desktop():
            self._timer = GLib.timeout_add(ms, self._peek)
        elif not inside and self.peeking:
            self.peeking = False                       # pointer left: everything back as it was
            self._restore()

    def _peek(self):
        self._timer = 0
        x = self.bar.x
        if x.showing_desktop():
            return False
        if self._fix:                                  # still putting the last peek back: that
            GLib.source_remove(self._fix)              # list stays the one to return to
            self._fix = 0
        else:
            self._saved = (self._shown(), self._active())
        x.set_show_desktop(True)
        self.peeking = True
        return False

    def _restore(self):
        if self._saved is None:
            return
        x = self.bar.x
        during = self._shown()                         # raised by an app while the desktop was shown
        active_then = self._active()
        if x.showing_desktop():
            x.set_show_desktop(False)
        if self._fix:
            GLib.source_remove(self._fix)
        self._fix = GLib.timeout_add(self.FIX_MS, self._check, during, active_then, 0)

    def _plan(self, during, active_then):
        """(windows bottom to top as they should be, the one to focus)."""
        saved, front = self._saved
        x = self.bar.x
        alive = set(w & 0xffffffff for w in x.get_cardinals(x.root, "_NET_CLIENT_LIST"))
        # windows an app raised during the peek (they were shown before it too) end on top; new
        # windows (a notification, a new app window) are not ours to move
        raised = [w for w in during if w in saved and w in alive]
        want = [w for w in saved if w in alive and w not in raised] + raised
        focus = active_then if active_then in raised else front if front in alive else (want[-1] if want else 0)
        if focus in want:                              # the focused one is the top one
            want = [w for w in want if w != focus] + [focus]
        return want, focus

    def _right(self, want, focus):
        return [w for w in self._shown() if w in want] == want and (not focus or self._active() == focus)

    def _check(self, during, active_then, tries):
        """xfwm4 has had its turn: everything back? Look twice before doing anything."""
        self._fix = 0
        want, focus = self._plan(during, active_then)
        if self._right(want, focus):
            self.restores["plain"] += 1
            self._saved = None
            return False
        if tries == 0:                                 # it may still be at it
            self._fix = GLib.timeout_add(300, self._check, during, active_then, 1)
            return False
        self.restores["fixed"] += 1
        shown = self._shown()
        hidden = [w for w in want if w not in shown]
        print("peek: %d of %d windows still hidden after show-desktop, putting them back" % (len(hidden), len(want)), flush=True)
        self._fix = GLib.timeout_add(40, self._step, list(hidden), want, focus)
        return False

    def _step(self, hidden, want, focus):
        """Bring back the still hidden ones one by one, then the order, then the focus."""
        x = self.bar.x
        if hidden:
            x.activate(hidden.pop(0))
            return True                                 # the next one in 40 ms
        prev = 0
        for w in want:                                  # bottom to top, each straight above the last
            if prev:
                x.restack_above(w, prev)
            prev = w
        if focus:
            x.activate(focus)
        self._fix = 0
        self._saved = None
        return False

    def clicked(self, event):
        if event.button == 1:
            self._stop()
            if self.peeking:                           # click while peeking = keep the desktop
                self.peeking = False
                self._saved = None
            else:
                self.bar.x.toggle_show_desktop()
        elif event.button == 3:
            self.bar.context_menu(self, event)


from solar import SolarClock   # noqa: E402
from net import Network         # noqa: E402
from battery import Battery     # noqa: E402

BUILTIN = {"start": Start, "search": Search, "taskview": TaskView, "network": Network, "volume": Volume, "layout": Layout, "clock": Clock, "solarclock": SolarClock,
           "actioncenter": ActionCenter, "peek": Peek, "battery": Battery}
TYPES = {"script": Script, "launcher": Launcher}


def make(bar, name):
    """Build the part called `name` (None if the name is unknown)."""
    cfg = bar.cfg
    if name in BUILTIN:
        return BUILTIN[name](bar, name, cfg[name])
    custom = cfg["custom"].get(name)
    if isinstance(custom, dict) and custom.get("type") in TYPES:
        return TYPES[custom["type"]](bar, name, custom)
    if isinstance(custom, dict) and custom.get("type") in BUILTIN:      # second copy of a built-in
        merged = dict(cfg[custom["type"]])
        merged.update(custom)
        return BUILTIN[custom["type"]](bar, name, merged)
    return None
