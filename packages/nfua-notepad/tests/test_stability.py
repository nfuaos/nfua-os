"""Crash / stability stress: every scenario runs as its own real Notepad process on a private hidden
X screen (never :0) with ``-X faulthandler`` and ``PYTHONDEVMODE=1``; the process must exit 0 with
no fatal error, traceback or unclosed-resource warning on stderr.

    python3 tests/test_stability.py [scenario ...]        (run through tests/run_all.sh: needs the private hidden screen of nfua_hidden)
"""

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
FAIL = []
RESULTS = []

# Driver code runs inside the Notepad process: it starts the app like main() does, then plays a
# scenario with timers.  The process exits through the normal Qt shutdown path.
DRIVER = r'''
import os, sys, time, json, threading, signal
sys.path.insert(0, ROOT)
import notepad as N, dialogs as D
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication
ANS = []
D.Prompt.ask = lambda self: ANS.pop(0) if ANS else self.cancel_index
D.message = lambda *a, **k: None
def at(ms, fn):
    QTimer.singleShot(ms, fn)
def report(**kw):
    with open(os.environ["STRESS_REPORT"], "a") as f:
        f.write(json.dumps(kw) + "\n")
def rss():
    with open("/proc/self/status") as f:
        for l in f:
            if l.startswith("VmRSS"):
                return int(l.split()[1]) // 1024
def wfile(p, data, mode="w"):
    with open(p, mode) as f:
        f.write(data)
def rfile(p, mode="r"):
    with open(p, mode) as f:
        return f.read()
SCENARIO
'''

BIG = None


def scenarios():
    big = BIG
    sb = SB
    return {
        # close the only window while a 100 MB file is still loading -> app quits mid-load
        "close_during_load": f'''
N._MAIN_HOOK = lambda app, w: (w.open_path({big!r}, confirmed=True), at(60, w.close))
''',
        # same, but quit through File > Exit equivalent with the loader thread still busy
        "quit_during_load_two_windows": f'''
def go(app, w):
    w.open_path({big!r}, confirmed=True)
    w2 = app.new_window(); w2.open_path({big!r}, confirmed=True)
    at(40, w.close); at(45, w2.close)
N._MAIN_HOOK = go
''',
        # unsaved changes: Cancel keeps the window, Don't Save closes it
        "save_prompt_choices": f'''
def go(app, w):
    w.ed.insert_text("unsaved text")
    ANS[:] = [2]
    w.close()
    report(after_cancel=len(app.windows))
    p = os.path.join({sb!r}, "saved.txt")
    w.path = p
    ANS[:] = [0]           # Save
    at(50, w.close)
N._MAIN_HOOK = go
''',
        "dont_save_closes": '''
def go(app, w):
    w.ed.insert_text("x")
    ANS[:] = [1]
    at(30, w.close)
N._MAIN_HOOK = go
''',
        # a second window opens while the first one is closing
        "open_while_closing": '''
def go(app, w):
    def swap():
        w.close()
        w2 = app.new_window()
        w2.ed.insert_text("second")
        at(50, lambda: (w2.ed.set_clean(), w2.close()))
    at(20, swap)
N._MAIN_HOOK = go
''',
        # 200 windows opened and closed, RSS and threads must stay flat
        "open_close_cycles": f'''
def go(app, w):
    p = os.path.join({sb!r}, "small.py")
    stats = []
    def cycle(i=[0]):
        n = i[0]; i[0] += 1
        x = app.new_window()
        x.open_path(p, confirmed=True)
        x.a_super.setChecked(n % 2 == 0)
        x.ed.insert_text("edit")
        x.ed.set_clean()
        x.find_open(); x.find_dlg.close()
        x.close()
        if n % 50 == 0:
            import gc; gc.collect()
            stats.append((rss(), threading.active_count(), len(app.windows)))
        if n < 200:
            at(0, cycle)
        else:
            report(stats=stats)
            w.close()
    at(10, cycle)
N._MAIN_HOOK = go
''',
        # every dialog shown and cancelled
        "dialogs_cancelled": '''
def go(app, w):
    from PyQt6.QtWidgets import QApplication, QDialog
    def cancel_next():
        for d in QApplication.topLevelWidgets():
            if isinstance(d, QDialog) and d.isVisible():
                d.reject()
    def run(fn):
        at(150, cancel_next)
        fn()
    seq = [w.file_open, w.file_save_as, w.page_setup, w.goto, w.choose_font, w.about, w.print_doc]
    def step(i=[0]):
        if i[0] < len(seq):
            run(seq[i[0]]); i[0] += 1; at(30, step)
        else:
            w.find_open(); w.replace_open(); w.repl_dlg.close()
            at(30, w.close)
    at(20, step)
N._MAIN_HOOK = go
''',
        # file deleted / folder removed / disk full while open
        "external_changes": f'''
def go(app, w):
    import shutil, subprocess
    d = os.path.join({sb!r}, "ext"); os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "a.txt"); wfile(p, "one\\n")
    w.open_path(p, confirmed=True)
    def step2():
        os.unlink(p)
        w.ed.insert_text("two ")
        ok1 = w.file_save()                       # recreates the deleted file
        shutil.rmtree(d)
        w.ed.insert_text("three ")
        orig = D.FileDialog.exec
        D.FileDialog.exec = lambda self: 0
        ok2 = w.file_save()                       # folder gone: message, then Save As (cancelled)
        D.FileDialog.exec = orig
        full = os.path.join({sb!r}, "full")
        q = os.path.join(full, "f.txt")
        ok3 = None
        if os.path.ismount(full):
            wfile(q, "old")
            w.path = q
            w.disk = None
            w.ed.insert_text("x" * 3_000_000)
            D.FileDialog.exec = lambda self: 0
            ok3 = w.file_save()                   # ENOSPC
            D.FileDialog.exec = orig
            report(full_kept=rfile(q) == "old", tmp_left=[n for n in os.listdir(full) if n.endswith(".nptmp")])
        report(saved_deleted=ok1, folder_gone=ok2, disk_full=ok3)
        w.ed.set_clean()
        at(20, w.close)
    at(150, step2)
N._MAIN_HOOK = go
''',
        # random editing / commands for a while
        "fuzz_commands": f'''
def go(app, w):
    import random
    rnd = random.Random(7)
    w.open_path(os.path.join({sb!r}, "small.py"), confirmed=True)
    acts = [lambda: w.ed.insert_text(rnd.choice(["a", "\\n", "\\t", "(", '\"\"\"', "ї", "😀", "/*"])),
            lambda: w.ed.undo(), lambda: w.ed.redo(), lambda: w.ed.select_all(), lambda: w.cut(), lambda: w.paste(),
            lambda: w.ed.set_cursor((rnd.randrange(len(w.ed.buf)), rnd.randrange(50))),
            lambda: w.a_wrap.setChecked(not w.a_wrap.isChecked()), lambda: w.a_super.setChecked(not w.a_super.isChecked()),
            lambda: w.zoom_step(rnd.choice([-1, 1])), lambda: w.convert_eol(rnd.choice(["\\n", "\\r\\n", "\\r"])),
            lambda: w.ed.replace_all("a", "bb"), lambda: w.ed.find("b", wrap=True),
            lambda: w.set_theme(rnd.choice(("follow", "dark", "light"))), lambda: w.ed.scroll_rows(rnd.randint(-30, 30)),
            lambda: w.time_date(), lambda: w.ed.viewport().repaint()]
    def step(i=[0]):
        for _ in range(20):
            rnd.choice(acts)()
        i[0] += 1
        if i[0] < 150:
            at(0, step)
        else:
            w.ed.set_clean(); w.close()
    at(50, step)
N._MAIN_HOOK = go
''',
        # broken / binary / huge-line inputs opened one after another
        "fuzz_inputs": f'''
def go(app, w):
    import random
    rnd = random.Random(3)
    files = []
    for i in range(30):
        p = os.path.join({sb!r}, f"fz{{i}}.bin")
        data = bytes(rnd.randrange(256) for _ in range(rnd.choice([0, 1, 3, 100, 5000, 70000])))
        if i % 3 == 0:
            data = b"\\xff\\xfe" + data
        if i % 5 == 0:
            data = ("x" * 20000 + "\\r").encode() * 3
        wfile(p, data, "wb"); files.append((p, data))
    ANS[:] = [0] * 100            # "Open Anyway" for binaries
    def step(i=[0]):
        if i[0] < len(files):
            p, data = files[i[0]]; i[0] += 1
            w.open_path(p, confirmed=True)
            def done():
                if w.loader is not None:
                    return at(10, done)
                w.a_super.setChecked(i[0] % 2 == 0)
                w.ed.viewport().repaint()
                w.file_save()
                if rfile(p, "rb") != data:
                    report(changed=p)
                at(0, step)
            at(10, done)
        else:
            w.close()
    at(20, step)
N._MAIN_HOOK = go
''',
        # re-open a 100 MB file 40 times in a row: each start abandons the previous background load
        "reload_storm": f'''
def go(app, w):
    def step(i=[0]):
        i[0] += 1
        w.open_path({big!r}, confirmed=True)
        if i[0] < 40:
            at(15, step)
        else:
            def wait():
                if w.loader is not None:
                    return at(20, wait)
                import gc; gc.collect()
                report(lines=len(w.ed.buf), threads=threading.active_count(), rss=rss())
                w.close()
            at(20, wait)
    at(10, step)
N._MAIN_HOOK = go
''',
        # long run: 300 open/edit/save cycles of a 2 MB file in one window
        "long_run": f'''
def go(app, w):
    p = os.path.join({sb!r}, "two_mb.txt")
    stats = []
    def step(i=[0]):
        n = i[0]; i[0] += 1
        w.open_path(p, confirmed=True)
        def loaded():
            if w.loader is not None:
                return at(5, loaded)
            w.ed.set_cursor((n % 1000, 0)); w.ed.insert_text("edit\\n"); w.ed.viewport().repaint()
            w.ed.undo(); w.file_save()
            if n % 60 == 0:
                import gc; gc.collect()
                stats.append((rss(), threading.active_count()))
            if n < 300:
                at(0, step)
            else:
                report(stats=stats); w.close()
        at(5, loaded)
    at(10, step)
N._MAIN_HOOK = go
''',
    }


SIGNAL_CASES = ["sigterm_idle", "sigint_idle", "sigterm_unsaved", "sigterm_loading"] + [f"sigterm_t{ms}" for ms in (0, 30, 80, 150, 300, 600)]


def run_driver(name, code, timeout=120, small_fs=None):
    rep = os.path.join(SB, f"{name}.report")
    if os.path.exists(rep):
        os.unlink(rep)
    script = DRIVER.replace("ROOT", repr(ROOT)).replace("SCENARIO", code) + \
        "\nsys.exit(N.main(['notepad']))\n"
    env = dict(os.environ, DISPLAY=DISPLAY, QT_QPA_PLATFORM="xcb", QT_SCREEN_SCALE_FACTORS="2",
               PYTHONDEVMODE="1", NFUA_COMMON_LEAVE="return", STRESS_REPORT=rep, NFUA_NOTEPAD_SESSIONS=os.path.join(SB, f"sessions-{name}"),
               NFUA_NOTEPAD_SETTINGS=os.path.join(SB, f"{name}-settings.json"),
               XDG_CACHE_HOME=os.path.join(SB, "cache"))
    t0 = time.perf_counter()
    cmd = [sys.executable, "-X", "faulthandler", "-c", script]
    if small_fs:
        # no root: a private user + mount namespace holds a 1 MB tmpfs on small_fs; a nested user namespace
        # maps us back to our own uid (the bus must see it). Nothing on the host changes.
        cmd = ["unshare", "-rm", "sh", "-c", 'f=$1; u=$2; g=$3; shift 3; mount -t tmpfs -o size=1m,mode=700 tmpfs "$f" '
               '&& exec unshare -U --map-user=$u --map-group=$g "$@"', "x", small_fs, str(os.getuid()), str(os.getgid())] + \
              [sys.executable, "-X", "faulthandler", "-c", script]
    p = subprocess.run(cmd, env=env, capture_output=True,
                       text=True, timeout=timeout, cwd=SB)
    dt = time.perf_counter() - t0
    err = "\n".join(l for l in p.stderr.splitlines() if "propagateSize" not in l and "does not support raise" not in l)
    reports = [json.loads(l) for l in open(rep)] if os.path.exists(rep) else []
    return p.returncode, err, reports, dt


def bad_stderr(err):
    keys = ("Fatal Python error", "Segmentation", "Traceback", "ResourceWarning", "Error", "Aborted",
            "QThread: Destroyed", "QObject::", "wrapped C/C++ object")
    return [l for l in err.splitlines() if any(k in l for k in keys)]


def check(cond, msg):
    if not cond:
        FAIL.append(msg)
        print("FAIL:", msg)


def run_signal(name):
    """Real `notepad.py` process: signals while idle / with unsaved text / during start-up / load."""
    env = dict(os.environ, DISPLAY=DISPLAY, QT_QPA_PLATFORM="xcb", QT_SCREEN_SCALE_FACTORS="2", PYTHONDEVMODE="1",
               NFUA_NOTEPAD_SESSIONS=os.path.join(SB, f"sessions-{name}"),
               NFUA_NOTEPAD_SETTINGS=os.path.join(SB, f"{name}-settings.json"),
               XDG_CACHE_HOME=os.path.join(SB, "cache"), NFUA_NOTEPAD_RUNDIR=os.path.join(SB, f"run-{name}"))
    args = [sys.executable, "-X", "faulthandler", os.path.join(ROOT, "notepad.py")]
    if name == "sigterm_loading":
        args.append(BIG)
    stdin = None
    if name == "sigterm_unsaved":
        args.append("-")
        stdin = subprocess.PIPE
    p = subprocess.Popen(args, env=env, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         cwd=SB)
    if stdin:
        p.stdin.write("unsaved text from stdin\n")
        p.stdin.close()
    if name.startswith("sigterm_t"):            # SIGTERM at a fixed early moment of the start
        time.sleep(int(name[9:]) / 1000)
    elif name == "sigterm_loading":
        # wait for the process to be really up (its pid registry entry) and then for the big file load
        reg = os.path.join(SB, f"run-{name}", str(p.pid))
        t_end = time.time() + 15
        while time.time() < t_end and not os.path.exists(reg):
            time.sleep(0.02)
        time.sleep(0.05)
    else:
        time.sleep(1.2)
    t0 = time.perf_counter()
    p.send_signal(signal.SIGINT if name == "sigint_idle" else signal.SIGTERM)
    try:
        out, err = p.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()
        out, err = p.communicate()
        return None, err, time.perf_counter() - t0
    err = "\n".join(l for l in err.splitlines() if "propagateSize" not in l)
    return p.returncode, err, time.perf_counter() - t0


def main():
    global SB, BIG
    want = sys.argv[1:]
    SB = C.fresh_dir("stability")
    os.makedirs(os.path.join(SB, "cache"))
    BIG = C.write(os.path.join(SB, "big.txt"), b"0123456789 lorem ipsum \xd0\xbf\xd1\x80\xd0\xb8\r\n" * (3 << 20))
    C.write(os.path.join(SB, "small.py"), b"def f(x):\n    '''doc'''\n    return (x + 1)\n" * 200)
    C.write(os.path.join(SB, "two_mb.txt"), b"line of text for the long run\n" * 70000)
    # a 1 MB tmpfs for the disk-full case, in a private user + mount namespace (unshare, no root, no sudo)
    full = os.path.join(SB, "full")
    os.makedirs(full)
    mounted = subprocess.run(["unshare", "-rm", "sh", "-c", 'mount -t tmpfs -o size=1m tmpfs "$0" && unshare -U '
                              '--map-user=$1 --map-group=$2 true', full, str(os.getuid()), str(os.getgid())],
                             capture_output=True).returncode == 0
    if not mounted:
        print("     NOT TESTED: disk-full save needs root (unprivileged user namespaces blocked)")
    global DISPLAY
    DISPLAY = C.display()
    try:
        for name, code in scenarios().items():
            if want and name not in want:
                continue
            rc, err, reports, dt = run_driver(name, code, small_fs=full if (mounted and name == "external_changes") else None)
            bad = bad_stderr(err)
            check(rc == 0, f"{name}: exit code {rc}\n{err[-1500:]}")
            check(not bad, f"{name}: stderr {bad[:5]}")
            info = {}
            for r in reports:
                info.update(r)
            if name == "save_prompt_choices":
                check(info.get("after_cancel") == 1, f"{name}: cancel must keep the window {info}")
                check(os.path.exists(os.path.join(SB, "saved.txt")), f"{name}: Save wrote the file")
            if name in ("open_close_cycles", "long_run"):
                st = info.get("stats", [])
                check(len(st) >= 4, f"{name}: stats {st}")
                if len(st) >= 3:
                    growth = st[-1][0] - st[1][0]
                    check(growth < 40, f"{name}: RSS grew {growth} MB {st}")
                    check(max(s[1] for s in st) <= 2, f"{name}: threads {st}")
            if name == "external_changes":
                check(info.get("saved_deleted") is True, f"{name}: save of a deleted file {info}")
                check(info.get("folder_gone") is False, f"{name}: save into a removed folder {info}")
                if mounted:
                    check(info.get("disk_full") is False and info.get("full_kept") is True and not info.get("tmp_left"),
                          f"{name}: disk full {info}")
            if name == "fuzz_inputs":
                check("changed" not in info, f"{name}: a file changed on an unedited save {info}")
            if name == "external_changes":
                print("   ", info)
            RESULTS.append((name, rc, round(dt, 2), info.get("stats")))
            print(f"{'ok  ' if rc == 0 and not bad else 'FAIL'} {name} ({dt:.1f}s) {info.get('stats', '')}")
        for name in SIGNAL_CASES:
            if want and name not in want:
                continue
            rc, err, dt = run_signal(name)
            bad = bad_stderr(err)
            check(rc is not None, f"{name}: did not exit within 10 s")
            # once the script runs (>= ~80 ms) a clean exit at any moment; in the first ~30 ms the interpreter
            # itself is still starting, nothing exists yet that could be lost, and the plain kill is fine
            ok_codes = (0, -15) if name in ("sigterm_t0", "sigterm_t30") else (0,)
            check(rc in ok_codes and not bad, f"{name}: exit {rc} stderr {bad[:5]} {err[-800:]}")
            if name == "sigterm_unsaved":
                # session restore is on by default: the text must be in the session store
                import session as SS
                es = SS.list_entries(os.path.join(SB, f"sessions-{name}"))
                texts = [e.load()[0].full_text() for e in es]
                check(any(t.startswith("unsaved text from stdin") for t in texts), f"{name}: unsaved text kept {texts}")
                import shutil
                shutil.rmtree(C.fenced(os.path.join(SB, f"sessions-{name}")), ignore_errors=True)
            print(f"{'ok  ' if rc is not None and not bad else 'FAIL'} {name} exit={rc} ({dt * 1000:.0f} ms)")
    finally:
        pass
    import shutil
    shutil.rmtree(C.fenced(SB), ignore_errors=True)
    print(f"stability: {len(FAIL)} failure(s)")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
