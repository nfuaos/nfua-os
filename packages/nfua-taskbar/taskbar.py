#!/usr/bin/env python3
"""NFUA OS taskbar for Xfce (GTK 3, one resident process).

    taskbar.py                 start (or do nothing if it already runs)
    taskbar.py --quit          stop the running taskbar
    taskbar.py --reload        rebuild it from config.json / style.css
    taskbar.py --restart       start the program afresh in place (after editing the Python files)
    taskbar.py --refresh NAME  re-run / redraw a part now (e.g. solarclock)
    taskbar.py --pin NAME      pin an app (launcher id or path to a .desktop file); --unpin NAME
    taskbar.py --status        print what it currently shows and every setting (JSON, read-only;
                               also answers when no taskbar runs: "running": false)
    taskbar.py --get KEY       print one setting (JSON), e.g. --get tasks.button_width
    taskbar.py --set KEY VALUE change one setting now and save it (also KEY=VALUE); keys: settings.py
    taskbar.py --keys [--json] every settable key: values, default, what it does (a Markdown table;
                               --json: type, values + labels, range, unit, label, help, group, depends)
    taskbar.py --winx          open the Power User Menu above Start (Win+X)
    taskbar.py --shutdown-dialog [shutdown|restart|signout|<id of a power.others entry>]
                               open the "Shut Down NFUA OS" box (also without a running taskbar);
                               the name only preselects that choice, it never runs it

    taskbar.py --mixer         open the Volume Mixer window (also without a running taskbar)

Look:      style.css here, your overrides in ~/.config/nfua/taskbar/style.css
Settings:  ~/.config/nfua/taskbar/config.json (defaults and all keys: config.py)
Both files are watched; saving them changes the running taskbar at once.
Log:       ~/.cache/nfua/taskbar/taskbar.log
"""
import faulthandler
import json
import os
import signal
import sys
import time
import traceback

_T0 = time.monotonic()

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)

import wire     # noqa: E402  (bus names, log path, the common library's place)
import remote   # noqa: E402  (the front end: no GTK)

if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] in remote.WORDS:
    sys.exit(remote.main(sys.argv))             # answered before GTK is loaded

if __name__ == "__main__":
    # X not there yet (sign-in, a crash relaunch while X restarts): wait briefly, else exit 75
    # (EX_TEMPFAIL) with one clear line before GTK fails on it; `launch` then tries again
    import nfua_common                          # noqa: E402
    from nfua_common import x11                 # noqa: E402
    nfua_common.require(1, "0.2.38")            # x11.require_display
    x11.require_display(wire.APP)

import gi   # noqa: E402
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk   # noqa: E402

APP_ID, LOG = wire.APP_ID, wire.LOG


# The bar's geometry for the rest of the shell (contract: ../notes/taskbar-geometry.md)
HERE_DIR = os.path.dirname(os.path.realpath(__file__)) + os.sep
GEOMETRY_FILE = wire.GEOMETRY_FILE
GEOMETRY_FILES = [wire.GEOMETRY_FILE]
GEOMETRY_PARTS = ("start", "search", "taskview", "tasks", "tray", "network", "volume", "layout", "clock",
                  "solarclock", "actioncenter", "peek", "battery")



# colors.<key> -> the style sheet's colour names it sets (style.css / style-light.css)
COLOR_NAMES = {"background": ("bar_bg",), "edge": ("bar_edge",), "hover": ("hover_bg", "run_hover"),
               "pressed": ("press_bg", "run_press"), "running": ("run_bg",), "running_line": ("run_line",),
               "active": ("active_bg",), "active_line": ("active_line",),
               "text": ("text", "strong"), "accent": ("accent", "accent_fill"),
               "flyout": ("flyout_bg", "popup_bg")}

# "Turn system icons on or off" (bar menu), in order and labels
SYSTEM_ICON_LABELS = (("clock", "Clock"), ("volume", "Volume"), ("network", "Network"),
                      ("layout", "Input Indicator"), ("actioncenter", "Action Center"), ("battery", "Battery"))

def log(*a):
    print(GLib.DateTime.new_now_local().format("%F %T"), *a, flush=True)


class Bar(Gtk.Window):
    def __init__(self, app):
        super().__init__(type=Gtk.WindowType.TOPLEVEL, application=app, title="Taskbar")
        import apps
        import config
        import xutil
        self.cfg = config.Config(gtk_scale=self.gtk_scale)
        self.x = xutil.X()
        self.x.attach(GLib)
        self.index = apps.AppIndex()
        self.parts = {}
        self.strip = None

        self.set_type_hint(Gdk.WindowTypeHint.DOCK)
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)
        self.set_focus_on_map(False)
        self.stick()
        self.get_style_context().add_class("bar")
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("button-press-event", self._press)
        self.connect("realize", lambda *_: self.place())
        self.connect("configure-event", self._configured)
        self.connect("delete-event", self._asked_to_close)

        import look
        from nfua_common import theme
        screen = Gdk.Screen.get_default()
        self.sheets = look.Sheets(screen, log)       # style.css, style-light.css (light mode), the user's file
        theme.on_change(self._theme_changed)         # a file watcher, no timer: nothing runs while idle
        self._screen = screen
        self._screen_handlers = [
            screen.connect("monitors-changed", lambda *_: (self.place(), self.repark_xembed_soon())),
            screen.connect("size-changed", lambda *_: (self.place(), self.repark_xembed_soon())),
        ]
        # before the screen locks (sleep, Win+L, the lock screen's own signal): every flyout, menu and the
        # Shut Down box closes and the keyboard and pointer are let go, or the lock cannot grab them
        import lockwatch
        self.lockwatch = lockwatch.Watch(lockwatch.release)

        self._monitors = []
        self._reload_timer = 0
        self._repark_soon = 0
        for path, what in ((config.CONFIG_FILE, "config"), (config.USER_CSS, "css"), (config.DEFAULT_CSS, "css")):
            m = Gio.File.new_for_path(path).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
            m.connect("changed", self._file_changed, what)
            self._monitors.append(m)

        self.box = None
        self.outer = None                            # what the window holds: the box, or (unlocked) an
                                                     # overlay of the box and the resize handle
        self._moving = False                         # the pointer is moving / resizing the bar (move.py)
        self._geometry = None                        # the text last written to GEOMETRY_FILE
        self._geometry_soon = 0
        self.edge = None
        self.compat = None
        self.menu = None
        self.arranger = None                     # arrange.Arranger, made on the first Cascade / … (Undo)
        self._services()
        import move
        import autohide
        self.mover = move.Mover(self)
        self.autohide = autohide.AutoHide(self)
        import logostate
        self.logo = logostate.Engine(self._logo_changed, log)     # logo states; lives across reloads
        import logorules
        self.logo_rules = None                        # (made once the window list is there: see below)
        st = self._preset_state()                     # the active preset survives a taskbar restart
        self.preset = st.get("active") if isinstance(st.get("active"), str) and st.get("active") not in ("", "normal") else None
        self.add_events(Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.connect("enter-notify-event", lambda _w, ev: ev.detail != Gdk.NotifyType.INFERIOR and self.autohide.entered())
        self.connect("leave-notify-event", lambda _w, ev: ev.detail != Gdk.NotifyType.INFERIOR and self.autohide.left())
        # something dragged onto the line of a hidden bar brings it out
        self.drag_dest_set(Gtk.DestDefaults(0), [], Gdk.DragAction.COPY | Gdk.DragAction.MOVE | Gdk.DragAction.LINK)
        self.connect("drag-motion", lambda *_a: self.autohide.reveal("drag") or False)
        self.build()
        self.show_all()
        try:
            self.logo_rules = logorules.LogoRules(self, log)     # per-program logo patterns (logo-patterns.json)
        except Exception:
            log("logo rules failed to start:\n" + traceback.format_exc())
        if self.cfg.error:
            log("config error:", self.cfg.error)

    def _services(self):
        """Start or stop the two helpers that follow a setting: the hard screen edge and the
        stand-in for the old Xfce panel. Called at start and on every reload."""
        # (auto-hide reserves no space: application windows may use the whole screen)
        want = self.cfg.get("hard_edge", True) is not False and not self.cfg.get("autohide")
        if want and self.edge is None:
            import edge
            self.edge = edge.EdgeGuard(self, log)
        elif not want and self.edge is not None:
            self.edge.stop()
            self.edge = None
            log("hard edge off")
        want = self.cfg.get("xfce_panel_compat", True) is not False
        if want and self.compat is None:
            import panelcompat
            self.compat = panelcompat.PanelCompat(self, log)
        elif not want and self.compat is not None:
            self.compat.stop()
            self.compat = None
            log("xfce panel stand-in off")

    def gtk_scale(self):
        """The whole scale GTK draws the bar at (its monitor's), None before there is a display."""
        display = Gdk.Display.get_default()
        mon = display and (display.get_primary_monitor() or display.get_monitor(0))
        return mon.get_scale_factor() if mon is not None else None

    def apply_setting(self, key, value, rebuild=True):
        """`nfua-taskbar --set`: check the value, change the running taskbar, save. The tray and
        "items" keys go the way the Notification Area Icons window and the clock menu go."""
        import settings
        if self.cfg.error:
            raise settings.Bad("config.json is broken, fix it first: %s" % self.cfg.error)
        value = settings.check(key, value, self.cfg.stored)
        implicit = key == "alignment" and "alignment" not in self.cfg.user
        if not implicit and value == settings.read(self.cfg.stored, key) and key not in ("size", "small_buttons") \
                and not (key.startswith("system_icons.") and value):
            return value
        tray = self.parts.get("tray")
        if key == "items":
            self.set_items(value, rebuild)
        elif key in ("tray.shown", "tray.order", "tray.new_icons") and tray is not None and value is not None:
            tray.apply({key.split(".")[1]: value})
        elif key in ("size", "small_buttons"):
            # Choosing a size (the menu's "Taskbar size ▸") gives the bar that
            # size: a fixed height is dropped, the older key follows.
            size = value if key == "size" else ("small" if value else "normal")
            settings.store(self.cfg, "size", size)
            settings.store(self.cfg, "small_buttons", size == "small")
            if settings.read(self.cfg.stored, "height") not in (None, "auto"):
                settings.store(self.cfg, "height", "auto")
            self._rebuild(rebuild)
        elif key.startswith("system_icons.") and value:
            # turning a system icon on brings its part back onto the bar even when "items" lost it
            import config
            import items as items_mod
            names = items_mod.with_system_icon(self.cfg["items"], key.split(".", 1)[1], config.DEFAULTS["items"])
            if names != list(self.cfg["items"]):
                self.cfg.set_top("items", names)
            settings.store(self.cfg, key, value)
            self._rebuild(rebuild)
        else:
            settings.store(self.cfg, key, value)
            self._rebuild(rebuild)
        log("set %s = %s" % (key, str(value)[:120]))
        return value

    def _rebuild(self, now=True):
        """Build the bar again now, or (several keys in one --set) once at the end."""
        if now:
            self.reload()
        else:
            self._rebuild_pending = True

    def apply_settings(self, values):
        """`nfua-taskbar --set K1=V1 K2=V2 ...`: every value is checked first; one bad value and
        nothing is changed. Then all are applied with ONE rebuild of the bar. Returns {key: value}."""
        import settings
        if self.cfg.error:
            raise settings.Bad("config.json is broken, fix it first: %s" % self.cfg.error)
        if not isinstance(values, dict) or not values or len(values) > 200:
            raise settings.Bad("a JSON object {key: value} with 1 to 200 keys")
        checked = {}
        for key, value in values.items():
            checked[key] = settings.check(str(key), value, self.cfg.stored)
        self._rebuild_pending = False
        done = {}
        for key, value in checked.items():
            done[key] = self.apply_setting(key, value, rebuild=False)
        if self._rebuild_pending:
            self._rebuild_pending = False
            self.reload()
        return done

    # ---- look
    def load_css(self):
        self.sheets.load()

    def _theme_changed(self):
        """The shell-wide dark / light switch was moved (theme.json): the other colour set, and
        the bar is built again so every glyph picture is the one for the new look. Application
        windows of other programs and the taskbar's own Volume Mixer stay open."""
        import look
        if look.mode() == self.sheets.mode:
            # only the accent changed (or nothing): no rebuild, but everything drawn in the accent follows at
            # once, the accent bar on or off: the generated sheet's accent and accent_bar colours, the glow, the logo
            self._apply_glow()
            self._logo_changed()
            return
        log("look: %s" % look.mode())
        self.reload()                                # the Volume Mixer's glyphs are all tinted by the style sheet

    def _file_changed(self, _mon, _file, _other, event, what):
        if event in (Gio.FileMonitorEvent.CHANGED, Gio.FileMonitorEvent.ATTRIBUTE_CHANGED):
            return                                  # wait for the "done" event
        if self._reload_timer:
            GLib.source_remove(self._reload_timer)
        self._reload_timer = GLib.timeout_add(150, self._reload_files, what)

    def _reload_files(self, what):
        import config
        self._reload_timer = 0
        if what == "css":
            self.load_css()
        else:
            try:
                if os.stat(config.CONFIG_FILE).st_mtime_ns == getattr(self.cfg, "saved_at", None):
                    return False                    # our own save (pins, tray order)
            except OSError:
                pass
            self.reload()
        return False

    # ---- parts
    def _logo_changed(self):
        start = self.parts.get("start")
        if start is not None and hasattr(start, "_draw_logo"):
            start._draw_logo()

    def _generated_css(self):
        """The bar's generated sheet: the size / line rules of build(), the preset glow, the hover
        glow, the colors.* overrides."""
        import glow
        start = self.cfg.get("start") or {}
        edge, look_, thick = getattr(self, "_glow_args", ("bottom", "button", None))
        rules = list(getattr(self, "_css_rules", []))
        spec = self.glow_spec()
        if spec:
            rules += glow.steady_css(spec, edge, look_, thick)
        rules += glow.css(start, edge, look_, thick)
        # the shell's accent in force (theme.json), whether the accent bar is on or not: the sliders, the
        # calendar's day, the Shut Down box's button, and accent_bar (the accent bar's tint) are never the
        # style sheets' fixed defaults while another accent is chosen
        import accent
        import look
        shell = glow.accent()
        rules += ["@define-color accent %s;" % shell,
                  "@define-color accent_bar %s;" % accent.palette(shell, look.is_light())["bar"]]
        p = self.accent_palette()
        if p is not None:                              # Show accent colour on the taskbar (before colors.*: those win)
            rules += accent.css_rules(p)
        # the ^ drawn in code (glyphs "drawn", M-36): the style sheets' picture layer off, the bar's line kept
        rules += [".bar .chevron.drawn, .bar .chevron.drawn:hover, .bar .chevron.drawn:active, .bar .chevron.drawn.attention "
                  "{ background-image: none, linear-gradient(@bar_edge, @bar_edge); }",
                  ".bar.w11 .chevron.drawn, .bar.w11 .chevron.drawn:hover, .bar.w11 .chevron.drawn:active, "
                  ".bar.w11 .chevron.drawn.attention { background-image: none; }"]
        for key, names in COLOR_NAMES.items():         # colors.* keys over both looks
            value = (self.cfg.get("colors") or {}).get(key)
            if isinstance(value, str) and value.startswith("#"):
                rules += ["@define-color %s %s;" % (n, value) for n in names]
        return "\n".join(rules) + "\n"

    def accent_palette(self):
        """The accent bar's colours (accent.palette) while Show accent colour on the taskbar is on,
        else None. The accent: colors.accent when set, else the shell's (the common library's theme)."""
        if not self.cfg.get("accent"):
            return None
        import accent
        import glow
        import look
        own = (self.cfg.get("colors") or {}).get("accent")
        colour = own if accent.parse(own) else glow.accent()
        return accent.palette(colour, look.is_light())

    # ---- the active performance preset (the presets wheel: `--logo-state preset-<id> on|off`;
    # its state file ~/.local/state/nfua/presets/state.json: "active", "active_colour", "active_name")
    PRESET_COLOURS = {"max-fps": "#ff374b", "max-smoothness": "#a855f7", "smooth": "#a855f7",
                      "max-beauty": "#38bdf8", "beauty": "#38bdf8"}
    PRESET_NAMES = {"max-fps": "Max FPS", "max-smoothness": "Max Smoothness", "max-beauty": "Max Beauty"}

    @staticmethod
    def preset_file():
        return os.environ.get("NFUA_PRESETS_STATE") or os.path.join(
            os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "nfua", "presets", "state.json")

    def _preset_state(self):
        try:
            with open(self.preset_file(), encoding="utf-8") as f:
                st = json.load(f)
            return st if isinstance(st, dict) else {}
        except (OSError, ValueError):
            return {}

    def preset_colour(self):
        """#rrggbb of the glow for the active preset, or None (none, Normal, or start.preset_glow off)."""
        pid = getattr(self, "preset", None)
        if not pid or not (self.cfg.get("start") or {}).get("preset_glow", True):
            return None
        st = self._preset_state()
        c = st.get("active_colour") if st.get("active") == pid else None
        if isinstance(c, str) and len(c) == 7 and c.startswith("#") and all(x in "0123456789abcdefABCDEF" for x in c[1:]):
            return c.lower()
        if pid in self.PRESET_COLOURS:
            return self.PRESET_COLOURS[pid]
        import glow
        return glow.accent()                           # a saved preset of the user's own: the accent

    def preset_name(self):
        pid = getattr(self, "preset", None)
        if not pid:
            return None
        st = self._preset_state()
        if st.get("active") == pid and isinstance(st.get("active_name"), str) and st["active_name"].strip():
            return st["active_name"].strip()
        return self.PRESET_NAMES.get(pid) or pid.replace("-", " ").title()

    def effects(self):
        """start.logo_effects: false = the plain logo (only the microphone / camera signals)."""
        return bool((self.cfg.get("start") or {}).get("logo_effects", True))

    def glow_spec(self):
        """The steady glow behind the logo now, or None: the winning per-program pattern's glow,
        else the active preset's; nothing with start.logo_effects off."""
        if not self.effects():
            return None
        import glow
        rules = getattr(self, "logo_rules", None)
        p = rules.pattern() if rules is not None else None
        if p and p.get("glow"):
            g = p["glow"]
            colour = glow.accent() if g["colour"] == "accent" else g["colour"]
            return {"colour": colour, "strength": g["strength"], "size": g["size"], "anim": p["anim"],
                    "period_ms": p["period_ms"], "from": "rule"}
        colour = self.preset_colour()
        if colour:
            return {"colour": colour, "strength": glow.strength_of(self.cfg.get("start") or {}) * 100, "size": 100,
                    "anim": "none", "period_ms": 2400, "from": "preset"}
        return None

    def _apply_glow(self):
        """The generated sheet again, Start's "preset" class, and the animation's timer (only while
        an animated glow is on)."""
        self.sheets.set_generated(self._generated_css())
        spec = self.glow_spec()
        start = self.parts.get("start")
        if start is not None and hasattr(start, "set_class"):
            start.set_class("preset", spec is not None)
            start.set_class("preset-dim", False)
        self._stop_glow()
        if spec and spec["anim"] in ("pulse", "breathe") and start is not None:
            def swap():
                st = self.parts.get("start")
                if st is None or not hasattr(st, "has_class"):
                    self._glow_anim = 0
                    return False
                st.set_class("preset-dim", not st.has_class("preset-dim"))
                return True
            self._glow_anim = GLib.timeout_add(max(150, int(spec["period_ms"]) // 2), swap)

    def _stop_glow(self):
        """The animated glow's timer off (a new one is made by _apply_glow when the glow wants it)."""
        if getattr(self, "_glow_anim", 0):
            GLib.source_remove(self._glow_anim)
            self._glow_anim = 0

    def rule_changed(self):
        """The winning per-program rule changed (logorules.LogoRules)."""
        rules = getattr(self, "logo_rules", None)
        p = rules.pattern() if rules is not None else None
        if p is not None:
            self.logo.set_rule(p["squares"], p["off"] if p["off"] == "dark" else None, True)
        else:
            self.logo.set_rule(["base"] * 9, None, False)
        self._apply_glow()

    def set_preset(self, pid):
        """The active preset (None = Normal): Start's steady glow in its colour, its tooltip line."""
        self.preset = pid
        self._apply_glow()
        log("preset: %s" % (pid or "normal"))

    def preset_state(self):
        return {"active": getattr(self, "preset", None), "colour": self.preset_colour(), "name": self.preset_name(),
                "shown": self.preset_colour() is not None, "file": self.preset_file()}

    def logo_state(self, name, word, seconds):
        """`--logo-state NAME on|off [SECONDS]`. Raises ValueError (the one-line reason).
        preset-<id>: the performance preset <id> is on / off (a steady glow behind the logo)."""
        if word not in ("on", "off"):
            raise ValueError("on or off, not %r" % word)
        if not 0 <= seconds <= 86400:
            raise ValueError("seconds: 0 to 86400")
        if name.startswith("preset-") and len(name) > 7:
            pid = name[7:]
            if not all(c.isalnum() or c in "-_" for c in pid) or len(pid) > 64:
                raise ValueError("a preset id: letters, digits, - and _")
            if word == "on":
                self.set_preset(None if pid == "normal" else pid)
            elif getattr(self, "preset", None) == pid:
                self.set_preset(None)
            log("logo state %s %s" % (name, word))
            return
        self.logo.command(name, word == "on", seconds)
        log("logo state %s %s%s" % (name, word, " for %d s" % seconds if seconds else ""))

    def build(self):
        import items
        try:
            self.logo.configure(self.cfg["start"])
        except Exception:
            log("logo states failed to configure:\n" + traceback.format_exc())
        import tasks
        import tray
        import widgets
        edge = self.bar_edge()
        widgets.BAR["edge"] = edge
        vert = edge in ("left", "right")
        ctx = self.get_style_context()
        for e in ("bottom", "top", "left", "right"):
            (ctx.add_class if e == edge else ctx.remove_class)("edge-" + e)
        import look
        w11 = self.cfg.get("style") == "modern"         # (internally "w11": the CSS class and the code's flag)
        widgets.BAR["w11"] = w11
        widgets.BAR["tile"] = __import__("config").tile_size(self.cfg["height"]) if w11 else 40
        (ctx.add_class if w11 else ctx.remove_class)("w11")
        pill = not w11 and self.cfg["tasks"].get("indicator") == "modern"      # the modern indicator, classic style
        run_win = not w11 and (pill or self.cfg["tasks"].get("running_style", "line") == "line")
        (ctx.add_class if pill else ctx.remove_class)("ind-pill")
        (ctx.add_class if run_win else ctx.remove_class)("run-windows")
        look_ = None if w11 else self.cfg["tasks"].get("progress_look", "plain")      # modern: its accent bar
        for name in ("strong", "bright", "plain", "edge", "ink"):
            (ctx.add_class if name == look_ else ctx.remove_class)("prog-" + name)
        # Running line: as long as the bar is high (40 logical = 80 px at height 40), its
        # thickness tasks.running_line_px device px ("auto": height / 20 logical, at least 2 = 4 px at 40 x 2), the
        # active app's line edge to edge and as thick; both running looks (classic keeps its 82 %).
        # This level beats style.css, so every rule that sets a line's size is restated here.
        h = int(self.cfg["height"])
        mon = self.get_display().get_primary_monitor() or self.get_display().get_monitor(0)
        sc = mon.get_scale_factor() if mon is not None else 2
        px = self.cfg["tasks"].get("running_line_px", "auto")
        px = max(2, int(round(h / 20.0))) * sc if px == "auto" else max(1, int(px))   # auto: 4 px at 40 x 2
        t = "%gpx" % (px / float(sc))
        lw = "%dpx" % max(8, int(round(h * 1.0)))
        sel_row = ".bar%s .task.%s"
        sel_side = ".bar%s.edge-left .task.%s, .bar%s.edge-right .task.%s"
        rules = []
        for style, run_w in (("", "82%"), (".run-windows", lw)):
            for kind, length in (("running", run_w), ("attention", run_w), ("active", "100%")):
                rules.append("%s { background-size: %s %s; }" % (sel_row % (style, kind), length, t))
                rules.append("%s { background-size: %s %s; }" % (sel_side % (style, kind, style, kind), t, length))
        self.running_line = (px, t, max(8, int(round(h * 1.0))) * sc)
        # the modern indicator in the classic style: a short pill on the screen side (6 / 16 at a
        # 40 px bar, the active app's the longer one), as the modern style draws it
        run_p, act_p = "%dpx" % max(4, int(round(h * 6 / 40.0))), "%dpx" % max(8, int(round(h * 16 / 40.0)))
        for kind, length in (("running", run_p), ("attention", run_p), ("active", act_p)):
            rules.append("%s { background-size: %s %s; }" % (sel_row % (".run-windows.ind-pill", kind), length, t))
            rules.append("%s { background-size: %s %s; }" % (sel_side % (".run-windows.ind-pill", kind, ".run-windows.ind-pill", kind), t, length))
        thick = int(self.cfg.get("vertical_width") or 80) if edge in ("left", "right") else h
        self._css_rules = rules                         # (kept: a preset change makes the sheet again)
        self._glow_args = (edge, "modern" if w11 else "line" if run_win else "button", thick)
        self.sheets.set_generated(self._generated_css())
        # Show accent colour on the taskbar: in both looks and both styles; the colours come from
        # accent.py through the generated sheet (_generated_css)
        (ctx.add_class if self.cfg.get("accent") else ctx.remove_class)("accent")
        center = (w11 or (not vert and self.rows() == 1)) and self.cfg.get("alignment", "left") == "center"
        widgets.BAR["center"] = center
        grouped = w11 or center
        self._spacers = None
        self._trail = None
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vert else Gtk.Orientation.HORIZONTAL, spacing=0)
        self.box.connect("size-allocate", lambda *_: self.geometry_soon())
        self.outer = self.box
        if not self.cfg.get("locked", True):         # unlocked: the resize handle on the inner edge
            import move
            self.outer = Gtk.Overlay()
            self.outer.add(self.box)
            self.outer.add_overlay(move.handle(self))
        self.add(self.outer)
        self.parts = {}
        self.grips = {}                              # part name -> the grip before it (unlocked only)
        self.strip = None
        names = items.placed(self.cfg["items"], self.cfg.data)
        if grouped:
            # alignment center (classic horizontal single-row or modern): Start, Search, Task View and apps form
            # one group with a spacer on each side so the group sits in the middle of the whole bar
            lead = Gtk.Box()
            trail = Gtk.Box()
            self._trail = trail
            self._spacers = (lead, trail) if center else None
            if center:
                self.box.pack_start(lead, True, True, 0)
        for name in names:
            try:
                if name == "tasks" and self.strip is None:
                    w = self.strip = tasks.TaskStrip(self)
                elif name == "tray" and "tray" not in self.parts:
                    w = tray.Tray(self, name, self.cfg["tray"])
                else:
                    w = items.make(self, name)
            except Exception:
                log("part %r failed to start:\n%s" % (name, traceback.format_exc()))
                continue
            if w is None:
                log("unknown part in config items: %r" % name)
                continue
            if not self.cfg.get("locked", True) and name in ("tasks", "tray"):
                self._grip(name)                     # unlocked: dotted handle before both
            if vert and name not in ("tasks", "tray"):
                turn(w)                              # (the app strip and the tray lay themselves out)
            if w11 and name not in ("tasks", "tray", "peek") and not (name == "search" and getattr(w, "mode", "") == "box"):
                widgets.tile_part(w, name)           # the rounded tile inside the part (the search box is its
                                                     # own pill: its hover is on the pill, M-39)
            self.parts[name] = w
            if name == "start" and hasattr(w, "set_class"):
                w.set_class("preset", self.glow_spec() is not None)       # a steady glow (preset / per-program pattern)
            grow = name == "tasks" and not grouped
            self.box.pack_start(w, grow, grow, 0)
            if grouped and name == "tasks":
                self.box.pack_start(trail, True, True, 0)
        if self.strip is None:                       # keep the right-hand parts on the right
            self.box.pack_start(Gtk.Box(), True, True, 0)
        if not vert and self.rows() > 1:
            # a multi-row bar (M-50): Start, Search, Task View and the system icons are one row high at the
            # top (the app buttons fill the rows, the tray icons wrap into a grid: tray.py),
            # never a button as tall as the whole bar (up to 4 rows: a 480 px hit box)
            row_h = int(self.cfg["height"])
            for name in ("start", "search", "taskview", "network", "volume", "layout", "actioncenter", "battery"):
                w = self.parts.get(name)
                if w is not None:
                    w.set_valign(Gtk.Align.START)
                    w.set_size_request(w.get_size_request()[0], row_h)
        if self._spacers is not None:
            self.box.connect("size-allocate", self._center_group)

    def _center_group(self, box, _alloc):
        """Alignment center: the leading spacer as long as all parts after the group, so that the
        group is centred on the whole bar, not on what is left of it."""
        if self._spacers is None:
            return
        lead, trail = self._spacers
        kids = box.get_children()
        if trail not in kids:
            return
        vert = box.get_orientation() == Gtk.Orientation.VERTICAL
        size = lambda w: w.get_allocated_height() if vert else w.get_allocated_width()     # noqa: E731
        natural = lambda w: (w.get_preferred_height() if vert else w.get_preferred_width())[1]   # noqa: E731
        end = sum(size(w) for w in kids[kids.index(trail) + 1:] if w.get_visible())
        # the group's own length as it would like it (Start, Search, Task View, every app button): the
        # leading spacer may only take what is left after the group and the parts after it, so a full row
        # shrinks it towards 0 instead of squeezing the apps (the last icon clipped, the pager painted over;
        # M-53). Centred while there is room, then nearer the start, then the row pages.
        total = box.get_allocated_height() if vert else box.get_allocated_width()
        group = sum(natural(w) for w in kids[kids.index(lead) + 1:kids.index(trail)] if w.get_visible()) \
            if lead in kids else 0
        lead_len = max(0, min(end, total - group - end)) if total > 1 else end
        want = (-1, lead_len) if vert else (lead_len, -1)
        if tuple(lead.get_size_request()) != want:
            GLib.idle_add(lambda: lead.get_parent() is not None and lead.set_size_request(*want) and False)

    def _grip(self, before):
        from widgets import Cell, vertical
        g = Cell("grip")
        g.set_size_request(*((-1, 8) if vertical() else (8, -1)))
        g.set_tooltip_text(None)
        self.grips[before] = g
        self.box.pack_start(g, False, False, 0)

    def reload(self):
        log("reload")
        from widgets import Flyout
        Flyout.dismiss()
        self.x.ungrab_all()
        import power
        power.close_menu()
        if self.strip is not None:
            self.strip.shutdown()
        if self.outer is not None:
            self.outer.destroy()
        self.cfg.load()
        if self.cfg.error:
            log("config error:", self.cfg.error)
        self.load_css()
        try:
            self._services()
        except Exception:
            log("hard edge / panel stand-in failed to change:\n" + traceback.format_exc())
        self.build()
        self.outer.show_all()
        # the glow's timer follows the new settings (logo_effects off / another rule: no swaps left
        # running on the new Start button), and the new button gets the glow's classes
        self._apply_glow()
        from widgets import collect_soon
        collect_soon()
        self.place()

    def relocate(self, edge=None, rows=None, vertical_width=None, restore=False, done=False):
        """While the pointer moves or resizes the bar (move.py): rebuild it at the new place or size
        at once, without saving and without touching the work area; done=True ends that (the value
        is then saved the usual way, which sets the work area once); restore=True = Esc."""
        if done:
            self._moving = False
            return
        self._moving = not restore
        for key, value in (("edge", edge), ("rows", rows), ("vertical_width", vertical_width)):
            if value is not None:
                self.cfg.data[key] = value
        from widgets import Flyout
        Flyout.dismiss()
        if self.strip is not None:
            self.strip.shutdown()
        if self.outer is not None:
            self.outer.destroy()
        self.build()
        self.outer.show_all()
        self.place()

    def shutdown(self):
        """Leave cleanly: stop helper processes, give the grabbed keys back."""
        self.drop_geometry()
        if getattr(self, "_repark_soon", 0):
            GLib.source_remove(self._repark_soon)
            self._repark_soon = 0
        try:
            if self.strip is not None:
                self.strip.shutdown()
                self.strip = None
            if self.outer is not None:
                self.outer.destroy()
                self.box = self.outer = None
            self.x.ungrab_all()
            self.lockwatch.close()
            screen = getattr(self, "_screen", None)
            for hid in getattr(self, "_screen_handlers", ()):
                if screen is not None and hid and screen.handler_is_connected(hid):
                    screen.disconnect(hid)
            self._screen_handlers = []
            if self.edge is not None:
                self.edge.stop()
                self.edge = None
            if self.compat is not None:
                self.compat.stop()
                self.compat = None
            self.logo.stop()
            self._stop_glow()
            if getattr(self, "logo_rules", None) is not None:    # its window signals, file watch and timer
                self.logo_rules.stop()
                self.logo_rules = None
        except Exception:
            log("error while shutting down:\n" + traceback.format_exc())

    def state_available(self):
        """Names of the parts this bar can show (state()["available"], without building the state)."""
        import items as items_mod
        return list(dict.fromkeys(["tasks", "tray"] + list(items_mod.BUILTIN) + list(self.cfg["custom"])))

    def set_items(self, names, rebuild=True):
        """Choose which parts are on the bar (left to right), save it and rebuild."""
        if self.cfg.error:
            log("set_items refused: config.json is broken: %s" % self.cfg.error)
            return
        import items as items_mod
        import settings
        st = self.state()
        shown = items_mod.placed(self.cfg["items"], self.cfg.data)
        turned_on = [k for k, parts in items_mod.SYSTEM_ICONS.items()
                     if any(p in names for p in parts) and not any(p in shown for p in parts)
                     and not (self.cfg.data.get("system_icons") or {}).get(k, True)]
        for k in turned_on:                      # switched on in a parts list: the system icon is on again
            settings.store(self.cfg, "system_icons." + k, True)
        names = items_mod.merged_items(names, self.cfg["items"], self.cfg.data)
        names = [n for n in dict.fromkeys(str(x) for x in names) if n in st["available"]]
        if names and names != list(self.cfg["items"]):
            self.cfg.set_top("items", names)
            self._rebuild(rebuild)
        elif turned_on:
            self._rebuild(rebuild)

    def refresh_all(self):
        for part in self.parts.values():
            if hasattr(part, "run"):
                part.run()
            elif hasattr(part, "update"):
                part.update()

    def refresh(self, name):
        part = self.parts.get(name)
        if part is not None and hasattr(part, "run"):
            part.run()

    def state(self):
        """Everything the taskbar currently shows, as plain data (taskbar.py --status, tests).
        Rectangles are screen px: [x, y, width, height]."""
        from widgets import Flyout, screen_rect
        import items as items_mod
        import settings
        st = {"running": True, "pid": os.getpid(), "config_error": self.cfg.error,
              "settings": settings.everything(self.cfg.stored), "items": list(self.parts),
              "available": list(dict.fromkeys(["tasks", "tray"] + list(items_mod.BUILTIN) + list(self.cfg["custom"]))),
              "rect": screen_rect(self), "parts": {}, "flyout": None}
        for name, part in self.parts.items():
            st["parts"][name] = screen_rect(part)
            if hasattr(part, "state"):
                st[name] = part.state()
        st["wall"] = self.strip.wall.state() if self.strip is not None else None
        st["health"] = health()
        st["lock_watch"] = self.lockwatch.state()
        import look
        st.update(look.status_fields())
        import power
        st["power"] = power.state()
        st["mixer"] = sys.modules["mixer"].state() if "mixer" in sys.modules else {"open": False}
        if self.edge is not None:
            st["edge"] = self.edge.state()
        st["panel_compat"] = self.compat is not None
        st["running_line"] = ({"px": self.running_line[0], "css": self.running_line[1], "length_px": self.running_line[2]}
                              if hasattr(self, "running_line") else None)
        st["preset"] = self.preset_state()
        st["logo_patterns"] = self.logo_rules.state() if getattr(self, "logo_rules", None) is not None else None
        st["glow_spec"] = self.glow_spec()
        st["accent_bar"] = self.accent_palette()
        import re as _re
        m = _re.search(r"@define-color accent (#[0-9a-fA-F]{6});", self.sheets.generated or "")
        st["accent_in_force"] = m.group(1).lower() if m else None          # the generated sheet's @accent
        st["sizes"] = {"size": self.cfg.get("size", "normal"), "height": int(self.cfg["height"]),
                       "start_logo": self.cfg["start"].get("logo"), "search_icon": self.cfg["search"].get("icon_size"),
                       "taskview_icon": self.cfg["taskview"].get("icon_size"), "icon": self.cfg["tasks"].get("icon_size")}
        st["locked"] = bool(self.cfg.get("locked", True))
        st["autohide"] = self.autohide.state()
        st["mover"] = self.mover.state()
        st["grips"] = {name: screen_rect(g) for name, g in self.grips.items()}
        if self.menu is not None:
            def text(w):
                if isinstance(w, Gtk.Label):
                    return w.get_text()
                for c in (w.get_children() if isinstance(w, Gtk.Container) else []):
                    t = text(c)
                    if t is not None:
                        return t
                return None
            st["menu"] = [("-" if isinstance(it, Gtk.SeparatorMenuItem) else text(it))
                          for it in self.menu.get_children()]
            rows = list(self.menu.get_children())
            st["menu_sub"] = {}
            for it in self.menu.get_children():
                sub = getattr(it, "nfua_sub", None)
                if sub is not None:
                    st["menu_sub"][text(it)] = [("-" if isinstance(c, Gtk.SeparatorMenuItem) else text(c))
                                                for c in sub.get_children()]
                    rows += sub.get_children()
            st["menu_ticked"] = [text(it) for it in rows if getattr(it, "nfua_ticked", False)]
            st["menu_disabled"] = [text(it) for it in rows if not isinstance(it, Gtk.SeparatorMenuItem) and not it.get_sensitive()]
        if Flyout.current is not None:
            st["flyout"] = {"classes": Flyout.current.get_style_context().list_classes(),
                            "rect": screen_rect(Flyout.current)}
        return st

    # ---- place on the screen, reserve the space
    def bar_edge(self):
        e = self.cfg.get("edge", "bottom")
        return e if e in ("bottom", "top", "left", "right") else "bottom"

    def thickness(self):
        """How far the bar reaches into the screen (logical px): its height, or its width on a side."""
        if self.bar_edge() in ("left", "right"):
            return int(self.cfg["vertical_width"])
        return int(self.cfg["height"]) * self.rows()

    def rows(self):
        """Rows of a bar on the bottom or top (at most half the screen high); 1 on a side."""
        if self.bar_edge() in ("left", "right"):
            return 1
        rows = max(1, min(4, int(self.cfg.get("rows", 1) or 1)))
        mon = self.get_display().get_primary_monitor() or self.get_display().get_monitor(0)
        if mon is not None:
            rows = max(1, min(rows, mon.get_geometry().height // 2 // max(1, int(self.cfg["height"]))))
        return rows

    def place(self):
        import widgets
        display = self.get_display()
        mon = display.get_primary_monitor() or display.get_monitor(0)
        if mon is None:
            return
        g = mon.get_geometry()
        scale = mon.get_scale_factor()
        edge, t = self.bar_edge(), self.thickness()
        widgets.BAR["edge"] = edge
        x, y, w, h = {"bottom": (g.x, g.y + g.height - t, g.width, t), "top": (g.x, g.y, g.width, t),
                      "left": (g.x, g.y, t, g.height), "right": (g.x + g.width - t, g.y, t, g.height)}[edge]
        self.set_size_request(w, h)
        self.resize(w, h)
        self._shown_rect = [x * scale, y * scale, w * scale, h * scale]
        nx, ny = self.autohide.position(x, y, w, h, (g.x, g.y, g.width, g.height))
        self._now_rect = [nx * scale, ny * scale, w * scale, h * scale]
        self.move(nx, ny)
        widgets.BAR["rect"] = (x, y, w, h)
        win = self.get_window()
        if win is not None:
            mons = [display.get_monitor(i).get_geometry() for i in range(display.get_n_monitors())]
            screen_w = max(m.x + m.width for m in mons)
            screen_h = max(m.y + m.height for m in mons)
            size = {"bottom": screen_h - (g.y + g.height) + t, "top": g.y + t, "left": g.x + t,
                    "right": screen_w - (g.x + g.width) + t}[edge]
            span = (g.x, g.x + g.width) if edge in ("bottom", "top") else (g.y, g.y + g.height)
            full_edge = (0, screen_w) if edge in ("bottom", "top") else (0, screen_h)
            legacy_size = False if (len(mons) > 1 and (size != t or span != full_edge)) else t * scale
            if self.autohide.on:                     # hidden or not, it reserves nothing
                self.x.set_strut(win.get_xid(), edge, 0, 0, 0)
            elif not self._moving:                   # while the pointer holds the bar: once, at the end
                self.x.set_strut(win.get_xid(), edge, size * scale, span[0] * scale, span[1] * scale - 1,
                                 legacy_size=legacy_size)
            self.geometry_soon()
            self.repark_xembed_soon()
            if self.edge is not None and not self._moving:   # the hard edge (edge.py)
                self.edge.set_area(edge, (x * scale, y * scale, w * scale, h * scale),
                                    (g.x * scale, g.y * scale, g.width * scale, g.height * scale),
                                    (screen_w * scale, screen_h * scale))

    def _configured(self, _w, _ev):
        self.repark_xembed_soon()
        return False

    def repark_xembed_soon(self):
        """Keep docked XEmbed holders behind the bar's current spot after moves or resizes."""
        if not getattr(self, "_repark_soon", 0):
            self._repark_soon = GLib.idle_add(self._repark_xembed, priority=GLib.PRIORITY_LOW)

    def _repark_xembed(self):
        self._repark_soon = 0
        tray = self.parts.get("tray")
        if tray is not None and getattr(tray, "xembed", None) is not None:
            tray.xembed.repark_all()
        return False

    # ---- the geometry other programs follow (Start menu, Search, Action Center, desktop, …)
    def geometry(self):
        """The bar as the shell needs it, screen px. See GEOMETRY_FILE. Worked out from where place()
        put the bar and where each part sits inside it: no question to the X server (it runs after
        every change of the layout, e.g. the solar clock's text, and must not wake the bar more)."""
        def screen_rect(widget):
            if widget is None or not widget.get_mapped():
                return None
            pos = widget.translate_coordinates(self, 0, 0)
            if not pos:
                return None
            x, y = tuple(pos)[-2:]
            a = widget.get_allocation()
            return [now[0] + x * sc, now[1] + y * sc, a.width * sc, a.height * sc]
        display = self.get_display()
        mon = display.get_primary_monitor() or display.get_monitor(0)
        if mon is None or self.get_window() is None:
            return None
        sc = mon.get_scale_factor()
        g = mon.get_geometry()
        m = [g.x * sc, g.y * sc, g.width * sc, g.height * sc]
        now = getattr(self, "_now_rect", None)
        if now is None or not self.get_mapped():
            return None
        shown = getattr(self, "_shown_rect", None) or now
        dx, dy = shown[0] - now[0], shown[1] - now[1]          # parts: where they are when shown
        x0, y0 = max(now[0], m[0]), max(now[1], m[1])          # rect: what is on the screen now
        x1, y1 = min(now[0] + now[2], m[0] + m[2]), min(now[1] + now[3], m[1] + m[3])
        rect = [x0, y0, max(0, x1 - x0), max(0, y1 - y0)]
        edge = self.bar_edge()
        t = shown[3] if edge in ("bottom", "top") else shown[2]
        if self.autohide.on:
            t = 0                                               # nothing reserved
        work = {"bottom": [m[0], m[1], m[2], m[3] - t], "top": [m[0], m[1] + t, m[2], m[3] - t],
                "left": [m[0] + t, m[1], m[2] - t, m[3]], "right": [m[0], m[1], m[2] - t, m[3]]}[edge]
        parts = {}
        for name in GEOMETRY_PARTS:
            part = self.parts.get(name)
            r = screen_rect(part) if part is not None and part.get_mapped() else None
            if r:
                parts[name] = [r[0] + dx, r[1] + dy, r[2], r[3]]
        # (visible is not on screen: a pager or ^ set visible inside a part that is not mapped yet, or
        # any more, has no place; without the check the whole file was skipped with a TypeError)
        if self.strip is not None and getattr(self.strip, "pager", None) is not None and self.strip.pager.get_visible():
            r = screen_rect(self.strip.pager)
            if r:
                parts["pager"] = [r[0] + dx, r[1] + dy, r[2], r[3]]
        tray = self.parts.get("tray")
        if tray is not None and getattr(tray, "chevron", None) is not None and tray.chevron.get_visible():
            r = screen_rect(tray.chevron)
            if r:
                parts["chevron"] = [r[0] + dx, r[1] + dy, r[2], r[3]]
        # "scale": screen px per logical px of the shell scale in force (2 at 200 %, 1.5 at 150 %:
        # GTK draws at the whole "gtk_scale" 1 and the bar's sizes are 1.5 x bigger, config.fractional_scale)
        mult = float(self.cfg.get("_scale_mult") or 1.0)
        eff = sc * mult
        return {"version": 1, "pid": os.getpid(), "scale": int(eff) if eff == int(eff) else round(eff, 4),
                "gtk_scale": sc, "monitor": m,
                # the look: "classic" / "modern" (H-21: the older key "style" with its old values is gone)
                "edge": edge, "look": self.cfg.get("style", "classic"),
                "alignment": "center" if getattr(self, "_spacers", None) is not None else "left",
                "locked": bool(self.cfg.get("locked", True)), "small_buttons": self.cfg.get("size") == "small",
                "size": self.cfg.get("size", "normal"), "height": int(self.cfg["height"]),
                "rect": rect, "shown_rect": shown,
                "autohide": {"on": self.autohide.on, "shown": self.autohide.shown or not self.autohide.on},
                "workarea": work, "popups_open": {"bottom": "up", "top": "down", "left": "right", "right": "left"}[edge],
                "parts": parts}

    def geometry_soon(self):
        """Write the geometry once the layout has settled (after this round of size changes)."""
        if not self._geometry_soon:
            self._geometry_soon = GLib.idle_add(self._write_geometry, priority=GLib.PRIORITY_LOW)

    def _write_geometry(self):
        self._geometry_soon = 0
        try:
            data = self.geometry()
            if data is None:
                return False
            text = json.dumps(data, sort_keys=True)
            if text == self._geometry:
                return False                         # nothing changed: no write, nobody woken
            for path in GEOMETRY_FILES:
                os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
                tmp = "%s.%d.tmp" % (path, os.getpid())
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(json.dumps(data, indent=1, sort_keys=True) + "\n")
                os.replace(tmp, path)
            self._geometry = text
        except Exception:
            log("geometry file not written:\n" + traceback.format_exc())
        return False

    def drop_geometry(self):
        """No taskbar, no file: readers fall back to _NET_WORKAREA."""
        for path in GEOMETRY_FILES:
            try:
                with open(path, encoding="utf-8") as f:
                    if json.load(f).get("pid") != os.getpid():
                        continue                     # another copy's file
                os.remove(path)
            except (OSError, ValueError):
                pass

    def _asked_to_close(self, *_a):
        """Alt+F4 on the taskbar (the window manager asks it to close): the Shut Down NFUA OS box."""
        import power
        power.show_dialog(self.cfg, self.x)
        return True

    # ---- right-click on the bar
    def _press(self, _w, ev):
        from widgets import Flyout
        Flyout.dismiss()
        if self.strip is not None:
            self.strip.list.hide_now()
        if ev.button == 3 and ev.type == Gdk.EventType.BUTTON_PRESS:
            self.context_menu(self, ev)
            return True
        if ev.button == 1 and ev.type == Gdk.EventType.BUTTON_PRESS and self.mover.press(ev, "move"):
            return True                              # unlocked: an empty spot moves the bar
        return False

    def _set(self, key, value):
        """A choice of the bar menu: the same path as `nfua-taskbar --set` (checked, saved, applied)."""
        try:
            self.apply_setting(key, value)
        except Exception:
            log("%s from the menu failed:\n%s" % (key, traceback.format_exc()))

    def _show_taskview(self, on):
        self._set("taskview.shown", bool(on))

    def arrange(self, kind):
        """Cascade / stacked / side by side ("undo" puts the windows back)."""
        import arrange
        if self.arranger is None:
            self.arranger = arrange.Arranger(self.x)
        n = self.arranger.undo() if kind == "undo" else self.arranger.arrange(kind, self.get_scale_factor())
        log("windows %s: %d" % (kind, n))
        return n

    def context_menu(self, anchor, event, extra=None):
        """Taskbar right-click menu. extra: entries of the part that was right-clicked, shown on top.
        Rows carry .nfua_ticked (a tick or the dot of the chosen one) for --status."""
        import apps
        import arrange
        import config
        import look
        import power
        from widgets import menu_item
        tick, dot = look.icon(os.path.join(look.ICONS, "check.png")), look.icon(os.path.join(look.ICONS, "dot.png"))

        def row(label, callback, ticked=None, mark=None):
            it = menu_item(label, callback, (mark or tick) if ticked else None, indent=True)
            it.nfua_ticked = bool(ticked)
            return it

        def submenu(label, rows):
            head = menu_item(label, None, indent=True)
            sub = Gtk.Menu()
            sub.set_reserve_toggle_size(False)
            sub.get_style_context().add_class("barmenu")
            for r in rows:
                sub.append(r)
            sub.show_all()
            head.set_submenu(sub)
            head.nfua_sub = sub
            return head

        menu = Gtk.Menu()
        menu.set_reserve_toggle_size(False)      # no empty gutter left of the icons
        for item in extra or []:
            menu.append(item)
        if extra:
            menu.append(Gtk.SeparatorMenuItem())
        mode = self.cfg["search"].get("mode", "icon")
        menu.append(submenu("Search", [row(label, lambda v=value: self._set("search.mode", v), mode == value, dot)
                                       for label, value in (("Hidden", "hidden"), ("Show search icon", "icon"),
                                                            ("Show search box", "box"))]))
        shown = bool(self.cfg["taskview"].get("shown", True))
        menu.append(row("Show Task View button", lambda: self._show_taskview(not shown), shown))
        menu.append(Gtk.SeparatorMenuItem())
        undo = self.arranger.undo_label() if self.arranger is not None else None
        if undo:
            menu.append(row(undo, lambda: self.arrange("undo")))
        for kind in ("cascade", "stacked", "side"):
            menu.append(row(arrange.LABELS[kind], lambda k=kind: self.arrange(k)))
        menu.append(row("Show open windows" if self.x.showing_desktop() else "Show the desktop",
                        self.x.toggle_show_desktop))
        menu.append(Gtk.SeparatorMenuItem())
        m = self.cfg["menu"]
        if m.get("task_manager"):
            menu.append(row("Task Manager", lambda: apps.spawn(m["task_manager"])))
            menu.append(Gtk.SeparatorMenuItem())
        locked = bool(self.cfg.get("locked", True))
        menu.append(row("Lock the taskbar", lambda: self._set("locked", not locked), locked))
        # three choices that open to the side, the current one marked (user, 2026-11-20)
        size = self.cfg.get("size", "normal")
        menu.append(submenu("Taskbar size", [row(label, lambda v=value: self._set("size", v), size == value, dot)
                                             for label, value in (("Small", "small"), ("Medium", "normal"), ("Large", "large"))]))
        style = self.cfg.get("style", "classic")
        menu.append(submenu("Taskbar style", [row(label, lambda v=value: self._set("style", v), style == value, dot)
                                              for label, value in (("Classic", "classic"), ("Modern", "modern"))]))
        can_center = (style == "modern") or (self.bar_edge() in ("top", "bottom") and self.rows() == 1)
        align = self.cfg.get("alignment", "left") if can_center else "left"
        rows_ = [row("Left", lambda: self._set("alignment", "left"), align == "left", dot),
                 row("Centered", lambda: self._set("alignment", "center"), align == "center", dot)]
        if not can_center:
            rows_[1].set_sensitive(False)
            rows_[1].set_tooltip_text(
                "Centered icons are only available on top or bottom bars"
                if self.bar_edge() in ("left", "right")
                else "Centered icons in Classic style require a single-row taskbar")
        menu.append(submenu("Icon position", rows_))
        ind = self.cfg["tasks"].get("indicator", "classic")
        menu.append(submenu("Running app indicator", [row(label, lambda v=value: self._set("tasks.indicator", v), ind == value, dot)
                                                      for label, value in (("Classic", "classic"), ("Modern", "modern"))]))

        def edit(path, starter):
            os.makedirs(config.CONFIG_DIR, exist_ok=True)
            if not os.path.exists(path):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(starter)
            apps.spawn([m.get("settings_editor") or "xdg-open", path])
        # the notification area, easy to find (user 2026-11-19): its icons window and the
        # system icons switches (the same system_icons.* keys as Settings > Taskbar)
        if m.get("tray_settings"):
            menu.append(row("Customize notification area icons...", lambda: apps.spawn(m["tray_settings"])))
        import battery
        import items as items_mod
        on = self.cfg.data.get("system_icons") or {}
        available = set(self.state_available())
        menu.append(submenu("Turn system icons on or off", [
            row(label, lambda k=k: self._set("system_icons." + k, not on.get(k, True)), on.get(k, True))
            for k, label in SYSTEM_ICON_LABELS
            if any(p in available for p in items_mod.SYSTEM_ICONS[k])
            and (k != "battery" or battery.present())]))
        more = []
        if power.available(m.get("taskbar_settings")):       # the Settings window's Taskbar page
            menu.append(row("Taskbar settings", lambda: apps.spawn(m["taskbar_settings"])))
            more.append(row("Taskbar config file", lambda: edit(config.CONFIG_FILE, "{\n}\n")))
        else:
            menu.append(row("Taskbar settings", lambda: edit(config.CONFIG_FILE, "{\n}\n")))
        if power.available(m.get("start_settings")):         # the Settings window's Start menu page (M-135)
            menu.append(row("Start menu settings", lambda: apps.spawn(m["start_settings"])))
        more.append(row("Taskbar style (CSS, expert)", lambda: edit(
            config.USER_CSS, "/* Your changes to the taskbar look. The full stylesheet to copy rules from:\n"
                             "   %s\n   Saved changes show at once. */\n" % config.DEFAULT_CSS)))
        more.append(row("Reload taskbar", self.reload))
        menu.append(submenu("More", more))
        menu.get_style_context().add_class("barmenu")
        menu.show_all()
        menu.attach_to_widget(self, None)

        def closed(mm):
            if self.menu is mm:
                self.menu = None
            GLib.idle_add(lambda: (mm.detach(), mm.destroy()) and False)
        menu.connect("deactivate", closed)
        self.menu = menu
        menu.popup_at_pointer(event)


def turn(part):
    """A part made for a horizontal bar, laid out for a vertical one: its fixed width becomes its
    height, side margins become top / bottom ones, rows of things become columns. Text stays
    upright."""
    w, h = part.get_size_request()
    if w > 0 or h > 0:
        part.set_size_request(h, w)

    def walk(widget):
        s, e = widget.get_margin_start(), widget.get_margin_end()
        t, b = widget.get_margin_top(), widget.get_margin_bottom()
        if s or e or t or b:
            widget.set_margin_start(t)
            widget.set_margin_end(b)
            widget.set_margin_top(s)
            widget.set_margin_bottom(e)
        if type(widget) is Gtk.Box and widget.get_orientation() == Gtk.Orientation.HORIZONTAL:
            widget.set_orientation(Gtk.Orientation.VERTICAL)
        if isinstance(widget, Gtk.Container):
            for c in widget.get_children():
                walk(c)
    child = part.get_child() if isinstance(part, Gtk.Bin) else None
    if child is not None:
        walk(child)
    elif type(part) is Gtk.Box:
        for c in part.get_children():
            walk(c)


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.bar = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self._sweep_pictures()
        def dump(_a, p):
            """Write what the bar shows as JSON for `--status` / the tray settings window. Any program
            on the session bus can call this, so the file is only ever created new (never replaces
            or follows anything), as <private temp folder>/state.json in a folder the caller made."""
            import json
            import stat
            import tempfile
            path = p.get_string()
            folder = os.path.dirname(path)
            roots = {os.path.realpath(tempfile.gettempdir()), os.path.realpath(os.environ.get("XDG_RUNTIME_DIR") or "/nonexistent")}
            try:
                from nfua_common import apps as common_apps
                prefixes = tuple(n + "-" for a in ("nfua-taskbar", "nfua-tray") for n in common_apps.names(a, "command"))
            except Exception:
                prefixes = ("nfua-taskbar-", "nfua-tray-")
            try:
                st = os.lstat(folder)
                ok = (os.path.basename(path) == "state.json" and os.path.isabs(path)
                      and os.path.basename(folder).startswith(prefixes)
                      and os.path.dirname(os.path.realpath(folder)) in roots and os.path.realpath(folder) == folder
                      and stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077)
                if not ok:
                    log("status request refused: not a private temp folder")
                    return
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(self.bar.state() if self.bar else {}, f, indent=1, default=str)
            except OSError as e:
                log("status request failed: %s" % e.strerror)
        def restart(*_a):
            """Replace this process by a fresh one: same PID, environment and systemd scope, so the
            launcher and everything started from the taskbar are untouched."""
            log("restart")
            if self.bar is not None:
                self.bar.shutdown()
            sys.stdout.flush()
            os.execv(sys.executable, [sys.executable, os.path.join(HERE, "taskbar.py")])
        def from_json(handler):
            def run(_a, p):
                import json
                text = p.get_string()
                try:
                    if len(text) > 262144:
                        raise ValueError("too long")
                    data = json.loads(text)
                except (ValueError, RecursionError) as e:
                    log("bad request: %s" % str(e)[:120])
                    return
                if self.bar is not None:
                    handler(data)
            return run

        def tray_set(data):
            tray = self.bar.parts.get("tray")
            if tray is not None and isinstance(data, dict):
                tray.apply(data)

        def items_set(data):
            if isinstance(data, list):
                self.bar.set_items(data)

        def set_one(data):
            import settings
            try:
                self.bar.apply_setting(str(data["key"]), data["value"])
            except (settings.Bad, KeyError, TypeError) as e:
                log("set refused: %s" % str(e)[:200])

        def pin(_a, p, on):
            strip = self.bar.strip if self.bar else None
            if strip is not None:
                ok = strip.pin_named(p.get_string()) if on else strip.unpin_named(p.get_string())
                log("%s %s: %s" % ("pin" if on else "unpin", p.get_string(), "done" if ok else "not found"))
        def winx(*_a):
            import power
            if self.bar is not None:
                power.open_menu(self.bar)

        def shutdown_dialog(_a=None, p=None):
            import power
            if self.bar is not None:
                power.show_dialog(self.bar.cfg, self.bar.x, choice=p.get_string() if p is not None else None)
        def open_mixer(*_a):
            import mixer
            if self.bar is not None:
                mixer.show(self.bar.cfg, self.bar.index)
        def hook_call(_conn, _sender, _path, _iface, method, params, invocation):
            """The hooks that answer (wire.HOOKS): Status and Set, on the taskbar's own loop."""
            import json
            import settings
            if method == "SetMany":
                (text,) = params.unpack()
                try:
                    if self.bar is None:
                        raise settings.Bad("the taskbar is still starting")
                    if len(text) > 262144:
                        raise ValueError("too long")
                    done = self.bar.apply_settings(json.loads(text))
                    reply = (True, json.dumps(done, ensure_ascii=False))
                except (settings.Bad, ValueError, TypeError, RecursionError) as e:
                    log("set refused: %s" % str(e)[:200])
                    reply = (False, " ".join(str(e).split())[:400])
                invocation.return_value(GLib.Variant("(bs)", reply))
                return
            if method == "LogoState":
                name, word, seconds = params.unpack()
                try:
                    if self.bar is None:
                        raise ValueError("the taskbar is still starting")
                    self.bar.logo_state(name, word, seconds)
                    reply = (True, "")
                except ValueError as e:
                    reply = (False, " ".join(str(e).split())[:400])
                invocation.return_value(GLib.Variant("(bs)", reply))
                return
            if method == "ReleaseGrabs":
                import lockwatch
                (why,) = params.unpack()
                closed = lockwatch.release(" ".join(str(why).split())[:80] or "ReleaseGrabs")
                invocation.return_value(GLib.Variant("(as)", (closed,)))
                return
            if method == "Status":
                text = json.dumps(self.bar.state() if self.bar else {}, indent=1, default=str)
                invocation.return_value(GLib.Variant("(s)", (text,)))
                return
            key, text = params.unpack()
            try:
                if self.bar is None:
                    raise settings.Bad("the taskbar is still starting")
                if len(text) > 262144:
                    raise ValueError("too long")
                value = self.bar.apply_setting(key, json.loads(text))
                reply = (True, json.dumps(value, ensure_ascii=False))
            except (settings.Bad, ValueError, TypeError, RecursionError) as e:
                log("set refused: %s" % str(e)[:200])
                reply = (False, " ".join(str(e).split())[:400])
            invocation.return_value(GLib.Variant("(bs)", reply))
        conn = self.get_dbus_connection()
        if conn is not None:
            info = Gio.DBusNodeInfo.new_for_xml(wire.HOOKS_XML).interfaces[0]
            register = getattr(conn, "register_object_with_closures2", None) or conn.register_object
            register(self.get_dbus_object_path(), info, hook_call, None, None)
        for name, ptype, cb in (("quit", None, lambda *_: self.quit()),
                                ("mixer", None, open_mixer),
                                ("winx", None, winx),
                                ("shutdown-dialog", None, shutdown_dialog),
                                ("shutdown-dialog-at", GLib.VariantType("s"), shutdown_dialog),
                                ("pin", GLib.VariantType("s"), lambda a, p: pin(a, p, True)),
                                ("unpin", GLib.VariantType("s"), lambda a, p: pin(a, p, False)),
                                ("tray-set", GLib.VariantType("s"), from_json(tray_set)),
                                ("items-set", GLib.VariantType("s"), from_json(items_set)),
                                ("set", GLib.VariantType("s"), from_json(set_one)),
                                ("restart", None, lambda *_: GLib.idle_add(restart)),
                                ("dump", GLib.VariantType("s"), dump),
                                ("reload", None, lambda *_: self.bar and self.bar.reload()),
                                ("refresh", GLib.VariantType("s"),
                                 lambda _a, p: self.bar and self.bar.refresh(p.get_string()))):
            act = Gio.SimpleAction.new(name, ptype)
            act.connect("activate", cb)
            self.add_action(act)

    @staticmethod
    def _sweep_pictures():
        """Remove picture files a killed taskbar left in the runtime folder."""
        import glob
        folder = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or GLib.get_user_cache_dir(), "nfua", "taskbar")
        for path in glob.glob(os.path.join(folder, "pic-*.png")):
            try:
                pid = int(os.path.basename(path).split("-")[1])
                if not os.path.exists("/proc/%d" % pid) or pid == os.getpid():
                    os.remove(path)
            except (ValueError, OSError, IndexError):
                pass

    def do_shutdown(self):
        if self.bar is not None:
            self.bar.shutdown()
            log("stopped")
        Gtk.Application.do_shutdown(self)

    def do_activate(self):
        if self.bar is None:
            self.bar = Bar(self)
            log("started in %d ms, pid %d, display %s" % ((time.monotonic() - _T0) * 1000, os.getpid(),
                                                         os.environ.get("DISPLAY")))


def _excepthook(etype, value, tb):
    log("unhandled error:\n" + "".join(traceback.format_exception(etype, value, tb)))


def _reap_inherited():
    """After a --restart exec, children of the old image that already exited are ours to
    collect (GLib only watches children it started itself). Running ones are left alone."""
    while True:
        try:
            pid, _st = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return
        if pid == 0:
            return


STALL = {"max_ms": 0.0, "over_50ms": 0, "last": 0.0, "on": False, "where": {}}


class Log:
    """The log file as sys.stdout / sys.stderr. Keeps itself small: starts a new file at 1 MB
    (the old one stays as .1) and, if something repeats without end (a broken tray program can
    cause a line per signal), writes at most 300 lines a minute."""

    def __init__(self, path):
        self.path = path
        self.f = open(path, "a", buffering=1, encoding="utf-8", errors="replace")
        self.minute, self.lines, self.dropped = 0, 0, 0

    def write(self, text):
        now = int(time.monotonic() // 60)
        if now != self.minute:
            if self.dropped:
                self.f.write("%s ... %d more lines in that minute left out\n" % (time.strftime("%F %T"), self.dropped))
            self.minute, self.lines, self.dropped = now, 0, 0
        self.lines += text.count("\n")
        if self.lines > 300:
            self.dropped += text.count("\n")
            return len(text)
        return self.f.write(text)

    def flush(self):
        self.f.flush()

    def fileno(self):
        return self.f.fileno()

    def isatty(self):
        return False

    def rotate(self):
        try:
            if os.path.getsize(self.path) > 1 << 20:
                old = self.f
                os.replace(self.path, self.path + ".1")
                self.f = open(self.path, "a", buffering=1, encoding="utf-8", errors="replace")
                faulthandler.enable(self.f)
                old.close()
        except OSError:
            pass


def _housekeeping():
    """Every few minutes: free thrown-away widgets, keep the log small."""
    import gc
    gc.collect()
    if isinstance(sys.stdout, Log):
        sys.stdout.rotate()
    return True


def _stall_sampler():
    """NFUA_TASKBAR_STALL=1: a second thread notes what the main thread is doing whenever the
    main loop has not turned for 40 ms, to show where the time goes."""
    import threading
    main = threading.main_thread().ident

    def run():
        while True:
            time.sleep(0.02)
            if STALL["last"] and time.monotonic() - STALL["last"] > 0.04:
                frame = sys._current_frames().get(main)
                names = []
                while frame is not None and len(names) < 4:
                    if frame.f_code.co_filename.startswith(HERE_DIR):
                        names.append("%s:%s:%d" % (os.path.basename(frame.f_code.co_filename), frame.f_code.co_name, frame.f_lineno))
                    frame = frame.f_back
                key = " < ".join(names) or "(inside GTK / X)"
                STALL["where"][key] = STALL["where"].get(key, 0) + 1
    threading.Thread(target=run, daemon=True).start()


def _stall_watch():
    """NFUA_TASKBAR_STALL=1 (tests): measure how long the main loop was ever busy in one go."""
    now = time.monotonic()
    if STALL["last"]:
        gap = (now - STALL["last"]) * 1000 - 5
        if gap > STALL["max_ms"]:
            STALL["max_ms"] = gap
        if gap > 50:
            STALL["over_50ms"] += 1
    STALL["last"] = now
    return True


def health():
    """Numbers that should stay flat over a long session (shown in --status)."""
    out = {"rss_mb": 0.0, "fds": 0, "threads": 0, "children": 0, "loaders": 0}
    try:
        with open("/proc/self/status") as f:
            for ln in f:
                if ln.startswith("VmRSS:"):
                    out["rss_mb"] = round(int(ln.split()[1]) / 1024, 1)
                elif ln.startswith("Threads:"):
                    out["threads"] = int(ln.split()[1])
        out["fds"] = len(os.listdir("/proc/self/fd"))
        with open("/proc/self/task/%d/children" % os.getpid()) as f:
            out["children"] = len(f.read().split())
        # GTK's image loader (glycin's gly-hdl-loader, started by any thread) holds a socket and
        # pipes of ours until it leaves by itself, ~30 s after its last picture (more under load)
        kids = []
        for t in os.listdir("/proc/self/task"):
            try:
                with open("/proc/self/task/%s/children" % t) as f:
                    kids += f.read().split()
            except OSError:
                pass
        for k in set(kids):
            try:
                with open("/proc/%s/comm" % k) as f:
                    if f.read().startswith("gly"):
                        out["loaders"] += 1
            except OSError:
                pass
    except (OSError, ValueError):
        pass
    if STALL["on"]:
        import collections
        import gc
        gc.collect()
        counts = collections.Counter(type(o).__name__ for o in gc.get_objects())
        out["objects"] = {k: counts[k] for k in ("WindowRow", "Picture", "TaskButton", "Group", "TrayIcon", "Item", "XItem",
                                                 "Cell", "Pixbuf", "CssProvider", "Window", "dict", "function", "bytes", "bytearray")}
        out["gc_total"] = sum(counts.values())
        out["where"] = dict(sorted(STALL["where"].items(), key=lambda kv: -kv[1])[:8])
        kinds = collections.Counter()
        for fd in os.listdir("/proc/self/fd"):
            try:
                link = os.readlink("/proc/self/fd/" + fd)
            except OSError:
                continue
            kinds[link.split(":[")[0].split("/")[1] if link.startswith("/") else link.split(":[")[0].split(":")[0]] += 1
        out["fd_kinds"] = dict(kinds)
        names = collections.Counter()
        for t in os.listdir("/proc/self/task"):
            try:
                with open("/proc/self/task/%s/comm" % t) as f:
                    names[f.read().strip()] += 1
            except OSError:
                pass
        out["thread_names"] = dict(names)
        out["max_stall_ms"] = round(STALL["max_ms"], 1)
        out["stalls_over_50ms"] = STALL["over_50ms"]
    return out


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd in ("-h", "--help"):
        print(__doc__)
        return 0
    if cmd in remote.WORDS:
        return remote.main(argv)
    if cmd:                                      # not a silent second start: say what is wrong
        print("nfua-taskbar: unknown option %r (see nfua-taskbar --help)" % cmd, file=sys.stderr)
        return 2
    _reap_inherited()
    app = App()
    GLib.set_prgname("nfua-taskbar")
    if not sys.stdout.isatty() and not os.environ.get("NFUA_TASKBAR_NO_LOG"):
        # Python-level output goes to the log file. File descriptors 1/2 are left alone on
        # purpose: programs started from the taskbar inherit them and must not write into our log.
        try:
            os.makedirs(os.path.dirname(LOG), exist_ok=True)
            if os.path.exists(LOG) and os.path.getsize(LOG) > 1 << 20:
                os.replace(LOG, LOG + ".1")
            sys.stdout = sys.stderr = Log(LOG)
        except OSError:
            pass
    faulthandler.enable(sys.stderr)
    sys.excepthook = _excepthook
    try:
        gi.require_version("GLibUnix", "2.0")
        from gi.repository import GLibUnix
        add_signal = GLibUnix.signal_add
    except (ValueError, ImportError):
        add_signal = GLib.unix_signal_add
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        add_signal(GLib.PRIORITY_DEFAULT, sig, lambda: app.quit() or False)
    if os.environ.get("NFUA_TASKBAR_STALL"):
        STALL["on"] = True
        GLib.timeout_add(5, _stall_watch)
        _stall_sampler()
    GLib.timeout_add_seconds(180, _housekeeping)
    return app.run(argv[:1])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
