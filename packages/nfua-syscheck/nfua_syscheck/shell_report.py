"""Tab 5: Shell Integrity (`nfua-shell --doctor`, failed units, crashes) & Privacy-Scrubbed Support Export."""
import glob
import json
import os
import re
import shutil
import subprocess

from nfua_common import paths

from . import privacy, safety, sysroot


def _find_nfua_shell():
    exe = shutil.which("nfua-shell")
    if exe:
        return exe
    cand = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),
                        "nfua-shell", "nfua-shell")
    return cand if os.path.isfile(cand) else None


_RESIDENT_ISSUE_RX = re.compile(r"^([A-Za-z0-9_.-]+):\s*(?:stopped|unknown|part not running)\b")


def _extract_stopped_residents(checks=None, lines=None):
    """Extract stopped/broken shell resident IDs reported by `nfua-shell --doctor`."""
    out = []
    if checks is not None:
        for c in checks:
            if not isinstance(c, dict):
                continue
            if c.get("check") == "every resident app is running" and not c.get("ok"):
                for part in str(c.get("detail") or "").split("; "):
                    m = _RESIDENT_ISSUE_RX.match(part.strip())
                    if m and m.group(1) not in out:
                        out.append(m.group(1))
        return out
    for ln in lines or ():
        s = ln.strip()
        if s.startswith("- "):
            s = s[2:].strip()
        m = _RESIDENT_ISSUE_RX.match(s)
        if m and m.group(1) not in out:
            out.append(m.group(1))
    return out


def run_doctor():
    """Run `nfua-shell --doctor` cleanly (read-only; skipped in test mode unless explicitly allowed)."""
    if sysroot.root() or (paths.in_test() and not os.environ.get("NFUA_SYSCHECK_ALLOW_DOCTOR")):
        return {"ran": False, "ok": True, "summary": "Skipped in test environment.", "lines": [],
                "stopped_residents": []}
    exe = _find_nfua_shell()
    if not exe:
        return {"ran": False, "ok": False, "summary": "nfua-shell not found.", "lines": [],
                "stopped_residents": []}
    try:
        r = subprocess.run([exe, "--doctor", "--json"], capture_output=True, text=True, errors="replace", timeout=8.0)
        raw = (r.stdout or "").strip()
        checks = None
        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    checks = parsed
            except ValueError:
                checks = None
        if checks is not None:
            lines = []
            bad = []
            for c in checks:
                if not isinstance(c, dict) or c.get("skipped"):
                    continue
                word = "UNKNOWN" if c.get("unknown") else "KNOWN" if c.get("known") else "OK" if c.get("ok") else "PROBLEM"
                line = "%-8s %s: %s" % (word, c.get("check", ""), c.get("detail", ""))
                lines.append(line)
                if not c.get("ok"):
                    bad.append(line)
            stopped = _extract_stopped_residents(checks=checks)
            return {
                "ran": True,
                "ok": r.returncode == 0 and not bad,
                "returncode": r.returncode,
                "summary": "All shell checks OK" if (r.returncode == 0 and not bad) else "%d issue(s) reported" % max(1, len(bad)),
                "lines": lines[:80],
                "problems": bad[:20],
                "stopped_residents": stopped,
            }
        r = subprocess.run([exe, "--doctor"], capture_output=True, text=True, errors="replace", timeout=8.0)
        lines = [ln for ln in (r.stdout or "").splitlines() if ln.strip()]
        bad = [ln for ln in lines if "PROBLEM" in ln or "FAIL" in ln or "DOWN" in ln]
        stopped = _extract_stopped_residents(lines=lines)
        return {
            "ran": True,
            "ok": r.returncode == 0 and not bad,
            "returncode": r.returncode,
            "summary": "All shell checks OK" if (r.returncode == 0 and not bad) else "%d issue(s) reported" % max(1, len(bad)),
            "lines": lines[:80],
            "problems": bad[:20],
            "stopped_residents": stopped,
        }
    except (OSError, subprocess.SubprocessError) as e:
        return {"ran": False, "ok": False, "summary": "nfua-shell --doctor failed: %s" % e, "lines": [],
                "stopped_residents": []}


def failed_units():
    """List failed systemd user & system units."""
    if sysroot.root() or not shutil.which("systemctl"):
        return {"user": [], "system": []}
    out = {"user": [], "system": []}
    for scope, cmd in (("user", ["systemctl", "--user", "--failed", "--no-legend", "--plain"]),
                       ("system", ["systemctl", "--failed", "--no-legend", "--plain"])):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=2.0)
            for line in (r.stdout or "").splitlines():
                parts = line.split()
                if parts:
                    out[scope].append(parts[0])
        except (OSError, subprocess.SubprocessError):
            pass
    return out


def recent_crashes(limit=15):
    """Read recent crash entries from ~/.cache/nfua/*/crash.log (read-only)."""
    cache_base = os.path.join(paths.base("cache"), "nfua")
    entries = []
    for p in sorted(glob.glob(os.path.join(cache_base, "*", "crash.log"))):
        app_name = os.path.basename(os.path.dirname(p))
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
            headers = [ln for ln in lines if ln.startswith("[20")]
            if headers:
                entries.append({"app": app_name, "last": headers[-1], "count": len(headers)})
        except OSError:
            pass
    return entries[:limit]


def restart_shell_service(target):
    """User-confirmed 1-click Restart Failed Shell Service (`nfua-shell --restart` or `systemctl --user restart`)."""
    why = safety.gate()
    if why:
        return {"ok": False, "refused": True, "message": why}
    t = (target or "").strip()
    if not t:
        return {"ok": False, "refused": False, "message": "No service selected."}
    if t.endswith(".service"):
        r = subprocess.run(["systemctl", "--user", "restart", t], capture_output=True, text=True, timeout=15)
        if r.returncode != 0:
            return {"ok": False, "refused": False, "message": r.stderr.strip() or "Restart failed."}
        return {"ok": True, "refused": False, "message": "Restarted user unit %s." % t}
    exe = _find_nfua_shell()
    if not exe:
        return {"ok": False, "refused": False, "message": "nfua-shell not found."}
    r = subprocess.run([exe, "--restart", t], capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        return {"ok": False, "refused": False, "message": (r.stderr or r.stdout).strip() or "Restart failed."}
    return {"ok": True, "refused": False, "message": "Restarted %s." % t}


def scan():
    doc = run_doctor()
    units = failed_units()
    crashes = recent_crashes()
    return {
        "doctor": doc,
        "failed_units": units,
        "crashes": crashes,
        "ok": doc["ok"] and not units["user"] and not units["system"],
    }


def build_support_report(report_data):
    """Build complete multi-tab text Support Report and scrub every personal/secret identifier."""
    lines = ["=== NFUA OS System Check Support Report ==="]
    proc = report_data.get("processes") or {}
    lines.append("\n[1. Processes & Gaming Hardware]")
    lines.append("Stuck hidden GPU processes: %d" % len(proc.get("stuck_gpu", [])))
    for p in proc.get("stuck_gpu", []):
        lines.append("  - %s (pid=%s, idle=%sm, reasons=%s)" % (p["name"], p["pid"], p["idle_min"], "; ".join(p["reasons"])))
    lines.append("Orphaned game/Wine helpers: %d" % len(proc.get("orphans", [])))
    hw_aud = report_data.get("hw_audit") or {}
    for u in hw_aud.get("usb_peripherals", []):
        lines.append("  USB: %s (%s) -> %s [%s]" % (u["name"], u["role"], u["controller_label"], ", ".join(u["issues"]) or "clean"))
    for pcie in hw_aud.get("pcie_devices", []):
        lines.append("  PCIe %s (%s): current %s / max %s - %s" % (pcie["type"], pcie["driver"], pcie["current"], pcie["max"], pcie["note"]))

    gd = report_data.get("gpu_display") or {}
    lines.append("\n[2. Graphics, Display & Video]")
    lines.append("Driver family: %s | Hybrid: %s | Vulkan ICDs: %d | 32-bit libs: %s | Compositor: %s | Scale: %s" % (
        gd.get("driver_family"), gd.get("hybrid_dual_gpu"), len(gd.get("vulkan_icds", [])),
        gd.get("has_32bit_libs"), gd.get("compositor_on"), gd.get("shell_scale"),
    ))
    for conn in (gd.get("display_links") or {}).get("connectors", []):
        lines.append("  Display %s: %s (%s) | %s | %s | Cable: %s" % (
            conn["connector"], conn["mode"], conn["link"], conn["dsc_state"], conn["monitor"], conn["cable_health"],
        ))
    for err in (gd.get("vram") or {}).get("errors", []):
        lines.append("  VRAM Error: %s" % err)

    an = report_data.get("audio_net") or {}
    aud = an.get("audio") or {}
    bt = an.get("bluetooth") or {}
    net = an.get("network") or {}
    lines.append("\n[3. Audio & Network]")
    lines.append("Audio sink: %s | Dummy Output: %s | Services: %s" % (
        aud.get("default_sink"), aud.get("dummy_output"), aud.get("services"),
    ))
    lines.append("Bluetooth ok=%s%s" % (
        bt.get("ok", True),
        (" | Issues: " + "; ".join(bt.get("issues", []))) if bt.get("issues") else "",
    ))
    lines.append("Network link_ok=%s router_ok=%s dns_ok=%s stuck_vpn=%s" % (
        net.get("link_ok"), net.get("router_ok"), net.get("dns_ok"), net.get("stuck_vpn_dns"),
    ))

    sm = report_data.get("storage_mem") or {}
    st = sm.get("storage") or {}
    ram = sm.get("ram") or {}
    lines.append("\n[4. Storage, Memory & Packages]")
    if st.get("root"):
        lines.append("  /: %.2f GB free (%.1f%% used)" % (st["root"]["free_gb"], st["root"]["used_pct"]))
    if st.get("efi"):
        lines.append("  /boot/efi: %d MB free (%.1f%% used)" % (st["efi"]["free_mb"], st["efi"]["used_pct"]))
    lines.append("  TRIM timer: %s | NTFS ro: %d" % (st.get("trim_timer"), len(st.get("ntfs_ro", []))))
    lines.append("  RAM: %d MB total, %d MB free | Channel: %s | EDAC CE/UE: %s/%s | OOM: %s" % (
        ram.get("total_mb", 0), ram.get("available_mb", 0),
        (ram.get("dmi") or {}).get("channel_mode"),
        ram.get("edac_ce", 0), ram.get("edac_ue", 0), ram.get("oom_kills", 0),
    ))
    lines.append("  Packages OK: %s" % (sm.get("packages") or {}).get("ok"))

    sh = report_data.get("shell") or {}
    lines.append("\n[5. Shell Integrity]")
    lines.append("Doctor: %s" % (sh.get("doctor") or {}).get("summary"))
    lines.append("Failed units: user=%s system=%s" % (
        (sh.get("failed_units") or {}).get("user", []),
        (sh.get("failed_units") or {}).get("system", []),
    ))
    for cr in sh.get("crashes", []):
        lines.append("  Crash log %s: %d entries (%s)" % (cr["app"], cr["count"], cr["last"]))

    return privacy.scrub("\n".join(lines)) + "\n"
