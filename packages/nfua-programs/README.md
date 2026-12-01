# Uninstall a program (`nfua-programs`)

The classic Control Panel page "Uninstall or change a program", dark or light, for NFUA OS
(Xfce 4.20 / X11). It lists what is really installed on this machine and
can really uninstall it, behind a simulation, a confirmation and a protected set.

Python 3 + PyQt6 on `nfua_common` (found by `wire.py`: `$NFUA_COMMON`, else next to this app's folder) (instance socket, `cli` strict hooks, `config`,
`qt.winstate`, `qt.accesskeys`, `theme`, `fmt`, `installer`, the hidden-test harness). Not
resident, no hotkey, no autostart. Local git repo, never pushed. Brief:
the programs brief in the shell's notes.

**The shell folder** is the folder this app's own folder sits in (`$NFUA_PROGRAMS_SHELL_DIR`
overrides it; the tests point it at their throwaway home).

## Use

```
nfua-programs                  open the window, or bring the open one to the front
nfua-programs --select NAME    open with that program selected (name, part of one, package
                               name, or a row key such as deb:htop)
nfua-programs --list [--tools | --all]
                               print the installed programs (--tools: with the tools you
                               installed; --all: with those and the system components)
nfua-programs --simulate NAME  print what uninstalling NAME would do (simulation only)
nfua-programs --status         JSON: running, pid, counts by kind, protected count
nfua-programs --get KEY | --set KEY VALUE | --do refresh
nfua-programs --quit           close the window (refused while an uninstall runs)
```

Nothing can be uninstalled from the command line: only in the window, after the confirmation.

| key | values | default | what |
|---|---|---|---|
| `show_tools` | true / false | false | show the tools you installed by name that have no launcher (command-line and build tools) |
| `show_system` | true / false | false | show system components (libraries, base packages, runtimes); includes the tools |
| `max_also_removed` | 0 to 25 | 10 | an uninstall that would remove more OTHER packages than this is refused |
| `refresh` | action | | read the installed programs again (`--do refresh`, F5) |

In the window: Enter, Delete, a double click, the context menu and the Uninstall button start
the uninstall of the selected row (Delete passes the same gate as the button); F5 refreshes;
Ctrl+F / Ctrl+E / F3 go to the search box, Esc clears it, Enter there puts the focus on the
first match in the list; typing in the list jumps to the first name that starts with it; arrows
move. Tab goes search box → left-pane links (Enter or Space follows one) → command bar → list
→ round again. Organize has "Show tools you installed", "Show system components", Refresh and
"Open the uninstall log folder"; the view button (and a right click on the header) switches
columns on and off. Sorting is by value (size, date), the order and the column widths are remembered.

Navigation row (`navbar.py`, kept apart so the library's shared Control Panel address bar can
replace it): Back / Forward (Alt+Left / Alt+Right, Backspace in a list, the mouse's side
buttons), Recent locations (the small arrow: the history, newest first, the current one
ticked), Up (Alt+Up: Installed Updates → Uninstall a program → the Control Panel's Programs
page). The address bar shows Control Panel ▸ Programs ▸ Uninstall a program [▸ Installed
Updates]: each crumb goes there, each ▸ lists the places under it (Control Panel: All Control
Panel Items and its categories; Programs: Uninstall a program, Default Programs). Control Panel
places open the Control Panel window (`nfua-settings --control home|all|<category>`, `--control
--item defaults`); this window stays where it is. A click on the empty part of the bar, Alt+D,
Ctrl+L or F4 lets you type: a crumb path with any of `\ / > ▸` (Control Panel\Programs\Installed
Programs), a single name or alias (Installed Updates, Programs and Features, appwiz.cpl), or a
folder (absolute or `~`, opened by the file manager); anything else gets "Cannot find"; Esc
leaves it. Refresh at the right end of the bar = F5. The search box filters the list as you
type; every place starts with it empty.

Left pane: **Control Panel Home** opens the Control Panel (`nfua-settings --control home`);
**View installed updates** shows the package upgrades of the apt history (read-only, newest
first) and turns into **Uninstall a program** there. Without Settings installed the Control
Panel link is not drawn, its crumbs are plain text and Up stops at Uninstall a program.
The classic **Turn features on or off** and **Install a program from the network** are
not drawn: nothing on this system is an honest equivalent (the system components are in the
list, behind their switch).

## What is a program

The list has three tiers (two switches in Organize, both off by default):

- **Applications** (the default view, "things I installed"): packages with a launcher shown
  in the menus, AppImages, hand-installed folders, games, snap / flatpak applications and the
  shell apps. 54 on this PC.
- **Tools you installed**: packages installed by name that have no launcher (arduino-cli,
  aria2, build-essential, cmake, dotnet-sdk, gh, meson ...). 16 on this PC. Two switches were
  chosen over a collapsed group: the list stays one flat, sortable details list.
- **System components**: everything else, and every protected package without a launcher
  (lightdm and its greeter, the keyring, xcape ...): nothing that could be removed here anyway.

`--select NAME` shows a hidden row of any tier by itself.

One row per application the user would recognise, not per package (`inventory.py`):

| kind | found how | Publisher | Installed On | Size | Uninstall |
|---|---|---|---|---|---|
| deb | a package that owns a launcher shown in menus (`dpkg-query -S`; a user launcher over a packaged one keeps the package), or one installed on purpose: named in a user's `apt install` in `/var/log/apt/history.log` and not a library / -dev / font / language package | Origin of its repository (`apt-cache policy`), else the maintainer's name | time of its dpkg file list (last unpack) | Installed-Size plus what the simulation removes with it | `apt-get remove` |
| snap | `snap list` | snap publisher | the .snap file | the .snap file | `snap remove` |
| flatpak | `flatpak list --app` | remote | its folder | as flatpak says | `flatpak uninstall` |
| AppImage | launchers and start scripts that lead to one; files in `~/.local/opt`, `~/Applications`, `~/Games`, `/opt` | unknown (blank) | file date | file size | Trash |
| folder | a launcher whose command (through its start script) leads into `~/.local/opt/X`, `~/Applications/X`, `~/Games/X`, `/opt/X`, or a folder one level inside Downloads / Desktop / Documents / home; and every folder in the first four places | unknown (blank) | folder date | counted in a worker | Trash, or its own uninstaller |
| Steam game | `appmanifest_*.acf` of every Steam library | blank | LastUpdated | SizeOnDisk | handed to Steam (`steam://uninstall/ID`) |
| shell | the projects of the shell's `apps.toml` (its folder found through `nfua_common.apps`, new name first, then the old one; an app's `dir` that names a folder not there yet is looked up the same way) and anything else in the shell folder with a launcher | the user | first commit | folder | never (protected) |

Not rows: settings pages of the desktop itself (`OnlyShowIn=XFCE` / `X-XFCE-SettingsDialog`
launchers do not make their package a program), Chrome web-app shortcuts (they belong to
Chrome), `NoDisplay` helpers. Everything else that dpkg has installed, the bases of snap, the
flatpak runtimes and Steam's Proton / runtime tools are **system components** (`system = True`),
shown with the switch. Packages of which only configuration files are left are not listed.

The scan takes about 0.35 s here (one `dpkg-query`, apt's `extended_states`, the launcher
files). Publishers, folder sizes, the shell apps' git data and one simulation per program run
in worker threads afterwards (about 15 s for 31 programs, 3 at a time); the window never waits.

## Needs a newer processor (the chip badge, since 2026-11-26)

A program that needs an instruction set extension this processor lacks gets an amber chip at the
lower left of its icon, the line "Needs AVX2: this processor doesn't have it" (or AVX-512, SSE4.2,
...) in its tooltip and in the details bar (the details bar's tooltip says why), the same words
at the end of its `--list` line, and `--status` gives `cpu` (`known`, `level`, `gaps`) and
`selected.cpu_gap`. A processor that has what the program needs shows nothing at all: on this PC
(AVX2, no AVX-512) no program is badged today. `cpucheck.py`, read-only, never a guess:

- **The processor**: the `flags` all processors share in `/proc/cpuinfo` (x86-64 level by the
  psABI flag sets). No flags (not readable, not x86): nothing is said about any program.
- **The program files' own marker**: the GNU property note "x86 ISA needed" (x86-64 baseline /
  v2 / v3 / v4) the build tools write into ELF files. The system's loader reads the same note and
  refuses to start a file whose level the processor lacks, so a marked file truly cannot run.
  Read are only the files a program starts with: a package's files in the bin folders and the
  files its launchers start; a program folder's top level, its `bin/` and its launchers' targets
  (at most 64 files, header and notes only; cached per file). Never libraries: a program may
  carry x86-64-v3 copies it loads only when the processor has AVX2 (glibc-hwcaps and the like).
  On this PC every marked program file says baseline (checked with `readelf -n`).
- **`cpu-needs.toml`** (shipped, no entries yet) and the user's own
  `~/.config/nfua/programs/cpu-needs.toml`: programs whose makers SAY they need a feature, for
  what files cannot show (an AppImage packs its program inside, Steam games are often built for
  another system, snaps, flatpaks, programs that check the processor themselves). Every entry needs a
  `source`; an entry without one or with an unknown `needs` is ignored. Names alone never count.
- Not found: a program built for AVX2 without the marker and without an entry. There is no
  catalog of programs to install here (this window only lists what is installed).
- The flags, the level and the marker reader are the shared library's (`nfua_common.cpu.flags` /
  `x86_level` / `level_flags`, `nfua_common.elf.isa_needed`; 0.2.37 or newer, `nfua_common.require`;
  Wave C). `cpucheck.py` keeps the data file, the start files and the verdict.

## Uninstalling

1. **Simulation first, always.** `apt-get -s remove <packages>` with the fixed options below
   (no root, changes nothing). The confirmation shows the program, under "This will also
   remove:" every other package the simulation lists (with version and size), the space freed,
   the automatic packages that will no longer be needed (announced, not removed), a note when
   `check-patches` has local patches for a package ("Local patches for this program exist"),
   and "Also delete its settings" (purge), OFF. Cancel is the default button.
2. **Refusal** (a dialog with the reasons and no Uninstall button) when:
   the program or anything the simulation removes is in the protected set; a held package would
   change; the removal would install or change another package; more than `max_also_removed`
   other packages would go; the simulation fails.
3. **The real run** is one visible job (`dialogs.ProgressDialog`): the gate
   (`tools.may_change`), a check for another package tool (`apt`, `apt-get`, `dpkg`,
   `aptitude`, `synaptic`, `unattended-upgrade`, ...), the simulation once more (a different
   result stops the job), then

   ```
   /usr/bin/pkexec --disable-internal-agent /usr/bin/env DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 /usr/bin/apt-get remove --yes
     -o APT::Get::AutomaticRemove=false -o APT::Get::allow-change-held-packages=false
     -o APT::Get::allow-remove-essential=false -o APT::Get::Download=false -o APT::Get::Fix-Broken=false
     -o DPkg::Lock::Timeout=0 -o Dpkg::Use-Pty=0  <exactly the simulated package names>
   ```

   No shell, no patterns; `uninstall.check_step` compares the command line with what the plan
   allows right before it starts. With "Also delete its settings" a second command,
   `apt-get purge` of the program's OWN packages only, after a simulation that it touches
   nothing else. The dialog shows the tool's live output in a details area; Cancel works only
   before the first command starts, the dialog and the window cannot be closed during the run
   (a running dpkg is never interrupted). A failure shows the tool's own message.

   **Root through polkit (Wave B2, X1)**: every root step starts with `pkexec
   --disable-internal-agent` (before: `sudo -n --`, which on a fresh install without
   passwordless sudo failed with no password prompt at all). The session's polkit agent shows
   its password window; when it is closed (pkexec exit 126) or polkit says no / no agent runs
   (127) the job ends with a clear sentence ("... was not uninstalled. The password window was
   closed, so nothing was changed." / "The system did not allow it ..."), never silently.
   `check_step` refuses a root kind (deb, snap, system flatpak) that does not go through
   pkexec and a user step that does. Uninstall stays the user's click: a Claude session or
   `NFUA_PROGRAMS_READONLY=1` stops at `tools.may_change` and never reaches pkexec; the tests
   use a stand-in pkexec (`tests/fakebin.py`, answers yes / dismissed / denied from the fake
   database), never the real pkexec or polkit.
4. **Log**: `~/.local/share/nfua/programs/log/<time>-uninstall-<name>.log`: what, when, the
   simulation and its output, each exact command, the full output, the result.
5. **Afterwards** the list is read again. Automatic packages that became unneeded are only
   LISTED ("N packages are no longer needed by anything"); "Review and remove..." is a separate
   uninstall of exactly that list: simulated, checked against the protected set, confirmed.

Never, anywhere: `apt autoremove` or an option that removes automatic packages, `update`,
`upgrade`, an install as a side effect, a held package, a forced option. The stand-in tools of
the tests record any such call as a failure.

- **snap / flatpak**: their own remove commands (`pkexec snap remove NAME`,
  `flatpak uninstall --noninteractive -y --user|--system REF`), the same dialogs. Neither has a
  simulation; the confirmation says so. Bases and runtimes are system components and are not
  removed along (`--unused` is never passed).
- **AppImages and hand-installed folders**: `gio trash` (never `rm`), with the launcher, the
  start script in `~/.local/bin` and user icon files listed in the confirmation; what cannot
  go (a launcher in a system folder) is listed as staying. Every path passes
  `uninstall.check_trash` (the program's own list, yours, not the home folder or one of its
  main folders, not a mount). A program that is not yours to move but has its own uninstaller
  (DaVinci Resolve in `/opt/resolve`) is handed to that uninstaller.
- **Steam games**: handed to Steam, which asks once more itself.
- **Repair** (debs only, shown only when it can work): reinstall of the SAME version from
  `/var/cache/apt/archives` with `apt-get install --reinstall --no-download NAME=VERSION`;
  simulated first, refused when it would touch anything else. No cached file: no button.
  "Change" is left out: nothing here means it.

### Protected programs (the shield)

`protect.py` builds the set when the window opens; `protected.toml` is the explicit part.

1. **`protected.toml`**: package name patterns with their reason (kernel and modules, systemd /
   udev / dbus, the X server, LightDM and its greeter, the Xfce core, the NVIDIA driver,
   NetworkManager, PipeWire / WirePlumber, GRUB / shim, Python 3 + PyQt6 / GTK bindings, sudo,
   apt / dpkg, the keyring), merged with the user's own untracked
   `~/.config/nfua/programs/protected.toml` (same format, optional: this PC's own programs,
   packages and folders), plus the shell folder and everything in it. Patterns are only
   compared, never given to a tool. `--status` → `protected_set` names both files and the
   user file's counts (`user_patterns`, `user_paths`).
2. **dpkg**: `Essential: yes`, `Priority: required / important`.
3. **The running session**: the packages of the processes this session runs through (the chain
   above the program up to PID 1, the X server, the services of `xfce4-session` and of the
   user's systemd), without packages that are applications with a launcher.
4. **The running shell apps**: every packaged file a process started from the shell folder has loaded
   (`/proc/<pid>/maps`), i.e. the libraries the shell really runs on.
5. Every row of kind shell, and every held package.

A program is refused when the simulation lists ANY protected package, so a library far below
the desktop is caught through what depends on it. Rows get the shield before being tried: from
the set, and from their background simulation.

**The limit of 10 other packages**: on this machine (2026-11-15, all 31 unprotected package
programs simulated) none takes more than 3 others with it (Remmina: its 3 plug-ins; qmake6: 3);
a removal that wants more than 10 is a library or a platform that other programs depend on,
not one program. Settable 0 to 25, never unlimited.

Seen on this machine: `ninja-build` and `info` (TeXInfo) are refused because apt would install
a replacement (`ninja-build:i386`) to keep another package satisfied; Thunar and the
Application Finder are refused because the `xfce4` package goes with them.

## Safety of this project's own tests

- `tools.py`: with `$NFUA_PROGRAMS_ROOT` set (the sandbox) every tool comes from
  `$NFUA_PROGRAMS_BIN` and a real package tool is never run; without it the tools are fixed
  absolute paths. `tools.may_change()` is the last gate before any change: False with
  `NFUA_PROGRAMS_READONLY=1`, and False on the real system whenever the program was started
  from a Claude session (any `CLAUDE*` variable). So a Claude chat can open the real window
  and simulate, but cannot uninstall. The desktop's own launchers start it without those
  variables.
- `tests/fakebin.py`: stand-in `apt-get`, `apt-cache`, `dpkg-query`, `snap`, `flatpak`, `pkexec`, `sudo`,
  `steam`, `check-patches` (and fenced pass-throughs for `gio`, `git`) on a fake package
  database, with a program whose removal takes the desktop with it, a held package, a locked
  dpkg, a failing removal, a removal that would install something, a suite with 12 dependants.
- `bash tests/all.sh`: 531 checks, about 1.5 min; its last lines name every failed check
  ("FAILED CHECKS:") and a suite that died or ran into its time limit; `ALL_LOG=DIR` keeps
  each suite's full output: model (no screen), window and real keys /
  mouse under xfwm4 on a private hidden screen, the front end as processes, the installer, and
  one read-only pass over the real machine (`tests/live_readonly.py`: list, protected set,
  three simulations, command lines built but never started).
- `tests/live_shot.py` (by hand, read-only): pictures of the window showing the real machine.

## Starting and leaving (fixed 2026-11-15 after a flaky run)

- **Cold start**: the front end asks a running window with `instance.deliver(..., starting=False)`.
  The default (`starting=True`) keeps trying for 10 s when nobody listens: every cold start
  waited 10 s. Now about 0.25 s to the first answer.
- **Leaving**: closing is final (`Window.closing`; the window emits `left`, the application
  quits). A request that arrives while the window is leaving is answered `BUSY closing`; the
  new start waits for the lock and becomes the window. Then, in this order: the command
  socket is closed, the lock released, the workers told to stop and joined
  (`Window.stop_workers`, every worker is started through `Window.spawn`), the Qt objects are
  kept referenced (`app._KEEP`) and `run.py` leaves through `os._exit`. Without the last two
  steps Python freed the application object before the window as `main()` returned: a native
  crash (segfault in sip) in 8 of 40 quick start-and-quit runs, also for a user who closes
  the window. The window cannot be closed, and `--quit` is refused, while a job checks or runs.
- Leftover packages found while the result dialog is still open are kept and shown when it
  closes; an Uninstall pressed during a list refresh is answered, not dropped.

## Names, folders and the move to them (NFUA phase 2b)

- Command, desktop file, window class, socket and lock: `nfua-programs`; environment
  variables `NFUA_PROGRAMS_*`; display name **Uninstall a program** (the Control Panel link's wording; user, 2026-11-19; was Installed Programs, before that Programs and Features: both still work as typed address-bar aliases).
- Settings, window state and the user's own `protected.toml`: `~/.config/nfua/programs/`;
  uninstall logs: `~/.local/share/nfua/programs/log/`; style-sheet pictures:
  `~/.cache/nfua/programs/img/` (all through `nfua_common.paths`).
- **Once** (every start, and install.py, call `wire.migrate()`): the old settings folder and
  the old log folder are COPIED to the new places (`paths.migrate`: never moved, nothing
  happens once the new folder exists). Until then the protected set reads the old folder's
  `protected.toml` where it is, so the user's own entries keep the shield in a run that has
  not copied yet (a read-only pass).
- Other apps are found only through `nfua_common.apps`: Settings
  (`apps.run_args("nfua-settings")`), the shell's folder for its `apps.toml`
  (`apps.folder("nfua-shell")`). Other apps open this one with
  `apps.command("nfua-programs")`: plain shows the list, `--select NAME` a program.
- Old names are never created any more (phase 4 wave 2c, 2026-11-21): install.py makes no old command link or hidden old menu entry and leaves any still on disk alone (the coordinator removes them); `--status` shows a moved-out old-name file of an earlier version as `retired`; `--undo` still puts the pre-rename state back.

### Icon slots (`assets/slots.json`, `nfua_common.assets`)

Every picture the app draws itself is a slot; while no source is assigned, our own drawing
(origin: ours, no image files of others) is used. The programs' own icons come from the icon
theme and are not slots.

| slot | where | sizes | today |
|---|---|---|---|
| `programs.app` | window / taskbar / menu icon, breadcrumb picture, details pane with nothing selected | 16 to 256 | `appicon.py` (installed from `icons/nfua-programs-<size>.png`) |
| `programs.program` | a program without an icon of its own | 16, 32, 48 | `icons._program` |
| `programs.component` | system components, installed updates | 16, 32, 48 | `icons._component` |
| `programs.shield` | the "protected" shield | 16, 32 | `icons._shield` |
| `programs.cpu-gap` | the "needs a newer processor" chip (lower left of a program icon) | 16, 32 | `icons._cpu_gap` |
| `programs.glyph-back`, `-forward`, `-up`, `-search`, `-right`, `-down`, `-view`, `-refresh` | address bar, search box, breadcrumb, menus / header arrows, command bar (tinted) | 16 | `icons.glyph` |

## Files

| file | what |
|---|---|
| `run.py` | light front end (no Qt when a window is open) |
| `wire.py` | library path, app name, socket, settings table, settings folder, the one-time copy of the old folders |
| `tools.py` | tool paths, sandbox fence, the change gate |
| `inventory.py`, `aptlog.py` | what is installed; the apt history |
| `protect.py`, `protected.toml` | the protected set |
| `cpucheck.py`, `cpu-needs.toml` | the processor badge: the ELF marker, the data file |
| `uninstall.py` | simulation, plan, refusals, command lines, Trash fence, repair, log |
| `app.py`, `dialogs.py`, `look.py`, `icons.py` | the window, the dialogs, sizes and style, icons |
| `appicon.py`, `make_icons.py`, `icons/` | the app icon (a software box with a disc in front of a program window; 16 to 48 as hand-set hard pixels, 64 to 256 the full drawing); `python3 make_icons.py` writes `icons/*.png` and `shots/icon-sheet.png` (old and new, on white, on the taskbar and start menu colours), `--check` compares; `install.py` installs the files of `icons/` |
| `install.py` | launcher `nfua-programs`, `nfua-programs.desktop` (keywords "Add or remove programs", uninstall; `appwiz.cpl` is only a Run-box alias), icons; no old-name files; `--undo`, `--status` |
| `assets/slots.json` | the icon slots (below) |
| `shots/` | pictures from the hidden screen (not in git) |

## Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-programs` (architecture all) under DIR and
nothing else (no folder copy, no home folder; `packaging/package.toml` has the control fields): the code in
`/usr/lib/nfua/nfua-programs/` (no tests, docs, installer, icon maker or `icons/` folder),
`/usr/bin/nfua-programs`, the menu entry (same keys as the user install, `Exec=nfua-programs`) and the files
of `icons/` in the nine hicolor sizes, byte for byte (the app's own copies; a user's slot choice is never
read). No autostart (on demand). Depends: PyQt6, apt (apt-get / apt-cache), pkexec (the root steps),
libglib2.0-bin (`gio trash`); Recommends xdg-utils (help links, folders), Suggests git (dates of shell
projects). On the distro the shell folder is `/usr/lib/nfua` (the folder this app sits in): protected, and
the libraries the processes started from it have loaded are protected too. The user install (`install.py`,
`--undo`, `--status`) is unchanged: `tests/test_system_stage.py` (step `stage` of `tests/all.sh`) compares it
with the stored reference of deaea73 (`tests/userinstall.py`, `tests/data/`).

## Known limits

- Numbers, sizes and dates go through `nfua_common.fmt` only (tested with en_US and uk_UA);
  access-key underlines show only while Alt is held (`qt.accesskeys`; tested in the window and
  in the confirmation and refusal dialogs with real keys). The pictures `shots/real-*.png` are
  taken with the user's real Region file (dates 14.11.2026, sizes 451 MB); the other pictures
  with the harness pin en_US.
- Not seen on the real screen and never run for real: the first real uninstall is the user's.
- snap and flatpak are not installed on this PC: those paths are tested against the stand-ins
  only.
- Simulations are not cached between starts: shields that come only from a simulation appear
  some seconds after the window opens (static shields at once).
- Sizes of debs are dpkg's Installed-Size; publishers of hand-installed programs are unknown
  and left blank rather than guessed.
- After an uninstall the start menu and taskbar are not told: pins of a removed program are
  found by `nfua-shell --doctor`.

## Light look, texts and small screens (2026-11-27)
- The View button's glyph takes the mode's glyph colour and is redrawn on a live switch (it was
  the dark look's `#e6e6e6`, invisible on the light bar).
- The details line with the help link is rich text: the package's homepage and summary are
  HTML-escaped (shown as they are), and only `http(s)` homepages become links. Name, facts and
  warning lines are plain text. Place titles in the crumbs and menus get `&` doubled.
- 1366 x 768 at 100 %: the window's minimum and first-open size and the confirmation fit
  (`tests/theme_test.py light`).
