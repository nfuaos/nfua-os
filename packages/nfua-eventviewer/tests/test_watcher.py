#!/usr/bin/env python3
"""Tray watcher tests with synthetic journal entries (stand-in JSONL stream), in a private data
folder and settings: never writes to the real systemd journal.

    python3 tests/test_watcher.py     (offscreen.setup() inside: never a real screen; or via tests/all.sh)
"""

import os as _os
import pwd as _pwd
import sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
import libpath  # noqa: E402,F401  (the shared library)
from nfua_common.testing import offscreen as _offscreen  # noqa: E402
_offscreen.setup(app="nfua-eventviewer")   # Qt offscreen, forced; throwaway HOME: never :0
import json
import threading
import os
import random
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="evtv-watch-", dir=os.environ.get("TMPDIR"))
FAKE_J = os.path.join(TMP, "fake_journal.jsonl")
open(FAKE_J, "w").close()
os.environ["EVENTVIEWER_FAKE_JOURNAL"] = FAKE_J
os.environ["EVENTVIEWER_EVTREAD"] = os.path.join(HERE, "fake_evtread.py")
os.environ["NFUA_EVENTVIEWER_DATA"] = os.path.join(TMP, "data")
os.environ["NFUA_EVENTVIEWER_WATCHER_CONFIG"] = os.path.join(TMP, "watcher.json")
os.environ["NFUA_EVENTVIEWER_CONFIG"] = os.path.join(TMP, "viewer.json")
sys.stdout.reconfigure(line_buffering=True)

SECRET = "zq8Xv2LmN4pR7tY1wK9sB3dF6hJ0cE5u"          # stands in for the HA token file
TAG = f"eventviewer-selftest-{random.randrange(1 << 30)}"
HOOK_OUT = os.path.join(TMP, "hook.txt")
with open(os.path.join(TMP, "secret"), "w") as f:
    f.write(SECRET + "\n")
with open(os.path.join(TMP, "hook.sh"), "w") as f:
    f.write(f'#!/bin/sh\necho "$1" >> {HOOK_OUT}\n')
os.chmod(os.path.join(TMP, "hook.sh"), 0o755)
with open(os.environ["NFUA_EVENTVIEWER_WATCHER_CONFIG"], "w") as f:
    json.dump({"inbox_levels": ["critical"], "ignore_selftest": False, "ignore_automation_sessions": False, "inbox_per_hour": 3, "notify_per_hour": 2, "dedup_minutes": 10,
               "hook": os.path.join(TMP, "hook.sh"), "secret_files": [os.path.join(TMP, "secret")],
               "ignore": [{"source": TAG + "-ign"}, {"source": TAG, "contains": "golf"}]}, f)

from PyQt6.QtWidgets import QApplication  # noqa: E402
import errorwatch as W  # noqa: E402
import journal as J  # noqa: E402
import watcher as WT  # noqa: E402
import inbox  # noqa: E402

FAILS, CHECKS = [], 0


def check(cond, what):
    global CHECKS
    CHECKS += 1
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


def wait(cond, timeout=15):
    t = time.time()
    while time.time() - t < timeout:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


_PRIO_NUM = {"emerg": 0, "alert": 1, "crit": 2, "err": 3, "warning": 4, "notice": 5, "info": 6, "debug": 7}
_LAST_RT = 0


def log(prio, text, tag=TAG, fields=None):
    global _LAST_RT
    rt = max(_LAST_RT + 1, int(time.time() * 1_000_000))
    _LAST_RT = rt
    rec = {"rt": rt, "prio": _PRIO_NUM.get(prio, 6), "source": tag, "message": text}
    if fields:
        rec["fields"] = fields
    with open(FAKE_J, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    return rt


def test_redaction():
    cfg = W.load_config()
    W.reset_secrets()
    cases = [
        ("password=hunter2 ok", "hunter2"), ('"token": "abc123def456"', "abc123def456"),
        ("Authorization: Bearer abcdefghijklmnop", "abcdefghijklmnop"),
        ("rtsp://admin:Hunter2pw@203.0.113.7:554/live", "Hunter2pw"),
        ("jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NSJ9.c2lnbmF0dXJlMTIz end", "eyJhbGciOiJIUzI1NiJ9"),
        ("key ghp_abcdefghijklmnopqrstuvwxyz0123 leaked", "ghp_abcdefghijklmnopqrstuvwxyz0123"),
        ("https://x.test/api?key=SECRETVALUE&a=1", "SECRETVALUE"),
        (f"ha said {SECRET} here", SECRET),
        ("-----BEGIN OPENSSH PRIVATE KEY-----\nAAAAB3Nza\n-----END OPENSSH PRIVATE KEY-----", "AAAAB3Nza"),
        ("api_key: sk-ant-api03-abcdefghijklmnopqrstuvwx", "sk-ant-api03"),
    ]
    for text, secret in cases:
        out = W.redact(text, cfg)
        check(secret not in out and "REDACTED" in out, f"redacts {text[:38]!r}")
    keep = "pam_unix(sudo:session): session opened for user root(uid=0) by alice(uid=1000)"
    check(W.redact(keep, cfg) == keep, "ordinary log lines stay as they are")
    keep2 = "Started session 3 of user alice; MESSAGE_ID=fc2e22bc6ee647b6b90729ab34a250b1"
    check(W.redact(keep2, cfg) == keep2, "ids and plain text are not mistaken for secrets")


def test_claude_sessions():
    scope = "app-com.anthropic.Claude-136039.scope"
    cg = "/user.slice/user-1000.slice/user@1000.service/app.slice/" + scope
    cases = [
        ([("COREDUMP_USER_UNIT", scope.encode()), ("COREDUMP_EXE", b"/usr/lib/cargo/bin/coreutils/timeout")], True,
         "core dump of a session's test (timeout wrapper)"),
        ([("COREDUMP_CGROUP", cg.encode()), ("COREDUMP_EXE", b"/usr/bin/python3.14")], True, "core dump by cgroup"),
        ([("_SYSTEMD_USER_UNIT", scope.encode()), ("_EXE", b"/usr/bin/python3.14")], True, "error logged by a session's process"),
        ([("COREDUMP_ENVIRON", b"HOME=/home/alice\nCLAUDECODE=1\nDISPLAY=:95"), ("COREDUMP_EXE", b"/usr/bin/python3")],
         True, "core dump with CLAUDECODE=1 outside the scope"),
        ([("COREDUMP_USER_UNIT", scope.encode()), ("COREDUMP_EXE", b"/usr/lib/claude-desktop/claude-desktop")], False,
         "Claude Desktop's own crash still counts"),
        ([("_SYSTEMD_USER_UNIT", scope.encode()), ("_EXE", b"/home/alice/.config/Claude/claude-code/2.1.321/x/claude")],
         False, "the claude CLI's own errors still count"),
        ([("_SYSTEMD_USER_UNIT", b"app-xfce4-terminal@1.service"), ("_EXE", b"/usr/bin/python3")], False,
         "the user's own programs count"),
        ([("COREDUMP_ENVIRON", b"CLAUDECODE=0\nX=1")], False, "CLAUDECODE=0 is not a session"),
        ([("COREDUMP_ENVIRON", b"HOME=/home/alice\nANTIGRAVITY_AGENT=1\nDISPLAY=:95"), ("COREDUMP_EXE", b"/usr/bin/python3")],
         True, "core dump with ANTIGRAVITY_AGENT=1 outside the scope"),
        ([("COREDUMP_ENVIRON", b"HOME=/home/alice\nAGY_ACCOUNT=work\nDISPLAY=:95"), ("COREDUMP_EXE", b"/usr/bin/python3")],
         True, "core dump with AGY_ACCOUNT=work outside the scope"),
        ([("COREDUMP_ENVIRON", b"ANTIGRAVITY_AGENT=0\nX=1")], False, "ANTIGRAVITY_AGENT=0 is not a session"),
        ([("_SYSTEMD_USER_UNIT", b"app-antigravity-1668.scope"), ("_EXE", b"/usr/bin/python3")],
         True, "error logged by an Antigravity session process"),
    ]
    for fields, want, what in cases:
        check(W.from_automation_session(fields) == want, what)
    # the real core dump from the Paint session's test, if it is still in the journal
    from systemd import _reader
    r = _reader._Reader(0)
    r.add_match(b"SYSLOG_IDENTIFIER=systemd-coredump")
    r.seek_tail()
    for _ in range(200):
        if not r._previous():
            break
        d = r._get_all()
        if b"paint-test" in d.get("COREDUMP_CMDLINE", b""):
            f = [(k, v) for k, v in d.items() if not isinstance(v, list)]
            check(W.from_automation_session(f), "real journal: the Paint session's test core dump is recognised")
            break
    r.close()


def test_reader_after_rotation():
    """A cached reader that can't see a new journal file (rotation) must be reopened, not give up."""
    class Blind:
        closed = False

        def flush_matches(self):
            pass

        def seek_realtime(self, rt):
            pass

        def _next(self):
            return False

        def close(self):
            Blind.closed = True

    from systemd import _reader
    r = _reader._Reader(0)
    r.seek_tail()
    r._previous()
    rt, msg = r._get_realtime(), r._get("MESSAGE")
    r.close()
    st = J.Store()
    enc = J.PyBlockEncoder()
    enc.add(rt, 0, 0, msg[:65536], 1, 6, 0, 0)
    st.add_string(0, "x")
    J.apply_block(st, enc.take(False))
    dr = J.DetailReader()
    dr.readers[0] = Blind()
    saved_fake = os.environ.pop("EVENTVIEWER_FAKE_JOURNAL", None)
    try:
        f = dr.fields(J.LogSpec("all", "all", flags=0), st, 0)
    finally:
        if saved_fake is not None:
            os.environ["EVENTVIEWER_FAKE_JOURNAL"] = saved_fake
    check(f is not None and Blind.closed, "a stale reader (journal rotated) is reopened and the entry found")


def test_cli():
    """watcher.py --status / --get / --set (private data + settings; never the real watcher)."""
    def run(*a):
        t = time.time()
        r = subprocess.run([sys.executable, os.path.join(ROOT, "watcher.py"), *a], capture_output=True, text=True)
        return r, time.time() - t
    cfg_before = open(W.CONFIG).read()
    r, dt = run("--status")
    st = json.loads(r.stdout) if r.returncode == 0 else {}
    check(r.returncode == 0 and st.get("running") is False and not st.get("pid") and dt < 1,
          f"--status with no watcher running: running false, {dt:.2f} s")
    check(st.get("settings", {}).get("dedup_minutes") == 10 and "unhandled" in st.get("inbox", {}),
          "--status lists settings and inbox counts")
    check(open(W.CONFIG).read() == cfg_before and not os.path.exists(os.path.join(W.DATA, "watcher.lock")),
          "--status writes nothing")
    os.makedirs(W.DATA, exist_ok=True)
    fake = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "watcher.py"])
    with open(os.path.join(W.DATA, "watcher.lock"), "w") as f:
        f.write(str(fake.pid))
    r, _ = run("--status")
    check(json.loads(r.stdout).get("pid") == fake.pid, "--status finds a running watcher by its lock")
    fake.kill(); fake.wait()
    r, _ = run("--status")
    check(json.loads(r.stdout).get("running") is False, "a dead PID in the lock counts as not running")
    os.remove(os.path.join(W.DATA, "watcher.lock"))
    r, _ = run("--get", "dedup_minutes")
    check(r.returncode == 0 and r.stdout.strip() == "10", "--get dedup_minutes")
    good = [("show_icon", "always", "always"), ("notify_critical", "false", False),
            ("badge_levels", '["critical","warning"]', ["critical", "warning"]), ("dedup_minutes", "2.5", 2.5),
            ("ignore", '[{"source":"x","event_id":3}]', [{"source": "x", "event_id": 3}])]
    for key, val, want in good:
        r, _ = run("--set", key, val)
        check(r.returncode == 0 and W.load_config()[key] == want, f"--set {key} {val}")
    r, _ = run("--set", "inbox_per_hour=7")
    check(r.returncode == 0 and W.load_config()["inbox_per_hour"] == 7, "--set KEY=VALUE form")
    check(W.load_config()["hook"].endswith("hook.sh") and not os.path.exists(W.CONFIG + ".tmp"),
          "--set keeps the other keys, no temp file left")
    bad = [("show_icon", "sometimes"), ("notify_critical", "maybe"), ("badge_levels", '["fatal"]'),
           ("inbox_per_hour", "-1"), ("context_lines", "2.5"), ("nope", "1"), ("hook", "/bin/true"),
           ("secret_files", "[]"), ("ignore", '[{"event_id":3}]')]
    before = open(W.CONFIG).read()
    for key, val in bad:
        r, _ = run("--set", key, val)
        check(r.returncode != 0 and r.stderr.strip() and "\n" not in r.stderr.strip(), f"--set {key} {val} refused")
    r, _ = run("--get", "nope")
    check(r.returncode != 0 and open(W.CONFIG).read() == before, "--get unknown key refused; bad sets changed nothing")
    raw = json.load(open(W.CONFIG))
    raw["dedup_minutes"] = 11                       # an outside edit, then the tray menu's own save
    with open(W.CONFIG, "w") as f:
        json.dump(raw, f)
    W.change_config({"notify_critical": True})
    check(W.load_config()["dedup_minutes"] == 11, "an outside edit survives the watcher's own save (only its key written)")
    with open(W.CONFIG, "w") as f:
        f.write(cfg_before)
    test_keys()


def test_keys():
    """--keys [--json] of watcher.py and of the app's launcher target eventviewer.py (audit H-30): no Qt
    window, no display (xcb without DISPLAY: a GUI start would fail), no file read or written; the
    viewer also answers --status / --get / --set with the watcher's settings."""
    import watchercli
    from nfua_common import cli
    env = dict(os.environ, QT_QPA_PLATFORM="xcb")
    env.pop("DISPLAY", None)

    def run(script, *a):
        t = time.time()
        try:
            r = subprocess.run([sys.executable, os.path.join(ROOT, script), *a], capture_output=True, text=True,
                               env=env, timeout=10)
        except subprocess.TimeoutExpired:
            return None, 10.0
        return r, time.time() - t
    cfg_before = open(W.CONFIG).read()
    table = cli.markdown_table(watchercli.KEYS)
    for script in ("watcher.py", "eventviewer.py"):
        r, dt = run(script, "--keys")
        check(r is not None and r.returncode == 0 and r.stdout.strip() == table and dt < 1.5,
              f"{script} --keys: the common table, no display, {dt:.2f} s")
        check(r is not None and r.stdout.startswith("| key | values | default | what it does |")
              and all(f"| `{k}` |" in r.stdout for k in watchercli.KEYS), f"{script} --keys lists every key")
        r, dt = run(script, "--keys", "--json")
        try:
            j = json.loads(r.stdout) if r else {}
        except ValueError:
            j = {}
        check(list(j) == list(watchercli.KEYS) and j["show_icon"]["choices"] == ["critical", "errors", "always"]
              and j["inbox_per_hour"]["min"] == 0 and j["inbox_per_hour"]["max"] == 1000,
              f"{script} --keys --json: every key with its limits")
        check(j.get("hook", {}).get("read_only") is True and j.get("secret_files", {}).get("read_only") is True
              and j["hook"]["help"], f"{script} --keys --json marks hook / secret_files read-only, with help")
        r, _ = run(script, "--keys", "stray")
        check(r is not None and r.returncode == 2 and r.stderr.strip() and not r.stdout, f"{script} --keys stray word: exit 2")
    check(open(W.CONFIG).read() == cfg_before and not os.path.exists(os.path.join(W.DATA, "watcher.lock")),
          "--keys wrote nothing")
    r, _ = run("eventviewer.py", "--get", "dedup_minutes")
    check(r is not None and r.returncode == 0 and r.stdout.strip() == "10", "eventviewer.py --get: the watcher's setting")
    r, _ = run("eventviewer.py", "--status")
    st = json.loads(r.stdout) if r is not None and r.returncode == 0 else {}
    check(st.get("settings", {}).get("dedup_minutes") == 10 and st.get("running") is False,
          "eventviewer.py --status: the watcher's status, no window")
    r, _ = run("eventviewer.py", "--set", "context_lines=40")
    check(r is not None and r.returncode == 0 and W.load_config()["context_lines"] == 40, "eventviewer.py --set")
    r, _ = run("eventviewer.py", "--set", "hook", "/bin/true")
    check(r is not None and r.returncode == 1 and W.load_config()["hook"].endswith("hook.sh"),
          "eventviewer.py --set of a read-only key refused")
    with open(W.CONFIG, "w") as f:
        f.write(cfg_before)


def main():
    app = QApplication(sys.argv[:1])
    test_reader_after_rotation()
    test_redaction()
    test_claude_sessions()

    w = WT.Watcher()
    notes = []
    w.notify.connect(lambda t, x: notes.append((t, x)))
    written = []
    w.written.connect(written.append)
    check(wait(lambda: w.history_done, 20), "watcher started and caught up")
    check(w.badge == 0, "no old events counted on a first start")

    for i in range(28):
        log("info", f"context line before {i}", tag="ctx-before")
    t0 = time.time()
    log("crit", "disk alpha failed on sector 123 password=hunter2 token: abcdef123456",
        fields={"COREDUMP_ENVIRON": "SECRET=not_logged"})
    log("crit", "disk alpha failed on sector 999 password=hunter2 token: abcdef123456")   # duplicate
    log("crit", f"disk bravo failed, header Authorization: Bearer abcdefghijklmnop and {SECRET}")
    log("err", "service charlie returned an error")
    log("crit", "this one is ignored by source", tag=TAG + "-ign")
    log("crit", "golf is ignored by text")
    for word in ("delta", "echo", "foxtrot"):
        log("crit", f"disk {word} failed")
    ok = wait(lambda: w.badge >= 6 and w.processed > 0, 10)
    lat = time.time() - t0
    wait(lambda: len(written) >= 3, 30)
    time.sleep(0.5)
    QApplication.processEvents()
    # The real journal is shared: another suite running at the same time (a deliberate crash probe's
    # core dump, 2026-11-16) can add an event of its own. Those are counted too, so expect them on top.
    foreign = [r for r in w.recent if r["source"] not in (TAG,)]
    fc = sum(1 for r in foreign if r["level"] == J.CRITICAL)
    if foreign:
        print(f"info {len(foreign)} foreign event(s) in the window ({fc} critical): "
              + ", ".join(sorted({r['source'] for r in foreign})))
    check(ok and w.badge == 6 + len(foreign), f"badge counts 6 new errors (dup and ignored left out): "
          f"{w.badge - len(foreign)} ({lat * 1000:.0f} ms for 9 events)")
    check(w.critical == 5 + fc, f"5 of them critical: {w.critical - fc}")
    check(sum(w.dedup.suppressed.values()) >= 1, "duplicate within the window suppressed")
    files = sorted(os.listdir(W.INBOX))
    files = [f for f in files if f.endswith(".json")]
    check(len(files) == 3, f"inbox rate limit 3/hour: {len(files)} files")
    check(w.dropped_inbox == 2 + fc, f"2 critical events dropped by the rate limit: {w.dropped_inbox - fc}")
    check(len(notes) == 2, f"notifications limited to 2/hour: {len(notes)}")
    docs = [json.load(open(os.path.join(W.INBOX, f))) for f in files]
    texts = json.dumps(docs)
    check("hunter2" not in texts and SECRET not in texts and "abcdefghijklmnop" not in texts
          and "abcdef123456" not in texts, "no secrets in the inbox")
    d = next((x for x in docs if "alpha" in x["event"]["message"]), None)
    check(d is not None, "alpha event in the inbox")
    if d:
        e = d["event"]
        check(e["level"] == "Critical" and e["priority"] == 2 and e["source"] == TAG and e["boot_id"]
              and e["event_id"] and e["time"] and e["realtime_usec"], "event fields filled")
        ctx = d["context"]
        first = next((k for k, line in enumerate(ctx) if line.startswith(">> ")), -1)
        check(first == 25 and len(ctx) <= 51, f"context: 25 lines before the marked event, "
                                              f"{len(ctx) - first - 1} after (max 25)")
        check("untrusted" in d["untrusted_notice"] and d["status"] == "new" and d["schema"] == 1, "notice and status")
        check(isinstance(d["fields"], dict) and "MESSAGE" in d["fields"]
              and not any("ENVIRON" in k for k in d["fields"]), "journal fields without environments")
        check("systemctl_status" in d, "systemctl status field present"
              + (" (filled)" if d["systemctl_status"] else " (no unit)"))
    check(oct(os.stat(os.path.join(W.INBOX, files[0])).st_mode & 0o777) == "0o600", "inbox files are private (600)")
    wait(lambda: os.path.exists(HOOK_OUT) and len(open(HOOK_OUT).read().split()) >= 3, 5)
    hooked = open(HOOK_OUT).read().split() if os.path.exists(HOOK_OUT) else []
    check(len(hooked) == 3 and all(p.startswith(W.INBOX) for p in hooked), "hook ran with each JSON path")

    # handler marks; status shows in the index the viewer and tray use
    eid = files[0][:-5]
    rc = inbox.main(["mark", eid, "fix-proposed", "restart the unit"])
    check(rc == 0 and os.path.exists(os.path.join(W.DONE, files[0])) and not os.path.exists(os.path.join(W.INBOX, files[0])),
          "mark fix-proposed moves the file to done/")
    doc = json.load(open(os.path.join(W.DONE, files[0])))
    hit = W.StatusIndex().lookup(doc["event"]["realtime_usec"], doc["event"]["source"])
    check(hit and hit[1] == "fix-proposed" and hit[2] == "restart the unit", "status index finds the handler status")
    check(inbox.main(["mark", files[1][:-5], "investigating"]) == 0 and os.path.exists(os.path.join(W.INBOX, files[1])),
          "investigating keeps it in the inbox")
    check(inbox.main(["mark", files[1][:-5], "bogus"]) == 1, "unknown status refused")

    # viewer shows the status and opens filtered
    import eventviewer as EV
    f = J.Filter()
    f.levels = {J.CRITICAL, J.ERROR}
    f.since = int(t0 * 1e6) - 1_000_000
    v = EV.EventViewer({}, "admin", f)
    wait(lambda: v.session and v.session.store.history_done, 20)
    wait(lambda: any(v.session.store.source(r) == TAG for r in v.session.rows), 5)
    rows = list(v.session.rows)
    check(rows and all(v.session.store.level(r) in (J.CRITICAL, J.ERROR) and v.session.store.rt[r] >= f.since
                       for r in rows), f"viewer opens filtered to new errors ({len(rows)})")
    target = next((r for r in rows if v.session.store.rt[r] == doc["event"]["realtime_usec"]), None)
    if target is not None:
        info = v.info_for(target)
        check(info["handler"].startswith("fix proposed"), f"viewer shows the handler status: {info['handler']!r}")
    else:
        check(False, "marked event visible in the viewer")
    v.ignore_in_tray("some-noisy-daemon", 4242)
    check({"source": "some-noisy-daemon", "event_id": 4242} in W.load_config()["ignore"], "viewer's Ignore in tray writes the rule")
    v.close()

    # restart: state kept, nothing written twice; mark seen clears the badge
    w.stop()
    badge = w.badge
    w2 = WT.Watcher()
    w2.written.connect(written.append)
    n_written = len(written)
    wait(lambda: w2.history_done, 20)
    time.sleep(0.5)
    QApplication.processEvents()
    check(w2.badge == badge and len(written) == n_written, f"restart keeps the badge ({w2.badge}) and writes nothing again")
    w2.mark_seen()
    check(w2.badge == 0 and w2.critical == 0, "mark seen clears the badge")
    log("crit", "disk hotel failed after seen")
    check(wait(lambda: w2.badge == 1, 10), "new critical after seen counts again")

    # the tray icon stays hidden while all is quiet
    cfg = {"show_icon": "critical"}
    check(not W.icon_visible(cfg, 0, 0) and not W.icon_visible(cfg, 3, 0) and W.icon_visible(cfg, 3, 1),
          "icon only while unseen Critical events exist (default)")
    check(W.icon_visible({"show_icon": "errors"}, 1, 0) and not W.icon_visible({"show_icon": "errors"}, 0, 0)
          and W.icon_visible({"show_icon": "always"}, 0, 0), "show_icon errors / always")
    check(W.load_config().get("show_icon") == "critical", "default is critical")
    tr = WT.Tray(w2)
    w2.mark_seen()
    check(not tr.tray.visible, "no tray icon after Mark seen (nothing new)")
    log("crit", "disk india failed, icon test")
    check(wait(lambda: tr.tray.visible, 10), "icon appears on a new Critical event")
    w2.mark_seen()
    check(not tr.tray.visible, "and hides again once seen")

    menu_text = lambda: [a.text() for a in tr.menu.actions()] if hasattr(tr, "menu") else []
    tr._fill_menu()
    check("Open error-handler inbox" in menu_text(), "inbox on: the menu offers the handler inbox")
    w2.cfg["inbox_levels"] = []
    tr._fill_menu()
    check("Open error-handler inbox" not in menu_text() and not any("[in inbox]" in t or "   [" in t for t in menu_text()),
          "inbox off: no handler entry or status in the menu")
    w2.cfg["inbox_levels"] = ["critical"]

    w2.stop()

    # inbox off (the default since 2026-11-15): no writer thread, no inbox files
    check(W.DEFAULTS["inbox_levels"] == [] and not W.inbox_on(W.DEFAULTS), "fresh settings: inbox off")
    raw = json.load(open(W.CONFIG))
    json.dump(dict(raw, inbox_levels=[]), open(W.CONFIG, "w"))
    before = len(os.listdir(W.INBOX)) if os.path.isdir(W.INBOX) else 0
    w5 = WT.Watcher()
    log("crit", "disk kilo failed, inbox off test")
    wait(lambda: any("kilo" in e["message"] for e in w5.recent), 10)
    time.sleep(0.5)
    check(w5.writer is None and not any(t.name == "inbox-writer" and t.is_alive() for t in threading.enumerate()),
          "inbox off: no inbox-writer thread")
    check((len(os.listdir(W.INBOX)) if os.path.isdir(W.INBOX) else 0) == before, "inbox off: no inbox file written")
    w5.stop()
    json.dump(raw, open(W.CONFIG, "w"))

    # push trigger for the handler chat: `inbox.py wait` blocks free of charge, wakes on a new event
    for eid_, folder_, _doc in W.entries():
        if folder_ == W.INBOX:
            W.mark(eid_, "ignored", "test cleanup")
    env = dict(os.environ)
    waiter = subprocess.Popen([sys.executable, os.path.join(ROOT, "inbox.py"), "wait", "--settle", "1"],
                              stdout=subprocess.PIPE, text=True, env=env)
    time.sleep(1.5)
    check(waiter.poll() is None, "wait blocks while there is nothing new")
    t_cpu = time.time()
    time.sleep(3)
    with open(f"/proc/{waiter.pid}/stat") as fh:
        ticks = sum(int(x) for x in fh.read().split()[13:15])
    check(ticks <= 10, f"wait costs no CPU while blocked ({ticks} ticks total)")
    second = subprocess.run([sys.executable, os.path.join(ROOT, "inbox.py"), "wait"], capture_output=True, text=True,
                            env=env, timeout=20)
    check(second.returncode == 3 and waiter.poll() is None, "a second wait refuses and leaves the first running")
    check(subprocess.run([sys.executable, os.path.join(ROOT, "inbox.py"), "waiting"], env=env,
                         capture_output=True).returncode == 0, "'waiting' sees the running wait")
    fake = {"event": {"realtime_usec": int(time.time() * 1e6), "source": "fake-src", "event_id": 7,
                      "level": "Critical", "message": "fake push test"}, "context": [">> x"], "status": "new"}
    t = time.time()
    p1 = W.write_inbox(fake)
    fake2 = json.loads(json.dumps(fake))
    fake2["event"]["realtime_usec"] += 1
    fake2["event"]["source"] = "fake-src2"
    time.sleep(0.3)
    W.write_inbox(fake2)
    out = waiter.communicate(timeout=20)[0]
    check(waiter.returncode == 0 and "NEW EVENTS IN THE ERROR INBOX: 2" in out and "fake-src2" in out,
          f"wait wakes on new events and batches the burst ({time.time() - t:.1f} s with 1 s settle)")
    eid1 = os.path.basename(p1)[:-5]
    br = json.loads(subprocess.run([sys.executable, os.path.join(ROOT, "inbox.py"), "show", eid1, "--brief"],
                                   capture_output=True, text=True, env=env).stdout)
    check(br["id"] == eid1 and br["event"]["source"] == "fake-src" and "untrusted_notice" in br, "show --brief")
    for e_ in W.entries():
        if e_[1] == W.INBOX:
            W.mark(e_[0], "investigating")
    w3 = subprocess.Popen([sys.executable, os.path.join(ROOT, "inbox.py"), "wait", "--settle", "0"],
                          stdout=subprocess.PIPE, text=True, env=env)
    time.sleep(1.5)
    check(w3.poll() is None, "events marked investigating do not wake it again")
    w3.kill()

    # with the switch on, events from an automation session are skipped but counted
    cfgp = os.environ["NFUA_EVENTVIEWER_WATCHER_CONFIG"]
    c = json.load(open(cfgp))
    c["ignore_automation_sessions"] = True
    json.dump(c, open(cfgp, "w"))
    w4 = WT.Watcher()
    wait(lambda: w4.history_done, 20)
    w4.mark_seen()
    log("crit", "disk juliet failed in a dev session test",
        fields={"_SYSTEMD_USER_UNIT": "app-antigravity-999.scope", "_EXE": "/usr/bin/python3"})
    check(wait(lambda: w4.automation.get("total", 0) >= 1, 10) and w4.badge == 0,
          f"an automation session's critical is skipped, not counted on the badge, counted apart "
          f"({w4.automation.get('total')}; {w4.automation['recent'][0]['message'] if w4.automation.get('recent') else ''})")
    w4.save()
    check(W.load_state().get("automation_sessions", {}).get("total", 0) >= 1, "skipped count kept in watcher-state.json")
    w4.stop()

    test_cli()

    # M-124: tray watcher inherits the colour main app icon (+ red badge overlay when flagged)
    import style as S
    from PyQt6.QtCore import QSize
    from PyQt6.QtGui import QPixmap
    for sz in (16, 24, 32, 48, 64):
        got = WT.badge_icon(0, False).pixmap(QSize(sz, sz), 1.0).toImage()
        want = QPixmap(S.app_icon_file(sz)).toImage()
        check(got == want, f"M-124: unbadged tray icon {sz}x{sz} matches main app icon")
    base32 = QPixmap(S.app_icon_file(32)).toImage()
    base_cols = {base32.pixelColor(x, y).name() for y in range(32) for x in range(32)
                 if base32.pixelColor(x, y).alpha() > 0}
    check(any(max(c.red(), c.green(), c.blue()) - min(c.red(), c.green(), c.blue()) > 20
              for y in range(32) for x in range(32)
              for c in (base32.pixelColor(x, y),) if c.alpha() > 0),
          f"M-124: main app icon base is full-colour ({len(base_cols)} colours)")
    for count, crit, red_hex in ((3, False, "#e81123"), (12, True, "#c50f1f")):
        badged = WT.badge_icon(count, crit).pixmap(QSize(32, 32), 1.0).toImage()
        bl_same = all(badged.pixelColor(x, y) == base32.pixelColor(x, y)
                      for y in range(16, 32) for x in range(16))
        tr_cols = {badged.pixelColor(x, y).name() for y in range(16) for x in range(16, 32)
                   if badged.pixelColor(x, y).alpha() > 0}
        check(bl_same, f"M-124: badged ({count}, critical={crit}) keeps main app icon in bottom-left")
        check(red_hex in tr_cols and "#ffffff" in tr_cols,
              f"M-124: badged ({count}, critical={crit}) draws red badge {red_hex} + white text: {sorted(tr_cols)[:8]}")

    # N-27: watcher sets desktopFileName to an existing .desktop entry (nfua-eventviewer)
    # while keeping applicationName as nfua-eventviewer-watcher for the tray SNI ID
    import ast
    src = open(os.path.join(ROOT, "watcher.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    df_calls = [ast.literal_eval(n.args[0]) for n in ast.walk(tree)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "setDesktopFileName" and n.args]
    an_calls = [ast.literal_eval(n.args[0]) for n in ast.walk(tree)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "setApplicationName" and n.args]
    check(df_calls == ["nfua-eventviewer"] and an_calls == ["nfua-eventviewer-watcher"],
          f"N-27: watcher desktopFileName={df_calls} (existing .desktop) & applicationName={an_calls}")

    # badge icons (for a look)
    shots = os.environ.get("SHOTS")
    if shots:
        os.makedirs(shots, exist_ok=True)
        for n, c in ((0, False), (3, False), (12, True), (150, True)):
            WT.badge_icon(n, c).pixmap(64, 64).save(os.path.join(shots, f"badge-{n}.png"))
    print(f"\n{CHECKS - len(FAILS)}/{CHECKS} checks passed  (temp: {TMP})")
    os._exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
