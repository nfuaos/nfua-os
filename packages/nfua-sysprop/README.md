# System Properties (nfua-sysprop)

Windows 10's **System Properties** dialog (`sysdm.cpl`) for this Xfce / X11 desktop: Computer Name,
Hardware, Advanced (Performance Options, User Profiles, Startup and Recovery, **Environment
Variables**), System Protection, Remote. Python 3 + PyQt6 on `nfua_common` (the apps folder's `nfua-common`, or `$NFUA_COMMON`; found by wire.py), Gio for D-Bus.
Local git repo, never pushed. Not resident (the root helper starts on demand and ends after 60 s
idle), no hotkey, no autostart. Design notes: [DESIGN.md](DESIGN.md).

## Use

```
nfua-sysprop [--tab name|hardware|advanced|protection|remote]   System Properties on that tab
nfua-sysprop --env                Environment Variables on their own ("Edit environment variables for your account")
nfua-sysprop --performance | --startup | --profiles             a sub-dialog on its own
nfua-sysprop --list [--json] [--values]
                                  computer name, boot menu, variables with their files (names only; --values
                                  adds the values), what the sign-in imports, backups, swap, profiles (read-only)
nfua-sysprop --status             JSON: running, tab, dialogs, helper installed / current, theme fields
nfua-sysprop --get KEY | --set KEY=VALUE [...]
nfua-sysprop --quit
nfua-sysprop-signin --sh | --check    the sign-in importer (below)
```

Exit codes 0 done, 1 refused / not readable, 2 usage. **Nothing on the command line changes the
system**: every change is a click in a window (plus polkit's password prompt for root's files).

| key | values | default | what |
|---|---|---|---|
| `theme` | `follow`, `dark`, `light` | `follow` | the look |
| `import_all` | `true`, `false` | `true` | the sign-in importer applies every `~/.config/environment.d` file to the desktop session (false: only `99-nfua-sysprop.conf`) |

Settings `~/.config/nfua/sysprop/settings.json`; what was changed (names only, never values)
`~/.local/share/nfua/sysprop/changes.log`; backups of your own files `~/.local/share/nfua/sysprop/backups/`.

## Names during the move to NFUA OS (phase 4)

Command `nfua-sysprop` / `nfua-sysprop-signin`, menu entries `nfua-sysprop*.desktop`, window class and
socket `nfua-sysprop`, files under `~/.config/nfua/sysprop`, `~/.local/share/nfua/sysprop`,
`~/.local/state/nfua/sysprop`, own environment.d file `99-nfua-sysprop.conf`. The first start (and
install.py) copies the old folders once (nfua_common `paths.migrate`); install.py then renames each
copied old folder `<old>.migrated-<date>` and moves the old-named environment.d file the same way
(until then it stays the app's own file). Since wave 2c install.py makes no old command name or
menu alias; one that is still there is left alone, `--status` lists a removed one under
`old_names_gone` (no problem), and `--undo` still puts back what was there before the first install.
`install.py --user-only` installs only this user part (no sudo; allowed from a Claude session).

**Root names (wave 3)**: the helper is `io.github.nfuaos.SysProp1` (object `/io/github/nfuaos/SysProp1`),
polkit `io.github.nfuaos.sysprop.*`, `/usr/local/libexec/nfua-sysprop/nfua-sysprop-service`,
`/var/lib/nfua-sysprop`. An install made before that moves with **one root step**:

```
sudo -n python3 <repo>/install.py --root-rename [--dry-run]   # the move
sudo -n python3 <repo>/install.py --root-rename --undo         # exactly the state before
```

It copies `/var/lib/win10sysprop` to `/var/lib/nfua-sysprop` (owners, modes kept) and renames the old
folder `/var/lib/win10sysprop.migrated-<YYYYMMDD>` (never deleted); writes the new helper copy, its
`io.github.nfuaos.SysProp1.service` / `.conf` and `io.github.nfuaos.sysprop.policy`; moves the old
helper (and its folder), `org.win10shell.SysProp1.service`, `org.win10shell.SysProp1.conf` and
`org.win10shell.sysprop.policy` to
`/var/lib/nfua-sysprop/.root-rename/old-files/` (root-only, with `record.json`); updates your install
record (`~/.local/share/nfua/sysprop/install-root.json`, written as you, not as root); reloads the
system bus configuration. Nothing is restarted; `/etc/environment`, `/etc/default/grub`, `/boot` and
`update-grub` are not touched. (The rename of 2026-11-25 kept the old bus name and old action ids for one
release; since they are retired, below, the rename goes straight to the new names only.) A second run
changes nothing. `--undo` puts every
old file back byte for byte with its mode, the old state folder under its name (with any file the
helper wrote or changed since copied in), removes the new files and renames `/var/lib/nfua-sysprop`
`/var/lib/nfua-sysprop.undone-<time>` (kept). It refuses without root, with a `CLAUDE*` variable or a
test-harness mark in its own environment (only a fake root, `NFUA_SYSPROP_INSTALL_ROOT`, is allowed
there), from an automation session (`nfua_common.automation.refuse`, exit 3), and on the real root
when any parent process has an agent-session or test-harness variable (sudo clears the environment; an unreadable
parent refuses too; audit H2); `--dry-run` only reads. A plain `install.py` over the old names asks for this step first.
`--root-rename --undo` is refused while the old names are retired (undo the retirement first).

**Old names retired (audit H-02, 2026-11-26).** For one release after the rename the helper also owned
`org.win10shell.SysProp1` (a second activation file started it under the old name: two activations at
once could start two root copies), answered on the old object path and kept the old polkit ids. That
window is over: the helper owns, serves and asks polkit only for the new name and ids, and the window
calls only the new name (`sysbus.Helper`, no fallback, no cached target: audit H-28; "installed" is
kept only while true and dropped when a call finds the name gone, a closed bus connection is made again).
On a PC renamed on 2026-11-25 one root step
removes what is left:

```
sudo -n python3 <repo>/install.py --retire-old-names [--dry-run]   # --dry-run needs no root
sudo -n python3 <repo>/install.py --retire-old-names --undo         # exactly the state before
```

It copies every file it replaces or removes to `/var/backups/nfua-sysprop-retire-old-names/<time>/` (0600,
folders 0700) and records it in `record.json` there; removes `org.win10shell.SysProp1.service` (and an
old system.d / polkit file if one is still there); writes the helper copy, its activation file, bus
policy and polkit file from this folder where they differ (new name and ids only); reloads the system
bus configuration. Nothing is restarted (a helper still running ends after 60 s idle); GRUB,
`/etc/environment` and the state folder are not touched. A second run changes nothing; `--undo` puts
every recorded file back byte for byte (mode too) and keeps the record as `record.undone-<time>.json`.
`--status` tells `"old_names_retired"` from what any account can read (the record's folder is
root-only): true when the helper is installed, no old-name file is left and no installed root file
names an old bus name or action id.
Refused (exit 1) before the rename (points to `--root-rename`) and when the helper is not installed;
from an automation session (`nfua_common.automation.refuse`, exit 3); (exit 2) with an agent marker
or test-harness variable in its own environment or, on the real root, in any parent process (an
unreadable parent refuses too), and without root. The same rules as the devmgr / firewall step of the
same name. A plain `install.py` and `--status` (`old_root_names_left`) point to it while old names are left.

## The tabs on this PC

- **Computer Name**: Computer description = the pretty hostname (hostnamed, immediate). Workgroup
  is Samba's (`/etc/samba/smb.conf`), shown, greyed in Change (folder sharing owns it). **Change…**:
  a new name with a red warning (other computers' drive mappings / shortcuts and ssh known_hosts,
  anything on the network using `<old-name>.local`, Samba's NetBIOS name and wsdd, other systems on
  this PC keep their own names),
  polkit, then **"You must restart your computer to apply these changes"**, as on Windows. The helper
  writes `/etc/hostname` and puts the new name first on `/etc/hosts`' `127.0.1.1` line, keeping the
  running name after it until the restart (no `myhostname` in nsswitch, so sudo still resolves it);
  the kernel name is not touched, so the running Chrome / Claude app / X session stay valid. After
  the restart the tab offers "Remove the old name … from /etc/hosts" (one polkit call), and the
  first sign-in clears browser profile locks that still name the old computer (below).
- **Hardware**: Device Manager (`nfua-devmgr`); no Device Installation Settings box (App Installer has no driver page; drivers come with Linux and its packages).
- **Advanced**:
  - *Performance Options*: Visual Effects shows Windows' 17 boxes; four switch something real, through
    each owner's own way: Show window contents while dragging (xfwm4 `box_move` / `box_resize`),
    Smooth edges of screen fonts (`nfua-fonts --smoothing`), Use drop shadows for icon labels on the
    desktop and Show thumbnails instead of icons (the desktop's `config.json`, merged). The rest are
    greyed with the reason; the **window compositor is never switched on**. Processor scheduling and
    DEP read-only. **Virtual Memory**: the swap areas (/swapfile, zram) read-only.
  - *User Profiles*: every account's home with its size. **Delete** and **Change Type** open User
    Accounts on that account (`nfua-accounts --page delete|type NAME`: its own keep-files question
    and polkit); a double-click opens the account's page (`--page user NAME`). Usable only while
    `~/.local/bin/nfua-accounts` exists. The signed-in account's Delete stays greyed; Copy To is
    greyed (not offered here).
  - *Startup and Recovery*: Default operating system (the OS entries of `/boot/grub/grub.cfg`, read
    through the helper), Time to display list of operating systems (`GRUB_TIMEOUT`, unticked =
    `GRUB_TIMEOUT_STYLE=hidden`), Time to display recovery options when needed
    (`GRUB_RECORDFAIL_TIMEOUT`). **Show changes…** = the diff of `/etc/default/grub`. OK = red warning,
    polkit, backup, `update-grub`, a check of the new menu; on a failure both files are put back. When
    the boot loader's os-prober block shows the menu for 10 s whenever the time is 0 (another system is
    found), the dialog says so. System failure greyed (no kdump).
    **Show other operating systems at startup** = os-prober on / off through `GRUB_DISABLE_OS_PROBER`
    (`false` / `true`; unset = Ubuntu's `auto`: on while the menu already lists other systems), same
    warning + `update-grub` + rollback (off is checked: no `osprober-…` entry may stay). Below it the
    systems os-prober put into the menu; **Look for them now…** runs os-prober through the helper
    (it mounts the other partitions read-only, so it is the user's click: polkit `…probe`, kept 5
    min; refused from a Claude session). Greyed with the reason when os-prober is not installed, a
    `grub.d` file sets the key, or the installed helper is older than 1.1 (run `install.py`).
    **Dual boot with Windows: keep the clock in step** shows the hardware clock's mode (timedated
    `LocalRTC`) and offers (a) local time, as Windows keeps it, or (b) UTC; OK = red warning, then
    timedated `SetLocalRTC(local, fix_system=false)` with timedated's own polkit prompt
    (`org.freedesktop.timedate1.set-local-rtc`). **Save registry file…** writes
    `RealTimeIsUniversal.reg` (REGEDIT4 ASCII, CRLF, `HKLM\SYSTEM\CurrentControlSet\Control\TimeZoneInformation`
    `RealTimeIsUniversal=dword:1`) for the Windows side; it changes nothing here, so it is never greyed.
    After a switch to **UTC** the dialog stays open (the status line points at Save registry file…, the
    button gets the focus; with a boot change too, the new boot menu is read again as the starting
    point); OK then closes it. A switch to local time closes it as before. A password window closed
    without an answer says "Nothing was changed" in the dialog.
  - *Environment Variables*: below.
- **System Protection**: the backup timers listed in `~/.config/nfua/sysprop/backups.json` (your
  own file, none by default: a JSON list of `{"title", "timer", "service", "user": true|false}` plus
  optional `icon` drive|cloud, `what`, `where`, `restore`, `size_path`, `size_hint`, `run_note`; see
  `sysinfo.backups_file()`) with last / next run; **Create…** runs the selected one now through systemd (the system unit
  asks polkit); Configure… = what, where, how to restore. Restore points come from **nfua-restore**
  (`restore.py`, commands only, none of its code imported): the first row "System disk (system)"
  shows `nfua-restore --status --json` (protection On / Off, points, used space, newest, a pending
  restore); **System Restore…** = `nfua-restore --wizard`, and with the System disk row selected
  **Configure…** = `--configure-dialog`, **Create…** (shield) = `--create-dialog` (greyed "Turn on protection
  with Configure first" while protection is off). The row is read again when that window closes. Without
  nfua-restore (no row, buttons greyed "not installed") or without its root helper (greyed with the
  install hint). CLAUDE* is passed on, so nfua-restore's own gate keeps a Claude-started window read-only.
- **Remote**: Game & Desktop Streaming Host (**Sunshine** via `dev.lizardbyte.app.Sunshine` Flatpak, `sunshine` binary, or user `sunshine.service`: live Running/Stopped status, Start/Stop, Start at login, Open Pairing Web UI `https://localhost:47990`, Private Network Firewall shortcut to `nfua-firewall`, or 1-click **Install Sunshine…** via `nfua-install --page browse --entry sunshine`), **Moonlight** client (**Open Moonlight** or **Install Moonlight…** via `nfua-install --page browse --entry moonlight`), and read-only **OpenSSH / xrdp** status with a link to `nfua-services`. Service/autostart controls stay gated in an automation session (`CLAUDE*` / `$NFUA_SYSPROP_READONLY`).

## Environment Variables

**User variables** = every file in `~/.config/environment.d` (systemd's format, read exactly as
systemd's generator reads it; the tests compare with the real generator). New variables go to
**`99-nfua-sysprop.conf`**; a variable that lives in one of your own files (`proton-fps-limit.conf`,
`nvidia-shader-cache.conf`) is changed **in that file**, after a backup. `${NAME}` (or `%NAME%`, the
Windows way) uses another variable; `$$` is a dollar sign. The Scale names in `~/.xsessionrc`
(`QT_SCREEN_SCALE_FACTORS`, `XCURSOR_*`) and `QT_QPA_PLATFORMTHEME` are shown greyed with their owner.

**System variables** = `/etc/environment` (every account at sign-in, sudo and ssh; system services
keep their own), through the root helper: red warning, polkit, backup. Values are written as
`NAME="value"`; `$ " ' \` and back quotes are refused (pam_env and systemd would read them
differently). Package files in `/etc/environment.d` and the variables the sign-in sets (`HOME`,
`DISPLAY`, `XDG_*`, `DBUS_*`, …) are listed greyed with where they come from; **Where does each
variable come from?** shows the whole session with its sources.

**PATH** (and other folder lists): Windows 10's list editor (New, Edit, Browse…, Delete, Move Up /
Down, Edit text…). In your user Path, the inherited Path is one greyed row: your folders below it
come after the system's (Windows' order), above it before.

**Typed confirmation** (red, you type the name): session names (`DISPLAY`, `XAUTHORITY`, `DBUS_*`,
`XDG_*`, `HOME`, `USER`, `SHELL`, `LOGNAME`, `PWD`, `SESSION_MANAGER`), loader names (every `LD_*`,
and the interpreter / toolkit names that make programs load or run extra code: `PYTHONPATH`,
`PYTHONHOME`, `PYTHONSTARTUP`, `PYTHONUSERBASE`, `BASH_ENV`, `ENV`, `GTK_MODULES`, `GTK3_MODULES`,
`GTK_PATH`, `GIO_EXTRA_MODULES`, `QT_PLUGIN_PATH`, `QT_QPA_PLATFORM_PLUGIN_PATH`, `GCONV_PATH`,
`PERL5LIB`, `PERLLIB`, `PERL5OPT`, `RUBYLIB`, `RUBYOPT`, `NODE_OPTIONS`, `JAVA_TOOL_OPTIONS`;
`LOADER_NAMES` in `service/spservice.py`), a PATH without `/usr/bin` and `/bin`, and a **system** PATH
with a folder in front of the system's own (anything before `/usr/bin` / `/bin` other than
`/usr/local/sbin`, `/usr/local/bin`, `/usr/sbin`, `/sbin`), or a relative / empty entry anywhere
(`spservice.path_prepends`; a folder added at the end stays the plain tier). A system loader name or
PATH prepend asks for the password every time (`system-env-risky`), never the 5-minute cached one. The warning gives the text-
console undo. The helper checks the system ones again (a risky name it was not told is confirmed is
refused before polkit is asked).

New values apply to programs started **after you sign out and back in**.

### The sign-in importer (`nfua-sysprop-signin`)

systemd reads `environment.d` only for user services. `~/.xsessionrc` runs (after the Scale block,
before the keyring block):

```sh
[ -x "$HOME/.local/bin/nfua-sysprop-signin" ] && eval "$("$HOME/.local/bin/nfua-sysprop-signin" --sh 2>/dev/null)" || true
```

It exports every variable whose last setter (systemd's order over all environment.d folders) is one
of your files (all of them; only `99-nfua-sysprop.conf` with `import_all` false). **From the next
sign-in, the Proton FPS cap (`DXVK_FRAME_RATE`, `VKD3D_FRAME_RATE`) and the NVIDIA shader-cache
variables reach programs started from the desktop too** (until now only services had them). Never:
the session names and the Scale names above (skipped, named in the log). PATH is never replaced:
the current `$PATH` stays (`~/.local/bin` from `~/.profile` included) and your folders are added
before / after it as your file puts them, without duplicates. Any error: it prints nothing and exits
0. About 16 ms. Log `~/.local/state/nfua/sysprop/signin.log`, names only. `--check` shows what it
would do (names and PATH folders, JSON).

After a computer rename it also removes, at the first sign-in after the restart, the `Singleton*`
links of browser profiles (Chrome, Chromium, the Claude app, claude-chrome) that still name the old
computer and whose process is not running: otherwise Chrome says the profile is in use on another
computer.

## How a change happens (the UAC shield)

A **root helper** on the system bus, `io.github.nfuaos.SysProp1` (until the root step above: `org.win10shell.SysProp1`), does every root step, on the
firewall's model:

- **bus-activated** (`/usr/share/dbus-1/system-services/io.github.nfuaos.SysProp1.service`), runs
  `/usr/bin/python3 -I /usr/local/libexec/nfua-sysprop/nfua-sysprop-service`, a root-owned **copy**
  of `service/spservice.py`; ends after 60 s idle. Root never runs code from the user's folder.
- **polkit decides every call** (`/usr/share/polkit-1/actions/io.github.nfuaos.sysprop.policy`):
  `…read` (boot menu, preview, backups list) = yes, no prompt; `…system-env` = password, kept 5
  minutes; `…system-env-risky`, `…boot`, `…hostname`, `…restore` = password every time;
  `…hostname-tidy` and `…probe` (os-prober) = kept 5 minutes.
- **Typed requests**: every field checked; files written atomically (same-folder temp file, fsync,
  rename, owner and mode kept) after a backup in `/var/lib/nfua-sysprop/backups/<kind>/<time>/`
  (30 per kind); a change is refused when the file differs from the one the window showed (base
  SHA-256). `update-grub` runs with a fixed environment, no shell.
- **No change from a Claude session**: the window greys every change button (user variables too)
  when a `CLAUDE*` variable is set (also with `$NFUA_SYSPROP_READONLY` and inside a test harness),
  and the helper refuses a change when the caller or any parent process has one, before polkit.
- Log `/var/lib/nfua-sysprop/changes.log`: method, names, result, never a value.

| method | action |
|---|---|
| `GetBootEntries() → s` | read |
| `PreviewBootSettings(a{sv}) → s` | read |
| `SetBootSettings(a{sv}) → s` | boot |
| `SetSystemEnvironment(a{ss} set, as remove, as confirmed, s base) → s backup` | system-env / system-env-risky |
| `SetComputerName(s name, s base) → s` | hostname |
| `TidyHosts() → b` | hostname-tidy |
| `ListBackups() → s` | read |
| `ProbeOtherSystems() → s` (1.1) | probe |
| `RestoreBackup(s kind, s name) → s` | restore |

A closed password window (`Dismissed`) is never silent: the dialog's status line or a short message says
nothing was changed. Every background call hands its answer to its window only while that window
exists (`ui.Job(..., owner=)`): a window closed and deleted meanwhile drops the answer.

Errors `io.github.nfuaos.SysProp1.Error.NotAuthorized | Dismissed | AutomationSession | Invalid | Changed | Failed | Busy`.
At most 16 calls run at once (one thread each, `MAX_CALLS`); a 17th gets `Busy` at once. The parent walk
of the Claude gate reads at most 128 parents (`MAX_DEPTH`) and refuses a deeper chain. **RestoreBackup**
of a boot backup runs `update-grub` itself, under the same lock as the restore; when it fails (or makes a
menu without any system) `/etc/default/grub` and `grub.cfg` go back to the copy taken just before the
restore and the call fails.

## Hard blocks (everything else: warning + confirmation + polkit)

1. Deleting the signed-in account's profile (breaks the running session; Windows greys it too).
2. No Visual Effects box switches the xfwm4 compositor on (CLAUDE.md rule).
3. Format limits, not locks: names / values the files cannot carry, hostnames outside hostname(7),
   a default OS that is not in the current boot menu.

## Install / undo (you run these; a Claude session may only use `--dry-run` and `--status`)

```
python3 <repo>/install.py --dry-run     # what it would do
python3 <repo>/install.py               # your part + the system part with sudo
python3 <repo>/install.py --status
python3 <repo>/install.py --undo
```

The install changes no system setting. The helper is refreshed only by running `install.py` again
(`--status` says `"service_current": false`). Undo removes your part (launchers, menu entries,
icons), the helper, its D-Bus and polkit files and `/var/lib/nfua-sysprop` (a copy goes to
`~/.local/share/nfua/sysprop/removed-state-<time>-<random>/`, 0700: root only reads the folder with
`tar` into a pipe and install.py unpacks it as you into a folder it made itself; root writes nothing in
your folders). Undo removes only the root files install.py itself writes (the new and the old names): a
path in your record (`install-root.json`, your own file) that is not one of them is named and left alone;
every `rm` gets `--`. Your `99-nfua-sysprop.conf` stays; the
`~/.xsessionrc` line does nothing without the launcher.

**Recovery from a text console** (Ctrl+Alt+F3) if a change ever breaks the sign-in:
`rm ~/.config/environment.d/99-nfua-sysprop.conf` (user variables),
`/usr/bin/sudo /usr/bin/cp /var/lib/nfua-sysprop/backups/environment/<newest>/environment /etc/environment`
(system variables), `sudo cp /var/lib/nfua-sysprop/backups/boot/<newest>/grub /etc/default/grub && sudo update-grub`
(boot menu), `sudo cp …/backups/hostname/<newest>/{hostname,hosts} /etc/` (name). Before the root step the
folder is `/var/lib/win10sysprop`.

## Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-sysprop` (architecture all) under DIR and nothing
else (no home folder, no folder move, no sudo, no systemctl, no bus reload; `packaging/package.toml` has the
control fields):

- the code in `/usr/lib/nfua/nfua-sysprop/` (no tests, docs, shots, installer, and none of the user install's
  root files from `system/`; `service/spservice.py` stays: the window imports it for its checks),
  `/usr/bin/nfua-sysprop`, the sign-in importer `/usr/bin/nfua-sysprop-signin` (`python3 -I`, as the user
  launcher), the three menu entries and every icon size the user install puts in hicolor (the carried PNGs byte
  for byte);
- the root helper (plan 3.3) `/usr/libexec/nfua/nfua-sysprop-service` (the repo's `service/spservice.py` byte for
  byte, the same file name as this PC's copy), bus-activated by
  `/usr/share/dbus-1/system-services/io.github.nfuaos.SysProp1.service`
  (`Exec=/usr/bin/python3 -I -B /usr/libexec/nfua/nfua-sysprop-service`, `User=root`), its bus policy in
  `/usr/share/dbus-1/system.d/` and the polkit actions in `/usr/share/polkit-1/actions/`; the state folder
  `/var/lib/nfua-sysprop` is made by the helper at its first change;
- `/etc/X11/Xsession.d/45nfua-sysprop-signin` (a conffile): the sign-in importer at every sign-in to the NFUA
  session (`DESKTOP_SESSION=nfua`; plain Xfce is untouched), sourced after the user's `~/.xsessionrc`, never
  fails the sign-in. On this PC the `~/.xsessionrc` line does the same job.

Nothing is enabled or started. `install.py` refuses (exit 2, nothing written) on a computer where the package's
helper is in `/usr/libexec/nfua` (dpkg owns it; `--user-only` still installs the user part), and `--undo` leaves
that helper and `/var/lib/nfua-sysprop` alone. The window's "helper current" check reads the package's copy first.
Everywhere else (this PC) the user install, `--status` and `--undo` are unchanged (checked against the last
commit before the package mode in a throwaway HOME + fake root: `tests/system_stage_test.py`,
`tests/data/user-install-eafd209.json`).

## Files

| file | what |
|---|---|
| `run.py` | front end, no Qt: hooks, `--list`, hand-over to the open process |
| `app.py` | the process: windows, dialogs, socket commands (`SHOW`, `TAB<TAB>name`, `OPEN<TAB>dialog`, `PING`, `QUIT`), theme |
| `props.py` | System Properties and its tabs, Computer Name/Domain Changes |
| `envdlg.py` | Environment Variables, New / Edit variable, the list editor, the sources view |
| `envmodel.py`, `envd.py` | what the lists show and write; environment.d as systemd reads it |
| `signin.py` | the sign-in importer (`~/.local/bin/nfua-sysprop-signin`) |
| `startup.py`, `perf.py`, `profiles.py` | Startup and Recovery, Performance Options + Virtual Memory, User Profiles |
| `sysinfo.py`, `sysbus.py` | reads (name, workgroup, swap, profiles, backups, effects); the D-Bus clients |
| `service/spservice.py` | the root helper (installed as a copy) |
| `system/` | D-Bus activation file, bus policy, polkit policy |
| `look.py`, `icons.py`, `ui.py` | style sheet, drawn icons, shared dialog parts (the red warning) |
| `appicon.py`, `icons/app/` | the app icon: the user's set "Apps & Admin Tools", picture `admin-sysprop` (CC0), the set's exact PNG per size + SVG (`SOURCE.txt` = sha256 + origin); slot `sysprop.app` in `assets/slots.json`; installed byte for byte (`tests/appicon_test.py`) |
| `install.py` | install / `--dry-run` / `--status` / `--undo` |
| `tests/` | `all.sh` and the suites |

Test variables: `NFUA_SYSPROP_BUS_ADDRESS` / `NFUA_SYSPROP_USER_BUS_ADDRESS` (stand-in buses),
`NFUA_SYSPROP_ROOT` (the throwaway root the window reads), `NFUA_SYSPROP_TOOLS_DIR` (stand-in
programs), `NFUA_SYSPROP_INSTALL_ROOT` (install.py's fake root), `NFUA_SYSPROP_READONLY`.

## Look and size

Fonts by the shell's roles (`nfua_common.fonts`: "ui" for the drawn "?" icon, "mono" for diffs and
paths), no fixed family. Drawn icons (the computer's outline is light on the dark page, dark on the
light one) are drawn again on a live Dark <-> Light switch (`ui.refresh_icons`). Every dialog body
sits in a frameless scroll area: on a short work area (1366x768 at 100 %) a dialog taller than it
(Startup and Recovery) is clamped inside it and its body scrolls; the buttons stay on screen. Labels
with an access key have a buddy (Alt+key moves the focus to the field); a label without one shows a
typed `&` as it is (the app's `ui.Style` over the library's access-key style); a name put into a
button or group title is escaped (`ui.amp`).

## Tests

`bash tests/all.sh` (about 40 s, 447 checks): the helper's logic on a throwaway root with a stand-in
`update-grub` that can fail, write a menu without systems, forget the default or keep the os-prober
entries (rollback checked), os-prober on / off / unset, the stand-in os-prober (140); environment.d against **systemd's real generator** on throwaway folders, including your real
files' variable names with fake values, the importer's PATH rules, shell output, fail-safe, names-only
log, speed, stale browser locks (89); the helper over a private dbus-daemon with a stand-in polkit:
action per method, interaction flag, refusals, the Claude gate (also a clean child of a CLAUDE*
parent), base-hash refusal, log without values, idle exit, ProbeOtherSystems, the hostnamed, timedated
and systemd stand-ins (58); every window on a hidden screen with pictures in both looks, incl. os-prober
off / on, the probe, the clock to UTC and back, a polkit refusal, the .reg bytes, an old helper (141); processes and hooks (36); install.py
in a fake root with a trap sudo, plus install.py's own refusal of sudo inside a harness or with a throwaway HOME; `--root-rename` / `--undo` on fake roots built from this PC's live old-name install (copied read-only): the move, a second run, undo byte for byte, undo after the helper wrote, both state folders, the gates, real root unchanged (63); the wave B2 checks (UTC keeps Startup open, late
callbacks after a window is deleted, buddies, `&` shown, font roles, icon contrast and a live switch;
`tests/b2_test.py`) and every window on a 1366x728 screen at 100 % (`tests/fit_test.py`); 30 + 20 quick start-and-quit runs. Every suite checks that the
real `/etc/environment`, `/etc/default/grub`, `/etc/hostname`, `/etc/hosts`, `/boot/grub`,
`~/.config/environment.d`, `~/.xsessionrc` and your real install (the helper copy, its D-Bus and polkit files under the new and the old names, `/var/lib/nfua-sysprop`, `/var/lib/win10sysprop`, the launchers) did not change; inside a harness the window finds no real program (no `$NFUA_SYSPROP_TOOLS_DIR` = none). Never `:0`, never the system bus, never
`update-grub`.

## Not seen yet

The real polkit prompt, real bus activation, a real `update-grub` and a real rename: a Claude session
never runs them. The first install and the first change are yours.
