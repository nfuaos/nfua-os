#!/usr/bin/env python3
"""Contract K1/K2 packaging stage test, M-152 offscreen launch smoke, and M-110/M-126 gates."""
import hashlib
import json
import os
import pwd
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from nfua_phonelink import wire  # noqa: E402,F401
from nfua_common import automation, instance, packaging  # noqa: E402
from nfua_common.testing import require_harness, stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
from nfua_phonelink import APP, COMMAND, DISPLAY_NAME, VERSION, dbus_api, safety  # noqa: E402

require_harness()

LIB = "/usr/lib/nfua/" + COMMAND
AUTO = "/etc/xdg/xdg-nfua/autostart/%s-daemon.desktop" % COMMAND
SIZES = (16, 24, 32, 48, 64, 128, 256)
REPO_ONLY = ("shots", "build", "tests", "packaging", "install.py", ".git", "README.md", "LICENSE")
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


def _digest(run):
    out = {}
    for rel in run.files:
        p = os.path.join(run.dest, rel)
        out[rel] = ("link", os.readlink(p)) if os.path.islink(p) else (
            "%o" % (os.stat(p).st_mode & 0o777), hashlib.sha256(open(p, "rb").read()).hexdigest())
    return out


def _smoke_launch(entry_py, flags, expect_page=None, expect_reply=False):
    with tempfile.TemporaryDirectory(prefix="nfua-pl-smoke-") as td:
        hm = os.path.join(td, "home")
        rt = os.path.join(td, "run")
        os.makedirs(hm)
        os.makedirs(rt, mode=0o700)
        env = {k: v for k, v in os.environ.items()
               if not automation.is_marker(k) and k not in (
                   "DISPLAY", "WAYLAND_DISPLAY", "QT_SCALE_FACTOR", "QT_ENABLE_HIGHDPI_SCALING",
                   "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER", "NFUA_COMMON_ENV_SAVED",
                   "NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY", "NFUA_PHONELINK_TEST",
                   "NFUA_PHONELINK_FENCE", "NFUA_COMMON_RESTART_TEST")}
        env.update(
            HOME=hm,
            XDG_CONFIG_HOME=os.path.join(hm, ".config"),
            XDG_DATA_HOME=os.path.join(hm, ".local", "share"),
            XDG_CACHE_HOME=os.path.join(hm, ".cache"),
            XDG_STATE_HOME=os.path.join(hm, ".local", "state"),
            XDG_RUNTIME_DIR=rt,
            QT_QPA_PLATFORM="offscreen",
            NFUA_COMMON=wire.library_dir() or "",
            NFUA_PHONELINK_READONLY="1",
        )
        sock = os.path.join(rt, "nfua", "%s.sock" % COMMAND)
        sock_alt = os.path.join(rt, "%s-%d.sock" % (COMMAND, os.getuid()))
        proc = subprocess.Popen(
            [sys.executable, entry_py] + flags,
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        label = "%s %s" % (os.path.relpath(entry_py, ROOT) if entry_py.startswith(ROOT) else "staged/run.py",
                           " ".join(flags) or "(main)")
        try:
            if expect_reply:
                time.sleep(0.8)
                t.ok(proc.poll() is None, "M-152 %s stays alive offscreen before signal" % label)
                proc.send_signal(signal.SIGTERM)
                out, err = proc.communicate(timeout=10)
                t.ok(proc.returncode in (0, 1), "M-152 %s exits cleanly on SIGTERM" % label,
                     (proc.returncode, err or out))
            else:
                st = None
                deadline = time.monotonic() + 15.0
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        break
                    for sp in (sock, sock_alt):
                        rep = instance.ask(sp, "STATE", timeout=0.4)
                        if rep:
                            try:
                                d = json.loads(rep)
                                if d.get("painted") and (expect_page is None or d.get("page") == expect_page):
                                    st = d
                                    instance.ask(sp, "QUIT", timeout=2.0)
                                    break
                            except ValueError:
                                pass
                    if st is not None:
                        break
                    time.sleep(0.05)
                t.ok(st is not None and st.get("painted") is True,
                     "M-152 %s opens and paints offscreen (page=%r)" % (label, expect_page), st)
                if st is None and proc.poll() is None:
                    proc.terminate()
                out, err = proc.communicate(timeout=10)
                t.eq(proc.returncode, 0, "M-152 %s exits 0" % label, err or out)
            t.ok("Traceback" not in err and "NameError" not in err,
                 "M-152 %s stderr has no Traceback or NameError" % label, err)
        except Exception:
            proc.kill()
            out, err = proc.communicate(timeout=3)
            raise


def sec_staged_tree():
    runs = [stage.run(os.path.join(ROOT, "install.py"), timeout=600) for _ in range(2)]
    run = runs[0]
    must = [
        "/usr/bin/" + COMMAND,
        "/usr/share/applications/%s.desktop" % COMMAND,
        AUTO,
        LIB + "/run.py",
        LIB + "/assets/slots.json",
        LIB + "/nfua_phonelink/__init__.py",
        LIB + "/nfua_phonelink/wire.py",
        LIB + "/nfua_phonelink/safety.py",
        LIB + "/nfua_phonelink/dbus_api.py",
        LIB + "/nfua_phonelink/daemon.py",
        LIB + "/nfua_phonelink/ui/app.py",
        LIB + "/nfua_phonelink/ui/window.py",
    ]
    must += ["/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, COMMAND) for z in SIZES]
    rep = stage.check(t, run, arch="all", must=must, autostart=[COMMAND + "-daemon"], allow_warnings=False)
    staged = set(run.staged)
    if run.rc == 0:
        t.eq(rep.get("elf"), [], "no ELF files staged (architecture all)", rep.get("elf"))
        t.eq(_read(run, "/usr/bin/" + COMMAND),
             '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB,
             "/usr/bin/nfua-phonelink wrapper targets installed run.py")
        d = _keys(_read(run, "/usr/share/applications/%s.desktop" % COMMAND))
        t.eq((d.get("Exec"), d.get("Icon"), d.get("StartupWMClass"), d.get("Name")),
             (COMMAND, COMMAND, COMMAND, DISPLAY_NAME),
             "desktop entry keys", d)
        a = _keys(_read(run, AUTO))
        t.eq((a.get("Exec"), a.get("OnlyShowIn"), a.get("NoDisplay"), a.get("StartupNotify")),
             (COMMAND + " --start", "XFCE;", "true", "false"),
             "autostart entry keys in xdg-nfua", a)
        pngs = [_read(run, "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, COMMAND), "rb") for z in SIZES]
        t.ok(all(p[:8] == b"\x89PNG\r\n\x1a\n" for p in pngs), "every staged hicolor icon is a PNG")
        repo_only = [
            p for p in staged
            if p.startswith(LIB + "/") and p[len(LIB) + 1:].split("/")[0] in REPO_ONLY
        ]
        t.eq(repo_only, [], "no repo-only or build files staged", repo_only)
        t.eq([p for p in staged if p.startswith(("/etc/xdg/autostart/", "/usr/local/"))], [],
             "nothing staged in plain /etc/xdg/autostart or /usr/local")
        t.ok(not os.path.exists(os.path.join(run.dest, ".nfua-build")),
             "no .nfua-build scratch dir left in destdir")
        staged_wire = _read(run, LIB + "/nfua_phonelink/wire.py")
        t.ok('"Claude"' not in staged_wire and "getpwuid" not in staged_wire,
             "staged wire.py contains no hardcoded user folder layout")
        bad = []
        for p in staged:
            if p.startswith(LIB + "/"):
                with open(run.dest + p, "rb") as f:
                    script = f.read(2) == b"#!"
                if bool(os.stat(run.dest + p).st_mode & 0o111) != script:
                    bad.append(p)
        t.eq(bad, [], "executable bit exactly on #! scripts inside %s" % LIB)
        if runs[1].rc == 0:
            t.eq(sorted(run.files), sorted(runs[1].files), "two staged builds emit identical file lists")
            t.eq(_digest(runs[1]), _digest(run), "two staged builds emit identical bytes and modes")

        # Staged run.py works with $NFUA_COMMON (CLI + offscreen smoke)
        with tempfile.TemporaryDirectory(prefix="nfua-pl-staged-") as hm:
            env = {
                "PATH": "/usr/bin:/bin",
                "HOME": hm,
                "LANG": "C.UTF-8",
                "XDG_CONFIG_HOME": hm + "/.config",
                "XDG_DATA_HOME": hm + "/.local/share",
                "XDG_CACHE_HOME": hm + "/.cache",
                "XDG_RUNTIME_DIR": hm,
                "NFUA_COMMON": wire.library_dir() or "",
                "DBUS_SESSION_BUS_ADDRESS": os.environ.get("DBUS_SESSION_BUS_ADDRESS", ""),
            }
            staged_run = run.dest + LIB + "/run.py"
            rv = subprocess.run(["/usr/bin/python3", "-B", staged_run, "--version"],
                                env=env, capture_output=True, text=True, timeout=30)
            t.eq((rv.returncode, rv.stdout.strip()), (0, "%s %s" % (COMMAND, VERSION)),
                 "staged run.py --version answers cleanly", rv.stderr)
            rs = subprocess.run(["/usr/bin/python3", "-B", staged_run, "--status", "--json"],
                                env=env, capture_output=True, text=True, timeout=30)
            try:
                st_data = json.loads(rs.stdout)
            except ValueError:
                st_data = None
            t.eq((rs.returncode, (st_data or {}).get("app"), (st_data or {}).get("running")),
                 (0, COMMAND, False), "staged run.py --status --json reports not running", rs.stderr)
        _smoke_launch(run.dest + LIB + "/run.py", [], expect_page="offline")

    # Empty / missing --destdir exits 2 cleanly and writes nothing; cleanup removes temp staging dir
    with tempfile.TemporaryDirectory(prefix="nfua-pl-empty-") as hm:
        env = {"PATH": "/usr/bin:/bin", "HOME": hm, "NFUA_COMMON": wire.library_dir() or ""}
        for argv in (["--system"], ["--system", "--destdir", ""]):
            r = subprocess.run([sys.executable, "-I", "-B", os.path.join(ROOT, "install.py")] + argv,
                               env=env, capture_output=True, text=True, timeout=30)
            t.eq(r.returncode, 2, "install.py %s exits 2" % " ".join(argv), r.stderr)
        t.eq(os.listdir(hm), [], "empty/missing destdir wrote nothing into HOME")

    base_dir = run.base
    for r in runs:
        r.cleanup()
    t.ok(not os.path.exists(base_dir), "stage cleanup removed temporary destdir root")


def sec_package_toml_and_git():
    rep = packaging.check_repo(ROOT)
    t.eq(rep["problems"], [], "packaging/package.toml passes K2 check with 0 problems", rep["problems"])
    t.eq(rep["warnings"], [], "packaging/package.toml has 0 warnings", rep["warnings"])
    pkg = rep.get("data") or {}
    if "package" in pkg:
        pkg = pkg["package"]
    t.eq((pkg.get("name"), pkg.get("architecture"), rep.get("version")),
         (COMMAND, "all", VERSION),
         "package metadata matches %s all %s" % (COMMAND, VERSION))
    deps = set(pkg.get("depends") or [])
    for d in ("python3", "python3-nfua-common", "python3-pyqt6", "python3-gi",
              "gir1.2-glib-2.0", "gir1.2-gtk-3.0", "python3-cryptography", "glib-networking"):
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


def sec_offscreen_smoke():
    repo_run = os.path.join(ROOT, "run.py")
    _smoke_launch(repo_run, [], expect_page="offline")
    _smoke_launch(repo_run, ["--settings"], expect_page="offline")
    _smoke_launch(repo_run, ["--reply", "dev1", "--reply-id", "rep1", "--app", "Chat", "--title", "Hi", "--text", "Ok"],
                  expect_reply=True)


def sec_automation_gates():
    base_env = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
    real_home = pwd.getpwuid(os.getuid()).pw_dir
    for marker in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        t.ok(safety.gate({marker: "1"}) is not None, "M-110 safety.gate refuses %s" % marker)
        ev = dict(base_env, **{marker: "1"})
        for cli_args in (["--daemon"], ["--send", "/etc/hosts"], ["--ring"], ["--refresh"], ["--connect", "127.0.0.1"]):
            r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py")] + cli_args,
                               env=ev, capture_output=True, text=True, timeout=20)
            t.ok(r.returncode != 0, "M-110 run.py %s refused under %s" % (" ".join(cli_args), marker),
                 (r.returncode, r.stdout, r.stderr))
        for ro_args in (["--version"], ["--status", "--json"], ["--list", "--json"]):
            r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py")] + ro_args,
                               env=ev, capture_output=True, text=True, timeout=20)
            t.eq(r.returncode, 0, "read-only run.py %s allowed under %s" % (" ".join(ro_args), marker), r.stderr)

        ev_real = dict(base_env, HOME=real_home, **{marker: "1"})
        for inst_args in ([], ["--undo"]):
            ri = subprocess.run([sys.executable, os.path.join(ROOT, "install.py")] + inst_args,
                                env=ev_real, capture_output=True, text=True, timeout=20)
            t.eq(ri.returncode, 3, "M-110 install.py %s exits 3 on real home under %s" %
                 (" ".join(inst_args) or "(install)", marker), ri.stderr)

    # M-126: 0.2.47 UID-0 ancestor PermissionError boundary on fake /proc
    td = tempfile.mkdtemp(prefix="nfua-pl-proc-")
    try:
        for pid, ppid, env_bytes in (
            (1, 0, b"PATH=/sbin\0"),
            (500, 1, b"PATH=/sbin\0"),
            (600, 500, b"PATH=/usr/bin\0"),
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

        class _FakeVariant:
            def __init__(self, val):
                self._val = val

            def unpack(self):
                return self._val

        class _FakeBus:
            def __init__(self, pid):
                self._pid = pid

            def call_sync(self, *_a):
                return _FakeVariant((self._pid,))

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
        orig_in_harness = safety.in_harness
        os.geteuid = lambda: os.getuid() if os.getuid() != 0 else 1000
        os.stat = fake_stat
        builtins.open = fake_open
        safety.in_harness = lambda *_a, **_kw: False
        try:
            t.eq(automation.in_tree(600, proc=td), None,
                 "M-126 non-root UID-0 ancestor PermissionError stops cleanly (None)")
            t.eq(dbus_api.caller_from_agent(_FakeBus(600), ":1.1", proc=td), False,
                 "M-126 caller_from_agent allows caller whose UID-0 ancestor is unreadable")
        finally:
            os.geteuid = orig_geteuid
            os.stat = orig_stat
            builtins.open = orig_open
            safety.in_harness = orig_in_harness

        with open(os.path.join(td, "500", "environ"), "wb") as f:
            f.write(b"AGY_SESSION=1\0")
        os.stat = lambda path, *a, **kw: _FakeStat(os.getuid()) if path.startswith(td) else orig_stat(path, *a, **kw)
        safety.in_harness = lambda *_a, **_kw: False
        try:
            t.eq(automation.in_tree(600, proc=td), 500,
                 "M-126 same-UID agent ancestor still caught")
            t.eq(dbus_api.caller_from_agent(_FakeBus(600), ":1.1", proc=td), True,
                 "M-126 caller_from_agent refuses caller with same-UID agent ancestor")
        finally:
            os.stat = orig_stat
            safety.in_harness = orig_in_harness
    finally:
        shutil.rmtree(td, ignore_errors=True)


t.section(sec_staged_tree, "staged tree")
t.section(sec_package_toml_and_git, "package.toml and git")
t.section(sec_offscreen_smoke, "M-152 offscreen launch smoke")
t.section(sec_automation_gates, "M-110 and M-126 automation gates")
sys.exit(t.finish())
