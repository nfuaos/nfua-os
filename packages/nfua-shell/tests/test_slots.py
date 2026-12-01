#!/usr/bin/env python3
"""Parallel --test runs: claim_slot() in a throwaway cache folder (no real run is touched)."""
import fcntl, os, shutil, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nfua_shell as S
S.KEEP_DISPLAYS = {":99"}      # as a config.toml keep_displays would set it

fails = total = 0


def check(name, ok, detail=""):
    global fails, total
    total += 1
    fails += not ok
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "  (%s)" % detail if not ok else ""))


os.environ["WIN10SHELL_TEST_SLOTS"] = "3"      # the checks below were written for 3 slots (the old default)
with tempfile.TemporaryDirectory() as d:
    S.CACHE = d
    a, why = S.claim_slot(["calc"], False, "calc")
    b, _ = S.claim_slot(["run"], False, "run")
    c, _ = S.claim_slot(["notepad"], False, "notepad")
    check("three runs of different apps get three slots", a and b and c, why)
    x, why = S.claim_slot(["paint"], False, "paint")
    check("a fourth is refused, with the text other chats grep", x is None and why.startswith(S.REFUSED), why)
    check("the refusal names who runs (app, pid, since)", "calc (pid %d" % os.getpid() in why, why)
    c.close()
    x, why = S.claim_slot(["paint"], False, "paint")
    check("a slot is free again once its run ends", x is not None, why)
    x.close()
    y, why = S.claim_slot(["calc"], False, "calc:all")
    check("the same app twice at once is refused", y is None and "same app (calc)" in why, why)
    b.close()
    e, _ = S.claim_slot([S.conflict_key({"id": "explorer"})], False, "explorer")
    dsk, why = S.claim_slot([S.conflict_key({"id": "desktop"})], False, "desktop")
    check("Explorer and Desktop share one key: never at once", e and dsk is None and S.REFUSED in why, why)
    snip, why = S.claim_slot([S.conflict_key({"id": "snip"}, {"shares": "explorer"})], False, "snip:desktop-apps")
    check("a suite that uses the Explorer's code waits for it too", snip is None, why)
    ex, why = S.claim_slot(["taskbar"], True, "taskbar:idle")
    check("an exclusive run waits while others run", ex is None and "exclusive" in why, why)
    a.close(); e.close()
    ex, why = S.claim_slot(["taskbar"], True, "taskbar:idle")
    check("an exclusive run starts when nothing else runs", ex is not None, why)
    z, why = S.claim_slot(["calc"], False, "calc")
    check("while it runs, every new run is refused", z is None and "exclusive run holds" in why, why)
    check("test_running() sees the held slot", S.test_running())
    ex.close()
    check("test_running() is false when all slots are free", not S.test_running())
    with open(os.path.join(d, "test.lock"), "a") as old:
        fcntl.flock(old, fcntl.LOCK_EX)
        z, why = S.claim_slot(["calc"], False, "calc")
        check("a run of the older code (single test.lock) blocks new runs", z is None and "older win10shell" in why, why)
    # first come, first served: a refused request leaves a ticket, newer requests go behind it
    for n in os.listdir(S.slot_dir()):       # (the refusals above left tickets too)
        if n.startswith("waiting-"):
            os.remove(os.path.join(d, "test-slots", n))
    ME, OTHER = os.getpid(), os.getppid()      # two live "waiters" (ticket owners must be alive)
    r1, _ = S.claim_slot(["calc"], False, "calc", ticket=ME)
    ex, why = S.claim_slot(["taskbar"], True, "taskbar:idle", ticket=OTHER)
    check("(the exclusive request is refused while calc runs, and leaves a ticket)", ex is None and
          os.path.exists(os.path.join(d, "test-slots", "waiting-%d.json" % OTHER)), why)
    r2, why = S.claim_slot(["run"], False, "run", ticket=ME)
    check("a newer ordinary request waits behind an older exclusive ticket", r2 is None and "older requests go first" in why, why)
    r1.close()
    ex, why = S.claim_slot(["taskbar"], True, "taskbar:idle", ticket=OTHER)
    check("the exclusive request gets the machine once the running suite ends", ex is not None, why)
    check("its ticket is gone once it got its slot", not os.path.exists(os.path.join(d, "test-slots", "waiting-%d.json" % OTHER)))
    ex.close()
    # an ordinary older request for the same app goes before a newer one; other apps are not held up
    for n in os.listdir(S.slot_dir()):       # (ME's refused "run" request above left a ticket)
        if n.startswith("waiting-"):
            os.remove(os.path.join(d, "test-slots", n))
    h, _ = S.claim_slot(["paint"], False, "paint:all", ticket=123456789)
    p1, _ = S.claim_slot(["paint"], False, "paint:visual (older)", ticket=OTHER)
    time.sleep(0.01)
    h.close()
    p2, why = S.claim_slot(["paint"], False, "paint:theme (newer)", ticket=ME)
    check("a newer request for the same app waits behind the older one", p2 is None and "paint:visual (older)" in why, why)
    c1, why = S.claim_slot(["calc"], False, "calc", ticket=ME)
    check("a request for another app is not held up by it", c1 is not None, why)
    c1.close()
    p1, why = S.claim_slot(["paint"], False, "paint:visual (older)", ticket=OTHER)
    check("the older request gets its slot first", p1 is not None, why)
    p1.close()
    for n in os.listdir(S.slot_dir()):
        if n.startswith("waiting-"):
            os.utime(os.path.join(d, "test-slots", n), (0, 0))      # stale: its waiter stopped retrying
    p2, why = S.claim_slot(["paint"], False, "paint:theme", ticket=ME)
    check("a stale ticket (retry loop gone quiet) is ignored", p2 is not None, why)
    p2.close()
    for n in os.listdir(S.slot_dir()):
        if n.startswith("waiting-"):
            os.remove(os.path.join(d, "test-slots", n))
    # a waiter killed while it waits (SIGKILL): its ticket never blocks and is removed at the next read
    import signal, subprocess
    h, _ = S.claim_slot(["paint"], False, "paint:all", ticket=123456788)
    victim = subprocess.Popen(["sleep", "60"])
    v, _ = S.claim_slot(["paint"], False, "paint:visual (will die)", ticket=victim.pid)
    vt = os.path.join(d, "test-slots", "waiting-%d.json" % victim.pid)
    check("(the waiter's request is refused and leaves a ticket)", v is None and os.path.exists(vt))
    victim.send_signal(signal.SIGKILL)
    victim.wait()
    h.close()
    n, why = S.claim_slot(["paint"], False, "paint:theme (newer)", ticket=ME)
    check("a dead waiter's older ticket does not block a newer request", n is not None, why)
    check("and its ticket file is removed", not os.path.exists(vt))
    n.close()
    for f in os.listdir(S.slot_dir()):
        if f.startswith("waiting-"):
            os.remove(os.path.join(d, "test-slots", f))

    # per-suite slots: a suite of a running run waits for its slot (inside run_all's job loop), then gets it
    import threading, io, contextlib, types
    real_run_suite = S.run_suite
    log = []                                   # (event, label, time)
    lk = threading.Lock()

    def fake_suite(app, t, log_dir, cwd=None, env=None):
        label = "%s:%s" % (app["id"], t["name"])
        with lk:
            log.append(("start", label, time.time()))
        if t.get("boom"):
            raise RuntimeError("stand-in runner failure")
        time.sleep(t.get("sleep", 0.3))
        with lk:
            log.append(("end", label, time.time()))
        return {"app": app["id"], "suite": t["name"], "ok": True, "rc": 0, "timed_out": False, "passed": 1, "failed": 0,
                "seconds": 0, "log": os.path.join(log_dir, label), "failing": [], "leftover_xvfb": [], "left_behind": [],
                "real_bus": [], "real_bus_maybe": [], "crashes": [], "root_refused": [], "root_refused_ok": 0,
                "root_allowed": 0, "broken": [], "note": "", "snapshots": [], "isolation": []}
    S.run_suite = fake_suite

    def app(i, *suites):
        return {"id": i, "dir": i, "path": d, "test": [dict(name=n, **kw) for n, kw in suites]}

    def run(apps, jobs, todo=None):
        log.clear()
        todo = todo or [(a, t) for a in apps for t in a["test"]]
        args = types.SimpleNamespace(jobs=jobs, first_slot=None, live_tree=False, force=True, json=False, tree_dirs=set())
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = S.run_all(apps, {}, S.job_order(todo, jobs), args, d, [], [], None)
        return rc, buf.getvalue()

    def most_at_once(events):
        n = top = 0
        for ev, _l, _t in sorted(events, key=lambda e: (e[2], e[0] == "start")):
            n += 1 if ev == "start" else -1
            top = max(top, n)
        return top

    def overlap(events, x, y):
        sx = [e[2] for e in events if e[1] == x and e[0] == "start"][0]; ex_ = [e[2] for e in events if e[1] == x and e[0] == "end"][0]
        sy = [e[2] for e in events if e[1] == y and e[0] == "start"][0]; ey = [e[2] for e in events if e[1] == y and e[0] == "end"][0]
        return sx < ey and sy < ex_

    S.SLOT_RETRY, S.SLOT_WAIT_LIMIT = 0.2, 1.0
    h, _ = S.claim_slot(["paint"], False, "paint:all (other run)")
    rc, out = run([app("paint", ("visual", {}))], 1)
    check("a suite of a run waits (WAIT line) and gives up after the limit (NOT RUN)", "WAIT" in out and
          "same app (paint)" in out and "NOT RUN  no test slot" in out and not log, out)
    S.SLOT_WAIT_LIMIT = 10
    threading.Timer(0.6, h.close).start()
    rc, out = run([app("paint", ("visual", {}))], 1)
    check("it starts as soon as the other run's suite of the same app ends", [e[1] for e in log] == ["paint:visual"] * 2, out)
    check("no ticket of the run is left behind", not [n for n in os.listdir(S.slot_dir()) if n.startswith("waiting-")])

    # --jobs N: a multi-app run fans out, every slot rule kept
    many = [app("a", ("one", {}), ("two", {})), app("b", ("one", {})), app("c", ("one", {})), app("e", ("one", {})),
            app("f", ("one", {}))]
    t0 = time.time()
    rc, out = run(many, 1)
    t_seq = time.time() - t0
    check("--jobs 1: one suite at a time, in order", most_at_once(log) == 1 and [e[1] for e in log if e[0] == "start"] ==
          ["a:one", "a:two", "b:one", "c:one", "e:one", "f:one"], log)
    t0 = time.time()
    rc, out = run(many, 3)
    t_par = time.time() - t0
    check("--jobs 3: three suites at once", most_at_once(log) == 3, log)
    check("--jobs 3: never two suites of one app at once", not overlap(log, "a:one", "a:two"), log)
    check("--jobs 3: faster than one at a time", t_par < t_seq * 0.75, "%.2f s vs %.2f s" % (t_par, t_seq))
    check("--jobs 3: every suite ran once, results in apps.toml order", rc == 0 and out.count("PASS ") >= 6 and
          "TOTAL: 6 checks passed, 0 failed; 6 of 6 suites ok" in out, out)
    os.environ["WIN10SHELL_TEST_SLOTS"] = "2"
    rc, out = run(many, 4)
    check("--jobs above the slot count: never more suites than test slots", most_at_once(log) == 2, log)
    os.environ["WIN10SHELL_TEST_SLOTS"] = "3"
    ex = [app("a", ("one", {"sleep": 0.4})), app("b", ("idle", {"exclusive": True, "sleep": 0.2})),
          app("c", ("one", {"sleep": 0.4})), app("e", ("one", {"sleep": 0.4}))]
    rc, out = run(ex, 3)
    starts = [e[1] for e in log if e[0] == "start"]
    check("--jobs: the run's exclusive suite goes after its other suites", starts[-1] == "b:idle", starts)
    check("--jobs: and alone (nothing of the run beside it)", not any(overlap(log, "b:idle", x) for x in ("a:one", "c:one", "e:one")), log)
    # another run tests app b: the job loop does not stop there, b waits, later apps go on
    h, _ = S.claim_slot(["b"], False, "b:all (other run)")
    threading.Timer(0.8, h.close).start()
    rc, out = run([app("b", ("one", {})), app("c", ("one", {})), app("e", ("one", {}))], 3)
    starts = [e[1] for e in log if e[0] == "start"]
    check("--jobs: a suite whose app another run tests waits; later apps start meanwhile",
          "WAIT" in out and starts[-1] == "b:one" and set(starts[:2]) == {"c:one", "e:one"}, (starts, out))
    # no room (other runs hold every slot): nothing of the run jumps the queue
    hs = [S.claim_slot([k], False, k + " (other run)")[0] for k in ("x", "y", "z")]
    threading.Timer(0.6, lambda: [x.close() for x in hs]).start()
    rc, out = run([app("b", ("one", {})), app("c", ("one", {}))], 2)
    check("--jobs: while every slot is busy the run waits, first suite first", "all 3 test slots are busy" in out and
          [e[1] for e in log if e[0] == "start"][0] == "b:one", out)
    rc, out = run([app("t", ("xfce", {"locks": ["agents"]})), app("dsk", ("all", {"locks": ["agents"]})), app("c", ("one", {}))], 3)
    check("--jobs: suites of different apps with one `locks` name never overlap", not overlap(log, "t:xfce", "dsk:all") and
          overlap(log, "t:xfce", "c:one"), log)
    h, _ = S.claim_slot(S.conflict_keys({"id": "t"}, {"locks": ["agents"]}), False, "t:xfce (other run)")
    x, why = S.claim_slot(S.conflict_keys({"id": "dsk"}, {"locks": "agents"}), False, "dsk:all")
    check("a `locks` name also holds between runs", x is None and "same app (agents)" in why, why)
    h.close()
    rc, out = run([app("b", ("one", {"boom": True})), app("c", ("one", {}))], 2)
    check("--jobs: a runner error is a not-ok suite, the others still run", rc == 1 and "FAIL" in out and
          "stand-in runner failure" in out and "c:one" in [e[1] for e in log], out)
    check("the run's slots are all free afterwards", not S.slot_holders())
    S.run_suite = real_run_suite
    S.SLOT_RETRY, S.SLOT_WAIT_LIMIT = 15, 3 * 3600

    # light suites: above test_slots only light ones, never above test_slots_light
    heavy = [S.claim_slot(["h%d" % i], False, "h%d" % i, slots=6, light_slots=8)[0] for i in range(6)]
    x, why = S.claim_slot(["h7"], False, "h7", slots=6, light_slots=8)
    check("6 heavy suites: a 7th heavy one waits", all(heavy) and x is None and "all 6 test slots" in why, why)
    l1, why1 = S.claim_slot(["l1"], False, "l1", slots=6, light_slots=8, light=True)
    l2, why2 = S.claim_slot(["l2"], False, "l2", slots=6, light_slots=8, light=True)
    l3, why3 = S.claim_slot(["l3"], False, "l3", slots=6, light_slots=8, light=True)
    check("light suites take slots 7 and 8, a 9th waits", l1 and l2 and l3 is None and "8 for light" in why3, (why1, why2, why3))
    for f in heavy + [l1, l2]:
        f.close()
    for n in os.listdir(S.slot_dir()):
        if n.startswith("waiting-"):
            os.remove(os.path.join(d, "test-slots", n))

    # test_config(): apps.toml test_slots, the override, the caps
    saved = os.environ.pop("WIN10SHELL_TEST_SLOTS")
    cfg = S.test_config()
    check("apps.toml says test_slots = 6, test_slots_light = 8", (cfg["slots"], cfg["light"]) == (6, 8) and
          "apps.toml" in cfg["source"], cfg)
    os.environ["WIN10SHELL_TEST_SLOTS"] = "12"
    cfg = S.test_config()
    check("never 12 at once: an override above the cap is held at %d" % S.HEAVY_MAX, cfg["slots"] == S.HEAVY_MAX and cfg["light"] <= S.LIGHT_MAX, cfg)
    os.environ["WIN10SHELL_TEST_SLOTS"] = saved

    # orphan check (report only): an Xvfb under a running slot's run, one with its mark, one of nobody
    holders = [{"pid": 4242}]
    servers = [{"pid": 10, "name": "Xvfb", "display": 101}, {"pid": 11, "name": "Xvfb", "display": 102},
               {"pid": 12, "name": "Xvfb", "display": 103}, {"pid": 13, "name": "Xvfb", "display": 99}]
    chains = {10: [9, 4242, 1], 11: [1], 12: [1], 13: [1]}
    envs = {11: {"W10SHELL_SUITE": "4242-calc-all-1700000000"}, 12: {"W10SHELL_SUITE": "777-calc-all-1700000000"}}
    found = S.orphan_xvfb(servers, holders, ancestors_of=lambda p: chains[p], env_of=lambda p: envs.get(p, {}))
    cfgdir = tempfile.mkdtemp(prefix="w10cfg-")
    cfg = os.path.join(cfgdir, "config.toml")
    check("user config: none -> no kept display", S.user_config(cfg).get("keep_displays", []) == [])
    open(cfg, "w").write('keep_displays = [":99", "101"]\n')
    check("user config: keep_displays read", S.user_config(cfg)["keep_displays"] == [":99", "101"])
    open(cfg, "w").write('keep_displays = [":99"\n')
    check("user config: a broken file counts as none", S.user_config(cfg) == {})
    shutil.rmtree(cfgdir)
    check("orphan check: only the Xvfb of no running slot is listed (not :99)", len(found) == 1 and found[0].startswith("Xvfb pid 12 (:103"), found)

    # isolation notes (listed only)
    n = S.isolation_note({"pid": 5, "name": "Xvfb"}, {}, "", [], x_display=1)
    check("isolation: an X server below :100 is named", n and ":1 " in n[0], n)
    n = S.isolation_note({"pid": 6, "name": "dbus-daemon"}, {"XDG_RUNTIME_DIR": "/run/user/%d" % os.getuid()}, "", [])
    check("isolation: a private bus with the real runtime folder is named", n and "real one" in n[0], n)
    n = S.isolation_note({"pid": 7, "name": "app"}, {"DISPLAY": ":105", "HOME": "/tmp/x", "XDG_RUNTIME_DIR": "/tmp/x/run",
                                                      "QT_NO_XDG_DESKTOP_PORTAL": "1"}, "qt", [45123])
    check("isolation: a sandboxed Qt program on :105 with an ephemeral port is fine", n == [], n)
    n = S.isolation_note({"pid": 8, "name": "app"}, {"DISPLAY": ":0", "HOME": S.HOME}, "qt", [8080])
    check("isolation: Qt on :0, no portal switch, real HOME, fixed port are each named", len(n) == 4, n)
    n = S.isolation_note({"pid": 9, "name": "app"}, {"DISPLAY": ":0", "QT_QPA_PLATFORM": "offscreen", "HOME": "/tmp/h"}, "qt", [])
    check("isolation: an offscreen Qt program may inherit DISPLAY=:0", n == [], n)
    n = S.isolation_note({"pid": 10, "name": "app"}, {"DISPLAY": ":0.0", "QT_QPA_PLATFORM": "xcb", "HOME": "/tmp/h"}, "qt", [],
                         plugin="offscreen")
    check("isolation: a Qt program that switched to offscreen inside itself (plugin mapped) is not named", n == [], n)
    n = S.isolation_note({"pid": 11, "name": "app"}, {"DISPLAY": ":0", "QT_QPA_PLATFORM": "offscreen",
                          "QT_NO_XDG_DESKTOP_PORTAL": "1", "HOME": "/tmp/h"}, "qt", [], plugin="xcb")
    check("isolation: the mapped xcb plugin wins over QT_QPA_PLATFORM=offscreen in its start-up environment",
          any("on DISPLAY :0" in x for x in n), n)
    n = S.isolation_note({"pid": 12, "name": "app"}, {"DISPLAY": ":0", "QT_QPA_PLATFORM": "offscreen:configfile=/x.json",
                          "HOME": "/tmp/h"}, "qt", [])
    check("isolation: offscreen with plugin options counts as offscreen", n == [], n)
    # --dry-run: the slot timeline of a run
    todo = [({"id": "calc"}, {"name": "all"}), ({"id": "desktop"}, {"name": "all"}),
            ({"id": "taskbar"}, {"name": "idle", "exclusive": True})]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        S.slot_plan(todo, held=[{"what": "explorer:regress", "keys": ["explorer+desktop"], "exclusive": False}])
    out = buf.getvalue()
    check("dry run: an app with a free key would not wait", [l for l in out.splitlines() if l.startswith("calc:all")][0].endswith(" -"), out)
    check("dry run: Desktop waits for a running Explorer suite (shared key)", "explorer:regress (same key)" in out, out)
    check("dry run: an exclusive suite waits for every running suite", "EXCLUSIVE" in out and "every running suite (1)" in out, out)
    os.environ["WIN10SHELL_TEST_SLOTS"] = "1"
    p, _ = S.claim_slot(["calc"], False, "calc")
    q, why = S.claim_slot(["run"], False, "run")
    check("$WIN10SHELL_TEST_SLOTS=1 = one run at a time", p and q is None and "1 test slots" in why, why)
    p.close()
    # --wait: the first suite waits in line instead of being refused
    os.environ["WIN10SHELL_TEST_SLOTS"] = "3"
    held, _ = S.claim_slot(["calc"], False, "calc:all")
    now, lines, sleeps = [1000.0], [], []
    def fake_sleep(sec):
        sleeps.append(sec)
        now[0] += sec
        if now[0] - 1000 >= 400 and held and not held.closed:
            held.close()                        # the other run's calc suite ends after ~6.7 min
    got, why = S.wait_in_line(["calc"], False, "calc:all", False, "%d.0" % os.getpid(), 90,
                              say=lambda t, **k: lines.append(t), sleep=fake_sleep, clock=lambda: now[0])
    waits = [l for l in lines if " WAIT " in l]
    check("--wait: the run gets the slot once the same app's suite ends (no refusal)", got is not None and why is None, why)
    check("--wait: one WAIT line at once and one every 5 min, not every retry",
          len(waits) == 2 and "0 of at most 90 min" in waits[0] and "same app (calc)" in waits[0], lines)
    check("--wait: a START line says how long it waited", lines and "START" in lines[-1] and "after 6 min" in lines[-1], lines)
    check("--wait: it retries every SLOT_RETRY s", sleeps and set(sleeps) == {S.SLOT_RETRY}, sleeps[:3])
    tickets = [n for n in os.listdir(S.slot_dir()) if n.startswith("waiting-%d." % os.getpid())]
    check("--wait: no ticket left once it runs", not tickets, tickets)
    got.close()
    blocker, _ = S.claim_slot(["calc"], False, "calc:all")
    seen = []
    def peek_sleep(sec):
        now[0] += sec
        seen.append(S.waiting_tickets(S.slot_dir()).get("%d.0" % os.getpid()))
    now[0], lines = 5000.0, []
    got, why = S.wait_in_line(["calc"], False, "calc:all", False, "%d.0" % os.getpid(), 2,
                              say=lambda t, **k: lines.append(t), sleep=peek_sleep, clock=lambda: now[0])
    check("--wait: it keeps its first-come ticket while it waits", seen and all(t and t["first"] == seen[0]["first"] for t in seen), seen[:2])
    check("--wait MIN: gives up after MIN minutes with the usual refusal text",
          got is None and why.startswith(S.REFUSED) and "gave up after 2 min in line: --wait 2" in why, why)
    S.drop_tickets(os.getpid())
    blocker.close()
# SIGTERM to a run (a chat's timeout / task stop): its suites stop with it, nothing runs on unslotted
import subprocess
probe = r"""
import os, signal, subprocess, sys, time
sys.path.insert(0, sys.argv[1])
import nfua_shell as S
S.stop_on_signals()
p = subprocess.Popen(["sleep", "300"], start_new_session=True)
S.SUITE_GROUPS.add(p.pid)
print(p.pid, flush=True)
try:
    while True:
        time.sleep(0.1)
except S.Stopped:
    S.stop_suites()
    sys.exit(143)
"""
pr = subprocess.Popen([sys.executable, "-c", probe, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))],
                      stdout=subprocess.PIPE, text=True)
child = int(pr.stdout.readline())
os.kill(pr.pid, 15)
rc = pr.wait(timeout=20)
gone = False
for _ in range(50):
    try:
        os.kill(child, 0)
    except ProcessLookupError:
        gone = True
        break
    time.sleep(0.1)
check("SIGTERM to a run stops its suites (no suite left running without its slot)", gone, "child %d" % child)
check("SIGTERM surfaces as Stopped (a KeyboardInterrupt)", rc == 143 and issubclass(S.Stopped, KeyboardInterrupt), rc)
if not gone:
    os.kill(child, 9)
print("%d passed, %d failed" % (total - fails, fails))
sys.exit(1 if fails else 0)
