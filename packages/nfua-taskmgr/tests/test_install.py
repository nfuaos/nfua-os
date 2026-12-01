#!/usr/bin/env python3
"""install.py: --help, refused flags, --dry-run changes nothing, and the rename (2026-11-20) in a
temporary HOME: install over an old-name install, a second install, the exact --undo (old names,
old binaries and hotkeys back), --switch, --uninstall --purge.

Never touches the real HOME: install.py runs from a copy of the tree (its build/ = the test build)
with HOME in a temporary folder, the installer's write fence on that folder, and a stand-in
xfconf-query that keeps its values in a file (no bus, no real hotkeys)."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import BIN, ROOT, check, summary  # noqa: E402

FAKE_XFCONF = r'''#!/usr/bin/env python3
# stand-in xfconf-query: values in $FAKE_XFCONF (JSON), every call logged next to it
import json, os, sys
db = os.environ["FAKE_XFCONF"]
a = sys.argv[1:]
open(db + ".log", "a").write(" ".join(a) + "\n")
d = json.load(open(db)) if os.path.exists(db) else {}
p = a[a.index("-p") + 1] if "-p" in a else ""
if "-r" in a:
    d.pop(p, None)
elif "-s" in a:
    if p not in d and "-n" not in a:
        sys.exit(1)
    d[p] = a[a.index("-s") + 1]
else:
    if p not in d:
        sys.exit(1)
    print(d[p])
    sys.exit(0)
json.dump(d, open(db, "w"))
'''
CACHES = ("mimeinfo.cache", "icon-theme.cache")     # written by the desktop / icon cache refreshes


def snapshot(*roots, content=False):
    """Every path under the roots with its size and mtime (or its content hash / link target)."""
    out = {}
    for r in roots:
        for dp, dn, fn in os.walk(r):
            for n in dn + fn:
                p = os.path.join(dp, n)
                try:
                    st = os.lstat(p)
                except OSError:
                    continue
                if not content:
                    out[p] = (st.st_size, st.st_mtime_ns)
                elif os.path.islink(p):
                    out[p] = "-> " + os.readlink(p)
                elif os.path.isfile(p) and n not in CACHES:
                    out[p] = hashlib.sha256(open(p, "rb").read()).hexdigest()
    return out


def main():
    tmp = tempfile.mkdtemp(prefix="w10tm-install.")
    try:
        # the tree install.py runs from: its own files, build/ = the build the tests use
        tree = os.path.join(tmp, "tree")
        os.makedirs(tree)
        for f in ("install.py", "libpath.py", "appicon.py"):
            shutil.copy2(os.path.join(ROOT, f), tree)
        shutil.copytree(os.path.join(ROOT, "icons"), os.path.join(tree, "icons"))
        build = os.path.dirname(os.path.realpath(BIN))
        os.symlink(build, os.path.join(tree, "build"))
        install = os.path.join(tree, "install.py")
        sys.path.insert(0, ROOT)
        import libpath  # noqa: F401  (the library the real install.py would find)

        home = os.path.join(tmp, "home")
        fake = os.path.join(tmp, "bin")
        os.makedirs(home)
        os.makedirs(fake)
        db = os.path.join(tmp, "xfconf.json")
        with open(os.path.join(fake, "xfconf-query"), "w") as f:
            f.write(FAKE_XFCONF)
        os.chmod(os.path.join(fake, "xfconf-query"), 0o755)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_", "XDG_"))}
        env.update(HOME=home, PATH=fake + os.pathsep + env.get("PATH", "/usr/bin:/bin"), FAKE_XFCONF=db,
                   NFUA_COMMON_INSTALL_FENCE=home, NFUA_COMMON=libpath.LIB,
                   NFUA_TASKMGR_INSTANCE="install-test")      # --uninstall asks a running copy to quit: never the real one

        def run(*args):
            p = subprocess.run([sys.executable, install] + list(args), env=env, capture_output=True, text=True, timeout=180)
            return p.returncode, p.stdout, p.stderr

        def keys():
            return json.load(open(db)) if os.path.exists(db) else {}

        def calls():
            return open(db + ".log").read().split("\n") if os.path.exists(db + ".log") else []

        build_before = snapshot(build)
        lb = os.path.join(home, ".local", "bin")
        apps = os.path.join(home, ".local", "share", "applications")
        auto_dir = os.path.join(home, ".config", "autostart")
        hicolor = os.path.join(home, ".local", "share", "icons", "hicolor")
        new_exe, old_exe = os.path.join(lb, "nfua-taskmgr"), os.path.join(lb, "win10taskmgr")
        AX, CSE, OTHER = "/commands/custom/<Alt>x", "/commands/custom/<Primary><Shift>Escape", "/commands/custom/<Alt>q"

        # ---------------------------------------------------------------- command line
        rc, out, err = run("--help")
        check("--help: exit 0 and the usage text", rc == 0 and "--dry-run" in out and "--undo" in out and "--uninstall" in out,
              (rc, out[:200], err[-200:]))
        check("--help builds nothing", "building" not in out and not err, err[-300:])
        for bad in (["--bogus"], ["--dry-run", "--frobnicate"], ["install"], ["--no-build", "-x"]):
            rc, out, err = run(*bad)
            check(f"unknown option refused: {' '.join(bad)}", rc == 2 and "unknown option" in err and "nothing was done" in err and not out, (rc, out, err))
        for bad, why in ((["--purge"], "--purge only goes with --uninstall"), (["--undo", "--purge"], "--purge only goes with --uninstall"),
                         (["--undo", "--switch"], "don't go together"), (["--undo", "--uninstall"], "don't go together"),
                         (["--no-build", "--undo"], "--no-build only goes"), (["--status", "--dry-run"], "--status changes nothing")):
            rc, out, err = run(*bad)
            check(f"refused combination: {' '.join(bad)}", rc == 2 and why in err and not out, (rc, out, err))

        # ---------------------------------------------------------------- an old-name install (before the rename)
        os.makedirs(lb)
        os.makedirs(apps)
        os.makedirs(auto_dir)
        for t in ("win10taskmgr", "win10taskmgr-gpu"):
            with open(os.path.join(lb, t), "w") as f:
                f.write(f"#!/bin/sh\necho old {t}\n")
            os.chmod(os.path.join(lb, t), 0o755)
        open(os.path.join(apps, "win10taskmgr.desktop"), "w").write("[Desktop Entry]\nType=Application\nName=Task Manager\n"
                                                                    f"Exec={old_exe} --show\nIcon=win10taskmgr\n")
        open(os.path.join(auto_dir, "win10taskmgr.desktop"), "w").write(
            f"[Desktop Entry]\nType=Application\nName=Task Manager (kept ready)\nExec={old_exe} --resident\nIcon=win10taskmgr\nHidden=true\n")
        json.dump({AX: old_exe, CSE: old_exe, OTHER: "/usr/bin/other"}, open(db, "w"))
        old_files = snapshot(home, content=True)
        old_keys = keys()

        rc, out, err = run("--no-build", "--dry-run")
        check("--dry-run: exit 0", rc == 0, (rc, err[-300:]))
        check("--dry-run lists the new files",
              all(f"would write {os.path.join(lb, t)}" in out for t in ("nfua-taskmgr", "nfua-taskmgr-gpu"))
              and os.path.join(apps, "nfua-taskmgr.desktop") in out and os.path.join(auto_dir, "nfua-taskmgr.desktop") in out, out)
        check("--dry-run: no old name is made or rewritten (wave 2c)", "would link" not in out and old_exe not in out
              and os.path.join(apps, "win10taskmgr.desktop") not in out, out)
        check("--dry-run lists the hotkeys that follow the rename", f"would set hotkey <Alt>x -> {new_exe}" in out
              and "<Alt>q" not in out, out)
        check("--dry-run says nothing changed", "nothing was built, written or changed" in out, out)
        mid = snapshot(home)
        rc, out, err = run("--switch", "--dry-run")
        check("--switch before the new names are installed: refused, says to install first",
              rc != 0 and "run install.py first" in err, (rc, out[-300:], err[-300:]))
        for args in (["--undo", "--dry-run"], ["--uninstall", "--purge", "--dry-run"]):
            rc, out, err = run(*args)
            check(f"{' '.join(args)}: exit 0", rc == 0, (rc, out[-300:], err[-300:]))
            if args[0] == "--uninstall":
                check("--uninstall --purge --dry-run lists the removals", f"would remove {old_exe}" in out
                      and "would quit the running Task Manager" in out, out)
        check("the dry runs changed nothing in HOME", snapshot(home) == mid, sorted(set(snapshot(home)) ^ set(mid))[:5])
        check("xfconf-query was only read in the dry runs (no -s / -r / -n)",
              calls() and not any(w in c.split() for c in calls() for w in ("-s", "-r", "-n")), calls()[-5:])

        # ---------------------------------------------------------------- the install over it
        rc, out, err = run("--no-build")
        check("install: exit 0", rc == 0, (rc, out[-500:], err[-500:]))
        for t in ("nfua-taskmgr", "nfua-taskmgr-gpu"):
            p = os.path.join(lb, t)
            check(f"installed {t} (executable, not a link)", os.path.isfile(p) and not os.path.islink(p) and os.access(p, os.X_OK))
        v = subprocess.run([new_exe, "--version"], env=dict(env, XDG_RUNTIME_DIR=os.path.join(tmp, "run-v")),   # its HOME: the sandbox
                           capture_output=True, text=True, timeout=30)
        check("the installed program calls itself nfua-taskmgr", "(nfua-taskmgr)" in v.stdout, (v.stdout, v.stderr[-200:]))
        for old in ("win10taskmgr", "win10taskmgr-gpu"):
            p = os.path.join(lb, old)
            check(f"old command {old} left as it was (not made, not rewritten, not removed)",
                  old_files.get(p) == snapshot(lb, content=True).get(p), (old_files.get(p), snapshot(lb, content=True).get(p)))
        launcher = open(os.path.join(apps, "nfua-taskmgr.desktop")).read()
        check("launcher nfua-taskmgr.desktop: new command, icon and window class",
              f"Exec={new_exe} --show\n" in launcher and "Icon=nfua-taskmgr\n" in launcher and "StartupWMClass=nfua-taskmgr\n" in launcher
              and "win10" not in launcher, launcher)
        oldl_path = os.path.join(apps, "win10taskmgr.desktop")
        check("old launcher left as it was", old_files.get(oldl_path) == snapshot(apps, content=True).get(oldl_path))
        auto = open(os.path.join(auto_dir, "nfua-taskmgr.desktop")).read()
        check("login entry moved to nfua-taskmgr.desktop, --resident of the new command",
              f"Exec={new_exe} --resident\n" in auto and "Icon=nfua-taskmgr\n" in auto, auto)
        check("  its off switch (Hidden=true from NFUA Startup) kept", auto.endswith("Hidden=true\n"), auto)
        olda = open(os.path.join(auto_dir, "win10taskmgr.desktop")).read()
        check("old login entry switched off (the kept-ready copy starts once)", "Hidden=true" in olda and "Exec=true" in olda, olda)
        k = keys()
        check("hotkeys Alt+X and Ctrl+Shift+Esc now run the new command", k.get(AX) == new_exe and k.get(CSE) == new_exe, k)
        check("another hotkey is left alone", k.get(OTHER) == "/usr/bin/other", k)
        icons = [os.path.join(hicolor, f"{z}x{z}", "apps", "nfua-taskmgr.png") for z in (16, 22, 24, 32, 48, 64, 96, 128, 256)]
        check("theme icon nfua-taskmgr in hicolor, every size", all(os.path.isfile(p) for p in icons),
              [p for p in icons if not os.path.isfile(p)])

        installed = snapshot(home, content=True)
        rc, out, err = run("--no-build")
        check("a second install: exit 0, same files", rc == 0 and snapshot(home, content=True) == installed,
              (rc, err[-300:], sorted(set(snapshot(home, content=True).items()) ^ set(installed.items()))[:4]))

        # ---------------------------------------------------------------- exact undo: the old names come back
        rc, out, err = run("--undo")
        check("--undo: exit 0", rc == 0, (rc, out[-500:], err[-500:]))
        now = snapshot(home, content=True)
        diff = sorted(p for p in set(now) | set(old_files) if now.get(p) != old_files.get(p)
                      and not os.path.isdir(p) and "/.config/nfua" not in p)
        check("--undo: every file as before the install (old binaries, launcher, login entry)", not diff, diff[:6])
        check("--undo: the new files are gone", not os.path.lexists(new_exe) and not os.path.exists(os.path.join(apps, "nfua-taskmgr.desktop"))
              and not any(os.path.exists(p) for p in icons))
        check("--undo: the hotkeys run the old command again, the other one untouched", keys() == old_keys, (keys(), old_keys))

        # ---------------------------------------------------------------- fresh HOME: nothing made that was not there
        shutil.rmtree(home)
        os.makedirs(home)
        os.remove(db)
        rc, out, err = run("--no-build")
        check("install on a clean HOME: exit 0", rc == 0, (rc, err[-300:]))
        check("  no login entry made (that is --switch)", not os.path.exists(os.path.join(auto_dir, "nfua-taskmgr.desktop"))
              and not os.path.exists(os.path.join(auto_dir, "win10taskmgr.desktop")))
        check("  no hotkey set", not keys(), keys())
        check("  no old name made (win10taskmgr, win10taskmgr-gpu, win10taskmgr.desktop)",
              not any(os.path.lexists(p) for p in (old_exe, os.path.join(lb, "win10taskmgr-gpu"), os.path.join(apps, "win10taskmgr.desktop"))))
        rc, out, err = run("--status")
        check("  --status: a missing old name is no problem (not listed as missing)", rc == 0 and "missing" not in out
              and "win10taskmgr" not in out, out)
        rc, out, err = run("--switch", "--dry-run")
        check("--switch --dry-run lists the hotkeys and the login entry, changes nothing",
              rc == 0 and f"would set hotkey <Alt>x -> {new_exe}" in out and "nfua-taskmgr.desktop" in out
              and not keys() and not os.path.exists(os.path.join(auto_dir, "nfua-taskmgr.desktop")), (rc, out[-400:], err[-300:]))
        rc, out, err = run("--switch")
        check("--switch: hotkeys and login entry", rc == 0 and keys().get(AX) == new_exe and keys().get(CSE) == new_exe
              and os.path.isfile(os.path.join(auto_dir, "nfua-taskmgr.desktop")), (rc, keys(), err[-300:]))
        rc, out, err = run("--undo")
        check("--undo after --switch: hotkeys unset again, nothing left", rc == 0 and not {k: v for k, v in keys().items() if not k.endswith("startup-notify")}
              and not os.path.lexists(new_exe) and not os.path.lexists(old_exe)
              and not os.path.exists(os.path.join(auto_dir, "nfua-taskmgr.desktop")), (rc, keys(), err[-300:]))

        # ---------------------------------------------------------------- --uninstall --purge
        rc, out, err = run("--no-build")
        run("--switch")
        cfg_old = os.path.join(home, ".config", "win10taskmgr")
        os.makedirs(cfg_old)
        open(os.path.join(cfg_old, "config.ini"), "w").write("[x]\n")
        rc, out, err = run("--uninstall", "--purge")
        left = [p for p in snapshot(home) if not os.path.isdir(p) and os.path.basename(p) not in CACHES]
        check("--uninstall --purge: nothing of it left (files, settings)", rc == 0 and not left, (rc, left[:6], err[-300:]))
        check("--uninstall: the hotkeys are unset", not {k: v for k, v in keys().items() if not k.endswith("startup-notify")}, keys())

        # ---------------------------------------------------------------- the rename's clean-up (2026-11-21): folders
        # old folders of before it; the new config folder holds only install.py's state (as on the live system)
        shutil.rmtree(home)
        os.makedirs(home)
        if os.path.exists(db):
            os.remove(db)
        cfg_old, data_old = os.path.join(home, ".config", "win10taskmgr"), os.path.join(home, ".local", "share", "win10taskmgr")
        cfg_new, data_new = os.path.join(home, ".config", "nfua", "taskmgr"), os.path.join(home, ".local", "share", "nfua", "taskmgr")
        os.makedirs(cfg_old)
        os.makedirs(data_old)
        open(os.path.join(cfg_old, "config.ini"), "w").write("[General]\nthemeMode=white\n")
        open(os.path.join(data_old, "apphistory.json"), "w").write('{"apps":[]}')
        rt0 = os.path.join(tmp, "run0")
        os.makedirs(rt0, exist_ok=True)
        for probe in (["--version"], ["--help"], ["--unit-plan"]):
            subprocess.run([BIN, *probe], env={"PATH": "/usr/bin:/bin", "HOME": home, "XDG_RUNTIME_DIR": rt0,
                                              "QT_QPA_PLATFORM": "offscreen"}, capture_output=True, timeout=30)
        check("--version / --help / --unit-plan copy nothing (the copy waits for the folders' first use)",
              not os.path.exists(os.path.join(cfg_new, "config.ini")) and not os.path.exists(data_new), sorted(os.listdir(home)))
        # inside a test the account's real home is never written: old folders under it are not copied
        from harness import REAL_HOME
        guard = tempfile.mkdtemp(prefix="guard.", dir=os.path.join(REAL_HOME, ".cache", "nfua-taskmgr-tests")
                                 if os.path.isdir(os.path.join(REAL_HOME, ".cache", "nfua-taskmgr-tests"))
                                 else os.makedirs(os.path.join(REAL_HOME, ".cache", "nfua-taskmgr-tests"), exist_ok=True)
                                 or os.path.join(REAL_HOME, ".cache", "nfua-taskmgr-tests"))
        try:
            gc, gd = os.path.join(guard, "config"), os.path.join(guard, "data")
            os.makedirs(os.path.join(gc, "win10taskmgr"))
            open(os.path.join(gc, "win10taskmgr", "config.ini"), "w").write("[General]\nthemeMode=white\n")
            r = subprocess.run([BIN, "--get", "themeMode"], env={"PATH": "/usr/bin:/bin", "HOME": home, "XDG_RUNTIME_DIR": rt0,
                                                               "XDG_CONFIG_HOME": gc, "XDG_DATA_HOME": gd, "NFUA_TASKMGR_TEST": "1"},
                               capture_output=True, text=True, timeout=30)
            check("in a test, folders under the real home are never copied (guard)",
                  not os.path.exists(os.path.join(gc, "nfua", "taskmgr", "config.ini")), (r.stdout, r.stderr[-200:]))
        finally:
            if guard.startswith(os.path.join(REAL_HOME, ".cache", "nfua-taskmgr-tests", "guard.")):
                shutil.rmtree(guard)
        rc, out, err = run("--no-build")
        check("install before the app's first start: the old folders are kept (nothing copied yet)",
              rc == 0 and os.path.isdir(cfg_old) and os.path.isdir(data_old) and "kept " + cfg_old in out, (rc, out[-400:], err[-300:]))
        rt = os.path.join(tmp, "run")
        os.makedirs(rt, exist_ok=True)
        app_env = {"PATH": "/usr/bin:/bin", "HOME": home, "XDG_RUNTIME_DIR": rt,
                   "NFUA_TASKMGR_INSTANCE": "install-mig"}
        r = subprocess.run([new_exe, "--get", "themeMode"], env=app_env, capture_output=True, text=True, timeout=30)
        check("the app's start copies the old settings (offline --get reads them from the new folder)",
              r.stdout.strip() == "light" and os.path.isfile(os.path.join(cfg_new, "config.ini")), (r.stdout, r.stderr[-200:]))
        check("  marked .migrated-from, install.py's state file kept, App history copied too",
              os.path.isfile(os.path.join(cfg_new, ".migrated-from")) and os.path.isfile(os.path.join(cfg_new, "install-state.json"))
              and os.path.isfile(os.path.join(data_new, "apphistory.json")), sorted(os.listdir(cfg_new)))
        check("  the old folders are left as they were", open(os.path.join(cfg_old, "config.ini")).read() == "[General]\nthemeMode=white\n")
        check("  the instance socket folder is the new one ($XDG_RUNTIME_DIR/nfua/taskmgr)", os.path.isdir(os.path.join(rt, "nfua", "taskmgr")))
        open(os.path.join(cfg_new, "config.ini"), "w").write("[General]\nthemeMode=dark\n")
        r = subprocess.run([new_exe, "--get", "themeMode"], env=app_env, capture_output=True, text=True, timeout=30)
        check("  copied once: a later start reads the new folder, never the old one again", r.stdout.strip() == "dark", r.stdout)
        rc, out, err = run("--no-build")
        renamed = sorted(n for n in os.listdir(os.path.join(home, ".config")) if n.startswith("win10taskmgr.migrated-"))
        check("install after the copy: the old folders are renamed <old>.migrated-<date>",
              rc == 0 and not os.path.exists(cfg_old) and not os.path.exists(data_old) and len(renamed) == 1, (rc, renamed, out[-300:]))
        rc, out, err = run("--undo")
        check("--undo renames the old folders back", rc == 0 and os.path.isfile(os.path.join(cfg_old, "config.ini"))
              and os.path.isfile(os.path.join(data_old, "apphistory.json"))
              and not any(n.startswith("win10taskmgr.migrated-") for n in os.listdir(os.path.join(home, ".config"))), (rc, out[-400:], err[-300:]))
        check("  and keeps the new settings folder (settings are never deleted)", os.path.isfile(os.path.join(cfg_new, "config.ini")))

        # ---------------------------------------------------------------- the root part: --pmu-helper (old Intel iGPUs)
        real_libexec = "/usr/local/libexec/nfua-taskmgr"
        real_before = snapshot(real_libexec, content=True) if os.path.isdir(real_libexec) else None
        dest = "/usr/local/libexec/nfua-taskmgr/nfua-taskmgr-gpu-pmu"
        manifest = os.path.join(home, ".local", "share", "nfua", "taskmgr", "install-root.json")
        rc, out, err = run("--pmu-helper", "--dry-run")
        check("--pmu-helper on this PC's real state (no i915 card): plans nothing, exit 0",
              rc == 0 and "nothing to install" in out and "would" not in out and not os.path.exists(manifest), (rc, out, err))
        rc, out, err = run("--pmu-helper", "--undo")
        check("--pmu-helper --undo here: nothing installed, nothing to undo", rc == 0 and "nothing to undo" in out, (rc, out, err))
        for bad in (["--pmu-helper", "--switch"], ["--pmu-helper", "--uninstall"], ["--pmu-helper", "--status"]):
            rc, out, err = run(*bad)
            check(f"refused combination: {' '.join(bad)}", rc == 2 and "--pmu-helper goes only with" in err, (rc, out, err))
        froot = os.path.join(tmp, "fakeroot")
        os.makedirs(os.path.join(froot, "sys", "class", "drm", "card0", "device"))
        os.makedirs(os.path.join(froot, "sys", "bus", "pci", "drivers", "amdgpu"))
        os.symlink(os.path.join(froot, "sys", "bus", "pci", "drivers", "amdgpu"),
                   os.path.join(froot, "sys", "class", "drm", "card0", "device", "driver"))
        env["NFUA_TASKMGR_INSTALL_ROOT"] = froot
        before = snapshot(froot, content=True)
        rc, out, err = run("--pmu-helper", "--no-build")
        check("--pmu-helper, a fake root without an i915 card (an AMD one): nothing planned or written",
              rc == 0 and "nothing to install" in out and snapshot(froot, content=True) == before and not os.path.exists(manifest), (rc, out))
        os.makedirs(os.path.join(froot, "sys", "class", "drm", "card1", "device"))
        os.makedirs(os.path.join(froot, "sys", "bus", "pci", "drivers", "i915"))
        os.symlink(os.path.join(froot, "sys", "bus", "pci", "drivers", "i915"),
                   os.path.join(froot, "sys", "class", "drm", "card1", "device", "driver"))
        before = snapshot(froot, content=True)
        rc, out, err = run("--pmu-helper", "--no-build", "--dry-run")
        check("--pmu-helper --dry-run with an i915 card: says the file and the capability, writes nothing",
              rc == 0 and f"would write {dest}" in out and f"would run: setcap cap_perfmon=ep {dest}" in out
              and snapshot(froot, content=True) == before and not os.path.exists(manifest), (rc, out, err))
        rc, out, err = run("--pmu-helper", "--no-build")
        fdest = froot + dest
        helper_bin = os.path.join(build, "nfua-taskmgr-gpu-pmu")
        rec = json.load(open(manifest)) if os.path.exists(manifest) else {}
        check("--pmu-helper (fake root): the helper (stripped build) with mode 755, setcap shown (not run), recorded",
              rc == 0 and os.path.isfile(fdest) and oct(os.stat(fdest).st_mode & 0o777) == "0o755"
              and "setcap cap_perfmon=ep" in out and "(fake root: not run)" in out
              and rec.get("sha256") == hashlib.sha256(open(fdest, "rb").read()).hexdigest() and rec.get("cap") == "cap_perfmon=ep"
              and rec.get("backup") is None and os.path.getsize(fdest) <= os.path.getsize(helper_bin), (rc, out, err, rec))
        rc, out, err = run("--pmu-helper", "--undo", "--dry-run")
        check("--pmu-helper --undo --dry-run: removes nothing", rc == 0 and f"would remove {dest}" in out and os.path.isfile(fdest)
              and os.path.exists(manifest), (rc, out, err))
        rc, out, err = run("--pmu-helper", "--undo")
        check("--pmu-helper --undo: the file, its folder and the record are gone",
              rc == 0 and not os.path.exists(fdest) and not os.path.exists(os.path.dirname(fdest)) and not os.path.exists(manifest),
              (rc, out, err))
        os.makedirs(os.path.dirname(fdest))
        open(fdest, "w").write("#!/bin/sh\necho someone else's\n")
        rc, out, err = run("--pmu-helper", "--no-build")
        backups = os.listdir(froot + "/var/backups/nfua-taskmgr-pmu") if os.path.isdir(froot + "/var/backups/nfua-taskmgr-pmu") else []
        check("--pmu-helper over a file it did not install: that file is backed up first",
              rc == 0 and len(backups) == 1 and "someone else's" in open(froot + "/var/backups/nfua-taskmgr-pmu/" + backups[0]).read()
              and "someone else's" not in open(fdest, errors="replace").read(), (rc, out, backups))
        rc, out, err = run("--pmu-helper", "--undo")
        check("--pmu-helper --undo: the backed-up file is back", rc == 0 and "someone else's" in open(fdest).read()
              and not os.path.exists(manifest), (rc, out, err))
        # setcap fails (stand-in): no half-installed helper is left, a file backed up just now is back
        failcap = os.path.join(fake, "failing-setcap")
        with open(failcap, "w") as f:
            f.write("#!/bin/sh\necho \"$@\" >> \"$0.log\"\nexit 1\n")
        os.chmod(failcap, 0o755)
        env["NFUA_TASKMGR_INSTALL_ROOTCMD"] = failcap
        os.remove(fdest)                                   # the foreign file is back from the undo above
        rc, out, err = run("--pmu-helper", "--no-build")
        ran = open(failcap + ".log").read() if os.path.exists(failcap + ".log") else ""
        check("--pmu-helper, setcap fails: exit 1, the file without its capability is removed, nothing recorded",
              rc == 1 and "setcap failed" in err and f"cap_perfmon=ep {fdest}" in ran and not os.path.lexists(fdest)
              and not os.path.exists(manifest), (rc, out, err, ran))
        open(fdest, "w").write("#!/bin/sh\necho someone else's\n")
        nb = len(os.listdir(froot + "/var/backups/nfua-taskmgr-pmu"))
        rc, out, err = run("--pmu-helper", "--no-build")
        check("--pmu-helper over a foreign file, setcap fails: that file is back as it was, nothing recorded",
              rc == 1 and os.path.isfile(fdest) and open(fdest).read() == "#!/bin/sh\necho someone else's\n"
              and len(os.listdir(froot + "/var/backups/nfua-taskmgr-pmu")) == nb + 1 and not os.path.exists(manifest),
              (rc, out, err))
        del env["NFUA_TASKMGR_INSTALL_ROOTCMD"]
        rc, out, err = run("--pmu-helper", "--no-build", "--dry-run")
        check("--pmu-helper: the setcap stand-in is never used without NFUA_TASKMGR_INSTALL_ROOTCMD",
              rc == 0 and "stand-in" not in out, (rc, out))
        # the package's helper is there (dpkg owns /usr/libexec/nfua/nfua-taskmgr-gpu-pmu): never a second copy
        pkg = froot + "/usr/libexec/nfua/nfua-taskmgr-gpu-pmu"
        os.makedirs(os.path.dirname(pkg))
        open(pkg, "w").write("#!/bin/sh\necho packaged\n")
        before = snapshot(froot, content=True)
        for extra in ((), ("--dry-run",)):
            rc, out, err = run("--pmu-helper", "--no-build", *extra)
            check("--pmu-helper %s with the packaged helper there: refused (exit 2), nothing written or recorded"
                  % " ".join(extra), rc == 2 and "package already has the PMU helper" in err and "would" not in out
                  and snapshot(froot, content=True) == before and not os.path.exists(manifest), (rc, out, err))
        os.remove(pkg)
        os.rmdir(os.path.dirname(pkg))

        # a parent of the run is a Claude session (sudo or env -u drops CLAUDE* from the run itself)
        me = os.getuid()
        fproc = os.path.join(tmp, "fakeproc")

        def proc(pid, uid, ppid, environ=None, comm="sh"):
            d = os.path.join(fproc, str(pid))
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "status"), "w") as f:
                f.write(f"Name:\t{comm}\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\nPPid:\t{ppid}\n")
            with open(os.path.join(d, "comm"), "w") as f:
                f.write(comm + "\n")
            if environ is not None:
                with open(os.path.join(d, "environ"), "wb") as f:
                    f.write(environ)
        proc(300, me, 200, b"HOME=/h\0PATH=/bin\0")            # the terminal's shell
        proc(200, 0, 100)                                       # a root process (sudo, the display manager): environ not readable
        proc(100, me, 1, b"HOME=/h\0CLAUDE_STANDIN=1\0", "agent")   # a Claude session of this account above it
        proc(401, me, 200, b"HOME=/h\0")
        proc(102, me, 1, b"HOME=/h\0ANTIGRAVITY_AGENT=1\0", "agy-agent")
        proc(202, 0, 102)
        proc(302, me, 202, b"HOME=/h\0")
        proc(103, me, 1, b"HOME=/h\0AGY_SESSION=1\0", "agy-session")
        proc(203, 0, 103)
        proc(303, me, 203, b"HOME=/h\0")
        proc(500, me, 1, b"HOME=/h\0")
        proc(201, 0, 500)
        proc(301, me, 201, b"PATH=/bin\0")                      # a clean chain through a root process
        proc(600, me, 500)                                      # own process, environ unreadable
        proc(700, me, 701, b"A=1\0")
        proc(701, me, 700, b"A=1\0")                            # a loop
        proc(800, me, 0, b"A=1\0")                              # bad PPid 0 (must fail closed)
        for i in range(1000, 1140):                              # 140 parents deep, all clean
            proc(i, me, i - 1 if i > 1000 else 1, b"A=1\0")
        probe = (
            "import importlib.util, json, sys\n"
            "spec = importlib.util.spec_from_file_location('inst', sys.argv[1])\n"
            "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
            "fp = sys.argv[2]\n"
            "out = {str(p): m.automation_ancestor_problem(fp, p, %d) for p in (300, 301, 302, 303, 600, 700, 800, 0, -1, 1100, 1139)}\n"
            "out['bad_type'] = m.automation_ancestor_problem(fp, False, %d)\n"
            "out['refusal'] = m.pmu_refusal(False, fp, 300)\n"
            "out['refusal_clean'] = m.pmu_refusal(False, fp, 301)\n"
            "out['real_parent'] = m.automation_ancestor_problem()\n"
            "print(json.dumps(out))\n" % (me, me))
        # the probe runs below a shell that carries a CLAUDE* variable and drops it for its child
        penv = {k: v for k, v in env.items() if k != "NFUA_TASKMGR_INSTALL_ROOT"}
        penv["CLAUDE_STANDIN_PARENT"] = "1"
        p = subprocess.run(["sh", "-c", 'env -u CLAUDE_STANDIN_PARENT "$@"; :', "sh", sys.executable, "-c", probe, install, fproc],
                           env=penv, capture_output=True, text=True, timeout=60)
        try:
            res = json.loads(p.stdout)
        except ValueError:
            res = {}
        check("ancestor walk: a Claude session above a root process is found (parent 100 has CLAUDE_STANDIN)",
              res.get("300", "").startswith("parent 100 (agent) has CLAUDE_STANDIN"), (res, p.stderr[-500:]))
        check("ancestor walk: ANTIGRAVITY_* and AGY_* ancestors are found too",
              res.get("302", "").startswith("parent 102 (agy-agent) has ANTIGRAVITY_AGENT")
              and res.get("303", "").startswith("parent 103 (agy-session) has AGY_SESSION"), (res.get("302"), res.get("303")))
        check("ancestor walk: a clean chain through a root process passes", res.get("301") == "", res.get("301"))
        check("ancestor walk: an own parent whose environ cannot be read refuses (fail closed)",
              "environ" in res.get("600", "") and "fail closed" in res.get("600", ""), res.get("600"))
        check("ancestor walk: a loop refuses", "loops" in res.get("700", ""), res.get("700"))
        check("ancestor walk: pid<=0 / PPid<=0 / bool fail closed",
              all("fail closed" in res.get(k, "") for k in ("800", "0", "-1", "bad_type")),
              {k: res.get(k) for k in ("800", "0", "-1", "bad_type")})
        # install.py --uninstall in an agent session must refuse BEFORE calling quit_running()
        from harness import REAL_HOME
        qprobe = (
            "import importlib.util, os, sys\n"
            "spec = importlib.util.spec_from_file_location('inst', sys.argv[1])\n"
            "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
            "called = []\n"
            "m.quit_running = lambda: called.append('quit')\n"
            "rc = 0\n"
            "try:\n"
            "    m.uninstall(set())\n"
            "except SystemExit as e:\n"
            "    rc = e.code\n"
            "print(rc, len(called))\n")
        for marker in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
            qenv = {"HOME": REAL_HOME, "XDG_CONFIG_HOME": os.path.join(tmp, "qcfg"), "PATH": env["PATH"], marker: "1"}
            if env.get("NFUA_COMMON"):
                qenv["NFUA_COMMON"] = env["NFUA_COMMON"]
            qp = subprocess.run([sys.executable, "-c", qprobe, install], env=qenv, capture_output=True, text=True, timeout=30)
            check(f"--uninstall under {marker} on real HOME: refuses (exit 3) before quit_running()",
                  qp.stdout.strip() == "3 0", (qp.stdout, qp.stderr))
        check("ancestor walk: 101 parents pass, 140 (over the 128 limit) refuse (fail closed)",
              res.get("1100") == "" and "more than 128 parents" in res.get("1139", ""), (res.get("1100"), res.get("1139")))
        check("pmu_refusal: refuses a real run below an automation session although the run has no automation vars itself",
              "automation session (parent 100" in (res.get("refusal") or ""), res.get("refusal"))
        check("pmu_refusal: a clean chain gets to the next gate (test HOME / harness), not the automation one",
              "automation" not in (res.get("refusal_clean") or "") and "test harness" in (res.get("refusal_clean") or ""),
              res.get("refusal_clean"))
        check("ancestor walk on the real /proc: the parent shell's CLAUDE* variable is found (the run's own has none)",
              "CLAUDE_STANDIN_PARENT" in res.get("real_parent", ""), res.get("real_parent"))

        del env["NFUA_TASKMGR_INSTALL_ROOT"]
        check("--pmu-helper tests: the real /usr/local/libexec/nfua-taskmgr unchanged",
              (snapshot(real_libexec, content=True) if os.path.isdir(real_libexec) else None) == real_before, real_libexec)

        check("build/ untouched (no build ran)", snapshot(build) == build_before)
    finally:
        if tmp.startswith(tempfile.gettempdir() + os.sep + "w10tm-install."):
            shutil.rmtree(tmp)
    return summary("install")


if __name__ == "__main__":
    sys.exit(main())
