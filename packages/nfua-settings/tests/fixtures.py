"""Builds the sandbox HOME for the GUI test: fake configs, fake sister projects, fake tools.
Nothing here is copied from the real HOME."""
import json
import os
import stat


def w(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    if mode:
        os.chmod(path, mode)


def tool(bindir, name, body="", out=""):
    w(os.path.join(bindir, name),
      '#!/bin/bash\necho "%s $*" >> "$NFUA_SETTINGS_CALLS"\n%s\n%s' % (name, body, ("cat <<\'EOF\'\n%s\nEOF\n" % out) if out else ""),
      0o755)


HERE = os.path.dirname(os.path.realpath(__file__))


def hook(W, name, settings, where="settings", command=None, script=None, **more):
    """A stand-in app with --status/--set (tests/fakehook.py). command = name on PATH,
    script = path under the sandbox apps folder ($HOME/apps)."""
    w("%s/hooks/%s.json" % (W, name), json.dumps(dict(more, where=where, settings=settings), indent=1))
    if command:
        w("%s/bin/%s" % (W, command), '#!/bin/bash\nexport PYTHONPATH="%s"\nexec /usr/bin/python3 -c '
          '"import sys, fakehook; sys.exit(fakehook.main(\'%s\', sys.argv[1:]))" "$@"\n' % (HERE, name), 0o755)
    if script:
        w("%s/home/apps/%s" % (W, script), "import sys\nsys.path.insert(0, %r)\nimport fakehook\n"
          "sys.exit(fakehook.main(%r, sys.argv[1:]))\n" % (HERE, name))


TASKBAR_KEYS = [        # a part of `nfua-taskbar --keys` (its words), for the Taskbar page built from it
    ("locked", "true / false", "Lock the taskbar (unlocked: grips; the bar can be moved and resized)"),
    ("small_buttons", "true / false", "Use small taskbar buttons (a 32 px row, smaller icons, the time without the date)"),
    ("height", "whole number 24 to 200", "Height of the bar (logical px; 1 px = 2 screen px at 200 %)"),
    ("items", "JSON list of part names (or a,b,c)", "The parts, left to right (Search and Task View find their own place)"),
    ("search.mode", "hidden / icon / box", "Search: Hidden / Show search icon / Show search box"),
    ("taskview.shown", "true / false", "Show Task View button"),
    ("tasks.pinned", "JSON list of names (or a,b,c)", "Pinned apps, left to right"),
    ("tasks.button_width", "whole number 20 to 400", "Width of an app button"),
    ("tasks.icon_size", "whole number 8 to 128", "Size of the app icons"),
    ("tasks.group_click", "list / last / cycle", "Click on an app with several windows: list / last window / cycle"),
    ("tasks.hover_list", "true / false", "Show the window list when the pointer rests on an app"),
    ("tasks.previews", "true / false", "Small live pictures of the windows in the list"),
    ("tasks.middle_click", "new / close / none", "Middle click on an app: new window / close / nothing"),
    ("tasks.combine", "always / when_full / never",
     "Combine taskbar buttons: Always, hide labels / When taskbar is full / Never"),
    ("tasks.badges", "true / false", "Show badges on taskbar buttons"),
    ("tray.order", "JSON list of names (or a,b,c)", "Order of all known notification area icons"),
    ("tray.hide_passive", "true / false", "Hide icons that say they are passive"),
    ("tray.show_all", "true / false", "Always show all icons in the notification area"),
    ("volume.step", "whole number 1 to 50", "Volume change per wheel notch or key press (%)"),
    ("layout.labels", 'JSON object, e.g. {"us": "EN"}', "Names shown for the keyboard layouts"),
    ("clock.time", "strftime text, e.g. %H:%M", "Time format (strftime)"),
    ("solarclock.lat", "number -90 to 90", "Latitude of the solar clock"),
    ("peek.use_peek", "true / false", "Use Peek to preview the desktop (pointer on Show desktop)"),
    ("peek.hover_ms", "whole number 0 to 60000", "Rest the pointer on Show desktop this long to peek"),
    ("system_icons.clock", "true / false", "Turn system icons on or off: Clock"),
    ("system_icons.volume", "true / false", "Turn system icons on or off: Volume"),
    ("system_icons.network", "true / false", "Turn system icons on or off: Network"),
    ("hard_edge", "true / false", "Hard screen edge: the pointer cannot leave the taskbar downwards"),
    ("style", "classic / modern", "The look: Classic or Modern (centred apps, rounded tiles, pills)"),
    ("alignment", "center / left", "Taskbar alignment (Modern look): Center / Left"),
    ("size", "small / normal / large", "Taskbar buttons: small (30 px bar, 16 px icons) / normal (40, 24, Windows 10's) / "
                                       "large (48, 32)"),
    ("autohide", "true / false", "Automatically hide the taskbar"),
    ("start.width", "auto (follows the height, Windows' ratio) or whole number 20 to 400", "Width of the Start button"),
    ("start.logo_colours", "mono / esports / ua-dual / ua-left-flag, one colour (name or #rrggbb), or 9 colours a,b,...",
     "Colours of the Start logo: a preset, one colour, or 9 colours row by row"),
    ("start.hover_effect", "none / glow", "Pointer over Start: none / glow (a soft neon glow behind the logo)"),
    ("start.glow_colour", "accent, or #rrggbb", "Colour of that glow: accent or #rrggbb"),
    ("start.glow_strength", "whole number 0 to 100", "Strength of the Start hover glow at its centre, 0 to 100"),
    ("colors.background", "#rrggbb, or null (the colour of the dark / light look)",
     "Colour: Bar background (both looks; null = the dark / light look's own)"),
    ("edge", "bottom / top / left / right", "Taskbar location on screen: Bottom / Top / Left / Right"),
]

# the newer `nfua-taskbar --keys --json` (contract: notes/briefs/taskbar-settings-page-rework.md), renamed values
TASKBAR_KEYS_JSON = [
    {"key": "style", "type": "choice", "values": ["classic", "modern"], "labels": ["Classic", "Modern"],
     "default": "classic", "label": "Taskbar style", "help": "Modern centres the apps and uses rounded tiles.",
     "group": "taskbar", "advanced": False},
    {"key": "alignment", "type": "choice", "values": ["left", "center"], "labels": ["Left", "Centered"],
     "default": "center", "label": "Taskbar alignment", "help": "", "group": "taskbar", "advanced": False,
     "depends": {"key": "style", "is": ["modern"]}},
    {"key": "size", "type": "choice", "values": ["small", "normal", "large"], "labels": ["Small", "Normal", "Large"],
     "default": "normal", "label": "Button size", "help": "", "group": "taskbar", "advanced": False},
    {"key": "locked", "type": "toggle", "default": True, "label": "Lock the taskbar", "help": "", "group": "taskbar",
     "advanced": False},
    {"key": "small_buttons", "type": "toggle", "default": False, "label": "Small buttons", "help": "",
     "group": "taskbar", "advanced": True, "hidden": True},
    {"key": "tasks.combine", "type": "choice", "values": ["always", "when_full", "never"],
     "labels": ["Always, hide labels", "When the taskbar is full", "Never"], "default": "always",
     "label": "Combine taskbar buttons", "help": "", "group": "taskbar", "advanced": False},
    {"key": "height", "type": "number", "min": 24, "max": 200, "unit": "px", "auto": True, "default": "auto",
     "label": "Bar height", "help": "", "group": "layout", "advanced": True},
    {"key": "search.mode", "type": "choice", "values": ["hidden", "icon", "box"],
     "labels": ["Hidden", "Search icon", "Search box"], "default": "icon", "label": "Search", "help": "",
     "group": "items", "advanced": False},
    {"key": "system_icons.clock", "type": "toggle", "default": True, "label": "Clock", "help": "", "group": "items",
     "advanced": False},
    {"key": "tray.show_all", "type": "toggle", "default": False, "label": "Always show all icons in the notification area",
     "help": "", "group": "tray", "advanced": False},
    {"key": "tasks.hover_list", "type": "toggle", "default": True, "label": "Show the window list on hover", "help": "",
     "group": "apps", "advanced": False},
    {"key": "tasks.previews", "type": "toggle", "default": True, "label": "Show window previews", "help": "",
     "group": "apps", "advanced": False, "depends": {"key": "tasks.hover_list", "is": [True]}},
    {"key": "tasks.hover_delay_ms", "type": "number", "min": 0, "max": 60000, "unit": "ms", "default": 400,
     "label": "Wait before the window list shows", "help": "", "group": "apps", "advanced": True},
    {"key": "start.logo_effects", "type": "toggle", "default": True, "label": "Start button effects",
     "help": "Patterns for programs, timers, Game Mode and glows. Off keeps the plain logo.", "group": "start",
     "advanced": False},
    {"key": "start.logo_privacy", "type": "toggle", "default": False, "label": "Still show microphone and camera use",
     "help": "", "group": "start", "advanced": False, "depends": {"key": "start.logo_effects", "is": [False]}},
    {"key": "start.hover_effect", "type": "choice", "values": ["none", "glow"], "labels": ["No effect", "Glow"],
     "default": "none", "label": "Pointer over Start", "help": "", "group": "start", "advanced": False},
    {"key": "start.glow_strength", "type": "number", "min": 0, "max": 100, "unit": "%", "default": 60,
     "label": "Glow strength", "help": "", "group": "start", "advanced": False,
     "depends": {"key": "start.hover_effect", "is": ["glow"]}},
    {"key": "clock.time", "type": "text", "default": "%H:%M", "label": "Time format", "help": "strftime codes.",
     "group": "clock", "advanced": False},
    {"key": "colors.background", "type": "colour", "default": None, "label": "Bar background", "help": "",
     "group": "colours", "advanced": True},
    {"key": "layout.labels", "type": "json", "default": {"us": "EN"}, "label": "Names of the keyboard layouts",
     "help": "", "group": "input", "advanced": True},
    {"key": "drives.autoplay", "type": "choice", "values": ["ask", "open", "nothing"],
     "labels": ["Ask me", "Open its folder", "Do nothing"], "default": "ask",
     "label": "When a removable drive is plugged in", "help": "", "group": "drives", "advanced": False},
    {"key": "edge", "type": "choice", "values": ["bottom", "top", "left", "right"],
     "labels": ["Bottom", "Top", "Left", "Right"], "default": "bottom", "label": "Taskbar location on screen",
     "help": "", "group": "taskbar", "advanced": False},
]


def seed_hooks(W):
    hook(W, "nfua-taskbar", {
        "height": 46, "items": ["start", "tasks", "tray", "volume", "layout", "clock", "actioncenter", "peek"],
        "tasks.pinned": ["nfua-explorer"], "tasks.group_click": "list", "tasks.hover_list": True,
        "tasks.previews": True, "tasks.middle_click": "new", "tasks.drop_files": "open",
        "tasks.super_number_keys": True, "tasks.this_workspace_only": False, "tasks.hover_delay_ms": 400,
        "tasks.preview_width": 200, "tasks.preview_height": 120, "tasks.button_width": 52,
        "tasks.icon_size": 32, "tasks.attention_flashes": 6, "tray.new_icons": "overflow",
        "tray.hide_passive": False, "tray.shown": ["a", "b"], "volume.step": 5, "volume.osd": True,
        "volume.media_keys": True, "volume.osd_ms": 1500, "volume.max": 100, "layout.click": "list",
        "layout.labels": {"us": "EN", "ua": "UA"}, "clock.time": "%H:%M", "clock.date": "%d.%m.%Y",
        "clock.week_start": 0, "peek.hover_ms": 500, "hard_edge": True, "locked": True, "small_buttons": False,
        "peek.use_peek": True, "tasks.badges": True, "tasks.combine": "always", "search.mode": "icon",
        "taskview.shown": True, "system_icons.clock": True, "system_icons.volume": True, "system_icons.network": True,
        "solarclock.lat": 49.84, "tray.order": [], "tray.show_all": False,
        "drives.enabled": True, "drives.autoplay": "ask", "style": "classic", "alignment": "center", "size": "normal",
        "autohide": False, "start.width": "auto", "start.logo_colours": "mono", "start.hover_effect": "none",
        "start.glow_colour": "accent", "start.glow_strength": 60, "colors.background": None, "colors.accent": None,
        "accent": False, "edge": "bottom",
        "start.logo_effects": True, "start.logo_privacy": False},
        command="nfua-taskbar", extra={"config_error": None, "tray": {"shown": ["a", "b"], "hidden": ["c-app"]}},
        keys=TASKBAR_KEYS,
        allowed={"tasks.middle_click": ["new", "close", "none"], "tasks.combine": ["always", "when_full", "never"],
                 "search.mode": ["hidden", "icon", "box"], "tasks.group_click": ["list", "last", "cycle"],
                 "drives.autoplay": ["ask", "open", "nothing"], "style": ["classic", "modern"],
                 "alignment": ["center", "left"], "size": ["small", "normal", "large"],
                 "start.hover_effect": ["none", "glow"]})
    hook(W, "nfua-desktop", {"wallpaper_hue_shift": "off"}, command="nfua-desktop",
         extra={"config_error": None}, allowed={"wallpaper_hue_shift": ["off", "slow", "medium", "fast"]})
    hook(W, "search", {"memory_cap": "auto", "flyout.layout": "auto"}, script="nfua-search/run.py",
         allowed={"memory_cap": ["auto", "on", "off"], "flyout.layout": ["auto", "full", "compact"]})
    hook(W, "startmenu", {"layout": "classic", "modern_show_recent": True,
                          "left_theme": "light", "category_icons": "multi", "hover_ms": 50, "home_max": 11,
                          "size_preset": "normal", "width": 407, "right_width": 151, "height": 490,
                          "row_height": 32, "icon_size": 24, "font_px": 13, "font_role": "ui",
                          "power_button": "restart", "pinned": ["a.desktop"], "pinned_folders": [],
                          "hidden": ["h.desktop"], "all_order": [], "folder_order": {}},
         script="nfua-startmenu/nfua-startmenu.py", allowed={"layout": ["classic", "modern"],
                                                              "left_theme": ["follow", "light", "dark", "black"],
                                                              "category_icons": ["multi", "nfua"],
                                                              "size_preset": ["compact", "normal", "large"],
                                                              "power_button": ["shutdown", "restart", "sleep", "lock",
                                                                               "logoff"]})
    hook(W, "nfua-taskmgr", {"whiteMode": True, "themeMode": "white", "alwaysOnTop": False, "minimizeOnUse": False,
                             "hideWhenMinimized": False, "trayIcon": False, "keepRunning": True, "appHistory": True,
                             "confirmEndTask": True, "font": "Stand-in Sans", "textSize": 9, "netUnit": 5,
                             "updateSpeed": 1, "graphSpan": 60, "defaultTab": "performance"},
         where=None, command="nfua-taskmgr")
    hook(W, "notepad", {"wrap": True, "statusbar": True, "zoom": 100, "dark": False, "theme": "follow", "super": False,
                        "restore_unsaved": True, "keep_on_close": False, "font_family": "Arial",
                        "font_style": "Regular", "font_pt": 11.0, "new_eol": "lf"}, command="nfua-notepad",
         running=False)
    hook(W, "nfua-frames", {"title_height": 60, "border": 2, "border_color": "#4c4e51", "title_active": "#000000",
                            "title_follow_accent": False, "effective_title_active": "#000000",
                            "title_inactive": "#2a2a2a", "text_active": "#ffffff", "text_inactive": "#aaaaaa",
                            "close_hover": "#c42b1c", "close_pressed": "#b93427", "title_alignment": "left",
                            "show_app_icon": True, "button_layout": "O|HMC", "accent_border": False,
                            "accent_color": "#0078d7", "button_style": "current", "corner_radius": 0}, command="nfua-frames",
         running=False)
    hook(W, "nfua-overlay", {"backend": "auto", "quality": "balanced", "fps": "60", "codec": "hevc",
                             "replay_seconds": 120, "bitrate": 50, "cursor": True, "desktop_audio": True,
                             "mic": True, "hotkeys_enabled": False}, command="nfua-overlay",
         allowed={"backend": ["auto", "kms", "x11"], "quality": ["balanced", "high", "lossless"],
                  "fps": ["60", "120", "160"], "codec": ["hevc", "h264", "av1"]})
    hook(W, "nfua-presets", {"osd": True, "theme": "follow", "auto_fps_sync": False}, command="nfua-presets",
         allowed={"theme": ["follow", "dark", "light"]}, extra={"applied": "Default"})
    hook(W, "nfua-cleanup", {"storage_sense": False, "trash_days": 30, "low_space_percent": 10}, command="nfua-cleanup")
    hook(W, "nfua-sound", {"theme": "follow", "enable_event_sounds": True, "sound_scheme": "nfua-default"},
         command="nfua-sound")
    hook(W, "nfua-gamemode", {"cpu_mode": "auto"}, where="settings", command="nfua-gamemode",
         allowed={"cpu_mode": ["auto", "manual", "off"]},
         extra={"on": False, "frozen": 0, "split": False, "game_running": False})
    hook(W, "nfua-voice", {"model": "large-v3-turbo", "device": "auto", "language": "layout", "idle_s": 0},
         command="nfua-voice")
    hook(W, "nfua-dictate", {"model": "large-v3", "device": "auto", "language": "layout", "live_text": True,
                             "idle_s": 120}, command="nfua-dictate")
    hook(W, "actioncenter", {"toast_ms": 5000, "keep_low_urgency": True, "toasts_over_fullscreen": False,
                             "low_urgency_toasts": False, "tray_icon": False, "tiles": ["dnd", "snip"],
                             "muted": [["x", "X app"]], "quiet": [], "focus_assist": {"on": False, "until": 0}},
         where=None, script="nfua-actioncenter/run.py")
    hook(W, "clipboard", {"history_size": 25, "pinned_limit": 100, "size_budget_mb": 256, "persistence": True,
                          "excluded_apps": [], "position": "tray"}, script="nfua-clipboard/run.py")
    hook(W, "watcher", {"badge_levels": ["critical", "error"], "inbox_levels": ["critical"],
                        "show_icon": "critical", "notify_critical": True, "dedup_minutes": 10,
                        "inbox_per_hour": 12, "notify_per_hour": 6, "context_lines": 50, "hook": "",
                        "secret_files": ["~/.secret"], "ignore": [], "ignore_selftest": True,
                        "ignore_automation_sessions": True}, script="nfua-eventviewer/watcher.py",
         locked=["hook", "secret_files"])
    hook(W, "explorer", {"show_hidden": False, "show_ext": True, "view": "large", "sort": [1, 0],
                         "folders_first": True, "folder_previews": True, "nav_visible": True,
                         "confirm_trash": True, "double_click_up": True, "index_search": True, "autoscroll": True,
                         "folder_icons": "classic", "menu_tools": True,
                         "pins": ["/home/u/Desktop", "/home/u/Downloads", "---", "/data/Films", "---", "/data/Music"]},
         script="nfua-explorer/run.py")
    hook(W, "copydialog", {"classic": False, "more_details": False, "write_step": 0, "write_depth": 3,
                           "parallel": False, "flush_moves": True}, where=None,
         script="nfua-explorer/copydialog.py")
    hook(W, "photoviewer", {"transparency": "dark", "keep_zoom": False, "smooth_zoom": True, "info_panel": False,
                            "filmstrip": False, "show_videos": True, "shuffle": False, "loop": True,
                            "ask_lossy": True, "resident": True, "slideshow_speed": 4000,
                            "targets": ["/pics/sorted", "/pics/best"]},
         script="nfua-photoviewer/run.py")
    hook(W, "snip", {"save_dir": "~/Desktop/Screenshots", "file_prefix": "Snip", "default_delay": 0,
                     "long_delay": 9, "ocr_langs": "auto", "marker_width": 4, "marker_color": "red",
                     "png_quality": 80}, command="snip")
    if not os.path.exists(W + "/bin/nfua-snip"):
        os.symlink("snip", W + "/bin/nfua-snip")
    paint = {"jpeg_quality": 92, "webp_quality": 90, "new_size": [1600, 900], "grid": False, "statusbar": True,
             "opts.fill.tol": 10, "opts.rect.mode": "outline", "opts.ellipse.mode": "outline",
             "tool": "brush", "recent": ["/x/a.png"]}
    for t in ("pencil", "brush", "highlighter", "eraser", "line", "arrow", "rect", "ellipse", "text", "blur",
              "pixelate"):
        paint["opts.%s.size" % t] = 3
    for t, k in (("line", "smooth"), ("arrow", "smooth"), ("rect", "smooth"), ("ellipse", "smooth"),
                 ("text", "smooth"), ("text", "bold"), ("text", "italic"), ("text", "opaque")):
        paint["opts.%s.%s" % (t, k)] = False
    hook(W, "paint", paint, script="nfua-paint/paint.py", running=False, locked=["recent"],
         allowed={"opts.rect.mode": ["outline", "both", "fill"]})
    hook(W, "nfua-startup", {}, where=None, command="nfua-startup", script="nfua-startup/run.py", extra={"items": [
        {"id": "one", "name": "One thing", "group": "Shell & UI", "on": True, "running": True},
        {"id": "two", "name": "Two thing", "group": "Shell & UI", "on": False, "running": False}]})
    hook(W, "nfua-alttab", {
        "show_delay_ms": 120, "thumb_height": 180, "font": "Arial", "font_px": 12, "scale": 0, "live": True,
        "live_fps": 15, "snapshot_on_focus": True, "this_workspace_only": False, "sticky": True,
        "snap_assist": True},
        command="nfua-alttab", extra={"grab": True})


def seed(W):
    home, cfg = W + "/home", W + "/home/.config"
    seed_sound(W)                    # every test gets the stand-in sound tools: never the real server
    # ---- taskbar
    w(home + "/apps/nfua-taskbar/config.py", "import os\nDEFAULTS = " + repr({
        "height": 46, "items": ["start", "tasks", "tray", "volume", "layout", "solarclock", "actioncenter", "peek"],
        "tasks": {"pinned": [], "group_click": "list", "hover_list": True, "previews": True, "middle_click": "new",
                  "drop_files": "open", "super_number_keys": True, "this_workspace_only": False},
        "tray": {"new_icons": "overflow", "hide_passive": False},
        "volume": {"step": 5, "osd": True, "media_keys": True},
        "layout": {"labels": {"us": "EN", "ua": "UA"}, "click": "list"},
        "clock": {"time": "%H:%M", "date": "%d.%m.%Y", "week_start": 0},
        "peek": {"hover_ms": 500}, "hard_edge": True}) + "\n")
    w(cfg + "/nfua/taskbar/config.json", json.dumps(
        {"tray": {"shown": ["a", "b"], "order": ["b", "a"]}, "tasks": {"pinned": ["nfua-explorer"]},
         "items": ["start", "tasks", "tray", "volume", "layout", "clock", "actioncenter", "peek"]}, indent=1) + "\n")
    # ---- desktop
    w(home + "/apps/nfua-desktop/config.py", "DEFAULTS = " + repr({
        "show_icons": True, "icon_size": 48, "auto_arrange": False, "align_to_grid": True, "sort": ["name", False],
        "special": {"pc": True, "home": True, "trash": True, "network": False}, "hide_duplicates": True,
        "wallpaper": {"image": "", "style": "fill", "color": "#000000"}, "wallpaper_history": [],
        "wallpaper_hue_shift": "off",
        "label": {"font": "Arial", "size_pt": 9.375, "smooth": True, "lines": 2},
        "single_click": False, "thumbnails": True, "shortcut_arrow": True, "drop_text": True}) + "\n")
    w(cfg + "/nfua/desktop/config.json", json.dumps(
        {"wallpaper": {"image": "/x/pic.jpg", "style": "fill", "color": "#102030"}, "icon_size": 48,
         "wallpaper_history": ["/x/pic.jpg"]}, indent=1) + "\n")
    # ---- start menu, task manager (read-only apps)
    w(home + "/apps/nfua-startmenu/nfua-startmenu.py", "LEFT_THEME = 'light'\nHOME_MAX = 11\n")
    w(cfg + "/nfua/startmenu/config.json", json.dumps({"pinned": ["a.desktop"], "hidden": [], "all_order": []}))
    w(cfg + "/nfua/taskmgr/config.ini", "[General]\nwhiteMode=true\nnetUnit=5\n\n[font]\nfamily=Stand-in Sans\nsize=9\n")
    # ---- action center
    w(cfg + "/nfua/actioncenter/config.json", json.dumps(
        {"dnd": False, "toast_ms": 5000, "muted": [["x", "X app"]], "quiet": [], "tiles": ["dnd", "snip"],
         "toasts_over_fullscreen": False, "low_urgency_toasts": False}))
    w(cfg + "/nfua/actioncenter/notifyrc",
      "[Applications][alpha]\nSeen=true\n\n[Applications][beta]\nSeen=true\nShowBadges=false\n"
      "ShowInHistory=false\nShowPopups=false\n\n[Applications][org.kde.konsole]\nSeen=true\nShowPopups=false\n"
      "Installed=false\n\n[Notifications]\nPopupTimeout=1000\n", 0o600)
    # ---- event watcher, explorer, search
    w(cfg + "/nfua/eventviewer/watcher.json", json.dumps(
        {"badge_levels": ["critical", "error"], "inbox_levels": ["critical"], "show_icon": "critical",
         "notify_critical": True, "dedup_minutes": 10, "inbox_per_hour": 12, "notify_per_hour": 6, "hook": "",
         "secret_files": ["~/.secret"], "ignore": [], "ignore_automation_sessions": True}, indent=1))
    w(cfg + "/nfua/explorer/copydialog.json", '{"more_details": false, "classic": false, "write_step": 0, '
                                             '"write_depth": 3, "parallel": false}')
    w(cfg + "/nfua/explorer/config.json", json.dumps({"show_hidden": False, "show_ext": True, "view": "large"}))
    w(home + "/apps/nfua-search/config.py", "DEFAULTS = " + repr({
        "locations": ["~"], "content": {"enabled": True, "network": False, "skip_private": True},
        "exclude_names": [], "exclude_files": [], "exclude_paths": ["/proc"], "skip_wine_prefixes": True,
        "skip_marked": True, "skip_browser_profiles": True, "index_hidden": True,
        "pause": {"fullscreen": True, "cpu_percent": 40}, "nightly": "03:30",
        "results": {"history": True}, "web": {"enabled": True, "url": "https://example.invalid/?q={q}"}}) + "\n")
    w(cfg + "/nfua/search/config.json", json.dumps({"exclude_paths": ["/proc", "/sys"]}, indent=1))
    # ---- default apps: two fake text editors, one of them must never be offered
    apps = home + "/.local/share/applications"
    for i, n in (("fakepad", "Fake Pad"), ("otherpad", "Other Pad"), ("nfua-paint", "Paint")):
        w("%s/%s.desktop" % (apps, i), "[Desktop Entry]\nType=Application\nName=%s\nExec=/bin/true %%f\n"
                                         "MimeType=text/plain;text/markdown;\n" % n)
    import subprocess
    subprocess.run(["update-desktop-database", apps], check=False)      # so gio lists the fake apps
    w(cfg + "/mimeapps.list", "[Default Applications]\ntext/plain=fakepad.desktop\n")
    w(cfg + "/autostart/one.desktop", "[Desktop Entry]\nName=One\nExec=true\n")
    w(cfg + "/autostart/two.desktop", "[Desktop Entry]\nName=Two\nExec=true\nHidden=true\n")
    # ---- fake system files and tools
    w(W + "/root/etc/apt/apt.conf.d/99-no-auto-updates", 'APT::Periodic::Enable "0";\nAPT::Periodic::Unattended-Upgrade "0";\n')
    w(W + "/root/etc/update-manager/release-upgrades", "[DEFAULT]\nPrompt=never\n")
    w(W + "/root/etc/os-release", 'PRETTY_NAME="Test OS"\n')
    b = W + "/bin"
    tool(b, "gsync", 'S="$HOME/gsync.state"; case "$1" in on) echo on > "$S";; off) echo off > "$S";; esac\n'
                     'echo "G-SYNC: $(cat "$S" 2>/dev/null || echo off)   indicator: off   permission: no"')
    tool(b, "check-patches", out="OK       fake-patch\nOK       other-patch")
    for n in ("brightness-toggle", "nfua-tray", "nfua-actioncenter", "nfua-clipboard",
              "xfce4-display-settings", "xfce4-keyboard-settings", "nfua-bench", "nfua-games",
              "nfua-cleanup", "nfua-restore", "nfua-resmon", "nfua-window-memory"):
        tool(b, n)
    tool(b, "nfua-phonelink",
         'if [ "$1" = "--status" ]; then echo \'{"name":"test-pc","port":1716,"running":true,"devices":[]}\'; fi')
    tool(b, "nfua-devices",
         'if [ "$1" = "--list" ]; then echo \'{"tiles":[]}\'; fi')
    tool(b, "nfua-sysprop",
         'if [ "$1" = "--mitigations" ]; then echo \'{"current_boot":true,"current_label":"On \\u2014 Safe Default","next_boot":true,"next_label":"On \\u2014 Safe Default","pending_reboot":false,"summary":{"total":3,"mitigated":2,"vulnerable":0,"not_affected":1},"read_only":false,"gate":null}\'; fi')
    seed_hooks(W)
    seed_network(W)


def seed_storage(W):
    """Fake drive list, fake SMART, two network shares (one of them hangs). Returns the env to set."""
    home = W + "/home"
    vol = home + "/backupvol"
    os.makedirs(vol + "/snapshots/2026-11-12")
    os.makedirs(vol + "/snapshots/2026-11-13")
    cfg = os.environ.get("XDG_CONFIG_HOME") or home + "/.config"
    w(cfg + "/nfua/settings/storage.json", json.dumps({        # the user's own roles and backups list
        "roles": {"by_serial": {"SER-C": "Windows clone"}, "by_label": {"clone_sys": "Bootable clone (clone_sys)"}},
        "backups": [{"kind": "dated-folders", "name": "Nightly snapshot", "label": "clone_sys", "folder": "snapshots"},
                    {"kind": "log", "name": "Bootable clone", "path": "~/apps/clone-tool/last-run.log",
                     "done": "ALL DONE", "note": "Refreshed only by hand"},
                    {"kind": "status-json", "name": "Online archive", "path": "~/.local/state/backup-tool/status.json"}]}))
    os.makedirs(home + "/vol/full")
    G = 1024 ** 3

    def part(label, fstype, size, mount=None, used=None, partlabel=""):
        return {"name": "p", "kname": "p", "path": "/dev/p", "type": "part", "size": size, "fstype": fstype,
                "label": label, "partlabel": partlabel, "uuid": "U-" + (label or "x"),
                "mountpoints": [mount] if mount else [None], "fssize": size if mount else None,
                "fsused": used if mount else None, "fsavail": (size - used) if mount else None}

    def disk(kname, model, serial, tran, size, children):
        return {"name": kname, "kname": kname, "path": "/dev/" + kname, "type": "disk", "size": size,
                "model": model, "serial": serial, "tran": tran, "rota": False, "rm": False, "fstype": None,
                "children": children}

    w(W + "/lsblk.json", json.dumps({"blockdevices": [
        disk("fakeD", "Plain Data 2TB", "SER-D", "sata", 2000 * G, [part("Dawn", "ntfs", 2000 * G)]),
        disk("fakeC", "Old SSD 1TB", "SER-C", "sata", 1000 * G,
             [part(None, None, 16 * 1024 ** 2, partlabel="Microsoft reserved partition"),
              part("WIN", "ntfs", 999 * G, home + "/vol/full", 950 * G)]),
        disk("fakeB", "Clone SSD 2TB", "SER-B", "sata", 2000 * G, [part("clone_sys", "ext4", 1999 * G, vol, 400 * G)]),
        {"name": "zram0", "kname": "zram0", "type": "disk", "size": G, "fstype": "swap", "mountpoints": ["[SWAP]"]},
        disk("fakeA", "Fast NVMe", "SER-A", "nvme", 1500 * G,
             [part("EFI", "vfat", G, "/boot/efi", G // 100), part("sys", "ext4", 1499 * G, "/", 200 * G)]),
    ]}))
    w(W + "/root/etc/fstab", "# test\nUUID=x / ext4 defaults 0 1\n"
      "//10.0.0.9/Big\\040Share /mnt/fake/Big\\040Share cifs guest 0 0\n"
      "//10.0.0.9/hung /mnt/fake/hung cifs guest 0 0\n//10.0.0.9/off /mnt/fake/off cifs guest 0 0\n")
    w(W + "/mounts", "systemd-1 /mnt/fake/Big\\040Share autofs rw 0 0\n//10.0.0.9/Big\\040Share /mnt/fake/Big\\040Share cifs rw 0 0\n"
      "//10.0.0.9/hung /mnt/fake/hung cifs rw 0 0\nsystemd-1 /mnt/fake/off autofs rw 0 0\n")
    w(home + "/apps/clone-tool/last-run.log", "rsync done\n[17:08:00] ALL DONE\n")
    w(home + "/.local/state/backup-tool/status.json",
      '{"time":"2026-11-13T05:15:29+02:00","result":"ok","detail":"tier1 uploaded"}')
    b = W + "/bin"
    tool(b, "sudo", '[ "$1" = "-n" ] && shift\nexec "$@"')
    w(b + "/sudo", '#!/bin/bash\n# stand-in sudo: never the real one in a test (logs, drops -n, runs the stand-in)\n'
      'echo "sudo $*" >> "$NFUA_SETTINGS_CALLS"\n[ "$1" = -n ] && shift\nexec "$@"\n', 0o755)
    tool(b, "smartctl", """case "$*" in
  *fakeA*) echo '{"smart_status":{"passed":true},"temperature":{"current":41},"power_on_time":{"hours":19031},"nvme_smart_health_information_log":{"percentage_used":3}}';;
  *fakeB*) echo '{"smart_status":{"passed":true},"temperature":{"current":30},"power_on_time":{"hours":100},"ata_smart_attributes":{"table":[{"id":177,"name":"Wear_Leveling_Count","value":90,"raw":{"value":1}}]}}';;
  *fakeC*) echo '{"smart_status":{"passed":false},"temperature":{"current":55},"power_on_time":{"hours":48548}}';;
  *) echo '{"smartctl":{"messages":[{"string":"Device is in STANDBY mode, exit(2)"}]}}';;
esac""")
    tool(b, "stat", """case "$*" in
  *-f*hung*) sleep 60;;
  *-f*Big*) echo "4096 1000 250";;
  *) exec /usr/bin/stat "$@";;
esac""")
    return {"NFUA_SETTINGS_LSBLK": W + "/lsblk.json", "NFUA_SETTINGS_MOUNTS": W + "/mounts"}


NM_SHOW = """GENERAL.DEVICE:eth9
GENERAL.TYPE:ethernet
GENERAL.STATE:100 (connected)
GENERAL.CONNECTION:Test wire
GENERAL.PRODUCT:Fake 2.5GbE Controller
GENERAL.HWADDR:AA:BB:CC:00:00:01
IP4.ADDRESS[1]:10.1.2.3/24
IP4.GATEWAY:10.1.2.1
IP4.DNS[1]:10.1.2.1
IP4.DNS[2]:9.9.9.9
IP6.ADDRESS[1]:fe80::1234:5678:9abc:def0/64
IP6.ADDRESS[2]:2001:db8::5/64
IP6.GATEWAY:fe80::1

GENERAL.DEVICE:lo
GENERAL.TYPE:loopback
GENERAL.STATE:100 (connected (externally))
GENERAL.CONNECTION:lo
GENERAL.PRODUCT:
GENERAL.HWADDR:00:00:00:00:00:00
IP4.ADDRESS[1]:127.0.0.1/8
IP4.GATEWAY:
IP6.GATEWAY:

GENERAL.DEVICE:eth8
GENERAL.TYPE:ethernet
GENERAL.STATE:20 (unavailable)
GENERAL.CONNECTION:
GENERAL.PRODUCT:Fake Gigabit Controller
GENERAL.HWADDR:AA:BB:CC:00:00:02
IP4.GATEWAY:
IP6.GATEWAY:

GENERAL.DEVICE:br-test
GENERAL.TYPE:bridge
GENERAL.STATE:100 (connected (externally))
GENERAL.CONNECTION:br-test
GENERAL.PRODUCT:
GENERAL.HWADDR:02:42:00:00:00:01
IP4.ADDRESS[1]:172.18.0.1/16
IP4.GATEWAY:
IP6.GATEWAY:
"""


def seed_network(W):
    """Stand-in network: two wired adapters under <root>/sys (one unplugged), a fake nmcli and a
    fake ip whose answers come from $W/net (mode file: ok | fail | hang)."""
    net, sysn = W + "/net", W + "/root/sys/class/net"
    for dev, carrier, speed, rx, tx in (("eth9", "1", "2500", 3 * 1024 ** 3, 512 * 1024 ** 2),
                                         ("eth8", "0", "-1", 0, 0)):
        os.makedirs("%s/%s/device" % (sysn, dev), exist_ok=True)
        w("%s/%s/carrier" % (sysn, dev), carrier + "\n")
        w("%s/%s/speed" % (sysn, dev), speed + "\n")
        w("%s/%s/address" % (sysn, dev), "aa:bb:cc:00:00:0%s\n" % ("1" if dev == "eth9" else "2"))
        w("%s/%s/statistics/rx_bytes" % (sysn, dev), "%d\n" % rx)
        w("%s/%s/statistics/tx_bytes" % (sysn, dev), "%d\n" % tx)
    os.makedirs(sysn + "/lo", exist_ok=True)
    w(net + "/mode", "ok")
    w(net + "/show.txt", NM_SHOW)
    w(net + "/general.txt", "full\n")
    w(net + "/addr.json", json.dumps([
        {"ifname": "lo", "address": "00:00:00:00:00:00", "addr_info": [{"family": "inet", "local": "127.0.0.1", "prefixlen": 8}]},
        {"ifname": "eth9", "address": "aa:bb:cc:00:00:01", "addr_info": [
            {"family": "inet", "local": "10.1.2.3", "prefixlen": 24}, {"family": "inet6", "local": "fe80::1", "prefixlen": 64}]},
        {"ifname": "eth8", "address": "aa:bb:cc:00:00:02", "addr_info": []}]))
    w(net + "/route.json", json.dumps([{"dst": "default", "gateway": "10.1.2.1", "dev": "eth9"}]))
    w(W + "/root/etc/resolv.conf", "nameserver 10.1.2.53\n")
    w(W + "/root/etc/hostname", "test-box\n")
    tool(W + "/bin", "nmcli", '''N="%s"
case "$(cat $N/mode)" in
  hang) sleep 60;;
  fail) echo "Error: NetworkManager is not running." >&2; exit 8;;
esac
case "$*" in
  *"device show"*) cat $N/show.txt;;
  *CONNECTIVITY*) cat $N/general.txt;;
  *) echo "unexpected nmcli call: $*" >&2; exit 2;;
esac''' % net)
    tool(W + "/bin", "ip", '''N="%s"
[ "$(cat $N/mode)" = hang ] && sleep 60
case "$*" in
  "-j addr") cat $N/addr.json;;
  "-j route show default") cat $N/route.json;;
  *) echo "unexpected ip call: $*" >&2; exit 2;;
esac''' % net)


# ---------------------------------------------------------------- mouse (tests/fakemouse.py)
MOUSE_TOOLS = ("xinput", "xfconf-query", "xsetroot", "xrdb", "udevadm", "xset",
               "dbus-update-activation-environment", "xfce4-find-cursor")
OLD_GUARD = """#!/bin/bash
# stand-in for the guard as it is today: flat and speed 0 only, no settings file
trap 'echo "old-guard stopped" >> "$NFUA_SETTINGS_CALLS"; exit' TERM INT
while true; do sleep 0.2; done
"""


def cursor_file(path, sizes, colour=0xffffffff, frames=1):
    """A small real Xcursor file: one square picture per size (and frame)."""
    import struct
    toc, chunks = [], []
    pos = 16 + 12 * len(sizes) * frames
    for size in sizes:
        for _ in range(frames):
            body = struct.pack("<9I", 36, 0xfffd0002, size, 1, size, size, 1, 2, 50) + struct.pack("<I", colour) * (size * size)
            toc.append(struct.pack("<III", 0xfffd0002, size, pos))
            chunks.append(body)
            pos += len(body)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"Xcur" + struct.pack("<III", 16, 0x10000, len(toc)) + b"".join(toc) + b"".join(chunks))


HOTKEYS_SCRIPT = """#!/bin/sh
# stand-in of <apps>/xfce-move/bin/apply-hotkeys.sh (the shell's defaults), same form
set -e
B=/home/user/.local/bin
cmd() { xfconf-query -c xfce4-keyboard-shortcuts -p "/commands/custom/$1" -n -t string -s "$2"; }
wm()  { xfconf-query -c xfce4-keyboard-shortcuts -p "/xfwm4/custom/$1" -n -t string -s "$2"; }
del() { xfconf-query -c xfce4-keyboard-shortcuts -p "$1" -r 2>/dev/null || true; }
del /commands/custom/Print
cmd "<Alt>q"              "$B/brightness-toggle"
cmd "<Alt>z"              "$B/brightness-toggle"
cmd "<Super>s"            "$B/nfua-search"          # search flyout
cmd "<Primary><Shift>Escape" "$B/nfua-taskmgr"
wm "<Super>d"         show_desktop_key
wm "<Super>Left"      tile_left_key
del "/xfwm4/custom/<Super>Tab"
echo "hotkeys applied"
"""


def seed_shortcuts(W):
    """The keyboard shortcuts world: the stand-in xfconf-query's channel xfce4-keyboard-shortcuts (defaults of
    the stand-in record + two Xfce ones), the record in the sandbox apps folder ($HOME/apps)/xfce-move/bin. Never the real channel."""
    if not os.path.exists(W + "/mouse-state.json"):
        seed_mouse(W)
    st = json.load(open(W + "/mouse-state.json"))
    s = lambda v: {"t": ["string"], "v": [v]}                                     # noqa: E731
    st["xfconf"]["xfce4-keyboard-shortcuts"] = {
        "/commands/custom/<Alt>q": s("/home/user/.local/bin/brightness-toggle"),
        "/commands/custom/<Alt>z": s("/home/user/.local/bin/brightness-toggle"),
        "/commands/custom/<Super>s": s("/home/user/.local/bin/nfua-search"),
        "/commands/custom/<Primary><Shift>Escape": s("/home/user/.local/bin/nfua-taskmgr"),
        "/commands/custom/XF86Mail": s("exo-open --launch MailReader"),
        "/commands/custom/override": {"t": ["bool"], "v": [True]},
        "/commands/custom/<Alt>F2/startup-notify": {"t": ["bool"], "v": [False]},
        "/xfwm4/custom/<Super>d": s("show_desktop_key"), "/xfwm4/custom/<Super>Left": s("tile_left_key"),
        "/xfwm4/custom/<Alt>F4": s("close_window_key")}
    w(W + "/mouse-state.json", json.dumps(st, indent=1))
    w(W + "/home/apps/xfce-move/bin/apply-hotkeys.sh", HOTKEYS_SCRIPT, 0o755)


def seed_accounts_app(W, users=None):
    """The stand-in nfua-accounts (tests/fakeaccountsapp.py), the sandbox copy of its autologin.py, a throwaway LightDM
    folder ($NFUA_ACCOUNTS_LIGHTDM_DIR). Returns the env to set."""
    import pwd
    import shutil
    me = pwd.getpwuid(os.getuid()).pw_name
    real = os.path.join(os.path.dirname(os.path.dirname(HERE)), "nfua-accounts", "autologin.py")   # the sister app
    os.makedirs(W + "/home/apps/nfua-accounts", exist_ok=True)
    shutil.copyfile(real, W + "/home/apps/nfua-accounts/autologin.py")       # its code, read only
    os.makedirs(W + "/lightdm-acc/lightdm.conf.d", exist_ok=True)
    w(W + "/lightdm-acc/lightdm.conf", "[LightDM]\n\n[Seat:*]\n#autologin-user=\n")
    base = {"real_name": "", "picture": "", "locked": False, "password_mode": 0, "password": "Password protected",
            "hint_set": False, "autologin": False, "shell": "/bin/bash", "groups": [], "signed_in": False,
            "is_current_user": False, "system": False, "known_to_accountsservice": True}
    us = users or [dict(base, name=me, display=me, uid=os.getuid(), type="administrator", account_type=1,
                        home="/home/" + me, signed_in=True, is_current_user=True),
                   dict(base, name="alice", display="Alice", uid=1001, type="standard", account_type=0, home="/home/alice"),
                   dict(base, name="daemonx", display="daemonx", uid=120, type="standard", account_type=0,
                        home="/nonexistent", system=True)]
    w(W + "/accounts-app.json", json.dumps({"users": us, "me": me, "accountsservice": True, "stand_in": True, "errors": [],
                                             "groups": [], "helper_installed": True, "read_only": False,
                                             "read_only_reason": ""}, indent=1))
    w("%s/bin/nfua-accounts" % W, '#!/bin/bash\nexport PYTHONPATH="%s"\nexec /usr/bin/python3 -c '
      '"import sys, fakeaccountsapp; sys.exit(fakeaccountsapp.main(sys.argv[1:]))" "$@"\n' % HERE, 0o755)
    return {"NFUA_ACCOUNTS_LIGHTDM_DIR": W + "/lightdm-acc"}


def seed_fonts(W, **state):
    """The stand-in nfua-fonts (tests/fakefonts.py): never the real font layers."""
    import fakefonts
    fakefonts.seed(W, **state)
    w("%s/bin/nfua-fonts" % W, '#!/bin/bash\nexport PYTHONPATH="%s"\nexec /usr/bin/python3 -c '
      '"import sys, fakefonts; sys.exit(fakefonts.main(sys.argv[1:]))" "$@"\n' % HERE, 0o755)


def seed_scroll(W, **state):
    """The stand-in nfua-scroll (tests/fakescroll.py): the wheel's lines per notch, its switch, the
    modifier rule and the per-app rules; never the real tool or its config."""
    import fakescroll
    fakescroll.seed(W, **state)
    w("%s/bin/nfua-scroll" % W, '#!/bin/bash\nexport PYTHONPATH="%s"\nexec /usr/bin/python3 -c '
      '"import sys, fakescroll; sys.exit(fakescroll.main(sys.argv[1:]))" "$@"\n' % HERE, 0o755)


def seed_mouse(W):
    """Two mice + a keyboard's pointer, the pointers / xsettings channels as on the real PC, an
    the stand-in nfua-scroll, the old guard, and ~/.icons with two small cursor themes (+ two that are not)."""
    home, cfg = W + "/home", os.environ.get("XDG_CONFIG_HOME") or W + "/home/.config"

    def props(left=True):
        p = {"Device Enabled": "1", "libinput Natural Scrolling Enabled": "0"}
        if left:
            p.update({"libinput Accel Speed": "0.000000", "libinput Accel Profiles Available": "1, 1, 1",
                      "libinput Accel Profile Enabled": "0, 1, 0", "libinput Left Handed Enabled": "0",
                      "Device Node": '"/dev/input/event3"'})
        return p
    flat = {"t": ["int", "int", "int"], "v": [0, 1, 0]}
    state = {"xinput": {"6": {"name": "Test Gear HS Dongle", "props": props()},
                        "7": {"name": "Test Gear HS Dongle Keyboard", "props": props(False)},
                        "9": {"name": "Other Mouse (2.4G)", "props": props()}},
             "xfconf": {"pointers": {
                 "/Test_Gear_HS_Dongle/Properties/libinput_Accel_Profile_Enabled": flat,
                 "/Test_Gear_HS_Dongle/Properties/libinput_Accel_Speed": {"t": ["double"], "v": [0.0]},
                 "/Unplugged_Mouse/Properties/libinput_Accel_Profile_Enabled": flat,
                 "/Unplugged_Mouse/Properties/libinput_Accel_Speed": {"t": ["double"], "v": [0.0]}},
                 "xsettings": {"/Net/DoubleClickTime": {"t": ["int"], "v": [400]},
                               "/Gtk/CursorThemeName": {"t": ["string"], "v": ["TestOne"]},
                               "/Gtk/CursorThemeSize": {"t": ["int"], "v": [32]}},
                 "accessibility": {"/StickyKeys": {"t": ["bool"], "v": [False]}}}}
    w(W + "/mouse-state.json", json.dumps(state, indent=1))
    for name in MOUSE_TOOLS:
        w("%s/bin/%s" % (W, name), '#!/bin/bash\nexport PYTHONPATH="%s"\nexec /usr/bin/python3 -c '
          '"import sys, fakemouse; sys.exit(fakemouse.main(\'%s\', sys.argv[1:]))" "$@"\n' % (HERE, name), 0o755)
    seed_scroll(W)
    w(home + "/.local/bin/mouse-flat-guard", OLD_GUARD, 0o755)
    w(home + "/.xsessionrc", "case x in\n  *)\n    export QT_SCREEN_SCALE_FACTORS=2 QT_QPA_PLATFORMTHEME=qt6ct \\\n"
                             "           XCURSOR_THEME=TestOne XCURSOR_SIZE=32 ;;\nesac\n# keyring line stays\n")
    w(cfg + "/gtk-3.0/settings.ini", "[Settings]\ngtk-theme-name=Greybird\ngtk-cursor-theme-name=TestOne\ngtk-cursor-theme-size=32\n")
    w(cfg + "/gtk-4.0/settings.ini", "[Settings]\ngtk-cursor-theme-name=TestOne\ngtk-cursor-theme-size=32\ngtk-font-name=Arial\n")
    w(home + "/.gtkrc-2.0", 'gtk-cursor-theme-size=32\ngtk-cursor-theme-name="TestOne"\ngtk-font-name="Arial 10"\n')
    w(cfg + "/qt6ct/qt6ct.conf", "[Appearance]\nstyle=Fusion\n\n[Interface]\ndouble_click_interval=400\nwheel_scroll_lines=3\n")
    icons = home + "/.icons"
    for n, colour in (("default", 0xffffffff), ("help", 0xff00ffff), ("progress", 0xffffff00), ("wait", 0xffff8800),
                      ("crosshair", 0xff00ff00), ("text", 0xffff00ff), ("not-allowed", 0xffff0000),
                      ("ns-resize", 0xff8888ff), ("ew-resize", 0xff88ff88), ("nwse-resize", 0xffff8888),
                      ("nesw-resize", 0xff88ffff), ("move", 0xffcccccc), ("pointer", 0xff4444ff)):
        cursor_file("%s/TestOne/cursors/%s" % (icons, n), (24, 32), colour, frames=3 if n == "wait" else 1)
    os.symlink("default", icons + "/TestOne/cursors/left_ptr")
    w(icons + "/TestOne/index.theme", "[Icon Theme]\nName=Test One Cursors\n")
    cursor_file(icons + "/TestTwo/cursors/left_ptr", (48, 64), 0xff0000ff)
    cursor_file(icons + "/TestTwo/cursors/pencil", (48,), 0xff00aa00)
    w(icons + "/TestTwo/index.theme", "[Icon Theme]\nName=Second Scheme\nInherits=TestOne\n")
    w(icons + "/IconsOnly/index.theme", "[Icon Theme]\nName=No cursors here\n")
    w(icons + "/IconsOnly/48x48/apps/x.png", "png")
    w(icons + "/Broken/cursors/default", "this is not a cursor file")
    w(icons + "/Broken/index.theme", "[Icon Theme]\nName=Broken\n")


SOUND = {"server": "PulseAudio (on Fake 1.0)", "default_sink": "out.usb", "default_source": "in.usb",
         "sinks": [{"name": "out.hdmi", "description": "Test HDMI Output", "volume": 40, "mute": False},
                   {"name": "out.usb", "description": "Test USB Speakers", "volume": 30, "mute": False}],
         "sources": [{"name": "out.hdmi.monitor", "description": "Monitor of Test HDMI Output", "volume": 100,
                      "mute": False, "monitor_of": "out.hdmi"},
                     {"name": "in.usb", "description": "Test USB Microphone", "volume": 94, "mute": False},
                     {"name": "in.line", "description": "Test Line In", "volume": 100, "mute": False}]}


def seed_sound(W, state=None):
    """Stand-in pactl / parec (tests/fakesound.py) and pavucontrol in $W/bin, the devices in $W/sound.json.
    The real sound server is never asked: sound.tool() refuses a tool outside the sandbox under the harness."""
    w(W + "/sound.json", json.dumps(state or SOUND))
    w(W + "/sound.level", "0")
    w(W + "/sound.events", "")
    for name in ("pactl", "parec"):
        w("%s/bin/%s" % (W, name), '#!/bin/bash\nexec /usr/bin/python3 "%s/fakesound.py" %s "$@"\n' % (HERE, name), 0o755)
    tool(W + "/bin", "pavucontrol")
    if not os.path.exists(W + "/bin/nfua-sound"):
        tool(W + "/bin", "nfua-sound")               # the classic Sound dialog (nfua-sound fb8f373)


DISPLAY_MODES = [[3840, 2160, 60.0], [3840, 2160, 159.98], [3840, 2160, 144.0], [3840, 2160, 120.01], [2560, 1440, 120.0],
                 [1920, 1080, 119.88], [1920, 1080, 60.0]]
DISPLAY = {"output": "HDMI-0", "name": "TEST MON", "range": [48, 160], "modes": DISPLAY_MODES, "mode": [3840, 2160, 159.98],
           "nv": {"SyncToVBlank": "1", "AllowFlipping": "1", "NvidiaDriverVersion": "595.99.02", "CurrentColorSpace": "0",
                  "ColorRange": "0", "Dithering": "2", "CurrentDitheringDepth": "0", "DisplayVRRMode": "0",
                  "DisplayVRREnabled": "0", "RefreshRate": "159.98",
                  "CurrentMetaMode": "id=50, switchable=yes, source=xconfig :: DPY-0: 3840x2160_160 @3840x2160 +0+0 "
                                     "{AllowGSYNCCompatible=Off, ViewPortIn=3840x2160, ViewPortOut=3840x2160+0+0}"},
           "xfconf": {"xfwm4 /general/use_compositing": "false", "xsettings /Gdk/WindowScalingFactor": "2"},
           "smi": "NVIDIA GeForce Test GPU, 595.99.02, 240.00 W, 285.00 W, 285.00 W", "sets": []}


def seed_display(W, state=None):
    """Stand-in xrandr / nvidia-settings / nvidia-smi / xfconf-query (tests/fakedisplay.py) in $W/bin, the screen
    in $W/display.json, a frame-cap file and an .xsessionrc in the sandbox home. `gsync` is seed()'s stand-in.
    The real display is never asked: display.tool() refuses a tool outside the sandbox under the harness."""
    w(W + "/display.json", json.dumps(state or DISPLAY))
    w(W + "/display.events", "")
    for name in ("xrandr", "nvidia-settings", "nvidia-smi", "xfconf-query"):
        w("%s/bin/%s" % (W, name), '#!/bin/bash\nexec /usr/bin/python3 "%s/fakedisplay.py" %s "$@"\n' % (HERE, name), 0o755)
    cfg = os.environ.get("XDG_CONFIG_HOME") or W + "/home/.config"
    w(cfg + "/environment.d/proton-fps-limit.conf", "# Proton frame cap\nDXVK_FRAME_RATE=156\nVKD3D_FRAME_RATE=156\n")
    w(W + "/home/.xsessionrc", "export QT_SCREEN_SCALE_FACTORS=2 QT_QPA_PLATFORMTHEME=qt6ct\n")
    for name in ("xfce4-appearance-settings", "xfce4-display-settings"):
        tool(W + "/bin", name)


CP_TOOLS = ("nfua-devmgr", "nfua-programs", "nfua-tray", "xfce4-mime-settings", "xfce4-accessibility-settings",
            "xfce4-keyboard-settings", "xfce4-power-manager-settings", "pavucontrol", "nfua-sound", "nfua-tasksched", "nfua-taskmgr",
            "nfua-startup", "nfua-msinfo", "nfua-fontmgr", "nfua-power", "nfua-services", "nfua-diskmgmt", "nfua-compmgmt",
            "nfua-regedit", "nfua-resmon", "nfua-cleanup", "nfua-restore", "nfua-bench")


def seed_control(W):
    """Stand-ins for every Control Panel target (cpitems.py): the programs in $W/bin (each logs its call),
    the Explorer's and Event Viewer's launchers (Exec = a stand-in script), Search's settings window in
    the sandbox apps folder ($HOME/apps), a fonts folder. Nothing real is started."""
    b, home = W + "/bin", W + "/home"
    for n in CP_TOOLS:
        if not os.path.exists(os.path.join(b, n)):
            tool(b, n)
    apps = home + "/.local/share/applications"
    for name in ("nfua-explorer", "nfua-eventviewer"):
        tool(b, name + "-standin")
        w("%s/%s.desktop" % (apps, name), "[Desktop Entry]\nType=Application\nName=%s\nExec=%s/%s-standin %%u\nIcon=%s\n"
          % (name, b, name, name))
    w(home + "/apps/nfua-search/settings.py", "import sys\n")
    with open(home + "/apps/nfua-explorer/run.py", "a") as f:     # the stand-in Explorer (seed_hooks) knows --options
        f.write("# stand-in: run.py --options [general|view|search] (nfua-explorer f3b599d)\n")
    os.makedirs(home + "/.local/share/fonts", exist_ok=True)
