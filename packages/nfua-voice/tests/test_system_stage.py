#!/usr/bin/env python3
"""Contract K1/K2 packaging stage test, M-148 zero model/venv bloat, M-152 smoke, and M-110/M-126 gates."""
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
import wire  # noqa: E402,F401
import actions  # noqa: E402
from nfua_common import automation, packaging  # noqa: E402
from nfua_common.testing import require_harness, stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

require_harness()

COMMAND = wire.APP
LIB = "/usr/lib/nfua/" + COMMAND
REPO_ONLY = ("shots", "build", "tests", "packaging", "install.py", ".git", ".venv", "venv", "models", "README.md", "LICENSE")
MODEL_EXTS = (".pt", ".pth", ".bin", ".gguf", ".onnx", ".safetensors")
MAX_STAGED_BYTES = 1024 * 1024  # M-148: < 1 MB (no bundled models or venv)
t = Checks("system stage")


def _read(run, p, mode="r"):
    with open(run.dest + p, mode) as f:
        return f.read()


def _digest(run):
    out = {}
    for rel in run.files:
        p = os.path.join(run.dest, rel)
        out[rel] = ("link", os.readlink(p)) if os.path.islink(p) else (
            "%o" % (os.stat(p).st_mode & 0o777), hashlib.sha256(open(p, "rb").read()).hexdigest())
    return out


def _clean_offscreen_env(td):
    hm = os.path.join(td, "home")
    rt = os.path.join(td, "run")
    os.makedirs(hm, exist_ok=True)
    os.makedirs(rt, mode=0o700, exist_ok=True)
    env = {k: v for k, v in os.environ.items()
           if not automation.is_marker(k) and k not in (
               "DISPLAY", "WAYLAND_DISPLAY", "QT_SCALE_FACTOR", "QT_ENABLE_HIGHDPI_SCALING",
               "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER", "NFUA_COMMON_ENV_SAVED",
               "NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY")}
    env.update(
        HOME=hm,
        XDG_CONFIG_HOME=os.path.join(hm, ".config"),
        XDG_DATA_HOME=os.path.join(hm, ".local", "share"),
        XDG_CACHE_HOME=os.path.join(hm, ".cache"),
        XDG_STATE_HOME=os.path.join(hm, ".local", "state"),
        XDG_RUNTIME_DIR=rt,
        QT_QPA_PLATFORM="offscreen",
        NFUA_COMMON=wire.library_dir() or "",
        NFUA_VOICE_DATA_DIRS=os.path.join(td, "empty-apps"),
        NFUA_VOICE_STEAM_LIBS="",
    )
    return env


def _smoke_osd(osd_py):
    with tempfile.TemporaryDirectory(prefix="nfua-voice-osd-") as td:
        env = _clean_offscreen_env(td)
        label = os.path.relpath(osd_py, ROOT) if osd_py.startswith(ROOT) else "staged/osd.py"
        p = subprocess.Popen(
            ["/usr/bin/python3", "-B", osd_py],
            env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        try:
            time.sleep(0.3)
            p.stdin.write("listening\nworking\nok Smoke test\nquit\n")
            p.stdin.flush()
            out, err = p.communicate(timeout=15)
            t.eq(p.returncode, 0, "M-152 %s runs and quits cleanly offscreen" % label, err or out)
            t.ok("Traceback" not in err and "NameError" not in err,
                 "M-152 %s stderr has no Traceback or NameError" % label, err)
        except Exception:
            p.kill()
            p.communicate(timeout=3)
            raise


def _smoke_panel(panel_py, tab="commands"):
    with tempfile.TemporaryDirectory(prefix="nfua-voice-panel-") as td:
        env = _clean_offscreen_env(td)
        label = "%s --tab %s" % (
            os.path.relpath(panel_py, ROOT) if panel_py.startswith(ROOT) else "staged/panel.py", tab)
        p = subprocess.Popen(
            ["/usr/bin/python3", "-B", panel_py, "--tab", tab],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        try:
            time.sleep(0.8)
            t.ok(p.poll() is None, "M-152 %s stays alive offscreen before signal" % label)
            p.send_signal(signal.SIGTERM)
            out, err = p.communicate(timeout=10)
            t.ok(p.returncode in (0, -signal.SIGTERM), "M-152 %s exits cleanly on SIGTERM" % label,
                 (p.returncode, err or out))
            t.ok("Traceback" not in err and "NameError" not in err,
                 "M-152 %s stderr has no Traceback or NameError" % label, err)
        except Exception:
            p.kill()
            p.communicate(timeout=3)
            raise


def _smoke_cli(cli_py, label):
    with tempfile.TemporaryDirectory(prefix="nfua-voice-cli-") as td:
        env = _clean_offscreen_env(td)
        env["NFUA_VOICE_SOCK"] = os.path.join(env["XDG_RUNTIME_DIR"], "none.sock")
        env["NFUA_VOICE_PYTHON"] = os.path.join(td, "no-such-venv", "bin", "python")
        rs = subprocess.run(["/usr/bin/python3", "-B", cli_py, "--status"],
                            env=env, capture_output=True, text=True, timeout=30)
        try:
            st = json.loads(rs.stdout)
        except ValueError:
            st = None
        t.eq((rs.returncode, (st or {}).get("daemon")),
             (0, {"ok": False, "running": False}),
             "M-152 %s --status answers cleanly" % label, rs.stderr)
        t.ok("Traceback" not in rs.stderr and "NameError" not in rs.stderr,
             "M-152 %s --status has no Traceback/NameError" % label, rs.stderr)

        rk = subprocess.run(["/usr/bin/python3", "-B", cli_py, "--keys", "--json"],
                            env=env, capture_output=True, text=True, timeout=30)
        try:
            kd = json.loads(rk.stdout)
        except ValueError:
            kd = None
        t.ok(rk.returncode == 0 and isinstance(kd, dict) and kd.get("keys"),
             "M-152 %s --keys --json answers cleanly" % label, rk.stderr)

        rp = subprocess.run(["/usr/bin/python3", "-B", cli_py, "--plan", "louder"],
                            env=env, capture_output=True, text=True, timeout=30)
        try:
            pd = json.loads(rp.stdout)
        except ValueError:
            pd = None
        t.ok(rp.returncode == 0 and isinstance(pd, dict) and pd.get("ok") is True,
             "M-152 %s --plan louder answers cleanly" % label, rp.stderr)

        rc_cmd = subprocess.run(["/usr/bin/python3", "-B", cli_py, "--commands"],
                                env=env, capture_output=True, text=True, timeout=30)
        t.ok(rc_cmd.returncode == 0 and bool(rc_cmd.stdout.strip())
             and "Traceback" not in rc_cmd.stderr and "NameError" not in rc_cmd.stderr,
             "M-152 %s --commands answers cleanly" % label, rc_cmd.stderr)

        # M-148: without a speech-engine venv, --toggle and --restart fail fast and cleanly
        for flag in ("--toggle", "--restart"):
            rtog = subprocess.run(["/usr/bin/python3", "-B", cli_py, flag],
                                  env=dict(env, NFUA_VOICE_NO_OSD="1"),
                                  capture_output=True, text=True, timeout=30)
            t.ok(rtog.returncode == 1 and "speech engine not installed" in rtog.stderr.lower()
                 and "Traceback" not in rtog.stderr and "NameError" not in rtog.stderr,
                 "M-152 %s %s without speech venv reports clear error without Traceback" % (label, flag),
                 rtog.stderr)

        # Regression: --set keys in staged tree (without install.py) must work with fake xfconf-query
        fake_bin = os.path.join(td, "bin")
        xf_log = os.path.join(td, "xfconf.log")
        os.makedirs(fake_bin, exist_ok=True)
        with open(os.path.join(fake_bin, "xfconf-query"), "w") as f:
            f.write(
                "#!/bin/sh\n"
                "echo \"$*\" >> %r\n"
                "case \" $* \" in\n"
                "  *\" -l -v \"*) exit 0 ;;\n"
                "  *\" -l \"*) exit 0 ;;\n"
                "  *\" -s \"*) exit 0 ;;\n"
                "  *) exit 1 ;;\n"
                "esac\n" % xf_log
            )
        os.chmod(os.path.join(fake_bin, "xfconf-query"), 0o755)
        rset = subprocess.run(
            ["/usr/bin/python3", "-B", cli_py, "--set", "keys", "<Super>k"],
            env=dict(env, PATH=fake_bin + ":" + env["PATH"], NFUA_VOICE_CONFIG_TEST="1"),
            capture_output=True, text=True, timeout=30,
        )
        t.eq(rset.returncode, 0, "M-152 %s --set keys succeeds without install.py" % label, rset.stderr)
        t.ok("Traceback" not in rset.stderr and "ModuleNotFoundError" not in rset.stderr
             and "Super+K: bound" in rset.stderr,
             "M-152 %s --set keys binds shortcut cleanly" % label, rset.stderr)
        t.ok(os.path.isfile(xf_log) and "/commands/custom/<Super>k" in open(xf_log).read(),
             "M-152 %s --set keys invokes xfconf-query for <Super>k" % label)


def sec_staged_tree():
    runs = [stage.run(os.path.join(ROOT, "install.py"), timeout=600) for _ in range(2)]
    run = runs[0]
    must = [
        "/usr/bin/" + COMMAND,
        LIB + "/" + COMMAND,
        LIB + "/wire.py",
        LIB + "/actions.py",
        LIB + "/catalog.py",
        LIB + "/history.py",
        LIB + "/hotkeys.py",
        LIB + "/osd.py",
        LIB + "/panel.py",
        LIB + "/parse.py",
        LIB + "/settings.py",
        LIB + "/uk.py",
        LIB + "/voiced.py",
        LIB + "/aliases.example.conf",
        LIB + "/assets/slots.json",
    ]
    rep = stage.check(t, run, arch="all", must=must, allow_warnings=False)
    staged = set(run.staged)
    if run.rc == 0:
        t.eq(rep.get("elf"), [], "no ELF files staged (architecture all)", rep.get("elf"))
        t.eq(_read(run, "/usr/bin/" + COMMAND),
             '#!/bin/sh\nexec /usr/bin/python3 %s/%s "$@"\n' % (LIB, COMMAND),
             "/usr/bin/nfua-voice wrapper targets installed client")
        repo_only = [
            p for p in staged
            if p.startswith(LIB + "/") and p[len(LIB) + 1:].split("/")[0] in REPO_ONLY
        ]
        t.eq(repo_only, [], "no repo-only, tests, models, or .venv directories staged", repo_only)
        venv_hits = [p for p in staged if "/.venv/" in p or "/venv/" in p or p.endswith(("/.venv", "/venv"))]
        t.eq(venv_hits, [], "M-148: zero venv artifacts in staged tree", venv_hits)
        model_hits = [p for p in staged if p.lower().endswith(MODEL_EXTS)]
        t.eq(model_hits, [], "M-148: zero model weights/blobs in staged tree", model_hits)
        total_bytes = sum(
            os.path.getsize(os.path.join(run.dest, rel))
            for rel in run.files
            if not os.path.islink(os.path.join(run.dest, rel))
        )
        t.ok(total_bytes < MAX_STAGED_BYTES,
             "M-148: total staged size < 1 MB (%d bytes)" % total_bytes, total_bytes)
        t.ok(not os.path.exists(os.path.join(run.dest, ".nfua-build")),
             "no .nfua-build scratch dir left in destdir")
        staged_wire = _read(run, LIB + "/wire.py")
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

        _smoke_cli(run.dest + LIB + "/" + COMMAND, "staged/" + COMMAND)
        _smoke_osd(run.dest + LIB + "/osd.py")
        _smoke_panel(run.dest + LIB + "/panel.py", tab="commands")

    with tempfile.TemporaryDirectory(prefix="nfua-voice-empty-") as hm:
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
    t.eq((pkg.get("name"), pkg.get("architecture")), (COMMAND, "all"),
         "package metadata matches %s all" % COMMAND)
    deps = set(pkg.get("depends") or [])
    for d in ("python3", "python3-nfua-common", "python3-pyqt6", "pulseaudio-utils", "libglib2.0-bin"):
        t.ok(d in deps, "depends includes %s" % d, deps)
    recs = set(pkg.get("recommends") or [])
    t.ok("nfua-dictate" in recs, "recommends includes nfua-dictate", recs)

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
    _smoke_cli(os.path.join(ROOT, COMMAND), COMMAND)
    _smoke_osd(os.path.join(ROOT, "osd.py"))
    _smoke_panel(os.path.join(ROOT, "panel.py"), tab="commands")
    _smoke_panel(os.path.join(ROOT, "panel.py"), tab="names")


def sec_automation_gates():
    base_env = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
    base_env.pop("NFUA_HARNESS", None)
    real_home = pwd.getpwuid(os.getuid()).pw_dir
    for marker in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        t.ok(actions.forced_dry_run({marker: "1"}), "M-110 forced_dry_run triggers on %s" % marker)
        ev = dict(base_env, **{marker: "1"})
        for cli_args in (["--toggle"], ["--listen-once"], ["--restart"], ["--set", "idle_s=10"], ["--do", "add_alias", "a=b"]):
            r = subprocess.run(["/usr/bin/python3", os.path.join(ROOT, COMMAND)] + cli_args,
                               env=ev, capture_output=True, text=True, timeout=20)
            t.ok(r.returncode != 0, "M-110 %s %s refused under %s" % (COMMAND, " ".join(cli_args), marker),
                 (r.returncode, r.stdout, r.stderr))
        for ro_args in (["--status"], ["--keys", "--json"], ["--commands"], ["--plan", "louder"]):
            r = subprocess.run(["/usr/bin/python3", os.path.join(ROOT, COMMAND)] + ro_args,
                               env=dict(ev, NFUA_VOICE_SOCK="/nonexistent/v.sock"),
                               capture_output=True, text=True, timeout=20)
            t.eq(r.returncode, 0, "read-only %s %s allowed under %s" % (COMMAND, " ".join(ro_args), marker), r.stderr)

        ev_real = dict(base_env, HOME=real_home, **{marker: "1"})
        for inst_args in ([], ["--undo"]):
            ri = subprocess.run(["/usr/bin/python3", os.path.join(ROOT, "install.py")] + inst_args,
                                env=ev_real, capture_output=True, text=True, timeout=20)
            t.eq(ri.returncode, 3, "M-110 install.py %s exits 3 on real home under %s" %
                 (" ".join(inst_args) or "(install)", marker), ri.stderr)

    # M-126: 0.2.47 UID-0 ancestor PermissionError boundary on fake /proc + fail closed if automation missing
    td = tempfile.mkdtemp(prefix="nfua-voice-proc-")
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

        with open(os.path.join(td, "500", "environ"), "wb") as f:
            f.write(b"AGY_SESSION=1\0")
        os.stat = lambda path, *a, **kw: _FakeStat(os.getuid()) if path.startswith(td) else orig_stat(path, *a, **kw)
        try:
            t.eq(automation.in_tree(600, proc=td), 500,
                 "M-126 same-UID agent ancestor still caught (returns pid)")
        finally:
            os.stat = orig_stat

        os.stat = lambda path, *a, **kw: _FakeStat(os.getuid()) if path.startswith(td) else orig_stat(path, *a, **kw)
        builtins.open = fake_open
        try:
            t.eq(automation.in_tree(600, proc=td), -1,
                 "M-126 same-UID PermissionError fails closed (-1)")
        finally:
            os.stat = orig_stat
            builtins.open = orig_open

        # Fail closed when nfua_common.automation is unavailable
        r_no_auto = subprocess.run(
            ["/usr/bin/python3", "-I", "-B", "-c",
             "import sys; sys.modules['nfua_common.automation'] = None; "
             "sys.path.insert(0, %r); import actions; actions.forced_dry_run()" % ROOT],
            env={"PATH": "/usr/bin:/bin", "NFUA_COMMON": wire.library_dir() or ""},
            capture_output=True, text=True, timeout=15,
        )
        t.ok(r_no_auto.returncode != 0, "M-126 fails closed if nfua_common.automation unavailable", r_no_auto.stderr)
    finally:
        shutil.rmtree(td, ignore_errors=True)


t.section(sec_staged_tree, "staged tree")
t.section(sec_package_toml_and_git, "package.toml and git")
t.section(sec_offscreen_smoke, "M-152 offscreen & CLI smoke")
t.section(sec_automation_gates, "M-110 and M-126 automation gates")
sys.exit(t.finish())
