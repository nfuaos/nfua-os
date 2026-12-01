"""Laptop parts of the handler on a stand-in UPower: lid actions per power source, battery timers,
battery saver, a desktop (and a desktop's UPS) left alone, the CanSuspend = no fallback."""
import json
import os
import sys
import time

import common as c
from common import calls, clear_calls, cli, key, up_set, wait

import power

t = c.Checks("laptop")


def plan():
    return json.loads(cli("--plan")[1])["active"]


def logind_since(n):
    return c.read(c.LOGIND)[n:]


def lid(closed):
    up_set("manager", LidIsClosed=closed)


def last_lid():
    ev = c.status().get("lid_events") or []
    return ev[-1] if ev else None


try:
    c.logind("--can-suspend", "yes", "--can-hibernate", "na")

    # ---- a desktop (this PC): UPower without lid or battery
    up = c.upower()
    d = c.daemon()
    st = c.status()
    t.eq((st["laptop"], st["lid_present"], st["battery"]["present"], st["power_source"]),
         (False, False, False, "plugged in"), "desktop: no lid, no battery, plugged in")
    t.eq(st["upower"]["reachable"], True, "--status shows UPower reachable")
    n = len(c.read(c.LOGIND))
    clear_calls()
    lid(True)                                   # a lid signal on a PC without a lid: ignored
    time.sleep(0.6)
    lid(False)
    time.sleep(0.4)
    t.eq((c.status()["lid_events"], [x for x in calls() if not x.startswith("powerprofilesctl")],
          "Suspend" in logind_since(n)), ([], [], False), "desktop: a lid signal does nothing")
    up_set("manager", OnBattery=True)           # a desktop's UPS on battery
    time.sleep(0.5)
    st = c.status()
    t.eq((st["power_source"], st["settings"]["display_off"], st["settings"]["sleep_after"]),
         ("plugged in", 10, 30), "desktop UPS on battery: plugged-in times stay (10 / 30 min)")
    t.eq(plan(), "balanced", "desktop: no battery saver")
    c.stop(d)
    c.stop(up)

    # ---- a laptop, plugged in, 80 %
    cli("--set", "sleep_after=0", "display_off=0", "sleep_after_battery=0", "display_off_battery=0")      # file only (handler stopped)
    up = c.upower("--laptop", "--percent", "80")
    d = c.daemon(env={"NFUA_POWER_MINUTE": "0.4"})
    st = c.status()
    t.eq((st["laptop"], st["lid_present"], st["battery"]["present"], st["battery"]["percent"], st["power_source"]),
         (True, True, True, 80.0, "plugged in"), "laptop seen: lid, battery 80 %, plugged in")
    t.eq((st["settings"]["lid"], st["settings"]["lid_battery"]), ("sleep", "sleep"), "lid default: Sleep both")

    def close_open(want, what):
        time.sleep(0.2)
        n = len(c.read(c.LOGIND))
        clear_calls()
        lid(True)
        if want.startswith("logind:"):
            t.ok(wait(lambda: want[7:] in logind_since(n), 3), "lid closed: %s" % what, logind_since(n))
        elif want == "nothing":
            time.sleep(0.6)
            t.eq(([x for x in calls() if not x.startswith("powerprofilesctl")], "Suspend" in logind_since(n)),
                 ([], False), "lid closed: %s" % what)
        else:
            t.ok(wait(lambda: want in calls(), 3), "lid closed: %s" % what, calls())
        ev = wait(last_lid, 2)
        t.eq(ev and ev["lid"], "closed", "lid event logged (%s)" % what)
        lid(False)
        wait(lambda: (last_lid() or {}).get("lid") == "opened", 2)

    close_open("logind:Suspend (False,)", "Sleep (plugged in)")
    cli("--set", "lid=shutdown")
    close_open("shutdown-countdown ", "Shut down")
    cli("--set", "lid=nothing")
    close_open("nothing", "Do nothing")
    cli("--set", "lid=display_off")
    close_open("xset dpms force off", "Turn off the display = DPMS off on the built-in panel")
    t.ok(wait(lambda: "xset dpms force on" in calls(), 2), "lid opened after display off: display back on", calls())
    t.eq(last_lid()["action"], "display_on", "lid opened logged as display_on")
    rc, _o, err = cli("--set", "lid=ask")
    t.eq(rc, 1, "lid=ask refused (no box behind a closed lid)")
    rc, _o, err = cli("--set", "lid=hibernate")
    t.eq(rc, 1, "lid=hibernate refused (CanHibernate na)")

    # ---- on battery: its own lid action, timers, buttons
    cli("--set", "lid=sleep", "lid_battery=nothing", "button=ask", "button_battery=shutdown")
    up_set("manager", OnBattery=True)
    up_set("display", State=2)
    t.ok(wait(lambda: c.status()["power_source"] == "battery", 2), "unplugged: power source = battery")
    close_open("nothing", "on battery, lid_battery = Do nothing (plugged-in Sleep not used)")
    time.sleep(1.1)
    clear_calls()
    key("XF86PowerOff")
    t.ok(wait(lambda: "shutdown-countdown " in calls(), 3), "on battery: power button uses button_battery", calls())
    t.ok(c.status()["presentation_mode"], "battery sleep Never: presentation mode")
    n = len(c.read(c.LOGIND))
    cli("--set", "sleep_after_battery=2")
    t.ok(wait(lambda: "released nfua-power idle" in logind_since(n), 2), "battery sleep time set: presentation off")
    t.ok(wait(lambda: "Suspend (False,)" in logind_since(n), 4), "on battery: idle 0.8 s -> Sleep")
    cli("--set", "sleep_after_battery=0")
    clear_calls()
    cli("--set", "display_off_battery=1")
    key("a")
    t.ok(wait(lambda: any(x.startswith("xset s off +dpms dpms 0 0") for x in calls()), 3),
         "on battery: the battery display time goes to the X server's DPMS timer", calls())
    # plugged in again: the plugged-in times (Never) are back
    clear_calls()
    up_set("manager", OnBattery=False)
    t.ok(wait(lambda: c.status()["power_source"] == "plugged in", 2), "plugged in again")
    t.ok(wait(lambda: "xset s off -dpms" in calls(), 2), "plugged in: display time Never again (DPMS off)", calls())
    cli("--set", "display_off_battery=0")

    # ---- battery saver (threshold 20 %)
    t.eq(c.status()["settings"]["saver_threshold"], 20, "battery saver default 20 %")
    up_set("manager", OnBattery=True)
    up_set("display", Percentage=35.0)
    time.sleep(0.5)
    t.eq((plan(), c.status()["battery_saver"]["active"]), ("balanced", False), "35 %: no saver")
    clear_calls()
    up_set("display", Percentage=19.0)
    t.ok(wait(lambda: plan() == "power-saver", 3), "19 % on battery: plan Power saver")
    st = c.status()
    t.eq(st["battery_saver"], {"active": True, "previous_plan": "balanced"}, "saver state kept")
    t.ok(wait(lambda: any(x.startswith("notify-send") and "Battery saver is on" in x for x in calls()), 2),
         "user told (notification)")
    # the handler restarts while the saver is on: still known
    c.stop(d)
    d = c.daemon()
    t.eq(c.status()["battery_saver"]["active"], True, "saver state survives a handler restart")
    up_set("manager", OnBattery=False)
    t.ok(wait(lambda: plan() == "balanced", 3), "plugged in: plan back to Balanced")
    t.eq(c.status()["battery_saver"]["active"], False, "saver off")
    # the user picked another plan meanwhile: not overridden at plug-in
    up_set("manager", OnBattery=True)
    wait(lambda: plan() == "power-saver", 3)
    cli("--plan", "balanced")
    cli("--plan", "power-saver")                 # still saver: restored...
    up_set("manager", OnBattery=False)
    t.ok(wait(lambda: plan() == "balanced", 3), "plug-in restores when the plan is still Power saver")
    up_set("manager", OnBattery=True)
    wait(lambda: plan() == "power-saver", 3)
    cli("--plan", "balanced")                    # the user chose Balanced on battery
    up_set("display", Percentage=18.0)
    time.sleep(0.4)
    t.eq(plan(), "balanced", "saver already on: a user's own plan is not overridden on the next level change")
    up_set("manager", OnBattery=False)
    time.sleep(0.5)
    t.eq((plan(), c.status()["battery_saver"]["active"]), ("balanced", False), "plug-in leaves the user's plan")
    # threshold Never
    cli("--set", "saver_threshold=never")
    up_set("manager", OnBattery=True)
    up_set("display", Percentage=5.0)
    time.sleep(0.6)
    t.eq(plan(), "balanced", "threshold Never: no saver at 5 %")
    rc, _o, _e = cli("--set", "saver_threshold=101")
    t.eq(rc, 1, "saver_threshold=101 refused")
    # raising the threshold above today's level turns it on at once
    cli("--set", "saver_threshold=30")
    t.ok(wait(lambda: plan() == "power-saver", 3), "threshold raised above the level: saver on")
    up_set("manager", OnBattery=False)
    wait(lambda: plan() == "balanced", 3)
    cli("--set", "saver_threshold=20")
    up_set("display", Percentage=80.0)

    # ---- no wake-ups while idle on a laptop either
    time.sleep(0.5)
    n0 = c.ctx_switches(d.pid)
    time.sleep(3)
    t.eq(c.ctx_switches(d.pid) - n0, 0, "laptop idle 3 s: no wake-up")

    # ---- UPower restarts: the handler reads it again
    c.stop(up)
    up = c.upower("--laptop", "--on-battery", "--percent", "60")
    t.ok(wait(lambda: c.status()["power_source"] == "battery", 3), "UPower restarted: state read again")
    c.stop(d)

    # ---- CanSuspend = no: lid Sleep turns the display off instead
    for p in list(c.procs):
        c.stop(p)
    c.procs.clear()
    c.logind("--can-suspend", "no")
    up = c.upower("--laptop", "--percent", "80")
    d = c.daemon()
    cli("--set", "lid=sleep")                   # stored before; not possible now
    close_open("xset dpms force off", "CanSuspend no: lid Sleep -> display off instead")
    t.ok("not possible here" in c.read(os.path.join(c.W, "daemon.log")), "the fallback is logged")
    t.eq(c.read(os.path.join(c.W, "power-calls")), "", "no real power command was called")

    # ---- M-123 #5: opt-in AC <-> Battery Auto-Profile (battery-equipped only, off by default)
    c.stop_all()
    c.procs.clear()
    with open(os.path.join(c.W, "xrandr-rate"), "w") as f:
        f.write("120.00")
    with open(os.path.join(c.W, "ppd-active"), "w") as f:
        f.write("balanced")
    c.logind("--can-suspend", "yes")
    up = c.upower("--laptop", "--percent", "80")
    d = c.daemon()
    t.eq(c.status()["settings"]["ac_battery_auto_profile"], False, "M-123 #5: disabled by default")
    up_set("manager", OnBattery=True)
    time.sleep(0.4)
    t.eq((c.read(os.path.join(c.W, "xrandr-rate")).strip(), plan()), ("120.00", "balanced"),
         "M-123 #5: off by default -> leaves refresh rate and plan alone")
    up_set("manager", OnBattery=False)
    time.sleep(0.3)

    cli("--set", "ac_battery_auto_profile=true")
    up_set("manager", OnBattery=True)
    t.ok(wait(lambda: c.read(os.path.join(c.W, "xrandr-rate")).strip() == "60.00" and plan() == "power-saver", 3),
         "M-123 #5: unplug drops refresh rate to 60.00 Hz and switches to power-saver")
    t.eq(c.status()["auto_profile"]["active"], True, "M-123 #5: auto_profile marked active")
    up_set("manager", OnBattery=False)
    t.ok(wait(lambda: c.read(os.path.join(c.W, "xrandr-rate")).strip() == "120.00" and plan() == "balanced", 3),
         "M-123 #5: plug-in restores saved 120.00 Hz and previous balanced plan")
    t.eq(c.status()["auto_profile"]["active"], False, "M-123 #5: auto_profile cleared on AC")

    # M-110: agent gates refuse real-HOME mutations across CLAUDE / ANTIGRAVITY / AGY markers
    import pwd
    import subprocess
    real_home = pwd.getpwuid(os.getuid()).pw_dir
    for var in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_TEST"):
        env = dict(os.environ, HOME=real_home, **{var: "1"})
        r = subprocess.run(c.RUN + ["--set", "display_off=5"], env=env, capture_output=True, text=True)
        t.eq(r.returncode, 3, "M-110: --set refused on real HOME with " + var, r.stderr)
        r2 = subprocess.run([sys.executable, os.path.join(c.ROOT, "install.py"), "--undo"],
                            env=env, capture_output=True, text=True)
        t.eq(r2.returncode, 3, "M-110: install.py --undo refused on real HOME with " + var, r2.stderr)
finally:
    c.stop_all()
t.finish()
