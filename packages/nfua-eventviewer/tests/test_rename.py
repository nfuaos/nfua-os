#!/usr/bin/env python3
"""The rename (phase 2b), all in a private HOME tree: one-time copy of the old settings / state /
cache to the new folders, a second start that copies nothing, test overrides that skip the copy, a
real `watcher.py --status` start on top of an old watcher.json, the old watcher's lock file found
and honoured, and the installer (new names, old names as redirects, exact undo).

Run through tests/all.sh (shared harness).
"""
import os as _os
import sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
import libpath  # noqa: E402,F401  (the shared library)
from nfua_common.testing import offscreen as _offscreen  # noqa: E402
_offscreen.setup(app="nfua-eventviewer")   # Qt offscreen, forced; throwaway HOME: never :0

import fcntl  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402
import os  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
FAIL = []
N = [0]
OVERRIDES = ("NFUA_EVENTVIEWER_CONFIG", "NFUA_EVENTVIEWER_WATCHER_CONFIG", "NFUA_EVENTVIEWER_DATA")


def check(c, m):
    N[0] += 1
    print(("ok   " if c else "FAIL ") + m)
    if not c:
        FAIL.append(m)


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def write(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(s)


def env_for(home):
    env = {k: v for k, v in os.environ.items()
           if k not in OVERRIDES + ("DISPLAY", "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER")}
    env.update(HOME=home, XDG_CONFIG_HOME=home + "/.config", XDG_CACHE_HOME=home + "/.cache",
               XDG_DATA_HOME=home + "/.local/share", XDG_STATE_HOME=home + "/.local/state",
               QT_QPA_PLATFORM="offscreen", XDG_RUNTIME_DIR=home + "/run")
    os.makedirs(env["XDG_RUNTIME_DIR"], mode=0o700, exist_ok=True)
    return env


def main():
    base = tempfile.mkdtemp(prefix="evtv-rename-", dir=os.environ.get("TMPDIR"))
    home = os.path.join(base, "home")
    apps_dir = os.path.join(base, "apps")
    os.makedirs(home)
    old = "win10eventviewer"
    old_auto = old + "-watcher"
    write(os.path.join(apps_dir, "nfua-shell", "legacy-names.txt"), f"folder nfua-eventviewer {old}\n")
    env = env_for(home)
    env["NFUA_APPS_DIR"] = apps_dir
    cfg, dat, cac = home + "/.config", home + "/.local/share", home + "/.cache"
    import oldnames
    write(f"{cfg}/{old}/watcher.json", json.dumps({"dedup_minutes": 33, "secret_files": ["~/token"]}))
    write(f"{cfg}/{old}/config.json", json.dumps({"last_log": "kernel"}))
    write(f"{dat}/{old}/watcher-state.json", json.dumps({"xfce_tray_shown": True}))
    write(f"{cac}/{old}/watcher-error.log", "old log")

    # 1. the copy itself, through the module, with this test's environment
    r = oldnames.migrate(env)
    check(all(r[k]["done"] and r[k]["why"] == "copied" for k in ("config", "data", "cache")), f"first start copies config, data, cache: {r}")
    check(read(f"{cfg}/nfua/eventviewer/watcher.json") == read(f"{cfg}/{old}/watcher.json"), "watcher.json copied byte-identical")
    check(json.loads(read(f"{cfg}/nfua/eventviewer/config.json")) == {"last_log": "kernel"}, "viewer settings copied")
    check(json.loads(read(f"{dat}/nfua/eventviewer/watcher-state.json")) == {"xfce_tray_shown": True}, "watcher state copied")
    check(read(f"{cac}/nfua/eventviewer/watcher-error.log") == "old log", "error log copied")
    check(os.path.isfile(f"{cfg}/{old}/watcher.json"), "old settings stay in place (copy, not move)")
    write(f"{cfg}/nfua/eventviewer/watcher.json", json.dumps({"dedup_minutes": 44}))
    r2 = oldnames.migrate(env)
    check(all(not r2[k]["done"] and r2[k]["why"] == "new exists" for k in r2), f"second start copies nothing: {r2}")
    check(json.loads(read(f"{cfg}/nfua/eventviewer/watcher.json")) == {"dedup_minutes": 44}, "second start keeps the new settings")
    check(oldnames.migrate(dict(env, NFUA_EVENTVIEWER_DATA="/x")) == {}, "a test override skips the copy")

    # 2. a real start: watcher.py --status on a fresh account with only the old files
    for kind_dir in (cfg, dat, cac):
        p = os.path.join(kind_dir, "nfua")
        if p.startswith(home + os.sep) and os.path.isdir(p):
            shutil.rmtree(p)
    out = subprocess.run([sys.executable, os.path.join(ROOT, "watcher.py"), "--status"], env=env,
                         capture_output=True, text=True, timeout=60)
    st = json.loads(out.stdout) if out.returncode == 0 and out.stdout.strip().startswith("{") else {}
    check(st.get("app") == "nfua-eventviewer-watcher", f"--status runs, app {st.get('app')} rc {out.returncode} {out.stderr[-200:]}")
    check(str(st.get("config", "")).endswith("/nfua/eventviewer/watcher.json"), f"settings file {st.get('config')}")
    vals = st.get("settings") or st.get("values") or st
    check("33" in json.dumps(vals), "the old dedup_minutes (33) is in force after the copy")
    check(os.path.isfile(f"{cfg}/nfua/eventviewer/watcher.json"), "--status copied the old settings to the new place")

    # 3. the old build's lock: found, and a new watcher refuses to start while it is held
    old_lock = f"{dat}/{old}/watcher.lock"
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "watcher.py"])
    try:
        write(old_lock, str(sleeper.pid))
        probe = ("import sys; sys.path.insert(0, %r); import watchercli; print(watchercli.watcher_pids())" % ROOT)
        got = subprocess.run([sys.executable, "-c", probe], env=env, capture_output=True, text=True, timeout=30)
        check(str(sleeper.pid) in got.stdout, f"--quit / --restart find a watcher of the old build by its lock: {got.stdout.strip()} {got.stderr[-200:]}")
        with open(old_lock, "a+") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run = subprocess.run([sys.executable, os.path.join(ROOT, "watcher.py")], env=env,
                                 capture_output=True, text=True, timeout=60)
            check(run.returncode == 0 and "Traceback" not in run.stderr,
                  f"a new watcher leaves at once while the old one holds its lock (rc {run.returncode})")
    finally:
        sleeper.kill()
        sleeper.wait()

    # 4. installer: new names only (wave 2c: old names are never created), exact undo
    bin_, apps, auto = home + "/.local/bin", dat + "/applications", cfg + "/autostart"
    for d in (bin_, apps, auto):
        os.makedirs(d, exist_ok=True)
    old_desktop = "[Desktop Entry]\nName=old viewer\n"
    old_auto_txt = "[Desktop Entry]\nName=old watcher\nExec=/nonexistent/watcher.py\n"
    write(f"{apps}/{old}.desktop", old_desktop)
    write(f"{auto}/{old_auto}.desktop", old_auto_txt)
    ienv = dict(env, NFUA_COMMON_INSTALL_FENCE=home)
    ins = [sys.executable, os.path.join(ROOT, "install.py")]
    r = subprocess.run(ins, env=ienv, capture_output=True, text=True, timeout=120)
    check(r.returncode == 0, f"install exits 0 ({r.returncode}) {r.stderr[-300:]}")
    launcher = f"{bin_}/nfua-eventviewer"
    check(os.access(launcher, os.X_OK) and "eventviewer.py" in read(launcher), "launcher nfua-eventviewer starts eventviewer.py")
    d = read(f"{apps}/nfua-eventviewer.desktop")
    check("StartupWMClass=nfua-eventviewer" in d and f"Exec={launcher}" in d and "Name=Event Viewer" in d,
          "menu entry nfua-eventviewer.desktop names the new command and window class")
    a = read(f"{auto}/nfua-eventviewer-watcher.desktop")
    check("watcher.py" in a and "Hidden" not in a, "autostart nfua-eventviewer-watcher.desktop starts the watcher")
    check(not os.path.lexists(f"{bin_}/{old}"), "no old command link is created")
    check(read(f"{apps}/{old}.desktop") == old_desktop, "an old menu entry found is left alone (not rewritten)")
    check(read(f"{auto}/{old_auto}.desktop") == old_auto_txt, "an old autostart entry found is left alone")
    made = [n for dd in (bin_, apps, auto) for n in os.listdir(dd) if "win10" in n or "win7" in n]
    check(sorted(made) == sorted([f"{old}.desktop", f"{old_auto}.desktop"]), f"no other old name created: {made}")
    check(os.path.isfile(f"{dat}/icons/hicolor/48x48/apps/nfua-eventviewer.png"), "icon of slot eventviewer.app installed")
    r = subprocess.run(ins + ["--status"], env=ienv, capture_output=True, text=True, timeout=60)
    check(r.returncode == 0 and "win10" not in r.stdout, f"--status: all installed, no old names {r.stdout[-200:]}")
    r = subprocess.run(ins + ["--undo"], env=ienv, capture_output=True, text=True, timeout=60)
    check(r.returncode == 0 and not os.path.exists(launcher), "undo removes the new launcher")
    check(read(f"{apps}/{old}.desktop") == old_desktop, "undo leaves the old menu entry as it was")
    check(read(f"{auto}/{old_auto}.desktop") == old_auto_txt, "undo leaves the old autostart entry as it was")
    check(not os.path.exists(f"{auto}/nfua-eventviewer-watcher.desktop"), "undo removes the new autostart entry")

    # 5. upgrade over a version that made the old names, after the clean-up moved them out
    state = f"{cfg}/nfua/eventviewer/install-state.json"
    old_link = f"{bin_}/{old}"
    os.makedirs(os.path.dirname(state), exist_ok=True)
    with open(state, "w") as f:
        json.dump({"files": {
            old_link: {"before": {"kind": "absent"}, "ours": "link:" + launcher},
            f"{apps}/{old}.desktop": {"before": {"kind": "text", "text": old_desktop, "mode": 0o644}, "ours": "x"},
        }}, f)
    os.unlink(f"{apps}/{old}.desktop")               # moved out by the clean-up
    r = subprocess.run(ins, env=ienv, capture_output=True, text=True, timeout=120)
    check(r.returncode == 0, f"re-install over an old state exits 0 {r.stderr[-300:]}")
    check(not os.path.lexists(old_link) and not os.path.lexists(f"{apps}/{old}.desktop"),
          "re-install does not bring back the moved-out old link / menu entry")
    r = subprocess.run(ins + ["--status"], env=ienv, capture_output=True, text=True, timeout=60)
    check(r.returncode == 0 and "moved out" in r.stdout and "missing" not in r.stdout,
          f"--status: a moved-out old name is not a problem {r.stdout[-300:]}")
    os.symlink(launcher, old_link)                   # an old link still there: left alone
    r = subprocess.run(ins, env=ienv, capture_output=True, text=True, timeout=120)
    check(os.path.islink(old_link), "an old link still in place is left alone")
    os.unlink(old_link)
    r = subprocess.run(ins + ["--undo"], env=ienv, capture_output=True, text=True, timeout=60)
    check(r.returncode == 0 and read(f"{apps}/{old}.desktop") == old_desktop,
          f"undo still restores the state before the rename {r.stderr[-200:]}")
    check(not os.path.lexists(old_link) and not os.path.exists(launcher), "undo: no old link (there was none), launcher gone")
    print(f"rename: {N[0] - len(FAIL)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
