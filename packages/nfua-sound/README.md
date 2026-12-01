# nfua-sound: the classic Sound dialog (`mmsys.cpl`)

Python 3 + PyQt6 on `nfua_common` (found by `wire.py`). Talks to PipeWire 1.6's PulseAudio side through
`pactl -f json` (pactl 17). Replaces pavucontrol for devices, connectors (ports) and card profiles.
Local git repo, never pushed. Not resident, no hotkey, no autostart. Built 2026-11-16.

## Use

    nfua-sound                          open, or bring the open dialog to the front
    nfua-sound --tab playback|recording|sounds|communications
    nfua-sound --device NAME            Properties of a device (sink/source name, title such as
                                        "MON27Q" / "Speakers", or part of the card name)
    nfua-sound mmsys.cpl                the Run box form (= no argument)
    nfua-sound --list                   the devices as the dialog shows them (no window)
    nfua-sound --status                 JSON (also when closed): counts, defaults, theme fields
    nfua-sound --get/--set theme=follow|dark|light, show_disabled, show_disconnected
    nfua-sound --quit
    python3 install.py [--undo|--status]

## The window

- **Playback / Recording**: one row per sink / source (monitors left out): drawn icon from the jack
  type (speakers, headphones, HDMI monitor, S/PDIF, line, microphone) with a badge (green tick =
  default, grey arrow = disabled, red arrow = not plugged in); title = the jack ("Speakers", "Line
  Out") or the monitor's name for HDMI ("MON27Q"); second line = the card; third = Default Device /
  Ready / Not plugged in / Disabled. A live 10-bar level meter per row: a passive `parec`
  (`node.passive=true`, 8 kHz mono) of the device (playback: its monitor), only for the tab shown,
  only while the window is open and not minimized; none for disabled or unplugged devices.
- Buttons **Set Default**, **Properties**; OK / Cancel close; Apply is always off (every change on
  the lists applies at once, as in the classic dialog). **Configure** is left out (the classic speaker setup has no
  real counterpart: the channel layout is the card profile, on General).
- **Right-click**: Test (playback: the theme's test signal on that device), Disable / Enable, Set as
  Default Device, Show Disabled Devices, Show Disconnected Devices, Theme ▸ Follow the shell / Dark /
  Light, Properties. The Theme submenu is also on the tab bar's right-click.
- **Disable** = card profile that drops this direction and keeps the other one when an available
  one exists (USB: speakers off → "Mono Input"); otherwise the card goes Off. The profile before is
  remembered (`state.json`), **Enable** goes back to it. A card whose active profile lacks a
  direction it can have shows a "Disabled" row in that direction.
- **Properties**: General (name read-only, Controller Information with a Properties button that
  opens the card in Device Manager `nfua-devmgr --device /sys/...` (or its old command), Jack Information with each port's
  plugged state, **Connector** = `set-sink-port` / `set-source-port`, **Profile** = `set-card-profile`,
  **Device usage** linked to the profile); Levels (slider + number + mute, Balance = one slider per
  channel; live); Advanced (Default Format read-only, e.g. "2 channel, 32 bit, 48000 Hz (Studio
  Quality)", plus Test); **Listen** for recording devices. Connector, profile, usage and Listen apply
  with OK / Apply. A dialog follows its device when a profile change renames the sink (PipeWire does).
  Unplugged while open: every page greys, pending edits and volume steps are dropped and nothing is sent
  ("This device is gone ..."); plugged in again, the pages wake up. A level above 100 % set elsewhere: the
  slider shows its end, the box the real value (tool tip); moving one Balance channel keeps the others'
  real levels, the master slider keeps the real balance (sets 100 % or less).
- **Listen**: `pactl load-module module-loopback source=X [sink=Y] source_dont_move=true
  latency_msec=60 sink_input_properties=nfua-sound.listen=X`. Only modules whose argument carries
  `nfua-sound.listen=` (or the tag of the build before the rename) are ever unloaded (foreign loopbacks are never touched). It lasts until it is
  switched off or the sound server restarts (the classic dialog keeps it across reboots).
- **Sounds**: the event sounds of the theme named in Xfce's xsettings (`/Net/SoundThemeName`, here
  "default" → the freedesktop theme), read from the files, the classic names where they exist
  ("Device Connect"), Test = `paplay`. Read-only: the scheme is not changed here; says whether
  event sounds are on (`/Net/EnableEventSounds`; off on this PC).
- **Communications**: the classic four choices, only "Do nothing" enabled: pipewire-pulse has no
  `module-role-ducking`, and there is one default per direction (so no "Default Communications
  Device"; Set Default has no drop-down).
- Changes elsewhere (taskbar, keys, a jack) arrive through `pactl subscribe`, a child process that
  runs only while the window is open; a re-read follows (debounced 120 ms). Server gone: the lists say
  so, a re-read every 3 s while the window is open. Closing the window ends the program and every
  child (`--quit` test checks it): nothing wakes up while closed.

## Safety

- A change only after a click. Each change is one line in `~/.config/nfua/sound/changes.log`:
  time, what, `do: pactl …`, `undo: pactl …` (profile, port, volume, mute, default, load / unload).
- Under any test harness (`NFUA_COMMON_RESTART_TEST`, `NFUA_HARNESS`) or `NFUA_SOUND_SANDBOX`, `pa.tool()`
  only returns tools inside the sandbox folder: the real `pactl` / `parec` / `paplay` cannot be
  started from a test; the suites also set `PULSE_SERVER` to a path that does not exist.

## Files

| file | what |
|---|---|
| `run.py` | front end without Qt: hooks, `--list`, hand-over to the open copy |
| `app.py` | the dialog, jobs worker, subscribe, meters, socket commands |
| `props.py` | the Properties dialog |
| `pa.py` | pactl back end (no Qt), changes log, Disable/Enable profile choice, Listen |
| `sounds.py` | sound theme + xsettings reader (no Qt) |
| `icons.py`, `look.py` | drawn icons; colours (dark / light) and the style sheet (model B scaling) |
| `wire.py` | finds the library; names (`nfua-sound`, settings `nfua/sound`); copies the old settings folder once |
| `install.py` | launcher, `.desktop` (keywords mmsys.cpl, sound…), hicolor icons; no old names |
| `tests/fakepactl.py` | pactl / parec / paplay stand-ins, state from this PC's three cards, locked |
| `tests/all.sh` | everything: model, gui, light, theme file, fit (1366x768 at 100 %), processes, install, 2×40 quick starts |

Settings `~/.config/nfua/sound/settings.json` (theme, show_disabled, show_disconnected), state
`state.json` (profiles before Disable), `windows.json` (window places), `changes.log`. Icon cache
`~/.cache/nfua/sound`.

## Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-sound` (architecture all) under DIR and nothing
else (no folder move, no home folder; `packaging/package.toml` has the control fields): the code in
`/usr/lib/nfua/nfua-sound/` (no tests, docs, installer), `/usr/bin/nfua-sound`, the menu entry and the icons
drawn off screen by `icons.py` (the same bytes on every build). The packaged entry lists
`Categories=Settings;HardwareSettings;AudioVideo;Audio;` (desktop-file-validate wants AudioVideo with Audio);
the user install keeps its line. No autostart (on demand). The user install (`install.py`, `--undo`,
`--status`) is unchanged. Test: `tests/test_system_stage.py` (step `stage` of `tests/all.sh`).

## Move to the new names (NFUA phase 4, wave 1)

- Command, desktop file, window class, socket / lock: `nfua-sound`. A dialog still running under
  the old name is asked on its old socket when the new one has no listener (one restart).
- Settings: the old folder is copied once to `~/.config/nfua/sound` at every start (`wire.migrate`,
  copy only) and by `install.py`, which then renames the old folder to `<old>.migrated-<date>`
  (`--undo` puts it back). The old icon cache folder is left for the clean-up.
- Old names are never created (wave 2c, 2026-11-21): `install.py` makes no old-name command link
  or hidden menu entry; one still there is left alone (the coordinator removes them), and
  `--status` lists a moved-out one as "moved out (old name)", not as missing. Old names remain only
  as read fallbacks (old socket, old settings folder, old Listen tag, old variables).

## Not verified against the real server

The tests run on stand-ins only. Read-only `--list` / `--status` were run on the real server.
Not seen yet: the window on `:0`; real `parec --property=node.passive=true` keeping a suspended
sink asleep; a real `module-loopback` with `sink_input_properties` on pipewire-pulse; real
`set-card-profile` renaming sinks (as the stand-in does); `paplay --device` of `.oga` files.
