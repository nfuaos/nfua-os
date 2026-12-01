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
from nfua_common import packaging  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

PKG = "nfua-cad"
APP_DIR = "/usr/lib/nfua/" + PKG
ARCH = "amd64"
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)
MUST = ["/usr/bin/nfua-cad", "/etc/xdg/xdg-nfua/autostart/nfua-cad.desktop", APP_DIR + "/build/libnfuacadx.so",
        APP_DIR + "/assets/slots.json", APP_DIR + "/icons/app/app-cad_48.png", APP_DIR + "/run.py",
        APP_DIR + "/appicon.py", APP_DIR + "/install.py"] + [
    APP_DIR + "/nfua_cad/%s.py" % n for n in ("__init__", "actions", "app", "build", "cadx", "hang", "lib", "listing",
                                              "model", "page", "procs", "wire")]
# every staged file is one of these (prefixes): the code folder, the package's commands and entries
ALLOWED = (APP_DIR + "/", "/usr/bin/nfua-cad", "/etc/xdg/xdg-nfua/autostart/nfua-cad.desktop", "/usr/share/icons/hicolor/")
NOT_SHIPPED = (APP_DIR + "/src/", APP_DIR + "/build.sh", APP_DIR + "/shots/", APP_DIR + "/spike/", APP_DIR + "/docs/",
               APP_DIR + "/build/fakegame", APP_DIR + "/packaging/",
               APP_DIR + "/.git", APP_DIR + "/tests/", APP_DIR + "/README.md", APP_DIR + "/DESIGN.md")
AUTOSTART = {"nfua-cad": {"Exec": "nfua-cad --daemon", "OnlyShowIn": "XFCE;", "NoDisplay": "true",
                          "StartupNotify": "false", "Icon": "nfua-cad"}}
DESKTOP = {}                    # menu entries: {file name: {key: value}} (none: Ctrl+Alt+Del starts it)
WRAPPERS = {"/usr/bin/nfua-cad": APP_DIR + "/run.py"}
HOTKEYS = {"<Primary><Alt>Delete": "nfua-cad --show"}
ICONS = {"nfua-cad": {s: "icons/app/app-cad_%d.png" % s for s in SIZES}}
STATUS = [APP_DIR + "/run.py", "--status"]


def extra(t, run):
    """The X helper is built at package time; the packaged copy (no src/) never tries to rebuild it in
    its read-only folder (before: "src/cadx.c ... No such file" = stale, so --restart / --list refused)."""
    lib = run.dest + APP_DIR + "/build/libnfuacadx.so"
    data = open(lib, "rb").read(4) if os.path.isfile(lib) else b""
    t.ok(data == b"\x7fELF", "build/libnfuacadx.so is a built ELF library")
    t.eq(sorted(p for p in run.staged if p.startswith(APP_DIR + "/build/")), [APP_DIR + "/build/libnfuacadx.so"],
         "build/ holds only the library built here (no test stand-ins, no leftovers of older builds)")
    code = ("import os, sys; sys.path.insert(0, os.getcwd()); from nfua_cad import build; "
            "lib = os.path.getmtime(build.LIB); print(repr(build.stale())); print(build.ensure()[0]); "
            "print(os.path.getmtime(build.LIB) == lib)")
    with tempfile.TemporaryDirectory(prefix="nfua-stage-cad-") as top:
        env = fresh_env(top)
        r = subprocess.run(["/usr/bin/python3", "-B", "-c", code], env=env, cwd=run.dest + APP_DIR, capture_output=True,
                           text=True, timeout=60, stdin=subprocess.DEVNULL)
    lines = r.stdout.split()
    t.eq(lines[:1], ["None"], "the packaged copy's library is current (build.stale() is None without src/)", r.stderr[-300:])
    t.eq(lines[1:3], ["True", "True"], "build.ensure() succeeds and leaves the library as staged (no rebuild)")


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
