# Devices and Printers

NFUA OS program `nfua-devices` (harness id `devices`), written NFUA-native from the start
(2026-11-19). Python 3 + PyQt6 on the shared library `nfua_common`. Local git repo, never pushed.
Not resident, no hotkey, no autostart. Unfinished work happens in the worktree `nfua-devices-dev`
(branch `dev`); the main folder only gets fast-forwards from the coordinator after an official
test run of the shell's harness.

The familiar Control Panel page: one big picture per physical device, in four groups.

- **Devices**: this computer (name, maker, model), connected monitors (named from their EDID),
  and every USB device as ONE tile (its interfaces, HID functions, input devices, sound card,
  camera and disk merged): keyboards, mice, game controllers, cameras, headsets, speakers,
  microphones, USB storage, phones; paired Bluetooth devices (from BlueZ; a connected Bluetooth
  keyboard's input functions belong to its tile, not to the adapter).
- **Phones and cameras** (in Devices): phones (MTP), phones / tablets that share files over AFC and cameras
  (PTP / gphoto2) as the desktop's file layer (GVfs) sees them, each joined to its USB tile:
  **Import photos and videos** (starts `nfua-import --device <address>`; greyed with a tip while
  the import app is not installed) and **Open** (the Explorer at `mtp://...`, `afc://...`,
  `gphoto2://...`). A plugged-in AFC phone / tablet without a volume says "Unlock the phone and tap Trust on it";
  an MTP phone without one asks to choose File transfer in its USB settings.
- **Printers**: the print service's queues (default printer marked), "Print to PDF" only when the
  print service really has such a queue; a USB printer with a queue is that queue's tile (also a
  queue on ipp-usb's `ipp://localhost:PORT` address); a USB printer without one offers
  **Add this printer** when ipp-usb shares it, else Add a printer. When printing is off the group
  says **"Printing is off"** with **Turn on printing**; while it is on, **Turn off printing** sits
  on the group's header line.
- **Found on the network** (only when something is found): printers announced by DNS-SD
  (IPP Everywhere, `_ipp._tcp` / `_ipps._tcp`, heard through Avahi even while printing is off)
  that have no queue yet. One click **Add this printer** makes a driverless queue
  (`lpadmin -m everywhere` on CUPS' `dnssd://NAME._ipps._tcp.local/?uuid=...` address), turning
  printing on first when it is off, and makes it the default printer when there is none.
- **Unspecified**: what cannot be placed (no driver, unknown kind, Bluetooth adapters, USB
  network adapters).

Parts of the computer itself (internal disks, the internal sound card, PS/2 ports, hubs) get no
tile, as on the familiar page.

## Use

```
nfua-devices                     open the page (a second start brings the open window up)
nfua-devices --printers          open it at the Printers group
nfua-devices --list [--json]     every tile, without a window (read-only)
nfua-devices --plan ACTION TILE [ARG]
                                 dry run: what an action would do and whether this process may
                                 (actions: eject, remove, set-default, delete-printer, add-printer,
                                 add-found, test-page, cancel-job, printing-on, printing-off,
                                 import, open-device, pair, connect, disconnect; printing-on /
                                 printing-off take any TILE, e.g. -)
nfua-devices --watch             stay running (autostarted by install.py): "Printer ready: NAME"
                                 the first time a printer is announced (network or ipp-usb);
                                 a click opens the Printers group. --watch --once: look once
nfua-devices --status            JSON: running, pid, visible, counts, theme
nfua-devices --do refresh        read everything again in the open window
nfua-devices --quit              close the open window
```

Until the coordinator installs a launcher: `python3 <apps>/nfua-devices/run.py ...`.

## The window

Address row (title, Refresh, Search box: filters by name, kind or maker), command bar (Add a
device, Add a printer, then the commands of the selected tile: Eject, See what's printing,
Printing preferences, Set as default printer, Connect / Disconnect, Remove device, Properties,
Troubleshoot; Device Manager on the right), the groups (click a header to fold it; folding is
remembered), the details pane of the selected tile and the status bar. Right-click menus on a
tile and on empty space. Double-click: a printer opens its queue, anything else its Properties.
Keys: F5 refresh, Ctrl+F / Ctrl+E search, Alt+Enter Properties, Delete Remove device.

- **Properties**: General (kind, maker, model, connection, location, status ...) and Hardware
  (the device's functions as Device Manager knows them; "Device Manager properties" opens Device
  Manager at that device with `--device <sysfs path>`).
- **Troubleshoot**: read-only checks with plain answers (driver problems, print service, paused
  printer or documents, printer reachable, Bluetooth on / connected / battery, disk service).
- **See what's printing**: the queue window (Printer: Set As Default, Printing Preferences,
  Pause Printing, Cancel All Documents, Properties; Document: Pause, Resume, Restart, Cancel).
- **Printing preferences**: the queue's own options (`lpoptions -l`), saved per user: every changed
  option in ONE `lpoptions -p NAME -o A=x -o B=y` call, and the program runs one lpoptions change at a
  time (`cups.LPOPTIONS_LOCK`: lpoptions rewrites the user's whole lpoptions file, two at once lose one).
- **Add a device**: Bluetooth search and pairing through BlueZ; says plainly when this PC has
  no Bluetooth adapter, Bluetooth is off ("Turn on Bluetooth"), or BlueZ does not run. A failed
  pairing (polkit / BlueZ said no) keeps the dialog open with the reason; Next works again.
- **Add a printer**: network and USB printers the print service finds, or an address typed
  by hand; added as driverless (IPP Everywhere) queues. A failed lpadmin keeps the dialog open on its
  last page (the error is shown); Add works again.
- Dialogs close themselves (deleted) while a worker may still run: late answers go nowhere
  (`Jobs` skips a callback whose dialog is gone, `dialogs._alive` for the after / failed steps);
  `win.change(..., after=, failed=)` runs AFTER only when the change worked; a refresh asked for while
  one runs is done right after it (its follow-up still runs). Names in menus and option labels with
  a buddy escape `&` (`&&`).

## Changes: whose API, and the gate

Only by the user's click, each through its owner (no root helper of our own, no sudo, no pkexec):

| change | through |
|---|---|
| pair, connect, disconnect, remove a Bluetooth device, turn Bluetooth on | BlueZ D-Bus (`org.bluez`) |
| eject USB storage (unmount every file system, then power off) | udisks2 D-Bus + polkit |
| Turn on printing | systemd D-Bus `EnableUnitFiles` (cups.socket, cups.path, cups-browsed.service) + `StartUnit` of each, polkit |
| Turn off printing | systemd D-Bus `StopUnit` (cups-browsed, cups.path, cups.socket, cups.service) + `DisableUnitFiles`, polkit |
| add a found printer, print a test page | `lpadmin -p NAME -E -v URI -m everywhere`, `lp -d NAME -t "Test Page" testprint` |
| Import photos and videos, Open (phone / camera) | starts `nfua-import --device URI` / the Explorer at URI (no change by itself) |
| set default printer, printing preferences | `lpoptions` (per user) |
| add / remove a printer, pause / resume a printer | `lpadmin`, `cupsdisable`, `cupsenable` (the user is in `lpadmin`) |
| pause / resume / restart / cancel documents | `lp -i ... -H`, `cancel` |

Every change is refused when this process or a parent carries a `CLAUDE*` variable, inside a
test harness (unless it goes to a stand-in), and with `$NFUA_DEVICES_READONLY`
(`nfua_devices/gate.py`). Nothing on this page breaks the running session, so there are no hard
blocks; removing a device or a printer asks first.

## Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-devices` (architecture all;
`packaging/package.toml` has the control fields) under DIR and nothing else (no home folder): the
code in `/usr/lib/nfua/nfua-devices/` (no tests, docs, `packaging/`, `install.py`, `LICENSE`), the
wrapper `/usr/bin/nfua-devices`, the menu entry with its Printers action (the user install's keys,
`Exec=nfua-devices`), the printer watcher's login entry
`/etc/xdg/xdg-nfua/autostart/nfua-devices-watch.desktop` (`nfua-devices --watch`, `OnlyShowIn=XFCE;`:
the NFUA session only) and the icon in every hicolor size, drawn off screen by the same code as the
user install. Depends `nfua-devmgr`: `hw.py` and the Device Manager command come from that package
(`nfua_common.apps.folder` / `apps.command`). The user install (`~/.config/autostart` entry
included), `--undo` and `--status` are unchanged: `tests/system_stage_test.py` compares them with
the stored output of the commit before (`tests/data/user-install-9880226.json`).

## Files

| file | what |
|---|---|
| `run.py` | front end: hooks, `--list`, `--plan`, single instance |
| `nfua_devices/model.py` | the tiles (one per physical device) from Device Manager's `hw.py` + BlueZ + udisks2 + the print service |
| `nfua_devices/peers.py` | Device Manager's folder, its `hw.py` (read-only import) and its command |
| `nfua_devices/bluez.py`, `udisks.py`, `cups.py`, `sysbus.py` | the owners' APIs (reads and changes; `cups.py` also the systemd units of printing) |
| `nfua_devices/avahi.py` | zero-config printers through Avahi's D-Bus API (browse, resolve, live watcher) |
| `nfua_devices/phones.py` | phones and cameras from `gio mount -li` (read-only) |
| `nfua_devices/notify.py`, `watch.py` | "Printer ready: NAME" once per printer; the `--watch` mode |
| `nfua_devices/actions.py` | every change: dry-run plan and doing it |
| `nfua_devices/gate.py` | may this process change anything |
| `nfua_devices/troubleshoot.py` | the read-only checks |
| `nfua_devices/app.py`, `dialogs.py` | the window and its dialogs |
| `assets/slots.json` | the icon slots (one per device kind + two marks); the app icon (window + the hicolor files install.py writes) is slot `devices.app` drawn in the accent colour like the other apps (M-52) |
| `tests/` | the suite: fixture machine, stand-in services on a private bus, stand-in print commands |

## Tests

`tests/all.sh` through the shell's harness only. A stand-in machine in hw.py's layout
(`tests/fixture.py`, neutral names), a private D-Bus daemon with stand-in BlueZ, udisks2,
systemd (the CUPS units) and Avahi (announced printers) (`tests/fake/fakesys.py`), stand-in print
commands backed by a JSON file (`tests/fake/fakecups.py`, output recorded from a private print
service), a stand-in `gio` (`tests/fake/fakegio.py`, gvfs 1.60's layout) and a notification log.
Without the stand-ins the real system bus, print commands, gio and notification server are
refused inside the harness, even for reads. The suite also compares the REAL printing state
(the CUPS units' wants links, cupsd / cups-browsed processes) before and after: it must not move.
