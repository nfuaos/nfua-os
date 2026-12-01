"""Tab 1 (part A): Invisible/stuck GPU processes, orphaned Wine/Proton leftovers, laptop high-wakeup drain,
and strictly gated Close Cleanly (SIGTERM only).
"""
import ctypes
import ctypes.util
import os
import re
import signal
import subprocess
import time

from nfua_common import hw, protected, x11

from . import safety, settings, sysroot

_WINE_HELPERS = frozenset({
    "wineserver", "explorer.exe", "xalia.exe", "tabtip.exe", "services.exe",
    "plugplay.exe", "svchost.exe", "rpcss.exe", "wineboot.exe", "wine64", "wine",
})

_ENCODER_COMMS = frozenset({
    "ffmpeg", "obs", "obs-ffmpeg-mux", "gpu-screen-reco", "gsr-kms-server",
    "handbrake", "ghb", "blender", "kdenlive", "shotcut", "davinci", "resolve",
})

_SYSTEM_ALLOW_COMMS = frozenset({
    "xorg", "x", "xfwm4", "xfce4-session", "xfsettingsd", "xfdesktop", "xfconfd",
    "pipewire", "pipewire-pulse", "wireplumber", "pulseaudio", "dbus-daemon", "dbus-broker",
    "systemd", "gnome-keyring-d", "xsecurelock", "steam", "steamwebhelper",
})

_GPU_WORKER_FLAGS = (
    "--type=gpu-process",
    "--type=renderer",
    "--type=utility",
    "--type=zygote",
    "--type=broker",
)
_GPU_WORKER_COMMS = frozenset({"webkitgpuprocess", "webkitwebprocess", "webkitnetworkprocess"})
_SNI_ITEM_RE = re.compile(r"'([^']+)'")


def _mapped_window_pids():
    """Return set of PIDs owning at least one mapped/client X11 window (via nfua_common.x11)."""
    pids = set()
    try:
        with x11.Display() as d:
            if not d.ok:
                return pids
            for wid in d.cardinals(d.root, "_NET_CLIENT_LIST"):
                wp = d.cardinals(wid, "_NET_WM_PID")
                if wp and wp[0] > 0:
                    pids.add(int(wp[0]))
    except Exception:
        pass
    return pids


def _xembed_tray_pids():
    """Return PIDs owning XEmbed system tray icons (_NET_SYSTEM_TRAY_S0 children)."""
    pids = set()
    if not x11.platform_is_x11():
        return pids
    try:
        lib_name = ctypes.util.find_library("X11") or "libX11.so.6"
        lib = ctypes.CDLL(lib_name)
        lib.XGetSelectionOwner.restype = ctypes.c_ulong
        lib.XGetSelectionOwner.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        lib.XQueryTree.restype = ctypes.c_int
        lib.XQueryTree.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)), ctypes.POINTER(ctypes.c_uint),
        ]
        lib.XFree.argtypes = [ctypes.c_void_p]
        with x11.Display() as d:
            if not d.ok:
                return pids
            tray_atom = d.atom("_NET_SYSTEM_TRAY_S0")
            owner = lib.XGetSelectionOwner(d.d, tray_atom)
            if not owner:
                return pids
            stack = [int(owner)]
            seen = set()
            while stack and len(seen) < 256:
                w = stack.pop()
                if w in seen:
                    continue
                seen.add(w)
                wp = d.cardinals(w, "_NET_WM_PID")
                if wp and wp[0] > 0:
                    pids.add(int(wp[0]))
                root_r = ctypes.c_ulong()
                par_r = ctypes.c_ulong()
                kids_p = ctypes.POINTER(ctypes.c_ulong)()
                nkids = ctypes.c_uint()
                if lib.XQueryTree(d.d, w, ctypes.byref(root_r), ctypes.byref(par_r),
                                  ctypes.byref(kids_p), ctypes.byref(nkids)):
                    try:
                        for i in range(nkids.value):
                            stack.append(int(kids_p[i]))
                    finally:
                        if kids_p:
                            lib.XFree(kids_p)
    except Exception:
        pass
    return pids


def _parse_sni_items(stdout_text):
    """Extract D-Bus bus names from RegisteredStatusNotifierItems output (both unique :1.x and well-known)."""
    buses = []
    for raw in _SNI_ITEM_RE.findall(stdout_text or ""):
        bus = raw.split("/", 1)[0].strip()
        if bus and (bus.startswith(":") or "." in bus):
            buses.append(bus)
    return buses


def _tray_pids():
    """Return PIDs of both SNI (unique + well-known D-Bus names) and XEmbed tray icon owners."""
    out = set(_xembed_tray_pids())
    try:
        r = subprocess.run(
            ["gdbus", "call", "--session", "--dest", "org.kde.StatusNotifierWatcher",
             "--object-path", "/StatusNotifierWatcher", "--method",
             "org.freedesktop.DBus.Properties.Get", "org.kde.StatusNotifierWatcher",
             "RegisteredStatusNotifierItems"],
            capture_output=True, text=True, timeout=0.6,
        )
        if r.returncode == 0 and r.stdout:
            for bus in _parse_sni_items(r.stdout):
                try:
                    pr = subprocess.run(
                        ["gdbus", "call", "--session", "--dest", "org.freedesktop.DBus",
                         "--object-path", "/org/freedesktop/DBus", "--method",
                         "org.freedesktop.DBus.GetConnectionUnixProcessID", bus],
                        capture_output=True, text=True, timeout=0.4,
                    )
                    digits = "".join(ch for ch in pr.stdout if ch.isdigit())
                    if digits:
                        out.add(int(digits))
                        continue
                except (OSError, subprocess.SubprocessError):
                    pass
                # Fallback for org.kde.StatusNotifierItem-<pid>-<n> if D-Bus owner vanished mid-query
                m = re.search(r"-(\d+)-\d+$", bus)
                if m:
                    out.add(int(m.group(1)))
    except (OSError, subprocess.SubprocessError):
        pass
    return out


def _read_drm_busy_ns(pid):
    """Sum readable DRM fdinfo engine busy nanoseconds for PID."""
    total_ns = 0
    fdinfo_dir = sysroot.path("/proc/%d/fdinfo" % pid)
    try:
        names = os.listdir(fdinfo_dir)
    except OSError:
        return 0
    for fn in names:
        txt = sysroot.read_text("/proc/%d/fdinfo/%s" % (pid, fn)) or ""
        for line in txt.splitlines():
            if line.startswith("drm-engine-") and line.rstrip().endswith("ns"):
                parts = line.split(":", 1)[1].strip().split()
                if parts and parts[0].isdigit():
                    total_ns += int(parts[0])
    return total_ns


def _sample_cpu_ticks(pids):
    """Read (cpu_ticks, drm_ns) per pid for interval busy calculation."""
    snap = {}
    for pid in pids:
        stat = sysroot.read_text("/proc/%d/stat" % pid)
        if not stat or ")" not in stat:
            continue
        try:
            rest = stat[stat.rindex(")") + 2:].split()
            utime, stime = int(rest[11]), int(rest[12])
        except (ValueError, IndexError):
            continue
        snap[pid] = (utime + stime, _read_drm_busy_ns(pid))
    return snap


def _default_wineprefix():
    home = os.path.expanduser("~")
    return os.path.realpath(os.path.join(home, ".wine"))


def _read_proc_table(sample_interval=0.2):
    uid = os.getuid()
    procs = {}
    uptime_s = 0.0
    clk = os.sysconf("SC_CLK_TCK") or 100
    up_txt = sysroot.read_text("/proc/uptime") or "0"
    try:
        uptime_s = float(up_txt.split()[0])
    except (ValueError, IndexError):
        pass

    for name in sysroot.listdir("/proc"):
        if not name.isdigit():
            continue
        pid = int(name)
        pdir = "/proc/%d" % pid
        try:
            if not sysroot.root() and os.stat(pdir).st_uid != uid:
                continue
        except OSError:
            continue
        stat = sysroot.read_text(pdir + "/stat")
        if not stat or ")" not in stat:
            continue
        try:
            rest = stat[stat.rindex(")") + 2:].split()
            state = rest[0]
            ppid = int(rest[1])
            pgid = int(rest[2])
            sid = int(rest[3])
            utime = int(rest[11])
            stime = int(rest[12])
            start_ticks = int(rest[19])
        except (ValueError, IndexError):
            continue

        comm = sysroot.read_text(pdir + "/comm") or ""
        raw_cmd = sysroot.read_bytes(pdir + "/cmdline") or b""
        argv = [a.decode("utf-8", "replace") for a in raw_cmd.split(b"\0") if a]
        exe = sysroot.readlink(pdir + "/exe")
        raw_env = sysroot.read_bytes(pdir + "/environ") or b""
        env = {}
        for item in raw_env.split(b"\0"):
            if b"=" in item:
                k, v = item.split(b"=", 1)
                ks = k.decode("utf-8", "replace")
                if ks in ("WINEPREFIX", "SteamGameId", "NFUA_GAMEMODE_GAME"):
                    env[ks] = v.decode("utf-8", "replace")

        # Check DRM / NVIDIA fds (indicates active VRAM/modeset handle)
        gpu_fd = False
        fd_dir = sysroot.path(pdir + "/fd")
        try:
            for fn in os.listdir(fd_dir):
                try:
                    tgt = os.readlink(os.path.join(fd_dir, fn))
                except OSError:
                    continue
                if tgt.startswith(("/dev/dri/", "/dev/nvidia")):
                    gpu_fd = True
                    break
        except OSError:
            pass

        vol_switches = 0
        status_txt = sysroot.read_text(pdir + "/status") or ""
        for line in status_txt.splitlines():
            if line.startswith("voluntary_ctxt_switches:"):
                val = line.split(":", 1)[1].strip()
                if val.isdigit():
                    vol_switches = int(val)

        age_s = max(0.0, uptime_s - (start_ticks / float(clk)))
        cpu_ticks = utime + stime
        lifetime_cpu_pct = (cpu_ticks / float(clk)) / max(1.0, age_s) * 100.0
        raw_wp = (env.get("WINEPREFIX") or "").strip()
        norm_wp = os.path.realpath(os.path.expanduser(raw_wp)) if raw_wp else ""
        procs[pid] = {
            "pid": pid,
            "ppid": ppid,
            "pgid": pgid,
            "sid": sid,
            "comm": comm,
            "argv": argv,
            "exe": exe,
            "state": state,
            "age_s": age_s,
            "cpu_ticks0": cpu_ticks,
            "cpu_pct": round(lifetime_cpu_pct, 2),
            "vol_switches": vol_switches,
            "gpu_fd": gpu_fd,
            "wineprefix": norm_wp,
            "has_wine_env": "WINEPREFIX" in env,
            "steam_game_id": env.get("SteamGameId", ""),
        }

    # Measure recent/interval CPU % + DRM fdinfo delta when running live (not mocked sysroot)
    if sample_interval and sample_interval > 0 and not sysroot.root():
        cands = [
            pid for pid, p in procs.items()
            if p["gpu_fd"] or p["comm"].lower() in _WINE_HELPERS or p["wineprefix"]
        ]
        if cands:
            s1 = _sample_cpu_ticks(cands)
            t1 = time.monotonic()
            time.sleep(sample_interval)
            s2 = _sample_cpu_ticks(cands)
            dt = max(0.05, time.monotonic() - t1)
            for pid in cands:
                if pid in s1 and pid in s2:
                    dticks = max(0, s2[pid][0] - s1[pid][0])
                    dns = max(0, s2[pid][1] - s1[pid][1])
                    recent_cpu = (dticks / float(clk)) / dt * 100.0
                    drm_pct = (dns / 1e9) / dt * 100.0
                    procs[pid]["cpu_pct"] = round(max(recent_cpu, drm_pct), 2)

    return procs


def _is_protected_proc(p):
    comm_l = (p["comm"] or "").lower()
    if p["pid"] == os.getpid() or comm_l in _SYSTEM_ALLOW_COMMS or comm_l.startswith("nfua-"):
        return True
    if comm_l in _ENCODER_COMMS:
        return True
    exe_base = os.path.basename(p.get("exe") or "").lower()
    if exe_base.startswith("nfua-"):
        return True
    # Protect NFUA Python daemons / scripts even when comm is python3 / python3.14
    for arg in p.get("argv") or ():
        if not arg or arg.startswith("-"):
            continue
        base = os.path.basename(arg).lower()
        parent = os.path.basename(os.path.dirname(os.path.abspath(arg)) if "/" in arg else "").lower()
        if base.startswith(("nfua-", "nfua_")) or parent.startswith(("nfua-", "nfua_")):
            return True
        if "/" in arg and os.path.exists(arg):
            try:
                real_arg = os.path.realpath(arg)
                rbase = os.path.basename(real_arg).lower()
                rpar = os.path.basename(os.path.dirname(real_arg)).lower()
                if rbase.startswith(("nfua-", "nfua_")) or rpar.startswith(("nfua-", "nfua_")):
                    return True
            except OSError:
                pass
    try:
        if protected.matches(p["comm"], p["argv"]):
            return True
        pnames = {n.lower() for n in protected.names()}
        for arg in p.get("argv") or ():
            if not arg or arg.startswith("-"):
                continue
            stem = os.path.splitext(os.path.basename(arg))[0].lower()
            parent = os.path.basename(os.path.dirname(os.path.abspath(arg)) if "/" in arg else "").lower()
            if stem in pnames or parent in pnames:
                return True
    except Exception:
        pass
    return False


def _has_window_family(pid, procs, mapped, trays, mapped_pgids, mapped_sids, mapped_exes):
    """True when PID or any ancestor up to 1 owns a mapped/tray window, OR PID is a browser/app GPU worker
    sharing a process group, session, or executable family with a live window owner."""
    if pid in mapped or pid in trays:
        return True
    cur = pid
    seen = set()
    while cur in procs and cur > 1 and cur not in seen and len(seen) < 256:
        seen.add(cur)
        if cur in mapped or cur in trays:
            return True
        cur = procs[cur]["ppid"]

    p = procs.get(pid)
    if not p:
        return False
    cmd_str = " ".join(p.get("argv") or ())
    comm_l = (p.get("comm") or "").lower()
    is_worker = comm_l in _GPU_WORKER_COMMS or any(flag in cmd_str for flag in _GPU_WORKER_FLAGS)
    if p.get("pgid") in mapped_pgids or p.get("sid") in mapped_sids:
        if is_worker or (p.get("exe") and p["exe"] in mapped_exes):
            return True
    if is_worker and p.get("exe") and p["exe"] in mapped_exes:
        return True
    # Also protect GPU workers whose direct parent/ancestor is an alive non-helper app process with same exe/family
    if is_worker and p["ppid"] in procs and p["ppid"] > 1:
        par = procs[p["ppid"]]
        if par.get("exe") and par["exe"] == p.get("exe"):
            return True
    return False


def scan(mapped_pids=None, tray_pids=None, idle_minutes=None, ignore_list=None,
         laptop_override=None, sample_interval=0.2):
    """Scan processes for stuck hidden GPU holders, orphaned Wine/Proton helpers, and laptop high-wakeup drain."""
    cfg = settings.load()
    idle_thresh_min = int(idle_minutes if idle_minutes is not None else cfg.get("idle_minutes", 30))
    ignores = set(ignore_list if ignore_list is not None else settings.load_ignore())
    mapped = mapped_pids if mapped_pids is not None else _mapped_window_pids()
    trays = tray_pids if tray_pids is not None else _tray_pids()
    procs = _read_proc_table(sample_interval=sample_interval)

    mapped_pgids = {procs[p]["pgid"] for p in mapped if p in procs}
    mapped_sids = {procs[p]["sid"] for p in mapped if p in procs}
    mapped_exes = {procs[p]["exe"] for p in mapped if p in procs and procs[p].get("exe")}

    default_wp = _default_wineprefix()

    # Determine active WINEPREFIXes belonging to visible games or non-helper game executables.
    # MUST exclude _WINE_HELPERS so an orphaned Proton helper never marks itself as a live game!
    active_prefixes = set()
    for pid, p in procs.items():
        comm_l = p["comm"].lower()
        if comm_l in _WINE_HELPERS:
            continue
        is_wine_proc = bool(p["wineprefix"] or p["has_wine_env"] or p["steam_game_id"] or comm_l.endswith(".exe"))
        if not is_wine_proc:
            continue
        wp = p["wineprefix"] or default_wp
        has_win = pid in mapped
        is_game = bool(p["steam_game_id"] and p["steam_game_id"] != "0") or has_win or (p["cpu_pct"] > 2.0)
        if is_game:
            active_prefixes.add(wp)

    stuck_gpu = []
    orphans = []
    high_wakeup = []

    is_laptop = laptop_override if laptop_override is not None else bool(hw.machine().get("laptop"))

    for pid, p in sorted(procs.items()):
        comm = p["comm"]
        comm_l = comm.lower()
        key = comm_l
        if key in ignores or _is_protected_proc(p):
            continue

        # Wine/Proton helper orphan check (NEVER flag while any visible game shares its WINEPREFIX!)
        if comm_l in _WINE_HELPERS or (p["wineprefix"] and comm_l.endswith(".exe")):
            eff_wp = p["wineprefix"] or default_wp
            if eff_wp in active_prefixes:
                continue
            if pid not in mapped and p["age_s"] >= 300 and p["cpu_pct"] <= 2.0:
                orphans.append({
                    "pid": pid,
                    "name": comm,
                    "key": key,
                    "idle_min": int(p["age_s"] // 60),
                    "cpu_pct": p["cpu_pct"],
                    "wineprefix": bool(p["wineprefix"] or p["has_wine_env"]),
                    "reasons": ["Orphaned Wine/Proton helper (no active game in prefix)"],
                })
                continue

        # Stuck hidden GPU process: holds /dev/dri or /dev/nvidia, 0 mapped windows (self/ancestor/worker family),
        # not in tray, idle >= threshold, <= 2% recent CPU
        if p["gpu_fd"] and not _has_window_family(pid, procs, mapped, trays, mapped_pgids, mapped_sids, mapped_exes):
            idle_min = int(p["age_s"] // 60)
            if idle_min >= idle_thresh_min and p["cpu_pct"] <= 2.0:
                stuck_gpu.append({
                    "pid": pid,
                    "name": comm,
                    "key": key,
                    "idle_min": idle_min,
                    "cpu_pct": p["cpu_pct"],
                    "reasons": [
                        "0 mapped windows",
                        "not in tray",
                        "idle %d min (<=2%% CPU)" % idle_min,
                        "holds GPU/VRAM device handle",
                    ],
                })

        # Laptop high-wakeup battery-drain spotter
        if is_laptop and p["age_s"] >= 60:
            wakeups_per_s = p["vol_switches"] / max(1.0, p["age_s"])
            if wakeups_per_s >= 150.0 or (p["cpu_pct"] >= 15.0 and pid not in mapped):
                high_wakeup.append({
                    "pid": pid,
                    "name": comm,
                    "key": key,
                    "wakeups_per_s": round(wakeups_per_s, 1),
                    "cpu_pct": p["cpu_pct"],
                    "mapped": pid in mapped,
                })

    return {
        "stuck_gpu": stuck_gpu,
        "orphans": orphans,
        "high_wakeup": high_wakeup[:20],
        "is_laptop": is_laptop,
        "ignore_list": sorted(ignores),
        "active_wineprefixes": len(active_prefixes),
    }


def close_cleanly(pid, mapped_pids=None, tray_pids=None):
    """Send SIGTERM ONLY to a strictly eligible stuck/orphan PID (never SIGKILL, never protected/tray/active)."""
    if not safety.may_signal_pid(pid):
        return {"ok": False, "refused": True, "message": safety.gate() or "Refused in agent/test session."}
    res = scan(mapped_pids=mapped_pids, tray_pids=tray_pids, sample_interval=0.2)
    eligible = {x["pid"]: x for x in (res["stuck_gpu"] + res["orphans"])}
    item = eligible.get(int(pid))
    if not item:
        return {"ok": False, "refused": True,
                "message": "PID %s failed safety gates (mapped window, tray, active CPU, protected, or ignored)." % pid}
    try:
        os.kill(int(pid), signal.SIGTERM)
    except OSError as e:
        return {"ok": False, "refused": False, "message": "Failed to send SIGTERM: %s" % e}
    settings.append_history({
        "action": "close_cleanly",
        "signal": "SIGTERM",
        "pid": int(pid),
        "app": item["name"],
        "reasons": item["reasons"],
    })
    return {"ok": True, "refused": False, "message": "Sent clean SIGTERM to %s (pid %s)." % (item["name"], pid)}
