# nfua-diskmgmt: Disk Management

Python 3 + PyQt6 on `nfua_common`. Local git repo, never pushed. Not resident, no hotkey, no
autostart. Follows the shell-wide dark / light mode (`apps` key) live.

```
nfua-diskmgmt                   open the window, or raise the open one
nfua-diskmgmt --properties X    Properties of disk / volume X (Disk 0, sdb, /dev/sdb1, a label,
                                G:, a UUID, a mount point); exit 1 when nothing matches
nfua-diskmgmt --list [--json]   disks and volumes, read-only, no window
nfua-diskmgmt --status          JSON (also when not running): counts, theme, pid
nfua-diskmgmt --plan ACTION X [key=value ...] [--json]
                                dry run (tier, warnings, udisks calls, before / after); exit 1 refused
nfua-diskmgmt --embed-into SLOT --embed-top TOP
                                inside Computer Management (compmgmt.msc, Storage): no single-
                                instance lock or socket, no window state saved; tiers and the
                                Claude gate stay in force (nfua_common embed)
nfua-diskmgmt --do refresh      read again in the open window
nfua-diskmgmt --quit
```
Exit codes 0 done, 1 refused / failed, 2 usage.

## What it shows
MMC frame: File / Action / View / Help, toolbar, two panes (default volume list on top,
graphical view below; View > Top / Bottom: Disk List, Volume List, Graphical View, Hidden;
saved in `~/.config/nfua/diskmgmt/state.json`), legend. One selection shared by every view.

- Volume list: Volume, Layout, Type, File System, Status, Capacity, Free Space, % Free.
  Names use the Explorer's drive letters (read from the Explorer's `config.json` in `~/.config/nfua/explorer`, else its old folder,
  never written): `kubuntu_nvme (C:)`, `Torrent (G:)`; unlettered unlabelled partitions are
  `(Disk 3 partition 3)`, the classic way. Status flags: System + Boot on `/`, Page File on the
  volume holding the active swap file / a swap partition, Active (MBR boot flag), then the
  partition kind (EFI System / Basic Data / Linux / Recovery / Primary / Logical Drive).
  Microsoft reserved partitions and MBR extended containers are not rows (hidden).
- Graphical view: Disk N / Basic / size / Online headers, boxes with the dark-blue (primary) or
  black (unallocated) band, minimum box width, hatched selection, a padlock on protected
  volumes and disks. Gaps under 2 MiB (alignment, GPT backup) are not shown.
- Properties: volume (General with the usage pie, Tools with Check / Optimize greyed and the
  honest reason, Hardware with every disk, Details with UUIDs / partition type / protection)
  and disk (General, Volumes, Health = SMART, Details).
- SMART: read-only from `udisksctl dump` (udisks' cached ATA / NVMe SMART), no root.
- SMART that cannot be true (since 2026-11-26): some drives and many USB adapters pass on
  impossible values; then the Health page and the Device status say "this drive's health data
  looks unreliable" (health `Unreliable`, the reasons under "Cannot be true", the drive's own
  verdict under "The drive itself says") instead of a green or red verdict. Only impossible
  values count: temperature at or below 0 °C or above 100 °C (0 K = udisks does not know it:
  not judged), negative power-on time or more hours than since 1995, more bad sectors than the
  drive has, more than 30 failing ATA attributes, 0 power cycles with power-on hours, NVMe
  percentage used over 255 or more data written than a million times the drive's size. Power
  cycles / percentage used / data written come from udisks' read-only `SmartGetAttributes`
  call (Gio, system bus, no root, never a prompt; tests: `$NFUA_DISKMGMT_SMART_ATTRS`, the
  harness never opens the real bus). Not used: the ATA total-LBAs-written value udisks gives:
  its unit differs per drive and udisks misreads it even on healthy drives (this PC's four SATA
  drives show exabytes). `disks.implausible()`; `counts()` has `smart_unreliable` and
  `smart_failing` leaves unreliable drives out. No smartctl anywhere (it is a trap in tests).

## What it may change: the classic full list, in three tiers (since 2026-11-16)
Every change goes **udisks2 over D-Bus** (`udisks.py`, Gio), the polkit administrator prompt
on each call (`auth.no_user_interaction` false); never sudo / pkexec / parted / mkfs. Each one:
its dialog → **plan on a fresh reading** (`actions.make_plan`: tier, what is on it, the
exact udisks calls = dry run, before / after map) → the tier's confirmation → the calls in a
worker (`actions.execute` reads again and refuses if anything changed) → re-read.
Every change, cancel and refusal goes to `~/.config/nfua/diskmgmt/changes.log`
(time, result, tier, action, subject, before, after, detail).

| Action | udisks calls |
|---|---|
| Mount / Unmount | `Filesystem.Mount` / `Unmount` |
| Format | [Unmount] `Block.Format(fs, {label, update-partition-type, erase=zero unless quick, take-ownership})` [Mount] |
| Delete Volume | [Unmount] `Partition.Delete` |
| Extend | [Unmount if offline-only] `Partition.Resize` then `Filesystem.Resize(0)` [Mount] |
| Shrink | [Unmount] `Filesystem.Resize(new)` then `Partition.Resize(new)` [Mount]; the four classic numbers, minimum from `resize2fs -P` / `ntfsresize --info --no-action` when readable, else used + 10 % (says so) |
| New Simple Volume (wizard) | `PartitionTable.CreatePartitionAndFormat` (+ fstab path) |
| Change Drive Letter and Paths | mount folders = fstab via `Block.Add/RemoveConfigurationItem`; letters through the Explorer (below) |
| Mark Partition as Active (MBR primary) | `Partition.SetFlags(0x80)` (others 0) |
| Initialize Disk (GPT / MBR) | `Block.Format("gpt"/"dos")` on an empty disk |
| Convert to GPT / MBR | [Unmount all] `Block.Format("gpt"/"dos")`: a disk with volumes is tier B |
| Offline (removable only) | [Unmount all] `Drive.PowerOff` |
| Volume label (Properties, Apply) | [Unmount for NTFS / FAT / exFAT] `Filesystem.SetLabel` [Mount] |
| Spanned / Striped / Mirrored / RAID-5 / Dynamic / VHD | greyed: not on this PC |

### Tiers (disks.py `Layout._protect`, actions.py `available` / `tier_of`); rules only add
- **A, refused** (greyed, the classic wording, e.g. "You cannot delete the system partition"): a
  volume mounted at a system place (`/`, `/boot`, `/boot/efi`, `/home`, ...), an active swap
  partition or the volume holding the swap file, LVM / RAID / ZFS members, and the **partition
  table** of a disk holding any of them (delete / extend / shrink / active / new / initialize /
  convert / offline). On this PC: Disk 0 (the system disk) and its two volumes, nothing else.
- **B, red dialog**: every volume of a disk with an EFI System Partition that is not the running
  one (e.g. a Linux clone, another operating system's install), any volume holding a kept folder (none built in;
  `~/.config/nfua/diskmgmt/keep.json` `{"folders": [...], "notes": {folder: sentence}}`), disks in `protected.json`, Convert of a disk with
  volumes, Unmount of a B volume. The dialog: what is on it (installed system, the kept folder
  with its size and big copies by name plus the user's note for it, Steam library, the restart-to-system
  shortcut (only with `boot.json` `{"restart_script": "~/.local/bin/…"}`: its `target) name="…"; partuuid="…"` lines) and firmware entry that stop working, the data size), before / after, the udisks calls,
  then **type the label** (unlabelled: "Disk 3 partition 3"; disk-level: the disk model). The
  button counts down 5 s (`NFUA_DISKMGMT_CONFIRM_DELAY`), works only with the exact text,
  **Cancel is the default** and Enter in the field does nothing.
- **C, the usual question** (Yes / No, No default; Show Details = the dry run): data volumes. A
  mounted volume is unmounted first, with its own question naming the programs that have files
  open there.
- Mount is always C (it only adds).

### Drive letters (letters.py): the Explorer owns them
Read: the Explorer's `--letters --json` (its command or `run.py`, found through `nfua_common.apps`) (`{"drives": [{letter, key, label, mount, dev, network,
mounted, kind, configured}], "free": [...]}`), asked in a worker when the paths dialog opens; when it
fails or lacks a key, the letter part stays greyed ("does not answer for drive letters yet").
Write: `run.py --set-letter /dev/xxx LETTER|none` (the device as target, so labels cannot be
ambiguous; `none` = Remove). No udisks call and no password: a letter is a display name.
Tier C with the question "Programs that remember files by their drive letter may not find them" when a
letter is changed or removed (none when one is added); C: is refused (A); ESPs get none. The
dialogs say that a letter follows the label (key), or the UUID when the volume has no label.
Refusals in plain words ("Drive letter H: is already taken..."); the plan is made again just
before the call. Logged in changes.log like every change; the Claude gate applies.

### A Claude session never changes a disk
`udisks.gate()`: no real change when this process **or any parent** has a CLAUDE* variable, with
`$NFUA_DISKMGMT_READONLY`, or inside the test harness (there the real system bus is not even
opened). The window then shows the gate's text with the dry run instead of a confirmation. The
command line has no change command: `--plan ACTION X [key=value ...] [--json]` is the dry run.

## Windows drives: Fast Startup, Check and Repair, NTFS driver (dual boot, 2026-11-19)

**State** (`ntfs.py`, reader in `service/dmservice.py`): for every NTFS volume the window knows what
Windows left on it. Unmounted: the root helper `io.github.nfuaos.DiskMgmt1` (`ProbeNtfs`, polkit
`io.github.nfuaos.diskmgmt.read`, no prompt for the active user) opens the device O_RDONLY and reads
a few KB: hiberfil.sys's header in the root folder (`hibr`/`HIBR`/`RSTR` = hibernated / Fast
Startup), the two `$LogFile` restart pages (journal not clean = Windows' cache not written),
`$Volume`'s dirty bit. Mounted: `<mount>/hiberfil.sys` and ro / rw from mountinfo, no root.
States: `hibernated`, `unclean` (both: open READ-ONLY), `dirty` (mounts normally, Check and Repair
offered), `clean`, `mounted`, `unknown` (no helper: everything as before).

**Mount** of a hibernated / unclean volume = udisks `Mount(fstype=ntfs, options=ro)` (ntfs-3g mounts
those read-only reliably), fallback `Mount(options=ro)` (ntfs3); never read-write. A plain Mount that
fails with a Windows-owns-it error (hibernated / unclean / Windows cache) is retried read-only. Then the
message "Windows didn't fully shut down (Fast Startup). Opened read-only ..." with the button "How to
turn Fast Startup off" (Shift + Shut down once; Power Options > fast startup off; powercfg /h off).
Status column: "Windows hibernated, read-only", "Windows not shut down, read-only", "Needs check".

**Check and Repair...** (volume menu, NTFS only) = udisks `Filesystem.Repair` (ntfsfix, polkit by
udisks): unmount first / mount again when it was mounted; refused while Windows is hibernated; the
unclean-journal case carries a warning (a repair throws Windows' cached changes away); tier B volumes
(another system's Windows) get the red typed confirmation.

**Action > NTFS Driver...**: ntfs3 (default, udisks' built-in order) or ntfs-3g, written by the helper
(`SetNtfsDriver`, polkit `io.github.nfuaos.diskmgmt.ntfs-driver`, password kept 5 min) as
`[defaults] ntfs_drivers=ntfs,ntfs3` in `/etc/udisks2/mount_options.conf` (our small file; removed again
for ntfs3; a user's own file is edited with a backup in `/var/lib/nfua-diskmgmt/backups`). Mounted
volumes keep their driver until mounted again. A CLAUDE* caller is refused by the helper itself: it walks
the caller's parents in /proc (environ + stat) and fails closed, so a caller whose tree cannot be read
(it exited, was reparented mid-walk, /proc unreadable, a torn stat line, a tree deeper than 128
levels) is refused as well.

**Helper limits (2026-11-27)**: the reader refuses an NTFS index block size that is not a power of 2
from 512 to 65536 bytes (state unknown) and counts the zeros of sparse runs toward its 32 MiB read cap,
so a crafted volume (an image on a loop device, no password needed) cannot make the root helper build
gigabytes of zeros. At most 16 calls are worked on at once; the next get `...Error.Busy` ("busy, try
again in a moment") at once. SetNtfsDriver runs one at a time (the base check, the backup and the write
as one step: two windows at once get one change and one "changed since it was read"), and every
backup is a new file (`mount_options.conf.<time>`, then `<time>-001`, ...; created exclusively, never
through a link).

**The Explorer's hook**: `nfua-diskmgmt --ntfs-state DRIVE --json` (read-only) gives `state`,
`read_only`, `message`, `link`, `how_to`, `repair` and `mount_options` (the udisks Mount options in
order). `--ntfs-driver [--json]` shows the driver.

**Install the helper** (root part, the user runs it): `python3 install_helper.py` (= `install.py
--helper`; `--dry-run`, `--status`, `--undo`). Files: `/usr/local/libexec/nfua-diskmgmt/nfua-diskmgmt-service`,
`/usr/share/dbus-1/system-services/io.github.nfuaos.DiskMgmt1.service`,
`/etc/dbus-1/system.d/io.github.nfuaos.DiskMgmt1.conf`, `/usr/share/polkit-1/actions/io.github.nfuaos.diskmgmt.policy`.
Installing changes no mount and no setting. Without it nothing changes on this PC.
Run it **as your own user, never under sudo**: it asks for the sudo password itself for each system file and keeps
its install record in your home (`~/.local/share/nfua-diskmgmt/install-root.json`). Every mode refuses to run as
root (exit 1, nothing changed): under sudo it used to read root's home, find no record, leave every file alone and
still print "Done". A system file that exists without that record stops the install before anything is written
(exit 1, "NOT installed", the file named; `--dry-run` says the same), never a partial helper or a silent "Done".
`--undo` removes only the four files above (fixed in install_helper.py) that the record lists, each as
`sudo rm -f -- PATH`; any other path in the record (it is in your home, so anything running as you could edit it)
is named as ignored and never handed to sudo. The copy of `/var/lib/nfua-diskmgmt` it keeps goes into a NEW
private folder (`~/.local/share/nfua-diskmgmt/removed-state-<time>-<random>`, mode 700, made by you): root only
reads (`sudo tar --create` to a pipe), you unpack it; no root cp or chown into your home. A state folder that
cannot be copied completely (e.g. a link pointing out of it) stays where it is and the undo exits 1.

**Tests**: `tests/test_ntfs.py` (reader on synthetic images from `tests/ntfsimage.py`, driver rules, the
real helper code on the private bus with a fake root and images as devices, mounts, fallbacks, repair,
driver, CLI, install in a fake root (also: every mode refused as root in a private user namespace, a
foreign system file stops the install, a tampered record and links planted at the copy's names change nothing
outside the helper's own files), the helper's limits (crafted index block sizes, a 4 GiB sparse index block
read in a child with 1 GiB of memory, five SetNtfsDriver calls at once, backups in one second, 20 calls at once
against the 16 slots, the 128-level walk boundary), a real-state check of this PC's NTFS mounts / mount_options.conf /
helper files before and after) and `tests/ntfs_gui_test.py` (status words, menus, the messages and their
buttons, the driver dialog; pictures). ntfs-3g / ntfsfix / ntfsinfo / ntfscat / mount.ntfs are traps.

## USB Image Writer (2026-11-20, M1)

`nfua-usbwriter [IMAGE] [--to DISK]` (= `nfua-diskmgmt --write-image ...`; one window per user, a
second start hands its image over). Writes a hybrid ISO or a disk image (`.iso .img .raw .bin`,
also packed `.xz .gz .bz2 .zst`, unpacked while writing) to a USB drive.

- **Entry points**: menu entry "USB Image Writer" (`nfua-usbwriter.desktop`, Start menu / search);
  Disk Management right-click on a disk > "Write Image to Drive..." (greyed with the reason on
  every disk that may not be written); the Explorer's right-click on an image: run
  `nfua-usbwriter FILE` (its own chat wires it); This PC drive menu: `nfua-usbwriter --to /dev/sdX`.
  Whether a drive may be written: `nfua-diskmgmt --targets --json` (`ok`, `why`).
- **Image**: kind from its first 64 KiB: hybrid ISO (ISO 9660 + MBR / GPT: an exact copy boots),
  raw disk image, ISO without a USB boot record (refused: needs mode 2), unknown (no table: a note).
  Label (ISO volume id), UEFI (an ESP in the table), SHA-256 of the file on request.
- **Drives**: only removable or USB / SD disks. Refused: the running system's disk (tier A), any
  disk on protected.json, any holding a kept folder (claude-backup...), write-protected, no medium,
  internal disks (so the QVO and 850 EVO clones never show). A stick holding an earlier live image
  (ESP, installed system) may be written: the question names it.
- **Write** (worker): fresh reading + same drive (path, serial, wwn, size) or refused → unmount its
  volumes (udisks Filesystem.Unmount; busy → names the programs, nothing written) →
  **Block.OpenForRestore** (polkit asks the administrator password; the only way to the device is
  this fd: no dd, no sudo / pkexec, no open() of /dev) → copy in 4 MiB chunks, fdatasync every
  64 MiB so the progress follows the drive (speed, time left) → fsync + drop the cache →
  **Block.OpenForBackup**, read the written range back, compare SHA-256 → offer Eject (unmount what
  the desktop mounted again, Drive.PowerOff). udev re-reads the new partition table on close.
- **Question**: red band "Everything on <model> (<size>) will be erased.", the volumes erased, Cancel
  the default; drives over 64 GB need the model typed.
- **Cancel / failure**: Cancel (and closing the window while writing) asks first, "Keep writing" the
  default. A stopped write zeroes the first MiB (a half image must not look bootable) and says
  "The drive is not usable until an image is written to it again or it is formatted". A pulled
  stick ("the drive stopped answering"), an unpacked image bigger than the drive and a verify
  mismatch ("faulty or fake drive") say the same. Every write / refusal goes to changes.log.
- **Claude sessions**: `--image-info IMG [--sha256] [--json]`, `--targets [--json]`,
  `--write IMG --to DISK --dry-run [--json]` only; `--write` without `--dry-run` is a usage error.
  In the window the gate shows the plan instead of the question.

### Mode 2 "Files" (planned, not built)
For ISOs without a USB boot record (e.g. some installer ISOs): udisks `Block.Format('dos'|'gpt')` on
the disk → `PartitionTable.CreatePartitionAndFormat` one FAT32 partition (label from the ISO) →
udisks `Manager.LoopSetup` of the ISO (read-only, no root for the active user) + Mount → copy its
files → Unmount / Loop.Delete. UEFI boots from `/EFI/BOOT/BOOTX64.EFI` if the ISO carries one;
no BIOS boot. Every package needed is installed (dosfstools, exfatprogs, ntfs-3g, udisks 2.10).
A file over 4 GB (FAT32 limit, e.g. a large `install.wim`) needs either splitting it (package
`wimtools`, NOT installed: asks the user first) or exFAT / NTFS, which many UEFI firmwares cannot
boot without an extra loader (not packaged): mode 2 would refuse that case with the reason.

### `--format X` (the Explorer's right-click "Format...")
`nfua-diskmgmt --format VOLUME` (letter, label, device, UUID, mount point; a disk with one volume
counts as that volume) opens only the Format dialog (no main window), then the usual tier question
/ red confirmation, the password prompt and the change; exit 0 when formatted, 1 refused /
cancelled / not a volume. A refused volume (tier A, e.g. the system volume) opens nothing: one
stderr line `nfua-diskmgmt: cannot format <name>: <reason>` and exit 1. To grey the item without
opening anything: `nfua-diskmgmt --plan format X --json` → `allowed` (bool), `tier` (A / B / C,
null when X is no volume), `reason` (the refusal; for B what makes it dangerous; "" for C); exit 0
allowed, 1 refused. From a Claude session the dialog opens but the change is not sent (the gate
shows the dry run), as for every action.

### Clean and Format: a USB stick written with an image (2026-11-20)
Format... on a volume of a REMOVABLE drive (rm / USB / SD) with an image layout (a file system on the
whole drive = hybrid ISO, an ISO / UDF / unknown volume, or partitions covering less than half of it)
works on the WHOLE drive, and the disk row has "Clean and Format..." for every removable drive:
unmount every volume → udisks Block.Format('dos', or 'gpt' above 2 TB) → PartitionTable.
CreatePartitionAndFormat one partition from 1 MiB over the rest (exFAT by default; FAT32 up to
32 GB, NTFS, ext4; label "USB") → Mount. The dialog ("Format USB Drive - <model>") says in a red
band that the whole USB drive (its real size) is erased, lists every partition that goes, and has
Cancel as the default; then the tier question. Tier C, B only when the shell knows something on it
as precious (protected.json, kept folders), A (refused) when the running system, its ESP or swap
sit on it. Internal disks are refused ("removable drives only"); their ISO volumes keep the volume
Format rules. `--plan format X --json` / `--plan wipe DISK --json` answer action "wipe",
`"scope": "whole disk"`, `"whole_disk": true`, the drive, allowed / tier / reason; `--format X` opens
the whole-drive dialog for such a volume.

## Package (NFUA OS M3, 2026-11-28)
`install.py --system --destdir DIR` (contract K1) stages the package `nfua-diskmgmt` (Architecture all;
`packaging/package.toml`): the code in `/usr/lib/nfua/nfua-diskmgmt` (no tests, shots, docs, `system/`, installers),
`/usr/bin/nfua-diskmgmt`, `/usr/bin/nfua-usbwriter` (= `run.py --write-image`), both menu entries, the icon in
every hicolor size (the carried PNGs), and the root helper as a packaged D-Bus service (plan 3.3):
`/usr/libexec/nfua/nfua-diskmgmt-service` (byte copy of `service/dmservice.py`, the same name
`paths.helper_path` gives in both layouts), activation `/usr/share/dbus-1/system-services/io.github.nfuaos.DiskMgmt1.service`
(`Exec=/usr/bin/python3 -I -B /usr/libexec/nfua/nfua-diskmgmt-service`), bus policy in `/usr/share/dbus-1/system.d`,
polkit actions in `/usr/share/polkit-1/actions`. Nothing under `/etc`, nothing enabled; `/var/lib/nfua-diskmgmt`
is made by the helper when it first keeps a backup. Depends: python3, python3-nfua-common, python3-pyqt6,
python3-gi, gir1.2-glib-2.0, udisks2, udev, polkitd; Recommends ntfs-3g, e2fsprogs, dosfstools, exfatprogs,
xdg-utils.
`install_helper.py` (and `install.py --helper`) refuses with exit 2 where the package's helper is installed (the
package manager owns it; `--status` then shows `"packaged"`). This PC (no package) installs, reports and undoes
exactly as before: `tests/system_stage_test.py` compares the user install, `--status`, `--undo` and every
install_helper.py mode in a fake HOME and fake root with the stored result of 84e7737
(`tests/data/user-install-84e7737.json`).

## Rebrand phase 4 (wave 1, 2026-11-20)
- Code: no old folder or library name; own folder from `__file__`, other apps through `nfua_common.apps`.
  `install_helper.py` still READS the old harness variables (W10_HARNESS, WIN10COMMON_*) to refuse real
  root installs inside an older test harness: a safety fallback, kept on purpose.
- Settings: `~/.config/nfua/diskmgmt` (copied once from the old folder by `wire.migrate`); install.py now
  renames the old folder to `<old>.migrated-<date>` (never deleted; `--undo` gives it its name back).
- Runtime names (socket, lock, WM class, cache, logs) were already `nfua-diskmgmt` / `nfua-usbwriter`.
- Wave 2c (2026-11-21): install.py creates no old-name command or hidden .desktop alias any more; an old
  one still there is left alone; `--status` lists a moved-out old name as "retired", not missing.
- Root names: already `io.github.nfuaos.DiskMgmt1` (system D-Bus), `io.github.nfuaos.diskmgmt.policy`
  (polkit), `/var/lib/nfua-diskmgmt`: nothing for wave 3.

## Watching
`udevadm monitor --udev --subsystem-match=block` as a child while the window is open, and a
poll() on `/proc/self/mountinfo` for mount changes; both debounce into one re-read in a worker
thread. No timers.

## Files
`run.py` front end (no Qt) · `app.py` window · `disks.py` model and tiers (no Qt) · `actions.py`
plans, dry run, execute, change log (no Qt) · `udisks.py` D-Bus client and the change gate ·
`dialogs.py` the change dialogs and the tier confirmations · `diskmap.py` graphical view ·
`props.py` Properties · `look.py` colours / sizes · `icons.py` drawn icons · `appicon.py` + `icons/app/` the app icon (the user's set "Apps & Admin Tools Carbon Unified",
picture `admin-diskmgmt`, CC0; exact PNG per size + SVG, `SOURCE.txt` = sha256 + origin; installed byte for byte,
`tests/appicon_test.py`) · `install.py`
(`--undo`, `--status`).

## Tests: `bash tests/all.sh` (514 checks, about 65 s)
Hidden screens / no screen only. Every source is a stand-in (`tests/fixture.py`): this PC's
lsblk JSON, udisks dump, swaps and Explorer letters copied on 2026-11-16, a throwaway tree of
what the volumes hold (sparse files: backups with hard-linked copies, Steam libraries,
a system folder), a copy of a restart-to-system script's target lines, plus a made-up "extra" layout (USB stick, MBR
with logical + swap, LUKS, fstab mount, blank disk, listed disk, DVD). Changes go to
`tests/standin_udisks.py`, a stand-in udisks2 on a **private dbus-daemon** (never the system bus,
never udisksd, no loop device) that edits the stand-in JSON and logs every call with its options;
`polkit.json` makes it deny / dismiss / report busy. Real `mkfs.ext4` / `mkfs.ntfs` / `resize2fs
-P` / `ntfsresize --no-action` / `sfdisk` run only on image files in the throwaway folder, without
root. `tests/traps/` puts udisksctl, lsblk, parted, mkfs*, wipefs, sgdisk, sfdisk, fdisk, dd, sudo,
pkexec, smartctl, mount, umount, fsck ... first on PATH: each logs and fails, and every suite
checks the trap log is empty.
Suites: model 104, actions 147, gui 205, embed 19 (stand-in host on the wire, no-X11 exit), dark / light 23 each, theme file 8, processes 28,
install 10, 2 × 30 quick starts.
Pictures: `shots/diskmgmt-{dark,light}{,-a-system-delete,-c-format-dialog,-c-format-question,
-b-clone-delete,-shrink,-paths,-properties,-disk-health}.png` (200 %).

Environment for stand-ins: `NFUA_DISKMGMT_LSBLK`, `_UDISKSCTL`, `_SWAPS`, `_EXPLORER_CONFIG`,
`_PROTECTED`, `_KEEP`, `_ROOT`, `_RESTART_SCRIPT`, `_FSTAB`, `_CHANGES_LOG`, `_UDISKS_BUS`, `_IMAGES`,
`_PROC`, `_OPEN`, `_MONITOR`, `_MOUNTINFO`, `_SERVER`, `_CONFIRM`, `_CONFIRM_DELAY`, `_DEBOUNCE_MS`,
`_READONLY`, `_EXPLORER` (stand-in `tests/standin/explorer` for the letter interface).

## Names, settings, icons (NFUA phase 2b)
- Command `nfua-diskmgmt`, desktop file / window class / socket `nfua-diskmgmt`. Until the old
  names retire, `install.py` makes the old command a link to the new one and hides the old menu
  entry (both put back by `--undo`). `diskmgmt.msc` is only a Run-box alias, not a keyword.
- Settings in `~/.config/nfua/diskmgmt` (window state, `keep.json`, `boot.json`,
  `protected.json`, `changes.log`): the old folder is copied once at the first start (`wire.migrate`,
  copy, never move). Other apps (the Explorer for drive letters, Disk Cleanup) are found through
  `nfua_common.apps`.
- Volume Properties > General: **Disk Cleanup** beside the pie runs `nfua-cleanup --drive <mount point>`
  (greyed with the reason when it is not installed; no button for a volume without a mount point).
  Tests use the stand-in `NFUA_DISKMGMT_CLEANUP`.
- Icons by slot: `assets/slots.json` (13 slots: app, disk, volume, cdrom, removable, lock,
  drop-down, six toolbar glyphs), all drawn in code today; a slot the user assigns a source to
  shows that picture (`nfua_common.assets`).
