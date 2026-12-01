#!/usr/bin/env python3
"""The battery tray icon drawn in code (batteryicon.py), pixel by pixel, with no display: the 11 fill steps and
their rounding, the warning rule, hard pixels (every pixel fully on or off) at every scale the shell uses
(24 px icon at 1, 1.25, 1.5, 1.75 and 2x; the modern look's 20 px too), the outline and the nub exactly on the
boxes geometry() names, the fill width per step, the bolt, the warning colours, and both looks. Also this
machine's real, read-only power_supply folder: no battery here = no battery part (the test is the same on a
laptop, where the part must be there)."""
import os
import sys

for k in ("DISPLAY", "WAYLAND_DISPLAY", "SESSION_MANAGER", "QT_SCREEN_SCALE_FACTORS"):
    os.environ.pop(k, None)
os.environ.pop("NFUA_TASKBAR_POWER_SUPPLY", None)
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import batteryicon as B  # noqa: E402
import battery  # noqa: E402

count = fails = 0


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)[:400]), flush=True)
    return ok


def pixels(s):
    """{(x, y): (r, g, b, a)} of an ARGB32 surface (premultiplied; opaque pixels are exact)."""
    d, st, w, h = bytes(s.get_data()), s.get_stride(), s.get_width(), s.get_height()
    out = {}
    for y in range(h):
        for x in range(w):
            b, g, r, a = d[y * st + x * 4:y * st + x * 4 + 4]
            out[(x, y)] = (r, g, b, a)
    return out


def inside(p, box):
    x, y, w, h = box
    return x <= p[0] < x + w and y <= p[1] < y + h


# ---------------------------------------------------------------- steps and warnings
want = {0: 0, 1: 0, 4: 0, 5: 10, 9: 10, 14: 10, 15: 20, 25: 30, 35: 40, 45: 50, 50: 50, 55: 60, 65: 70,
        85: 90, 94: 90, 95: 100, 99: 100, 100: 100, -3: 0, 140: 100}
got = {p: B.step(p) for p in want}
check("fill steps: whole tens, half up at every level (no banker's rounding)", got == want, got)
steps = sorted({B.step(p) for p in range(0, 101)})
check("11 steps: 0, 10 ... 100", steps == list(range(0, 101, 10)), steps)
check("steps never go down as the charge goes up", all(B.step(p) <= B.step(p + 1) for p in range(100)))
W = B.warning
check("warning: 21 % on battery = none", W({"state": "discharging", "percent": 21}) is None)
check("warning: 20 % on battery = low (amber)", W({"state": "discharging", "percent": 20}) == "low")
check("warning: 11 % on battery = low", W({"state": "discharging", "percent": 11}) == "low")
check("warning: 10 % on battery = critical (red)", W({"state": "discharging", "percent": 10}) == "critical")
check("warning: 0 % on battery = critical", W({"state": "discharging", "percent": 0}) == "critical")
check("warning: plugged in (charging / idle / full) = none at any charge",
      all(W({"state": s, "percent": 5}) is None for s in ("charging", "idle", "full")))
check("warning: no battery = none", W(None) is None)
check("thresholds are the part's own (css classes low / critical)", (B.LOW, B.CRITICAL) == (battery.LOW, battery.CRITICAL))

# ---------------------------------------------------------------- every size the shell draws it at
SIZES = {24 * k: "24 px at %gx" % k for k in (1, 1.25, 1.5, 1.75, 2)}
SIZES.update({20 * k: "20 px (modern) at %gx" % k for k in (1, 1.25, 1.5, 1.75, 2)})
SIZES = {int(px): name for px, name in SIZES.items()}
LEVELS = list(range(0, 101, 10))
for px, name in sorted(SIZES.items()):
    gm = B.geometry(px)
    boxes = [gm["body"], gm["nub"], gm["fill"], gm["bolt"], gm["plug"]]
    check("%s: every box on whole pixels" % name,
          all(isinstance(v, int) for b in boxes for v in b) and isinstance(gm["line"], int), gm)
    bx, by, bw, bh = gm["body"]
    t = gm["line"]
    check("%s: the line is 1 to 2 px (1.0 px logical stroke at scale %g)" % (name, gm["scale"]),
          1 <= t <= 2 and t == max(1, B._round(1.0 * gm["scale"])), (t, px, gm["scale"]))
    check("%s: body centred in the square (margins differ by 1 px at most)" % name,
          abs(by - (px - by - bh)) <= 1 and bx >= 0 and bx + bw + gm["nub"][2] <= px, gm)
    nx, ny, nw, nh = gm["nub"]
    check("%s: nub exactly centred on the body's height" % name, ny - by == (by + bh) - (ny + nh), gm)
    widths = [B.fill_width(px, lv) for lv in LEVELS]
    check("%s: 11 different fill widths, growing, 0 when empty, the whole inside when full" % name,
          widths[0] == 0 and widths[-1] == gm["fill"][2] and all(a < b for a, b in zip(widths, widths[1:])), widths)
    for light in (False, True):
        look = "light" if light else "dark"
        ink = (0x1a, 0x1a, 0x1a) if light else (255, 255, 255)
        # the outline: straight H/V walls are solid ink (255); subtle rounded outer corner cells have AA alpha > 0
        p = pixels(B.surface(px, 100, False, None, light))
        r_c = 2 if t >= 3 else 1
        corners = {(cx_, cy_) for cx0 in (bx, bx + bw - r_c) for cy0 in (by, by + bh - r_c)
                   for cx_ in range(cx0, cx0 + r_c) for cy_ in range(cy0, cy0 + r_c)}
        ring = [(x, y) for x in range(bx, bx + bw) for y in range(by, by + bh)
                if not inside((x, y), (bx + t, by + t, bw - 2 * t, bh - 2 * t))]
        wall = [q for q in ring if q not in corners]
        check("%s, %s: snapped H/V walls of %d px are solid ink" % (name, look, t),
              all(p[q][:3] == ink and p[q][3] == 255 for q in wall), [q for q in wall if p[q][:3] != ink or p[q][3] != 255][:5])
        nub_corners = {(nx + nw - 1, ny), (nx + nw - 1, ny + nh - 1)} if nw >= 2 else set()
        nub_inner = [(x, y) for x in range(nx, nx + nw) for y in range(ny, ny + nh) if (x, y) not in nub_corners]
        check("%s, %s: nub all ink" % (name, look),
              all(p[q][:3] == ink and p[q][3] == 255 for q in nub_inner))
        on = {q for q, v in p.items() if v[3]}
        drawn_boxes = (gm["body"], gm["nub"])
        check("%s, %s: nothing drawn outside the body and the nub" % (name, look),
              all(any(inside(q, b) for b in drawn_boxes) for q in on))
        gap = [(x, y) for x in range(bx + t, bx + bw - t) for y in range(by + t, by + bh - t)
               if not inside((x, y), gm["fill"])]
        check("%s, %s: the air between outline and fill is empty" % (name, look), all(p[q][3] == 0 for q in gap))
        for lv in LEVELS:
            p = pixels(B.surface(px, lv, False, None, light))
            fx, fy, _fw, fh = gm["fill"]
            fw = B.fill_width(px, lv)
            filled = {q for q in p if inside(q, gm["fill"]) and p[q][3]}
            exact = filled == {(x, y) for x in range(fx, fx + fw) for y in range(fy, fy + fh)}
            if not check("%s, %s: %d %% fills exactly %d of %d columns from the left, in ink" % (
                    name, look, lv, fw, gm["fill"][2]),
                    exact and all(p[q][:3] == ink and p[q][3] == 255 for q in filled), (len(filled), fw * fh)):
                break
        for warn, colour in (("low", B.DEFAULT_WARN[look]["low"]), ("critical", B.DEFAULT_WARN[look]["critical"])):
            lv = 20 if warn == "low" else 10
            p = pixels(B.surface(px, lv, False, warn, light))
            fill = [p[q][:3] for q in p if inside(q, gm["fill"]) and p[q][3]]
            ok = fill and all(c == colour for c in fill) and all(p[q][:3] == ink for q in wall)
            check("%s, %s: %s fill in the look's %s colour %s, outline stays ink" % (name, look, warn,
                  "amber" if warn == "low" else "red", "#%02x%02x%02x" % colour), ok, fill[:3])
        own = (12, 34, 56)
        p = pixels(B.surface(px, 20, False, "low", light, low=own))
        check("%s, %s: the style sheets' colour is used when given" % (name, look),
              all(p[q][:3] == own for q in p if inside(q, gm["fill"]) and p[q][3]))
        p = pixels(B.surface(px, 10, True, "critical", light))
        check("%s, %s: charging: no warning colour (the fill stays ink)" % (name, look),
              all(p[q][:3] == ink for q in p if p[q][3] == 255))
        # the bolt: on an empty battery it puts ink inside the body where there was none
        empty = pixels(B.surface(px, 0, False, None, light))
        bolt = pixels(B.surface(px, 0, True, None, light))
        inner = (bx + t, by + t, bw - 2 * t, bh - 2 * t)
        added = [q for q in bolt if inside(q, inner) and bolt[q][3] and not empty[q][3]]
        check("%s, %s: charging bolt drawn inside the empty body (%d px)" % (name, look, len(added)),
              len(added) >= max(6, px // 2) and all(inside(q, gm["bolt"]) for q in added), len(added))
        full = pixels(B.surface(px, 100, False, None, light))
        cut = pixels(B.surface(px, 100, True, None, light))
        cleared = [q for q in full if full[q][3] and cut[q][3] < 128]
        check("%s, %s: over a full battery the bolt has a clear ring (it reads over the fill)" % (name, look),
              len(cleared) >= px // 3, len(cleared))
        check("%s, %s: the bolt is centred on the body (its box)" % (name, look),
              abs((gm["bolt"][0] - bx) - (bx + bw - gm["bolt"][0] - gm["bolt"][2])) <= 1, gm)
        # M-153: plugged-in @ 100% / 80% draws a crisp AC plug indicator unmistakably distinct from on-battery & bolt
        for lv_p in (100, 80):
            bat_on = pixels(B.surface(px, lv_p, False, None, light, plugged=False))
            plugged_idle = pixels(B.surface(px, lv_p, False, None, light, plugged=True))
            charging_bolt = pixels(B.surface(px, lv_p, True, None, light, plugged=True))
            diff_bat = sum(1 for q in bat_on if bat_on[q] != plugged_idle[q])
            diff_bolt = sum(1 for q in charging_bolt if charging_bolt[q] != plugged_idle[q])
            check("%s, %s, %d %%: plugged-in AC plug is visually distinct from on-battery (%d px) and bolt (%d px)" % (
                  name, look, lv_p, diff_bat, diff_bolt),
                  diff_bat >= px // 2 and diff_bolt >= px // 2, (diff_bat, diff_bolt))
        plug_empty = pixels(B.surface(px, 0, False, None, light, plugged=True))
        plug_added = [q for q in plug_empty if inside(q, inner) and plug_empty[q][3] and not empty[q][3]]
        check("%s, %s: plugged-in AC plug drawn inside empty body (%d px)" % (name, look, len(plug_added)),
              len(plug_added) >= max(6, px // 2) and all(inside(q, gm["plug"]) for q in plug_added), len(plug_added))
check("same input, same picture (no state between draws)", B.render(48, 60, True) == B.render(48, 60, True))
check("dark and light are different pictures", B.render(48, 60) != B.render(48, 60, light=True))
check("a PNG of exactly px x px", B.render(30, 50)[:8] == b"\x89PNG\r\n\x1a\n"
      and int.from_bytes(B.render(30, 50)[16:20], "big") == 30 and int.from_bytes(B.render(30, 50)[20:24], "big") == 30)

# ---------------------------------------------------------------- this machine, read only
import items  # noqa: E402

base = "/sys/class/power_supply"
real = []
for n in sorted(os.listdir(base)) if os.path.isdir(base) else []:
    d = os.path.join(base, n)

    def rd(f, d=d):
        try:
            with open(os.path.join(d, f)) as fh:
                return fh.read().strip()
        except OSError:
            return None
    if rd("type") == "Battery" and rd("scope") != "Device" and rd("present") != "0":
        real.append(n)
print("this machine (read only): power_supply %s, batteries %s" % (
    sorted(os.listdir(base)) if os.path.isdir(base) else "none", real or "none"))
placed = items.placed(["start", "tasks", "tray", "network", "volume", "layout", "clock"], {"system_icons": {}})
check("real /sys: battery.present() says what the folder says", battery.present() == bool(real), (battery.present(), real))
check("real /sys: the battery part is on the bar exactly when this machine has a battery (%s)"
      % ("it has: shown" if real else "none here: nothing appears"), ("battery" in placed) == bool(real), placed)
if not real:
    check("real /sys, no battery: no reading at all (nothing to draw)", battery.read() is None)

print("\n%d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
