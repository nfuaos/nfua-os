"""Privacy sanitization for hardware summaries, exported JSON, and Flex Cards.

Strictly strips usernames, hostnames, home paths, IPv4/IPv6 addresses, filesystem mount paths,
and device serial numbers so exported PNG cards and shared payloads leak zero personal data.
"""
import json
import os
import pwd
import re
import socket
import time

from . import INDEX_VERSION, SEASON, scoring

# Order matters: PCI slots & IPv4-mapped IPv6 before general IPv4/IPv6.
_PCI_SLOT_RX = re.compile(r"\b[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-9]\b")
_IPV4_MAPPED_RX = re.compile(r"(?<![A-Za-z0-9:])::(?:[fF]{4}:)?(?:\d{1,3}\.){3}\d{1,3}\b")
_IPV6_RX = re.compile(
    r"(?<![A-Za-z0-9:])"
    r"(?:(?:[0-9a-fA-F]{1,4}:){2,7}[0-9a-fA-F]{1,4}"
    r"|(?:[0-9a-fA-F]{1,4}:){1,7}:"
    r"|:(?::[0-9a-fA-F]{1,4}){1,7}"
    r"|::)"
    r"(?![A-Za-z0-9:])"
)
_IPV4_RX = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_MOUNT_RX = re.compile(
    r"(?:/(?:home|mnt|media|run/media|tmp|var|opt|srv|Volumes))(?:/(?:\\.|[^\s\"'`,;)])*)+"
)
_SERIAL_RX = re.compile(r"\b(?:S/N|SN|Serial(?:\s*No\.?)?)\s*[:=#]?\s*[A-Za-z0-9_-]{5,}\b", re.I)
_UUID_RX = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")

_GENERIC_TOKENS = frozenset({
    "user", "users", "root", "localhost", "nfua", "nfua-os", "linux", "desktop",
    "ram", "amd", "cpu", "gpu", "ssd", "hdd", "pro", "max", "nvme", "intel",
})


def _identity_tokens(extra=()):
    """Collect active user/home/host strings to strip if they ever appear in hardware strings."""
    tokens = []
    try:
        pw = pwd.getpwuid(os.getuid())
        if pw.pw_dir and pw.pw_dir != "/":
            tokens.append(pw.pw_dir)
        if pw.pw_name and pw.pw_name.lower() not in _GENERIC_TOKENS and len(pw.pw_name) >= 3:
            tokens.append(pw.pw_name)
    except KeyError:
        pass
    for env_k in ("USER", "LOGNAME", "HOME"):
        val = (os.environ.get(env_k) or "").strip()
        if val and val != "/" and val.lower() not in _GENERIC_TOKENS and len(val) >= 3:
            tokens.append(val)
    try:
        host = socket.gethostname().split(".")[0].strip()
        if host and host.lower() not in _GENERIC_TOKENS and len(host) >= 3:
            tokens.append(host)
    except OSError:
        pass
    for item in extra or ():
        s = str(item or "").strip()
        if s and len(s) >= 3 and s.lower() not in _GENERIC_TOKENS:
            tokens.append(s)
    return sorted(set(tokens), key=len, reverse=True)


def sanitize_text(text, extra_redact=()):
    """Strip personal paths, usernames, hostnames, IPs, mounts, UUIDs, and serial numbers."""
    out = str(text or "")
    for tok in _identity_tokens(extra_redact):
        if "/" in tok:
            out = re.sub(re.escape(tok) + r"(?:[^\s\"'`,;)]*)", "", out, flags=re.IGNORECASE)
        else:
            out = re.sub(r"(?<![A-Za-z0-9_])" + re.escape(tok) + r"(?![A-Za-z0-9_])", "", out, flags=re.IGNORECASE)
    out = _MOUNT_RX.sub("", out)
    out = _PCI_SLOT_RX.sub("", out)
    out = _IPV4_MAPPED_RX.sub("", out)
    out = _IPV6_RX.sub("", out)
    out = _IPV4_RX.sub("", out)
    out = _UUID_RX.sub("", out)
    out = _SERIAL_RX.sub("", out)
    out = re.sub(r"\(\s*\)", "", out)
    out = re.sub(r"\s{2,}", " ", out).strip(" ·,-:/")
    return out


def sanitize_specs(specs, extra_redact=()):
    """Return a clean, privacy-safe copy of the hardware summary dictionary."""
    allowed_keys = ("cpu", "gpu", "ram", "storage", "display", "os")
    clean = {}
    src = specs if isinstance(specs, dict) else {}
    for k in allowed_keys:
        val = src.get(k, "")
        cleaned = sanitize_text(val, extra_redact=extra_redact)
        clean[k] = cleaned or "Unknown"
    if "ram_gb" in src and src.get("ram_gb") is not None:
        try:
            clean["ram_gb"] = src["ram_gb"]
        except (TypeError, ValueError):
            pass
    if "is_vm" in src:
        clean["is_vm"] = bool(src.get("is_vm"))
    if "virt" in src and src.get("virt") is not None:
        clean["virt"] = sanitize_text(src.get("virt"), extra_redact=extra_redact) or "none"
    if "form_factor" in src and src.get("form_factor") is not None:
        clean["form_factor"] = sanitize_text(src.get("form_factor"), extra_redact=extra_redact) or "Desktop"
    return clean


def build_leaderboard_payload(result, extra_redact=()):
    """Build a sanitized, privacy-safe JSON payload for opt-in leaderboard export."""
    res = result if isinstance(result, dict) else {}
    total_elo = int(res.get("total_elo") if res.get("total_elo") is not None else (res.get("total_points") or 0))
    tier_name = str(res.get("tier") or scoring.tier_for(total_elo))
    w_pct = int(res.get("world_percentile") if res.get("world_percentile") is not None else scoring.world_percentile(total_elo))

    cats_in = res.get("categories") or {}
    cats_out = {}
    for k in scoring.CATEGORY_ORDER:
        row = cats_in.get(k) or {}
        elo = int(row.get("elo") if row.get("elo") is not None else (row.get("points") or 0))
        cats_out[k] = {
            "elo": elo,
            "points": elo,
            "tier": str(row.get("tier") or scoring.tier_for(elo)),
            "summary": sanitize_text(row.get("summary") or "", extra_redact=extra_redact),
        }

    weak = res.get("weakest") or {}
    w_elo = int(weak.get("elo") if weak.get("elo") is not None else (weak.get("points") or 0))
    limiting = {
        "key": weak.get("key"),
        "balanced": bool(weak.get("balanced", weak.get("key") is None)),
        "label": sanitize_text(weak.get("label") or "Balanced System", extra_redact=extra_redact) or "Balanced System",
        "elo": w_elo,
        "points": w_elo,
        "tip": sanitize_text(weak.get("tip") or "", extra_redact=extra_redact),
    }

    flex_tags = []
    for t in res.get("flex_tags") or []:
        if isinstance(t, dict) and t.get("label"):
            flex_tags.append({
                "id": sanitize_text(t.get("id") or "", extra_redact=extra_redact),
                "label": sanitize_text(t.get("label") or "", extra_redact=extra_redact),
                "tone": str(t.get("tone") or "flex"),
            })

    return {
        "index_version": sanitize_text(res.get("index_version") or INDEX_VERSION, extra_redact=extra_redact) or INDEX_VERSION,
        "season": sanitize_text(res.get("season") or SEASON, extra_redact=extra_redact) or SEASON,
        "timestamp": int(res.get("timestamp") or time.time()),
        "overall": {
            "elo": total_elo,
            "points": total_elo,
            "tier": tier_name,
            "world_percentile": w_pct,
            "flex_tags": flex_tags,
        },
        "categories": cats_out,
        "limiting_factor": limiting,
        "specs": sanitize_specs(res.get("specs") or {}, extra_redact=extra_redact),
        "background_cpu_pct": res.get("background_cpu_pct"),
        "load_warning": sanitize_text(res.get("load_warning") or "", extra_redact=extra_redact) or None,
        "build_hash": str(res.get("build_hash") or ""),
    }


def save_export_json(result, out_path, extra_redact=()):
    """Write sanitized leaderboard JSON atomically to OUT_PATH (zero network calls)."""
    payload = build_leaderboard_payload(result, extra_redact=extra_redact)
    abs_out = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(abs_out), exist_ok=True)
    tmp = abs_out + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, abs_out)
    return abs_out
