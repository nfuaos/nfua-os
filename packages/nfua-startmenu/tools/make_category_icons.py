#!/usr/bin/env python3
"""Build the menu's icons from the user's NFUA sets: the All Programs category icons (icons/category/,
"Start Menu" set), the plain folder icon (icons/folder/, "Folder" set Classic / Esports, the Explorer's
folder_icons choice). The app icon nfua-startmenu has its own script: tools/make_app_icon.py.

    python3 tools/make_category_icons.py SET_FOLDER      copy the set in, then render the missing sizes
    python3 tools/make_category_icons.py --sets ROOT     the same for all three sets under ROOT (the
                                                         concepts folder: ROOT/Start Menu, ROOT/Folder)
    python3 tools/make_category_icons.py                 only render missing sizes from icons/category/svg/
    python3 tools/make_category_icons.py --list-sizes    the device pixel sizes the menu can ask for
    python3 tools/make_category_icons.py --check         write nothing; report any missing SVG / size file
                                                         (reads only this project's icons/category/, exit 1 if any)

SET_FOLDER is the set in the concept layout (<set>/svg/<name>.svg, <set>/png-full/<name>_<size>.png),
read only. For every icon name in CATEGORY_NAMES and colourway in COLOURWAYS:
  - the set's own PNGs are copied as they are (icons/category/<name>-<colourway>_<size>.png),
  - its SVG is copied to icons/category/svg/<name>-<colourway>.svg,
  - every other size the menu draws (SIZES) is rendered from that SVG at exactly that size with
    librsvg (GdkPixbuf), never by resizing another PNG. librsvg gives the set's own PNGs byte for byte
    (checked 2026-11-19 on all 22 icons at 7 sizes), so a rendered size looks like the set made it.
Office has no icon in the set: it is drawn by this script (OWN_SVG, both colourways), every size rendered.
"""
import os
import shutil
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, 'icons', 'category')
CATEGORY_NAMES = ('development', 'games', 'graphics', 'help', 'internet', 'multimedia', 'system',
                  'utilities', 'lost-and-found', 'nfua-administrative-tools', 'nfua-system', 'office')
# Office is drawn here (2026-11-20, the user: "redraw the rest and replace"): the set has no office icon.
# A document card with a 45 degree cut corner, a band with three small chart bars, a grid mark below;
# flat shapes on the set's 32 grid, every edge on an even coordinate (whole pixels at 16, 32, 48, 64),
# no strokes; the palettes are the set's own (multi: the Fluent-like hues, nfua: the NFUA blue / yellow).
OWN_PALETTE = {'multi': {'edge': '#69797e', 'card': '#fcfcfc', 'band': '#2b88d8', 'bar': '#fcfcfc',
                         'cell': '#9aa5b1', 'mark': '#ffb900'},
               'nfua': {'edge': '#94a3b8', 'card': '#fcfcfc', 'band': '#0078ff', 'bar': '#fcfcfc',
                        'cell': '#94a3b8', 'mark': '#ffd500'}}
OWN_SVG = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">
  <polygon points="6,2 20,2 26,8 26,30 6,30" fill="{edge}"/>
  <polygon points="8,4 19.17,4 24,8.83 24,28 8,28" fill="{card}"/>
  <rect x="8" y="8" width="16" height="10" fill="{band}"/>
  <rect x="10" y="14" width="2" height="2" fill="{bar}"/>
  <rect x="14" y="10" width="2" height="6" fill="{bar}"/>
  <rect x="18" y="12" width="2" height="4" fill="{bar}"/>
  <rect x="10" y="20" width="4" height="2" fill="{mark}"/>
  <rect x="16" y="20" width="6" height="2" fill="{cell}"/>
  <rect x="10" y="24" width="4" height="2" fill="{cell}"/>
  <rect x="16" y="24" width="6" height="2" fill="{cell}"/>
</svg>
'''
OWN = ('office',)
COLOURWAYS = ('nfua', 'multi')
SET_SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256)
DPRS = (1.0, 1.25, 1.5, 2.0)
FOLDER_DIR = os.path.join(HERE, 'icons', 'folder')
FOLDER_SETS = ('classic', 'esports')    # the Explorer's folder_icons values -> Folder/Classic, Folder/Esports
LOGICAL = range(16, 49)         # category icons are drawn at 18 (list), 18-32 (stretched rows), 16-48 (icon_size)


def qround(x):
    """Qt's qRound (half away from zero): the device size Qt asks a QIcon for."""
    return int(x + 0.5)


def sizes():
    return sorted({qround(n * d) for n in LOGICAL for d in DPRS} | set(SET_SIZES))


def render(svg, px, dst):
    import gi
    gi.require_version('GdkPixbuf', '2.0')
    from gi.repository import GdkPixbuf
    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(svg, px, px, False)
    if pb.get_width() != px or pb.get_height() != px:
        raise SystemExit('%s: rendered %dx%d, wanted %d' % (svg, pb.get_width(), pb.get_height(), px))
    pb.savev(dst, 'png', [], [])


def main(argv):
    if '--list-sizes' in argv:
        print(' '.join(map(str, sizes())))
        return 0
    if '--check' in argv:
        missing = ['folder/svg/folder-%s.svg' % fs for fs in FOLDER_SETS
                   if not os.path.isfile(os.path.join(FOLDER_DIR, 'svg', 'folder-%s.svg' % fs))]
        missing += ['folder/folder-%s_%d.png' % (fs, z) for fs in FOLDER_SETS for z in sizes()
                    if not os.path.isfile(os.path.join(FOLDER_DIR, 'folder-%s_%d.png' % (fs, z)))]
        missing += [os.path.join('svg', '%s-%s.svg' % (n, cw)) for n in CATEGORY_NAMES for cw in COLOURWAYS
                   if not os.path.isfile(os.path.join(OUT, 'svg', '%s-%s.svg' % (n, cw)))]
        missing += ['%s-%s_%d.png' % (n, cw, z) for n in CATEGORY_NAMES for cw in COLOURWAYS for z in sizes()
                    if not os.path.isfile(os.path.join(OUT, '%s-%s_%d.png' % (n, cw, z)))]
        print('missing %d: %s' % (len(missing), ' '.join(missing[:10])) if missing else
              'ok: %d icons x %d sizes, all sources in %s' % (len(CATEGORY_NAMES) * len(COLOURWAYS), len(sizes()), OUT))
        return 1 if missing else 0
    if '--sets' in argv:
        root = argv[argv.index('--sets') + 1]
        rc = main([os.path.join(root, 'Start Menu')])
        build_folders(os.path.join(root, 'Folder'))
        return rc
    src = argv[0] if argv else None
    os.makedirs(os.path.join(OUT, 'svg'), exist_ok=True)
    copied = rendered = 0
    for name in CATEGORY_NAMES:
        for cw in COLOURWAYS:
            n = '%s-%s' % (name, cw)
            svg = os.path.join(OUT, 'svg', n + '.svg')
            if name in OWN:             # drawn here: write the SVG, render every size from it
                with open(svg, 'w') as f:
                    f.write(OWN_SVG.format(**OWN_PALETTE[cw]))
                for z in sizes():
                    render(svg, z, os.path.join(OUT, '%s_%d.png' % (n, z)))
                    rendered += 1
                continue
            if src:
                shutil.copyfile(os.path.join(src, 'svg', n + '.svg'), svg)
                for z in SET_SIZES:
                    shutil.copyfile(os.path.join(src, 'png-full', '%s_%d.png' % (n, z)),
                                    os.path.join(OUT, '%s_%d.png' % (n, z)))
                    copied += 1
            if not os.path.isfile(svg):
                raise SystemExit('missing %s (give the set folder)' % svg)
            for z in sizes():
                dst = os.path.join(OUT, '%s_%d.png' % (n, z))
                if z in SET_SIZES and os.path.isfile(dst):
                    continue
                if src or not os.path.isfile(dst):
                    render(svg, z, dst)
                    rendered += 1
    print('copied %d, rendered %d, sizes %s' % (copied, rendered, ' '.join(map(str, sizes()))))
    return 0


def build_folders(src):
    """icons/folder/folder-<set>_<size>.png (+ svg/) from the Folder set: the set's own PNGs copied,
    every other size the menu draws rendered from the set's SVG at exactly that size."""
    os.makedirs(os.path.join(FOLDER_DIR, 'svg'), exist_ok=True)
    for fs in FOLDER_SETS:
        d = os.path.join(src, fs.capitalize())
        svg = os.path.join(FOLDER_DIR, 'svg', 'folder-%s.svg' % fs)
        shutil.copyfile(os.path.join(d, 'svg', 'folder.svg'), svg)
        for z in sizes():
            dst = os.path.join(FOLDER_DIR, 'folder-%s_%d.png' % (fs, z))
            own = os.path.join(d, 'png-full', 'folder_%d.png' % z)
            if os.path.isfile(own):
                shutil.copyfile(own, dst)
            else:
                render(svg, z, dst)
    print('folders: %s x %d sizes' % (' '.join(FOLDER_SETS), len(sizes())))


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
