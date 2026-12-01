#!/usr/bin/env python3
"""Reads every page against the REAL files, without a window and without any write:
the storage layer's writers are replaced by a trap first. Catches a sister app renaming a key.

It runs without a screen (nfua_noscreen) and without the session's D-Bus (the address is set to lead
nowhere), so a value that lives with the graphical session answers store.NoScreen: the X display's
driver (Sync to VBlank, Allow Flipping) and xfconf (compositor, scale, keyboard, xfwm4 keys). That is
the right answer there, counted and shown, not a failure. Neither :0 nor the session bus is this
pass's to read."""
import os
import sys

# never the user's session bus, not even to read: a test run talks to no D-Bus of the session
# (xfconf, the apps' D-Bus front ends). A bus address that leads nowhere, so nothing can fall back to
# $XDG_RUNTIME_DIR/bus; what needs the bus answers "not available without a screen" (store.NoScreen).
os.environ["NFUA_SETTINGS_LIVE_SUDO"] = "1"     # the ONE marked live read-only sudo call (SMART of the first drive)
os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/nonexistent/nfua-settings-live-pass-has-no-session-bus"
os.environ.pop("DBUS_SESSION_BUS_PID", None)
os.environ.pop("DISPLAY", None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
# the REAL sister apps next to this checkout (the harness would otherwise point at a sandbox folder)
os.environ["NFUA_SETTINGS_APPS"] = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
import store  # noqa: E402


def trap(*a, **k):
    raise AssertionError("a read-only pass tried to write: %r" % (a,))


store.atomic_write = store.backup_once = store.spawn = trap
_split = store.run_split


def read_only_split(cmd, *a, **k):
    assert not ({"--set", "set", "--reload", "-a", "-s"} & set(cmd)), "a read-only pass ran %r" % (cmd,)
    return _split(cmd, *a, **k)


store.run_split = read_only_split
import pages  # noqa: E402

fails = n = no_screen = 0
for c in pages.registry().categories:
    for p in c.pages:
        for it in p.build():
            if not it.get:
                continue
            n += 1
            try:
                it.get()
            except store.NoScreen:
                no_screen += 1            # no screen, no session bus here: such a value says so
            except store.Missing as e:
                if it.writable:           # a writable item must find its value
                    fails += 1
                    print("FAIL %s / %s: %s" % (p.id, it.key, e))
            except Exception as e:
                fails += 1
                print("FAIL %s / %s: %r" % (p.id, it.key, e))
# the Start menu's power button row = the menu's own saved choice (its config file; without the key its default)
import json  # noqa: E402
from pages import personalisation  # noqa: E402
try:
    with open(os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                           "nfua", "startmenu", "config.json"), encoding="utf-8") as f:
        want = json.load(f).get("power_button", "shutdown")
except (OSError, ValueError):
    want = None
pb = [it for it in personalisation.start() if it.key == "start.power_button"]
try:
    got = pb[0].get() if pb else "no row"
except store.Missing as e:
    got = "missing: %s" % e
if want is not None and got != want:
    fails += 1
    print("FAIL start / start.power_button: the row reads %r, the menu's config.json says %r" % (got, want))
print("live start menu power button: %s (%s)" % (got, dict(personalisation.POWER_BUTTON).get(got, "?")))
# Search's box layout row = its saved choice (config.json {"flyout": {"layout": ...}}; without it the default auto)
from pages import others  # noqa: E402
try:
    with open(os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                           "nfua", "search", "config.json"), encoding="utf-8") as f:
        fl = json.load(f).get("flyout")
    want = fl.get("layout", "auto") if isinstance(fl, dict) else "auto"
except (OSError, ValueError):
    want = None
sl = [it for it in others.search_index() if it.key == "search.flyout.layout"]
try:
    got = sl[0].get() if sl else "no row"
except store.Missing as e:
    got = "missing: %s" % e
if want is not None and got != want:
    fails += 1
    print("FAIL search-index / search.flyout.layout: the row reads %r, Search's config.json says %r" % (got, want))
print("live search box layout: %s" % got)
import storage  # noqa: E402
d = storage.collect()
bad = [x for x in ([d["error"]] if d["error"] else [])]
if not d["drives"] or not any(x["system"] for x in d["drives"]):
    bad.append("no system drive found")
for b_ in bad:
    fails += 1
    print("FAIL storage:", b_)
print("live storage: %d drives, %d with SMART, %d shares (%d reachable), %d backup rows" % (
    len(d["drives"]), sum(1 for x in d["drives"] if not x["smart"].get("error")), len(d["shares"]),
    sum(1 for x in d["shares"] if x["reachable"]), len(d["backups"])))
import netinfo  # noqa: E402
import sysinfo  # noqa: E402
net = netinfo.collect(with_shares=False)
if net["error"] or not net["adapters"]:
    fails += 1
    print("FAIL network:", net["error"] or "no adapter found")
print("live network: %d adapters (%s), %s, read through %s" % (
    len(net["adapters"]), ", ".join("%s %s" % (a["name"], a["state"].lower()) for a in net["adapters"]),
    net["status"], net["source"]))
os.environ["NFUA_SHELL_REGION"] = ""      # read the REAL region file (the harness pins en_US otherwise)
import region  # noqa: E402
region.write = region.set_system = region.restore_previous = trap      # the live pass only READS
rg = region.read()
smp = region.samples(rg["numbers"], rg["dates"])
if not smp.get("numbers") or not region.system_values().get("LANG") or "en_US" not in region.installed():
    fails += 1
    print("FAIL region:", rg, smp)
print("live region: numbers %s, dates %s | %s | %s" % (rg["numbers"], rg["dates"], smp.get("numbers"), smp.get("short_date")))
si = sysinfo.collect()
if "GHz" not in si["processor"] or not si["name"]:
    fails += 1
    print("FAIL system:", si)
print("live read-only: %d values (%d not available without a screen or session bus), %s" % (
    n, no_screen, "ALL OK" if not fails else "%d failed" % fails))
sys.exit(1 if fails else 0)
