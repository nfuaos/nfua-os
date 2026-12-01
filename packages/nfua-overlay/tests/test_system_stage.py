#!/usr/bin/env python3
"""Contract K1/K2 packaging stage test, M-152 offscreen launch smoke, and M-110/M-126 gates."""
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from nfua_overlay import wire  # noqa: E402,F401
from nfua_common import automation, instance, packaging  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
from nfua_overlay import APP, SHORT, gate  # noqa: E402

LIB = "/usr/lib/nfua/" + APP
AUTO = "/etc/xdg/xdg-nfua/autostart/%s.desktop" % APP
SIZES = (16, 24, 32, 48, 64, 128, 256)
t = Checks("system stage")


def _read(run, p, mode="r"):
    with open(run.dest + p, mode) as f:
        return f.read()


def _keys(text, section="[Desktop Entry]"):
    out, inside = {}, False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("["):
            inside = s == section
        elif inside and "=" in line:
            k, v = line.split("=", 1)
            out[k] = v
    return out


def sec_staged_tree():
    runs = [stage.run(os.path.join(ROOT, "install.py"), timeout=600) for _ in range(2)]
    run = runs[0]
    must = [
        "/usr/bin/" + APP,
        "/usr/share/applications/%s.desktop" % APP,
        AUTO,
        LIB + "/run.py",
        LIB + "/nfua-overlay-x",
        LIB + "/assets/slots.json",
        LIB + "/nfua_overlay/__init__.py",
        LIB + "/nfua_overlay/gate.py",
        LIB + "/nfua_overlay/hotkeys.py",
        LIB + "/nfua_overlay/wire.py",
        LIB + "/nfua_overlay/ui/app.py",
    ]
    must += ["/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP) for z in SIZES]
    rep = stage.check(t, run, arch="amd64", must=must, autostart=[APP], allow_warnings=False)
    staged = set(run.staged)
    if run.rc == 0:
        t.eq(rep.get("elf"), [LIB + "/nfua-overlay-x"],
             "nfua-overlay-x is the only ELF staged (compiled fresh, not copied from build/)", rep.get("elf"))
        t.eq(oct(os.stat(run.dest + LIB + "/nfua-overlay-x").st_mode & 0o777), "0o755",
             "nfua-overlay-x is executable (0755)")
        t.eq(_read(run, "/usr/bin/" + APP),
             '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB,
             "/usr/bin/nfua-overlay wrapper targets installed run.py")
        d = _keys(_read(run, "/usr/share/applications/%s.desktop" % APP))
        t.eq((d.get("Exec"), d.get("Icon"), d.get("StartupWMClass"), d.get("Actions")),
             (APP, APP, APP, "settings;benchmarks;"),
             "desktop entry keys", d)
        a = _keys(_read(run, AUTO))
        t.eq((a.get("Exec"), a.get("OnlyShowIn"), a.get("NoDisplay")),
             (APP + " --key-helper", "XFCE;", "true"),
             "autostart entry keys in xdg-nfua", a)
        repo_only = [
            p for p in staged
            if p.startswith(LIB + "/") and p[len(LIB) + 1:].split("/")[0]
            in ("build", "src", "probes", "shots", "tests", "packaging", "install.py", ".git", "README.md")
        ]
        t.eq(repo_only, [], "no repo-only or build-scratch files staged", repo_only)
        t.eq([p for p in staged if p.startswith(("/etc/xdg/autostart/", "/usr/local/"))], [],
             "nothing staged in plain /etc/xdg/autostart or /usr/local")
        t.ok('"Claude"' not in _read(run, LIB + "/nfua_overlay/wire.py"),
             "staged wire.py contains no hardcoded user folder layout")
        # Verify hotkeys.HELPER resolves to packaged /usr/lib/nfua/nfua-overlay/nfua-overlay-x
        r_hlp = subprocess.run(
            [sys.executable, "-c",
             "import sys; sys.path.insert(0, %r); from nfua_overlay import wire, hotkeys; print(hotkeys.HELPER)"
             % (run.dest + LIB)],
            capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "NFUA_COMMON": wire.library_dir() or ""},
        )
        t.eq(r_hlp.returncode, 0, "staged hotkeys module imports cleanly", r_hlp.stderr)
        t.eq(r_hlp.stdout.strip(), run.dest + LIB + "/nfua-overlay-x",
             "staged hotkeys.HELPER resolves to compiled nfua-overlay-x")
        if runs[1].rc == 0:
            t.eq(sorted(run.files), sorted(runs[1].files), "two staged builds produce identical file lists")
            t.ok(all(_read(run, "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb")
                     == _read(runs[1], "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb")
                     for z in SIZES),
                 "two staged builds produce identical hicolor icon bytes")
    for r in runs:
        r.cleanup()


def sec_package_toml_and_git():
    rep = packaging.check_repo(ROOT)
    t.eq(rep["problems"], [], "packaging/package.toml passes K2 check with 0 problems", rep["problems"])
    t.eq(rep["warnings"], [], "packaging/package.toml has 0 warnings", rep["warnings"])
    pkg = rep.get("data") or {}
    if "package" in pkg:
        pkg = pkg["package"]
    t.eq((pkg.get("name"), pkg.get("architecture"), rep.get("version")),
         ("nfua-overlay", "amd64", "0.1.0"),
         "package metadata matches nfua-overlay amd64 0.1.0")
    deps = set(pkg.get("depends") or [])
    for d in ("python3", "python3-nfua-common", "python3-pyqt6", "ffmpeg", "libx11-6", "libxi6", "libxft2", "libc6"):
        t.ok(d in deps, "depends includes %s" % d, deps)

    r_git = subprocess.run(["git", "-C", ROOT, "ls-files", "-z"], capture_output=True)
    if r_git.returncode == 0:
        tracked = [p for p in r_git.stdout.decode("utf-8", "replace").split("\0") if p]
        elves = []
        for rel in tracked:
            p = os.path.join(ROOT, rel)
            if os.path.isfile(p) and not os.path.islink(p):
                with open(p, "rb") as f:
                    if f.read(4) == b"\x7fELF":
                        elves.append(rel)
        t.eq(elves, [], "zero tracked ELFs in git ls-files", elves)


def _smoke_launch(flags, expect_key):
    with tempfile.TemporaryDirectory(prefix="nfua-ov-smoke-") as td:
        hm = os.path.join(td, "home")
        rt = os.path.join(td, "run")
        os.makedirs(hm)
        os.makedirs(rt, mode=0o700)
        env = {k: v for k, v in os.environ.items()
               if not automation.is_marker(k) and k not in (
                   "DISPLAY", "WAYLAND_DISPLAY", "QT_SCALE_FACTOR", "QT_ENABLE_HIGHDPI_SCALING",
                   "NFUA_COMMON_ENV_SAVED")}
        env.update(
            HOME=hm,
            XDG_CONFIG_HOME=os.path.join(hm, ".config"),
            XDG_DATA_HOME=os.path.join(hm, ".local", "share"),
            XDG_CACHE_HOME=os.path.join(hm, ".cache"),
            XDG_STATE_HOME=os.path.join(hm, ".local", "state"),
            XDG_RUNTIME_DIR=rt,
            QT_QPA_PLATFORM="offscreen",
            QT_SCREEN_SCALE_FACTORS="2",
            NFUA_OVERLAY_GSR="/nonexistent/gpu-screen-recorder",
            NFUA_OVERLAY_BENCH=os.path.join(td, "Benchmarks"),
            NFUA_OVERLAY_PANEL_IDLE_MS="60000",
        )
        sock = os.path.join(rt, "nfua", "%s-panel.sock" % APP)
        sock_alt = os.path.join(rt, "%s-panel-%d.sock" % (APP, os.getuid()))
        proc = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "run.py")] + flags,
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        st = None
        try:
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    break
                for sp in (sock, sock_alt):
                    rep = instance.ask(sp, "STATE", timeout=0.4)
                    if rep:
                        try:
                            d = json.loads(rep)
                            if d.get(expect_key):
                                st = d
                                instance.ask(sp, "QUIT", timeout=2.0)
                                break
                        except ValueError:
                            pass
                if st is not None:
                    break
                time.sleep(0.05)
            t.ok(st is not None and st.get(expect_key) is True,
                 "M-152 run.py %s opens cleanly offscreen (%s=True)" % (" ".join(flags) or "(panel)", expect_key), st)
            out, err = proc.communicate(timeout=10)
        except Exception:
            proc.kill()
            out, err = proc.communicate(timeout=3)
            raise
        t.eq(proc.returncode, 0, "M-152 run.py %s exits 0" % (" ".join(flags) or "(panel)"), err or out)
        t.ok("Traceback" not in err and "NameError" not in err,
             "M-152 run.py %s stderr has no Traceback or NameError" % (" ".join(flags) or "(panel)"), err)


def sec_offscreen_smoke():
    _smoke_launch([], "open")
    _smoke_launch(["--settings"], "settings_open")
    _smoke_launch(["--benchmarks"], "bench_open")


def sec_automation_gates():
    base_env = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
    for marker in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        t.ok(gate.gate({marker: "1"}) is not None, "M-110 gate.gate refuses %s" % marker)
        ev = dict(base_env, **{marker: "1"})
        for cli_args in (["--set", "fps=30"], ["--replay", "on"], ["--record", "start"],
                         ["--mic", "mute"], ["--key-helper"], ["--bench", "start"]):
            r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py")] + cli_args,
                               env=ev, capture_output=True, text=True, timeout=20)
            t.ok(r.returncode != 0, "M-110 run.py %s refused under %s" % (" ".join(cli_args), marker),
                 (r.returncode, r.stdout, r.stderr))
        for ro_args in (["--status"], ["--keys", "--json"], ["--plan"], ["--hud-env", "pro"]):
            r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py")] + ro_args,
                               env=ev, capture_output=True, text=True, timeout=20)
            t.eq(r.returncode, 0, "read-only run.py %s allowed under %s" % (" ".join(ro_args), marker), r.stderr)

        # install.py / --undo refused (exit 3) on real home under agent markers
        real_home = pwd.getpwuid(os.getuid()).pw_dir
        ev_real = dict(base_env, HOME=real_home, **{marker: "1"})
        for inst_args in ([], ["--undo"]):
            ri = subprocess.run([sys.executable, os.path.join(ROOT, "install.py")] + inst_args,
                                env=ev_real, capture_output=True, text=True, timeout=20)
            t.eq(ri.returncode, 3, "M-110 install.py %s exits 3 on real home under %s" %
                 (" ".join(inst_args) or "(install)", marker), ri.stderr)

    # peer_gate fail-closed and ANTIGRAVITY_/AGY_ detection
    t.ok(gate.peer_gate(0) is not None, "peer_gate(0) fails closed")
    t.ok(gate.peer_gate(99999999) is not None, "peer_gate(nonexistent) fails closed")
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                         env=dict(base_env, ANTIGRAVITY_AGENT="1"))
    try:
        time.sleep(0.1)
        t.ok(gate.peer_gate(p.pid) is not None, "M-110 peer_gate refuses ANTIGRAVITY_AGENT child")
    finally:
        p.kill()
        p.wait()

    # M-126: 0.2.47 UID-0 ancestor PermissionError boundary on fake /proc
    td = tempfile.mkdtemp(prefix="nfua-ov-proc-")
    try:
        for pid, ppid, uid_val, env_bytes in (
            (1, 0, 0, b"PATH=/sbin\0"),
            (500, 1, 0, b"PATH=/sbin\0"),
            (600, 500, os.getuid(), b"PATH=/usr/bin\0"),
        ):
            pd = os.path.join(td, str(pid))
            os.makedirs(pd)
            with open(os.path.join(pd, "stat"), "w") as f:
                f.write("%d (proc) S %d 1 1 0 -1 0 0 0 0 0 0 0 0 20 0 1 0 1 0 0 0 0\n" % (pid, ppid))
            with open(os.path.join(pd, "environ"), "wb") as f:
                f.write(env_bytes)

        orig_geteuid = os.geteuid
        orig_stat = os.stat
        orig_open = open

        class _FakeStat:
            def __init__(self, st_uid):
                self.st_uid = st_uid

        def fake_stat(path, *a, **kw):
            if path == os.path.join(td, "500"):
                return _FakeStat(0)
            if path == os.path.join(td, "600"):
                return _FakeStat(os.getuid())
            return orig_stat(path, *a, **kw)

        def fake_open(file, *a, **kw):
            if file == os.path.join(td, "500", "environ"):
                raise PermissionError(13, "Permission denied")
            return orig_open(file, *a, **kw)

        import builtins
        os.geteuid = lambda: os.getuid() if os.getuid() != 0 else 1000
        os.stat = fake_stat
        builtins.open = fake_open
        try:
            t.eq(automation.in_tree(600, proc=td), None,
                 "M-126 non-root UID-0 ancestor PermissionError stops cleanly (None)")
        finally:
            os.geteuid = orig_geteuid
            os.stat = orig_stat
            builtins.open = orig_open

        # Agent ancestor at same UID still caught
        with open(os.path.join(td, "500", "environ"), "wb") as f:
            f.write(b"AGY_SESSION=1\0")
        os.stat = lambda path, *a, **kw: _FakeStat(os.getuid()) if path.startswith(td) else orig_stat(path, *a, **kw)
        try:
            t.eq(automation.in_tree(600, proc=td), 500,
                 "M-126 same-UID agent ancestor still caught")
        finally:
            os.stat = orig_stat
    finally:
        shutil.rmtree(td, ignore_errors=True)


t.section(sec_staged_tree, "staged tree")
t.section(sec_package_toml_and_git, "package.toml and git")
t.section(sec_offscreen_smoke, "M-152 offscreen launch smoke")
t.section(sec_automation_gates, "M-110 and M-126 automation gates")
sys.exit(t.finish())
