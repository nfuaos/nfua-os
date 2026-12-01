# Disk Cleanup (`nfua-cleanup`)

NFUA OS program, NFUA-native from the start (2026-11-19). Python 3 + PyQt6 on `nfua_common`. On demand: no
hotkey, no autostart, not resident. Work happens in `<apps>/nfua-cleanup-dev` (branch `dev`); this folder only
gets fast-forwards from the coordinator after an official `nfua-shell --test` run.

## Use

```
nfua-cleanup [--drive PATH]          the window: drive picker (when there are several), scan, "Disk Cleanup for <drive>"
nfua-cleanup --scan [--json] [--drive PATH] [--system]
                                     sizes per category, read only
nfua-cleanup --plan [--only ID,ID] [--journal 500M|1month] [--kernel VERSION]...
                                     what a clean would remove now, read only
nfua-cleanup --list --json           drives and categories
nfua-cleanup --clean ID,ID [--yes]   delete (asks first; refused from a Claude session)
nfua-cleanup --status | --version
```

## The window
- Drives: mounted local Linux file systems by label; NTFS / FAT / network shares / snaps are never offered.
- List with tick boxes and sizes, total, a description of the selected row, **View Files** (opens the file
  manager at the folder), **Clean up system files** (asks for the password through polkit, then scans again with
  the system categories (Cancel while it scans brings the window back at once with its list; the late answer is
  dropped) and adds the **More Options** tab: Programs and Features, and System Restore:
  "Clean up..." deletes every restore point but the newest one through Restore points' own `nfua-restore
  --delete ID... --yes` (its password prompt; read with `--status --json` / `--list --json`; Disk Cleanup never
  touches /var/lib/nfua-restore). Greyed when nfua-restore is missing, protection is off or there is no older point).
- Journal: choose the size or age to keep; kernels: one row per installed version, the running one and the
  newest other one (the way back if the running one fails to start; not booted from a packaged kernel: the
  newest two) cannot be ticked, the same rule as nfua-install's Remove old kernels; the newest one is marked.  "Free up to" counts every kernel that may go once (ticking one changes only the total of the ticked rows). Greyed rows say why (e.g. "<browser> is open").
- OK → "Are you sure you want to permanently delete these files?" with red lines for the Recycle Bin and every
  kernel → progress → done.
- Dark / light follow the shell; icons by slot (`assets/slots.json`, 13 slots, free fallbacks until the user
  assigns sources); font by role.

## Look
The windows follow the shell's dark / light mode live: the tinted icons (categories, the drive picker, the
window pictures, the shields) are drawn again in the new text colour at the switch (`Icons.put` / `label` /
`retint`), rows that cannot be ticked take the new disabled colour, and red warning words use a red that stays
readable on the dialog (`WARN_TEXT`: #ff6b5b dark, #c42b1c light; the warning icon keeps the library's `critical`).

## Categories
User (no password): Recycle Bin, thumbnails, your temporary files older than a week (/tmp, /var/tmp), browser
disk caches (five common browsers, found by their cache folders; each row shows the name of the browser's own
menu entry, or "Web browser cache (~/.cache/<folder>)" without one; greyed while the browser runs), your old crash reports,
old logs of the shell's own programs, developer download caches (pip, npm, yarn), font cache, shader caches.
System (root helper): downloaded package files (`apt-get clean`), the journal (vacuum to a chosen size / age),
system crash reports, memory dumps, old snap revisions, unused Flatpak runtimes, old kernels (each ticked on its
own; `apt-get -s purge` first and refused when apt would remove ANY other package; never `autoremove`).

## Safety
- One guard (`nfua_cleanup/guard.py`) for every delete: only inside the category's own folders, never through a
  link, never into another file system, never a visible folder of the home (Desktop, Documents, project folders),
  never a folder that holds a git repository; links leading out are left alone.
- Claude sessions only scan / plan: every clean is refused when a CLAUDE* variable is set (window, command line),
  and the root helper refuses callers with CLAUDE* in their process tree (fail closed: a parent it cannot read, or
  a chain deeper than 128 levels, is refused too).
- Root helper `io.github.nfuaos.Cleanup1` (`service/cleanup_helper.py`, stdlib + gi): takes a category id and its
  choices only, never a path or package name; polkit `io.github.nfuaos.cleanup.clean` (auth_admin_keep); log in
  `/var/lib/nfua-cleanup/changes.log`; leaves after 60 s idle; at most 16 requests at once, one more is
  answered `Busy` at once (H5, 2026-11-27: no thread flood).

## Install / undo
```
python3 install.py            launcher, menu entry, icon (user part)
python3 install.py --helper   the root helper + D-Bus + polkit files (sudo; run it yourself)
python3 install.py --undo     removes exactly what was installed
python3 install.py --status
```

## Package (NFUA OS, M3)
`install.py --system --destdir DIR` stages the package `nfua-cleanup` (architecture all) under DIR and nothing else
(no home folder, no sudo, no bus reload; `packaging/package.toml` has the control fields): the code in
`/usr/lib/nfua/nfua-cleanup/` (no tests, docs, installer, `system/`, `service/`), `/usr/bin/nfua-cleanup`, the menu entry and the
icon sizes (drawn from the slot as the user install draws them); the root helper (plan 3.3) in its own folder
`/usr/libexec/nfua/nfua-cleanup/` (`nfua-cleanup-helper` = `service/cleanup_helper.py`, 0644: the bus runs it through python3 and it has no `#!` line, and its stdlib modules
`nfua_cleanup/{__init__,guard,base,system}.py`, byte for byte: the same set as this PC's `/usr/local` copy),
bus-activated by `/usr/share/dbus-1/system-services/io.github.nfuaos.Cleanup1.service`
(`Exec=/usr/bin/python3 -I -B /usr/libexec/nfua/nfua-cleanup/nfua-cleanup-helper`, `User=root`), its bus policy in
`/usr/share/dbus-1/system.d/`, the polkit action in `/usr/share/polkit-1/actions/`; `/var/lib/nfua-cleanup` is made
by the helper. Nothing under `/etc`, nothing enabled or started.
`install.py --helper` refuses (exit 2, nothing written) where the package's helper is installed (dpkg owns it), and
`--undo` leaves it and `/var/lib/nfua-cleanup` alone (the user part still goes). Everywhere else (this PC) the user
install, `--helper`, `--status` and `--undo` are unchanged (checked against the last commit before the package mode
in a throwaway HOME + fake root: `tests/system_stage_test.py`, `tests/data/user-install-cd6ef18.json`).

## Tests
`bash tests/all.sh` (through the harness): guard against hostile roots / paths / links / swapped folders; every
category on a fake HOME + fake root with stand-in apt-get / journalctl / snap / flatpak / dpkg-query; the command
line; the helper on a private bus with a stand-in polkit; the installer in a sandbox HOME + fake root; the windows
offscreen at scale 2 in both looks (pictures in `~/.cache/nfua-cleanup-test/shots`); a counts-only check that the
real Recycle Bin and caches did not change; `tests/import_guard.py`: `import install` gives this repo's
install.py even with the library first on sys.path (the library keeps no `install` module at its root since
0.2.32). Nothing real is ever cleaned.
