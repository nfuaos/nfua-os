# Backup and Restore (`nfua-backup`)

NFUA OS program: versioned backups of your files and settings to any folder or drive you pick
(USB, a second disk, a network share), an optional schedule (off by default), and restore by
date. Python 3 + PyQt6 on the shared library `nfua_common`; the copying is done by `rsync` (the
only tool it needs). Nothing of a particular computer is written into it.

    nfua-backup                         the window
    nfua-backup --run [--anyway]        back up now (JSON result)
    nfua-backup --scheduled             what the timer runs (waits for the drive / Game Mode)
    nfua-backup --cancel                stop the running backup
    nfua-backup --target PATH           choose the backup folder or drive ('' = none)
    nfua-backup --list --json [--sizes] settings, drive, versions, schedule, last result
    nfua-backup --plan backup           dry run: what a backup would copy, room, what would be removed
    nfua-backup --plan restore VERSION [--item PATH]... [--to DIR] [--conflict keep_both|replace|skip]
    nfua-backup --restore VERSION [--item PATH]... [--to DIR] [--conflict ...] --yes
    nfua-backup --delete VERSION --yes
    nfua-backup --set-password          encrypted type: the password from stdin, kept in the keyring
    nfua-backup --status | --get KEY | --set KEY=VALUE [...] | --keys | --quit | --version

VERSION = a name from `--list` (`2026-11-19_190000`), a date prefix or `latest`. PATH inside a
version: `home/Documents`, `home/.config`, `root/srv/data`. Exit codes 0 done, 1 refused / failed,
2 usage.

## The window

Pages on the left:

| page | what |
|---|---|
| Back up | location (drive label + path), free space, last / next backup, contents, schedule; **Back up now** with a progress bar and Stop; Restore my files / Restore settings |
| What to back up | My files (Documents, Pictures, Music, Videos, Desktop, Downloads: tick), Settings (`~/.config` with NFUA's own `~/.config/nfua`, sign-in dot-files; extra: keyrings, SSH, GnuPG, Firefox, Thunderbird), Everything in my home, more folders (anywhere), own exclude patterns, **Estimate the size** |
| Schedule | Off / every hour / day / week, time, day, how long a scheduled backup waits, notifications; **Save schedule** makes / removes the user timer |
| Restore files | dates on the left, the version as a folder tree, a preview (text, picture, folder contents, where it goes back to); Restore to the original place / to a folder; *If a file is already there:* keep both (default) / replace / skip; Restore settings of this date |
| Older versions | keep rules (newest N, one a day / week / month for N), the versions with size and what is new in each; Delete version |

View > Theme: Follow the Apps Setting / Light / Dark (`--set theme=...`).

## How a backup is made

* Layout on the drive (plain folders, readable without this program):
  `<target>/NFUA Backup/<user>-<computer>/<YYYY-MM-DD_HHMMSS>/{manifest.json, home/..., root/...}`.
  Several computers can share one drive. A version is written as `.partial-<stamp>` and renamed
  only when complete; an interrupted one is removed at the next run.
* Incremental by hard links (`rsync --link-dest` to the newest version): every version is
  complete, unchanged files are stored once. A drive without hard links (FAT, exFAT; tested by
  making one, not guessed) gets a full copy each time; links are skipped there.
* Standard excludes (always): caches, the trash, Steam / game libraries, virtual machine disks,
  containers, `node_modules`, `__pycache__`, browser caches, crash reports, temporary files; the
  backup folder itself when it is inside a backed-up folder; other drives mounted below the home
  folder (for "Everything").
* Before copying: a dry run of rsync counts the files and the new bytes; refused when the drive
  has less room than the new bytes + 5 % + 64 MB.
* Files that cannot be read (permissions) or vanish during the copy: the version is kept and
  marked "warnings" with the names in its manifest (rsync codes 23 / 24); any other rsync error
  fails the run and removes the partial version.
* Keep rules after each backup (newest version always kept): newest N (10), one a day for 7
  days, one a week for 4 weeks, one a month for 12 months.
* Runs at low priority (`nice 10`, best-effort I/O 7). One run at a time (a lock); the window
  shows a run started by the timer too.

## Where, and the drive

The chosen folder is remembered with its filesystem UUID + label (or the network source) and the
folder inside it (`~/.config/nfua/backup/drive.json`): a USB drive is found again under another
mount point, and an empty mount folder left on the system disk is never taken for the drive. A
remembered USB drive that is connected but not mounted is mounted through udisks (no root). The
location dialog lists the mounted drives other than the system / home drive and offers any
folder; a folder on the same drive as the home folder gets a warning.

## When a backup waits

A backup by hand is not started while Game Mode is on (asked through `nfua-gamemode --status`),
power saving is on (power-profiles-daemon `power-saver`) or a battery is discharging below 20 %:
the window asks "Back up anyway?" (`--anyway`). A scheduled backup waits up to `wait_minutes`
(120) for those and for the drive, checking once a minute, then gives up with a notification.
The timer (`~/.config/systemd/user/nfua-backup.timer` + `.service`, Persistent=true) exists only
while a schedule is on.

## Restore

To the original place (`home/X` -> the home folder, `root/X` -> `/X`) or into another folder
(the path below `home/` or `root/` is kept). Same size + time = left alone. Conflicts: keep both
(`name (restored YYYY-MM-DD).ext`), replace (written beside, then swapped in one step), skip.
Restore settings = the settings parts of a version with replace (the newest version from the
Back up page; with no drive chosen or the drive away it says so at once), after a warning to close the
programs first; every file it replaces is copied first to
`~/.local/state/nfua/backup/settings-before-restore-<stamp>/` (the undo). This program's own
settings, state and timer are never put back into their place (an old version would move the
target or the schedule back in time).

## Settings (`--keys`)

`target`, `my_files`, `settings`, `settings_extra`, `everything`, `custom`, `excludes`,
`keep_last`, `keep_daily`, `keep_weekly`, `keep_monthly`, `schedule` (off | hourly | daily |
weekly), `schedule_time` (HH:MM), `schedule_day`, `wait_minutes`, `notify`, `theme`. File
`~/.config/nfua/backup/settings.json`; state (progress, last result, history)
`~/.local/state/nfua/backup/state.json`. Setting `target` or a schedule key through `--set` goes
the same checked way as the window (drive remembered, timer made / removed).

## Encrypted backups (option)

Back up > Type > *Encrypted, with a password* (`--set kind=encrypted`; plain folders stay the
default). The backup is then a restic repository `<target>/NFUA Backup/<user>-<computer>.encrypted`
(encrypted, de-duplicated, compressed). The password is asked once (twice for a new one, with
the warning "If you lose this password, these backups cannot be restored"), checked against a
repository already on the drive, and kept in the keyring through `secret-tool` (Secret Service;
entry `application=nfua-backup`, `repository=<drive UUID or source>:<folder>/NFUA Backup/<user>-<computer>.encrypted`).
Command line: `echo PASSWORD | nfua-backup --set-password`. When the keyring has no or a wrong
password, a run fails with `need_password` and the window asks for it, then runs; Back up >
Change type > Encrypted (the type it is already) asks for it again too.

Everything else works the same: versions (restic snapshots tagged `nfua` + the home folder,
host = `<user>-<computer>`), the same excludes (turned into restic patterns), unreadable files =
warnings (a tag on the snapshot), keep rules (`forget --keep-last N --keep-within-daily /
-weekly / -monthly --prune`), delete (`forget --prune <id>`), cancel (ONE SIGINT: no snapshot, no
lock; a second one would make restic quit at once and leave its lock, so nothing more is sent for 30 s,
then one SIGTERM, 30 s later SIGKILL for a restic that hangs; the next backup's `restic unlock` clears a
lock left that way), browsing (`restic ls`, preview through `restic dump`; with restic missing the
preview fails with "restic is not installed"), restore (restic restores the items
into a staging folder in `~/.cache/nfua/backup`, then the same conflict handling as plain
folders; the staging folder is removed after). Room check: 64 MB free (the new size is known only
after the backup). Backups of the other type stay on the drive; the window shows the chosen type.

## Safety

* A Claude session (any `CLAUDE*` variable) changes nothing: back up, restore, delete, schedule,
  target and cancel are refused (window: greyed, with the reason); `--list --json`, `--plan`
  and `--status` work. The window writes no setting at all there (what to back up, keep rules,
  excludes: the box is put back and the reason shown; View > Theme changes only that window).
* Inside a test harness every write must land inside `$NFUA_BACKUP_FENCE`, else nothing is
  written; systemctl, notify-send, the keyring (`$NFUA_BACKUP_SECRET_TOOL`), Game Mode and the
  power profile are stand-ins there: the real keyring is never asked.
* Cancel signals the run by pid, after checking its command line is a backup run.
* Deleting a version: confirmation; only folders with the version name and a manifest.

## Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-backup` (architecture all) under DIR and nothing else
(no home folder, no timer, nothing started; `packaging/package.toml` has the control fields): the code in
`/usr/lib/nfua/nfua-backup/` (no tests, docs, shots, installer), the wrapper `/usr/bin/nfua-backup`, the menu entry
(`Exec=nfua-backup`, the same keys as the user install) and the icon sizes 16-256 drawn off screen (the same bytes on
every build). The schedule stays per user: Save schedule writes the user timer, whose service runs the command on
PATH (`/usr/bin/nfua-backup --scheduled` on the distro). Depends python3-pyqt6 + rsync; Recommends restic (encrypted
type), libsecret-tools (its password in the keyring), udisks2 (drive labels / mounting), libnotify-bin
(notifications), systemd (the timer). The user install (`install.py`, `--undo`, `--status`) is unchanged. Test:
`tests/test_system_stage.py` (step `stage` of `tests/all.sh`).

## Files

| file | what |
|---|---|
| `run.py` | command line |
| `nfua_backup/settings.py` | keys, presets, standard excludes, sources |
| `nfua_backup/engine.py` | versions, rsync dry run / copy, keep rules, delete |
| `nfua_backup/repo.py` | the two types behind one face: plain folders, encrypted (restic) |
| `nfua_backup/keyring.py` | the password in the keyring (secret-tool) |
| `nfua_backup/restore.py` | restore with conflicts, settings parts |
| `nfua_backup/runner.py` | one run: lock, waits, state file, notification, target |
| `nfua_backup/drives.py` | mounts, UUID / label, drive found again, free space, hard-link test |
| `nfua_backup/schedule.py`, `conditions.py`, `notify.py`, `apply.py`, `listing.py`, `safety.py` | timer, waits, notifications, checked `--set`, JSON, gate + fence |
| `nfua_backup/ui/` | the window (`app.py`, `look.py`) |
| `assets/slots.json` | icon slot `backup.app` |
| `install.py` | launcher, menu entry, icon; `--status`, `--undo` (switches a schedule off first) |
| `tests/all.sh` | every test through the harness (`ONLY=engine,restic,dark,light,install,quick`) |
