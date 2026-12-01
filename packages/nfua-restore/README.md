# Restore points (`nfua-restore`)

NFUA OS program, NFUA-native from the start (2026-11-20). Python 3 + PyQt6 on `nfua_common`; the root helper is
standard library + gi only. On demand: no hotkey, not resident. One sign-in check (`--after-sign-in`) shows the
result of a restore once and exits at once otherwise. Work happens in `<apps>/nfua-restore-dev` (branch `dev`);
this folder only gets fast-forwards from the coordinator. Brief: `<apps>/notes/briefs/nfua-restore.md`.

Restore points of the **system part** of the computer (everything but personal folders), made by hand and
automatically before installs, updates and driver changes. Restoring is one click plus a restart; it never
touches personal files, and it can always be undone.

Look: the windows follow the shell's dark / light mode live: every tinted icon (points, programs, the shield on
Create / Delete / Finish, Undo) is drawn again in the new text colour at the switch (`Icons.put` / `retint`), and
red warning words use a red that stays readable on the dialog (`WARN_TEXT`: #ff6b5b dark, #c42b1c light; the
library's `critical` stays for the warning icon and the box line).

## Use

```
nfua-restore                              the System Restore wizard (window)
nfua-restore --wizard | --create-dialog | --configure-dialog | --result-dialog
nfua-restore --after-sign-in              shows a restore's result once (autostart; quiet otherwise)
nfua-restore --list [--json]              restore points, newest first
nfua-restore --status [--json]            protection, engine, space, scheduled restore, last result, helper
nfua-restore --scan ID [--json]           affected programs: what a restore to ID removes, puts back, changes
nfua-restore --plan create | restore ID | delete ID... | configure KEY=VALUE...   dry run (JSON)
nfua-restore --result [--json]            the last restore's result
nfua-restore --create DESCRIPTION         make a point now (password)
nfua-restore --create --type driver|install|update|settings|manual --reason TEXT
                                          for other programs (--description = --reason): always one JSON line
                                          {"ok": true, "id": ...} or {"ok": false, "error": KIND, "message": ...}
                                          on stdout; progress on stderr
nfua-restore --restore ID [--yes]         restore at the next start (password); then restart
nfua-restore --cancel-restore             forget a scheduled restore that has not started
nfua-restore --delete ID... [--yes]       delete points (password; pinned ones too: full control)
nfua-restore --pin ID | --unpin ID        a pinned point is never removed to make room
nfua-restore --configure KEY=VALUE...     enabled, keep_count, max_percent, floor_gb, schedule (none|daily|weekly),
                                          auto_before_changes, rate_minutes, extra_excludes (a:b)
```
The Create window runs one Create at a time (Create stays greyed while one runs, even after typing); Cancel or
closing its progress window (X, Esc) sends the helper's Cancel (the half-made point is removed).
Exit codes: 0 done, 1 failed, 2 usage, 4 refused (Claude session, no permission, helper missing, busy,
protection off). Other programs find Restore points by `nfua-restore` on PATH and `--status --json` `"enabled"`
(also `used_bytes`, `limit_bytes`, `last_point`). `--list --json` = `{"protection", "enabled", "points": [{id,
time (epoch), created, description, type, pinned, ...}]}`, newest first. From a Claude session only the reading words and `--plan` work (`gate.py`); the root helper
checks the caller's whole process tree as well.

**When the desktop does not start**: the boot menu entry **"NFUA OS: restore points"** (optional on this PC:
`install.py --grub-entry`; shipped in the distro package) starts the system into `nfua-restore-console.target`:
a text screen on the first console that lists the points, schedules one with a typed "yes" (then restarts; the
boot step makes the undo point and restores), cancels a scheduled restore, starts the desktop, restarts or powers
off. It never restores under a running system and never offers a shell. The same from any console:
```
sudo /usr/local/libexec/nfua-restore/nfua-restore-helper --list
sudo /usr/local/libexec/nfua-restore/nfua-restore-helper --restore ID     then: sudo reboot
```
(NFUA OS package: `/usr/libexec/nfua/nfua-restore/nfua-restore-helper`; the messages name the right one.)
The kernel parameter `nfua-restore.skip` (edit the boot entry with `e` in GRUB) leaves a scheduled restore alone
for one start.

## Design

### Engine (why rsync + hard links on ext4, snapshots on btrfs)
- **ext4 (this PC, most users): rsync with hard links** (`RsyncEngine`), the same idea as Timeshift's rsync mode.
  A point is a copy of the system tree in `/var/lib/nfua-restore/snapshots/<id>/root` (root only, 0700: it holds
  `/etc/shadow`). The first point is a full copy (~37 GB here); every later one hard-links each file that did not
  change since the newest point (`--link-dest`), so it only stores changed files. rsync is already installed: no
  new package. `-aHAXx --numeric-ids --modify-window=-1`: owners, modes, hard links, ACLs, extended attributes
  (file capabilities), never another file system, and nanosecond times so a file changed within the same second
  is never taken for unchanged.
- **Why not Timeshift as the backend**: it would add a package (and its GTK app) for the same rsync + hard links
  idea, and its rsync restore runs under the running desktop. Restore points need their own record (type,
  description, pinned, the package list), their own apt hook labels, the "kept on restore" list (below), the
  polkit helper and a restore that runs at the start before the desktop. The engine is ~700 lines and fully
  tested on fake roots.
- **btrfs root with an `@` subvolume** (the distro default): `BtrfsEngine`, read-only snapshots of `@` (instant,
  no space until files change). Tested with stand-in `btrfs` / `mount` only: **not yet run on a real btrfs
  volume**. The layout agreed with the distro image (nfua-iso README section 8, 2026-11-20):

  | Subvolume | Mounted at | In restore points |
  |---|---|---|
  | `@` | `/` (holds `/boot`, `/var/lib/dpkg`, `/var/cache/debconf`) | yes: the system part |
  | `@home` | `/home` | never |
  | `@log` | `/var/log` | no: logs survive a restore |
  | `@restore` | `/var/lib/nfua-restore/snapshots` | holds them (outside `@`, the same path as on ext4) |
  | `@swap` | `/swap` (only with a swap file; default zram) | no |

  No `@cache` (debconf's database must roll back with dpkg). fstab and GRUB use `subvol=@` by name (a root
  mounted by `subvolid=` is refused). A point is `btrfs subvolume snapshot -r / /var/lib/nfua-restore/snapshots/<id>`
  without touching the top-level volume. A restore (at the next start) mounts the top level (subvolid=5) at
  `/run/nfua-restore/top` (root only), moves the current `@` into `@restore` as the read-only **Undo** point
  (listed and pruned like every point; nothing piles up at the top level), makes a writable snapshot of the
  chosen point the new `@`, carries the kept paths over (the restore index and results, the restore system,
  `grubenv` and the GRUB module folders) and moves **nested subvolumes** (container engines, machines: not part
  of any btrfs snapshot) from the old `@` into the new one, so their data is kept. Each point records its nested
  subvolumes and `--scan` names them. No GRUB change is needed. Systems without `@restore` keep the points in the
  top-level folder `@nfua-restore`.
- **If a step after the swap fails** (carrying a kept path over, moving a nested subvolume, writing the new
  index), the swap is undone at once: nested subvolumes go back, the half-built `@` is moved aside and deleted,
  the old `@` is renamed back. Only then does the result say "nothing was changed" (no extra restart). If putting
  it back fails too, the result says the system **was** changed, the old system is kept as a pinned Undo point
  listed in the system that starts next, and the message names `sudo nfua-restore-helper --restore <undo id>`.
- **`/home` must be apart from `@`**: its own mount (any file system, also through a link such as
  `/home -> var/home`) or a nested subvolume. When `/home` is a plain folder inside `@`, a snapshot would hold
  the personal files and a restore would roll them back, so making a point, scheduling a restore and the boot
  step are all refused with that reason (`--status` shows it in `engine_why`); the fix is an `@home` subvolume
  mounted at `/home`. (The rsync engine always leaves `/home` out.)
- The engine is chosen from `/proc/self/mountinfo` (`engine.detect`).

### What a point holds
Everything on the root file system except (`excludes.LEFT_OUT`): `/home/*`, `/root/.cache`, the virtual and
temporary folders (`/dev /proc /sys /run /tmp /var/tmp`), `/mnt /media`, swap files (also any file swap from
`/proc/swaps`), `/var/log` (kept, so you can see what happened), crash reports, downloaded `.deb` files, apt's
package lists, the points themselves, App Installer's own undo store, container data, the snap / Flatpak caches,
`/boot/efi`, plus the user's `extra_excludes`. rsync never deletes an excluded path on the receiving side, so
a left-out path is also never changed by a restore.

**Kept as it is now on a restore** (`excludes.KEPT_ON_RESTORE`): the restore system itself (helper, settings,
D-Bus / polkit files, units, apt hook: so a restore to an old point can always be undone) and the boot loader
parts that must match the EFI system partition, which a restore never changes (`/boot/grub/grubenv`, the GRUB
module folders). Kernels, initrds and `grub.cfg` come back together with `/lib/modules` and the package
database, so they always match each other.

Readable by every user, next to each point: `points/<id>/point.json` (id, time, description, type, pinned,
engine, kernels, rsync stats) and `packages.tsv` (installed packages from the point's dpkg status). "Scan for
affected programs" compares that with today's dpkg status.

### Restore at the next start
1. The wizard (or `--restore`) asks the helper (`Restore`, password every time). It checks the point and writes
   `pending.json`; nothing else changes. The user restarts (Restart now / later).
2. `nfua-restore-boot.service` runs early at the start (after the local file systems, before `sysinit.target`,
   so before the desktop and most services) only when `pending.json` or `running.json` exists. It moves
   `pending.json` to `running.json` (attempt n), makes an **undo point** (type Undo) of the current system,
   applies the point (`rsync --delete` with the left-out and kept rules), writes `last-result.json`, and restarts
   once more so the computer starts from the restored system. Progress goes to the console and the boot splash.
3. If applying fails, the undo point is applied back at once: "did not complete; nothing was changed". If that
   fails too, the message names the console command. A restore interrupted by a power cut runs again at the next
   start (rsync is repeatable; the undo point of the first attempt is reused); after two attempts it gives up.
   A damaged point (missing `/etc`, `/usr/bin` or the dpkg status) is never applied.
4. At sign-in `nfua-restore --after-sign-in` shows "System Restore completed successfully" (with **Undo this
   restore**) or the failure, once per restore. With a result to show, it first waits for the X display
   (`nfua_common.x11.require_display`, up to 8 s, `NFUA_DISPLAY_WAIT`; library 0.2.38): when X never answers
   it exits 75 (EX_TEMPFAIL) with one line instead of Qt's abort and core dump, and the result stays unseen
   for the next sign-in. With nothing new it ends at once and never waits. The autostart entry starts it only
   once, so after a 75 it starts itself again (`nfua_restore/displayretry.py`, the taskbar launcher's rule):
   one line, a pause of `NFUA_RESTORE_DISPLAY_PAUSE` seconds (default 2), then the same command line again in
   the same process (exec: same pid; the new start checks "nothing new" first, so a result shown meanwhile
   ends it at once), at most `NFUA_RESTORE_DISPLAY_TRIES` times in a row (default 5, 0 = never), then exit 75
   with `... giving up` on stderr and in `~/.cache/nfua/restore/after-sign-in.log`; the result stays unseen.
   Other exits are never retried; windows someone opens (`--wizard` ...) wait once. No change to the
   autostart entry.

### Automatic points
- **apt** (`/etc/apt/apt.conf.d/80nfua-restore`): `DPkg::Pre-Install-Pkgs` with protocol version 3 runs
  `nfua-restore-helper --apt-hook` once per apt run, before dpkg changes anything. It reads the package actions:
  type Driver for NVIDIA / kernel / firmware / mesa packages, Update when everything is an upgrade, else
  Install; the description names the packages. It never fails apt. Callers may label the point through apt-get's
  environment: `NFUA_RESTORE_TYPE` (Install, Update, Driver, Settings), `NFUA_RESTORE_DESCRIPTION`,
  `NFUA_RESTORE_SKIP=1` (the caller made its own point). App Installer and the Settings Update page use apt, so
  they are covered by this hook; the labels only make the description nicer.
- **Other root helpers** (Device Manager's driver changes): `nfua-restore-helper --auto-point TYPE DESCRIPTION`.
- **Scheduled**: `nfua-restore-scheduled.timer` (daily / weekly, idle I/O, skipped while Game Mode is on), shipped
  disabled; Configure writes its drop-in and enables it. Game Mode counts only for the user of the active
  session on seat0 (`loginctl`; no seat = no skip). Root reads that user's
  `/run/user/<uid>/nfua/gamemode/state.json` step by step with `O_NOFOLLOW` (no symlink anywhere below
  `/run/user/<uid>`), the file with `O_NONBLOCK`; it must be a regular file owned by that uid, at most 4096 bytes.
- Every automatic point is skipped while protection or "before changes" is off, while another job runs (never
  waited for), and when an automatic point was made in the last `rate_minutes` (30).

### Space
- A new point is refused when free space is under the **floor** = max(`floor_gb` 15 GB, 2 % of the disk) + 1 GB;
  the oldest unpinned **automatic** points are pruned first to make room (manual ones never for this).
- While rsync copies, a watchdog stops it the moment free space reaches the floor and removes the half-made
  point: the disk is never filled.
- After each point: at most `keep_count` (10) points and at most `max_percent` (10 %) of the disk (measured with
  `du`, hard links once). Pruned in order: oldest unpinned automatic, then oldest unpinned manual; the new
  point and pinned points stay.
- Points are built under `.partial-<id>` and renamed into place; deletes rename to `.deleting-<id>` first; both
  leftovers of a crash are removed at the next job, and a lost index entry is rebuilt from the copy.

### Root helper `io.github.nfuaos.Restore1`
Bus-activated as root, exits after 60 s idle, a root-owned copy in `/usr/local/libexec/nfua-restore` (root never
runs code from a home folder). Methods `GetInfo`, `Create`, `Delete`, `Pin`, `Restore`, `CancelRestore`,
`Configure`, `Cancel`; signal `Progress(token, phase, percent, text)`. Before polkit: the Claude process-tree
gate and the request checks (`names.check_*`). Polkit actions: `io.github.nfuaos.restore.create`
(auth_admin_keep), `.restore` (auth_admin, every time), `.delete` (auth_admin_keep), `.configure`
(auth_admin_keep). One job at a time (`job.lock`, shared with the apt hook, the timer and the boot step); the
helper's job slot (Create, Delete, Restore) is taken only after polkit's yes, so a caller who leaves the
password question open (up to 10 minutes) locks nobody out; a running job answers Busy before polkit is
asked, and Cancel also works while the question is open (the Create then never starts).
At most 16 requests are worked at once (H5, 2026-11-27): one more is answered `Busy` at once, without a
thread, so a flood of calls cannot pile up threads in the root helper. The Claude gate walks at most 128
parent processes; a deeper chain is refused (fail closed), as is one it cannot read.
Every call is logged in `/var/lib/nfua-restore/changes.log`.

### Settings
`/etc/nfua-restore/restore.json` (written only by the helper's Configure). **System protection is OFF by
default**: the first point is a full copy, so the user turns it on (System Protection > Configure).

## Install (the user's)
```
python3 install.py                     user part: launcher, menu entries, icon, sign-in result check
python3 install.py --helper --dry-run  the system part: what it would write
python3 install.py --helper            the system part (sudo once)
python3 install.py --grub-entry       optional: the boot menu entry "NFUA OS: restore points" (update-grub)
python3 install.py --status
python3 install.py --undo [--purge]    back (also the boot entry); the points are kept unless --purge
```
Run every mode as **yourself, never with sudo** (it refuses as root; only `--status` reads as root): the
installer asks sudo for its own system part and keeps its record of what it installed in your
`~/.local/share/nfua-restore/install-root.json`. `--undo` removes the system part only when that record
exists (a helper installed some other way is left alone, with the way to take it over: `--helper` once as
yourself). `--status` shows the record as `current`, `stale` (installed files differ from it) or `missing`.
Desktop launcher for the system part: `<apps>/root-updates/nfua-restore-helper.sh`.

## Package (NFUA OS, M3)
`install.py --system --destdir DIR` stages the package `nfua-restore` (architecture all) under DIR and nothing else
(no home folder, no sudo, no systemctl, no update-grub, no bus reload; allowed as root, before the root refusal,
for the package build; `packaging/package.toml` has the control fields). The user install's `--helper` set in the
package's places:

| what | where |
|---|---|
| the window's code, command, menu entries, icons | `/usr/lib/nfua/nfua-restore/` (no tests, docs, installer, `system/`, `service/`), `/usr/bin/nfua-restore`, `nfua-restore.desktop` + the hidden `nfua-restore-create.desktop`, hicolor |
| the sign-in result check | `/etc/xdg/xdg-nfua/autostart/nfua-restore-result.desktop` (the NFUA session, `OnlyShowIn=XFCE;`) |
| the root helper | `/usr/libexec/nfua/nfua-restore/nfua-restore-helper` + its stdlib `nfua_restore/` modules (byte for byte) + `nfua-restore-apt-hook` (naming the packaged helper) |
| the units | `/usr/lib/systemd/system/nfua-restore-{boot,scheduled,console}.service`, `-scheduled.timer`, `-console.target` (ExecStart = the packaged helper), **none enabled** |
| conffiles | `/etc/apt/apt.conf.d/80nfua-restore` (does nothing while protection is off), `/etc/grub.d/45_nfua-restore` (the boot menu entry; its helper check is the packaged one, update-grub picks it up) |
| bus + polkit | `/usr/share/dbus-1/system-services/io.github.nfuaos.Restore1.service`, `/usr/share/dbus-1/system.d/` (not the admin's `/etc/dbus-1`), `/usr/share/polkit-1/actions/` |

System protection stays OFF (no `/etc/nfua-restore/restore.json`; the helper writes it at Configure). The boot step
ships disabled and is **enabled by the helper at the first scheduled restore** (`boot.ensure_boot_step`: only the
package's unit, only when it is not enabled yet; a failed enable schedules nothing), so a restore always runs at
the next start; the scheduled-point timer is Configure's, as on this PC. A restore keeps the restore system in
both layouts (`/usr/libexec/nfua/nfua-restore`, `/usr/lib/systemd/system/nfua-restore-*`, the packaged bus policy
added to `excludes.KEPT_ON_RESTORE`); the helper path in messages follows where the code was loaded from
(`names.libexec_for`). `install.py --helper` / `--grub-entry` refuse (exit 2, nothing written) where the package's
helper is installed (dpkg owns it), `--undo` (also `--purge`) leaves the package's system part and the points
alone. Everywhere else (this PC) the user install, `--helper`, `--grub-entry`, `--status` and `--undo` are unchanged
(checked against the last commit before the package mode in a throwaway HOME + fake root:
`tests/system_stage_test.py`, `tests/data/user-install-b9f1fc9.json`); only the three helper modules this wave
changed (`boot`, `excludes`, `names`) differ in content, so this PC's installed helper reads "older" until
`install.py --helper`.

## Tests: `bash tests/all.sh` (or `nfua-shell --test restore --tree <apps>/nfua-restore-dev`)
Fake root trees in each test's own folder (the engine refuses a root without `standin/`, and the real system
as a normal user); the real rsync through a wrapper that refuses paths outside the test folder; stand-in
`btrfs`, `mount`, `systemctl`, `plymouth`, `loginctl`; the root helper on a private bus with a stand-in polkit; the
installer into a fake root with a trap `sudo`. Suites: engine (points, hard links, excludes, restore + undo,
failed restore put back, interrupted restore, skip option, space floor + watchdog, Cancel, leftovers, pruning,
delete, guards, btrfs in both layouts with a nested subvolume, apt hook, scheduled, the console, the GRUB entry
script with a stand-in GRUB library), policy (every `allow_*` value in the polkit file is one polkit knows,
every action has all three and is one the helper asks for, the restore asks for the password every time), bus, cli, install, ui (dark + light, 2x, pictures in
`~/.cache/nfua-restore-test/shots`), place, displaywait (`--after-sign-in` on a display that never answers:
exit 75 + one line, no core, the result stays unseen; nothing new = no wait; a normal start on a hidden screen), displayretry (after a 75 `--after-sign-in` starts itself again, bounded: a stand-in 75 / 75 / on, always 75, other codes; the real start: 3 starts, give-up line, result unseen, a result seen in the pause ends it, `--wizard` waits once). The last step checks the real restore folders are unchanged.

Not run for real (a Claude session never does): the real polkit prompt, bus activation, a real point of this
PC, a real boot-time restore, a real btrfs volume, the real apt hook inside apt, update-grub with the entry and
booting into the console (to be tried in QEMU with the distro image).
