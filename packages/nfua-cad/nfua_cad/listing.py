"""`nfua-cad --list --json`: the client windows now, with their process and whether they answer
_NET_WM_PING, plus live withdrawn / unmapped games found in /proc. One own X connection, read-only
(a ping is harmless), no Qt."""
import os
import time

from nfua_cad import cadx, hang, procs


def snapshot(ping_ms=400, x=None, display=None):
    x = x if x is not None else cadx.X()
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
    mapped_pids = set()
    for w in reversed(clients):                       # top first
        pid, sure = x.pid(w)
        owner, claimed = pid, x.claimed_pid(w)
        if claimed and claimed != pid:
            pid, owner = procs.resolve(pid if sure else 0, claimed)
        title, name, klass = x.text(w)
        d = procs.describe(pid) if pid else {"comm": "", "state": ""}
        root, group = procs.game_group(pid) if pid else (None, [])
        info = x.info(w) or {}
        is_cons = hang.considered(info, pid, w == active)
        if is_cons:
            if pid:
                mapped_pids.add(pid)
            if owner:
                mapped_pids.add(owner)
        out.append({"window": w, "title": title, "class": klass, "instance": name, "pid": pid, "pid_from_xres": sure,
                    "x_owner": owner, "claimed_pid": claimed, "exe_name": procs.exe_name(pid) if pid else "",
                    "appid": procs.appid_of(pid) if pid else "",
                    "type": info.get("type"), "wm_state": info.get("state"), "viewable": info.get("viewable"),
                    "considered": is_cons,
                    "comm": d["comm"], "state": d["state"], "pings": w in pinged, "answered": w in answered,
                    "hung": w in pinged and w not in answered, "active": w == active,
                    "protection": procs.protection(pid) if pid else None,
                    "game_group": group if (len(group) > 1 or root is not None) else [], "geometry": x.geometry(w)})
    disp = os.environ.get("DISPLAY", "") if display is None else display
    hidden = [
        {"window": 0, "title": g["title"], "app": g["app"], "pid": g["pid"], "pid_start": g["pid_start"],
         "exe_name": g["exe_name"], "comm": g["comm"], "state": g["state"], "appid": g["appid"],
         "window_hidden": True, "label": "Window hidden", "protection": g["protection"],
         "group_root": g["root"], "game_group": g["members"], "hint": g["hint"]}
        for g in procs.hidden_games(mapped_pids=mapped_pids, display=disp)
    ]
    return {"ping_ms": ping_ms, "note": "hung = no answer within ping_ms in this one round; the page lists a "
                                        "window as Not responding after not_responding_s without an answer (or with most pings missed); "
                                        "hidden_games = live game processes with no mapped window",
            "xres": x.xres, "xi2": x.xi2, "windows": out, "hidden_games": hidden,
            "protected_list": procs.protected_file()}
