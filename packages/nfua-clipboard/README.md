# Clipboard history (Insert / Win+V)

A clipboard history flyout for Xfce 4.20 / X11, written in PyQt6.

- **Insert** or **Meta+V** opens the flyout right on top of its **tray icon** (flush against the panel, no gap) (bottom right of the screen until the icon has been clicked once; the click position is remembered in `~/.local/share/nfua/clipboard/tray.json`). Left-click the tray icon to open or close it; right-click it for Open clipboard / Clear all / Quit. `~/.config/nfua/clipboard/clipboard.json` `{"position": "tray" | "screen" | "window" | "mouse"}` changes where it opens, read at each open (Insert alone no longer toggles overwrite mode; Shift+Insert and Ctrl+Insert still work): a dark list of cards. Text shows as a 3-line preview, pictures as thumbnails and copied files as a list with icons.
- **Scrolling:** drag the scrollbar (the right 18 px grab it; it widens on hover; clicking the track jumps there), or drag the list itself with the left button (a press that moves more than 6 px scrolls instead of pasting) or the middle button. The wheel moves 72 px per notch; touchpads scroll by exact pixels.
- **Keys:** Up/Down/PgUp/PgDn (a screenful)/Home/End move, Enter (or a click) pastes into the window that had focus, Delete deletes, Menu or Shift+F10 opens the card menu, typing filters (Backspace edits the filter), Esc closes.
- **"…" on a card** (or right-click) gives Delete, Pin/Unpin and Clear all. The header also has Clear all.
- **Pinned items** stay at the top and survive Clear all and restarts (at most 100 pinned).
- **It is the desktop's clipboard manager:** it keeps the clipboard alive when its owner quits and serves its own D-Bus API `net.local.Clipboard`.

## Emoji and symbol picker (Super+. / Super+;)

`nfua-clipboard --emoji` (or `run.py --emoji`; `--emoji --toggle` closes it when open) opens a panel in the flyout's look: tabs **Emoji** (1600+ colour emoji in categories, Recent, flags, skin tone button, search by name), **Kaomoji** and **Symbols** (punctuation, currency, math, arrows, shapes, Latin, Greek, Cyrillic). Click or Enter inserts into the window that had focus; arrows move, Tab / Shift+Tab switch tabs, typing searches, Ctrl+T cycles the skin tone, Esc or a click outside it (any button) closes. It opens near the pointer (setting `emoji_position`: mouse | window | tray | screen).

- **Insert** borrows the clipboard for one Ctrl+V (the paste path of the history), then puts the old contents back after 450 ms (not if something was copied meanwhile). Neither the emoji nor the restore enters the history. Terminals that do not paste on Ctrl+V get nothing, like the history.
- **Data**: `emojidata.py` is generated from the installed colour emoji font by `tools/build_emojidata.py` (names from Python's unicodedata, flags from iso-codes); `symbolsdata.py` builds the symbol groups from Unicode ranges. Single code point emoji only (no ZWJ sequences). The font is found by its own name among the installed families (never a fixed one).
- **State**: `~/.local/share/nfua/clipboard/emoji.json` (32 recents + the skin tone).
- **Hotkey**: `tools/apply-emoji-hotkey.sh` binds `<Super>period` and `<Super>semicolon` through xfconf (backs up the shortcuts file; `--undo`). Rebuild the launcher with `build-client.sh` for the `--emoji` flag.
- **Tests**: `tests/test_emoji.py` (41, offscreen, incl. a click outside; `SHOTS=dir` saves the look sheet), `tests/emoji.sh` (hidden screen, real keys, paste target, real clicks outside the picker; in `all.sh`).

## Files

| file | what |
|---|---|
| `clipboard.py` | resident daemon: clipboard watcher, socket server, paste sequence |
| `popup.py` | the flyout (one custom-painted widget, no child widgets); its text and menus use the shell's UI font role (`nfua_common.fonts.family("ui")`: the user's choice, a free stand-in of it, or the free default), never a named family |
| `capture.py` | clipboard → history item (`capture`), item → clipboard data (`ItemMime`) |
| `store.py` | history on disk, no Qt (`~/.local/share/nfua/clipboard/`) |
| `xutil.py` | ctypes Xlib/XTest: active window, physically held keys, Ctrl+V |
| `trayicon.py` | the tray icon (the library's shared slot `symbol.clipboard`: the user's System UI Line set, a Fluent stand-in while it is a gap; drawn per tray size in the shell's text colour by `qt.assets.draw_slot`; the earlier own drawings are in git history before this change) and the app icon; `python3 trayicon.py --install` puts the app icon into the hicolor theme (1x and @2 folders 16-256) and writes nothing into this folder; `--write-tray [DIR]` re-renders the tracked `icons/tray-*.png` (default `icons/`) only when asked |
| `appicon.py`, `icons/app/` | the app icon (slot `clipboard.app`, theme name `nfua-clipboard`): the user's set "Apps & Admin Tools Carbon Unified", picture `app-clipboard` (CC0), the set's exact PNG per size + SVG (22, 44, 512 px rendered once from the SVG; `SOURCE.txt` = sha256 + origin), installed byte for byte (`tests/appicon_test.py`) |
| `settings.py` | settings keys as a `nfua_common.cli` key table: names, ranges, defaults (no Qt) |
| `emojipicker.py`, `emojidata.py`, `symbolsdata.py` | the emoji and symbol picker, its generated emoji table and its symbol groups |
| `clip_dbus.py` | own D-Bus API `net.local.Clipboard /Clipboard` |
| `wire.py` | the library path lines, app name and socket path (`$NFUA_CLIPBOARD_SERVER` overrides it); every started file imports it first |
| `shotfile.py` | picture → its file in `~/Desktop/Screenshots` |
| `run.py` | Python launcher / daemon start (`--daemon`, `--quit`, `--stats`) |
| `build-client.sh` | builds the launcher from this folder (bakes in its `run.py`; no hand-typed path) |
| `client.c` | the Meta+V launcher `~/.local/bin/nfua-clipboard` (~1 ms; execs `run.py` when no daemon answers) |

## History source: own watcher

The daemon watches the clipboard itself (`QClipboard.dataChanged`, which uses XFixes selection events), after a 40 ms debounce.

- **Formats kept:** `text/plain` (UTF-8), `text/html`, `text/uri-list`, `x-special/gnome-copied-files`, `application/x-kde-cutselection`, `text/x-moz-url`, and one picture format (png preferred).
- **Skipped:** items marked `x-kde-passwordManagerHint` = `secret`.
- **Snip** still holds its picture on the clipboard, and the daemon only reads it. Picking an item from the flyout takes clipboard ownership, so Snip exits as it does on any new copy.

Pictures are decoded and thumbnailed in a worker thread. A 4K PNG takes ~90 ms to decode, and the GUI thread only waits for the owner to send the data.

## Clipboard manager duties

- **Empty clipboard → newest item put back.** When the owner quits, the copied text survives; at login the last item is back on the clipboard.
  - `ClearClipboard()` really empties it.
  - Password managers that clear the clipboard get the previous non-secret item back, never the secret, which was never stored.

## Crash and stability pass (2026-11-11)

**Evidence:** none of the 10 Python core dumps that day came from this daemon (they were Snip, Paint's tests and Paint itself), and its log had no errors. Paint's close crash is a PyQt teardown segfault inside `Py_Exit`. `tests/crash.sh` then found these real bugs, all now fixed:

| bug | effect | fix |
|---|---|---|
| tray service restart quit the daemon (rc 0) | deleting the old icon released the tray icon's `QEventLoopLocker`, and Qt's quit lock ended the app, so the clipboard was gone for the rest of the session | `setQuitLockEnabled(False)`; the event loop is restarted if it ever ends without QUIT/SIGTERM |
| icon missing when the tray starts after the daemon (login order) | no icon at all | `QDBusServiceWatcher` on `org.kde.StatusNotifierWatcher` rebuilds the icon whenever it (re)appears |
| single instance was racy | when the daemon was busy, many launchers each started a daemon, stole the socket and wrote the same `index.json` | exclusive `flock` on `$XDG_RUNTIME_DIR/nfua-clipboard-<uid>.lock` for the daemon's life; a second process hands its SHOW to the running one |
| stale clipboard ownership | Qt's `ownsClipboard()` is a cached timestamp; when another app took the clipboard with the same X time, Qt ignored the SelectionClear, and the daemon stopped recording anything new | every "we own it" is checked against the X server (`XGetSelectionOwner`); if wrong, a synthetic SelectionClear to our own window makes Qt resync (`stale_fixes` in stats) |
| ownership refused silently | Qt stamps `SetSelectionOwner` with the last event time it saw; with no input since (D-Bus `setClipboardContents` for Alt+N, restores) X could reject it, so Alt+N could paste the old text | a property change on our window gives Qt the current server time first, then the owner is verified on the server and retried (`set_retries`) |
| damaged `index.json` | the orphan cleanup deleted every data folder, pinned items included; one bad entry dropped the whole history | `index.json.bak` (previous good index) is used, the damaged file is kept as `.corrupt`, and no data is deleted. Entries are checked one by one (ids must be hex, file names `f<n>`/`thumb.png`, data files must exist), so a hostile id can't make Delete remove folders outside the history |
| disk full | a half-written `<id>.part` folder was left behind | removed on error; the failure is logged |
| exit | Python tearing down Qt objects (the kind of crash Paint has) | the picture worker is joined before Qt goes away, everything is saved, then `os._exit` |

Also fixed:
- a socket leak in `run.py` (ResourceWarning);
- half-commands over 4 KB on the socket are dropped;
- an item whose data files are gone is removed when pasted.

Known limit: Qt reads the clipboard synchronously, so an owner that is frozen, or dies mid-transfer, blocks the daemon for up to Qt's fixed 5 s (measured 4.6–4.7 s). Every Qt clipboard manager has the same limit. The newest item is restored afterwards.

**Tests:** `tests/crash.sh` (51 checks, ~4 min). It runs on its own Xvfb, D-Bus and runtime dir, with a 6 MB tmpfs in a private user+mount namespace (`unshare`, no root) for the full-disk case (reported "NOT TESTED: needs root" where that is blocked), and runs the daemon under `-X faulthandler` with `PYTHONDEVMODE=1`. Every daemon life is checked for its exit code and stderr. It covers:
- quitting with the flyout open, the menu open, mid 4K capture, or mid paste;
- SIGTERM, SIGINT, and SIGKILL followed by a restart (history intact, clipboard restored);
- 25 owners quitting at random;
- the tray service starting late, restarting, and flapping 5×;
- 80 concurrent clients plus junk on the socket;
- 4 apps spamming the clipboard;
- malformed data: invalid UTF-8, 2 MB of garbage as PNG, 20 MB text, binary uri-list, 300 formats, 12 MB html with NULs, an owner dying 60 ms after offering 4K, a frozen owner;
- truncated, hostile and broken index files, a missing thumbnail, a zero-length data file;
- a full disk;
- a long run of 3 × (400 copies + 60 opens + 6 pictures).

Long run: fds 31, threads 45 and RSS 193.7 → 193.9 MB, all flat. The offscreen suite gained the store regression tests (81 checks).

`NFUA_CLIPBOARD_DEBUG=1` logs every capture/restore decision. Every quit is logged with its source (socket QUIT, signal number, tray menu).

## Clear all is restorable (2026-11-12)

After the whole history disappeared in an XFCE session with no trace in the log, Clear all no longer deletes anything:

- the cleared items move to `cleared/<time>/` with an `items.json`; the last 5 batches are kept, for at most 7 days;
- **Restore**: the flyout header link reads "Restore" for an hour after a clear that left nothing unpinned, and the tray menu has "Restore cleared items (N)". It skips items copied again in the meantime;
- every clear and delete is logged with its source: flyout, tray menu, or `D-Bus clearClipboardHistory by pid N (cmdline)`.

XFCE logout: when the session manager asks the daemon to commit its data and then quit, the daemon saves and leaves (before, it restarted its event loop and was killed).

## Memory held by glibc, not a leak (2026-11-13)

**Seen:** the live daemon had 555 MB anonymous memory (12 threads) after 3.5 h and only 37 captures (screenshots from Snip/Chrome). **Cause:** not Python or Qt objects. `malloc_info` (via gdb) showed 665 of 691 MB malloc'ed memory was *free*: 296 MB in 560 holes of the main heap plus three 64 MB thread arenas. glibc's mmap threshold grows to the biggest buffer freed so far (up to 32 MB), so after the first screenshot every multi-MB PNG / X transfer buffer came from the heap, and small items allocated in between pinned the freed holes. `malloc_trim(0)` on the live process: 555 → 176 MB at once.

**Fix** (`clipboard._malloc_setup`, `Daemon.trim_soon`): at start the daemon fixes `M_MMAP_THRESHOLD` at 1 MB (buffers ≥ 1 MB get their own mapping and go back to the kernel when freed), `M_TRIM_THRESHOLD` 4 MB and `M_ARENA_MAX` 4 (Qt's image-scaling threads), and runs `malloc_trim(0)` 3 s after the last capture / paste / restore / flyout open (~1 ms). `--stats` now shows `anon_kb`, `trims`, `trim_ms`. `NFUA_CLIPBOARD_GLIBC_DEFAULTS=1` turns it off (A/B tests). Pre-change copy `backup/clipboard.py.before-malloc-2026-11-13`.

**Test:** `tests/memory.sh [outdir]` (`ROUNDS`, `PICS`; own Xvfb/D-Bus like stress.sh): rounds of 8 real 4K screenshots (~8 MB PNG, a third noise) with text copies and flyout opens in between, a restore of the newest picture read back by another program, RssAnon after each round. Must stay < 120 MB and flat. stress.sh's solid-colour 1080p pictures compress to a few KB, which is why it never showed this. 30 rounds (240 screenshots): fixed 21 → 72.6 MB after round 1, 79.1 at round 10, 80.0 at round 30 (malloc_trim ~0.2 ms); glibc defaults 120 → 145 → 129 MB (fails the 120 MB check). all.sh (94 + 50), stress.sh (17) and crash.sh (51) pass with the fix.

## Xfce desktop

Xfce 4.20 on X11 only.

- **Shortcuts:** Insert and Super+V are Xfce custom shortcuts (`xfce4-keyboard-shortcuts`: `/commands/custom/Insert` and `<Super>v` → `~/.local/bin/nfua-clipboard`).
- **Own D-Bus API** (`clip_dbus.py`):
  - service `net.local.Clipboard`, object `/Clipboard`, interface `net.local.Clipboard`;
  - `SetText(s)` returns once the clipboard is set; also `GetText()`, `History()`, `HistoryItem(i)`, `Show()`, `Hide()`, `Toggle()`, `ClearClipboard()`, `Clear()` (logged with the caller, restorable), and the signal `HistoryChanged()`.
  - From a script (this is what `paste-rotation-phrase`, Alt+N, uses):
    ```
    gdbus call --session --dest net.local.Clipboard --object-path /Clipboard --method net.local.Clipboard.SetText "text"
    ```
- **Qt theme:** the session exports qt6ct for other apps; the daemon uses Qt's generic theme (`NFUA_CLIPBOARD_QT_THEME=1` keeps the session's). File icons follow Xfce's icon theme (xsettings `Net/IconThemeName`). The tray icon is Qt's own StatusNotifierItem, shown by the taskbar's tray.
- **Socket server:** nfua_common's `QtLineServer` (built from this project's own `sockserver.py`, since moved to the library) replaced `QLocalServer`; its timer runs only while a client is connected, so the idle daemon does not wake up. Under heavy load QLocalServer sometimes stopped handing over connections: the daemon sat idle while a client waited in the kernel queue (caught with a gdb backtrace and the SIGUSR2 stack dump; the tests now use only the SIGUSR2 Python stack dump, no gdb or sudo).
- **Diagnostics:** `kill -USR2 <pid>` writes all thread stacks to `~/.cache/nfua/clipboard/clipboard-stacks.log`. A QUIT on the socket logs the sender's pid and command.
- Measured: Insert → painted median 14.6 ms.

- **Copy file location** (right-click / "…" menu on a picture, 2026-11-14): copies the path of the picture's file in `~/Desktop/Screenshots` (Snip puts only the picture on the clipboard, so the file is found by its pixels: same-size files nearest in time first, max 12 decoded; `shotfile.py`). Looked up in the background 2 s after the picture is captured and remembered per item (`file` in index.json), so the menu opens without delay; greyed out "(not in Screenshots)" when no file matches (e.g. an editor drawing that wasn't saved). The path goes on the clipboard as text (and into the history). Folder override for tests: `NFUA_CLIPBOARD_SHOT_DIR`.

## Settings and command line (hooks for other programs, 2026-11-14)

`~/.config/nfua/clipboard/clipboard.json` (re-read when it changes, applied at once, defaults = the behaviour before these keys existed). The secret-skipping rules are not settings and cannot be switched off.

| key | values | default | what it does |
|---|---|---|---|
| `history_size` | 1..500 | 25 | unpinned items kept |
| `pinned_limit` | 1..500 | 100 | most items that can be pinned |
| `size_budget_mb` | 16..4096 | 256 | disk budget of all unpinned items (newest always stays) |
| `persistence` | on / off | on | off: unpinned items are dropped when the daemon starts and quits (pinned stay) |
| `excluded_apps` | list of window classes (JSON list or `a,b`) | empty | copies made while a window with one of these WM_CLASS names has focus are not recorded (a focused window that closes while its class is read counts as no class: the BadWindow error is ignored, not fatal) |
| `position` | tray / screen / window / mouse | tray | where the flyout opens |
| `emoji_position` | tray / screen / window / mouse | mouse | where the emoji and symbol picker opens |

```
run.py --status              JSON: running, pid, visible, items, pinned, desktop, config_file, settings (read-only; works with no daemon)
run.py --get KEY
run.py --set KEY VALUE       also KEY=VALUE and K1=V1 K2=V2 (all or nothing); prints the value now in force; exit 1 + one-line reason on stderr for an unknown key or bad value, 2 for wrong usage; with no daemon it writes the file
run.py --pin N | --unpin N   N = index in the history (0 = newest); also D-Bus Pin(i) / Unpin(i)
run.py --clear               Clear all (restorable)
run.py --restart             quit the daemon and start a clean one (systemd user unit `nfua-clipboard`, session environment); refused while the flyout is open
run.py --keys [--json]       the key table above in the shell's common form (nfua_common.cli; --json = {key: {kind, default, help, takes, ...}}); no daemon, no display, nothing read or written
```

The launcher `~/.local/bin/nfua-clipboard` (client.c) answers the same words: only a bare launch, `--show`,
`--toggle`, `--emoji` and `--emoji --toggle` take its ~1 ms socket path (SHOW / TOGGLE / EMOJI / EMOJI_TOGGLE);
every other command line (`--keys`, `--status`, `--get`, `--set`, `--daemon`, `--quit` ...) is handed to `run.py`
unchanged (before 2026-11-26 it sent SHOW for any of them, so `nfua-clipboard --keys` opened the flyout).

Values are validated before anything is written; the file is merged and replaced atomically. The key definitions live in `settings.py` (no Qt); the hooks are `nfua_common.cli` (`run_hooks` in `run.py`, `serve_hook` in the daemon), the file is written by `nfua_common.config.merge_write` (it leaves a small `win10clipboard.json.lock` beside it).

## Limits

- 25 recent items plus pinned items.
- Text up to 16 MB per item.
- Pictures up to 32 MB encoded.
- All unpinned items together up to 256 MB (oldest dropped first; the newest always stays).
- At most 64 MB per item.
- The history folder is mode 0700.
- Clipboard spam: the 40 ms debounce is capped at 200 ms, so a program changing the clipboard nonstop is still recorded about every 230 ms (50 changes/s → 13 captures in 3 s, 8 ms each). At 500 changes/s only the final value is recorded.
- Index writes happen at most every 250 ms and can't be postponed forever.
- Duplicates move to the top. Pictures are matched by their pixels, so a re-encoded copy of the same picture counts as a duplicate.

## Paste sequence

1. The flyout is an override-redirect `Qt.Popup` that grabs the keyboard. The previously active window stays active.
   - The shortcut daemon may hold the keyboard while V is down, so the grab is retried every 15 ms (for up to 2 s).
2. On Enter or click: close the flyout and put the item's formats on the clipboard. Pictures are decoded lazily, only when a target asks for a format other than the stored one.
3. Wait until Meta, Alt, AltGr, Shift, Enter and V are **physically released** (`XQueryKeymap` every 5 ms, max 1.5 s).
4. Re-activate the remembered window if focus moved.
5. Send Ctrl+V as real key codes (XTest). This also works while the Ukrainian layout is active, and Ctrl+V doesn't trigger the Ctrl+Shift layout switcher.
6. The daemon refuses to send keys to `:0` when started from a Claude Code shell (`CLAUDECODE=1`, same rule as the `~/.local/bin/xdotool` guard).

## Speed (measured on the hidden screen)

| measurement | result |
|---|---|
| Meta+V key press → flyout painted | median **11 ms**, max 23–25 ms (22 opens) |
| socket request → painted (inside the daemon) | median 2 ms |
| cold start (no daemon; the launcher starts it) | ~190 ms |
| paste after Meta release | 2–7 ms |
| capture: text | 8–25 ms |
| capture: 5 MB text | ~75 ms |
| capture: 4K picture | ~310 ms, mostly the owner encoding the PNG |
| flyout with 25 long text cards (offscreen paint) | 0.7 ms |
| memory | ~38 MB anon, ~160 MB RSS (mostly shared Qt libs/fonts) |
| leak check (`tests/stress.sh`) | RSS flat (±0.1 MB) between rounds: 2×60 distinct 1080p pictures, 2×300 open/close, 2×100 card menus |
| 4K screenshots (`tests/memory.sh`) | RssAnon flat at ~80 MB over 30 rounds (glibc defaults: 120–145 MB in the test, 555 MB live) |
| open with 25 picture cards | median 1 ms (daemon side) |
| idle | no timers; signals wake the loop through a socket |

Live stats: `python3 run.py --stats` (`open_ms` = request → paint).

## Tests

```
tests/all.sh [outdir]
```

1. Offscreen unit tests (`tests/test_offscreen.py`): store, capture, paste data, popup keys and mouse, timing, Screenshots lookup.
2. End-to-end test (`tests/run-hidden-xfce.sh`): every hidden suite (this, stress, memory, crash) runs through the shared harness `nfua_hidden` (nfua_common; the bodies are in `tests/inner/`) and presses keys with `nfua_common.testing.keys`, never `xdotool key`; only mouse and window calls use xdotool. Private Xvfb (200 % scale), private bus, own xfconfd on the test's config home, throwaway xfwm4, xfsettingsd giving Insert / Super+V from a private `xfce4-keyboard-shortcuts.xml`, a stand-in tray service, and a paste target (`tests/target.py`). It covers cold start, text/Ukrainian/emoji/5 MB/rich text, a 4K picture, file lists, secret items, held modifiers, filter, click, menus (incl. Copy file location), restart persistence, speed, the D-Bus API via `gdbus`, and that no KF6 libraries are loaded. It saves `flyout.png`.
3. Crash test (`tests/crash.sh`, 51 checks): see the crash and stability pass above.
4. Stress and leak test (`tests/stress.sh`, 17 checks, ~4 min, own Xvfb/D-Bus): clipboard spam, pictures, open/close and menu cycles with memory compared between rounds, the D-Bus API, and restore after the owner quits or clears.
5. Memory test with real-size 4K screenshots (`tests/memory.sh`, 4 checks, ~40 s per 4 rounds): see "Memory held by glibc" above.
6. `--keys` (`tests/keys_test.py`, no display, throwaway HOME): the launcher (built into a throwaway folder) and `run.py` print `settings.KEYS`; with a stand-in daemon on the private socket the launcher sends nothing for `--keys` / `--status` and SHOW for a bare launch / `--show`.
7. Fonts (`tests/fonts_test.py`, offscreen): the flyout, its menus and the emoji picker take the shell's UI font role (`nfua_common.fonts`), never a named family.
8. BadWindow (`tests/badwindow_test.py`, hidden screen without a window manager): `xutil.window_class()` on a window destroyed before or while it is read, and on a `_NET_ACTIVE_WINDOW` that names a gone window, returns `[]` and the process lives on (Xlib's default error handler printed the error and exited the daemon).

Nothing in the tests touches `:0`, the real clipboard or the real history.

## Install / undo

- **Launcher:** `~/.local/share/applications/nfua-clipboard.desktop`, which runs `~/.local/bin/nfua-clipboard`.
- **Shortcuts:** Xfce custom commands Insert and `<Super>v` (see "Xfce desktop").
- **Autostart:** `~/.config/autostart/nfua-clipboard.desktop` (`run.py --daemon`).
- **Restart the daemon after code changes:** `python3 <repo>/run.py --restart` (nfua_common's restart: quits the daemon, starts a clean one as the user unit `win10clipboard` with the session's environment, no `CLAUDE*` variables; refused while the flyout is open).
- **Undo:** remove the two Xfce shortcuts, the launcher and the autostart file.

## Taskbar on any edge (2026-11-16)
`bargeo.py` reads the taskbar geometry (`nfua_common.taskbar.geometry()` when the library has it, else `$NFUA_TASKBAR_GEOMETRY_FILE` / `$XDG_RUNTIME_DIR/win10taskbar/geometry.json`, read at each open, no watching). The flyout stays inside `workarea` (on the bar's monitor) and opens flush against the bar on its side (`popups_open`: up / down / right / left); the default tray point is the bar's `parts.tray`. No file = the old rule. Test: `tests/test_taskbar.py` (pictures `flyout-<edge>.png`).


## Names (the move to NFUA OS, 2026-11-20)

Command / socket / lock / unit / window class / icon: `nfua-clipboard`; folders: `~/.config/nfua/clipboard/clipboard.json`,
`~/.local/share/nfua/clipboard/` (history), `~/.cache/nfua/clipboard/` (log). Environment: `$NFUA_CLIPBOARD_*` first; the
variable of the former name is still read. `wire.migrate()` (every start, two lookups when nothing is to do) copies the former
settings file and the history folder `~/.local/share/win10clipboard/` once; the old ones stay. `install.py` (`--undo`,
`--status`) builds the launcher, writes the menu entry, autostart and icons and keeps the former command as a link
(the Xfce shortcuts Insert and Super+V still call it). While a daemon of the former name still runs, `run.py` and the
launcher talk to it (and `--restart` quits it), so there is never a second daemon; it ends at the first restart.
Test: `tests/migrate_test.py` (throwaway HOME).

## Package (distro, NFUA OS M3)
`python3 -I -B install.py --system --destdir DIR` writes the package `nfua-clipboard` (architecture amd64) under DIR
and nothing else: the code in `/usr/lib/nfua/nfua-clipboard/` (no `tools/`, no client source), the C client
`/usr/bin/nfua-clipboard` built there from `client.c` with the installed `run.py` baked in, the menu entry, the app
icon in each hicolor size (1x and @2, the carried pictures byte for byte) and the NFUA session's login entry
`/etc/xdg/xdg-nfua/autostart/nfua-clipboard.desktop` (`OnlyShowIn=XFCE;`). Keys (`[[hotkey]]` rows of
`packaging/package.toml`): Win+V, and Win+. / Win+; for the emoji picker. Insert is not a distro default (it
would take the Insert key from every user; this PC keeps it through the user install).
Test: `tests/system_stage.py` (in the suite; stages with a fresh HOME exactly as the ISO pipeline does, checks the file list, wrappers, entries, the K2 file and that the real HOME, /usr and /etc stay unchanged). The user install above is unchanged.
