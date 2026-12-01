# nfua-keys: a lone tap of the Win key opens the Start menu

Own replacement for xcape (2026-11-16). xcape turned a lone Super tap into a fake Alt+F1, and
the Xfce shortcut `<Alt>F1` then opened the menu. The fake key was the weak part: a visible Alt
press in the focused program, a stuck Alt when xcape died in between, lost taps under a grab.

`nfua-keys-watch` (C, `nfua-keys.c`) sends no key at all. It listens to XInput2 raw key and
button events on the root window and, when Super_L or Super_R went down and up alone within the
time limit, sends the line `t` (toggle) to the Start menu's own command socket. No grab of any
kind, nothing changed in the X server, not linked against XTest.

**Status: switched on by the user on 2026-11-16 08:14 (`install.py`); runs as the user unit
`nfua-keys`; xcape is stopped and its autostart entry is `Hidden=true`. xcape stays installed until
nfua-keys has proven itself. Back to xcape: `install.py --undo`.**

## Switch (the USER runs these; a Claude session may only use `--dry-run`)

```bash
python3 <repo>/install.py          # xcape off (autostart hidden, stopped by pid), nfua-keys on
python3 <repo>/install.py --undo   # nfua-keys off and removed, xcape back
```

xcape not installed any more (the package was removed after nfua-keys proved itself): the undo
does not fail; nfua-keys is switched off and a lone tap of the Win key then does nothing (Alt+F1
and the Start button still open the menu). To have xcape back, install it yourself
(`sudo apt install xcape`) and run the undo once more: it shows xcape's login entry again and
starts it.

`--no-start` changes the files only; `--dry-run` prints what would be done. Only the home folder
is touched: `~/.local/bin/nfua-keys`, `~/.local/bin/nfua-keys-watch` (links),
`~/.config/autostart/nfua-keys.desktop`, `Hidden=true` in `~/.config/autostart/xcape-meta.desktop`,
`~/.config/nfua/keys/`. The `<Alt>F1` Xfce shortcut is not touched and keeps opening the menu.

## What counts as a tap

- Win down and up within `timeout_ms` (default 400, measured with the X server's event times).
- Nothing else in between: any other key (Win+X, Win+R, Win+S, Win+A, Win+V, Win+Shift+S, Win+L…),
  any mouse button or wheel step, or the second Win key spoils it.
- Nothing else held when Win goes down (a key or a mouse button).
- Auto-repeat of the held Win key is ignored (it does not restart the clock).
- The check "is something else held" uses the server's state AND the helper's own record of
  events, and errs towards "held": a tap is never invented. A release the helper never saw costs
  one tap, then the record is clean again.
- Not when the ACTIVE window's class or instance name matches an entry of `exclude`
  (default `cs2`, `steam_app`: the game classes of `~/.imwheelrc`; Proton games are `steam_app_<id>`).

## Commands

| | |
|---|---|
| `nfua-keys` | start the helper if it is not running |
| `nfua-keys --status` | JSON: `running`, `pid`, `taps_seen`, `fired`, `spoiled`, `too_long`, `excluded`, `switched_off`, `action_failed`, `last_error`, `win_keycodes`, `settings` |
| `nfua-keys --get KEY` / `--set KEY=VALUE …` | settings below; the running helper takes a change over at once (it watches the file) |
| `nfua-keys --restart` | stop by pid, start as user unit `nfua-keys` (restart on failure) |
| `nfua-keys --quit` | stop by pid (only a `nfua-keys-watch` of this display) |
| `nfua-keys-watch -v` | the helper in the foreground with one line per tap |

Settings (`~/.config/nfua/keys/config.json`; no file = defaults; a broken file changes nothing
and is reported in `last_error`):

| key | default | |
|---|---|---|
| `enabled` | true | false: the helper stays, taps do nothing |
| `timeout_ms` | 400 | 50 to 5000 |
| `exclude` | `["cs2", "steam_app"]` | extended regular expressions, no case, tried on class and instance of the active window |
| `action` | `[]` | `[]` = the Start menu; else a command line (`--set 'action=prog arg'`) run detached (descriptors 0, 1, 2 only, default signals) |
| `cad_enabled` | true | Ctrl+Alt+Del asks the Ctrl+Alt+Del window / opens the fallback menu |
| `cad_ack_ms` | 300 | 100 to 2000: wait for the Ctrl+Alt+Del screen's OK before the fallback menu |

The Start menu action: the Start menu's socket (names: see Names below), line `t`, answer `OK` awaited for 0.4 s. When nobody listens the
menu program is started: `$NFUA_KEYS_MENU` (its Python script) if set, else the command
`nfua-startmenu` (PATH, then `~/.local/bin`); neither = a log line, nothing started.

## Ctrl+Alt+Del (since 2026-11-16, spec: nfua-cad's `DESIGN.md` section 10)

The helper also takes **Ctrl+Alt+Del** from the same raw events, so it works while a game holds
the keyboard. Any Ctrl, any Alt / Meta (not AltGr), and Delete or the keypad Delete (NumLock on or
off). It fires on the Delete press only, and only when Ctrl and Alt are held in the helper's own
record or the server's. Auto-repeat never fires again. Win or Shift held do not matter. It is not
subject to `enabled` or `exclude` (an emergency key); its own switch is `cad_enabled`.

1. It sends `SHOW keys mono=<CLOCK_MONOTONIC ms at sending> wait=<cad_ack_ms>` to the
   Ctrl+Alt+Del window's socket (`$NFUA_CAD_SERVER`, else
   `$XDG_RUNTIME_DIR/nfua-cad-<uid>-<display>.sock`; see Names below) and waits up to `cad_ack_ms` (300 ms) for a
   line starting with `OK`, then closes the connection. The screen uses the shared clock to cancel a
   show it could not paint by mono + wait - 10 ms: it hides again and answers `LATE`.
2. On no OK (`LATE`, `ERR …`, no answer in time, nobody listening), the **fallback menu** opens (`cadmenu.c`, inside the helper: no new process, Xlib +
   Xft, no grab). When nobody listened at all, it also starts `nfua-cad --restart` detached. A
   second Ctrl+Alt+Del while the menu is up is ignored.

The fallback menu is black and covers the primary monitor. It shows the shell's **ui font role** at
16 px × (Xft.dpi / 96) without antialiasing, is re-raised every 250 ms, and is driven by raw keys and
clicks only (keys also reach the focused program). No family is named in the code (since 2026-11-27):
the choice is read at each opening as `nfua_common.fonts.choices()` makes it, `font-roles.json` in the
shell folder (`$NFUA_SHELL_FONT_ROLES_FILE`, else `$XDG_CONFIG_HOME/nfua/shell/font-roles.json`,
`"ui": "Family"` or `{"family": ...}`), else the desktop's own font (xsettings `Gtk/FontName`, size and
style words cut off); fontconfig is then asked for that family, then the free defaults `Selawik`,
`Liberation Sans`, `sans-serif`, so a family that is not installed ends on a free font (a metric twin
through fontconfig's own aliases first). Status `cad_menu.font` (the family fontconfig gave),
`font_choice`, `font_source` (`file`, `desktop` or empty). This PC: the desktop font, as before. The
footer says only "Frozen screen: Ctrl+Alt+F3 opens a text console.":

| key | row | command (detached) |
|---|---|---|
| 1 | Task Manager | `nfua-taskmgr --show` |
| 2 | Force-kill the focused app (title, pid) | `kill -9` + `XKillClient`; greyed for protected processes |
| 3 | Restart the window manager | `xfwm4 --replace` |
| 4 | Restart the Ctrl+Alt+Del window | `nfua-cad --restart`, then SHOW again after 1.5 s (no second fallback) |
| 5 | Sign out | `xfce4-session-logout --logout` |
| Esc | Close this menu | |

Keys 1-5 and keypad 1-5, Up / Down (skipping a greyed row), Return, Esc. A click is a press and
release of button 1 over the same row. Commands without a path are looked up on `PATH`, then in
`~/.local/bin`. Tests replace them through `$NFUA_KEYS_CAD_TASKMGR`, `…_WM`, `…_RESTART`,
`…_SIGNOUT`, honoured only together with `NFUA_KEYS_TEST=1`.

**Protected processes** (row 2 greyed): Task Manager's critical names, the shell-guarded ones
(lock screen, `nfua-power`, `nfua-keys-watch`, `nfua-cad`, the greeters), pid 1, other users'
processes and the helper itself. For script residents (`python3 …/nfua-cad/run.py`, also run by
`perl`, `sh` or `bash`) the script's folder and file name count too. The script is found as the
interpreter's own parser finds it: its options are skipped, clusters (`-IuB`) and values included
(`-W ignore`, `-X dev`, `perl -I lib`, `bash -o pipefail`), `--` ends them; `-c` / `-m` / `-e` /
stdin run no file, so only the name of the process counts there (H-15: before 2026-11-26 the
first argument was taken as is, and `python3 -I …/nfua-cad/run.py` was not protected). The names come from the shell-wide list of the library,
`nfua_common/data/protected.txt` ( first word of a line, `#` comments, names compared on
their first 15 bytes like `comm`); `$NFUA_KEYS_PROTECTED` replaces it in tests, and only together with `NFUA_KEYS_TEST=1` (like
Task Manager's and the Ctrl+Alt+Del screen's stand-in lists). When no list can
be read, a small built-in copy of the session-critical names is used (Xorg, X, lightdm,
xfce4-session, xfwm4, dbus-daemon, systemd, systemd-logind, init, nfua-lockscreen, xsecurelock,
nfua-power, nfua-keys, nfua-keys-watch, nfua-cad, and the old names win10lockscreen, win10power, win10cad). `cad_menu.protected_list` in the status says
which list was used.

Status fields: `cad_enabled`, `cad_ack_ms`, `cad_shown`, `cad_fallback`, `cad_switched_off`,
`cad_ignored`, `cad_restarts`, `cad_resends`, `cad_last_ms` (the screen's own "OK shown <ms>"),
`cad_last_wait_ms`, `cad_last_reply`, `cad_menu_up`, `cad_menu_opened`, `cad_menu_ms`,
`cad_menu_last_row`, `cad_menu` (while up: geometry, scale, focused app, row rectangles),
`del_keycodes`, `ctrl_keycodes`, `alt_keycodes`.

## Behaviour to know

- Not running = the Win combinations work as before, only the lone tap does nothing.
- Raw events arrive while a menu, a popup or a game holds a keyboard / pointer grab, so the tap
  works there too (xcape's did not). In a full-screen game a Win tap therefore opens the menu
  over the game unless its class is in `exclude`.
- Keyboard re-plug / layout change: the Win keycodes are read again on MappingNotify, on the XKB
  map / new-keyboard events and on an XInput2 hierarchy change. No polling.
- Idle: blocked in `poll()` on the X connection, a self-pipe of its signal handler (a SIGTERM / SIGINT /
  SIGHUP that came between the loop's last look at its quit flag and `poll()` used to wait for the next X
  event, on a quiet desktop for ever; 2026-11-27) and an inotify descriptor; 0 wake-ups. Root
  property changes (for the last active window) wake it only when a property of the root changes.
  While the fallback menu is up it wakes every 250 ms to stay on top.
- If xcape and nfua-keys both run, a tap toggles the menu twice (opens and closes). The switch
  command stops xcape and warns if it could not.
- One copy per display: lock `$XDG_RUNTIME_DIR/nfua-keys_<display>.lock` (pid inside), status
  `…/nfua-keys_<display>.status.json`.
- **No answering X display at the start** (2026-11-26; sign-in while X is slow, the unit's restart after X
  went away): it used to print "cannot open display" and exit 1 at once, which the unit's Restart=on-failure
  ran every second until systemd's start limit. Now (`xwait.h`, the C form of the library's
  `x11.wait_for_display`) it tries XOpenDisplay every 0.25 s for up to `NFUA_DISPLAY_WAIT` seconds (8; 0 =
  one try; the first good connection is its own, a normal start costs nothing more). When the display
  never answers: one line `nfua-keys: no X display :N after 8 s (...)`, up to `NFUA_KEYS_DISPLAY_TRIES`
  further waits (5) `NFUA_KEYS_DISPLAY_PAUSE` seconds apart (2), then a give-up line and **exit 0** (the
  unit leaves it; the autostart entry has no restarter anyway, so the tries happen in the helper itself).
  `NFUA_KEYS_DISPLAY_TRIES=0`: exit **75** (EX_TEMPFAIL) after the first wait, for an outside restarter.
  No DISPLAY: exit 1 as before; a name that is not a display, or a test display below :100 inside a harness
  (`$NFUA_HARNESS`): exit 75 at once. The display's lock is held while it waits (a second copy exits 0).
- **X gone while running**: Xlib's own IO error handler ends it with exit 1 (no signal, no core); the
  unit's restart then waits as above.

## Tests

`tests/all.sh` (last line "N passed, M failed"): `tests/test-tap.c` (tap logic, settings reader,
no X) and `tests/hidden.py` on a private hidden screen through `nfua_hidden` (keys faked there by
`tests/keyinject`, which refuses `:0` and any server that is not Xvfb). The switch script is
tested there in a throwaway home with a stand-in xcape.
`tests/displaywait.sh [binary]` (13 checks, no hidden screen of the harness: its own Xvfb from :170 up and a
dead display from :900 up, private runtime / config folders, core limit 1 byte): exit 75 after ~1 s with one
line, 2 retries then exit 0, the lock held while waiting and free after, no DISPLAY = exit 1, a harness
display below :100 never tried, a display started 1 s late is taken, a normal start prints nothing, X
killed while running = exit 1.
`tests/sigwait.sh [binary]` (6 checks, own Xvfb from :200 up): the test hook `NFUA_KEYS_TEST_WAIT_DELAY_MS`
(only with `NFUA_KEYS_TEST=1`) pauses the helper between the last look at its quit flag and `poll()` and says so
on stderr; SIGTERM / SIGHUP sent inside that pause end it at once (a build without the self-pipe never ends).
`tests/hidden.py` also checks that a command run as the action gets exactly descriptors 0, 1, 2 (the spare
`/dev/null` descriptor stayed open in it before) and the default SIGPIPE, and the menu's font choice (roles file,
desktop font, a family that is not installed).

**The guard** (`target_refusal()` in `install.py`): a run with any test marker (`NFUA_HIDDEN_DISPLAY`,
`NFUA_HARNESS`, `NFUA_COMMON_HIDDEN`, `NFUA_COMMON_RESTART_TEST`, …) may change only a throwaway home
on the hidden screen. It is refused when `DISPLAY` is not that screen, or when `HOME` or
`XDG_CONFIG_HOME` is the real home or lies inside the real `.config` / `.local`. A run without
markers changes the real home only when `HOME` is the account's real home, it is not running as
root and it is not an automation session. A refused run exits 1 before changing anything; `--dry-run`
only prints. An automation session = any marker variable from `nfua_common.automation`:
install and `--undo` first call
`automation.refuse()` (exit 3 on the real home; walks parent processes when run as root), then the guard above. `tests/hidden.py` proves the refusals, using throwaway homes only; the real-home cases
are checked as a pure function. `tests/realfiles.py` records the real home's switch files and the
real helper's pids on the real screens before the suite, and compares them after it.

One program beside `ctrl-shift-layout`, not merged into it: the layout switch works and is
essential, and a shared process would make a fault in one job take the other down.

## Names (NFUA rename)

Helper `nfua-keys-watch` (`nfua-keys.c`), front end `nfua-keys`, autostart entry
`nfua-keys.desktop`, user unit `nfua-keys`, runtime `$XDG_RUNTIME_DIR/nfua-keys_<display>.*`,
settings `~/.config/nfua/keys/` (library `paths.config_dir("keys")`), environment `NFUA_KEYS_*`,
library `nfua_common` (`$NFUA_COMMON`, else sibling `nfua-common` or installed).

- **Settings move**: when a legacy settings folder exists (from `nfua_common.legacy`), it is copied
  once to `~/.config/nfua/keys/` (`paths.migrate`, by the front end at any call and by `install.py`);
  `install.py` then renames it to `<legacy>.migrated-<date>` (never deleted); `install.py --undo`
  renames it back.
- `install.py` removes leftovers of any legacy names listed in the transition table.
- **Other apps**: Start menu socket `$NFUA_STARTMENU_SERVER`, else `nfua-startmenu_<display>.0.sock`,
  `nfua-startmenu-<uid>-<display>.sock`; menu command `nfua-startmenu`. Ctrl+Alt+Del screen
  `$NFUA_CAD_SERVER`, else `nfua-cad-<uid>-<display>.sock`; commands `nfua-cad`, `nfua-taskmgr`.
  The library protected list is `nfua_common/data/protected.txt` (`$NFUA_COMMON`, packaged path,
  or sibling `nfua-common`).

## Package (distro, NFUA OS M3)
`python3 -I -B install.py --system --destdir DIR` (handled before the switch's own guards) writes the package
`nfua-keys` (architecture amd64) under DIR and nothing else: `/usr/lib/nfua/nfua-keys/nfua-keys` (front end),
`nfua-keys-watch` compiled there like `build.sh` with `NFUA_KEYS_PROTECTED_FILE` = the library package's
`/usr/lib/python3/dist-packages/nfua_common/data/protected.txt` (read after `$NFUA_COMMON`, before the
checkout path and the built-in list), the command `/usr/bin/nfua-keys` and the NFUA session's login entry
`/etc/xdg/xdg-nfua/autostart/nfua-keys.desktop` (the helper itself, `OnlyShowIn=XFCE;`). No xcape step, no
`[[hotkey]]` rows (raw key events, no shortcut). `build.sh` (the user build) is unchanged.
Test: `tests/system_stage.py` (in the suite; stages with a fresh HOME exactly as the ISO pipeline does, checks the file list, wrappers, entries, the K2 file and that the real HOME, /usr and /etc stay unchanged). The user install above is unchanged.
