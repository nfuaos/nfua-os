"""notepad --status / --get / --set / --keys: CLI, live follow of a running window, no old value written back.
Real processes, offscreen, private settings + run folder.

    python3 tests/test_ctl.py
"""
import json
import os
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

FAIL = []
N = [0]


def check(c, m):
    N[0] += 1
    if not c:
        FAIL.append(m)
        print("FAIL:", m)


def main():
    sb = C.fresh_dir("ctl")
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER")}
    env.update(QT_QPA_PLATFORM="offscreen", NFUA_NOTEPAD_SETTINGS=os.path.join(sb, "settings.json"),
               NFUA_NOTEPAD_RUNDIR=os.path.join(sb, "run"), NFUA_NOTEPAD_SESSIONS=os.path.join(sb, "sess"),
               XDG_CACHE_HOME=os.path.join(sb, "cache"), NFUA_NOTEPAD_NO_RESTORE="1")
    py = [sys.executable, os.path.join(C.ROOT, "notepad.py")]

    def run(*a):
        t = time.time()
        r = subprocess.run(py + list(a), env=env, capture_output=True, text=True, timeout=30)
        return r, time.time() - t
    sf = env["NFUA_NOTEPAD_SETTINGS"]

    keys_checks(py, env, sb)
    headless_status_checks(py, env)
    r, dt = run("--status")
    st = json.loads(r.stdout)
    check(r.returncode == 0 and st["running"] is False and st["pids"] == [], f"status when not running {r.stdout}")
    check(not os.path.exists(sf), "--status wrote a file")
    check(dt < 1.5, f"status slow {dt:.2f}s")
    check(st["settings"]["wrap"] is False and st["settings"]["new_eol"] == "lf", "defaults")
    r, _ = run("--get", "wrap"); check(r.stdout.strip() == "false", f"get wrap {r.stdout}")
    r, _ = run("--set", "wrap=true"); check(r.returncode == 0, f"set {r.stderr}")
    r, _ = run("--get", "wrap"); check(r.stdout.strip() == "true", "get after set")
    r, _ = run("--set", "zoom", "150"); check(r.returncode == 0, "set two-arg form")
    r, _ = run("--set", "new_eol=CRLF"); check(json.load(open(sf))["new_eol"] == "\r\n", "eol stored")
    for bad in ("nokey=1", "wrap=maybe", "zoom=5", "zoom=abc", "font_pt=0", "new_eol=x", "font_family=a\nb", "wrap"):
        r, _ = run("--set", bad)
        check(r.returncode != 0 and r.stderr.strip() and not r.stdout, f"bad value accepted: {bad}")
    check(json.load(open(sf))["wrap"] is True, "bad set changed file")
    r, _ = run("--get", "nokey"); check(r.returncode != 0, "get unknown key")
    check(not [f for f in os.listdir(sb) if f.endswith(".tmp")], "tmp file left")

    # running process: follows live, doesn't write old values back
    hook = os.path.join(sb, "hook.py")
    open(hook, "w").write(f'''
import sys, os, json
sys.path.insert(0, {C.ROOT!r})
import notepad as N
from PyQt6.QtCore import QTimer
def rep():
    w = N._APP.windows[0]
    open(os.environ["REPORT"], "w").write(json.dumps(dict(wrap=w.ed.wrap, wrapact=w.a_wrap.isChecked(), zoom=w.ed.zoom,
        status=w.status.isVisible(), sbact=w.a_status.isChecked(), dark=(w.settings["theme"] == "dark"), sup=w.a_super.isChecked(),
        pt=w.ed.pt, fam=w.ed.family)))
def hk(app, w):
    N._APP = app
    QTimer.singleShot(0, lambda: None)
    app.qapp.aboutToQuit.connect(lambda: None)
    import signal
    signal.signal(signal.SIGUSR2, lambda *a: rep())
    app._sig_pending  # exists
    w.show()
N._MAIN_HOOK = hk
sys.argv = ["notepad"]
sys.exit(N.main())
''')
    env["REPORT"] = os.path.join(sb, "report.json")
    p = subprocess.Popen([sys.executable, hook], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for _ in range(100):
            time.sleep(0.1)
            r, _ = run("--status")
            if json.loads(r.stdout)["running"]:
                break
        st = json.loads(r.stdout)
        check(st["running"] and st["pids"] == [p.pid], f"running not seen {st['pids']}")
        r, dt = run("--status"); check(dt < 1.5, "status slow while running")

        def snap():
            if os.path.exists(env["REPORT"]):
                os.unlink(env["REPORT"])
            os.kill(p.pid, signal.SIGUSR2)
            for _ in range(50):
                time.sleep(0.1)
                if os.path.exists(env["REPORT"]):
                    try:
                        return json.load(open(env["REPORT"]))
                    except ValueError:
                        pass
            return {}
        s0 = snap()
        check(s0.get("wrap") is True and s0.get("zoom") == 150, f"start values {s0}")
        run("--set", "wrap=false"); run("--set", "zoom=200"); run("--set", "statusbar=false")
        run("--set", "dark=true"); run("--set", "super=true"); run("--set", "font_pt=14")
        time.sleep(0.8)
        s1 = snap()
        check(s1.get("wrap") is False and s1.get("wrapact") is False, f"wrap not followed {s1}")
        check(s1.get("zoom") == 200, f"zoom {s1}")
        check(s1.get("status") is False and s1.get("sbact") is False, f"statusbar {s1}")
        check(s1.get("dark") is True and s1.get("sup") is True, f"dark/super {s1}")
        check(s1.get("pt") == 14.0, f"font {s1}")
        # window toggles something else: other keys must keep the outside values
        run("--set", "new_eol=cr"); time.sleep(0.5)
        os.kill(p.pid, signal.SIGUSR2)
        p.send_signal(signal.SIGTERM)       # quits, saving settings
        p.wait(timeout=20)
        d = json.load(open(sf))
        check(d["wrap"] is False and d["zoom"] == 200 and d["statusbar"] is False and d["theme"] == "dark"
              and d["super"] is True and d["font_pt"] == 14.0 and d["new_eol"] == "\r", f"old value written back {d}")
        check(running_empty(env), "registry entry left")
    finally:
        if p.poll() is None:
            p.kill()
    # a stale registry entry (dead pid) is ignored and no signal goes to a foreign process
    rd = env["NFUA_NOTEPAD_RUNDIR"]
    os.makedirs(rd, exist_ok=True)
    open(os.path.join(rd, "1"), "w").write("12345")      # pid 1 with a wrong start time
    r, _ = run("--set", "wrap=true")
    check(r.returncode == 0, "set with stale entry")
    r, _ = run("--status"); check(json.loads(r.stdout)["pids"] == [], "stale entry listed")
    # Settings merge semantics, in process (config.merge_write underneath)
    import notepad as NP
    sp = os.path.join(sb, "merge.json")
    NP.SETTINGS_PATH = sp
    json.dump({"wrap": True, "find": {"what": "x"}}, open(sp, "w"))
    A = NP.Settings()
    check(A["wrap"] is True and A["find"] == {**NP.DEFAULTS["find"], "what": "x"}, "load merges nested defaults")
    A["find"] = dict(A["find"], what="needle")
    d = json.load(open(sp)); d["zoom"] = 250; d["wrap"] = False; json.dump(d, open(sp, "w"))     # outside edit
    A.save()
    d = json.load(open(sp))
    check(d["find"]["what"] == "needle" and d["wrap"] is False and d["zoom"] == 250, f"merge on save {d}")
    check(A["zoom"] == 250 and A["wrap"] is False, "outside keys adopted after save")
    check("width" not in d, f"unchanged defaults written {d}")
    open(sp, "w").write("{oops")
    A["theme"] = "dark"
    A.save()
    d = json.load(open(sp))
    check(d["theme"] == "dark" and os.path.exists(sp + ".broken"), f"broken file replaced, kept as .broken {d}")
    print(f"ctl: {N[0]} checks, {len(FAIL)} failed")
    print("ALL CTL TESTS PASSED" if not FAIL else "FAILURES")
    sys.exit(1 if FAIL else 0)


def keys_checks(py, env, sb):
    """--keys [--json] (audit H-30): answers without a window or a display, in the common table form,
    and touches no file. A GUI start would fail here: no DISPLAY and the xcb platform."""
    import ctl as CTL
    from nfua_common import cli as CK
    kenv = dict(env, QT_QPA_PLATFORM="xcb")
    kenv.pop("DISPLAY", None)
    sf = env["NFUA_NOTEPAD_SETTINGS"]

    def run(*a):
        t = time.time()
        try:
            r = subprocess.run(py + list(a), env=kenv, capture_output=True, text=True, timeout=10)
        except subprocess.TimeoutExpired:
            return None, 10.0
        return r, time.time() - t
    r, dt = run("--keys")
    check(r is not None and r.returncode == 0, f"--keys exit {r and (r.returncode, r.stderr[-300:])}")
    check(dt < 1.5, f"--keys slow {dt:.2f}s")
    out = r.stdout if r else ""
    check(out.strip() == CK.markdown_table(CTL.KEYS), f"--keys is not the common table: {out[:200]!r}")
    check(out.startswith("| key | values | default | what it does |"), "--keys header")
    for k in ("wrap", "statusbar", "zoom", "theme", "super", "restore_unsaved", "keep_on_close",
              "font_family", "font_style", "font_pt", "new_eol"):
        check(f"| `{k}` |" in out, f"--keys misses {k}")
    r, dt = run("--keys", "--json")
    try:
        j = json.loads(r.stdout) if r else {}
    except ValueError:
        j = {}
    check(r is not None and r.returncode == 0 and list(j) == list(CTL.KEYS), f"--keys --json keys {list(j)}")
    check(j.get("zoom", {}).get("kind") == "int" and j["zoom"].get("min") == 10 and j["zoom"].get("max") == 500,
          f"--keys --json zoom {j.get('zoom')}")
    check(j.get("theme", {}).get("choices") == ["follow", "dark", "light"], f"--keys --json theme {j.get('theme')}")
    check(j.get("new_eol", {}).get("default") == "lf", f"new_eol default in --get form {j.get('new_eol')}")
    check(dt < 1.5, f"--keys --json slow {dt:.2f}s")
    r, _ = run("--keys", "nonsense")
    check(r is not None and r.returncode == 2 and r.stderr.strip() and not r.stdout, "--keys with a stray word")
    check(not os.path.exists(sf), "--keys wrote the settings file")
    check(not os.path.exists(env["NFUA_NOTEPAD_RUNDIR"]), "--keys registered as a running Notepad")


def headless_status_checks(py, env):
    """--status with unset DISPLAY, unset QT_QPA_PLATFORM, closed stdin: fast (< 1 s), valid JSON, zero PyQt6."""
    senv = {k: v for k, v in env.items() if k not in ("DISPLAY", "QT_QPA_PLATFORM")}
    t0 = time.monotonic()
    r = subprocess.run(py + ["--status"], env=senv, capture_output=True, text=True,
                       timeout=10, stdin=subprocess.DEVNULL)
    dt = time.monotonic() - t0
    try:
        st = json.loads(r.stdout) if r.returncode == 0 else None
    except ValueError:
        st = None
    check(r.returncode == 0 and isinstance(st, dict) and st.get("app") == "nfua-notepad"
          and st.get("running") is False, f"headless --status failed: rc={r.returncode} err={r.stderr!r}")
    check(dt < 1.0, f"headless --status slow: {dt:.3f}s")
    # Block PyQt6 imports completely to prove --status never touches PyQt6
    code = (
        "import sys, runpy; "
        "sys.modules['PyQt6'] = None; "
        "p = sys.argv[1]; "
        "sys.argv = [p, '--status']; "
        "runpy.run_path(p, run_name='__main__')"
    )
    t0 = time.monotonic()
    r2 = subprocess.run([sys.executable, "-c", code, py[1]], env=senv, capture_output=True, text=True,
                        timeout=10, stdin=subprocess.DEVNULL)
    dt2 = time.monotonic() - t0
    try:
        st2 = json.loads(r2.stdout) if r2.returncode == 0 else None
    except ValueError:
        st2 = None
    check(r2.returncode == 0 and isinstance(st2, dict) and st2.get("app") == "nfua-notepad",
          f"--status imported PyQt6 or failed: rc={r2.returncode} err={r2.stderr!r}")
    check(dt2 < 1.0, f"--status (PyQt6 blocked) slow: {dt2:.3f}s")


def running_empty(env):
    d = env["NFUA_NOTEPAD_RUNDIR"]
    return not os.path.isdir(d) or not os.listdir(d)


if __name__ == "__main__":
    main()
