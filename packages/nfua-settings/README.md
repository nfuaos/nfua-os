# Settings (nfua-settings)

The NFUA OS Settings window (dark or light, Python 3 + PyQt6) for this Xfce/X11 desktop. It is the one
place to see, and where it is safe change, the real options of the shell apps in `<apps>`
(`<apps>` = the folder that holds this app and its sister apps side by side; `store.apps_dir()`).
Built 2026-11-14. Brief: `notes/briefs/win10settings.md`. Notes: `notes/win10settings.md` (the notes keep their file names).
What every app really stores, and how it may be changed: **`SETTINGS-MAP.md`** (read it before adding a page).

## Use
    nfua-settings                       open or raise the window (single instance)
    nfua-settings --status              JSON: running, pid, visible, page (read-only; nothing to set)
    nfua-settings --page notifications  open that page (deep link); a running window switches to it
    nfua-settings ms-settings:taskbar   same, Windows style
    nfua-settings --list-pages          page names and aliases
    nfua-settings --list-pages --json   the same for programs (see "Page list for other programs")
    nfua-settings --quit                close the running window

Home page: category tiles + "Find a setting". Inside a category: page list on the left, back arrow
(also Backspace, Alt+Left, mouse back button), F5 re-reads the page. The page is also re-read whenever
the window gets the focus, so it always shows what is in the files. Size and place are remembered in
`~/.config/nfua/settings/config.json`. An unknown page name exits with code 2.

Not a resident daemon: the process ends when the window closes. Not a default handler, no hotkey, no
pin (waiting for the coordinator's go). Launcher: `install.py` (`--undo`) writes
`~/.local/bin/nfua-settings`, `~/.local/share/applications/nfua-settings.desktop` and the icon.

## Names (rebrand phase 4, wave 1, 2026-11-20)

- Command `nfua-settings`; launchers `nfua-settings`, `-system`, `-mouse`, `-control`; window classes and sockets
  `nfua-settings[-system|-mouse|-control|-project]-UID.sock`; Win+P sign-in entry `nfua-settings-project.desktop`;
  environment `NFUA_SETTINGS_*`; the library is `nfua_common` (`$NFUA_COMMON`, `$WIN10COMMON` read only as a fallback).
- Own folders `~/.config/nfua/settings` and `~/.local/share/nfua/settings` (cache `~/.cache/nfua/settings`):
  the first start copies the old `~/.config/win10settings` / `~/.local/share/win10settings` once
  (`store.migrate()` = `nfua_common.paths.migrate`, never in a Claude session); `install.py` then renames the old
  folders to `<old>.migrated-<date>` (never deleted); `--undo` renames them back and sets the new ones aside
  (`<new>.undone-<date>`).
- Other apps: commands through `store.tool` / `pages.common.on_path` (new name first, then the old one, from the
  library's `apps` rows); their folders through `store.project`; their config files through `store.app_config`
  (`~/.config/nfua/<app>` once that app moved, else its old folder); launchers through `store.launcher_file`.
- No old names are installed (wave 2c, 2026-11-21: `install.KEPT_OLD` is empty); an old command link or launcher left
  by an earlier install is not touched (the coordinator removes them), `--status` shows a moved-out one as "moved".
  A window started by the old code is still asked on its old socket (`wire.ask`) until the next restart. Test: `tests/phase4_test.py`.

## Page list for other programs (`--list-pages --json`, 2026-11-15)
Read-only, no Qt, no window, about 0.06 s; made for the Search app (Win+S), which must not keep its own
copy of the names. `pagelist.py` builds it from the page data. A JSON list, pages in home-page order, then
the classic windows:

    {"name": "display", "title": "Display", "group": "System", "aliases": [],
     "keywords": "brightness gsync compositor resolution monitor change dim night ...",
     "exec": ["nfua-settings", "--page", "display"], "kind": "page"}
    {"name": "system-classic", "title": "System", "group": "Control Panel", "aliases": ["sysdm.cpl", "control-system"],
     "keywords": "...", "exec": ["nfua-settings", "--system"], "kind": "classic"}

- `name` (and every alias) opens with `nfua-settings --page NAME`; this also holds for the classic windows
  `system-classic` and `mouse-properties` (`run.py` starts `--system` / `--mouse` for them).
- `group` = the category title ("System", "Network & Internet" ...), "Control Panel" for the classic windows.
- `keywords` = lower-case words, each once: the page's own keywords, then the titles and keywords of its
  controls (headers, switches, lists, buttons, links; not the notes). The title is not repeated in it.
  A page drawn by its own widget (Display's slider, Storage, Mouse, Status, Region) has its control words in
  the `keywords=` of its `custom(...)` item in `pages/*.py`: add the words there when such a widget gets a new
  control. The classic windows' words are the `CLASSIC` table in `pagelist.py`.
- `exec` is an argument list (no shell). New fields may be added later; the seven above stay.
- Protocol P2 (Wave B2 M-46, 2026-11-27): the classic windows and every Control Panel item (`kind`
  "control-item", `exec` `--control --item ID`) also carry `"icon"`: an icon theme name, the item's own picture
  as the Control Panel draws it (`nfua-settings-cp-<name>`, installed by `install.py` from `assets/cpicons/` in
  every launcher size; `cpitems.theme_icons()`), or for an item drawn with an app's icon (`launcher:NAME`) that
  app's own icon name (e.g. `nfua-security`); the classic windows `nfua-settings-system` / `-mouse` / `-control`.
  `"icon_file"`: the 48 px picture file of it (for a reader that does not find the name yet, e.g. before the
  next install). Pages carry no icon (Search shows the Settings icon for them). The Search app's catalog reads it.
- The text form of `--list-pages` is unchanged. Test: `tests/pagelist_test.py` (in `tests/all.sh`).

## Pages (30)
| Category | Pages (deep-link names) | Writable today |
|---|---|---|
| System | `display`, `advanced-display`, `sound`, `storage`, `notifications`, `clipboard`, `events`, `multitasking`, `alttab`, `about` | monitor brightness (slider), G-SYNC (only `gsync on/off`), Notification Center options + focus assist, per-app notification switches, clipboard position / limits / persistence / excluded apps + Clear, event watcher options, Alt+Tab switcher options, Snap Assist on / off (on Multitasking; `nfua-alttab --set snap_assist`) |
| Devices | `bluetooth` (only with an adapter), `mouse` (also `mousetouchpad`), `typing` | mouse: primary button, cursor speed, wheel lines (+ the classic Mouse Properties window); typing: nothing (shown) |
| Network & Internet | `network` (also `network-status`, `ethernet`) | nothing (read-only status page) |
| Personalisation | `background`, `desktop-icons`, `colours`, `taskbar`, `start`, `window-frames` | wallpaper fit, 13 desktop switches, 24 taskbar options, Start menu look, app modes (Task Manager, Notepad, Start), window frame sizes and colours (behind Apply) |
| Apps | `defaultapps`, `startupapps`, `explorer`, `app-options` | default apps (xdg-mime), Explorer view + copy window options, Notepad, Photo Viewer, Snip, Task Manager and Paint options; startup = list from NFUA Startup + button to its window |
| Time & language | `dateandtime` (also `datetime`), `region` (also `regionformatting`, `dateandtime-region`), `language` (also `regionlanguage`), `keyboard-layouts` (also `language-keyboard`, `input-layouts`) | clock format + first day of week (shell-wide), NTP, time zone, automatic time zone (GeoClue, off by default), taskbar clock formats; regional format (Apply) + other programs (system after a question, or only my account); display + preferred languages, add / remove languages (App Installer), sign-in screen language; keyboards, AltGr, Compose |
| Search | `search-index`, `search-permissions` | 11 Search switches |
| Update & security | `windowsupdate` | nothing; "Check patches" runs plain `check-patches` (report only) |

203 values are writable, 41 are shown locked. Every item shows the command or file behind it and how the
owning app picks a change up. Locked items say why.

## Keyboard shortcuts (`keyboard-shortcuts`, also `hotkeys`, `shortcuts`; since 2026-11-16)
Devices > Keyboard shortcuts (`shortcutspage.py`, back end `shortcuts.py`; Typing and Control Panel > Keyboard link to
it). Every global key binding in four groups: shortcuts that start programs (xfconf `xfce4-keyboard-shortcuts`
`/commands/custom/*`) and window manager keys (`/xfwm4/custom/*`), both editable; keys the shell's own programs hold
(nfua-alttab, nfua-keys, snip-print-watch, ctrl-shift-layout, caps:menu, nfua-scroll), read-only with the owner; and
bindings set in other programs (review only). Each row: keys as Windows writes them, what it does, where it comes
from (this shell's default / Xfce / your change / added by you). Search, Export list (text on the clipboard).
- **Editing**: Change… / double-click / Enter, or Add a shortcut: press the keys (Esc alone stops recording), the
  command or the window action, Remove. Every combination is checked against everything, the held keys included,
  before OK. Nothing is written before **Apply**; Cancel changes drops the rest.
- **Sync design (coordinator, 2026-11-16, "C: overlay")**: `<apps>/xfce-move/bin/apply-hotkeys.sh` stays this
  shell's defaults and is never written here. Apply writes the live channel AND `~/.config/nfua/settings/hotkeys.json`
  (`{"version": 1, "set": {path: value}, "removed": [path]}`); `nfua-settings --apply-hotkeys` replays it (the record
  calls it at its end), `--apply-hotkeys --check` prints JSON of its commands for `nfua-shell --doctor`. Restore
  defaults keeps a backup of hotkeys.json, removes the keys you added, and sets the record's keys again.
- Test: `tests/shortcuts_test.py` (stand-in xfconf-query channel and record in the sandbox, real key presses on a
  private screen with a window manager).

## Taskbar page (`taskbar`; built from `nfua-taskbar --keys` since 2026-11-16)
`taskbarkeys.py` reads the taskbar's own table (`nfua-taskbar --keys`; `python3 <apps>/nfua-taskbar/taskbar.py
--keys` while the launcher does not pass the option on). The page shows Windows' switches first, in Windows' order
and words: Lock the taskbar, (auto-hide once the taskbar has it), Use small taskbar buttons, Use Peek, Show badges,
Taskbar location on screen (greyed "Coming soon" until every app follows the bar; `TB_LOCATION_READY`), Combine
taskbar buttons, Notification area (link to nfua-tray), Turn system icons on or off, Search, Task View, Pinned
apps. Then "More options: <part>" with every other key of the table: true / false = switch, a / b / c = drop-down
(the taskbar's own names), whole numbers = number box, decimals and text = text box, JSON = read-only with how to
set it. A key the taskbar adds later shows up by itself. Read with `--status`, written with `--set`.

## Personalisation: slideshow, frame styles, taskbar icons (since 2026-11-19)
- **Background** (`background`): "Background" Picture / Solid colour / Slideshow = Desktop key `wallpaper.mode`
  (not written = Picture when an image is set, else Solid colour). Slideshow: `wallpaper.slideshow` =
  `{"folder": path, "interval_min": 1|10|30|60|360|1440, "shuffle": bool}` (Settings' fallbacks until the Desktop's
  DEFAULTS name them: "", 30, false); the fit stays `wallpaper.style`. Settings writes the keys; the Desktop draws.
  Links to Colours (Light / Dark) and Window frames.
- **Window frames** (`window-frames`): Style = `button_style` (current / flat / outline), `corner_radius` 0-12
  ("Rounded window corners"), `accent_border`, `accent_color` through `nfua-frames --set` on Apply, like the rest;
  "not available" while the installed generator lacks a key. `framespreview.py` draws an active and an inactive
  frame from the values on the page (waiting ones too): no theme build.
- **Taskbar** (`taskbar`): "Select which icons appear on the taskbar" on the page itself: `tray.show_all` and one
  switch per known icon (`tray.order` + the bar's shown / hidden icons from `--status`), writing the whole
  `tray.shown` list through `--set`; the classic window stays a link. "Turn system icons on or off" in Windows'
  order (Clock, Volume, Network, Power, Input Indicator, Location, Notification Center, Microphone); a part the
  taskbar has no `system_icons.*` key for is shown greyed.

## Display > Scale and layout (since 2026-11-16; library 0.1.23+, plan `notes/briefs/scale-setting.md` step 6)
The desktop's "Display settings" opens this page: `nfua-settings --page display`.
"Change the size of text, apps, and other items": Windows' list 100 % to 300 % in 25 % steps (`SCALE_STEPS`
= the library's `scale.STEPS`; since 2026-11-19, was the library's stage 1 = 100 / 200). "(Recommended)" =
`nfua_common.scale.fit_scale()` (0.2.33+) of the widest screen in use (`pages/system.scale_recommended`,
2026-11-26): the same value a fresh user gets as the default and the login screen's "auto" scale (density / 96 dpi
in 25 % steps, never fewer than 720 logical pixels in height; this 32" 4K: 150 %, a 13" 2560 x 1600: 200 %, not
225 %). Nothing changes before the next sign-in, so the scale has no keep-or-revert question.
**Display resolution / Refresh rate** (since 2026-11-19): the Advanced page's `ModeWidget` with the same revert
helper and 15 s "Keep these display settings?", on its own reader (`displaypage.DisplayModeBlock`, xrandr only).
**Black screen after a revert** (HDMI link that does not train): `modeguard.py` checks the monitor has a mode in
force; if not, `display.wake_screen`: `xrandr --output OUT --auto` (the one xrandr mode set, it only trains the
link), the old metamode through the driver again at once (token back), then `display-fix` when installed; the
steps go to `<state dir>/woken`, the result is "reverted" or "failed: no picture …". The choice is written only through the library (`scale.set_shell_scale`,
`~/.config/nfua/shell/scale.json`), never xsettings or `~/.xsessionrc`; `nfua-scale-signin` applies it at the next
sign-in. "Some apps won't respond to scaling changes until you sign out" and **Sign out now** (asks first, No is the
default; then `xfce4-session-logout --logout`). Both refuse from a Claude session. The read-only Scale row of
Advanced display stays. **Scale shown = the effective one** (H-21, 2026-11-26, `display.scale_parts`): the session's
Qt factor (set at sign-in from scale.json), else the shell setting; "175 %" on a 1.75x laptop, never GDK's whole-number
window scaling (1 there), which stays a detail; a setting changed this session adds "N % from the next sign-in". Test: `tests/scale_test.py` (sandbox `NFUA_SHELL_SCALE_FILE`, stand-in sign-out).

## Portability (audit notes/briefs/nfua-hw-portability.md, 2026-11-19)
Display: a mode change replaces only the chosen display's metamode entry (driver DPY names through
`nvidia-settings -q dpys`), the others stay with their place; no NVIDIA driver = one guarded xrandr call with
exact rates (59.94 / 119.88); "Select a display" with several monitors. Scale "(Recommended)" = the library's
`fit_scale()` of the widest screen in use (see Display > Scale and layout; this 32" 4K: 150 %). First window size fits the screen (1130 x 800
at most). Storage finds LUKS / LVM roots (nested children). The mouse guard leaves touchpads alone. System
lists every graphics card. Laptop brightness through the OSD CLI (see Laptop pages).

## Laptop pages: Devices > Touchpad, System > Battery, laptop brightness (since 2026-11-19)
Left out of the window where the hardware is missing (`Page.shown`: udev's database ID_INPUT_TOUCHPAD, /sys
power_supply Battery not scope Device); this PC shows neither. Touchpad (`touchpad.py`, libinput through
xinput set-prop + xfconf pointers like the Mouse page): on / off, leave on with a mouse (Send Events Mode),
tap to click, two-finger tap = right click (Tapping Button Mapping), natural scrolling, scroll speed 1-9
(Scrolling Pixel Distance 50..10), turn off while typing. Battery (`battery.py`): charge, time left, power
draw, Battery health (full against design capacity), Battery saver = powerprofilesctl power-saver (off: the profile
before). A controller that makes its numbers up (H-37: `cycle_count` 0 and full == design, energy or charge pair; the
taskbar's battery part has the same rule) gets no time to full and "Health: Unknown". A touchpad switched off here is
listed by X as `∼ … [floating slave]`; `mouse.devices()` keeps such pointers (`"floating": True`; a floating keyboard
is left out: no pointer property), so the page shows it as off and it can be switched on again (H-27, 2026-11-26). Display > Change brightness
on a laptop panel goes through `nfua-osd brightness N --device ID --no-show` (`brightness.panel()`), a
desktop keeps the DDC/CI path. Test `tests/laptop_test.py`.

## Laptop essentials: charge limit, Bluetooth without a driver, fingerprint (Part 2 Wave B, 2026-11-26)
All three change NOTHING on a computer without the hardware (this PC: no battery, no Bluetooth, fprintd installed but
no reader): rows and pages are left out, nothing is installed, no daemon is started.
- **System > Battery > Charge limit** (`chargelimit.py`, rows in `pages/laptop.py`): only where the kernel's
  `/sys/class/power_supply/<battery>/charge_control_end_threshold` exists, else a vendor laptop driver's
  `/sys/devices/platform/lg-laptop/battery_care_limit` (80 or 100 only). "Stop charging at" 100 / 90 / 80 / 70 / 60 / 50 %
  (vendor: 80 / 100), the description says what 80 % means, an amber line warns about low limits; no hard block.
  The change goes to a NEW small root helper `io.github.nfuaos.ChargeLimit1` (`service/chargelimit_helper.py`, standard
  library + gi, bus-activated, exits after 60 s idle): value checked before the password, polkit
  `io.github.nfuaos.chargelimit.set-limit` = auth_admin (the password every change), CLAUDE* callers refused, written to
  every battery and read back (rolled back on a refusal), kept in `/var/lib/nfua-settings/charge-limit.json`. A boot unit
  `nfua-settings-charge-limit.service` (`--boot`, waits up to 30 s for the driver) puts it back at every start. Why a new
  helper and not a method of Gpu1 / Locale1: other hardware, installed only on computers that have the file, its own
  polkit action with no kept password, and a version bump of Gpu1 would mark every desktop's helper "older".
  `install.py --helper` (AS USER) installs the helper, its D-Bus / polkit files and the unit (enabled) only where the file
  exists; elsewhere it says "skipped" and `--status` shows those five files "not needed"; `--undo` disables and removes
  them. While the window waits for the password it keeps drawing (`chargelimit._call_waiting`).
  **Round 2 guards (2026-11-27, all three root helpers: charge limit 1.1, Gpu1 1.2, Locale1 1.1):** a battery whose
  end threshold is refused or reads back wrong after its start threshold was lowered gets that start back too; a
  caller whose parent chain is deeper than 128 is refused (fail closed, like an unreadable process); at most
  `MAX_REQUESTS` (4) requests are worked at once, one more is answered `Busy` at once (no flood of root threads while
  password prompts wait; the writes themselves stay one at a time under the helper's lock); root's environment scrub
  keeps `NFUA_`, `LD_`, `PYTHON` only. `install.py --helper` and its undo reload the system bus with
  `sudo busctl --system call ... ReloadConfig` (was a plain busctl after install only). Test `tests/helperguards_test.py`.
  **No page rebuild during a write (2026-11-26, live on a laptop):** that wait is a nested event loop, and a refresh
  queued meanwhile (the window is activated again when the password prompt closes) replaced the page inside it: the
  combo was deleted while Qt was still delivering its signal, and Settings died with SIGSEGV in
  `QComboBox::textActivated` right after 100 -> 80 succeeded. Now every row's write (`ItemWidget._changed` / `_action`)
  runs inside `SettingsWindow.writing()`: while one runs, `_show_page` (refresh, a nav click, a link) only notes the
  newest page asked for and builds it from the event loop right after the write; Home asked for meanwhile wins. This
  covers every model row of every page (Battery saver, Touchpad switches and slider ...), not only the combo. Test
  `tests/chargecombo_test.py` (private screen): the real popup, Return on the 80 % row, the stand-in helper on a
  private bus, a refresh / a page click queued during the write; the old code dies with SIGSEGV in both cases.
- **Devices > Bluetooth & other devices** (`bluetooth.py`, page `bluetooth`, also `bluetooth-devices`,
  `connecteddevices`; first in Devices): shown only where an adapter exists, read only from sysfs through the library's
  scan (`nfua_common.hw.bluetooth_adapters`, 0.2.37; Settings has no copy of its own since Wave C and requires library
  0.2.37 in `wire.py`, `wire.LIBRARY`; `$NFUA_SETTINGS_ROOT` = a fake tree, else the library's root). A working adapter
  (hci device, rfkill state) with Add Bluetooth or other device (nfua-devices); a Bluetooth function with no driver (PCI
  class 0x0d11, USB e0/01/01, SDIO 0x02/0x03/0x09, no `driver` link, no hci) says "A Bluetooth adapter was found but has
  no working driver (PCI device VVVV:DDDD at ADDRESS)" with Open Device Manager; a driver without an hci device says it
  did not start. Its icon is the Devices picture until the user assigns a Bluetooth one (`iconlook.PAGE`).
- **Accounts > Sign-in options > Fingerprint (optional)** (`fingerprint.py`, `fingerprintpage.py`): rows shown only when
  fprintd is on the system bus (running or activatable) AND reports a reader; while it is not running it is started
  only when a reader from libfprint's own udev lists is attached. Reader, enrolled fingers with Remove, Add a fingerprint
  (Claim, EnrollStart, EnrollStatus stages, EnrollStop, Release), Cancel, Remove all; polkit is fprintd's own. Never
  installs fprintd, never touches PAM: a line says whether `pam_fprintd.so` is in `/etc/pam.d/common-auth`.
- Tests: `tests/chargelimit_test.py` (helper on a private bus + fake sysfs, `--boot`, installer into fake roots with and
  without the file, this PC read only), `tests/hwgap_test.py` (Bluetooth trees, Battery rows through the helper),
  `tests/fingerprint_test.py` (stand-in fprintd `tests/fakefprint.py` bus-activated on a private bus). Not verified on
  real laptops, readers or Bluetooth cards.

## Update & security > Update (since 2026-11-19; brief notes/briefs/nfua-updates.md)
The front of App Installer's ONE update engine (`nfua-install --updates … --json | --json-progress`; Settings
never runs apt). `updates.py` (engine calls, 3 s state cache) + `updatepage.py` (card, Expander):
status card (You're up to date / Updates available / Checking… N % / Installing… N %, Last checked) with
a progress bar from the JSON lines (`overall`, `message`), Check for updates / Install now / Cancel
(SIGTERM, only while downloading); exit 3 = the red lines in a question (No by default), Yes runs it again
with --accept-remove / --accept-downgrade. Sections NFUA OS (its `message`, e.g. "Development install:
updated by the coordinator") and Ubuntu with the waiting updates. View update history (sets, "Undo this
update" on the newest undoable: `--updates undo ID`), Remove old updates (`clean --plan --json` → space and
items, Remove = `clean`), Open App Installer. Automatic updates switch + How often / Day / Time / What / Then
(`--updates auto on|off`, `auto set KEY=VALUE`), locked while the helper lacks `can.auto`. The old read-only
facts (apt switches, timers incl. nfua-update.timer, release upgrade prompt) sit in "Advanced options".
auto / undo / clean shapes are Settings' proposal to App Installer (2026-11-19). Test `tests/update_test.py`
(stand-in engine `tests/fakeinstall.py`).

## Personalisation > Visual effects (`visual-effects`, also `performance-options`; since 2026-11-19)
Performance Options feel: Show window contents while dragging / resizing (`box_move` / `box_resize`), plus four
transparency sliders (moving / resizing / inactive / frames; page percent = 100 − xfwm4 opacity, at most 80 %) and
Glass window frames = `frame_opacity` 85 / 100 (shown when the compositor is enabled via backend/xfconf; casual UI
compositor toggles are hidden for Beta 1). `visualfx.py`; number items take `slider=True`. Test
`tests/visualfx_test.py` (stand-in xfconf only).

## Devices > AutoPlay (`autoplay`, since 2026-11-19; taskbar 93b9116)
"Use AutoPlay for all media and devices" (off = `drives.autoplay nothing`, on from nothing = `ask`), "Removable
drive" (Ask me every time / Open folder to view files / Take no action = ask / open / nothing), "Show the Safely
Remove Hardware and Eject Media icon" (`drives.enabled`): all through `nfua-taskbar --set`. "Import photos and
videos" (M3 W-DEFAULTS, 2026-11-28) starts `nfua-import` (the photo import has no menu entry of its own on NFUA OS;
greyed while it is not installed). Test: links_test.

## Classic System window: NFUA name, logo, shield (since 2026-11-19)
"NFUA OS edition" with the edition (os-release's NAME when it is an NFUA OS edition, else
`nfua_common.brand.OS_NAME`), "Based on <distro> · <desktop> · Linux <kernel without -flavour>" (read live),
a Licence section instead of activation. Logo: the user's files `assets/logo/nfua-cyan-yellow-gold-{54,108,162,540}.png` (cyan squares, gold centre)
(SOURCE.txt; slot settings.logo), the exact file for the device size (108 at 200 %), else the 540 master
scaled once (`brandart.py`); the variant is one name (`brandart.LOGO`), the wordmark "NFUA OS" beside it in the
variant's colour (#38bdf8). Shields: the user's shield p0 `assets/shield/` (slot settings.admin-shield; to become
the library's symbol.admin-shield), also on Sign-in options. Test: system_test.

## App icon (since 2026-11-19)
The main launcher `nfua-settings` and the window icon are the user's "Apps & Admin Tools" picture app-settings,
carried in `icons/app/` (the set's png-full files as they are; 22 / 44 / 512 rendered once from its SVG;
`SOURCE.txt` = sha256 + origin of each), `appicon.py`, slot `settings.app`. install.py copies the bytes into
hicolor (16 ... 256); the System and Mouse launchers / windows the same way from the user's "Control Panel" pictures
cp-system and cp-mouse (slots settings.system-app / settings.mouse-app; 22 px rendered once from their SVGs). Test
`tests/appicon_test.py`.

## Settings' own icons: Line / Sharp, in the accent colour; Choose your accent colour (since 2026-11-19)
The user's two looks (assigned: "NFUA concepts/Settings/Line" and "NFUA concepts/Settings Sharp", their
`svg-tintable` files copied into `settingsicons/line` and `settingsicons/sharp`, 50 icons each; slots
`settings.icon.line.<name>` / `settings.icon.sharp.<name>`, tinted, in `assets/slots.json`). Home tiles
(`settings-*`), the left pane (`page-*`), Back and Home (`ui-*`) draw them with currentColor = the accent,
rendered by Qt's SVG image reader straight at the device size (`settingsicons.pixmap`, cached per look / name /
size / colour); pages without an icon in the set keep their glyph (`iconlook.PAGE` lists the mapped ones).
Key `home_layout` = side | stacked (default stacked, the user's pick; Colours page "Settings' Home page"): stacked = the early Home
page's proportions (icon box `app.STACK_ICON` 64 on top, title 69 under the icon top, description 23 under the title,
170 wide, 2 lines; row pitch 160 (the tile = its content + about 12 px), column pitch 224 so 5 columns fit
1130), live. Left-pane icons (Back, Home and every page) are 20 px (`app.NAV_ICON`), a page without a picture shows its
glyph in the accent too. Key `icon_style` = line | sharp (default line; Colours page "Settings' icons", Settings' own `--set icon_style=sharp`), live. Colours > "Choose your accent colour": 36 swatches (the default #0078d7 first),
Custom colour…, Reset to default, through `nfua_common.theme.set_accent` (library 0.2.5+, shell-wide, live;
locked with the reason on an older library); refused from a Claude session (`iconlook.accent_gate`). Not used
yet (no place in Settings): settings-phone / gaming / ease-of-access / privacy, ui-settings-gear. Test
`tests/settingsicons_test.py` (both looks, 1x-2x exact sizes, red accent, the gate, Reset).

## Personalisation > Themes & icons (NFUA Studio) (`themes-icons`, also `nfua-studio`, `icons`; since 2026-11-19)
Icons / Presets / Desktop editor (`nfua-studio --page icons|presets|desktop` through `app_link`, greyed while
it is missing; Background's "Change icons…" opens `--page icons` too) plus links to Window frames,
Colours and Visual effects. Test: links_test.

## Display > Night light (since 2026-11-20)
A switch on the Display page and its own page `nightlight`: switch (`nfua-osd nightlight on|off`), state
(`nightlight status --json`), Strength slider, Schedule (off / hours / sunset), Turn on / Turn off, latitude /
longitude, fade, all through `nfua-osd --set` (`pages/system.py` OSD hook). The sign-in start is the OSD's own
install step. Test `tests/nightlight_test.py` (stand-in OSD; never the real gamma).

## Security page and Control Panel item: NFUA Security (since 2026-11-20)
Update & security > Security opens `nfua-security` (the read-only dashboard) and each of its nine areas
(`--page AREA`); the Control Panel has an "NFUA Security" item (category System and Security, the app's own launcher
icon: `"launcher:nfua-security"` in cpitems, drawn by controlpanel.item_pixmap); "Security and Maintenance" is no
longer in the left-out list. Test: links_test.

## Links into App Installer and Backup and Restore (since 2026-11-19)
All through `pages.common.app_link` (nfua_common.apps.run_args; greyed "… is not installed" while missing):
Update page: Check for updates (`nfua-install --page updates`), View update history (`--page history`).
Apps > Apps & features (new page `appsfeatures`, also `optionalfeatures`): Browse apps (`--page browse`),
Optional features (Components & Extras, `--page extras`), Uninstall a program (nfua-programs).
Update & security > Backup (new page `backup`): Back up files or restore them (`nfua-backup`), Storage link.
Control Panel: Backup and Restore → `nfua-backup` (falls back to the Storage page); new App Installer
item (Get programs / Check for updates / optional features); Programs category: Get programs.
Accounts > Sign-in options > Get started: Run the setup again (`nfua-welcome`); Control Panel item
Getting Started with the same task. Test `tests/links_test.py` (stand-ins on PATH, argv checked).

## Project, Win+P (`nfua-settings --project`, since 2026-11-19; project.py + projectflyout.py)
- Right-edge flyout: PC screen only / Duplicate / Extend / Second screen only. Up / Down / Tab / Win+P move,
  Enter / Space / a click applies, Esc or a click outside closes. With one display: "Only one display
  found" + Detect (asks the connectors again; Enter does the same).
- Every choice goes through `display.guarded_change`: modeguard.py armed first, then "Keep these display
  settings?" for 15 s; no answer (a black screen) = the old layout back; still black = woken
  (`xrandr --output X --auto` for the dark outputs, the old layout again, display-fix when installed).
  A layout that comes up black at once is put back at once.
- NVIDIA: ONE metamode naming every display that stays on, each entry with AllowGSYNCCompatible=Off;
  no driver: one xrandr call. G-SYNC / VRR never touched. The main screen keeps its mode in force
  (remembered while it is off), an added screen gets its preferred mode, Duplicate on a
  screen without the main size shows the main picture scaled (ViewPortIn / --scale-from).
- Unit (2026-11-20, fixed-unit-names brief): the resident runs as the user unit `nfua-settings-display-switcher`, "Display switcher (Win+P)". `--project --resident` (autostart) starts it through `nfua_common.restart` with the session environment when no copy answers (the old `nfua-settings-project` unit is stopped first); `--project --restart` quits the copy and starts a clean one; the copy inside the unit gets `--in-unit`. Tests: `$NFUA_COMMON_RESTART_TEST` only.
- `--project --resident` (autostart `autostart/nfua-settings-project.desktop`): the flyout is built once
  (a second `--project` is a 30 ms socket call), and it watches `udevadm monitor --udev
  --subsystem-match=drm` (needs nvidia_drm modeset=1, set here): a NEW connected output shows the
  flyout, never applies. Setting `auto_show` in `~/.config/nfua/settings/project.json` (Display page >
  Multiple displays switch, default on). `--project --status` / `--quit`. Socket
  `nfua-settings-project-UID.sock` ($NFUA_SETTINGS_PROJECT_SERVER in tests).
- Tests: `tests/project_test.py` (stand-in xrandr / driver with 1, 2, 3 screens, TV list, refused set,
  black screen, xrandr path, flyout keys, hotplug, launcher).

## Display > Graphics: GPU power limit (`gpu-power`, since 2026-11-19)
Slider between the card's own min and max (`nvidia-smi --query-gpu=power.limit,…,power.min_limit,power.max_limit`),
the limit now, the default, and the boot value. Apply / Restore default go to the root helper
`io.github.nfuaos.Gpu1` (`service/gpu_helper.py`, standard library + gi, bus-activated, polkit
`io.github.nfuaos.gpu.set-power-limit`, auth_admin_keep): `nvidia-smi -i BUS -pl W` now, and the ONE boot setter
`/etc/systemd/system/gpu-power-limit.service` gets its number replaced in place (first original kept in
`/var/lib/nfua-settings/`, `systemctl daemon-reload`); no unit yet = created and enabled with that line (`-i BUS` on
both lines); a unit of another form, one whose `-i` names another card, or one without `-i` while there are several
cards (it would set every card) is left alone (applied for this boot only, said so). **The card** (helper 1.1, H-34,
2026-11-26): every nvidia-smi call names ONE card by its PCI bus id, never index 0: the card that drives the desktop
(its PCI device's `boot_vga`), else the lowest bus id; GetInfo says which (`card`), and the page reads the same card
(`display.nv_pick`, one `--query-gpu=pci.bus_id,…` call for every card). A one-card PC (this one, unit without `-i`)
works as before. Range checked before the password; a caller with
CLAUDE* (or a parent) refused before polkit; log `/var/lib/nfua-settings/gpu-changes.log`. Never G-SYNC / VRR /
clocks. Install: `install.py --helper` (run AS THE USER: it asks sudo itself and keeps its record in your home; under
sudo it refuses; `--dry-run`; `--undo` removes it; `--status` / `--helper --status` say "older" until it is run again).
Client `gpu.py`, widget `gpupage.py`. **Driver-present rule** (H-19, 2026-11-26): `nvidia-smi` and
`nvidia-settings` are started only while `nfua_common.gpu.nvidia_present()` says NVIDIA's driver drives a card
(`/proc/driver/nvidia/gpus`, or a card bound to `nvidia`; `display._run`): an installed tool or a static
`/dev/nvidiactl` never counts, so a computer without the driver gets no kernel `NVRM` lines from Settings. Tests run
on a stand-in GPU tree (`$NFUA_GPU_ROOT`, built by `tests/all.sh`; `tests/hardening2_test.py`). Tests: `tests/gpu_test.py` (private dbus-daemon, stand-in polkit,
nvidia-smi and systemctl on a fake root, installer into `NFUA_SETTINGS_INSTALL_ROOT`), page checks in
`tests/display_test.py`.

## Network & Internet: every change in nfua-network (since 2026-11-19; was IP settings Edit since 2026-11-16)
Since 2026-11-19 Network & Internet edits nothing itself: every editing control opens the Network
Settings app (`nfua-network`, through `nfua_common.apps.run_args`). Status keeps the live read-only
summary; under each adapter **Properties** (`--properties <connection>`) and **Status**
(`--details <iface>`); links Change adapter options (`--page adapters`), Network and Sharing Center
(`--page status`), Network reset (`--page reset`). Pages Ethernet, Wi-Fi, Airplane mode, Mobile
hotspot, VPN, Proxy (`network-ethernet` … `network-proxy`, with the ms-settings names) each hold a
link to `--page ethernet|wifi|airplane|hotspot|vpn|proxy`; from OUTSIDE Settings
(`nfua-settings --page ms-settings:network-wifi`) they start nfua-network directly, no Settings
window. Greyed with "not installed" while nfua-network is missing. Control Panel: Network and Sharing
Center → `--page status` (falls back to Settings' page), View network connections and the Network
Connections item (`ncpa.cpl`) → `--page adapters` (target kind `("app", NEW-NAME, args…)`). The old IP
Edit dialog (ipedit.py, netedit's writers, tests/fakenm.py) is gone; netedit.py keeps only the change
gate. Tests: network_test / controlpanel_test with a stand-in nfua-network on PATH (argv checked).

## Accounts > Your info, Family & other users (since 2026-11-16; nfua-accounts)
`accounts.py` reads `nfua-accounts --list --json`; `accountspage.py` draws Your info (picture, name, Local account,
Administrator / Standard user; "Browse for one" = `--dialog picture`; "Manage my accounts" = `nfua-accounts`) and
Family & other users (every other non-system account with "Change account type" = `--dialog type NAME` and
"Remove" = `--dialog remove NAME`; "Add someone else to this PC" = `--dialog add`; "More user settings" =
`--page manage`). The dialogs carry the warnings, polkit and the log; the page reads the list again when one ends.
Sign-in options: "Password: Change" = `--dialog password`; the automatic sign-in switch reads nfua-accounts'
`autologin.py` (imported by its file path) and changes with `nfua-accounts --autologin on USER --yes` / `off --yes`
(one implementation; Settings' own signin.py stays only for when nfua-accounts is not installed). Control Panel
User Accounts → `nfua-accounts` (tasks Change account type / Remove user accounts = `--page manage`, Change sign-in
options = `--page signin`), category User Accounts. Page names `accounts` (alias of yourinfo), `yourinfo`,
`otherusers`, `signin` / `signinoptions` for Computer Management. Test: `tests/accounts_test.py`.

## Accounts > Sign-in options (`signin`, also `netplwiz`, `userpasswords2`; since 2026-11-16)
`signin.py` + `signinpage.py`. "Sign in automatically as <user> when this PC starts" (Windows' netplwiz box,
turned around) with the shield: a click calls AccountsService `SetAutomaticLogin` on the system bus (polkit
`org.freedesktop.accounts.set-login-option`, auth_admin_keep: the user types the password; no root code of ours).
The state is LightDM's effective config (`lightdm.conf.d/*.conf`, then `lightdm.conf`, last wins) beside
AccountsService's own view; a warning while it is on; "Takes effect the next time the PC starts". While a conf.d
file holds `autologin-user` (AccountsService only manages lightdm.conf) the switch is greyed and the page shows the
one command that comments those lines out; Settings never runs it. "Require sign-in": the lock screen's idle minutes
(`nfua-lockscreen --set idle_minutes`) and a link to the Lock screen page. Control Panel > User Accounts (`netplwiz`,
`userpasswords2`, `nusrmgr.cpl`) opens this page. Test: `tests/signin_test.py` (private system bus with a stand-in
AccountsService, `NFUA_SETTINGS_LIGHTDM_DIR` = a throwaway folder).

## Power & sleep page (`powersleep`, also `power-sleep`; since 2026-11-16)
System > Power & sleep through `nfua-power --status / --set`: Screen "When plugged in, turn off after" (`display_off`)
and Sleep "When plugged in, PC goes to sleep after" (`sleep_after`), both with Windows' list (1, 2, 3, 5, 10, 15, 20,
25, 30, 45 minutes, 1 to 5 hours, Never). When logind says the PC cannot suspend the sleep row is read-only with the
reason. Wake-up: "Password protection on wakeup" (`wakeup_password`, nfua-power's default on: the lock screen locks
before the PC sleeps; since 2026-11-26, audit H-01 / H-30). Related: "Additional power settings" opens `nfua-power`
(Power Options). Test: `tests/power_test.py`.

## Lock screen page (`lockscreen`, also `lock-screen`; since 2026-11-16)
Personalisation > Lock screen, through `nfua-lockscreen --status / --set` (its `docs/HANDOVER.md`): background
(Windows blue / desktop wallpaper / picture / slideshow), picture, slideshow folder and minutes, the background on the
sign-in screen, 24-hour clock, date, smooth text, user picture, network icon, power button, "Other user", the return
to the lock screen, idle minutes, and **Preview** (`nfua-lockscreen --preview`: an ordinary window, no grab, no
password). A status line from `--status`. While the lock screen is not switched on (`installed` empty) the page says
so and shows `install.py --trial` / `install.py` / `--undo` as text: Settings never runs them. The package's copy
(`--status` says `"packaged": true`; NFUA OS, the session runs it) counts as switched on: no note, no install / Undo
lines (it has no installer). Test:
`tests/lockscreen_test.py` (stand-in through tests/fakehook.py).

## Fonts page (`fonts`, also `cleartype`, `font-smoothing`; since 2026-11-16)
Personalisation > Fonts (`fontspage.py`): Windows' "Smooth edges of screen fonts" switch for the whole shell, through
the library's `nfua-fonts` (nfua-common 0.1.22): a click runs `nfua-fonts --smoothing on|off` (fontconfig,
xsettings live, the Xft X resources and `~/.config/nfua/shell/fonts.json` together, with backups); the page shows
the command's report (the programs that change only after a restart) and every layer from `nfua-fonts --status`,
marks layers that do not agree, and has "Undo the last change" (`--undo`). Settings writes none of those files
itself. Control Panel > Fonts has "Adjust ClearType text" (this page); the Fonts folder app's link opens
`--page fonts`. Test: `tests/fonts_test.py` with a stand-in nfua-fonts (`tests/fakefonts.py`).

## Default apps by file type / by protocol (pages `defaultapps-filetype`, `defaultapps-protocol`, since 2026-11-16)
Windows' two links at the bottom of Default apps (`defaultsby.py`). Every file name extension the MIME database knows
(~1100 rows) or every protocol (`x-scheme-handler/*`), with its description, type and the program in force (Gio, the
same answer as `gio mime`). The program button opens a menu: the programs registered for the type, then "Look for an
app…" (every installed program); the choice goes through `xdg-mime default` (pages/apps.py `_set_default`: one backup,
Paint never). The model asks Gio only for the rows on screen; the search box filters by extension, type, description
or program. Test: `tests/defaults_test.py` (a sandbox MIME world: stand-in desktop entries, the sandbox mimeapps.list;
the real one is checked untouched).

## Storage page (`storage`, read-only, live)
`storage.py` (no Qt) reads, `storagepage.py` draws; the reading runs in a worker thread every 10 s
while the page is open, so the window never waits.
- Drives: one `lsblk -J -b` call. Role per drive from `storage_roles.json` (by serial number or volume
  label; the drive holding `/` is the system drive), never by sdX. Volumes without a file system
  (MSR) and swap are left out; unmounted ones say "Not mounted".
- Usage bar per volume (used / free / total, binary units like Windows); red from 90 % full.
  Click a mounted volume = open it in the Explorer (`nfua-explorer/run.py <path>`).
- Health: `sudo -n smartctl -j -n standby -i -H -A /dev/disk/by-id/...` (attributes only; a sleeping
  disk is not woken), read at most every 5 minutes. Wear = NVMe `percentage_used`, SATA 100 minus
  the normalised attribute 177 / 231 / 233 / 202. Without smartctl or `sudo -n`: "not available".
- Network shares: cifs / nfs lines of `/etc/fstab`; mounted = listed in `/proc/mounts`; used / free
  through `stat -f` in a child process abandoned after 4 s ("Not reachable"). A share that is not
  mounted is never touched (asking an automount point would mount it).
- Drive roles: `storage_roles.json` holds neutral names only; the user's own roles (by serial number or
  volume label) and backup list live in `~/.config/nfua/settings/storage.json`:
  `{"roles": {"by_serial": {SERIAL: TEXT}, "by_label": {LABEL: TEXT}}, "backups": [...]}`.
- Backups: one row per entry of that list (none by default; no network): `dated-folders` (newest
  `YYYY-MM-DD` folder in `folder` on the volume labelled `label`, or in `path`), `log` (a log file's date and
  whether its tail holds `done`), `status-json` (`{"time", "result", "detail"}` as a backup tool writes it).
- No write actions: no mount, unmount, format, clone or clean-up; "What uses the space" is not
  measured (a full scan of the system drive is slow).
- Test hooks: `NFUA_SETTINGS_LSBLK`, `NFUA_SETTINGS_MOUNTS`, `NFUA_SETTINGS_ROOT`.

## Time & language (`dateandtime`, `region`, `language`, `keyboard-layouts`; since 2026-11-19, branch timelang)

Page list `pages/timelang.py`; widgets `datetimepage.py`, `regionpage.py`, `languagepage.py`, `keyboardpage.py`; back
ends `timedate.py`, `region.py`, `language.py`, `keyboard.py`, `langdata.py`; shared parts `tlwidgets.py` (worker
thread, inline question) and `sysdbus.py` (system bus; a test run reaches only its private bus). Every row with its
storage: SETTINGS-MAP "Time & language". Notes and hand-over: `notes/win10settings-timelang.md`.

- **Date & time**: current date and time; "Set time automatically" = timedate1 `SetNTP`; time zone drop-down (all
  zones, "(UTC+02:00) Europe/Kyiv") = `SetTimezone` after a question; "Set time zone automatically" = GeoClue (OFF by
  default, privacy note): the switch writes `~/.config/nfua/settings/datetime.json` and the sign-in entry
  `nfua-settings-autotimezone.desktop` (`nfua-settings --auto-timezone`), asks GeoClue once (DesktopId
  `nfua-settings`, city level), takes the nearest `zone1970.tab` zone. GeoClue only answers once the root file
  `system/geoclue-nfua-settings.conf` is in `/etc/geoclue/conf.d/` (a root part; not installed). Clock format
  (follow the region / 24 h / 12 h) and first day of week write `clock` / `week_start` into the shell-wide region
  file through `timedate.set_formats` (switches to `fmt.set_clock` / `fmt.set_week_start` when the library has
  them). "Use local time for the hardware clock (dual-boot fix)": a switch (Wave B2 M-17), asked first, then
  timedate1 `SetLocalRTC(local, false, true)` (polkit asks; System Properties > Startup and Recovery has the same). The taskbar's own clock keys stay below.
- **Region**: names from glibc's locale data for every region (no fixed map); new "Only for my account…" =
  AccountsService `SetFormatsLocale` + `LC_*` in `~/.config/environment.d/50-nfua-language.conf`.
- **Language**: display language and the preferred list (first = display language) → AccountsService
  `SetLanguage` (+ `SetLanguages` where the service has it) and `LANG` / `LANGUAGE` in the same environment.d file
  (what applies at the next sign-in here: LightDM passes AccountsService's language only as `GDM_LANG`, pam_env
  reads no `~/.pam_environment`; System Properties' `win10sysprop-signin` exports environment.d into the session,
  the page warns when that step is missing). Asked first, previous state in `backup/language.previous.json`,
  "Undo the last change". "Add a language": glibc's whole SUPPORTED list (330 UTF-8 locales), searchable in English
  or its own words, no flags; an installed one goes into the list, a missing one is installed by App Installer
  (`nfua-install --language add LOCALE --plan --json-progress`, then `--run`; exit 3 = more removals asked again and
  passed as `--accept-remove A,B`, exit 4 InUse said in words); greyed with the reason until its `--help` lists
  `--language`. Language files: Uninstall (`--language remove`) only when nothing uses it (`language.in_use`).
  Sign-in screen and new users: the system `LANG` via one locale1 `SetLocale` (polkit asks; red question, Restore
  previous); `LANG` / `LANGUAGE` / `LC_MESSAGES` are GUARDED in `region.py`: the format paths still refuse them.
- **Keyboard**: every XKB layout and variant (evdev.xml + extras) with search and dead-key hints; the Language page
  links to a language's keyboards (`offer_language`). Same rules as Welcome: xfconf `keyboard-layout` (layouts,
  variants, Compose; taking over from a sign-in script turns XkbDisable off with a red line naming it) + `setxkbmap`
  now; the third-level key (AltGr) is kept only through "Also the system default" (`localectl set-x11-keymap`);
  no switch key is ever offered while another switcher runs (this PC: ctrl-shift-layout). Undo
  (`backup/keyboard.previous.json`).
- **Tests**: `tests/timelang_test.py` (private system bus with `tests/fakelocale.py` = AccountsService + timedate1 +
  GeoClue; stand-in setxkbmap / xfconf-query / localectl / sudo / nfua-install / `locale -a`);
  `tests/timelang_realstate.py --save / --compare` in `all.sh` reads this PC's real state (read only) before and after
  the suite and fails if anything changed.

## Region page (`region`, since 2026-11-15)
The Windows 10 Region page; contract in `notes/region-format.md`. Code: `region.py` (no Qt), `regionpage.py`.
- **Regional format** drop-down: "Recommended (follow the system)" + every installed UTF-8 locale of `locale -a`
  under its Windows name (English (United States), Ukrainian (Ukraine) …); a choice sets numbers AND dates.
  **Regional format data** shows live samples for the choice before it is applied (calendar, first day of week,
  short / long date, short / long time, numbers `1,234,567.89  12.5%  1.13 TB`), made by `fmt.Region(numbers, dates)`,
  so the Settings process never changes its own locale. When numbers and dates come from different languages one line
  under the samples says so and shows the long date (it is then written in the other language). **Change data formats** opens two drop-downs, numbers and dates
  apart (the format drop-down then says Custom).
- **Apply** writes `~/.config/nfua/shell/region.json` (`numbers`, `dates`; unknown keys kept) through
  `nfua_common.fmt.set_region` (library 0.1.5). Nothing is written before Apply. The list is `fmt.locales()`, the
  state line `fmt.region()` ("dates: follow the system, now Ukrainian (Ukraine)"), and `fmt.on_change` keeps an open
  page in step with the file. All of the app's own numbers, sizes, dates and times (Storage, Network, About, classic
  System, spin boxes) go through `nfua_common.fmt` too, so they follow this page.
- **Also use this format in other programs** (separate block, effect after sign-out): shows the present values of
  `/etc/default/locale`; "Use in other programs…" lists every category that would change and asks ("This changes the
  number and date format of all programs at the next sign-in."); on Yes it runs ONE command:
  org.freedesktop.locale1 `SetLocale(<every present assignment, the changed ones replaced>, true)` (polkit; was
  `sudo -n localectl set-locale` until 2026-11-20). Numbers choice →
  `LC_NUMERIC LC_MONETARY LC_MEASUREMENT LC_PAPER LC_NAME LC_ADDRESS LC_TELEPHONE LC_IDENTIFICATION`; dates choice →
  `LC_TIME`; a choice of "system" leaves its categories alone. `LANG` / `LC_MESSAGES` are passed along unchanged
  (localectl replaces the whole set) and the code refuses any call that would change them. Only installed locales;
  nothing is generated or installed. Before each change the file is copied to
  `~/.local/share/nfua/settings/backup/etc-default-locale.previous` (the first ever also to `.original`);
  **Restore previous** sets the kept values back the same way (after the same question). `sudo -n` refused or
  `localectl` failing: its line is shown and nothing is changed.
- No keyboard layout, time zone or clock setting on this page.
- **Tests:** `tests/region_test.py` (`NFUA_SHELL_REGION=""` + the sandbox config folder, stand-in `sudo` /
  `localectl`; the live pass only reads). The other tests run with the harness's pinned `en_US`.
  Screenshots `shots/page-region.png`, `shots/page-region-global.png`.

## Colours page: "Choose your color" (`colours`, also `colors`, `personalization-colors`; since 2026-11-15)
The dark / light switch of the whole shell, as Windows 10's Personalization > Colors. Contract:
`notes/theme-mode.md`. Widget `colourspage.py` (first item of the page, key `colour-mode`).
- **Choose your color**: Light / Dark / Custom. Light and Dark set both keys; Custom shows "Choose your default
  Windows mode" (key `shell`) and "Choose your default app mode" (key `apps`), each Light / Dark, and writes
  nothing by itself. Custom is shown by itself when the two keys differ, and stays chosen while Settings runs.
- **Reads** `theme.modes()`, **writes only** through `nfua_common.theme.set_mode(apps=…, shell=…)`
  (`~/.config/nfua/shell/theme.json`; Settings is the only writer; keys it does not know are kept). Each
  change is a line in `changes.log`.
- **No file = Dark for both**, shown without creating the file ("Nothing is chosen yet …"); choosing what is in
  force already writes nothing, so the file appears with the first real change. A value the contract does not
  know counts as dark. A change of the file from elsewhere shows on the open page at once (`theme.on_change`).
- **Preview** as in Windows: wallpaper, taskbar and Start menu in the Windows mode, a window with "Sample Text"
  in the app mode; drawn from `theme.named()` (the contract's nine colours).
- Under a test pin (`NFUA_SHELL_THEME`) the library reads no file: the page shows the pinned modes and says so.
- Not there: a line "N of M apps follow" (asking every app's `--status` is ~20 program starts per page visit and
  no app reports the fields yet; `nfua-shell --status` is the place for it). The Settings window itself has no
  light look yet (step 19 of the adoption order): it stays dark.
- Below it: "Apps with a switch of their own", three-state, through each app's `--set`: Task Manager `themeMode`
  (Follow the shell / Dark / White), Notepad `theme` (Follow the shell / Dark / Light), Start menu left pane
  `left_theme` (Follow the shell / Light / Dark / Black).
- Tests: `tests/colours_test.py` (39 checks; sandbox theme file only, the pin taken off for the test's own
  process). Pictures: `shots/colours-mode-default.png`, `-custom.png`, `-light.png`.

## Personalisation > Start: the power button (2026-11-27)
- "Power button" (key `start.power_button`): the Start menu's `power_button` (Shut down / Restart / Sleep / Lock /
  Log off, the menu's own words; its default Shut down, until 2026-11-27 a fixed Restart), read from
  `nfua-startmenu --status` and written with `nfua-startmenu --set power_button VALUE` (live, same pid) like the
  page's other rows. The arrow next to the menu's button lists the other four.
- Tests: `tests/gui_test.py` (stand-in start menu: Restart shown, Shut down / Lock written), `tests/live_readonly.py`
  (the row = the real menu's saved choice; this PC: Restart), `tests/mapkeys_test.py` (the map's 16 keys = the
  menu's `--keys --json`, power_button's choices and default).

## Search > Searching: the search box layout (2026-11-27)
- "Search box layout" (key `search.flyout.layout`): Search's `flyout.layout` (Automatic / Full / Compact; default
  Automatic = Compact while the work area is under 1280 x 800, else Full), read from `nfua-search --status` and written
  with `nfua-search --set flyout.layout VALUE` (`pages/others.SEARCH_CLI`); Search keeps it in its own config.json and
  takes it at the next opening of the box. Search's other rows on these pages still read / write its config file.
- Tests: `tests/gui_test.py` (stand-in Search: auto shown, Compact / Full written, its file untouched),
  `tests/live_readonly.py` (the row = Search's saved choice; this PC: auto), `tests/mapkeys_test.py` (2 keys,
  flyout.layout's choices and default).

## Classic Control Panel (`nfua-settings --control`, since 2026-11-16)

Windows 10's "All Control Panel Items" (Large icons, Small icons), the Control Panel home (View by: Category),
category pages, Windows Tools, and search across items and their tasks. Own window and instance like the System
window (`controlpanel.py`; socket `nfua-settings-control-UID.sock`, `$NFUA_SETTINGS_CONTROL_SERVER` in tests).
Brief `notes/briefs/nfua-settings-controlpanel.md`, reference picture next to it.

- **File Explorer Options** opens the Explorer's own Folder Options (`run.py --options [view|search]`, nfua-explorer f3b599d), the Settings page `explorer` only when the Explorer has no `--options`.
- **What is shown** lives in `cpitems.py` (no Qt): 19 Windows items, each mapped to a real target (a Settings
  page, a classic window of Settings, or another app's own command) and its tasks; an item or task whose target
  is missing is left out (never a dead icon). `cpitems.LEFT_OUT` lists the Windows items left out and why.
  F5 looks again (a program installed or removed meanwhile).
- **Icons** (since 2026-11-19): the 21 item icons are the USER's own set (assigned by the user: "Desktop/NFUA
  concepts/Control Panel/png-full/cp-<name>_<size>.png"), copied unchanged into `assets/cpicons/<name>-<px>.png` (NFUA art, CC0-1.0 by the user's licensing
  decision; classed as art by the shell's release gate because it sits under assets/) in all 11
  sizes (16 20 24 32 40 48 64 96 128 192 256), so every scale draws an exact file; slots `settings.cp.<name>`
  in `assets/slots.json` (origin ours, source "Control Panel/png-full/cp-<name>", no tint). The Category
  view's 7 pictures are the user's "Control Panel/Categories" set (`assets/cpicons/cat-*`, slots settings.cp.cat-*).
  `assets/cpicons/SOURCE.txt` lists every file
  with its sha256 and source. The Control Panel's own icon is the user's cp-control-panel (`assets/cpicons/control-*`,
  slot settings.cp.control). No extracted picture is left. Test
  `tests/cpicons_test.py`: the drawn icon equals its file pixel for pixel at 1x / 1.25x / 1.5x / 2x.
- **Look:** light = the reference (measured; the reference was taken at 150 %, so cells are 226 x 45 logical,
  names 14 px green `#157a3c`, heading 15 px blue `#1e43ad`, the two-tone rule); dark = the house's classic dark.
  Roles `cp_*` in `look.PAIRS`. Follows the shell's app mode live, or a look pinned with View > Theme
  (Follow the shell / Dark / Light; library 0.1.20's `follow(pin=)`, stored as `controlpanel_theme` in Settings'
  own file). The toolbar follows the look too (the reference's black address bar is Windows' dark app mode on
  the Explorer frame; in Light it is light here).
- **Keys:** arrows, Home / End, Enter, type-ahead in the grid; Alt+Left / Alt+Right / Alt+Up, Backspace = up,
  Ctrl+F / Ctrl+E / F3 = search, F5 = refresh, Alt+D = type into the address. The address takes a place
  (`Control Panel\All Control Panel Items`, a category, `Windows Tools`) or an item's name or `.cpl` name.
  While you type, the chevrons and crumbs are hidden (also when the path changes meanwhile); only the small
  Control Panel icon stays, the opaque field starts right of it. Escape, a click elsewhere or Enter bring them back.
- **Starting:** `nfua-settings --control [home|all|tools|CATEGORY]`, also `--page control` / `control-panel` /
  `all-control-panel-items` / `control.exe`. Each item is in `--list-pages --json` as `cpl-ID` (group "Control
  Panel", exec `nfua-settings --control --item ID`, which starts the item's own program without a window);
  its `.cpl` names are aliases (`--page appwiz.cpl` …). The System window's "Control Panel Home" opens it.
- No timer; the process ends with the window.
- Tests: `tests/controlpanel_test.py` (85 checks, stand-in programs for every target: `fixtures.seed_control`).
  Pictures: `shots/control-{large,small,category,search}-{light,dark}.png`, `control-tools-light.png`,
  `control-compare-light.png` (the reference and this window side by side, at the reference's scale).

## Advanced display page (`advanced-display`, also `display-advanced`, `input-lag`; since 2026-11-16)

Everything about the picture and its input lag in one place, linked from Display ("Advanced display settings").
`display.py` is the back end (no Qt), `displaypage.py` the widgets, `modeguard.py` the revert helper.

**Readouts** (one worker thread; read when the page is shown, on window focus, on Refresh, when Qt reports another
screen mode, and on `xfconf-query -c xfwm4 -m`, a child that runs only while the page is shown; no timer):
monitor name and variable-refresh range from the EDID, connection, resolution, the real refresh rate of the mode
in force (`xrandr --verbose`), colour format / range / dithering, scale, G-SYNC (`gsync status`), compositor,
Sync to VBlank, Allow Flipping, card, driver, GPU power cap (`nvidia-smi`), Proton frame cap. On top a line that
turns amber for each thing that adds input lag: compositor on, G-SYNC on, a refresh rate below the monitor's
highest at this resolution, or no mode in force.

| Control | Mechanism | Lasts |
|---|---|---|
| Brightness (on Display) | `brightness-toggle N` (DDC/CI) | in the monitor |
| Resolution, refresh rate | `nvidia-settings -a "CurrentMetaMode=DPY: WxH_R @WxH +0+0 {ViewPortIn=WxH, ViewPortOut=WxH+0+0, AllowGSYNCCompatible=Off}"` (the form of `display-fix` / `nvidia-login-display`), with the revert helper; never xrandr | until log-off (login mode = X configuration) |
| G-SYNC | `gsync on` / `gsync off` only | until log-off |
| Compositor | read-only status on `advanced-display` (casual UI toggle hidden for Beta 1; `display.compositor*` backend kept) | kept |
| Sync to VBlank, Allow Flipping | `nvidia-settings -a ATTR=0/1` | until log-off (`~/.nvidia-settings-rc` is not loaded at login here; the page says which case holds) |
| Frame cap for games | both variables in `~/.config/environment.d/proton-fps-limit.conf` | kept; applies to games started after the next login |
| Scale | read-only | (several places must agree, needs a log-off; link to Xfce Appearance) |
| GPU power cap | Display > Graphics, through the root helper (see that section) | now + boot setter |

**Why not xrandr:** a bare `xrandr --mode --rate` makes the driver build a metamode WITHOUT
`AllowGSYNCCompatible=Off`, which silently permits G-SYNC again. So xrandr only lists the modes; a mode is set
through the driver as a metamode that always carries the token (`display.set_metamode` refuses any string without
it). Only pairs with a clean driver mode name are offered: `WxH_R` with a whole-number rate (159.98 → `_160`;
59.94 and 119.88 are not offered; the driver has no command-line list of its mode names). After a set the
metamode is read back: without the token, or when the driver did not take the mode, the page says so in red and
puts the previous metamode back at once. The readout row "X metamode" shows the string in force, amber without
the token. The mode before a change is the full `CurrentMetaMode` string, restored verbatim (if it had no token,
with the token: no string without it is ever written).

**Mode change:** Apply first starts `modeguard.py` detached (own session; state folder `$XDG_RUNTIME_DIR/
nfua-settings-mode-*`), waits for its "armed", then sets the mode and asks Windows' "Keep these display
settings?" with a 15 s countdown (Revert is the default button; Esc and the close button revert). "Keep changes"
writes `kept`, everything else `revert`; with no answer in time the helper puts the old mode back by itself, also
when Settings was ended meanwhile. It is never ended by name; it ends by itself. A note under the drop-downs
says what to do when a screen stays black (generic since Wave B2: wait, then the monitor off / on or its cable).

**Any card, any connector name** (H-34, 2026-11-26): metamode entries are matched by every display name form
(`DPY-0`, `HDMI-0`, `HDMI-A-1`, `DP-1-1`, MST `DP-0.1`); after a change only the changed display's entry is checked
(another monitor running the same mode never passes for it); on the xrandr path (Intel, AMD, an offload laptop whose
NVIDIA card drives no X screen) the readout makes no nvidia-settings call past the one backend probe. The card line
comes from `nfua_common.gpu` (the desktop's card by its own name, the others after "also:"), the driver line is the
kernel driver as the system names it (`i915`, `amdgpu`, `nvidia 595.…`), the power cap only for a card on NVIDIA's
driver (named when it is not the desktop's card).

**Never:** xorg.conf, sudo, `~/.nvidia-settings-rc`, `AllowVRR` (G-SYNC only through `gsync`), the monitor's menu.
**Test fence:** under the harness `display.tool()` refuses a tool outside the sandbox; stand-ins
`tests/fakedisplay.py` (xrandr, nvidia-settings, nvidia-smi, xfconf-query; screen in `$W/display.json`),
`fixtures.seed_display`. `tests/display_test.py`: 114 checks, including Settings killed mid-countdown, "every written metamode carries
the token" and "xrandr is only ever asked to list".
Pictures: `shots/display-advanced-dark.png`, `-light.png`, `-warn-dark.png`, `-full-dark.png`, `-full-light.png`,
`shots/display-keep-dialog-dark.png`.

## List editors (since 2026-11-15)

Options that are lists are edited in one widget, `listedit.ListEditor`, described by a `model.ListSpec`
(`list_item(label, spec, key)` on a page; `Hook.list_spec(key, …)` for a list key of an app with `--status` / `--set`).

- **Rows:** a fixed set of ids (`known`) shows every id with a tick (shown / hidden), the list's own first in
  its order; a free list (`free=True`) has Add (typed text, checked by `make`) and Remove; `add=False` = remove only.
- **Order** (`order=True`): drag a row, Move up / Move down, Alt+Up / Alt+Down. **Keys:** arrows, Space ticks,
  Del removes. **Restore defaults** when the spec has `defaults`. The usual "Stored in … · Applied by …" line.
- **Writing:** every change sends the WHOLE list through the owning app's setter (`--set KEY '<JSON list>'`), then
  the list is read again; a refusal shows the app's own line. Settings never writes an app's file for a list.
- **No setter:** the list is shown locked with where it is edited; a list the app does not report shows
  "Not available". Colours come from `look.K` (dark / light).

| Page | List | Owner's key | Form |
|---|---|---|---|
| Notifications & actions | Edit your quick actions | Notification Center `tiles` | 12 tiles with glyph and label: tick, order, Restore defaults |
| Notifications & actions | Apps turned off / delivered quietly | Notification Center `muted`, `quiet` | add by key, remove |
| Taskbar | Pinned apps | taskbar `tasks.pinned` | add by launcher name, remove, order |
| Start | Pinned programs | Start menu `pinned` | add by launcher name, remove, order |
| Start | Hidden from the most-used list | Start menu `hidden` | add, remove, Restore defaults (= show all) |
| Start | All Programs order | Start menu `all_order` | order only, Restore defaults (= by name) |
| Clipboard | Apps whose copies are never recorded | Clipboard `excluded_apps` | add a class name, remove |
| Event notifications | Ignore rules | tray watcher `ignore` | remove only (rules are made in Event Viewer) |
| File Explorer options | Quick access | Explorer `pins` | add a folder path or `---` (a separator line, kept as a row of its own), remove, order, at most 200 |
| App options | Folders for Move to / Copy to | Photo Viewer `targets` | add a folder path, remove, order, at most 9, Restore defaults (= none) |

Left where they are on purpose: the parts of the bar and the tray icons (Notification Area Icons, linked from
Taskbar), Search's locations and exclusions (Search's own window, linked), the watcher's `secret_files`
(read-only by the watcher's rule), the badge / inbox levels (a three-step choice), Start's `folder_order` (a map).
The tile table (ids, titles, signs) is `AC_TILES` in `pages/system.py`; a new tile of the Notification Center shows by
its id until it is added there. Tests: `tests/listedit_test.py` (37, the widget with fake setters, real keys and
mouse), `tests/lists_test.py` (55, the pages against stand-in apps). Pictures: `shots/listedit-dark.png`,
`shots/listedit-light.png`, `shots/lists-quick-actions-dark.png`, `shots/lists-quick-actions-light.png`.

## Sound page (`sound`, also `audio`, `volume`; since 2026-11-15)

Windows 10's Settings > System > Sound, on what this system runs: PipeWire with its PulseAudio side, through
`pactl` (works the same on a plain PulseAudio). `sound.py` is the back end (no Qt), `soundpage.py` the widget.

- **Output:** "Choose your output device" (the real sinks; choosing one = `pactl set-default-sink`), "Master
  volume": speaker icon (shows the loudness; a click mutes), a 300 px slider (0 to 100), the number.
- **Input:** "Choose your input device" (the real sources, monitors of outputs left out; `set-default-source`),
  "Test your microphone" (live level bar), "Volume" (a click on the microphone mutes: grey icon, empty bar).
- **Links:** "App volume and device preferences" = `nfua-taskbar --mixer` (the Volume Mixer); "Sound Control
  Panel" = `nfua-sound` (the classic Sound dialog); under each drop-down "Device properties" = `nfua-sound --device
  <the sink / source shown>`, under Input also "Recording devices" = `nfua-sound --tab recording`. All shown only
  when nfua-sound is installed. The Control Panel's "Sound" (and `mmsys.cpl`) opens `nfua-sound` too.
- **Live, by event:** `pactl subscribe` runs as a child only while the page is shown; a line about a sink,
  source, card or the server causes one re-read (volume keys, the taskbar, a device plugged in or out); stream
  and client lines are ignored. The meter is a `parec` child of the chosen input (s16le, mono, 8000 Hz, named
  "Test your microphone" on the server), also only while the page is shown. No timer anywhere. Another page, a
  minimised, hidden or closed window: both children are ended, nothing wakes up.
- **Writes** only from a control the user moved, off the window's thread, one at a time; while a slider is
  dragged only the newest value goes out, the end value always; device, mute and end values are in `changes.log`.
- **No answer / no pactl:** one line "Not available: …", everything greyed out.
- **Test fence:** under the harness (`$NFUA_SETTINGS_CALLS` set) `sound.tool()` refuses a `pactl` / `parec`
  outside the sandbox `$W`, so no test can reach the real sound server; `fixtures.seed()` installs the stand-ins
  (`tests/fakesound.py`, devices in `$W/sound.json`) for every GUI test. `tests/sound_test.py`: 59 checks.
- Pictures (hidden screen, stand-in devices): `shots/sound-dark.png`, `shots/sound-dark-meter.png`,
  `shots/sound-light.png`.
- **Never checked against the real server** (by rule): see `notes/win10settings.md`.

## Dark / light look of the windows (2026-11-15; contract `notes/theme-mode.md`, key `apps`)

The Settings window, the classic System window and Mouse Properties follow the shell-wide app mode, live: an
open window changes at once and keeps its page, scroll place and widgets. No theme file = dark = the look before.

- **`look.py`** holds every interface colour: `PAIRS` (`role: (dark, light)`, the Settings window's roles `s_…`,
  the classic windows' own `c_…`) on top of the library's table (`theme.DARK` / `theme.LIGHT`), which the classic
  windows are drawn from. `look.K` is the table in force, read at paint time. No colour literal is left in a
  style sheet or in paint code outside `look.py`, except pictures (app icons, monitor, mouse, folder, Windows
  logo, the Colours preview): content, the same in both modes.
- **One restyle:** `look.apply(mode)` (table, palette of the classic windows, application style sheet, every
  sheet given with `look.styled(widget, template | function)`, repaint). `look.start(app, sheet=…, palette=…)`
  follows the file through `qmode.follow(..., set_palette=False)`; called by the three `make_app()`.
  The Settings window sets no palette (as before); the classic ones use `widgets.dark_palette()` / `qmode.palette`.
- **Icons** (`controls.Glyph`) and drop-down chevrons take a ROLE name and read it when they paint; the pixmap
  cache is keyed by the colour. `app.STYLE` still exists (the sheet of the mode in force).
- **Light values:** Settings after Windows 10's light Settings: page `#ffffff`, navigation `#f2f2f2`, text black,
  icons in the text colour, tile icons and links `#0063b1`, buttons `#cccccc`, fields white with a `#7a7a7a`
  border, errors `#c50f1f`, "Saved" `#0f7b0f`. System window: a white Control Panel page. Mouse Properties: the
  classic light dialog (`#f0f0f0`, white tab pages, chosen row white on `#0067c0`).
- **Check boxes and radio buttons** (2026-11-16, "Blue everywhere"): the shell's shared Windows 10 accent form
  from nfua_common 0.1.21 (`look.indicators()` = `theme.indicator_qss(K, METRICS, **marks.for_sheet(K, 13))`):
  accent fill + white tick, accent ring + dot, grey when disabled, 13 logical px. `look.apply` appends it to
  the application sheet (Settings window: Colours radios, list editor ticks); Mouse Properties appends it to its
  own sheet. The list editor draws its row ticks through the style (`PE_IndicatorItemViewItemCheck`, matched by
  `QAbstractItemView::indicator`), no own drawing. Windows-style on/off switches stay as they are; menu ticks
  are not part of it; the Control Panel window has no check boxes. Pictures:
  `notes/shots/win10settings-indicators-before-after.png`.
- **Menus and selectable text** (2026-11-16): `look.menus()` (the library's `theme.menu_qss` + 12 px text) is
  in the application sheet and in the classic windows' sheets, so every popup (the edit menu of a search box, a
  list editor's field, a spin box) follows the mode. Values the user may copy go through
  `controls.selectable(label)`: selectable, Ctrl+C copies, no right-click menu (Windows' Settings shows none).
  Pictures: `notes/shots/win10settings-menus-before-after.png`.
- **`--status`** of the three windows carries `theme` / `theme_which: "apps"` (also when not running).
- **Proof that dark is unchanged:** `tests/theme_shots.py <dir>` (69 pictures: home, every page whole, states,
  the classic windows; run from a `git archive` copy of the old commit and from the tree with the same sandbox
  name, never two at once) + `--compare`. Old (d1e03e0) vs new: equal but the clock lines (Region examples,
  "Updated hh:mm:ss" on Storage / Network) and the two pages whose items changed on purpose (Colours, App
  options). Pictures: `~/.cache/nfua-settings-theme/{dark-before-table,dark-after-table,dark-final,light-final}/`.
- **Test:** `tests/theme_test.py` (in `tests/all.sh`): light pin: backgrounds, contrast >= 4.5 of every enabled
  text and icon on every page and in the classic windows (about 1100 measured), role pairs; then the pin off and
  a theme file in the sandbox: live change both ways, dark after the round trip pixel-identical. Saves
  `shots/theme-*.png`.
- **Pitfalls:** a page that reads in the background (Storage, Network, Display) must be loaded before it is
  pictured (the first proof run showed only "Reading…"). White on `#0078d7` is 4.499: light uses `#0067c0`
  under white text; dark keeps `#0078d7`. A new colour goes into `look.PAIRS` as a pair, never into a widget.

## Fonts by role (H-39, 2026-11-26)
No font family is written in Settings' code. The four windows (Settings, System, Control Panel, Mouse Properties) and
their menus take the interface family of `nfua_common.fonts` (`look.font("ui")`: the user's choice on Personalisation >
Fonts, else the desktop's font, else a free default; this PC: Arial) as `%(font_ui)s` in their style sheets and as the
application font; the job output and the sign-in command line take the `mono` role (`%(font_mono)s`). Resolved once per
start: a new choice shows at the next start, as the Fonts page says. Tests (`tests/wholeapp_test.py`,
`tests/taskbarpage_test.py`) take their banned words from the brand check's own list (`nfua_common.brand`).

## Network status page (`network`, read-only, live, since 2026-11-15)
Windows 10 "Status" page of the new category Network & Internet: the diagram line (this PC, network, Internet),
the headline ("You're connected to the Internet" / no Internet access / not connected, from NetworkManager's own
connectivity state), then every real adapter (wired, Wi-Fi only when a device exists; loopback, bridges and tunnels
are left out): state, network name, link speed, IPv4 / IPv6 addresses, default gateway, DNS servers, MAC, data
received / sent since the start. Below: the SMB shares of `/etc/fstab` with their state and a link to `storage`.
- **No actions at all:** nothing connects, disconnects or changes an adapter, DNS, proxy or VPN (this PC's network
  set-up must not be touched; `notes/misc.md` "Internet path").
- **Reading:** `netinfo.py` in a worker thread: `nmcli -t -f ... device show` and `nmcli -t -f CONNECTIVITY general`
  (no probe is sent), `/sys/class/net/<dev>/{carrier,speed,statistics}`; without NetworkManager `ip -j addr` and
  `ip -j route show default` (the Internet is then "not checked"). Each command has a 3 s limit and is abandoned
  when it hangs; the page then says the network could not be read. Refresh every 10 s while open.
- **Tests:** `tests/network_test.py` (fake `nmcli` / `ip` and fake `/sys` files; ok, failing and hanging network);
  the live read-only pass is in `tests/live_readonly.py`. Screenshot `shots/page-network.png`.

## Classic System window (`nfua-settings --system`, read-only, since 2026-11-15)
The Control Panel > System page of Windows 10 before 20H2 ("View basic information about your computer"), dark,
as its own window: title "System", own icon and taskbar button (window class and launcher entry
`nfua-settings-system`), own single instance (socket `nfua-settings-system-UID.sock`; a second call re-reads the
values and raises the window). `--system --quit`, `--system --status`. Code: `classic.py` (window), `sysinfo.py`
(reader, no Qt). `--page about` stays the modern About page.

- **Values, all read live:** processor = model name of `/proc/cpuinfo` + clock (cpufreq maximum; with no frequency
  driver, as on this PC with the clock fixed in the BIOS, the middle of the cores' current speeds); memory = sum of the
  modules (`sudo -n dmidecode -t 17`) and `MemTotal` as "usable"; graphics = the NVIDIA driver's file, else `lspci`;
  pen and touch from `/proc/bus/input/devices`; computer name `/etc/hostname`; description `/etc/machine-info`
  (empty here); workgroup from `/etc/samba/smb.conf`.
- **Edition:** "Windows 10 Pro" with the logo block, and under it the real system in grey:
  "Rebuilt on Ubuntu 26.04.1 LTS, Xfce 4.20, Linux <kernel>" (os-release, `xfce4-session --version`, kernel).
- **Activation:** nothing is claimed and no product ID is invented: "No Windows licence is in use: this system is
  Linux and needs no activation.", then Machine ID (first 8 signs of `/etc/machine-id`) and Installed on (date of
  `/var/log/installer`).
- **Links** (one without a target is drawn disabled, with a tooltip): Control Panel Home → Settings home
  (`--page home`); System protection → Settings > Storage (drives and backups); Advanced system settings and Change
  settings → Settings > About; Security and Maintenance → Event Viewer (the command of its installed launcher);
  Device Manager → `nfua-devmgr` (alive only when that program is installed; the About page then has the same link); Remote settings → disabled (nothing fitting exists). Search box: Enter opens the first matching
  Settings page. The arrows are drawn inactive.
- **Tests:** `tests/system_test.py` (stand-in system files under `NFUA_SETTINGS_ROOT`, where no program is run: the
  two command outputs come from `<root>/cmd/`; one read-only live pass; screenshot `shots/system-classic.png`).

## Mouse: page `mouse` and the classic Mouse Properties window (since 2026-11-15)
Unlike the other pages this one changes the system itself (`mouse.py`; table of every setting in
`SETTINGS-MAP.md`, "Mouse").

    nfua-settings --page mouse                  Devices > Mouse (also ms-settings:mousetouchpad)
    nfua-settings --mouse                       Mouse Properties (own single instance, class nfua-settings-mouse)
    nfua-settings --mouse --tab buttons|pointers|options|wheel|hardware
    nfua-settings --mouse --status | --mouse --quit
    nfua-settings --mouse-restore               everything back as before the first change

- **Page**: primary button, cursor speed (11 steps), the wheel (nfua-scroll since 2026-11-16, which replaced
  imwheel): lines per notch 1..10, a switch for wheel scaling, "Scroll once per notch while Ctrl, Shift, Alt or Win
  is held", "Wheel speed per app…" (the helper's rules in a list editor, written as one `--set rules=<JSON>`), and a
  state line from `nfua-scroll --status` (helper running, driver patched / without the property, last error; a
  driver without the property greys the wheel controls); each change is applied at once. Links
  "Additional mouse options" (`--mouse`) and "Adjust mouse & cursor size" (`--mouse --tab pointers`).
- **Classic window** (`mouseprops.py`): Buttons (switch buttons, double-click speed with the test folder that
  uses the chosen speed), Pointers (scheme = installed cursor themes, the 15 Windows roles drawn from the
  theme's own Xcursor files at the chosen size by `xcursor.py`, preview box, pointer size), Pointer Options
  (speed, Enhance pointer precision, pointer location on Ctrl), Wheel (lines per notch 1..10, once per notch with a modifier; "One screen" and "Tilt" greyed with the reason), Hardware (devices,
  Properties = `nfua-devmgr --device <name>`). OK applies and closes, Apply applies and stays, Cancel / Esc drops
  what was not applied. Access keys are underlined only while Alt is held. A Windows control with nothing behind
  it here is disabled with a tooltip, or left out (listed in SETTINGS-MAP).
- **Safety**: a theme must be installed and able to draw an arrow before anything is written; one backup before
  the first change; `--mouse-restore`. Speed is not previewed while dragging (it changes on Apply).
- Tests (`tests/mouse_test.py`): stand-in `xinput`, `xfconf-query`, `xsetroot`, `xrdb`
  (`tests/fakemouse.py`) and `nfua-scroll` (`tests/fakescroll.py`), two small cursor themes, the real guard script against the stand-ins; in a test run
  `mouse.py` refuses every tool outside the sandbox. The screenshots `shots/mouse-*.png` show the real values,
  read only (`NFUA_SETTINGS_MOUSE_READONLY=1`).

## Folder icons, menu tools, edge-grab switches (since 2026-11-20)
- File Explorer options: **Folder icons** (Classic / Esports, the Explorer's `folder_icons`) and **Show "Edit this menu" and
  "Arrange this menu..."** (`menu_tools`), both through `run.py --set`, live.
- Multitasking › Snap windows: **No invisible window borders** (`no_invisible_borders`) and **Keep window size when the
  compositor turns on or off** (`keep_size_on_compositor_switch`), written into `~/.config/nfua/edge-grab/settings.json`
  (no file = both on); edge-grab reads them at the next compositor switch / start. Settings never restarts it.
- Test: `tests/windowkeys_test.py` (stand-in Explorer hook, sandbox XDG_CONFIG_HOME).

## Wave B1 fixes (G8, 2026-11-27)
- `&` in a link / button / expander label is doubled (`controls.amp`), so "Optional features (Components & Extras)"
  shows its `&` instead of an underlined mnemonic.
- `ItemWidget.reshow()` reads `value` rows (and `text` rows not being typed in) again; AutoPlay's switch and its
  "Removable drive" drop-down follow each other (`Item.follows`): one key, `drives.autoplay`.
- Region > Add a format…: the search box and list wear the window's field / list looks (`textitem` / `listedit`; was
  white on white in dark); the answer copies the item's words first (the list may have been filled again), runs only
  while the dialog exists (`controls.if_alive`), then `region.rescan()` (drops the library's cached `locale -a`;
  library candidate `fmt.rescan_locales()`) and the page's Regional format drop-down is filled again, the choice kept.
- Colours > Custom colour…: one QColorDialog, a child of the accent widget (closes with the page), its HTML box in
  the field colour (`accentpage.DIALOG`).
- Sign-in options > Fingerprint: leaving the page (the widget is deleted) unsubscribes EnrollStatus, sends EnrollStop
  when enrolling and Release (`fingerprintpage.leave`, state in a plain `_Hold`); a Claim answered after the page
  left is released at once; every reply runs only while the widget exists.
- Fonts > Choose your fonts: the preview line carries its own sheet with the role's family and size (the window's
  `* { font-family; font-size }` beat `setFont()` on every polish); the size drop-down is greyed while the family is
  "(default)" (the library keeps a size only with a family).
- Win+P flyout: the number on a filled monitor is drawn in a contrasting ink (`projectflyout.ink_on`; light mode was
  black on black).
- Asynchronous answers (time server, time zone, languages, formats for the account / every user) are dropped quietly
  when their page was left (`controls.if_alive`).
- Claude-session gates (`netedit.session_gate`, `netedit.sandboxed`): Colours (mode choice + radios greyed, writes
  refused), Touchpad (every row locked, `touchpad._apply` refuses), Battery saver (locked, `battery.set_saver`
  refuses), Fonts > font smoothing (switch + Undo greyed, `_run` refuses). Values stay shown. A test run may change
  only its own stand-ins, from a process without a CLAUDE* name.
- Tests: fingerprint_test (leave mid-enrollment / with the Claim on its way, the stand-in reader is free), links_test
  (AutoPlay sync, value reshow, `&`), region_test dark + light (dialog pixels, late answer, drop-down refill),
  swatch_test 1x / 2x dark / light (HTML box pixels, one dialog, gone with the page), fonts_test (preview after a
  rebuild, default size, smoothing gate), laptop_test (touchpad / Battery saver gates), colours_test (mode gate),
  project_test (glyph number ink on light / dark / accent), timelang_test (late answers after the page was left).

## Wave B2 fixes (G5, 2026-11-27)
- M-46 / P2: `--list-pages --json` gives every Control Panel item its own `icon` (+ `icon_file`), see "Page list";
  `install.py` puts the item pictures in hicolor as `nfua-settings-cp-<name>` (`--undo` removes them).
- M-40: Apps > App options > Notepad > Font says "default (<the ui role's family>)" (`look.font("ui")`, i.e.
  nfua_common.fonts), no family written in the code; Display > Graphics (power limit) exists only while NVIDIA's own
  driver drives a card (`display.nvidia_driver`); Date & time calls `time.tzset()` when the system time zone
  changed (glibc keeps the zone it read first); the visual-effects sliders and the power limit slider wear the
  Settings slider look (`controls.SLIDER` through `look.styled`, both modes); a Control Panel category link that is
  one of its item's tasks starts that task with the task's own arguments (`cpitems._link_command`: User Accounts >
  Change account type = `nfua-accounts --page manage`).
- Idle: the Win+P switcher (resident) has no 4 Hz timer any more; SIGTERM / SIGINT wake the loop through
  `nfua_common.qt.quit_on_signals` (a wakeup fd). Hidden, it does not wake at all.
- M-17: Date & time > Hardware clock is a switch "Use local time for the hardware clock (dual-boot fix)" through
  timedate1 `SetLocalRTC` (polkit), asked first, a refusal / dismissed prompt said in words; tested only on a
  stand-in timedate1 on a private bus (`tests/fakelocale.py`); `timelang_realstate.py` proves this PC's real
  hardware clock mode is unchanged.
- X1: no window code runs `sudo` for a change: the Language page's system language already went through locale1
  `SetLocale` (only its texts still said `sudo -n localectl`: fixed); sudo stays only for the read-only probes
  (smartctl, dmidecode) and the installer.
- X2: no text of one computer: the black-screen texts say "switch the monitor off and on, or unplug its cable…"
  (`display.BLACK_FIX`; no hotkey, no HDMI, no 160 Hz), the Display page's shortcut note is gone, the variable
  refresh block (the `gsync` command of one computer) is shown only where that command exists and says "Variable
  refresh rate", no X configuration file name in the page, "Graphics driver settings" link; no DPR 2.0 fallback
  (1.0).
- X3: app names and Control Panel titles in menus are `&`-escaped (default apps "choose an app", breadcrumb and
  recent-places menus). X5: every window and dialog fits 1366 x 768 at 100 % (it already did; now tested).
- Tests: `tests/waveb2_test.py` (no screen), `tests/smallscreen_test.py` (private 1366x768 screen, each window in its
  own process), pagelist_test (P2), appicon_test (item icons install / undo), controlpanel_test (category task
  links), timelang_test (local RTC switch, tzset), project_test (idle wake-ups of the resident switcher),
  visualfx_test + display_test (slider look, generic texts).

## Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-settings` (architecture all) under DIR and nothing
else (no home folder, no folder move, no sudo, no systemctl; `packaging/package.toml` has the control fields):

- the code in `/usr/lib/nfua/nfua-settings/` (no tests, docs, shots, installer, and none of the user install's
  root files from `system/`; `system/mouse-flat-guard` and `service/*.py` stay, the app reads them),
  `/usr/bin/nfua-settings`, the four menu entries (Settings, System, Mouse, Control Panel) with every icon the
  user install puts in hicolor (the carried PNGs byte for byte), and the Display switcher's sign-in entry
  `/etc/xdg/xdg-nfua/autostart/nfua-settings-project.desktop` (`OnlyShowIn=XFCE;`, the NFUA session only);
- the three root helpers (plan 3.3) as `/usr/libexec/nfua/nfua-settings-{gpu,locale,chargelimit}-helper` (the
  repo's `service/*_helper.py` byte for byte, mode 644: `python3 -I -B` runs them, so no executable bit without a
  `#!` line), bus-activated by
  `/usr/share/dbus-1/system-services/io.github.nfuaos.{Gpu1,Locale1,ChargeLimit1}.service`
  (`Exec=/usr/bin/python3 -I -B /usr/libexec/nfua/...`, `User=root`), their bus policies in
  `/usr/share/dbus-1/system.d/` and the polkit actions in `/usr/share/polkit-1/actions/`; state
  `/var/lib/nfua-settings` is made by the helpers at run time;
- the charge-limit boot unit `/usr/lib/systemd/system/nfua-settings-charge-limit.service` running the packaged
  helper, **shipped not enabled** (its `ConditionPathExists=/var/lib/nfua-settings/charge-limit.json` keeps it a
  no-op where no limit was kept). The helper enables it at the **first kept limit** (coordinator decision
  2026-11-28: systemd's `EnableUnitFiles` + `Reload` on the system bus, the first SetChargeLimit that keeps a value;
  a masked unit, or one the administrator disables later, is left alone; helper 1.2). Protection stays off until the
  user sets a limit. The package is the same for every computer: nothing is decided from this PC's
  battery or GPU at build time.

Left out: the GeoClue permission `system/geoclue-nfua-settings.conf` (an administrator adds it, as before).
`install.py --helper` refuses (exit 2, nothing written) on a computer where the package's helpers are installed
in `/usr/libexec/nfua` (dpkg owns them); everywhere else (this PC) the user install, `--helper`, `--undo` and
`--status` are unchanged. Test: `tests/system_stage_test.py`.

## How it writes
Two ways, never mixed for one app (table: "Hook round" at the top of `SETTINGS-MAP.md`):

**1. Through the app's own front end** (`pages/common.py` `Hook`; rules in
`notes/hooks-round-2026-11-14.md`): taskbar, Start menu, Task Manager, Explorer + copy window,
Notification Center, Photo Viewer, Notepad, clipboard history, Snip, window frames, Event Viewer watcher, Paint.
- Values are read from `<app> --status` (JSON on stdout; stderr is ignored; one answer is reused for 1 s).
- A change is `<app> --set KEY VALUE` (Photo Viewer: `KEY=VALUE`; copy window: `copydialog.py set`).
  The app checks the value, applies it live and saves its own file. Settings never opens that file.
- A refused change shows the app's own stderr line under the control, and the control goes back to
  the value the app reports.
- Window frames: a set rebuilds and installs the theme, so the page collects changes and sends them
  only when **Apply** is pressed.
- NFUA Startup is read only (`run.py --status --json`); switching stays in its window.

**2. By file, only where no front end exists and the app re-reads the file itself** (`store.py`):
desktop, Search, Notification Center `notifyrc` and default apps (`xdg-mime`). (The Alt+Tab switcher is on
`nfua-alttab --status/--set` since its move onto the common library.)
- Read-modify-write of ONE key right before the write; temp file in the same folder + rename; file
  mode kept; symlinks followed. ini files are edited line by line (other lines stay byte for byte).
- Before the first write to a file one backup goes to `~/.local/share/nfua/settings/backup/`
  (path with `/` as `__`; never overwritten). Every change is logged in
  `~/.local/share/nfua/settings/changes.log` (time, key, old -> new, file).
- After a write the control shows what is really stored now ("Saved." or the error).
- Defaults of taskbar / desktop / Search are read from the `DEFAULTS` table in their `config.py`
  with `ast.literal_eval` (the code is never run or imported).
- Never done here: turning the compositor on, G-SYNC other than through `gsync`, anything with
  auto-updates or timers, keyboard layouts, Home Assistant, `xdotool`, sudo.

## Files
| File | What |
|---|---|
| `run.py` | launcher without Qt: `--status` (`nfua_common.cli`), hands the request to a running window over `$XDG_RUNTIME_DIR/nfua-settings-<uid>.sock` (`PAGE\t<name>`, `QUIT` → `OK` / `NOPAGE`; `nfua_common.instance`), else starts `app.main` |
| `wire.py` | shared by `run.py` and `app.py`: finds `<apps>/nfua-common`, socket path, reply → exit code |
| `app.py` | the window: home tiles, nav pane, search list, item widgets (switch, drop-down, number, value, button, link), style sheet |
| `model.py` | `Item`, `Page`, `Category`, `Registry` (deep-link lookup, search); no Qt |
| `store.py` | no UI: backup, atomic write, JSON / ini edits, commands, xfconf read |
| `storage.py`, `storagepage.py`, `storage_roles.json` | Storage page: reader (no Qt), widget, role table |
| `pages/` | `personalisation.py`, `system.py`, `apps.py`, `others.py` (Search, Devices, Time, Update), `common.py` (`JsonApp`) |
| `mouse.py`, `xcursor.py`, `mouseprops.py`, `mousepage.py`, `system/mouse-flat-guard` | Mouse: back end (read, apply, backup, restore; no Qt), Xcursor theme reader (no Qt), the classic Mouse Properties window, the Devices > Mouse page widget, the guard script that reads `~/.config/mouse-flat-guard.conf`; it ends with its own session (X server gone: an `xev` lifeline; another server on its display number; `$XDG_SESSION_ID` not active / online) and never reconnects (`tests/guard_test.py`, private Xvfbs) |
| `appicon.py` | the three launcher pictures (the user's app-settings, cp-system, cp-mouse in `icons/app/`, SOURCE.txt): window icons and `install.py` (16 ... 256, byte for byte); the old drawn icons (icons.py) are gone |
| `brightness.py`, `brightnesspage.py` | System > Display: the brightness slider (DDC/CI through `brightness-toggle N`; reader / writer without Qt, widget with one worker at a time) |
| `install.py` | launcher files through `nfua_common.installer` (`--status`, exact `--undo`, state in `~/.config/nfua/settings/install-state.json`) |
| `controls.py` symbols | every sign is the library's shared slot for its old icon-font code point (nfua_common 0.2.13 `assets.slot_for_code` + `qt.assets.draw_slot`: the user's System UI Line set, a Fluent stand-in for a gap); page and category codes without a slot are only the fallback behind the user's Settings Line / Sharp pictures (`settingsicons`); no icon font is carried (`tests/symbols_test.py`) |

Add a setting: an `Item` in the page's function with `get` (reads the real storage each time) and,
only if `SETTINGS-MAP.md` says SAFE, `set`. `build()` must stay cheap (no commands): commands belong
in `get`. Environment: `NFUA_SETTINGS_SERVER` (socket path), `NFUA_SETTINGS_ROOT` (prefix for `/etc`
reads, tests only).

## Common library (`<apps>/nfua-common`, since 2026-11-15)
The plumbing is the shared library's; without that folder the app fails at import (no fallback copy).
- **Instance:** `instance.lock` (held for the whole run) + `QtLineServer`; a stale socket is removed only
  when nobody answers on it; `run.py` uses `instance.ask`. A window that holds the socket but does not
  answer gives "the running window does not answer", exit 1 (before: a second window started).
- **Window place:** `qt.winstate.restore` / `save` with a `NormalTracker`. Stored form unchanged:
  `"geometry": [x, y, w, h]` + `"maximized"` in `~/.config/nfua/settings/config.json`. The position is
  now the frame's (it was the client's, so the window crept by the frame size at each start). With no
  stored place the window manager places the window, as before.
- **Raise:** `qt.widgets.raise_window` (also switches workspace to the window).
- **Kept own:** `store.py` (it writes other apps' files with its own backup rule), the wire lines, the
  style and every pixel.

## Tests (never on `:0`, never the real configs)

The tests save their pictures into `shots/`, which git ignores: a suite run leaves the repo clean. Only pictures
no test writes are tracked there (`icon-sheet.png`, `look-before-*`, `look-after-*`); never `git add -f` a picture
that a test rewrites.
    bash tests/all.sh        # about 15 s; ends with ALL TESTS PASSED

1. `tests/test_store.py`: storage layer in a temp HOME.
2. `tests/live_readonly.py`: reads all 260 values from the REAL apps and files with every writer replaced by a
   trap (a `--set` or `--reload` call fails the run), and reads the real drives, SMART, shares and backups once; fails if a writable item cannot find its value (a sister app renamed a key).
3. `tests/gui_test.py` through the shared harness (`nfua-common/testing/hidden.sh`, `nfua_hidden --no-wm --look fonts`): private Xvfb (`-displayfd`) + private D-Bus + sandbox
   HOME seeded by `tests/fixtures.py`, fake tools in `<work>/bin` that only log their arguments, and
   stand-in apps with a `--status/--get/--set` front end (`tests/fakehook.py`: typed values, refusals with
   one stderr line, "not running"). 202 checks: every `--set` form, refused values, Apply on window frames, the Alt+Tab page, every page, the Storage page with a fake drive list and a hung share, deep links, back, search, each kind of write and its backup, no file of an app with a front end
   ever edited, `gsync` only as on/off/status, single instance (two starts at once leave one window), `--status`, window place (a window saved on a screen that is gone comes back on screen), installer and its undo. Screenshots land in `shots/`.

4. `tests/mouse_test.py` (143 checks, with xfwm4 so real keys reach the window): see "Mouse" above.

5. `tests/look_test.py` (298 checks): pixel checks under the REAL session's font settings (the user's
   `~/.config/fontconfig/fonts.conf` copied into the sandbox: no smoothing, hinting on, 200 %). Every icon's painted
   pixels lie inside its cell with a pixel to spare; every drop-down has a whole chevron inside its box and an
   unbroken border; main window (every page) and both classic windows. `look_test.py before|after` saves crops
   `shots/look-<tag>-*.png`.

6. `tests/brightness_test.py` (29 checks, with xfwm4): the Display slider against a stand-in monitor (`tests/fakeddc.py`)
   and a copy of the user's real `brightness-toggle`: real drag, keys, wheel, bounded writes, the lock, no polling,
   a change made elsewhere after focus, a monitor that does not answer. Never touches the real brightness.

6b. `tests/hardening2_test.py` (no screen, 49 checks, 2026-11-26): the NVIDIA tools only with the driver on stand-in GPU
   trees (`nfua_common.testing.gpu` profiles: stale `/dev/nvidiactl`, Intel, AMD, none, NVIDIA, hybrid), the effective
   scale at 1.5x / 1.75x / 2x, a switched-off touchpad (`[floating slave]`) switched on again. Every sandboxed test
   gets a stand-in NVIDIA tree through `$NFUA_GPU_ROOT` (`tests/all.sh`), never this PC's `/proc`.

6c. `tests/hardening3_test.py` (no screen, 2026-11-26): H-34 display names of every form, the per-display read-back
   check with two monitors, Intel / AMD / offload-laptop readouts without nvidia-settings past the probe, card and
   driver lines; H-37 the lying battery controller (a made-up laptop BAT0, the charge pair, honest batteries); H-39
   no font family in the code, every sheet on the library's roles, plain words. The GPU helper's card choice (two
   cards, boot_vga, units with and without `-i`) and the installer's refusal under sudo are in `tests/gpu_test.py`.

6d. `tests/wavec_test.py` (no screen, 2026-11-26): the Bluetooth scan is the library's for `$NFUA_SETTINGS_ROOT` (no
   own sysfs readers left, same results on a fake tree), library 0.2.37 required (an older library copy stops the
   command line with the library's one line). `tests/mapkeys_test.py` also checks the OSD's row (16 keys, in its order)
   and the `airplane_key` row of SETTINGS-MAP's "Airplane mode key" section against `nfua-osd --keys --json`.
   Part 2 polish (2026-11-26): it also checks the "Session profiles" section (profile ids in order = `nfua-startup
   --profile list --json`, every status field it names is in `--profile status --json`, every command named) and the
   search row + "Search memory cap" section (`memory_cap`: auto / on / off, default auto) against `nfua-search`'s
   `run.py --keys --json`. A search folder older than the cap (empty key table) prints SKIP for that row until the
   coordinator fast-forwards search; `NFUA_MAPKEYS_APPS=<folder of app links>` checks a dev tree now.

7. `tests/quickstarts.sh`: 40 quick starts and quits each of the main window, the Network page, the Storage page
   (quit after 0.3 s, workers busy), the System window and Mouse Properties (`nfua_quick_starts`): none may crash or
   stay behind. All three `main()` functions end through `nfua_common.qt.leave.leave` (Qt is never taken apart).

`tests/live_roundtrip.py` is separate and deliberate: it sends nine real apps the value they already
have through `--set` and reads it back, and writes one Search key to its current value and restores the bytes.

## Pitfalls
- **The other hidden tests draw smooth text; the real session does not** (fontconfig `antialias=false`, hinting on).
  Icons and anything placed by font metrics can differ: icons are `controls.Glyph` (the shared slot's measured ink,
  centred in the cell), drop-downs are `controls.Combo` (paints its own chevron). Never position an arrow as a child widget at
  fixed pixels, never put a symbol in a `QLabel`. `tests/look_test.py` checks both with the real settings.
- Qt registers with the desktop portal at start; tests set `QT_NO_XDG_DESKTOP_PORTAL=1`.
- `gio mime` only lists apps present in `mimeinfo.cache` (`update-desktop-database`).
- The window uses the normal xfwm4 frame (Windows10-Toss), not an own title bar: snapping and the
  edge-grab resize zone work unchanged.
- Search's own settings window can overwrite a change made here while it is open and being typed in.
