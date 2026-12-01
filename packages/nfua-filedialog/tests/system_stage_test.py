#!/usr/bin/env python3
"""The packaged layout (NFUA OS M3, contract K1), no screen, no portal:
- `install.py --system --destdir DIR` in a fresh DESTDIR with a fresh HOME (nfua_common.testing.stage,
  exactly as the ISO pipeline runs it): exit 0, nothing in HOME, the real /usr, /etc and home install
  folders unchanged, the library's layout lint, and the files and keys this package must carry (the
  portal back end only for the NFUA session, D-Bus activation through the user unit);
- the development PC's user install (plain `install.py` in a throwaway HOME with the fence on) writes
  the same files as at BASE, byte for byte (paths normalised).
        bash tests/all.sh runs it"""
import hashlib
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
sys.path.insert(0, ROOT)
import fdwire  # noqa: E402
LIB = fdwire.setup()
if not LIB:
    LIB = os.path.join(REAL_HOME, "Claude", "nfua-common")
    sys.path.insert(0, LIB)
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

BASE = "c399e41"          # master before M5 Phase 4: the user install must stay what it was there
APP_DIR = "/usr/lib/nfua/nfua-filedialog"
BUS = "org.freedesktop.impl.portal.desktop.nfua"
SERVE = "/usr/bin/python3 %s/run.py --serve" % APP_DIR
t = Checks("nfua-filedialog system stage")
SB = tempfile.mkdtemp(prefix="nfd-fd-stage-", dir=os.path.join(REAL_HOME, ".cache"))


def keys(path, group):
    out, g = {}, None
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line.startswith("["):
            g = line[1:-1]
        elif g == group and "=" in line:
            k, _, v = line.partition("=")
            out[k] = v
    return out


# ---- 1. the staged tree
run = stage.run(os.path.join(ROOT, "install.py"), env={"NFUA_COMMON": LIB})
MUST = ["/usr/bin/nfua-filedialog", "/usr/bin/nfua-filedialog-signin", APP_DIR + "/run.py", APP_DIR + "/portal.py",
        APP_DIR + "/chooser.py", APP_DIR + "/fdwire.py", APP_DIR + "/signin.sh",
        "/usr/share/applications/nfua-filedialog.desktop", "/usr/share/xdg-desktop-portal/portals/nfua.portal",
        "/usr/share/dbus-1/services/%s.service" % BUS, "/usr/lib/systemd/user/nfua-filedialog.service"]
stage.check(t, run, arch="all", must=MUST)
D, staged = run.dest, set(run.staged)
code = [p for p in staged if p.startswith(APP_DIR + "/")]
t.eq(sorted(p for p in staged if p not in code), sorted(MUST[:2] + MUST[7:]),
     "outside the code folder: exactly 2 wrappers, the hidden entry, the portal file, the activation file, the user unit")
t.eq(sorted(os.path.basename(p) for p in code), ["chooser.py", "fdcore.py", "fdwire.py", "portal.py", "run.py", "signin.sh"],
     "the code folder: the program only (no spike, tests, docs, install.py, LICENSE, packaging)")
t.ok(not [p for p in staged if p.startswith("/etc/")], "nothing under /etc (no autostart: D-Bus activation starts it)")
t.ok("/usr/share/xdg-desktop-portal/nfua-portals.conf" not in staged and not [p for p in staged if p.endswith("portals.conf")],
     "no portals.conf (the session's preference file belongs to nfua-session)")
t.eq(open(D + "/usr/bin/nfua-filedialog").read(), '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % APP_DIR,
     "wrapper nfua-filedialog runs the packaged run.py")
t.eq(open(D + "/usr/bin/nfua-filedialog-signin").read(), '#!/bin/sh\nexec /bin/sh %s/signin.sh "$@"\n' % APP_DIR,
     "wrapper nfua-filedialog-signin runs the packaged sign-in step")
pt = keys(D + "/usr/share/xdg-desktop-portal/portals/nfua.portal", "portal")
t.eq(pt, {"DBusName": BUS, "Interfaces": "org.freedesktop.impl.portal.FileChooser;", "UseIn": "NFUA"},
     "portal file: the back end's bus name, FileChooser only, used in the NFUA session only")
act = keys(D + "/usr/share/dbus-1/services/%s.service" % BUS, "D-BUS Service")
t.eq(act, {"Name": BUS, "Exec": SERVE, "SystemdService": "nfua-filedialog.service"},
     "D-Bus activation: the packaged back end, started as the user unit")
unit = keys(D + "/usr/lib/systemd/user/nfua-filedialog.service", "Service")
t.eq(unit, {"Type": "dbus", "BusName": BUS, "ExecStart": SERVE}, "user unit: Type=dbus on the back end's name")
t.eq(keys(D + "/usr/lib/systemd/user/nfua-filedialog.service", "Unit").get("PartOf"), "graphical-session.target",
     "user unit ends with the graphical session; not enabled (no [Install] link staged)")
de = keys(D + "/usr/share/applications/nfua-filedialog.desktop", "Desktop Entry")
t.eq((de.get("Exec"), de.get("NoDisplay"), de.get("StartupWMClass"), de.get("Icon")),
     ("nfua-filedialog --serve", "true", "nfua-filedialog", "nfua-explorer"),
     "hidden entry: the packaged back end through the /usr/bin wrapper (lintian), window class, Explorer icon")
sg = D + APP_DIR + "/signin.sh"
t.ok(os.stat(sg).st_mode & 0o777 == 0o755 and open(sg, "rb").read(2) == b"#!",
     "signin.sh is a 755 script with its #! line (lintian script-not-executable)", oct(os.stat(sg).st_mode))
for p in staged:
    txt = open(D + p, "rb").read()
    if REAL_HOME.encode() in txt or (not p.startswith(APP_DIR + "/") and b"/.local/" in txt):
        t.ok(False, "no home folder in a staged file, no ~/.local path in the entries", p)
        break
else:
    t.ok(True, "no home folder in a staged file, no ~/.local path in the entries")
r = subprocess.run([sys.executable, "-m", "nfua_common.packaging", "check", ROOT], capture_output=True, text=True,
                   env=dict(os.environ, PYTHONPATH=LIB), timeout=60)
t.ok(r.returncode == 0, "packaging/package.toml passes the K2 check (%s)" % r.stdout.strip()[-60:], r.stdout + r.stderr)
run.cleanup()


# ---- 2. the user install (plain install.py, fenced throwaway home) is what it was at BASE
def tree(top, app_dir):
    out = {}
    for d, dirs, names in os.walk(top):
        for n in names + [x for x in dirs if os.path.islink(os.path.join(d, x))]:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, top)
            if rel.startswith("sys-portals/"):
                continue
            if os.path.islink(p):
                out[rel] = ("link", os.readlink(p).replace(app_dir, "@APP@").replace(top, "@HOME@"))
                continue
            txt = open(p, "rb").read()
            if rel.endswith("install-state.json"):
                # each record's hash is of the file as written in THAT home (paths differ): kept as
                # "matches the file" / "does not", then the paths normalised
                j = json.loads(txt)
                for path, rec in (j.get("files") or {}).items():
                    if isinstance(rec, dict) and rec.get("ours"):
                        try:
                            got = hashlib.sha256(os.readlink(path).encode() if os.path.islink(path)
                                                 else open(path, "rb").read()).hexdigest()
                        except OSError:
                            got = None
                        rec["ours"] = "hash-of-file" if got == rec["ours"] else "other-hash"
                txt = json.dumps(j, sort_keys=True).encode()
            txt = txt.replace(app_dir.encode(), b"@APP@").replace(top.encode(), b"@HOME@")
            out[rel] = ("file", txt)
    return out


def user_install(src, name):
    h = os.path.join(SB, name)
    sysdir = os.path.join(h, "sys-portals")
    os.makedirs(sysdir)
    with open(os.path.join(sysdir, "xfce-portals.conf"), "w") as f:
        f.write("[preferred]\ndefault=gtk;\norg.freedesktop.impl.portal.Settings=xapp;gtk;\n")
    from nfua_common import automation
    e = {k: v for k, v in os.environ.items()
         if not automation.is_marker(k)
         and not k.startswith(("XDG_", "DBUS_", "NFUA_FILEDIALOG_")) and k not in ("DISPLAY", "WAYLAND_DISPLAY")}
    e.update(HOME=h, XDG_CONFIG_HOME=h + "/.config", XDG_DATA_HOME=h + "/.local/share", XDG_CACHE_HOME=h + "/.cache",
             XDG_STATE_HOME=h + "/.local/state", XDG_RUNTIME_DIR=SB, XDG_CURRENT_DESKTOP="XFCE", NFUA_COMMON=LIB,
             NFUA_COMMON_INSTALL_FENCE=h, NFUA_FILEDIALOG_SYSTEM_PORTALS=sysdir)
    r = subprocess.run([sys.executable, os.path.join(src, "install.py")], env=e, capture_output=True, text=True,
                       timeout=120, cwd=h)
    return r.returncode, tree(h, src), r.stdout.replace(src, "@APP@").replace(h, "@HOME@"), r.stderr[-400:]


def repo_with_base():
    """A git repo that has BASE: this tree, else the project's own repo beside the library (the test
    harness runs a committed snapshot without .git), else None."""
    if not shutil.which("git"):
        return None
    for d in (ROOT, os.path.join(os.path.dirname(os.path.realpath(LIB)), "nfua-filedialog"),
              os.path.join(REAL_HOME, "Claude", "nfua-filedialog")):
        if os.path.isdir(d) and subprocess.run(["git", "-C", d, "cat-file", "-e", BASE + "^{commit}"],
                                               capture_output=True).returncode == 0:
            return d
    return None


REPO = repo_with_base()
if REPO is None:
    t.ok(True, "SKIP user install before / after: no git history with %s here (an exported tree)" % BASE)
else:
    old = os.path.join(SB, "base")
    os.makedirs(old)
    x = subprocess.run("git -C '%s' archive %s | tar -x -C '%s'" % (REPO, BASE, old), shell=True,
                       capture_output=True, text=True, timeout=120)
    t.eq(x.returncode, 0, "the tree of %s exported" % BASE, x.stderr[-300:])
    cur = os.path.join(SB, "head")
    shutil.copytree(ROOT, cur, ignore=shutil.ignore_patterns("__pycache__", ".git", "tests", "spike"))
    r0, t0, o0, e0 = user_install(old, "u-base")
    r1, t1, o1, e1 = user_install(cur, "u-head")
    t.ok(r0 == 0 and r1 == 0, "plain install.py runs in a fenced throwaway home, before and after", (e0, e1))
    t.ok(".local/share/xdg-desktop-portal/portals/nfua.portal" in t1 and ".config/systemd/user/nfua-filedialog.service" in t1,
         "the user install wrote its portal file and unit (%d files)" % len(t1), sorted(t1))
    t.eq(sorted(t1), sorted(t0), "user install: the same files as at %s" % BASE)
    t.ok(t1 == t0, "user install: every file byte for byte as at %s (paths normalised)" % BASE,
         [(k, t0.get(k), t1.get(k)) for k in t1 if t1.get(k) != t0.get(k)][:3])
    t.eq(o1, o0, "user install: the same output")
    st1 = t1.get(".config/nfua/filedialog/install-state.json", ("", b""))[1]
    t.ok(b"hash-of-file" in st1 and b"other-hash" not in st1, "user install: every record matches the file it wrote", st1[:300])

shutil.rmtree(SB, ignore_errors=True)
raise SystemExit(t.finish())
