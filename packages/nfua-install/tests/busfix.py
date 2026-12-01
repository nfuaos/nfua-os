"""A private dbus-daemon (no service folders: nothing is ever activated on it) with the stand-in helper.
f = busfix.start(fx); f.address; f.polkit(change="no"); f.polkit_calls(); f.stop()
# nfua-harness: exempt (imported by the tests)"""

import json
import os
import signal
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
BUS_CONF = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>nfua-install-test</type>
  <listen>unix:path=%s</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow user="*"/>
    <allow own="*"/>
    <allow send_destination="*" eavesdrop="true"/>
    <allow receive_sender="*"/>
    <allow eavesdrop="true"/>
  </policy>
</busconfig>
"""


class Fixture:
    def __init__(self, fx, idle=3600, name="bus", version=None):
        self.root = fx.root
        sock = os.path.join(fx.folder, name)
        conf = os.path.join(fx.folder, name + ".conf")
        with open(conf, "w") as f:
            f.write(BUS_CONF % sock)
        run = os.path.join(fx.folder, name + "-run")
        os.makedirs(run, mode=0o700, exist_ok=True)
        self.bus = subprocess.Popen(["dbus-daemon", "--config-file=" + conf, "--nofork", "--nopidfile",
                                     "--print-address=1"], stdout=subprocess.PIPE, text=True,
                                    env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "XDG_RUNTIME_DIR": run})
        self.address = self.bus.stdout.readline().strip()
        cmd = [sys.executable, os.path.join(HERE, "svc_main.py"), "--bus", self.address,
               "--root", self.root, "--stop-pid", str(os.getpid()), "--idle", str(idle)]
        if version:
            cmd += ["--version", str(version)]
        self.svc = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True, env=fx.env(NFUA_STANDIN_AS_ROOT="1"))
        line = self.svc.stdout.readline().strip()
        if not line.startswith("READY"):
            self.stop()
            raise RuntimeError("stand-in helper did not start: %r" % line)

    def polkit(self, **kw):
        with open(os.path.join(self.root, "polkit.json"), "w") as f:
            json.dump(kw, f)

    def polkit_calls(self):
        try:
            with open(os.path.join(self.root, "polkit-calls.jsonl")) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def log(self):
        try:
            with open(os.path.join(self.root, "var", "lib", "nfua-install", "changes.log")) as f:
                return f.read()
        except OSError:
            return ""

    def stop(self):
        for p in (self.svc, self.bus):
            if p.poll() is None:
                p.send_signal(signal.SIGTERM)
                try:
                    p.wait(5)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()


def start(fx, **kw):
    return Fixture(fx, **kw)
