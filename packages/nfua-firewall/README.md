# NFUA Firewall (nfua-firewall)

Windows 10's firewall for this Xfce / X11 desktop, on top of **ufw** (0.36.2, inactive until you
turn it on). Two windows, as Windows has them, in one process:

- **NFUA Firewall** (Control Panel item, `firewall.cpl`): status page with the main
  On / Off switch at the top (as in Windows Security's "Firewall & network protection"), Allowed apps,
  Customize settings (Turn on or off, Block all, notifications), Restore defaults, Troubleshoot.
- **NFUA Firewall with Advanced Security** (`wf.msc`): Inbound / Outbound Rules, the New
  Rule wizard, Properties, Enable / Disable / Delete, filters, Export List, Export / Import Policy,
  Restore Default Policy, Monitoring with the current ruleset.

Python 3 + PyQt6 on the shell's common library (`nfua_common`), Gio for D-Bus. Local git repo, never pushed. Not
resident (the root service starts on demand and ends after 60 s idle), no hotkey, no autostart.
Design notes, what turning on blocks and the reasons: [DESIGN.md](DESIGN.md).

## Use

```
nfua-firewall                       the Control Panel item (status page)
nfua-firewall --page PAGE           status | apps | onoff | notify | defaults | troubleshoot | advanced (wf.msc)
nfua-firewall [--page apps] --allow-port PROTO/PORT [--name NAME] [--program PATH]
                                    Allowed apps with "Add an app" filled in: the Event Viewer's "Allow
                                    access" (WATCHER-HANDOVER.md); nothing changes until Add + polkit.
                                    Exactly the ports of a LAN-only profile (NFUA Phone Link's button:
                                    --allow-port any/1714-1764 --name "Phone Link") ticks that profile:
                                    local network only, ports not editable (README "NFUA Phone Link")
nfua-firewall --list [--json]       on / off, networks, inbound and outbound rules, allowed apps (read-only)
nfua-firewall --scan [--json]       what listens on this PC and what the firewall does / would do to it (read-only)
nfua-firewall --status              JSON: running, windows, page, counts, theme fields
nfua-firewall --get KEY | --set KEY=VALUE [...] | --do refresh
nfua-firewall --quit
```

Exit codes 0 done, 1 refused / not readable, 2 usage. **Nothing on the command line changes the
firewall**: every change is a click in a window plus a permission prompt.

| key | values | default | what |
|---|---|---|---|
| `theme` | `follow`, `dark`, `light` | `follow` | View > Theme (wf.msc) |
| `actions_pane` | `true`, `false` | `true` | wf.msc View > Action Pane |
| `notify_private`, `notify_public` | `true`, `false` | `true` | "Notify me when … blocks a new app" (remembered; the notices are a later stage) |
| `refresh` (action) | | | read again |

Settings `~/.config/nfua/firewall/settings.json` (also `filters` of wf.msc and `trusted_hosts`, the
LAN hosts the Turn on dialog proposes to trust, none by default, e.g.
`"trusted_hosts": [["Media server", "10.0.0.20"]]`); window
places `state.json`; every click `~/.local/share/nfua/firewall/changes.log`.

## How a change happens (the UAC shield)

The windows are an ordinary D-Bus client. A **root service** on the system bus,
`io.github.nfuaos.Firewall1` (only that name: the old one is retired, audit H-02), does every read of ufw's root-only files and every change:

- **bus-activated** by dbus-daemon (`/usr/share/dbus-1/system-services/io.github.nfuaos.Firewall1.service`),
  runs `/usr/bin/python3 -I /usr/local/libexec/nfua-firewall/nfua-firewall-service`, a root-owned
  **copy** of `service/fwservice.py` (root never runs code from the user-writable app folder); ends after 60 s idle.
- **polkit decides every call** (`/usr/share/polkit-1/actions/io.github.nfuaos.firewall.policy`; only the new
  ids: an id that is not registered is a refusal, never a retry under an old id):
  `…read` (state, ruleset, export) = yes for the active user, no prompt; `…change` (rules, allowed
  apps, network profile, logging) = admin password, kept 5 minutes; `…switch` (on / off, block
  all, restore defaults, import) = admin password every time. The prompt is polkit's agent
  (mate-polkit here); the window shows "waiting for your permission" meanwhile.
- **Typed requests, no command text.** The service checks every field (words from fixed lists,
  ports 1-65535 / ranges / at most 15, addresses through `ipaddress`, names without control
  characters), builds the `ufw` argv itself and runs `/usr/sbin/ufw` with a fixed environment, no
  shell.
- **No change from a Claude session**, twice: the window greys its shield buttons when a `CLAUDE*`
  variable is set (also with `$WIN10FIREWALL_READONLY`, and inside a test harness), and the service
  refuses a change when the caller **or any of its parent processes** has a `CLAUDE*` variable
  (read from `/proc/<pid>/environ`), before polkit is even asked. Reading is allowed.
- **At most 16 calls at once** (one thread each, `MAX_CALLS`): a 17th gets `…Error.Busy` at once. The
  parent walk of the Claude gate reads at most 128 parents (`MAX_DEPTH`) and refuses a deeper chain.
- **Allowed apps' port Update** (`UpdateAppProfile`, only this app's `nfua-fw-*` profiles): every entry names
  its ports (`51413/tcp`); an empty or `any` port is refused (it would open every port of that protocol).
  When `ufw app update` fails, the profile goes back byte for byte (mode too).
- **Import Policy** runs `ufw --force reset` first: before it, the service keeps a byte copy of every
  `/etc/ufw/*.rules`, `ufw.conf`, `/etc/default/ufw` and its `state.json`; when any later step fails
  (a rule, block all, logging, enable) every file goes back and ufw loads them again (`--force enable` when
  it was on, `disable` when it was off), and the error says so.
- Every service call that changes something is logged in `/var/lib/nfua-firewall/changes.log`
  (time, uid, pid, method, result).

## The main page (layout A, the user's pick of three mock-ups, 2026-11-16)

From the top: the switch card, a row of four quick links (Allow an app through the firewall,
Advanced settings, Restore defaults, Notifications; also in the left column, as in Windows), then
one line per network type: its shield, "Private networks", "Connected: enp1s0 (10.1.2.0/24)"
(a link to the network profile) or "Not connected", "Firewall on / off" and a chevron. A line opens
by itself only when something there needs a look (the firewall is off on a connected network, or
Block all is on there); the chevron opens or folds it by hand.

The switch card: "NFUA Firewall is on / off", the state in words ("On: blocking new
incoming connections except allowed apps"; "Off: every incoming connection is let in" with "Your PC
may be vulnerable. Turning it on uses the N rules you have."), the UAC shield and Windows 10's
toggle switch.
- **On**: when rules exist (it was set up before), it just turns ufw on with them: one polkit
  prompt (`…switch`). When it was never set up, it opens the Turn on dialog with the allow list.
- **Off**: one polkit prompt; then the red card says "Your PC may be vulnerable."
- While polkit asks, the switch shows the asked-for position, dimmed; a refusal puts it back.
- Greyed with the reason (in its tooltip and the note above) when the service is not installed,
  in a Claude session, or while another change waits.
- **Changes made outside the window** (`sudo ufw disable` / `enable` in a terminal) are followed
  without polling: inotify on `/etc/ufw/ufw.conf` and `/etc/default/ufw` (world-readable; ufw
  rewrites them in place) and on the two folders; a window that comes to the front also reads
  again (at most every 2 s). "Turn NFUA Firewall on or off" stays in the left column.

## Windows' words for ufw

- **Profiles.** Domain is hidden (no domain here). A network = a connected interface: e.g. `enp1s0`
  (10.1.2.0/24) is **Private** (set by the install for the default-route interface on a home
  network; change it by clicking the network on the status page). Every other interface is
  **Guest or public**. ufw has ONE on / off switch: both profiles show the same state and change
  together (the pages say so).
- **A rule's profile**: All = no interface clause; Private = `in on enp1s0`; Public only = `in on`
  each other interface present. **Block all incoming connections** = a `deny in on <interface>`
  rule kept first. Block rules are always put first, so block beats allow as on Windows.
- **Disabled rules** exist only in the service's `/var/lib/nfua-firewall/state.json` (ufw has no
  disabled state); Enable makes them again. The rule's name is its ufw comment.
- **Programs**: ufw filters by port. The wizard's Program type and Add an app look up the ports
  the program listens on now (your own programs) and make port rules named after it.
- **Allowed apps** = ufw application profiles (ours: `File and Printer Sharing`, `Network Discovery`,
  `NFUA Phone Link`; yours from your list, e.g. `Torrent Client`, `Game Store Streaming`, `Game Store LAN
  Transfers`, all in `/etc/ufw/applications.d/nfua-fw-*`; the package's `CUPS`) + the port
  rules of the group "Allowed apps".
- **Rules made with the ufw command** are shown (Made with the ufw command); changing one makes
  it this app's. Routed rules are shown only. **Core Networking**: what ufw's `before.rules`
  always lets in (loopback, replies, DHCP, ICMP, mDNS, SSDP), read-only.
- **Restore defaults** = an export to `/var/lib/nfua-firewall/backups/`, then `ufw --force reset`
  (ufw keeps `*.rules.<date>` copies): no rules, policies from `/etc/default/ufw`, **off**.

## Turning it on (what it blocks on this PC)

The Turn on dialog lists what listens now with what the firewall will do to each socket, and the
allow rules to add FIRST (one prompt; the rules, then `ufw enable`):

| proposed | rule |
|---|---|
| on | the torrent client, TCP + UDP on its port (read from the client's own settings file; the `Torrent Client` app profile when you have one) — Private |
| on | UPnP discovery replies: UDP from your LAN, source port 1900 (a client's router mapping, cast discovery) |
| on | each host in `trusted_hosts` (none by default): everything it starts towards this PC |
| off | game store streaming + LAN game transfers, LAN only (when you have the `Game Store Streaming` / `Game Store LAN Transfers` profiles) |
| off | torrent client Local Service Discovery (multicast UDP 6771) |

Never affected: loopback, everything this PC starts (file shares on other computers, ssh,
the web, games, remote-desktop clients) and the answers, DHCP, ping, mDNS. ufw
applies `/etc/ufw/sysctl.conf` every time it starts: at every boot while the firewall is on and at
every Turn on or reload, so `accept_redirects` is 0 instead of 1 **while the firewall is on** (four
keys; the other five already have ufw's values). Turning it off does not set them back; they return at the next boot after it is off. The
Turn on dialog's Details show the table, and flag a key another sysctl file also sets. ufw
also logs `[UFW BLOCK]` lines (level low). Every proposed rule is spelled out in the dialog with the
exact `ufw` command it becomes; trusted hosts are whole-host allows ("all
incoming"). `nfua-firewall --scan` shows the same list in a terminal.

## Files

| file | what |
|---|---|
| `run.py` | front end, no Qt: hooks, `--list`, `--scan`, hand-over to the open process |
| `app.py` | the process: both windows, dialogs, socket commands, theme |
| `ctrl.py` | the shared controller: state, reads and changes in worker threads, outcomes, no polling (Changed signal + /etc/ufw folder watch) |
| `cpl.py` | firewall.cpl pages |
| `wfmsc.py` | wf.msc console |
| `dialogs.py` | Turn on, New Rule wizard, Properties, Add an app, Network types / profile, firewall Properties, messages |
| `model.py` | D-Bus client, change gate, read-only fallback, listeners and verdicts, the Turn on plan, rows in Windows' words |
| `service/fwservice.py` | the root service (installed as a copy) |
| `system/` | D-Bus activation file, bus policy, polkit policy |
| `profiles/` | the app's own ufw application profiles (sharing, NFUA Phone Link) |
| `look.py`, `icons.py` | style sheet and drawn icons (shields, rule and network glyphs) |
| `appicon.py`, `icons/app/` | the app icon: the user's set "Apps & Admin Tools", picture `admin-firewall` (CC0), the set's exact PNG per size + SVG (`SOURCE.txt` = sha256 + origin); slot `firewall.app` in `assets/slots.json`; installed byte for byte (`tests/appicon_test.py`) |
| `install.py` | install (your part) / `--helper` (the system part) / `--dry-run` / `--status` / `--undo [--leave-on | --turn-off]` / `--root-rename [--undo]` / `--retire-old-names [--undo]` |
| `rootrename.py` | the root step of rebrand phase 4 wave 3 (`sudo -n python3 install.py --root-rename`), below |
| `retirenames.py` | the root step that retires the old bus name (audit H-02, `sudo -n python3 install.py --retire-old-names`), below |
| `WATCHER-HANDOVER.md` | the "blocked a new app" notice for the Event Viewer's tray watcher |
| `tests/` | `all.sh` and the suites (below) |

Wire (`$XDG_RUNTIME_DIR/nfua-firewall-UID.sock`): `SHOW`, `PAGE<TAB>name`, `ALLOW<TAB>{json}`, `STATUS`, `GET` / `SET` /
`SETMANY` / `DO refresh`, `PING`, `QUIT`.

Test variables: `WIN10FIREWALL_BUS_ADDRESS` (stand-in service bus), `WIN10FIREWALL_LISTENERS`
(ss output), `WIN10FIREWALL_NETINFO` (interfaces), `WIN10FIREWALL_READONLY`, `WIN10FIREWALL_ROOT`
(install.py fake root).

## Install / undo (you run these; a Claude session may only use `--dry-run` and `--status`)

```
python3 <repo>/install.py               # your part only: launcher, menu entries, icons; never sudo
python3 <repo>/install.py --user-only   # the same (the coordinator's deploy; --undo --user-only removes it)
python3 <repo>/install.py --helper      # the system part with sudo (the only install action that changes the system)
python3 <repo>/install.py [--helper] --dry-run   # what it would do
python3 <repo>/install.py --status
python3 <repo>/install.py --undo        # your part and the system part; asks first when the firewall is on
sudo -n python3 <repo>/install.py --root-rename          # phase 4 wave 3: old root names -> new (as root)
sudo -n python3 <repo>/install.py --root-rename --undo   # exactly the old root state back
sudo -n python3 <repo>/install.py --retire-old-names [--undo]   # H-02: the old bus name's files go (as root)
```

Since audit H-03 (2026-11-26) a plain `install.py` never runs a root step: before, it installed the system
part with sudo too, so a run meant for your part reached the system. The system part needs `--helper`.

The install never turns the firewall on and adds no rule; `--dry-run` lists every root path it
writes. Root never runs code from the app folder: the service is a root-owned copy, refreshed only by
running `install.py --helper` again (`--status` says `"service_current": false`, and the window says so).
Undo (and `--helper` when a profile left your list) removes only the root files install.py itself writes
(the shipped files under the new and the old names, and `/etc/ufw/applications.d/<nfua-fw-x | win10fw-x>`, nothing
deeper): a path in your record (`install-root.json`, your own file) that is not one of them is named and left
alone, and every `rm` gets `--` (audit H2). Undo removes your part, the service, its D-Bus and polkit files, the ufw application profiles it installed (your
list stays) and `/var/lib/nfua-firewall` (a copy of that folder goes to
`~/.local/share/nfua/firewall/removed-state-<time>/`). When the firewall is on it asks first:
leave it on (its rules stay ufw's) or turn it off; it never decides that by itself (no terminal:
`--leave-on` or `--turn-off`, else it stops and changes nothing). A ufw rule that used a removed
profile keeps working with its ports.

### Your own app profiles

The app ships only its own profiles (File and Printer Sharing, Network Discovery, NFUA Phone Link). Profiles for
your apps go in `~/.config/nfua/firewall/app-profiles/`, one ufw profile per file named
`nfua-fw-<name>` (lowercase letters, digits, `-`, `_`; a `win10fw-<name>` file from before the rename
is read too); `install.py --helper` installs them to `/etc/ufw/applications.d/nfua-fw-<name>` with the rest, skips (and names) anything else, and removes one you
take out of the list at the next `install.py --helper`. Example `nfua-fw-torrent-client`:

```
[Torrent Client]
title=Torrent Client
description=Torrent client: incoming peer connections, DHT and uTP (TCP and UDP on the listening port set in the client)
ports=51413/tcp|51413/udp
```

Versions before 2026-11-18 shipped a torrent client and a game store client profile: the first install
of this version copies the installed ones into your list (only when the folder does not exist yet), so
nothing changes on a PC that had them.

**Generic names (Wave B1, 2026-11-27).** Those two profiles carried the products' names (file, `[section]`,
title). `install.py --helper` now renames them in your list, your ports unchanged (or the port you changed
in the window since the last install): `…-qbittorrent` → `nfua-fw-torrent-client` (`[Torrent Client]`),
`…-steam` → `nfua-fw-game-store-client` (`[Game Store Streaming]`, `[Game Store LAN Transfers]`, title
"Game Store Local Network Transfers"); the old file moves to `~/.config/nfua/firewall/app-profiles-renamed/`
(kept, never installed); a file with other sections than the old ones is left as it is. Then, before it
removes the old `/etc` files (only its own, `removable()`), it runs the installed root service once:
`nfua-firewall-service --rename-apps`. A ufw rule names the profile's `[section]` (`dapp` / `sapp` in
`user.rules` / `user6.rules`, and `dapp_<name>` in ufw's iptables comment), so the service renames those
in place, plus a rule's comment (= its name in the window) when it is the old name or title, and the same
in `state.json` (name, app, the applied ufw rules): order, ports, interfaces, addresses unchanged; `ufw
reload` when ufw is on; a byte copy of `user.rules`, `user6.rules`, `state.json` (+ the policy export) in
`/var/lib/nfua-firewall/backups/<time>-before-app-rename/` first; any failure puts the files back. It
renames only pairs whose new profile is installed, and the service also does it at every start, so a rule
never points at a missing profile. Undo: put the old files back from `app-profiles-renamed/` (and take
the new ones out), `install.py --helper`, then copy the backup's three files back and `sudo ufw reload`.
Tested with real ufw in the sandbox (`tests/test_apprename.py`) and in a fake root (`tests/install_test.sh`).

## File and Printer Sharing (for nfua-sharing)

Two predefined groups in Allowed apps, off by default, from `/etc/ufw/applications.d/nfua-fw-sharing`:
**File and Printer Sharing** (TCP 445) and **Network Discovery** (UDP 3702 WS-Discovery, TCP 5357
WSD). No NetBIOS (137-139). Like the game store client's LAN features they are **local network only**: ticking one
allows it from the subnets of the networks of the ticked type (e.g. 10.1.2.0/24 on enp1s0).

The sharing app's hook, on the root service (polkit `…change`, the Claude gate applies):

```
io.github.nfuaos.Firewall1.SetFileSharing(b on)      on: both groups on Private, local subnet only;
                                                     off: both unticked (kept in the list)
io.github.nfuaos.Firewall1.GetFileSharing() -> (b)   both groups open (read, no prompt)
```

Object `/io/github/nfuaos/Firewall1`, interface = bus name. The old name is retired (H-02): nobody answers
there.
Errors `io.github.nfuaos.Firewall1.Error.NotAuthorized | Dismissed | ClaudeSession | Invalid | Failed`
(Invalid: no private network is connected, or the profiles are not installed);
`org.freedesktop.DBus.Error.ServiceUnknown` when the service is not installed. Call it with a long
timeout (the polkit prompt waits for the user). It works while ufw is off too.

## NFUA Phone Link

Allowed apps lists **NFUA Phone Link** (the phone's notifications, files and clipboard over the KDE
Connect protocol): TCP and UDP 1714-1764, from `/etc/ufw/applications.d/nfua-fw-phonelink`, off by
default and, like the sharing groups, **local network only** (the subnets of the networks of the
ticked types; never from anywhere). Phone Link's "Allow through firewall" button runs
`nfua-firewall --page apps --allow-port any/1714-1764 --name "Phone Link"`: Allowed apps opens with
Add an app showing exactly that, the ports read-only, Private ticked (Network types... for Public);
nothing changes until **Add** and polkit's prompt (`…change`), which ticks the profile. Already
allowed: the dialog says so. Profile not installed yet (an older install): the dialog says so and Add
is off, so the ports are never opened from anywhere.

## Small screens, names with "&", fonts by role (wave B2, 2026-11-27)
Both windows and every dialog fit a 1366 x 768 work area at 100 %: right after the window manager
frames a window or a dialog, its whole frame (title bar included) is fitted into the work area (the
library's fit, `app.FrameFit`; the Turn on dialog scrolls). Names the user chose keep their "&" (a
trusted host in the Turn on list, a rule's name in the Actions pane, a group in Filter by Group). The
command lines use the `mono` font role (`nfua_common.fonts`), not a fixed family. Network Discovery's
profile text names no other system. `tests/polish_test.py` (1366x768, scale 1) checks all of it.

## Tests

`bash tests/all.sh` (about 80 s, 440 checks): the service's logic against **real ufw inside
`unshare -rnm`** (own user, network and mount namespaces) on throwaway copies of `/etc/ufw`,
`/etc/default/ufw`, `/usr/lib/ufw` built from the package templates in `/usr/share/ufw`, with a
tmpfs `/run`, odd rule names that must reach ufw as one argument, the sharing groups and LAN-only rows (139); the service over a private dbus-daemon with a stand-in polkit (actions,
interaction flag, refusals, the Claude gate incl. a clean child of a CLAUDE* parent, Changed
signal, idle exit, the sharing hook, Busy beyond 16 calls) and the model, the plan's commands and the sysctl comparison (74);
`tests/test_hardening.py` with a **stand-in ufw** (a Python function: no ufw program runs): refused profile ports, the
profile put back after a failed `ufw app update`, the import put back byte for byte after a failure at each
step (firewall on and off), the parent walk past 128 parents; both windows on a hidden screen with the stand-in
service (154, pictures in `shots/`); processes and hooks (24); install.py in a fake root with a
trap sudo, undo's question (44); the root rename in a fake root (`tests/rootrename_test.sh`, below); 30 + 20 quick start-and-quit runs. Every suite checks that the host's ufw files,
sysctls and network namespace did not change. Never `:0`, never the system bus, never the host's
netfilter.

## Not seen yet

The real polkit prompt, the real system bus activation and a real ufw change: a Claude session
never runs them. The first install and the first Turn on are yours. `--list --json` on this PC
(read-only, 2026-11-16) reads the fallback (service not installed).

## Left out on purpose / later

- "Blocked a new app" notices: part of the Event Viewer's tray watcher (it already follows the
  journal; no new resident), built there from WATCHER-HANDOVER.md once the firewall is in use.
- Connection Security Rules, IPsec, Domain profile, routed (forward) rules editing, per-user
  authorization, default outgoing policy changes (shown, set in `/etc/default/ufw`).

## Names (rebrand phase 4, 2026-11-20)
User space is `nfua-firewall`: command, menu entries `nfua-firewall.desktop` / `nfua-firewall-advanced.desktop`,
icon, window class, socket / lock, `~/.config/nfua/firewall`, `~/.local/share/nfua/firewall`, test variables
`NFUA_FIREWALL_*` (the old `WIN10FIREWALL_*` are still read). install.py copies the old settings and data folders
once and renames the old settings folder to `<old>.migrated-<date>` (`--undo` gives it its name back). Since wave 2c
(2026-11-21) install.py makes no old-name command, menu entry or icon; one still there is left alone, and
`--status` lists those already gone under `old_names_gone`. Old names are only read: the old socket (a window
started before the rename), the old settings / data folders (copied once), `WIN10FIREWALL_*`.

### Root rename (rebrand phase 4 wave 3, `rootrename.py`)

Root names now: bus `io.github.nfuaos.Firewall1` (object `/io/github/nfuaos/Firewall1`), polkit
`io.github.nfuaos.firewall.{read,change,switch}`, `/usr/local/libexec/nfua-firewall/nfua-firewall-service`,
`/var/lib/nfua-firewall/`, ufw profile files `nfua-fw-*`, rule origin `nfua-firewall`, policy format
`nfua-firewall-policy` (an old `win10firewall-policy` export still imports). A fresh `install.py --helper` makes
only these. For a system part installed under the old names (this PC: 2026-11-16) one step as root:
`sudo -n python3 <repo>/install.py --root-rename` (`--dry-run` lists the steps and only reads; refused
from a Claude session (`nfua_common.installer.refuse_claude_session`, exit 3), when its own environment or,
without a fake root, any parent process has a `CLAUDE*` or test-harness variable (sudo clears the
environment; an unreadable parent refuses too: `rootrename.gated_parent`, shared with `--retire-old-names`,
audit H2), and when not root). A second run changes nothing. `install.py --helper` over the old names runs this step first.

- Backs up the 8 old files (the service, the old bus `.service` / `.conf`, the old `.policy`, the four
  `win10fw-*` ufw profiles) to `/var/backups/nfua-firewall-root-rename/files/…` with `manifest.json`.
- Writes the new service, `io.github.nfuaos.Firewall1.service` / `.conf` and `io.github.nfuaos.firewall.policy`.
- Renames each `win10fw-<x>` ufw profile to `nfua-fw-<x>`, bytes unchanged (the shipped sharing / Phone Link
  ones and your own alike; your list in `~/.config/nfua/firewall/app-profiles/` is not
  touched). **A ufw rule names the profile's `[section]` (e.g. `Torrent Client`), never its file**, and no section
  changes, so every rule that uses one keeps working with nothing rewritten; old and new file are never both
  there (ufw would see each section twice). Proven with real ufw in the test sandbox (add a rule by app name,
  rename the files, `ufw show added` / `app info` / `app update` / `delete` by app name).
- Copies `/var/lib/win10firewall` to `/var/lib/nfua-firewall`, then renames the old one to
  `/var/lib/win10firewall.migrated-<date>` (never deleted).
- Removes the old service and its folder, the old bus `.service`, `.conf` and `.policy` (since H-02 no file
  starts the service under the old name; the 2026-11-25 run on this PC still left one, which
  `--retire-old-names` removes).
- Reloads the system bus configuration (polkit reads its folder by itself). Restarts nothing; never runs
  ufw, so the firewall stays as it is.

`--root-rename --undo` writes the old files back byte for byte (a profile whose ports you changed in the
window since keeps them), gives the old state folder its name back (with what changed since in the new
one), removes the new files and `/var/lib/nfua-firewall` (a copy stays in the backup folder). A plain
`install.py --undo` after the rename removes the new names and retires the rename record
(`manifest.uninstalled-<time>.json`), so a later `--root-rename --undo` brings nothing back. Test:
`tests/rootrename_test.sh` (fake root built from this PC's old-name files, read only: the live ones before
the real rename, after it the rename's own backup copies, else `tests/live-old`; never the live `nfua-fw-*`;
a trap `sudo`; real root files and the rename's backup compared before and after). `--root-rename --undo`
is refused while `--retire-old-names` is in effect (undo that first).

### Retire the old names (audit H-02, `retirenames.py`)

After the root rename the service owned its new AND its old bus name, and a `.service` file started it under
the old one: two activations at once could start two root services, and the copy that lost the new name
quit with a call in flight. Now the service owns and answers only `io.github.nfuaos.Firewall1` and asks
polkit only for the new ids; the window's client calls only the new name.

`sudo -n python3 <repo>/install.py --retire-old-names` (as root; `--dry-run` needs no root and changes
nothing). Refused from a Claude session (`nfua_common.installer.refuse_claude_session`), from a Claude
session or test harness anywhere in the process tree, outside a fake root unless run as root, and when
the service is not installed under the new names or is still installed under the old ones (run
`--root-rename` first).

- Backs up every file it removes or replaces to `/var/backups/nfua-firewall-retire-old-names/files/…`
  with `manifest.json` (the first copy of each file is kept on later runs).
- Removes the old bus files still there (`retirenames.old_bus_files()`: the old name's bus activation file
  in `/usr/share/dbus-1/system-services`, its bus policy in `/etc/dbus-1/system.d`, its polkit actions file
  in `/usr/share/polkit-1/actions`).
- Reinstalls the service, its `.service`, bus policy and polkit file from this folder (the same files
  `--root-rename` and `--helper` write) wherever they differ. The ufw profiles and ufw are not touched.
- Reloads the system bus configuration. Restarts nothing: a service still running idles out within a
  minute, the next call starts the new copy.

A second run changes nothing. `--undo` writes every backed-up file back byte for byte (with its mode),
removes what the step wrote where nothing was, and reloads the bus. Test: `tests/retirenames_test.sh`
(fake root only, trap `sudo` / `ufw`, real root files compared).

## Package (NFUA OS M3, 2026-11-28)
`install.py --system --destdir DIR` (contract K1) stages the package `nfua-firewall` (Architecture all;
`packaging/package.toml`): the code in `/usr/lib/nfua/nfua-firewall` (no tests, shots, docs, `system/`, the installer
and its rename steps), `/usr/bin/nfua-firewall`, both menu entries (firewall.cpl, wf.msc) and the icon in every
hicolor size, the root service as a packaged D-Bus service (plan 3.3): `/usr/libexec/nfua/nfua-firewall-service`
(byte copy of `service/fwservice.py`; the same name `paths.helper_path` gives in both layouts), activation
`/usr/share/dbus-1/system-services/io.github.nfuaos.Firewall1.service` (`Exec=/usr/bin/python3 -I -B
/usr/libexec/nfua/nfua-firewall-service`), bus policy in `/usr/share/dbus-1/system.d`, polkit actions in
`/usr/share/polkit-1/actions`, and the app's two ufw profiles `/etc/ufw/applications.d/nfua-fw-sharing` and
`nfua-fw-phonelink` (conffiles). Nothing enabled: the firewall stays as ufw has it (off on a fresh system).
`/var/lib/nfua-firewall` is made by the service at its first change; until then every network is Public (the
user marks the home network Private in the window; the user install's "default route's network starts Private"
step does not exist in the package). The user's own app profile list (`~/.config/nfua/firewall/app-profiles/`) is
installed only by `install.py --helper`, so it does not apply on NFUA OS. Depends: python3, python3-nfua-common,
python3-pyqt6, python3-gi, gir1.2-glib-2.0, ufw, polkitd, iproute2.
The window finds the service through `paths.helper_path` (`model.SERVICE_COPY`): this PC's
`/usr/local/libexec/nfua-firewall/` copy, the package's `/usr/libexec/nfua/` one on NFUA OS (where it always equals
the code's copy, so no "older" note). `install.py --helper` refuses with exit 2 where the package's service is
installed (`--status` then shows `"packaged"`). This PC (no package) installs, reports and undoes exactly as
before: `tests/system_stage_test.py` compares every user-install mode in a fake HOME and fake root with the stored
result of eee024f (`tests/data/user-install-eee024f.json`).
