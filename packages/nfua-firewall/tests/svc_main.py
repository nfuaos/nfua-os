"""The root service's code, run for tests: on a private bus, against the unshare sandbox's ufw,
with a stand-in polkit. Never the system bus, never the host's ufw.

    python3 tests/svc_main.py --bus ADDRESS --work DIR [--stop-pid PID] [--idle SECONDS]

Stand-in polkit: DIR/polkit.json {"read": "yes", "change": "yes"|"no"|"dismissed", "switch": ..., "delay": 0.0}
(read on every call); every question is appended to DIR/polkit-calls.jsonl."""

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

import fwservice as fs                          # noqa: E402
import sandbox                                  # noqa: E402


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


def start_control(path, sb):
    """Tests only: run a ufw command in the sandbox as a user would in a terminal (sudo ufw ...),
    behind the service's back. One JSON line in ({"argv": [...]}), one out ({"rc", "out", "err"})."""
    import socket
    import threading
    try:
        os.unlink(path)
    except OSError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(4)

    def serve():
        while True:
            c, _ = srv.accept()
            with c:
                f = c.makefile("rw")
                try:
                    argv = json.loads(f.readline())["argv"]
                    if argv[:1] != ["/usr/sbin/ufw"]:
                        raise ValueError("only ufw")
                    rc, out, err = sb.run(argv)
                except Exception as e:
                    rc, out, err = 2, "", repr(e)
                f.write(json.dumps({"rc": rc, "out": out, "err": err}) + "\n")
                f.flush()
    threading.Thread(target=serve, daemon=True).start()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bus", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--stop-pid", type=int, default=0)
    ap.add_argument("--idle", type=float, default=3600)
    ap.add_argument("--ifaces", default="enp1s0:up,enp2s0:down")
    ap.add_argument("--subnets", default="enp1s0=10.1.2.0/24")
    a = ap.parse_args()
    if a.bus.startswith("unix:path=/run/") or "system_bus_socket" in a.bus:
        print("refused: that is the system bus", file=sys.stderr)
        return 2
    sb = sandbox.Sandbox(a.work)
    sandbox.fake_ifaces(a.work, [tuple(x.split(":")) for x in a.ifaces.split(",") if x])
    subnets = {}
    for x in a.subnets.split(","):
        if "=" in x:
            k, v = x.split("=", 1)
            subnets.setdefault(k, []).append(v)
    fw = fs.Firewall(sb.paths(), runner=sb.run, subnets=lambda: subnets)
    loop = GLib.MainLoop()
    conn = Gio.DBusConnection.new_for_address_sync(
        a.bus, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)
    svc = fs.Service(conn, fw, FakeAuthority(a.work), stop_pid=a.stop_pid or os.getppid(), idle=a.idle,
                     on_idle=loop.quit)
    state = {}

    def acquired(*_):
        state["owned"] = True
        print("READY %d %s" % (os.getpid(), sb.netns), flush=True)

    def lost(*_):
        print("LOST", flush=True)
        loop.quit()
    start_control(os.path.join(a.work, "ctl.sock"), sb)
    fs.own_names(conn, lost, acquired)            # the new name only (H-02)
    GLib.timeout_add(500, svc.idle_check)
    loop.run()
    sb.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
