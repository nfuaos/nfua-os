#!/usr/bin/python3
"""0.2.15: the installed layout (nfua-iso README 4.3) in a fake root: the apps folder of an
installed library, the "finding the library" lines falling back to an installed package, the
fresh-user scale from a stand-in monitor's EDID, and the staged system install
(`install.py --system --destdir DIR`). Nothing outside the test's own folder is written."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702
import os
import shutil
import subprocess
import sys
import tempfile
import time

from nfua_common import apps, automation, installer, legacy, scale  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("installed")
ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
BASE = os.path.join(os.environ.get("XDG_CACHE_HOME") or "/nonexistent", "installed-test")
os.makedirs(BASE, exist_ok=True)
TMP = tempfile.mkdtemp(prefix="inst-", dir=BASE)


def w(p, text, mode=0o644):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb" if isinstance(text, bytes) else "w") as f:
        f.write(text)
    os.chmod(p, mode)


def test_layout():
    t.ok(not legacy.installed(), "this checkout is not an installed package")
    t.eq(legacy.apps_dir({}), os.path.dirname(ROOT), "a checkout: its own apps folder, as before")
    t.ok(legacy.installed("/usr/lib/python3/dist-packages") and legacy.installed("/usr/lib/python3.14/site-packages"),
         "dist-packages / site-packages count as installed")
    t.eq(legacy.apps_dir({}, "/usr/lib/python3/dist-packages"), "/usr/lib/nfua", "installed: /usr/lib/nfua")
    t.eq(legacy.apps_dir({"NFUA_APPS_DIR": TMP}, "/usr/lib/python3/dist-packages"), TMP, "$NFUA_APPS_DIR still wins")
    fake = os.path.join(TMP, "usr-lib-nfua")
    os.makedirs(os.path.join(fake, "nfua-calc"))
    os.makedirs(os.path.join(fake, "taskmgr"))
    t.eq(legacy.project_folder("nfua-calc", fake), os.path.join(fake, "nfua-calc"), "the full package name is the folder")
    t.eq(legacy.project_folder("nfua-taskmgr", fake), None, "no short-name fallback (one way only)")


def test_finding_the_library():
    """The README's lines with a dev folder that does not exist: Python finds the installed copy."""
    dist = os.path.join(TMP, "dist-packages")
    pkg = os.path.join(dist, "nfua_common")
    for d, dirs, names in os.walk(os.path.join(ROOT, "nfua_common")):
        dirs[:] = [x for x in dirs if x not in ("__pycache__", "data", "testing")]
        for n in names:
            if n.endswith(".py"):
                rel = os.path.relpath(os.path.join(d, n), os.path.join(ROOT, "nfua_common"))
                w(os.path.join(pkg, rel), open(os.path.join(d, n), encoding="utf-8").read())
    snippet = ("import os, pwd, sys\n"
               "sys.path.insert(0, os.environ.get('NFUA_COMMON') or\n"
               "                os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))\n"
               "from nfua_common import legacy, apps\n"
               "print(legacy.root()); print(legacy.installed()); print(legacy.apps_dir())\n")
    env = {"PATH": "/usr/bin:/bin", "HOME": os.path.join(TMP, "home"), "PYTHONPATH": dist,
           "NFUA_COMMON": os.path.join(TMP, "no-such-checkout")}
    r = subprocess.run([sys.executable, "-c", snippet], capture_output=True, text=True, env=env, timeout=30, cwd=TMP)
    t.eq(r.stdout.split(), [dist, "True", "/usr/lib/nfua"],
         "no dev folder: the installed package is used, apps from /usr/lib/nfua", r.stderr[-300:])
    env["NFUA_COMMON"] = ROOT
    r = subprocess.run([sys.executable, "-c", snippet], capture_output=True, text=True, env=env, timeout=30, cwd=TMP)
    t.eq(r.stdout.split()[:2], [ROOT, "False"], "with the dev folder: the checkout wins, as before", r.stderr[-300:])


def edid(w_px, h_px, w_mm, h_mm):
    b = bytearray(128)
    b[0:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    b[21], b[22] = w_mm // 10, h_mm // 10
    dt = bytearray(18)
    dt[0], dt[1] = 0x3a, 0x02                      # a pixel clock: a timing descriptor
    dt[2], dt[4] = w_px & 0xFF, (w_px >> 8) << 4
    dt[5], dt[7] = h_px & 0xFF, (h_px >> 8) << 4
    dt[12], dt[13], dt[14] = w_mm & 0xFF, h_mm & 0xFF, ((w_mm >> 8) << 4) | (h_mm >> 8)
    b[54:72] = dt
    return bytes(b)


def test_scale_from_screen():
    root = os.path.join(TMP, "sysroot")
    drm = os.path.join(root, "sys", "class", "drm")
    w(os.path.join(drm, "card0-HDMI-A-1", "status"), "connected\n")
    w(os.path.join(drm, "card0-HDMI-A-1", "edid"), edid(3840, 2160, 698, 393))
    w(os.path.join(drm, "card0-DP-1", "status"), "disconnected\n")
    w(os.path.join(drm, "card0-DP-1", "edid"), b"")
    old = {k: os.environ.get(k) for k in ("NFUA_SYSROOT", "NFUA_SHELL_SCALE_DEFAULT", "NFUA_SHELL_SCALE_FILE", "NFUA_SHELL_SCALE")}
    try:
        os.environ["NFUA_SYSROOT"] = root
        for k in ("NFUA_SHELL_SCALE_DEFAULT", "NFUA_SHELL_SCALE"):
            os.environ.pop(k, None)
        t.eq(scale.screens(), [(3840, 2160, 698, 393)], "the connected monitor's EDID: pixels and millimetres")
        t.eq(scale.screen_scale(), 1.5, "32\" 4K: 140 dpi -> 1.5")
        scale._sdefault.clear()
        t.eq(scale.default_shell_scale(), 1.5, "fresh user on it: 1.5 (0.2.33, H-22: 25 % steps; was snapped to 2)")
        sj = os.path.join(TMP, "this-pc-scale.json")
        w(sj, '{\n "scale": 2\n}\n')
        os.environ["NFUA_SHELL_SCALE_FILE"] = sj
        scale._scache.update(sig=None, value=None)
        t.eq((scale.shell_scale(), scale.shell_scale_if_set()), (2.0, 2.0),
             "this PC: 32\" 4K with its own scale.json = 2 stays 2 (the file wins over the screen's default)")
        os.environ.pop("NFUA_SHELL_SCALE_FILE")
        scale._scache.update(sig=None, value=None)
        w(os.path.join(drm, "card0-HDMI-A-1", "edid"), edid(1920, 1080, 527, 296))
        scale._sdefault.clear()
        t.eq(scale.default_shell_scale(), 1.0, "a 24\" 1080p screen: 1")
        os.environ["NFUA_SHELL_SCALE_FILE"] = os.path.join(TMP, "no-scale.json")
        scale._scache.update(sig=None, value=None)
        t.eq(scale.shell_scale(), 1.0, "shell_scale() with no scale.json follows the screen")
        os.environ["NFUA_SHELL_SCALE_DEFAULT"] = "2"
        scale._scache.update(sig=None, value=None)
        t.eq(scale.shell_scale(), 2.0, "the harness pin: 2 without reading the screen")
        os.environ.pop("NFUA_SHELL_SCALE_DEFAULT")
        t.eq(scale.edid_size(b"junk"), None, "a broken EDID is ignored")
        t.eq(scale.screen_scale([(3840, 2160, 0, 0)]), 2.0, "no physical size: 2 for a 3840 px screen")
        t.eq((scale.default_shell_scale([]), scale.DEFAULT_SHELL_SCALE), (1.0, 1.0),
             "no monitor at all (headless, VM, no EDID): 1 (0.2.32, H-22; was 2)")
        empty = os.path.join(TMP, "headless-root")
        os.makedirs(os.path.join(empty, "sys/class/drm"), exist_ok=True)
        os.environ["NFUA_SYSROOT"] = empty
        os.environ["PATH"], old_path = os.path.join(TMP, "no-xrandr"), os.environ.get("PATH", "")
        try:
            scale._sdefault.clear()
            scale._scache.update(sig=None, value=None)
            t.eq((scale.screens(), scale.default_shell_scale(), scale.shell_scale()), ([], 1.0, 1.0),
                 "a headless fake root (no connector, no xrandr) and no scale.json: shell_scale() 1")
        finally:
            os.environ["PATH"] = old_path
            os.environ["NFUA_SYSROOT"] = root
            scale._sdefault.clear()
            scale._scache.update(sig=None, value=None)
        t.eq((scale.default_shell_scale([(1366, 768, 344, 194)]), scale.default_shell_scale([(1920, 1200, 302, 189)])),
             (1.0, 1.5), "1366x768 14\": 1; a 14\" 1920x1200 laptop: 1.5, no longer snapped up to 2 (0.2.33, H-22)")
        # the login screen's own table (nfua-greeter tests/test_unit.py scale_tests): a fresh user's session
        # gets the scale the login screen drew at
        for size, want, what in (
                ((1920, 1080, 531, 299), 1.0, "24\" 1080p"),
                ((3440, 1440, 800, 335), 1.0, "34\" 3440x1440 ultrawide"),
                ((3840, 2160, 698, 393), 1.5, "32\" 4K"),
                ((3840, 2160, 597, 336), 1.75, "27\" 4K"),
                ((2560, 1440, 597, 336), 1.0, "27\" 1440p"),
                ((1920, 1080, 344, 194), 1.5, "15.6\" 1080p laptop"),
                ((2560, 1600, 286, 179), 2.0, "13\" 2560x1600 laptop (2.25 would leave < 720 px)"),
                ((1366, 768, 293, 165), 1.0, "13.3\" 1366x768 laptop (720 logical px stay)"),
                ((1280, 800, 0, 0), 1.0, "VM 1280x800 without a size"),
                ((3840, 2160, 16, 9), 2.0, "4K TV whose EDID gives the aspect as size: by height"),
                ((3840, 2160, 1600, 900), 1.0, "72\" 4K TV (61 dpi)"),
                ((3840, 2160, 0, 0), 2.0, "4K without a size"),
                ((1920, 1080, 0, 0), 1.0, "1080p without a size"),
                ((1600, 900, 120, 68), 1.25, "tiny high-DPI panel: capped so 720 logical px stay"),
                ((2880, 1800, 302, 189), 2.5, "14\" 2880x1800 laptop"),
                ((3000, 2000, 285, 190), 2.75, "13.5\" 3000x2000 laptop: 25 % steps above 2 as well"),
                ((5120, 2880, 290, 163), 3.0, "a 13\" 5K panel (448 dpi): the largest default is 3 (Settings' list ends at 300 %)")):
            t.eq((scale.fit_scale(*size), scale.default_shell_scale([size])), (want, want),
                 "fresh-user scale, %s: %d %%" % (what, round(want * 100)))
        t.eq(scale.default_shell_scale([(1920, 1080, 531, 299), (1920, 1080, 531, 299)]), 1.0,
             "two 24\" 1080p monitors: 1 (each monitor alone, never the 3840 px root)")
        t.eq(scale.default_shell_scale([(1920, 1080, 531, 299), (3840, 2160, 597, 336)]), 1.75,
             "a 1080p and a 27\" 4K monitor: the widest decides")
        t.ok(all(scale.fit_scale(*sz) in scale.STEPS for sz in ((1366, 768, 0, 0), (2560, 1600, 286, 179),
                                                                    (5120, 2880, 597, 336), (1, 1, 1, 1))),
             "every default is one of the steps Settings offers")
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        scale._sdefault.clear()
        scale._scache.update(sig=None, value=None)


def test_stage():
    app = os.path.join(TMP, "apps", "nfua-fake")
    w(os.path.join(app, "run.py"), "#!/usr/bin/python3\nprint('fake')\n", 0o755)
    w(os.path.join(app, "lib", "data.txt"), "table\n")
    w(os.path.join(app, "tests", "t.py"), "x\n")
    w(os.path.join(app, ".git", "HEAD"), "ref\n")
    w(os.path.join(app, "lib", "__pycache__", "a.pyc"), b"\0")
    w(os.path.join(app, "icon_48.png"), b"\x89PNG fake")
    w(os.path.join(app, "install.py"), "\n".join([
        "import os, sys",
        "sys.path.insert(0, %r)" % ROOT,
        "from nfua_common.installer import main_flags",
        "HERE = os.path.dirname(os.path.realpath(__file__))",
        "def install(): print('user install'); return True",
        "def undo(): return True",
        "def system(st):",
        "    st.code()",
        "    st.launcher('nfua-fake')",
        "    st.desktop_entry('nfua-fake', Name='Fake', Exec='nfua-fake', Icon='nfua-fake')",
        "    st.autostart('nfua-fake-daemon', Name='Fake daemon', Exec='nfua-fake --daemon')",
        "    st.icon_file('nfua-fake', 48, os.path.join(HERE, 'icon_48.png'))",
        "    st.file('/usr/libexec/nfua/nfua-fake-helper', os.path.join(HERE, 'run.py'), 0o755)",
        "    st.user_unit('nfua-fake.service', '[Service]\\nExecStart=/usr/bin/nfua-fake\\n')",
        "sys.exit(main_flags(sys.argv[1:], install, undo, system=system))", ""]))
    dest = os.path.join(TMP, "stage")
    home = os.path.join(TMP, "home-stage")
    os.makedirs(home)
    env = {"PATH": "/usr/bin:/bin", "HOME": home, "XDG_CONFIG_HOME": os.path.join(home, ".config"),
           "XDG_DATA_HOME": os.path.join(home, ".local", "share")}
    r = subprocess.run([sys.executable, os.path.join(app, "install.py"), "--system", "--destdir", dest],
                       capture_output=True, text=True, env=env, timeout=60)
    t.eq(r.returncode, 0, "install.py --system --destdir DIR runs", r.stderr[-400:])
    got = sorted(os.path.relpath(os.path.join(d, n), dest) for d, _x, ns in os.walk(dest) for n in ns)
    t.eq(got, sorted([
        "usr/lib/nfua/nfua-fake/run.py", "usr/lib/nfua/nfua-fake/lib/data.txt", "usr/lib/nfua/nfua-fake/install.py",
        "usr/lib/nfua/nfua-fake/icon_48.png", "usr/bin/nfua-fake", "usr/share/applications/nfua-fake.desktop",
        "etc/xdg/xdg-nfua/autostart/nfua-fake-daemon.desktop", "usr/share/icons/hicolor/48x48/apps/nfua-fake.png",
        "usr/libexec/nfua/nfua-fake-helper", "usr/lib/systemd/user/nfua-fake.service"]),
        "the /usr layout of 4.3; no tests, .git or caches")
    t.eq(open(os.path.join(dest, "usr/bin/nfua-fake")).read(),
         "#!/bin/sh\nexec /usr/bin/python3 /usr/lib/nfua/nfua-fake/run.py \"$@\"\n", "the launcher: a plain python3 sh wrapper")
    t.ok(os.access(os.path.join(dest, "usr/bin/nfua-fake"), os.X_OK) and os.access(os.path.join(dest, "usr/lib/nfua/nfua-fake/run.py"), os.X_OK),
         "executable bits kept")
    t.ok("OnlyShowIn=XFCE;\n" in open(os.path.join(dest, "etc/xdg/xdg-nfua/autostart/nfua-fake-daemon.desktop")).read(),
         "system autostart (0.2.42, K1): the NFUA session's folder, OnlyShowIn=XFCE; (xfce4-session starts nothing else)")
    t.ok(not os.path.exists(os.path.join(dest, "etc/xdg/autostart")), "nothing in the plain /etc/xdg/autostart (plain Xfce never sees it)")
    t.eq(os.listdir(home), [], "nothing written into the home folder")
    t.ok(not os.path.exists("/usr/bin/nfua-fake") and not os.path.exists("/usr/lib/nfua/nfua-fake"), "nothing in the real root")
    st = installer.Stage("nfua-fake", dest, here=app, quiet=True)
    for bad in ("/home/x/file", "/opt/x", "/usr/../home/x", "relative/x", "/usr", "/etcetera/x"):
        try:
            st.write(bad, "x")
            ok = False
        except SystemExit:
            ok = True
        t.ok(ok, "refused: %s" % bad)
    try:
        installer.Stage("nfua-fake", "/", quiet=True)
        ok = False
    except SystemExit:
        ok = True
    t.ok(ok, "DESTDIR / (the real root) is refused")
    os.symlink("/tmp", os.path.join(dest, "usr", "share", "escape"))
    try:
        st.write("/usr/share/escape/x", "x")
        ok = False
    except SystemExit:
        ok = True
    t.ok(ok, "a link inside DESTDIR that leads out is refused")
    r = subprocess.run([sys.executable, os.path.join(app, "install.py"), "--system"], capture_output=True, text=True, env=env, timeout=60)
    t.eq(r.returncode, 2, "--system without --destdir: usage, exit 2")
    r = subprocess.run([sys.executable, os.path.join(app, "install.py")], capture_output=True, text=True, env=env, timeout=60)
    t.ok(r.returncode == 0 and "user install" in r.stdout, "no --system: the per-user install as before")


OLD_INSTALL_PY = '#!/usr/bin/python3\n"""Installs the `win10common` command (~/.local/bin/win10common: version, folder, tests) and,\nsince 0.1.22, `win10fonts` (~/.local/bin/win10fonts: shell-wide font smoothing; the launcher sets\nWIN10FONTS_LAUNCHER=1, without which the command refuses to change the real session), and since 0.1.23\n`win10scale-signin` (the sign-in step of the shell-wide scale, eval\'d by ~/.xsessionrc; WIN10SCALE_LAUNCHER=1).\nApps do NOT need it: they find the library by its folder (README.md, "Finding the library").\n\n    python3 install.py            install\n    python3 install.py --status   what is installed\n    python3 install.py --undo     remove exactly what was installed\n"""\nimport os\nimport sys\n\nHERE = os.path.dirname(os.path.realpath(__file__))\nsys.path.insert(0, HERE)\nfrom nfua_common.installer import Installer, main_flags\n\n\ndef install():\n    ins = Installer("win10common", here=HERE)\n    ins.launcher("win10common", ["/usr/bin/env", "PYTHONPATH=" + HERE, "/usr/bin/python3", "-m", "win10common"])\n    ins.launcher("win10fonts", ["/usr/bin/env", "PYTHONPATH=" + HERE, "WIN10FONTS_LAUNCHER=1",\n                                "/usr/bin/python3", "-m", "win10common.fonts"])\n    ins.launcher("win10scale-signin", ["/usr/bin/env", "PYTHONPATH=" + HERE, "WIN10SCALE_LAUNCHER=1",\n                                       "/usr/bin/python3", "-m", "win10common.signin"])\n    ins.finish()\n    return 0\n\n\ndef undo():\n    return 0 if Installer("win10common", here=HERE).undo() else 1\n\n\ndef status():\n    rows = Installer("win10common", here=HERE, quiet=True).status()\n    for path, state in rows:\n        print("%-10s %s" % (state, path))\n    if not rows:\n        print("not installed")\n    return 0\n\n\nif __name__ == "__main__":\n    sys.exit(main_flags(sys.argv[1:], install, undo, status, usage=__doc__.strip()))\n'


def test_library_install_0226():
    """0.2.26 / 0.2.31 (rebrand phase 4): the library's installer (install-library.py since 0.2.32) over a home the old one installed: new
    command names, every old command removed (none kept since 0.2.31), the record
    moved to ~/.config/nfua/common and the old folder renamed; a second run changes nothing; --undo."""
    home = os.path.join(TMP, "lib-install-home")
    os.makedirs(home)
    env = {"PATH": "/usr/bin:/bin", "HOME": home, "XDG_CONFIG_HOME": os.path.join(home, ".config"),
           "XDG_DATA_HOME": os.path.join(home, ".local", "share"), "NFUA_HARNESS": "noscreen"}
    real_bin = os.path.join(os.path.expanduser("~"), ".local", "bin")
    before_real = sorted(os.listdir(real_bin)) if os.path.isdir(real_bin) else []
    old_py = os.path.join(TMP, "old-install.py")
    with open(old_py, "w") as f:                       # the 0.2.25 install.py (no git history in an export)
        f.write(OLD_INSTALL_PY.replace('HERE = os.path.dirname(os.path.realpath(__file__))', 'HERE = %r' % ROOT))
    r = subprocess.run([sys.executable, old_py], capture_output=True, text=True, env=env, timeout=60, cwd=TMP)
    b = os.path.join(home, ".local", "bin")
    t.ok(r.returncode == 0 and sorted(os.listdir(b)) == ["win10common", "win10fonts", "win10scale-signin"],
         "the 0.2.25 installer's state (old names) as the starting point", (r.stderr[-300:], os.listdir(b) if os.path.isdir(b) else None))
    new_py = os.path.join(ROOT, "install-library.py")             # install.py until 0.2.31 (H-31)
    r = subprocess.run([sys.executable, new_py], capture_output=True, text=True, env=env, timeout=60, cwd=TMP)
    have = sorted(os.listdir(b))
    t.ok(r.returncode == 0 and have == ["nfua-common", "nfua-fonts", "nfua-scale-signin"],
         "0.2.31: only the new names; the old win10common / win10fonts / win10scale-signin removed", (have, r.stderr[-300:]))
    fonts_new = open(os.path.join(b, "nfua-fonts")).read()
    t.ok("NFUA_FONTS_LAUNCHER=1" in fonts_new and "-m nfua_common.fonts" in fonts_new and "win10common" not in fonts_new,
         "nfua-fonts runs the new module with the new variable", fonts_new)
    cfg = os.path.join(home, ".config")
    retired = [n for n in os.listdir(cfg) if n.startswith("win10common.migrated-")]
    t.ok(os.path.isfile(os.path.join(cfg, "nfua", "common", "install-state.json")) and not os.path.exists(os.path.join(cfg, "win10common"))
         and len(retired) == 1, "the record moved to ~/.config/nfua/common, the old folder renamed (not deleted)", os.listdir(cfg))
    snap = {n: open(os.path.join(b, n)).read() for n in os.listdir(b)}
    r = subprocess.run([sys.executable, new_py], capture_output=True, text=True, env=env, timeout=60, cwd=TMP)
    t.ok(r.returncode == 0 and {n: open(os.path.join(b, n)).read() for n in os.listdir(b)} == snap
         and len([n for n in os.listdir(cfg) if n.startswith("win10common.migrated-")]) == 1,
         "a second run over the new state changes nothing", r.stderr[-300:])
    r = subprocess.run([sys.executable, new_py, "--status"], capture_output=True, text=True, env=env, timeout=60, cwd=TMP)
    t.ok("kept" not in r.stdout and "nfua-fonts" in r.stdout, "--status lists the new commands, no kept old name", r.stdout[-400:])
    r = subprocess.run([sys.executable, new_py, "--undo"], capture_output=True, text=True, env=env, timeout=60, cwd=TMP)
    t.ok(r.returncode == 0 and os.listdir(b) == [] and os.path.isdir(os.path.join(cfg, "win10common"))
         and not [n for n in os.listdir(cfg) if n.startswith("win10common.migrated-")],
         "--undo: every command gone, the old record folder back under its name", (os.listdir(b), os.listdir(cfg), r.stderr[-300:]))
    t.eq(sorted(os.listdir(real_bin)) if os.path.isdir(real_bin) else [], before_real, "the real ~/.local/bin is untouched")


def test_retire_0226():
    """paths.retire / unretire on stand-ins: only after a migration from that folder; never deleted."""
    from nfua_common import paths
    home = os.path.join(TMP, "retire-home")
    cfg = os.path.join(home, ".config")
    os.makedirs(os.path.join(cfg, "win10x"))
    with open(os.path.join(cfg, "win10x", "settings.json"), "w") as f:
        f.write("{}")
    env = {"HOME": home, "XDG_CONFIG_HOME": cfg, "NFUA_HARNESS": "noscreen"}
    t.eq(paths.retire("x", os.path.join(cfg, "win10x"), environ=env), None, "no new folder yet: nothing renamed")
    paths.migrate("x", os.path.join(cfg, "win10x"), environ=env)
    got = paths.retire("x", os.path.join(cfg, "win10x"), environ=env, now=1795000000)
    stamp = time.strftime("%Y%m%d", time.localtime(1795000000))
    t.ok(got == os.path.join(cfg, "win10x.migrated-" + stamp) and os.path.isfile(os.path.join(got, "settings.json"))
         and not os.path.exists(os.path.join(cfg, "win10x")), "after the migration: renamed with the date, contents kept", got)
    t.eq(paths.retire("x", os.path.join(cfg, "win10x"), environ=env), None, "a second call: nothing left to rename")
    t.eq(paths.unretire(os.path.join(cfg, "win10x"), environ=env), os.path.join(cfg, "win10x"), "unretire puts it back")
    t.ok(os.path.isfile(os.path.join(cfg, "win10x", "settings.json")), "...with its contents")
    os.makedirs(os.path.join(cfg, "other"))
    t.eq(paths.retire("x", os.path.join(cfg, "other"), environ=env), None, "a folder the new one was not copied from is left alone")


def test_claude_guard_0231():
    """0.2.31: an install / undo from a Claude session on the real home is refused; a test HOME (or no
    CLAUDE* variable) passes. Every write goes to a fenced path in the test folder either way."""
    import pwd
    real = pwd.getpwuid(os.getuid()).pw_dir
    fake = os.path.join(TMP, "guard-home")
    os.makedirs(fake, exist_ok=True)
    P = automation.session_problem
    t.ok(P({"HOME": real, "CLAUDECODE": "1"}) and "CLAUDECODE" in P({"HOME": real, "CLAUDECODE": "1"}),
         "real HOME + a CLAUDE variable: refused, with the reason")
    t.eq((P({"HOME": fake, "CLAUDECODE": "1"}), P({"HOME": real}), P({"CLAUDE_X": "1"}) != ""), ("", "", True),
         "a test HOME passes; no CLAUDE variable passes; no HOME at all counts as the real one")
    target = os.path.join(TMP, "guard-out", "file.txt")
    script = "\n".join([
        "import sys", "sys.path.insert(0, %r)" % ROOT,
        "from nfua_common import installer",
        "ins = installer.Installer('nfua-guard-test', state_file=%r, fence=%r, quiet=True)" % (os.path.join(TMP, "guard-state.json"), TMP),
        "ins.write(%r, 'x')" % target,
        "print('wrote')", ""])
    for home, claude, want_rc, what in ((real, True, 3, "real HOME + CLAUDE*: Installer.write refuses (exit 3), nothing written"),
                                        (fake, True, 0, "a test HOME + CLAUDE*: Installer.write works"),
                                        (real, False, 0, "the real HOME without any CLAUDE* (a deploy through env -i): works")):
        if os.path.exists(target):
            os.remove(target)
        env = {"PATH": "/usr/bin:/bin", "HOME": home}
        if claude:
            env["CLAUDECODE"] = "1"
        r = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=env, timeout=60, cwd=TMP)
        t.ok(r.returncode == want_rc and os.path.exists(target) == (want_rc == 0)
             and (want_rc == 0 or "refusing to change the real home" in r.stderr), what, (r.returncode, r.stderr[-200:]))
    flags = "\n".join([
        "import sys", "sys.path.insert(0, %r)" % ROOT,
        "from nfua_common.installer import main_flags",
        "sys.exit(main_flags(sys.argv[1:], lambda: print('installed'), lambda: print('undone'), lambda: print('status')))", ""])
    env = {"PATH": "/usr/bin:/bin", "HOME": real, "CLAUDE_CODE_ENTRYPOINT": "x"}
    r1 = subprocess.run([sys.executable, "-c", flags, "--status"], capture_output=True, text=True, env=env, timeout=60, cwd=TMP)
    r2 = subprocess.run([sys.executable, "-c", flags, "--undo"], capture_output=True, text=True, env=env, timeout=60, cwd=TMP)
    r3 = subprocess.run([sys.executable, "-c", flags], capture_output=True, text=True, env=env, timeout=60, cwd=TMP)
    t.ok(r1.returncode == 0 and "status" in r1.stdout and r2.returncode == 3 and "undone" not in r2.stdout
         and r3.returncode == 3 and "installed" not in r3.stdout,
         "main_flags from a Claude session on the real home: --status works, install and --undo refused before they run",
         (r1.returncode, r2.returncode, r3.returncode))
    # read-only actions pass the guard: an extra --…-status (Disk Management's --helper-status) and --dry-run
    flags2 = "\n".join([
        "import sys", "sys.path.insert(0, %r)" % ROOT,
        "from nfua_common.installer import main_flags",
        "sys.exit(main_flags(sys.argv[1:], lambda o: print('installed', sorted(o)), lambda o: print('undone'),",
        "                    lambda o: print('status'), extra={'--helper-status': lambda o: print('hstatus'),",
        "                    '--helper': lambda o: print('helper')}, options=('--dry-run',)))", ""])
    runs = {a: subprocess.run([sys.executable, "-c", flags2] + a.split(), capture_output=True, text=True, env=env,
                              timeout=60, cwd=TMP) for a in ("--helper-status", "--dry-run", "--helper --dry-run", "--helper")}
    t.ok(runs["--helper-status"].returncode == 0 and "hstatus" in runs["--helper-status"].stdout,
         "a --…-status extra is read only: works from a Claude session on the real home", runs["--helper-status"].stderr)
    t.ok(runs["--dry-run"].returncode == 0 and "installed ['--dry-run']" in runs["--dry-run"].stdout
         and runs["--helper --dry-run"].returncode == 0 and "helper" in runs["--helper --dry-run"].stdout,
         "--dry-run (install or an extra) is read only: works", (runs["--dry-run"].stderr, runs["--helper --dry-run"].stderr))
    t.ok(runs["--helper"].returncode == 3 and "helper" not in runs["--helper"].stdout,
         "... but the same extra without --dry-run is refused before it runs", runs["--helper"].returncode)


def test_claude_root_walk_0232():
    """0.2.32 (H-03): as root (sudo drops CLAUDE* from the environment) the guard walks the parents up
    to pid 1 on a fake proc tree, and fails closed on unreadable entries unless HOME is a test HOME.
    User space stays as in 0.2.31: only the own environment counts (env -i deploys pass)."""
    import pwd
    real = pwd.getpwuid(os.getuid()).pw_dir
    proc = os.path.join(TMP, "fake-proc")

    def node(pid, ppid, env, comm="sh"):
        w(os.path.join(proc, str(pid), "environ"), b"".join(b"%s\0" % e.encode() for e in env))
        w(os.path.join(proc, str(pid), "status"), "Name:\t%s\nPid:\t%d\nPPid:\t%d\n" % (comm, pid, ppid))
        w(os.path.join(proc, str(pid), "comm"), comm + "\n")

    # 500 sudo <- 400 bash (Claude shell) <- 300 claude <- 1 ; 600 sudo <- 610 bash (user) <- 620 session <- 1
    node(500, 400, ["PATH=/usr/bin", "HOME=/root"], "sudo")
    node(400, 300, ["PATH=/usr/bin", "CLAUDECODE=1", "HOME=" + real], "bash")
    node(300, 1, ["HOME=" + real, "CLAUDE_CODE_ENTRYPOINT=x"], "claude")
    node(600, 610, ["PATH=/usr/bin", "HOME=/root"], "sudo")
    node(610, 620, ["PATH=/usr/bin", "HOME=" + real], "bash")
    node(620, 1, ["HOME=" + real], "session")
    node(700, 710, ["HOME=/root"], "sudo")                 # 710 is gone (unreadable)
    node(800, 810, ["HOME=/root"], "sudo")
    w(os.path.join(proc, "810", "status"), "Name:\tx\nPPid:\t1\n")   # status readable, environ missing
    w(os.path.join(proc, "900", "environ"), b"HOME=/root\0")         # environ readable, status missing
    P = automation.session_problem
    root_env = {"HOME": "/root", "PATH": "/usr/bin", "SUDO_UID": str(os.getuid())}
    why = P(root_env, euid=0, proc=proc, pid=500)
    t.ok("parent 400 (bash) has CLAUDECODE" in why, "root: a Claude shell two levels up (sudo stripped CLAUDE*): refused", why)
    t.eq(P(root_env, euid=0, proc=proc, pid=600), "", "root: the user's own shell (no CLAUDE* up to pid 1): passes")
    t.eq(P(root_env, euid=1000, proc=proc, pid=500), "", "user space: parents never count (0.2.31 rule kept, env -i deploys pass)")
    t.ok("fail closed" in P(root_env, euid=0, proc=proc, pid=700), "root: an ancestor that is gone: refused (fail closed)")
    t.ok("fail closed" in P(root_env, euid=0, proc=proc, pid=810), "root: an unreadable environ: refused (fail closed)")
    t.ok("fail closed" in P(root_env, euid=0, proc=proc, pid=900), "root: an unreadable status: refused (fail closed)")
    test_env = dict(root_env, HOME=os.path.join(TMP, "guard-home"))
    t.eq((P(test_env, euid=0, proc=proc, pid=700), P(test_env, euid=0, proc=proc, pid=810)), ("", ""),
         "root with a test HOME (the tests' fake roots): unreadable entries are skipped")
    t.ok("parent 400" in P(test_env, euid=0, proc=proc, pid=500), "... but a CLAUDE* parent still refuses with a test HOME")
    t.ok("CLAUDECODE" in P(dict(root_env, CLAUDECODE="1", HOME=real), euid=0, proc=proc, pid=600),
         "root with CLAUDE* in its own environment (sudo -E): refused whatever HOME says")
    node(1000, 1001, ["HOME=/root"]); node(1001, 1000, ["HOME=/root"])
    t.ok("loops" in P(root_env, euid=0, proc=proc, pid=1000), "a looping parent chain: refused")
    # the root walk behind the same call apps use, in a child process: refuse_claude_session exits 3
    script = "\n".join([
        "import sys", "sys.path.insert(0, %r)" % ROOT,
        "from nfua_common import automation",
        "automation.refuse('nfua-guard-test', euid=0, proc=%r, pid=int(sys.argv[1]))" % proc,
        "print('allowed')", ""])
    env = {"PATH": "/usr/bin:/bin", "HOME": real}
    r1 = subprocess.run([sys.executable, "-c", script, "500"], capture_output=True, text=True, env=env, timeout=60, cwd=TMP)
    r2 = subprocess.run([sys.executable, "-c", script, "600"], capture_output=True, text=True, env=env, timeout=60, cwd=TMP)
    t.ok(r1.returncode == 3 and "allowed" not in r1.stdout and "parent 400" in r1.stderr
         and r2.returncode == 0 and "allowed" in r2.stdout,
         "refuse_claude_session as root: exit 3 under a Claude parent, runs under the user's shell",
         (r1.returncode, r1.stderr[-200:], r2.returncode))
    # the real /proc as the user (not root): unchanged 0.2.31 behaviour, no walk
    t.eq(P({"HOME": real, "PATH": "/usr/bin"}), "", "this test process as the user without CLAUDE*: passes (no walk in user space)")


def test_no_install_module_0232():
    """0.2.32 (H-31): apps put the library's folder on sys.path, so nothing importable named `install`
    (or any other plain module) may sit at its root: an app's `import install` must find its own."""
    import keyword
    plain = [n for n in os.listdir(ROOT) if n.endswith(".py") and n[:-3].isidentifier() and not keyword.iskeyword(n[:-3])]
    t.eq(plain, [], "no importable .py file at the library's root (the installer is install-library.py)")
    t.ok(os.path.isfile(os.path.join(ROOT, "install-library.py")) and not os.path.exists(os.path.join(ROOT, "install.py")),
         "install-library.py is there, install.py is gone")
    app = os.path.join(TMP, "app-with-install")
    w(os.path.join(app, "install.py"), "WHO = 'the app'\n")
    probe = "\n".join(["import sys", "sys.path.insert(0, %r)" % ROOT,
                       "try:", "    import install", "    print('found', install.__file__)",
                       "except ModuleNotFoundError:", "    print('none')", ""])
    r = subprocess.run([sys.executable, "-I", "-c", probe], capture_output=True, text=True, timeout=60, cwd=TMP)
    t.eq((r.returncode, r.stdout.strip()), (0, "none"), "`import install` with only the library on sys.path: ModuleNotFoundError")
    probe2 = "\n".join(["import sys", "sys.path.insert(0, %r)" % app, "sys.path.insert(0, %r)" % ROOT,
                        "import install", "print(install.WHO)", ""])
    r = subprocess.run([sys.executable, "-I", "-c", probe2], capture_output=True, text=True, timeout=60, cwd=TMP)
    t.eq(r.stdout.strip(), "the app", "the library put first on sys.path (as apps do) no longer hides the app's own install.py",
         r.stderr[-300:])


def test_active_screens_0245():
    """0.2.45 (AUD-37): shared active-CRTC primary-first scaling ignores disabled connectors and clamps to FIT_MIN_HEIGHT."""
    xr = os.path.join(TMP, "xrandr_0245.txt")
    # Closed-lid 2880x1800 eDP-1 (disabled / no active mode) + primary 24" 1080p HDMI-1
    w(xr, (
        "Screen 0: minimum 8 x 8, current 1920 x 1080, maximum 32767 x 32767\n"
        "eDP-1 connected (normal left inverted right x axis y axis) 302mm x 189mm\n"
        "   2880x1800     60.00 +  120.00\n"
        "HDMI-1 connected primary 1920x1080+0+0 (normal left inverted right x axis y axis) 531mm x 299mm\n"
        "   1920x1080     60.00*+\n"
    ))
    old = {k: os.environ.get(k) for k in ("NFUA_HW_XRANDR", "NFUA_SHELL_SCALE_DEFAULT", "NFUA_SYSROOT")}
    try:
        os.environ["NFUA_HW_XRANDR"] = xr
        os.environ.pop("NFUA_SHELL_SCALE_DEFAULT", None)
        scale._sdefault.clear()
        outs = scale.active_screens()
        t.eq(([o["name"] for o in outs], scale.default_shell_scale()), (["HDMI-1"], 1.0),
             "closed-lid disabled eDP-1 ignored; active 1080p HDMI-1 picks 1.0", outs)

        # Dual active: 2880x1800 primary + 1920x1080 secondary -> clamped so 1080 / s >= 720 (1.5)
        w(xr, (
            "Screen 0: minimum 8 x 8, current 4800 x 1800, maximum 32767 x 32767\n"
            "eDP-1 connected primary 2880x1800+0+0 (normal left inverted right x axis y axis) 302mm x 189mm\n"
            "   2880x1800     60.00*+\n"
            "HDMI-1 connected 1920x1080+2880+0 (normal left inverted right x axis y axis) 531mm x 299mm\n"
            "   1920x1080     60.00*+\n"
        ))
        scale._sdefault.clear()
        t.eq(scale.default_shell_scale(), 1.5,
             "2880x1800 primary + active 1080p monitor steps down from 2.5 to 1.5 to keep >=720 logical px")
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        scale._sdefault.clear()


def test_agent_gates_0246():
    """0.2.46 (M-110): automation / installer / restart gates detect ANTIGRAVITY_* and AGY_* identically to CLAUDE*."""
    import pwd
    from nfua_common import automation
    real = pwd.getpwuid(os.getuid()).pw_dir
    fake = os.path.join(TMP, "agy-guard-home")
    os.makedirs(fake, exist_ok=True)
    t.eq(automation.prefixes(), ("CLAUDE", "ANTIGRAVITY_", "AGY_"), "automation.prefixes() includes all 3 prefixes")
    for var in ("ANTIGRAVITY_AGENT", "ANTIGRAVITY_CONVERSATION_ID", "AGY_BROWSER_ACTIVE_PORT_FILE"):
        t.ok(automation.in_environ({var: "1"}) and automation.is_agent_env_key(var), "detected marker: %s" % var)
        why = automation.session_problem({"HOME": real, var: "1"})
        t.ok(why and var in why, "real HOME + %s refused by installer gate" % var, why)
        t.eq(automation.session_problem({"HOME": fake, var: "1"}), "", "test HOME + %s passes" % var)
    proc = os.path.join(TMP, "fake-proc-0246")
    for pid, ppid, env, comm in (
        (510, 410, ["HOME=/root"], "sudo"),
        (410, 310, ["HOME=" + real, "ANTIGRAVITY_AGENT=1"], "bash"),
        (310, 1, ["HOME=" + real], "agent"),
        (520, 420, ["HOME=/root"], "sudo"),
        (420, 320, ["HOME=" + real, "AGY_SESSION=1"], "sh"),
        (320, 1, ["HOME=" + real], "agent"),
    ):
        w(os.path.join(proc, str(pid), "environ"), b"".join(b"%s\0" % e.encode() for e in env))
        w(os.path.join(proc, str(pid), "status"), "Name:\t%s\nPid:\t%d\nPPid:\t%d\n" % (comm, pid, ppid))
        w(os.path.join(proc, str(pid), "stat"), "%d (%s) S %d 1 1 0\n" % (pid, comm, ppid))
        w(os.path.join(proc, str(pid), "comm"), comm + "\n")
    root_env = {"HOME": "/root", "PATH": "/usr/bin", "SUDO_UID": str(os.getuid())}
    t.ok("parent 410 (bash) has ANTIGRAVITY_AGENT" in automation.session_problem(root_env, euid=0, proc=proc, pid=510),
         "root walk catches ANTIGRAVITY_* ancestor")
    t.ok("parent 420 (sh) has AGY_SESSION" in automation.session_problem(root_env, euid=0, proc=proc, pid=520),
         "root walk catches AGY_* ancestor")
    t.eq((automation.agent_in_tree(510, proc=proc), automation.agent_in_tree(520, proc=proc)), (410, 420),
         "automation.agent_in_tree finds ANTIGRAVITY_* and AGY_* parent pids")
    w(os.path.join(proc, "530", "environ"), b"HOME=/\0")
    w(os.path.join(proc, "530", "status"), "Name:\tx\nPid:\t530\nPPid:\t0\n")
    w(os.path.join(proc, "530", "stat"), "530 (x) S 0 1 1 0\n")
    w(os.path.join(proc, "530", "comm"), "x\n")
    t.eq((automation.agent_in_tree(0, proc=proc), automation.agent_in_tree(-1, proc=proc),
          automation.agent_in_tree(530, proc=proc)), (-1, -1, -1),
         "agent_in_tree fails closed (-1) for pid <= 0 or ppid == 0")
    t.eq(os.environ.get("NFUA_SYSTEM_XFCONF_DIR"), "", "noscreen harness isolates NFUA_SYSTEM_XFCONF_DIR='' by default")


def test_signin_recursion_and_fallback_0246():
    """0.2.46 (M-112): nfua-scale-signin --sh without scale.json or $NFUA_SHELL_SCALE finishes <0.5s,
    emits 1.5x QT_SCREEN_SCALE_FACTORS, and upgrades NFUA-100 -> NFUA-150 from system xdg fallback."""
    import time
    from nfua_common import hw, signin
    home = os.path.join(TMP, "m112-home")
    cfg = os.path.join(home, ".config")
    data = os.path.join(home, ".local", "share")
    state = os.path.join(home, ".local", "state")
    cache = os.path.join(home, ".cache")
    sys_xf = os.path.join(TMP, "m112-sys-xfconf")
    os.makedirs(cfg, exist_ok=True)
    os.makedirs(state, exist_ok=True)
    os.makedirs(cache, exist_ok=True)
    for th in ("NFUA-100", "NFUA-150"):
        p = os.path.join(data, "themes", th, "xfwm4", "themerc")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").close()
    w(os.path.join(sys_xf, "xfwm4.xml"),
      '<?xml version="1.0" encoding="UTF-8"?>\n'
      '<channel name="xfwm4" version="1.0">\n'
      '  <property name="general" type="empty">\n'
      '    <property name="theme" type="string" value="NFUA-100"/>\n'
      '  </property>\n'
      '</channel>\n')
    xr = os.path.join(TMP, "m112-xrandr.txt")
    # 1.5x 2880x1800 style EDID/DPI (488mm x 305mm -> ~150 dpi -> 1.5x)
    w(xr,
      "Screen 0: minimum 8 x 8, current 2880 x 1800, maximum 32767 x 32767\n"
      "eDP-1 connected primary 2880x1800+0+0 (normal left inverted right x axis y axis) 488mm x 305mm\n"
      "   2880x1800     60.00*+\n")
    # Verify hw.displays(include_scale=False) omits scale and avoids recursion
    old_xr = os.environ.get(hw.ENV_XRANDR)
    os.environ[hw.ENV_XRANDR] = xr
    try:
        raw_outs = hw.displays(include_scale=False, current_only=True)
        t.eq((len(raw_outs), "scale" in raw_outs[0]), (1, False),
             "hw.displays(include_scale=False) does not touch shell_scale or set 'scale'")
    finally:
        if old_xr is None:
            os.environ.pop(hw.ENV_XRANDR, None)
        else:
            os.environ[hw.ENV_XRANDR] = old_xr

    # Re-entrancy guard unit test on default_shell_scale
    scale._default_tls.active = True
    try:
        old_def = os.environ.pop(scale.ENV_SCALE_DEFAULT, None)
        t.eq(scale.default_shell_scale(), scale.DEFAULT_SHELL_SCALE,
             "default_shell_scale re-entrancy guard returns 1.0 immediately")
    finally:
        scale._default_tls.active = False
        if old_def is not None:
            os.environ[scale.ENV_SCALE_DEFAULT] = old_def

    # Mandatory regression test: nfua-scale-signin --sh with NO scale.json and NO NFUA_SHELL_SCALE
    env = {k: v for k, v in os.environ.items()
           if k not in ("NFUA_SHELL_SCALE", "NFUA_SHELL_SCALE_DEFAULT", "NFUA_SHELL_SCALE_FILE", "W10_SHELL_SCALE",
                        "W10_SHELL_SCALE_DEFAULT", "W10_SHELL_SCALE_FILE", "DISPLAY", "W")}
    env.update({
        "HOME": home, "XDG_CONFIG_HOME": cfg, "XDG_DATA_HOME": data, "XDG_STATE_HOME": state,
        "XDG_CACHE_HOME": cache, "XDG_DATA_DIRS": "/usr/local/share:/usr/share",
        "PYTHONPATH": ROOT, "NFUA_COMMON": ROOT, "NFUA_SCALE_LAUNCHER": "1",
        "NFUA_HW_XRANDR": xr, "NFUA_SYSTEM_XFCONF_DIR": sys_xf,
        "XCURSOR_PATH": os.path.join(TMP, "no-cursors"),
        "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent/nfua-test-bus",
    })
    t0 = time.monotonic()
    r = subprocess.run([sys.executable, "-m", "nfua_common.signin", "--sh"],
                       capture_output=True, text=True, env=env, timeout=10)
    dt = time.monotonic() - t0
    t.ok(r.returncode == 0 and dt < 0.5,
         "nfua-scale-signin --sh without scale.json completes in <0.5s (%.3fs)" % dt, (r.returncode, dt, r.stderr))
    t.ok("export QT_SCREEN_SCALE_FACTORS='1.5;1.5;1.5;1.5;1.5;1.5;1.5;1.5'" in r.stdout,
         "nfua-scale-signin --sh emits exact 1.5x QT_SCREEN_SCALE_FACTORS", r.stdout)
    t.ok("export WINIT_X11_SCALE_FACTOR=1.5\n" in r.stdout,
         "nfua-scale-signin --sh emits exact 1.5x WINIT_X11_SCALE_FACTOR", r.stdout)

    # Also verify NFUA-100 -> NFUA-150 upgrade detection from system xdg fallback when user xfwm4.xml is absent
    rd = subprocess.run([sys.executable, "-m", "nfua_common.signin", "--dry-run"],
                        capture_output=True, text=True, env=env, timeout=10)
    import json as _json
    pl = _json.loads(rd.stdout) if rd.returncode == 0 else {}
    t.eq((pl.get("scale"), pl.get("theme_now"), pl.get("targets", {}).get("xfwm4:/general/theme")),
         (1.5, "NFUA-100", ["string", "NFUA-150"]),
         "system xdg xfwm4.xml fallback detects NFUA-100 and plans NFUA-150 upgrade on boot #1", pl)


for fn in (test_layout, test_finding_the_library, test_scale_from_screen, test_active_screens_0245, test_stage, test_library_install_0226, test_retire_0226, test_claude_guard_0231, test_claude_root_walk_0232,
           test_no_install_module_0232, test_agent_gates_0246, test_signin_recursion_and_fallback_0246):
    t.section(fn)
rc = t.finish()
if rc == 0 and os.path.realpath(TMP).startswith(os.path.realpath(BASE) + os.sep):
    shutil.rmtree(TMP, ignore_errors=True)
else:
    print("kept:", TMP)
sys.exit(rc)
