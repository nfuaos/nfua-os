"""The root helper's code, run for tests: on a private bus, on the fake root, with the stand-in tools and a
stand-in polkit. Never the system bus, never the real /.
# nfua-harness: exempt (started by busfix with the test's own environment; acts only under --root)

    python3 tests/svc_main.py --bus ADDRESS --root FAKEROOT --proc FAKEPROC [--stop-pid PID] [--idle SECONDS]

Stand-in polkit: <folder>/polkit.json {"create"|"restore"|"delete"|"configure": "yes"|"no"|"dismissed",
"delay": seconds} (read on every call); every question is appended to <folder>/polkit-calls.jsonl.
Fake disk: $NFUA_TEST_DISK = "TOTAL_GB,FREE_GB" (else the test folder's own file system)."""

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "service"))
sys.path.insert(1, os.path.dirname(HERE))

import gi                                       # noqa: E402
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib             # noqa: E402

import restore_helper as rh                     # noqa: E402
from nfua_restore import engine                 # noqa: E402


class FakeAuthority:
    def __init__(self, folder):
        self.cfg = os.path.join(folder, "polkit.json")
        self.log = os.path.join(folder, "polkit-calls.jsonl")

    def check(self, sender, action, interactive):
        try:
            with open(self.cfg) as f:
                c = json.load(f)
        except (OSError, ValueError):
            c = {}
        verdict = c.get(action.rsplit(".", 1)[-1], "yes")
        with open(self.log, "a") as f:
            f.write(json.dumps({"action": action, "interactive": interactive, "verdict": verdict,
                                "t": time.time()}) + "\n")
        time.sleep(c.get("delay", 0))
        return verdict, "" if verdict == "yes" else ("dismissed" if verdict == "dismissed" else "not authorized")


def fake_disk():
    v = os.environ.get("NFUA_TEST_DISK")
    if not v:
        return None
    total, free = (int(float(x) * engine.GB) for x in v.split(","))

    class S:
        f_frsize = 4096
        f_blocks = total // 4096
        f_bavail = free // 4096
    return lambda path: S()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bus", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--proc", required=True)
    ap.add_argument("--folder", required=True)
    ap.add_argument("--stop-pid", type=int, default=0)
    ap.add_argument("--idle", type=float, default=3600)
    a = ap.parse_args()
    if "/run/" in a.bus or "system_bus_socket" in a.bus:
        print("refused: that is the system bus", file=sys.stderr)
        return 2
    if os.path.realpath(a.root) == "/" or not os.path.isdir(os.path.join(a.root, "standin")):
        print("refused: not a fake root", file=sys.stderr)
        return 2
    loop = GLib.MainLoop()
    conn = Gio.DBusConnection.new_for_address_sync(
        a.bus, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    conn.set_exit_on_close(False)
    ctx = engine.Ctx(root=a.root, proc=a.proc, statvfs=fake_disk(), tick=0.05, uname="6.8.0-50-generic")
    svc = rh.Service(conn, FakeAuthority(a.folder), ctx, stop_pid=a.stop_pid or os.getppid(), idle=a.idle,
                     on_idle=loop.quit)
    Gio.bus_own_name_on_connection(conn, rh.BUS_NAME, Gio.BusNameOwnerFlags.NONE,
                                   lambda *_: print("READY %d" % os.getpid(), flush=True),
                                   lambda *_: loop.quit())
    GLib.timeout_add(300, svc.idle_check)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
