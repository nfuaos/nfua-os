"""The live desktop editor's model (stage C, "Paint for settings"): the look as values of the
preset parts, the elements the user can pick, one undo stack, and syncing to the desktop.

Nothing here draws (ui/canvas.py does) and nothing here writes except `Scene.sync()`, which goes
through `presets.apply` (the same part writers, the same automation gate): the first sync of an
editing session keeps a backup, so "Roll back" puts the desktop back as it was before editing.

    s = Scene.load()                     # values now (parts that cannot be read: their defaults)
    s.set("frames", "title_height", 72)  # one undo step (drags pass merge=True)
    s.undo(); s.redo()
    s.pending()                          # {part: {key: value}} not on the desktop yet
    s.sync()                             # write the pending values (backup on the first sync)
    s.to_preset("My look")
"""
import copy
import os
import re

from nfua_common import fonts

from . import presets


def ui_family():
    """The UI font role's family on this computer (nfua_common.fonts): the desktop's icon names take a family
    name, so the default and the suggestion are the role's family, never a fixed name (X2)."""
    try:
        return fonts.family("ui") or "Sans"
    except Exception:
        return "Sans"

COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")
STYLES = ("fill", "fit", "stretch", "center", "tile", "span")
FONT_ROLES = ("role:ui", "role:mono", "role:serif")
TOAST_CORNERS = ("auto", "bottom-right", "top-right", "bottom-left", "top-left")
# the taskbar's colour keys (colors.*: "#rrggbb" or None = the dark / light look's own colour)
BAR_COLOURS = ("background", "edge", "hover", "pressed", "running", "running_line", "active", "active_line",
               "text", "accent", "flyout")
# the looks' own colours (the taskbar's style.css / style-light.css): drawn while a key is None
BAR_LOOK = {"dark": {"background": "#101010", "edge": "#4c4e51", "hover": "#262626", "pressed": "#1c1c1c",
                     "running": "#333333", "running_line": "#5d5d5d", "active": "#245772",
                     "active_line": "#399ed3", "text": "#ffffff", "accent": "#0078d7", "flyout": "#1f1f1f"},
            "light": {"background": "#cccccc", "edge": "#9a9a9a", "hover": "#e0e0e0", "pressed": "#b2b2b2",
                      "running": "#ececec", "running_line": "#555555", "active": "#9fcdf0",
                      "active_line": "#005a9e", "text": "#000000", "accent": "#0078d7", "flyout": "#eeeeee"}}

# what every part looks like when it cannot be read (an app not installed): the apps' defaults
DEFAULTS = {
    "mode": {"apps": "dark", "shell": "dark"},
    "taskbar": {"edge": "bottom", "size": "normal", "height": "auto", "accent": False, "tasks.gap": 2,
                **{"colors." + c: None for c in BAR_COLOURS}},
    "frames": {"title_height": 60, "border": 2, "border_color": "#4c4e51", "title_active": "#000000",
               "title_inactive": "#2a2a2a", "text_active": "#ffffff", "text_inactive": "#aaaaaa",
               "close_hover": "#c42b1c", "close_pressed": "#b93427", "title_alignment": "left",
               "accent_border": False, "accent_color": "#0078d7", "button_style": "current", "corner_radius": 0,
               "title_font": "role:ui", "title_font_size": 9, "title_font_bold": True},
    "alttab": {"thumb_height": 180},
    "accent": {"accent": None},
    "notes": {"panel_width": 396, "tile_columns": 4, "tile_height": 58, "accent_tiles": True, "toast_corner": "auto"},
    "startmenu": {"left_theme": "follow", "width": 407, "right_width": 151, "height": 443, "row_height": 30,
                  "icon_size": 24, "font_px": 13, "font_role": "ui"},
    "wallpaper": {"image": "", "style": "fill", "color": "#000000", "mode": "color"},
    "desktop": {"icon_size": 48, "label.font": ui_family(), "label.shadow": True, "label.lines": 2},
}

# element -> [(part, key, kind, label, extra)]; kind: colour, colour_opt (a colour or None = the look's
# own; extra = the BAR_LOOK name), int (lo, hi), choice (values), bool, font, file
ELEMENTS = {
    "wallpaper": ("Desktop background", [
        ("wallpaper", "mode", "choice", "Background", ("picture", "color", "slideshow")),
        ("wallpaper", "color", "colour", "Colour", None),
        ("wallpaper", "style", "choice", "Picture fit", STYLES),
        ("wallpaper", "image", "file", "Picture", None)]),
    "taskbar": ("Taskbar", [
        ("taskbar", "edge", "choice", "Edge of the screen", ("bottom", "top", "left", "right")),
        ("taskbar", "size", "choice", "Size", ("small", "normal", "large")),
        ("taskbar", "height", "int", "Height (px; drag the inner edge)", (24, 200)),
        ("taskbar", "tasks.gap", "int", "Space between buttons (drag the marker)", (0, 100)),
        ("taskbar", "accent", "bool", "Bar in the accent colour (dark mode)", None),
        ("taskbar", "colors.background", "colour_opt", "Bar colour", "background"),
        ("taskbar", "colors.edge", "colour_opt", "Edge line", "edge"),
        ("taskbar", "colors.text", "colour_opt", "Text (clock, labels, pop-ups)", "text"),
        ("taskbar", "colors.accent", "colour_opt", "Accent (Start open, selections)", "accent"),
        ("taskbar", "colors.flyout", "colour_opt", "Flyouts and menus of the bar", "flyout")]),
    "taskbuttons": ("Taskbar buttons", [
        ("taskbar", "colors.active", "colour_opt", "Active app", "active"),
        ("taskbar", "colors.active_line", "colour_opt", "Line under the active app", "active_line"),
        ("taskbar", "colors.running", "colour_opt", "Running app", "running"),
        ("taskbar", "colors.running_line", "colour_opt", "Line under a running app", "running_line"),
        ("taskbar", "colors.hover", "colour_opt", "Under the pointer", "hover"),
        ("taskbar", "colors.pressed", "colour_opt", "Pressed", "pressed"),
        ("taskbar", "tasks.gap", "int", "Space between buttons (drag the marker)", (0, 100))]),
    "title": ("Title bar", [
        ("frames", "title_active", "colour", "Active window", None),
        ("frames", "title_inactive", "colour", "Inactive window", None),
        ("frames", "title_height", "int", "Height (device px at 200 %; drag its lower edge)", (40, 120)),
        ("frames", "title_alignment", "choice", "Title text", ("left", "center", "right")),
        ("frames", "corner_radius", "int", "Rounded top corners (px; drag the corner marker)", (0, 12))]),
    "titletext": ("Title text", [
        ("frames", "text_active", "colour", "Active window", None),
        ("frames", "text_inactive", "colour", "Inactive window", None),
        ("frames", "title_font", "font", "Font (a role, or an installed family)", FONT_ROLES),
        ("frames", "title_font_size", "int", "Size (points)", (6, 24)),
        ("frames", "title_font_bold", "bool", "Bold", None)]),
    "border": ("Window border", [
        ("frames", "border_color", "colour", "Colour", None),
        ("frames", "border", "int", "Width (device px at 200 %)", (1, 8)),
        ("frames", "accent_border", "bool", "Active window border in the accent colour", None),
        ("frames", "accent_color", "colour", "Accent colour (border, flat button glyph)", None)]),
    "close": ("Title bar buttons", [
        ("frames", "button_style", "choice", "Style", ("current", "flat", "outline")),
        ("frames", "close_hover", "colour", "Close under the mouse", None),
        ("frames", "close_pressed", "colour", "Close pressed", None)]),
    "startmenu": ("Start menu", [
        ("startmenu", "left_theme", "choice", "Left column", ("follow", "light", "dark", "black")),
        ("startmenu", "width", "int", "Width (px; drag its side edge)", (360, 1000)),
        ("startmenu", "height", "int", "Height (px; drag its far edge)", (380, 1400)),
        ("startmenu", "right_width", "int", "Right column width (px)", (120, 320)),
        ("startmenu", "row_height", "int", "Program row height (px)", (20, 64)),
        ("startmenu", "icon_size", "int", "Program icon size (px; at most the row height - 2)", (16, 48)),
        ("startmenu", "font_px", "int", "Text size (px)", (9, 24)),
        ("startmenu", "font_role", "choice", "Font", ("ui", "mono", "serif", "symbol"))]),
    "desktopicons": ("Desktop icons", [
        ("desktop", "icon_size", "int", "Icon size (px; 32 small, 48 medium, 96 large)", (16, 256)),
        ("desktop", "label.font", "font", "Name font (an installed family)", (ui_family(),)),
        ("desktop", "label.shadow", "bool", "Shadow under the names", None),
        ("desktop", "label.lines", "int", "Lines of a long name", (1, 5))]),
    "notes": ("Notification Center", [
        ("notes", "panel_width", "int", "Panel width (px; drag its inner edge)", (320, 640)),
        ("notes", "tile_columns", "int", "Quick actions per row", (3, 5)),
        ("notes", "tile_height", "int", "Quick action height (px)", (44, 84)),
        ("notes", "accent_tiles", "bool", "Lit quick actions in the accent colour", None),
        ("notes", "toast_corner", "choice", "Where notifications pop up (auto = next to the clock)", TOAST_CORNERS),
        ("mode", "apps", "choice", "Apps", ("dark", "light")),
        ("mode", "shell", "choice", "Taskbar, Start, notifications", ("dark", "light")),
        ("accent", "accent", "colour_opt", "Accent colour (Start, selections, ticks)", "accent")]),
    "alttab": ("Task switcher", [
        ("alttab", "thumb_height", "int", "Picture height (drag its lower edge)", (48, 400))]),
    "mode": ("Dark and light mode", [
        ("mode", "apps", "choice", "Apps", ("dark", "light")),
        ("mode", "shell", "choice", "Taskbar, Start, notifications", ("dark", "light")),
        ("accent", "accent", "colour_opt", "Accent colour (Start, selections, ticks)", "accent")]),
}
DEFAULT_ACCENT = "#0078d7"
# why a part that is missing cannot be edited (default: "not installed")
NEEDS = {"accent": "needs the library's accent colour (nfua_common 0.2.5)",
         "fonts": "needs the library's font-role setter (nfua_common 0.2.5)"}
ORDER = ("wallpaper", "desktopicons", "taskbar", "taskbuttons", "title", "titletext", "border", "close", "startmenu", "notes", "alttab", "mode")


def prop(element, key):
    for p in ELEMENTS[element][1]:
        if p[1] == key:
            return p
    raise KeyError(key)


def pair_problem(values, part, key, value):
    """A rule between two values of one part (None = fine): the Start menu's icon must fit its row."""
    if part == "startmenu" and key in ("icon_size", "row_height"):
        icon = value if key == "icon_size" else values["startmenu"]["icon_size"]
        row = value if key == "row_height" else values["startmenu"]["row_height"]
        if isinstance(icon, int) and isinstance(row, int) and icon > row - 2:
            return "the icon size can be at most the row height - 2 (%d)" % (row - 2)
    return None


def valid(kind, extra, value):
    """The value in its kind, or raises ValueError (plain words)."""
    if kind == "colour":
        if not isinstance(value, str) or not COLOUR.match(value):
            raise ValueError("needs a colour like #1a2b3c")
        return value.lower()
    if kind == "colour_opt":
        return None if value is None else valid("colour", None, value)
    if kind == "int":
        if value == "auto":
            return value
        try:
            v = int(value)
        except (TypeError, ValueError):
            raise ValueError("needs a whole number") from None
        lo, hi = extra
        if not lo <= v <= hi:
            raise ValueError("needs %d to %d" % (lo, hi))
        return v
    if kind == "choice":
        if value not in extra:
            raise ValueError("needs one of %s" % ", ".join(extra))
        return value
    if kind == "bool":
        return bool(value)
    if kind == "font":
        v = str(value or "").strip()
        if not v or len(v) > 100 or any(ord(c) < 32 for c in v):
            raise ValueError("needs a font role (role:ui ...) or a family name")
        return v
    return value


class Scene:
    def __init__(self, values, readable, env=None):
        self.values = values                    # {part: {key: value}} as edited
        self.applied = copy.deepcopy(values)    # what the desktop has (as far as we know)
        self.readable = readable                # {part: True / reason it cannot be changed}
        self.env = env
        self.undo_stack, self.redo_stack = [], []
        self.synced_once = False
        self.backup = None
        self.listeners = []

    @classmethod
    def load(cls, env=None):
        ids = set(DEFAULTS)
        snap = presets.snapshot(ids=ids, env=env)
        have = {p.id for p in presets.parts(env)}
        values, readable = {}, {}
        for pid, d in DEFAULTS.items():
            got = snap["parts"].get(pid) or {}
            values[pid] = {k: got.get(k, v) for k, v in d.items()}
            if pid not in have:
                readable[pid] = NEEDS.get(pid, "not installed")
            elif pid in snap.get("unreadable", {}):
                readable[pid] = snap["unreadable"][pid]
            else:
                readable[pid] = True
        return cls(values, readable, env)

    def get(self, part, key):
        return self.values[part][key]

    def editable(self, part):
        return self.readable.get(part) is True

    def set(self, part, key, value, merge=False):
        """Change one value (one undo step; merge=True folds it into the last step when that
        changed the same key: a drag is one step). Returns True when something changed."""
        old = self.values[part][key]
        if old == value:
            return False
        last = self.undo_stack[-1] if self.undo_stack else None
        if merge and last and last[0] == part and last[1] == key:
            self.undo_stack[-1] = (part, key, last[2], value)
        else:
            self.undo_stack.append((part, key, old, value))
        self.redo_stack.clear()
        self.values[part][key] = value
        self._tell(part, key)
        return True

    def undo(self):
        if not self.undo_stack:
            return None
        part, key, old, new = self.undo_stack.pop()
        self.redo_stack.append((part, key, old, new))
        self.values[part][key] = old
        self._tell(part, key)
        return (part, key)

    def redo(self):
        if not self.redo_stack:
            return None
        part, key, old, new = self.redo_stack.pop()
        self.undo_stack.append((part, key, old, new))
        self.values[part][key] = new
        self._tell(part, key)
        return (part, key)

    def _tell(self, part, key):
        for cb in list(self.listeners):
            cb(part, key)

    def pending(self):
        out = {}
        for pid, vals in self.values.items():
            if not self.editable(pid):
                continue
            diff = {k: v for k, v in vals.items() if self.applied[pid].get(k) != v}
            if diff:
                out[pid] = diff
        return out

    def sync(self, environ=None):
        """Write what is pending (the automation gate applies). Returns the presets Result or None."""
        pend = self.pending()
        if not pend:
            return None
        # one backup per editing session; a new one when it was used up by a roll back
        need = not self.synced_once or not (self.backup and os.path.exists(self.backup))
        res = presets.apply({"format": presets.FORMAT, "kind": presets.KIND, "name": "Live editor",
                             "parts": pend}, env=self.env, environ=environ, backup=need,
                            backup_ids=[p for p in self.values if self.editable(p)])
        if need:
            self.backup = res.backup
        self.synced_once = True
        for pid, r in res.parts.items():
            for k in r.get("done", []):
                if k in pend.get(pid, {}):
                    self.applied[pid][k] = pend[pid][k]
        return res

    def to_preset(self, name):
        parts = {pid: dict(v) for pid, v in self.values.items() if self.editable(pid)}
        return {"format": presets.FORMAT, "kind": presets.KIND, "name": name, "author": "", "parts": parts}

    def taskbar_thickness(self):
        """The bar's thickness in logical px (height when set, else by size)."""
        h = self.values["taskbar"].get("height")
        if isinstance(h, int):
            return h
        return {"small": 30, "normal": 40, "large": 48}.get(self.values["taskbar"].get("size"), 40)

    def toast_corner(self):
        """The corner a notification pops up in: the setting, or for auto the corner nearest the
        clock (bottom or right bar: bottom right, top bar: top right, left bar: bottom left)."""
        c = self.values["notes"].get("toast_corner")
        if c in TOAST_CORNERS[1:]:
            return c
        return {"top": "top-right", "left": "bottom-left"}.get(self.values["taskbar"].get("edge"), "bottom-right")

    def accent(self):
        """The shell-wide accent as drawn (the library's setting, else the default)."""
        v = self.values.get("accent", {}).get("accent")
        return v if isinstance(v, str) and COLOUR.match(v) else DEFAULT_ACCENT

    def shown_colour(self, part, extra):
        """The colour an "own colour" box shows while it is ticked (None stored)."""
        return self.accent() if part == "accent" else self.bar_colour(extra)

    def bar_colour(self, name):
        """The taskbar colour NAME as drawn: the user's colors.NAME, else the shell look's own (its
        accent: the shell-wide accent)."""
        v = self.values["taskbar"].get("colors." + name)
        if isinstance(v, str) and COLOUR.match(v):
            return v
        if name == "accent":
            return self.accent()
        return BAR_LOOK["light" if self.values["mode"].get("shell") == "light" else "dark"][name]
