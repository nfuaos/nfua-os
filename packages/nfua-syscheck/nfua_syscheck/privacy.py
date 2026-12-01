"""Privacy scrubbing for Support Report export (M-55): strips identity, IPs, MACs, serials, UUIDs, tokens."""
import ipaddress
import os
import pwd
import re
import socket

_PCI_SLOT_RX = re.compile(r"\b[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-9]\b")
_IPV4_MAPPED_RX = re.compile(r"(?<![A-Za-z0-9:])::(?:[fF]{4}:)?(?:\d{1,3}\.){3}\d{1,3}\b")
# Broad candidate IPv6 matcher validated via ipaddress.ip_address() so compressed `::` mid-addresses
# and `%zone` IDs are caught while `HH:MM:SS` timestamps and protected PCIe BDFs are never touched.
_IPV6_CAND_RX = re.compile(
    r"(?<![A-Za-z0-9:.])"
    r"(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4}(?:%[A-Za-z0-9_.-]+)?"
    r"(?:/\d{1,3})?"
    r"(?![A-Za-z0-9:.])"
)
_IPV4_RX = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?:/\d{1,2})?\b")
_MAC_RX = re.compile(r"\b(?:[0-9a-fA-F]{2}[:_-]){5}[0-9a-fA-F]{2}\b")
_UUID_RX = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
_SERIAL_RX = re.compile(
    r"\b(?:S/N|Serial(?:\s*(?:No\.?|Number))?|Part\s*Number|Asset\s*Tag)\s*(?:[:=#]\s*|\s+)[A-Za-z0-9_.-]{4,}"
    r"|\bSN\s*[:=#]\s*[A-Za-z0-9_.-]{4,}",
    re.I,
)
_TOKEN_RX = re.compile(
    r"(?i)(?:bearer\s+[A-Za-z0-9._~+/=-]{8,}|"
    r"[\"']?(?:api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|token|secret|password|passwd|cookie)[\"']?"
    r"\s*[:=]\s*(?:[\"'][^\"'\n]{3,}[\"']|(?:bearer\s+)?[^\s,;\"']+))"
)
_EMAIL_RX = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_HOME_PATH_RX = re.compile(r"(?:/home/[A-Za-z0-9._-]+(?:/[^\s\"'`,;)]*)?)")

_GENERIC_TOKENS = frozenset({
    "user", "users", "root", "localhost", "nfua", "nfua-os", "linux", "desktop",
    "ubuntu", "debian", "admin", "guest", "test", "live", "system",
})


def _identity_tokens(extra=()):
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
        fqdn = socket.getfqdn().strip()
        short = socket.gethostname().split(".")[0].strip()
        for h in (fqdn, short):
            if h and h.lower() not in _GENERIC_TOKENS and len(h) >= 3:
                tokens.append(h)
    except OSError:
        pass
    for item in extra or ():
        s = str(item or "").strip()
        if s and len(s) >= 3 and s.lower() not in _GENERIC_TOKENS:
            tokens.append(s)
    return sorted(set(tokens), key=len, reverse=True)


def _scrub_ipv4(match):
    raw = match.group(0)
    ip_part = raw.split("/", 1)[0]
    try:
        addr = ipaddress.ip_address(ip_part)
    except ValueError:
        return raw
    if addr.is_loopback:
        return raw
    return "<IP>"


def _scrub_ipv6(match):
    raw = match.group(0)
    if "::" not in raw and raw.count(":") < 3:
        return raw
    core = raw.split("/", 1)[0].split("%", 1)[0]
    try:
        addr = ipaddress.ip_address(core)
    except ValueError:
        return raw
    if addr.version != 6 or addr.is_loopback:
        return raw
    return "<IPv6>"


def scrub(text, extra_redact=()):
    """Scrub usernames, $HOME, hostnames (short & FQDN), IPs, MACs, serials, UUIDs, emails, and tokens."""
    out = str(text or "")
    # Protect PCIe slot BDFs (0000:2b:00.0) so they are never misread by IPv6 matching
    pci_slots = []

    def _hold_pci(m):
        pci_slots.append(m.group(0))
        return "\x00PCISLOT_%d\x00" % (len(pci_slots) - 1)

    out = _PCI_SLOT_RX.sub(_hold_pci, out)

    # Collapse full home paths (including subpaths) first, then specific identity tokens
    for tok in _identity_tokens(extra_redact):
        if "/" in tok:
            out = re.sub(re.escape(tok) + r"(?:/[^\s\"'`,;)]*)?", "<HOME>", out, flags=re.IGNORECASE)
    out = _HOME_PATH_RX.sub("<HOME>", out)
    for tok in _identity_tokens(extra_redact):
        if "/" not in tok:
            out = re.sub(r"(?<![A-Za-z0-9_])" + re.escape(tok) + r"(?![A-Za-z0-9_])",
                         "<REDACTED>", out, flags=re.IGNORECASE)

    out = _EMAIL_RX.sub("<EMAIL>", out)
    out = _TOKEN_RX.sub("<SECRET>", out)
    out = _MAC_RX.sub("<MAC>", out)
    out = _UUID_RX.sub("<UUID>", out)
    out = _SERIAL_RX.sub("<SERIAL>", out)
    out = _IPV4_MAPPED_RX.sub("<IP>", out)
    out = _IPV6_CAND_RX.sub(_scrub_ipv6, out)
    out = _IPV4_RX.sub(_scrub_ipv4, out)

    for idx, val in enumerate(pci_slots):
        out = out.replace("\x00PCISLOT_%d\x00" % idx, val)
    return out
