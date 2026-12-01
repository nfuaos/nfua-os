#!/usr/bin/env python3
"""Build the app icon nfua-startmenu (icons/app/) from the picture the user chose (2026-11-20).

    python3 tools/make_app_icon.py [PICTURE]     rebuild icons/app/ (default PICTURE: the source in icons/app/SOURCE,
                                                 found in an icon source root, e.g. NFUA_ASSETS_DIR=<folder of the sets>)
    python3 tools/make_app_icon.py --check       write nothing; exit 1 if a size file or the SVG is missing

The picture is used as given: a dark square tile with a 3x3 grid of cells (the centre cell lighter).
Its geometry (margins, cells, gaps) and its three colours are measured from the file, nothing is assumed:
  - 64 px and up: the picture downscaled (area average),
  - 16-48 px: rebuilt pixel-snapped from the measured geometry: every cell edge on a whole pixel,
    cell and gap sizes as close to the picture's proportions as whole pixels allow, the grid centred
    (when the leftover is odd the extra pixel goes right / bottom),
  - nfua-startmenu.svg: a vector of the same geometry and colours.
icons/app/SOURCE records the picture's source name and sha256; a different file is refused (exit 2).
"""
import hashlib
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, 'icons', 'app')
NAME = 'nfua-startmenu'
SNAPPED = (16, 20, 24, 32, 40, 48)
SCALED = (64, 96, 128, 192, 256)
SIZES = SNAPPED + SCALED


def source_roots():
    """Where a relative source is looked up: the library's icon source roots ($NFUA_ASSETS_DIR, a ':' list,
    first; then the shipped assets folders), as for every slot of assets/slots.json."""
    try:
        sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.path.join(os.path.dirname(HERE), 'nfua-common'))
        from nfua_common import assets
        return assets.source_roots()
    except Exception:
        return [p for p in (os.environ.get('NFUA_ASSETS_DIR') or '').split(os.pathsep) if p]


def source():
    """(path, sha256) from icons/app/SOURCE. The source is a name inside an icon source root (no home
    path in the repo); the path is the first root that has it, else the name itself. An old
    `path:` line (a full path) still works."""
    vals = {}
    with open(os.path.join(OUT, 'SOURCE'), encoding='utf-8') as f:
        for line in f:
            if ':' in line and not line.startswith('#'):
                k, v = line.split(':', 1)
                vals[k.strip()] = v.strip()
    name = os.path.expanduser(vals.get('source') or vals['path'])
    if not os.path.isabs(name):
        name = next((os.path.join(r, name) for r in source_roots() if os.path.isfile(os.path.join(r, name))), name)
    return name, vals['sha256']


def runs(line, bg):
    """[(start, end, colour)] of the non-background runs along a line of pixels."""
    out, start, cur = [], None, None
    for i, c in enumerate(list(line) + [bg]):
        if c != cur:
            if cur is not None and cur != bg:
                out.append((start, i - 1, cur))
            start, cur = i, c
    return out


def measure(im):
    """Geometry and colours of the tile: {'size', 'bg', 'cell', 'centre', 'xs': [(a, b)] * 3, 'ys': ...}."""
    w, h = im.size
    px = im.load()
    bg = px[0, 0]
    mid = runs((px[x, h // 2] for x in range(w)), bg)
    col = runs((px[w // 2, y] for y in range(h)), bg)
    if len(mid) != 3 or len(col) != 3 or w != h:
        raise SystemExit('not a square 3x3 tile: rows %r cols %r' % (mid, col))
    edge = runs((px[x, col[0][0] + 1] for x in range(w)), bg)       # the top row of cells
    return {'size': w, 'bg': bg, 'cell': edge[0][2], 'centre': mid[1][2],
            'xs': [(a, b + 1) for a, b, _ in mid], 'ys': [(a, b + 1) for a, b, _ in col]}


def hexc(c):
    return '#%02x%02x%02x' % tuple(c[:3])


def snap(g, n):
    """Whole-pixel layout for N px: (cell, gap, margin_before) closest to the measured proportions."""
    s = g['size']
    cell = sum(b - a for a, b in g['xs']) / 3 / s * n
    gap = ((g['xs'][1][0] - g['xs'][0][1]) + (g['xs'][2][0] - g['xs'][1][1])) / 2 / s * n
    best = None
    for c in range(max(1, int(cell) - 1), int(cell) + 3):
        for p in range(1, max(2, int(gap) + 3)):
            grid = 3 * c + 2 * p
            if grid > n - 2:
                continue
            lead = (n - grid) // 2
            err = (abs(c - cell) * 3 + abs(p - gap) * 2 + abs(grid - (3 * cell + 2 * gap))
                   + (0.5 if (n - grid) % 2 else 0))
            if best is None or err < best[0]:
                best = (err, c, p, lead)
    return best[1:]


def svg_text(g):
    s = g['size']
    rects = ['  <rect width="%d" height="%d" fill="%s"/>' % (s, s, hexc(g['bg']))]
    for j, (y0, y1) in enumerate(g['ys']):
        for i, (x0, x1) in enumerate(g['xs']):
            fill = g['centre'] if (i, j) == (1, 1) else g['cell']
            rects.append('  <rect x="%d" y="%d" width="%d" height="%d" fill="%s"/>' % (x0, y0, x1 - x0, y1 - y0, hexc(fill)))
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d">\n%s\n</svg>\n'
            % (s, s, s, s, '\n'.join(rects)))


def build(path):
    from PIL import Image
    want = source()[1]
    got = hashlib.sha256(open(path, 'rb').read()).hexdigest()
    if got != want:
        print('%s: sha256 %s, SOURCE says %s (update SOURCE when the user picks another picture)' % (path, got, want))
        return 2
    im = Image.open(path).convert('RGB')
    g = measure(im)
    os.makedirs(OUT, exist_ok=True)
    for n in SCALED:
        im.resize((n, n), Image.Resampling.BOX).save(os.path.join(OUT, '%s_%d.png' % (NAME, n)))
    for n in SNAPPED:
        c, p, lead = snap(g, n)
        t = Image.new('RGB', (n, n), g['bg'])
        for j in range(3):
            for i in range(3):
                x, y = lead + i * (c + p), lead + j * (c + p)
                t.paste(g['centre'] if (i, j) == (1, 1) else g['cell'], (x, y, x + c, y + c))
        t.save(os.path.join(OUT, '%s_%d.png' % (NAME, n)))
    with open(os.path.join(OUT, NAME + '.svg'), 'w') as f:
        f.write(svg_text(g))
    print('built %s: %s; colours bg %s cell %s centre %s; snapped %s'
          % (NAME, ' '.join(map(str, SIZES)), hexc(g['bg']), hexc(g['cell']), hexc(g['centre']),
             ', '.join('%d: cell %d gap %d margin %d' % ((n,) + snap(g, n)) for n in SNAPPED)))
    return 0


def main(argv):
    if '--check' in argv:
        miss = [f for f in ['%s_%d.png' % (NAME, n) for n in SIZES] + [NAME + '.svg', 'SOURCE']
                if not os.path.isfile(os.path.join(OUT, f))]
        print('missing: ' + ' '.join(miss) if miss else 'ok: %s, %d sizes + svg' % (NAME, len(SIZES)))
        return 1 if miss else 0
    return build(argv[0] if argv else source()[0])


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
