#!/usr/bin/env python3
"""The package's staged install (plan 3.1 step 8 / 3.2 greeter, contract K1), no screen:

- `install.py --system --destdir DIR` (python3 -I -B, fresh HOME, as the ISO pipeline runs it):
  nfua_common.testing.stage's checks (exit 0, nothing in HOME, the real /usr, /etc and home install
  folders unchanged, the layout lint); exactly the program files of the user install in
  /usr/lib/nfua/nfua-greeter; the launcher differs from the repo's only in its folder and settings
  path (so its fallback to lightdm-gtk-greeter is the same code); the greeter entry, LightDM's
  default-greeter drop-in, the default settings (no picture, automatic scale, the distro's font);
- nothing below /usr/local, nothing in /etc/lightdm, no bridge;
- the packaged copy reads /etc/xdg/nfua/greeter/nfua-greeter.conf, this PC's copy its own folder's;
- the staged greeter's own self-check (greeter.py --check, no screen) passes with the shipped
  settings: the built-in blue, the font found, liblightdm loaded;
- this PC's user install is unchanged: --status, --dry-run, --dry-run --trial and a real --trial
  below a test root give the same output and the same files as the last commit before the
  packaging mode (BASE); only the program's own conf.py differs.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
LIB = os.environ.get("NFUA_COMMON") or os.path.join(os.path.dirname(ROOT), "nfua-common")
sys.path.insert(0, LIB)
sys.path.insert(0, os.path.join(ROOT, "greeter"))
import conf as C  # noqa: E402
from nfua_common import automation  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

BASE = "df3cc57"           # the last commit before `install.py --system` (the user-install reference)
APPDIR = "/usr/lib/nfua/nfua-greeter"
CONF = "/etc/xdg/nfua/greeter/nfua-greeter.conf"
t = Checks("nfua-greeter system stage")
tmp_base = tempfile.gettempdir() if os.path.realpath(tempfile.gettempdir()).startswith("/tmp/") else "/tmp"
SCRATCH = tempfile.mkdtemp(prefix="nfua-greeter-system-", dir=tmp_base)    # install.py --root wants /tmp/...
sys.path.insert(0, ROOT)
import install as I  # noqa: E402  (its constants only: PROGRAM, EXECUTABLE)


def staged_run():
    run = stage.run(os.path.join(ROOT, "install.py"))
    prog = [APPDIR + "/" + f for f in I.PROGRAM]
    stage.check(t, run, arch="all", must=prog + ["/usr/share/xgreeters/nfua-greeter.desktop",
                                                 "/usr/share/lightdm/lightdm.conf.d/60-nfua-greeter.conf", CONF])
    files = sorted(run.staged)
    t.eq(files, sorted(prog + ["/usr/share/xgreeters/nfua-greeter.desktop",
                               "/usr/share/lightdm/lightdm.conf.d/60-nfua-greeter.conf", CONF]),
         "staged: the user install's program files, the greeter entry, the drop-in, the settings; nothing else")
    t.ok(not [f for f in files if f.startswith(("/usr/local/", "/etc/lightdm/")) or "/lightdm/greeters/" in f],
         "nothing below /usr/local or /etc/lightdm, no bridge")
    for f in I.PROGRAM:
        want = 0o755 if os.path.basename(f) in I.EXECUTABLE else 0o644
        t.eq(os.stat(run.dest + APPDIR + "/" + f).st_mode & 0o777, want, "mode %o: %s" % (want, f))
        if f != "nfua-greeter-launch":
            with open(os.path.join(ROOT, "greeter", f), "rb") as a, open(run.dest + APPDIR + "/" + f, "rb") as b:
                if a.read() != b.read():
                    t.ok(False, "staged %s is the repo's file byte for byte" % f)
    with open(os.path.join(ROOT, "greeter", "nfua-greeter-launch")) as a, open(run.dest + APPDIR + "/nfua-greeter-launch") as b:
        src, staged = a.read().splitlines(), b.read().splitlines()
    diff = [(x, y) for x, y in zip(src, staged) if x != y]
    t.eq(len(src), len(staged), "launcher: the same number of lines as the repo's")
    t.eq(diff, [("DIR=/usr/local/share/nfua-greeter", "DIR=" + APPDIR),
                (src[[i for i, x in enumerate(src) if "${CONF:-$DIR/nfua-greeter.conf}" in x][0]],
                 src[[i for i, x in enumerate(src) if "${CONF:-$DIR/nfua-greeter.conf}" in x][0]].replace(
                     "${CONF:-$DIR/nfua-greeter.conf}", "${CONF:-%s}" % CONF))],
         "launcher: only its folder and settings path differ (the fallback code is the repo's)")
    r = subprocess.run(["sh", "-n", run.dest + APPDIR + "/nfua-greeter-launch"], capture_output=True, text=True)
    t.eq(r.returncode, 0, "staged launcher: valid sh", r.stderr)
    entry = {}
    with open(run.dest + "/usr/share/xgreeters/nfua-greeter.desktop") as f:
        for line in f:
            if "=" in line and not line.startswith("#"):
                k, v = line.rstrip("\n").split("=", 1)
                entry[k] = v
    t.eq(entry.get("Exec"), APPDIR + "/nfua-greeter-launch", "greeter entry runs the packaged launcher")
    t.ok(os.access(run.dest + entry.get("Exec", "/x"), os.X_OK), "the entry's launcher is staged and executable")
    t.eq(entry.get("Type"), "Application", "greeter entry Type=Application")
    with open(run.dest + "/usr/share/lightdm/lightdm.conf.d/60-nfua-greeter.conf") as f:
        seat = [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    t.eq(seat, ["[Seat:*]", "greeter-session=nfua-greeter"], "LightDM drop-in: greeter-session=nfua-greeter")
    got = C.load(run.dest + CONF)
    want = {k: d for k, (d, _kind, _m) in C.KEYS.items()}
    want["font-family"] = "Liberation Sans"
    want["picture"] = "/usr/share/backgrounds/nfua/nfua-crimson-chevron-4k.jpg"
    t.eq(got, want, "default settings: every key at its default, the distro's ui font, the distro picture "
                    "nfua-crimson-chevron-4k (scale auto)")
    t.eq(got.get("numlock"), True, "R32: packaged default settings enable NumLock at login screen")
    t.eq(C.KEYS["picture"][0], "", "the code's own default picture stays \"\" (the built-in blue): only the "
                                  "package's settings name the distro picture")
    return run


def self_check(run):
    home = os.path.join(SCRATCH, "lightdm-home")
    os.makedirs(home)
    r = subprocess.run(["env", "-i", "PATH=/usr/bin:/bin", "HOME=" + home, "NFUA_HARNESS=noscreen",
                        "NFUA_COMMON=" + LIB, "NFUA_GREETER_CONF=" + run.dest + CONF,
                        "PYTHONPATH=", "/usr/bin/python3", "-I", run.dest + APPDIR + "/greeter.py", "--check"],
                       capture_output=True, text=True, timeout=120)
    try:
        chk = json.loads(r.stdout)
    except ValueError:
        chk = {}
    t.ok(chk.get("ok") is True, "staged greeter's self-check passes with the shipped settings", (r.stderr or r.stdout)[-600:])
    if os.path.lexists(C.DISTRO_PICTURE):
        t.eq(chk.get("picture"), C.DISTRO_PICTURE, "the distro picture is installed here: the greeter shows it")
    else:
        t.eq(chk.get("picture"), "(built-in blue)", "the distro picture not installed: the built-in blue")
        t.ok(any("nfua-backgrounds" in n for n in chk.get("notes") or []), "... named as a note, not an error",
             chk.get("notes"))
    t.eq(chk.get("font_family"), "Liberation Sans", "the shipped font family")
    # the same settings with the distro picture at a stand-in place: there -> shown; gone -> blue, no error
    standin = os.path.join(SCRATCH, "crimson.jpg")
    with open(standin, "wb") as f:
        f.write(b"\xff\xd8\xff\xd9")
    conf2 = os.path.join(SCRATCH, "standin.conf")
    with open(run.dest + CONF) as a, open(conf2, "w") as b:
        b.write(a.read().replace("picture=" + C.DISTRO_PICTURE, "picture=" + standin))
    loop = ("import sys, json; sys.path.insert(0, %r); import conf as C; C.DISTRO_PICTURE = %r; "
            "import runpy; sys.argv = ['greeter.py', '--check']; runpy.run_path(%r, run_name='__main__')"
            % (run.dest + APPDIR, standin, run.dest + APPDIR + "/greeter.py"))

    def check2():
        r2 = subprocess.run(["env", "-i", "PATH=/usr/bin:/bin", "HOME=" + home, "NFUA_HARNESS=noscreen",
                             "NFUA_COMMON=" + LIB, "NFUA_GREETER_CONF=" + conf2,
                             "PYTHONPATH=", "/usr/bin/python3", "-I", "-c", loop], capture_output=True, text=True,
                            timeout=120)
        try:
            return json.loads(r2.stdout), r2
        except ValueError:
            return {}, r2
    c2, r2 = check2()
    t.ok(c2.get("ok") is True and c2.get("picture") == standin, "distro picture installed: the greeter shows it",
         (r2.stderr or r2.stdout)[-400:])
    os.remove(standin)
    c2, r2 = check2()
    t.ok(c2.get("ok") is True and c2.get("picture") == "(built-in blue)",
         "distro picture missing: the built-in blue, the self-check still ok", (r2.stderr or r2.stdout)[-400:])
    with open(conf2, "w") as b:
        b.write("[greeter]\npicture=%s\n" % os.path.join(SCRATCH, "own-missing.jpg"))
    c2, r2 = check2()
    t.ok(c2.get("ok") is False and any("own-missing.jpg" in e for e in c2.get("errors") or []),
         "an own picture that is missing is still an error (unchanged)", c2.get("errors"))


def staged_status(run):
    """M-161: staged packaged greeter --status works with no DISPLAY, no LightDM, fast (< 0.5 s), exit 0."""
    t0 = time.monotonic()
    r = subprocess.run(["env", "-i", "PATH=/usr/bin:/bin", "/usr/bin/python3", "-I",
                        run.dest + APPDIR + "/greeter.py", "--status"],
                       capture_output=True, text=True, timeout=10)
    dt = time.monotonic() - t0
    t.eq(r.returncode, 0, "staged greeter --status: exit 0", r.stderr)
    t.ok(dt < 0.5, "staged greeter --status: fast (%.3fs < 0.5s)" % dt, dt)
    t.eq(r.stderr, "", "staged greeter --status: empty stderr")
    try:
        st = json.loads(r.stdout)
    except ValueError:
        st = {}
    t.eq(st.get("app"), "nfua-greeter", "staged greeter --status: app", r.stdout)
    t.eq(st.get("mode"), "packaged", "staged greeter --status: packaged mode", st)
    t.eq(st.get("installed"), True, "staged greeter --status: installed true", st)
    for k in ("xgreeter", "seat_conf", "settings_conf", "greeter_log"):
        t.ok(k in st, "staged greeter --status: has key %s" % k, st)


def settings_path():
    t.eq(C.default_path(APPDIR), CONF, "packaged copy reads /etc/xdg/nfua/greeter/nfua-greeter.conf")
    t.eq(C.default_path("/usr/local/share/nfua-greeter"), "/usr/local/share/nfua-greeter/nfua-greeter.conf",
         "this PC's installed copy reads its own folder's file (unchanged)")
    t.eq(C.default_path(os.path.join(ROOT, "greeter")), "/usr/local/share/nfua-greeter/nfua-greeter.conf",
         "a checkout: this PC's file (what install.py writes)")
    t.eq(C.PATH, "/usr/local/share/nfua-greeter/nfua-greeter.conf", "conf.PATH of this checkout unchanged")
    live = "/usr/local/share/nfua-greeter/nfua-greeter.conf"     # this PC's installed settings (read only)
    if os.path.isfile(live):
        t.ok(C.load(live)["picture"] != C.DISTRO_PICTURE,
             "this PC's own settings do not name the distro picture (what it shows stays)", C.load(live)["picture"])


REF = os.path.join(HERE, "data", "user-install-%s.json" % BASE)
PROG = "usr/local/share/nfua-greeter/"
STATUS_SKIP = ('"time"', '"commit"', '"trial_time"')     # the manifest's clock and commit lines


def base_available():
    return subprocess.run(["git", "-C", ROOT, "cat-file", "-e", BASE + "^{commit}"], capture_output=True).returncode == 0


def tree(root):
    """{relative path: [mode, sha256 of the bytes with ROOT written as <root>]}; the manifest as its
    data without time / commit; byte code (the self-check runs python3 -I) left out."""
    import hashlib
    out = {}
    for d, dirs, names in os.walk(root):
        dirs[:] = [x for x in dirs if x != "__pycache__"]
        for n in names:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, root)
            with open(p, "rb") as f:
                data = f.read().replace(root.encode(), b"<root>")
            if rel == PROG + "MANIFEST.json":
                m = json.loads(data)
                for k in ("time", "trial_time", "commit"):
                    m.pop(k, None)
                out[rel] = [os.stat(p).st_mode & 0o777, m]
            else:
                out[rel] = [os.stat(p).st_mode & 0o777, hashlib.sha256(data).hexdigest()]
    return out


def collect(kind):
    """The user install of BASE (kind "base", from git) or of this tree ("tree") below a test root:
    --status, --dry-run --trial, --dry-run, a real --trial, --status, --dry-run (output with the
    paths as placeholders) and the files the trial wrote."""
    d, root, home, fake = (os.path.join(SCRATCH, n) for n in ("src", "root", "home", "bin"))
    for x in (d, root, home, fake):
        shutil.rmtree(x, ignore_errors=True)
    if kind == "base":
        os.makedirs(d)
        arc = subprocess.run(["git", "-C", ROOT, "archive", BASE], capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", d], input=arc, check=True)
    else:                                 # this tree as it is (also the harness's export without .git)
        shutil.copytree(ROOT, d, ignore=shutil.ignore_patterns("__pycache__", ".git", "shots"))
    os.makedirs(root)
    os.makedirs(home)
    os.makedirs(fake)
    with open(os.path.join(fake, "sudo"), "w") as f:      # never reached below a test root; fails if it is
        f.write("#!/bin/sh\necho \"$*\" >> %s/sudo-calls\nexit 1\n" % SCRATCH)
    os.chmod(os.path.join(fake, "sudo"), 0o755)
    env = dict(os.environ, HOME=home, PATH=fake + ":" + os.environ.get("PATH", "/usr/bin:/bin"),
               XDG_CONFIG_HOME=home + "/.config", XDG_CACHE_HOME=home + "/.cache",
               NFUA_GREETER_SKIP_TRIAL_CHECK="1", NFUA_GREETER_TEST="1")
    for k in [k for k in env if automation.is_marker(k)]:
        env.pop(k, None)
    rows = []
    for args in (["--status"], ["--dry-run", "--trial"], ["--dry-run"], ["--trial"], ["--status"], ["--dry-run"]):
        r = subprocess.run([sys.executable, "-B", os.path.join(d, "install.py"), "--root", root, "--running-greeter",
                            "lightdm-gtk-greeter-hidpi"] + args, capture_output=True, text=True, env=env,
                           timeout=180, stdin=subprocess.DEVNULL)
        so = re.sub(r"[^ \n]*nfua-greeter-install-[A-Za-z0-9_]+", "<writer tmp>",
                    r.stdout.replace(root, "<root>").replace(d, "<src>").replace(home, "<home>"))
        if args == ["--status"]:
            so = "\n".join(x for x in so.splitlines() if not any(k in x for k in STATUS_SKIP))
        rows.append([args, r.returncode, so])
    return {"base": BASE, "rows": rows, "files": tree(root)}


def user_install_unchanged():
    """This tree's user install against BASE's (the last commit before the packaging mode): the same
    output and files below a test root, except the program's own conf.py. BASE's result is stored in
    tests/data (the harness runs an export without git history); where git has BASE, it is run again
    and must equal the file."""
    with open(REF) as f:
        ref = json.load(f)
    if base_available():
        t.eq(collect("base"), ref, "the stored reference is what %s does (run again from git)" % BASE)
    now = collect("tree")
    vendor_commit = json.load(open(os.path.join(ROOT, "greeter/vendor/VENDOR.json")))["commit"]
    for (args, rc, so), (_a, rc2, so2) in zip(ref["rows"], now["rows"]):
        if args == ["--status"]:
            so_cmp = re.sub(r'"lockscreen_commit": "[^"]+"', '"lockscreen_commit": "<synced>"', so)
            so2_cmp = re.sub(r'"lockscreen_commit": "[^"]+"', '"lockscreen_commit": "<synced>"', so2)
            t.eq((rc2, so2_cmp), (rc, so_cmp), "user install %s: the same exit code and output as %s" % (" ".join(args), BASE),
                 so2[-400:])
            if '"lockscreen_commit": "' in so2:
                t.eq(json.loads(so2).get("lockscreen_commit"), vendor_commit,
                     "user install --status lockscreen_commit matches synced VENDOR.json (%s)" % vendor_commit)
        else:
            t.eq((rc2, so2), (rc, so), "user install %s: the same exit code and output as %s" % (" ".join(args), BASE),
                 so2[-400:])
    t.eq(len(now["rows"]), len(ref["rows"]), "user install: every reference run made")
    old, new = ref["files"], now["files"]
    t.eq(sorted(new), sorted(old), "user --trial: the same files below the test root as %s" % BASE)
    differ = sorted(k for k in old if k in new and old[k] != new[k])
    # conf.py: the packaging paths (+ DISTRO_PICTURE), X-4 gate, R32 numlock=true default; nfua-greeter.conf: R32 numlock=true default;
    # greeter.py: --check names a missing DISTRO_PICTURE as a note (M3 W-DEFAULTS), X-4/P2-5, R32 enable_numlock;
    # nfua-greeter-launch: X-4 gate; xkb.py: evdev.xml P2-5 + R32 enable_numlock; screens.py: AUD-37 shared scaling with nfua_common.scale;
    # vendor/lockui.py + vendor/x11.py + vendor/VENDOR.json: synced from nfua-lockscreen (M-144 avatar + MinuteClock/x11)
    t.eq(differ, [PROG + "conf.py", PROG + "greeter.py", PROG + "nfua-greeter-launch", PROG + "nfua-greeter.conf",
                  PROG + "screens.py", PROG + "vendor/VENDOR.json", PROG + "vendor/lockui.py", PROG + "vendor/x11.py",
                  PROG + "xkb.py"],
         "user --trial: every file the same as %s (the manifest apart from time / commit) except conf.py, "
         "greeter.py, nfua-greeter-launch, nfua-greeter.conf, screens.py, xkb.py and synced vendor files" % BASE, differ)
    t.ok(not os.path.exists(os.path.join(SCRATCH, "sudo-calls")), "no sudo call in any of these runs")


if sys.argv[1:] == ["--record"]:          # the reference from BASE (needs the git history)
    os.makedirs(os.path.dirname(REF), exist_ok=True)
    with open(REF, "w") as f:
        json.dump(collect("base"), f, indent=1, sort_keys=True)
        f.write("\n")
    shutil.rmtree(SCRATCH, ignore_errors=True)
    print("recorded", REF)
    sys.exit(0)


try:
    run = staged_run()
    settings_path()
    self_check(run)
    staged_status(run)
    run.cleanup()
    user_install_unchanged()
finally:
    shutil.rmtree(SCRATCH, ignore_errors=True)
sys.exit(t.finish())
