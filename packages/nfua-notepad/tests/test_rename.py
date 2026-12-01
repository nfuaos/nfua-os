"""The rename (phase 2b): one-time copy of the old settings / sessions / cache to the new folders,
a second start that changes nothing, a real `--status` start on top of an old settings file, and the
installer (new names, old names as redirects, exact undo) in a throwaway HOME.

Run through tests/run_all.sh (throwaway HOME, harness).
"""
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

FAIL = []
N = [0]


def check(c, m):
    N[0] += 1
    if not c:
        FAIL.append(m)
        print("FAIL:", m)


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def write(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(s)


def main():
    base_dir = C.fresh_dir("rename")
    home = os.path.join(base_dir, "home")        # private tree: other suites already used the HOME's nfua folders
    apps_dir = os.path.join(base_dir, "apps")
    os.makedirs(home)
    old = "win10notepad"
    write(os.path.join(apps_dir, "nfua-shell", "legacy-names.txt"), f"folder nfua-notepad {old}\n")
    penv = dict(os.environ, HOME=home, XDG_CONFIG_HOME=home + "/.config", XDG_CACHE_HOME=home + "/.cache",
                XDG_DATA_HOME=home + "/.local/share", XDG_STATE_HOME=home + "/.local/state",
                NFUA_APPS_DIR=apps_dir)
    cfg, dat, cac = (os.path.join(home, ".config"), os.path.join(home, ".local/share"), os.path.join(home, ".cache"))
    import oldnames
    write(os.path.join(cfg, old, "settings.json"), json.dumps({"zoom": 130, "wrap": True}))
    write(os.path.join(dat, old, "sessions", "a", "meta"), "entry")
    write(os.path.join(cac, old, "recovered", "doc.txt"), "unsaved")
    r = oldnames.migrate(penv)
    check(all(r[k]["done"] and r[k]["why"] == "copied" for k in ("config", "data", "cache")), f"first start copies all three: {r}")
    check(read(os.path.join(cfg, "nfua/notepad/settings.json")) == read(os.path.join(cfg, old, "settings.json")), "settings copied byte-identical")
    check(read(os.path.join(dat, "nfua/notepad/sessions/a/meta")) == "entry", "sessions copied")
    check(read(os.path.join(cac, "nfua/notepad/recovered/doc.txt")) == "unsaved", "recovered text copied")
    check(os.path.isfile(os.path.join(cfg, old, "settings.json")), "old settings stay in place (copy, not move)")
    write(os.path.join(cfg, "nfua/notepad/settings.json"), json.dumps({"zoom": 150}))
    r2 = oldnames.migrate(penv)
    check(all(not r2[k]["done"] and r2[k]["why"] == "new exists" for k in r2), f"second start copies nothing: {r2}")
    check(json.loads(read(os.path.join(cfg, "nfua/notepad/settings.json"))) == {"zoom": 150}, "second start keeps the new settings")

    # a real start (--status) reads the migrated file of a fresh account
    for p in (os.path.join(cfg, "nfua"), os.path.join(dat, "nfua"), os.path.join(cac, "nfua")):
        if p.startswith(home + os.sep):
            shutil.rmtree(p)
    env = {k: v for k, v in penv.items() if k not in ("DISPLAY", "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER",
                                                           "NFUA_NOTEPAD_SETTINGS", "NFUA_NOTEPAD_SESSIONS", "NFUA_NOTEPAD_RUNDIR")}
    env.update(QT_QPA_PLATFORM="offscreen", XDG_RUNTIME_DIR=os.path.join(home, "run"))
    os.makedirs(env["XDG_RUNTIME_DIR"], mode=0o700, exist_ok=True)
    out = subprocess.run([sys.executable, os.path.join(C.ROOT, "notepad.py"), "--status"], env=env, capture_output=True, text=True, timeout=30)
    st = json.loads(out.stdout) if out.returncode == 0 else {}
    check(out.returncode == 0 and st.get("app") == "nfua-notepad", f"--status runs, app name {st.get('app')}")
    check(st.get("settings_file", "").endswith("/nfua/notepad/settings.json"), f"settings file {st.get('settings_file')}")
    check(os.path.isfile(os.path.join(cfg, "nfua/notepad/settings.json")), "start copied the old settings to the new place")

    # installer in the throwaway HOME: new names, old names redirect, undo is exact
    bin_ = os.path.join(home, ".local/bin")
    apps = os.path.join(home, ".local/share/applications")
    os.makedirs(bin_, exist_ok=True)
    os.makedirs(apps, exist_ok=True)
    os.symlink("/nonexistent/old-notepad.py", os.path.join(bin_, "notepad"))
    write(os.path.join(apps, old + ".desktop"), "[Desktop Entry]\nName=old\n")
    ienv = dict(env, NFUA_COMMON_INSTALL_FENCE=home)
    ins = [sys.executable, os.path.join(C.ROOT, "install.py")]
    r = subprocess.run(ins, env=ienv, capture_output=True, text=True, timeout=120)
    check(r.returncode == 0, f"install exits 0 ({r.returncode}) {r.stderr[-300:]}")
    check(os.access(os.path.join(bin_, "nfua-notepad"), os.X_OK), "launcher nfua-notepad installed")
    d = read(os.path.join(apps, "nfua-notepad.desktop"))
    check("StartupWMClass=nfua-notepad" in d and "Exec=" + os.path.join(bin_, "nfua-notepad") + " %F" in d, "desktop entry names the new command / class")
    check(os.readlink(os.path.join(bin_, "notepad")) == "/nonexistent/old-notepad.py", "an old command link already there is left alone, not recreated")
    check(read(os.path.join(apps, old + ".desktop")) == "[Desktop Entry]\nName=old\n" and not os.path.lexists(os.path.join(bin_, "win10notepad")), "installer leaves the old menu entry alone and creates no old command")
    check(os.path.isfile(os.path.join(home, ".local/share/icons/hicolor/48x48/apps/nfua-notepad.png")), "icon of slot notepad.app drawn")
    r = subprocess.run(ins + ["--status"], env=ienv, capture_output=True, text=True, timeout=60)
    check(r.returncode == 0, f"--status all installed: {r.stdout[-200:]}")
    r = subprocess.run(ins + ["--undo"], env=ienv, capture_output=True, text=True, timeout=60)
    check(r.returncode == 0 and not os.path.exists(os.path.join(bin_, "nfua-notepad")), "undo removes the new launcher")
    check(os.readlink(os.path.join(bin_, "notepad")) == "/nonexistent/old-notepad.py", "undo restores the old command link")
    check(read(os.path.join(apps, old + ".desktop")) == "[Desktop Entry]\nName=old\n", "undo restores the old menu entry")
    print(f"rename: {N[0] - len(FAIL)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
