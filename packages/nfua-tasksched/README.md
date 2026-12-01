# Task Scheduler (nfua-tasksched)

A Task Scheduler in the classic console style for this Xfce / X11 desktop that shows and manages
THIS machine's real scheduled jobs: Python 3 + PyQt6 on the shared `nfua_common` library (0.2.1,
in the folder next to this one). The Run box opens it for the alias `taskschd.msc` (an alias
only, never a command). Local git repo, never pushed. Not resident, no hotkey, no autostart.

## Use

```
nfua-tasksched                      open (a second start brings the open window to the front)
nfua-tasksched --select TASK        open it on a task (name, unit or id)
nfua-tasksched --list [--json]      every task: folder, status, triggers (text + raw), next / last
                                    run, last result and code, allowed actions (read-only)
nfua-tasksched --create OPTIONS --dry-run    print the unit files Create Task WOULD write
nfua-tasksched --create OPTIONS     open the Create Task dialog filled in; made only on OK
nfua-tasksched --status             JSON: running, pid, visible, counts per folder, theme fields
nfua-tasksched --get KEY | --set KEY=VALUE [KEY=VALUE...] | --do refresh
nfua-tasksched --quit               close the window
```

`--create` options: `--name --program [--arguments --start-in --description]
[--trigger daily|weekly|monthly|once|boot|logon] [--time HH:MM] [--days Mon,Fri]
[--months 1,7] [--monthdays 1,15,last] [--date YYYY-MM-DD] [--delay SPAN] [--repeat SPAN]
[--random-delay SPAN] [--timeout SPAN] [--no-persistent] [--ac-power] [--disabled]`.
Exit codes: 0 done, 1 refused (bad key / value, unknown task), 2 usage.

| key | values | default | what |
|---|---|---|---|
| `theme` | `follow`, `dark`, `light` | `follow` | View > Theme: follow the shell-wide `apps` key, or pin a look |
| `actions_pane` | `true`, `false` | `true` | View > Action Pane |
| `refresh` (action) | | | read every task again (`--do refresh`, running window only) |

Settings: `~/.config/nfua/tasksched/settings.json`; window place and both splitters (tree / list / Actions pane,
list / details; applied once the window is shown): `state.json`
beside it. Data (changes.log, backups/, deleted/): `~/.local/share/nfua/tasksched/`. The first
start (or install.py) copies the folders of the build before the rename once (copy, never move;
`.migrated-from` marks the copy).

## What it shows (folders of the Task Scheduler Library)

| folder | source | what can be done |
|---|---|---|
| (library root) | user timers this app created: `~/.config/systemd/user/nfua-task-<slug>.timer/.service`, both with the marker line, the task JSON on line 2 of the timer | Run, End, Enable / Disable, Properties (edit), Export, Delete |
| NFUA shell | user timers whose command runs one of this shell's apps (its folder or its command in `~/.local/bin`, new or old name; hidden while empty) | as their kind (own or not) |
| User timers | every other timer of the user manager (`systemctl --user`) | Run, End, Enable / Disable, Edit (drop-in), Delete |
| System timers | the system manager's timers | the same, each with a red warning and polkit's password prompt |
| Cron | the user's crontab (`crontab -l`), `/etc/crontab`, `/etc/cron.d/*` | Edit, Enable / Disable, Delete (a line); `/etc`: red warning + polkit |
| At log on | XDG autostart (`~/.config/autostart` over `/etc/xdg/autostart`), Hidden / OnlyShowIn / NotShowIn / TryExec honoured | read-only; "Open NFUA Startup" (that app tunes log-on items) |

- **Columns**: Name, Status (Ready / Running / Disabled), Triggers, Next Run Time, Last Run Time,
  Last Run Result, Author, Created. Times through `nfua_common.fmt` (Region settings).
- **Triggers** in plain wording from the real schedule: `OnCalendar=*-*-* 03:00` → "At 03:00
  every day"; weekdays, days of the month, the last day, months, one-time dates, hour lists and
  ranges ("At 07:30 every day - After triggered, repeat every 1 hour for a duration of 16
  hours."), `OnBootSec` / `OnStartupSec` / `OnActiveSec` with delays, `OnUnitActiveSec` as
  "After triggered, repeat every …", cron lines and `@reboot`. Anything else shows as "On a
  schedule: <expression>". The raw expression is under the Triggers tab.
- **Next / last run**: `systemctl list-timers -o json` (realtime and monotonic), `LastTriggerUSec`.
  **Last result**: the service's `ExecMainStatus` / `Result` when it ran this boot, else the
  newest finished run in the journal (`journalctl [--user] -u <service>`, read without root as a
  member of `adm`): "The operation completed successfully. (0x0)", "Exit code 2. (0x2)", "The
  task is currently running. (0x41301)", "The task has not yet run. (0x41303)". Cron: last run
  from cron's `CMD` journal lines. Log on: the session's log-on time.
- **History tab**: the journal of the timer and its service (Task Started 100, Action completed
  201, Task completed 102, failures, the program's own output lines).
- **Overview** (root node): Task Status (runs of the last 24 hours with results, summary line) and
  Active Tasks (enabled timers by next run time).

## Tasks made before the rename

Tasks created before the move to the new names are user timers with the old prefix and old
marker lines; drop-ins and disabled cron lines carry the old app name too. All of these stay this
app's own (listed, editable, deletable, reverted): the old names come from the shell's transition
table (`wire.old_names()`), never from this repo. Editing an old task keeps its unit names and
writes the new marker lines; changing a timer that has an old drop-in writes the new drop-in and
removes the old one (backed up first). The rule goes away with the table (phase 4).

## Creating and changing tasks

- **Create Basic Task** (wizard): name + description → Daily / Weekly / Monthly / One time / When
  the computer starts / When I log on → time and days → Start a program (program, arguments,
  start in) → summary → Finish. **Create Task**: the full dialog (General, Triggers, Actions,
  Conditions, Settings; several triggers and actions). Both write a `nfua-task-<slug>` timer +
  service pair (`Type=oneshot`, one `ExecStart` per action, `%` / `$` escaped), run
  `systemctl --user daemon-reload` and `enable --now` the timer.
- Only real systemd switches are shown: Persistent ("Run task as soon as possible after a
  scheduled start is missed", calendar triggers only), RandomizedDelaySec, the run-time limit
  (`TimeoutStartSec`, default 3 days like the classic console), `ConditionACPower`, per-trigger delay
  (`OnBootSec` / `OnStartupSec`; greyed on an "On a schedule" trigger, whose `OnCalendar=` takes no delay:
  the note there points at Settings > "Delay task for up to (random delay)") and repetition
  (`OnUnitActiveSec`). Triggers / Actions tab: Edit... and Delete follow the picked row (greyed with
  none); Edit... on a task not created here shows that trigger's unit file line and where to change it
  (Actions pane > Edit...). Left out because systemd has
  no exact form: "Recur every N days / weeks" (only every day / every week), start dates of
  repeating triggers, idle and network conditions, wake to run, run as another user.
- "When the computer starts" is `OnBootSec=`: a user timer runs while the user manager runs, so it
  fires at the first log on after a start (the wizard says so). "When I log on" is `OnStartupSec=`.
- **Properties** of an own task edits it (old files kept in `~/.local/share/nfua/tasksched/backups/`,
  timer restarted). Other tasks open read-only with the reason at the top; for timers (user and
  system) the dialog has **Open unit file**, which opens the `.timer` in the default text editor
  (`xdg-open`; `$NFUA_TASKSCHED_OPENER` in tests). Opening changes nothing; edits made there are
  the user's own (then `systemctl --user daemon-reload`).
- **Delete** (the classic confirmation): own task: timer disabled, both files moved to
  `~/.local/share/nfua/tasksched/deleted/<time>/`, daemon-reload. Another user timer in
  `~/.config/systemd/user`: the `.timer` (and its drop-in folder) moved there too (its service
  stays). A package's timer (user or system): masked (`systemctl [--user] mask --now`; undo
  unmask). A system timer in `/etc/systemd/system`: copied to `deleted/`, removed by the root
  helper. A cron line: the line removed (the file backed up first).

## Full control with warnings (user rule, 2026-11-16)

Every task can be changed by the user; Claude sessions cannot (below). Hard blocks: none (no
action here instantly breaks the running session; a log-on item stays NFUA Startup's job).

- **Edit...** (Actions pane, menus) on a timer not created here: its triggers as systemd lines
  (`OnCalendar=`, `OnBootSec=`, ...) with plain words under them while typing, the command
  (one `ExecStart=`; greyed when the service has several), Persistent, the random delay. Written
  as this app's drop-ins `<unit>.d/90-nfua-tasksched.conf` (the schedule keys reset, then the new
  lines; `ExecStart=` reset + the new command): the unit file itself is never changed. **Use the
  unit file's schedule** deletes the drop-ins again. The previous drop-ins are copied to
  `backups/<time>/` first.
- **Edit...** on a cron line: schedule (five fields or `@reboot` / `@daily` ...), the user (`/etc`
  files), the command. **Disable** comments the line out with `#nfua-task-disabled# ` (listed as
  Disabled), **Enable** takes that away, **Delete** removes the line. The crontab / file is read
  again first and refused if the line changed meanwhile ("press Refresh"); the whole file is
  copied to `backups/<time>/` first; the user's crontab is installed with `crontab FILE` (undo:
  `crontab <backup>`).
- **System tasks** (system timers, `/etc/crontab`, `/etc/cron.d/*`): a red warning names what
  happens (the drop-in path, masking, the file; for cron the package and that dpkg will ask about
  the changed conffile at its next update) with No as the default; then `systemctl` without
  `--user` (systemd asks polkit, the desktop's agent shows the password prompt) or the **root
  helper**: `systemd-run --wait` (polkit again) runs `/bin/sh` with one fixed script that writes or
  removes ONE allow-listed file (`/etc/crontab`, `/etc/cron.d/<name>`, `/etc/systemd/system/
  <timer>`, `/etc/systemd/system/<unit>.d/90-nfua-tasksched.conf`), content in base64, mode 0644;
  the result is read back. These run in a worker thread (polkit's dialog may wait). No sudo, no
  pkexec.
  **Root code (coordinator's condition, 2026-11-16)**: the root oneshot runs only root-owned system programs: `/bin/sh` (= /usr/bin/sh) with an inline script made of mkdir, mktemp, base64, chmod, mv, rm and rmdir from /usr/bin. The script text is a constant in the code and goes in the unit's ExecStart argv. The target path is checked against the allow-list by this client before polkit is asked. Nothing in the shell's folder (no python3, no script file) ever runs as root, so a changed file there cannot ride on auth_admin_keep. The path goes to the script as one positional argument rather than being spliced into it, so it is never parsed as shell text.
- **This shell's timers** (NFUA shell folder): a red warning before End / Disable / Delete / Edit.
- **Claude sessions**: every change is refused when this process or a parent carries a CLAUDE*
  variable (`env -i` does not hide it), with `$NFUA_TASKSCHED_READONLY`, or inside a test harness
  without the stand-ins. Tests use stand-ins only (`systemd-run` and `dpkg-query` too).
- **Every change** (Run, End, Enable, Disable, Create, Change, Delete) is a line in
  `~/.local/share/nfua/tasksched/changes.log`: time, action, unit, undo hint.
- A change happens only when the user presses the button. `--create` without `--dry-run` only opens
  the filled-in dialog.

## Following changes, idle

No polling. The window watches the unit, autostart, `/etc/cron.d` folders and `/etc/crontab`
(file watch), listens to the systemd managers' `PropertiesChanged` signals for exactly the
timers and services on the list (object paths encoded the way systemd does: a unit name that starts
with a digit gets `_3x` for it, other bytes of the UTF-8 name `_xx`) plus `UnitNew` / `UnitRemoved` / `Reloading` /
`UnitFilesChanged` (user and system bus, after `Subscribe`), and arms ONE single-shot timer for
the next run time shown. Every read runs in a worker thread after 400 ms of quiet. Measured: 0
context switches in 6 s on a quiet hidden screen. The user's crontab cannot be watched (its spool
is root-only): F5.

## Keys and mouse

Arrows, Enter = Properties, Del = Delete (with the confirmation), F5 = Refresh, double-click =
Properties, context menus on the task list and the tree, access-key underlines while Alt is used
(`nfua_common.qt.accesskeys`).

## Look

Qt's scaling off (`scale.qt_scaling_off`), every size × the session factor, the UI font (role `ui` of `nfua_common.fonts`) 12 px × scale
hard-pixel (`qt.crisp.px_font`). Colours: `nfua_common.theme` DARK / LIGHT + the app's roles per
mode (`look.OVERRIDES`; light modelled on the classic console: white panes, light-blue Actions pane
headers). Follows the shell-wide `apps` key live; View > Theme pins Dark or
Light (three-state, as decided 2026-11-15), both through ONE `qmode.follow(..., pin=)`
(nfua_common 0.1.20). Check boxes and radio buttons: the shared accent form
(`theme.indicator_qss` + `qt.marks.for_sheet`, nfua_common 0.1.21) at 13 px x scale; before / after
in `shots/indicators-before-after.png`.

## Files

| file | what |
|---|---|
| `run.py` | front end, no Qt: hooks, `--list`, `--create --dry-run`, hand-over to the open window |
| `app.py` | the window: tree, overview, task list, details, Actions pane, watches, socket commands |
| `dialogs.py` | Create Basic Task wizard, Create Task / Properties, New Trigger, New Action, History |
| `model.py` | reading timers / cron / autostart / journal (standard library), the guarded changes |
| `sched.py` | plain wording of calendar expressions, time spans and cron lines; cron next run |
| `units.py` | unit file parsing, the own pair writer with marker and task JSON |
| `tools/health-run.sh` | the action of the proposed nightly health run (`nfua-shell --doctor` + `nfua-shell --test`, the shell tool found through `nfua_common.apps`; dated logs in `~/.local/share/nfua/tasksched/health-run/`, newest 7 kept, a notification only on failure; see the project notes); not installed |
| `look.py`, `icons.py` | style sheet and every icon but the app icon (drawn; a picture the user assigns to a slot wins) |
| `appicon.py`, `icons/app/` | the app icon: the user's set "Apps & Admin Tools", picture `admin-tasksched` (CC0), the set's exact PNG per size + SVG (`SOURCE.txt` = sha256 + origin); installed byte for byte (`tests/appicon_test.py`) |
| `assets/slots.json` | the icon slots (`tasksched.app`, tree items, toolbar glyphs): where each is shown, its sizes; `tasksched.app` has the user's set as its source, the others are drawn in code |
| `wire.py` | finding the library; the app's new names and its old names from the shell's transition table |
| `install.py` | launcher `nfua-tasksched`, `.desktop`, icons; no old name is created (wave 2c: an old link or menu entry still there is left alone); `--undo` puts back exactly what it changed, `--status` |
| `tests/` | `all.sh`; `real_scan.py` (by hand only); `fixture.py` + `fake/fakesys.py` (stand-in machine and tools); `test_model.py`, `gui_test.py`, `proc_test.sh`, `install_test.sh`, `health_test.sh` |
| `shots/` | pictures from the hidden screen (stand-in tasks), written by the GUI test |

Wire (`$XDG_RUNTIME_DIR/nfua-tasksched-UID.sock`, `$NFUA_TASKSCHED_SERVER` overrides): `SHOW`,
`SELECT<TAB>task`, `CREATE<TAB>json`, `ACTION<TAB>key` (tests), `STATUS`, `GET` / `SET` /
`SETMANY` / `DO refresh`, `PING`, `QUIT`.

Test variables: `NFUA_TASKSCHED_BIN` (folder of stand-in `systemctl`, `journalctl`, `crontab`,
`systemd-run`, `dpkg-query`;
when set nothing else is run and the D-Bus watch is off), `NFUA_TASKSCHED_FAKE` (their state),
`NFUA_TASKSCHED_UNIT_DIR`, `NFUA_TASKSCHED_ETC`, `NFUA_TASKSCHED_READONLY` (every change refused),
`NFUA_TASKSCHED_CONFIRM=yes|no`, `NFUA_TASKSCHED_DEBOUNCE_MS`. Inside a test harness
(`$NFUA_COMMON_RESTART_TEST` set) a change without the stand-ins is refused.

## Install / undo

```
python3 <repo>/install.py          # ~/.local/bin/nfua-tasksched, .desktop, icons, old-name link
python3 <repo>/install.py --undo
```

## Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-tasksched` (architecture all) under DIR and
nothing else (no folder copy, no home folder; `packaging/package.toml` has the control fields): the code in
`/usr/lib/nfua/nfua-tasksched/` (no tests, docs, installer, `tools/` = this PC's nightly health run;
`icons/app` stays there, the window loads its pictures), `/usr/bin/nfua-tasksched`, the menu entry (the user
install's keys, `Exec=nfua-tasksched`) and the set pictures of `icons/app` in the nine hicolor sizes byte for
byte. No autostart, no root helper file (the root step is the inline `/bin/sh` script started with
`systemd-run`, as before). Depends: PyQt6 (QtDBus), systemd (systemctl, journalctl, loginctl, systemd-run);
Recommends cron (crontab). The user install (`install.py`, `--undo`, `--status`) is unchanged:
`tests/test_system_stage.py` (step `stage` of `tests/all.sh`) compares it with the stored reference of
ff58dae (`tests/userinstall.py`, `tests/data/`).

## Tests

`bash tests/all.sh` (about 75 s): model on the stand-in machine (wording, unit files checked by
the read-only `systemd-analyze verify` / `calendar`, every change and guard against the
stand-ins; no bus, never the real systemd managers); the window on a private hidden screen
with xfwm4 (tree, overview, list, details, Actions pane, Run / End / Enable / Disable / Delete,
keys, wizard, Create Task, Properties, light and dark, the theme file followed live, a new unit
file found by the watch, window-manager checks, pictures); `fit`: every window, dialog and wizard
page on a hidden 1366x768 screen at 100 % (X5: fits the 1366x728 work area); the processes (status, hooks, single
instance, `--select`, `--create`, `--list --json`, idle wake-ups); the installer in a throwaway
HOME; 2 × 40 quick start-and-quit runs. Never `:0`, never `xdotool`, never the real schedule.

By hand only (never in the suite: it reads the real user and system managers, read-only):
`python3 <repo>/tests/real_scan.py`.

## Left out on purpose

- (Look) Dynamic texts in plain labels (task names, commands, paths, error texts) get `&` doubled
  (`look.amp`): the shell's access-key style would otherwise eat a single one ("a && b" in a cron line).
- Rewriting the unit files of timers this app did not create (drop-ins instead); new jobs in
  `/etc/cron.d` (create a timer instead); anacron's own table.
- Log-on items: shown, tuned in NFUA Startup (link in the Actions pane).
- Import (Export writes the two unit files to a folder), "Display All Running Tasks",
  "Enable All Tasks History" (the journal always has it), folders of one's own.
- Event triggers ("On an event"), idle / network conditions, wake to run, other user accounts.
