"""What the Taskbar page shows, key by key, in the shape of `nfua-taskbar --keys --json` (the contract in
notes/briefs/taskbar-settings-page-rework.md):

    {"key", "type": choice | toggle | number | float | text | colour | json, "values", "labels", "min", "max",
     "unit", "auto", "default", "label", "help", "group", "advanced", "depends": {"key", "is": [...]}, "hidden"}

load() asks the taskbar for that JSON first. Until the taskbar prints it (or with an older taskbar), the old
Markdown table (`--keys`, taskbarkeys.py) is turned into the same shape here, with Settings' own short labels,
sections and conditions (OVERLAY). Nothing here writes.

VALUE_ALIASES: the taskbar may rename a few values; legacy ones are
still read, so a condition or a dropdown compares through these.
"""
import json
import os
import re

import store
import taskbarkeys

GROUPS = (                      # (group, section title) in page order; the Advanced part follows the same order
    ("taskbar", "Taskbar"), ("layout", "Taskbar"), ("items", "Taskbar items"), ("tray", "Notification area"),
    ("start", "Start button"), ("apps", "App buttons"), ("clock", "Clock and calendar"), ("volume", "Volume"),
    ("input", "Input indicator"), ("drives", "AutoPlay and drives"), ("colours", "Colours"))

VALUE_ALIASES = {
    "tasks.running_style": {"classic": "button"},
}

_brand_rules = None


def _has_banned(text):
    global _brand_rules
    from nfua_common import brand
    if _brand_rules is None:
        _brand_rules = brand.load(machine=False)
    return bool(brand.terms_in(text, _brand_rules))

_cache = {}

O = {}            # key -> overlay (the fallback's words); filled below


def _o(key, label, group, advanced=False, help="", labels=None, unit="", depends=None, hidden=False, type=None,
       order=None):
    O[key] = {"label": label, "group": group, "advanced": advanced, "help": help, "labels": labels or {},
              "unit": unit, "depends": depends, "hidden": hidden, "type": type, "order": order}


DAYS = {"0": "Monday", "1": "Tuesday", "2": "Wednesday", "3": "Thursday", "4": "Friday", "5": "Saturday", "6": "Sunday"}

# ---- Taskbar
_o("style", "Taskbar style", "taskbar", labels={"classic": "Classic", "modern": "Modern"},
   help="Modern centres the apps and uses rounded tiles.")
_o("alignment", "Taskbar alignment", "taskbar", labels={"left": "Left", "center": "Centered"}, order=["left", "center"],
   depends={"key": "style", "is": ["modern"]})
_o("size", "Button size", "taskbar", labels={"small": "Small", "normal": "Normal", "large": "Large"})
_o("locked", "Lock the taskbar", "taskbar")
_o("autohide", "Automatically hide the taskbar", "taskbar")
_o("accent", "Show accent colour on the taskbar", "taskbar",
   help="Also on Start and the Notification Center; in dark mode only.")
_o("tasks.combine", "Combine taskbar buttons", "taskbar",
   labels={"always": "Always, hide labels", "when_full": "When the taskbar is full", "never": "Never"})
_o("tasks.badges", "Show badges on taskbar buttons", "taskbar")
_o("peek.use_peek", "Peek at the desktop", "taskbar",
   help="Rest the pointer on the Show desktop strip at the end of the taskbar to see the desktop.")
_o("edge", "Taskbar location on screen", "taskbar", labels={"bottom": "Bottom", "top": "Top", "left": "Left",
                                                            "right": "Right"})
_o("small_buttons", "Small buttons", "taskbar", hidden=True)
_o("vertical_width", "Width on the left or right edge", "layout", True, unit="px",
   depends={"key": "edge", "is": ["left", "right"]})
_o("rows", "Rows of buttons", "layout", True, help="On the bottom or top edge; also by dragging the inner edge "
                                                     "while the taskbar is unlocked.")
_o("height", "Bar height", "layout", True, unit="px")
_o("items", "Parts on the taskbar, left to right", "layout", True, type="json")
_o("hard_edge", "Keep app windows off the taskbar", "layout", True,
   help="App windows cannot be moved or resized behind the bar.")
_o("xfce_panel_compat", "Stand in for the Xfce panel", "layout", True,
   help="For programs that look for the Xfce panel.")
_o("power.box_layout", "Shut down box", "layout", True, labels={"grid": "Big icons", "list": "List"})

# ---- Taskbar items
_o("search.mode", "Search", "items", labels={"hidden": "Hidden", "icon": "Search icon", "box": "Search box"})
_o("taskview.shown", "Show the Task View button", "items")
for _k, _w in (("clock", "Clock"), ("volume", "Volume"), ("network", "Network"), ("power", "Power"),
               ("layout", "Input indicator"), ("location", "Location"), ("actioncenter", "Notification Center"),
               ("microphone", "Microphone")):
    _o("system_icons." + _k, _w, "items")
_o("search.tooltip", "Search button tooltip", "items", True)
_o("search.icon_size", "Search icon size", "items", True, unit="px")
_o("search.padding", "Space beside the search icon", "items", True, unit="px")
_o("search.box_width", "Search box width", "items", True, unit="px", depends={"key": "search.mode", "is": ["box"]})
_o("search.box_text", "Text in the empty search box", "items", True, depends={"key": "search.mode", "is": ["box"]})
_o("taskview.tooltip", "Task View tooltip", "items", True)
_o("taskview.icon_size", "Task View icon size", "items", True, unit="px")
_o("taskview.padding", "Space beside the Task View icon", "items", True, unit="px")
_o("network.icon_size", "Network icon size", "items", True, unit="px")
_o("network.padding", "Space beside the network icon", "items", True, unit="px")
_o("actioncenter.icon_size", "Notification Center icon size", "items", True, unit="px")
_o("actioncenter.padding_left", "Space left of the Notification Center icon", "items", True, unit="px")
_o("actioncenter.padding_right", "Space right of the Notification Center icon", "items", True, unit="px")
_o("peek.width", "Show desktop strip width", "items", True, unit="px")
_o("peek.hover_ms", "Wait before peeking", "items", True, unit="ms", depends={"key": "peek.use_peek", "is": [True]})

# ---- Notification area
_o("tray.show_all", "Always show all icons in the notification area", "tray")
_o("tray.new_icons", "Where new icons go", "tray", labels={"overflow": "Hidden icons", "bar": "Taskbar"})
_o("tray.xembed", "Show old-style tray icons", "tray")
_o("tray.hide_passive", "Hide icons that say they are idle", "tray")
_o("tray.shown", "Icons kept on the taskbar", "tray", hidden=True)
_o("tray.order", "Icon order", "tray", hidden=True)
_o("tray.icon_size", "Icon size", "tray", True, unit="px")
_o("tray.icon_content", "Visible artwork size", "tray", True, unit="px",
   help="Of the 32 px slot, margins cut away; 32 fills it.")
_o("tray.padding", "Space beside each icon", "tray", True, unit="px")
_o("tray.flyout_columns", "Columns of the hidden icons", "tray", True)

# ---- Start button
LOGO_PRESETS = {"mono": "Single colour", "esports": "Esports", "ua-dual": "Blue and yellow", "ua-left-flag": "Flag"}
# the presets' squares (nfua-taskbar startlogo.PRESETS / COLOURS, 2026-11-20), used when that file cannot be read;
# None = the bar's ink (white on the dark bar)
_B, _S, _UB, _UY = "#0078d7", "#38bdf8", "#0078ff", "#ffd500"
LOGO_SWATCHES = {"mono": [None] * 9, "esports": [_B] * 4 + [_S] + [_B] * 4, "ua-dual": [_UB] * 6 + [_UY] * 3,
                 "ua-left-flag": [None] * 3 + [_UB, None, None, _UY, None, None]}
_o("start.logo_effects", "Start button effects", "start",
   help="Patterns for programs, timers, Game Mode and glows. Off keeps the plain logo.")
_o("start.logo_privacy", "Still show microphone and camera use", "start",
   help="With the effects off, the logo still shows when a microphone or camera is in use.",
   depends={"key": "start.logo_effects", "is": [False]})
_o("start.logo_colours", "Logo colours", "start", labels=LOGO_PRESETS)
_o("start.logo_pattern", "Logo pattern", "start",
   labels={"all": "All squares", "plus": "Plus", "crosshair": "Crosshair", "x": "X", "corners": "Corners",
           "ring": "Ring", "centre": "Centre"})
_o("start.hover_effect", "Pointer over Start", "start", labels={"none": "No effect", "glow": "Glow"})
_o("start.glow_colour", "Glow colour", "start", type="colour", depends={"key": "start.hover_effect", "is": ["glow"]},
   help="accent, or a colour as #rrggbb.")
_o("start.glow_strength", "Glow strength", "start", unit="%", depends={"key": "start.hover_effect", "is": ["glow"]})
_o("start.glow_pulse", "Glow breathes slowly", "start", depends={"key": "start.hover_effect", "is": ["glow"]})
_o("start.logo_clock", "Show a running Clock timer on the logo", "start",
   help="A ring that empties; all squares light up when the time is up.")
_o("start.logo_camera", "Show when a camera is in use", "start")
_o("start.logo_camera_colour", "Camera sign colour", "start", type="colour",
   depends={"key": "start.logo_camera", "is": [True]})
_o("start.width", "Start button width", "start", True, unit="px")
_o("start.tooltip", "Start button tooltip", "start", True)
_o("start.logo", "Logo size", "start", True, unit="px")
_o("start.logo_off", "Squares that are off", "start", True, labels={"hidden": "Hidden", "dark": "Drawn dark"})
_o("start.logo_gap", "Gaps between the squares", "start", True, labels={"narrow": "Narrow", "wide": "Wide"},
   help="At a logo size between two crisp grids.")
_o("start.logo_low_contrast", "Colours that hardly show on the bar", "start", True,
   labels={"outline": "Thin outline", "shade": "Shaded", "as-is": "As they are"})
_o("start.logo_hover", "Logo under the pointer", "start", True, labels={"same": "Unchanged", "lit": "Lit"})
_o("start.logo_open", "Logo while Start is open", "start", True, labels={"same": "Unchanged", "all": "All squares on"})
_o("start.logo_states", "Logo states", "start", True, type="json")
_o("start.logo_clock_tick", "Logo centre while a timer runs", "start", True,
   labels={"steady": "Steady", "blink": "Blinks once a second"}, depends={"key": "start.logo_clock", "is": [True]})
_o("start.logo_clock_done", "Time is up: the two sweep colours", "start", True, type="json",
   depends={"key": "start.logo_clock", "is": [True]})
_o("start.logo_clock_step", "Time is up: sweep speed per square", "start", True, unit="ms",
   depends={"key": "start.logo_clock", "is": [True]})

# ---- App buttons
_o("tasks.group_click", "Click on an app with several windows", "apps",
   labels={"list": "Show the window list", "last": "Open the last window", "cycle": "Cycle through them"})
_o("tasks.hover_list", "Show the window list when the pointer rests on an app", "apps")
_o("tasks.previews", "Show window previews in the list", "apps", depends={"key": "tasks.hover_list", "is": [True]})
_o("tasks.middle_click", "Middle click on an app", "apps",
   labels={"new": "Open a new window", "close": "Close it", "none": "Do nothing"})
_o("tasks.super_number_keys", "Open or switch to apps with Win+1 to Win+9", "apps")
_o("tasks.running_style", "Running apps", "apps",
   labels={"windows": "Line", "classic": "Button", "line": "Line", "button": "Button"},
   help="Line: a short line on the screen side. Button: a grey button with the line inside.")
_o("tasks.progress", "Show progress on taskbar buttons", "apps")
_o("tasks.progress_look", "Progress look", "apps",
   labels={"plain": "Plain", "dim": "Dim", "windows": "Standard colours", "bright": "Bright", "edge": "Edge line",
           "ink": "Ink"}, depends={"key": "tasks.progress", "is": [True]})
_o("tasks.drop_files", "Dropping a file on an app", "apps", labels={"open": "Opens it with the app",
                                                                    "none": "Does nothing"})
_o("tasks.this_workspace_only", "Show only the windows of the current desktop", "apps")
_o("tasks.pinned", "Pinned apps", "apps", hidden=True)
_o("tasks.button_width", "App button width", "apps", True, unit="px")
_o("tasks.gap", "Space between app buttons", "apps", True, unit="px")
_o("tasks.icon_size", "App icon size", "apps", True, unit="px")
_o("tasks.label_width", "Width of a button with its label", "apps", True, unit="px",
   depends={"key": "tasks.combine", "is": ["when_full", "never"]})
_o("tasks.optical_size", "Even out icons drawn edge to edge", "apps", True,
   help="Such an icon is shown one step smaller, to read as big as the others.")
_o("tasks.running_line_px", "Running app line thickness", "apps", True, unit="screen px")
_o("tasks.hover_delay_ms", "Wait before the window list shows", "apps", True, unit="ms",
   depends={"key": "tasks.hover_list", "is": [True]})
_o("tasks.hover_hide_ms", "Wait before the window list hides", "apps", True, unit="ms",
   depends={"key": "tasks.hover_list", "is": [True]})
_o("tasks.list_width", "Window list width", "apps", True, unit="px", depends={"key": "tasks.hover_list", "is": [True]})
_o("tasks.preview_width", "Preview width", "apps", True, unit="px", depends={"key": "tasks.previews", "is": [True]})
_o("tasks.preview_height", "Preview height", "apps", True, unit="px", depends={"key": "tasks.previews", "is": [True]})
_o("tasks.preview_refresh_ms", "Previews renewed every", "apps", True, unit="ms",
   depends={"key": "tasks.previews", "is": [True]})
_o("tasks.drag_threshold", "Drag distance before a button moves", "apps", True, unit="px")
_o("tasks.spring_ms", "Hold a dragged file over an app this long to bring it up", "apps", True, unit="ms")
_o("tasks.attention_flashes", "Flashes of an app asking for attention", "apps", True)
_o("tasks.launch_feedback_ms", "A starting app shows as starting for", "apps", True, unit="ms")
_o("tasks.icon_scale", "Icon size per app", "apps", True, type="json", help='For example {"google-chrome": 0.875}.')
_o("tasks.icon_fill", "Apps whose icon fills its slot", "apps", True, type="json")

# ---- Clock and calendar
_o("clock.seconds", "Show seconds", "clock")
_o("clock.time", "Time format", "clock", help="strftime codes, e.g. %H:%M.")
_o("clock.date", "Date format", "clock", help="strftime codes, e.g. %d.%m.%Y; empty shows the time only.")
_o("clock.week_start", "First day of the week", "clock", labels=DAYS, type="choice")
_o("clock.padding", "Space beside the clock", "clock", True, unit="px")
_o("clock.refresh_minutes", "Calendar events fetched every", "clock", True, unit="min")
_o("solarclock.lat", "Solar clock latitude", "clock", True, help="Empty: from the time zone.")
_o("solarclock.lon", "Solar clock longitude", "clock", True, help="Empty: from the time zone.")
_o("solarclock.refresh", "Solar clock redrawn every", "clock", True, unit="s")
_o("solarclock.sky_width", "Solar clock sky width", "clock", True, unit="px")
_o("solarclock.sky_height", "Solar clock sky height", "clock", True, unit="px")
_o("solarclock.pad_left", "Space left of the solar clock", "clock", True, unit="px")
_o("solarclock.gap", "Space between the sky and the text", "clock", True, unit="px")
_o("solarclock.pad_right", "Space right of the solar clock", "clock", True, unit="px")

# ---- Volume
_o("volume.media_keys", "Volume keys change the volume", "volume")
_o("volume.osd", "Show the volume pop-up on changes", "volume")
_o("volume.step", "Volume step", "volume", unit="%", help="Per wheel notch or key press.")
_o("volume.max", "Highest volume", "volume", unit="%")
_o("volume.device_entries", "List playback and recording devices in the speaker menu", "volume")
_o("volume.osd_ms", "Volume pop-up stays for", "volume", True, unit="ms", depends={"key": "volume.osd", "is": [True]})
_o("volume.icon_size", "Speaker icon size", "volume", True, unit="px")
_o("volume.padding", "Space beside the speaker icon", "volume", True, unit="px")

# ---- Input indicator
_o("layout.click", "Click on the input indicator", "input",
   labels={"list": "Show the layout list", "next": "Switch to the next layout"})
_o("layout.labels", "Names of the keyboard layouts", "input", True, type="json", help='For example {"us": "EN"}.')
_o("layout.padding_left", "Space left of the input indicator", "input", True, unit="px")
_o("layout.padding_right", "Space right of the input indicator", "input", True, unit="px")

# ---- AutoPlay and drives
_o("drives.enabled", "Safely Remove Hardware icon and AutoPlay", "drives",
   help="For removable drives.")
_o("drives.autoplay", "When a removable drive is plugged in", "drives",
   labels={"ask": "Ask me", "open": "Open its folder", "nothing": "Do nothing"},
   depends={"key": "drives.enabled", "is": [True]})

# ---- Colours (advanced)
for _k, _w in (("background", "Bar background"), ("edge", "Edge line of the bar"), ("hover", "Button under the pointer"),
               ("pressed", "Button pressed"), ("running", "Button of a running app"),
               ("running_line", "Line under a running app"), ("active", "Button of the active app"),
               ("active_line", "Line under the active app"), ("text", "Text on the bar and in its pop-ups"),
               ("accent", "Accent colour of the bar"), ("flyout", "Background of flyouts and menus")):
    _o("colors." + _k, _w, "colours", True, type="colour")


# ------------------------------------------------------------------ the old table -> the JSON shape

def _clean(text):
    """A short label from the table's sentence: no parentheses, no ": a / b" value list."""
    t = re.sub(r"\s*\([^)]*\)", "", text).strip()
    if ": " in t and "/" in t.split(": ", 1)[1]:
        t = t.split(": ", 1)[0]
    return t[:1].upper() + t[1:]


def _guess_group(key):
    p = key.split(".", 1)[0] if "." in key else ""
    return {"tasks": "apps", "search": "items", "taskview": "items", "network": "items", "actioncenter": "items",
            "peek": "items", "system_icons": "items", "tray": "tray", "start": "start", "clock": "clock",
            "solarclock": "clock", "volume": "volume", "layout": "input", "drives": "drives",
            "colors": "colours"}.get(p, "layout")


def from_table(rows):
    out = []
    for r in rows:
        k = taskbarkeys.kind(r)
        if k[0] == "text" and re.match(r"^[\w-]+( / [\w-]+)+$", r["values"]):   # fixed slash-separated choices
            k = ("choice", [x.strip() for x in r["values"].split("/")])
        o = O.get(r["key"], {})
        e = {"key": r["key"], "default": _default(r["default"]), "help": o.get("help", ""), "unit": o.get("unit", ""),
             "group": o.get("group") or _guess_group(r["key"]),
             "advanced": o.get("advanced", r["key"] not in O), "hidden": o.get("hidden", False)}
        e["label"] = o.get("label") or _clean(r["what"])
        if _has_banned(e["label"]):
            e["label"] = r["key"].split(".")[-1].replace("_", " ").capitalize()
        auto = r["values"].startswith("auto")
        if auto:
            m = re.search(r"whole number (-?\d+) to (-?\d+)", r["values"])
            e.update(type="number", auto="auto", min=int(m.group(1)) if m else 0, max=int(m.group(2)) if m else 9999)
        elif k[0] == "choice":
            vals = list(k[1])
            if o.get("order"):
                vals = [v for v in o["order"] if v in vals] + [v for v in vals if v not in o["order"]]
            names = r["what"].split(": ", 1)[1].split(" / ") if ": " in r["what"] else []
            labs = []
            for i, v in enumerate(vals):
                if v in o.get("labels", {}):
                    labs.append(o["labels"][v])
                elif len(names) == len(k[1]):
                    labs.append(_clean(names[list(k[1]).index(v)]))
                else:
                    labs.append(v.replace("_", " ").capitalize())
            e.update(type="choice", values=vals, labels=labs)
        elif k[0] in ("number", "float"):
            e.update(type=k[0], min=k[1], max=k[2])
        else:
            e["type"] = k[0]
        if o.get("labels") and e["type"] != "choice":                 # a fixed list the table words as text
            vals = [v for v in o["labels"] if v not in VALUE_ALIASES.get(r["key"], {}).values()] or list(o["labels"])
            e.update(type="choice", values=vals, labels=[o["labels"][v] for v in vals])
        if r["key"] == "clock.week_start":
            e.update(type="choice", values=list(range(7)), labels=[DAYS[str(i)] for i in range(7)])
        if o.get("type") in ("colour", "json"):
            e["type"] = o["type"]
        if r["values"].startswith("#rrggbb"):
            e["type"] = "colour"
        if "null" in r["values"] and e["type"] in ("text", "colour", "float"):
            e["nullable"] = True                                       # empty box = null (the taskbar's own choice)
        if o.get("depends"):
            e["depends"] = o["depends"]
        out.append(e)
    return out


def _default(text):
    try:
        return json.loads(text)
    except ValueError:
        return text


# ------------------------------------------------------------------ load

def _json_commands():
    exe = store.tool("nfua-taskbar")
    if exe:
        yield [exe, "--keys", "--json"]
    path = store.project("nfua-taskbar", "taskbar.py")
    if os.path.isfile(path):
        yield ["/usr/bin/python3", path, "--keys", "--json"]


def _from_json(text):
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if isinstance(data, dict):
        data = data.get("keys")
    if not isinstance(data, list) or not data or not all(isinstance(e, dict) and "key" in e and "type" in e
                                                          for e in data):
        return None
    out = []
    for e in data:
        e = dict(e)
        e.setdefault("label", e["key"])
        e.setdefault("help", "")
        e.setdefault("group", _guess_group(e["key"]))
        e.setdefault("advanced", False)
        if e["type"] == "choice":
            e.setdefault("labels", [str(v) for v in e.get("values", [])])
            if len(e["labels"]) != len(e.get("values", [])):
                e["labels"] = [str(v) for v in e.get("values", [])]
        if e.get("auto") is True:
            e["auto"] = "auto"
        if e["key"] in ("tray.shown", "tray.order", "tasks.pinned", "small_buttons"):
            e["hidden"] = True
        out.append(e)
    return out


def load(fresh=False):
    """(entries, source): source "json" (the taskbar's --keys --json) or "table" (the old --keys table).
    Raises store.Missing when the taskbar gives neither."""
    if "spec" in _cache and not fresh:
        return _cache["spec"]
    for cmd in _json_commands():
        rc, out = store.run(cmd, timeout=10)
        spec = _from_json(out) if rc == 0 else None
        if spec:
            _cache["spec"] = (spec, "json")
            return _cache["spec"]
    spec = (from_table(taskbarkeys.keys(fresh)), "table")
    _cache["spec"] = spec
    return spec


def canon(key, value):
    """A value as the newest taskbar names it (old names read through VALUE_ALIASES)."""
    return VALUE_ALIASES.get(key, {}).get(value, value) if isinstance(value, str) else value


def matches(entry_is, key, value):
    """Does `value` of `key` meet a depends' "is" list (compared under both old and new names)?"""
    want = {canon(key, v) if isinstance(v, str) else v for v in entry_is}
    return canon(key, value) in want
