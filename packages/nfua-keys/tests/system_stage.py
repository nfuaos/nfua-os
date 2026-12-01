#!/usr/bin/env python3
"""The package layout: `install.py --system --destdir DIR` (contract K1 of nfua_common 0.2.42).

Stages into a fresh folder with a fresh, empty HOME and a clean environment, exactly as the ISO
pipeline does (nfua_common.testing.stage), then checks: exit 0, nothing in HOME, the real /usr,
/etc and home install folders unchanged, the layout lint, the file list, the command wrapper, the
NFUA session's login entry, packaging/package.toml (K2) and its [[hotkey]] rows, and that the
staged code starts from its own folder (`--status` of the staged copy, fresh HOME, no display).
No display, no session bus, no xfconf: nothing here can reach the live desktop.
Prints PASS / FAIL lines and "N passed, M failed".
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
LIB = os.environ.get("NFUA_COMMON") or os.path.join(os.path.dirname(HERE), "nfua-common")
sys.path.insert(0, LIB)
sys.path.insert(1, HERE)
from nfua_common import packaging  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

PKG = "nfua-keys"
APP_DIR = "/usr/lib/nfua/" + PKG
ARCH = "amd64"
MUST = ["/usr/bin/nfua-keys", "/etc/xdg/xdg-nfua/autostart/nfua-keys.desktop", APP_DIR + "/nfua-keys",
        APP_DIR + "/nfua-keys-watch", APP_DIR + "/LICENSE"]
# every staged file is one of these (prefixes): the code folder, the package's commands and entries
ALLOWED = tuple(MUST)
NOT_SHIPPED = (APP_DIR + "/nfua-keys.c", APP_DIR + "/cadmenu.c", APP_DIR + "/install.py", APP_DIR + "/shots/",
               APP_DIR + "/tests/", APP_DIR + "/README.md", APP_DIR + "/.git")
AUTOSTART = {"nfua-keys": {"Exec": APP_DIR + "/nfua-keys-watch", "OnlyShowIn": "XFCE;", "NoDisplay": "true",
                           "Icon": "input-keyboard"}}
DESKTOP = {}                    # menu entries: {file name: {key: value}}
WRAPPERS = {"/usr/bin/nfua-keys": APP_DIR + "/nfua-keys"}
HOTKEYS = {
    "<Primary><Super>t": "nfua-keys --toggle-top",
    "<Shift><Super>c": "nfua-keys --pick-color",
}
ICONS = {}                      # {theme name: {size: carried source file (repo-relative)}}: hicolor copies, byte for byte
STATUS = [APP_DIR + "/nfua-keys", "--status"]
PACKAGED_LIST = "/usr/lib/python3/dist-packages/nfua_common/data/protected.txt"


def extra(t, run):
    """The helper is built here (ELF, executable); the package build bakes in the installed library's
    protected list, which the helper reads when no NFUA_COMMON is set (before: only $NFUA_COMMON and
    the checkout sibling, so a distro install fell back to the short built-in list)."""
    watch = run.dest + APP_DIR + "/nfua-keys-watch"
    head = open(watch, "rb").read(4) if os.path.isfile(watch) else b""
    t.ok(head == b"\x7fELF" and os.access(watch, os.X_OK), "nfua-keys-watch is a built executable")
    import install
    with tempfile.TemporaryDirectory(prefix="nfua-stage-keys-") as top:
        listed = os.path.join(top, "protected.txt")
        with open(listed, "w") as f:
            f.write("# stand-in list\nstandin-listed\n")
        exe = os.path.join(top, "protected_file")
        r = subprocess.run(["cc", "-O2", "-w", '-DNFUA_KEYS_PROTECTED_FILE="%s"' % listed,
                            os.path.join(HERE, "tests", "protected_file.c"), "-o", exe] + list(install.HELPER_LIBS),
                           capture_output=True, text=True, timeout=180)
        t.eq(r.returncode, 0, "the protected-list probe builds with the package define", r.stderr[-300:])
        env = {k: v for k, v in fresh_env(top).items() if k != "NFUA_COMMON"}     # as a distro login has it
        out = {}
        for name in ("standin-listed", "standin-other"):
            p = subprocess.run([exe, name], env=env, capture_output=True, text=True, timeout=30) if r.returncode == 0 else None
            out[name] = (p.stdout.split() if p else [])
        t.eq(out["standin-listed"], ["1", listed], "the package build reads the baked-in list (a name in it is protected)")
        t.eq(out["standin-other"], ["0", listed], "a name not in the baked-in list is not protected")
    t.eq(install.PACKAGED_LIBRARY + "/data/protected.txt", PACKAGED_LIST,
         "the baked-in path is the library package's protected list")


def desktop_keys(path):
    keys, sect = {}, None
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("["):
                sect = line
            elif sect == "[Desktop Entry]" and "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                keys[k] = v
    return keys


def fresh_env(top):
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": os.path.join(top, "home"),
           "XDG_RUNTIME_DIR": os.path.join(top, "run"), "NFUA_COMMON": LIB, "QT_QPA_PLATFORM": "offscreen"}
    for d in (env["HOME"], env["XDG_RUNTIME_DIR"]):
        os.makedirs(d, mode=0o700, exist_ok=True)
    return env


def main():
    t = Checks("system stage " + PKG)
    run = stage.run(os.path.join(HERE, "install.py"))
    try:
        stage.check(t, run, arch=ARCH, must=MUST, autostart=sorted(AUTOSTART))
        staged = set(run.staged)
        t.eq(sorted(p for p in staged if not p.startswith(ALLOWED)), [],
             "every staged file is the package's own (code folder, commands, entries, icons)")
        t.eq(sorted(p for p in staged if p.startswith(NOT_SHIPPED)), [],
             "not shipped: repo-only files (%s)" % ", ".join(os.path.basename(x.rstrip("/")) for x in NOT_SHIPPED))
        entries = [("/etc/xdg/xdg-nfua/autostart/%s.desktop" % n, w) for n, w in AUTOSTART.items()] + \
                  [("/usr/share/applications/%s" % n, w) for n, w in DESKTOP.items()]
        for path, want in entries:
            p = run.dest + path
            got = desktop_keys(p) if os.path.isfile(p) else {}
            for k, v in want.items():
                t.eq(got.get(k), v, "%s: %s=%s" % (os.path.basename(path), k, v))
        for w, target in WRAPPERS.items():
            p = run.dest + w
            text = open(p, encoding="utf-8").read() if os.path.isfile(p) else ""
            t.ok(text.startswith("#!") and target in text and os.access(p, os.X_OK),
                 "%s is an executable wrapper of %s" % (w, target), text[:200])
            t.ok(target in staged, "the wrapper's target %s is staged" % target)
        for name, sizes in ICONS.items():
            for size, src in sizes.items():
                dest = "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (size, size, name)
                p = run.dest + dest
                same = os.path.isfile(p) and open(p, "rb").read() == open(os.path.join(HERE, src), "rb").read()
                t.ok(same, "icon %s is the carried %s byte for byte" % (dest, src))
        extra(t, run)
        # the package description (K2) and its hotkey rows
        rep = packaging.check_repo(HERE)
        t.eq(rep["problems"], [], "packaging/package.toml passes the K2 check")
        data = rep["data"] or {}
        t.eq(data.get("name"), PKG, "package name")
        t.eq(data.get("architecture"), ARCH, "architecture %s (the staged tree has %d ELF files)" % (ARCH, len(run.report(ARCH)["elf"])))
        rows = {h["key"]: h["command"] for h in data.get("hotkey", [])}
        t.eq(rows, HOTKEYS, "[[hotkey]] rows")
        for key, cmd in rows.items():
            t.ok("/usr/bin/" + cmd.split()[0] in staged, "hotkey %s runs a command of this package (%s)" % (key, cmd.split()[0]))
        # the staged code runs from its own folder (fresh HOME, no display, no session bus)
        with tempfile.TemporaryDirectory(prefix="nfua-stage-run-") as top:
            env = fresh_env(top)
            r = subprocess.run(["/usr/bin/python3", "-B", run.dest + STATUS[0]] + STATUS[1:], env=env, cwd=top,
                               capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
            try:
                js = json.loads(r.stdout)
            except ValueError:
                js = None
            t.ok(r.returncode == 0 and isinstance(js, dict), "the staged copy answers --status (JSON) from its own folder",
                 (r.stderr or r.stdout)[-300:])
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
    return t.finish()


if __name__ == "__main__":
    sys.exit(main())
