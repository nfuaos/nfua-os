#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 2, contract K1): `install.py --system --destdir DIR` into a fresh
folder with a fresh HOME (nfua_common.testing.stage): the layout lint (desktop-file-validate, ELF vs amd64), the
journal reader evtread compiled from evtread.c in the staging run (the checked-in binary, the C source and its
build script are not staged, so a packaged copy never rebuilds itself), the wrapper, the menu entry, the icons of
icons/app byte for byte, the watcher's login entry in the NFUA session folder; and the user install (install,
--status, --undo) writes and prints exactly what it did before the staging (tests/userinstall.py). Reads no
journal, writes none."""
import os
import subprocess
import sys

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
sys.path.insert(0, TESTS)
import libpath  # noqa: E402,F401  (the library)
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
import userinstall  # noqa: E402

APP = "nfua-eventviewer"
WATCHER = "nfua-eventviewer-watcher"
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 24, 32, 48, 64, 128, 256)
AUTO = "/etc/xdg/xdg-nfua/autostart/%s.desktop" % WATCHER
t = Checks("system stage")

run = stage.run(os.path.join(ROOT, "install.py"))
must = ["/usr/bin/" + APP, "/usr/share/applications/%s.desktop" % APP, LIB + "/eventviewer.py", LIB + "/watcher.py",
        LIB + "/watchercli.py", LIB + "/journal.py", LIB + "/evtread", LIB + "/assets/slots.json",
        LIB + "/icons/app/SOURCE.txt", LIB + "/icons/app/admin-eventviewer_32.png", AUTO]
must += ["/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP) for z in SIZES]
rep = stage.check(t, run, arch="amd64", must=must, autostart=[WATCHER])
staged = set(run.staged)


def text(p, mode="r"):
    with open(run.dest + p, mode) as f:
        return f.read()


def keys(p):
    return dict(line.split("=", 1) for line in text(p).splitlines() if "=" in line)


if run.rc == 0:
    t.eq(text("/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/eventviewer.py "$@"\n' % LIB,
         "the wrapper runs the installed eventviewer.py")
    m = keys("/usr/share/applications/%s.desktop" % APP)
    t.eq((m.get("Name"), m.get("Exec"), m.get("Icon"), m.get("StartupWMClass")), ("Event Viewer", APP, APP, APP),
         "menu entry: name, the package's command, icon, window class", m)
    t.eq(m.get("Categories"), "System;Monitor;", "menu categories")
    a = keys(AUTO)
    t.eq(a.get("Exec"), "/usr/bin/python3 %s/watcher.py" % LIB, "the watcher's login entry runs the installed watcher.py")
    t.eq((a.get("OnlyShowIn"), a.get("NoDisplay"), a.get("Icon")), ("XFCE;", "true", APP), "login entry keys", a)
    t.eq([p for p in staged if "/autostart/" in p], [AUTO], "one login entry: the watcher")
    t.eq(rep.get("elf"), [LIB + "/evtread"], "the reader is the only ELF file")
    elf = text(LIB + "/evtread", "rb")
    t.eq(elf[:4], b"\x7fELF", "evtread is an ELF program")
    t.ok(os.access(run.dest + LIB + "/evtread", os.X_OK), "evtread is executable")
    t.ok("gcc" in run.out and "evtread.c" in run.out, "evtread was compiled from evtread.c in this staging run",
         run.out[-400:])
    ldd = subprocess.run(["ldd", run.dest + LIB + "/evtread"], capture_output=True, text=True)
    t.ok("libsystemd.so.0" in ldd.stdout, "evtread links libsystemd.so.0 (Depends libsystemd0)", ldd.stdout)
    repo_only = [p for p in staged if p.startswith(LIB + "/") and p[len(LIB) + 1:] in
                 ("evtread.c", "build.sh", "install.py", "README.md", "ERROR-HANDLER-CHAT.md", ".git")
                 or p[len(LIB) + 1:].split("/")[0] in ("shots", "tests", "packaging", "build")]
    t.eq(repo_only, [], "no repo-only part is staged (C source, build script, installer, docs, tests)")
    for z in SIZES:
        with open(os.path.join(ROOT, "icons", "app", "admin-eventviewer_%d.png" % z), "rb") as f:
            want = f.read()
        t.ok(text("/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb") == want,
             "icon %d is the set picture of icons/app byte for byte" % z)
    # the packaged copy never rebuilds its reader: no source next to it, so ensure_helper returns at once
    probe = subprocess.run([sys.executable, "-I", "-c",
                            "import sys, os; sys.path.insert(0, sys.argv[1]); import journal as J; "
                            "print(os.path.exists(os.path.join(J.HERE, 'evtread.c')), J.HELPER)",
                            run.dest + LIB], capture_output=True, text=True,
                           env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": run.home,
                                "NFUA_COMMON": os.environ.get("NFUA_COMMON", "")})
    t.eq(probe.stdout.strip(), "False %s/evtread" % (run.dest + LIB), "the staged journal.py uses the staged reader, "
         "with no source beside it", probe.stderr[-300:])
run.cleanup()

# the user install: the same files and the same output as at BASE
now = userinstall.collect(ROOT)
ref = userinstall.reference()
t.eq([r[0] for r in now], [r[0] for r in ref], "the same user-install steps as the reference")
for a, b in zip(now, ref):
    t.eq(a[1:], b[1:], "user install %s: exit code, output and files as at %s" % (" ".join(a[0]) or "(install)",
                                                                                 userinstall.BASE))
if userinstall.have_base():
    t.eq(userinstall.collect_base(), ref, "the stored reference is what %s does (made again from git)" % userinstall.BASE)
else:
    t.ok(True, "no git history here (the harness's export): the stored reference is used")
sys.exit(t.finish())
