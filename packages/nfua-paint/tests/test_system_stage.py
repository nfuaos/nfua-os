#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 3, contract K1) and this PC's user install.

`install.py --system --destdir DIR` into a fresh folder with a fresh HOME (nfua_common.testing.stage):
the layout lint (desktop-file-validate included), nothing outside DIR, the wrapper, the menu entry
(Exec = the /usr/bin wrapper %f, the picture types, New from clipboard), the icons byte for byte, no autostart, no repo-only part, executable
bits only on scripts, two builds give the same bytes; the pixel helper is built at stage time
(x86-64 ELF, no C source shipped) and the staged copy loads it without a compiler; the staged copy
answers --keys with the library alone; fastops.stale(): a read-only folder or one without the source
is never rebuilt (a writable checkout still is); packaging/package.toml passes the K2 check; the user install (install, --status, a
second install, --undo) prints and leaves exactly what the base commit's did (tests/userinstall.py,
record in tests/data). Record the base again: python3 tests/test_system_stage.py --record"""
import hashlib
import shutil
import os
import subprocess
import sys
import tempfile

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
sys.path.insert(0, TESTS)
import wire  # noqa: E402,F401  (the library)
import userinstall  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-paint"
BASE = "a5343c1"                 # the last commit before the packaging mode
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 24, 32, 48, 64, 128, 256)
DATA_DIRS = ("mime",)            # install.py asks xdg-mime: only the MIME database, no other program's entries
REPO_ONLY = ("shots", "tests", "packaging", "install.py", ".git", "README.md", ".gitignore", "LICENSE")

if sys.argv[1:] == ["--record"]:
    print("recorded", userinstall.record(ROOT, TESTS, BASE, APP, data_dirs=DATA_DIRS))
    sys.exit(0)

t = Checks("system stage")


def text(r, p, mode="r"):
    with open(r.dest + p, mode) as f:
        return f.read()


def digest(r):
    out = {}
    for rel in r.files:
        p = os.path.join(r.dest, rel)
        out[rel] = ("link", os.readlink(p)) if os.path.islink(p) else (
            "%o" % (os.stat(p).st_mode & 0o777), hashlib.sha256(open(p, "rb").read()).hexdigest())
    return out


runs = [stage.run(os.path.join(ROOT, "install.py")) for _ in range(2)]
run = runs[0]
must = ["/usr/bin/" + APP, "/usr/share/applications/%s.desktop" % APP, LIB + "/paint.py", LIB + "/canvas.py",
        LIB + "/fastops.py", LIB + "/_fastops.so", LIB + "/cfgcli.py", LIB + "/wire.py", LIB + "/appicon.py",
        LIB + "/assets/slots.json"]
must += ["/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP) for z in SIZES]
rep = stage.check(t, run, arch="amd64", must=must)
staged = set(run.staged)
if run.rc == 0:
    t.eq(text(run, "/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/paint.py "$@"\n' % LIB,
         "the wrapper runs the installed paint.py")
    entry = text(run, "/usr/share/applications/%s.desktop" % APP)
    m = dict(line.split("=", 1) for line in entry.split("\n\n")[0].splitlines() if "=" in line)
    import install
    t.eq((m.get("Exec"), m.get("TryExec"), m.get("Icon"), m.get("StartupWMClass"), m.get("Categories"),
          m.get("MimeType")), (APP + " %f", APP, APP, APP, "Graphics;2DGraphics;RasterGraphics;",
                               "".join(x + ";" for x in install.MIME)),
         "menu entry: the wrapper (%f), the icon, the window class, Open with for the picture types", m)
    t.ok("[Desktop Action Clipboard]\nName=New from clipboard\nExec=nfua-paint --clipboard\n" in entry,
         "menu entry: the New from clipboard action runs the wrapper", entry)
    t.eq(rep["elf"], [LIB + "/_fastops.so"], "the only ELF file is the pixel helper built at stage time")
    t.ok(LIB + "/fastops.c" not in staged, "the C source is not shipped (the packaged copy is never rebuilt)")
    t.eq("%o" % (os.stat(run.dest + LIB + "/_fastops.so").st_mode & 0o777), "644", "the helper library is 0644")
    import appicon
    have = appicon.files()
    t.eq([text(run, "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb") for z in SIZES],
         [open(have[z], "rb").read() for z in SIZES], "every icon size is the carried picture, byte for byte")
    t.eq([p for p in staged if "/autostart/" in p], [], "no autostart entry (on demand)")
    t.eq([p for p in staged if p.startswith(LIB + "/") and p[len(LIB) + 1:].split("/")[0] in REPO_ONLY], [],
         "no repo-only part is staged (tests, shots, the installer, docs, packaging)")
    bad = []
    for p in staged:
        if p.startswith(LIB + "/"):
            with open(run.dest + p, "rb") as f:
                script = f.read(2) == b"#!"
            if bool(os.stat(run.dest + p).st_mode & 0o111) != script:
                bad.append(p)
    t.eq(bad, [], "executable bit exactly on the files that start with #! (lintian)")
    if runs[1].rc == 0:
        t.eq(digest(runs[1]), digest(run), "two builds stage the same files with the same bytes and modes")
    with tempfile.TemporaryDirectory(prefix="nfua-paint-staged-") as h:
        env = {"PATH": "/usr/bin:/bin", "HOME": h, "LANG": "C.UTF-8", "XDG_CONFIG_HOME": h + "/.config",
               "XDG_RUNTIME_DIR": h, "NFUA_COMMON": os.environ.get("NFUA_COMMON", ""), "QT_QPA_PLATFORM": "offscreen"}
        r = subprocess.run(["/usr/bin/python3", "-B", run.dest + LIB + "/paint.py", "--keys"], env=env,
                           capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        t.ok(r.returncode == 0 and r.stdout.strip() != "", "the staged copy answers --keys (no window)",
             (r.stdout + r.stderr)[-300:])
        probe = ("import sys, subprocess; sys.path.insert(0, sys.argv[1]); "
                 "subprocess.run = lambda *a, **k: (_ for _ in ()).throw(OSError('no compiler in this test')); "
                 "import fastops; print(fastops.have_c())")
        r = subprocess.run(["/usr/bin/python3", "-B", "-c", probe, run.dest + LIB], env=env, capture_output=True,
                           text=True, timeout=60, stdin=subprocess.DEVNULL)
        t.eq(r.stdout.strip(), "True", "the staged copy loads its pixel helper with no compiler",
             (r.stdout + r.stderr)[-300:])
for r in runs:
    r.cleanup()

r = subprocess.run([sys.executable, "-m", "nfua_common.packaging", "check", ROOT], capture_output=True, text=True,
                   env=dict(os.environ, PYTHONPATH=os.environ.get("NFUA_COMMON", "")), timeout=60)
t.eq(r.returncode, 0, "packaging/package.toml passes the K2 check", (r.stdout + r.stderr)[-500:])


def fastops_stale():
    """fastops.stale(): a read-only folder or one without fastops.c loads what is there; a writable
    checkout with a newer source still rebuilds (this PC's live folder)."""
    import fastops
    gcc = shutil.which("gcc")
    if not gcc:
        print("note: no gcc here, the packaged-copy load check is skipped")
        return
    with tempfile.TemporaryDirectory(prefix="nfua-paint-fastops-") as d:
        ro = os.path.join(d, "ro")
        os.makedirs(ro)
        shutil.copy(os.path.join(ROOT, "fastops.py"), ro)
        shutil.copy(os.path.join(ROOT, "fastops.c"), ro)
        subprocess.run([gcc, "-O2", "-shared", "-fPIC", "-o", os.path.join(ro, "_fastops.so"),
                        os.path.join(ro, "fastops.c")], check=True, timeout=120)
        old = os.path.getmtime(os.path.join(ro, "_fastops.so")) - 100
        os.utime(os.path.join(ro, "_fastops.so"), (old, old))      # the source is newer than the library
        lib, src = os.path.join(ro, "_fastops.so"), os.path.join(ro, "fastops.c")
        t.eq(fastops.stale(lib, src, ro), True, "stale: a writable checkout with a newer source rebuilds (as before)")
        os.chmod(ro, 0o555)
        try:
            t.eq(fastops.stale(lib, src, ro), False, "stale: a read-only folder is never rebuilt")
            probe = ("import sys, subprocess; sys.path.insert(0, sys.argv[1]); "
                     "subprocess.run = lambda *a, **k: (_ for _ in ()).throw(OSError('no compiler')); "
                     "import fastops; print(fastops.have_c())")
            env = {"PATH": "/usr/bin:/bin", "HOME": d, "LANG": "C.UTF-8", "QT_QPA_PLATFORM": "offscreen"}
            r = subprocess.run(["/usr/bin/python3", "-B", "-c", probe, ro], env=env, capture_output=True, text=True,
                               timeout=60, stdin=subprocess.DEVNULL)
            t.eq(r.stdout.strip(), "True", "a read-only copy with a newer source loads its library (no rebuild)",
                 (r.stdout + r.stderr)[-300:])
        finally:
            os.chmod(ro, 0o755)
        os.unlink(src)
        t.eq(fastops.stale(lib, src, ro), False, "stale: a folder without fastops.c is never rebuilt")


t.section(fastops_stale)
userinstall.check(t, ROOT, TESTS, BASE, APP, data_dirs=DATA_DIRS)
sys.exit(t.finish())
