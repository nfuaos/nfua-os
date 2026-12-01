#!/usr/bin/env python3
"""Back-end tests on the real journal (no Qt): reader, filters, sorting, odd data, Setup log, export, live tail.

    python3 tests/test_backend.py [--quick]      (--quick skips the slower reader comparisons)
"""

import os as _os
_os.environ.setdefault("NFUA_SHELL_REGION", "en_US:en_US")   # never the real region.json
import csv
import json
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import journal as J  # noqa: E402

QUICK = "--quick" in sys.argv
FAILS = []
CHECKS = 0


def check(cond, what):
    global CHECKS
    CHECKS += 1
    if not cond:
        FAILS.append(what)
        print("FAIL:", what)


def journal_count(*args):
    out = subprocess.run(["journalctl", "-q", "--no-pager", "-o", "export", *args], capture_output=True).stdout
    return out.count(b"\n__CURSOR=") + out.startswith(b"__CURSOR=")


def rows_equal(a, b, i, j):
    return ((a.rt[i], a.source(i), a.uid[i], a.eid[i], a.prio[i], a.cat[i], a.flg[i], a.raw(i))
            == (b.rt[j], b.source(j), b.uid[j], b.eid[j], b.prio[j], b.cat[j], b.flg[j], b.raw(j)))


def test_readers_agree(specs):
    keys = ["security", "setup"] if QUICK else ["system", "security", "setup", "admin"]
    for key in keys:
        a = J.load_sync(specs[key], use_helper=True)
        b = J.load_sync(specs[key], use_helper=False)
        n = min(a.n, b.n)           # the journal may grow between the two reads: compare oldest-first
        same = all(rows_equal(a, b, a.n - k, b.n - k) for k in range(1, n + 1))
        check(n > 0 and abs(a.n - b.n) < 50 and same, f"helper and python reader agree on {key} ({a.n}/{b.n})")
    # a saved journal file (also the Saved Logs path)
    files = sorted((f for f in os.listdir(JDIR) if f.startswith("user-") and f.endswith(".journal")
                    and "@" in f), key=lambda f: os.path.getsize(os.path.join(JDIR, f)))
    if files:
        tmp = tempfile.mkdtemp(dir=SCRATCH)
        path = os.path.join(tmp, files[0])
        shutil.copy(os.path.join(JDIR, files[0]), path)
        spec = J.LogSpec("saved", "saved", files=[path])
        a = J.load_sync(spec, use_helper=True)
        b = J.load_sync(spec, use_helper=False)
        check(a.n == b.n and a.n > 0 and all(rows_equal(a, b, i, i) for i in range(a.n)),
              f"readers agree on a saved journal file ({a.n} events)")
        cnt = journal_count("--file", path)
        check(a.n == cnt, f"saved file count {a.n} == journalctl {cnt}")
        shutil.rmtree(tmp)


def test_counts(specs, system):
    k = J.load_sync(specs["kernel"])
    cnt = journal_count("_TRANSPORT=kernel")
    check(abs(k.n - cnt) < 20, f"kernel log {k.n} ~ journalctl {cnt}")
    boot = J.list_boots()[0][1]
    kb = J.load_sync(specs["kernel"], boot=boot)
    cnt = journal_count("-b", boot, "_TRANSPORT=kernel")
    check(abs(kb.n - cnt) < 20 and kb.n < k.n, f"kernel log, current boot {kb.n} ~ {cnt}")
    sec = J.load_sync(specs["security"])
    cnt_sys = journal_count("--system")
    # System + the system part of Security = the whole system journal
    sec_sys = J.load_sync(J.LogSpec("x", "x", flags=J.SYSTEM, matches=J.SECURITY_MATCHES))
    check(abs(system.n + sec_sys.n - cnt_sys) < 50, f"System {system.n} + security {sec_sys.n} ~ system journal {cnt_sys}")
    check(sec.n >= sec_sys.n, "Security covers the user journal too")
    adm = J.load_sync(specs["admin"])
    check(all(adm.prio[i] <= 4 for i in range(adm.n)), "Administrative Events are all warnings or worse")
    cnt = journal_count("-p", "warning")
    check(abs(adm.n - cnt) < 50, f"Administrative Events {adm.n} ~ journalctl -p warning {cnt}")


def brute(st, f):
    inc, exc = J.parse_ids(f.ids_text) if f.ids_text.strip() else ([], set())
    words = [w.lower() for w in f.keywords.split()]
    out = []
    for i in range(st.n):
        if f.levels and st.level(i) not in f.levels:
            continue
        if f.since is not None and st.rt[i] < f.since:
            continue
        if f.until is not None and st.rt[i] > f.until:
            continue
        if f.sources and st.source(i) not in f.sources:
            continue
        if f.categories and st.category(i) not in f.categories:
            continue
        if f.users and st.uid[i] not in f.users:
            continue
        e = st.eid[i]
        if inc and not any(a <= e <= b for a, b in inc):
            continue
        if e in exc:
            continue
        if words:
            m = st.raw(i).decode("utf-8", "replace").lower()
            if not all(w in m for w in words):
                continue
        out.append(i)
    return out


def test_filters(st):
    common = sorted({st.source(i) for i in range(0, st.n, max(st.n // 50, 1))})[:3]
    eids = [st.eid[i] for i in range(0, st.n, max(st.n // 7, 1))]
    cases = []
    f = J.Filter(); f.levels = {J.ERROR, J.CRITICAL}; cases.append(("errors", f))
    f = J.Filter(); f.levels = {J.WARNING}; f.sources = set(common); cases.append(("warn+sources", f))
    f = J.Filter(); f.since = st.rt[st.n // 3]; f.until = st.rt[st.n // 4]; cases.append(("time range", f))
    f = J.Filter(); f.ids_text = f"{eids[0]},{min(eids[1:3])}-{max(eids[1:3])},-{eids[2]}"; cases.append(("ids", f))
    f = J.Filter(); f.ids_text = f"-{eids[0]}"; cases.append(("exclude only", f))
    f = J.Filter(); f.categories = {"Kernel"}; cases.append(("category", f))
    f = J.Filter(); f.keywords = "FAILED usb"; cases.append(("keywords", f))
    f = J.Filter(); f.keywords = "Started"; f.users = {0}; cases.append(("kw+user", f))
    f = J.Filter(); f.keywords = "ПОМИЛКА"; cases.append(("cyrillic", f))
    for name, f in cases:
        t = time.perf_counter()
        got = list(J.select(st, f))
        ms = (time.perf_counter() - t) * 1000
        want = brute(st, f)
        check(got == want, f"filter {name}: {len(got)} rows == brute force {len(want)} ({ms:.0f} ms)")
    # incremental select (what live/history blocks use) == full select restricted
    f = cases[0][1]
    full = list(J.select(st, f))
    part = list(J.select(st, f, st.n // 2))
    check(part == [i for i in full if i >= st.n // 2], "select from a start row")
    for bad in ("1-", "abc", "70000", "5-3"):
        try:
            J.parse_ids(bad)
            check(False, f"parse_ids rejects {bad!r}")
        except ValueError:
            check(True, "")
    pat = J._ci_pattern("Помилка")
    check(bool(pat.search("ПОМИЛКА".encode())) and bool(pat.search("помилка".encode())), "Cyrillic any-case")


def test_sort(st):
    nat = st.natural()
    check(list(nat) == list(range(st.n)), "natural order is store order before live rows")
    keys = {J.COL_LEVEL: lambda i: J.PRIO_LEVEL[st.prio[i]] if st.prio[i] < 8 else 4,
            J.COL_SOURCE: lambda i: st.source(i).lower(),
            J.COL_ID: lambda i: st.eid[i],
            J.COL_CAT: lambda i: st.category(i),
            J.COL_USER: lambda i: J.user_name(st.uid[i]).lower()}
    pos = {i: k for k, i in enumerate(nat)}
    for col, key in keys.items():
        for desc in (False, True):
            rows = J.sort_rows(st, nat, col, desc)
            ok = len(rows) == st.n
            for a, b in zip(rows, rows[1:]):
                ka, kb = key(a), key(b)
                if (ka > kb if not desc else ka < kb) or (ka == kb and pos[a] > pos[b]):
                    ok = False
                    break
            check(ok, f"sort column {col} {'desc' if desc else 'asc'} (stable in date order)")
    check(list(J.sort_rows(st, nat, J.COL_DATE, False)) == list(reversed(nat)), "date ascending")


def test_odd_data(specs):
    """Real entries with non-UTF-8, control characters and binary fields."""
    from systemd import _reader
    r = _reader._Reader(0)
    r.data_threshold = 0
    found = {"nonutf8": None, "ctrl": None, "binary": None}
    r.seek_tail()
    scanned = 0
    while r._previous() and scanned < 1_500_000 and not all(found.values()):
        scanned += 1
        d = r._get_all()
        m = d.get("MESSAGE")
        if isinstance(m, bytes):
            if found["nonutf8"] is None:
                try:
                    m.decode()
                except UnicodeDecodeError:
                    found["nonutf8"] = (r._get_realtime(), m)
            if found["ctrl"] is None and any(c < 32 and c not in (9, 10, 13) for c in m):
                found["ctrl"] = (r._get_realtime(), m)
        if found["binary"] is None and "COREDUMP_PROC_AUXV" in d:
            found["binary"] = (r._get_realtime(), m or b"")
    r.close()
    all_log = J.LogSpec("all", "all", flags=0)
    dr = J.DetailReader()
    for kind, hit in found.items():
        if hit is None:
            print(f"  (no {kind} entry in this journal; skipped)")
            continue
        rt, msg = hit
        # read just that microsecond with the helper and parse it like the GUI does
        store = J.Store()
        args = [J.HELPER, "--since", str(rt), "--until", str(rt + 1)] + all_log.helper_args()
        out = subprocess.run(args, capture_output=True, env=J._helper_env()).stdout
        # feed the helper output through the same parser the GUI uses
        p = 0
        while p < len(out):
            kind_b, cnt, nb = out[p], *struct.unpack_from("<II", out, p + 4)
            pay = out[p + 12:p + 12 + nb]
            p += 12 + nb
            if kind_b == ord("S"):
                store.add_string(struct.unpack_from("<I", pay)[0], pay[4:].decode("utf-8", "replace"))
            elif kind_b == ord("H"):
                store.add_payload(cnt, pay, False)
        rows = [i for i in range(store.n) if store.raw(i) == msg[:65536]]
        check(bool(rows), f"{kind}: entry read with its exact bytes")
        if rows:
            i = rows[0]
            txt = store.message(i)
            check(isinstance(txt, str) and store.first_line(i) is not None, f"{kind}: message shows as text")
            fields = dr.fields(all_log, store, i)
            check(fields is not None, f"{kind}: details found again in the journal")
            if fields:
                shown = [J.show_value(v) for _, v in fields]
                check(all(isinstance(s, str) for s in shown), f"{kind}: every field shows as text")
                if kind == "binary":
                    aux = [J.show_value(v) for k, v in fields if k == "COREDUMP_PROC_AUXV"]
                    check(aux and "bytes of binary data" in aux[0], "binary field shown as hex with its size")
    dr.close()


def test_multiline(st):
    multi = [i for i in range(st.n) if st.flg[i] & J.FLAG_MULTILINE]
    check(all(b"\n" in st.raw(i) for i in multi[:2000]), "multi-line flag only on messages with newlines")
    plain = [i for i in range(0, st.n, 97) if not st.flg[i] & J.FLAG_MULTILINE]
    check(all(b"\n" not in st.raw(i) for i in plain), "no newline in messages without the flag")
    if multi:
        i = multi[0]
        check("\n" not in st.first_line(i), "first_line is one line")


def test_event_ids():
    a = J.event_id(b"systemd", b"Started session 12 of user alice.")
    b = J.event_id(b"systemd", b"Started session 397 of user alice.")
    c = J.event_id(b"systemd", b"Stopped session 12 of user alice.")
    d = J.event_id(b"kernel", b"Started session 12 of user alice.")
    check(a == b and a != c and a != d and 1 <= a <= 65535, "event IDs: numbers ignored, words and source count")
    e = J.event_id(b"x", b"anything", b"fc2e22bc6ee647b6b90729ab34a250b1")
    f = J.event_id(b"y", b"other", b"fc2e22bc6ee647b6b90729ab34a250b1")
    check(e == f, "MESSAGE_ID gives the same event ID whatever the source")


def test_setup():
    st = J.load_sync(J.standard_logs()["setup"])
    starts = dpkg = 0
    for path in J._log_files("/var/log/apt/history.log"):
        with J._open_log(path) as f:
            starts += sum(1 for line in f if line.startswith("Start-Date:"))
    for path in J._log_files("/var/log/dpkg.log"):
        with J._open_log(path) as f:
            dpkg += sum(1 for line in f if len(line.split()) > 3 and line.split()[2] in J._DPKG_EIDS)
    check(st.n == starts + dpkg, f"Setup log {st.n} == apt transactions {starts} + dpkg actions {dpkg}")
    check(all(st.rt[i] >= st.rt[i + 1] for i in range(st.n - 1)), "Setup log newest first")
    check(all(i in st.extra for i in range(st.n)), "Setup events carry their details")


def test_crashes():
    tmp = tempfile.mkdtemp(dir=SCRATCH)
    cores = os.path.join(tmp, "cores")
    os.makedirs(cores)
    f1 = os.path.join(cores, "core.demo-app.1000.abcdef1234567890abcdef1234567890.1234.1700000000000000.zst")
    f2 = os.path.join(cores, "core.orphan.bin.1000.abcdef1234567890abcdef1234567890.4321.1700000020000000.zst")
    open(f1, "wb").write(b"zst1" * 100)
    open(f2, "wb").write(b"zst2" * 200)
    ctl = os.path.join(tmp, "coredumpctl")
    with open(ctl, "w") as fh:
        fh.write('#!/usr/bin/env python3\nimport json\nprint(json.dumps(['
                 '{"time": 1700000000123456, "pid": 1234, "uid": 1000, "gid": 1000, "sig": 11, '
                 '"corefile": "present", "exe": "/usr/bin/demo-app", "size": 8192}, '
                 '{"time": 1700000010000000, "pid": 2345, "uid": 1000, "gid": 1000, "sig": 6, '
                 '"corefile": "missing", "exe": "/usr/bin/abort-app", "size": None}]))\n')
    os.chmod(ctl, 0o755)
    old_dir = os.environ.get("EVENTVIEWER_COREDUMP_DIR")
    old_ctl = os.environ.get("EVENTVIEWER_COREDUMPCTL")
    try:
        os.environ["EVENTVIEWER_COREDUMP_DIR"] = cores
        os.environ["EVENTVIEWER_COREDUMPCTL"] = ctl
        spec = J.standard_logs()["crashes"]
        st = J.load_sync(spec)
        check(st.n == 3, f"crashes: coredumpctl (2) + unduplicated file (1) = 3 ({st.n})")
        check(all(st.rt[i] >= st.rt[i + 1] for i in range(st.n - 1)), "crashes: sorted newest first")
        check([st.source(i) for i in range(3)] == ["orphan.bin", "abort-app", "demo-app"],
              f"crashes: sources {[st.source(i) for i in range(3)]}")
        check(st.level(1) == J.CRITICAL and "SIGABRT" in st.message(1), "crashes: SIGABRT is Critical")
        check(st.level(2) == J.CRITICAL and "SIGSEGV" in st.message(2), "crashes: SIGSEGV is Critical")
        check(st.extra[2].get("COREDUMP_FILENAME") == f1, "crashes: matching coredump file attached to coredumpctl row")
        check(st.category(0) == "Coredump", f"crashes: category {st.category(0)}")
        sz, nf, _, _ = J.journal_size(spec)
        check(nf == 2 and sz > 0, f"crashes: journal_size reports {nf} files, {sz} bytes")
        only_files = J.crashes_events(cores, "/nonexistent/coredumpctl")
        check(len(only_files) == 2 and [e["source"] for e in only_files] == ["orphan.bin", "demo-app"],
              "crashes: missing coredumpctl falls back to coredump directory files")
    finally:
        for k, v in (("EVENTVIEWER_COREDUMP_DIR", old_dir), ("EVENTVIEWER_COREDUMPCTL", old_ctl)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(tmp)


def test_export(st):
    tmp = tempfile.mkdtemp(dir=SCRATCH)
    rows = [i for i in range(st.n) if st.flg[i] & J.FLAG_MULTILINE][:300] + list(range(0, st.n, max(st.n // 700, 1)))
    p = os.path.join(tmp, "e.csv")
    J.export(st, rows, p, "csv")
    with open(p, newline="", encoding="utf-8") as f:
        back = list(csv.reader(f))
    check(len(back) == len(rows) + 1 and back[0][0] == "Level", "CSV has a header and one line per event")
    check(all(back[k + 1][6] == st.message(i) and back[k + 1][3] == str(st.eid[i]) for k, i in enumerate(rows)),
          "CSV round trip keeps messages (multi-line too) and IDs")
    p = os.path.join(tmp, "e.txt")
    J.export(st, rows, p, "txt")
    check(os.path.getsize(p) > 0 and open(p, encoding="utf-8").readline().startswith("Level\tDate and Time"),
          "text export")
    shutil.rmtree(tmp)


def test_live():
    tag = f"eventviewer-selftest-{random.randrange(1 << 30)}"
    spec = J.LogSpec("live", "live", flags=J.CURRENT_USER, matches=[f"SYSLOG_IDENTIFIER={tag}"])
    got = []
    done = []
    tmp = tempfile.mkdtemp(prefix="evtv-live-", dir=SCRATCH)
    fake_j = os.path.join(tmp, "live.jsonl")
    open(fake_j, "w").close()
    old_helper, old_fake = J.HELPER, os.environ.get("EVENTVIEWER_FAKE_JOURNAL")
    J.HELPER = os.path.join(HERE, "fake_evtread.py")
    os.environ["EVENTVIEWER_FAKE_JOURNAL"] = fake_j
    ld = J.Loader(spec, follow=True)
    try:
        def sink(kind, data):
            if kind == "block":
                got.append(data)
            elif kind == "done":
                done.append(1)

        ld.start(sink)
        t = time.time()
        while not done and time.time() - t < 5:
            time.sleep(0.02)
        check(bool(done) and not got, "empty log finishes history at once")
        with open(fake_j, "a", encoding="utf-8") as f:
            f.write(json.dumps({"rt": int(time.time() * 1_000_000), "prio": 6, "source": tag,
                                "message": "Event Viewer live tail test (ignore)"}) + "\n")
        t = time.time()
        while not got and time.time() - t < 5:
            time.sleep(0.02)
        lat = time.time() - t
        st = J.Store()
        for b in got:
            J.apply_block(st, b)
        check(st.n == 1 and got[0][2] and st.prio[0] == 6 and "live tail test" in st.message(0),
              f"live entry arrives ({lat * 1000:.0f} ms)")
        ld.stop()
        check(ld.proc.poll() is not None, "reader process ends on stop")
    finally:
        ld.stop()
        J.HELPER = old_helper
        if old_fake is None:
            os.environ.pop("EVENTVIEWER_FAKE_JOURNAL", None)
        else:
            os.environ["EVENTVIEWER_FAKE_JOURNAL"] = old_fake
        shutil.rmtree(tmp, ignore_errors=True)


def test_split(specs):
    """Big logs are read by several helpers at once; the result must equal one helper's."""
    for key in ("application", "system"):
        plan = J.plan_slices(specs[key])
        check(plan and len(plan) >= 2, f"{key}: split into {len(plan or [])} slices")
        t = time.perf_counter()
        a = J.load_sync(specs[key])
        ta = time.perf_counter() - t
        os.environ["EVENTVIEWER_NO_SPLIT"] = "1"
        t = time.perf_counter()
        b = J.load_sync(specs[key])
        tb = time.perf_counter() - t
        del os.environ["EVENTVIEWER_NO_SPLIT"]
        n = min(a.n, b.n)       # newer events may arrive in between: compare oldest-first
        same = all(rows_equal(a, b, a.n - k, b.n - k) for k in range(1, n + 1))
        check(same and abs(a.n - b.n) < 100, f"{key}: split read == single read ({a.n:,} events, "
                                             f"{ta:.2f} s vs {tb:.2f} s)")
    check(J.plan_slices(specs["security"]) is None, "small / matched logs use one reader")


def test_saved_filters():
    f = J.Filter()
    f.levels = {J.ERROR}
    f.sources = {"kernel"}
    f.range_secs = 3600
    f.since = 1
    f.keywords = "usb"
    g = J.Filter.from_dict(json.loads(json.dumps(f.to_dict())))
    check(g.levels == {J.ERROR} and g.sources == {"kernel"} and g.keywords == "usb"
          and abs(g.since - (time.time() - 3600) * 1e6) < 5e6, "filter saved and restored (relative time recomputed)")
    spec = J.standard_logs()["system"]
    s2 = J.LogSpec.from_dict(json.loads(json.dumps(spec.to_dict())))
    check(s2.helper_args() == spec.helper_args(), "log definition saved and restored")


def test_units():
    t = time.perf_counter()
    g = J.unit_groups()
    ms = (time.perf_counter() - t) * 1000
    check(bool(g.get("System Services")), f"units grouped ({sum(len(v) for v in g.values())} logs, {ms:.0f} ms)")
    apps = g.get("Applications", {})
    check(all("@" not in k or k.endswith("@") for k in apps), "app instances collapsed")
    svc = g["System Services"]
    name = next((k for k in ("NetworkManager", "systemd-logind", "cron", "dbus") if k in svc), None)
    if name:
        spec = J.unit_spec("u", name, *svc[name], "System Services")
        st = J.load_sync(spec)
        cnt = journal_count("-u", svc[name][0][0] if len(svc[name][0]) == 1 else name)
        check(abs(st.n - cnt) <= max(5, cnt // 100), f"unit {name}: {st.n} ~ journalctl -u {cnt}")


def test_test_env_privilege():
    from unittest import mock
    import errorwatch as W
    tmp = tempfile.mkdtemp(prefix="evtv-priv-", dir=SCRATCH)
    fake_j = os.path.join(tmp, "fake.jsonl")
    fake_ev = os.path.join(tmp, "fake_evtread")
    with open(fake_j, "w", encoding="utf-8") as f:
        f.write(json.dumps({"rt": 123456, "prio": 2, "source": "priv-test", "message": "should be ignored"}) + "\n")
    open(fake_ev, "w").close()
    try:
        with mock.patch.dict(os.environ, {"EVENTVIEWER_EVTREAD": fake_ev, "EVENTVIEWER_FAKE_JOURNAL": fake_j}):
            check(J._allow_test_env() is True, "non-root non-setuid process allows test env overrides")
            check(J._test_env_path("EVENTVIEWER_EVTREAD") == fake_ev, "valid absolute EVENTVIEWER_EVTREAD accepted")
            check(J._test_env_path("EVENTVIEWER_FAKE_JOURNAL") == fake_j, "valid absolute EVENTVIEWER_FAKE_JOURNAL accepted")
            check(any("should be ignored" in line for line in W.journal_context(123456)),
                  "non-root non-setuid journal_context reads fake journal")
            with mock.patch.object(os, "geteuid", return_value=0):
                check(J._allow_test_env() is False, "root euid=0 refuses test env overrides")
                check(J._test_env_path("EVENTVIEWER_EVTREAD") is None, "euid=0 ignores EVENTVIEWER_EVTREAD")
                check(J._test_env_path("EVENTVIEWER_FAKE_JOURNAL") is None, "euid=0 ignores EVENTVIEWER_FAKE_JOURNAL")
                check(not any("should be ignored" in line for line in W.journal_context(123456)),
                      "euid=0 ignores fake journal in journal_context")
            uid = os.getuid()
            with mock.patch.object(os, "geteuid", return_value=uid + 1):
                check(J._allow_test_env() is False, "setuid (geteuid != getuid) refuses test env overrides")
                check(J._test_env_path("EVENTVIEWER_EVTREAD") is None, "setuid ignores EVENTVIEWER_EVTREAD")
                check(J._test_env_path("EVENTVIEWER_FAKE_JOURNAL") is None, "setuid ignores EVENTVIEWER_FAKE_JOURNAL")
                check(not any("should be ignored" in line for line in W.journal_context(123456)),
                      "setuid ignores fake journal in journal_context")
            gid = os.getgid()
            with mock.patch.object(os, "getegid", return_value=gid + 1):
                check(J._allow_test_env() is False, "setgid (getegid != getgid) refuses test env overrides")
                check(J._test_env_path("EVENTVIEWER_FAKE_JOURNAL") is None, "setgid ignores EVENTVIEWER_FAKE_JOURNAL")
        for bad in ("", "   ", "relative/evtread", "/tmp/../etc/passwd"):
            with mock.patch.dict(os.environ, {"EVENTVIEWER_EVTREAD": bad, "EVENTVIEWER_FAKE_JOURNAL": bad}):
                check(J._test_env_path("EVENTVIEWER_EVTREAD") is None and
                      J._test_env_path("EVENTVIEWER_FAKE_JOURNAL") is None, f"rejects suspicious path {bad!r}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_evtread_requires_prefixes():
    """evtread fails closed when NFUA_AUTOMATION_PREFIXES is unset, empty, or parses zero prefixes."""
    if os.path.basename(J.HELPER) == "fake_evtread.py":
        return
    base_env = {k: v for k, v in os.environ.items()
                if k not in ("NFUA_AUTOMATION_PREFIXES", "NFUA_AUTOMATION_SCOPES")}
    for label, extra in (("unset", {}), ("empty", {"NFUA_AUTOMATION_PREFIXES": ""}),
                         ("commas only", {"NFUA_AUTOMATION_PREFIXES": ",,,"})):
        env = dict(base_env, **extra)
        r = subprocess.run([J.HELPER, "--flags", "0", "--first", "1"],
                           capture_output=True, env=env, timeout=10)
        check(r.returncode == 2 and not r.stdout and b"NFUA_AUTOMATION_PREFIXES" in r.stderr,
              f"evtread fails closed when NFUA_AUTOMATION_PREFIXES is {label} (rc={r.returncode})")


if __name__ == "__main__":
    SCRATCH = os.environ.get("TMPDIR") or tempfile.gettempdir()
    JDIR = next((os.path.join("/var/log/journal", d) for d in os.listdir("/var/log/journal")), "")
    if not os.access(J.HELPER, os.X_OK):
        root_dir = os.path.dirname(HERE)
        if os.access(root_dir, os.W_OK):
            subprocess.run(["sh", os.path.join(root_dir, "build.sh")], check=True)
        else:
            built = os.path.join(SCRATCH, f"evtread-test-{os.getpid()}")
            subprocess.run(["gcc", "-O2", "-Wall", "-Wextra", "-o", built,
                            os.path.join(root_dir, "evtread.c"), "-l:libsystemd.so.0"], check=True)
            J.HELPER = built
            os.environ["EVENTVIEWER_EVTREAD"] = built
    specs = J.standard_logs()
    t0 = time.time()
    system = J.load_sync(specs["system"])
    for name, fn, args in (("event ids", test_event_ids, ()), ("evtread fail-closed", test_evtread_requires_prefixes, ()),
                           ("test env priv", test_test_env_privilege, ()),
                           ("filters", test_filters, (system,)),
                           ("sort", test_sort, (system,)), ("multiline", test_multiline, (system,)),
                           ("setup", test_setup, ()), ("crashes", test_crashes, ()),
                           ("export", test_export, (system,)),
                           ("counts", test_counts, (specs, system)), ("units", test_units, ()),
                           ("odd data", test_odd_data, (specs,)), ("live", test_live, ()),
                           ("readers", test_readers_agree, (specs,)), ("split", test_split, (specs,)),
                           ("saved filters", test_saved_filters, ())):
        t = time.time()
        fn(*args)
        print(f"{name}: {time.time() - t:.1f} s")
    print(f"\n{CHECKS - len(FAILS)}/{CHECKS} checks passed in {time.time() - t0:.0f} s")
    sys.exit(1 if FAILS else 0)
