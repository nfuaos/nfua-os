# nfua-welcome: Welcome, the first sign-in setup

Brief: `<apps>/notes/briefs/nfua-welcome.md` (shared rules: `notes/briefs/nfua-new-app.md`).
Notes + handoff: `<apps>/notes/nfua-welcome.md`. Harness id `welcome`, on demand, NFUA-native.

A full-screen setup that shows once per user at the first sign-in. Every step can be
skipped, and "Skip setup" at the top leaves at once. Nothing changes before Finish.

0. **Internet / Wi-Fi** (auto-skipped when already online via NetworkManager / `nmcli`): when
   offline, lists available Wi-Fi networks to connect directly, opens Network Settings
   (`nfua-network --page wifi`), or lets the user skip. Whenever offline, the Components step
   also displays an `"Offline — Connect to Wi-Fi"` banner with a quick-connect action.
1. **Keyboard**: the layouts (search by language or country, variants while searching, up to
   four, the first is used at sign-in) and the switch key (Alt+Shift, Ctrl+Shift, Super+Space, Caps
   Lock, both Shifts, Alt+Space, keep, none). Written through Xfce's keyboard-layout settings
   (xfconf; when they did not manage the keyboard yet they take it over, and options they cannot
   keep are named in red) and `setxkbmap` for the running session (its other options stay).
   Optional tick: the system default for the sign-in screen and new users (systemd-localed's
   `SetX11Keyboard` on the system bus with interactive authorization, so polkit's password dialog
   asks for the administrator password; no console conversion; red note). A closed dialog or a
   refused password says so on the result page and changes nothing. (Until 2026-11-28 it ran
   `localectl` without a terminal, which sends no interactive-authorization flag: "Access denied"
   with no dialog.) **Another layout switcher**
   (an autostart entry or a running program) is shown, and Welcome then never adds a switch-key
   option; other keyboard programs started at sign-in are named.
2. **Look & Style**: Classic Desktop / Modern Centered cards (pairing the left taskbar with the
   Classic 2-column Start menu and the centered taskbar with the Modern Grid Start menu; users can
   still mix & match freely in Settings → Personalisation → Start), Light / Dark tiles, 16 accent
   colours, "accent colour on taskbar and title bars", Icon & folder style (Classic / Rounded |
   Esports), Window corners (Square (Off) / Small / Medium / Large: 0 / 4 / 8 / 12 px, previewed
   live on the Desktop style cards), and 5 bundled 4K wallpapers (Crimson Chevron first / default).
   On Finish, Welcome builds one Studio preset file for mode / accent / desktop style / wallpaper
   and applies it with `nfua-studio --apply-preset FILE` (so Studio's backup and Roll back cover
   them), sets Start menu layout with `nfua-startmenu --set layout=<classic|modern>`, sets Icon &
   folder style with both `nfua-explorer --set folder_icons=<classic|esports>` and
   `nfua-settings --set icon_style=<line|sharp>`, and sets window corners with
   `nfua-frames --set corner_radius=<0|4|8|12>`.
3. **Components**: App Installer's bundles and components (`nfua-install --extras --json`);
   installed and not-available ones are shown but cannot be ticked. On Finish App Installer opens
   on Components & Extras (`--page extras`, plus `--select ID...` as soon as App Installer has it);
   it shows its own plan and asks before it installs anything. Below them, **Photos and videos**:
   "Import photos and videos..." starts `nfua-import` at once (the photo import has no menu entry of
   its own on NFUA OS, M3 W-DEFAULTS; the section is hidden while `nfua-import` is not installed; gated
   like everything else: refused from a Claude session, stand-ins only in tests).

"What Finish will do..." shows the plan (the same as `--plan`). Finish runs on a worker thread and
ends on a result page. A missing Studio or App Installer turns that step into a note.

## Shows once, never in the way

- Marker `~/.config/nfua/welcome/done` (JSON: `how` = shown / finished / skipped / installed).
  Written the moment the window first shows, so a crash or power cut cannot bring it back at every
  sign-in.
- The autostart entry runs `nfua-welcome --first-sign-in`. With the marker present `run.py` exits
  after one stat, before importing anything else (tested: no toolkit, no library, not even json).
- `install.py` writes the marker when the user already has other `~/.config/nfua/*` folders, so
  installing Welcome on a set-up desktop never pops it up. `nfua-welcome --reset` removes it.
- Esc never closes it; SIGTERM / SIGHUP (end of the session) quit at once.

## Package (NFUA OS)

`python3 <repo>/install.py --system --destdir DIR` stages the `nfua-welcome` package (architecture
all, `packaging/package.toml`) under DIR only: the code in `/usr/lib/nfua/nfua-welcome` (no
`install.py`, tests, docs), `/usr/bin/nfua-welcome`, the menu entry, the icon at 16-256 px (drawn
from its slot at package time with the distro's defaults; offscreen Qt with its caches in the stage's
scratch folder) and the NFUA session's autostart entry
`/etc/xdg/xdg-nfua/autostart/nfua-welcome.desktop` (`nfua-welcome --first-sign-in`). There is no
"marker on a set-up desktop" step: on an installed system every new account sees Welcome once.

- **Live USB session** (`boot=casper`, `nfua_common.session.is_live()`): `--first-sign-in` exits 0
  at once (after the marker's stat), no window, no marker; Welcome shows after the installation.
- **Keyboard step's start:** while the desktop settings do not manage the layouts (a fresh account:
  `XkbDisable` true or no keyboard-layout settings), the list starts from the system default the
  installer wrote, `/etc/default/keyboard` (`XKBLAYOUT` / `XKBVARIANT`); otherwise, or when that
  file has no layouts, from the running session; else us. `--list --json` shows it as
  `keyboard.system`. On this PC both are us,ua, so nothing changes here.

## Command line

```
nfua-welcome                       open Welcome (also when it was done before)
nfua-welcome --first-sign-in       the autostart entry: exits at once with the marker
nfua-welcome --reset               forget the marker (Welcome shows at the next sign-in)
nfua-welcome --plan [CHOICE]       what Finish would do (JSON + "text")
nfua-welcome --finish [CHOICE] --yes
nfua-welcome --list --json         what the three steps would show now
nfua-welcome --status | --quit | --version
CHOICE: --layouts us,ua [--variants ,phonetic] [--switch keep|none|grp:...] [--system-keyboard]
        --mode light|dark --accent '#rrggbb' --accent-surfaces yes|no
        --style classic|modern --folder-icons classic|esports --corner-radius 0|4|8|12
        --extras ID,ID
```

## Safety

- A Claude session (any `CLAUDE*` variable) changes nothing: the window opens as a preview with
  a banner, its last button is "Close preview", no marker is written; `--finish` / `--reset` exit
  1; `--first-sign-in` exits 0 without a window. `$NFUA_WELCOME_READONLY` does the same.
- In a test harness every program must be a stand-in from `$NFUA_WELCOME_STANDINS` (anything else
  is never started: exit 126) and every write must be inside `$NFUA_WELCOME_FENCE`.
- Values are checked before anything runs (layout names, `grp:` options, `#rrggbb`, component ids).

## Files

| file | what |
|---|---|
| `run.py` | command line + start (the fast path first) |
| `nfua_welcome/marker.py` | the marker, existing-setup check |
| `nfua_welcome/safety.py` | the gate, the harness fence, running programs |
| `nfua_welcome/network.py` | connectivity / Wi-Fi check, connect and Network Settings launch |
| `nfua_welcome/gpu.py` | read-only NVIDIA PCI driver check (`0x10de`, `driver != nvidia` banner + Device Manager launch) |
| `nfua_welcome/keyboard.py` | rules file, current state, other switchers, plan + apply |
| `nfua_welcome/studio.py` | the look through Studio presets |
| `nfua_welcome/extras.py` | components through App Installer |
| `nfua_welcome/finish.py` | the whole plan, Finish, Skip setup |
| `nfua_welcome/ui/` | the window (model B), colours |
| `assets/slots.json` | icons: `welcome.app`, `welcome.network`, `welcome.keyboard`, `welcome.look`, `welcome.extras` |
| `install.py` | launcher, menu entry, icon, autostart entry, marker on a set-up desktop (`--status`, `--undo`) |

## Tests

`nfua-shell --test welcome --tree <apps>/nfua-welcome-dev --wait` (or `bash tests/all.sh`; `ONLY=logic,dark`).
Steps: `logic` (marker, rules, switchers, keyboard / look / components plans and applies, the system
default through a stand-in localed on the private bus: interactive argument and
ALLOW_INTERACTIVE_AUTHORIZATION flag, the arguments, a closed dialog / refused password, no agent, no
localed, a harness pointed at the real system bus refused; Finish,
gate, fence, command line, fast path), `dark` + `light` (the window on a hidden 3840x2160 screen
at scale 2: every step, the preview, plan, Finish, skipping, Claude preview, missing programs;
pictures in `shots/`), `b2` (hidden 1366x768 screen at 100 %: a `&` in component, bundle and
switcher names shows as typed, one access key per control on each step, every step and What Finish
will do fit the screen, a live Dark -> Light switch repaints the drawn tiles), `install` (fresh and set-up desktops in the harness's home), `system` (the package: staged layout, icons of
every size and reproducible, the live session, the keyboard start from `/etc/default/keyboard`, the user
install's output and files the same as before the packaging mode, d83b9be, stored in `tests/data`), `signal`
(idle window quits on SIGTERM / SIGHUP in < 2 s), `quick` (20 starts and quits). Every program is a
stand-in (`tests/standins`); each GUI / logic step checks that the real keyboard settings file, the
real Studio files and the real Welcome folder did not change.
