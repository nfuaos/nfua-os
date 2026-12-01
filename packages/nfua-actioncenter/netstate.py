"""The network state for the Network tile, read and judged exactly like the taskbar's network icon
(nfua-taskbar net.py, the same nmcli query and rules; copied, not imported: apps never import
each other's code).  No Qt.

    READ            the shell command (four nmcli reads separated by "---")
    parse(text)     -> {"ok", "connectivity", "wifi_hw", "wifi_on", "devices": [...], "aps": [...]}
    icon(st)        -> "wired" | "wired-warn" | "wifi-N" | "wifi-N-warn" | "airplane" | "disconnected"
                       (N = 1..4 bars; the names of the user's Tray-Net set, icons/net/<name>.svg)
    label(st)       -> the tile's text: the connection's name, "Airplane mode" or "Not connected"
"""

READ = ("nmcli -t -f STATE,CONNECTIVITY,WIFI-HW,WIFI general status; echo ---; "
        "nmcli -t -f DEVICE,TYPE,STATE,CONNECTION,DBUS-PATH device status; echo ---; "
        "nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY,DEVICE,DBUS-PATH device wifi list --rescan no; echo ---; "
        "nmcli -t -f NAME,TYPE connection show")

NAMES = ["wired", "wired-warn", "disconnected", "airplane"] + [
    "wifi-%d%s" % (n, k) for n in range(5) for k in ("", "-warn", "-lock")]


def split(line):
    """One line of `nmcli -t`: fields separated by ':' with '\\:' and '\\\\' escapes."""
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


def bars(signal):
    """Wi-Fi strength 0-100 -> 1-4 bars."""
    return 4 if signal >= 75 else 3 if signal >= 50 else 2 if signal >= 25 else 1


def parse(text):
    st = {"ok": False, "connectivity": "unknown", "wifi_hw": False, "wifi_on": False, "devices": [], "aps": []}
    parts = [p.strip("\n").split("\n") for p in (text or "").split("---\n")]
    if len(parts) < 4 or not parts[0] or len(split(parts[0][0])) < 4:
        return st
    g = split(parts[0][0])
    st["ok"] = True
    st["connectivity"] = g[1] or "unknown"
    st["wifi_on"] = g[3] == "enabled"
    for ln in parts[1]:
        f = split(ln)
        if len(f) >= 5 and f[1] in ("ethernet", "wifi"):
            st["devices"].append({"iface": f[0], "type": f[1], "state": f[2], "connection": f[3]})
    st["wifi_hw"] = any(d["type"] == "wifi" for d in st["devices"])
    for ln in parts[2]:
        f = split(ln)
        if len(f) < 6 or not f[1]:
            continue
        try:
            signal = max(0, min(100, int(f[2])))
        except ValueError:
            signal = 0
        st["aps"].append({"ssid": f[1][:64], "signal": signal, "secure": f[3] not in ("", "--"), "active": f[0] == "*"})
    return st


def active(st):
    return [d for d in st["devices"] if d["state"].startswith("connected")]


def internet(st):
    return st["connectivity"] in ("full", "unknown")      # unknown = NetworkManager does not check


def airplane(st):
    return st["wifi_hw"] and not st["wifi_on"]


def icon(st):
    act = active(st)
    if any(d["type"] == "ethernet" for d in act):
        return "wired" if internet(st) else "wired-warn"
    if act:
        ap = next((a for a in st["aps"] if a["active"]), None)
        return "wifi-%d%s" % (bars(ap["signal"]) if ap else 4, "" if internet(st) else "-warn")
    if airplane(st):
        return "airplane"
    return "disconnected"


def label(st):
    act = active(st)
    eth = [d for d in act if d["type"] == "ethernet"]
    if eth or act:
        return (eth or act)[0]["connection"] or "Connected"
    return "Airplane mode" if airplane(st) else "Not connected"
