# Performance Presets (`nfua-presets`)

NFUA OS program: a round wheel under the pointer (middle click on the empty desktop) with 2 to 6
presets that switch the game settings in one go: Game Mode, frame cap, V-Sync, GPU power limit,
power plan, the compositor and (prototype) the window effects.

The default wheel has four fixed sectors: top **Max FPS** (red), right **Max smoothness**
(purple), bottom **Normal** (white), left **Max beauty** (light blue, a prototype). Their colours
are keys (`colour_max_fps`, `colour_smooth`, `colour_normal`, `colour_beauty`, `#rrggbb`, empty
= the default); they also colour the Start logo glow. Python 3 + PyQt6 on the shared library `nfua_common`. Brief:
`<apps>/notes/briefs/nfua-presets.md`.

    nfua-presets                      edit the presets (or bring the open editor up)
    nfua-presets --wheel              show the wheel at the pointer
    nfua-presets --list [--json]      the presets, what each would do and when (read only)
    nfua-presets --apply NAME [--plan] [--quiet]
                                      apply by name, id or number; --plan = what it would do (JSON)
    nfua-presets --restore            apply the preset that puts back the saved settings (Normal)
    nfua-presets --daemon             the resident wheel (sign-in); outside its unit it moves into the
                                      user unit nfua-presets-wheel "Performance presets (wheel)"
    nfua-presets --restart            quit the wheel and start it again in that unit
    nfua-presets --status | --get KEY | --set KEY=VALUE | --keys | --quit | --version

Settings keys: `osd` (true: a short confirmation on screen), `theme` (follow / light / dark, the
editor's look; the wheel follows the shell mode), the four colour keys above (`--keys`).

## The wheel

- Opens centred under the pointer (kept on the screen at the edges), cut round with XShape: no
  compositor needed. XShape is 1-bit, so the shape is 2 px wider than the drawn circle and the
  screen under the wheel (grabbed just before it maps, from the screen it opens on) is painted
  there: the antialiased rim blends into the real background (no steps on a white page). A
  video under the wheel shows a still 2 px edge while the wheel is open.
- Choose: click a slice; or move the pointer towards a slice (the highlight follows the
  direction, also outside the rim) and click; keys `1`..`6`; arrows / Tab + Enter. The middle
  button clicks a slice too.
- Cancel: Esc, the centre, the right button, a click far outside, 20 s without a choice.
- The slice of the preset in force has a band on its rim.
- With exactly the four fixed presets they keep their places whatever the order in the list
  (`store.wheel_order`); any other list goes around from the top in list order. A name or line
  too wide for a narrow side slice is split in two lines.
- The desktop's middle press still holds the pointer when the wheel appears: the wheel takes
  the pointer and keyboard as soon as the button is up (tries every 40 ms for up to 3 s).
- Unit: the resident wheel always runs as the fixed user unit `nfua-presets-wheel`, description
  "Performance presets (wheel)" (the shell's unit table). The autostart's `--daemon` starts that unit
  through the library's restart helper (`nfua_common.restart.start_unit`) and returns; inside the unit
  (its cgroup, or the shell's restart command) it just runs. No user manager: it runs in place.
- Speed: a resident copy (`--daemon`, started at sign-in) keeps the wheel built and hidden; it
  has no timers while hidden. Measured on a hidden 4K screen at 200 %: request to first paint
  about 14 ms (28 ms round trip from the command; the background grab costs about 5 ms), 0 wake-ups while hidden, 68 MB resident
  (test `wheel_test.py`); without the resident copy the first
  `--wheel` starts it (about half a second).
- A chosen preset is applied by a separate short process (`run.py --apply ID`, the session's
  environment), so the wheel never waits for Game Mode or a password prompt.

## What a preset can set, and when it takes effect

| setting | how | when |
|---|---|---|
| Game Mode on / off | Game Mode's own command (`nfua-gamemode --on / --off`) | now |
| Game Mode CPUs: automatic split / your CPU map / no split | `nfua-gamemode --set cpu_mode=auto\|manual\|off` (set before Game Mode is switched on) | the next time Game Mode turns on |
| Frame cap: no cap, N FPS, or refresh rate - 4 (3 under 100 Hz) | `DXVK_FRAME_RATE` / `VKD3D_FRAME_RATE` in every compatibility tool's `user_settings.py` (GE-Proton) | Proton games started from now on |
| | `fps_limit` in `~/.config/MangoHud/MangoHud.conf` (MangoHud re-reads its file) | now, in games running with MangoHud that read the file |
| V-Sync on / off | `DXVK_CONFIG` (`dxgi.syncInterval`, `d3d9.presentInterval`) in `user_settings.py`; MangoHud `vsync` (Vulkan) / `gl_vsync` (OpenGL); OpenGL by card in environment.d: `__GL_SYNC_TO_VBLANK` 1 / 0 for a card on NVIDIA's driver, Mesa's `vblank_mode` 3 / 0 for AMD / Intel / nouveau (or no card), both on a hybrid PC | games started from now on |
| GPU power limit (W) | the Settings app's root helper `io.github.nfuaos.Gpu1` (`SetPowerLimit`, password prompt each time; the helper also keeps it for the next start; values outside the card's range are not sent) | now; "not available yet" while the helper is not installed; "not on this GPU" (skipped, the rest of the preset still applies) without an NVIDIA card on NVIDIA's driver; on a hybrid laptop it targets the NVIDIA card |
| Power plan | Power Options' command (`--plan NAME`) | now; a plan not offered on the PC is skipped |
| Compositor on / off | xfwm4's `use_compositing` through `xfconf-query` (only `nfua_presets/xfwm.py` writes it) | now |
| Window effects (Max beauty, prototype) | xfwm4's `move_opacity` / `resize_opacity` / `inactive_opacity` / `frame_opacity` (default 80 / 100 / 100 / 100 %: see-through only while a window is dragged) and window contents while dragging / resizing (`box_move` / `box_resize` off) | now; shows only while the compositor runs |

Never touched: G-SYNC / VRR. Max FPS and Max smoothness turn the compositor **off**; only Max
beauty turns it on, and only when the user applies it (wheel click, editor, `--apply`).

Things to know:
- **No frame cap and no `DXVK_CONFIG` in environment.d (since 2026-11-20).** environment.d is read
  once at sign-in; the whole session (Steam included) inherits the values, and Proton's
  `user_settings.py` only counts when the game's environment lacks the variable, so a cap there
  pinned every game to the value of the last sign-in and later presets were ignored. A preset
  removes `DXVK_FRAME_RATE` / `VKD3D_FRAME_RATE` / `DXVK_CONFIG` from
  `~/.config/environment.d/proton-fps-limit.conf` and Normal never puts them back. Only the OpenGL
  sync variable (`__GL_SYNC_TO_VBLANK` / `vblank_mode`) stays there: OpenGL has no per-game file.
  Proton games = `user_settings.py`, live = MangoHud.
- **An inherited cap is named.** When Steam or the desktop session (`/proc/<pid>/environ` of
  `steam` / `xfce4-session`, read only) still carries one of those variables with a different
  value (for the cap also `DXVK_CONFIG`'s `dxgi.maxFrameRate` / `d3d9.maxFrameRate`), the plan, the
  result step (`warning`) and the on-screen line say so and name the variables, e.g. "Steam and the
  desktop still carry an old frame cap of 156 (DXVK_FRAME_RATE, VKD3D_FRAME_RATE, DXVK_CONFIG
  dxgi.maxFrameRate, DXVK_CONFIG d3d9.maxFrameRate) from the last sign-in: sign out and in once
  (restarting Steam alone does not help: it inherits it from the desktop) for the preset's cap to
  apply"; only Steam carrying it: "restart Steam".
- **MangoHud reads its config file only when `MANGOHUD_CONFIG` is not set, or starts with
  `read_cfg`.** Game Mode's launch option has `read_cfg` first since 2026-11-19; an older copied
  launch option ignores the file, and so the live frame cap.
- Values are written into the existing lines; every other line, comment and entry of these files
  is kept. A file that does not exist (MangoHud.conf) is created with a header line.

## Max beauty (prototype, removable)

Compositor on, windows see-through only while dragged, window contents while dragging (above). A Game Mode that a preset turned on (Max FPS /
Max smoothness) is ended first: the plan says "ends Game Mode (started by the Max FPS preset)".
Refused, with a note, while a game runs or while a Game Mode the user started (Win+G) is on. Who
started Game Mode: when a preset switches it on from off, the state file keeps
`gamemode_owner` = that preset and Game Mode's `since`; it counts only while `since` is
unchanged (off and on again by hand = the user's) and is cleared when Game Mode goes off.
Leaving Max beauty (any preset that does not set the window effects / compositor itself) puts
back Normal's values. It lives in `nfua_presets/beauty.py`: deleting that file drops the setting
and the fourth default preset; saved presets lose the setting at load, the rest works.

## Start logo glow

After a preset is applied the taskbar is told which one is in force:
`nfua-taskbar --logo-state preset-<id> on` (and `off` for the one before; Normal turns the glow
off and none on). The taskbar draws the glow in the preset's colour. A taskbar without that state
answers "unknown logo state": the preset still applies, the answer is kept in the result
(`"logo"`).

## Normal (the saved settings)

The first preset applied saves the old value of everything ANY preset of the list can change
(files, Game Mode, power plan, GPU limit, compositor, window effects): Normal puts back exactly
what was there: per file and key ("the key was not there", "the file was not there"), per xfwm4
key (a key that was not set is removed again) and per command-backed setting. Presets changed
in the editor later add whatever they change for the first time. The preset with "puts back the settings" (Normal by
default) writes those values back, removes keys and files that only exist because of a preset,
and forgets the snapshot. Lines the user changed meanwhile in other keys stay. State:
`~/.local/state/nfua/presets/state.json`.

## State file (contract with the taskbar)

`~/.local/state/nfua/presets/state.json` is replaced atomically (temp file + fsync + rename) on
every apply and every Normal. Keys others may read:

- `active`: id of the preset in force (`max-fps`, `smooth`, `normal`, `beauty`, or a custom id).
- `active_name`: its name.
- `active_colour`: the Start logo glow colour, `"#rrggbb"`: the preset's wheel colour with the
  same hue, lifted to read as a glow on the dark taskbar (HLS lightness at least 0.68, a quarter
  of the way to white). Defaults: Max FPS `#ff6978`, Max smoothness `#be80f9`, Max beauty
  `#6acdfa`; a changed wheel colour (`colour_*` key or the editor) changes the glow with it.
  `null` for Normal (any preset that puts the settings back) and when no preset was applied yet.
  Always present; a reader treats a missing key as `null`.

The taskbar reads `active` + `active_colour` for the Start logo glow.

## Start button & wheel (the editor, two tabs)

One window, "Start button & wheel": `nfua-presets` / `nfua-presets --configure wheel|start`, the menu
entry (action "Start button & wheel"), the wheel's right click (cancels the wheel and opens the
Wheel tab), and later the taskbar's Start button right click and Settings (they run
`nfua-presets --configure start`).
Each tab's page sits in a scroll area (Wave B2 X5): the pages need about 1180 x 925 logical pixels, so before
the window could not get smaller than that and was cut off on a 1366 x 768 screen; now it opens at 1180 x 800
kept inside the work area (`nfua_common.qt.winstate`) and a smaller window scrolls. A square that is "off" and
not drawn has no fill: its label uses the window's text colour and follows a live Dark <-> Light switch (it was
white, invisible in Light). Preset names in the glow list are shown as text (a "<" or "&" in a name is escaped).

**Wheel tab**: 2 to 6 sectors, order = around the wheel from the top (Add / Remove / Up / Down,
Reset to defaults = the four pre-baked presets). Per sector: name, "Show the name and the short line"
(off = a bigger icon only, `show_text: false`), icon (slot, or "Picture file..." = any picture the
user picks in the shell's Open dialog (`nfua_common.qt.filedialog`: the chooser portal, Qt's dialog in the
shell's look without one), `icon_file`, stored as a `~/` path, fitted into the square with its aspect kept, never
recoloured; a picture that cannot be read falls back to the slot), colour, "puts back the settings",
and per setting "Leave as is" or a value (Game Mode on / off, CPUs, frame cap, V-Sync, GPU W,
power plan, compositor, window effects), with the short when-note under each. Live preview =
the wheel's own paint code (`wheel.render`) in both looks, and the Start glow colour each sector
gives (`store.glow_colour`, the state file's `active_colour`). Save checks the list (unique names,
values in range). Apply now saves first. File: `~/.config/nfua/presets/settings.json`.

**Start button tab** (`ui/starttab.py`, data `nfua_presets/logopatterns.py`, the taskbar's contract v1):
a pattern library (built-ins from `nfua-taskbar --logo-patterns --json`, ids `builtin:...`, read
only; "Duplicate" makes an own copy), the constructor on the logo's 3x3 grid (per square a colour,
ink, accent, "off" or "what is under"; "off" squares not drawn or dark; background glow = accent or
an own colour, strength 0-100 %, size 40-100 % of the button; steady / pulse / breathe with its
period, only the glow animates), the whole Start button previewed at Small / Medium / Large in both
looks, classic or modern taskbar (`nfua-taskbar --logo-render ... --button --style --bar-size`,
pixel exact; without it an approximate drawing, said so under the preview), program rules ("when
<process / program file / window class> runs / is in front -> pattern", list order = priority,
each with "This rule is on"; renaming, adding or deleting a pattern keeps the selected rule and its
own pattern in the rule fields; "Running programs..." lists the taskbar's open windows
(`--windows --json`), else the user's own processes), and the off switch: "Turn the Start button
effects off" (a plain logo: no glow, patterns or recording signals; taskbar key
`start.logo_effects`) with "Still show the microphone and camera signals" under it (enabled only
while off, unticked by default; key `start.logo_privacy`), both
written on Save with `nfua-taskbar --set KEY=VALUE` (the Settings row writes the same keys). File
`~/.config/nfua/taskbar/logo-patterns.json`, written only here, atomically, after our checks and
the taskbar's `--logo-check`; keys this side does not know are kept.

## Safety

- A Claude session (any `CLAUDE*` variable) changes nothing: `--apply` is refused (exit 1), the
  editor's Apply now is greyed; `--list --json` and `--apply NAME --plan` work.
- Inside a test harness every file written and every program run must lie inside
  `$NFUA_PRESETS_FENCE` (the test's folder); no fence = nothing is written or run. Tests use a
  fake home and stand-in Game Mode / Power Options / OSD / Desktop / taskbar / `xfconf-query`
  commands, and `tests/all.sh` checks the account's real files and the real xfwm4 keys
  (compositor, opacities, box_move / box_resize) are unchanged afterwards.
- Programs started without `CLAUDE*` variables; no root, no sudo.

## Icons (slots, `assets/slots.json`)

| slot | where | sizes |
|---|---|---|
| `presets.app` | editor window, menu entry, launcher icon | 16-256 |
| `presets.maxfps` | wheel slice / editor choice "Speed" (Max FPS) | 24 |
| `presets.smooth` | wheel slice / editor choice "Gauge" (Max smoothness) | 24 |
| `presets.normal` | wheel slice / editor choice "Back" (Normal) | 24 |
| `presets.custom` | wheel slice / editor choice "Flash" (new presets) | 24 |
| `presets.beauty` | wheel slice / editor choice "Sparkle" (Max beauty) | 24 |

All tinted; today the library's free fallback set, until the user assigns a source.

## Install

`python3 install.py` (user space only): launcher `~/.local/bin/nfua-presets`, menu entry, icon,
autostart of the resident wheel, and the desktop's middle click set to `nfua-presets --wheel`
through the Desktop's `--get / --set middle_click` (the old value kept; a Desktop without `--set`
is named and left alone). `--status`, `--undo` (puts the old middle click back unless it was
changed since), `--no-desktop-hook`.

**Package (NFUA OS, M3):** `install.py --system --destdir DIR` stages the package `nfua-presets`
(architecture all; `packaging/package.toml`) under DIR only: the code in `/usr/lib/nfua/nfua-presets`
(no tests, shots, packaging, install.py), `/usr/bin/nfua-presets`, the menu entry, the icon drawn from
its slot at stage time (Qt's caches in the stage's scratch folder) and the NFUA session's sign-in entry
`/etc/xdg/xdg-nfua/autostart/nfua-presets.desktop` (`nfua-presets --daemon`, `OnlyShowIn=XFCE;`): the
resident wheel only stays ready, nothing is applied before the user picks a preset. Not in the
package: the desktop's middle click (a per-user setting of the Desktop; on a fresh account it opens the
wheel only once the Desktop's own default names `nfua-presets --wheel`). The user install above is
unchanged (test `tests/system_stage.py`: the same files, texts and words as before the package mode).

## Tests

`tests/all.sh` (through the shell's test runner, id `presets`): `system_stage.py` (the package
layout, nothing outside DESTDIR, the staged copy answers `--status`, and the user install compared
with `tests/data/user-install-3261226.json`, the last commit before the package mode; `--record`
rewrites it from git), `engine_test.py` (files, plans, gate, fence,
snapshot / Normal, settings checks, Steam environment, never the compositor), `editor_test.py`
(offscreen), `configurator_test.py` (offscreen: both tabs, text off, picture file (the Open dialog through a stand-in
of the library's Qt dialog: choose, cancel, a list answer; no direct QFileDialog), preview, glow
colours, patterns, rules (the selected rule and its pattern kept across pattern edits), off switch + privacy keys, the file and its checks, the taskbar's v1
commands as stand-ins (`--logo-render --button`, `--logo-patterns`, `--logo-check`, `--windows`,
`--get` / `--set`); look
sheets `shots/configurator-wheel|start-dark|light.png`), `wheel_test.py dark|light` (hidden 4K screen at 200 %: open time, shape, pointer,
keys, cancel paths, apply process, Normal, edge, pointer still held, idle wake-ups, pictures in
`shots/`), `install_test.sh`, and the real-files check.

## Files

| file | what |
|---|---|
| `run.py` | command line (no Qt unless a window is needed) |
| `nfua_presets/levers.py` | the settings: read, plan, apply |
| `nfua_presets/xfwm.py` | xfwm4 keys through `xfconf-query`; the compositor |
| `nfua_presets/beauty.py` | Max beauty (window effects), a removable part |
| `nfua_presets/kvfile.py` | single-key edits of KEY=VALUE files and `user_settings.py` |
| `nfua_presets/engine.py` | plan / apply / snapshot / restore, the confirmation line |
| `nfua_presets/store.py` | presets file, checks, state file |
| `nfua_presets/fence.py` | Claude gate, test fence |
| `nfua_presets/feedback.py` | OSD text panel, else a notification |
| `nfua_presets/logopatterns.py` | Start button patterns + program rules (file, checks, the taskbar's renderer) |
| `nfua_presets/ui/` | `app.py` (resident copy, socket), `wheel.py`, `configurator.py` ("Start button & wheel"), `editor.py` (Wheel tab), `starttab.py` (Start button tab) |

## Graphics cards

The library's reader `nfua_common.gpu` (since audit H-41 the only copy; since library 0.2.36, which
the presets require, also the kind by driver family `gpu.driver_family` and the card list
`gpu.real_gpus`; `nfua_presets/gpu.py` keeps only the presets' words for the reason) finds the cards under `$NFUA_GPU_ROOT`
(else `$NFUA_SYSROOT`, the test harness's hardware profiles; unset = `/`): `sys/class/drm/cardN` (never connectors
or render nodes, never card0 assumed), vendor id, driver (the `device/driver` link, else
`DRIVER=` in uevent), PCI slot, `boot_vga`. Only real graphics processors count (NVIDIA's driver,
amdgpu, radeon, i915, xe, nouveau of a known maker): a server's management chip or a USB dock next to
one card does not make a hybrid PC. Kinds: nvidia (only NVIDIA's driver), mesa (only Mesa drivers,
an AMD APU next to a Radeon card too), hybrid (NVIDIA's driver next to a Mesa one), none (no card,
or only firmware / virtual / plain display ones). The card that renders a game: the running game's
fdinfo `drm-pdev` with engine time (Game Mode's `game_pids`; an entry without `drm-client-id` is no client), else `__NV_PRIME_RENDER_OFFLOAD` / `DRI_PRIME` in its
environment (`DRI_PRIME` also as `vendor:device`), else the desktop's card; with no game running, the card that does not drive the
desktop (the PRIME dGPU). Plans name it only on PCs with more than one card; a PC with only NVIDIA
cards gets exactly the plans and files it got before (tested side by side with the old commit).
A sleeping card (a laptop's discrete card in runtime suspend) is never woken (audit H-09):
`device/power/runtime_status` is read first; on "suspended" / "suspending" / "error" `product_name`
is not opened, the card keeps the name read while it was awake (else the maker's name) and gets
`state` "powered down" / "unavailable"; it still counts for the levers (kind, V-Sync keys, game card).
