# Win10 Action Center

A Windows 10 style Action Center for Xfce 4.20 on X11, written in PyQt6. It is also the
desktop's **notification server** (`org.freedesktop.Notifications`): it draws Win10
popups ("toasts") and keeps the history. The panel opens at the right edge (in place, no
slide animation): header, volume, now playing, the notifications, and at the bottom (as in
Windows 10) the quick action tiles with "Collapse / Expand" above them and the brightness slider under them.

- **Super+A** (Xfce custom shortcut) or the Action Center button at the right end of the
  Win10 taskbar (`win10taskbar`) opens and closes it.
- **Esc**, Super+A again, or a click outside close it.
- The taskbar button shows the unseen count from the D-Bus property `Unseen` (see D-Bus).
  The daemon's own tray icon is off (`"tray_icon": true` brings it back).

## Layout and behaviour (v2, 2026-11-13)

v2 keeps the Win10 look and adds the best parts of other notification centres: iOS-style
stacks, "deliver quietly", scheduled focus and a now-playing card; GNOME-style media
controls, per-app volume and output switch; Windows' quick actions and sliders. The v1
files are in the git history (`git log -- backup/before-v2-2026-11-13`).

Top to bottom:

- **Header:** clock and date; room climate from the user's own Home Assistant (temperature,
  humidity, CO2 sensors named in `home-assistant.json`, see below; amber from 1000 ppm; read at
  most once a minute, only when the panel opens; nothing without that file); Collapse/Expand
  (one row of tiles or all, remembered).
- **System load line** (third header row, 2026-11-14): "CPU 12 %  RAM 31 %  GPU 5 %", read
  every 2 s only while the panel is open (`tiles.system_load`: /proc/stat, /proc/meminfo,
  `nvidia-smi`). Click = Task Manager on its Performance tab (`win10taskmgr --show
  performance`). The gear menu has "Task Manager" too.
- **Tiles** show the real state and switch it. Blue = on. Right-click: Go to Settings, Edit
  quick actions (X = unpin, drag to reorder, "+ Add" brings back unpinned ones, "Done"
  saves `"tiles"`). Right-click **Focus assist**: for 30 min / 1 h / 2 h / until 8:00.

| tile | reads | does |
|---|---|---|
| Compositor | xfconf `xfwm4 /general/use_compositing` | sets it (same switch as F12); settings: `xfwm4-tweaks-settings` |
| Ventilation (+ CO2 ppm, amber from 1000; unpinned, "+ Add") | the Home Assistant entity `"switch"` of `home-assistant.json` and its optional `"co2"` sensor (token read from `"token_file"` per request, never printed); unavailable without the file | `<domain>.turn_on/turn_off` of that entity |
| Focus assist (+ "until 15:30") | our switch, or an app's `Inhibit()` on our server | holds toasts back (critical ones still show); settings: `win10settings --page notifications` |
| Microphone / "Mic muted" | `wpctl get-volume @DEFAULT_AUDIO_SOURCE@` | `wpctl set-mute`; settings: `win10sound --tab recording` (the Sound dialog, Recording tab) |
| Screen snip | - | closes the panel, then `nfua-snip` (the package's command) if it is installed, else `snip` (`~/.local/bin/snip`) |
| Screen off | - | closes the panel, then `~/.local/bin/screen-off-keyonly` |
| Clipboard | - | closes the panel, then `~/.local/bin/win10clipboard --show` (Win+V history) |
| All settings | - | `win10settings` (Windows 10 Settings) |
| Brightness 100 % / 60 % (unpinned; "+ Add") | DDC/CI | `~/.local/bin/brightness-toggle` |

**Home Assistant** (Ventilation tile + header climate): the user's own, untracked
`~/.config/win10actioncenter/home-assistant.json` (next to `config.json`; `WIN10AC_HA` overrides).
Missing or broken file = no Home Assistant: the tile shows as unavailable and the header has no
climate line. Read on each panel open / click, so edits apply without a restart.

```json
{"urls": ["http://<ha-host>:<port>"],
 "token_file": "~/.config/homeassistant/token",
 "switch": "fan.living_room", "title": "Ventilation",
 "co2": "sensor.room_co2", "temperature": "sensor.room_temperature", "humidity": "sensor.room_humidity"}
```
`urls` are tried in order; `token_file` defaults to `~/.config/homeassistant/token`; every entity
key is optional.
| Task Manager (unpinned; "+ Add") | - | `win10taskmgr --show` |
| Search (unpinned; "+ Add") | - | closes the panel, then `win10search --show` (Win+S flyout) |

- **Brightness slider:** the monitor's real brightness over DDC/CI (`ddcutil setvcp 10`
  on the bus `brightness-toggle` remembers, under its lock). Drag, click or wheel (5 per
  notch); writes are coalesced (one at a time, newest value only). Click the sun = the
  Alt+Q toggle (100 / 60).
- **Volume slider:** drag, click or wheel (2 % per notch); click the speaker to mute. The
  chevron opens the **mixer**: output devices (click = make it the default and move the
  playing streams there) and one slider per app playing sound (click the name = mute).
  `audio.py`, `pactl`. A greyed slider (no brightness control, no output device) and its
  icon take no click, drag, wheel or hover.
- **Short screens** (1366x768, 1280x800 at 100 %; `Panel.fit()`): when the blocks would reach
  each other, the longer of the mixer's lists and the Connect pane's devices loses rows (outputs
  down to 2, apps and devices down to 1; the label says "Apps (2 of 5)"), then the Now playing card
  steps aside while a pane is open; opening the mixer closes the Connect pane and back when both
  do not fit. The tall panel (1080p, 4K at 200 %) keeps every place (`tests/test_fit.py`).
- **Now playing** (only while a player exists): cover, title, artist, player name;
  previous / play-pause / next; click the card = bring the player up. MPRIS over D-Bus
  (`media.py`); a playing player wins over a paused one; covers from `http(s)` are cached in
  `~/.cache/win10actioncenter/art/`.
- **Notifications row:** "Undo" (8 s after anything was dismissed), "Clear all", gear.
  Gear menu: Turned-off apps, Quiet apps, Focus assist (timers / off), "Show N reminders
  now", toasts over full-screen windows, toasts for low-priority notifications, Edit quick
  actions.
- **Notifications:** grouped by app, newest at the very bottom; a short list sits at the
  bottom, a long one opens scrolled to the newest.
  - **Stacks:** an app with more than 2 notifications shows the 2 newest and an "N older"
    row; click it to open the stack ("Show less" closes it). The header shows the count.
  - Card: picture, title, up to three lines, time ("14:05", "Yesterday", weekday, date);
    a red stripe for critical ones; a **progress bar** when the app sends the `value` hint
    (downloads, copies; updated in place through `replaces_id`).
  - Click a card: its default action (`ActionInvoked`); if the app doesn't come forward
    within 350 ms its window is brought up (sender's pid, then WM_CLASS) or it is started
    from its desktop entry. The card is removed, as in Windows.
  - Extra actions ("Reply" ...) are buttons on the card. A long card has a chevron: 30
    lines + its links as clickable rows (`xdg-open`).
  - **Dismiss:** hover X, middle-click, drag the card to the right (110 px), or Delete. A
    group header's X clears the app. Everything dismissed can be brought back with
    **Undo** for 8 s; the app is told (`NotificationClosed` reason 2) only after that.
  - **Right-click a card:** Dismiss, Remind me (in 10 minutes / in 1 hour / tomorrow at
    9:00), Copy text, Open <link>, Clear all from the app, Deliver quietly, Turn off.
  - **Remind me:** the notification is hidden (kept in `history.json`, survives restarts)
    and comes back at that time as the newest one, with a toast and a small clock mark.
    "Clear all" leaves pending reminders alone.
  - **Deliver quietly** (config `quiet`): the app's notifications go to the history
    without a toast (critical ones still pop up).
- **Hand-over to Windows 10 Search** (2026-11-14): while a filter is typed, Enter with
  nothing selected, or the "Search PC" link in the Notifications row, closes the panel and
  opens the Win+S flyout with that text (`win10search --query TEXT`).
- **Keyboard:** type to filter (title, text, app name; Backspace edits, the filter looks
  inside stacks), Up/Down select (Up starts at the newest), Enter opens, Delete dismisses,
  Esc clears the filter and then closes, PgUp/PgDn/Home/End scroll. Shortcuts are handed
  on to the desktop (see below).
- Every click answers at once (optimistic), then a re-read confirms it. Everything is read
  after the first frame in worker threads; while open, tiles, player and mixer are re-read
  every 2 s. Nothing is polled while the panel is closed.

**Focus assist timers:** with a timer the tile shows "until HH:MM" and switches itself off
(also if the time passed while the PC was off). When focus assist ends and notifications
were held back, one toast says how many; clicking it opens the panel.

## Popups

- Look (redesigned 2026-11-13; the old one is in `backup/before-toast-redesign-2026-11-13/`):
  372 px wide with rounded corners, a dark header band with app icon and name, "+N" when
  more are waiting and an always-visible X (the band is red for critical ones), picture,
  title (2 lines), body (3 lines), progress bar, action buttons (the first one in accent
  blue). Nothing moves (a time-left line was tried and removed the same day).
- The corners are cut with the X Shape extension in device pixels (`xwin.round_shape`):
  Qt's `setMask` works in logical pixels, which at 200 % gives 2-pixel stair steps. Without
  a compositor the edge cannot be antialiased, so it is 1-pixel steps with a solid border
  (a 2 px pen centred on the edge). The shape is applied on every show, because Qt may
  recreate the X window. Offscreen (tests) falls back to `setMask`.
- Bottom right above the taskbar, newest at the bottom, up to 3 at once (the rest wait in
  a queue of 30).
- Click = default action (removed from the Action Center), a button = that action, X or
  middle-click = hide (stays in the Action Center), right-click = Hide / Remind me /
  Deliver quietly / Turn off all notifications for the app.
- Time on screen: `"toast_ms"` in the config (5000 = the default; set back from 3000 on 2026-11-13).
  Critical and resident ones stay until dismissed. Hovering keeps a toast up.
- No toast while the panel is open, while Focus assist is on (critical still shows), for
  quiet apps, over a full-screen window (`"toasts_over_fullscreen"`), for low urgency
  (`"low_urgency_toasts"`), or for apps whose popups are off in `notifyrc`
  (`ShowPopups=false`, see below).
- `sound-file` / `sound-name` hints are played with `pw-play` (names looked up in the
  freedesktop sound theme), not with `suppress-sound`.

## The notification server (`notifserver.py`)

Spec 1.2: Notify (replaces_id keeps the id), CloseNotification (reason 3), GetCapabilities,
GetServerInformation ("Win10 Action Center"), Inhibit/UnInhibit, signals
NotificationClosed and ActionInvoked. Reasons: 1 only when the app gave a timeout
(otherwise it stays in the history), 2 when dismissed here or after an action on a
non-resident one. The name is requested without queueing; if another server holds it, it
retries every 2 s for a minute and logs "is held by".

Start: autostart `~/.config/autostart/win10actioncenter.desktop` (`run.py --daemon`) and the
user D-Bus activation file `~/.local/share/dbus-1/services/org.freedesktop.Notifications.service`
→ `notifications-activate` → `run.py --daemon`. It wins over the system's xfce4-notifyd
file, so a notification sent before the autostart ran (or after a crash) starts the Action
Center (~175 ms), not xfce4-notifyd. xfce4-notifyd's own autostart is hidden
(`~/.config/autostart/xfce4-notifyd.desktop`, `Hidden=true`).

What happens to notifications:

- Expired toasts stay in history; ones the app revokes (CloseNotification) are removed.
- `transient` notifications are skipped.
- Low-urgency ones are kept (`"keep_low_urgency": false` drops them).
- History: `~/.local/share/win10actioncenter/` (folder 0700, files 0600): `history.json`
  (up to 300 entries, atomic writes debounced 400 ms, a damaged file kept as `.corrupt`,
  every field type-checked on load) and `img/<uid>.png` (pictures copied in, at most 96 px,
  since apps delete their temp files and `image-data` only exists in the message).

## Turned-off apps

"Turn off all notifications for <app>" puts the app in the config's `"muted"` list: its
notifications are cleared, new ones are kept out of the history and closed at once. It
works for any app, with or without a desktop entry (`notify-send` scripts too).

`~/.config/win10actioncenter/notifyrc` (INI; `WIN10AC_NOTIFYRC` overrides the path) holds the
per-app switches. On start, if it is missing and the old-named `~/.config/plasmanotifyrc`
exists, its content is moved over once and the old file deleted; after that the old name
is never read. The Action Center reads it:
apps with `ShowPopups=false` get no toast, apps with `ShowInHistory=false` are skipped,
and apps with both appear in Manage notifications → Turned-off apps. Who writes it: the
Settings app (`win10settings`, page Notifications & actions, `pages/system.py`) and the
Action Center itself ("Turn on" below). The Notification Area Icons window and the taskbar do
**not** write it (as of 2026-11-14 no code there does).
"Turn on" removes the app from `muted` and drops its two `=false` lines from that file
with a plain text edit (`_clear_tray_app`).

## Settings from other programs (`--status` / `--get` / `--set`)

```
run.py --status                 JSON: running, pid, visible, unseen, entries + every key below
run.py --get KEY                one value as JSON
run.py --set KEY VALUE          or --set KEY=VALUE, or --set K1=V1 K2=V2 (all or nothing)
run.py --keys [--json]          the key table (README form; --json: kind, default, help, choices)
```

`--keys` needs no screen and no running daemon (exit 0 at once, also with `DISPLAY` unset); the
installed launcher `nfua-actioncenter` (client.c) passes it on to run.py like `--status` (audit
H-30, 2026-11-26: the launcher refused it with exit 2).

Built on `win10common.cli` (key table `options.KEYS`; `focus_assist`, `tiles`, `muted`,
`quiet` are `cli.Custom` keys with their own parsers). `--status` is read only and answers in
well under a second, also with the daemon stopped (`"running": false`, values from
`config.json`); it stays **flat** (every key at the top level, next to running, pid, visible,
unseen, entries): the Settings app reads that shape. `--set` validates; a running daemon
applies it at once through the same methods as its own menus (socket `SET KEY "VALUE"` /
`SETMANY {...}`), saves the changed keys only and prints the new value; with the daemon
stopped only that key of `config.json` is changed (locked, atomic; other keys stay).
Exit codes as in every shell app: 0 done, 1 refused (unknown key, bad value), 2 usage; one
line on stderr. Socket `STATUS` answers in the library's form (`{"running", "pid", visible,
unseen, entries, "settings": {...}}`); `run.py --status` flattens it.

`config.json` is written key by key (`config.save_changes`): what the daemon did not change
stays as the file has it, so an outside change made while it runs survives. A broken file
is replaced by the daemon's state at its next save (kept as `config.json.broken`).

| Key | Values | Default | What it does |
|---|---|---|---|
| `toast_ms` | 0 or 1000-60000 | 0 (= 5000) | time a toast stays on screen |
| `keep_low_urgency` | true / false | true | keep low-urgency notifications in the history |
| `toasts_over_fullscreen` | true / false | false | toasts over a full-screen window |
| `low_urgency_toasts` | true / false | false | toasts for low-urgency notifications |
| `tray_icon` | true / false | false | own tray icon (created / removed at once) |
| `tiles` | JSON list or `a,b,c` of tile ids: settings network dnd snip compositor ventilation mic screen_off clipboard brightness taskmgr search | the first eight | pinned quick actions, in order |
| `muted` | JSON list of `[key, name]` or keys | [] | turned-off apps (removing one turns it on, also in `notifyrc`) |
| `quiet` | JSON list of `[key, name]` or keys | [] | delivered quietly: history, no toast |
| `focus_assist` | `off`, `on`, `+MIN` (1-1440), `HH:MM`, unix time (next 7 days) | off | focus assist; shows as `{"on", "until"}` |

Times on cards, the header clock and "until" on the focus assist tile follow the shell's
Region setting (`win10common.fmt.time`, weekday names `fmt.strftime("%a")`); with today's
setting (dates `system` = uk_UA) they read as before (`14:05`, `пн`). The header's long date
and dates older than a week (`dd.mm.yy`) keep their own form for now (a follow-up: their text
would change).

Not exposed: `collapsed`, `seen_uid`, `v` (internal state), `xfce_button` (a panel plugin
id from the old Xfce panel). Per-app `ShowPopups`/`ShowInHistory` stay in `notifyrc`.

## D-Bus activation and private test buses

`~/.local/share/dbus-1/services/org.freedesktop.Notifications.service` starts the daemon
when an app notifies and none is running (after a crash, or before autostart). Any
`dbus-run-session` that reads the user's service folder can use that file too, so
`run.py` refuses to start (exit 3, nothing read or written) when its bus
(`DBUS_STARTER_ADDRESS`, else `DBUS_SESSION_BUS_ADDRESS`) is not `/run/user/UID/bus` or
`XDG_RUNTIME_DIR` is not `/run/user/UID`, unless `WIN10AC_DATA` **and** `WIN10AC_CONFIG`
point at a private history and config (our own tests). Other projects' tests that use
`notify-send` should give their bus a private `XDG_DATA_HOME` (or own their own
`org.freedesktop.Notifications` stub) so nothing is activated at all.

## D-Bus

`net.local.ActionCenter` `/ActionCenter`, interface `net.local.ActionCenter`:

- properties `Unseen`, `Total`, `FocusAssist` (effective), `Visible`, `FocusAssistHolds` (`as`, the
  `who` of every hold), with `PropertiesChanged`;
- methods `Toggle`, `Show`, `Hide`, `HoldFocusAssist(s who) -> u cookie`, `ReleaseFocusAssist(u cookie)`.

**Focus assist holds** (2026-11-19, for Game Mode): while at least one hold exists, focus assist is
on exactly like the user's own (toasts held back, critical ones still show, one "Focus assist is
off" summary when the last reason goes). Effective = the user's own setting OR an app's
`Inhibit()` OR any hold. Holds never write the user's setting (`--get focus_assist` keeps showing
the user's own value; STATS has `focus_holds`, `dnd_own`). A hold belongs to the caller's unique bus
name: only it can release the cookie, and when it leaves the bus (quit, crash, kill) its holds go
at once (`QDBusServiceWatcher`). The Focus assist tile shows "On (Game Mode)" while only a hold
keeps it on; a click there (and the tray menu entry) toggles the user's own setting only.
Tests: `tests/test_holds.py` (real daemon on the private bus, holder processes killed / quit).

The Win10 taskbar's Action Center button follows `Unseen`. The daemon also runs
`xfce4-panel --plugin-event=<xfce_button>:refresh:bool:true` on count changes (config
`"xfce_button"`; the taskbar answers it through its xfce4-panel compatibility name).

## Global shortcuts while the panel is open

The panel holds the keyboard (Esc, Delete, scrolling keys, click-outside-closes). An active
grab hides keys from passive global shortcuts (Xfce's), so any key the panel has no use for
is handed on: a combination with Ctrl, Alt or Super, F-keys, Insert, Pause, ScrollLock,
Menu, media and volume keys close the panel (keyboard released first) and are replayed with
XTest 25 ms later with the original modifiers. Plain letters, arrows, Esc, Delete,
PgUp/PgDn stay with the panel; Super+A closes it; Print isn't forwarded (Snip's watcher
sees it through any grab). A held key is released and pressed anew; nothing is left stuck
(checked with XQueryKeymap in the tests). Taking keyboard focus without a grab was tried
and rejected: the window manager's later activations carry older timestamps, so a clicked
notification could no longer bring its app forward.

## Crash and stability

- Unhandled Python exceptions (also in Qt slots, which PyQt6 would turn into an abort) are
  logged and the daemon carries on; native crashes leave a stack in
  `~/.cache/win10actioncenter-faulthandler.log`. One bad notification is logged and skipped.
- SIGTERM/SIGINT/SIGHUP quit cleanly (name released, history saved); further signals
  during shutdown are ignored (a second SIGTERM used to kill it mid-teardown; found by the
  stress test 2026-11-13).
- Text wrapping is bounded: binary-search line breaks, never measuring a string much
  longer than a line, and a 30 ms budget after which it cuts by character count (a
  4000-character word once froze the daemon for 17 s).

## Files

| file | what |
|---|---|
| `actioncenter.py` | daemon: socket, intake, actions, tiles plumbing, D-Bus wiring |
| `notifserver.py` | `org.freedesktop.Notifications` server |
| `panel.py` | the panel: one custom-painted widget, placement, hit testing |
| `toasts.py` | the popups |
| `store.py` | history on disk (no Qt) |
| `tiles.py` | every tile's read/activate, brightness, room climate; stubs for tests (`WIN10AC_STUB`) |
| `media.py` | MPRIS players (now playing), no Qt |
| `audio.py` | per-app volume and output devices (`pactl`), no Qt |
| `dbus_service.py` | `net.local.ActionCenter` |
| `crisp.py` | hard-pixel text in the shell's UI font (`nfua_common.fonts` role "ui"; device pixels, hinted, no antialiasing), cached |
| `icons.py` | own line icons drawn with QPainter (no icon font, no third-party artwork) |
| `appicon.py`, `icons/app/` | the app's own icon, theme name `win10actioncenter` (before: the generic `preferences-desktop-notification`): the user's set "Apps & Admin Tools", picture `app-actioncenter` (CC0), the set's exact PNG per size + SVG (`SOURCE.txt` = sha256 + origin); slot `actioncenter.app` in `assets/slots.json`; install.sh's icon step `appicon.py --install` copies them into hicolor 16-256 byte for byte; used by the autostart entry and the app's own toasts (`tests/appicon_test.py`). The tray bell stays a drawn status glyph. |
| `xwin.py` | ctypes Xlib: active window, find an app's window, full screen, key replay (raising: `win10common.x11.activate`) |
| `options.py` | library path lines, socket path, the `--status/--get/--set` key table (no Qt) |
| `run.py` | Python launcher (`--daemon`, `--toggle`, `--quit`, `--stats`, `--restart`, hooks) |
| `client.c` | `~/.local/bin/win10actioncenter`, the Super+A launcher (~1 ms; starts `run.py` when no daemon answers) and the one command for other apps (hook options go to run.py, unknown ones exit 2) |
| `notifications-activate` | D-Bus activation helper |
| `install.sh` | installs launcher, shortcut, autostart, activation file; `--undo` removes them |

## Install / undo

`install.sh`: builds `~/.local/bin/win10actioncenter`, binds Super+A
(`xfce4-keyboard-shortcuts /commands/custom/<Super>a`), writes the autostart entry, the
D-Bus activation file and the hidden xfce4-notifyd autostart, and (re)starts the daemon with
`run.py --restart`. `install.sh --undo` removes all of it; xfce4-notifyd is then started by
the next notification.

After code changes:

```
python3 <repo>/run.py --restart
```

It asks the running daemon to quit (it saves the history and releases
`org.freedesktop.Notifications`), waits until it is gone, starts a clean one as the user unit
`win10actioncenter` (Restart=on-failure) with the desktop session's environment
(`win10common.restart`: never a Claude shell's variables) and waits until it answers; exit 0,
or 1 with the reason. Notifications sent in the gap D-Bus-activate the new daemon instead.
Single instance: `win10common.instance.lock` (`$XDG_RUNTIME_DIR/win10actioncenter-UID.lock`)
and the socket server `QtLineServer` on `$XDG_RUNTIME_DIR/win10actioncenter-UID.sock`
(`WIN10AC_SERVER` overrides; client.c reads the same variable).

The log is `~/.cache/win10actioncenter.log`.

### Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-actioncenter` (amd64) under DIR and
nothing else (no home folder, no xfconf, no daemon restart; `packaging/package.toml` has the
control fields and the Super+A row of the session's shortcut table). Staged: the code in
`/usr/lib/nfua/nfua-actioncenter/` (without tests, docs, `backup/`, `shots/`, `xfce/`, the
prebuilt `client`), `/usr/bin/nfua-actioncenter` built from `client.c` with
`RUN_PY=/usr/lib/nfua/nfua-actioncenter/run.py`, the hidden menu entry, the sign-in entry
`/etc/xdg/xdg-nfua/autostart/nfua-actioncenter.desktop` (`OnlyShowIn=XFCE;`, NFUA session only),
the session activation file `/usr/share/dbus-1/services/org.freedesktop.Notifications.service`
(-> `notifications-activate`) and the carried icon PNGs in hicolor. The package conflicts with
xfce4-notifyd and provides `notification-daemon`, so the stock daemon's Hidden=true copy of the
user install is not needed. Plain `install.py` does nothing (exit 2): the user install on a
development PC stays `install.sh`. Test: `tests/test_system_stage.py`.

## Tests

`tests/all.sh` (~5 min) runs everything, each file inside the shared harness
`w10_hidden` (win10common: throwaway HOME, private runtime folder, private D-Bus, private
hidden screen); nothing touches the real compositor, brightness, Home Assistant, audio, the
switch file or `:0`.

- `test_offscreen.py` (112): store, markup, text wrapping, intake (transient, urgency,
  image-data, image-path, icon names, replaces, revoke vs. expire, ShowInHistory), panel
  layout/hit tests/clicks, every tile against stubs, focus assist, volume, keyboard,
  300-entry speed, icons. Offscreen (`QT_QPA_PLATFORM` set unconditionally, `DISPLAY`
  dropped), private temp folder, `XDG_CURRENT_DESKTOP=XFCE`.
- `test_features.py` (63): toasts (stacking, queue, X, buttons, click, revoke, replace,
  critical, low urgency, panel open, focus assist, ShowPopups=false, sounds), links and
  expandable cards, tile editing, CO₂, turned-off apps, which keys are forwarded.
- `test_fit.py` (17): no fixed block overlaps another on 728 / 760 / 680 / 1040 px high panels
  (mixer, Connect, media, tiles: 192 states each), "(k of n)" labels, the mixer / Connect flyout rule,
  the 1040 px places pinned, greyed sliders take no click.
- `test_b2.py` (19): fonts by the shell's "ui" role (a private roles file picks another family: panel, toasts and menus follow); a `&` in an app name, a link or a tile title shows in the gear, card, toast, "+ Add" and tray menus; the tray menu takes the current mode's style at a live Dark <-> Light switch and when it opens
- `test_v2.py` (84): Task Manager / Search hand-over, the toast look (shape, "+N"), settings migration, header reads, brightness slider (click, drag),
  now-playing buttons, mixer (output switch, app volume, mute), stacks, progress bars,
  filter, keyboard selection, undo (single, Clear all, expiry tells the app), middle-click,
  swipe, remind me later, deliver quietly, focus timers + summary toast, STATS geometry,
  menus, speed with 300 stacked entries. Stubs: `media.json`, `mixer.json`, `glance`,
  `brightness.value` in the stub folder.
- `test_options.py` (35): `--status` / `--get` / `--set` with the daemon stopped and
  running (every key, bad values, removal from `muted`, several keys at once, exit codes,
  flat status), an outside change of `config.json` survives the daemon's next save,
  `--restart` (recorded by `win10common.restart`'s test mode, never systemd), four starts at
  once leave one daemon, and the private-bus start guard.
- `test_xfce.py` (11): turning an app off and on, focus assist, the compositor and settings
  tiles against a fake `xfconf-query`, clean quit.
- `stress.py` (45, on the harness's private bus): a hostile client calls the daemon's
  `Notify` with malformed hints of every type (broken image-data, fifo / `/dev/zero` /
  directory image paths, wrong-typed urgency/pid/desktop-entry, 1 MB bodies, markup bombs,
  emoji/RTL/combining text, 20000 actions, self-replacing ids), a 3000-notification flood
  with revokes and panel toggles, a read-only data folder, 8 leak rounds (RSS flat),
  SIGTERM/SIGINT/SIGHUP mid-traffic (twice each), 4× SIGKILL (history valid, name freed),
  damaged and odd history files.
- `test_server.py` (39, on the harness's private bus): the Server class driven by a Gio client,
  then a real daemon fed by notify-send/gdbus; the compositor tile against a fake
  `xfconf-query`.
- `run-hidden-xfce.sh` (54): runs inside the shared harness `w10_hidden` (win10common:
  private Xvfb, private D-Bus and runtime folder, throwaway HOME, xfwm4) with an activation
  file for this tree's own `notifications-activate`; mouse via xdotool, keys via `win10common.testing.keys` (never `xdotool key`). The first
  notification D-Bus-activates the daemon (~175 ms); toast + button → `ActionInvoked`;
  panel geometry, keyboard grab, Esc; a passive Ctrl+key shortcut fires with the panel
  closed and while open (held and quick tap), nothing stuck; click focuses the sender's
  window by pid; no toast over a full-screen window; All settings; open timing over 12
  toggles (median ~3 ms); card click → `ActionInvoked(default)`; X → `NotificationClosed(2)`;
  compositor and focus assist tiles; turning an app off from its group menu; click outside;
  60 rapid toggles; RSS flat over 300 opens; fds/threads; idle CPU 0 ticks in 10 s;
  SIGKILL → the next notification re-activates it and is kept; SIGTERM releases the name.
- `visual.py [outdir]`: offscreen screenshots (empty, full, media, mixer, hover, expanded,
  filter, swipe + undo, edit mode, focus timer, collapsed, toasts).
- The hidden end-to-end test takes every click position from `STATS` (`geom`), so layout
  changes don't break it.

## Quick actions at the bottom (2026-11-15, config v3)

Hooks for other apps: ONE command, the installed `win10actioncenter` (client.c; since 2026-11-16 it
passes every hook option on to run.py, and any unknown option is an error line + exit 2, never an action):
- open the panel: `win10actioncenter` / `--toggle` (toggle), `--show`; D-Bus `net.local.ActionCenter`
  `/ActionCenter` `Show()` / `Toggle()` / `Hide()`
- read focus assist: `win10actioncenter --get focus_assist` → `{"on": true, "until": 1794780000.0}`
  (`until` 0 = until turned off); live: D-Bus property `FocusAssist` (bool, PropertiesChanged)
- set focus assist: `win10actioncenter --set focus_assist off|on|+MIN|HH:MM|unix` (exit 0 applied live
  and saved, 1 bad value, 2 usage); every change is announced on D-Bus `FocusAssist`
- also `--status`, `--set KEY VALUE` for every key below, `--stats`, `--quit`, `--restart`, `--help`

- Bottom block: "Collapse / Expand" (collapsed = first row of 4 only, key `collapsed`), the
  brightness slider (above the grid since 2026-11-16, user request), the grid (4 per row,
  glyph + label, accent when on). Volume, mixer and the
  player card stay at the top.
- Default order (Windows' order where Windows has the tile): All settings, Network, Focus assist,
  Screen snip, then this system's own: Compositor, Microphone, Screen off, Clipboard
  (Ventilation is unpinned since 2026-11-18: it needs the user's own `home-assistant.json`).
  An untouched v2 list becomes this default; an edited one gets `network` after `settings`.
- **Network** (new): NetworkManager, lit while connected, label = the active connection's name;
  click = `win10settings --page network`.
- **States by event** (`events.py`): xfconf `PropertyChanged` (compositor), NetworkManager
  `StateChanged`/`PropertiesChanged` (network), `pactl subscribe` as our own child ONLY while the
  panel is open (mic, volume, mixer), own code + Inhibit/UnInhibit (focus assist). The 2 s timer
  while open now reads only the player, climate and CPU/RAM/GPU line. Closed: 0 wake-ups.
  Ventilation (Home Assistant) is read when the panel opens and after a click (no websocket client here).
- **Brightness** writes through `brightness-toggle N` with one read-back retry: the same path as
  Settings > Display (`win10settings/brightness.py`) and Alt+Q/Z; reading is the same ddcutil
  call under the same flock.
- Left out: Bluetooth (no adapter, `/sys/class/bluetooth` missing), Airplane mode (rfkill lists no
  radios), Night light (no redshift/gammastep/xsct installed; `xrandr --gamma` would work on the
  NVIDIA driver but was not tried on the real screen), Project / Connect / Location / Tablet mode
  (no meaning here), dark/light (only Settings writes theme.json).
- Tests: `tests/test_tiles.py dark|light` (fake backends, fake `pactl`).
- Line for the Settings chat's `SETTINGS-MAP.md` (replaces the old "Quick actions" row):
  `| Quick actions (pinned tiles, order) | tiles | list of tile ids; all ids: settings, network, dnd, snip, compositor, ventilation, mic, screen_off, clipboard, brightness, taskmgr, search | settings, network, dnd, snip, compositor, mic, screen_off, clipboard | config.json | right-click a tile > Edit quick actions, or run.py --set tiles | read at start; --set applies live | READ-ONLY file, --set SAFE | tiles.py ALL/DEFAULT_ORDER; options.py TILE_IDS |`

## Names after the rebrand (phase 4, 2026-11-20)
- Folder `nfua-actioncenter`, library `nfua_common` (`$NFUA_COMMON`), command `nfua-actioncenter` (client.c, the folder built in by install.sh), unit / socket / lock
  `nfua-actioncenter` (run.py and the launcher also ask the old socket `win10actioncenter-UID.sock` of a daemon
  not restarted yet), log `~/.cache/nfua/actioncenter/actioncenter.log`, config + notifyrc +
  home-assistant.json `~/.config/nfua/actioncenter`, history `~/.local/share/nfua/actioncenter` (both copied
  once from the old folders at start; install.sh then renames the old ones `<old>.migrated-<date>`, `--undo`
  puts them back), D-Bus `io.github.nfuaos.ActionCenter1` at `/io/github/nfuaos/ActionCenter1` AND the old
  `net.local.ActionCenter` at `/ActionCenter` (same interface members) while callers move.
- Other apps through `nfua_common.apps` (new command name first).
- Kept old names (callers outside this repo): `~/.local/bin/win10actioncenter` (link), `~/.config/win10actioncenter`
  (link: the Settings app writes notifyrc there), icon theme name `win10actioncenter`, D-Bus
  `net.local.ActionCenter` (taskbar badge, Game Mode), the env names `WIN10AC_*` (tests, internal).
- Test: `tests/test_migrate.py` (fake home).

## Bluetooth and Connect (2026-11-19, laptop essentials part 6)
- Two quick actions, pinned by default but **shown only on a PC with a Bluetooth adapter** (no adapter,
  no BlueZ service or no readable bus = hidden, and "+ Add" does not offer them; they stay in the saved
  order). This PC has no adapter, so nothing shows here.
- **Bluetooth**: the adapter on / off (`Adapter1.Powered`). Right-click "Go to Settings" opens Devices and
  Printers (`nfua-devices` through `nfua_common.apps.run_args`).
- **Connect**: opens the Connect pane inside the panel, between the list and "Collapse" (closed again on
  the next open): paired devices only (connected first, then by name) with a picture by kind
  (headphones, controller, speaker, keyboard, mouse, phone, computer), "Connected · 80 %" (battery from
  `Battery1` when BlueZ reports it), one-click **Connect / Disconnect** ("Connecting…", a plain error
  line when it fails), "Bluetooth is off" + **Turn on**, and **Pair a new device**, which closes the panel
  and opens Devices and Printers (the Action Center never pairs, removes or searches itself).
- `bluetooth.py` (Gio, worker threads), events from `org.bluez` (InterfacesAdded / Removed,
  PropertiesChanged) through `events.py`; read at daemon start and on every open.
- Safety: `$WIN10AC_BLUEZ_BUS` = a stand-in's private bus; inside a test (WIN10AC_STUB or a harness
  variable) without it the real bus is never opened; changes from a process with a CLAUDE* variable
  (itself or a parent) are refused.
- `STATS`: `bt`, `bt_busy`, `connect_open`, `shown_tiles`, `geom.connect`, `geom.connect_btns`.
- Test: `tests/test_bluetooth.py` (stand-in BlueZ `tests/fake_bluez.py` on its own dbus-daemon; picture
  `shots/connect-dark.png`).

## Hardware portability (2026-11-19, audit `notes/briefs/nfua-hw-portability.md`)
- **Brightness** (slider + sun button), backends best first: a laptop panel through the OSD's CLI
  (`nfua-osd`/`win10osd --get-brightness --json`, `brightness N --device ID --no-show`); this PC's
  `~/.local/bin/brightness-toggle` (DDC/CI, Alt+Q flow unchanged); else the first DDC/CI monitor the OSD
  finds (`--ddc`, looked up at most every 10 min); none = greyed. `$WIN10AC_OSD` names a stand-in.
- **Screen off**: `xset dpms force off` unless the PC has its own `~/.local/bin/screen-off-keyonly`.
- **Audio**: PipeWire (`wpctl`) first, PulseAudio (`pactl`) otherwise; no device = greyed slider, mic
  tile "No microphone".
- **GPU** in the header: nvidia-smi, else `gpu_busy_percent` (amdgpu), else "GPU —". A sleeping card
  is never woken (audit H-09): its `device/power/runtime_status` is read first; "suspended" /
  "suspending" counts as 0 % without opening `gpu_busy_percent` (that read resumes the card), "error"
  is left out. nvidia-smi runs only when NVIDIA's own driver drives a card
  (`nfua_common.gpu.nvidia_present()`: `/proc/driver/nvidia/gpus` has an entry or a DRM card with
  vendor 0x10de is bound to `nvidia`; an installed nvidia-smi or a bare `/dev/nvidiactl` does not
  count) AND that card is awake (its runtime status, or its PCI device's when it has no DRM card);
  a sleeping NVIDIA card counts as 0 % and nothing is run (audit H-19). Stand-in root in tests:
  the folder above the stand-in sysfs tree (or `NFUA_GPU_ROOT`).
- **Wi-Fi** (`nmcli radio wifi`, label = Wi-Fi network), **Airplane mode**, **Battery saver** (power-profiles-daemon `power-saver` / `balanced`; right-click
  = Power Options): pinned by default, shown only with a wireless card / rfkill radios / a system battery
  (`$WIN10AC_SYSFS` = a fake tree in tests).
- **Airplane mode** (audit H-26, 2026-11-26; since 2026-11-26 Batch 3 the shell's ONE Airplane mode,
  `nfua_common.airplane` 0.2.34, shared with the taskbar flyout and Network Settings): Wi-Fi, Bluetooth
  and mobile broadband go off together and come back AS THEY WERE. On: the radios' state is saved first
  (one snapshot for the shell, `~/.local/share/nfua/shell/airplane.json`: each kernel radio's soft block
  with index / type / name, NetworkManager's `wifi` / `wwan` switches, BlueZ's adapter power when rfkill
  could not be used), then `rfkill block all` AND `nmcli radio all off`. rfkill refused or missing:
  NetworkManager's switches plus BlueZ's adapter power (bluetooth.py, with its own test / Claude-session
  gate, passed to the library as its `bluez=` hook). Off: only the radios that were on before come back
  (found by type + name after a replug); no saved state (turned on elsewhere) = everything back on. The
  tile is on when every kernel radio is soft-blocked. The tile's own `airplane.json` of before (in the
  data folder) is moved to the shared place at the first click. Needs nfua_common 0.2.47
  (`options.LIBRARY`, checked with `nfua_common.require` at every start).
- **Starting programs** (`tiles.spawn`, audit H-38): QProcess.startDetached with a COPY of the library's
  child environment (`scale.child_env()`: every CLAUDE* and systemd per-unit variable dropped); the
  panel's own `os.environ` is never changed (spawn runs from several threads).
- Test: `tests/test_hardware.py` (real code paths, stand-in commands on a private PATH, fake sysfs).

## Network tile pictures (2026-11-20, the user's Tray-Net set)
- The Network tile shows the connection like the taskbar's network icon (the same nmcli query and
  rules, `netstate.py`): wired / wired-warn (no Internet) / disconnected / airplane (Wi-Fi hardware with
  the radio off) / wifi-1..4 (+ -warn). Label = the connection's name, "Airplane mode" or "Not connected".
- Pictures: the 19 one-colour SVGs of `Taskbar & Tray/Tray-Net/svg-tintable` copied to `icons/net/`
  (`SOURCE.txt` with sha256), slots `actioncenter.net.<name>` in `assets/slots.json` (origin ours,
  source set, tint): tinted with the tile's text colour, badges in their own colours. The drawn
  network / network_off icon only when a slot does not resolve. -lock pictures are carried for later
  (a status icon has no lock, as on the taskbar).
- Test: `tests/test_net_tile.py dark|light` (per state through a stand-in nmcli answer, look sheet
  `shots/net-tile-<mode>.png`).

## Night light tile (2026-11-20)
- Quick action **Night light** (`nightlight`, pinned by default for new configs; "+ Add" for an existing
  list), shown when the OSD is installed (`nfua-osd` / `win10osd` through the app table).
- Click = `osd nightlight toggle`; state = `osd nightlight status --json` (lit when `on`; with
  `why: schedule` the tile's corner says "until 07:00" / "from 21:30" from `next_change`).
- No event source: read when the panel opens and every 6 s while it is open (`_poll_open`, every
  third tick); never while closed.
- Right-click "Go to Settings" = `nfua-settings --page nightlight` (the Settings chat's page).
- Tests: stand-in OSD only (`$WIN10AC_OSD`); a test without one never asks the real OSD.

## Look keys for presets (2026-11-19, NFUA Studio)
`run.py --status` keeps every key at the top level (the Settings app reads them there) and now also
carries them in a `"settings"` object (Studio presets). Five look keys, set by `run.py --set K=V ...`
(all or nothing, live while the daemon runs, saved in config.json; read at daemon start):

| Setting | Key | Values | Default | File | Change via | Applied | Safe? | Code |
|---|---|---|---|---|---|---|---|---|
| Panel width | `panel_width` | int 320-640 px (logical) | 396 | config.json | `run.py --set panel_width=N` | live (also while open) | SAFE | options.py KEYS; panel.py set_look, place |
| Quick actions per row | `tile_columns` | int 3-5 | 4 | config.json | `--set tile_columns=N` | live | SAFE | panel.py set_look, _tile_rects |
| Quick action height | `tile_height` | int 44-84 px | 58 | config.json | `--set tile_height=N` | live | SAFE | panel.py set_look, bottom |
| Lit quick actions in the accent colour | `accent_tiles` | bool (off = lighter grey) | true | config.json | `--set accent_tiles=false` | live | SAFE | panel.py _paint_tiles |
| Toast position | `toast_corner` | auto, bottom-right, top-right, bottom-left, top-left (auto = corner nearest the taskbar clock) | auto | config.json | `--set toast_corner=WORD` | next toast / showing toasts restacked | SAFE | toasts.py _place; taskbar_geom.toast_spots |

Colours still follow the shell's dark / light mode (look.py); a shared accent colour waits for the
library's accent setting.

## Taskbar on any edge (2026-11-16)

Contract: `<notes>/taskbar-geometry.md`, section 3. Code: `taskbar_geom.py` (pure functions over
the taskbar's geometry dict).
- **Panel**: down the right side of the work area, full work-area height (left of a right-hand bar,
  below a top bar, above a bottom one).
- **Toasts**: the work area's corner nearest the clock: bottom right (bottom or right bar), top right
  (top bar, newest at the top), bottom left (left bar).
- The bar is read with `win10common.taskbar.geometry()` when the library has it, else from
  `$XDG_RUNTIME_DIR/win10taskbar/geometry.json` (`WIN10TASKBAR_GEOMETRY_FILE` in tests), once per
  placement (panel opens, toast placed). No polling and no inotify of our own. Live moves while
  something is shown come only from the library's `watch()`.
- No file, a broken file or an unknown `version` = the old placement (Qt's available geometry),
  unchanged. Screen px are turned into Qt's logical px with the screen's device pixel ratio,
  around that screen's own top-left (Qt keeps a screen's native top-left as its logical one).
- **Several monitors** (audit H-24, 2026-11-26): the panel and the toasts go on the monitor the
  taskbar is on (the file's `monitor`, `taskbar_geom.screen_for`; the taskbar sits on the primary
  monitor, where the notification area is), whatever screen the pointer is on. Without a taskbar
  file: the panel opens on the pointer's screen, the toasts on the primary screen. If the bar moves
  to another monitor while the panel is open, the panel closes (Qt cannot move a shown window
  across screens reliably; the next open is on the new monitor); shown toasts move over, keeping
  their logical size (a screen with another scale factor).
- `STATS`: `bar_edge`, `bar_changes`. Test: `tests/test_edges.py` (stand-in file at all four edges, no
  file, broken file, a move while open). Pictures: `shots/edge-{bottom,top,left,right}.png`.
  `tests/test_screens.py [mixed]`: two RandR monitors on the private hidden X server (LEFT 1920 x
  1080 at 0,0; RIGHT 3840 x 2160 at 1920,0, primary), both x2 or mixed x2 / x1.

## Leftover app entries in notifyrc (2026-11-17)

`notifyprune.py`. KDE's Plasma wrote `[Applications][<app>] Seen=true` for every app that ever sent a
notification, and Settings > Notifications lists every `[Applications]` section.
- Seen-only entry, app gone: the section is dropped.
- An entry with a real choice (`ShowPopups`, `ShowInHistory`, any key besides `Seen`), app gone: it is
  kept and gets `Installed=false` (for Settings to grey it). The line goes again when the app is back.
- "App present": `applications/<key>.desktop` in the XDG data dirs (also the key's last dotted part, any
  case, sub-folders as `dir-name`), or an executable of that name on PATH, or the key is an existing path.
- When: at the daemon's start, and on the first notification from each app in a run. Never on a timer.
- One backup before the first change ever: `notifyrc.bak-before-prune`. Rewritten atomically, and only when
  something changes; `[Services]`, `[DoNotDisturb]`, `[Notifications]` are never touched.
- `STATS` `prunes` (the last 20). Test: `tests/test_prune.py` (stand-in XDG dir and PATH).
