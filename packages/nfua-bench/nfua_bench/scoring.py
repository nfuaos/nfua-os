"""NFUA-IDX v3.0 (Season 2026) Log-Bell Elo scoring, 7 Tiers, World Percentile, Flex Tags, and Limiting Factor."""
import math
import re

CATEGORY_ORDER = (
    "cpu_single",
    "cpu_multi",
    "memory",
    "graphics_3d",
    "storage",
    "desktop_media",
)

CATEGORY_LABELS = {
    "cpu_single": "CPU Single-Core",
    "cpu_multi": "CPU Multi-Core",
    "memory": "Memory (RAM)",
    "graphics_3d": "GPU",
    "storage": "Primary Storage",
    "desktop_media": "Desktop & Media",
}

CHANNEL_WEIGHTS = {
    "cpu_single": 0.18,
    "cpu_multi": 0.18,
    "memory": 0.12,
    "graphics_3d": 0.28,
    "storage": 0.14,
    "desktop_media": 0.10,
}

ELO_K = 400.0
ELO_MID = 2100.0
ELO_SCALE = 385.0
ELO_MIN = 100
ELO_MAX = 3999
ELO_SIGMA_Z = 2.3377
ELO_FLAGSHIP = 3000
ELO_BAR_MAX = 3400
ANCHOR_3D_MPIX_S = 1608.0  # 2026 OC Flagship = 3,000 ELO

# Exact tier definitions from assets/tiers/tiers.json
TIER_DEFS = (
    {"tier": 1, "id": "potato-pc", "name": "Potato PC", "elo_min": 0, "elo_max": 999,
     "range": "< 1,000", "color": "#8B8163", "highlight": "#B5AA88", "icon": "potato-pc.png"},
    {"tier": 2, "id": "wooden-pc", "name": "Wooden PC", "elo_min": 1000, "elo_max": 1499,
     "range": "1,000–1,499", "color": "#A45A2A", "highlight": "#D98A4E", "icon": "wooden-pc.png"},
    {"tier": 3, "id": "toaster", "name": "Toaster", "elo_min": 1500, "elo_max": 1899,
     "range": "1,500–1,899", "color": "#F97316", "highlight": "#FDBA74", "icon": "toaster.png"},
    {"tier": 4, "id": "office-pc", "name": "Office PC", "elo_min": 1900, "elo_max": 2299,
     "range": "1,900–2,299", "color": "#38BDF8", "highlight": "#BAE6FD", "icon": "office-pc.png"},
    {"tier": 5, "id": "gaming-pc", "name": "Gaming PC", "elo_min": 2300, "elo_max": 2649,
     "range": "2,300–2,649", "color": "#E879F9", "highlight": "#F5D0FE", "icon": "gaming-pc.png"},
    {"tier": 6, "id": "esports-pc", "name": "Esports PC", "elo_min": 2650, "elo_max": 2999,
     "range": "2,650–2,999", "color": "#FF4D6D", "highlight": "#FF94A8", "icon": "esports-pc.png"},
    {"tier": 7, "id": "supercomputer", "name": "Supercomputer", "elo_min": 3000, "elo_max": None,
     "range": "3,000+", "color": "#F5B700", "highlight": "#FFE066", "icon": "supercomputer.png"},
)

_TIER_BY_NAME = {t["name"]: t for t in TIER_DEFS}

# Exact per-channel styles from assets/parts/parts.json
PART_STYLES = {
    "cpu_single": {"id": "cpu-single", "title": "CPU Single-Core", "grad_start": "#0284C7",
                   "grad_end": "#38BDF8", "text_hex": "#7DD3FC", "icon": "cpu-single.png"},
    "cpu_multi": {"id": "cpu-multi", "title": "CPU Multi-Core", "grad_start": "#4F46E5",
                  "grad_end": "#818CF8", "text_hex": "#A5B4FC", "icon": "cpu-multi.png"},
    "memory": {"id": "memory-ram", "title": "Memory (RAM)", "grad_start": "#059669",
               "grad_end": "#34D399", "text_hex": "#6EE7B7", "icon": "memory-ram.png"},
    "graphics_3d": {"id": "graphics-3d", "title": "GPU", "grad_start": "#E11D48",
                    "grad_end": "#FF4D6D", "text_hex": "#FF94A8", "icon": "graphics-3d.png"},
    "storage": {"id": "primary-storage", "title": "Primary Storage", "grad_start": "#D97706",
                "grad_end": "#FBBF24", "text_hex": "#FDE68A", "icon": "primary-storage.png"},
    "desktop_media": {"id": "desktop-media", "title": "Desktop & Media", "grad_start": "#C026D3",
                      "grad_end": "#E879F9", "text_hex": "#F5D0FE", "icon": "desktop-media.png"},
}

# Log-Bell channel parameters (Season 2026; exact parity with server CAL_2026)
# ELO_i = clamp(100..3999, round(2100 + 385 * (ln(raw) - ln(med)) / sigma))
# where sigma = max(0.05, (ln(flag) - ln(med)) / 2.3377)
_CHANNEL_PARAMS = {
    "cpu_single": (4200.0, 12000.0),
    "cpu_multi": (36000.0, 205000.0),
    "memory": (28.0, 95.0),
    "graphics_3d": (135.0, ANCHOR_3D_MPIX_S),
    "storage": (18000.0, 115000.0),
    "desktop_media": (450.0, 1600.0),
}

# 50-rig realistic offline Reference Prior (Season 2026; exact parity with server REF_PRIOR_ELOS)
REFERENCE_PRIOR_ELOS = (
    780, 890, 960, 1080, 1180, 1260, 1340, 1410, 1480, 1540,
    1600, 1660, 1710, 1760, 1810, 1850, 1890, 1930, 1965, 2000,
    2030, 2060, 2090, 2115, 2140, 2165, 2190, 2215, 2240, 2265,
    2290, 2315, 2345, 2375, 2405, 2435, 2465, 2495, 2525, 2560,
    2590, 2620, 2655, 2695, 2740, 2790, 2845, 2910, 2985, 3090,
)

REFERENCE_RIGS = (
    ("Potato / Netbook", 850),
    ("Office Laptop", 2100),
    ("Gaming Rig", 2500),
    ("OC 2026 Flagship", 3000),
)

_TIPS = {
    "cpu_single": "Check CPU power plan, background bloat, or CPU mitigations settings for higher single-thread IPC.",
    "cpu_multi": "Check thermal throttling, Game Mode core split, or cooling airflow under sustained all-core load.",
    "memory": "Verify dual-channel RAM population and XMP/EXPO profile in firmware for higher bandwidth and lower latency.",
    "graphics_3d": "Hardware OpenGL is active; check GPU power profile, thermal headroom, or driver settings for higher GPU throughput.",
    "storage": "Use a low-latency NVMe SSD on PCIe Gen4/Gen5 with TRIM enabled and >=15% free space for top 4K IOPS.",
    "desktop_media": "Desktop & Media measures 1080p CPU 2D raster pacing and hardware video decode availability.",
}


def channel_elo_per_doubling(channel):
    """Return exact Elo points per 2x raw metric doubling for CHANNEL."""
    med, flag = _CHANNEL_PARAMS[channel]
    sigma = max(0.05, (math.log(flag) - math.log(med)) / ELO_SIGMA_Z)
    return ELO_SCALE * math.log(2.0) / sigma


CHANNEL_ELO_DOUBLING = {k: round(channel_elo_per_doubling(k), 2) for k in CATEGORY_ORDER}


def log_bell_elo(raw_val, channel):
    """Compute Season 2026 Log-Bell Elo: clamp(100..3999, round(2100 + 385 * (ln(raw) - ln(med)) / sigma))."""
    if raw_val is None or raw_val <= 0.0:
        return ELO_MIN
    med, flag = _CHANNEL_PARAMS[channel]
    sigma = max(0.05, (math.log(flag) - math.log(med)) / ELO_SIGMA_Z)
    z = (math.log(float(raw_val)) - math.log(med)) / sigma
    return max(ELO_MIN, min(ELO_MAX, round(ELO_MID + ELO_SCALE * z)))


def elo_delta_pct(delta_elo, channel=None):
    """Convert an Elo difference into linear % speed delta using per-channel slope when given."""
    k_double = channel_elo_per_doubling(channel) if channel in _CHANNEL_PARAMS else ELO_K
    return (math.pow(2.0, float(delta_elo) / k_double) - 1.0) * 100.0


def format_elo_delta(delta_elo, channel=None, pct_override=None):
    """Format Elo delta + linear % delta, e.g. '+65 ELO (+11.9%)'."""
    d = int(round(delta_elo))
    pct = elo_delta_pct(d, channel=channel) if pct_override is None else float(pct_override)
    sign = "+" if d > 0 else ""
    psign = "+" if pct > 0 else ""
    return "%s%d ELO (%s%.1f%%)" % (sign, d, psign, pct)


def tier_info(tier_name):
    return _TIER_BY_NAME.get(str(tier_name or ""), _TIER_BY_NAME["Office PC"])


def tier_for(elo):
    pts = int(elo or 0)
    for t in reversed(TIER_DEFS):
        if pts >= t["elo_min"]:
            return t["name"]
    return "Potato PC"


def subsystem_tier(elo):
    return tier_for(elo)


def tier_palette(tier_name):
    """Return (color, highlight, highlight) for backwards-compatible callers."""
    t = tier_info(tier_name)
    return (t["color"], t["highlight"], t["highlight"])


def world_percentile(total_elo):
    """Compute 'Top X% in the world' (1..99) against the 50-rig offline Reference Prior."""
    elo = float(total_elo or 0.0)
    prior = REFERENCE_PRIOR_ELOS
    below = sum(1 for v in prior if v < elo)
    better_pct = round((below / float(max(1, len(prior)))) * 100.0)
    return max(1, min(99, 100 - better_pct))


def reference_comparison(total_elo):
    pts = int(total_elo or 0)
    t = tier_info(tier_for(pts))
    pct_top = world_percentile(pts)
    return "%s Tier · Top %d%% in the world" % (t["name"], pct_top)


def _graphics_tip(g3d):
    """Return a vendor- and fallback-aware tip when GPU is the limiting factor."""
    if not g3d.get("gl_available"):
        return "OpenGL acceleration was unavailable; verify graphics drivers in Hardware Setup or run in a desktop session."
    if g3d.get("software_renderer"):
        return "Running under software OpenGL fallback (no GPU acceleration). Use a hardware GPU session for full GPU Elo."
    raw = g3d.get("raw") or {}
    ident = ("%s %s" % (raw.get("vendor") or "", raw.get("renderer") or "")).lower()
    if re.search(r"\bintel\b", ident):
        return "Integrated Intel graphics are active (Mesa); GPU throughput is limited by integrated execution units and shared memory bandwidth."
    if re.search(r"\b(?:amd|radeon|ati)\b", ident):
        return "AMD Radeon graphics are active (Mesa); check power profile / Game Mode or reduce resolution for higher GPU frame rates."
    if re.search(r"\b(?:nvidia|geforce|rtx|gtx)\b", ident):
        return "NVIDIA GPU is active; check power limit, thermal throttling, or driver settings in Hardware Setup."
    return _TIPS["graphics_3d"]


def _with_elo_fields(row):
    elo = int(row.get("elo") or 0)
    row["elo"] = elo
    row["points"] = elo  # compatibility alias
    row["tier"] = tier_for(elo)
    row["pct"] = round(min(150.0, (elo / float(ELO_FLAGSHIP)) * 100.0), 1)
    return row


def score_cpu_single(raw):
    mops = float(raw.get("mops") or 0.0)
    elo = log_bell_elo(mops, "cpu_single") if mops > 0 else 0
    return _with_elo_fields({
        "elo": elo,
        "summary": "%.0f MOps/s single-thread" % mops,
        "raw": raw,
    })


def score_cpu_multi(raw):
    mops = float(raw.get("mops") or 0.0)
    threads = int(raw.get("threads") or 1)
    scaling = float(raw.get("scaling") or 1.0)
    throttle = float(raw.get("throttle_pct") or 0.0)
    elo = log_bell_elo(mops, "cpu_multi") if mops > 0 else 0
    note = " · Thermal throttle %.0f%%" % throttle if throttle > 12.0 else ""
    return _with_elo_fields({
        "elo": elo,
        "summary": "%.0f MOps/s · %dT (%.1fx)%s" % (mops, threads, scaling, note),
        "throttled": throttle > 12.0,
        "raw": raw,
    })


def _parse_positive_float(val):
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if math.isfinite(num) and num > 0.0:
        return num
    return None


def _resolve_ram_gb(raw, ram_gb=None):
    """Match _worker.js computeV3FromRaw(): Number(ramGb || raw?.memory?.ram_gb || 32)."""
    for candidate in (ram_gb, raw.get("ram_gb") if isinstance(raw, dict) else None):
        parsed = _parse_positive_float(candidate)
        if parsed is not None:
            return parsed
    return 32.0


def memory_composite(raw, ram_gb=None):
    """Return composite linear memory metric or 0.0 when missing."""
    raw = raw or {}
    bw = float(raw.get("bandwidth_gb_s") or 0.0)
    lat = float(raw.get("latency_ns") or 0.0)
    if bw > 0 and lat > 0:
        ram_cap = max(4.0, min(128.0, _resolve_ram_gb(raw, ram_gb=ram_gb)))
        return bw * ((70.0 / max(30.0, lat)) ** 0.4) * ((ram_cap / 32.0) ** 0.14)
    return 0.0


def score_memory(raw, ram_gb=None):
    raw = raw or {}
    bw = float(raw.get("bandwidth_gb_s") or 0.0)
    lat = float(raw.get("latency_ns") or 0.0)
    composite = memory_composite(raw, ram_gb=ram_gb)
    elo = log_bell_elo(composite, "memory") if composite > 0 else 0
    return _with_elo_fields({
        "elo": elo,
        "summary": "%.1f GB/s · %.1f ns latency" % (bw, lat),
        "raw": raw,
    })


def score_graphics_3d(raw):
    gl_ok = bool(raw.get("gl_available"))
    sw = bool(raw.get("software_renderer"))
    fps = float(raw.get("fps") or 0.0)
    mpix = float(raw.get("mpix_s") or 0.0)
    if not gl_ok:
        elo = 0
        summary = "OpenGL unavailable (%s)" % (raw.get("note") or "headless")
    elif sw:
        raw_elo = log_bell_elo(mpix, "graphics_3d")
        elo = min(850, raw_elo)
        summary = "%.1f FPS · Software GL (%s)" % (fps, (raw.get("renderer") or "llvmpipe").split("(")[0].strip())
    else:
        elo = log_bell_elo(mpix, "graphics_3d")
        summary = "%.1f FPS (%.0f MPix/s)" % (fps, mpix)
    return _with_elo_fields({
        "elo": elo,
        "summary": summary,
        "software_renderer": sw,
        "gl_available": gl_ok,
        "raw": raw,
    })


def storage_composite(raw):
    """Return (composite, direct, has_qd32, seq_r, seq_w, qd1_r, qd32_r) for storage."""
    raw = raw or {}
    seq_r = float(raw.get("seq_read_mb_s") or 0.0)
    seq_w = float(raw.get("seq_write_mb_s") or 0.0)
    qd1_r = float(raw.get("qd1_rand_read_iops") if raw.get("qd1_rand_read_iops") is not None else (raw.get("rand_read_iops") or 0.0))
    qd32_r = float(raw.get("qd32_rand_read_iops") or 0.0)
    direct = raw.get("direct_io") is not False

    # Anti-cheat clamp ONLY when O_DIRECT is unavailable so page-cache/tmpfs cannot spoof NVMe.
    eff_qd1 = qd1_r if direct else min(qd1_r, 15000.0)
    eff_qd32 = qd32_r if direct else min(qd32_r, 60000.0)
    avg_seq = (seq_r + seq_w) * 0.5
    eff_seq = avg_seq if direct else min(avg_seq, 1800.0)

    has_qd32 = qd32_r > 0.0
    if eff_qd32 > 0.0:
        composite = eff_qd1 * 0.45 + (eff_qd32 * 0.14) * 0.30 + eff_seq * 7.5 * 0.25
    else:
        composite = eff_qd1 * 0.65 + eff_seq * 8.0 * 0.35

    has_io = (seq_r > 0 or seq_w > 0 or qd1_r > 0 or qd32_r > 0)
    return (composite if has_io else 0.0), direct, has_qd32, seq_r, seq_w, qd1_r, qd32_r


def score_storage(raw):
    composite, direct, has_qd32, seq_r, seq_w, qd1_r, qd32_r = storage_composite(raw)
    elo = log_bell_elo(composite, "storage") if composite > 0 else 0
    mode_tag = "O_DIRECT" if direct else "Buffered"
    if has_qd32:
        summary = "%.0f / %.0f MB/s R/W · %s QD1 / %s QD32 4K IOPS (%s)" % (
            seq_r, seq_w, "{:,}".format(round(qd1_r)), "{:,}".format(round(qd32_r)), mode_tag)
    else:
        summary = "%.0f / %.0f MB/s R/W · %s QD1 4K IOPS (%s)" % (
            seq_r, seq_w, "{:,}".format(round(qd1_r)), mode_tag)

    return _with_elo_fields({
        "elo": elo,
        "summary": summary,
        "direct_io": direct,
        "raw": raw,
    })


def channel_raw_metric(channel, row, specs=None):
    """Extract the linear measured metric used to score CHANNEL from a category ROW."""
    if not isinstance(row, dict):
        return None
    raw = row.get("raw")
    if not isinstance(raw, dict):
        return None
    if channel in ("cpu_single", "cpu_multi"):
        return _parse_positive_float(raw.get("mops"))
    if channel == "memory":
        ram_gb = _extract_ram_gb(specs)
        comp = memory_composite(raw, ram_gb=ram_gb if ram_gb > 0 else None)
        return comp if comp > 0.0 and math.isfinite(comp) else None
    if channel == "graphics_3d":
        if not row.get("gl_available", raw.get("gl_available")):
            return None
        return _parse_positive_float(raw.get("mpix_s"))
    if channel == "storage":
        comp = storage_composite(raw)[0]
        return comp if comp > 0.0 and math.isfinite(comp) else None
    if channel == "desktop_media":
        return _parse_positive_float(raw.get("fps_1080p_eq"))
    return None


def score_desktop_media(raw):
    """Score Desktop & Media strictly on fps_1080p_eq (zero free bonus for render nodes)."""
    fps = float(raw.get("fps_1080p_eq") or 0.0)
    va = bool(raw.get("vaapi_available"))
    hw_dec = raw.get("hw_decode") or "Software Decode"
    elo = log_bell_elo(fps, "desktop_media") if fps > 0 else 0
    return _with_elo_fields({
        "elo": elo,
        "summary": "%.0f FPS 1080p UI · %s" % (fps, hw_dec),
        "vaapi_available": va,
        "raw": raw,
    })


def _extract_ram_gb(specs):
    if not isinstance(specs, dict):
        return 0.0
    if specs.get("ram_gb"):
        try:
            return float(specs["ram_gb"])
        except (TypeError, ValueError):
            pass
    m = re.search(r"(\d+(?:\.\d+)?)\s*GB", str(specs.get("ram") or ""), re.I)
    return float(m.group(1)) if m else 0.0


def compute_flex_tags(cats, specs=None):
    """Compute trademark-free auto Hardware Flex / Roast badges for a scored run."""
    tags = []
    ram_gb = _extract_ram_gb(specs)
    if ram_gb >= 64:
        tags.append({"id": "ram-millionaire", "label": "RAM Millionaire", "tone": "flex",
                     "detail": "%.0f GB system memory" % ram_gb})
    elif ram_gb >= 32:
        tags.append({"id": "tab-hoarder", "label": "Tab Hoarder", "tone": "flex",
                     "detail": "%.0f GB RAM — tabs fear nothing" % ram_gb})
    elif 0 < ram_gb <= 8:
        tags.append({"id": "swap-survivor", "label": "Swap Survivor", "tone": "roast",
                     "detail": "%.0f GB RAM — living on swap" % ram_gb})

    g3d = cats.get("graphics_3d") or {}
    gpu_elo = int(g3d.get("elo") or 0)
    if gpu_elo >= 3000:
        tags.append({"id": "sold-a-kidney", "label": "Sold a Kidney", "tone": "flex",
                     "detail": "Flagship GPU Elo (%d)" % gpu_elo})
    elif gpu_elo >= 2650:
        tags.append({"id": "dedicated-breaker", "label": "Dedicated Breaker", "tone": "flex",
                     "detail": "Esports-class GPU Elo (%d)" % gpu_elo})
    elif gpu_elo >= 2300:
        tags.append({"id": "room-heater", "label": "Room Heater", "tone": "flex",
                     "detail": "Gaming-class GPU Elo (%d)" % gpu_elo})

    cpu_s_elo = int((cats.get("cpu_single") or {}).get("elo") or 0)
    cpu_m_elo = int((cats.get("cpu_multi") or {}).get("elo") or 0)
    cpu_avg = (cpu_s_elo + cpu_m_elo) / 2.0
    if cpu_avg >= 2100 and gpu_elo > 0 and (cpu_avg - gpu_elo) >= 350:
        tags.append({"id": "cpu-carrying", "label": "CPU Carrying the Team", "tone": "roast",
                     "detail": "CPU outpaces GPU by +%d ELO" % round(cpu_avg - gpu_elo)})

    st = cats.get("storage") or {}
    st_elo = int(st.get("elo") or 0)
    if st_elo >= 2650 and st.get("direct_io"):
        tags.append({"id": "zero-load-screens", "label": "Zero Load Screens", "tone": "flex",
                     "detail": "High-IOPS NVMe storage (%d ELO)" % st_elo})
    elif 0 < st_elo < 1500:
        tags.append({"id": "coffee-break-drive", "label": "Coffee Break Drive", "tone": "roast",
                     "detail": "Slow primary storage (%d ELO)" % st_elo})

    threads = int(((cats.get("cpu_multi") or {}).get("raw") or {}).get("threads") or 0)
    if threads >= 16:
        tags.append({"id": "core-hoarder", "label": "Core Hoarder", "tone": "flex",
                     "detail": "%d logical CPU threads" % threads})

    elos = [int((cats.get(k) or {}).get("elo") or 0) for k in CATEGORY_ORDER]
    if elos and (max(elos) - min(elos)) >= 650:
        tags.append({"id": "bottleneck-alert", "label": "Bottleneck Alert", "tone": "warn",
                     "detail": "%d ELO spread between fastest and slowest parts" % (max(elos) - min(elos))})

    return tags


def _limiting_factor(cats):
    vals = sorted(int(cats[k]["elo"]) for k in CATEGORY_ORDER)
    min_elo, max_elo = vals[0], vals[-1]
    median_elo = (vals[2] + vals[3]) / 2.0
    g3d = cats["graphics_3d"]
    is_sw_gl = bool(g3d.get("software_renderer")) or not bool(g3d.get("gl_available"))
    is_throttled = bool(cats["cpu_multi"].get("throttled"))

    if min_elo > 0 and not is_sw_gl and not is_throttled and (
        (max_elo - min_elo < 220) or (min_elo >= 0.90 * median_elo)
    ):
        return {
            "key": None,
            "balanced": True,
            "label": "Balanced System",
            "elo": min_elo,
            "points": min_elo,
            "pct": round((min_elo / float(ELO_FLAGSHIP)) * 100.0, 1),
            "tip": "All 6 hardware channels are closely matched within a tight Elo band.",
        }

    weak_key = min(CATEGORY_ORDER, key=lambda k: cats[k]["elo"])
    tip = _TIPS[weak_key]
    if weak_key == "graphics_3d":
        tip = _graphics_tip(g3d)
    elif weak_key == "cpu_multi" and is_throttled:
        tip = "Sustained multi-core throughput dropped over the run (possible thermal or power limit throttling)."

    weak_elo = int(cats[weak_key]["elo"])
    return {
        "key": weak_key,
        "balanced": False,
        "label": CATEGORY_LABELS[weak_key],
        "elo": weak_elo,
        "points": weak_elo,
        "pct": cats[weak_key]["pct"],
        "tip": tip,
    }


def evaluate(raw_metrics, specs=None, ram_gb=None):
    """Score all 6 raw benchmark outputs into a complete NFUA-IDX v3.0 report."""
    cpu_s = dict(raw_metrics.get("cpu_single") or {})
    cpu_m = dict(raw_metrics.get("cpu_multi") or {})
    s_mops = float(cpu_s.get("mops") or 0.0)
    m_mops = float(cpu_m.get("mops") or 0.0)
    if s_mops > 1e-6 and m_mops > 0.0:
        cpu_m["scaling"] = round(m_mops / s_mops, 3)

    eff_ram_gb = _parse_positive_float(ram_gb)
    if eff_ram_gb is None:
        extracted_ram = _extract_ram_gb(specs)
        eff_ram_gb = extracted_ram if extracted_ram > 0.0 else None

    cats = {
        "cpu_single": score_cpu_single(cpu_s),
        "cpu_multi": score_cpu_multi(cpu_m),
        "memory": score_memory(raw_metrics.get("memory") or {}, ram_gb=eff_ram_gb),
        "graphics_3d": score_graphics_3d(raw_metrics.get("graphics_3d") or {}),
        "storage": score_storage(raw_metrics.get("storage") or {}),
        "desktop_media": score_desktop_media(raw_metrics.get("desktop_media") or {}),
    }
    weighted = sum(int(cats[k]["elo"]) * CHANNEL_WEIGHTS[k] for k in CATEGORY_ORDER)
    total_elo = max(100, round(weighted)) if any(cats[k]["elo"] > 0 for k in CATEGORY_ORDER) else 0
    tier_name = tier_for(total_elo)
    t_def = tier_info(tier_name)
    w_pct = world_percentile(total_elo)

    return {
        "total_elo": total_elo,
        "total_points": total_elo,  # compatibility alias
        "total_pct": round((total_elo / float(ELO_FLAGSHIP)) * 100.0, 1),
        "tier": tier_name,
        "tier_id": t_def["id"],
        "tier_color": t_def["color"],
        "tier_highlight": t_def["highlight"],
        "world_percentile": w_pct,
        "world_label": "Top %d%% in the world" % w_pct,
        "flex_tags": compute_flex_tags(cats, specs=specs),
        "categories": cats,
        "weakest": _limiting_factor(cats),
        "channel_elo_slopes": dict(CHANNEL_ELO_DOUBLING),
        "reference_comparison": reference_comparison(total_elo),
        "references": [{"name": n, "elo": e, "points": e} for n, e in REFERENCE_RIGS],
    }
