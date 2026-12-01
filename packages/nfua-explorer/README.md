# Win10 Explorer

A Windows 10 style File Explorer for Linux (Python 3, PyQt6, dark mode). It is the default
file manager on this Xfce/X11 desktop, owns the Win10 copy/move window, and answers the
system's "show in folder" D-Bus calls. No KDE code or fallback (removed 2026-11-14).

**Details, history and decisions: the shell notes' `win10explorer-copydialog.md`. Read it first.**

## Files
| File | What it does |
|---|---|
| `install.py` | Packaging only: `--system --destdir DIR` stages the package layout (see "Package layout"); the user install stays `launcher/install.sh` |
| `run.py` | Fast launcher, no Qt: hands the request to the running Explorer over its socket, else starts it. `--background`, `--quit`, `--select <path>`, `--options [tab]`, and the outside hooks below |
| `exwire.py` | No Qt, the first import of every started file: finds the shared library `win10common` (its one way), the app name, the socket path, `ask` / `deliver` to the running Explorer |
| `hooks.py` | No Qt: the keys other programs may set as a `win10common.cli` key table, the fence of the clipboard commands. Used by `run.py`, `explorer.py`, `copydialog.py` |
| `explorer.py` | The window (`ExplorerWindow`), ribbon, navigation, file actions, clipboard, job queue, the command socket (`serve`, `command`: `win10common` `QtLineServer` + lifetime lock) |
| `explorer_features.py` | Mixin with the optional features; menu layout (`arrange_menu`, `MenuDragger`, "Edit this menu") |
| `openwith.py` | Open with and default apps: the "How do you want to open this file?" box and its app lookups, see "Open with and default apps" |
| `sharinghook.py` | Guarded loader of win10sharing's Explorer hook (Give access to, Sharing tab) |
| `options.py` | The Folder Options dialog (General / View / Search), see "Folder Options" |
| `features.py` | List of optional features and the simple/full edition switch (`cfg["features"]`) |
| `widgets.py` | Visual parts: title bar, nav pane, file views and model, `PropertiesDialog` (`PropSection`, `PropArranger`), style sheet, `AutoScroller` (middle-click autoscroll) |
| `look.py` | The one colour table (`PAIRS`: a dark and a light value per role), `K` to read it, `styled` / `on_restyle` / `apply` (the one restyle). See "Dark / light look" |
| `panels.py` | Panels of the optional features: details pane, terminal, batch rename, tags, search filters |
| `core.py` | No UI: settings, icons, drives, listing, `FileJob` (the copy/move engine), Xfce tool launchers |
| `extras.py` | No UI: back ends of optional features (undo, archives, checksums, extra right-click actions) |
| `archive.py` | No Qt. Native ZIP (create, read) and tar / tar.gz / tar.xz / tar.bz2 / tar.zst (read) with Python alone; 7z and rar listed through the installed `7z`. Inspect, safe extract, name encodings, folder tree for browsing. Runs inside `core.FileJob` modes `zip` / `unzip`; 7z / rar extraction is `extras.ArchiveJob` (7-Zip into a checked holding folder). Safety rules at its top |
| `copydialog.py` | Win10 progress / conflict windows and the copy queue window (`JobsDialog`) |
| `fmproxy.py` | Resident D-Bus service: `org.freedesktop.FileManager1` and `org.xfce.FileManager` → Explorer. Activation files in `dbus/` |
| `termproxy.py` | Runs bash inside the terminal panel and follows the folder |
| `icons/` | Bundled icons; symbols (toolbar, search box, tabs, copy dialog) are the library's shared slots for the old icon-font code points (`widgets.draw_glyph`: nfua_common 0.2.13 `slot_for_code` + `draw_slot`, the user's System UI Line set, a Fluent stand-in for a gap); no icon font is carried (`tests/symbols_test.py`) |

Config: `~/.config/win10explorer/config.json` and `copydialog.json` (`$XDG_CONFIG_HOME` is honoured;
`WIN10EXPLORER_CONFIG` = another file, for tests). Thumbnails: `~/.cache/nfua/explorer/thumbs/` on
disk; in memory each view (`widgets.FileModel`) keeps only the most recently shown previews, up to
`widgets.THUMB_BUDGET` (160 MB of pixels; "no preview" marks up to `THUMB_MAX_ENTRIES`) across all
the folders it shows; the rest come back from the disk cache when shown again (2026-11-26: a view
used to keep 3000 previews of ~0.4 to 1 MB each, and the resident Explorer peaked at 15.8 GB in a
6-hour session). Test: `tests/thumbcache_test.py` (run by regress).

**How settings are saved (since 2026-11-15, `win10common.config`).** The file is never written as a
whole. `core.load_config()` remembers what it handed out; `core.save_config(cfg)` writes only the
top-level keys whose value changed since then into a fresh read of the file (locked through
`config.json.lock`, temp file + rename), and remembers the new state. The save at the end of the
run is the same call. So a value another program wrote (`run.py --set` while no Explorer ran, the
desktop, a second window process) is never written back by a running Explorer; the Explorer
itself keeps working with the value it loaded until it is restarted or told through `--set`.
Code that changes `cfg[...]` just calls `core.save_config(cfg)` as before; there is no key
list to keep in step. A default nobody changed is not written, so the file holds only what was
ever changed. A file that is not valid JSON is replaced by the Explorer's whole state at its
next save, its text kept once as `config.json.broken` (`run.py --set` with no Explorer running
refuses such a file instead). The desktop replaces `core.save_config` in its own process
(`win10desktop/bridge.py`, one argument): keep that name and signature.
Window place: `geometry` `[x, y, w, h]` + `maximized`, through `win10common` `qt.winstate`
(`ExplorerWindow.place_window`, `self.track`): the normal place is kept while maximized, and a
place that is on no screen any more comes back inside the nearest one.
Launcher: `~/.local/share/applications/win10explorer.desktop` (icon name `win10explorer`).
The launcher's source is `launcher/win10explorer.desktop` in this project (nothing generates it). Its `MimeType=`
lists folders plus the archive types the Explorer opens itself (zip, tar family, 7z, rar); since 2026-11-15 the
Explorer is the default app for those. Reinstall: copy it to `~/.local/share/applications/`, run
`update-desktop-database ~/.local/share/applications`, then `xdg-mime default win10explorer.desktop <type>` for
each type. Undo of the archive defaults: restore `mimeapps.list` and the launcher from
the `*before-archives-2026-11-15` backups and run `update-desktop-database` again.
**Two launchers, as Windows splits them (2026-11-16):** `launcher/nfua-explorer.desktop` is
**File Explorer** (the folder icon `nfua-explorer`; the taskbar and Start menu pins use it; "This
PC" is in its Keywords) and `launcher/nfua-explorer-this-pc.desktop` is **This PC** (the monitor
icon `nfua-explorer-this-pc`, hicolor 16 to 256 px from `launcher/icons/`, made from
`icons/this_pc_*.png`; `Categories=X-Windows-System`, so the Start menu's Windows System folder
lists it). Both open This PC. The File Explorer folder set (`nfua-explorer.png` 16 to 512 px plus
`scalable/nfua-explorer.svg`) is in `launcher/icons/` too: the installed copies were never in a repo,
and on 2026-11-16 stray dots were found next to the folder's right edge (48 and 64 px). This is the
cleaned set; the 22 px one also lost its near-invisible spill rows. `tests/theme_test.py` checks every
size: nothing outside the 512 px folder's box scaled down, and no one-pixel spur. **Launcher ids (rebrand phase 2b, 2026-11-20):** the ids were `win10explorer(-this-pc).desktop`;
`launcher/install.sh` runs `launcher/migrate.py`, which writes nothing under an old id or icon name
(since phase 4 wave 2c, 2026-11-21; old files still there are left alone), maps old values in `mimeapps.list` to the new ids in
place (copy in the backup first), points `helpers.rc` FileManager at the helper `nfua-explorer` and
renames the fmproxy / background autostarts (`nfua-explorer-*.desktop`); every step is safe to repeat.
`launcher/install.sh --undo` puts the old ids back (`mimeapps.list` from the copy while unchanged since,
else rewritten in place). Ids come from the shared library's `launcher` rows (nfua_common 0.2.25). The
window class is `nfua-explorer` since step 4 (Settings' wheel rule matches both names), the window's
desktop file name too. Test: `tests/rename2b_test.py`
(throwaway homes only; run by `tests/theme_test.py`). `launcher/install.sh` installs both launchers, fmproxy's D-Bus activation files + autostart entry (the repo's copies say
`@APP_DIR@`; the installer writes this copy's folder there) and the icons into
`~/.local/share`, backs up the launchers it replaces in `$XDG_DATA_HOME/win10explorer/install-backup/`, and runs
`update-desktop-database` and `gtk-update-icon-cache`.
Autostart: `~/.config/autostart/nfua-explorer-background.desktop` (`run.py --background`; an entry of the
name from before the rename is removed when the Explorer starts). Every Explorer start writes it
(`sync_autostart`: keeps the Exec line current), but the on / off switch belongs to NFUA Startup: an entry
it switched off (`Hidden=true`, or `X-GNOME-Autostart-enabled=false`; a Low-RAM profile or the user's
untick) stays off, byte for byte, and an off switch on the old name moves to the new one. The user turns
"File Explorer (fast start)" back on in NFUA Startup. (Before 2026-11-26 a start wrote the entry without
`Hidden=true`, so Low-RAM's fast start came back on at the next Explorer start. Test: `tests/unit_test.py`.)

## Package layout (NFUA OS M3, 2026-11-27)
`install.py --system --destdir DIR` stages the `nfua-explorer` package (contract K1; the ISO pipeline
runs it in its builder tree as `python3 -I -B install.py --system --destdir DIR`). It writes only under
DIR, needs no root, no network and no HOME. Description and Depends: `packaging/package.toml`
(`python3 -m nfua_common.packaging check .`). Staged:
- `/usr/lib/nfua/nfua-explorer/`: the code, `icons/`, `assets/` (not `launcher/`, `dbus/`,
  `packaging/`, `tests/`, `*.md`, `install.py`, `LICENSE`); wrapper `/usr/bin/nfua-explorer` (run.py).
- `/usr/share/applications/nfua-explorer.desktop` (File Explorer) and `nfua-explorer-this-pc.desktop`
  (This PC): the `launcher/` templates, `Exec=nfua-explorer ...`, every other key as in the user install,
  except that an entry naming no freedesktop main category gets `System` in front (This PC:
  `Categories=System;X-Windows-System;`; the start menu keeps X-Windows-System entries out of its System folder;
  the user install's template keeps `X-Windows-System;`).
- `/usr/share/icons/hicolor/<size>/apps/`: both icon sets of `launcher/icons/`.
- `/usr/share/dbus-1/services/org.freedesktop.FileManager1.service` -> fmproxy.py.
- `/usr/share/xfce4/helpers/nfua-explorer.desktop`: the Xfce "file manager" helper (exo-open);
  the session's `helpers.rc` choice (`FileManager=nfua-explorer`) belongs to nfua-session.
- `/etc/xdg/xdg-nfua/autostart/nfua-explorer-fmproxy.desktop` and `nfua-explorer-background.desktop`
  (`OnlyShowIn=XFCE;` in the NFUA session's own folder: the plain Xfce session never starts them).
Not staged: `org.xfce.FileManager.service` (that file name belongs to the archive's thunar-data;
fmproxy takes the name from its autostart entry), the Thunar unit drop-in (no Thunar on the image),
mimeapps (nfua-session's `nfua-mimeapps.list` makes the Explorer the folder / archive default).
A packaged copy (its folder is `/usr/lib/nfua/nfua-explorer`, `explorer.packaged()`) writes no
`~/.config/autostart/nfua-explorer-background.desktop` at start: that copy would hide the package's
entry and also start in the plain Xfce session. NFUA Startup's own off switch there (Hidden=true)
stays the user's. On a development PC nothing changed: the user install is still
`launcher/install.sh` (plain `install.py` / `--undo` only point at it), and `sync_autostart` writes
the entry as before. Test: `tests/system_stage_test.py` (run by `regress.py`: the staged tree in a
fresh DESTDIR + HOME, the lint of `nfua_common.packaging`, the entries' keys, real HOME / /usr / /etc
unchanged, `launcher/install.sh` in throwaway homes gives the same files as before the change).

## Folders and names (rebrand phase 4, 2026-11-20)
- Settings `~/.config/nfua/explorer/` (config.json, copydialog.json), data (install.sh's backups)
  `~/.local/share/nfua/explorer/`, cache (thumbnails, error.log, fmproxy.log, zip-open, net)
  `~/.cache/nfua/explorer/`.  The old `~/.config/win10explorer` and `~/.local/share/win10explorer`
  are copied there once, at the first start (nfua_common `paths.migrate`, a `.migrated-from` mark);
  the old folders stay until `launcher/install.sh --retire-old` renames them to
  `<old>.migrated-<date>` (never deleted; `--undo` puts them back).
- Socket / lock `$XDG_RUNTIME_DIR/nfua-explorer-<uid>.sock` / `.lock`.  Since audit H-29
  (2026-11-26) nothing is made under the old name in the runtime folder: the Explorer no longer
  listens on `win10explorer-<uid>.sock` and no client (run.py, fmproxy, the Desktop) tries it.
  A leftover old socket file from before is not touched (it goes with the next log-off).
- Test variables `NFUA_EXPLORER_*` (CONFIG, SERVER, FENCE, FAKE_DRIVES, GVFS_DIR, NETMOUNT,
  SHARING_HOOK, UNIT_TEST, FMPROXY_LOGIN_BUS); the old `WIN10EXPLORER_*` still work.
- Other apps are found through `nfua_common.apps` (Settings, Computer Management, the Start menu's
  pin command, Notepad, the Search and Sharing hooks); inside a test harness a command of the real
  `~/.local/bin` is never used.  Test: `tests/phase4_test.py` (run by config_test).

## The background copy: unit nfua-explorer
`run.py --background` (the session's autostart `nfua-explorer-background.desktop`, "File Explorer
(background)") hands itself to the library's restart helper and runs as the fixed user unit
`nfua-explorer`, "File Explorer (background)": never a numbered unit. It starts nothing when an
Explorer already runs, and runs in place when it is already inside a unit (`win10shell --restart
explorer` starts it so). Test: `tests/unit_test.py` (the library's restart test mode only).

**No X display yet** (sign-in while X is slow, a relaunch while X restarts): before the
QApplication is built, `explorer.main()` waits for the display (`nfua_common.x11.require_display`,
up to 8 s, `NFUA_DISPLAY_WAIT` seconds, 0 = off; library 0.2.38) and, when it never answers, exits
75 (EX_TEMPFAIL) with one line `nfua-explorer: no X display :N after 8 s (...)` instead of Qt's
abort and core dump, so the unit's restart (or the caller) can try again. Nothing waits offscreen.
The lifetime lock comes after the QApplication, so `instance.lock()`'s own display gate never runs
for the Explorer: this call is the one that counts. Test: `tests/displaywait_test.py` (run by
`regress.py`).

## Run and restart
One resident process serves every window. After editing code it must be restarted, or the
old code keeps running.

**Who restarts (standing rule since 2026-11-15): the Explorer chat never restarts the live
Explorer or the live Desktop.** Not with the steps below, not with `win10shell --restart
explorer`, not with `run.py --quit`, also when a message does not repeat the rule. A restart
closes every open Explorer window (one of the user's windows was closed this way on
2026-11-15). The Explorer chat commits, runs its suites and reports to the coordinator; the
coordinator verifies and restarts only when `run.py --status` shows no windows and no file
jobs, or after asking the user. This replaces the earlier "restart when at most two windows
are open" allowance. Until the restart the live Explorer runs the old code: say so in the report.

The steps (for the coordinator or the user):

1. `/usr/bin/python3 <repo>/run.py --quit`
2. Start it again as `systemd-run --user --collect ... run.py --background` with the session
   environment taken from an autostarted app (`/proc/<pid of win10taskbar>/environ`:
   DISPLAY, XAUTHORITY, XDG_*, QT_*, GTK_*, DBUS_SESSION_BUS_ADDRESS, PATH, HOME, LANG; no CLAUDE* vars).
3. Check: `pgrep -f "^/usr/bin/python3 <repo>/run.py"`, and that
   its environment has `XDG_CURRENT_DESKTOP=XFCE` (a plain `pgrep -f run.py` matches your own shell);
   `run.py --status` says `"running": true` with that pid and has no `"note"`.
4. The desktop imports this code: also run `win10desktop --restart`.

`fmproxy.py` is a separate resident process; restart it only after editing it (see the notes).
It ends with its login session (2026-11-16; the user bus outlives a log-off, so a proxy that only
waited on it kept the old session "closing"). It ends when logind says its own session is
`closing` or removed (signals, no polling), or when another fmproxy takes a name it owned, which
happens when the next session's autostarted copy uses REPLACE. Waiting behind Thunar at login does
not count. A copy started by D-Bus activation runs in no session and ends only by the second rule.

### One Explorer per session
Since 2026-11-15 on `win10common` (`instance`, `qt.instance.QtLineServer`; the Explorer
does not start without that folder). The resident Explorer holds a lifetime lock
(`$XDG_RUNTIME_DIR/nfua-explorer-<uid>.lock`, gone with the process, also after a crash) and
listens on `nfua-explorer-<uid>.sock` (`NFUA_EXPLORER_SERVER` = another name or path, the lock
then sits beside it). A socket file left by a killed Explorer is taken over only when nobody
answers on it. Two starts at the same moment: one takes the lock, the other hands its window to
it and ends. `--quit` gives the socket and the lock back before the windows close, so the start
right after it (the restart above) becomes the new Explorer at once.

**A silent Explorer** (it took the connection and does not answer: hung on a dead share, or
stopped). Decided 2026-11-15:
- A window request (`run.py <folder>`, fmproxy, the desktop) is given to it ONCE, then only
  `PING` follows for 4 seconds (`exwire.HUNG_AFTER`). If it answers in that time it was only
  busy and has opened the window. If not, the asking process opens the window itself as a
  **window process of its own**: no socket, no lock, no spare window, it ends with its last
  window and its file jobs. The same happens when the running Explorer answers a window
  request with an error. So the user always gets a file manager. The cost: when the silent
  Explorer wakes up it also opens the window it had taken (the same folder twice).
- `run.py --background` beside it ends at once (exit 0): never a second resident Explorer.
- `--status` answers in under a second with `"running": false` and `"note": "an instance holds
  the socket but did not answer"`; `--set`, `--copy` … and `--quit` end with exit 1 and one line.
  A `--set` or `--quit` it had already taken is still carried out when it wakes up.
- To get rid of one that never wakes: by pid, never by name. The pid is in the
  lock file: `cat $XDG_RUNTIME_DIR/nfua-explorer-$(id -u).lock`; check that
  `/proc/<pid>/cmdline` is `…/nfua-explorer/run.py` and that its `environ` has `DISPLAY=:0`,
  then `kill <pid>` (`kill -9 <pid>` only if it stays), then start it as above.

## File-type icons

`core.icon_name_for` picks the icon by extension. Beside the icons that came from Windows
(folder, picture, music, video, text page, program, the page with gears for system files) the
Explorer has a drawn set: the blank page with a coloured label. `core.TYPE_ICONS` is the one
table (`name: (label, colour, style, extensions)`): PDF, Word / Excel / PowerPoint (a square
with W / X / P), 7Z, RAR, TAR, and bands for code, scripts, data, fonts, e-books, torrents and
more. `python3 draw_icons.py` draws `icons/file_<name>_<size>.png` (and every other own icon) in all eleven sizes;
add a line to the table, run it, done. `.bat` / `.cmd` use Windows' own batch-file icon (the
window with gears, `icons/file_bat_*.png`); `.iso` / `.img` use the disc icon. The Desktop
shows the same icons (it uses this code).

## Quick access from outside: `pins`

`run.py --status` lists `pins` in `settings`: the pinned folders in order, `"---"` = a
separator line. `run.py --set pins '<JSON list>'` replaces the list. Rule (`hooks._pins`):
every entry is an absolute path (saved tidy) or `"---"`; no folder twice; at most 200. A folder
need not exist, so pins on a drive that is not connected are kept (the pane shows only those
that exist). Refused = exit 1, one line on stderr, nothing written. With an Explorer running
every navigation pane and open Quick access page follows at once and the Desktop takes the
saved file over; without one the value is written into `config.json` (only that key).

## Send to > Start menu (pin)

The Send to submenu of every file and folder (programs and `.desktop` launchers included; the
Desktop shows the same menu) has **Start menu (pin)**. It runs the Start menu's own pin command
once per selected item, the item's full path as the last word. The command is ONE settings
value, `start_pin_command` in `config.json` (default
`["python3", "<the win7startmenu app next to this one>/win7startmenu.py", "--pin"]`), read through
`core.start_pin_command(cfg)`; the code is `ExplorerWindow.pin_to_start(paths)`. Exit code 0 =
pinned. Anything else (command missing, not set, exit code not 0, no answer in 15 s) shows the
error box with the command's last line and stops; the remaining items are not tried. The
Explorer never reads or writes the Start menu's files.

## Network addresses from outside (run.py, links, the Run box)

`run.py <address>` and the socket's `OPEN` line take network addresses as they are (2026-11-16;
Thunar is gone, so nothing else opens them). The window starts on This PC, the location is
mounted exactly as when it is typed in the address bar (`go_network_address`), and the window
moves there when the mount is ready:
- `smb://host/share[/path]` and `\\host\share\path`: a share that is already mounted (or listed
  in fstab) is used; otherwise `sudo -n mount -t cifs` as **guest** under
  `~/.cache/win10explorer/net/<host>/<share>`. `smb://host` alone shows the host's shares.
- `sftp://[user@]host[:port]/path` and `ssh://…`: `sshfs` with `BatchMode=yes`, so key login only,
  under `~/.cache/win10explorer/net/sftp/[user@]host`. **sshfs is not installed on this PC**
  (2026-11-16): until it is, these give the message "sshfs is not installed".
- `ftp://`: a message only. There is no FTP file system here: no curlftpfs, and gvfs has no FUSE
  part (no `gvfsd-fuse`), so a `gio mount` location would have no folder to show.

No password is ever asked for, passed or kept. A failed mount gives Windows' "Windows cannot
access `\\host\share`" box. The launcher (`launcher/win10explorer.desktop`, `Exec=… run.py %u`) is
registered for `x-scheme-handler/smb`, `sftp` and `ssh` (not ftp). Test `tests/neturl_test.py`
uses a stand-in `sudo` (it fakes only the cifs mount and refuses anything else) and a stand-in
`sshfs` on the test PATH, so there is never a real mount.

## Drive letters from outside (Disk Management)

Letters are the Explorer's own display names (`cfg["letters"]`, keyed by "/" for the system drive,
the volume label (UUID without one) for local drives, the source for shares). A drive with no
stored letter gets one automatically: local drives from D upward, shares from Z downward. That
letter is stored the first time the drive is listed, so it stays.
- `run.py --letters [--json]`: `{"drives": [{"letter", "key", "label", "mount", "dev", "network",
  "mounted", "kind", "configured"}...], "free": [...]}`. The running Explorer answers from its own
  table; with none running, the same is worked out from the settings file and the drives.
- `run.py --set-letter TARGET LETTER|none`. TARGET is a mount point, a device (`/dev/...`), the
  key / label, a share source (`//host/share`) or the current letter (`D`, `D:`). `none` (Windows'
  "Remove") stores `"-"`: the drive is left out of This PC, the navigation pane and paths, and the
  interface still sees it; a letter brings it back. It prints the drive's new entry.
  - Refused (exit 1): no drive matches; more than one does (same label: name the mount or device);
    the letter is in use by another present drive; the system drive keeps C:; nobody else gets C:.
  - A letter that an absent drive had is taken, and that drive gets a new one when it is back.
  - Exit 2 for a bad command line.
  - The running Explorer applies it (socket `PROPS:LETTER\t<target>\t<letter>` → `OK LETTER
    <json>` / `ERR <reason>`; `PROPS:LETTERS` → `OK LETTERS <json>`), saves, and redraws every
    window's drives. With none running, run.py checks the same way and saves only the letters key.
- Nothing is mounted or unmounted for a letter. Tests: `WIN10EXPLORER_FAKE_DRIVES=<json>` replaces
  the drive probe (`tests/letters_test.py`).

## Network sharing hook (win10sharing)

`sharinghook.py` loads win10sharing's `explorer_hook.py` (API 1) **guarded**: only when
win10sharing is installed (its `win10sharing.desktop` is in an applications folder), only when
the hook file loads and has `API = 1`, `add_menu` and `sharing_page`. Anything missing or broken
means no item and no tab, never an error; a hook call that fails is swallowed too.
- **Give access to** (the hook's submenu: Remove access / Specific people...) in the menu of ONE
  real folder (not a link) in a folder view, right before Send to. The Desktop gets it the same
  way.
- **Properties of one real folder** gets tabs **General | Sharing**, as in Windows. The General
  page holds the same sections as before, and without sharing the dialog stays one page,
  pixel-identical (73 pictures, 0 differ). Links and `/` get no Sharing tab.
- The hook's buttons start `win10sharing …` as its own process; the Explorer runs nothing itself.
Tests use `WIN10EXPLORER_SHARING_HOOK=<file>` for stand-in hooks (`tests/sharing_test.py`).

## Open with and default apps

`openwith.py`, used by the Explorer and, through the shared code, by the Desktop:
- **The Open with submenu** lists the registered apps of the type (`gio mime`) with their icons,
  then **Choose another app**. A type with no registered app gets one item, **Open with...**,
  with no submenu, as in Windows.
- **The box, "How do you want to open this file?"**:
  - "Keep using this app" (the default), "Other options" (the registered apps);
  - **More apps ↓**: every installed app that menus show (desktop entries, first folder wins);
  - **Look for another app on this PC**: the system file dialog. A `.desktop` file from the
    applications folders is used as it is. A plain program, or a launcher from elsewhere, gets a
    hidden entry `~/.local/share/applications/win10explorer-userapp-<name>.desktop`, and that
    folder's `mimeinfo.cache` is refreshed;
  - **Always use this app to open .ext files** (tooltip: extension and MIME type). OK opens the
    file with the app; with Always ticked it first runs `xdg-mime default <app>.desktop <mime>`,
    which writes `~/.config/mimeapps.list`, the file Settings' Default apps page and Twin
    Commander use too.
- **Paint** (`win10paint.desktop`) is never made a default (project rule, the same as Settings'
  `NEVER_DEFAULT`). With Paint chosen, Always is greyed with a plain tooltip, and
  `set_default` refuses it.
- **Double-click on a file whose type has no program** (`gio mime` reports no default) opens the
  box with Always ticked. Before, `xdg-open` failed silently.
- **Properties > General**: "Opens with: <icon> <app> [Change...]" for files. Change... shows
  "How do you want to open .ext files from now on?", which has no check box: OK sets the
  default and opens nothing, and Paint cannot be picked there.

Note: gio finds the apps for a type through `mimeinfo.cache`; a folder without one is not seen.
Test `tests/openwith_test.py` (throwaway HOME with its own `mimeapps.list`, empty
`XDG_CONFIG_DIRS`, stand-in apps; it also drives the Desktop's `Host`; it checks that the real
`~/.config/mimeapps.list` is untouched).

## Folder Options

Windows 10's "File Explorer Options", `options.OptionsDialog`: **View > Options** in a window,
and from outside (Control Panel "File Explorer Options", Run box `control folders`):

    python3 <repo>/run.py --options [general|view|search]     (no tab = general)

The running Explorer shows it (socket line `PROPS:OPTIONS\t<tab>`, answer `OK OPTIONS <tab>`)
and `run.py` ends at once, exit 0. With no Explorer running, that `run.py` process becomes the
Explorer with only the dialog (no window, no fast-start spare) and ends when the dialog closes
(exit 0); a window asked for meanwhile turns it into an ordinary Explorer. A second request
brings the one open dialog forward on the asked tab. Exit 2: unknown tab or more than one
word; exit 1: the running Explorer refused or did not answer (one from before 2026-11-16 does
not know the line: restart it). `--status` shows `options_dialog` (the open tab, or null);
`--quit` closes the dialog like Cancel.

Only settings the Explorer has are on it, each one key of the outside hooks: General =
`confirm_trash`, `autoscroll`, and Clear history (empties `address_history` at once); View =
Hidden files and folders (`show_hidden`), Hide extensions (`show_ext`, inverted),
`folders_first`, `folder_previews`, `nav_visible`, plus Apply to Folders (the window's folder
view for all folders; off when opened from outside) and Reset Folders (asks, then empties
`folders`); Search = "Don't use the index" (`index_search`, inverted). Apply / OK hand only the
keys changed in the dialog to `apply_settings`, the path of `run.py --set`, so every window
follows; a change made elsewhere while it is open shows in it unless that key was changed in
the dialog and not applied yet. Restore Defaults puts the tab's keys to the `hooks.KEYS`
defaults (applied with Apply / OK).

## Dark / light look (shell-wide mode, key `apps`)
Contract: the shell notes' `theme-mode.md`. Every interface colour is in ONE table,
`look.PAIRS` (`role: (dark, light)`), and is read when it is used, never when a widget is built:

- paint code: `K.text`, `K.nav` ... (`from look import K`; a `QColor` of the look in force);
- style sheets: templates with `%(role)s`, filled from the table: the application's
  (`widgets.STYLE_TEMPLATE` / `widgets.style_sheet()`) and one per widget through
  `look.styled(widget, template or function)`;
- palettes and anything else: `look.on_restyle(widget, fn)`;
- generated pictures: `widgets.glyph_png()` keeps one file per glyph AND colour.

`look.apply(mode)` is the one restyle: table, application palette and style sheet, every
registered style sheet, repaint; an open window changes at once and keeps its state.
`explorer.start_look(app)` follows the shell-wide file live (`win10common.qt.mode.follow`,
`exwire.HAS_LIGHT_LOOK = True`): `~/.config/win10shell/theme.json`, key `"apps"`; no file = dark
= the look as it always was (pixel-identical, 70 pictures compared). The Explorer never writes
that file and has no switch of its own. `--status` (running or stopped) carries
`"theme": "dark" | "light", "theme_which": "apps"`.

Light is modelled on Windows 10's light File Explorer: white title bar, panes and file area;
the tab row and the address row are light grey (`tabrow`, `chrome` #f5f6f7) with a 1 px line
under each (`tabrow_line`, `chrome_line` #dadbdc; in dark both lines have the colour of their
row, so dark shows none); blue File tab, light blue hover and selection, light grey dialogs.
Menus are #f2f2f2 with a #a0a0a0 border and #c5c5c5 separator lines, so they stand out on white. In the table and following: the window,
address bar, search box, navigation pane, all views, folder tabs, status bar, menus, tooltips,
scroll bars, Properties, the copy window with Replace or Skip, the classic progress / conflict
dialogs, the details pane, selection bar, batch rename, Arrange this menu, Extract, Choose
features. Not in the table on purpose (pictures and content): file and folder icons (the
PNGs), the film strip on video thumbnails, the autoscroll sign, the green / yellow of a running
copy, and the terminal panel (black in both looks, as a console is).

Rules for new code: no colour literal in paint code or in a `setStyleSheet` call; add a role to
`look.PAIRS` with both values and use `K.role` / `look.styled`. A callback given to
`look.on_restyle` is a plain function or a bound method (held weakly); a lambda that names the
widget's owner would keep both alive. `tests/theme_test.py` fails when the code asks for a role
the table does not have, or the table has one nobody uses.

For outside code (the Desktop's `bridge.py`): `widgets.STYLE`, `widgets.C_TEXT` and the other
old `C_*` names, and `explorer.dark_palette()` still work and give the value of the look in
force. Ask when using them; a kept copy does not follow a change. A program that never calls
`look.apply("light")` stays dark.

Proof pictures: `python3 tests/theme_shots.py <dir>` saves about 70 pictures (every view, menu
and dialog, fixed content); `python3 tests/theme_shots.py --compare <dirA> <dirB>` exits 1
when one pixel differs. Run it on the code before and after a change of the table. `SHOTS_LOOK=light`
gives the light pictures.

**Check boxes, radio buttons, checkable rows** (2026-11-16, user decision "Blue everywhere"): the
shell's shared Windows 10 accent form from win10common 0.1.21, appended to the application sheet by
`widgets.indicator_sheet()` (`theme.indicator_qss` + `qt.marks.for_sheet`, 13 logical px, the
library's box colours and accent, the Explorer's text colours). A ticked box is accent-filled
with a white tick, a chosen radio button has an accent ring and dot, and anything disabled is
grey. The tick and dot pictures are in `~/.cache/win10common/marks/`. The Explorer draws no
indicators of its own; menu ticks (`QMenu::indicator`) stay plain, as in Windows. **Pitfall**:
`padding-left` on `QTreeView::item` (the app sheet has it for the navigation pane and Details)
makes Qt leave out the tick box of checkable rows. A tree with checkable rows needs its own
`QTreeView::item { padding-left:0px; }`, as Folder Options' Advanced settings has. Checks are
in `tests/theme_test.py`.

## Editing the right-click menus
Feature "Arrange menus and Properties" (`menu_order`). Saved per menu kind (`items` = files and
folders, `background` = empty space) in `config.json`: `menu_order` (entries and `---` lines),
`menu_hidden` (hidden entries), `menu_tools` (see Outside hooks). The desktop applies the same
order and hidden entries to its menus (`bridge.Host.arrange_menu` → `explorer_features._arrange`).
- **Every entry moves**, "Edit this menu" and "Arrange this menu..." too (since 2026-11-19; they
  were pinned at the bottom before): drag a block between lines, Shift-drag one entry. Only an
  invisible anchor stays at the end (an emptied menu would close while moving).
- **Order as built (wave B2 M-45, 2026-11-27)**: Open, then Edit with Notepad, then Open with
  (files); **Properties is the last entry of every menu** (it joins the last block, or keeps its
  own); the two menu tools form their own block right above the block that ends with Properties
  (`explorer_features.natural_layout`). A saved order is read through `fix_order`: whatever it lists
  after Properties was appended there by older code (entries the menu did not show when it was
  arranged; that put "Open with" and "Edit with Notepad" below Properties) and comes where the menu
  puts it; Properties stays last also with a saved order (`_props_last`). The Arrange dialog lists
  missing entries where the menu has them, not at the end.
- **Look (M-45)**: tighter icon gutter (item padding 12 px left, icon 6 px in, text column 32 px
  at 100 %, was 52), one row height with and without an icon (22 px). Real app icons on app
  entries (Open with's apps, Edit with Notepad = Notepad's icon, Open in Terminal = the terminal's
  own icon from its desktop entry) and crisp 16 px muted line symbols drawn in code
  (`menuglyphs.py`, no picture files; colour `menu_glyph`, greyed rows `disabled`) on Open in new
  tab / window, Pin to Quick access, Cut, Copy, Paste, Delete, Rename, Properties: lines snapped to
  whole device pixels at every scale, set by `widgets.ContextMenu.exec` (so the Desktop's menus get
  them too) on entries without an icon of their own; a menu with the property `plain_entries`
  (the Desktop's background menu) is left as it is. Test: `tests/menulook_test.py`.
- **A "&" in a name is shown as it is**: `act()` doubles every "&" (no fixed entry text uses a
  mnemonic; `ACT_KEEPS_AMP` tells the Desktop not to double it again); tab titles and service-menu
  submenus too; `menu_key` reads "&&" back as "&".
- **Edit this menu**: the menu stays open, a click hides / shows an entry (struck out while
  editing), "Arrange this menu..." included; the row `Hide "Edit this menu"` right under
  "Done editing" hides the Edit entry itself (after Done).
- **Never locked out**: Shift+right-click always shows both tools (not the other hidden
  entries). `run.py --set menu_tools false` hides both in every menu (Settings' key); showing
  one again from a menu turns the key back on and keeps the other menus as they were.
- **Arrange this menu...** (`panels.MenuOrderDialog`): a check box per entry (untick = hidden,
  struck out), Hide / Show, a "Hidden" list below (double-click or Show brings an entry back),
  Move up / down, Add / Remove line, Reset to default (default order, nothing hidden).
- The drive menu (This PC and the navigation pane, kind `drive`) takes part too (since 2026-11-19).
- Test: `tests/menuedit_test.py`.

## Disk Cleanup for drives
"Disk Cleanup" in the last block of the drive menu (This PC, navigation pane; Properties last), "Cleanup" on
the Drive Tools tab, and a "Disk Cleanup" button right of "Drive X:" under the pie in the drive's
Properties. All run `nfua-cleanup --drive <mount point>`, found through `nfua_common.apps`
(`core.cleanup_args / can_clean / disk_cleanup`). Left out for unmounted drives, network places
and while Disk Cleanup is not installed. Test: `tests/diskcleanup_test.py`.

## The user's icon sets (2026-11-19)
Drives (`drive_os`, `drive`, `drive_usb`, `drive_net`, `drive_disconnected`, new `drive_optical`
for a disc in /dev/sr*), the Quick access set (`quick_access`; `qa_recent` for the Recent files
row; `qa_desktop / documents / downloads / music / pictures / videos` for those pinned known
folders, `qa_folder` for every other pinned folder: `core.qa_icon_name`) and This PC's large art
(the user's own This PC and Recycle Bin art since 2026-11-20: `icons/SOURCE-user-pc-icons.txt`; 20 / 40 px
scaled down from 24 / 48, the sizes the user did not make) — slots in `assets/slots.json`.
**Folder sets**: `icons/folders/classic|esports/` (folder, folder_open, home, desktop, documents,
downloads, music, pictures, videos, zip_folder, folder_media), chosen by the key `folder_icons`
(`run.py --set folder_icons esports`; live: every window repaints, the Desktop follows the saved
file). Sizes above the largest file (Extra large at 2x = 512) are drawn from the set's svg at that
exact size (`icons/svg/`, `icons/folders/<set>/svg/`, Qt's svg image plugin), never a PNG scaled up.
Every size the user drew is its own file, used as is. The icon engine draws a file that matches
the device size on whole device pixels with a net scale of 1 (`_Engine.paint`), so it lands byte
for byte at 1x / 1.25x / 1.5x / 2x: `tests/iconpix_test.sh` (hidden screen, nav pane rows, This
PC tiles, the Quick access page's medium / large / extra large views; also proves a rescaled
larger file would be caught).

## The app icon
File Explorer's own icon (Start menu / launcher, taskbar via the theme name `nfua-explorer`, the
program's default window icon) is the user's pick "explorer-4-05-violet" (Explorer Esports Folder >
NFUA Grid Clasp > Bottom Line Colors, every size as is, no 22 / 512): `icons/app/` (+ `SOURCE.txt`), slot
`explorer.app`. `launcher/icons/hicolor/*/apps/nfua-explorer.*` are these files; `launcher/install.sh`
installs them and moves the old `windows-explorer.*` icons into its backup folder. Folder windows
keep showing their place's icon. This PC's launcher icon is a separate slot.

## Choosing a folder or file
Every "choose a folder / file" (Copy / Move Items, Extract to, Copy to, Create links in, Open
with..., the Extract and Map network drive dialogs' Browse...) goes through `core.pick_folder` /
`core.pick_file` = `nfua_common.qt.filedialog`: the file chooser portal, i.e. the shell's own Open
dialog (nfua-filedialog, its own process; the Explorer keeps answering its socket meanwhile, so no
dead-lock), Qt's dialog only as the library's fallback. Test: `tests/filedialog_test.py`.

## The Explorer's own icons (draw_icons.py)
Since 2026-11-20 no Windows picture is left: `draw_icons.py` draws the base card (top-right corner
cut at 45 degrees, thin outline, near-white body, light rim, straight edges on whole pixels), the
labelled file types of `core.TYPE_ICONS` on it (EXE, MSI, TXT, LOG, INI, CFG too; below 24 px the
grid / pilcrow mark), dll / bat / reg / app (AppImage, run, deb, rpm) with glyphs (linked squares, a prompt,
sliders, the NFUA 3 x 3 grid), error / warning / info / pin / recent from
the user's System UI Line svgs (`icons/ui-line/`, coloured, snapped by the library), saved search,
disc image and the Start pin. The Network place is the user's own picture (net-pill-01-carbon-globe-cables,
`icons/SOURCE-network.txt`). Each size is drawn on its
own; each has a slot (`explorer.file.*`, `explorer.status.*`, `explorer.place.*`,
`explorer.network`). Image / video / audio files use the user's Quick Access pictures / videos /
music. The theme test checks `icons/` holds exactly what the script draws. The labels on the
type cards use the "ui" font role's own free face (`label_family()` =
`nfua_common.fonts.resolve("ui", chosen="")`, wave B2: no family named in the code; the same on
every machine, not this user's choice); redraw in a throwaway HOME (the user's fontconfig changes
the pixels): `HOME=<tmp> XDG_CONFIG_HOME=<tmp>/.config python3 draw_icons.py`.

## The help button
The round "?" at the right of the tab row is the user's "H" (2026-11-20, nfua-art/help-h): a 3 x 3
grid with the top and bottom middle squares left out, drawn in code in the live accent colour
(hover / pressed like the other buttons), square / gap on whole device pixels per size
(`widgets.HELP_GRID`, `draw_help_h`). `icons/help/` holds the user's PNGs as the reference the
tests compare with (slot `explorer.help`).

## Send to > Phone (phonesend.py)
Files (not folders) go to the phone through Phone Link: `nfua-phonelink --send FILE... [--to ID]`
(found through `nfua_common.apps`; the entry is left out while Phone Link is not installed).
With several phones connected (`nfua-phonelink --status --json`), Phone is a submenu with one entry
per phone. Phone Link's own message is shown when nothing could be sent (no phone, several).
The Desktop's file menu is this menu, so it has it too. Test: `tests/phonesend_test.py`.

## Format and Write to USB drive
A drive's menu (This PC, the navigation pane) and the Drive Tools tab have **Format...**: Disk
Management is asked first, read only (`nfua-diskmgmt --plan format <device> --json`); where it refuses
(the system volume, its ESP, swap...) the item is grey with its reason as the tooltip; otherwise
`nfua-diskmgmt --format <device>` opens only Disk Management's own Format dialog (its tier rules and
warnings; one line on stderr when it refuses then). `.iso` / `.img` files get **Write to USB
drive...** (`nfua-usbwriter FILE`). Both are left out while their program is missing.
New > Text Document shows Notepad's own app icon (its `icons/app` files, slot `notepad.app`).

## Map network drive (netmap.py)
This PC's right-click and the Computer tab: **Map network drive...** (drive letter from Z down,
Folder = `\\server\share`, `smb://server/share` or a folder on this PC, Browse..., Reconnect at
sign-in, Connect using different credentials) and **Disconnect network drive...**; a mapped
drive's own menu has **Disconnect**.
- Shares are mounted in user space through gvfs (no root, no fstab, no sudo). With
  gvfs-fuse (installed here 2026-11-20) a share is a real folder under
  `/run/user/<uid>/gvfs/smb-share:server=...,share=...`, so everything works on it; without
  gvfs-fuse it opens read-only through gio (the phones' location: browse, copy out).
- Every share mount goes through `netmount_helper.py` (Gio's MountOperation), with or without
  credentials. "This share wants a password" is gvfs' own ask-password signal: without
  credentials the helper answers Cancel and exits 3, and the Explorer shows "Network
  credentials". That works in any language and whatever `gio` prints (audit round 2, 2026-11-27:
  `gio mount`'s real output ends in the prompt `User [name]: `, with stderr empty or only
  volume-monitor proxy noise, and only its last line used to be checked, so a password share
  gave an error box). The password goes only to the helper over a pipe, never on a command line
  or in the environment, and is never printed. A refused password means asked again, Cancel,
  exit 3 "Access denied", the dialog again (no loop). Questions are never answered blindly.
  "Remember my credentials" = gvfs stores them in the login keyring as its own new item; no other
  keyring item is read or changed. Helper exit codes: 0 mounted, 1 error, 2 bad use, 3 needs
  credentials, 4 no Python GObject bindings.
- Only when the helper cannot run (exit 4) does a share mount through `gio mount`, with stdin
  /dev/null (it never waits for typing) and the C locale. Then any of its prompts (`User [..]:`,
  `Domain [..]:`, `Password:`, `Authentication Required`) or a known refusal anywhere in stdout +
  stderr means credentials. Credentials themselves never go to gio: without the bindings,
  signing in gives a clear error.
- A folder on this PC works like `subst`: a lettered shortcut to it.
- Kept in the config: `mapped` = [{"target", "reconnect"}], the letter in the usual `letters`
  table (key `//server/share`, as fstab shares have, `//server/share/folder` for a folder inside a
  share, or `map:<path>`), so the file dialog, the
  Desktop and Disk Management see the same letters. Reconnect at sign-in = the Explorer mounts
  those shares when it starts (it starts with the session), quietly.
- A folder inside a share (`\\server\share\folder`) is a drive of its own: it opens in that
  folder, and two folders of one share are two drives (wave B0, 2026-11-27: the key used to
  drop the folder, so the second mapping replaced the first and the drive opened the share's
  top). Disconnecting one keeps the share connected while another mapping still uses it.
  Whether a share is mounted is decided by its whole address (`smb://srv/Open` is not
  `smb://srv/Open2`).
- `\\server\share` typed or opened from outside goes the same gvfs way (fstab shares such as
  /mnt/desktop/* are used where they are). The old `sudo mount -t cifs` is gone.
- Test: `tests/mapdrive_test.py` (stand-in gio with gio's real prompt forms, fake gvfs folder,
  stand-in mount helper that checks its own /proc cmdline + environ, trap sudo) and
  `tests/netmount_fake.py` (the real helper against a fake GVfs mount operation; no gvfs).

## Phones and cameras (devices.py)
Android phones (MTP), iPhones / iPads (AFC) and cameras (PTP, gphoto2) show under This PC after
the drives, and under This PC in the navigation pane, as GIO's volume monitors announce them
(gvfs-backends). There is no gvfs-fuse on this PC, so a device is not a folder on disk: the
Explorer talks to the `gio` command (`mount -li`, `mount`, `list`, `cat`, `remove`) and browses a
device as the location `("dev", <device root uri>, <folder inside>)`; its items carry their uri.
- **Open** mounts the device first when needed. A locked or not yet trusted iPhone gets
  "Unlock your iPhone and tap Trust."; an Android phone in charging-only mode gets "Unlock your
  phone, then tap the USB notification on it and choose File transfer".
- **Copy out**: Copy + Paste, drag to a folder or the desktop, or "Copy to..." — always a copy,
  never a move; the Explorer's own copy dialog (byte progress, Replace or Skip, Cancel), files
  written as `.part` and renamed when complete, dates kept (`devices.CopyOutJob`). Opening a file
  copies it to the temporary folder read-only, like a file inside an archive.
- **Delete** on the device is always asked first (permanently: a phone has no Recycle Bin).
  No rename, new folder or paste onto a device.
- **Import pictures and videos** (device menu, Drive Tools, empty space inside a device) runs
  `nfua-import --device <uri>` through `nfua_common.apps`; left out while nfua-import is missing.
- The device menu takes part in Edit / Arrange this menu (kind `device`).
- Icons by slot (`assets/slots.json`: `explorer.device_phone` (MTP), `explorer.device_phone_afc`
  (AFC; was `explorer.device_iphone` until 2026-11-26, audit H-39), `explorer.device_camera`;
  theme icons until the user assigns sources), else the USB drive icon. A choice saved in the
  shell's icons.json under the old id moves to the new one at the Explorer's start
  (`core.migrate_slot_choices`, `SLOT_RENAMES`).
- The clipboard / drag data keep device uris as gio gave them in `application/x-nfua-explorer-uris`
  (Qt rewrites text/uri-list: lower-case hosts, gphoto2's `[usb:002,004]`).
- Never from a test: inside a throwaway HOME or the harness the real `gio` is not asked
  (`devices.in_test`). Test: `tests/devices_test.py` with the stand-in `tests/stand_in_gio.py`
  (an Android phone, a locked iPhone and a camera played by folders).

## NTFS drives Windows left behind (Fast Startup)
Opening an NTFS drive asks Disk Management's read-only hook `nfua-diskmgmt --ntfs-state DRIVE
--json` (through `nfua_common.apps`; quiet when it is missing). An unmounted drive is mounted with
its `mount_options` in order (read-only when Windows was hibernated / not shut down); a plain mount
that udisks still refuses for hibernation is retried read-only. For the states hibernated,
unclean and dirty the yellow bar above the list shows the hook's own `message`, its `link`
("How to turn Fast Startup off" → a message with `how_to`) and, when `repair`, a Check and Repair
button (`nfua-diskmgmt --properties DRIVE`). The bar stays on every folder of that drive, can be
closed for the visit, and is gone elsewhere (`core.ntfs_state / mount_ntfs`, `explorer._note_ntfs`).
Test: `tests/ntfsnote_test.py` (stand-in nfua-diskmgmt and udisksctl).

## Archives in the right-click menu
On one or several archives: **Extract All...** (zip / tar: Windows' dialog), **Extract here**,
**Extract to "name\"** (several: "Extract each to its own folder"), **Extract to...**.
- **Extract here** (`extract("smart")`, rule in `archive.here_target`, the same for zip, tar, 7z
  and rar): no dialog, into the folder the archive is in. An archive whose whole content is one
  top-level folder lands as that folder; anything else (several items, or loose files, even one)
  goes into a new folder named after the archive, so nothing is ever spilled into the current
  folder. A name that is taken gets " (2)" like a copy: never merged into an existing folder, so
  nothing is asked and Undo (Ctrl+Z) takes away exactly what was extracted.
- **Extract to "name\"** merges into an existing folder of that name and asks Replace / Skip per
  file, as Windows does.
- **Send to > 7z archive** is offered only while 7-Zip (`7z`) is installed; without it `compress("7z")`
  says so and writes nothing (it used to write a .zip in its place; wave B2).
- **rar** (and 7z) are read through the installed 7-Zip (`7z`, 26.00 here: Rar and Rar5; no
  `unrar` needed, and nothing can create a rar on this system). Listing, browsing like a folder,
  extracting, passwords (asked, never on a command line). An item 7-Zip cannot extract (wrong
  password, damaged data, unknown method) is named in one message and is NOT left behind as a
  broken or empty file; if nothing good came out, the folder made for the archive goes too.
  The tests build real RAR 5 archives from bytes (`tests/rar5.py`, stored method; 7-Zip and
  `unar` both accept them).

## Outside hooks (for win10settings, win10shell, tests)
All through `python3 <repo>/run.py …`; none opens a window. `--status / --get /
--set` are `win10common.cli` (key table in `hooks.py`); the hook word must be the first argument.
**Exit codes: 0 done, 1 refused (unknown key, value not allowed, needs the running Explorer,
file not writable) with one line on stderr, 2 the command line itself is wrong.**

- `--status`: JSON with `running`, `pid`, `windows` (path, location, view, tabs, selection),
  `jobs` (running file jobs: mode, dest, sources), `copy_window`, `config`, `socket`,
  `options_dialog` (open Folder Options tab or null), `settings`.
  Reads only; also answers when no Explorer runs (`"running": false`, `"pid": 0`, settings from
  the file).
- `--keys [--json]`: the table of the keys below (README form; `--json` = kind, default, help,
  choices for editors such as Settings' map). No Explorer, no screen, no socket asked.
- `--get KEY` prints one setting as JSON. `--set KEY VALUE` or `--set KEY=VALUE [KEY=VALUE …]`
  (several: all or nothing) prints the value(s) now in force as JSON:
  the running Explorer applies it to every window through the same functions as its menus
  (`set_option`, `set_default_view` … in `explorer.py`) and saves; with no Explorer running the
  value is put into the file (only that key; a `config.json.lock` appears beside the file; a
  file that is not valid JSON is refused, not overwritten). The desktop follows by itself (it
  watches `config.json`).
- `--copy PATH…`, `--cut PATH…`, `--paste FOLDER`: clipboard and a normal file job (same
  conflict questions as a paste in a window). Need a running Explorer. With
  `WIN10EXPLORER_FENCE=<folder>` in the Explorer's environment they refuse every path outside
  that folder: tests must start their own Explorer with it and stay in sandbox folders.
- `--extract ARCHIVE [DEST]` (without DEST into `<folder>/<archive name>`, as Extract All), `--compress OUT.zip PATH…`
  (OUT must not exist): normal file jobs in the running Explorer, same questions as from the menu; the fence applies.
- Socket lines (one line in, one line out; `hooks.py` top): `STATUS`, `GET key`, `SET key <json>`,
  `SETMANY <json object>` (the library's), `PROPS:COPY|CUT\t<paths, \x1f between>`,
  `PROPS:PASTE\t<folder>`, `PROPS:EXTRACT`, `PROPS:COMPRESS`; windows: `OPEN\t<target>`, `QUIT`,
  `PROPS\t<paths>` (Properties alone), `PROPS:CFG\t<json>` (the desktop's layout settings). Only
  `OPEN` opens a window; `PING` gets `PONG`; an unknown line gets the empty answer. Until
  2026-11-15 the hooks were `PROPS:SET\t{json}` / `PROPS:STATUS`: an Explorer started before
  that takes today's lines for a folder to open, so `run.py` does not send them to one that
  holds no lock (`exwire.old_copy`; `--status` then says `"note": … restart it`, `--set` is
  refused). That guard can go once no such Explorer can be running any more.

| Key | Values | Default | What it does |
|---|---|---|---|
| `pins` | JSON list of absolute folder paths (`"---"` = separator) | the usual folders | Quick access: the pinned folders in order |
| `show_hidden` | true / false | false | Hidden items are listed |
| `show_ext` | true / false | true | File name extensions are shown |
| `view` | xlarge, large, medium, small, list, details | details | View of folders without their own choice |
| `sort` | `name\|date\|type\|size[,asc\|desc]` or `[column 0..3, 0\|1]` | `[0,0]` | Sort order of folders without their own choice |
| `folders_first` | true / false | true | Folders stay on top, also when sorting descending |
| `folder_previews` | true / false | true | Folder icons show their contents |
| `nav_visible` | true / false | true | Navigation pane shown (all windows) |
| `confirm_trash` | true / false | true | Ask before moving to the Recycle Bin |
| `index_search` | true / false | true | Search uses the shell's Search index |
| `autoscroll` | true / false | true | Middle click starts autoscroll |
| `folder_icons` | `classic` (default) or `esports`: the folder icon set, live in every window and on the Desktop |
| `menu_tools` | true / false | true | Right-click menus show "Edit this menu" and "Arrange this menu..." (Shift+right-click always shows them) |

`run.py --keys [--json]` prints this table from `hooks.KEYS` (the library's README form; `--json`
for editors such as Settings' map): no running Explorer, no screen, no socket asked, nothing
written (test `tests/keys_test.py`, run by `regress.py`).
true / false also as 1/0, on/off, yes/no. Everything else in `config.json` (pins, drive letters,
per-folder views, window state, `native_frame`) is not settable from outside.

Copy window (`copydialog.json`, read by the next jobs window): `python3 copydialog.py set KEY VALUE`,
`get KEY`, `status`, `keys [--json]` (this table); `classic` / `win10` as before.

| Key | Values | Default | What it does |
|---|---|---|---|
| `classic` | true / false | false | Original plain progress windows instead of the full copy window |
| `more_details` | true / false | false | Copy window opens with More details |
| `write_step` | 64, 128, 256, 512, 1024, 0 (RAM cache), -1 (plain copier) | 64 | MB sent to the disk at a time for big files |
| `write_depth` | 1..8 | 3 | Steps written at once |
| `parallel` | true / false | false | Queue runs all operations at once |
| `flush_moves` | true / false | true | Moves between drives delete originals only once copies are on disk |

## Tests (never on `:0`)
Every suite builds its own throwaway HOME in `~/.cache` and fences file jobs to it. The test
set-up is the shared one of `win10common` (since 2026-11-15): every Python suite calls
`win10common.testing.offscreen.setup()` before Qt is loaded (offscreen platform forced, `DISPLAY`
and the session bus dropped, number format pinned to en_US), the three bash suites run inside
`w10_hidden` (private Xvfb, private D-Bus with its own runtime folder, portal and keyring
blocked, leftovers ended). So a suite is started plainly:

    python3 tests/<name>.py          bash tests/<name>.sh

(`win10shell --test explorer` still puts `env -u DISPLAY … QT_QPA_PLATFORM=offscreen` in front;
that does no harm.)

| Suite | Covers |
|---|---|
| `tests/regress.py` | Whole window, offscreen. Prints failures only; ends with `N checks, errors 0 -> ALL OK`; exit code 1 on any failure |
| `tests/hooks_test.py` | Outside hooks: `--status/--get/--set` (running and not), exit codes, the socket lines, `copydialog.py set/get`, `--copy/--cut/--paste` with the fence |
| `tests/displaywait_test.py` | the start without an X display: `run.py --background` on DISPLAY=:987 exits 75 with its line (no Qt abort, no core, no socket left), nothing waits offscreen, a normal start on a private hidden screen (run by `regress.py`) |
| `tests/keys_test.py` | `run.py --keys [--json]` and `copydialog.py keys [--json]`: the key tables with no Explorer, no screen, nothing written (run by `regress.py`) |
| `tests/cleannames_test.py` | Audit H-39: the interface font is the "ui" font role (`widgets.ui_family` / `ui_font`, style sheet), no other vendor's system or product named as ours in user-visible texts, slot `explorer.device_phone_afc` + migration of a saved choice (run by `regress.py`) |
| `tests/instance_test.py` | One Explorer per session, with real offscreen Explorer processes on their own socket: lock, second start, two and three starts at once, a start right after `--quit`, a stale socket, a silent (stopped) Explorer, an Explorer from before the move |
| `tests/copy_engine_test.py` | `core.FileJob` edge cases, no GUI; what Undo records (skipped conflicts, merges, failed items, a failed zip), Undo of New item on a filled folder, batch rename that never overwrites, one `NTFS_TYPES` |
| `tests/injection_test.py` | Hostile names reaching a shell: the terminal panel's `cd` through the real `termproxy.py` and a real bash on a pseudo-terminal (\r, \n, Ctrl+C / Ctrl+U / Esc, quotes, `$(...)`, `!`, non-UTF-8 bytes), service-menu actions as an argument list (stand-in program); run by `regress.py` |
| `tests/copydialog_test.py` | Copy window with a real job |
| `tests/explorer_copy_test.py` | Copies started the way the window starts them, queue switches |
| `tests/autoscroll_test.py` | Middle-click autoscroll in every view and the navigation tree (scroll only, no file jobs) |
| `tests/region_test.py` | Regional format: numbers, sizes and dates follow `region.json` (private file via `WIN10SHELL_REGION_FILE`), open windows follow a change |
| `tests/archive_test.py` | Native zip: round trip, name encodings, hostile archives, cancel, conflicts, menus, Extract All dialog, password, browsing inside (location `("zip", archive, inner)`), copy / drag out, open from inside, `--extract/--compress`. `SKIP_BIG=1` leaves out the 4 GB zip64 part (about 30 s) |
| `tests/icongrid_test.sh` | Icon views on a hidden screen (`w10_hidden`, run with `bash`): items stay in their grid cells and never overlap after drags inside the view, late thumbnails, resize, sort, new files, autoscroll |
| `tests/fmproxy_test.sh` | fmproxy in `w10_hidden` sessions with its activation files, the real Explorer and the real Thunar (run with `bash`); `fmproxy_session_inner.sh` checks that it ends with its session (takeover by a second proxy; a stand-in logind, `tests/login1_standin.py`, on the private bus) |
| `tests/xfdesktop_test.sh` | Old xfdesktop interplay in `w10_hidden` (`bash tests/xfdesktop_test.sh <outdir>`); only of interest if xfdesktop comes back |
| `tests/ntfs_readonly_test.py` | Read-only NTFS folders; loop-mounts an image with sudo, run only when touching that code |
| `tests/config_test.py` | Settings file: only changed keys are written, an outside write and an outside `--set` survive the next save and the close (in-process and with a real Explorer process), nine processes saving at once, a broken file, the desktop's way of saving, window place offscreen, the copy window's file |
| `tests/theme_test.py` | Dark / light: the colour table (valid, complete, nothing unused), old names, status fields, live restyle with a window open (state kept, back to dark = same pixels), light pass (text and glyph contrast >= 4.5 on their backgrounds, parts not one flat colour, grey chrome with lines around the white file area, a real menu's border / body / separator), a throwaway theme file changed while a window, a dialog and a panel are open, `glyph_png` per colour |
| `draw_icons.py` | Draws the Explorer's own icons into `icons/` (run after changing core.TYPE_ICONS): the card, the labelled types, txt / exe / dll / bat / reg, status (the user's System UI Line art, `icons/ui-line/`), places, network, disc image, the Start pin |
| `tests/neturl_test.py` | Network addresses from outside: run.py / OPEN with `smb://`, `\\server\share`, `sftp://`, `ssh://`, `ftp://`; stand-in `sudo` (cifs only) and `sshfs` on the test PATH, never a real mount; the launcher's scheme handlers |
| `tests/menupos_test.sh` | Context-menu placement on a hidden 3840x2160 screen at 200 % with xfwm4 and a 96 px taskbar strut: real right-clicks (XTest) on items, empty space and the navigation pane, Details and Large icons, maximized and normal window; every menu really popped up and measured; a DesktopMenu-shaped subclass |
| `tests/letters_test.py` | Drive letters: --letters / --set-letter with and without a running Explorer, every target form, refusals (C:, in use, ambiguous, unknown), none / back, the socket lines; fake drives, nothing probed |
| `tests/sharing_test.py` | win10sharing hook: not installed → nothing; installed → Give access to before Send to (one folder only) and General / Sharing tabs; broken, other-API, missing and failing hooks change nothing; the Desktop's menu and Properties; the real hook, built only |
| `tests/openwith_test.py` | Open with: the submenu and Choose another app, the box's lists, Always on / off through xdg-mime into a sandbox `mimeapps.list`, Paint's exception, Look for another app, double-click with no default program, Properties Opens with / Change..., the Desktop's menu, double-click and Properties; the real `mimeapps.list` stays untouched |
| `tests/menuedit_test.py` | Right-click menu editing: the two menu tools move like any entry, old orders keep them last, Edit this menu hides any entry and the Edit entry itself, Shift+right-click shows the tools, `menu_tools`, the Arrange dialog (check boxes, Hidden list, Reset to default), the desktop's use of the order |
| `tests/diskcleanup_test.py` | Disk Cleanup for drives: This PC / navigation pane menus, Properties button, hidden for unmounted / network / not installed, hide and move with Arrange; stand-in `nfua-cleanup`, fake drives, offscreen |
| `tests/rename_test.sh` | Rename everywhere on a hidden screen: every view (menu and F2), search results, Recent, Quick access, the navigation pane, This PC; greyed in a zip; the file gets the new name and the view shows it; fenced |
| `tests/filedialog_test.py` | Every folder / file chooser goes to nfua_common.qt.filedialog, never Qt's own dialog |
| `tests/unit_test.py` | run.py --background becomes the fixed unit nfua-explorer (library restart test mode) |
| `tests/formatusb_test.py` | Format... (Disk Management's --plan / --format, greyed with its reason) and Write to USB drive... (nfua-usbwriter on .iso / .img); stand-ins |
| `tests/phonesend_test.py` | Send to > Phone: files only, one entry per connected phone, --to, Phone Link's message, hidden when not installed; stand-in nfua-phonelink, offscreen |
| `tests/mapdrive_test.py` | Map network drive: dialog, a folder like subst, shares through a stand-in gio + fake gvfs-fuse folder, password via the stand-in helper (never logged, not in /proc), gio's real prompt forms -> credentials dialog, the real helper against a fake GVfs mount operation (tests/netmount_fake.py), menus, reconnect, Disconnect, \\\\server\\share typed, read-only fallback without gvfs-fuse, no sudo; offscreen |
| `tests/iconpix_test.sh` | The user's icons drawn 1:1 at 1x / 1.25x / 1.5x / 2x: nav pane rows, This PC tiles, Quick access page views, both folder sets switched live (details / medium / large / extra large), svg above 256; byte-for-byte against the file drawn by Qt; hidden screen |
| `tests/ntfsnote_test.py` | NTFS drives Windows left behind: hook asked on open, read-only mount options, the yellow bar with the hook's texts, link, Check and Repair, quiet without the tool; stand-in nfua-diskmgmt / udisksctl, fake drives, offscreen |
| `tests/devices_test.py` | Phones and cameras: This PC / navigation pane, device menu, mount on open, browse, copy out (paste, drop, Replace or Skip), delete only after the confirm, locked iPhone message, Import pictures and videos (stand-in nfua-import, hidden when missing); stand-in `gio` (`tests/stand_in_gio.py`), fake drives, offscreen |
| `tests/options_test.py` | Folder Options: View > Options, the three tabs, Apply / OK / Cancel, the hidden-files radio rows, a change from elsewhere while open, Restore Defaults, Clear history, Reset Folders, one dialog per process; `run.py --options` exit codes, through a running Explorer and on its own (ends with the dialog). Offscreen, throwaway HOME and socket |
| `tests/startpin_test.py` | Send to > Start menu (pin) with a stand-in pin command: entry present for file, folder, program and .desktop launcher, one call per selected item, error box when the command is missing, not set or fails |
| `tests/menulook_test.py` | Wave B2 M-45: Edit with Notepad / Open with under Open, Properties last (also with an old saved order), the tools block, line symbols (which entries, crisp at 1x-2x, muted, Dark / Light, disabled), the tighter gutter (run by `regress.py`) |
| `tests/b2fixes_test.py` | Wave B2: more than 15 items opened ask first (M-51), the pins' separator in the address bar's root menu, File > Close = close the tab, Drive Tools Disconnect on a mapped folder, the Properties drag line with a Sharing tab, the details pane (old size counts stopped, tags read off the UI thread), no .zip for "7z archive", a pasted Cut that did not move everything stays cut, Open with / batch rename after a live Dark <-> Light switch, "&" in names, no font family or vendor device names (run by `regress.py`) |
| `tests/fit1366_test.py` | Wave B2 X5: every window and dialog (Explorer, Properties incl. a video with many media rows, Folder Options, Features, Open with, batch rename, Arrange, Extract, Map / Disconnect, credentials, Replace or Skip, the copy window with eight copies) fits a 1366 x 768 screen at 100 % (offscreen screen of its own) (run by `regress.py`) |
| `tests/theme_shots.py` | Not a test: pictures of every part for before / after comparison (`--compare`) |
| `tests/wm_test.sh` | Window place under the real xfwm4 in `w10_hidden` (run with `bash`): maximise / restore, save and restore, closed while maximized |
| `tests/idle_measure.sh` | Not a suite: wake-ups of the resident Explorer in 10 quiet seconds on a hidden screen (0 on 2026-11-15) |
| `*_bench.py` | Benchmarks, not tests |

Then run the desktop's suite too: `bash <win10desktop repo>/tests/all.sh` (about 4 minutes).
Do not run it while the desktop chat is editing its files; the results get mixed up.
Afterwards `pgrep -af Xvfb`: the harness ends its own screens; never kill others (`:99` is the standing hidden screen).

## Who depends on this
- **win10desktop** imports `explorer`, `explorer_features`, `widgets`, `core` from this folder
  (`bridge.py`): `bridge.Host` **subclasses `explorer.ExplorerWindow`** (the hidden window behind
  the desktop) and shares `config.json`. Renaming or removing a function can break it; its
  `explorerapi` test section lists what it needs. `widgets.DRAG_HOOK` is kept only for it.
- **win10filedialog** (the Open / Save dialog, `win10filedialog`, DESIGN.md §4.3) also
  **subclasses `explorer.ExplorerWindow`**, as `bridge.Host` does, and imports:
  - from `explorer`: `ExplorerWindow`, `PC`, `start_look`; it patches `maybe_quit`, `make_spare`
    and `open_window` in its own process;
  - window attributes: `outer`, `header`, `status`, `split`, `nav`, `addr`, `search`,
    `b_back` / `b_fwd` / `b_recent` / `b_up`, `loc`, `cfg`, `feat`, `drive_timer`;
  - methods: `navigate`, `go_back` / `go_forward` / `go_up`, `reload`, `refresh_drives`,
    `nav_rebuild`, `current_dir`, `view`, `file_view`, `selected_entries`, `select_paths`,
    `set_view`, `sort_by`, `new_folder`, `rename_selected`, `delete`, `show_properties`, `copy`,
    `paste`, `select_all`, `message`;
  - methods it overrides: `open_entry`, `open_selected`, `_loaded`, `_remember`, `new_tab`;
  - from `core`: `load_config`, `save_config` (it replaces this), `init_async`, `Entry`, `icon`,
    `HOME`;
  - from `widgets`: `FileModel.result_filter` / `filter` / `rows`, `STYLE`, `glyph_png`;
  - from `look`: `K`, `PAIRS` (it adds its own roles), `styled`, `on_restyle`, `apply`;
  - also `features.on` and `run.server_path`.

  Its `tests/explorerapi_test.py` checks this list. Once it is in `apps.toml`, the Explorer's
  `--tree` runs name it too (`win10shell --test explorer desktop filedialog --tree …`).
- **win10search**: the Explorer loads the win10search app's `explorer_hook.py` for indexed search;
  the search flyout uses this project's thumbnail cache and starts `run.py`.
- **System**: default handler for `inode/directory`; fmproxy serves "show in folder" for browsers,
  Telegram and others. qBittorrent reaches it through stand-ins in `~/.local/lib/qbt-explorer`.
- **Right-click extras** are read from `~/.local/share/kio/servicemenus` (the Claude app and
  the Desktop's installer write entries there; keep the folder). Their `Exec` lines are split
  by the Desktop Entry rules and started as an argument list, never through `sh -c`
  (`extras.exec_tokens` / `exec_argv`, wave B0 2026-11-27): `%F` / `%U` alone = one argument per
  file, `%f` / `%u` the first, `%i` `%c` `%k` `%%` as specified; each code is read once from the
  line itself, and a code inside a quoted argument is left as it is (it would make a file name
  shell code). Test `tests/injection_test.py`.
- Twin Commander and the clipboard history share the `x-special/gnome-copied-files` cut/copy format.

## Pitfalls
- **Opening many items** (wave B2 M-51): Enter / Open on more than `OPEN_MANY` (15) items asks
  "You are about to open N items at once" (`confirm_open_many`); Yes opens every one (all files,
  every folder in its own window), No nothing. Before, the first 15 files and 5 folders opened
  and the rest silently not.
- **Small screens** (wave B2 X5): the Properties page sits in `widgets.FitScroll`, which keeps the
  page's natural size (height for its width: wrapped paths no longer clip rows) and scrolls only
  when the screen is too small; the copy window's job list too, and the copy window moves up when
  it grows past the bottom of the work area. `tests/fit1366_test.py`.
- **A pasted Cut** clears the clipboard only when everything moved (`_cut_done`); after a cancel,
  a failure or a skipped item the items still at their old place stay cut, and a clipboard that
  holds something else by then is left alone.
- **Details pane**: a new selection tells the previous folder size count to stop (each walked a
  whole tree and held a worker thread); ratings / tags (extended attributes) are read on a worker.
- **Address bar root menu**: a `---` among the pins is a line, not a folder; pins show their
  navigation-pane name. **File > Close** is Ctrl+W: it closes the tab (the window with its last tab).
- **Device texts are generic**: "Phone" / "Phone / tablet" and "Unlock your phone or tablet and tap
  Trust." (wave B2 X2; the internal kind key `iphone` and icon name `drive_iphone` stay).
- **Menu placement** (2026-11-17): every menu from `ExplorerWindow.menu()` is a `widgets.ContextMenu`, whose `exec(pos)` puts it where Windows does (`widgets.menu_point`): top-left 1 px right of and below the pointer; a side without room flips (the menu ends at the pointer on that side), only that side; whatever still does not fit stays inside the work area. Qt alone puts the corner exactly on the point and slides a menu along the right edge instead of flipping it. The Desktop's own `bridge.DesktopMenu` gets this only if it derives from `widgets.ContextMenu`. Checked on a hidden 4K screen at 200 % with xfwm4 and a 96 px taskbar strut, with real right-clicks (`tests/menupos_test.sh`). A tall menu (the item menu is about 545 logical px) opens upward from about the middle of the screen down, as in Windows: below the pointer there is no room for it.
- Never format a number, size, percentage or date by hand: use `core.fmt_size / fmt_kb / fmt_bytes / fmt_num / fmt_pct / fmt_date`. They follow the shell-wide Region setting through `win10common.fmt`.
- `win10common` is never edited from here (its own chat does); a defect goes to the coordinator. `fmproxy.py` keeps its own small socket client on purpose (it must work alone).
- Never write `config.json` yourself and never dump `cfg` as a whole: change `cfg[...]` and call `core.save_config(cfg)`.
- A handler line in `explorer.command` must return quickly and must never open a window for a line it does not know.
- A test message stub that answers "Yes" to everything can delete real files. `regress.py`
  answers Yes only to the Recycle Bin question. Never auto-confirm other dialogs.
- The interface font is the shell's "ui" font role (`nfua_common.fonts`, never a family named in
  the code; audit H-39): `widgets.ui_family()` / `ui_font()`, put into the style sheet
  (`widgets.STYLE`, field `ui_font`) because the Qt platform theme (qt6ct) would otherwise
  override the application font. The desktop uses the same two functions.
- Network shares (cifs): no `fdatasync` and no early `utime` on the destination, both stall the
  copy. See `_on_net`, `_apply_late` in `core.py`.
- Moves between drives delete originals only after the copies are flushed (`flush_moves`).
- **Undo only takes what a job made** (wave B0, 2026-11-27): `FileJob._transfer(rec=True)` records
  an item in `job.created` (Undo of a copy = Recycle Bin) only after it really arrived and only
  when the job made it: never a skipped conflict, a replaced file, an existing folder merged
  into (its new items are recorded one by one), or an item that failed (a folder in the way,
  "same folder" through a link, a read error). Moves record `pairs` the same way. Undo of
  "New item" leaves a folder that has been filled since (and says so). Before, Undo of such a
  copy sent the user's own file or whole folder to the Recycle Bin.
- **Batch rename never overwrites** (`core.rename_pairs`, `rename_noreplace` = renameat2
  RENAME_NOREPLACE): an item that cannot take its new name goes back to its old one, or to
  "name (2)" when another item of the batch took that name meanwhile (plain `os.rename`
  replaced it).
- **Terminal panel `cd`**: `termproxy.cd_keys` types the folder as `$'...'` with every byte that
  is not printable ASCII (and `'`, `\`, `!`) as `\xHH`, so a folder name with \r / \n / Ctrl
  characters cannot end the line or run editing keys; only the final newline ends a `CD` request.
- **Copy window folder links** go through `explorer.open_job_folder` / `job_link_loc` (a location
  tuple, not a bare path: that gave "h is not accessible"), with this process's settings, so the
  shared jobs window is not tied to the first JobUI.
  A copy window started from the Desktop runs in the Desktop's process, which hands the link to
  this process as `OPEN\t<target>`: a phone / camera folder goes as its address (`mtp://`,
  `afc://`, `gphoto2://`), which `start_target` opens as that device folder (wave B1, 2026-11-27;
  before, the address was not known there and the window opened at This PC). `run.py` passes such
  addresses and `trash:` on as they are (`open_arg`; made absolute they were a missing folder).
  `--status` gives a device window's folder address in `path`. Test: `tests/devices_test.py`.
- Missing imports (`QIcon`, `QMenu`, `QFont`) only show up when the code path runs: run
  `python3 -m pyflakes *.py` after edits.
- Local-only git repo: commit after each finished change, never push.
