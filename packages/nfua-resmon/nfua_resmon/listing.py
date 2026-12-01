"""`nfua-resmon --list --json [--tab TAB] [--interval S] [--filter PID,...]`: one snapshot per tab
without a window (read only; also from an automation session)."""
import json
import time

from . import TABS, details, firewall
from .sampler import Sampler

WANT = {"overview": ("procs", "io", "net", "freq"), "cpu": ("procs", "freq"), "memory": ("procs",),
        "disk": ("procs", "io", "files"), "network": ("procs", "net", "listen")}


def _r(v, n=1):
    return round(v, n) if isinstance(v, float) else v


def _clean(rows):
    return [{k: _r(v) for k, v in r.items() if k not in ("inode",)} for r in rows]


def cpu_part(s, procs):
    return {"usage": _r(s.cpu_total), "kernel": _r(s.cpu_kernel), "cores": [_r(c) for c in s.cpu_cores],
            "max_frequency": _r(s.freq_pct) if s.freq else None,
            "processes": [p.row() for p in procs]}


def memory_part(s, procs):
    return {"physical": s.mem, "hard_faults_per_s": _r(s.hard_faults),
            "processes": [{k: p.row()[k] for k in ("pid", "image", "hard_faults", "commit", "working_set",
                                                    "shareable", "private")} for p in procs]}


def disk_part(s, procs):
    act = [p for p in procs if p.rd + p.wr > 0]
    return {"processes": [{"pid": p.pid, "image": p.image, "read_bps": _r(p.rd), "write_bps": _r(p.wr),
                           "total_bps": _r(p.rd + p.wr)} for p in act],
            "denied": sum(1 for p in procs if p.io_ok is False),
            "files": _clean(s.file_activity),
            "files_note": "From file positions of readable processes; positioned and mapped I/O and "
                          "other users' processes are not seen without root.",
            "storage": [dict(d, **{k: _r(v) for k, v in s.disks.get(d["disk"], {}).items()})
                        for d in s.storage()],
            "disks": {n: {k: _r(v, 2) for k, v in d.items()} for n, d in s.disks.items()}}


def network_part(s, procs, fw=None):
    act = [p for p in procs if p.net_s + p.net_r > 0]
    listen = _clean(s.listen)
    if fw is not None:
        for r in listen:
            r["firewall"] = firewall.status_of(fw, r["port"], r["protocol"])
    return {"processes": [{"pid": p.pid, "image": p.image, "send_bps": _r(p.net_s),
                           "receive_bps": _r(p.net_r), "total_bps": _r(p.net_s + p.net_r)} for p in act],
            "activity": _clean(s.net_activity), "tcp": _clean(s.conns), "listening": listen,
            "adapters": {n: {k: _r(v, 2) for k, v in d.items()} for n, d in s.adapters.items()}}


def snapshot(tabs=TABS, interval=1.0, filter_pids=None, sampler=None, fw=None):
    s = sampler or Sampler()
    want = set()
    for t in tabs:
        want |= set(WANT[t])
    if "network" in tabs and "listen" not in want:
        want.add("listen")
    s.tick(want)
    time.sleep(interval)
    s.tick(want)
    procs = sorted(s.live(), key=lambda p: (-p.cpu, p.pid))
    if filter_pids:
        shown = [p for p in procs if p.pid in filter_pids]
    else:
        shown = procs
    out = {"app": "nfua-resmon", "interval": interval, "time": time.time(), "processes": len(procs),
           "filter": sorted(filter_pids) if filter_pids else None}
    if "overview" in tabs:
        out["overview"] = {"cpu": {"usage": _r(s.cpu_total), "max_frequency": _r(s.freq_pct) if s.freq else None,
                                   "processes": [p.row() for p in shown]},
                           "disk": {"read_bps": _r(s.disk_total[0]), "write_bps": _r(s.disk_total[1]),
                                    "highest_active_time": _r(s.disk_busiest)},
                           "network": {"send_bps": _r(s.net_total[0]), "receive_bps": _r(s.net_total[1])},
                           "memory": {"hard_faults_per_s": _r(s.hard_faults), "used_pct": _r(s.mem["used_pct"])}}
    if "cpu" in tabs:
        c = cpu_part(s, shown)
        c["services"] = _clean(details.services(shown))
        if filter_pids:
            hs, ms = [], []
            for p in shown:
                hs += details.handles(p.pid, p.image)[0]
                ms += details.modules(p.pid, p.image)[0]
            c["handles"], c["modules"] = hs, ms
        out["cpu"] = c
    if "memory" in tabs:
        out["memory"] = memory_part(s, shown)
    if "disk" in tabs:
        out["disk"] = disk_part(s, shown)
    if "network" in tabs:
        if fw is None:
            fw = firewall.read()
        out["network"] = network_part(s, shown, fw)
        if filter_pids:
            keep = set(filter_pids)
            for k in ("tcp", "listening", "activity"):
                out["network"][k] = [r for r in out["network"][k] if r.get("pid") in keep]
    out["cost_ms"] = {k: round(v, 2) for k, v in s.costs.items()}
    return out


def dumps(obj):
    return json.dumps(obj, indent=1, sort_keys=False, default=str)
