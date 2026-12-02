# nfua-cad: the Ctrl+Alt+Del screen

An emergency page over everything, also when a full-screen game or a frozen popup holds the
keyboard and mouse. It looks like the classic Ctrl+Alt+Del screen (Lock, Switch user, Sign out,
Change a password, Task Manager, Cancel, power button). When something hangs, a **Not responding**
panel appears on top with **End task / Force kill / Kill game**. **Troubleshoot ▸** restarts the
taskbar, desktop, File Explorer, window manager or display, and has a pick-a-window mode.
Design and spike: `DESIGN.md`. Brief: `briefs/nfua-cad.md` in the shell's notes.

## How it works

- **Resident and pre-built.** `nfua-cad --daemon` starts at login, creates the full-screen
  override-redirect window once and keeps it unmapped. A SHOW only maps it. SHOW → painted and
  on top: **11-14 ms median** on the hidden 4K test screen (target ≤ 50 ms).
- **Three triggers, one SHOW** (idempotent): the raw-event chord in `nfua-keys`, the Xfce shortcut
  `<Primary><Alt>Delete` → `nfua-cad --show`, and `nfua-cad --show` itself.
- **Input.** The page tries its own keyboard + mouse grab (on its input thread's own X
  connection). If another program holds them, the page still works: it reads XInput2 *raw* key /
  button / motion events, which reach every client during another client's grab. That is
  **raw mode**. A pale-yellow line under the list says that keys also reach the other program,
  and the likely culprit's Force kill is focused, so one key (F or Enter) ends it. Its grabs end
  with its X connection, and the page switches back to normal (grab) mode.
- **The chord's own grab.** xfsettingsd's Ctrl+Alt+Del shortcut grabs the keyboard while Delete
  is held. The page retries its grab every 40 ms and only calls it raw mode 150 ms after every
  key is up (`grab_settle_ms`).
- **Not responding** (the classic rule). While the page is up, every client window it may talk
  about gets a `_NET_WM_PING` each second, with 400 ms to answer (`ping_ms`).
  - A window is listed as Not responding after **5 s without any answer**
    (`not_responding_s`), or when it missed most pings (60 %, at least 3) over that long: a
    stuck game that pumps its messages only now and then counts too (GTA IV under Proton,
    2026-11-20, sat on "Waiting for 1 window to answer…" for ever). The row shows its age.
  - Until then the window already has a row, **Not answering for N s**, with End task / Force
    kill (never preselected): the wait never hides it.
  - The page only talks about viewable windows in the Normal state of type normal / dialog. It
    skips minimized, withdrawn, desktop, dock, splash and notification windows, and windows of
    protected or session-part processes unless they are the active one.
  - Pongs are read with SubstructureNotify AND StructureNotify selected on the root: Qt 6 sends
    its answer with StructureNotify|SubstructureRedirect. Without StructureNotify every Qt app
    looked hung (the first real press, 2026-11-16).
  - X windows are matched to processes through the X-Resource extension (also right for Proton /
    Wine). When the window's `_NET_WM_PID` names a child of that X client (a loader / wrapper),
    the child is the program and the X client its owner; both end. A Wine program's row names
    its Wine program (`GTAIV.exe` from `Z:\...\GTAIV.exe`). Hints from /proc: waiting for the
    disk, busy, stopped.
- **Every program is listed** (2026-11-20, user: "ctrl alt del must catch those windows"): one
  row per process with a window the page may talk about, plus big (≥ half the screen)
  override-redirect windows of games that draw without the window manager. Order: hung + last
  active, hung + full screen, other hung, not answering yet, (raw mode: the last active window,
  the full-screen window, foreign popups), then every other program top first. Five rows show
  at a time (fewer on a short screen, below); the list scrolls with Tab / arrows past its edge and the mouse wheel, digits 1-5
  pick the rows on screen, the header says "3–7 of 12 programs".
- **Focus.** It is always on Lock (not drawn until a key is used), as on the classic desktop. Only in raw
  mode, and only for a **confirmed** hung window that is the active or full-screen one, is that
  window's Force kill preselected. A button looks like the default only while it has the focus.
  Rows arriving each second never move a focus the user or the page set.
- **End task** sends the close request (WM_DELETE_WINDOW), then SIGTERM, each with 2 s to work
  (`end_wait_ms`), then offers Force kill. On a Not responding / not answering window it skips
  the close request: SIGTERM, 1.5 s grace, then the Force kill below. **Force kill** = SIGKILL
  of the program (+ its window's X owner when that is another endable process) + `XKillClient`,
  then the Wine helpers of its prefix (wineserver, services.exe, winedevice.exe, explorer.exe,
  Proton's steam.exe stub…) only when no other Wine program still uses that prefix.
  **Kill game** (Proton / Wine / gamescope) lists, then ends (SIGTERM grace then SIGKILL,
  verifying PID start times and respecting `nfua_common.automation`), the game launch's processes
  (`reaper AppId=...`, `STEAM_GAME` / `SteamAppId`, `gamescope`, Wine prefix trees) — including
  withdrawn / unmapped games with no X11 window (labeled **Window hidden**); the game launcher
  itself keeps running.
- **Never offered:** what the shell-wide list says (`nfua_common.protected.is_protected(pid)`,
  file `nfua_common/data/protected.txt` (library 0.1.28): Xorg, the greeters, xfce4-session,
  xfwm4, dbus, systemd / logind, the lock screen, nfua-power, nfua-keys, nfua-cad), pid 1 and
  kernel threads. nfua-cad keeps no list of its own. This covers End task, Force kill, Kill game,
  the Not responding panel and pick mode. A protected member of a Proton prefix group is listed
  on the Kill game page ("Not ended (protected)") and never signalled. Session parts
  (xfsettingsd, pipewire …) are not in that list: they ask first.
- **Actions** run detached with the session environment. The page never waits on them.
  - Sign out waits 3 s for `xfce4-session-logout` and says so if the session didn't answer
    (never forced).
  - Shut down and Restart use the taskbar's own power commands. "Shut down or sign out…" opens
    the taskbar's box; if the taskbar doesn't answer, the page's own power menu comes back.
- **Idle**: 0 wake-ups while hidden (only root property changes are watched, for the
  active-window history).

- **Short screens** (1366x768, 1280x800 at 100 %): when the list, the links, the raw-mode note
  or a status line would reach Cancel, Cancel moves down to just above the footer, the gap under
  the list shrinks, the list shows fewer rows (it scrolls; digits pick the rows on screen) and the
  Troubleshoot page moves its links up. A culprit row below the shown rows is scrolled up so its
  Force kill can still be preselected. 1080p and 4K at 200 % keep the classic layout unchanged
  (`tests/test_logic.py`: no overlaps on 1366x768 / 1280x800 / 1280x720, the 4K places pinned).

## Keys on the page

| key | does |
|---|---|
| ↑ ↓ ← → Tab Shift+Tab | move the focus (the first key only shows the frame, as on the classic desktop) |
| Enter, Space | activate |
| Esc | Cancel / back / close the power menu / leave pick mode |
| L S O P T | Lock, Switch user, Sign out, Change a password, Task Manager |
| E F G | End task, Force kill, Kill game (focused or culprit row) |
| 1-5 | focus that Not responding row |
| R, U, K | Troubleshoot, power menu, pick a window |
| B D X W Y | (Troubleshoot) taskbar, desktop, File Explorer, window manager, display |

## Commands

| | |
|---|---|
| `nfua-cad --show` | show the page (starts the resident when it is not running) |
| `nfua-cad --hide` | hide it |
| `nfua-cad --status` | JSON: running, visible, mode (grab / settling / raw), rows, focus, timings (`show_ms`, `end_to_end_ms`), counts, settings, look |
| `nfua-cad --list [--json]` | client windows now (pid from XRes, ping state, protection, game group) plus withdrawn / unmapped games found in `/proc` (`hidden_games`, read-only, ~0.4 s) |
| `nfua-cad --get KEY` / `--set KEY=VALUE` / `--keys` | settings (`~/.config/nfua/cad/config.json`): `theme` follow / dark / light, `ping_ms`, `grab_settle_ms`, `show_footer_limits`, `end_wait_ms` |
| `nfua-cad --daemon` / `--quit` / `--restart` | resident (user unit `nfua-cad` after `--restart`) |

Optional `"commands"` in the config file replace any command (`{"commands": {"lock": "…"}}`).
Socket `$XDG_RUNTIME_DIR/nfua-cad-<uid>-<display>.sock` (`$NFUA_CAD_SERVER` overrides), one
line each way: `SHOW <source> [mono=<ms> wait=<ms>]` → `OK shown <ms> <mode>` / `OK already
<mode>` / `LATE`; `HIDE`, `PING`, `STATUS`, `QUIT`, `GET` / `SET`.

## Limits (also in the page's footer)

- **Raw mode**: keys and clicks on the page also reach the program that holds the grab (a game
  may act on Enter, Esc or digits). Force kill ends that.
- **Frozen devices.** A program can hold a grab in sync mode and never let go. Then the X server
  queues every key and click, and no X client gets them, nfua-keys included (measured in the
  spike: they arrive only after the freezer is killed). The same holds when Xorg, the GPU or the
  X server itself hangs. Ways out:
  - SSH from the 2nd PC (`kill` the program)
  - Alt+SysRq S, U, B: sync, remount read-only, reboot (`kernel.sysrq = 176`)
  - Ctrl+Alt+F3 (text console) only while Xorg still reads input
- A game that page-flips on NVIDIA is expected to stop flipping while the page overlaps it (the
  driver's normal behaviour). This is proven on Xvfb only: the first real check is a press in a
  game after the switch-over.

## Start without an answering X display (2026-11-26)

The display wait is the library's (nfua_common 0.2.38): `instance.lock` calls `x11.require_display`
before the QApplication, waits up to `NFUA_DISPLAY_WAIT` seconds (8) and exits 75 with one line instead of
Qt's abort + core. Neither starter took the 75 as "not there yet": the autostart entry has no restarter, and
the unit's Restart=on-failure (RestartSec=1) would run the 8 s wait every ~9 s for ever (systemd's start
limit, 5 in 10 s, is never reached). So `run.py --daemon` (`run_resident`) starts it again
`NFUA_CAD_DISPLAY_PAUSE` seconds later (2), at most `NFUA_CAD_DISPLAY_TRIES` times in a row (5), then
gives up with **exit 0** and a line (the unit leaves it). `NFUA_CAD_DISPLAY_TRIES=0`: exit 75 at once for an
outside restarter. Every other exit is unchanged. X gone while running: whichever connection notices first
ends the program, Qt's ("The X11 connection broke", exit 1) or the C helper's (`_exit(3)`, "cadx: X
connection lost"; seen on a private Xvfb killed under it: exit 3): no signal, no core.

## The C helper is built, not stored

`build/` is not in git. `nfua-cad --daemon`, `--restart` and `--list` call `nfua_cad/build.py`
first. It rebuilds `build/libnfuacadx.so` when the file is missing or older than `src/cadx.c`:
into a temporary file, then renamed over the old one, so a running copy keeps its loaded file.
If the build fails, `--restart` refuses BEFORE stopping the running copy and says why (found
2026-11-16: a fast-forward brought new C source, the old library lacked a symbol, and the unit
failed until a manual `./build.sh`).

## Install (user space; the coordinator deploys)

```bash
python3 <repo>/install.py            # build, ~/.local/bin/nfua-cad, autostart, icon, start unit nfua-cad
python3 <repo>/install.py --status
python3 <repo>/install.py --undo     # stop + remove exactly what was installed
```

The icon (theme name `nfua-cad`, slot `cad.app`): the user's set "Apps & Admin Tools", picture `app-cad` (CC0).
`icons/app/` carries its exact PNG per size + SVG (`SOURCE.txt` = sha256 + origin); install.py copies them into
hicolor 16-256 byte for byte, the autostart entry names it, and the resident sets it as the window icon of its
page and dialogs (`appicon.py`, `tests/appicon_test.py`).

install.py also binds the Xfce shortcut `<Primary><Alt>Delete` to `~/.local/bin/nfua-cad --show`, but
only when it ran this screen (old or new name) or nothing; another program's binding is left alone. The
previous command is remembered and `--undo` puts it back. The `nfua-keys` raw chord: `docs/HANDOVER.md`.

### Move from the old name (rename phase 4, wave 1)

| Old | New | What happens |
|---|---|---|
| command `~/.local/bin/win10cad` | `~/.local/bin/nfua-cad` | never created since wave 2c (nfua-keys runs `nfua-cad --restart` first); an old one still there is left alone (the coordinator removes it) |
| socket `$XDG_RUNTIME_DIR/win10cad-<uid>-<n>.sock` | `nfua-cad-<uid>-<n>.sock` | never created since wave 2c (nfua-keys connects to the new name first); `run.py` only asks an old copy there during a switch-over |
| settings `~/.config/win10cad/` | `~/.config/nfua/cad/` | copied once at the resident's start (`nfua_common.paths.migrate`); install.py then renames the old folder `win10cad.migrated-<date>` (never deleted) |
| autostart `win10cad.desktop`, icons `win10cad.png` | `nfua-cad.desktop`, `nfua-cad.png` | the old files are removed by install.py and remembered |
| `$WIN10CAD_*`, `$WIN10COMMON` | `$NFUA_CAD_*`, `$NFUA_COMMON` | the old names are still read when the new one is not set |
| package `win10cad/`, `libwin10cadx.so` | `nfua_cad/`, `libnfuacadx.so` | |

`install.py --undo` puts every old file, the old folder name and the old binding back. Since wave 2c
install.py creates no old name at all (`--status`: `old_names_created` is empty).

## Tests

`tests/all.sh` (last line "N passed, M failed"). It runs only on hidden screens :100+, with a
throwaway HOME and a stand-in for every real command (`NFUA_CAD_TEST=1` refuses anything that is
not a stand-in). The parts:
- `test_logic.py`: model, culprit order, fake /proc Proton groups, protected list ⊇ Task
  Manager's `criticalNames()`, command guard.
- `gui_test.py`, run in both looks. It uses stand-in games (`build/fakegame`: grabs keyboard +
  mouse, hangs or answers pings, override popup, passive Ctrl+Alt+Del grab) and covers:
  - every page and key path, raw clicks, pick mode
  - End task, Force kill, Kill game (fake reaper + wineserver group)
  - protected and session processes
  - Sign out that doesn't answer, the taskbar box failing
  - keep-on-top, the late-SHOW cancel, idle wake-ups
- `displaywait_test.sh` (no harness screen: its own Xvfb from :170 up, a dead display from :900 up,
  throwaway folders, core limit 1 byte): exit 75 after ~1 s, 2 retries then exit 0, the lock free after,
  other exits unchanged, a display started 1 s late is taken.
- `install_test.sh`: the installer in the throwaway HOME.

Pictures land in `shots/` (`NFUA_CAD_ONLY=section,…` limits the GUI sections). The design spike
is `spike/run.sh`.

## Package (distro, NFUA OS M3)
`python3 -I -B install.py --system --destdir DIR` writes the package `nfua-cad` (architecture amd64) under DIR and
nothing else: the code in `/usr/lib/nfua/nfua-cad/` with `build/libnfuacadx.so` compiled there (same flags as
`build.sh`; no `src/`, `shots/`, `spike/`, `docs/`), the command `/usr/bin/nfua-cad`, the icon in each hicolor
size and the NFUA session's login entry `/etc/xdg/xdg-nfua/autostart/nfua-cad.desktop` (`nfua-cad --daemon`).
The packaged copy has no source, so `nfua_cad/build.py` treats its library as current (no rebuild in the
read-only folder; before, `--restart` / `--list` would have refused there). Ctrl+Alt+Del (`nfua-cad --show`)
is the `[[hotkey]]` row of `packaging/package.toml`.
Test: `tests/system_stage.py` (in the suite; stages with a fresh HOME exactly as the ISO pipeline does, checks the file list, wrappers, entries, the K2 file and that the real HOME, /usr and /etc stay unchanged). The user install above is unchanged.
