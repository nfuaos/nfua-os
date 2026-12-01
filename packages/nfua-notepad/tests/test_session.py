"""Session restore tests: real Notepad processes on the private hidden screen of the shared harness (nfua_hidden).  Process A edits
and is killed (SIGKILL / SIGTERM) or closes; process B starts and must restore exactly.

    python3 tests/test_session.py [case ...]
"""

import hashlib
import json
import os
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

ROOT = C.ROOT
DISPLAY = None
SB = None
SESS = None
FAIL = []
PASSED = [0]

PRE = r'''
import os, sys, time, json, threading
sys.path.insert(0, ROOT)
import notepad as N, dialogs as D, session as SS
from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtWidgets import QApplication
ANS = []
PROMPTS = []
def _ask(self):
    lab = self.findChild(D.QLabel, "PromptInstruction")
    PROMPTS.append(lab.text() if lab else self.windowTitle())
    return ANS.pop(0) if ANS else self.cancel_index
D.Prompt.ask = _ask
D.message = lambda *a, **k: PROMPTS.append(a[2] if len(a) > 2 else "")
def at(ms, fn):
    QTimer.singleShot(ms, fn)
def report(**kw):
    with open(os.environ["REPORT"], "a") as f:
        f.write(json.dumps(kw) + "\n")
def wait_loaded(ws, then):
    if any(w.loader is not None for w in ws):
        return at(10, lambda: wait_loaded(ws, then))
    then()
def state(w):
    return dict(text=w.ed.buf.full_text(), path=w.path, enc=w.enc.key, eol=w.ed.buf.default_eol,
                modified=w.ed.is_modified(), cur=list(w.ed.cur), title=w.windowTitle(), wrap=w.ed.wrap,
                note=w.enc_note)
'''


def env_for(name):
    return dict(os.environ, DISPLAY=DISPLAY, QT_QPA_PLATFORM="xcb", QT_SCREEN_SCALE_FACTORS="2", NFUA_COMMON_LEAVE="return",
                NFUA_NOTEPAD_SESSIONS=SESS, NFUA_NOTEPAD_SETTINGS=os.path.join(SB, "settings.json"),
                XDG_CACHE_HOME=os.path.join(SB, "cache"), REPORT=os.path.join(SB, name + ".report"),
                PYTHONDEVMODE="1")


def start(name, code, args=()):
    script = PRE.replace("ROOT", repr(ROOT)) + code + \
        f"\nsys.exit(N.main(['notepad'] + {list(args)!r}))\n"
    rep = os.path.join(SB, name + ".report")
    if os.path.exists(rep):
        os.unlink(rep)
    return subprocess.Popen([sys.executable, "-X", "faulthandler", "-c", script], env=env_for(name),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=SB)


def reports(name):
    rep = os.path.join(SB, name + ".report")
    out = {}
    if os.path.exists(rep):
        with open(rep) as f:
            for l in f:
                out.update(json.loads(l))
    return out


def wait_report(name, key, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        r = reports(name)
        if key in r:
            return r
        time.sleep(0.02)
    return reports(name)


def finish(p, timeout=60):
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        out, err = p.communicate()
        return None, err
    return p.returncode, "\n".join(l for l in err.splitlines() if "propagateSize" not in l and "does not support raise" not in l)


def check(cond, msg):
    if cond:
        PASSED[0] += 1
    else:
        FAIL.append(msg)
        print("FAIL:", msg)


def entries():
    try:
        return sorted(n for n in os.listdir(SESS) if n.endswith(".json"))
    except OSError:
        return []


def clean_sessions():
    import shutil
    if os.path.isdir(SESS):
        shutil.rmtree(C.fenced(SESS))


RESTORER = '''
def go(app, w):
    ANS[:] = ANSWERS
    def later():
        ws = list(app.windows)
        def done():
            report(prompts=PROMPTS, windows=[state(x) for x in app.windows])
            for x in list(app.windows):
                x.ed.set_clean()
                x.session_delete()
                x.close()
        wait_loaded(ws, done)
    at(CLOSE_MS, later)
N._MAIN_HOOK = go
'''


def restorer(name, answers=(0,), extra="", args=(), close_ms=None):
    close_ms = close_ms or (6000 if extra else 400)
    p = start(name, RESTORER.replace("ANSWERS", repr(list(answers))).replace("CLOSE_MS", str(close_ms)) + extra, args)
    r = wait_report(name, "windows")
    rc, err = finish(p)
    check(rc == 0, f"{name}: restorer exit {rc} {err[-600:]}")
    return r


# ------------------------------------------------------------------------------------------
def case_kill_after_autosave():
    clean_sessions()
    f = C.write(os.path.join(SB, "uk.txt"), "Привіт\r\nсвіт\r\n".encode("cp1251"))
    a = start("a1", '''
def go(app, w):
    def typed():
        w.ed.set_cursor((1, 4)); w.ed.insert_text("!", typing="type")
        w.ed.set_cursor((0, 0)); w.ed.insert_text("Ой, ", typing="type")
        at(2300, lambda: report(saved=SS.list_entries() != [], text=w.ed.buf.full_text()))
    wait_loaded([w], lambda: at(50, typed))
N._MAIN_HOOK = go
''', [f])
    r = wait_report("a1", "saved")
    a.send_signal(signal.SIGKILL)
    finish(a)
    check(r.get("saved"), "a1: an autosave entry exists 1.5 s after typing stopped")
    check(len(entries()) == 1, f"a1: one entry {entries()}")
    mode = oct(os.stat(SESS).st_mode & 0o777)
    check(mode == "0o700", f"sessions folder mode {mode}")
    b = restorer("b1")
    ws = b.get("windows", [])
    check(len(b.get("prompts", [])) == 1 and "didn't close properly" in b["prompts"][0], f"b1: restore offered {b.get('prompts')}")
    check(len(ws) == 1, f"b1: one restored window {len(ws)}")
    if ws:
        w = ws[0]
        check(w["text"] == r["text"] == "Ой, Привіт\r\nсвіт!\r\n", f"b1: text {w['text']!r}")
        check(w["path"] == f and w["enc"] == "cp1251" and w["eol"] == "\r\n", f"b1: path/enc/eol {w['path']} {w['enc']} {w['eol']!r}")
        check(w["modified"] and w["title"].startswith("*"), "b1: restored text stays unsaved")
        check(w["cur"] == [0, 4], f"b1: cursor {w['cur']}")
    with open(f, "rb") as fh:
        check(fh.read() == "Привіт\r\nсвіт\r\n".encode("cp1251"), "b1: file on disk untouched by restore")
    check(entries() == [], f"b1: entry gone once the restored window was saved/clean-closed {entries()}")


def case_kill_mid_typing():
    clean_sessions()
    a = start("a2", '''
def go(app, w):
    def burst(i=[0]):
        w.ed.insert_text("x", typing="type"); i[0] += 1
        if i[0] % 25 == 0:
            report(**{f"typed_{i[0]}": time.time()})
        at(20, burst)
    at(50, burst)
N._MAIN_HOOK = go
''')
    time.sleep(9.0)
    a.send_signal(signal.SIGKILL)
    t_kill = time.time()
    finish(a)
    ra = reports("a2")
    b = restorer("b2")
    ws = b.get("windows", [])
    check(len(ws) == 1, f"b2: restored window during continuous typing {len(ws)}")
    if ws:
        n = len(ws[0]["text"])
        typed_before = max([int(k.split("_")[1]) for k, v in ra.items() if v < t_kill - 5.5] or [0])
        check(set(ws[0]["text"]) <= {"x"} and n >= typed_before,
              f"b2: restored {n} chars, at least {typed_before} expected (typing every 20 ms, autosave every 5 s)")
        print(f"   kill mid-typing: restored {n} of ~{max(int(k.split('_')[1]) for k in ra) if ra else 0} typed chars")


def case_truncation():
    """Power-loss-like damage: truncated metadata, truncated newest snapshot, both."""
    for variant in ("meta", "snapshot", "snapshot_only_one"):
        clean_sessions()
        a = start("a3", '''
def go(app, w):
    w.ed.insert_text("first version of the text\\n" * 50, typing="type")
    def second():
        w.ed.insert_text("second edit\\n")
        at(2200, lambda: report(text=w.ed.buf.full_text(), done=1))
    at(2200, second)
N._MAIN_HOOK = go
''')
        r = wait_report("a3", "done")
        a.send_signal(signal.SIGKILL)
        finish(a)
        names = sorted(os.listdir(SESS))
        snaps = sorted([n for n in names if n.endswith(".z")], key=lambda n: int(n.split(".")[1]))
        meta = [n for n in names if n.endswith(".json")]
        if variant == "meta":
            with open(os.path.join(SESS, meta[0]), "r+b") as fh:
                fh.truncate(20)
        else:
            if variant == "snapshot_only_one" and len(snaps) > 1:
                os.unlink(os.path.join(SESS, snaps[0]))
            newest = os.path.join(SESS, snaps[-1])
            size = os.path.getsize(newest)
            with open(newest, "r+b") as fh:
                fh.truncate(size // 2)
        b = restorer("b3")
        ws = b.get("windows", [])
        check(len(ws) == 1, f"truncation {variant}: something restored {len(ws)} {names}")
        if ws:
            t = ws[0]["text"]
            if variant == "meta":
                check(t == r["text"], f"truncation meta: full text from the snapshot ({len(t)} vs {len(r['text'])})")
            elif variant == "snapshot":
                check(t == "first version of the text\n" * 50 and "older autosave" in ws[0]["note"],
                      f"truncation snapshot: previous generation restored ({len(t)}) note={ws[0]['note']!r}")
            else:
                check(len(t) > 0 and r["text"].startswith(t) and "part" in ws[0]["note"],
                      f"truncation only snapshot: partial text restored ({len(t)} of {len(r['text'])})")
        print(f"   truncation {variant}: restored {len(ws[0]['text']) if ws else 0} chars")


def case_two_windows():
    clean_sessions()
    a = start("a4", '''
def go(app, w):
    w.ed.insert_text("window one")
    w2 = app.new_window(); w2.ed.insert_text("window two\\n2nd line")
    w3 = app.new_window(); w3.ed.insert_text("saved later");
    def later():
        p = os.path.join(os.environ["SB"], "w3.txt"); w3.path = p; w3.file_save()
        at(2000, lambda: report(done=1, n=len(SS.list_entries())))
    at(1800, later)
N._MAIN_HOOK = go
''')
    r = wait_report("a4", "done")
    a.send_signal(signal.SIGTERM)          # SIGTERM path flushes too
    rc, err = finish(a)
    check(rc == 0, f"a4: SIGTERM exit {rc} {err[-300:]}")
    check(r.get("n") == 2, f"a4: saved window's entry removed ({r.get('n')} entries)")
    b = restorer("b4")
    texts = sorted(w["text"] for w in b.get("windows", []))
    check(texts == ["window one", "window two\n2nd line"], f"b4: both windows restored {texts}")


def case_keep_on_close():
    clean_sessions()
    with open(os.path.join(SB, "settings.json"), "w") as fh:
        json.dump({"keep_on_close": True}, fh)
    a = start("a5", '''
def go(app, w):
    w.ed.insert_text("kept on close")
    at(300, w.close)
N._MAIN_HOOK = go
''')
    rc, err = finish(a)
    check(rc == 0, f"a5: normal close exit {rc} {err[-300:]}")
    b = restorer("b5", answers=())
    ws = b.get("windows", [])
    check(not b.get("prompts") and len(ws) == 1 and ws[0]["text"] == "kept on close",
          f"b5: restored directly without a prompt {b.get('prompts')} {[w['text'] for w in ws]}")
    os.unlink(os.path.join(SB, "settings.json"))


def case_dont_save_and_discard():
    clean_sessions()
    a = start("a6", '''
def go(app, w):
    w.ed.insert_text("will be thrown away")
    def close():
        ANS[:] = [1]            # Don't Save
        w.close()
    at(2000, close)
N._MAIN_HOOK = go
''')
    rc, err = finish(a)
    check(rc == 0 and entries() == [], f"a6: Don't Save removes the entry {entries()}")
    # discard from a crash prompt
    a = start("a7", '''
def go(app, w):
    w.ed.insert_text("crash text")
    at(2000, lambda: report(done=1))
N._MAIN_HOOK = go
''')
    wait_report("a7", "done")
    a.send_signal(signal.SIGKILL)
    finish(a)
    b = restorer("b7", answers=(1,))      # Discard
    check(len(b.get("windows", [])) == 1 and b["windows"][0]["text"] == "" and entries() == [],
          f"b7: Discard removes the entries {entries()}")
    # Not Now keeps them for later
    a = start("a8", '''
def go(app, w):
    w.ed.insert_text("later")
    at(2000, lambda: report(done=1))
N._MAIN_HOOK = go
''')
    wait_report("a8", "done")
    a.send_signal(signal.SIGKILL)
    finish(a)
    restorer("b8", answers=(2,))
    check(len(entries()) == 1, f"b8: Not Now keeps the entry {entries()}")


def case_live_owner_not_stolen():
    clean_sessions()
    a = start("a9", '''
def go(app, w):
    w.ed.insert_text("still open elsewhere")
    at(2000, lambda: report(done=1))
    at(9000, lambda: (w.ed.set_clean(), w.session_delete(), at(300, w.close)))
N._MAIN_HOOK = go
''')
    wait_report("a9", "done")
    b = restorer("b9", answers=(0,))
    check(not b.get("prompts") and all(w["text"] == "" for w in b.get("windows", [])),
          f"b9: entry of a running Notepad is left alone {b.get('prompts')}")
    finish(a)


def case_disk_changed_after_restore():
    clean_sessions()
    f = C.write(os.path.join(SB, "changed.txt"), b"original\n")
    a = start("a10", '''
def go(app, w):
    wait_loaded([w], lambda: (w.ed.insert_text("edit "), at(2000, lambda: report(done=1))))
N._MAIN_HOOK = go
''', [f])
    wait_report("a10", "done")
    a.send_signal(signal.SIGKILL)
    finish(a)
    time.sleep(0.02)
    C.write(f, b"changed by another program\n")
    b = restorer("b10", answers=(0, 1), extra='''
_orig_go = N._MAIN_HOOK
def go2(app, w):
    _orig_go(app, w)
    def try_save():
        for x in app.windows:
            if x.path:
                report(save_result=x.file_save())
    at(1500, try_save)
N._MAIN_HOOK = go2
''')
    with open(f, "rb") as fh:
        data = fh.read()
    check(data == b"changed by another program\n", "b10: restored text never overwrites a file changed on disk silently")
    check(any("changed by another program" in p for p in b.get("prompts", [])), f"b10: warned {b.get('prompts')}")


def case_encodings():
    samples = [("utf16.txt", b"\xff\xfe" + "Hi Ї\r\nтест".encode("utf-16-le"), "utf-16-le"),
               ("koi.txt", "Привіт світ\n".encode("koi8_u"), "koi8-u"),
               ("badutf8.txt", "Привіт ".encode() * 40 + b"\xff\xfe" + "кінець".encode(), "utf-8"),
               ("mixed.txt", b"a\r\nb\nc\rd", "utf-8"),
               ("bin.dat", bytes(range(256)), "latin-1"),
               ("bom.txt", b"\xef\xbb\xbfwith bom\n", "utf-8-bom")]
    for name, data, enc in samples:
        clean_sessions()
        f = C.write(os.path.join(SB, name), data)
        a = start("a11", '''
ANS[:] = [0]
def go(app, w):
    def edit():
        w.ed.set_cursor((0, 0)); w.ed.insert_text("Z")
        at(2000, lambda: report(done=1, enc=w.enc.key))
    wait_loaded([w], edit)
N._MAIN_HOOK = go
''', [f])
        ra = wait_report("a11", "done")
        a.send_signal(signal.SIGKILL)
        finish(a)
        b = restorer("b11", answers=(0,), extra='''
_orig_go = N._MAIN_HOOK
def go2(app, w):
    _orig_go(app, w)
    def save():
        for x in app.windows:
            if x.path:
                report(saved=x.file_save(), enc_after=x.enc.key)
    at(1000, save)
N._MAIN_HOOK = go2
''')
        with open(f, "rb") as fh:
            out = fh.read()
        e = __import__("textio").BY_KEY[ra.get("enc", enc)]
        expected = e.bom + __import__("textio").encode_text("Z", e) + data[len(e.bom):]
        check(ra.get("enc") == enc and b.get("enc_after") == enc and out == expected,
              f"encoding {name}: {ra.get('enc')}->{b.get('enc_after')} bytes ok={out == expected} {out[:30]!r}")


def case_huge():
    clean_sessions()
    big = C.write(os.path.join(SB, "huge.txt"), b"lorem ipsum dolor sit amet, \xd0\xbf\xd1\x80\xd0\xb8\xd0\xb2\xd1\x96\xd1\x82\r\n" * 2_800_000)
    a = start("a12", '''
def go(app, w):
    def edit():
        w.ed.set_cursor((1_400_000, 3)); w.ed.insert_text("EDIT", typing="type")
        gaps = []
        last = [time.perf_counter()]
        def typing(i=[0]):
            now = time.perf_counter(); gaps.append(now - last[0]); last[0] = now
            t0 = time.perf_counter()
            w.ed.insert_text("k", typing="type"); w.ed.viewport().repaint()
            gaps.append(-(time.perf_counter() - t0))
            i[0] += 1
            if i[0] < 120:
                at(25, typing)
            else:
                def fin():
                    if w.app.writer.busy or w.app.writer.pending:
                        return at(50, fin)
                    keys = [x for x in gaps if x < 0]
                    stats = w.app.writer.stats
                    report(done=1, text_sha=__import__("hashlib").sha256(w.ed.buf.full_text().encode("utf-8", "surrogatepass")).hexdigest(),
                           max_key_ms=max(-x for x in keys) * 1000, max_gap_ms=max(x for x in gaps if x > 0) * 1000,
                           writes=[(round(s, 3), b) for _, s, b in stats],
                           snap_ms=w._snap_ms if hasattr(w, "_snap_ms") else None)
                at(2500, fin)
        typing()
    wait_loaded([w], edit)
N._MAIN_HOOK = go
''', [big])
    r = wait_report("a12", "done", timeout=180)
    a.send_signal(signal.SIGKILL)
    finish(a)
    zsize = sum(os.path.getsize(os.path.join(SESS, n)) for n in os.listdir(SESS) if n.endswith(".z"))
    t0 = time.time()
    b = restorer("b12", extra='''
_orig_go = N._MAIN_HOOK
def go2(app, w):
    t = time.perf_counter()
    _orig_go(app, w)
    def chk():
        ws = [x for x in app.windows if x.loader is None and x.path]
        if not ws:
            return at(20, chk)
        report(restore_s=time.perf_counter() - t, sha=__import__("hashlib").sha256(ws[0].ed.buf.full_text().encode("utf-8", "surrogatepass")).hexdigest())
    at(10, chk)
N._MAIN_HOOK = go2
''')
    check(b.get("sha") == r.get("text_sha"), "huge: 100 MB restore is exact")
    check(r.get("max_key_ms", 999) < 50, f"huge: typing never blocked by autosave (max key {r.get('max_key_ms')} ms)")
    print(f"   huge (106 MB): writes {r.get('writes')} (s, bytes); snapshot files {zsize / 1e6:.1f} MB; "
          f"max key {r.get('max_key_ms', 0):.1f} ms, max gap between 25 ms key timers {r.get('max_gap_ms', 0):.0f} ms; "
          f"restore {b.get('restore_s', 0):.2f} s")


CASES = [case_kill_after_autosave, case_kill_mid_typing, case_truncation, case_two_windows, case_keep_on_close,
         case_dont_save_and_discard, case_live_owner_not_stolen, case_disk_changed_after_restore, case_encodings,
         case_huge]


def main():
    global SB, SESS
    want = sys.argv[1:]
    SB = C.fresh_dir("session")
    SESS = os.path.join(SB, "sessions")
    os.environ["SB"] = SB
    os.makedirs(os.path.join(SB, "cache"))
    global DISPLAY
    DISPLAY = C.display()
    try:
        for c in CASES:
            if want and c.__name__[5:] not in want:
                continue
            n = len(FAIL)
            t0 = time.time()
            try:
                c()
            except Exception:
                import traceback
                traceback.print_exc()
                FAIL.append(c.__name__ + " crashed")
            print(f"{'ok  ' if len(FAIL) == n else 'FAIL'} {c.__name__} ({time.time() - t0:.1f}s)")
    finally:
        pass
    import shutil
    shutil.rmtree(C.fenced(SB), ignore_errors=True)
    print(f"session: {PASSED[0]} checks passed, {len(FAIL)} failed")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
