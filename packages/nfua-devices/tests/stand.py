#!/usr/bin/env python3
"""Start the stand-ins in a work folder and print `export` lines for eval:

    eval "$(python3 tests/stand.py "$W/stand" [--bt on|off|none|absent] [--cups on|off] [--avahi on|absent])"
    ... tests ...
    kill $NFUA_DEVICES_STAND_PIDS            (by pid: the private bus and the fake services)

A private dbus-daemon (its own config: no service folders, no activation) in DIR, the stand-in
system services on it (tests/fake/fakesys.py), the fixture machine (tests/fixture.py) and the
stand-in print commands and `gio` (tests/fake/bin), a notification log instead of the desktop's
notification server."""

import os
import shlex
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import fixture  # noqa: E402

CONF = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>custom</type>
  <listen>unix:path=%s</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
    <allow own="*"/>
  </policy>
</busconfig>
"""


def main():
    top = os.path.abspath(sys.argv[1])
    args = sys.argv[2:]
    bt = args[args.index("--bt") + 1] if "--bt" in args else "on"
    cups_on = (args[args.index("--cups") + 1] if "--cups" in args else "on") == "on"
    deny = args[args.index("--deny") + 1] if "--deny" in args else ""
    avahi = args[args.index("--avahi") + 1] if "--avahi" in args else "on"
    os.makedirs(top, exist_ok=True)
    root = fixture.build(top)
    fixture.cups_state(top, running=cups_on)
    sock = os.path.join(top, "sysbus")
    conf = os.path.join(top, "sysbus.conf")
    with open(conf, "w") as f:
        f.write(CONF % sock)
    addr = "unix:path=" + sock
    env = dict(os.environ, FAKESYS_BT=bt, FAKESYS_LOG=os.path.join(top, "calls.log"),
               FAKESYS_CUPS_STATE=os.path.join(top, "cups.json"), FAKESYS_DENY=deny, FAKESYS_AVAHI=avahi)
    env.pop("DBUS_SYSTEM_BUS_ADDRESS", None)
    bus = subprocess.Popen(["dbus-daemon", "--config-file=" + conf, "--nofork", "--nopidfile"], env=env,
                           stdout=subprocess.DEVNULL, stderr=open(os.path.join(top, "bus.err"), "w"))
    for _ in range(100):
        if os.path.exists(sock):
            break
        time.sleep(0.05)
    fake = subprocess.Popen([sys.executable, os.path.join(HERE, "fake", "fakesys.py"), addr], env=env,
                            stdout=subprocess.PIPE, stderr=open(os.path.join(top, "fakesys.err"), "w"), text=True)
    line = fake.stdout.readline().strip()
    if line != "ready":
        print("echo 'stand.py: the stand-in services did not start' >&2; false")
        return 1
    out = {"NFUA_DEVICES_SYSTEM_BUS": addr, "NFUA_DEVICES_ROOT": root,
           "NFUA_DEVICES_CUPS_BIN": os.path.join(HERE, "fake", "bin"),
           "FAKESYS_CUPS_STATE": os.path.join(top, "cups.json"), "FAKESYS_LOG": os.path.join(top, "calls.log"),
           "NFUA_DEVICES_GIO_BIN": os.path.join(HERE, "fake", "bin"),
           "FAKESYS_GIO_STATE": os.path.join(top, "gio.json"),
           "NFUA_DEVICES_NOTIFY_LOG": os.path.join(top, "notify.log"),
           "NFUA_DEVICES_STAND": top, "NFUA_DEVICES_STAND_PIDS": "%d %d" % (fake.pid, bus.pid)}
    for k, v in out.items():
        print("export %s=%s" % (k, shlex.quote(v)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
