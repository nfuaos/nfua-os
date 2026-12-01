"""The root helper's code, run for tests: on a private bus, against a throwaway root (fixture.make_root),
with a stand-in polkit and the stand-in update-grub. Never the system bus, never the real /etc or /boot.

    python3 tests/svc_main.py --bus ADDRESS --work DIR --root ROOT [--stop-pid PID] [--idle SECONDS]

Stand-in polkit: DIR/polkit.json {"read": "yes", "system-env": "yes"|"no"|"dismissed", "boot": ..., "delay": 0.0}
(keys are the last word of the action; read on every call); every question is appended to
DIR/polkit-calls.jsonl."""

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "service"))

import gi                                       # noqa: E402
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib             # noqa: E402

import spservice as sp                          # noqa: E402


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
            f.write(json.dumps({"action": action, "interactive": interactive, "sender": sender,
                                "verdict": verdict, "t": time.time()}) + "\n")
        if c.get("delay"):
            time.sleep(float(c["delay"]))
        return verdict, "" if verdict == "yes" else ("dismissed" if verdict == "dismissed" else "not authorized")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bus", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--stop-pid", type=int, default=0)
    ap.add_argument("--idle", type=float, default=3600)
    a = ap.parse_args()
    if a.bus.startswith("unix:path=/run/") or "system_bus_socket" in a.bus:
        print("refused: that is the system bus", file=sys.stderr)
        return 2
    root = os.path.realpath(a.root)
    if root in ("/", "") or not os.path.isfile(os.path.join(root, "usr/sbin/update-grub")) \
            or os.path.realpath(os.path.join(root, "usr/sbin/update-grub")) == "/usr/sbin/update-grub":
        print("refused: not a test root", file=sys.stderr)
        return 2
    logic = sp.SysProp(sp.Paths.under(root, os.path.join(root, "usr/sbin/update-grub")))
    loop = GLib.MainLoop()
    conn = Gio.DBusConnection.new_for_address_sync(
        a.bus, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)
    svc = sp.Service(conn, logic, FakeAuthority(a.work), stop_pid=a.stop_pid or os.getppid(), idle=a.idle,
                     on_idle=loop.quit)

    def acquired(*_):
        print("READY %d" % os.getpid(), flush=True)

    def lost(*_):
        print("LOST", flush=True)
        loop.quit()
    Gio.bus_own_name_on_connection(conn, sp.BUS_NAME, Gio.BusNameOwnerFlags.NONE, acquired, lost)   # the new name only, as the real one
    GLib.timeout_add(500, svc.idle_check)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
