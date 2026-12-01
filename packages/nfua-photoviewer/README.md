# Photo Viewer

A fast picture viewer for this Xfce/X11 desktop in the layout of the classic desktop picture viewers: the
picture centred on a plain dark background, a slim top bar (File, Open) and a bottom bar with zoom (magnifier +
slider), actual size / fit, previous, the round slide-show button, next, rotate left / right and a red delete X.
Colours and menus match the Explorer; every icon is a slot of `assets/slots.json` (the shared `symbol.*` slots of
the library, or the app's own `photoviewer.*` slots), drawn from the pictures the user assigned, else from the
library's free stand-in icons. The app's icon (slot `photoviewer.app`) is the user's icon set "Apps & Admin Tools", picture `app-photoviewer`
(CC0): `icons/app/` carries the set's exact PNG per size and its SVG (`icons/app/SOURCE.txt` = sha256 + origin);
install.py copies them into hicolor byte for byte (16-256 + scalable; `tests/appicon_test.py`, run by the hooks suite).

## Use

| Action | Keys / mouse |
|---|---|
| Previous / next (same folder, Explorer's sort order, wraps) | Left / Right, PgUp / PgDn, mouse back / forward buttons |
| First / last | Home / End |
| Zoom around the cursor (smooth glide, 25 % per notch, rests briefly at 100 % and fit) | wheel, + / -, Ctrl+= / Ctrl+-, touchpad pinch, magnifier slider |
| Zoom presets: fit, fill, 25–800 %, keep zoom when flipping, smooth zooming on/off | click the zoom % in the bar, right-click > Zoom |
| Fit / actual size (1 picture pixel = 1 screen pixel) | Ctrl+0 / Ctrl+1 (Ctrl+Alt+0), bar button; Z or middle click toggles at the cursor; Ctrl+9 fill |
| Pan when zoomed | drag (flick to glide on), arrow keys (never flip pictures while zoomed in), Shift+wheel / tilt wheel sideways, click or drag in the mini map (bottom right, shown while zoomed) |
| Full screen | double-click, F11; Esc leaves |
| Slide show | F5 or the round button; Space pause, wheel flips, right-click: speed, shuffle, loop |
| Rotate | Ctrl+. / Ctrl+R clockwise, Ctrl+, / Ctrl+L counter-clockwise |
| Delete to the Recycle Bin / undo | Del / Ctrl+Z |
| Copy picture + file / copy path | Ctrl+C / Ctrl+Shift+C |
| Make a copy, Open, Show in folder, Properties | Ctrl+S, Ctrl+O, Ctrl+E, Alt+Enter |
| Info panel: file, picture, camera EXIF, GPS with "Show on map" (OpenStreetMap), RGB + brightness histogram | I, View menu |
| Filmstrip of the folder (thumbnails, click to jump, wheel scrolls) | F, View menu |
| Move to / Copy to a remembered folder (last 9; number keys pick one), or Choose folder... | M / C, File and right-click menus |
| Undo the last delete, move or copy (20 steps) | Ctrl+Z |
| Video clips in the folder: poster frame, length, play in the video player | Enter or click the play button; View > Show video clips |
| Edit in Paint, pencil button in the bar (Paint is found through `nfua_common.apps`; not for video clips); the viewer shows the saved result when its window is active again | E, File and right-click menus |
| Pages of multi-page TIFF | Ctrl+PgUp / Ctrl+PgDn, Up / Down, the page box |
| Pause an animation | Space |
| Drag the file to another program | drag the picture (when not zoomed in) |

Rotation is lossless where possible: JPEG and single-page TIFF get a new EXIF/TIFF
Orientation tag (pixels untouched; a missing tag is added through a new first IFD so
no offset in the file moves, XMP `tiff:Orientation` is kept in step, tags/xattrs kept).
PNG, BMP, GIF, TGA, PNM, QOI, PCX, XPM, SGI and lossless WebP are saved again without
loss.  Lossy formats (WebP, HEIC, AVIF, JXL, JP2) ask first ("Rotate and save" / "Only
show it turned").  Formats that cannot be written (RAW, PSD, SVG, animations,
multi-page files) are turned on screen only, with a note.

## Formats and decoders

1. Qt 6.10 image plugins + KDE kimageformats 6.24: JPEG (CMYK, progressive, arithmetic),
   PNG (16-bit, palette, interlaced), GIF, WebP, AVIF, HEIC/HEIF (libheif), JXL (libjxl),
   TIFF (multi-page, CMYK, 16-bit, JPEG-in-TIFF), BMP, ICO/CUR/ICNS (largest size
   shown), SVG/SVGZ (re-rendered sharp at every zoom), TGA, PSD/PSB (merged image), EXR
   and HDR (tone to sRGB), JP2, QOI, DDS, PCX, PNM, XBM/XPM, SGI, XCF, KRA, ORA, EPS
   (Ghostscript), camera RAW (libraw).
2. Pillow: animated PNG, truncated files (shown as far as they go, with a notice), and
   Pillow-only formats.
3. ffmpeg (and ImageMagick if it is ever installed) as the last resort.

The format is decided by content, so misnamed files open.  Every picture is shown
upright (EXIF / container orientation) and in sRGB (ICC profiles such as Adobe RGB and
Display P3, CMYK, linear EXR converted).  RAW: the camera's embedded JPEG preview is
shown at once (and kept when it is full size); a small preview is replaced by the libraw
decode.  Damaged, empty, unknown or too-large files show a clear message.

## Speed and memory

* One resident process (like the Explorer clone): `run.py` hands the picture to the
  running viewer over `$XDG_RUNTIME_DIR/nfua-photoviewer-<uid>.sock` without loading Qt;
  a hidden spare window is kept ready.  Started at login by
  `~/.config/autostart/nfua-photoviewer-background.desktop` (`run.py --background`).
* Decoding runs in 3 worker threads (Qt releases the GIL), most urgent first; JPEGs are
  decoded straight at the window size (libjpeg 1/2, 1/4, 1/8 scaling), then area
  averaged.  The next two pictures in the flipping direction and the previous one are
  prefetched; the full-size image is decoded when zooming (or after 0.45 s idle).
* Cache: previews for the window size, 320 MB budget, oldest dropped first; full-size
  images only for pictures on screen; reduced copies (halvings) for zooming out.
  glibc's mmap threshold is fixed at 1 MB so freed pictures go back to the system.
* Huge pictures: decodes above 256 MB run one at a time and are never prefetched;
  pictures up to 2.5 GB (640 MP) decode fully in the background; JPEGs above 1 GB are
  shown from decoded pieces (only the visible part at the zoom); beyond that a clean
  "too large" message (e.g. the 60 000 × 60 000 PNG bomb, 3.6 GP).

Measured 2026-11-11 (`tests/gui.sh hidden_bench` on Xvfb, `tests/test_viewer.py` offscreen):

| | |
|---|---|
| Cold start to first picture pixel (Python + Qt + window + 12 MP JPEG) | 242 ms |
| Warm open through the running viewer (launcher start to first pixel) | 23–40 ms (JPEG, PNG, HEIC, AVIF, JXL, RAW, PSD, SVG, TIFF) |
| Flipping 2 000 files as fast as possible (12 MP / 2 MP JPEGs) | 7.4 ms median, 22 ms 95th percentile |
| RSS while flipping 2 000 files | flat, 415–467 MB (cache ~300 MB) |
| 108 MP JPEG: first picture / full decode on zoom / visible piece at 100 % | 87 ms / 425 ms / 196 ms |
| 160 MP PNG / 280 MP TIFF: first picture | 1.24 s / 1.61 s (background, spinner) |
| Idle background instance | 178 MB RSS, 51 MB private (rest shared Qt/codec libraries) |

## Files

* `run.py` launcher (Qt-free hand-over, hooks, `--restart`), `wire.py` (library path, socket / config paths, key table), `viewer.py` window, bars, menus, actions, app and
  socket server, `canvas.py` picture area (zoom, pan, animation, spinner, messages),
  `decode.py` readers, colour/orientation handling, worker pool, `store.py` cache and
  prefetch, `meta.py` EXIF/TIFF parsing and lossless orientation writing, `folder.py`
  folder listing in Explorer's order, `trashcan.py` Recycle Bin + undo, `ui.py` style,
  glyphs, buttons, zoom slider, `install.py` launcher / default viewer / autostart (`--system --destdir DIR`: the package).
* Settings: `~/.config/nfua/photoviewer/config.json` (copied once from the folder of the old name at the first start; the old copy stays until the final clean-up of the rename) (window geometry, slide-show speed,
  shuffle, loop, transparency background, `resident`, `ask_lossy`, `info_panel`, `filmstrip`,
  `show_videos`, `targets` (Move/Copy folders), `keep_zoom`, `smooth_zoom`).
* `panels.py`: info panel, histogram, filmstrip, thumbnails.  Thumbnails come from and go to
  the freedesktop cache `~/.cache/thumbnails/large` (shared with Xfce's tumbler / Thunar; PNG tEXt
  `Thumb::URI` / `Thumb::MTime`, written by hand because Qt's PNG writer mangles `::` keys).
  Moving onto an existing name either keeps both (`name (2).ext`) or sends the old file to
  the Recycle Bin first.
* Errors: `~/.cache/nfua/photoviewer/error.log`.  Timing trace (tests):
  `NFUA_PHOTOVIEWER_TRACE=<file>`.

## Install / undo

    python3 install.py            # launcher nfua-photoviewer, menu entry, icon, autostart, default for the picture types
    python3 install.py --undo     # remove them, types go back to their previous defaults
    python3 install.py --status   # what is installed;  --dry-run with either: only say what would change

`install.py` backs up `~/.config/mimeapps.list` to `~/.local/state/nfua/photoviewer/mimeapps.list.before-photoviewer`
(once) and records the taken types in `taken-types.txt` beside it (runtime files: never inside the repo; older
installs kept them in `backup/`, which is copied to the state folder once, `$NFUA_PHOTOVIEWER_OLD_BACKUP` names
another source folder).  A type you set yourself in `mimeapps.list` is left alone; a type that named the menu entry
of the old name moves to the new one.  The command of the old name stays as a link to `nfua-photoviewer`, and the
old menu entry and autostart entry are retired (moved aside; `--undo` puts them back).  After code changes run `python3 run.py --quit` (the
resident process keeps the old code until then); the next picture starts it again.

## Package (NFUA OS M3)

`install.py --system --destdir DIR` stages the `nfua-photoviewer` package (architecture all; metadata in
`packaging/package.toml`, Depends python3, python3-nfua-common, python3-pyqt6, python3-pil, libglib2.0-bin for
`gio`; Recommends nfua-explorer, nfua-filedialog, the Qt / KDE image format plugins, ffmpeg, xdg-utils). Nothing in
a home folder: no mimeapps.list (nfua-session's `nfua-mimeapps.list` names `nfua-photoviewer.desktop` for the
picture types), no state folder, no old-name retiring, nothing of `backup/` or `docs/`:

| path | what |
|---|---|
| `/usr/lib/nfua/nfua-photoviewer/` | the code (no tests, shots, docs, backup, packaging or install.py); executable bit only on files that start with `#!` |
| `/usr/bin/nfua-photoviewer` | `exec /usr/bin/python3 /usr/lib/nfua/nfua-photoviewer/run.py "$@"` |
| `/usr/share/applications/nfua-photoviewer.desktop` | the user install's keys and picture types (from the MIME database at stage time), `Exec=nfua-photoviewer %f`, no TryExec |
| `/usr/share/icons/hicolor/<n>x<n>/apps/nfua-photoviewer.png`, `scalable/apps/nfua-photoviewer.svg` | the carried app icon, 16-256 + SVG, byte for byte |
| `/etc/xdg/xdg-nfua/autostart/nfua-photoviewer-background.desktop` | the background start `nfua-photoviewer --background`, NFUA session only (`OnlyShowIn=XFCE;`; the file nfua-startup's Low-RAM profile switches) |

`tests/test_system_stage.py` (run by `tests/test_install.py`, which the apps.toml `hooks` suite runs through `tests/test_hooks.py`) checks the staged tree and that
the user install prints and leaves exactly what the base commit's did (record in `tests/data/`, the MIME database
only; `--record` writes it again).

## Outside hooks (status, settings, restart)

Built on the shared library `nfua_common` (`instance`, `cli`, `config`, `paths`, `restart`, `apps`, `assets`, `fonts`, `qt.winstate`); `wire.py` finds it and holds
the library path, the socket and settings paths and the key table.

    run.py --status             JSON: running, pid, windows, visible, settings (read-only; also answers when not running)
    run.py --get KEY            one value as JSON
    run.py --set KEY VALUE      change the running viewer at once (open windows follow), saved atomically; also KEY=VALUE
    run.py --restart            quit the running copy, start the background copy again, wait until it answers
    run.py --quit               end the running copy (windows save their place)

One key per `--set`. Non-zero exit and one line on stderr for an unknown key or bad value. When the viewer is not
running, `--set` validates the same way and edits the config file itself (other keys kept, atomic). The viewer saves
only the keys it changed, so an outside edit is never written back as an old value.
Socket lines (one line in, one line out, `$NFUA_PHOTOVIEWER_SERVER` overrides the path): `OPEN\t<path>\t<t0>`, `QUIT`,
`PING`, `STATUS`, `GET key`, `SET key <json>`.

One viewer only: the process holds a lifetime lock (`$XDG_RUNTIME_DIR/nfua-photoviewer-<uid>.lock`). Two starts at the same
moment leave one viewer that opens both pictures. A copy that holds the lock but does not answer (stuck) is NOT replaced
by a second one: the start waits up to 10 s, then prints "nfua-photoviewer is running but did not answer" and exits 1; use
`run.py --restart` (it stops the unit `nfua-photoviewer-bg`; a copy still running under the old name is asked to quit too) or kill the pid in the lock file. A copy that is only busy
(a huge picture) gets the request once and is then asked with PING until it answers.

| key | values | default | what it does |
|---|---|---|---|
| `transparency` | checker, dark, light | `"checker"` | background behind transparent pictures |
| `keep_zoom` | on/off | `false` | keep the zoom when changing pictures |
| `smooth_zoom` | on/off | `true` | animated zooming |
| `info_panel` | on/off | `false` | side info panel |
| `filmstrip` | on/off | `false` | thumbnail strip |
| `show_videos` | on/off | `true` | include video clips in the folder |
| `shuffle` | on/off | `false` | slide show in random order |
| `loop` | on/off | `true` | slide show wraps around |
| `ask_lossy` | on/off | `true` | warn before a lossy re-save |
| `resident` | on/off | `true` | stay loaded in the background after the last window closes |
| `slideshow_speed` | 500..60000 | `4000` | slide show delay in milliseconds |
| `targets` | JSON list of absolute folder paths, at most 9 | `[]` | Move / Copy to folders, newest first (`--set targets='["/a","/b"]'`; normalised, duplicates dropped; the folders need not exist; the running viewer reads them when its menu opens) |

Not exposed: `geometry`, `maximized` (window state, written by the viewer itself).

`--restart` is the documented restart (the shell's `apps.toml` uses it): it asks the running copy to quit, waits until it
is gone, then starts `run.py --background` as the fixed user unit `nfua-photoviewer-bg` (`systemd-run --user --collect`,
with the desktop session's environment taken from xfce4-session / xfsettingsd / xfwm4, never a Claude shell's), and waits
until the new copy answers. It does not start the new copy while the old one still runs. Starting again after a plain
`--quit` is the same command (`--restart` with nothing running only starts).

## Tests

All tests work on throwaway files in `~/.cache/nfua-photoviewer-test` and never touch the
desktop `:0`.

    python3 tests/gen_corpus.py            # corpus: 80 format variants, broken files, huge files,
                                           # sort folder, 2 000-file flip folder (synthetic DNGs, PSDs, APNG ...)
    python3 tests/test_decode.py           # every corpus file against its manifest (size, colours,
                                           # orientation, frames, pages, errors) + huge files
    python3 tests/test_viewer.py [--quick] # window: sort order, navigation, zoom/pan, rotation (JPEG
                                           # data byte-identical), delete/undo, clipboard, full screen,
                                           # slide show, animations, huge/region mode, RAW, 2 000 flips
    python3 tests/test_hooks.py            # --status / --get / --set, two starts at once, a silent and a busy copy,
                                           # outside edits against a real viewer process (offscreen); also runs
    python3 tests/test_install.py          # install.py / --undo / --status in a throwaway HOME (old files retired and
                                           # restored, types moved, state folder) and the settings migration; then
                                           # tests/test_system_stage.py (the package + the user install unchanged)
    python3 tests/fuzz.py [steps] [seed]   # random actions (6 500 run without error)
    tests/gui.sh hidden_bench              # real X11 on the library's hidden harness (private Xvfb, D-Bus, HOME; never :0):
                                           # cold/warm open times, clipboard pasted by another program, idle memory
    python3 tests/visual_offscreen.py      # screenshots of every part of the UI

    python3 tests/stress_inprocess.py [cycles]   # windows closed mid-decode / animation / slide show / move /
                                                 # rotation, cancelled dialogs, files and folders vanishing;
                                                 # watches exceptions in every thread, RSS and thread count
    tests/gui.sh stress_process [rounds]         # real processes on the harness: quit during start-up, --quit while
                                                 # busy, closing the last window, relaunch while quitting,
                                                 # Ctrl+C / SIGTERM idle and busy, core dumps
    python3 tests/fuzz_decode.py [files] [seed]  # mutated corpus files decoded in child processes
                                                 # (preview, full, thumbnail, frames, EXIF)

Crash and stability pass 2026-11-11: no Photo Viewer core dump or error-log entry in the
journal; fixed late background results touching a closed window, Ctrl+C hanging and
SIGTERM skipping the normal close (now exit 0 in ~0.05 s via a wake-up socket),
`run.py --quit` lost during start-up (retries 1.5 s), a file handle left open by Pillow's
truncated-file retry, and a malformed PSD making Pillow raise past the decoder
(`tests/regress/psd_pillow_layers.psd`).  Tests set `NFUA_PHOTOVIEWER_LOG` so their errors
never reach the real error log.

    tests/gui.sh xfce_check                      # real viewer under xfwm4 (the harness starts it): class, frame, full screen
    tests/gui.sh wm_place                        # maximise / restore, raise from behind, saved place (the library's wmcheck)
    tests/gui.sh test_restart                    # run.py --restart (detached start: the harness has no user manager)

XFCE (checked 2026-11-12 on a second install, XFCE 4.20): defaults, autostart, trash,
thumbnails (tumbler shares the cache), Open with and Explorer's "Show in folder" work.  Fixed: full screen switched by the window manager (xfwm4's Alt+F11, KWin's window
menu) left the bars visible and Esc / double-click out of step — the viewer now follows
the window's full-screen state; Ristretto (XFCE's viewer) is hidden in Open with like
Gwenview and KolourPaint.  Test note: XFCE exports a bare `QT_SCREEN_SCALE_FACTORS=2`
(KDE's names the outputs), which stacked with the offscreen tests' own factor (4x), so the
tests clear it and never use `$DISPLAY`.

File operations in tests are fenced: delete/rotate/replace refuse paths outside the
sandbox folder, and the Recycle Bin is a private one (`XDG_DATA_HOME` in the sandbox).

## Dark / light mode (2026-11-15)
Follows the shell-wide switch (the library's `theme` setting, key `apps`; contract: the shell theme-mode contract (`notes/theme-mode.md`)). One paired table `ui.PAIRS` (name: dark, light); `ui.apply_mode(mode)` fills the `ui.C_*` names, `ui.C` / `ui.DK`, `ui.STYLE` and `ui.palette()`; `App.restyle` applies it to the application and every window (open or spare, no state lost), driven by `qmode.follow`. Light look: light-grey picture backdrop, light bars, panels, filmstrip, menus; the picture never changes. Always dark in both modes: full screen / slide show backdrop, the bubbles over the picture (toast, notice, play button) and the full-screen overlay bar (Previous / Play / Next / Exit full screen): its buttons and separator paint with the dark set `ui.DK` (`GlyphButton(..., dark=True)`, `Separator(dark=True)`; before 2026-11-27 they took the light mode's black glyphs, invisible on the bar). `--status` has `theme` / `theme_which`. Tests: `tests/test_theme.py` (light pass with contrast >= 4.5, live file change with a window open, status fields); the older suites pin `NFUA_SHELL_THEME=dark`. Screenshots: `docs/theme-dark.png`, `docs/theme-light.png`.

## Small screens and names in menus (2026-11-27)
- 1366 x 768 at 100 %: a new window is a share of the work area as before; a window cascaded
  from the last one (+26 px) starts again at the work area's corner when the step would push it
  over the screen edge (frame included). The Properties dialog's rows scroll when they are more
  than the screen holds (a camera with many tags), the dialog itself always fits.
- Names put into menu entries (Open with programs, Move to / Copy to folders, "Move NAME to:",
  "Undo delete of NAME") have their `&` doubled (`ui.amp`): shown as they are, never an access
  key. The Properties dialog and the info panel show their texts as plain text (never markup).
- Tests: `tests/test_viewer.py` `overlay_bar_light`, `names_with_ampersand`, `small_screen`
  (runs `tests/fit_small.py` in its own process on a 1366 x 768 stand-in screen at 100 %).
