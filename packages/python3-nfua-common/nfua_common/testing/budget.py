"""M-68: Resident daemon idle-wakeup ceiling and X11 ghost-window helpers.

Standard library only (reads /proc/<pid>/task/*/status and queries X11 via xprop / xwininfo).
"""
import os
import re
import subprocess
import time


def thread_switches(pid):
    """Return {(tid, comm): (voluntary, nonvoluntary)} context switches for PID."""
    out = {}
    task_dir = "/proc/%d/task" % int(pid)
    try:
        tids = os.listdir(task_dir)
    except OSError:
        return out
    for tid in tids:
        try:
            with open(os.path.join(task_dir, tid, "comm"), errors="replace") as f:
                comm = f.read().strip()
            vol = nonvol = 0
            with open(os.path.join(task_dir, tid, "status"), errors="replace") as f:
                for line in f:
                    if line.startswith("voluntary_ctxt_switches:"):
                        parts = line.split()
                        if len(parts) >= 2:
                            vol = int(parts[1])
                    elif line.startswith("nonvoluntary_ctxt_switches:"):
                        parts = line.split()
                        if len(parts) >= 2:
                            nonvol = int(parts[1])
            out[(tid, comm)] = (vol, nonvol)
        except (OSError, ValueError, IndexError):
            pass
    return out


def switch_deltas(before, after):
    """Return {"total", "main", "xcb", "per_thread"} wakeup counts between two snapshots.
    Matches threads by tid so a thread renaming itself keeps its baseline."""
    before_by_tid = {k[0]: v for k, v in before.items()}
    per = {}
    total = main = xcb = 0
    for k, (v1, nv1) in after.items():
        v0, nv0 = before_by_tid.get(k[0], (v1, nv1))
        d = max(0, (v1 - v0) + (nv1 - nv0))
        per[k] = d
        total += d
        if k[1].startswith("python"):
            main += d
        elif k[1] == "QXcbEventQueue":
            xcb += d
    return {"total": total, "main": main, "xcb": xcb, "per_thread": per}


def measure_idle_wakeups(pid, duration=10.0, *, max_delta=10, sleeper=time.sleep):
    """Measure context-switch wake-ups of PID over DURATION seconds."""
    before = thread_switches(pid)
    sleeper(duration)
    after = thread_switches(pid)
    d = switch_deltas(before, after)
    d["duration"] = duration
    d["max_delta"] = max_delta
    d["ok"] = bool(before and after and d["total"] <= max_delta)
    return d


def _safe_display(display):
    """Allow only private hidden displays (:100 and up); refuse :0..:99, unix:, or remote hosts."""
    d = display if display is not None else os.environ.get("DISPLAY", "")
    m = re.fullmatch(r":(\d+)(?:\.\d+)?", d or "")
    if not m or int(m.group(1)) < 100:
        raise ValueError("refusing non-hidden display %r (must be :100+)" % d)
    return d


def x11_window_tree(display=None):
    """Parse `xwininfo -root -tree` on DISPLAY (refuses non-:100+ displays). Returns list of window dicts."""
    disp = _safe_display(display)
    env = dict(os.environ, DISPLAY=disp)
    try:
        r = subprocess.run(["xwininfo", "-root", "-tree"], capture_output=True, text=True, env=env, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []
    if r.returncode != 0:
        return []
    out = []
    pat = re.compile(r"^\s*(0x[0-9a-fA-F]+)\s+(.*?):\s+\(.*\)\s+\d+x\d+")
    for line in r.stdout.splitlines():
        m = pat.match(line)
        if m:
            out.append({"xid": m.group(1).lower(), "title": m.group(2).strip()})
    return out


def window_pid(xid, display=None):
    """Return _NET_WM_PID for XID on DISPLAY, or None."""
    disp = _safe_display(display)
    if not re.fullmatch(r"0x[0-9a-fA-F]+", str(xid)):
        return None
    env = dict(os.environ, DISPLAY=disp)
    try:
        r = subprocess.run(["xprop", "-id", str(xid), "_NET_WM_PID"], capture_output=True, text=True, env=env, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    m = re.search(r"=\s*(\d+)", r.stdout)
    return int(m.group(1)) if m else None


def find_ghost_windows(pid, display=None):
    """Return X11 client window dicts on DISPLAY whose _NET_WM_PID matches PID."""
    pid = int(pid)
    ghosts = []
    for win in x11_window_tree(display):
        if window_pid(win["xid"], display) == pid:
            ghosts.append(win)
    return ghosts
