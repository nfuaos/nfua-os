"""VPN import through NetworkManager's own importers (libnm), the same code `nmcli connection import` runs:
WireGuard files through nm_conn_wireguard_import, OpenVPN and every other installed VPN plugin through the
plugin's import (nm_vpn_plugin_info_list_load / load_editor_plugin / nm_vpn_editor_plugin_import).

libnm is reached with ctypes (the GObject bindings of libnm are not needed) in a SHORT CHILD PROCESS: a plugin
that crashes cannot take the window with it, and nothing of the plugin stays loaded. The child only reads the
file (an OpenVPN file with inline certificates gets them written under ~/.cert/nm-openvpn, as NetworkManager's
importer does; a --plan run gives the child a throwaway HOME). Nothing is sent to NetworkManager here: the window
adds the profile afterwards (actions.vpn_add), past the gate.

    kinds()                       [(name, service, label)] of the installed importers ("wireguard" first)
    guess(path)                   the kind a file most likely is ("wireguard", "openvpn", or "")
    r = read(path, kind, home=None)   {"ok": True, "profile": nm.Profile} or {"ok": False, "error": text}
    summary(profile)              {"id", "kind", "server", "auth", "needs_password", "full_tunnel", ...}

    python3 vpnimport.py KIND FILE     (the child: prints one JSON line {"ok", "text" | "error"})
"""
import json
import os
import subprocess
import sys

VPN_DIRS = ("/usr/lib/NetworkManager/VPN", "/etc/NetworkManager/VPN")
LABELS = {"openvpn": "OpenVPN", "wireguard": "WireGuard", "openconnect": "Cisco-compatible (OpenConnect)",
          "pptp": "PPTP (outdated)", "vpnc": "Cisco-compatible (vpnc)", "l2tp": "L2TP", "strongswan": "IPsec (strongSwan)",
          "libreswan": "IPsec (Libreswan)", "fortisslvpn": "Fortinet SSL VPN", "sstp": "SSTP"}


def kinds():
    out = [("wireguard", "", LABELS["wireguard"])]
    seen = set()
    for d in VPN_DIRS:
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            if not n.endswith(".name"):
                continue
            name = service = ""
            try:
                with open(os.path.join(d, n)) as f:
                    for line in f:
                        if line.startswith("name="):
                            name = line.split("=", 1)[1].strip()
                        elif line.startswith("service="):
                            service = line.split("=", 1)[1].strip()
            except OSError:
                continue
            if name and name not in seen:
                seen.add(name)
                out.append((name, service, LABELS.get(name, name)))
    return out


def guess_text(text):
    head = (text or "")[:65536]
    if "[Interface]" in head and "PrivateKey" in head:
        return "wireguard"
    if any(w in head for w in ("\nremote ", "\nclient", "<ca>", "\ndev tun")) or head.lstrip().startswith(("client", "remote ")):
        return "openvpn"
    return ""


def guess(path):
    low = path.lower()
    if low.endswith(".ovpn"):
        return "openvpn"
    try:
        with open(path, "r", errors="replace") as f:
            head = f.read(65536)
    except OSError:
        return ""
    return guess_text(head)


def read_text(text, kind, home=None, timeout=20):
    """Import pasted config TEXT through the same libnm child importer using a private temp file."""
    import tempfile
    body = (text or "").strip()
    if not body:
        return {"ok": False, "error": "Paste a WireGuard or OpenVPN configuration first."}
    ext = ".conf" if kind == "wireguard" else ".ovpn" if kind == "openvpn" else ".conf"
    with tempfile.TemporaryDirectory(prefix="nfua-vpn-paste-") as d:
        tmp = os.path.join(d, "pasted" + ext)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(body + "\n")
        res = read(tmp, kind, home=home, timeout=timeout)
    if res.get("ok"):
        p = res["profile"]
        if p.id == "pasted" or not p.id:
            sm = summary(p)
            host = (sm.get("server") or "").split(",")[0].strip().rsplit(":", 1)[0].strip("[]")
            fallback_id = host or LABELS.get(kind, "VPN")
            from .nm import Profile
            res["profile"] = Profile(p.path, p.changed({"connection": {"id": fallback_id}}))
    return res


def read(path, kind, home=None, timeout=20):
    """Run the child; a Profile from what libnm's importer made, or the importer's own error text."""
    from .nm import parse_profile_text
    if not os.path.isfile(path):
        return {"ok": False, "error": "The file %s was not found." % path}
    env = dict(os.environ)
    if home:                                    # every per-user folder of the child in HOME (the plugin follows XDG)
        env["HOME"] = home
        for var, sub in (("XDG_DATA_HOME", ".local/share"), ("XDG_CONFIG_HOME", ".config"), ("XDG_CACHE_HOME", ".cache"),
                         ("XDG_STATE_HOME", ".local/state")):
            env[var] = os.path.join(home, sub)
    env.pop("PYTHONSTARTUP", None)
    try:
        r = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), kind, os.path.abspath(path)],
                           capture_output=True, text=True, env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "The importer did not finish in %d seconds." % timeout}
    line = (r.stdout.strip().splitlines() or [""])[-1]
    try:
        res = json.loads(line)
    except ValueError:
        return {"ok": False, "error": "The importer stopped (exit %d)%s" % (
            r.returncode, (": " + r.stderr.strip().splitlines()[-1]) if r.stderr.strip() else ".")}
    if not res.get("ok"):
        return res
    try:
        return {"ok": True, "profile": normalize(parse_profile_text(res["text"]), path)}
    except Exception as e:
        return {"ok": False, "error": "The importer's answer could not be read: %s" % e}


def normalize(p, path=None):
    """What `nmcli connection import` adds after the importer: connection.type, a uuid, an id; and never start
    on its own (a new VPN connects when the user says so)."""
    import uuid as _u
    from .nm import Profile
    ch = {"connection": {}}
    if not p.type:
        ch["connection"]["type"] = "wireguard" if p.has("wireguard") else "vpn"
    if not p.uuid:
        ch["connection"]["uuid"] = str(_u.uuid4())
    if not p.id and path:
        ch["connection"]["id"] = os.path.splitext(os.path.basename(path))[0]
    ch["connection"]["autoconnect"] = False
    return Profile(p.path, p.changed(ch))


def endpoints(p):
    """[(host, port, proto)] / normalized endpoint strings from a WireGuard or VPN profile."""
    out = []
    if p.type == "wireguard":
        for x in (p.get("wireguard", "peers", []) or []):
            ep = str(x.get("endpoint", "") or "").strip()
            if ep:
                out.append(ep if "/" in ep else (ep + "/udp"))
    elif p.type == "vpn":
        data = p.get("vpn", "data", {}) or {}
        raw = data.get("remote") or data.get("gateway") or data.get("host") or ""
        dflt_port = str(data.get("port") or "").strip()
        proto = "tcp" if str(data.get("proto-tcp", "")).lower() == "yes" else "udp"
        for part in str(raw).replace(",", " ").split():
            item = part.strip()
            if not item:
                continue
            if "/" in item:
                out.append(item)
            elif ":" in item and not item.startswith("["):
                h, _, prt = item.rpartition(":")
                out.append("%s:%s/%s" % (h, prt, proto))
            elif dflt_port:
                out.append("%s:%s/%s" % (item, dflt_port, proto))
            else:
                out.append("%s/%s" % (item, proto))
    return out


def summary(p):
    """What the import dialog shows (never a secret)."""
    udata = p.get("user", "data", {}) or {}
    dns_leak = bool(int(p.get("ipv4", "dns-priority", 0) or 0) < 0
                    or "~." in (p.get("ipv4", "dns-search", []) or [])
                    or int(p.get("ipv6", "dns-priority", 0) or 0) < 0
                    or "~." in (p.get("ipv6", "dns-search", []) or []))
    s = {"id": p.id, "type": p.type, "kind": "", "server": "", "auth": "", "needs_password": False,
         "password_flags": None, "username": "", "full_tunnel": False,
         "interface": p.get("connection", "interface-name", ""),
         "dns_leak": dns_leak, "allow_lan": str(udata.get("nfua.allow-lan", "1")) != "0",
         "endpoints": endpoints(p)}
    if p.type == "wireguard":
        s["kind"] = "wireguard"
        peers = p.get("wireguard", "peers", []) or []
        s["server"] = ", ".join(str(x.get("endpoint", "")) for x in peers if x.get("endpoint"))
        s["auth"] = "key pair (in the file)"
        allowed = [a for x in peers for a in (x.get("allowed-ips") or [])]
        s["full_tunnel"] = any(a in ("0.0.0.0/0", "::/0") for a in allowed)
    elif p.type == "vpn":
        data = p.get("vpn", "data", {}) or {}
        svc = p.get("vpn", "service-type", "") or ""
        s["kind"] = svc.rsplit(".", 1)[-1]
        s["server"] = data.get("remote") or data.get("gateway") or data.get("host") or ""
        ct = data.get("connection-type", "")
        s["auth"] = {"tls": "certificates", "password": "user name and password",
                     "password-tls": "certificates, user name and password", "static-key": "static key"}.get(ct, ct)
        flags = data.get("password-flags")
        s["password_flags"] = int(flags) if str(flags or "").isdigit() else None
        s["needs_password"] = ct in ("password", "password-tls") or (s["password_flags"] is not None and s["password_flags"] != 4)
        s["username"] = data.get("username", "") or p.get("vpn", "user-name", "") or ""
        s["full_tunnel"] = not p.get("ipv4", "never-default", False)
    return s


# --------------------------------------------------------------------------- the child (libnm through ctypes)
def _child(kind, path):
    import ctypes

    class GError(ctypes.Structure):
        _fields_ = [("domain", ctypes.c_uint32), ("code", ctypes.c_int), ("message", ctypes.c_char_p)]

    nm = ctypes.CDLL("libnm.so.0")
    glib = ctypes.CDLL("libglib-2.0.so.0")
    gobj = ctypes.CDLL("libgobject-2.0.so.0")
    P = ctypes.c_void_p
    err = ctypes.POINTER(GError)()

    def fail(prefix):
        msg = err.contents.message.decode("utf-8", "replace") if err else "unknown error"
        print(json.dumps({"ok": False, "error": "%s: %s" % (prefix, msg)}))
        return 1

    if kind == "wireguard":
        f = nm.nm_conn_wireguard_import
        f.restype, f.argtypes = P, [ctypes.c_char_p, ctypes.POINTER(ctypes.POINTER(GError))]
        conn = f(path.encode(), ctypes.byref(err))
        if not conn:
            return fail("Not a WireGuard file NetworkManager can import")
    else:
        nm.nm_vpn_plugin_info_list_load.restype = P
        nm.nm_vpn_plugin_info_get_name.restype = ctypes.c_char_p
        nm.nm_vpn_plugin_info_get_name.argtypes = [P]
        nm.nm_vpn_plugin_info_load_editor_plugin.restype = P
        nm.nm_vpn_plugin_info_load_editor_plugin.argtypes = [P, ctypes.POINTER(ctypes.POINTER(GError))]
        nm.nm_vpn_editor_plugin_import.restype = P
        nm.nm_vpn_editor_plugin_import.argtypes = [P, ctypes.c_char_p, ctypes.POINTER(ctypes.POINTER(GError))]

        class GSList(ctypes.Structure):
            pass
        GSList._fields_ = [("data", P), ("next", ctypes.POINTER(GSList))]
        lst = ctypes.cast(nm.nm_vpn_plugin_info_list_load(), ctypes.POINTER(GSList))
        info = None
        while lst:
            n = nm.nm_vpn_plugin_info_get_name(lst.contents.data)
            if n and n.decode() == kind:
                info = lst.contents.data
                break
            lst = lst.contents.next
        if info is None:
            print(json.dumps({"ok": False, "error": "No %s importer is installed (its NetworkManager plugin is missing)."
                              % LABELS.get(kind, kind)}))
            return 1
        plugin = nm.nm_vpn_plugin_info_load_editor_plugin(info, ctypes.byref(err))
        if not plugin:
            return fail("The %s plugin could not be loaded" % LABELS.get(kind, kind))
        conn = nm.nm_vpn_editor_plugin_import(plugin, path.encode(), ctypes.byref(err))
        if not conn:
            return fail("The %s importer did not accept the file" % LABELS.get(kind, kind))
    nm.nm_connection_to_dbus.restype = P
    nm.nm_connection_to_dbus.argtypes = [P, ctypes.c_int]
    var = nm.nm_connection_to_dbus(conn, 0)               # NM_CONNECTION_SERIALIZE_ALL: the secrets of the file too
    glib.g_variant_print.restype = P
    glib.g_variant_print.argtypes = [P, ctypes.c_int]
    txt = glib.g_variant_print(var, 1)
    text = ctypes.cast(txt, ctypes.c_char_p).value.decode("utf-8")
    glib.g_free.argtypes = [P]
    glib.g_free(txt)
    glib.g_variant_unref.argtypes = [P]
    glib.g_variant_unref(var)
    gobj.g_object_unref.argtypes = [P]
    gobj.g_object_unref(conn)
    print(json.dumps({"ok": True, "text": text}))
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.stderr.write("usage: vpnimport.py KIND FILE\n")
        sys.exit(2)
    sys.exit(_child(sys.argv[1], sys.argv[2]))
