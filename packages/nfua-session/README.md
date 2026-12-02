# nfua-session

The NFUA OS desktop session as a distro package (`nfua-session`, milestone M3 of nfua-iso):
the session file (`NFUA` desktop name), the session's own XDG config folder
(`/etc/xdg/xdg-nfua`: xfconf defaults, keyboard shortcuts), the desktop's default
applications, the file-chooser portal choice, mpv's system defaults and the early sign-in step
(Low-RAM start set). It exists only on NFUA OS; it is never installed on a development PC.

Plan and decisions: `notes/briefs/nfua-m3-plan.md` (section 2.4 and "Decisions"), contracts K1 /
K2 / K3 / K6 in `notes/briefs/nfua-m3-wave0.md`. Unlicense.

## Build (K1)

    python3 -I -B install.py --system --destdir DIR [--hotkeys FILE.json]

writes the files below under DIR and nothing else (no network, no sudo, no home folder, no running
program). Standard library only, so the image pipeline runs it without the NFUA library. Exit 0;
2 = usage error, a bad hotkey file or a duplicate key (nothing is staged then). There is no user
install: any call without `--system` is a usage error, and `--destdir /` is refused.

| Staged file | What |
|---|---|
| `usr/share/xsessions/nfua.desktop` | "NFUA OS", `Exec=startxfce4`, `DesktopNames=NFUA;XFCE` (LightDM: `XDG_CURRENT_DESKTOP=NFUA:XFCE`, `DESKTOP_SESSION=nfua`). The plain `xfce.desktop` stays as the second session. |
| `etc/xdg/xdg-nfua/xfce4/xfconf/xfce-perchannel-xml/xfce4-session.xml` | Failsafe session = `xfwm4` + `xfsettingsd` only (`Count=2`, the base file's clients 2-4 hidden); `LockCommand=nfua-lockscreen --lock`; `SaveOnExit` / `AutoSave` off (the residents start from autostart, a saved session would start them twice) |
| `.../xfwm4.xml` | theme `NFUA-100` (the 100 % drawing; `NFUA` = 200 %, `NFUA-<percent>` the others, nfua-theme), title font `Liberation Sans Bold 9`, `wrap_windows` off + `tile_on_move` on (edge snapping), `use_compositing` off, `placement_mode` = `"center"` + `placement_ratio` = `100` (centered new windows) |
| `.../xsettings.xml` | GTK theme `Arc-Dark`, cursor `NFUA-Cursors` 32 px, icon theme `Adwaita` (the image's), fonts by role: UI `Liberation Sans 10` (Q5), monospace `Noto Mono 10`; smoothing on, `hintslight` (the library's fresh-account default); `/Gtk/EnablePrimaryPaste = false` (middle-click primary paste off by default) |
| `.../accessibility.xml` | `/AccessXKeys`, `/StickyKeys`, `/SlowKeys`, `/BounceKeys`, `/MouseEmulation`, `/MouseKeys` all `false` by default (users can opt in via Settings → Accessibility) |
| `.../keyboards.xml` | `/Default/Numlock = true` and `/Default/RestoreNumlock = true` so NumLock stays on across `xfsettingsd` startup (users can opt out via `~/.config/.../keyboards.xml`) |
| `.../xfce4-keyboard-shortcuts.xml` | generated (K3, below) |
| `etc/fonts/conf.d/55-nfua-monospace.conf` | prefers `Noto Mono` (fallback `Liberation Mono`) for generic `monospace`, after `50-user.conf` / `51-local.conf` and before `60-latin.conf` so explicit user/app choices still win |
| `etc/xdg/xdg-nfua/gtk-3.0/settings.ini` | `gtk-theme-name=Arc-Dark`, `gtk-icon-theme-name=Adwaita`, `gtk-font-name=Liberation Sans 10`, `gtk-cursor-theme-name=NFUA-Cursors`, `gtk-cursor-theme-size=32`, `gtk-enable-primary-paste=0` |
| `etc/xdg/xdg-nfua/qt6ct/qt6ct.conf` | `style=Fusion`, `icon_theme=Adwaita`, `standard_dialogs=xdgdesktopportal`, `Liberation Sans 10` / `Noto Mono 10`, `dialog_buttons_have_icons=false` |
| `etc/environment.d/50-nfua-editor.conf` | sets `EDITOR=${EDITOR:-micro}` and `VISUAL=${VISUAL:-micro}` for systemd user environments without overriding an existing value |
| `etc/X11/Xsession.d/10nfua-xsession-helpers` | defines `OPTIONS` / `has_option()` from `OPTIONFILE` (`${OPTIONFILE}.d/*.conf`) when missing under `lightdm-session` (stops `has_option: command not found` in `30x11-common_xresources`, `75dbus_dbus-launch`, `90x11-common_ssh-agent`) |
| `etc/xdg/xdg-nfua/xfce4/helpers.rc` | `FileManager=nfua-explorer` and `TerminalEmulator=nfua-terminal`: the helper ids of File Explorer and NFUA Terminal (nfua-explorer stages `/usr/share/xfce4/helpers/nfua-explorer.desktop`, nfua-terminal stages `/usr/share/xfce4/helpers/nfua-terminal.desktop`), so `exo-open --launch FileManager` / `TerminalEmulator` and `xfce4-mime-helper` open them instead of the base file's `thunar` / default terminal. Only these keys: the base `/etc/xdg/xfce4/helpers.rc` is read after it for the other choices; the account's own `~/.config/xfce4/helpers.rc` wins |
| `usr/share/applications/nfua-mimeapps.list` | the M-27 default programs (same entries as nfua-iso's `/etc/skel/.config/mimeapps.list`) as the desktop-specific list for `NFUA`, so existing accounts get them too; an account's own `mimeapps.list` wins. Font types -> `nfua-fontview.desktop` and package / app image types -> `nfua-install.desktop` match exactly the `MimeType=` of those entries as nfua-fontmgr's and nfua-install's own stages write them (checked by staging both repos) |
| `usr/share/xdg-desktop-portal/nfua-portals.conf` | `FileChooser=nfua;gtk;` + the Xfce file's other choices (the portal reads only the first desktop name's file) |
| `usr/share/nfua-session/etc/mpv/mpv.conf` | `vo=gpu-next`, `gpu-api=opengl`, `hwdec=auto-safe` with the reason; put in place as `/etc/mpv/mpv.conf` by postinst (below) |
| `etc/X11/Xsession.d/70nfua-session-start` | the early sign-in steps (below): cursor theme + scale + account environment, `nfua-filedialog-signin`, then the Low-RAM step (K6) |
| `usr/libexec/nfua/nfua-session-start` | the early sign-in step (0755) |

Every file under `/etc` is a conffile (the pipeline lists them).

**`GTK_USE_PORTAL` is not set (coordinator decision 2026-11-28, M3).** GTK 4 programs and the
browser already ask the desktop portal for their Open / Save dialog (nfua-filedialog in the NFUA
session); GTK 3 programs keep their own dialog unless `GTK_USE_PORTAL=1` is in the session's
environment. The portal back end is new in M3, so the session does not route every GTK 3 program
through it yet. Later option: one line in the Xsession.d hook (`GTK_USE_PORTAL=1; export
GTK_USE_PORTAL`, NFUA session only) once the back end has had a release in the field.

## Early sign-in steps (`70nfua-session-start`)

Sourced by the session wrapper only for `DESKTOP_SESSION=nfua`, after `60x11-common_xdg_path` and
before the session manager starts any client. Each step is skipped when its program is absent,
runs under a time limit and cannot stop the sign-in:

1. **Look and scale** (what a development PC's `~/.xsessionrc` does):
   - `export XCURSOR_THEME=NFUA-Cursors QT_QPA_PLATFORMTHEME=qt6ct EDITOR="${EDITOR:-micro}" VISUAL="${VISUAL:-micro}"` (preserving any prior `QT_QPA_PLATFORMTHEME`, `EDITOR`, and `VISUAL`; cursor size comes from the scale step);
   - `xprop -root -f _DT_SAVE_MODE 8s -set _DT_SAVE_MODE xfce4` when `DISPLAY` and `xprop` are
     present: `xdg-open` and `xdg-mime` only match exact `XFCE)` in `XDG_CURRENT_DESKTOP`, so
     under `NFUA:XFCE` they fall back to `xprop -root _DT_SAVE_MODE`; without this property they
     drop into `open_generic()` instead of `open_xfce()`;
   - `dbus-update-activation-environment --systemd XDG_CONFIG_DIRS XDG_DATA_DIRS
     XDG_CURRENT_DESKTOP DESKTOP_SESSION XCURSOR_THEME QT_QPA_PLATFORMTHEME EDITOR VISUAL` first: the scale step talks to xfconfd, which
     D-Bus starts with the activation environment; the generic `95dbus_update-activation-env`
     comes too late, so without this xfconfd would run the whole session without
     `/etc/xdg/xdg-nfua` (the plain Xfce defaults, and the scale step would not see the NFUA frame
     theme as ours and leave the stock one). Proven by the suite: without the line the frame theme
     and the xfconfd folder checks fail;
   - `/usr/bin/nfua-scale-signin --sh` (python3-nfua-common: Qt factor per screen, cursor size,
     `WINIT_X11_SCALE_FACTOR`, `QT_FONT_DPI`, xsettings scaling factor / DPI / cursor size, the
     `NFUA-<percent>` frame theme). Its output is `eval`ed only when the program exits 0 within
     10 s and the text passes `sh -n` (a syntax error inside `eval` would end the session wrapper),
     and the non-empty scale variables (`QT_SCREEN_SCALE_FACTORS`, `XCURSOR_SIZE`,
     `WINIT_X11_SCALE_FACTOR`, `QT_FONT_DPI`) are pushed to `dbus-update-activation-environment
     --systemd` so D-Bus/systemd-activated apps (including Rust/`winit` apps) inherit them too. The
     account's environment variables are not this hook's: nfua-sysprop ships its own
     `45nfua-sysprop-signin`.
2. `/usr/bin/nfua-filedialog-signin` (nfua-filedialog, `timeout 60`, output discarded): stops the
   portal units an earlier sign-in left running with its dead display, so D-Bus activation starts
   them fresh. It replaces the per-account `~/.xsessionrc` block of the development install.
3. `/usr/libexec/nfua/nfua-session-start` (`timeout 30`): disables XKB AccessX / Sticky / Slow /
   Bounce keys directly via `libX11` `XkbChangeEnabledControls` (zero `xkbset` dependency,
   respecting `/AccessXKeys = true`), turns NumLock on (`numlockx on` with direct `libX11`
   `XkbLockModifiers` fallback, respecting `NFUA_NO_NUMLOCK=1` and `/Default/Numlock = false`),
   autologin keyring initialization (when LightDM automatic sign-in is active and no default
   keyring exists yet), and the Low-RAM start set (next section).

Known limit: an xfconfd still running from an earlier plain Xfce sign-in of the same account (the
user's systemd manager outlives a sign-out) keeps that session's folders; the scale step's writes
still land, the NFUA defaults it serves stay the plain ones until it exits.

## xfconf merge (measured 2026-11-27)

xfconfd (xfconf 4.20.0) **merges a channel across every `XDG_CONFIG_DIRS` folder per property**:
the first folder that has a property wins, properties found only in a later folder stay visible,
an array is replaced as a whole, and a property of **type `empty` in an earlier folder hides** the
later folders' value of that exact property (an empty parent does not hide the children below
it). The account's own file (`$XDG_CONFIG_HOME`) wins over all; the placeholders of type `empty`
that xfconfd writes there on a change hide nothing. Evidence: a private xfconfd (own
`XDG_CONFIG_HOME`, `XDG_CONFIG_DIRS=a:b`, own `dbus-run-session` bus with no service folders and
its own `XDG_RUNTIME_DIR`) answered `/both`=from-a, `/only_b`=B, `/hide` absent (empty in a, value
in b), `b:a` gave the reverse; the same checks run in `tests/all.sh` ("xfconf merge rule").

Design for it: the NFUA files do not rely on the base files (`/etc/xdg/xfce4/xfconf/...`) being
absent. They set what NFUA needs and hide, with `empty`, every base value NFUA does not want: the
failsafe clients 2-4 (panel, file manager daemon, desktop icons) and each of the base shortcut
file's 21 program keys (panel menu, app finder, file manager, screenshooter, ...; with their
`startup-notify` children). The suite starts a private xfconfd over the staged folder and this
computer's real base files (read-only) and checks the merged view, and compares the hiding tables
with the base files ("base drift") so a newer base release shows up as a failure.

## Keyboard shortcuts (K3)

`--hotkeys FILE.json` = `[{"package", "key", "command", "startup_notify"}, ...]` (the pipeline
collects every package's `[[hotkey]]` rows). The generated channel has:

- `/commands/default` and `/commands/custom` = the rows (each with `startup-notify` true / false),
  `custom/override=true` (so the shortcut daemon uses it and never copies the base defaults into
  the account), and in `default` the hidden base keys ("Reset to Defaults" gives the NFUA table).
- `/xfwm4/default` and `/xfwm4/custom` = xfwm4's own keys without window cycling
  (`cycle_windows_key` Alt+Tab, `cycle_reverse_windows_key` Alt+Shift+Tab, `switch_window_key`
  Super+Tab: the NFUA task switcher owns them; its Task View grabs Super+Tab only while xfwm4 does
  not), plus NFUA's window/desktop shortcuts (`<Super>d` show desktop, `<Super>Left/Right/Up/Down`
  tiling, `<Super>Page_Up/Page_Down` maximize/hide), `custom/override=true`.

Ignored command hotkeys (`XF86MonBrightnessUp`, `XF86MonBrightnessDown` — grabbed by `nfua-power`;
`Menu`, `Scroll_Lock`, `<Super>h`, `<Super>c` — speech hotkeys opt-in via `nfua-welcome`) are
excluded from `/commands` even if present in `--hotkeys`. Refused with exit 2 (both owners named):
two rows with the same key (modifier order, aliases such
as `<Control>` = `<Primary>` and a single letter's case do not matter), a row on one of the kept
window manager keys, unknown fields, a bad accelerator or modifier, a non-boolean
`startup_notify`, a file that is not a JSON list. Without `--hotkeys` the table has no program
keys. Output is sorted (row order does not matter) and byte-reproducible.

## Autologin keyring & LightDM PAM

- **Password sign-in (`/etc/pam.d/lightdm`):** relies on `libpam-gnome-keyring` (`-auth optional
  pam_gnome_keyring.so` and `-session optional pam_gnome_keyring.so auto_start`) so entering the
  account password at LightDM creates and unlocks `~/.local/share/keyrings/login.keyring`
  automatically.
- **Autologin (`nfua-session-start`):** LightDM autologin (`lightdm-autologin`) never receives a
  password at sign-in, so `pam_gnome_keyring` cannot unlock or create `login.keyring` and the first
  app requesting Secret Service (Chrome, Brave, Discord, etc.) triggers `gcr-prompter`'s raw
  *"Choose password for new keyring"* popup. Before `xfce4-session` starts any apps,
  `nfua-session-start` checks whether LightDM autologin is active for the current user (via
  `lightdm.conf.d/*.conf` / `lightdm.conf`, with `AccountsService` fallback) and whether
  `$XDG_DATA_HOME/keyrings/login.keyring` (or any configured default/existing `.keyring`) is still
  absent. Only then does it create `keyrings/` (`0700`), a clean passwordless `login.keyring`
  (`0600`), and `default` pointing to `login` (`0600`). Existing keyrings are never modified, and
  test/automation sessions are skipped unless given both an isolated `NFUA_SYSROOT` and a non-real
  home target.

## Low-RAM start set (K6, Q3)

`/usr/libexec/nfua/nfua-session-start`, step 3 of the hook above. On MemTotal <= 4.5 GiB (4718592 kB, NFUA Startup's own
limit) and an account that never chose a start profile (`nfua-startup --profile status --json`:
`applied` null, `backups` 0, `current` full) it runs

    nfua-startup --profile apply low-ram --yes

and records the decision in `$XDG_STATE_HOME/nfua/session/low-ram.json` (`applied` or
`user-choice`; then it does nothing at later sign-ins). An apply NFUA Startup does not record as
applied writes nothing, so the next sign-in tries again. `--dry-run` prints the decision.

Why an Xsession.d hook and not an autostart entry: xfce4-session 4.20 starts all autostart
entries together and has no ordering key (its strings name only `OnlyShowIn`, `NotShowIn`,
`RunHook`, `X-XFCE-Autostart-Override`), so an autostart entry cannot run "before the residents";
NFUA Startup's switches (a `Hidden=true` entry in the account's autostart folder) only hold for
entries xfce4-session has not read yet.

**Needs from NFUA Startup (wave 1/2):** its catalog finds an item's entry only in the account's
own `~/.config/autostart` (`engine.installed()` for kind `xdg`), so on a packaged system (entries
in `/etc/xdg/xdg-nfua/autostart`) every Low-RAM item is "not installed" and the apply changes
nothing. It must treat an entry found in `$XDG_CONFIG_DIRS/autostart` as installed and switch it
off with a `Hidden=true` file of the same name in `~/.config/autostart`. The command line itself
is already non-interactive (`--yes`).

## mpv defaults (Decisions, mpv addition)

The archive's mpv package ships `/etc/mpv/mpv.conf` itself (a conffile, one line
`hwdec=vaapi`), which a second package cannot ship. As nfua-release does with base-files:
`packaging/preinst` diverts it (`dpkg-divert --rename` to
`/usr/lib/nfua-session/diverted/etc/mpv/mpv.conf`; a later mpv update writes there),
`packaging/postinst` copies `/usr/share/nfua-session/etc/mpv/mpv.conf` to `/etc/mpv/mpv.conf` and
records its checksum in `/var/lib/nfua-session` (a copy changed by hand is left alone),
`packaging/postrm` removes our copy (a hand-changed one goes to `/var/backups/nfua-session/`) and
takes the diversion back. The three files are fragments (no `#!`, no `exit`): the pipeline wraps
them and passes dpkg's arguments (`"$1"`).

## Package (K2)

`packaging/package.toml`: `nfua-session`, `all`, version from `VERSION`; Depends `xfce4-session
xfwm4 xfconf xfce4-settings python3 x11-utils xdg-utils libglib2.0-bin`; Recommends the NFUA parts it names (lock screen, startup,
theme, cursors, file dialog), mpv, the GTK portal, the fonts, the icon theme and `arc-theme`. No `[[hotkey]]`
rows of its own.

## Tests

    prlimit --core=1:1 -- timeout 600 env -u DISPLAY -u WAYLAND_DISPLAY QT_QPA_PLATFORM=offscreen bash tests/all.sh [--with-x]

Official: `nfua-shell --test session --tree <worktree>` (registered as a light
suite: no X server). `--with-x` adds the end-to-end helper and `xdg-open` / `xdg-mime` dispatch
checks on a hidden Xvfb (`:100` and up): `xfce4-mime-helper --launch FileManager` with the staged
folder before the real base `helpers.rc` opens a stand-in `nfua-explorer` with the folder argument,
and sourcing `70nfua-session-start` sets `_DT_SAVE_MODE = "xfce4"` so `xdg-open` under
`XDG_CURRENT_DESKTOP=NFUA:XFCE` dispatches via `open_xfce` / `nfua-mimeapps.list`.

Stages into a temporary folder with a fake HOME and checks every file, mode and key;
`desktop-file-validate` (the same single `DesktopNames` complaint as the archive's `xfce.desktop`),
xmllint + ElementTree for every xfconf file; the hotkey generator (rows, refusals = exit 2 with
nothing staged); mimeapps against the image's list and the apps' committed `.desktop` ids; the
portal file; mpv (values known to the installed mpv, file read without an option error); the
sign-in step against a stand-in NFUA Startup and a fake `/proc/meminfo` (`NFUA_SYSROOT`), and on
this computer's real meminfo with `--dry-run`; the Xsession.d hook (sourced with stand-ins for
both steps: order, absent / failing steps, other sessions, output kept out of the session log);
`helpers.rc` against the Explorer's committed helper entry; no `GTK_USE_PORTAL`; the look and
scale step with stand-ins (missing, failing, hanging, unparsable output; sh and bash) and with the
library's real `nfua_common.signin` (the `-dev` worktree, else main) at scale 1.5 and 2.0 on a
private bus whose xfconfd is D-Bus activated (exports, `/Xft/DPI`, scaling factor, cursor size,
`NFUA-150` / `NFUA` frame theme, the folders xfconfd was started with);
the maintainer scripts in a fake dpkg root (`DPKG_ROOT`, own database, the real `dpkg-divert`);
the xfconf merge on a private bus; the defaults against the library on main; and that the real
HOME, `/usr`, `/etc` and the dpkg diversions are unchanged. Output: PASS / FAIL lines and
`N passed, M failed`.
