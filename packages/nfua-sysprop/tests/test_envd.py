"""environment.d: our parser / expansion / order against systemd's own generator (run read-only on
throwaway folders), the writer's round trip, in-place edits, and the sign-in importer (PATH rules,
skipped names, import_all, shell output, fail-safe, no values in the log, speed, stale browser
locks after a rename). The user's real files are read for their variable NAMES only."""

import glob
import json
import os
import pwd
import random
import shlex
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
import wire                                            # noqa: E402,F401  (finds nfua_common)
from nfua_common import testing                       # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks          # noqa: E402

import envd                                            # noqa: E402
import fixture                                         # noqa: E402
import signin                                          # noqa: E402
sys.path.insert(0, os.path.join(ROOT, "service"))
import spservice as sp                                 # noqa: E402

GEN = "/usr/lib/systemd/user-environment-generators/30-systemd-environment-d-generator"
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
t = Checks("envd")
before = fixture.host_checks()
work = tempfile.mkdtemp(prefix="nfua-sp-envd-", dir=os.environ.get("W") or None)
assert os.path.realpath(work) != os.path.realpath(REAL_HOME) and not work.startswith(os.path.join(REAL_HOME, ".config"))


def folder(name, files):
    """A throwaway config home with environment.d/<files>."""
    cfg = os.path.join(work, name, "cfg")
    d = os.path.join(cfg, "environment.d")
    os.makedirs(d)
    for n, text in files.items():
        with open(os.path.join(d, n), "w") as f:
            f.write(text)
    return cfg


def generator(cfg, extra=None):
    env = {"HOME": os.path.join(work, "home"), "PATH": "/usr/bin:/bin", "XDG_CONFIG_HOME": cfg}
    env.update(extra or {})
    p = subprocess.run([GEN], env=env, capture_output=True, text=True, timeout=20)
    out = {}
    for line in p.stdout.splitlines():
        k, _, v = line.partition("=")
        out[k] = unescape(v)
    return out, env


C_ESC = {"t": "\t", "n": "\n", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v"}


def unescape(v):
    """The generator's output form: bare, or double quotes with C escapes for control characters
    and a backslash before " \\ ` $."""
    if not (len(v) >= 2 and v[0] == '"' and v[-1] == '"'):
        return v
    v, out, i = v[1:-1], [], 0
    while i < len(v):
        c = v[i]
        if c == "\\" and i + 1 < len(v):
            out.append(C_ESC.get(v[i + 1], v[i + 1]))
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def ours(cfg, env):
    merged, who, _raw = envd.merge(envd.files(user=os.path.join(cfg, "environment.d")), base={}, fallback=env)
    return merged


EDGE = r"""# edge cases
A=plain
B="two words"
C='single $HOME'
D="dq $HOME"
E=${PATH}:/opt/x
F="lit \$HOME"
G=$$HOME
H=${NOPE:-dflt}
I="a\"b"
EMPTY=
EMPTYQ=""
SET=x
DEF1=${UNSETVAR:-d1}
EMPTYVAL=${EMPTYENV:-d2}
ALT=${SET:+alt}
ALT2=${UNSETVAR:+alt}
TRAIL=abc
MID=a b
SQ='a' b
BR=${SET
DOL=$
DASH=$-x
ESC=a\ b
CONT=a\
b
# comment \
AFTERCOMMENT=1
 SP = v
1BAD=1
NEST=${UNSETVAR:-${SET}y}
RAW=$SET-$SET.x
TAB="a	b"
BS="a\qb"
COLON=${SET:x}
EMPTYNAME=${}
SEMI;=1
; semicolon comment
HASH=a#b
LAST=end"""


def against_generator():
    cfg = folder("edge", {"50-edge.conf": EDGE})
    gen, env = generator(cfg, {"EMPTYENV": ""})
    mine = ours(cfg, env)
    names = [a["key"] for a in envd.parse(EDGE) if a["value"] is not None and envd.name_ok(a["key"])]
    for n in dict.fromkeys(names):
        t.eq(mine.get(n), gen.get(n), "same as systemd: %s" % n)
    t.ok("EMPTY" not in gen and "EMPTY" not in mine and "EMPTYQ" not in mine, "an empty value is ignored by both")
    t.ok("1BAD" not in mine, "a bad name is ignored")
    t.eq(sorted(k for k in mine if k not in ("PATH", "QT_ACCESSIBILITY")),
         sorted(k for k in gen if k not in ("PATH", "QT_ACCESSIBILITY")), "the same names")
    t.eq((mine.get("PATH"), mine.get("QT_ACCESSIBILITY")), (gen.get("PATH"), gen.get("QT_ACCESSIBILITY")),
         "system files (the real /etc/environment, 90qt-a11y) merged the same way")
    # order across folders and masking
    sysd = os.path.join(work, "order-sys")
    os.makedirs(sysd)
    for n, txt in (("10-a.conf", "O=sys10\nP=sys\n"), ("30-c.conf", "O=sys30\n"), ("20-b.conf", "O=hidden\n")):
        with open(os.path.join(sysd, n), "w") as f:
            f.write(txt)
    cfg2 = folder("order", {"20-b.conf": "O=user20\n", "40-d.conf": "Q=${O}\n", "15-masked.conf": ""})
    fl = envd.files(user=os.path.join(cfg2, "environment.d"), system=(sysd,))
    t.eq([n for n, _p, _s in fl], ["10-a.conf", "20-b.conf", "30-c.conf", "40-d.conf"], "order by name, masked left out")
    t.eq([s for _n, _p, s in fl], ["system", "user", "system", "user"], "the user folder wins a shared name")
    merged, who, _ = envd.merge(fl, {}, {})
    t.eq((merged["O"], merged["Q"]), ("sys30", "sys30"), "later file wins; expansion sees earlier ones")


def real_names():
    """The user's real files: their NAMES with fake values, through systemd and through ours + the importer."""
    real = sorted(glob.glob(os.path.join(REAL_HOME, ".config", "environment.d", "*.conf")))
    files = {}
    allnames = []
    for i, p in enumerate(real):
        names = [a["key"] for a in envd.parse(envd.read(p)) if a["value"] is not None and envd.name_ok(a["key"])]
        allnames += names
        files[os.path.basename(p)] = "".join("%s=fake-%d-%s\n" % (n, i, n.lower()) for n in names)
    files[envd.OWN_FILE] = "NFUA_SYSPROP_TEST=fake own\nPATH=${PATH}:/opt/fake/bin\n"
    t.ok(len(real) >= 1, "found the user's own environment.d files (names only)", [os.path.basename(p) for p in real])
    cfg = folder("realnames", files)
    gen, env = generator(cfg)
    mine = ours(cfg, env)
    for n in allnames + ["NFUA_SYSPROP_TEST", "PATH"]:
        t.eq(mine.get(n), gen.get(n), "real name %s: same value as systemd" % n)
    session = {"HOME": env["HOME"], "PATH": "/home/x/.local/bin:/usr/local/bin:/usr/bin:/bin", "DISPLAY": ":5"}
    old_cfg = os.environ.get("XDG_CONFIG_HOME")
    os.environ["XDG_CONFIG_HOME"] = cfg
    try:
        r = signin.compute(env=session, file_list=envd.files(user=os.path.join(cfg, "environment.d")), import_all=True)
    finally:
        if old_cfg is None:
            os.environ.pop("XDG_CONFIG_HOME", None)
        else:
            os.environ["XDG_CONFIG_HOME"] = old_cfg
    for n in allnames + ["NFUA_SYSPROP_TEST"]:
        t.eq(r["exports"].get(n), gen.get(n), "importer exports %s with systemd's value" % n)
    t.eq(r["exports"]["PATH"], session["PATH"] + ":/opt/fake/bin", "PATH = the current PATH + the user's folder")
    r2 = signin.compute(env=session, file_list=envd.files(user=os.path.join(cfg, "environment.d")), import_all=False)
    t.eq(sorted(r2["exports"]), ["NFUA_SYSPROP_TEST", "PATH"], "import_all off: only 99-nfua-sysprop.conf")


def writer():
    rnd = random.Random(7)
    alphabet = "aZ09_ -=$#;'\"\\`{}:./%~\t!*?é"
    bad = []
    for _ in range(400):
        tpl = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(1, 12)))
        tpl = tpl.strip(" \t") or "x"
        got = envd.parse(envd.assignment("K", tpl) + "\n")
        if not got or got[0]["value"] != tpl:
            bad.append(tpl)
    t.eq(bad, [], "parse(quote(v)) == v for 400 random values")
    t.raises(ValueError, lambda: envd.quote("a\nb"), "a line break cannot be written")
    t.eq(envd.quote("/opt/x:${PATH}"), "/opt/x:${PATH}", "plain values bare")
    t.eq(envd.quote("two words"), '"two words"', "spaces quoted")
    t.eq(envd.percent_to_template("%PATH%;%USERPROFILE%x"), "${PATH};${USERPROFILE}x", "%NAME% -> ${NAME}")
    # quoted values agree with systemd too
    vals = ["a b", 'q"x', "back\\slash", "tick`x", "$HOME/x", "${HOME}y z", "it's", "tab\tx", "#hash", ";semi"]
    cfg = folder("quoted", {"50-q.conf": "".join(envd.assignment("V%d" % i, v) + "\n" for i, v in enumerate(vals))})
    gen, env = generator(cfg)
    mine = ours(cfg, env)
    t.eq([mine.get("V%d" % i) for i in range(len(vals))], [gen.get("V%d" % i) for i in range(len(vals))],
         "written values read the same by systemd")
    # in-place edits
    text = "# mine\nA=1\nB=\"x y\"\nC=a\\\nb\n# end\nA=2\n"
    t.eq(envd.set_in_text(text, "B", "z"), "# mine\nA=1\nB=z\nC=a\\\nb\n# end\nA=2\n", "set in place")
    t.eq(envd.set_in_text(text, "A", "9"), "# mine\nB=\"x y\"\nC=a\\\nb\n# end\nA=9\n", "the last assignment wins, earlier ones go")
    t.eq(envd.set_in_text(text, "C", "q"), "# mine\nA=1\nB=\"x y\"\nC=q\n# end\nA=2\n", "a continued line replaced whole")
    t.eq(envd.set_in_text(text, "NEW", "n"), text + "NEW=n\n", "new names at the end")
    t.eq(envd.remove_in_text(text, "A"), "# mine\nB=\"x y\"\nC=a\\\nb\n# end\n", "removed everywhere")
    t.eq(envd.remove_in_text("A=1\n", "A"), "", "removing the last line")


def rules_agree():
    t.eq((signin.SESSION_NAMES, signin.SESSION_PREFIXES, signin.SCALE_NAMES),
         (sp.SESSION_NAMES, sp.SESSION_PREFIXES, sp.SCALE_NAMES), "the importer's protected names = the helper's")


def importer():
    files = {envd.OWN_FILE: "PATH=/opt/before:${PATH}:/opt/after:/usr/bin\nTOKEN=supersecret123\nDISPLAY=:9\n"
                            "XDG_DATA_DIRS=/x\nQT_SCREEN_SCALE_FACTORS=1\nEDITOR=nano\nQUOTE=it's \"fine\"\n",
             "fps-limit.conf": "DXVK_FRAME_RATE=156\n", "zz-wholesale.conf": "PATH=/opt/whole\n"}
    cfg = folder("imp", files)
    home = os.path.join(work, "imphome")
    os.makedirs(home)
    env = {"HOME": home, "PATH": "/home/x/.local/bin:/usr/local/bin:/usr/bin:/bin", "XDG_CONFIG_HOME": cfg,
           "XDG_STATE_HOME": os.path.join(home, "state"), "DISPLAY": ":5", "EDITOR": "vi"}
    r = signin.compute(env=env, file_list=envd.files(user=os.path.join(cfg, "environment.d")), import_all=True)
    t.eq(r["exports"]["PATH"], "/opt/before:/home/x/.local/bin:/usr/local/bin:/usr/bin:/bin:/opt/after:/opt/whole",
         "PATH: before / current / after, no duplicate, a wholesale PATH only adds", r["exports"]["PATH"])
    t.eq(r["skipped"], {"DISPLAY": "session", "XDG_DATA_DIRS": "session", "QT_SCREEN_SCALE_FACTORS": "scale"},
         "session and Scale names skipped")
    t.ok("DISPLAY" not in r["exports"] and "QT_SCREEN_SCALE_FACTORS" not in r["exports"], "never exported")
    t.eq((r["exports"]["EDITOR"], r["exports"]["DXVK_FRAME_RATE"]), ("nano", "156"), "user values exported")
    # the real command, as ~/.xsessionrc runs it
    cmd = [sys.executable, "-I", os.path.join(ROOT, "signin.py"), "--sh"]
    shenv = dict(env, PATH=env["PATH"])
    script = 'eval "$(%s)"; printf "%%s\\n" "$EDITOR" "$QUOTE" "$PATH" "$DISPLAY" "$TOKEN"' % " ".join(shlex.quote(c) for c in cmd)
    out = subprocess.run(["/bin/sh", "-c", script], env=shenv, capture_output=True, text=True, timeout=20).stdout.splitlines()
    t.eq(out[:2], ["nano", "it's \"fine\""], "sh eval sets the values, quotes intact", out)
    t.ok(out[2].startswith("/opt/before:/home/x/.local/bin") and out[3] == ":5", "PATH kept, DISPLAY untouched", out)
    logp = os.path.join(home, "state", "nfua", "sysprop", "signin.log")
    log = open(logp).read()
    t.ok("supersecret123" not in log and "nano" not in log and "TOKEN" in log, "the log has names, never values", log)
    t.ok("skipped: DISPLAY(session)" in log, "skipped names in the log")
    # speed
    times = []
    for _ in range(5):
        a = time.monotonic()
        subprocess.run(cmd, env=shenv, capture_output=True, timeout=20)
        times.append(time.monotonic() - a)
    best = min(times)
    print("INFO nfua-sysprop-signin --sh: best %.0f ms, median %.0f ms" % (best * 1000, sorted(times)[2] * 1000))
    t.ok(best < 0.1, "under 100 ms (best of 5: %.0f ms)" % (best * 1000))
    # --check
    chk = json.loads(subprocess.run([sys.executable, "-I", os.path.join(ROOT, "signin.py"), "--check"], env=shenv,
                                    capture_output=True, text=True, timeout=20).stdout)
    t.ok("TOKEN" in chk["export"] and "supersecret123" not in json.dumps(chk), "--check: names only", chk)
    # import_all off by the setting
    os.makedirs(os.path.join(cfg, "nfua", "sysprop"))
    with open(os.path.join(cfg, "nfua", "sysprop", "settings.json"), "w") as f:
        json.dump({"import_all": False}, f)
    out = subprocess.run(cmd, env=shenv, capture_output=True, text=True, timeout=20).stdout
    t.ok("DXVK_FRAME_RATE" not in out and "EDITOR" in out, "import_all false in settings.json: own file only", out)
    # fail-safe
    with open(os.path.join(cfg, "nfua", "sysprop", "settings.json"), "w") as f:
        f.write("{broken")
    with open(os.path.join(cfg, "environment.d", "50-garbage.conf"), "wb") as f:
        f.write(b"\xff\xfe\x00garbage=\x01\n=novalue\nOK2=1\n")
    p = subprocess.run(cmd, env=shenv, capture_output=True, text=True, timeout=20)
    t.ok(p.returncode == 0 and "export OK2='1'" in p.stdout, "broken settings and a garbage file: still works", p.stdout[-200:])
    crash = ("import sys; sys.path.insert(0, %r); import signin, envd\n"
             "def boom(*a, **k): raise RuntimeError('x')\n"
             "envd.merge = boom\nrc = signin.main(['--sh'])\nprint('RC', rc)") % ROOT
    p = subprocess.run([sys.executable, "-I", "-c", crash], env=shenv, capture_output=True, text=True, timeout=20)
    t.eq(p.stdout.strip(), "RC 0", "any error: prints nothing, exit 0", p.stdout + p.stderr)
    t.ok("error: RuntimeError" in open(logp).read(), "the error is logged by its kind only")


def locks():
    fx_root = os.path.join(work, "lockroot")
    for d in ("var/lib/nfua-sysprop", "proc/sys/kernel/random"):
        os.makedirs(os.path.join(fx_root, d))
    home = os.path.join(work, "lockhome")
    free = [n for n in range(3999000, 4000000) if not os.path.exists("/proc/%d" % n)][:3]      # pids nobody has
    profiles = {"web-browser": "example-pc-%d" % free[0], "browser-app": "example-pc-%d" % free[1],
                "chromium/Default": "gamer-pc-55", "other": "example-pc-abc"}
    for p, target in profiles.items():
        d = os.path.join(home, ".config", p)
        os.makedirs(d)
        os.symlink(target, os.path.join(d, "SingletonLock"))
        os.symlink("123456", os.path.join(d, "SingletonCookie"))
        os.symlink("/tmp/x/SingletonSocket", os.path.join(d, "SingletonSocket"))
    cc = os.path.join(home, ".local/share/other-browser/profile")
    os.makedirs(cc)
    os.symlink("example-pc-%d" % free[2], os.path.join(cc, "SingletonLock"))

    def setup(kernel, boot):
        with open(os.path.join(fx_root, "var/lib/nfua-sysprop/hostname.json"), "w") as f:
            json.dump({"old": "example-pc", "new": "gamer-pc", "boot_id": "boot-1"}, f)
        with open(os.path.join(fx_root, "proc/sys/kernel/hostname"), "w") as f:
            f.write(kernel + "\n")
        with open(os.path.join(fx_root, "proc/sys/kernel/random/boot_id"), "w") as f:
            f.write(boot + "\n")
    env = {"HOME": home, "NFUA_SYSPROP_ROOT": fx_root, "PATH": "/usr/bin:/bin",
           "XDG_CONFIG_HOME": os.path.join(home, ".config"), "XDG_STATE_HOME": os.path.join(home, "state")}
    cmd = [sys.executable, "-I", os.path.join(ROOT, "signin.py"), "--sh"]
    setup("example-pc", "boot-1")
    subprocess.run(cmd, env=env, capture_output=True, timeout=20)
    t.ok(os.path.islink(os.path.join(home, ".config/web-browser/SingletonLock")), "before the restart: nothing removed")
    setup("gamer-pc", "boot-1")
    subprocess.run(cmd, env=env, capture_output=True, timeout=20)
    t.ok(os.path.islink(os.path.join(home, ".config/web-browser/SingletonLock")), "same boot: nothing removed")
    # a live 'chrome' process with the lock's pid keeps its lock
    holder = subprocess.Popen([sys.executable, "-c", "open('/proc/self/comm','w').write('chrome'); import time; time.sleep(30)"])
    time.sleep(0.3)
    os.unlink(os.path.join(home, ".config/browser-app/SingletonLock"))
    os.symlink("example-pc-%d" % holder.pid, os.path.join(home, ".config/browser-app/SingletonLock"))
    setup("gamer-pc", "boot-2")
    subprocess.run(cmd, env=env, capture_output=True, timeout=20)
    holder.kill()
    holder.wait()
    gone = lambda p: not os.path.lexists(os.path.join(home, p))                 # noqa: E731
    t.ok(gone(".config/web-browser/SingletonLock") and gone(".config/web-browser/SingletonCookie")
         and gone(".config/web-browser/SingletonSocket"), "after the restart: old-name links removed (browser)")
    t.ok(gone(".local/share/other-browser/profile/SingletonLock"), "a profile under ~/.local/share too")
    t.ok(not gone(".config/browser-app/SingletonLock"), "a lock held by a running browser process stays")
    t.ok(not gone(".config/chromium/Default/SingletonLock"), "a lock naming the new name stays")
    t.ok(not gone(".config/other/SingletonLock"), "a lock that is not 'name-pid' stays")
    log = open(os.path.join(home, "state", "nfua", "sysprop", "signin.log")).read()
    t.ok("stale browser locks removed" in log and "web-browser" in log, "the removal is logged", log[-300:])


def old_names():
    """The rename: the old-named own file is still the app's own until install.py moves it, and the
    importer reads the old settings folder until the new one exists."""
    root = tempfile.mkdtemp(prefix="nfua-sp-old-", dir=os.environ.get("W") or None)
    d = os.path.join(root, "environment.d")
    os.makedirs(d)
    old = os.path.join(d, envd.OLD_OWN_FILES[0])
    t.eq(envd.own_path(d), os.path.join(d, envd.OWN_FILE), "no file yet: new variables go to " + envd.OWN_FILE)
    with open(old, "w") as f:
        f.write("A=1\n")
    t.eq(envd.own_path(d), old, "only the old-named file: it stays the one written (never both)")
    t.ok(envd.name_ok("FOO") and envd.name_ok("_A1") and not envd.name_ok("FOO\n") and not envd.name_ok("1A"),
         "envd.name_ok rejects trailing newline and invalid names")
    t.ok(envd.is_own(old) and envd.is_own(os.path.join(d, envd.OWN_FILE)) and not envd.is_own(os.path.join(d, "x.conf")),
         "is_own: the new and the old name, nothing else")
    t.ok(signin.in_scope(old, "user", False), "import_all off: the old-named own file is still imported")
    with open(os.path.join(d, envd.OWN_FILE), "w") as f:
        f.write("A=2\n")
    t.eq(envd.own_path(d), os.path.join(d, envd.OWN_FILE), "both there: the new one")
    cfg = os.path.join(root, "cfg")
    os.makedirs(os.path.join(cfg, signin.OLD_FOLDERS[0]))
    with open(os.path.join(cfg, signin.OLD_FOLDERS[0], "settings.json"), "w") as f:
        json.dump({"import_all": False}, f)
    old_cfg = os.environ.get("XDG_CONFIG_HOME")
    os.environ["XDG_CONFIG_HOME"] = cfg
    try:
        t.eq(signin.settings().get("import_all"), False, "settings: the old folder until the new one exists")
        os.makedirs(os.path.join(cfg, "nfua", "sysprop"))
        with open(os.path.join(cfg, "nfua", "sysprop", "settings.json"), "w") as f:
            json.dump({"import_all": True}, f)
        t.eq(signin.settings().get("import_all"), True, "settings: the new folder once it is there")
    finally:
        if old_cfg is None:
            os.environ.pop("XDG_CONFIG_HOME", None)
        else:
            os.environ["XDG_CONFIG_HOME"] = old_cfg


for fn in (against_generator, real_names, writer, rules_agree, importer, locks, old_names):
    t.section(fn)
t.eq(fixture.host_checks(), before, "the real files (and ~/.config/environment.d) did not change")
sys.exit(t.finish())
