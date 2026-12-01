# nfua-studio: NFUA Studio, the personalization editor

Brief: `<apps>/notes/briefs/nfua-studio.md` (shared rules: `notes/briefs/nfua-new-app.md`).
Notes + handoff: `<apps>/notes/nfua-studio.md`. Harness id `studio`, on demand, NFUA-native.

## Stage A: every icon of the desktop (done)

One window: areas on the left (Taskbar & tray, Start menu & search, Explorer & desktop, Control
Panel, Settings, Window frames & sign-in, Administrative tools, Apps, Other apps, Shared
symbols), the grid of every icon slot in the middle (search, filter "Not assigned yet / Using a
stand-in / Chosen by you / Old third-party pictures"), and the chosen icon on the right: drawn at
every size it is used, at 100 % and 200 %, on the real light and dark window colours, pixel for
pixel; where it shows; what it draws now; the guidelines (sizes, best format, colour or one
colour, canvas, margin, small sizes).

- **Change icon...** (a file) or **Pick from a folder...** (an icon set in the concept-set
  layout, or any folder): every check in plain words (format, square, sizes, transparent
  background, margin, one colour vs colour on a recoloured place, scripts / entities refused),
  the icon **Now** and the **New** one at every size (100 % and 200 %, light and dark), a
  "Recolour" switch, Save. A tile with your own icon carries a **Modified** badge.
- **Reset** one icon, **Reset icons in this group** (the area or app chosen on the left; asks), **Reset all** (asks), **Undo last change** (Ctrl+Z; a backup before every
  save, the last 50 kept).
- **Import icon pack** (a folder or .zip with `nfua-icon-pack.json`; every icon checked and
  listed before anything is saved; one undo takes the whole import back), **Export my icons as
  a pack**, **Save the icon pack guide** (one HTML page: rules + every slot, for pack makers).
- **Restart <app>** for a resident app (through `nfua-shell --restart <id>`); on-demand apps
  draw the new icon at their next start.

Where the choices live: ONE user file, `icons.json` in the shell's config folder
(`nfua_common.paths.shell_file`), `{"format": 1, "slots": {slot: {"source": ..., "tint"?: bool}}}`.
No app repo is ever edited. A picked picture outside the installed asset roots is COPIED into
`~/.local/share/nfua/studio/icons/<slot>/<time>/` (the original is left alone); one in
`~/.local/share/nfua/assets` or `/usr/share/nfua/assets` is named in place. The library reads
this file once its user layer lands (requested; `nfua_studio/userlayer.py` is the stand-in with
the same API and forwards to the library as soon as it has it).

The Studio never picks, draws or bundles an icon: the user chooses every picture.

## Stage B: presets (done)

The **Presets** page: the built-in "NFUA default" (the look of a new account: dark mode, the default accent, every
font role at its default, every icon back to its default; see "Package") and
the user's own presets. **Apply** (asks; a backup of every part it touches is kept first),
**Roll back the last apply**, **New from the look now**, **Compare with now** (changed values in
bold), **Edit** (tick the parts, change any value; typed values are checked against their kind),
**Duplicate**, **Rename**, **Delete**, **Export** / **Import** a `.nfua-theme` file. Reading and
applying run the apps' own commands on a worker thread (the frames rebuild their theme per key).

A preset is a set of parts, each written ONLY through its owner's own way:

| part | owner | how |
|---|---|---|
| mode | the library | `theme.set_mode(apps=, shell=)` |
| accent | the library (0.2.5) | `theme.accent_setting` / `set_accent("#rrggbb" or None)`; the part appears by itself once the library in use has them |
| fonts | the library (0.2.5) | `fonts.choices` / `size` / `set_role(role, family or None, size)`; roles ui, mono, serif, symbol; only roles chosen in the roles file are stored; appears with the library |
| icons | the user icon file | as on the Icons page (one backup) |
| taskbar | `nfua-taskbar` | `--status` / `--set K1=V1 K2=V2 ...` (all or nothing, ONE rebuild; when refused, key by key to name the bad one); look keys only (no pinned apps, tray order or the solar clock's place), with the colour keys `colors.background / edge / hover / pressed / running / running_line / active / active_line / text / accent / flyout` (`#rrggbb`, or `null` = the dark / light look's own colour) |
| startmenu | `nfua-startmenu` | `--status` / `--set` (several keys at once, one re-exec): `left_theme`, `home_max`, `hover_ms`, `width`, `right_width`, `height`, `row_height`, `icon_size`, `font_px`, `font_role` |
| frames | `nfua-frames` | `--status` / `--set-json '{...}'`: every key in ONE call (one rebuild + one reload): the 12 colour / size / layout keys plus `accent_border`, `accent_color`, `button_style`, `corner_radius`, `title_font`, `title_font_size`, `title_font_bold` (not the machine's `scales`, not the derived `title_size`) |
| alttab | `nfua-alttab` | `--status` / `--set` |
| wallpaper | `nfua-desktop` | its hooks: `--status` "settings" and ONE `--set wallpaper.mode=… wallpaper.image=… wallpaper.style=… wallpaper.color=…` (all or nothing; works with no desktop running); preset keys `mode` (picture / color / slideshow), `image`, `style`, `color` |
| iconlook | the user icon file + apps' keys | **Icon look**: one variant per icon family (`nfua_studio/data/icon-families.json` + the user's `~/.local/share/nfua/studio/icon-families.json`); slot families write the set's pictures into icons.json in ONE change, key families go through the owning app's `--set` (`folder_icons`, `category_icons`, `icon_style`, `start.logo_colours`) |
| notes | `nfua-actioncenter` | Notification Center look: `panel_width`, `tile_columns`, `tile_height`, `accent_tiles`, `toast_corner` (one `--set`, all or nothing, live); behaviour keys (toast time, muted apps, tiles) stay out |
| desktop | `nfua-desktop` | desktop icons: `icon_size`, `label.font / size_pt / smooth / shadow / lines / line_height / letter_spacing` (one `--set`) |

An app that is not installed is left out; a key an app refuses (read-only) is reported and the
rest still goes in. `.nfua-theme` = a zip with `theme.json` (`{"format":1,"kind":"nfua-theme",
"name","author","made","parts":{...}}`), the icons in the icon-pack layout and the wallpaper
picture; a plain `theme.json` without pictures works too. Imported pictures are copied into
`~/.local/share/nfua/studio/` (icons / wallpapers); the user's presets are in
`~/.local/share/nfua/studio/presets/`, the apply backups in `~/.local/state/nfua/studio/preset-backups/`.

Check boxes and radio buttons use the library's accent form (`theme.style_sheet(indicators=True)` with
`nfua_common.qt.marks`): an unticked box has a border in `box_border` (>= 3:1 on every background; `box_hover`
under the pointer), a ticked one is filled with the accent colour and has a white tick. Test: `tests/box_check.py`.

## Icon look (2026-11-20, library 0.2.11)

The Presets page has an **Icon look** box: one choice per icon family (Apps & Admin Tools base / Blue /
Carbon / Carbon Bezelless / Carbon Unified / the apps' own; Folders Classic / Esports; Start menu
categories NFUA / Multi; Settings line / sharp; Start button colours), **Apply icon look** (a backup
first: "Roll back the last apply" undoes it) and **Save as preset...**. The families are data:
`nfua_studio/data/icon-families.json`; the user's file of the same name in Studio's data folder adds or
replaces families and named `looks` (shown as built-in presets). A slots family maps set names to slot
ids and finds each variant's folder (concept-set layout) in `roots` and the library's asset folders; a
key family names the owning app and key. A variant whose folder is not there cannot be chosen; a
family whose app is not on the system is greyed. Read back: the variant in force, or "your own picks".
CLI: `--icon-looks --json`, `--apply-look FAMILY=VARIANT ... [--plan]`.

The icon layer is the library's now (0.2.4+): Studio's grid follows `assets.on_change`; an app that
subscribes to it shows a new icon at once ("live"), other resident apps need "Restart <app>".

**Launcher icons** (library 0.2.12): after every change of an app's own icon (`<app>.app`) made in
Studio (Change / Reset / Undo / Import on the Icons page, the CLI, Apply of a preset or icon look, Roll
back) Studio calls `assets.refresh_launcher_icons(<those apps>)`, or `assets.undo_launcher_icons` for
apps whose icon went back to their own (exactly what their installer wrote), then the Start menu's own
`--restart` (`nfua-startmenu`, what its reload command wraps) when a file changed (it caches its icons). A plan lists the apps and that step; the result
line says how many files changed, what was skipped (a glyph / theme / tinted slot has no picture to
render) and whether the Start menu was reloaded. Only the user's hicolor folder is touched, and only
by the library.

## Stage C: the live desktop editor, "Paint for settings" (done)

The **Desktop** page draws a miniature desktop from the real settings (read through the same
preset parts): the background, an inactive and an active framed window, the taskbar on its
edge, and on demand the Start menu, the Notification Center and the task switcher. Click an
element to pick it (background with its mode picture / colour / slideshow, desktop icons (size,
name font, shadow, lines; drawn in the work area), Notification Center (panel width with a drag
handle on its inner edge, quick actions per row / height / accent, the corner a notification pops
up in, drawn as a toast; plus dark / light mode and accent), taskbar, taskbar buttons, title bar, title text, window border, close button,
Start menu, task switcher; dark / light mode from the Notification Center), and change it on the
right: colours with hue / saturation / lightness sliders, a hex field and an **eyedropper** that
takes a colour from the drawing (never from the real screen); the taskbar's colours (bar, edge
line, text, accent, flyouts; on its buttons: active, running, under the pointer, pressed, and
their lines) each with a **"The look's own colour"** box (ticked = `null`, the dark / light look
decides; the editor then shows that colour greyed); numbers, choices, switches, the
background picture. Drag handles (small squares): the taskbar's inner edge (height), the taskbar
itself to another screen edge, the marker between task buttons (space between buttons), the
title bar's lower edge (title bar height), a task switcher picture's lower edge (picture height),
the marker above the active window's top-right corner (rounded top corners, 0-12 px), and with
the Start menu shown its side edge (width) and far edge (height). The window frames' title font
(a role or an installed family, size, bold), button style (filled / flat / outline) and accent
border are on their panels. The Start menu's
right column, row height, icon size (at most the row height - 2, checked), text size and font role
are on its panel.

One undo stack (Undo / Redo buttons, Edit > Undo on this page; a drag is one step). **Apply to
desktop** writes what changed; **Live sync to desktop** does that by itself a moment after each
change. The first write of an editing session keeps a backup of every part the editor shows,
so **Roll back** puts the desktop back as it was before editing. **Save as preset** puts the
look on the Presets page. Opacity is shown but off: no app takes an opacity yet (requested).
Parts whose app is not installed are drawn with their defaults and cannot be changed.

## Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-studio` (architecture all) under DIR and nothing else
(no home folder; `packaging/package.toml` has the control fields): the code in `/usr/lib/nfua/nfua-studio/` (no
tests, shots, packaging, installer, docs), `/usr/bin/nfua-studio` (plain python3, no library path in front), the
menu entry and the icon drawn off screen as the user install draws it (the same bytes on every build), and the
**fresh-user preset** `/etc/xdg/nfua/studio/default-preset.json` (a conffile). No autostart (on demand). The user
install (`install.py`, `--undo`, `--status`) writes the same files as before.

**Fresh-user preset (image README 12: the live session's look).** "NFUA default" is the look of a new account
(`presets.fresh_parts()`): mode dark / dark (the library's default), accent `null` (the default), every font role
`null` (the desktop's / the free default: Liberation Sans on the distro), icons `{}`; accent and fonts only with
a library that has their setters. On a new account its plan changes nothing; applying it after changes brings
those parts back (a backup first, Roll back as usual). The apps' own parts (taskbar, Start menu, frames, ...) are
not in it: a new account has no settings file of theirs, their defaults are the apps' own. Studio reads the first
`$XDG_CONFIG_DIRS/nfua/studio/default-preset.json` that exists as "NFUA default" (the distro or an administrator
changes the fresh-user look there; dpkg keeps the edit); a file that is not a valid preset is named in the
preset's `notes` and the built-in look is used. Welcome's look step can apply it by name
(`nfua-studio --apply "NFUA default"`). Tests: `tests/test_fresh.py`, `tests/test_system_stage.py`.

## Command line

```
nfua-studio [--slot ID] [--page icons|presets|desktop]     (the deep link for Settings > Personalization)
nfua-studio --list --json [--filter all|unassigned|fallback|user|thirdparty] [--app APP]
nfua-studio --check FILE --slot ID [--tint yes|no]
nfua-studio --guide FILE
nfua-studio --export-pack DEST[.zip] [--name NAME] [--author TEXT]
nfua-studio --import-pack PATH --plan
nfua-studio --import-pack PATH | --assign ID FILE [--tint yes|no] | --reset ID | --reset-area AREA|APP | --reset-all | --undo
nfua-studio --presets --json | --snapshot --json
nfua-studio --apply-preset NAME|FILE --plan
nfua-studio --apply-preset NAME|FILE | --roll-back | --save-preset NAME | --import-preset FILE
nfua-studio --export-preset NAME|FILE DEST.nfua-theme
nfua-studio --apply NAME|FILE [--plan]           (short form of --apply-preset)
nfua-studio --export DEST [--preset NAME]        the look now (or preset NAME) as a bundle with its icons
nfua-studio --import FILE [--plan]               (short form of --import-preset; --plan: name, icons,
                                                 name taken?, what it would change; nothing kept)
nfua-studio --status | --get KEY | --set KEY=VALUE | --quit | --version
```

`--list --json` also lists the presets (`"presets"`). Every `--plan` reads only: a bundle is opened in
a temporary folder and nothing goes to the Studio's store, so a Claude session may run it.
Settings keys: `theme` (follow / light / dark), `filter`. Socket line `PAGE\t<icons|presets|desktop>` opens a page.

## Safety

- A Claude session (any `CLAUDE*` variable) only reads: saving, reset, undo, import and restart
  are refused (window: read-only banner, buttons off; CLI: exit 1, nothing written).
  `$NFUA_STUDIO_READONLY` does the same.
- Rename / Edit / Delete of a preset whose folder is read only or missing, or whose file is gone:
  a warning names the error, the page says it too, the list shows the files as they are (no crash).
- File pickers (Change icon file / folder, Import / Export icon pack, Icon pack guide, Export / Import
  preset, Background picture) go through `nfua_common.qt.filedialog` (the desktop's chooser portal,
  Qt's dialog without one); its open / folder / save return a str ("" = Cancel), `ui/app.py picked()`
  takes that, a list or a Result.
- Work on a thread (Presets page, Desktop page) hands its answer back only while the page is there and
  its window open (`presetspage.Worker`: a bound slot, an owner check, stopped on close, resumed on show):
  an answer after the window closed or the page was deleted no longer runs on deleted widgets.
- Small screens (1366 x 768): the Change icon dialog's Now / New previews (every size at 100 % and 200 % in
  true pixels: over 2000 px tall for an app icon up to 256 px) scroll inside it, and the dialogs open no
  larger than the screen's work area (`dialogs.fit_to_screen`).
- No fixed font name: the desktop icon names' default / suggestion is the UI role's family
  (`nfua_common.fonts.family("ui")`); app and icon family titles with "&" stay text on buttons and form rows.
- Packs never reach outside their folder (`..`, absolute names, links pointing out, zip slip,
  more than 200 MB or 20000 files: refused). SVGs with scripts, event handlers or entities are
  refused.

## Files

| file | what |
|---|---|
| `run.py` | command line + start |
| `nfua_studio/catalog.py` | every slot: manifests under `<apps>` (via `nfua_common.apps.folder`), areas, states, filters |
| `nfua_studio/userlayer.py` | the user choices file (stand-in of the requested library API) |
| `nfua_studio/picture.py` | locate / check / keep a picked picture |
| `nfua_studio/store.py` | the gate, a backup before every save, undo |
| `nfua_studio/packs.py` | icon packs: export, plan, import |
| `nfua_studio/apply.py` | how an app picks a change up (apps.toml kind, `nfua-shell --restart`) |
| `nfua_studio/guide.py` | guidelines per slot, the Icon pack guide page |
| `nfua_studio/presets.py` | presets: parts, snapshot, plan, apply + backup, roll back, files, the user's list |
| `nfua_studio/scene.py` | the live editor's model: elements, properties, undo, pending, sync |
| `nfua_studio/ui/` | the window (model A): grid, previews, dialogs, presets page, live page, canvas, colour editor |
| `install.py` | launcher, menu entry, icon (`--status`, `--undo`); `--system --destdir DIR` = the package layout |

## Tests

the shell tool's `--test studio --tree <apps>/nfua-studio-dev --wait` (or `bash tests/all.sh`; `ONLY=core,cli`).
Each test builds a stand-in world in its throwaway HOME (stand-in apps folder, shell folder with
apps.toml, test pictures drawn there) and checks that the real user's icon files did not change.
`core`, `cli`, `presets`, `scene`, `iconlook`, `pickers`, `late` (answers after the window closed / the page
was deleted), `b2` (dialog sizes on a small screen, & in titles), `fresh` (the fresh-user preset), `stage` (the package's staged
install) offscreen (`pickers`: the 8 file pickers through the
library's wrappers with a stand-in Qt dialog: choose, cancel, list / Result answers; preset file errors in a
read-only / missing folder of the throwaway HOME) (stand-in apps with real `nfua_common.cli` hooks on a PATH
without the real `~/.local/bin`; a second fence refuses any program of the real home inside a
harness); `dark`, `light`, `instance` on a hidden 3840x2160 screen at 200 %;
`install` in the harness's fake home.
