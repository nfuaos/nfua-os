# nfua-accounts: User Accounts for this PC

NFUA OS account tools on Kubuntu 26.04 / Xfce: Control Panel **User Accounts**
(`nusrmgr.cpl`), the **netplwiz** dialog (`control userpasswords2`) and **Local Users and Groups**
(`lusrmgr.msc`), plus a CLI and `--dialog` entry points for Settings > Accounts. Every change goes
through **AccountsService + polkit** (no root code of ours in stage 1). Design and the reasons:
[docs/DESIGN.md](docs/DESIGN.md). Texts for other chats: [docs/HANDOVER.md](docs/HANDOVER.md).

## Commands

| Command | What |
|---|---|
| `nfua-accounts` | User Accounts (Control Panel): your account, Manage Accounts, create, delete, name, password, picture, type |
| `nfua-accounts --page PAGE [NAME]` | `home`, `manage`, `create`, `user`, `name`, `password`, `picture`, `type`, `delete` |
| `nfua-accounts --account NAME` | that account's page (your own name: User Accounts home); System Properties > User Profiles |
| `nfua-accounts --lusrmgr [users\|groups] --embed-into SLOT --embed-top TOP` | Local Users and Groups inside Computer Management (library 0.1.26 embedding: no single instance, no saved window place, tree / toolbar / menus / Actions pane go to the host) |
| `nfua-accounts --netplwiz` | the User Accounts dialog: automatic sign-in box, users list, Add / Remove / Properties, Reset Password |
| `nfua-accounts --lusrmgr [users\|groups]` | Local Users and Groups |
| `nfua-accounts --dialog WHAT [NAME]` | one dialog in its own process (Settings): `password`, `add`, `type`, `remove`, `picture`, `name`, `autologin`; exit 0 = changed, 1 = not changed, 2 = usage |
| `nfua-accounts --list [--json]` | accounts, groups, automatic sign-in, helper, read-only reason (read-only, fine from anywhere) |
| `nfua-accounts --autologin status` | the effective LightDM automatic sign-in and what blocks turning it off |
| `nfua-accounts --autologin on USER\|off --yes` | change it (polkit asks) |
| `nfua-accounts --plan VERB ARGS…` | what a change would check and send, never sent (see `--help`) |
| `nfua-accounts --changes [--json]`, `--undo ID --yes` | the change journal; undo a reversible change |
| `nfua-accounts --status`, `--get`, `--set`, `--do refresh`, `--quit` | the house's hooks (keys: `theme`, `show_all_groups`, `show_system_accounts`) |

On demand, single instance (a second start hands its page to the running copy), nothing resident.

## Install / undo

```bash
python3 <repo>/install.py
```

Your part only: `~/.local/bin/nfua-accounts`, three menu entries, the icon (the user's set "Apps & Admin
Tools", picture `admin-accounts`, carried in `icons/app` with `SOURCE.txt`; slot `accounts.app`; installed
byte for byte, `tests/appicon_test.py`). `--dry-run`,
`--status`, `--undo`. It refuses inside an automation session (only `--dry-run` / `--status` there).

Rename (phase 4, wave 1): settings live in `~/.config/nfua/accounts` (the app copies the old settings
folder there once at start; install.py then renames the old one to `<old>.migrated-<date>`, never
deletes it; `--undo` gives it its name back). Since wave 2c install.py creates no old name: an old command
link or hidden old menu entry still there is left alone (the clean-up removes it), one already moved
away is forgotten (not reported missing); the old netplwiz / lusrmgr entries and old icon names an
earlier install made are removed. Environment variables are
`NFUA_ACCOUNTS_*`; the old prefix is still read as a fallback (`wire.env`). A second start also
hands its line to a copy still running under the old name (its socket) until that copy restarts.
Root names moved in wave 3 (below: `install.py --root-rename`).

**The accounts helper** (stage 2: groups, members, Keep Files, "User must change password at
next logon", descriptions) is a separate step, with sudo:

```bash
python3 <repo>/install.py --helper
```

It writes a root-owned copy of `helper/accounts_helper.py` to
`/usr/local/libexec/nfua-accounts/nfua-accounts-helper`, the D-Bus activation file
(`io.github.nfuaos.Accounts1`), the system.d policy, the polkit actions
(`io.github.nfuaos.accounts.groups` / `.user-flags` = auth_admin_keep, `.admin-groups` / `.keep-files` = auth_admin)
and `/var/lib/nfua-accounts/` (`descriptions.json`, `changes.log`), then reloads the system bus.
The helper works at most 16 calls at once (each may wait for the password); one more is answered
`Busy` at once. A caller whose process chain cannot be read or is deeper than 128 parents is refused
(fail closed). Keep Files copies into a root-owned 0700 folder on the caller's Desktop, gives its
contents to the caller, counts them, and only then gives the folder itself away (0755, the caller's)
and renames it: the caller cannot get into the copy while root walks it.
`--helper --dry-run` lists all of it; `--undo-helper` removes exactly that (a copy of
`/var/lib/nfua-accounts` stays in `~/.local/share/nfua/accounts/`). `--status` says whether the
installed copy is current. Until it is installed, those controls are greyed with "needs the
accounts helper (install.py)". Over a helper still under its old names `--helper` refuses and
points to the root rename.

**Root rename (phase 4 wave 3).** A helper installed before the rename (old bus name, polkit file,
`/usr/local/libexec/<old app>/…`, `/var/lib/<old app>`) moves to the new names in one root step,
which the user runs (the coordinator's Desktop launcher):

```bash
sudo -n python3 <repo>/install.py --root-rename          # --dry-run lists it; changes nothing
sudo -n python3 <repo>/install.py --root-rename --undo   # exactly the state before
```

It writes the four new files above; copies `/var/lib/<old app>` to `/var/lib/nfua-accounts` and
renames the old folder `<old>.migrated-<date>` (never deleted); removes the old bus name's
activation file, the old system.d file, the old polkit file and the old helper copy + its folder.
Then the system bus reloads its configuration; nothing is restarted. (The rename of 2026-11-25 still
kept the old bus name and old polkit file for one release; since the old names were retired, see
below, the rename goes straight to the new names only.) Every replaced or removed file is copied to
`/var/lib/nfua-accounts/root-rename-backup/` and recorded in `root-rename.json` there. A second
run changes nothing. `--undo` removes the new files, puts the old ones back byte for byte (mode
too), gives the old state folder its name back (descriptions / log changed since the rename are
carried into it) and moves `/var/lib/nfua-accounts` aside to `.undone-<time>` (never deleted).
Refused without root, from an automation session (`nfua_common.automation.refuse`, exit 3), with
an automation-session or test-harness variable in its own environment or, on the real root, in any parent process (an
unreadable parent refuses too; exit 2, the same gates as `--retire-old-names`), or a fake root of `/`; tests use `NFUA_ACCOUNTS_ROOT` (a throwaway folder; `tests/old_root.py` copies this
PC's old-name files into it read-only).
`--root-rename --undo` is refused while the old names are retired (undo the retirement first).

**Old names retired (audit H-02, 2026-11-26).** For one release after the rename the helper also
owned the legacy bus name (a second activation file started it under the old name, which
could start two root copies at once). That window is over: the helper owns only
`io.github.nfuaos.Accounts1`, and User Accounts calls only that name (no fallback). On a PC renamed
on 2026-11-25 one root step removes what is left:

```bash
sudo -n python3 <repo>/install.py --retire-old-names            # --dry-run lists it (no root needed)
sudo -n python3 <repo>/install.py --retire-old-names --undo     # exactly the state before
```

It copies every file it replaces or removes to `/var/backups/nfua-accounts-retire-old-names/<time>/`
(0600, folder 0700) and records it in `record.json` there, then removes the legacy D-Bus
activation file, legacy polkit actions file, and any legacy system.d file, writes the helper copy
and its three new files from the repo (the bus policy without the old name) and reloads the system
bus configuration. Nothing is restarted: a helper still running exits after 60 s idle. A second run
changes nothing; `--undo` puts every recorded file back byte for byte (mode too) and keeps the
record as `record.undone-<time>.json`. `--status` says `"old_names_retired"` from what any account
can read (the record's folder is root-only): true when the helper is installed, no old-name file is
left and no installed root file names an old bus name or action id. Refused (exit 1) before the
rename (points to `--root-rename`) and when the helper is not installed; refused from an automation
session (`nfua_common.automation.refuse`, exit 3), and (exit 2) with any automation-session or
test-harness variable in its own environment or, on the real root, in any parent process (an
unreadable parent refuses too), inside a test harness without `NFUA_ACCOUNTS_ROOT`, and without
root. The same rules as the devmgr / firewall step of the same name. `--helper` and `--status`
point to it while the old names are still there. Tests: `tests/install_test.sh` (fake roots: the
live one-release state from `tests/old_root.py renamed`, which copies this PC's files read-only or
uses `tests/live-renamed/`; the chain rename, retire, both undos) and `tests/test_helper.py` (the
helper's `main()` asks the bus for the new name only; the old name and object path are not served).

## How a change happens

1. The window or `--dialog` collects; `rules.py` decides: hard block (greyed, reason in words), or
   warning (confirm / red / red + type the account name).
2. At the click on the go button (the warning dialog, or the Delete Account page) the confirmation is
   checked against the CURRENT accounts: every warning about an account is bound to its name AND user
   number (`Verdict.target`), and a typed name must still be the name of that same account. A background
   refresh that renamed it, or deleted it and gave its name to another account, sends nothing: the
   window says why and needs a new confirmation (`rules.confirm_problem`).
3. `changes.py` reads the accounts again, checks the hard blocks again (and the confirmed accounts: its
   own fresh read refuses a swapped one, `Changes.expecting`), builds the AccountsService
   calls and sends them with interactive authorization: polkit's password prompt is the shield.
4. The outcome is logged in `~/.config/nfua/accounts/changes.log` (never a password, hash or hint
   text); reversible changes get an entry in `journal.json` (`--changes`, `--undo`).

**Passwords** become a yescrypt hash in this process (libxcrypt through ctypes) and go to
`SetPassword`, which runs `chpasswd -e`: no PAM, so **your keyring keeps its own password** and
`keyring-autounlock` keeps unlocking it. This app never runs `passwd`, plain `chpasswd` or PAM
`chauthtok` for you, and never reads or touches `~/.local/bin/keyring-autounlock`.

**Hard blocks** (the only ones): deleting or renaming a signed-in account ("Sign out of NAME
first"), leaving no usable administrator, disabling the signed-in account, forcing a password
change on the signed-in account (must-change, password expiry), and built-in group protections.

**Automation sessions stay read-only**: every change path refuses when this process or a parent has
an automation-session marker variable, with `$NFUA_ACCOUNTS_READONLY`, or inside a test harness on
anything but the stand-in. The windows still show everything and grey the shield buttons with the
reason.

## Pictures & Avatars (M-144)

When no custom picture (`~/.face`) is set, `icons.account_picture` displays the shipped default
avatar (`/usr/share/nfua/avatars/nfua-default-avatar*.png`, `/usr/share/pixmaps/nfua-default-avatar.png`,
or sibling `nfua-backgrounds/avatars/default/`), falling back to the built-in grey silhouette if
unavailable. Both **Change Picture** (`cpl.py`) and **Choose a picture** (`--dialog picture`) offer
the 7 shipped NFUA OS gallery avatars (`/usr/share/nfua/avatars/gallery/nfua-avatar-*.png`, or
sibling `nfua-backgrounds/avatars/gallery/`) alongside recent pictures, **Default picture**, and
**Browse…**.

## Files

| Path | What |
|---|---|
| `~/.config/nfua/accounts/settings.json`, `state.json` | View settings, window places |
| `~/.config/nfua/accounts/changes.log`, `journal.json` | every change; the undo entries |
| `~/.config/nfua/accounts/pictures/` | previous pictures (`~/.face` and AccountsService's) kept before a change |
| `~/.config/nfua/accounts/recent/` | the last three pictures used (offered again) |
| `~/.cache/nfua/accounts/` | pictures prepared as 448 × 448 PNG |
| `~/.face` | your picture for the lock screen (written with your own account's picture change) |

## Tests

`tests/all.sh` (about 4 minutes, 375 checks): backend against a stand-in AccountsService, logind
and polkit on a private bus (`tests/fake_system.py`, `tests/sandbox.py`); the REAL helper code on
that bus as the test user, with stand-in group tools and sandbox files (`tests/helper_main.py`,
`tests/fakedb.py`, `tests/test_helper.py`); the windows on a
private hidden screen at display :100 and up (`nfua_hidden`); processes and hand-over; the
Local Users and Groups embedded in a stand-in Computer Management host (`tests/embed_test.py`); the
installer in a throwaway HOME and the helper install into a fake root; 25 + 15 quick starts and
quits. Never the real AccountsService,
`/etc/passwd`, `/etc/shadow`, `/etc/group`, `/etc/lightdm`, `~/.face` or the keyring (the
backend suite checks their timestamps). Pictures land in `shots/` (not committed).

## Package (NFUA OS M3, 2026-11-28)
`install.py --system --destdir DIR` (contract K1) stages the package `nfua-accounts` (Architecture all;
`packaging/package.toml`): the code in `/usr/lib/nfua/nfua-accounts` (no tests, shots, docs, `system/`, `helper/`,
the installer), `/usr/bin/nfua-accounts`, the three menu entries (nusrmgr.cpl, netplwiz, lusrmgr.msc) and the icon
in every hicolor size, and the stage 2 helper as a packaged D-Bus service (plan 3.3):
`/usr/libexec/nfua/nfua-accounts-helper` (byte copy of `helper/accounts_helper.py`; the same name
`paths.helper_path` gives in both layouts), activation `/usr/share/dbus-1/system-services/io.github.nfuaos.Accounts1.service`
(`Exec=/usr/bin/python3 -I -B /usr/libexec/nfua/nfua-accounts-helper`), bus policy in `/usr/share/dbus-1/system.d`,
polkit actions in `/usr/share/polkit-1/actions`. Nothing under `/etc`, nothing enabled; `/var/lib/nfua-accounts`
is made by the helper at its first change. Groups, Keep Files, "must change password" and descriptions work from
the first start (the helper is always there). Depends: python3, python3-nfua-common, python3-pyqt6, python3-gi,
gir1.2-glib-2.0, accountsservice, polkitd, passwd, libcrypt1; Recommends lightdm (automatic sign-in).
`install.py --helper` refuses with exit 2 where the package's helper is installed (`--status` then shows
`"packaged"`). This PC (no package) installs, reports and undoes exactly as before: `tests/system_stage_test.py`
compares every user-install mode in a fake HOME and fake root with the stored result of 612c356
(`tests/data/user-install-612c356.json`).
