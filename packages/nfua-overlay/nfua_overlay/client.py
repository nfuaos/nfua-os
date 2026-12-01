"""Talking to the capture daemon (started on demand), from the command line, the panel and hotkeys."""
import json
import os
import subprocess
import sys
import time

from nfua_common import instance, paths

from . import APP, SHORT, gate

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SOCK = instance.socket_path(APP)


def start_daemon():
    log = os.path.join(paths.state_dir(SHORT, create=True), "daemon.log")
    try:
        if os.path.getsize(log) > 1_000_000:
            os.replace(log, log + ".old")
    except OSError:
        pass
    with open(log, "ab") as err:
        subprocess.Popen([sys.executable, os.path.join(HERE, "run.py"), "--daemon"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=err, start_new_session=True, close_fds=True)
    end = time.monotonic() + 10
    while time.monotonic() < end:
        r = instance.ask(SOCK, "PING", timeout=1)
        if r is not None and r != "":
            return True
        time.sleep(0.05)
    return False


def send(line, start=True, timeout=10):
    """(0, result dict) | (1, {'why': text}). Refused at once in an agent session."""
    why = gate.gate()
    if why:
        return 1, {"done": False, "why": why}
    r = instance.ask(SOCK, line, timeout=timeout)
    if r and r.startswith("ERR the overlay is stopping") and start:
        end = time.monotonic() + 40                     # a daemon finishing its last recording: wait, then a new one
        while time.monotonic() < end and instance.ask(SOCK, "PING", timeout=1) is not None:
            time.sleep(0.2)
        r = instance.ask(SOCK, line, timeout=timeout)
    if r is None and start:
        if not start_daemon():
            return 1, {"done": False, "why": "the capture daemon did not start"}
        r = instance.ask(SOCK, line, timeout=timeout)
    if r is None:
        return 1, {"done": False, "why": "the overlay is not running"}
    if r == "":
        return 1, {"done": False, "why": "the capture daemon does not answer"}
    if r.startswith("OK"):
        body = r[3:].strip()
        try:
            return 0, json.loads(body) if body else {"done": True}
        except ValueError:
            return 0, {"done": True, "text": body}
    return 1, {"done": False, "why": r[4:] if r.startswith("ERR ") else r}


def status():
    r = instance.ask(SOCK, "STATUS", timeout=2)
    try:
        return json.loads(r) if r else {}
    except ValueError:
        return {}
