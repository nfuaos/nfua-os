# Tray: "Notification Area Icons" window

The "Select which icons appear on the taskbar" window for the tray of the Xfce desktop.
The tray itself is part of the taskbar (`../nfua-taskbar`, next to this folder); this project is only its settings
window. No packaged file is patched.

| File | What it does |
|---|---|
| `run.py` | start: the window, or `--status` (the layout as text). `~/.local/bin/nfua-tray` links to it |
| `app.py` | the window (PyQt6, hand-painted, hard-pixel text in the UI font of `nfua_common.fonts` via `crisp.py`): Taskbar / Overflow drag boxes (drag along the taskbar to reorder), a choice per app icon (taskbar / overflow), On / Off per system icon, "Put new icons in the overflow ^", right-click on an icon that is not running = forget it (after a Yes / No question, No is the default) |
| `traycore.py` | back end without Qt: picks the tray's owner, lists the registered StatusNotifier items, matches each to its desktop entry (systemd unit name checked against `Exec=`, else an `Exec=` match) and records every icon seen in `~/.config/nfua/tray/config.json` |
| `tasktray.py` | the tray of nfua-taskbar, over its D-Bus actions: `dump` (state), `tray-set` (`shown`, `order`, `new_icons`; applied at once) and `items-set` (bar parts = the system icons `bar:volume`, `bar:layout`, `bar:clock`, `bar:solarclock`, `bar:actioncenter`). The taskbar saves everything in its own `~/.config/nfua/taskbar/config.json` |
| `xfcetray.py` | the same model on xfce4-panel's Status Tray through xfconf; used only when nfua-taskbar is not running (after the taskbar's `install.py --undo`). XEmbed icons appear as `legacy:<name>`; system icons are panel plugins, switching one runs `xfce4-panel -r` |
| `install.py` | `--files` / `--remove-files` (launcher + command); `--panel` / `--undo` set up or restore xfce4-panel's tray (state in `~/.config/nfua/tray/install-xfce.json`) |
| `xfce/tray.css` | icon spacing for xfce4-panel's tray |
| `packaging/package.toml` | the package `nfua-tray` (contract K2): Depends PyQt6, GLib's Gio, the library; Recommends nfua-taskbar |

**Packaging (NFUA OS M3):** `python3 install.py --system --destdir DIR` writes only the package's
files under DIR (contract K1, `nfua_common.installer.Stage`), before the toolkit import and every
user-install step: the window in `/usr/lib/nfua/nfua-tray/` (every file of the repository except
`tests/`, `backup/`, `xfce/` (only `--panel` uses it), `packaging/`, `*.md` and `install.py`),
`/usr/bin/nfua-tray` (runs `run.py`) and `/usr/share/applications/nfua-tray.desktop` (the same keys
as the user install's entry, `Exec=nfua-tray`). The settings folder is made by the window at its
first start; the old-name moves of `--files` are this PC's migration only. Test:
`tests/test_system_stage.py` (run by `tests/test_install.py`, the suite `tray:install`): the staged
tree through `nfua_common.testing.stage`, the K2 check, and the user install (`--files`,
`--undo-rename`, `--remove-files`, `--undo`, no argument) compared with the commit before the
packaging work in a throwaway HOME.

- Icons are named as the taskbar names them. An id removed from both lists (forget) counts as new
  when it shows up again.
- Recorded apps whose program and menu entry are both gone are not listed (`traycore.app_gone`);
  they stay in `config.json` and are never pruned from it.
- Muting an app's notifications is done in the Action Center (gear > Turned-off apps), not here.
- **Old-style (XEmbed) icons**: the taskbar also hosts XEmbed tray icons (an app whose toolkit found
  no StatusNotifier tray when it started, e.g. the Event Viewer watcher at sign-in). They never
  answer as StatusNotifier items, so the window takes "running" from the taskbar's own list of the
  icons on the tray now (`tasktray.state()` keys `running` and `xembed`, from the `Status` hook's
  `tray.shown` / `tray.hidden` / `tray.xembed`); their picture is the `Icon=` of the menu or
  autostart entry named like the icon (`traycore.desktop_icon_for`). Before 2026-11-27 such an
  icon showed as "not running" with a blank picture while it was on the tray.

Window place (2026-11-27): the last place and size come back (`windows.json` beside the records,
key `main`, through `nfua_common.qt.winstate`); a first open is centred on the screen under the
pointer and fitted into its work area (1366 x 768 at 100 % included). The drop-down list of a
choice field stays inside the screen (above the field when there is no room below). The drag
boxes take the height their rows need at the current width (`heightForWidth`; before, icons that
arrived while the window kept its size were cut off). Theme icons are asked at the screen's real
pixel ratio, not a fixed 2x.

Look: the window follows the shell-wide dark / light mode (`~/.config/nfua/shell/theme.json`, key
`"shell"`, as the taskbar does; contract `../notes/theme-mode.md`). No file = dark = the
look it always had. Every colour is in ONE table with a dark and a light value (`LOOKS` in
`app.py`); `restyle()` is the one place that applies a look (colours, style sheet, icon theme:
Breeze Dark or Breeze). An open window changes at once and keeps its content. `run.py --status`
prints the look in its `look` line.

## The window never waits for another program

The window is built from the saved records (`~/.config/nfua/tray/config.json`, cached icon
pictures) and shown at once. Everything it asks other programs is asked by `app.Loader` in
worker threads and comes back as signals: the tray layout (the taskbar's `Status` hook), the
list of tray items, and each item's properties, **every item in a thread of its own**, so a
program that answers slowly holds up only its own row (5 s limit, asked again on the next
2.5 s round, never twice at once). Changes (drag, choice, the switch) show at once and are
written by one writer thread, in order; the layout is read again afterwards.
`traycore.sni_props` looks only at Id, Title, Status, IconName, IconThemePath, the tooltip's
title and the one IconPixmap nearest 64 px, and copies that picture as bytes. (Before
2026-11-16 all of this ran in the window's thread at start and every 2.5 s, and every byte of
every picture became a Python number: 2.5 s for one program with a large icon.)

Test: `python3 tests/test_start.py` (offscreen, a private session bus with stand-ins
`tests/fakeitems.py`: quick items, one with a 4 MB picture, one answering after 3 s; 9 checks:
window on screen < 300 ms, quick rows < 300 ms, slow row later, the window's thread never
still for more than 150 ms).

Tests of the look: `python3 tests/test_look.py [outdir]` (offscreen, no screen and no session
bus, stand-in data, its own theme file; ends with `N passed, M failed`). Its Wave B2 part checks the
drag boxes with 40 icons, the forget question, XEmbed icons as running, no fixed font name / 2x
ratio, and runs `tests/place_small.py` (its own process on a 1366 x 768 stand-in screen at 100 %:
centred first open, place remembered, the choice list inside the screen).

Tests: section `settings` of `../nfua-taskbar/tests/all.sh` (hidden screen, real taskbar, fake
tray apps: show / hide / reorder / new-icons switch / system icon off and on / `run.py --status` /
the window opens). Never on :0.
