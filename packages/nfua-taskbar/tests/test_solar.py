#!/usr/bin/env python3
"""Solar clock math, compact arc rendering, dark-atmospheric flyout canvas, progress bar,
and moon-phase icon checks (no display needed, runs with DISPLAY unset).

Last line: "N checks, M failed"."""
import io
import json
import os
import sys
import tempfile
from datetime import datetime, timezone

for k in ("DISPLAY", "WAYLAND_DISPLAY", "SESSION_MANAGER", "QT_SCREEN_SCALE_FACTORS"):
    os.environ.pop(k, None)
TMP = tempfile.mkdtemp(prefix="tb-solar-test-")
os.environ["HOME"] = TMP
os.environ["XDG_CONFIG_HOME"] = os.path.join(TMP, ".config")
os.environ["XDG_RUNTIME_DIR"] = os.path.join(TMP, "run")
os.environ["NFUA_TASKBAR_CONFIG_DIR"] = os.path.join(TMP, "tbcfg")
os.environ["NFUA_SHELL_SCALE_DEFAULT"] = "2"
os.makedirs(os.path.join(TMP, "run"), mode=0o700, exist_ok=True)
os.makedirs(os.path.join(TMP, "tbcfg"), mode=0o700, exist_ok=True)

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from PIL import Image  # noqa: E402
import cairo  # noqa: E402
import config  # noqa: E402
import solar  # noqa: E402
import accent  # noqa: E402

count = fails = 0


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)[:400]), flush=True)


# 1. Config sizes: compact ~19-21 logical px (~38-42 px at 200% scale)
d_sc = config.DEFAULTS["solarclock"]
check("default solarclock sky is compact (19-21 logical px -> 38-42 px at 200%)",
      19 <= d_sc["sky_width"] <= 21 and 14 <= d_sc["sky_height"] <= 18, d_sc)
check("small and large presets stay within compact ~19-21 logical px arc range",
      18 <= config.SMALL["solarclock"]["sky_width"] <= 21
      and 19 <= config.LARGE["solarclock"]["sky_width"] <= 21,
      (config.SMALL["solarclock"], config.LARGE["solarclock"]))

# 2. Solar State: day and night event text, solar noon, elevation, arc endpoints
lat, lon = 50.45, 30.52
noon_ts = datetime(2026, 6, 21, 9, 55, tzinfo=timezone.utc).timestamp()   # ~12:55 local (near solar noon)
st_day = solar.State(lat, lon, now=noon_ts)
check("day state computes sunrise/sunset, positive elevation, solar noon, and Sunset event text",
      st_day.day is True and not st_day.rise_next and st_day.elevation > 40.0
      and st_day.daylight_sec and st_day.daylight_sec > 15 * 3600
      and st_day.event_text().startswith("Sunset ")
      and st_day.arc_start_label == "Sunrise" and st_day.arc_end_label == "Sunset",
      (st_day.day, st_day.rise_next, st_day.elevation, st_day.event_text()))

night_ts = datetime(2026, 12, 1, 22, 0, tzinfo=timezone.utc).timestamp()   # ~00:00 local (night)
st_night = solar.State(lat, lon, now=night_ts)
check("night state computes negative elevation and Sunrise event text",
      st_night.day is False and st_night.rise_next and st_night.elevation < -20.0
      and st_night.event_text().startswith("Sunrise ")
      and st_night.arc_start_label == "Sunset" and st_night.arc_end_label == "Sunrise",
      (st_night.day, st_night.rise_next, st_night.elevation, st_night.event_text()))

# 3. Compact taskbar arc rendering (dark & light) at 200% scale (42 x 32 px)
for is_light, bar_hex in ((False, "#101010"), (True, "#cccccc")):
    for st_obj, tag in ((st_day, "day"), (st_night, "night")):
        w, h = d_sc["sky_width"] * 2, d_sc["sky_height"] * 2
        raw = solar.sky_png(w, h, st_obj, True, light=is_light)
        im = Image.open(io.BytesIO(raw)).convert("RGBA")
        # Composite over bar background to verify contrast and non-bloomed crispness
        bg = Image.new("RGBA", (w, h), tuple(int(bar_hex[i:i + 2], 16) for i in (1, 3, 5)) + (255,))
        comp = Image.alpha_composite(bg, im).convert("RGB")
        bg_rgb = accent.parse(bar_hex)
        max_c = max(accent.contrast(c, bg_rgb) for _, c in comp.getcolors(w * h))
        alpha_px = sum(1 for a in im.getchannel("A").tobytes() if a > 20)
        check("compact taskbar arc (%s, %s) has crisp pixels (%d) and >= 4.5:1 contrast (%.2f)"
              % ("light" if is_light else "dark", tag, alpha_px, max_c),
              im.size == (w, h) and 35 <= alpha_px <= w * h * 0.55 and max_c >= 4.5,
              (im.size, alpha_px, max_c))

# 4. Dark-atmospheric flyout sky canvas (328x152 at 2x zoom = 656x304) with endpoint labels
for st_obj, tag in ((st_day, "day"), (st_night, "night")):
    raw = solar.sky_png(328, 152, st_obj, False, radius=8, zoom=2,
                        start_label=(st_obj.arc_start_label, solar.hhmm(st_obj.arc_start)),
                        end_label=(st_obj.arc_end_label, solar.hhmm(st_obj.arc_end)))
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    top_px = im.getpixel((328, 20))
    # Sky top must be deep slate dark (R,G,B all low, never washed cartoon blue)
    check("flyout sky (%s) uses deep dark-atmospheric slate top %s" % (tag, top_px),
          im.size == (656, 304) and max(top_px) < 60 and top_px[2] >= top_px[0],
          (im.size, top_px))

# 5. Progress bar & moon-phase icon rendering across phases
p0 = Image.open(io.BytesIO(solar.progress_png(328, 6, 0.5, True, zoom=2))).convert("RGBA")
p1 = Image.open(io.BytesIO(solar.progress_png(328, 6, 0.5, False, zoom=2))).convert("RGBA")
check("daylight/night progress bar renders at 2x zoom and distinguishes day vs night",
      p0.size == (656, 12) and p1.size == (656, 12) and p0.tobytes() != p1.tobytes(),
      (p0.size, p1.size))

moons = [solar.moon_icon_png(24, ph, zoom=2) for ph in (0.0, 0.25, 0.5, 0.75)]
moon_imgs = [Image.open(io.BytesIO(m)).convert("RGBA") for m in moons]
check("moon-phase icon renders crisp 48x48 at 2x zoom and differs across phases",
      all(im.size == (48, 48) for im in moon_imgs) and len({m for m in moons}) == 4,
      [im.size for im in moon_imgs])

def _bright_px(im):
    raw = im.tobytes()
    return sum(1 for i in range(0, len(raw), 4) if raw[i + 3] > 200 and raw[i] > 180)


check("new moon is dark and full moon is brightly lit (%d vs %d px)" % (_bright_px(moon_imgs[0]), _bright_px(moon_imgs[2])),
      _bright_px(moon_imgs[0]) < 20 and _bright_px(moon_imgs[2]) > 400,
      (_bright_px(moon_imgs[0]), _bright_px(moon_imgs[2])))

# 6. Polar day (lat=78.22, June 21) & Polar night (Dec 21)
pday_ts = datetime(2026, 6, 21, 12, 0, tzinfo=timezone.utc).timestamp()
st_pday = solar.State(78.22, 15.63, now=pday_ts)
check("polar day (lat=78.22, June 21) is classified as day with sun elevation > 0 and 'Polar day'",
      st_pday.day is True and st_pday.elevation > 20.0 and st_pday.phase == 0.5
      and st_pday.twilight == 0.0 and st_pday.event_text() == "Polar day"
      and st_pday.next_rise is None and st_pday.next_set is None,
      (st_pday.day, st_pday.elevation, st_pday.phase, st_pday.event_text()))

pnight_ts = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc).timestamp()
st_pnight = solar.State(78.22, 15.63, now=pnight_ts)
check("polar night (lat=78.22, Dec 21) is classified as night with 'Polar night'",
      st_pnight.day is False and st_pnight.elevation < -0.833 and st_pnight.phase == 0.5
      and st_pnight.event_text() == "Polar night",
      (st_pnight.day, st_pnight.elevation, st_pnight.event_text()))

# 7. Polar-night transition (lat=70.0, Nov 25..28): never reverses arc_end < arc_start
bad_trans = []
for day_num in (24, 25, 26, 27, 28):
    for hour in (0, 6, 11, 15, 22):
        ts = datetime(2026, 11, day_num, hour, 0, tzinfo=timezone.utc).timestamp()
        s = solar.State(70.0, 25.0, now=ts)
        if s.arc_start is not None and s.arc_end is not None and s.arc_end <= s.arc_start:
            bad_trans.append((day_num, hour, s.arc_start, s.arc_end))
        if not (0.0 <= s.phase <= 1.0):
            bad_trans.append((day_num, hour, "phase", s.phase))
check("polar-night transition (lat=70.0, Nov 24-28) never reverses endpoints or breaks phase",
      not bad_trans, bad_trans)

# Specific Nov 25 post-sunset transition check (last sunset before polar night)
nov25_late = datetime(2026, 11, 25, 20, 0, tzinfo=timezone.utc).timestamp()
st_trans = solar.State(70.0, 25.0, now=nov25_late)
check("polar transition Nov 25 evening has no reversed sunrise fallback",
      st_trans.arc_end is None or st_trans.arc_start is None or st_trans.arc_end > st_trans.arc_start,
      (st_trans.arc_start, st_trans.arc_end, st_trans.next_rise))

# 8. Polar-cusp (t[0] == t[1] zero-span) must never raise ZeroDivisionError
real_sun_times = solar.sun_times
try:
    cusp = datetime(2026, 11, 25, 11, 0, tzinfo=timezone.utc).timestamp()
    solar.sun_times = lambda d, la, lo: (cusp, cusp)
    for dt_sec in (-600, 0, 600):
        scusp = solar.State(70.0, 25.0, now=cusp + dt_sec)
        assert 0.0 <= scusp.phase <= 1.0
        assert scusp.arc_end is None or scusp.arc_start is None or scusp.arc_end > scusp.arc_start
    check("polar-cusp (t[0] == t[1] zero-span) completes without ZeroDivisionError or reversed arc", True)
except Exception as exc:
    check("polar-cusp (t[0] == t[1] zero-span) completes without ZeroDivisionError or reversed arc", False, exc)
finally:
    solar.sun_times = real_sun_times

# 9. Fractional-DPI .compact check across 1.25x, 1.5x, 1.75x
scale_file = os.path.join(TMP, "scale.json")
os.environ["NFUA_SHELL_SCALE_FILE"] = scale_file
compact_errs = []
for sc_val, gtk in ((1.0, 1), (1.25, 1), (1.5, 1), (1.75, 1), (2.0, 2)):
    with open(scale_file, "w") as f:
        json.dump({"scale": sc_val}, f)
    for sz, want in (("small", True), ("normal", False), ("large", False)):
        stored = json.loads(json.dumps(config.DEFAULTS))
        stored["size"] = sz
        eff = config.effective(stored, gtk_scale=gtk)
        got = solar.is_compact(eff)
        if got != want:
            compact_errs.append((sc_val, sz, eff.get("height"), eff.get("_scale_mult"), got, want))
check("compact class follows logical bar size across 1.0x/1.25x/1.5x/1.75x/2.0x scales",
      not compact_errs, compact_errs)

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
print("\n%d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
