# nfua-import: Import photos and videos

Copies new photos and videos from a phone (Android over MTP, iPhone over AFC), a camera (PTP /
gphoto2) or a memory card into Pictures and Videos, grouped by date, without duplicates.
Python 3 + PyQt6 window, standard library engine, the `gio` command for phones and cameras
(GVfs; no FUSE, no extra packages). Brief: `notes/briefs/nfua-printers-phones.md` part 4,
shared rules `notes/briefs/nfua-new-app.md`. Notes + handoff: `notes/nfua-import.md`.

## Use

| command | what |
|---|---|
| `nfua-import` | the window: one connected device opens at once, several are listed |
| `nfua-import --device URI\|ID\|PATH` (or a bare URI / path) | the window on that device; a running window switches to it |
| `nfua-import --list --json` | connected devices (id, kind, name, locked), what was imported from each before, settings, destinations |
| `nfua-import --plan [--device X] [--all]` | dry run: groups, new items, target folders (JSON) |
| `nfua-import --import [--device X] [--all] [--group N]... [--delete\|--keep] --yes` | import without the window (JSON result) |
| `nfua-import --forget ID --yes` | forget what was imported from a device |
| `--status`, `--get K`, `--set K=V`, `--keys`, `--quit`, `--version` | the usual hooks |

Device ids are stable across plug-ins and renames: `mtp:<vendor_model_serial>`,
`afc:<UDID>`, `gphoto2:<model>`, `uuid:<filesystem uuid>` (cards), `path:<folder>`.

From a Claude session (any `CLAUDE*` variable) importing, deleting and forgetting are refused
and the window keeps option changes to itself (not saved); `--list`, `--plan` and the window
(look and plan) work.

## How it works

- **Devices** (`devices.py`): `gio mount -li` (GIO's volume monitors: MTP, AFC, GPhoto2,
  UDisks2). A udisks volume counts when it has a `DCIM` folder at the top. The window follows
  `gio mount -o` for plug / unplug (no polling; a 3 s look on the device page only when the
  monitor cannot run).
- **iPhone = one device, read over AFC**: GIO often lists a trusted iPhone only as "Documents
  on NAME" (`afc://UDID:3/`) plus a gphoto2 (PTP) camera whose tree is empty. Both become ONE
  device `afc:<UDID>` (the PTP serial is the UDID without its dash); the app mounts the media
  root `afc://UDID/` itself and reads only `DCIM/` (not PhotoData, Books, Downloads). The
  gphoto2 location is only the fallback when AFC fails for another reason than a lock and the
  PTP tree shows a DCIM. `--device` also takes the gphoto2 URI, `afc://UDID:3/` or an old
  `gphoto2:Apple_Inc._…` id. AAE edit files travel with their photo (kept beside it); an
  `IMG_O….AAE` without its photo is left on the phone.
- **iPhone locked or not trusted**: the mount fails with a lockdown / password error, or the
  top shows no `DCIM`. The window shows "Unlock your phone and tap Trust" and tries again
  every 3 s by itself; `--plan` answers `{"locked": true, "why": "Unlock your phone and tap Trust"}`.
- **Scan** (`scan.py`): `gio list` folder by folder (local folders: `os.walk`); skips
  `Android/`, thumbnails, trash and hidden system folders.
- **Dates** (`media.py`): EXIF of JPEG / HEIC / RAW (local files), `mvhd` of local videos, a
  date in the name (`PXL_20261101_101500123`, `IMG_20261101_…`, `Screenshot_…`), else the
  modified time from the device.
- **Bundles**: same stem in one folder travels together: HEIC/JPEG + Live Photo MOV, RAW +
  JPEG, `.AAE` / `.XMP` / `.THM`. A Live Photo's video goes with the photo into Pictures.
- **Groups** (`plan.py`): a new group after N hours without items (default 4; 0 = one per
  day; the window's "Adjust groups" slider, whose steps only show the nearest step for a value
  set in Import options or by `--set gap_hours`: 5 hours stays 5 until the handle is moved by
  hand). Options' two Browse... buttons use the shell's folder picker (`nfua_common.qt.filedialog.folder`,
  a str, "" when cancelled: the field stays). Each group can get a name; folder pattern tokens
  `YYYY YY MM DD Name`, `/` for subfolders (default `YYYY-MM-DD Name`; without a name the name
  part and its separators go).
- **New since last import**: `~/.local/state/nfua/import/devices.json` keeps, per device id,
  the files imported (path + size) and the last import time.
- **Import** (`importer.py`): per bundle, copy into `.nfua-import-partial` beside the target
  (same drive), check the size, sha256; content already on this PC (earlier imports:
  `hashes.json`; or any file of the same size in the destination folders) is a duplicate and
  is not copied again; the rest is renamed into place, a taken name with other content gets
  ` (2)` for the whole bundle. Idle IO priority (`ionice -c 3` on the worker thread).
- **Delete from device after importing**: OFF by default; turning it on asks (red text +
  Yes / No, No default). A bundle is deleted from the device only when every file of it reads
  back from the device with the same sha256 as its copy on this PC; otherwise it stays on the
  device and is counted as "kept".

## Settings (`~/.config/nfua/import/settings.json`, `--keys`)

`pictures`, `videos` (empty: the XDG folders), `pattern`, `gap_hours`, `only_new`,
`delete_after` (off), `notify`, `theme`.

## Tests

`bash tests/all.sh` (the official run goes through the shell's test runner: `--test import --tree <worktree> --wait`).
Never a real phone: `tests/fake_gio.py` stands in for `gio` (volumes, locked iPhone, short
copies, read-back differences, failing removes) over folders in the test's own fence;
`$NFUA_IMPORT_GIO` names it and inside a harness the real `gio` is refused. Steps: engine
(device ids, dates, bundles, groups, every import path, delete verification, gate, fence),
gui dark / light at 2x on a hidden 4K screen (screenshots in `shots/`), b2 (hidden 1366x768 screen
at 100 %: the window, its pages and the Options fit; Options' "Import &photos to:" / "Import
&videos to:" labels have their fields as buddies; one control per access key; a `&` in a name
shows as typed; no brand names in the window's own texts; a live Dark <-> Light switch tints the
device icons, waiting previews and the done mark again), signals (an idle window
quits < 2 s on TERM / INT / HUP; `--device` hand-over), install (fake home), stage (the package below +
the user install unchanged), quick starts.

## Package (NFUA OS M3)

`install.py --system --destdir DIR` stages the `nfua-import` package (architecture all; metadata in
`packaging/package.toml`, Depends python3, python3-nfua-common, python3-pyqt6, libglib2.0-bin for `gio`;
Recommends gvfs-backends, libnotify-bin); nothing in a home folder:

| path | what |
|---|---|
| `/usr/lib/nfua/nfua-import/` | the code (no tests, shots, docs, packaging or install.py); executable bit only on files that start with `#!` |
| `/usr/bin/nfua-import` | `exec /usr/bin/python3 /usr/lib/nfua/nfua-import/run.py "$@"` |
| `/usr/share/applications/nfua-import.desktop` | the user install's keys, `Exec=nfua-import %u`, offered for camera folders, `NoDisplay=true`: on NFUA OS it has no menu entry of its own (M3 W-DEFAULTS); Welcome's Components step and Settings (Devices > AutoPlay) open it. The user install keeps its visible entry |
| `/usr/share/icons/hicolor/<n>x<n>/apps/nfua-import.png` | the icon drawn off screen from the slot (the same bytes as the user install) |

No autostart; settings and the imported-items record are made at the first start.
`tests/test_system_stage.py` checks the staged tree and that the user install prints and leaves exactly
what the base commit's did (record in `tests/data/`, `--record` writes it again).

## Icons (slots, `assets/slots.json`)

`import.app`, `import.phone`, `import.iphone`, `import.camera`, `import.card`,
`import.folder`, `import.photo`, `import.video`, `import.locked`, `import.done` (free
fallbacks until the user assigns a source).
