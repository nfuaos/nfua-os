#!/usr/bin/env python3
"""Show accent colour on the taskbar: the colours accent.py works out, checked by contrast (WCAG ratio)
over a range of accents from very dark to very light, in the dark and the light look; and that the
generated sheet only renames colours no other taskbar window uses (style.css / style-light.css read
here: every rule naming them is a rule of the bar). No display, no GTK.
Last line: "N checks, M failed"."""
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import accent  # noqa: E402

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, ("   [%s]" % (detail,)) if detail and not ok else ""), flush=True)


ACCENTS = ["#0078d7", "#62a0ea", "#ffffff", "#f0f0f0", "#ffff00", "#fff100", "#00ffff", "#7fff00", "#ff8c00",
           "#e81123", "#800000", "#744da9", "#00cc6a", "#2d7d9a", "#101010", "#000000", "#000080", "#333333",
           "#808080", "#ff00ff", "#c0c0c0", "#1e1e1e", "#4cc2ff", "#ffd400"]
P = accent.parse
bad = {k: [] for k in ("text", "active", "running", "edge", "kind", "apart")}
for a in ACCENTS:
    for light in (False, True):
        p = accent.palette(a, light)
        st = accent.state_colours(p)
        tiles = {k: v for k, v in st.items() if k != "search_bg"}
        tag = "%s %s" % (a, "light" if light else "dark")
        ink, bar = P(p["ink"]), P(p["bar"])
        t = min(accent.contrast(ink, c) for c in st.values())
        if t < 4.5:
            bad["text"].append("%s %.2f" % (tag, t))
        act = min(accent.contrast(P(p["active_line"]), c) for c in tiles.values())
        if act < 4.5:
            bad["active"].append("%s %.2f" % (tag, act))
        run = min(accent.contrast(P(p["running_line"]), c) for c in tiles.values())
        if run < 3.0:
            bad["running"].append("%s %.2f" % (tag, run))
        e = accent.contrast(P(p["edge"]), bar)
        if not (1.3 <= e <= 2.2):
            bad["edge"].append("%s %.2f" % (tag, e))
        dark_bar = accent.luminance(bar) < 0.179           # the white / black crossover of WCAG contrast
        if p["overlay_kind"] != ("white" if dark_bar else "black"):
            bad["kind"].append("%s %s on %s" % (tag, p["overlay_kind"], p["bar"]))
        if P(p["active_line"]) == P(p["running_line"]):
            bad["apart"].append(tag)
check("text and glyphs (the look's ink) >= 4.5:1 against the bar and every hover / pressed / running / "
      "active colour, %d accents x 2 looks" % len(ACCENTS), not bad["text"], bad["text"])
check("the active app's underline / pill >= 4.5:1 against everything it sits on", not bad["active"], bad["active"])
check("a running app's underline / pill >= 3:1 against everything it sits on", not bad["running"], bad["running"])
check("the top-edge hairline is subtle: 1.3 .. 2.2 against the bar", not bad["edge"], bad["edge"])
check("overlays are white on a dark bar and black on a light one", not bad["kind"], bad["kind"])
check("the active and the running line differ", not bad["apart"], bad["apart"])
for a in ("#ffffff", "#ffff00", "#000000", "#101010"):
    for light in (False, True):
        p = accent.palette(a, light)
        check("%s, %s look: a usable bar %s (ink %s, %.1f:1)" % (a, "light" if light else "dark", p["bar"], p["ink"],
              accent.contrast(P(p["ink"]), P(p["bar"]))), accent.contrast(P(p["ink"]), P(p["bar"])) >= 4.5)
p = accent.palette("#0078d7", False)
check("the default accent's bar in the dark look is a dark blue tint (%s)" % p["bar"],
      P(p["bar"])[2] > P(p["bar"])[0] and accent.luminance(P(p["bar"])) < 0.08, p)
check("the hairline is tinted by the accent (blue over red), not a grey",
      P(p["edge"])[2] - P(p["edge"])[0] >= 20, p["edge"])
check("a broken accent value falls back to the default", accent.palette("nonsense", False) == accent.palette(None, False))
rules = accent.css_rules(p)
check("hover, pressed, running and active tiles are translucent overlays (alpha(...)), never opaque fills",
      all("alpha(#ffffff" in r for r in rules if r.split()[1] in
          ("hover_bg", "press_bg", "run_bg", "run_hover", "run_press", "active_bg", "active_hover", "active_press",
           "w11_hover", "w11_press", "w11_active")), rules)
check("... and black ones on a light bar", all("alpha(#000000" in r for r in accent.css_rules(accent.palette("#0078d7", True))
                                               if r.split()[1] in ("hover_bg", "w11_hover", "active_bg")))

# ---------------------------------------------------------------- only bar-only names are renamed
names = sorted({r.split()[1] for r in rules})


def css_rules_of(path):
    text = re.sub(r"/\*.*?\*/", "", open(path, encoding="utf-8").read(), flags=re.S)
    out = []
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", text):
        sel, body = m.group(1).strip(), m.group(2)
        sel = "\n".join(ln for ln in sel.split("\n") if not ln.strip().startswith("@define-color")).strip()
        out.append((sel, body))
    return out


leak = []
for path in (os.path.join(ROOT, "style.css"), os.path.join(ROOT, "style-light.css")):
    for sel, body in css_rules_of(path):
        used = [n for n in names if re.search(r"@%s\b" % n, body)]
        if used and not all(s.strip().startswith(".bar") for s in sel.split(",")):
            leak.append("%s: %s uses %s" % (os.path.basename(path), sel[:60], used))
for path in [os.path.join(ROOT, f) for f in os.listdir(ROOT) if f.endswith(".py") and f != "accent.py"]:
    src = open(path, encoding="utf-8").read()
    for n in names:
        for m in re.finditer(r"@%s\b" % n, src):
            line = src[src.rfind("\n", 0, m.start()) + 1:src.find("\n", m.start())]
            if "bar_edge" not in n and "glow" not in os.path.basename(path):
                leak.append("%s: %s" % (os.path.basename(path), line.strip()[:80]))
check("the accent sheet renames only colours used by the bar's own rules (%s)" % ", ".join(names), not leak, leak)
check("active_line, mid_line, accent, popup / flyout colours are left alone (flyouts, menus, the mixer use them)",
      not {"active_line", "mid_line", "accent", "accent_fill", "popup_bg", "flyout_bg", "text", "glyph"} & set(names), names)

failed = [n for n, ok in results if not ok]
print("\n%d checks, %d failed" % (len(results), len(failed)))
for n in failed:
    print("  FAILED:", n)
sys.exit(1 if failed else 0)
