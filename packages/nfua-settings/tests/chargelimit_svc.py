"""The charge-limit root helper's code, run for tests: on a private bus, on a fake root, with a stand-in polkit.
Never the system bus, never the real /.

    python3 tests/chargelimit_svc.py --bus ADDRESS --root FAKEROOT [--stop-pid PID] [--idle SECONDS]

Stand-in polkit: ROOT/polkit.json {"set-limit": "yes"|"no"|"dismissed", "wait": seconds before the answer}; each
question goes to ROOT/polkit-calls.jsonl. A slow fake sysfs: ROOT/slow-writes (seconds per write, see slow_writes)."""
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

import chargelimit_helper as gh                         # noqa: E402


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
        time.sleep(float(c.get("wait", 0)))             # a password prompt the user takes a while to answer
        with open(self.log, "a") as f:
            f.write(json.dumps({"action": action, "interactive": interactive, "verdict": verdict, "t": time.time()}) + "\n")
        return verdict, "" if verdict == "yes" else ("dismissed" if verdict == "dismissed" else "not authorized")


def slow_writes(root):
    """A slow fake sysfs: while ROOT/slow-writes holds a number of seconds, every write of the helper is logged to
    ROOT/writes.log as "begin <file> <value>" / "end <file> <value>" around a pause of that length."""
    real = gh._put
    flag, log = os.path.join(root, "slow-writes"), os.path.join(root, "writes.log")

    def put(path, value):
        try:
            with open(flag) as f:
                delay = float(f.read())
        except (OSError, ValueError):
            return real(path, value)
        name = os.path.relpath(path, root)
        with open(log, "a") as f:
            f.write("begin %s %d\n" % (name, value))
        time.sleep(delay)
        try:
            return real(path, value)
        finally:
            with open(log, "a") as f:
                f.write("end %s %d\n" % (name, value))
    gh._put = put


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bus", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--stop-pid", type=int, default=0)
    ap.add_argument("--idle", type=float, default=3600)
    a = ap.parse_args()
    if "/run/" in a.bus or "system_bus_socket" in a.bus:
        print("refused: that is the system bus", file=sys.stderr)
        return 2
    if os.path.realpath(a.root) == "/" or not os.path.isfile(os.path.join(a.root, "FAKE-ROOT")):
        print("refused: not a fake root", file=sys.stderr)
        return 2
    slow_writes(a.root)
    loop = GLib.MainLoop()
    conn = Gio.DBusConnection.new_for_address_sync(
        a.bus, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    svc = gh.Service(conn, gh.Ctx(a.root), FakeAuthority(a.root), stop_pid=a.stop_pid or os.getppid(), idle=a.idle,
                     on_idle=loop.quit)
    Gio.bus_own_name_on_connection(conn, gh.BUS_NAME, Gio.BusNameOwnerFlags.NONE,
                                   lambda *_: print("READY %d" % os.getpid(), flush=True), lambda *_: loop.quit())
    GLib.timeout_add(300, svc.idle_check)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
