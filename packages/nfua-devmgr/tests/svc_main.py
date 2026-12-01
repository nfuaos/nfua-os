"""The root helper's code, run for tests: on a private bus, on the fake machine, with a stand-in
kernel and a stand-in polkit. Never the system bus, never the real /sys.

    python3 tests/svc_main.py --bus ADDRESS --root FAKEROOT [--stop-pid PID] [--idle SECONDS]

Stand-in polkit: ROOT/polkit.json {"read": "yes", "change": "yes"|"no"|"dismissed", "delay": 0.0}
(read on every call); every question is appended to ROOT/polkit-calls.jsonl."""

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "service"))
import wire                                       # noqa: E402,F401  (finds the library)

import gi                                       # noqa: E402
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib             # noqa: E402

import devservice as ds                         # noqa: E402
import fakekernel                               # noqa: E402


class FakeAuthority:
    def __init__(self, root):
        self.cfg = os.path.join(root, "polkit.json")
        self.log = os.path.join(root, "polkit-calls.jsonl")

    def check(self, sender, action, interactive):
        try:
            with open(self.cfg) as f:
                c = json.load(f)
        except (OSError, ValueError):
            c = {}
        verdict = c.get(action.rsplit(".", 1)[-1], "yes")
        with open(self.log, "a") as f:
            f.write(json.dumps({"action": action, "interactive": interactive, "sender": sender,
                                "verdict": verdict, "t": time.time()}) + "\n")
        if c.get("delay"):
            time.sleep(float(c["delay"]))
        return verdict, "" if verdict == "yes" else ("dismissed" if verdict == "dismissed" else "not authorized")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bus", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--stop-pid", type=int, default=0)
    ap.add_argument("--idle", type=float, default=3600)
    a = ap.parse_args()
    if a.bus.startswith("unix:path=/run/") or "system_bus_socket" in a.bus:
        print("refused: that is the system bus", file=sys.stderr)
        return 2
    if os.path.realpath(a.root) == "/":
        print("refused: the real machine", file=sys.stderr)
        return 2
    paths = ds.Paths(a.root)
    dev = ds.Devices(paths, kernel=fakekernel.FakeKernel(a.root),
                     unmounter=fakekernel.FakeUnmounter(a.root), helper="/stand-in/nfua-devmgr-helper")
    loop = GLib.MainLoop()
    conn = Gio.DBusConnection.new_for_address_sync(
        a.bus, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)
    svc = ds.Service(conn, dev, FakeAuthority(a.root), stop_pid=a.stop_pid or os.getppid(), idle=a.idle,
                     on_idle=loop.quit)

    def acquired():
        print("READY %d" % os.getpid(), flush=True)

    def lost():
        print("LOST", flush=True)
        loop.quit()
    ds.own_names(conn, lost, acquired)
    GLib.timeout_add(300, svc.idle_check)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
