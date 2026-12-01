#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 2, contract K1): `install.py --system --destdir DIR` into a fresh
folder with a fresh HOME (nfua_common.testing.stage): the layout lint (desktop-file-validate included), the wrapper,
the menu entry with the keys install.sh writes (install.sh run in a throwaway HOME), the icons byte for byte from
icons/app, the login check as the NFUA session's autostart entry, no repo-only part; install.py without --system
changes nothing (the user install is install.sh, the same file as before the package layout)."""
import hashlib
import os
import pwd
import shutil
import subprocess
import sys
import tempfile

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
import wire  # noqa: E402,F401  (the library)
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-startup"
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 24, 32, 48, 64, 96, 128, 192, 256)
# install.sh as it was before the package layout (base 95d3409): the user install is untouched
INSTALL_SH_SHA256 = "73c11b286fad90cfcec1a028b16df606ba0b94f82e27d64d82bd3d74df0a1f30"
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
t = Checks("system stage")


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def keys(text):
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line and not line.startswith("["))


runs = [stage.run(os.path.join(ROOT, "install.py")) for _ in range(2)]
run = runs[0]
must = ["/usr/bin/" + APP, "/usr/share/applications/%s.desktop" % APP, LIB + "/run.py", LIB + "/engine.py",
        LIB + "/catalog.py", LIB + "/profiles.py", LIB + "/app.py", LIB + "/wire.py", LIB + "/assets/slots.json",
        LIB + "/icons/app/app-startup_256.png", LIB + "/icons/app/SOURCE.txt"]
must += ["/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP) for z in SIZES]
rep = stage.check(t, run, arch="all", must=must, autostart=[APP + "-check"])
staged = set(run.staged)


def text(r, p, mode="r"):
    with open(r.dest + p, mode) as f:
        return f.read()


if run.rc == 0:
    t.eq(text(run, "/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB,
         "the wrapper runs the installed run.py")
    menu = keys(text(run, "/usr/share/applications/%s.desktop" % APP))
    t.eq((menu.get("Exec"), menu.get("Icon"), menu.get("StartupWMClass")), (APP, APP, APP), "menu entry", menu)
    chk = keys(text(run, "/etc/xdg/xdg-nfua/autostart/%s-check.desktop" % APP))
    t.eq((chk.get("Exec"), chk.get("OnlyShowIn"), chk.get("NoDisplay")), (APP + " --check", "XFCE;", "true"),
         "the login check: nfua-startup --check in the NFUA session only, hidden", chk)
    for z in SIZES:
        t.eq(text(run, "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb"),
             open(os.path.join(ROOT, "icons", "app", "app-startup_%d.png" % z), "rb").read(),
             "icon %d px = the carried set picture" % z)
    if runs[1].rc == 0:
        t.eq(sorted(runs[1].files), sorted(run.files), "two builds stage the same files")
        t.ok(all(text(run, p, "rb") == text(runs[1], p, "rb") for p in run.staged), "two builds stage the same bytes")
    repo_only = [p for p in staged if p.startswith(LIB + "/") and p[len(LIB) + 1:].split("/")[0] in
                 ("shots", "tests", "packaging", "install.py", "install.sh", ".git", "README.md")]
    t.eq(repo_only, [], "no repo-only part is staged (tests, installers, packaging, docs)")
    t.eq([p for p in staged if "/icons/app-taskbar/" in p], [], "the taskbar's reference copy of the icon is not staged")
    t.eq([p for p in staged if "autorunstuner" in p], [], "the development PC's old-name alias is not shipped")
    t.eq(sorted(p for p in staged if "/autostart/" in p), ["/etc/xdg/xdg-nfua/autostart/%s-check.desktop" % APP],
         "one autostart entry: the login check")
for r in runs:
    r.cleanup()

# ---- the user install: install.sh, byte for byte the one before the package layout; same menu keys
t.eq(sha(os.path.join(ROOT, "install.sh")), INSTALL_SH_SHA256, "install.sh (the user install) is unchanged")
r = subprocess.run([sys.executable, os.path.join(ROOT, "install.py")], capture_output=True, text=True,
                   env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"}, timeout=60)
t.eq(r.returncode, 2, "install.py without --system: usage, exit 2 (the user install is install.sh)", r.stderr[-300:])
home = tempfile.mkdtemp(prefix="nfua-startup-stage-home-", dir=os.path.join(REAL_HOME, ".cache"))
try:
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": home, "LANG": "C.UTF-8",
           "NFUA_COMMON": os.environ.get("NFUA_COMMON") or wire._LIB}
    r = subprocess.run(["bash", os.path.join(ROOT, "install.sh")], capture_output=True, text=True, env=env, timeout=120)
    t.eq(r.returncode, 0, "install.sh in a throwaway HOME", (r.stdout + r.stderr)[-400:])
    user = keys(open(os.path.join(home, ".local/share/applications/%s.desktop" % APP)).read())
    import install  # noqa: E402
    want = {k: ("true" if v is True else "false" if v is False else v) for k, v in install.menu_keys("X").items()}
    t.eq({k: v for k, v in user.items() if k not in ("Exec", "Type")}, {k: v for k, v in want.items() if k != "Exec"},
         "the package's menu keys are the ones install.sh writes (Exec aside)", user)
    hook = keys(open(os.path.join(home, ".config/autostart/%s-check.desktop" % APP)).read())
    t.ok(hook.get("Exec", "").endswith("run.py --check"), "install.sh's login check runs run.py --check", hook)
    want = {k: ("true" if v is True else "false" if v is False else v) for k, v in install.check_keys("X").items()}
    t.eq({k: v for k, v in hook.items() if k not in ("Exec", "Type")}, {k: v for k, v in want.items() if k != "Exec"},
         "the package's login check keys are install.sh's (Exec aside)", hook)
finally:
    if os.path.basename(home).startswith("nfua-startup-stage-home-"):
        shutil.rmtree(home, ignore_errors=True)
sys.exit(t.finish())
