"""`nfua-cad --list --json`: the client windows now, with their process and whether they answer
_NET_WM_PING. One own X connection, read-only (a ping is harmless), no Qt."""
import time

from nfua_cad import cadx, hang, procs


def snapshot(ping_ms=400):
    x = cadx.X()
    x.select(True)                       # pongs come to the root (SubstructureNotify)
    clients = x.clients()
    token = hang.next_token()
    pinged = {w for w in clients if x.ping(w, token)}
    x.sync()
    answered = set()
    end = time.monotonic() + ping_ms / 1000.0
    while time.monotonic() < end and not pinged <= answered:
        k, out = x.next(max(1, int((end - time.monotonic()) * 1000)))
        if k == cadx.EV_PONG and out[1] == token:
            answered.add(out[0])
    x.select(False)
    active = x.active()
    out = []
    for w in reversed(clients):                       # top first
        pid, sure = x.pid(w)
        owner, claimed = pid, x.claimed_pid(w)
        if claimed and claimed != pid:
            pid, owner = procs.resolve(pid if sure else 0, claimed)
        title, name, klass = x.text(w)
        d = procs.describe(pid) if pid else {"comm": "", "state": ""}
        root, group = procs.game_group(pid) if pid else (None, [])
        info = x.info(w) or {}
        out.append({"window": w, "title": title, "class": klass, "instance": name, "pid": pid, "pid_from_xres": sure,
                    "x_owner": owner, "claimed_pid": claimed, "exe_name": procs.exe_name(pid) if pid else "",
                    "type": info.get("type"), "wm_state": info.get("state"), "viewable": info.get("viewable"),
                    "considered": hang.considered(info, pid, w == active),
                    "comm": d["comm"], "state": d["state"], "pings": w in pinged, "answered": w in answered,
                    "hung": w in pinged and w not in answered, "active": w == active,
                    "protection": procs.protection(pid) if pid else None,
                    "game_group": group if len(group) > 1 else [], "geometry": x.geometry(w)})
    return {"ping_ms": ping_ms, "note": "hung = no answer within ping_ms in this one round; the page lists a "
                                        "window as Not responding after not_responding_s without an answer (or with most pings missed)", "xres": x.xres, "xi2": x.xi2, "windows": out,
            "protected_list": procs.protected_file()}
