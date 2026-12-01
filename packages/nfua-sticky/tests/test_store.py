"""The notes on disk without a screen: saving, reading, broken files left alone, the 7-day
"Recently deleted", search, the read-only listing, the rich-text cleaning and the gate."""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_sticky import wire  # noqa: E402,F401
from nfua_common import automation, testing  # noqa: E402

testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

work = tempfile.mkdtemp(prefix="sticky-store-", dir=os.environ.get("W") or None)
os.environ["XDG_CONFIG_HOME"] = os.path.join(work, "config")
os.environ["XDG_DATA_HOME"] = os.path.join(work, "data")
for k in [k for k in os.environ if automation.is_marker(k)]:
    del os.environ[k]

from nfua_sticky import store  # noqa: E402

t = Checks("store")
NOW = 1_800_000_000.0


def basics():
    t.ok(store.notes_dir().startswith(os.path.join(work, "data", "nfua", "sticky")), "notes under the data folder",
         store.notes_dir())
    t.eq(store.load_all(), ([], []), "no folder yet: no notes, nothing unreadable")
    n = store.new_note("Milk\nBread & <butter>", now=NOW)
    t.eq(n["colour"], "yellow", "a new note has the default colour")
    t.eq(n["html"], "Milk<br>Bread &amp; &lt;butter&gt;", "plain text becomes escaped rich text")
    t.ok(n["open"] and n["deleted"] is None, "a new note is open, not deleted")
    store.save(n)
    p = store.note_path(n["id"])
    t.ok(os.path.isfile(p), "saved as its own file")
    t.eq(oct(os.stat(store.notes_dir()).st_mode & 0o777), "0o700", "the notes folder is private")
    t.eq(store.load(n["id"])["text"], "Milk\nBread & <butter>", "read back")
    t.eq(json.load(open(p))["version"], 1, "file format 1")
    t.eq([f for f in os.listdir(store.notes_dir()) if not f.endswith(".json")], [], "no temp file left behind")
    t.raises(ValueError, lambda: store.note_path("../../etc/passwd"), "a strange id is no path")
    t.eq(store.title(n), "Milk", "the title is the first line")
    t.eq(store.title({"text": "\n\n  x  \n"}), "x", "blank lines skipped")
    t.eq(store.title({"text": "a" * 100}, 10), "aaaaaaaaa…", "long titles cut")


def colours_and_settings():
    os.makedirs(os.path.dirname(store.settings_path()), exist_ok=True)
    with open(store.settings_path(), "w") as f:
        json.dump({"colour": "blue", "font_size": 99}, f)
    s = store.settings()
    t.eq(s["colour"], "blue", "default colour from the settings")
    t.eq(s["font_size"], 12, "a value out of range = default")
    t.eq(store.new_note("x")["colour"], "blue", "new note in the set colour")
    t.eq(store.new_note("x", colour="pink")["colour"], "pink", "asked colour wins")
    t.eq(store.new_note("x", colour="orange")["colour"], "blue", "unknown colour = default")
    t.eq(len(store.COLOURS), 6, "six colours")
    os.remove(store.settings_path())


def broken_files():
    d = store.notes_dir()
    with open(os.path.join(d, "0123456789abcdef.json"), "w") as f:
        f.write("{not json")
    with open(os.path.join(d, "fedcba9876543210.json"), "w") as f:
        json.dump({"id": "0000000000000000", "text": "wrong name"}, f)
    with open(os.path.join(d, "notes.txt"), "w") as f:
        f.write("other file")
    notes, bad = store.load_all()
    t.eq(sorted(bad), ["0123456789abcdef.json", "fedcba9876543210.json"], "unreadable files are reported")
    t.eq(len(notes), 1, "the good note is still read")
    store.purge(notes, now=NOW)
    t.ok(os.path.exists(os.path.join(d, "0123456789abcdef.json")), "a broken file is never removed")
    t.ok(os.path.exists(os.path.join(d, "fedcba9876543210.json")), "a bad file is never removed")
    t.eq(store.clean({"id": "abcdef0123456789", "geometry": [1, 2, "x", 4], "colour": "red", "created": True})["geometry"],
         None, "a bad geometry is dropped")
    c = store.clean({"id": "abcdef0123456789", "colour": "red", "created": 5, "on_top": 1})
    t.eq((c["colour"], c["created"], c["modified"], c["on_top"]), ("yellow", 5.0, 5.0, True), "clean fills the fields")
    t.eq(store.clean({"id": "XYZ"}), None, "a bad id is no note")
    for f in ("0123456789abcdef.json", "fedcba9876543210.json", "notes.txt"):
        os.remove(os.path.join(d, f))


def deleted_and_purge():
    a = store.new_note("keep me", now=NOW)
    b = store.new_note("old one", now=NOW)
    c = store.new_note("fresh delete", now=NOW)
    b["deleted"] = NOW - 8 * 86400
    c["deleted"] = NOW - 6 * 86400
    for n in (a, b, c):
        store.save(n)
    notes, _bad = store.load_all()
    gone = store.purge(notes, now=NOW)
    t.eq(gone, [b["id"]], "deleted more than 7 days ago: removed")
    t.ok(store.load(c["id"]) is not None, "deleted 6 days ago: still there")
    t.ok(store.load(a["id"]) is not None, "a normal note is never purged")
    lst = store.listing()
    t.eq(sorted(r["title"] for r in lst["notes"]), ["Milk", "keep me"], "listing: notes")
    t.eq([r["title"] for r in lst["recently_deleted"]], ["fresh delete"], "listing: recently deleted")
    t.ok("html" not in lst["notes"][0], "listing has no rich text")
    t.ok(store.matches(a, "KEEP"), "search ignores case")
    t.ok(store.matches(a, "me keep"), "search words in any order")
    t.ok(not store.matches(a, "milk"), "search misses")
    t.ok(store.matches(a, "  "), "empty search = all")
    t.ok(store.is_empty({"text": " \n "}) and not store.is_empty(a), "empty note")


def html_clean():
    h = ('<html><head></head><body style=" font-family:\'Some Face\'; font-size:24px; font-weight:400; '
         'font-style:normal;">\n<p><span style=" font-weight:700;">B</span></p></body></html>')
    out = store.clean_html(h)
    t.ok("font-size" not in out.split("<p>")[0] and "Some Face" not in out, "document font dropped", out)
    t.ok("font-weight:700" in out, "bold of a word kept")


def gate():
    n = store.new_note("gated", now=NOW)
    for var, val in (("CLAUDE_TEST_GATE", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "work")):
        os.environ[var] = val
        try:
            t.ok(store.GATE_TEXT in (store.gate() or ""), "gate closed for %s=%s" % (var, val))
            t.raises(PermissionError, lambda: store.save(n), "save refused (%s)" % var)
            t.raises(PermissionError, lambda: store.remove_file(n["id"]), "remove refused (%s)" % var)
            t.eq(store.purge([dict(n, deleted=1.0)], now=NOW), [], "purge does nothing (%s)" % var)
            t.ok(store.load(n["id"]) is None, "nothing written (%s)" % var)
            t.ok(store.listing()["notes"], "reading still works (%s)" % var)
        finally:
            del os.environ[var]
    t.eq(store.gate({"NFUA_STICKY_READONLY": "1"})[:9], "Read-only", "read-only switch")
    t.eq(store.gate({}), None, "open otherwise")
    t.eq(store.peer_gate(os.getpid()), None, "own process passes")
    # peer_gate checks /proc/<pid>/environ for CLAUDE*, ANTIGRAVITY_*, AGY_*
    import subprocess
    for var, val in (("CLAUDE_TEST_PEER", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "work")):
        child_env = dict(os.environ, **{var: val})
        p = subprocess.Popen(
            [sys.executable, "-c", "import sys, time; sys.stdout.write('ok\\n'); sys.stdout.flush(); time.sleep(10)"],
            env=child_env, stdout=subprocess.PIPE)
        try:
            p.stdout.readline()
            t.ok(store.GATE_TEXT in (store.peer_gate(p.pid) or ""), "peer_gate refuses child with %s" % var)
        finally:
            p.terminate()
            p.wait(timeout=5)
    # fail-closed invalid pids and fake /proc parent-chain edge cases
    import tempfile
    for bad_pid in (0, -1, 1, False, True, None, "123"):
        t.ok(store.GATE_TEXT in (store.peer_gate(bad_pid) or ""), "peer_gate refuses invalid pid %r" % (bad_pid,))

    with tempfile.TemporaryDirectory() as proc:
        def mkproc(p, ppid, env=b"PATH=/bin\0"):
            d = os.path.join(proc, str(p))
            os.makedirs(d, exist_ok=True)
            if env is not None:
                with open(os.path.join(d, "environ"), "wb") as f:
                    f.write(env)
            if ppid is not None:
                with open(os.path.join(d, "stat"), "wb") as f:
                    f.write(b"%d (app) S %d 1 1 0 -1 0\n" % (p, ppid))

        mkproc(100, 1)
        t.eq(store.peer_gate(100, proc=proc), None, "peer_gate allows clean fake proc chain")
        mkproc(101, 1, env=None)
        t.ok(store.GATE_TEXT in (store.peer_gate(101, proc=proc) or ""), "peer_gate fails closed on unreadable environ")
        mkproc(102, 103)
        mkproc(103, 1, env=b"ANTIGRAVITY_AGENT=1\0")
        t.ok(store.GATE_TEXT in (store.peer_gate(102, proc=proc) or ""), "peer_gate catches agent marker in parent")
        mkproc(104, None)
        t.ok(store.GATE_TEXT in (store.peer_gate(104, proc=proc) or ""), "peer_gate fails closed on unreadable stat")
        mkproc(105, 0)
        t.ok(store.GATE_TEXT in (store.peer_gate(105, proc=proc) or ""), "peer_gate fails closed on ppid <= 0")
        mkproc(106, 107)
        mkproc(107, 106)
        t.ok(store.GATE_TEXT in (store.peer_gate(106, proc=proc) or ""), "peer_gate fails closed on parent cycle")
        mkproc(108, 109)
        mkproc(109, 1, env=None)
        t.ok(store.GATE_TEXT in (store.peer_gate(108, proc=proc) or ""), "peer_gate fails closed on own-uid unreadable parent environ")
        for idx in range(200, 200 + automation.MAX_DEPTH + 1):
            mkproc(idx, idx + 1)
        mkproc(200 + automation.MAX_DEPTH + 1, 1)
        t.ok(store.GATE_TEXT in (store.peer_gate(200, proc=proc) or ""), "peer_gate fails closed past MAX_DEPTH")


for fn in (basics, colours_and_settings, broken_files, deleted_and_purge, html_clean, gate):
    t.section(fn)
sys.exit(t.finish())
