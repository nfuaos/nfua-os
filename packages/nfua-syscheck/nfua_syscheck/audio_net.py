"""Tab 3: Audio & Network diagnostics + strictly user-confirmed fixes (Restart Audio Stack, Flush DNS)."""
import os
import re
import shutil
import socket
import subprocess
import threading

from . import safety, sysroot

_BT_LOCKUP_RE = re.compile(
    r"(?:fw\s+download\s+error\s+recovery\s+failed.*-19|btusb.*-19)",
    re.IGNORECASE,
)


def scan_audio():
    """Check PipeWire/WirePlumber services, Dummy Output (auto_null), and Bluetooth HFP profile."""
    services = {}
    if not sysroot.root() and shutil.which("systemctl"):
        for svc in ("pipewire", "pipewire-pulse", "wireplumber"):
            try:
                r = subprocess.run(["systemctl", "--user", "is-active", svc],
                                   capture_output=True, text=True, timeout=1.0)
                services[svc] = r.stdout.strip() or "inactive"
            except (OSError, subprocess.SubprocessError):
                services[svc] = "unknown"

    default_sink = ""
    sinks = []
    bt_hfp = []
    mock_sink = sysroot.read_text("/run/user/1000/syscheck_audio_sink")
    if mock_sink is not None:
        default_sink = mock_sink
    elif not sysroot.root() and shutil.which("pactl"):
        try:
            r = subprocess.run(["pactl", "info"], capture_output=True, text=True, timeout=1.5)
            for line in r.stdout.splitlines():
                if line.startswith("Default Sink:"):
                    default_sink = line.split(":", 1)[1].strip()
            rs = subprocess.run(["pactl", "-f", "json", "list", "sinks"],
                                capture_output=True, text=True, timeout=1.5)
            if rs.returncode == 0:
                import json
                for s in json.loads(rs.stdout or "[]"):
                    name = s.get("name", "")
                    sinks.append(name)
                    if "bluez" in name.lower():
                        props = s.get("properties") or {}
                        prof = str(props.get("api.bluez5.profile") or "").lower()
                        if prof in ("headset-head-unit", "handsfree_head_unit", "hfp", "hsp"):
                            bt_hfp.append(s.get("description") or name)
        except (OSError, subprocess.SubprocessError, ValueError):
            pass

    dummy_output = default_sink in ("auto_null", "Dummy Output") or "auto_null" in default_sink.lower()
    issues = []
    if dummy_output:
        issues.append("Default audio output is Dummy Output (auto_null) — no real sound device active.")
    for svc, st in services.items():
        if st not in ("active", "unknown"):
            issues.append("Audio service %s is %s." % (svc, st))
    if bt_hfp:
        issues.append("Bluetooth headset in low-quality HFP/HSP call profile (%s)." % ", ".join(bt_hfp))

    return {
        "services": services,
        "default_sink": default_sink or "unknown",
        "sinks": sinks,
        "dummy_output": dummy_output,
        "bluetooth_hfp": bt_hfp,
        "issues": issues,
        "ok": not issues,
    }


def restart_audio_stack():
    """User-confirmed 1-click Restart Audio Stack (refused in agent sessions & test harnesses)."""
    why = safety.gate()
    if why:
        return {"ok": False, "refused": True, "message": why}
    if not shutil.which("systemctl"):
        return {"ok": False, "refused": False, "message": "systemctl not found."}
    r = subprocess.run(
        ["systemctl", "--user", "restart", "pipewire", "pipewire-pulse", "wireplumber"],
        capture_output=True, text=True, timeout=15,
    )
    if r.returncode != 0:
        return {"ok": False, "refused": False, "message": r.stderr.strip() or "Restart failed."}
    return {"ok": True, "refused": False, "message": "Audio stack restarted (pipewire, pipewire-pulse, wireplumber)."}


def _default_gateway():
    raw = sysroot.read_text("/proc/net/route") or ""
    for line in raw.splitlines()[1:]:
        cols = line.split()
        if len(cols) >= 3 and cols[1] == "00000000":
            try:
                gw_int = int(cols[2], 16)
                gw = "%d.%d.%d.%d" % (
                    gw_int & 0xFF, (gw_int >> 8) & 0xFF, (gw_int >> 16) & 0xFF, (gw_int >> 24) & 0xFF
                )
                return cols[0], gw
            except ValueError:
                pass
    return None, None


def _probe_dns(host="deb.debian.org", port=443, timeout=3.0):
    """Resolve `host` with a strict wall-clock timeout so offline DNS never stalls."""
    res = {}
    done = threading.Event()

    def work():
        try:
            socket.getaddrinfo(host, port)
            res["ok"] = True
        except OSError as e:
            res["err"] = str(e)
        finally:
            done.set()

    threading.Thread(target=work, daemon=True).start()
    if not done.wait(timeout):
        return False, "Unreachable (DNS lookup timed out after %.1fs)" % timeout
    if res.get("ok"):
        return True, "Reachable (DNS resolved)"
    return False, "Unreachable (%s)" % (res.get("err") or "DNS lookup failed")


def scan_network(probe_internet=False, dns_timeout=3.0):
    """Step-by-step Link -> Router -> DNS -> Internet troubleshooter + stuck VPN DNS check."""
    ifaces = []
    for name in sysroot.listdir("/sys/class/net"):
        if name == "lo":
            continue
        state = sysroot.read_text("/sys/class/net/%s/operstate" % name) or "unknown"
        carrier = sysroot.read_text("/sys/class/net/%s/carrier" % name)
        ifaces.append({"name": name, "operstate": state, "up": state == "up" or carrier == "1"})

    link_ok = any(i["up"] for i in ifaces)
    gw_iface, gw_ip = _default_gateway()
    router_ok = bool(gw_ip)

    # Check stuck VPN DNS: /etc/resolv.conf or resolvectl pointing only to VPN/dead tun when no VPN iface up
    resolv_txt = sysroot.read_text("/etc/resolv.conf") or ""
    nameservers = [
        line.split()[1] for line in resolv_txt.splitlines()
        if line.strip().startswith("nameserver ") and len(line.split()) >= 2
    ]
    vpn_ifaces = [i for i in ifaces if i["name"].startswith(("tun", "tap", "wg", "tailscale", "proton"))]
    vpn_up = any(i["up"] for i in vpn_ifaces)
    stuck_vpn_dns = False
    if not sysroot.root() and shutil.which("resolvectl"):
        try:
            r = subprocess.run(["resolvectl", "status"], capture_output=True, text=True, timeout=1.5)
            if r.returncode == 0 and "~." in r.stdout and not vpn_up and vpn_ifaces:
                stuck_vpn_dns = True
        except (OSError, subprocess.SubprocessError):
            pass

    dns_ok = bool(nameservers)
    internet_status = "Skipped (offline/fast scan)"
    if probe_internet and not sysroot.root():
        ok_dns, internet_status = _probe_dns(timeout=dns_timeout)
        if ok_dns:
            dns_ok = True

    issues = []
    if not link_ok:
        issues.append("No active network link (Ethernet unplugged or Wi-Fi disconnected).")
    elif not router_ok:
        issues.append("Link is up, but no default router/gateway route was found.")
    if not dns_ok:
        issues.append("No DNS nameservers configured in /etc/resolv.conf.")
    if stuck_vpn_dns:
        issues.append("Possible stuck VPN DNS routing (~.) with VPN interface down.")

    return {
        "interfaces": ifaces,
        "link_ok": link_ok,
        "gateway_iface": gw_iface,
        "gateway_ip": gw_ip,
        "router_ok": router_ok,
        "nameservers": nameservers,
        "dns_ok": dns_ok,
        "stuck_vpn_dns": stuck_vpn_dns,
        "internet_status": internet_status,
        "issues": issues,
        "ok": not issues,
    }


def flush_dns():
    """User-confirmed 1-click Flush DNS caches (refused in agent sessions & test harnesses)."""
    why = safety.gate()
    if why:
        return {"ok": False, "refused": True, "message": why}
    if not shutil.which("resolvectl"):
        return {"ok": False, "refused": False, "message": "resolvectl is not installed."}
    r = subprocess.run(["resolvectl", "flush-caches"], capture_output=True, text=True, timeout=10)
    if r.returncode != 0:
        return {"ok": False, "refused": False, "message": r.stderr.strip() or "Failed to flush DNS."}
    return {"ok": True, "refused": False, "message": "System DNS cache flushed."}


def scan_bluetooth(klog_text=None):
    """Check kernel boot log for Intel AX200/AX201 Bluetooth firmware download lockup (-19)."""
    text = klog_text
    source = "klog_text" if klog_text is not None else "none"
    if text is None:
        mock_klog = sysroot.read_text("/run/user/1000/syscheck_bt_klog")
        if mock_klog is not None:
            text = mock_klog
            source = "mock"
        elif not sysroot.root():
            text = ""
            if shutil.which("journalctl"):
                try:
                    r = subprocess.run(
                        ["journalctl", "-k", "-b", "-n", "200", "--no-pager", "-o", "cat"],
                        capture_output=True, text=True, timeout=1.5,
                    )
                    if r.returncode == 0 and r.stdout.strip():
                        text = r.stdout
                        source = "journalctl"
                except (OSError, subprocess.SubprocessError):
                    pass
            if source == "none" and shutil.which("dmesg"):
                try:
                    r = subprocess.run(
                        ["dmesg"],
                        capture_output=True, text=True, timeout=1.5,
                    )
                    if r.returncode == 0:
                        text = r.stdout
                        source = "dmesg"
                except (OSError, subprocess.SubprocessError):
                    pass

    matches = []
    for line in (text or "").splitlines():
        if _BT_LOCKUP_RE.search(line):
            matches.append(line.strip()[:200])

    issues = []
    tip = ""
    if matches:
        issues.append("Bluetooth firmware download recovery failed (-19) on USB controller (btusb).")
        tip = (
            "Intel AX200/AX201 Bluetooth controllers can enter a USB radio lockup after a warm reboot "
            "from another OS. Perform a full power-off for 10 seconds (cold boot) to reset the USB Bluetooth controller."
        )

    return {
        "ok": not issues,
        "lockup_detected": bool(matches),
        "matches": matches[:5],
        "issues": issues,
        "tip": tip,
        "source": source,
    }


def scan(probe_internet=False):
    return {
        "audio": scan_audio(),
        "bluetooth": scan_bluetooth(),
        "network": scan_network(probe_internet=probe_internet),
    }
