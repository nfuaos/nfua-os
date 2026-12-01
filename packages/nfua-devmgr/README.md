# Device Manager (`nfua-devmgr`)

Device Manager of NFUA OS for the Xfce / X11 desktop: shows THIS machine's real hardware in the
familiar dark Device Manager layout. Python 3 + PyQt6 on the shared library `nfua_common`.
Local git repo, never pushed. Not resident, no hotkey, no autostart.

**Changes** (the shell's full-control rule: full control with warnings), never from a Claude
session:
- **Enable / Disable device** through a root helper and polkit (section below).
- **Drivers** (2026-11-20): change or roll back the display driver and extra drivers the
  distribution offers, and update firmware. Packages go through App Installer, firmware through
  fwupd. Device Manager itself never runs apt, dpkg or sudo (section "Drivers" below).

Everything else is read-only: the udev database (`udevadm info --export-db`), sysfs, `/proc`, the
DMI table and the hardware databases (`/usr/share/hwdata`: pci.ids / usb.ids as fallback, pnp.ids
for monitor makers), without root. No writes to `/sys`, no module loading, no network of its own.
Uninstall device and Add legacy hardware are **shown greyed out** with a tooltip saying why. Scan
for hardware changes only reads everything again (it does not write `rescan` in sysfs).

## Use

```
nfua-devmgr                      open (a second start brings the open window to the front)
nfua-devmgr --device X           open the Properties of ONE device: X is a sysfs path
                                 (/sys/devices/pci0000:00/0000:00:01.0/0000:01:00.0, the same
                                 without /sys, or a path below a device) or a device name / part
                                 of one; starts the window when it is not open (Devices and
                                 Printers' Properties > Hardware tab uses this form)
nfua-devmgr --view V             open the window on view V (type, connection, resources, drivers),
                                 or switch the open one (System Properties' Device Installation box
                                 and App Installer link here with --view drivers)
nfua-devmgr --list [--hidden]    print the tree by type, no window
nfua-devmgr --drivers [--json]   display adapter: driver in use, loaded version, open or proprietary
                                 modules, used before, variable refresh; the drivers offered; other
                                 devices with extra drivers; module builds (dkms)
nfua-devmgr --drivers --firmware [--json]          fwupd: versions, waiting updates, risk
nfua-devmgr --drivers --plan PACKAGE|rollback [--device ID] [--json]
                                 what a change would do: install / remove lists, red lines, the
                                 recovery note (dry run; exit 1 = refused, with the reason)
nfua-devmgr --drivers --plan-firmware FWUPD-ID [--json]
nfua-devmgr --drivers --check [--json]             App Installer / nfua-restore ready? this session's gate
nfua-devmgr --status             JSON: running, pid, visible, view, devices, categories,
                                 problems, by_category (read-only; also when not running, ~0.4 s)
nfua-devmgr --do rescan          Scan for hardware changes in the open window
nfua-devmgr --quit               close the window
nfua-devmgr --embed-into SLOT --embed-top TOP
                                 hosted by Computer Management (unchanged flag)
```

`devmgmt.msc` is only an alias in the Run box / Search alias table, never a command here. Other
apps find this one through `nfua_common.apps.command("nfua-devmgr")` / `apps.folder(...)`.

No settings (`--get` / `--set` exit 1). The view (by type / by connection / resources by type),
"Show hidden devices" and the window place are remembered in `~/.config/nfua/devmgr/state.json`.

### Names during the move (phase 2b → 4 of the rename)

- Command, desktop file, window class, socket: `nfua-devmgr`. Since phase 4 wave 2c
  `install.py` creates no old command link or hidden old menu entry (the clean-up moved them out; an
  old one still there is left alone, and `--status` shows a moved one as "moved out (old name)").
- Settings `~/.config/nfua/devmgr`, data (change log, install manifest) `~/.local/share/nfua/devmgr`,
  cache `~/.cache/nfua/devmgr`: the old folders are copied once at the first start / install
  (`wire.migrate`, copy, never move). Phase 4: `install.py` then renames the old settings and data
  folders `<old>.migrated-<date>` (`wire.retire`, never deleted; `--undo` gives them their names
  back) and removes the icons an install from before the rename left under the old name (only
  while unchanged). The old cache folder is left alone.
- Old names stay only as read fallbacks (settings / data folders). The helper's old bus name is retired
  (audit H-02, 2026-11-26).
- Root helper: see "Enable / Disable device" (only the new bus name; `install.py --retire-old-names`).
- `hw.py` keeps its file name and public functions: System Information and Devices and Printers
  import it read-only. It finds the library itself when its caller has not (loads `wire.py` by
  path, so a caller's own `wire` module is never shadowed).

## The window

- Menu bar File / Action / View / Help; toolbar Back, Forward (greyed), Properties, Help, Scan
  for hardware changes, and the three device buttons (greyed) while a device is selected.
- The tree: the computer name at the root, the device categories below in alphabetical order,
  empty ones hidden; Other devices opens by itself when it holds a device with a problem. A
  device with a problem has the yellow warning overlay and its text as tooltip; hidden devices
  (Show hidden devices) and not-present ones are drawn faded.
- **View**: Devices by type, Devices by connection (the real bus tree: ACPI system → PCI Express
  Root Complex → bridges → devices, USB root hubs → hubs → composite devices → HID → keyboard /
  mouse, GPU → monitor, HD audio controller → sound card → its outputs), Resources by type (IRQ,
  I/O, memory ranges of the PCI devices), Drivers (a page instead of the tree: see "Drivers"),
  Show hidden devices.
- Access-key underlines (`nfua_common.qt.accesskeys`): hidden until Alt is pressed, shown while
  Alt is held or the menus are used from the keyboard, gone afterwards; Alt+F etc. always work.
  Numbers, sizes and dates follow the shell-wide regional format (Settings > Region, the
  library's shell file `region.json`) through `nfua_common.fmt`; a change is picked up while the
  window is open (re-read; an open dialog shows it when reopened). The process locale and Qt's
  locale are never changed.
- Keys: arrows, Right / Left, `+` `-` `*`, type-ahead, Enter or Alt+Enter = Properties,
  F5 = scan, Menu key / Shift+F10 = context menu, double-click = Properties.
- **Properties** (one modeless dialog per device, a second open raises it):
  General (device type, manufacturer, location, device status), Driver (driver and module,
  provider, date = the module file's date, version, digital signer from `modinfo`; Driver Details
  lists the module file and the files of the modules it depends on; built-in drivers name the
  kernel image), Details (Property drop-down: description, hardware / compatible ids in the
  familiar `PCI\VEN_…&DEV_…` form, class, manufacturer, instance and sysfs path, device node,
  location, location paths, driver, kernel module, bus, modalias, power data, status, problem
  code, parent, children, siblings, the device's own facts — EDID, MAC, capacity, CPU topology… —
  and all udev properties; Ctrl+C and a context menu copy), Events (only when the kernel log of
  this boot has lines for the device: `journalctl -k`, read without root as a member of `adm`;
  loaded in the background), Resources (only when sysfs has them).
- **Hot-plug**: while the window is open, `udevadm monitor --udev` runs as a child process.
  Its event lines (add / remove / bind / unbind / move; change only for drm, block,
  power_supply) start a re-read in a worker thread after 400 ms of quiet; the tree is rebuilt
  only when the device set changed and keeps the open categories and the selection. No polling
  while idle; the monitor ends with the window.

## How devices are sorted (`hw.py`)

| category | from |
|---|---|
| Audio inputs and outputs | ALSA PCM devices (`/proc/asound/cardN/pcm*/info`); an HDMI output only while its ELD says a monitor is present (named after it) |
| Computer, Firmware | `ACPI x64-based PC`; `System Firmware` when `/sys/firmware/efi` exists (BIOS facts from DMI) |
| Disk drives, DVD/CD-ROM | block disks (not loop / ram / dm / md); zram goes to Software devices |
| Display adapters, Network adapters, IDE ATA/ATAPI (SATA AHCI), Storage controllers (NVMe, RAID), USB controllers, Security devices (PCI class 0x10, e.g. AMD PSP), System devices (bridges, SMBus, HD audio controller, IOMMU…) | PCI class |
| Human Interface Devices | `hid` devices (+ consumer / system control and game controller inputs) |
| Keyboards, Mice | `input` devices with `ID_INPUT_KEYBOARD` / `ID_INPUT_MOUSE` (touchpad, tablet) |
| Monitors | connected DRM connectors, name from EDID + pnp.ids |
| Other devices | a PCI function or USB interface without a driver (Code 28); PCI classes that need no driver (host bridges, ISA bridge, IOMMU, instrumentation, RAM controllers 0x0500 such as shared SRAM, other system peripherals 0x0880 such as an accelerator) count as working and stay under System devices, a USB Billboard function (interface class 0x11: it only lists a USB-C device's alternate modes, nothing ever binds) stays under Universal Serial Bus devices with normal status (M-41) |
| Ports (COM & LPT) | `ttyS*` with a real UART type, `ttyUSB*` / `ttyACM*`, parport |
| Print queues | `lpstat -e` (local CUPS) |
| Processors | one per online logical CPU, `/proc/cpuinfo` brand string |
| Sound, video and game controllers | ALSA cards (HDA named by its codec, USB by product) |
| System devices | ACPI devices with a readable name (table `ACPI_NAMES`); others are hidden devices |
| Universal Serial Bus controllers | root hubs, hubs, composite devices, mass storage |
| Batteries, Bluetooth, Cameras, Security (TPM) | power_supply (system scope), `hci*`, video4linux capture, `tpm*` (only when present) |

Names: vendor short name + model from udev's hardware-database properties (pci.ids / usb.ids as
fallback), USB product strings, EDID for monitors, the CPU brand string; plain generic names only
for a role (USB Root Hub, Generic USB Hub, USB Composite Device, USB Mass Storage Device, ACPI
devices).

## Files

| file | what |
|---|---|
| `run.py` | front end, no Qt (hooks, `--list`, hand-over to the open window) |
| `wire.py` | finds the library; the app's names; the one-time copy of the old folders |
| `app.py` | the window, views, menus, monitor, socket commands |
| `props.py` | Properties and Driver File Details dialogs |
| `hw.py` | the read-only model (standard library only; imported by other apps) |
| `icons.py`, `appicon.py` | every icon, drawn, each behind an icon slot |
| `assets/slots.json` | the icon slots (below) |
| `look.py` | sizes, font role, style sheet (`nfua_common.theme` roles) |
| `devctl.py`, `disable.py` | Enable / Disable: the client of the root helper, the dialogs |
| `drivers.py` | driver lists, firmware, plans, the recovery note (no Qt; also the `--drivers` CLI) |
| `drvjob.py` | a change: gate, note, restore point, App Installer / fwupd jobs (no Qt) |
| `drvui.py` | the Drivers page, Update Drivers dialog, confirmation, progress |
| `service/devservice.py` | the root helper |
| `system/` | its bus activation, bus policy and polkit files (installed only by `install.py --helper`; the package stages its own copies) |
| `packaging/` | `package.toml` (the package's control fields) and its maintainer parts (postinst, prerm, postrm) |
| `install.py` | launcher, `.desktop`, icons, old-name links; `--helper`, `--undo`, `--status` |
| `tests/` | `all.sh` and the suites below |
| `shots/` | screenshots from the hidden screen (stand-in machine), written by the GUI test |

Wire (`instance.socket_path("nfua-devmgr")`, `$NFUA_DEVMGR_SERVER` overrides): `SHOW`,
`DEVICE<TAB>text` → `OK <name>` / `ERR …`, `VIEW<TAB>type|connection|resources|drivers` → `OK <view>`,
`STATUS`, `DO rescan`, `PING`, `QUIT`.

Look: Qt's scaling off (`scale.qt_scaling_off`), every size × the session factor, the UI font at
12 px × scale hard-pixel (`qt.crisp.px_font`, family by role from the library), colours from
`nfua_common.theme`.

Test variables: `NFUA_DEVMGR_ROOT` (a stand-in root: sys/, proc/, udev-db.txt, modinfo/,
kernel.log, printers.txt, etc/hostname), `NFUA_DEVMGR_MONITOR` (monitor command, `off`),
`NFUA_DEVMGR_DEBOUNCE_MS`, `NFUA_DEVMGR_SERVER`, `NFUA_DEVMGR_BUS_ADDRESS` (private bus with the
stand-in helper), `NFUA_DEVMGR_INSTALL_ROOT` (fake root for `install.py --helper`),
`NFUA_DEVMGR_READONLY`, `NFUA_DEVMGR_NO_MESSAGES`.

## Icon slots (`assets/slots.json`)

Every picture is loaded by slot through `nfua_common.assets`; a slot without a source assigned by
the user is drawn by our own code (origin "ours" for all of them; no bundled image files).

| slot | where | sizes |
|---|---|---|
| `devmgr.app` | window / taskbar / launcher icon, About box (`appicon.py`) | 16 22 24 32 48 64 96 128 256 |
| `devmgr.device.<key>` (29: computer, audioendpoint, battery, bluetooth, camera, cdrom, disk, display, firmware, hid, keyboard, mouse, monitor, net, other, ports, printqueue, processor, security, softwaredevice, media, scsiadapter, hdc, system, usb, usbdevice, usbhub, usbdev, 1394) | tree rows, Properties, resource views | 16 32 |
| `devmgr.tool.<key>` (10: back, forward, properties, help, scan, update, disable, enable, uninstall, console) | toolbar and menu glyphs, tinted | 16 |
| `devmgr.mark.warning`, `devmgr.mark.disabled` | problem / disabled overlays | 16 32 |
| `devmgr.tree-closed`, `devmgr.tree-open` | tree branch arrows, tinted | 16 |

## Enable / Disable device

Action menu, toolbar, right-click and the Properties > Driver tab button. Design note:
`DESIGN-disable.md`.

- **Root path**: `service/devservice.py` = the system D-Bus service `io.github.nfuaos.DevMgr1`.
  The user's `install.py --helper` copies it, root-owned, to
  `/usr/local/libexec/nfua-devmgr/nfua-devmgr-helper` with its bus-activation, bus policy and polkit
  files. It is bus-activated as root (`python3 -I`) and exits after 60 s idle. It takes typed calls
  only (`GetState`, `SetDeviceEnabled(devpath, on, options)`, `KeepChange` / `RevertNow(token)`)
  and re-checks everything itself. Polkit `io.github.nfuaos.devmgr.change` is auth_admin and asks
  every time. Callers with CLAUDE* in their process tree are refused before polkit. The window
  greys the action from a Claude session, in a test harness, or when the helper is not installed.
  Limits (audit H5, 2026-11-27): at most `MAX_CALLS` (16) calls are worked on at once
  (`threading.BoundedSemaphore`); one more is answered `…Error.Busy` at once instead of getting a
  thread of its own (the window says "busy, try again"). The CLAUDE* parent walk reads at most
  `MAX_DEPTH` (128) processes; a deeper chain is refused (fail closed), like an unreadable one.
- **Old names retired** (audit H-02, 2026-11-26): the helper owns and answers only
  `io.github.nfuaos.DevMgr1` (owning the old name too let two bus activations race: the copy that
  lost the new name quit with a call in flight) and asks polkit only for the `io.github.nfuaos.devmgr.*`
  ids (an id that is not registered is a refusal, never a retry under an old id). The bus policy and
  polkit files name only the new names; the client (`devctl.Client`) calls only the new name. Still
  honoured: the old boot word (below) and the old state folder when there is no new one yet.
  `install.py --helper` over an install from before the rename (this account's manifest lists the
  old files): runs `nfua-devmgr-helper --migrate` (the old state copied to the new folder, the rules
  rewritten under the new file name with the new helper, the old rules file removed), then removes
  the old helper, its activation, bus policy and polkit files. The old state folder stays (removed by
  `--undo` only).
- **Root removals only from a fixed list** (audit H2, 2026-11-27): the install manifest lives in the
  user's home and is user-writable, so `--helper` and `--undo` never hand its paths to `sudo rm` as
  they are. They remove only `install.REMOVABLE` (the four helper files under the new and the old
  names, both rules files), `REMOVABLE_DIRS` (the two helper folders, `rmdir`) and `REMOVABLE_TREES`
  (the two state folders), always with `--` before the path; any other manifest path is reported
  ("left alone") and kept. `tests/install_test.sh` plants such paths in a fake root.
- **Per bus**:
  - USB: `authorized` 0/1.
  - PCI: driver `unbind`; enabled again through `drivers_probe`.
  - serio (PS/2): `drvctl` none/rescan.
  - hid / platform / pnp / i2c / hdaudio: unbind; enabled again by binding the driver that was recorded.
  - No driver bound: greyed ("nothing to disable").
- **Persistence**: a disabled device stays disabled after a restart. One line per device in
  `/etc/udev/rules.d/61-nfua-devmgr-disabled.rules`, matched by kernel name + vendor/product.
  - USB: `authorized=0` on add.
  - Other buses: the helper's `--boot-apply` on add / bind.
  - The kernel parameter `nfua_devmgr.safe` skips them all; the old word (`ds.OLD_SAFE_WORD`)
    does the same until phase 4.
  - State is in `/var/lib/nfua-devmgr/disabled.json` (world-readable; the tree shows Code 22 and
    the down-arrow mark; before the move the old state folder is read) and `changes.log`. Each
    window change is also logged to `~/.local/share/nfua/devmgr/changes.log`.
- **Warnings**: a plain sentence on every disable. A red line per risk on this PC:
  - keyboard / mouse;
  - the network card with the default route (network shares, the internet);
  - sound cards;
  - controllers of mounted data disks: these also need the typed word `disable`. Before the unbind the
    helper runs `sync` and unmounts each data filesystem on that controller through udisks. If one is busy,
    nothing is disabled and the message names the program holding it. Disks already
    unmounted by then stay unmounted, and the message says which.
  - the network card with the default route also offers a check box (on by default): "Unmount the network
    shares first". The helper stops each CIFS / NFS mount unit through systemd, e.g. SMB
    shares under `/mnt`, which would otherwise hang. Their automount units stay, so the shares come
    back on first use once the card is enabled.

  Keyboard / mouse also get a **15 s keep-or-revert countdown held by the root helper**: with no answer
  it enables the device again by itself, so losing the last input device is never permanent.
  In the dialog **Revert** is the default button and has the focus from the start (Enter, Esc and the
  countdown all revert; only a click on / Tab to Keep change keeps it); `tests/disable_gui_test.py`
  presses Enter and checks the device is enabled again with no udev rule (audit E3, 2026-11-27).
- **Recovery** (e.g. a keyboard disabled for good, with the countdown confirmed): restart. In the GRUB
  menu, select the system's entry and press `e`. Add ` nfua_devmgr.safe` (or the old word you
  already know) to the end of the line starting with `linux`, then press Ctrl+X to boot. Every rule is
  skipped for that one boot, so all devices work; then enable the device in Device Manager. Other
  ways back: `python3 <repo>/install.py --undo` enables every device it disabled, or delete the rules
  file (`61-nfua-devmgr-disabled.rules`, before the move the old-named one) in `/etc/udev/rules.d`
  from another installed system or a live USB. If the GRUB menu does not show, hold Shift (BIOS) or
  tap Esc (UEFI) while booting.
- **Hard blocks** (greyed with the reason, refused by the helper too):
  - the GPU with a connected screen (or boot_vga);
  - every device holding /, /boot, /boot/efi, /home, /usr, /var or active swap, and everything above it;
  - PCI bridges / host bridges / IOMMU;
  - processors, memory, ACPI and other core buses;
  - virtual devices.

  All of these are detected live on the running machine; nothing is listed by model name.

## Drivers (View > Drivers, the Driver tab, `drivers.py`, `drvjob.py`, `drvui.py`)
**What it shows** (read in a worker thread on first use; Read the lists again):
- The display adapter: driver in use (the installed `nvidia-driver-*` matching the loaded module's
  flavour, or nouveau), loaded version and open / proprietary kernel modules
  (`/proc/driver/nvidia/version`), the driver used before (apt's history incl. rotated `.gz`: the
  driver removed when the current one came in), variable refresh (an `xorg.conf.d` file with
  `AllowGSYNCCompatible=Off` keeps it off for every NVIDIA driver, so a change keeps it off).
- The drivers the distribution offers per device (`ubuntu-drivers devices` / `list`): radio list
  with in use / recommended / installed / free tags; other devices with extra drivers.
- Firmware (`fwupdmgr get-devices --json`, `get-updates --json --no-metadata-check`): version,
  update waiting, risk (boot signature lists: `uefi_db/dbx/kek/pk/sbat`; disks: power + restart).
- Module builds: `dkms status`, or "prebuilt modules" when dkms is not installed.

**A driver change** (Apply Changes, Roll Back Driver; also from Properties > Driver: Update Driver
opens the device's choices and firmware, Roll Back Driver goes to the driver used before):
1. The plan (`drivers.plan_switch`), pure: install = the new driver + its kernel modules package +
   the new branch's 32-bit libraries for each old 32-bit one (games) + for a desktop (not `-server`) NVIDIA
   driver the video decode bridge `nvidia-vaapi-driver` (M-16, like the ISO's NVIDIA set) when it is not
   installed yet and apt has a candidate for it (`apt-cache policy`, read in `drivers.state()["vaapi"]`; no
   candidate or no apt-cache = left out, the change does not fail on it; a branch change never removes it, a change back to the
   free nouveau driver removes it with the NVIDIA packages (user decision 2026-11-27; the recovery note installs it
   again with the old driver)); remove = the old flavour's
   packages, and the old branch's whole library set when the branch changes (`590` and
   `590-server` are different sets; `nvidia-settings` / `nvidia-prime` stay). The same package set
   the 615 -> 595 switch of 2026-11-10 needed by hand.
2. The red confirmation: from -> to, red lines (the screen runs on it; older; proprietary; the free
   driver is slow; N packages removed), the package lists, the restore point line and the
   **recovery note** (Ctrl+Alt+F3 / recovery mode, `sudo apt-get install <old set> <new set>-`,
   `sudo reboot`, and the restore point's console command once the point is known). Cancel is the
   default.
3. The job (`drvjob.Job`): gate again -> the hold (below) -> the note saved to
   `~/.local/share/nfua/devmgr/driver-recovery.txt` (+ a dated copy) BEFORE anything changes ->
   App Installer: `nfua-install --packages --install A,B --remove C,D --accept-remove C,D --reason
   "Driver: <from> -> <to>" --from nfua-devmgr --restore-type driver --json-progress`: one helper
   job (one password, red lines, its own undo set and hooks). The restore point (agreed option b):
   nfua-restore's apt hook makes it as root before dpkg runs, named after the reason, with no
   second password; Device Manager never calls `nfua-restore --create`. Afterwards the point's id
   (an App Installer `restore` line, else a NEW `last_point` in `nfua-restore --status --json`)
   rewrites the note (`sudo /usr/local/libexec/nfua-restore/nfua-restore-helper --restore ID`, or
   the boot entry "NFUA OS: restore points"); no new point = said so, the note stays the way back. Exit 3 (`confirm` with `unaccepted`) asks
   the user for the extra removals and runs again with them accepted. Every outcome goes to
   `changes.log`.
**The hold** (`drvjob.hold_reason`, coordinator's rule 2026-11-20): no package change runs unless
App Installer takes `--packages` AND restore points work (`nfua-restore --status --json` says
`enabled`). Until then Apply Changes and Roll Back Driver are greyed with the reason, a request is
refused, and `--drivers --check` names it. App Installer's `--packages` is live (cba2adb);
nfua-restore is not yet.
**Firmware**: red confirmation, then `fwupdmgr update ID --assume-yes --no-reboot-check` as the
user (fwupd's own polkit prompt).

**Safety:** the gate (`drvjob.gate`) refuses any change from a Claude session (CLAUDE* in the
environment), in read-only mode (`$NFUA_DEVMGR_READONLY`) and inside a test harness unless the
stand-ins are set. `drivers.tool()` takes programs ONLY from `$NFUA_DEVMGR_DRIVERS_BIN` when set
and finds nothing at all inside a test harness without it, so tests can never reach the real
ubuntu-drivers / dpkg-query / fwupdmgr / App Installer. The suite checks that the driver code
never runs apt, dpkg, sudo, pkexec or a shell.

## Install / undo

```
python3 <repo>/install.py           # ~/.local/bin/nfua-devmgr, .desktop, icons
python3 <repo>/install.py --helper  # the root helper for Enable / Disable (sudo, run it yourself)
python3 <repo>/install.py --undo    # enables every disabled device first, then removes all
python3 <repo>/install.py --status  # helper current / older than this folder
sudo -n python3 <repo>/install.py --root-rename          # phase 4 wave 3: old root names -> new (as root)
sudo -n python3 <repo>/install.py --root-rename --undo   # exactly the old root state back
sudo -n python3 <repo>/install.py --retire-old-names [--undo]   # H-02: the old bus name's files go (as root)
python3 <repo>/install.py --retire-old-names --dry-run   # what it would do (no root needed)
```

### Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-devmgr` (architecture all;
`packaging/package.toml` has the control fields) under DIR and nothing else (no home folder, no
sudo, no udev or bus reload):

- the code in `/usr/lib/nfua/nfua-devmgr/` (with `hw.py` for Devices and Printers and System
  Information, and `service/devservice.py` for the window's own checks; no tests, docs, shots,
  `packaging/`, `system/`, `tools/`, `install.py`, `rootrename.py`, `retirenames.py`, `LICENSE`),
  `/usr/bin/nfua-devmgr`, the menu entry (the user install's keys, `Exec=nfua-devmgr`) and the icon in
  every hicolor size drawn by the same code as the user install;
- the root helper (plan 3.3): `service/devservice.py` byte for byte as
  `/usr/libexec/nfua/nfua-devmgr-helper` (mode 644: the bus and udev run it with `python3 -I`),
  bus-activated by `/usr/share/dbus-1/system-services/io.github.nfuaos.DevMgr1.service`
  (`Exec=/usr/bin/python3 -I /usr/libexec/nfua/nfua-devmgr-helper`, `User=root`), its bus policy in
  `/usr/share/dbus-1/system.d/` and the polkit actions in `/usr/share/polkit-1/actions/` (the repo's
  files with a package comment). Nothing under `/etc`, nothing enabled; the state
  `/var/lib/nfua-devmgr` and the rules file `/etc/udev/rules.d/61-nfua-devmgr-disabled.rules` are made
  by the helper at the first disable. The helper names the copy that runs it in its udev rules
  (`devservice.own_path`: the package's path for the package's copy, `/usr/local/...` for the user
  install's); the window (`devctl.helper_copy`) and the driver recovery note (`drivers.restore_helper`,
  restore's helper) take the helper paths from `nfua_common.paths.helper_path`, so this PC keeps
  `/usr/local`.
- maintainer parts (`packaging/`): `postinst` reloads the system bus's configuration where one runs;
  `prerm remove` first enables every device Device Manager disabled and removes its rules file (as the
  user install's `--undo`; an upgrade keeps them); `postrm purge` removes the state folder and the
  rules file.

`install.py --helper` refuses (exit 2, nothing written) on a computer where the package's helper is
installed (`/usr/libexec/nfua/nfua-devmgr-helper`: dpkg owns it). Everywhere else (this PC) the user
install, `--helper`, `--undo` and `--status` are unchanged: `tests/system_stage_test.py` compares them
(the root part in a fake root, a trap sudo first in PATH) with the stored output of the commit before
(`tests/data/user-install-689f83a.json`).

### Root rename (rebrand phase 4 wave 3, `rootrename.py`)

For a helper installed under the old names (this PC: installed 2026-11-16). One step as root,
refused from a Claude session or a test harness anywhere in the process tree (sudo clears the
environment, so the parents' environments are read), and outside a fake root unless run as root.
`--dry-run` lists the steps. A second run changes nothing.

- Backs up the 5 old files (`/usr/local/libexec/win10devmgr/win10devmgr-helper`, the old bus
  `.service` / `.conf`, the old `.policy`, the old udev rules file) to
  `/var/backups/nfua-devmgr-root-rename/files/…` with `manifest.json`.
- Writes the new helper, `io.github.nfuaos.DevMgr1.service` / `.conf`, `io.github.nfuaos.devmgr.policy`,
  makes `/var/lib/nfua-devmgr`.
- The helper's own `--migrate` moves `disabled.json` + `changes.log` and writes
  `61-nfua-devmgr-disabled.rules` (new helper path; boot words `nfua_devmgr.safe`, `nfua-devmgr.safe`
  and the old `win10devmgr.safe` all skip it); the old rules file goes.
- Renames `/var/lib/win10devmgr` to `/var/lib/win10devmgr.migrated-<date>` (never deleted).
- Removes the old helper and its folder, the old `.service`, `.conf` and `.policy` (since H-02 no
  file starts the helper under the old bus name; the 2026-11-25 run on this PC still left one, which
  `--retire-old-names` removes).
- Reloads the system bus configuration and udev's rules. Restarts nothing.

`--undo` writes the 5 old files back byte for byte, gives the old state folder its name back (with
the current list of disabled devices if it changed since, and old-name rules for it), removes the
new files and `/var/lib/nfua-devmgr` (a copy stays in the backup folder); it is refused while
`--retire-old-names` is in effect (undo that first). Test: `tests/rootrename_test.sh` (fake root only,
a trap `sudo`, real root files compared).

### Retire the old names (audit H-02, `retirenames.py`)

`sudo -n python3 install.py --retire-old-names` (as root; `--dry-run` needs no root and changes
nothing). Refused from a Claude session (`nfua_common.installer.refuse_claude_session`), from a
Claude session or test harness anywhere in the process tree, and outside a fake root unless run as
root; refused too when the helper is not installed under the new names, or is still installed under
the old ones (run `--root-rename` first).

- Backs up every file it removes or replaces to `/var/backups/nfua-devmgr-retire-old-names/files/…`
  with `manifest.json` (the first copy of each file is kept on later runs).
- Removes the old bus files still there (`retirenames.OLD_BUS_FILES`: the old name's bus activation file
  in `/usr/share/dbus-1/system-services`, its bus policy in `/etc/dbus-1/system.d`, its polkit actions file
  in `/usr/share/polkit-1/actions`).
- Reinstalls the helper, its `.service`, bus policy and polkit file from this folder (the same files
  `--root-rename` and `--helper` write) wherever they differ.
- Reloads the system bus configuration. Restarts nothing: a helper still running idles out within a
  minute, the next call starts the new copy.

A second run changes nothing. `--undo` writes every backed-up file back byte for byte (with its
mode), removes what the step wrote where nothing was, and reloads the bus. Test:
`tests/retirenames_test.sh` (fake root only, a trap `sudo`, real root files compared).

## Tests

`bash tests/all.sh`, only through the harness (numbers and dates checked with region en_US, uk_UA
and mixed from a private region file, never the real one; the window and key suites set
LC_ALL=uk_UA.UTF-8 themselves; every window-suite part is its own section, so one failure never
hides later checks; `keys_test.py` presses real keys with XTest on the private screen only, under
layouts us and ua): model on the stand-in machine + one read-only pass over the real one (every
category this PC should have is non-empty, one processor per logical CPU, details of every real
device readable, no write / sudo / modprobe / unbind in the model code); the window on a private
hidden screen with xfwm4 (tree, keys, menus, views, hidden devices, dialogs and their values,
Ctrl+C, hot-plug through a stand-in monitor, window-manager checks, screenshots); the processes
(status, single instance, `--device`, `--do rescan`, `--quit`, `--embed-into`); the installer in
a throwaway HOME. Never `:0`, never a key tool on the real screen.
Enable / Disable:
- `test_disable.py`: the helper's logic on the fake machine with a stand-in kernel (`tests/fakekernel.py`),
  both boot words, plus a read-only pass over the real hard-block list.
- `test_bus.py`: a private dbus-daemon, the stand-in helper `tests/svc_main.py` and a stand-in
  polkit; the helper does not own the old bus name, nobody answers there, the client never falls back
  to it, and polkit is asked only for the new ids.
- `xml_check.py`: the root XML files parse and agree with the helper's names.
- `disable_gui_test.py dark|light`: confirmation, typed word, countdown and refusals; pictures in
  `shots/confirm-*`, `keep-change-*` and `devmgr-disabled-*`.
- `system_stage_test.py`: the package stage (layout, the helper parts of plan 3.3, the udev rules' helper
  path, the maintainer parts in a fake root, `--helper` refused where the package's helper is) and the
  user install as before.
- `install_test.sh`: the user part (new names, old-command link, folder copies, exact undo), the
  `--helper` part into a fake root, and the move of an old-name helper install (state, rules,
  old files removed, undo). A trap `sudo` and a before / after comparison of the real root files.

Drivers:
- `test_drivers.py`: stand-in ubuntu-drivers / dpkg-query / fwupdmgr / nfua-install / nfua-restore
  (`tests/drvstandin.py`) and a fake tree; the state, every kind of plan, roll back from rotated
  apt history, the recovery note, firmware and its risks, the gate, the jobs (note before App
  Installer, the hold, App Installer's restore point and its id in the note, confirm and the rerun, failures, firmware), the command line,
  and that no real tool is found inside the harness.
- `drivers_gui_test.py dark|light`: View > Drivers, the hold without restore points, Apply
  Changes, the progress, Roll Back, Update Firmware, the Driver tab, the Action menu, the
  Claude gate; pictures `shots/drivers-*`, `driver-tab-*`, `update-*`, `firmware-confirm-*`.

No real device is ever touched, and no real driver tool runs.

## Left out on purpose

- Uninstall device, Add legacy hardware: greyed.
- Drivers: no "search the internet for drivers"; only what the distribution and fwupd offer. No
  kernel module building of its own (dkms is only shown).
- Resources by connection, Customize…, Help topics: not implemented (greyed or absent).
- Resources are shown for PCI devices only (ACPI / PnP resources are not readable without root).
- Driver Date is the module file's date (there is no driver-package date here).

## Dark / light mode

Follows the shell-wide app mode (key `apps`, contract: the shell's theme-mode notes) live:
`look.OVERRIDES` holds the app's own roles per mode (tree, selection, toolbar hover, chevron and
toolbar glyph colours) on top of `theme.DARK` / `theme.LIGHT`; `app.build()` calls
`qmode.follow(app, restyle, which="apps")`, and `restyle` rebuilds the style sheet, writes the
chevron PNGs of the mode and redraws the toolbar glyphs, so the open window and its Properties
dialogs change at once and keep the tree state. Light: white tree, grey menu bar and toolbar.
`--status` carries `theme` / `theme_which`. Device pictures are the same in both modes, except the bare USB
trident (no plate behind it): role `usb_ink`, dark on the light tree and light on the dark one; `restyle`
repaints the tree rows and the open dialogs' header icons (X4). Tests:
`tests/theme_test.py light` (pinned light: contrast >= 4.5, glyphs, chevrons and every category / USB row
icon visible (contrast >= 3),
`shots/devmgr-light.png`) and `file` (private theme file changed with the window and a dialog
open, `shots/devmgr-dark.png`). Never writes the theme file.

## Small screens (X5)

`tests/fit_test.py` (suite step `fit1366`, hidden screen 1366 x 768 at 100 %): the main window, Properties
(every tab of a GPU, a device without a driver, a hub), Update Driver, Change Driver with the longest plan
(NVIDIA -> the free driver: every NVIDIA package removed + the recovery note, 524 x 638), Update Firmware, the
progress window, the Disable confirmation with seven risk lines and four shares, Keep this change? and About
all fit the 728 px work area with their buttons reachable.

## Brand check: remaining hits and why

- `service/devservice.py` `OLD_PREFIX` / `OLD_APP` (every `OLD_*` name is built from these two): the old
  helper path, rules file, state folder and boot word (the old boot word is the user's recovery path),
  and the old bus name as a file name only, so `--retire-old-names` / `--root-rename` can find and put
  back the old files; never owned or called.
- `hw.py`, table `ACPI_NAMES`, the TPM 2.0 entry: its key is the ACPI hardware id the firmware
  gives a TPM 2.0 (a fixed kernel / ACPI id, matched as read from sysfs; not a name we chose).
