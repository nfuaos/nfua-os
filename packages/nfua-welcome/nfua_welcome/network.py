"""Optional Step 0: Internet / Wi-Fi check and quick-connect through NetworkManager (`nmcli`).

Welcome checks connectivity when it starts: when already online (`connectivity == "full"`, or
`"unknown"` while `"connected"`), the Internet step is auto-skipped. When offline, Welcome offers
a simple Wi-Fi connect list (through `nmcli`), a button to open Network Settings (`nfua-network`),
and Skip. Any connection attempt or app launch passes `safety.require()` and `safety.check_program()`
so automation sessions remain read-only and tests use stand-ins only.
"""
import os
import subprocess

from . import safety

NETWORK_APP = "nfua-network"
_TECH_MARKERS = ("802-11-", "802-1x", "nmcli", "dbus", "gdbus", ".psk", "property ", "usage:", " --")


def is_secured_security(security):
    """True when a Wi-Fi security value indicates a password-protected network."""
    sec = (security or "").strip()
    return bool(sec and sec.lower() not in ("open", "--", "none"))


def translate_error(err, ssid=""):
    """Translate raw `nmcli` stderr into a concise, user-friendly message."""
    target = ssid or "this Wi-Fi network"
    raw = (err or "").strip()
    if not raw:
        return "Could not connect to %s." % target
    low = raw.lower()
    if "networkmanager is not running" in low:
        return "NetworkManager is not running."
    if "no network with ssid" in low or "could not be found" in low:
        return "Could not find Wi-Fi network %s. Make sure it is in range and try Refresh." % target
    if "wifi is disabled" in low or "wi-fi is disabled" in low or "radio is disabled" in low:
        return "Wi-Fi is turned off. Open Network Settings to turn it on."
    if "no wi-fi device" in low or "no wifi device" in low or "device is not managed" in low or "is not available" in low:
        return "No Wi-Fi adapter is available right now."
    if "ip configuration" in low:
        return "Connected to %s, but could not get an IP address. Check your router or try Network Settings." % target
    if any(k in low for k in (
        "802-11-wireless-security", "802-1x", "secrets were required", "no secrets",
        "wrong password", "incorrect password", "bad password", "invalid password",
        "authentication failed", "4-way handshake", "pre-shared key", "psk",
    )):
        return "Incorrect Wi-Fi password for %s (or a password is required). Check the password and try again." % target
    if any(k in low for k in ("not authorized", "permission denied", "insufficient privileges")):
        return "Permission was denied while connecting to %s. Try Network Settings." % target
    if "timeout" in low or "timed out" in low or "no answer after" in low:
        return "Connecting to %s timed out. Check the signal or password and try again." % target
    if "connection activation failed" in low:
        return "Could not connect to %s. Check the password or open Network Settings." % target
    clean = raw.splitlines()[0].strip()
    if clean.lower().startswith("error:"):
        clean = clean[6:].strip()
    clean_low = clean.lower()
    if not clean or any(m in clean_low for m in _TECH_MARKERS):
        return "Could not connect to %s." % target
    return clean


def network_command():
    """Path of Network Settings (`nfua-network`), or None when not installed."""
    from nfua_common import apps
    return apps.command(NETWORK_APP)


def _split_terse(line):
    """Split a `nmcli -t` line on unescaped colons (`\\:` becomes `:`)."""
    out, cur, esc = [], [], False
    for ch in line:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur))
    return out


def _parse_networks(text):
    """Deduplicated Wi-Fi access points sorted by connected first, then strongest signal."""
    best = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = _split_terse(line)
        if len(parts) < 4:
            continue
        in_use = parts[0].strip() == "*"
        ssid = parts[1].strip()
        if not ssid:
            continue
        try:
            signal = int(parts[2].strip() or 0)
        except ValueError:
            signal = 0
        security = parts[3].strip() or "Open"
        prev = best.get(ssid)
        if prev is None or (in_use and not prev["in_use"]) or (in_use == prev["in_use"] and signal > prev["signal"]):
            best[ssid] = {"in_use": in_use, "ssid": ssid, "signal": signal, "security": security}
    rows = list(best.values())
    rows.sort(key=lambda r: (not r["in_use"], -r["signal"], r["ssid"].lower()))
    return rows


def now(rescan=False):
    """Read connectivity and Wi-Fi networks:
    {"available", "online", "state", "connectivity", "wifi_available", "wifi_enabled", "networks",
     "network_app", "error"?}."""
    d = {"available": False, "online": None, "state": "unknown", "connectivity": "unknown",
         "wifi_available": False, "wifi_enabled": False, "networks": [],
         "network_app": bool(network_command())}
    rc, out, err = safety.run(["nmcli", "-t", "-f", "STATE,CONNECTIVITY", "general"], read_only=True, timeout=10)
    if rc != 0:
        msg = err.strip()
        if msg.lower().startswith("error:"):
            msg = msg[6:].strip()
        d["error"] = msg or "NetworkManager did not answer"
        return d
    line = next((ln.strip() for ln in out.splitlines() if ln.strip()), "")
    parts = _split_terse(line)
    state = parts[0].strip().lower() if parts else "unknown"
    conn = parts[1].strip().lower() if len(parts) > 1 else "unknown"
    d["available"] = True
    d["state"] = state
    d["connectivity"] = conn
    d["online"] = (conn == "full") or (conn == "unknown" and state == "connected")

    rc_r, out_r, _e = safety.run(["nmcli", "-t", "-f", "WIFI", "general"], read_only=True, timeout=10)
    if rc_r == 0:
        d["wifi_enabled"] = out_r.strip().lower() == "enabled"

    rc_d, out_d, _e = safety.run(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device"], read_only=True, timeout=10)
    if rc_d == 0:
        for dline in out_d.splitlines():
            dp = _split_terse(dline)
            if len(dp) >= 2 and dp[1].strip().lower() == "wifi":
                d["wifi_available"] = True
                break

    if d["wifi_available"] and d["wifi_enabled"]:
        if rescan:
            safety.run(["nmcli", "dev", "wifi", "rescan"], read_only=True, timeout=15)
        rc_w, out_w, _e = safety.run(["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "dev", "wifi", "list"],
                                     read_only=True, timeout=15)
        if rc_w == 0:
            d["networks"] = _parse_networks(out_w)
    return d


def connect(ssid, password=None):
    """Connect to Wi-Fi SSID (gated). {"ok", "ssid", "error"?}."""
    safety.require()
    ssid = str(ssid or "")
    if not ssid or "\x00" in ssid or "\n" in ssid or "\r" in ssid:
        raise ValueError("invalid network name")
    argv = ["nmcli", "dev", "wifi", "connect", ssid]
    if password:
        if "\x00" in password or "\n" in password or "\r" in password:
            raise ValueError("invalid password")
        argv += ["password", password]
    rc, _out, err = safety.run(argv, timeout=30)
    if rc != 0:
        return {"ok": False, "ssid": ssid, "error": translate_error(err, ssid)}
    return {"ok": True, "ssid": ssid}


def open_settings():
    """Open Network Settings on the Wi-Fi page (gated). {"ok", "argv", "error"?}."""
    safety.require()
    cmd = network_command()
    if not cmd:
        return {"ok": False, "argv": None, "error": "Network Settings is not installed."}
    safety.check_program(cmd)
    argv = [cmd, "--page", "wifi"]
    try:
        from nfua_common import scale
        env = scale.child_env(drop_prefixes=("NFUA_WELCOME_",)) if not safety.in_harness() else dict(os.environ)
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env=env, start_new_session=True, cwd=os.path.expanduser("~"))
    except OSError as e:
        return {"ok": False, "argv": argv, "error": str(e)}
    return {"ok": True, "argv": argv}
