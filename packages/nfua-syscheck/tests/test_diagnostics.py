#!/usr/bin/env python3
"""Deterministic unit & $NFUA_SYSROOT tests for nfua-syscheck diagnostics, M-110 gates, privacy & preflight."""
import json
import os
import pwd
import socket
import struct
import subprocess
import sys
import tempfile
import time

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
from nfua_syscheck import wire  # noqa: E402,F401
from nfua_syscheck import (  # noqa: E402
    audio_net,
    gpu_display,
    hw_audit,
    privacy,
    processes,
    safety,
    settings,
    shell_report,
    storage_mem,
    watchdog,
)
from nfua_common import automation  # noqa: E402
from nfua_common.testing import qt_exit  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("diagnostics")


def _w(base, rel, data):
    p = os.path.join(base, rel.lstrip("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    mode = "wb" if isinstance(data, (bytes, bytearray)) else "w"
    with open(p, mode) as f:
        f.write(data)
    return p


def _ln(base, rel, target):
    p = os.path.join(base, rel.lstrip("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if os.path.lexists(p):
        os.unlink(p)
    os.symlink(target, p)


def _fake_edid(name="TestMonitor", max_pclk_mhz=600, max_frl=6, dsc=True):
    """Build valid 256-byte EDID + CEA-861 extension with HDMI Forum VSDB."""
    edid = bytearray(256)
    edid[:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    # DTD 0: 148.5 MHz
    edid[54] = 0x02
    edid[55] = 0x3A
    # Monitor name descriptor at 72
    edid[72:77] = b"\x00\x00\x00\xfc\x00"
    nm = (name.encode("ascii")[:12] + b"\n").ljust(13, b" ")
    edid[77:90] = nm
    edid[126] = 1
    edid[127] = (256 - (sum(edid[:127]) % 256)) % 256

    ext = bytearray(128)
    ext[0] = 0x02
    ext[1] = 0x03
    ext[2] = 15  # dtd offset
    # Vendor-Specific Data Block (tag=3, len=10): HDMI Forum OUI d8 5d c4
    ext[4] = (3 << 5) | 10
    ext[5:8] = b"\xd8\x5d\xc4"
    ext[8] = 1
    ext[9] = max(1, min(255, int(max_pclk_mhz // 5)))
    ext[11] = (max_frl & 0x0F) << 4
    ext[14] = 0x80 if dsc else 0x00
    ext[127] = (256 - (sum(ext[:127]) % 256)) % 256
    edid[128:256] = ext
    return bytes(edid)


def sec_hw_audit_sysroot():
    with tempfile.TemporaryDirectory(prefix="nfua-sc-sys-") as sr:
        # CPU-direct root port + xHCI
        _w(sr, "/sys/devices/pci0000:00/0000:00:08.1/class", "0x060400\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:08.1/vendor", "0x1022\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:08.1/0000:2d:00.3/class", "0x0c0330\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:08.1/0000:2d:00.3/vendor", "0x1022\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:08.1/0000:2d:00.3/device", "0x149c\n")
        _ln(sr, "/sys/bus/pci/devices/0000:00:08.1", "../../../devices/pci0000:00/0000:00:08.1")
        _ln(sr, "/sys/bus/pci/devices/0000:2d:00.3", "../../../devices/pci0000:00/0000:00:08.1/0000:2d:00.3")

        # Chipset PCIe switch + xHCI
        _w(sr, "/sys/devices/pci0000:00/0000:00:01.2/class", "0x060400\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:01.2/0000:02:00.0/class", "0x0c0330\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:01.2/0000:02:00.0/vendor", "0x1022\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:01.2/0000:02:00.0/device", "0x43ee\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:01.2/0000:02:00.2/class", "0x060400\n")
        _ln(sr, "/sys/bus/pci/devices/0000:00:01.2", "../../../devices/pci0000:00/0000:00:01.2")
        _ln(sr, "/sys/bus/pci/devices/0000:02:00.0", "../../../devices/pci0000:00/0000:00:01.2/0000:02:00.0")
        _ln(sr, "/sys/bus/pci/devices/0000:02:00.2", "../../../devices/pci0000:00/0000:00:01.2/0000:02:00.2")

        # GPU downgraded x8 instead of x16, NVMe Gen3 instead of Gen4
        _w(sr, "/sys/devices/pci0000:00/0000:00:03.1/0000:2b:00.0/class", "0x030000\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:03.1/0000:2b:00.0/current_link_speed", "16.0 GT/s PCIe\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:03.1/0000:2b:00.0/max_link_speed", "16.0 GT/s PCIe\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:03.1/0000:2b:00.0/current_link_width", "8\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:03.1/0000:2b:00.0/max_link_width", "16\n")
        _ln(sr, "/sys/bus/pci/devices/0000:2b:00.0", "../../../devices/pci0000:00/0000:00:03.1/0000:2b:00.0")

        _w(sr, "/sys/devices/pci0000:00/0000:00:01.2/0000:04:00.0/class", "0x010802\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:01.2/0000:04:00.0/current_link_speed", "8.0 GT/s PCIe\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:01.2/0000:04:00.0/max_link_speed", "16.0 GT/s PCIe\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:01.2/0000:04:00.0/current_link_width", "4\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:01.2/0000:04:00.0/max_link_width", "4\n")
        _ln(sr, "/sys/bus/pci/devices/0000:04:00.0", "../../../devices/pci0000:00/0000:00:01.2/0000:04:00.0")

        # G-04: integrated Intel Iris Xe iGPU (LG Gram 0000:00:02.0): width 0 / max 255 -> ok, never warn
        _w(sr, "/sys/devices/pci0000:00/0000:00:02.0/class", "0x030000\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:02.0/vendor", "0x8086\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:02.0/device", "0x46a6\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:02.0/uevent", "DRIVER=i915\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:02.0/current_link_width", "0\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:02.0/max_link_width", "255\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:02.0/current_link_speed", "Unknown\n")
        _w(sr, "/sys/devices/pci0000:00/0000:00:02.0/max_link_speed", "Unknown\n")
        _ln(sr, "/sys/bus/pci/devices/0000:00:02.0", "../../../devices/pci0000:00/0000:00:02.0")

        # Mouse 1: clean CPU-direct on 2d:00.3, power=on
        m1 = "/sys/devices/pci0000:00/0000:00:08.1/0000:2d:00.3/usb3/3-1"
        _w(sr, m1 + "/bDeviceClass", "00\n")
        _w(sr, m1 + "/product", "Pro Gaming Mouse\n")
        _w(sr, m1 + "/power/control", "on\n")
        _w(sr, m1 + "/speed", "1000\n")
        _ln(sr, "/sys/bus/usb/devices/3-1", "../../../devices/pci0000:00/0000:00:08.1/0000:2d:00.3/usb3/3-1")
        _w(sr, "/sys/bus/usb/devices/3-1:1.0/bInterfaceClass", "03\n")
        _w(sr, "/sys/bus/usb/devices/3-1:1.0/bInterfaceSubClass", "01\n")
        _w(sr, "/sys/bus/usb/devices/3-1:1.0/bInterfaceProtocol", "02\n")

        # Hub + Keyboard 2 + USB Audio on chipset 02:00.0 with power=auto
        hub = "/sys/devices/pci0000:00/0000:00:01.2/0000:02:00.0/usb1/1-4"
        _w(sr, hub + "/bDeviceClass", "09\n")
        _w(sr, hub + "/product", "Monitor Hub\n")
        _ln(sr, "/sys/bus/usb/devices/1-4", "../../../devices/pci0000:00/0000:00:01.2/0000:02:00.0/usb1/1-4")

        kb = hub + "/1-4.2"
        _w(sr, kb + "/bDeviceClass", "00\n")
        _w(sr, kb + "/product", "Mechanical Keyboard\n")
        _w(sr, kb + "/power/control", "auto\n")
        _ln(sr, "/sys/bus/usb/devices/1-4.2", "../../../devices/pci0000:00/0000:00:01.2/0000:02:00.0/usb1/1-4/1-4.2")
        _w(sr, "/sys/bus/usb/devices/1-4.2:1.0/bInterfaceClass", "03\n")
        _w(sr, "/sys/bus/usb/devices/1-4.2:1.0/bInterfaceSubClass", "01\n")
        _w(sr, "/sys/bus/usb/devices/1-4.2:1.0/bInterfaceProtocol", "01\n")

        aud = "/sys/devices/pci0000:00/0000:00:01.2/0000:02:00.0/usb1/1-5"
        _w(sr, aud + "/bDeviceClass", "00\n")
        _w(sr, aud + "/product", "USB Capture Mic\n")
        _ln(sr, "/sys/bus/usb/devices/1-5", "../../../devices/pci0000:00/0000:00:01.2/0000:02:00.0/usb1/1-5")
        _w(sr, "/sys/bus/usb/devices/1-5:1.0/bInterfaceClass", "01\n")

        old_sr = os.environ.get("NFUA_SYSROOT")
        os.environ["NFUA_SYSROOT"] = sr
        try:
            res = hw_audit.scan()
        finally:
            if old_sr is None:
                os.environ.pop("NFUA_SYSROOT", None)
            else:
                os.environ["NFUA_SYSROOT"] = old_sr

        by_id = {u["id"]: u for u in res["usb_peripherals"]}
        t.eq(by_id["3-1"]["controller_kind"], "cpu_direct", "mouse on CPU-direct xHCI", by_id["3-1"])
        t.eq(by_id["3-1"]["severity"], "ok", "clean mouse has ok severity")
        kbi = by_id["1-4.2"]
        t.eq(kbi["controller_kind"], "chipset", "keyboard on chipset switch", kbi)
        t.ok("Monitor Hub" in kbi["hubs"], "intermediate monitor USB hub flagged", kbi)
        t.eq(kbi["power_control"], "auto", "autosuspend auto detected")
        t.ok(any("USB Capture Mic" in s for s in kbi["shared_with"]), "controller sharing with audio flagged", kbi)

        pcie = {p["bdf"]: p for p in res["pcie_devices"]}
        t.eq(pcie["0000:2b:00.0"]["status"], "warn", "GPU x8 instead of x16 flagged as warn", pcie["0000:2b:00.0"])
        t.eq(pcie["0000:04:00.0"]["status"], "info", "NVMe Gen3 instead of Gen4 flagged as info", pcie["0000:04:00.0"])
        igpu = pcie["0000:00:02.0"]
        t.eq(igpu["status"], "ok", "G-04: integrated i915 iGPU (0/255 link width) is ok, not warn", igpu)
        t.ok("downgraded" not in igpu["note"].lower() and "x255" not in igpu["note"].lower(),
             "G-04: integrated i915 note does not report x0/x255 downgrade", igpu)


def sec_gpu_display_ram_storage():
    with tempfile.TemporaryDirectory(prefix="nfua-sc-gd-") as sr:
        # Mock DRM HDMI + DP connectors
        _w(sr, "/sys/class/drm/card1/device/vendor", "0x10de\n")
        _ln(sr, "/sys/class/drm/card1/device/driver", "../../nvidia")
        _w(sr, "/sys/class/drm/card1/device/ras/ue_count", "1\n")
        _w(sr, "/sys/class/drm/card1-HDMI-A-1/status", "connected\n")
        _w(sr, "/sys/class/drm/card1-HDMI-A-1/enabled", "enabled\n")
        _w(sr, "/sys/class/drm/card1-HDMI-A-1/edid", _fake_edid("Gaming4K", 600, 6, True))
        _w(sr, "/sys/class/drm/card1-HDMI-A-1/scdc_status", "frl_rate=2 ced=5 dsc=1\n")

        # Mock DP 2.1 UHBR20 DPCD
        dpcd = bytearray(0x220)
        dpcd[0x100] = 0x02  # UHBR20
        dpcd[0x101] = 4     # 4 lanes
        dpcd[0x160] = 0x00  # DSC off
        _w(sr, "/sys/class/drm/card1-DP-1/status", "connected\n")
        _w(sr, "/sys/class/drm/card1-DP-1/enabled", "enabled\n")
        _w(sr, "/sys/class/drm/card1-DP-1/dpcd", bytes(dpcd))

        # Mock Audio Dummy Output & Network
        _w(sr, "/run/user/1000/syscheck_audio_sink", "auto_null\n")
        _w(sr, "/sys/class/net/eth0/operstate", "up\n")
        _w(sr, "/proc/net/route", "Iface\tDestination\tGateway\tFlags\neth0\t00000000\t010200C0\t0003\n")
        _w(sr, "/etc/resolv.conf", "nameserver 192.0.2.53\n")

        # Mock RAM EDAC/OOM/DMI/GRUB + NTFS RO
        _w(sr, "/sys/devices/system/edac/mc/mc0/ce_count", "0\n")
        _w(sr, "/sys/devices/system/edac/mc/mc0/ue_count", "2\n")
        _w(sr, "/proc/vmstat", "oom_kill 1\n")
        _w(sr, "/proc/meminfo", "MemTotal:       32768000 kB\nMemAvailable:   16384000 kB\n")
        _w(sr, "/sys/firmware/dmi/memory_text",
           "Memory Device\n\tSize: 16 GB\n\tLocator: DIMM_A1\n\tBank Locator: P0 CHANNEL A\n"
           "\tSpeed: 6000 MT/s\n\tConfigured Memory Speed: 4800 MT/s\n")
        _w(sr, "/boot/grub/grub.cfg", "menuentry 'NFUA OS' {}\nmenuentry 'Memory test (memtest86+x64.bin)' {}\n")
        _w(sr, "/proc/mounts", "/dev/nvme1n1p2 /mnt/win ntfs3 ro,relatime 0 0\n")

        old_sr = os.environ.get("NFUA_SYSROOT")
        os.environ["NFUA_SYSROOT"] = sr
        try:
            links = gpu_display.display_links()
            vram = gpu_display.scan_vram_health()
            an = audio_net.scan()
            ram = storage_mem.scan_ram_health()
            st = storage_mem.scan_storage()
        finally:
            if old_sr is None:
                os.environ.pop("NFUA_SYSROOT", None)
            else:
                os.environ["NFUA_SYSROOT"] = old_sr

        by_c = {c["connector"]: c for c in links["connectors"]}
        t.eq(by_c["HDMI-A-1"]["dsc_state"], "DSC Active", "HDMI SCDC DSC active decoded")
        t.eq(by_c["HDMI-A-1"]["ced_errors"], 5, "HDMI CED errors decoded")
        t.ok("UHBR20" in by_c["DP-1"]["link"], "DP 2.1 UHBR20 decoded", by_c["DP-1"])
        t.eq(by_c["DP-1"]["dsc_state"], "Uncompressed", "DP 2.1 uncompressed decoded")
        t.ok(not vram["ok"], "RAS UE VRAM error flagged")
        t.ok(an["audio"]["dummy_output"], "Dummy Output audio detected")
        t.ok(an["bluetooth"]["ok"] is True, "Clean mock sysroot without BT klog reports bluetooth OK")
        t.ok(an["network"]["link_ok"] and an["network"]["router_ok"] and an["network"]["dns_ok"], "Network 3-step OK")
        t.ok(not ram["ok"] and ram["edac_ue"] == 2 and ram["oom_kills"] == 1, "EDAC UE + OOM flagged", ram)
        t.eq(ram["dmi"]["channel_mode"], "Single-channel", "Single-channel detected")
        t.ok(len(ram["dmi"]["below_rated"]) == 1, "Below-rated XMP/EXPO detected", ram["dmi"])
        t.eq(ram["memtest_entry"], "Memory test (memtest86+x64.bin)", "GRUB memtest86+ entry parsed")
        t.ok(any("Fast Startup" in i for i in st["issues"]), "Read-only NTFS Fast Startup explained", st["issues"])

    # Tier 2 live RAM test & offscreen VRAM test skip
    ram_res = storage_mem.run_quick_ram_test(target_mb=8)
    t.ok(ram_res["ran"] and ram_res["ok"] and ram_res["errors"] == 0, "Quick Live RAM mmap test passes", ram_res)
    old_plat = os.environ.get("QT_QPA_PLATFORM")
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    try:
        v_skip = gpu_display.run_quick_vram_test()
    finally:
        if old_plat is None:
            os.environ.pop("QT_QPA_PLATFORM", None)
        else:
            os.environ["QT_QPA_PLATFORM"] = old_plat
    t.ok(not v_skip["ran"] and "offscreen" in v_skip["skipped_reason"].lower(), "VRAM test cleanly skips on offscreen")


def sec_privacy_and_gates():
    # Dynamic identity tokens + RFC 5737 test IP + dynamically built private IP (never literal in source!)
    pw = pwd.getpwuid(os.getuid())
    priv_ip = ".".join(["192", "168", "1", "42"])
    host = socket.gethostname().split(".")[0]
    raw = (
        "User: %s Home: %s/secret Host: %s IP: %s TestIP: 192.0.2.10 "
        "MAC: AA:BB:CC:DD:EE:FF S/N: ABC1234567 Token: Bearer abcdef1234567890"
        % (pw.pw_name, pw.pw_dir, host, priv_ip)
    )
    clean = privacy.scrub(raw)
    t.ok(pw.pw_dir not in clean, "home path scrubbed", clean)
    t.ok(priv_ip not in clean and "192.0.2.10" not in clean, "IPs scrubbed", clean)
    t.ok("AA:BB:CC:DD:EE:FF" not in clean, "MAC scrubbed", clean)
    t.ok("ABC1234567" not in clean, "Serial scrubbed", clean)
    t.ok("abcdef1234567890" not in clean, "Bearer token scrubbed", clean)
    if len(pw.pw_name) >= 3 and pw.pw_name.lower() not in ("user", "root"):
        t.ok(pw.pw_name not in clean, "username scrubbed", clean)
    if len(host) >= 3 and host.lower() not in ("localhost", "ubuntu"):
        t.ok(host not in clean, "hostname scrubbed", clean)

    # M-110 agent-session gates
    for prefix in automation.prefixes():
        marker = prefix + "TEST"
        saved = {k: os.environ.pop(k) for k in list(os.environ) if automation.is_marker(k)}
        try:
            os.environ[marker] = "1"
            t.ok(safety.agent_session(), "%s detected as agent session" % marker)
            t.ok(audio_net.restart_audio_stack().get("refused"), "%s refuses audio restart" % marker)
            t.ok(audio_net.flush_dns().get("refused"), "%s refuses dns flush" % marker)
            t.ok(storage_mem.repair_packages().get("refused"), "%s refuses package repair" % marker)
            t.ok(storage_mem.trigger_boot_memtest().get("refused"), "%s refuses boot memtest" % marker)
            t.ok(watchdog.set_timer_enabled(True).get("refused"), "%s refuses timer enable" % marker)
            t.ok(processes.close_cleanly(os.getpid()).get("refused"), "%s refuses close_cleanly" % marker)
        finally:
            os.environ.pop(marker, None)
            os.environ.update(saved)

    # Watchdog fullscreen skip
    wskip = watchdog.run_watchdog(dry_run=True, fullscreen_override=True)
    t.ok(wskip["skipped"] is True, "watchdog skips during fullscreen game")


def sec_wineprefix_gate_and_preflight():
    # Spawn a dummy visible "game" sharing WINEPREFIX with helper, verify helper is NOT flagged
    # Spawn an orphaned helper with an unused WINEPREFIX? Tested via mocked sysroot proc tree!
    with tempfile.TemporaryDirectory(prefix="nfua-sc-proc-") as sr:
        _w(sr, "/proc/uptime", "7200.0 0.0\n")
        # Pid 100: active game sharing /tmp/pfx_active
        _w(sr, "/proc/100/stat", "100 (game.exe) S 1 1 1 0 -1 4194304 0 0 0 0 5000 100 0 0 20 0 1 0 1000\n")
        _w(sr, "/proc/100/comm", "game.exe\n")
        _w(sr, "/proc/100/cmdline", b"game.exe\x00")
        _w(sr, "/proc/100/environ", b"WINEPREFIX=/tmp/pfx_active\x00SteamGameId=730\x00")
        # Pid 101: explorer.exe sharing /tmp/pfx_active (MUST NOT be flagged)
        _w(sr, "/proc/101/stat", "101 (explorer.exe) S 1 1 1 0 -1 4194304 0 0 0 0 1 1 0 0 20 0 1 0 1000\n")
        _w(sr, "/proc/101/comm", "explorer.exe\n")
        _w(sr, "/proc/101/cmdline", b"explorer.exe\x00")
        _w(sr, "/proc/101/environ", b"WINEPREFIX=/tmp/pfx_active\x00")
        # Pid 102: orphaned xalia.exe on dead prefix /tmp/pfx_old (MUST be flagged)
        _w(sr, "/proc/102/stat", "102 (xalia.exe) S 1 1 1 0 -1 4194304 0 0 0 0 1 1 0 0 20 0 1 0 1000\n")
        _w(sr, "/proc/102/comm", "xalia.exe\n")
        _w(sr, "/proc/102/cmdline", b"xalia.exe\x00")
        _w(sr, "/proc/102/environ", b"WINEPREFIX=/tmp/pfx_old\x00")

        old_sr = os.environ.get("NFUA_SYSROOT")
        os.environ["NFUA_SYSROOT"] = sr
        try:
            res = processes.scan(mapped_pids={100}, tray_pids=set(), idle_minutes=30, ignore_list=set(), laptop_override=False)
        finally:
            if old_sr is None:
                os.environ.pop("NFUA_SYSROOT", None)
            else:
                os.environ["NFUA_SYSROOT"] = old_sr

        orphan_pids = [o["pid"] for o in res["orphans"]]
        t.ok(101 not in orphan_pids, "Wine helper sharing active game WINEPREFIX is NOT flagged", orphan_pids)
        t.ok(102 in orphan_pids, "Orphaned Wine helper with no active game IS flagged", orphan_pids)

    # Fast preflight CLI <= 0.25 s
    t0 = time.monotonic()
    r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--preflight", "--json"],
                       capture_output=True, text=True, timeout=5)
    dt = time.monotonic() - t0
    t.eq(r.returncode, 0, "--preflight --json exits 0", r.stderr)
    data = json.loads(r.stdout)
    t.ok("elapsed_ms" in data and data["elapsed_ms"] <= 250.0,
         "preflight internal elapsed_ms <= 250ms", (data.get("elapsed_ms"), dt))

    r2 = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--display-link-json"],
                        capture_output=True, text=True, timeout=5)
    t.eq(r2.returncode, 0, "--display-link-json exits 0", r2.stderr)
    d2 = json.loads(r2.stdout)
    t.ok("connectors" in d2, "--display-link-json returns connectors list")


t.section(sec_hw_audit_sysroot)
t.section(sec_gpu_display_ram_storage)
t.section(sec_privacy_and_gates)
t.section(sec_wineprefix_gate_and_preflight)


def sec_adversarial_regressions():
    # 1. No automatic `sudo -n` anywhere in nfua_syscheck package
    sudo_hits = []
    pkg_dir = os.path.join(ROOT, "nfua_syscheck")
    for dp, _dirs, fns in os.walk(pkg_dir):
        for fn in fns:
            if not fn.endswith(".py"):
                continue
            fp = os.path.join(dp, fn)
            with open(fp, encoding="utf-8") as f:
                txt = f.read()
            if '"sudo"' in txt and '"-n"' in txt:
                sudo_hits.append(os.path.relpath(fp, ROOT))
    t.eq(sudo_hits, [], "zero sudo -n calls in nfua_syscheck", sudo_hits)

    # 2. P0 #1 & P0 #2: Python daemon protection, --type=gpu-process parent window, SNI parsing,
    #    orphan Wine helper with SteamGameId NOT disabling orphan/fullscreen checks, and default ~/.wine
    with tempfile.TemporaryDirectory(prefix="nfua-sc-adv-") as sr:
        _w(sr, "/proc/uptime", "7200.0 0.0\n")
        # Pid 200: NFUA Python daemon (comm=python3.14, argv=/usr/lib/nfua/nfua-taskbar/taskbar.py, GPU fd, 0 windows)
        _w(sr, "/proc/200/stat", "200 (python3.14) S 1 200 200 0 -1 4194304 0 0 0 0 1 1 0 0 20 0 1 0 100\n")
        _w(sr, "/proc/200/comm", "python3.14\n")
        _w(sr, "/proc/200/cmdline", b"/usr/bin/python3.14\x00/usr/lib/nfua/nfua-taskbar/taskbar.py\x00")
        _w(sr, "/proc/200/environ", b"")
        _ln(sr, "/proc/200/fd/3", "/dev/dri/renderD128")

        # Pid 201: mapped browser main window + Pid 202: child --type=gpu-process (0 mapped windows of its own)
        _w(sr, "/proc/201/stat", "201 (chrome) S 1 201 201 0 -1 4194304 0 0 0 0 100 10 0 0 20 0 1 0 100\n")
        _w(sr, "/proc/201/comm", "chrome\n")
        _w(sr, "/proc/201/cmdline", b"/opt/browser/chrome\x00")
        _w(sr, "/proc/201/environ", b"")
        _ln(sr, "/proc/201/exe", "/opt/browser/chrome")

        _w(sr, "/proc/202/stat", "202 (chrome) S 201 201 201 0 -1 4194304 0 0 0 0 1 1 0 0 20 0 1 0 100\n")
        _w(sr, "/proc/202/comm", "chrome\n")
        _w(sr, "/proc/202/cmdline", b"/opt/browser/chrome\x00--type=gpu-process\x00")
        _w(sr, "/proc/202/environ", b"")
        _ln(sr, "/proc/202/exe", "/opt/browser/chrome")
        _ln(sr, "/proc/202/fd/3", "/dev/dri/renderD128")

        # Pid 203: truly stuck idle ghost GPU app (not protected, 0 windows, >30m idle)
        _w(sr, "/proc/203/stat", "203 (stuckviewer) S 1 203 203 0 -1 4194304 0 0 0 0 1 1 0 0 20 0 1 0 100\n")
        _w(sr, "/proc/203/comm", "stuckviewer\n")
        _w(sr, "/proc/203/cmdline", b"/usr/bin/stuckviewer\x00")
        _w(sr, "/proc/203/environ", b"")
        _ln(sr, "/proc/203/fd/3", "/dev/dri/renderD128")

        # Pid 204: orphaned wineserver inheriting SteamGameId=730 (must NOT count as active game or fullscreen!)
        _w(sr, "/proc/204/stat", "204 (wineserver) S 1 204 204 0 -1 4194304 0 0 0 0 1 1 0 0 20 0 1 0 1000\n")
        _w(sr, "/proc/204/comm", "wineserver\n")
        _w(sr, "/proc/204/cmdline", b"wineserver\x00")
        _w(sr, "/proc/204/environ", b"WINEPREFIX=/tmp/pfx_dead\x00SteamGameId=730\x00")

        # Pid 205: live game on default ~/.wine (no WINEPREFIX env) + Pid 206: explorer.exe on default ~/.wine
        _w(sr, "/proc/205/stat", "205 (realgame.exe) S 1 205 205 0 -1 4194304 0 0 0 0 5000 100 0 0 20 0 1 0 1000\n")
        _w(sr, "/proc/205/comm", "realgame.exe\n")
        _w(sr, "/proc/205/cmdline", b"realgame.exe\x00")
        _w(sr, "/proc/205/environ", b"")

        _w(sr, "/proc/206/stat", "206 (explorer.exe) S 1 206 206 0 -1 4194304 0 0 0 0 1 1 0 0 20 0 1 0 1000\n")
        _w(sr, "/proc/206/comm", "explorer.exe\n")
        _w(sr, "/proc/206/cmdline", b"explorer.exe\x00")
        _w(sr, "/proc/206/environ", b"")

        old_sr = os.environ.get("NFUA_SYSROOT")
        os.environ["NFUA_SYSROOT"] = sr
        try:
            res = processes.scan(mapped_pids={201, 205}, tray_pids=set(), idle_minutes=30,
                                 ignore_list=set(), laptop_override=False, sample_interval=0.0)
            fs_active = watchdog.fullscreen_game_active()
        finally:
            if old_sr is None:
                os.environ.pop("NFUA_SYSROOT", None)
            else:
                os.environ["NFUA_SYSROOT"] = old_sr

        stuck_pids = [x["pid"] for x in res["stuck_gpu"]]
        orphan_pids = [x["pid"] for x in res["orphans"]]
        t.ok(200 not in stuck_pids, "NFUA Python daemon protected even with comm=python3.14", stuck_pids)
        t.ok(202 not in stuck_pids, "--type=gpu-process protected by mapped parent window", stuck_pids)
        t.ok(203 in stuck_pids, "truly stuck hidden GPU process flagged", stuck_pids)
        t.ok(204 in orphan_pids, "orphaned wineserver with SteamGameId still flagged as orphan", orphan_pids)
        t.ok(206 not in orphan_pids, "explorer.exe sharing default ~/.wine with active game is protected", orphan_pids)
        t.ok(not fs_active, "orphaned wineserver with SteamGameId does NOT lock fullscreen_game_active")

    # Well-known SNI bus parser check & live interval CPU sampling check
    sni = processes._parse_sni_items("([':1.42/org/ayatana/NotificationItem/foo', 'org.kde.StatusNotifierItem-4321-1/StatusNotifierItem'],)")
    t.eq(sni, [":1.42", "org.kde.StatusNotifierItem-4321-1"], "SNI parser handles both unique and well-known names", sni)
    busy = subprocess.Popen([sys.executable, "-c", "x=0\nwhile True:\n x=(x+1)&0xff"], stdin=subprocess.DEVNULL)
    try:
        s1 = processes._sample_cpu_ticks([busy.pid])
        time.sleep(0.22)
        s2 = processes._sample_cpu_ticks([busy.pid])
        t.ok(busy.pid in s1 and busy.pid in s2 and s2[busy.pid][0] > s1[busy.pid][0],
             "live interval CPU sampler measures active process ticks", (s1, s2))
    finally:
        busy.kill()
        busy.wait()

    # 3. P0 #3: Fail-closed /proc ancestor check under cleared env (root=True)
    # Unreadable / nonexistent proc tree -> fail closed (-1)
    why_missing = safety.gate(env={}, root=True, proc="/nonexistent-proc-tree")
    t.ok(why_missing is not None and "fail closed" in why_missing.lower(),
         "safety.gate(root=True) fails closed on unreadable /proc", why_missing)
    # Mock /proc where parent process has an agent marker even though current env is cleared
    agent_env_line = ("%sTEST=1\x00" % automation.prefixes()[0]).encode()
    with tempfile.TemporaryDirectory(prefix="nfua-sc-gate-") as mp:
        pid = os.getpid()
        ppid = os.getppid()
        _w(mp, "/%d/environ" % pid, b"PATH=/usr/bin\x00")
        _w(mp, "/%d/stat" % pid, "%d (python3) S %d 1 1 0 0 0 0 0 0 0 0 0 0 0 20 0 1 0 1\n" % (pid, ppid))
        _w(mp, "/%d/environ" % ppid, agent_env_line)
        _w(mp, "/%d/stat" % ppid, "%d (sh) S 1 1 1 0 0 0 0 0 0 0 0 0 0 20 0 1 0 1\n" % ppid)
        why_tree = safety.gate(env={}, root=True, proc=mp)
        t.ok(why_tree is not None and "ancestor" in why_tree.lower(),
             "safety.gate(root=True) catches cleared-env agent ancestor in /proc", why_tree)

    # 3b. M-126 UID boundary: non-root user with UID-0 ancestor PermissionError (lightdm) -> fixes allowed;
    #     agent ancestor -> blocked; root/same-UID PermissionError -> fail closed.
    import builtins
    import shutil
    import types
    with tempfile.TemporaryDirectory(prefix="nfua-sc-m126-") as mp:
        pid = os.getpid()
        ppid = os.getppid()
        uid_lightdm = 40001
        uid_agent = 40002
        _w(mp, "/%d/environ" % pid, b"PATH=/usr/bin\x00")
        _w(mp, "/%d/stat" % pid, "%d (python3) S %d 1 1 0 0 0 0 0 0 0 0 0 0 0 20 0 1 0 1\n" % (pid, ppid))
        _w(mp, "/%d/environ" % ppid, b"XDG_SESSION_CLASS=user\x00")
        _w(mp, "/%d/stat" % ppid, "%d (xfce4-session) S %d 1 1 0 0 0 0 0 0 0 0 0 0 0 20 0 1 0 1\n" % (ppid, uid_lightdm))
        _w(mp, "/%d/environ" % uid_lightdm, b"HOME=/\x00")
        _w(mp, "/%d/stat" % uid_lightdm, "%d (lightdm) S 1 1 1 0 0 0 0 0 0 0 0 0 0 20 0 1 0 1\n" % uid_lightdm)
        _w(mp, "/%d/environ" % uid_agent, ("%sTEST=1\x00" % automation.prefixes()[0]).encode())
        _w(mp, "/%d/stat" % uid_agent, "%d (agent-parent) S %d 1 1 0 0 0 0 0 0 0 0 0 0 0 20 0 1 0 1\n" % (uid_agent, uid_lightdm))

        uid_map = {
            os.path.realpath(os.path.join(mp, str(pid))): 1000,
            os.path.realpath(os.path.join(mp, str(ppid))): 1000,
            os.path.realpath(os.path.join(mp, str(uid_lightdm))): 0,
            os.path.realpath(os.path.join(mp, str(uid_agent))): 1000,
        }
        locked_envs = {
            os.path.realpath(os.path.join(mp, str(uid_lightdm), "environ")),
        }
        orig_geteuid = os.geteuid
        orig_stat = os.stat
        orig_open = builtins.open
        orig_which = shutil.which
        state = {"euid": 1000}

        def fake_stat(path, *a, **kw):
            st = orig_stat(path, *a, **kw)
            real = os.path.realpath(path)
            if real in uid_map:
                vals = list(st)
                vals[4] = uid_map[real]
                return os.stat_result(vals)
            return st

        def fake_open(path, *a, **kw):
            if isinstance(path, (str, bytes, os.PathLike)) and os.path.realpath(path) in locked_envs:
                raise PermissionError(13, "Permission denied", path)
            return orig_open(path, *a, **kw)

        saved_env = dict(os.environ)
        try:
            os.geteuid = lambda: state["euid"]
            os.stat = fake_stat
            builtins.open = fake_open
            shutil.which = lambda _cmd: None

            # Non-root (euid 1000) hitting UID-0 lightdm PermissionError -> None (fixes allowed)
            why_user = safety.gate(env={}, root=True, proc=mp)
            t.eq(why_user, None,
                 "M-126: non-root safety.gate(root=True) allows fixes at UID-0 ancestor PermissionError", why_user)

            # Verify storage_mem callers pass gate when non-root hits UID-0 ancestor PermissionError
            for k in list(os.environ):
                if automation.is_marker(k) or k in ("NFUA_TEST_NO_ROOT", "NFUA_TEST_SUDO_SHIM", "NFUA_SYSCHECK_READONLY"):
                    os.environ.pop(k, None)
            orig_gate = safety.gate
            safety.gate = lambda env=None, root=False, proc=mp: orig_gate(env=env, root=root, proc=mp)
            try:
                rp_res = storage_mem.repair_packages()
                t.ok(not rp_res.get("refused"),
                     "M-126: repair_packages passes gate for non-root desktop user with UID-0 ancestor", rp_res)
                with tempfile.TemporaryDirectory(prefix="nfua-sc-memtest-") as sr_mt:
                    _w(sr_mt, "/boot/grub/grub.cfg", "menuentry 'Memory test (memtest86+)' {}\n")
                    os.environ["NFUA_SYSROOT"] = sr_mt
                    bm_res = storage_mem.trigger_boot_memtest(reboot_now=False)
                t.ok(not bm_res.get("refused"),
                     "M-126: trigger_boot_memtest passes gate for non-root desktop user with UID-0 ancestor", bm_res)

                # Now point current pid's parent to agent-marked same-UID ancestor before lightdm -> blocked!
                _w(mp, "/%d/stat" % pid, "%d (python3) S %d 1 1 0 0 0 0 0 0 0 0 0 0 0 20 0 1 0 1\n" % (pid, uid_agent))
                why_agent = safety.gate(env={}, root=True, proc=mp)
                t.ok(why_agent is not None and "ancestor" in why_agent.lower(),
                     "M-126: agent ancestor before UID-0 ancestor still blocks safety.gate(root=True)", why_agent)
                rp_blk = storage_mem.repair_packages()
                bm_blk = storage_mem.trigger_boot_memtest(reboot_now=False)
                t.ok(rp_blk.get("refused") is True and bm_blk.get("refused") is True,
                     "M-126: repair_packages & trigger_boot_memtest refuse agent ancestor", (rp_blk, bm_blk))
            finally:
                safety.gate = orig_gate

            # Root (euid 0) hitting PermissionError on UID-0 ancestor still fails closed
            _w(mp, "/%d/stat" % pid, "%d (python3) S %d 1 1 0 0 0 0 0 0 0 0 0 0 0 20 0 1 0 1\n" % (pid, ppid))
            state["euid"] = 0
            why_root = safety.gate(env={}, root=True, proc=mp)
            t.ok(why_root is not None and "fail closed" in why_root.lower(),
                 "M-126: euid 0 hitting PermissionError still fails closed", why_root)

            # Non-root hitting same-UID PermissionError still fails closed
            state["euid"] = 1000
            uid_map[os.path.realpath(os.path.join(mp, str(uid_lightdm)))] = 1000
            why_same = safety.gate(env={}, root=True, proc=mp)
            t.ok(why_same is not None and "fail closed" in why_same.lower(),
                 "M-126: non-root same-UID PermissionError still fails closed", why_same)
        finally:
            os.environ.clear()
            os.environ.update(saved_env)
            shutil.which = orig_which
            builtins.open = orig_open
            os.stat = orig_stat
            os.geteuid = orig_geteuid

    # 4. P1 #4: Privacy scrubber edge cases
    p_text = (
        "time 12:34:56 BDF 0000:2b:00.0 IP6_a 2001:db8::1 IP6_b fe80::1ff:fe23:4567:890a%%eth0 "
        "Serial Number: XYZ-987654 JSON={\"access_token\": \"secret_tok_99\"} "
        "BT bluez_output.AA_BB_CC_DD_EE_FF.1 FQDN %s Path /home/someuser123/docs/log.txt"
        % socket.getfqdn()
    )
    p_clean = privacy.scrub(p_text)
    t.ok("12:34:56" in p_clean, "HH:MM:SS timestamp preserved", p_clean)
    t.ok("0000:2b:00.0" in p_clean, "PCIe BDF preserved", p_clean)
    t.ok("2001:db8::1" not in p_clean and "fe80::1ff:fe23:4567:890a" not in p_clean, "IPv6 mid-:: and %zone scrubbed", p_clean)
    t.ok("XYZ-987654" not in p_clean, "Serial Number value scrubbed", p_clean)
    t.ok("secret_tok_99" not in p_clean, "JSON quoted access_token scrubbed", p_clean)
    t.ok("AA_BB_CC_DD_EE_FF" not in p_clean, "Underscore BlueZ MAC scrubbed", p_clean)
    t.ok("someuser123" not in p_clean and "/docs/log.txt" not in p_clean, "Home subpath collapsed cleanly", p_clean)
    fqdn = socket.getfqdn()
    if len(fqdn) >= 3 and fqdn.lower() not in ("localhost", "ubuntu"):
        t.ok(fqdn not in p_clean, "FQDN hostname scrubbed", p_clean)

    # 5. P1 #5: Malformed procfs & available_mb=0 handling
    with tempfile.TemporaryDirectory(prefix="nfua-sc-mal-") as sr:
        _w(sr, "/proc/vmstat", "oom_kill\n")
        _w(sr, "/proc/meminfo", "MemTotal:\nMemAvailable: 0 kB\n")
        old_sr = os.environ.get("NFUA_SYSROOT")
        os.environ["NFUA_SYSROOT"] = sr
        try:
            ram_mal = storage_mem.scan_ram_health()
            ram_zero = storage_mem.run_quick_ram_test(target_mb=16)
        finally:
            if old_sr is None:
                os.environ.pop("NFUA_SYSROOT", None)
            else:
                os.environ["NFUA_SYSROOT"] = old_sr
        t.eq(ram_mal["oom_kills"], 0, "malformed vmstat line does not crash")
        t.eq(ram_mal["available_mb"], 0, "MemAvailable 0 parsed cleanly")
        t.ok(not ram_zero["ran"] and "0" in ram_zero["message"], "available_mb=0 skips instead of 2048 fallback", ram_zero)

    # 6. P1 #6: Honest VRAM test when readback API is unavailable (never silent false-pass)
    class _FakeGLFuncs:
        def glGetString(self, _):
            return "Simulated Hardware GPU"

    class _FakeCtx:
        def setFormat(self, _): pass
        def create(self): return True
        def makeCurrent(self, _): return True
        def doneCurrent(self): pass
        def getProcAddress(self, _): return 0

    class _FakeSurf:
        def setFormat(self, _): pass
        def create(self): pass
        def isValid(self): return True
        def destroy(self): pass

    import PyQt6.QtGui as _qtg
    import PyQt6.QtOpenGL as _qto
    orig_vals = (
        os.environ.get("QT_QPA_PLATFORM"),
        _qtg.QGuiApplication.instance,
        _qtg.QOffscreenSurface,
        _qtg.QOpenGLContext,
        _qto.QOpenGLVersionFunctionsFactory.get,
    )
    os.environ["QT_QPA_PLATFORM"] = "xcb"
    _qtg.QGuiApplication.instance = staticmethod(lambda: object())
    _qtg.QOffscreenSurface = _FakeSurf
    _qtg.QOpenGLContext = _FakeCtx
    _qto.QOpenGLVersionFunctionsFactory.get = staticmethod(lambda *_a: _FakeGLFuncs())
    try:
        vres = gpu_display.run_quick_vram_test()
    finally:
        if orig_vals[0] is None:
            os.environ.pop("QT_QPA_PLATFORM", None)
        else:
            os.environ["QT_QPA_PLATFORM"] = orig_vals[0]
        _qtg.QGuiApplication.instance = orig_vals[1]
        _qtg.QOffscreenSurface = orig_vals[2]
        _qtg.QOpenGLContext = orig_vals[3]
        _qto.QOpenGLVersionFunctionsFactory.get = orig_vals[4]
    t.ok(not vres["ran"] and "unverified" in vres["skipped_reason"].lower(),
         "VRAM test honestly skips as unverified when readback API is absent", vres)

    # 7. Test-isolation guard: run_doctor() skips real nfua-shell --doctor inside tests
    old_sr = os.environ.pop("NFUA_SYSROOT", None)
    old_allow = os.environ.pop("NFUA_SYSCHECK_ALLOW_DOCTOR", None)
    try:
        doc_res = shell_report.run_doctor()
        t.ok(not doc_res["ran"] and doc_res["ok"], "run_doctor skips real nfua-shell --doctor in test mode", doc_res)
    finally:
        if old_sr is not None:
            os.environ["NFUA_SYSROOT"] = old_sr
        if old_allow is not None:
            os.environ["NFUA_SYSCHECK_ALLOW_DOCTOR"] = old_allow


def sec_bluetooth_lockup():
    # 1. Clean kernel log via klog_text -> ok is True
    bt_clean = audio_net.scan_bluetooth(
        klog_text="Bluetooth: Core ver 2.22\nBluetooth: hci0: Firmware loaded\n"
    )
    t.ok(bt_clean["ok"] is True, "clean kernel log -> bluetooth.ok is True", bt_clean)
    t.eq(bt_clean["issues"], [], "clean kernel log has no issues")
    t.eq(bt_clean["tip"], "", "clean kernel log has empty tip")

    # 2. AX200/AX201 -19 kernel log via klog_text -> ok is False + issue + recovery tip
    bt_err = audio_net.scan_bluetooth(
        klog_text=(
            "Bluetooth: hci0: Found device firmware: intel/ibt-20-1-3.sfi\n"
            "Bluetooth: hci0: FW download error recovery failed (-19)\n"
        )
    )
    t.ok(bt_err["ok"] is False, "AX200 -19 klog_text -> bluetooth.ok is False", bt_err)
    t.ok(bool(bt_err["issues"]), "AX200 -19 populates issues", bt_err["issues"])
    t.ok(
        "power-off" in bt_err["tip"].lower()
        and "10 second" in bt_err["tip"].lower()
        and "cold boot" in bt_err["tip"].lower(),
        "AX200 -19 tip advises full power-off for 10 seconds / cold boot",
        bt_err["tip"],
    )

    # 3. btusb -19 variant via klog_text
    bt_usb = audio_net.scan_bluetooth(klog_text="btusb 1-6:1.0: probe failed with error -19\n")
    t.ok(bt_usb["ok"] is False and bool(bt_usb["issues"]), "btusb -19 detected", bt_usb)

    # 4. Mock sysroot /run/user/1000/syscheck_bt_klog via audio_net.scan()
    with tempfile.TemporaryDirectory(prefix="nfua-sc-bt-") as sr:
        _w(sr, "/run/user/1000/syscheck_audio_sink", "alsa_output.pci-0000_00_1f.3.analog-stereo\n")
        _w(sr, "/sys/class/net/eth0/operstate", "up\n")
        _w(sr, "/proc/net/route", "Iface\tDestination\tGateway\tFlags\neth0\t00000000\t010200C0\t0003\n")
        _w(sr, "/etc/resolv.conf", "nameserver 192.0.2.53\n")
        _w(
            sr,
            "/run/user/1000/syscheck_bt_klog",
            "Bluetooth: hci0: FW download error recovery failed (-19)\n",
        )
        old_sr = os.environ.get("NFUA_SYSROOT")
        os.environ["NFUA_SYSROOT"] = sr
        try:
            an_bt = audio_net.scan()
        finally:
            if old_sr is None:
                os.environ.pop("NFUA_SYSROOT", None)
            else:
                os.environ["NFUA_SYSROOT"] = old_sr

        bt_mock = an_bt["bluetooth"]
        t.ok(bt_mock["ok"] is False, "mock syscheck_bt_klog -> bluetooth.ok is False", bt_mock)
        t.ok(bool(bt_mock["issues"]), "mock syscheck_bt_klog populates issues", bt_mock["issues"])
        t.ok(
            "power-off" in bt_mock["tip"].lower()
            and "10 second" in bt_mock["tip"].lower()
            and "cold boot" in bt_mock["tip"].lower(),
            "mock syscheck_bt_klog tip advises full power-off 10 s / cold boot",
            bt_mock["tip"],
        )


def sec_pavilion_sleeping_amdgpu():
    """N-05 regression: sleeping amdgpu dGPU (runtime_status == 'suspended') is never woken."""
    import builtins

    with tempfile.TemporaryDirectory(prefix="nfua-sc-pav-") as sr:
        # card0: awake Intel iGPU
        _w(sr, "/sys/class/drm/card0/device/vendor", "0x8086\n")
        _w(sr, "/sys/class/drm/card0/device/device", "0x0a16\n")
        _w(sr, "/sys/class/drm/card0/device/boot_vga", "1\n")
        _w(sr, "/sys/class/drm/card0/device/power/runtime_status", "active\n")
        _ln(sr, "/sys/class/drm/card0/device/driver", "../../i915")
        _w(sr, "/sys/class/drm/card0-eDP-1/status", "connected\n")
        _w(sr, "/sys/class/drm/card0-eDP-1/enabled", "enabled\n")
        _w(sr, "/sys/class/drm/card0-eDP-1/edid", _fake_edid("LaptopPanel", 140, 0, False))

        # card1: Pavilion Radeon HD 8670M dGPU in runtime PM suspended state
        _w(sr, "/sys/class/drm/card1/device/vendor", "0x1002\n")
        _w(sr, "/sys/class/drm/card1/device/device", "0x6660\n")
        _w(sr, "/sys/class/drm/card1/device/boot_vga", "0\n")
        _w(sr, "/sys/class/drm/card1/device/power/runtime_status", "suspended\n")
        _ln(sr, "/sys/class/drm/card1/device/driver", "../../amdgpu")
        # Decoy wake-trigger sysfs files that MUST NOT be opened while suspended
        _w(sr, "/sys/class/drm/card1/device/product_name", "Radeon HD 8670M\n")
        _w(sr, "/sys/class/drm/card1/device/mem_info_vram_total", "2147483648\n")
        _w(sr, "/sys/class/drm/card1/device/mem_info_vram_used", "0\n")
        _w(sr, "/sys/class/drm/card1/device/ras/ue_count", "7\n")
        _w(sr, "/sys/class/drm/card1/device/ras/ce_count", "3\n")
        _w(sr, "/sys/class/drm/card1-VGA-1/status", "connected\n")
        _w(sr, "/sys/class/drm/card1-VGA-1/enabled", "enabled\n")
        _w(sr, "/sys/class/drm/card1-HDMI-A-1/status", "connected\n")
        _w(sr, "/sys/class/drm/card1-HDMI-A-1/enabled", "enabled\n")
        _w(sr, "/sys/class/drm/card1-HDMI-A-1/edid", _fake_edid("DecoyHDMI", 600, 6, True))
        _w(sr, "/run/user/1000/syscheck_audio_sink", "alsa_output.pci-0000_00_1b.0.analog-stereo\n")

        opened_paths = []
        orig_open = builtins.open

        def spy_open(file, *args, **kwargs):
            try:
                p = os.fspath(file)
                if isinstance(p, str) and "/sys/class/drm/card1" in p:
                    opened_paths.append(p)
            except TypeError:
                pass
            return orig_open(file, *args, **kwargs)

        old_sr = os.environ.get("NFUA_SYSROOT")
        os.environ["NFUA_SYSROOT"] = sr
        builtins.open = spy_open
        try:
            vram = gpu_display.scan_vram_health()
            links = gpu_display.display_links()
            full_gd = gpu_display.scan(include_display_links=True)
            pre = watchdog.preflight()
        finally:
            builtins.open = orig_open
            if old_sr is None:
                os.environ.pop("NFUA_SYSROOT", None)
            else:
                os.environ["NFUA_SYSROOT"] = old_sr

        forbidden = (
            "/card1-VGA-1/status",
            "/card1-VGA-1/enabled",
            "/card1-HDMI-A-1/status",
            "/card1-HDMI-A-1/enabled",
            "/card1-HDMI-A-1/edid",
            "/card1/device/mem_info_vram_total",
            "/card1/device/mem_info_vram_used",
            "/card1/device/ras/ue_count",
            "/card1/device/ras/ce_count",
            "/card1/device/product_name",
        )
        bad_reads = [p for p in opened_paths if any(p.endswith(sfx) for sfx in forbidden)]
        t.eq(bad_reads, [], "zero reads to connector status, VRAM, RAS, or product_name when runtime_status == suspended", bad_reads)
        t.ok(any(p.endswith("/card1/device/power/runtime_status") for p in opened_paths),
             "runtime_status was checked wake-free before skipping card1", opened_paths)

        by_card = {c["card"]: c for c in vram["cards"]}
        t.ok("card1" in by_card, "suspended card1 listed in vram health cards", by_card)
        t.eq(by_card["card1"]["state"], "asleep (power saving)", "suspended dGPU reports 'asleep (power saving)'")
        t.eq(by_card["card1"]["power"], "suspended", "suspended dGPU records power == 'suspended'")
        t.ok(by_card["card1"]["vram_total_mb"] is None and by_card["card1"]["vram_used_mb"] is None,
             "suspended dGPU skips VRAM size reads", by_card["card1"])
        t.ok(by_card["card1"]["ras_ue"] is None and by_card["card1"]["ras_ce"] is None,
             "suspended dGPU skips RAS counter reads", by_card["card1"])
        t.ok(vram["ok"] and full_gd["vram"]["ok"], "decoy RAS UE on suspended card1 never flagged")

        conn_names = [c["connector"] for c in links["connectors"]]
        t.eq(conn_names, ["eDP-1"], "display_links reports awake card0 connector only", conn_names)
        t.ok(pre["ok"] and not any(it["id"] == "vram_ras_card1" for it in pre["critical"]),
             "watchdog.preflight skips suspended card1 RAS without critical error", pre)


def sec_p2_03_04_fixes():
    import socket
    import subprocess
    import time

    # P2-03: Zero direct pkexec calls in storage_mem.py
    orig_run = subprocess.run
    called = []

    def spy_run(cmd, *a, **kw):
        called.append(cmd)
        return orig_run(cmd, *a, **kw)

    orig_gate = safety.gate
    safety.gate = lambda env=None, root=False, proc="/proc": None
    subprocess.run = spy_run
    try:
        rp = storage_mem.repair_packages()
        t.ok(not rp.get("ok") and not rp.get("refused") and "sudo dpkg" in rp.get("command", ""),
             "P2-03: repair_packages returns Terminal instructions without pkexec", rp)
        with tempfile.TemporaryDirectory(prefix="nfua-sc-p203-") as sr_mt:
            _w(sr_mt, "/boot/grub/grub.cfg", "menuentry 'Memory test (memtest86+)' {}\n")
            old_sr = os.environ.get("NFUA_SYSROOT")
            os.environ["NFUA_SYSROOT"] = sr_mt
            try:
                bm = storage_mem.trigger_boot_memtest(reboot_now=True)
            finally:
                if old_sr is None:
                    os.environ.pop("NFUA_SYSROOT", None)
                else:
                    os.environ["NFUA_SYSROOT"] = old_sr
        t.ok(not bm.get("ok") and not bm.get("refused") and "sudo grub-reboot" in bm.get("command", ""),
             "P2-03: trigger_boot_memtest returns Terminal instructions without pkexec", bm)
        t.eq(called, [], "P2-03: neither repair_packages nor trigger_boot_memtest invokes pkexec", called)
    finally:
        subprocess.run = orig_run
        safety.gate = orig_gate

    # P2-04: Bounded DNS timeout in audio_net._probe_dns / scan_network
    orig_gai = socket.getaddrinfo

    def slow_gai(*_a, **_kw):
        time.sleep(1.0)
        return []

    socket.getaddrinfo = slow_gai
    try:
        t0 = time.monotonic()
        ok_dns, msg_dns = audio_net._probe_dns(timeout=0.15)
        dt = time.monotonic() - t0
        t.ok(dt < 0.7, "P2-04: DNS timeout bounds _probe_dns cleanly (< 0.7s)", dt)
        t.ok(not ok_dns and "timed out" in msg_dns.lower(),
             "P2-04: timed-out DNS reports timeout status", (ok_dns, msg_dns))
    finally:
        socket.getaddrinfo = orig_gai

    # P2-04: shell_report.run_doctor extracts stopped shell residents from --doctor --json and text
    stopped_json = _extract = shell_report._extract_stopped_residents(checks=[
        {"check": "every resident app is running", "ok": False,
         "detail": "nfua-taskbar: stopped; nfua-actioncenter: part not running: daemon"},
    ])
    t.eq(stopped_json, ["nfua-taskbar", "nfua-actioncenter"],
         "P2-04: _extract_stopped_residents parses doctor JSON checks", stopped_json)
    stopped_txt = shell_report._extract_stopped_residents(lines=[
        "PROBLEM  every resident app is running",
        "         - taskbar: stopped",
        "         - actioncenter: unknown (timeout)",
    ])
    t.eq(stopped_txt, ["taskbar", "actioncenter"],
         "P2-04: _extract_stopped_residents parses doctor text lines", stopped_txt)


t.section(sec_bluetooth_lockup)
t.section(sec_adversarial_regressions)
t.section(sec_pavilion_sleeping_amdgpu)
t.section(sec_p2_03_04_fixes)
qt_exit(t)
