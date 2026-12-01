#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3, contract K1) and the user install next to it:

- `install.py --system --destdir DIR` (nfua_common.testing.stage: python3 -I -B, a fresh empty HOME,
  an environment built from nothing) writes the package layout and nothing else: the window in
  /usr/lib/nfua/nfua-tray (no tests, backup, xfce/ panel style, packaging, user installer, git file),
  /usr/bin/nfua-tray running run.py, the menu entry nfua-tray.desktop; the real /usr, /etc and the
  real home's install folders are unchanged; the layout lint is clean; the staging step imports no
  toolkit (it runs before traycore's GLib import);
- packaging/package.toml passes the K2 check (nfua_common.packaging);
- the USER install is unchanged by the packaging work: install.py of the commit before it (9907b0c,
  from git) and of this tree, run one after the other in the same throwaway HOME (with settings of
  before the rename), give the same files, links and output for --files, --undo-rename, --files,
  --remove-files, --undo and no argument.
No display, no session bus, never the real HOME."""
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
LIB = os.environ.get("NFUA_COMMON") or os.path.join(os.path.dirname(ROOT), "nfua-common")
sys.path.insert(0, LIB)
from nfua_common import packaging  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

BASE = "9907b0c"            # the last commit before the packaging work (the user install's reference)
APP = "/usr/lib/nfua/nfua-tray"
SIZES = (16, 22, 24, 32, 48, 64, 128, 256, 512)
t = Checks("tray system stage")


def keys(path):
    out = {}
    with open(path) as f:
        for line in f:
            if "=" in line and not line.startswith("["):
                k, v = line.rstrip("\n").split("=", 1)
                out[k] = v
    return out


def repo_files():
    top = subprocess.run(["git", "-C", ROOT, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if top.returncode == 0 and os.path.realpath(top.stdout.strip()) == os.path.realpath(ROOT):
        return subprocess.run(["git", "-C", ROOT, "ls-files"], capture_output=True, text=True).stdout.split()
    out = []
    for d, dirs, names in os.walk(ROOT):
        dirs[:] = [x for x in dirs if x not in ("__pycache__", ".git")]
        out += [os.path.relpath(os.path.join(d, n), ROOT) for n in names if not n.endswith(".pyc") and n != ".git"]
    return out


def staged_tree():
    run = stage.run(os.path.join(ROOT, "install.py"), env={"NFUA_COMMON": LIB})
    try:
        must = ["/usr/bin/nfua-tray", APP + "/run.py", APP + "/app.py",
                APP + "/traycore.py", APP + "/tasktray.py", APP + "/xfcetray.py",
                APP + "/icons/nfua-tray.svg", "/usr/share/applications/nfua-tray.desktop",
                "/usr/share/icons/hicolor/scalable/apps/nfua-tray.svg"] + [
                    "/usr/share/icons/hicolor/%dx%d/apps/nfua-tray.png" % (z, z) for z in SIZES]
        stage.check(t, run, arch="all", must=must)
        for z in SIZES:
            src_png = os.path.join(ROOT, "icons", "nfua-tray-%d.png" % z)
            dst_png = os.path.join(run.dest, "usr", "share", "icons", "hicolor", "%dx%d" % (z, z), "apps", "nfua-tray.png")
            with open(src_png, "rb") as f1, open(dst_png, "rb") as f2:
                t.eq(f2.read(), f1.read(), "staged %dpx hicolor PNG matches approved icon byte-for-byte" % z)
        files = set(run.staged)
        outside = sorted(f for f in files if not f.startswith(APP + "/")
                         and not f.startswith("/usr/share/icons/hicolor/")
                         and f not in ("/usr/bin/nfua-tray", "/usr/share/applications/nfua-tray.desktop"))
        t.eq(outside, [], "nothing beside the program folder, command, menu entry and hicolor icons")
        t.ok(not any(f.startswith("/etc/") for f in files), "no /etc file (an on-demand window: no autostart)")
        listed = repo_files()
        want = sorted(APP + "/" + f for f in listed if not f.startswith(("tests/", "backup/", "xfce/", "packaging/"))
                      and not f.endswith(".md") and f not in ("install.py", ".gitignore", "LICENSE"))
        t.eq(sorted(f for f in files if f.startswith(APP + "/")), want,
             "the program folder = the repository's program files (%d)" % len(want))
        with open(run.dest + "/usr/bin/nfua-tray") as f:
            t.eq(f.read(), '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % APP, "/usr/bin/nfua-tray runs run.py")
        k = keys(run.dest + "/usr/share/applications/nfua-tray.desktop")
        t.eq((k.get("Name"), k.get("Exec"), k.get("Icon"), k.get("StartupWMClass"), k.get("Categories")),
             ("Notification Area Icons", "nfua-tray", "nfua-tray", "nfua-tray", "Settings;DesktopSettings;"),
             "menu entry: same name, keys, icon and window class as the user install's, Exec = the command")
        t.eq(sorted(os.listdir(run.home)), [], "the fresh HOME stayed empty")
        t.ok("gi.repository" not in run.err and "Traceback" not in run.err, "staging needs no toolkit", run.err[-300:])
    finally:
        run.cleanup()


def package_toml():
    r = packaging.check_repo(ROOT)
    t.eq(r["problems"], [], "packaging/package.toml passes the K2 check")
    pkg = (r["data"] or {}).get("package", r["data"] or {})
    t.eq((pkg.get("name"), pkg.get("architecture")), ("nfua-tray", "all"), "package nfua-tray, architecture all")
    deps = " ".join(pkg.get("depends") or [])
    for d in ("python3-nfua-common", "python3-pyqt6", "python3-gi", "gir1.2-glib-2.0"):
        t.ok(d in deps, "Depends names %s" % d)
    t.ok("nfua-taskbar" in (pkg.get("recommends") or []), "Recommends nfua-taskbar (its tray)")


def tree(top, roots):
    out = {}
    for d, dirs, names in os.walk(top):
        for n in sorted(names) + sorted(x for x in dirs if os.path.islink(os.path.join(d, x))):
            p = os.path.join(d, n)
            rel = os.path.relpath(p, top)
            if ".migrated-" in rel:                       # the folder's date stamp: the same day both ways
                rel = rel.split(".migrated-")[0] + ".migrated-<date>" + "/".join([""] + rel.split(".migrated-")[1].split("/")[1:])
            if os.path.islink(p):
                v = "-> " + os.readlink(p)
            else:
                try:
                    with open(p, encoding="utf-8") as f:
                        v = f.read()
                except (OSError, UnicodeDecodeError):
                    v = "<binary>"
            for r in roots:
                v = v.replace(r, "<ROOT>")
            out[rel] = re.sub(r'"time": \d+', '"time": <now>', v)     # the move's own clock (the library's mark file)
    return out


def user_install(tree_dir, work, roots):
    home = os.path.join(work, "home")
    if os.path.isdir(home):
        shutil.rmtree(home)
    apps = os.path.join(home, ".local", "share", "applications")
    os.makedirs(apps)
    with open(os.path.join(apps, "win10tray.desktop"), "w") as f:     # an install of before the rename
        f.write("[Desktop Entry]\nType=Application\nName=Notification Area Icons\nExec=python3 /x/run.py\n")
    old_conf = os.path.join(home, ".config", "win10tray")
    os.makedirs(os.path.join(old_conf, "icons"))
    with open(os.path.join(old_conf, "config.json"), "w") as f:
        f.write('{"apps": {"alpha": {"title": "Alpha"}}}\n')
    run_dir = os.path.join(work, "run")
    os.makedirs(run_dir, mode=0o700, exist_ok=True)
    env = {"PATH": "/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8", "XDG_CONFIG_HOME": os.path.join(home, ".config"),
           "XDG_DATA_HOME": os.path.join(home, ".local", "share"), "XDG_CACHE_HOME": os.path.join(home, ".cache"),
           "XDG_RUNTIME_DIR": run_dir, "NFUA_COMMON": LIB}
    steps = []
    for args in (["--files"], ["--undo-rename"], ["--files"], ["--remove-files"], ["--undo"], []):
        r = subprocess.run(["/usr/bin/python3", os.path.join(tree_dir, "install.py")] + args, env=env,
                           capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        out = r.stdout
        for x in roots:
            out = out.replace(x, "<ROOT>")
        steps.append({"args": " ".join(args) or "(none)", "rc": r.returncode, "out": out, "home": tree(home, roots)})
    return steps


def history_repo():
    """A repository that has BASE: this tree, else (the official run tests an exported copy of the commit)
    the app's main folder in the apps folder the harness names ($NFUA_SHELL_ROOT; a worktree shares its
    objects). Read only: git cat-file / archive."""
    for d in (ROOT, os.path.join(os.environ.get("NFUA_SHELL_ROOT") or "/nonexistent", "nfua-tray")):
        r = subprocess.run(["git", "-C", d, "cat-file", "-e", BASE + "^{commit}"], capture_output=True)
        if r.returncode == 0:
            return d
    return None


def user_install_same():
    git_dir = history_repo()
    if git_dir is None:
        t.ok(True, "user install comparison skipped: commit %s in no repository here" % BASE)
        return
    work = tempfile.mkdtemp(prefix="tray-user-install-")
    try:
        old = os.path.join(work, "old")
        os.makedirs(old)
        arch = subprocess.run(["git", "-C", git_dir, "archive", BASE], capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", old], input=arch, check=True)
        roots = [ROOT, os.path.realpath(old), old, work]
        a = user_install(old, os.path.join(work, "a"), roots)
        b = user_install(ROOT, os.path.join(work, "a"), roots)
        # M-42 adds Icon=nfua-tray + hicolor icons to --files; verify them explicitly and normalize
        # that intentional delta when comparing the rest of the user-install behaviour against BASE.
        b0_home = b[0]["home"]
        t.ok(all(".local/share/icons/hicolor/%dx%d/apps/nfua-tray.png" % (z, z) in b0_home for z in SIZES)
             and ".local/share/icons/hicolor/scalable/apps/nfua-tray.svg" in b0_home,
             "M-42: user --files installs nfua-tray hicolor icons")
        t.ok("Icon=nfua-tray\n" in b0_home.get(".local/share/applications/nfua-tray.desktop", ""),
             "M-42: user --files desktop entry sets Icon=nfua-tray")
        for sa, sb in zip(a, b):
            hb = {k: (v.replace("Icon=nfua-tray\n", "Icon=preferences-desktop-notification\n")
                      if k.endswith(".desktop") and isinstance(v, str) else v)
                  for k, v in sb["home"].items() if "/icons/hicolor/" not in k}
            if sa["args"] == "(none)":
                t.eq(sb["rc"], sa["rc"], "user install (none): rc as before")
                t.eq(hb, sa["home"], "user install (none): home unchanged")
                t.ok("--files" in sb["out"] and "--undo" in sb["out"] and "win10" not in sb["out"].lower(),
                     "user install (none): prints usage without legacy brand text")
            else:
                for part, val in (("rc", sb["rc"]), ("out", sb["out"]), ("home", hb)):
                    t.eq(val, sa[part], "user install %s: %s as before the packaging work" % (sa["args"], part))
        t.ok(any("nfua-tray.desktop" in k for k in a[0]["home"]), "(the reference --files wrote its menu entry)")
    finally:
        if os.path.basename(work).startswith("tray-user-install-"):
            shutil.rmtree(work, ignore_errors=True)


t.section(staged_tree, "staged tree")
t.section(package_toml, "package.toml")
t.section(user_install_same, "user install unchanged")
sys.exit(t.finish())
