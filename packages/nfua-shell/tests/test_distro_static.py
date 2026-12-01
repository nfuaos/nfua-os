#!/usr/bin/env python3
"""M-77 packaged-distro --doctor / --status + M-67/M-68 <1 s pre-test static gate (throwaway folders only)."""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import nfua_shell as S  # noqa: E402

fails = total = 0


def check(name, cond, detail=""):
    global fails, total
    total += 1
    if not cond:
        fails += 1
    print("%s %s%s" % ("PASS" if cond else "FAIL", name, "" if cond else "  (%s)" % (detail,)))


def exe(path, text="#!/bin/sh\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path


# ---------------------------------------------------------------------------- M-77 packaged distro checks
with tempfile.TemporaryDirectory(prefix="nfua-m77-") as w:
    home = os.path.join(w, "home")
    pkg = os.path.join(w, "usr-lib-nfua")
    sysbin = os.path.join(w, "usr-bin")
    xdg = os.path.join(w, "etc-xdg")
    nfua_auto = os.path.join(w, "etc-xdg-nfua", "autostart")
    apps_dir = os.path.join(w, "no-dev-apps")
    mime_sys = os.path.join(w, "nfua-mimeapps.list")
    for d in (home, os.path.join(home, ".config"), pkg, sysbin, os.path.join(xdg, "autostart"), nfua_auto, apps_dir):
        os.makedirs(d, exist_ok=True)

    saved = (S.HOME, S.AUTOSTART, S.ROOT, S.PACKAGED_ROOT, S.SYSTEM_BIN, S._REAL_DISPLAYS,
             os.environ.get("HOME"), os.environ.get("XDG_CONFIG_DIRS"),
             os.environ.get("NFUA_SHELL_NFUA_AUTOSTART"), os.environ.get("NFUA_SHELL_SYSTEM_MIMEAPPS"),
             os.environ.get("DISPLAY"))
    S.HOME, S.AUTOSTART, S.ROOT = home, os.path.join(home, ".config", "autostart"), apps_dir
    S.PACKAGED_ROOT, S.SYSTEM_BIN = pkg, (sysbin,)
    S._REAL_DISPLAYS = (":0",)
    os.environ["HOME"] = home
    os.environ["XDG_CONFIG_DIRS"] = xdg
    os.environ["NFUA_SHELL_NFUA_AUTOSTART"] = nfua_auto
    os.environ["NFUA_SHELL_SYSTEM_MIMEAPPS"] = mime_sys
    os.environ.pop("DISPLAY", None)
    try:
        # 1. status_env fills DISPLAY from real_displays when unset (SSH case)
        check("status_env fills DISPLAY when unset", S.status_env().get("DISPLAY") == ":0", S.status_env())

        # 2. system_autostart_dirs includes xdg-nfua/autostart
        check("system_autostart_dirs includes xdg-nfua/autostart",
              nfua_auto in S.system_autostart_dirs(), S.system_autostart_dirs())

        # 3. packaged taskmgr binary matches packaged_script in find_procs
        tm_bin = exe(os.path.join(pkg, "nfua-taskmgr", "nfua-taskmgr"), "#!/bin/sh\n")
        exe(os.path.join(sysbin, "nfua-taskmgr"), "#!/bin/sh\nexec %s \"$@\"\n" % tm_bin)
        with open(os.path.join(nfua_auto, "nfua-taskmgr.desktop"), "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=Task Manager\nExec=%s/nfua-taskmgr --resident\nOnlyShowIn=XFCE;\n" % sysbin)
        tm_app = {
            "id": "taskmgr", "name": "Task Manager", "dir": "nfua-taskmgr", "kind": "resident",
            "launcher": "nfua-taskmgr", "autostart": ["nfua-taskmgr.desktop"],
            "path": os.path.join(pkg, "nfua-taskmgr"),
            "procs": [{"script": "~/.local/bin/nfua-taskmgr", "packaged_script": "nfua-taskmgr/nfua-taskmgr", "role": "main"}],
        }
        fake_table = [{"pid": 999999, "files": {os.path.realpath(tm_bin)}, "argv": [tm_bin, "--resident"],
                       "rss": 1024 * 1024, "started": 1.0}]
        orig_is_live = S.is_live
        S.is_live = lambda _pid: True
        try:
            live, tests = S.find_procs(tm_app, fake_table)
        finally:
            S.is_live = orig_is_live
        check("taskmgr packaged binary matches packaged_script in find_procs",
              len(live) == 1 and live[0]["pid"] == 999999 and tests == 0, (live, tests))

        # 4. optional uninstalled app vs installed app in doctor_checks(installed=True) & app_status
        opt_app = {
            "id": "phonelink", "name": "Phone Link", "dir": "nfua-phonelink", "kind": "resident",
            "launcher": "nfua-phonelink", "autostart": ["nfua-phonelink.desktop"],
            "path": S.path("nfua-phonelink"), "procs": [], "test": [],
        }
        check("uninstalled optional app: app_installed() is False", not S.app_installed(opt_app))
        st_opt = S.app_status(opt_app, [], installed=True)
        check("app_status(installed=True) reports 'not installed' for absent optional app",
              st_opt["state"] == "not installed", st_opt)

        # startup catalog stub + mimeapps stub + full stubs for doctor_checks
        os.makedirs(os.path.join(pkg, "nfua-startup"), exist_ok=True)
        with open(os.path.join(pkg, "nfua-startup", "catalog.py"), "w") as f:
            f.write('ITEMS = [{"file": "nfua-taskmgr.desktop", "unit": "nfua-taskmgr.service"}]\n')
        exe(os.path.join(sysbin, "nfua-viewer"), "#!/bin/sh\n")
        os.makedirs(os.path.join(w, "apps-desk", "applications"), exist_ok=True)
        with open(os.path.join(w, "apps-desk", "applications", "nfua-viewer.desktop"), "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=Viewer\nExec=%s/nfua-viewer\n" % sysbin)
        with open(mime_sys, "w") as f:
            f.write("[Default Applications]\nimage/png=nfua-viewer.desktop;\n")

        old_xdd = os.environ.get("XDG_DATA_DIRS")
        os.environ["XDG_DATA_DIRS"] = os.path.join(w, "apps-desk")
        stubs = {
            "startup_profile": lambda *a, **k: None, "rebound_keys": lambda *a, **k: frozenset(),
            "run": lambda cmd, **k: (0, "/commands/custom/<Alt>x %s/nfua-taskmgr\n" % sysbin, "") if "xfconf-query" in cmd else (0, "", ""),
            "scan": lambda: fake_table, "coredumps": lambda *a, **k: [], "user_x_servers": lambda *a, **k: [],
            "hotkeys_overlay_check": lambda *a, **k: ("overlay", [], "ok"),
            "helper_copies_check": lambda *a, **k: ("helpers", [], "ok"),
            "sysprop_signin_checks": lambda *a, **k: [], "root_calls_of_tests": lambda *a, **k: ([], []),
            "filedialog_checks": lambda *a, **k: [], "test_running": lambda: True,
            "library_state": lambda *a, **k: None, "idle_wakeups": lambda *a, **k: [],
            "idle_check": lambda rows: ("idle", [], "ok", False, ""),
            "is_live": lambda _pid: True,
            "proc_env": lambda _pid: {"DISPLAY": ":0"},
        }
        saved_stubs = {k: getattr(S, k) for k in stubs}
        for k, v in stubs.items():
            setattr(S, k, v)
        saved_units = S.UNITS
        S.UNITS = []
        try:
            checks = S.doctor_checks([tm_app, opt_app], prof=None, installed=True)
        finally:
            S.UNITS = saved_units
            for k, v in saved_stubs.items():
                setattr(S, k, v)
            if old_xdd is None:
                os.environ.pop("XDG_DATA_DIRS", None)
            else:
                os.environ["XDG_DATA_DIRS"] = old_xdd
        bad_checks = [c for c in checks if not c["ok"]]
        check("doctor_checks(installed=True) passes with 0 false problems (xdg-nfua autostart, optional skipped, taskmgr matched, sys mimeapps)",
              bad_checks == [], bad_checks)

        # Removing taskmgr autostart still fails
        os.unlink(os.path.join(nfua_auto, "nfua-taskmgr.desktop"))
        bad_sf, _ = S.start_file_findings([tm_app], None)
        check("missing required autostart is still caught", len(bad_sf) == 1 and "nfua-taskmgr.desktop" in bad_sf[0], bad_sf)
    finally:
        (S.HOME, S.AUTOSTART, S.ROOT, S.PACKAGED_ROOT, S.SYSTEM_BIN, S._REAL_DISPLAYS,
         old_home, old_xcd, old_na, old_mm, old_disp) = saved
        for k, v in (("HOME", old_home), ("XDG_CONFIG_DIRS", old_xcd),
                     ("NFUA_SHELL_NFUA_AUTOSTART", old_na), ("NFUA_SHELL_SYSTEM_MIMEAPPS", old_mm),
                     ("DISPLAY", old_disp)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

# ---------------------------------------------------------------------------- M-67/M-68 pre-test static gate
with tempfile.TemporaryDirectory(prefix="nfua-gate-") as g:
    repo = os.path.join(g, "nfua-demo")
    os.makedirs(repo)
    with open(os.path.join(repo, "ok.py"), "w") as f:
        f.write("def hi():\n    return 1\n")
    app = {"id": "demo", "dir": "nfua-demo", "path": repo, "kind": "ondemand"}
    t0 = time.monotonic()
    probs = S.static_gate_problems([app])
    dt = time.monotonic() - t0
    check("static_gate_problems passes clean repo in <1s", probs == [] and dt < 1.0, (probs, round(dt, 3)))

    # 1. Syntax error
    with open(os.path.join(repo, "bad_syn.py"), "w") as f:
        f.write("def broken(:\n")
    probs = S.static_gate_problems([app])
    check("static_gate_problems catches Python syntax error", any(p.startswith("syntax:") for p in probs), probs)
    os.unlink(os.path.join(repo, "bad_syn.py"))

    # 2. Import layer violation in nfua-common
    com = os.path.join(g, "nfua-common")
    os.makedirs(os.path.join(com, "nfua_common"))
    with open(os.path.join(com, "nfua_common", "neutral_bad.py"), "w") as f:
        f.write("from PyQt6.QtWidgets import QWidget\n")
    com_app = {"id": "common", "dir": "nfua-common", "path": com, "kind": "library"}
    probs = S.static_gate_problems([com_app])
    check("static_gate_problems catches top-level PyQt6 import in nfua_common/*.py",
          any(p.startswith("import-layer:") for p in probs), probs)

    # 3. Unguarded sudo -n in GUI code
    sudo_repo = os.path.join(g, "nfua-sudo")
    os.makedirs(sudo_repo)
    subprocess.run(["git", "-C", sudo_repo, "init", "-q"], check=True)
    with open(os.path.join(sudo_repo, "gui.py"), "w") as f:
        f.write('import subprocess\ndef act():\n    subprocess.run(["sudo", "-n", "systemctl", "enable", "foo"])\n')
    subprocess.run(["git", "-C", sudo_repo, "add", "gui.py"], check=True)
    sudo_app = {"id": "sudodemo", "dir": "nfua-sudo", "path": sudo_repo, "kind": "ondemand"}
    probs = S.static_gate_problems([sudo_app])
    check("static_gate_problems catches unguarded sudo -n change",
          any(p.startswith("sudo-n:") for p in probs), probs)

    # 4. AUD-04 qt-crash-hook requirement on covered Qt residents + filedialog
    qt_repo = os.path.join(g, "nfua-alttab")
    os.makedirs(qt_repo)
    with open(os.path.join(qt_repo, "nfua_alttab.py"), "w") as f:
        f.write("from PyQt6.QtWidgets import QApplication\napp = QApplication([])\n")
    qt_app = {"id": "alttab", "dir": "nfua-alttab", "path": qt_repo, "kind": "resident"}
    probs = S.static_gate_problems([qt_app])
    check("static_gate_problems catches missing Qt crash hook on covered resident",
          any(p.startswith("qt-crash-hook:") for p in probs), probs)
    with open(os.path.join(qt_repo, "nfua_alttab.py"), "w") as f:
        f.write("from nfua_common.qt import crash\ncrash.install(app, 'nfua-alttab')\n")
    probs = S.static_gate_problems([qt_app])
    check("static_gate_problems passes when nfua_common.qt.crash is wired",
          not any(p.startswith("qt-crash-hook:") for p in probs), probs)

# ---------------------------------------------------------------------------- M-161 ROOT == PACKAGED_ROOT distro checks
with tempfile.TemporaryDirectory(prefix="nfua-m161-") as w:
    home = os.path.join(w, "home")
    pkg = os.path.join(w, "usr-lib-nfua")
    sysbin = os.path.join(w, "usr-bin")
    xdg = os.path.join(w, "etc-xdg")
    nfua_auto = os.path.join(w, "etc-xdg-nfua", "autostart")
    dist_pkgs = os.path.join(w, "dist-packages")
    mime_sys = os.path.join(w, "nfua-mimeapps.list")
    apps_desk = os.path.join(w, "apps-desk")
    for d in (home, os.path.join(home, ".config"), pkg, sysbin, os.path.join(xdg, "autostart"),
              nfua_auto, dist_pkgs, os.path.join(apps_desk, "applications")):
        os.makedirs(d, exist_ok=True)

    saved = (S.HOME, S.AUTOSTART, S.ROOT, S.PACKAGED_ROOT, S.SYSTEM_BIN, S._REAL_DISPLAYS,
             list(sys.path),
             {k: m for k, m in sys.modules.items() if k == "nfua_common" or k.startswith("nfua_common.")},
             os.environ.get("HOME"), os.environ.get("XDG_CONFIG_DIRS"), os.environ.get("XDG_DATA_DIRS"),
             os.environ.get("NFUA_SHELL_NFUA_AUTOSTART"), os.environ.get("NFUA_SHELL_SYSTEM_MIMEAPPS"),
             os.environ.get("PATH"), os.environ.get("DISPLAY"))
    S.HOME, S.AUTOSTART, S.ROOT = home, os.path.join(home, ".config", "autostart"), pkg
    S.PACKAGED_ROOT, S.SYSTEM_BIN = pkg, (sysbin,)
    S._REAL_DISPLAYS = (":0",)
    os.environ["HOME"] = home
    os.environ["XDG_CONFIG_DIRS"] = xdg
    os.environ["XDG_DATA_DIRS"] = apps_desk
    os.environ["NFUA_SHELL_NFUA_AUTOSTART"] = nfua_auto
    os.environ["NFUA_SHELL_SYSTEM_MIMEAPPS"] = mime_sys
    os.environ["PATH"] = sysbin + os.pathsep + (os.environ.get("PATH") or "/usr/bin:/bin")
    os.environ.pop("DISPLAY", None)
    for k in [k for k in sys.modules if k == "nfua_common" or k.startswith("nfua_common.")]:
        del sys.modules[k]
    sys.path[:] = [d for d in sys.path if not os.path.isdir(os.path.join(d or ".", "nfua_common"))]
    try:
        # 1. common resolves via installed Python package nfua_common (not /usr/lib/nfua/nfua-common)
        os.makedirs(os.path.join(dist_pkgs, "nfua_common"), exist_ok=True)
        with open(os.path.join(dist_pkgs, "nfua_common", "__init__.py"), "w") as f:
            f.write("__version__ = '0.2.99'\n")
        exe(os.path.join(sysbin, "nfua-common"), "#!/bin/sh\necho 0.2.99\n")
        sys.path.insert(0, dist_pkgs)

        # 2. snip resolves to <pkg>/nfua-snip even when ROOT == PACKAGED_ROOT
        snip_bin = exe(os.path.join(sysbin, "nfua-snip"), "#!/bin/sh\necho '{\"running\": true, \"pids\": [888881]}'\n")
        snip_py = exe(os.path.join(pkg, "nfua-snip", "snip.py"), "#!/usr/bin/env python3\n")
        snip_watch = exe(os.path.join(pkg, "nfua-snip", "snip-print-watch"), "#!/usr/bin/env python3\n")
        for df in ("snip-daemon.desktop", "snip-print-watch.desktop"):
            with open(os.path.join(nfua_auto, df), "w") as f:
                f.write("[Desktop Entry]\nType=Application\nName=Snip\nExec=%s\n" % snip_bin)

        # 3. greeter uses packaged.status -> nfua-greeter/greeter.py --status
        os.makedirs(os.path.join(pkg, "nfua-greeter"), exist_ok=True)
        exe(os.path.join(pkg, "nfua-greeter", "greeter.py"),
            "#!/usr/bin/env python3\nimport json\nprint(json.dumps({'app': 'nfua-greeter', 'mode': 'package', 'installed': True}))\n")

        # 4. notepad uses nfua-notepad --status (staged /usr/bin/nfua-notepad, no ~/.local/bin/notepad)
        os.makedirs(os.path.join(pkg, "nfua-notepad"), exist_ok=True)
        exe(os.path.join(sysbin, "nfua-notepad"),
            "#!/bin/sh\necho '{\"app\": \"nfua-notepad\", \"running\": false, \"pids\": []}'\n")

        # 5. devmgr + osd + cad + run launchers & autostart
        osd_bin = exe(os.path.join(sysbin, "nfua-osd"), "#!/bin/sh\necho '{\"running\": true, \"pids\": [888882]}'\n")
        cad_bin = exe(os.path.join(sysbin, "nfua-cad"), "#!/bin/sh\necho '{\"running\": true, \"pids\": [888883]}'\n")
        osd_py = exe(os.path.join(pkg, "nfua-osd", "run.py"), "#!/usr/bin/env python3\n")
        cad_py = exe(os.path.join(pkg, "nfua-cad", "run.py"), "#!/usr/bin/env python3\n")
        run_bin = exe(os.path.join(sysbin, "nfua-run"), "#!/bin/sh\necho '{\"running\": false, \"pids\": []}'\n")
        devmgr_bin = exe(os.path.join(sysbin, "nfua-devmgr"), "#!/bin/sh\necho '{\"running\": false, \"pids\": []}'\n")
        other_bin = exe(os.path.join(sysbin, "other-prog"), "#!/bin/sh\n")
        os.makedirs(os.path.join(pkg, "nfua-run"), exist_ok=True)
        os.makedirs(os.path.join(pkg, "nfua-devmgr"), exist_ok=True)
        with open(os.path.join(nfua_auto, "nfua-osd.desktop"), "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=OSD\nExec=%s\n" % osd_bin)
        with open(os.path.join(nfua_auto, "nfua-cad.desktop"), "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=CAD\nExec=%s\n" % cad_bin)

        os.makedirs(os.path.join(pkg, "nfua-startup"), exist_ok=True)
        with open(os.path.join(pkg, "nfua-startup", "catalog.py"), "w") as f:
            f.write('ITEMS = [{"file": "snip-daemon.desktop"}, {"file": "snip-print-watch.desktop"}, '
                    '{"file": "nfua-osd.desktop"}, {"file": "nfua-cad.desktop"}]\n')
        exe(os.path.join(sysbin, "nfua-viewer"), "#!/bin/sh\n")
        with open(os.path.join(apps_desk, "applications", "nfua-viewer.desktop"), "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=Viewer\nExec=%s/nfua-viewer\n" % sysbin)
        with open(mime_sys, "w") as f:
            f.write("[Default Applications]\nimage/png=nfua-viewer.desktop;\n")

        apps = S.load_apps()
        A = {a["id"]: a for a in apps}

        # Check snip resolution and process matching under ROOT == PACKAGED_ROOT
        check("M-161 snip: path resolves to <pkg>/nfua-snip when ROOT == PACKAGED_ROOT",
              A["snip"]["path"] == os.path.join(pkg, "nfua-snip"), A["snip"]["path"])
        snip_table = [
            {"pid": 888881, "files": {os.path.realpath(snip_py)}, "argv": ["python3", snip_py, "--daemon"],
             "rss": 1024 * 1024, "started": 1.0},
            {"pid": 888884, "files": {os.path.realpath(snip_watch)}, "argv": ["python3", snip_watch],
             "rss": 1024 * 1024, "started": 1.0},
        ]
        orig_is_live = S.is_live
        S.is_live = lambda _pid: True
        try:
            live_snip, tests_snip = S.find_procs(A["snip"], snip_table)
        finally:
            S.is_live = orig_is_live
        check("M-161 snip: find_procs matches nfua-snip processes",
              len(live_snip) == 2 and tests_snip == 0, (live_snip, tests_snip))

        # Check common resolution via Python nfua_common package
        check("M-161 common: path resolves to installed dist-packages/nfua_common",
              A["common"]["path"] == os.path.join(dist_pkgs, "nfua_common"), A["common"]["path"])
        check("M-161 common: app_installed is True and start_file_findings has no missing folder",
              S.app_installed(A["common"]) and S.start_file_findings([A["common"]], None)[0] == [],
              (S.app_installed(A["common"]), S.start_file_findings([A["common"]], None)))
        st_com = S.app_status(A["common"], [], installed=True)
        check("M-161 common: app_status reports 'installed'", st_com["state"] == "installed", st_com)

        # Check greeter packaged.status -> greeter.py --status
        check("M-161 greeter: status_cmd selects packaged greeter.py when install.py absent",
              S.status_cmd(A["greeter"]) == ["/usr/bin/python3", "nfua-greeter/greeter.py", "--status"]
              and S.argv_of(S.status_cmd(A["greeter"])) == ["/usr/bin/python3", os.path.join(pkg, "nfua-greeter", "greeter.py"), "--status"],
              (S.status_cmd(A["greeter"]), S.argv_of(S.status_cmd(A["greeter"]))))
        g_timing = {}
        g_own = S.own_status(A["greeter"], g_timing)
        check("M-161 greeter: own_status returns ('info', None, '') and exit 0",
              g_own == ("info", None, "") and g_timing.get("exit") == 0 and g_timing.get("valid_json") is True,
              (g_own, g_timing))

        # Check notepad status uses nfua-notepad --status
        check("M-161 notepad: status resolves to /usr/bin/nfua-notepad",
              S.argv_of(S.status_cmd(A["notepad"])) == [os.path.join(sysbin, "nfua-notepad"), "--status"],
              S.argv_of(S.status_cmd(A["notepad"])))
        n_timing = {}
        n_own = S.own_status(A["notepad"], n_timing)
        check("M-161 notepad: own_status succeeds against staged nfua-notepad",
              n_own == ("down", None, "not running") and n_timing.get("exit") == 0, (n_own, n_timing))

        # Check devmgr status_limit = 3.0
        check("M-161 devmgr: apps.toml sets status_limit = 3.0",
              A["devmgr"].get("status_limit") == 3.0 and "status_limit" not in A["notepad"], A["devmgr"].get("status_limit"))

        # Check doctor_checks(installed=True) with hotkeys (bare + /usr/bin) and devmgr 1.8s timing
        xfconf_custom = "\n".join([
            "/commands/custom/override true",
            "/commands/custom/XF86AudioRaiseVolume nfua-osd volume up",
            "/commands/custom/XF86AudioLowerVolume %s/nfua-osd volume down" % sysbin,
            "/commands/custom/XF86AudioMute nfua-osd volume mute",
            "/commands/custom/<Primary><Alt>Delete %s/nfua-cad --show" % sysbin,
            "/commands/custom/<Super>r %s/nfua-run" % sysbin,
        ]) + "\n"
        xfconf_default = "\n".join([
            "/commands/default/XF86AudioRaiseVolume nfua-osd volume up",
            "/commands/default/XF86AudioLowerVolume nfua-osd volume down",
            "/commands/default/XF86AudioMute nfua-osd volume mute",
            "/commands/default/<Primary><Alt>Delete nfua-cad --show",
            "/commands/default/<Super>r nfua-run",
        ]) + "\n"
        proc_table = snip_table + [
            {"pid": 888882, "files": {os.path.realpath(osd_py)}, "argv": ["python3", osd_py, "--daemon"],
             "rss": 1024 * 1024, "started": 1.0},
            {"pid": 888883, "files": {os.path.realpath(cad_py)}, "argv": ["python3", cad_py, "--daemon"],
             "rss": 1024 * 1024, "started": 1.0},
        ]
        subset = [A["snip"], A["common"], A["greeter"], A["notepad"], A["osd"], A["cad"], A["run"], A["devmgr"]]

        def run_doc(xfconf_out, timings):
            def fake_run(cmd, **kw):
                if "xfconf-query" in cmd:
                    return (0, xfconf_out, "")
                return (0, "", "")

            def fake_own_status(app, timing=None):
                if timing is not None:
                    sec = timings.get(app["id"], 0.05)
                    timing.update(seconds=sec, valid_json=True, exit=0, data={"running": app["kind"] == "resident"})
                if app.get("status_kind") == "info":
                    return ("info", None, "")
                if app["kind"] == "resident":
                    return ("up", None, "")
                return ("down", None, "not running")

            doc_stubs = {
                "startup_profile": lambda *a, **k: None, "rebound_keys": lambda *a, **k: frozenset(),
                "run": fake_run, "own_status": fake_own_status,
                "scan": lambda: proc_table, "coredumps": lambda *a, **k: [], "user_x_servers": lambda *a, **k: [],
                "hotkeys_overlay_check": lambda *a, **k: ("overlay", [], "ok"),
                "helper_copies_check": lambda *a, **k: ("helpers", [], "ok"),
                "sysprop_signin_checks": lambda *a, **k: [], "root_calls_of_tests": lambda *a, **k: ([], []),
                "filedialog_checks": lambda *a, **k: [], "test_running": lambda: True,
                "library_state": lambda *a, **k: None, "idle_wakeups": lambda *a, **k: [],
                "idle_check": lambda rows: ("idle", [], "ok", False, ""),
                "is_live": lambda _pid: True, "proc_env": lambda _pid: {"DISPLAY": ":0"},
                "library_layout": lambda _apps: {"apps": {"root": dist_pkgs, "version": "0.2.99", "installed": True,
                                                          "layout": "distro", "helper_dir": "/usr/libexec/nfua"},
                                                 "plain": None, "folder": ""},
            }
            kept = {k: getattr(S, k) for k in doc_stubs}
            kept_units = S.UNITS
            for k, v in doc_stubs.items():
                setattr(S, k, v)
            S.UNITS = []
            try:
                return S.doctor_checks(subset, prof=None, installed=True)
            finally:
                S.UNITS = kept_units
                for k, v in kept.items():
                    setattr(S, k, v)

        checks_ok = run_doc(xfconf_custom, {"devmgr": 1.8})
        bad_ok = [c for c in checks_ok if not c["ok"]]
        check("M-161 doctor(installed=True) passes with bare/packaged hotkeys, snip, common, greeter, notepad, devmgr 1.8s",
              bad_ok == [], bad_ok)

        checks_def = run_doc(xfconf_default, {"devmgr": 1.8})
        hk_def = next(c for c in checks_def if c["check"] == "live Xfce hotkeys point at existing programs")
        check("M-161 doctor: /commands/default/ fallback accepts bare nfua-* commands",
              hk_def["ok"], hk_def)

        # Strictness checks: wrong hotkey, missing hotkey, slow notepad (>1s) and over-limit devmgr (>3s) fail
        xfconf_bad = xfconf_custom.replace("<Super>r %s/nfua-run" % sysbin, "<Super>r %s" % other_bin)
        xfconf_bad = "\n".join(l for l in xfconf_bad.splitlines() if "XF86AudioMute" not in l) + "\n"
        checks_bad = run_doc(xfconf_bad, {"devmgr": 3.5, "notepad": 1.5})
        hk_bad = next(c for c in checks_bad if c["check"] == "live Xfce hotkeys point at existing programs")
        st_bad = next(c for c in checks_bad if "answers valid JSON" in c["check"])
        check("M-161 doctor: wrong or missing hotkey still fails strictly",
              not hk_bad["ok"] and "<Super>r" in hk_bad["detail"] and "XF86AudioMute" in hk_bad["detail"], hk_bad)
        check("M-161 doctor: notepad >1.0s and devmgr >3.0s both fail status timing check",
              not st_bad["ok"] and "notepad: took 1.50 s" in st_bad["detail"] and "devmgr: took 3.50 s (limit 3 s)" in st_bad["detail"],
              st_bad)
    finally:
        (S.HOME, S.AUTOSTART, S.ROOT, S.PACKAGED_ROOT, S.SYSTEM_BIN, S._REAL_DISPLAYS,
         old_syspath, old_mods, old_home, old_xcd, old_xdd, old_na, old_mm, old_path, old_disp) = saved
        sys.path[:] = old_syspath
        for k in [k for k in sys.modules if k == "nfua_common" or k.startswith("nfua_common.")]:
            del sys.modules[k]
        sys.modules.update(old_mods)
        for k, v in (("HOME", old_home), ("XDG_CONFIG_DIRS", old_xcd), ("XDG_DATA_DIRS", old_xdd),
                     ("NFUA_SHELL_NFUA_AUTOSTART", old_na), ("NFUA_SHELL_SYSTEM_MIMEAPPS", old_mm),
                     ("PATH", old_path), ("DISPLAY", old_disp)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        S.load_apps()

print("%d passed, %d failed" % (total - fails, fails))
sys.exit(1 if fails else 0)
