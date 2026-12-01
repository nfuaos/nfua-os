"""Strictly read-only Display Link & Cable Health Inspector (M-89).

Probes DRM sysfs (/sys/class/drm), HDMI SCDC via connector-bound <conn>/ddc/i2c-dev/i2c-*
using atomic I2C_RDWR repeated-start ioctl (0x54: 0x31, 0x40, 0x50-0x57, 0x58-0x5a),
DisplayPort DPCD via connector-bound <conn>/drm_dp_aux* with O_RDONLY | O_NONBLOCK
(0x00100 link rate/lanes, 0x00160 DSC_ENABLE, 0x00210-0x00217 symbol errors),
EDID max link capability, and driver colour/dithering attributes.

Never globs arbitrary /dev/i2c-* buses (prevents touching non-display SMBus EEPROMs/sensors).
Never runs I2C probes on DisplayPort connectors.
Zero idle RAM and no custom-EDID writing.
"""
import ctypes
import fcntl
import glob
import os

I2C_RDWR = 0x0707
I2C_M_RD = 0x0001
SCDC_ADDR = 0x54

HDMI_FRL_RATES = {
    0: ("TMDS (no FRL)", 0.0),
    1: ("FRL 9 Gbps (3x3)", 9.0),
    2: ("FRL 18 Gbps (3x6)", 18.0),
    3: ("FRL 24 Gbps (4x6)", 24.0),
    4: ("FRL 32 Gbps (4x8)", 32.0),
    5: ("FRL 40 Gbps (4x10)", 40.0),
    6: ("FRL 48 Gbps (4x12)", 48.0),
}

DP_LINK_RATES = {
    0x06: ("RBR (1.62 Gbps/lane)", 1.62),
    0x0a: ("HBR (2.70 Gbps/lane)", 2.70),
    0x14: ("HBR2 (5.40 Gbps/lane)", 5.40),
    0x1e: ("HBR3 (8.10 Gbps/lane)", 8.10),
    0x01: ("UHBR10 (10.0 Gbps/lane)", 10.0),
    0x04: ("UHBR13.5 (13.5 Gbps/lane)", 13.5),
    0x02: ("UHBR20 (20.0 Gbps/lane)", 20.0),
}

NV_COLOR_SPACES = {"0": "RGB", "1": "YCbCr 4:2:2", "2": "YCbCr 4:4:4", "3": "YCbCr 4:2:0"}
NV_COLOR_RANGES = {"0": "Full (0-255)", "1": "Limited (16-235)"}
NV_DITHERING = {"0": "Disabled", "1": "Enabled", "2": "Auto"}
NV_DITHER_DEPTH = {"0": "Auto (8/10 bpc)", "1": "6 bpc", "2": "8 bpc", "3": "10 bpc"}


class _I2cMsg(ctypes.Structure):
    _fields_ = [
        ("addr", ctypes.c_uint16),
        ("flags", ctypes.c_uint16),
        ("len", ctypes.c_uint16),
        ("buf", ctypes.POINTER(ctypes.c_uint8)),
    ]


class _I2cRdwrData(ctypes.Structure):
    _fields_ = [
        ("msgs", ctypes.POINTER(_I2cMsg)),
        ("nmsgs", ctypes.c_uint32),
    ]


def _dev_root():
    return os.environ.get("NFUA_DISPLAY_DEV_ROOT") or os.environ.get("NFUA_SETTINGS_ROOT") or ""


def _p(path):
    r = _dev_root()
    return os.path.join(r, path.lstrip("/")) if r else path


def _read_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def _read_bytes(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return b""


def parse_edid_link_caps(edid):
    """Extract monitor name, base bit depth, and HDMI max TMDS/FRL caps from EDID bytes (read-only)."""
    info = {"name": "", "edid_bpc": None, "max_tmds_mhz": None, "max_frl_code": None}
    if len(edid) < 128 or edid[:8] != b"\x00\xff\xff\xff\xff\xff\xff\x00":
        return info
    vid = edid[20]
    if vid & 0x80:
        bpc_code = (vid >> 4) & 0x07
        info["edid_bpc"] = {1: 6, 2: 8, 3: 10, 4: 12, 5: 14, 6: 16}.get(bpc_code)
    for off in (54, 72, 90, 108):
        blk = edid[off:off + 18]
        if len(blk) == 18 and blk[:3] == b"\x00\x00\x00" and blk[3] == 0xfc:
            info["name"] = blk[5:].split(b"\n", 1)[0].decode("latin1", "replace").strip()
            break
    exts = edid[126]
    for e in range(1, min(exts + 1, len(edid) // 128)):
        block = edid[e * 128:(e + 1) * 128]
        if block[0] != 0x02 or block[2] < 4:
            continue
        pos, end = 4, min(block[2], 127)
        while pos < end:
            tag = (block[pos] >> 5) & 0x07
            length = block[pos] & 0x1f
            payload = block[pos + 1:pos + 1 + length]
            pos += 1 + length
            if tag == 3 and len(payload) >= 7 and payload[:3] == b"\x03\x0c\x00":
                mhz = payload[6] * 5
                if mhz > (info["max_tmds_mhz"] or 0):
                    info["max_tmds_mhz"] = mhz
            elif tag == 3 and len(payload) >= 5 and payload[:3] == b"\xd8\x5d\xc4":
                mhz = payload[4] * 5
                if mhz > (info["max_tmds_mhz"] or 0):
                    info["max_tmds_mhz"] = mhz
                if len(payload) >= 7:
                    info["max_frl_code"] = (payload[6] >> 4) & 0x0f
    return info


def parse_scdc_bytes(regs):
    """Decode HDMI SCDC registers: 0x31 (FRL), 0x40 (lane lock), 0x50-0x57 (+0x58 Ch3 high), 0x59-0x5a (RS-FEC)."""
    if not regs:
        return None
    r31 = regs.get(0x31)
    r40 = regs.get(0x40)
    frl_code = (r31 & 0x0f) if r31 is not None else None
    frl_name, frl_gbps = HDMI_FRL_RATES.get(frl_code, ("Unknown FRL (%s)" % frl_code, None)) if frl_code is not None else (None, None)
    lane_locks = None
    if r40 is not None:
        lanes_needed = 4 if (frl_code and frl_code >= 3) else 3
        locked = [bool(r40 & (1 << (1 + i))) for i in range(lanes_needed)]
        lane_locks = all(locked)
    ced = {}
    ced_total = 0
    for idx, (lo_r, hi_r) in enumerate(((0x50, 0x51), (0x52, 0x53), (0x54, 0x55), (0x57, 0x58))):
        if lo_r in regs and hi_r in regs:
            lo, hi = regs[lo_r], regs[hi_r]
            if hi & 0x80:
                cnt = ((hi & 0x7f) << 8) | lo
                ced["ch%d" % idx] = cnt
                ced_total += cnt
    rsfec = None
    if 0x59 in regs and 0x5a in regs:
        lo, hi = regs[0x59], regs[0x5a]
        if hi & 0x80:
            rsfec = ((hi & 0x7f) << 8) | lo
    return {
        "frl_code": frl_code,
        "frl_name": frl_name,
        "frl_gbps": frl_gbps,
        "lane_locks": lane_locks,
        "ced": ced,
        "ced_total": ced_total,
        "rsfec_errors": rsfec,
        "error_total": ced_total + (rsfec or 0),
    }


def _i2c_rdwr_read(fd, addr, reg, nbytes):
    wbuf = (ctypes.c_uint8 * 1)(reg)
    rbuf = (ctypes.c_uint8 * nbytes)()
    msgs = (_I2cMsg * 2)(
        _I2cMsg(addr, 0, 1, wbuf),
        _I2cMsg(addr, I2C_M_RD, nbytes, rbuf),
    )
    data = _I2cRdwrData(msgs, 2)
    fcntl.ioctl(fd, I2C_RDWR, data)
    return bytes(rbuf)


def _probe_i2c_scdc(bus_path):
    """Attempt read-only SCDC probe at 0x54 via I2C_RDWR repeated-start on connector's DDC bus."""
    fd = None
    try:
        fd = os.open(bus_path, os.O_RDWR | os.O_NONBLOCK)
        regs = {}
        for start, length in ((0x31, 1), (0x40, 1), (0x50, 8), (0x58, 3)):
            block = _i2c_rdwr_read(fd, SCDC_ADDR, start, length)
            for off, b in enumerate(block):
                regs[start + off] = b
        return parse_scdc_bytes(regs), None
    except PermissionError:
        return None, "permission"
    except OSError as e:
        return None, str(e)
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def parse_dpcd_bytes(link_bytes, dsc_byte, err_bytes):
    """Decode DPCD link configuration (0x00100), DSC_ENABLE (0x00160), symbol errors (0x00210-0x00217)."""
    out = {"link_rate": None, "link_gbps_per_lane": None, "lanes": None, "dsc_enabled": None, "symbol_errors": 0}
    if len(link_bytes) >= 2:
        code = link_bytes[0]
        lanes = link_bytes[1] & 0x1f
        name, gbps = DP_LINK_RATES.get(code, ("0x%02x" % code, None))
        out["link_rate"] = name
        out["link_gbps_per_lane"] = gbps
        out["lanes"] = lanes
    if len(dsc_byte) >= 1:
        out["dsc_enabled"] = bool(dsc_byte[0] & 0x01)
    if len(err_bytes) >= 8:
        tot = 0
        for i in range(4):
            lo, hi = err_bytes[i * 2], err_bytes[i * 2 + 1]
            if hi & 0x80:
                tot += ((hi & 0x7f) << 8) | lo
        out["symbol_errors"] = tot
    return out


def _probe_dp_aux(aux_path):
    """Attempt read-only non-blocking DPCD seek+read on connector's drm_dp_aux* node."""
    fd = None
    try:
        fd = os.open(aux_path, os.O_RDONLY | os.O_NONBLOCK)
        def pread(addr, n):
            os.lseek(fd, addr, os.SEEK_SET)
            return os.read(fd, n)
        link_b = pread(0x00100, 2)
        dsc_b = pread(0x00160, 1)
        err_b = pread(0x00210, 8)
        return parse_dpcd_bytes(link_b, dsc_b, err_b), None
    except PermissionError:
        return None, "permission"
    except OSError as e:
        return None, str(e)
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def _scan_sysfs_registers(conn_dir):
    """Read optional sysfs/fixture `scdc` or `dpcd` register blobs inside DRM connector dir."""
    scdc = None
    dpcd = None
    scdc_raw = _read_bytes(os.path.join(conn_dir, "scdc"))
    if scdc_raw:
        regs = {i: b for i, b in enumerate(scdc_raw)}
        scdc = parse_scdc_bytes(regs)
    dpcd_raw = _read_bytes(os.path.join(conn_dir, "dpcd"))
    if len(dpcd_raw) >= 0x218:
        dpcd = parse_dpcd_bytes(dpcd_raw[0x100:0x102], dpcd_raw[0x160:0x161], dpcd_raw[0x210:0x218])
    return scdc, dpcd


def _connector_kind(name):
    low = (name or "").lower()
    if "hdmi" in low:
        return "hdmi"
    if "dp" in low:
        return "dp"
    return "other"


def _connector_bound_devices(conn_dir, kind):
    """Discover ONLY the sysfs-bound DDC I2C (for HDMI) or drm_dp_aux (for DP/eDP) node on this connector."""
    if kind == "hdmi":
        devs = []
        for p in sorted(glob.glob(os.path.join(conn_dir, "ddc/i2c-dev/i2c-*"))):
            node = _p("/dev/" + os.path.basename(p))
            if os.path.exists(node):
                devs.append(node)
        return devs
    if kind == "dp":
        devs = []
        for p in sorted(glob.glob(os.path.join(conn_dir, "drm_dp_aux*"))):
            node = _p("/dev/" + os.path.basename(p))
            if os.path.exists(node):
                devs.append(node)
        return devs
    return []


def _match_output_connector(out_name, connectors):
    if not connectors:
        return None
    if not out_name:
        return connectors[0]
    low = out_name.lower()
    for c in connectors:
        if c["connector"].lower() == low:
            return c
    kind = _connector_kind(out_name)
    same_kind = [c for c in connectors if _connector_kind(c["connector"]) == kind]
    if same_kind:
        return same_kind[0]
    return connectors[0]


def inspect(outputs=None, nv=None):
    """Inspect active displays strictly read-only. Pairs the active output to its DRM connector."""
    drm_dir = _p("/sys/class/drm")
    connectors = []
    if os.path.isdir(drm_dir):
        for path in sorted(glob.glob(os.path.join(drm_dir, "card*-*"))):
            if _read_text(os.path.join(path, "status")) == "connected":
                name = os.path.basename(path).split("-", 1)[1]
                edid_b = _read_bytes(os.path.join(path, "edid"))
                caps = parse_edid_link_caps(edid_b)
                scdc_fx, dpcd_fx = _scan_sysfs_registers(path)
                connectors.append({
                    "connector": name,
                    "kind": _connector_kind(name),
                    "path": path,
                    "enabled": _read_text(os.path.join(path, "enabled")) or "unknown",
                    "dpms": _read_text(os.path.join(path, "dpms")) or "unknown",
                    "caps": caps,
                    "scdc": scdc_fx,
                    "dpcd": dpcd_fx,
                })

    nv = nv or {}
    outs = outputs or []
    out = next((o for o in outs if isinstance(o, dict) and o.get("current")), outs[0] if outs else None)
    out_name = out.get("output") if isinstance(out, dict) else None
    primary = _match_output_connector(out_name, connectors)

    probe_note = ""
    scdc = primary["scdc"] if primary else None
    dpcd = primary["dpcd"] if primary else None
    if primary and scdc is None and dpcd is None:
        perm_blocked = False
        kind = primary["kind"]
        if kind == "dp":
            for aux in _connector_bound_devices(primary["path"], "dp"):
                res, err = _probe_dp_aux(aux)
                if res:
                    dpcd = res
                    break
                if err == "permission":
                    perm_blocked = True
        elif kind == "hdmi":
            for i2c in _connector_bound_devices(primary["path"], "hdmi"):
                res, err = _probe_i2c_scdc(i2c)
                if res:
                    scdc = res
                    break
                if err == "permission":
                    perm_blocked = True
        if perm_blocked and scdc is None and dpcd is None:
            probe_note = "Direct SCDC/DPCD register read requires elevated permission; using DRM sysfs + driver state."

    cur = out.get("current") if isinstance(out, dict) else None
    mode_str = "%dx%d @ %.2f Hz" % (cur["w"], cur["h"], cur["rate"]) if cur else "Unknown"
    color_sp = NV_COLOR_SPACES.get(str(nv.get("CurrentColorSpace")), "RGB (assumed)" if cur else "Unknown")
    color_rng = NV_COLOR_RANGES.get(str(nv.get("ColorRange")), "Unknown")
    dith = NV_DITHERING.get(str(nv.get("Dithering")), "Unknown")
    dith_depth = NV_DITHER_DEPTH.get(str(nv.get("CurrentDitheringDepth")), "Unknown")

    bpc = 10 if str(nv.get("CurrentDitheringDepth")) == "3" else (6 if str(nv.get("CurrentDitheringDepth")) == "1" else 8)
    raw_gbps = None
    if cur:
        chroma = 2 if str(nv.get("CurrentColorSpace")) == "1" else (1.5 if str(nv.get("CurrentColorSpace")) == "3" else 3)
        raw_gbps = (cur["w"] * cur["h"] * cur["rate"] * bpc * chroma * 1.15) / 1e9

    caps = primary["caps"] if primary else {}
    errors = 0
    lane_bad = False
    if scdc:
        errors += scdc.get("error_total", 0)
        if scdc.get("lane_locks") is False:
            lane_bad = True
    if dpcd:
        errors += dpcd.get("symbol_errors", 0)

    dsc_active = False
    if dpcd and dpcd.get("dsc_enabled") is True:
        dsc_active = True
    elif raw_gbps is not None:
        if scdc and scdc.get("frl_gbps"):
            if raw_gbps > scdc["frl_gbps"] * 0.90:
                dsc_active = True
        elif dpcd and dpcd.get("link_gbps_per_lane") and dpcd.get("lanes"):
            dp_data = dpcd["link_gbps_per_lane"] * dpcd["lanes"] * 0.8
            if raw_gbps > dp_data:
                dsc_active = True
        elif caps.get("max_tmds_mhz") and not caps.get("max_frl_code"):
            tmds_cap = caps["max_tmds_mhz"] * 0.024
            if raw_gbps > tmds_cap * 1.02:
                dsc_active = True

    if errors > 0 or lane_bad:
        badge, tone = "Cable Errors", "err"
    elif dsc_active:
        badge, tone = "DSC Active", "warn"
    else:
        badge, tone = "Uncompressed", "ok"

    conn_name = primary["connector"] if primary else (out_name or "Unknown")
    link_desc = []
    if scdc and scdc.get("frl_name"):
        link_desc.append(scdc["frl_name"])
    elif dpcd and dpcd.get("link_rate"):
        link_desc.append("%s × %s lanes" % (dpcd["link_rate"], dpcd.get("lanes") or "?"))
    elif caps.get("max_frl_code"):
        link_desc.append(HDMI_FRL_RATES.get(caps["max_frl_code"], ("FRL", 0))[0])
    elif caps.get("max_tmds_mhz"):
        link_desc.append("HDMI TMDS (EDID max %d MHz)" % caps["max_tmds_mhz"])
    if raw_gbps is not None:
        link_desc.append("%.1f Gbps pixel stream" % raw_gbps)

    details = [
        ("Connector", conn_name),
        ("Active mode", mode_str),
        ("Link speed", ", ".join(link_desc) if link_desc else "DRM + driver standard link"),
        ("Colour & range", "%s · %s" % (color_sp, color_rng)),
        ("Bit depth & dithering", "%s · Dithering: %s" % (dith_depth, dith)),
        ("Error counters", "%d errors%s" % (errors, " (lane lock lost)" if lane_bad else "")),
    ]
    if probe_note:
        details.append(("Register probe", probe_note))

    summary = "%s · %s" % (conn_name, link_desc[0] if link_desc else color_sp)
    if errors:
        summary += " · %d cable errors" % errors
    return {
        "badge": badge,
        "tone": tone,
        "summary": summary,
        "connector": conn_name,
        "errors": errors,
        "dsc_active": dsc_active,
        "lane_bad": lane_bad,
        "raw_gbps": raw_gbps,
        "color_space": color_sp,
        "color_range": color_rng,
        "dithering": dith,
        "dither_depth": dith_depth,
        "scdc": scdc,
        "dpcd": dpcd,
        "details": details,
        "probe_note": probe_note,
    }
