"""Settings: built-in defaults merged with ~/.config/nfua/taskbar/config.json.

Only the keys you change need to be in config.json. The file is watched: saving it rebuilds
the taskbar at once. Sizes are logical pixels (1 logical px = 2 screen px at 200 % scaling).

The folder (nfua_common.paths.config_dir("taskbar")) was ~/.config/<old name> before the rename:
migrate_folder() copies the old one once, file for file (install.py then renames the old folder and
leaves a link under its name for the programs that still read it there).
"""
import copy
import json
import math
import os
import re
import shutil

import wire   # noqa: F401  (the common library's place)
from nfua_common import apps as nfua_apps, paths

HERE = os.path.dirname(os.path.realpath(__file__))
APP = "taskbar"


def old_config_dir():
    olds = nfua_apps.names("nfua-taskbar", "folder")[1:]
    if not olds:
        return None
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), olds[0])


CONFIG_DIR = os.environ.get("NFUA_TASKBAR_CONFIG_DIR") or paths.config_dir(APP)
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
USER_CSS = os.path.join(CONFIG_DIR, "style.css")
DEFAULT_CSS = os.path.join(HERE, "style.css")


def migrate_folder():
    """Copy the old config folder to the new one, once. The user's files arrive byte for byte.
    {"done", "why", "new", "old", "copied": [names]}. The new folder may already exist without the
    old files (the logo patterns file and the mixer's place are written there since before the
    rename): then every old entry that is not there yet is copied in (each under a temporary name,
    then renamed), and the mark (paths.MARK) is written last, so it runs to the end exactly once.
    A test's own folder (NFUA_TASKBAR_CONFIG_DIR) is never migrated."""
    if os.environ.get("NFUA_TASKBAR_CONFIG_DIR"):
        return {"done": False, "why": "own folder", "new": CONFIG_DIR, "old": None, "copied": []}
    old = old_config_dir()
    if not old:
        return {"done": False, "why": "no old folder", "new": CONFIG_DIR, "old": None, "copied": []}
    if os.path.islink(old) and os.path.realpath(old) == os.path.realpath(CONFIG_DIR):
        return {"done": False, "why": "old is a link to the new", "new": CONFIG_DIR, "old": old, "copied": []}
    r = paths.migrate(APP, old)
    r["copied"] = sorted(n for n in os.listdir(CONFIG_DIR) if n != paths.MARK) if r["done"] else []
    if r["why"] != "new exists" or os.path.lexists(os.path.join(CONFIG_DIR, paths.MARK)) \
            or not os.path.isdir(old):
        return r
    for name in sorted(os.listdir(old)):
        dest = os.path.join(CONFIG_DIR, name)
        if os.path.lexists(dest):
            continue                                   # the new folder's own file wins
        src = os.path.join(old, name)
        tmp = os.path.join(CONFIG_DIR, ".%s.migrating-%d" % (name, os.getpid()))
        if os.path.isdir(src) and not os.path.islink(src):
            shutil.copytree(src, tmp, symlinks=True)
        else:
            shutil.copy2(src, tmp, follow_symlinks=False)
        os.rename(tmp, dest)
        r["copied"].append(name)
    import time
    with open(os.path.join(CONFIG_DIR, paths.MARK), "w") as f:
        json.dump({"from": old, "time": int(time.time()), "merged": True}, f)
    r.update(done=True, why="merged")
    return r


def other_app(new, *parts):
    """A file of another shell program's folder (nfua_common.apps.folder: the new folder, else the
    old one); the path under the new folder name when neither is there."""
    base = nfua_apps.folder(new) or os.path.join(os.path.dirname(HERE), new)
    return os.path.join(base, *parts)


def _py(new, *scripts):
    """A shell program started by its Python file (no launcher on PATH): the first of SCRIPTS
    that exists in its folder."""
    import shlex
    paths_ = [other_app(new, s) for s in scripts]
    return "/usr/bin/python3 " + shlex.quote(next((p for p in paths_ if os.path.exists(p)), paths_[0]))


SEARCH_ICON = other_app("nfua-search", "icons", "search-taskbar_40.png")

# A "launcher" part of "custom" without its own sizes (items.Launcher; logical px)
LAUNCHER_DEFAULTS = {"icon_size": 24, "padding": 4}

DEFAULTS = {
    # The bar's size (the right-click menu's "Taskbar size ▸ Small / Medium / Large"): its height and
    # the "auto" icon size together, every other size follows the height. small: a 30 px bar, 16 px
    # icons; normal (classic): 40 px, 24 px icons; large: 48 px (modern height), 32 px
    # icons (user choice over 54, 2026-11-16). 1 logical px = 2 screen px at 200 %.
    "size": "normal",
    "height": "auto",                  # a number fixes the bar's height whatever the size
    # Taskbar settings (`nfua-taskbar --keys`)
    "locked": True,                    # Lock the taskbar: unlocked shows the grips (and lets it be moved)
    "small_buttons": False,            # (older key: true = size "small")
    "edge": "bottom",                  # Taskbar location on screen: "bottom", "top", "left" or "right"
    "vertical_width": 80,              # width of a bar on the left or right edge (logical px)
    "rows": 1,                         # rows of a bar on the bottom or top edge (resize it while unlocked)
    "autohide": False,                 # Automatically hide the taskbar: a 2 px line stays at the edge
    "style": "classic",                # the look: "classic" or "modern" (centred apps, rounded tiles, pills)
    "alignment": "left",               # where the bar puts its apps: "left" or "center" (default center when modern)
    "accent": False,                   # Show accent colour on the taskbar (both looks; colours: accent.py)
    "glyphs": "drawn",                 # the ^, network, speaker, Action Center bubble (and the small bar's magnifier):
                                       # drawn in code, crisp at every scale (glyphs.py), or "pictures" (the picture sets)
    # Left to right. "tasks" takes all free space. Other names are the built-in parts below or
    # entries of "custom".
    # A fresh user gets the system clock + calendar ("clock"); right-click it > Solar clock switches to
    # the sky + sunrise / sunset countdown ("solarclock"), saved in config.json. A config.json that names
    # "items" keeps its own list (this PC's file does), so only users with no list of their own see this.
    "items": ["start", "tasks", "tray", "network", "volume", "layout", "clock", "actioncenter", "peek"],

    "start": {
        # "auto" sizes follow the bar's height with the classic taskbar ratios (see auto_sizes below)
        "width": "auto",               # 1.25 x height (50 at 40)
        "logo": "auto",                # the Start logo, 0.4 x height (16 at 40)
        # (started on the taskbar's own display: it passes its DISPLAY on; never a fixed one)
        "command": _py("nfua-startmenu", "nfua-startmenu.py"),
        "tooltip": "Start",
        # a file or launcher dragged and held over the button this long opens the start menu, to be
        # dropped (pinned) there; the menu's own command for that ("" = off). Never the toggle above.
        "spring_ms": 500,
        "drag_command": _py("nfua-startmenu", "nfua-startmenu.py") + " --open-for-drag",
        "state_file": "",              # where the start menu writes "open" / "closed" (the button looks
                                       # pressed while open); "" = $XDG_RUNTIME_DIR/nfua-startmenu.state (and the old name)
        # The NFUA logo, drawn square by square in whole pixels (startlogo.py; README "Start logo")
        "logo_pattern": "all",         # which squares are on: all / plus / crosshair / x / corners / ring / centre / 9 digits
        "logo_colours": "mono",        # mono / esports / ua-dual / ua-left-flag / one colour / 9 colours
        "logo_off": "hidden",          # squares that are off: hidden / dark
        "logo_gap": "narrow",          # on a size between two crisp grids: narrow (40 px = 3/10/2) / wide (2/10/3)
        "logo_low_contrast": "outline",  # a colour that hardly shows on the bar: outline / shade / as-is
        "logo_hover": "same",          # pointer over / pressed: same / lit (off squares shown dark)
        "logo_open": "same",           # while the start menu is open: same / all (every square on)
        "logo_states": {},             # extra or changed logo states {name: {...}} over the built-in "mic" and "game"
        "hover_effect": "none",        # pointer over Start: none / glow (a soft neon glow behind the logo, glow.py)
        "glow_colour": "accent",       # accent (the shell's accent) / #rrggbb
        "glow_strength": 60,           # 0 .. 100: how strong the glow is at the centre
        "glow_pulse": False,           # a slow breathing while it glows
        # the active performance preset (the presets wheel: --logo-state preset-<id> on|off) as a
        # steady glow behind the logo in its colour (state.json active_colour, else per id)
        "preset_glow": True,
        # the Start button's effects: off = the plain logo for good (no per-program patterns, states,
        # glows, not even the microphone / camera signals: the user, 2026-11-20 "off means everything")
        "logo_effects": True,
        # ... except, when this is on, the microphone / camera signals (privacy) with every effect off
        "logo_privacy": False,
        "logo_camera": True,           # a camera in use: the middle row's outer squares (logostate.CameraWatch)
        "logo_camera_colour": "#008080",   # their colour (teal)
        "logo_clock": True,            # the Clock app's running timer as a ring on the logo (logostate.ClockWatch)
        "clock_file": "$XDG_RUNTIME_DIR/nfua/clock/state.json",   # its state file (not settable: a path)
        "logo_clock_tick": "steady",   # the centre of a running timer: steady (bright) / blink (dims once a second)
        "logo_clock_centre": "#ffd400",  # colour of that centre square while a Clock timer runs (blink dims it)
        "logo_clock_done": ["#ffd400", "#1e6fff"],   # time is up: all yellow, blue sweeps round, yellow again ...
        "logo_clock_step": 100,        # ms per square of that sweep
        # behaviours: trigger -> logo state (logostate.py). Not settable with --set (a path is read).
        "logo_rules": [
            {"trigger": "mic", "state": "mic"},
            {"trigger": "camera", "state": "camera"},
            {"trigger": "file", "path": "$XDG_RUNTIME_DIR/nfua/gamemode/state.json", "key": "on", "state": "game"},
        ],
    },
    # The Search button / box (right of Start). It needs no place in "items": it goes
    # right of "start"; list "search" in "items" only to put it somewhere else. "mode" = the bar
    # menu's Search > Hidden / Show search icon / Show search box.
    "search": {
        "mode": "icon",                # "hidden", "icon" or "box"
        "command": "nfua-search",
        "icon": SEARCH_ICON,
        "icon_size": "auto",           # 0.4 x height
        "padding": "auto",             # the button width (1.2 x height)
        "tooltip": "Search (Win+S)",
        "box_width": 300,              # the box (logical px)
        "box_text": "Type here to search",
    },
    # The Task View button (right of Search): a click opens Task View, a click while it
    # is open closes it (nfua-alttab does both). It needs no place in "items": it goes right of
    # "search" (or of "start"); list "taskview" in "items" only to put it somewhere else.
    # "shown" = the bar menu's "Show Task View button".
    "taskview": {
        "shown": True,
        "command": "nfua-alttab --taskview",
        "tooltip": "Task View",
        "icon_size": "auto",           # as the Search button's glyph
        "padding": "auto",
        "state_file": "",              # where nfua-alttab writes "open" / "closed" (the button looks
                                       # pressed while open); "" = $XDG_RUNTIME_DIR/nfua-alttab-taskview.state
    },
    "tasks": {
        # launcher ids; one that is not installed is kept in the list and simply not shown.
        # A "pinned" list in config.json replaces this one: add to it with `nfua-taskbar --pin NAME`.
        # A fresh account: File Explorer, Firefox, App Installer (nfua-install), Settings; an
        # uninstalled launcher is hidden cleanly. This PC's config.json has its own list.
        "pinned": ["nfua-explorer", "firefox", "nfua-install", "nfua-settings"],
        "button_width": "auto",        # classic pitch, 1.225 x height (49 at 40), less the gap
        "gap": 2,                      # between buttons (4 screen px)
        "icon_size": "auto",           # 60 % of the height (24 at 40)
        "group_click": "list",         # app with several windows: "list" (thumbnail/row list), "last" (most
                                       # recent window, click again minimizes) or "cycle"
        "hover_list": True,            # window list on hover
        "hover_delay_ms": 400,
        "hover_hide_ms": 250,
        "list_width": 260,
        "previews": True,              # small live pictures of the windows in that list (thumbs.py)
        "preview_width": 200,          # the picture's box; the window is fitted into it
        "preview_height": 120,
        "preview_refresh_ms": 500,
        "middle_click": "new",         # "new" window, "close" or "none"
        "drag_threshold": 8,
        "spring_ms": 500,              # hold a dragged file over a button this long: its window comes up
        "drop_files": "open",          # file dropped on an app button: "open" with that app or "none"
        "super_number_keys": True,     # Win+1..9
        "attention_flashes": 6,        # then the button stays orange until you look
        "this_workspace_only": False,
        # Extra jump list entries (right-click on an app's button), by app id: [[label, command], ...]
        "jump": {
            "nfua-taskmgr": [["Processes", "nfua-taskmgr --show processes"],
                             ["Performance", "nfua-taskmgr --show performance"],
                             ["App history", "nfua-taskmgr --show history"],
                             ["Startup", "nfua-taskmgr --show startup"],
                             ["Users", "nfua-taskmgr --show users"],
                             ["Details", "nfua-taskmgr --show details"],
                             ["Services", "nfua-taskmgr --show services"]],
        },
        # Jump list: "Recent" = the files the app opened lately (from the desktop's
        # recently-used list, read when the menu opens), this many at most (0 = no Recent part);
        # "jump_pinned" = the files pinned to an app's list with the pin on a row: {app id: [file:// …]}
        "jump_recent": 10,
        # Combine taskbar buttons: "always" (one button per app, no labels), "when_full" (a labelled
        # button per window while they fit, else one per app) or "never" (a labelled button per window)
        "combine": "always",
        "label_width": 168,            # a labelled button (logical px)
        # Optical size: an icon drawn edge to edge (Chrome's circle) is shown one step smaller
        # (x 0.875) so it reads as big as icons with the usual margin; icon_scale = the user's own
        # factor per app id (wins over the automatic step), e.g. {"google-chrome": 0.875}
        "optical_size": False,         # off unless turned on
        # how running apps look: "line" (a short line on the screen side, no grey button, no line
        # along the bar) or "button" (the grey button with its line on the inner side)
        "running_style": "line",
        # the running-app indicator: "classic" (a line under the whole button) or "modern" (a short
        # pill under the icon); "auto" = the style's own (classic style: classic, modern: modern)
        "indicator": "auto",
        "running_line_px": "auto",     # its thickness in screen px ("auto": height / 20 logical, at least 2: 4 px at 40)
        "icon_scale": {},
        # apps whose icon has transparent padding baked in: their transparent margin is cut away
        # and the content fitted to the icon size (launcher id or window class, any case).
        "icon_fill": [],
        # Progress on an app's button (a download, a render): the button fills in green
        # behind the icon; from com.canonical.Unity.LauncherEntry (Chrome through libunity, Electron
        # apps' setProgressBar) and the XApp window properties _NET_WM_XAPP_PROGRESS / _PULSE
        "progress": True,
        # how the progress looks: plain (the user's pick, 2026-11-16) = green / yellow /
        # brighter red, the unfilled part loses the active tint (the line still
        # marks the active app); dim = the first look (a dark fill, 1.1:1 on the active button);
        # strong = full colours over the tint; bright = brighter colours over the tint; edge = a
        # thick bar at the screen edge on a black track; ink = bright colours, the button sinks into the bar
        "progress_look": "plain",
        "badges": True,                # Show badges on taskbar buttons (counts apps publish:
                                       # com.canonical.Unity.LauncherEntry)
        "wall": True,                  # Taskbar Wall: keep vanished windows whose process is still alive reachable
        "wall_grace_ms": 2500,         # wait before pinning a vanished window's still-running process (ms)
        "jump_pinned": {},
        "launch_feedback_ms": 3000,
    },
    "tray": {
        # Notification area at every bar size (measured at 200 %):
        # 16 px icons (32 screen px) in 24 px slots (48 screen px), the ^ too
        "icon_size": 16,
        "icon_content": 32,            # longer side of an icon's visible artwork in px of the 32 px slot
                                       # (transparent margins cut away; 32 = fill it)
        "pitch": "auto",               # the row's spacing: "auto" (24 classic, 28 modern) or px; sets the paddings
        "padding": 4,                  # each side of an icon (worked out from pitch)
        "shown": None,                 # ids kept on the bar; None = taken once from the Xfce panel
        "order": [],                   # remembered order of all known ids
        "new_icons": "bar",            # where a never-seen icon goes: "bar" or "overflow"
        "hide_passive": False,         # also tuck away icons that report themselves as passive
        "flyout_columns": 3,
        "xembed": True,
        "show_all": False,             # Always show all icons in the notification area (no ^)                # also host old-style (XEmbed) tray icons: Wine games, old apps (xembed.py)
    },
    # Colours as keys (presets, NFUA Studio): "#rrggbb" or None = the colour of the dark / light look
    # (style.css / style-light.css). Written as @define-color into the bar's own generated sheet,
    # which lies over both looks and under the user's style.css (taskbar.COLOR_NAMES).
    "colors": {k: None for k in ("background", "edge", "hover", "pressed", "running", "running_line", "active",
                                 "active_line", "text", "accent", "flyout")},
    "drives": {                        # removable drives (drives.py): Safely Remove icon + AutoPlay
        "automount": True,             # mount a removable drive's volumes when it is plugged in (as the user)
        "enabled": True,
        "autoplay": "ask",             # a drive is plugged in: ask / open (its folder) / nothing
        "icon": None,                  # the tray icon: None = the slot taskbar.tray.removable; or an icon name
        "explorer": None,              # command for --letters and opening a folder; None = the Explorer
    },
    "network": {                       # network icon + flyout (net.py); state from NetworkManager
        "icon_size": 24,               # the user's network SVGs (slots taskbar.net.*), drawn at the exact screen size in the ink
        "padding": 0,                  # in 24 px slot
        # the flyout's "Network & Internet settings" link and the icon's right-click entry; shown
        # only while the Settings window lists that page (nfua-settings --list-pages)
        "settings": "nfua-settings --page network",
        # the Network Settings app (by its name, found through the common library); when it is
        # installed the link, the right-click rows and the tiles' "Go to Settings" open its pages
        "app": "nfua-network",
    },
    "volume": {
        "icon_size": 20,               # a 30 x 30 screen px glyph in a 24 px slot
        "padding": 2,
        "step": 5,                     # per wheel notch / volume key press, %
        "max": 100,
        # The volume keys and the indicator are nfua-osd's (Xfce shortcuts) since 2026-11-16: the
        # taskbar takes the keys / shows its own pop-up only when these are turned on
        "media_keys": False,           # volume up / down / mute keys
        "osd": False,                  # pop-up at the top left on every volume / mute change
        "osd_ms": 1500,
        "mixer": "@mixer",             # right-click > Open Volume mixer: "@mixer" = the built-in one
                                       # (mixer.py, `nfua-taskbar --mixer`), or a command of your own
        # right-click > Open Sound settings (shown only while the program is there)
        "settings": "nfua-settings --page sound",
        # the classic Sound dialog (mmsys.cpl): right-click > Sounds / Playback devices / Recording
        # devices run it with " --tab sounds|playback|recording" added (only while the program is there)
        "sound": "nfua-sound",
        "device_entries": True,        # list "Playback devices" and "Recording devices" too
        "flyout_mode": "expanded",     # left-click speaker flyout: "expanded" (per-app sliders) or "simple"
    },
    "battery": {                       # laptop battery: an icon left of the network icon (battery.py); absent on a desktop
        "icon_size": 24,               # the icon drawn in code (batteryicon.py) at exactly the screen size, network's slot
        "padding_left": 6,
        "padding_right": 6,
        "show_percent": False,         # the charge in % as text next to the icon (always in the tooltip and the flyout)
        "poll": 30,                    # seconds between two readings
        # click = the battery flyout (batflyout.py): its "Battery settings" link (shown only while
        # the program is there) and the OSD whose brightness command the slider uses (the slider is
        # shown only for a laptop panel in /sys/class/backlight)
        "settings": "nfua-settings --page batterysaver",
        "osd": "nfua-osd",
    },
    "layout": {
        "labels": {"us": "EN", "ua": "UA"},
        "click": "list",               # "list" = layout list, "next" = switch at once
        "padding_left": 7,             # equal on both sides: the letters sit in the middle of the button
        "padding_right": 7,
        "settings_keyboard": "nfua-settings --page keyboard-layouts",
        "settings_language": "nfua-settings --page language",
        "settings_region": "nfua-settings --page region",
    },
    "clock": {                         # system clock + calendar (cal.py). Right-click either clock to
                                       # switch between this one and the solar clock.
        "time": "%H:%M",
        "date": "%d.%m.%Y",
        "padding": 8,
        "week_start": 0,               # first column of the calendar: 0 = Monday … 6 = Sunday
        "refresh_minutes": 15,         # how often Google Calendar events are fetched again
        "seconds": False,              # show seconds (a tick every second only while on)
        "command": "",                 # run this on click instead of opening the calendar
    },
    "solarclock": {                    # compact solar arc + time to the next sunrise / sunset (solar.py)
        "lat": None,                   # your place (degrees); None = worked out from the time zone
        "lon": None,                   # (solar.location(): the zone's own city, /usr/share/zoneinfo)
        "refresh": 60,                 # seconds: the longest wait (never below 60); it wakes when the countdown changes
        "sky_width": 21,
        "sky_height": 16,
        "pad_left": 6,
        "gap": 5,
        "pad_right": 8,
    },
    "actioncenter": {
        "icon_size": 17,               # the bubble's ink 32 screen px
        "padding_left": 15,
        "padding_right": 15,
        "command": "nfua-actioncenter",
        # right-click menu: the Action Center's own --get / --set program (Focus assist is read
        # and set only through it) and the Settings page behind "Notification settings"
        "hooks": "nfua-actioncenter",
        "settings": "nfua-settings --page notifications",
    },
    "peek": {"width": 6,
             "use_peek": True,         # Use Peek: resting the pointer on Show desktop shows the desktop
             "hover_ms": 500},         # rest the pointer on it this long: look at the desktop until
                                       # you move away (0 = only on click)
    # Your own parts. type "script": a command that prints xfce4-genmon style output
    # (<txt> <img> <icon> <tool> <click> <txtclick> <iconclick> <css>), run every `period` seconds.
    # type "launcher": an icon that runs a command.
    # (a launcher without "icon_size" / "padding" gets LAUNCHER_DEFAULTS)
    "custom": {},
    # The taskbar is a hard screen edge: windows can't be dragged, resized or placed behind it (edge.py)
    "hard_edge": True,
    # Answer `xfce4-panel --plugin-event=…` / `xfce4-panel -r` from older scripts (see panelcompat.py)
    "xfce_panel_compat": True,
    # Power User Menu: Win+X or right-click on Start (power.py). [label, command] rows, "_" marks the
    # access key, "-" is a line. A row whose program is not installed is left out. Special commands:
    # "@power" = the "Shut down or sign out" submenu, "@desktop" = show the desktop,
    # "@shutdown-dialog" = the Shut Down NFUA OS box.
    # [label, command, desktop id]: the label shown is the program's own Name= (the label here only
    # when it has none); access keys are given out when the menu opens (power.with_keys: the "_"
    # letter here when the name still has it, else the first free one)
    "winx": [
        ["Apps and _Features", "nfua-programs", "nfua-programs"],     # "Uninstall a program"
        ["P_ower Options", "nfua-power", "nfua-power"],
        ["Event _Viewer", "nfua-eventviewer", "nfua-eventviewer"],
        ["S_ystem", "nfua-settings --system", "nfua-settings-system"],
        ["Device _Manager", "nfua-devmgr", "nfua-devmgr"],
        ["Network _Connections", "nfua-network", "nfua-network"],     # "Network Settings"
        ["Dis_k Management", "nfua-diskmgmt", "nfua-diskmgmt"],
        ["Computer Mana_gement", "nfua-compmgmt", "nfua-compmgmt"],
        ["Startup", "nfua-startup", "nfua-startup"],                   # "NFUA Startup"
        "-",
        ["Term_inal", "xfce4-terminal"],
        ["Terminal (_Admin)", "xfce4-terminal --title 'Terminal (Admin)' -x sudo -i"],
        "-",
        ["_Task Manager", "nfua-taskmgr --show", "nfua-taskmgr"],
        ["Setti_ngs", "nfua-settings", "nfua-settings"],
        ["Start _button settings…", "nfua-presets --configure start"],   # the Start button's patterns (hidden without nfua-presets)
        ["Start menu settings", "nfua-settings --page start"],            # Settings' Start menu page (M-135; no access key: its letters are taken)
        ["File _Explorer", _py("nfua-explorer", "run.py"), "nfua-explorer"],
        ["Commander", "nfua-commander", "nfua-commander"],              # "NFUA Commander"
        ["_Search", "nfua-search", "nfua-search"],
        ["_Run", "nfua-run", "nfua-run"],
        "-",
        ["Sh_ut down or sign out", "@power"],
        ["_Desktop", "@desktop"],
    ],
    # Turn system icons on or off ("layout" is the Input Indicator). Off = the part is
    # left out wherever "items" lists it ("clock" covers the solar clock too).
    "system_icons": {"clock": True, "volume": True, "network": True, "layout": True, "actioncenter": True, "battery": True},
    # What the power entries run (menu above and `nfua-taskbar --shutdown-dialog`). "others" = the
    # "Restart to ..." entries of this PC (power.py: id, label, name, text, command, icon): none by
    # default (the box is one row: Shut down, Restart, Sign out); a PC with another system, a second
    # copy or a firmware shortcut lists its own in config.json, their icons in the config folder's
    # icons/power.
    "power": {
        "box_layout": "grid",          # the Shut Down box: "grid" (3 x 2 big icons) or "list" (icon + name rows)
        "shutdown": "xfce4-session-logout --halt --fast",
        "restart": "xfce4-session-logout --reboot --fast",
        "signout": "xfce4-session-logout --logout",
        "others": [],
    },
    "menu": {                          # right-click on the bar
        "task_manager": "nfua-taskmgr --show",
        "tray_settings": "nfua-tray",  # the "Notification Area Icons" window (also: right-click ^)
        # "Taskbar settings" / "Start menu settings" / "Adjust date/time": pages of the Settings window.
        # Without that program "Taskbar settings" opens config.json in the editor below, as before.
        "taskbar_settings": "nfua-settings --page taskbar",
        "start_settings": "nfua-settings --page start",
        "datetime_settings": "nfua-settings --page dateandtime",
        "settings_editor": "notepad",
    },
}


# Use small taskbar buttons: the sizes the bar then uses (the stored values stay as they are)
SIZES = {"small": {"height": 30, "icon": 16}, "normal": {"height": 40, "icon": 24}, "large": {"height": 48, "icon": 32}}

# size small / large: the parts that do not follow the height by themselves. The notification
# area and the system icons keep the small-icon size at every bar size (only the app buttons grow),
# so they are not here.
SMALL = {"clock": {"date": ""}, "solarclock": {"sky_width": 19, "sky_height": 14}}
LARGE = {"solarclock": {"sky_width": 21, "sky_height": 16}}


# The modern look (internally "w11"), normal size: a 48 px bar, 44 px app tiles with 24 px icons
MODERN_NORMAL = {"height": 48, "start": {"width": 44}, "search": {"icon_size": 20, "padding": 12},
                 "taskview": {"icon_size": 20, "padding": 12}, "tasks": {"button_width": 44, "icon_size": 24, "gap": 0},
                 # the notification area at the classic look's even 24 px pitch (user, 2026-11-20: "space between icons
                 # too wide"): every tray icon, network and volume part = icon + 2 x padding + its tile's 2 + 2 px
                 "tray": {"icon_size": 16, "padding": 2}, "network": {"icon_size": 16, "padding": 2},
                 "battery": {"icon_size": 20, "padding_left": 2, "padding_right": 2},
                 "volume": {"icon_size": 20, "padding": 0}, "actioncenter": {"icon_size": 20, "padding_left": 10, "padding_right": 10}}
# ... small and large: the classic look's steps (16 / 24 / 32 px app icons), the same proportions
# (a tile is 5/6 of the bar, a button 4 px wider than its tile; the tray keeps its small icons)
MODERN = {
    # small (M-38): Start, Search, Task View and the app buttons on one 28 px pitch (each part 28 with its tile's
    # 2 + 2); the automatic logo is 16 px there (effective())
    "small": {"height": 30, "start": {"width": 28}, "search": {"icon_size": 16, "padding": 4},
              "taskview": {"icon_size": 16, "padding": 4}, "tasks": {"button_width": 28, "icon_size": 16, "gap": 0},
              "volume": {"icon_size": 16, "padding": 2}, "actioncenter": {"icon_size": 16, "padding_left": 8, "padding_right": 8}},
    "large": {"height": 60, "start": {"width": 54}, "search": {"icon_size": 24, "padding": 15},
              "taskview": {"icon_size": 24, "padding": 15}, "tasks": {"button_width": 54, "icon_size": 32, "gap": 0},
              "volume": {"icon_size": 20, "padding": 0}, "actioncenter": {"icon_size": 24, "padding_left": 12, "padding_right": 12}},
}


def tile_size(height):
    """The modern look's rounded tile across the bar: 5/6 of the bar (40 at 48, 24 at 30, 50 at 60)."""
    return _even(int(height) * 5 / 6.0)


def _even(v):
    return max(8, 2 * int(round(v / 2.0)))


def auto_sizes(data):
    """Sizes set to "auto" follow the bar's height with the classic taskbar ratios
    (measured: 40 px bar at 200 %: 24 px icons, buttons 49 apart, Start 50 wide with a 16 px logo)."""
    h = int(data.get("height") or 40)
    tasks, start = data.setdefault("tasks", {}), data.setdefault("start", {})
    if tasks.get("icon_size") == "auto":                # the preset's icon, or 60 % of a fixed height
        preset = data.get("_preset")
        tasks["icon_size"] = SIZES[preset]["icon"] if preset else _even(h * 0.6)
    if tasks.get("button_width") == "auto":
        tasks["button_width"] = max(20, int(round(h * 1.225)) - int(tasks.get("gap") or 0))
    if start.get("width") == "auto":
        start["width"] = int(round(h * 1.25))
    if start.get("logo") == "auto":
        start["logo"] = _even(h * 0.4)
    for part in ("search", "taskview"):
        c = data.setdefault(part, {})
        if c.get("icon_size") == "auto":
            c["icon_size"] = _even(h * 0.4)
        if c.get("padding") == "auto":
            c["padding"] = max(0, (int(round(h * 1.2)) - int(c["icon_size"])) // 2)
    return data


def effective(stored, gtk_scale=None):
    """What the bar uses: the stored settings with the options that change other sizes applied.
    GTK_SCALE: the whole scale GTK draws at now (see fractional_scale), None = not known."""
    data = copy.deepcopy(stored)
    size = data.get("size") if data.get("size") in SIZES else "normal"
    if data.get("small_buttons"):
        size = "small"                                  # the older key
    data["size"] = size
    height = data.get("height")
    preset = height in (None, "auto")
    if data.get("style") == "modern":
        _merge(data, copy.deepcopy(MODERN_NORMAL))      # the modern look, normal: its own 48 px, as before
        preset = size != "normal"                       # small / large: the size's height
    if preset:
        data["height"] = SIZES[size]["height"]
        data["_preset"] = size if data.get("style") != "modern" or size != "normal" else None
    if data.get("style") == "modern" and size in MODERN:
        over = copy.deepcopy(MODERN[size])
        h = over.pop("height")
        _merge(data, over)
        if preset:
            data["height"] = h
    if data.get("style") == "modern" and size == "small" and (data.get("start") or {}).get("logo", "auto") == "auto":
        data.setdefault("start", {})["logo"] = 16       # M-38: the automatic logo of the small modern bar (0.4 x 30 = 12 was lost in its tile)
    if size == "small":
        _merge(data, copy.deepcopy(SMALL))
    elif size == "large":
        _merge(data, copy.deepcopy(LARGE))
    auto_sizes(data)
    # the notification area's pitch (tray.pitch: "auto" = 24 classic, 28 modern; the user tries
    # both, 2026-11-20): every tray icon, network and volume part (and the ^) that wide, their
    # paddings worked out from it (the modern look's tiles add 2 + 2 px)
    tray = data.setdefault("tray", {})
    modern = data.get("style") == "modern"
    pitch = tray.get("pitch", "auto")
    pitch = (28 if modern else 24) if pitch in (None, "auto") else int(pitch)
    tile = 4 if modern else 0
    for part in ("tray", "network", "volume"):
        c = data.setdefault(part, {})
        c["padding"] = max(0, (pitch - int(c.get("icon_size", 16)) - tile) // 2)
    tray["pitch_px"] = pitch
    tasks = data.setdefault("tasks", {})
    if tasks.get("indicator") not in ("classic", "modern"):
        tasks["indicator"] = "modern" if data.get("style") == "modern" else "classic"
    clock = data.get("clock") or {}
    if clock.get("seconds") and "%S" not in (clock.get("time") or ""):
        clock["time"] = (clock.get("time") or "%H:%M") + ":%S"
    mult = fractional_scale(gtk_scale)
    if mult != 1.0:
        _scale_effective(data, mult)
        _snap_tray(data, mult)
    data["_scale_mult"] = mult                          # (geometry.json: the scale in force = GTK's x this)
    return data


def fractional_scale(gtk_scale=None):
    """S / floor(S) when the shell's display scale S is fractional (1.25 / 1.5 / 1.75), else 1.0.

    S = nfua_common.scale.shell_scale() (the Settings value in ~/.config/nfua/shell/scale.json, else
    the screen's default). At a fractional S the sign-in step (nfua_common.signin) gives GTK the
    whole scale floor(S) and the fonts 96 x S / floor(S) dpi, so the bar's logical px sizes are
    multiplied by the rest, S / floor(S): 48 at 1.5 = 72 logical px at GTK scale 1.
    GTK_SCALE: the whole scale GTK runs at now (the taskbar passes its monitor's). When it is not
    floor(S) the setting was changed after this sign-in and takes effect at the next one: 1.0 until
    then (the bar keeps the size of the scale it was signed in with).
    Only a missing library is caught: a wrong call must fail loudly (H-20: a call of a function
    that does not exist hid inside `except Exception` and the scaling never ran)."""
    try:
        from nfua_common import scale
    except ImportError:
        return 1.0
    s = scale.shell_scale()
    f = math.floor(s)
    if f < 1 or s == f:
        return 1.0
    if gtk_scale is not None and int(gtk_scale) != f:
        return 1.0
    return s / f


def _scale_effective(data, mult):
    """Scale logical-px taskbar dimensions by MULT when GTK's integer scale is floor(S)."""
    def sc(v):
        return int(round(v * mult)) if isinstance(v, (int, float)) and not isinstance(v, bool) else v

    for k in ("height", "vertical_width"):
        if k in data:
            data[k] = sc(data[k])
    fields = {
        "start": ("width", "logo"),
        "search": ("icon_size", "padding", "box_width"),
        "taskview": ("icon_size", "padding"),
        "tasks": ("button_width", "gap", "icon_size", "label_width", "preview_width", "preview_height"),
        "tray": ("icon_size", "icon_content", "padding", "pitch_px"),
        "network": ("icon_size", "padding"),
        "volume": ("icon_size", "padding"),
        "layout": ("padding_left", "padding_right"),
        "battery": ("icon_size", "padding_left", "padding_right"),
        "clock": ("padding",),
        "solarclock": ("sky_width", "sky_height", "pad_left", "gap", "pad_right"),
        "actioncenter": ("icon_size", "padding_left", "padding_right"),
        "peek": ("width",),
    }
    for sec, keys in fields.items():
        d = data.get(sec)
        if isinstance(d, dict):
            for k in keys:
                if k in d:
                    d[k] = sc(d[k])
    # the user's own parts ("custom"): a launcher's icon and padding (with the defaults items.py
    # uses when they are not written, so an entry without them grows too), a script's margins, a
    # second copy of a built-in part the keys of that part
    custom = data.get("custom")
    for d in (custom.values() if isinstance(custom, dict) else ()):
        if not isinstance(d, dict):
            continue
        kind = d.get("type")
        if kind == "launcher":
            d.setdefault("icon_size", LAUNCHER_DEFAULTS["icon_size"])
            d.setdefault("padding", LAUNCHER_DEFAULTS["padding"])
            keys = ("icon_size", "padding")
        elif kind == "script":
            keys = ("margin_left", "margin_right")
        else:
            keys = fields.get(kind, ())
        for k in keys:
            if k in d:
                d[k] = sc(d[k])


def _snap_tray(data, mult):
    """At a fractional scale the notification area's slot takes the nearest size tray pictures are
    made in (iconsnap.TRAY_LADDER: 20 at 125 %, 24 at 150 %, 32 at 175 % instead of 28), so an app's
    exact-size picture is drawn 1:1; the padding gives back what the icon took, the slot's pitch stays."""
    import iconsnap
    tray = data.get("tray")
    if not isinstance(tray, dict) or not isinstance(tray.get("icon_size"), int):
        return
    old = tray["icon_size"]
    new = iconsnap.tray_slot(old, mult)
    if new != old:
        tray["padding"] = max(0, int(tray.get("padding", 0)) - (new - old) // 2)
        tray["icon_size"] = new


def _merge(base, over):
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict) and k not in ("labels",):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


# Older values still understood when reading config.json / `--set` (settings.check).
ALIASES = {
    "tasks.running_style": {"classic": "button"},
}


def migrate(data):
    """Older values in a (stored / user) configuration -> today's names, in place. True if any."""
    changed = False
    if not isinstance(data, dict):
        return False
    for key, names in ALIASES.items():
        *path, last = key.split(".")
        node = data
        for part in path:
            node = node.get(part) if isinstance(node, dict) else None
        if isinstance(node, dict) and isinstance(node.get(last), str) and node[last] in names:
            node[last] = names[node[last]]
            changed = True
    start = data.get("start")
    if isinstance(start, dict):                        # the old defaults named the display ":0.0" outright
        for key in ("command", "drag_command"):
            v = start.get(key)
            if isinstance(v, str):
                bare = re.sub(r"^env DISPLAY=:0(?:\.0)? +", "", v)
                if bare != v:
                    start[key] = bare
                    changed = True
    return changed


def migrated_ok():
    """True when the new folder holds the old one's copy (the mark is written last)."""
    return os.path.lexists(os.path.join(CONFIG_DIR, paths.MARK))


def migrated_from():
    try:
        with open(os.path.join(CONFIG_DIR, paths.MARK)) as f:
            return json.load(f).get("from")
    except (OSError, ValueError, AttributeError):
        return None


FOLDER = {}                              # migrate_folder()'s answer in this process ("migrated" in --status)


def folder_once():
    """migrate_folder() the first time a Config is made in this process (the bar, --set, install.py)."""
    if not FOLDER:
        try:
            FOLDER.update(migrate_folder())
        except (OSError, RuntimeError) as e:          # copy failed: the next start tries again
            FOLDER.update(done=False, why="failed: %s" % e)
            print("taskbar: the old settings folder was not copied: %s" % e, flush=True)
    return FOLDER


class Config:
    """`stored`: the defaults with config.json over them (what --get / --set see); `data` (and
    cfg[...]): what the bar uses, the same with effective() applied. GTK_SCALE: the whole scale
    GTK draws at (a number or a function giving it; see fractional_scale)."""
    def __init__(self, gtk_scale=None):
        folder_once()
        self.gtk_scale = gtk_scale
        self.data = copy.deepcopy(DEFAULTS)
        self.stored = copy.deepcopy(DEFAULTS)
        self.user = {}
        self.error = None
        self.load()

    def load(self):
        self.stored = copy.deepcopy(DEFAULTS)
        self.user = {}
        self.error = None
        try:
            with open(CONFIG_FILE, encoding="utf-8") as f:
                user = json.load(f)
            if not isinstance(user, dict):
                raise ValueError("config.json must hold one { } object")
            migrate(user)                # older value names: today's (written back on the next save)
            self.user = user
            _merge(self.stored, copy.deepcopy(user))
            if "alignment" not in user and self.stored.get("style") == "modern":
                self.stored["alignment"] = "center"
        except FileNotFoundError:
            pass
        except Exception as e:           # a typo in the file must not take the taskbar down
            self.error = "%s: %s" % (CONFIG_FILE, e)
            self.stored = copy.deepcopy(DEFAULTS)
            self.user = {}
        gs = self.gtk_scale() if callable(self.gtk_scale) else self.gtk_scale
        self.data = effective(self.stored, gs)
        return self

    def __getitem__(self, key):
        return self.data[key]

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set_user(self, section, key, value):
        """Change one setting and write config.json (only user-changed keys are stored)."""
        if self.error:
            return False
        self.stored.setdefault(section, {})[key] = value
        self.data.setdefault(section, {})[key] = value
        self.user.setdefault(section, {})[key] = value
        return self.save()

    def set_many_user(self, section, values):
        """Change several settings of one section and write config.json once."""
        if self.error:
            return False
        for key, value in values.items():
            self.stored.setdefault(section, {})[key] = value
            self.data.setdefault(section, {})[key] = value
            self.user.setdefault(section, {})[key] = value
        return self.save()

    def set_top(self, key, value):
        """Change a top-level setting (e.g. "items") and write config.json."""
        if self.error:
            return False
        self.stored[key] = value
        self.data[key] = value
        self.user[key] = value
        return self.save()

    def save(self):
        if self.error:
            return False
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp = "%s.%d.tmp" % (CONFIG_FILE, os.getpid())
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.user, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, CONFIG_FILE)
        self.saved_at = os.stat(CONFIG_FILE).st_mtime_ns
        return True
