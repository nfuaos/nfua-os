"""The handler: inhibitor, key actions, timeouts, presentation mode, CLI, guard, idle cost."""
import json
import os
import signal
import time

import common as c
from common import calls, clear_calls, cli, key, wait

import power

t = c.Checks("handler")
try:
    c.logind("--can-suspend", "yes", "--can-hibernate", "na")
    d = c.daemon()

    # ---- the inhibitor
    rows = power.inhibitors()
    mine = [r for r in rows if r["pid"] == d.pid and r["mode"] == "block"]
    keys_row = [r for r in mine if set(r["what"].split(":")) == set(power.KEYS_NEEDED)]
    t.ok(len(keys_row) == 1, "one block inhibitor for exactly the four keys", rows)
    t.eq(keys_row and keys_row[0]["who"], "nfua-power", "inhibitor's who (new name)")
    st = c.status()
    t.eq(st["inhibitor_held"], True, "--status inhibitor_held")
    t.eq(st["handler_pid"], d.pid, "--status handler_pid")
    t.eq(st["power_key_handled_by"], "nfua-power", "--status power key handled by nfua-power")
    t.eq(st["settings"]["button"], "ask", "default button action = ask")
    t.eq(st["settings"]["display_off"], 10, "default display = 10 min")
    t.eq(st["settings"]["sleep_after"], 30, "default sleep = 30 min")
    t.eq(st["plan"], "balanced", "plan from power-profiles-daemon")
    t.eq(st["presentation_mode"], False, "presentation mode off while sleep = 30 min")
    cli("--set", "sleep_after=0", "display_off=0")
    t.ok(wait(lambda: c.status()["presentation_mode"], 2), "sleep = Never -> presentation mode on")
    rows = power.inhibitors()
    t.ok(any(r["what"] == "idle" and r["pid"] == d.pid for r in rows), "idle inhibitor in logind's list")
    t.eq(st["key_devices"], {"5": "Virtual core XTEST keyboard"} if "5" in st["key_devices"] else st["key_devices"],
         "key devices listed")
    t.ok(bool(st["key_devices"]), "a key device is watched")
    t.ok("xset s off -dpms" in calls(), "start: X screen saver and DPMS off (as xfce4-power-manager left them)")

    # ---- actions of the power key (real XTest key presses on the hidden screen)
    def press_with(action, want, keyname="XF86PowerOff", setting="button"):
        rc, out, err = cli("--set", "%s=%s" % (setting, action))
        t.eq(rc, 0, "--set %s=%s" % (setting, action), err)
        time.sleep(1.1)                         # past the 1 s bounce guard
        clear_calls()
        lg = c.read(c.LOGIND)
        key(keyname)
        if want is None:
            time.sleep(0.6)
            t.eq([x for x in calls() if not x.startswith("powerprofilesctl")], [], "%s: %s does nothing" % (keyname, action))
        elif want.startswith("logind:"):
            got = wait(lambda: want[7:] in c.read(c.LOGIND)[len(lg):], 3)
            t.ok(got, "%s: %s -> stand-in logind %s" % (keyname, action, want[7:]), c.read(c.LOGIND)[len(lg):])
        else:
            got = wait(lambda: want in calls(), 3)
            t.ok(got, "%s: %s -> %s" % (keyname, action, want), calls())

    press_with("ask", "nfua-taskbar --shutdown-dialog")
    press_with("shutdown", "shutdown-countdown ")
    t.eq(c.status()["settings"]["display_method"], "dpms", "default display-off way: DPMS")
    press_with("display_off", "xset dpms force off")
    cli("--set", "display_method=brightness")      # the local override (stand-in screen-off-keyonly on PATH)
    press_with("display_off", "screen-off-keyonly ")
    cli("--set", "display_method=dpms")
    press_with("display_off", "xset dpms force off")
    cli("--set", "display_method=brightness")
    press_with("sleep", "logind:Suspend (False,)")
    press_with("nothing", None)
    press_with("ask", "nfua-taskbar --shutdown-dialog", "XF86Sleep", "sleep_button")
    press_with("nothing", None, "XF86Sleep", "sleep_button")

    # bounce guard: two presses 0.2 s apart = one action
    cli("--set", "button=ask")
    time.sleep(1.1)
    clear_calls()
    key("XF86PowerOff")
    time.sleep(0.2)
    key("XF86PowerOff")
    time.sleep(0.8)
    t.eq(calls().count("nfua-taskbar --shutdown-dialog"), 1, "two presses within 1 s: one action")
    st = c.status()
    t.ok(st["presses"] and st["presses"][-1]["action"] == "ask" and st["presses"][-1]["ok"], "press logged in --status")

    # other keys never act
    time.sleep(1.1)
    clear_calls()
    for k in ("a", "Return", "F11", "Escape"):
        key(k)
    time.sleep(0.5)
    t.eq(calls(), [], "ordinary keys: no action")

    # ---- settings checks and exit codes
    rc, out, err = cli("--set", "button=hibernate")
    t.eq(rc, 1, "hibernate refused (CanHibernate = na): exit 1", err)
    t.ok("not possible" in err, "refusal says why", err)
    rc, out, err = cli("--set", "button=explode")
    t.eq(rc, 1, "unknown value: exit 1")
    rc, out, err = cli("--set", "nosuchkey=1")
    t.eq(rc, 1, "unknown key: exit 1")
    rc, out, err = cli("--get")
    t.eq(rc, 2, "--get without a key: exit 2")
    rc, out, err = cli("--bogus")
    t.eq(rc, 2, "unknown option: exit 2")
    rc, out, err = cli("--get", "button")
    t.eq((rc, out.strip()), (0, '"ask"'), "--get button")
    rc, out, err = cli("--set", "display_off=never")
    t.eq(rc, 0, "display_off=never accepted")
    rc, out, err = cli("--keys")
    t.ok(rc == 0 and "button" in out and "sleep_after" in out, "--keys lists the settings")

    # ---- plans (stand-in powerprofilesctl: balanced + power-saver, placeholder driver)
    rc, out, err = cli("--plan")
    p = json.loads(out)
    t.eq((rc, p["active"], p["offered"]), (0, "balanced", ["balanced", "power-saver"]), "--plan lists")
    rc, out, err = cli("--plan", "power-saver")
    t.eq(rc, 0, "--plan power-saver", err)
    t.eq(json.loads(cli("--plan")[1])["active"], "power-saver", "plan changed (stand-in)")
    rc, out, err = cli("--plan", "performance")
    t.eq(rc, 1, "--plan performance: not offered here, exit 1")
    t.ok("not offered" in err, "says not offered", err)
    rc, out, err = cli("--plan", "turbo")
    t.eq(rc, 1, "--plan unknown: exit 1")
    rc, out, err = cli("--plan", "balanced", "x")
    t.eq(rc, 2, "--plan two names: exit 2")
    cli("--plan", "balanced")

    # ---- timeouts (a "minute" is 0.4 s in this run)
    c.stop(d)
    d = c.daemon(env={"NFUA_POWER_MINUTE": "0.4"})
    lg = len(c.read(c.LOGIND))
    clear_calls()
    rc, _o, err = cli("--set", "sleep_after=2")
    t.eq(rc, 0, "sleep_after=2", err)
    t.ok(wait(lambda: "released nfua-power idle" in c.read(c.LOGIND)[lg:], 2), "presentation mode off when a sleep time is set")
    t.ok(wait(lambda: "Suspend (False,)" in c.read(c.LOGIND)[lg:], 4), "idle 0.8 s -> stand-in Suspend")
    st = c.status()
    t.eq(st["idle_fired"]["sleep"] >= 1, True, "idle sleep counted")
    t.eq(st["presentation_mode"], False, "presentation mode false")
    # another program's idle inhibitor stops the idle sleep
    lg = len(c.read(c.LOGIND))
    keeper = __import__("subprocess").Popen(
        ["python3", "-c", "import gi;gi.require_version('Gio','2.0');from gi.repository import Gio,GLib;"
         "b=Gio.bus_get_sync(Gio.BusType.SYSTEM,None);"
         "r,f=b.call_with_unix_fd_list_sync('org.freedesktop.login1','/org/freedesktop/login1','org.freedesktop.login1.Manager',"
         "'Inhibit',GLib.Variant('(ssss)',('idle','video','playing','block')),GLib.VariantType('(h)'),0,3000,None,None);"
         "fd=f.get(0);import time;time.sleep(30)"])
    c.procs.append(keeper)
    wait(lambda: "inhibit video" in c.read(c.LOGIND)[lg:], 3)
    key("a")                                   # input: the idle time starts again
    time.sleep(1.6)
    t.ok("Suspend" not in c.read(c.LOGIND)[lg:], "no sleep while another program holds an idle inhibitor")
    t.ok("holds an idle" in c.read(os.path.join(c.W, "daemon.log")), "the reason is logged")
    c.stop(keeper)
    cli("--set", "sleep_after=0")
    t.ok(wait(lambda: c.status()["presentation_mode"], 2), "presentation mode back with sleep = Never")
    # display off by brightness after 1 "minute"
    clear_calls()
    cli("--set", "display_off=1")
    key("a")
    t.ok(wait(lambda: "screen-off-keyonly " in calls(), 3), "display time -> screen-off-keyonly (brightness way)")
    # display off by DPMS: the X server's own timer
    clear_calls()
    cli("--set", "display_method=dpms")
    t.ok(wait(lambda: any(x.startswith("xset s off +dpms dpms 0 0") for x in calls()), 2), "DPMS way -> xset +dpms with the time", calls())
    cli("--set", "display_off=0")
    t.ok(wait(lambda: "xset s off -dpms" in calls(), 2), "Never -> xset -dpms")
    cli("--set", "display_method=brightness")

    # ---- the settings file changed by someone else: applied
    lg = len(c.read(c.LOGIND))
    from nfua_common import config
    config.merge_write(power.CFG, {"sleep_after": 3})
    t.ok(wait(lambda: "released nfua-power idle" in c.read(c.LOGIND)[lg:], 3), "file edited outside: applied")
    config.merge_write(power.CFG, {"sleep_after": 0})
    wait(lambda: c.status()["presentation_mode"], 3)

    # ---- zero wake-ups while idle
    time.sleep(0.5)
    n0 = c.ctx_switches(d.pid)
    time.sleep(4)
    n1 = c.ctx_switches(d.pid)
    t.eq(n1 - n0, 0, "idle 4 s: no wake-up (context switches of all threads)")

    # ---- xfce4-power-manager still there: the handler leaves the button to it
    xf = __import__("subprocess").Popen([os.path.join(c.TESTS, "bin", "xfce4-power-manager")])
    c.procs.append(xf)
    t.ok(wait(lambda: power.keys_holder(power.inhibitors(), power.XFPM) == xf.pid, 5), "stand-in xfpm holds its inhibitor")
    t.eq(power.xfpm_pids(), [xf.pid], "xfpm found by comm and screen")
    cli("--set", "button=ask")
    time.sleep(1.1)
    clear_calls()
    key("XF86PowerOff")
    time.sleep(0.6)
    t.eq([x for x in calls() if "nfua-taskbar" in x], [], "xfpm running: no second action")
    t.ok("xfpm" in json.dumps(c.status()["presses"][-1]), "press logged as left to xfpm")
    c.stop(xf)

    # ---- crash: logind drops the inhibitor; the guard restarts nfua-power
    lg = len(c.read(c.LOGIND))
    d.send_signal(signal.SIGKILL)
    d.wait()
    t.ok(wait(lambda: "released nfua-power handle-power-key" in c.read(c.LOGIND)[lg:], 3), "killed: logind released the keys")
    clear_calls()
    rc, out, err = cli("--guard", env={"NFUA_POWER_GUARD_DELAY": "0.5"})
    t.eq(rc, 0, "--guard (the unit's stop hook)")
    t.ok(wait(lambda: power.keys_holder(power.inhibitors(), power.WHO), 6), "guard restarted nfua-power and it holds the keys")
    t.ok("restarted nfua-power" in c.read(os.path.join(power.folder("cache"), "guard.log")),
         "guard log line (~/.cache/nfua/power/guard.log)", power.folder("cache"))
    cli("--quit")
    wait(lambda: not power.keys_holder(power.inhibitors(), power.WHO), 5)
    # handler holding: the guard does nothing
    d = c.daemon()
    clear_calls()
    rc, out, err = cli("--guard-check")
    time.sleep(0.5)
    t.eq((rc, [x for x in calls() if "xfce4-power-manager" in x]), (0, []), "guard with the handler holding: nothing")

    # second handler: refuses (one instance), first keeps the keys
    p2 = __import__("subprocess").Popen(c.RUN + ["--daemon"], stderr=__import__("subprocess").DEVNULL)
    t.eq(p2.wait(5), 0, "second handler exits at once")
    t.eq(power.keys_holder(power.inhibitors(), power.WHO), d.pid, "first handler still holds the keys")
    # --quit: clean stop, inhibitor gone
    rc, out, err = cli("--quit")
    t.eq(rc, 0, "--quit")
    t.ok(wait(lambda: d.poll() is not None, 5), "handler ended")
    t.ok(wait(lambda: not power.keys_holder(power.inhibitors(), power.WHO), 3), "inhibitor released on quit")
    rc, out, err = cli("--quit")
    t.eq(rc, 1, "--quit when not running: exit 1")
    st = c.status()
    t.eq((st["running"], st["inhibitor_held"], st["power_key_handled_by"]), (False, False, None), "--status stopped")
    t.ok("poweroff" in (st["power_key_unhandled_means"] or ""), "--status says what an unheld key means")
    t.eq(c.read(os.path.join(c.W, "power-calls")), "", "no real power command was called")
finally:
    c.stop_all()
t.finish()
