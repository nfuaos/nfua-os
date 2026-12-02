# Win10 Desktop for Xfce

A Windows 10 style desktop that replaces `xfdesktop`: wallpaper, the icons of `~/Desktop` plus
This PC, the home folder and the Recycle Bin, free placement on the Windows grid, selection,
keyboard, inline rename, right-click menus and drag and drop in every direction.

It is built **on the Explorer clone** (`win10explorer`, the app next to this one), not next to it: the Explorer's
modules are imported and one never-shown Explorer window does all file work. Copying, moving,
the copy window and its queue, the Recycle Bin, undo, the file right-click menu, Properties,
archives and thumbnails are therefore exactly the Explorer's, and a fix there is a fix here.
One resident Python + Qt process (PyQt6, already installed; no new packages).

xfdesktop stays installed but is switched off; `python3 install.py --undo` brings it back.

## Daily use

| Where | What |
|---|---|
| Icon, click | select. Ctrl+click adds / removes, Shift+click selects everything between two icons |
| Empty desktop, drag | selection rectangle (Ctrl: toggles what it touches) |
| Double click / Enter | open: folders, This PC and the Recycle Bin in the Explorer, files with their program, launchers start |
| **Drag an icon** | moves it; it lands in the cell under the pointer (a used cell: the nearest free one). Grey shadows show where the icons will land. Several selected icons move together |
| ... onto a folder, the home icon | moves the file there (Windows rule: same drive = move, other drive = copy; Ctrl = copy, Shift = move) |
| ... onto the Recycle Bin | deletes it (into the bin) |
| ... onto a launcher | opens the file with that program |
| ... into another program | Explorer, Twin Commander, Chrome, a player: they get the files |
| **Drag with the right button** | a menu at the drop: Copy here, Move here, Create shortcuts here, Cancel |
| **Drop from another program** | files land where they are dropped; a link dragged from a browser becomes an internet shortcut named like the page; dragged text becomes `Dropped Text.txt` |
| F2, or a slow second click on the name | rename in place (Enter or a click elsewhere confirms, Esc cancels). A launcher's shown name changes, not its file; the built-in icons can be renamed too |
| Delete / Shift+Delete | to the Recycle Bin / for good (asks like the Explorer; follows its "delete confirmation" switch) |
| Ctrl+C / X / V, Ctrl+Z / Y | copy, cut, paste, undo, redo (the Explorer's) |
| Arrow keys, Home, End | move between icons; Shift extends, Ctrl moves the dotted focus only, Space selects |
| Typing | jumps to the icon whose name starts with it |
| Alt+Enter | Properties. Menu key / Shift+F10: the right-click menu. F5: refresh. Ctrl+Shift+N: new folder |
| Ctrl+wheel | icon size (32 / 48 / 64 / 96 / 128 / 256); each size keeps its own layout |
| Right click a file (the menu opens when the button is let go, as in Windows) | the Explorer's menu (Open, Open with, Send to, Cut, Copy, Delete, Rename, Properties ...), plus **Set as desktop background** for pictures |
| Right click the desktop | View (Large / Medium / Small icons, Auto arrange, Align to grid, Show desktop icons), Sort by, Refresh, Paste, Paste shortcut, Undo, Open in Terminal, NVIDIA Graphics Settings (only while `nvidia-settings` is on PATH; icon slot `desktop.gpu_settings` in `assets/slots.json` (was `desktop.nvidia_settings` until 2026-11-26, audit H-39: a choice saved under the old id in the shell's icons.json moves at start, `bridge.migrate_slot_choices`); G-SYNC stays blocked by the X config whatever is ticked there), New (Folder, Shortcut, Text Document, your `~/Templates`), Display settings (Settings' Display page: `nfua-settings --page display` found through `nfua_common.apps`; key `display_settings` = a command of your own instead; without Settings `xfce4-display-settings`), Personalize |
| Right click a built-in icon | Open, Manage (This PC, only while Computer Management `~/.local/bin/win10compmgmt` is installed), Empty Recycle Bin, Delete (= take the icon off the desktop), Rename, Properties (This PC: the Settings app's System page, `system_command`) |
| Where a menu opens | as in Windows (the Explorer's `widgets.ContextMenu`, which `bridge.DesktopMenu` derives from): top-left 1 px right of and below the pointer; at the right or bottom edge it flips to the pointer's other side on that side only, and it stays inside the work area (never over the taskbar) |
| **Personalize** | background picture (Browse, the last five pictures) and fit (Fill, Fit, Stretch, Tile, Center, Span), background colour, icon size, and **Desktop icon settings** (which built-in icons show) |
| **Slideshow** | Background = Slideshow (Settings > Personalisation > Background, or `--set`): a folder of pictures (subfolders too, hidden ones left out), a new one every 1 min … 1 day, by name or shuffled (every picture once per round), in the fit of `wallpaper.style`; "Next desktop background" in the desktop menu and `--next-background`; while the active window is full screen the change waits (looked at again every 30 s). The picture shown is kept in `slideshow.json` beside the settings, so a restart goes on where it was. Choosing a picture or a colour (Personalize, `--set-wallpaper`, `--color`, Set as desktop background) ends the slideshow, as in Windows |
| Resting the pointer on an icon | a note with type, size and date (a launcher: its comment), also while another window is active |
| Alt+C | icons on / off (`win10desktop --toggle-icons`) |
| Alt+F4 on the desktop | the classic "Shut Down Windows" box (the taskbar's; `close_command` in the settings, `[]` = nothing). The desktop itself never closes on it |
| Win+D, the taskbar's corner | Show Desktop: windows hide, the desktop takes the keyboard |

New files appear in the first free cell (top to bottom, then the next column), or where they were
dropped / pasted / created. A file that is renamed keeps its place. Names are drawn like Windows:
two lines at most, and only the second can end with …. A line ends at a space, after a hyphen or
underscore, before a dot, between the words of camelCase or letters and digits, and where there is
no such place between characters (`labels.py`). The selected icon, and the one with the dotted
keyboard focus, shows its whole name over the icons below; a click on those lines is a click on it.
Picture: [docs/labels.png](docs/labels.png).

## Folders and names (rebrand phase 4, 2026-11-20)
- Settings, icon positions and saved icon layouts: `~/.config/nfua/desktop/` (config.json,
  positions.json, layouts/, corners.json, slideshow.json, install-state.json).  The old
  `~/.config/win10desktop` is copied there whole at the first start (nfua_common
  `paths.migrate`, `.migrated-from` mark): every icon stays where it was.  The old folder stays
  until `install.py --retire-old` renames it to `win10desktop.migrated-<date>` (safe since
  2026-11-21: every reader takes the new folder first); `--undo` puts it back.
- Log `~/.cache/nfua/desktop/desktop.log`.  Socket / lock `nfua-desktop:<display>.sock` / `.lock`.
  Since audit H-29 (2026-11-26) nothing is made under the old name in the runtime folder: the old
  `win10desktop:<display>.sock` is neither served nor tried and the old lock is not looked at.
- Variables `NFUA_DESKTOP_*` (CONFIG_DIR, SERVER, LOG, FENCE, EXPLORER, PYTHON, FALLBACK,
  LOCK_FD; the launcher's DISPLAY_TRIES / DISPLAY_PAUSE, new, no old name); the old `WIN10DESKTOP_*` still work.  The Explorer tree: `apps.folder("nfua-explorer")`.
- Alt+F4's box and This PC > Properties name their apps by name (`nfua-taskbar`,
  `nfua-settings`), found when used through `nfua_common.apps`.  Test: `tests/test_phase4.py`.

## Changing things

`~/.config/win10desktop/config.json` holds only what differs from the defaults; every key with
its default and a comment is in [config.py](config.py). **Saving the file changes the running
desktop at once**; a typo can't break it (defaults are used, the error is in the log and in
`win10desktop --status`). Examples:

```json
{
  "wallpaper": { "image": "/home/user/Pictures/sea.jpg", "style": "fill", "color": "#000000" },
  "icon_size": 48,
  "special": { "home": false },
  "label": { "size_pt": 9.375, "smooth": true, "shadow": true },
  "margin": [10, 10],
  "single_click": false
}
```

* `label`: font (`""` = the shell's interface font role, `nfua_common.fonts` "ui", the default since
  wave B2; a family name picks that family), size (9.375 pt = 25 screen px at 200 %), `smooth` (antialiased names, as on the
  old patched xfdesktop; `false` = hard pixels), `shadow`, `lines`, `letter_spacing`.
* `grid`: cell width / height / icon offset per icon size. The 48 px values (76 × 101, icon 3.5
  down) are measured from a real Windows 10 desktop at 200 %; `margin` moves the whole grid
  (`[10, 10]` is where xfdesktop had it).
* `hide_duplicates`: a launcher file that does the same as a built-in icon (the Explorer's
  "This PC" launcher, an old `trash:/` link) is not shown twice; the built-in icon takes its place.
* The Explorer's own switches are followed (hidden files, file extensions, delete confirmation,
  folder previews, menu order). The desktop never writes the Explorer's settings file.
* Files named in `~/Desktop/.hidden` are not shown (as before), nor launchers marked for another
  desktop (`OnlyShowIn=KDE`).

Icon positions are in `~/.config/win10desktop/positions.json`, one layout per grid size
(columns × rows @ cell size), so a resolution that changes for a moment never shuffles the icons:
the other size gets its own copy and the normal one is found again untouched.

## Commands

```
win10desktop                    start it and keep it running (this is what login runs)
win10desktop --status           what it shows right now, as JSON (items, cells, open menus and
                                dialogs, health, config error if any)
win10desktop --reload           read settings and folder again
win10desktop --restart          start the program afresh in place (after editing its files)
win10desktop --quit             stop it (refused while files are being copied; --force)
win10desktop --toggle-icons     Alt+C            (--icons on|off)
win10desktop --set-wallpaper FILE [--style fill|fit|stretch|center|tile|span]
win10desktop --color '#102030'  plain colour
win10desktop --arrange [name|size|type|date]
win10desktop --import-xfdesktop put the icons where xfdesktop had them
win10desktop --personalize      open the Personalize window
win10desktop --next-background  slideshow: the next picture now
win10desktop --get KEY | --set KEY VALUE | --set KEY=VALUE ...   background keys (all or nothing):
    wallpaper.mode               "" (picture when wallpaper.image is set, else colour) | picture | color | slideshow
    wallpaper.style              fill | fit | stretch | center | tile | span
    wallpaper.slideshow.folder   folder path (must exist) or ""
    wallpaper.slideshow.interval_min   1 … 1440
    wallpaper.slideshow.shuffle  on / off
    wallpaper.image              picture file or "" (= Background Picture / Solid colour; recent list updated)
    wallpaper.color              #rrggbb
    wallpaper_hue_shift          off | slow (~5 min) | medium (~2 min) | fast (~1 min) ambient hue shift
    icon_size                    8 … 512 (32 small, 48 medium, 96 large)
    label.font / .size_pt / .smooth / .shadow / .lines / .line_height / .letter_spacing   icon names
    margin                       LEFT,TOP free space at the screen edge, logical px
    middle_click                 command a middle click on the empty desktop runs ("" = nothing; read at each click)
  (a running desktop applies them at once; with none running they go into config.json)
win10desktop --keys [--json]    the table of those keys (README form; --json = kind, default, help,
                                choices for editors such as Settings / NFUA Studio); needs no
                                running desktop and no screen (audit H-30)
python3 install.py --status     is it installed, what does login start
python3 install.py --undo       back to xfdesktop, now and at login
```

Log: `~/.cache/nfua/desktop/desktop.log`. If the desktop crashes its launcher starts it again; after
three crashes in a row it starts xfdesktop instead and says so in a notification and the log.
When xfdesktop (`NFUA_DESKTOP_FALLBACK`) is not installed, as on NFUA OS, it never runs the missing
program: it starts the desktop again after a pause that doubles with each crash in a row
(`NFUA_DESKTOP_RETRY_PAUSE`, 5 s, up to `NFUA_DESKTOP_RETRY_MAX`, 60 s; whole seconds), with one
notification and one log line per run of crashes; a start that runs 30 s or more begins again from
the start (test `tests/test_fallback.py`). This PC (xfdesktop installed) behaves as before.

**No X display yet (exit 75, since 2026-11-26, library 0.2.38).** Taking the lifetime lock arms the
library's display gate (`nfua_common.instance.lock` -> `x11.start_gate`): at the first Qt GUI import
`desktop.py` waits for the X display (up to `NFUA_DISPLAY_WAIT` s, 8) and, when it never answers, exits
75 (EX_TEMPFAIL) with one line ("nfua-desktop: no X display :N after 8 s ...; exit 75 ...", in the log,
since the output goes there once the lock is held) instead of Qt's abort + core. The `launch` keeper
takes 75 as "the display is not there yet", not as a crash: it waits `NFUA_DESKTOP_DISPLAY_PAUSE` s (2)
and starts it again, at most `NFUA_DESKTOP_DISPLAY_TRIES` times in a row (5; a value that is not a whole
number = the default), then ends with exit 0 and a log line ("no X display :N after 6 starts, giving
up"), without starting xfdesktop (it would find no display either). Any other code keeps the old rule:
`xset q` fails = the session ended (exit 0), else a crash. With the log off (`NFUA_DESKTOP_LOG=-`) the
two lines go to stderr. Test: `tests/test_display_wait.py`.

## One desktop per display (since 2026-11-15 on `win10common`)

The desktop does not start without the shared library `win10common` (`instance`,
`qt.instance.QtLineServer`, `cli`, `restart`).

- **Socket**: `$XDG_RUNTIME_DIR/nfua-desktop:0.sock` (one per X display;
  `NFUA_DESKTOP_SERVER` = another name or a full path). One line in, one line out. `STATUS` and
  `PING` are the shell-wide lines; the desktop's own lower-case lines are behind the commands above.
- **Lock**: `nfua-desktop:0.lock` beside it, held for the whole life of the desktop and gone
  with the process (also after a crash). `--restart` hands it to the fresh program, so it is
  never free in between. A socket file left by a killed desktop is taken over only when nobody
  answers on it.
- **A second start never gives a second desktop.** It ends with one line and exit code 0:
  "already running on this display" (the lock is held), or "a desktop holds this display's socket
  and does not answer ... not starting a second one" (also written to the log). Exit code 0 on
  purpose: the `launch` keeper takes any other code for a crash and would start xfdesktop after
  three. To get rid of a desktop that never answers: find its process number
  (`pgrep -af win10desktop/desktop.py`), `kill <that number>` (never by name: `pkill` reaches
  every display), then start `win10desktop` again.
- **`--status`** is `win10common.cli` JSON and the exit code is 0 **also when no desktop runs**:
  read the `running` field. Running: `"running": true, "pid": N`, everything the desktop shows
  (`items`, `selected`, `menus`, `dialogs`, `health`, `jobs`, `window`, `socket` ...) and
  `"settings": {}` (empty on purpose: the settings are the file `config.json`, which the desktop
  watches; there is no `--get` / `--set`). Not running: `{"running": false, "pid": 0,
  "settings": {}}`. A desktop that holds the socket but does not answer: the same with a `note`,
  in under a second.
- Other commands: exit code 0 done, 1 no desktop runs (or it did not answer in 6 s), 3 the
  desktop answered `error: ...` (for one: `--quit` / `--restart` while files are being copied),
  2 unknown option.
- `install.py --now` / `--undo` start the desktop (or xfdesktop) through `win10common.restart`:
  a scope unit `win10desktop-<time>` with the session's own environment (the installer's own
  when the session started it, else that of xfce4-session, xfsettingsd or xfwm4; never one with
  `CLAUDE*` variables).

## How it is put together (for fixing things)

| File | What lives there |
|---|---|
| [desktop.py](desktop.py) | start-up, one instance per display, the commands, what is watched (settings files, the Explorer's settings, the Recycle Bin), `--status` |
| [wire.py](wire.py) | where other processes find the desktop: socket path, lock file, the lines that find `win10common`. No toolkit |
| [bridge.py](bridge.py) | **the link to the Explorer**: imports its modules, the hidden `Host` window, and the three things a desktop does differently (never writes the Explorer's settings, hands "open a window" to the real Explorer, never quits) |
| [view.py](view.py) | the desktop itself: painting, hit testing, mouse, keyboard, rename box, drag and drop |
| [labels.py](labels.py) | how a name is broken into lines. No Qt (`tests/test_labels.py`; on screen at every icon size: `tests/hidden.sh <dir> python3 tests/labels_shot.py`) |
| [layout.py](layout.py) | where icons sit: cells, free cell search, moving groups, auto arrange, one layout per grid size, reading xfdesktop's positions file. No Qt (`tests/test_layout.py`) |
| [menus.py](menus.py) | the desktop menu, the built-in icons' menus, the tidy-up of the Explorer's file menu |
| [personalize.py](personalize.py) | Personalize and Desktop Icon Settings windows |
| [wallpaper.py](wallpaper.py) | background picture in the six fits; reads xfdesktop's background for the take-over |
| [launchers.py](launchers.py) | `.desktop` files: name, icon, hidden rules, twins of built-in icons, renaming, internet shortcuts |
| [fswatch.py](fswatch.py) | inotify (file rewritten in place, renamed) for the Desktop folder and the settings files |
| [config.py](config.py) | all settings with defaults and comments |
| [launch](launch) | start + restart-on-crash + fallback to xfdesktop (or, without it, restart with a growing pause) |
| [install.py](install.py) | the user install (`--now`, `--undo`, `--status`, `--retire-old`) and packaging only: `--system --destdir DIR` ("Package layout") |
| [install.py](install.py) | install / switch / undo |

Things that are good to know:

* **The Host.** `bridge.Host` is a real `explorer.ExplorerWindow`, opened on the Desktop folder
  and never shown (39 ms, 13 MB). `view.DesktopView` is a Qt item view on its file model and its
  selection model, so "the selected files" means the same to both. The Host answers `view()` /
  `file_view()` with the desktop, which is how the Explorer's rename, select-after-paste and
  keyboard code end up acting on desktop icons. Built-in icons are extra rows in that model with
  paths `::pc`, `::home`, `::trash`; `Host.selected_entries()` never returns them, so no file
  operation can ever touch them.
* **What the desktop relies on in the Explorer** is listed and checked by the test section
  `explorerapi` (run it after changing the Explorer). If a method there is renamed, the desktop
  breaks at that point only.
* **Settings are one-way.** This process reads the Explorer's config and re-reads it when the file
  changes, and `core.save_config` is replaced here: two processes saving one file would undo
  each other. One exception: how Properties and the right-click menus are arranged (Properties'
  **Edit** button / "Hide this part", "Edit this menu", dragging parts: `props_order`,
  `props_hidden`, `menu_order`, `menu_hidden`). Such a change made on the desktop is handed to
  the running Explorer, which saves it (`bridge.save_layout`, the Explorer's `PROPS:CFG` request);
  with no Explorer running it is put into a fresh read of the file. `tests/test_savelayout.py`. Things that only make sense with an Explorer window are taken out of the file menu
  (`bridge.MENU_DROP`: Open in new tab, Pin to Quick access, Arrange this menu).
* **Names are drawn 1:1 in screen pixels.** Qt rounds a font on a 2× screen to whole logical
  pixels (24 or 26 px), so the painter is scaled back and a 25 px font is used; text is measured
  with the same font. Icon and name positions match the Windows 10 reference to the pixel.
* **Everything is event driven**: Qt's folder watcher (the Explorer's) for added / removed files,
  inotify for changed and renamed ones, a watcher on the Recycle Bin for its full / empty icon.
  One exception: network shares' bins (audit H-10, 2026-11-26). A share's `.Trash-UID` (made by
  `gio trash`) still counts, but the desktop never watches or looks at a share on the UI thread
  (a sleeping server would freeze it): the Explorer's `extras.trash_full()` takes the shares'
  part from a look on a worker thread and announces a change (`on_trash_full_change`); the
  desktop also asks again every `NET_FULL_TTL` (30 s; local bins only, cheap). Recycle Bin
  Properties builds its list of bins on the worker thread too (`bridge.all_trash_dirs`).
* **Tests fence.** With `WIN10DESKTOP_FENCE=<dir>` set (only the tests do) the desktop refuses any
  file operation outside that folder.
* Programs started from the desktop get its environment, so it must be started from the session
  (login does that; `install.py --now` copies the session's environment, never the shell's).
* Two desktops never run together: if xfdesktop shows up on the same display the new desktop asks
  it to quit and says so in the log.

## Tests

All on a private hidden X server with a private `HOME` (so `~/Desktop`, the Recycle Bin and all
settings are the sandbox's), fakes for the Explorer and for the programs that open files. They
never touch `:0` or the real Desktop folder; the last check of every run compares the real
`~/Desktop` with how it was before.

```
tests/all.sh [workdir] [section…]     real clicks, drags and keys against a real desktop under xfwm4
tests/xfce_session.sh [outdir]        the switch itself in a throwaway Xfce session: install --now,
                                      positions taken over, log out/in, crash fallback, --undo
python3 tests/test_layout.py          the position logic alone (all.sh runs this and the next two first)
python3 tests/test_labels.py          how names are broken into lines
python3 tests/test_savelayout.py      saving Properties / menu layout through the Explorer (offscreen)
python3 tests/test_nettrash.py        a stalled network share never blocks the bin icon, Empty Recycle Bin's
                                      state or Recycle Bin Properties (offscreen; needs the Explorer from H-10)
python3 tests/test_cleannames.py      audit H-39: app font and Personalization heading from the shell's "ui"
                                      font role (bridge.ui_family / ui_font, nfua_common.fonts; never a family
                                      named in the code), own words in user-visible texts, slot
                                      desktop.gpu_settings + migration of a saved choice (offscreen; in all.sh)
python3 tests/test_robust.py          wave B1 (offscreen): copy window links to a phone / camera folder ask the
                                      Explorer for that folder (end to end with the Explorer's own run.py and
                                      stand-in phone when its tree has it, else SKIP), Esc on Personalize /
                                      Icon layouts, late pictures, rename with a broken config.json, imported
                                      layouts checked, & in menu names (in all.sh)
python3 tests/test_b2.py              wave B2 (offscreen, own 1366 x 768 screen): more than 15 icons opened
                                      ask first, the Explorer's item menu order and line symbols on a desktop
                                      file and This PC's menu, Personalize / Desktop Icon Settings / Icon
                                      layouts / Properties fit 1366 x 768 at 100 % (in all.sh)
tests/test_screens.py                 screens plugged in / out (RandR monitors on the hidden screen :100+, run by
                                      all.sh through nfua_hidden): no deleted screen kept, re-flow on the rest
python3 tests/test_display_wait.py    exit 75 (X never answers): the launcher's bounded retry, no fallback,
                                      other codes unchanged, bad values = defaults (stand-in python, xset,
                                      fallback, logger, notify-send); desktop.py on dead display :987 exits 75
                                      with one line (no screen; in all.sh)
```

Sections of `all.sh`: `basics select keys rename open delete menu clipboard move dropin rightdrag
external dragout live wallpaper settings icons showdesktop sizes storm explorerapi altf4 lifecycle
theme taskbar menupos` (menupos: menu placement at the edges with a stand-in 96 px taskbar strut, `tests/strutbar.py`). With no argument `all.sh` also runs `tests/labels_shot.py` (long names at every icon size)
and `tests/xfce_session.sh`, so the shell's sweep (`win10shell --test desktop`) covers them.
Not run by the suite, manual tools: `tests/preview_real.py`, `tests/probe.py`; helpers of the
suite: `shot.py`, `dndpeer.py`, `hidden.sh`, `xfce_session_inner.sh`.
`tests/hidden.sh <dir> python3 tests/preview_real.py` shows a look-alike of the real desktop (same
names, launchers and xfdesktop positions; the real folder is only listed) in `<dir>/preview.png`.
`tests/hidden.sh <dir> <command>` gives the same private screen for trying things by hand
(`tests/shot.py out.png` takes a picture of it, `tests/probe.py '<code>'` runs a few driver
calls). Work dirs must be short paths (sockets live in them): use `~/.cache/w10d-…`.
Keys in tests are pressed by the shell's shared key sender (`win10common.testing.keys`, never
`xdotool key`); `xdotool` is used for the mouse only. The sandbox itself is the shell's one harness
(`win10common` `w10_hidden`, since 2026-11-15): `tests/hidden.sh` only adds the desktop's own parts
(HOME at `<workdir>/home`, the `WIN10DESKTOP_*` / `WIN10EXPLORER_*` test variables with the fence,
xfwm4's Ctrl+Alt+D and Alt+F4, xfsettingsd, the region file in force) and `tests/xfce_session.sh`
runs its three logins inside it (no bus, no window manager of the harness: each login has its own).
The harness blocks the desktop portal and the keyring, replaces the power commands, and ends what a
test left behind. `tests/all.sh` without a workdir removes its work folder after a passed run; a
workdir given by hand is kept.

Also run the Explorer's own tests after changing anything in `win10explorer`.

## Dark / light look (shell-wide mode, key `apps`)
Contract: the shell notes' `theme-mode.md`. The desktop's **menus and dialogs** (right-click menus,
Personalize, Properties, the copy window, message boxes, tooltips, the rename box) follow
`~/.config/win10shell/theme.json`, key `"apps"`, live: `bridge.setup` calls the Explorer's
`explorer.start_look(app)` (its one restyle, `look.apply`), so an open menu or dialog changes at
once and keeps its state. No file = dark = the look as it always was. The **wallpaper, the
icons, their labels, the selection frames and the shortcut arrow never change** with the mode
(fixed colours at the top of `view.py`, as in Windows). The desktop's own interface colours
are pairs in `bridge.DESK_PAIRS`, added to the Explorer's table (`look.PAIRS`) and read when
painting (`K.desk_pick`, `look.styled`); the 24 background swatches are content. The desktop
never writes the theme file. `--status` carries `"theme": "dark" | "light", "theme_which":
"apps"`. Test: section `theme` of `tests/drive.py` (one desktop pinned to light, one following
the file while a menu and Personalize are open; contrast >= 4.5).

## Taskbar on any edge
Contract: the shell notes' `taskbar-geometry.md`. The icon grid lives inside the **work area** the
taskbar writes in `$XDG_RUNTIME_DIR/win10taskbar/geometry.json` (key `workarea`, screen px) and
re-flows at once when the file changes (other edge, other size, the taskbar quits or comes back):
`view.free_area()`, fed by `win10common.taskbar.watch()` (Qt flavour, no polling, no inotify of
its own). Positions are kept per grid size, as for a change of screen. No file, or a library
without `win10common.taskbar` (before 0.1.24): Qt's available geometry, exactly as before.
`--status` shows `grid.taskbar` (the edge, `null` without a file, `"no reader"` with an older
library). Test: section `taskbar` of `tests/drive.py` (stand-in file through
`WIN10TASKBAR_GEOMETRY_FILE`, all four edges, then no file; with an older library it checks that
a file changes nothing). Run it against the dev library: `WIN10COMMON=<win10common-dev worktree> tests/all.sh taskbar`.

## Package layout (NFUA OS M3, 2026-11-27)
`install.py --system --destdir DIR` stages the `nfua-desktop` package (contract K1; the ISO pipeline
runs it as `python3 -I -B install.py --system --destdir DIR`). It runs before anything else in
install.py (no settings folder, no xfconf, no home), writes only under DIR, needs no root or network.
Description and Depends (nfua-explorer, PyQt6, xset, pgrep, xfconf-query): `packaging/package.toml`
(`python3 -m nfua_common.packaging check .`). Staged:
- `/usr/lib/nfua/nfua-desktop/`: the code and `assets/` (not `docs/`, `tests/`, `packaging/`, `*.md`,
  `install.py`, `LICENSE`); wrapper `/usr/bin/nfua-desktop` -> `launch` (the keeper: restart after a crash).
- `/etc/xdg/xdg-nfua/autostart/nfua-desktop.desktop` (`Exec=nfua-desktop`, `OnlyShowIn=XFCE;` in the
  NFUA session's own folder: the plain Xfce session never starts it and keeps xfdesktop).
- `/usr/share/kio/servicemenus/nfua-desktop-wallpaper.desktop`: "Set as desktop background" for pictures
  in the Explorer (it reads `$XDG_DATA_DIRS/kio/servicemenus`).
Not in the package: the xfce4-session start list edit (nfua-session's `xfce4-session.xml` leaves the
stock desktop out of the NFUA session), anything in a home folder. The user install of a development
PC (`install.py`, `--now`, `--undo`) is unchanged: `tests/test_system_stage.py` runs it at the commit
before and now in throwaway homes against a stand-in xfconf-query and compares files, start list,
calls and output. Launchers on the desktop open through `gio launch` (no trust mark needed, so the live
session's "Install NFUA OS" icon opens as it is); a packaged This PC launcher (`Exec=nfua-explorer
"This PC"`) counts as the This PC icon's twin like the development one (`launchers.builtin_twin`).

### A fresh account's defaults (M3 W-DEFAULTS, 2026-11-28)
- **Picture**: a config.json that names no `wallpaper.image` gets `/usr/share/backgrounds/nfua/nfua-crimson-chevron-4k.jpg`
  (package `nfua-backgrounds`, a Recommends) while that file is there (`config.defaults()`); without it the
  default is what it always was (image "", black). `NFUA_DESKTOP_DEFAULT_PICTURE` points elsewhere (tests).
- **First start** (no config.json, no positions.json): xfdesktop's background is taken over only when
  xfdesktop had one (a picture that exists or a colour; `wallpaper.xfdesktop_background()`); with nothing
  set the default stays and nothing is written (before, a black background went into config.json). The
  App Installer launcher `nfua-install.desktop` (package `nfua-install`, found in `$XDG_DATA_HOME` /
  `$XDG_DATA_DIRS` `applications/`) is copied onto the Desktop as an executable launcher, once per account
  (`first-start.json` in the config folder): a shortcut the user deletes stays deleted, a file of that name
  is never replaced, a missing App Installer = no shortcut (`config.FIRST_START_SHORTCUTS`).
- **Middle click** on the empty desktop: default `nfua-presets --wheel` (the Performance Presets wheel;
  `--set middle_click=` = nothing). A config.json that names the key keeps its own value.
- This PC's own config.json names `wallpaper` and `middle_click`, and it has had its first start, so nothing
  changes here: `tests/test_defaults.py` compares its settings under the stored defaults of 629fe68
  (`tests/data/defaults-629fe68.json`) and the new ones, picture installed or not; `tests/test_first_start.py`
  runs the real first start on the hidden test screen.

## Undo

```
python3 <repo>/install.py --undo
```

stops the desktop, removes its login entry, puts xfdesktop back into the login start list and
starts it. xfdesktop's settings and its icon positions were never touched, so the old desktop
comes back exactly as it was; the new desktop's settings and positions are kept for a later return.

## Personalize > Colors (colours.py)
Between Background and Desktop icons, as Windows 10's Personalization > Colors: "Choose your color"
Light / Dark / Custom (Custom shows "Choose your default shell mode" and "... app mode"), "Choose your
accent color" (Settings' swatches, copied: a test compares them with win10settings/iconlook.py as
text), Custom color, Reset to default, "More color settings" (`nfua-settings --page colours`). "Rounded window corners":
ticked = rounded (the radius the frames had before, else 8), unticked = sharp (`nfua-frames --set corner_radius 0`);
the state is read with `--get corner_radius`. Writes
only through `nfua_common.theme.set_mode` / `set_accent` (contract notes/theme-mode.md: the second
writer); live both ways (`theme.on_change`); locked with the reason in a Claude session. The dialog
scrolls when it no longer fits the screen. Test: `tests/test_colours.py` (sandbox theme file).

## Menu icons
Only "Display settings" and "Personalize" carry icons (the user's Settings Sharp `page-display` /
`settings-personalisation`, `assets/menu/` + SOURCE.txt, slots `desktop.menu.*`), in the accent colour,
each device size drawn on its own and snapped below 24 px; third-party entries (NVIDIA) keep theirs.

## No Python Qt message handler
The desktop installs none (2026-11-20): Qt calls a message handler on the thread that warns (a
picture decode thread too), and Python code there needs the GIL while the GUI thread may hold it
inside a Qt call waiting for that thread: a freeze with 0 CPU (found in Photo Viewer). Qt's own
handler writes to stderr (the journal); the portal's noise is switched off by logging category.
`--status` says `python_message_handler: false`. Test: `tests/test_qtwarn.py` (decode threads
warning on purpose while the GUI thread draws svgs, under a watchdog).

## Saved icon layouts (snapshots.py, layoutsdlg.py)
The desktop keeps its icon arrangement by itself in `<config dir>/layouts/` (small JSON files, atomic):
once a day when anything moved, and always just before Sort by, Auto arrange on, Align to grid on, an
icon or screen size change, more than 10 icons coming or going at once, and a restore. Kept: the
newest 20 automatic ones + one per month for a year; named ones (View > Save icon layout...) are never
removed; the same layout is not written twice. View > Restore icon layout: the newest 10 + More... (a
list with a preview of the arrangement; Restore, Rename, Delete, Export..., Import...). Restoring
puts every icon that still exists back (new ones go to free cells; the ones gone are counted), fits a
layout from another screen size, and turns Auto arrange off (a notification says so). Undo arrange
(View, and Ctrl+Z right after an arrange) puts the icons back. A damaged positions.json is rebuilt
from the newest snapshot at start (the broken file kept aside, a notification says so).
Tests: `tests/test_layouts.py`, section `layouts` of `tests/drive.py`.

## Robustness fixes (wave B1, 2026-11-27)
* **Copy window links to phones and cameras**: a copy window started from the desktop runs in this
  process, so its folder links come to `bridge.open_in_explorer` as a location; a phone / camera
  folder (`("dev", root, inside)`) is now asked for by its address (`OPEN\tmtp://...`, own
  `bridge.device_uri`), which the Explorer opens on the device (needs Explorer dev 1b1aafb; an
  older Explorer opens This PC as before). With no Explorer running, `run.py <address>`.
* **Esc on Personalize**: Esc closes through `reject()`, which deletes the window without a close
  event; the clean-up (theme watcher off, the window forgotten) now runs from `done()` too, so
  Personalize opens again (before: never again until a restart). Icon layouts was not affected
  (its list is cleared from `destroyed`).
* **Late pictures**: a background preview that finishes after a newer one is dropped (four worker
  threads: the older could win), and a preview or a recent-picture tile whose widget is gone is
  ignored (`sip.isdeleted`).
* **Screens unplugged**: `view._watched` drops a screen on `screenRemoved` (and any deleted one),
  so no dead Qt screen object is kept and a screen plugged in again is followed once.
* **Rename of a built-in icon with a broken config.json**: `config.set_top` puts the broken file
  aside as `config.json.broken` (as `set_keys` does) and saves the name; before, the rename raised.
* **Imported icon layouts** (and any file in `layouts/`) are checked field by field
  (`snapshots.clean`): places must be two cell numbers in range, sizes / time numbers, names and
  reasons one short line; a file over 4 MB or without one usable place is refused.
* **& in menu names**: saved layout names and `~/Templates` names in the desktop menu have `&`
  doubled (`menus.amp`), so "Q&A" shows as "Q&A", not as a mnemonic.  Since wave B2 the
  Explorer's `act()` doubles it itself (`ExplorerWindow.ACT_KEEPS_AMP`); `menus.amp` then passes
  the name on as it is, so it is never doubled twice.

## Wave B2 (2026-11-27)
* **Many icons opened at once** (M-51): Enter / Open on more than 15 selected icons asks first
  (the Explorer's `confirm_open_many` when it has one) and then opens every one; before, the
  first 15 opened and the rest silently not (`bridge.Host.open_selected`).
* **Menus** (M-45, the Explorer's work): the item menu of a desktop file has Edit with Notepad and
  Open with right under Open and Properties last; the Explorer's tighter gutter and line symbols
  (Cut, Copy, Paste, Delete, Rename, Properties, ...) show in the desktop's item menus and This
  PC's / Recycle Bin's own menus (`bridge.DesktopMenu` derives from the Explorer's `ContextMenu`);
  the background menu stays as in Windows, icons only on Display settings and Personalize
  (`plain_entries`).
* **No font family in the code** (X2): `label.font` defaults to `""` = the "ui" font role
  (`bridge.ui_family()`); `--set label.font=` is accepted and means the same. Personalize's
  previews and recent-picture tiles are drawn at the screen's own scale (no 2.0 constant).
* **1366 x 768** (X5): Personalize, Desktop Icon Settings, Icon layouts and Properties fit at
  100 %; Properties scrolls inside when the screen is too small (the Explorer's `FitScroll`).
