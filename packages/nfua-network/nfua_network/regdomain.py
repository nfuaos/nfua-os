"""The wireless regulatory domain (the country whose Wi-Fi rules the kernel applies), read-only.

    read(run=None)      {"available", "country", "world", "dfs", "phys": [{"phy", "country", "self_managed"}],
                         "error"}: what `iw reg get` says (one netlink query, no privileges needed)
    country_name(code)  "World" for 00, else the country's name (Qt's locale table) or the code
    WORLD_WHY           why the world domain matters (the Wi-Fi page's text)
    helper_ready(client)        the hardware setup's root helper io.github.nfuaos.HwSetup1 is installed
    helper_info(client)         its GetInfo: {configured, derived: {country, source}, countries, ...}
    set_country(client, code)   its SetRegdomain (polkit asks the administrator password every time)

"00" is the world domain: only what every country allows (fewer channels, passive scanning on 5 GHz, lower
transmit power, no access point on many 5 GHz channels). Setting the country needs root: the installer sets it
from the region / time zone; afterwards Change… asks the hardware setup's helper (installed by its
install.py --system on a computer with Wi-Fi), which keeps it in /etc/modprobe.d/nfua-regdom.conf and applies it
with iw reg set. Without the helper Change… stays greyed and says so.

Tests point $NFUA_NETWORK_IW at a stand-in `iw` (honoured only inside a test harness).
"""
import os
import re
import shutil
import subprocess

from . import gate

WORLD = "00"
WORLD_WHY = ("Wi-Fi rules (which channels may be used and how strong the signal may be) differ by country. "
             "Until the country is known, Linux uses the world rules \"00\": only what every country allows, "
             "so some channels are missing, 5 GHz networks are found more slowly and the signal is weaker. Many "
             "adapters take the country from the router once connected.")
CHANGE_NEEDS_HELPER = ("Changing the country needs the Hardware setup helper (NFUA OS's hardware setup installs it on "
                       "computers with Wi-Fi). NFUA OS sets the country from your region and time zone at install.")
CHANGE_HOW = "Choose the country whose Wi-Fi rules apply. It needs an administrator password."
HELPER_BUS = "io.github.nfuaos.HwSetup1"
HELPER_OBJ = "/io/github/nfuaos/HwSetup1"
HELPER_IFACE = "io.github.nfuaos.HwSetup1"
HELPER_ERR = HELPER_IFACE + ".Error."
_CODE = re.compile(r"^([A-Z]{2}|00)$")


def _iw():
    if gate.in_harness():
        return os.environ.get("NFUA_NETWORK_IW") or ""      # never the real tool inside a test
    return shutil.which("iw", path="/usr/sbin:/sbin:/usr/bin:/bin") or ""


def _default_run(argv):
    env = {"PATH": "/usr/sbin:/sbin:/usr/bin:/bin", "LC_ALL": "C"}
    r = subprocess.run(argv, capture_output=True, text=True, timeout=3, env=env)
    return r.returncode, r.stdout, r.stderr


def parse(text):
    """`iw reg get` output -> (global country, dfs region, [per-phy domains])."""
    country, dfs, phys = None, "", []
    cur = None                      # None = the global block, else the phy row
    for line in (text or "").splitlines():
        s = line.strip()
        if s == "global":
            cur = None
            continue
        m = re.match(r"^(phy#\d+)(.*)$", s)
        if m:
            cur = {"phy": m.group(1), "country": None, "self_managed": "self-managed" in m.group(2)}
            phys.append(cur)
            continue
        m = re.match(r"^country ([0-9A-Z]{2}):\s*(\S*)", s)
        if m:
            if cur is None:
                country, dfs = m.group(1), m.group(2)
            else:
                cur["country"] = m.group(1)
    return country, dfs, phys


def read(run=None):
    out = {"available": False, "country": None, "world": False, "dfs": "", "phys": [], "error": ""}
    exe = _iw()
    if not exe:
        out["error"] = "the iw tool is not installed"
        return out
    try:
        rc, so, se = (run or _default_run)([exe, "reg", "get"])
    except (OSError, subprocess.SubprocessError) as e:
        out["error"] = "iw could not be run (%s)" % type(e).__name__
        return out
    if rc != 0:
        out["error"] = (se or so or "iw reg get failed").strip().splitlines()[0][:200]
        return out
    country, dfs, phys = parse(so)
    if country is None and not phys:
        out["error"] = "iw gave no regulatory domain"
        return out
    out.update(available=True, country=country, dfs=dfs, phys=phys)
    # what the adapters use: an adapter listed with its own domain (self-managed, or a driver's own hint) keeps
    # it, the others follow the global one
    used = [p["country"] for p in phys if p["country"]] or [country]
    out["world"] = any(c == WORLD for c in used if c)
    return out


def country_name(code):
    if not code:
        return "Unknown"
    if code == WORLD:
        return "World"
    try:
        from PyQt6.QtCore import QLocale
        t = QLocale.codeToTerritory(code)
        if t != QLocale.Country.AnyCountry:
            return QLocale.territoryToString(t)
    except Exception:
        pass
    return code


def summary(info):
    """One line for the Wi-Fi page and --list text."""
    if not info.get("available"):
        return "Unknown (%s)" % (info.get("error") or "not read")
    codes = [p["country"] for p in info["phys"] if p["country"]] or [info["country"]]
    codes = list(dict.fromkeys(c for c in codes if c))
    text = ", ".join("%s (%s)" % (country_name(c), c) for c in codes)
    if info["world"]:
        text += ": the world rules limit channels and signal strength"
    return text


# ------------------------------------------------------------------------------ the hardware setup's helper
def helper_ready(client):
    """True when the helper is installed (activatable) or running on the system bus; False on any error."""
    try:
        return bool(client.has_service(HELPER_BUS))
    except Exception:
        return False


def _helper_error(e):
    from gi.repository import Gio
    from .nm import NMError
    name = Gio.DBusError.get_remote_error(e) or ""
    Gio.DBusError.strip_remote_error(e)
    kind = name[len(HELPER_ERR):] if name.startswith(HELPER_ERR) else ""
    if kind in ("NotAuthorized", "Dismissed") or "AccessDenied" in name:
        return NMError("Denied", e.message)
    if kind == "Invalid":
        return NMError("Invalid", e.message)
    if kind in ("AutomationSession", "AgentSession") or kind.endswith("Session"):
        return NMError("Refused", e.message)
    if name in ("org.freedesktop.DBus.Error.ServiceUnknown", "org.freedesktop.DBus.Error.NameHasNoOwner"):
        return NMError("Failed", "the Hardware setup helper is not installed: " + e.message)
    if "NoReply" in name or "Timeout" in name:
        return NMError("Timeout", e.message)
    return NMError("Failed", e.message)


def helper_info(client):
    import json
    from gi.repository import GLib
    try:
        r = client.call_service(HELPER_BUS, HELPER_OBJ, HELPER_IFACE, "GetInfo", None, "(s)")
    except GLib.Error as e:
        raise _helper_error(e)
    return json.loads(r.unpack()[0])


def set_country(client, code):
    """Ask the helper to set the Wi-Fi country CODE (two letters, or 00 for the world rules). The helper checks
    the code against the regulatory database before polkit asks the password. Returns its result."""
    import json
    from gi.repository import GLib
    from .nm import NMError
    c = (code or "").strip().upper()
    if not _CODE.match(c):
        raise NMError("Invalid", "\"%s\" is not a two-letter country code." % (code or "")[:20])
    try:
        r = client.call_service(HELPER_BUS, HELPER_OBJ, HELPER_IFACE, "SetRegdomain", GLib.Variant("(s)", (c,)),
                                "(s)", write=True)
    except GLib.Error as e:
        raise _helper_error(e)
    res = json.loads(r.unpack()[0])
    from . import journal
    journal.log("wifi country", c, "set" if res.get("applied_now") else "kept for the next start",
                "was %s; %s" % (res.get("previous") or "not set", res.get("detail", "")))
    return res
