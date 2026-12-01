# Task Manager (nfua-taskmgr)

The NFUA OS Task Manager for Xfce, written from scratch in C++20 + Qt 6 Widgets (dark like the other
shell apps, or a light look: Options > Theme). It is the only Task Manager here (an older
third-party one was retired on 2026-11-14; no code was taken from it).

    nfua-taskmgr              open the window; if it is open and active, close it (hotkey toggle)
    nfua-taskmgr --show [TAB] open it (processes, performance, history, startup, users, details, services)
    nfua-taskmgr --hide       close the window, keep running in the background
    nfua-taskmgr --hidden     start in the background without a window
    nfua-taskmgr --resident   autostart: the kept-ready copy as the user unit nfua-taskmgr, unless one runs
    nfua-taskmgr --quit       exit the background process
    nfua-taskmgr --restart    exit the running copy and start a new one with the window open
                              (`--restart --hidden`: in the background). See "Restart" below.
    nfua-taskmgr --status     state and every option below as JSON; read only; exit code 1 and
                              `"running":false` (with the saved options) if not running
    nfua-taskmgr --get KEY    print one option
    nfua-taskmgr --set KEY VALUE   change one option (also `KEY=VALUE`)
    nfua-taskmgr --keys [--json]   the options below as the shell's common key table (`nfua_common.cli`
                              form; `--json`: `{key: {kind, default, help, takes, min / max | choices |
                              max_length}}` in table order, for Settings' editors); read only, checked
                              before any other word: no window, no display, no running copy asked,
                              nothing read or written
    nfua-taskmgr --gpu-list [MS]   the GPUs the kernel's DRM layer shows, their sysfs numbers and (read
                              twice MS apart) per-process engine use, as JSON; read only, no window
    nfua-taskmgr --cpu-list [N]   what the CPU page reads beyond /proc/stat (hybrid core kinds, clock averages
                              per kind, package temperature and its sensor, throttle counters), N readings
                              1 s apart, as JSON; read only, no window ($NFUA_SYSROOT: a stand-in tree)
    nfua-taskmgr --disk-list   disk → mount points and the system disk (Disk 0, C:), as JSON; LUKS, LVM
                              and md volumes are followed down /sys/class/block/<dev>/slaves to the
                              physical disks; read only, no window ($NFUA_DISK_ROOT: a stand-in tree)

## Options from outside (`--status`, `--get`, `--set`)

For the Settings app, `nfua-shell` and scripts. `--set` runs the same code as the menu entry: the
running copy applies it at once, its menu check marks follow, and the settings file is saved right
away (QSettings: temp file + rename). With no copy running, `--get` / `--set` read and write
`~/.config/nfua/taskmgr/config.ini` directly. Exit 0 and the (new) value on stdout; exit 2 and one
line on stderr for an unknown key or a refused value. Editing config.ini by hand while a copy runs is
still not supported (the copy keeps its own values): use `--set`.

| Key | Values | Default | What it does |
|---|---|---|---|
| `themeMode` | follow / dark / light | follow | Options > Theme: follow the shell's dark / light switch (`~/.config/nfua/shell/theme.json`, key `apps`, live) or pin a look for this app (`white` is accepted as an alias for `light`) |
| `whiteMode` | true / false | false | older form of the same choice: true = `themeMode light`, false = `themeMode dark`; in `--status` it is the look now shown |
| `alwaysOnTop` | true / false | false | Options > Always on top |
| `minimizeOnUse` | true / false | false | Options > Minimize on use: "Switch to" (Processes row menu, Fewer details' menu and double-click) minimizes Task Manager after it activates the window (with Hide when minimized + tray icon: hides it to the tray); "Bring to front" does not |
| `hideWhenMinimized` | true / false | false | Options > Hide when minimized |
| `trayIcon` | true / false | true | Options > Show tray icon with CPU graph |
| `keepRunning` | true / false | true | Options > Keep running in the background (instant open) |
| `appHistory` | true / false | true | Options > Record app history |
| `confirmEndTask` | true / false | true | Options > Always ask before ending a task |
| `font` | an installed font family (any case), or empty | empty = the shell's UI font | Options > Font: "Shell font (FAMILY)" = empty: the `ui` role of `nfua_common.fonts` (the user's choice, a free stand-in of it, or the free default), asked in the background 0.4 s after the start through `tools/bridge.py font ui` (5 s at most; no program runs on the start path): the window opens with the library's last answer (`~/.cache/nfua/taskmgr/shell-font`), else Qt's general font, and switches when the answer differs; another family pins it. `--status` has `font` (saved) and `fontInUse` |
| `textSize` | 9, 10.5, 12 (pt) | 9 | Options > Text size |
| `netUnit` | 0 auto bits, 1 auto bytes, 2 Kbps, 3 Mbps, 4 KB/s, 5 MB/s | 0 | Options > Network units |
| `updateSpeed` | 0 high (0.5 s), 1 normal (1 s), 2 low (4 s), 3 paused | 1 | View > Update speed |
| `graphSpan` | 30, 60, 120, 300, 900 (samples: 30 s to 15 minutes at normal speed) | 60 | View > Graph time span (and footer Span pill) |
| `defaultTab` | last, processes, performance, history, startup, users, details, services | last (printed as an empty line) | Options > Set default tab |
| `searchUrl` | an http / https address with `{q}` where the search words go (at most 512 characters, no spaces), or empty | empty = the built-in default | "Search online" (Processes, Details, Startup, Services menus) opens this address with `{q}` replaced by the percent-encoded words (program name, then the row's name); the built-in default is a search engine that needs no account and keeps no profile of the user (one constant in `src/actions.cpp`; no engine is named in the menus or here). Read at every use, no restart |

true / false also as 1 / 0, on / off, yes / no. `--status` also has `running`, `pid`, `visible`, `tab`,
`rssKb`, `nice`, and the older names `speed`, `tray`. Not exposed: window size and place, columns,
sorting, folded sections, device order, drive names, GPU graph slots, group by type, kernel threads,
per-core graph (window state, changed in the window), run history, and the debug event log flag file.

## Restart

`nfua-taskmgr --restart` asks the running copy to exit and starts the new one as its own systemd user
unit under the fixed name `nfua-taskmgr`, "Task Manager (kept ready)" (`systemd-run --user --collect`; the
shell's fixed-unit table, notes/briefs/fixed-unit-names.md). It first stops and resets `nfua-taskmgr` and the
old numbered `win10taskmgr-<ms>` units of earlier versions (a separate `NFUA_TASKMGR_INSTANCE` copy gets
`nfua-taskmgr-<instance>` and leaves the old ones alone). The autostart entry runs `--resident`, which starts
the same unit at login unless a copy already answers. `--unit-plan` prints these commands as JSON (read only;
`tests/test_units.py` checks them and runs both paths against stand-in systemctl / systemd-run). The unit gets
the environment of the copy it
replaces (the login session's) minus agent variables (`CLAUDE*`, `ANTIGRAVITY_*`, `AGY_*`) and systemd's per-unit variables. So it is safe to call
from any shell or program; the caller exits 0 once the new copy answers. If nothing was running the
caller's own environment is used (minus agent variables). Without a systemd user manager (or with
`NFUA_TASKMGR_NO_UNIT=1`, and in the tests) the caller itself becomes the new copy, also without agent variables.

**No X display yet (Polish 2026-11-26).** The copy about to become the instance waits for the X display before
it builds its QApplication (`src/displaywait.*`, a C++ port of the library's `nfua_common.x11.require_display`
/ `wait_for_display`, same semantics and the same last line): only for the xcb platform (`QT_QPA_PLATFORM` unset
or naming xcb, no `-platform` saying otherwise), up to `$NFUA_DISPLAY_WAIT` seconds (default 8, 0 = off, not a
number = 8), one try every 0.25 s with a sleep in between. The first try only connects to the server's socket
(about 0.04 ms here, no X client made); later tries do the full X11 connection setup with the Xauthority cookie
(libXau, as libxcb picks it), every step with a timeout. When the display never answers (X slow at sign-in, X
restarting) or `DISPLAY` is not set: one line on stderr and exit 75 (EX_TEMPFAIL), never Qt's SIGABRT + core:

    nfua-taskmgr: no X display :0 after 8 s (cannot connect (No such file or directory)); exit 75 so it can be started again

A display that comes late: `nfua-taskmgr: display :0 answered after 1.6 s (7 tries)`. Inside a test harness
(`$NFUA_HARNESS`) a display below :100 is never tried. Offscreen / other platforms and launches that find a
running copy never wait. The wait comes before the instance lock, so it never holds up another launch. The unit
that `--restart` / `--resident` start has `RestartForceExitStatus=75`, `RestartSec=2`, `StartLimitBurst=3` in
`StartLimitIntervalSec=60`: a copy that exits 75 is started again twice (then the unit fails and is collected);
any other exit, a crash too, is not restarted, as before. The launcher waits for the answer 5 s as before, plus
those tries when the copy waits for X (`5 + 3 x wait + 2 x 2` s); a copy that answers ends the wait at once.
The autostart entry runs `--resident`, so the same unit rule covers sign-in. Suite `display` (tests/test_display.py:
dead display, unset DISPLAY, harness guard, offscreen and `-platform offscreen` without a wait, the harness
screen as before, a display that comes late with the right / a wrong cookie); the unit properties and the
launcher's wait in suite `units`.

## Install

    python3 install.py            build + install (~/.local/bin/nfua-taskmgr, nfua-taskmgr-gpu, launcher
                                  nfua-taskmgr.desktop, icon = theme name nfua-taskmgr in hicolor 16-256);
                                  hotkeys that ran the old command now run ~/.local/bin/nfua-taskmgr, a login
                                  entry moves to nfua-taskmgr.desktop (its on / off kept); none is made new
    python3 install.py --undo     exact undo through the state file (~/.config/nfua/taskmgr/install-state.json):
                                  the old names, the old binaries and the hotkeys come back
    python3 install.py --uninstall [--purge]   remove it, old names too (--purge: settings and App history)
    python3 install.py --status
    python3 install.py --switch   make it THE Task Manager: Alt+X, Ctrl+Shift+Esc, login start
                                  (done 2026-11-14 when the user said yes)
    python3 install.py --pmu-helper [--undo]   the only root part, for old Intel iGPUs (i915) only: the PMU
                                  helper in /usr/local/libexec/nfua-taskmgr with cap_perfmon=ep (run AS
                                  YOURSELF, it asks sudo itself; record ~/.local/share/nfua/taskmgr/install-root.json,
                                  a foreign file there is backed up to /var/backups/nfua-taskmgr-pmu); without an
                                  i915 card it plans and changes nothing. A failed setcap removes the file again
                                  (and puts a file backed up just then back): never a helper without its record.
                                  Refused when the run or ANY parent of this account carries an agent variable (`CLAUDE*`, `ANTIGRAVITY_*`, `AGY_*`)
                                  (the /proc PPid walk; an unreadable own parent, a loop or > 128 parents refuse).
                                  Tests: NFUA_TASKMGR_INSTALL_ROOT=<fake root> (+ NFUA_TASKMGR_INSTALL_ROOTCMD=<stand-in>
                                  that runs instead of the root commands there, e.g. a failing setcap)
    --dry-run with any of them lists what would change and changes nothing
    python3 install.py --system --destdir DIR   the package (below); refused by --pmu-helper once installed

**Rename (NFUA phase 2a, 2026-11-20).** Program, GPU helper, launcher, login entry, theme icon and window
class are `nfua-taskmgr`. Started under an old command (a leftover link), the program starts over under its
own name (`reexecUnderOwnName` in `src/main.cpp`), so process name, command line and window class are always
`nfua-taskmgr` (tests/test_app.py `old_name`).

**Clean-up (NFUA phase 4 wave 1, 2026-11-21).** Folders `~/.config/nfua/taskmgr`, `~/.local/share/nfua/taskmgr`,
`~/.cache/nfua/taskmgr`; the old `~/.config/win10taskmgr` and `~/.local/share/win10taskmgr` are copied once at the
start (`U::migrateFolders`, the library's `paths.migrate` rules: never overwritten, marked `.migrated-from`; the
config folder may already hold install.py's state file). Once the copy is there, install.py renames the old
folders `<old>.migrated-<date>`; `--undo` renames them back. Variables `NFUA_TASKMGR_<X>` (the old
`WIN10TASKMGR_<X>` still read when the new one is not set), the library's `NFUA_SHELL_*` likewise; the shell-wide
files from `~/.config/nfua/shell` once it exists, before that the old folder. Instance socket
`$XDG_RUNTIME_DIR/nfua/taskmgr/instance[-<i>].sock`; a launch that finds nobody there asks the old
`$XDG_RUNTIME_DIR/win10taskmgr[-<i>].sock` (a copy started before the clean-up), so the two never run side by side.
App history: Task Manager's own row moves from key `app:win10taskmgr` to `app:nfua-taskmgr` (both summed).
Other apps by their new command first (`U::command`: nfua-services, nfua-startup), the old one as a fallback.
Old names (wave 2c, 2026-11-21): install.py no longer makes `~/.local/bin/win10taskmgr`, `win10taskmgr-gpu` or the
hidden `win10taskmgr.desktop` (the coordinator moved them out at 10:03; Alt+X and Ctrl+Shift+Esc run nfua-taskmgr);
one still there is left alone, `--status` lists it as information only, `--undo` still puts back the state of before
the first install. It only switches off an existing real old login entry (Hidden stub), never makes one.

After changing code: `python3 install.py` then `nfua-taskmgr --restart --hidden` (or `--restart` to
open the window; a running copy keeps the old binary until then). Build by hand: `cmake -S . -B build -G Ninja && ninja -C build`.

## Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-taskmgr` (architecture amd64) under DIR and nothing
else (no home folder, no hotkey, no xfconf; `packaging/package.toml` has the control fields). It builds from this
source with CMake (Unix Makefiles: the ISO's builder tree has no ninja) in DIR's scratch folder, with the installed
paths baked in through three cache variables of `CMakeLists.txt`: `TM_APP_DIR=/usr/lib/nfua/nfua-taskmgr` (the
folder of `tools/bridge.py`, with NFUA Startup's `/usr/lib/nfua/nfua-startup` next to it),
`TM_COMMON_DIR=/usr/lib/python3/dist-packages` (the packaged library's `nfua_common/data/protected.txt`) and
`TM_PMU_HELPER=/usr/libexec/nfua/nfua-taskmgr-gpu-pmu`. Their defaults are this checkout's own layout, so the user
build is unchanged (`/usr/local/libexec/nfua-taskmgr/...`, the checkout's bridge, `nfua-common` next to it).
Staged: `/usr/lib/nfua/nfua-taskmgr/{nfua-taskmgr, nfua-taskmgr-gpu, libpath.py, tools/bridge.py}` (the GPU helper
next to the program, as `applicationDirPath` wants), `/usr/bin/nfua-taskmgr` (wrapper), the menu entry (the user
install's text with `nfua-taskmgr`), the icons of `icons/app` byte for byte, the kept-ready login entry
`/etc/xdg/xdg-nfua/autostart/nfua-taskmgr.desktop` (`nfua-taskmgr --resident`, `OnlyShowIn=XFCE;`; NFUA Startup
switches it off) and the PMU helper `/usr/libexec/nfua/nfua-taskmgr-gpu-pmu` (plan decision Q12): the package's
`packaging/postinst` runs `setcap cap_perfmon=ep` on it at configure (a failing or missing setcap prints one line and
the install goes on: Intel GPU busy time then shows a dash). `[[hotkey]]` Ctrl+Shift+Esc runs `nfua-taskmgr` (this
PC's own Alt+X is not a package default). The pipeline strips the programs (no build path is left). Where the
packaged helper exists, `install.py --pmu-helper` refuses (exit 2): the package manager owns it. The user install
(`install.py`, `--switch`, `--undo`, `--status`) is unchanged: `tests/test_system_stage.py` (suite `system stage`)
compares it with the stored reference of 1d0a4e5 (`tests/userinstall.py`, `tests/data/`).

## What is where

| File | What |
|---|---|
| `src/main.cpp` | launcher fast path (talks to the running copy over a Unix socket, replaces a frozen one), start-up |
| `src/displaywait.*` | the bounded wait for the X display before QApplication (exit 75 instead of Qt's abort; see Restart) |
| `src/sampler.*` | worker thread: /proc scan (processes), system counters; hands immutable snapshots to the window |
| `src/netacct.*` | per-process network bytes (TCP, kernel sock_diag), no root |
| `src/gpu.*`, `helper/gpuhelper.cpp`, `src/gpuwire.h` | NVIDIA readings (every NVML device, with its PCI slot) through the helper process `nfua-taskmgr-gpu` |
| `src/cpuread.*` | CPU facts beyond /proc/stat: hybrid P / E core kinds, clock averages per kind, package temperature, thermal throttle counters (`$NFUA_SYSROOT`) |
| `src/drm.*` | every GPU the DRM layer shows (sysfs), numbers of amdgpu / i915 / xe / nouveau, per-process engine use from fdinfo |
| `src/apps.*` | names, icons, resident clones (NFUA Startup catalog), session parts, grouping into Apps / Background / System processes |
| `src/xwindows.*` | taskbar windows of the X session (own xcb connection) |
| `src/procctl.*` | signals pinned to PID + start time (pidfd), group kill, priority, affinity, RealtimeKit boost, starting programs |
| `src/actions.*` | End task + confirmations, Properties, Run new task, affinity, Analyze wait chain, Restart of a clone |
| `src/proctree.*` | grouped tree model, heat-map delegate, two-line header (Processes and Users tabs) |
| `src/tab_*.cpp`, `src/tabs.h` | the seven tabs |
| `src/perfwidgets.*` | graphs, device list, memory composition bar |
| `src/history.*` | App history accounting (JSON in `~/.local/share/nfua/taskmgr/apphistory.json`) |
| `src/mainwindow.*` | menus, Fewer details, summary views, tray icon, instance socket, test hook |
| `src/theme.*` | colours of both modes (dark / light), style sheet, own pixel scaling, drawn icons, cached text; `appIcon()` = the embedded set picture |
| `appicon.py`, `icons/app/` | the app icon (slot `taskmgr.app`): the user's set "Apps & Admin Tools", picture `app-taskmgr` (CC0), the set's exact PNG per size + SVG (`SOURCE.txt` = sha256 + origin); embedded as Qt resources by CMakeLists.txt (`:/icons/app/...`, the window icon) and copied into hicolor byte for byte by install.py (`tests/appicon_test.py`) |
| `tools/bridge.py` | bridge to NFUA Startup (catalog, startup items, enable/disable, restart a clone) and the Event Viewer |
| `tests/` | everything is tested on a private X screen, see below |

Settings: `~/.config/nfua/taskmgr/config.ini` (written 2 s after a change and on SIGTERM/SIGINT/SIGHUP).
Caches: `~/.cache/nfua/taskmgr/` (clone catalog, memory module info).

## How it works

- **One process per user.** The first launch opens the window and stays loaded after the window is
  closed ("Keep running in the background", Options menu); later launches only pass a word over
  `$XDG_RUNTIME_DIR/nfua/taskmgr/instance.sock` and exit. A copy that does not answer within 2.5 s is killed
  (after checking it is really ours) and replaced. A lock file decides between simultaneous launches.
- **Every GPU** (GPU 0, GPU 1 ... in DRM card order, like Windows lists its adapters): cards are
  `/sys/class/drm/cardN` (vendor NVIDIA / AMD / Intel; simpledrm, virtio, vmwgfx, qxl, bochs ... are
  no GPU: a VM shows no GPU entry). An NVIDIA card takes the NVML device with the same PCI slot (never
  "NVML index 0"); NVML devices without a DRM card (nvidia-drm not loaded) come last. Other drivers:
  amdgpu `gpu_busy_percent`, VRAM / GTT, hwmon temperature, power, cap, fan, clocks, PCIe link; i915 /
  xe frequency and hwmon; their engine load (3D, Copy, Video Encode / Decode) is the sum of every
  readable client's fdinfo. A number the driver does not give reads "—" and its graph says
  "Not reported by the <driver> driver". The NVIDIA helper only runs when NVIDIA's own driver drives a
  GPU (audit H-19, the rule of `nfua_common.gpu.nvidia_present()`): `/proc/driver/nvidia/gpus` has an
  entry, or a card with vendor `0x10de` is bound to the driver `nvidia`. `/dev/nvidiactl` alone does
  not count (a stale device node on an Intel / AMD laptop; starting NVML there makes the kernel log
  "No NVIDIA GPU found" every time). NVIDIA-only desktops look exactly as before (one GPU 0 page, page id `gpu`;
  more GPUs are `gpu:1`, `gpu:2`; one graph-place choice for every GPU page).
- **CPU page extras (2026-11-26, laptops).** Hybrid CPUs (P + E cores, `sys/devices/cpu_core/cpus` +
  `cpu_atom/cpus`, read once): Speed "3.10 GHz P / 0.90 GHz E", the side list "13% 3.10 GHz P (91 °C)"
  over "0.90 GHz E", the Logical processors graphs labelled P0.. / E0... Any other CPU: one average as
  before. The package temperature is on the side list ("8% 4.00 GHz (45 °C)"; a narrow list drops it
  first): hwmon `coretemp` "Package id 0", `k10temp` Tdie else Tctl, else the thermal zone
  `x86_pkg_temp`; chosen once, read only while the window is open. "Throttling:" (No / Yes,
  temperature: a `thermal_throttle/*_throttle_count` rose in the last 5 s) appears only on a CPU that
  has those counters (Intel); this PC's CPU page is unchanged.
- **Laptop iGPUs (2026-11-26).** A card without `product_name` is named from its PCI ids (wake-free
  `device` / `revision`): libdrm's `amdgpu.ids`, else `pci.ids` (looked up once per card). i915 / xe:
  the video places are "Video" and "Video Enhance" (the driver has one video class for decode and
  encode), processes "GPU 0 - Video"; an actual clock of 0 (RC6) reads "Idle"; "Throttling:" from
  `gt/gt0/throttle_reason_*` (xe `tile0/gt0/freq0/throttle/`): No / Yes, power limit (PL1, PL4) /
  temperature / current limit. A power or fan graph the driver has no file for is left out. Device
  files a driver does not have are found missing once and never opened again (`DrmReader::sysText`).
- **GPU page polish (Real-Hardware pass, 2026-11-26).** GPU 0 is the card that drives the screen (`boot_vga`),
  then card order (a laptop whose dGPU is card0 lists its iGPU first). The GPUs always stand together in the
  device list, as one block where the first of them stands, whatever a saved `perf/order` or a drag says
  (`PerformanceTab::orderedIds`). An Intel chip line of pci.ids without a product name gets the name pci.ids
  gives its siblings ("8086:0166" -> "Intel HD Graphics 4000"; a small table for Sandy Bridge .. Haswell in
  `drm.cpp`), any other such line loses its trailing "Controller". A graph place the card does not report
  (power, fan, temperature, dedicated memory, engines) is left out and the others close up: the first four
  shown fill the 2 x 2 grid (an odd last one spans its row), the rest are the wide rows below, never a blank
  box; a card that reports nothing keeps one place that says so. A "Dedicated GPU memory usage" place shows
  the new **Shared GPU memory usage** graph on a card that has only shared memory (an iGPU; its top: the GTT
  total, else half the RAM); it can also be chosen in the caption menu, which lists only what the card reports.
  The device list's little graph draws the first place the card reports (a desktop's saved "power first" no
  longer leaves an iGPU's graph empty), else 3D. Tiles and rows the card does not report (dedicated memory,
  temperature, power draw, fan, PCIe link, PCIe traffic, power limit) are left out, the rest close up; one
  clock reads "1300 MHz". A sleeping card keeps what it reported while awake (asleep since it was first seen:
  everything, as dashes). NVIDIA (NVML) pages are exactly as before (`tests/gpu-layout-golden.json`).
  **Old i915 (Ivy Bridge, Haswell):** their fdinfo clients have no engine counters, so the engines come from the
  driver's PMU (`<engine>-busy`, `src/pmu.*`; wake-free): opened in the app when the kernel allows it
  (CAP_PERFMON or `kernel.perf_event_paranoid` <= 0), else through the helper `nfua-taskmgr-gpu-pmu` that
  `install.py --pmu-helper` installs with `cap_perfmon=ep` (opens only the i915 busy events of the card it is
  given, drops its capability (a refused capset / PR_SET_NO_NEW_PRIVS = "no capabilities not dropped", exit 5,
  nothing answered), answers one line of counters per request; started only while the window is
  open, ended when it closes; an "ok" without one engine, a helper that dies (EPIPE: SIGPIPE is ignored from the
  first line of `main`, also for `--gpu-list`) and the reader's destructor end its pipes and reap it at once), else none: Utilization and the list read "—", never a flat 0 %. `--gpu-list`
  shows `pmu` (perf / helper / none) and `pmuWhy` per card and `pmuHelper`. A sysctl that lowers
  `perf_event_paranoid` for every program was not taken: the helper's capability covers one small program.
- **Sleeping GPUs are never woken** (laptop dGPUs, audit H-09, 2026-11-26). Each card's
  `device/power/runtime_status` is read first (the kernel's own record, reading it does not resume the
  card; so are `vendor`, `uevent`, the driver link and `boot_vga`). While it says `suspended` /
  `suspending` (powered down) or `error` (runtime power management failed: unavailable until a reboot),
  nothing else of that card is read: no `product_name`, no PCIe link, no hwmon folder or file, no
  driver number. The card keeps the name / link read while it was awake (a card asleep since it was
  first seen is "AMD Radeon graphics" / "Intel graphics" until it wakes, then its own name is read
  without waiting for a rescan); the list says "Powered down" / "Unavailable", every number is "—"
  and every graph says so. While the window is closed the cards are rescanned only when the cardN
  entries of `sys/class/drm` change (a directory listing); open, every 10 s as before. An awake or
  `active` card (this PC's desktop card) and a card without the file are read exactly as before.
  NVIDIA GPUs (H-19): NVML's start and every query resume a sleeping GPU, so while any NVIDIA GPU's
  `runtime_status` (its card's, or `/sys/bus/pci/devices/<slot>/power/runtime_status` for a GPU of the
  driver's list without a DRM card) says it sleeps, NVML is not asked at all (no helper start, no
  query; an idle helper leaves after 20 s as before). The sleeping GPU shows "Powered down" /
  "Unavailable" with the name and driver version NVML gave while it was awake ("NVIDIA GPU" when it
  was never awake); with two NVIDIA GPUs of which one sleeps, the awake one says "Not read while
  another NVIDIA GPU is powered down". When it wakes, NVML is asked again at the next tick.
- **Per-process GPU** (GPU, GPU engine, Dedicated GPU memory columns): NVIDIA from NVML's process lists
  of the right device; other drivers from `/proc/<pid>/fdinfo/<fd>` of the user's own processes:
  `drm-engine-<name>` ns (divided by `drm-engine-capacity-<name>`), xe `drm-cycles-*` /
  `drm-total-cycles-*`, `drm-memory-vram` / `drm-resident-vram*` (Dedicated GPU memory) and the
  system memory held for the GPU, `drm-resident-system*` (i915 `system0`, xe `system`) / `-gtt` (amdgpu,
  xe), else `drm-total-system*` / `drm-memory-gtt` ("Shared GPU memory": Details column, hidden at first;
  per card the GPU page's "Shared GPU memory:" where sysfs has no GTT figure), each `drm-client-id` once per process
  (and once per card for the card totals). The busiest engine is shown with its GPU: "GPU 1 - 3D"
  (`ProcRec::gpuEngine`: low 4 bits engine, high 4 bits GPU). Which descriptors are DRM ones costs a
  readlink per descriptor (~22 ms for 15 000 here), so a process is looked at when new, 4 s later and
  then every ~30 s, spread over the ticks (~0.8 ms a tick); in between only its few fdinfo files are
  read. None of this runs without a non-NVIDIA GPU. All paths are under `$NFUA_GPU_ROOT` (else
  `$NFUA_SYSROOT`, unset = `/`, the shared stand-in layout of the shell's GPU readers).
- **Nothing slow on the GUI thread.** /proc is read by the sampler thread, the GPU by a helper
  process, kills run on a worker thread, external commands (systemctl, loginctl, the bridge) are
  asynchronous.
- **Hidden = idle.** With the window closed the sampler ticks once a minute for App history (off:
  Options > Record app history), the GPU helper exits, and the window's pixel buffer is released.
  With the tray icon on (Options > Show tray icon) the closed (or minimised) copy reads once every 2 s
  (`Core::kTrayHiddenMs`; at the update speed when that is slower; each bar is the average since the last
  reading, so no load is missed) for the icon's CPU graph and the tooltip's CPU / memory figures, and
  showing the window reads at once and goes back to the update speed (`tickMs` in the dump and
  `--status`; 1 s ticks woke the sampler and the main thread ~10 times in 10 s). It reads the GPUs only like a copy without
  it: on the App history tick (once a minute; NVML every second one) and at the first tick. In between
  no GPU file is opened and NVML is not asked (a reading every second kept a laptop's discrete GPU
  from runtime-suspending), and the tooltip has no GPU figure. One exception keeps this PC as it was:
  when GPU 0 is an NVIDIA card that drives the screen (`boot_vga` 1: awake anyway), the tooltip keeps
  its "GPU N%" and NVML is asked at every (2 s) tick (plus that card's wake-free `runtime_status`, nothing
  else). The graphs get no GPU sample for the closed time; opening the window reads every GPU at
  once. The GPU monitor thread (`gpu`) sleeps without a timeout while no helper runs (it woke every 20 s
  for ever before, also on computers without an NVIDIA GPU, which never ask it). Tests: suite gpu
  `test_tray_hidden` (counted opens + NVML calls on stand-ins), suite `idle` (counted wake-ups).
- **Changes that need root go through polkit**, never `sudo -n` (which fails silently with a password
  sudo, as on a fresh install). Run new task > "Create this task with administrative privileges" =
  `pkexec env DISPLAY=… XAUTHORITY=… [scaling / language variables] /full/path args` (the session's
  polkit agent asks for the password); pkexec's verdict comes back through a status file in
  `$XDG_RUNTIME_DIR/nfua/taskmgr/admin[-instance]/` (inotify, no polling) and a dismissed dialog (126), a
  refusal or a missing agent (127) is said in a message of its own. Services tab: system units start /
  stop / restart through the system manager's D-Bus API (`StartUnit` / `StopUnit` / `RestartUnit` with
  interactive authorization allowed: systemd asks polkit), the job's result comes from `JobRemoved`;
  a refusal or a failed job is reported. User units stay on `systemctl --user`. A Claude session
  (any `CLAUDE*` variable) is refused before pkexec or the system manager is reached; a test session
  never uses a set-user-ID pkexec and never the real system manager without a stand-in bus
  (`NFUA_TASKMGR_SYSTEM_BUS`). Read-only probes keep `sudo -n` (memory slots: `dmidecode`, wait chain:
  `cat …/syscall`) and show "not available" when it refuses; the wait chain asks it once per look.
- **Hard-pixel text.** Qt forces smoothed text under its own 200 % scaling, so the app turns Qt's
  scaling off, sets the font DPI (`QT_FONT_DPI=192`) and scales every pixel size itself
  (`Theme::P()`); programs it starts get the original environment back. `NFUA_TASKMGR_SCALE=1.5`
  overrides the detected factor.
- **Two colour sets.** `Theme::Bg`, `Theme::Text`, ... are variables; `Theme::setLight(bool)` swaps the
  whole set and `Theme::apply()` rebuilds the palette and the style sheet (its colours are `@names`
  from one table). Nothing keeps a copy of a colour: painting reads the variables, graphs keep a
  `Theme::ColorRef`. Rows with colours of their own are redone in `Tab::themeChanged()`.
- **Performance tab choices** (all saved): drag devices in the left list to reorder them; View >
  Graph time span and footer `Span:` / `Speed:` pills (30 s to 15 min, rings keep 900 samples); every GPU graph's caption is a drop-down
  and the first GPU graph is the one the left list shows; pages reflow instead of running past the
  right border (`StatPanel`, `FitLabel`). `StatPanel` picks side by side / stacked / one column from
  its width AND its contents (resize, show and every layout request), so a fresh start straight on a
  page equals the layout after a resize (before 2026-11-19 a fresh Memory page kept the arrangement
  it chose for empty values and cut them: "14.6 GB (1…").
- **Open Resource Monitor** (bottom bar, Performance tab only): starts `nfua-resmon --tab
  cpu|memory|disk|network` for the selected page (GPU: no `--tab`) with the session's environment
  (`Ctl::startDetached`); greyed with a tooltip while `nfua-resmon` is not on the PATH (looked up at
  most every 3 s).
- **Options**: Theme (Follow the shell / Dark / Light), Font, Text size (`Theme::R()` scales row heights), Network units.
- **Row actions (Wave B1, 2026-11-27).** "Open file location" asks the shell's file manager over
  `org.freedesktop.FileManager1.ShowItems` (the file selected in its folder) and waits for the answer in the
  background (8 s at most): no file manager on the bus, one that could not be started, an error or no answer
  opens the folder through `xdg-open` instead (before, the call was only queued and nothing opened without a
  file manager). "Service Host: NAME" rows (processes of a system unit) take the unit's name without its
  `.service` or `.scope` (a `.scope` lost two more letters before). **Power usage trend**: the mean of a
  group's readings while it is younger than about a minute, then the one-minute moving average as before (it
  used to start at 0 and needed minutes to reach the real level); first readings of 0 (a new process's CPU
  needs two samples) are not counted; one step per snapshot (a sort or a search no longer adds one); trends of
  groups that ended are dropped. **Network adapters**: the device list shows an adapter whose `operstate` is
  `up`, and also one whose driver keeps no link state (`unknown`: VPN and tunnel adapters) while it is switched
  on (`flags` IFF_UP) and has a carrier; loopback never. A page once shown stays, as before. This PC: the
  wired adapter as before plus its VPN tunnel.
- **Cheap refresh.** Rows are repainted only when what they show changed; child rows of a group
  exist only while the group is open; /proc files stay open per process (one `pread` per reading);
  idle processes are read every second tick, kernel threads every fourth; a full TCP socket listing
  (the kernel walks its whole table, ~24 ms here) happens only every ~30 s, in between the known
  sockets are asked directly.

## Safety (re-implemented from the retired TuxManager Classic's hardening pass)

- End task targets are pinned by PID **and** start time and signalled through a pidfd: a row that is
  stale (PID reused) is never signalled.
- Confirmations name programs, not PIDs; extra warnings for session parts / system processes, for
  Task Manager itself and for other users' processes. "Always ask before ending a task" (Options) is
  on by default; risky targets always ask.
- The protected (system) names are the library's shell-wide list `nfua_common/data/protected.txt` plus, until
  the alias package goes, its old copy `win10common/data/protected.txt` (read once at start; `$NFUA_COMMON`
  (`$WIN10COMMON` read too), else `nfua-common` next to the source folder), the same list nfua-cad and nfua-keys
  use; keys and scroll are always protected under both names; Python residents also match on their script's folder. When the file can't be read, a built-in
  copy in `criticalNames()` (src/apps.cpp) is used. `--status` shows `protected: {file, fromFile, names}`.
- Ending a group stops every member, rescans for children and new same-named processes, stops those,
  repeats, then kills (a fork bomb cannot outrun it). With a search active a group row stands for
  the shown members only. Apps with windows are asked to close first and ended 2 s later.
- The GPU is read by `nfua-taskmgr-gpu`; if it does not answer within 3 s it is killed and restarted
  (that is also the reconnect after a driver reload). The window never waits for it.
- Runs at nice -10 through RealtimeKit (`NFUA_TASKMGR_NO_BOOST=1` = off); programs it starts run at nice 0.

## Tests

    tests/all.sh            every test (~12 min)        tests/all.sh --quick   shorter measurements
    TM_BIN=build-asan/nfua-taskmgr tests/all.sh         against the ASan/UBSan build
                                                        (cmake -S . -B build-asan -G Ninja -DTM_SANITIZE=ON)

Suite `actions` (tests/test_actions.py): Minimize on use (Switch to with the option off / on, Bring to front),
"Service Host" names of a `.scope` / `.service` (the test's own dummies in stand-in cgroups), the trend's first
readings and the dropped keys of an ended group, Open file location without / with an answering / with a failing
file manager (stand-in `tests/fakefilemanager.py` on the private bus, stand-in `xdg-open`), Search online with the
default and a set `searchUrl` (+ refused values), and the network adapters of a stand-in tree (up, down, a VPN
tunnel, a switched-off / carrier-less tunnel, a loopback flag) and of this PC (read only).

Suite `privileges` (tests/test_privileges.py): Run new task with administrative privileges through the pkexec
stand-in (run with the display variables, dismissed, refused, no agent, pkexec missing, the real set-user-ID pkexec
refused in a test, a Claude session refused), system units through the stand-in system manager (StopUnit /
StartUnit / RestartUnit with the interactive flag, a unit that needs it, a polkit refusal, a failed job, user units
on `systemctl --user`, no stand-in = refused, a Claude session = refused), the wait chain asking a refusing sudo
once per look (5 threads), and a font family with "&" in Options > Font. Suite `idle` (tests/test_idle.py): the
tray copy's 5 s reading while hidden (sampler / main thread wake-ups counted), the reading at once on show, and the
GPU monitor thread that never wakes without a helper (AMD stand-in, 25 s).

Suite `gpulayout` (tests/test_gpulayout.py): the GPU page at 1.0x / 1.75x / 2.0x on stand-ins: this PC's
NVIDIA page against `tests/gpu-layout-golden.json` (recorded with the build before the GPU-page polish, 3a45815;
text metrics follow the user's font rules, which the harness copies, so the golden keeps the rendering it was
taken under (`render`: hint style, hinting, antialiasing) and a changed rendering fails one clear check per scale
instead of moved rectangles; re-record from the old build as the test's docstring says), an Intel
iGPU with a desktop's power-first graph choice, a hybrid Intel + sleeping AMD laptop with a split saved order, an
old i915 without engine counters (with and without a PMU source). The suites' private bus gets stand-ins for the
user's own shell services and every portal (`tests/privatebus.sh`: asked for, they refuse; all.sh prints the
names) and everything runs with a 1-byte core limit (2026-11-26: a test's Qt asked the portal on the private bus,
which started the live file dialog backend; it aborted without a display and reached the journal).

Each test starts its own Xvfb (`:100` and up, never `:0`–`:99`), runs under `dbus-run-session`, uses its own
XDG_CONFIG_HOME / DATA / CACHE and its own instance name, and drives the app through the test hook
(`NFUA_TASKMGR_TEST=1`, `nfua-taskmgr --test "<words>"`, JSON answers). **Only processes the tests
start themselves are signalled** (`tm-dummies`, a tame fork bomb `tm-bomb`, test windows), always
without sudo. **No test uses real root** (user rule 2026-11-16): `sudo` is a stand-in first on every
test PATH (`tests/fakesudo.py`, records the calls, answers the wait chain's `cat /proc/…/syscall`,
refuses the rest like `sudo -n`), and so is `pkexec` (`tests/fakepkexec.py`: run / dismiss / refuse /
no agent, chosen per call through a mode file; refuses by default); system units change on a stand-in
system manager on the test's private bus (`tests/fakesystemd1.py`, suites tabs and `privileges`); another user's process is the test's own dummy `tm-foreign`, shown as
root's and refused with EPERM through `NFUA_TASKMGR_TEST_FOREIGN`; services go to a fake systemctl; Startup / Restart run inside
NFUA Startup's own sandbox. Every confirmation is read and checked before it is answered, and
only answered by name. Measurements of the last run: `tests/last-measurements.json`.

Environment for tests / debugging: `NFUA_TASKMGR_INSTANCE` (separate copy), `NFUA_TASKMGR_TIMING=1`
(start-up time), `NFUA_TASKMGR_STALL_LOG=1` (GUI stalls), `NFUA_TASKMGR_NO_SUDO=1`,
`NFUA_TASKMGR_NO_GPU=1`, `NFUA_DISPLAY_WAIT` (seconds for the X display at the start; 0 = off), `NFUA_TASKMGR_SYSTEMCTL`,
`NFUA_TASKMGR_SYSTEM_BUS` (bus address of a stand-in system manager), `NFUA_TASKMGR_PKEXEC` (pkexec path; "" = not installed), `NFUA_TASKMGR_AUTORUNS`, `NFUA_TASKMGR_BRIDGE`,
`NFUA_TASKMGR_GPU_HELPER`, `NFUA_TASKMGR_GPU_TIMEOUT_MS`, `NFUA_TASKMGR_TEST_GPU_HANG_MS` /
`_HANG_FLAG` / `_GPU_LOSS`, `NFUA_TASKMGR_TEST_CRITICAL`, `NFUA_TASKMGR_TEST_FOREIGN`,
`NFUA_TASKMGR_PROTECTED_FILE` (a stand-in protected.txt; these three only with `NFUA_TASKMGR_TEST=1`),
`NFUA_TASKMGR_TEST_CGROUP` (`NAME=/system.slice/x.scope;NAME2=...`: the test's own dummies called NAME stand in for
processes of a system unit; only with `NFUA_TASKMGR_TEST=1`),
`NFUA_TASKMGR_PMU_HELPER` (only with `NFUA_TASKMGR_TEST=1`: a stand-in PMU helper, `tests/fakepmu.py`, fault modes
`TM_FAKE_PMU_MODE=empty|die|linger`; `build/libtm-capfail.so` makes the real helper's capability drop fail),
`NFUA_GPU_ROOT` (a stand-in sys / proc / dev tree for the GPU reader), `NFUA_SYSROOT` (a stand-in tree
for the CPU reader: proc/cpuinfo, proc/stat, sys/devices/cpu_*, sys/class/hwmon, sys/class/thermal,
sys/devices/system/cpu; also the GPU reader's root without `NFUA_GPU_ROOT`; suite `cpu`; and, when the tree has a
`proc/net/dev`, the network adapters' `proc/net/dev` + `sys/class/net`; suite `actions`), `TM_OPEN_LOG` +
`TM_OPEN_PREFIX` with `LD_PRELOAD=build/libtm-opencount.so` (tests/opencount.c: every open under the
prefix with its errno, failed ones too: proves a missing file is not polled), `NFUA_TASKMGR_TEST_DRM_STEPS`
(`--gpu-list` runs the reader step by step, `o` open / `h` hidden, 12 simulated seconds apart, `w` = wait for the
test to remove `$NFUA_GPU_ROOT/step-wait`; only with `NFUA_TASKMGR_TEST=1`), `NFUA_TASKMGR_TEST_NVML` +
`TM_FAKE_NVML` (the helper loads the stand-in NVML `build/libtm-fakenvml.so` with the devices of a text
file; only with `NFUA_TASKMGR_TEST=1`; `TM_FAKE_NVML_LOG` = a file the stand-in notes each NVML start /
query in, so a test proves NVML was not asked while a GPU sleeps).

## Known limits

- Network per process counts TCP only (the kernel keeps no per-socket counters for UDP, so QUIC /
  games / DNS are missing), only for the user's own processes, and connections shorter than the gap
  between two full listings (up to ~30 s on this PC) can be missed.
- Disk per process is shown for the user's own processes only (others need root).
- Non-NVIDIA GPUs: engine load counts only clients the user can read (other users' processes are
  missing from the card totals; amdgpu's `gpu_busy_percent` is the whole card). A process that opens
  the GPU later than ~5 s after its start is noticed within ~30 s. i915 / xe report no VRAM numbers
  here, "PCIe traffic" exists only for NVIDIA. An Intel iGPU has no power or temperature file of its own
  (its power is the RAPL `uncore` domain, root-only, and leaves out the media engine): none is shown.
- Sleeping GPUs: the status is read just before the numbers; a card that suspends between the two reads
  is woken once by that tick (the kernel offers no read-if-awake for sysfs files); the same holds for an
  NVIDIA GPU that suspends between the status read and the NVML request. While an NVIDIA GPU is awake,
  NVML is asked every second with the window open (as before), which can keep the GPU from suspending
  while the window is open; closed (tray icon or not), it is asked every two minutes, unless it is GPU 0
  and drives the screen (see "Hidden = idle"). Not checked on a real laptop yet.
- Intel iGPU busy % comes from the clients' fdinfo only. The i915 PMU (`i915/rcs0-busy/`, system-wide)
  would give the whole engine, other users and old submission paths included, but `perf_event_open` of
  it needs CAP_PERFMON or `kernel.perf_event_paranoid` <= 0 (Ubuntu's default is 4): not used.
- GPU "Copy" is NVIDIA's memory-controller utilisation (the closest thing to Windows' Copy engine);
  "Shared GPU memory" does not exist with NVIDIA's Linux driver. Per-process GPU load is refreshed every
  3 s, per-process GPU memory every 6 s (the driver calls are expensive).
- Hybrid CPUs, CPU temperatures other than this PC's k10temp, throttle counters, Intel / AMD iGPU names,
  shared memory, video engines, the idle clock and throttle reasons are tested on stand-in trees only:
  not checked on a real laptop yet. The hybrid clock split itself was checked on a 12-core laptop
  (2026-11-22, before the merge).
- Analyze wait chain reads other processes' current system call; for processes that are not
  children this needs `sudo -n` (ptrace_scope = 1), read-only; with a password sudo the threads say
  "details not available" (sudo is asked once per look, each refusal is a line in the auth log).
- Run as administrator and system service changes were tested with stand-ins only (pkexec, the system
  manager); the real polkit dialog is never shown by a test.
- Users tab: "Sign out" only for the own session (`xfce4-session-logout --logout`).
