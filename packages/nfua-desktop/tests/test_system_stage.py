#!/usr/bin/env python3
"""The packaged layout (NFUA OS M3, contract K1), no screen, no Qt:
- `install.py --system --destdir DIR` in a fresh DESTDIR with a fresh HOME (nfua_common.testing.stage,
  exactly as the ISO pipeline runs it): exit 0, nothing in HOME, the real /usr, /etc and home install
  folders unchanged, the library's layout lint, and the files and keys this package must carry;
- the development PC's user install (plain `install.py`, its files and its edit of xfce4-session's
  start list) is what it was at BASE: both run in throwaway homes against a stand-in xfconf-query
  that keeps the channel in a file (never the real xfconfd), the results compared;
- a This PC launcher of the package (Exec=nfua-explorer "This PC") on the desktop is the built-in
  This PC icon's twin, like the development one.
        tests/all.sh runs it under nfua_noscreen"""
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
sys.path.insert(0, ROOT)
import wire  # noqa: E402
LIB = wire.setup()
from nfua_common import automation  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
import launchers  # noqa: E402

BASE = "fdb4f96"          # main before the packaging commit: the user install must stay what it was there
APP_DIR = "/usr/lib/nfua/nfua-desktop"
t = Checks("desktop system stage")
SB = tempfile.mkdtemp(prefix="nfd-stage-", dir=os.path.join(REAL_HOME, ".cache"))


def keys(path, group="Desktop Entry"):
    out, g = {}, None
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line.startswith("["):
            g = line[1:-1]
        elif g == group and "=" in line:
            k, _, v = line.partition("=")
            out[k] = v
    return out


# ---- 1. the staged tree
run = stage.run(os.path.join(ROOT, "install.py"), env={"NFUA_COMMON": LIB} if LIB else {})
MUST = ["/usr/bin/nfua-desktop", APP_DIR + "/launch", APP_DIR + "/desktop.py", APP_DIR + "/bridge.py",
        APP_DIR + "/wire.py", APP_DIR + "/assets/slots.json", APP_DIR + "/assets/menu/page-display.svg",
        "/usr/share/kio/servicemenus/nfua-desktop-wallpaper.desktop"]
stage.check(t, run, arch="all", must=MUST, autostart=["nfua-desktop"])
D, staged = run.dest, set(run.staged)
code = [p for p in staged if p.startswith(APP_DIR + "/")]
t.eq(sorted(p for p in staged if p not in code),
     ["/etc/xdg/xdg-nfua/autostart/nfua-desktop.desktop", "/usr/bin/nfua-desktop",
      "/usr/share/kio/servicemenus/nfua-desktop-wallpaper.desktop"],
     "outside the code folder: exactly the wrapper, the session entry and the wallpaper action")
t.ok(not [p for p in code if p.startswith((APP_DIR + "/docs/", APP_DIR + "/tests/", APP_DIR + "/packaging/"))
          or os.path.basename(p) in ("install.py", "LICENSE", ".git", "README.md")],
     "the code folder has no docs, tests, package description, install.py, LICENSE or .git")
t.eq(open(D + "/usr/bin/nfua-desktop").read(), '#!/bin/sh\nexec %s/launch "$@"\n' % APP_DIR,
     "the wrapper runs the packaged launcher (start + restart after a crash)")
t.ok(os.access(D + APP_DIR + "/launch", os.X_OK) and os.access(D + APP_DIR + "/desktop.py", os.X_OK),
     "launch and desktop.py are executable")
a = keys(D + "/etc/xdg/xdg-nfua/autostart/nfua-desktop.desktop")
t.eq((a.get("Exec"), a.get("OnlyShowIn"), a.get("NoDisplay"), a.get("Name"), "Hidden" in a),
     ("nfua-desktop", "XFCE;", "true", "Desktop", False),
     "session entry: the wrapper, NFUA session only (OnlyShowIn=XFCE; in xdg-nfua), switched on")
t.ok("install.py" not in a.get("Comment", "") and "xfdesktop" not in a.get("Comment", ""),
     "session entry: no user-install undo hint in its comment", a.get("Comment"))
m = keys(D + "/usr/share/kio/servicemenus/nfua-desktop-wallpaper.desktop", "Desktop Action setDesktopWallpaper")
t.eq((m.get("Name"), m.get("Exec")), ("Set as desktop background", "nfua-desktop --set-wallpaper %f"),
     "the Explorer's picture action runs the wrapper")
for p in staged:
    txt = open(D + p, "rb").read()
    if REAL_HOME.encode() in txt or (not p.startswith(APP_DIR + "/") and b"/.local/" in txt):
        t.ok(False, "no home folder in a staged file, no ~/.local path in the entries", p)
        break
else:
    t.ok(True, "no home folder in a staged file, no ~/.local path in the entries")
r = subprocess.run([sys.executable, "-m", "nfua_common.packaging", "check", ROOT], capture_output=True, text=True,
                   env=dict(os.environ, PYTHONPATH=LIB) if LIB else dict(os.environ), timeout=60)
t.ok(r.returncode == 0, "packaging/package.toml passes the K2 check (%s)" % r.stdout.strip()[-60:], r.stdout + r.stderr)
run.cleanup()

# ---- 2. the user install (plain install.py) is what it was at BASE
XFCONF = r'''#!/usr/bin/env python3
# stand-in xfconf-query: the channel in $FAKE_XFCONF (JSON), every call written down
import json, os, sys
st = os.environ["FAKE_XFCONF"]
data = json.load(open(st))
with open(st + ".calls", "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\n")
a = sys.argv[1:]
prop = a[a.index("-p") + 1]
if "-s" not in a:
    v = data.get(prop)
    if v is None:
        sys.exit(1)
    print("Value is an array with %d items:\n\n%s" % (len(v), "\n".join(v)) if isinstance(v, list) else v)
    sys.exit(0)
vals = [a[i + 1] for i, x in enumerate(a) if x == "-s"]
data[prop] = vals if "-a" in a else vals[0]
json.dump(data, open(st, "w"), indent=1, sort_keys=True)
'''
SEED = {"/sessions/Failsafe/Count": "3",
        "/sessions/Failsafe/Client0_Command": ["xfwm4"], "/sessions/Failsafe/Client0_Priority": "15",
        "/sessions/Failsafe/Client0_PerScreen": "false",
        "/sessions/Failsafe/Client1_Command": ["xfsettingsd"], "/sessions/Failsafe/Client1_Priority": "20",
        "/sessions/Failsafe/Client1_PerScreen": "false",
        "/sessions/Failsafe/Client2_Command": ["xfdesktop"], "/sessions/Failsafe/Client2_Priority": "35",
        "/sessions/Failsafe/Client2_PerScreen": "false"}


def tree(top, app_dir):
    out = {}
    for d, dirs, names in os.walk(top):
        for n in names + [x for x in dirs if os.path.islink(os.path.join(d, x))]:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, top)
            if rel.startswith(("bin/", "xfconf.json")):
                continue
            if os.path.islink(p):
                out[rel] = ("link", os.readlink(p).replace(app_dir, "@APP@").replace(top, "@HOME@"))
            else:
                txt = open(p, "rb").read().replace(app_dir.encode(), b"@APP@").replace(top.encode(), b"@HOME@")
                if rel.endswith("install-state.json"):
                    j = json.loads(txt)
                    j.pop("when", None)                       # the time of the run
                    txt = json.dumps(j, sort_keys=True).encode()
                out[rel] = ("file", txt)
    return out


def user_install(src, name):
    h = os.path.join(SB, name)
    os.makedirs(os.path.join(h, "bin"))
    os.makedirs(os.path.join(h, ".config"))
    with open(os.path.join(h, "bin", "xfconf-query"), "w") as f:
        f.write(XFCONF)
    os.chmod(os.path.join(h, "bin", "xfconf-query"), 0o755)
    json.dump(SEED, open(os.path.join(h, "xfconf.json"), "w"), indent=1, sort_keys=True)
    e = {k: v for k, v in os.environ.items()
         if not automation.is_marker(k)
         and not k.startswith(("XDG_", "DBUS_", "NFUA_DESKTOP_", "WIN10DESKTOP_"))
         and k not in ("DISPLAY", "WAYLAND_DISPLAY", "SESSION_MANAGER")}
    e.update(HOME=h, XDG_CONFIG_HOME=h + "/.config", XDG_DATA_HOME=h + "/.local/share", XDG_CACHE_HOME=h + "/.cache",
             XDG_RUNTIME_DIR=SB, FAKE_XFCONF=os.path.join(h, "xfconf.json"),
             PATH=os.path.join(h, "bin") + ":" + os.environ.get("PATH", "/usr/bin:/bin"))
    if LIB:
        e["NFUA_COMMON"] = LIB
    r = subprocess.run([sys.executable, os.path.join(src, "install.py")], env=e, capture_output=True, text=True,
                       timeout=120, cwd=h)
    channel = json.load(open(os.path.join(h, "xfconf.json")))
    calls = open(os.path.join(h, "xfconf.json.calls")).read().replace(h, "@HOME@")
    return r.returncode, tree(h, src), channel, calls, r.stdout.replace(src, "@APP@").replace(h, "@HOME@"), r.stderr[-400:]


def repo_with_base():
    """A git repo that has BASE: this tree, else the project's own repo beside the library (the test
    harness runs a committed snapshot without .git), else None."""
    if not shutil.which("git"):
        return None
    for d in [ROOT] + ([os.path.join(os.path.dirname(os.path.realpath(LIB)), "nfua-desktop")] if LIB else []) + [
              os.path.join(REAL_HOME, "Claude", "nfua-desktop")]:
        if os.path.isdir(d) and subprocess.run(["git", "-C", d, "cat-file", "-e", BASE + "^{commit}"],
                                               capture_output=True).returncode == 0:
            return d
    return None


REPO = repo_with_base()
if REPO is None:
    print("SKIP user install before / after: no git history with %s here (an exported tree)" % BASE)
else:
    old = os.path.join(SB, "base")
    os.makedirs(old)
    x = subprocess.run("git -C '%s' archive %s | tar -x -C '%s'" % (REPO, BASE, old), shell=True,
                       capture_output=True, text=True, timeout=120)
    t.eq(x.returncode, 0, "the tree of %s exported" % BASE, x.stderr[-300:])
    cur = os.path.join(SB, "head")
    shutil.copytree(ROOT, cur, ignore=shutil.ignore_patterns("__pycache__", ".git", "tests"))
    r0, t0, c0, k0, o0, e0 = user_install(old, "u-base")
    r1, t1, c1, k1, o1, e1 = user_install(cur, "u-head")
    t.ok(r0 == 0 and r1 == 0, "plain install.py runs in a throwaway home, before and after", (e0, e1))
    t.ok(("link", "@APP@/launch") == t1.get(".local/bin/nfua-desktop") and ".config/autostart/nfua-desktop.desktop" in t1,
         "the user install made its command link and autostart entry", sorted(t1))
    t.eq(sorted(t1), sorted(t0), "user install: the same files as at %s" % BASE)
    t.ok(t1 == t0, "user install: every file byte for byte as at %s (paths normalised)" % BASE,
         [k for k in t1 if t1.get(k) != t0.get(k)][:5])
    t.eq(c1, c0, "user install: xfce4-session's start list edited the same way")
    t.eq(c1.get("/sessions/Failsafe/Count"), "2", "user install: the start list lost xfdesktop", c1)
    t.eq(k1, k0, "user install: the same xfconf-query calls")
    t.eq(o1, o0, "user install: the same output")

# ---- 3. a packaged This PC launcher on the desktop is the This PC icon's twin
for ex, want in (('nfua-explorer "This PC"', "::pc"), ('/usr/bin/nfua-explorer "This PC"', "::pc"),
                 ("nfua-explorer", "::pc"), ('/usr/bin/python3 /x/nfua-explorer/run.py "This PC"', "::pc"),
                 ("nfua-explorer %u", None), ("nfua-explorer /home", None), ("nfua-explorer-x", None)):
    t.eq(launchers.builtin_twin({"Type": "Application", "Exec": ex}), want, "twin of %r" % ex)

# ---- 4. M-110: agent session guard refuses real-HOME user-level install/undo/retire-old
for marker in ("ANTIGRAVITY_AGENT", "AGY_SESSION"):
    base_env = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
    base_env.update(HOME=REAL_HOME, **{marker: "1"})
    if LIB:
        base_env["NFUA_COMMON"] = LIB
    for flag in ([], ["--undo"], ["--retire-old"]):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "install.py")] + flag,
                           env=base_env, capture_output=True, text=True, timeout=30)
        t.ok(r.returncode == 3 and "refusing to change the real home" in r.stderr,
             "install.py %s refused under %s" % (" ".join(flag) or "(install)", marker),
             (r.returncode, r.stderr[-200:]))

shutil.rmtree(SB, ignore_errors=True)
raise SystemExit(t.finish())
