"""Max beauty (prototype, a separate part): the setting "window_effects" and the default preset.

    window_effects  true (the defaults below) or {"move": %, "resize": %, "inactive": %, "frame": %}
                    xfwm4's own keys: transparency of moving / resized / inactive windows and of
                    the frames, and window contents while dragging and resizing (box_move /
                    box_resize off). The default (user, 2026-11-20): see-through ONLY while a
                    window is dragged (move 80 %); resized, inactive windows and frames stay solid. Takes effect now; it shows only while the compositor runs,
                    so the Max beauty preset also turns the compositor on.

Never while a game runs, nor while a Game Mode the user started (Win+G) is on: refused with a
note. A Game Mode that a preset turned on (Max FPS / Max smoothness) is ended first
(engine.gamemode_check; user's decision 2026-11-19).
Leaving it (any preset that does not set it) puts back the values Normal holds.

To drop Max beauty: delete this file; levers / store / the wheel then simply have no
"window_effects" and no fourth preset (presets saved with it lose the setting at load).
"""
from nfua_presets import xfwm

SETTING = "window_effects"
BETA1_VISIBLE = False          # Beta 1 hides Max beauty from default/visible wheel presets
TITLE = "Window effects"
PROPS = {"move": "/general/move_opacity", "resize": "/general/resize_opacity",
         "inactive": "/general/inactive_opacity", "frame": "/general/frame_opacity"}
CONTENTS = ("/general/box_move", "/general/box_resize")       # false = window contents while dragging
DEFAULT = {"move": 80, "resize": 100, "inactive": 100, "frame": 100}   # see-through only while dragged
ALL_PROPS = tuple(PROPS.values()) + CONTENTS

PRESET = {"id": "beauty", "name": "Max beauty", "colour": "#38bdf8", "icon": "presets.beauty", "restore": False,
          "settings": {"compositor": True, SETTING: True}}

REFUSED_GAMEMODE = ("Game Mode is on and was not started by a preset (Win+G or a game): Max beauty is not "
                    "used while it is on")
REFUSED_GAME = "a game is running: Max beauty is not used while it runs"


def check(v):
    """The value as stored, or raise ValueError."""
    if v is None or v is True:
        return v
    if isinstance(v, dict) and v and all(k in PROPS for k in v) and \
            all(isinstance(n, int) and not isinstance(n, bool) and 20 <= n <= 100 for n in v.values()):
        return {k: v[k] for k in PROPS if k in v}
    raise ValueError("window_effects: true, null or {move / resize / inactive / frame: 20 to 100}")


def target(value):
    """{prop: value} that VALUE means (a snapshot dict of props is taken as it is)."""
    if isinstance(value, dict) and all(k.startswith("/") for k in value):
        return dict(value)
    pct = dict(DEFAULT, **(value if isinstance(value, dict) else {}))
    out = {PROPS[k]: int(pct[k]) for k in PROPS}
    out.update({p: False for p in CONTENTS})
    return out


def describe(value):
    if isinstance(value, dict) and all(k.startswith("/") for k in value):
        return "your window settings"
    pct = dict(DEFAULT, **(value if isinstance(value, dict) else {}))
    bits = []
    if pct["move"] < 100:
        bits.append("see-through while dragging" + ("" if pct["move"] == DEFAULT["move"] else " (%d %%)" % pct["move"]))
    if pct["resize"] < 100:
        bits.append("see-through while resizing (%d %%)" % pct["resize"])
    if pct["inactive"] < 100:
        bits.append("inactive windows %d %%" % pct["inactive"])
    if pct["frame"] < 100:
        bits.append("frames %d %%" % pct["frame"])
    return " · ".join(bits + ["window contents while dragging"])


def now(ctx):
    """{prop: value or None (not set)} for every key this part writes; None when xfconf is missing."""
    if not xfwm.command(ctx):
        return None
    return {p: xfwm.get(ctx, p) for p in ALL_PROPS}


def set_(ctx, value):
    if not xfwm.command(ctx):
        return False, "xfconf-query is not installed"
    want = target(value)
    cur = now(ctx) or {}
    errors = []
    for p, v in want.items():
        if cur.get(p) == v:
            continue
        ok, detail = xfwm.reset(ctx, p) if v is None else xfwm.put(ctx, p, v)
        if not ok:
            errors.append("%s: %s" % (p.rsplit("/", 1)[-1], detail or "refused"))
    if errors:
        return False, "; ".join(errors)
    return True, describe(value)


def plan_notes(ctx):
    """(available, notes, when)"""
    if not xfwm.command(ctx):
        return False, ["xfconf-query is not installed"], []
    return True, ["shows only while the compositor runs"], ["now"]


def wants_beauty(preset):
    st = preset.get("settings") or {}
    return bool(st.get(SETTING)) or st.get("compositor") is True
