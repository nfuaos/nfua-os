#!/usr/bin/env python3
"""The network icon with the drawn glyphs (config "glyphs": "drawn", the default), no display (own HOME):
the user's approved Tray-Net "No Margins" SVGs (icons/net/*.svg, slots taskbar.net.*) are shown again, not
the code-drawn shapes of glyphs.network (user's real-hardware test, 2026-11-28: the wired monitor had lost
its RJ45 plug, the airplane was crude rectangles).

  every state     wired, wired-warn, disconnected, airplane, wifi-0..4 (+ -lock / -warn): from its SVG,
                  hard pixels (crisp: alpha 0, 255 or the SVG's own opacity of an off Wi-Fi bar), dark ink white / light ink black
  height          what it paints is exactly the harmonised glyph height (glyphs.height: 14 / 18 / 21 / 25 /
                  28 px at 100 / 125 / 150 / 175 / 200 %), the same as the speaker and the bubble, centred
  the SVG's own   the wired picture is a render of icons/net/wired.svg (independent render, cropped), not
                  glyphs.network's monitor
  the bar         Network._draw with glyphs "drawn" shows glyph_pixbuf (stand-in image / bar), "pictures"
                  keeps the full-size SVG as before
  kept            the speaker, ^, bubble and magnifier drawn in code are byte for byte what they were

Last line: "N checks, M failed"."""
import hashlib
import os
import re
import sys
import tempfile

for k in ("DISPLAY", "WAYLAND_DISPLAY", "SESSION_MANAGER", "QT_SCREEN_SCALE_FACTORS"):
    os.environ.pop(k, None)
HOME = tempfile.mkdtemp(prefix="tb-net-svg-")
os.environ["HOME"] = HOME
os.environ["XDG_CONFIG_HOME"] = os.path.join(HOME, ".config")
os.environ["NFUA_TASKBAR_CONFIG_DIR"] = os.path.join(HOME, "tbcfg")
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

count = fails = 0


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)[:400]), flush=True)
    return ok


import gi  # noqa: E402
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf  # noqa: E402
import glyphs  # noqa: E402
import net  # noqa: E402
import widgets  # noqa: E402

KINDS = ["wired", "wired-warn", "disconnected", "airplane"] + ["wifi-%d%s" % (n, b) for n in range(5)
                                                               for b in ("", "-lock", "-warn")]
NET = os.path.join(ROOT, "icons", "net")


def alphas(pb):
    w, h, rs, n = pb.get_width(), pb.get_height(), pb.get_rowstride(), pb.get_n_channels()
    d = pb.get_pixels()
    return {d[y * rs + x * n + 3] for y in range(h) for x in range(w)}


def ink_colours(pb):
    w, h, rs, n = pb.get_width(), pb.get_height(), pb.get_rowstride(), pb.get_n_channels()
    d = pb.get_pixels()
    return {bytes(d[y * rs + x * n:y * rs + x * n + 3]) for y in range(h) for x in range(w) if d[y * rs + x * n + 3]}


def crop(pb, b):
    x, y, w, h = b
    out = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, w, h)
    pb.copy_area(x, y, w, h, out, 0, 0)
    return bytes(out.get_pixels()), out.get_rowstride()


# ---- every state, every scale, both inks
for sc, want in ((1, 14), (1.25, 18), (1.5, 21), (1.75, 25), (2, 28)):
    h = glyphs.height(sc)
    px = int(round(24 * sc))                            # the network part's icon size (24) in screen px
    spk = glyphs.bounds(glyphs.surface_volume(int(round(20 * sc)), "3", False, h))[3]
    bub = glyphs.bounds(glyphs.surface_bubble(int(round(17 * sc)), 0, False, h))[3]
    for light in (False, True):
        tag = "%g x, %s" % (sc, "light" if light else "dark")
        bad_h, bad_c, bad_a, bad_ink, missing = {}, {}, {}, {}, []
        for k in KINDS:
            src, _step = net.icon_source(k, px)
            pb = net.glyph_pixbuf(k, px, h, light)
            if pb is None or not (src or "").endswith(".svg"):
                missing.append(k)
                continue
            x, y, w, hh = net.ink_bounds(pb)
            if hh != h:
                bad_h[k] = hh
            if abs(x + w / 2.0 - px / 2.0) > 1 or abs(y + hh / 2.0 - px / 2.0) > 1:
                bad_c[k] = (x, y, w, hh)
            if k == "wired":
                with open(src, encoding="utf-8") as f:
                    own = {int(round(float(v) * 255)) for v in re.findall(r'opacity="([0-9.]+)"', f.read())}
                allowed = {0, 255} | own | {v + 1 for v in own} | {v - 1 for v in own}
                if alphas(pb) - allowed:
                    bad_a[k] = sorted(alphas(pb) - allowed)[:5]
            ink = b"\x1a\x1a\x1a" if light else b"\xff\xff\xff"
            if ink not in ink_colours(pb):
                bad_ink[k] = True
        check("%s: every network state comes from its SVG in icons/net/" % tag, not missing, missing)
        check("%s: every state paints exactly %d px high = the speaker (%d) and the bubble (%d)" % (tag, want, spk, bub),
              h == want == spk == bub and not bad_h, (h, spk, bub, bad_h))
        check("%s: centred in the %d px box (within 1 px)" % (tag, px), not bad_c, bad_c)
        check("%s: wired H/V edges stay crisp (curves smooth)" % tag, not bad_a, bad_a)
        check("%s: drawn in the look's ink" % tag, not bad_ink, bad_ink)

# ---- the wired picture is the SVG's, not glyphs.network's monitor
for sc in (1, 1.5, 2):
    h, px = glyphs.height(sc), int(round(24 * sc))
    pb = net.glyph_pixbuf("wired", px, h, False)
    got = crop(pb, net.ink_bounds(pb))
    same = None
    with open(os.path.join(NET, "wired.svg"), encoding="utf-8") as f:
        svg = f.read().replace("currentColor", "#ffffff").replace("<svg ", '<svg shape-rendering="crispEdges" ', 1)
    for size in range(max(1, h - 6), h + 12):           # an independent render of the file at every size near h
        loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
        loader.set_size(size, size)
        loader.write(svg.encode("utf-8"))
        loader.close()
        r = loader.get_pixbuf()
        b = net.ink_bounds(r)
        if b and b[3] == h and crop(r, b) == got:
            same = size
            break
    check("%g x: the wired picture is icons/net/wired.svg rendered at %s px (cropped), pixel for pixel" % (sc, same),
          same is not None)
    drawn = glyphs.surface_network(px, "wired", False, h)
    dpb = widgets.png_pixbuf(glyphs._png(drawn))
    check("%g x: ... not glyphs.network's code-drawn monitor" % sc, crop(dpb, net.ink_bounds(dpb)) != got)


# ---- the bar part: Network._draw with a stand-in image and bar
class FakeImage:
    def get_scale_factor(self):
        return 2


class FakeState:
    def __init__(self, name):
        self.name = name

    def icon(self):
        return self.name

    def tooltip(self):
        return "stand-in"


shown = []
widgets_set_icon = net.set_icon
net.set_icon = lambda image, pb, size, fallback=None: shown.append(pb) or True
real_gh = widgets.glyph_height
widgets.glyph_height = lambda bar: glyphs.height(2)


class FakeBar:
    def __init__(self, mode):
        self.cfg = {"glyphs": mode}


class FakeNet:
    flyout = None

    def __init__(self, mode, name):
        self.bar, self.net, self.cfg, self.image = FakeBar(mode), FakeState(name), {"icon_size": 24}, FakeImage()

    def get_realized(self):
        return True

    def set_tooltip_text(self, _t):
        pass


try:
    for name in ("wired", "airplane", "wifi-3-lock"):
        shown.clear()
        net.Network._draw(FakeNet("drawn", name))
        pb = shown[-1] if shown else None
        want = net.glyph_pixbuf(name, 48, glyphs.height(2), False)
        check("the bar (glyphs drawn, 200 %%): %s shows the SVG at the harmonised height" % name,
              pb is not None and bytes(pb.get_pixels()) == bytes(want.get_pixels()) and net.ink_bounds(pb)[3] == 28,
              pb and net.ink_bounds(pb))
    shown.clear()
    net.Network._draw(FakeNet("pictures", "wired"))
    check('glyphs "pictures": the full-size SVG as before (icon_pixbuf)',
          shown and bytes(shown[-1].get_pixels()) == bytes(net.icon_pixbuf("wired", 48).get_pixels()))
finally:
    net.set_icon = widgets_set_icon
    widgets.glyph_height = real_gh

# ---- the other drawn glyphs: byte for byte what they were (sha256 of their pixels at 1 / 1.5 / 2 x, dark)
KEPT = {   # M-124 unified 16 px / 1.0 px optical spec (updated from M-116)
    "volume": "d364c32a44ff303a821de9368724b1b1285d5da1123a2bc8a0780c9c0b54e0a7",
    "bubble": "ffd5d82b2a203c6a4033e663a8ff28b9e0ba6d4cb942ff705e5ce813fdf64f61",
    "chevron": "6fa8e7c8cb6a67abe50c34777895aeb597ee61f6eb1b7fc77d9532a15e58e747",
    "magnifier": "3577bc77950882023aa3b44e0428eae1a03c778a4c239481afd3ffc1f75b1d5a",
}


def digest():
    out = {}
    hs = hashlib.sha256()
    for sc in (1, 1.5, 2):
        h = glyphs.height(sc)
        for st in ("mute", "0", "1", "2", "3"):
            for light in (False, True):
                hs.update(bytes(glyphs.surface_volume(int(round(20 * sc)), st, light, h).get_data()))
    out["volume"] = hs.hexdigest()
    hs = hashlib.sha256()
    for sc in (1, 1.5, 2):
        h = glyphs.height(sc)
        for n in (0, 4, 12):
            for light in (False, True):
                hs.update(bytes(glyphs.surface_bubble(int(round(17 * sc)), n, light, h).get_data()))
    out["bubble"] = hs.hexdigest()
    hs = hashlib.sha256()
    for sc in (1, 1.5, 2):
        for d in ("up", "down", "left", "right"):
            for light in (False, True):
                hs.update(bytes(glyphs.surface_chevron(int(round(14 * sc)), int(round(8 * sc)), d, light).get_data()))
    out["chevron"] = hs.hexdigest()
    hs = hashlib.sha256()
    for sc in (1, 1.5, 2):
        for light in (False, True):
            hs.update(bytes(glyphs.surface_magnifier(int(round(16 * sc)), light).get_data()))
    out["magnifier"] = hs.hexdigest()
    return out


if "--print-digests" in sys.argv:
    print(digest())
    sys.exit(0)
got = digest()
check("the speaker, ^, bubble and magnifier drawn in code are unchanged (pixel digests)",
      got == KEPT, {k: v for k, v in got.items() if KEPT.get(k) != v})
print("%d checks, %d failed" % (count, fails), flush=True)
sys.exit(1 if fails else 0)
