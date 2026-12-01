#!/usr/bin/env python3
"""Hooks and single instance as real processes (run only through tests/all.sh: private Xvfb,
throwaway HOME): `--status / --get / --set` with good and bad values, the calculator running and
not running; an outside change of settings.json while it runs survives its quit; four starts at
the same moment leave one calculator."""

import json
import os
import subprocess
import sys
import time

D = os.environ.get("DISPLAY", "")
if D in ("", ":0", ":0.0") or not os.environ.get("W"):
    sys.exit("refusing: run through tests/all.sh (shared hidden-screen harness)")

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
RUN = [sys.executable, os.path.join(ROOT, "run.py")]
CFG = os.path.join(os.environ["XDG_CONFIG_HOME"], "nfua", "calc", "settings.json")
env = dict(os.environ)
env["QT_SCREEN_SCALE_FACTORS"] = "2"
PASS = 0
FAIL = []


def ok(cond, what):
    global PASS
    if cond:
        PASS += 1
    else:
        FAIL.append(what)
        print("FAIL", what, flush=True)


def eq(got, want, what):
    ok(got == want, "%s: got %r, want %r" % (what, got, want))


def calc(*args, timeout=20):
    r = subprocess.run(RUN + list(args), env=env, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def status():
    rc, out, err = calc("--status")
    return rc, (json.loads(out) if rc == 0 and out.startswith("{") else None), err


def read_cfg():
    with open(CFG) as f:
        return json.load(f)


def sig():
    try:
        st = os.stat(CFG)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def start():
    p = subprocess.Popen(RUN, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    for _ in range(100):
        rc, st, _e = status()
        if st and st["running"]:
            break
        time.sleep(0.1)
    time.sleep(0.3)
    return p


def quit_(p):
    calc("--quit")
    try:
        rc = p.wait(timeout=15)
    except subprocess.TimeoutExpired:
        p.kill()
        rc = "timeout"
    err = p.stderr.read().decode("utf-8", "replace")
    ok("Traceback" not in err, "no traceback: %s" % err[-300:])
    return rc


if os.path.exists(CFG):
    os.unlink(CFG)

# ---------------------------------------------------------------- not running
t0 = time.time()
rc, st, err = status()
dt = time.time() - t0
eq(rc, 0, "--status exit 0 when not running")
ok(st is not None and st["running"] is False and st["pid"] == 0, "--status says not running: %r" % st)
ok(dt < 1.0, "--status answers in under a second (%.2f s)" % dt)
ok(not os.path.exists(CFG), "--status writes no file")
eq(st["settings"]["mode"], "standard", "default mode")
eq(st["settings"]["programmer.word"], "QWORD", "default word")
eq(set(st["settings"]), {"mode", "category", "programmer.word", "programmer.base", "programmer.shift",
                         "programmer.layout", "dock_tab", "maximized", "geometry", "scientific.angle", "currency.from", "currency.to"}, "every key in --status")
eq(calc("--get", "mode")[:2], (0, '"standard"'), "--get mode")
eq(calc("--get", "nosuch")[0], 1, "--get unknown key: exit 1")
ok("unknown key" in calc("--get", "nosuch")[2], "--get unknown key: reason on stderr")
eq(calc("--get")[0], 2, "--get without a key: usage, exit 2")
eq(calc("--set", "programmer.word", "byte")[:2], (0, '"BYTE"'), "--set word (case-insensitive) offline")
eq(read_cfg()["programmer"]["word"], "BYTE", "offline --set writes the file, file spelling")
eq(calc("--set", "programmer.base=hex")[:2], (0, '"HEX"'), "--set KEY=VALUE form")
eq(calc("--set", "mode", "Programmer")[:2], (0, '"programmer"'), "--set mode")
eq(calc("--set", "category", "speed")[:2], (0, '"Speed"'), "--set category")
before = read_cfg()
for args, what in ((("programmer.word", "NIBBLE"), "bad word"), (("mode", "graphing"), "bad mode"),
                   (("maximized", "maybe"), "bad bool"), (("geometry", "1,2,3"), "short geometry"),
                   (("geometry", "0,0,0,100"), "zero width"), (("nosuch", "1"), "unknown key"),
                   (("programmer.layout", "huge"), "bad layout")):
    rc, out, err = calc("--set", *args)
    eq(rc, 1, "--set %s: exit 1" % what)
    ok(err.startswith("nfua-calc:") and "\n" not in err, "--set %s: one line on stderr (%r)" % (what, err))
eq(calc("--set", "mode")[0], 2, "--set without a value: usage, exit 2")
eq(read_cfg(), before, "bad values change nothing")
eq(calc("--set", "geometry", "100,120,700,1100")[:2], (0, "[100, 120, 700, 1100]"), "--set geometry")
eq(calc("--set", "geometry", "100,120,700,1100")[0], 0, "geometry again")
eq(calc("--get", "programmer.word")[1], '"BYTE"', "--get reads the file when not running")

# ---------------------------------------------------------------- running
p = start()
rc, st, _ = status()
ok(st is not None and st["running"] is True and st["pid"] > 0 and st["visible"] is True, "--status running: %r" % st)
eq((st["settings"]["mode"], st["settings"]["programmer.word"], st["settings"]["programmer.base"]),
   ("programmer", "BYTE", "HEX"), "running calculator started from the offline settings")
s0 = sig()
status()
calc("--get", "mode")
eq(sig(), s0, "--status / --get while running write nothing")
for key, val, want in (("programmer.word", "dword", "DWORD"), ("programmer.layout", "wide", "wide"),
                       ("programmer.shift", "rotate", "rotate"), ("dock_tab", "memory", "memory"),
                       ("mode", "standard", "standard"), ("category", "angle", "Angle"),
                       ("mode", "converter", "converter")):
    rc, out, err = calc("--set", key, val)
    eq((rc, out), (0, json.dumps(want)), "--set %s while running" % key)
    eq(status()[1]["settings"][key], want, "%s in force" % key)
    cur = read_cfg()
    got = cur
    for part in key.split("."):
        got = got.get(part) if isinstance(got, dict) else None
    eq(got, want, "%s saved at once" % key)
rc, out, err = calc("--set", "programmer.word", "nibble")
eq(rc, 1, "bad value while running: exit 1")
eq(status()[1]["settings"]["programmer.word"], "DWORD", "bad value changes nothing while running")
rc, out, err = calc("--set", "geometry", "200,150,800,1200")
eq(rc, 0, "--set geometry while running")
time.sleep(0.4)
g = status()[1]["settings"]["geometry"]
eq(g[2:], [800, 1200], "geometry applied while running (%r)" % (g,))
calc("--set", "mode", "programmer")

# ---------------------------------------------------------------- outside change survives quit
time.sleep(0.3)
d = read_cfg()
d["programmer"]["base"] = "OCT"
d["category"] = "Speed"
d["dock_tab"] = "history"
d["extra_key_from_outside"] = 7
tmp = CFG + ".outside"
with open(tmp, "w") as f:
    json.dump(d, f)
os.replace(tmp, CFG)
time.sleep(0.3)
eq(quit_(p), 0, "--quit closes it")
after = read_cfg()
eq((after["programmer"]["base"], after["category"], after["dock_tab"], after.get("extra_key_from_outside")),
   ("OCT", "Speed", "history", 7), "outside change of settings.json survives the quit")
eq((after["mode"], after["programmer"]["word"]), ("programmer", "DWORD"), "the calculator's own values kept")
rc, st, _ = status()
ok(st["running"] is False, "not running after quit")

# ---------------------------------------------------------------- four starts at once
for rnd in range(5):
    procs = [subprocess.Popen(RUN, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) for _ in range(4)]
    time.sleep(4.0)
    alive = [q for q in procs if q.poll() is None]
    eq(len(alive), 1, "round %d: four starts at once leave one calculator" % rnd)
    ok(all(q.returncode == 0 for q in procs if q.poll() is not None), "round %d: the others exit 0 (%r)"
       % (rnd, [q.returncode for q in procs]))
    rc, st, _ = status()
    ok(st is not None and st["running"] and alive and st["pid"] == alive[0].pid, "round %d: it answers" % rnd)
    calc("--quit")
    for q in procs:
        try:
            q.wait(timeout=15)
        except subprocess.TimeoutExpired:
            q.kill()
    for q in procs:
        err = q.stderr.read().decode("utf-8", "replace")
        ok("Traceback" not in err, "round %d: no traceback %s" % (rnd, err[-200:]))

# ---------------------------------------------------------------- broken file + offline --set
with open(CFG, "w") as f:
    f.write("{broken")
rc, out, err = calc("--set", "mode", "standard")
eq(rc, 1, "--set refuses to overwrite a broken settings file")
ok("cannot write" in err, "reason given: %r" % err)
rc, st, _ = status()
eq((rc, st["settings"]["mode"]), (0, "standard"), "--status with a broken file: defaults")
p = start()
eq(quit_(p), 0, "calculator with a broken file quits")
ok(isinstance(read_cfg(), dict), "the calculator replaces a broken file (its policy)")

print("hooks: %d passed, %d failed" % (PASS, len(FAIL)))
sys.exit(1 if FAIL else 0)
