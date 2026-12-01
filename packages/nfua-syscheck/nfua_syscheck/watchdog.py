"""Opt-in background watchdog, systemd user timer helper, and fast <=0.25s `--preflight --json` check."""
import os
import shutil
import subprocess
import time

from nfua_common import x11

from . import audio_net, gpu_display, processes, safety, settings, storage_mem, sysroot

TIMER_UNIT = "nfua-syscheck.timer"
SERVICE_UNIT = "nfua-syscheck.service"


def service_unit_text(exec_cmd="/usr/bin/nfua-syscheck --watchdog"):
    return (
        "[Unit]\n"
        "Description=NFUA OS System Check Background Watchdog (opt-in)\n\n"
        "[Service]\n"
        "Type=oneshot\n"
        "ExecStart=%s\n" % exec_cmd
    )


def timer_unit_text(hours=2):
    h = 3 if int(hours) >= 3 else 2
    return (
        "[Unit]\n"
        "Description=NFUA OS System Check Periodic Watchdog (disabled by default)\n\n"
        "[Timer]\n"
        "OnBootSec=20min\n"
        "OnUnitActiveSec=%dh\n"
        "RandomizedDelaySec=10min\n"
        "Persistent=true\n\n"
        "[Install]\n"
        "WantedBy=timers.target\n" % h
    )


def fullscreen_game_active():
    """True when an active X11 window has _NET_WM_STATE_FULLSCREEN or a game process is running."""
    try:
        with x11.Display() as d:
            if d.ok:
                fs_atom = d.atom("_NET_WM_STATE_FULLSCREEN")
                for wid in d.cardinals(d.root, "_NET_CLIENT_LIST"):
                    if fs_atom in d.cardinals(wid, "_NET_WM_STATE"):
                        return True
    except Exception:
        pass
    for name in sysroot.listdir("/proc"):
        if not name.isdigit():
            continue
        comm = (sysroot.read_text("/proc/%s/comm" % name) or "").strip().lower()
        if comm in processes._WINE_HELPERS:
            continue
        raw = sysroot.read_bytes("/proc/%s/environ" % name) or b""
        for item in raw.split(b"\0"):
            if item.startswith(b"SteamGameId=") and item[12:] not in (b"", b"0"):
                return True
            if item == b"NFUA_GAMEMODE_GAME=1":
                return True
    return False


def timer_status():
    """Check whether user timer is enabled (disabled by default)."""
    if sysroot.root() or not shutil.which("systemctl"):
        return {"enabled": False, "active": False}
    try:
        r1 = subprocess.run(["systemctl", "--user", "is-enabled", TIMER_UNIT],
                            capture_output=True, text=True, timeout=1.0)
        r2 = subprocess.run(["systemctl", "--user", "is-active", TIMER_UNIT],
                            capture_output=True, text=True, timeout=1.0)
        return {
            "enabled": r1.stdout.strip() == "enabled",
            "active": r2.stdout.strip() == "active",
        }
    except (OSError, subprocess.SubprocessError):
        return {"enabled": False, "active": False}


def set_timer_enabled(enabled, hours=2):
    """Enable or disable the user watchdog timer ONLY on explicit user action (refused in agent sessions)."""
    why = safety.gate()
    if why:
        return {"ok": False, "refused": True, "message": why}
    settings.save({"watchdog_enabled": bool(enabled), "watchdog_hours": 3 if int(hours) >= 3 else 2})
    if not shutil.which("systemctl"):
        return {"ok": False, "refused": False, "message": "systemctl not found."}
    act = ["enable", "--now"] if enabled else ["disable", "--now"]
    r = subprocess.run(["systemctl", "--user"] + act + [TIMER_UNIT],
                       capture_output=True, text=True, timeout=10)
    if r.returncode != 0:
        return {"ok": False, "refused": False, "message": r.stderr.strip() or "Failed to update timer."}
    return {"ok": True, "refused": False,
            "message": "Background System Check timer %s." % ("enabled" if enabled else "disabled")}


def run_watchdog(dry_run=False, fullscreen_override=None):
    """Run periodic watchdog check (skips during fullscreen games, defaults to Notify in Action Center)."""
    cfg = settings.load()
    fs = fullscreen_game_active() if fullscreen_override is None else bool(fullscreen_override)
    if fs:
        return {"skipped": True, "reason": "Fullscreen game active", "found": 0, "closed": 0}

    scan_res = processes.scan(idle_minutes=cfg.get("idle_minutes", 30))
    candidates = scan_res["stuck_gpu"] + scan_res["orphans"]
    if not candidates:
        return {"skipped": False, "found": 0, "closed": 0, "mode": cfg["watchdog_mode"]}

    mode = cfg.get("watchdog_mode", "notify")
    closed = 0
    if mode == "autoclose" and not dry_run and safety.gate() is None:
        for item in candidates:
            r = processes.close_cleanly(item["pid"])
            if r.get("ok"):
                closed += 1
        return {"skipped": False, "found": len(candidates), "closed": closed, "mode": mode}

    # Notify in Action Center (default, safest)
    names = ", ".join(c["name"] for c in candidates[:3])
    msg = "%d idle hidden GPU/game process(es) detected: %s" % (len(candidates), names)
    if not dry_run and not sysroot.root() and shutil.which("notify-send"):
        try:
            subprocess.run(["notify-send", "--app-name=System Check", "--icon=nfua-syscheck",
                            "System Check advisory", msg],
                           capture_output=True, timeout=2.0)
        except (OSError, subprocess.SubprocessError):
            pass
    if safety.can_write_config(settings.history_path()):
        settings.append_history({
            "action": "notify" if mode == "notify" else "dry_run",
            "found": len(candidates),
            "apps": [c["name"] for c in candidates[:10]],
        })
    return {"skipped": False, "found": len(candidates), "closed": closed, "mode": mode, "message": msg}


def preflight():
    """Fast (<= 0.25s) preflight check for `nfua-syscheck --preflight --json` (used by Game Mode Win+G).

    Zero Xvfb, zero smartctl, zero ddcutil, zero blocking probes.
    """
    t0 = time.monotonic()
    critical = []
    advisories = []

    # 1. Disk / and /boot/efi critical space check (statvfs only, <1 ms)
    for mp, min_mb, label in (("/", 500, "Root filesystem (/)"), ("/boot/efi", 20, "EFI partition (/boot/efi)")):
        p = sysroot.path(mp)
        if os.path.exists(p):
            try:
                st = os.statvfs(p)
                free_mb = int((st.f_bavail * st.f_frsize) // (1024 * 1024))
                used_pct = (1.0 - (st.f_bavail / float(st.f_blocks))) * 100.0 if st.f_blocks else 0.0
                if free_mb < min_mb or used_pct >= 96.0:
                    critical.append({
                        "id": "disk_low_" + mp.strip("/").replace("/", "_") or "root",
                        "severity": "critical",
                        "title": "%s critically low (%d MB free)" % (label, free_mb),
                    })
            except OSError:
                pass

    # 2. Fast sysfs GPU VRAM / RAS / mock kernel Xid check (<2 ms; skip sleeping cards wake-free)
    for card in sysroot.listdir("/sys/class/drm"):
        if not card.startswith("card") or "-" in card:
            continue
        if gpu_display.card_runtime_status(card) in gpu_display.ASLEEP_POWER_STATES:
            continue
        ue = sysroot.read_text("/sys/class/drm/%s/device/ras/ue_count" % card)
        if ue and ue.isdigit() and int(ue) > 0:
            critical.append({
                "id": "vram_ras_" + card,
                "severity": "critical",
                "title": "%s reported %s uncorrectable VRAM error(s)" % (card, ue),
            })
    mock_klog = sysroot.read_text("/var/log/kern_errors.log")
    if mock_klog and "xid" in mock_klog.lower():
        critical.append({
            "id": "gpu_xid",
            "severity": "critical",
            "title": "Active GPU Xid error logged",
        })

    # 3. Fast Dummy Output audio check (<60 ms if pactl responds, else skip cleanly)
    mock_sink = sysroot.read_text("/run/user/1000/syscheck_audio_sink")
    if mock_sink is not None:
        if "auto_null" in mock_sink.lower() or "dummy" in mock_sink.lower():
            advisories.append({
                "id": "audio_dummy",
                "severity": "warning",
                "title": "Audio output is Dummy Output (auto_null)",
            })
    elif not sysroot.root() and shutil.which("pactl"):
        try:
            r = subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True, timeout=0.08)
            sink = (r.stdout or "").strip()
            if r.returncode == 0 and ("auto_null" in sink.lower() or "dummy" in sink.lower()):
                advisories.append({
                    "id": "audio_dummy",
                    "severity": "warning",
                    "title": "Audio output is Dummy Output (auto_null)",
                })
        except (OSError, subprocess.SubprocessError):
            pass

    # 4. Fast check for stale idle GPU zombie / orphaned Wine helper (no Xvfb; skips slow gdbus tray call)
    if (time.monotonic() - t0) < 0.16:
        try:
            proc_res = processes.scan(mapped_pids=set(), tray_pids=set(), sample_interval=0.0)
            # Only surface stale GPU holders if we actually have X11 window list OR mock sysroot;
            # without X11 display we only flag orphaned Wine helpers > 30 min idle holding 0% CPU
            n_orph = len(proc_res.get("orphans", []))
            if n_orph > 0:
                advisories.append({
                    "id": "wine_orphans",
                    "severity": "warning",
                    "title": "%d orphaned Wine/Proton helper(s) idle in background" % n_orph,
                })
        except Exception:
            pass

    elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
    all_items = critical + advisories
    summary = "; ".join(it["title"] for it in all_items[:3]) if all_items else "All preflight checks OK"
    return {
        "ok": not critical,
        "elapsed_ms": elapsed_ms,
        "critical": critical,
        "advisories": advisories,
        "summary": summary,
    }
