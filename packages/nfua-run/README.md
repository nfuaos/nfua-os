# nfua-run: the Run box (Win+R)

A dark "Run" box for NFUA OS (Xfce 4.20 / xfwm4 / X11), built from scratch in Python 3 + PyQt6
on the common library `nfua_common`. Replaces Xfce's own `xfce4-appfinder -c` on Win+R. Its brief
is in the shell's notes (`briefs/`). Local git repo, never pushed.

## Use

```
nfua-run [TEXT]            open the box (pre-filled with TEXT), or bring the open one to the front
nfua-run --exec TEXT       resolve and run without the box: exit 0, or 1 + the error line on stderr
nfua-run --resolve TEXT    what TEXT would run, as JSON (runs nothing; exit 1 when nothing matches)
nfua-run --table           the names table as JSON, every program entry resolved (for Search)
nfua-run --quit            close the open box
nfua-run --status          JSON: open or not, pid, text, history size, every setting (read only)
nfua-run --get KEY / --set KEY VALUE (or KEY=VALUE)
nfua-run --do clear_history   empty the history (also: --clear-history)
```

Since phase 4 wave 2c `install.py` makes no former-name command (`~/.local/bin/<former>`) any
more: one still on disk is left alone (the coordinator removes those), the record of one already
gone is dropped, and `--status` never reports it missing.

The box: bottom-left of the primary screen above the taskbar, title "Run" with its icon, a
two-line description, "Open:" with an editable drop-down of the history, OK / Cancel / Browse...

- Win+R opens it with the last command selected; Win+R again (or any second start) raises and
  focuses it (with TEXT: replaces the text). Esc or Cancel closes, Enter = OK, OK is disabled while
  the box is empty or blank. Alt+O focuses the box, Alt+B is Browse... (also with the Ukrainian layout active);
  their underlines are drawn only while Alt is held (`nfua_common.qt.accesskeys`, house rule)
- History: most recent first, no duplicates, 26 lines (one per letter a..z), only lines that
  started something; `~/.config/nfua/run/history.json`.
- Inline completion while typing at the end: from the history, then the familiar names, `.desktop` ids
  and commands on PATH, then paths (the folder's contents after a `/`; hidden entries only after a
  typed `.`). The rest is selected: typing replaces it, End / → accepts it, Backspace removes it.
- Browse... opens the shell's own file dialog (`nfua_common.qt.filedialog`: the FileChooser portal, Qt's
  dialog only as the fallback) in the home folder; the path goes in, in double quotes when it
  has spaces or shell characters.
- Nothing found: an error box (`'xyz' was not found. Check the spelling of the name and try
  again.`, title = the name); the text stays in the box, selected.

## Where the box opens

In the work area's corner next to Start, 12 px from the edges (contract the shell notes' `taskbar-geometry.md`):
bottom left for a bottom bar, top left for a top or left bar, top right of the work area for a right bar.
Read from the taskbar's `geometry.json` through `nfua_common.taskbar.geometry()`
(`NFUA_TASKBAR_GEOMETRY_FILE` in tests) each time the box is placed; no file = bottom left of
Qt's work area. `box_corner()` in `app.py` is the pure rule; `tests/gui_edges.py` checks all four
edges and no file (pictures `~/.cache/nfua-run-test/shots/run-edge-*.png`).

## Dark / light mode

Follows the shell-wide app mode (`nfua_common.theme`, key `apps`; contract the shell notes'
`theme-mode.md`), live: an open box restyles at once and keeps its text. Colours:
`colours(mode)` in `app.py` = the library's `theme.DARK` / `theme.LIGHT` + `OVERRIDES` in pairs
(light: white body, `#f0f0f0` strip); `restyle()` in `build()` is the one place that applies them.
`--status` carries `theme` / `theme_which`. Tests: `tests/gui_theme.py dark|light|file`
(screenshots in `~/.cache/nfua-run-test/shots/`).

## Icons (slots)

`assets/slots.json`, through `nfua_common.assets`. `run.app` is the user's picture (below); `run.error` is
the app's own drawing (`app.py`) until the user assigns a source to the slot. A picture the user
chooses for either slot in NFUA Studio (the library's icon choices file, step "user") wins over both,
for the window icon and the 32 px pictures (`tests/studio_icon_test.py`); taken away, the default
comes back:

| slot | where | sizes | current |
|---|---|---|---|
| `run.app` | window icon, the 32 px picture left of the text, menu entry (installed hicolor PNGs) | 16–256 | the user's set "Apps & Admin Tools", picture `app-run` (CC0): `icons/app/` carries its exact PNG per size + SVG (`SOURCE.txt` = sha256 + origin), installed byte for byte (`tests/appicon_test.py`) |
| `run.error` | the "was not found" box: window icon and its 32 px picture | 32–64 | own drawing (red circle, white cross) |

## What "Open" understands (resolver.py, in this order)

1. **Paths**: absolute, `~`, `.` (home), `..`, relative to home, `$HOME` / `${VAR}`, `%USERPROFILE%`
   and other `%NAME%` (mapped in `names.toml [variables]`, then the environment), quoted or not
   (spaces work without quotes), backslashes when the slash form exists, `file://`.
   A folder opens in the Explorer, a program (ELF or `#!` with the x bit; the x bit alone is not
   enough: NTFS drives set it on every file) runs, any other file opens with its default app via
   `xdg-open` (mimeapps).
   `\\server\share\…` and `//server/share/…` → the CIFS mounts of `/etc/fstab` (e.g. `/mnt/nas/…`);
   server names: the fstab address, `[smb] aliases` (empty in the shipped `names.toml`; the user's own
   in `~/.config/nfua/run/names.toml`), Host lines of `~/.ssh/config`. `\\server` alone opens the
   folder of its shares. Drive letters (`C:`) are left out on purpose: no sensible mapping (the
   system is `/`, drives are under `/run/media/<user>`), the error box says so.
2. **Familiar names** (`names.toml`, ONE data file; `.exe`, `.msc`, `.cpl` may be added; an entry is
   used only when its program exists). These are the words people type from habit; they live only
   here (and in Search) as aliases, never as commands. Every other app of the shell is named by its
   NEW name and found through `nfua_common.apps` (`@cmd:nfua-x` = its command, `@dir:nfua-x/file` =
   a file in its folder: the new one if it exists, else the former one), so each alias works before
   and after that app's rename:
   - `cmd` / `powershell` / `pwsh` / `wt` → terminal; `explorer [path]`; `notepad [file]`; `mspaint`; `calc`; `taskmgr`
   - `resmon`, `perfmon /res` → the Resource Monitor (`nfua-resmon`; the Task Manager while it is missing);
     `cleanmgr` → Disk Cleanup (`nfua-cleanup`); `keybinder` → Key Binder (`nfua-keybinder`);
     `install` → App Installer (`nfua-install`); `sticky` → Sticky Notes (`nfua-sticky`); `backup` → Backup and
     Restore (`nfua-backup`); `rstrui` → System Restore (`nfua-restore`); `sdclt`, `control sdclt` → `nfua-backup` (the Settings item `sdclt` while it is missing);
     `ncpa.cpl`, `control ncpa.cpl`, `control netconnections` → Network Connections (`nfua-network --page adapters`;
     the Settings item while it is missing); `control printers` → Devices and Printers (`nfua-devices --printers`)
   - `compmgmt.msc` → Computer Management (`nfua-compmgmt`), `lusrmgr.msc` → `nfua-accounts --lusrmgr`
     (fallback `nfua-compmgmt lusrmgr`), `perfmon(.msc)` → `nfua-compmgmt perfmon`
   - `sysdm.cpl`, `sysdm`, `control sysdm.cpl` → System Properties (`nfua-sysprop`; `SystemPropertiesComputerName` /
     `Hardware` / `Advanced` / `Protection` / `Remote` → that tab, `SystemPropertiesPerformance` /
     `DataExecutionPrevention` → `--performance`; each falls back to `nfua-settings --system`); `system`,
     `control system` → the classic Control Panel System window (`nfua-settings --system`)
   - `control`, `control.exe`, `control panel` → the classic Control Panel (`nfua-settings --control`); `intl.cpl`,
     `timedate.cpl`, `powercfg.cpl`, `access.cpl`, `srchadmin.dll`, `admintools`, bare or after `control`
     → `nfua-settings --page <that name>`; `control desk.cpl`, `control mouse` and other applets → their
     Settings pages; `ms-settings:` / `ms-settings:<page>` → `nfua-settings [--page …]` (unknown page:
     the home page); `winver` → the About page
   - `folders`, `control folders` → the Explorer's Folder Options; `mmsys.cpl` → the Sound window
     (`nfua-sound`); `sndvol` → the taskbar's Volume Mixer (`nfua-taskbar --mixer`)
   - `eventvwr`; `msconfig`, `shell:startup` → NFUA Startup (`nfua-startup`); `shell:downloads` and the other
     shell folders; `snippingtool` → snip; `taskschd.msc` → the Task Scheduler; `msinfo32` → System
     Information; `fsmgmt.msc` → shared folders (`nfua-sharing --advanced shares`); `firewall.cpl` →
     Settings' item; `wf.msc` → `nfua-firewall --page advanced`; `netplwiz`, `control userpasswords2` →
     `nfua-accounts --netplwiz`; `control userpasswords`, `nusrmgr.cpl` → `nfua-accounts` (both fall back to
     Settings' User Accounts item); `fonts`, `control fonts` → the Fonts folder; `fontview [file]` → the
     Font Viewer; `devmgmt.msc`, `hdwwiz.cpl` → the Device Manager; `appwiz.cpl`, `control programs` →
     Installed Programs (`nfua-programs`); `main.cpl`, `control mouse` → Mouse Properties; `services.msc`
     → Services; `diskmgmt.msc` → Disk Management; `regedit`, `regedt32` → the Registry Editor; `gpedit`
     → "not available here" with the reason.

   **Power**: `shutdown /s` → the Alt+Pause shutdown (`shutdown-countdown`: 5 s notice with
   Cancel); `shutdown` with anything else, `logoff`, and every Linux power word (`poweroff`,
   `reboot`, `halt`, `systemctl poweroff|reboot|suspend|…`, `loginctl terminate-*`, also behind
   `sudo`, `env`, in `sh -c '…'` or in a shell line, or as a path or a `.desktop` Exec) → the Shut
   Down box (`nfua-taskbar --shutdown-dialog`). Never an instant power action; without the
   box installed they are refused. The box opens with the matching choice preselected
   (`--shutdown-dialog restart` for `shutdown /r`, `/g`, `-r`, `restart`, `reboot`; `signout` for
   `shutdown /l`, `logoff`, `loginctl terminate-*`, `xfce4-session-logout --logout`; nothing = Shut
   down). `shutdown /a` explains where to cancel.
3. **URLs**: `http(s)://`, `ftp://`, `mailto:`, any `scheme://` with a handler (`steam://`), `www.…`,
   bare domains with a known ending (`example.com`, `github.com/x`; `names.toml [url] tlds`, so
   `notes.md` or `run.py` never become web addresses), `localhost:port`, IP addresses, `*.local`
   → `xdg-open` (the default browser).
4. **Launchers**: `.desktop` entries (not hidden, not limited to other desktops, TryExec found):
   the id (`google-chrome`), its last part (`chrome`), `Name=` (`Google Chrome`, `task manager`),
   the program name when Exec has no own arguments, a single word of `Name=` when it is unique.
   Arguments fill `%f %F %u %U`. `Terminal=true` entries open in a terminal.
5. **Commands on PATH** with arguments (`~` and `$VAR` expanded; no shell). Lines with pipes, `&&`,
   `;`, redirections, `$( )`, backquotes, globs or `VAR=x` in front go to `sh -c`.
6. A bare name of a file or folder in the home folder (`Downloads`, `notes.txt`).

`--resolve` gives `kind` = folder, file, program, alias (a familiar name), settings, url, launcher,
command, shell or power (or notfound / unavailable / empty).

Programs start detached, with the home folder as working folder, in the session's environment
(`scale.child_env`: as before the box turned Qt's scaling off), so Qt apps started from Run scale
as usual. Console programs get `xfce4-terminal --hold -x` (the window
stays after they end); GUI programs (desktop entry `Terminal=false`, ELF linked to X11/GTK/Qt/…,
scripts that use PyQt / GTK / Tk or exec such a program, `names.toml [gui]`) get no terminal.
There is no "run as administrator" (Ctrl+Shift+Enter does nothing special).

## Settings (`~/.config/nfua/run/config.json`, only changed keys are written)

| key | values | default | what it does |
|---|---|---|---|
| `history` | on/off | `true` | remember what was run (the drop-down list and inline completion) |
| `history_size` | 1..100 | `26` | how many lines the history keeps |
| `autocomplete` | on/off | `true` | complete the typed text inline (history, known names, paths) |

Action (not a setting, listed under `actions` in `--status`): `--do clear_history` empties the
history now (in the open box too).

`--set` applies at once to an open box (through its socket) and is saved; with the box closed it
writes the file. Exit 1 + one line for a bad key or value, 2 for wrong usage.

The former settings folder is copied to `~/.config/nfua/run` once, at the first start of the live
copy (or by `install.py`): `nfua_common.paths.migrate`, a copy, never a move; the former folder stays
until phase 4. A worktree or scratch copy started by hand never makes that copy (`wire.may_migrate`).

## Files

| file | what |
|---|---|
| `wire.py` | the names (`nfua-run`, `run`), the way to the library, the app's own variables (`NFUA_RUN_*`, with the former names as fallback), the settings folder and its one-time copy |
| `run.py` | front end: no Qt for `--exec`, `--resolve`, `--table`, hooks and the hand-over to an open box |
| `resolver.py` | what a line means (standard library + `nfua_common.apps`); `resolve(text, Context())` → dict |
| `names.toml` | familiar names, programs, control applets, ms-settings pages, shell folders, %VARS%, SMB aliases, URL endings; `~/.config/nfua/run/names.toml` (the user's own, untracked) is laid over it table by table |
| `launch.py` | starts a result detached; `NFUA_RUN_DRYRUN=<file>` = stand-in (tests) |
| `complete.py` | inline completion |
| `hooks.py` | settings keys, settings file, history |
| `app.py` | the box and the error box (PyQt6, Qt scaling off, own ×scale metrics, the "ui" font role in hard pixels) |
| `assets/slots.json` | the two icon slots |
| `install.py` | launcher, `.desktop`, icon (slot `run.app`, hicolor 16–256), live Win+R (no former-name link since phase 4 wave 2c); `--undo`, `--status` |

## Library use (`nfua_common` 0.2.1)

`apps` (other apps by their new names), `paths` (`config_dir`, `cache_dir`, `migrate`),
`instance` (socket path, lifetime lock, `ask`, `hand_over`), `qt.instance.QtLineServer`, `cli`
(keys, `Action`, strict `run_hooks` with `write=` / `stopped=` / `do=`, `serve_hook`), `config`
(`read`, `merge_write`, `atomic_write`), `scale` (`qt_scaling_off`, `app_scale`, `child_env`),
`theme`, `taskbar.geometry`, `assets` + `qt.assets` (icon slots), `qt.crisp.px_font`,
`qt.accesskeys`, `qt.widgets`, `restart.start_detached` (launching), `installer` (files and the
Win+R binding with exact undo), `testing` (`hidden.sh`, `check.Checks`, `keys` for real keys),
`x11.active_window` (tests).

## Not resident (measured)

Cold start to the first paint on the hidden screen with xfwm4: 93–97 ms (median 94 ms over 5
starts, `tests/gui_proc.py`); a second start hands over in ~25 ms without loading Qt. Under the
~150 ms limit of the brief, so the box starts on demand and nothing runs while it is closed.

## Install

```bash
python3 <repo>/install.py           # launcher, .desktop, icons, Win+R, the former command as a link
python3 <repo>/install.py --status
python3 <repo>/install.py --undo    # Win+R back to xfce4-appfinder -c, files removed
```

The installer sets xfconf `xfce4-keyboard-shortcuts /commands/custom/<Super>r` to
`~/.local/bin/nfua-run` and its `startup-notify` to false, keeping the old values in the
Installer's state `~/.config/nfua/run/install-state.json` (copied from the former folder first; a
record in the older `hotkey-state.json` is taken over on the next install or undo); `--undo` puts
both back exactly (a property that did not exist is removed again) and leaves a shortcut alone that
someone changed since. Over an install under the former name it keeps the original Win+R value,
turns the former launcher into a link to `nfua-run` and removes the former menu entry and icons it
had written (only when they are unchanged). It edits no other project's files and nothing else in
xfconf (another shortcut that runs the former command keeps working through the link).

## Tests

```bash
bash <repo>/tests/all.sh      # ~30 s
```

Only through the shared harness: resolver and command line with no display at all
(`nfua_noscreen`), the box / the processes / the installer on a private Xvfb + private D-Bus +
private xfconfd + throwaway HOME with xfwm4 (`nfua_hidden`). `tests/sandbox.py` builds a fake home
with stand-in programs and its own names table, fstab and ssh config; every launch goes to the
`NFUA_RUN_DRYRUN` file, and the stand-ins write a line if one is ever started (checked empty; one
deliberate start of a stand-in proves the real launch path). Never `:0`, never `xdotool`, no
power action, no real program, no URL opened.

| suite | checks |
|---|---|
| `test_resolver.py` | every class found and not found: paths, `%VARS%`, SMB, familiar names (also the new NFUA programs), settings pages, shell folders, power (all routes), URLs, launchers, commands, shell lines, order, missing programs, completion; `@cmd:` before and after an app's rename, `@dir:`, `--table` |
| `test_cli.py` | `--resolve`, `--exec`, hooks with the box closed, history rules; the one-time copy of the former folder, the former variables, `--table` |
| `gui_test.py` | metrics, history list, OK enabling, inline completion, Enter / Esc / Cancel, error box, Browse..., placement, hard-pixel text, settings applied live |
| `gui_keys.py` | real keys on the private screen: underlines only while Alt is held, Alt+O / Alt+B with the US and the Ukrainian layout |
| `gui_proc.py` | cold start time, hand-over, hooks while open, `--quit`, four starts at once → one box |
| 40 quick starts | `nfua_quick_starts -n 40`: start, PING, QUIT, no crash and no hang at exit (the box leaves through `nfua_common.qt.leave`) |
| `studio_icon_test.py` | the NFUA Studio choice for `run.error` / `run.app` is drawn (window icon, 32 px pictures); without one: own drawing / carried picture |
| `install_test.sh` | install, second install, `--status`, exact undo (with, without, and after an outside change of the shortcut), the move from an install under the former name (link, menu entry and icons, Win+R, settings copy, undo) |

## Package (distro, NFUA OS M3)
`python3 -I -B install.py --system --destdir DIR` writes the package `nfua-run` (architecture all) under DIR and
nothing else: the code in `/usr/lib/nfua/nfua-run/`, the command `/usr/bin/nfua-run`, the menu entry
`nfua-run.desktop` (same keys as the user install) and the icon in each hicolor size. Win+R
(startup notification off) is the `[[hotkey]]` row of `packaging/package.toml`; no xfconf step.
Test: `tests/system_stage.py` (in the suite; stages with a fresh HOME exactly as the ISO pipeline does, checks the file list, wrappers, entries, the K2 file and that the real HOME, /usr and /etc stay unchanged). The user install above is unchanged.
