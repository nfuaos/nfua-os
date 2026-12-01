"""The guidelines: what works best for each slot, and the "Icon pack guide" page for everyone
who makes a pack. Plain words, written for this shell; no picture is chosen here."""
import datetime
import html

from . import DISPLAY_NAME, catalog, picture

HOUSE_MARGIN = "about 1 px of empty edge at 16 px (about 6 %), the same on every side"


def kind_of(slot):
    if slot.id.endswith(".app"):
        return "app"
    if slot.tint:
        return "glyph"
    return "picture"


def guidelines(slot):
    """[(title, text)] for one slot."""
    sizes = slot.sizes
    dev = picture.device_sizes(sizes)
    small = min(sizes)
    out = [("Shows", slot.where or "-"),
           ("Drawn at", "%s px at 100 %%; %s px at 200 %%" % (", ".join(map(str, sizes)),
                                                            ", ".join(str(z * 2) for z in sizes))),
           ("Best format", "One SVG (sharp at every size). Else PNGs for each of %s px; at least one "
                           "of %d px so nothing is scaled up." % (", ".join(map(str, dev)), max(dev)))]
    if slot.tint:
        out.append(("Colour", "Recoloured at paint time to the text or accent colour of light and dark "
                              "mode: draw it in ONE colour on a transparent background (an SVG with "
                              "currentColor is best, in a svg-tintable folder of a set)."))
    elif kind_of(slot) == "app":
        out.append(("Colour", "Full colour. It sits on light and dark backgrounds (taskbar, Start menu, "
                              "title bars): check both; a thin darker edge keeps light shapes visible on white."))
    else:
        out.append(("Colour", "Drawn as it is (not recoloured): full colour allowed; it must read on light "
                              "and on dark."))
    out.append(("Shape", "Square canvas, transparent background, %s." % HOUSE_MARGIN))
    if small <= 20:
        out.append(("Small sizes", "At %d px every stroke is 1 or 2 whole pixels: keep it simple, align "
                                   "lines to the pixel grid, leave out fine detail." % small))
    return out


def plain_text(slot):
    return "\n".join("%s: %s" % kv for kv in guidelines(slot))


PACK_LAYOUT = """\
my-pack/
  nfua-icon-pack.json          the pack's list (below)
  icons/<slot id>/<name>.svg    one SVG per slot, or
  icons/<slot id>/<name>_16.png, <name>_32.png ...   a PNG per size, or a set layout:
  icons/<slot id>/svg/<name>.svg, svg-tintable/<name>.svg, png-full/<name>_<size>.png"""

PACK_JSON = """\
{"format": 1,
 "kind": "nfua-icon-pack",
 "name": "My icons",
 "author": "",
 "slots": {
   "calc.app":    {"icon": "icons/calc.app/calculator"},
   "symbol.back": {"icon": "icons/symbol.back/back", "tint": true}
 }}"""


def guide_html(cat, made=None):
    """The whole "Icon pack guide" as one HTML page (light and dark), every slot listed."""
    e = html.escape
    made = made or datetime.date.today().isoformat()
    rows = []
    for key, title, srcs in cat.areas():
        rows.append('<h2 id="%s">%s</h2>' % (e(key), e(title)))
        for src in srcs:
            slots = [cat.get(sid) for sid in src.manifest.order if cat.get(sid) is not None]
            if not slots:
                continue
            rows.append("<h3>%s <small>(%d)</small></h3>" % (e(src.title), len(slots)))
            rows.append("<table><tr><th>Slot</th><th>Where it shows</th><th>Sizes (100 %)</th>"
                        "<th>200 %</th><th>Colour</th></tr>")
            for s in slots:
                rows.append("<tr><td><code>%s</code></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                    e(s.id), e(s.where), ", ".join(map(str, s.sizes)), ", ".join(str(z * 2) for z in s.sizes),
                    "one colour, recoloured" if s.tint else "full colour"))
            rows.append("</table>")
    counts = cat.counts()
    return """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Icon pack guide</title>
<style>
:root { --bg:#ffffff; --fg:#1b1b1b; --dim:#5d5d5d; --line:#d9d9d9; --code:#f3f3f3; }
@media (prefers-color-scheme: dark) { :root { --bg:#1f1f1f; --fg:#f0f0f0; --dim:#b4b4b4; --line:#3d3d3d; --code:#2b2b2b; } }
body { background:var(--bg); color:var(--fg); font-family:sans-serif; margin:0 auto; max-width:1100px; padding:16px; line-height:1.45; }
h1 { margin-bottom:0; } .dim, small { color:var(--dim); }
table { border-collapse:collapse; width:100%%; margin:6px 0 18px; font-size:14px; }
th, td { border-bottom:1px solid var(--line); text-align:left; padding:4px 8px; vertical-align:top; }
code, pre { background:var(--code); padding:1px 4px; border-radius:3px; }
pre { padding:8px; overflow-x:auto; }
td:nth-child(2) { width:45%%; }
</style></head><body>
<h1>Icon pack guide</h1>
<p class="dim">Made by %(app)s on %(made)s: %(slots)d icon places in %(manifests)d lists.</p>
<h2>What every icon needs</h2>
<ul>
<li><b>Format.</b> One SVG per icon is best: it stays sharp at every size and scale. PNG works too:
make one per size the place draws (both the 100 %% and the 200 %% size), or at least one as large as the
largest size, so nothing is scaled up.</li>
<li><b>Canvas.</b> Square, transparent background, %(margin)s.</li>
<li><b>Recoloured places</b> (marked "one colour" below) take the text or accent colour of light and dark
mode at paint time: draw them in a single colour. An SVG with <code>currentColor</code> in a
<code>svg-tintable</code> folder is best.</li>
<li><b>Full-colour places</b> are drawn as they are: check them on white and on a dark background.</li>
<li><b>Small sizes</b> (16 and 20 px): whole-pixel strokes, simple shapes, no fine detail.</li>
<li>The screen scale is 100 %% or 200 %%: every size below is drawn twice as large at 200 %%.</li>
</ul>
<h2>Making a pack</h2>
<pre>%(layout)s</pre>
<p>The list names, for each slot id, the icon in the pack (a file, or a folder plus a name; the size is
picked when drawing). <code>"tint"</code> is optional: <code>false</code> keeps a colour picture on a place that
is normally recoloured.</p>
<pre>%(json)s</pre>
<p>A pack is a folder or a .zip of that folder. Import it in %(app)s (Icons, Import pack): it shows every
icon with its warnings before anything is saved, and one click puts the previous icons back.</p>
<h2>Every icon place</h2>
%(rows)s
</body></html>
""" % {"app": e(DISPLAY_NAME), "made": e(made), "slots": counts["slots"], "manifests": counts["manifests"],
       "margin": e(HOUSE_MARGIN), "layout": e(PACK_LAYOUT), "json": e(PACK_JSON), "rows": "\n".join(rows)}


def write_guide(cat, path):
    from nfua_common import config
    config.atomic_write(path, guide_html(cat))
    return path


def area_title(key):
    return catalog.AREA_TITLE.get(key, key)
