# edge-grab

KWin-style invisible resize zone for xfwm4 (2026-11-13). The patched KWin had an 8 px grab
zone (5 px outside + 1 px border + 2 px inside); xfwm4 resizes only on the visible frame border
(2 px with the dark theme of that time, `xfce-move/xfwm4-theme`). edge-grab adds 6 px outside
every resizable window, so border + zone = 8 px.

How: XInput2 raw motion (sampled ≤ every 8 ms) → if the pointer is within 6 px outside a
resizable normal/dialog window's frame and no higher window is under it, one InputOnly
override-redirect window (resize cursor) is mapped over that piece, stacked directly below the
frame. A left press there becomes `_NET_WM_MOVERESIZE`, so xfwm4 does the resize itself
(snapping, size limits). Corners: 24 px from each frame corner. Skipped: maximized, fullscreen,
minimized, docks/desktop/menus, windows xfwm4 doesn't allow to resize, while a button is held.

xfwm4 detail: it grabs the pointer with the time of the last event it saw; the ClientMessage
has no time and our press set a newer grab time, so the grab failed. edge-grab writes a dummy
root property (`_EDGE_GRAB_TIME`) first, whose PropertyNotify refreshes xfwm4's time.

Build `./build.sh` (needs libx11-dev, libxi-dev, libxrandr-dev, libxfixes-dev). `~/.local/bin/edge-grab` → binary here.
Autostart `~/.config/autostart/edge-grab.desktop` (OnlyShowIn=XFCE), Autoruns Tuner item
`edge-grab` (group Xfce session). Env (since v6, see below): `EDGE_GRAB_SCALE`, `EDGE_GRAB_FRAME`,
`EDGE_GRAB_OUT`, `EDGE_GRAB_IN_TOP`, `EDGE_GRAB_CORNER` (device px; defaults from the shell scale),
`EDGE_GRAB_DEBUG=1`. Cost: ~3 MB RSS, no measurable CPU over 800 pointer moves.
Tests (private Xvfb + xfwm4 only, never :0): `source tests/hidden-env.sh` then
`tests/edgetest.sh` (right edge and corner drags resize, 10 px out does nothing) and
`tests/edgetest2.sh` (zone hidden where another window covers it; CPU), in the same shell (they
use the DISPLAY hidden-env.sh set). Test X servers use display :100 and up, never :0-:99 (LightDM
needs :1.. for Switch user, :99 is Claude's own browser): hidden-env.sh tries :100, :101 ...
(Xvfb does not search upward by itself) and every test script refuses a display below :100. Note: `xdotool getwindowgeometry` reports client corners
shifted by the frame under xfwm4; use the frame (xwininfo) for test coordinates.
Undo: delete the autostart file, `pkill -x edge-grab`.

## v2: half / quarter snapping (2026-11-13)

- **Drag snapping** is xfwm4's own `tile_on_move` (left/right edge = half, corners = quarter,
  top centre = maximize, dragging a snapped/maximized window away restores its size with the
  pointer kept proportionally on the title bar). It was dead because `wrap_windows` was on
  (xfwm4 never tiles while wrapping is enabled); set to `false` (one workspace, so wrapping did
  nothing anyway). Before-copy of all xfwm4 settings: `backup/xfwm4-before-win10-snap-2026-11-13.txt` (old file name kept: history).
  Undo: `xfconf-query -c xfwm4 -p /general/wrap_windows -s true`.
- **Vertical maximize** (edge-grab): drag a window's top edge to the top of the work area, or
  its bottom edge down to the taskbar → light-blue outline of the full-height window; release
  → the window goes back to its pre-drag size and gets `_NET_WM_STATE_MAXIMIZED_VERT`, so a
  title-bar drag later restores the size from before the edge drag (as on the reference desktop).
  Double-click a top/bottom edge toggles it. Corners (24 px) don't trigger it. Works on the
  invisible zone and on xfwm4's own border (XInput2 raw button events + frame geometry check:
  the opposite edge must have stayed put, so a title-bar move never counts).
- Test: `tests/snaptest.sh` (15 checks on a private Xvfb + xfwm4; `source tests/hidden-env.sh` first).
  v1 source: `backup/edge-grab.c.v1`.

## v3: top of the title bar resizes (2026-11-13)

User report: dragging the top to the screen top didn't stretch the window. The log showed the
press 3 px *inside* the title bar: the dark xfwm4 theme of that time had no top resize handle, so
that was a move. Like the reference desktop (and the patched KWin's 2 px inward zone), the top `IN_TOP` = 4 px
of every frame now resize: a strip covering just that band is stacked directly *above* the frame
(outside pieces stay below it); left/right 24 px of the band are the corners. Env
`EDGE_GRAB_IN_TOP` (0 = off). `EDGE_GRAB_DEBUG=1` now logs only edge presses/release decisions
(journal of the unit), `=2` also every pointer sample. snaptest.sh: 18 checks (+ band → full
height, 10 px in still moves). v2 source: `backup/edge-grab.c.v2`.

## v4: a click raises the window; no stuck resize (2026-11-14)

User report: "when the resize thing is up and I left click on it, it doesn't put the window back
to the top". Two faults, both reproduced on a hidden display:
- `_NET_WM_MOVERESIZE` neither raises nor focuses, unlike a press on a real border, so a press
  in the zone of a window lying behind another left it behind. The press now sends
  `_NET_ACTIVE_WINDOW` (source 2) first.
- The resize was handed to xfwm4 on the press. For a plain click the release came before
  xfwm4's pointer grab, xfwm4 never saw it and kept resizing with no button down: the window
  followed the pointer until the next click. Now edge-grab keeps the press itself (strip gets
  `ButtonMotionMask`, `sample()` leaves the strip alone meanwhile) and hands the resize over only
  after `DRAG_START` = 3 px of movement; a click only raises. For a drag released right after
  the hand-over, 40 ms after the raw release edge-grab tries a pointer grab: if xfwm4 still holds
  one with no button down it gets `_NET_WM_MOVERESIZE_CANCEL` (xfwm4 keeps the size reached).
- Test `tests/raisetest.sh <workdir> [binary]` (11 checks; uses the frames repo's `tests/env.sh`
  = private Xvfb + throwaway xfwm4 with the real theme): click raises + focuses, drag raises +
  resizes, no following after a click or a 5 px drag. The old binary fails 6 of them.
  Before-copies: `backup/edge-grab.c.before-raise-on-press-2026-11-14`, `backup/edge-grab.bin.…`.

## v5: Snap Assist report (2026-11-15)

For the task switcher's (nfua-alttab) Snap Assist. xfwm4 does the snapping (drag to an edge / corner,
Super+arrows) and publishes nothing about it, so edge-grab watches frame ConfigureNotify events
(it already gets them): a frame whose new rectangle is exactly one of xfwm4's tile rectangles of
`_NET_WORKAREA` (halves: `full_w / 2` wide, full height; quarters: half of that height) and whose
previous one was not → 150 ms later (re-armed while a button is down), if the rectangle still
matches and the window is the active one, one line goes to the task switcher's socket
`$XDG_RUNTIME_DIR/nfua-alttab<display>.sock` (since phase 4; the old `win10alttab<display>.sock` only when nobody listens on the new one) (`/proc/self/fd` route when the path is too long):
`snap <client> <left|right|topleft|topright|bottomleft|bottomright> <wa x y w h>`. No answer is
read; nobody listening = nothing happens. No timer exists unless a frame just landed in a tile
rectangle. Env `EDGE_GRAB_SNAP=0` turns it off, `EDGE_GRAB_SNAP_SOCKET` names another socket.
Also: SIGTERM / SIGINT / SIGHUP are now blocked outside `pselect()` (a signal that came while
busy was lost before a wait without timeout and edge-grab did not quit; seen in the tests).
Tested by nfua-alttab's `tests/all.sh` (section `snap`). Before-copies:
`backup/edge-grab.c.before-snap-assist-2026-11-15`, `backup/edge-grab.bin.before-snap-assist-2026-11-15`.
Restart on the live session (it is an autostart program, no unit): start the new binary as a
unit with the old one's environment (no CLAUDE* variables), then end the old one by its pid:

```
old=$(pgrep -xu "$USER" edge-grab); mapfile -d '' E < <(grep -zv '^CLAUDE' /proc/$old/environ); systemd-run --user --collect --unit=edge-grab "${E[@]/#/--setenv=}" "$HOME/.local/bin/edge-grab" && kill "$old"
```
(or log out and in). The binary at `~/.local/bin/edge-grab` is already the new one; the running
copy keeps the old code until then.

## Taskbar on any edge (2026-11-16)

Contract `notes/taskbar-geometry.md` (shell notes): the taskbar can sit on any screen edge. No code
change was needed: edge-grab reads the root window's `_NET_WORKAREA` (which xfwm4 derives from the
bar's strut, on whichever edge) each time it needs it, never polling. So vertical maximize triggers at
the **work area's** top / bottom (the bar's inner edge, not the screen edge under the bar) and fills
the work area, and the Snap Assist report gives xfwm4's tile rectangles inside the work area.
xfwm4's own drag snapping already tiles into the work area on every edge.
Test `tests/edges.sh [workdir]` (private 4K Xvfb + throwaway xfwm4 through the frames repo's
`tests/env.sh`; stand-in bar `tests/edgedock.py EDGE` = a dock with a strut, sized in device px):
at bottom / top / left / right, the work area, top- and bottom-edge vertical maximize, left / right
snaps inside the work area and the Snap Assist line, and a screen picture per edge
(`$W/shots/edge-<edge>.png`, via `tests/shot.py`). 28 checks.

## v6: reference-sized zones from the visible edge; Chrome (2026-11-16)
User reports: dragging Chrome's top edge to the top of the screen maximized it vertically only
sometimes, and pressing a pixel just inside a window's top did not resize, only the outer ones.
- **Cause:** zones were fixed device px measured from xfwm4's frame: 6 px outside, 4 px (2 logical)
  inside the top. Chrome draws its own frame. xfwm4's frame then is Chrome's invisible shadow
  (`_GTK_FRAME_EXTENTS`, 10 px on each side here, 8,8,0,8 on the live one), and Chrome resizes from
  part of that shadow only. Without a top shadow (live stable, Canary) it does not resize from inside its
  top at all. So most presses on Chrome's real top edge were never resizes, and edge-grab never
  watched them for the vertical maximize. The live "handed over, nothing resized" press was not a
  hand-over failure: the pointer moved 3 px sideways and 0 px up.
- **Reference** (the reference system, build 19045, on the 2nd PC, `GetSystemMetricsForDpi`):
  SM_CYSIZEFRAME + SM_CXPADDEDBORDER = 4+4 / 5+6 / 5+8 / 6+10 = **8 / 11 / 13 / 16 px** at 96 / 144 /
  192 / 240 dpi (caption 23 / 34 / 45 / 56; WS_OVERLAPPEDWINDOW top frame 31 / 45 / 58 / 72).
  The reference has no invisible border above a window, so the top resize strip is the window's own top
  FRAME px; left, right and bottom resize from FRAME px outside.
- **Now:** FRAME = round(4 S) + round(3 + S) device px for the shell scale S (`EDGE_GRAB_SCALE`, else
  `~/.config/nfua/shell/scale.json` (the old `~/.config/win10shell/scale.json` as a read fallback), else the screen's own
  scale (below); 13 px at 200 %); corner = 12 S. The zone is measured from
  the window's visible edge (the frame minus `_GTK_FRAME_EXTENTS` for client-side decorated windows):
  FRAME px outside on all sides, plus the top FRAME px inside. The strip covers only zone pixels, so a
  press below the band still moves the window or drags a Chrome tab. xfwm4's own 2 px border still
  resizes too.
- The vertical maximize counts a drag only when the height changed and the opposite edge stayed
  within 24 px. A window moved to the top (title bar, tab strip) never triggers it; xfwm4's own full
  maximize on a move is xfwm4's.
- Tests: `tests/pixels.sh` presses and drags every pixel from FRAME+3 outside to FRAME+2 inside
  across all four edges and four corners. It runs on Chrome stable, Chrome Canary (throwaway
  profiles) and an xfwm4-framed Qt window. It checks that a resize cursor shows exactly over the
  pixels that resize, one shape per axis. `tests/chrome-vmax.sh` drags the top edge to the top of
  the work area from 13 px outside to 12 px inside: left / middle / right, slow / fast, exact /
  overshoot, plus tab-strip and title drags that must not maximize. Both use
  the frames repo's `tests/env.sh` (Xvfb :100+, the real theme and xfwm4 settings). The tests find the
  frames repo next to this one (`../nfua-frames`), or at `$NFUA_FRAMES_DIR`.

## v7: work area per monitor (2026-11-19, NFUA hardware portability audit)
- **Bug:** every work-area check read `_NET_WORKAREA`, which spans ALL monitors. On a second or
  differently sized monitor the vertical maximize trigger (bottom edge never reached), its preview
  (height of the whole screen) and the Snap Assist tile match (halves of the whole screen, so no
  snap was ever reported, and a whole-screen half was reported as one) were wrong.
- **Now:** the work area of one monitor, worked out like xfwm4 itself (placement.c `clientMaxSpace`,
  client.c `clientNewTileSize`): the RandR 1.5 monitor at a point (else the nearest by centre) minus
  the strut rectangles of the docks (`_NET_WM_STRUT_PARTIAL`, else `_NET_WM_STRUT`; hidden windows
  skipped) that cut into it. The vertical maximize uses the monitor of the dragged window (its frame
  centre at the press), Snap Assist the monitor of the frame's centre. Tile rectangles follow xfwm4's
  rounding: left / top = full / 2, right / bottom = the rest (odd work areas). Cached; refreshed on
  window map / unmap / configure, `_NET_WORKAREA` changes and RandR screen / CRTC / output changes.
  **One monitor (or no RandR 1.5): `_NET_WORKAREA` exactly as before** (this PC unchanged).
  Build now also links `-lXrandr` (libxrandr-dev). Before-copy: `backup/edge-grab.c.before-per-monitor-workarea-2026-11-19`.
- **Test** `tests/multimon.sh [workdir [binary]]` (14 checks): the private 4K Xvfb split into two
  RandR monitors of different sizes by `tests/setmon.c` (MA 2560x2160 with the stand-in taskbar,
  MB 1280x1024 beside it, dead space below MB): Snap Assist halves / quarters on both monitors with
  their own work areas, a whole-screen half is no snap, vertical maximize + preview height on MB from
  the bottom and the top edge, MA's bottom edge at the bar. The v6 binary fails 10 of the 14.
  Limit: Xvfb has one output and GTK (so xfwm4) only counts monitors that own one, so xfwm4 itself
  still sees a single monitor there; its own tiling / maximize height on MB is not tested (that needs
  a 2-output X server: Xephyr or the Xorg dummy driver, not installed).

## v8: keep the visible size over a compositor switch (2026-11-20)
User: "when i go max beauty there is those hidden border of chrome etc when compositor turns on. Is it
possible to clean that invisible border so switching compositor not changing window size?"
- **Cause:** client-side decorated windows keep an invisible shadow margin inside their X window while a
  compositor runs (`_GTK_FRAME_EXTENTS`). Chromium-style apps change the extents and keep the X geometry
  (the visible window shrinks / grows by the margin); GTK-style apps resize the X window by the margin
  (the visible window shifts).
- **Now:** edge-grab watches the owner of `_NET_WM_CM_S<screen>` (XFixes), so every path that turns
  xfwm4's compositor on or off counts (Presets' Max beauty, F12, Settings, xfconf). On a switch every
  client that is not maximized either way and not fullscreen remembers its visible rectangle (X geometry
  minus extents, from the events BEFORE the switch). When its extents change within 3 s, edge-grab sets
  the geometry to that rectangle plus the new extents (`_NET_MOVERESIZE_WINDOW`), once, after 120 ms
  without further changes (GTK resizes in steps). One correction per window per switch, then nothing.
  Extents changes outside a switch window are never touched (Chrome drops its extents on maximize /
  unmaximize). The correction is never reported to Snap Assist. Zones follow extents changes at once.
- **Maximized one way (xfwm4's tiles, the vertical maximize): left to xfwm4.** xfwm4 ends that state on
  any configure request, even one with only x / width, and the restore size would be lost. xfwm4 itself
  refits such a window's height to the new extents (visible y / height kept); its horizontal margin is
  not kept (known limit).
- **Setting** (on by default, read at every switch, no restart): `$XDG_CONFIG_HOME/nfua/edge-grab/settings.json`
  `{ "keep_size_on_compositor_switch": false }` turns it off; env `EDGE_GRAB_KEEP_SIZE=0` turns it off for
  the process. `EDGE_GRAB_DEBUG=1` logs `compositor on/off: ...` and one `keep 0x…: extents … frame … -> …`
  line per correction. SETTINGS-MAP row (for the Settings chat's §7 edge-grab table):
  `| Keep window size when the compositor turns on / off | "keep_size_on_compositor_switch" in ~/.config/nfua/edge-grab/settings.json (env EDGE_GRAB_KEEP_SIZE=0 = off) | bool | true (default, no file) | settings.json | edit file | next compositor switch (no restart) | SAFE | edge-grab.c "Keep the visible size"; README v8 |`
- **xfwm4's own shadow** (`show_frame_shadow`), checked on a hidden display with the real settings: xfwm4
  draws its shadow around the whole X window of a CSD window with a 24-bit visual (Chrome started while
  no compositor ran) and none around a 32-bit (ARGB) one. Chrome picks its visual when the window is
  created, and a 24-bit Chrome cannot make its margin transparent: whatever it draws there is opaque.
  The live Chrome (2026-11-20) is 24-bit with extents 32,32,20,64, so with the compositor on it shows
  its opaque margin plus xfwm4's shadow around it: the thick dark rim. edge-grab cannot change a
  window's visual; see the report for the options.
- **Real Chrome / GTK3 on Xvfb:** neither changes its extents on a switch there (Chrome picks the frame
  once, at window creation; no GPU on Xvfb), so the test uses stand-ins for the behaviour seen live and
  checks the real ones are left exactly where they are.
- Test `tests/compswitch.sh [workdir [binary]]` (76 checks): private 4K Xvfb + its own xfwm4 under a
  private D-Bus with its own runtime folder AND its own XDG_CONFIG_HOME (the frames repo's `tests/env.sh`);
  every toggle refuses to run unless the bus and config folder are the test's. Stand-ins
  `tests/csdwin.c` (chrome: same X geometry, extents set / cleared; chromedel: property deleted; gtk:
  window grows / shrinks), `tests/wmstate.py` (maximize states). Visible rect unchanged to the pixel
  after off, on, off, on; one correction per window per switch; geometry stable afterwards; vertical
  maximize kept; maximize / unmaximize (also right after a switch) never corrected; no Snap Assist line;
  the setting off / back on without a restart; a real GTK3 CSD window, an xfwm4-framed window and a real
  Chrome (throwaway profile) untouched. The v7 binary fails 17 of the 76.
  Before-copy: `backup/edge-grab.c.before-compositor-keep-2026-11-20`. Build now also links `-lXfixes`.

## v9: no invisible borders (2026-11-20)
User (after trying Chrome's "Use system title bar and borders"): "can we make this border like 0 px and
maximize x and minimize reappear? only for chromes". So: Chrome keeps its own frame (buttons in the tab
strip, no xfwm4 title bar) but draws no invisible shadow margin.
- **How:** Chromium (Chrome, Electron) and GTK draw that margin only when the window manager lists
  `_GTK_FRAME_EXTENTS` in the root `_NET_SUPPORTED` (Chromium `X11Window::CanSetDecorationInsets`
  → `WmSupportsHint`; GTK `gdk_x11_screen_supports_net_wm_hint`). edge-grab takes that one atom out at
  its start and again whenever the property changes (xfwm4 writes the list only at its own start, so
  after an xfwm4 restart), and puts it back when it quits or the setting is turned off. xfwm4 itself
  keeps reading every client's extents (maximize, tiling, placement unchanged).
- **Result** (hidden display, real Chrome 157, custom frame): a Chrome window opened while the atom is out
  has `_GTK_FRAME_EXTENTS` 10,10,10,10 = its plain painted frame (2 px line, 6 px light, 2 px line at
  200 %, opaque to the X edge), instead of 44,44,38,50 of transparent shadow; the same geometry and
  extents with the compositor on or off, so nothing changes size on a switch and there is no rim to
  show dark. GTK3 CSD windows open with no extents at all. Those already open BEFORE keep their margin
  until their next frame update (a maximize / unmaximize converts them) or until they are reopened:
  restart Chrome once after deploying. Picture: `testlogs-v9/borders-before-after.png` (Xvfb does not
  blend alpha, so the old margin shows black there in both modes).
- **Not Chrome only:** every app using the hint follows (Electron apps such as the Claude app, GTK3 /
  GTK4 CSD, Firefox's GTK frame). They draw their plain frame instead, which is the same goal.
- **Setting** in `$XDG_CONFIG_HOME/nfua/edge-grab/settings.json`: `"no_invisible_borders": false` turns it
  off (re-read at each compositor switch and each `_NET_SUPPORTED` change; at the next edge-grab start
  otherwise); env `EDGE_GRAB_NO_INVISIBLE_BORDERS=0`. SETTINGS-MAP row:
  `| No invisible window borders (Chrome / GTK draw no shadow margin) | "no_invisible_borders" in ~/.config/nfua/edge-grab/settings.json (env EDGE_GRAB_NO_INVISIBLE_BORDERS=0 = off) | bool | true (default, no file) | settings.json | edit file | next compositor switch or edge-grab restart; apps: newly opened windows | SAFE | edge-grab.c "No invisible borders"; README v9 |`
- The v8 size keeping stays as the fallback for apps that still draw margins (windows opened earlier).
- Test `tests/borders.sh [workdir [binary]]` (27 checks; private Xvfb + its own xfwm4, bus, runtime
  folder and XDG_CONFIG_HOME): atom out while running, after off / on toggles and after `xfwm4 --replace`;
  old Chrome / GTK windows keep the margin, new ones do not (alpha read with `tests/winpix.c`); new
  Chrome geometry + extents unchanged through off, on, off, on; xfwm4 maximize / restore / vertical
  maximize (visible = work area); old Chrome converts after maximize / unmaximize; setting off → atom
  back, on → out; edge-grab quit → atom back, rest of the list intact. Helper `tests/netsupported.py`.

## Fixed unit name (2026-11-20, notes/briefs/fixed-unit-names.md)
edge-grab now always runs as the user unit **`nfua-edge-grab`**, "Window edge resize and snapping"
(no more `edge-grab-<n>` from restarts, no unit-less process from the autostart).
- `edge-grab-start [--start | --restart | --stop | --status]` (Python, through `nfua_common.restart`:
  the desktop session's environment, never a Claude shell's; `systemd-run --user --collect`,
  Restart=on-failure; detached fallback without a user manager). `--start` (the autostart) does nothing
  when an edge-grab already runs on the session display; `--restart` ends every copy there by pid
  (old numbered units, the old autostart process) and starts exactly one; `--stop`; `--status` (JSON).
  Finds the library installed, at `$NFUA_COMMON`, in the repo next to this one (`../nfua-common`), or at the old `$WIN10COMMON` (read fallback).
- `edge-grab.desktop` (repo copy of the autostart file): `Exec=sh -c 'exec "$HOME/.local/bin/edge-grab-start" --start'`.
- Deploy (coordinator): link `~/.local/bin/edge-grab-start` → this folder's `edge-grab-start`, copy
  `edge-grab.desktop` over `~/.config/autostart/edge-grab.desktop` (same file name, so the Autoruns Tuner
  item stays), then `edge-grab-start --restart` from the session (or `nfua-shell --restart edge-grab` once
  its units table maps it). The old restart one-liner above is replaced by `edge-grab-start --restart`.
- Test `tests/startunit.sh [workdir [binary]]` (13 checks) in the library's test mode
  (`$NFUA_COMMON_RESTART_TEST`: unit calls recorded, never systemd) on a private Xvfb + xfwm4; checks the
  real units and the live edge-grab are untouched.

## NFUA phase 4, wave 1 (2026-11-21): new names
- Library: `$NFUA_COMMON`, then `../nfua-common`; `$WIN10COMMON` only as a read fallback (`edge-grab-start`).
- Shell scale: `$NFUA_SHELL_SCALE_FILE`, then `~/.config/nfua/shell/scale.json`; the old `$WIN10SHELL_SCALE_FILE`
  and `~/.config/win10shell/scale.json` are read only when the new ones are missing.
- Tests find the frames repo at `$NFUA_FRAMES_DIR` or `../nfua-frames`.
- Snap Assist goes to the task switcher's new socket `nfua-alttab<display>.sock` first; the old
  `win10alttab<display>.sock` (still served by nfua-alttab 04499b4 for one release) only when nobody listens on
  the new one (`tests/snapsock.sh`, 3 checks). Kept old names: that fallback, `$WIN10COMMON` and the old scale
  file / variable (read fallbacks). No config folder, command link or runtime name of edge-grab's own is old (its unit
  is `nfua-edge-grab`, its settings `~/.config/nfua/edge-grab`). Root-owned names: none.

## Idle cost: event-driven caches (2026-11-26, NFUA Part 2 Wave A)
`nfua-shell --doctor`'s idle check (voluntary context switches of the main thread in 10 s while nobody
touches keyboard or mouse; limit 5) showed edge-grab at 40 to 1472. Every X round trip (a question the
program waits for) is a wake-up; there was no polling timer, but:
- **Cause:** any window event anywhere (a tooltip shown far away, a hidden toolkit window moved, a
  notification) set "resample": one XQueryPointer plus a full re-read of the window tree: the client
  list, an XQueryTree walk per client, one XGetWindowAttributes per root child (94 on the live desktop),
  the extents of every frame, and the work area (two more questions on every ConfigureNotify, through
  Snap Assist's tile check). About 100 wake-ups per event. The rest of the 1472 was pointer motion
  (the user at the desk): about 1.5 wake-ups per raw motion event, the event itself plus at most one
  sample per 8 ms; unchanged (it is the zone tracking itself).
- **Now:** edge-grab keeps what it knows from the events themselves: the root children's rectangle,
  map state and class (asked once per new window; an event older than the answer is ignored by its
  serial), every client's frame, `_NET_FRAME_EXTENTS` and `_GTK_FRAME_EXTENTS` (from ReparentNotify and
  the client's PropertyNotify), and the pointer position of the last sample. A window event re-samples
  only when it can change what is under the pointer: the window's old or new rectangle, grown by the
  zone depth, holds the last known pointer position, or the strip is shown, or the position is unknown.
  A rebuild is then one XQueryTree (the stacking order). With one monitor the work area is re-read only
  on `_NET_WORKAREA`, `_NET_CLIENT_LIST` or RandR changes (several monitors: also after window events and
  dock strut / state changes). Zones, snapping, vertical maximize, Snap Assist, size keeping and the
  borders setting behave as before.
- **Remaining wake-ups:** one per batch of X events edge-grab selects (root window structure and
  property changes, client property changes, raw pointer input); none while nothing happens, also with
  the pointer resting in a zone (strip shown). Timers exist only right after pointer motion (8 ms
  sampling), a resize hand-over (40 ms stuck check), a frame landing in a tile (150 ms Snap Assist) and
  a compositor switch (3 s size keeping).
- **Measured** (private 4K Xvfb + xfwm4, 90 hidden root windows, wake-ups in 10 s, old -> new):
  quiet 0 -> 0, a far tooltip shown + hidden 222 -> 2, three hidden windows moved twice 231 -> 2,
  pointer resting in a zone 0 -> 0. Pointer motion: 1000 raw events in 2 s = 1527 -> 1527.
- Test `tests/idlewake.sh [workdir [binary]]` (9 checks; stand-in `tests/idleload.c`): the four 10 s
  phases above (limit 5 each, `IDLE_LIMIT` to change) plus: a far tooltip leaves a shown strip alone, a
  window moved away from / back under the resting pointer hides / shows the strip without pointer
  motion. The old binary fails "tooltip" and "hidden".

## Start without an answering X display (2026-11-26, NFUA Part 2 Polish)
A start while X is slow (sign-in) or restarting (the unit's Restart=on-failure after X went away) used to
print "edge-grab: no display" and exit 1 at once, which systemd restarted 1 s later until its start limit
(5 in 10 s) left the unit failed. Now (`xwait.h`, the C form of the library's `x11.wait_for_display`):
- XOpenDisplay every 0.25 s for up to `NFUA_DISPLAY_WAIT` seconds (8; 0 = one try). The first good try's
  connection is the program's own: a normal start costs what it did before.
- When it never answers: one line `edge-grab: no X display :N after 8 s (...)`, then up to
  `NFUA_EDGE_GRAB_DISPLAY_TRIES` further waits (5) `NFUA_EDGE_GRAB_DISPLAY_PAUSE` seconds apart (2), then a
  give-up line and **exit 0**: the unit's Restart=on-failure leaves it (inactive, not failed), no loop, no
  core. With `NFUA_EDGE_GRAB_DISPLAY_TRIES=0` it exits **75** (EX_TEMPFAIL) after the first wait, for an
  outside restarter. No DISPLAY, a name that is not a display, or (inside a test harness, `$NFUA_HARNESS`)
  a display below :100: exit 75 at once, no wait. Other exit codes and the unit (`edge-grab-start`) are
  unchanged.
- X gone while it runs: Xlib's own IO error handler ends it with exit 1 (no signal, no core); the unit then
  starts it again 1 s later and that start waits as above.
- Limit: a server that accepts the connection but never answers still blocks inside XOpenDisplay (as before).
- Test `tests/displaywait.sh [binary]` (13 checks, run by `tests/scalefile.sh`): dead display :900+ (exit 75
  after ~1 s, one line, no signal; 2 retries then exit 0), no DISPLAY / a harness display below :100 at
  once, a private Xvfb started 1 s late is taken, a normal start prints nothing, Xvfb killed while running =
  exit 1. All runs with core limit 1 byte.

## Lost zone press; edge drag cost (2026-11-27, NFUA Wave B1)
- **Lost press:** a press on the strip is kept pending until the strip's own ButtonRelease (click) or 3 px of
  motion (hand-over). When the strip's implicit grab ended before the release (the strip unmapped or made
  unviewable while the button was down, or the grab taken by someone else), that release went elsewhere and the
  pending press stayed set for good: `sample()` returned early at every pointer sample, so the zones no longer
  followed the pointer (the strip stayed where it was, or stayed gone) until the next press on the strip. Now the
  raw button-1 release (XInput2 2.2 delivers it whatever grab is active) and a `LeaveNotify` of the strip in
  grab / ungrab mode end a pending press as a click (`zone_lost()`; `EDGE_GRAB_DEBUG=1` logs
  `pending zone press ended (...)`). A normal click and a drag behave as before.
- **Edge drag cost:** while a top / bottom edge was held (vertical maximize watch), every raw motion event ran
  `drag_motion()`: one XQueryPointer round trip each, plus two more near the trigger. Now raw motion only marks
  it, and it runs with the pointer sample, at most once per 8 ms. Measured (private 4K Xvfb + xfwm4, 1000 raw
  motions at 1000 Hz): no button 1255 wake-ups, edge held 2230 before -> 1403 now.
- Test `tests/pressgrab.sh [workdir [binary]]` (14 checks, its own suite `nfua-shell --test edge-grab:pressgrab`
  since Wave B2; `tests/idlewake.sh` no longer runs it; stand-ins
  `tests/idleload.c` and `tests/jiggle.c`, XTest motion that refuses displays below :100): press, strip unmapped
  from outside, release: the strip is shown again at another edge, a click there does not resize, a drag does;
  1000 motions with the top edge held cost at most the hover cost + 250 wake-ups; the top edge dragged to the top
  of the work area still shows the preview and maximizes vertically. The previous binary fails 6 of the 14.

## Wave B2 (2026-11-27): a fresh user's scale comes from the screen, not a fixed 2
- **Was:** with no `scale.json` (a fresh install before Settings writes one) or one without a valid `"scale"`, the zones
  were sized for 200 % whatever the screen: 13 px strips and 24 px corners on a 1366x768 or 1080p laptop panel.
- **Now:** the same rule as `nfua_common.scale.default_shell_scale()` (0.2.33): `$NFUA_SHELL_SCALE_DEFAULT` (the
  harnesses), else `fit_scale` of the widest connected monitor: its EDID from `/sys/class/drm/<connector>/edid`
  (`$NFUA_SYSROOT` for tests; else the RandR 1.5 monitor, else the X screen), density / 96 dpi in 25 % steps,
  1 .. 3, at least 720 logical pixels high, no believable size: 2 from 2000 px high, else 1. It is read once the
  display is open (`EDGE_GRAB_DEBUG=1` prints `scale from the screen (EDID): …`). A `scale.json` still wins:
  this PC (scale 2) is unchanged.
- The vertical maximize preview outline follows the same scale: 4 S device px (8 at 200 %, as before here; was a
  fixed 8, so 8 px at 100 %).
- Test: `tests/scalefile.sh` (30 checks now): no-display / harness default / invalid file, then a private Xvfb
  (:170 and up) with stand-in EDIDs: 15.6" 1366x768 = 1, 15.6" 1080p = 1.5, 27" 4K = 1.75, a disconnected 4K
  connector ignored, the widest of two decides, no size + 2160 px = 2, no EDID = the RandR monitor, a scale file
  still wins, the outline 4 px at 100 % / 8 px at 200 %. The previous binary fails 12 of the 30. Real laptop panels: NOT verified on real hardware here.

## Package (distro, NFUA OS M3)
`install.py` exists only for the package: `python3 -I -B install.py --system --destdir DIR` writes `nfua-edge-grab`
(architecture amd64) under DIR and nothing else: `/usr/lib/nfua/nfua-edge-grab/edge-grab` built there from
`edge-grab.c` (same flags and libraries as `build.sh`; the tracked binary of this folder is not shipped),
`edge-grab-start`, the command `/usr/bin/nfua-edge-grab` (= `edge-grab-start`: `--start|--restart|--stop|--status`)
and the NFUA session's login entry `/etc/xdg/xdg-nfua/autostart/nfua-edge-grab.desktop` (`nfua-edge-grab --start`,
`OnlyShowIn=XFCE;`; the name NFUA Startup's catalog uses). No `[[hotkey]]` rows. Any other `install.py` use
prints its text and exits 2: the development PC keeps the hand deploy of "Fixed unit name".
Test: `tests/system_stage.py`, run at the end of `tests/startunit.sh`.

## Perf P0-2: fullscreen / monitor-covering gate and `resizable()` cache
- Tracks `_NET_ACTIVE_WINDOW` plus active window `_NET_WM_STATE`, `_NET_WM_WINDOW_TYPE`, `_GTK_FRAME_EXTENTS`, geometry changes (`ConfigureNotify`/`MapNotify`/`UnmapNotify`/`DestroyNotify`), and RandR monitor layout changes.
- When the active window has `_NET_WM_STATE_FULLSCREEN` or covers a whole RandR monitor (ignoring `_NET_WM_WINDOW_TYPE_DESKTOP`, `_NET_WM_WINDOW_TYPE_DOCK`, minimized windows, and own strips/previews), `edge-grab` unselects `XI_RawMotion` (`XISelectEvents` with an empty mask on root) and unmaps the InputOnly strip so raw mouse packets cause 0 wake-ups during 1k-8k Hz gaming.
- Immediately reselects `XI_RawMotion` and restores normal strip tracking when the active window leaves fullscreen/monitor coverage or focus switches to a normal window.
- Caches `resizable(win)` in a 128-entry LRU table invalidated on `WM_NORMAL_HINTS`, `_NET_WM_STATE`, `_MOTIF_WM_HINTS`, `_NET_WM_ALLOWED_ACTIONS`, `_NET_WM_WINDOW_TYPE`, active-window changes, and `DestroyNotify`/client removal.
- Test: `tests/fullscreen.sh` (23 checks, chained from `tests/pressgrab.sh`; stand-in `tests/gatewin.c`).
