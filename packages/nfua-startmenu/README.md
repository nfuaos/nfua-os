# Start menu (nfua-startmenu, Xfce)

Resident PyQt6 start menu, `nfua-startmenu.py`. Developer guide: `CLAUDE.md`; change log: `HISTORY.md`.
Reload after code edits: `nfua-startmenu.py --restart`, or the command `nfua-startmenu-reload` (`bin/`, installed into `~/.local/bin` by `install.py`).
Plumbing from the shared library `nfua_common` (the folder `nfua-common` next to this one; `$NFUA_COMMON` overrides) (socket, settings file, hooks, restart; Qt's rounding and the fractional-scale snapping next to the taskbar, `qt.qround` / `qt.snap_logical`). Needs nfua_common 0.2.37 or newer (`nfua_common.require`, Wave C 2026-11-26).

**Old names are read, never created (NFUA rename phase 4, wave 2c, 2026-11-21):** `win7startmenu.py` is a stub that
runs `nfua-startmenu.py` in the same process with the same arguments (for callers that still name the file); the old
settings folder is copied once to `~/.config/nfua/startmenu`; the state file `win7startmenu.state` is never written
(audit H-29, 2026-11-26; the taskbar reads `nfua-startmenu.state` first); the environment names `WIN7MENU_*`,
`WIN7STARTMENU_*` and `WIN10COMMON` are read when the new ones (`NFUA_STARTMENU_*`, `NFUA_COMMON`) are unset. No old
command link, socket link or folder link is made any more.

## Commands for other programs
| Command | What it does |
|---|---|
| `nfua-startmenu.py` (command `nfua-startmenu`, a link in `~/.local/bin` made by `install.py`) | open / close the menu (like a Start press) |
| `--daemon` / `--quit` | start hidden / stop the resident menu |
| `--restart` | quit the running menu and start it again as the fixed user unit `nfua-startmenu` ("Start menu"; the old unit names are stopped) with the session's environment; exit 0 once the new copy answers, else 1 with the reason |
| `--status` | JSON: `running`, `pid` (0 when not running), `open`, `display`, `socket`, `saved_look`, `settings` (all keys below), `config`; read-only, < 1 s, also when the menu is not running |
| `--get KEY` | the key's current value as JSON |
| `--set KEY VALUE`, `--set KEY=VALUE` or `--set K1=V1 K2=V2` (all or nothing) | validate, save atomically to `$XDG_CONFIG_HOME/nfua/startmenu/config.json`, apply to the running menu; prints the value as JSON; exit 1 + one-line reason for a bad key or value, 2 for a wrong command line |
| `--pin X` / `--unpin X` | pin / unpin X = a launcher id (`name.desktop`), a `.desktop` file, a program file, a folder or a document. A launcher pins as that program (its name, icon); anything else gets its own small launcher in `$XDG_DATA_HOME/nfua/startmenu/pins/pin-<hash of the path>.desktop` (folder → Explorer, document → `xdg-open`, not-installed `.desktop` → its own name/icon/command). Applied live by the running menu; when none runs, `config.json` is changed and the menu shows it at its next start. Exit 0 done (also "already pinned" / "not pinned": an existing pin keeps its place), 1 nothing usable there (missing path, unknown id), 2 no argument |
| `--is-pinned X` | exit 0 = pinned, 1 = not, 2 = no argument (reads the file; same X as `--pin`) |
| `--open-for-drag` | the taskbar, when a drag hovers over Start: shows the menu as a top-most window with no pointer grab and no focus (the drag source keeps its grab). It stays open while the drag goes on and closes after a drop on it or once every mouse button is up (the drag ended elsewhere). Exit 0 = shown, 1 = menu not running |

**Drops (2026-11-15):** files, folders, programs and launchers dragged onto the menu (`text/uri-list`;
`application/x-desktop-file` / `application/x-desktop-id` with ids or paths, one per line) are pinned:
over the pinned programs at the insertion mark (a blue line between rows), anywhere
else at the end. A pin that already exists blinks and stays where it is. The All Programs or search
page switches back to the first page when a drag enters. Picture: `shots/drop-insertion-mark.png`.

The `:0` / `:0.0` spellings of the display both reach the resident menu.

## Settings keys
| Key | Values | Default | What it does | Applied |
|---|---|---|---|---|
| `layout` | `classic`, `modern` | `classic` | menu layout: `classic` (two-column list) or `modern` (Modern Grid with rounded search bar, pinned app grid, 2x2 pinned folders, optional local Recent row, expandable All apps view, and footer shortcuts + power menu; anchors centered above a centered taskbar or above Start when left-aligned) | restarts itself |
| `modern_show_recent` | `true`, `false` (`on`/`off`) | `true` | Modern Grid: show the local Recent row below Pinned (`false` = Full-grid mode, hiding Recent so Pinned fills 100% of the card) | live (same pid) |
| `left_theme` | `follow`, `light`, `dark`, `black` | `follow` | left pane look: `follow` = the shell's dark / light mode (dark shell → the dark pane, light → the white pane; since 2026-11-19); pinned `light`, `dark` (#2b2b2b, accent hover), `black` | live (same pid; also when the shell mode changes) |
| `category_icons` | `nfua`, `multi` | `multi` | All Programs category icons: the NFUA set's multi-colour or one-colour colourway (Office: our own drawing in both) | live (lists rebuilt, same pid) |
| `hover_ms` | 0–1000 | 50 | hover delay for All Programs / Back, flyouts, submenus | restarts itself |
| `home_max` | 1–11 | 11 | programs on the first page (pinned + most used) | restarts itself |
| `size_preset` | `compact`, `normal`, `large` | `normal` | overall size preset: `compact` (407x443, row 28, icon 22, font 12, list 24/18), `normal` (407x490, row 32, icon 24, font 13, list 28/22 — fits all All Programs folders without scrolling), `large` (470x560, row 38, icon 30, font 15, list 34/26) | restarts itself |
| `width` | 360–1000 | 407 | menu width in logical px (x2 on a 200 % screen); the left pane takes what the right column leaves (at least 200) | restarts itself |
| `right_width` | 120–320 | 151 | right column width | restarts itself |
| `height` | 380–1400 | 490 | menu height; the program list grows or shrinks, the search box and the power button stay at the bottom. At most the work area's height: a lower work area (566 logical px on 1366 x 768 at 125 %) gives a menu exactly that tall (`--status` `height_in_force`, `work_height`; `--get height` keeps the saved value), the resident menu fits itself again on the next open when the work area changes (Wave A 2026-11-27) | restarts itself |
| `row_height` | 20–64 | 32 | first-page program rows and the All Programs row | restarts itself |
| `icon_size` | 16–48 | 24 | first-page and program-flyout icons (at most `row_height` − 2) | restarts itself |
| `font_px` | 9–24 | 13 | text size | restarts itself |
| `power_button` | `shutdown`, `restart`, `sleep`, `lock`, `logoff` | `shutdown` | the main power button (bottom right); the arrow next to it lists Switch user and the other four (Switch user, Lock, Log off, a line, then Restart / Shut down / Sleep without the main one). Until 2026-11-27 the main button was a fixed Restart; a saved value wins. Shut down, Restart, Log off and Switch user (the display manager's switch, `dm-tool switch-to-greeter`) ask first in a box of the shell's dark / light look. Started from an agent session (`CLAUDE*`, `ANTIGRAVITY_*`, or `AGY_*` in its own environment) the menu never runs a power action, Lock and Sleep included (Wave B1 2026-11-27, M-110) | live (same pid) |
| `font_role` | `ui`, `mono`, `serif`, `symbol` | `ui` | the shell's font for that role (library `fonts.family`, `font-roles.json`) | restarts itself |
| `pinned` | JSON list of `name.desktop` | Explorer, Settings, Game Library (`nfua-games.desktop`), Calculator, Notepad | pinned programs, in order | live |
| `pinned_folders` | JSON list of `{"id", "name", "apps"}` | `[]` | Modern Grid: named pinned app folders (2x2 preview tiles; flat `pinned` list remains backward compatible) | live |
| `hidden` | JSON list of `name.desktop` | `[]` | removed from the most-used list (`[]` un-hides all) | live |
| `all_order` | JSON list of `folder:/Name` / `app:id` | `[]` | All Programs order (`[]` = default order) | live |
| `folder_order` | JSON `{"/Folder": [ids]}` | `{}` | program order inside folders (`{}` = by name) | live |

The running menu also re-reads `config.json` when another program changes it and never writes an old list back over that change. The size keys' defaults are the pixel-exact classic layout of the reference pictures (`design/reference/concept-*`, not shipped); other values move the parts by whole pixels (several size keys in one `--set` = one restart). Not exposed: `SCALE` (a fractional scale breaks the 1 px lines).

## Icons by slot
`assets/slots.json` (library `nfua_common.assets`): `startmenu.cat.<name>.<nfua|multi>` for the 11 category icons
(development, games, graphics, help, internet, multimedia, system (used for Settings), utilities, lost-and-found,
nfua-administrative-tools (used for System and NFUA Administrative Tools), nfua-system), source `Start Menu/<name>-<colourway>` in the user's NFUA sets, the repo copy in
`icons/category/` as `current`; `startmenu.cat.office.<nfua|multi>` = our own drawing (tools/make_category_icons.py, no source set).
`tools/make_category_icons.py SET_FOLDER` copies a set in and renders every other size the menu can ask for
(`--list-sizes`) from the set's SVG with librsvg at exactly that size; `--sets CONCEPTS_ROOT` also builds
`startmenu.folder.<classic|esports>` (plain folder icon, `icons/folder/`, follows the Explorer's `folder_icons`) and
`startmenu.app` is the app icon `nfua-startmenu` (`icons/app/`): the user's chosen picture (its source name in the icon sets + sha256 in `icons/app/SOURCE`; no home path in the
repo: the tool finds it through the icon source roots, e.g. `NFUA_ASSETS_DIR=<folder of the sets>`), built by `tools/make_app_icon.py` (16-48 pixel-snapped from the picture's measured geometry and colours, 64+ downscaled, SVG).

## Install
`python3 install.py` (user space, no root): the app icon `nfua-startmenu` into `~/.local/share/icons/hicolor`; the login
autostart `~/.config/autostart/nfua-startmenu.desktop` (`nfua-startmenu.py --restart`; the user's on / off lines of the file it
replaces (`Hidden`, `X-GNOME-Autostart-enabled`, `X-XFCE-Autostart-Override`, the library's `AUTOSTART_USER_KEYS`) are kept, so a
reinstall leaves the Low-RAM "off" off (Wave A 2026-11-27); the old-name autostart backed up and
removed); the settings and pins folders of the old name copied to `~/.config/nfua/startmenu` and `~/.local/share/nfua/startmenu`
(the old folders renamed `<old>.migrated-<stamp>`, never deleted); the commands `~/.local/bin/nfua-startmenu` and
`nfua-startmenu-reload` (links; no old command name is made); the legacy launcher of the first test version (old xfce4-panel item) removed. Every replaced
or removed file is backed up in `~/.config/nfua/startmenu/backup/`. `--dry-run`, `--status`, `--undo` (puts the old
autostart, commands and folders back: the state before the rename). The menu itself also copies the old folders once at start, so it works before `install.py` ran.
From a Claude session on the real home, install and `--undo` refuse before any change (exit 3, `nfua_common.installer.refuse_claude_session`;
since 2026-11-26); `--status` and `--dry-run` always work. A test HOME or a clean-environment deploy passes.

## Packaging (NFUA OS M3)
`python3 install.py --system --destdir DIR` writes only the package's files under DIR (contract K1,
`nfua_common.installer.Stage`), before every user-install step: the menu in `/usr/lib/nfua/nfua-startmenu/`
(every file of the repository except `tests/`, `tools/`, `shots/`, `design/`, `bin/`, `packaging/`, `*.md`,
`CREDITS.txt`, `install.py`, `audit.py` and the old-name stub script), `/usr/bin/nfua-startmenu`
(the menu), `/usr/bin/nfua-startmenu-reload` (`--restart`), the app icon `nfua-startmenu` in
`/usr/share/icons/hicolor` (every size of `icons/app/` + the SVG) and the NFUA session's login start
`/etc/xdg/xdg-nfua/autostart/nfua-startmenu.desktop` (`nfua-startmenu --restart`, `OnlyShowIn=XFCE;`; the same
name and comment as the user install's). The settings and pins folders are made by the menu at its first
start; the old-name moves are this PC's migration only. `packaging/package.toml` (K2): `nfua-startmenu`,
architecture all, Depends PyQt6, pyxdg, the library, systemd (`--restart` = a user unit); Recommends the
programs it starts. The user's concept pictures the layout was measured from are in `design/reference/`
(not shipped). Test: `tests/system_stage_check.py` in `tests/sandbox.sh`.

## Test
`tests/sandbox.sh` (also `tests/g6_inner.py`: Recent Items with `&` in names open with xdg-open, icon caches on a dark / light switch, `&` in nested folder titles, jump-list actions with their launcher's Terminal / Path, Up / Right / Left keys, power refused in a Claude session, themed confirmation, Switch user; launches only recorded, stand-in power programs on PATH; `tests/fit_power_inner.py`: the power button key and the height on a 566 px work area, 1366 x 768 at 125 %; `tests/autostart_keep_check.py`: install.py keeps the autostart's Hidden / enabled lines): one command inside nfua_common's harness (`nfua_hidden`: private Xvfb, private D-Bus with its own runtime folder, throwaway HOME), dry run; 52 checks, among them `--restart` (unit calls recorded, systemd untouched) and that the real config is untouched. This is the suite `nfua-shell --test startmenu` calls. More: `tools/exercise.sh`, `tools/audit.sh`, `tools/idle.sh` (CLAUDE.md).
