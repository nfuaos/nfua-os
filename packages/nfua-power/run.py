#!/usr/bin/env python3
"""nfua-power: Power Options for this shell, and the power-button handler.

    nfua-power                       open Power Options (also: powercfg.cpl)
    nfua-power --page plans|edit|buttons
                                     open a page: the plans, "Change plan settings" (display and
                                     sleep times), "Choose what the power buttons do"
    nfua-power --status              JSON: plan, button actions, times, inhibitor held, handler pid
    nfua-power --get KEY | --set KEY=VALUE [KEY=VALUE ...]
    nfua-power --keys                the settings table (key, values, default, meaning)
    nfua-power --plan [balanced|power-saver|performance]
                                     print or set the power plan (power-profiles-daemon's profile)
    nfua-power --start | --restart   start the handler as the user unit nfua-power.service
                                     (the package: its unit file, `systemctl --user start|restart`)
    nfua-power --quit                stop the handler (the guard then brings xfce4-power-manager
                                     back, unless something else holds the power key)
    nfua-power --daemon              run the handler in this process (the unit's command)
    nfua-power --guard-check         the guard's check (normally run by the unit's stop hook)
    nfua-power --countdown           the built-in "Shutting down in 5 seconds" notice, then logind
                                     PowerOff (the "Shut down" action without a local override)
Exit codes: 0 done, 1 refused / not possible, 2 usage."""

import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import power  # noqa: E402  (puts nfua_common on the path)
import cooling  # noqa: E402
from nfua_common import automation, cli, config, instance, restart  # noqa: E402

UNIT = "nfua-power"                        # fixed unit name (the shell's unit table)
UNIT_DESCRIPTION = "Power button handler"
OLD_UNITS = (power.OLD,) if power.OLD else ()  # names it had before 2026-11-20: stopped when it starts
GUARD_PREFIX = "nfua-power-guard"
GUARD_DESCRIPTION = "Power button guard (short-lived)"
PAGES = ("plans", "edit", "buttons")


def usage(text=None):
    if text:
        print("nfua-power: " + text, file=sys.stderr)
    print(__doc__.split("\n\n", 1)[1].rstrip(), file=sys.stderr)
    return cli.USAGE


def status():
    d = power.daemon_status()
    if d is None:
        c = power.cooling_state()
        st = {"running": False, "pid": None, "settings": power.settings(),
              "cooling": c, "cooling_profile": c.get("profile"),
              "plan_timeouts": power.all_plan_timeouts()}
    else:
        st = d
    st.update(power.outside_state())
    st["handler_pid"] = st.get("pid") if st.get("running") else None
    return st


def plan_cmd(rest):
    if not rest:
        info = power.plans()
        print(json.dumps({"active": info.get("active"), "offered": info.get("offered"),
                          "drivers": info.get("drivers"), "error": info.get("error")}, indent=1))
        return 0 if info.get("active") else 1
    if len(rest) != 1:
        return usage("--plan takes one name")
    why = automation.session_problem()
    if why:
        print("nfua-power --plan: " + why, file=sys.stderr)
        return 3
    ok, text = power.set_plan(rest[0])
    print(("nfua-power: plan %s" if ok else "nfua-power: %s") % text, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


def _write_offline(values):
    raw = config.read(power.CFG) or {}
    merge = dict(values)
    if any(k in power.TIMEOUT_KEYS for k in values):
        new_per = power._clear_active_plan_overrides(raw, values, power.active_plan())
        if new_per is not None:
            merge["plan_timeouts"] = new_per
    config.merge_write(power.CFG, merge)


def _split_plan_timeout_key(key):
    """Parse '<plan>.<timeout_key>' or 'plan_timeouts.<plan>.<timeout_key>' -> (plan, key) or None."""
    parts = key.split(".")
    if len(parts) == 3 and parts[0] == "plan_timeouts":
        parts = parts[1:]
    if len(parts) == 2 and parts[1] in power.TIMEOUT_KEYS:
        p = power.normalize_plan(parts[0])
        if p in power.PLANS:
            return p, parts[1]
    return None


def _handle_special_get(rest):
    if len(rest) != 1:
        return None
    k = rest[0]
    if k == "plan":
        print(json.dumps(power.plans().get("active")))
        return 0
    if k == "cooling_profile":
        print(json.dumps(power.cooling_state().get("profile")))
        return 0
    pt = _split_plan_timeout_key(k)
    if pt:
        plan_name, tkey = pt
        print(json.dumps(power.timeouts_for_plan(plan_name)[tkey]))
        return 0
    return None


def _handle_special_set(rest):
    """Handle plan=..., cooling_profile=..., <plan>.<timeout_key>=... in --set; returns rc or None."""
    if not rest:
        return None
    if len(rest) >= 2 and all("=" in a for a in rest):
        pairs = [a.split("=", 1) for a in rest]
    elif len(rest) == 1 and "=" in rest[0]:
        pairs = [rest[0].split("=", 1)]
    elif len(rest) == 2 and "=" not in rest[0]:
        pairs = [(rest[0], rest[1])]
    else:
        return None

    special_keys = {"plan", "cooling_profile"}
    has_special = any(k in special_keys or _split_plan_timeout_key(k) for k, _ in pairs)
    if not has_special:
        return None

    normal = []
    results = {}
    for k, v in pairs:
        if k == "plan":
            ok, text = power.set_plan(v)
            if not ok:
                print("nfua-power: " + text, file=sys.stderr)
                return 1
            results["plan"] = text
        elif k == "cooling_profile":
            ok, text = cooling.set_platform_profile(v)
            if not ok:
                print("nfua-power: " + text, file=sys.stderr)
                return 1
            results["cooling_profile"] = text
        else:
            pt = _split_plan_timeout_key(k)
            if pt:
                plan_name, tkey = pt
                ok, text = power.send_plan_timeouts(plan_name, {tkey: v})
                if not ok:
                    print("nfua-power: " + text, file=sys.stderr)
                    return 1
                results[k] = power.timeouts_for_plan(plan_name)[tkey]
            else:
                normal.append("%s=%s" % (k, v))
    if normal:
        rc = cli.run_hooks(["--set"] + normal, power.APP, power.KEYS, power.sock(), power.settings,
                           write=lambda k, v: _write_offline({k: v}), write_many=_write_offline)
        if rc != 0:
            return rc
    else:
        print(json.dumps(results if len(results) > 1 else next(iter(results.values()))))
    return 0
def daemon_argv():
    return [sys.executable, os.path.join(HERE, "run.py"), "--daemon"]


def start_packaged(op):
    """The package's handler: its user unit nfua-power.service (/usr/lib/systemd/user, Restart=always,
    started at sign-in before the other residents). --start starts it when it is not running (no gap
    for a running one), --restart restarts it. Then waits for the inhibitor as start() does."""
    verb = "restart" if op == "--restart" else "start"
    try:
        r = subprocess.run(["systemctl", "--user", verb, UNIT + ".service"], capture_output=True, text=True,
                           timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        print("nfua-power: systemctl: %s" % e, file=sys.stderr)
        return 1
    if r.returncode != 0:
        print("nfua-power: systemctl --user %s %s.service: %s" % (verb, UNIT, (r.stderr or r.stdout).strip()),
              file=sys.stderr)
        return 1
    for _ in range(60):                       # up to 6 s for the inhibitor
        d = power.daemon_status(timeout=0.5)
        if d and d.get("inhibitor_held_by_me"):
            print(json.dumps({"started": True, "pid": d.get("pid"), "unit": UNIT}))
            return 0
        time.sleep(0.1)
    print("nfua-power: %s %s.service, but no inhibitor yet" % (verb, UNIT), file=sys.stderr)
    return 1


def start():
    """The handler as a user unit: restarted on a crash (1 s later); every stop runs the guard."""
    props = ["ExecStopPost=%s %s --guard" % (sys.executable, os.path.join(HERE, "run.py")),
             "StartLimitIntervalSec=60", "StartLimitBurst=5"]
    # A copy under an old name holds the lock and the key: stop it first (its own guard still runs and
    # checks a few seconds later; by then the new unit holds the key, as with every --restart).
    for old in OLD_UNITS:
        restart.stop_unit(old)
    ok, detail = restart.start_unit(daemon_argv(), UNIT, restart_on_failure=True,
                                    description=UNIT_DESCRIPTION, properties=props)
    if not ok:
        print("nfua-power: " + detail, file=sys.stderr)
        return 1
    for _ in range(60):                       # up to 6 s for the inhibitor
        d = power.daemon_status(timeout=0.5)
        if d and d.get("inhibitor_held_by_me"):
            print(json.dumps({"started": True, "pid": d.get("pid"), "unit": UNIT}))
            return 0
        time.sleep(0.1)
    print("nfua-power: started (%s) but no inhibitor yet" % detail, file=sys.stderr)
    return 1


def quit_():
    s = power.sock()
    r = instance.ask(s, "QUIT") if os.path.exists(s) else None
    if r is None:
        print("nfua-power: the handler is not running", file=sys.stderr)
        return 1
    return 0 if r.startswith("OK") else 1


def guard_delay():
    try:
        return max(0.5, float(power.env("GUARD_DELAY", "6")))
    except ValueError:
        return 6.0


def guard_command(delay, now=None):
    """The systemd-run line of the short-lived guard timer (numbered: several may be pending)."""
    return ["systemd-run", "--user", "--collect", "--quiet",
            "--unit=%s-%d" % (GUARD_PREFIX, int((now or time.time()) * 1000)),
            "--description=" + GUARD_DESCRIPTION,
            "--on-active=%ds" % int(round(delay)), "--timer-property=AccuracySec=100ms"]


def guard():
    """Run by the unit's ExecStopPost (after EVERY stop, crash or not). A restart can only come
    after this hook ends, so the check itself is scheduled a few seconds later, outside the unit."""
    me = [sys.executable, os.path.join(HERE, "run.py"), "--guard-check"]
    delay = guard_delay()
    if restart.test_file() or power.env("GUARD_DETACHED") == "1":
        subprocess.Popen(["/bin/sh", "-c", 'sleep "$0"; exec "$@"', str(delay)] + me,
                         stdin=subprocess.DEVNULL, start_new_session=True)
        return 0
    cmd = guard_command(delay)
    cmd += ["--setenv=%s=%s" % kv for kv in sorted(os.environ.items())
            if kv[0] in ("DISPLAY", "XAUTHORITY", "HOME", "PATH", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS",
                         "LANG", "NFUA_COMMON")]
    r = subprocess.run(cmd + ["--"] + me, capture_output=True, text=True)
    if r.returncode != 0:                      # no timer: check now (the restart may not have come yet)
        return guard_check()
    return 0


def guard_log(text):
    p = os.path.join(power.folder("cache"), "guard.log")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "a") as f:
        f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), text))


# The guard runs after EVERY stop of the handler, also when the session or the system ends
# (log off, restart, shut down: the user manager stops all units). Starting a unit then is
# refused by systemd ("Transaction ... is destructive (shutdown.target has 'start' job queued
# ...)") and is not needed either: nothing is left to handle a power key for.
ENDING_WORDS = ("exit.target", "shutdown.target", "reboot.target", "poweroff.target", "halt.target",
                "kexec.target", "app.slice", "session.slice", "default.target")


def manager_state():
    """The user manager's state ("running", "degraded", "stopping", ...) or "" when unknown."""
    if restart.test_file():                       # tests: a stand-in value, never the real manager
        return power.env("TEST_MANAGER_STATE", "")
    try:
        r = subprocess.run(["systemctl", "--user", "is-system-running"], capture_output=True, text=True,
                           timeout=3, stdin=subprocess.DEVNULL)
        return r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def preparing_for_shutdown():
    """logind's PreparingForShutdown (restart / power off has begun); None when unknown."""
    try:
        Gio, GLib = power.gio()
        r = power.safe_system_bus().call_sync(
            "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.DBus.Properties", "Get",
            GLib.Variant("(ss)", ("org.freedesktop.login1.Manager", "PreparingForShutdown")),
            GLib.VariantType("(v)"), Gio.DBusCallFlags.NONE, 2000, None)
        return bool(r.unpack()[0])
    except Exception:
        return None


def session_ending():
    """Why nothing should be started now ("" = carry on): the user manager or the system is going down."""
    st = manager_state()
    if st == "stopping":
        return "the user manager is stopping (log off / restart / shut down)"
    if preparing_for_shutdown():
        return "the system is preparing to restart or shut down"
    return ""


def refused_for_ending(detail):
    """systemd refused the start because a stop of the whole session / system is queued."""
    d = detail or ""
    return "is destructive" in d and any(w in d for w in ENDING_WORDS)


def _handler_alive():
    d = power.daemon_status(timeout=0.5)
    return bool(d and d.get("inhibitor_held_by_me"))


def _restart_own_unit(start=None):
    if power.packaged():
        try:
            r = subprocess.run(["systemctl", "--user", "restart", UNIT + ".service"],
                               capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError) as e:
            return False, str(e)
        if r.returncode != 0:
            return False, (r.stderr or r.stdout or "systemctl restart failed").strip()
        return True, "systemctl --user restart %s.service" % UNIT
    start = start or restart.start_unit
    props = ["ExecStopPost=%s %s --guard" % (sys.executable, os.path.join(HERE, "run.py")),
             "StartLimitIntervalSec=60", "StartLimitBurst=5"]
    return start(daemon_argv(), UNIT, restart_on_failure=True, description=UNIT_DESCRIPTION, properties=props)


def start_handler(tries=2, pause=1.0, start=None, sleep=time.sleep, ending=None, holder=None, alive=None):
    """Restart nfua-power's own handler unit (systemctl --user restart / systemd-run).
    Returns (state, detail): state "started" / "ending" / "held" / "failed"."""
    ending = ending or session_ending
    holder = holder or _key_held
    alive = alive or _handler_alive
    detail = ""
    for i in range(max(1, tries)):
        if i:
            sleep(pause)
            why = ending()
            if why:
                return "ending", why
            if holder():
                return "held", "the power key is held again (%s)" % holder()
        ok, detail = _restart_own_unit(start=start)
        if ok:
            for _ in range(30):
                if holder() or alive():
                    return "started", detail
                sleep(0.1)
            detail = "unit restarted, but no inhibitor held"
        elif refused_for_ending(detail):
            return "ending", "systemd refused the start, the session is ending: " + detail
    return "failed", detail


def start_xfpm(tries=3, pause=2.0, start=None, sleep=time.sleep, ending=None, holder=None):
    """Start xfce4-power-manager as its own user unit; tried `tries` times, `pause` s apart (a
    refused transaction can be a passing clash with another job). Stops trying as soon as the
    session turns out to be ending, or someone holds the key after all.
    Returns (state, detail): state "started" / "ending" / "held" / "failed"."""
    start = start or restart.start_unit
    ending = ending or session_ending
    holder = holder or _key_held
    detail = ""
    for i in range(max(1, tries)):
        if i:
            sleep(pause)
            why = ending()
            if why:
                return "ending", why
            if holder():
                return "held", "the power key is held again (%s)" % holder()
        env, donor = restart.session_env()
        if env is None:
            detail = "no desktop session found to take the environment from"
            continue
        ok, detail = start([power.XFPM],
                           "xfce4-power-manager", fixed=False, env=env,
                           description="Xfce power manager (started by the Power Options guard)")
        if ok:
            return "started", detail
        if refused_for_ending(detail):
            return "ending", "systemd refused the start, the session is ending: " + detail
    return "failed", detail


def _key_held():
    rows = power.inhibitors()
    return power.keys_holder(rows, power.WHO_NAMES) or power.keys_holder(rows, power.XFPM) or (
        power.xfpm_pids()[0] if power.xfpm_pids() else None)


def notify(icon, text, urgent=False):
    for d in os.environ.get("PATH", "").split(":"):
        n = os.path.join(d, "notify-send")
        if os.access(n, os.X_OK):
            subprocess.Popen([n] + (["-u", "critical"] if urgent else []) + ["-i", icon, "Power Options", text],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
            return True
    return False


def guard_check(handler=None, xfpm=None, which=shutil.which):
    """Someone must hold the power key. If neither the handler nor xfce4-power-manager does,
    first restart nfua-power's own handler unit; only fall back to xfce4-power-manager if that
    fails and xfce4-power-manager is installed - unless the session/system is ending."""
    rows = power.inhibitors()
    if rows is None:
        guard_log("logind not reachable: nothing done")
        return 1
    if power.keys_holder(rows, power.WHO_NAMES):        # this handler, or one still under its old name
        return 0
    if power.keys_holder(rows, power.XFPM) or power.xfpm_pids():
        return 0
    why = session_ending()
    if why:
        guard_log("handler stopped while %s: nothing started (not needed)" % why)
        return 0
    state, detail = (handler or start_handler)()
    if state == "ending":
        guard_log("handler stopped while the session is ending: nothing started (%s)" % detail)
        return 0
    if state == "held":
        guard_log("handler not holding the power key; before restart, %s" % detail)
        return 0
    if state == "started":
        guard_log("handler not holding the power key: restarted nfua-power: %s" % detail)
        return 0
    if not which(power.XFPM):
        guard_log("handler not holding the power key: nfua-power could not be restarted (%s) and "
                  "xfce4-power-manager is not installed" % detail)
        notify("dialog-warning", "The power button handler stopped and could not be restarted: "
               "the power button now powers off at once. Run: nfua-power --start", urgent=True)
        return 1
    state, detail = (xfpm or start_xfpm)()
    if state == "ending":
        guard_log("handler stopped while the session is ending: nothing started (%s)" % detail)
        return 0
    if state == "held":
        guard_log("handler not holding the power key; before xfce4-power-manager started, %s" % detail)
        return 0
    if state == "started":
        guard_log("handler not holding the power key: started xfce4-power-manager: %s" % detail)
        notify("system-shutdown", "The power button handler stopped. "
               "Xfce Power Manager handles the power button again.")
        return 0
    guard_log("handler not holding the power key: xfce4-power-manager could NOT be started: %s" % detail)
    notify("dialog-warning", "The power button handler stopped and Xfce Power Manager could not be started: "
           "the power button now powers off at once. Run: nfua-power --start", urgent=True)
    return 1


def main(argv):
    if not argv or argv[0].lower() in ("powercfg.cpl", "control", "--page"):
        page = None
        if argv and argv[0] == "--page":
            if len(argv) != 2 or argv[1] not in PAGES:
                return usage("--page takes one of: " + ", ".join(PAGES))
            page = argv[1]
        elif argv and argv[0].lower() == "control":
            if argv[1:] != ["powercfg.cpl"]:
                return usage()
        import ui
        return ui.main(page)
    op, rest = argv[0], argv[1:]
    if op == "--status":
        if rest:
            return usage()
        print(json.dumps(status(), indent=1, ensure_ascii=False))
        return 0
    if op == "--keys":
        print(cli.markdown_table(power.KEYS))
        return 0
    if op == "--plan":
        return plan_cmd(rest)
    if op in ("--get", "--set", "--do"):
        if op in ("--set", "--do"):
            why = automation.session_problem()
            if why:
                print("nfua-power %s: %s" % (op, why), file=sys.stderr)
                return 3
        if op == "--get":
            rc = _handle_special_get(rest)
            if rc is not None:
                return rc
        if op == "--set":
            rc = _handle_special_set(rest)
            if rc is not None:
                return rc
        return cli.run_hooks(argv, power.APP, power.KEYS, power.sock(), power.settings,
                             write=lambda k, v: _write_offline({k: v}), write_many=_write_offline)
    if op == "--daemon":
        import daemon
        return daemon.main()
    if op in ("--start", "--restart"):
        why = automation.session_problem()
        if why:
            print("nfua-power %s: %s" % (op, why), file=sys.stderr)
            return 3
        return start_packaged(op) if power.packaged() else start()
    if op == "--quit":
        why = automation.session_problem()
        if why:
            print("nfua-power --quit: " + why, file=sys.stderr)
            return 3
        return quit_()
    if op == "--guard":
        return guard()
    if op == "--guard-check":
        return guard_check()
    if op == "--countdown":
        import countdown
        return countdown.main()
    if op in ("-h", "--help"):
        print(__doc__)
        return 0
    return usage("unknown option %r" % op)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
