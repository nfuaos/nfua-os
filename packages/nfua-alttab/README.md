# nfua-alttab: Alt+Tab task switcher

A small resident program that takes Alt+Tab from xfwm4 and shows the shell's switcher: a
dark panel in the middle of the screen with one tile per window (small app icon + title, the
window's picture below, white frame on the selected one), most recently used first.

Xfce 4.20 / xfwm4 / X11. Python 3 + PyQt6 for the panel, plain Xlib (ctypes) for everything
else. No extra packages. Local git repo, never pushed. Since 2026-11-15 the plumbing (command
socket + lifetime lock, start / restart as a unit, `--status / --get / --set`, settings file,
test harness) comes from the shared library `nfua_common`; without that folder the
program stops at import with Python's own message.

## What it does

| | |
|---|---|
| **Alt+Tab** (hold Alt) | panel opens, the previous window is selected; **Tab** next, **Shift+Tab** previous, **arrows** move in the grid (Up/Down between rows), **Home / End**; release Alt = switch |
| **quick Alt+Tab tap** | switches to the previous window, the panel never appears (it only shows after `show_delay_ms`, 120 ms) |
| **Alt+Shift+Tab** | opens on the last tile and steps backwards |
| **Ctrl+Alt+Tab** | the panel stays open with all keys up; arrows / Tab move, **Enter** or **Space** switch, **Esc** closes |
| **Esc** | cancel, nothing changes |
| **Delete** | closes the selected window; the grid re-flows |
| **mouse** | hover a tile: close button (X) in its corner; click X or **middle-click** the tile = close that window; click a tile = switch to it |
| which windows | the same as the taskbar: every window on every workspace except skip-taskbar windows, the desktop, docks, splash screens, menus, toolbars. Minimized windows are included and get restored |
| many windows | rows wrap at 90 % of the screen width; the pictures shrink (180 → 48 px high) until all rows fit 90 % of the height |

The small icon is the launcher's icon as on the taskbar button (same matching rules as the
taskbar, own copy in `apps.py`), else the window's own icon.

## Snap Assist

When a window is snapped to the left or right half (or a quarter) of the screen, by dragging it
to an edge / corner or with Super+arrows, the free part of the screen shows the other windows of
this workspace as tiles (the same tiles, live pictures, icons, titles and hover close button as
Alt+Tab, minimized windows included). A click on a tile, or arrows / Tab + Enter, puts that
window into the free part; Esc, a click on no tile, another window becoming active, or the
snapped window moving / closing dismisses it and nothing changes.

* Who sees the snap: xfwm4 snaps (it publishes nothing about it); `edge-grab` notices a
  frame landing exactly on one of xfwm4's tile rectangles and sends
  `snap <window> <area> <work area x y w h>` to this daemon's socket.
* Where the picker goes: a half → the other half; a quarter → the other half, or (when a window
  is already snapped there) the quarter above / below. No picker when that part already holds a
  snapped window, when no other window is on the workspace, while Alt+Tab is open, or for the
  window this program just placed itself.
* Placing: xfwm4's own arithmetic (`work area width / 2`, frame px), the window's
  `_NET_FRAME_EXTENTS` taken off for the client size, maximized state removed, minimized
  restored, then activated. Both frames meet to the pixel (tested with a 92 px taskbar strut).
  Limit: xfwm4 does not know the second window is "tiled" (it was placed, not tiled by xfwm4),
  so dragging it away later keeps its half size instead of restoring the old size.
* Keys: the keyboard is grabbed while the picker shows (like the sticky Ctrl+Alt+Tab panel).
* Cost: nothing new while idle (no timers; one socket line per snap).
* Setting `snap_assist` (default true): `nfua-alttab --set snap_assist false`.

## Task View (Win+Tab) and virtual desktops

Task View, hosted by this same resident process (no new daemon: it reuses the key
handling, the window list, the live pictures and the icons of Alt+Tab; [taskview.py](taskview.py),
[desktops.py](desktops.py)). Virtual desktops are xfwm4's workspaces.

| | |
|---|---|
| **Win+Tab** | opens over the work area (the taskbar stays visible); Win+Tab again or **Esc** closes |
| grid | the windows of the current desktop (minimized ones too), Alt+Tab's tiles scaled to fit, live pictures; hover = close (x); click / **Enter** switches to it; **middle-click** / **Delete** closes it; **arrows** move, Up from the top row goes to the strip |
| strip | **+ New desktop**; with 2 or more desktops one tile each: its name, a small picture (wallpaper of the shell's desktop + its windows where they are). Hover = its windows in the grid; click = switch there (Task View closes); x / middle-click = close that desktop (its windows go to the left neighbour, the right one for desktop 1; later desktops move down with their names); click on the name (or **F2**) = rename in place (Enter keeps, Esc drops; empty = default; closing a desktop, or one going away from outside, while a name is edited drops the edit: the name goes by position) |
| **Tab** | between grid and strip; in the strip arrows + Enter (on "+" = new desktop), Delete closes a desktop |
| drag | a window onto a desktop tile = move it there; onto "+" = a new desktop with it |
| right-click (or **Menu** / Shift+F10) | Snap left / Snap right (windows of this desktop: Task View closes, the window takes the half with Snap Assist's placement, Snap Assist offers the others), Move to > desktops / New desktop, Show this window on all desktops, Close |
| **Win+Ctrl+D / Left / Right / F4** | new desktop (and go there) / previous / next (no wrap, as the original) / close the current one. Inside Task View they work through its keyboard grab; outside they are Xfce shortcuts running `nfua-alttab --desktop new|left|right|close` (~30 ms client start) |
| a click on nothing, another window activated (a taskbar button) | closes Task View; a window that opens by itself while it shows does not |

* Win+Tab is grabbed by this process only when nobody holds it: xfwm4 has `<Super>Tab =
  switch_window_key` on the real desktop, so `--status` shows `"taskview": {"grab": false}` until
  that binding is removed and `nfua-alttab --reload` runs (no retry timer). `--taskview` opens /
  closes it from anywhere (the taskbar's button).
* Taskbar button pressed while open: `$XDG_RUNTIME_DIR/nfua-alttab-taskview.state` (and the old name, see below) holds `open` or
  `closed` (one word + newline, written atomically, only on a change; the start menu's
  state file form). `closed` is written at start (clears a file left by a crash);
  removed on quit (no file = closed). `$NFUA_ALTTAB_TASKVIEW_STATE_FILE` names the one file instead.
* What changes for real: desktop count (`_NET_NUMBER_OF_DESKTOPS`, xfwm4 saves it in xfconf),
  names (xfconf `xfwm4 /general/workspace_names`: xfwm4 ignores a client's `_NET_DESKTOP_NAMES`),
  a window's desktop (`_NET_WM_DESKTOP`, 0xFFFFFFFF = all). Only on the user's click or key.
  Unnamed desktops ("Workspace N" / "Desktop N") show as "Desktop <position>". A new desktop (+ New
  desktop, Win+Ctrl+D, `--desktop new`) always starts unnamed: xfwm4 keeps the trailing names of desktops
  removed from outside in its list, so the list is written first, cut to the new count with the new
  desktop's default name (Wave B2). A desktop name is shown as typed in the window menu's Move to (`&` kept).
* Look: follows the **shell** key of the shell's theme (`nfua_common.theme`), as the original
  10's Task View does since 1903; read at every open and followed live while open (watcher only
  while open). Alt+Tab and Snap Assist stay dark. No compositor here: solid background, no blur.
* Cost: nothing while closed. Open: like the Alt+Tab panel (redirects of the current desktop's
  windows, released on close). The windows of other desktops are unmapped: last picture or icon.
* Measured on the hidden screen: key -> Task View on screen 28 ms with 6 windows (prepare 7 ms).
  The wallpaper for the desktop pictures is read once after the first open (JPEG scaled while
  decoding), then cached.
* Limits: one monitor (the primary screen); xfwm4 does not know a window snapped from the menu is
  "tiled" (as with Snap Assist); a desktop picture of another desktop shows its windows' last
  pictures; no Timeline (left out, as asked).

## Pictures of the windows (the compositor is off)

With no compositor a window's content exists only where the screen shows it. So:

* **Panel closed: nothing is redirected, no timers, no polling.** The only work is on a focus
  change: half a second after a window came to the front one small picture of it is read from the
  screen (shrunk by the X server, ~1.3 ms on the test screen). That picture is what a minimized
  window shows later. Fullscreen windows are skipped.
* **Panel open:** the panel appears first (with the pictures it already has, or a big app icon),
  then each mapped window is asked to keep its own off-screen picture (Composite redirect,
  automatic mode: the screen still shows it as before). The window repaints itself into it,
  Damage reports each change, and changed windows are shrunk by the X server (Render, halving
  steps) and only the small result is read back. So covered windows show their own content and
  the pictures stay live: at most `live_fps` (15) refreshes per second per window, and never more
  than a quarter of the time is spent capturing.
* **Panel closes:** every redirect is undone at once. If the program dies, the X server undoes
  the redirects and the key grabs by itself.
* **Never redirected:** fullscreen windows, borderless windows that cover a whole monitor (any of
  them: the RandR monitors, read at each Alt+Tab; with no RandR monitor list the whole screen), and
  windows that ask to bypass compositing (games keep their direct rendering). If such a window is
  in front when the panel opens it is read once from the screen, otherwise its tile shows the
  last picture or the icon.
* A redirect or Damage the X server refuses (a window that just closed, an error from an earlier
  request arriving with it) is undone at once: the window gets no live picture this time, and no
  redirect or Damage handle stays behind.
* Minimized windows have no content at all: last picture, or the app icon on a plain box.
* If the xfwm4 compositor happens to be on (F12), the same code works on top of it (tested).
  This program never switches the compositor, the refresh rate or G-SYNC.

Limits: a window that was minimized before it ever was in front for half a second has no
picture (icon instead). The focus snapshot shows whatever covers the window at that moment
(an always-on-top window, a menu). A window on another workspace is not mapped, so it shows its
last picture.

## Measured (hidden test screen, Xvfb draws in software; the real GPU was not measured)

| | |
|---|---|
| key press → panel pixels on screen, 15 windows of 3000×1800, no delay | **11–12 ms** median measured from outside (fake key → pixel), 8 ms inside the program; 60 windows: 23 ms |
| on the desktop | the same + the 120 ms quick-tap delay (`show_delay_ms`) |
| CPU while open | about **1 %** of one core for the program with 1 animated + 4 still windows; 62 captures in 4.6 s = 77 ms |
| closed | **0 CPU ticks and 0–1 wake-ups in 6 s**; live on `:0`: 0 ticks in 20 s; one snapshot (~1.3 ms) per focus change, one small request per opened / closed window |
| memory | 68 MB resident (23 MB of it private), unit shows ~25 MB |
| redirecting 15 big windows (software X) | 147 ms: why it happens after the panel is up, a few windows per 16 ms tick |

`nfua-alttab --status` → `last` holds the timings of the newest panel (`work_ms`,
`press_to_panel_ms`, `captures`, `capture_ms_total`), `stats` counts opens / quick taps / snapshots.

## Commands

```
nfua-alttab --status     JSON: running, pid, key grab, last timings, settings; exit 0 also when
                         not running ("running": false)
nfua-alttab --get KEY    one setting
nfua-alttab --set KEY VALUE    (or KEY=VALUE, or K1=V1 K2=V2 ... all or nothing): saved, and
                         applied at once when it runs; exit 1 = refused (unknown key, out of range)
nfua-alttab --restart    after code changes
nfua-alttab --quit       stop (Alt+Tab then does nothing until --start)
nfua-alttab --start      start as the user unit `nfua-alttab` (session environment)
nfua-alttab --reload     re-read the config file
python3 install.py           take Alt+Tab over (link, autostart entry, xfwm4 bindings saved + cleared, start)
python3 install.py --undo    give Alt+Tab back to xfwm4 exactly as it was
python3 install.py --status
```

It runs as the transient user unit `nfua-alttab.service` (`systemd-run --user --collect`,
`Restart=on-failure`, `KillMode=process`, environment taken from the session, no CLAUDE*
variables; `nfua_common.restart`). The command socket is
`$XDG_RUNTIME_DIR/nfua-alttab:0.sock` (one per display), next to it the lifetime lock
`nfua-alttab:0.lock`: a second copy leaves at once. The autostart
entry `~/.config/autostart/nfua-alttab.desktop` runs `nfua-alttab --start` at login. Log:
`~/.cache/nfua/alttab/alttab.log`.

**Alt+Tab is never dead:** a crash restarts it after 1 s. If it crashes 4 times within a minute it
puts xfwm4's own bindings back, shows a notice and stays down. If `install.py` cannot get the
keys it also puts them back.

**Manual undo in one line** (xfwm4's own switcher back; `install.py --undo` does the complete job):

```
nfua-alttab --quit; xfconf-query -c xfce4-keyboard-shortcuts -p '/xfwm4/custom/<Alt>Tab' -n -t string -s cycle_windows_key
```

What `install.py` changes: xfconf channel `xfce4-keyboard-shortcuts`, properties
`/xfwm4/custom/<Alt>Tab` (`cycle_windows_key`) and `/xfwm4/custom/<Alt><Shift>Tab`
(`cycle_reverse_windows_key`) are removed; the old values are kept in
`~/.local/state/nfua/alttab/xfconf-before.json` (never in this folder; an old `backup/xfconf-before.json` here is still read). The Win+Ctrl+D / F4 / Left / Right Xfce commands that ran the old command name now run `nfua-alttab` (old values in `desktop-keys-before.json` next to it; `--undo` puts them back). Super+Tab (`switch_window_key`) is not touched. xfwm4 lets go of the
keys at once and keeps them free across its own restarts.

## Settings

`~/.config/nfua/alttab/config.json` (optional; `nfua-alttab --reload` applies it after a hand
edit; `nfua-alttab --set KEY VALUE` changes one key and applies it at once):

| key | default | |
|---|---|---|
| `show_delay_ms` | 120 | a tap shorter than this never shows the panel; 0 = show at once |
| `thumb_height` | 180 | picture height in logical px (360 on the 4K screen) |
| `live` | true | false = no redirecting at all, only the snapshots |
| `live_fps` | 15 | refreshes per second per window while open |
| `snapshot_on_focus` | true | false = truly nothing while closed (minimized windows then show icons) |
| `this_workspace_only` | false | |
| `sticky` | true | Ctrl+Alt+Tab |
| `snap_assist` | true | Snap Assist after a half / quarter snap (needs edge-grab running) |
| `font`, `font_px` | (empty), 12 | title font (empty = the shell's ui font role, `nfua_common.fonts`); 12 logical = 24 screen px, hard pixels like the rest of the desktop |
| `scale` | 0 | 0 = the desktop's scale: Qt's factor of the session (`QT_SCREEN_SCALE_FACTORS`, 1.5 at 150 %) through `nfua_common.scale.app_scale`, then `GDK_SCALE`, then xfconf; 1–4 in quarter steps overrides it |

## Files

| | |
|---|---|
| [nfua_alttab.py](nfua_alttab.py) | command line, the daemon: key handling, a switch from press to release, live refresh loop, control socket |
| [x.py](x.py) | Xlib through ctypes: key grabs, properties, client messages, Composite / Render / Damage |
| [windows.py](windows.py) | which windows get a tile, order of use, activate / close |
| [thumbs.py](thumbs.py) | the pictures: snapshot, watch (redirect + Damage), capture, release |
| [panel.py](panel.py) | layout of the grid, drawing (the tile painter shared with Task View), mouse, icons |
| [taskview.py](taskview.py) | Task View: overlay, desktop strip, grid, drag, menu, rename, keys |
| [desktops.py](desktops.py) | xfwm4 workspaces: count, names (xfconf), close as the original, move windows |
| [bar.py](bar.py) | the taskbar's geometry file (bar on any edge): the work area Alt+Tab is centred on and Task View covers |
| [apps.py](apps.py) | window → launcher (for the icon) |
| [install.py](install.py) | take over / give back Alt+Tab |
| [oldnames.py](oldnames.py) | the names before the rename (old environment variables, settings folder copy) |
| `win10alttab.py` | stub of the script's old name: runs nfua_alttab.py with the same arguments |

How the keys work: `XGrabKey` on Tab with Alt, Alt+Shift, Ctrl+Alt, Ctrl+Alt+Shift, each also with
Caps Lock / Num Lock / Scroll Lock on. The key is found by keycode, so the layout (US /
Ukrainian) does not matter. On the press the whole keyboard is grabbed until the switch ends; a
25 ms check of the physical Alt key ends the switch even if a release was missed. If another
program holds Alt+Tab the daemon tries again after 200 ms, 1 s, 5 s, then every 30 s (Wave A 2026-11-27; before:
every 2 s forever, ~50 wake-ups / 10 s); the waits start again from 200 ms after a keyboard mapping change, a new
window manager (`_NET_SUPPORTING_WM_CHECK` on the root) or `--reload`, and stop once it holds the key
(`--status` → `"grab": false`, `"grab_retry": {"tries": N, "next_ms": MS}`). Nothing tells it when a plain program
lets go of the key, so then it takes the key at the next try (30 s at most). Test: `tests/drive.py` section `grabheld`.

Taskbar on any edge (2026-11-16, contract `shell notes: taskbar-geometry.md`): `bar.py` reads the
taskbar's geometry file when Alt+Tab or Task View opens (`nfua_common.taskbar.geometry()` when the
library has it, else the file itself; one small read, no watch, no polling). Alt+Tab is centred on
its `workarea`; Task View covers that work area (else `_NET_WORKAREA`), so the bar stays visible on
whichever edge it is. No file or a broken file = as before (Alt+Tab centred on the screen).

Qt's own scaling is off in this process (`QT_ENABLE_HIGHDPI_SCALING=0`): everything is drawn in
screen px times the desktop scale, so text keeps hard pixels and pictures are 1:1. The scale is
read before the daemon drops Qt's variables. Whole scales (100 / 200 %) are plain ints, so they run
exactly the old integer code; 150 / 250 % are a `Scale` (a float whose `v * s` / `v // s` give whole
px, rounded half up), so every box is still whole screen px. (GTK was not used for the panel
because `python3-gi-cairo` is not installed.)

## Tests

```
tests/all.sh                 everything, ~3 min; safe any time
tests/all.sh --only mouse,sticky [--keep]
```

Through the shared harness `nfua-common/nfua_common/testing/hidden.sh` (`nfua_hidden`):
own Xvfb, own D-Bus, own xfconfd and xfwm4, a throwaway HOME (the real `~/.config` is never
read or written); xfwm4's own Alt+Tab / Alt+Shift+Tab / Super+Tab bindings are seeded in the
sandbox (`--wm-key`), so the run does not depend on what the live desktop has installed. Dummy
windows (`tests/fakewin.py`); keys through `nfua_common.testing.keys` (XTest, the harness's own
Xvfb only), the mouse and the one latency press by XTest on that private display
(`tests/drive.py` refuses `:0`). `install.py` and `--undo` run against the sandbox's xfconf,
autostart folder and bin folder. 168 checks: install, quick tap, stepping, mouse (hover, X,
middle click, click), Delete, minimized windows, covered windows show their own content, live
refresh, 15 and 60 windows + timing, window filter, fullscreen windows left alone, Ukrainian
layout, Num / Caps Lock, Ctrl+Alt+Tab, Snap Assist (with the real edge-grab binary, a 92 px
strut dock and xfwm4's tile keys seeded: keyboard and drag snaps, Enter / arrows / click / Esc /
click outside, minimized window, quarter, opposite half taken, one window, setting off), Task View
(Win+Tab grab only after xfwm4's binding is gone, 6-window grid, timing, + New desktop, drag to a
desktop, hover preview, keys, Delete, menu pin / unpin, rename into xfconf, close a desktop, light
look live from the theme file, Snap left + Snap Assist, desktop click, `--desktop` commands,
Win+Ctrl+D / F4, Enter / Esc / click on nothing, nothing left running), scales 100 / 150 / 250 / 200 %
(Qt's factor beats the GDK integer, the config overrides, Alt+Tab and Task View in whole px at each;
pictures `scale-*-alttab.png` / `scale-*-taskview.png` in the shots folder), the taskbar on each
edge (a strut dock + stand-in geometry file: Alt+Tab centred on the work area, Task View covers it,
bar still visible, no file / broken file = as before; screen pictures `edge-*-alttab.png` /
`edge-*-taskview.png`), zero work while closed, `--restart`, kill -9 with the panel
open, crash loop → xfwm4's bindings back, xfwm4 restart, `--undo` (exact values, xfwm4 holds
Alt+Tab again); then stepping / minimized / live once more with the sandbox xfwm4's compositor
on (switched on through the sandbox xfconf: `--compositor=on` alone is ignored while
`use_compositing` is false). Result line: `N passed, M failed`.
`tests/measure_capture.py` (through `nfua_hidden`) times the capture steps alone.

Not seen on the real screen yet (rule: tests only on hidden screens): the look on the 4K
monitor, speed on the real GPU, behaviour with real apps (Chrome, mpv, games).

## Names before the rename (NFUA phase 4, until the final clean-up)

Everything is under the new name; the old ones still work for one release, all in [oldnames.py](oldnames.py):

| old name | why it is still there | who still uses it |
|---|---|---|
| `win10alttab.py` (stub) | the running unit, autostart entries and links made before the rename start this path | live unit until its restart; nfua-shell `apps.toml` / `units.toml` exec lines |
| `~/.local/bin/win10alttab` | no longer made by install.py (wave 2c, 2026-11-21); one still there is left alone (the coordinator removes it); the Win+Ctrl desktop keys that ran it are moved to `nfua-alttab` | nobody in this repo |
| socket `win10alttab:0.sock`, lock `win10alttab:0.lock`, `win10alttab-taskview.state` in `$XDG_RUNTIME_DIR` | **retired (audit H-29, 2026-11-26)**: never created, served or written; a stale one an older build left is removed once at the daemon's start while nobody holds the old lock (`oldnames.retire_runtime`) | nobody: edge-grab tries `nfua-alttab:0.sock` first; the taskbar watches the new state file first (its watcher still makes an empty old-name file of its own, a taskbar matter) |
| `$WIN10ALTTAB_*` variables | read when `$NFUA_ALTTAB_*` is not set | old test scripts |
| `~/.config/win10alttab` | copied once to `~/.config/nfua/alttab` at the first start (`paths.migrate`); install.py renames the old folder `win10alttab.migrated-<date>`, `--undo` gives it its name back | nobody (Settings goes through `--status / --set`) |

Not moved here: the old autostart file name (install.py replaces it with `nfua-alttab.desktop`; nfua-shell
`apps.toml` still lists `win10alttab.desktop`).

## Package (distro, NFUA OS M3)
`python3 -I -B install.py --system --destdir DIR` writes the package `nfua-alttab` (architecture all) under DIR
and nothing else: the code in `/usr/lib/nfua/nfua-alttab/` (no old-name stub, no `backup/`), the command
`/usr/bin/nfua-alttab` and the NFUA session's login entry `/etc/xdg/xdg-nfua/autostart/nfua-alttab.desktop`
(`nfua-alttab --start`, `OnlyShowIn=XFCE;`). No xfconf step: the NFUA session's shortcut table (nfua-session)
already has no xfwm4 Alt+Tab / Alt+Shift+Tab / Super+Tab bindings, and the Win+Ctrl+D / Left / Right / F4
desktop keys are `[[hotkey]]` rows of `packaging/package.toml` (K2: Depends, summary, description).
Test: `tests/system_stage.py` (in the suite; stages with a fresh HOME exactly as the ISO pipeline does, checks the file list, wrappers, entries, the K2 file and that the real HOME, /usr and /etc stay unchanged). The user install above is unchanged.
