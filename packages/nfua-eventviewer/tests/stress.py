#!/usr/bin/env python3
"""Crash / stability stress for the Event Viewer and the tray watcher (real processes).

    tests/stress.sh [--quick] [--only close,signals,second,watcher,burst,leak,vacuum,dialogs]

Runs inside the shared hidden harness (private Xvfb, private D-Bus + runtime folder, throwaway HOME),
with private settings and data folders, PYTHONDEVMODE=1 and -X faulthandler.  Every run is checked for: exit code, Python
tracebacks / fatal errors on stderr, new lines in the error log, and evtread helpers left running
after their parent is gone.  The watcher parts use a synthetic JSONL stream (no journal writes).
"""

import json
import os
import random
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(line_buffering=True)
QUICK = "--quick" in sys.argv
ONLY = set(sys.argv[sys.argv.index("--only") + 1].split(",")) if "--only" in sys.argv else None
# Started by tests/stress.sh inside the shared harness (nfua_hidden): private Xvfb,
# private D-Bus with its own runtime folder, throwaway HOME, clean-up also on its time limit.
DISPLAY = os.environ.get("DISPLAY", "")
if DISPLAY in ("", ":0", ":0.0") or not os.environ.get("W"):
    sys.exit("stress.py runs only inside the hidden harness: tests/stress.sh")
TMP = tempfile.mkdtemp(prefix="evtv-stress-", dir=os.environ.get("TMPDIR"))
FAILS, CHECKS = [], 0
BAD_WORDS = ("Traceback", "Fatal Python error", "Segmentation fault", "Aborted", "core dumped",
             "wrapped C/C++ object", "QThread: Destroyed", "Bus error")
import libpath  # noqa: E402,F401
from nfua_common import paths  # noqa: E402
ERRLOG_DIR = paths.cache_dir("eventviewer")


def check(cond, what):
    global CHECKS
    CHECKS += 1
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


def want(name):
    return ONLY is None or name in ONLY


def env(**extra):
    e = dict(os.environ)
    e.update({"DISPLAY": DISPLAY, "QT_QPA_PLATFORM": "xcb", "QT_SCALE_FACTOR": "2", "PYTHONDEVMODE": "1",
              "NFUA_EVENTVIEWER_CONFIG": os.path.join(TMP, "viewer.json"),
              "NFUA_EVENTVIEWER_DATA": os.path.join(TMP, "data"),
              "NFUA_EVENTVIEWER_WATCHER_CONFIG": os.path.join(TMP, "watcher.json")})
    e.pop("QT_SCREEN_SCALE_FACTORS", None)
    e.update(extra)
    return e


def evtread_pids():
    """evtread helpers whose parent is no Event Viewer / watcher any more (reparented = orphaned)."""
    out = set()
    for p in os.listdir("/proc"):
        if p.isdigit():
            try:
                with open(f"/proc/{p}/comm") as f:
                    if f.read().strip() != "evtread":
                        continue
                with open(f"/proc/{p}/stat") as f:
                    ppid = int(f.read().rsplit(")", 1)[1].split()[1])
                with open(f"/proc/{ppid}/cmdline", "rb") as f:
                    parent = f.read()
                if b"python" not in parent:
                    out.add(int(p))
            except (OSError, ValueError):
                pass
    return out


def errlog_sizes():
    sizes = {}
    for n in ("eventviewer-error.log", "watcher-error.log"):
        try:
            sizes[n] = os.path.getsize(os.path.join(ERRLOG_DIR, n))
        except OSError:
            sizes[n] = 0
    return sizes


def new_errlog_text(before):
    text = ""
    for n, size in before.items():
        try:
            with open(os.path.join(ERRLOG_DIR, n), encoding="utf-8", errors="replace") as f:
                f.seek(size)
                text += f.read()
        except OSError:
            pass
    return text


class Run:
    """One viewer/watcher process; result() waits and inspects it."""

    def __init__(self, args, extra_env=None):
        self.before_helpers = evtread_pids()
        self.before_log = errlog_sizes()
        cmd = [sys.executable, "-X", "faulthandler"] + args
        self.p = subprocess.Popen(cmd, env=env(**(extra_env or {})), stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, start_new_session=True)
        self.t0 = time.time()

    def signal(self, sig):
        """To the Python process itself."""
        self._term(sig)

    def _term(self, sig):
        for pid in [self.p.pid] + self._children(self.p.pid):
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as f:
                    if b"python" in f.read().split(b"\0")[0]:
                        os.kill(pid, sig)
            except OSError:
                pass

    @staticmethod
    def _children(pid):
        out = []
        for p in os.listdir("/proc"):
            if p.isdigit():
                try:
                    with open(f"/proc/{p}/stat") as f:
                        if int(f.read().rsplit(")", 1)[1].split()[1]) == pid:
                            out.append(int(p))
                except (OSError, ValueError, IndexError):
                    pass
        return out

    def result(self, timeout=30):
        # wait for the process itself, not for EOF on its output: D-Bus services it activated
        # (a11y registry on the private bus) inherit the pipe and outlive it
        try:
            rc = self.p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            rc = "timeout"
        try:
            os.killpg(self.p.pid, signal.SIGKILL)       # whatever it left in its session
        except ProcessLookupError:
            pass
        out, _ = self.p.communicate()
        self.dt = time.time() - self.t0
        time.sleep(0.4)
        orphans = evtread_pids() - self.before_helpers
        bad = [w for w in BAD_WORDS if w in out]
        log = new_errlog_text(self.before_log)
        return rc, out, orphans, bad, log


def summarize(name, results):
    n = len(results)
    rcs = [r[0] for r in results]
    ok_rc = sum(1 for rc in rcs if rc == 0)
    orphans = sum(len(r[2]) for r in results)
    bad = [(i, r[3], r[1][-1500:]) for i, r in enumerate(results) if r[3] or r[4].strip()]
    check(ok_rc == n, f"{name}: {ok_rc}/{n} runs exited cleanly (exit codes {sorted(set(map(str, rcs)))})")
    check(orphans == 0, f"{name}: no evtread left behind ({orphans} orphans)")
    check(not bad, f"{name}: no tracebacks / fatal errors / error-log lines" +
          (f" -- first: {bad[0][1]} {bad[0][2][-600:]!r}" if bad else ""))
    for r in results:
        for pid in r[2]:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def viewer(log, **kw):
    return Run([os.path.join(ROOT, "eventviewer.py"), log], extra_env=kw)


# ---------------------------------------------------------------- scenarios
def close_paths():
    delays = [0, 5, 20, 50, 100, 200, 300, 500, 800, 1200] if not QUICK else [0, 50, 300, 1000]
    for log in ("application", "system", "admin", "kernel"):
        res = []
        for d in delays:
            r = viewer(log, EVENTVIEWER_AUTOCLOSE_MS=str(d))
            res.append(r.result())
        summarize(f"close while loading {log} ({len(delays)} delays 0-{delays[-1]} ms)", res)
    res = [viewer(log, EVENTVIEWER_AUTOCLOSE_MS="3500").result() for log in ("application", "system")]
    summarize("close while following live (after full load)", res)


def signal_paths():
    for sig, name in ((signal.SIGTERM, "SIGTERM"), (signal.SIGINT, "SIGINT (Ctrl+C)"), (signal.SIGHUP, "SIGHUP")):
        res = []
        for d in ([0.05, 0.15, 0.3, 0.6, 1.0, 2.0] if not QUICK else [0.1, 1.0]):
            r = viewer(random.choice(["application", "system", "kernel"]))
            time.sleep(d)
            r.signal(sig)
            res.append(r.result(timeout=15))
        summarize(f"viewer {name} at random moments", res)


def second_launch():
    res = []
    for _ in range(4 if not QUICK else 2):
        a = viewer("system", EVENTVIEWER_AUTOCLOSE_MS="700")
        time.sleep(0.62)
        b = viewer("system", EVENTVIEWER_AUTOCLOSE_MS="900")
        res += [a.result(), b.result()]
    summarize("second launch while the first is closing (same settings file)", res)
    try:
        json.load(open(os.path.join(TMP, "viewer.json")))
        good = True
    except (OSError, ValueError):
        good = False
    check(good and not [n for n in os.listdir(TMP) if n.endswith(".tmp")],
          "settings file intact, no temp files left")


def dialogs_cancelled():
    code = r'''
import os, sys, time
sys.path.insert(0, %r)
from PyQt6.QtWidgets import QApplication, QDialog, QInputDialog, QMessageBox
app = QApplication([])
import crashlog; crashlog.install("eventviewer")
import eventviewer as EV, dialogs as D, journal as J
from nfua_common.qt import filedialog as FD
w = EV.EventViewer({}, "system"); w.show()
t = time.time()
while not (w.session and w.session.store.history_done) and time.time() - t < 30:
    app.processEvents(); time.sleep(0.01)
def pump(n=20):
    for _ in range(n): app.processEvents(); time.sleep(0.005)
for _ in range(3):
    d = D.FilterDialog(w.session.filter, "System", ["a", "b"], ["Kernel"], w); d.show(); pump(); d.reject(); pump()
    r = D.RangeDialog(None, None, w); r.show(); pump(); r.reject()
    w.find_dialog(); pump(); w.find_dlg.close(); pump()
    w.event_properties(); pump(); w.props_dlg.close(); w.props_dlg.step(1); pump()
    lp = D.LogPropertiesDialog(w.session.spec, w.session.store, "", w); lp.show(); pump(); lp.reject()
    FD.ask = lambda *a, **k: FD.Result(via="qt", cancelled=True)
    QInputDialog.getText = staticmethod(lambda *a, **k: ("", False))
    w.save_all(); w.save_selected(); w.open_saved(); w.create_custom_view(); pump()
    d = D.FilterDialog(w.session.filter, "System", [], [], w); d.when.setCurrentIndex(6)
    D.RangeDialog.exec = lambda self: QDialog.DialogCode.Rejected
    d._when_changed(6); d.reject()
    w._fill_boot_menu(w.boot_menu); w.boot_menu.close()
print("DIALOGS-DONE", flush=True)
w.close(); app.quit(); os._exit(0)
''' % ROOT
    r = Run(["-c", code])
    rc, out, orphans, bad, log = r.result(timeout=60)
    check(rc == 0 and "DIALOGS-DONE" in out and not bad and not log.strip(),
          "every dialog cancelled mid-way (x3): no errors" + (f" -- {out[-800:]!r}" if bad or log.strip() else ""))


def rapid_and_leak():
    code = r'''
import os, sys, time, threading, random
sys.path.insert(0, %r)
from PyQt6.QtWidgets import QApplication
app = QApplication([])
import crashlog; crashlog.install("eventviewer")
import eventviewer as EV, journal as J
w = EV.EventViewer({}, "system"); w.show()
def pump(s):
    t = time.time()
    while time.time() - t < s: app.processEvents(); time.sleep(0.002)
def rss():
    return int(open("/proc/self/statm").read().split()[1]) * 4096 / 2**20
pump(2)
w._load_units = lambda: None
keys = ["system", "security", "setup", "admin", "kernel", "application", "root", "folder:main"]
units = [k for k in w.items if k.startswith("unit:")][:20]
samples = []
random.seed(7)
for i in range(%d):
    k = random.choice(keys + units)
    w.select_key(k)
    pump(random.choice([0, 0.003, 0.02, 0.1]))
    if w.session and random.random() < 0.3:
        f = J.Filter(); f.levels = {random.choice([1, 2, 3, 4])}
        w.apply_filter(f)
        w._header_clicked(random.randrange(5))
    if i %% 50 == 0:
        pump(1.5)
        samples.append((i, round(rss()), threading.active_count(), len(w.sessions), sum(s.store.n for s in w.sessions.values()) // 1000))
pump(3)
samples.append(("end", round(rss()), threading.active_count(), len(w.sessions), sum(s.store.n for s in w.sessions.values()) // 1000))
import gc, ctypes
gc.collect()
dead = sum(1 for o in gc.get_objects() if isinstance(o, EV.LogSession) and o not in w.sessions.values())
ctypes.CDLL("libc.so.6").malloc_trim(0)
print("SAMPLES", samples, flush=True)
print("DEAD", dead, round(rss()), flush=True)
w.close(); app.quit(); os._exit(0)
''' % (ROOT, 120 if QUICK else 400)
    r = Run(["-c", code])
    rc, out, orphans, bad, log = r.result(timeout=600)
    line = next((l for l in out.splitlines() if l.startswith("SAMPLES")), "SAMPLES []")
    samples = eval(line[8:])
    check(rc == 0 and not bad and not log.strip() and samples,
          f"rapid log switching ({120 if QUICK else 400} switches + filters/sorts): no errors" +
          (f" -- {out[-800:]!r}" if bad or log.strip() else ""))
    dl = next((l for l in out.splitlines() if l.startswith("DEAD")), "DEAD -1 0").split()
    if len(samples) > 3:
        threads = max(s[2] for s in samples)
        print(f"     (step, RSS MB, threads, open logs, k events cached) every 50 switches: {samples}")
        check(dl[1] == "0", f"no dropped log stays in memory ({dl[1]} alive); RSS after trim {dl[2]} MB "
                            f"for {samples[-1][4]}k cached events")
        check(threads <= 2 + 2 * 8 + 6, f"threads stay bounded (max {threads})")
    check(not orphans, f"no evtread left after the switching run ({len(orphans)})")


def vacuum():
    """Journal files deleted (vacuum) while the viewer reads them."""
    import glob
    import shutil
    files = sorted(glob.glob("/var/log/journal/*/user-1000@*.journal"), key=os.path.getsize)[-3:]
    d = os.path.join(TMP, "journal-copy")
    os.makedirs(d, exist_ok=True)
    copies = []
    for f in files:
        c = os.path.join(d, os.path.basename(f))
        shutil.copy(f, c)
        copies.append(c)
    code = r'''
import os, sys, time
sys.path.insert(0, %r)
from PyQt6.QtWidgets import QApplication
app = QApplication([])
import crashlog; crashlog.install("eventviewer")
import eventviewer as EV
w = EV.EventViewer({}, "kernel"); w.show()
w.add_saved(%r)
t = time.time(); removed = False
while time.time() - t < 8:
    app.processEvents(); time.sleep(0.005)
    if not removed and w.session and w.session.store.n > 0:
        for f in %r: os.remove(f)
        removed = True
s = w.session
print("VACUUM", s.store.n, s.store.history_done, s.error, flush=True)
for i in range(0, s.store.n, max(s.store.n // 50, 1)):
    w.info_for(i) if False else None
w.view.setCurrentIndex(w.model.index(min(5, w.model.rowCount() - 1), 0)); w.show_details()
w.close(); app.quit(); os._exit(0)
''' % (ROOT, copies, copies)
    r = Run(["-c", code])
    rc, out, orphans, bad, log = r.result(timeout=60)
    line = next((l for l in out.splitlines() if l.startswith("VACUUM")), "")
    check(rc == 0 and not bad and not log.strip() and line,
          f"journal files deleted while being read: no crash ({line.strip()})" +
          (f" -- {out[-600:]!r}" if bad or log.strip() else ""))


def watcher_cfg(**kw):
    cfg = {"inbox_levels": ["critical"], "ignore_selftest": False, "ignore_automation_sessions": False, "notify_critical": False,
           "inbox_per_hour": 100000, "dedup_minutes": 10, "context_delay_seconds": 1}
    cfg.update(kw)
    os.makedirs(os.path.join(TMP, "data"), exist_ok=True)
    with open(os.path.join(TMP, "watcher.json"), "w") as f:
        json.dump(cfg, f)


def wait_watcher_ready(timeout=20):
    """PID of a watcher that started after now and has caught up (saved its state)."""
    lockf = os.path.join(TMP, "data", "watcher.lock")
    statef = os.path.join(TMP, "data", "watcher-state.json")
    t = time.time()
    while time.time() - t < timeout:
        try:
            with open(lockf) as f:
                pid = int(f.read().strip())
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                alive = b"watcher.py" in f.read()
            if alive and os.path.getmtime(statef) >= t - 0.05:
                return pid
        except (OSError, ValueError):
            pass
        time.sleep(0.1)
    return None


_BURST_PRIO = {"emerg": 0, "alert": 1, "crit": 2, "err": 3, "warning": 4, "notice": 5, "info": 6, "debug": 7}
_BURST_RT = 0
STRESS_JOURNAL = os.path.join(TMP, "watcher-journal.jsonl")


def _watcher_env(**extra):
    e = {"EVENTVIEWER_EVTREAD": os.path.join(HERE, "fake_evtread.py"),
         "EVENTVIEWER_FAKE_JOURNAL": STRESS_JOURNAL}
    e.update(extra)
    return e


def burst(tag, n, words=True, prio="crit"):
    """n events at once via synthetic JSONL (each a different template when words=True)."""
    global _BURST_RT
    pnum = _BURST_PRIO.get(prio, 2)
    base_rt = max(_BURST_RT + 1, int(time.time() * 1_000_000))
    rows = []
    for i in range(n):
        w = "".join(random.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(10)) if words else "same"
        rt = base_rt + i
        rows.append(json.dumps({"rt": rt, "prio": pnum, "source": tag,
                                "message": f"stress {w} failure number {i}"}))
    _BURST_RT = base_rt + n
    with open(STRESS_JOURNAL, "a", encoding="utf-8") as f:
        f.write("\n".join(rows) + "\n")


def watcher_paths():
    import shutil
    wp = os.path.join(ROOT, "watcher.py")
    data = os.path.join(TMP, "data")
    open(STRESS_JOURNAL, "w").close()
    # quit during start-up
    watcher_cfg()
    res = []
    for d in ([0.05, 0.2, 0.5, 1.0, 2.0] if not QUICK else [0.1, 1.0]):
        r = Run([wp], extra_env=_watcher_env())
        time.sleep(d)
        r.signal(signal.SIGTERM)
        res.append(r.result(timeout=15))
    summarize("watcher SIGTERM during start-up", res)
    # --quit while busy writing the inbox, then the next start finishes the job
    shutil.rmtree(data, ignore_errors=True)
    open(STRESS_JOURNAL, "w").close()
    watcher_cfg()
    tag = f"eventviewer-selftest-stress{random.randrange(1 << 30)}"
    r = Run([wp], extra_env=_watcher_env(EVENTVIEWER_WATCHER_LOG="1"))
    check(wait_watcher_ready() is not None, "watcher started (private data)")
    n_events = 60 if QUICK else 150
    burst(tag, n_events)
    time.sleep(3.0)
    t = time.time()
    subprocess.run([sys.executable, wp, "--quit"], env=env(**_watcher_env()))
    rc, out, orphans, bad, log = r.result(timeout=20)
    quit_s = time.time() - t
    inbox = os.path.join(data, "inbox")
    written = len([x for x in os.listdir(inbox) if x.endswith(".json")]) if os.path.isdir(inbox) else 0
    st = json.load(open(os.path.join(data, "watcher-state.json")))
    pend = len(st.get("pending_inbox", []))
    check(rc == 0 and not bad and not log.strip() and not orphans,
          f"watcher --quit while writing the inbox: clean exit in {quit_s:.1f} s" +
          (f" -- {out[-800:]!r}" if bad or log.strip() else ""))
    tmps = [x for x in os.listdir(inbox) if x.endswith(".tmp")] if os.path.isdir(inbox) else []
    check(written + pend == n_events and not tmps,
          f"nothing lost: {written} written + {pend} kept for the next start = {n_events}, no temp files")
    r = Run([wp], extra_env=_watcher_env())
    t = time.time()
    while time.time() - t < 120:
        written = len([x for x in os.listdir(inbox) if x.endswith(".json")])
        if written >= n_events:
            break
        time.sleep(0.5)
    time.sleep(1)
    r.signal(signal.SIGTERM)
    rc, out, orphans, bad, log = r.result(timeout=20)
    check(written == n_events and rc == 0 and not bad and not orphans,
          f"next start writes the kept events: {written}/{n_events} in the inbox")
    # SIGINT / SIGHUP while idle
    for sig, name in ((signal.SIGINT, "SIGINT"), (signal.SIGHUP, "SIGHUP")):
        r = Run([wp], extra_env=_watcher_env())
        wait_watcher_ready()
        time.sleep(0.5)
        r.signal(sig)
        res = [r.result(timeout=15)]
        summarize(f"watcher {name}", res)
    # second start while one runs: exits at once, first unaffected
    r = Run([wp], extra_env=_watcher_env())
    pid = wait_watcher_ready()
    r2 = Run([wp], extra_env=_watcher_env())
    rc2, out2, _, bad2, _ = r2.result(timeout=15)
    alive = pid is not None and os.path.exists(f"/proc/{pid}")
    r.signal(signal.SIGTERM)
    r.result(timeout=15)
    check(rc2 == 0 and not bad2 and alive, "second watcher exits at once, first keeps running")


def watcher_burst():
    import shutil
    wp = os.path.join(ROOT, "watcher.py")
    data = os.path.join(TMP, "data")
    shutil.rmtree(data, ignore_errors=True)
    open(STRESS_JOURNAL, "w").close()
    watcher_cfg(inbox_per_hour=12, ignore_automation_sessions=True)
    tag = f"eventviewer-selftest-burst{random.randrange(1 << 30)}"
    r = Run([wp], extra_env=_watcher_env())
    pid = wait_watcher_ready()

    def stat():
        with open(f"/proc/{pid}/status") as f:
            s = f.read()
        rss = int(s.split("RssAnon:")[1].split()[0]) // 1024
        thr = int(s.split("Threads:")[1].split()[0])
        with open(f"/proc/{pid}/stat") as f:
            cpu = sum(int(x) for x in f.read().rsplit(")", 1)[1].split()[11:13])
        return rss, thr, cpu

    r0 = stat()
    total = 0
    t = time.time()
    rounds = 2 if QUICK else 3
    for k in range(rounds):
        burst(tag, 1000, words=(k % 2 == 0), prio=random.choice(["crit", "err"]))
        total += 1000
        time.sleep(1.0)
    st_file = os.path.join(data, "watcher-state.json")
    seen_all = False
    while time.time() - t < 120:
        try:
            st = json.load(open(st_file))
        except (OSError, ValueError):
            st = {}
        time.sleep(1)
        r1 = stat()
        if r1[2] == stat()[2]:
            seen_all = True
            break
    t_proc = time.time() - t
    r1 = stat()
    time.sleep(10)
    r2 = stat()
    r.signal(signal.SIGTERM)
    rc, out, orphans, bad, log = r.result(timeout=20)
    print(f"     {total} events: RSS {r0[0]} -> {r1[0]} -> {r2[0]} MB (anon), threads {r0[1]} -> {r1[1]}, "
          f"CPU {(r1[2] - r0[2]) / 100:.1f} s for the burst, {(r2[2] - r1[2])} ticks in 10 s idle after")
    check(seen_all and rc == 0 and not bad and not log.strip() and not orphans,
          f"watcher takes {total} events in bursts and quits cleanly (settled after {t_proc:.0f} s)" +
          (f" -- {out[-600:]!r}" if bad or log.strip() else ""))
    check(r1[0] - r0[0] < 60 and r1[1] <= r0[1] + 2, "watcher memory / threads bounded after the burst")
    check(r2[2] - r1[2] <= 10, "back to idle after the burst")


def main():
    t0 = time.time()
    for name, fn in (("close", close_paths), ("signals", signal_paths), ("second", second_launch),
                     ("dialogs", dialogs_cancelled), ("vacuum", vacuum), ("leak", rapid_and_leak),
                     ("watcher", watcher_paths), ("burst", watcher_burst)):
        if want(name):
            t = time.time()
            fn()
            print(f"  [{name}: {time.time() - t:.0f} s]")
    print(f"\n{CHECKS - len(FAILS)}/{CHECKS} checks passed in {time.time() - t0:.0f} s (temp {TMP})")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
