# Win10 shell tools (win10shell)

One command over all the Windows 10 shell apps in `<apps>`, and one test that runs them
together. Built 2026-11-14. Brief: `<apps>/notes/briefs/win10shell.md`. Notes:
`<apps>/notes/win10shell.md`. Local git repo, never pushed.

The user's own settings of a PC live outside the repo in `~/.config/win10shell/config.toml`
(untracked; missing = defaults). So far one key: `keep_displays = [":99"]`, the displays a
non-test X server keeps for good (e.g. a hidden browser), which the doctor's leftover check and
the orphan check never list (default: none).

`<apps>` is the folder that holds every app: the parent of win10shell's own folder (a `-dev`
worktree beside it gives the same one); `$NFUA_APPS_DIR` overrides it (the library's name), and
every suite gets it as `$WIN10SHELL_ROOT`, so a copy run from a commit export still finds the
real folder. No user name or home
path is written into the code.

    nfua-shell --status [app…] [--json]        one line per app
    nfua-shell --restart [app…] [--dry-run]    restart resident apps
    nfua-shell --test [app[:suite]…] [--slow] [--force] [--list] [--committed] [--live-tree]
                                    (no app = every app; `--test shell` = only win10shell's own suites)
    nfua-shell --doctor [--json]               consistency checks
    nfua-shell --list                          app ids

`~/.local/bin/nfua-shell` (and the old name `~/.local/bin/win10shell`, kept while callers use it) is a link to `nfua_shell.py` (`win10shell.py` in this folder is a link to it too) (Python 3, needs `psutil`; no window,
not resident). `--status` and `--doctor` only read. Nothing here clicks, types on or pictures
the real screen `:0`.

## The app list: `apps.toml`

Everything the command knows about an app is one `[[app]]` entry in `apps.toml` (the header of
the file explains every key). **A new app = one new entry**: id, folder, kind, how its processes
are recognised, its own status command, its own restart path, its safe test suites.
Nothing about a particular app is written in `nfua_shell.py`.

## `--status`

An app with `switched_on_when` in `apps.toml` (Win key tap `keys`: `~/.config/autostart/win10keys.desktop`,
made by its `install.py`) shows as `not switched on` until that file exists, and is left out of
the resident checks of `--doctor` and of a bare `--restart`; once it exists it is a normal resident app.

Columns: state, pid of the main process, memory (resident, all its processes), how it is
started (autostart file / systemd unit / on demand, plus `now: <unit>` when it currently runs
in a unit after a restart), what its own status command says, last commit, uncommitted files.
An own status of `"running": false` with a `"note"` (a copy holds the socket but does not
answer) is never shown as down: with a process found the app is `running` and OWN STATUS says
`no answer (<note>; old code, restart pending)` when the process started before its program
file last changed, else `busy or hung`. win10shell never starts an app because of its status.

- Processes are found by the program file they run (links resolved), never by a text search
  of command lines. A copy on another screen or with another HOME (some chat's test) is not
  counted as the app; it is shown as `+N test`.
- `DARK/LIGHT`: what the app's own `--status` says it shows (`theme`, `theme_which`,
  `theme_wanted`, `theme_pinned`) against the shell-wide file `~/.config/win10shell/theme.json`
  (`<apps>/notes/theme-mode.md`): `follows`, `file says …`, `wants light: …`, `pinned`,
  `always dark`, or `-` (it does not say). `--doctor` lists the apps that do not follow as a
  KNOWN line (not a failure while the rollout runs).
- Where the app has its own status command it is asked too (`OWN STATUS`). If the process
  list and the app's own answer disagree, the state is **`unknown`** with the reason: never a
  guess. `-` means the app has no status command (tray settings, Event Viewer window,
  Calculator, Settings). `answers` = a status command that says nothing about a process
  (Autoruns Tuner's list, the frame theme). Twin Commander answers only for a window in
  single-window mode; a window outside that mode shows as `unknown` with that reason.
- `status_kind = "json"` reads `"running": false` as down and takes the pid from `pid`,
  `daemon.pid` or `pids`, so every app's own JSON shape fits without code per app.
- A JSON answer with no `"running"` field and no pid is "up" only by default, not a claim: with no
  process found the process list decides (`stopped`, OWN STATUS `answers (its status gives no
  "running" field)`), not `unknown (process not found but own status says up)` (Phone Link before
  its 8af755b said nothing about a process when its daemon was down). An answer that says
  `"running": true` or names a pid while no process is found stays `unknown`.
- A theme app (`kind = "theme"`) is `selected` when xfconf's `/general/theme` is `theme` or one of
  its `theme_scaled` names (nfua-frames: `NFUA` = 200 %, `NFUA-100` / `-125` / `-150` / `-175` and
  `-225` .. `-300`, the names its `make_theme.py` can install; the sign-in step picks one per scale).
- Exit code 1 when a resident app is not `running`.

## Fixed unit names: `units.toml`, `--units` (2026-11-20, user: "Yes, tidy them")
Every shell resident runs as ONE user unit with a fixed name `nfua-<app>[-<part>]` (never a number) and a
plain description (no paths, no `[systemd-run]`, no old brand words); `units.toml` is the table, `units.py`
the one helper every restart goes through:
1. stop + `reset-failed` every OLD name of the unit the user manager has (its `old` globs; a glob ending
   in `-*` only matches a numbered leftover such as `win10explorer-1795119022`) and the fixed name;
2. for the app's main unit: wait until its processes are gone (SIGTERM to its own pids after 5 s);
3. programs the old unit started are still in its control group (KillMode=process keeps them: a copy dialog,
   `udevadm monitor`, `pactl subscribe`, a hidden settings helper), so the user manager keeps the unit loaded
   and the start would fail with "Unit NAME.service was already loaded" (nfua-explorer, 2026-11-27). They are
   moved, never killed, into a new transient scope `NAME-leftovers-<YYYYmmdd-HHMMSS>.scope` (description
   "Programs started from the old <app> (kept running)", collected once they end) through the user manager's
   `GetUnitProcesses` + `StartTransientUnit` (`PIDs`; `busctl --user`), and the restart prints
   `moved N programs … into <scope>, kept running: <pid> <name>, …`. When the manager refuses the move, the
   restart stops with a FAILED line that names them (nothing killed, nothing started). An app with a fixed
   `restart.unit` gets the same step;
4. `systemd-run --user --collect --quiet -p KillMode=process --unit=NAME --description=DESC -E … EXEC`
   with the session environment (from xfce4-session's /proc environ, no CLAUDE*), then `is-active` (an emptied
   unit the manager has not dropped yet: `reset-failed` and another try for up to 3 s).
`nfua-shell --restart APP` uses it for every app that has a unit in the table (also on-demand apps with a
resident part: settings, games, overlay, presets, sticky), `--restart UNIT` for a unit without an app
(`nfua-edge-grab`); apps without one keep their own path. `--units [--json]` = the table against the user
manager now (state, old names still loaded); the doctor lists old / numbered names as KNOWN until the
coordinator has moved each resident. Test: suite `shell:units` (stand-in systemctl / systemd-run only); the
leftovers step: suite `shell:restartleftovers` (`tests/test_restart_leftovers.py`: a private dbus-daemon with
no service folders on its own runtime folder, a stand-in user manager owning `org.freedesktop.systemd1` there,
the real `busctl --address=<it>`, real `sleep` processes as the leftovers; never the real user manager).

## Packaged installs and the real display (Wave B1, 2026-11-27)

- **Packaged apps** (the NFUA OS image: code in `/usr/lib/nfua/nfua-<app>`, commands in `/usr/bin`, login
  start files in `/etc/xdg/autostart`) are found as well as the `<apps>` folders, `~/.local/bin` and
  `~/.config/autostart`; those win when both exist (a dev checkout; a user's own start file, also one with
  `Hidden=true` that hides the system one, the XDG autostart rule). `apps.toml` paths `~/.local/bin/X` (status
  commands) fall back to `/usr/local/bin/X`, `/usr/bin/X`; a relative path whose folder is not under `<apps>`
  to `/usr/lib/nfua/<folder>`. The doctor's launcher, start-file and hotkey checks accept the packaged
  command. Only read. Tests point `$NFUA_SHELL_PACKAGED_ROOT`, `$NFUA_SHELL_SYSTEM_BIN` and
  `$XDG_CONFIG_DIRS` at stand-in folders (`tests/test_doctor_exec.py`). This PC has none of them: nothing changes here.
- **Packaged names that differ from this PC's** (M3 shell batch, 2026-11-28): apps.toml `packaged = { dir, launcher,
  commands, autostart }`, read only where this PC's own name is not there. snip: folder `/usr/lib/nfua/nfua-snip`,
  `~/.local/bin/snip` -> `/usr/bin/nfua-snip` (its `--status` / `--restart` are snip.py's). edge-grab: the doctor's
  launcher check wants `/usr/bin/nfua-edge-grab`, the unit `nfua-edge-grab` runs the packaged binary
  `/usr/lib/nfua/nfua-edge-grab/edge-grab` (never the `--start` wrapper), its start file is the package's
  `nfua-edge-grab.desktop`. The desktop row needs no key: `~/.local/bin/nfua-desktop` already falls back to
  `/usr/bin/nfua-desktop`. Test `shell:m3batch`: every row of the real apps.toml (status, restart, launcher, folder,
  process scripts, start files, units) resolves exactly as without the maps on this PC; the stand-in distro layout
  gives the packaged paths, the dev names win again once they exist.
- **The real desktop is not always on `:0`**: LightDM starts a session it opens from Switch user / Other user
  on `:1` or higher when `:0` is taken. `real_displays()` asks logind (`loginctl show-user` / `show-session`,
  read only): this user's local x11 sessions of class `user` with a display, the active one first, then `:0`
  (the old rule, kept as the fallback). A test display (`:100` and up) or a kept one (`keep_displays`, `:99`)
  never counts. `--restart`'s session environment, `--status`'s live copies, the doctor's real agents /
  real session services / leftovers follow it. Test: `tests/test_leftovers.py` (stand-in loginctl answers
  and processes).

## `--restart`

Each app is restarted by **its own documented path** (shown in brackets with where it is
written down), in the order of `order` in `apps.toml`: search service, Action Center
(notification server), taskbar (tray host), Explorer, desktop, start menu, clipboard, event
watcher, Photo Viewer, Snip, Task Manager.

- `how = "own"`: the app's command restarts it (`win10taskbar --restart`,
  `win10desktop --restart`, `win7startmenu.py --restart`, Search `install.py --restart`,
  `win10alttab --restart`, `win10taskmgr --restart --hidden`). The command gets
  the desktop session's environment, not this shell's.
- `how = "systemd-run"`: its quit command, wait until the process is gone (SIGTERM to exactly
  its pids after 5 s), then `systemd-run --user --collect -p KillMode=process --unit=<name>-<time>`
  with the environment of `xfce4-session` (read from `/proc/<pid>/environ`, no `CLAUDE*`
  variables): the rule in `CLAUDE.md`. Left out by exact name or exact prefix only
  (`CLAUDE*`, `MEMORY_PRESSURE_*`, systemd's per-unit names, `_`); the NVIDIA settings
  `__GL_*` / `__NV_*` stay (`tests/test_env.py` starts a real unit and checks). `KillMode=process` keeps programs the app started
  alive when the app is restarted again.
- A bare `--restart` leaves the **Explorer** out (it would close every folder window and any
  running copy); name it to restart it, and the desktop is then restarted after it, as the
  Explorer's README asks.
- An app whose restart path is not written down would get the `CLAUDE.md` rule and
  `--dry-run` would say so; at the moment every resident app documents its own.
- After each restart it waits for the process and asks the app's own status; a failure is
  printed and the exit code is 1. `--dry-run` prints every step and changes nothing.
- Claude itself is not in the list and is never restarted.

- An app whose restart entry has `busy_key` (Photo Viewer: `windows`, a number above 0) or
  `busy_keys` (Snip: `overlay_open`, `editor_open`, `countdown`; Clipboard: `visible`; any of them true) is left out
  of a bare `--restart` while its own status says so (a restart would close its windows or
  interrupt a snip); naming the app restarts it anyway.

## The move to NFUA OS (phase 1, since 2026-11-19)

- **Name**: `nfua-shell` is the new command name (the `nfua-shell` link in this folder; its
  `~/.local/bin` link is made at the switch). `win10shell` stays as an alias during the move:
  both run the same code, help uses the name it was called by. The refusal text
  (`another \`nfua-shell --test\` is running`) keeps its old wording while old retry loops grep it.
- **Folders**: `apps.toml` names each app's NEW folder (`nfua-<app>`; `snip`, `twincmd`,
  `autorunstuner` keep theirs). `legacy-names.txt` (this repo, deleted in phase 4) lists the old
  names: until the live switch renames the folders, the old folder is used when only it exists
  (`snapshot.folder_name()`), and old and new folder names are accepted wherever an app id is
  (`--test win10calc`, `--test nfua-calc`, `--test calc`).
- **`--brand-check [app…|--all] [--detail] [--json] [--tree PATH]`**: per repo (once per folder),
  the library's scan (`nfua_common.brand`: banned words such as win10 / windows / microsoft /
  segoe in tracked text and file names, known third-party asset hashes, personal details from the
  running machine and the user's untracked `brand-personal.txt` in `$XDG_CONFIG_HOME/nfua/shell/`) plus the slot manifest check
  (`<repo>/assets/slots.json`, `nfua_common.assets.check`), with counts and the top terms. One
  app named (or `--detail`): every hit with file:line. Exit 0 all clean, 1 hits, 2 when the library
  has no `nfua_common` (before 0.2.0; it says so). The library: `$NFUA_COMMON` / `$WIN10COMMON`,
  else the apps folder's `nfua-common` (`win10common` until the switch), imported from that folder
  only (Wave B1, 2026-11-27: it goes to the front of `sys.path` and a copy imported earlier from another
  folder is dropped; before, a library further up `sys.path` (PYTHONPATH, an installed package) was
  checked under the named folder's name). With no library folder at all and nothing named (a packaged
  system), the installed `nfua_common` found through `sys.path` (`python3-nfua-common` in dist-packages)
  is checked and named; a named folder that is missing is never replaced by another. With nfua_common 0.2.39+
  the header says once what became of the local rules file (`local rules: ~/... (loaded, N rule
  lines)` or `(absent: ...)`: fine, the tracked list alone) and lists bad rule lines the library
  skipped; neither changes the exit code. `--json`: every report carries `local_rules` and
  `rule_problems`; the run's brand step rows carry `local_rules` (the state).
- **Every `--test` run ends with the brand check of the tested apps' repos** (the `--tree`
  worktree for its app), one line per repo, **report only**: it never makes a run fail, and a
  broken or missing library is one line, not an error. `--json` carries it as `"brand"`.

## `--test`

**Waiting in line: `--wait [MIN]` (since 2026-11-19).** When the run's FIRST suite gets no slot, a
plain run is refused at once (the `another \`nfua-shell --test\` is running: …` text). With
`--wait MIN` it waits in line instead: it keeps its first-come ticket (renewed every 15 s), says
`WAIT     in line, N of at most MIN min: <why>` at once and every 5 min, `START    after N min in
line` when it gets the slot, and gives up after MIN minutes with the usual refusal text plus
`(gave up after N min in line: --wait MIN)`. `--wait` alone = 90 min. **A run whose stdin is not a
terminal (every chat's call) waits 90 min by itself**; a person at a terminal gets the refusal;
`--no-wait` always refuses. So chats call `nfua-shell --test APP --tree <apps>/APP-dev` once,
with no retry loop (run it in the background: it can take that long).

**Slot count and `--jobs N` (since 2026-11-18).** `test_slots = 6` at the top of `apps.toml` is the
number of suites of ALL runs (every chat's) at once; every run reads it, so a commit here changes it
for every chat (`$WIN10SHELL_TEST_SLOTS` still overrides it, and then sets the light count too).
`test_slots_light = 8`: slots 7 and 8 take only suites marked `light = true` (no X server, no Qt /
GTK, no build: win10shell's own unit tests, the taskbar's calendar parser); every other suite is
heavy. Hard caps in `nfua_shell.py`: heavy 6, all 8 (GUI suites start several processes each and
have 150 ms timing limits: never 12 at once). Before 2026-11-18: 3 slots, one suite per run at a time.
`--jobs N` (default = `test_slots`) lets ONE run fan its suites out over free slots: up to N of
them at once, each in its own slot, so every slot rule holds across all chats' runs (one suite per
conflict key, `shares = "explorer"` suites never beside Explorer / Desktop ones, first-come
tickets: one per waiting suite, `waiting-<pid>.<n>.json`). Inside the run: never two suites of one
app; its `exclusive = true` suites come after its other suites and each starts only when none of
the run's own suites runs, and nothing starts beside it (no retry loop needed). A suite refused
because another run tests its app waits (`WAIT`) while later apps go on; a refusal for room (all
slots busy, an exclusive run, older requests) holds every later suite of the run too, so nothing
jumps the queue. The left-behind guard, the real-bus check and the crash check still work per
suite tree (each suite's processes carry their own `W10SHELL_SUITE` mark). `--jobs 1` = the old
one-at-a-time order. The logs line names the jobs value and the slot counts (`jobs 6; test slots
6, 8 with light suites: apps.toml test_slots`); `--dry-run` prints them with the order the run
would start its suites in; `--list` shows `excl` / `light`. Ctrl-C stops every suite of the run.
After every run: **orphan check** (report only) — this user's Xvfb servers that belong to no
running test slot (no slot-holding run among their ancestors, no `W10SHELL_SUITE` mark of one;
kept displays left out); `nfua-shell --test --orphans` prints the same list alone. **Isolation notes**
(listed only, under the suite's line): what a suite's processes were seen sharing while it ran —
an X server below :100, a private bus with the real or no `XDG_RUNTIME_DIR`, a Qt / GTK program on
a display below :100, a Qt program on X without `QT_NO_XDG_DESKTOP_PORTAL=1`, a Qt / GTK program
with the real HOME or runtime folder, a TCP port below 32768 (fixed). Each process is read once,
on its second sighting (0.5 s samples), so very short-lived ones can be missed.

**Parallel runs (since 2026-11-16).** Slots are taken per suite (since 12:3x): a run holds a slot only while one of its suites runs, so a long run (the all-apps sweep) interleaves with other chats' runs; its first suite's refusal ends it with the usual text, later suites wait inside the run (`WAIT` line, retry every 15 s, NOT RUN after 3 h). A `--committed` / `--tree` export lives for the whole run, so every suite of it uses the same library copy. Up to `test_slots` suites at once
(`$WIN10SHELL_TEST_SLOTS` changes it), each in a slot of `~/.cache/nfua-shell/test-slots/`
(`slot-N.lock`: an flock plus the holder's pid, apps, start time). A new run is refused, with the
same text as before so waiting chats keep working (`another \`nfua-shell --test\` is running: <why>;
running: <app> (pid, since) …`), when all slots are busy, when a running run tests the same app
(conflict key = the app; the Explorer, the Desktop and every suite with `shares = "explorer"`
share one key), when it or a running suite is **exclusive** (`exclusive = true` on a suite in
`apps.toml`: wake-up, timing and memory measurements, the whole-shell test), or while a run of the code before the slots holds the old
`test.lock`. First come, first served (since 2026-11-16 16:0x): every refused request leaves a ticket (`test-slots/waiting-<id>.json`: a chat's retry loop, or the pid of a running run waiting for its next suite; renewed on each retry, ignored after 120 s without one or when its waiter is gone). A newer request does not take a slot that an older ticket waits for: never while an older exclusive request waits, an exclusive request waits for every older one, an ordinary one for older ones of the same app and for the slots older ones still need. The refusal names who goes first (`older requests go first: <what> (waiting since …)`). The decision is taken under a short gate lock (`test-slots/gate`). The logs line
says which runs were going at the start (`in parallel with: …`). Safe because every suite
brings its own screen, bus, HOME and runtime folder, and the left-behind guard and the
real-bus check attribute by each suite's own process tree. Demo:
`tools/slots-demo.py APP_A APP_B` samples every running run's tree every 2 s (2026-11-16:
234 samples, up to 3 runs on screen at once, no screen, bus, HOME or runtime folder shared).

Runs the suites each project's README names as safe (hidden screens, sandboxes), up to `--jobs`
of them at once within a run, each with a time limit (the whole process group is stopped at the limit). Output of each suite goes to
`~/.cache/nfua-shell/test-logs/<time>/<app>-<suite>.log`; the counts are read from the suites'
own summary lines (`parse_counts` knows all the styles in use). Per suite: PASS / FAIL /
TIMEOUT, passed and failed counts, seconds; then one line per app and one TOTAL. A suite is
PASS only if its exit code is 0 **and** it reports 0 failures (the Explorer's `regress.py`
always exits 0, so its `errors N` line counts).
A suite that is not ok also gets, right under its line, the path of its log and the lines of
its output that name the failed checks (at most 8; if no line looks like one, the last four
lines), and the paths are listed once more before TOTAL. `test-logs/last` is a link to the
newest run's folder.

- `--test` = every suite not marked slow; `--slow` adds the long ones; `--test taskbar
  notepad:all` picks apps or single suites; `--list` shows them with their time limits.
- **Explorer and Desktop share code.** Suites that use it (`explorer:*`, `desktop:*`,
  `search:explorer-ui`, `snip:desktop-apps`) are skipped, and listed as NOT RUN, when
  `win10explorer` or `win10desktop` has uncommitted changes (its chat may be editing) or one
  of their tests is running. `--force` overrides; `--committed` gets round the first reason.
  An app none of whose chosen suites ran gets its own summary line `NOT VERIFIED: 0 of N
  suites ran` (and is named in the TOTAL line): that is not a pass.
- **`--tree PATH`** (2026-11-16, for the "Live folders" rule): test the HEAD commit of a git
  worktree of the named app, e.g. `nfua-shell --test run --tree <apps>/win10run-dev`. It is
  `--committed` with that worktree as the app's source: its HEAD is exported (`git archive`, plus
  its ignored build files), uncommitted edits are left out, the live folder is not read for
  that app; the log names the commit and the worktree. A path that is not a worktree of one of
  the named apps is refused before any test slot is taken. A chat tests its dev commit this
  way, then fast-forwards the live folder.
- **`--committed`**: test the LAST COMMIT of each named app, not its working tree, so a commit
  can be checked while its chat already edits the next step. The suites run from a source tree
  in `~/.cache/nfua-shell/committed-<pid>/Claude` (removed afterwards): the named apps and
  the common library and every other project with uncommitted changes are `git archive HEAD`
  snapshots (the suites get the library snapshot through `WIN10COMMON`), the rest are links.
  Start files inside the snapshots (`*.service`, `*.desktop`) that name `<apps>/…` are
  rewritten to the tree, so a suite that installs them into its sandbox (the Explorer's
  fmproxy test and its D-Bus activation files) starts the snapshot's program. The run prints
  each project's commit. Limits: a suite that names `<apps>/<project>`
  by a fixed path (not relative to its own file, not through `WIN10COMMON`) still reaches the
  working tree there; a compiled app is tested from the snapshot's sources only if its suite
  builds them (ignored build folders over 20 MB, e.g. Task Manager's `build/`, are not copied).
- **The whole-shell test (`shell:shell`) never depends on a working tree**: it always runs
  dirty projects from commit snapshots (below) and prints which, so it runs while chats edit
  and while their own tests run (own screen, bus, HOME and source tree).
  `--live-tree` switches that off (working trees; skipped again while Explorer or Desktop is
  dirty).
- Left out on purpose: Notepad's NTFS part (`--no-ntfs`: it writes to a real drive), the
  Explorer's `ntfs_readonly_test.py` (sudo loop mount), Photo Viewer / Paint benchmarks.
- A suite that leaves an Xvfb behind is reported (pid); nothing of other chats is killed.

## Release gate and licence records (phase 4b, 2026-11-19)
Licensing (user, final): all NFUA art = `CC0-1.0`, all NFUA code = `Unlicense`, one Copyright line (the user's handle, `licences.COPYRIGHT`);
third-party files keep their own licence and notice (`notes/briefs/nfua-licensing-draft.md`). Code: `licences.py`,
test: suite `shell:licences`.
- **`--brand-check [APP…|--all] --release`**: the brand check plus, per repo, the library's icon gate
  (`assets.release_check` over `assets/slots.json`, nfua_common 0.2.10+: origin microsoft / unknown, no
  source, source not found, known third-party hash) and the licence classes of every tracked file. FAILS
  (exit 1) on any of them, on a file with no known licence, and on a repo without the Unlicense as its root
  `LICENSE`. A library without the gate is one problem per repo with icons. Without `--release`: report only, as before.
- **`--copyright APP [--tree WT] [--write PATH]`**: the app's DEP-5 `debian/copyright`. Dry print by default;
  `--write` writes it (replaces only an existing DEP-5 file). Unknown files go to stderr and give exit 1.
- How files are classed (first fit): **third-party** = under a folder (not the root) with its own
  LICENSE / LICENCE / COPYING or a SOURCE.txt with a `Licence:` line (e.g. `nfua_common/data/fluent`, MIT,
  Microsoft's notice kept); **unknown** = a font or a `vendor/` / `third_party/` file without one, or a
  picture that is neither under `assets/` (or icons / logo / artwork / branding folders) nor a slots.json
  `current` (fixtures copied from screenshots look like this); **NFUA art** = those pictures (CC0-1.0;
  a Comment names each set's PROVENANCE.md, found or not, in the source roots); **NFUA code** = the rest (Unlicense).

## Exported trees, shipped counts, LICENSE (M3 wave 0b, 2026-11-27)
The ISO pipeline exports each pinned repo with `git archive` to `build/src/<repo>` (no `.git`). The release
checks work on such a tree as on a worktree:

    nfua-shell --copyright APP --tree build/src/<repo> [--json] [--write PATH]
    nfua-shell --brand-check --tree build/src/<a> [--tree build/src/<b> …] [--shipped] [--release] [--json]

- **The file list** (`licences.repo_files`): a git work tree's tracked files when PATH is the TOP folder of a
  work tree; anything else (an export, also one lying inside another repo's folder, where git would answer for
  that other repo) = every file of the folder (`.git`, `__pycache__`, `*.pyc` left out). The brand scan uses
  the same list (`brand.scan_paths`), so an export and its repo give the same counts.
- **Which app an exported tree is**: the app whose folder name it carries (a trailing `-dev` dropped:
  `build/src/nfua-taskbar`); with one app named and one tree, that app whatever the folder is called. A git
  worktree must still be one of the named apps' repos. With trees and no app named, only those repos are
  checked (before: every repo, the tree replacing one).
- **`--shipped`**: brand hits of the files the PACKAGE would carry only (`licences.shipped`: no `tests/`,
  `test/`, `docs/`, `shots/`, `design/`, `scratch/`, `packaging*/` or `*-dev/` folder at any depth, no `*.md`,
  byte code, patch leftovers, root `.gitignore` / `.gitattributes` / `LICENSE`; plus the app's own apps.toml
  `not_shipped` list). Personal details are always counted over every file (gate A: hard 0). With `--release`
  the licence classes are taken over the shipped files too (the root LICENSE still read). Gate A's per-repo
  budget (decision Q2: may only go down) compares against `shipped.brand`.
- **LICENSE**: every row says whether the repo has the Unlicense as its root `LICENSE` (text: a `LICENSE
  ok|missing|<id>` column and one `LICENSE: N of M repos …; missing in K: …` line). `--release` fails a repo
  without it, as before; the doctor lists them (below).
- **JSON** (`--brand-check --json`, a list, one row per repo): `repo`, `path`, `exported` (no git), `scope`
  (`shipped` | `tracked`), `files` / `brand` / `counts` (of the scope), `all` and `shipped` (each `{files,
  brand, counts}`, always both), `personal`, `personal_counts`, `licence_file` (`{present, file, spdx,
  unlicense}`), `slots`, `report` (the library's report of the scope: every hit with file:line), and with
  `--release` `release` (the problems, [] = pass). No library: `{"error": "…"}`, exit 2.
  `--copyright --json`: `{app, repo, path, exported, upstream_name, root_licence, licence_file, counts {files,
  code, art, third_party_folders, unknown}, unknown [{file, why}], third_party [{folder, spdx, copyright}],
  text (the DEP-5 file), written}`; exit 1 when a file has no known licence.
- **SOURCE.txt holders** (M3 shell batch): a third-party folder's `SOURCE.txt` fills its stanza's `Copyright:` from
  its own `Copyright …` line (the text before a `: what it covers` remark, one holder per line at `;`), also over
  the notice of a licence file next to it (a GPL `COPYING` names the licence's authors, not the work's); a
  folder with only a licence file keeps that file's notice. `Comment:` is the note's first other line.
- **Derived shipped files** (M3 shell batch): apps.toml `licence = { derived = { "<shipped glob>" = "<repo glob>" } }`
  names files the package MAKES at stage time (nfua-backgrounds: `usr/share/backgrounds/nfua/*.jpg` from
  `artwork/*.png`). `--copyright` lists each in the stanza of its sources' licence (CC0 art stanza, a third-party
  folder's, or code = `Files: *`); a glob with no source file, or sources of different / unknown licences, is an
  UNKNOWN line (exit 1). `--json` adds `derived [{path, from, licence}]` and `counts.derived`.
- Upstream-Name of the DEP-5 file is the app's folder name from apps.toml (was: the tree's folder name with
  `-dev` dropped; the same for every real tree).
Test: suite `shell:releasetree` (throwaway repos, real `git archive` exports, one inside another repo).
**not_shipped lists** (M3 shell batch): startmenu `tools/ bin/ install.py audit.py CREDITS.txt win7startmenu.py`,
taskbar `backup/ tools_make_*.py install.py`, frames `xfwm4-patch/ install.py`, backgrounds `install.py` (each the
app's install.py stage skips); `shell:m3batch` stages startmenu, taskbar and frames (`nfua_common.testing.stage`,
fresh folders) and checks that `licences.shipped` with the list is exactly the staged code folder (LICENSE aside).

## Packages: nfua-shell and nfua-shell-dev (M3 wave 0b)
`install.py --system --destdir DIR` (contract K1, the library's `installer.Stage`; writes only under DIR, no
root, no HOME) stages package **nfua-shell**: `/usr/lib/nfua/nfua-shell/` with `nfua_shell.py`, `snapshot.py`,
`units.py`, `licences.py`, `apps.toml`, `units.toml` (`install.py SHELL_FILES` = what apps.toml `not_shipped`
leaves) and the wrapper `/usr/bin/nfua-shell`: `--status`, `--restart`, `--doctor`, `--units`, `--copyright`,
`--brand-check`. `--package nfua-shell-dev` stages the **test harness** into the same folder: `tests/`,
`tools/` (`tools/test-sudo` shim + allow list, scale audit, slots demo), `profiles.py`, `legacy-names.txt`.
nfua-shell-dev is a developer package, never on the ISO (it carries `tests/`, which the library's stage lint
and gate B refuse: that is its one lint problem). Metadata: `packaging/package.toml` (nfua-shell) and
`packaging-dev/package.toml` (nfua-shell-dev; a second folder because K2's `packaging/` holds one
package.toml). In neither: README, LICENSE, packaging, install.py, the old-name link `win10shell.py`, the
folder's `nfua-shell` link. Without the harness `nfua-shell --test` says so (exit 2), `--profile` too, and the
doctor's root-call check of tests is SKIPPED. There is no user install (plain `install.py` / `--undo`: exit 2;
the dev PC's `~/.local/bin/nfua-shell` is a link the coordinator makes); `install.py --status` prints JSON.
Test: suite `shell:package` (`nfua_common.testing.stage`: fresh DESTDIR + HOME, the real /usr, /etc and home
install folders unchanged; the staged command run on an exported tree; K2 validator).

## `--test --profile` (hardware profiles, 2026-11-19, report only)
`nfua-shell --test APP [--tree WT] --profile vm|laptop|small|intel|amd|all` runs the app's suites once
per variant (`small` = 1366x768 and 1280x800; `all` = every profile one after the other, each under the
usual test slots), then prints a PROFILE REPORT per app:suite and variant. Report only: it never changes
a suite's verdict, and the run exits 0 (2 when a variant could not get a slot). Without `--profile`
nothing changes. Code: `profiles.py`; test: suite `shell:profiles`.

Each suite of a variant gets (contract for the library and test helpers):
- `NFUA_SYSROOT`: a fake /sys + /proc of that machine (cpuinfo, topology incl. Intel P / E cores and
  SMT siblings, meminfo, DMI, battery + lid + backlight on laptops, hwmon on bare metal, `hypervisor`
  flag on the VM; `PROFILE` file = the facts as JSON). Apps that do not read it yet ignore it.
- `PATH` = sudo shim + a stand-in folder linking every program of the caller's PATH except the tools
  that machine lacks (`NFUA_TEST_NO_TOOLS`; vm: nvidia-smi, nvidia-settings, ddcutil, smartctl,
  sensors, mangohud, nvme, hddtemp). `NFUA_TEST_TOOLS` names the folder.
- small: `NFUA_TEST_SCREEN=WxH`, `NFUA_TEST_SCALE=1`, `QT_SCREEN_SCALE_FACTORS=1`, `GDK_SCALE=1`, and
  an `Xvfb` wrapper in the tool folder (any `-screen N WxHxD` becomes the profile size).
- `NFUA_TEST_GEOMETRY_LOG`: where a Qt hook may write JSON lines of widgets outside their window.

Generic checks: a Python traceback in the suite's output; on every Xvfb in the suite's process tree,
`xwininfo -root -tree` once a second: a viewable window bigger than the screen or reaching outside it.
The variant folders live in `/tmp/win10shell-profile-<pid>-*` (outside HOME: some suites drop PATH
folders under the real home) and are removed at the end. A link of the tool folder passed to sudo is
judged by its target by the sudo shim.
**Limit**: `nfua_common.testing.hidden` builds its own PATH and Xvfb size, so until it reads
`NFUA_TEST_SCREEN` / `NFUA_TEST_TOOLS` its suites keep 3840x2160 at 2x and see the real tools; the
report says "NOT the profile's WxH" for those. Child-widget clipping needs the library's hook.

## `--doctor`

**Installed mode (Wave B1, 2026-11-27).** `--doctor --installed` (automatic when the shell itself runs from
`/usr/lib/nfua`) is for a PC with the apps installed as packages: the checks that only make sense on a
development PC are skipped and listed as `SKIPPED` (JSON: `"skipped": true`, `ok`), every other check runs as
always. Skipped (`DEV_ONLY_CHECKS`): the hotkey replay script `apply-hotkeys.sh`, `check-patches`, every repo
clean, every script under `tests/` wired, `w10_count` adoption, the code scans (`xdotool key` / `type`, kill
by name, QFileDialog) and the kill-by-name guard in `~/.local/bin`. The library check then asks no git
questions (commit `installed`) and, with no library folder under `<apps>`, imports the package a plain
`python3` finds. The summary line says how many were skipped. Test: `tests/test_doctor_exec.py` (every system
reader a stand-in; the dev-only checks must not even run).

**Session profile (2026-11-27).** The doctor reads `nfua-startup --profile status --json` (read-only,
run with no display: `DISPLAY` / `WAYLAND_DISPLAY` dropped, `QT_QPA_PLATFORM=offscreen`; `$NFUA_SHELL_STARTUP`
names a stand-in for tests) and, for a profile that turns items off (Low-RAM, Headless server),
`nfua-startup --profile show NAME --json` (items with `"profile": false`). An app's `startup_items` in
`apps.toml` say which nfua-startup item starts which of its autostart files and process roles; a start
file that item hides, an app whose `main` item is off and is `stopped`, or a part whose item is off
(Search's `flyout`, Snip's `print watcher`) is shown under the check as `(off by profile Low-RAM: ...)`,
not as a PROBLEM. Anything else not running is still a problem. `full`, `custom`, no nfua-startup or an
unreadable answer = today's rules (a failed `show` says so in the note). Test: `tests/test_doctor_profile.py`
(suite `shell:doctorprofile`, stand-in nfua-startup / xfconf-query / status commands; it also checks
`startup_items` against nfua-startup's catalog and profile lists).

Check "Settings' keyboard-shortcut overlay": when `~/.config/win10settings/hotkeys.json` exists (the
user's own shortcut changes, replayed at the end of `apply-hotkeys.sh`), runs the read-only
`win10settings --apply-hotkeys --check` and reports each command that is missing from the live
`xfce4-keyboard-shortcuts` channel, differs there, or names a program that does not exist. No file = OK.

Check "root-owned helper copies match their source": for each app in `HELPER_COPIES` whose helper is
installed (today: `/usr/local/libexec/nfua-accounts/nfua-accounts-helper`; until wave 0b only the
helper's pre-rename path was looked at, so the renamed helper was never compared), runs its `install.py --status` and reports a copy older than its
source (the user reruns `install.py --helper`; never reinstalled from here). Under the distro layout
(packaged helpers in `/usr/libexec/nfua`, owned by dpkg) nothing is compared.

Check "library layout" (M3 wave 0b, **report only**, never a problem): which `nfua_common` the apps import (a
checkout under `<apps>`, or `python3-nfua-common` in dist-packages), its helper layout
(`nfua_common.paths.helper_layout()`, 0.2.42+: distro = `/usr/libexec/nfua/<name>`, development PC =
`/usr/local/libexec/nfua-<app>/<name>`; an older library: said so), what a plain `python3 -I` finds, and how
many files the two helper places hold. Both on one PC (an installed library beside the checkout, packaged
helpers on a dev PC, old `/usr/local` folders on the distro) goes into the note. One `python3 -I` probe per
library, read only. Test: suite `shell:doctorlayout`.

Check "release: every repo has the Unlicense as its root LICENSE" (gate A, decision Q2; dev PC only): once per
repo folder; `distro = false` repos (apps.toml: personal tools of this PC, e.g. window-memory) are named in the
note, not counted. KNOWN (listed, not failing) while the M3 licence sweep runs: gate A in nfua-iso is the hard
stop for a pinned repo.

Checks of System Properties' sign-in importer (only when `~/.local/bin/win10sysprop-signin` exists):
`win10sysprop-signin --check` (read-only, names only) has no error; and, as information (KNOWN, not
counted), whether `~/.xsessionrc` imports it and which names it skips.

Check "no leftovers of tests": orphaned (parent pid 1 or the user manager) processes older than
30 min: `ssh-agent` other than the real session's (SSH_AGENT_PID seen by xfwm4 / xfsettingsd on
:0, and the main pid of `ssh-agent.service`); `Xvfb` except on a kept display (`keep_displays` below);
`lightdm --test-mode` (the greeter suite); `dbus-daemon` / `xfconfd` whose DISPLAY is not `:0` or whose runtime folder is not
`/run/user/<uid>`. Not judged while a `--test` holds the lock. Lists pids, never kills.

Sixteen checks, each OK / PROBLEM / UNKNOWN (could not be checked); exit code 1 unless all OK:
hotkeys in `xfce-move/bin/apply-hotkeys.sh` point at existing programs; the live Xfce hotkeys
do too; a key an app names in `apps.toml` (`hotkeys`, e.g. Win+R for the Run box) starts that
app's launcher in both; default apps in `mimeapps.list` resolve to launchers whose program exists; every
resident app's autostart file / unit is in the Autoruns Tuner catalog (a file counts under its new
or old app name, `name_variants()` over the folder rows of `legacy-names.txt`, as the catalog itself
matches: `edge-grab.desktop` = the catalog's `nfua-edge-grab.desktop`); login start files and
`~/.local/bin` launchers of every app exist (the programs an `Exec=` line needs: shlex words, `env`
options and `VAR=value` skipped, `$HOME` / `${HOME}` / `~` expanded, `sh -c TEXT` followed into the
first command of TEXT past `exec` / `command`; `tests/test_doctor_exec.py`); every resident app is running (and agrees with
its own status); every status command answers valid JSON in under a second; no failed user
units; `check-patches` clean; every git repo in `<apps>` clean; every script under a
project's `tests/` (tracked, any depth, ending in `.py` / `.sh` or executable; since 2026-11-15
no longer only `*_test.*` / `test_*.py`, which let `xfce_session.sh` go unswept) is run or used
by a suite in `apps.toml`: named in its command or in a script reached from it, by file name,
by a pattern such as `test_*.py`, by a name built from a variable (`tests/${t}_inner.py`), or
as a Python module (`import drive`), or by its bare name as an argument in a suite's command
(`tests/gui.sh stress_process` runs `tests/stress_process.py`); or it is listed with a reason under `[[app.not_run]]`
(`file` = name or path under `tests/`, `why`), or its own first 10 lines say so: a line that
starts (after `#`, `//` or `"""` and at most three words) with "Not run" or "Not a test", e.g.
`"""Not run by \`nfua-shell --test\`: a benchmark` or `# Benchmark, not a test`. Either way the
scripts that file uses are covered with it.
So neither a new suite nor a forgotten one goes unnoticed; no
tracked Python or shell file of a project CALLS `xdotool key` / `xdotool type` (rule in
`CLAUDE.md`; comments, docstrings and bare mentions do not count, `keydown` / `keyup` and
mouse commands are not meant; a helper that wraps the call is reported at the helper's line;
a helper defined in the file that looks at the command word itself, `if a[0] == "key":`, sends
keys another way (`win10common.testing.keys`) and is not counted). Strict since 2026-11-15.
Kill by name (rule in `CLAUDE.md` since a test probe's kill by name ended the real session on
2026-11-15): no tracked Python or shell file of ANY git repo in `<apps>` calls `pkill` or
`killall`, as a shell command line (also inside a trap or a command string) or as a command
list / string in Python; comments, docstrings and a hint inside a message do not count. Each
hit is listed as `repo/file:line`. A reviewed exception carries the marker comment
`# kill-by-name: reviewed <why>` on the same line or the line above and is shown as a "listed
exception", not counted. The next check is the guard: `pkill` and `killall` in PATH must both
be `~/.local/bin/pkill` (executable, first in PATH), and it must refuse `^xfce4-session` with
exit 3 when asked the way a Claude session asks (the real program replaced by `true`, HOME by
an empty folder, so nothing is killed and nothing is logged).
A check can be made "known" (listed, not failing) with `known="reason"` in `doctor_checks`.
The library check: every app imports `<apps>/win10common` from its live folder, so (a) an
uncommitted change to its package files is a PROBLEM of its own, (b) every module of the
package must import in a fresh `python3` (offscreen, no screen; a module whose toolkit binding
is missing, or a script that exits on import outside its test setting, is skipped and named),
in under 3 s, and (c) the line says which version and commit the apps would get now.
The last check is the idle cost: for every running resident app, the voluntary context
switches of its main process (`/proc/<pid>/status`; all threads too) over 10 s. An app whose
own status says something is open (`visible`, `open`, `shown`, `windows`, `overlay_open`,
`editor_open`, `countdown`, `editing`, `menu_open`, `jobs`) is shown but not judged; the others
are listed above 5 wake-ups in 10 s. The apps are asked for their status before and after the
window, never during it. Keyboard and mouse use wakes every program on the screen (a run
during use showed about 90 for every app), so a window counts only if the user touched nothing
during it (idle time from the X screen saver extension, one read-only question); up to three
windows are tried, the smallest count per app is kept, and the result says whether a quiet
window was found. Otherwise it reads `/proc` only (no signals, no ptrace); the doctor takes 12
to 35 s longer. X events are not the app's own
work (every change of the active window or stacking order wakes every Qt program), so the
judged number is the main thread's wake-ups minus X events: for a Qt app the wake-ups of its
`QXcbEventQueue` thread in the same window. An app that reads X input on its main thread (no such
thread, and the X client library is in its `/proc/<pid>/maps`: a single-threaded C daemon like
edge-grab, a GTK program; unreadable maps count as yes) cannot be corrected that way and every
pointer move may wake it: it is judged only in a window with no keyboard or mouse use (the X
server's idle time, read after the window's last reading, is at least the window's length), and
shown as "not judged (user active)" when every window tried had input ("user input could not be
read" without the screen saver extension) instead of as a problem. An app with `x_events = "windows"` in `apps.toml`
(the GTK taskbar: libwnck re-reads several properties per change, about 5 wake-ups each) is
judged only in a window in which no window property changed, and shown as "event-driven, not
judged" otherwise. The changes are counted by a passive listener (`XWatch`: PropertyChangeMask
on the root window and the windows of the client list; nothing is sent). Raw and judged
numbers are both printed. KNOWN (listed, not failing) until the library's socket server stops polling (0.1.8).

Counts: a suite's summary line is read in several styles (`N passed, M failed`, `N checks, M
failed`, `N checks, errors M ->`, …); without one, its `PASS …` / `FAIL …` lines are counted.
A suite that prints failures only and no total (`errors 0 -> ALL OK`) shows `? passed`.

**No root for tests (since 2026-11-16, after a suite's install test removed real root files).**
Every suite runs with `tools/test-sudo/sudo` first on PATH and `W10_TEST_NO_ROOT=1`,
`W10_TEST_ROOT=<profiles>`, `W10_TEST_ROOT_LOG`, `W10_TEST_SUDO_SHIM` in its environment. The shim
passes only READ-ONLY calls of the suite's `root` profile (`apps.toml`: `root = "read"`, the only profile since the user retired tmpfs / gdb / taskmgr on 2026-11-16;
rules in `tools/test-sudo/allow.py`; default: nothing; CLAUDE.md: tests never use real sudo to
change anything: no mount, kill, chown, debugger attach or program run as root) to `/usr/bin/sudo -n`
and refuses everything else (exit 1, a line on stderr, a record). Every call goes to the suite's
`<app>-<suite>.root.log` (created for every suite, empty = no root call). A refused call prints
`WARN the suite asked for root (refused, makes it not ok)`, unless it matches the suite's
`root_refused_ok` patterns (a case a suite skips without root; none use it today): those are
counted on the suite line ("refused as expected"). A program calling `/usr/bin/sudo` by
its full path is not caught by PATH: installers refuse when `W10_TEST_NO_ROOT=1`. Inside the
library's hidden / offscreen harnesses the shim and the variables are kept by the library. The
doctor reads this boot's sudo records (`sudo -n journalctl -b _COMM=sudo`, read-only) and lists
every non-allow-listed command run from a test folder (commit export, a project's `tests/`,
`/tmp/w10-run-*`, a test HOME); known incidents (`KNOWN_ROOT_INCIDENTS`) are listed, not counted.

**Clean output.** A suite is also not ok, whatever its counts, when its command exits non-zero,
when its output has a traceback / `Segmentation fault` / `Fatal Python error` at the start of a
line or `(core dumped)` (quoted ones inside a check's text do not count), or when it printed no
summary line of any known style (it may have stopped part-way). Each reason prints as a `WARN`
line. A suite that only prints PASS / FAIL lines is marked `summary = "pass-lines"` in `apps.toml`.

**Crashes.** After each suite, `--test` reads the user journal for core dumps (systemd-coredump)
made during it: a process seen in the suite's tree, or one that ran in the suite's folder, that
died by a signal prints `WARN a process of the suite crashed: SIGSEGV <command line> (pid, time)`
and makes the suite not ok even when its checks passed. Crashes made on purpose are left out:
the names in `DELIBERATE_CRASH` (Event Viewer crash dummy, the lock screen's `authproto_crash`)
and a suite's own `expected_crashes = ["regex"]`. The doctor's check "no test process crashed
today" lists the day's core dumps of test processes by project (from the crashed process's
folder: `<apps>/<project>[-dev]` or a commit export). A process another chat runs by hand in
the same project folder during the suite counts too (folder match).

**Left behind.** Before and after each suite `--test` lists this user's processes. A process the
suite started that is still alive 5 s after the suite ended and detached from it (its parent is
pid 1, the user manager, or another process older than the suite) shows as a line under the
suite. Names in `LEFT_KNOWN` (ssh-agent, gpg-agent, Xvfb, Xephyr, dbus-daemon, xfce4-session,
xfwm4, xfconfd) print as `WARN left behind` and make the suite not ok; other names are listed
only if their parent is pid 1 or the user manager. Only the suite's own processes count: seen
in its process tree (polled every 0.5 s) or carrying its mark `W10SHELL_SUITE` (set in the
suite's environment, inherited by everything it starts); what other chats' tests start meanwhile
is not the suite's. Nothing is killed. A service of the user's REAL
session (started by the user manager, real runtime folder and bus, display `:0`) is never a
leftover, even when it appeared during the suite. Instead `--test` reads the user journal of the
real session bus (`dbus-daemon --session --address=systemd:`) for the suite's time and reports
`WARN the suite reached the REAL session bus: <comm> pid N activated <service>` when the
requesting process was seen in the suite's tree (not ok); a requester that is merely new during
the suite is listed only (it may be another chat's test). Services of a
test's private bus get up to 30 s to exit by themselves. Since 2026-11-16 (120
orphaned `ssh-agent -s` from throwaway xfce4-sessions).

Doctor rule **qfiledialog-direct** (2026-11-20, warning, listed as KNOWN): every shell app's `*.py` outside
`tests/`, comments stripped (tokenize), flags `QFileDialog.get…(` and `QFileDialog(` with file:line; exempt:
`nfua_common/qt/filedialog.py`, the nfua-filedialog and mpv-tester folders, and lines marked
`# filedialog: exempt (reason)`. Hint: use `nfua_common.qt.filedialog.open / save / folder`. Test: `shell:qfiledialog`.

Doctor rule **no `sudo -n` for a change** (M-49, Wave B2, 2026-11-27, a PROBLEM for every hit): a fresh install has
password sudo (no NOPASSWD), so a GUI action that runs `sudo -n` fails at once. Every tracked Python, shell and
C / C++ file of every app folder is scanned for a command that runs `sudo -n` / `--non-interactive`: a Python
command list or call (`["sudo", "-n", …]`, `[sudo, "-n", …]`, `[self.sudo, "-n", …]`), a command string that starts
a command with it, a shell command line, a C++ `"sudo"` literal followed by `"-n"` and its arguments (QStringList
or `<<`). Comments, docstrings, `echo` lines, messages ("run it as root: sudo -n …", also implicitly joined
strings) and UI text do not count. Allowed: read-only probes (`smartctl`, `dmidecode`, `journalctl`, `cat`,
`lsblk`, … and `systemctl status / show / is-* / list-*`, `localectl status`, `timedatectl status`, `ufw status`),
which may keep `sudo -n` and say "not available"; files under `tests/` (and `tools/test-sudo/`), installers
(`install*`, `setup.py`, `build.sh`, `stage.sh`), root helpers (`*helper*`, `libexec/`) and the live image of
nfua-iso (`config/`: its live user has password-less sudo). A program or verb from a variable counts (it cannot be
told read-only), unless the line or the one above carries `# sudo: read-only <why>` (`// sudo: …` in C++) or it is
in `SUDO_LISTED` (the Settings' smartctl health read): a listed exception. A change goes through polkit instead
(systemd1 / timedate1 / the app's own `io.github.nfuaos.*` helper over D-Bus, or `pkexec`). Plain `sudo` (it asks
on a terminal: installers, the coordinator's tools) is not this check. Dev-only (`--installed` skips it).
Test: `shell:sudoscan` (`tests/test_sudo_scan.py`, a stand-in repo). At commit time the live repos had 6 hits, all
items of this wave: programs `uninstall.py` (G10), search `launch.py` (G4), startup `engine.py` x2 (G16), taskmgr
`actions.cpp` + `tab_misc.cpp` (G6).

Doctor check **Qt test files end with testing.qt_exit / qt.leave** (M3 shell batch, 2026-11-28; report only = KNOWN,
dev-only): a tracked `*.py` under any app's `tests/` that imports Qt itself (PyQt5 / PyQt6 / PySide2 / PySide6 or
`nfua_common.qt`) and whose LAST statement is `sys.exit(…)` (also inside a closing `if __name__ == "__main__":`),
with no `qt_exit(`, `leave.leave(` / `leave.shutdown(`, `qt.leave` or `os._exit(` anywhere in the file. PyQt's own
teardown at exit then segfaults some of the time (resmon `fit_test.py`, exit 139, 2026-11-27). One line per repo
with `file:line`; the fix in the test is `testing.qt_exit(t)`. 152 files in the live repos at commit time.

## Whole-shell test: `tests/shell.sh`

Not to be confused with the sweep: **`nfua-shell --test` with no app runs every app's suites**;
`nfua-shell --test shell` runs only win10shell's own six suites (this one among them) and says so
in a last line.

    tests/shell.sh                 every section (about 25 s; also `nfua-shell --test shell:shell`)
    tests/shell.sh search snip     only some sections
    KEEP=1 tests/shell.sh          keep the work folder
    BREAK=mime,theme,events tests/shell.sh   self-check: breaks those joins, the test must FAIL

**Commit snapshots.** The apps run from `<work folder>/src`, which looks like `<apps>`: a
project with uncommitted changes is there as a snapshot of its last commit (`snapshot.py`:
`git archive HEAD` + the files git ignores, up to 20 MB; never `__pycache__`, never new
uncommitted files), every other entry is a link. The sandbox's `<apps>`, its launchers in
`~/.local/bin`, its `.desktop` files, D-Bus services and `WIN10COMMON` all point there. The
first lines of the run say which projects ran from a snapshot and at which commit
(`from a snapshot: win10desktop at commit 98af9be (8 uncommitted changes left out)`);
`nfua-shell --test shell` repeats them under the result. A check fails if any sandbox program
was seen running a file of the working tree of such a project. Only `git status`, `rev-parse`,
`ls-files` and `archive` are used on the real repos (`GIT_OPTIONAL_LOCKS=0`): no stash, no
worktree, not even an index refresh. A compiled app (Task Manager) is used as installed.
`WIN10SHELL_LIVE_TREE=1 tests/shell.sh` = working trees.

One private hidden X screen (3840x2160, 192 dpi), a private session D-Bus, a throwaway HOME in
`~/.cache/w10sh-XXXX` with copies of the Xfce window settings, `mimeapps.list` and launchers,
xfwm4 with the real frame theme. Since 2026-11-15 the session itself comes from the shared
harness (`win10common` `w10_hidden --work … --dpi 192 --keep --timeout 900`, the test's own
variables passed with `--env`): screen, bus with its private runtime folder, an environment
built from nothing, the power stand-ins, `pkill` / `killall` that reach only the session, the
block on the desktop portal and the keyring (a check of its own), the time limit
(`SHELL_TEST_TIMEOUT`, a check of its own) and the sweep of leftovers. The real fonts, icons
and themes are no longer linked into the sandbox HOME; the harness makes them readable from
outside it. `tests/shell.sh` prepares the HOME and the source tree and checks the real system
afterwards; `BREAK=mime,theme,events` still must make it fail.
The **real programs** from `<apps>` run there together; each gets the private paths its own
tests use (`WIN10AC_*`, `WIN10SEARCH_*` with `WIN10SEARCH_FENCE`, `WIN10EXPLORER_SERVER`,
`WIN10EXPLORER_FENCE`, `TWINCMD_INSTANCE`, `TWINCMD_HOOK_ROOT`, `WIN10DESKTOP_FENCE`,
`WIN10TASKMGR_INSTANCE`, `WIN7MENU_DRYRUN`, `SNIP_DIR`, …; the Action Center's tiles are
stubs, so no Home Assistant, brightness or volume is touched).
**No power action can run**: stand-ins for `xfce4-session-logout`, `shutdown`, `poweroff`,
`reboot`, `halt`, `pm-*`, the restart-to-another-system command and `shutdown-countdown` are first on the PATH and only
write a log line (`systemctl` / `loginctl` pass through except their power and terminate
verbs), and `WIN10TASKBAR_POWER_DRYRUN`, `REBOOT_TO_DRYRUN=1`, `SHUTDOWN_DRYRUN=1` are set; the
test fails if that log has a line. Input is
mouse only (`xdotool mousemove` / `click` on the private screen): **no keys are sent**.

Every check prints `PASS` / `FAIL` and what was seen. Sections (`tests/shell_inner.py`):

| Section | Join checked |
|---|---|
| `notify` | `notify-send` → Action Center owns `org.freedesktop.Notifications`, stores it, shows the pop-up → the taskbar's button shows the unread count |
| `tray` | a StatusNotifier item registers with the taskbar's watcher, gets a place on the bar, leaves when its program exits |
| `windows` | a Notepad window and the Task Manager window get a taskbar button; it goes when they close / hide |
| `clipboard` | a copy by another X program lands in the history; the text survives that program; `SetText` over D-Bus reaches other programs; the clipboard's tray icon is in the taskbar tray |
| `search` | searchd (fenced) answers; a click on the flyout's result opens a text file in Notepad, a picture in the Photo Viewer, a folder in the Explorer (through `xdg-open` and `mimeapps.list`) |
| `explorer` | `FileManager1.ShowItems` starts fmproxy by D-Bus activation, opens the folder in the Explorer **and selects the file** (read from the Explorer's `--status`); a file copied / cut in the Explorer pastes / moves in Twin Commander and the other way round, through the X clipboard, by both apps' own fenced `--copy` / `--cut` / `--paste` commands (same code as Ctrl+C / X / V); both refuse a path outside the sandbox first |
| `desktop` | double-click on the desktop's This PC icon opens This PC in the Explorer |
| `start` | a click on the taskbar's Start button opens the start menu; the button shows pressed; a second click closes it |
| `snip` | the snip command reaches the resident Snip, a middle click saves the whole screen (3840x2160) into the sandbox folder, and the picture lands in the clipboard history |
| `events` | a Critical journal line and a deliberately crashed dummy program (found by its pid) show up in the watcher's state file (`watcher-state.json`, recent list); its alert icon appears in the taskbar tray; its notification arrives in the Action Center |
| `frames` | the private xfwm4 uses `Windows10-Toss`; a normal window gets 2 / 62 px frame extents |
| afterwards | every started app is still running and logged no Python error |
| real system | the real `~/Desktop`, Action Center history, clipboard history and Event Viewer watcher got nothing from the test; no power action was attempted; no test process needed SIGKILL; the private screen is gone |

Not tested, printed at the end of every run with the reason:
- clipboard history recording a copy made **inside Notepad** (needs Ctrl+C; no keys are sent,
  and the question whether tests may press keys on a private screen is with the user).
Also outside this test: Paint, Autoruns Tuner, the tray settings window, the taskbar's
volume / layout / clock items and everything inside one app (their own suites cover that).

What reaches the real system: a few `eventviewer-selftest-…` lines and one core dump of
`w10shell-crash-dummy` in the journal. The real watcher ignores both (self-test tag, Claude
session); the test checks that the real watcher's recent list names neither.

Clean-up: every process on the private bus, then anything with the throwaway HOME or the
private DISPLAY, is stopped; the screen is stopped; the work folder is removed when all
passed (links inside it, such as the projects link, are removed, never followed). On a failure
the folder is kept and named, with all logs in `<folder>/logs`.

## Files

| File | What |
|---|---|
| `apps.toml` | the app list (the only place that knows the apps) |
| `nfua_shell.py` | the command |
| `snapshot.py` | commit snapshots: builds / removes a source tree (`snapshot.py tree DEST`, `remove DEST`) |
| `tests/test_snapshot.py` | 41 checks of it on throwaway repos (`nfua-shell --test shell:snapshots`) |
| `tests/test_scan.py` | 28 checks of the doctor's file scans and its window-change listener (cases in `tests/scan_cases.json`) (`nfua-shell --test shell:scan`) |
| `tests/test_idlewake.py` | 22 checks of the doctor's idle-cost check on stand-in readings: a single-threaded X daemon judged only in input-free windows, "not judged (user active)", Qt subtraction and the `x_events = "windows"` rule unchanged (`nfua-shell --test shell:idlewake`) |
| `tests/test_env.py` | the environment a restarted unit gets (`nfua-shell --test shell:restart-env`) |
| `tests/test_cleantext.py` | 5 checks: no proprietary font family, home path, host or interface name in this repo's code, no old brand word in an app's display name; the scale-audit sheet (`tools/scale-audit/sheet.py`) takes its label font by role (`nfua_common.fonts.family("ui")` + fc-match, DejaVu Sans fallback) (`nfua-shell --test shell:cleantext`) |
| `tests/test_sudo_scan.py` | 21 checks of the M-49 doctor check (sudo -n for a change) on a stand-in repo (`nfua-shell --test shell:sudoscan`) |
| `tests/test_restart_leftovers.py` | 30 checks: a KillMode=process unit whose old group still holds programs is restarted after they moved, unkilled, into `<unit>-leftovers-<time>.scope`; refused move / taken name / no bus; stand-in user manager on a private bus, real busctl (`nfua-shell --test shell:restartleftovers`) |
| `install.py` | `--system --destdir DIR [--package nfua-shell-dev]`: the two packages (K1); `--status` |
| `packaging/package.toml`, `packaging-dev/package.toml` | K2 metadata of nfua-shell and nfua-shell-dev |
| `tests/test_release_tree.py` | release checks on exported trees, shipped counts, LICENSE (`shell:releasetree`) |
| `tests/test_package.py` | the package split staged and run (`shell:package`) |
| `tests/test_doctor_layout.py` | library layout, helper copies on the distro, LICENSE per repo, no harness (`shell:doctorlayout`) |
| `tests/test_m3batch.py` | M3 shell batch: new rows, not_shipped against real stages, packaged names, SOURCE.txt holders, derived art, Qt exit check (`shell:m3batch`) |
| `tests/shell.sh` | sandbox + private screen + clean-up + real-system checks |
| `tests/shell_inner.py` | the join checks |
| `tests/desktop_snapshot.py` | before / after comparison of the real `~/Desktop` (reads only) |
| `tests/fake_sni.py`, `tests/clip_helper.py` | a stand-in tray item; a stand-in "other program" for clipboard and window checks |

## Pitfalls

- `pgrep -f <script>` also matches the shell that runs the pgrep; this tool reads
  `/proc/<pid>/cmdline` and compares resolved file paths instead.
- The work folder path must stay short (sockets live in it): `~/.cache/w10sh-XXXX`.
- The projects folder in the sandbox HOME (same place below HOME as the real one) is a link to the real `<apps>`, because Search, Notepad,
  Paint and Twin Commander find the Explorer and each other under `<apps>`. The test
  never does a file operation there; the desktop is fenced to the work folder.
- The Search indexer pauses by design while the CPU is busy (or a full-screen window is in
  front) and then scans nothing: the sandbox config switches both off, as Search's own test
  sandboxes do. Without that the "indexes it" check failed 3 runs of 8 on a busy machine.
- The real `~/Desktop` check (`tests/desktop_snapshot.py`) fails on an item added, removed or a
  file changed; a subfolder that another program wrote into during the run is only named.
- `xdotool windowclose` destroys a window without a close request; a Qt app then keeps
  running without a window.
- A system-wide `org.freedesktop.Notifications` service file exists (xfce4-notifyd): the
  Action Center must be started before the first notification, as at login.
