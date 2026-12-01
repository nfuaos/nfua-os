#!/usr/bin/env python3
"""The clean name (Wave B2, 2026-11-27): the program nfua-window-memory with the old command name as an
alias, the spots moved once from the old folder (a link left at the old path), the new variable names with
the old ones as fallbacks, and install.py (user space) in a throwaway HOME.

Screenless: no DISPLAY, throwaway HOME / XDG_STATE_HOME under one temp folder, never the real home.
Usage: python3 tests/names_test.py   (prints `N passed, M failed`)
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WM = os.path.join(ROOT, "nfua-window-memory")
ALIAS = os.path.join(ROOT, "window-memory")
INSTALL = os.path.join(ROOT, "install.py")
T = tempfile.mkdtemp(prefix="wm-names-")
passed, failed = 0, []


def check(name, cond, detail=""):
    global passed
    if cond:
        passed += 1
        print("PASS", name)
    else:
        failed.append(name)
        print("FAIL", name, detail)


def env(case, **extra):
    """A throwaway home per case; no display, no session bus, no window-memory variables."""
    home = os.path.join(T, case, "home")
    os.makedirs(home, exist_ok=True)
    e = {k: v for k, v in os.environ.items()
         if not k.startswith(("WINDOW_MEMORY_", "NFUA_WINDOW_MEMORY_", "QT_", "GDK_", "CLAUDE"))
         and k not in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "XDG_STATE_HOME",
                       "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR", "NFUA_TASKBAR_GEOMETRY_FILE")}
    e.update(HOME=home, XDG_STATE_HOME=os.path.join(home, ".local", "state"),
             XDG_RUNTIME_DIR=os.path.join(T, case, "run"), NFUA_COMMON=os.path.join(T, "no-library"))
    e.update(extra)
    return e


def state(e):
    s = e["XDG_STATE_HOME"]
    return s, os.path.join(s, "window-memory"), os.path.join(s, "nfua", "window-memory", "spots")


def wm(e, *args, prog=WM):
    return subprocess.run([sys.executable, prog] + list(args), env=e, capture_output=True, text=True, timeout=30)


def old_folder(e, spots):
    _s, old, _new = state(e)
    os.makedirs(old, exist_ok=True)
    for n, line in spots.items():
        with open(os.path.join(old, n), "w") as f:
            f.write(line + "\n")


# ---- the program and its old name
check("the program is nfua-window-memory (executable)", os.access(WM, os.X_OK))
check("window-memory is a link to it in the repo (compat alias until phase 4)",
      os.path.islink(ALIAS) and os.readlink(ALIAS) == "nfua-window-memory", os.readlink(ALIAS) if os.path.islink(ALIAS) else "")
e = env("alias")
old_folder(e, {"a": "900 500 1600 1000 2 60"})
r1, r2 = wm(e, "mpv-geometry", "a"), wm(e, "mpv-geometry", "a", prog=ALIAS)
check("the old name gives the same answer", r1.stdout == r2.stdout == "1600x1000+900+500\n", (r1.stdout, r2.stdout))
e2 = dict(e, NFUA_WINDOW_MEMORY_SCALE="2")
r1, r2 = wm(e2, "browser-args", "a"), wm(e2, "chrome-args", "a")
check("browser-args (neutral name) = chrome-args (old name)", r1.stdout == r2.stdout
      == "--window-position=450,250\n--window-size=800,500\n", (r1.stdout, r2.stdout, r1.stderr[-200:]))
r = wm(e, "mpv-geometry", "../x")
check("messages carry the new name", r.returncode == 2 and r.stderr.startswith("nfua-window-memory: "), r.stderr)
r = wm(e)
check("usage names nfua-window-memory and the old alias", "nfua-window-memory track NAME" in r.stderr
      and "`window-memory`" in r.stderr, r.stderr[:300])

# ---- variables: the new names, the old ones as fallbacks, the new one wins
e = env("vars")
old_folder(e, {"v": "1000 600 1600 900 2 60"})
g = lambda **kw: wm(dict(e, **kw), "chrome-args", "v").stdout.split()
check("NFUA_WINDOW_MEMORY_SCALE", g(NFUA_WINDOW_MEMORY_SCALE="2") == ["--window-position=500,300", "--window-size=800,450"],
      g(NFUA_WINDOW_MEMORY_SCALE="2"))
check("the old WINDOW_MEMORY_SCALE still works", g(WINDOW_MEMORY_SCALE="2") == g(NFUA_WINDOW_MEMORY_SCALE="2"))
check("the new name wins over the old one", g(NFUA_WINDOW_MEMORY_SCALE="1", WINDOW_MEMORY_SCALE="2")
      == g(NFUA_WINDOW_MEMORY_SCALE="1"))
m = lambda **kw: wm(dict(e, **kw), "mpv-geometry", "v").stdout.strip()
check("NFUA_WINDOW_MEMORY_SCREEN", m(NFUA_WINDOW_MEMORY_SCREEN="1200x700") == "1200x700+1000+500", m(NFUA_WINDOW_MEMORY_SCREEN="1200x700"))
check("the old WINDOW_MEMORY_SCREEN still works", m(WINDOW_MEMORY_SCREEN="1200x700") == "1200x700+1000+500")

# ---- the move of the spots folder
e = env("move")
s, old, new = state(e)
old_folder(e, {"one": "10 20 300 400 2 60", "two": "500 600 700 800", "x.lock": ""})
ino = os.stat(old).st_ino
r = wm(e, "mpv-geometry", "one")
check("first run: the spot is read (from the moved folder)", r.stdout.strip() == "300x400+10+20", r.stdout + r.stderr)
check("the folder was moved (same folder, not a copy)", os.path.isdir(new) and os.stat(new).st_ino == ino)
check("the old path is a relative link to the new folder", os.path.islink(old)
      and os.readlink(old) == os.path.join("nfua", "window-memory", "spots"), os.readlink(old) if os.path.islink(old) else "")
check("every file is there, read through the old path too",
      sorted(os.listdir(old)) == sorted(os.listdir(new)) == ["one", "two", "x.lock"], os.listdir(new))
mark = json.load(open(os.path.join(s, "nfua", "window-memory", ".migrated-from")))
check("the mark says where from and that the link was made", mark.get("from") == old and mark.get("link") == "made", mark)
with open(os.path.join(old, "three"), "w") as f:               # an older build writing through the old path
    f.write("1 2 300 400\n")
check("a write through the old path lands in the new folder", os.path.exists(os.path.join(new, "three")))
r = wm(e, "--migrate")
check("second run: nothing more to do", r.stdout.strip() == "done" and os.stat(new).st_ino == ino, r.stdout)
check("the mark file is not a spot (it sits next to the spots folder)", not os.path.exists(os.path.join(new, ".migrated-from")))

# a run that stopped between the move and the link: the next run makes the link
e = env("stopped")
s, old, new = state(e)
os.makedirs(new)
open(os.path.join(new, "k"), "w").write("1 2 300 400\n")
json.dump({"from": old, "time": 1, "link": "pending"}, open(os.path.join(s, "nfua", "window-memory", ".migrated-from"), "w"))
r = wm(e, "--migrate")
check("after a stopped run the link is made", r.stdout.strip() == "linked" and os.path.islink(old), r.stdout)
check("... and only once", wm(e, "--migrate").stdout.strip() == "done")

# a fresh account: nothing made at the old path
e = env("fresh")
s, old, new = state(e)
r = wm(e, "--migrate")
check("fresh account: nothing to move", r.stdout.strip() == "none" and not os.path.lexists(old) and not os.path.exists(new), r.stdout)

# both there (the new one wins, the old one is left alone)
e = env("both")
s, old, new = state(e)
old_folder(e, {"b": "11 22 333 444"})
os.makedirs(new)
open(os.path.join(new, "b"), "w").write("55 66 777 888\n")
r = wm(e, "mpv-geometry", "b")
check("both folders there: the new one is used, the old one untouched", r.stdout.strip() == "777x888+55+66"
      and os.path.isdir(old) and not os.path.islink(old), r.stdout)

# the old path is itself a link the user made: copied, the link left as it is
e = env("oldlink")
s, old, new = state(e)
elsewhere = os.path.join(T, "oldlink", "elsewhere")
os.makedirs(elsewhere)
open(os.path.join(elsewhere, "c"), "w").write("1 2 300 400\n")
os.makedirs(s, exist_ok=True)
os.symlink(elsewhere, old)
r = wm(e, "--migrate")
check("an old path that is a link: copied, the link kept", r.stdout.strip() == "copied" and os.readlink(old) == elsewhere
      and open(os.path.join(new, "c")).read() == "1 2 300 400\n" and os.path.exists(os.path.join(elsewhere, "c")), r.stdout)

# another file system (rename fails with EXDEV): copied, the old folder left as it is
e = env("exdev")
s, old, new = state(e)
old_folder(e, {"d": "1 2 300 400"})
probe = r"""
import errno, importlib.machinery, importlib.util, os, sys
loader = importlib.machinery.SourceFileLoader("wm", sys.argv[1])
spec = importlib.util.spec_from_loader("wm", loader); wm = importlib.util.module_from_spec(spec); loader.exec_module(wm)
real = os.rename
def rename(a, b):
    if a == wm.OLD_STATE:
        raise OSError(errno.EXDEV, "Invalid cross-device link")
    return real(a, b)
os.rename = rename
print(wm.migrate())
"""
r = subprocess.run([sys.executable, "-c", probe, WM], env=e, capture_output=True, text=True, timeout=30)
check("another file system: copied, the old folder kept as it was", r.stdout.strip() == "copied"
      and os.path.isdir(old) and not os.path.islink(old) and os.path.exists(os.path.join(new, "d")),
      r.stdout + r.stderr[-300:])

# eight launches at the same moment: one moves, all end with one folder and the link
e = env("race")
s, old, new = state(e)
old_folder(e, {"r%d" % i: "%d 2 300 400" % i for i in range(20)})
ps = [subprocess.Popen([sys.executable, WM, "--migrate"], env=e, stdout=subprocess.PIPE, text=True) for _ in range(8)]
outs = sorted(p.communicate(timeout=30)[0].strip() for p in ps)
check("8 at once: one moved, the others done / linked, none failed",
      outs.count("moved") == 1 and "failed" not in outs and set(outs) <= {"moved", "done", "linked"}, outs)
check("8 at once: all 20 spots in the new folder, the old path a link", len(os.listdir(new)) == 20
      and os.path.islink(old) and os.path.realpath(old) == os.path.realpath(new), os.listdir(new))

# ---- install.py in a throwaway HOME (user space only)
e = env("install")
s, old, new = state(e)
home = e["HOME"]
bindir = os.path.join(home, ".local", "bin")
os.makedirs(bindir)
os.symlink("/some/old/checkout/window-memory", os.path.join(bindir, "window-memory"))
old_folder(e, {"i": "9 8 700 600"})


def snapshot(top):
    out = {}
    for d, dirs, files in os.walk(top):
        for n in dirs + files:
            p = os.path.join(d, n)
            out[p] = os.readlink(p) if os.path.islink(p) else (open(p).read() if os.path.isfile(p) else "dir")
    return out


before = snapshot(home)
r = subprocess.run([sys.executable, INSTALL, "--dry-run"], env=e, capture_output=True, text=True, timeout=30)
check("install --dry-run: a plan, nothing changed", r.returncode == 0 and "dry run" in r.stdout
      and "replace " + os.path.join(bindir, "window-memory") in r.stdout and snapshot(home) == before, r.stdout + r.stderr)
r = subprocess.run([sys.executable, INSTALL], env=e, capture_output=True, text=True, timeout=30)
prog = os.path.realpath(WM)
check("install: both names link to the program", r.returncode == 0 and all(
    os.readlink(os.path.join(bindir, n)) == prog for n in ("nfua-window-memory", "window-memory")), r.stdout + r.stderr)
check("install: the spots were moved", "spots: moved" in r.stdout and os.path.islink(old)
      and os.path.exists(os.path.join(new, "i")), r.stdout)
st = subprocess.run([sys.executable, INSTALL, "--status"], env=e, capture_output=True, text=True, timeout=30)
try:
    js = json.loads(st.stdout)
except ValueError:
    js = {}
check("install --status: installed, spots in the new folder", st.returncode == 0 and js.get("installed")
      and js.get("spots_exist") and js.get("old_path_link"), st.stdout)
r = subprocess.run([sys.executable, INSTALL], env=e, capture_output=True, text=True, timeout=30)
check("install twice: nothing replaced again", r.returncode == 0 and "keep " in r.stdout and "replace" not in r.stdout, r.stdout)
r = subprocess.run([sys.executable, INSTALL, "--undo"], env=e, capture_output=True, text=True, timeout=30)
check("install --undo: the old link comes back, the new one goes",
      r.returncode == 0 and os.readlink(os.path.join(bindir, "window-memory")) == "/some/old/checkout/window-memory"
      and not os.path.lexists(os.path.join(bindir, "nfua-window-memory")), r.stdout + r.stderr)
check("install --undo: the spots stay readable through the old path", open(os.path.join(old, "i")).read() == "9 8 700 600\n")
# a plain file of the user's own is left alone
e2 = env("install-file")
b2 = os.path.join(e2["HOME"], ".local", "bin")
os.makedirs(b2)
open(os.path.join(b2, "window-memory"), "w").write("#!/bin/sh\necho mine\n")
r = subprocess.run([sys.executable, INSTALL], env=e2, capture_output=True, text=True, timeout=30)
check("a plain file at the old name is the user's own: left alone", open(os.path.join(b2, "window-memory")).read()
      == "#!/bin/sh\necho mine\n" and "leave (plain file)" in r.stdout
      and os.readlink(os.path.join(b2, "nfua-window-memory")) == prog, r.stdout + r.stderr)
# the guards (in-process, never with the real home): root, harness + real home, agent session + real home
probe = r"""
import importlib.machinery, importlib.util, os, sys
loader = importlib.machinery.SourceFileLoader("inst", sys.argv[1])
spec = importlib.util.spec_from_loader("inst", loader); m = importlib.util.module_from_spec(spec); loader.exec_module(m)
m._library()
from nfua_common import automation
marker = automation.prefixes()[0] + "TEST"
print(repr(m.refusal({"HOME": "/x"}, euid=0)))
print(repr(m.refusal({"HOME": "/acct", "NFUA_HARNESS": "1"}, euid=1000, real_home="/acct")))
print(repr(m.refusal({"HOME": "/tmp/throwaway", "NFUA_HARNESS": "1"}, euid=1000, real_home="/acct")))
print(repr(m.refusal({"HOME": "/acct"}, euid=1000, real_home="/acct")))
print(repr(m.refusal({"HOME": "/acct", marker: "1"}, euid=1000, real_home="/acct")))
print(repr(m.refusal({"HOME": "/tmp/throwaway", marker: "1"}, euid=1000, real_home="/acct")))
"""
r = subprocess.run([sys.executable, "-c", probe, INSTALL], env=e, capture_output=True, text=True, timeout=30)
lines = r.stdout.splitlines()
check("install refuses root", len(lines) == 6 and "not as root" in lines[0], r.stdout + r.stderr[-300:])
check("install refuses a test harness with the real home", len(lines) == 6 and "real home" in lines[1], r.stdout)
check("install runs in a harness with a throwaway home, and for the user outside one",
      len(lines) == 6 and lines[2] == "None" and lines[3] == "None", r.stdout)
check("install refuses an AI agent session with the real home (M-110/M-126)",
      len(lines) == 6 and "real home" in lines[4], r.stdout)
check("install allows an AI agent session with a throwaway home",
      len(lines) == 6 and lines[5] == "None", r.stdout)

shutil.rmtree(T, ignore_errors=True)
stage_failed = False
if not os.environ.get("NFUA_WM_ALL"):
    rs = subprocess.run([sys.executable, os.path.join(HERE, "test_system_stage.py")],
                        capture_output=True, text=True, timeout=60)
    sys.stdout.write(rs.stdout + rs.stderr[-2000:])
    stage_failed = rs.returncode != 0
print("%d passed, %d failed%s" % (passed, len(failed), (": " + "; ".join(failed)) if failed else ""))
sys.exit(1 if failed or stage_failed else 0)
