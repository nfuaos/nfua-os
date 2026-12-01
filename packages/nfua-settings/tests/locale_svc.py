"""The formats root helper's code, run for tests: on a private bus, on a fake root (ROOT/standin/locale-gen,
ROOT/usr/share/i18n/SUPPORTED), with a stand-in polkit (ROOT/polkit.json {"add": "yes"|"no"|"dismissed"}, each
question in ROOT/polkit-calls.jsonl). Never the system bus, never the real /.

    python3 tests/locale_svc.py --bus ADDRESS --root FAKEROOT [--stop-pid PID] [--lock-wait SECONDS]
"""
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

import locale_helper as lh                      # noqa: E402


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
            f.write(json.dumps({"action": action, "interactive": interactive, "verdict": verdict, "t": time.time()}) + "\n")
        return verdict, "" if verdict == "yes" else ("dismissed" if verdict == "dismissed" else "not authorized")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bus", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--stop-pid", type=int, default=0)
    ap.add_argument("--lock-wait", type=float, default=lh.LOCK_WAIT)
    a = ap.parse_args()
    if "/run/" in a.bus or "system_bus_socket" in a.bus:
        print("refused: that is the system bus", file=sys.stderr)
        return 2
    if os.path.realpath(a.root) == "/" or not os.path.isdir(os.path.join(a.root, "standin")):
        print("refused: not a fake root", file=sys.stderr)
        return 2
    lh.LOCK_WAIT = a.lock_wait
    loop = GLib.MainLoop()
    conn = Gio.DBusConnection.new_for_address_sync(
        a.bus, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    lh.Service(conn, lh.Ctx(a.root), FakeAuthority(a.root), stop_pid=a.stop_pid or os.getppid(), idle=3600,
               on_idle=loop.quit)
    Gio.bus_own_name_on_connection(conn, lh.BUS_NAME, Gio.BusNameOwnerFlags.NONE,
                                   lambda *_: print("READY %d" % os.getpid(), flush=True), lambda *_: loop.quit())
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
