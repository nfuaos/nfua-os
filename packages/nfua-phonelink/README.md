# Phone Link (`nfua-phonelink`)

NFUA OS Phone Link: the phone's notifications, files, links, clipboard and "find my phone" on the
PC. The phone runs the free open-source companion app named in `nfua_phonelink/interop.py`
(`PHONE_APP_NAME`); the PC side is our own client of its LAN protocol. No packages are installed
for it (user choice, 2026-11-20): Python 3, PyGObject / Gio TLS (GnuTLS), python3-cryptography.

Brief: `<apps>/notes/briefs/nfua-phonelink.md`. Notes + handoff: `<apps>/notes/nfua-phonelink.md`.
Work happens in `<apps>/nfua-phonelink-dev` (branch `dev`); the coordinator fast-forwards `main`.

## State

| milestone | what | state |
|---|---|---|
| 1 core | discovery, TLS links, pairing, pinned certificates, payloads, read-only CLI | done |
| 2 daemon | notifications into Notification Center, files, links, clipboard, find my phone, battery, D-Bus `io.github.nfuaos.PhoneLink1`, `--send FILE...` | done |
| 3 window | devices, pairing with the key, send files, ring, switches, the reply box; installer, autostart, icon slots, `--restart` | done |

## How the protocol works (version 8, as the phone app speaks it)

- **Discovery**: each side sends its identity (JSON, one line) as a UDP datagram to port 1716:
  broadcast, plus the last known address of every paired phone. Whoever hears it opens TCP to the
  `tcpPort` it names (1716-1764).
- **mDNS** (`proto/mdns.py`, through the running avahi over the system D-Bus; no package): we
  announce `_kdeconnect._udp` named by our device id on our TCP port with TXT `id`, `name`,
  `type=desktop`, `protocol=8`, and browse for the same type. The iOS app finds PCs only this way
  (iOS drops broadcasts) and then sends its identity as a UDP datagram to the announced address and
  port; a phone we find is dialled by TCP as after an announcement (same checks). A phone that does
  not answer a resolve (asleep) is tried again quietly after 5, 15, 45 and 120 s. In a test
  harness only a stand-in avahi on the private bus is used (`$NFUA_PHONELINK_AVAHI_BUS`), else none.
- **Typed address** (`--connect ADDRESS`, D-Bus `AddAddress`, the field on the help page): our
  identity goes to that address now and at every look; the phone there connects back. Local
  network addresses only; kept in `settings.json` (`addresses`).
- **Roles turned round**: the side that opened TCP sends its identity in plain text (with
  `targetDeviceId` / `targetProtocolVersion`), then becomes the **TLS server**; the side that
  accepted TCP is the TLS client. TLS 1.2 or newer, client certificate required.
- **Identity inside TLS**: both sides send their identity again; only that one counts. It must
  keep the same id and protocol version, and the certificate's common name must be the id.
- **Certificates**: self-signed. Ours: EC P-256, common name = our device id, valid from a year
  ago for ten years (`proto/certs.py`). A paired phone's certificate is **pinned**: during the
  handshake any other certificate under its id is refused (`cert-changed` event).
- **Pairing**: `kdeconnect.pair {"pair": true, "timestamp": secs}` asks, `{"pair": true}`
  accepts, `{"pair": false}` refuses / cancels / unpairs; 30 s to answer; requests more than
  30 min off our clock are refused. Both screens show the same 8-character key: SHA-256 of both
  public keys (SubjectPublicKeyInfo DER, larger first) plus the request time in decimal.
- **Payloads** (files, icons): the sender listens on a free port in 1739-1764 and names it in
  the packet (`payloadSize`, `payloadTransferInfo.port`); the receiver connects; normal TLS roles;
  both sides check the pinned certificate; exactly `payloadSize` bytes count.

## Real phones

| when | phone | result |
|---|---|---|
| 2026-11-20 ~03:04 | iPhone, the phone app for iOS (protocol 8) | **first real pairing worked**: found over mDNS, paired from the phone with the key, battery shown (80 %) |
| 2026-11-20 ~05:20 | the same iPhone, in use | the user: "iphone with phone link works"; no problem reported |

What the iOS app offers (its identity, 2026-11-20): battery, clipboard (both ways, also at connect), find my
phone (both ways), ping, files / links / text (both ways). It also offers presenter, remote input and run
commands, which Phone Link does not build on purpose. It has no notifications or messages: iOS gives no app
access to them. Tried on the real iPhone: pairing and battery by us; everyday use by the user, who reports
that it works (no feature-by-feature list yet; add one here when a problem or a detail comes up).

What the real iPhone taught (both fixed, both now in the tests):
- The iOS app finds PCs only over mDNS (iOS drops broadcasts): hence `proto/mdns.py`.
- It sends OUR device id as the TLS server name (SNI); GnuTLS refuses a server name with `_`, so our id is
  32 hex digits (an older id is converted once).

## Security rules

- Only addresses on the local network may talk to us (private / link-local / unique-local).
- A device that is not paired may send pairing packets only; anything else is dropped, and after
  50 such packets its link is closed. Pairing needs an explicit call (the user's click).
- A second device that claims an id which is linked right now, with another certificate, is
  refused: it can never take over a pairing in progress. The certificate pinned at pairing is
  the one the verification key was made with.
- Limits: identity lines 8 KB, packet lines 16 MB (longer ones are dropped, the link stays),
  payloads 64 GiB, 16 unpaired links, one connection per address / id per half second,
  identity within 5 s, handshake within 10 s.
- Received payloads are written as `NAME.part` (0600), renamed when complete, never over an
  existing file; short payloads leave nothing behind. Nothing is fetched unless a handler asks.
- Files: `~/.config/nfua/phonelink/` (0700): `identity.json`, `certificate.pem`,
  `private.pem` (0600), `devices.json` (0600).
- **Claude gate**: pairing, unpairing, sending and pinging are refused when any `CLAUDE*`
  variable is set. `--status` and `--list --json` work everywhere and create nothing.
- Not built on purpose: running commands, remote input, browsing the phone's files.

## Features (milestone 2)

| feature | from the phone | to the phone |
|---|---|---|
| notifications | cards in Notification Center: `App · Phone` as the app, the phone's icon as picture; new ones pop up, the ones already there at connect go in quietly, an update replaces its card; at most 3 buttons: Reply (messaging apps) + the app's own actions (its own "Reply" not twice); a click on the card opens Phone Link on that phone; the phone app's icon is also the card's app icon (group and toast header); a button press or click is never taken as a dismissal (Notification Center closes the card right after it), except on resident cards; dismissing here dismisses on the phone (option), the phone dismissing closes it here | dismiss, action, reply |
| files | to Downloads (or the chosen folder) under a safe name (no folders, not hidden, no control or direction marks, 200 bytes), never over an existing file, never opened by themselves (card: Open / Open folder; a click shows it in its folder), refused without free space | one after another, totals first |
| links | `http` / `https` open in the browser (option); every other kind only shows as text with Copy | any link |
| text | card with Copy | text, the clipboard on request |
| clipboard | lands in this PC's clipboard (option) | what is copied here goes out (option); a password manager's secret (`interop.SECRET_CLIPBOARD_TARGET`) never; no echo |
| find my phone | this PC rings (sound in a loop, 60 s) with a Stop card; a second request stops it | Ring |
| battery | charge in the device list, one low-battery note per discharge | |
| ping | card | Ping |
| pairing | card "Pair with NAME?" with the key, Pair / Refuse (dismissing refuses; a click opens Phone Link) | |

Options (`settings.json`, `SetOption` over D-Bus): `notifications`, `dismiss_on_phone`, `files`,
`open_links`, `clipboard_from_phone`, `clipboard_to_phone`, `battery_low`, `ring_seconds`,
`downloads`.

## The daemon and its D-Bus API

`nfua-phonelink --daemon`: one GLib main loop for the network, the features and the API; one copy
per session (the bus name), quits at once on SIGTERM / SIGINT / SIGHUP, refuses to start from a
Claude session. Log: `~/.cache/nfua/phonelink/daemon.log`.

Session bus `io.github.nfuaos.PhoneLink1`, object `/io/github/nfuaos/PhoneLink1`, interface of the
same name: `Status`, `Devices` (JSON), `Pair`, `AcceptPair`, `RefusePair`, `Unpair`, `Ring`,
`StopRinging`, `SendFiles(device, paths)`, `SendText`, `SendUrl`, `SendClipboard`,
`Reply(device, reply_id, message)`, `Ping`, `Refresh`, `SetOption(key, value)`, `SetName`;
signal `Event(kind, json)`. Errors `io.github.nfuaos.PhoneLink1.Error.{Refused, NoSuchDevice,
NotReachable, NotPaired, NoSuchFile, Invalid, Failed}`.

**Claude gate on D-Bus**: every call but `Status` / `Devices` is refused when the CALLING process
has CLAUDE* variables in `/proc/<pid>/environ`, or when that cannot be read (fails closed).
Notification buttons are taken only from the real owner of `org.freedesktop.Notifications`.

Adapters (`adapters.py`): Notification Center over D-Bus, the X clipboard through GTK 3, the ring
sound through `pw-play` (`paplay`), opening through `xdg-open`; in a test harness only stand-ins
named by `$NFUA_PHONELINK_PLAYER`, `$NFUA_PHONELINK_OPEN`, `$NFUA_PHONELINK_LAUNCH` run.

Command line: `--send FILE... [--to ID]`, `--ring [ID]`, `--refresh`, `--status` (asks the
daemon when it runs). `--status --json` follows the `nfua_common.cli` convention: exit 0 either way,
`"running": true` + `"pid"` (the bus name owner's process) when the daemon answered, `"running": false`
+ `"pid": null` when it does not run (paired phones then come from the files; the text form says
`(not running)`), so `nfua-shell --status` reads a stopped daemon as down, not as up. `--reply` (the reply box behind the Reply button) comes with milestone 3.

## The window (milestone 3)

`nfua-phonelink` (one window per session; a second start shows it: `--settings`, `--device ID`).
PyQt6, model B (Qt's scaling off, sizes x the session scale), dark / light following the shell,
access keys, every text through `_()`. It talks to the daemon only through D-Bus, asynchronously
(`ui/client.py`), and is read-only in a Claude session (banner, every action off).

| page | what |
|---|---|
| devices (left) | paired phones and phones nearby that are not paired, with their state and battery; Look for phones, How to connect, Settings |
| help | the phone app's name and stores (`interop`), this PC's name as the phone shows it, the key, the limits of some phones (said without brand names), Allow through the firewall... |
| device | Pair (shows the key; Cancel), a phone asking to pair (the key; Pair / Refuse), Send files... / Send clipboard / Ring phone, transfers with progress, Unpair (asks, No is the default) |
| settings | this PC's name (Rename), the seven switches, the folder for received files, the firewall button, this PC's key fingerprint |
| offline | the daemon is not running: Start Phone Link (the user unit nfua-phonelink); the real program starts it by itself when the window opens |

The reply box (`--reply DEVICE --reply-id ID [--app] [--title] [--text]`, started by a
notification's Reply button): the message, a text field, Send (Ctrl+Enter), Cancel.

"Allow through the firewall..." only opens the firewall's Allowed apps page filled in
(`--page apps --allow-port any/1714-1764 --name "Phone Link"`); nothing changes until the user
clicks Add there.

Icon slots (`assets/slots.json`; free fallbacks until the user assigns sources):

| slot | sizes | where |
|---|---|---|
| phonelink.app | 16 24 32 48 | window, taskbar button, menu / launcher |
| phonelink.phone | 32 48 | device list, device page |
| phonelink.tablet | 32 48 | device list, device page |
| phonelink.send | 16 24 | Send files |
| phonelink.clipboard | 16 24 | Send clipboard |
| phonelink.ring | 16 24 | Ring phone |
| phonelink.refresh | 16 24 | Look for phones |
| phonelink.firewall | 16 24 | Allow through the firewall |
| phonelink.settings | 16 24 | Settings link |

## Install (user space only)

`python3 install.py` (`--status`, `--undo`): launcher `~/.local/bin/nfua-phonelink`, menu entry,
icon, autostart `nfua-phonelink-daemon.desktop` running `nfua-phonelink --start` at sign-in (the
daemon as the user unit `nfua-phonelink`). It starts nothing itself. With no paired phone
(`devices.json` missing or empty) `--start` exits 0 at once (audit H-40: no idle daemon of ~68 MB on
a PC without a phone); opening the window starts the daemon on demand (`window.Main(start_on_open=True)`
in the real program; not in read-only mode or a Claude session), so the first pairing works from the
window, and from the phone while the window has been opened once this session. After a pairing the
next sign-in starts it as before. `nfua-phonelink --restart`
quits the daemon and starts it again as the unit with the desktop session's environment (works
from a Claude session: it is how the shell deploys; it changes no data). No D-Bus activation
file: the daemon runs as the unit, never as a child of the bus.

## Wire names

The protocol's packet types (`kdeconnect.*`), the mDNS service type and the phone app's name are
interop identifiers (coordinator OK, 2026-11-20). They live in ONE file each:
`nfua_phonelink/proto/names.py` (wire) and `nfua_phonelink/interop.py` (what the user sees).
Window titles, menus, file names, D-Bus names and folders use our own names only.

## Layout

| file | what |
|---|---|
| `run.py` | the window, `--reply`, `--daemon`, `--start`, `--restart`, `--status`, `--list --json`, `--send`, `--ring`, `--refresh` |
| `install.py` | launcher, menu entry, icon, autostart (user space) |
| `nfua_phonelink/ui/` | `window.py` (the window), `reply.py` (the reply box), `client.py` (D-Bus, async), `look.py`, `app.py` (start, single instance, signals) |
| `nfua_phonelink/__init__.py` | app name constants (`DISPLAY_NAME` is the one place of "Phone Link") |
| `nfua_phonelink/interop.py` | the phone app's name and stores |
| `nfua_phonelink/safety.py` | Claude gate, test fence |
| `nfua_phonelink/settings.py` | options, the Downloads folder, the icon cache |
| `nfua_phonelink/texts.py` | `_()` (gettext domain `nfua-phonelink`) |
| `nfua_phonelink/service.py` | engine + plugins + adapters; what the API calls |
| `nfua_phonelink/plugins/` | ping, battery, notifications, share, clipboard, findmyphone |
| `nfua_phonelink/adapters.py` | the real desktop: notifications, clipboard, ringing, opening, reply box |
| `nfua_phonelink/dbus_api.py` | the session D-Bus API and its caller gate |
| `nfua_phonelink/daemon.py` | the resident main loop |
| `nfua_phonelink/proto/names.py` | packet types, ports, limits |
| `nfua_phonelink/proto/packet.py` | packets, strict parsing, line splitting |
| `nfua_phonelink/proto/identity.py` | ids, names, identity packets, allowed addresses |
| `nfua_phonelink/proto/certs.py` | our certificate, fingerprints, the verification key |
| `nfua_phonelink/proto/store.py` | the files on disk |
| `nfua_phonelink/proto/lan.py` | UDP discovery, TCP, the TLS handshake in both roles |
| `nfua_phonelink/proto/link.py` | a live link: packet lines in, queued writes out |
| `nfua_phonelink/proto/payload.py` | payload upload / download |
| `nfua_phonelink/proto/engine.py` | devices, pairing, handlers, events |

The engine runs on the GLib main loop (Gio async calls only, no threads), so the daemon can run
it under Qt's GLib event dispatcher.

## Tests

`bash tests/all.sh` (through the harness; `ONLY=units,link,plugins,daemon,dark,light,signals,fit,place,install`),
about 80 s:

- `test_units.py` (79): packets, line splitting, identities, addresses, certificates, the key
  (checked against the phone app's own way, EC and RSA), the store, the fence, the gate, the CLI,
  the NOT TESTED rule.
- `test_link.py` (94): the client against `tests/fake_phone.py`, a stand-in phone written apart
  on purpose (Python's ssl / OpenSSL, TLS 1.2, blocking threads, the Android app's order of
  things, knobs to misbehave, a slow reader), over real sockets and real TLS. Runs inside its own
  user + network namespace (`tests/netns.py`): only loopback exists, the PC is 127.0.0.1, phones
  127.0.0.2 / .3.
- `test_plugins.py` (94): every feature against the stand-in phone with stand-in adapters
  (`tests/netrig.py`).
- `gui_test.py dark|light` (52 each): the window and the reply box at scale 2 on a hidden 4K
  screen against the real daemon (started by the window's own Start button) and stand-in phones
  inside the namespace; pictures in `shots/<page>-<mode>.png`.
- `signal_test.py` (16): the window hands over to the open one and quits idle at once on
  SIGTERM / SIGINT / SIGHUP; the reply box too.
- `install_test.sh` (16): install, status, launcher, undo in the sandbox home.
- `fit_test.py` (13): on a hidden 1366x768 screen at 100 % with a stand-in client: every page and
  every device state (a 32-character name of the widest letter), the reply box fit the work area;
  the help page names no phone brand outside `interop`; a file name in the transfer list is plain
  text (labels never read HTML).
- `test_daemon.py` (59): the real daemon process on the harness's hidden screen and private bus
  (inside the namespace, started again there so the caller gate can read its callers), a
  stand-in notification server, the real X clipboard (`tests/clip_owner.py` owns it with or
  without the secret mark), stand-in programs; `--restart` (also from a Claude session); ends with
  SIGTERM (< 2 s).

When the system forbids unprivileged user namespaces, the network tests print NOT TESTED and
count nothing (they never run on the real network).

Nothing in the tests reaches the real network, a real phone or the real settings; each test
checks that the real Phone Link folders are unchanged.
