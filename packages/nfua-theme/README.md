# win10frames: the "NFUA" window frames for xfwm4 (2026-11-13; named "Windows10-Toss" until 2026-11-19)

A dark window frame for xfwm4 (the reference desktop's look), drawn in device pixels for the 4K screen at 200 %.
The button glyphs and colours are measured pixel by pixel from two reference snips of the wanted
look. An older theme was removed from the themes folder on 2026-11-13.

**Not in the repository (audit H-12, 2026-11-26):** the two reference snips (they show another OS's
window frame) and the old theme copies (third-party theme art) are kept in a private archive outside
every repository, `<apps>/private-archive/nfua-frames/` (`ref/`, `backup/`); `.gitignore` lists
`backup/` and `ref/`, so they cannot come back by accident. Copies only, never published. Older
commits of this repository still hold them (see "History" below).

| part | value |
|---|---|
| title bar | 60 px under the top border; active #000000, inactive #2a2a2a |
| border | 2 px #4c4e51 on all four sides (also over the buttons), square corners; none when maximized. A 1 px border in the title colour was tried first: invisible on the dark desktop |
| buttons | 92 x 60 each, minimise / maximise / close, inside the border (v1 had close over the border column, which killed the top-right resize corner) |
| glyphs | #ffffff / #aaaaaa; minimise 20 x 2, maximise 20 x 20 with 2 px strokes, close 24 x 24 antialiased X |
| hover / pressed | #1a1a1a / #404040 (white 10 % / 25 %), close #c42b1c / #b93427, glyph white |
| icon, text | 32 px app icon 12 px inside the border, title text right after its slot (font = xfconf `title_font`) |

- `make_theme.py` writes `build/NFUA/xfwm4` (45 PNGs + themerc). Edit it, not the PNGs.
- `install.sh` builds, copies to `~/.local/share/themes/NFUA` (+ the old name as a copy, see "Theme name" below) and selects it;
  `install.sh --copy` only copies; **`install.sh --undo`** copies the theme from before
  (2026-11-12, from `xfce-move/xfwm4-theme`: grey line on top, #3a3a3a outline, thick hard-pixel
  glyphs) back from the private archive and selects it: `$NFUA_FRAMES_ARCHIVE/backup/<name>-theme-before-2026-11-13`
  (default archive `<apps>/private-archive/nfua-frames`; the theme keeps its old `<name>`). With no archive
  it still removes the command link and puts the old settings folder back, then says where it looked,
  leaves the selected theme as it is and exits 1.
- The archive's `backup/` also holds the xfwm4 settings from before (2026-11-13) and an old copy of `make_theme.py`.

## Package nfua-theme (NFUA OS M3 wave 1, 2026-11-27)
`python3 install.py --system --destdir DIR` (contract K1; `install.py` has no other mode, the user install
stays `install.sh`) stages under DIR, and nothing outside it (no home folder, no `build/` here):
- `/usr/share/themes/NFUA/xfwm4/` (200 %) and `/usr/share/themes/NFUA-<percent>/xfwm4/` for 100 .. 300 % in
  steps of 25 (nine themes, 45 files each), every one drawn with the **default look** (the stage passes an
  absent settings file; the build runs with the library's clean build environment, so no user's or builder's
  settings file is read). The sign-in scale step finds its exact theme at every scale; the session default
  (nfua-session's xfwm4.xml) is NFUA-100.
- the frames tool: `/usr/lib/nfua/nfua-frames/make_theme.py` + `install.sh` and the command
  `/usr/bin/nfua-frames` (Settings > Personalisation calls `nfua-frames --status / --set`).
- Not in it: `xfwm4-patch/` (the patched window manager; plan decision Q8: the stock xfwm4 for M3),
  `tests/`, `docs/`, the README.

**Per-user looks on NFUA OS:** `nfua-frames --set ...` runs the packaged `install.sh`, which sees its
read-only code folder and builds into `${XDG_CACHE_HOME:-~/.cache}/nfua/frames/build` instead of `build/`
next to itself, copies into the user's `~/.local/share/themes` (xfwm4 reads it before `/usr/share/themes`) and
reloads the theme in use; it makes no `~/.local/bin/nfua-frames` link there (the package has
`/usr/bin/nfua-frames`). A checkout (this PC) is writable: everything as before.

Package description: `packaging/package.toml` (name `nfua-theme`, architecture all; Depends python3,
python3-pil, xfconf, procps; Recommends xfwm4, python3-nfua-common, fontconfig).
Pictures that only document the look (`docs/preview.png`, `docs/xfwm4-patch-*.png`: screenshots with a system
icon in them) moved to `docs/` on 2026-11-27, which no package ships (the release licence check of the image
counts every picture outside such folders).

Test: `tests/system_stage.py` (run by `tests/scale.sh`, its counts added, until apps.toml has its own step;
no display, no bus, an `xfconf-query` stand-in): the stage with a fresh HOME and a clean environment (as the
ISO pipeline runs it; the library's layout lint; nothing outside DIR; the real /usr, /etc and home install
folders unchanged), nothing but the nine themes and the tool staged, each theme byte for byte the default look
of its scale, a planted non-default settings file not read, the packaged tool in a read-only copy (`--set
title_height 72`: the user's own NFUA-100 rebuilt via `~/.cache`, nothing written into the code folder, no
command link, the theme in use reloaded), and the user install (`install.sh`, then `--copy`) of this tree giving
the same files, output, command link and xfconf calls as the commit before the package stage (75139f6, needs git).

## Test (private 4K Xvfb + throwaway xfwm4, never :0)

`tests/run.sh [outdir]`: 37 checks. Copies the real xfwm4 settings and :0's X resources / XSETTINGS
(read-only) into a throwaway HOME + D-Bus, opens an active and an inactive window, then compares:
both button blocks byte for byte with the reference snips, frame extents 2,2,62,2, borders, corners,
icon and text columns, hover and pressed colour of every button (real pointer on the test display),
maximized = no borders + restore glyph. `KEEP=1` leaves the display up (`source <outdir>/envvars`).
The reference snips come from `$NFUA_FRAMES_REF` (default `<home>/Claude/private-archive/nfua-frames/ref`,
the real home even inside the test HOME); without them the three reference checks print `NOT TESTED`
(counted apart: "N ok, M failed, 3 not tested") and every other check still runs, including "after
hovering: the same pixels as before hovering". `tests/check.py --refs` says where it reads them from (no display).
`tests/edgegrab.sh <dir> [theme]` runs edge-grab's snap test under the theme (18 pass).
`tests/resize.sh <dir> [theme]` drags all 4 edges and 4 corners, first on xfwm4's own border, then
3 px outside through edge-grab's zone (16 drags must resize).

## What xfwm4 cannot do

- No hover highlight on the buttons of an inactive window (xfwm4 only lights up the active one).
- Themes are not scaled by xfwm4: each display scale gets its own pixmaps (`NFUA-<percent>`, see "Display scale").

## Notes for other tools

- xfwm4 facts measured here (4.20): `button_offset` / `title_horizontal_offset` are taken from the
  themerc; a negative `button_offset` works (buttons over the border column); the app icon is centred
  in the `menu-*.png` pixmap; the title text cannot start before that pixmap's end + 1.
- Frame extents are 2,2,62,2 (same as the 2026-11-12 theme). edge-grab reads the extents. Two edge
  checks in `nfua-taskbar/tests/drive.py` no longer hardcode 62 px
  (backup `win10taskbar/backup/drive.py.before-win10frames-2026-11-13`).

## Settings from outside (hook round 2026-11-14)
`win10frames` (= `~/.local/bin/win10frames` → `make_theme.py`):
- `win10frames --status` — JSON, read-only, < 1 s: settings, defaults, key list, whether the theme is installed / selected / matches the settings. `running` is always false (no process; xfwm4 draws the theme).
- `win10frames --get KEY`, `win10frames --set KEY VALUE` (or `KEY=VALUE`; `VALUE` = `default` removes the key). `--set` validates (exit 2 + one line on stderr if bad), saves atomically, rebuilds and runs `install.sh`, so xfwm4 shows it at once.
- `win10frames --get` (no key): every setting as one JSON object (with the derived `title_size`).
- `win10frames --set KEY VALUE [KEY VALUE ...] [--no-apply]`: all pairs validated first (any bad one = exit 2, nothing saved), saved in one write, then applied once. `--no-apply` only saves.
- `win10frames --set-json '{"key": value, ...}' [--no-apply]` (or `--set-json -` from stdin; `null` = default): the same, for presets (NFUA Studio). Many keys = ONE rebuild + ONE xfwm4 reload; font keys alone rebuild nothing.
- `win10frames --keys`: JSON of every key: type, default, min / max or allowed values, about.
- Title font: not part of an xfwm4 theme, so `title_font*` go to xfconf `xfwm4 /general/title_font` as a Pango string (`Arial Bold 9`; a role resolved through `nfua_common.fonts.resolve`). Written only when a `title_font*` key is set or stored (and on `--reset` when one was stored), so a font set by hand in xfconf is left alone otherwise. `--get title_font_value` shows the string.
- `win10frames --apply`: rebuild every scale + `install.sh` (copies into `~/.local/share/themes`, xfwm4 reloads the theme by switching away and back; no xfwm4 restart).
- `win10frames --reset [--no-apply]`: every look key back to the default (keeps `scales`), then apply.
- Settings file `~/.config/nfua/frames/settings.json` (`nfua_common.paths`, app `frames`; since 2026-11-19). The old `~/.config/win10frames/settings.json` is still read until the first write, which copies the old folder over once (`paths.migrate`: copy, the old one stays). Env `WIN10FRAMES_SETTINGS` / `NFUA_FRAMES_SETTINGS` overrides (tests). Only non-default keys are stored. No file = the default look, byte for byte (checked against the installed theme). The file to read is worked out at every read (Wave B1, 2026-11-27): the first write's own apply (title font to xfconf) reads the new file it just wrote, no longer the old one (`tests/style.py --migration`, run by `tests/style.sh`, checks it with an xfconf-query stand-in).

| Key | Values | Default | What |
|---|---|---|---|
| title_height | 40–120 | 60 | title bar height, device px (glyphs stay centred) |
| border | 1–8 | 2 | border width, all sides |
| border_color | #rrggbb | #4c4e51 | border colour |
| title_active / title_inactive | #rrggbb | #000000 / #2a2a2a | title bar colour (hover/pressed tints follow title_active) |
| text_active / text_inactive | #rrggbb | #ffffff / #aaaaaa | title text and button glyphs |
| close_hover / close_pressed | #rrggbb | #c42b1c / #b93427 | close button background |
| title_alignment | left, center, right | left | title text |
| show_app_icon | true, false | true | app icon (needs O in the layout) |
| button_layout | O H M C each ≤ once + one `|` | O\|HMC | button order |
| accent_border | true, false | false | active window border in accent_color (inactive keeps border_color) |
| accent_color | #rrggbb | #0078d7 | accent (border, flat-button hover glyph) |
| button_style | current, flat, outline | current | current = filled hover (the measured look); flat = no fills, the glyph lights up (close: close_hover, others: accent); outline = a 30 x 20 logical box round each glyph, hover fills only the box |
| title_font | role:ui, role:mono, role:serif (nfua_common.fonts) or an installed family | role:ui | title font family (xfconf, see below) |
| title_font_size | 6–24 | 9 | title font size, points |
| title_font_bold | true, false | true | bold title font |
| corner_radius | 0–12 | 0 | top corner radius in LOGICAL px (×2 at 200 %, ×scale/100 per theme) |
| title_size | compact, normal, large | normal | preset for title_height (48 / 60 / 72 device px at 200 %); not stored; `--get` says `custom` for any other height |

**themerc vs xfconf (measured 2026-11-14 on a hidden xfwm4 4.20):** the themerc wins for `button_layout` and `title_alignment` (changing xfconf `/general/button_layout`, `/general/title_alignment` does nothing while the themerc has them; with the keys removed from the themerc, xfconf applies). `show_app_icon` is read only from the themerc (xfconf `/general/show_app_icon` changes nothing either way). So change these three with `nfua-frames --set`, not xfconf. Title font stays xfconf `/general/title_font`.

Not exposed: button width 92, glyph shapes, hover/pressed percentages, icon slot, `title_horizontal_offset` (must stay 0), `button_offset` (a button over the border kills the corner resize).
Tests: `tests/cli.sh` (30 checks on a private Xvfb with its own xfwm4, then `tests/style.sh`, counts added), `tests/run.sh` (37 look checks).

## Title bar styles + rounded corners (2026-11-19, for the Settings Personalization page)
Keys above: accent_border, accent_color, button_style, corner_radius, title_size. Rounded corners work
without a compositor: xfwm4 shapes the frame window (XShape) from the transparent pixels of the theme
pixmaps (frame.c `frameSetShape`), so the hard-pixel arc (border colour along it) is cut into the
top corner pieces, which grow to the radius.
- **Buttons move in by the radius** (themerc `button_offset` = radius − border). A button has ONE pixmap
  for normal and maximized windows, so cutting the arc into the edge button would round maximized
  windows too. Corner pieces are hidden when maximized and the buttons go to `maximized_offset` 0:
  maximized stays square, the close button flush with the screen edge.
- **Bottom corners stay square**: xfwm4 4.20 always puts the whole client rectangle into the frame
  shape (`XShapeCombineRectangles(... ShapeSet)` on the client area, then only unions), so only the
  border's own pixels could be cut. Rounding them needs a compositor or an xfwm4 patch.
  **Patched xfwm4 (2026-11-20, experiment, not live): `xfwm4-patch/`** (patch, rootless build, wrapper,
  tests `tests/bottomcorners.sh` + `tests/xfwm4wrapper.sh`, `docs/xfwm4-patch-looksheet.png`). With `corner_radius > 0` the
  theme now also carries `bottom_corner_radius` and `bottom-{left,right}-round-*` pieces; the stock xfwm4
  ignores both (bottom stays square), the patched one rounds the bottom corners the same way.
  Option C (user's pick): with the patched xfwm4 the buttons sit at the border and the close button
  follows the top arc (`top_corner_radius`, `rounded_button_offset`, `<button>-round-*`,
  `top-*-square-*`); the stock xfwm4 keeps the inset buttons (A). Sheet `docs/xfwm4-patch-topright-sheet.png`.
- Radius 0 = byte-identical to the measured look (all scales).
- Test: `tests/style.sh` (89 checks + 6 settings-folder checks, private 4K Xvfb, green desktop behind
  the windows): radius 0 / 6 / 12 measured on real framed windows (corner pixels show the desktop,
  border follows the arc, inactive window too, bottom square, close hover ends at the inset),
  maximized at 12 = square + close hover in the last column, colours read back from the screen
  (title bars, glyphs, themerc text colours), accent border on / off / colour, the three button
  styles with hover, title size presets (extents 2,2,50,2 / 74), `--no-apply` + `--apply` (same xfwm4
  pid), `--keys`, `--set-json` with 12 keys = exactly one theme reload (xfconf monitor), bad value = nothing saved, title font keys (xfconf string, no reload, unknown family refused), `--reset` (byte-identical, title font default). Screenshots stay in the work folder (`style-NN-*.png`).

## Display scale (2026-11-16)
`make_theme.py --scale S` draws the same design for display scale S % (100–300 in steps of 25, or a factor such as 1.5): every size times S/200, glyphs redrawn at that size (the 200 % close X stays the measured alpha map; other scales draw it antialiased at 16x and box-filter it). Theme names: `NFUA` = 200 % (byte-identical design), `NFUA-<S>` for the others (old names, no longer installed: see below).
- Which scales get built and installed is the setting `scales` (default `200,175,150,125,100` since audit H-23, 2026-11-26; was `200,100`): the sign-in step (`nfua_common.signin.theme_for`) asks for `NFUA-125` / `NFUA-150` / `NFUA-175` on 125 / 150 / 175 % screens, so they get their own theme instead of the library's nearest-installed fallback. `nfua-frames --set scales 200,100,250` changes the list with no code change (225 % and up still fall back to the nearest installed theme). `win10frames --theme-names` lists them; `install.sh` builds + copies every one and re-selects only the theme already in use (an NFUA or old name), else selects NFUA; `install.sh --copy` selects nothing.
- `title_height` and `border` stay in 200 % pixels; other scales multiply them by S/200 (border at least 1).
- Title font: not part of an xfwm4 theme. xfwm4 draws xfconf `/general/title_font` through GTK, so it already follows the session's Xft/DPI × window scaling factor, which the sign-in step sets from the same scale.
- Picking a scale's theme is the sign-in step's job (`xfconf-query -c xfwm4 -p /general/theme -s NFUA-100`); this project never switches it.
- Test: `tests/scale.sh` (100 % theme in a 1x GTK session vs 200 % in a 2x one, hidden Xvfb: extents 1,1,31,1, buttons within 0.9 mean diff of the halved 200 % buttons, Calculator's title readable, 200 % byte-identical). Fractional themes on 1x sessions: extents 1,1,39,1 (125 %), 2,2,47,2 (150 %), 2,2,55,2 (175 %), buttons against the 200 % buttons box-scaled to the same size, title text drawn; `install.sh --copy` installs all five; the library's `signin.theme_choice` picks `NFUA-<S>` "exact" for 1.25 / 1.5 / 1.75. `tests/env.sh` takes `FRAMES_SCALE=1|2`. Sizes at the fractional scales (device px): title + top border 39 / 47 / 55, border 1 / 2 / 2, buttons 58 / 69 / 81 wide.

## Theme name: NFUA (NFUA OS 2b, 2026-11-19)
"Toss" was the user's old handle; the 2b names decision calls the theme **NFUA**.
- Built and installed: `NFUA` (200 %) and `NFUA-<percent>` for every other scale in `scales` (default
  `NFUA-100`; more as added: `NFUA-125` … `NFUA-300`). `make_theme.py --theme-names` lists them.
- **Old names kept as aliases** until the coordinator's live switch: `install.sh` puts the same built
  folder under `Windows10-Toss` / `Windows10-Toss-<percent>` too (identical files, including the
  themerc's first comment line, which names NFUA). `make_theme.py --alias-names` lists them in the
  same order. When the old name is selected, `install.sh` / `--apply` reload it and never switch;
  `--status` counts it as ours (`selected`) and reports `alias`, `scales.<p>.alias_installed` /
  `alias_selected`. With neither selected (a fresh install) it selects `NFUA`.
- The library's sign-in step (`OUR_THEME`, legacy map) changes in step with the coordinator; dropping
  the aliases is a later one-line change (`ALIAS` in make_theme.py + the copy in install.sh).
- Tests use NFUA; `tests/cli.sh` adds 7 checks (names, both installed and identical, status, an
  `--apply` with the old name selected keeps it and still draws the theme, NFUA stays NFUA).

## NFUA phase 4, wave 1 (2026-11-21): new names
- Environment: `NFUA_FRAMES_SETTINGS`, `NFUA_FRAMES_BUILD`, `NFUA_FRAMES_NO_INSTALL`; the old `WIN10FRAMES_*` names
  are read only as a fallback (tests clear them, `tests/isolate.sh`).
- Theme name: the live selection is NFUA. `install.sh` / `--apply` no longer install the old `Windows10-Toss*`
  copies; an old name still selected moves to its NFUA name (`tests/cli.sh`). `--alias-names` lists the old
  names for the clean-up (wave 2: delete `~/.local/share/themes/Windows10-Toss{,-100}`).
- Settings: `~/.config/nfua/frames` (nfua_common.paths; the old folder is copied on the first write through
  `paths.migrate`, read until then; `--status` stays read-only). `install.sh` renames `~/.config/win10frames` to
  `win10frames.migrated-<date>` once the new folder exists; `install.sh --undo` puts it back.
- Generated themerc header and `--status` "app": `nfua-frames`.
- Commands: `install.sh` makes `~/.local/bin/nfua-frames` -> `make_theme.py` (a file that is not a link is left
  alone); `install.sh --undo` removes it. Wave 2c (2026-11-21): no old-name command link or theme folder is made
  any more; an old `win10frames` link still there is left alone (the coordinator removed them at 10:03). The theme
  selected before a switch is noted in `~/.local/state/nfua/frames/previous-theme.txt` (was `backup/`, now
  gitignored there, like the whole `backup/` since H-12).
- Kept old names, with their callers: the `win10frames` command link (Settings: `win10frames --status/--set`,
  nfua-settings `appnames.py`, `SETTINGS-MAP.md`, `tests/gui_test.py`; the Desktop already calls `nfua-frames`
  through the library); the old settings folder name as a read fallback. The 2026-11-12 theme that
  `install.sh --undo` restores and the `backup/` before-copies are in the private archive since H-12
  (`install.sh` names no old theme any more: it takes the name from the archive's folder).
- Root-owned names: none (user-space theme only).

## History (audit H-12)
Removing `backup/` and `ref/` from git does not remove them from the history: every commit from the first
snapshot (`af6fd1d`, 2026-11-14) to `90b0729` (2026-11-21) holds them (23 commits on `main` / `personal`);
`4ebc207` and `2025feb` changed files inside `backup/`. A history scrub before publishing must drop both
folders from all of those commits (not done here: history is never rewritten without the user's word).
