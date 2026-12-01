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

PKG = "nfua-clipboard"
APP_DIR = "/usr/lib/nfua/" + PKG
ARCH = "amd64"
SPECS = [(s, k) for s in (16, 22, 24, 32, 48, 64, 128, 256) for k in (1, 2)]
MUST = ["/usr/bin/nfua-clipboard", "/etc/xdg/xdg-nfua/autostart/nfua-clipboard.desktop",
        "/usr/share/applications/nfua-clipboard.desktop", APP_DIR + "/assets/slots.json",
        APP_DIR + "/icons/tray-22.png", APP_DIR + "/icons/app/app-clipboard_48.png"] + [
    APP_DIR + "/" + n for n in ("run.py", "wire.py", "clipboard.py", "popup.py", "store.py", "capture.py",
                                "clip_dbus.py", "emojidata.py", "emojipicker.py", "symbolsdata.py", "settings.py",
                                "shotfile.py", "trayicon.py", "xutil.py", "appicon.py", "bargeo.py", "install.py")]
# every staged file is one of these (prefixes): the code folder, the package's commands and entries
ALLOWED = (APP_DIR + "/", "/usr/bin/nfua-clipboard", "/etc/xdg/xdg-nfua/autostart/nfua-clipboard.desktop",
           "/usr/share/applications/nfua-clipboard.desktop", "/usr/share/icons/hicolor/")
NOT_SHIPPED = (APP_DIR + "/tools/", APP_DIR + "/client.c", APP_DIR + "/build-client.sh", APP_DIR + "/packaging/",
               APP_DIR + "/.git", APP_DIR + "/tests/", APP_DIR + "/README.md")
AUTOSTART = {"nfua-clipboard": {"Exec": "/usr/bin/python3 %s/run.py --daemon" % APP_DIR, "OnlyShowIn": "XFCE;",
                                "NoDisplay": "true", "StartupNotify": "false", "Icon": "nfua-clipboard"}}
DESKTOP = {"nfua-clipboard.desktop": {"Exec": "nfua-clipboard", "Icon": "nfua-clipboard", "NoDisplay": "true",
                                      "StartupWMClass": "nfua-clipboard", "Name": "Clipboard History"}}
WRAPPERS = {}                   # the command is the compiled client (checked below)
HOTKEYS = {"<Super>v": "nfua-clipboard", "<Super>period": "nfua-clipboard --emoji",
           "<Super>semicolon": "nfua-clipboard --emoji"}
ICONS = {}                      # {theme name: {size: carried source file (repo-relative)}}: hicolor copies, byte for byte
STATUS = [APP_DIR + "/run.py", "--status"]


def extra(t, run):
    """The C client: built here with the INSTALLED run.py baked in (not this repo's), and it hands
    run.py's own words over (--status through the staged client, its run.py given at run time)."""
    client = run.dest + "/usr/bin/nfua-clipboard"
    data = open(client, "rb").read() if os.path.isfile(client) else b""
    t.ok(data[:4] == b"\x7fELF" and os.access(client, os.X_OK), "the client is an executable ELF file")
    t.ok((APP_DIR + "/run.py").encode() in data, "the client has the installed %s/run.py baked in" % APP_DIR)
    t.ok(HERE.encode() not in data, "the client names no path of the source tree")
    with tempfile.TemporaryDirectory(prefix="nfua-stage-client-") as top:
        env = dict(fresh_env(top), NFUA_CLIPBOARD_RUN=run.dest + APP_DIR + "/run.py")
        r = subprocess.run([client, "--status"], env=env, cwd=top, capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL)
        try:
            ok = isinstance(json.loads(r.stdout), dict)
        except ValueError:
            ok = False
        t.ok(r.returncode == 0 and ok, "the staged client hands --status to run.py (JSON)", (r.stderr or r.stdout)[-300:])
    import appicon
    have = appicon.files()
    for size, k in SPECS:
        folder = "%dx%d%s" % (size, size, "@%d" % k if k > 1 else "")
        p = run.dest + "/usr/share/icons/hicolor/%s/apps/nfua-clipboard.png" % folder
        same = os.path.isfile(p) and open(p, "rb").read() == open(have[size * k], "rb").read()
        t.ok(same, "icon hicolor/%s is the carried %d px picture byte for byte" % (folder, size * k))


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
