# System Information (`nfua-msinfo`)

Read-only system information in the classic category-tree layout. Python 3 + PyQt6 on
`nfua_common` (found by `wire.py`); hardware devices come from Device Manager's `hw.py`, imported
from the folder `nfua_common.apps.folder("nfua-devmgr")` gives (or `$NFUA_DEVMGR_HOME`), never
copied or changed from here. `msinfo32` exists only as an alias of the Run box.

## Use
    nfua-msinfo                          open, or bring the open window up
    nfua-msinfo --category NAME          open at a category ("Display", "Environment Variables",
                                         or a path "System Summary > Components")
    nfua-msinfo --export FILE|- [--category NAME]   the report as text, no window
    nfua-msinfo --list | --status | --do refresh | --quit

Window: category tree (System Summary, Hardware Resources, Components, Software Environment;
39 categories), an Item / Value (or per-category columns) table, the Find bar ("Find what",
Find / Find Next, Close Find, "Search selected category only", "Search category names only"; Close Find
and Esc in the box end the search and hide the bar, Edit > Find / Ctrl+F shows it again; Copy / Select All
(menu or Ctrl+C / Ctrl+A) act on the Find box while it has the focus, else on the table rows).
Menus File (Export..., Close), Edit (Copy, Select All, Find), View (System Summary, Refresh),
Help (About). Running Tasks: right-click > Show loaded modules (shared libraries of that one
process). Follows the shell's `apps` dark / light mode live (`qmode.follow`), shared accent
check boxes; model B scaling (Qt scaling off, sizes x session scale).

## Where the values come from (no root, no network, nothing written)
`/proc` (cpuinfo, meminfo, swaps, cmdline, interrupts, ioports, iomem, dma, modules, net,
processes), `/sys` (DMI, cpufreq, SMT, efivars SecureBoot, net), `/etc/os-release`, the udev
database via `hw.py`, and read-only commands: `xrandr --current`, `lsblk -J`, `ip -o addr`,
`pactl list cards short`, `systemctl [--user] list-units / list-unit-files`, `lpstat -o`,
`coredumpctl list`, `xfce4-session --version`. `/proc/iomem` and `/proc/ioports` addresses are
zero without root: shown as "Hidden by the kernel (needs root)". SMART: needs root, said so.
Processor features (since 2026-11-26): System Summary has "Processor Features" (the
instruction set extensions all processors share, from the `flags` of `/proc/cpuinfo`: SSE ...
SSE4.2, AVX, AVX2, FMA3, AVX-512 with its parts ...), "Processor Features Missing" (which of
SSE4.2 / AVX / AVX2 / FMA3 / AVX-512 the processor lacks) and "x86-64 Level" (v1-v4 by the
psABI flag sets; below v3 it adds that programs built for x86-64-v3 (AVX2) or newer will not
start). No flags line (not x86): Not Available, nothing guessed.
The flags and the level come from the shared library (`nfua_common.cpu.parse_flags` / `x86_level`,
0.2.37 or newer, `nfua_common.require`; Wave C). Its level 1 needs the whole psABI baseline (lm,
cmov, cx8, fpu, fxsr, mmx, sse, sse2), as Programs and Features always did; this app used to count
"lm" alone. Every real x86-64 processor lists them all (this PC: x86-64-v3, unchanged); only a
made-up flag set without them now shows Not Available instead of a level.
Environment variables whose name or value looks like a secret (TOKEN, KEY, SECRET, PASSWORD,
COOKIE, AUTH, SESSION_ID, long random strings, `token=` hints, the HA token path) show
"(hidden: looks like a secret)", and a hidden value of 6+ characters is also cut out as
"(hidden)" wherever it sits inside another variable (e.g. a session id inside a path); the HA
token file is never read.
Session ids (since Wave B1, 2026-11-27): the variables of an AI assistant session (every name that
starts with `CLAUDE`, the shell's session-gate prefix) are left out of the Environment Variables
page altogether, name and value; every UUID they hold and every hidden secret value is cut out as
"(hidden)" from EVERY page, the window and `--export` alike (one place: `info.rows_of`, plus
Loaded Modules). A UUID inside a path (a per-session scratch folder in a crash path, a temp
folder of a run) is cut out too, except in device and mount paths (`/dev`, `/media`,
`/run/media`, `/mnt`, `/sys`, `/proc`, `/boot`, `/srv`: an unlabeled volume is mounted under its
UUID) and the kernel's `root=UUID=`. Also hidden now: e-mail addresses (not systemd template
units like `getty@tty1.service`), `*EMAIL*`, `*_UUID`, trace / request / invocation ids,
`BAGGAGE` / `TRACEPARENT` / `TRACESTATE`, and values with `session_id=` / `trace_id=` /
`public_key=` / `org_id=`.

## Files
`wire.py` (finds the library and Device Manager; names), `info.py` (data, no Qt), `app.py`
(window, look, icon), `run.py` (CLI), `install.py` (`~/.local/bin/nfua-msinfo`,
`nfua-msinfo.desktop`, hicolor icons; `--undo`). Settings: `~/.config/nfua/msinfo/state.json`
(the old settings folder is copied there once at the first start or install, never moved);
picture cache `~/.cache/nfua/msinfo`.

During the move to the new names `install.py` also makes the OLD command a link to
`nfua-msinfo` and hides the OLD menu entry; `--undo` puts both back exactly.

## Package (NFUA OS, M3)
`install.py --system --destdir DIR` stages the package `nfua-msinfo` (architecture all;
`packaging/package.toml` has the control fields) under DIR and nothing else (no home folder, no
settings copy, no old names): the code in `/usr/lib/nfua/nfua-msinfo/` (no tests, docs, shots,
`packaging/`, `install.py`, `LICENSE`), the wrapper `/usr/bin/nfua-msinfo`, the menu entry
`/usr/share/applications/nfua-msinfo.desktop` (the user install's keys, `Exec=nfua-msinfo`) and
the carried icon PNGs byte for byte in hicolor. Depends `nfua-devmgr`: `hw.py` is imported from
`/usr/lib/nfua/nfua-devmgr` (`nfua_common.apps.folder`). Settings are made at the first start.
The user install, `--undo` and `--status` are unchanged: `tests/system_stage_test.py` compares
them with the stored output of the commit before (`tests/data/user-install-ba1ea44.json`).

## Icons (slots, `assets/slots.json`)
| slot | where | sizes | current | origin |
|---|---|---|---|---|
| `msinfo.app` | window / taskbar / menu icon, About box | 16-256 | the user's set "Control Panel" (System Pill Variants), picture `cp-system-09-copper` (CC0; the user's pick 2026-11-20): `icons/app/` = its exact PNG per size (16-256, no 22 px) + SVG (`SOURCE.txt` = sha256 + origin), installed byte for byte (`tests/appicon_test.py`) | ours |
| `msinfo.tree-closed` | closed branch arrow of the category tree | 16 | drawn in code (`app.chevron_png`), tinted | ours |
| `msinfo.tree-open` | open branch arrow | 16 | drawn in code, tinted | ours |

A picture the user assigns to a slot (`source`) replaces the drawing; no fallback is set, so
until then the drawing stays.

## Tests
`bash tests/all.sh` (~245 checks, ~1 min): model on the stand-in machine + one read-only pass
over the real machine (no secret in the report), the window in dark and light and a live
theme-file switch (contrast >= 4.5), `fit` (window, pages and About on a hidden 1366x768 screen at 100 %), processes (status, single instance, --category hand-over,
--do refresh, --export, --quit), installer in a throwaway HOME (new names only, an old command left alone,
settings migration, exact undo), the package stage (`system_stage_test.py`: layout, files, menu entry,
icons, package.toml, the user install as before), 30 quick starts. Stand-in:
`tests/fixture.py` = Device Manager's fixture + files and `cmd/<name>.txt` outputs
(`NFUA_MSINFO_ROOT`, `NFUA_MSINFO_ENV_FILE`). Screenshots at 200 % in `shots/`.
