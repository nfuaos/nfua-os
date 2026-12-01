# File dialog (Open / Save As / Select Folder)

This desktop's file chooser: an own **xdg-desktop-portal backend**
(`org.freedesktop.impl.portal.FileChooser`, bus name `org.freedesktop.impl.portal.desktop.nfua`)
that shows the classic common file dialog. Every app that asks the portal for a file dialog gets
it: GTK4 apps and Chrome already do, GTK3 apps with `GTK_USE_PORTAL=1`, Qt apps once the
package `qt6-xdgdesktopportal-platformtheme` is installed (see "Which apps"). Design and the
measurements behind it: `DESIGN.md`. Notes: the project notes' file for this app (`notes/`).

## What it looks like
The Explorer's own window class (the Explorer's folder, found through `nfua_common.apps`, imported like the Desktop does):
navigation pane with Quick access / This PC with drive letters / Network / Recycle Bin, address
bar with breadcrumbs, Back / Forward / Recent / Up, Refresh, search box, Details and the icon
views with sort, right-click menus (rename, delete to Recycle Bin, Properties, New, Open with,
Send to …), dark / light following the shell-wide mode (key `apps`), 200 %. Added here:
- command bar: **Organize** (Cut, Copy, Paste, Undo, Redo, Select all, Layout > Navigation pane,
  Delete, Rename, Properties, Close), **New folder**, the views button (click = next view,
  chevron = list);
- **Open**: "File name:" (history per app), the type drop-down from the portal's filters,
  the portal's choices (combo boxes / check boxes), Open (or the app's `accept_label`) + Cancel;
- **Save As**: "File name:" with the stem selected, "Save as type:" (changing it swaps the
  extension), "Hide Folders" / "Browse Folders", the question **"X already exists. Do you want
  to replace it?"** (Confirm Save As, No is the default);
- **Select Folder** (`directory`): "Folder:", only folders listed, Select Folder + Cancel;
  SaveFiles: the same, with one replace question for names that exist.

The File name box reads like the classic dialog: a folder name or path enters it; `*.py` or `*.py;*.txt`
filters; a name or path of a file chooses it; `"a" "b"` chooses several (`multiple`); `~` and
`file://` work; "File not found." / "Path does not exist." / "You can't save here." as the classic dialog
words them. Double-click or Enter on a folder enters it, on a file chooses it. Esc / Cancel /
closing = cancel (1); the app's `Request.Close` = 2.
Going to another place (a folder entered, Back / Forward / Up, the address bar, the navigation
pane) clears the File name / Folder box in Open and Select Folder (a name of the place before means
nothing there; a typed pattern such as `*.py` that still filters stays); Save As keeps the typed
name (pick the folder after the name). **New folder** is off where no folder can be made (This PC,
Quick access, Network, Recycle Bin, a search; the tooltip says why) and Ctrl+Shift+N there says
"You can't create a folder here." instead of doing nothing. An app's own texts (choices, the accept
label) show a real `&`; an accept label whose access key is one of the dialog's own (N / F, T, D)
shows none. The window always fits the screen's work area (a size saved on a bigger screen is cut
down; 1366x768 at 100 % fits every mode).

Keys: Alt+N File name (one owner: the label, it also selects the text; in Select Folder Alt+F, the "&Folder:" label, and Alt+N both reach the Folder box), Alt+T Save as type, Alt+D / F4 / Ctrl+L address, Ctrl+E search,
Alt+Left / Right / Up, Backspace, F5, Ctrl+Shift+N new folder, F2, Delete, Alt+Enter,
Ctrl+Shift+1..6 views, Enter, Esc. Access-key underlines only while Alt is held (house rule).

Font: the shell's `ui` font role (`nfua_common.fonts`), set as the application font through the
Explorer's `widgets.ui_font` (so it matches the Explorer and its style sheet; no family is named in
the code). The lookup reads only files and asks fontconfig, so it also works in the portal's D-Bus
activated environment (no DISPLAY needed, no Qt font database before the QApplication).

## Files
| File | What |
|---|---|
| `run.py` | Front end, no Qt: `--serve` (the backend; D-Bus activation starts it), `--status`, `--get/--set`, `--quit`, `--try open\|save\|folder\|multi` (asks the portal for a dialog: a by-hand check, refused from a Claude session) |
| `fdwire.py` | No Qt: paths (library, Explorer), app name, bus names, the settings key table |
| `fdcore.py` | No Qt: portal options, filters (globs + MIME types with sub-types from the shared MIME database), choices, the File name box, the answer |
| `chooser.py` | The dialog: `Chooser(explorer.ExplorerWindow)`, command bar, bottom panel, questions, this dialog's own settings |
| `portal.py` | The backend: dbus-python on the GLib loop Qt already runs, async replies, `Request` objects, `version` 4, idle quit, the command socket |
| `install.py` | User-space install / `--undo` / `--status` (no root part) |
| `signin.sh` | The sign-in step (`nfua-filedialog-signin`): a fresh desktop portal at every sign-in |
| `spike/` | The design spike (kept for the record) |
| `tests/` | see Tests |

## Settings (`~/.config/nfua/filedialog/config.json`, `run.py --get/--set`)
The old folder `~/.config/win10filedialog` (before the rename) is copied there once, at the
first start or install (`nfua_common.paths.migrate`); install.py then renames it to
`~/.config/win10filedialog.migrated-<date>` (`--undo` puts it back).
| Key | Values | Default | What |
|---|---|---|---|
| `idle_minutes` | 0..1440 | 30 | the resident backend quits after this many minutes with no dialog open (0 = stays) |
| `view` | xlarge large medium small list details | details | view of the next dialog (the dialog saves the last one used) |
| `save_collapsed` | true / false | false | Save As opens with Hide Folders |

Also kept there, not settable: `size`, `last_folder` (per app id), `names` (File name history per app).
**The Explorer's settings are never written from here**: in the backend `core.save_config` does
nothing; a pin / unpin goes to the Explorer through `run.py --set pins …`; "Open in new window"
opens the real Explorer.

## Lifetime
D-Bus activated (`SystemdService=nfua-filedialog.service`, user unit `Type=dbus`), so the first
dialog after log-in costs ~0.12 s more; it then stays resident (~100 MB) and quits after
`idle_minutes` with no dialog open. One backend per session (instance lock + bus name). It
forces the plain Qt theme for itself: the session's `QT_QPA_PLATFORMTHEME=qt6ct` would route a
dialog of its own back through the portal to itself. Live folder: it runs from
`<repo>` itself; after it is live, work in the git worktree `<repo>-dev`.
Restart = `run.py --quit` (cancels open dialogs: only when `--status` shows none); the next
request starts the new code.

## Install / undo
User space (the coordinator): `python3 install.py` writes the launcher, a hidden .desktop
entry, `~/.local/share/xdg-desktop-portal/portals/nfua.portal`, the D-Bus activation file,
the user unit, the sign-in launcher `~/.local/bin/nfua-filedialog-signin` (+ its block in
`~/.xsessionrc`, see "Sign-in step") and `~/.config/xdg-desktop-portal/xfce-portals.conf` = the
system file's lines + `org.freedesktop.impl.portal.FileChooser=nfua;gtk;` (ours first, GTK's
chooser as the fallback; a user file REPLACES the system one, so the system's lines are repeated;
an own file is kept and only that line is set), then `systemctl --user daemon-reload`. Then
**`systemctl --user restart xdg-desktop-portal.service`** with no portal dialog open (the frontend
reads its preferences only at start). Undo: `python3 install.py --undo` (puts back exactly what
was there and takes the block out of `~/.xsessionrc`), the same frontend restart; gtk serves file
dialogs again (it stays installed as the fallback in any case).
Root, only if the user wants Qt apps on it: `sudo apt install qt6-xdgdesktopportal-platformtheme`
(undo: `sudo apt remove qt6-xdgdesktopportal-platformtheme`).

### Old names (retired by audit H-29, 2026-11-26)
Nothing is written, owned or asked under the names before the rename any more: the backend owns
only `org.freedesktop.impl.portal.desktop.nfua`, `run.py` asks only the `nfua-filedialog` socket,
the FileChooser line no longer lists `win10`. Installing over an earlier install takes it over (its
records adopted, so `--undo` still goes back to before the first install) and MOVES the files it
wrote under old names (`win10.portal`, the activation file of
`org.freedesktop.impl.portal.desktop.win10`, the old unit alias link, the old command) to
`~/.local/state/nfua/filedialog/retired-old-names/<date-time>/` (path below HOME kept) when they are
still exactly as written; one the user changed, or one no install of ours wrote, is left alone.
`--status`: `old_names_moved` (where they went), `old_names_left` (still there, and why). `--undo`
does not bring them back (before the first install they were not there); the backup folder stays.
The old settings folder is still copied once (see Settings); the old hidden .desktop entry is removed.
Order (coordinator): `nfua-filedialog --quit` (only when `--status` shows no dialog), `install.py`,
then `systemctl --user restart xdg-desktop-portal.service` with no portal dialog open.

### Sign-in step (desktop-hang Bug 2, 2026-11-26)
The user's systemd manager outlives a sign-out, and so did the desktop portal: after a sign-out /
sign-in the old `xdg-desktop-portal` (its GTK backend died with the old X server) made every app's
`Settings.ReadAll` wait for the 25 s D-Bus timeout. `signin.sh` (launcher
`nfua-filedialog-signin`) runs from this block in `~/.xsessionrc`, i.e. at every sign-in before
xfce4-session starts any client:
```
# >>> nfua-filedialog: a fresh desktop portal at every sign-in (install.py --undo removes this block)
[ -x "$HOME/.local/bin/nfua-filedialog-signin" ] && "$HOME/.local/bin/nfua-filedialog-signin" >/dev/null 2>&1 || true
# <<< nfua-filedialog
```
It stops the display-bound portal units still running from an earlier session
(`xdg-desktop-portal.service`, `xdg-desktop-portal-*.service`, `nfua-filedialog.service`) and resets
their failed state; D-Bus activation starts them again at the first call, with this session's
display. The document portal and the permission store are not touched. It does nothing when none
runs (first sign-in after boot), when another graphical session of the user is active / online,
without a session id, or from a Claude session (plan only); each call is cut off after 10 s; it
always exits 0. Log: `~/.cache/nfua/filedialog/signin.log`. Check by hand: `nfua-filedialog-signin
--dry-run`. Why not a systemd drop-in: both portal units already have `PartOf=graphical-session.target`,
but on this desktop that target is started by an autostart entry and never stopped at sign-out
(Xfce 4.20 ends nothing in the user manager), so nothing ties them to the X session; this step does,
from the one place that runs before the session's apps. The install backs `~/.xsessionrc` up once
(`~/.local/state/nfua/filedialog/xsessionrc.before-<time>`) and touches no other line; `--undo`
takes the block out (a file it created for the block alone is removed). Undo by hand: delete the
three lines.

## Package layout (NFUA OS M3, 2026-11-28)
`install.py --system --destdir DIR` stages the `nfua-filedialog` package (contract K1; the ISO pipeline
runs it as `python3 -I -B install.py --system --destdir DIR`). It writes only under DIR, needs no
root, no network and no HOME. Description and Depends (nfua-explorer, PyQt6, python3-dbus, python3-gi,
xdg-desktop-portal): `packaging/package.toml` (`python3 -m nfua_common.packaging check .`). Staged:
- `/usr/lib/nfua/nfua-filedialog/`: the program (not `spike/`, `tests/`, `*.md`, `install.py`, `LICENSE`);
  wrappers `/usr/bin/nfua-filedialog` (run.py) and `/usr/bin/nfua-filedialog-signin` (signin.sh).
- `/usr/share/xdg-desktop-portal/portals/nfua.portal` (`UseIn=NFUA`), the D-Bus activation file
  `/usr/share/dbus-1/services/org.freedesktop.impl.portal.desktop.nfua.service` and the user unit
  `/usr/lib/systemd/user/nfua-filedialog.service` (not enabled: D-Bus activation starts it), the hidden
  entry `/usr/share/applications/nfua-filedialog.desktop` (`Exec=nfua-filedialog --serve`: the wrapper, not a
  python3 path); otherwise the same texts as the user install. `signin.sh` is shipped 755 (it has its `#!`).
Not in the package: the portal preference (`FileChooser=nfua;gtk;` is nfua-session's
`/usr/share/xdg-desktop-portal/nfua-portals.conf`), the `~/.xsessionrc` block (the session would call
`nfua-filedialog-signin` from its own sign-in step), `GTK_USE_PORTAL=1` for GTK 3 programs (a session
setting), anything in a home folder, no autostart. The user install of a development PC is unchanged
(`tests/system_stage_test.py` runs plain `install.py` at the commit before and now in fenced throwaway
homes and compares every file).

## Which apps (2026-11-16, measured on hidden screens)
| Apps | Today | Route to this dialog |
|---|---|---|
| GTK4 (zenity 4.2.1, GTK 4.22) | portal | nothing to do |
| Chrome 157 (+ Canary) | portal | nothing to do |
| Electron (Claude desktop 45.2.1 runtime, Antigravity) | portal | nothing to do; verified 2026-11-16 with a copy of the Claude desktop's Electron 45.2.1 runtime running `tests/electron_app` in the hidden e2e (open / save / folder) |
| GTK3 (`GtkFileChooserNative`) | own GTK dialog | `GTK_USE_PORTAL=1` in the session |
| Qt 6 with qt6ct (qBittorrent, OBS, Explorer, Desktop, Photo Viewer) | Qt's own dialog | install `qt6-xdgdesktopportal-platformtheme` (qt6ct already says `standard_dialogs=xdgdesktopportal`); verified 2026-11-16 with the extracted package through `QT_PLUGIN_PATH` in the hidden e2e: Open / Save / Select Folder reach this dialog |
| Shell apps on the generic Qt theme | Qt's own dialog | proposed library helper `nfua_common.qt.filedialog` |
| Firefox | not installed | `widget.use-xdg-desktop-portal.file-picker = 1` |
| Steam, mpv, Wine, Resolve | own / none | no route |

## Tests (never `:0`, never the real portal)
`bash tests/all.sh` (`quick` = without e2e):
| Suite | What |
|---|---|
| `core_test.py` | fdcore: options, filters, MIME globs, choices, the File name box (no screen) |
| `system_stage_test.py` | the packaged layout: `install.py --system --destdir` in a fresh DESTDIR + HOME (the library's stage test + layout lint), every staged file's keys, nothing under /etc, no portals.conf; plain `install.py` at the commit before and now in fenced throwaway homes gives the same files byte for byte |
| `install_test.py` | install / status / undo in a fenced throwaway HOME, an own portals.conf put back byte for byte, the `~/.xsessionrc` block (added once, own lines and mode kept, backup, later edits kept, `--undo` takes only the block out), install over the old names (settings copied + folder renamed, records adopted, old-name files moved to the backup folder and never written again, a foreign one left alone, undo back to before), the settings copy at start (none from a Claude session), the real `~/.config/xdg-desktop-portal` and `~/.xsessionrc` untouched |
| `signin_test.py` | `signin.sh` with stand-in `systemctl` / `loginctl` only: units of an earlier session stopped + reset, nothing running, failed backend only reset, another session in use, closing / text / greeter sessions ignored, no session id, a hanging stop cut off, `--dry-run` and a Claude session plan only, log size |
| `explorerapi_test.py` | every Explorer name this project uses still exists (run it after an Explorer change: `NFUA_FILEDIALOG_EXPLORER=<worktree>`) |
| `dialog_test.py` | every mode offscreen: filters, typed patterns, folders, missing files, multiple, choices (a real `&`), the box on navigate, Alt+N (one owner, every press), New folder off on This PC, Cancel / Esc / close / caller's Close, Save with type change + replace question + Hide Folders + "can't save here", Select Folder, SaveFiles, per-app memory, pins handed over, the Explorer's config.json byte-identical, light / dark |
| `fit_test.py` | an offscreen 1366x768 screen at 100 %: a size saved on a bigger screen is cut to the work area, what the panels need fits, Cancel stays inside, every mode |
| `font_test.py` | the application font is the `ui` role (private roles file; fails on the old fixed family), also in a child started like the D-Bus activated backend (only HOME / runtime folder / a bus address that leads nowhere: no DISPLAY, no PATH; the lookup answers before PyQt6.QtGui is imported) and from the desktop's xsettings file when no roles file exists |
| `e2e.sh` | hidden screen, private bus + runtime folder (the real portal is never D-Bus-activated: the harness's refusing file stays; frontend + permission store are started explicitly and ended): install.py into the sandbox, the REAL `xdg-desktop-portal` (permission store let through, document portal = `docportal_standin.py`), clients answered with real keys: D-Bus API with filters + choices, Save + replace, Select Folder, Request.Close, two dialogs, GTK3, zenity, Qt QFileDialog (xdgdesktopportal and qt6ct; plugin from `E2E_QT_PLUGIN_PATH` or the installed package, else SKIP), Electron (`E2E_ELECTRON` = the binary of a COPY of an Electron runtime whose `resources/app.asar` is `tests/make_asar.py tests/electron_app`, else SKIP), Chrome, killed backend + re-activation, idle quit, timings, the document portal never asked to export |
| `shots.sh dark\|light [DIR]` | not a test: pictures of every mode |

Test runs pass `GIO_USE_VFS=local`: gvfs's `wsdd` cannot be ended from a Claude session
(AppArmor), see DESIGN 1.4.
