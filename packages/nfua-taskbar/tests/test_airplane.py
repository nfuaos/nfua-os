#!/usr/bin/env python3
"""Airplane mode in the network flyout (net.py) is the library's (nfua_common.airplane, 0.2.34), the
same one the Action Center and Network Settings use: the state comes from airplane.state(), the switch
from airplane.set_mode(), never from an nmcli command of the taskbar's own. Everything runs on stand-ins:
a throwaway /sys folder with fake radios, a throwaway HOME (the shared snapshot lands there), and fake
`rfkill` / `nmcli` programs on a private PATH that only write down what they were asked. No display, no
real radio, no real NetworkManager."""
import inspect
import json
import os
import stat
import sys
import tempfile

for k in ("DISPLAY", "SESSION_MANAGER", "QT_SCREEN_SCALE_FACTORS", "NFUA_TASKBAR_NET_DRYRUN"):
    os.environ.pop(k, None)
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

count = fails = 0


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)))


def radio(sysroot, idx, kind, soft):
    d = os.path.join(sysroot, "class", "rfkill", "rfkill%d" % idx)
    os.makedirs(d, exist_ok=True)
    for name, v in (("type", kind), ("name", "%s%d" % (kind, idx)), ("soft", soft), ("hard", 0)):
        with open(os.path.join(d, name), "w") as f:
            f.write("%s\n" % v)


def softs(sysroot):
    base = os.path.join(sysroot, "class", "rfkill")
    return {n: open(os.path.join(base, n, "soft")).read().strip() for n in sorted(os.listdir(base))}


GENERAL = "connected:full:enabled:%s:missing:%s\n---\n---\n---\n"

with tempfile.TemporaryDirectory(prefix="airplane-test-") as tmp:
    home, sysroot, bindir = (os.path.join(tmp, n) for n in ("home", "sys", "bin"))
    for d in (home, os.path.join(sysroot, "class", "rfkill"), bindir):
        os.makedirs(d)
    log = os.path.join(tmp, "calls.log")
    os.environ.update({"HOME": home, "XDG_DATA_HOME": os.path.join(home, ".local", "share"),
                       "XDG_CONFIG_HOME": os.path.join(home, ".config"), "NFUA_TASKBAR_SYSFS": sysroot,
                       "FAKE_CALLS": log, "FAKE_SYS": sysroot})
    # stand-ins: rfkill sets the fake radios' soft files, nmcli answers "enabled" and writes down the rest
    fakes = {
        "rfkill": '#!/bin/sh\necho "rfkill $*" >> "$FAKE_CALLS"\n'
                  'case "$1 $2" in\n'
                  '  "block all") for f in "$FAKE_SYS"/class/rfkill/*/soft; do echo 1 > "$f"; done ;;\n'
                  '  "unblock all") for f in "$FAKE_SYS"/class/rfkill/*/soft; do echo 0 > "$f"; done ;;\n'
                  '  unblock*) echo 0 > "$FAKE_SYS/class/rfkill/rfkill$2/soft" ;;\n'
                  'esac\n',
        "nmcli": '#!/bin/sh\necho "nmcli $*" >> "$FAKE_CALLS"\n'
                 'case "$*" in "-t radio "*) echo enabled ;; esac\n',
    }
    for name, text in fakes.items():
        p = os.path.join(bindir, name)
        with open(p, "w") as f:
            f.write(text)
        os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)
    os.environ["PATH"] = bindir + os.pathsep + os.environ.get("PATH", "")

    import gi  # noqa: E402
    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    import net  # noqa: E402
    from nfua_common import airplane  # noqa: E402

    # ---- the state is the library's
    st = net.NetState.parse(GENERAL % ("enabled", "enabled"))
    check("general status: both NetworkManager switches read", (st.wifi_switch, st.wwan_switch) == ("enabled", "enabled"),
          (st.wifi_switch, st.wwan_switch))
    check("no kernel radios, switches on: off", net.airplane_state(st) is False)
    st = net.NetState.parse(GENERAL % ("disabled", "disabled"))
    check("no kernel radios, both switches off: on (as airplane.state with nm=)", net.airplane_state(st) is True)
    st = net.NetState.parse(GENERAL % ("disabled", "enabled"))
    check("Wi-Fi switch off but mobile broadband on: not airplane mode", net.airplane_state(st) is False)
    check("NetworkManager not answering, no radios: unknown", net.airplane_state(net.NetState.parse("")) is None)
    radio(sysroot, 0, "wlan", 0)
    radio(sysroot, 1, "bluetooth", 1)
    st = net.NetState.parse(GENERAL % ("disabled", "disabled"))
    check("kernel radios decide when there are any (one still on: off)", net.airplane_state(st) is False)
    check("... the same answer as the library itself",
          net.airplane_state(st) == airplane.state(sysroot, nm=net.ParsedSwitches(st)))
    radio(sysroot, 0, "wlan", 1)
    st = net.NetState.parse(GENERAL % ("enabled", "enabled"))
    st.plane = net.airplane_state(st)
    check("every radio soft-blocked: on, the icon and tooltip say so",
          st.plane is True and st.airplane() and st.icon() == "airplane" and st.tooltip() == "Airplane mode",
          (st.plane, st.icon(), st.tooltip()))
    radio(sysroot, 0, "wlan", 0)
    radio(sysroot, 1, "bluetooth", 1)

    # ---- the switch is the library's (stand-in runner and switches)
    calls, sw = [], []

    def fake_run(argv, timeout=5.0):
        calls.append(list(argv))
        return 0, ""

    class Switches:
        def get(self, kind):
            return "enabled"

        def set(self, kind, on):
            sw.append(("set", kind, on))
            return True

        def all(self, on):
            sw.append(("all", on))
            return True

    data = os.path.join(tmp, "data")
    ok, res = net.switch_airplane(True, run=fake_run, nm=Switches(), data_dir=data)
    check("on: rfkill block all, NetworkManager's switches off, snapshot saved",
          ok and ["rfkill", "block", "all"] in calls and ("all", False) in sw and res.get("snapshot")
          and os.path.isfile(os.path.join(data, "airplane.json")), (ok, res, calls, sw))
    snap = json.load(open(os.path.join(data, "airplane.json")))
    check("the snapshot holds the radios as they were (Wi-Fi on, Bluetooth off)",
          [(r["type"], r["soft"]) for r in snap["rfkill"]] == [("wlan", False), ("bluetooth", True)], snap)
    calls[:], sw[:] = [], []
    ok, res = net.switch_airplane(False, run=fake_run, nm=Switches(), data_dir=data)
    check("off: only what was on comes back (rfkill 0, not 1), Wi-Fi and mobile switches on",
          ["rfkill", "unblock", "0"] in calls and ["rfkill", "unblock", "1"] not in calls
          and ("set", "wifi", True) in sw and res["from"] == "snapshot", (res, calls, sw))

    # ---- the flyout's action: Network.act("airplane", …) goes to the library on a worker thread
    from gi.repository import GLib  # noqa: E402

    class Part:                                    # the parts of net.Network that act() uses
        act = net.Network.act
        _airplane = net.Network._airplane
        flyout = None
        _alive = True

        def __init__(self):
            self.reads, self.errors = 0, []

        def read_soon(self, ms=150):
            self.reads += 1

        def _failed(self, text):
            self.errors.append(text)

    def settle(part, want_reads):
        ctx = GLib.MainContext.default()
        for _ in range(400):
            while ctx.pending():
                ctx.iteration(False)
            if part.reads >= want_reads:
                return True
            import time
            time.sleep(0.01)
        return False

    open(log, "w").close()
    part = Part()
    part.act("airplane", "on")
    check("act airplane on: done, read again, no error", settle(part, 1) and not part.errors, (part.reads, part.errors))
    got = open(log).read().splitlines()
    check("... through the library: rfkill block all, then nmcli radio all off (its Nmcli), no other nmcli",
          "rfkill block all" in got and "nmcli radio all off" in got
          and all(c.startswith(("rfkill", "nmcli -t radio ", "nmcli radio all off")) for c in got), got)
    check("... both fake radios are now soft-blocked", set(softs(sysroot).values()) == {"1"}, softs(sysroot))
    shared = airplane.snapshot_path()
    check("... the shell's one snapshot is in the (throwaway) home", shared.startswith(home) and os.path.isfile(shared),
          shared)
    open(log, "w").close()
    part.act("airplane", "off")
    check("act airplane off: done, no error", settle(part, 2) and not part.errors, (part.reads, part.errors))
    got = open(log).read().splitlines()
    check("... Wi-Fi radio back, Bluetooth (off before) stays off",
          softs(sysroot) == {"rfkill0": "0", "rfkill1": "1"} and "rfkill unblock 0" in got, (softs(sysroot), got))
    check("... the snapshot is gone", not os.path.exists(shared))

    def broken(argv, timeout=5.0):
        return 1, ""

    class NoSwitches(Switches):
        def all(self, on):
            return False

    part = Part()
    part._airplane(True, run=broken, nm=NoSwitches(), data_dir=data).join(5)
    check("nothing worked: the flyout gets an error line", settle(part, 1) and part.errors
          and "could not be turned on" in part.errors[0], part.errors)

    # ---- no nmcli of its own, and the flyout keeps its own warning
    src = open(os.path.join(ROOT, "net.py")).read()
    check("net.py builds no `nmcli radio all` command of its own", '"radio", "all"' not in src)
    act_src = inspect.getsource(net.Network.act)
    check("Network.act sends airplane to the library path", "self._airplane(" in act_src)
    check("NetState.airplane is the library's state", "self.plane" in inspect.getsource(net.NetState.airplane))
    tog = inspect.getsource(net.NetFlyout._toggle_airplane)
    check("the flyout still asks first when Wi-Fi carries every connection",
          "self._guard(" in tog and "_wifi_carries_all()" in tog and 'act("airplane"' in tog, tog)

print("\n%d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
