"""Tab 2: Graphics, Display & Video diagnostics, 2-tier VRAM Health, and Live Display Link/DSC/Cable Telemetry."""
import ctypes
import fcntl
import glob
import os
import re
import shutil
import struct
import subprocess
import time

from nfua_common import gpu as nfua_gpu
from nfua_common import hw, scale

from . import sysroot

# Linux I2C ioctl constants for read-only HDMI SCDC (0x54)
_I2C_SLAVE = 0x0703

# DisplayPort DPCD link rates (0x00100 in 0.27 Gbps units, or DP 2.0/2.1 UHBR codes)
_DP_LINK_RATES = {
    0x06: ("RBR (1.62 Gbps/lane)", 1.62 * 0.8),
    0x0a: ("HBR (2.70 Gbps/lane)", 2.70 * 0.8),
    0x14: ("HBR2 (5.40 Gbps/lane)", 5.40 * 0.8),
    0x1e: ("HBR3 (8.10 Gbps/lane)", 8.10 * 0.8),
    0x01: ("UHBR10 (10.0 Gbps/lane, DP 2.1)", 10.0 * 0.967),
    0x04: ("UHBR13.5 (13.5 Gbps/lane, DP 2.1)", 13.5 * 0.967),
    0x02: ("UHBR20 (20.0 Gbps/lane, DP 2.1)", 20.0 * 0.967),
}

# HDMI 2.1/2.2 SCDC 0x31 FRL_Rate nibble -> (label, total effective Gbps approx)
_HDMI_FRL_RATES = {
    0: ("TMDS (Legacy HDMI <=2.0)", 14.4),
    1: ("FRL 3x3 (9 Gbps)", 9.0 * 0.88),
    2: ("FRL 6x3 (18 Gbps)", 18.0 * 0.88),
    3: ("FRL 6x4 (24 Gbps)", 24.0 * 0.88),
    4: ("FRL 8x4 (32 Gbps)", 32.0 * 0.88),
    5: ("FRL 10x4 (40 Gbps)", 40.0 * 0.88),
    6: ("FRL 12x4 (48 Gbps)", 48.0 * 0.88),
    7: ("FRL-2 64+ Gbps", 64.0 * 0.88),
    8: ("FRL-2 80+ Gbps", 80.0 * 0.88),
    9: ("FRL-2 96 Gbps", 96.0 * 0.88),
}


def _env_with_sysroot():
    env = dict(os.environ)
    sr = sysroot.root()
    if sr:
        env.setdefault("NFUA_SYSROOT", sr)
        env.setdefault("NFUA_GPU_ROOT", sr)
    return env


def parse_edid_summary(raw):
    """Parse base EDID + CEA-861 extension for monitor name, max pixel clock, and HDMI Forum VSDB max FRL."""
    if not raw or len(raw) < 128 or raw[:8] != b"\x00\xff\xff\xff\xff\xff\xff\x00":
        return {}
    name = ""
    max_pclk_mhz = 0.0
    max_frl_rate = None
    edid_dsc = False

    for off in (54, 72, 90, 108):
        blk = raw[off:off + 18]
        if len(blk) < 18:
            continue
        pclk_10khz = blk[0] | (blk[1] << 8)
        if pclk_10khz > 0:
            max_pclk_mhz = max(max_pclk_mhz, pclk_10khz / 100.0)
        elif blk[3] == 0xFC:
            name = blk[5:18].split(b"\n", 1)[0].decode("ascii", "replace").strip()
        elif blk[3] == 0xFD:
            # Range limits: byte 9 = max pixel clock / 10 MHz
            if blk[9] and blk[9] != 0xFF:
                max_pclk_mhz = max(max_pclk_mhz, blk[9] * 10.0)

    ext_count = raw[126]
    for idx in range(1, min(ext_count + 1, len(raw) // 128)):
        ext = raw[idx * 128:(idx + 1) * 128]
        if len(ext) < 128 or ext[0] != 0x02:
            continue
        dtd_start = ext[2]
        # Walk CEA data blocks (offset 4 .. dtd_start)
        pos = 4
        while pos < dtd_start and pos < 127:
            hdr = ext[pos]
            tag = (hdr >> 5) & 0x07
            ln = hdr & 0x1F
            payload = ext[pos + 1:pos + 1 + ln]
            pos += 1 + ln
            if tag == 3 and len(payload) >= 7 and payload[:3] == b"\xd8\x5d\xc4":
                # HDMI Forum VSDB (IEEE OUI C4-5D-D8)
                max_tmds_mhz = payload[4] * 5.0
                if max_tmds_mhz > 0:
                    max_pclk_mhz = max(max_pclk_mhz, max_tmds_mhz)
                byte7 = payload[6]
                max_frl_rate = (byte7 >> 4) & 0x0F
                if len(payload) >= 10:
                    edid_dsc = bool(payload[9] & 0x80)
        # Walk CEA DTDs
        dpos = max(4, dtd_start)
        while dpos + 18 <= 127:
            blk = ext[dpos:dpos + 18]
            dpos += 18
            pclk_10khz = blk[0] | (blk[1] << 8)
            if pclk_10khz == 0:
                break
            max_pclk_mhz = max(max_pclk_mhz, pclk_10khz / 100.0)

    return {
        "monitor_name": name,
        "edid_max_pclk_mhz": round(max_pclk_mhz, 2) if max_pclk_mhz else None,
        "edid_max_frl_rate": max_frl_rate,
        "edid_dsc_capable": edid_dsc,
    }


def _read_scdc_i2c(i2c_dev):
    """Best-effort non-destructive read of HDMI SCDC (0x54) registers via /dev/i2c-N."""
    if sysroot.root():
        return None
    if not os.path.exists(i2c_dev):
        return None
    try:
        fd = os.open(i2c_dev, os.O_RDWR | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        fcntl.ioctl(fd, _I2C_SLAVE, 0x54)

        def read_reg(reg, count=1):
            os.write(fd, bytes([reg]))
            return os.read(fd, count)

        ver_b = read_reg(0x01, 1)
        frl_b = read_reg(0x31, 1)
        st_b = read_reg(0x40, 1)
        if not ver_b or not frl_b or not st_b:
            return None
        ver = ver_b[0]
        frl_cfg = frl_b[0]
        status0 = st_b[0]
        ced = read_reg(0x50, 7)  # 0x50..0x56: lanes 0..2 L/H + checksum (even pairs)
        ced_total = 0
        for i in range(0, min(6, len(ced) - (len(ced) % 2)), 2):
            val = ced[i] | ((ced[i + 1] & 0x7F) << 8)
            ced_total += val
        frl_rate = frl_cfg & 0x0F
        return {
            "scdc_version": ver,
            "frl_rate": frl_rate,
            "status_flags": status0,
            "locked_lanes": bin((status0 >> 1) & 0x0F).count("1"),
            "ced_errors": ced_total,
        }
    except (OSError, IndexError, ValueError):
        return None
    finally:
        os.close(fd)


def _parse_dpcd_bytes(raw):
    """Decode DPCD bytes (either from sysfs binary dpcd or test fixture)."""
    if not raw or len(raw) < 0x102:
        return None
    bw = raw[0x100]
    lanes = raw[0x101] & 0x1F
    dsc_en = bool(raw[0x160] & 0x01) if len(raw) > 0x160 else False
    err_sum = 0
    if len(raw) >= 0x216:
        for i in range(0x210, 0x216, 2):
            cnt = raw[i] | ((raw[i + 1] & 0x7F) << 8)
            err_sum += cnt
    label, eff_gbps = _DP_LINK_RATES.get(bw, ("DP rate 0x%02x" % bw, max(1.0, bw * 0.27 * 0.8)))
    cap_gbps = round(eff_gbps * lanes, 2) if lanes else 0.0
    return {
        "link_label": label,
        "lanes": lanes,
        "capacity_gbps": cap_gbps,
        "dsc_enabled": dsc_en,
        "symbol_errors": err_sum,
    }


ASLEEP_POWER_STATES = frozenset({"suspended", "suspending", "error"})


def card_runtime_status(card_name):
    """Wake-free read of /sys/class/drm/<card>/device/power/runtime_status."""
    if not card_name:
        return None
    return sysroot.read_text("/sys/class/drm/%s/device/power/runtime_status" % card_name)


def sleeping_state_label(rt_status):
    """Human state string matching Task Manager for a non-awake DRM card."""
    if rt_status in ("suspended", "suspending"):
        return "asleep (power saving)"
    if rt_status == "error":
        return "unavailable"
    return None


def _connector_link_info(conn_name, displays_by_name):
    """Inspect one DRM connector under /sys/class/drm/<conn_name>."""
    base = "/sys/class/drm/" + conn_name
    card_name = conn_name.split("-", 1)[0] if conn_name.startswith("card") and "-" in conn_name else ""
    rt_status = card_runtime_status(card_name) if card_name else None
    if rt_status is None:
        rt_status = sysroot.read_text(base + "/device/power/runtime_status")
    if rt_status in ASLEEP_POWER_STATES:
        return None
    status = sysroot.read_text(base + "/status") or "unknown"
    enabled = sysroot.read_text(base + "/enabled") or "disabled"
    if status != "connected":
        return None
    edid_raw = sysroot.read_bytes(base + "/edid") or b""
    edid_info = parse_edid_summary(edid_raw)
    short = conn_name.split("-", 1)[1] if "-" in conn_name else conn_name
    # Match RandR output name (e.g. HDMI-A-1 -> HDMI-0 / HDMI-A-1 / DP-1)
    disp = displays_by_name.get(short) or displays_by_name.get(short.replace("HDMI-A-", "HDMI-")) or {}

    w = disp.get("width")
    h = disp.get("height")
    hz = disp.get("refresh")
    bpc = 8
    max_bpc_txt = sysroot.read_text(base + "/max bpc") or sysroot.read_text(base + "/max_bpc")
    if max_bpc_txt and max_bpc_txt.isdigit():
        bpc = min(12, max(6, int(max_bpc_txt)))

    # Active uncompressed pixel bandwidth estimate (blanking ~1.07x factor)
    req_gbps = None
    if w and h and hz:
        req_gbps = round((w * h * float(hz) * 1.07 * 3.0 * bpc) / 1e9, 2)

    is_hdmi = "HDMI" in conn_name.upper()
    is_dp = "DP" in conn_name.upper() and not is_hdmi
    link_label = "Active link"
    cap_gbps = None
    ced_errors = None
    dsc_active = None
    cable_health = "OK"

    # Optional deterministic mock/telemetry file inside $NFUA_SYSROOT for tests
    mock_scdc = sysroot.read_text(base + "/scdc_status")
    if mock_scdc:
        kv = {}
        for part in mock_scdc.split():
            if "=" in part:
                k, v = part.split("=", 1)
                kv[k] = v
        frl = int(kv.get("frl_rate", "0")) if kv.get("frl_rate", "0").isdigit() else 0
        ced_errors = int(kv.get("ced", "0")) if kv.get("ced", "0").isdigit() else 0
        flabel, fcap = _HDMI_FRL_RATES.get(frl, ("HDMI FRL %d" % frl, 18.0))
        link_label = flabel
        cap_gbps = round(fcap, 2)
        if "dsc" in kv:
            dsc_active = kv["dsc"] in ("1", "true", "yes")
    elif is_hdmi:
        ddc_link = sysroot.readlink(base + "/ddc")
        if ddc_link:
            i2c_name = os.path.basename(ddc_link)
            scdc = _read_scdc_i2c("/dev/" + i2c_name)
            if scdc:
                flabel, fcap = _HDMI_FRL_RATES.get(scdc["frl_rate"], ("HDMI FRL %d" % scdc["frl_rate"], 18.0))
                link_label = flabel
                cap_gbps = round(fcap, 2)
                ced_errors = scdc["ced_errors"]
        if cap_gbps is None and edid_info.get("edid_max_frl_rate"):
            frl = edid_info["edid_max_frl_rate"]
            flabel, fcap = _HDMI_FRL_RATES.get(frl, ("HDMI FRL %d" % frl, 18.0))
            link_label = flabel + " (EDID max)"
            cap_gbps = round(fcap, 2)
    elif is_dp:
        dpcd_raw = sysroot.read_bytes(base + "/dpcd")
        dpcd = _parse_dpcd_bytes(dpcd_raw) if dpcd_raw else None
        if dpcd:
            link_label = "%s × %d lanes" % (dpcd["link_label"], dpcd["lanes"])
            cap_gbps = dpcd["capacity_gbps"]
            dsc_active = dpcd["dsc_enabled"]
            ced_errors = dpcd["symbol_errors"]

    # Dynamic Uncompressed vs DSC inference when live bandwidth exceeds uncompressed ceiling (never hardcodes Hz!)
    if dsc_active is None and req_gbps is not None:
        if cap_gbps is not None and cap_gbps > 0:
            dsc_active = req_gbps > cap_gbps
        elif edid_info.get("edid_max_pclk_mhz"):
            # Effective TMDS/pixel clock ceiling from EDID vs active pixel clock
            active_pclk_mhz = (w * h * float(hz) * 1.07) / 1e6
            if active_pclk_mhz > edid_info["edid_max_pclk_mhz"] * 1.02:
                dsc_active = True

    if ced_errors is not None and ced_errors > 0:
        cable_health = "Warning: %d link errors detected" % ced_errors

    dsc_state = "DSC Active" if dsc_active is True else ("Uncompressed" if dsc_active is False else "Unknown")
    return {
        "connector": short,
        "enabled": enabled == "enabled" or bool(w and h),
        "monitor": edid_info.get("monitor_name") or disp.get("name") or short,
        "mode": ("%dx%d @ %.2f Hz" % (w, h, float(hz))) if (w and h and hz) else "Unknown",
        "bpc": bpc,
        "required_gbps": req_gbps,
        "link": link_label,
        "capacity_gbps": cap_gbps,
        "dsc_active": dsc_active,
        "dsc_state": dsc_state,
        "ced_errors": ced_errors,
        "cable_health": cable_health,
    }


def display_links():
    """Live Display Link, DSC & Cable Health Telemetry (used by Tab 2 and `--display-link-json`)."""
    env = _env_with_sysroot()
    try:
        dlist = hw.displays(include_scale=False)
    except TypeError:
        dlist = hw.displays()
    except Exception:
        dlist = []
    by_name = {}
    for d in dlist or []:
        n = d.get("name") or ""
        if n:
            by_name[n] = d

    connectors = []
    for entry in sysroot.listdir("/sys/class/drm"):
        if re.match(r"^card\d+-.+", entry):
            info = _connector_link_info(entry, by_name)
            if info:
                connectors.append(info)
    # Sort enabled connectors first
    connectors.sort(key=lambda c: (not c["enabled"], c["connector"]))
    return {
        "connectors": connectors,
        "any_dsc": any(c.get("dsc_active") is True for c in connectors),
        "any_cable_errors": any((c.get("ced_errors") or 0) > 0 for c in connectors),
        "displays": by_name,
    }


def scan_vram_health():
    """Tier 1 instant read-only VRAM/GPU kernel & sysfs health scan (Xid, RAS, resets, hangs)."""
    env = _env_with_sysroot()
    cards = nfua_gpu.cards(env)
    findings = []
    errors = []

    for c in cards:
        dev_dir = os.path.join(c["path"], "device")
        rt_status = c.get("power")
        if rt_status is None:
            rt_status = card_runtime_status(c.get("card"))
        asleep_label = sleeping_state_label(rt_status)
        if asleep_label is not None:
            findings.append({
                "card": c["card"],
                "name": c["name"],
                "driver": c["driver"],
                "vram_total_mb": None,
                "vram_used_mb": None,
                "ras_ce": None,
                "ras_ue": None,
                "state": asleep_label,
                "power": rt_status,
            })
            continue
        vram_total = None
        vram_used = None
        ras_ue = None
        ras_ce = None
        try:
            with open(os.path.join(dev_dir, "mem_info_vram_total"), encoding="utf-8", errors="replace") as f_vt:
                vt = f_vt.read().strip()
            with open(os.path.join(dev_dir, "mem_info_vram_used"), encoding="utf-8", errors="replace") as f_vu:
                vu = f_vu.read().strip()
            vram_total = int(vt) // (1024 * 1024) if vt.isdigit() else None
            vram_used = int(vu) // (1024 * 1024) if vu.isdigit() else None
        except OSError:
            pass
        for fname, key in (("ras/ue_count", "ue"), ("ras/ce_count", "ce")):
            try:
                with open(os.path.join(dev_dir, fname), encoding="utf-8", errors="replace") as f_ras:
                    val = f_ras.read().strip()
                if val.isdigit():
                    if key == "ue":
                        ras_ue = int(val)
                    else:
                        ras_ce = int(val)
            except OSError:
                pass
        if ras_ue and ras_ue > 0:
            errors.append("%s: %d uncorrectable RAS VRAM error(s)" % (c["name"], ras_ue))
        findings.append({
            "card": c["card"],
            "name": c["name"],
            "driver": c["driver"],
            "vram_total_mb": vram_total,
            "vram_used_mb": vram_used,
            "ras_ce": ras_ce,
            "ras_ue": ras_ue,
            "state": c.get("state") or "awake",
            "power": rt_status,
        })

    # NVIDIA retired pages / row remapping via nvidia-smi if present and awake (skip under $NFUA_SYSROOT)
    nv_awake = any(c.get("driver") == "nvidia" and c.get("power") not in ASLEEP_POWER_STATES for c in cards)
    if not sysroot.root() and nv_awake and nfua_gpu.nvidia_present(env, cards) and shutil.which("nvidia-smi"):
        try:
            r = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total,memory.used,remapped_rows.uncorrectable,ecc.errors.uncorrected.volatile.total",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=2.0,
            )
            if r.returncode == 0 and r.stdout.strip():
                for line in r.stdout.strip().splitlines():
                    parts = [p.strip() for p in line.split(",")]
                    if len(parts) >= 4 and parts[3].isdigit() and int(parts[3]) > 0:
                        errors.append("%s: %s uncorrectable remapped VRAM rows" % (parts[0], parts[3]))
                    if len(parts) >= 3 and findings and findings[0]["vram_total_mb"] is None and parts[1].isdigit():
                        findings[0]["vram_total_mb"] = int(parts[1])
                        if parts[2].isdigit():
                            findings[0]["vram_used_mb"] = int(parts[2])
        except (OSError, subprocess.SubprocessError):
            pass

    # Kernel log scan for Xid / GPU reset / GPU HANG (mockable via $NFUA_SYSROOT/var/log/kern_errors.log)
    mock_klog = sysroot.read_text("/var/log/kern_errors.log")
    klog_text = mock_klog
    if klog_text is None and not sysroot.root() and shutil.which("journalctl"):
        try:
            r = subprocess.run(
                ["journalctl", "-k", "-b", "-n", "120", "--no-pager", "-o", "cat"],
                capture_output=True, text=True, timeout=1.5,
            )
            if r.returncode == 0:
                klog_text = r.stdout
        except (OSError, subprocess.SubprocessError):
            klog_text = ""
    if klog_text:
        for line in klog_text.splitlines():
            low = line.lower()
            if "nvrm: xid" in low or "amdgpu" in low and ("gpu reset" in low or "ras" in low) or \
               (("i915" in low or "xe " in low) and ("gpu hang" in low or "resetting" in low)):
                errors.append(line.strip()[:160])

    return {
        "cards": findings,
        "errors": errors[:10],
        "ok": not errors,
    }


def run_quick_vram_test(chunk_mb=8):
    """Tier 2 on-demand safe Quick GPU VRAM pattern check via offscreen OpenGL/VBO write-verify.

    Skips gracefully with a clear explanation on offscreen Qt platform or software llvmpipe renderers.
    """
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return {
            "ran": False,
            "ok": True,
            "skipped_reason": "Skipped on offscreen Qt platform (no hardware VRAM context).",
        }
    try:
        from PyQt6.QtGui import QGuiApplication, QOffscreenSurface, QOpenGLContext, QSurfaceFormat
        from PyQt6.QtOpenGL import QOpenGLBuffer, QOpenGLVersionFunctionsFactory, QOpenGLVersionProfile
    except Exception as e:
        return {"ran": False, "ok": True, "skipped_reason": "OpenGL Qt module unavailable (%s)." % e}

    app = QGuiApplication.instance()
    if app is None:
        return {"ran": False, "ok": True, "skipped_reason": "No active GUI application for OpenGL context."}

    fmt = QSurfaceFormat()
    fmt.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
    surf = QOffscreenSurface()
    surf.setFormat(fmt)
    surf.create()
    if not surf.isValid():
        return {"ran": False, "ok": True, "skipped_reason": "Offscreen OpenGL surface unavailable."}

    ctx = QOpenGLContext()
    ctx.setFormat(fmt)
    if not ctx.create() or not ctx.makeCurrent(surf):
        surf.destroy()
        return {"ran": False, "ok": True, "skipped_reason": "OpenGL context unavailable."}

    try:
        prof = QOpenGLVersionProfile()
        prof.setVersion(2, 0)
        f = QOpenGLVersionFunctionsFactory.get(prof, ctx)
        if f is None:
            return {"ran": False, "ok": True, "skipped_reason": "OpenGL 2.0 functions unavailable."}
        renderer = str(f.glGetString(0x1F01) or "")
        low = renderer.lower()
        if any(tok in low for tok in ("llvmpipe", "softpipe", "swrast", "swiftshader", "lavapipe")):
            return {
                "ran": False,
                "ok": True,
                "renderer": renderer,
                "skipped_reason": "Software renderer (%s) active — skipped physical VRAM pattern check." % renderer,
            }
        # Resolve buffer readback helper cleanly (never report PASSED if readback cannot actually run!)
        get_subdata = getattr(f, "glGetBufferSubData", None)
        if get_subdata is None:
            addr = ctx.getProcAddress(b"glGetBufferSubData")
            if addr:
                try:
                    ptr_val = int(addr)
                except TypeError:
                    ptr_val = 0
                if ptr_val:
                    fn_type = ctypes.CFUNCTYPE(None, ctypes.c_uint, ctypes.c_ssize_t, ctypes.c_ssize_t, ctypes.c_void_p)
                    get_subdata = fn_type(ptr_val)
        if get_subdata is None:
            return {
                "ran": False,
                "ok": True,
                "renderer": renderer,
                "skipped_reason": "Skipped (unverified: OpenGL buffer readback API unavailable in active context).",
            }

        # Test small safe 2 MB VBO chunks up to chunk_mb with alternating bit patterns
        tile_bytes = 2 * 1024 * 1024
        tiles = max(1, min(8, int(chunk_mb) // 2))
        patterns = (b"\xAA\x55\xAA\x55", b"\x55\xAA\x55\xAA", b"\xFF\xFF\xFF\xFF", b"\x00\x00\x00\x00")
        mismatches = 0
        verified_chunks = 0
        for idx in range(tiles):
            pat = patterns[idx % len(patterns)] * (tile_bytes // 4)
            vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
            if not vbo.create() or not vbo.bind():
                return {"ran": False, "ok": True, "renderer": renderer,
                        "skipped_reason": "Skipped (unverified: could not allocate test GPU buffer)."}
            try:
                vbo.allocate(pat, len(pat))
                f.glFinish()
                readback = bytearray(len(pat))
                buf_ptr = (ctypes.c_char * len(pat)).from_buffer(readback)
                # GL_ARRAY_BUFFER = 0x8892
                get_subdata(0x8892, 0, len(pat), ctypes.addressof(buf_ptr))
                verified_chunks += 1
                if bytes(readback) != pat:
                    mismatches += 1
            finally:
                vbo.release()
                vbo.destroy()
        if verified_chunks == 0:
            return {
                "ran": False,
                "ok": True,
                "renderer": renderer,
                "skipped_reason": "Skipped (unverified: no VRAM chunks verified).",
            }
        return {
            "ran": True,
            "ok": mismatches == 0,
            "renderer": renderer,
            "tested_mb": verified_chunks * 2,
            "mismatches": mismatches,
            "skipped_reason": "",
        }
    finally:
        ctx.doneCurrent()
        surf.destroy()


def scan(include_display_links=True):
    """Full Tab 2 Graphics, Display & Video scan."""
    env = _env_with_sysroot()
    cards = nfua_gpu.cards(env)
    real = nfua_gpu.real_gpus(cards)
    usable = nfua_gpu.usable(cards)
    driver_fam = nfua_gpu.driver_family(cards)

    # VA-API / NVDEC / AV1 readiness
    render_nodes = sorted(glob.glob(sysroot.path("/dev/dri/renderD*")))
    vaapi_ok = bool(render_nodes) and any(c["driver"] in ("amdgpu", "radeon", "i915", "xe") for c in cards)
    nvdec_ok = nfua_gpu.nvidia_present(env, cards)
    av1_hint = "Check via vainfo/NVDEC"
    if not sysroot.root() and shutil.which("vainfo"):
        try:
            r = subprocess.run(["vainfo"], capture_output=True, text=True, timeout=2.0)
            out = (r.stdout + "\n" + r.stderr)
            if "VAProfileAV1" in out:
                av1_hint = "AV1 hardware decode supported (VA-API)"
            elif r.returncode == 0:
                av1_hint = "VA-API active (no AV1 profile reported)"
        except (OSError, subprocess.SubprocessError):
            pass

    # Vulkan ICDs & 32-bit multiarch & controller udev rules
    vulkan_icds = []
    for d in ("/usr/share/vulkan/icd.d", "/etc/vulkan/icd.d"):
        vulkan_icds.extend(f for f in sysroot.listdir(d) if f.endswith(".json"))
    has_i386 = os.path.isdir(sysroot.path("/lib/i386-linux-gnu")) or os.path.isdir(sysroot.path("/usr/lib/i386-linux-gnu"))
    udev_files = sysroot.listdir("/lib/udev/rules.d") + sysroot.listdir("/etc/udev/rules.d")
    controller_rules = any("game" in f.lower() or "steam" in f.lower() or "joystick" in f.lower() for f in udev_files)

    # Compositor & scale sanity
    compositor_on = None
    if not sysroot.root() and shutil.which("xfconf-query"):
        try:
            r = subprocess.run(
                ["xfconf-query", "-c", "xfwm4", "-p", "/general/use_compositing"],
                capture_output=True, text=True, timeout=1.0,
            )
            if r.returncode == 0:
                compositor_on = r.stdout.strip().lower() == "true"
        except (OSError, subprocess.SubprocessError):
            pass

    try:
        shell_sc = scale.shell_scale()
    except Exception:
        shell_sc = 1.0

    vram = scan_vram_health()
    links = display_links() if include_display_links else {"connectors": [], "any_dsc": False, "any_cable_errors": False}

    issues = []
    if not real:
        issues.append("No hardware GPU driver detected (llvmpipe/software fallback risk)")
    if not vulkan_icds:
        issues.append("No Vulkan ICD JSON files found in /usr/share/vulkan/icd.d")
    if not vram["ok"]:
        issues.extend(vram["errors"])
    if links.get("any_cable_errors"):
        issues.append("Display link / HDMI CED or DP symbol errors detected (try a shorter certified cable)")

    return {
        "cards": cards,
        "driver_family": driver_fam,
        "hybrid_dual_gpu": len(real) >= 2,
        "render_nodes": render_nodes,
        "vaapi_ready": vaapi_ok,
        "nvdec_ready": nvdec_ok,
        "av1_status": av1_hint,
        "vulkan_icds": sorted(set(vulkan_icds)),
        "has_32bit_libs": has_i386,
        "controller_udev_rules": controller_rules,
        "compositor_on": compositor_on,
        "shell_scale": shell_sc,
        "vram": vram,
        "display_links": links,
        "issues": issues,
        "usable_count": len(usable),
    }
