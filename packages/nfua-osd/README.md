# nfua-osd: volume / brightness indicator

The classic on-screen indicator for this Xfce 4.20 / X11 shell: a compact panel in the
top-left corner of the work area with the level number, a vertical slider and the speaker
(or sun) glyph; the wider media variant adds the playing player's name, title, artist, cover
and previous / play-pause / next (MPRIS). Dark or light follows the shell-wide **dark / light
mode** (`"shell"` key of `~/.config/nfua/shell/theme.json`), live. Replaces the old
the old `volume-osd.py` helper (its autostart is `Hidden=true`; it can be deleted
once this one is bound to the keys).

Pictures (200 %, dark and light): `~/.cache/nfua-osd-test/shots/` after `tests/all.sh`.

## Commands

| command | what |
|---|---|
| `nfua-osd volume up` / `down` | default sink to the next / previous multiple of `step` (classic: 2 %), 0..100 (a level over 100 set elsewhere is never lowered by up); up unmutes; then the panel shows |
| `nfua-osd volume mute` | toggle mute, panel shows the muted speaker |
| `nfua-osd brightness N\|up\|down [--device ID] [--no-show]` | set the brightness (N 0..100, or one `brightness_step`) and show the panel. Acts on `brightness_device` (default `auto` = the laptop panel). **No laptop panel (a desktop): `brightness N` only shows N, exactly as before** (a DDC/CI monitor is set by the caller), `up` / `down` exit 1. `--device ddc:BUS` sets an external monitor over DDC/CI; `--no-show` sets without the panel (sliders). A laptop panel stops at 5 % (0 and `down` included); a DDC/CI monitor and the desktop's show-only path take 0. Exit 0 / 1 refused / 2 usage |
| `nfua-osd screen-off [--dry-run]` | turn the screens off (Power Options, Action Center): the `screen_off_command` setting when set (per-user override, started detached), else `xset dpms force off` after 0.5 s. `--dry-run` prints the command. Refused from a Claude session. Exit 0 / 1 / 2 |
| `nfua-osd nightlight on\|off\|toggle` | night light on / off now (holds until the schedule's next change; schedule off: until changed); starts `nfua-nightlight` when needed. Refused from a Claude session on a screen under :100 |
| `nfua-osd nightlight status [--json]` | `{running, on, why manual\|schedule\|off, level 0..1, strength, kelvin, schedule, next_change, paints, crtcs}` (not running: computed, `level` null) — for the Action Center tile / Settings page |
| `nfua-osd nightlight --daemon \| --quit \| --restore` | the resident process / end it (ramps restored) / write back the ramps a killed copy left |
| `nfua-osd airplane key\|toggle\|on\|off\|status [--json]` | airplane mode through `nfua_common.airplane` (every radio, saved first and put back as it was; the same memory as the Action Center / taskbar / Network) and the panel "Airplane mode on / off". `key` is what XF86RFKill runs (see "Laptop keys"). **No radios at all (a desktop, this PC): says so, changes nothing, exit 1.** `status --json`: `{on, radios, kernel_handles_key, key_does show\|toggle\|nothing, airplane_key}`. Refused from a Claude session outside a test harness (status allowed) |
| `nfua-osd media prev\|play\|next\|stop\|pause` | the media keys: Previous / PlayPause / Next / Stop / Pause to the playing (else paused, else any) MPRIS player, then the wide volume panel with the track (read again 450 ms later, so Next shows the new title); Stop shows "Stopped". No player: exit 1 |
| `nfua-osd touchpad toggle\|on\|off\|status [--json]` | every touchpad on / off (xinput "Device Enabled") + the saved xfconf `pointers` copy, the panel "Touchpad on / off". **No touchpad (a desktop): "no touchpad", changes nothing, exit 1** |
| `nfua-osd --get-brightness [--json] [--ddc]` | the devices for sliders (Action Center, taskbar flyout, Settings): `{"devices": [{id, name, kind internal\|external, type firmware\|platform\|raw\|ddc, level, raw, max, min (panels: 5)}], "default": id\|null, "level": N\|null, "preferred": setting}`; laptop panels first; `--ddc` adds DDC/CI monitors (runs ddcutil, ~1 s). A slider reads `default` + `level` and writes `brightness N --device <default> --no-show` |
| `nfua-osd --status` | JSON: running, pid, visible, kind, level, muted, wide, media, geometry, fade, theme fields, settings |
| `nfua-osd --get KEY` / `--set KEY=VALUE …` / `--keys` | settings (exit 0 done / 1 refused / 2 usage) |
| `nfua-osd --daemon` | start the resident panel hidden (autostart) |
| `nfua-osd --quit` / `--restart` | end it / start a clean copy as the user unit `nfua-osd` |

## Settings (`~/.config/nfua/osd/config.json`)

Moved from the old folder (`$XDG_CONFIG_HOME/` + the old command name) at the first start or by
`install.py` (`paths.migrate`: copied once, `.migrated-from` records it); `install.py` then renames
the old folder to `<old>.migrated-<date>` and `--undo` puts it back. The night light's state
(`nightlight-state.json`) lives in the same folder.

## Install and rename (rebrand phase 4)

`install.py` writes `~/.local/bin/nfua-osd` and no old-name command (since wave 2c; an old one
an earlier install made is left alone, one that was moved out is forgotten, `kept_old_names` is
empty). Xfce
volume keys that still run the old command are pointed at `nfua-osd` (`--keys` binds them
whatever they run; `--undo` puts the old commands back). An old-name autostart entry becomes
`nfua-osd.desktop`. Socket `$XDG_RUNTIME_DIR/nfua-osd-UID.sock`: a new panel asks a panel of the
old build (old socket name) to quit when it starts, and `--quit` / `--restart` end both, so the
update needs one restart and never shows two panels.

| key | values | default | what it does |
|---|---|---|---|
| `enabled` | true / false | `true` | show the panel (off: the keys still change the volume, nothing is shown) |
| `timeout` | 1000..30000 | `3000` | ms the panel stays after the last change (never goes while the pointer is on it) |
| `step` | 1..20 | `2` | volume step of the keys in percent (classic: 2) |
| `show_media` | true / false | `true` | the wider panel with the media (MPRIS) when a player plays or is paused |
| `position` | top-left, top-center, top-right, bottom-left, bottom-right | `top-left` | corner of the work area (classic: top-left) |
| `airplane_key` | auto, toggle, show | `auto` | what XF86RFKill does: auto = only show the state when the kernel's rfkill input handler toggles the radios itself, else toggle here; toggle / show force one |

## How it works

- **Key path, no Qt** (`run.py` → `audio.py`): the pressing process reads and writes the
  volume with `wpctl` itself, under one lock (`$XDG_RUNTIME_DIR/nfua-osd-volume.lock`), so
  auto-repeated keys never lose or double a step (24 parallel presses = 24 steps, tested);
  then it hands `SHOW volume L M` to the panel's socket. About 40 ms per key.
- **Panel** (`osd.py`): started by the first key of a session (detached, ~0.4 s to the first
  picture; the volume itself changed at once) and kept; or at login with
  `install.py --autostart`. One copy: the library's lifetime lock + `hand_over`, tested with
  six cold presses at once. Shows only when asked (keys, `brightness N`), never for changes
  made elsewhere. While shown it follows the volume live (`pactl subscribe`, a
  child only while shown) and re-reads the level once per show (presses from parallel
  processes can arrive out of order).
- **Interactive like the classic one**: drag or click the slider = level (unmutes), click the speaker
  = mute, wheel = one step, media buttons = PlayPause / Next / Previous on the player (a button the
  player does not allow, CanGoPrevious / CanGoNext / CanPlay false, is grey and a click on it does nothing). Stays
  while the pointer is on it or the slider is held. The brightness panel only shows.
- **Fade**: 300 ms after the timeout. With the window manager's compositor off, window opacity
  does nothing: the panel blends itself with a picture of what was behind it, taken just
  before it appeared. With the compositor on it uses the real window opacity.
- **Window**: override-redirect, never takes focus, not in the taskbar, raised on each show.
- **Taskbar on any edge** (`bar.py`, contract `notes/taskbar-geometry.md`): the panel sits in
  the taskbar's work area (`workarea` of `$XDG_RUNTIME_DIR/nfua/taskbar/geometry.json`, read
  through `nfua_common.taskbar` once the library has it), so the top-left indicator goes below
  a top bar and right of a left bar; a bottom or right bar changes nothing. Read on each show
  (no watch of its own, no polling); a library watch, when there is one, moves a shown panel at
  once. No file, an unreadable one, another `version` or a dead writer's `pid` = Qt's available
  geometry (`_NET_WORKAREA`), the place it always had. `--status` gives `taskbar_edge`.
- **Several monitors** (audit H-24, 2026-11-26): the panel shows on the taskbar's monitor (the
  file's `monitor`, `bar.screen_for`; the taskbar sits on the primary monitor); without a taskbar
  file on the primary screen, as the classic indicator does (it shows on the main display, not
  where the pointer is). The fade picture behind the panel is taken from the screen under the
  panel with coordinates counted from that screen's top-left (Qt's `grabWindow(0, x, y)` is
  per screen: the primary screen asked with global coordinates gave another monitor's picture as
  soon as the primary did not start at 0,0). `--status` gives `screen` (the screen's name) and
  `backdrop_px` (centre colour of the fade picture, for the tests).
- **Sizes** (100 %, times the desktop scale; Qt's scaling is off, text in hard pixels):
  65 x 140, 56 / 60 px in; media variant 355 x 140. Glyphs are drawn (no icon font
  on this system).
- **Idle**: hidden = no timer, no thread of its own, no child process; 0 wake-ups in 5 s on
  a quiet hidden screen (tested; on `:0` every Qt program still wakes once per root-window
  change, see the library notes). About 58 MB resident.

## Files

`run.py` front end · `wire.py` names, keys, library path · `audio.py` wpctl + lock ·
`media.py` MPRIS (Gio) · `radios.py` airplane key · `touchpad.py` touchpad on / off ·
`assets/slots.json` icon slots · `bar.py` taskbar geometry + placement · `osd.py` the panel · `glyphs.py` drawn glyphs · `install.py`
launcher (+ `--autostart`) · `tests/` (`all.sh`; stand-ins in `tests/stubs`,
`fake_player.py` on the private bus).

## Sound servers

`audio.py` uses `wpctl` (PipeWire) and falls back to `pactl` (PulseAudio, `@DEFAULT_SINK@`,
channels averaged) when wpctl is missing or gives nothing; `NFUA_OSD_AUDIO=wpctl|pactl` forces
one. No default sink at all (no sound server, no device, headphones unplugged with nothing
else): `volume …` exits 1 with a plain message and the panel shows "No audio output device".

## Laptop and media keys (`install.py --keys`)

`install.py --keys` binds the volume keys whatever they run (as before) and, **only where the key is
free** (no Xfce command shortcut and no window manager shortcut on it; an existing binding is never
overwritten, it is printed as "taken") **and the hardware is there**:

| key | runs | only when |
|---|---|---|
| XF86AudioPrev / Play / Next / Stop / Pause | `nfua-osd media prev\|play\|next\|stop\|pause` | any PC |
| XF86RFKill | `nfua-osd airplane key` | kernel radios (`/sys/class/rfkill`) |
| XF86TouchpadToggle / On / Off | `nfua-osd touchpad toggle\|on\|off` | a touchpad in udev's database (`ID_INPUT_TOUCHPAD=1`) |
| XF86MonBrightnessUp / Down | `nfua-osd brightness up\|down` | a laptop panel (`/sys/class/backlight`) |

`install.py --keys --dry-run` prints the plan (bind / ours / taken / absent) and writes nothing
(allowed anywhere). `--undo` puts back what each key ran before (nothing: the key is removed).
A plain `install.py` keeps keys bound by an earlier `--keys` up to date and binds nothing new.
A desktop with no radios, touchpad or laptop panel: only the five media keys are new.

- **Airplane key**: the kernel reports KEY_RFKILL (247); X adds 8, keycode 255, named XF86RFKill by
  the evdev keymap. The same press also reaches the kernel's own rfkill input handler when the
  kernel has CONFIG_RFKILL_INPUT (this distro's kernels do; it is listed as `Name=rfkill` in
  `/proc/bus/input/handlers`): that handler toggles every radio's soft block itself, before X
  delivers the key (a laptop seen 2026-11-22: Wi-Fi off / on by the kernel + NetworkManager, no OSD).
  So `airplane key` only shows the state there (after up to 150 ms for the kernel's work) and
  toggles through `nfua_common.airplane.set_mode(not state())` only without that handler: never
  twice. A desktop environment that takes the key over (RFKILL_IOC_NOINPUT) is not detectable from
  outside: `airplane_key=toggle` then. Firmware that switches the radios by itself and only reports
  the key: `airplane_key=show`.
- **Media keys**: the classic media flyout = the volume panel with the track, so a media key shows
  the same wide panel. A global key takes the key from a focused program that reads it itself
  (a player without MPRIS then no longer sees it): that is why only free keys are bound and the
  binding is the coordinator's / user's step.
- **Touchpad key**: X turns a device switched off through "Device Enabled" into a FLOATING slave,
  listed as `∼ name … [floating slave]`; the touchpad is looked for in both forms (reading only the
  attached `↳` lines lost it once it was off: the laptop's first script, 2026-11-22). A touchpad =
  a pointer with "libinput Tapping Enabled" (as Settings). The saved copy is
  `pointers /<Name>/Properties/Device_Enabled` (int; xfsettingsd applies it at the next login),
  the same place Settings > Devices > Touchpad writes. Laptops that send KEY_F21 (mapped to
  XF86TouchpadToggle by the keymap) plus Win+Ctrl+F24 for this key: only XF86TouchpadToggle is
  bound, so one press is one toggle.
- **Shared helpers** (Wave C, nfua_common 0.2.37 or newer, `nfua_common.require`): finding the
  touchpads, their pointers-channel name and udev's answer are `nfua_common.input.touchpads` /
  `xf_pointer_name` / `touchpad_present`, the kernel handler check is
  `nfua_common.airplane.kernel_handles_key` (moved there from this app, the same code); `touchpad.py`
  keeps the switching and the saved copy, `radios.py` the key's decision. The stand-in variables
  (`NFUA_OSD_XINPUT`, `NFUA_OSD_UDEV`, `NFUA_OSD_INPUT_HANDLERS`) are passed to the library.
- **Brightness keys**: nfua-power grabs them on a laptop too (`daemon.py` brightness_keys): X lets
  only one client grab a key, so whichever holds it runs the same `nfua-osd brightness up|down`
  (one step per press, never two).

Icon slots (`assets/slots.json`): `osd.airplane-on`, `osd.airplane-off`, `osd.touchpad-on`,
`osd.touchpad-off` (32 px, tinted), no picture assigned yet: drawn stand-in glyphs (`glyphs.py`) until
the user assigns sources (NFUA Studio / the icon choices file); an assigned picture is used at once.

## Night light (`nightlight.py`)

Own resident process `nfua-nightlight` (lock + socket of that name, per display), XRandR CRTC
gamma ramps through ctypes libXrandr: no package. Settings (`--set`, for the Settings page):
`nightlight_strength` 0..100 (6500 K -> 2000 K), `nightlight_schedule` off | hours | sunset,
`nightlight_from` / `nightlight_to` (HH:MM, default 21:00 -> 07:00), `nightlight_lat` /
`nightlight_lon` (sunset mode; empty = the hours), `nightlight_fade_ms` (default 2000). The
strength applies at once.

Idle cost (2026-11-27): nothing runs on a timer while nothing changes: 0 main-thread wake-ups in
10 s, off or on (before: a stat of the two files every second, 10 in 10 s). Settings and the state
file come through inotify on their folder; a burst of writes (a slider drag) settles for 50 ms
and is one change. The schedule's next change is a CLOCK_REALTIME timerfd with an absolute
deadline: it fires at once after a suspend that slept past it and when the clock is set. A fade
paints ~30 frames a second (only ramps that changed go to the X server) but writes the crash
file once, when warmth starts or the originals change (before: with every frame, 37 writes in a
1 s fade). The 30 s ramp check (one wake-up + 3 X round trips) runs only while warm; off and
settled, nothing wakes the daemon. Without inotify or timerfd: the old 1 s look.
`status --json` also says `paints` (ramp paints so far; tests).

Safety: warmth is applied ON TOP of the ramps found at start, and those are written back bit
for bit on off, `--quit`, SIGTERM / SIGINT / SIGHUP and errors; while warm they also sit in
`$XDG_RUNTIME_DIR/nfua-nightlight-<display>.ramps.json`, so a SIGKILL is undone by the next
start or `--restore`. A ramp changed by someone else (xrandr, a mode set, a new screen) is
taken as the new original within 30 s while warm (while off: before the next fade starts). DDC/CI brightness and DPMS screen-off do not touch the
ramps: no fight. `install.py --nightlight` adds the login autostart.

## Laptop backlight (`backlight.py`)

Panels from `/sys/class/backlight`, best first: firmware > platform > raw (the kernel's advice).
Writes go through logind `org.freedesktop.login1.Session.SetBrightness("backlight", name, raw)`
on the caller's session (`XDG_SESSION_ID`, else `session/auto`): no root, no udev rule. When
logind refuses and the `brightness` file is writable it is written directly. **A laptop panel is
never set below 5 % of its `max_brightness`** (`MIN_PERCENT`, `floor_raw()`: rounded up, at least
raw 1), for any panel type and any request, 0 included: raw 1 of 96000 or of 4882 left real laptops
with a black panel (Real-Hardware Polish pass, 2026-11-26). `brightness 0` / `down` there end at
5 %, and `--get-brightness --json` names it (`"min": 5` on each panel). External DDC/CI monitors and
the desktop's show-only path keep 0 (a monitor at 0 is a deliberate choice there). A DDC/CI
monitor's percent is scaled to its own VCP 10 maximum (getvcp reports it: most say 100, which
writes the percent itself as before; one that says 50, 255 or 1000 gets 35 % as 18, 89 or 350);
`--get-brightness --json --ddc` lists `raw` and `max` for it too. Keys for the distro: `XF86MonBrightnessUp/Down` →
`nfua-osd brightness up|down` (bound by the hotkey script, not by install.py).

## Tests

`bash tests/all.sh` (about 1.5 min): command line with no screen, the panel dark / light /
theme file / compositor / taskbar at each edge (stand-in
geometry file, pictures `edge-*.png`, `edges-sheet.png`) / two RandR monitors on a 5760 x 2160
hidden screen (`gui_test.py screens`: LEFT 1920 x 1080 at 0,0, RIGHT 3840 x 2160 at 1920,0
primary; coloured stand-in windows check the fade picture) / real MPRIS path on the private hidden screen at 200 %, 40 quick
starts and quits, the installer in a throwaway HOME. Never `:0`, never the real volume or
brightness (stand-in `wpctl`, `pactl`, `ddcutil`; every call is logged and checked). `nightlight`: the hidden screen's real RandR ramp (custom original, warm, exact restore on off / quit / SIGTERM / SIGKILL + --restore, foreign ramp adopted, fade; idle cost: at most 5 main-thread wake-ups in 10 s off and on (measured 0, before 10), the crash file written 1-2 times per 1 s fade (before 37) while the fade still paints 10+ frames, 20 quick strength writes settle into a few paints, the schedule's next minute reached on the wall-clock timer with no 1 s look and no ramp check while off, over a wait that always spans the 30 s check). `backlight`: the 5 % floor of laptop panels (max 96000 / 4882 / small ones, every type and percent; DDC/CI keeps 0), the running machine's real read-only `/sys` (no panel: `brightness 0 / 60 / 100` only shown, nothing set), a fake `/sys/class/backlight` tree, a stand-in logind (`tests/fakes/fake_logind.py`) on a private dbus-daemon, a stand-in DDC/CI monitor (`tests/fakes/ddcutil`). `keys-cli` / `keys-panel` (`test_keys.py`): the airplane key on a fake sysfs + fake handlers list with stand-in `rfkill` / `nmcli` (kernel toggled = no second toggle; no handler = toggled through the library; no radios and the running machine's real read-only state = nothing runs), the touchpad on a stand-in `xinput` (switched-off one found as a floating slave) and on the hidden X server's real devices (no touchpad = nothing changes), the saved copy in the private xfconfd through the real `xfconf-query`, the media keys on a stand-in MPRIS player, the state panels and an assigned slot picture, `install.py --keys` against the private xfconfd (the running machine's real hardware: only what it has; a stand-in laptop: all; taken keys left alone; undo), Claude-session refusals.

Environment for tests: `NFUA_OSD_STUB` (stand-in sink folder), `NFUA_OSD_WPCTL`,
`NFUA_OSD_PACTL`, `NFUA_OSD_MEDIA_STUB`, `NFUA_OSD_INPUT_HANDLERS` (fake
`/proc/bus/input/handlers`), `NFUA_OSD_XINPUT` / `NFUA_OSD_XFCONF` (programs), `NFUA_OSD_UDEV` (udev
data folder), `NFUA_OSD_SYSFS` (fake `/sys`), `NFUA_OSD_LOGIND_BUS` (stand-in logind address), `NFUA_OSD_DDCUTIL` (players from `media.json`), `NFUA_OSD_SERVER`
(socket path), `NFUA_TASKBAR_GEOMETRY_FILE` (the taskbar's geometry file).

## Package (distro, NFUA OS M3)
`python3 -I -B install.py --system --destdir DIR` writes the package `nfua-osd` (architecture all) under DIR and
nothing else: the code in `/usr/lib/nfua/nfua-osd/`, the command `/usr/bin/nfua-osd` and the NFUA session's login
entry `/etc/xdg/xdg-nfua/autostart/nfua-osd.desktop` (`nfua-osd --daemon`, `OnlyShowIn=XFCE;`). The night light
has no login entry there (it starts on demand; the default schedule is off). The keys are `[[hotkey]]` rows of
`packaging/package.toml` for the session's shortcut table: volume up / down / mute, the five media keys,
XF86RFKill, the three touchpad keys and the two brightness keys (on a computer without that hardware the
command only says so and changes nothing, as `--keys` documents).
Test: `tests/system_stage.py` (in the suite; stages with a fresh HOME exactly as the ISO pipeline does, checks the file list, wrappers, entries, the K2 file and that the real HOME, /usr and /etc stay unchanged). The user install above is unchanged.
