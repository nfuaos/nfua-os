"""The guard: xfce4-power-manager comes back when the handler is gone, but nothing is started
while the session or the system is ending (log off / restart / shut down), and a refused start is
retried. The three refusals in the real guard.log (2026-11-17 / 18 / 19, all at the end of a boot)
are the fixtures."""
import os
import signal
import time

import common as c
from common import calls, clear_calls, cli, wait

import power
import run

REAL = [
    "Failed to start transient service unit: Transaction for xfce4-power-manager-1794881987.service/start is "
    "destructive (exit.target has 'start' job queued, but 'stop' is included in transaction).",
    "Failed to start transient service unit: Transaction for xfce4-power-manager-1794975367.service/start is "
    "destructive (shutdown.target has 'start' job queued, but 'stop' is included in transaction).",
    "Failed to start transient service unit: Transaction for xfce4-power-manager-1795055590.service/start is "
    "destructive (app.slice has 'stop' job queued, but 'start' is included in transaction).",
]
OTHER = "Failed to start transient service unit: Unit xfce4-power-manager-1.service was already loaded or has a fragment file."

t = c.Checks("guard")

# the short-lived guard timer: numbered, neutral prefix, plain description (never run here)
gc = run.guard_command(6, now=1795000000.123)
t.ok("--unit=nfua-power-guard-1795000000123" in gc, "guard unit nfua-power-guard-<ms>", gc)
t.ok("--description=Power button guard (short-lived)" in gc, "guard unit has a plain description", gc)
t.ok("--on-active=6s" in gc and gc[:2] == ["systemd-run", "--user"], "guard: a user timer 6 s later", gc)
t.eq((run.UNIT, run.UNIT_DESCRIPTION, run.OLD_UNITS),
     ("nfua-power", "Power button handler", (power.OLD,) if power.OLD else ()),
     "handler unit name and description from the shell's unit table")


def guard_log():
    return c.read(os.path.join(power.folder("cache"), "guard.log"))


def fake(results):
    seen = []

    def start(argv, unit, **kw):
        seen.append((argv, unit, kw.get("fixed")))
        r = results[min(len(seen), len(results)) - 1]
        return (True, "unit started") if r is True else (False, r)
    return start, seen


try:
    # ---- classifying systemd's refusals
    for i, m in enumerate(REAL):
        t.ok(run.refused_for_ending("systemd-run failed: " + m), "real refusal %d = session ending" % (i + 1))
    t.ok(not run.refused_for_ending(OTHER), "a name clash is not 'ending'")
    t.ok(not run.refused_for_ending("Transaction for x.service/start is destructive (foo.service has 'stop' job queued)"),
         "a clash with an unrelated job is not 'ending'")
    t.ok(not run.refused_for_ending(""), "empty detail is not 'ending'")

    # ---- start_xfpm without the real systemd (fake starter, no sleeping)
    sleeps = []
    never = lambda: ""                          # noqa: E731
    nobody = lambda: None                       # noqa: E731
    st, seen = fake([True])
    t.eq(run.start_xfpm(start=st, sleep=sleeps.append, ending=never, holder=nobody)[0], "started", "started at once")
    t.eq((len(seen), seen[0][0], seen[0][2], sleeps), (1, [power.XFPM], False, []),
         "one start, own unit name with time, no wait")
    st, seen = fake([OTHER, True])
    t.eq(run.start_xfpm(start=st, sleep=sleeps.append, ending=never, holder=nobody)[0], "started",
         "refused once, started on the retry")
    t.eq((len(seen), sleeps), (2, [2.0]), "second try 2 s later")
    for i, m in enumerate(REAL):
        st, seen = fake(["systemd-run failed: " + m])
        r = run.start_xfpm(start=st, sleep=sleeps.append, ending=never, holder=nobody)
        t.eq((r[0], len(seen)), ("ending", 1), "real refusal %d: no retry, reported as ending" % (i + 1))
    st, seen = fake([OTHER])
    flag = []
    r = run.start_xfpm(start=st, sleep=lambda s: flag.append(1), ending=lambda: "stopping" if flag else "",
                       holder=nobody)
    t.eq((r[0], len(seen)), ("ending", 1), "session starts ending between tries: stop trying")
    st, seen = fake([OTHER])
    r = run.start_xfpm(start=st, sleep=lambda s: None, ending=never, holder=lambda: 4242)
    t.eq((r[0], len(seen)), ("held", 1), "handler back between tries (its own restart): nothing more")
    st, seen = fake([OTHER])
    r = run.start_xfpm(tries=3, start=st, sleep=lambda s: None, ending=never, holder=nobody)
    t.eq((r[0], len(seen), r[1]), ("failed", 3, OTHER), "refused every time: failed after 3 tries")

    # ---- the CLI against the stand-in logind (no handler, no xfpm: the key is unheld)
    c.logind()
    t.ok(not power.keys_holder(power.inhibitors(), power.WHO), "nobody holds the key")
    t.eq(run.preparing_for_shutdown(), False, "stand-in logind: PreparingForShutdown false")

    clear_calls()
    n0 = len(guard_log())
    rc, out, err = cli("--guard-check", env={"NFUA_POWER_TEST_MANAGER_STATE": "stopping"})
    time.sleep(0.5)
    t.eq((rc, [x for x in calls() if "xfce4-power-manager" in x or "notify-send" in x]), (0, []),
         "user manager stopping: nothing started, no notification", err)
    t.ok("the user manager is stopping" in guard_log()[n0:] and "nothing started" in guard_log()[n0:],
         "guard.log says why nothing was started", guard_log()[n0:])

    open(os.path.join(c.W, "preparing-for-shutdown"), "w").close()
    t.eq(run.preparing_for_shutdown(), True, "stand-in logind: PreparingForShutdown true")
    clear_calls()
    n0 = len(guard_log())
    rc, out, err = cli("--guard-check")
    time.sleep(0.5)
    t.eq((rc, [x for x in calls() if "xfce4-power-manager" in x]), (0, []), "restart / shut down: nothing started", err)
    t.ok("preparing to restart or shut down" in guard_log()[n0:], "guard.log: restart / shut down", guard_log()[n0:])
    os.unlink(os.path.join(c.W, "preparing-for-shutdown"))

    clear_calls()
    n0 = len(guard_log())
    rc, out, err = cli("--guard-check", env={"NFUA_POWER_TEST_MANAGER_STATE": "running"})
    t.eq(rc, 0, "normal session: --guard-check exit 0", err)
    t.ok(wait(lambda: power.keys_holder(power.inhibitors(), power.WHO), 6),
         "normal session: nfua-power restarted and holds the keys", calls())
    t.ok("restarted nfua-power" in guard_log()[n0:], "guard.log: restarted nfua-power")
    t.eq([x for x in calls() if x.startswith("xfce4-power-manager")], [], "xfce4-power-manager not started when nfua-power restarts")
    cli("--quit")
    wait(lambda: not power.keys_holder(power.inhibitors(), power.WHO), 5)

    # AUD-31: fallback when nfua-power restart fails -> xfpm only if shutil.which finds it
    xfpm_called = []
    n0 = len(guard_log())
    clear_calls()
    rc_miss = run.guard_check(handler=lambda: ("failed", "unit missing"),
                              xfpm=lambda: (xfpm_called.append(1) or ("started", "xfpm")),
                              which=lambda _n: None)
    t.eq((rc_miss, xfpm_called), (1, []), "missing xfce4-power-manager: never tried, exit 1")
    t.ok("not installed" in guard_log()[n0:], "guard.log notes xfce4-power-manager is not installed")
    rc_fb = run.guard_check(handler=lambda: ("failed", "unit missing"),
                            xfpm=lambda: (xfpm_called.append(1) or ("started", "xfpm")),
                            which=lambda _n: "/usr/bin/xfce4-power-manager")
    t.eq((rc_fb, xfpm_called), (0, [1]), "xfce4-power-manager found: fallback tried after handler failed")
finally:
    c.stop_all()
t.finish()
