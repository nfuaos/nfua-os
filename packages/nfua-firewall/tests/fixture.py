"""Start the stand-in world for a test: a private dbus-daemon (no service directories, so nothing
is ever activated on it) and the service on it (tests/svc_main.py: sandboxed ufw, stand-in polkit).

Python:   f = fixture.start(work); ...; f.stop()          (f.env has NFUA_FIREWALL_BUS_ADDRESS)
bash:     eval "$(python3 tests/fixture.py "$W/fw")"      (exports the variables and the pids)
"""

import os
import shlex
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
BUS_CONF = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>nfua-firewall-test</type>
  <listen>unix:path=%s</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow user="*"/>
    <allow own="*"/>
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
  </policy>
</busconfig>
"""


class Fixture:
    def __init__(self, work, stop_pid=None, idle=3600, polkit=None):
        self.work = work
        os.makedirs(work, exist_ok=True)
        sock = os.path.join(work, "bus")
        conf = os.path.join(work, "bus.conf")
        with open(conf, "w") as f:
            f.write(BUS_CONF % sock)
        if polkit is not None:
            self.polkit(**polkit)
        self.bus = subprocess.Popen(["dbus-daemon", "--config-file=" + conf, "--nofork", "--nopidfile",
                                     "--print-address=1"], stdout=subprocess.PIPE, text=True,
                                    env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")})
        self.address = self.bus.stdout.readline().strip()
        self.env = {"NFUA_FIREWALL_BUS_ADDRESS": self.address}
        self.svc = None
        self.start_service(stop_pid, idle)

    def start_service(self, stop_pid=None, idle=3600):
        self.svc = subprocess.Popen([sys.executable, os.path.join(HERE, "svc_main.py"), "--bus", self.address,
                                     "--work", self.work, "--stop-pid", str(stop_pid or os.getpid()),
                                     "--idle", str(idle)], stdout=subprocess.PIPE, text=True)
        line = self.svc.stdout.readline().strip()
        if not line.startswith("READY"):
            raise RuntimeError("stand-in service did not start: %r" % line)
        self.svc_pid = self.svc.pid
        return self.svc

    def polkit(self, **kw):
        import json
        with open(os.path.join(self.work, "polkit.json"), "w") as f:
            json.dump(kw, f)

    def polkit_calls(self):
        import json
        try:
            with open(os.path.join(self.work, "polkit-calls.jsonl")) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def ufw(self, *args):
        """Run ufw in the sandbox behind the service's back (as `sudo ufw ...` in a terminal)."""
        import json
        import socket
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(os.path.join(self.work, "ctl.sock"))
        with s:
            f = s.makefile("rw")
            f.write(json.dumps({"argv": ["/usr/sbin/ufw"] + list(args)}) + "\n")
            f.flush()
            r = json.loads(f.readline())
        return r["rc"], r["out"], r["err"]

    def stop(self):
        for p in (self.svc, self.bus):
            if p is None:
                continue
            if p.poll() is None:
                p.send_signal(signal.SIGTERM)
                try:
                    p.wait(5)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()


def start(work, **kw):
    return Fixture(work, **kw)


if __name__ == "__main__":
    work = sys.argv[1]
    f = Fixture(work, stop_pid=int(os.environ.get("NFUA_FW_STOP_PID") or os.getppid()))
    # leave both running for the calling shell; it kills them by pid
    print("export NFUA_FIREWALL_BUS_ADDRESS=%s" % shlex.quote(f.address))
    print("export NFUA_FW_FIXTURE_PIDS=%s" % shlex.quote("%d %d" % (f.svc.pid, f.bus.pid)))
    print("export NFUA_FW_WORK=%s" % shlex.quote(work))
    sys.stdout.flush()
    os._exit(0)
