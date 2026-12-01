# nfua-scroll: mouse wheel "lines per notch", own code (replaces imwheel)

An "N lines at a time" setting for the mouse wheel, for the whole desktop.

**Status: switched on by the user on 2026-11-16 (install.py 08:02, log-off / restart, confirmed
08:12). The patched driver is active and the guard is disarmed; imwheel's autostart entry is
`Hidden=true`. Back to the stock driver (and imwheel, if installed): `install.py --undo`.**

## Switching over

1. Run the switch in a terminal of the desktop (it asks for your sudo password once):
   `python3 <repo>/install.py`
   Nothing changes in the running session: imwheel keeps working until you log off.
2. Log off and on (or restart). **Log in within 5 minutes of the login screen appearing.**
3. Press any key and roll the wheel, then click **Keep it** in the notification,
   or run `nfua-scroll --confirm`.
   If keyboard and mouse work, nothing happens without the confirmation except that it keeps
   asking: the notification comes at each log-on and the countdown starts again at each boot,
   until you confirm. Only when no keyboard and mouse input arrives within 5 minutes does the
   original driver come back by itself and the login screen restart once; nothing else is lost
   (run step 1 again to retry).
4. Check: `nfua-scroll --status` shows `"driver": "patched"`; `nfua-scroll --selftest` counts
   notches against steps.
5. Back to imwheel and the stock driver at any time:
   `python3 <repo>/install.py --undo`
   (the stock driver is active from the next log-on).
   If the imwheel package is no longer installed, the undo still works: the stock driver comes
   back and the wheel scrolls 1 step per notch. For the old 3x wheel, `sudo apt install imwheel`
   (your step), then run `install.py --undo` once more: it shows imwheel's login entry again and
   starts it.

Details of every step, and every system path touched: "Switch, confirm, undo" below.

## How it works

- The scaling is done inside the X input driver. A small local patch
  (`driver/scroll-wheel-factor.patch`, 128 lines of diff) gives `xf86-input-libinput` one more
  device property, **"libinput Scroll Wheel Factor"** (float, default 1, vertical wheel only).
  One notch then counts as N notches: the X server itself sends N clicks to old programs and an
  N-times scroll distance to smooth-scrolling ones (Chrome, GTK, Qt). Nothing is grabbed, nothing
  is re-sent, motion and clicks are not touched.
- `nfua-scroll-watch` (C, `nfua-scroll.c`) only SETS that property:
  the rule of the ACTIVE window's class (else `lines`), 1 while Ctrl / Shift / Alt / Win is held,
  again after a mouse is plugged in or anything else changed the value. It sleeps on X events and
  an inotify descriptor; pointer motion never wakes it. It is not linked against XTest.
- Fail-safe: a supervisor process only waits for the worker. Worker dies → factor 1 (plain
  wheel) at once, new worker after 2 s, at most 5 times in 10 minutes, then it gives up with the
  plain wheel. Stopped cleanly → factor 1. Supervisor killed → the worker stops itself with
  factor 1. Stock driver without the property → plain wheel, reported in the status.
- **No answering X display at the start** (2026-11-26; sign-in while X is slow, X restarting): the worker
  used to exit 3 at once ("cannot open display") and the supervisor gave up with exit 1, so a start a moment
  too early left the plain wheel for the whole session. Now (`xwait.h`, the C form of the library's
  `x11.wait_for_display`) the worker tries XOpenDisplay every 0.25 s for up to `NFUA_DISPLAY_WAIT` seconds
  (8; 0 = one try; the first good connection is its own) and leaves with 75 when the display never
  answered, with one line `nfua-scroll: no X display :N after 8 s (...)`. The supervisor takes 75 as "not
  there yet", not as a worker death (no plain-wheel reset, not in the 5-in-10-minutes count): it starts a
  new worker `NFUA_SCROLL_DISPLAY_PAUSE` seconds later (2), at most `NFUA_SCROLL_DISPLAY_TRIES` times in a
  row (5), then exits **0** with a line (the status says why while it waits). `NFUA_SCROLL_DISPLAY_TRIES=0`
  and `-f`: exit **75** (EX_TEMPFAIL) for an outside restarter. No DISPLAY: exit 1 as before; a name that
  is not a display or a test display below :100 inside a harness (`$NFUA_HARNESS`): exit 75 at once, no
  worker. Only this user-space helper changed; the X driver and the root parts did not.
- **Re-plug count** (2026-11-27): a hierarchy event "a mouse came" marks one re-plug, and the first device scan
  that finds the property counts it, whichever event led to that scan. Before, only a property event of a not yet
  known device counted it: when the helper handled the hierarchy change while the property was missing and the
  next scan (of the following hierarchy event) already found it back, the factor was 3 again but `replugs` stayed
  unchanged (flaky `tests/hidden.py` check; forced with the stand-in's `replug-held=MS`, which does the second half
  of the re-plug under a server grab). Status counter only: the factor was always put back.
- **X gone while running**: the worker's IO error handler leaves with exit 3 and the supervisor ends with
  exit 1 (no signal, no core, nothing to reset), as before.
- **Signals in a race window** (2026-11-27): the worker sleeps in `poll()` on the X connection, a self-pipe of its
  signal handler and the settings folder, so a SIGTERM / SIGINT / SIGHUP / SIGUSR1 that comes between the
  loop's last look at its flags and `poll()` ends the wait at once (it used to wait for the next X event, on a
  quiet desktop for ever). The supervisor blocks those signals from just before `fork()` until it has noted the
  new worker's pid, so a SIGTERM in between is passed on to the worker (before, it was lost and the
  supervisor waited for ever for a worker that kept running); the worker unblocks them once its own handlers
  are set.

## Switch, confirm, undo (the USER runs these; an automation session may only use `--dry-run`)

```bash
python3 <repo>/install.py
```

Then log off and on (or restart), press a key and roll the wheel, and click **Keep it** in the
notification, or:

```bash
nfua-scroll --confirm
```

Back to imwheel and the stock driver:

```bash
python3 <repo>/install.py --undo
```

imwheel not installed any more (the package was removed after the switch): the undo does not
fail; the stock driver comes back and the wheel stays plain (1 step per notch). For the old 3x
wheel install imwheel yourself (`sudo apt install imwheel`) and run the undo once more.

What the switch does, in this order:
1. checks `driver/out/libinput_drv.so` against the installed stock file (versions of the driver
   package, X server and libinput; needed libraries; exported and imported symbols; the module's
   version record with its ABI class and version; that the control build without the patch had
   Ubuntu's own machine code). Any doubt = nothing is changed;
2. with `sudo`: copies the build and its `build-info.json` into a new root-only folder (0700, under
   `/var/lib/nfua-scroll`; a link, a FIFO or an oversized file is refused) and from then on checks and
   uses only that copy (the file in your home cannot be swapped between the check and the copy into
   place), keeps the stock driver, arms the fall-back guard, replaces the driver file;
3. home folder: links, autostart entry, `imwheel.desktop` gets `Hidden=true`.
imwheel keeps running until the log-off, so nothing changes in the running session.

**The fall-back guard** (`nfua-scroll-guard.service`, root, one shot): after the next start of an
X server with the patched driver (a process counts as the X server only when every uid of its
`/proc/<pid>/status` is 0, its `/proc/<pid>` is root's and its `exe` is the X server binary
`/usr/lib/xorg/Xorg`; a name like "Xorg" alone counts for nothing) there are 300 s (`--limit 60..3600`) to confirm. No confirmation
(also: X does not start at all, or no input at the login screen) → the stock driver is put back,
the display manager is restarted ONCE, the guard disarms itself and writes an error line
(journal tag `nfua-scroll-guard`, and `/var/lib/nfua-scroll/guard.log`). A logged-in session is
never thrown out: once the helper has seen real keyboard AND mouse events through the patched
driver it tells the guard, which then only waits for the confirmation (a new countdown starts at
the next boot while it is unconfirmed). So after the switch: **log in within 5 minutes of the
login screen appearing, press a key and roll the wheel.**

### Every system path the switch touches

| path | what |
|---|---|
| `/usr/lib/xorg/modules/input/libinput_drv.so` | replaced by the patched build (by rename; active at the next X start) |
| `/var/lib/nfua-scroll/libinput_drv.so.stock-<version>` + `.sha256` | the kept stock file |
| `/var/lib/nfua-scroll/state.json`, `guard.log` | guard state and log |
| `/usr/lib/x86_64-linux-gnu/local-patches-backup/libinput_drv.so.<version>.bak` | stock reference for `check-patches` |
| `…/libinput_drv.so.<version>.patched` | patched reference for `check-patches`: written only AFTER the confirmation, removed by a fall-back or undo |
| `/usr/local/sbin/nfua-scroll-driver` | copy of `system/nfua-scroll-driver` (the guard runs it) |
| `/etc/systemd/system/nfua-scroll-guard.service` (+ its enable link) | the guard unit, disabled again after confirmation or fall-back |
| `/run/nfua-scroll/` | `pending`, `drop/confirm`, `drop/input-seen` while a confirmation is awaited |

Home folder: `~/.local/bin/nfua-scroll`, `~/.local/bin/nfua-scroll-watch` (links),
`~/.config/autostart/nfua-scroll.desktop`, `Hidden=true` in `~/.config/autostart/imwheel.desktop`,
`~/.config/nfua/scroll/`. The undo removes the unit, the tool, the state file, the links and the
autostart entry, puts the stock driver back (checksum checked) and shows imwheel's entry again (only when imwheel
is installed; otherwise the entry stays hidden until a second undo after `sudo apt install imwheel`);
it keeps `/var/lib/nfua-scroll/` (stock copy, log) and the `.bak` reference.

### After a package update of the driver

The update puts the stock file back: the wheel is plain and `nfua-scroll --status` says
"driver without the property". Same driver version: `check-patches --fix` re-applies the
confirmed build. New version: `driver/build.sh --fetch` (new source and headers, signature-checked:
see "Build"; the patch must apply without fuzz and the control build must again equal Ubuntu's
binary), then `install.py`
(the guard is armed again). A build made for another version is refused everywhere.

## Commands

| | |
|---|---|
| `nfua-scroll --status` | JSON: `running`, `pid`, `driver` (patched / without the property), `factor`, `active_class`, `active_rule`, `steps_out_up/down`, `notches_in_up/down`, `factor_changes`, `changed_by_others`, `replugs`, `worker_restarts`, `confirm_pending`, `last_error`, `system` (driver file, guard), `settings` |
| `nfua-scroll --get KEY` / `--set KEY=VALUE …` | settings below, taken over at once |
| `nfua-scroll --rules` / `--rules add EXPR LINES\|leave` / `--rules remove EXPR` / `--rules reset` | the per-application rules (JSON list of `{"match", "lines"}`) |
| `nfua-scroll --disable` / `--enable` | plain wheel at once / back on |
| `nfua-scroll --restart`, `--quit` | user unit `nfua-scroll` / stop by pid |
| `nfua-scroll --confirm` | confirm the patched driver after the switch |
| `nfua-scroll --selftest` | a window that only counts: notches seen, steps delivered, factor set, events that are not exact |

Settings (`~/.config/nfua/scroll/config.json`; a broken file changes nothing and is reported):

| key | default | |
|---|---|---|
| `enabled` | true | false = plain wheel |
| `lines` | 3 | 1 to 10 steps per notch |
| `modifier_once` | true | 1 step per notch while Ctrl, Shift, Alt or Win is held |
| `rules` | `["^nfua-explorer$=2", "cs2\|steam_app=leave", "mpv=leave"]` | `EXPRESSION=LINES` or `EXPRESSION=leave` (= 1); extended regular expressions, no case, on class and instance of the ACTIVE window; first match wins |

The counters: `steps_out_*` are the wheel clicks the X server delivered (counted from raw
events), `notches_in_*` are those steps divided by the factor in force (the helper cannot see the
mouse itself). For a count against the real wheel use `--selftest`.

## Build

- `./build.sh`: the helper.
- `driver/build.sh [--fetch]`: the patched driver, reproducibly and without installing anything.
  Inputs in `driver/dl` (checksums in `driver/SOURCES.sha256`): Ubuntu's source of the installed
  `xserver-xorg-input-libinput` and the header packages `xserver-xorg-dev`, `libinput-dev`,
  `libudev-dev` of the installed versions, only unpacked into `driver/sysroot`.
  **Every input must have a checksum in `SOURCES.sha256`**, and only a verified `--fetch` writes them
  (`driver/fetch.py`, since 2026-11-27): the source package by `apt-get source --download-only` when apt
  has `deb-src` entries (apt checks it against its signed Sources index), otherwise over **HTTPS only**:
  the `InRelease` of the suite apt names for the installed version (`apt-cache madison`), checked with
  `gpgv` against the keyring of apt's own `Signed-By` (here `/usr/share/keyrings/ubuntu-archive-keyring.gpg`),
  then `Sources.xz` by the checksum in that signed text, then each source file by its checksum and size.
  The header packages come from `apt-get download`, each checked against the checksum in apt's signed
  package lists. Only when every file passed does anything move into `driver/dl`; any failure changes
  nothing. A build with an input that has no recorded checksum stops and says to run `--fetch` (it no
  longer records checksums of whatever it finds: no trust on first use). Overrides for another archive:
  `NFUA_SCROLL_FETCH=apt|https`, `NFUA_SCROLL_ARCHIVE` (https only) + `NFUA_SCROLL_SUITES` +
  `NFUA_SCROLL_KEYRING`. It first builds
  the source WITHOUT the patch and compares the machine code with Ubuntu's installed binary
  (identical on 2026-11-16), then builds with the patch and runs `driver/test-wheel.c` on the
  patched wheel function. `driver/out/build-info.json` records versions and checksums.

## Tests

**Real sudo only for the user's own run.** `install.py` (switch and undo) uses `sudo` only when
`real_system_refusal()` is empty: no test marker (`NFUA_HIDDEN_DISPLAY`, `NFUA_HARNESS`,
`NFUA_COMMON_HIDDEN`, `NFUA_COMMON_RESTART_TEST`, `NFUA_SCROLL_ROOT`, …),
`HOME` and `XDG_CONFIG_HOME` the account's real ones, not root, not an automation session (any marker
variable from `nfua_common.automation`; the switch,
`--undo` and `--home-only` also call `automation.refuse()` first, exit 3). Otherwise it
refuses before changing anything (home folder included), and `root_tool()` checks again right
before `sudo`. Tests run the switch and undo only against a fake root (`$NFUA_SCROLL_ROOT` inside
the hidden harness); `tests/hidden.py` proves the refusals with a stand-in `sudo` that must never be
called, and `tests/realfiles.py` snapshots the real driver, guard unit, tool, references,
the state and run folders and the real home's switch files before the suite and
compares them after it.

`tests/all.sh` (last line "N passed, M failed"): `tests/test_fetch.py` (the verified fetch and
`build.sh`'s input checks against a stand-in archive with stand-in curl / gpgv / apt: bad signature,
another suite's InRelease, changed Sources, changed or resized source files, header packages that apt's
lists do not name, http refused, the apt way; `build.sh` from a copy, stopped right after its checks),
the patched wheel function (factors 1 to 10,
10 000 notches, both directions, whole and fractional high-resolution values, no drift), rule
logic, self-test counting, the root tool against a fake root (`tests/test_root.py`: verify,
install, guard, undo with stand-in `systemctl`), and `tests/hidden.py` on a hidden X screen,
where `tests/fakedriver` plays the patched driver (Xvfb has no libinput driver). `tests/displaywait.sh`
(14 checks, its own Xvfb from :170 up, a dead display from :900 up, private runtime / config / run folders,
stand-in front end, core limit 1 byte): the start without an answering display (above), a display started
1 s late, a normal start, Xvfb killed while running.
`tests/sigwait.sh [binary]` (9 checks, own Xvfb from :200 up): test hooks honoured only with `NFUA_SCROLL_TEST=1`
pause the helper at the two race windows and say so on stderr (`NFUA_SCROLL_TEST_WAIT_DELAY_MS` before the
worker's `poll()`, `NFUA_SCROLL_TEST_FORK_DELAY_MS` between `fork()` and noting the worker); SIGUSR1 / SIGTERM sent
inside the pause are handled at once, the supervisor's SIGTERM reaches the worker. A build without the self-pipe
fails 3, one without the blocked fork window fails 1.

## Proven by the switch, and still open

Proven on 2026-11-16: the patched driver loads in the real X server (both Endgame Gear devices
carry the property, factor 3), the mouse stays flat (profile 0, 1, 0, speed 0), scrolling works
(user), the guard waited for and took the confirmation (`--confirm` 08:12:20) and disarmed.

Still open (not measured by an automation session, which may not use the real mouse):
- Exact counts with the real wheel: `nfua-scroll --selftest` shows notches against steps.
- A real re-plug of the dongle (tested on Xvfb only).
- Chrome / GTK / Qt receiving one event with N times the distance: programs that act once per wheel
  event, whatever its size, step once per notch instead of N times as with imwheel.
- The guard's fall-back path on the real system (systemd, LightDM): tested against a fake root only.

## Packaging (K1/K2)

`install.py --system --destdir DIR` builds `nfua-scroll-watch` and the patched `libinput_drv.so`
offline from `driver/dl` (with `NFUA_SCROLL_DL` override and writable `NFUA_SCROLL_WORK` /
`NFUA_SCROLL_OUT` staging into the build scratch directory) and stages:

- `/usr/bin/nfua-scroll`, `/usr/bin/nfua-scroll-watch`
- `/etc/xdg/xdg-nfua/autostart/nfua-scroll-watch.desktop`
- `/usr/lib/nfua/nfua-scroll/{nfua-scroll,nfua-scroll-watch,selftest.py,system/nfua-scroll-driver,libinput_drv.so,LICENSE,driver/LICENSE}`

`packaging/package.toml` defines the `.deb` metadata; `packaging/postinst` uses `dpkg-divert --package nfua-scroll --add --rename --divert /usr/lib/xorg/modules/input/libinput_drv.so.nfua-orig /usr/lib/xorg/modules/input/libinput_drv.so`
and symlinks it to `/usr/lib/nfua/nfua-scroll/libinput_drv.so`, and `packaging/prerm` removes the
symlink and restores the diverted original cleanly on package removal or deconfiguration.
`tests/test_system_stage.py` checks `packaging/package.toml`, offline staging, and fake-root
`postinst`/`prerm` diversion lifecycle.

## The root tool's automation-session gate (`install.py --root-tool`)

`system/nfua-scroll-driver` refuses every command that changes something (`install`, `guard`,
`restore`, `refresh-tool`; not `status`, `verify` or a `--dry-run`) when it
runs as root and this process or any parent up to pid 1 has an automation-session marker variable
(exit 3, nothing
changed): `sudo` drops those variables from the tool's own environment, the parents (sudo itself,
the shell of an agent session) keep them. A parent whose `/proc/<pid>/environ` or `status` cannot be
read refuses too (fail closed; as root every entry is readable). It loads `nfua_common.automation`
from the installed library, the checkout sibling, or the minimal bundle kept beside the dev root
helper (failing closed if unavailable). `tests/test_root.py`
checks the same verdicts as the library on stand-in process trees.

The copy the guard runs, `/usr/local/sbin/nfua-scroll-driver`, gets the gate only when it is
replaced. The user runs once (root, nothing else touched, no log-off; only while the guard is not
armed):

```bash
sudo -n python3 <apps>/nfua-scroll/install.py --root-tool          # --dry-run: only says what it would do
sudo -n python3 <apps>/nfua-scroll/install.py --root-tool --undo   # the kept old copy back, byte for byte
```

The old copy is kept in `/var/backups/nfua-scroll-tool/` (0700, the file 0600) until the undo. A
second run says "already this version". Refusals check own agent environment variables, test
markers, the library's gate (`automation.refuse()`), and non-root execution. Tests check the
gate against a stand-in `proc/` tree in the fake root (`$NFUA_SCROLL_GATE_TEST=1`,
`$NFUA_SCROLL_GATE_PID`: only as a non-root user with a fake root, it can only add refusals) and
`--root-tool` refusals as a real `install.py` subprocess.

## Verified fetch, staged install, root X server check (H4, 2026-11-27)

- `driver/build.sh --fetch`: signature-checked (see "Build"); no plain HTTP, no trust on first use. The
  checksums recorded on 2026-11-16 for driver 1.5.0-1build1 were checked against the signed archive on
  2026-11-27 (HTTPS + gpgv, a read-only fetch into a scratch folder): all five match, so
  `driver/SOURCES.sha256` is unchanged.
- `nfua-scroll-driver install` copies the build into a root-only folder before it checks anything and
  puts only that copy in place (`stage()`; no swap between the check and `put()`).
- The guard's `x_runs_patched()` counts only a root X server (`is_root_x_server()`: status uids all 0,
  `/proc/<pid>` root's, `exe` the X server binary). The owner of the files under `/proc/<pid>` alone
  would not do: any program can make them root's with `prctl(PR_SET_DUMPABLE, 0)` (checked on this PC).

**What changes for your next run:** nothing for `driver/build.sh` without `--fetch` (the recorded
checksums cover every input of 1.5.0-1build1) or for `python3 install.py` / `--undo` (the staging is
inside the root tool). `driver/build.sh --fetch` now needs `curl`, `gpgv` and the archive keyring
(all installed by default) and network access over HTTPS; it no longer downloads over plain HTTP. A
`--fetch` rewrites `driver/SOURCES.sha256` with the verified checksums of every file of the source
package (7 lines: it adds the `.dsc` and the upstream `.asc`), a harmless git change. A new driver
version without `--fetch` now stops instead of recording what it found. The installed guard tool gets
the root X server check with `sudo -n python3 <apps>/nfua-scroll/install.py --root-tool` (only while
the guard is not armed; nothing else changes, no log-off); the next switch (`install.py`) brings it too.
