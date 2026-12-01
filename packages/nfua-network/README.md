# Network Settings (`nfua-network`)

NFUA OS program for NetworkManager: the network status page, the adapter list (Network Connections), each
adapter's Status and Details, connection Properties with IPv4 / IPv6 properties (automatic or fixed address,
DNS, Advanced: more addresses, metric, DNS order, DNS suffixes), the wired link (speed and duplex, wake on magic
packet, MTU, network address), Wi-Fi (networks, connect with a key, hidden networks, known networks, forget,
auto-connect, metered), airplane mode, mobile hotspot (share the connection over Wi-Fi), VPN (import WireGuard / OpenVPN / other plugin files through
NetworkManager's own importers, connect, disconnect, remove), the session proxy (setup script or proxy server),
Network reset and a read-only network troubleshooter.

Python 3 + PyQt6 on the shell's library `nfua_common`; D-Bus through Gio (python3-gi). Not resident, no hotkey,
no autostart. No root helper of its own: NetworkManager asks polkit itself. Design and window list:
`<apps>/notes/nfua-network.md`.

## Use

```
nfua-network [--page status|ethernet|wifi|airplane|hotspot|vpn|proxy|adapters|reset]
nfua-network --import-vpn FILE                 Add a VPN connection from a file (opens the import dialog)
nfua-network --properties NAME|UUID|IFACE      Properties of a connection profile
nfua-network --details IFACE                   Status of an adapter
nfua-network --list [--json]                   devices, profiles, IP settings, link speed, Wi-Fi (read-only)
nfua-network --plan WHAT ... [--json]          what a change would write, and its warning (read-only)
nfua-network --status | --get KEY | --set KEY=VALUE [...] | --do refresh | --quit | --version
```

`--plan` words: `ipv4|ipv6 PROFILE [method=auto|manual|disabled] [address=A/P[,A/P]] [gateway=G|none]
[dns=auto|S1[,S2]] [search=a.example[,b]] [metric=auto|N]`, `rename PROFILE NAME`, `metered PROFILE on|off`,
`autoconnect PROFILE on|off`, `disable|enable|disconnect IFACE`, `airplane on|off`, `wifi on|off`,
`wifi-connect SSID [security=open|wpa-psk|sae|wep] [hidden=yes]` (a key is never taken on the command line),
`forget PROFILE`, `powersave PROFILE default|ignore|off|on`, `reset`, `hotspot on|off [name=NAME] [band=any|2.4|5]`, `vpn-import FILE [type=wireguard|openvpn|…]`, `proxy mode=none|manual|auto [address=HOST:PORT] [script=URL] [bypass=a,b]
[local=on|off]`. Exit codes 0 done, 1 refused / not running, 2 usage.

| key | values | default | what |
|---|---|---|---|
| `start_page` | `status`, `ethernet`, `wifi`, `airplane` | `status` | page the main window opens on |
| `adapters_view` | `tiles`, `details` | `tiles` | Network Connections: View (F2 / Rename always edits on the tile; renaming from Details does not change this) |
| `show_hidden_adapters` | `on`, `off` | `off` | list loopback and helper devices too |
| `refresh` (action) | | | read NetworkManager again |

Files: settings `~/.config/nfua/network/settings.json`; backups of a profile before every change
`~/.local/share/nfua/network/backup/<uuid>-<time>.gvariant` (never with a Wi-Fi key); one line per change in
`~/.local/share/nfua/network/changes.log`.

## Diagnose (read-only)
The troubleshooter (Status > Diagnose, Network Connections > Diagnose) checks one adapter: managed / enabled,
cable or Wi-Fi, address, gateway (one ping), DNS (one query to each of the adapter's DNS servers), Internet.
Since 2026-11-26 (audit H-26) every probe leaves through the adapter being diagnosed, so with two adapters the
answer of the other one never hides a problem: `ping -I <iface>` (an IPv6 link-local gateway as `fe80::1%<iface>`),
the DNS socket tied to the adapter (`SO_BINDTODEVICE`, no privileges needed on Linux 5.7+; when the kernel
refuses, bound to the adapter's own address only) and bound to the adapter's own address of the server's family.
Tests: `logic_diagnose_binding` in `tests/test_logic.py` (two stand-in adapters behind same-numbered routers, a
recording stand-in socket, a real query on the loopback adapter to a stand-in DNS server).

## Wi-Fi power saving and the country's Wi-Fi rules

Shown on the Wi-Fi page only when a Wi-Fi adapter exists (a PC without one shows nothing new, and `iw` is not run).

- **Power saving** (2026-11-26): per connection, NetworkManager's `802-11-wireless.powersave` (0 Use the system
  default, 3 On: saves battery, 2 Off: fastest replies / fewest drop-outs, 1 Leave it to the adapter's driver), for
  the network in use on the Wi-Fi page and for any known network in Manage known networks > Properties. The page
  explains the trade-off (battery against latency and drop-outs) and what "default" means here: NetworkManager's
  own `wifi.powersave` in its configuration (`[connection]` sections without a device match, later conf.d files
  win; built-in default "ignore"), read-only. Written with Update2 through this program's D-Bus client (polkit as
  for every profile change, a copy without secrets kept first, one change-log line); NetworkManager cannot reapply
  it to a connection in use, so it takes effect at the next connect and nothing is cut now (tier none). A value
  another tool wrote outside 0..3 keeps its own row. `--list --json` shows `powersave` on Wi-Fi profiles.
- **Country or region for Wi-Fi** (read-only): `iw reg get` (one netlink query, no privileges): the global domain
  and any adapter with its own (self-managed) domain; "World (00)" says that the world rules limit channels and
  signal strength, with a "Why it matters" text. **Change…** (2026-11-26, Wave C) asks the hardware setup's root
  helper `io.github.nfuaos.HwSetup1` (nfua-hwsetup `install.py --system` installs it on computers with Wi-Fi):
  `GetInfo` gives the countries the regulatory database knows and the country derived from the region / time
  zone, which the picker pre-selects ("World rules (00)" first, then every country by name); OK calls
  `SetRegdomain(code)` over the program's own D-Bus client (`nm.Client.call_service`, the same gate as every
  write) with interactive authorization: polkit asks the administrator password every time, the helper keeps
  the country in `/etc/modprobe.d/nfua-regdom.conf` and applies it with `iw reg set`; the page reads it again
  and a change-log line is written. Without the helper (activatable or running on the system bus) Change… stays
  greyed with "Changing the country needs the Hardware setup helper …"; with a gate (automation session, read-only)
  greyed with the gate's reason. No root code here: the helper belongs to nfua-hwsetup. Read again only when the
  adapter's state changes (a router can hand over its country). `--list` / `--list --json` (`regdomain`) show it
  when a Wi-Fi adapter exists. Tests use a stand-in `iw` (`$NFUA_NETWORK_IW`, honoured only inside a harness;
  the real `iw` is never run there), a stand-in NetworkManager configuration tree (`$NFUA_NETWORK_NMCONF`) and a
  stand-in helper on the private system bus (`tests/fakehwhelper.py`: GetInfo, SetRegdomain, denied / dismissed /
  invalid / automation answers).

## Airplane mode

The switch is the shell's one Airplane mode, `nfua_common.airplane` (library 0.2.34; the Action Center tile and the
taskbar flyout use the same, so the three agree): the radios' state is saved first (one snapshot for the shell,
`~/.local/share/nfua/shell/airplane.json`), then the kernel's radios (Wi-Fi, Bluetooth, mobile broadband:
`rfkill block all`, no root where /dev/rfkill is the seat's) AND NetworkManager's Wi-Fi / mobile broadband switches
go off. Off brings back only what was on before. NetworkManager is switched over this program's own D-Bus client
(`actions.RadioSwitches`: the gate, polkit and the test bus apply; nmcli is never run). The switch reads on when
every kernel radio is soft-blocked, or, on a PC without kernel radios, when both NetworkManager switches are off.
The red warning (airplane mode while the connection in use is wireless) stays this program's own; the page's own
Wi-Fi / mobile broadband switches warn the same way when that radio carries the connection in use (No puts the
switch back, nothing is sent). Needs
nfua_common 0.2.34 (`wire.LIBRARY`, checked at every start).

## How a change happens

- Every write goes through NetworkManager's D-Bus API (Update2 to disk, Reapply / ActivateConnection,
  Deactivate, Device Autoconnect, WirelessEnabled / WwanEnabled, AddAndActivateConnection, Delete) with
  interactive authorization: polkit asks for the password where its rules say so.
- **Keep or revert**: a change to a connection in use (IP settings, link settings, Disable of the adapter that
  carries the connection) first makes a NetworkManager checkpoint with a rollback timeout (countdown + 15 s),
  then writes. "Keep these network settings?" counts down 30 s; Keep destroys the checkpoint, Revert / Esc /
  closing / no answer rolls back. If this program dies, NetworkManager rolls back by itself. Without the
  checkpoint permission (no password given) the saved copy of the profile is put back instead.
- **Warnings** (full control with warnings): red when the change can cut the connection in use, yellow for
  DNS-only changes on it; No / Cancel is the default. No hard blocks.
- **Automation sessions are read-only**: any agent-session marker variable in this process or a parent greys every change
  (banner says why); `--list` / `--plan` show everything. Inside a test harness the real system bus is refused,
  reads included; only the stand-in on the test's private bus may be changed.

## Proxy

Written to two places, both read back: GSettings `org.gnome.system.proxy` (GIO / libproxy programs) and the
sign-in variables `~/.config/environment.d/60-nfua-proxy.conf` (`http_proxy`, `https_proxy`, `ftp_proxy`,
`no_proxy` and upper-case twins: web browsers on Xfce, command-line tools; read at the next sign-in). A setup
script (PAC) only goes to GSettings (variables cannot hold one). Every save keeps the previous settings in
`backup/proxy-<time>.json`; "Restore the previous proxy settings" puts them back exactly. A yellow confirmation
before a proxy is switched on.

## VPN

VPN page > Add a VPN connection (or `--import-vpn FILE`): the file is read by NetworkManager's own importers, the
code `nmcli connection import` runs: `nm_conn_wireguard_import` for WireGuard, the installed VPN plugin's import
(OpenVPN, OpenConnect, PPTP … whatever `/usr/lib/NetworkManager/VPN/*.name` lists) for the rest. libnm is called
through ctypes in a short child process (no libnm GObject bindings needed; a plugin crash cannot take the window
with it). The result is normalized as nmcli does (type, uuid, name) and never connects on its own. Inline OpenVPN
certificates land where the plugin puts them (`~/.local/share/networkmanagement/certificates/nm-openvpn/`).

Passwords: a password typed in the dialog is saved by NetworkManager (password-flags 0, readable only by the
system), as nmcli keeps a password it is given. "Ask for it when connecting" keeps the importer's flags
(agent-owned): that needs a NetworkManager secret agent, which also is what keeps such passwords in the keyring;
this desktop does not run one yet, and the dialog says so. Private and preshared WireGuard keys, VPN passwords:
never in a backup, log or `--plan` output. Connecting a VPN that takes all traffic asks first (yellow);
Disconnect undoes it.

## Mobile hotspot

Page "Mobile hotspot" (`--page hotspot`): the profile `Hotspot` is what `nmcli device wifi hotspot` makes:
802-11-wireless mode `ap`, IPv4 `shared` (NetworkManager's NAT + DHCP, 10.42.0.1/24), IPv6 off, WPA2-Personal
(RSN / CCMP), the key kept by NetworkManager (psk-flags 0), never automatic. Edit network info: name (the computer's
name by default), a suggested 12-character password, band any / 2.4 / 5 GHz; checked before saving. Needs a Wi-Fi
adapter with access point mode (`WirelessCapabilities` AP bit) and Wi-Fi on; otherwise the switch is greyed with
the reason. Turning it on while Ethernet carries the connection: no warning. On the very Wi-Fi adapter that carries
the connection: red warning + checkpoint + 30 s countdown (Revert = that Wi-Fi back). Connected devices: read from
NetworkManager's dnsmasq leases (`/var/lib/NetworkManager/dnsmasq-<iface>.leases`, read-only), "N of 8".

## Password agent (`nfua-network --agent`)

A resident process (autostarted at sign-in by `~/.config/autostart/nfua-network-agent.desktop`) registered with
NetworkManager's AgentManager as `io.github.nfuaos.NetworkAgent1`. NetworkManager asks it when a connection needs
a secret it does not keep itself (flags agent-owned or not saved): Wi-Fi keys, VPN passwords, 802.1X passwords,
WireGuard keys, mobile broadband PINs.

- GetSecrets: only the setting asked for, only its agent-owned / not-saved keys. The keyring first (unless
  NetworkManager says the last answer was wrong), then a password window if NetworkManager allows interaction
  ("The password was not accepted" on a retry; Remember it = keep in the keyring; not offered for ask-every-time
  keys). Cancel answers UserCanceled; CancelGetSecrets closes the window.
- SaveSecrets / DeleteSecrets: agent-owned secrets into / out of the keyring.
- Keyring: the Secret Service (gnome-keyring here), only under NetworkManager's own schema
  `org.freedesktop.NetworkManager.Connection` with `connection-uuid`, `setting-name`, `setting-key`, so entries of
  other agents are found and ours are found by them. One entry is read at a time; nothing lists or exports it; a
  locked keyring is unlocked through its own prompt.
- No secret in a log, a status or an error text. Zero work while idle (no timers).
- `nfua-network --agent-status` (JSON: running, pid, registered, identifier, pending [{connection, setting,
  since}], answered, keyring), `--agent-stop` (asks it to quit; it unregisters), `--agent-restart` (as the
  systemd user unit `nfua-network-agent` with the session environment).
- Refused in an automation session and inside a test harness unless both buses are the test's stand-ins.
- VPN import offers, when the agent runs: keep the password in my keyring (agent-owned), save it for this
  computer (NetworkManager keeps it), or ask every time (not saved).

## Network reset

Status > Network reset (`--page reset`): every saved connection except loopback is deleted, each Ethernet port
gets a fresh automatic profile (connected at once when a cable is in), Wi-Fi and mobile broadband on, every
adapter enabled, the proxy off. Before that: a typed confirmation (RESET), every profile saved without its
secrets in `backup/reset-<time>/` (plus the proxy, radios and adapter states), and a NetworkManager checkpoint over
all adapters with DELETE_NEW_CONNECTIONS. Then a 60 s countdown: Keep, or Revert / no answer = rollback plus the
saved copy (every old profile comes back with its uuid, passwords included: during the countdown they are held in
memory only, never on disk). The dialog names, before RESET is typed, the connections whose password will be
asked again after a later restore. Later, "Restore
settings saved before a reset" adds every profile of the newest copy that is missing.

The kernel's radio blocks (2026-11-26): a reset also clears every SOFT rfkill block (Airplane mode through
`nfua_common.airplane`, or `rfkill block` by hand): `rfkill unblock <index>` for each soft-blocked radio only (the
library's runner; read through `airplane.radios()`), then the shell's airplane snapshot is dropped (airplane mode is
off after a reset, so a later Airplane mode off cannot "restore" a state from before it). A HARD block (a hardware
switch or key) is never touched and cannot be lifted by software: the plan, the dialog's steps and the Keep window
name it ("a hardware switch keeps Wi-Fi phy1 off"), the result (`pend.rfkill`: unblocked / failed / hard) reports it,
and a journal line `network reset  radios  unblocked …` follows the reset's own `network reset  all  done` line. A
radio with both blocks loses only the soft one. The backup's manifest keeps the soft-blocked radios and the
snapshot: Revert (and a later restore) block those radios again and put the snapshot back when none is saved now.
`--plan reset` lists the step (`rfkill`: unblock / hard / writes). The library's `airplane.off()` was not used: it
also switches NetworkManager through `RadioSwitches` (whose Wi-Fi errors abort, unlike the reset's own radio step),
unblocks with `all`, and has no public way to drop the snapshot.

## Tests

`nfua-shell --test network` (or `--tree <apps>/nfua-network-dev`), never by hand. `tests/all.sh`:
logic (forms, checks, plans, Wi-Fi rules, gate, link facts, backups), bus (the backend against the stand-in
NetworkManager `tests/fakenm.py` on a private dbus-daemon: DHCP <-> static with keep / revert, rollback on
time-out, no checkpoint permission, rejected input, Wi-Fi wrong key / right key / hidden / forget, airplane mode,
Disable / Enable, hot-plug, Wi-Fi power saving (Update2 of a uint32, no reconnect, refusals, polkit no), proxy write / undo, hotspot (create, on, clients, password, Wi-Fi revert, adapters that
cannot), Network reset with keep / revert / restore (and its rfkill step: soft blocks cleared, hard blocks left,
stand-in rfkill over a stand-in /sys/class/rfkill), VPN import through
the real libnm importers on neutral sample files + connect / disconnect on the stand-in, NetworkManager not
running, the gate), cli, gui (hidden screen at 2x, pictures of
every window in both looks into `shots/`), fit (every window and dialog on a hidden 1366x768 screen at 100 %), agent (the password agent between the stand-in NetworkManager and a
stand-in keyring `tests/fakekeyring.py`, each on its own private bus; never the real keyring or NetworkManager),
20 quick starts, and a read-only fingerprint of the real
NetworkManager and proxy settings before / after (must be unchanged). Tests use a memory GSettings backend
(`NFUA_NETWORK_GSETTINGS=memory`); anything else is refused inside a harness.

## Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-network` (architecture all) under DIR and nothing
else (no home folder, no icon stamp; `packaging/package.toml` has the control fields): the code in
`/usr/lib/nfua/nfua-network/` (no tests, docs, shots, installer), `/usr/bin/nfua-network`, the menu entry with
its Network Connections action, the password agent's entry `/etc/xdg/xdg-nfua/autostart/nfua-network-agent.desktop`
(`OnlyShowIn=XFCE;`: the NFUA session only; it replaces the stock applet's agent) and the bundled multi-size
app icons (`assets/icons/nfua-network-center-*.png`) in hicolor. The user install (`install.py`, `--undo`, `--status`) is unchanged. Test: `tests/test_system_stage.py`
(step `stage` of `tests/all.sh`).

## Icon slots (`assets/slots.json`)

The user's Tray-Net pictures (assigned 2026-11-20) draw the wired / Wi-Fi / airplane slots: copies of
`Taskbar & Tray/Tray-Net/svg-tintable/<name>.svg` in `icons/net/svg-tintable/` (sha256 in `icons/net/SOURCE.txt`),
drawn in the look's ink with the badge colours as drawn; no drawn fallback for them. Which state picks which slot:
`look.adapter_slot()` (tiles: cable out / disabled -> disconnected, connected without Internet (NM's none / portal /
limited) -> the -warn picture), `look.link_slot()` (Status page middle node: nothing connected -> status-link,
wired / wired-warn, Wi-Fi by its bars wifi-N / wifi-N-warn), `look.wifi_slot()` (Wi-Fi list: secured -> wifi-N-lock).
The other slots have no user art yet: the library's free fallback set draws them (tinted with the look).

| slot | where | sizes | picture |
|---|---|---|---|
| `network.app` | window icon of Network Settings and Network Connections; desktop file | 16, 22, 24, 32, 48, 64, 128, 256, 512 | `assets/icons/nfua-network-center` |
| `network.nav-status` | left list of the main window: Status | 16, 20 | fluent:globe |
| `network.nav-ethernet` | left list: Ethernet | 16, 20 | Tray-Net `wired` |
| `network.nav-wifi` | left list: Wi-Fi | 16, 20 | Tray-Net `wifi-4` |
| `network.nav-airplane` | left list: Airplane mode | 16, 20 | Tray-Net `airplane` |
| `network.nav-hotspot` | left list of the main window: Mobile hotspot | 16, 20 | fluent:share_android |
| `network.nav-vpn` | left list of the main window: VPN | 16, 20 | fluent:shield_lock |
| `network.nav-proxy` | left list of the main window: Proxy | 16, 20 | fluent:globe_desktop |
| `network.status-pc` | Status page picture: this computer | 48, 64 | fluent:desktop |
| `network.status-link` | Status page middle node when nothing is connected (connected: the adapter's wired / wired-warn slot or network.wifi-N / wifi-N-warn) | 32, 48 | Tray-Net `disconnected` |
| `network.status-internet` | Status page picture: Internet reached | 48, 64 | fluent:globe |
| `network.status-no-internet` | Status page picture: no Internet | 48, 64 | fluent:globe_off |
| `network.adapter-ethernet` | Network Connections tile + Ethernet page + Status page (middle node, adapter card): wired adapter, cable in, Internet | 16, 32, 48 | Tray-Net `wired` |
| `network.adapter-ethernet-warn` | Network Connections tile + Ethernet page + Status page (middle node, adapter card): wired adapter, cable in and connected, no Internet (none / limited / sign-in page) | 16, 32, 48 | Tray-Net `wired-warn` |
| `network.adapter-ethernet-off` | Network Connections tile + Ethernet page: wired adapter, cable out or disabled | 16, 32, 48 | Tray-Net `disconnected` |
| `network.adapter-wifi` | Network Connections tile + Status page adapter card: Wi-Fi adapter, on | 16, 32, 48 | Tray-Net `wifi-4` |
| `network.adapter-wifi-warn` | Network Connections tile + Status page adapter card: Wi-Fi adapter connected, no Internet (none / limited / sign-in page) | 16, 32, 48 | Tray-Net `wifi-4-warn` |
| `network.adapter-wifi-off` | Network Connections tile: Wi-Fi adapter, off or disabled | 16, 32, 48 | Tray-Net `disconnected` |
| `network.adapter-vpn` | Network Connections tile: VPN / tunnel | 32, 48 | fluent:lock_closed |
| `network.adapter-other` | Network Connections tile: bridge, bond, virtual and other adapters | 32, 48 | fluent:router |
| `network.wifi-4` | Wi-Fi list (open network) + Status page middle node (Wi-Fi with Internet): 4 of 4 bars | 16, 20, 24, 32 | Tray-Net `wifi-4` |
| `network.wifi-3` | Wi-Fi list (open network) + Status page middle node (Wi-Fi with Internet): 3 of 4 bars | 16, 20, 24, 32 | Tray-Net `wifi-3` |
| `network.wifi-2` | Wi-Fi list (open network) + Status page middle node (Wi-Fi with Internet): 2 of 4 bars | 16, 20, 24, 32 | Tray-Net `wifi-2` |
| `network.wifi-1` | Wi-Fi list (open network) + Status page middle node (Wi-Fi with Internet): 1 of 4 bars | 16, 20, 24, 32 | Tray-Net `wifi-1` |
| `network.wifi-0` | Wi-Fi list (open network) + Status page middle node (Wi-Fi with Internet): 0 of 4 bars | 16, 20, 24, 32 | Tray-Net `wifi-0` |
| `network.wifi-4-lock` | Wi-Fi list: secured network, 4 of 4 bars | 16, 20, 24 | Tray-Net `wifi-4-lock` |
| `network.wifi-3-lock` | Wi-Fi list: secured network, 3 of 4 bars | 16, 20, 24 | Tray-Net `wifi-3-lock` |
| `network.wifi-2-lock` | Wi-Fi list: secured network, 2 of 4 bars | 16, 20, 24 | Tray-Net `wifi-2-lock` |
| `network.wifi-1-lock` | Wi-Fi list: secured network, 1 of 4 bars | 16, 20, 24 | Tray-Net `wifi-1-lock` |
| `network.wifi-0-lock` | Wi-Fi list: secured network, 0 of 4 bars | 16, 20, 24 | Tray-Net `wifi-0-lock` |
| `network.wifi-4-warn` | Status page middle node: Wi-Fi connected, no Internet, 4 of 4 bars | 32 | Tray-Net `wifi-4-warn` |
| `network.wifi-3-warn` | Status page middle node: Wi-Fi connected, no Internet, 3 of 4 bars | 32 | Tray-Net `wifi-3-warn` |
| `network.wifi-2-warn` | Status page middle node: Wi-Fi connected, no Internet, 2 of 4 bars | 32 | Tray-Net `wifi-2-warn` |
| `network.wifi-1-warn` | Status page middle node: Wi-Fi connected, no Internet, 1 of 4 bars | 32 | Tray-Net `wifi-1-warn` |
| `network.wifi-0-warn` | Status page middle node: Wi-Fi connected, no Internet, 0 of 4 bars | 32 | Tray-Net `wifi-0-warn` |
| `network.wifi-hidden` | Wi-Fi list: the Hidden network row | 16, 20, 24 | fluent:wifi_settings |
| `network.show-key` | password field: show characters (eye) | 16 | fluent:eye |
| `network.warning` | red / yellow warning dialogs, problem rows of Diagnose | 16, 32 | fluent:warning |
| `network.ok` | Diagnose: a check that passed | 16 | fluent:checkmark_circle |
| `network.fail` | Diagnose: a check that failed | 16 | fluent:dismiss_circle |
| `network.tool-disable` | Network Connections toolbar: Disable / Enable | 16 | fluent:plug_disconnected |
| `network.tool-diagnose` | Network Connections toolbar: Diagnose | 16 | fluent:stethoscope |
| `network.tool-rename` | Network Connections toolbar: Rename | 16 | fluent:rename |
| `network.tool-status` | Network Connections toolbar: View status | 16 | fluent:info |
| `network.tool-properties` | Network Connections toolbar: Change settings | 16 | fluent:settings |
