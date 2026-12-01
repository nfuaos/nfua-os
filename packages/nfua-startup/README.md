# NFUA Startup

A small window that lists only the **custom** things that start at login (the shell's own daemons,
watchers, tray apps and helpers, plus the user's own items from their user catalog), each with a check
box. Unchecked items don't start at the next login. It does not manage ordinary system services.
The only exceptions are the system autostart entries that earlier work switched off (groups "System items kept off" and "Xfce items kept off").

**Xfce only.**

Start menu → System → **NFUA Startup**, or `nfua-startup` (`~/.local/bin/nfua-startup` → `run.py`; the old command `autorunstuner` is kept for callers not moved yet, see `install.sh`).
`run.py --status` prints the same inventory as text.

## Command line (for other programs: Settings, the shell tools)

| Command | What | Writes? |
|---|---|---|
| `run.py --status` | inventory as text | no (strictly read-only, also skips the first-seen `defaults` snapshot) |
| `run.py --status --json` | `{"items":[{id, name, group, kind, owner, on, saved_choice, running, pids, next_run, only, essential, off_means, confirm, warn, warn_on, user_catalog}], "hidden":[…], "desktop", "user_catalog":{file, exists, items, errors}}` | no |
| `run.py --get ID` | `on` / `off` | no |
| `run.py --set ID on\|off [--now] [--yes]` | same path as the window's **Save** (`--now` = **Save and apply now**) | yes |
| `run.py --keys [--json]` | the keys `--get` / `--set` take in the shell's common form (`nfua_common.cli`): one on / off key per item id of `--status --json`, default = the first-run `defaults` snapshot (else the state on disk); `--json` = `{id: {kind, default, help, takes}}`. Read-only, no window, no display; checked before every other word | no |

| `run.py --profile list\|status [--json]` | the session profiles with a memory estimate; the current profile, the hardware recommendation and what undo would go back to | no |
| `run.py --profile show NAME [--json]` | what profile NAME changes here, item by item, with each item's measured memory | no |
| `run.py --profile apply NAME [--dry-run] [--yes] [--now]` | back up the current choices, then switch to NAME (`full`, `low-ram`, `headless`); `--dry-run` only prints the plan | yes (not with `--dry-run`) |
| `run.py --profile undo [--dry-run] [--yes] [--now]` | back to exactly the choices saved by the newest apply | yes (not with `--dry-run`) |

Keys are the catalog item ids (`--status --json`). `--set` refuses (exit 3, reason on stderr) whatever the window would ask about first: turning off an essential or `confirm` item, an item with a `warn` text, turning on one with `warn_on`, and every `--now`; `--yes` goes ahead. Unknown id, hidden row or bad value: exit 2. The app is not resident, so there is no running copy to update (an open window re-reads the config file under its lock before it saves, so it does not write an old choice back).

## Session profiles (`profiles.py`, Wave C, 2026-11-26)

| Profile | For | Turns off at login | Left alone on purpose |
|---|---|---|---|
| **Full** (`full`) | today's default; desktops and laptops with 8 GB or more | nothing: every profile item at its first-run default (`defaults`) | |
| **Balanced** (`balanced`) | trimming heavy standby preloaders while keeping core helpers warm | Photo Viewer background, Search flyout, Performance Presets wheel, Sticky Notes, Game Library Steam setup | Start menu, File Explorer, Task Manager, Snip, OSD |
| **Low-RAM / Lite** (`low-ram`) | 4 GB or less | the warm-standby copies, each of which still starts on demand when used: Start menu (a Start press: the menu's front end becomes the menu), File Explorer background, Photo Viewer background, Search flyout (Win+S starts the flyout unit), Task Manager background (Ctrl+Shift+Esc starts it), Volume and brightness indicator (the first volume key starts it), Screenshot tool daemon (Print runs one-shot, then starts it), Ctrl+Alt+Del screen (cold start; essential: asks first) | Phone Link (exits at once with no paired phone, H-40); the Snip Print watcher (~3 MB: Print keeps working while a menu, game or VM holds the keyboard, R2-15) |
| **Headless server** (`headless`) | a streaming or closet server without a monitor | Search service + Search flyout, Desktop (essential: asks first), Photo Viewer background, Phone Link, Event Viewer tray watcher | Taskbar, power-button handler, lock screen |

- A profile is a whole state of the items any profile touches (only those installed here): its own items off, the rest at their first-run default. So choosing a profile always gives the same result, and the current profile is recognised from the files ("custom" when they match none).
- **Low-RAM keeps the Snip Print watcher on (R2-15, 2026-11-27).** The first Low-RAM (2026-11-26) also turned it off. It is still a managed item (`was_off` in `profiles.py`), so on a machine that applied that version the profile shows as "custom" with an "out of date" hint (`--profile status`, `--status --json` → `profile.outdated`, the window's strip), and **the next apply** of Low-RAM (`nfua-startup --profile apply low-ram`, or Change profile… → Low-RAM; no `--yes` needed) turns the watcher back on, nothing else. There is no automatic migration: the login check keeps the saved choice until then. Undo of that apply goes back to the old state.
- **Never applied by itself.** The hardware recommendation is shown only (`--profile status`, `--status --json` → `profile`, the window's profile strip): MemTotal at or below 4.5 GB → Low-RAM; headless hints win over memory: display connectors present but none connected (`/sys/class/drm/card*-*/status`; no connector files at all, e.g. a driver without mode setting, says nothing), or a game-streaming host package installed. This PC (62.7 GB, HDMI connected) → Full, and it stays on Full.
- **Backup + undo.** `apply` first pushes the managed items' state (on disk + the saved choice, or that there was none) onto `profile_backups` in `config.json` (newest 20 kept), then switches them like Save (next login; `--now` like Save and apply now). `undo` pops the newest backup: the autostart files come back byte for byte and the saved choices exactly (a choice that did not exist is removed again). Chained applies undo one at a time. A failed switch keeps the backup.
- **Ask first.** The same rule as `--set` (`engine.asks_first`): turning off an essential / `confirm` / `warn` item or turning on a `warn_on` one needs `--yes` (exit 3 otherwise, nothing changed); the window lists every change and asks.
- **Memory estimate.** Each item's processes and their children are measured read-only (`/proc/<pid>/smaps_rollup`: Pss + SwapPss); an item not running falls back to its unit's memory 30 s after login (`costs.json`). The estimate covers the shell's own items only (not the user catalog, not "Other"). Measured on this PC 2026-11-26 (4K at 200 %, many windows open): Full ~1071 MB, Low-RAM ~657 MB, Headless ~596 MB; biggest items left on under Low-RAM: Desktop ~200 MB, Search service ~105 MB, Taskbar ~98 MB. **The Low-RAM target (an idle shell under 600 MB) is NOT met by this measurement at 200 %.** A 4 GB laptop at 100 % holds smaller pictures and should need less, but that is not measured. The window and `--profile show` say the same.
- **Search memory cap:** NFUA Search has no setting for its memory or index size and no `--set` command, so Low-RAM does not change it (a note in `show`); a follow-up for the search project.
- Window: the strip above the buttons shows the profile, the recommendation and what undo goes back to; **Change profile…** lists the three with their estimates, then confirms the exact changes; **Undo profile**. Both wait while there are unsaved changes.

## Files

| File | What |
|---|---|
| `catalog.py` | the shell's own items: kind, file/unit, owner, essential, `optional` (no row and no "unknown" entry while its file is absent), quit command, what turning it off means, warnings; `load()` merges the user catalog |
| `engine.py` | no Qt: inventory, status (PID/RSS/CPU), applying, backups, login check, start costs, the ask-first rule (`asks_first`) |
| `profiles.py` | no Qt: session profiles, hardware recommendation, footprint, apply with backup, undo |
| `inifile.py` | line-preserving editor for desktop entries (any INI-style file) |
| `app.py` | the window (dark look from the Explorer, symbols = the library's shared System UI Line slots, hard-pixel text via `crisp.py` from Notepad) |
| `run.py` | entry: window, `--check` (login hook), `--status` |
| `install.py` | the package layout only (`--system --destdir DIR`, see "Package"); any other use: usage, exit 2 |
| `install.sh` | launcher, icon (hicolor 16, 24-256 byte for byte; removes an older 22 px file), `nfua-startup` command, launcher `nfua-startup.desktop` (class `nfua-startup`), login check `nfua-startup-check.desktop`; moves the settings folders (below); kept old names listed at its top; `--undo` removes them and puts the old settings folder back |
| `appicon.py`, `icons/app/`, `icons/app-taskbar/` | the app icon (user's pick 2026-11-20): the set "Apps & Admin Tools", picture `app-startup` (CC0), all 11 PNG sizes 16-256 + SVG copied byte for byte (`SOURCE.txt` = sha256 + origin), slot `autorunstuner.app` (window, menu entry, title band); `icons/app-taskbar/` = the set's No Margins `app-startup`, slot `autorunstuner.app.taskbar`, the bytes the taskbar's own copy (`icons/apps/autorunstuner/` in its folder) must hold (`tests/appicon_test.py`) |
| `tests/` | `all.sh` runs everything (see Tests) |
| `wire.py` | finds the shared library (`nfua_common`) in `nfua-common` next to this app's folder, or `$NFUA_COMMON` (the old variable is read as a fallback; JSON writes: `config.atomic_write`; window start: `qt.widgets.plain_platform_theme`; tests: `testing.hidden`) |

## User catalog

`catalog.py` holds only the shell's own items. A user's own login items (their scripts, tunnels,
backup timers, kept-off system entries, ...) go in the **untracked** file
`~/.config/nfua/startup/catalog.json`, merged in after the shell's items:

```json
{"items": [
  {"id": "my-tunnel", "group": "Helpers", "kind": "user-unit", "unit": "my-tunnel.service",
   "name": "My SSH tunnel", "owner": "me", "desc": "...", "off_means": "..."},
  {"id": "my-backup", "group": "Scheduled", "kind": "user-unit", "unit": "my-backup.timer",
   "scheduled": true, "confirm": "No more backups.", "name": "My backup", "off_means": "..."}
 ],
 "ignored_files": ["some-app-own-entry.desktop"]}
```

Same keys and kinds as `catalog.py` (`{home}`, `{config}`, `{projects}` work in paths and texts). A
group the shell does not have is added before "Other". A shell id always wins; a broken file or entry
is skipped and reported (`--status`, `--status --json` → `user_catalog.errors`), the shell rows still
load. Without the file only the shell's items (and unknown autostart files under "Other") are listed.
Saved choices are kept by id, so moving an item between the catalogs keeps its choice.

## Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-startup` (architecture all) under DIR and nothing else
(`packaging/package.toml` has the control fields; the user install of a development PC stays `install.sh`,
unchanged): the code in `/usr/lib/nfua/nfua-startup/` (no tests, installers, packaging, docs, no taskbar icon copy),
`/usr/bin/nfua-startup`, the menu entry (the keys install.sh writes), the set picture in hicolor 16-256 byte for
byte, and the login check as the NFUA session's entry `/etc/xdg/xdg-nfua/autostart/nfua-startup-check.desktop`
(`nfua-startup --check`, `OnlyShowIn=XFCE;`). The old-name alias (`autorunstuner`) is not shipped.

**Packaged autostart entries.** On the distro the residents' entries are the packages' files in
`$XDG_CONFIG_DIRS/autostart` (the NFUA session's `/etc/xdg/xdg-nfua/autostart` first; it is looked at first also
when the variable does not name it, e.g. in the sign-in step), not files in `~/.config/autostart`:

- an `xdg` item whose file the user's folder does not have but a system folder does counts as **installed**, and
  is on unless that entry is hidden;
- **off** writes a copy of the package's entry with `Hidden=true` into `~/.config/autostart` under the same name
  (the XDG override: xfce4-session then skips it); **on** removes that copy again (a backup is kept like for every
  change), so the package's entry runs as shipped and a later package update of it is not hidden by an old copy.
  A user's own file with that name (different text) stays theirs: only its `Hidden` line changes, as before. An
  override with no command of its own (a bare `Hidden=true`) is removed by on;
- an entry in `/etc/xdg/xdg-nfua/autostart` that no catalog item names is listed under "Other" and switched the
  same way;
- **Search service:** the packaged `nfua-search.service` has no `[Install]` (never on `default.target`, Q3); the
  NFUA session's `nfua-search-service.desktop` starts it, so there the `searchd` item switches that entry (catalog
  key `packaged`), and finds its daemon by `/usr/lib/nfua/nfua-search/searchd.py`;
- a command the catalog names in `~/.local/bin` (Snip, Task Manager, the lock screen) that is not there is looked
  up as the package's `/usr/bin` command (`nfua-<name>` too); for a package wrapper the script it runs is the
  process to find;
- **edge-grab:** the catalog name `nfua-edge-grab.desktop` is the package's file; a development PC's
  `edge-grab.desktop` (the old name) is found through the rename table;
- a development PC's own rows (`xfce-session-target`, the kept-off system entries) are `optional`: no row on a
  fresh system that does not have them.

**Low-RAM at sign-in (K6, decision Q3).** nfua-session's `/etc/X11/Xsession.d/70nfua-session-start` runs
`nfua-startup --profile apply low-ram --yes` once on computers with 4.5 GiB or less, when `--profile status --json`
says the account never chose (applied null, no backups, current full). With the packaged entries above this really
switches the Low-RAM set off (Hidden copies in `~/.config/autostart`) and records `applied: low-ram`; `--profile
undo` removes the copies again. On this PC (no packaged entries, everything in `~/.config/autostart`) every switch
is the user-file one it always was. Tests: `tests/distro_test.py` (a fresh user's sandbox with the packaged layout,
plus this PC read only), `tests/test_system_stage.py`.

## How items are switched (always reversible)

| Kind | Off | On |
|---|---|---|
| `xdg` autostart entry | `Hidden=true` added to the file (XDG standard; the file stays) | the line removed again (file byte-identical to before) |
| `xdg-gen` (an app that writes its own autostart file) | file moved to `~/.local/share/nfua/startup/stash/` | moved back, or written like the gadget writes it |
| `kept-off` (system entry kept off by an override) | override restored from the stash | override moved to the stash (the system entry runs) |
| `user-unit` | `systemctl --user disable` (unit file stays) | `enable` |
| `system-unit` | `DisableUnitFiles` + `Reload` through systemd's own D-Bus interface (`sysunits.py`; polkit asks for the administrator password) | `EnableUnitFiles` + `Reload` |
| `dropin` (none in use) | renamed to `*.disabled` + daemon-reload | renamed back |
| scheduled timer (`scheduled=True`, e.g. a backup timer) | `systemctl [--user] disable --now <timer>` (system ones: `DisableUnitFiles` + `StopUnit` over D-Bus), also on plain Save | `enable --now` |

Timers only ever touch the `.timer` unit, never the service it runs, so running a backup by hand keeps working. The list shows the next run time.

System units (since wave B2): never `sudo`. The window, `run.py --set` and `--profile apply|undo` call
systemd's Manager interface on the system bus with interactive authorization, so polkit shows the
session's password prompt (a normal install has sudo with a password, where `sudo -n` failed
silently). Polkit says no or the prompt is closed: the row reports "failed: not changed: the
administrator password was not given …" and the unit stays as it was. The login check at sign-in
never asks: a system unit that needs the password is noted in the history ("could not re-apply …").
A Claude session (a CLAUDE* variable in this process or a parent) only reads system units.

Small screens: a confirmation with a long list (a session profile switching many items) scrolls
inside the dialog, so its buttons stay on a 1366x768 screen; the window font is the shell's ui
font role (`nfua_common.fonts`).

Nothing is ever deleted. Before any file is changed it is copied to
`~/.local/share/nfua/startup/backups/<time>/<full path>`, and the first copy ever is also kept in `originals/`.

**Save** writes the login-time state. **Save and apply now** also stops or starts things now:
- To stop, it uses the project's documented quit command (`run.py --quit`, `watcher.py --quit`, the Start menu's `--quit`), then stops the item's `app-…@autostart.service` unit. After that, only processes whose command line matches **exactly** get SIGTERM.
- To start, it uses `systemd-run --user --collect`, with no `CLAUDE*` variables passed on.

Stopping Explorer or Photo Viewer closes their open windows, and the dialog says so.

Choices are saved in `~/.config/nfua/startup/config.json` (`choices`). `defaults` is a snapshot of how the projects had installed everything, taken the first time the app ran. It also holds the history (`events`).
**Restore defaults** applies the defaults and forgets the saved choices.

**F5** reads the state again. Every read (the first one, F5) and every Save gets a number when it starts; only the newest one's answer is shown, so a slow read that started before a Save cannot put the state from before the Save back when it lands. Reads and saves share the engine's unit table, so they run one at a time: a Save pressed while a read is still running waits for it.

## Settings folders (since the rename, 2026-11-21)
`~/.config/nfua/startup`, `~/.local/share/nfua/startup`, `~/.cache/nfua/startup` (`nfua_common.paths`). A writing
engine (the window, the login check, `install.sh`) copies each old `…/autorunstuner` folder there once
(`paths.migrate`: copy, never delete); until then a read-only engine reads the old folder in place. `install.sh`
renames the old folder to `autorunstuner.migrated-<time>`; `--undo` puts it back.

## Rename waves (old names → nfua-*)
The catalog is written with the new names only (app folders, files in them, `~/.local/bin` commands,
autostart files, units, `match` names, item ids); the old ones come from the library's rename table
(`nfua_common.apps`, read by `catalog.rename_table()`). Files and folders resolve to the name that
exists, new first; a process counts under either name (one started before a rename runs on under the
old path); a user unit is the first name systemd has loaded. Choices saved under an old item id move
to the new id when the config is read, and `engine.item()` still accepts an old id. Publisher of every
shell part = "NFUA OS"; Task Manager's Startup tab shows these names and publishers (bridge.py).
`tests/rename_test.py` builds an all-old and an all-new tree and checks every shell row in both.

## Links between items

- **Clipboard History**: a plain autostart switch. Off = the daemon stops and its autostart gets `Hidden=true`; Xfce's Clipman stays off. Win+V stays bound in keyboard shortcuts, so pressing it starts the daemon again.
- **Action Center**: it is the notification server (`~/.local/share/dbus-1/services/org.freedesktop.Notifications.service`), so with its autostart off D-Bus still starts it on the first notification. Really stopping it needs xfce4-notifyd back on plus that D-Bus file removed; the details say so.
- **Event Viewer watcher:** off = no tray badge and no Critical notifications (the Error Handler chat and its inbox are retired since 2026-11-15, so no warning any more).
- **Snip daemon:** Print still works without it (one-shot, ~250 ms slower). Snip starts its resident copy again 4 s after the first Print, so this only decides whether it is loaded at login. **Snip Print watcher:** without it, Print doesn't work while an app holds the keyboard.
- **Start menu / Explorer / Photo Viewer:** their keys still work and the first press cold-starts them.
- **Essential** items need a confirmation to turn off: the Xfce session target, screen lock, the taskbar, the desktop, the power-button handler, the Ctrl+Alt+Del window (and any user item marked `essential`).
- **Confirm before off** (catalog key `confirm`): items whose `confirm` text says what is lost, e.g. a user's backup timers.

## Login check

`~/.config/autostart/nfua-startup-check.desktop` runs `run.py --check` at login (~0.1 s):
- For every **saved** choice that no longer matches the files, it re-applies the choice and stops or starts the process. That happens when a project's installer put its autostart file back. Items without a saved choice are left to their projects.
- 30 s later it records each item's CPU and memory from systemd accounting (`~/.cache/nfua/startup/costs.json`). That figure is the "start cost" shown in the list.

Anything it re-applied appears as a banner in the window and in History.

## Xfce details

- **Desktop-only rows**: an entry's `OnlyShowIn` / `NotShowIn` (for kept-off overrides: the system entry's) still decides where it applies; a row for another desktop shows "<desktop> only".
- Xfce starts autostart apps itself (no `app-…@autostart` units), so one-shot items show "Starts at login" instead of a run record; `xfce-session-target` shows "Ran at login" while `xfce-graphical-session.target` is active.
- **Removed programs**: `apt remove` keeps a package's `/etc/xdg/autostart` entry as a conffile (dpkg state `rc`), so kept-off rows check the program itself (`TryExec`, else the first word of `Exec`; a `sh -c` line counts as present). A row whose program or system entry is gone is hidden: not listed, not applied, skipped by the login check and Restore defaults; its override file stays untouched. `run.py --status` lists them as "hidden: program removed".
- Also catalogued: the Explorer file-manager proxy (`fmproxy`) and the old Volume pop-up (off; the taskbar has it built in).

## Measured (2026-11-13)

- Start (hidden Xvfb, 4K at 200 %): spawn → window ~100 ms, list filled ~200 ms (2026-11-15 through the shared harness, which adds its own start: ~134 / ~203 ms). The state is read in a thread while Qt loads, with no GL and Qt's generic theme.
- The inventory reads files and `/proc` and makes two `systemctl show` calls (~25 ms in total).

## Tests (`tests/all.sh`, ~5 min; includes `rename_test.py`)

Nothing touches the real session: fake HOME/XDG dirs (`XDG_CURRENT_DESKTOP=XFCE`), a fake `systemctl`/`systemd-run`, a stand-in system bus (a private `dbus-daemon` with no service folders + `tests/standin_systemd1.py` as systemd's Manager, with a stand-in polkit answer: ask / no / yes; `NFUA_STARTUP_SYSTEM_BUS`, honoured only inside the sandbox, which never falls back to the real system bus) (the engine refuses any command outside `$NFUA_STARTUP_FAKE_BIN` when HOME is not the real one), dummy daemons (also made for any program an autostart copy points at), and processes filtered by a sandbox tag.

- `test_engine.py`: a read-only inventory of the real system, then a sandbox session: every kind both ways with byte-identical restores, re-logins, a project reinstall beaten by the saved choice, exact-match stops, timers (`disable --now`, service never touched), hidden rows for removed programs, damaged config, 4 concurrent writers, SIGKILL during the login check, 120 random rounds, restore defaults, system units over the stand-in bus (`t_system_polkit`: polkit no, no prompt allowed at sign-in, a refused live start, the Claude-session gate, the parent walk).
- `fit_test.py`: a hidden 1366x768 screen at 100 %: the window and a long / short confirmation fit, the ui font role.
- `profile_test.py`: the hardware recommendation on stand-in roots (fake meminfo / DRM connectors / dpkg list) and on this PC read-only (Full); in the sandbox: read-only words write nothing, apply asks first, backs up, switches; re-login; chained applies and undos back to byte-identical files and exact choices; usage errors never open a window; the real autostart folder and real settings unchanged.
- `distro_test.py`: the packaged layout (NFUA OS M3) in a fresh user's sandbox (stand-in `/etc/xdg/xdg-nfua/autostart`, `/usr/bin` wrappers, `XDG_CONFIG_DIRS` of the NFUA session, an empty `~/.config/autostart`): installed / on, `--profile apply low-ram --yes` as the sign-in step runs it (Hidden copies, the effective sign-in set), undo, searchd's entry, edge-grab's two names, a user's own file, the login check; and this PC read only (no packaged entry, the user-file rule as before).
- `test_system_stage.py`: `install.py --system --destdir` (nfua_common.testing.stage) and install.sh unchanged.
- `test_gui.py [shots]`: the window driven in-process on a private hidden screen through `nfua_common.testing.hidden.Session` (private D-Bus with its own runtime folder; the engine sandbox is laid over it), a held F5 read racing a Save and an older read landing after a newer one (`stale_read`), then 30 real launches with SIGTERM/SIGINT/SIGHUP at random moments (faulthandler, dev mode, core dump check) and start-up timing.

## Dark / light mode (since 2026-11-15)

Follows the shell-wide app mode (the shell's `theme.json`, key `apps`; contract in the shell notes, `theme-mode.md`), live: an open window restyles at once and keeps its selection and pending changes. Every interface colour is one `(dark, light)` pair in `app.PAIRS`; `restyle(colours, mode)` is the one place that applies a mode (the `C_*` QColors are changed in place, the style sheet and labels re-set). Dark = the look from before. The app icon is a picture and stays. `--status --json` carries `theme` / `theme_which`. Tests: `test_gui.py` checks light contrast and switches a throwaway theme file while a window is open (shots `tests/shots-theme/`).
