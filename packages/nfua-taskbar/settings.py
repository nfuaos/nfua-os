"""The settings other programs may read and change: `nfua-taskbar --get KEY`, `--set KEY VALUE`,
and the "settings" block of `--status`.

A key is the path in config.json with dots: "height", "tasks.button_width", "tray.new_icons".
Values are checked here (type, range, allowed words) before anything is saved. Settings that hold a
command or a path the taskbar would run (start.command, clock.command, menu.*, winx, power, custom,
tasks.jump, network.settings, network.app, drives.icon, drives.explorer, start.clock_file, volume.mixer, volume.settings, volume.sound, actioncenter.command,
actioncenter.hooks, actioncenter.settings, battery.settings, battery.osd, start.drag_command, start.state_file, taskview.command, taskview.state_file, search.command, search.icon) are not in this list on purpose
(of "power" only the box's layout is):
change those by editing config.json yourself.

No GTK in this file: it is also used when no taskbar is running.
"""
import json
import time

import wire  # noqa: F401  (finds the common library)
from nfua_common import cli

import config

# (battery: a laptop's battery part. The bar puts it in by itself and leaves it out on a machine with
# no battery even when "items" names it (items.placed), so the Notification Area Icons window may
# send back the list the bar shows on a laptop without the whole list being refused)
PARTS = ("start", "search", "taskview", "tasks", "tray", "network", "volume", "layout", "clock", "solarclock", "actioncenter", "peek",
         "battery")


def _int(lo, hi):
    return ("int", lo, hi)


def _num(lo, hi):
    return ("num", lo, hi)


def _auto(lo, hi):
    """A whole number, or "auto" (follows the bar's height in fixed proportions)."""
    return ("auto", lo, hi)


def _words(*w):
    return ("words",) + w


BOOL, TEXT, NAMES, FORMAT = ("bool",), ("text",), ("names",), ("format",)
SIZE, PAD, MS = _int(8, 128), _int(0, 100), _int(0, 60000)

# key -> what it takes, in the short form this file has always used; KEYS (below) holds the
# checking objects made from it: the kinds of nfua_common.cli where they are the same thing
# (bool, whole number, number, word, text, list of names) and cli.Custom for the taskbar's own.
SPEC = {
    "locked": BOOL,
    "small_buttons": BOOL,
    "edge": _words("bottom", "top", "left", "right"),
    "vertical_width": _int(60, 960),
    "rows": _int(1, 4),
    "autohide": BOOL,
    "style": _words("classic", "modern"),
    "alignment": _words("left", "center"),
    "accent": BOOL,
    "glyphs": _words("drawn", "pictures"),
    "size": _words("small", "normal", "large"),
    "height": _auto(24, 200),
    "items": ("items",),
    "search.mode": _words("hidden", "icon", "box"),
    "search.tooltip": TEXT,
    "search.icon_size": _auto(8, 128),
    "search.padding": _auto(0, 100),
    "search.box_width": _int(120, 600),
    "search.box_text": TEXT,
    "start.width": _auto(20, 400),
    "start.tooltip": TEXT,
    "start.logo": _auto(8, 64),
    "start.logo_pattern": ("pattern",),
    "start.logo_colours": ("colours",),
    "start.logo_off": _words("hidden", "dark"),
    "start.logo_gap": _words("narrow", "wide"),
    "start.logo_low_contrast": _words("outline", "shade", "as-is"),
    "start.logo_hover": _words("same", "lit"),
    "start.logo_open": _words("same", "all"),
    "start.logo_states": ("states",),
    "taskview.shown": BOOL,
    "taskview.tooltip": TEXT,
    "taskview.icon_size": _auto(8, 128),
    "taskview.padding": _auto(0, 100),
    "tasks.pinned": NAMES,
    "tasks.button_width": _auto(20, 400),
    "tasks.gap": PAD,
    "tasks.icon_size": _auto(8, 128),
    "tasks.group_click": _words("list", "last", "cycle"),
    "tasks.hover_list": BOOL,
    "tasks.hover_delay_ms": MS,
    "tasks.hover_hide_ms": MS,
    "tasks.list_width": _int(100, 2000),
    "tasks.previews": BOOL,
    "tasks.preview_width": _int(40, 2000),
    "tasks.preview_height": _int(40, 2000),
    "tasks.preview_refresh_ms": _int(100, 60000),
    "tasks.middle_click": _words("new", "close", "none"),
    "tasks.drag_threshold": _int(1, 200),
    "tasks.spring_ms": MS,
    "tasks.drop_files": _words("open", "none"),
    "tasks.super_number_keys": BOOL,
    "tasks.attention_flashes": _int(0, 1000),
    "tasks.this_workspace_only": BOOL,
    "tasks.launch_feedback_ms": MS,
    "tasks.combine": _words("always", "when_full", "never"),
    "tasks.label_width": _int(80, 400),
    "tasks.optical_size": BOOL,
    "tasks.running_style": _words("line", "button"),
    "tasks.indicator": _words("auto", "classic", "modern"),
    "tasks.running_line_px": _auto(1, 20),
    "tasks.icon_scale": ("scales",),
    "tasks.icon_fill": NAMES,
    "tasks.progress": BOOL,
    "tasks.progress_look": _words("dim", "strong", "bright", "plain", "edge", "ink"),
    "tasks.badges": BOOL,
    "tasks.wall": BOOL,
    "tasks.wall_grace_ms": MS,
    "tray.icon_size": SIZE,
    "tray.icon_content": _int(8, 32),
    "start.logo_clock": BOOL,
    "start.logo_camera": BOOL,
    "start.logo_camera_colour": ("colourreq",),
    "start.hover_effect": _words("none", "glow"),
    "start.glow_colour": ("accentcolour",),
    "start.glow_strength": _int(0, 100),
    "start.glow_pulse": BOOL,
    "start.preset_glow": BOOL,
    "start.logo_effects": BOOL,
    "start.logo_privacy": BOOL,
    "start.logo_clock_tick": _words("steady", "blink"),
    "start.logo_clock_centre": ("colourreq",),
    "start.logo_clock_done": ("colourpair",),
    "start.logo_clock_step": _int(40, 2000),
    "colors.background": ("colour",),
    "colors.edge": ("colour",),
    "colors.hover": ("colour",),
    "colors.pressed": ("colour",),
    "colors.running": ("colour",),
    "colors.running_line": ("colour",),
    "colors.active": ("colour",),
    "colors.active_line": ("colour",),
    "colors.text": ("colour",),
    "colors.accent": ("colour",),
    "colors.flyout": ("colour",),
    "drives.enabled": BOOL,
    "drives.autoplay": _words("ask", "open", "nothing"),
    "drives.automount": BOOL,
    "tray.padding": PAD,
    "tray.pitch": _auto(16, 64),
    "tray.shown": ("names", "null"),
    "tray.order": NAMES,
    "tray.new_icons": _words("overflow", "bar"),
    "tray.hide_passive": BOOL,
    "tray.flyout_columns": _int(1, 20),
    "tray.xembed": BOOL,
    "tray.show_all": BOOL,
    "network.icon_size": SIZE,
    "network.padding": PAD,
    "volume.icon_size": SIZE,
    "volume.padding": PAD,
    "volume.step": _int(1, 50),
    "volume.max": _int(10, 200),
    "volume.media_keys": BOOL,
    "volume.osd": BOOL,
    "volume.osd_ms": _int(100, 60000),
    "volume.device_entries": BOOL,
    "volume.flyout_mode": _words("expanded", "simple"),
    "layout.labels": ("labels",),
    "layout.click": _words("list", "next"),
    "layout.padding_left": PAD,
    "layout.padding_right": PAD,
    "clock.time": FORMAT,
    "clock.date": FORMAT,
    "clock.padding": PAD,
    "clock.week_start": _int(0, 6),
    "clock.refresh_minutes": _int(1, 1440),
    "clock.seconds": BOOL,
    "solarclock.lat": ("numnull", -90, 90),
    "solarclock.lon": ("numnull", -180, 180),
    "solarclock.refresh": _int(1, 3600),
    "solarclock.sky_width": _int(8, 400),
    "solarclock.sky_height": _int(8, 200),
    "solarclock.pad_left": PAD,
    "solarclock.gap": PAD,
    "solarclock.pad_right": PAD,
    "actioncenter.icon_size": SIZE,
    "actioncenter.padding_left": PAD,
    "actioncenter.padding_right": PAD,
    "peek.width": _int(0, 100),
    "peek.use_peek": BOOL,
    "peek.hover_ms": MS,
    "system_icons.clock": BOOL,
    "system_icons.volume": BOOL,
    "system_icons.network": BOOL,
    "system_icons.layout": BOOL,
    "system_icons.actioncenter": BOOL,
    "system_icons.battery": BOOL,
    "battery.show_percent": BOOL,
    "power.box_layout": _words("grid", "list"),
    "hard_edge": BOOL,
    "xfce_panel_compat": BOOL,
}


# What each key does (`nfua-taskbar --keys`, the README table): the long form for people reading the
# table; the Settings page uses META (below) through `--keys --json`
DOC = {
    "locked": "Lock the taskbar (unlocked: grips; the bar can be moved and resized)",
    "small_buttons": "Older key: true = size small",
    "edge": "Taskbar location on screen: Bottom / Top / Left / Right",
    "vertical_width": "Width of the bar on the left or right edge",
    "rows": "Rows of the bar on the bottom or top edge (drag its inner edge while unlocked)",
    "autohide": "Automatically hide the taskbar",
    "style": "Taskbar style: classic, or modern (centred apps, rounded tiles, pills)",
    "alignment": "Taskbar alignment: left / center",
    "accent": "Show accent colour on Start, taskbar and action center (the taskbar: a tint of the accent in both looks)",
    "glyphs": "The ^, network, speaker and Action Center icons: drawn (crisp at every scale) / pictures",
    "size": "Taskbar buttons: small (30 px bar, 16 px icons) / normal (40, 24) / large (48, 32); modern style: 30 / 48 / 60",
    "height": "Height of the bar (logical px; 1 px = 2 screen px at 200 %); auto = the size's",
    "items": "The parts, left to right (Search and Task View find their own place)",
    "search.mode": "Search: Hidden / Show search icon / Show search box",
    "search.tooltip": "Tooltip of the Search button",
    "search.icon_size": "Size of the Search glyph",
    "search.padding": "Space on each side of the Search glyph",
    "search.box_width": "Width of the search box",
    "search.box_text": "Text in the empty search box",
    "start.width": "Width of the Start button",
    "start.tooltip": "Tooltip of the Start button",
    "start.logo": "Size of the logo on Start",
    "start.logo_pattern": "Which squares of the Start logo are on (a name or 9 digits 1 / 0, row by row)",
    "start.logo_colours": "Colours of the Start logo: a preset, one colour, or 9 colours row by row",
    "start.logo_off": "Start logo squares that are off: hidden, or drawn dark",
    "start.logo_gap": "Start logo at a size between two crisp grids: narrow or wide gaps",
    "start.logo_low_contrast": "Start logo colours that hardly show on the bar: 1 px outline, shaded, or as they are",
    "start.logo_hover": "Start logo under the pointer / pressed: same, or lit (off squares drawn dark)",
    "start.logo_open": "Start logo while the start menu is open: same, or all squares on",
    "start.logo_states": "Logo states over the built-in mic and game: {name: {squares | pattern + colours, priority, off}}",
    "taskview.shown": "Show Task View button",
    "taskview.tooltip": "Tooltip of the Task View button",
    "taskview.icon_size": "Size of the Task View glyph",
    "taskview.padding": "Space on each side of the Task View glyph",
    "tasks.pinned": "Pinned apps, left to right",
    "tasks.button_width": "Width of an app button",
    "tasks.gap": "Space between app buttons",
    "tasks.icon_size": "Size of the app icons",
    "tasks.group_click": "Click on an app with several windows: list / last window / cycle",
    "tasks.hover_list": "Show the window list when the pointer rests on an app",
    "tasks.hover_delay_ms": "Wait before the window list shows",
    "tasks.hover_hide_ms": "Wait before the window list hides",
    "tasks.list_width": "Width of the window list",
    "tasks.previews": "Small live pictures of the windows in the list",
    "tasks.preview_width": "Width of a window picture",
    "tasks.preview_height": "Height of a window picture",
    "tasks.preview_refresh_ms": "How often the window pictures are renewed",
    "tasks.middle_click": "Middle click on an app: new window / close / nothing",
    "tasks.drag_threshold": "How far a button must be dragged before it moves",
    "tasks.spring_ms": "Hold a dragged file over an app this long to bring its window up",
    "tasks.drop_files": "A file dropped on an app opens with it (open) or not (none)",
    "tasks.super_number_keys": "Win+1 to Win+9 open or switch to the apps",
    "tasks.attention_flashes": "How often an app asking for attention flashes",
    "tasks.this_workspace_only": "Show only the windows of the current desktop",
    "tasks.launch_feedback_ms": "How long a starting app shows as starting",
    "tasks.combine": "Combine taskbar buttons: Always, hide labels / When taskbar is full / Never",
    "tasks.label_width": "Width of a labelled button (when buttons are not combined)",
    "tasks.progress": "Show an app's progress (downloads, renders) on its taskbar button",
    "tasks.progress_look": "How progress looks: plain (default: full colours, no active tint under it) / dim (the first, dark) / strong (full colours over the tint) / bright / edge (a thick bar at the screen edge) / ink (bright, the button sinks into the bar)",
    "tasks.icon_fill": "Apps whose icon's transparent margin is cut away so it fills its slot (launcher id or window class)",
    "tasks.optical_size": "An icon drawn edge to edge is shown one step smaller, to read as big as the others",
    "tasks.running_line_px": "Thickness of the running / active app line in screen px (auto: 4 at height 40, 200 %)",
    "tasks.indicator": "Running app indicator: classic (a line under the whole button) / modern (a short pill under the icon) / auto (the style's own)",
    "tasks.running_style": "How running apps look: line (a short line on the screen side) / button (grey button, line on the inner side)",
    "tasks.icon_scale": "Your own icon size factor per app, e.g. {\"google-chrome\": 0.875} (wins over the automatic step)",
    "tasks.badges": "Show badges on taskbar buttons",
    "tasks.wall": "Keep vanished windows whose process is still running pinned on the taskbar",
    "tasks.wall_grace_ms": "Wait before pinning a vanished window whose process is still running",
    "tray.icon_size": "Size of the notification area icons",
    "colors.background": "Colour: Bar background (both looks; null = the dark / light look's own)",
    "colors.edge": "Colour: The bar's edge line",
    "colors.hover": "Colour: Button under the pointer",
    "colors.pressed": "Colour: Button pressed",
    "colors.running": "Colour: Button of a running app",
    "colors.running_line": "Colour: Line under a running app",
    "colors.active": "Colour: Button of the active (focused) app",
    "colors.active_line": "Colour: Line under the active app",
    "colors.text": "Colour: Text on the bar and in its pop-ups (labels, clock)",
    "colors.accent": "Colour: Accent colour (Start menu open, selections, ticks)",
    "colors.flyout": "Colour: Background of the bar's flyouts and menus",
    "start.hover_effect": "Pointer over Start: none / glow (a soft neon glow behind the logo, fades in and out)",
    "start.glow_colour": "Colour of that glow: accent (the shell's accent colour) or #rrggbb",
    "start.glow_strength": "Strength of the Start hover glow at its centre, 0 to 100",
    "start.glow_pulse": "The Start hover glow breathes slowly while the pointer stays",
    "start.preset_glow": "The active performance preset shows as a steady glow behind the Start logo, in the preset's colour",
    "start.logo_effects": "Start button effects: per-program patterns (logo-patterns.json), states and glows; off = the plain logo, nothing else",
    "start.logo_privacy": "With the Start button effects off: still show a microphone or camera in use on the logo",
    "start.logo_camera": "A camera in use shows on the Start logo (the middle row's left and right squares)",
    "start.logo_camera_colour": "Colour of those squares while a camera is in use (#rrggbb)",
    "start.logo_clock_tick": "Centre of the Start logo while a Clock timer runs: steady (bright) / blink (dims once a second)",
    "start.logo_clock_centre": "Colour of the Start logo's centre square while a Clock timer runs (#rrggbb)",
    "start.logo_clock_done": "Clock time is up: the two colours that take turns sweeping round the Start logo",
    "start.logo_clock_step": "Clock time is up: ms per square of the sweep round the Start logo",
    "start.logo_clock": "Show the Clock app's running timer on the Start logo (a ring that empties; all squares lit when time is up)",
    "drives.enabled": "Safely Remove Hardware and Eject Media icon and AutoPlay for removable drives",
    "drives.autoplay": "AutoPlay when a removable drive is plugged in: ask / open (its folder in the Explorer) / nothing",
    "drives.automount": "Mount a removable drive's volumes when it is plugged in (as the user, through udisks), so its files show and AutoPlay follows",
    "tray.icon_content": "Visible size of a notification area icon's artwork, margins cut away (px of the 32 px slot; 32 = fill it)",
    "tray.padding": "Space on each side of a notification area icon (worked out from tray.pitch)",
    "tray.pitch": "Spacing of the notification area icons, network and volume: auto (24 px classic, 28 modern) or px",
    "tray.shown": "Notification area icons kept on the bar (null = taken once from the Xfce panel)",
    "tray.order": "Order of all known notification area icons",
    "tray.new_icons": "Where a new icon goes: overflow / bar",
    "tray.hide_passive": "Hide icons that say they are passive",
    "tray.flyout_columns": "Columns of the hidden icons flyout",
    "tray.xembed": "Also show old-style (XEmbed) tray icons",
    "tray.show_all": "Always show all icons in the notification area",
    "network.icon_size": "Size of the network icon",
    "network.padding": "Space on each side of the network icon",
    "volume.icon_size": "Size of the speaker icon",
    "volume.padding": "Space on each side of the speaker icon",
    "volume.step": "Volume change per wheel notch or key press (%)",
    "volume.max": "Highest volume the slider allows (%)",
    "volume.media_keys": "Volume keys work",
    "volume.osd": "Show the volume pop-up on changes",
    "volume.osd_ms": "How long the volume pop-up stays",
    "volume.device_entries": "Speaker menu lists Playback devices and Recording devices",
    "volume.flyout_mode": "Speaker flyout view: expanded (with per-app volume sliders) or simple",
    "layout.labels": "Names shown for the keyboard layouts",
    "layout.click": "Click on the input indicator: list / next layout",
    "layout.padding_left": "Space left of the input indicator",
    "layout.padding_right": "Space right of the input indicator",
    "clock.time": "Time format (strftime)",
    "clock.date": "Date format (strftime; empty = time only)",
    "clock.padding": "Space on each side of the clock",
    "clock.week_start": "First day of the week in the calendar (0 = Monday)",
    "clock.refresh_minutes": "How often calendar events are fetched",
    "clock.seconds": "Show seconds in the clock",
    "solarclock.lat": "Latitude of the solar clock (null = from the time zone)",
    "solarclock.lon": "Longitude of the solar clock",
    "solarclock.refresh": "How often the solar clock is redrawn (s)",
    "solarclock.sky_width": "Width of the solar clock's sky",
    "solarclock.sky_height": "Height of the solar clock's sky",
    "solarclock.pad_left": "Space left of the solar clock",
    "solarclock.gap": "Space between the sky and the text",
    "solarclock.pad_right": "Space right of the solar clock",
    "actioncenter.icon_size": "Size of the Action Center icon",
    "actioncenter.padding_left": "Space left of the Action Center icon",
    "actioncenter.padding_right": "Space right of the Action Center icon",
    "peek.width": "Width of the Show desktop button",
    "peek.hover_ms": "Rest the pointer on Show desktop this long to peek",
    "peek.use_peek": "Use Peek to preview the desktop (pointer on Show desktop)",
    "system_icons.clock": "Turn system icons on or off: Clock",
    "system_icons.volume": "Turn system icons on or off: Volume",
    "system_icons.network": "Turn system icons on or off: Network",
    "system_icons.layout": "Turn system icons on or off: Input Indicator",
    "system_icons.actioncenter": "Turn system icons on or off: Action Center",
    "system_icons.battery": "Turn system icons on or off: Battery",
    "battery.show_percent": "Show the battery percentage next to its icon (laptops)",
    "power.box_layout": "Shut Down box: grid of big icons or a list",
    "hard_edge": "App windows can't be moved or resized behind the taskbar",
    "xfce_panel_compat": "Stand in for the Xfce panel for programs that ask for it",
}


# For the Settings page (`nfua-taskbar --keys --json`): per key a short label, one plain sentence
# of help, its group, whether it belongs under Advanced, the names shown for fixed choices, the
# unit, and when it matters (depends). Order: the bar's order, as SPEC.
GROUPS = ("taskbar", "items", "start", "apps", "tray", "clock", "volume", "input", "drives", "colours", "layout")
_A = True          # advanced


def _m(label, help_="", group="taskbar", advanced=False, labels=None, unit=None, depends=None, hidden=False):
    return {"label": label, "help": help_, "group": group, "advanced": advanced, "labels": labels,
            "unit": unit, "depends": depends, "hidden": hidden}


def _on(key, *values):
    return {"key": key, "is": list(values) if values else [True]}


META = {
    "locked": _m("Lock the taskbar", "Unlocked, the bar shows grips and can be moved and resized."),
    "small_buttons": _m("Use small taskbar buttons", "Older setting, replaced by Button size.", hidden=True),
    "edge": _m("Taskbar location on screen", "", "layout", labels=["Bottom", "Top", "Left", "Right"]),
    "vertical_width": _m("Width on a side edge", "", "layout", _A, unit="px", depends=_on("edge", "left", "right")),
    "rows": _m("Rows", "Drag the bar's inner edge while it is unlocked to change it.", "layout", _A,
               depends=_on("edge", "bottom", "top")),
    "autohide": _m("Automatically hide the taskbar"),
    "style": _m("Taskbar style", "Modern centres the apps and uses rounded tiles.", labels=["Classic", "Modern"]),
    "alignment": _m("Taskbar alignment", "", labels=["Left", "Centered"]),
    "accent": _m("Show accent colour on the taskbar", "The taskbar takes a tint of the accent colour, in the dark and the light look."),
    "glyphs": _m("System icons", "Drawn: sharp at every display scale. Pictures: the icon pictures.", labels=["Drawn", "Pictures"]),
    "size": _m("Button size", "", labels=["Small", "Normal", "Large"]),
    "height": _m("Taskbar height", "Automatic follows the button size.", "layout", _A, unit="px"),
    "items": _m("Parts of the taskbar", "The parts from left to right, as a list.", "items", _A),
    "search.mode": _m("Search", "", "items", labels=["Hidden", "Search icon", "Search box"]),
    "search.tooltip": _m("Search button tooltip", "", "items", _A),
    "search.icon_size": _m("Search icon size", "", "items", _A, unit="px"),
    "search.padding": _m("Space beside the search icon", "", "items", _A, unit="px"),
    "search.box_width": _m("Search box width", "", "items", _A, unit="px", depends=_on("search.mode", "box")),
    "search.box_text": _m("Search box text", "Shown while the box is empty.", "items", depends=_on("search.mode", "box")),
    "start.width": _m("Start button width", "", "start", _A, unit="px"),
    "start.tooltip": _m("Start button tooltip", "", "start", _A),
    "start.logo": _m("Logo size", "", "start", _A, unit="px"),
    "start.logo_pattern": _m("Logo pattern", "Which of the nine squares are on: a name or nine digits 1 / 0.", "start"),
    "start.logo_colours": _m("Logo colours", "A preset, one colour, or nine colours row by row.", "start"),
    "start.logo_off": _m("Squares that are off", "", "start", _A, labels=["Hidden", "Dark"]),
    "start.logo_gap": _m("Logo gaps between sizes", "", "start", _A, labels=["Narrow", "Wide"]),
    "start.logo_low_contrast": _m("Colours that hardly show on the bar", "", "start", _A,
                                  labels=["Thin outline", "Shaded", "As they are"]),
    "start.logo_hover": _m("Logo under the pointer", "Lit draws the off squares dark.", "start", labels=["Same", "Lit"]),
    "start.logo_open": _m("Logo while the start menu is open", "", "start", labels=["Same", "All squares on"]),
    "start.logo_states": _m("Logo states", "Extra looks of the logo with their priority, as JSON.", "start", _A),
    "taskview.shown": _m("Show Task View button", "", "items"),
    "taskview.tooltip": _m("Task View button tooltip", "", "items", _A),
    "taskview.icon_size": _m("Task View icon size", "", "items", _A, unit="px"),
    "taskview.padding": _m("Space beside the Task View icon", "", "items", _A, unit="px"),
    "tasks.pinned": _m("Pinned apps", "From left to right.", "apps", _A),
    "tasks.button_width": _m("App button width", "", "apps", _A, unit="px"),
    "tasks.gap": _m("Space between app buttons", "", "apps", _A, unit="px"),
    "tasks.icon_size": _m("App icon size", "", "apps", _A, unit="px"),
    "tasks.group_click": _m("Click on an app with more than one window open", "", "apps",
                            labels=["Show the window list", "Last used window", "Go through them in turn"]),
    "tasks.hover_list": _m("Window list on hover", "Lists each open window of the app when the pointer rests on it.", "apps"),
    "tasks.hover_delay_ms": _m("Wait before the window list shows", "", "apps", _A, unit="ms", depends=_on("tasks.hover_list")),
    "tasks.hover_hide_ms": _m("Wait before the window list hides", "", "apps", _A, unit="ms", depends=_on("tasks.hover_list")),
    "tasks.list_width": _m("Window list width", "", "apps", _A, unit="px", depends=_on("tasks.hover_list")),
    "tasks.previews": _m("Window previews in the list", "A small live picture of each window.", "apps", depends=_on("tasks.hover_list")),
    "tasks.preview_width": _m("Preview width", "", "apps", _A, unit="px", depends=_on("tasks.previews")),
    "tasks.preview_height": _m("Preview height", "", "apps", _A, unit="px", depends=_on("tasks.previews")),
    "tasks.preview_refresh_ms": _m("Preview refresh", "", "apps", _A, unit="ms", depends=_on("tasks.previews")),
    "tasks.middle_click": _m("Middle click on an app", "", "apps", labels=["New window", "Close", "Nothing"]),
    "tasks.drag_threshold": _m("Drag distance before a button moves", "", "apps", _A, unit="px"),
    "tasks.spring_ms": _m("Hold a dragged file over an app", "Brings its window up after this time.", "apps", _A, unit="ms"),
    "tasks.drop_files": _m("A file dropped on an app", "", "apps", labels=["Opens with it", "Nothing"]),
    "tasks.super_number_keys": _m("Super+1 to Super+9 open the apps", "The first nine app buttons, from the left.", "apps"),
    "tasks.attention_flashes": _m("Flashes of an app that needs attention", "", "apps", _A),
    "tasks.this_workspace_only": _m("Only apps on the current desktop", "Each desktop shows the buttons of its own open apps.", "apps"),
    "tasks.launch_feedback_ms": _m("How long a starting app shows as starting", "", "apps", _A, unit="ms"),
    "tasks.combine": _m("Combine taskbar buttons", "", "apps",
                        labels=["Always, hide labels", "When the taskbar is full", "Never"]),
    "tasks.label_width": _m("Width of a button with a label", "", "apps", _A, unit="px",
                            depends=_on("tasks.combine", "when_full", "never")),
    "tasks.optical_size": _m("Even out icons drawn edge to edge", "Such icons are shown one step smaller.", "apps", _A),
    "tasks.running_style": _m("Running apps look", "Line: a short line on the screen side. Button: a grey button.", "apps",
                              labels=["Line", "Button"], depends=_on("style", "classic")),
    "tasks.indicator": _m("Running app indicator", "Classic: a line under the whole button. Modern: a short pill under the icon.",
                          "apps", labels=["Automatic", "Classic", "Modern"]),
    "tasks.running_line_px": _m("Running line thickness", "In screen pixels.", "apps", _A, unit="px"),
    "tasks.icon_scale": _m("Icon size per app", "A factor per app, as JSON.", "apps", _A),
    "tasks.icon_fill": _m("Apps whose icons fill their slot", "Their transparent margin is cut away.", "apps", _A),
    "tasks.progress": _m("Show progress on app buttons", "Downloads, renders and other long tasks.", "apps"),
    "tasks.progress_look": _m("Progress look", "", "apps", labels=["Dim", "Strong", "Bright", "Plain", "Edge bar", "Ink"],
                              depends=_on("tasks.progress")),
    "tasks.badges": _m("Show badges on app buttons", "", "apps"),
    "tasks.wall": _m("Keep hidden running processes on the taskbar", "Keeps games and apps that hide their window reachable to restore or close.", "apps"),
    "tasks.wall_grace_ms": _m("Hidden process wait", "Delay before pinning a vanished window whose process is still alive.", "apps", _A, unit="ms", depends=_on("tasks.wall")),
    "tray.icon_size": _m("Notification icon size", "", "tray", _A, unit="px"),
    "tray.icon_content": _m("Visible size of a notification icon", "Its picture without margins, in pixels of the 32 px slot.", "tray", _A, unit="px"),
    "start.logo_clock": _m("Clock timer on the logo", "A ring that empties while a Clock timer runs.", "start"),
    "start.logo_camera": _m("Camera in use on the logo", "", "start"),
    "start.logo_camera_colour": _m("Camera colour", "", "start", depends=_on("start.logo_camera")),
    "start.hover_effect": _m("Pointer over Start", "", "start", labels=["Nothing", "Glow"]),
    "start.glow_colour": _m("Glow colour", "", "start", depends=_on("start.hover_effect", "glow")),
    "start.glow_strength": _m("Glow strength", "", "start", unit="%", depends=_on("start.hover_effect", "glow")),
    "start.glow_pulse": _m("Glow breathes", "", "start", depends=_on("start.hover_effect", "glow")),
    "start.preset_glow": _m("Show the active performance preset as a glow", "A steady glow behind the logo in the preset's colour.", "start"),
    "start.logo_effects": _m("Start button effects", "Patterns for programs, timers, Game Mode and glows. Off keeps the plain logo.", "start"),
    "start.logo_privacy": _m("Still show microphone and camera use", "With the effects off, the logo still shows when a microphone or camera is in use.",
                             "start", depends={"key": "start.logo_effects", "is": [False]}),
    "start.logo_clock_tick": _m("Logo centre while a timer runs", "", "start", _A, labels=["Steady", "Blink"],
                                depends=_on("start.logo_clock")),
    "start.logo_clock_centre": _m("Running timer centre colour", "Centre square colour while a timer runs (blink dims it).",
                                  "start", _A, depends=_on("start.logo_clock")),
    "start.logo_clock_done": _m("Colours when time is up", "Two colours that take turns round the logo.", "start", _A,
                                depends=_on("start.logo_clock")),
    "start.logo_clock_step": _m("Speed of the time-up sweep", "Time per square.", "start", _A, unit="ms",
                                depends=_on("start.logo_clock")),
    "colors.background": _m("Bar background", "Empty uses the look's own colour.", "colours", _A),
    "colors.edge": _m("Bar edge line", "", "colours", _A),
    "colors.hover": _m("Button under the pointer", "", "colours", _A),
    "colors.pressed": _m("Pressed button", "", "colours", _A),
    "colors.running": _m("Running app button", "", "colours", _A),
    "colors.running_line": _m("Running app line", "", "colours", _A),
    "colors.active": _m("Active app button", "", "colours", _A),
    "colors.active_line": _m("Active app line", "", "colours", _A),
    "colors.text": _m("Text", "Labels, the clock and the bar's pop-ups.", "colours", _A),
    "colors.accent": _m("Accent", "Open start menu, selections and ticks.", "colours", _A),
    "colors.flyout": _m("Flyout and menu background", "", "colours", _A),
    "drives.enabled": _m("Removable drives icon and AutoPlay", "Safely remove drives and choose what happens when one is plugged in.", "drives"),
    "drives.autoplay": _m("When a drive is plugged in", "", "drives", labels=["Ask", "Open its folder", "Do nothing"],
                          depends=_on("drives.enabled")),
    "drives.automount": _m("Open removable drives automatically", "A plugged-in drive's files show in This PC at once.", "drives",
                           depends=_on("drives.enabled")),
    "tray.padding": _m("Space beside a notification icon", "", "tray", _A, unit="px", hidden=True),
    "tray.pitch": _m("Notification icon spacing", "Automatic: 24 px in the classic style, 28 in the modern one.", "tray", unit="px"),
    "tray.shown": _m("Icons kept on the taskbar", "", "tray", _A),
    "tray.order": _m("Order of the notification icons", "", "tray", _A),
    "tray.new_icons": _m("Where new icons go", "", "tray", labels=["Hidden icons", "Taskbar"]),
    "tray.hide_passive": _m("Hide icons that say they are idle", "", "tray"),
    "tray.flyout_columns": _m("Columns of the hidden icons", "", "tray", _A),
    "tray.xembed": _m("Show old-style tray icons", "", "tray"),
    "tray.show_all": _m("Always show all icons", "", "tray"),
    "network.icon_size": _m("Network icon size", "", "items", _A, unit="px"),
    "network.padding": _m("Space beside the network icon", "", "items", _A, unit="px"),
    "volume.icon_size": _m("Speaker icon size", "", "volume", _A, unit="px"),
    "volume.padding": _m("Space beside the speaker icon", "", "volume", _A, unit="px"),
    "volume.step": _m("Volume step", "Per wheel notch or key press.", "volume", unit="%"),
    "volume.max": _m("Highest volume", "", "volume", unit="%"),
    "volume.media_keys": _m("Volume keys work", "", "volume"),
    "volume.osd": _m("Show the volume pop-up", "", "volume"),
    "volume.osd_ms": _m("How long the volume pop-up stays", "", "volume", _A, unit="ms", depends=_on("volume.osd")),
    "volume.device_entries": _m("Device entries in the speaker menu", "Playback devices and Recording devices.", "volume"),
    "volume.flyout_mode": _m("Speaker flyout view", "Expanded shows per-app volume sliders and output routing.", "volume",
                             labels=["Expanded", "Simple"]),
    "layout.labels": _m("Names of the keyboard layouts", "", "input", _A),
    "layout.click": _m("Click on the input indicator", "", "input", labels=["Show the list", "Next layout"]),
    "layout.padding_left": _m("Space left of the input indicator", "", "input", _A, unit="px"),
    "layout.padding_right": _m("Space right of the input indicator", "", "input", _A, unit="px"),
    "clock.time": _m("Time format", "strftime codes, e.g. %H:%M.", "clock"),
    "clock.date": _m("Date format", "Empty shows the time only.", "clock"),
    "clock.padding": _m("Space beside the clock", "", "clock", _A, unit="px"),
    "clock.week_start": _m("First day of the week", "", "clock",
                           labels=["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]),
    "clock.refresh_minutes": _m("Fetch calendar events every", "", "clock", _A, unit="min"),
    "clock.seconds": _m("Show seconds", "", "clock"),
    "solarclock.lat": _m("Solar clock latitude", "Empty takes it from the time zone.", "clock", _A),
    "solarclock.lon": _m("Solar clock longitude", "Empty takes it from the time zone.", "clock", _A),
    "solarclock.refresh": _m("Solar clock redraw", "", "clock", _A, unit="s"),
    "solarclock.sky_width": _m("Solar clock sky width", "", "clock", _A, unit="px"),
    "solarclock.sky_height": _m("Solar clock sky height", "", "clock", _A, unit="px"),
    "solarclock.pad_left": _m("Space left of the solar clock", "", "clock", _A, unit="px"),
    "solarclock.gap": _m("Space between sky and text", "", "clock", _A, unit="px"),
    "solarclock.pad_right": _m("Space right of the solar clock", "", "clock", _A, unit="px"),
    "actioncenter.icon_size": _m("Action Center icon size", "", "items", _A, unit="px"),
    "actioncenter.padding_left": _m("Space left of the Action Center icon", "", "items", _A, unit="px"),
    "actioncenter.padding_right": _m("Space right of the Action Center icon", "", "items", _A, unit="px"),
    "peek.width": _m("Show desktop button width", "", "items", _A, unit="px"),
    "peek.use_peek": _m("Peek at the desktop", "Rest the pointer on Show desktop to see the desktop.", "items"),
    "peek.hover_ms": _m("Wait before peeking", "", "items", _A, unit="ms", depends=_on("peek.use_peek")),
    "system_icons.clock": _m("Clock", "", "items"),
    "system_icons.volume": _m("Volume", "", "items"),
    "system_icons.network": _m("Network", "", "items"),
    "system_icons.layout": _m("Input indicator", "", "items"),
    "system_icons.actioncenter": _m("Action Center", "", "items"),
    "system_icons.battery": _m("Battery", "", "items"),
    "battery.show_percent": _m("Show the battery percentage", "Next to the battery icon. The tooltip and the battery flyout always show it.", "items"),
    "power.box_layout": _m("Shut down box layout", "", "taskbar", _A, labels=["Grid of big icons", "List"]),
    "hard_edge": _m("Keep the taskbar's space free", "No app window can be moved or resized behind the taskbar.", "layout", _A),
    "xfce_panel_compat": _m("Stand in for the Xfce panel", "For programs that ask for the panel.", "layout", _A),
}


def _json_type(kind):
    what = kind[0]
    return {"bool": "toggle", "words": "choice", "int": "number", "auto": "number", "num": "float",
            "numnull": "float", "text": "text", "format": "text", "pattern": "text", "colours": "text",
            "colour": "colour", "colourreq": "colour", "accentcolour": "colour"}.get(what, "json")


UNITS = ("px", "ms", "%", "s", "min", "")


def keys_json():
    """`nfua-taskbar --keys --json`: one object per key, in SPEC's order (the Settings page)."""
    out = []
    for key, kind in SPEC.items():
        m = META[key]
        what = kind[0]
        e = {"key": key, "type": _json_type(kind), "default": _default(key), "label": m["label"],
             "help": m["help"], "group": m["group"], "advanced": bool(m["advanced"])}
        if what == "words":
            e["values"], e["labels"] = list(kind[1:]), list(m["labels"])
        elif what == "int" and m["labels"]:                  # a number with names (first day of the week)
            e["type"], e["values"], e["labels"] = "choice", list(range(kind[1], kind[2] + 1)), list(m["labels"])
        if e["type"] in ("number", "float"):
            e["min"], e["max"] = kind[1], kind[2]
            e["unit"] = m["unit"] or ""
            e["auto"] = what == "auto"
            if what == "numnull":
                e["empty"] = True                            # empty (null) is allowed: from the time zone
        if what == "colour":
            e["empty"] = True                                # empty (null) = the look's own colour
        if what == "accentcolour":
            e["special"] = ["accent"]                        # the word accent = the shell's accent colour
        if m["depends"]:
            e["depends"] = m["depends"]
        if m["hidden"]:
            e["hidden"] = True
        out.append(e)
    return out


def keys_table():
    """`nfua-taskbar --keys`: one Markdown row per settable key."""
    rows = ["| key | values | default | what it does |", "|---|---|---|---|"]
    for key in SPEC:
        rows.append("| `%s` | %s | `%s` | %s |" % (key, describe(key), json.dumps(_default(key), ensure_ascii=False),
                                                   DOC.get(key, "")))
    return "\n".join(rows)


class Bad(cli.Bad):
    """An unknown key or a value that is not allowed; the text is the one-line reason."""


def _default(key):
    node = config.DEFAULTS
    for part in key.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node


def _names(value, limit=300):
    if isinstance(value, str):
        text = value.strip()
        value = json.loads(text) if text.startswith("[") else [x.strip() for x in text.split(",") if x.strip()]
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError
    for x in value:
        if not isinstance(x, str) or not 0 < len(x) <= 200 or any(ord(c) < 32 for c in x):
            raise ValueError
    return list(dict.fromkeys(value))


def _names_or_null(value):
    if value is None or str(value).strip().lower() in ("null", "none"):
        return None
    return _names(value)


def _colour(value):
    """'#rrggbb' (also #rgb, any case; stored as #rrggbb lower case) or null = the theme's colour."""
    if value is None or str(value).strip().strip('"').lower() in ("null", "none", ""):
        return None
    t = str(value).strip().strip('"').lower()
    if not t.startswith("#") or len(t) not in (4, 7) or any(c not in "0123456789abcdef" for c in t[1:]):
        raise ValueError
    return "#" + "".join(c * 2 for c in t[1:]) if len(t) == 4 else t


def _colour_req(value):
    """#rrggbb (no null)."""
    c = _colour(value)
    if c is None:
        raise ValueError
    return c


def _accent_colour(value):
    """'accent' or #rrggbb."""
    t = str(value).strip().strip('"').lower()
    if t == "accent":
        return "accent"
    c = _colour(t)
    if c is None:
        raise ValueError
    return c


def _colour_pair(value):
    """Two #rrggbb colours: a JSON list, or "a,b"."""
    if isinstance(value, str):
        t = value.strip()
        value = json.loads(t) if t.startswith("[") else [x for x in t.split(",")]
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError
    out = [_colour(x) for x in value]
    if None in out:
        raise ValueError
    return out


def _format(value):
    if not isinstance(value, str) or not 0 < len(value) <= 80 or any(ord(c) < 32 for c in value):
        raise ValueError
    time.strftime(value)
    return value


def _scales(value):
    """{app id: factor 0.5 .. 1.5}, as JSON (an empty object clears them)."""
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict) or len(value) > 100:
        raise ValueError
    out = {}
    for k, v in value.items():
        if not isinstance(k, str) or not 0 < len(k) <= 200 or any(ord(c) < 32 for c in k):
            raise ValueError
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0.5 <= float(v) <= 1.5:
            raise ValueError
        out[k] = round(float(v), 3)
    return out


def _items(value, data=None):
    """The list of bar parts; `data` is the full configuration (its "custom" parts count too)."""
    names = _names(value, 60)
    known = set(PARTS) | set((data if data is not None else config.DEFAULTS).get("custom") or {})
    wrong = [n for n in names if n not in known]
    if wrong or not names:
        raise Bad("items: unknown part %s (known: %s)" % (", ".join(wrong) or "(none given)", ", ".join(sorted(known))))
    return names


def _labels(value):
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict) or len(value) > 50:
        raise ValueError
    for k, v in value.items():
        if not (isinstance(k, str) and isinstance(v, str) and 0 < len(k) <= 40 and 0 < len(v) <= 12):
            raise ValueError
    return value


def _pattern(value):
    import startlogo
    text = str(value).strip().strip('"').lower()
    startlogo.mask(text)
    return text


def _colours(value):
    import startlogo
    if isinstance(value, list):
        return startlogo.colours(value)
    text = str(value).strip().strip('"').lower()
    if text.startswith("["):
        return startlogo.colours(json.loads(text))
    out = startlogo.colours(text)
    return text if text in startlogo.PRESETS or "," not in text and len(set(out)) == 1 else out


def _states(value):
    import logostate
    return logostate.check_states(value)


def _key(key, kind):
    what, d = kind[0], _default(key)
    if what == "bool":
        return cli.Bool(d)
    if what == "int":
        return cli.Int(d, kind[1], kind[2])
    if what == "num":
        return cli.Num(float(d), kind[1], kind[2])
    if what == "numnull":
        lo, hi = kind[1], kind[2]

        def parse(value, lo=lo, hi=hi):
            if value is None or str(value).strip().strip('"').lower() in ("null", "none", ""):
                return None
            n = float(value)
            if isinstance(value, bool) or not lo <= n <= hi or n != n:
                raise ValueError
            return n
        return cli.Custom(d, parse, takes=describe(key))
    if what == "words":
        return cli.Word(d, kind[1:])
    if what == "auto":
        lo, hi = kind[1], kind[2]

        def parse(value, lo=lo, hi=hi):
            text = str(value).strip().strip('"').lower()
            if text == "auto":
                return "auto"
            n = int(text)
            if not lo <= n <= hi:
                raise ValueError
            return n
        return cli.Custom(d, parse, takes=describe(key))
    if what == "text":
        return cli.Text(d, max=200)
    if what == "names" and "null" not in kind:
        return cli.Names(d, most=300, max=200)
    fn = {"names": _names_or_null, "format": _format, "items": _items, "labels": _labels, "scales": _scales,
          "pattern": _pattern, "colours": _colours, "states": _states, "colour": _colour,
          "colourpair": _colour_pair, "accentcolour": _accent_colour,
          "colourreq": _colour_req}[what]
    return cli.Custom(d, fn, takes=describe(key))


def describe(key):
    """What a key takes, in words (README table, error texts)."""
    kind = SPEC[key]
    what = kind[0]
    if what == "numnull":
        return "number %s to %s, or null (from the time zone)" % (kind[1], kind[2])
    if what in ("int", "num"):
        return "%s %s to %s" % ("whole number" if what == "int" else "number", kind[1], kind[2])
    if what == "auto":
        return "auto (follows the bar's height) or whole number %s to %s" % (kind[1], kind[2])
    if what == "words":
        return " / ".join(kind[1:])
    return {"bool": "true / false", "text": "text", "format": "strftime text, e.g. %H:%M",
            "names": "JSON list of names (or a,b,c)" + (", or null" if "null" in kind else ""),
            "items": "JSON list of part names (or a,b,c)", "labels": 'JSON object, e.g. {"us": "EN"}',
            "scales": 'JSON object {app id: 0.5 to 1.5}',
            "pattern": "all / plus / crosshair / x / corners / ring / centre, or 9 digits 1 / 0 (not all 0)",
            "colours": "mono / esports / ua-dual / ua-left-flag, one colour (name or #rrggbb), or 9 colours a,b,...",
            "states": 'JSON object {name: {"squares": [9 x base / off / colour] or "pattern" + "colours", "priority": n, "off": hidden / dark}}',
            "colour": "#rrggbb, or null (the colour of the dark / light look)",
            "colourpair": 'two colours: JSON ["#rrggbb", "#rrggbb"] or #rrggbb,#rrggbb',
            "accentcolour": "accent, or #rrggbb",
            "colourreq": "#rrggbb"}[what]


KEYS = {key: _key(key, kind) for key, kind in SPEC.items()}


def check(key, value, data):
    """The checked, typed value for `key`. `value` is command-line text or already-parsed JSON;
    `data` is the current full configuration (for the part names). Raises Bad."""
    if key not in KEYS:
        raise Bad("unknown setting %r (see: nfua-taskbar --status, block \"settings\")" % key)
    names = config.ALIASES.get(key)
    if names and isinstance(value, str) and value.strip().strip('"') in names:
        value = names[value.strip().strip('"')]             # an older name of the value
    try:
        if key == "items":
            return _items(value, data)
        return KEYS[key].parse(value)
    except Bad:
        raise
    except (cli.Bad, ValueError, TypeError, RecursionError):
        pass
    shown = value if isinstance(value, str) else json.dumps(value)
    raise Bad("%s: %s is not allowed (takes: %s)" % (key, " ".join(shown[:60].split()), describe(key)))


def read(data, key):
    """The current value of `key` in a full configuration."""
    if key not in KEYS:
        raise Bad("unknown setting %r (see: nfua-taskbar --status, block \"settings\")" % key)
    node = data
    for part in key.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node


def everything(data):
    return {key: read(data, key) for key in KEYS}


def store(cfg, key, value):
    """Put a checked value into a config.Config and save the file (tmp file + rename)."""
    parts = key.split(".")
    if len(parts) == 1:
        cfg.set_top(key, value)
    else:
        cfg.set_user(parts[0], parts[1], value)
