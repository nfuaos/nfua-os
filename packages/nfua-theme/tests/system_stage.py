#!/usr/bin/env python3
"""The package stage of the window frames (package nfua-theme: `install.py --system --destdir DIR`, contract
K1) and that the user install of this computer did not change with it. No display, no bus: xfconf-query is a
stand-in on PATH that logs its calls (it answers the theme in use from a file); every HOME is a throwaway one.

  1. nfua_common.testing.stage: python3 -I -B install.py --system --destdir DIR with a fresh, empty HOME and a
     clean environment (as the ISO pipeline runs it): exit 0, nothing in HOME, the real /usr, /etc and the
     home's install folders unchanged, the layout lint clean (architecture all), the nine scale themes, the
     tool and its command; nothing of xfwm4-patch/, tests/ or docs.
  2. Each staged theme is make_theme.py's default look for its scale, byte for byte (a user's own settings
     file is never read: the stage runs with a planted, non-default settings file in reach and ignores it).
  3. The packaged tool works for a user: the staged code folder made read-only, `nfua-frames --set
     title_height 72` rebuilds into ~/.cache/nfua/frames/build and installs into ~/.local/share/themes, writes
     nothing into the code folder and makes no ~/.local/bin link.
  4. The user install is unchanged: install.sh of this tree and of the commit before the package stage
     (BASELINE, a git archive of it) into two throwaway homes (full install, then --copy): the same theme
     files, the same command link (to its own make_theme.py), the same xfconf calls and output (folder names
     taken out). Needs git; an exported tree says NOT TESTED for this part.
"""
import io
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
LIB = os.environ.get("NFUA_COMMON") or os.path.join(os.path.dirname(HERE), "nfua-common")
if LIB not in sys.path:
    sys.path.insert(0, LIB)
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

BASELINE = "75139f6"          # main before the package stage (2026-11-27)
SCALES = list(range(100, 301, 25))
t = Checks("nfua-frames system stage")
WORK = tempfile.mkdtemp(prefix="nfua-frames-stage-")
for k in ("NFUA_FRAMES_SETTINGS", "WIN10FRAMES_SETTINGS", "NFUA_FRAMES_BUILD", "WIN10FRAMES_BUILD",
          "NFUA_FRAMES_NO_INSTALL", "WIN10FRAMES_NO_INSTALL", "DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS"):
    os.environ.pop(k, None)


def name(p):
    return "NFUA" if p == 200 else "NFUA-%d" % p


def tree(root, skip=()):
    out = {}
    for top, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if os.path.relpath(os.path.join(top, d), root) not in skip]
        for n in files + [d for d in dirs if os.path.islink(os.path.join(top, d))]:
            p = os.path.join(top, n)
            rel = os.path.relpath(p, root)
            if os.path.islink(p):
                out[rel] = ("link", os.readlink(p))
            else:
                with open(p, "rb") as f:
                    out[rel] = ("file", f.read())
    return out


def stub_bin(folder, theme_file):
    """A stand-in xfconf-query: logs every call; -p /general/theme answers / stores the file's text."""
    b = os.path.join(folder, "bin")
    os.makedirs(b, exist_ok=True)
    with open(os.path.join(b, "xfconf-query"), "w") as f:
        f.write('#!/bin/sh\necho "$*" >> "%s.log"\n'
                'case "$*" in\n'
                '  *"-p /general/theme -s "*) shift 5 2>/dev/null; v=""; for a in "$@"; do v=$a; done; '
                'printf %%s "$v" > "%s" ;;\n'
                '  *"-p /general/theme") cat "%s" 2>/dev/null; echo ;;\n'
                'esac\nexit 0\n' % (theme_file, theme_file, theme_file))
    os.chmod(os.path.join(b, "xfconf-query"), 0o755)
    return b


def home_env(home, binp):
    os.makedirs(home, exist_ok=True)
    return {"PATH": binp + ":/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8",
            "XDG_CONFIG_HOME": os.path.join(home, ".config"), "XDG_DATA_HOME": os.path.join(home, ".local", "share"),
            "XDG_CACHE_HOME": os.path.join(home, ".cache"), "XDG_STATE_HOME": os.path.join(home, ".local", "state"),
            "NFUA_COMMON": LIB, "NFUA_HARNESS": "1"}


def stage_part():
    # a non-default settings file where a careless stage could read it: the real HOME's place is never
    # touched, so the planted one goes into the throwaway HOME the helper gives the run (via XDG_CONFIG_HOME)
    plant = os.path.join(WORK, "plant")
    os.makedirs(os.path.join(plant, "nfua", "frames"))
    with open(os.path.join(plant, "nfua", "frames", "settings.json"), "w") as f:
        f.write('{"title_height": 90, "border_color": "#ff0000"}\n')
    must = ["/usr/share/themes/%s/xfwm4/themerc" % name(p) for p in SCALES]
    must += ["/usr/bin/nfua-frames", "/usr/lib/nfua/nfua-frames/make_theme.py", "/usr/lib/nfua/nfua-frames/install.sh"]
    run = stage.run(os.path.join(HERE, "install.py"), env={"XDG_CONFIG_HOME": plant, "NFUA_FRAMES_SETTINGS": "",
                                                          "WIN10FRAMES_SETTINGS": os.path.join(plant, "nfua", "frames",
                                                                                               "settings.json")})
    try:
        stage.check(t, run, arch="all", must=must, allow_warnings=False)
        extra = [p for p in run.staged if not (p.startswith("/usr/share/themes/NFUA") or p in must)]
        t.eq(extra, [], "nothing else is staged (no xfwm4-patch/, tests/, docs, README, install.py)")
        t.eq(sorted(os.listdir(os.path.join(run.dest, "usr", "share", "themes"))), sorted(name(p) for p in SCALES),
             "the nine scale themes (NFUA = 200 %, NFUA-100 .. NFUA-300)")
        with open(os.path.join(run.dest, "usr", "bin", "nfua-frames")) as f:
            t.ok("/usr/lib/nfua/nfua-frames/make_theme.py" in f.read(), "/usr/bin/nfua-frames runs the packaged tool")
        # 2. the default look per scale, built here with an absent settings file
        for p in SCALES:
            ref = os.path.join(WORK, "ref", name(p), "xfwm4")
            r = subprocess.run([sys.executable, os.path.join(HERE, "make_theme.py"), "--scale", str(p), ref],
                               env=dict(home_env(os.path.join(WORK, "refhome"), "/usr/bin"),
                                        NFUA_FRAMES_SETTINGS=os.path.join(WORK, "absent.json")),
                               capture_output=True, text=True)
            got = tree(os.path.join(run.dest, "usr", "share", "themes", name(p), "xfwm4"))
            want = tree(ref)
            t.ok(r.returncode == 0 and got == want and len(want) > 40,
                 "%s staged = the default look at %d %% (%d files, byte for byte)" % (name(p), p, len(want)),
                 r.stderr[-200:] or sorted(set(got) ^ set(want))[:4] or [k for k in got if got[k] != want.get(k)][:4])
        with open(os.path.join(run.dest, "usr", "share", "themes", "NFUA", "xfwm4", "themerc")) as f:
            rc = f.read()
        t.ok("Device pixels for 200 % scaling" in rc and "border_color" not in rc,
             "the planted settings file was not read (200 % themerc is the default)")
        if run.rc == 0:
            packaged_tool(run.dest)
    finally:
        run.cleanup()


def packaged_tool(dest):
    code = os.path.join(WORK, "pkg", "usr", "lib", "nfua", "nfua-frames")
    shutil.copytree(os.path.join(dest, "usr", "lib", "nfua", "nfua-frames"), code)
    before = tree(code)
    for n in os.listdir(code):
        os.chmod(os.path.join(code, n), 0o555)
    os.chmod(code, 0o555)
    home = os.path.join(WORK, "user")
    theme_file = os.path.join(WORK, "user-theme")
    with open(theme_file, "w") as f:
        f.write("NFUA-100")
    binp = stub_bin(os.path.join(WORK, "userbin"), theme_file)
    try:
        r = subprocess.run([sys.executable, os.path.join(code, "make_theme.py"), "--set", "title_height", "72"],
                           env=home_env(home, binp), capture_output=True, text=True, timeout=120)
        with open(os.path.join(home, ".config", "nfua", "frames", "settings.json")) as f:
            saved1 = f.read()
        r2 = subprocess.run([sys.executable, os.path.join(code, "make_theme.py"), "--set", "title_height", "80"],
                            env=home_env(home, binp), capture_output=True, text=True, timeout=120)
    finally:
        os.chmod(code, 0o755)
    t.eq(r.returncode, 0, "packaged tool (read-only code folder): nfua-frames --set title_height 72 exits 0",
         (r.stderr or r.stdout)[-300:])
    rc_alt = os.path.join(home, ".local", "share", "themes", "NFUA-100-Alt", "xfwm4", "themerc")
    rc_main = os.path.join(home, ".local", "share", "themes", "NFUA-100", "xfwm4", "themerc")
    t.ok(os.path.isfile(rc_alt) and os.path.isfile(rc_main),
         "dual-slot sync: both NFUA-100-Alt and NFUA-100 exist in ~/.local/share/themes")
    built = os.path.join(home, ".cache", "nfua", "frames", "build", "NFUA", "xfwm4", "themerc")
    t.ok(os.path.isfile(built), "the per-user build went to ~/.cache/nfua/frames/build")
    t.eq(tree(code), before, "nothing was written into the packaged code folder")
    t.ok(not os.path.lexists(os.path.join(home, ".local", "bin", "nfua-frames")),
         "no ~/.local/bin/nfua-frames link next to the package's /usr/bin/nfua-frames")
    t.eq(r2.returncode, 0, "packaged tool: second --set alternates back to NFUA-100",
         (r2.stderr or r2.stdout)[-300:])
    t.ok(open(rc_main).read() == open(rc_alt).read(),
         "dual-slot sync: NFUA-100 and NFUA-100-Alt match after B->A")
    with open(theme_file) as f:
        t.eq(f.read().strip(), "NFUA-100", "the theme in use alternated NFUA-100 -> NFUA-100-Alt -> NFUA-100")
    with open(theme_file + ".log") as f:
        tlog = [ln for ln in f.read().splitlines() if "-s " in ln]
    t.ok(len(tlog) == 2 and "-s NFUA-100-Alt" in tlog[0] and "-s NFUA-100" in tlog[1]
         and all("Default" not in ln for ln in tlog),
         "packaged reload alternates A->B then B->A with one switch each and no Default bounce", tlog)
    try:
        with open(os.path.join(home, ".config", "nfua", "frames", "settings.json")) as f:
            t.ok('"title_height": 72' in saved1 and '"title_height": 80' in f.read(),
                 "the setting is kept in ~/.config/nfua/frames/settings.json")
    except OSError as e:
        t.ok(False, "the setting is kept in ~/.config/nfua/frames/settings.json", e)
    empty_legacy_install(code)


def empty_legacy_install(code):
    """Without legacy-names.txt (ALIAS == ''), build_all + install.sh IFS='|' parsing keeps WROTE intact."""
    nolib = os.path.join(WORK, "nolib")
    pkg = os.path.join(nolib, "nfua_common")
    os.makedirs(os.path.join(pkg, "data"), exist_ok=True)
    for rel in ("__init__.py", "automation.py", "legacy.py", "paths.py", "apps.py", "theme.py",
                os.path.join("data", "automation.txt")):
        src = os.path.join(LIB, "nfua_common", rel)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(pkg, rel))
    home = os.path.join(WORK, "empty-legacy-home")
    theme_file = os.path.join(WORK, "empty-legacy-theme")
    with open(theme_file, "w") as f:
        f.write("NFUA")
    binp = stub_bin(os.path.join(WORK, "empty-legacy-bin"), theme_file)
    env = dict(home_env(home, binp), NFUA_COMMON=nolib, NFUA_FRAMES_SETTINGS=os.path.join(WORK, "absent.json"))
    r_meta = subprocess.run([sys.executable, os.path.join(code, "make_theme.py"), "--build-all",
                             os.path.join(WORK, "empty-legacy-meta-build")],
                            env=env, capture_output=True, text=True, timeout=60)
    lines = [l for l in r_meta.stdout.splitlines() if l.strip()]
    parsed = [l.split("|") for l in lines]
    t.ok(r_meta.returncode == 0 and len(parsed) >= 5 and all(len(p) == 3 and p[1] == "" and p[2].startswith("wrote ") for p in parsed),
         "empty legacy: --build-all emits <theme>||wrote <dir> for every scale", r_meta.stdout)
    r_inst = subprocess.run(["bash", os.path.join(code, "install.sh")],
                            env=env, capture_output=True, text=True, timeout=120)
    wrote_lines = [l for l in r_inst.stdout.splitlines() if l.startswith("wrote ")]
    t.ok(r_inst.returncode == 0 and len(wrote_lines) == len(parsed),
         "empty legacy: install.sh prints every wrote line instead of collapsing empty ALIAS",
         (r_inst.stdout + r_inst.stderr)[-300:])


def user_install(folder, tag):
    home = os.path.join(WORK, "home-" + tag)
    theme_file = os.path.join(WORK, "theme-" + tag)
    with open(theme_file, "w") as f:
        f.write("Default")
    binp = stub_bin(os.path.join(WORK, "bin-" + tag), theme_file)
    env = dict(home_env(home, binp), NFUA_FRAMES_SETTINGS=os.path.join(WORK, "absent.json"))
    outs = []
    for args in ([], ["--copy"]):
        r = subprocess.run(["bash", os.path.join(folder, "install.sh")] + args, env=env, capture_output=True,
                           text=True, timeout=120)
        outs.append((r.returncode, (r.stdout + r.stderr).replace(folder, "<repo>").replace(home, "<home>")))
    files = tree(home, skip=(".local/bin",))
    link = os.path.join(home, ".local", "bin", "nfua-frames")
    target = os.readlink(link) if os.path.islink(link) else None
    with open(theme_file + ".log") as f:
        calls = f.read()
    with open(theme_file) as f:
        theme = f.read()
    return outs, files, target, calls, theme


def user_part():
    try:
        r = subprocess.run(["git", "-C", HERE, "rev-parse", "--verify", BASELINE + "^{commit}"], capture_output=True)
    except OSError:
        r = None
    if r is None or r.returncode != 0:
        print("NOT TESTED the user install against %s (no git history here)" % BASELINE)
        return
    old = os.path.join(WORK, "baseline")
    os.makedirs(old)
    a = subprocess.run(["git", "-C", HERE, "archive", "--format=tar", BASELINE], capture_output=True)
    t.eq(a.returncode, 0, "the baseline %s exported" % BASELINE, a.stderr[-200:])
    with tarfile.open(fileobj=io.BytesIO(a.stdout)) as tf:
        tf.extractall(old, filter="data")
    # each tree builds into its own build/ (the checkout's own place, unchanged): copies, so this tree's
    # build/ is never touched
    new = os.path.join(WORK, "head")
    os.makedirs(new)
    for n in ("make_theme.py", "install.sh"):
        shutil.copy2(os.path.join(HERE, n), os.path.join(new, n))
    o = user_install(old, "old")
    n = user_install(new, "new")
    t.ok(all(rc == 0 for rc, _ in o[0] + n[0]), "both user installs (full, then --copy) exit 0",
         [x[1][-200:] for x in o[0] + n[0] if x[0]])
    t.ok(n[1] == o[1] and len(n[1]) > 200, "user install: the same files in the home (%d) as before the package stage"
         % len(n[1]), sorted(set(n[1]) ^ set(o[1]))[:5] or [k for k in n[1] if n[1][k] != o[1].get(k)][:5])
    t.eq(n[0], o[0], "user install: the same output (install.sh, install.sh --copy)")
    t.ok(n[2] == os.path.join(new, "make_theme.py") and o[2] == os.path.join(old, "make_theme.py"),
         "user install: ~/.local/bin/nfua-frames links to the checkout's make_theme.py, as before", (n[2], o[2]))
    t.eq(n[3].replace(new, "<repo>"), o[3].replace(old, "<repo>"), "user install: the same xfconf calls")
    t.eq((n[4], o[4]), ("NFUA", "NFUA"), "user install: NFUA selected both times")
    t.ok(os.path.isdir(os.path.join(new, "build", "NFUA")), "a checkout still builds into its own build/")


t.section(stage_part, "stage")
t.section(user_part, "user install unchanged")
real = os.path.realpath(WORK)
if os.path.basename(real).startswith("nfua-frames-stage-") and os.path.dirname(real) == os.path.realpath(tempfile.gettempdir()):
    for top, dirs, _f in os.walk(real):
        for d in dirs:
            try:
                os.chmod(os.path.join(top, d), 0o755)
            except OSError:
                pass
    shutil.rmtree(real, ignore_errors=True)
sys.exit(t.finish())
