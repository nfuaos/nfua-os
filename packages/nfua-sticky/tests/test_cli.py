"""The command line and the one process, on a hidden screen with a private bus: --new / --notes /
--restore / --quit / --list --json / --status / --set, the hand-over to the running copy, the
Claude gate (front end and socket), notes kept after a hard crash, the tray entry keeping the
process alive (stand-in tray host) and the process leaving when nothing is open."""
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_sticky import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
from nfua_common import automation, instance  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
from nfua_sticky import APP, store  # noqa: E402

t = Checks("cli")
RUN = [sys.executable, os.path.join(HERE, "run.py")]
SOCK = instance.socket_path(APP)
ENV = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
CLAUDE = dict(ENV, CLAUDE_CLI_TEST="1")
ANTIGRAVITY = dict(ENV, ANTIGRAVITY_AGENT="1")
AGY = dict(ENV, AGY_ACCOUNT="work")
UNIT_ENV = dict(ENV, NFUA_STICKY_UNIT="nfua-sticky-tray")   # as inside the fixed unit: runs here
procs = []


def _orphan_run(cmd, env, timeout=30):
    """Run CMD detached from this agent-owned test runner tree (ppid=1) so peer_gate
    parent-chain checks see a clean desktop caller rather than tests/all.sh's shell."""
    r, w = os.pipe()
    p1 = os.fork()
    if p1 == 0:
        os.close(r)
        p2 = os.fork()
        if p2 == 0:
            try:
                res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
                payload = json.dumps([res.returncode, res.stdout, res.stderr]).encode()
            except Exception as exc:
                payload = json.dumps([1, "", str(exc)]).encode()
            with os.fdopen(w, "wb") as f:
                f.write(payload)
            os._exit(0)
        os.close(w)
        os._exit(0)
    os.close(w)
    os.waitpid(p1, 0)
    chunks = []
    with os.fdopen(r, "rb") as f:
        while True:
            b = f.read(65536)
            if not b:
                break
            chunks.append(b)
    return tuple(json.loads(b"".join(chunks).decode()))


def run(*args, env=None):
    if env is None:
        return _orphan_run(RUN + list(args), ENV, timeout=30)
    r = subprocess.run(RUN + list(args), env=env, capture_output=True, text=True, timeout=30)
    return r.returncode, r.stdout, r.stderr


def ask_clean(sock, line, timeout=3):
    _rc, out, _err = _orphan_run(
        [sys.executable, "-c",
         "import sys; sys.path.insert(0, %r); from nfua_sticky import wire; "
         "from nfua_common import instance; print(instance.ask(%r, %r, timeout=%r))"
         % (HERE, sock, line, timeout)],
        ENV, timeout=timeout + 10)
    return out.strip()


def start(*args, env=None):
    p = subprocess.Popen(RUN + list(args), env=env or ENV, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    procs.append(p)
    return p


def wait(cond, secs=10.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


def status():
    rc, out, _e = run("--status")
    return json.loads(out) if rc == 0 else {}


def files():
    try:
        return sorted(f for f in os.listdir(store.notes_dir()) if f.endswith(".json"))
    except OSError:
        return []


def up():
    return instance.ask(SOCK, "PING", timeout=1) == "OK"


def gone(p):
    try:
        p.wait(10)
        return True
    except subprocess.TimeoutExpired:
        return False


def empty_start():
    rc, out, _e = run("--list", "--json")
    t.eq(rc, 0, "--list --json with no notes")
    t.eq(json.loads(out)["notes"], [], "no notes")
    st = status()
    t.eq((st.get("running"), st.get("saved_notes")), (False, 0), "--status when not running")
    rc, _o, err = run("--list")
    t.eq(rc, 2, "--list needs --json")
    rc, _o, err = run("--bogus")
    t.eq(rc, 2, "unknown argument")


def claude_gate():
    for label, g_env in (("CLAUDE", CLAUDE), ("ANTIGRAVITY_AGENT", ANTIGRAVITY), ("AGY_ACCOUNT", AGY)):
        rc, _o, err = run("--new", "from " + label, env=g_env)
        t.eq(rc, 1, "--new refused in %s session" % label)
        t.ok(store.GATE_TEXT in err, "with the reason (%s)" % label, err)
        for args in (("--set", "tray=false"), ("--restore",), ("--notes",), ()):
            rc, _o, _e = run(*args, env=g_env)
            t.eq(rc, 1, "refused in %s session: %s" % (label, " ".join(args) or "plain start"))
    t.eq(files(), [], "nothing written")
    t.ok(not up(), "nothing started")
    for label, g_env in (("CLAUDE", CLAUDE), ("ANTIGRAVITY_AGENT", ANTIGRAVITY), ("AGY_ACCOUNT", AGY)):
        rc, _o, _e = run("--list", "--json", env=g_env)
        t.eq(rc, 0, "--list --json allowed in %s session" % label)
        rc, _o, _e = run("--get", "colour", env=g_env)
        t.eq(rc, 0, "--get allowed in %s session" % label)


def restore_nothing():
    from nfua_common import restart
    restart.test_calls(clear=True)
    # Default tray=true with 0 open notes must exit 0 without starting Qt or the tray unit (M-191).
    rc, _o, _e = run("--set", "tray=true")
    t.eq(rc, 0, "--set tray=true")
    t0 = time.monotonic()
    rc, _o, _e = run("--restore")
    t.eq(rc, 0, "--restore with tray=true and 0 notes exits 0")
    t.ok(not up() and instance.lock_pid(APP) is None and not restart.test_calls(),
         "...starts no tray process or unit", restart.test_calls())
    t.ok(time.monotonic() - t0 < 5, "...and is quick")
    # Closed and deleted notes also count as 0 open notes.
    store.notes_dir(create=True)
    closed_n = store.new_note("closed note")
    closed_n["open"] = False
    del_n = store.new_note("deleted note")
    del_n["deleted"] = time.time()
    for n in (closed_n, del_n):
        with open(store.note_path(n["id"]), "w", encoding="utf-8") as f:
            json.dump(n, f)
    rc, _o, _e = run("--restore")
    t.eq(rc, 0, "--restore with tray=true and only closed/deleted notes exits 0")
    t.ok(not up() and instance.lock_pid(APP) is None and not restart.test_calls(),
         "...starts nothing when 0 open notes", restart.test_calls())
    # restore=false with an open note also exits 0 and starts nothing.
    open_n = store.new_note("open note")
    open_n["open"] = True
    with open(store.note_path(open_n["id"]), "w", encoding="utf-8") as f:
        json.dump(open_n, f)
    run("--set", "restore=false")
    rc, _o, _e = run("--restore")
    t.eq(rc, 0, "--restore with restore=false exits 0")
    t.ok(not up() and instance.lock_pid(APP) is None and not restart.test_calls(),
         "...starts nothing when restore=false", restart.test_calls())
    run("--set", "restore=true")
    for n in (closed_n, del_n, open_n):
        os.remove(store.note_path(n["id"]))
    rc, _o, _e = run("--set", "tray=false")
    t.eq(rc, 0, "--set tray=false")
    t0 = time.monotonic()
    rc, _o, _e = run("--restore")
    t.eq(rc, 0, "--restore with nothing to bring back")
    t.ok(not up() and instance.lock_pid(APP) is None, "...starts nothing")
    t.ok(time.monotonic() - t0 < 5, "...and is quick")


def notes_and_handover():
    p = start("--new", "first line\nsecond line")
    t.ok(wait(up), "--new starts the process")
    t.ok(wait(lambda: status().get("visible_notes") == 1), "one note shown")
    rc, _o, _e = run("--new", "another")
    t.eq(rc, 0, "a second --new goes to the running copy")
    t.ok(wait(lambda: status().get("visible_notes") == 2), "two notes shown")
    t.eq(len([q for q in procs if q.poll() is None]), 1, "still one process")
    rc, out, _e = run("--list", "--json", env=CLAUDE)
    lst = json.loads(out)
    t.eq(sorted(n["title"] for n in lst["notes"]), ["another", "first line"], "--list --json from the running copy")
    t.ok(all(n["open"] for n in lst["notes"]), "both open")
    for label, g_env in (("CLAUDE", CLAUDE), ("ANTIGRAVITY_AGENT", ANTIGRAVITY), ("AGY_ACCOUNT", AGY)):
        r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); from nfua_sticky import wire; "
                            "from nfua_common import instance; print(instance.ask(%r, 'NEW\\tsneaky', timeout=3))"
                            % (HERE, SOCK)], env=g_env, capture_output=True, text=True, timeout=20)
        t.ok(r.stdout.startswith("ERR") and store.GATE_TEXT in r.stdout,
             "socket: NEW from %s client refused" % label, r.stdout)
    r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); from nfua_sticky import wire; "
                        "from nfua_common import instance; print(instance.ask(%r, 'STATUS', timeout=3)[:1])"
                        % (HERE, SOCK)], env=CLAUDE, capture_output=True, text=True, timeout=20)
    t.eq(r.stdout.strip(), "{", "socket: STATUS from a Claude client answered")
    t.eq(len(files()), 2, "two note files")
    rc, _o, _e = run("--notes")
    t.eq(rc, 0, "--notes to the running copy")
    t.ok(wait(lambda: status().get("list", {}).get("visible")), "the notes list is shown")
    pid = instance.lock_pid(APP)
    t.eq(pid, p.pid, "the lock names the process")
    os.kill(pid, signal.SIGKILL)               # a hard crash (by pid, our own child)
    t.ok(gone(p), "the process is gone")
    texts = sorted(store.load(f[:-5])["text"] for f in files())
    t.eq(texts, ["another", "first line\nsecond line"], "after a crash every note is still on disk")


def restore_and_quit():
    p = start("--restore", env=UNIT_ENV)
    t.ok(wait(up), "--restore starts when notes were open")
    t.ok(wait(lambda: status().get("visible_notes") == 2), "both notes come back")
    st = status()
    geo = {n["id"]: n["geometry"] for n in st["notes"]}
    t.ok(all(g[2] == 600 for g in geo.values()), "at 200 %: 600 px wide", geo)
    rc, out, _e = run("--quit")
    t.eq((rc, json.loads(out)["stopped"]), (0, True), "--quit")
    t.ok(gone(p), "the process ended")
    t.eq(p.returncode, 0, "cleanly")
    saved = {d["id"]: d for d in store.load_all()[0]}
    t.ok(all(d["open"] for d in saved.values()), "quit keeps the notes open for the next start")
    t.eq({k: d["geometry"] for k, d in saved.items()}, geo, "place and size saved")


def restore_through_unit():
    """The sign-in start hands over to the fixed unit nfua-sticky-tray with the plain description
    (restart helper in test mode: recorded, started detached) and ends; the copy in the unit runs."""
    from nfua_common import restart
    from nfua_sticky import unit
    t.ok(unit.in_unit_cgroup("0::/user.slice/user-1000.slice/user@1000.service/app.slice/nfua-sticky-tray.service"),
         "cgroup: the fixed unit")
    t.ok(unit.in_unit_cgroup("0::/user.slice/user@1000.service/app.slice/nfua-sticky-tray-1763600000.service"),
         "cgroup: its fallback name")
    t.ok(not unit.in_unit_cgroup("0::/user.slice/user@1000.service/app.slice/xfce4-session.service")
         and not unit.in_unit_cgroup("0::/user.slice/session-2.scope")
         and not unit.in_unit_cgroup("0::/app.slice/nfua-sticky-tray-x.service"), "cgroup: not ours")
    restart.test_calls(clear=True)
    t0 = time.monotonic()
    rc, _o, err = run("--restore")
    t.eq(rc, 0, "--restore (sign-in) hands over and ends", err)
    t.ok(time.monotonic() - t0 < 8, "...quickly")
    starts = [c for c in restart.test_calls() if c["op"] == "start"]
    t.eq(len(starts), 1, "one unit start recorded", starts)
    c = starts[0] if starts else {}
    t.eq(c.get("unit"), "nfua-sticky-tray", "fixed unit name, no number")
    t.eq(c.get("description"), "Sticky Notes (tray)", "plain description")
    t.ok(c.get("argv", [])[-1:] == ["--restore"] and c.get("argv", [""])[-2].endswith("run.py"),
         "the unit runs --restore of this tree", c.get("argv"))
    t.ok("NFUA_STICKY_UNIT" in c.get("env", []) and not any(automation.is_marker(k) for k in c.get("env", [])),
         "unit environment: the marker, no agent vars")
    cmd = " ".join(c.get("command", []))
    t.ok("--unit=nfua-sticky-tray " in cmd and "--description=Sticky Notes (tray)" in cmd
         and "KillMode=process" in cmd, "systemd-run line", cmd)
    t.ok(wait(up) and wait(lambda: status().get("visible_notes") == 2), "the copy in the unit brings both notes back")
    pid = instance.lock_pid(APP)
    t.ok(pid is not None, "it holds the lock")
    rc, _o, _e = run("--restore")
    t.eq(rc, 0, "a second --restore goes to the running copy")
    t.eq([c for c in restart.test_calls() if c["op"] == "start"], starts, "...no second unit start")
    t.eq(instance.lock_pid(APP), pid, "...same process")
    rc, out, _e = run("--quit")
    t.eq((rc, json.loads(out)["stopped"]), (0, True), "--quit ends the unit's copy")
    t.ok(all(d["open"] for d in store.load_all()[0]), "notes kept open")
    restart.test_calls(clear=True)


def signals_end_quickly():
    """A unit restart sends SIGTERM to a process whose loop sleeps in C (no focused note, so
    no cursor blink; tray entry on, nothing open): it must still end at once."""
    p = start("--restore", env=UNIT_ENV)
    t.ok(wait(up) and wait(lambda: status().get("visible_notes") == 2), "started with both notes")
    time.sleep(1.0)
    t0 = time.monotonic()
    os.kill(p.pid, signal.SIGTERM)               # our own child, by pid
    ended = gone(p)
    took = time.monotonic() - t0
    t.ok(ended and took < 2.0, "SIGTERM with notes open: ends in %.2f s (< 2 s)" % took)
    t.eq(p.returncode, 0, "cleanly")
    saved = store.load_all()[0]
    t.ok(len(saved) == 2 and all(d["open"] for d in saved), "notes kept open for the next start")
    t.eq(sorted(d["text"] for d in saved), ["another", "first line\nsecond line"], "texts intact")
    run("--set", "tray=true")                    # no tray host on this bus: the icon is not built
    for sig in (signal.SIGTERM, signal.SIGINT):
        p = start("--restore", env=UNIT_ENV)
        t.ok(wait(up) and wait(lambda: status().get("visible_notes") == 2), "started for %s" % sig.name)
        ask_clean(SOCK, "CLOSEALL", timeout=3)
        t.ok(wait(lambda: status().get("visible_notes") == 0) and p.poll() is None,
             "every note closed, the tray setting keeps it running")
        time.sleep(3.0)                          # the loop falls asleep: nothing at all to do
        t0 = time.monotonic()
        os.kill(p.pid, sig)
        ended = gone(p)
        took = time.monotonic() - t0
        t.ok(ended and took < 2.0, "%s on an idle tray-only process: ends in %.2f s (< 2 s)" % (sig.name, took))
        t.eq(p.returncode, 0, "cleanly")
        saved = store.load_all()[0]
        t.eq(sorted(d["text"] for d in saved), ["another", "first line\nsecond line"], "texts intact")
        for d in saved:                          # open again for the next round
            d["open"] = True
            store.save(d)
    run("--set", "tray=false")


def tray_keeps_running():
    log = os.path.join(os.environ.get("W", "/tmp"), "sni.log")
    w = subprocess.Popen([sys.executable, os.path.join(os.environ["NFUA_COMMON"], "nfua_common", "testing",
                                                       "fake_sni_watcher.py"), log],
                         env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(w)
    time.sleep(0.8)
    run("--set", "tray=true")
    p = start("--restore", env=UNIT_ENV)
    t.ok(wait(up), "started with the tray entry on")
    t.ok(wait(lambda: status().get("tray_shown"), 8), "the tray entry is registered")
    t.ok(wait(lambda: os.path.exists(log) and os.path.getsize(log) > 0, 5), "the tray host saw it")
    ask_clean(SOCK, "CLOSEALL", timeout=3)
    t.ok(wait(lambda: status().get("visible_notes") == 0), "every note closed")
    time.sleep(0.5)
    t.ok(p.poll() is None and up(), "the tray entry keeps the process running")
    t.ok(all(not d["open"] for d in store.load_all()[0]), "closed notes are marked closed")
    rc, _o, _e = run("--set", "tray=false")
    t.eq(rc, 0, "--set tray=false to the running copy")
    t.ok(gone(p), "with no note open and the tray off it leaves")
    rc, _o, _e = run("--restore")
    t.ok(rc == 0 and not up(), "--restore: no open note, tray off: nothing starts")
    w.terminate()
    w.wait(5)


try:
    for fn in (empty_start, claude_gate, restore_nothing, notes_and_handover, restore_and_quit, restore_through_unit, signals_end_quickly, tray_keeps_running):
        t.section(fn)
finally:
    for q in procs:
        if q.poll() is None:
            q.kill()
            q.wait(5)
sys.exit(t.finish())
