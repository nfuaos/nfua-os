# Computer Management (`nfua-compmgmt`)

Windows 10's `compmgmt.msc` for this desktop: one MMC window whose console tree hosts the shell's
own admin apps. Design and reasons: `DESIGN.md`. Hand-over texts: `HANDOVER.md`.

```
Computer Management (Local)
  System Tools
    Task Scheduler          nfua-tasksched        shown inside (with its hook)
    Event Viewer            nfua-eventviewer      shown inside (with its hook)
    Shared Folders          built in, read-only: Shares, Sessions, Open Files (greyed until nfua-sharing is installed)
    Local Users and Groups  built in, read-only (Users, Groups); nfua-accounts' view once it has the hook
    Performance             built in: System Summary + Task Manager's Performance tab
    Device Manager          nfua-devmgr           shown inside (with its hook)
  Storage
    Disk Management         nfua-diskmgmt         shown inside (with its hook)
  Services and Applications
    Services                nfua-services         shown inside (with its hook)
    WMI Control             greyed: not available on this PC
```

## Use
```
nfua-compmgmt [SNAP-IN]        open (or raise) on a snap-in: taskschd eventvwr fsmgmt lusrmgr users
                               groups perfmon devmgmt diskmgmt services wmimgmt compmgmt (.msc optional)
nfua-compmgmt --list [--json]  the tree and each node's state (embed / window / not_installed / ...)
nfua-compmgmt --status         JSON (running or not): node shown, hosted apps + pids, theme fields
nfua-compmgmt --get KEY | --set KEY=VALUE | --do refresh
nfua-compmgmt --quit           close it (the hosted apps leave with it)
```
Settings (`~/.config/nfua/compmgmt/settings.json`): `theme` follow|dark|light, `actions_pane`,
`console_tree`, `toolbar`, `statusbar` (View > Customize...). Window place: `state.json`. Hosted
apps' logs: `~/.cache/nfua/compmgmt/<id>.log`.

## Names (rename to NFUA, phase 4)
The app's names live in `wire.py`: command, menu entry, window class, socket and lock
`nfua-compmgmt`; folders `~/.config/nfua/compmgmt`, `~/.cache/nfua/compmgmt`; variables
`NFUA_COMPMGMT_*` (the old `WIN10COMPMGMT_*` read as a fallback); the library `nfua_common`
(`$NFUA_COMMON`, `$WIN10COMMON` read as a fallback). Other apps are found by their new names through
`nfua_common.apps` (folder / command; an old name only while the shell's table lists it). The old
settings folder is copied once at start / install (`paths.migrate`) and renamed
`<old>.migrated-<date>` by install.py (`--undo` puts it back). A window started before the update
still gets the hand-over on its old socket until it is closed. Nothing is installed under an old
name any more (wave 2c): an old command or menu entry still there is left alone, and `--status`
lists an earlier install's old-name records apart (`old_names_earlier_install`). Root names (folder sharing's system service) are asked new name first, old second.

## How the snap-ins appear
Each app runs as its own process, started with `--embed-into SLOT --embed-top TOP`, and creates
its main window inside Computer Management's middle pane (X11). Its menus merge into File / Action
/ View / Help, its toolbar buttons follow ours, its navigation tree appears under its node, its
dialogs stay above this window. An app without the hook opens its own window from a link on its
page (`Action > Open <app>`). A crashed app leaves "<app> stopped unexpectedly" with Start again.
The hook comes from the library (`nfua_common.embed` + `nfua_common.qt.embed`); all six apps carry it
in their own code (the generated patches this repo once proposed are retired).

## Read-only, gates
Computer Management changes nothing. Hosted apps get the session's environment WITH every CLAUDE*
variable kept, so each app's own change gate decides exactly as when it runs alone. Local Users
and Groups only reads the password / group databases; New User / New Group are greyed ("Use
Settings > Accounts"); the Settings button appears once Settings lists an accounts page.

## Never waiting, live theme, small screens (wave B2, 2026-11-27)
- **No blocking call on the window's thread**: Shared Folders (`testparm`, `net usershare info`, the
  sharing service's `GetSessions` on the system bus) and Settings' page list (`nfua-settings
  --list-pages`) are read on a worker thread (`app.Background`); a page says "Reading the shared
  folders..." until the first answer, a Refresh keeps the old rows until the new ones come, a newer
  read wins; `--status` shows `reading` (reads under way). An account's Properties gets its
  "Open Settings > Accounts" button as soon as Settings has answered.
- **Properties follows the hosted app**: when the app greys or enables its own Properties (its
  selection), our toolbar / Action menu Properties follows at once (it kept the old state until the
  next node change).
- **Dark <-> Light**: the middle pages' drawn icons (folder lists, notices, the app's own tree items)
  are drawn again in the new mode's colours on a live switch.
- **Text**: a share's, account's or node's name with "&" stays text in the Actions pane and in a hosted
  app's toolbar buttons; the share Type column says SMB; the WMI and About texts name no other system.
- `tests/polish_test.py` (1366x768 at 100 %: the window and its dialogs fit; theme switch; "&"; the slow
  Settings stand-in), `tests/gui_test.py` (a slow stand-in testparm: the window keeps answering; the
  app greys its Properties: ours follows).

## Files
`run.py` command line (no Qt) · `app.py` window, menus, Actions pane · `snapin.py` hosting +
keyboard focus · `xfocus.py` the X11 calls (ctypes) · `snapins.py` the tree and app states ·
`pages.py` folder lists, notices, Users / Groups, Performance · `users.py` accounts (read-only) ·
`shares.py` Shared Folders (read-only) ·
`look.py`, `icons.py` (drawn) · `appicon.py` + `icons/app/` the app icon (the user's set "Apps & Admin Tools",
picture `admin-compmgmt`, CC0; exact PNG per size + SVG, `SOURCE.txt` = sha256 + origin; slot `compmgmt.app`; installed
byte for byte, `tests/appicon_test.py`) · `install.py` · `spike/` the embedding spike · `wire.py` names,
library, other apps · `tests/`.

## Tests
`bash tests/all.sh` (about 60 s): screenless units (94; sandbox HOME), install over the old + new
names with re-run, --undo, the wave-2b state and the old window's socket (36), hidden-screen GUI suite with stand-in
apps (101: Shared Folders on stand-in testparm / net + an smbstatus fixture, hosting, merged menus / toolbar / tree, focus both ways with real keys and clicks,
dialogs, fallback, not installed, never-shows, crash + restart, Users / Groups, Performance,
options, command line, nothing left), the REAL six hosted apps from their live folders (read-only; skip with
`NFUA_COMPMGMT_SKIP_REAL=1`), the package stage (`system_stage_test.py`), 20 quick starts. Screens :100 and up only; private bus and HOME.
Pictures: `tests/realapps.py OUTDIR` inside `nfua_hidden` (`--env NFUA_SHELL_THEME=light`), sheets
with `tests/sheet.py`.

## Install
`python3 install.py` (launcher, `nfua-compmgmt.desktop` with compmgmt.msc keyword, icons; no old-name
command or menu entry);
`--undo`, `--status`. Not resident, no autostart, no hotkey.

## Package (NFUA OS, M3)
`install.py --system --destdir DIR` stages the package `nfua-compmgmt` (architecture all;
`packaging/package.toml` has the control fields) under DIR and nothing else (no home folder, no
settings copy or rename): the code in `/usr/lib/nfua/nfua-compmgmt/` (no tests, docs, `spike/`,
`packaging/`, `install.py`, `LICENSE`), the wrapper `/usr/bin/nfua-compmgmt`, the menu entry (the
user install's keys, `Exec=nfua-compmgmt`) and the carried icon PNGs byte for byte in hicolor. The
hosted apps are Recommends: each is found as its package's folder next to this one
(`/usr/lib/nfua/<app>/<its run file>`, e.g. Event Viewer's `eventviewer.py`) and its command on
PATH; a missing one shows its node as not installed. The user install, `--undo` and `--status` are
unchanged: `tests/system_stage_test.py` compares them with the stored output of the commit before
(`tests/data/user-install-ce495f8.json`).
