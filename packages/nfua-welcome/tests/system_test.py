"""The package (plan 3.2 welcome; contract K1), inside nfua_hidden (its throwaway HOME):

- `install.py --system --destdir DIR` (python3 -I -B, fresh HOME, as the ISO pipeline runs it):
  nfua_common.testing.stage's checks (exit 0, nothing in HOME, the real /usr, /etc and home install
  folders unchanged, the layout lint); code without install.py / tests / docs; the wrapper, the menu
  entry, the icon at every size (the same bytes as this PC's install draws), the NFUA session's
  autostart entry `nfua-welcome --first-sign-in`; no marker step;
- the live USB session (stand-in /proc/cmdline through NFUA_SYSROOT): the staged
  `--first-sign-in` exits 0 at once with no window and writes no marker;
- the keyboard step starts from the system default the installer wrote (/etc/default/keyboard)
  while the desktop settings do not manage the layouts, else from the session; `--list --json`
  shows the system default;
- this PC's user install is unchanged: install / --status / --undo on a fresh and on a set-up
  desktop give the same output and the same files as the last commit before the packaging mode
  (BASE; stored in tests/data, re-run from git when the history is there).
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
from nfua_welcome import wire  # noqa: E402,F401
from nfua_welcome import keyboard  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
import world  # noqa: E402

world.check_harness()
ENV0 = dict(os.environ)       # before any World.apply() (it puts stand-ins and fences into os.environ)
BASE = "d83b9be"
APPDIR = "/usr/lib/nfua/nfua-welcome"
SIZES = (16, 24, 32, 48, 64, 128, 256)
REF = os.path.join(HERE, "data", "user-install-%s.json" % BASE)
W = os.environ["W"]
t = Checks("welcome system")
SCRATCH = tempfile.mkdtemp(prefix="welcome-system-", dir=W)


def staged():
    run = stage.run(os.path.join(ROOT, "install.py"))
    icons = ["/usr/share/icons/hicolor/%dx%d/apps/nfua-welcome.png" % (z, z) for z in SIZES]
    stage.check(t, run, arch="all", must=["/usr/bin/nfua-welcome", APPDIR + "/run.py", APPDIR + "/nfua_welcome/marker.py",
                                          APPDIR + "/assets/slots.json", "/usr/share/applications/nfua-welcome.desktop"]
                + icons, autostart=["nfua-welcome"])
    files = set(run.staged)
    t.ok(APPDIR + "/install.py" not in files and not [f for f in files if "/tests/" in f or "/shots/" in f
                                                       or f.endswith(".md")], "no install.py, tests, shots or docs")
    t.eq(sorted(f for f in files if not f.startswith(APPDIR + "/")),
         sorted(["/etc/xdg/xdg-nfua/autostart/nfua-welcome.desktop", "/usr/bin/nfua-welcome",
                 "/usr/share/applications/nfua-welcome.desktop"] + icons),
         "outside the code folder: wrapper, menu entry, icons, autostart entry (no marker, nothing for a home)")
    with open(run.dest + "/etc/xdg/xdg-nfua/autostart/nfua-welcome.desktop") as f:
        auto = dict(line.rstrip("\n").split("=", 1) for line in f if "=" in line)
    t.eq((auto.get("Exec"), auto.get("OnlyShowIn"), auto.get("NoDisplay")),
         ("nfua-welcome --first-sign-in", "XFCE;", "true"), "autostart: --first-sign-in, NFUA session, hidden")
    return run


def png_size(data):
    import struct
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", data[16:24])


def icons_same(run):
    """Every size a PNG of that size, drawn from the slot; a second staging draws the same bytes
    (the package is reproducible). Not compared with this PC's install: that one draws with this
    PC's look settings, the package with the distro's defaults."""
    again = stage.run(os.path.join(ROOT, "install.py"))
    for z in SIZES:
        rel = "/usr/share/icons/hicolor/%dx%d/apps/nfua-welcome.png" % (z, z)
        with open(run.dest + rel, "rb") as f:
            data = f.read()
        try:
            with open(again.dest + rel, "rb") as f:
                data2 = f.read()
        except OSError:
            data2 = None
        t.eq(png_size(data), (z, z), "icon %d px: a PNG of %d x %d" % (z, z, z))
        t.ok(data == data2, "icon %d px: a second staging draws the same bytes" % z)
    again.cleanup()


def live(run):
    root = os.path.join(SCRATCH, "sysroot")
    os.makedirs(os.path.join(root, "proc"))
    with open(os.path.join(root, "proc", "cmdline"), "w") as f:
        f.write("BOOT_IMAGE=/casper/vmlinuz boot=casper quiet splash\n")
    home = os.path.join(SCRATCH, "live-home")
    os.makedirs(home)
    w = world.World().apply()
    env = w.child_env(HOME=home, XDG_CONFIG_HOME=home + "/.config", NFUA_SYSROOT=root,
                      PYTHONPATH=os.environ.get("NFUA_COMMON", ""))
    t0 = time.monotonic()
    try:
        r = subprocess.run([sys.executable, run.dest + APPDIR + "/run.py", "--first-sign-in"], capture_output=True,
                           text=True, env=env, timeout=20, stdin=subprocess.DEVNULL)
        rc, out = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        rc, out = "timeout", "a window stayed open for 20 s"
    t.eq(rc, 0, "live session: --first-sign-in exits 0", out[-300:])
    t.ok("live session" in out and time.monotonic() - t0 < 10, "live session: at once, saying why (no window)", out[-300:])
    t.ok(not os.path.exists(os.path.join(home, ".config/nfua/welcome/done")), "live session: no marker written")
    w.clean()


def keyboard_start():
    p = os.path.join(SCRATCH, "default-keyboard")
    with open(p, "w") as f:
        f.write('# KEYBOARD CONFIGURATION FILE\nXKBMODEL="pc105"\nXKBLAYOUT="de,fr"\nXKBVARIANT=",azerty"\n'
                'XKBOPTIONS="grp:alt_shift_toggle"\nBACKSPACE="guess"\n')
    sd = keyboard.system_default(p)
    t.eq(sd, {"model": "pc105", "layouts": ["de", "fr"], "variants": ["", "azerty"], "options": ["grp:alt_shift_toggle"]},
         "system default read from /etc/default/keyboard")
    t.eq(keyboard.system_default(os.path.join(SCRATCH, "missing"))["layouts"], [], "no file: no system layouts")
    sess = {"layouts": ["us"], "variants": [""]}
    t.eq(keyboard.start_layouts({"system": sd, "session": sess, "xfce_manages": False}), (["de", "fr"], ["", "azerty"]),
         "fresh account (desktop settings do not manage the layouts): starts from the system default")
    t.eq(keyboard.start_layouts({"system": sd, "session": sess, "xfce_manages": True}), (["us"], [""]),
         "desktop settings manage the layouts: starts from the session")
    t.eq(keyboard.start_layouts({"system": {"layouts": []}, "session": sess, "xfce_manages": False}), (["us"], [""]),
         "no system default: the session")
    t.eq(keyboard.start_layouts({"system": {}, "session": {"layouts": []}, "xfce_manages": False}), (["us"], [""]),
         "nothing readable: us")
    w = world.World(xkb={"model": "pc105", "layout": "us", "variant": "", "options": ""},
                    system_keyboard='XKBLAYOUT="de,fr"\nXKBVARIANT=",azerty"\n').apply()
    r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--list", "--json"], capture_output=True, text=True,
                       env=w.child_env(), timeout=60)
    try:
        kb = json.loads(r.stdout)["keyboard"]
    except (ValueError, KeyError):
        kb = {}
    t.eq((kb.get("system") or {}).get("layouts"), ["de", "fr"], "--list --json: the system default", r.stderr[-300:])
    t.eq(keyboard.start_layouts(kb) if kb else None, (["de", "fr"], ["", "azerty"]),
         "the keyboard step's list starts with de, fr (stand-in session: us)")
    w.clean()


# ------------------------------------------------------------------ the user install, unchanged
def _no_sums(v):
    """A JSON value with every checksum written as <sha> (the install record's sums of files that
    hold this run's own paths)."""
    import re
    if isinstance(v, dict):
        return {k: _no_sums(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_no_sums(x) for x in v]
    if isinstance(v, str) and re.fullmatch(r"[0-9a-f]{40,64}", v):
        return "<sha>"
    return v


def tree(home, src):
    out = {}
    for d, dirs, names in os.walk(home):
        dirs[:] = [x for x in dirs if x not in ("__pycache__", ".cache")]
        for n in names:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, home)
            if os.path.islink(p):
                out[rel] = ["link", os.readlink(p).replace(src, "<src>").replace(home, "<home>")]
                continue
            with open(p, "rb") as f:
                data = f.read().replace(src.encode(), b"<src>").replace(home.encode(), b"<home>").replace(
                    LIB.encode(), b"<lib>")
            if rel.endswith(".json") or rel == ".config/nfua/welcome/done":     # the marker is JSON too
                try:
                    j = json.loads(data)
                except ValueError:
                    j = None
                if isinstance(j, dict):
                    j.pop("time", None)
                    out[rel] = ["json", _no_sums(j)]
                    continue
            out[rel] = ["file", os.stat(p).st_mode & 0o777, hashlib.sha256(data).hexdigest()]
    return out


LIB = os.path.join(SCRATCH, "lib")          # the library under one name in every run (it is in the launcher)


def collect(src):
    if not os.path.lexists(LIB):
        os.symlink(ENV0["NFUA_COMMON"], LIB)
    rows = []
    for name, setup in (("fresh", ()), ("set-up", ("studio", "backup"))):
        home = os.path.join(SCRATCH, "uhome")
        shutil.rmtree(home, ignore_errors=True)
        os.makedirs(home)
        for n in setup:
            os.makedirs(os.path.join(home, ".config", "nfua", n))
        env = dict(ENV0, HOME=home, XDG_CONFIG_HOME=home + "/.config", XDG_DATA_HOME=home + "/.local/share",
                   XDG_CACHE_HOME=home + "/.cache", NFUA_COMMON_INSTALL_FENCE=home, NFUA_COMMON=LIB,
                   NFUA_WELCOME_FENCE=home)          # the marker write is fenced in a test harness
        from nfua_common import automation
        for k in automation.keys(env):
            env.pop(k)
        for args in ([], ["--status"], ["--undo"], ["--status"]):
            r = subprocess.run([sys.executable, "-B", os.path.join(src, "install.py")] + args, capture_output=True,
                               text=True, env=env, timeout=120, stdin=subprocess.DEVNULL)
            so = r.stdout.replace(src, "<src>").replace(home, "<home>").replace(LIB, "<lib>")
            rows.append([name, args, r.returncode, so, tree(home, src)])
    return {"base": BASE, "rows": rows}


def tree_copy(kind):
    d = os.path.join(SCRATCH, "src")
    shutil.rmtree(d, ignore_errors=True)
    if kind == "base":
        os.makedirs(d)
        arc = subprocess.run(["git", "-C", ROOT, "archive", BASE], capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", d], input=arc, check=True)
    else:
        shutil.copytree(ROOT, d, ignore=shutil.ignore_patterns("__pycache__", ".git", "shots"))
    return d


def base_available():
    return subprocess.run(["git", "-C", ROOT, "cat-file", "-e", BASE + "^{commit}"], capture_output=True).returncode == 0


def user_install_unchanged():
    with open(REF) as f:
        ref = json.load(f)
    if base_available():
        t.eq(collect(tree_copy("base")), ref, "the stored reference is what %s does (run again from git)" % BASE)
    now = collect(tree_copy("tree"))
    for (name, args, rc, so, files), (_n, _a, rc2, so2, files2) in zip(ref["rows"], now["rows"]):
        what = "%s desktop, install.py %s" % (name, " ".join(args) or "(install)")
        t.eq((rc2, so2), (rc, so), "user install, %s: the same exit code and output as %s" % (what, BASE), so2[-300:])
        t.eq(files2, files, "user install, %s: the same files in HOME as %s" % (what, BASE),
             sorted(k for k in set(files) | set(files2) if files.get(k) != files2.get(k)))
    t.eq(len(now["rows"]), len(ref["rows"]), "user install: every reference run made")


if sys.argv[1:] == ["--record"]:
    try:
        os.makedirs(os.path.dirname(REF), exist_ok=True)
        with open(REF, "w") as f:
            json.dump(collect(tree_copy("base")), f, indent=1, sort_keys=True)
            f.write("\n")
        print("recorded", REF)
    finally:
        shutil.rmtree(SCRATCH, ignore_errors=True)
    sys.exit(0)

try:
    run = staged()
    icons_same(run)
    live(run)
    run.cleanup()
    keyboard_start()
    user_install_unchanged()
finally:
    shutil.rmtree(SCRATCH, ignore_errors=True)
sys.exit(t.finish())
