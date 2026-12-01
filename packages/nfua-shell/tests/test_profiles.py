#!/usr/bin/python3
"""--profile pieces: variants, fake sysroots, the tool folder, the Xvfb wrapper, the generic checks."""
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
import profiles  # noqa: E402

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok    " + name)
    else:
        failed += 1
        print("FAIL  %s  %s" % (name, detail))


def read(root, rel):
    with open(os.path.join(root, rel)) as f:
        return f.read()


v = profiles.variants("all")
check("all = every profile, small twice", [x["label"] for x in v] ==
      ["vm", "laptop", "small@1366x768", "small@1280x800", "intel", "amd"], [x["label"] for x in v])
check("one profile", [x["label"] for x in profiles.variants("vm")] == ["vm"])
try:
    profiles.variants("mainframe")
    check("unknown profile refused", False)
except SystemExit:
    check("unknown profile refused", True)

with tempfile.TemporaryDirectory(prefix="w10s-profiles-") as tmp:
    for name in profiles.PROFILES:
        root = profiles.build_sysroot(os.path.join(tmp, "sr-" + name), name)
        info = json.loads(read(root, "PROFILE"))
        n = read(root, "proc/cpuinfo").count("processor\t:")
        check("%s: cpuinfo has %d CPUs" % (name, info["threads"]), n == info["threads"], n)
        check("%s: online range" % name, read(root, "sys/devices/system/cpu/online").strip() == "0-%d" % (info["threads"] - 1))
        bat = os.path.exists(os.path.join(root, "sys/class/power_supply/BAT0/capacity"))
        check("%s: battery %s" % (name, info["battery"]), bat == info["battery"])
        bl = os.listdir(os.path.join(root, "sys/class/backlight"))
        check("%s: backlight" % name, bool(bl) == bool(info["backlight"]), bl)
        hyper = "hypervisor" in read(root, "proc/cpuinfo")
        check("%s: hypervisor flag only in vm" % name, hyper == (name == "vm"))
        check("%s: sensors only on bare metal" % name, bool(os.listdir(os.path.join(root, "sys/class/hwmon"))) == (name != "vm"))
    sr = os.path.join(tmp, "sr-intel")
    caps = [f for f in os.listdir(os.path.join(sr, "sys/devices/system/cpu")) if f.startswith("cpu") and f[3:].isdigit()]
    e = [c for c in caps if read(sr, "sys/devices/system/cpu/%s/cpu_capacity" % c).strip() == "640"]
    check("intel: hybrid, 6 P cores (12 threads) + 8 E cores", len(caps) == 20 and len(e) == 8, (len(caps), len(e)))
    sib = read(sr, "sys/devices/system/cpu/cpu0/topology/thread_siblings_list").strip()
    check("intel: P core siblings 0,1", sib == "0,1", sib)
    sib = read(os.path.join(tmp, "sr-amd"), "sys/devices/system/cpu/cpu0/topology/thread_siblings_list").strip()
    check("amd: SMT siblings 0,8", sib == "0,8", sib)

    # tool folder: a fake PATH with nvidia-smi + Xvfb in it
    fake = os.path.join(tmp, "fakebin")
    os.makedirs(fake)
    for n in ("nvidia-smi", "ddcutil", "ls", "Xvfb"):
        p = os.path.join(fake, n)
        with open(p, "w") as f:
            f.write("#!/bin/sh\necho %s \"$@\"\n" % n)
        os.chmod(p, 0o755)
    t = profiles.build_tools(os.path.join(tmp, "tools-vm"), fake + ":/nonexistent", profiles.MISSING["vm"])
    names = sorted(os.listdir(t))
    check("vm tools: nvidia-smi and ddcutil missing, rest linked", names == ["Xvfb", "ls"], names)
    t = profiles.build_tools(os.path.join(tmp, "tools-small"), fake, profiles.MISSING["small"], "1366x768")
    out = subprocess.run([os.path.join(t, "Xvfb"), ":123", "-screen", "0", "3840x2160x24", "-dpi", "96"],
                         capture_output=True, text=True).stdout.split()
    check("Xvfb wrapper rewrites the screen size", out == ["Xvfb", ":123", "-screen", "0", "1366x768x24", "-dpi", "96"], out)
    out = subprocess.run([os.path.join(t, "Xvfb"), ":124"], capture_output=True, text=True).stdout.split()
    check("Xvfb wrapper passes other calls unchanged", out == ["Xvfb", ":124"], out)

    env = profiles.prepare(profiles.variants("small")[1], os.path.join(tmp, "base"), fake)
    check("small env: screen, 1x, sysroot, tools", env["NFUA_TEST_SCREEN"] == "1280x800" and env["QT_SCREEN_SCALE_FACTORS"] == "1"
          and os.path.isdir(env["NFUA_SYSROOT"]) and env["PATH"] == env["NFUA_TEST_TOOLS"], env)
    env = profiles.prepare(profiles.variants("vm")[0], os.path.join(tmp, "base"), fake)
    check("vm env: no screen change", "NFUA_TEST_SCREEN" not in env and "QT_SCREEN_SCALE_FACTORS" not in env)

tb = profiles.tracebacks("ok  a\nTraceback (most recent call last):\n  File \"x.py\", line 1, in <module>\n"
                         "    foo()\nNameError: name 'foo' is not defined\nok  b\n")
check("traceback found with its exception line", tb == [(2, "NameError: name 'foo' is not defined")], tb)
tb = profiles.tracebacks("Traceback (most recent call last):\n  File \"x\"\ninstall: 13 passed, 0 failed\nKeyError: 'bar'\n")
check("traceback exception line, not a summary line", tb == [(1, "KeyError: 'bar'")], tb)
check("no traceback in clean text", profiles.tracebacks("ok  a\n1 passed, 0 failed\n") == [])

lines = ['     0x1e00003 "Settings": ("nfua-settings" "Settings")  1500x900+10+20  +10+20',
         '        0x1e00007 (has no name): ()  1x1+-1+-1  +9+19',
         '  0x200004 "Big": ("a" "A")  2000x700+0+0  +0+0',
         '  0x200005 "Off": ("a" "A")  400x300+1200+600  -50+600']
ms = [profiles.WIN_LINE.match(l) for l in lines]
check("xwininfo lines parse", all(ms), [bool(m) for m in ms])
check("xwininfo '+-1' offsets read", [profiles.coord(x) for x in ("+-1", "-50", "+600")] == [-1, -50, 600])
check("absolute position read (negative)", ms[3].group(5) == "-50" and ms[3].group(6) == "+600", ms[3].groups())

s = profiles.xvfb_screen(os.getpid())
check("non-Xvfb pid gives no screen", s is None, s)

w = profiles.Watcher("1366x768")
w.screens = {1: (":150", 3840, 2160)}
w.found = {(":150", "0x1", "x"): {"screen": "3840x2160", "window": "Big", "size": "4000x100", "at": "+0+0",
                                   "what": "bigger than the screen"}}
w.poll([999999999])
check("watcher survives a bad pid", not getattr(w, "errors", []), getattr(w, "errors", None))
rep = w.report("Traceback (most recent call last):\nValueError: x\n")
check("report: screen not applied, traceback + window listed",
      rep["applied"] is False and len(rep["problems"]) == 2 and rep["x_checked"], rep)
lines_out = []
profiles.print_report([("small@1366x768", {"app": "clock", "suite": "all", "ok": True, "log": "/x", "profile": rep})],
                      say=lines_out.append)
check("report text names app, profile, screen note", any("small@1366x768" in l and "clock:all" in l and "NOT the profile" in l
                                                         for l in lines_out), lines_out)

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "tools", "test-sudo"))
import allow  # noqa: E402
with tempfile.TemporaryDirectory(prefix="w10s-profiles-") as tmp:
    t = profiles.build_tools(os.path.join(tmp, "bin"), "/usr/sbin:/usr/bin", ())
    os.environ["NFUA_TEST_TOOLS"] = t
    check("sudo shim: a tool-folder link is named by its target", allow._name(os.path.join(t, "smartctl")) == "smartctl",
          allow._name(os.path.join(t, "smartctl")))
    check("sudo shim: other paths unchanged", allow._name("/tmp/x/smartctl") == "/tmp/x/smartctl")
    del os.environ["NFUA_TEST_TOOLS"]
print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
