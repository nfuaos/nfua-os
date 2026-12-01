# nfua-cursors (NFUA Cursors)

The default mouse-cursor theme of NFUA OS: the familiar classic look (a white arrow with a crisp
black outline) and a **Dark** twin (a black arrow with a white outline). Original drawings, free
for anything: the art is CC0 1.0, the code The Unlicense (see `LICENSE`, `PROVENANCE.md`).

Two themes come out of the build:

| Folder | Name | Look |
|---|---|---|
| `NFUA-Cursors` | NFUA Cursors | white arrow, black outline |
| `NFUA-Cursors-Dark` | NFUA Cursors Dark | black arrow, white outline |

Each holds 23 shapes at 24, 30, 32, 36, 40, 42, 48, 56, 64, 72 and 96 px (outlines of 1 whole
pixel up to 42 px, 2 from 48 to 72, 3 at 96; straight edges on the pixel grid at every size)
and 101 more names as links, so Qt, GTK, Chromium, Firefox and old X programs all find what
they ask for. Every size is drawn at that size from the sources, never scaled from another one:
the shell's sign-in asks for 32 x the scale snapped to a size the theme really has (24 / 32 /
40 / 48 / 56 / 64 at 75 ... 200 %), so the cursor is crisp at every scale step (2026-11-26: 30,
36, 40, 42 and 56 added; before, libXcursor resized the nearest picture at 125 / 150 / 175 %).

The busy cursors (`wait`, and the arrow with a small one: `progress`) come in two styles:

- **grid** (default): the NFUA 3 x 3 squares. The centre square stays in the accent colour; a
  short comet of lit squares (bright, dimmer, a faint tint) goes round the eight outer squares
  clockwise from the top centre, one round in 24 frames of 40 ms (0.96 s), fading smoothly from
  square to square. Every square is a whole number of pixels at every size, all the same size.
- **ring**: a turning ring with an accent head and a fading tail, same timing.

The accent is `#0078d7` by default (`--accent`), the style `grid` (`--busy-style ring`).

## Shapes and names

| Shape | Also answers to |
|---|---|
| `default` (arrow) | left_ptr, arrow, top_left_arrow, left_arrow, X_cursor, dnd-move |
| `pointer` (pointing hand) | hand, hand1, hand2, pointing_hand, 2 hash names |
| `text` | xterm, ibeam |
| `vertical-text` | |
| `wait` (busy squares or ring, animated) | watch, 1 hash name |
| `progress` (arrow + small busy squares or ring, animated) | left_ptr_watch, half-busy, 3 hash names |
| `help` (arrow + question mark) | question_arrow, whats_this, left_ptr_help, 2 hash names |
| `crosshair` | cross, tcross, cross_reverse, diamond_cross |
| `move` (four arrows) | fleur, all-scroll, size_all, all-resize, 2 hash names |
| `not-allowed` | crossed_circle, no-drop, forbidden, circle, dnd-none, dnd-no-drop, 1 hash name |
| `grab` (open hand) | openhand, 2 hash names |
| `grabbing` (closed hand) | closedhand, 1 hash name |
| `copy` (arrow + plus box) | dnd-copy, 3 hash names |
| `alias` (arrow + link box) | link, dnd-link, 3 hash names |
| `context-menu` (arrow + menu box) | dnd-ask |
| `cell` (thick plus) | plus |
| `zoom-in`, `zoom-out` | zoom_in, zoom_out |
| `ew-resize` | col-resize, sb_h_double_arrow, h_double_arrow, size_hor, split_h, e-resize, w-resize, left_side, right_side, 3 hash names |
| `ns-resize` | row-resize, sb_v_double_arrow, v_double_arrow, size_ver, split_v, n-resize, s-resize, top_side, bottom_side, 3 hash names |
| `nwse-resize` (`\`) | bd_double_arrow, size_fdiag, nw-resize, se-resize, top_left_corner, bottom_right_corner, 2 hash names |
| `nesw-resize` (`/`) | fd_double_arrow, size_bdiag, ne-resize, sw-resize, top_right_corner, bottom_left_corner, 2 hash names |
| `pencil` | |

The full list (with every hash name) is `cursors.json`. Window edges and corners use the double
arrows, like the classic desktop. `bd_double_arrow` is the backslash diagonal and
`fd_double_arrow` the forward-slash one, the way GTK and the X themes read these old names.

## Build

```
python3 build.py                       # both themes + preview sheet into build/
python3 build.py --accent '#e81123'    # another accent for the busy cursors
python3 build.py --busy-style ring     # the ring instead of the 3 x 3 squares
python3 build.py --variant dark --sizes 24,48 --writer python --no-preview --out /tmp/x
python3 tools/draw.py                  # redraw the SVG sources from their geometry
```

Needs Python 3 with PyGObject + GdkPixbuf 2 and its SVG loader (librsvg). `xcursorgen` writes
the Xcursor files when installed (`--writer auto`), otherwise build.py writes the format itself
(`--writer python`; both give the same files). Pillow is only needed for the preview sheet
(`build/preview/nfua-cursors-preview.png`: every shape at 32 / 48 / 96 px on light and dark, the
hot spot marked, every animation frame; `build/preview/nfua-cursors-busy.png`: both busy styles
side by side and every frame; `nfua-cursors-busy.gif` and `nfua-cursors-busy-apng.png`: the
motion of both styles, both themes, on light and dark).

### How the pictures are made

- `tools/draw.py` holds the drawings as coordinates on a 24-unit grid and writes
  `artwork/light/*.svg` and `artwork/dark/*.svg` (the same drawing, the two colours swapped). The SVGs
  open in any viewer as they are. The busy cursors have one source per style
  (`wait-grid.svg`, `wait-ring.svg`, `progress-grid.svg`, `progress-ring.svg`).
- Each figure is painted twice: a silhouette in the outline colour (the shape grown by the
  outline width) and the body in the fill colour on top. Parts drawn one unit apart (fingers)
  show a dark line between them.
- `build.py` scales the grid to each size, moves straight edges onto whole pixels, sets the
  outline to a whole number of pixels (`cursors.json` "outline"), renders with librsvg, finds
  the hot spot (the arrow's tip, the finger's tip, the pencil's point, or a point of the grid)
  and writes Xcursor files plus the alias links. A corner between two slanted edges can be
  marked `data-meet` (the arrow's tail meets the shoulder there): it is not rounded itself but
  put where its two edges cross after the other corners were rounded, so both keep their slope. A 3 x 3 busy grid is laid out per size as a
  whole (equal squares, equal gaps); its squares are lit frame by frame from the comet's
  values in the source (`data-trail`, `data-lead`).
- The four resize arrows sit in a `sym` group (`data-cx`, `data-cy`, `data-stem`): the stem
  gets round(stem x scale) whole pixels (1 / 1 / 2 / 3 / 3 / 4 at 24 / 32 / 48 / 64 / 72 / 96 px;
  1 at 30, 2 at 36 to 56),
  the centre goes onto the middle of a pixel when that is odd and onto a pixel corner when even,
  and every other point onto a whole pixel the same distance either side. Plain rounding would
  leave one side a pixel wider at 32 / 64 / 72 px; this way each arrow is exactly symmetric
  about its hot spot at every size. (Thinned on 2026-11-19 at the owner's request: stem 1 unit,
  heads 5 units across, were 2 and 8; the outline is unchanged.)
- The pointing hand's index finger is 2.25 units wide (3 in the first drawing; slimmer on
  2026-11-20 at the owner's request): 2 / 3 / 5 / 6 / 7 / 9 body pixels at 24 / 32 / 48 / 64 /
  72 / 96 px, a little wider than the folded fingers (2 units). It narrows from the left: its
  right edge stays one unit from the folded fingers, so the dark line between them is as before,
  and the top of its tip stays on the same row, so the hot spot keeps its row and sits in the
  middle of the narrower tip. The open and closed hands have no finger of their own like it and
  are unchanged.
- The fingers of the hands are laid out per size as a row (`data-row` on the folded fingers
  and the palm): from the index finger's right edge (the pointing hand) or the first finger's
  left edge (open and closed hands), each finger round(2 x k) pixels and each dark line
  between them the same whole number of pixels (round(3 x k) minus the finger), and the palm's
  right edge under the last finger. At 24 / 32 / 48 / 64 / 72 / 96 px that is exactly where
  snapping each finger on its own put them (those pictures did not change); at 30 px that ran
  two fingers together and at 36 / 42 px left uneven lines.
- The arrow's tail end is a `data-keep` corner: snapped like any other, except at a size where
  that would turn the tail's right edge off its slope (36 px): there it is placed where the
  edge at its drawn slope meets the next one, so both tail edges stay parallel. No other size
  changed.
- The text beams (`text`, `vertical-text`) are one solid stroke in the outline colour (black in
  the light theme, white in the dark one) with a thin rim of the fill colour (`data-rim`: 1 px,
  2 at 96), so they read on white and on black; until 2026-11-20 they were a white beam with an
  outline, which the owner found too wide. Stem and serifs 0.75 units thick (1 / 1 / 2 / 2 / 2 /
  3 px, the outline's weight), serifs 5 / 7 / 10 / 12 / 14 / 19 px across (were 7 / 9 / 14 / 17 /
  19 / 26 with the outline). The ink is 15 / 19 / 30 / 40 / 44 / 59 px tall, about 85 % of the
  first thin beam (17 / 23 / 36 / 46 / 52 / 71), made shorter the same day because the owner found
  it a bit too tall; stem, serifs and hot spot (the middle) did not change. It is a stroke in a `sym` group: the build puts its centre
  line a whole number of pixels from the centre, so it is exactly symmetric about its hot spot
  (unchanged) and the serifs are exactly as thick as the stem at every size.

## Install

Where cursor themes must be: libXcursor (which X, GTK and Qt use to load cursors) searches
`~/.icons`, `/usr/share/icons` and `/usr/share/pixmaps` (its built-in path on Kubuntu 26.04;
`XCURSOR_PATH` overrides it). It does **not** search `~/.local/share/icons`, and a theme it
cannot find falls back silently to the default cursors.

- **System install** (the package `nfua-cursors` of NFUA OS): `python3 install.py --system
  --destdir DIR` builds both themes from the sources at package time (into a scratch folder inside
  DIR, cursors.json's own accent / busy style / sizes, the Python Xcursor writer) and stages them as
  `DIR/usr/share/icons/NFUA-Cursors*` (index.theme, LICENSE, cursors/ with the relative alias
  links). That folder is on libXcursor's path; nothing else is needed, and nothing is written outside
  DIR (no home folder, no build/ in the repo). The package description is `packaging/package.toml`
  (architecture all, no dependencies). The pointer theme in use is the NFUA session's default
  (nfua-session's xsettings: NFUA-Cursors), not this package's business.
- **User install** (`install.py`): the themes go to `~/.local/share/icons/<theme>` (where icon
  pickers look) and a relative link `~/.icons/<theme>` -> `../.local/share/icons/<theme>` puts
  each one on libXcursor's path.

```
python3 install.py            # both themes + the ~/.icons links (builds first if needed)
python3 install.py --status   # also says when a theme is not on the cursor path or OUTDATED
python3 install.py --undo     # removes exactly what it installed
```

`build.py` stamps `build-info.json` with a hash of everything a build is made from
(`cursors.json`, `build.py`, `LICENSE`, `artwork/`). `install.py` builds again first, with the same
accent and busy style (and the same sizes only when they were chosen with `--sizes`; a build of
cursors.json's list follows the list), when `build/` is missing a theme, is a partial build (`--only`,
one variant) or was built from other sources: after a `git pull` or fast-forward, plain
`python3 install.py` installs the new pictures. `--status` says OUTDATED (exit 1) when `build/`
is older than the sources or an installed picture is not the built one.

An existing `~/.icons/<theme>` that is a link to our folder (made by hand) is taken over: it is
replaced by the relative link and `--undo` removes it. Anything else of that name (a folder, a
link elsewhere) is left alone and reported. `--undo` removes `~/.icons` itself only when the
install made it and it is empty again.

It does **not** switch the cursor theme in use: no xsettings, no `~/.icons/default`, no X
resources. Choosing a theme is the job of Settings (Mouse).

## Tests

Only through the shell's test runner: `nfua-shell --test cursors --tree <apps>/nfua-cursors-dev --wait`
(`tests/all.sh`). It builds into its own folder and checks the sources, every name and alias,
the Xcursor headers, sizes, hot spots and frames, crisp outlines, both variants, both busy
styles (equal whole-pixel squares in every frame and size, the comet's order, the ring's turn),
the accent option, an outdated build/ (rebuilt by the install, flagged by --status), the resize arrows (symmetric about the hot spot, stem and head widths per
size), the pointing hand (finger width, its right edge, the folded fingers, the hot spot on the tip), the text beams (solid, crisp, symmetric, thickness, height), libXcursor lookups of every name, real X cursors on a private hidden screen (:100 and
up), install / status / undo in a throwaway home (with the cursors found through libXcursor's own
search path, the way X programs find them, compared pixel for pixel with the build), and that the real cursor settings did not
change (fingerprint before and after; the other themes in `~/.icons` are only looked at by
lstat, never listed inside or read). `tests/system_stage.py`: the package stage with a fresh HOME
and a clean environment (as the ISO pipeline runs it; the library's layout lint; nothing outside
DIR; the real /usr, /etc and home install folders unchanged), the staged themes byte for byte equal
to a build of the sources with every alias link relative and resolving, and the user install of
this tree giving the same files, links, output and record as the commit before the package stage
(5480d8a, needs git).

## Licences
Code (`build.py`, `install.py`, `tools/`, `tests/`): The Unlicense (`LICENSE`). The drawings
(`artwork/`, and the cursors built from them): CC0 1.0, see `PROVENANCE.md`. The sources were in
`src/` until 2026-11-27; they moved to `artwork/` so the release licence check of the NFUA OS image
(`nfua-shell --brand-check --release`, `--copyright`) classes them as NFUA art. The pictures did not
change (same build, byte for byte); `install.py --status` says OUTDATED once after the move (the
source stamp hashes the file names) and plain `python3 install.py` installs the same files again.

## Layout

```
cursors.json        shapes, hot spots, frames, aliases, sizes, outline widths, accent
artwork/light, artwork/dark  the SVG sources (written by tools/draw.py; NFUA art, CC0)
tools/draw.py       the drawings (geometry) -> SVG
tools/preview.py    the preview sheets (+ busy animations)
tools/compare.py    before / after sheet of shapes against an earlier commit (--sizes, --zoom)
build.py            SVG -> pictures -> Xcursor themes
install.py          user-space install / status / undo; --system --destdir: the package stage
packaging/          package.toml: the package description for the NFUA OS image (nfua-cursors)
tests/              the suite (harness only)
```
