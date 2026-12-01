# NFUA Security (`nfua-security`)

NFUA Security: one page that says whether this PC is protected. There is one tile per area. Each tile is green, yellow,
red or grey and has a button that opens the app owning the fix. **It only reads**: Security never changes the
system itself. It reads every area through the owning app's own read-only `--list --json` or a
read-only system tool, and its buttons only open those apps.

Work happens in `<apps>/nfua-security-dev` (branch `dev`). The main folder only gets fast-forwards from
the coordinator. Brief: `<apps>/notes/briefs/nfua-security.md`. Notes and handoff:
`<apps>/notes/nfua-security.md`. Look sheet: `<apps>/notes/shots/nfua-security/`.

## The areas

| Area | Read from | Green | Yellow / red | Button opens |
|---|---|---|---|---|
| Firewall | `nfua-firewall --list --json` (`status`, `enabled`, `defaults`, `networks`) | on, incoming blocked, starts with the PC | red: off; yellow: incoming allowed, or off after a restart | NFUA Firewall `--page onoff` (+ link `--page apps`) |
| Updates | `nfua-install --updates list --json` (`counts.security`, `last_checked`) | no security update waiting, checked within 7 days | yellow: security updates waiting, or not checked for 7 days | App Installer `--page updates` |
| Restore points | `nfua-restore --list --json` (`protection`, `points[].time` or the id `YYYYMMDD-HHMMSS`; read tolerantly while that app is built) | protection on, newest point at most 30 days old | yellow: off, none yet, or old; grey: not installed | System Properties `--tab protection` |
| Backup | `nfua-backup --list --json` (`settings.target`, `last`, `last_ok`, `schedule`) | last good backup at most 14 days old | yellow: none set up, last one failed, or old | Backup and Restore |
| Disk encryption | `/proc/self/mounts`, `/proc/swaps`, `lsblk -J -s` (a `crypt` layer under `/`, `/home`, and the swap) | system drive (and disk swap) encrypted | yellow: not encrypted (zram swap counts as fine) | link: Disk Management |
| Secure Boot | EFI variables `SecureBoot` / `SetupMode` (`mokutil --sb-state` as fallback), TPM, kernel lockdown | on | yellow: off, or legacy BIOS start | link: System Information (switched on in the firmware settings) |
| Account | `nfua-accounts --list --json` (`me`, `users[].password_mode`, `autologin.effective_user`) | password set, automatic sign-in off | red: own account without a password; yellow: automatic sign-in on, other accounts without a password | Settings `--page signin` (+ User Accounts) |
| Firmware | `nfua-devmgr --drivers --firmware --json`; `fwupdmgr get-updates` while the installed Device Manager is older; list age `fwupdmgr get-remotes`, HSI level `fwupdmgr security` | no update, list at most 30 days old | yellow: updates waiting, or list old; grey: fwupd missing | Device Manager `--view drivers` |
| Virus scanner | `clamscan` on PATH, definition files in `/var/lib/clamav`, `systemctl is-active` of the ClamAV services; offer from `nfua-install --show clamav --json` | ClamAV with definitions at most 7 days old | yellow: no or old definitions; **grey: none installed (optional)** | App Installer `--page browse --package clamav` (fwupd: `--package fwupd`) |

States: **good** (green), **warn** (yellow, can be dismissed), **bad** (red, never hidden), **off** (grey:
optional or not set up, counted nowhere), **unknown** (grey: could not read, with the reason). The
headline says "Action needed" (any red), "Worth a look" (any yellow), "Mostly protected" (only
unknowns) or "This PC is protected". Security does not pretend to protect anything: with no virus
scanner the tile says so, and ClamAV is offered as an optional package.

A dismissed warning is tied to its text: a different warning of the same area shows again. From the command
line, `--set dismissed=encryption` dismisses an area whatever its warning says.

## Command line

```
nfua-security                       open the window (home page)
nfua-security --page AREA           open it at one area (or switch the open one)
nfua-security --list --json         every tile as JSON (--area A,B for some); exit 0 protected, 1 not
nfua-security --summary --json      the headline only
nfua-security --plan open AREA      what the area's buttons would open (dry run)
nfua-security --status | --get KEY | --set KEY=VALUE | --keys     (keys: dismissed, theme)
nfua-security --quit | --version
```

## Safety

- **Read-only checks.** Every command a check runs is a read (`--list --json`, `lsblk`, `fwupdmgr get-*`,
  `systemctl is-active`, `mokutil --sb-state`). The tests fail if any other command is called.
  Commands time out (15-60 s), and a hanging app becomes an "unknown" tile.
- **Claude gate.** From a Claude session (any `CLAUDE*` variable), the buttons open nothing; they say
  what they would open instead, because a started app would lose the variables and with them its
  own gate. `--set` / Dismiss / the look switch save nothing either. The open window also refuses a
  `SET` on its socket from a caller whose environment has `CLAUDE*` (read from `/proc/<pid>/environ`).
  `--list`, `--summary`, `--plan` and `--status` work.
- Writes: only `~/.config/nfua/security/settings.json` (dismissed, theme) and what `install.py` installs.

## Files

| file | what |
|---|---|
| `run.py` | command line, light front end (no Qt while a copy runs) |
| `nfua_security/checks.py` | the tile shape, the system checks (encryption, Secure Boot, firmware, virus scanner), run all, headline, dismissing |
| `nfua_security/owned.py` | the areas another app owns (firewall, updates, restore, backup, account) |
| `nfua_security/probes.py` | the only way a check reads: commands on PATH, other apps via `nfua_common.apps`, files under `$NFUA_SYSROOT` |
| `nfua_security/launch.py` | opening the owning app (the only thing started), `--plan open` |
| `nfua_security/safety.py`, `settings.py` | the gate; the app's own keys |
| `nfua_security/ui/` | the window (model B: Qt scaling off, sizes x the session scale), look tables |
| `assets/slots.json` | icon slots (below) |
| `install.py` | launcher, menu entry, icon; `--status`, `--undo` |

## Icon slots (`assets/slots.json`; the user assigns the art, until then the free fallback draws)

`security.app` uses the library's "<set folder>/<name>" form for `current` (`icons/app/<name>`), so each size
resolves to its own PNG. `nfua_common.assets --check` (0.2.12) still warns "current file missing" for that form,
which `resolve` has supported since 0.2.11.

| slot | where | sizes | fallback |
|---|---|---|---|
| `security.app` | window / taskbar / menu icon; the shield while checking | 16 … 256 | **assigned (2026-11-20)**: the user's "NFUA Security Shield / Carbon Neon Variants" `nfua-sec-c03-gold-bezel-azure-lime`, copied as it is to `icons/app/` (sha256 in `icons/app/SOURCE.txt`; every size its own PNG, installed byte for byte) |
| `security.area.home` | Home row of the left pane | 16 20 | fluent:home |
| `security.area.firewall` … `.antivirus` (9) | tile icon, page header, left pane row (tinted with the text colour) | 16 20 40 48 | shield_globe, arrow_sync, history, database_arrow_up, lock_closed, shield_lock, person, developer_board, bug |
| `security.state.good / warn / bad / off / unknown` | badge on each icon, big one beside the headline (tinted with the state colour) | 12 16 20 24 48 | checkmark_circle, warning, dismiss_circle, info, question_circle |

## Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-security` (architecture all) under DIR and nothing
else (no home folder, nothing started; `packaging/package.toml` has the control fields): the code in
`/usr/lib/nfua/nfua-security/` (no tests, docs, shots, installer), the wrapper `/usr/bin/nfua-security`, the menu
entry (`Exec=nfua-security`, the same keys as the user install) and the icon sizes 16-256 in hicolor (the user's
pictures of `icons/app/`, byte for byte, as the user install copies them). No autostart (on demand). Depends
python3-pyqt6 + python3-nfua-common; Recommends fwupd, mokutil and the apps that own the areas (Firewall, App
Installer, Restore points, Backup, User Accounts, Device Manager, Settings, System Properties); Suggests clamav.
A missing optional tool or app gives a grey tile, as before. The user install (`install.py`, `--undo`,
`--status`) is unchanged. Test: `tests/test_system_stage.py` (step `stage` of `tests/all.sh`).

## Tests

`tests/all.sh`, through the harness only (`nfua-shell --test security --tree <apps>/nfua-security-dev`):

- `checks`: every area in a mixed, a protected and a broken world of stand-in commands and a fake
  system root (`tests/standins.py`, `tests/fakecmd.py`), headline, dismissing, read-only calls only,
  the gate, the command line.
- `dark` / `light`: the window on a hidden 3840x2160 screen at scale 2. Covers the tiles, a real mouse click,
  every page, the fix button (recorded, never started), Dismiss, F5, Esc, re-check after a fix, columns
  following the width, contrast and the gate bar. Pictures go to `shots/`.
- `process`: the real program: second start hands over (`--page`), `--status`, `--set` live, `--set`
  and a raw socket `SET` refused from a Claude session, SIGTERM while idle < 2 s, `--quit`.
- `stage`: the package's staged install (`install.py --system --destdir`, fresh HOME, real system unchanged).
- `install`: `install.py` in a throwaway home; `quick`: 20 starts and quits, no crash.
