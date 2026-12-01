#!/usr/bin/env python3
"""The system glyphs drawn in code (glyphs.py, M-116 unified 16 px optical spec), no display: at
100 / 125 / 150 / 175 / 200 %, shared 1.5 px logical stroke weight, snapped H/V edges + ANTIALIAS_BEST on
curves & 45-degree diagonals, unified ink (#FFFFFF dark, #1A1A1A light) and 40 % dimmed inactive parts,
harmonised visible height (14 / 18 / 21 / 25 / 28 px), centred in their box. Last line: "N passed, M failed"."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
import glyphs  # noqa: E402

count = fails = 0


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)[:400]))


def _inks(surface):
    w, h, st = surface.get_width(), surface.get_height(), surface.get_stride()
    data = bytes(surface.get_data())
    out = set()
    for y in range(h):
        for x in range(w):
            b, g, r, a = data[y * st + 4 * x:y * st + 4 * x + 4]
            if a == 255:
                out.add((r, g, b))
    return out


for sc, want in ((1, 14), (1.25, 18), (1.5, 21), (1.75, 25), (2, 28)):
    h = glyphs.height(sc)
    check("%g x: the glyph height is %d px" % (sc, want), h == want, h)
    check("%g x: logical stroke_f(h) matches 1.0 px * scale" % sc,
          abs(glyphs.stroke_f(h) - 1.0 * (h / 14.0)) < 1e-6, glyphs.stroke_f(h))
    check("%g x: snapped H/V stroke(h) is %d px" % (sc, glyphs.stroke(h)),
          glyphs.stroke(h) == (1 if sc < 1.5 else 2), glyphs.stroke(h))
    for box in (16, 20):                                 # the part's icon size in logical px
        px = int(round(box * sc))
        for light in (False, True):
            tag = "%g x, %d px box, %s" % (sc, px, "light" if light else "dark")
            surfaces = {"volume %s" % st: glyphs.surface_volume(px, st, light, h) for st in ("mute", "0", "1", "3")}
            surfaces.update({"network %s" % k: glyphs.surface_network(px, k, light, h)
                             for k in ("wired", "wired-warn", "disconnected", "airplane", "wifi-2", "wifi-4-lock")})
            surfaces.update({"bubble %d" % n: glyphs.surface_bubble(px, n, light, h) for n in (0, 4, 12)})
            # unified ink check on opaque pixels (ignoring status badges on warn/disconnected)
            want_rgb = (0x1a, 0x1a, 0x1a) if light else (255, 255, 255)
            bad_ink = {n: _inks(s) for n, s in surfaces.items()
                       if "warn" not in n and "disconnected" not in n and _inks(s) != {want_rgb}}
            check("%s: unified monochrome ink (%s)" % (tag, "#1A1A1A" if light else "#FFFFFF"), not bad_ink, bad_ink)
            # muted waves on volume 0 must use 40% dim alpha (1px curved AA at 1x peaks near 95/102)
            a_v0 = glyphs.alphas(surfaces["volume 0"])
            dim_byte = int(round(glyphs.DIM * 255))
            tol = 10 if glyphs.stroke_f(h) < 1.2 else 2
            check("%s: volume 0 muted waves include 40%% dim alpha" % tag,
                  any(abs(a - dim_byte) <= tol for a in a_v0), sorted(a_v0))
            heights = {n: glyphs.bounds(surfaces[n])[3] for n in ("volume 3", "network wired", "bubble 0", "network wifi-2")}
            check("%s: network, speaker and bubble all %d px high (harmonised)" % (tag, h),
                  set(heights.values()) == {h}, heights)
            off = {}
            for n in ("volume 3", "network wired", "bubble 0"):
                x, y, w, hh = glyphs.bounds(surfaces[n])
                cx, cy = x + w / 2.0, y + hh / 2.0
                if abs(cx - px / 2.0) > 1.0 or abs(cy - px / 2.0) > 1.0:
                    off[n] = (x, y, w, hh)
            check("%s: centred in the box (within 1 px)" % tag, not off, off)
            # M-124: crisp integer-snapped H/V walls (1 px @ 100%, 2 px @ 200%, alpha == 255 on straight walls)
            t = glyphs.stroke(h)
            def _alpha(surf, px_x, px_y):
                return bytes(surf.get_data())[px_y * surf.get_stride() + px_x * 4 + 3]
            sv = surfaces["volume 3"]
            vb = glyphs.bounds(sv)
            vg = glyphs.volume_geometry(px, h)
            # _centred(sv) may shift by whole pixels, so find the left-most solid body column in vb[0]
            bx0 = vb[0]
            top_body_y = next(yy for yy in range(vb[1], vb[1] + vb[3]) if _alpha(sv, bx0, yy) == 255)
            bot_body_y = max(yy for yy in range(vb[1], vb[1] + vb[3]) if _alpha(sv, bx0, yy) == 255)
            body_ok = all(_alpha(sv, bx0 + dx, yy) == 255 for dx in range(t) for yy in range(top_body_y, bot_body_y + 1))
            mouth_x = bx0 + vg["spk_w"] - t
            mouth_ok = all(_alpha(sv, mouth_x + dx, yy) == 255 for dx in range(t) for yy in range(vb[1], vb[1] + vb[3]))
            check("%s: M-124 volume body & mouth H/V walls are %d px crisp solid ink" % (tag, t),
                  body_ok and mouth_ok, (t, bx0, top_body_y, bot_body_y, mouth_x))
            sn = surfaces["network wired"]
            nx0, ny0 = (px - h) // 2, (px - h) // 2
            nw, nh = h, glyphs._r(h * 0.70)
            mid_x = nx0 + nw // 2
            mid_y = ny0 + nh // 2
            wired_ok = (all(_alpha(sn, mid_x, ny0 + dy) == 255 for dy in range(t))
                        and all(_alpha(sn, mid_x, ny0 + nh - 1 - dy) == 255 for dy in range(t))
                        and all(_alpha(sn, nx0 + dx, mid_y) == 255 for dx in range(t))
                        and all(_alpha(sn, nx0 + nw - 1 - dx, mid_y) == 255 for dx in range(t))
                        and all(_alpha(sn, mid_x, ny0 + h - 1 - dy) == 255 for dy in range(t)))
            check("%s: M-124 wired monitor H/V walls & foot are %d px crisp solid ink" % (tag, t),
                  wired_ok, (t, nx0, ny0, nw, nh))
            sb = surfaces["bubble 0"]
            bw = h + (h % 2)
            bx0_b, by0_b = (px - bw) // 2, (px - h) // 2
            bh_b = glyphs._r(h * 0.78)
            mid_bx, mid_by = bx0_b + bw // 2, by0_b + bh_b // 2
            bub_ok = (all(_alpha(sb, mid_bx, by0_b + dy) == 255 for dy in range(t))
                      and all(_alpha(sb, bx0_b + dx, mid_by) == 255 for dx in range(t))
                      and all(_alpha(sb, bx0_b + bw - 1 - dx, mid_by) == 255 for dx in range(t)))
            check("%s: M-124 bubble H/V walls are %d px crisp solid ink" % (tag, t),
                  bub_ok, (t, bx0_b, by0_b, bw, bh_b))
    cw, ch = int(round(14 * sc)), int(round(8 * sc))
    for d, (w_, h_) in (("up", (cw, ch)), ("down", (cw, ch)), ("left", (ch, cw)), ("right", (ch, cw))):
        s = glyphs.surface_chevron(w_, h_, d)
        b = glyphs.bounds(s)
        check("%g x: the ^ %s is drawn centred inside its %dx%d box (smooth AA)" % (sc, d, w_, h_),
              b is not None and abs(b[0] + b[2] / 2.0 - w_ / 2.0) <= 1.0 and abs(b[1] + b[3] / 2.0 - h_ / 2.0) <= 1.0, b)
    for box in (16, 20, 24):
        px = int(round(box * sc))
        s = glyphs.surface_magnifier(px, False, min(px, h))
        x, y, w, hh = glyphs.bounds(s)
        check("%g x: the magnifier in a %d px box: optical %d px, centred within 1 px" % (sc, px, h),
              abs(hh - h) <= 1 and abs(x + w / 2.0 - px / 2.0) <= 1 and abs(y + hh / 2.0 - px / 2.0) <= 1,
              (x, y, w, hh, px, h))
# the count: different pictures for 0, 1 .. 9 and 9+, every one inside the bubble
pics = [bytes(glyphs.surface_bubble(32, n, False, 28).get_data()) for n in (0, 1, 2, 9, 10, 99)]
check("the bubble's count: 0, 1, 2, 9 differ; 10 and 99 are the same 9+", len(set(pics[:4])) == 4 and pics[4] == pics[5]
      and pics[4] not in pics[:4])
check("the light look's ink is #1A1A1A, the dark one's #FFFFFF",
      _inks(glyphs.surface_volume(32, "3", True, 28)) == {(0x1a, 0x1a, 0x1a)}
      and _inks(glyphs.surface_volume(32, "3", False, 28)) == {(255, 255, 255)})
print("%d passed, %d failed" % (count - fails, fails))
sys.exit(1 if fails else 0)
