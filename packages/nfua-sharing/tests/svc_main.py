"""The root service's code, run for tests as this user: on a private bus, with a fake root (the
stand-in programs in WORK/root/bin) and a stand-in polkit. Never the system bus.

    python3 tests/svc_main.py --bus ADDRESS --work DIR [--stop-pid PID] [--idle SECONDS]

Stand-in polkit: DIR/polkit.json {"read": "yes", "change": "yes"|"no"|"dismissed", "password": ..., "delay": 0}
(read on every call); every question is appended to DIR/polkit-calls.jsonl."""

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "service"))

import gi                                       # noqa: E402
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib             # noqa: E402

import sharingservice as ss                     # noqa: E402


class FakeAuthority:
    def __init__(self, work):
        self.cfg = os.path.join(work, "polkit.json")
        self.log = os.path.join(work, "polkit-calls.jsonl")

    def check(self, sender, action, interactive):
        try:
            with open(self.cfg) as f:
                c = json.load(f)
        except (OSError, ValueError):
            c = {}
        word = action.rsplit(".", 1)[-1]
        verdict = c.get(word, "yes")
        with open(self.log, "a") as f:
            f.write(json.dumps({"action": action, "interactive": interactive, "verdict": verdict,
                                "t": time.time()}) + "\n")
        if c.get("delay"):
            time.sleep(float(c["delay"]))
        return verdict, "" if verdict == "yes" else ("dismissed" if verdict == "dismissed" else "not authorized")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bus", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--stop-pid", type=int, default=0)
    ap.add_argument("--idle", type=float, default=3600)
    a = ap.parse_args()
    if "system_bus_socket" in a.bus or a.bus.startswith("unix:path=/run/dbus"):
        print("refused: that is the system bus", file=sys.stderr)
        return 2
    paths = ss.Paths(os.path.join(a.work, "root"))
    sh = ss.Sharing(paths)
    loop = GLib.MainLoop()
    conn = Gio.DBusConnection.new_for_address_sync(
        a.bus, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)
    svc = ss.Service(conn, sh, FakeAuthority(a.work), stop_pid=a.stop_pid or os.getpid(), idle=a.idle,
                     on_idle=loop.quit)
    ss.own_names(conn, lambda *_: loop.quit())       # the service's own name request, as the real one
    GLib.timeout_add(500, svc.idle_check)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
