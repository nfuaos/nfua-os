# Snip

The user's own snipping tool (PyQt6, X11, Xfce) and the only screenshot tool on this system.
Left-drag = region, middle-click = full screen, right-drag = marker editor (right-click alone does nothing).
Saves `~/Desktop/Screenshots/Snip_YYYYMMDD_HHMMSS_N.png` and puts the image on the clipboard.
Overlay keys: W window mode, T text (OCR, eng+ukr), 3 / 5 / 0 delay, Esc cancel.
Editor: 6 colours (1–6), Ctrl+Z, Ctrl+S / Enter save, Ctrl+T text, Ctrl+E open in Paint; the clipboard follows the drawing.
Full details and history: the shell notes `notes/hotkeys.md` (Print entry). Log: `~/.cache/snip.log`.

## Several monitors, mixed scales, Esc, OCR errors (Wave B1, 2026-11-27)
- One monitor (this PC), or every monitor at 100 %: the overlay grabs and covers the desktop as
  before. Two or more monitors with any scale factor (`QT_SCREEN_SCALE_FACTORS` per monitor, or one
  `QT_SCALE_FACTOR` / 200 % for all): Qt keeps each screen's top-left corner in real pixels and
  divides only its size, so the logical desktop has gaps / overlaps. Then the overlay works in real
  pixels: the whole root window is read with XGetImage, the one overlay window is placed exactly
  over the root (its logical rectangle chosen for the screen Qt gives it; checked with
  XGetGeometry after mapping and moved on the X window itself if Qt put it elsewhere), and the
  pointer, selection and window mode use that window's own factor. A drag across monitors, the
  middle-click full screen and W are exact in real pixels; the hint pill sits on the primary
  monitor. Test: `tests/stress.py --only mixed` (two RandR test monitors on the hidden screen,
  100/200, 200/100, 200/200, 150/200 %).
- Esc on the overlay gives the keyboard back, hides and deletes the overlay at once (as the other
  ways out); the daemon used to keep Qt's keyboard grab until the widget was collected.
  Test: `--only escgrab` (a second client grabs the keyboard within 0.4 s).
- OCR: tesseract that cannot start (missing, a bad interpreter line, not executable) now ends the
  snip with "Text recognition failed" (QProcess errorOccurred; finished() never comes then): the
  one-shot no longer waits for ever, the daemon's snip ends. The notes ("Text copied", "No text
  found", ...) keep themselves alive until they end: nobody held them and PyQt holds a timer's bound
  method only weakly, so they were deleted at once, never shown, and the one-shot never quit after
  "No text found". Test: `--only ocrfail` (both cases, daemon and `--standalone`).

## Full screen by command (`snip --full`, since 2026-11-19)
    snip --full [--at X,Y | --monitor NAME] --output FILE
For the overlay's screenshot key (works over full-screen games: a CLI, no grabs). Grabs the whole
monitor holding the point X,Y in **real (physical) root-window pixels**, as xdotool / xwininfo give
them (outside every monitor: the nearest one); `--monitor` names a RandR monitor; neither = the
monitor under the pointer. Monitors come from `xrandr --listmonitors`. No overlay, editor or
countdown, nothing on the clipboard, nothing in Screenshots (unless FILE is there). FILE is written
atomically (temporary file + rename, folders made); the absolute path is printed. Exit 0; 1 + one
`snip: …` line on stderr (no display, unknown monitor, unwritable path); 2 = usage. Served by the
daemon (socket line `full <X,Y|-> <monitor|-> <path>`, percent-encoded; answer `ok <path>` /
`ERR <reason>`) with the same whole-desktop grab as middle-click, else one-shot (no lock, no
daemon start). A daemon without `--full` (old code) answers "unknown command": one-shot then.
Test: `tests/stress.py [--standalone] --only full` (stand-in xrandr with two monitors).

## Files
- `snip.py` — everything (overlay, editor, daemon, OCR). Live via symlink `~/.local/bin/snip`.
  Plumbing from the shared library `nfua_common` (sibling folder `../nfua-common`) (since 2026-11-15): socket server, locks, hooks, restart.
- `install.py` (`--undo`, `--status`) — Snip's own icon (theme name `snip`, slot `snip.app`; before: the
  generic `applets-screenshooter`): the user's set "Apps & Admin Tools", picture `app-snip` (CC0), carried in
  `icons/app/` (exact PNG per size + SVG, `SOURCE.txt` = sha256 + origin) and copied into hicolor 16-256 byte
  for byte, plus the menu entry `net.local.snip.desktop` naming it. The editor window takes it as its icon
  (`appicon.py`). Test: `tests/appicon_test.py` (part of `tests/desktop_apps.sh`, with `tests/cleantext_test.py`:
  no third-party product or font names in the code, tests or README).
- `snip-print-watch.c` / `snip-print-watch` — C Print-key watcher, live via symlink `~/.local/bin/snip-print-watch`.
  Build: `gcc -O2 -o snip-print-watch snip-print-watch.c -lX11 -lXi`.
- `tests/stress.py` — stress suite (`--standalone`, `--only <scenario>`, `--keep`).
- `tests/desktop_apps.sh [section...]` (+ `desktop_apps_inner.py`) — Snip together with Taskbar,
  Desktop, Action Center, Search and Task Manager. Both run on the library's hidden harness.
- `*.bak*` — old copies, ignored by git.

## How it runs
- `snip --daemon` (started as the user unit `nfua-snip`, "Screenshot tool (Print, Win+Shift+S)", by `snip --start-daemon` from the autostart `~/.config/autostart/snip-daemon.desktop` that install.py writes (an entry switched off with Hidden=true stays off), and 4 s after a snip that found no daemon) keeps Qt loaded and listens on
  `$XDG_RUNTIME_DIR/snip:0.sock` (`nfua_common` `QtLineServer`, one line each way; this exact path,
  the watcher connects to it); overlay in ~16 ms. The `.screen` part of DISPLAY is dropped (`:0.0` = `:0`).
  Lines: `snip <launcher> <ready-file|->` (answer `ok` once the overlay is painted, nothing after
  2.5 s), `STATUS` / `GET` / `SET` / `SETMANY` (nfua_common.cli), `QUIT`, `PING`, `stats`.
- Locks (nfua_common `instance.lock`, same files): `snip:0.daemon.lock` = one daemon per display,
  `snip:0.lock` = one one-shot snip per display. `SNIP_NO_DAEMON=1` = always one-shot.
- `snip-print-watch` (autostart `snip-print-watch.desktop`) catches Print as XInput2 raw key events,
  so it works even while an app or menu holds the keyboard, and asks the daemon over the socket.
  No answer within 3 s → it runs `snip` one-shot, which starts a new daemon 4 s later.
- The overlay polls the pointer and the physical keys every 6 ms besides Qt events, so a drag or key
  works even when a popup (Action Center, Search, start menu) holds the grab. Keys go by position
  (work on the Ukrainian layout).

## Settings (`~/.config/snip/settings.json`, since 2026-11-14)
Only keys that differ from the default are stored; defaults = the behaviour before the file existed.
Re-read at every snip (mtime check). Hooks are nfua_common.cli (no Qt, ~30 ms):
`snip --status` (JSON: running, pid, since, overlay_open, editor_open, countdown, watcher_pids,
socket, config, config_exists, save_dir_effective, settings; read-only),
`snip --get KEY` (value as JSON), `snip --set KEY VALUE` / `KEY=VALUE` / `K1=V1 K2=V2` (validated, all
or nothing; through the daemon when it runs, else written to the file; prints the value as JSON;
exit 1 + reason on stderr, 2 usage).

| key | values | default | what it does |
|---|---|---|---|
| `save_dir` | path under ~ or a mounted drive | `~/Desktop/Screenshots` | folder for saved PNGs |
| `file_prefix` | 1–32 of `A-Za-z0-9_-` | `Snip` | file name `<prefix>_YYYYMMDD_HHMMSS_N.png` |
| `default_delay` | 0–30 s | `0` | wait before every Print snip |
| `long_delay` | 1–60 s | `10` | delay of overlay key 0 (3 and 5 fixed) |
| `ocr_langs` | `auto` or e.g. `eng+ukr` | `auto` | tesseract languages for T / Ctrl+T |
| `marker_width` | 1–20 | `4` | editor marker width (logical px) |
| `marker_color` | red yellow green blue black white | `red` | colour the editor starts with |
| `png_quality` | 0–100 | `80` | Qt PNG quality (80 = fast, 100 = smallest) |

`SNIP_DIR` (env) still overrides `save_dir`; `SNIP_CONFIG` points tests at their own file.

## Dark / light mode (since 2026-11-15)

Contract: shell notes `notes/theme-mode.md`. The editor window (right-drag) follows the
shell-wide **app mode** (`theme.json` key `"apps"`, written only by Settings): it sets
`qmode.palette("apps")` on itself (not on the application) and restyles live through
`theme.on_change` while it is open; the drawing and the swatches keep their colours. The
grey around the snip is `EDITOR_COLOURS` (dark `#505050`, light `#d4d4d4`). The selection
overlay, countdown and toasts stay dark by design. Snip draws no tray glyph. `--status`
carries `theme` / `theme_which`, and `editor_theme` (mode and colours in force) while an
editor is open. Test: `tests/stress.py --only theme` (pinned dark, `NFUA_SHELL_THEME=light`,
and a theme file switched while the editor is open; screenshots in `tests/shots/`).

## Hotkeys (where they are set)
- Print → `snip-print-watch` only (Xfce's own Print shortcuts are emptied).
- Win+Shift+S → Xfce custom command `env DISPLAY=:0.0 ~/.local/bin/snip`
  (`xfce4-keyboard-shortcuts.xml`).
- The start menu (Print while it is open) and the Action Center "Screen snip" tile run `~/.local/bin/snip`.

## Restart after editing snip.py
The daemon keeps the old code loaded. `snip --restart` asks it to quit (`QUIT`), waits until it is
gone and starts it again as the user unit `nfua-snip` (fixed name from the shell's table, notes/briefs/fixed-unit-names.md; the old unit `snip-daemon` is stopped and reset), then waits until it answers. Environment
(since 2026-11-19): the running daemon's own (`/proc/<pid>/environ`), else the desktop session's
(nfua_common.restart: xfce4-session / xfsettingsd / xfwm4); never the caller's from a Claude
session, never a CLAUDE* variable (a daemon that carries one is not copied; the new daemon's
environment is checked and a CLAUDE* there fails the restart). The one-shot fallback's daemon
start drops CLAUDE* too. Refused (exit 1) while an
overlay, editor or countdown is open. Check `daemon ready` in `~/.cache/snip.log`.
After rebuilding the watcher, restart it the same way by hand (`systemd-run --user --collect`).

## Testing (hidden screens only)
- Never press keys, click or screenshot on `:0`; `~/.local/bin/xdotool` blocks Claude input there.
- Both suites run on `../nfua-common/nfua_common/testing` (`hidden.py` / `nfua_hidden`): private
  Xvfb, private D-Bus with its own runtime folder, throwaway HOME, everything ended and the work
  folder `~/.cache/snip-test/run-<pid>` removed afterwards, also on a timeout or kill. Keys go
  through `nfua_common.testing.keys` (never `xdotool key`); xdotool only moves and clicks the mouse.
  `snip --restart` is tested there in the harness's restart test mode (systemd untouched).
- `python3 tests/stress.py` and `python3 tests/stress.py --standalone` (~10 min each; expect all checks to pass),
  then `tests/desktop_apps.sh` (57 checks).
- Env for tests: `SNIP_NO_DAEMON=1`, `SNIP_DIR`, `SNIP_LOG`, `SNIP_LOG_MS=1` (ms timestamps), watcher `SNIP_BIN`.

## Pitfalls
- Instant key taps can slip between two 6 ms polls; tests hold keys ~50 ms (`tap()` in stress.py).
- Restarting the daemon clears whatever snip is on the clipboard.
- A key pressed in the overlay also reaches a popup underneath (W lands in the Search box) — known, left.
- Xfce-only system: no KDE tools, names or fallbacks (user order 2026-11-14).
- Debug: socket command `stats` (`stats trim`, `stats widgets`) returns memory numbers as JSON.
- The library must sit next to snip's own folder (`../nfua-common`, found from snip.py's real path; `$NFUA_COMMON` overrides, the old
  names only as read fallbacks); without it snip stops
  at import with Python's own message (no fallback copy, on purpose).

## Package (distro, NFUA OS M3)
`python3 -I -B install.py --system --destdir DIR` writes the package `nfua-snip` (architecture amd64) under DIR and
nothing else: `snip.py`, `appicon.py`, `install.py` and the carried icons in `/usr/lib/nfua/nfua-snip/`, the Print
watcher compiled there from `snip-print-watch.c` with `-DSNIP_COMMAND="/usr/bin/nfua-snip"` (the tracked
binary, which starts `~/.local/bin/snip`, is not shipped), the command `/usr/bin/nfua-snip`, the menu entry
`nfua-snip.desktop`, the icon `nfua-snip` in each hicolor size and the NFUA session's two login entries
`/etc/xdg/xdg-nfua/autostart/snip-daemon.desktop` (`nfua-snip --start-daemon`) and `snip-print-watch.desktop`
(the names NFUA Startup and its Low-RAM profile use). Win+Shift+S is the `[[hotkey]]` row of
`packaging/package.toml`; Print needs none (the watcher). `snip-print-watch --which` prints the command a Print
press starts and exits (no X needed). Test: `tests/system_stage.py`, run by `tests/desktop_apps.sh`.
