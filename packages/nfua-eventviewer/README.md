# Event Viewer for the systemd journal

Run: `nfua-eventviewer [system|application|security|setup|admin|kernel]` (or `python3 eventviewer.py ...`).
Install: `install.py` (user space only: launcher `~/.local/bin/nfua-eventviewer`, menu entry
`nfua-eventviewer.desktop`, autostart `nfua-eventviewer-watcher.desktop`; old names are no longer
created since phase 4 wave 2c (old files found are left alone; `--status` shows a moved-out one as
"moved out", not a problem); `--status`, `--undo`).

Folders: settings `~/.config/nfua/eventviewer/` (`config.json` viewer, `watcher.json` watcher), data
`~/.local/share/nfua/eventviewer/` (watcher state, lock, inbox), errors `~/.cache/nfua/eventviewer/`.
The folders of the build before the rename are copied once at start, never moved (`oldnames.py`).

| File | What |
|---|---|
| `eventviewer.py` | main window: console tree, event list, preview pane, Actions pane, sessions (loaded logs) |
| `dialogs.py` | Filter Current Log, Find, Log Properties, custom time range |
| `journal.py` | no Qt: log definitions, columnar store, loader, filters, sorting, details, Setup log, export |
| `evtread.c` | C helper that streams journal entries as binary column blocks (`build.sh`) |
| `style.py` | colours, drawn icons, symbols by slot (`nfua_common.assets`), the interface font by role (`nfua_common.fonts`) |
| `assets/slots.json` | this app's icon slots (app icon + its own symbols); the shared `symbol.*` slots are the library's |
| `install.py` | user-space install / `--status` / `--undo` |
| `oldnames.py` | the only place naming the old folders / commands: one-time copy, old lock (phase 4 removes it) |
| `watcher.py` | tray watcher: badge, notifications, writes the error-handler inbox |
| `errorwatch.py` | watcher logic without Qt: settings, ignore, dedup, rate limits, redaction, inbox/outbox |
| `watchercli.py` | `watcher.py --status/--get/--set/--keys/--quit/--restart` (no Qt, `nfua_common.cli` + `restart`); `eventviewer.py --status/--get/--set/--keys` come here too |
| `libpath.py` | finds the shared library (`$NFUA_COMMON`, else `nfua-common` next to this folder, else the sibling folder that holds it) |
| `inbox.py` | CLI for the error-handler chat: `list`, `show ID`, `mark ID STATUS [note]` |
| `ERROR-HANDLER-CHAT.md` | brief of the error-handler Claude chat (RETIRED 2026-11-15) |
| `crashlog.py` | error log + faulthandler + clean quit on SIGTERM/INT/HUP for both apps (`~/.cache/nfua/eventviewer/*-error.log`) |
| `tests/stress.sh` | slow crash/stability run (`tests/stress.py`) with real processes inside the shared hidden harness |
| `xfcetray.py` | Xfce: keeps the watcher's alert icon out of the panel tray's hidden part (once) |
| `tests/tray_host_restart.sh` | tray icon re-registers when the tray host (taskbar) restarts; stand-in host from nfua_common |
| `tests/hidden_alt_layouts.sh` | real Alt+A under the us and ua layouts on a private Xvfb |
| `tests/xfce_hidden.sh` | viewer + watcher inside a real throwaway Xfce session on a private hidden screen |
| `appicon.py`, `icons/app/` | the app icon: the user's set "Apps & Admin Tools", picture `admin-eventviewer` (CC0), the set's exact PNG per size + SVG (`SOURCE.txt` = sha256 + origin); installed byte for byte (`tests/appicon_test.py`) |
| `tests/displaywait_test.py` | the watcher's start without an X display: DISPLAY=:987 -> exit 75 + one line (no Qt abort, no core, lock free again); a normal start on a private hidden screen with the library's stand-in tray host |
| `displayretry.py`, `tests/displayretry_test.py` | after exit 75 the watcher starts itself again, bounded (stand-in: 75 75 then on, always 75, other codes, quit in the pause; the real watcher: starts, give-up line, lock free in the pause, one copy) |
| `tests/test_rename.py` | the rename: one-time copy, second start, old lock, installer + undo (private HOME) |
| `tests/all.sh` | every test; `tests/test_backend.py [--quick]`, `tests/test_ui.py` (offscreen, `SHOTS=<dir>`) |

Helper protocol: records `u8 kind, u8[3], u32 count, u32 nbytes, payload`: `S` string (u32 id + bytes),
`H`/`L` history/live block (i64 realtime[n], u32 source[n], u32 uid[n], u32 msgoff[n+1], u16 eventid[n],
u8 prio[n], u8 cat[n], u8 flags[n], messages), `E` end of history, `X` error.  Journal field pointers are
only valid until the next field is read, so the helper copies each value as it enumerates the entry.

Big logs are read by several helpers in slices (`journal.plan_slices`, `evtread --plan/--start-cursor/--stop-seqnum`);
the unit list comes from `evtread --unique`.

Env: `EVENTVIEWER_NO_SPLIT=1` (one reader), `EVENTVIEWER_SYSTEM_THEME=1` (the desktop's Qt theme, qt6ct), `EVENTVIEWER_TIMING=1` (start-up timings on stderr), `EVENTVIEWER_PYTHON_READER=1` (python-systemd
reader instead of the helper), `NFUA_EVENTVIEWER_CONFIG=<file>`.

## Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-eventviewer` (architecture amd64) under DIR and
nothing else (no home folder, no migration step: the apps copy old folders at their start;
`packaging/package.toml` has the control fields): the code in `/usr/lib/nfua/nfua-eventviewer/` (no tests,
docs, installer; `icons/app` stays there), the journal reader `evtread` compiled from `evtread.c` in the staging
run (gcc, `-l:libsystemd.so.0`; the checked-in binary of this PC, `evtread.c` and `build.sh` are not staged, so
`ensure_helper` of a packaged copy never tries to rebuild it), `/usr/bin/nfua-eventviewer`, the menu entry (the
user install's keys, `Exec=nfua-eventviewer`), the set pictures of `icons/app` byte for byte, and the watcher's
login entry `/etc/xdg/xdg-nfua/autostart/nfua-eventviewer-watcher.desktop` (`Exec=/usr/bin/python3
/usr/lib/nfua/nfua-eventviewer/watcher.py`, `OnlyShowIn=XFCE;`). Depends: PyQt6, libsystemd0; Recommends
python3-systemd (the reader's fallback). The user install (`install.py`, `--undo`, `--status`) is unchanged:
`tests/test_system_stage.py` compares it with the stored reference of 8ac6e39 (`tests/userinstall.py`,
`tests/data/`); it reads and writes no journal.

## Tray watcher: status, settings, restart

**No X display yet** (sign-in while X is slow, a start while X restarts): after taking its lock and
before the QApplication, the watcher waits for the display (`nfua_common.x11.require_display`, up to
8 s, `NFUA_DISPLAY_WAIT` seconds, 0 = off; library 0.2.38) and, when it never answers, exits 75
(EX_TEMPFAIL) with one line `nfua-eventviewer-watcher: no X display :N after 8 s (...)` instead of
Qt's abort and core dump.
The autostart entry starts it only once, so the watcher starts itself again after a 75
(`displayretry.py`, the taskbar launcher's rule): one line, a pause of `NFUA_EVENTVIEWER_DISPLAY_PAUSE`
seconds (default 2), then the same command line again in the same process (exec: same pid, a fresh start
that takes its lock again), at most `NFUA_EVENTVIEWER_DISPLAY_TRIES` times in a row (default 5, 0 = never;
with the 8 s wait about 50 s in all). Then it gives up with exit 75 and the line `... no X display :N after
6 start(s), giving up` on stderr and in `~/.cache/nfua/eventviewer/watcher-display.log`. Both one-copy
locks are freed before each pause (a copy started meanwhile wins, the next start then ends with 0);
SIGTERM during the pause ends it with 0. Other exits are never retried. No change to the autostart entry.

Through `nfua_common.cli` (`watchercli.py`, no Qt). `watcher.py --status` prints JSON (read-only,
~40 ms, works when the watcher is not running): `running`, `pid` (0 when not running; found by the
lock file, the watcher has no socket), `app`, `config`, `config_exists`, `inbox` (`unhandled` +
count per handler status), `read_only_keys`, `settings` (every key below).
`watcher.py --get KEY` prints one value as JSON. `watcher.py --set KEY VALUE` (or `KEY=VALUE`, or
several `K=V` all or nothing; lists as `a,b` or a JSON array, booleans `on/off/true/false/1/0`)
validates, then writes only that key into `watcher.json` (`nfua_common.config.merge_write`: other
keys and outside edits stay), as the tray menu does; the running watcher re-reads the file at
once. Exit 1 + one line on stderr for an unknown key or a bad value, 2 for wrong usage.
`watcher.py --keys [--json]` prints this key table in the shell's common form (`--json`: kind,
default, limits, choices, `read_only` for `hook` / `secret_files`; for editors such as Settings);
no Qt, no display, no file read or written. The app's command `nfua-eventviewer` (eventviewer.py)
answers the same `--status`, `--get`, `--set` and `--keys` without opening a window: the viewer has
no settings of its own, these are the watcher's.

| Key | Values | Default | What it does |
|---|---|---|---|
| `badge_levels` | list of `critical`, `error`, `warning` | `["critical","error"]` | levels counted on the tray badge |
| `inbox_levels` | same | `[]` | levels written to the error-handler inbox (retired 2026-11-15: empty = off; no inbox writer thread, no "Open error-handler inbox", no handler status in the tray menu or the viewer's "Error handler:" line) |
| `show_icon` | `critical`, `errors`, `always` | `critical` | when the tray icon is visible |
| `notify_critical` | `true`/`false` | `true` | desktop notification for Critical |
| `dedup_minutes` | number 0–1440 | `10` | same source + event ID within this = one event |
| `inbox_per_hour` | int 0–1000 | `12` | inbox rate limit |
| `notify_per_hour` | int 0–1000 | `6` | notification rate limit |
| `context_lines` | int 0–1000 | `50` | journal lines around the event in an inbox file |
| `context_delay_seconds` | number 0–300 | `5` | wait before collecting those lines |
| `lookback_hours` | number | `72` | catch-up window at start (applies at next start) |
| `ignore` | list of `{"source", "event_id"?, "contains"?}` | `[]` | ignore rules (also from the viewer's right-click) |
| `ignore_selftest` | `true`/`false` | `true` | ignore the test suites' `eventviewer-selftest*` entries |
| `ignore_claude_sessions` | `true`/`false` | `true` | ignore errors of processes Claude dev sessions run |
| `hook` | command | `""` | read-only here: it runs a command (edit the file by hand) |
| `secret_files` | list of paths | `[]` | read-only here: removing one weakens redaction |

Restart (after code changes): `python3 <repo>/watcher.py --restart` quits the
running watcher (SIGTERM to the PID in its lock file), waits until it is gone, then starts a clean
one as the user unit `nfua-eventviewer-watcher` with the desktop session's environment taken from
a session process (no `CLAUDE*`; `nfua_common.restart.restart`) and waits until it holds its lock.
Exit 0 = running again. `watcher.py --quit` only stops it.

Shared library: `nfua_common` (found by `libpath.py`, imported first by every started
file): settings files (`config`: only changed keys are written; `NFUA_EVENTVIEWER_CONFIG`,
`_WATCHER_CONFIG`, `_DATA` still override), the watcher's tray icon (`qt.tray.TrayIcon`, rebuilt
when the tray host restarts), its hooks (`cli`) and restart (`restart`), the window place
(`qt.winstate`), numbers and dates (`fmt`), access keys (`qt.accesskeys`). Tests run through its
harness (`testing/hidden.sh`, `offscreen.setup()`).

House rules: access-key underlines show only while Alt is held or a menu is used by keyboard
(`nfua_common.qt.accesskeys`; `install_accesskeys` in `eventviewer.py`). Numbers, dates and times
on screen follow the Region setting (Settings > Region) through
`nfua_common.fmt` (`journal.fmt_time` / `fmt_short`); an open viewer redraws when it changes
(`fmt.on_change`). Exports use the same text; log/inbox files keep fixed ISO-like stamps. Tests pin
`NFUA_SHELL_REGION=en_US:en_US`; `tests/test_ui.py` checks en_US and a live switch to uk_UA in a
private region file.

## Inside Computer Management (since 2026-11-16)

`eventviewer.py [log] --embed-into SLOT --embed-top TOP` shows the viewer inside Computer Management
(`nfua_common.embed`, since 0.1.26; the hook comes from Computer Management's `proposal/hooks/`). The
window is created in the host's slot instead of being shown; the menu bar, the toolbar and the
navigation tree are hidden and handed to the host; the viewer keeps its own Actions pane. No window
state (place, splitters, panes) is saved while embedded. Quitting uses `app.exit(0)` (an embedded
window's close does not end the loop). A bad or missing id exits 2 with a message; a host that is
gone (wire closed) ends the viewer; on a non-X11 platform it shows its own window instead.
The tray watcher is not involved. Test: `tests/hidden_embed.sh` (stand-in host, part of `tests/all.sh`).

## Small screens, "&" in names, fonts by role (wave B2, 2026-11-27)
The window's first open (1400 x 860 asked, fitted by `qt.winstate`) and every dialog (Filter Current
Log, Find, Log Properties, Event Properties, Custom Range) already fit a 1366 x 768 work area at 100 %,
title bar included: `tests/smallscreen_test.py` (hidden 1366x768 screen, scale 1, window manager on)
keeps it so. A source name with "&" stays text in Ignore in tray notifications; the tray watcher's
recent errors keep the "&" of their journal message; its skipped-sessions line names no product; the
Text View uses the `mono` font role (`style.mono_family()`), not a fixed family.

## Dark / light mode (since 2026-11-15)

Follows the shell-wide switch (`nfua_common.theme`), live: the viewer
window follows `apps`, the watcher's tray menu follows `shell` (its icon is the colour app icon with a red
badge, readable on both taskbars). Every interface colour is in `style.py` `T` (role -> dark, light);
`style_sheet()` / `palette()` fill the template; drawn glyphs and icons are `QIconEngine`s that read the
table when painted; the chevron PNGs are written per mode (`~/.cache/.../img/light/`). Check boxes and radio buttons (also the ticks in the source / category lists) use nfua_common's shared accent form (0.1.21, `style.indicators`: `theme.indicator_qss` + `qt.marks.for_sheet`, in this app's colours).
`eventviewer.restyle()` is the one place that applies a mode. No file = dark = the old look.
`watchercli.py --status` reports `theme` (shell) and `viewer_theme` (apps). Test: `tests/test_theme.py`.
