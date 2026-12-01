# xfwm4-patch: rounded bottom window corners (2026-11-20, experiment)

User: "rounded can be only top or bottom too?" → "Yes, try the patch". The theme rounds the top
corners itself (`corner_radius`, transparent corner pixels → XShape). The bottom corners need the
window manager: stock xfwm4 4.20 always adds the whole client rectangle to the frame's shape
(`frame.c frameSetShape`), so nothing at the bottom can be cut.

## The patch (`0001-bottom-corner-radius.patch`, 9 files, ~235 changed lines, base xfwm4 4.20.0 = Ubuntu 4.20.0-1build1)
- new themerc key `bottom_corner_radius=R` (device px, 1..64; missing / 0 = stock behaviour) and new
  theme pieces `bottom-{left,right}-round-{active,inactive}` (R x R, only the border ring opaque);
- `frameRoundBottomWanted`: decorated, rectangular (no client shape), not shaded, maximized either way,
  tiled or fullscreen, larger than the arc. Those windows get the round pieces (`frameCornerPixmap`, used
  for the corner size, shape mask and background) and `frameCutBottomCorners` subtracts the quarter-circle
  outside pixels of both bottom corners from the frame shape (same hard-pixel rule as the theme's top
  corners). The client is a child of the frame, so its corner pixels are clipped too;
- the two bottom corner windows are raised above the client once per window (the client is normally on top
  of every frame piece), so the border ring runs along the arc over the client's corner; their shape is
  the ring only, the rest of the client stays visible and clickable;
- when the choice changes (maximize, tile, shade, fullscreen and back) the frame redraws its corners;
- **Top corners, option C (user's pick 2026-11-20, "Patched WM (C)"): buttons at the border.** Stock xfwm4
  can only round the top corners with buttons inset by R (the close button floats away from the corner, the
  user's report), because one close pixmap serves normal and maximized windows and `maximized_offset` is
  clamped at 0 (a close pixmap with the arc cut leaves a notch in the screen corner when maximized; the
  prototype sheet showed it). The patch adds `top_corner_radius=R`, `rounded_button_offset=N`,
  `<button>-round-<state>` and `top-{left,right}-square-<state>`: windows with rounded corners
  (`frameRoundTopWanted`, the same windows as for the bottom) put the buttons at rounded_button_offset (0)
  and the button at the corner uses its `-round-` variant (arc cut in, border ring drawn), so hover / pressed
  red follows the arc; the theme's plain top corner pieces keep their arc, so the frame shape follows from
  the masks. Windows that stay square (tiled, vertically maximized, shaded) use the square top pieces with
  the buttons at the border; maximized windows keep maximized_offset and the plain close button (flush in
  the screen corner; a click in the corner pixel closes it). Look sheet `../docs/xfwm4-patch-topright-sheet.png` (A = stock
  today, C = patched; active / inactive / hover / pressed / maximized; dark + light; R 8 / 12).
- `xfwm4 --version` adds "NFUA bottom corner radius: Yes" and "NFUA uncomposited fullscreen clear: Yes". `install.sh` and `build.sh` read those lines from the
  binary file (`grep -aF`), not by running `--version`: xfwm4 opens the X display before it parses its
  options, so the old probe failed with no display ("cannot open display", "is not the patched xfwm4") and
  reached the real screen when the caller had `DISPLAY=:0` (2026-11-27). `tests/xfwm4wrapper.sh` runs with
  no display at all and checks that a stock binary is refused.
- The stock xfwm4 neither knows the key nor loads the `*-round-*` files: **one theme works with both**,
  the stock one just keeps square bottom corners.

## Patch 2 (`0002-fullscreen-clear-uncomposited.patch`, 4 files)
Fixes the zero-compositor fullscreen / full-monitor borderless launch "double taskbar / frame shift" glitch
(strictly guarded by `!compositorIsActive (c->screen_info)`, so composited mode has zero overhead/change):
- **Initial map (`src/client.c clientFrame`)**: when a client maps directly into `_NET_WM_STATE_FULLSCREEN`
  (or full-monitor borderless `WINDOW_NORMAL`), `c->frame` is created at `(frameX, frameY)` with
  `bit_gravity = ForgetGravity` and `background_pixel = BlackPixel` (when `c->depth != 32`) so unpainted
  fullscreen clients never inherit shifted desktop/taskbar pixels.
- **Runtime transition (`src/netwm.c clientUpdateFullscreenState`, `src/client.c clientApplyMWMHints` /
  `clientMoveResizeWindow`)**: on decorated → fullscreen or decorated → undecorated full-monitor borderless
  transitions, `clientPrepareUncompositedUnframe` / `clientFinishUncompositedUnframe` briefly grab the
  server, save `c->window`'s `bit_gravity`, temporarily set `ForgetGravity` on `c->window` (without
  touching `c->window`'s `background_pixel` or `background_pixmap`) and `ForgetGravity` (+ `BlackPixel`
  for non-32-bit frames) on `c->frame`, run the reconfigure (`MoveResize` skips bit-blitting old
  `(+left, +title_h)` pixels to `(0, 0)`), paint `c->window` black once via a transient `GC`, flush,
  and immediately restore `c->window`'s saved `bit_gravity` and `c->frame`'s `StaticGravity`.
- **`src/main.c`**: preserves `"NFUA bottom corner radius: Yes"` and appends
  `"NFUA uncomposited fullscreen clear: Yes"`.

Theme side: `make_theme.py` writes the keys and pieces whenever `corner_radius > 0` (no new setting):
`bottom_corner_radius`, `top_corner_radius`, `rounded_button_offset=0`, `bottom-*-round-*`,
`top-*-square-*` and `<edge button>-round-*` (the last button of the right part and the first of the left
part of `button_layout`, except the app icon). Every file the stock xfwm4 reads is byte-identical to before
(themerc only gains the three keys it ignores); with `corner_radius 0` the output is identical.

## Build (`build.sh [BUILD_DIR]`, nothing installed on the host)
Source from Launchpad (checked against the .dsc's SHA-256), the build dependencies as `apt-get download`
-dev packages unpacked with `dpkg -x` into a private sysroot (their `.so` links point to the host's own
libraries), Debian's compiler flags (`dpkg-buildflags`, hardening=+all), `common/` + `src/` only. Output in
`~/.cache/nfua-xfwm4-build/out/`: `xfwm4-nfua`, `xfwm4-stock` (same source unpatched) and `BUILT_FOR`.
Same feature set as the package (startup notification, XSync, Render, Xrandr, Xpresent, compositor,
epoxy; no XI2, like the package), no missing libraries (`ldd`).

## Tests (hidden displays :100 and up only, never the live WM)
- `tests/bottomcorners.sh [workdir [binary]]`: private 4K Xvfb + D-Bus + XDG_CONFIG_HOME (`tests/env.sh`),
  stock `/usr/bin/xfwm4` and the patched binary take turns with `--replace` there. Xlib (`tests/solidwin.c`),
  GTK3 and Qt6 clients; themes at corner_radius 0 / 8 / 12 and a light look at 8 / 12.
  `tests/corners.py` reads the frame's bounding XShape (exact arc or nothing) and the screen pixels (cut
  pixels show the desktop, ring drawn, client inside). Checks: stock = square at every radius; patched R0
  = square and the screen pixel-identical to the stock WM's; patched R8 / R12 = exact arcs on all clients,
  active + inactive, dark + light; maximize / restore, resize, shade / unshade, fullscreen, vertical maximize,
  tile by title drag and back; 200 resizes (still round, RSS growth < 3 MB); edge-grab's zone outside the
  corner and xfwm4's own ring corner window resize; compositor on; the wrapper starting the real binary.
  Option C: top arcs exact on all clients (active, inactive, close hover / pressed, dark + light, R 8 / 12),
  the hovered / pressed close button reaches the border, maximized and tiled windows square with the close
  button flush, a click in the screen's corner pixel closes a maximized window, the stock WM keeps today's
  inset buttons. Sheets: `$W/shots/topright-sheet.png`, `../docs/xfwm4-patch-looksheet.png` (bottom corners).
  Look sheet: `$W/shots/` (`tests/cornershot.py`: the four corners 6x).
- `tests/xfwm4wrapper.sh [workdir]`: the wrapper with stand-in binaries (crash = exit status 139, nothing
  reaches the journal) and `install.sh` into a throwaway HOME.

## Deploy plan (NOT done; the coordinator decides with the user)
1. `build.sh` (already built here) → `install.sh` (user space only): `~/.local/lib/nfua-xfwm4/{xfwm4,BUILT_FOR}`
   and the wrapper as `~/.local/bin/xfwm4`. xfce4-session starts `xfwm4` by name and the session PATH starts
   with `~/.local/bin` (checked on the live session, read only), so the next login uses it.
2. Switch now (optional): `xfwm4 --replace` in the session environment (systemd-run with an autostarted
   app's environment, no CLAUDE* variables), with the user's OK.
3. Theme: rebuild/install with the current settings (`make_theme.py --apply`) so the installed theme has
   `bottom_corner_radius` and the round pieces (the live theme was built before this change).
4. `check-patches`: `check-patches-nfua-xfwm4.patch` (for the check-patches repo, `patch -p1` there) adds
   the read-only entry `nfua-xfwm4`: OK when the installed xfwm4 package equals
   `~/.local/lib/nfua-xfwm4/BUILT_FOR`, NOT NEEDED when the patched xfwm4 is not installed, OVERWRITTEN
   (a warning, also from the apt hook's `--quiet`) when they differ; `--fix` never rebuilds, it prints
   "rebuild by hand: build.sh, then install.sh". Checked on a scratch copy (live: OK; sandbox: NOT NEEDED /
   OVERWRITTEN) and check-patches' own tests/run-tests.sh with it applied: 52 passed, 0 failed.
- Wrapper fallbacks to `/usr/bin/xfwm4`: patched binary missing; `~/.config/nfua/xfwm4/use-stock` exists;
  package version ≠ BUILT_FOR; two crashes within 30 s in one login (marker in `$XDG_RUNTIME_DIR`). It runs
  the patched binary as a child with argv0 `xfwm4`, forwards signals, records crashes and exits with the
  same status; xfce4-session restarts it (xfwm4 asks for RESTART_IMMEDIATELY). It never restarts the WM
  itself. Each fallback: one journal line (tag `nfua-xfwm4`, Event Viewer) + `$XDG_RUNTIME_DIR/nfua-xfwm4/log`.
- Undo: `install.sh --undo`, then `/usr/bin/xfwm4 --replace`.

## Risks / limits
- A self-built window manager: a crash costs the window frames until the session restarts it; two in 30 s
  → stock for the login. The patch only touches frame drawing / shaping; the rest is the package's code.
- After every xfwm4 package update the binary must be rebuilt (the wrapper uses the stock one meanwhile).
- App content in the corners: each bottom corner loses the quarter-circle outside pixels plus the ring,
  R = 16 px (corner_radius 8 at 200 %): 53 px cut + the 2 px ring per corner. Status bars / scroll bars
  that reach into the corner lose those pixels (the reference desktop does the same).
- The bottom corner windows sit above the client: X clips the client there (a few px²); GL apps drawing
  directly lose the fast unclipped path only at those corners. Fullscreen / maximized windows have none.
- The cut-out pixels belong to nothing: a press there reaches the window below (edge-grab's zone starts
  outside the frame rectangle). xfwm4's ring and edge-grab's outer zone both resize (tested).
- Windows with their own shape (`CLIENT_FLAG_HAS_SHAPE`), CSD / frameless windows, maximized, tiled,
  shaded and fullscreen windows stay exactly as with the stock WM.
