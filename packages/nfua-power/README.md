# nfua-power: Power Options (`powercfg.cpl`) and the power-button handler

Replaces xfce4-power-manager on this Xfce 4.20 / X11 shell. Python 3: PyQt6 window, GLib (Gio)
handler, X11 by ctypes; on `nfua_common` (cli, config, instance, restart, installer, theme,
hidden-test harness). Local git repo, never pushed. Built 2026-11-16.

**Status: built and tested on hidden screens only. NOT switched over: xfce4-power-manager still
handles the power button until the user runs `install.py`.**

## Use

    nfua-power                       open Power Options (also `nfua-power powercfg.cpl`,
                                     `nfua-power control powercfg.cpl`)
    nfua-power --page plans|edit|buttons
    nfua-power --status              JSON: plan, settings, inhibitor_held, handler_pid,
                                     power_key_handled_by, presses, idle state, xfpm
    nfua-power --get KEY | --set KEY=VALUE [KEY=VALUE ...]
    nfua-power --keys                the settings table
    nfua-power --plan [balanced|power-saver|performance]
    nfua-power --start | --restart   the handler as user unit nfua-power.service
    nfua-power --quit                stop the handler (the guard brings xfce4-power-manager back)
    python3 install.py [--undo | --status | --dry-run]

Exit codes: 0 done, 1 refused / not possible, 2 usage.

| key | values | default | meaning |
|---|---|---|---|
| `button` | nothing, sleep, hibernate, shutdown, display_off, ask | ask | When I press the power button (plugged in) |
| `button_battery` | same | ask | the same on battery (laptops) |
| `sleep_button` | same | nothing | When I press the sleep button (plugged in) |
| `sleep_button_battery` | same | nothing | the same on battery (laptops) |
| `lid` | nothing, sleep, hibernate, shutdown, display_off | sleep | When I close the lid (plugged in; laptops) |
| `lid_battery` | same | sleep | When I close the lid (on battery; laptops) |
| `display_off` | 0..300 minutes (0 / never = Never; a value outside the classic list, e.g. 7 or 90, is shown in its place as "7 minutes" / "1 hour 30 minutes" and kept by Save changes) | 0 | Turn off the display after (plugged in) |
| `display_off_battery` | same | 5 | the same on battery (laptops) |
| `display_method` | dpms, brightness | dpms | how the display is turned off (brightness = local override, see below) |
| `sleep_after` | 0..300 minutes (0 = Never) | 0 | Put the computer to sleep after (plugged in) |
| `sleep_after_battery` | same | 15 | the same on battery (laptops) |
| `saver_threshold` | 0..100 % (0 / never = Never) | 20 | Turn battery saver on automatically at |
| `wakeup_password` | on, off | on | Require a password on wakeup: the lock screen locks before every sleep (see below) |
| `theme` | follow, dark, light | follow | the window's look |

`sleep` / `hibernate` are refused unless logind's CanSuspend / CanHibernate say `yes` (here:
suspend yes, hibernate na, so Hibernate is never offered). Settings file
`~/.config/nfua/power/config.json` (before the rename `~/.config/win10power/`, see Rename).

## Password protection on wakeup (2026-11-26, audit H-01)

"Choose what the power buttons do" has the classic **Password protection on wakeup** choice:
"Require a password (recommended)" (default) or "Don't require a password"; the same is
`nfua-power --set wakeup_password=on|off`. Power Options only stores it (`wakeup_password` in
`~/.config/nfua/power/config.json`); the lock screen (`nfua-lockscreen`) does the work: it holds a
logind delay inhibitor for sleep and, before every sleep (lid, Sleep button, idle sleep, Sleep in a
menu), locks and lets the sleep go on only once the lock is up (at most 3 s). It reads the key at
each sleep, so a change applies at the next sleep; only an explicit off skips the lock (a missing
or broken file counts as on). The handler's own block inhibitor for the keys and the lid is a
separate inhibitor and is not changed by this.

## What each choice does

- **Ask** (today's behaviour): `nfua-taskbar --shutdown-dialog` (the taskbar's Shut Down box,
  works without a running taskbar).
- **Shut down**: a 5-second notice with Cancel (default button: the focus starts there, Enter = Cancel
  unless the user tabbed to Shut down now) and Shut down now, then logind `PowerOff(false)` (`run.py
  --countdown`, built in). Not an instant poweroff.
- **Turn off the display**: `dpms` (default) = `xset dpms force off`, and for the time the X server's own
  DPMS timer.
- **Local overrides** (programs one PC may have, never shipped; found on PATH or in `~/.local/bin`):
  `shutdown-countdown` replaces the built-in notice when installed; `screen-off-keyonly` adds the
  `brightness` way (DDC brightness 0, the display link stays up, a key press brings it back) and only then the
  window shows the "Turn the display off by" row. Chosen but not installed = DPMS. THIS PC has both; keep
  its old behaviour with `nfua-power --set display_method=brightness` (the default was brightness until
  2026-11-19; this PC has no settings file, and its display time is Never and its button Ask, so the
  changed default does nothing here until a display-off is chosen).
- **Sleep**: logind `Suspend(false)`. **Do nothing**: nothing.
- **Power plans** = power-profiles-daemon profiles (`powerprofilesctl`). On this PC ppd offers only
  `balanced` and `power-saver`, both with the `placeholder` driver, and the CPU has no cpufreq driver
  (4.0 GHz fixed in the BIOS): a plan changes NO clock speed; it is only reported to programs that ask.
  High performance is shown under "Show additional plans", disabled, "Not offered on this PC". The window
  says this in an info box built from what ppd reports.
- **Times**: display / sleep after N minutes without keyboard or mouse input, from X's IDLETIME counter
  (XSync alarm: the X server wakes the handler; nothing polls). Sleep is skipped while another program
  holds an `idle` or `sleep` block inhibitor (a video player). With the DPMS way the X server's own DPMS
  timer is set instead (`xset s off +dpms dpms 0 0 SECONDS`).
- **Presentation mode**: while "sleep after" is Never the handler holds a logind `idle` block inhibitor
  (as xfce4-power-manager's presentation mode did through the screensaver).
- At every start the handler sets `xset s off -dpms` (unless the DPMS way with a time is chosen): the
  X server starts with a 10-minute saver and DPMS, which xfce4-power-manager used to switch off.

## Laptops: lid, power source, battery saver (2026-11-19, NFUA laptop essentials part 3)

Built for the public distro; THIS PC is a desktop, so all of it stays hidden and inactive here.

- **Laptop or desktop** comes from UPower (`org.freedesktop.UPower` on the system bus): `LidIsPresent`,
  and the DisplayDevice `IsPresent` with `Type` 2 (battery). Neither (this PC: both false) = desktop: the
  window shows exactly the old rows, the handler ignores lid signals and uses the plugged-in values. A
  desktop's UPS (`OnBattery` true, no battery of Type 2) also keeps the plugged-in values: their battery
  rows are not shown, so their battery values never apply. No UPower at all = desktop.
- **The window** (laptop): Edit Plan Settings and System Settings get the classic "On battery" / "Plugged in"
  columns; System Settings gets "When I close the lid:" (Do nothing / Sleep / Hibernate / Shut down / Turn
  off the display, only what logind's Can* allow; no "Ask": nobody sees a box behind a closed lid); Edit
  Plan Settings gets a "Battery saver" group ("Turn battery saver on automatically at:" Never / 10..100 %,
  with today's level); the side bar gets "Choose what closing the lid does".
- **The lid**: the handler has always held logind's block inhibitor for `handle-lid-switch` (with the
  keys), so logind does nothing on the lid; the handler now acts on it. It follows UPower's
  `PropertiesChanged` (`LidIsClosed`, `OnBattery`, the DisplayDevice's `Percentage`), event-driven, no
  timer. Lid closed → `lid` / `lid_battery` for the current power source: Sleep = logind Suspend (when
  CanSuspend is not yes, the display is turned off instead and the log says so); Shut down =
  `shutdown-countdown`; Turn off the display = `xset dpms force off` (the built-in panel, never the DDC
  way), and `xset dpms force on` when the lid opens again. While xfce4-power-manager still holds its
  inhibitor the lid is left to it. Only changes act: a lid already closed when the handler starts does
  nothing. `--status`: `laptop`, `lid_present`, `lid_closed`, `power_source`, `battery`, `lid_events`.
- **Power source**: when `OnBattery` changes, the idle alarms, the DPMS timer and presentation mode
  (`sleep_after*` = Never) are re-applied with that source's values; the power and sleep buttons use
  `button_battery` / `sleep_button_battery` on battery.
- **Battery saver**: on battery at or below `saver_threshold` the handler switches power-profiles-daemon
  to Power saver (remembering the plan it had) and notifies the user; when plugged in again it puts that
  plan back, but only if the plan is still Power saver (a plan the user chose meanwhile stays). A plan the
  user picks while the saver is on is not overridden again. The state survives a handler restart
  (`~/.cache/nfua/power/saver.json`). Not offered (row disabled) when ppd has no power-saver profile.

- **Docked** (logind `Docked`: an external display or a dock): the lid follows logind's
  `HandleLidSwitchDocked` (default `ignore` = nothing; suspend / hibernate / poweroff mapped) instead of
  the user's lid choice, as logind itself would.
- **Low battery** (xfce4-power-manager's job): on battery, a notification when UPower's DisplayDevice
  `WarningLevel` becomes low, an urgent one at critical; once per level. The critical action itself stays
  UPower's (`CriticalPowerAction`).
- **Brightness keys** (xfce4-power-manager's job), laptops only: passive grabs of XF86MonBrightnessUp /
  Down on the root window (the handler wakes only for these two keys) → `nfua-osd brightness up|down`. When
  another program already grabs them, `--status` `brightness_keys` says "taken" and nothing else changes.
  A desktop leaves them alone (this PC's Alt+Q / Alt+ScrollLock stay xfconf shortcuts).
- The battery icon is the taskbar's (part 1).

## How the handler works (and why)

- **The inhibitor first**: at start it takes logind's `block` inhibitor for
  `handle-power-key:handle-suspend-key:handle-hibernate-key:handle-lid-switch` (who `nfua-power`; a handler started before the rename: `win10power`, also counted as ours) and
  keeps the descriptor for its whole life. logind.conf has no overrides here, so without a holder the
  power button powers off at once (`HandlePowerKey=poweroff`). Checked on the real system (2026-11-16):
  polkit lets a user unit take it (`inhibit-handle-power-key` is `allow_any=no`, but polkit counts a
  user service as part of the user's active graphical session).
- **The key**: logind sends no signal for a key it is told to leave alone, and `PrepareForShutdown` comes
  only after logind already acted. So the key is read where xfce4-power-manager reads it: on the X
  server. Not with a key grab (xfce4-power-manager's own grab would make ours fail with BadAccess while
  both run), but with **XInput 2 raw key events selected only for the devices named "Power Button" /
  "Sleep Button"** (the ACPI buttons, xinput ids 9 and 10 here). Raw events reach the handler whatever
  window has the focus and also during a game's or menu's grab; typing on the keyboard never wakes it
  (the keyboard is not selected). XF86PowerOff → `button`, XF86Sleep / XF86Suspend → `sleep_button`.
  One press = one action (1 s bounce guard: the two ACPI button devices may both report a press).
  A hierarchy change (device plugged) re-selects the devices.
- **While xfce4-power-manager still holds its inhibitor** the handler leaves the press to it (logged as
  "left to xfce4-power-manager"), so both can run side by side during the switch-over.
- **Zero idle wake-ups**: GLib main loop on the X connection, the command socket, an inotify monitor of
  the settings folder and the signals; no timer. Measured in the suite: 0 context switches in 4 s.
- **Unit and guard**: `nfua-power --start` runs it as `nfua-power.service`, "Power button handler" (the shell's
  fixed unit table; until 2026-11-20 `win10power.service`, which `--start` stops first) (systemd-run, Restart=on-failure,
  RestartSec=1, StartLimitBurst=5 per 60 s) with `ExecStopPost=… run.py --guard`. The stop hook cannot
  see whether a restart follows, so it schedules `--guard-check` 6 s later in a transient timer unit
  `nfua-power-guard-<ms>`, "Power button guard (short-lived)": if neither the handler nor xfce4-power-manager then holds the power key, it
  starts xfce4-power-manager (systemd-run with the desktop session's environment), writes
  `~/.cache/nfua/power/guard.log` and shows a notification. A crash is restarted within 1 s (the
  inhibitor is gone for that second: the kernel closes the descriptor; logind then acts on a press
  during that second as it does without any holder).
- **Guard while the session ends**: at log off / restart / shut down the user manager stops every unit,
  the handler too, so the guard runs then as well. Starting a unit is refused at that point ("Transaction
  … is destructive (shutdown.target has 'start' job queued …)") and not needed. The guard therefore starts
  nothing when `systemctl --user is-system-running` says `stopping`, when logind's `PreparingForShutdown`
  is true, or when systemd refuses the start for a queued exit / shutdown / reboot target or app.slice
  stop; it logs "nothing started (not needed)". Any other refusal is retried 3 times, 2 s apart (stopping
  early if the handler's own restart holds the key again); if all fail, guard.log says "could NOT be
  started" and a critical notification tells the user (the old text claimed xfpm was back even then).
  The three guard.log lines of 2026-11-17 04:19:47, 2026-11-18 06:16:07 and 2026-11-19 04:33:10 were all
  this case: each is within seconds of the end of a boot (`journalctl --list-boots`), not a lost handler.

## Moving the running handler without a gap (bridge)

A plain `nfua-power --restart` leaves about a second (more when the unit name changes, e.g. the
2026-11-20 move from `win10power` to `nfua-power`) in which nobody holds the power key and logind would
power off on a press. To move the live handler with no such window, a short-lived second blocker holds
the four keys during the switch. Run in the user's own session, never from a test harness:

```bash
systemd-run --user --collect --unit=nfua-power-bridge --description="Power button bridge (short-lived)" systemd-inhibit --what=handle-power-key:handle-suspend-key:handle-hibernate-key:handle-lid-switch --who=power-bridge --why="handler moving" --mode=block sleep 30
```
```bash
systemd-inhibit --list | grep power-bridge
```
Go on only when that line is there, then:
```bash
nfua-power --restart
```
```bash
nfua-power --status | grep -E '"handler_pid"|"inhibitor_held"|"power_key_handled_by"'; systemctl --user is-active nfua-power win10power
```
Want: a new handler pid, `inhibitor_held: true`, `nfua-power` active, `win10power` inactive. The bridge
ends by itself after 30 s; a press during it does nothing. The old unit's guard checks 6 s after the stop,
finds the new handler holding the key and starts nothing; if the new handler failed, the guard brings
xfce4-power-manager back as always. Not run on this PC (2026-11-20: the move happens at the next sign-in
through `nfua-power --start`).

## Rename (2026-11-20, phase 4 wave 1)

New names everywhere: command / launcher / menu entry / login entry / icon `nfua-power`, socket and lock
`nfua-power-<uid>`, the window's `nfua-power-ui-<uid>`, logind inhibitor who `nfua-power`, settings
`~/.config/nfua/power/` (config.json, windows.json, install-state.json), cache `~/.cache/nfua/power/`
(saver.json, guard.log), environment `NFUA_POWER_*` (old `WIN10POWER_*` read as a fallback), library
`nfua_common` (`$NFUA_COMMON`, the old variable only as a fallback), other apps by their new command through
`nfua_common.apps.command` (`nfua-taskbar`, `nfua-osd`, `nfua-settings`, `nfua-sound`; the old command is used
while only it is installed).

A handler started from the old code keeps its old socket, lock, inhibitor name and folders until its next
start. Until then the new code talks to it: `power.sock()` takes the old socket when no new one exists, the
guard and install.py count the old inhibitor name as ours, `power.folder()` uses the old folder while the new
one does not exist (so the window, `--set` and the old handler share one file). A new handler start takes
the keys first, then asks an old handler to quit (since audit H-29, 2026-11-26, it no longer takes the old lock:
no runtime file of the old name is created; a stale old-name lock / socket nobody holds is removed) and copies the old folders once (`paths.migrate`: copy, never move). `install.py` (also `--files`) copies
them too, but only when no old handler runs, and renames the old folders to `<old>.migrated-<date>`
(never deleted; `--undo` renames them back). It writes the new login entry and removes the old one (when
still ours). Since wave 2c (2026-11-21) it creates no old-name file: the old command, icon and hidden launcher an earlier version wrote are dropped from its record and left as they are (the coordinator removes them); `--status` does not list them. Root-owned names: none (this app
has no root part).

## Package (NFUA OS; not this PC's switch-over, decision Q6)

`python3 <repo>/install.py --system --destdir DIR` stages the `nfua-power` package (architecture all,
`packaging/package.toml`) under DIR only (no home folder, nothing started or enabled):

| staged | what |
|---|---|
| `/usr/lib/nfua/nfua-power/` | the code (no `install.py`, tests, docs) with its `icons/` and `assets/` |
| `/usr/bin/nfua-power`, `/usr/share/applications/nfua-power.desktop`, hicolor icons 16-256 | the command, "Power Options" in the menu, its picture (the same bytes as this PC's install) |
| `/usr/lib/systemd/user/nfua-power.service` | the handler: `ExecStart=/usr/bin/nfua-power --daemon`, `Restart=always`, `RestartSec=1`, no start limit; `RestartPreventExitStatus=3` (3 = its X session ended: the next sign-in starts a new one with the new display); no guard (the distro has no xfce4-power-manager); not enabled |
| `/etc/X11/Xsession.d/96nfua-power` | starts the unit at sign-in in the NFUA session only (`DESKTOP_SESSION=nfua`), after `95dbus_update-activation-env` gave the user manager the session's DISPLAY and before xfce4-session starts the other programs; `--no-block`, never fails the sign-in |
| `/etc/xdg/xdg-nfua/autostart/nfua-power.desktop` | `nfua-power --start` (a no-op when the unit already runs) |

On the distro logind's own power-key default stays (no `HandlePowerKey=ignore`, so a hung desktop can
still be powered off); the handler holds the key inhibitor while it runs and comes back within a second.
xfce4-power-manager stays out of the image (never.list).

The packaged copy (code under `/usr/lib/nfua`): `nfua-power --start` = `systemctl --user start
nfua-power.service` (nothing happens to a running handler), `--restart` = `systemctl --user restart`.
`--quit` ends the handler, and the unit starts it again (Restart=always); `systemctl --user stop
nfua-power` stops it for real. A checkout (this PC) keeps the transient unit with the guard.

**Live USB session** (`boot=casper`, `nfua_common.session.is_live()`): the handler arms no idle sleep
(the display time still applies); `--status` shows `live_session` and `idle_limits`.

## Switch-over (THE USER RUNS IT)

```bash
python3 <repo>/install.py
```
Order: launcher, menu entry, icons → start the handler → check in logind's own list that the handler's
pid holds the four-key block inhibitor and that it found a power-button device → SIGTERM
xfce4-power-manager by pid (only ours, on this screen), wait until gone, check the inhibitor again →
hide xfce4-power-manager's login entry (`~/.config/autostart/xfce4-power-manager.desktop`,
`Hidden=true`) and add ours (`~/.config/autostart/nfua-power.desktop`, `nfua-power --start`). Any failed
check: xfce4-power-manager is (re)started, the handler stopped, every file removed ("nothing changed").

Back:
```bash
python3 <repo>/install.py --undo
```
Starts xfce4-power-manager first and waits until IT holds the key, only then stops the handler, then
puts every file back exactly (a user entry that existed before comes back byte for byte). The
xfce4-power-manager package stays installed.

Check without changing anything: `install.py --status`, `install.py --dry-run`, `nfua-power --status`.

Only our files again (after the home or the project folder moved, when `--status` shows a file as
"changed"): `python3 <repo>/install.py --files` rewrites the launcher, menu entry, icons and, when
switched over, the two login entries with today's paths and records their new checksums. It never starts,
stops or signals the handler, its unit or xfce4-power-manager; `--undo` still restores what was there
before the first install. Not installed: it refuses and writes nothing.

## Tests

`tests/all.sh` (about 540 checks; `--shots` also renders `shots/nfua-power-{plans,edit,buttons}{,-laptop}-{dark,light}.png`
at 200 %). Hidden screens only; the stand-in logind (`tests/fakelogind.py`) owns `org.freedesktop.login1`
on the private bus, which the suites set as `DBUS_SYSTEM_BUS_ADDRESS`; `power.safe_system_bus()` refuses
a test session without it. Stand-ins in `tests/bin`. Key presses are real XTest presses on the hidden
screen (`NFUA_POWER_KEY_DEVICES=xtest keyboard`); a test "minute" is shortened by `NFUA_POWER_MINUTE` (every `NFUA_POWER_*` variable also reads its old `WIN10POWER_*` name as a fallback).

- `handler_test.py` (82): inhibitor (who, what, block), every action by a real key press, sleep key,
  bounce guard, ordinary keys ignored, refusals and exit codes, plans, idle sleep / display off / DPMS,
  another program's idle inhibitor, settings file edited outside, 0 wake-ups idle, xfpm side by side,
  SIGKILL → logind releases → guard starts xfce4-power-manager, guard idle while held, one instance, quit.
- `guard_test.py` (28): the three real refusals from guard.log classified as "session ending", other
  refusals not; retries (2 s apart), stop when the session starts ending or the key is held again, failed
  after 3; `--guard-check` with the stand-in user manager "stopping" and with logind PreparingForShutdown
  (nothing started, reason logged) and in a normal session (xfpm started, user told).
- `install_test.py` (42): dry run, back-out on a failed check, switch-over, key works after it, install
  twice, `--files` after an old-home launcher (rewritten, no unit / inhibitor / xfpm change, same handler
  pid), undo (xfpm first), user's own entry restored byte for byte, undo twice, `--files` when not installed.
- `laptop_test.py` (49, stand-in UPower `tests/fakeupower.py`): a desktop ignores lid signals and a UPS on
  battery; laptop lid Sleep / Shut down / Do nothing / display off + on again; `lid=ask` / hibernate refused;
  on battery: its own lid action, power button, sleep and display times, back to plugged-in values; battery
  saver at 19 % (plan, notification, state kept over a restart), back at plug-in, a user's own plan left
  alone, Never, raising the threshold; 0 wake-ups idle; UPower restarting; CanSuspend no → display off.
- `portability_test.py` (34): no local overrides (built-in countdown → stand-in PowerOff, DPMS), the lid
  docked (ignore / suspend / undocked), low + critical notifications once each and none plugged in,
  brightness keys grabbed → nfua-osd, "taken" when another program has them, a desktop leaves them; the
  countdown window (Cancel default and focused, Enter / keypad Enter cancel, Escape, Shut down now, runs
  out); the window hides the display-off way
  row without the override.
- `fit_test.py` (15): every page (desktop and laptop forms) and the shut-down notice on a hidden
  1366x768 screen at 100 % (X5).
- `ui_laptop_test.py` (25): desktop rows unchanged (no lid row, no columns, no saver); laptop columns, lid
  row and choices, side link, battery level text, save of every new key, Restore defaults, CanSuspend no.
- `system_test.py` (57): the package: `install.py --system --destdir` with `python3 -I -B` and a fresh HOME
  (nfua_common.testing.stage: nothing in HOME, the real /usr, /etc and home install folders unchanged, the layout
  lint), the unit's keys (Restart=always, RestartSec=1, no start limit, exit 3 not restarted, no guard, not
  enabled), the Xsession.d hook sourced under `set -e` (starts the unit only in the NFUA session, never fails,
  also without systemctl), the autostart entry; the packaged `--start` / `--restart` through a stand-in
  systemctl; the live session (no Suspend with sleep after 2 test minutes, the display time still set); the
  user install's `--dry-run` / `--status` the same as before the packaging mode (5fd0c4c, stored in tests/data).
- `realstate.py` (outside the hidden session, read-only): the real power-key / lid inhibitors, the real
  handler unit's pid, the real plan, the real settings / saver / guard / autostart files and
  xfce4-power-manager's processes are the same after the run as before it.
- `ui_test.py` (52): pages, crumbs, plans (applied at once), High performance disabled, Edit Plan
  Settings save / cancel / restore defaults, buttons page choices (no Hibernate), Password protection on
  wakeup (default Require, saved to the file the lock screen reads, `--set wakeup_password`), handler status line,
  back / forward / up, theme switch, save without handler, CanSuspend = no, powercfg.cpl + single instance.

Not verifiable here (needs a real laptop): a real lid switch through UPower, real battery levels, a
suspend on lid close. Not verifiable here (needs the real machine): the real ACPI "Power Button" device's raw events, real
logind's behaviour with the inhibitor held (only proven: polkit allows a user unit to take it), the
DDC / DPMS display-off on the real monitor, a real suspend.

## Icons (slots, `assets/slots.json`)
- `power.app` (window icon, taskbar button, menu entry): the user's icon set "Control Panel", picture `cp-power` (CC0).
  `icons/app/` carries its exact PNG per size + SVG (22 px rendered once from the SVG; `SOURCE.txt` = sha256 + origin);
  `appicon.py` loads them for the window, install.py (also `--files`) copies them into hicolor 16-256 byte for byte
  (`tests/install_test.py`, `tests/appicon_test.py`). The former `icons/power-*.png` were a copy of the familiar
  Power Options picture and are gone.
- `power.control` (the Control Panel picture before the address bar): the user's Control Panel set picture
  `cp-control-panel` (CC0), carried in `icons/control/` (the set's exact PNG per size + SVG, `SOURCE.txt`); the extracted
  `icons/control-*.png` are gone.

