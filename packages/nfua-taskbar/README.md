# Win10 Taskbar for Xfce

A from-scratch Windows 10 style taskbar that replaces `xfce4-panel` (and the docklike plugin,
the genmon helper scripts, the separate volume pop-up program and the binary patch that came
with them). Every part of the bar lives in this one program: start button, app buttons, tray,
volume (icon, slider, pop-up, keys), language switcher, solar clock, Action Center button, Show
Desktop strip, and the rule that no window may sit behind the bar. One resident Python + GTK 3
process; GTK is Xfce's own toolkit, so it follows the session's scaling, fonts, icon theme and
drag-and-drop without any glue. No extra packages are needed.

It looks like the panel it replaces: same 92 px bar, same colours, same icon sizes, and every
part sits on the same pixels (checked against a render of the old panel, see *Tests*).

## Daily use

| Where | What |
|---|---|
| Start button | opens the start menu (`start.command`, started on the taskbar's own display: no display is named in the command; an old `env DISPLAY=:0.0 …` value in config.json is read without that prefix) |
| Start button, **something dragged and held over it** (a file, a launcher; from the Explorer, the Desktop …) | after half a second (`start.spring_ms` in config.json) the start menu opens for the drag, so the thing can be dropped (pinned) in it: `start.drag_command`, the menu's `--open-for-drag` (never the toggle). Once per visit, not while the menu is open; the button itself takes no drop. Nothing is opened when the drag has ended meanwhile (no button held, pointer elsewhere, or the dragging program gone) |
| Start button, **right click** or **Win+X** | Power User Menu: Apps and Features (Programs and Features, first like in Windows), Power Options (`win10power`, key O), Event Viewer, System (the classic Control Panel System window), Device Manager, Network Connections, Disk Management (`win10diskmgmt`, key K), Computer Management (`win10compmgmt`, key G), Autoruns Tuner (no access key: its letters are taken), Terminal, Terminal (Admin), Task Manager, Settings, **Start button settings…** (key B: the configurator, `nfua-presets --configure start`; left out while it is missing), File Explorer, Twin Commander, Search, Run, **Shut down or sign out** (Sign out, Shut down, Restart, and the "Restart to ..." entries of `power.others`), Desktop. Letters work like in Windows (Win+X, U, U = shut down). Rows are in config `winx`, the power commands in `power`; a row whose program is missing is left out |
| `nfua-taskbar --shutdown-dialog [NAME]` | the **Shut Down NFUA OS** box: a grid of big icon tiles, three per row (icons in `icons/power/`, drawn 1:1 from the exact-size PNG, never scaled): Shut down (preselected), Restart, Sign out, then this PC's "Restart to ..." entries (`power.others`: none by default, so the shipped box is one row; a PC lists its own in config.json with their pictures in `<config folder>/icons/power/`; `install.py` copies the ones the program shipped before 2026-11-20 (Restart to BIOS / Windows) there from git history once, never overwriting). Arrow keys move (with wrap), Home / End, Enter = OK, Esc = Cancel, a click selects, a double-click runs. `NAME` (shutdown, restart, signout or the id of a "Restart to ..." entry) opens the box with that choice preselected; it never runs it. As a list of icon + name rows instead: `nfua-taskbar --set power.box_layout list` (back: `grid`). The same icons are on the Win+X submenu rows. Pictures: `shots/shutdown-box-grid.png`, `shots/shutdown-box.png` (list), `shots/winx-power-submenu.png`. Each entry runs the command in config `power` (`shutdown`, `restart`, `signout`; each of `others` its own `command`, its `icon` from `icons/power/` or `<config folder>/icons/power/`) |
| App button, click | start the app / switch to its window / minimize it if it is already in front. Several windows: a list pops up |
| hover | previews of the app's windows side by side (title + a small live picture); click one to switch, **X** or middle click closes that window. `"tasks": {"previews": false}` gives plain lines |
| middle click, Shift+click | another window of the app |
| Ctrl+click | next window of the app |
| right click | jump list like Windows 10: **Pinned** and **Recent** files of that app on top (Recent = what it opened lately according to the desktop's own list `~/.local/share/recently-used.xbel`, read when the list opens: newest first, 10 at most (`tasks.jump_recent`, 0 = none), files that are gone left out; an app that never registers what it opens gets the recent files of its own file types instead, a browser gets none that way; a click opens the file with the app; the pin that shows at a row's right end under the pointer keeps the file under Pinned, the same spot lets it go; pinned files are saved as `tasks.jump_pinned`), then **Tasks** (the app's own actions and `tasks.jump`), then start it, Pin / Unpin, Close window(s). Pictures: `shots/jumplist-recent.png`, `shots/jumplist-pinned.png`. **Pin works for any running program**: if it has no launcher the taskbar writes one (and removes it again on Unpin) |
| **drag** a button | move it; the others make room while you drag. Pin order is saved |
| **drag a file over** a button | hold it there for half a second: the app's window comes to the front, then drop into the window. Dropping on the button itself opens the file with that app |
| **drop a launcher** (`.desktop` file) on the bar | pins it at that spot |
| start menu, right click an app | **Pin to taskbar** / Unpin from taskbar (same as `nfua-taskbar --pin NAME`) |
| pinned at the start | a fresh user (no `tasks.pinned` in config.json): **File Explorer, App Installer, Settings** (`nfua-explorer`, `nfua-install`, `nfua-settings`; one not installed is simply not shown; no browser: a fresh account has none). A config.json with its own `pinned` list keeps it (this PC's does). Test: `tests/test_default_pins.py` |
| **windows and the bar** | the bar is a hard edge: a window you drag or resize stops at it (the pointer stops too), and a window that lands behind it any other way is moved back up at once |
| Win+1 … Win+9 | the first nine buttons |
| **full row** | buttons first get narrower (down to icon + 4 px). When even that does not fit, the row shows one **page** of buttons and two small arrows appear at its right end: click ▲ / ▼ or turn the **wheel** over the row to change the page. Activating a window any other way (Alt+Tab, a click on it, Win+number) shows its page. The arrows turn orange and flash when a window on a page that is not shown wants attention. Win+1 … Win+9 always count from the first button of the whole row; dragging moves a button within its page. Picture: `shots/paging.png`, `shots/paging-alert.png` |
| orange button | the app wants attention; it clears when you look at it |
| Tray icon | left / middle / right click and wheel go to the app; right click shows its menu |
| Network icon with the Network Settings app (`network.app`, default `nfua-network`, found through the common library) | the flyout's **Network & Internet settings** link opens `--page status`; right click: **Troubleshoot problems** (`--do refresh`, then `--page status`), **Open Network & Internet settings** (`--page status`), **Network connections** (`--page adapters`); right click on the Wi-Fi / Airplane mode tile: **Go to Settings** (`--page wifi` / `airplane`); when that menu closes the flyout takes its keyboard / pointer grab back (any menu opened from a flyout does, `Flyout.menu_closed`). Without the app: the Settings window's page (`network.settings`) as before |
| **Removable drives** (`drives.py`; `drives.enabled`, default on) | while a USB / removable drive with a file system is plugged in, the **Safely Remove Hardware and Eject Media** icon is in the notification area (new icons start in the overflow; it can be kept on the bar like any icon). A click (left or right) lists **Eject <label> (E:)** per drive (letters = the Explorer's, `--letters --json`, asked only while a removable drive is there: with none, udisks' changes start no Explorer; `--status` tray.drives letter_asks / letter_asks_skipped); in the ^ overflow the list's menu gives the overflow its grab back when it closes (Esc / a click elsewhere still close the overflow); Eject = udisks `Filesystem.Unmount` of every mounted volume, then `Drive.PowerOff` (else `Eject`), then the notification **Safe To Remove Hardware**. A volume in use: **Problem Ejecting** naming the programs that hold it (open files / working folder, from /proc). **AutoPlay** (`drives.autoplay`: ask / open / nothing, default ask): a volume mounted after the taskbar started asks in a notification: **Open folder** / **Always open** (saves `open`) / **Do nothing**; the folder opens in the Explorer. Not settable by `--set`: `drives.icon` (an icon name, `media-eject`; the user's icon slot later), `drives.explorer` (command; default the Explorer through the common library). The bus is the system bus, or `NFUA_TASKBAR_UDISKS_BUS` (tests: a private one); from a Claude session or a test harness real drives are only listed, never ejected. Tests: section `drives` (stand-in udisks `tests/fakeudisks.py` on a private dbus-daemon, stand-in notification server `tests/fakenotify.py`) **Automount** (`drives.automount`, on): a plugged-in removable drive's file-system volumes are mounted through udisks Filesystem.Mount as the user (no root; never HintIgnore / HintSystem / not-HintAuto volumes or a system disk), once per plug-in, drives already in at taskbar start too (without AutoPlay); then AutoPlay as above. Never from a Claude session or a test harness on the real drives (`--status` tray.drives would_mount). The tray picture is the slot `taskbar.tray.removable`: the user's No Margins Drives art `icons/tray/drive-removable_<size>.png` + svg (SOURCE.txt; full height at every size), the biggest exact-size file whose artwork fits the slot, copied 1:1 and centred (the 32 px one in the 32 px slot at 200 %), never resampled; `drives.icon` = an icon name overrides it |
| Tray icon size | every icon's **visible artwork** is 32 screen px on its longer side at 200 % (Windows 10's tray), on the bar and in the ^ flyout, for StatusNotifier names / pixmaps and XEmbed icons alike: the picture's transparent margin is cut away (alpha > 16) and its content fitted, aspect kept, centred. The source is the exact-size picture when its content already fills the slot (1:1), else an SVG (drawn 4x and scaled down when it has a margin), else the nearest larger picture scaled down; a smaller one is scaled up only when nothing larger exists. `tray.icon_content` (8 to 32, default 32) draws the artwork smaller |
| **^** | the hidden icons. **Drag** an icon onto **^** (or into its flyout) to hide it, drag it from the flyout onto the bar to keep it there, drag along the bar to reorder; a free slot opens where the icon will land. **^** turns orange when a hidden icon wants attention; right-click it for the settings. New icons start hidden. The same choices, plus on/off for volume, layout, clock and Action Center, are in the start menu's **Notification Area Icons** window |
| **System icons drawn in code** (`glyphs`: drawn / pictures, default drawn; M-36, 2026-11-27) | the ^ of the notification area, the speaker (0-3 waves, the quiet ones dimmed, muted X) and the Action Center bubble (unread count 1-9 / 9+ in a pixel figure) are drawn by `glyphs.py` (pycairo, like the battery icon) at exactly the screen size: every edge on a whole pixel, nothing antialiased, so 125 / 150 / 175 % are as sharp as 100 / 200 %; network, speaker and bubble share one visible height per scale (14 / 18 / 21 / 25 / 28 px at 100 / 125 / 150 / 175 / 200 %), centred in their slots; white on the dark bar, black on the light one. The small bar (size small) draws its Search magnifier the same way, centred in its tile (M-38). **The network icon is the user's approved Tray-Net "No Margins" SVG** (`icons/net/*.svg`, slots `taskbar.net.*`: wired with its RJ45 plug, wired-warn, disconnected, airplane, wifi-0..4 with -lock / -warn; restored 2026-11-28 after the user's real-hardware test, `net.glyph_pixbuf`): rendered crisp (no antialiasing; the files are not changed) at the render size whose painted height is exactly the harmonised height above, centred on whole pixels, in the bar's ink; `glyphs.network` only when a slot has no SVG. `--set glyphs pictures` = the picture sets as before (the user's Tray-Net / Tray-Audio art at the full icon size, the Action Center's bubbles). Tests: `tests/test_glyphs.py`, `tests/test_net_svg_glyph.py` (no display) and the goldens |
| **Battery** (laptops only; `battery.py`, system icon `battery`) | a battery icon left of the network icon, drawn in code (`batteryicon.py`, pycairo; no picture files, no icon slot): a horizontal battery in the bar's line style (white on the dark bar, black on the light one), the charge as a fill in 11 steps (0, 10 ... 100 %, whole tens rounded half up: 4 % = empty, 5 % = one tenth, 95 % = full), a bolt while charging, amber fill at 20 % or less and red at 10 % or less while on battery (colours `@battery_low` / `@battery_critical` of the style sheets); every edge on a whole screen pixel and nothing antialiased, at `battery.icon_size` x the screen scale (sharp at 1, 1.25, 1.5, 1.75 and 2x; preview `shots/battery-icon.png`: full, 60 %, low, critical, charging at 1 .. 2x, dark and light); drawn again only when the step, charging, warning, look or size changes (no timer of its own). `battery.show_percent` (default off) adds the charge in % as text next to the icon. The exact percent and the time left or until full are in the tooltip and the flyout (`/sys/class/power_supply`, every `battery.poll` s). A battery whose controller makes its numbers up (cycle count 0 together with a full capacity exactly equal to the design capacity, `energy_*` or `charge_*` pair) gets no time until full and an unknown health; the percentage and the time left on battery still show (the same rule as the Settings app's battery page). **Click** = the **battery flyout** (`batflyout.py`): the charge in big, the time left / "Charging · 40 min until full" (none from such a controller: just "Charging") / Fully charged / Plugged in, not charging; **Power mode** slider over the power mode daemon on the system bus (`org.freedesktop.UPower.PowerProfiles`, else the older `net.hadess.PowerProfiles`; switching = its `ActiveProfile`, allowed for the active session, no root): shown only while the daemon runs (never started, never installed) and offers two or more of power-saver / balanced / performance, only the ones it offers (Best battery life / Balanced / Best performance), and it follows a switch made elsewhere; a refused switch gives a note and the slider goes back; **Brightness** slider (5 .. 100 %: a laptop panel never goes below 5 %, the OSD floors it there too) through the OSD (`battery.osd`, `nfua-osd --get-brightness --json` reads, `nfua-osd brightness N --device backlight:<name> --no-show` sets, bunched while the slider moves): shown only when `/sys/class/backlight` holds a panel and the OSD names it (no slider for external DDC/CI monitors: they stay with the Action Center and the brightness keys); **Battery settings** opens `battery.settings` (`nfua-settings --page batterysaver`, shown only while that program is there). Nothing is read before the first click. From a Claude session or a test harness the real daemon and OSD are only read. Picture: `shots/battery-flyout.png` (stand-in data). A desktop without a battery has no part at all, so no flyout |
| **Network icon** | wired / Wi-Fi strength / warning sign (no internet) / red X (not connected) / plane (Airplane mode: the shell's one Airplane mode, `nfua_common.airplane` (0.2.34), shared with the Action Center and Network Settings: on = every kernel radio blocked, else both NetworkManager switches off; on / off saves and restores the radios as they were); the tooltip names the connection and says "Internet access" or "No internet access". **Click** = the network flyout: the wired connection ("Ethernet — Connected" / "No internet" / "Not connected") and, only if a Wi-Fi device exists, the Wi-Fi networks (signal bars, lock, Connected / Secured / Open) plus the **Wi-Fi** and **Airplane mode** tiles. The network list scrolls inside the flyout once it would not fit the screen (up to 40 networks; height cap = the monitor less the bar and the flyout's other lines, scroll position kept across the 5 s signal refill, the wheel works over the rows); a short list (this PC: one wired row) is pixel for pixel as before, with no scroll bar. Click a row to open it: **Disconnect** / **Connect** (a secured network without a saved profile asks for its key). Disconnecting the **only** connection (or switching off the radio that carries it) asks first. The link **Network & Internet settings** and the icon's right-click entry appear once the Settings window has a page called `network` (`win10settings --list-pages`). Nothing here edits connections, DNS or routes. Pictures: `shots/network-wired.png`, `shots/network-wifi.png` (stand-in Wi-Fi data), `shots/network-ask.png`, `shots/network-key.png` |
| Speaker | wheel = volume, middle click = mute, click = slider, right click = Windows 10's menu: **Open Volume mixer**, **Open Sound settings** (`volume.settings`, the Settings Sound page), **Sounds**, **Playback devices**, **Recording devices** (the classic Sound dialog, `win10sound --tab sounds|playback|recording`; `volume.device_entries` false leaves only Sounds), a line, then **Mute** / Unmute. An entry whose program is not there is left out. Picture: `shots/volume-menu.png`. The volume keys and the indicator are win10osd's (Xfce shortcuts); `volume.media_keys` / `volume.osd` make the taskbar take the keys / show its own pop-up at the top left again. The slider flyout names the output device on top; with more than one device, **click the name** to pick another (it becomes the default output) |
| **Volume Mixer** | `nfua-taskbar --mixer` (or right-click the speaker). The first time it opens next to the speaker icon (its frame's right edge at the icon's, its bottom on the bar's top; below a top bar, beside a side bar; the frame placed once shown, so title bar and borders count); after that where the user left it (place and size saved on close in `~/.config/nfua/taskbar/mixer-window.json`, the library's `nfua_common.winstate` form; a place on no screen falls back to the first rule); asked again while open, the open one comes up where it is. The classic Windows window, dark: the **Device** column (click the device name ▾ to pick the output device; master slider; mute) and one column per application that has an audio stream (icon, name, slider, mute button), "System Sounds" first when such a stream exists. A green **level meter** beside every slider shows what is playing right now. Columns appear and vanish with the streams; with many applications the columns scroll sideways. Sliders go from 0 to `volume.max`. Esc closes it. One window only: a second call brings it to the front; it also works without a running taskbar. Pictures: `shots/mixer.png`, `shots/mixer-many.png`, `shots/mixer-devices.png`, `shots/volume-devices.png`. To use another mixer program instead: `"volume": {"mixer": "COMMAND"}` in config.json |
| EN / UA | keyboard layout: click = the language list, wheel or middle click = next one (`"layout": {"click": "next"}` makes a click switch at once) |
| Solar clock | sky with the sun or moon on its arc + time to the next sunrise / sunset; click = details (big sky, times, daylight, moon); **right-click = switch to the system clock**. Not shown until you switch: right-click the system clock > **Solar clock** (saved in `items`; the default list has the system clock since 2026-11-28) |
| System clock | time over date like Windows 10 (the default: a fresh user's bar shows it; a config.json with its own `items` list keeps that list, e.g. one with `solarclock`; right-click it > **Solar clock** switches, right-click the solar clock > **System clock and calendar** switches back). Click = **calendar**: big time, month grid (arrows, wheel, PgUp/PgDn, arrow keys, Home or a click on the date = today), the chosen day's events Like Windows 10, a click on the month title zooms out: the 12 months of the year, a second click the years of the decade; a click on a month or year zooms in again; arrows and wheel then go a year or a decade at a time. The big time (with seconds), the long date, day and month names, event times and the first day of the week follow the shell-wide regional format (`nfua_common.fmt`, `~/.config/win10shell/region.json`; a `clock.week_start` written into config.json wins over the region). The seconds tick once a second only while the flyout is shown. Pictures: `shots/clock-flyout.png`, `shots/clock-flyout-months.png`, `shots/clock-flyout-years.png` (hidden screen, regional format en_US) |
| Google Calendar | right-click either clock > **Google Calendar…**, paste the calendar's *Secret address in iCal format* (Google Calendar > Settings > your calendar > Integrate calendar). Days with events get a small line, the chosen day's events are listed, the clock's tooltip names today's next ones. Read-only, fetched every 15 min (`clock.refresh_minutes`) and when the calendar opens; **Refresh calendar events** in the same menu. Addresses are kept in `~/.config/nfua/taskbar/calendars.json` (mode 600), the last copy of each calendar in `~/.cache/nfua/taskbar/` |
| Bubble | Action Center (with unread count; no tooltip). **Right-click**: **Focus assist** (Off, On, For 30 minutes / 1 hour / 2 hours, Until 8:00; the dot marks the state, read when the menu opens), **Open action center**, **Notification settings**. Focus assist is read and set only through the Action Center's own hooks (`actioncenter.hooks` in config.json: `<hooks> --get focus_assist`, `<hooks> --set focus_assist off\|on\|+30\|+60\|+120\|08:00`); the settings page is `actioncenter.settings` |
| Bottom-right corner | rest the pointer there: peek at the desktop until you move away; click = show desktop / bring windows back (`"peek": {"hover_ms": 0}` = click only) |
| Right click on the Task Manager button | jump list with its tabs (Processes … Services); any app can get such entries: config `tasks.jump` = `{app id: [[label, command], …]}` |
| Task View button (right of Search) | click = Task View (Win+Tab), a click while it is open closes it: both are nfua-alttab's (`nfua-alttab --taskview`, config `taskview.command`; the taskbar starts no Task View and no process of its own). Tooltip "Task View"; the Search button's size and hover / pressed colours; glyph: stacked cards, drawn by `taskview_icon.py` at exactly the icon's device size in the bar's ink (both styles; `icons/taskview.svg` = the slot `taskbar.taskview`). While Task View is open the button looks pressed (the hover colour, as Start with its menu open): nfua-alttab writes `open` / `closed` into `$XDG_RUNTIME_DIR/nfua-alttab-taskview.state` (config `taskview.state_file`, env `NFUA_ALTTAB_TASKVIEW_STATE_FILE`), the taskbar watches that one file (inotify, no polling; while it is missing its folder, for the moment it appears: the taskbar never makes it, and the file of the name before the rename is not read any more, H-29). The Start button follows `nfua-startmenu.state` the same way. Right click = the bar menu. Picture: `shots/taskview-before-after.png` (an older glyph; before, after, after with Task View open; dark and light) |
| Search (right of Start) | Windows 10's **Search**: an icon (default) or a box saying "Type here to search"; a click on the icon opens Search (`search.command` = `nfua-search`). **The box takes typing itself** (M-39, 2026-11-27): a click puts the keyboard in the box and the Search flyout shows its results right above it (below a top bar), without a text field of its own (protocol P1 over the flyout's socket, `searchbox.py`: `BOX x y w h` with the box's root-pixel rectangle, `BOXTEXT` after every change, `BOXKEY` Up / Down / Return / Escape / Tab / PageUp / PageDown and Right / Left at the text's end / start, Shift+ / Ctrl+ in front); the flyout's `CLOSED` (a launch, Esc, a result clicked) or a click on another window (`BOXCLOSE`) ends it: the text is cleared and the window that had the keyboard gets it back. A flyout older than P1, or none running: the click opens Search as before. In the modern style the box is its own pill: it lights up on hover and while typing (no rounded tile behind it). `--status` search.box (typing, text, sent lines). Bar menu **Search ▸ Hidden / Show search icon / Show search box** (`search.mode`). It replaces the old "search" launcher of the `custom` block (same look) and needs no entry in `items`. Test: `tests/test_searchbox.py` (stand-in socket `tests/fakesearchbox.py`; suite taskbar:looks) |
| Right click on empty bar | Windows 10's taskbar menu: **Search ▸**, **Show Task View button** (✓), **Cascade windows**, **Show windows stacked**, **Show windows side by side** (the normal windows of this desktop inside the work area; afterwards the menu offers Windows' **Undo …**, which puts every window back), **Show the desktop** / **Show open windows**, **Task Manager**, **Lock the taskbar** (✓), **Taskbar size ▸** (Small / Medium / Large: `size`), **Icon position ▸** (Left / Centered: `alignment`; Centered greyed in the classic style, which keeps its apps at the start), **Running app indicator ▸** (Classic: a line under the whole button / Modern: a short pill under the icon: `tasks.indicator`, auto = the style's own), each opening to the side on hover with the current choice marked, **Customize notification area icons...** (the Notification Area Icons window, `menu.tray_settings`), **Turn system icons on or off ▸** (Clock, Volume, Network, Input Indicator, Action Center, ticked when on: the same `system_icons.*` keys as Settings > Taskbar), **Taskbar settings**, **More ▸** (Taskbar config file, Taskbar style (CSS, expert), Reload taskbar). No Exit: stop it with `nfua-taskbar --quit` |
| **Taskbar location on screen** (`edge`: bottom / top / left / right) | the bar on any screen edge, live (`nfua-taskbar --set edge left`). Its line and the app-state lines stay on its inner side; on the left / right (`vertical_width`, 80) Start, Search and Task View sit at the top, the apps are stacked one row high each, the tray icons and the clock under them, Show desktop across the bottom (the search box shows as the icon there, as in Windows). The work area follows (strut); every pop-up of the bar opens on the screen side; the ^ points that way; the hard edge works on every edge. The rest of the shell follows the **geometry file** (`$XDG_RUNTIME_DIR/nfua/taskbar/geometry.json`, contract `../notes/taskbar-geometry.md`) |
| **Lock the taskbar** off | Windows 10's dotted grips appear before the app area and before the tray. **Drag an empty spot** of the bar: it jumps live to the edge whose triangle (the screen cut by its diagonals) the pointer is in; release keeps it (`edge`), **Esc** puts it back (edge, rows and width, also after a live resize); a press and release on the resize handle without a motion changes and saves nothing; the work area changes once, at the end. **Drag its inner edge** (the resize pointer): at the bottom / top whole rows (`rows`, 1 to 4, at most half the screen; the app buttons fill row after row; Start, Search, Task View and the system icons stay one row high at the top and the tray icons wrap into the rows, M-50), on a side any width from 60 px to half the screen (`vertical_width`) |
| **The modern style** (`style`: classic / modern; older names win10 / win11 still read) | a 48 px bar (normal; small 30, large 60 with 16 / 24 / 32 px app icons, tiles 5/6 of the bar; small: Start, Search, Task View and the apps on one 28 px pitch, the Start logo 16 px, the magnifier drawn in code, M-38) in its own solid colours; Start (the NFUA 3 x 3 logo, drawn as in the classic style), Search, Task View and the apps form one group **centred on the bar** (`alignment` left / center); every part shows a **rounded tile** on hover / press, the active app keeps its tile; running apps get a **pill** on the screen side (grey, short; the active one longer in the accent colour; orange for attention); ^ and tray icons in tiles; Show desktop is a thin line at the very end. A full row: the centring gives way at the start first (nothing clipped), then the row pages with the pager in its own slot (M-53). On a wide side bar the pill sits right beside its tile (M-54). On every edge; labels and badges work too. The right-click menu stays the full one |
| **Show accent colour on the taskbar** (`accent`) | the bar takes a tint of the accent colour (`colors.accent` when set, else the shell's accent), in both looks and both styles (`accent.py`): darkened in the dark look, lightened in the light one, as far as the look's ink (white / black text and glyphs) needs to keep at least 4.5:1 against the bar and every state on it. Hover, pressed, running and active tiles are translucent overlays of white (dark bar) or black (light bar) over that tint, never an opaque grey; the active app's line / pill is an accent tint with at least 4.5:1, a running app's a neutral with at least 3:1; the bar's inner edge gets a subtle accent-tinted hairline (also in the line look); Start, Search, Task View, the tray, the clocks, the battery and Show desktop all take the same hover overlay. A new shell accent changes the bar at once. Off = the bar exactly as before. Pictures: `shots/accent-*.png` (local) |
| **Automatically hide the taskbar** (`autohide`) | hidden, a 2 px line stays at its edge and it reserves nothing (windows use the whole screen; the hard edge is off). It slides out (150 ms) when the pointer touches the line, for the start menu, an app asking for attention, Win+number, Win+X or something dragged onto the line, and hides 500 ms after the pointer left, never while one of its menus or flyouts is open. Timers run only while it slides or waits: idle stays idle |
| **Sizes like Windows 10** (default `"auto"`) | the app icons, the buttons, Start with its logo and the Search / Task View glyphs follow the bar's height with the ratios of a real Windows 10 taskbar (the user's reference `../notes/shots/windows10-taskbar-reference-40px-200pct.png`): at height 40 icons 24 px, buttons 49 px apart, Start 50 wide with a 16 px logo; at 46: 28, 56, 58, 18. A number instead of `"auto"` (`tasks.icon_size`, `tasks.button_width`, `start.width`, `start.logo`, `search.icon_size` / `padding`, `taskview.icon_size` / `padding`) fixes that size. `tasks.icon_fill` = apps whose Linux icon has transparent padding baked in where Windows' own fills the slot: the margin is cut away and the content fitted to the icon size, sharp (default `["com.anthropic.Claude"]`: claude-desktop.png is 40 x 39 in 48, Windows' 48 x 48; measured against the reference, Resolve, Antigravity, Chrome, Canary, qBittorrent, Settings and Home Assistant already match). **No Margins icons**: the user's edge-to-edge versions of 32 shell apps' icons (`icons/apps/<folder>/<folder>_<size>.png` + `.svg`, copied byte for byte, `icons/apps/SOURCE.txt` with sha256 and source, `icons/apps/names.json` = theme icon name or window class -> folder, older and newer names both; slots `taskbar.app.<folder>`): an app button whose launcher's Icon= or window class is listed draws the file of exactly the screen size (32 / 48 / 64 px), never resampled when that size exists, without the fill or optical step; only on the taskbar. `tasks.icon_scale` = your own factor per app id (e.g. `{"com.anthropic.claude": 1.15}` for an icon whose picture has a wide margin); `tasks.optical_size` (off, Windows does not do it) draws icons that fill their square one step smaller |
| **How running apps look** (`tasks.running_style`) | **windows** (default, as a real Windows 10 taskbar): no line along the bar, a running app has no grey button, only a short line on the screen side, as long as the bar is high (80 px at height 40); **classic**: the grey running button with its line on the inner side and the bar's line, as before. The active app keeps its blue in both, its line edge to edge. The lines' thickness: `tasks.running_line_px` (screen px; "auto" = height / 20 logical px, at least 2: 4 px at height 40 and 200 %, as Windows; live with `--set`). Live: `nfua-taskbar --set tasks.running_style classic` |
| **Use small taskbar buttons** (`small_buttons`) | a 32 px row (64 at 200 %); the automatic sizes follow it (icons 20, buttons 39 apart, Start 40); the clock shows the time only. The stored sizes stay as they are (`--get height` still says 46) |
| **Combine taskbar buttons** (`tasks.combine`) | **always** (one button per app, as before), **never** (a button per window, labelled with its title, `tasks.label_width` wide; a pinned app without windows keeps its plain button; when the app's first window closes the next one moves into its button) or **when_full** (labelled buttons per window while they all fit, else one per app). Crowded: labelled buttons narrow first, then all shrink, then pages |
| **Progress** (`tasks.progress`) | Windows 10's progress on an app's button (a download, a render): the button fills along the bar behind the icon, the app's own line stays visible; colours by `tasks.progress_look` (default `plain`, the user's pick 2026-11-16: Windows 10's green #06B025 / paused yellow #DACB26 from aero.msstyles and a brighter red #FF5C5C for errors, the unfilled part loses the active tint so the fill stands out at ≥ 4.4:1; light theme #107C10 / #8A6A00 / #C50F1F; Master's download helper sends paused / error / unknown size as `x-win10-state`); indeterminate = a block that slides through (a timer only while one is shown); Windows 11 look: a thin accent bar under the icon in place of the pill. Sources, read-only, no polling: `com.canonical.Unity.LauncherEntry` (`progress`, `progress-visible`, `urgent` = attention) and the XApp window properties `_NET_WM_XAPP_PROGRESS` (0-100) / `_PULSE` (PropertyNotify). Who sends it on this PC (checked 2026-11-16): Claude desktop (Electron, if the app calls setProgressBar); Chrome / Canary only through libunity, which is not installed; DaVinci Resolve, qBittorrent, OBS, Steam: nothing |
| **Badges** (`tasks.badges`) | a count an app publishes (`com.canonical.Unity.LauncherEntry`, as Chrome's downloads) at the icon's lower right; 99+ above 99 |
| **Turn system icons on or off** | `system_icons.clock / volume / network / layout / actioncenter` false leaves that part out (`clock` covers both clocks) |
| More options | `tray.show_all` (Always show all icons: no ^), `clock.seconds`, `peek.use_peek` (off = click only). Every option: `nfua-taskbar --keys` |

## Changing things

Two files, both in `~/.config/nfua/taskbar/` (right-click the bar opens them). **Saving either
one changes the running taskbar at once**; a typo can't break it (the defaults are used and the
error is shown in the log and in `nfua-taskbar --status`).

* **`config.json`**: what is on the bar and how it behaves. Only write the keys you change;
  every key with its default and a comment is in [config.py](config.py). Examples:

  ```json
  {
    "items": ["start", "tasks", "tray", "volume", "layout", "clock", "actioncenter", "peek"],
    "tasks": { "group_click": "last", "button_width": 48, "hover_delay_ms": 250 },
    "tray":  { "new_icons": "bar" }
  }
  ```

  The Task View button needs no entry in `items`: it goes right of `search` (the Search button),
  or of `start`. List `"taskview"` in `items` only to put it somewhere else; `taskview.shown`
  false (the bar menu's "Show Task View button") hides it wherever it is.

* **`style.css`**: the look (colours, lines, fonts, pop-ups). Copy the rule you want to change
  from [style.css](style.css) and edit your copy; sizes are logical px (1 px = 2 screen px).

  ```css
  @define-color active_line #0078d7;          /* Win10 blue instead of the light blue */
  .bar .task.running { background-color: #2a2a2a; }
  ```

**Your own parts**: any command that prints xfce4-genmon style output can be a bar part:

```json
"custom": { "cpu": { "type": "script", "command": "~/bin/cpu-temp", "period": 5 } },
"items":  ["start", "tasks", "tray", "cpu", "volume", "layout", "clock", "actioncenter", "peek"]
```

Tags: `<txt>` `<img>` `<icon>` `<tool>` `<click>` `<txtclick>` `<iconclick>` `<css>`.
`nfua-taskbar --refresh cpu` re-runs it at once. `"type": "launcher"` with `icon` + `command`
gives a plain button.

## Dark and light look

The taskbar and everything it opens (window lists, jump lists and menus, the Win+X menu, the
calendar, the volume, language, network and hidden-icons flyouts, the Volume Mixer, the Shut
Down box, tooltips) follow the shell-wide **Windows mode**: `~/.config/win10shell/theme.json`,
key `"shell"` (`"dark"` or `"light"`; contract `../notes/theme-mode.md`). Only the
Settings app writes that file. **No file = dark = the look the taskbar always had**, pixel for
pixel. A change of the file changes the running bar at once (a file watcher, no timer): the
other colour set is loaded and the bar is built again, so every glyph is the one of the new
look; windows, pins and tray icons stay, an open Volume Mixer or Shut Down box changes too.

* Colours are **names** only: [style.css](style.css) defines every one (`@define-color`, the
  dark set) and uses no other colour in its rules; [style-light.css](style-light.css) gives the
  same names their light values (after Windows 10's light taskbar: light grey bar, black text
  and glyphs) and is loaded on top in light mode. Your own `~/.config/nfua/taskbar/style.css`
  is loaded last and wins in both looks; it may use and redefine the names.
* The light colours are chosen by rule, and the tests hold them to it: text and glyphs contrast
  at least 4.5 with every background they stand on; lines, sliders and marks at least 3; the
  states of a button (idle, hover, pressed, running, active, attention) and the rows of a menu
  differ by a set colour distance, so they can be told apart. The bar is a mid light grey
  (`#cccccc`) so that the near-white plates of running apps stand out from it.
* Glyph pictures: the white PNGs of `icons/` have black twins in `icons/light/` (same path;
  `tools_make_light_icons.py`). `look.icon(path)` picks the one for the look. The jump list's
  `close.png`, `pin.png`, `unpin.png` are the library's shared slots `symbol.cancel` / `symbol.pin` /
  `symbol.unpin` (the user's System UI Line set, a Fluent stand-in for a gap) rendered by
  `tools_make_icons.py` through nfua_common (`tests/test_symbols.py`). The network icons are the
  user's one-colour SVGs (`icons/net/*.svg`, slots `taskbar.net.<name>` in `assets/slots.json`, source
  "Taskbar & Tray/Tray-Net"), drawn at paint time at the exact screen size with the ink written in
  (white on the dark bar, black on the light one; `net.icon_pixbuf`). One-colour theme icons (volume) are
  tinted by the style (`@glyph`). The Action Center's bubble comes from that app in both inks:
  `win10ac-bubble…` (white) and `win10ac-bubble…-light` (dark, shown on the light bar; the plain
  one if a light file is missing). The solar clock's little sky
  is drawn for the bar it sits on (light bar: dark path and horizon, sun and moon with a dark
  rim, no glow). A **white one-colour picture** from anywhere (a launcher's icon such as the
  search button, a tray icon sent as a file or as pixels) is turned black on the light bar
  (`look.glyph(path)`, `look.ink(pixbuf)`; coloured pictures are left alone). The power pictures
  (your own coloured set) are the same in both looks; icons of
  tray applications are theirs.
* `nfua-taskbar --status` says what is shown: `"theme": "dark" | "light"`, `"theme_which": "shell"`.
* Not changed by the look: the small "calendar address" dialog (a plain window of the desktop theme).

## Start logo and logo states

The Start logo is the NFUA 3x3 logo, drawn square by square in code (`startlogo.py`), never
scaled: every pixel is fully on or off at every size. The grid is margin : square : gap = 1 : 4 : 1;
at 16, 32, 48, 64 … 256 px it is the user's own render in `icons/start-logo/` byte for byte (those files
and `icons/start-logo/start-logo.svg` stay as the reference, `tests/test_logo.py`). Other sizes take the nearest
whole pixels (24 = 2/6/1, 36 = 2/9/2 + 1 px, 40 = 3/10/2 or with `start.logo_gap wide` 2/10/3, 44 =
2/11/3 + 1). Colours: `ink` = #fcfcfc on the dark bar and black on the light bar (as before); a
colour below 1.8:1 contrast with the bar gets a 1 px ink frame (`start.logo_low_contrast`).

**Logo states** (`logostate.py`) let the logo show what is going on. A state is a look (`squares`:
9 entries row by row, each `base` = keep what is under it / `off` / a colour; or `pattern` +
`colours`), a `priority` and optionally `off` (`hidden` / `dark` for the squares that are off).
Built in:

| state | look | priority | switched on by (`start.logo_rules`) |
|---|---|---|---|
| `mic` | centre square red, the rest as it is | 80 | an app captures from a real microphone: the taskbar's one shared `pactl subscribe` (pasub.py, also the speaker's and the mixer's) + the source / source-output lists; monitor sources and paused streams do not count; no sound is ever read |
| `game` | crosshair: the four arms green, corners and centre hidden | 50 | Game Mode on: `"on": true` in `$XDG_RUNTIME_DIR/nfua/gamemode/state.json` (inotify on its folder) |

- The base look (`start.logo_pattern` / `start.logo_colours`) is drawn first, then every state that
  is on, lowest priority first; higher ones cover the squares they name. Equal priority: the one
  switched on later lies on top. Mic over Game Mode = the green crosshair with a red centre.
- Any program or script: `nfua-taskbar --logo-state NAME on|off [SECONDS]` (with SECONDS it goes
  off by itself: a one-shot; exit 1 for an unknown state). A state is on while any holder holds
  it: the command and each rule are separate holders, so `--logo-state mic off` does not hide a
  microphone that is still recording.
- **Camera in use** (`start.logo_camera`, on; built-in state `camera`, priority 81, rule `{"trigger": "camera", "state": "camera"}` in the default `logo_rules`): the middle row's left and right squares turn `start.logo_camera_colour` (#008080 teal); with the mic on too the centre is red between them. CameraWatch (event-driven): V4L2 nodes `/dev/video*` / `/dev/media*` watched with inotify (open / close; the /dev folder for cameras plugged in or out), the holders read from /proc/<pid>/fd (same-user processes; others' are counted as `hidden`); PipeWire through one `pw-dump --monitor` (a Video/Source node running, the users = running Stream/Input/Video nodes' application.name), started only while a camera device node is there (the /dev watch starts it when udev adds the first `video*` / `media*` node and stops it when the last one goes; with no camera nothing is resident; `listening` in --status). `ignore`: program names. `--status`: start.logo.engine.triggers[camera] with `using`, `devices`, `status` ("no camera devices" on this PC). Tests: section `camera` (stand-in device folder, stand-in pw-dump in tests/bin).
- **Performance preset** (`start.preset_glow`, on): the presets wheel calls `--logo-state preset-<id> on|off` (Normal = all off; `preset-normal on` = none): while one is on, a **steady glow** behind the Start logo in its colour (`active_colour` of `~/.local/state/nfua/presets/state.json` when it names this preset, else max-fps #ff374b, max-smoothness #a855f7, max-beauty #38bdf8, any other id the accent), strength `start.glow_strength`, no breathing; hover / press / menu open draw on top as usual; both styles (modern: on Start's tile), the edge line untouched. Start's tooltip adds "Preset: <name>" (`active_name`, else from the id). The file is read at start, so the glow survives a restart (`NFUA_PRESETS_STATE` = another file, for tests). `--status` block `preset`. Tests: section `presetglow`; goldens `bar-preset-<look>.png`.
- **Start logo patterns per program** (contract v1; written by the configurator, read and watched live here; `patterns.py`, `logorules.py`, `logorender.py`): `$XDG_CONFIG_HOME/nfua/taskbar/logo-patterns.json` = `{"version": 1, "patterns": {id: {name, squares: 9 x "#rrggbb" | ink | accent | off | base, off: hidden | dark, glow: null | {colour: "#rrggbb" | accent, strength 0-100, size 40-100 (% of the button's reach)}, anim: none | pulse | breathe, period_ms 600-10000}}, "rules": [{program: {by: process | exe | wm_class, value}, when: running | front, pattern: id | builtin:..., enabled}]}`; the first matching enabled rule wins (list order = priority), its pattern lies at priority 60 (over Clock 40, the preset glow 45 and Game Mode 50, under the microphone 80, camera 81 and time is up 90), its glow wins over the preset's. Matching follows the window list (opened / closed / focus; nothing polls); process = /proc comm, exe = path or file name (also a Windows .exe on a Proton command line), wm_class = class or instance, all case-insensitive. A bad file is refused whole (the last good one stays; `--status` logo_patterns.error). `start.logo_effects` false: the plain logo, no rules / states / glows (the microphone and camera still show). Commands (no taskbar needed): `--logo-patterns --json` (built-ins `builtin:base / clock / preset-* / game / mic / camera / clock-ringing` + the file's), `--logo-check FILE`, `--logo-render PATTERN.json --size N --scale S --look dark|light --out FILE.png [--button --style classic|modern --bar-size small|normal|large] [--phase 0..1]` (logo only: 1:1, alpha 0 / 255; `--button`: the whole button with its glow, within 1 colour level of the bar's own), `--windows --json`. `start.logo_privacy` (off): with the effects off, still the microphone / camera signals. Tests: section `patterns` (in the `looks` suite).
- **Hover glow** (`start.hover_effect`: none (default) / glow): a soft neon glow behind the logo while the pointer is over Start (not while pressed or the start menu is open). `start.glow_colour` accent (the shell's accent, #0078d7 until the library has its own) / #rrggbb, `start.glow_strength` 0-100 (60), `start.glow_pulse` (a slow breathing, 2.4 s). Drawn by GTK's CSS in the button's own pixels (glow.py: stacked two-stop radial gradients under the bar's line layer; GTK 3 draws many-stop radial gradients at the wrong radius), over the hover colour and under the crisp logo; the button keeps its size; fade 120 ms in / 200 ms out by CSS transitions; the breathing is a class swapped every 1.2 s, only while hovered. Tests: section `glow` (pixels beside the logo vs the button's side, dark and light bar).
- **The Clock app's timer** (`start.logo_clock`, on): the taskbar watches `$XDG_RUNTIME_DIR/nfua/clock/state.json` (`start.clock_file`; inotify, also while its folder is missing; the file changes only on start / pause / end). While a timer or focus phase runs, the eight outer squares are a ring that starts full and drains clockwise, the top-centre square going out first (state `clock`, priority 40, under Game Mode): accent while it runs, the centre yellow (`start.logo_clock_centre`, default `#ffd400`; `start.logo_clock_tick` steady, or blink = it dims to `#9e8200` for 250 ms once a second), grey (#8a8a8a) while paused or waiting. Time is up and it still rings (`clock-ringing`, priority 90, over Game Mode): all squares bright yellow, then blue sweeps clockwise round the ring from the top centre square by square, then yellow, and so on until the Clock rewrites the file (`start.logo_clock_done` the two colours, default `["#ffd400", "#1e6fff"]`; `start.logo_clock_step` ms per square, 100; the centre is the colour that last went round). Timers: one per square change while a timer runs (+ one a second with blink), the sweep only while ringing, none otherwise. Hover over Start: "Start" plus one line per item ("Tea · 4:12 left", "(paused)", "Eggs · time is up"). **Middle click** on Start opens `nfua-clock --tab timer` (focus: `--tab focus`); left click stays the start menu. Nothing shows while the file says `show_on_logo` false. Tests: section `clock`.
- New looks: `nfua-taskbar --set start.logo_states '{"rec": {"squares": ["base","base","base","base","ua-yellow","base","base","base","base"], "priority": 90}}'`
  (merged over the built-in ones field by field). New behaviours: a rule in `start.logo_rules` in
  config.json (`{"trigger": "mic", "state": NAME, "ignore": [program names]}` or
  `{"trigger": "file", "path": PATH, "key": JSON key, "state": NAME}`; without `key`: on while the
  file is there and not empty). Rules are not settable through `--set` (they name a path).
- Live: every change shows at once, no restart. Nothing polls: pactl events, inotify, one timer per
  one-shot. `--status` > `start` > `logo`: px, grid, squares shown, active states, holders,
  triggers.
- Pictures: `../notes/shots/nfua-start-logo-states.png`.

## Commands

```
nfua-taskbar                 start it and keep it running (this is what login runs)
nfua-taskbar --status        what it shows right now, as JSON (also has the config error, if any)
nfua-taskbar --get KEY       one setting as JSON, e.g. --get tasks.button_width
nfua-taskbar --set KEY VALUE change one setting now and save it (also KEY=VALUE)
nfua-taskbar --reload        rebuild from the two files
nfua-taskbar --restart       start the program afresh in place (after editing its Python files)
nfua-taskbar --pin NAME      pin an app (launcher id or .desktop path); --unpin NAME
nfua-taskbar --winx          open the Power User Menu above Start (what Win+X runs); again = close
nfua-taskbar --shutdown-dialog   open the Shut Down NFUA OS box (works without a running taskbar too)
nfua-taskbar --mixer         open the Volume Mixer (works without a running taskbar too)
nfua-taskbar --logo-state NAME on|off [SECONDS]   show / clear a logo state (mic, game, your own)
nfua-taskbar --quit          stop it
python3 install.py --status  is it installed, what does login start
python3 install.py --undo    back to the Xfce panel, now and at login
```

Log: `~/.cache/nfua/taskbar/taskbar.log` (start, reloads, config/style errors, any Python error with its
stack). If the taskbar ever crashes, the launcher starts it again; after three crashes in a row
(each within 30 s of its start) it takes its fallback (`NFUA_TASKBAR_FALLBACK`, default `auto`):
`panel` = it starts the old Xfce panel instead and says so in a notification and the log (a checkout
on a PC that has `xfce4-panel`, like this one: the rule since 2026-11-13); `restart` = no panel: one
notification, then it starts the taskbar again after a growing pause (5, 10, 20, 40, 60, 60 ... s;
`NFUA_TASKBAR_BACKOFF` / `NFUA_TASKBAR_BACKOFF_MAX`), each pause in the log; a run of 30 s or more
starts the count afresh. `auto` = `panel` when `xfce4-panel` is installed, else `restart`. The
packaged copy (`install.py --system`, see *Packaging*) is staged with `restart` as its default: the
NFUA desktop ships no Xfce panel.

**No X display yet** (sign-in while X is slow, a relaunch while X restarts): before GTK loads, the
taskbar waits for the display (`nfua_common.x11.require_display`, up to 8 s, `NFUA_DISPLAY_WAIT`
seconds, 0 = off; library 0.2.38) and, when it never answers, exits 75 (EX_TEMPFAIL) with one line
`nfua-taskbar: no X display :N after 8 s (...)` instead of GTK's "cannot open display". The launcher
takes 75 as "not there yet", not as a crash: it waits `NFUA_TASKBAR_DISPLAY_PAUSE` seconds (2) and
starts it again, at most `NFUA_TASKBAR_DISPLAY_TRIES` times in a row (5, about 50 s in all), then
gives up with exit 0 and a log line, without the fallback panel. Any other exit code keeps the old
rule: with the display gone (`xset q` fails) the session has ended and the launcher stops.

## Settings for other programs (`--status`, `--get`, `--set`)

For the Settings window and scripts. All three also work when no taskbar is running.

- `nfua-taskbar --status` prints JSON and changes nothing. With a taskbar: `"running": true`, `pid`,
  what the bar shows, and `"settings"` with every key of the table below. Without one:
  `"running": false`, `"pid": 0` (as every shell app; `null` before 2026-11-15), `"settings"` as the files say (and "nfua-taskbar is not running"
  on stderr). Exit code 0 both times. The status comes back over the session bus (hook `Status`
  of `io.github.nfuaos.Taskbar.Hooks`); no file is written. A running copy that does not answer the
  hook is reported as `"running": true`, `"answering": false` with the settings of the files.
- `nfua-taskbar --get KEY` prints one value as JSON.
- `nfua-taskbar --set KEY VALUE` (or `KEY=VALUE`) checks the value, changes the running taskbar at
  once and saves config.json (tmp file + rename). It returns when the taskbar shows the new value.
  The change is made inside the taskbar, so its own later saves (pins, tray order) keep it. Without a
  running taskbar the file is written directly. Exit codes as in every shell app
  (`nfua_common.cli`): 0 done; 1 refused, with one line on stderr (unknown key, value not allowed,
  broken config.json, the taskbar did not take it; nothing is written then); 2 the command line
  itself is wrong (`--set` without a value or with more than KEY VALUE, `--get` without one key).
  Words (`list`, `grid`, …) are taken in any case.
- These words are answered by [remote.py](remote.py) before GTK is loaded.
- A key is the path in config.json with dots. Lists are JSON (`'["start","tasks"]'`) or `a,b,c`.
  `items` and `tray.shown` / `tray.order` / `tray.new_icons` go the same way as the clock menu and the
  Notification Area Icons window; every other key saves and rebuilds the bar (same as `--reload`).
  **Several keys at once** (presets): `nfua-taskbar --set K1=V1 K2=V2 ...` checks every value first; one bad value and
  nothing is changed (exit 1, "nothing was changed"); then all are applied with ONE rebuild (hook `SetMany`, a JSON object).
  Colour keys `colors.*` (`#rrggbb` / `#rgb`, or `null` = the dark / light look's own colour) are written as `@define-color`
  into the bar's generated sheet, over both looks and under your own style.css (`taskbar.COLOR_NAMES` says which names).
- `hard_edge` and `xfce_panel_compat` now follow every reload (no `--restart` needed).
- `nfua-taskbar --keys` prints every settable key as a Markdown table (values, default, what it does).
  `nfua-taskbar --keys --json`: the same keys for the Settings page, one object each in this order:
  `key`, `type` (choice / toggle / number / float / text / colour / json), `default`, `label` (short),
  `help` (one sentence or ""), `group` (taskbar / items / start / apps / tray / clock / volume / input /
  drives / colours / layout), `advanced`; choices `values` + `labels`; numbers `min`, `max`, `unit`
  (px / ms / % / s / min / ""), `auto` (the word auto is allowed too); `empty` (null allowed),
  `special` (["accent"]), `depends` ({"key", "is": [values]}: show it only then), `hidden` (an older
  key). Renamed values (older ones still read and accepted by --set, stored under the new name on the
  next write): style win10 / win11 -> classic / modern, tasks.running_style windows / classic ->
  line / button, tasks.progress_look windows -> strong.
- **Effective values**: options that change other sizes (`small_buttons`, `clock.seconds`) are applied on
  top of the stored values; `--get` / `--set` / `--status` "settings" always show the stored ones.
- Not settable on purpose: everything that holds a command or path the taskbar runs (`start.command`,
  `start.state_file`, `clock.command`, `start.drag_command`, `actioncenter.command`, `actioncenter.hooks`, `actioncenter.settings`, `volume.mixer`, `volume.settings`, `volume.sound`, `taskview.command`, `taskview.state_file`, `search.command`, `search.icon`, `menu.*`, `winx`,
  `power`, `custom`, `tasks.jump`) and the Google Calendar addresses. Edit config.json for the
  commands; the calendar addresses only through the taskbar's own Google Calendar window.

| key | values | default | what it does |
|---|---|---|---|
| `locked` | true / false | `true` | Lock the taskbar (unlocked: grips; the bar can be moved and resized) |
| `small_buttons` | true / false | `false` | Older key: true = size small |
| `edge` | bottom / top / left / right | `"bottom"` | Taskbar location on screen: Bottom / Top / Left / Right |
| `vertical_width` | whole number 60 to 960 | `80` | Width of the bar on the left or right edge |
| `rows` | whole number 1 to 4 | `1` | Rows of the bar on the bottom or top edge (drag its inner edge while unlocked) |
| `autohide` | true / false | `false` | Automatically hide the taskbar |
| `style` | classic / modern | `"classic"` | Taskbar style: classic, or modern (centred apps, rounded tiles, pills) |
| `alignment` | left / center | `"center"` | Taskbar alignment of the modern style: left / center |
| `accent` | true / false | `false` | Show accent colour on Start, taskbar and action center (the taskbar: a tint of the accent in both looks) |
| `size` | small / normal / large | `"normal"` | Taskbar buttons: small (30 px bar, 16 px icons) / normal (40, 24) / large (48, 32); modern style: 30 / 48 / 60 |
| `height` | auto (follows the bar's height) or whole number 24 to 200 | `"auto"` | Height of the bar (logical px; 1 px = 2 screen px at 200 %); auto = the size's |
| `items` | JSON list of part names (or a,b,c) | `["start", "tasks", "tray", "network", "volume", "layout", "clock", "actioncenter", "peek"]` | The parts, left to right (Search and Task View find their own place; so does `battery`, which is a known name too but never shown on a machine without a battery, named or not) |
| `search.mode` | hidden / icon / box | `"icon"` | Search: Hidden / Show search icon / Show search box |
| `search.tooltip` | text | `"Search (Win+S)"` | Tooltip of the Search button |
| `search.icon_size` | auto (follows the bar's height) or whole number 8 to 128 | `"auto"` | Size of the Search glyph |
| `search.padding` | auto (follows the bar's height) or whole number 0 to 100 | `"auto"` | Space on each side of the Search glyph |
| `search.box_width` | whole number 120 to 600 | `300` | Width of the search box |
| `search.box_text` | text | `"Type here to search"` | Text in the empty search box |
| `start.width` | auto (follows the bar's height) or whole number 20 to 400 | `"auto"` | Width of the Start button |
| `start.tooltip` | text | `"Start"` | Tooltip of the Start button |
| `start.logo` | auto (follows the bar's height) or whole number 8 to 64 | `"auto"` | Size of the logo on Start |
| `start.logo_pattern` | all / plus / crosshair / x / corners / ring / centre, or 9 digits 1 / 0 (not all 0) | `"all"` | Which squares of the Start logo are on (a name or 9 digits 1 / 0, row by row) |
| `start.logo_colours` | mono / esports / ua-dual / ua-left-flag, one colour (name or #rrggbb), or 9 colours a,b,... | `"mono"` | Colours of the Start logo: a preset, one colour, or 9 colours row by row |
| `start.logo_off` | hidden / dark | `"hidden"` | Start logo squares that are off: hidden, or drawn dark |
| `start.logo_gap` | narrow / wide | `"narrow"` | Start logo at a size between two crisp grids: narrow or wide gaps |
| `start.logo_low_contrast` | outline / shade / as-is | `"outline"` | Start logo colours that hardly show on the bar: 1 px outline, shaded, or as they are |
| `start.logo_hover` | same / lit | `"same"` | Start logo under the pointer / pressed: same, or lit (off squares drawn dark) |
| `start.logo_open` | same / all | `"same"` | Start logo while the start menu is open: same, or all squares on |
| `start.logo_states` | JSON object {name: {"squares": [9 x base / off / colour] or "pattern" + "colours", "priority": n, "off": hidden / dark}} | `{}` | Logo states over the built-in mic and game: {name: {squares | pattern + colours, priority, off}} |
| `taskview.shown` | true / false | `true` | Show Task View button |
| `taskview.tooltip` | text | `"Task View"` | Tooltip of the Task View button |
| `taskview.icon_size` | auto (follows the bar's height) or whole number 8 to 128 | `"auto"` | Size of the Task View glyph |
| `taskview.padding` | auto (follows the bar's height) or whole number 0 to 100 | `"auto"` | Space on each side of the Task View glyph |
| `tasks.pinned` | JSON list of names (or a,b,c) | `["nfua-explorer", "nfua-install", "nfua-settings"]` | Pinned apps, left to right |
| `tasks.button_width` | auto (follows the bar's height) or whole number 20 to 400 | `"auto"` | Width of an app button |
| `tasks.gap` | whole number 0 to 100 | `2` | Space between app buttons |
| `tasks.icon_size` | auto (follows the bar's height) or whole number 8 to 128 | `"auto"` | Size of the app icons |
| `tasks.group_click` | list / last / cycle | `"list"` | Click on an app with several windows: list / last window / cycle |
| `tasks.hover_list` | true / false | `true` | Show the window list when the pointer rests on an app |
| `tasks.hover_delay_ms` | whole number 0 to 60000 | `400` | Wait before the window list shows |
| `tasks.hover_hide_ms` | whole number 0 to 60000 | `250` | Wait before the window list hides |
| `tasks.list_width` | whole number 100 to 2000 | `260` | Width of the window list |
| `tasks.previews` | true / false | `true` | Small live pictures of the windows in the list |
| `tasks.preview_width` | whole number 40 to 2000 | `200` | Width of a window picture |
| `tasks.preview_height` | whole number 40 to 2000 | `120` | Height of a window picture |
| `tasks.preview_refresh_ms` | whole number 100 to 60000 | `500` | How often the window pictures are renewed |
| `tasks.middle_click` | new / close / none | `"new"` | Middle click on an app: new window / close / nothing |
| `tasks.drag_threshold` | whole number 1 to 200 | `8` | How far a button must be dragged before it moves |
| `tasks.spring_ms` | whole number 0 to 60000 | `500` | Hold a dragged file over an app this long to bring its window up |
| `tasks.drop_files` | open / none | `"open"` | A file dropped on an app opens with it (open) or not (none) |
| `tasks.super_number_keys` | true / false | `true` | Win+1 to Win+9 open or switch to the apps |
| `tasks.attention_flashes` | whole number 0 to 1000 | `6` | How often an app asking for attention flashes |
| `tasks.this_workspace_only` | true / false | `false` | Show only the windows of the current desktop |
| `tasks.launch_feedback_ms` | whole number 0 to 60000 | `3000` | How long a starting app shows as starting |
| `tasks.combine` | always / when_full / never | `"always"` | Combine taskbar buttons: Always, hide labels / When taskbar is full / Never |
| `tasks.label_width` | whole number 80 to 400 | `168` | Width of a labelled button (when buttons are not combined) |
| `tasks.optical_size` | true / false | `false` | An icon drawn edge to edge is shown one step smaller, to read as big as the others |
| `tasks.running_style` | line / button | `"line"` | How running apps look: line (a short line on the screen side) / button (grey button, line on the inner side) |
| `tasks.indicator` | auto / classic / modern | `"auto"` | Running app indicator: classic (a line under the whole button) / modern (a short pill under the icon) / auto (the style's own) |
| `tasks.running_line_px` | auto (follows the bar's height) or whole number 1 to 20 | `"auto"` | Thickness of the running / active app line in screen px (auto: 4 at height 40, 200 %) |
| `tasks.icon_scale` | JSON object {app id: 0.5 to 1.5} | `{}` | Your own icon size factor per app, e.g. {"google-chrome": 0.875} (wins over the automatic step) |
| `tasks.icon_fill` | JSON list of names (or a,b,c) | `["com.anthropic.Claude"]` | Apps whose icon's transparent margin is cut away so it fills its slot (launcher id or window class) |
| `tasks.progress` | true / false | `true` | Show an app's progress (downloads, renders) on its taskbar button |
| `tasks.progress_look` | dim / strong / bright / plain / edge / ink | `"plain"` | How progress looks: plain (default: full colours, no active tint under it) / dim (the first, dark) / strong (full colours over the tint) / bright / edge (a thick bar at the screen edge) / ink (bright, the button sinks into the bar) |
| `tasks.badges` | true / false | `true` | Show badges on taskbar buttons |
| `tray.icon_size` | whole number 8 to 128 | `16` | Size of the notification area icons |
| `tray.icon_content` | whole number 8 to 32 | `32` | Visible size of a notification area icon's artwork, margins cut away (px of the 32 px slot; 32 = fill it) |
| `start.logo_clock` | true / false | `true` | Show the Clock app's running timer on the Start logo (a ring that empties; all squares lit when time is up) |
| `start.logo_camera` | true / false | `true` | A camera in use shows on the Start logo (the middle row's left and right squares) |
| `start.logo_camera_colour` | #rrggbb | `"#008080"` | Colour of those squares while a camera is in use (#rrggbb) |
| `start.hover_effect` | none / glow | `"none"` | Pointer over Start: none / glow (a soft neon glow behind the logo, fades in and out) |
| `start.glow_colour` | accent, or #rrggbb | `"accent"` | Colour of that glow: accent (the shell's accent colour) or #rrggbb |
| `start.glow_strength` | whole number 0 to 100 | `60` | Strength of the Start hover glow at its centre, 0 to 100 |
| `start.glow_pulse` | true / false | `false` | The Start hover glow breathes slowly while the pointer stays |
| `start.preset_glow` | true / false | `true` | The active performance preset shows as a steady glow behind the Start logo, in the preset's colour |
| `start.logo_effects` | true / false | `true` | Start button effects: per-program patterns (logo-patterns.json), states and glows; off = the plain logo, nothing else |
| `start.logo_privacy` | true / false | `false` | With the Start button effects off: still show a microphone or camera in use on the logo |
| `start.logo_clock_tick` | steady / blink | `"steady"` | Centre of the Start logo while a Clock timer runs: steady (bright) / blink (dims once a second) |
| `start.logo_clock_centre` | #rrggbb | `"#ffd400"` | Colour of the Start logo's centre square while a Clock timer runs (#rrggbb) |
| `start.logo_clock_done` | two colours: JSON ["#rrggbb", "#rrggbb"] or #rrggbb,#rrggbb | `["#ffd400", "#1e6fff"]` | Clock time is up: the two colours that take turns sweeping round the Start logo |
| `start.logo_clock_step` | whole number 40 to 2000 | `100` | Clock time is up: ms per square of the sweep round the Start logo |
| `colors.background` | #rrggbb, or null (the colour of the dark / light look) | `null` | Colour: Bar background (both looks; null = the dark / light look's own) |
| `colors.edge` | #rrggbb, or null (the colour of the dark / light look) | `null` | Colour: The bar's edge line |
| `colors.hover` | #rrggbb, or null (the colour of the dark / light look) | `null` | Colour: Button under the pointer |
| `colors.pressed` | #rrggbb, or null (the colour of the dark / light look) | `null` | Colour: Button pressed |
| `colors.running` | #rrggbb, or null (the colour of the dark / light look) | `null` | Colour: Button of a running app |
| `colors.running_line` | #rrggbb, or null (the colour of the dark / light look) | `null` | Colour: Line under a running app |
| `colors.active` | #rrggbb, or null (the colour of the dark / light look) | `null` | Colour: Button of the active (focused) app |
| `colors.active_line` | #rrggbb, or null (the colour of the dark / light look) | `null` | Colour: Line under the active app |
| `colors.text` | #rrggbb, or null (the colour of the dark / light look) | `null` | Colour: Text on the bar and in its pop-ups (labels, clock) |
| `colors.accent` | #rrggbb, or null (the colour of the dark / light look) | `null` | Colour: Accent colour (Start menu open, selections, ticks) |
| `colors.flyout` | #rrggbb, or null (the colour of the dark / light look) | `null` | Colour: Background of the bar's flyouts and menus |
| `drives.enabled` | true / false | `true` | Safely Remove Hardware and Eject Media icon and AutoPlay for removable drives |
| `drives.autoplay` | ask / open / nothing | `"ask"` | AutoPlay when a removable drive is plugged in: ask / open (its folder in the Explorer) / nothing |
| `drives.automount` | true / false | `true` | Mount a removable drive's volumes when it is plugged in (as the user, through udisks), so its files show and AutoPlay follows |
| `tray.padding` | whole number 0 to 100 | `4` | Space on each side of a notification area icon (worked out from tray.pitch) |
| `tray.pitch` | auto (follows the bar's height) or whole number 16 to 64 | `"auto"` | Spacing of the notification area icons, network and volume: auto (24 px classic, 28 modern) or px |
| `tray.shown` | JSON list of names (or a,b,c), or null | `null` | Notification area icons kept on the bar (null = taken once from the Xfce panel) |
| `tray.order` | JSON list of names (or a,b,c) | `[]` | Order of all known notification area icons |
| `tray.new_icons` | overflow / bar | `"bar"` | Where a new icon goes: overflow / bar |
| `tray.hide_passive` | true / false | `false` | Hide icons that say they are passive |
| `tray.flyout_columns` | whole number 1 to 20 | `3` | Columns of the hidden icons flyout |
| `tray.xembed` | true / false | `true` | Also show old-style (XEmbed) tray icons |
| `tray.show_all` | true / false | `false` | Always show all icons in the notification area |
| `network.icon_size` | whole number 8 to 128 | `24` | Size of the network icon |
| `network.padding` | whole number 0 to 100 | `0` | Space on each side of the network icon |
| `volume.icon_size` | whole number 8 to 128 | `20` | Size of the speaker icon |
| `volume.padding` | whole number 0 to 100 | `2` | Space on each side of the speaker icon |
| `volume.step` | whole number 1 to 50 | `5` | Volume change per wheel notch or key press (%) |
| `volume.max` | whole number 10 to 200 | `100` | Highest volume the slider allows (%) |
| `volume.media_keys` | true / false | `false` | Volume keys work |
| `volume.osd` | true / false | `false` | Show the volume pop-up on changes |
| `volume.osd_ms` | whole number 100 to 60000 | `1500` | How long the volume pop-up stays |
| `volume.device_entries` | true / false | `true` | Speaker menu lists Playback devices and Recording devices |
| `layout.labels` | JSON object, e.g. {"us": "EN"} | `{"us": "EN", "ua": "UA"}` | Names shown for the keyboard layouts |
| `layout.click` | list / next | `"list"` | Click on the input indicator: list / next layout |
| `layout.padding_left` | whole number 0 to 100 | `7` | Space left of the input indicator |
| `layout.padding_right` | whole number 0 to 100 | `7` | Space right of the input indicator |
| `clock.time` | strftime text, e.g. %H:%M | `"%H:%M"` | Time format (strftime) |
| `clock.date` | strftime text, e.g. %H:%M | `"%d.%m.%Y"` | Date format (strftime; empty = time only) |
| `clock.padding` | whole number 0 to 100 | `8` | Space on each side of the clock |
| `clock.week_start` | whole number 0 to 6 | `0` | First day of the week in the calendar (0 = Monday) |
| `clock.refresh_minutes` | whole number 1 to 1440 | `15` | How often calendar events are fetched |
| `clock.seconds` | true / false | `false` | Show seconds in the clock |
| `solarclock.lat` | number -90 to 90, or null (from the time zone) | `null` | Latitude of the solar clock (null = from the time zone) |
| `solarclock.lon` | number -180 to 180, or null (from the time zone) | `null` | Longitude of the solar clock |
| `solarclock.refresh` | whole number 1 to 3600 | `60` | The longest the solar clock waits (s; below 60 counts as 60). It wakes exactly when its countdown's minute changes, so once a minute, and its tooltip's time is made when the tooltip shows (until 2026-11-27 it woke every 10 s) |
| `solarclock.sky_width` | whole number 8 to 400 | `61` | Width of the solar clock's sky |
| `solarclock.sky_height` | whole number 8 to 200 | `32` | Height of the solar clock's sky |
| `solarclock.pad_left` | whole number 0 to 100 | `2` | Space left of the solar clock |
| `solarclock.gap` | whole number 0 to 100 | `6` | Space between the sky and the text |
| `solarclock.pad_right` | whole number 0 to 100 | `4` | Space right of the solar clock |
| `actioncenter.icon_size` | whole number 8 to 128 | `17` | Size of the Action Center icon |
| `actioncenter.padding_left` | whole number 0 to 100 | `15` | Space left of the Action Center icon |
| `actioncenter.padding_right` | whole number 0 to 100 | `15` | Space right of the Action Center icon |
| `peek.width` | whole number 0 to 100 | `6` | Width of the Show desktop button |
| `peek.use_peek` | true / false | `true` | Use Peek to preview the desktop (pointer on Show desktop) |
| `peek.hover_ms` | whole number 0 to 60000 | `500` | Rest the pointer on Show desktop this long to peek |
| `system_icons.clock` | true / false | `true` | Turn system icons on or off: Clock |
| `system_icons.volume` | true / false | `true` | Turn system icons on or off: Volume |
| `system_icons.network` | true / false | `true` | Turn system icons on or off: Network |
| `system_icons.layout` | true / false | `true` | Turn system icons on or off: Input Indicator |
| `system_icons.actioncenter` | true / false | `true` | Turn system icons on or off: Action Center |
| `system_icons.battery` | true / false | `true` | Turn system icons on or off: Battery |
| `battery.show_percent` | true / false | `false` | Show the battery percentage next to its icon (laptops) |
| `power.box_layout` | grid / list | `"grid"` | Shut Down box: grid of big icons or a list |
| `hard_edge` | true / false | `true` | App windows can't be moved or resized behind the taskbar |
| `xfce_panel_compat` | true / false | `true` | Stand in for the Xfce panel for programs that ask for it |

(This table is `nfua-taskbar --keys`; regenerate it after adding a key.)

Menu entries that open the Settings window: "Taskbar settings" (bar right-click) runs
`menu.taskbar_settings` (`win10settings --page taskbar`), "Adjust date/time" (right-click a clock)
runs `menu.datetime_settings` (`win10settings --page dateandtime`). If that program is missing,
"Taskbar settings" opens config.json in the editor as before and "Adjust date/time" is left out.
"Taskbar config file", "Taskbar style (CSS)" and "Notification area icons" (win10tray) stay in the menu.

## How it is put together (for fixing things)

| File | What lives there |
|---|---|
| [settings.py](settings.py) | the list of keys `--get` / `--set` / `--status` know, with their allowed values (checked by the key kinds of `nfua_common.cli`; `items`, `layout.labels`, the clock formats and `tray.shown` by own code) |
| [accent.py](accent.py) | Show accent colour on the taskbar: `palette(accent, light)` (the bar's tint, overlays, lines, hairline by WCAG contrast), `css_rules()` (bar-only `@define-color` names for the generated sheet); no GTK |
| [iconsnap.py](iconsnap.py) | icon sizes at a fractional shell scale: `nearest()` / `snap()` (the nearest real picture size within 15 %), `tray_slot()`; no GTK (`widgets.native_size` asks the icon theme) |
| [look.py](look.py) | dark or light (the shell-wide Windows mode): which look is in force, the style sheets in their order (`Sheets`), the black twin of a glyph picture (`icon`), no colours of its own |
| [remote.py](remote.py) | the front end of every `nfua-taskbar --word`: talks to the running taskbar over the session bus, no GTK |
| [wire.py](wire.py) | where the common library `../nfua-common` (next to this program) is, the bus name, the hooks interface, the log path |
| [taskbar.py](taskbar.py) | start-up, the dock window (position, reserved screen space), loading/reloading config and CSS, bar right-click menu, `--status` |
| [config.py](config.py) | all settings with defaults and comments |
| [style.css](style.css) | the whole look |
| [jump.py](jump.py) | the Recent part of the jump lists: reads `recently-used.xbel` when a list opens (no GTK, nothing watched) |
| [tasks.py](tasks.py) | app buttons: grouping, pins, click rules, drag-reorder, file drops, window list, jump list, pages of buttons + the pager (`_layout`, `relayout`, `show_page`, class `Pager`) |
| [apps.py](apps.py) | which launcher a window belongs to (decides grouping, icon, what Pin stores) |
| [tray.py](tray.py) | tray icons (StatusNotifierItem), **^** flyout, icon drag-and-drop |
| [dbusmenu.py](dbusmenu.py) | tray apps' menus |
| [mixer.py](mixer.py) | the Volume Mixer window: `Audio` (sinks and streams from `pactl -f json`, changes through the process's one shared `pactl subscribe`, pasub.py), `Meter` (peak of a stream / a device read from a `parec` child), `Column`, `Mixer`; all of it runs only while the window is open |
| [battery.py](battery.py) | the battery part: `read()` (level, state, minutes, health, `reliable` = the controller's numbers are believable: `unreliable(folder)`), `describe()` (tooltip), `Battery` (bar part); stand-in folder through `NFUA_TASKBAR_POWER_SUPPLY` (fixture `tests/fixtures/power_supply-unreliable-ec`) |
| [hwkeys.py](hwkeys.py) | hardware keys while a flyout holds the keyboard: `is_hardware()`, `pass_on()` (own handler, or close + XTest replay once the key is up) |
| [lockwatch.py](lockwatch.py) | before a lock: `Watch` (logind PrepareForSleep / Session.Lock, the session signal `io.github.nfuaos.LockScreen.Locking`), `release()` (close flyouts, menus, the Shut Down box; ungrab the default seat when the display has one + sync) |
| [batteryicon.py](batteryicon.py) | the battery tray icon drawn in code (pycairo, no GTK): `step()` (11 fill steps, half up), `warning()` (low / critical on battery), `geometry(px)` (whole-pixel boxes), `render()` / `surface()` (hard pixels, both looks, bolt, warning colours) |
| [batflyout.py](batflyout.py) | the battery flyout: `Profiles` (power mode daemon over D-Bus, `NFUA_TASKBAR_PROFILES_BUS` = a private bus for tests), `Brightness` (the OSD's slider commands, `NFUA_TASKBAR_OSD` = a stand-in), `panel_present()` (/sys/class/backlight under `NFUA_TASKBAR_SYSFS`), `status_line()`, `BatteryFlyout` |
| [net.py](net.py) | the network icon and flyout: `NetState` (parsed `nmcli -t` output), `Network` (bar part, `nmcli monitor` child, `act()` = the only place that changes anything, dry-run with `NFUA_TASKBAR_NET_DRYRUN=<file>`; Airplane mode = `nfua_common.airplane.state()` / `set_mode()` on a worker thread, stand-in /sys with `NFUA_TASKBAR_SYSFS`), `NetFlyout`. Icons: the user's SVGs in `icons/net/` (slots `taskbar.net.*`), rendered with the ink at the exact screen size |
| [items.py](items.py) | Start, volume (icon, slider flyout, pop-up), language switcher + list, script parts, Action Center button, Show Desktop |
| [cal.py](cal.py) | the system clock, its calendar flyout, the calendar-address store (background fetch) and the Google Calendar window; the clock entries of the bar menu (`clock_items`) |
| [drives.py](drives.py) | removable drives: Safely Remove Hardware icon, Eject, automount, AutoPlay (udisks2) |
| [xembed.py](xembed.py) | host for old-style (XEmbed) tray icons: selection owner, holders, pictures, click passing |
| [ics.py](ics.py) | reads iCalendar files: time zones, repeating events, exceptions (no GTK; `tests/test_ics.py`) |
| [solar.py](solar.py) | the solar clock: sun/moon maths, the sky drawing (cairo), the bar part and its flyout |
| [thumbs.py](thumbs.py) | the small live window pictures for the hover previews (X Composite + Render) |
| [edge.py](edge.py) | the hard screen edge: windows never go behind the bar |
| [panelcompat.py](panelcompat.py) | answers old `xfce4-panel …` commands so scripts written for the Xfce panel don't hang |
| [power.py](power.py) | Power User Menu (Win+X / right-click Start) and the Shut Down NFUA OS box; also runs alone when no taskbar is up |
| [widgets.py](widgets.py) | shared pieces: `Cell` (a hover/press box), `Flyout`, `Picture`, icon loading, menus |
| [xutil.py](xutil.py) | the few raw X11 calls (struts, key grabs, layout, Show Desktop) |
| [launch](launch) | start + restart-on-crash + fallback after 3 quick crashes (the Xfce panel on a PC that has it, else restart with a growing pause; the packaged copy: always restart); exit 75 (no X display yet) = bounded wait and retry |
| [install.py](install.py) | install / switch / undo; `--system --destdir DIR` stages the package |
| [packaging/package.toml](packaging/package.toml) | the package's name, Depends / Recommends and its hotkey row (contract K2) |

Things that are good to know:

* Everything is event driven (window manager events through libwnck, D-Bus signals, XKB layout
  events, `pactl subscribe`). Nothing polls except the script parts' own periods.
* Windows are matched to launchers in `apps.AppIndex.match`: the launcher name the window
  announces itself, then `StartupWMClass`, launcher file name, program name. A browser "app"
  window (`--app=…`) gets its own button. A wrong grouping is fixed there (or by adding
  `StartupWMClass=` to the launcher).
* Icons are handed to GTK as an icon + logical size and GTK renders them at the screen scale,
  so a 32 px app icon is the theme's native 64 px file drawn 1:1. Free-form pictures (the sky)
  are drawn with cairo into a PNG and shown by `widgets.Picture` as a CSS background; GTK 3 only
  loads those from files, so each Picture keeps one small file in `$XDG_RUNTIME_DIR/nfua/taskbar`.
* **Fractional shell scale** (Settings' display scale in `~/.config/nfua/shell/scale.json`, read
  through `nfua_common.scale.shell_scale()`): at 125 / 150 / 175 % the sign-in step gives GTK the
  whole scale (1) and bigger fonts, so `config.effective()` multiplies every logical px size of the
  bar by S / floor(S) (`config.fractional_scale`): height, Start, Search, Task View, app buttons,
  tray, clock, Show desktop and the `custom` parts (launcher icon + padding, also when not
  written; script margins). The modern bar (48) is 72 px high at 150 %, 84 at 175 %. When GTK
  still runs at another whole scale (the setting was changed after this sign-in) nothing is
  multiplied until the next sign-in. Whole scales (100 %, 200 %) change nothing. Test:
  `tests/test_scale.py` (the real library, a throwaway scale.json, no display).
* **Sharp icons at 125 / 150 / 175 %** (`iconsnap.py`): the multiplied sizes (an app icon 30 / 36 / 42 px,
  the tray slot 20 / 24 / 28) are mostly sizes no icon theme ships as a PNG, so GTK scaled the nearest
  file with a bilinear filter. At a fractional scale an icon is drawn at the nearest size it really
  exists in (theme folders verified by GTK's own lookup, the launcher's file, a window's own pictures,
  the No Margins PNGs) when that is within 15 %, a tie to the larger one (app 30 -> 32, 36 -> 40 or 32,
  42 -> 40 / 48); an SVG is drawn at the exact size; nothing in reach = the exact size as before. The
  app button keeps its width; the icon never grows past the button / bar less 8 px. The tray slot
  takes 20 / 24 / 32 (`iconsnap.TRAY_LADDER`), its padding gives the difference back so the pitch stays.
  At 100 % and 200 % nothing moves (the golden pictures are unchanged). Tests: `tests/test_iconsnap.py`
  (stand-in icon themes, no display), `tests/scaleicons.py` (a real bar at all five scales, measured
  on the screen; suite `taskbar:looks`).
* **Hard edge** (`edge.py`): xfwm4 itself lets you drag a window under a panel. While a window is
  being moved or its bottom edge resized with the mouse, the taskbar puts an X pointer barrier
  exactly where the pointer would be when the window's bottom reaches the bar, so the pointer (and
  with it the window) stops there; the barrier is removed on release. Anything that ends up behind
  the bar another way is moved up, or shortened if it is taller than the screen. Full-screen
  windows, borderless windows covering the whole screen, and overlays are left alone.
  `"hard_edge": false` turns it off.
* **Pins**: `tasks.pinned` holds launcher ids. A pin whose launcher is not installed at the moment
  is kept in the list (not shown) instead of being dropped. Launchers written for "Pin" on a
  program without one are `~/.local/share/applications/nfua-taskbar-*.desktop` (older ones `win10taskbar-*`, still recognised) (+ icon in
  `~/.local/share/nfua/taskbar/icons/`).
* The taskbar never takes keyboard focus, so "click the active app = minimize" can tell which
  window was in front.
* Pop-ups: the window list is a plain pop-up that follows the pointer; the volume and tray
  flyouts grab the pointer and close on an outside click or Esc (`widgets.Flyout`).
* **Hardware keys while a flyout is open** ([hwkeys.py](hwkeys.py)): a flyout holds the X keyboard,
  so the laptop's keys would end in it. XF86MonBrightnessUp / Down, XF86KbdBrightness* / KbdLightOnOff,
  every XF86Audio* key, XF86RFKill, XF86WLAN, XF86Bluetooth and the touchpad keys are never swallowed: a
  key the taskbar holds itself (`volume.media_keys`) runs its handler at once and the flyout stays open;
  any other one closes the flyout (keyboard and pointer let go, the X server told before going on) and
  the same key is pressed again through XTest once the real key is up, so its normal owner (an Xfce
  shortcut running nfua-osd, nfua-power, a media player) gets it exactly as with no flyout open. A key
  held down reaches the owner with its repeats. Other keys still go to the flyout. GTK menus are not
  covered (they close on any key the menu does not use).
* **Before the screen locks** ([lockwatch.py](lockwatch.py)): the lock screen must grab the keyboard and
  the pointer, so every flyout, every taskbar menu (bar menu, jump lists, tray menus, Win+X) and the
  Shut Down box close and the keyboard and pointer are let go (then flush + sync) when any of these
  arrives: system bus `org.freedesktop.login1.Manager.PrepareForSleep(true)` (path
  `/org/freedesktop/login1`; `false` is ignored); system bus `org.freedesktop.login1.Session.Lock` on
  this session's object (`Manager.GetSession($XDG_SESSION_ID)`, else `GetSessionByPID`; when neither
  answers, any session's Lock counts); session bus signal `io.github.nfuaos.LockScreen.Locking` (any path,
  any sender: one signal a lock screen can send for every shell app); or the hook
  `io.github.nfuaos.Taskbar.Hooks.ReleaseGrabs(s why) -> as` on `/io/github/nfuaos/Taskbar`, which answers
  only after the X server has the grabs back (a lock screen can call it and then grab). The Shut Down box
  started on its own (`--shutdown-dialog` with no taskbar) listens the same way (no hook). Nothing is
  run when the box closes this way. Each closes everything within 1 s (the lock screen's contract,
  nfua-lockscreen README "Signals for other programs": Session.Lock comes for every lock, twice for Win+L);
  a repeated signal finds nothing open and changes nothing; if a flyout ignored both, the locker falls
  back to a forced grab. `--status` > `lock_watch` (logind reached, this session's path, the
  last five releases and why). Live case: a flyout holding the grab during a lid close made xsecurelock
  fail five times and the laptop woke unlocked. `NFUA_TASKBAR_LOGIND_BUS` = another D-Bus address for
  logind (tests).
* The "Notification Area Icons" window (`../win10tray`, start menu or `win10tray`) shows and
  changes the same tray: it talks to the running taskbar over D-Bus (application actions `dump`,
  `tray-set`, `items-set`; its side is `win10tray/tasktray.py`). Tray changes apply without
  rebuilding the bar; switching a system icon (volume, layout, clock, Action Center) on or off
  rewrites `items` and rebuilds it.
* Old XEmbed tray icons (Wine / Proton games, old GTK 2 and Java apps) are hosted by the taskbar
  itself ([xembed.py](xembed.py)); no helper program is needed. The taskbar owns the X selection `_NET_SYSTEM_TRAY_S0`,
  puts each docked window into a holder window whose picture the X server keeps off-screen
  (Composite, **automatic** redirect), reads that picture when the icon repaints (transparency from a black + a white photo,
  since without a compositor these windows have no alpha) and shows it as a normal tray icon:
  hover, drag, hide and order work as for all others. The holder rests at the bottom of the
  window stack behind the bar, so nothing of it shows. A click moves the holder under the
  pointer and sends the button to the icon; only for programs that take real mouse events alone
  (XTest) is the holder raised there, for that one click, and lowered right after. Never a
  *manual* redirect on the holder (a direct child of the root window): xfwm4's compositor (F12)
  redirects all of those manually when it starts, got BadAccess and quit at every respawn
  (2026-11-25, `../notes/desktop-hang-xfwm4-xembed-2026-11-25.md`); test `tests/compositor.py`. `"tray": {"xembed": false}` turns it off;
  `nfua-taskbar --status` → `tray.xembed` lists the docked windows.
* Programs started from the taskbar get the taskbar's environment, so the taskbar itself must be
  started from the session (login does that; `install.py --now` copies the session's
  environment, never the shell's).

## Tests

All on a private hidden X server with its own D-Bus, config, fake launchers, fake tray apps and
a fake `pactl` (a whole stand-in sound server in `<workdir>/pa-state.json`: devices, application streams; test-only commands `pactl fake-add-input …`), a fake `parec` for the level meters, and a fake `nmcli` (`tests/bin/`; the stand-in network is four text files in the work dir). They never touch `:0`, the real config, the real volume or the real network (`hidden.sh` also sets `NFUA_TASKBAR_NET_DRYRUN`, so network actions are only written to `<workdir>/net.log`).

```
tests/all.sh [workdir] [section…]     real clicks, drags and keys against a real taskbar under xfwm4
tests/xfce_session.sh [outdir]        the switch itself in a throwaway Xfce session: install --now,
                                      log out/in, crash fallback, --undo
tests/idle.sh [workdir] [seconds]     idle cost as a test (tests/wakes.py): nothing repeats, the main
                                      thread sleeps; 2 checks, about 30 s
tests/all.sh [workdir] compositor     tests/compositor.py on a screen whose xfwm4 can composite
                                      (TB_COMPOSITOR=1 hidden.sh): XEmbed icons docked while the
                                      compositor goes off / on / off (same xfwm4, _NET_WM_CM_S0
                                      comes and goes, pictures and clicks still work) and
                                      geometry.json at 150 %; also run with "golden"; ~15 s
tests/hidden.sh DIR python3 tests/test_grabs.py
                                      a real taskbar against hardware keys (stand-in key owner
                                      tests/keyowner.py) and the lock screen (stand-in logind
                                      tests/fakelogind.py on a private bus, the session signal, the
                                      ReleaseGrabs hook, tests/grabprobe.py = the lock's own grab), and
                                      the Shut Down box on its own (in all.sh, ~30 s)
python3 tests/test_battery_icon.py    the battery icon pixel by pixel (steps, hard pixels at 1 / 1.25 / 1.5 / 1.75 / 2x,
                                      outline, nub, fill per step, bolt, amber / red, dark + light) and this
                                      machine's real power_supply folder (read only: no battery = no part)
python3 tests/test_battery.py         the battery reader on stand-in power_supply folders and the
                                      unreliable-controller fixture, the flyout's texts, the backlight
                                      gate, and this machine's own read-only state (no display; part
                                      of all.sh's file checks)
tests/hidden.sh DIR python3 tests/test_battery_flyout.py
                                      the battery flyout on the hidden screen: real clicks, a stand-in
                                      power mode daemon (tests/fakeprofiles.py, both bus names) on a
                                      private dbus-daemon at NFUA_TASKBAR_PROFILES_BUS, a stand-in OSD
                                      (tests/fakeosd.py, NFUA_TASKBAR_OSD), a stand-in /sys
                                      (NFUA_TASKBAR_SYSFS); run by all.sh with no section named
python3 tests/test_airplane.py        Airplane mode through nfua_common.airplane: state, on / off, the
                                      flyout's action on a worker thread, its warning kept (stand-in
                                      /sys, rfkill and nmcli, throwaway HOME; no display)
python3 tests/test_ui_words.py        UI text (labels, help, menus, --keys, error texts) names no
                                      other vendor's product or font; the technical values that stay
                                      are listed in the file with their reason (no display)
python3 tests/test_scale.py           fractional shell scale against the real library (no display;
                                      part of all.sh's file checks)
python3 tests/test_iconsnap.py        icon sizes at 1 / 1.25 / 1.5 / 1.75 / 2: the rule, the tray slot in
                                      config.effective() (pitch kept, 100 / 200 % untouched), native_size()
                                      on stand-in icon themes with only some PNG sizes (no display)
python3 tests/test_accent.py          the accent bar's colours: WCAG contrast of text, the active /
                                      running lines and the hairline over 24 accents (very dark .. very
                                      light) in both looks; only bar-only colour names renamed (no display)
python3 tests/test_lockwatch_seat.py  lockwatch.release() on a display without a default seat (stand-in
                                      display, no X server)
python3 tests/test_config_guards.py   no display: the Start commands name no display (old "env DISPLAY=:0.0"
                                      values migrated), "battery" is a known part and changes nothing on a
                                      machine without one (this machine's real power_supply, read only, and
                                      stand-ins), move / resize Esc and a plain click on the handle (stand-in
                                      bar), 0 monitors mid hot-plug (stand-in display)
tests/all.sh [workdir] guards         tests/test_bar_guards.py (also with "golden", the suite
                                      taskbar:golden): a real taskbar on the hidden screen with stand-in
                                      udisks / Explorer / nmcli: calendar and network flyouts stay on the
                                      bar and fit the screen (40 networks scroll), a menu over a flyout gives
                                      its grab back (tests/grabprobe.py), no --letters without a removable
                                      drive, resize Esc, RandR output off / on; then in process: geometry
                                      with an unmapped pager / ^, the Action Center proxy let go, the glow
                                      timer and logo rules on reload / shutdown, mixer and volume pop-up
                                      with no monitor; ~40 s
tests/all.sh [workdir] scaleicons     tests/scaleicons.py (also with "looks"): a real bar at 100 .. 200 %
                                      with stand-in icons, each app / tray icon measured on the screen
                                      (size and source file), and the accent bar (classic / modern, dark /
                                      light, three accents) measured pixel by pixel; ~1 min
tests/hidden.sh DIR python3 tests/test_display_wait.py
                                      the start without an X display: taskbar.py on DISPLAY=:987 exits 75
                                      with its line (no abort, no core), the launcher's bounded retry on 75
                                      (stand-in python, xset, panel), a normal start on the harness display;
                                      run by all.sh with no section named
python3 tests/test_system_stage.py    the package's staged install, its package.toml and the user
                                      install unchanged (see *Packaging*; no display)
python3 tests/test_crash_fallback.py  the launcher after 3 quick crashes: the panel where one is
                                      installed (this PC), else and in the packaged copy restarts with
                                      a growing pause and one notification (stand-ins only)
tests/stress.sh [workdir] [rounds]    stress, leak and hostile-input test (tests/stress.py): a warm-up
                                      round (not measured: one-time lazy setup) + 3 rounds, about 7
                                      minutes; 78 checks
```

Sections of `all.sh`: `basics tasks solar calendar pin keys reorder menu attention tray xembed volume mixer network layout dnd
crowd fullscreen edge settings power reload taskview options edges unlocked win11 progress lifecycle theme golden` (`taskview` = the Task View button with a stand-in
win10alttab, never the real one; `options` = the Windows 10 taskbar options with stand-ins and fake windows; `edges` = the bar on every edge (place, work area, geometry file, pop-ups, hard edge); `unlocked` = moving / resizing the unlocked bar and auto-hide; `win11` = the Windows 11 look (centred group, pills, edges, accent); `progress` = an app's progress on its button (stand-in LauncherEntry signals and XApp properties); `golden` =
`tests/golden.py`, the default bar compared pixel for pixel with `tests/golden/bar-dark.png` / `bar-light.png`,
taken from the commit before the options work (clock blanked); it runs after the others, also when no
section is named; `settings` drives the tray through the Notification Area
Icons window's back end; `power` = Power User Menu and Shut Down NFUA OS box). **No test can power off, restart
or log out**: `hidden.sh` sets `NFUA_TASKBAR_POWER_DRYRUN=<workdir>/power.log` (power actions are only written
there, never run) plus `REBOOT_TO_DRYRUN=1` and `SHUTDOWN_DRYRUN=1`, and the test config's power commands are
harmless `touch` lines. `tests/wmdelete.py XID` asks a window to close the way Alt+F4 does. Since 2026-11-15 `tests/hidden.sh` runs on the shared harness of `nfua_common` (`nfua_hidden`) with a throwaway HOME (`<workdir>/home`: a copy of `~/.config/xfce4` + `gtk-3.0` without the keyboard shortcuts; the real icons and themes are only readable), and `tests/xfce_session.sh` runs on it too (it closes the old panel's "Plugin loading failure" boxes: the real panel config still names the removed genmon plug-in, and with such a box open the old panel does not act on `--quit`), and every key press in `drive.py` / `stress.py` goes through `nfua_common.testing.keys` (never `xdotool key` / `type`; xdotool is used for the mouse only). `tests/hidden.sh <dir> <command>` gives the same private screen for trying things by
hand (`tests/shot.py out.png` takes a picture of it). Section `crowd` opens about 100 windows (`tests/fakewins.py`: many windows in one process) and checks that every button is shown on exactly one page, inside the row, and can be reached.

## Idle cost (no work while nothing happens)

The bar's main thread must sleep while nothing is touched: at most 1 wake-up a second, in practice
about 1 a minute (the clock). `tests/hidden.sh <dir> python3 tests/wakes.py [seconds]` starts the
bar on the private display with every GLib timer / idle / fd watch counted by the line that made it,
adds six windows and an old-style tray icon, and prints the wake-ups of the main thread and the calls
per source into `<dir>/taskbar.log` (exit 1 above 1 a second). Rules kept by the code: no repeating
timer unless something is open or animating; the bar's own X connection is read from its socket plus
a main-loop source that only looks at Xlib's queue (no timer); old-style (XEmbed) tray icons are
repainted on XDamage notices (a 1 s look only without that extension, and only while an icon is
docked); a repaint the bar caused itself (the black / white photos that find an icon's transparent
parts clear the icon window once each) is not taken for news, so an icon that never paints the same
twice is not looked at again and again (until 2026-11-27: a 1 Hz look-clear loop; test
`tests/test_xembed_quiet.py` with the stand-in `tests/restlessicon.py`); volume, the microphone rule
and the mixer share ONE `pactl subscribe` (pasub.py), network uses `nmcli monitor`; `pw-dump
--monitor` runs only while a camera device node exists; XApp progress (two window properties) is read
from the PropertyNotify events GDK's connection gets anyway (libwnck selects them on every window),
the bar's own connection selects nothing on other programs' windows (it used to, and woke for every
title / user-time / state change of every window). The solar clock wakes once a minute, exactly when
its countdown's minute changes (its tooltip's time is made when the tooltip shows; until 2026-11-27 a
10 s refresh, about 10 X round trips each). `tests/idle.sh` checks all of it (also a busy pass while a
window's title changes 5 times a second). The start menu's
state file is watched as that one file (`items.OneFileWatch`, inotify on the file, set again when
the menu replaces it), so while it is there other programs' temp files in `/run/user/1000` wake
nothing. A missing file is never made (H-29): until the menu (or Alt+Tab, for the Task View file)
writes it at its start, the folder is watched for files being created or moved in.

`tests/wakes.py busy` (or `busy=title,files,names`) adds what other programs do while nothing is
touched (`tests/fakebusy.py`: a window title changing 5 times a second, temp files in the runtime
folder, a D-Bus name coming and going) and also lists every entry into the taskbar's own code and
the helper threads. Temp files and D-Bus names cost nothing. A title change of another window costs
the main thread about 5 context switches that the taskbar cannot avoid: libwnck itself asks the X
server for the window's four name properties (four blocking `GetProperty` questions); the taskbar's
own handler for it does nothing unless that window's hover list is open.

## Stress test and limits

`tests/hidden.sh <dir> python3 tests/stress.py [rounds] [section…]` (private display, about 1 min per
round, plus round 0: an unmeasured warm-up with the same actions, so one-time lazy setup such as
gdk-pixbuf's SVG loader thread happens before the baseline; each round's health is read once it has
at rest: sampled once a second, the first reading as flat as the first measured round's, else the
lowest within 46 s (gdk-pixbuf's glycin image loaders stay 30.5 s after a decode, measured, x 1.5);
a leak never comes to rest, so it still fails; sections `windows reload tray flyouts fuzz hostile dbus mishaps`). Each round opens and kills
18 windows, reloads 12 times, starts and kills 14 tray programs, opens every flyout, sends 350
random clicks / drags / keys, runs `tests/hostile.py` (a tray program with wrong D-Bus types, absurd
icon sizes, a 60-level menu, 300 registrations, signal floods), calls the D-Bus actions with junk,
kills programs in the middle of a drag, and measures speed. It then checks: still the same process,
nothing stuck open, memory / open files / threads / child processes flat (memory from round 2 on; open
files, threads and children across all measured rounds), the main
loop never frozen for 0.25 s, no file written outside its folders.

`nfua-taskbar --status` → `health` shows memory, open files, threads and child processes; with
`NFUA_TASKBAR_STALL=1` also the longest main-loop stall and where it was.

Limits on what other programs can do to the taskbar: 64 tray icons (8 per program), 300 remembered
icon names, tray menus of at most 2 MB / 1500 entries / 6 levels, script parts get 64 KB of output
and twice their period, calendars 32 MB and 90 s, a repeat rule that needs more than 30 ms is left
out, the log starts a new file at 1 MB and writes at most 300 lines a minute. The status file of the
D-Bus action `dump` (used by the Notification Area Icons window; `--status` itself writes no file)
is only ever created new inside a private temp folder of the caller; a launcher named by
a window or over D-Bus must be in a normal applications folder or on the Desktop.

## Packaging (NFUA OS)

`python3 install.py --system --destdir DIR` writes the package's files under DIR and nothing else
(no home folder, no xfconf, no running program; contract K1 of `nfua_common.installer.Stage`):

| Staged path | What |
|---|---|
| `/usr/lib/nfua/nfua-taskbar/` | the program: every file of the repository except `tests/`, `shots/`, `design/`, `backup/`, `packaging/`, `*.md`, the icon-making tools `tools_make_*.py` and this `install.py`; `launch` with `FALLBACK_DEFAULT=restart` (every other byte as in the repository) |
| `/usr/bin/nfua-taskbar` | `exec /usr/lib/nfua/nfua-taskbar/launch "$@"` |
| `/usr/share/applications/nfua-taskbar-mixer.desktop` | the hidden "Volume Mixer" launcher (`nfua-taskbar --mixer`, `X-NFUA-Search=true` for Search) |
| `/etc/xdg/xdg-nfua/autostart/nfua-taskbar.desktop` | the NFUA session's login start (`Exec=nfua-taskbar`, `OnlyShowIn=XFCE;`) |

What the user install does besides these files is not the package's: the session's start list without
`xfce4-panel` is nfua-session's default, the settings folder is made by the taskbar at its first start,
the old-name moves and this PC's power icons from git history are migration steps of this PC only.
`packaging/package.toml` (K2): package `nfua-taskbar`, architecture `all`, Depends from the imports and
commands (GTK 3, Wnck, Xfconf, Pango, GdkPixbuf typelibs, pycairo, the X libraries read through
ctypes, `x11-xserver-utils` for the launcher's `xset`), Recommends the programs it starts, one hotkey
row `<Super>x` = `nfua-taskbar --winx` (the Power User Menu). Tests: `tests/test_system_stage.py`
(the staged tree through `nfua_common.testing.stage`, the K2 check, and this PC's user install,
`--status` and `--undo` compared with the commit before the packaging work in a throwaway HOME with a
stand-in `xfconf-query`) and `tests/test_crash_fallback.py` (the launcher's crash rule on stand-ins);
both in `tests/all.sh` with no section named.

## Undo

```
python3 <repo>/install.py --undo
```

stops the taskbar, starts `xfce4-panel` again, puts it back into the login start list and
switches the old volume pop-up program back on. The
Xfce panel's settings, the docklike plugin and its patch were never touched, so the old panel
comes back exactly as it was.
