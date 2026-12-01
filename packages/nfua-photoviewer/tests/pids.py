"""NOT A TEST: helper of stress_process / hidden_bench / xfce_check (imported, never run alone).
Find this test's own viewer processes by pid (never by name: `pkill -f` reaches every display).

A process counts when its /proc/<pid>/environ holds exactly this socket (NFUA_PHOTOVIEWER_SERVER=...)
and the test's private DISPLAY, and it is ours."""
import os
import signal
import time


def mine(server, display):
    out = []
    for p in os.listdir("/proc"):
        if not p.isdigit() or int(p) == os.getpid():
            continue
        try:
            if os.stat(f"/proc/{p}").st_uid != os.getuid():
                continue
            with open(f"/proc/{p}/environ", "rb") as f:
                env = f.read().split(b"\0")
        except OSError:
            continue
        if f"NFUA_PHOTOVIEWER_SERVER={server}".encode() in env and f"DISPLAY={display}".encode() in env \
                and display not in (":0", ":0.0", ""):
            out.append(int(p))
    return out


def kill_mine(server, display, wait=3.0):
    """TERM, then KILL what is left; returns the pids that were found."""
    found = mine(server, display)
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for p in found:
            try:
                os.kill(p, sig)
            except OSError:
                pass
        end = time.time() + wait
        while time.time() < end and any(os.path.exists(f"/proc/{p}") for p in found):
            time.sleep(0.05)
    return found
