"""The packaged layout (NFUA OS M3, contract K1): `install.py --system --destdir DIR` in a fresh DESTDIR
with a fresh HOME (nfua_common.testing.stage, exactly as the ISO pipeline runs it), the layout lint,
the files this package must carry and their keys; a packaged copy writes no per-user login entry
(explorer.sync_autostart); the development PC's user install (launcher/install.sh) gives the same
files as before this change, run both ways in throwaway homes. No Qt window, no screen.
    python3 tests/system_stage_test.py        (exit 1 on failure; V=1 prints every check)"""
import os
import pwd
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
LIB = os.environ.get("NFUA_COMMON") or os.path.join(REAL_HOME, "Claude", "nfua-common")
sys.path.insert(0, LIB)
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

BASE = "16aeb22"          # main before the packaging commit: the user install must stay what it was there
APP_DIR = "/usr/lib/nfua/nfua-explorer"
t = Checks("explorer system stage")
SB = tempfile.mkdtemp(prefix="exp-stage-", dir=os.path.join(REAL_HOME, ".cache"))


def keys(path, group="Desktop Entry"):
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
env = {"NFUA_COMMON": LIB}
run = stage.run(os.path.join(ROOT, "install.py"), env=env)
MUST = ["/usr/bin/nfua-explorer", APP_DIR + "/run.py", APP_DIR + "/explorer.py", APP_DIR + "/fmproxy.py",
        APP_DIR + "/exwire.py", APP_DIR + "/resolve_convert.py", APP_DIR + "/encrypted_drives.py",
        APP_DIR + "/assets/slots.json", APP_DIR + "/icons/app/nfua-explorer_256.png",
        "/usr/share/applications/nfua-explorer.desktop", "/usr/share/applications/nfua-explorer-this-pc.desktop",
        "/usr/share/dbus-1/services/org.freedesktop.FileManager1.service",
        "/usr/share/icons/hicolor/256x256/apps/nfua-explorer.png",
        "/usr/share/icons/hicolor/256x256/apps/nfua-explorer-this-pc.png",
        "/usr/share/icons/hicolor/scalable/apps/nfua-explorer.svg",
        "/usr/share/xfce4/helpers/nfua-explorer.desktop"]
stage.check(t, run, arch="all", must=MUST, autostart=["nfua-explorer-fmproxy", "nfua-explorer-background"])
D = run.dest
staged = set(run.staged)

code = [p for p in staged if p.startswith(APP_DIR + "/")]
t.ok(not [p for p in code if p.startswith((APP_DIR + "/launcher/", APP_DIR + "/dbus/", APP_DIR + "/packaging/",
                                            APP_DIR + "/tests/"))],
     "the code folder has no user-installer parts, package description or tests")
t.ok(not [p for p in code if os.path.basename(p) in ("install.py", "LICENSE", ".git", "README.md")],
     "no install.py, LICENSE, .git or README in the code folder")
t.eq(sorted(p for p in staged if p.startswith(("/usr/", "/etc/")) and not p.startswith(APP_DIR + "/")
            and not p.startswith("/usr/share/icons/")),
     sorted(["/usr/bin/nfua-explorer", "/usr/share/applications/nfua-explorer.desktop",
             "/usr/share/applications/nfua-explorer-this-pc.desktop",
             "/usr/share/dbus-1/services/org.freedesktop.FileManager1.service",
             "/usr/share/xfce4/helpers/nfua-explorer.desktop",
             "/etc/xdg/xdg-nfua/autostart/nfua-explorer-fmproxy.desktop",
             "/etc/xdg/xdg-nfua/autostart/nfua-explorer-background.desktop"]),
     "outside the code folder and the icons: exactly the wrapper, 2 launchers, 1 D-Bus file, the helper, 2 autostarts")
t.ok("/usr/share/dbus-1/services/org.xfce.FileManager.service" not in staged,
     "no org.xfce.FileManager.service (the archive's thunar-data owns that file name)")
src_icons = []
for d, _x, names in os.walk(os.path.join(ROOT, "launcher", "icons", "hicolor")):
    src_icons += ["/usr/share/icons/hicolor/" + os.path.relpath(os.path.join(d, n), os.path.join(ROOT, "launcher", "icons", "hicolor"))
                  for n in names]
t.eq(sorted(p for p in staged if p.startswith("/usr/share/icons/")), sorted(src_icons),
     "every launcher/icons picture staged under hicolor, nothing else there (%d)" % len(src_icons))
for p in [p for p in staged if p.startswith("/usr/share/icons/")]:
    rel = os.path.relpath(p, "/usr/share/icons/hicolor")
    if open(D + p, "rb").read() != open(os.path.join(ROOT, "launcher", "icons", "hicolor", rel), "rb").read():
        t.ok(False, "icon %s is the repo's copy byte for byte" % p)
        break
else:
    t.ok(True, "every staged icon is the repo's copy byte for byte")

wrapper = open(D + "/usr/bin/nfua-explorer").read()
t.eq(wrapper, '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % APP_DIR, "the wrapper runs the packaged run.py")
t.ok(os.access(D + "/usr/bin/nfua-explorer", os.X_OK) and os.access(D + APP_DIR + "/run.py", os.X_OK),
     "wrapper and run.py are executable")
fe, pc = (keys(D + "/usr/share/applications/" + n) for n in ("nfua-explorer.desktop", "nfua-explorer-this-pc.desktop"))
tfe, tpc = (keys(os.path.join(ROOT, "launcher", n)) for n in ("nfua-explorer.desktop", "nfua-explorer-this-pc.desktop"))
t.eq(fe.get("Exec"), "nfua-explorer %u", "File Explorer runs the wrapper with the folder / URL")
t.eq(pc.get("Exec"), 'nfua-explorer "This PC"', "This PC runs the wrapper with This PC")
t.eq({k: v for k, v in fe.items() if k != "Exec"}, {k: v for k, v in tfe.items() if k != "Exec"},
     "File Explorer: every other key as in the user install's template (MimeType, Icon, StartupWMClass ...)")
t.eq({k: v for k, v in pc.items() if k not in ("Exec", "Categories")},
     {k: v for k, v in tpc.items() if k not in ("Exec", "Categories")},
     "This PC: every other key as in the user install's template")
t.eq((pc.get("Categories"), tpc.get("Categories")), ("System;X-NFUA-System;", "X-NFUA-System;"),
     "This PC: the package adds the main category System (lintian desktop-entry-lacks-main-category); the user "
     "install's template keeps its own line (this PC unchanged)")
MAIN = {"AudioVideo", "Audio", "Video", "Development", "Education", "Game", "Graphics", "Network", "Office", "Science",
        "Settings", "System", "Utility"}
for n in sorted(p for p in staged if p.startswith("/usr/share/applications/")):
    e = keys(D + n)
    if e.get("NoDisplay") != "true":
        t.ok(MAIN & set(c for c in e.get("Categories", "").split(";") if c), "%s names a main category" % n, e.get("Categories"))
dbus = keys(D + "/usr/share/dbus-1/services/org.freedesktop.FileManager1.service", "D-BUS Service")
t.eq(dbus, {"Name": "org.freedesktop.FileManager1", "Exec": "/usr/bin/python3 %s/fmproxy.py" % APP_DIR},
     "FileManager1 activation starts the packaged fmproxy")
fm = keys(D + "/etc/xdg/xdg-nfua/autostart/nfua-explorer-fmproxy.desktop")
t.eq((fm.get("Exec"), fm.get("OnlyShowIn"), fm.get("NoDisplay"), fm.get("X-GNOME-Autostart-Phase")),
     ("/usr/bin/python3 %s/fmproxy.py" % APP_DIR, "XFCE;", "true", "Initialization"),
     "fmproxy's session entry: packaged fmproxy, NFUA session only (OnlyShowIn=XFCE; in xdg-nfua), early phase")
bg = keys(D + "/etc/xdg/xdg-nfua/autostart/nfua-explorer-background.desktop")
t.eq((bg.get("Exec"), bg.get("Name"), bg.get("OnlyShowIn"), "Hidden" in bg),
     ("/usr/bin/python3 %s/run.py --background" % APP_DIR, "File Explorer (background)", "XFCE;", False),
     "background entry: the same Exec and Name the Explorer writes for itself on a development PC, switched on")
hp = keys(D + "/usr/share/xfce4/helpers/nfua-explorer.desktop")
t.eq((hp.get("Type"), hp.get("X-XFCE-Category"), hp.get("X-XFCE-Commands"), hp.get("X-XFCE-CommandsWithParameter")),
     ("X-XFCE-Helper", "FileManager", "nfua-explorer", 'nfua-explorer "%s"'), "the Xfce file manager helper runs the wrapper")
for p in staged:
    if p.endswith((".desktop", ".service", "nfua-explorer")) and not p.startswith(APP_DIR + "/icons/"):
        txt = open(D + p, encoding="utf-8", errors="replace").read()
        if "@APP_DIR@" in txt or REAL_HOME in txt or "/.local/" in txt:
            t.ok(False, "no template marker, home folder or ~/.local path in %s" % p, txt[:300])
            break
else:
    t.ok(True, "no template marker, home folder or ~/.local path in any staged entry")
r = subprocess.run([sys.executable, "-m", "nfua_common.packaging", "check", ROOT], capture_output=True, text=True,
                   env=dict(os.environ, PYTHONPATH=LIB), timeout=60)
t.ok(r.returncode == 0, "packaging/package.toml passes the K2 check (%s)" % r.stdout.strip()[-80:], r.stdout + r.stderr)
r = subprocess.run([sys.executable, "-I", "-B", os.path.join(ROOT, "install.py"), "--status"], capture_output=True,
                   text=True, env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "NFUA_COMMON": LIB, "HOME": SB}, timeout=60)
t.ok(r.returncode == 0 and '"system"' in r.stdout, "install.py --status is read only and answers", r.stderr[-300:])
run.cleanup()

# ---- 2. a packaged copy writes no per-user login entry (sync_autostart), a development copy does as before
H = os.path.join(SB, "home")
AS = os.path.join(H, ".config", "autostart")
os.makedirs(AS)
envq = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "DISPLAY", "WAYLAND"))}
envq.update(HOME=H, XDG_CONFIG_HOME=H + "/.config", XDG_DATA_HOME=H + "/.local/share", XDG_CACHE_HOME=H + "/.cache",
            XDG_RUNTIME_DIR=SB, QT_QPA_PLATFORM="offscreen", NFUA_COMMON=LIB, NFUA_EXPLORER_CONFIG=SB + "/cfg.json")
AF = os.path.join(AS, "nfua-explorer-background.desktop")


def sync(here):
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import explorer; "
            "print(explorer.packaged(sys.argv[2] or None)); "
            "explorer.sync_autostart({'features': {'fast_start': True}}, here=sys.argv[2] or None)")
    r = subprocess.run([sys.executable, "-c", code, ROOT, here], env=envq, capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout.strip(), r.stderr[-400:]


rc, out, err = sync(APP_DIR)
t.ok(rc == 0 and out == "True" and not os.path.exists(AF),
     "packaged copy (/usr/lib/nfua/nfua-explorer): Fast start writes no ~/.config/autostart entry", (rc, out, err))
open(AF, "w").write("[Desktop Entry]\nType=Application\nName=File Explorer (background)\n"
                    "Exec=/usr/bin/python3 %s/run.py --background\nNoDisplay=true\nHidden=true\n" % APP_DIR)
st = os.stat(AF)
before = open(AF).read()
rc, out, err = sync(APP_DIR)
t.ok(rc == 0 and open(AF).read() == before and os.stat(AF).st_mtime_ns == st.st_mtime_ns,
     "packaged copy: NFUA Startup's off switch in ~/.config/autostart stays byte for byte", (rc, err))
os.unlink(AF)
rc, out, err = sync("")
t.ok(rc == 0 and out == "False" and os.path.exists(AF) and "%s/run.py --background" % ROOT in open(AF).read(),
     "development copy: the entry is written with this copy's run.py, as before", (rc, out, err))

# ---- 3. the development PC's user install (launcher/install.sh) is what it was at BASE
def tree(top, app_dir):
    out = {}
    for d, _x, names in os.walk(top):
        for n in names:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, top)
            if "/install-backup/" in "/" + rel or rel.endswith(".cache") or "/mime/" in "/" + rel:
                continue       # time-stamped backup names, icon / desktop caches
            with open(p, "rb") as f:
                out[rel] = f.read().replace(app_dir.encode(), b"@APP@")
    return out


def user_install(src):
    from nfua_common import automation
    h = os.path.join(SB, "u-" + os.path.basename(src))
    os.makedirs(os.path.join(h, ".config"))
    e = {k: v for k, v in os.environ.items() if not k.startswith("XDG_") and not automation.is_marker(k)}
    e.update(HOME=h, XDG_DATA_HOME=h + "/.local/share", XDG_CONFIG_HOME=h + "/.config", NFUA_COMMON=LIB)
    r = subprocess.run(["bash", os.path.join(src, "launcher", "install.sh")], env=e, capture_output=True, text=True, timeout=180)
    return r.returncode, tree(h, src), r.stderr[-400:]


def repo_with_base():
    """A git repo that has BASE: this tree, else the project's own repo beside the library (the test
    harness runs a committed snapshot without .git), else None."""
    if not shutil.which("git"):
        return None
    for d in (ROOT, os.path.join(os.path.dirname(os.path.realpath(LIB)), "nfua-explorer"),
              os.path.join(REAL_HOME, "Claude", "nfua-explorer")):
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
    a = subprocess.run("git -C '%s' archive %s launcher dbus | tar -x -C '%s'" % (REPO, BASE, old), shell=True,
                       capture_output=True, text=True, timeout=120)
    t.eq(a.returncode, 0, "the user installer of %s exported" % BASE, a.stderr[-300:])
    cur = os.path.join(SB, "head")
    shutil.copytree(os.path.join(ROOT, "launcher"), os.path.join(cur, "launcher"), ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(os.path.join(ROOT, "dbus"), os.path.join(cur, "dbus"))
    rc0, t0, e0 = user_install(old)
    rc1, t1, e1 = user_install(cur)
    _pc_key = ".local/share/applications/nfua-explorer-this-pc.desktop"
    if _pc_key in t0:
        t0[_pc_key] = t0[_pc_key].replace(b"Categories=X-Windows-System;", b"Categories=X-NFUA-System;")
    t.ok(rc0 == 0 and rc1 == 0, "launcher/install.sh runs in a throwaway home, before and after", (e0, e1))
    t.ok(len(t1) >= 20, "the user install wrote its files (%d)" % len(t1), sorted(t1)[:10])
    t.eq(sorted(t1), sorted(t0), "user install: the same files as at %s" % BASE)
    t.ok(t1 == t0, "user install: every file byte for byte as at %s (paths normalised)" % BASE,
         [k for k in t1 if t1.get(k) != t0.get(k)][:5])

shutil.rmtree(SB, ignore_errors=True)
raise SystemExit(t.finish())
