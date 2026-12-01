# Paint (picture editor built around lossless cropping)

A minimalist picture editor for this Xfce/X11 desktop: PyQt6, the dark / light look of the
shell, hard-pixel text at 200 % (Notepad's crisp-text approach, the interface font comes from
the library's `ui` role), our own line icons; generic UI symbols (undo, zoom, tick, cross,
swap) are the library's shared slots `symbol.*` and the app icon is the slot `paint.app`
(`assets/slots.json`); the user assigns the pictures, until then the library's free
stand-ins are drawn.

    nfua-paint [picture]     (install.py no longer creates the old `win10paint` / `paint` links; existing ones are left alone)
    nfua-paint --clipboard        start with the picture on the clipboard
    nfua-paint --crop picture     open straight in the crop tool

Layout: tool box on the left in two columns with a small options box
under it (line widths, shape fill style, text sizes, fill tolerance, blur strength), the
colour box along the bottom (colour 1 over colour 2, then 28 colours in 2 rows: left
click = colour 1, right click = colour 2, double-click = edit that swatch, kept in the
settings), the active tool's exact settings in the strip at the top (Photoshop-like: crop
W/H/X/Y, aspect, sizes), next to undo / redo / rotate / resize.

Start menu: All Programs → Graphics → Paint.  "Open with" lists it for pictures; it is
never the default viewer (Photo Viewer is): `install.py` checks that no default changed.

## Finish a screenshot edit: Ctrl+Enter

**Ctrl+Enter** (File › Save, copy and close) applies whatever is pending (crop rectangle,
text, floating piece), saves (the file's own format; a picture without a file, e.g. from
`paint --clipboard`, goes to `~/Desktop/Screenshots/Paint_YYYYMMDD_HHMMSS.png`; an
unchanged file is not rewritten), copies the picture **and** the file URL to the
clipboard, shows "Saved and copied" and closes.  **Ctrl+Shift+Enter** does the same and
stays open; **Ctrl+Shift+C** copies the picture only.  While typing text, Ctrl+Enter
first places the text.

The clipboard survives closing Paint: if Paint still owns the clipboard when its last
window closes, the process stays alive without windows (like Snip) and serves the picture
+ URL until something else is copied (at most 12 h), then exits.  It is not left to the
clipboard-history daemon, which records the copy but restores an item that carries a file URL
as the file only, without the picture data.

## Cropping

| | |
|---|---|
| Start | `C`, the crop button, Image › Crop.  Starts from the selection if there is one, else the whole picture |
| Resize | drag any of the 8 handles, or anywhere along an edge; Shift keeps the proportions, Alt resizes around the centre |
| Move / new | drag inside / drag outside (while the crop is still the whole picture, dragging inside draws the new crop) |
| While dragging | the outside is darkened, rule-of-thirds grid, live `W × H px` (and ratio) under the frame |
| Snapping | edges snap (8 screen px) to the picture borders, the auto-crop bounds and straight content edges found in the picture (window borders in screenshots); a cyan guide shows the snap.  Ctrl = no snapping for that drag; "Snap" box turns it off |
| Keyboard | arrows move 1 px, Shift+arrows 10 px; Alt+arrows move the active edge (the last one dragged, shown light blue; Tab / Shift+Tab picks another handle); Enter or double-click applies; Esc leaves |
| Aspect | Free, Original, 1:1, 4:3, 3:2, 16:9, 9:16, Custom (`5:4`, `21x9`, `1.85`); ⇄ swaps portrait/landscape (in Free it turns the rectangle) |
| Exact numbers | W, H, X, Y fields; with an aspect the other size follows |
| Auto-crop | button (fits the rectangle, Enter crops) or Ctrl+Shift+T (crops at once): trims near-uniform borders, e.g. black bars.  Each side's border colour comes from its full outer line; tolerance in % of the channel range (8 % default) |
| Undo | while cropping Ctrl+Z / Ctrl+Y step through rectangle changes; the crop itself is one undo step |
| Zoom | wheel around the pointer, one clean step per notch (… 1/4, 1/3, 1/2, 100 %, 200 %, 300 % …: 100 % is never skipped and every picture pixel covers the same number of screen pixels); imwheel's 3-events-per-notch bursts (`~/.imwheelrc`) count as one notch: wheel events within 40 ms of the last zoom step are ignored (`WHEEL_BURST_MS` in canvas.py); fit picks the largest clean step that fits; Space+drag / middle drag / scroll bars pan; handles stay on exact pixel edges at any zoom |

Applying copies the pixels (`QImage.copy`), no resampling, any format (16-bit PNGs stay
16-bit, straight alpha stays exact).  When zoomed in, the kept pixels stay where they were
on screen.  Ctrl+Shift+X crops to the selection right away.

## Other tools

Selection (rectangle `S`, free-form `F`): drag to move, Ctrl+drag moves a copy, arrows
nudge, Enter places, Del clears to white, Ctrl+C/X/V (Ctrl+V pastes as a movable piece;
on a fresh canvas the clipboard picture *becomes* the picture; a bigger paste offers to
enlarge the canvas).  Ctrl+C without a selection copies the whole picture.  Rotate / flip /
resize / invert act on the selection when one is active.

Pencil `P`, brush `B`, highlighter `H` (multiply; one stroke never darkens itself),
eraser `E` (always white, either button), line `L` and arrow `A` (Shift: 45° steps), rectangle `R` and ellipse
`O` (Shift: square / circle, Alt: from the centre; outline / filled / outline + fill),
text `T` (Arial, size, bold, italic, smooth or hard pixels, optional background; Enter =
new line, Ctrl+Enter or click outside places it, Esc drops it), fill `G` (tolerance),
colour picker `I` (returns to the previous tool), blur `U` and pixelate `M` (drag a
rectangle; or Image › Blur / Pixelate selection).  Shift+wheel changes the size of the brush / pencil / eraser / shapes / text / blur (one step per notch, ~15 %); default brush red, 10 px.  Right mouse button draws with colour 2;
`X` swaps colours, `D` black/white; Edit colours... picks any colour for colour 1.

Image menu: Resize and skew (percent / pixels, keep proportions, smooth or sharp pixels,
skew degrees), Canvas size (anchor, colour 2 or transparent), rotate 90/180, flip,
invert.  Both dialogs hold the new picture (skew included) to 32767 px a side (the limit of
Qt's raster painter, 16.16 fixed point) and to one eighth of the RAM at the picture's depth,
never above 256 megapixels (16384 x 16384 = 1 GiB at 8 bit; 64 GB of RAM: 256 MP, 4 GB:
128 MP): above that OK is greyed and the reason shows (`dialogs.max_pixels`); the old and
the new picture plus the undo copy must fit at once.  Shrinking is always allowed.  View: zoom, fit (Ctrl+0), actual size (Ctrl+1, 1 picture px = 1 screen px),
pixel grid (Ctrl+G, from 600 %), full screen (F11).  F1 lists every shortcut.

## Files

Open: PNG, JPEG (EXIF orientation applied), WebP, BMP, GIF (first frame), TIFF, AVIF,
HEIC, JXL, ICO, TGA, QOI, PPM ... (Qt + kimageformats), by content, drag and drop,
command line, Open recent.  Save: PNG, JPEG (quality asked on Save as, remembered), WebP
(quality or lossless), BMP, TIFF.  Save keeps the file's format; formats Paint cannot
write (GIF, HEIC ...) go to Save as.  A name typed without an extension gets the chosen
filter's; a filter that is none of Paint's (a dialog's own "All files") keeps the picture's
format.  Saves are atomic: encoded in memory, written to a
temporary file in the same folder, fsync, rename over the target (mode kept, symlinks
written through); a failed save leaves the old file untouched and no temp file.  JPEG
flattens transparency on white.  TIFF with alpha is written/read through Pillow (Qt
premultiplies, which rounds semi-transparent colours).  Unsaved changes are asked about
on close / open / new.

## Inside

* `paint.py` window, menus, option bar, files, clipboard, app start; `canvas.py` view
  (zoom/pan, device-size render cache, halved copies for zooming out, input routing);
  `document.py` pixels, undo (256-px tiles before/after; whole-picture steps keep the
  picture before and redo by re-running), load/save; `cropmath.py` crop maths (pure);
  `croptool.py` the crop tool + background edge finder; `tools.py` other tools; `ops.py`
  rotate/flip/resize/skew/canvas; `effects.py` blur/pixelate; `fastops.c` (+ `fastops.py`,
  ctypes, built automatically in a writable checkout when the source is newer, Python fallback;
  a read-only folder or one without `fastops.c` (the package) loads its built library and never
  rebuilds: `fastops.stale()`) flood fill, auto-crop bounds, straight edges; `ui.py` style, hard-pixel text, glyphs, own icons, dark menus; `widgets.py` bars;
  `dialogs.py`; `appicon.py` (the app icon, carried in `icons/app`); `install.py` (`--undo`, `--status`, `--system --destdir DIR`).
* Settings `~/.config/nfua/paint/config.json` (copied once from `~/.config/win10paint`; `NFUA_PAINT_CONFIG` for tests), errors
  `~/.cache/nfua/paint/error.log`.  Undo history budget 2 GB (the newest step always kept).

## Package (NFUA OS M3)

`install.py --system --destdir DIR` stages the `nfua-paint` package (architecture **amd64**: the pixel
helper is compiled there; metadata in `packaging/package.toml`, Depends python3, python3-nfua-common,
python3-pyqt6, libc6; Recommends nfua-explorer (Show in folder), nfua-filedialog (Open / Save as),
python3-pil, the Qt and KDE image format plugins); nothing in a home folder, no default-program line:

| path | what |
|---|---|
| `/usr/lib/nfua/nfua-paint/` | the code (no tests, shots, docs, packaging, install.py, the tracked prebuilt `_fastops.so` or `fastops.c`); executable bit only on files that start with `#!` |
| `/usr/lib/nfua/nfua-paint/_fastops.so` | built from `fastops.c` at stage time (`-O2 -shared -fPIC -s`, 0644) |
| `/usr/bin/nfua-paint` | `exec /usr/bin/python3 /usr/lib/nfua/nfua-paint/paint.py "$@"` |
| `/usr/share/applications/nfua-paint.desktop` | the user install's keys (Open with for pictures, New from clipboard), `Exec=nfua-paint %f` |
| `/usr/share/icons/hicolor/<n>x<n>/apps/nfua-paint.png` | the carried app icon, 16-256, byte for byte |

`tests/test_system_stage.py` (in `all.sh`) checks the staged tree (the helper loads with no compiler),
`fastops.stale()` and that the user install prints and leaves exactly what the base commit's did (record
in `tests/data/`, xdg-mime sees only the MIME database; `--record` writes it again).

## Settings from outside

`paint.py --status` prints JSON (is Paint running, pids, config path, every setting, the list of settable keys; read-only, about 40 ms, also when Paint is not running).
`paint.py --keys [--json]` prints the settable keys in the shell's common form (the table below, generated from `cfgcli.KEYS`; `--json`:
kind, default, limits and choices for editors such as Settings); no window, no display, no file read or written (exit 2 for a stray word).
`paint.py --get KEY` prints one value as JSON. `paint.py --set KEY=VALUE [KEY=VALUE ...]` (or `--set KEY VALUE`) validates everything first
(exit 2 and one line on stderr for an unknown key or bad value, nothing written), then merges into `config.json` under a lock (tmp file + rename).
Open Paint windows watch the config folder and follow within about 0.2 s through the menus' own code (menu check marks, tool, colours, option boxes).
Every save merges: a window writes only what it changed itself, so no window writes old values back over a `--set` or another window.

| key | values | default | what it does |
|---|---|---|---|
| `grid` | true/false (on, off, yes, no, 1, 0) | false | pixel grid (View menu) |
| `statusbar` | bool | true | status bar (View menu) |
| `jpeg_quality`, `webp_quality` | 1..100 | 92, 90 | default save quality |
| `new_size` | `WxH`, 1..16000 each | 1600x900 | size of File > New |
| `tool` | any tool name except crop | brush | active tool (also in open windows) |
| `color1`, `color2` | `#rrggbb` or `#aarrggbb` | #ff0000, #ffffff | colours (saved as `#aarrggbb`) |
| `opts.<tool>.size` | 1..500 | brush 10, pencil 1, ... | tool size (text size for text, block size for blur / pixelate) |
| `opts.fill.tol` | 0..100 | 10 | fill tolerance |
| `opts.<tool>.smooth`, `opts.text.bold/italic/opaque` | bool | see config | tool switches |
| `opts.rect.mode`, `opts.ellipse.mode` | outline, both, fill | outline | shape fill style |

Not settable (state, shown by `--status`): geometry, maximized, recent, last_dir, custom_colors, palette, and the crop options (tied to the crop tool's live fields).

## Speed (measured 2026-11-11)

Cold start to the first painted canvas on a private Xvfb at 200 % (`tests/startup.py`):
blank 186 ms, 4K screenshot 230 ms, 8K PNG 375 ms.  No resident instance: Paint opens far
less often than the Explorer / Photo Viewer and a resident copy would save ~120 ms for
~100 MB of idle RAM.

8K picture (7680 × 4320) in a 4K window (`tests/bench.py`, per event incl. full repaint;
offscreen / real X11 on Xvfb):

| | offscreen | Xvfb |
|---|---|---|
| crop: drag a corner (snapping on) | 4.2 ms | 6.5 ms |
| crop: move the rectangle | 4.2 ms | 6.5 ms |
| brush / highlighter segment | 2.8 ms | 4.4 ms |
| pan frame at 100 % | 5.0 ms | 7.9 ms |
| wheel zoom step | 7.8 ms | 10.5 ms |
| full repaint at fit | 6.3 ms | 8.7 ms |

Content edges for snapping 108 ms (background thread), auto-crop bounds 6.5 ms, apply
crop 124 ms, undo crop 97 ms, flood mask over 33 MP 160 ms, load 8K PNG 180 ms, save 8K
PNG 576 ms (zlib level 3), JPEG 277 ms; peak RSS ~0.8 GB with crop + undo history.

## Tests

    tests/all.sh [:88]          # everything: offscreen suites + real-X tests on a private Xvfb

* `tests/test_crop.py` (159 checks): crop maths for every handle, flips, clamping,
  aspect locks, centre mode, snapping, typed numbers, keyboard; 20 000 random drags stay
  valid; the tool driven with real mouse/key events at 200 % (handles, edges, move, new
  rectangle, Shift/Alt/Ctrl, arrows, Alt+arrows, Tab, Enter, Esc, double-click, Ctrl+Z
  inside crop, W/H/X/Y fields, aspect presets + swap, wheel zoom around the pointer,
  1-px accuracy at 3200 %, Space/middle panning); snapping to found content edges;
  auto-crop tolerance, per-side colours, alpha and 16-bit; exact pixels after crop for
  RGB32/ARGB32/RGBA64/RGBX64 incl. PNG round trip; undo/redo exact.
* `tests/test_tools.py` (160 checks): wheel zoom steps (stops on 100 %, only 1/n or n,
  one step per notch, fine-step wheels), options box ↔ top bar, palette editing; every tool, selections, clipboard, paste on a new
  canvas / enlarge, image operations, blur/pixelate stay inside their rectangle, undo
  budget, save + reopen in every format (exact for PNG/BMP/TIFF/lossless WebP), EXIF
  orientations 2-8, GIF first frame, AVIF/HEIC, broken files, atomic save (simulated
  failure, mode, symlink, read-only folder), Save keeps the format, unsaved prompt, drop.
* `tests/hidden_clipboard.py :88`: Ctrl+Enter on the real process with the real X11
  clipboard: (A) no clipboard manager, (B) the real clipboard-history daemon in a private
  D-Bus session; the picture + file URL stay pasteable after the window closed, Paint
  exits 0 once something else is copied, no faulthandler output.
* `tests/hidden_e2e.py :88`: the real `paint.py` on a private Xvfb with real X key
  presses: `--crop` + Ctrl+Shift+T + Enter + Ctrl+S saves exactly the content; Ctrl+Shift+C
  read by another process; close with unsaved changes asks; `--clipboard` + Save as.
* `tests/visual.py OUTDIR` screenshots of the window states, menus and dialogs (grab of
  Paint's own windows); `tests/bench.py`; `tests/startup.py :88`.

The offscreen tests force `QT_QPA_PLATFORM=offscreen` and drop `DISPLAY` (this session
exports `xcb` / `:0`); `PAINT_TEST_DISPLAY=:88` runs them on a private Xvfb instead.
Test files live in `~/.cache/nfua-paint-test/`.

### Stability (2026-11-11)

* Crash on close (SIGSEGV in `sip_api_get_address` from `Py_Exit`: PyQt destroying Qt
  objects in arbitrary order at interpreter exit) fixed: after the event loop ends Paint
  saves its settings and leaves with `os._exit`.
* Save prompt: Tab to "Don't Save" + Enter used to press Save (only Save took Enter);
  now Enter presses the focused button, S / N, Esc = Cancel.
* A stroke whose mouse release never arrives (popup, focus loss) is finished as its own
  undo step (on the next press, on focus loss, before any other operation); Ctrl+Z in
  the middle of a stroke, shape or text drops just that.
* `tests/stress.py [steps] [seed]`: thousands of random actions (drags with random
  buttons / modifiers, lost releases, keys, wheel, undo/redo bursts, crops with aspects
  and auto-crop, clipboard, rotate / flip / resize / canvas size, effects, text, save +
  reopen in every format, new pictures incl. 1x1 and 16-bit, window resizes); checks no
  exception, picture always valid, undo-all/redo-all exact.  42 000 actions over 8
  seeds clean, RSS ~250-300 MB.
* `tests/stress_hidden.py :88 [rounds]`: the real process on a private Xvfb, random
  real input (xdotool), File > Exit with unsaved changes answered "Don't Save"; every
  exit must be code 0 with no core dump, empty error log and empty `faulthandler.log`;
  every 4th round opens an 8K picture in crop mode and quits while the snapping edge
  finder still runs.  Native crashes write Python stacks of all threads to
  `~/.cache/nfua/paint/faulthandler.log`.

### XFCE (checked 2026-11-12 on a clone of the system, XFCE 4.20 / xfwm4)

Paint runs unchanged under XFCE: `tests/hidden_xfce.sh` runs the real-X suites (e2e,
clipboard, stress) plus `tests/xfce_window.py` under a real xfwm4 on a private display
(own D-Bus, throwaway copy of the XFCE config): window class `nfua-paint`, icon, xfwm4
frame, starts maximized, F11 full screen, the save prompt on top with keyboard focus and
owned by Paint, the toast never takes focus, Ctrl+Enter closes and keeps the clipboard,
exit code 0, no faulthandler output.  XFCE's global shortcuts don't collide with Paint's
(xfwm4's bare arrows / Esc only act during a window move/resize; F12, Insert and Menu are
global shortcuts).  Start menu, "Open with" (gio mime) and the GTK icon cache pick Paint
up from `install.py`.  Paint uses Qt's generic platform theme with its own style, so it
does not depend on qt6ct (KDE was removed 2026-11-13; kimageformats stays for HEIC/AVIF/JXL).

Fixed: a picture opened while the window manager was still maximizing the window was
re-fitted and enlarged (a 1200 px screenshot at 200 %).  The automatic fit on open is now
capped at 100 %; only Ctrl+0 / Fit to window enlarges.  Test fixes: xdotool's `--pid`
search also returns xfwm4's own window (tests now match the `nfua-paint` class) and xfwm4
writes `_NET_ACTIVE_WINDOW` as two values.

## Integration

* **Photo Viewer / Explorer**: both build their "Open with" menu from `gio mime`, so Paint
  shows up there for every picture type once installed.
* Paint finds the Explorer (Show in folder) only through `nfua_common.apps.run_args("nfua-explorer", ...)`.
* The two proposed patches for an "Edit in Paint" entry in Photo Viewer and Snip were dropped in
  the rename (they named other programs' internals; see git history before the `nfua` branch).
