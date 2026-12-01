"""1-Click Opt-In Leaderboard Upload for NFUA Performance Index (NFUA-IDX v3.0).

Strictly opt-in: never transmits anything without explicit user confirmation in the UI preview dialog.
Blocks Quick Run submissions and automated agent sessions. Uses a persistent local random salt so
`rig_hash` is anonymous (zero PII, zero hostnames, zero IP tracking). Zero hardcoded secrets.
"""
import hashlib
import json
import os
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request

from nfua_common import paths

from . import APP, DATA_APP, VERSION, benchmarks, history, privacy, safety, scoring, sysinfo

DEFAULT_BASE_URL = "https://nfuaos.org"
MAX_PAYLOAD_BYTES = 15 * 1024  # 15 KB strict cap
MAX_RAW_METRICS_CHARS = 4000   # server slices raw_json at 4096
MAX_ENV_CHARS = 1024           # server slices env_json at 1024
ALLOWED_FORM_FACTORS = ("desktop", "laptop", "handheld", "server")


def salt_path():
    return os.path.join(paths.state_dir(DATA_APP, create=True), "rig_salt.txt")


def get_or_create_salt():
    """Return persistent random local salt stored with 0600 permissions in state_dir('bench')."""
    p = salt_path()
    try:
        with open(p, "r", encoding="utf-8") as f:
            s = f.read().strip()
            if len(s) >= 32:
                return s
    except OSError:
        pass
    os.makedirs(os.path.dirname(p), exist_ok=True)
    s = secrets.token_hex(32)
    tmp = p + ".tmp.%d" % os.getpid()
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, (s + "\n").encode("utf-8"))
    finally:
        os.close(fd)
    os.replace(tmp, p)
    return s


def normalize_hw(text):
    """Normalize hardware string consistently for anonymous rig hashing."""
    clean = privacy.sanitize_text(text or "")
    return re.sub(r"\s+", " ", clean.lower()).strip()


def compute_rig_hash(specs, salt=None):
    """Compute anonymous sha256(cpu|gpu|ram_gb|storage|local_salt)."""
    sp = specs if isinstance(specs, dict) else {}
    norm_cpu = normalize_hw(sp.get("cpu") or "unknown")
    norm_gpu = normalize_hw(sp.get("gpu") or "unknown")
    ram_gb = sp.get("ram_gb")
    if ram_gb is None:
        m = re.search(r"(\d+(?:\.\d+)?)\s*GB", str(sp.get("ram") or ""), re.I)
        ram_gb = m.group(1) if m else "0"
    norm_storage = normalize_hw(sp.get("storage") or "unknown")
    local_salt = salt if salt is not None else get_or_create_salt()
    raw = "%s|%s|%s|%s|%s" % (norm_cpu, norm_gpu, str(ram_gb), norm_storage, local_salt)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def collect_raw_checksums(result):
    """Gather per-stage native/benchmark checksums into a canonical string."""
    cats = (result or {}).get("categories") or {}
    parts = []
    for k in scoring.CATEGORY_ORDER:
        raw = (cats.get(k) or {}).get("raw") or {}
        parts.append(str(raw.get("checksum") or ""))
    return "|".join(parts)


def collect_checksums_dict(result):
    """Return compact per-stage checksum map for submission payload."""
    cats = (result or {}).get("categories") or {}
    out = {}
    for k in scoring.CATEGORY_ORDER:
        raw = (cats.get(k) or {}).get("raw") or {}
        out[k] = str(raw.get("checksum") or "")
    return out


def compute_build_commitment(build_hash_hex, nonce, raw_checksums_str):
    """Public SHA-256 commitment: sha256(build_hash + nonce + raw_checksums)."""
    msg = "%s%s%s" % (str(build_hash_hex or ""), str(nonce or ""), str(raw_checksums_str or ""))
    return hashlib.sha256(msg.encode("utf-8")).hexdigest()


def can_submit(result, env=None):
    """Return (allowed: bool, reason: str)."""
    why = safety.gate(env)
    if why:
        return False, why
    if not isinstance(result, dict) or not (result.get("categories") or {}):
        return False, "Run a Full Calibration benchmark before submitting."
    if result.get("quick"):
        return False, "Quick Run results cannot be submitted to the leaderboard. Run a Full Benchmark."
    return True, ""


def fetch_nonce(base_url=DEFAULT_BASE_URL, timeout=5.0):
    """Fetch one-time server nonce via POST /api/leaderboard/nonce (graceful fallback on 404)."""
    url = "%s/api/leaderboard/nonce" % base_url.rstrip("/")
    req = urllib.request.Request(
        url,
        data=b"{}",
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "%s/%s" % (APP, VERSION),
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(4096).decode("utf-8", errors="replace")
            data = json.loads(body) if body.strip() else {}
            if isinstance(data, dict):
                return str(data.get("nonce") or "")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return ""
        raise RuntimeError("Leaderboard nonce error (HTTP %d)" % e.code) from e
    except urllib.error.URLError as e:
        raise RuntimeError("Could not reach leaderboard server: %s" % e.reason) from e
    except (ValueError, OSError) as e:
        raise RuntimeError("Invalid leaderboard nonce response: %s" % e) from e
    return ""


def sanitize_share_url(url):
    """Accept only well-formed https:// URLs with a non-empty host; return '' otherwise."""
    s = str(url or "").strip()
    if not s or any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7f for ch in s):
        return ""
    try:
        parsed = urllib.parse.urlsplit(s)
    except ValueError:
        return ""
    if parsed.scheme.lower() != "https" or not parsed.netloc or not parsed.hostname:
        return ""
    if s[:8].lower() != "https://":
        return ""
    return "https://" + s[8:]


def _normalize_form_factor(form_factor, is_vm=False):
    if is_vm:
        return "server"
    ff = str(form_factor or "desktop").strip().lower()
    if ff == "vm":
        return "server"
    if ff in ALLOWED_FORM_FACTORS:
        return ff
    return "desktop"


def _clean_handle(display_handle, extra_redact=()):
    raw = privacy.sanitize_text(str(display_handle or "").strip(), extra_redact=extra_redact)
    safe = re.sub(r"[^A-Za-z0-9 _.-]", "", raw).strip()[:24]
    return safe if len(safe) >= 2 else "Anonymous Rig"


def _compact_raw_metrics(cats):
    """Build exact raw_metrics schema expected by server handlePostLeaderboard (< 4000 chars)."""
    cs_raw = ((cats.get("cpu_single") or {}).get("raw") or {})
    cm_raw = ((cats.get("cpu_multi") or {}).get("raw") or {})
    mem_raw = ((cats.get("memory") or {}).get("raw") or {})
    gpu_raw = ((cats.get("graphics_3d") or {}).get("raw") or {})
    st_raw = ((cats.get("storage") or {}).get("raw") or {})
    dm_raw = ((cats.get("desktop_media") or {}).get("raw") or {})

    qd1 = st_raw.get("qd1_rand_read_iops")
    if qd1 is None:
        qd1 = st_raw.get("rand_read_iops") or 0.0
    qd32 = st_raw.get("qd32_rand_read_iops")
    if qd32 is None:
        qd32 = st_raw.get("qd32_read_iops") or 0.0

    raw_metrics = {
        "cpu_single": {"mops": round(float(cs_raw.get("mops") or 0.0), 3)},
        "cpu_multi": {
            "mops": round(float(cm_raw.get("mops") or 0.0), 3),
            "threads": int(cm_raw.get("threads") or 1),
        },
        "memory": {
            "bandwidth_gb_s": round(float(mem_raw.get("bandwidth_gb_s") or 0.0), 3),
            "latency_ns": round(float(mem_raw.get("latency_ns") or 0.0), 2),
        },
        "graphics_3d": {
            "mpix_s": round(float(gpu_raw.get("mpix_s") or 0.0), 2),
            "software_renderer": bool(gpu_raw.get("software_renderer")),
        },
        "storage": {
            "rand_read_iops": round(float(qd1), 1),
            "qd1_read_iops": round(float(qd1), 1),
            "qd32_read_iops": round(float(qd32), 1),
            "seq_read_mb_s": round(float(st_raw.get("seq_read_mb_s") or 0.0), 2),
            "seq_write_mb_s": round(float(st_raw.get("seq_write_mb_s") or 0.0), 2),
            "direct_io": st_raw.get("direct_io") is not False,
        },
        "desktop_media": {
            "fps_1080p_eq": round(float(dm_raw.get("fps_1080p_eq") or 0.0), 2),
        },
    }
    encoded = json.dumps(raw_metrics, separators=(",", ":"), ensure_ascii=False)
    if len(encoded) >= MAX_RAW_METRICS_CHARS:
        raise ValueError("raw_metrics exceeds 4000-char limit (%d chars)" % len(encoded))
    return raw_metrics


def _ram_gb_int(specs):
    val = specs.get("ram_gb")
    if val is None:
        m = re.search(r"(\d+(?:\.\d+)?)\s*GB", str(specs.get("ram") or ""), re.I)
        val = float(m.group(1)) if m else 1
    try:
        n = int(round(float(val)))
    except (TypeError, ValueError):
        n = 1
    return max(1, min(4096, n))


def _limiting_factor_text(res, total_elo, extra_redact=()):
    weak = res.get("weakest") or {}
    if weak.get("balanced") or not weak.get("key"):
        return "Balanced"
    label = privacy.sanitize_text(weak.get("label") or "", extra_redact=extra_redact) or "Balanced"
    w_elo = int(weak.get("elo") if weak.get("elo") is not None else (weak.get("points") or 0))
    drag = int(total_elo) - w_elo
    if drag >= 120:
        return "%s (-%d ELO)" % (label, drag)
    return label


def build_submit_payload(result, display_handle="", form_factor=None, nonce="",
                         salt=None, extra_redact=()):
    """Build sanitized, size-checked (< 15 KB) leaderboard submission payload matching server schema."""
    res = result if isinstance(result, dict) else {}
    specs = privacy.sanitize_specs(res.get("specs") or {}, extra_redact=extra_redact)

    virt_info = {
        "is_vm": bool(specs.get("is_vm", False)),
        "virt": privacy.sanitize_text(specs.get("virt") or "none", extra_redact=extra_redact) or "none",
    }
    if "is_vm" not in specs:
        v = sysinfo.detect_virtualization()
        virt_info = {
            "is_vm": bool(v.get("is_vm")),
            "virt": privacy.sanitize_text(v.get("virt") or "none", extra_redact=extra_redact) or "none",
        }
    is_vm = bool(virt_info["is_vm"])

    detected_ff = form_factor or specs.get("form_factor") or sysinfo.detect_form_factor(virt_info)
    ff = _normalize_form_factor(detected_ff, is_vm=is_vm)

    env_obj = {"is_vm": is_vm, "virt": virt_info["virt"]}
    if len(json.dumps(env_obj, separators=(",", ":"))) > MAX_ENV_CHARS:
        env_obj = {"is_vm": is_vm, "virt": virt_info["virt"][:64]}

    cats = res.get("categories") or {}
    def _elo(k):
        row = cats.get(k) or {}
        return int(row.get("elo") if row.get("elo") is not None else (row.get("points") or 0))

    total_elo = int(res.get("total_elo") if res.get("total_elo") is not None else (res.get("total_points") or 0))
    b_hash = str(res.get("build_hash") or benchmarks.build_hash())
    chk_str = collect_raw_checksums(res)
    commitment = compute_build_commitment(b_hash, nonce, chk_str)

    cpu_model = privacy.sanitize_text(specs.get("cpu") or "", extra_redact=extra_redact)[:96] or "Unknown CPU"
    gpu_model = privacy.sanitize_text(specs.get("gpu") or "", extra_redact=extra_redact)[:96] or "Unknown GPU"
    storage_model = privacy.sanitize_text(specs.get("storage") or "", extra_redact=extra_redact)[:96] or "NVMe / SSD"
    display_info = privacy.sanitize_text(specs.get("display") or "", extra_redact=extra_redact)[:64]
    os_version = privacy.sanitize_text(specs.get("os") or "", extra_redact=extra_redact)[:48] or "NFUA OS"

    payload = {
        "handle": _clean_handle(display_handle, extra_redact=extra_redact),
        "form_factor": ff,
        "is_vm": is_vm,
        "env": env_obj,
        "os_version": os_version,
        "index_version": "3.0",
        "season": "2026",
        "cpu_model": cpu_model,
        "gpu_model": gpu_model,
        "ram_gb": _ram_gb_int(specs),
        "storage_model": storage_model,
        "display_info": display_info,
        "total_score": total_elo,
        "cpu_single": _elo("cpu_single"),
        "cpu_multi": _elo("cpu_multi"),
        "memory_score": _elo("memory"),
        "gpu_3d": _elo("graphics_3d"),
        "storage_score": _elo("storage"),
        "media_score": _elo("desktop_media"),
        "limiting_factor": _limiting_factor_text(res, total_elo, extra_redact=extra_redact),
        "from_export": True,
        "quick": False,
        "rig_hash": compute_rig_hash(specs, salt=salt),
        "nonce": str(nonce or ""),
        "build_commitment": commitment,
        "checksums": collect_checksums_dict(res),
        "raw_metrics": _compact_raw_metrics(cats),
    }

    encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(encoded) >= MAX_PAYLOAD_BYTES:
        raise ValueError("Submission payload exceeds 15 KB limit (%d bytes)" % len(encoded))
    return payload


def submit(result, display_handle="", form_factor=None, base_url=DEFAULT_BASE_URL,
           timeout=8.0, salt=None, extra_redact=()):
    """Submit a Full Calibration benchmark result to the opt-in leaderboard and update history.json."""
    why = safety.gate()
    if why:
        raise safety.Refused(why)
    allowed, reason = can_submit(result)
    if not allowed:
        raise ValueError(reason)

    nonce = fetch_nonce(base_url=base_url, timeout=min(timeout, 5.0))
    payload = build_submit_payload(
        result,
        display_handle=display_handle,
        form_factor=form_factor,
        nonce=nonce,
        salt=salt,
        extra_redact=extra_redact,
    )
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(body) >= MAX_PAYLOAD_BYTES:
        raise ValueError("Submission payload exceeds 15 KB limit (%d bytes)" % len(body))

    url = "%s/api/leaderboard" % base_url.rstrip("/")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "%s/%s" % (APP, VERSION),
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp_raw = resp.read(16384).decode("utf-8", errors="replace")
            resp_data = json.loads(resp_raw) if resp_raw.strip() else {}
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read(512).decode("utf-8", errors="replace").strip()
        except OSError:
            pass
        raise RuntimeError("Leaderboard upload failed (HTTP %d): %s" % (e.code, err_body or e.reason)) from e
    except urllib.error.URLError as e:
        raise RuntimeError("Could not upload to leaderboard: %s" % e.reason) from e
    except ValueError as e:
        raise RuntimeError("Invalid server response: %s" % e) from e

    fallback_wp = int(result.get("world_percentile") or scoring.world_percentile(payload["total_score"]))
    raw_pct = resp_data.get("top_pct")
    if raw_pct is None:
        raw_pct = resp_data.get("world_percentile")
    if raw_pct is not None:
        try:
            out_pct = max(1, min(99, int(raw_pct)))
        except (TypeError, ValueError):
            out_pct = fallback_wp
    else:
        out_pct = fallback_wp

    top_pct_label = "Top %d%% in the world" % out_pct
    share_url = sanitize_share_url(resp_data.get("share_url"))

    updates = {
        "world_percentile": out_pct,
        "world_label": top_pct_label,
        "top_pct_label": top_pct_label,
    }
    if share_url:
        updates["share_url"] = share_url
    for k in ("better_than_pct", "elo_total", "tier_id", "tier_name", "personal_best", "run_count"):
        if k in resp_data and resp_data[k] is not None:
            updates[k] = resp_data[k]

    run_id = result.get("id")
    if run_id and safety.can_save_history(history.path()):
        history.update_run(run_id, updates)

    out = {
        "ok": True,
        "world_percentile": out_pct,
        "top_pct": out_pct,
        "top_pct_label": top_pct_label,
        "share_url": share_url,
        "payload_bytes": len(body),
        "rig_hash": payload["rig_hash"],
    }
    for k in ("better_than_pct", "elo_total", "tier_id", "tier_name", "personal_best", "run_count"):
        if k in resp_data and resp_data[k] is not None:
            out[k] = resp_data[k]
    return out
