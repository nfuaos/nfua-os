#!/usr/bin/python3
"""The package's staged install (NFUA OS M3 wave 2, contract K1): `install.py --system --destdir DIR` into a fresh
folder with a fresh HOME (nfua_common.testing.stage): the layout lint (desktop-file-validate included), the wrapper,
the menu entry, the 11 icon sizes (the user's pictures, byte for byte), no autostart and no hotkey, no repo-only
part (not the repo's own nfua-keybinder link either); the remap sign-in entry the STAGED code writes runs the
packaged command; the user install's menu entry keys are the ones it always wrote."""
import os
import subprocess
import sys

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
from nfua_keybinder import lib  # noqa: E402,F401  (the library)
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-keybinder"
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256)
PICTURE = os.path.join(ROOT, "icons", "app", "png-full", "cp-keyboard_%d.png")
t = Checks("system stage")


def icon(z):
    return "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP)


runs = [stage.run(os.path.join(ROOT, "install.py")) for _ in range(2)]
run = runs[0]
must = ["/usr/bin/" + APP, "/usr/share/applications/%s.desktop" % APP, LIB + "/run.py",
        LIB + "/nfua_keybinder/cli.py", LIB + "/nfua_keybinder/store.py", LIB + "/data/actions.json",
        LIB + "/assets/slots.json"]
must += [icon(z) for z in SIZES]
stage.check(t, run, arch="all", must=must)
staged = set(run.staged)


def text(r, p, mode="r"):
    with open(r.dest + p, mode) as f:
        return f.read()


if run.rc == 0:
    t.eq(text(run, "/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB,
         "the wrapper runs the installed run.py")
    m = dict(line.split("=", 1) for line in text(run, "/usr/share/applications/%s.desktop" % APP).splitlines()
             if "=" in line)
    t.eq((m.get("Exec"), m.get("Icon"), m.get("StartupWMClass"), m.get("Categories")),
         (APP, APP, APP, "Settings;DesktopSettings;"), "menu entry", m)
    for z in SIZES:
        with open(PICTURE % z, "rb") as f:
            t.ok(text(run, icon(z), "rb") == f.read(), "the %d px icon is the user's picture, byte for byte" % z)
    if runs[1].rc == 0:
        t.eq(sorted(run.files), sorted(runs[1].files), "two builds stage the same files")
    t.eq([p for p in staged if "/autostart/" in p], [], "no autostart entry (the remap entry is written per user)")
    t.ok(LIB + "/" + APP not in staged, "the repo's own nfua-keybinder link is not staged (the command is /usr/bin's)")
    repo_only = [p for p in staged if p.startswith(LIB + "/") and p[len(LIB) + 1:].split("/")[0] in
                 ("shots", "tests", "packaging", "install.py", ".git", "README.md")]
    t.eq(repo_only, [], "no repo-only part is staged (tests, the installer, docs)")
    st = os.stat(run.dest + LIB + "/run.py")
    t.ok(bool(st.st_mode & 0o111) and text(run, LIB + "/run.py").startswith("#!"),
         "the staged run.py is executable and has its #! line")
    # the remap sign-in entry as the STAGED code writes it: the command on PATH (on the distro /usr/bin)
    code = ("import sys; sys.path.insert(0, %r); from nfua_keybinder import store; print(store.autostart_text())"
            % (run.dest + LIB))
    env = {"PATH": run.dest + "/usr/bin:/usr/bin:/bin", "HOME": run.home, "LANG": "C.UTF-8",
           "NFUA_COMMON": os.environ.get("NFUA_COMMON", "")}
    r = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, env=env, timeout=60)
    t.eq(r.returncode, 0, "the staged code writes the remap entry text", r.stderr[-300:])
    exe = [ln[5:] for ln in r.stdout.splitlines() if ln.startswith("Exec=")]
    t.eq(exe, ["%s/usr/bin/%s --apply-remaps --after-login" % (run.dest, APP)],
         "the remap entry runs the packaged command found on PATH (never a home or checkout path)", r.stdout)
for r in runs:
    r.cleanup()

import install  # noqa: E402
cmd = "/home/u/.local/bin/" + APP
t.eq(install.menu_keys(cmd), dict(
    Name="Key Binder", GenericName="Keyboard bindings",
    Comment="See every key binding on a drawn keyboard and rebind any key",
    Exec=cmd, Icon=APP, Terminal=False, Categories="Settings;DesktopSettings;",
    Keywords="keyboard;shortcuts;hotkeys;keys;bindings;remap;", StartupWMClass=APP),
    "the user install's menu entry keys are unchanged")
sys.exit(t.finish())
