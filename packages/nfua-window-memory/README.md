# nfua-window-memory

Remembers where hotkey-launched windows were and puts them back. Made for Xfce, because
xfwm4 has no window rules of its own (2026-11-13). The program is `nfua-window-memory`; the old
command name `window-memory` is the same program (a link, compat alias until phase 4), so the
user's own launchers keep working unchanged.

- `nfua-window-memory track NAME --pid PID|--class REGEX [--restore]`: waits for the window,
  optionally moves it to the saved spot, then saves its spot each time it is moved or resized,
  until it closes. Maximized, fullscreen and minimized states are not saved. One recorder per
  window; the last window moved or resized wins. (Until 2026-11-13 it was one recorder per NAME
  held by a lock: with an older window minimized, every later launch was neither placed nor saved.)
  `--class` matches the WM_CLASS instance, case ignored (as xdotool's search did).
- `nfua-window-memory mpv-geometry NAME`: `WxH+X+Y` for mpv `--geometry` (xfwm4 reads mpv's
  position as the frame corner, which is what the state file holds).
- `nfua-window-memory browser-args NAME` (old name `chrome-args`, the same): `--window-position` /
  `--window-size` in logical px at the desktop's real scale: `$NFUA_WINDOW_MEMORY_SCALE`, then Qt's variables (`QT_SCREEN_SCALE_FACTORS`, which
  the sign-in step sets to the shell scale), then `GDK_SCALE`, then the taskbar file's `scale` (the
  scale in force, fractional too), then Xfce's window scaling factor x its font DPI / 96, then the
  shell setting, else 1. At a whole scale each number is divided and cut, as always. At 125 / 150 /
  175 % each edge is mapped to the logical number Chrome turns back into the nearest screen px
  (Chrome uses the enclosing rectangle: left / top floored, right / bottom rounded up), so a spot
  comes back within 1 px per edge and stays put launch after launch.

Fractional scales (Wave B, 2026-11-26): before, the numbers were divided and cut, which made a Chrome
window creep left / up and shrink by up to 5 px (125 %) / 7 px (175 %) over six launches; and with no Qt
variable (a program started outside the session) the scale came from Xfce's window scaling factor alone,
which is only the whole part at a fractional scale (1 at 150 %: the sign-in step puts the rest in the font
DPI, 144), so Chrome got screen px. The taskbar file's `scale` now comes before Xfce's factor, and Xfce's
factor is multiplied by its DPI / 96. Saved spots themselves are screen px and never depend on the scale.
Chrome's rounding was measured with Chrome on a private screen with a private XSETTINGS daemon (DPI 120 /
144 / 168, factor 1); `tests/edges_test.py` replays it (six launches at each scale) and checks the whole
scales give the old numbers exactly.

Shared library (Wave C, 2026-11-26): with nfua_common 0.2.37 or newer (`nfua_common.require`), Qt's / GDK's
variables, Xfce's scale (`scale.from_xfconf`: the factor x /Xft/DPI / 96, the same rule) and the shell setting
come from the library. window-memory also runs without the library (the taskbar file and the scale then come
from plain fallbacks here, `xfce_scale` among them), so that one fallback stays; an older library is logged
(`nfua-window-memory.log`) and treated as none, a launch never fails over it. Tests: `tests/edges_test.py` (stand-in
libraries 0.2.37 / 0.2.36; 102 checks).

## Event-driven, no helper programs (Wave B2, 2026-11-27)
Until now the recorder ran `xdotool getwindowgeometry` + `xprop _NET_WM_STATE` + `xprop _NET_FRAME_EXTENTS`
every 0.5 s for as long as its window lived (measured on a private Xvfb + xfwm4: 6 fork + 8 exec per second per
tracked window with the session's xdotool wrapper, 5 + 5 without it), and the wait for a new window polled
`xdotool search` every 20 ms. Now everything goes through libX11 (ctypes) on one X connection:
- the wait for the window listens to the root window's `_NET_CLIENT_LIST` (PropertyNotify; without such a window
  manager: SubstructureNotify) and to a new window's MapNotify; a `--pid` that ends first is seen at once
  (`pidfd`), the rest of the wait wakes at most once a second until `--timeout`;
- the recorder selects StructureNotify on its window and on the window manager's frame around it (a frame move
  tells only the frame) and on nothing else; it sleeps in `select()` with no timer while nothing happens and saves
  0.2 s after the last move / resize event (at most every 0.5 s while a move goes on), then reads the spot with a
  few X requests; it ends on the window's DestroyNotify;
- the numbers are exactly what was saved before: X / Y by xdotool 3.20160805's rule (for a window in a frame:
  its offset in the frame added to its root corner once more), minus the `_NET_FRAME_EXTENTS` border, so every
  saved spot and every launcher behaves as before; libX11 is opened by its soname (no `ldconfig` run).
Measured after (same private screen): 0 fork, 0 exec and 0 wake-ups in 10 s idle, 0 fork / exec over 10 moves.
Tests: `tests/track_test.py` (a private Xvfb :100 and up + a throwaway xfwm4 + stand-in clients
`tests/xclient.py`; strace counts the recorder's fork / exec / wake-ups; `NFUA_WM_TEST_PROGRAM=<file>` runs it
against another build: the old one fails the 4 fork / exec checks).

## Names and state folder (Wave B2, 2026-11-27)
State `$XDG_STATE_HOME/nfua/window-memory/spots/NAME` (`~/.local/state/nfua/window-memory/spots/NAME`) = frame x,
frame y, client width, client height [left top]. Until 2026-11-27 the spots were in `~/.local/state/window-memory/`:
the first run of any command (or `nfua-window-memory --migrate`, or `install.py`) MOVES that folder (one rename,
nothing copied, nothing goes stale) and leaves a relative link at the old path, so an older build, the user's
launchers, a settings page or a preload shim that read the old path still see and write the same files. The mark
`.migrated-from` (next to `spots/`) says where from and that the link was made; a run that stopped between the move
and the link makes the link next time; a fresh account gets no old path at all. An old path that is itself a link,
or a new folder on another file system, is copied instead and the old path left as it is. The log is
`~/.local/state/nfua/window-memory/nfua-window-memory.log`. Variables: `NFUA_WINDOW_MEMORY_SCALE / _SCREEN /
_MONITORS / _XRANDR`; the old `WINDOW_MEMORY_*` names are read when the new one is unset (the new one wins).
No unit and no autostart exist (the recorder is started per window by the user's launchers), so there is none to
rename. `install.py` (user space, no root): `~/.local/bin/nfua-window-memory` and the old name both link to this
folder's program, the spots are moved; `--dry-run` changes nothing, `--status` (JSON), `--undo` puts the two links
back as they were (record in `.../nfua/window-memory/install.json`; the spots stay, the old path stays a link). A
plain file at either path is left alone; refused as root and inside a test harness with the real home. Tests:
`tests/names_test.py` (screenless, throwaway homes: alias, variables, move / link / stopped run / copy cases,
8 launches at once, install / dry run / status / undo / guards). Until apps.toml has rows of their own,
`tests/edges_test.py` runs `names_test.py` and `tests/app-test.sh` runs `track_test.py` (`NFUA_WM_SPLIT=1` = not).

The spot format: frame x, frame y, client width, client height.
NAME must be a plain file name (Wave B1, 2026-11-27): an empty name, `.`, `..` or one holding `/` is refused
with exit 2 and one line on stderr by all three commands (before, `../x` or `/abs/path` read and wrote files
outside the state folder). Each recorder writes through its own `NAME.tmp<pid>` (two windows of one name no
longer share one temp file). The pre-map listener frees the two strings `XGetClassHint` hands back for every
new window (they leaked while `track --class --restore` listened). Tests in `tests/edges_test.py`: refused
names, the temp file, a stand-in libX11 for the frees and 40000 lookups on a private Xvfb (:100 and up).
A saved spot is pulled back inside the real X screen (libX11's display size;
`$NFUA_WINDOW_MEMORY_SCREEN=WxH` overrides). With no display the size is unknown and only the
taskbar's work area applies (no guessed 3840 x 2160).

Needs libX11 (no xdotool / xprop since Wave B2). Without libX11 or a display, `track` exits 1 with a sentence
saying so; `mpv-geometry` / `browser-args` still print the spot. Errors (no display, a missing xrandr, a time-out)
go to stderr and the log (once per process for the same text; the file rolls over at 256 KB). A window that closed
is not an error.

Taskbar on any edge (2026-11-16, contract `notes/taskbar-geometry.md` in the shell notes; per monitor since
2026-11-26, audit H-25): with a taskbar geometry file, a saved spot is moved (and shrunk if needed) to stay
inside the work area of the monitor it belongs to (the one its frame overlaps most, else the nearest), whatever
edge the bar is on, the bottom included. The bar's monitor gives the file's `workarea` (the monitor minus the
bar), every other monitor counts whole, so a window on a second monitor stays there (before, a bottom bar was not
clamped at all and a top / left / right bar pulled every spot onto the first monitor). The monitors come from
`xrandr --listmonitors`, once per launch (`$NFUA_WINDOW_MEMORY_MONITORS="WxH+X+Y ..."` overrides,
`$NFUA_WINDOW_MEMORY_XRANDR` names the program); unknown monitors (no display) = only a spot on the bar's monitor is kept out from under the bar. No
file or a broken file = the spot exactly as before. The file is read once per launch
(`nfua_common.taskbar.geometry()` when the library has it, else the file itself); no watch, no polling. Test:
`python3 tests/edges_test.py` (screenless, stand-in files at all four edges + none + broken, two stand-in
monitors at every edge, a stand-in xrandr, the scale sources, a stand-in xfconf-query, 125 / 150 / 175 / 200 %, the screen size, no xdotool; 97 checks).

Which windows are remembered is up to the user's own launchers (in `~/.local/bin` or wherever
the hotkeys point); nothing about them lives in this project. Neutral examples:
- `examples/app-window NAME URL`: a browser `--app` window (`browser-args` + `track --class
  --restore --fork`, the class being the URL's host).
- `examples/mpv-window NAME [mpv args]`: mpv (`mpv-geometry` + `track --pid $$`). mpv windows get
  `--auto-window-resize=no` once a spot is saved, so the window keeps its size between files
  (video letterboxed).
- An app that places its own window before mapping (e.g. through an LD_PRELOAD shim reading the
  state file) can use `track NAME --pid PID` to record only.
Forget a spot: delete its state file. The launchers as they were before window-memory are in the
git history only (`backup/*.before-window-memory`, removed in the NFUA personal clean-up).
Tested on a private Xvfb + xfwm4 with plain mpv and ungoogled-chromium --app.

No jump for Chrome app windows (2026-11-13): with Chrome already running, Chrome ignores
`--window-position` and asks for its own saved spot, which is stale under xfwm4 (Chrome never
learns about WM moves: it kept 10,31 logical = top-left edge), so the window showed up there and
was moved afterwards. `track --class --restore --fork` now listens on the root window
(libX11 via ctypes), catches the new window by WM_CLASS before xfwm4 maps it and moves it while
still invisible; `--fork` returns once listening, so the launcher starts Chrome after that.
xfwm4 puts the *frame* corner at a new window's asked spot (it ignores Chrome's static gravity),
so the pre-map move and `chrome-args` both give the frame corner. The state file also keeps the
frame borders (left, top) as fields 5-6.

Test for app windows: `tests/app-test.sh [workdir]` runs `examples/app-window` with this
project's `nfua-window-memory` on a private 4K Xvfb + throwaway xfwm4 (the frames repo's `tests/env.sh`,
the nfua-frames repo next to this one or `$NFUA_FRAMES_DIR`) with a throwaway Chrome profile
(`APP_WINDOW_CHROME` / `APP_WINDOW_CHROME_ARGS`; `WM_TEST_CHROME` picks the browser binary) and a
local test page on 127.0.0.1: first launch, Chrome not running, Chrome running (twice), older
app window minimized; each checks the window shows up at the saved spot right away (no move
after) and stays there. ~1.5 min, no network needed.
The pre-fix files (`backup/*.before-fix-2026-11-13`) are in the git history, before 2026-11-14.

## NFUA phase 4 and packaging (M-148)
`nfua_common` is found via `$NFUA_COMMON` (when set, the only place), else `../nfua-common`, else
the installed `python3-nfua-common` package. Without the library the taskbar file is
`$NFUA_TASKBAR_GEOMETRY_FILE` or `<runtime>/nfua/taskbar/geometry.json`.
Packaging (K1/K2): `packaging/package.toml`, `install.py --system --destdir DIR` (stages
`/usr/bin/nfua-window-memory`, `/usr/lib/nfua/nfua-window-memory/nfua-window-memory`, and `LICENSE`;
no examples, autostart, or systemd units). Tests: `tests/edges_test.py`, `tests/names_test.py`,
`tests/test_system_stage.py`, `tests/track_test.py`, `tests/app-test.sh`, and `tests/all.sh`. Official
run: `nfua-shell --test window-memory` (rows `edges`, `names`, `track`, `app`).
