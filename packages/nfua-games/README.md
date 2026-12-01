# nfua-games: Game Library (NFUA OS)

One launcher for every game on the PC: the Steam library (read only) and the games outside Steam
(the Games folder, game menu entries / desktop shortcuts, games added here). Per game it shows the
cover, play time, last played, size, Steam's launch options, the Proton build and the prefix, and
it keeps the game's own choices: Game Mode on / off and its CPU split, a frame cap, the
Performance overlay layout and a Performance Presets preset, all applied through those programs'
own command lines. Esports look: carbon panels, chamfered tiles, gold Play, the shell's accent
for selection. Brief: `<apps>/notes/briefs/nfua-games.md`.

## Use

    nfua-games                          the window (a second start brings it up)
    nfua-games --game GAME              the window at one game
    nfua-games --list [--json]          every game (read only)
    nfua-games --show GAME | --plan GAME
    nfua-games --play GAME [--yes]      start with the game's choices; waits in the background to put
                                        things back when the game quits (--yes: no "Start GAME?")
    nfua-games --tool GAME folder|prefix|winecfg|logs [--plan]
    nfua-games --profile GAME [FIELD=VALUE ...]   (--profile-fields lists them)
    nfua-games --launch-option          Steam's launch option for the per-game choices
    nfua-games --run [--game ID] [--] COMMAND...  (Steam: `nfua-games --run %command%`)
    nfua-games --recover                replay leftover restore steps from crashed sessions
    nfua-games --status | --get KEY | --set KEY=VALUE | --keys

GAME = the id (`steam:570`, `local:<folder>`, `desktop:<name>`, `shortcut:<id>`), a Steam app id
or the name. Window keys: arrows / Home / End / Page keys move, Enter plays, Menu key or right
click = the game's menu, Ctrl+F search, F5 read again, Esc clears the search.

Window settings (`--get / --set`): `theme` follow / light / dark, `tile_size` small / medium /
large, `sort` recent / name / playtime, `start_view`, `confirm_play`.

`confirm_play` (Settings: Ask before starting a game, off by default) asks "Start <game>?" (Play is
the default button, Cancel starts nothing) before every start: Play / Enter / double click / the
menu in the window, and `nfua-games --play GAME` (the desktop and menu shortcuts, the install
window's Play) shows the same question on its own; with no screen to ask on it refuses (exit 1),
`--play GAME --yes` starts without asking. Cancel exits 1.

The view comes back as it was left (user, 2026-11-20): the filter on top (`show`), the list on the
left (`start_view`; Hidden is not kept), the sort box (`sort`), tiles or list (`layout`,
`tile_size`) and the list's column sort (`list_sort`, `list_sort_desc`), saved as they change and
read before the first fill. The search text is not kept. When the kept filter would show no game at
a start (Not installed with every game installed, Running now ...), All is shown instead, without a
note and without changing the kept choice.

## Adding a game from a setup file

    nfua-games --inspect FILE           what the file is (read only)
    nfua-games --setup FILE --dry-run [--mode install|add|run-once] [--name NAME] [--dir FOLDER]
               [--tool PROTON] [--sandbox on|off] [--network on|off] [--interactive]
               [--no-desktop] [--no-menu]
    nfua-games --install FILE ...       the same, for an existing .exe / .msi
    nfua-games --setup FILE [--exe PROGRAM] [--no-write] [--progress]   run the steps
    nfua-games --finish FOLDER [--exe PROGRAM] [--no-desktop] [--no-menu]
    nfua-games --uninstall GAME --dry-run | --yes    a game of the Games folder to the trash

The file reader (`nfua_games/pe.py`, standard library only) reads the program header (32 / 64
bit), the version info (product, maker, version), the icons and the kind of setup:
Inno Setup, GOG (Inno with GOG's version info or file name), Nullsoft, WiX bundle, InstallShield,
self-extracting archive (the archiver's own version info is dropped), a setup by its name, or a
plain program; MSI packages give their product and maker from the summary information. Only the
headers, the resource section and the start of the appended data are read.

The plan (`nfua_games/setup/plan.py`) has every choice of the install page and the steps:
make `~/Games/<Name>/`, prepare `prefix/` (`proton run wineboot -u`, `STEAM_COMPAT_DATA_PATH`),
run the setup quietly into `game/` where the kind allows it (Inno / GOG: `/VERYSILENT
/SUPPRESSMSGBOXES /NORESTART /SP- /NOICONS /DIR= /LOG=`, Nullsoft: `/S /D=`, MSI: `msiexec /i
/qb TARGETDIR=`; other kinds open their own window), pick the game's program, write
`launch.sh` + `icon.png` + the library entry, shortcuts. An unpacked program is added where it
is (mode add); run once uses a temporary prefix under `~/.cache/nfua/games/run-once/` that is
removed afterwards. Compatibility tool: the newest GE-Proton, else Steam's Proton (Experimental
last). Sandbox ticked by default when the file comes from the Downloads folder, qBittorrent's
save folders, a torrent folder or sits next to crack files; only `prefix/` and `game/` are
writable in it. A Claude session only gets the plan.

The sandbox (`setup/sandbox.py`, bwrap without root): everything read only, the home folder
behind an empty one (the tool, Steam's folder, the overlay's settings and the fonts shown read
only), its own `/dev` with only `/dev/dri`, the vendor GPU driver nodes (`/dev/nvidia*`),
`/dev/ntsync` and `/dev/input` (controllers; the nodes the user may open) plus a private empty `/dev/shm`; an empty `/run`
with only `/run/udev` (read only), an empty runtime folder holding the sound socket
(`pulse/native`) and, with network, the resolver file; the display's socket folder and cookie;
own process and IPC namespaces, its own session, no network unless allowed. Not reachable: the
session and system bus, the keyring, ssh / gpg agents, the shell apps' sockets, the host's shared
memory, raw HID devices, sound cards, other processes. What a game gives up: raw HID controller
extras (gyro, lights, adaptive triggers: pads still work as plain game pads), D-Bus extras
(screen-saver inhibit through D-Bus, media keys), X shared memory (Wine falls back to plain X
drawing for 2D windows). Still reachable (an X client always can): the display itself, so a
sandboxed program can read keys sent to its X server and send input; and Steam's folder
(Proton maps it as a drive). The display's cookie and the runtime folder are found at every
start in `launch.sh` (a new sign-in changes them), as is the folder of the tool really used.

Running (`setup/job.py`): every program's lines go to `install.log`, `--progress` prints one
JSON line per event (step n of m, log lines, candidates, done / failed / cancelled) for the
install window. SIGTERM / SIGINT = Cancel: the running program's whole process group is stopped
and the job's own folder is removed (only a fresh folder under the Games folder or the run-once
cache that holds the job's record, checked before every removal); a failed setup is undone the
same way. `.nfua-install.json` in the folder records the job; the library leaves a folder out
while its record is not "done".

Finding the program (`setup/pick.py`): the .exe files new since the setup started, in `game/`
and in drive C (its system folder left out); uninstallers, redistributables, crash reporters,
updaters, prerequisites and helper programs are left out; ranked by name match, window program,
icon, size, Unity's `<Name>_Data` / Unreal's `-Shipping` signs, depth; launchers, config tools,
editors and servers rank lower. `--no-write` stops here (the window shows the choices), `--finish`
writes the chosen one.

Writing (`setup/write.py`): `launch.sh` names the chosen tool (falls back to the newest GE-Proton,
then Steam's Proton, when it was removed), the prefix and the program (relative to the folder
when inside it), keeps variables set before it (the library's per-game choices), MangoHud loaded
hidden; sandboxed games start through bwrap on the same line. Every name taken from the game's
files is quoted for the shell (`GAME_EXE="$DIR"/'<path>'`, Steam's folder the same way), so a
file name made by an untrusted setup never runs as a command before the sandbox starts; DLL
names in the override must be plain words (`A-Z a-z 0-9 . _ -`). A sandboxed game while bwrap is
not installed gets no launcher at all: finishing the setup stops with "the sandbox needs bwrap,
which is not installed" and adding / removing a widescreen fix refuses before any file changes
(never an unsandboxed launcher). `icon.png` from the program's own
icon. Shortcuts `nfua-game-<name>.desktop` on the desktop and in the menu (Games) start
`nfua-games --play local:<name>`, so the per-game choices apply there too.

Removing (`setup/uninstall.py`, `--uninstall GAME --yes` after the user confirmed): the game's
folder in the Games folder, its shortcuts and an old `~/Games/<Name>.sh` go to the trash (`gio
trash`, recoverable). Games outside the Games folder are refused; for a program added where it
was unpacked only its `~/Games/<Name>` folder goes, its own files stay.

Ways in: a **double-click** on a setup file or program (`nfua-games FILE`, the menu entry's `%f`),
the **right-click menu** "Install with Game Library" / "Run once with Game Library"
(`nfua-games --open FILE --mode install|run-once`, the service menu file written by install.py),
and the library's **Add a game...** button (a setup file or program, or an unpacked game folder).
A double-click first asks **what to do**: Install as a game (Add as a game for a plain program) /
Run once / Cancel, with "Always do this for this file" (kept per file: its path, size and change
time, in `~/.config/nfua/games/choices.json`; Settings > "Forget what to do with files" clears them).
The are-you-sure page is never skipped. A Claude session never opens the window (`--open` refuses;
`--setup FILE --dry-run` plans).

File types: install.py lists `application/x-msdownload`, `application/vnd.microsoft.portable-executable`,
`application/x-ms-dos-executable`, `application/x-ms-ne-executable` and `application/x-msi` in the menu
entry and the right-click file
(the file manager matches the latter by these exact names). When nothing else on the PC opens
.exe files, GLib then takes the Game Library as their program by itself, so a double-click opens
its question; `install.py --no-file-types` leaves the types and the right-click menu out.

The window (`nfua_games/ui/installer.py`):
- **Are you sure** (warning style): file, folder, size, publisher named inside the file (said to
  be unverified) or **Unknown publisher** in yellow, version, type, where it came from (red for a
  torrent / unknown source; the sandbox is then ticked). No is the default, Enter and Esc = No.
- **Ask for my password** (setting `ask_password`, on by default; Off in **Settings...**): Yes
  goes through polkit's own password window (`pkcheck --allow-user-interaction`, action
  `io.github.nfuaos.games.install`, `data/io.github.nfuaos.games.policy`, auth_admin_keep;
  nothing runs as root). Until the user installed that file (a root part, Desktop launcher
  "Install the Game Library password check") only the confirmation is asked and both the page and
  Settings say so. Closed / wrong password: nothing happens. On this PC the file says
  `auth_admin_keep` (the user is an admin, so it is their own password). For the public NFUA OS
  build, `auth_self_keep` is the right default (it confirms the player without needing admin rights).
- **Form**: name (the folder follows it), folder, compatibility tool, sandbox (+ network), quiet
  setup (where the kind has one), Desktop / menu shortcuts.
- **Progress**: step n of m, the last line, details; Cancel (and Esc / closing the window) stops
  the setup and removes what it made. The steps run as `nfua-games --setup ... --progress` (a
  child process).
- **Which program starts the game**: the candidates with their icons, Other program..., Finish;
  Cancel here removes the installed files.
- **Done**: ready (Play / Show in the library / Close), or cancelled / did not finish (with the
  programs' lines) / run once closed.
Run once (`--mode run-once`) skips the form. Games of the Games folder get **Uninstall...** in the
panel and the menu (a confirmation with what goes to the trash, No default). The library watches
the Games folder: a game added or removed there shows at once.

**Widescreen / 4K fix** (`setup/fixes.py`, the card on the done page; `nfua-games --fix GAME
--look | --add TAG | --remove`): nothing is read from the internet until the user presses "Look
for a fix": then ThirteenAG's WidescreenFixesPack release list on GitHub (cached a few hours) is
matched against the game's name and program ("Max Payne 2" is never given Max Payne 3's fix).
"Download and add" fetches the chosen zip only when GitHub publishes its sha256, checks it,
refuses archives with paths leaving the folder or links, backs up every file it replaces
(`<game>/.nfua-fix-backup/<time>/`), unpacks next to the game's program (one folder around
everything is taken off) and puts the loader DLL (dinput8, d3d9, d3d8 ...) into launch.sh as
`WINEDLLOVERRIDES=<dll>=n,b` (a value set before it still wins). "Remove the widescreen fix" in
the game's menu (or `--fix GAME --remove`) puts the game's own files back. PCGamingWiki is only a
link to its search page. The library lists the fix files of the program's folder. Tests use a
stand-in release list on 127.0.0.1 (`tests/standin_fixes.py`, `tests/test_fixes.py`).

Look sheet: `QT_QPA_PLATFORM=offscreen python3 tools/installer_sheet.py` composes the install
window's pictures (made by the install-window tests) into `<apps>/notes/shots/nfua-games/
installer-look-sheet-dark.png` / `-light.png`.

Tests: `tests/test_setup.py` (reader, names, plans), `tests/gui_install_test.py` (the window,
dark + light, stand-in polkit, never a real password prompt) and `tests/test_install.py` (the steps on a
stand-in compatibility tool that acts out fake Inno / Nullsoft / MSI / own-window setups,
stand-in bwrap and gio; Cancel with a child process; never a real setup or the real Games folder);
`tests/test_sandbox.py` (the sandbox's bwrap words, launch.sh finding the cookie and sound socket
at each start, one run of the real unprivileged bwrap with a probe in place of the tool: no
session bus, keyring, shell sockets or host /dev/shm inside; the sound socket and display answer).

## List view and "What to play?"

**List view** (the view box on top: Large / Medium / Small tiles / List; remembered, setting
`layout` tiles | list): dense rows for big libraries, one table model in a tree view (no widget per
row, one row height), columns Name (small icon) / Source (Steam, Steam (added), Games folder, Menu
entry, Added here) / Status (Installed, Not installed, Running, Installing, Drive not connected) /
Size / Last played / Play time. A header click sorts (kept while the list is refilled; the sort box
above takes over again when changed); typing a name jumps to it; Enter / double click play, the
Menu key / right click open the game's menu; the filter buttons, search and views work the same.
Icons are decoded off the GUI thread only for the rows drawn. Measured with 3000 synthetic games
(tests/gui_big_test.py, both looks, 4K at 200 %): filling the list ~35 ms, a full repaint ~8 ms,
scrolling ~9 ms a page, sorting ~5 ms, search ~60 ms, switching views ~45 ms.

**What to play?** (button on top; `nfua-games --pick [N] [--installed] [--seed S]`, `nfua_games/picks.py`):
a card above the games with as many picks as fit side by side (3 at the usual width, up to 5),
drawn from the games shown now (filter and search respected). "Also games that are not installed"
is ticked by default (user, 2026-11-20; setting `pick_not_installed`, the user's change is kept);
then the first pick is an installed game when there is one (an owned list is often mostly games
that are not installed: one pick can always be played right now), the others come from all.
`--pick` includes them too; `--installed` = installed only; `--all` is still accepted (no change). Never: hidden, running, unreachable, played in the last 3 days,
or "Not this one" (left out for a month; ~/.config/nfua/games/picks.json). More often: never played,
started and left; seldom: played to death (100 h or the library's top tenth); not installed a bit
less. Each pick says why ("Never played", "Started (1.5 h), left 10 months ago" ...). Play (Install
for a Steam game not installed), Not this one (replaced, the others stay), Shuffle again (all new),
a click on a cover chooses that game below, Close. Tests seed the draw ($NFUA_GAMES_PICK_SEED).
Look sheet: `QT_QPA_PLATFORM=offscreen python3 tools/installer_sheet.py --views`.

## Window places

The main window, the install window, Settings and Connect your Steam library reopen where the user
left them (place, size, maximized; `nfua_common.qt.winstate.remember`, `ui/places.py`), in
`~/.config/nfua/games/windows.json` (keys main / installer / settings / connect). A first open is
centred under the pointer at the default size; a saved place off every screen comes back inside the
work area. Questions and confirmations (Uninstall) stay centred and are not remembered.

Small screens (1366x768 at 100 %): the search box is 320 px when there is room and gives way down to
160 px, so the main window's minimum (about 1212 px wide) fits; every dialog fits too; a long game
name in a dialog's warning band is cut with "…" (the whole name is its tooltip). Dialog labels show
game and file names as plain text. The widescreen-fix card says "the community widescreen fixes
list" and "Game wiki page" (no project or site names in the window).

## Where games come from (all read only)

| source | files read |
|---|---|
| Steam | `steamapps/libraryfolders.vdf`, `appmanifest_*.acf` of every library, `config/config.vdf` (CompatToolMapping only), `config/loginusers.vdf` (which account), `userdata/<account>/config/localconfig.vdf` (Playtime, Playtime2wks, LastPlayed, LaunchOptions only; the rest is dropped at once and never logged), `userdata/<account>/config/shortcuts.vdf` (non-Steam games), `userdata/<account>/config/grid/` (the user's own pictures), `appcache/librarycache/` (covers, hero, logo, icon), `compatibilitytools.d/*/compatibilitytool.vdf`, `compatdata/<id>/config_info` (Proton last used) |
| Games folder | `~/Games/<Name>/` with `prefix/` or `pfx/` (Proton's `pfx/` inside), a launcher `~/Games/<Name>.sh` or `<Name>/launch.sh`, `cover.png` / `hero.png` / `icon.png`; widescreen fixes (`.asi`, `*WidescreenFix*`) are listed |
| Menu entries | `~/.local/share/applications` and the desktop folder: `Categories=Game` without Utility / System / Network ...; entries of the shell's own programs are left out; an entry that starts a Steam game (`rungameid`, `-applaunch`, `steam_app_<id>`) is attached to that game |
| Added here | `~/.config/nfua/games/games.json` (the only list of games this program writes) |

Steam's files are only read, with one opt-in exception (next section). The engine tests compare
every file of the stand-in Steam tree before and after (size, time, sha256).

## Steam games set up for you (automatic, opt-in once)

Steam starts its own games, so the per-game settings (overlay on Alt+R, Game Mode, frame cap) reach a
Steam game only through its launch option. Nobody has to type it:

- **First start**: a card "Set up your Steam games" explains it in plain words: **Set up all games**
  / **Not now** (then "Set up Steam games" stays at the bottom left).
- After "Set up all games" every Steam game is kept set up, new ones too: written at once (Steam is
  closed for a moment with its own `steam -shutdown` and opened again quietly; a running Steam game
  keeps Steam open, then it is done right after Steam closes), and from then on by the sign-in
  watcher (the user unit `nfua-games-watch`, "Game Library (Steam watcher)", started by `nfua-games --steam-watch --start` at sign-in and by the window; a fixed name, old numbered units stopped) whenever Steam is closed: it waits on Steam's process with a
  pidfd and on Steam's start through `steam.pid` (inotify), no polling, and ends by itself when
  the setup is off.
- Per game: **"Use Game Library settings for this game"** (off = the game's own Steam settings back
  exactly). Status in words: "Steam: set up ✓ · your own options kept" / "not set up" / "set up as
  soon as Steam closes". The text itself only under **Advanced**.
- **Undo Steam setup** (bottom left) puts every game back exactly.
- What is written: `<bin>/nfua-games --run … %command%` into the game's `LaunchOptions` in
  `userdata/<id>/config/localconfig.vdf` of every Steam account found, chained with what is there
  (`NAME=value` in front, other wrappers after `--run --`, arguments kept), never twice. A line the
  user put in by hand is left alone, unless the game is switched off here (then only the Game
  Library's part is taken out).
- Exact: only the launch-option text changes (`vdfedit`: every other byte kept; a key or block the
  Game Library added is removed again). Backups in `~/.local/state/nfua/games/steam-backups/`
  (`<id>-localconfig.original.vdf` = before the first write, never overwritten, + the 5 newest),
  each game's old text in `steam-launch-options.json`, the watcher's log `steam-watch.log`.
- Command line: `--steam-options [--plan]` (read only, also in a Claude session: before / after per
  account and game), `--apply [--close-steam | --when-closed]`, `--all on|off`, `--undo GAME|all`,
  `--steam-watch [--status | --stop]` (JSON status: running, pid, enabled, log; --stop = SIGTERM
  to its own pid; it also ends by itself when the setup is off). Settings keys `steam_options_all`, `steam_setup_asked`; per-game field `steam_option`.

### A game installed while Steam runs (user report 2026-11-20: "no mangohud" in DOOM II)

Steam rewrites its settings file when it exits, so nothing is written while it runs. A Steam game
that is installed (or newly known) while Steam runs therefore waits: every read of the libraries
works out the installed Steam games the setup wants whose line is missing ("pending"), makes sure
the watcher runs (one at a time; it waits on Steam's exit with a pidfd and writes right after)
and wakes it. The game's page shows "The performance overlay and per-game settings apply after
Steam is closed once" with **Close Steam and apply** (Steam's own -shutdown, never while a Steam
game runs, Steam opened again afterwards); Play is never blocked and says the same once; a game
Steam has just installed gets one note. The sign-in watcher does the same when the window is
closed.

## Owned games that are not installed

The filter at the top: **Installed (n)** / **Not installed (n)** / **All (n)** (the last choice comes back at the next start; the first start: All, installed games first). "Not
installed" lists the Steam games this PC knows without the network: the account's apps in
`localconfig.vdf` that Steam's app cache `appcache/appinfo.vdf` (formats 27-29, read with
`appinfo.py`) names as a game (DLC, tools, soundtracks left out). Their tiles are dimmed; the big
button says **INSTALL** and opens Steam's own install dialog (`steam steam://install/<id>`: Steam
picks the folder, the user confirms there). While Steam downloads, the tile says "INSTALLING 34%"
(from the game's appmanifest); Steam's folders are watched (no polling). **Uninstall...** on an
installed Steam game opens Steam's own uninstall dialog. After the install the game's choices
apply by themselves (the automatic setup writes its launch option when Steam next closes).
Command line: `--list --not-installed | --all`, `--install GAME`, `--uninstall GAME`.

### Optional: the full list through Steam (Connect Steam library)

"Connect Steam library..." (bottom left) shows plain steps: open Steam's key page
(steamcommunity.com/dev/apikey) in the browser, make a key, paste it. The key goes into the desktop
keyring as a new item of its own (label "NFUA Game Library: Steam Web API key", attributes
app=io.github.nfuaos.Games kind=steam-web-api, via `secret-tool`, the secret on stdin) and is never
shown, printed, logged or written to a file; the field is emptied at once. The Game Library then
asks Steam (`api.steampowered.com/IPlayerService/GetOwnedGames`, the key in the `x-webapi-key`
header, the `key` parameter only when Steam refuses the header) on the click, and at most once a
day when the window opens. The answer (ids, names, play time; no key) is cached in
`~/.cache/nfua/games/owned.json`; games this PC does not know are added as not installed.
"Also download covers" fetches missing covers once from Steam's picture server into
`~/.cache/nfua/games/covers/`. "Forget the key" removes the keyring item and the cached list.
A Claude session never reads the key (it only lists what is cached); tests use a stand-in API on
127.0.0.1 and a stand-in keyring, never the network. Command line: `--steam-library status |
--save-key (stdin) | refresh | forget`; settings `steam_online`, `online_covers`.

### 32-bit games and the overlay

The distribution ships MangoHud for 64-bit programs only, so a 32-bit game in Proton shows
no overlay. For a game whose program is 32-bit (its PE header; Steam games: the program Steam's
app cache names, local games: the program their launcher starts or the biggest .exe), when the
overlay is wanted, no 32-bit MangoHud layer is installed and the game's Proton build reads
`PROTON_USE_WOW64`, the start sets `PROTON_USE_WOW64=1`: the game runs inside a 64-bit process where
MangoHud loads. The game's page says "32-bit game: runs in 64-bit mode so the overlay works" with a
switch "Run in 64-bit mode" (off if a game misbehaves; per-game field `wow64` auto / on / off). A
PROTON_USE_WOW64 the user set (environment, Steam's launch options, the game's own launcher) wins.
Steam games get it through the launch option's environment.

## How the choices reach a game

- Before the start: `nfua-gamemode --set cpu_mode=...`, `nfua-presets --apply ID --quiet`,
  `nfua-gamemode --off` (Game Mode off for this game).
- MangoHud is loaded in every game the Game Library starts and every game behind the launch option
  (`MANGOHUD=1`, Game Mode's settings: hidden until the HUD key, the shared MangoHud.conf read);
  only "Performance overlay: Off for this game" leaves it out (`MANGOHUD=0`). A `MANGOHUD=0` the
  user set is kept for games without a layout of their own.
- Steam's launch option is built per game from its own options (Copy button, `--launch-option
  GAME`): `NAME=value` words stay in front, other wrappers stay in the chain after `--run --`
  (e.g. `nfua-games --run -- keep-game-settings %command%`), arguments after `%command%` stay.
- At the start (games the Game Library starts itself, and every game behind the launch option):
  Game Mode's own launch line (MangoHud variables + `nfua-gamemode --run`; never added twice
  inside it: `NFUA_GAMEMODE_GAME=1`), MangoHud's `fps_limit` when MangoHud is loaded (or
  `DXVK_FRAME_RATE` / `VKD3D_FRAME_RATE` when MangoHud is off — never both at once), `MANGOHUD=0`
  for overlay off, the extra environment.
- Performance overlay layout per game: `nfua-overlay --hud-env PRESET` gives one line of MangoHud
  options; it is added to `MANGOHUD_CONFIG` (which keeps `read_cfg`, so live changes in the shared
  MangoHud.conf still reach the game), the frame cap after it. The overlay's own choice is not
  touched. Only when the line cannot reach the game (a Steam game without the launch option, an
  overlay without `--hud-env`, a MANGOHUD_CONFIG of the user's without `read_cfg`) the overlay's
  global `hud_preset` is switched for the game and put back after.
- After the game quits (when "put everything back" is on): active sessions are ref-counted on
  disk (`sessions.json`), so pre-game originals (CPUs, switched overlay layout, Normal preset,
  Game Mode) are saved on first start and put back only once the last active game exits (or on
  crash recovery via `--recover` / `--steam-watch --start`). Local games are waited for directly;
  Steam games by their `AppId=<id>` process (with `pidfd_open` + `select` and no 60 s cold-start abort).
- Steam games are started by Steam, so the environment part reaches them only through the
  launch option `nfua-games --run %command%`, which the user pastes into Steam (Copy button).
  With it, the wrapper does everything for that game, also when it is started from Steam.
- A missing program greys its controls with a note; the game still starts.

Files: `~/.config/nfua/games/settings.json` (window), `profiles.json` (per-game choices, only
fields that differ from the default), `games.json`; `~/.local/state/nfua/games/playtime.json`
(play time of games started here, Steam counts its own), `sessions.json` (active sessions for
ref-counted revert and crash recovery) and `logs/<game>.log` (the last start's
output; `.1` the one before); `$XDG_RUNTIME_DIR/nfua/games/running.json`.

## Safety

- A Claude session (any `CLAUDE*` variable) only lists and plans: Play, prefix tools and choice
  changes are refused with the reason (window: a red note; command line: exit 1). The Steam
  launch-option wrapper never blocks a game: refused or unknown, it runs the game untouched.
- `$NFUA_GAMES_READONLY` does the same for anyone.
- In a test harness nothing starts unless `$NFUA_GAMES_FENCE` names a folder that holds every
  program that would run (the tests' stand-ins).
- Never starts a real game in tests: Steam, Game Mode, Presets, the overlay and `xdg-open` are
  stand-ins (`tests/standin.py`), games are shell scripts in the test folder.

## Icons (slots, `assets/slots.json`)

`games.app` (window, launcher, menu; 16-256), `games.play`, `games.search`, `games.refresh`,
`games.favourite`, `games.folder`, `games.winecfg`, `games.logs`, `games.copy`,
`games.section.performance|launch|prefix`, `games.nav.all|recent|favourites|steam|local|running|hidden`.
All on the library's free fallback set until the user assigns sources. Covers are the user's own
Steam cache / grid pictures, the game folder's pictures, or a picture chosen per game.

## Install

`python3 install.py` (user space: launcher, menu entry in Games, icon, sign-in step
`nfua-games --steam-watch`), `--status`, `--undo`.

**Package (NFUA OS, M3):** `install.py --system --destdir DIR` stages the package `nfua-games`
(architecture all; `packaging/package.toml`) under DIR only: the code in `/usr/lib/nfua/nfua-games`
(no tests, tools, shots, packaging, data/, install.py), `/usr/bin/nfua-games`, the menu entry with the
setup file types (the NFUA session's `nfua-mimeapps.list` names it), the right-click menu file
`/usr/share/kio/servicemenus/nfua-games-install.desktop`, the icon drawn from its slot at stage time,
the password check's polkit action `/usr/share/polkit-1/actions/io.github.nfuaos.games.policy` and the
NFUA session's sign-in step `/etc/xdg/xdg-nfua/autostart/nfua-games.desktop` (`nfua-games
--steam-watch --start`: it ends at once and starts no unit while the automatic Steam setup is off,
its default). The packaged policy asks for the active player's own password (`allow_active=auth_self_keep`, so
a standard account can install its own games); the repo's `data/` file that this PC's root launcher
installs keeps `auth_admin_keep`. The user install above is unchanged (test `tests/system_stage.py`).

## Tests

`bash tests/all.sh` through the harness (`nfua-shell --test games --tree <apps>/nfua-games-dev`):
compile, engine (stand-in Steam tree with two accounts, a second and an unplugged library, a
shortcut, pictures, Steam's app cache with owned games; Games folder; menu entries; plans,
starts, wrapper, tools, install / uninstall, command line,
gate, "Steam files untouched"), Steam launch options (a real-shaped 400-app file edited and undone
byte for byte, two accounts, chaining, hand edits, new / removed games, Steam running: refused,
closed with its own -shutdown, written after it closed; gate, fence, this account's real
localconfig.vdf unchanged), the Web API (stand-in API and keyring: the key in no file, output or
URL, header first, daily cache, errors, covers, gate, no network in tests), the window dark and light on a hidden 4K screen at 200 %
(chamfers, colours, real mouse and keys, search, views, every control writing the game's
choices, Play / tools / copy via stand-ins, the gate, the socket, theme switch), quit on
SIGTERM / SIGINT / SIGHUP < 2 s while idle, install / undo in a throwaway home, `system`
(`tests/system_stage.py`: the package layout, the polkit defaults, the sign-in step on a fresh account
starts nothing, the staged copy answers `--status` / `--list --json`, and the user install compared with
`tests/data/user-install-3c6a6cc.json`, the last commit before the package mode; `--record` rewrites it
from git), and `small`
(`tests/gui_small_test.py`, a hidden 1366x768 screen at 100 %: the main window, Settings, Connect,
the install window, the Play and Uninstall questions fit and open inside the work area).

`tools/look_sheet.sh [OUT]` draws the look sheet (dark + light) from the REAL library, read only,
on a hidden screen (default `<apps>/notes/shots/nfua-games/`, not tracked).
