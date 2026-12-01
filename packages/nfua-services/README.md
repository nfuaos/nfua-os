# Services (nfua-services)

A Services console in the classic style for this Xfce / X11 desktop: THIS machine's systemd
services, of the system manager and of your own user manager, in the classic console's words.
The Run box opens it for the alias `services.msc` (an alias only, never a command). Python 3 +
PyQt6 on the shared `nfua_common` library (0.2.1, in the folder next to this one), Gio for D-Bus. Local git repo, never pushed. Not
resident, no hotkey, no autostart. Built 2026-11-16 by the Task Scheduler's chat (brief:
the shell's notes, the project's brief).

Own folder rather than a second entry point of the Task Scheduler: that app reads systemd through
the `systemctl` command; this one talks to systemd's D-Bus API (`org.freedesktop.systemd1`), the
only path on which polkit asks for the user's password without sudo or pkexec, and the one a
stand-in manager can answer in tests. The two share no code (the look was copied), so neither
breaks the other.

## Use

```
nfua-services                       open (a second start brings the open window to the front)
nfua-services --select SERVICE      open it on a service (unit name with or without .service, or
                                    the display name); switches to Services (User) when needed
nfua-services --list [--json] [--system | --user]
                                    every service: Name, Description, Status, Startup Type, Log On As,
                                    unit file state, command, protection, allowed actions (read-only)
nfua-services --status              JSON: running, pid, visible, counts, node, selected, theme fields
nfua-services --get KEY | --set KEY=VALUE [KEY=VALUE...] | --do refresh
nfua-services --quit                close the window
```

Exit codes: 0 done, 1 refused / nothing matches / not readable, 2 usage. No command changes a
service: that is the user's click in the window only.

| key | values | default | what |
|---|---|---|---|
| `theme` | `follow`, `dark`, `light` | `follow` | View > Theme (one `qmode.follow(pin=)`) |
| `actions_pane` | `true`, `false` | `true` | View > Action Pane |
| `view` | `extended`, `standard` | `extended` | the Extended / Standard tab under the list |
| `refresh` (action) | | | read every service again |

Settings: `~/.config/nfua/services/settings.json`; window place and splitter: `state.json`. Data
(changes.log, backups/): `~/.local/share/nfua/services/`. The first start (or install.py) copies
the folders of the build before the rename once (copy, never move; `.migrated-from` marks it).

## The window

- **Tree**: Services (Local) = the system manager; Services (User: you) = your user manager
  (`systemctl --user`); under it **This shell's services**: user units that run this shell's
  programs (matched through the shell tool's `apps.toml`, found with `nfua_common.apps`: the app's unit, its folder in the
  command, its launcher, or a `systemd-run` unit named after it; new and old app names, from the
  shell's transition table).
- **List**: Name (systemd's Description = the classic display name), Description (the summary of the
  package that ships the unit file, `dpkg-query`, read-only, one call; this shell's units: "NFUA
  shell: <app>"), Status (Running / Paused / Starting / Stopping / Failed / blank), Startup Type,
  Log On As (Local System for root, `User=`, Dynamic User, you for user services). Sortable,
  type-to-find, shield icon on services with a warning. Templates (`name@.service`) are not services;
  their running instances are.
- **Extended** tab: the selected service's name, the links Stop / Pause / Restart / Start / Resume
  the service (only those that apply), its description and unit name, the protection note.
  **Standard**: the list alone.
- **Actions pane**, toolbar ▶ ■ ⏸ ⏯, Action menu and context menu: Start, Stop, Pause, Resume,
  Restart, Refresh, Export List (tab or comma delimited), Properties, Help. Enter = Properties,
  F5 = Refresh.

### Startup types (honest mapping)

| classic console | systemd |
|---|---|
| Automatic | unit file `enabled` / `enabled-runtime` / `linked` (pulled in by its `[Install]` target) |
| Manual | `disabled`, `static`, `indirect`, `generated`, `transient` (starts when asked or pulled in) |
| … (Trigger Start) | also started by a socket, timer, path or bus name (`TriggeredBy=`) |
| Disabled | `masked` (systemd refuses to start it) |
| Automatic (Delayed Start) | none: shown greyed in the box with the reason, never in the list |

Setting a type: Automatic = unmask if masked, `EnableUnitFiles`; Manual = unmask, `DisableUnitFiles`;
Disabled = `DisableUnitFiles` + `MaskUnitFiles`; then `Reload`. Static / indirect units cannot be
Automatic (no `[Install]`); generated and transient units cannot change at all (greyed, reason
as tooltip).

### Properties

- **General**: Service name (unit), Display name, Description (package summary, systemd's text,
  package), Path to executable (`ExecStart`), Startup type (+ the raw unit file state, preset and
  triggers), Service status with Start / Stop / Pause / Resume, Start parameters (greyed: systemd
  cannot pass parameters for one start; a template unit is the systemd way).
- **Log On**: Local System / This account (`User=`), DynamicUser, Group, other groups. Read-only.
- **Recovery** (editable): After a failure (`Restart=` in the classic console's words), Restart service after
  (`RestartSec=`), Give up after N starts in M seconds (`StartLimitBurst=` /
  `StartLimitIntervalSec=`), restarts so far, last result. Apply writes this window's drop-in
  `<unit>.d/90-nfua-services.conf` and reloads systemd; **Use the unit file's settings** deletes
  it. (systemd's `SetUnitProperties` cannot set these on a unit that has a unit file: it takes
  resource-control properties only, so a drop-in is the systemd way.) A recovery drop-in written before the rename (old app name) counts as this
  window's own: writing the new one or Use the unit file's settings removes it (backed up first).
- **Dependencies**: what it depends on (Requires, Requisite, Binds to, Wants, Starts after) and what
  depends on it (Required by, Requisite of, Bound by, Wanted by, Triggered by, Starts before),
  by display name.
- Pause / Resume = `FreezeUnit` / `ThawUnit` (the cgroup freezer, `CanFreeze`); greyed elsewhere.

## Changes and safety

- A change happens only on the user's click. System services: the call carries
  `ALLOW_INTERACTIVE_AUTHORIZATION`, systemd asks polkit, polkit's agent asks the user (the
  "Service Control" window says so while it waits). User services: your own manager, no prompt.
  Each change has its own Service Control window that closes when that change ends (Startup type and
  Recovery changed in one Apply = two windows, both close).
  **No sudo, no pkexec, no `systemctl` command anywhere** (`sysbus.py` is D-Bus only).
- **Full control with warnings** (user rule, 2026-11-16, `protect.py`):
  - **Hard blocks** (greyed, a refusal with the reason; only what would instantly break the
    running session, or lock out the undo):

    | service | blocked | why |
    |---|---|---|
    | dbus / dbus-broker (system) | Stop, Restart, Pause | logind, polkit, NetworkManager and the desktop lose the bus at once |
    | systemd-logind | Stop, Restart, Pause | X loses its seat (input, display), the power-key lock goes |
    | lightdm / display-manager / gdm / sddm | Stop, Restart, Pause | X and every open program end at once |
    | polkit | Stop, Restart, Pause | the password prompt itself: the session's agent is cut off, no later change (nor its undo) could ask |
    | user@<your uid> | Stop, Restart, Pause | your user manager: every service of this session ends |
    | user-runtime-dir@<your uid> | Stop, Restart | removes /run/user/<uid> (session bus, sockets) |
    | systemd-journald | Pause | every program that logs blocks: the system hangs |
    | dbus / dbus-broker (user) | Stop, Restart, Pause | the session bus of every desktop program |
    | the Power Options handler `nfua-power` (user; also its unit name from before the rename), while xfce4-power-manager is not running | Stop, Disabled | the next power-button press powers the PC off at once |

    xfce4-session is not a systemd unit here (LightDM's Xsession starts it): its end is covered by
    lightdm and user@.
  - **Red warnings** (what happens on this PC, Yes / No with No as default, then polkit for system
    services): every other formerly protected service (NetworkManager*, nvidia*, udevd, journald
    stop, resolved, other users' user@, pipewire / wireplumber, keyring, ssh-agent, xfconfd, the
    desktop portal, the Power Options handler) and this shell's resident apps ("comes back with
    `<shell tool> --restart <id>`", the command found with `nfua_common.apps`), for Stop / Restart / Pause / Startup type / Recovery. Start is never warned.
  - **Typed name**: Startup type Disabled (mask) on dbus, logind, a display manager, polkit or
    user@ / user-runtime-dir@ is not instant but leaves the next boot without a desktop: the
    warning shows the text-console recovery command (`sudo systemctl unmask <unit>` after
    Ctrl+Alt+F3) and Yes waits for the service name.
  - `model.Changes.do(..., confirmed=)` refuses a warned action without the confirmation (and a
    typed one without the name), so no path skips the warning.
- **Recovery drop-ins**: user services: written directly to `~/.config/systemd/user/<unit>.d/`.
  System services: the **root helper**: `StartTransientUnit` of a oneshot (polkit:
  manage-units, the user's password) running `/bin/sh` with one fixed script that writes or
  removes only `/etc/systemd/system/<unit>.d/90-nfua-services.conf` (allow-listed in
  `sysbus.ROOT_PATHS`; content in base64; mode 0644; NoNewPrivileges, PrivateNetwork), then
  `Reload`; the file is read back. The previous drop-in is copied to
  `~/.local/share/nfua/services/backups/<time>-<unit>/` first; changes.log has the undo.
  **Root code (coordinator's condition, 2026-11-16)**: the root oneshot runs only root-owned system programs: `/bin/sh` (= /usr/bin/sh) with an inline script made of mkdir, mktemp, base64, chmod, mv, rm and rmdir from /usr/bin. The script text is a constant in the code and goes in the unit's ExecStart argv. The target path is checked against the allow-list by this client before polkit is asked. Nothing in the shell's folder (no python3, no script file) ever runs as root, so a changed file there cannot ride on auth_admin_keep. The path goes to the script as one positional argument rather than being spliced into it, so it is never parsed as shell text.
- **Stop** asks first: "Stop Other Services" with every running service that stops too (systemd's
  `RequiredBy` / `BoundBy` / `ConsistsOf`, followed through), else "Are you sure you want to stop
  the … service?". Setting Disabled on a running service asks the same way.
- **The change gate** (`model.gate`): a real manager is never changed from a Claude session (a
  `CLAUDE*` variable in this process or any parent, so `env -i` does not hide it: the window then
  only shows; start it from the desktop to change), with
  `$NFUA_SERVICES_READONLY`, or inside a test harness. Inside a harness the real managers are not
  even connected to (`sysbus.BusRefused`).
- **`~/.local/share/nfua/services/changes.log`**: one line per click: time, scope, unit, action,
  result (`done`, `refused`, `denied` (polkit), `failed`) and the reason or an undo hint.

## Following changes, idle

No polling. After `Subscribe` the window listens to both managers' `UnitNew`, `UnitRemoved`,
`UnitFilesChanged`, `Reloading`, `JobRemoved` and the services' `PropertiesChanged` (Gio, on the
GLib main context Qt runs). A property change re-reads that one service; the others re-read the
scope after 300 ms of quiet. Reads and changes run in worker threads. Every read (a scan or one
service) gets a number when it starts; an answer older than what the window shows is dropped (a scan
older than the one on screen; a service read older than that scan, than a newer read of that service
or than a finished change), so a slow read never brings back an old state in the row, the model or an
open Properties dialog. A scan that started before a newer read of a service is shown and that
service is read once more. Measured: no wake-ups in 6 s
on a quiet hidden screen.

## Small screens, names with "&" (wave B2, 2026-11-27)
The window (first open 1280 x 720 at 100 %) and its dialogs fit a 1366 x 768 work area title bar
included: right after the window manager frames them, the library's whole-frame fit runs
(`app.FrameFit`, places still kept in `state.json`). A service's name with "&" stays text in the
Actions pane. `tests/polish_test.py` (1366x768, scale 1) checks both and that fonts come by role.

## Files

| file | what |
|---|---|
| `run.py` | front end, no Qt: hooks, `--list`, hand-over to the open window |
| `app.py` | the window: tree, list, Extended part, Actions pane, signals, changes in workers, socket commands |
| `dialogs.py` | Properties (4 tabs), Stop Other Services / messages, Service Control |
| `model.py` | services in the classic console's words, startup types, this shell's units, dependents, the gate, changes + log |
| `sysbus.py` | the two managers over D-Bus (Gio); stand-in addresses; refuses real managers inside a harness |
| `protect.py` | hard blocks (per action) and warnings, with reasons |
| `look.py`, `icons.py` | style sheet (copied from the Task Scheduler) and every icon but the app icon (drawn; a picture the user assigns to a slot wins) |
| `appicon.py`, `icons/app/` | the app icon: the user's set "Apps & Admin Tools", picture `admin-services` (CC0), the set's exact PNG per size + SVG (`SOURCE.txt` = sha256 + origin); installed byte for byte (`tests/appicon_test.py`) |
| `assets/slots.json` | the icon slots (`services.app`, tree items, toolbar and dialog glyphs): where each is shown, its sizes; `services.app` has the user's set as its source |
| `wire.py` | finding the library; the app's new names and its old names from the shell's transition table |
| `install.py` | launcher `nfua-services`, `.desktop`, icons; no old name is created (wave 2c: an old link or menu entry still there is left alone); `--undo` puts back exactly what it changed, `--status` |
| `tests/` | `all.sh`; `fixture.py` + `fake/fakesysd.py` (stand-in managers); `test_model.py`, `gui_test.py`, `proc_test.sh`, `install_test.sh` |
| `shots/` | pictures from the hidden screen (stand-in services, 200 %), written by the GUI test |

Wire (`$XDG_RUNTIME_DIR/nfua-services-UID.sock`): `SHOW`, `SELECT<TAB>service`, `STATUS`, `GET` /
`SET` / `SETMANY` / `DO refresh`, `PING`, `QUIT`.

Test variables: `NFUA_SERVICES_SYSTEM_ADDRESS` / `NFUA_SERVICES_USER_ADDRESS` (stand-in managers),
`NFUA_SERVICES_APPS_TOML`, `NFUA_SERVICES_DPKG_QUERY` (`none` = no package lookup),
`NFUA_SERVICES_READONLY`, `NFUA_SERVICES_DEBOUNCE_MS`, `NFUA_SERVICES_NO_WATCH`,
`NFUA_SERVICES_ETC` (the stand-in /etc the stand-in manager's root helper writes to),
`NFUA_SERVICES_XFPM=running|absent`, `NFUA_SERVICES_UID`.

## Install / undo

```
python3 <repo>/install.py          # ~/.local/bin/nfua-services, .desktop, icons, old-name link
python3 <repo>/install.py --undo
```

## Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-services` (architecture all) under DIR and
nothing else (no folder copy, no home folder; `packaging/package.toml` has the control fields): the code in
`/usr/lib/nfua/nfua-services/` (no tests, docs, installer; `icons/app` stays there, the window loads its
pictures), `/usr/bin/nfua-services`, the menu entry (the user install's keys, `Exec=nfua-services`) and the
set pictures of `icons/app` in the nine hicolor sizes byte for byte. No autostart, no root helper of its own
(the root oneshot is started through systemd's D-Bus API as before). Depends: PyQt6, python3-gi +
gir1.2-glib-2.0 (Gio for the system bus), systemd. The user install (`install.py`, `--undo`, `--status`) is
unchanged: `tests/test_system_stage.py` (step `stage` of `tests/all.sh`) compares it with the stored
reference of eee4b2a (`tests/userinstall.py`, `tests/data/`).

## Tests

`bash tests/all.sh` (about 2 min): the model on the two stand-in managers (columns, startup types,
this shell's units, protection, dependents, every change and its log line, the polkit flag and a
polkit refusal, the gates, package descriptions); the window on a private hidden screen with
xfwm4 (nodes, list, Extended / Standard, links, Stop Other Services, red warnings, hard blocks, the typed name, Recovery Apply and its removal, polkit
refusal, Pause / Resume, Properties with Apply, a change found through the signals, keys, Export
List, light and dark, the theme file followed live, window-manager checks, pictures); the
processes (status with "starting", hooks, single instance, `--select`, `--list --json`, idle);
the installer in a throwaway HOME; 2 × 30 quick start-and-quit runs. Never `:0`, never a real
manager.

## Not seen yet

The window on the real managers, a real polkit prompt (mate-polkit) and real `FreezeUnit` were
never tried by a Claude session (the gate forbids changes there; tests use stand-ins), nor the
real root helper (`StartTransientUnit` + polkit writing a drop-in in /etc). The first
real change is the user's. `--list` on the real machine (read-only, by hand, 2026-11-16): 253
system services (53 running), 93 user services (28 running), 10 of this shell's, 1.9 s.

## Left out on purpose

- Editing the account or other unit file settings (read-only); the classic "Restart the computer" /
  "Run a program" recovery actions (systemd's FailureAction= / OnFailure= are not offered).
- "Automatic (Delayed Start)" (no systemd form), start parameters, Connect to another computer.
- Sockets, timers, mounts and other unit types (the Task Scheduler shows timers).
