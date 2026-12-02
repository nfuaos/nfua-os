# nfua-greeter: the NFUA login screen for LightDM

A LightDM greeter with the look of the new lock screen (the `win10lockscreen` project). It replaces lightdm-gtk-greeter.

- **Clock view:** the lock picture with a big clock and the date. A key, click or wheel slides it up. A printable first key also goes into the password box.
- **Sign-in view:**
  - the blurred picture, a round user picture and the user's name;
  - the password box with the → button;
  - "The password is incorrect. Try again." with OK;
  - the Caps Lock warning;
  - other PAM prompts (a new password) and PAM messages (up to 4 lines under the box);
  - **PAM's reason for a failed attempt** (2026-11-27): lines PAM says after the answer, or with no prompt at all, replace "The password is incorrect. Try again." in the wrong view (Other user: the notice); lines it said at the prompt (a `pam_faillock` lockout, which still asks for the password) follow that text. Example: "The account is locked due to 3 failed logins." / "(10 minutes left to unlock)". Before, only the last line was kept and a failed answer hid it.
- **Bottom right:** ENG / УКР, which opens a layout menu, and Power: Sleep only when the PC can suspend, Shut down, Restart.
- **Bottom left:** the user list when there is more than one user, and "Other user" when LightDM asks for a user name.
- **Which user is selected first** (Wave A 2026-11-27): LightDM's select-user hint (Switch user / lock for one user), the
  autologin user while its timer runs; with more than one user: the user who signed in last by AccountsService's
  `LoginTime` (also an autologin or a sign-in through another greeter; `ldm.login_times`), then this greeter's last user
  (its cache), then the autologin user, then a user with an open session, then the list's first (before: the greeter's
  cache, else the alphabetical first). The greeter log says which and why ("pre-selected NAME (...)"). One user: unchanged.

Brief: `briefs/nfua-greeter.md` in the shell's notes. Design and the measured LightDM facts: [docs/DESIGN.md](docs/DESIGN.md). Texts for other chats: [docs/HANDOVER.md](docs/HANDOVER.md).

**When you see it.** Autologin is on, so the greeter appears only after **Sign out**, after **Switch user** (or the lock screen's **Other user**), or when a session fails. A login screen at boot needs autologin off. That is your choice, and it is not part of this project.

## How it is built

| Piece | Job |
|---|---|
| `greeter/nfua-greeter-launch` (POSIX sh) | What LightDM runs. Starts the greeter. If the greeter cannot start, exits with an error, dies, or shows nothing within 30 s, it runs **lightdm-gtk-greeter at 2x on the same LightDM connection**, so a login screen always appears. When LightDM itself ends the greeter, it passes the signal on and does not fall back. |
| `greeter/greeter.py` | The controller: talks to LightDM, holds the password, handles keys and the mouse, power, layouts. Exit 0 only after LightDM started (or returned to) a session. |
| `greeter/ldm.py` | liblightdm-gobject-1 through ctypes. No GObject introspection: `gir1.2-lightdm-1` is not installed and is not needed. |
| `greeter/view.py` | A subclass of the lock screen's `LockView`. It draws the users, prompts, notices and the layout menu. |
| `greeter/vendor/` | A **pinned copy** of the lock screen's `ui/lockui.py` + `ui/x11.py` (commit in `VENDOR.json`, made by `tools/sync-lockui.py` from its git HEAD). The lock screen project is never written. `SOURCE.txt` there says it is NFUA's own code under the Unlicense (`Licence:` line read by `nfua-shell --copyright`; not installed). |
| `greeter/conf.py` | `/usr/local/share/nfua-greeter/nfua-greeter.conf` (in the greeter's own folder, so the trial writes nothing in `/etc`). A missing or bad value means the default. |
| `install.py` | Trial, switch, undo, status (below). |

**Runs as the user `lightdm`.**
- **Reads:** only system paths: `/usr/local/share/nfua-greeter` (program, picture, settings file), the system fonts, and AccountsService pictures.
- **Writes:** only `/var/lib/lightdm/.cache/nfua-greeter` (its fontconfig file, the picture cache, the last user).

**The password:**
- It goes into one bytearray, which is handed to liblightdm as a C string and wiped after use.
- It is never in argv, the environment, a file or a log. The tests check `/proc/*/environ|cmdline` and every file of a run.
- The PAM service stays `lightdm` (common-auth + gnome-keyring), so the keyring unlocks as before.

**Power:**
- Sleep / Shut down / Restart go to logind directly (non-interactive).
- When another session is open, which is the Switch user case, logind refuses without an administrator. The gtk greeter has the same limit. The greeter then names who is signed in: "Couldn't shut down. alex is still signed in to this PC. Sign out of alex first, or shut down from its desktop." (LightDM's user list says who; without a name: "A session is still open on this PC. Sign it out first …".)

**Keyboard:**
- The greeter's X server already has us,ua + caps:menu from `/etc/X11/xorg.conf.d/00-keyboard.conf`.
- NumLock is switched on at start when `numlock=true` (default on; prefers `numlockx on` when available, with a libX11/XKB `XkbLockModifiers` fallback, fail-open and timeout-bounded; set `numlock=false` or `NFUA_GREETER_NO_NUMLOCK=1` to leave NumLock unchanged). A re-install keeps the value the installed file has.
- Ctrl+Shift switches the layout on release, as in the session.
- A click on ENG / УКР opens the layout menu.

**Scale:** `scale=auto` measures the PRIMARY output through RandR (pixels and the monitor's physical size): about 96 DPI per 100 % in 0.25 steps, 1 to 3, at least 720 logical px high; without a believable size 2 from 2000 px high, else 1 (`greeter/screens.py`). Two monitors side by side or an ultrawide stay at 100 %. The cursor is the desktop's theme NFUA-Cursors at 30 × scale px. The user `lightdm` cannot read a home folder, so when the theme is installed for one user only (`~/.local/share/icons`, `~/.icons`) and not in `/usr/share/icons` / `/usr/local/share/icons`, install.py copies it into `/usr/local/share/nfua-greeter/cursors/` (files + the relative alias links; a fresh copy at every install, removed by `--undo`). The greeter searches that folder first, then the system folders (`XCURSOR_PATH`); a theme found nowhere means the system's default cursor (logged as `cursor theme … not found`).

**Monitors** (2026-11-27): one view per screen (RandR monitors through Qt). The sign-in view sits on the **primary** monitor; every other monitor shows the picture only, blurred while the sign-in view is up. Monitors plugged in or out, another primary or a new mode (Qt's `screenAdded` / `screenRemoved` / `primaryScreenChanged` / `geometryChanged`, gathered for 150 ms) re-match the views: the sign-in view moves to the new primary monitor with its state (typed dots, prompt) and keeps the keyboard, new monitors get a picture view at the current slide, views of gone monitors are closed. The log says `screens: sign-in on NAME WxH+X+Y, N other(s)`. Before, the views were made once at the start. LightDM's reset puts every monitor back to the clock and matches the views again.

**Resettable: OFF everywhere for now** (the user, 2026-11-27: "Off everywhere for now"). The default is `resettable=false`: the greeter behaves exactly as before Wave B1 — it never calls `set_resettable`, LightDM runs the session on the greeter's own X server (no :0 → :1 move) and the greeter leaves after the session starts; `on_idle` / `on_reset` and the idle watch below are never reached (LightDM sends idle / reset only to a resettable greeter). It stays off until the shell's ":0 is the real session" assumptions are fixed: the `~/.local/bin/xdotool` input guard (blocks Claude input to :0 only), the test guards that refuse / protect :0, and the hard-coded session environment (`senv`, e.g. the taskbar's `DISPLAY=:0.0`). The code stays: `resettable=true` in `/usr/local/share/nfua-greeter/nfua-greeter.conf` turns it on (a re-install keeps the installed value), and the tests run it with `resettable=true` explicitly.

What `resettable=true` does (Wave B1, 2026-11-27): the greeter calls `lightdm_greeter_set_resettable` before it connects (liblightdm sends it with the connect message; LightDM logs `Greeter connected ... resettable=true`). What LightDM 1.32 then does, measured in `--test-mode` and in its binary:
- a sign-in at the greeter gets **its own X server** (LightDM reuses the greeter's X server only for a greeter that is not resettable): the greeter keeps its display and stays running, the session runs on the next display number. On the real seat: the greeter keeps :0 (or the display it got) and the session goes to :1 after a Sign out + sign in.
- the greeter does **not** leave after starting the session; LightDM sends `idle` once the session is active. If it left, its display would stop while still the active one and LightDM would start a second greeter (measured: two `Greeter connected`, the next sign-in broken).
- an idle greeter is shown again in two ways: **with a reset** (`on_reset`, new hints) for Lock (`lock-screen`), switch to a named user (`select-user`, pre-selected) and guest; **without any message** for switch-to-greeter (Switch user, the lock screen's Other user) and after a Sign out (`Switching to existing greeter`). So `on_idle` already makes the greeter ready for the next sign-in: secret wiped, authentication cancelled, the session-start flag cleared (else the next sign-in would not start its session), every screen on the clock, users read again (now and 3 s later; again at the next lift).
- a refreshed install (`install.py` rewrites `MANIFEST.json` / `greeter.py`) would never run while the old greeter sits idle (until the next boot). So an idle greeter checks every 30 s and leaves when its installed copy changed AND logind's session file (`/run/systemd/sessions/<id>`, `ACTIVE=0`) says it is not on the screen; LightDM then starts the new copy at the next sign-in screen (on a real seat it starts none before: the active session is the one on the foreground VT). On the screen or unknown: it stays (`the installed greeter changed; staying`).
- `resettable=false` (the default; a re-install keeps the installed value) = the behaviour before: LightDM ends the greeter and runs the session on the greeter's X server.
- Cost: the idle greeter and its X server stay in memory while a session runs (after a sign-in at the greeter; autologin starts no greeter).

## Settings: `/usr/local/share/nfua-greeter/nfua-greeter.conf` (written by install.py)

| key | default | meaning |
|---|---|---|
| `picture` | "" | lock picture (a file lightdm can read); empty = the built-in blue. install.py copies the lock screen's current picture |
| `signin-picture` | true | blurred picture behind the sign-in view (false = accent colour) |
| `clock-24h`, `show-date` | true | as the lock screen (install.py copies its values) |
| `smooth-text` | true | smooth like the lock screen; false = hard pixels |
| `scale` | auto | auto or 1 .. 4 (install.py copies `~/.config/win10shell/scale.json` when it exists) |
| `show-power` / `show-network` | true / false | power button / network icon |
| `show-users` | auto | user list: auto (more than one user), true, false |
| `numlock` | true | NumLock on at start via `numlockx on` / XKB fallback (install.py keeps the installed value) |
| `font-family` | sans-serif | interface font; install.py writes the shell's "ui" font role (the lock screen's font; Arial on this PC), found in the system fonts |
| `font-dir` | "" | an extra font folder only the greeter sees; empty = the system fonts only (install.py writes it empty; no font files are installed) |
| `cursor-theme` / `cursor-size` | NFUA-Cursors / auto | X cursor (see Scale above for where the theme comes from) |
| `idle-seconds` | 60 | back to the clock after this long without a key (10 .. 600) |
| `session` | "" | session for everyone; empty = the user's own, else LightDM's default (xfce) |
| `resettable` | false | off everywhere for now (see Resettable). true = LightDM keeps the greeter while a session runs and shows / resets it for the next sign-in (the session gets its own X server); false = LightDM ends it and starts a new one each time, the session on its X server (install.py keeps the installed value) |

Re-run `install.py --trial` or `install.py` to refresh the files, the picture, the cursor theme copy and these values. A refresh of a greeter already switched (`mode: installed`) needs no new greeter start in the log; only the first switch after a trial does.

## Switch-over (you run these in your own terminal; they use `sudo -n`)

**Why a bridge.**
- LightDM reads its configuration only when it starts. Restarting it would end your session, so it is never restarted.
- It does read a greeter's `.desktop` file each time a greeter starts, and `/usr/local/share/lightdm/greeters` comes before `/usr/share/xgreeters`.
- So the "bridge" `/usr/local/share/lightdm/greeters/lightdm-gtk-greeter-hidpi.desktop`, named like the greeter LightDM already uses, makes the running LightDM start nfua-greeter at once. Both facts were tested with the real lightdm 1.32.

1. **Trial.** It writes only below `/usr/local`: the greeter folder `/usr/local/share/nfua-greeter` (program, picture, settings) and the bridge. **Nothing under `/etc`.** `python3 <repo>/install.py --trial --dry-run` lists every root path first.
   ```
   python3 <repo>/install.py --trial
   ```
   It finishes with a self-check run as the user `lightdm`: imports, liblightdm, the font for `font-family` found by fontconfig, and the picture readable. If that fails, it removes what it just wrote.
   The bridge runs nfua-greeter. If nfua-greeter fails, it falls back to `/usr/sbin/lightdm-gtk-greeter` at the greeter's scale (`GDK_SCALE` = the settings file's `scale`, for auto the one the greeter measured, rounded to a whole number; else 1); with this PC's `scale=2` that is exactly today's `env GDK_SCALE=2` greeter.
   Then save your work and, from a terminal, run:
   ```
   dm-tool switch-to-greeter
   ```
   (or press **Other user** on the new lock screen: the same thing).
   - **What to expect.** The screen goes black for a moment. The greeter opens on another virtual terminal, which means a mode set on the 4K / 160 Hz HDMI link. Then the Windows 10 clock appears.
   - **Your desktop.** It stays open, and **unlocked**, on VT7 behind the greeter: `switch-to-greeter` does not lock it.
   - **Try:**
     1. Press a key.
     2. Type a wrong password, then OK.
     3. Try ENG / УКР and the power menu. Do not click Shut down.
     4. Sign in as **yourself** with your password: you are back on your desktop, and no second session starts.
   - If the old gray login box appears instead, nfua-greeter fell back. Sign in there, then send `install.py --status`.
   - If the screen stays black, switch the monitor off and on (the HDMI FRL case). Ctrl+Alt+F7 = back to the desktop.
   - If nothing usable appears at all: Ctrl+Alt+F3, log in, and run this one line, then Ctrl+Alt+F7:
     `sudo rm -f /usr/local/share/lightdm/greeters/lightdm-gtk-greeter-hidpi.desktop /etc/lightdm/lightdm.conf.d/60-nfua-greeter.conf`
2. **Switch.** Refused until the greeter log shows a nfua-greeter start since the trial:
   ```
   python3 <repo>/install.py
   ```
   It adds `/usr/share/xgreeters/nfua-greeter.desktop` and `/etc/lightdm/lightdm.conf.d/60-nfua-greeter.conf` (`greeter-session=nfua-greeter`), so the greeter stays after reboots. The bridge stays as well.
3. **Undo.** It removes every file of steps 1 and 2. lightdm-gtk-greeter shows at the next greeter start, with no restart:
   ```
   python3 <repo>/install.py --undo
   ```
   - `install.py --status` prints JSON:
     - `next_greeter_start`: which greeter the NEXT Switch user / Sign out runs, as the running LightDM finds it (name, file, "nfua-greeter …" or "lightdm-gtk-greeter (GDK_SCALE=2)" for a plain gtk greeter entry);
     - `after_reboot`: the same after the next boot;
     - what is installed, and whether the greeter log shows a nfua-greeter start or a fallback.
   - `--dry-run` lists every command, then every root path it would write and the folders it would create. Nothing is changed.
   - `install.py` never overwrites a file that is not its own, and it refuses to run from a Claude session: any CLAUDE* variable in its own environment or in a parent's; only `--status` and `--dry-run` are allowed there (`--trial` writes /usr/local, so it is refused too).

## Package (NFUA OS; not this PC's switch-over)

`python3 <repo>/install.py --system --destdir DIR` stages the `nfua-greeter` package (architecture all,
`packaging/package.toml`) under DIR only (no sudo, no trial, no bridge, nothing below `/usr/local`, nothing
in `/etc/lightdm`):

| staged | what |
|---|---|
| `/usr/lib/nfua/nfua-greeter/` | the same program files as this PC's install (`greeter.py`, `ldm.py`, `view.py`, `conf.py`, `xkb.py`, `screens.py`, `vendor/`), and `nfua-greeter-launch` with the package's folder and settings file put in (the only two lines that differ; its fallback to lightdm-gtk-greeter is the same code) |
| `/usr/share/xgreeters/nfua-greeter.desktop` | LightDM's greeter entry (`Exec=/usr/lib/nfua/nfua-greeter/nfua-greeter-launch`) |
| `/usr/share/lightdm/lightdm.conf.d/60-nfua-greeter.conf` | `greeter-session=nfua-greeter`; a greeter-session line under `/etc/lightdm` wins |
| `/etc/xdg/nfua/greeter/nfua-greeter.conf` | the settings (a conffile): every key at its default (`scale=auto`) except `picture=/usr/share/backgrounds/nfua/nfua-crimson-chevron-4k.jpg` (package `nfua-backgrounds`, a Recommends; M3 W-DEFAULTS: replaces the blue beams on the distro; while the file is missing the greeter draws the built-in blue and `--check` names it as a note, not an error) and `font-family` = the library's free "ui" font (Liberation Sans) |

The packaged copy (code in `/usr/lib/nfua/nfua-greeter`) reads `/etc/xdg/nfua/greeter/nfua-greeter.conf`;
this PC's copy keeps `/usr/local/share/nfua-greeter/nfua-greeter.conf` (`conf.default_path`). Depends:
lightdm, liblightdm-gobject-1-0, lightdm-gtk-greeter (the fallback), PyQt6, the library.

## Root rename (phase 4 wave 3): the old names to the new ones

This PC's login screen was installed on 2026-11-16 under the old names (`win10greeter`). One root step moves it to the new names. It is run once by the user (the coordinator's Desktop launcher):
```
sudo -n python3 <repo>/install.py --root-rename
sudo -n python3 <repo>/install.py --root-rename --undo      # back, exactly
```
`--dry-run` lists every step and changes nothing (allowed anywhere). Refused when its own environment has a CLAUDE* variable, when it is not root, and inside a test harness, unless a test root is given.

What it does, in this order (a login screen keeps working at every step):
1. Byte copies of the files it replaces or removes (`60-win10greeter.conf`, `xgreeters/win10greeter.desktop`, the bridge) go to `/usr/local/share/win10greeter/.root-rename-backup/` with `RECORD.json` (paths, modes).
2. Writes this version to `/usr/local/share/nfua-greeter/` (program, `nfua-greeter-launch`, the picture; **no font files**), and `nfua-greeter.conf` with the installed settings kept (numlock, scale, ...). `font-dir` is empty (the system fonts only), and `font-family` is the shell's "ui" role (Arial on this PC), looked up as the user who ran sudo. The old font copies stay only in the migrated folder.
3. `/usr/share/xgreeters/nfua-greeter.desktop` (new). `/usr/share/xgreeters/win10greeter.desktop` is kept, but it now runs the NEW launcher (`X-NfuaGreeter=compat`): the running LightDM read `greeter-session=win10greeter` at boot and asks for that name until the next boot. The bridge `/usr/local/share/lightdm/greeters/lightdm-gtk-greeter-hidpi.desktop` runs the new launcher too.
4. `/etc/lightdm/lightdm.conf.d/60-nfua-greeter.conf` (`greeter-session=nfua-greeter`) is written, and `60-win10greeter.conf` is removed, so exactly one greeter-session line of ours is left (checked against `lightdm --show-config`). `/etc/lightdm/lightdm.conf` and `50-local.conf` (autologin) are not touched.
5. Self-check as the user lightdm. If it fails, everything goes back at once. If it passes, `/usr/local/share/win10greeter` is renamed `/usr/local/share/win10greeter.migrated-<YYYYMMDD>` (never deleted; it keeps the byte copies).

Nothing is restarted or reloaded; LightDM is never restarted. It takes effect at the next login screen (Switch user / Sign out). A second run changes nothing. `--undo` moves the migrated folder back, puts the three files back byte for byte (same modes), and removes every new-name file. The greeter's cache `/var/lib/lightdm/.cache/win10greeter` is left alone. The new greeter reads its last user from there until it has its own.

Recovery after the rename: the same as below, with `60-nfua-greeter.conf`. Or `--root-rename --undo` from a text console.

## Recovery (if no usable login screen appears)

1. **Automatic.** The launcher runs lightdm-gtk-greeter whenever nfua-greeter fails, so you get the old login box.
2. **Back to your desktop** (Switch user case): Ctrl+Alt+F7.
3. **Text console:** press **Ctrl+Alt+F3** and log in with your user name and password. Then either:
   ```
   python3 <repo>/install.py --undo
   ```
   or, by hand:
   ```
   sudo rm -f /usr/local/share/lightdm/greeters/lightdm-gtk-greeter-hidpi.desktop /etc/lightdm/lightdm.conf.d/60-nfua-greeter.conf
   ```
   Then press Ctrl+Alt+F7 (or F1 / F2), or reboot. **Never** `systemctl restart lightdm`: it ends your session.
4. **Logs:** `sudo cat /var/log/lightdm/seat0-greeter.log` (lines `nfua-greeter:` and `nfua-greeter-launch:`).

## Commands

```
greeter/greeter.py --check                   self-check without a screen (JSON; install.py runs it as lightdm)
greeter/greeter.py --demo STATE --shot FILE  a picture without LightDM (hidden screens only)
tools/sync-lockui.py [--check]               re-pin the lock screen's look from its git HEAD / report drift
tools/sheet.py OUT DIR names...              contact sheet of pictures (offscreen)
```

## Tests: `tests/all.sh`

They run on private hidden screens only, never :0. Last run: **211 passed, 0 failed**, in about 1 minute.

- **The real LightDM.** lightdm 1.32 runs in `--test-mode` with a sandbox-only config: no `/etc/lightdm` or `/usr/share/lightdm` file is read.
  - Seat: xremote on the hidden Xvfb, or xlocal through an Xvfb wrapper that refuses `:0` and uses displays from :200 up.
  - Buses: lightdm's system and session bus are the private bus, with a stand-in AccountsService + logind (`tests/standins.py`).
  - PAM: pam_wrapper + pam_matrix, with a test password only.
- **A fake user.** `tests/fakehome.c` is an LD_PRELOAD shim, built at test time and never installed. It adds the fake user `nfuatest`: same uid, home in the sandbox.
  - Why: test-mode LightDM writes `~/.dmrc` and `~/.xsession-errors` into the home it finds in the password database, and it runs its greeter under the caller's own name.
  - Tests sign in only as `nfuatest`, so the real home is never touched.
- **Covered:**
  - the clock view and the slide-up; Space lifts it, and the first letter both lifts it and types;
  - a wrong and a right password, with a session started as `xfce`;
  - Caps Lock, Ctrl+Shift (on release), Ukrainian letters, the layout menu, Ctrl+U, Backspace, Esc;
  - the power menu: Sleep only with CanSuspend; Restart → logind Reboot; a refusal is shown in words;
  - **lockout:** the REAL `pam_faillock` (deny=1, tally in the sandbox): both lockout lines under the box, then in the wrong view after the right password, and no session; a plain wrong password keeps the usual words;
  - **monitors:** two RandR monitors on the hidden screen (`xrandr --setmonitor`, the primary on the right): the sign-in view on the primary one, the other follows the slide-up; the primary unplugged: the sign-in view and the password box move to the other monitor; plugged in again: back, with a new picture view at the current slide; the password still signs in;
  - **unit:** LightDM's reset on two offscreen screens (every screen back to the clock), PAM lines kept and shown in the wrong / notice views; set_resettable before connect (never with resettable=false), the greeter stays after starting a session, idle clears the session-start flag and the attempt;
  - **default = not resettable** (basic, switch, noreset: the greeter leaves, the session reuses its X server, Switch user starts a new greeter); with `resettable=true` explicitly: **switch_reset** (the same idle greeter shown again), **reset** (xlocal seat, two users): the session on its own X server, idle; Sign out: the same greeter shown again (no reset message), nobody signed in, the second sign-in starts a session; Lock: reset with lock-screen, back into the open session; switch-to-user: reset with select-user, that user pre-selected; one `Greeter connected` in the whole run; **idlecode:** a changed install while idle: stays with ACTIVE=1, leaves with ACTIVE=0 (stand-in logind session file), no fallback, the session keeps running, the next sign-in screen is a new greeter; **noreset:** resettable=false keeps the old behaviour (shared X server, greeter leaves);
  - two users and a user switch; Other user (user name, then password); greeter-hide-users;
  - idle back to the clock;
  - the autologin countdown, and this PC's autologin without a countdown, where the greeter asks for the password;
  - hard pixels;
  - **switch user:** the same idle greeter (same process and display) is shown again, and the same user returns to the existing session with no second session;
  - **fallback:** a broken install, missing files, a crash after connecting (LightDM accepts the second connect), a hang (watchdog), the REAL lightdm-gtk-greeter taking over, no fallback on LightDM's TERM;
  - **secrets:** the password in no `/proc` environ / cmdline, log or state file;
  - **install:** refused before a trial; the trial bridge switches the running LightDM with no restart; switch; `--status`; undo puts today's greeter back with its file byte-identical; refused over a foreign file; rollback on a failed self-check; refused from a Claude session;
  - **unit (no screen):** settings parsing, launcher logic with stand-in greeters, guards, the binding, the pinned copy.
- **Package** (`tests/test_system.py`, no screen, and the end-to-end section `package`): `install.py --system --destdir` with `python3 -I -B` and a fresh HOME (nfua_common.testing.stage: nothing in HOME, the real /usr, /etc and home install folders unchanged, the layout lint); exactly the user install's program files, the launcher differing only in its folder and settings path, the entry, the drop-in, the default settings; the packaged settings path; the staged `greeter.py --check` with the shipped settings (the distro picture not installed here: built-in blue + a note; with a stand-in picture: shown; an own missing picture is still an error; the font found); this PC's install unchanged: `--status`, `--dry-run`, `--dry-run --trial` and a real `--trial` below a test root give the same output and files as before the packaging mode (df3cc57), only `conf.py`, `greeter.py` (the note above) and the manifest's time / commit differ, and this PC's installed settings do not name the distro picture. End to end: the staged copy with the shipped settings under the real `lightdm --test-mode` comes up on the clock and signs in; with its greeter broken, the staged launcher falls back and the fallback signs in.
- **The real system is guarded** (after another project's test ran a real `--undo` on 2026-11-16):
  - `install.py` refuses every call without `--root` inside a test harness (`--status` and `--dry-run` too), and `sudo()`, the one place a sudo command line is built, refuses again;
  - every `install.py` run in the tests finds a fake `sudo` first on PATH that only records and fails, and the tests assert it was never called;
  - `tests/realguard.py` records the real `/usr/local/share/nfua-greeter`, the bridge, both xgreeters files, `60-nfua-greeter.conf` and `50-local.conf` before the first suite, and `all.sh` fails if any of them changed afterwards.
- **Pictures** of the live runs at 200 % are in `shots/live/`; the contact sheet is `shots/live-sheet.png`.
