#!/usr/bin/env python3
"""The Start logo: drawn square by square (startlogo.py), byte for byte the user's own renders
(icons/start-logo/<px>.png) where those are crisp; every pixel fully on or off at every size; logo states
(logostate.py): layering, priority, holders. No display needed.   python3 tests/test_logo.py"""
import os
import sys
import time

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
sys.path.insert(0, ROOT)
os.environ.pop("DISPLAY", None)
import gi  # noqa: E402
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf  # noqa: E402
import json  # noqa: E402

fails = 0
count = 0


def check(name, ok, detail=""):
    global fails, count
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)))


class S:                                   # the two reference paths items.Start names (no GTK here)
    LOGO = os.path.join(ROOT, "icons", "start-logo", "start-logo.svg")
folder = os.path.join(ROOT, "icons", "start-logo")
sizes = sorted(int(f[:-4]) for f in os.listdir(folder) if f.endswith(".png"))
check("logo renders for every size the user made", sizes == [16, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256], sizes)
for px in sizes:
    path = os.path.join(folder, "%d.png" % px)
    pb = GdkPixbuf.Pixbuf.new_from_file(path)
    check("%d px: file is exactly %d x %d" % (px, px, px), (pb.get_width(), pb.get_height()) == (px, px),
          (pb.get_width(), pb.get_height()))
    pix, n, stride = pb.get_pixels(), pb.get_n_channels(), pb.get_rowstride()
    light = all(pix[y * stride + x * n + c] >= 240 for y in range(px) for x in range(px)
                if n == 4 and pix[y * stride + x * n + 3] > 0 for c in range(3))
    check("%d px: mono light (look.ink tints it for the light bar)" % px, n == 4 and light)
check("the SVG is the 3x3 logo, not the old flag", open(S.LOGO).read().count("<rect") == 9)

# ---- the drawn logo (startlogo.py): what the bar shows
import startlogo as L  # noqa: E402
import logostate  # noqa: E402


def file_rgba(px):
    pb = GdkPixbuf.Pixbuf.new_from_file(os.path.join(folder, "%d.png" % px))
    pix, stride = pb.get_pixels(), pb.get_rowstride()
    return b"".join(pix[y * stride:y * stride + px * 4] for y in range(px))


for px in (16, 32, 48, 64, 96, 128, 192, 256):
    check("%d px: the drawn logo is the user's file byte for byte" % px, L.render(px) == file_rgba(px))
inv = lambda b: bytes(v if i % 4 == 3 or b[i - i % 4 + 3] == 0 else 255 - v for i, v in enumerate(b))  # noqa: E731
for px in (32, 48):
    check("%d px light bar: the user's file turned black, as look.ink() did" % px,
          L.render(px, bar="light") == inv(file_rgba(px)))
for px, want in ((24, (2, 6, 1, 0)), (32, (2, 8, 2, 0)), (36, (2, 9, 2, 1)), (40, (3, 10, 2, 0)),
                 (44, (2, 11, 3, 1)), (48, (3, 12, 3, 0)), (56, (4, 14, 3, 0)), (64, (4, 16, 4, 0))):
    check("%d px grid margin / square / gap = %s" % (px, want), L.geometry(px) == want, L.geometry(px))
check("40 px with wide gaps = 2/10/3", L.geometry(40, "wide") == (2, 10, 3, 0), L.geometry(40, "wide"))
check("sizes on the 16 grid do not depend on the gap choice",
      all(L.geometry(n, "wide") == L.geometry(n) for n in (16, 32, 48, 64, 128)))
looks = [L.base_look(p, c) for p in L.PATTERNS for c in ("mono", "esports", "ua-dual", "red")]
looks += [logostate.check_state(n, s)["layer"] for n, s in logostate.BUILTIN_STATES.items()]
partial = []
for n in range(8, 129):
    for lk in looks:
        for bar in ("dark", "light"):
            for off in ("hidden", "dark"):
                b = L.render(n, lk, bar, off)
                if any(b[i] not in (0, 255) for i in range(3, len(b), 4)):
                    partial.append((n, lk, bar, off))
check("every pixel fully on or off: 8-128 px, every pattern, preset and state, both bars, both off styles",
      not partial, partial[:2])
check("squares are equal and on the whole-pixel grid at 40 px",
      [r[2] for r in L.square_rects(40)] == [10] * 9 and L.square_rects(40)[4][:2] == (15, 15), L.square_rects(40))


def sq(px, look, i, bar="dark", off="hidden", low="outline"):
    """(r, g, b, a) at the centre and at the corner of square i."""
    b = L.render(px, look, bar, off, low)
    x, y, s = L.square_rects(px)[i]
    at = lambda xx, yy: tuple(b[(yy * px + xx) * 4:(yy * px + xx) * 4 + 4])  # noqa: E731
    return at(x + s // 2, y + s // 2), at(x, y)


mic = logostate.check_state("mic", logostate.BUILTIN_STATES["mic"])
game = logostate.check_state("game", logostate.BUILTIN_STATES["game"])
check("BUILTIN_STATES['game']['off'] is hidden", logostate.BUILTIN_STATES["game"].get("off") == "hidden",
      logostate.BUILTIN_STATES["game"])
for px in (32, 40, 48):
    for bar in ("dark", "light"):
        lk = L.compose(L.base_look(), [mic["layer"]])
        check("%d px %s: mic = centre red, the other eight as they were" % (px, bar),
              sq(px, lk, 4, bar)[0] == (0xe8, 0x22, 0x2b, 255) and lk[:4] + lk[5:] == ["ink"] * 8, lk)
        lk = L.compose(L.base_look(), [game["layer"]])
        inside = sq(px, lk, 1, bar, game["off"])[0][:3]
        check("%d px %s: game = the four arms green, corners and centre hidden" % (px, bar),
              game["off"] == "hidden" and inside == (0x2b, 0xd9, 0x4a)
              and sq(px, lk, 0, bar, game["off"])[0][3] == 0
              and sq(px, lk, 4, bar, game["off"])[0][3] == 0, (inside, lk))
lk = L.base_look("all", "ua-dual")
check("light bar: ua-yellow gets a 1 px ink outline, its own colour inside",
      sq(48, lk, 7, "light") == ((0xff, 0xd5, 0, 255), (3, 3, 3, 255)), sq(48, lk, 7, "light"))
check("dark bar: ua-yellow has no outline", sq(48, lk, 7, "dark")[1] == (0xff, 0xd5, 0, 255))
check("light bar, shade: yellow darkened, no outline", sq(48, lk, 7, "light", low="shade")[0] == sq(48, lk, 7, "light", low="shade")[1]
      != (0xff, 0xd5, 0, 255))

# ---- logo states: layering, priority, holders (no main loop needed)
E = logostate.Engine(lambda: changes.append(1), log=lambda *_a: None)
changes = []
E.configure({"logo_rules": [], "logo_states": {"a": {"squares": ["red"] + ["base"] * 8, "priority": 10},
                                                "b": {"squares": ["green"] + ["base"] * 8, "priority": 10}}})
base = L.base_look()
check("built-in states mic and game are there", {"mic", "game", "a", "b"} <= set(E.states), sorted(E.states))
check("nothing on: the base look", E.look(base, "hidden") == (base, "hidden"))
E.command("game", True)
E.command("mic", True)
check("mic (80) lies on game (50): crosshair with a red centre",
      E.look(base, "hidden")[0] == ["off", "green", "off", "green", "red", "green", "off", "green", "off"]
      and E.look(base, "hidden")[1] == "hidden", E.look(base, "hidden"))
E.command("mic", False)
check("mic off: game alone", E.look(base, "hidden")[0][4] == "off" and E.active() == ["game"])
E.command("game", False)
check("all off: back to the base look", E.look(base, "hidden") == (base, "hidden") and E.active() == [])
E.command("a", True)
E.command("b", True)
check("equal priority: the one switched on later lies on top", E.look(base, "hidden")[0][0] == "green", E.active())
E.command("b", False)
E.command("b", True)
E.command("a", False)
E.command("a", True)
check("... switched on again later: on top again", E.look(base, "hidden")[0][0] == "red", E.active())
E.command("a", False)
E.command("b", False)
E._hold("mic", "rule:0", True)
E.command("mic", False)
check("a command's off leaves a rule's hold alone (the mic stays shown)", E.active() == ["mic"], E.holders)
E.command("mic", True)
E._hold("mic", "rule:0", False)
check("... and the rule letting go leaves the command's hold", E.active() == ["mic"], E.holders)
E.command("mic", False)
check("each change of what is on was announced once", len(changes) >= 8 and E.active() == [], len(changes))
try:
    E.command("nosuch", True)
    refused = False
except ValueError:
    refused = True
check("an unknown state is refused", refused)
for bad in ({"x": {"squares": ["red"] * 8}}, {"x": {"pattern": "000000000"}}, {"x": {"priority": "high"}},
            {"x y": {}}, {"x": {"off": "grey"}}, {"x": {"squares": ["blue-ish"] + ["base"] * 8}}):
    try:
        logostate.check_states(bad)
        ok = False
    except (ValueError, TypeError):
        ok = True
    check("bad state refused: %s" % json.dumps(bad), ok)
E.configure({"logo_rules": [], "logo_states": {"mic": {"priority": 5}}})
check("a user state changes a built-in one field by field", E.states["mic"]["priority"] == 5
      and E.states["mic"]["layer"][4] == "red")
E.stop()

# ---- M-197: 0-px shift between idle and timer-active states at 100%, 150%, 200% (narrow & wide)
cw = logostate.ClockWatch.__new__(logostate.ClockWatch)
cw.cfg = {}
for px in (16, 20, 24, 27, 30, 32, 36, 40, 48):
    for gap in ("narrow", "wide"):
        rects = L.square_rects(px, gap)
        idle_buf = L.render(px, ["ink"] * 9, "dark", "hidden", "outline", gap)
        timer_sq = L.compose(L.base_look(), [cw.ring_layer(8, False, True)])
        timer_buf = L.render(px, timer_sq, "dark", "hidden", "outline", gap)
        # every square's alpha mask in timer_buf must match idle_buf identically (0-px shift)
        idle_alpha = [idle_buf[i] for i in range(3, len(idle_buf), 4)]
        timer_alpha = [timer_buf[i] for i in range(3, len(timer_buf), 4)]
        check("M-197 %dpx %s: square_rects & alpha mask match 0-px shift idle vs timer-active" % (px, gap),
              idle_alpha == timer_alpha and len(rects) == 9)

# ---- ClockWatch running-timer centre colour (#ffd400 steady / #9e8200 blink) & custom logo_clock_centre
import settings as tbsettings  # noqa: E402


class _FakeClockEngine:
    def __init__(self):
        self.layers = {}

    def set_layer(self, name, layer, on):
        self.layers[name] = (list(layer), on)


cw2 = logostate.ClockWatch.__new__(logostate.ClockWatch)
cw2.engine = _FakeClockEngine()
cw2.cfg = {"logo_clock_tick": "steady"}
cw2.data = {"version": 1, "show_on_logo": True,
            "active": {"kind": "timer", "total": 16.0, "ends_at": time.time() + 15.5, "paused": False}}
cw2.timer = cw2.blink = cw2.anim = cw2.frame = 0
cw2.dimmed = False
cw2.lit = None

cw2.apply()
steady_layer, steady_on = cw2.engine.layers["clock"]
check("clock steady: running timer puts #ffd400 at layer[4]",
      steady_on and steady_layer[4] == "#ffd400", steady_layer)

cw2.cfg["logo_clock_tick"] = "blink"
cw2.apply()
blink_bright = cw2.engine.layers["clock"][0][4]
cw2._blink()
blink_dim = cw2.engine.layers["clock"][0][4]
cw2._blink()
blink_back = cw2.engine.layers["clock"][0][4]
check("clock blink: layer[4] pulses between #ffd400 and #9e8200",
      blink_bright == "#ffd400" and blink_dim == "#9e8200" and blink_back == "#ffd400",
      (blink_bright, blink_dim, blink_back))

cw2.data = {"version": 1, "show_on_logo": True,
            "active": {"kind": "timer", "total": 16.0, "left": 8.0, "paused": True}}
cw2.apply()
paused_layer, paused_on = cw2.engine.layers["clock"]
check("clock paused: layer[4] stays base and lit outer squares are #8a8a8a",
      paused_on and paused_layer[4] == "base" and paused_layer.count("#8a8a8a") == 4, paused_layer)

check("settings validates start.logo_clock_centre (#rrggbb and #rgb)",
      tbsettings.check("start.logo_clock_centre", "#336699", {}) == "#336699"
      and tbsettings.check("start.logo_clock_centre", "#369", {}) == "#336699")
for bad_c in ("null", "", "accent", "not-a-colour"):
    try:
        tbsettings.check("start.logo_clock_centre", bad_c, {})
        bad_ok = False
    except tbsettings.Bad:
        bad_ok = True
    check("settings refuses invalid start.logo_clock_centre %r" % bad_c, bad_ok)

cw2.cfg = {"logo_clock_centre": "#336699", "logo_clock_tick": "steady"}
cw2.data = {"version": 1, "show_on_logo": True,
            "active": {"kind": "timer", "total": 16.0, "ends_at": time.time() + 15.5, "paused": False}}
c_bright, c_dim = cw2.centre_colours()
check("custom logo_clock_centre computes bright and 62% dim variant",
      c_bright == "#336699" and c_dim == "#203f5f"
      and cw2.ring_layer(8, False, False)[4] == "#336699"
      and cw2.ring_layer(8, False, True)[4] == "#203f5f", (c_bright, c_dim))
cw2.apply()
check("custom logo_clock_centre updates apply() steady layer[4]",
      cw2.engine.layers["clock"][0][4] == "#336699", cw2.engine.layers["clock"])
cw2.cfg["logo_clock_tick"] = "blink"
cw2.apply()
c0 = cw2.engine.layers["clock"][0][4]
cw2._blink()
c1 = cw2.engine.layers["clock"][0][4]
check("custom logo_clock_centre pulses in blink mode", c0 == "#336699" and c1 == "#203f5f", (c0, c1))
cw2._stop_timers()

print("%d passed, %d failed" % (count - fails, fails))
sys.exit(1 if fails else 0)
