# nfua-overlay: NFUA Overlay

Instant replay, recording, screenshots and FPS / graphics card numbers over full-screen games.
Brief: `<apps>/notes/briefs/nfua-overlay.md` (shared rules: `notes/briefs/nfua-new-app.md`).
Display name in ONE constant: `nfua_overlay.DISPLAY_NAME`.

## How it captures (phase 0 result, this PC)

The graphics card's own frame-buffer capture (NvFBC) refuses consumer cards without a driver patch,
so the overlay grabs the X screen (`ffmpeg x11grab`, shared memory) and encodes on the graphics
card (`hevc_nvenc` / `h264_nvenc` / `av1_nvenc`; the processor encoder when there is no card
encoder). Measured on a hidden 4K screen: 60 fps ≈ 16 % of one core for the grab + 15 % for
the X server, NVENC ≈ 27 %. A second capture program can be added as another backend
(`engine.BACKENDS`).

- **Instant replay**: 2 s segments in a RAM folder (`/dev/shm/nfua-overlay-<uid>`), the oldest
  removed as new ones come; saving joins the newest ones (plus the segment being written) into
  one file without re-encoding. 4K60 at 50 Mbit/s ≈ 377 MB of RAM per minute.
- **Several monitors**: the screen grab records only the monitor holding the largest part of the
  game window (RandR via `xrandr --listactivemonitors`, `-video_size WxH -i :N+X,Y`); the status
  pill and toasts sit in that monitor's corner (RandR 1.5 monitors in the helper). One monitor or
  no game window: the whole screen / the root window's corners as before.
- **Recording** uses the same capture: finished segments are copied to a hidden parts folder
  next to the final file and joined at the end. Starting a recording never interrupts the replay;
  a recording ends with the segment being written when you stop it (up to 2 s more).
- **Sound**: track 1 = desktop sound and microphone MIXED (every player and website hears the
  voice); setting `separate_tracks` adds track 2 = desktop alone and track 3 = microphone alone (for
  editors). Screen grab: both read by `parec` through FIFOs and mixed by ffmpeg (`amix`, the mic first
  through `volume=<mic_gain_db>dB`); gpu-screen-recorder: `-a "desktop|nfua-overlay-mic"` merges them,
  the boost is the volume of the overlay's own microphone node (the real microphone's level is
  never changed). The microphone switch (Alt+F8, the panel tile) is runtime state in
  `~/.local/state/nfua/overlay/mic-muted`, not a setting: every toggle shows "Microphone ON / OFF",
  the sign says "MIC" or "MIC OFF", a replay / recording that starts switched off says "· mic off".
  An unplugged device gives silence until it is back.
- **Clips** go to `<Videos>/<Game>/<Game> <date time>[ replay].mkv`: the game is the window in
  front (Steam's name for its app id without ® / ™, else the window class, else "Desktop").
- **Only while a game runs** (setting `replay_mode`, default `game`): turning the instant replay on
  arms it; the capture starts when a game window is in front (its process or a parent has a Steam
  app id or a Wine / Proton prefix, or the window class is steam_app_*) and stops when that game
  quits, freeing the microphone. `always` captures on the desktop too. The window in front is
  followed by X property events (no polling); the game's process through /proc.
- **The microphone** (setting `replay_mic`: `game` default / `always` / `never`) is opened for the
  replay only while a game runs, and for a recording when "Record the microphone" is on; never on an
  idle desktop. While it is open the sign says MIC. After 10 minutes with no game in front and the
  replay still capturing, a toast asks (once) "Instant replay is still on (microphone in use) ·
  click to turn it off".
- Replay off always stops the capture program and the microphone loopback; a watchdog stops any
  capture nobody needs after 2 s; SIGTERM leaves within 3 s with every child.
- The daemon starts on demand, stays while the replay is armed, and exits by itself 30 s after
  the replay is off and nothing is recorded or saved: zero cost while off.

## The overlay panel, hotkeys, status dot

- **Panel** (`nfua-overlay`, or the panel hotkey): a bar at the top of the screen over the game
  (override-redirect, opaque: the compositor stays off), three rows: the big state toggles
  (Instant replay ON · 2 min / OFF, Record start / Stop recording m:ss, Microphone ON / OFF);
  "Save replay:" 30 s · 1 min · 2 min · 5 min · All (only lengths the replay holds); Open last
  clip · Show in folder · Screenshot (Snip; the panel is gone first) · Benchmark · Benchmark
  results · Settings. The hotkey is under each. A status line and the graphics card's numbers
  (read once a second only while open). It never takes the input focus from the game: it holds
  keyboard and pointer like a menu while open; Esc, its hotkey, a click outside, or an action
  that leaves the game (save, record, open, settings…) closes it. When a game holds keyboard and
  mouse, the helper forwards arrows / Enter / Esc to it. The process stays 10 minutes after closing
  the panel and its windows: the idle quit starts only when the panel, Settings and Benchmarks are
  all closed, and never ends an open window. Settings rebuilds its own style sheet on a Dark <-> Light
  switch; Recording > Browse… is the shell's folder picker (`nfua_common.qt.filedialog.folder`, a str,
  "" when cancelled: the folder stays).
- **Helper** `build/nfua-overlay-x` (C, `build.sh`; started at sign-in by `nfua-overlay --key-helper`,
  which hands it to the fixed user unit `nfua-overlay-keys`, "Overlay hotkeys", through the
  library's restart helper (`nfua_common.restart`: session environment, the old fixed name and
  numbered leftovers `nfua-overlay-keys-<n>` stopped first; `$NFUA_OVERLAY_KEYS_UNIT` in the unit's
  environment makes the helper run right there, and so does a copy whose cgroup is that unit
  (`nfua-overlay-keys.service` or `-<n>.service`, e.g. started by `nfua-shell --restart overlay`
  without the mark: it never starts its own unit again; `$NFUA_OVERLAY_CGROUP_FILE` stands in for
  `/proc/self/cgroup` in tests); the running helper is found by its lock
  (`/proc/locks`), `--key-helper --restart` sends it SIGTERM and starts the unit again):
  XInput 2.2 raw key events on the root window, so the hotkeys work while a full-screen game holds
  the keyboard (not when a program froze the devices). Passive: the key also reaches the game.
  Modifiers are read from the key map at the press (exact match: Alt+F10 is not Ctrl+Alt+F10).
  A held key (repeat presses without a release) and a second press of the same action within
  400 ms count once. A hotkey runs `nfua-overlay --hotkey ACTION`. The same helper shows the
  **status pill** in a corner: grey dot + "REPLAY" while the replay is armed, red dot + "REC m:ss"
  (counting, 1 Hz only while recording), nothing when off (shaped, clicks pass through, raised again
  when covered), and one **toast** at a time under it, saying the new state plainly ("Instant
  replay ON · keeping the last 2 min", "Recording stopped · saved 0:14 · <file>"); a saved-clip
  toast takes a click (or the Open-last-clip key, Alt+F7) and opens the clip. It reloads itself when the settings change (new keys, corner, colours). One
  copy per user; zero CPU while idle (poll on X + inotify).
- Default keys (user's choice, opt-in via `hotkeys_enabled`, off by default): Alt+Z panel · Alt+F10 save replay ·
  Alt+Shift+F10 replay on/off · Alt+F9 record · Alt+F8 microphone · Alt+F1 screenshot (whole screen,
  through Snip) · Alt+F7 open the last clip or screenshot · Alt+R FPS counter (MangoHud's own key, in
  the game) · Alt+Shift+F2 benchmark (kept separate from MangoHud's own Shift+F2 frame-log key).
  Print stays Snip's own key (pick an area). The desktop keeps Alt+Q (brightness); Alt+F2 / Alt+F3 stay
  the Run box / window menu.
- Global X11 hotkeys (`hotkeys_enabled`, default `false`): `nfua-overlay-keys` does not register raw
  XInput2 global hotkeys until the user turns `hotkeys_enabled` on in Overlay settings or Settings.
- **Screenshot** (Alt+F1, the panel's Screenshot tile): `snip --full [--at X,Y] --output FILE` — Snip,
  the shell's only screenshot tool, takes the whole monitor the game is on (X,Y = the middle of the
  window in front) without its overlay; the PNG goes to `<clips>/<Game>/Screenshots/<Game> <date
  time>.png`; the toast's click / Alt+F7 opens it. A Snip without `--full` gets a toast saying so (the
  panel tile then opens Snip's own overlay).

## Performance overlay (the in-game HUD, 2026-11-20)

Numbers over the game, drawn by MangoHud from the overlay's block in `MangoHud.conf`
(`nfua_overlay/hud.py` makes the lines, `stats.write_mango` merges them). Alt+R shows / hides it in
the game (`toggle_hud`), Shift+Alt+R starts the average and the lows again (`reset_fps_metrics`,
hotkey `hud_reset`), Alt+Shift+F2 logs an overlay benchmark run (MangoHud's own `Shift+F2` stays separate).
- **Presets** (`hud_preset`): Minimal (FPS alone, `fps_only`, small), **Pro** (default: FPS,
  average, 1 % / 0.1 % lows (`fps_metrics=avg,0.01,0.001`), frame time + its graph, GPU load /
  temperature / power, video memory, throttling marker, CPU load / temperature, RAM), Detailed
  (Pro + clocks, fan, hotspot, memory clock, FPS limit, V-Sync state, resolution, API, clock,
  history graphs of GPU load / temperature and CPU load, 55 % background, 85 % size), Custom
  (`hud_items`, a comma list, + the look keys). A preset decides items and look; position, offset,
  number colour, start hidden / shown and the update period are always the user's.
- **Items** (`--hud-items` lists them with group, row and why one is unavailable): frame rate,
  frame-time graph (line / histogram / throttling on it), graphics card (load row with temperature,
  hotspot, clock, power, limit, fan; video-memory row with memory clock / temperature; throttling;
  name), processor (load row with temperature, clock, power; per-core), memory (RAM, swap),
  session (V-Sync state, resolution, API, driver, Wine / Proton, clock, battery, network traffic:
  off everywhere), history graphs. Every item that is off is written `key=0` (MangoHud's own
  defaults would show it); network never (it takes interface names).
- **What a computer cannot give** (`hud.caps`, read only, under `$NFUA_GPU_ROOT`): left out of the
  lines and greyed in the menu with the reason, never shown as 0. NVIDIA: no hotspot / memory
  temperature; with the distribution's MangoHud (built without the NVIDIA management library, only
  NV-CONTROL) also no power / power limit / throttling. Intel: no fan, hotspot, own video memory.
  nouveau / no card: no card numbers. No sensor: no processor temperature; the RAPL counter
  root-only: no processor power; no battery; no swap set up.
- **Layout**: top-left / top-centre / top-right / bottom-left / bottom-right + offset, size %,
  background opacity, table or one line, labels in the accent / a colour per row / plain, number
  colour, outline, compact. `font_size` = 24 × the desktop scale (48 on this 4K screen at 200 %).
- **Start**: hidden (`no_display` in the block) or shown; Game Mode's launch line has
  `no_display` itself, so with it a game always starts hidden (the page says so).
- Changes reach a running game at once (MangoHud reloads its file; that hides the overlay again).
  Every way of changing a setting rewrites the block: `--set`, the daemon, the Settings page, the
  panel's preset tiles. Only the lines between the marks change; everything else in the file stays
  byte for byte (tested), a backup is kept once.
- **Menu**: Settings › Performance overlay (presets, a ticked list per group with the reasons
  under it, layout, behaviour, a moving preview with a 2× close-up of its corner); the Alt+Z panel's
  fourth row (Minimal · Pro · Detailed · Custom, Customise… opens that page, a small preview).
- `nfua-overlay --hud` prints the preset, what is shown, what is unavailable and the lines.
- **One game's choice** (`nfua-overlay --hud-env [PRESET]`, agreed with the Game Library
  2026-11-20; read only, also from a Claude session): prints a MANGOHUD_CONFIG fragment for
  current / minimal / pro / detailed / custom (exit 2 for anything else, nothing on stdout). The
  Library's `nfua-games --run` appends `,<line>` to MANGOHUD_CONFIG when it holds read_cfg:
  options in the environment beat the file, MangoHud.conf is never written for one game, and the
  file keeps giving Presets' live frame cap / V-Sync. The fragment is the full set (items that are
  off as `=0`, `fps_only=0`, `hud_compact=0`, `engine_short_names=0`, `horizontal=0`), list values
  joined with `+` (commas split environment options: MangoHud logs "Unknown option"), the user's
  position / offset / colour; never no_display, keys, the log folder, fps_limit / vsync / gl_vsync.
  Tested with the real counter: file says Minimal, the fragment shows Pro in that program only.
- **A game without MangoHud** (user report 2026-11-20: Overwatch's own launch option and GTA IV's
  launch.sh had no `MANGOHUD=1`, so Alt+R did nothing): on the overlay key the helper's
  `--hotkey fps` looks at the game in front (xprop: its pid; a game = Steam app id / Wine prefix)
  and reads `/proc/<pid>/maps` for `libMangoHud`; when it is missing a toast says "No Performance
  overlay in <game>: start it from the Game Library or put MANGOHUD=1 before its launch option
  (click: how)"; a click (`--hotkey hud_help`) opens the Performance overlay page. A 32-bit
  process (ELF class 1 of `/proc/<pid>/exe`) with `MANGOHUD=1` in its environment but no library
  gets "<game> is a 32-bit game: the overlay needs Proton's 64-bit mode (the Game Library does this
  for you)": Ubuntu ships MangoHud for 64-bit programs only (no i386 package, only
  MangoHud.x86_64.json; found with GTA IV, 2026-11-20). The game is named by Steam's name when known, else
  its window title, else its program (`GTAIV.exe` from the command line), never a window class
  like `Steam_proton`. Read only, only
  on the key press; no toast for a game that has it or for a window that is not a game. The page
  ("How games get the overlay") and the panel's Performance row say how games get it: the Game
  Library (loads it, hidden), its launch option `nfua-games --run %command%`, Game Mode's line, or
  `MANGOHUD=1` before a launch option / command; 32-bit games need Proton's 64-bit mode.
- **Decided by the user 2026-11-20**: (1) the HUD starts hidden at game start and shows with Alt+R;
  Game Mode's `no_display` stays and the page's note about it stays. (2) Ubuntu's MangoHud stays
  (no NVML reader): GPU power, power limit and throttling stay greyed with the reason; no package
  change.

## FPS counter, graphics card, benchmarks

- **One launch option per game**: the overlay asks for NO line of its own. The Settings / Benchmarks
  "Steam launch option" shows Game Mode's line (`nfua-gamemode --launch-option`: MangoHud with
  `read_cfg,no_display,output_folder=…,toggle_logging=Shift_L+F2,log_duration=60`), or without
  Game Mode `MANGOHUD=1 MANGOHUD_CONFIG=read_cfg,no_display %command%`. `read_cfg` makes MangoHud
  also read `~/.config/MangoHud/MangoHud.conf`; the overlay keeps a marked block there (FPS-only
  layout, `toggle_hud` = the FPS key, a fallback log key / folder), merged: keys the user set outside
  the block stay and win, a copy of the user's file is kept once as `MangoHud.conf.nfua-overlay-backup`,
  `install.py --undo` takes the block out. The counter is hidden at the start (`no_display`) and the
  FPS key shows / hides it inside the game. Frame cap / V-Sync of the Benchmarks window are written
  in place (`fps_limit`, `vsync`, `gl_vsync`). A per-game `<game>.conf` in that folder would replace
  MangoHud.conf for that game (MangoHud's rule). MangoHud reloads the file on a change, which hides
  a shown counter again (`no_display` comes back from the line).
- **Graphics card** numbers through NVML (`libnvidia-ml.so.1`, read only), `nvidia-smi` as the
  fallback: name, temperature, load, memory, clock, fan, power, power limit. AMD / Intel / nouveau
  through sysfs (the library's reader `nfua_common.gpu`, since audit H-41 the only copy; since
  library 0.2.36, which the Overlay requires, also the rules of which drivers count and the
  sleeping NVIDIA rules below; the app's `nfua_overlay/gpuinfo.py` keeps only gpu-screen-recorder's
  card, `--status` and the panel line. amdgpu
  `gpu_busy_percent`, `mem_info_vram_*`, hwmon
  temp / power / cap / fan / clocks; i915 `gt_act_freq_mhz`, xe `tile0/gt0/freq0`, Intel load from
  the game's fdinfo). Several cards (hybrid laptops): the card that renders the game in front
  (its fdinfo `drm-pdev`, NVML's process list, `__NV_PRIME_RENDER_OFFLOAD` / `DRI_PRIME`, else the
  desktop's boot_vga card); NVIDIA cards are matched to NVML by PCI bus id. A missing number is "—".
  A sleeping card (laptop dGPU in runtime suspend) is never woken (audit H-09): `power/runtime_status`
  is read first; on "suspended" / "suspending" / "error" no product_name, busy %, VRAM, hwmon or
  clock file is opened, the card keeps the name read while it was awake (else the maker's name) and
  the panel shows "powered down" / "unavailable" (`state` in `--status` / `--plan`). A sleeping
  NVIDIA card is never asked through NVML / nvidia-smi either (numbers or the process list; audit
  H-19): the panel shows its state with the name NVML gave while it was awake (also for a card the
  driver lists only in `/proc/driver/nvidia/gpus`: its PCI device's `power/runtime_status` decides).
  Cards that count (the library's real GPUs, `gpu.real_gpu_cards`): NVIDIA's driver, amdgpu, radeon,
  i915, xe, nouveau of a known maker (a server's management chip or a USB dock's display driver is
  listed in `--status` with `usable: false` and changes nothing).
  Root of every card file: `$NFUA_GPU_ROOT`, else `$NFUA_SYSROOT` (the test harness's hardware
  profiles), else `/`.
- **NVIDIA driver present** (audit H-19, the rule of `nfua_common.gpu.nvidia_present`): an entry in
  `/proc/driver/nvidia/gpus`, or a DRM card with vendor 0x10de bound to the driver `nvidia`. A
  `/dev/nvidiactl` node alone does not count (an Intel laptop can have a static one; opening it
  makes the kernel log an error), so such a laptop gets QSV / VAAPI, not NVENC.
- **Encoder per maker**: NVENC when NVIDIA's driver drives a card (as before); on Intel (i915 / xe)
  ffmpeg uses `hevc_qsv` / `h264_qsv` when ffmpeg lists them and the Intel media runtime
  (`libmfx-gen` / `libmfxhw64`) is installed; otherwise on AMD / Intel ffmpeg
  uses `*_vaapi` with the card's render node and gpu-screen-recorder its own VAAPI path (with
  `-fallback-cpu-encoding yes`); no usable card (VM, virtio) = the processor, Automatic picks the
  screen grab. `--plan` (`gpu`) and `--status` (`gpu`) name the maker and the encoder.
- **Benchmark runs**: the benchmark key (Alt+Shift+F2 by default, kept separate from MangoHud's Shift+F2
  in Game Mode's line) starts the frame log inside the game AND marks the run (label from the settings
  in force: frame cap, V-Sync, power limit); the log ends with the second press or by itself after Game
  Mode's 60 s,
  and the next log that appears gets the mark's label. Logs stay in Game Mode's logs folder (its
  Benchmark tab sees them too); the overlay's notes are `<Documents>/Benchmarks/runs.json`;
  "Forget" hides a run and never deletes Game Mode's files. Measures (average,
  1 % / 0.1 % lows, worst frame, stutters) come from Game Mode's `mangolog` module, loaded read
  only from its folder (a built-in copy of the arithmetic without Game Mode). The Benchmarks
  window lists the runs, changes the frame cap / V-Sync for the next frames, labels / deletes runs
  and draws frame times + the three FPS measures for up to four ticked runs. The power limit is
  only shown: changing it needs the Settings app's coming root helper. G-SYNC / VRR are never touched.

## Backend B: gpu-screen-recorder (the default once installed)

`tools/gsr-build.sh` builds gpu-screen-recorder 6.1.7 for this user (`~/.local`, no root, no
setcap; source verified by commit and by Arch Linux's pinned sha512; `--check`, `--status`,
`--undo`). Build packages it needs besides what is installed: `libva-dev libcap-dev`.
On X11 with an NVIDIA card it records the whole monitor only through NvFBC, which consumer cards
refuse, so here it records the FOCUSED WINDOW (`-w focused`, following focus; XComposite → CUDA →
NVENC, no processor read-back). Its replay lives in its own RAM buffer; the overlay saves with
signals (SIGUSR1 = all, SIGRTMIN+1…6 = 10 s … 30 min), records beside the replay with SIGRTMIN
(`-ro`), stops with SIGINT, and files every saved file (path on its stdout) under
`<Videos>/<Game>/` with the track titles (a copy without re-encoding). Each `-a` is its own track;
the microphone track records from the overlay's own PipeWire loopback node `nfua-overlay-mic`
(made while capturing), so muting never touches the real microphone. Setting `backend`: `auto`
(gpu-screen-recorder when installed, else the screen grab; if it fails to start the screen grab
takes over with a warning), `gsr`, `ffmpeg`.

## Settings window

`nfua-overlay --settings [PAGE]` (also the panel's gear and Settings tile, the menu entry's
Settings action). A navigation column like the shell's Settings app and nine pages written for a
first-time user: **Getting started** (what the overlay does, the hotkeys as key caps, the state
right now and which capture method runs and why, "Try it" turns the replay on), **Instant Replay**
(on at sign-in, length 30 s to 20 min with the memory it takes, quality), **Recording** (folder and
how files are named, file type, quality preset Low 20 / Balanced 35 / High 60 Mbit/s / Custom
with MB per minute, disk limit), **Capture** (Automatic / gpu-screen-recorder / Screen grab with
their pros and cons, FPS, size, codec, pointer), **Sound** (desktop and microphone tracks and
devices, a 3-second microphone test with a level bar), **Hotkeys** (each key as caps, Change…
refuses a key the overlay, the desktop or anything in the Key Binder's list already uses, with the
reason; corner of the status sign and the panel), **Performance overlay** (above), **FPS counter and benchmark** (how it works with
Game Mode's launch line, Copy), **Storage** (space used by the clips, open the folder, clips older
than N days to the Trash: off by default, only files with the overlay's own names). Every option
applies at once (capture options from the next replay / recording start, which the window says);
"Reset to defaults" per page. Older settings files carry over (`replay_minutes` → `replay_seconds`,
a stored bit rate → Custom quality).

## Commands

    nfua-overlay                 the panel          --settings    --benchmarks
    nfua-overlay --key-helper [--restart]
                                 the resident helper (sign-in step; a bare --keys still works): runs
                                 as the user unit nfua-overlay-keys ("Overlay hotkeys", one name, no
                                 number); a running helper is left alone, --restart replaces it
    nfua-overlay --hotkey ACTION panel save_replay replay record mic fps bench
    nfua-overlay --bench start|stop|toggle   --bench-live CAP [game|off|on]
    nfua-overlay --results       saved benchmark runs (JSON, read only)
    nfua-overlay --launch-option
    nfua-overlay --replay on|off|toggle
    nfua-overlay --save-replay [SECONDS] [--wait]
    nfua-overlay --record start|stop|toggle
    nfua-overlay --mic mute|unmute|toggle
    nfua-overlay --status [--json] | --get KEY | --set KEY=VALUE ...
    nfua-overlay --plan        what a capture would run (read only)
    nfua-overlay --events [SEQ]
    nfua-overlay --signin      at sign-in: replay on when `replay_at_signin` is set
    nfua-overlay --quit

Settings (`--status` lists them all): `replay_minutes` (1–20), `fps` (30 / 60 / 120),
`resolution` (native / 2160 / 1440 / 1080 / 720), `codec` (hevc / h264 / av1), `bitrate`
(Mbit/s), `container` (mkv / mp4), `desktop_audio`, `mic`, `mic_muted`, `desktop_source`,
`mic_source`, `folder`, `min_free_gb`, `replay_at_signin`, `dot`, `panel_corner`, `backend`,
`gpu_stats`, `hotkeys_enabled` (default `false`), hotkeys `key_panel key_save_replay key_replay key_record key_mic key_fps key_bench`.

Install (user space only): `python3 install.py` builds the helper, writes the launcher, the menu
entry (actions Settings, Benchmarks), the icon (slot `overlay.app`) and the sign-in step
(`nfua-overlay --key-helper`); `--status`, `--undo`. No root part, no desktop shortcut.

Files: settings `~/.config/nfua/overlay/settings.json`; logs `~/.local/state/nfua/overlay/`
(`daemon.log`, `capture.log`: the last capture's command and ffmpeg's warnings); state for
other readers `$XDG_RUNTIME_DIR/nfua/overlay/state.json` (`replay`, `recording`, `mic_muted`,
last event).

## Safety

- A Claude session (any `CLAUDE*` variable) never captures, saves, records or changes a setting:
  the command line refuses, and the daemon refuses socket clients with such variables. `--plan`,
  `--status`, `--events` stay open.
- Inside a test harness the capture refuses any screen but the harness's hidden one and any
  sound track that is not a stand-in command (`$NFUA_OVERLAY_AUDIO_DESKTOP` / `_MIC`).
- Children end with the daemon (parent-death signal), started from one long-lived thread.

## Tests

`bash tests/all.sh` (through `nfua-shell --test overlay`): `units` (hotkeys, plan, ring, joins,
clip names, gate), `helper` (raw keys incl. under a stand-in game's keyboard grab, dot, toasts,
panel keys, reload), `bench` (card numbers, MangoHud file, runs with stand-in frame logs, Game
Mode's engine against the built-in one), `dark` / `light` (panel, settings and benchmarks
windows on a hidden 4K screen at 2x, pictures in `$W/shots`), `life` (in one process: Recording > Browse… with
the library's picker hook, choose / cancel; Settings' sheet on Dark <-> Light; the idle quit vs an open Benchmarks window), `install` (fenced HOME), `daemon`
(end to end with tone generators as sound, the processor encoder, a stand-in game window with a
Steam app id), `hud` / `hudl` (Performance overlay: presets, rows, stand-in sysfs trees for
NVIDIA / AMD / Intel / nouveau / no card, the block in a stand-in MangoHud.conf with Game Mode's /
Presets' / user lines kept byte for byte, the settings page and the panel row with real clicks,
pictures, and the real MangoHud drawing the block over vkcube on the software Vulkan driver).
Never the real screen or microphone.

Test-only variables: `NFUA_OVERLAY_ENCODER`, `NFUA_OVERLAY_RING`, `NFUA_OVERLAY_AUDIO_DESKTOP`,
`NFUA_OVERLAY_AUDIO_MIC`, `NFUA_OVERLAY_IDLE_EXIT`, `NFUA_OVERLAY_STEAM`, `NFUA_OVERLAY_FFMPEG`,
`NFUA_OVERLAY_HOTKEY_CMD`, `NFUA_OVERLAY_GPU_FAKE`, `NFUA_OVERLAY_BENCH`, `NFUA_OVERLAY_SNIP`,
`NFUA_OVERLAY_MANGOHUD_LIB`,
`NFUA_OVERLAY_OPEN`, `NFUA_OVERLAY_SHOTS`, `NFUA_OVERLAY_PANEL_IDLE_MS`, `NFUA_OVERLAY_MONITORS` (`WxH+X+Y,...` instead of RandR), `NFUA_GPU_ROOT` (stand-in
sysfs / proc / dev root, shared name across apps; `gpu` suite builds the trees).

`probes/`: phase 0 probes (`nvfbc_probe.c`, `ring_probe.sh`, `real_sample.sh` = the user's
real-screen sample).
