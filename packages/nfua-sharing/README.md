# nfua-sharing: network folder sharing

Right-click a folder > **Give access to** > Specific people... / Remove access, Properties >
**Sharing** (Advanced Sharing, Permissions), and the Control Panel page **Advanced sharing
settings** (Network discovery, File and printer sharing, Public folder sharing, Password protected
sharing, the network password). Backend: Samba user shares (`net usershare`, no root) and a small
root D-Bus service behind polkit for the switches. Design and reasons: [DESIGN.md](DESIGN.md).

Python 3 + PyQt6 on nfua_common (model B: Qt scaling off, sizes x the desktop scale). Not resident,
no hotkey, no autostart. Dark / light follow the shell (`--set theme=follow|dark|light`); a live switch draws the
glyphs again in the new look (`icons.live` / `redraw_all` from the restyle: profile chevrons, folder pictures,
people rows, the shield). Every label with an access key (Share name, Comments, Limit, Group or user names,
New / Confirm password) has its field as buddy, so Alt+letter goes there.

## Use

```
nfua-sharing --share PATH             Give access to > Specific people... (Network access)
nfua-sharing --stop PATH              Give access to > Remove access
nfua-sharing --properties PATH        "<folder> Properties" with the Sharing tab
nfua-sharing --advanced-sharing PATH  Advanced Sharing for one folder
nfua-sharing --advanced [shares]      Control Panel: Advanced sharing settings (one window)
nfua-sharing --password               set your network (Samba) password
nfua-sharing --list [--json]          shares, Samba / wsdd state, settings (read-only)
nfua-sharing --check PATH [--json]    may this folder be shared, and why not (read-only)
nfua-sharing --status | --get KEY | --set KEY=VALUE | --quit      (the Advanced sharing settings window)
```
Exit codes: 0 done (dialogs: OK / Done), 1 refused / cancelled, 2 usage.

## Names (NFUA rename, phase 4 wave 1)

| what | name |
|---|---|
| command, menu entry, icon, WM class, socket / lock | `nfua-sharing` (`sharenames.APP`) |
| settings, window places, install record | `~/.config/nfua/sharing/` (copied once from `~/.config/win10sharing`) |
| change log, record of the root part | `~/.local/share/nfua/sharing/` (copied once from `~/.local/share/win10sharing`) |
| test / override variables | `NFUA_SHARING_<X>` (the old `WIN10SHARING_<X>` is read when the new one is not set) |
| kept old names (install.py `OLD_ALIASES`, until their callers move) | `~/.local/bin/win10sharing` (Computer Management, Settings), hidden `win10sharing.desktop` (the Explorer's install gate, the shell's apps.toml) |
| root names (wave 3, `install.py --root-rename`) | D-Bus `io.github.nfuaos.Sharing1` (`/io/github/nfuaos/Sharing1`), polkit `io.github.nfuaos.sharing.read` / `.change` / `.password`, `/usr/local/libexec/nfua-sharing/nfua-sharing-service`, `/etc/samba/nfua-sharing.conf`, `/var/lib/nfua-sharing`, the wsdd-server drop-in `nfua-sharing.conf` / `.env`, the smb.conf mark line `# nfua-sharing: ...` |
| old root names (retired, audit H-02) | `org.win10shell.Sharing1` and polkit `org.win10shell.sharing.*` were answered for one release after the rename; since 2026-11-26 the service owns and serves only the new name, the bus policy and polkit file name only the new ones, `client.py` calls only the new name (and only the firewall's new name); `install.py --retire-old-names` removes what is left on a renamed PC. `shares.py` still reads `/etc/samba/win10sharing.conf` while the new file is missing (a system not renamed yet) |

### Root names: `sudo -n python3 install.py --root-rename` (wave 3, the user runs it)

On a system part installed under the old names (this PC since 2026-11-16) one root step moves it:
`/etc/samba/win10sharing.conf` → `nfua-sharing.conf` (settings byte for byte, comments renamed) and
smb.conf's two lines point at it (testparm must accept, else nothing changes); the service copy, its
D-Bus `.conf` / `.service` and the polkit file get the new names (the old `.service`, `.conf` and
`.policy` are removed; since the old names were retired the new files name only the new ones); the
wsdd-server drop-in gets its new name with the same `WSDD_PARAMS`; `/var/lib/win10sharing` is copied
to `/var/lib/nfua-sharing` and renamed `/var/lib/win10sharing.migrated-<date>` (never deleted).
Then: D-Bus ReloadConfig, `systemctl daemon-reload`, `smbcontrol smbd reload-config` only when smbd
runs. Nothing is started, stopped or restarted; sharing stays on or off as it was. A second run
changes nothing. The record (every touched path as it was) is `/var/backups/nfua-sharing-root-rename/record.json`;
`sudo -n python3 install.py --root-rename --undo` puts that state back (changes made since through
the new names, the settings switch and the change log, are kept; smb.conf edited since: only our
two lines go back). `--dry-run` lists the steps. Refused (the same gates as `--retire-old-names`) from a
Claude session (`nfua_common.installer.refuse_claude_session`, exit 3) and (exit 2) when its own
environment has a CLAUDE* or test-harness variable or, on the real root, any parent process has one (an
unreadable parent refuses too: sudo clears the environment), unless `NFUA_SHARING_ROOT` (a fake root) is given. Plain `install.py` stops
at the system part while old names are left, and says so. `--root-rename --undo` is refused while
the old names are retired (undo the retirement first).

### Old names retired: `sudo -n python3 install.py --retire-old-names` (audit H-02, the user runs it)

The rename of 2026-11-25 kept the old bus name (its activation file started the new service, which
owned both names; two activations at once could start two root copies) and the old polkit ids for
one release. That window is over. On a PC in that state one root step:

```bash
sudo -n python3 <repo>/install.py --retire-old-names            # --dry-run lists it (no root needed)
sudo -n python3 <repo>/install.py --retire-old-names --undo     # exactly the state before
```

copies every file it replaces or removes to `/var/backups/nfua-sharing-retire-old-names/<time>/`
(0600, folders 0700) and records it in `record.json` there; removes
`/usr/share/dbus-1/system-services/org.win10shell.Sharing1.service` (and an old system.d / polkit file
if one is still there); writes the service copy, its activation file, bus policy and polkit file from
the repo (new name and action ids only); then D-Bus ReloadConfig. Nothing is started, stopped or
restarted (a running service ends after 60 s idle); smb.conf, the settings file and the wsdd-server
drop-in are not touched. A second run changes nothing; `--undo` puts every recorded file back byte
for byte (mode too) and keeps the record as `record.undone-<time>.json`. `--status` tells
`"old_names_retired"` from what any account can read (the record's folder is root-only): true when the
service is installed, no old-name file is left and no installed root file names an old bus name or
action id. Refused (exit 1) before the
rename (points to `--root-rename`) and when the service is not installed; from a Claude session
(`nfua_common.installer.refuse_claude_session`, exit 3); (exit 2) with any CLAUDE* or test-harness
variable in its own environment or, on the real root, in any parent process (an unreadable parent
refuses too), and without root. The same rules as the devmgr / firewall step of the same name. Plain
`install.py` and `--status` point to it while old names are left. Tests: `tests/rootrename_test.sh`
(the live one-release state from this PC or `tests/live-renamed/`, the chain rename / retire / both
undos, gates) and `tests/test_service.py` (the service asks the bus for the new name only; the old
name and object path are not served).

`install.py --user [--undo] [--dry-run]`: only the user part (no sudo, no system file): launcher,
menu entry, icons under `nfua-sharing`, the old command and a hidden old menu entry kept, folders
copied and parked, the root record renamed to follow the system part. `--undo` puts the files and
folders back as they were before it (record `~/.local/state/nfua/sharing/rename-user.json`).

install.py copies the old folders (`nfua_common.paths.migrate`), then renames them to
`<old>.migrated-<date>` (kept); `--undo` puts them back. An Advanced sharing settings window of the
build before the rename is still found (its socket `win10sharing-<uid>.sock`) until it is closed.

## What needs what

| | needs |
|---|---|
| any sharing | package `samba`, and **`install.py` once**: Samba's built-in default `usershare max shares = 0` turns user shares off; the settings file sets 100 |
| Network discovery | package **`wsdd-server`** (Ubuntu's `wsdd` has no systemd unit; `wsdd-server` ships `wsdd-server.service`). install.py adds a drop-in, `/etc/systemd/system/wsdd-server.service.d/nfua-sharing.conf` + `.env`: `WSDD_PARAMS="-i <LAN card> -w <Samba's workgroup>"` (the package's `/etc/wsdd-server/defaults` is a dpkg conffile and stays untouched; the second EnvironmentFile wins) |
| the firewall | nothing: when the firewall app (nfua-firewall) is installed, Save changes calls its `SetFileSharing(b)` after our own steps (File and Printer Sharing TCP 445 + Network Discovery UDP 3702 / TCP 5357, Private networks only). Not installed = nothing to open; a refusal is shown on the page, sharing is not rolled back |
| other PCs signing in | your network password (Advanced sharing settings > Set network password..., or `sudo smbpasswd -a $USER`) |
| the switches | `install.py`'s system part (the root service + polkit) |

## Files

| file | what |
|---|---|
| `run.py` | command line front end, no Qt |
| `app.py` | Qt start, theme follow, the Advanced sharing settings window's socket |
| `shares.py` | back end, no Qt: smb.conf reader (includes followed), usershares (read the files directly, write with `net usershare`), names, ACLs (SIDs, lower-case letters), unit states, safety rules, write gate |
| `client.py` | the app's side of the root service (Gio, async changes; `sessions()` = GetSessions) and of the firewall app's hook (`Firewall.state()`: allowed / blocked / not-installed / unknown); keeps nothing about the service between calls (audit H-28): every call goes to the one name, so a service that left (idle exit, the retire step's bus reload) is started again by the bus, and a closed connection is made again on the next call |
| `service/sharingservice.py` | the root service (copied to `/usr/local/libexec/nfua-sharing/` by install.py): GetState, **GetSessions** (`smbstatus --json`: sessions, tcons, open_files; read action, no prompt, logged; for Computer Management's Shared Folders), SetFileSharing, SetDiscovery, SetPasswordProtected, SetPassword |
| `system/` | D-Bus activation file, D-Bus policy, polkit actions |
| `dialogs.py` | Network access (two pages), Remove access, Sharing page + Properties window, Advanced Sharing, New Share, Permissions, Select Users or Groups, Network password |
| `cpl.py` | Advanced sharing settings (Control Panel page) |
| `explorer_hook.py` | for the Explorer: `add_menu`, `sharing_page`, `is_shared`, `open_properties` |
| `sharelook.py`, `icons.py` | sizes, colours (dark / light), style sheet; drawn glyphs (folder, shared folder, people, UAC shield, signs, arrows) |
| `appicon.py`, `icons/app/` | the app icon: the user's set "Apps & Admin Tools", picture `admin-sharing` (CC0), the set's exact PNG per size + SVG (`SOURCE.txt` = sha256 + origin); slot `sharing.app` in `assets/slots.json`; loaded under its own module name (the Explorer hosts these modules); installed byte for byte (`tests/install_test.sh`, `tests/appicon_test.py`) |
| `sharenames.py` | the app's names, the library lookup ($NFUA_COMMON, else `nfua-common` next to the repo), env with old-name fallback, the one-time folder copy |
| `install.py` | the user's install (`--dry-run`, `--status`, `--undo`, `--user`, `--root-rename [--undo]`) |

## Safety

- Writes happen only after the user's click. `shares.write_gate()` refuses real writes from a Claude
  session (any `CLAUDE*` variable), with `NFUA_SHARING_READONLY=1`, or in a test sandbox; the windows
  grey their buttons with the same reason. The root service refuses changes from a caller whose process
  tree has a `CLAUDE*` variable (a tree it cannot read, or deeper than 128 parents, refuses too), and
  polkit asks every time (auth_admin_keep for switches, auth_admin for the password). It works at most
  16 calls at once; one more is answered `Busy` at once.
- `install.py --undo` removes only install.py's own root files (a fixed list, new and old names), always
  as `rm -f -- PATH`: the record `~/.local/share/nfua/sharing/install-root.json` is the user's own file, so
  a path it names that install.py never makes is left alone and reported (undo then exits 1).
- Refused folders: `/`, `/home`, your home folder, `~/.ssh`, `~/.config`, `~/.local` (and inside them),
  system folders, folders you don't own. Red warning + "Share it anyway": other dot folders,
  `~/.cache`, the folders named in the `warn_folders` setting (`nfua-sharing --set warn_folders=Projects,Work`; empty by default), and any folder holding `.ssh`, `.gnupg`, `.config`, `.local`, keyrings or SSH keys (bounded
  scan: depth 3, 20 000 entries, 0.5 s). Samba enforces its own fence too: the settings file's
  `usershare prefix deny list` (system folders, every login user's `.ssh .config .local .gnupg`); smbd
  does not serve a share there even if one is made by hand (tested).
- The password: typed by the user into the box, sent once over the system bus to the service, which runs
  `smbpasswd -s -a <caller>` with it on stdin. Never in an argv, a log or a file.
- The settings file (`/etc/samba/nfua-sharing.conf`): user shares on, password protected sharing
  (`map to guest = never` so Windows asks for a password, `usershare allow guests = no`), `unix password
  sync = no`, `hosts allow` = private networks only, printers off (`load printers = no`, `disable spoolss`).

Turning password protected sharing **off** asks first (full control with warnings): Save shows a red
"Turn off password protected sharing?" warning that lists the own shares guests can open at once (every own
share gets guest access, at least Read); Cancel is the default and saves nothing (the page stays open with
your choices); "Turn off protection" goes on with the save. Turning it on asks nothing. The warning is the
window's only: the root service's `SetPasswordProtected` is unchanged (polkit still asks as before).

## A choice left to you: guests as you ("G2", not built)

With password protected sharing **off**, Samba lets guests in as the `nobody` account. Your home folder
(`/home/<you>`, 0750) and your drives (`/run/media/<you>`, 0750 + ACL) are closed to `nobody`, so guests can't
open folders there; it only works for world-readable folders elsewhere (tested with a real smbd).

Windows instead lets guests use the share's Everyone permission. The Samba way to get that is one more line in
the settings file, `guest account = <you>`: guests then act as you, limited by each share's Read or
Read/Write. **The honest limit:** anyone on your network opens every folder you shared with Everyone, with no
password, and with Read/Write they can change and delete files there as you. Windows 10 Pro still allows
guest sign-in by default (Windows 11 24H2 Pro does not). This is not built; if you want it, ask, and it
becomes an extra choice under Password protected sharing (off) that is written to the settings file only
while protection is off.

## Tests

`bash tests/all.sh` (about 3 minutes): 588 checks on 2026-11-25 (the last 31: the real install, old and new root names, unchanged, tests/host_guard.py).

| suite | what |
|---|---|
| `tests/test_shares.py` | back end with the real `net usershare` on a private smb.conf: settings, names (Ukrainian too), shares made / changed / removed, ACLs, safety rules, gate, guest flags, units, CLI (93) |
| `tests/test_service.py` | the root service: logic on a fake root with stand-in programs, Claude gate on a fake /proc, D-Bus on a private dbus-daemon with a stand-in polkit through `client.py`, the old bus name / object / interface not answered, a client that recovers when the service or the bus goes and comes back (H-28), idle exit |
| `tests/smbd_test.py` | a **real private smbd + smbclient** inside `unshare --net --map-root-user --map-auto --setgroups allow` (loopback only, short /tmp folder, core dumps off): Read can't write, owner Read/Write through the Unix-user SID, Deny wins, no guests when protected, wrong password / unknown name = LOGON_FAILURE, prefix deny list, guests as `nobody` when off, Stop sharing (22) |
| `tests/gui_test.py` | every window on a hidden screen with a stand-in firewall hook (`tests/fake_firewall.py`: allowed / refusing / not installed), and the hook loaded in a host that has its own look.py (115) |
| `tests/install_test.sh` | install.py in a fake root with Ubuntu's smb.conf: one include line at the end of [global], testparm, the wsdd-server drop-in, idempotent, status, undo byte for byte, Claude refusal, over the build before the rename (stops until `--root-rename`, then installs), `--user` and its undo (96) |
| `tests/rootrename_test.sh` | `--root-rename [--undo]` on a fake root holding a copy of this PC's live old-name files: dry run as a subprocess, every new file / mode, the new bus name and polkit ids only, smb.conf only our two lines changed, testparm, the same WSDD_PARAMS, state copied + old folder parked, reloads only, second run no change, undo byte for byte (and after changes through the new names), testparm refusal, hand-made include refused, gates (own environment), real root files unchanged; `--retire-old-names [--undo]` over the one-release state and the whole chain (115) |
| quick starts | 2 x 20 starts and quits of `--advanced`, no crash |
| `tests/shots.py` | not a test: pictures of every window, both looks (`shots/`, not in git) |

Stand-ins live in `tests/bin` (copied into each sandbox): `systemctl`, `smbpasswd` (records only the
length of its input), `pdbedit`, `smbcontrol`, `net` (the real one, only with `-s <sandbox conf>`),
`xdg-email`; `trap` stands in for sudo / pkexec / the real programs and logs any call (checked empty).
Lessons: `net usershare` 4.23 refuses an upper-case `D` in an ACL (lower case works); smbd in a user
namespace needs `--setgroups allow` (else it panics in setgroups); Samba's socket paths must fit 108
bytes; `--no-process-group` makes smbd signal the caller's whole process group; samba-dcerpcd leaves
its own session (the test ends it by pid, matched by the private config path).

## Package (NFUA OS M3, 2026-11-28)
`install.py --system --destdir DIR` (contract K1) stages the package `nfua-sharing` (Architecture all;
`packaging/package.toml`): the code in `/usr/lib/nfua/nfua-sharing` (no tests, shots, docs, `system/`, the
installer), `/usr/bin/nfua-sharing`, the menu entry (Advanced sharing settings) and the icon in every hicolor size
(no old-name command or hidden entry), and the root service as a packaged D-Bus service (plan 3.3):
`/usr/libexec/nfua/nfua-sharing-service` (byte copy of `service/sharingservice.py`; the same name
`paths.helper_path` gives in both layouts), activation `/usr/share/dbus-1/system-services/io.github.nfuaos.Sharing1.service`
(`Exec=/usr/bin/python3 -I -B /usr/libexec/nfua/nfua-sharing-service`), bus policy in `/usr/share/dbus-1/system.d`,
polkit actions in `/usr/share/polkit-1/actions`. Nothing under `/etc`; nothing is shared, started or enabled.
Depends: python3, python3-nfua-common, python3-pyqt6, python3-gi, gir1.2-glib-2.0, polkitd, samba-common-bin,
iproute2; Recommends samba, wsdd-server, xdg-utils.

**Samba's part on NFUA OS.** No install.py runs there, and Samba's built-in default turns user shares off. So the
packaged service (it knows it is the package's copy by its place, `/usr/libexec/nfua/`) does install.py's Samba
part itself at its first change call (Turn on file sharing / network discovery / password protected sharing, each
already allowed by polkit): `/etc/samba/nfua-sharing.conf` (password protected sharing on, user shares on, private
networks only) when it is missing, and two lines at the end of `[global]` in `/etc/samba/smb.conf` (its own mark
line + the include line; a copy of smb.conf goes to `/var/lib/nfua-sharing/smb.conf.before-nfua-sharing` first).
testparm must accept the result, else smb.conf goes back byte for byte, the new file is removed and the change
fails with Samba's words. Later calls add nothing. `packaging/postrm` (remove / purge) takes exactly those two
lines out of smb.conf and removes the settings file (purge: also `/var/lib/nfua-sharing`); a user install's own
lines (install.py's mark) are left alone. Not in the package (install.py only): the wsdd-server drop-in (Network
discovery runs with wsdd-server's own defaults: every card, workgroup WORKGROUP) and the sambashare group step
(the account needs the group for user shares: the system installer's default groups). A service copy anywhere
else (this PC: `/usr/local/libexec/nfua-sharing/`) never does the setup: install.py did it.
The notes about user shares (`shares.usershare_problems`) on NFUA OS (code in `/usr/lib/nfua/`) point to Advanced
sharing settings instead of install.py; on this PC they are as before.
`install.py` (and `--dry-run`) refuses with exit 2 where the package's service is installed (`install.py --user`
still works; `--status` then shows `"packaged"`). This PC (no package) installs, reports and undoes exactly as
before: `tests/system_stage_test.py` compares install.py, `--status` and `--undo` in a fake HOME and a fake root
holding Ubuntu's smb.conf with the stored result of 9e26e1f (`tests/data/user-install-9e26e1f.json`); the
packaged setup is tested in `tests/test_service.py` (fake roots, the real testparm read-only, a refusing
stand-in).
