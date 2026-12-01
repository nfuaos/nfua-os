#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 2, contract K1 / K2 of nfua_common 0.2.42):

- `install.py --system --destdir DIR` into a fresh folder with a fresh HOME and a clean environment
  (nfua_common.testing.stage, exactly as the ISO pipeline runs it): exit 0, nothing in HOME, the
  real /usr, /etc and home install folders unchanged, the layout lint; the file list (only the
  package's own files, no repo-only part such as the design spike), the wrapper, the menu entry, the
  icons (the carried PNGs byte for byte, the same files the user install puts there);
  packaging/package.toml (K2) with nothing essential in Depends / Recommends; the staged copy answers
  --status from its own folder and finds a hosted app as a package next to it (/usr/lib/nfua/<app>);
  --system without --destdir is a usage error;
- the user install is unchanged: install / --status / a second install / --undo in a throwaway
  HOME print and leave exactly what BASE (the last commit before the package mode) did. BASE's
  reference is stored in tests/data (the harness runs an export without git history); where git
  has BASE it is run again and must equal the stored file.

`python3 tests/system_stage_test.py --write-reference` writes the reference from git (by hand,
offscreen, never on a screen). Prints PASS / FAIL lines and "N passed, M failed"."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import wire  # noqa: E402,F401  (the library)
sys.path.insert(0, HERE)
import userinstall  # noqa: E402
from nfua_common import packaging  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

PKG = "nfua-compmgmt"
APP_DIR = "/usr/lib/nfua/" + PKG
BASE = "ce495f8"                 # the last commit before the package mode
REF = os.path.join(HERE, "data", "user-install-%s.json" % BASE)
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)
MUST = ["/usr/bin/" + PKG, "/usr/share/applications/%s.desktop" % PKG, APP_DIR + "/assets/slots.json",
        APP_DIR + "/icons/app/SOURCE.txt"] + [APP_DIR + "/%s.py" % n for n in (
            "run", "wire", "app", "appicon", "icons", "look", "pages", "shares", "snapin", "snapins", "users", "xfocus")]
ALLOWED = (APP_DIR + "/", "/usr/bin/" + PKG, "/usr/share/applications/%s.desktop" % PKG, "/usr/share/icons/hicolor/")
NOT_SHIPPED = (APP_DIR + "/packaging/", APP_DIR + "/.git", APP_DIR + "/tests/", APP_DIR + "/shots/",
               APP_DIR + "/spike/", APP_DIR + "/README.md", APP_DIR + "/DESIGN.md", APP_DIR + "/HANDOVER.md",
               APP_DIR + "/install.py", APP_DIR + "/LICENSE", APP_DIR + "/.gitignore")
DESKTOP = {"Exec": PKG, "Icon": PKG, "Name": "Computer Management", "Categories": "System;Settings;",
           "StartupWMClass": PKG, "StartupNotify": "false", "Terminal": "false"}
DEPENDS = {"python3", "python3-nfua-common", "python3-pyqt6", "python3-gi", "gir1.2-glib-2.0", "libx11-6"}
HOSTED = ("nfua-devmgr", "nfua-diskmgmt", "nfua-services", "nfua-tasksched", "nfua-eventviewer", "nfua-accounts",
          "nfua-sharing")
# essential packages (always installed; lintian: depends-on-essential-package-without-using-version)
ESSENTIAL = {"base-files", "base-passwd", "bash", "bsdutils", "coreutils", "dash", "debianutils", "diffutils",
             "dpkg", "findutils", "grep", "gzip", "hostname", "init-system-helpers", "libc-bin", "login",
             "ncurses-bin", "perl-base", "sed", "sysvinit-utils", "tar", "util-linux"}


def desktop_keys(path, section="[Desktop Entry]"):
    keys, sect = {}, None
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("["):
                sect = line
            elif sect == section and "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                keys[k] = v
    return keys


def fresh_env(top):
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": os.path.join(top, "home"),
           "XDG_RUNTIME_DIR": os.path.join(top, "run"), "NFUA_COMMON": os.environ.get("NFUA_COMMON", ""),
           "QT_QPA_PLATFORM": "offscreen", "DBUS_SESSION_BUS_ADDRESS": "unix:path=" + os.path.join(top, "no-bus"),
           "DBUS_SYSTEM_BUS_ADDRESS": "unix:path=" + os.path.join(top, "no-bus")}
    for d in (env["HOME"], env["XDG_RUNTIME_DIR"]):
        os.makedirs(d, mode=0o700, exist_ok=True)
    return env


def scratch_base():
    cache = os.environ.get("XDG_CACHE_HOME")
    return cache if cache and os.path.isdir(cache) else None


def names(rel):
    return [x.split("|")[0].split("(")[0].split("[")[0].strip() for x in rel]


def staged_checks(t, user_icons):
    run = stage.run(os.path.join(ROOT, "install.py"))
    try:
        stage.check(t, run, arch="all", must=MUST)
        staged = set(run.staged)
        t.eq(sorted(p for p in staged if not p.startswith(ALLOWED)), [],
             "every staged file is the package's own (code folder, command, menu entry, icons)")
        t.eq(sorted(p for p in staged if p.startswith(NOT_SHIPPED)), [], "no repo-only part is shipped")
        t.eq(sorted(p for p in staged if p.startswith("/etc/")), [], "nothing under /etc (on demand: no login entry)")
        p = run.dest + "/usr/share/applications/%s.desktop" % PKG
        got = desktop_keys(p) if os.path.isfile(p) else {}
        t.eq({k: got.get(k) for k in DESKTOP}, DESKTOP, "the menu entry runs the packaged command")
        w = run.dest + "/usr/bin/" + PKG
        text = open(w, encoding="utf-8").read() if os.path.isfile(w) else ""
        t.eq(text, '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % APP_DIR, "the wrapper runs the packaged run.py")
        t.ok(os.access(w, os.X_OK), "the wrapper is executable")
        import hashlib
        pkg = {}
        for s in SIZES:
            f = run.dest + "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (s, s, PKG)
            pkg[s] = ("644 " + hashlib.sha256(open(f, "rb").read()).hexdigest()[:16]) if os.path.isfile(f) else None
        t.eq(pkg, user_icons, "every hicolor size is the user install's picture byte for byte (the carried PNGs)")
        import appicon
        have = appicon.files()
        bad = [s for s in SIZES if pkg[s] is None or open(have[s], "rb").read() != open(
            run.dest + "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (s, s, PKG), "rb").read()]
        t.eq(bad, [], "... and those are the carried icons/app pictures")
        execs = sorted(p for p in staged if os.access(run.dest + p, os.X_OK))
        no_bang = [p for p in execs if open(run.dest + p, "rb").read(2) != b"#!"]
        t.eq(no_bang, [], "every executable staged file starts with #! (lintian)")
        rep = packaging.check_repo(ROOT)
        t.eq(rep["problems"], [], "packaging/package.toml passes the K2 check")
        data = rep["data"] or {}
        t.eq((data.get("name"), data.get("architecture")), (PKG, "all"), "package name and architecture")
        t.ok(DEPENDS <= set(names(data.get("depends", []))), "Depends: %s" % ", ".join(sorted(DEPENDS)),
             data.get("depends"))
        ess = sorted(set(names(data.get("depends", []) + data.get("recommends", []))) & ESSENTIAL)
        t.eq(ess, [], "no essential package in Depends / Recommends")
        t.ok(set(HOSTED) <= set(names(data.get("recommends", []))), "Recommends the hosted apps (each optional)",
             data.get("recommends"))
        t.eq(data.get("hotkey", []), [], "no hotkey row (the user installer writes none)")
        with tempfile.TemporaryDirectory(prefix="nfua-stage-run-", dir=scratch_base()) as top:
            env = fresh_env(top)
            r = subprocess.run(["/usr/bin/python3", "-B", run.dest + APP_DIR + "/run.py", "--status"], env=env, cwd=top,
                               capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
            try:
                js = json.loads(r.stdout)
            except ValueError:
                js = None
            t.ok(r.returncode == 0 and isinstance(js, dict) and js.get("running") is False,
                 "the staged copy answers --status (JSON) from its own folder", (r.stderr or r.stdout)[-300:])
            left = [os.path.join(d, n) for d, _x, ns in os.walk(env["HOME"]) for n in ns]
            t.eq(left, [], "--status of the staged copy writes nothing into HOME")
            # a hosted app installed as a package sits next to it: found there (a stand-in run.py, no hook)
            os.makedirs(run.dest + "/usr/lib/nfua/nfua-devmgr")
            with open(run.dest + "/usr/lib/nfua/nfua-devmgr/run.py", "w") as f:
                f.write("# stand-in\n")
            r = subprocess.run(["/usr/bin/python3", "-B", run.dest + APP_DIR + "/run.py", "--list", "--json"], env=env,
                               cwd=top, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
            try:
                nodes = {n["id"]: n for n in json.loads(r.stdout)["nodes"]}
            except (ValueError, KeyError, TypeError):
                nodes = {}
            dm, ds = nodes.get("devmgmt", {}), nodes.get("diskmgmt", {})
            t.eq((dm.get("state"), dm.get("folder")), ("window", run.dest + "/usr/lib/nfua/nfua-devmgr"),
                 "a hosted app's package next to it is found (/usr/lib/nfua/nfua-devmgr)", r.stdout[-400:] + r.stderr[-300:])
            t.eq(ds.get("state"), "missing", "a hosted app that is not installed is shown as missing")
        with tempfile.TemporaryDirectory(prefix="nfua-stage-usage-", dir=scratch_base()) as top:
            env = fresh_env(top)
            r = subprocess.run(["/usr/bin/python3", "-I", "-B", os.path.join(ROOT, "install.py"), "--system"], env=env,
                               cwd=top, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
            t.eq(r.returncode, 2, "--system without --destdir: usage error (exit 2)", r.stderr[-200:])
            left = [os.path.join(d, n) for d, _x, ns in os.walk(env["HOME"]) for n in ns]
            t.eq(left, [], "--system without --destdir writes nothing into HOME")
    finally:
        run.cleanup()


def user_install_checks(t):
    with open(REF) as f:
        ref = json.load(f)
    with tempfile.TemporaryDirectory(prefix="nfua-userinstall-", dir=scratch_base()) as s:
        if userinstall.base_available(ROOT, BASE):
            t.eq(userinstall.collect(ROOT, BASE, s), ref, "the stored reference is what %s does (run again from git)" % BASE)
        else:
            print("INFO no git history here (the harness's export): the stored reference of %s is used" % BASE)
        now = userinstall.collect(ROOT, None, s)
    userinstall.compare(t, ref, now, BASE)
    home = now["files"][1]["home"]          # after the first install
    return {s: home.get(".local/share/icons/hicolor/%dx%d/apps/%s.png" % (s, s, PKG)) for s in SIZES}


def main():
    if sys.argv[1:] == ["--write-reference"]:
        os.makedirs(os.path.dirname(REF), exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="nfua-userinstall-") as s:
            ref = userinstall.collect(ROOT, BASE, s)
        with open(REF, "w") as f:
            json.dump(ref, f, indent=1, sort_keys=True)
            f.write("\n")
        print("wrote", REF)
        return 0
    t = Checks("system stage " + PKG)
    icons = user_install_checks(t)
    staged_checks(t, icons)
    return t.finish()


if __name__ == "__main__":
    sys.exit(main())
