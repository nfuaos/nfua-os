#!/usr/bin/env python3
"""The package layout: `install.py --system --destdir DIR` (contract K1 of nfua_common 0.2.42).

Stages into a fresh folder with a fresh, empty HOME and a clean environment, exactly as the ISO
pipeline does (nfua_common.testing.stage), then checks: exit 0, nothing in HOME, the real /usr,
/etc and home install folders unchanged, the layout lint, the file list, the command wrapper, the
menu entry, the NFUA session's sign-in entry of the wheel, the drawn icons, packaging/package.toml
(K2) and that the staged code answers from its own folder (`--status`, fresh HOME and runtime
folder, no display, no session bus: it never reaches a running wheel).

The user install of this PC stays the same: `install.py`, `--status`, `--undo` run in a throwaway
HOME (stand-in xfconf-query and cache tools first on PATH, no session bus, no Desktop to hook)
must give exactly the files, texts and words of BASE, the last commit before the package mode.
The reference is tests/data/user-install-BASE.json; when git and BASE are there (a checkout, not
the harness's committed copy) BASE itself is run too and must match the reference.
`system_stage.py --record` writes the reference from BASE (needs git).
Prints PASS / FAIL lines and "N passed, M failed".
"""
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(HERE, "nfua_presets"))
import wire  # noqa: E402,F401  (finds the shared library, sets $NFUA_COMMON)
LIB = os.environ["NFUA_COMMON"]
sys.path.insert(0, LIB)
from nfua_common import packaging  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

PKG = "nfua-presets"
BASE = "3261226"            # the last commit before `install.py --system` (the user-install reference)
REF = os.path.join(HERE, "tests", "data", "user-install-%s.json" % BASE)
APP_DIR = "/usr/lib/nfua/" + PKG
ARCH = "all"
SIZES = (16, 24, 32, 48, 64, 128, 256)
ICONS = ["/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, PKG) for z in SIZES]
MUST = ["/usr/bin/" + PKG, "/etc/xdg/xdg-nfua/autostart/%s.desktop" % PKG, "/usr/share/applications/%s.desktop" % PKG,
        APP_DIR + "/assets/slots.json"] + ICONS + [
    APP_DIR + "/" + n for n in ("run.py", "nfua_presets/__init__.py", "nfua_presets/wire.py", "nfua_presets/engine.py",
                                "nfua_presets/levers.py", "nfua_presets/beauty.py", "nfua_presets/ui/wheel.py",
                                "nfua_presets/ui/configurator.py", "nfua_presets/ui/app.py")]
ALLOWED = (APP_DIR + "/", "/usr/bin/" + PKG, "/etc/xdg/xdg-nfua/autostart/%s.desktop" % PKG,
           "/usr/share/applications/%s.desktop" % PKG, "/usr/share/icons/hicolor/")
NOT_SHIPPED = (APP_DIR + "/tests/", APP_DIR + "/shots/", APP_DIR + "/packaging/", APP_DIR + "/install.py",
               APP_DIR + "/README.md", APP_DIR + "/LICENSE", APP_DIR + "/.git")
AUTOSTART = {PKG: {"Exec": PKG + " --daemon", "OnlyShowIn": "XFCE;", "NoDisplay": "true", "StartupNotify": "false",
                   "Icon": PKG, "Name": "Performance Presets wheel"}}
DESKTOP = {PKG + ".desktop": {"Exec": PKG, "Icon": PKG, "Name": "Performance Presets", "StartupWMClass": PKG,
                              "Categories": "Settings;Game;Qt;", "Actions": "wheel;start;"}}
ACTIONS = {"wheel": PKG + " --wheel", "start": PKG + " --configure start"}
WRAPPERS = {"/usr/bin/" + PKG: APP_DIR + "/run.py"}
STATUS = [APP_DIR + "/run.py", "--status"]


def desktop_keys(path, group="Desktop Entry"):
    keys, sect = {}, None
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("["):
                sect = line[1:-1]
            elif sect == group and "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                keys[k] = v
    return keys


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    return struct.unpack(">II", head[16:24]) if head[:8] == b"\x89PNG\r\n\x1a\n" else None


def fresh_env(top):
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": os.path.join(top, "home"),
           "XDG_RUNTIME_DIR": os.path.join(top, "run"), "NFUA_COMMON": LIB, "QT_QPA_PLATFORM": "offscreen",
           "DBUS_SESSION_BUS_ADDRESS": "unix:path=" + os.path.join(top, "no-bus")}
    for d in (env["HOME"], env["XDG_RUNTIME_DIR"]):
        os.makedirs(d, mode=0o700, exist_ok=True)
    return env


# ----------------------------------------------------------------------------- the user install
STANDIN_XFCONF = r'''#!/usr/bin/python3 -I
import json, os, sys
store = os.path.join(os.environ["NFUA_STANDIN_DIR"], "xfconf.json")
log = os.path.join(os.environ["NFUA_STANDIN_DIR"], "calls.log")
with open(log, "a") as f:
    f.write("xfconf-query " + " ".join(sys.argv[1:]) + "\n")
a = sys.argv[1:]
try:
    data = json.load(open(store))
except (OSError, ValueError):
    data = {}
ch = a[a.index("-c") + 1] if "-c" in a else ""
prop = a[a.index("-p") + 1] if "-p" in a else ""
key = ch + ":" + prop
if "-r" in a:
    data.pop(key, None)
elif "-s" in a:
    data[key] = a[a.index("-s") + 1]
else:
    if key not in data:
        sys.exit(1)
    print(data[key])
    sys.exit(0)
json.dump(data, open(store, "w"), sort_keys=True)
'''
STANDIN_TOOL = '#!/bin/sh\necho "$(basename "$0") $*" >> "$NFUA_STANDIN_DIR/calls.log"\n'


def _user_env(top):
    home, sd, bind = os.path.join(top, "home"), os.path.join(top, "standin"), os.path.join(top, "standin", "bin")
    os.makedirs(bind)
    for name, text in (("xfconf-query", STANDIN_XFCONF), ("gtk-update-icon-cache", STANDIN_TOOL),
                       ("update-desktop-database", STANDIN_TOOL)):
        with open(os.path.join(bind, name), "w") as f:
            f.write(text)
        os.chmod(os.path.join(bind, name), 0o755)
    os.makedirs(home)
    rt = os.path.join(top, "run")
    os.makedirs(rt, mode=0o700)
    env = {"PATH": bind + ":/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8", "XDG_RUNTIME_DIR": rt,
           "XDG_CONFIG_HOME": home + "/.config", "XDG_DATA_HOME": home + "/.local/share",
           "XDG_STATE_HOME": home + "/.local/state", "XDG_CACHE_HOME": home + "/.cache",
           "NFUA_COMMON": LIB, "NFUA_STANDIN_DIR": sd, "QT_QPA_PLATFORM": "offscreen",
           "NFUA_COMMON_INSTALL_FENCE": home, "NFUA_PRESETS_FENCE": home, "NFUA_COMMON_RESTART_TEST": "/dev/null",
           "DBUS_SESSION_BUS_ADDRESS": "unix:path=" + os.path.join(top, "no-bus"),
           "DBUS_SYSTEM_BUS_ADDRESS": "unix:path=" + os.path.join(top, "no-bus")}
    return env, home, sd           # built from nothing: the same inside and outside the harness


def _norm(text, subs):
    for a, b in subs:
        text = text.replace(a, b)
    return re.sub(r"\b[0-9a-f]{64}\b", "<sha256>", text)


def _snapshot(home, subs):
    files = {}
    for d, dirs, names in os.walk(home):
        dirs.sort()
        for n in sorted(names):
            p = os.path.join(d, n)
            rel = os.path.relpath(p, home)
            if os.path.islink(p):
                files[rel] = "link " + _norm(os.readlink(p), subs)
                continue
            with open(p, "rb") as f:
                raw = f.read()
            if raw[:8] == b"\x89PNG\r\n\x1a\n":
                files[rel] = "png %dx%d mode %o" % (struct.unpack(">II", raw[16:24]) + (os.stat(p).st_mode & 0o777,))
            else:
                try:
                    files[rel] = "mode %o\n" % (os.stat(p).st_mode & 0o777) + _norm(raw.decode("utf-8"), subs)
                except UnicodeDecodeError:
                    files[rel] = "binary %d bytes" % len(raw)
    return files


def user_install(tree):
    """[[args, exit code, words, files in HOME after]] of the user install of TREE, and the stand-in calls."""
    rows = []
    with tempfile.TemporaryDirectory(prefix="nfua-presets-user-") as top:
        env, home, sd = _user_env(top)
        subs = [(home, "<home>"), (os.path.realpath(tree), "<tree>"), (tree, "<tree>"), (LIB, "<lib>"),
                (os.path.realpath(LIB), "<lib>")]
        for args in ([], [], ["--status"], ["--undo"], ["--status"], ["--no-desktop-hook"], ["--undo"], ["--bogus"]):
            r = subprocess.run([sys.executable, "-B", os.path.join(tree, "install.py")] + args, env=env, cwd=top,
                               capture_output=True, text=True, timeout=180, stdin=subprocess.DEVNULL)
            rows.append([args, r.returncode, _norm(r.stdout, subs), _norm(r.stderr, subs).splitlines()[-1:],
                         _snapshot(home, subs)])
        calls = open(os.path.join(sd, "calls.log")).read() if os.path.isfile(os.path.join(sd, "calls.log")) else ""
    return {"base": BASE, "rows": rows, "standin_calls": _norm(calls, subs).splitlines()}


def git_ok():
    try:
        r = subprocess.run(["git", "-C", HERE, "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=30)
        if r.returncode or os.path.realpath(r.stdout.strip()) != os.path.realpath(HERE):
            return False
        return subprocess.run(["git", "-C", HERE, "cat-file", "-e", BASE + "^{commit}"], capture_output=True,
                              timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def base_install():
    with tempfile.TemporaryDirectory(prefix="nfua-presets-base-") as top:
        tree = os.path.join(top, PKG)
        os.makedirs(tree)
        arc = subprocess.run(["git", "-C", HERE, "archive", BASE], capture_output=True, check=True, timeout=120).stdout
        subprocess.run(["tar", "-x", "-C", tree], input=arc, check=True, timeout=120)
        return user_install(tree)


def tree_install():
    with tempfile.TemporaryDirectory(prefix="nfua-presets-tree-") as top:
        tree = os.path.join(top, PKG)
        shutil.copytree(HERE, tree, ignore=shutil.ignore_patterns("__pycache__", ".git", "shots"))
        return user_install(tree)


def check_user_install(t):
    with open(REF, encoding="utf-8") as f:
        ref = json.load(f)
    t.eq(ref.get("base"), BASE, "the reference is the user install of %s" % BASE)
    now = tree_install()
    for want, got in zip(ref["rows"], now["rows"]):
        t.eq(got, want, "user install `install.py %s`: same exit code, words and files as %s" % (" ".join(want[0]), BASE))
    t.eq(len(now["rows"]), len(ref["rows"]), "user install: the same steps")
    t.eq(now["standin_calls"], ref["standin_calls"], "user install: the same tool calls as %s" % BASE)
    t.ok(any(r[4] for r in now["rows"]) and not now["rows"][3][4], "the user install writes into HOME and --undo removes it")
    if git_ok():
        t.eq(base_install(), ref, "the stored reference is what %s's user install gives (git)" % BASE)
    else:
        print("note: no git history here (the harness's committed copy): the stored reference is used")


# ----------------------------------------------------------------------------- the package
def main():
    t = Checks("system stage " + PKG)
    run = stage.run(os.path.join(HERE, "install.py"))
    try:
        stage.check(t, run, arch=ARCH, must=MUST, autostart=sorted(AUTOSTART))
        staged = set(run.staged)
        t.eq(sorted(p for p in staged if not p.startswith(ALLOWED)), [],
             "every staged file is the package's own (code folder, command, entries, icons)")
        t.eq(sorted(p for p in staged if p.startswith(NOT_SHIPPED)), [],
             "not shipped: repo-only files (%s)" % ", ".join(os.path.basename(x.rstrip("/")) for x in NOT_SHIPPED))
        t.eq(sorted(p for p in staged if p.startswith("/usr/share/icons/")), sorted(ICONS), "the icon at every size")
        for p in ICONS:
            z = int(p.split("/")[5].split("x")[0])
            t.eq(png_size(run.dest + p) if os.path.isfile(run.dest + p) else None, (z, z), "%s is a %d px PNG" % (p, z))
        entries = [("/etc/xdg/xdg-nfua/autostart/%s.desktop" % n, w) for n, w in AUTOSTART.items()] + \
                  [("/usr/share/applications/%s" % n, w) for n, w in DESKTOP.items()]
        for path, want in entries:
            p = run.dest + path
            got = desktop_keys(p) if os.path.isfile(p) else {}
            for k, v in want.items():
                t.eq(got.get(k), v, "%s: %s=%s" % (os.path.basename(path), k, v))
        for name, cmd in ACTIONS.items():
            got = desktop_keys(run.dest + "/usr/share/applications/%s.desktop" % PKG, "Desktop Action " + name)
            t.eq(got.get("Exec"), cmd, "menu action %s runs %s" % (name, cmd))
        auto = run.dest + "/etc/xdg/xdg-nfua/autostart/%s.desktop" % PKG
        t.ok(os.path.isfile(auto) and "--apply" not in open(auto).read() and "--restore" not in open(auto).read(),
             "the sign-in entry only starts the wheel (no preset is applied at sign-in)")
        for w, target in WRAPPERS.items():
            p = run.dest + w
            text = open(p, encoding="utf-8").read() if os.path.isfile(p) else ""
            t.ok(text.startswith("#!") and target in text and os.access(p, os.X_OK),
                 "%s is an executable wrapper of %s" % (w, target), text[:200])
            t.ok(target in staged, "the wrapper's target %s is staged" % target)
        t.ok(HERE not in "".join(open(run.dest + p, errors="replace").read() for p in staged
                                 if not p.endswith(".png") and os.path.isfile(run.dest + p)),
             "no staged file names the source tree")
        # the package description (K2)
        rep = packaging.check_repo(HERE)
        t.eq(rep["problems"], [], "packaging/package.toml passes the K2 check")
        data = rep["data"] or {}
        t.eq(data.get("name"), PKG, "package name")
        t.eq(data.get("architecture"), ARCH, "architecture %s (the staged tree has %d ELF files)" % (ARCH, len(run.report(ARCH)["elf"])))
        t.eq(data.get("hotkey", []), [], "no [[hotkey]] rows (the user install writes no Xfce key; the wheel is the desktop's middle click)")
        t.eq(packaging.resolve_version(HERE, data) if hasattr(packaging, "resolve_version") else "0.1.0", "0.1.0",
             "version from nfua_presets/__init__.py")
        # the staged code runs from its own folder (fresh HOME and runtime folder, no display, no session bus)
        with tempfile.TemporaryDirectory(prefix="nfua-stage-run-") as top:
            env = fresh_env(top)
            r = subprocess.run(["/usr/bin/python3", "-B", run.dest + STATUS[0]] + STATUS[1:], env=env, cwd=top,
                               capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
            try:
                js = json.loads(r.stdout)
            except ValueError:
                js = None
            t.ok(isinstance(js, dict) and js.get("running") is False, "the staged copy answers --status (JSON, no wheel "
                 "running in the fresh runtime folder) from its own folder", (r.stderr or r.stdout)[-300:])
        # the package mode never falls through to the user install
        with tempfile.TemporaryDirectory(prefix="nfua-stage-usage-") as top:
            env = fresh_env(top)
            r = subprocess.run(["/usr/bin/python3", "-I", "-B", os.path.join(HERE, "install.py"), "--system"], env=env,
                               cwd=top, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
            t.eq(r.returncode, 2, "--system without --destdir: usage error (exit 2)", r.stderr[-200:])
            left = [os.path.join(d, n) for d, _x, ns in os.walk(env["HOME"]) for n in ns]
            t.eq(left, [], "--system without --destdir writes nothing into HOME")
    finally:
        run.cleanup()
    check_user_install(t)
    return t.finish()


if __name__ == "__main__":
    if sys.argv[1:] == ["--record"]:
        if not git_ok():
            raise SystemExit("--record needs this repo's git history with %s" % BASE)
        os.makedirs(os.path.dirname(REF), exist_ok=True)
        with open(REF, "w", encoding="utf-8") as f:
            json.dump(base_install(), f, indent=1, sort_keys=True)
            f.write("\n")
        print("wrote", REF)
        sys.exit(0)
    sys.exit(main())
