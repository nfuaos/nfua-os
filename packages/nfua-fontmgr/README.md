# nfua-fontmgr: the Fonts folder and the Font Viewer

Built 2026-11-16. PyQt6, model B of nfua_common (Qt scaling off, sizes x desktop scale, UI font
by role). Follows the shell's dark / light "apps" mode live. Not resident, no hotkey, no
autostart. Local git repo, never pushed.

**Name:** command `nfua-fontmgr` (display names "Fonts" / "Font Viewer"), not `nfua-fonts`
(that is the library's font-smoothing command). Renamed in NFUA phase 2b (2026-11-19); the
folder keeps its old name until the live switch.

## What it does

- **Fonts folder** (`nfua-fontmgr`): every family as a tile (a sheet with "Abg" in the face;
  stacked sheets for a family with several styles; a font without Latin letters shows its own
  script; a symbol font its first glyphs) or as Details (Name, Font style, Show/hide, Designed
  for, Category, Designer/foundry, Font embeddability; sortable). Search (names and style
  names), double-click a family to see its styles (Back / Forward / Up, Backspace, Alt+arrows),
  details pane at the bottom. Commands: Preview, Delete, Hide / Show; right-click menu with
  Properties. Task links: Control Panel Home, Font settings (Restore default font settings =
  show every hidden font), Adjust text smoothing, Change font size; Find a character only when
  gucharmap / kcharselect / gnome-characters is installed (none is today: left out).
- **Install by drop**: .ttf .otf .ttc .otc .woff2 .woff files or folders (walked) dropped on the
  window go to `~/.local/share/fonts/<family>/`, then `fc-cache` of that folder only, then the
  list reads again and selects them. Duplicates: "Font Already Installed … Do you want
  to replace it?" (your copy: Yes = the old copy goes to the Recycle Bin) or, for a system font,
  "install your own copy as well?"; "Do this for all current items". Invalid files: "does not
  appear to be a valid font". The folder also follows outside changes (inotify on the user font
  folder and the hidden list; nothing polls).
- **Delete**: your own fonts only, to the Recycle Bin (freedesktop home trash with .trashinfo,
  restorable from the Explorer's Recycle Bin), empty family folder removed, fc-cache. System
  fonts are refused with a plain reason naming the package (`dpkg -S`; for fonts a package's
  setup script downloads, the package whose postinst names that folder). Uninstalling is Installed Programs' job. A family with both copies:
  only your copy is deleted, said in the question.
- **Hide / Show**: `~/.config/fontconfig/conf.d/60-nfua-fontmgr-hidden.conf`, one
  `<selectfont><rejectfont><glob>FILE</glob>…` per hidden file (links to the same file are
  named too, as a package's `sansi.ttf -> Sans_Italic.ttf`). fontconfig reads that folder
  through `/etc/fonts/conf.d/50-user.conf`, so **`~/.config/fontconfig/fonts.conf` is never
  touched**, not even by an include line (no clash with `nfua-fonts`, which edits only its
  antialias block there). Hidden fonts stay listed, faded; programs started afterwards no longer
  see them. Hiding a family the shell draws with (every font role's family, fontconfig's sans-serif) asks
  first.
- **Font Viewer** (`nfua-fontmgr --view FILE`, or `nfua-fontmgr FILE`): Font name, Version,
  the kind line ("OpenType Layout, Digitally Signed, TrueType Outlines"), copyright, where
  it is installed (or not), the alphabet and numbers, "The quick brown fox jumps over the lazy
  dog. 1234567890" at 12, 18, 24, 36, 48, 60, 72 pt (12 pt = 32 device px at 200 %), long lines
  cut at the window's edge. A collection gets a face chooser. **Install** (greyed when the
  file is installed), **Print** greyed (a later item). One process hosts the folder and every
  viewer; a second start hands its request over the socket.
- **Samples render as text renders on this PC**: the sample fonts take the shell-wide smoothing
  setting (`nfua_common.fonts`, read through `smooth.py`): hard pixels while off, smooth while on; both windows
  say which ("Shown with font smoothing off (hard pixels), as text looks on this PC.") and
  repaint on a switch. Hidden fonts and fonts installed after the start are drawn from their
  files (Qt application fonts), so they still preview.


## Names with "&", a free test font (wave B2, 2026-11-27)
A family whose name holds "&" stays that text in the address bar's segments and in Recent locations
(escaped, no mnemonic). The tests use only free fonts: the four-style system family of the fixture is
Lato (package fonts-lato; a link `latoi.ttf` stands for a package's second file name), the sandbox's ui
font role is pinned to it (`NFUA_SHELL_FONT_ROLES_FILE`), and Noto Sans Thai covers the "Digitally
Signed" kind line.
## Command line

```
nfua-fontmgr                     the Fonts folder
nfua-fontmgr --view FILE         the Font Viewer (also: nfua-fontmgr FILE, file:// URLs)
nfua-fontmgr --install FILE...   install without a window; duplicates skipped (exit 1) unless --replace
nfua-fontmgr --list [--json]     the families: styles, yours / system, hidden
nfua-fontmgr --status            JSON (read-only, also when not running): counts, hidden list, view, theme, font_smoothing
nfua-fontmgr --get view | --set view=icons|details | --keys | --do refresh | --quit
```
Exit codes 0 / 1 / 2 (library convention).

## Files

`run.py` front end (no Qt), `app.py` process + socket, `folder.py` Fonts folder, `viewer.py`
Font Viewer, `installflow.py` install with questions + worker, `fontdb.py` the model (fc-list /
fc-scan, sfnt name tables read by seeking, packages, hide include, install, trash; no Qt),
`icons.py` tiles / glyphs, `appicon.py` app icon, `look.py` colours (Control Panel roles = Settings' values),
`dialogs.py` message boxes, `smooth.py` smoothing setting, `appconf.py` options folder +
migration, `wire.py` finds the library, `assets/slots.json` icon slots, `install.py`.

## Install

```
python3 install.py            # launcher, nfua-fontmgr.desktop (Fonts), nfua-fontview.desktop (Font Viewer, MimeType font/*), icons, old-name link
python3 install.py --undo     # removes exactly that
```
It does not change `mimeapps.list` (the coordinator's step, below).

## Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-fontmgr` (architecture all) under DIR and nothing
else (no home folder; `packaging/package.toml` has the control fields): the code in `/usr/lib/nfua/nfua-fontmgr/`
(no tests, shots, docs, installer), `/usr/bin/nfua-fontmgr`, the menu entries `nfua-fontmgr.desktop` ("Fonts") and
`nfua-fontview.desktop` ("Font Viewer", hidden, `Exec=nfua-fontmgr --view %f`, `MimeType=` the font types), the
icon in each hicolor size byte for byte from `icons/app`. No autostart (on demand). The package does not make the
Font Viewer the default for font files: that line belongs in nfua-session's `nfua-mimeapps.list`
(`font/ttf=nfua-fontview.desktop`, the same for every type of `install.MIME`). Depends python3-pyqt6 and fontconfig
(`fc-list`, `fc-scan`, `fc-cache`); Recommends nfua-explorer, nfua-settings (opened from the folder); Suggests
gucharmap (Character map). The user install (`install.py`, `--undo`, `--status`) is unchanged (checked old vs new
in one fake HOME: the same 15 files, the same bytes but the HOME path). Test: `tests/test_system_stage.py` (step
`stage` of `tests/all.sh`).

## Tests

`tests/all.sh` (270 checks, ~40 s): model + CLI, the window in dark and light, install.py, 30
quick starts. Every run: private Xvfb, throwaway HOME, a private `FONTCONFIG_FILE` that sees only
fonts copied into the work folder (`tests/fixture.py`), stand-in dpkg, `NFUA_FONTMGR_TEST=1`
(fontdb refuses writes into the real font, fontconfig, trash and options folders), other
programs are recorded instead of started (`NFUA_FONTMGR_LAUNCH_LOG`). fc-cache only ever runs on
the sandbox's font folder with the private cache folder. Real fonts are only read. Pictures go
to `shots/` (not in git).

## Rename (NFUA phase 2b)

- Library: `nfua_common` (found by `wire.py`: `$NFUA_COMMON`, `<apps>/nfua-common`, else the
  folder next to this repo that has it). Other apps only through `nfua_common.apps`
  (`nfua-settings`, `nfua-fonts`): new command if installed, else the old one.
- Options: `~/.config/nfua/fontmgr/` (`config.json`, `state.json`); the first start copies the
  old options folder there once (`paths.migrate`), the old copy stays until phase 4.
- Hidden fonts: `60-nfua-fontmgr-hidden.conf`; a file under the old name still counts and the
  next Hide / Show merges it into the new file and removes it (two rule files would keep a shown
  font hidden).
- Icons by slot: `assets/slots.json` (10 slots, origin "ours"); `fontmgr.app` (Fonts and Font Viewer) is the
  user's set "Apps & Admin Tools Carbon Unified", picture `admin-fontviewer` (CC0): `icons/app/` carries its exact PNG per size
  + SVG (`SOURCE.txt` = sha256 + origin), `appicon.py` loads them, install.py copies them byte for byte
  (`tests/appicon_test.py`). The others are drawn by `icons.py`; a picture the user assigns through
  `nfua_common.assets` wins, else the own drawing.
- install.py (phase 4 wave 2c, 2026-11-21): makes only `nfua-*` names; no old command link and no
  old menu entry is made or rewritten any more. One an earlier version made is left alone (the
  coordinator removes those); `--status` shows it as "old name", not as missing. `--undo` still
  restores the state before the rename from the earlier version's record. `mimeapps.list` untouched.

## Hand-over (for the coordinator)

- **Default for font files**: `~/.config/mimeapps.list` `[Default Applications]`: each font type
  (`font/ttf`, `font/otf`, `font/collection`, `font/woff`, `font/woff2`, `application/x-font-ttf`,
  `application/x-font-otf`, `application/vnd.ms-opentype`, `application/x-font-ttc`) =
  `nfua-fontview.desktop;` (after `install.py`; the old entry keeps working until then).
- **Settings / Control Panel**: the "Fonts" item and its task "Preview, delete, or show and
  hide fonts" → `nfua-fontmgr`. Its "Adjust text smoothing" link opens `nfua-settings --page
  fonts` once that page exists (the folder checks `--list-pages`), else it shows the smoothing
  state (`nfua-fonts --status` when installed).
- **Search / Run**: names "fonts", "font", "fontview" → `nfua-fontmgr`; the Run alias
  `control fonts` → `nfua-fontmgr`.
- **Explorer**: open-with / double-click for font files → `nfua-fontmgr --view %f` (follows the
  MIME default); dropping on the Fonts folder works from the Explorer.
- **apps.toml** (after the folder rename):
  ```toml
  [[app]]
  id = "fontmgr"
  name = "Fonts"
  dir = "nfua-fontmgr"
  kind = "ondemand"
  launcher = "nfua-fontmgr"
  procs = [{ script = "nfua-fontmgr/run.py", role = "main" }]
  status = ["~/.local/bin/nfua-fontmgr", "--status"]
  status_kind = "json"
  # not resident: nothing to restart (`nfua-fontmgr --quit` closes its windows)
  [[app.test]]
  name = "all"
  cmd = "bash tests/all.sh"
  timeout = 300
  ```
- **Startup list**: nothing (not resident).
- **SETTINGS-MAP rows**: `view` (icons | details, Fonts folder view), action `refresh`.
