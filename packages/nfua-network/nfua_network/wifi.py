"""Wi-Fi: the network security key rules and the profile a new connection gets.

    check_key(security, key)            None or the sentence the password step shows
    new_profile(ssid, security, key, autoconnect=True, hidden=False, metered=None)   {section: {key: value}}
    HIDDEN_SECURITY                      the choices of the Hidden network dialog
    POWERSAVE_CHOICES                    802-11-wireless.powersave values in the order the windows list them
    powersave_word(value)                default / ignore / off / on (the --plan and journal word)
    powersave_default(root="")           what NetworkManager's own configuration makes "default" mean here
    powersave_items(current)             [(value, text)] for a choice list ("Use the system default (here: on)")
"""
import configparser
import glob
import os
import string
import uuid

HIDDEN_SECURITY = (("open", "Open"), ("wpa-psk", "WPA2-Personal"), ("sae", "WPA3-Personal"), ("wep", "WEP (outdated)"))


def needs_key(security):
    return security in ("wpa-psk", "sae", "wep")


def check_key(security, key):
    key = key or ""
    if security == "wpa-psk":
        if len(key) == 64 and all(c in string.hexdigits for c in key):
            return None
        if not 8 <= len(key) <= 63:
            return "The network security key is 8 to 63 characters long (or 64 hexadecimal digits)."
        if any(ord(c) < 32 or ord(c) > 126 for c in key):
            return "The network security key can only use plain letters, digits, spaces and punctuation."
        return None
    if security == "sae":
        if not key:
            return "Enter the network security key."
        if len(key) > 128:
            return "The network security key is too long."
        return None
    if security == "wep":
        if len(key) in (5, 13) or (len(key) in (10, 26) and all(c in string.hexdigits for c in key)):
            return None
        return "A WEP key is 5 or 13 characters, or 10 or 26 hexadecimal digits."
    if security == "wpa-eap":
        return "Enterprise Wi-Fi (802.1X sign-in) is not supported here yet."
    return None


def qr_payload(ssid, security, password="", hidden=False):
    """Standard phone-scannable Wi-Fi QR string (`WIFI:T:...;S:...;P:...;;`)."""
    from . import qrcode
    return qrcode.wifi_payload(ssid, security, password, hidden)


def check_ssid(ssid):
    b = (ssid or "").encode("utf-8")
    if not b:
        return "Enter the network name (SSID)."
    if len(b) > 32:
        return "A network name (SSID) is at most 32 bytes long."
    return None


def new_profile(ssid, security, key="", autoconnect=True, hidden=False, metered=None, id_=None):
    sections = {
        "connection": {"id": id_ or ssid, "uuid": str(uuid.uuid4()), "type": "802-11-wireless",
                       "autoconnect": bool(autoconnect)},
        "802-11-wireless": {"ssid": ssid.encode("utf-8"), "mode": "infrastructure"},
        "ipv4": {"method": "auto"},
        "ipv6": {"method": "auto"},
    }
    if hidden:
        sections["802-11-wireless"]["hidden"] = True
    if metered is not None:
        sections["connection"]["metered"] = 1 if metered else 2
    if security in ("wpa-psk", "sae"):
        sections["802-11-wireless-security"] = {"key-mgmt": security, "psk": key}
    elif security == "wep":
        sections["802-11-wireless-security"] = {"key-mgmt": "none", "wep-key0": key, "wep-key-type": 1,
                                                "auth-alg": "open"}
    elif security == "owe":
        sections["802-11-wireless-security"] = {"key-mgmt": "owe"}
    return sections


def band_text(freq):
    if not freq:
        return ""
    return "6 GHz" if freq >= 5925 else "5 GHz" if freq >= 4900 else "2.4 GHz"


def channel_of(freq):
    if 2412 <= freq <= 2472:
        return (freq - 2407) // 5
    if freq == 2484:
        return 14
    if 5000 <= freq < 5925:
        return (freq - 5000) // 5
    if freq >= 5955:
        return (freq - 5950) // 5
    return 0


def random_password(n=12):
    """A hotspot password that is easy to type on a phone: letters and digits, no look-alikes."""
    import secrets
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(n))


BANDS = (("", "Any available"), ("bg", "2.4 GHz"), ("a", "5 GHz"))


def check_hotspot(name, password, band, allow_empty_password=False):
    bad = check_ssid(name)
    if bad:
        return ("name", bad)
    if not (allow_empty_password and not password):
        bad = check_key("wpa-psk", password)
        if bad:
            return ("password", bad)
    if band not in [b for b, _l in BANDS]:
        return ("band", "Choose a band: any, 2.4 GHz or 5 GHz.")
    return None


def hotspot_profile(name, password, band="", iface=""):
    """What `nmcli device wifi hotspot` makes: access-point mode, IPv4 shared (NAT + DHCP through NetworkManager),
    WPA2-Personal (CCMP); the key kept by NetworkManager so it starts without anybody signed in."""
    sec = {"connection": {"id": "Hotspot", "uuid": str(uuid.uuid4()), "type": "802-11-wireless", "autoconnect": False},
           "802-11-wireless": {"ssid": name.encode("utf-8"), "mode": "ap"},
           "802-11-wireless-security": {"key-mgmt": "wpa-psk", "psk": password, "proto": ["rsn"], "pairwise": ["ccmp"],
                                        "group": ["ccmp"], "psk-flags": 0},
           "ipv4": {"method": "shared"}, "ipv6": {"method": "ignore"}}
    if band:
        sec["802-11-wireless"]["band"] = band
    if iface:
        sec["connection"]["interface-name"] = iface
    return sec


# ---- Wi-Fi power saving (802-11-wireless.powersave, uint32; NetworkManager applies it when the network connects)
PS_DEFAULT, PS_IGNORE, PS_DISABLE, PS_ENABLE = 0, 1, 2, 3
POWERSAVE_WORDS = {PS_DEFAULT: "default", PS_IGNORE: "ignore", PS_DISABLE: "off", PS_ENABLE: "on"}
POWERSAVE_TEXT = {PS_DEFAULT: "Use the system default", PS_ENABLE: "On: saves battery",
                  PS_DISABLE: "Off: fastest replies, fewest drop-outs", PS_IGNORE: "Leave it to the adapter's driver"}
POWERSAVE_CHOICES = (PS_DEFAULT, PS_ENABLE, PS_DISABLE, PS_IGNORE)
POWERSAVE_WHY = ("Power saving lets the Wi-Fi adapter doze between packets: the battery lasts longer. The cost is "
                 "slower replies (games, calls, remote desktop feel laggy) and, with some adapters and routers, "
                 "dropped connections. Turn it off if Wi-Fi lags or drops out; leave it on for the longest battery "
                 "life.")
POWERSAVE_WHEN = "Takes effect the next time this computer connects to the network."


def powersave_word(value):
    return POWERSAVE_WORDS.get(value, str(value))


def powersave_of_word(word):
    """--plan word -> value; None when the word is not one of default / ignore / off / on (also disable / enable)."""
    w = (word or "").strip().lower()
    w = {"disable": "off", "enable": "on", "disabled": "off", "enabled": "on"}.get(w, w)
    return next((v for v, name in POWERSAVE_WORDS.items() if name == w), None)


def _nm_conf_files(root=""):
    """NetworkManager's configuration in the order it reads it: NetworkManager.conf, then conf.d files of
    /usr/lib, /run, /etc by file name (a later folder's file of the same name replaces the earlier one)."""
    base = os.path.join(root or "/", "etc", "NetworkManager", "NetworkManager.conf")
    named = {}
    for d in ("usr/lib/NetworkManager/conf.d", "run/NetworkManager/conf.d", "etc/NetworkManager/conf.d"):
        for f in glob.glob(os.path.join(root or "/", d, "*.conf")):
            named[os.path.basename(f)] = f
    return [base] + [named[n] for n in sorted(named)]


def powersave_default(root=""):
    """The value "Use the system default" stands for: wifi.powersave of NetworkManager's [connection] sections
    without a device match (read-only; ROOT = a stand-in folder in tests). NetworkManager's built-in default
    is "ignore" (the driver decides). Sections with match-device are left out: they apply to some adapters
    only. Returns (value, file or "")."""
    val, src = PS_IGNORE, ""
    for path in _nm_conf_files(root):
        cp = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                cp.read_file(f)
        except (OSError, configparser.Error):
            continue
        # inside a file the first [connection-*] section that sets it wins, plain [connection] comes last;
        # a later file wins over an earlier one
        secs = [x for x in cp.sections() if x.startswith("connection-")] + (
            ["connection"] if cp.has_section("connection") else [])
        for sec in secs:
            if cp.has_option(sec, "match-device"):
                continue
            raw = cp.get(sec, "wifi.powersave", fallback=None)
            try:
                v = int(raw.strip()) if raw is not None else None
            except ValueError:
                v = None
            if v in POWERSAVE_WORDS and v != PS_DEFAULT:
                val, src = v, path
                break
    return val, src


def powersave_items(current=PS_DEFAULT):
    """The choice list's rows; a value written by another tool (not 0..3) gets its own row so it is not lost."""
    dflt, _src = powersave_default(os.environ.get("NFUA_NETWORK_NMCONF", ""))
    rows = []
    for v in POWERSAVE_CHOICES:
        text = POWERSAVE_TEXT[v]
        if v == PS_DEFAULT:
            text += " (here: %s)" % POWERSAVE_TEXT[dflt].split(":")[0].lower()
        rows.append((v, text))
    if current not in POWERSAVE_WORDS:
        rows.append((current, "Value %d (set elsewhere)" % current))
    return rows
