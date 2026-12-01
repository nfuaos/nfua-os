# nfua-lockscreen: the lock screen of the NFUA shell (Xfce / X11)

The lock screen:
- **Lock view:** your picture with a big clock and the date. Any key, click or wheel slides it up.
- **Sign-in view:** blurred picture, round user picture, name, password box with dots and the → button, "The password is incorrect. Try again." with OK, the Caps Lock warning, ENG / УКР. Bottom right: network and power (Shut down, Restart; Sleep only when the PC can sleep). Bottom left: Other user.
- **PAM's own words:** what PAM says during a sign-in (info and error messages, for example a lockout: "The account is locked due to 3 failed logins." / "(10 minutes left to unlock)") shows under the password box; when the attempt then fails, the wrong-password view shows PAM's lines instead of "The password is incorrect. Try again." (lines said after the answer), or that text plus PAM's lines (said at the prompt). Up to 4 lines of 200 characters; cleared by OK, a new attempt or the lock view.
- **Several monitors:** xsecurelock runs one copy of the picture per monitor. Only the copy on the **primary monitor** (the one whose window holds the primary screen's centre) shows the clock and the sign-in view and talks to the auth module; the others show the picture only (blurred while the sign-in view is up) and the arrow. Details under "How it is built".
- **Shut down / Restart that do not happen:** "Shutting down" / "Restarting" stays only while `systemctl` accepted the request. A refusal (another user signed in, an inhibitor, polkit), a command that cannot run or does not answer in 30 s, or a PC still running 90 s after an accepted request puts the sign-in view back with the reason under the box for 15 s ("Couldn't shut down. Call to PowerOff failed: …"); typing works again at once.
- **Locking:** Win+L, `loginctl lock-session`, `xflock4` / Ctrl+Alt+L, an optional idle lock, and **before every sleep** (lid closed, Sleep button, idle sleep, Start ▸ Sleep) unless Power Options says "Don't require a password" on wakeup.

Design and the choice of locker: [docs/DESIGN.md](docs/DESIGN.md). Brief: the lock screen's brief in the shell's notes folder.

## How it is built (security first)

| Piece | Whose code | Job |
|---|---|---|
| `xsecurelock` 1.9.0 (package) | proven, unchanged | Grabs the keyboard and mouse, covers every window, and alone decides to unlock. |
| `authproto_pam` (xsecurelock) | proven, unchanged | Runs PAM with the service `xfce4-screensaver`, the same PAM file as before the switch. |
| `auth/auth_nfua` (C, about 400 lines; built by `build.sh` into the repo folder, git-ignored; rebuilt by the daemon start or the next lock when `auth_nfua.c` is newer) | ours | xsecurelock's auth module. It holds the typed password in locked memory, passes it to authproto_pam, and exits with exactly authproto_pam's result. It draws nothing. |
| `ui/saver_nfua` → `ui/lockui.py` (PyQt6) | ours | xsecurelock's saver module: the whole picture. It never sees the password and cannot unlock. |
| `nfua-lockscreen` (Python) | ours | Command line and daemon. It listens for logind's Lock, locks before sleep, runs the idle lock, and runs the lock runner that locks again whenever xsecurelock ends without a sign-in. |

**One picture per monitor, one of them in charge** (2026-11-27). saver_multiplex starts `saver_nfua` once per monitor, all with the same UI socket. The copy in charge (the "primary") holds an exclusive `flock` on `<UI socket>.lock` for its whole life; only that holder unlinks a stale socket, binds and listens, writes `ui-state.json`, and at its end removes the socket (only the one it bound: same inode) and `ui-state.json`. The copy on the primary monitor takes the lock at once (and retries every 0.1 s while an older copy still holds it); a copy on another monitor takes it only when nobody has held it for 3 s (the primary monitor's copy died or never started). Every other copy draws the picture and the arrow only, follows the primary's view through `ui-state.json`, and removes nothing but its own `.pid` file. Before, every copy unlinked and bound the socket path, the last one won, and when any copy ended (a monitor change restarts them all) its cleanup removed the socket the auth module was using: the next key got the plain prompt. A copy whose xsecurelock is gone (killed: the runner locks again at once) leaves at once (a pidfd on its xsecurelock) and frees the lock; the other copies follow `ui-state.json` through inotify and look at the lock every 0.1 s only in their first 5 s or while ending a stale holder, then once a second; a holder left by an earlier xsecurelock that does not leave (frozen) is ended by pid by the new primary-monitor copy after checking it is this user's `lockui.py --saver` and not under the new xsecurelock (SIGTERM, SIGKILL after 2 s). The journal says which copy is which: `lockui: saver ready … role primary|secondary (monitor index N, primary monitor)`.

**Fail-closed:**
- A UI crash leaves the screen black and locked, and xsecurelock restarts the UI.
- If the UI never starts, xsecurelock's plain password prompt takes over. A UI that is still starting (its pid file says so, for example right after waking from sleep) is waited for, at most 10 s, before that.
- An auth-module crash leaves the screen locked.
- If xsecurelock itself is killed, the screen is locked again within about 0.2 s.
- logind's "Unlock" for this session ends the lock, as xfce4-screensaver did. lightdm sends it after you signed in at the login screen (Other user), so you type the password only once. Only root or your own user can make logind send it, and your own user could already end the lock; see docs/DESIGN.md 2.5. `--status` shows `last_unlock_by` (`password` or `logind Unlock`).
- Every `XSECURELOCK_*`, `NFUA_LOCK_*`, `LD_*` and `PAM_WRAPPER*` variable from outside is removed before the lock starts.
- The password is never in argv, the environment, a file, a log or the UI.

## Lock before sleep (Require a password on wakeup)

The daemon holds a logind **delay inhibitor** for `sleep` (who `nfua-lockscreen`, `systemd-inhibit --list` shows it). When logind announces a sleep (`PrepareForSleep(true)`: lid closed, the Sleep button, an idle sleep, Sleep in a menu, `systemctl suspend`), the daemon starts the lock and closes the inhibitor only once:
1. **the lock really took**: xsecurelock ran its "locked" command, that xsecurelock still runs, and the keyboard and pointer grabs are held (a probe grab from the daemon is refused);
2. **the lock screen's picture is up**: `ui-state.json` names a live `lockui.py` under this xsecurelock and its socket exists. Otherwise systemd-sleep would freeze the picture half-started, and the key that wakes the PC would reach auth_nfua before the thawed picture listens (it used to fall back to the plain prompt then).

The wait is bounded by logind's own `InhibitDelayMaxSec` minus 0.5 s (**4.5 s** by default, read from logind at start, 0.5..8 s). At the deadline:
- lock up, picture still starting: the sleep goes on (locked; auth_nfua waits for the starting picture after the wake-up);
- lock **not** up (another program holds the keyboard or mouse): the sleep goes on too (logind would not wait longer), **loudly**: `NOT LOCKED before sleep` in the daemon's log, `last_error`, a notification. The runner is in **must-lock mode**: it never gives up, retries with backoff (0.25 s up to 2 s), and its first two attempts after each wake-up use xsecurelock's own last resort `XSECURELOCK_FORCE_GRAB=1` (it unmaps the window holding the grab, takes the grab, maps the window again; a grab on the root window, as some full-screen games take, cannot be broken this way, so it waits for that grab to end). On waking, an xsecurelock that says "locked" but holds no grab is ended so the runner locks for real.

On waking (`PrepareForSleep(false)`) the daemon takes the inhibitor again for the next sleep.

### Signals for other programs (dismiss flyouts before the lock)
An X client cannot take another client's grab, so the shell's own popups must let go themselves. The lock screen relies on, and sends, exactly these logind signals:
- **`org.freedesktop.login1.Manager.PrepareForSleep(true)`** (system bus, `/org/freedesktop/login1`): logind sends it before every sleep; the lock starts right after it.
- **`org.freedesktop.login1.Session.Lock`** (system bus, the session's object, e.g. `/org/freedesktop/login1/session/_32`): before its first xsecurelock attempt, and again at most every 2 s while xsecurelock cannot grab, the lock runner calls the method `Session.Lock` on its own session (what `loginctl lock-session` does), so logind broadcasts this signal for **every** lock, also for `nfua-lockscreen --lock` (xflock4, Ctrl+Alt+L), the idle lock and the lock before sleep. A lock that came from this signal (Win+L, `loginctl lock-session`) sends it once more; listeners must treat it as idempotent.

On either signal a shell program closes its flyouts, menus and dialogs and releases any keyboard / pointer grab within about a second (xsecurelock's own grab retries last about 1.1 s).

The switch is Power Options' **"Require a password on wakeup"** (Power Options ▸ Choose what the power buttons do; `nfua-power --set wakeup_password=on|off`, default on). The daemon reads it from Power Options' settings file (`~/.config/nfua/power/config.json`, key `wakeup_password`) at each sleep: a change applies at the next sleep, without a restart. Only an explicit off turns it off; a missing or broken file or value counts as on. With it off the inhibitor is released at once and nothing locks. `--status` shows `lock_before_sleep` (true / false) and the file it came from.

## Commands

```
nfua-lockscreen --lock        lock now
nfua-lockscreen --preview     the lock screen in an ordinary window (no grab, no password check)
nfua-lockscreen --status      JSON: settings in force, core (xsecurelock version, helpers, PAM service),
                              locked, last lock / unlock, last error, what the UI shows, installed
nfua-lockscreen --get KEY     | --set KEY VALUE | --set K1=V1 K2=V2
nfua-lockscreen --daemon      resident (started by autostart after the switch)
nfua-lockscreen --restart     restart the daemon (a lock that is up keeps running: it is its own unit)
```
Exit codes: 0 done, 1 refused or failed, 2 wrong usage. Settings live in `~/.config/nfua/lockscreen/config.json` (state in `~/.local/state/nfua/lockscreen`, runtime files in `$XDG_RUNTIME_DIR/nfua/lockscreen`; an older install's folders are copied there once and left as they are; the lifetime locks are `nfua-lockscreen-<uid>.lock` and `nfua-lockscreen-locker-<uid>.lock` only: since audit H-29 no lock of the old name is taken, a running older copy is only asked for, and a stale old-name lock file nobody holds is removed at the start). Changes apply live, even while locked. `smooth_text` takes effect at the next lock.

| key | takes | default | meaning |
|---|---|---|---|
| `background` | blue / wallpaper / picture / slideshow | blue | lock picture: built-in blue, the desktop wallpaper, one file, a folder |
| `picture` | text | "" | the picture file for `background=picture` |
| `slideshow_folder` | text | "" | the folder for `background=slideshow` |
| `slideshow_minutes` | 1..1440 | 30 | minutes between slideshow pictures |
| `signin_picture` | on/off | on | show the lock screen picture (blurred) on the sign-in screen; off = accent colour |
| `clock_24h` | on/off | on | 24-hour clock (off = 12-hour with AM/PM) |
| `show_date` | on/off | on | date under the clock |
| `user_picture` | text | ~/.face | round user picture |
| `smooth_text` | on/off | on | smooth text (off = hard pixels) |
| `show_network` | on/off | on | network icon |
| `show_power` | on/off | on | power button |
| `show_switch_user` | on/off | on | Other user (switches to the login screen) |
| `idle_minutes` | 0..720 | 0 | lock after this many idle minutes; 0 = never |
| `signin_idle_seconds` | 10..600 | 60 | back to the lock view after this long without a key |

On the sign-in view:
- **Keys:** Enter signs in, Esc goes back to the lock view, Backspace, Ctrl+Backspace / Ctrl+U clear the box. Ctrl+Shift (`ctrl-shift-layout`) or Ctrl+Tab switches the keyboard layout.
- **Mouse:** → submits the password, OK closes the wrong-password message, ENG / УКР switches the layout, the power button opens its menu, Other user goes to the login screen.

The mouse is read while xsecurelock holds the grab, and the arrow cursor is drawn by the lock screen itself. The picture is told *when* to read it by XInput 2 raw pointer events (the server sends them to every root-window listener whatever grab is active) and XKB state events (layout, Caps Lock); nothing runs on a short timer while nobody touches anything: 0 wake-ups in 10 s on the lock view and on a resting sign-in view (before 2026-11-27 an 8 ms poll: 1321 and 2704). The clock waits for the next wall-clock minute (a CLOCK_REALTIME timer, so it is right at once after a sleep), settings changes come through inotify, xsecurelock's end through a pidfd, signals through a wake-up socket. A server without XInput 2.1 falls back to the old 8 ms poll, only while the sign-in view shows.

**Other user** runs `dm-tool switch-to-greeter`: the LightDM login screen comes up on another virtual terminal, and this session stays locked behind it. That is a VT switch, which means a **display mode set**. If the screen stays black (some monitors lose a high-bandwidth link on a mode set), switch the monitor off and on (the session's own hotkeys do not run on the login screen); Ctrl+Alt+F7 goes back to the locked session. Signing in as yourself there returns to this session, and lightdm unlocks it (logind Unlock): no second password. A bare `dm-tool switch-to-greeter` typed in a terminal does **not** lock the session; the button runs it from inside a lock, so the session behind the login screen is always locked. Every click on Other user is logged in the lock's journal (`journalctl --user -u 'nfua-lockscreen-lock-*'`): `lockui: Other user clicked`, the dm-tool start and exit, then either `switched to the login screen (ttyN)` or `the login screen did NOT come up`, and then the lock screen shows "Couldn't open the sign-in screen" over the user list for 8 s. That means lightdm accepted the request but could not start the login screen's X server; its reason is in `/var/log/lightdm/lightdm.log` and `x-1.log`. Seen 2026-11-16: test Xvfbs held `:1` without a `/tmp/.X1-lock` file, so lightdm picked `:1` and its X server died at once. `--set show_switch_user=off` hides the button.

## Switch-over (the user runs this)

`<repo>` below is the folder this README is in (the lock screen's own folder).

Packages needed: `xsecurelock` (installed 2026-11-16). Nothing under `/etc` is changed. xfce4-screensaver stays installed.

1. **Trial** (switches nothing):
   ```
   python3 <repo>/install.py --trial
   ```
   The screen locks with the new lock screen 3 s later. Press a key, type your password and press Enter. A watchdog in its own systemd unit ends the trial lock after **120 s** if no sign-in came, so you cannot get stuck.
2. **Switch** (only after a passed trial):
   ```
   python3 <repo>/install.py
   ```
   It does this:
   - links `~/.local/bin/nfua-lockscreen`;
   - writes `~/.config/autostart/nfua-lockscreen.desktop`;
   - hides `~/.config/autostart/xfce4-screensaver.desktop` (`Hidden=true`);
   - sets xfconf `xfce4-session /general/LockCommand` = `~/.local/bin/nfua-lockscreen --lock`;
   - stops xfce4-screensaver with its own `--exit`;
   - starts the daemon as the user unit `nfua-lockscreen` (process name `nfua-lockscreen`);
   - an earlier install under the old name is taken over: the old command stays as a link to the new one (other apps may still call it), the old autostart file and the old unit are removed, the old daemon is ended before the new one starts.

   Win+L stays `loginctl lock-session`.
3. **Undo**, which puts every file and the xfconf value back and starts xfce4-screensaver again:
   ```
   python3 <repo>/install.py --undo
   ```
   `install.py --status` shows what is installed, and `--dry-run` shows what would be done.

   `--trial`, the switch and `--undo` refuse to run from a Claude session (any `CLAUDE*` variable while HOME is your real home) with exit 3, through the shell library's `refuse_claude_session()`; `--status` and `--dry-run` change nothing and still run there. Your own terminal and the text console are not affected.

## Package (NFUA OS; not this PC's switch-over)

`python3 <repo>/install.py --system --destdir DIR` stages the `nfua-lockscreen` package (amd64,
`packaging/package.toml`) under DIR only, the way the ISO pipeline runs it (no home folder, no
xfconf, no unit started, no trial):

| staged | what |
|---|---|
| `/usr/lib/nfua/nfua-lockscreen/` | the code (`lockscreen/`, `ui/`, `nfua-lockscreen`), without `install.py`, `build.sh`, the C source, the old-name saver, docs, tests |
| `/usr/lib/nfua/nfua-lockscreen/auth/auth_nfua` | the auth module, built from `auth/auth_nfua.c` at package time with `build.sh`'s flags |
| `/usr/bin/nfua-lockscreen` | the command |
| `/etc/xdg/xdg-nfua/autostart/nfua-lockscreen.desktop` | the daemon (`nfua-lockscreen --daemon`), NFUA session only (`OnlyShowIn=XFCE;`) |
| `/etc/pam.d/nfua-lockscreen` | the PAM service (`common-auth` + `common-account`); xfce4-screensaver, whose PAM file this PC uses, is not on the distro |

The switch-over is the NFUA session's default `LockCommand=nfua-lockscreen --lock` (nfua-session).
The packaged copy (code under `/usr/lib/nfua`) never rebuilds its auth module (no build script, no
source, a read-only folder: a missing module says "reinstall the nfua-lockscreen package") and runs
PAM with the service `nfua-lockscreen` when its file is there; a checkout (this PC) keeps
`xfce4-screensaver` and the rebuild-if-stale. `--status` says `packaged`.

**The distro's lock picture** (M3 W-DEFAULTS, 2026-11-28): the packaged copy locks over
`/usr/share/backgrounds/nfua/nfua-crimson-chevron-4k.jpg` (package `nfua-backgrounds`, a Recommends)
for an account whose config.json names no `background` (nor `picture`) of its own, while that file is
there (`settings.distro_defaults()`; `--get background` / `--status` then say `picture`). Without the
file: the built-in blue as before (and the drawing code falls back to it when the file goes away).
A checkout (this PC) never uses it: its defaults stay exactly the key table's. Test `tests/test_defaults.py`.

**Live USB session** (`boot=casper`, `nfua_common.session.is_live()`): `--lock` and `--daemon` do
nothing and exit 0 (the live user has no password), so nothing locks, before sleep neither.

## Recovery (if you are ever locked out)

1. **Plain prompt.** If the lock-screen look is broken, xsecurelock's own white-on-black password prompt appears. Your password works there.
2. **Text console.** (`<repo>` = this README's folder.) Press **Ctrl+Alt+F3**, log in with your user name and password, then run:
   ```
   python3 <repo>/install.py --undo --kill-lock
   ```
   This ends the running lock by pid (the runner first, so it cannot lock again), undoes the switch and starts xfce4-screensaver. Then press **Ctrl+Alt+F7** (or F1 / F2) to go back to the desktop, which is now unlocked.
3. **Without undoing the switch.** From the console, `kill <xsecurelock_pid>` does NOT unlock, because the runner locks again at once. Kill the runner first: its pid is `locker_pid` in `nfua-lockscreen --status`.

## Tests (only on private hidden screens, never :0)

`tests/all.sh` takes about 3 minutes. Last run: see the shell notes' handoff (2026-11-26).
- **Stand-in PAM:** libpam-wrapper plus pam_matrix with a test password. The REAL `authproto_pam` and the REAL `xsecurelock` run.
- **Sessions:** the lock tests run with no window manager, with xfwm4 and its compositor off, and with the compositor on. The daemon and installer tests run in a throwaway Xfce session with a stand-in logind on the private bus.
- **Covered:**
  - a wrong password stays locked and the right one unlocks;
  - the first letter goes into the box, Space only lifts the lock view;
  - Esc, Backspace, idle return to the lock view;
  - mouse: →, OK, the power menu, Restart (stand-in), Other user (stand-in `dm-tool`; the log lines, and a switch that did not happen: logged and the note shown);
  - **two monitors** (`xrandr --setmonitor` on the hidden screen, the primary on the right, so not saver index 0): one saver per monitor, `ui-state.json` only from the primary monitor's one, the clock only there, the other monitor follows the slide-up; the other saver ending leaves the socket (same inode) and `ui-state.json` alone; the primary killed: a saver serves again and the password unlocks through the lock screen's UI;
  - **xsecurelock killed**: its saver does not stay behind, the new xsecurelock's saver is in charge and the password goes through it; the same with the old saver frozen (ended by pid, logged);
  - **the election itself** (`saver_nfua` on plain windows): a saver off the primary monitor starts as secondary and takes over after 3 s when nobody serves; a saver on the primary monitor then stays secondary; each one ends without removing the other's files;
  - **PAM's words** with the REAL `pam_faillock` (deny=1, tally in the sandbox): the wrong view shows "The account is locked …" and the time left; the right password while locked out stays locked with that text; a plain wrong password keeps the usual words;
  - **power that does not happen**: a stand-in `systemctl` that refuses (exit 1): back to the sign-in view with "Couldn't shut down. Call to PowerOff failed: Access denied", typing works; one that says yes but nothing goes down (`NFUA_LOCK_TEST_POWER_WAIT` 2 s, test locks only): "Restarting", then "Couldn't restart. The PC is still running.";
  - Ctrl+Shift with the real `ctrl-shift-layout`, Ctrl+Tab, a click on ENG;
  - killed UI (restarted), UI that never starts (plain prompt), killed auth module, killed xsecurelock (locked again in 0.15 s);
  - hostile `XSECURELOCK_*` environment;
  - the password in no `/proc/*/environ` or `cmdline`, log or state file;
  - a stay-on-top window is fully covered;
  - another program holding the grab: the lock gives up after 10 s with exit 1 and the reason;
  - the preview holds no grab;
  - the 4K slide-up draws 21 frames in 315 ms;
  - idle cost (`idlewake`): the picture's main thread wakes at most 5 times in 10 s on the lock view and on a resting sign-in view (measured 0; the old 8 ms poll: 1321 / 2704), the pointer is still followed at once (hover in ~20 ms), Caps Lock shows through the XKB state event; without XInput 2 (`NFUA_LOCKSCREEN_TEST_NO_XI2=1`) the poll runs only on the sign-in view and clicks work; the clock's timer is a wall-clock deadline at the next minute;
  - daemon: logind Lock, logind Unlock (ends the lock, nothing left running; nothing when not locked), `--lock`, idle lock;
  - lock before sleep against the stand-in logind (with `InhibitDelayMaxUSec` 3 s, so a 2.5 s wait): the delay inhibitor is held; on PrepareForSleep(true) the lock is up before the inhibitor's fd closes; it is taken again on PrepareForSleep(false); already locked = released at once; `wakeup_password` off = released at once, no lock; a broken / missing Power Options file = on;
  - a slow lock-screen picture (1.2 s): the sleep is held until the picture listens; a stuck picture: released at the deadline, locked;
  - a stand-in xsecurelock that runs its "locked" command but grabs nothing: not counted as locked (held to the deadline, NOT LOCKED logged, `last_error`); on waking it is ended and the runner locks for real;
  - a stand-in flyout (override-redirect popup with keyboard + pointer grabs) that closes on Session.Lock: `--lock` announces Session.Lock and locks in about 0.5 s (before: no lock for 10 s); a flyout that ignores every signal: before a sleep the forced grab locks it in time;
  - a root-window keyboard grab across a sleep: released after the bounded wait, loudly; 13 s later the runner still tries (the old runner gave up after 10 s and the PC woke unlocked); the grab ends = locked at once;
  - the picture frozen (SIGSTOP) while it starts, with the REAL xsecurelock and saver: the waking key's auth_nfua waits, no plain prompt; after SIGCONT the password unlocks through the lock screen;
  - auth_nfua alone: a starting UI frozen 2 s is waited for; the wait is bounded (`NFUA_LOCK_UI_GRACE`); a stale or foreign pid file falls back at once;
  - an auth module older than its source (after an update) is rebuilt at the next lock / daemon start; an up-to-date one is left alone;
  - `build.sh` races (`tests/test_build.py`, throwaway copies of the build): 8 builds at once and builds racing the daemon's rebuild-if-stale path (`ensure_built()`) never leave a partial or broken `auth_nfua` (each build writes `auth/auth_nfua.new.<pid>` and renames it over the module only after a good build; until 2026-11-27 they shared one `auth_nfua.new` and most of them failed); a build that does not compile keeps the old module; no temp file stays;
  - the package (`tests/test_system.py`, no screen): `install.py --system --destdir` with `python3 -I -B` and a fresh HOME (nfua_common.testing.stage: nothing in HOME, the real /usr, /etc and home install folders unchanged, the layout lint), the auth module an x86-64 ELF, the autostart entry and PAM file, nothing of the switch-over / build / docs; the packaged copy's PAM service and no rebuild; the live session (`--lock` / `--daemon` exit 0, nothing locked); `install.py --status` / `--dry-run` / `--trial --dry-run` / `--undo --dry-run` print the same as before the packaging mode (6511b86);
  - install.py's gate (`tests/test_gate.py`, no screen): `--trial`, the switch and `--undo` refused with exit 3 for any `CLAUDE*` variable with the real HOME; `--status`, `--dry-run` and a test HOME pass (every step past the gate is a stub there, so nothing can run);
  - install: refused before a trial, trial (passes only on a password sign-in), switch, LockCommand, undo puts back the exact files and xfconf value, `--kill-lock`.

Other scripts:
- `tests/test_auth.py`: the auth module alone (31 checks).
- `tests/mockups.sh`: every view as a picture in `shots/mockups/` (the real drawing code with a fixed clock). Live screenshots of real locks are in `shots/live/`.
