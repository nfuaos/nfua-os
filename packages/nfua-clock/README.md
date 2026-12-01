# nfua-clock (Clock)

Timers, a stopwatch with laps, focus rounds (work / break rounds) and alarms for NFUA OS. Brief:
`<apps>/notes/briefs/nfua-clock.md`; notes and hand-over: `<apps>/notes/nfua-clock.md`.

## What it does

- **Timer**: several named timers at once; preset buttons (1 / 3 / 5 / 10 / 25 min + your own:
  type a length, *Save as preset*; right-click a preset to remove it; at most 12: a 13th says so
  and changes nothing); a card per timer with a
  progress ring and the time left, Pause / Resume, +1 min, Reset, x. At the end: the sound of the
  sound theme (`alarm-clock-elapsed`, repeated 3 times unless dismissed) and a notification with
  *Snooze 5 min* and *Restart*. A finished card offers Restart / +1 min / Snooze / Dismiss.
- **Stopwatch**: Start / Stop / Resume, Lap / Reset, laps newest first with the best (green) and
  the worst (red) lap marked, *Copy laps* (tab-separated text).
- **Focus**: focus / short break / long break lengths, rounds before a long break, start the next
  phase on its own or wait, today's count, optional *Do not disturb while focusing* (the
  Notification Center's focus assist, through its own command).
- **Alarm**: time of day, name, once / every day / weekdays / weekends; untick to switch off,
  right-click to remove. A ringing alarm gets a row at the top of the Alarm tab with a big *Stop*
  and *Snooze N min* (a snooze timer "<name> (snoozed)"), also when notifications are off; the row
  stays until Stop / Snooze / Esc or the notification's own buttons, at most 15 min (the holder stays
  that long too). Snooze from the notification does the same.
- **Microphone button** (right of the tabs): one listen of Voice Commands.
- Timers keep running when the window closes: the same process stays in the background without a
  window and quits when nothing is armed or ringing. End times are saved, so timers survive a
  restart or a sign-out; what ended meanwhile is reported as missed at the next start.
- Dark / light: a live switch (View > Theme or the shell-wide setting) re-tints the icons
  (microphone, Copy laps, the x on a card) and redraws every tab at once.
- The window title shows the soonest running timer; the Start logo can show it too (state file
  below, drawn by the taskbar).

## Command line

```
nfua-clock [--tab timer|stopwatch|focus|alarm]
nfua-clock --timer 5m [--label Tea] [--paused]       lengths: 5m 90s 1:30 1h20m, a bare number = minutes
nfua-clock --stopwatch start|lap|stop|reset|toggle
nfua-clock --focus start|stop|pause|resume|skip
nfua-clock --cancel [NAME|all|focus]                  no name: the running timer that ends first
nfua-clock --pause NAME | --resume NAME | --plus NAME [SECONDS]
nfua-clock --alarm 07:30 [--label Up] [--days once|daily|weekdays|weekends|mon,wed]
nfua-clock --list --json | --status [--json] | --get KEY | --set KEY=VALUE
nfua-clock --service | --resume-saved | --quit | --version
```

Action commands print one JSON object; exit 0 done, 1 refused (with `"why"`), 2 usage.
Everything that starts, stops or changes something is refused from a Claude session (any
`CLAUDE*` variable), also for a socket client whose own environment has one; `--status`,
`--list --json` and `--get` stay.

Settings (`--get` / `--set`; file `~/.config/nfua/clock/settings.json`): `theme`
(follow/light/dark), `presets`, `sound` (theme name, file or off), `sound_repeat`, `notify`,
`snooze_minutes`, `focus_minutes`, `short_break_minutes`, `long_break_minutes`,
`rounds_before_long`, `focus_auto_start`, `focus_dnd`, `logo_progress`.

## Files

| file | what |
|---|---|
| `~/.config/nfua/clock/settings.json` | settings |
| `~/.local/state/nfua/clock/clock.json` | timers, stopwatch, focus, alarms (end times, so they survive) |
| `$XDG_RUNTIME_DIR/nfua/clock/state.json` | published state for the Start logo (format in the notes) |
| `$XDG_RUNTIME_DIR/nfua-clock-<uid>.sock` | command socket (library `instance`) |

## Code

`nfua_clock/engine.py` (all logic, injected clock), `durations.py`, `store.py` (files, keys,
published state), `outputs.py` (gate, sound, notifications via `gdbus`, Do not disturb, voice),
`service.py` (the holder: wake-up at the next end, ringing, notification actions, quitting),
`ui/` (window, look, app). `install.py`: launcher, menu entry, icon, sign-in step
(`--resume-saved`); `--status`, `--undo`, `--system --destdir DIR` (the package, below).

## Package (NFUA OS M3)

`install.py --system --destdir DIR` stages the `nfua-clock` package (architecture all; metadata in
`packaging/package.toml`, Depends python3, python3-nfua-common, python3-pyqt6, libglib2.0-bin for
`gdbus`; Recommends a player and the freedesktop sound theme); nothing in a home folder:

| path | what |
|---|---|
| `/usr/lib/nfua/nfua-clock/` | the code (no tests, shots, docs, packaging or install.py); executable bit only on files that start with `#!` |
| `/usr/bin/nfua-clock` | `exec /usr/bin/python3 /usr/lib/nfua/nfua-clock/run.py "$@"` |
| `/usr/share/applications/nfua-clock.desktop` | the user install's keys and tab actions, `Exec=nfua-clock` |
| `/usr/share/icons/hicolor/<n>x<n>/apps/nfua-clock.png` | the icon drawn off screen from the slot (the same bytes as the user install) |
| `/etc/xdg/xdg-nfua/autostart/nfua-clock.desktop` | the sign-in step `nfua-clock --resume-saved`, NFUA session only (`OnlyShowIn=XFCE;`) |

Settings and state folders are made at the first start. `tests/test_system_stage.py` checks the
staged tree and that the user install prints and leaves exactly what the base commit's did (record in
`tests/data/`, `--record` writes it again).

## Tests

`tests/all.sh` (through the harness only): `test_engine.py` (fake clock), `test_holder.py`
(command line + holder on a private screen and bus with stand-ins for the notification server,
the player, the Notification Center and Voice Commands; time from a file), `gui_test.py dark|light`
(4K at 200 %), `install_test.sh` (throwaway home), `test_system_stage.py` (the package), 20 quick starts. Official run: the shell's test runner with `--test clock
--tree <apps>/nfua-clock-dev --wait`.
