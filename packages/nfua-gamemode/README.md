# nfua-gamemode: Game Mode + frame-time bench

Started 2026-11-17 after CS2 kept losing focus. Answers one question: does freezing everything
else while a game runs make the game smoother on this PC? It does the freezing and measures it.

Not related to the separate Linux daemon of a similar name: this app never starts, calls or
replaces it (it only leaves that daemon running, like any other part of the session).

## What Game Mode does (Win+G, or the switch in the window)

- **Per app: Freeze, Lower priority or Leave alone** (the "While gaming" column; `tiers.py`):
  - *Freeze*: the app stops (0 % CPU, memory unchanged) and continues where it was. An app
    alone in its own systemd user unit (`app-<name>-N.scope`) is frozen with the unit's cgroup
    freezer (`systemctl --user freeze`/`thaw`: atomic, later children too, no stop signal seen);
    otherwise, or when that fails, SIGSTOP on its process tree (the window owner, climbed while
    the parent is the same app, plus all descendants).
  - *Lower priority*: the app keeps running on the last two CPUs of the "rest" half (its children
    too, also ones started later); an app with its own unit also gets `CPUWeight=idle` for this
    boot. Both are put back exactly. nice / SCHED_IDLE are not used: without root they cannot
    be undone.
  - *Leave alone*: untouched.
  - Defaults by what the app is: voice chat / messages, calls, music and media players,
    recording, downloads (desktop file Categories, else well-known names, Flatpak ids) and the
    Claude app are left alone; everything else is lowered. Freeze only when you choose it. The
    choice is kept per app (`tiers` in the settings; the old tick lists become tiers).
- **CPUs for the game** (CPUs tab: Automatic / Manual / Off; `topo.py` reads /sys, works on
  PHYSICAL cores: both threads of a core always go to the same side):
  - Intel hybrid: game on the P-cores, background on the E-cores (core types; else
    `cpu_capacity`; else two clear max-frequency clusters, 15 % apart or more).
  - AMD X3D (cache groups of different L3 size): game on the V-cache die; the `amd_x3d_vcache`
    driver's mode is shown read-only (changing it needs root).
  - several cache groups with the same L3 (this 5950X): game on the first (0-7), background on
    the others (8-15).
  - one cache group: more than 4 cores → the last core (both threads) is the background; 4 cores
    or fewer → no split (Manual still can).
  - Manual: tick the game cores in the CPU map (grouped by P/E or cache group), saved per machine
    (key = CPU model + CPU list). Ticking every core keeps the ticks; there is no split then (nothing is
    left for the background) and the reason line says to untick one. Off: no split. The old switch
    "split" off becomes Off.
  - Every other process of the user moves to the background CPUs, "Lower priority" apps to its
    last two cores (`sched_setaffinity` per thread, no root; root processes such as Xorg and the
    library's protected processes are never moved). Old masks are saved and put back; only
    threads started while Game Mode was on get all CPUs back (a mask the user set before is kept).
- **Never frozen**: the game (SteamGameId != 0, WINEPREFIX, or comm `cs2`), Steam and its runtime
  (`steam*`, `srt-*`, `pv-*`, `/.steam/`), the shell (every program of the shell's app table under
  its new or old name, everything run from the apps folder, the library's protected list, xfwm4,
  the xfce parts), sound (pipewire, wireplumber), D-Bus, the keyring, this app.
- **Left running at that moment** (shown as "left running now: …"): an app playing sound (an
  uncorked output stream), using the microphone / recording (any input stream), or holding the
  clipboard (CLIPBOARD / PRIMARY owner via the X-Resource extension: a frozen owner makes every
  paste wait). Apps run by an interpreter are named by their script, not "python3".
- Turns itself off when the game quits (watcher unit `nfua-gamemode-watch`, every 2 s; also gives
  game threads started later their half). `nfua-gamemode --off` always works, from anywhere.

## Feedback and focus assist

- "Show on screen when Game Mode turns on or off" (default on): Win+G, `--on/--off`, the launch
  wrapper, the automatic mode and "the game quit" show `nfua-osd text "Game Mode on" --sub "1 app
  frozen · 2 lowered · game on CPUs 0–7" --icon nfua-gamemode` when the OSD has its text panel
  (probed with `nfua-osd text --help`), else a transient notification.
- "Turn on focus assist while Game Mode is on" (default on): the watcher calls the Notification
  Center's `HoldFocusAssist("Game Mode")` (new name `io.github.nfuaos.ActionCenter1`, then the old
  ones) and `ReleaseFocusAssist` at the end; the hold belongs to the watcher's bus connection, so a
  crash releases it. Until the Notification Center has these methods nothing happens.

## Background jobs (tab; every one off by default)

While Game Mode is on it can also pause chosen user timers (`systemctl --user stop`, started
again afterwards; only the active ones), Search's background indexing (its own socket API; left
alone when you paused it yourself) and qBittorrent's running torrents (its Web API on localhost,
needs "Bypass authentication for clients on localhost"; only the running ones are stopped and
exactly those started again). What was paused is kept in the state, so `--off` from anywhere
resumes it. In a test each job reaches only the test's own stand-in (`jobs.py`).

## The watcher's cost

A known process costs one read of its stat line per tick (its name, command line and environment
are cached); a process younger than 10 s is read in full (exec keeps the start time); only threads
not placed before get their CPU mask checked; a full pass every 30 s or when the games change;
the state file is written only when something changed. Measured on the test bench with about 400
processes of the user: a quiet tick about 620 reads / 0 mask reads / 12 ms against 1670 reads for
a scan without the cache.

## Safety net (nothing stays frozen)

- The watcher is a supervisor (`--watch TOKEN`) with the loop as its child (`--watch-loop`): the
  loop dies → the supervisor turns Game Mode off; the supervisor dies (even SIGKILL) → the loop
  gets SIGTERM (parent-death signal) and turns it off; both killed → the unit's `ExecStopPost`
  (`--off-token`) does. Only the watcher whose token is in the state may end Game Mode, so
  stopping an old watcher never ends a newer Game Mode. The window starts a new watcher when the
  running Game Mode has none.
- Turned off when the screen is locked (logind `LockedHint` of the graphical session; option
  "Turn Game Mode off when the screen is locked", on by default), when the session signs out (Xfce
  session manager `StateChanged` to shutdown: a frozen app would never answer "save yourself" and
  sign-out would hang), and before shutdown / sleep (logind `PrepareForShutdown` /
  `PrepareForSleep`, with a delay inhibitor held while Game Mode is on).
- A notification after an hour on without a game (`remind_after_min`, 0 = never), again every hour.

Places (`nfua_common.paths`): state `$XDG_RUNTIME_DIR/nfua/gamemode/state.json` (frozen pids,
saved masks), mode journal `~/.local/state/nfua/gamemode/modes.log`, settings
`~/.config/nfua/gamemode/settings.json`, logs `~/.local/share/nfua/gamemode/logs`.

### During the rename (until phase 4)

- The first start copies the old folders (config, data with the logs, state, runtime) to the new
  places once (`paths.migrate`, copy, never move); the old copies stay.
- The state is also written to the old runtime folder: the taskbar's Start logo still watches that
  file for its green "game" state. `off` / `--toggle` also undo a state that is on only there.
- MangoHud recordings that still land in the old logs folder (a launch option copied before the
  rename) are copied into the new folder when the runs are read. Copy the new launch option from
  the window to stop that.
- `install.py` creates no old name (rename phase 4, wave 2c, 2026-11-21): an old command link or
  old menu entry that is still there is left alone (the coordinator's cleanup removes them). Old
  names are only read (old config folders), from `nfua_common.apps`, never written here.

## On and off with the game

- **Launch wrapper**: Steam launch option `~/.local/bin/nfua-gamemode --run %command%` (`/usr/bin/nfua-gamemode` from the package; the
  window's Copy button gives the full line, with the MangoHud part). Game Mode turns on when the
  game starts (unless it is on already: then it is left on afterwards) and off when the game
  ends, crashes or is stopped; signals reach the game and its exit code is passed on. Several
  wrapped games: off after the last. The wrapped game is marked `NFUA_GAMEMODE_GAME=1`, so it is
  "the game" even without Steam's variables. Wrapper killed: the watcher still ends Game Mode
  when the game quits.
- **Marker for other launchers**: every child of `--run` gets `NFUA_GAMEMODE_GAME=1` and
  `NFUA_GAMEMODE_WRAPPER=<wrapper pid>`. A launcher (the Game Library) that sees
  `NFUA_GAMEMODE_GAME=1` does not add its own Game Mode wrapper. A `--run` started inside
  another one while that outer wrapper still runs just runs the game (exec): no second
  registration, no second on / off. A marker whose wrapper is gone does not count.
- **Automatic mode** (option "Turn Game Mode on by itself when a game starts", off by default):
  `--auto`, started at once and at sign-in by `~/.config/autostart/nfua-gamemode-auto.desktop`
  (written / removed by the option; `install.py --undo` switches it off). Every 3 s it reads only
  processes it has not seen before. A game while Game Mode is off turns it on; when you turn Game
  Mode off during a game, it stays off for that game. One copy per user.

## The bench

Frame times come from **MangoHud** (`sudo apt install --no-install-recommends mangohud`: Ubuntu
universe, 3 packages, about 1.7 MB download; the recommends would add matplotlib and 30 more).

The **Benchmark** tab: runs of one game at a time (picker), per measure Normal and Game Mode as
mean ± spread, the change in %, and a verdict: *better* / *worse* when the difference is more than
twice its standard error, *within noise* when not, *needs 2+ runs of each* before that. A
**guided comparison** alternates Normal and Game Mode runs (Normal first, N of each); "Set up the
next run" switches Game Mode to what the next run needs, and the launch wrapper / automatic mode
keep Game Mode off for a guided Normal run. Selecting a run shows its frame-time chart (median and
stutter lines).

**Run labels**: every run has a label. Normal and Game Mode are built in (set from the mode journal,
or by hand); any other text is a free label ("cap 156", "V-Sync on", "power 200 W"): right-click a
run > Label…, or the Label field of "Add a result…". "Compare [label] against [label]" next to the
game picker compares any two labels with the same means, spread and verdict (default Game Mode
against Normal). A free-labelled run keeps its journal mode but counts only under its label, also
in the guided comparison. Stored in `labels.json` / `manual.json` as before (old files read
unchanged). `mangolog.labels()`, `compare(runs, game, a, b)`, `set_label()`, `set_manual_label()`,
`add_manual(..., label=)`, `label_title()`, `clean_label()`.
CS2 launch option (the window has a Copy button; `nfua-gamemode --launch-option`):

    MANGOHUD=1 MANGOHUD_CONFIG=read_cfg,no_display,output_folder=<home>/.local/share/nfua/gamemode/logs,log_duration=60,toggle_logging=Shift_L+F2,log_interval=0 <home>/.local/bin/nfua-gamemode --run %command%

`read_cfg` first makes MangoHud also read `~/.config/MangoHud/MangoHud.conf` (Performance Presets
writes its live `fps_limit` there). In the game Shift+F2 records 60 s. Each log is marked Game Mode or Normal from the journal at its
start (right-click to change; `*` = marked by hand). The window shows per run: average FPS,
1 % / 0.1 % low (average fps over the slowest 1 % / 0.1 % of frames), worst frame, stutters
(frames over 2x the median), and the mean change Game Mode vs Normal. Results from elsewhere
(e.g. a benchmark map's console line) can be typed in with "Add a result…".

## Commands

`nfua-gamemode` (window) · `--toggle` · `--on` · `--off` · `--run CMD...` · `--status [--json]` ·
`--list` (plan, JSON) · `--results` (JSON) · `--launch-option` · `--auto` (internal) ·
`--get KEY` / `--set KEY=VALUE` (or `KEY VALUE`) / `--keys [--json]` (for other programs such as
Settings and Performance Presets; today `cpu_mode` = auto | manual | off, exposed in `--status` as
both `settings.cpu_mode` and top-level `cpu_mode`, while `split` remains the live boolean split
state; applies the next time Game Mode turns on; an open window follows it and keeps it).

## Icons

One slot, `gamemode.app` (`assets/slots.json`): window icon, task bar button, menu entry
(hicolor PNGs 16-128): the user's icon set "Apps & Admin Tools Carbon Unified", picture `app-gamemode` (CC0).
`icons/app/` carries the set's exact PNG per size and its SVG (`icons/app/SOURCE.txt` = sha256 +
origin), `appicon.py` loads them for the window and install.py copies them byte for byte
(`tests/appicon_test.py`).

## Safety

A Claude session (CLAUDE* in the environment) and a test harness without a test root only plan:
nothing is stopped or moved. Tests (`tests/all.sh`) use stand-in processes under
`NFUA_GAMEMODE_TEST_ROOT` = the test's own pid and only touch its descendants; a private Xvfb,
D-Bus, HOME and runtime folder.

## Install

`python3 install.py` (launcher `nfua-gamemode`, menu entry "Game Mode", icon, Win+G hotkey; no
old-name command or menu entry), `--undo`, `--status`.

**Package (NFUA OS, M3): Game Mode is OFF after the install.** `install.py --system --destdir DIR`
stages the package `nfua-gamemode` (architecture all; `packaging/package.toml`) under DIR only: the code
in `/usr/lib/nfua/nfua-gamemode` (no tests, packaging, install.py), `/usr/bin/nfua-gamemode`, the menu
entry and the carried icon PNGs byte for byte. No sign-in entry, no unit, nothing enabled: nothing is
frozen, lowered or moved to other CPUs until the user turns Game Mode on (Win+G, the window's switch,
the launch option, or the automatic mode the user ticks, which writes the user's own sign-in entry).
Win+G is a `[[hotkey]]` row (`<Super>g` -> `nfua-gamemode --toggle`) for the session's shortcut table,
not an xfconf edit. The launch option and the automatic mode's entry name
`~/.local/bin/nfua-gamemode` as before; when the code runs from the package folder
`/usr/lib/nfua/nfua-gamemode` and the account has no own launcher they name `/usr/bin/nfua-gamemode`
(`core.launcher_path`; before, an installed system's launch option named a missing file). The user
install above is unchanged (test `tests/system_stage.py`: the same files, texts, words and xfconf calls
as 7769904, the last commit before the package mode, through a stand-in xfconf-query).
