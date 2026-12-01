"""The GPU helper for tests: a fake root (stand-in nvidia-smi and systemctl in ROOT/standin, the card in
ROOT/gpu.json, every stand-in call in ROOT/calls.log), a private dbus-daemon and the helper's code on it
(tests/gpu_svc.py). Never the system bus, never the real /.

    world(root, unit=True)    builds the fake root (unit=False: no boot setter; a text: that unit file)
    b = start(root); b.address; b.polkit("no"); b.polkit_calls(); b.stop()
"""
import json
import os
import signal
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
UNIT = "etc/systemd/system/gpu-power-limit.service"
UNIT_TEXT = ("[Unit]\nDescription=Set NVIDIA GPU power limit to 240 W\nAfter=nvidia-persistenced.service\n\n[Service]\n"
             "Type=oneshot\nExecStartPre=/usr/bin/nvidia-smi -pm 1\nExecStart=/usr/bin/nvidia-smi -pl 240\n"
             "RemainAfterExit=yes\n\n[Install]\nWantedBy=multi-user.target\n")
SMI = r'''#!/usr/bin/python3
import json, os, sys
root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
a = sys.argv[1:]
open(os.path.join(root, "calls.log"), "a").write("nvidia-smi " + " ".join(a) + "\n")
p = os.path.join(root, "gpu.json")
g = json.load(open(p))
first = dict(g, bus=g.get("bus", "00000000:2B:00.0"), name=g.get("name", "Stand-in card"))
every = [first] + g.get("others", [])


def norm(b):
    d, _s, rest = b.strip().lower().partition(":")
    return "%04x:%s" % (int(d, 16), rest) if rest.count(":") == 1 else b.lower()


every.sort(key=lambda c: norm(c["bus"]))         # nvidia-smi's own order: by PCI bus id


def pick(i):
    if i.isdigit():
        return [every[int(i)]] if int(i) < len(every) else []
    return [c for c in every if norm(c["bus"]) == norm(i)]


chosen = pick(a[a.index("-i") + 1]) if "-i" in a else every
if "-i" in a and not chosen:
    print("No devices were found", file=sys.stderr)
    sys.exit(6)


def save():
    g.update({k: first[k] for k in ("current",)})
    json.dump(g, open(p, "w"))


if any(x.startswith("--query-gpu=index,pci.bus_id,name") for x in a):
    for n, c in enumerate(chosen if "-i" in a else every):
        print("%d, %s, %s" % (every.index(c), c["bus"], c["name"]))
    sys.exit(0)
if "-pl" in a:
    w = float(a[a.index("-pl") + 1])
    for c in chosen:
        if not c["min"] <= w <= c["max"]:
            print("Provided power limit %.2f W is not a valid power limit" % w, file=sys.stderr)
            sys.exit(4)
    for c in chosen:
        c["current"] = w
        print("Power limit for GPU %s was set to %.2f W from 240.00 W." % (c["bus"], w))
    save()
    sys.exit(0)
lead = any(x.startswith("--query-gpu=pci.bus_id,") for x in a)     # Settings' page: every card, bus id first
for c in chosen:
    print(("%s, " % c["bus"] if lead else "") + "%.2f, %.2f, %.2f, %.2f" % (c["current"], c["default"], c["min"], c["max"]))
'''
SYSTEMCTL = r'''#!/bin/sh
root=$(dirname "$(dirname "$(realpath "$0")")")
echo "systemctl $*" >> "$root/calls.log"
'''
BUS_CONF = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>nfua-settings-gpu-test</type>
  <listen>unix:path=%s</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow user="*"/><allow own="*"/><allow send_destination="*"/><allow receive_sender="*"/>
  </policy>
</busconfig>
"""


def _w(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)


def world(root, unit=True):
    _w(os.path.join(root, "standin", "nvidia-smi"), SMI, 0o755)
    _w(os.path.join(root, "standin", "systemctl"), SYSTEMCTL, 0o755)
    _w(os.path.join(root, "gpu.json"), json.dumps({"current": 240.0, "default": 285.0, "min": 100.0, "max": 285.0}))
    u = os.path.join(root, UNIT)
    if unit is True:
        _w(u, UNIT_TEXT)
    elif unit:
        _w(u, unit)
    elif os.path.exists(u):
        os.remove(u)
    return root


def calls(root):
    try:
        with open(os.path.join(root, "calls.log")) as f:
            return f.read().splitlines()
    except OSError:
        return []


class Bus:
    def __init__(self, root, idle=3600):
        self.root = root
        sock = os.path.join(root, "bus")
        conf = os.path.join(root, "bus.conf")
        _w(conf, BUS_CONF % sock)
        self.bus = subprocess.Popen(["dbus-daemon", "--config-file=" + conf, "--nofork", "--nopidfile",
                                     "--print-address=1"], stdout=subprocess.PIPE, text=True,
                                    env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")})
        self.address = self.bus.stdout.readline().strip()
        self.svc = subprocess.Popen([sys.executable, os.path.join(HERE, "gpu_svc.py"), "--bus", self.address,
                                     "--root", root, "--stop-pid", str(os.getpid()), "--idle", str(idle)],
                                    stdout=subprocess.PIPE, text=True)
        line = self.svc.stdout.readline().strip()
        if not line.startswith("READY"):
            self.stop()
            raise RuntimeError("stand-in helper did not start: %r" % line)

    def polkit(self, verdict):
        _w(os.path.join(self.root, "polkit.json"), json.dumps({"set-power-limit": verdict}))

    def polkit_calls(self):
        try:
            with open(os.path.join(self.root, "polkit-calls.jsonl")) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def stop(self):
        for p in (self.svc, self.bus):
            if p.poll() is None:
                p.send_signal(signal.SIGTERM)
                try:
                    p.wait(5)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()


def start(root, **kw):
    return Bus(root, **kw)
