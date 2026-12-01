# Resource Monitor (`nfua-resmon`)

NFUA OS program: how programs use the processor, memory, disks and network, live and per
process. Opened from the Task Manager's Performance tab ("Open Resource Monitor"). Python 3 +
PyQt6 on the shared library `nfua_common`. Read only, except the process actions below.

    nfua-resmon [--tab overview|cpu|memory|disk|network]
    nfua-resmon --list --json [--tab TAB[,TAB]] [--interval S] [--filter PID,...]
    nfua-resmon --plan end|end-tree|suspend|resume PID          dry run (JSON)
    nfua-resmon --end PID | --end-tree PID | --suspend PID | --resume PID [--yes]
    nfua-resmon --status | --get KEY | --set KEY=VALUE | --do refresh | --quit | --version

## Tabs

Every tab: collapsible sections left (click a header), graphs right (Views: Large / Medium /
Small). The tick box in front of a process filters every other table of every tab to the
ticked processes ("Filtered by ..." in the section headers); ticked processes stay on top.

| tab | sections | graphs |
|---|---|---|
| Overview | CPU (processes), Disk (processes with disk bytes), Network (per process and address), Memory | CPU, Disk, Network, Memory (hard faults) |
| CPU | Processes, Services (systemd units from the cgroups), Associated Handles (open fds of ticked processes; search box = which process holds this file), Associated Modules (mapped libraries, version from the name) | CPU total, service CPU, one per core |
| Memory | Processes (hard faults, commit, working set, shareable, private), Physical Memory bar | used physical memory, commit charge, hard faults |
| Disk | Processes with disk activity, Disk Activity per file, Storage (mounts: active time, free, total, queue) | disk total, queue length per disk |
| Network | Processes with network activity, Network Activity per address, TCP Connections (loss, latency), Listening Ports (firewall status) | network total, TCP connections, each adapter |

Click a row to select it (whole row, Up / Down move it; the tick box is separate: a click on
the row ticks nothing). Right-click a process row, or press the Menu key: the row is selected,
then the menu: End Process, End Process Tree, Analyze Wait Chain, Suspend, Resume (a process
that is gone: every entry greyed).

Monitor > Stop Monitoring stops the 1 s reads; the window keeps working on the last data: tabs,
ticked-process filters and sections are drawn from it (a tab whose data was never read since the stop
gets one read), F5 / Monitor > Refresh / `--do refresh` reads once and monitoring stays stopped. The
first window is 1080 x 660 at 100 % (fits a 1366x768 screen over the taskbar).

View > Theme: Follow the Apps Setting (default) / Light / Dark (`--set theme=follow|light|dark`, also to a
running window: applied and saved;
`--status` reports `theme` and `theme_setting`). Light is the classic look: white lists, light
grey section bars, green (activity) and blue (second measure) lines on black graphs. Dark keeps
the Task Manager's Performance colours.

## Where the numbers come from (no root)

| what | source | limits |
|---|---|---|
| CPU, threads, hard faults | `/proc/<pid>/stat` | |
| commit / working set / shareable / private | `/proc/<pid>/statm` (commit = data + stack) | |
| disk bytes per process | `/proc/<pid>/io` read_bytes / write_bytes | other users' processes: not readable (counted as denied) |
| disk activity per file | file position (`fdinfo` pos) of open files of busy processes | positioned (pread / pwrite) and mapped I/O not seen; own processes only |
| per-disk active time, queue, response | `/proc/diskstats` | |
| physical memory bar | `/proc/meminfo`; installed = module sizes (`$NFUA_RESMON_DMI`, a `dmidecode -t 17` text) else usable memory rounded up to 2 GiB, capped by the memory blocks | the module table is root-only: "Installed (est.)" |
| TCP connections, listening ports | `/proc/net/tcp*`, `udp*` (every 5 s) | |
| bytes / latency / loss per connection | exact `sock_diag` lookups of the established sockets (tcp_info) | TCP only; UDP has no byte counts |
| socket -> process | `/proc/<pid>/fd` links, rescanned only for processes that used CPU | other users' sockets: "Access denied" |
| services | `/proc/<pid>/cgroup` + the unit file's Description= | |
| wait chain | `task/*/stat`, `wchan`, `syscall` (own children / ptrace rules), the other end of a pipe or socket | the system call of most processes is not readable for a normal user |
| firewall status | the firewall app's `--list --json` (read only, every 30 s, off the window's thread) | |

A root helper would add: other users' disk / handle / socket details, per-file activity for
every process (fanotify), the system call of every thread.

## Safety

* Signals by pid only, start time checked right before sending (a reused pid is never hit).
* Protected names (`nfua_common.protected`) and Resource Monitor itself: red warning + confirm
  (command line: `--yes`). Hard blocks: pid 1, kernel threads.
* A Claude session (any `CLAUDE*` variable) changes nothing: menu entries greyed, the command
  line refuses; `--list --json` and `--plan` work.
* Inside a test harness only processes carrying `NFUA_RESMON_STANDIN` in their environment may
  be signalled.

## Cost (hidden 4K screen at 200 %, ~260 processes; `tests/perf_test.py`)

CPU of one core while open (quiet, ~260 processes): Overview 1.8 %, CPU 1.2 %, Memory 0.8 %, Disk 1.0 %, Network 1.2 %;
minimised: system totals only (< 1 ms a second), no table or graph work. RSS about 110 MB.
The test splits the cost with a calibration probe (`tests/calib_probe.py`, the same sampler
ticks in its own process in the same seconds): GUI part (window - probe) < 2.2 %, data part
< 3.0 ms per tick per 100 processes, whole window < 3.0 % x processes / 300; so other suites'
load and process count do not fail it, while a GUI or sampler regression still does.

## Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-resmon` (architecture all) under DIR and nothing else
(no home folder; `packaging/package.toml` has the control fields): the code in `/usr/lib/nfua/nfua-resmon/` (no
tests, shots, docs, installer), `/usr/bin/nfua-resmon`, the menu entry with one action per tab (the user install's
keys, `Exec=nfua-resmon [--tab T]`) and the icon (slot `resmon.app`) drawn off screen in each hicolor size, the
same bytes on every build. No autostart (on demand). Depends python3-pyqt6 (everything else is read from /proc);
Recommends nfua-firewall (the Listening Ports firewall column). The user install (`install.py`, `--undo`,
`--status`) is unchanged (checked old vs new in one fake HOME: the same 12 files, the same bytes but the HOME
path). Test: `tests/test_system_stage.py` (step `stage` of `tests/all.sh`).

## Files

| file | what |
|---|---|
| `run.py` | command line, single instance hand-over |
| `nfua_resmon/procfs.py`, `sampler.py`, `sockets.py`, `details.py` | the data (standard library only) |
| `nfua_resmon/actions.py` | signals, gate, fence |
| `nfua_resmon/listing.py`, `firewall.py` | `--list --json`, firewall status |
| `nfua_resmon/ui/` | window: `app.py`, `tabs.py`, `table.py` (model + row painter), `graph.py`, `look.py` |
| `assets/slots.json` | icon slots |
| `install.py` | launcher `~/.local/bin/nfua-resmon`, menu entry with one action per tab, icon from the slot; `--status`, `--undo` |
| `tests/calib_probe.py` | perf test's calibration probe |
| `tests/all.sh` | every test, through the harness (`ONLY=sampler,model,live,actions,dark,light,fit,install,signals,perf,quick`; `fit` = every tab and the wait chain on a hidden 1366x768 screen at 100 %) |
