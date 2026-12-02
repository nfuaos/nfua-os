#!/usr/bin/python3
"""0.2.42 (NFUA M3 wave 0a): the packaging foundations. K1 Stage extensions (session autostart
folder + keys, root helpers, D-Bus / polkit / units, defaults, conffiles, compiled parts with a
stand-in compiler), paths.helper_path, K4 session.is_live, K5 nfua_common.automation (compared
with frozen copies of the 0.2.41 code), the reusable stage test helper (testing.stage), the K2
package.toml template + validator (each rule tripped once), the wire.py template and the Q5 font
order (this PC's real role mapping unchanged); 0.2.43: Stage.code() skips a worktree's .git file and
the top-level packaging/ (compared with a frozen 0.2.42 copy on a fake tree and on real app folders,
read only), Stage.link(), dbus_session_service(systemd_service=). Writes only into its own test folder."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702
import importlib.util
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile

from nfua_common import automation, fonts, installer, packaging, paths, session  # noqa: E402
from nfua_common.testing import stage as tstage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("packaging")
ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
BASE = os.path.join(os.environ.get("XDG_CACHE_HOME") or "/nonexistent", "packaging-test")
os.makedirs(BASE, exist_ok=True)
TMP = tempfile.mkdtemp(prefix="pkg-", dir=BASE)
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir


def w(p, text, mode=0o644):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb" if isinstance(text, bytes) else "w") as f:
        f.write(text)
    os.chmod(p, mode)


def _old():
    spec = importlib.util.spec_from_file_location("guard_0241", os.path.join(ROOT, "tests", "fixtures", "guard_0241.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ----------------------------------------------------------------------------- K5 automation
def test_automation():
    old = _old()
    marker = automation.prefixes()[0]
    t.ok(len(automation.prefixes()) >= 1 and automation.label(), "the marker prefixes and the label come from data/automation.txt")
    src = open(os.path.join(ROOT, "nfua_common", "automation.py"), encoding="utf-8").read()
    t.ok(marker not in src, "automation.py itself never spells the marker prefix (only the data file does)")
    t.eq(automation.keys({marker + "CODE": "1", "PATH": "/x", marker + "_A": "y"}), sorted([marker + "CODE", marker + "_A"]),
         "keys(): the marker names, sorted")
    t.ok(automation.in_environ({marker + "X": "1"}) and not automation.in_environ({"PATH": "/x"}), "in_environ()")
    t.eq(automation.env_keys(b"A=1\0%sCODE=1\0B=%sX\0" % (marker.encode(), marker.encode())), [marker + "CODE"],
         "env_keys(): names from raw /proc environ bytes (a value that holds the prefix does not count)")
    # same answers as 0.2.41 on a matrix of environments (user space) and fake proc trees (root)
    fake = os.path.join(TMP, "guard-home")
    os.makedirs(fake, exist_ok=True)
    envs = [{"HOME": REAL_HOME}, {"HOME": REAL_HOME, marker + "CODE": "1"}, {"HOME": fake, marker + "CODE": "1"},
            {marker + "_X": "1"}, {}, {"HOME": "", marker + "Z": "1"}, {"HOME": REAL_HOME + "/", marker + "Q": "1"}]
    def _norm_old(msg):
        return (msg or "").replace("a Claude session", "a %s" % automation.label())

    same = [(automation.session_problem(e, euid=1000) == _norm_old(old.claude_session_problem(e, euid=1000))) for e in envs]
    t.ok(all(same), "user space: session_problem matches 0.2.41 across 7 environments", same)
    proc = os.path.join(TMP, "fake-proc")

    def node(pid, ppid, env, comm="sh", stat=True, status=True, environ=True):
        if environ:
            w(os.path.join(proc, str(pid), "environ"), b"".join(b"%s\0" % e.encode() for e in env))
        if status:
            w(os.path.join(proc, str(pid), "status"), "Name:\t%s\nPid:\t%d\nPPid:\t%d\n" % (comm, pid, ppid))
        if stat:
            w(os.path.join(proc, str(pid), "stat"), "%d (%s) S %d 1 1 0\n" % (pid, comm, ppid))
        w(os.path.join(proc, str(pid), "comm"), comm + "\n")

    node(500, 400, ["HOME=/root"], "sudo"); node(400, 300, [marker + "CODE=1"], "bash"); node(300, 1, ["HOME=/"], "agent")
    node(600, 610, ["HOME=/root"], "sudo"); node(610, 620, ["HOME=" + REAL_HOME], "my shell"); node(620, 1, [], "session")
    node(700, 710, ["HOME=/root"], "sudo")                       # 710 missing
    node(800, 810, ["HOME=/root"], "sudo"); node(810, 1, [], "x", environ=False)
    node(900, 1, ["HOME=/root"], "y", status=False, stat=False)
    node(1000, 1001, []); node(1001, 1000, [])                   # a loop
    for i in range(2000, 2200):                                  # a 200-deep chain
        node(i, i + 1 if i < 2199 else 1, ["A=1"])
    root_envs = [{"HOME": "/root", "SUDO_UID": str(os.getuid())}, {"HOME": fake}, {"HOME": "/root", marker + "X": "1"}]
    rows = []
    for e in root_envs:
        for pid in (500, 600, 700, 800, 900, 1000, 2000):
            rows.append((automation.session_problem(e, euid=0, proc=proc, pid=pid),
                         (old.claude_session_problem(e, euid=0, proc=proc, pid=pid) or "").replace(
                             "a Claude session", "a %s" % automation.label())))
    t.ok(all(a == b for a, b in rows), "as root: the parent walk matches 0.2.41 across 21 cases",
         [r for r in rows if r[0] != r[1]][:2])
    t.ok("parent 400 (bash) has %sCODE" % marker in automation.session_problem(root_envs[0], euid=0, proc=proc, pid=500),
         "... e.g. a marked shell two levels above sudo is named")
    walks = []
    for pid, stop in ((500, 1), (600, 1), (700, 1), (800, 1), (900, 1), (1000, 1), (2000, 1), (500, 400), (500, 300)):
        walks.append((automation.in_tree(pid, stop, proc=proc), old.claude_in_tree(pid, stop, proc=proc)))
    t.ok(all(a == b for a, b in walks), "in_tree() = the root helpers' claude_in_tree on 9 chains (marked, clean, unreadable, "
         "loop, 200 deep, stop pid)", walks)
    t.eq([x[0] for x in walks[:7]], [400, None, -1, -1, -1, -1, -1], "in_tree(): marked pid / clean / fail closed (-1)")
    # M-110 fail-closed hardening: pid <= 0 or ppid == 0 before stop_pid/1 must fail closed (-1), never None
    node(1100, 0, ["HOME=/"], "orphan")
    t.eq((automation.in_tree(0, 1, proc=proc), automation.in_tree(-5, 1, proc=proc),
          automation.in_tree(False, 1, proc=proc), automation.in_tree(1100, 1, proc=proc)),
         (-1, -1, -1, -1), "in_tree(): pid <= 0 and ppid == 0 fail closed (-1)")
    t.ok(issubclass(automation.Refused, SystemExit),
         "automation.Refused is a SystemExit subclass")
    saved = automation.session_problem
    try:
        automation.session_problem = lambda environ=None, **kw: ""
        automation.refuse("x", {"HOME": REAL_HOME, marker + "CODE": "1"})
        steered = True
    except SystemExit:
        steered = False
    finally:
        automation.session_problem = saved
    t.ok(steered, "replacing automation.session_problem steers automation.refuse")
    script = "\n".join(["import sys", "sys.path.insert(0, %r)" % ROOT, "from nfua_common import automation",
                        "automation.refuse('nfua-guard-test')", "print('allowed')", ""])
    r1 = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60, cwd=TMP,
                        env={"PATH": "/usr/bin:/bin", "HOME": REAL_HOME, marker + "CODE": "1"})
    r2 = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60, cwd=TMP,
                        env={"PATH": "/usr/bin:/bin", "HOME": REAL_HOME})
    t.ok(r1.returncode == 3 and "allowed" not in r1.stdout and "refusing to change the real home from a %s" % automation.label() in r1.stderr
         and r2.returncode == 0 and "allowed" in r2.stdout, "automation.refuse(): exit 3 with 0.2.41's message, runs without a marker",
         (r1.returncode, r1.stderr[-200:], r2.returncode))
    saved_file = automation.DATA_FILE
    try:
        automation.DATA_FILE = os.path.join(TMP, "no-such-automation.txt")
        automation._data.clear()
        t.raises(RuntimeError, lambda: automation.session_problem({"HOME": REAL_HOME}), "a missing data file fails loudly (never a silent pass)")
    finally:
        automation.DATA_FILE = saved_file
        automation._data.clear()


# ----------------------------------------------------------------------------- helper_path
def test_helper_path():
    t.eq(paths.helper_path("devmgr", "nfua-devmgr-helper", "local"), "/usr/local/libexec/nfua-devmgr/nfua-devmgr-helper",
         "local layout: this PC's helper place, unchanged")
    t.eq(paths.helper_path("nfua-devmgr", "nfua-devmgr-helper", "local"), "/usr/local/libexec/nfua-devmgr/nfua-devmgr-helper",
         "the app's full name gives the same folder")
    t.eq(paths.helper_path("devmgr", "nfua-devmgr-helper", "distro"), "/usr/libexec/nfua/nfua-devmgr-helper",
         "distro layout: /usr/libexec/nfua/<name> (K1)")
    t.eq(paths.helper_layout({}), "local", "this checkout of the library: the local (development PC) layout")
    t.eq(paths.helper_layout({}, "/usr/lib/python3/dist-packages"), "distro", "the library from dist-packages: distro")
    t.eq(paths.helper_layout({"NFUA_HELPER_LAYOUT": "distro"}), "distro", "$NFUA_HELPER_LAYOUT overrides (tests)")
    t.eq(paths.helper_path("settings", "nfua-settings-gpu-helper", environ={}, lib_root="/usr/lib/python3/dist-packages"),
         "/usr/libexec/nfua/nfua-settings-gpu-helper", "installed library: the distro place without a layout argument")
    t.eq(paths.helper_path("settings", "nfua-settings-gpu-helper", environ={}),
         "/usr/local/libexec/nfua-settings/nfua-settings-gpu-helper", "checkout: the development PC place")
    t.eq(paths.helper_paths("restore", "nfua-restore-helper", environ={}),
         ["/usr/local/libexec/nfua-restore/nfua-restore-helper", "/usr/libexec/nfua/nfua-restore-helper"],
         "helper_paths(): this layout's place first, then the other")
    st = installer.Stage("nfua-devmgr", os.path.join(TMP, "hp-stage"), quiet=True)
    t.eq(st.helper_path("nfua-devmgr-helper"), paths.helper_path("devmgr", "nfua-devmgr-helper", "distro"),
         "Stage.helper_path = the client's distro path (both sides agree)")
    for bad in ("", "/abs", "../x", "a/../../x"):
        t.raises(ValueError, lambda b=bad: paths.helper_path("devmgr", b, "local"), "bad helper name refused: %r" % bad)
    t.raises(ValueError, lambda: paths.helper_path("devmgr", "x", "elsewhere"), "unknown layout refused")


# ----------------------------------------------------------------------------- K4 is_live
def test_is_live():
    with open("/proc/cmdline") as f:
        real = f.read()
    t.eq(session.is_live(), "boot=casper" in real.split(), "this PC's real /proc/cmdline (read only): is_live() = %s"
         % ("boot=casper" in real.split()))
    t.ok(not session.is_live(), "this development PC is not the live session")
    root = os.path.join(TMP, "sysroot-live")
    w(os.path.join(root, "proc", "cmdline"), "BOOT_IMAGE=/casper/vmlinuz boot=casper quiet splash ---\n")
    t.ok(session.is_live({"NFUA_SYSROOT": root}), "a stand-in live command line ($NFUA_SYSROOT): True")
    w(os.path.join(root, "proc", "cmdline"), "BOOT_IMAGE=/vmlinuz root=UUID=x ro quiet nfua.boot=casperish\n")
    t.ok(not session.is_live({"NFUA_SYSROOT": root}), "an installed system's command line: False (whole word only)")
    t.ok(not session.is_live({"NFUA_SYSROOT": os.path.join(TMP, "no-root")}), "no command line readable: False")
    t.ok(session.is_live(cmdline_text="quiet boot=casper") and not session.is_live(cmdline_text="boot=casper2"),
         "cmdline_text= takes the text itself")


# ----------------------------------------------------------------------------- K1 Stage extensions
STUB_CC = r'''#!/usr/bin/python3
import json, os, sys
args = sys.argv[1:]
out = args[args.index("-o") + 1]
log = os.path.join(os.path.dirname(os.path.realpath(sys.argv[0])), "cc.log")    # next to the stand-in
if True:
    with open(log, "a") as f:
        f.write(json.dumps({"argv": args, "home": os.environ.get("HOME"), "keys": sorted(os.environ)}) + "\n")
if "--fail" in args:
    sys.exit(4)
elf = bytearray(64); elf[0:4] = b"\x7fELF"; elf[4] = 2; elf[5] = 1; elf[18] = int(os.environ.get("STUB_MACHINE", "62"))
open(out, "wb").write(bytes(elf))
'''


def fake_app(name, system_lines, extra_files=None):
    app = os.path.join(TMP, name)
    w(os.path.join(app, "run.py"), "print('fake')\n", 0o755)
    w(os.path.join(app, "client.c"), "int main(void){return 0;}\n")
    w(os.path.join(app, "README.md"), "# docs\n")
    w(os.path.join(app, "shots", "a.png"), b"\x89PNG")
    w(os.path.join(app, "tests", "t.py"), "x\n")
    w(os.path.join(app, "service", "helper.py"), "#!/usr/bin/python3\nprint('helper')\n", 0o755)
    w(os.path.join(app, "polkit", "x.policy"), '<?xml version="1.0"?>\n<policyconfig><action id="io.github.nfuaos.fake.change">'
      '<description>Change</description><message>Change</message><defaults><allow_active>auth_admin</allow_active>'
      '</defaults></action></policyconfig>\n')
    for rel, text in (extra_files or {}).items():
        w(os.path.join(app, rel), text)
    w(os.path.join(app, "install.py"), "\n".join([
        "import os, sys",
        "sys.path.insert(0, os.environ['NFUA_COMMON'])",
        "from nfua_common.installer import main_flags",
        "HERE = os.path.dirname(os.path.realpath(__file__))",
        "def install(): return True",
        "def undo(): return True",
        "def system(st):"] + ["    " + ln for ln in system_lines] + [
        "sys.exit(main_flags(sys.argv[1:], install, undo, system=system, app=%r))" % name, ""]))
    return app


GOOD = [
    "st.code(extra_skip=('shots',))",
    "st.launcher('nfua-fake')",
    "st.desktop_entry('nfua-fake', Name='Fake', Exec='nfua-fake', Icon='nfua-fake', Categories='Utility;')",
    "st.autostart('nfua-fake-daemon', Name='Fake daemon', Exec='nfua-fake --daemon')",
    "st.user_unit('nfua-fake.service', '[Service]\\nExecStart=/usr/bin/nfua-fake\\n')",
    "st.helper('nfua-fake-helper', source=os.path.join(HERE, 'service', 'helper.py'))",
    "st.dbus_system_service('io.github.nfuaos.Fake1', st.helper_path('nfua-fake-helper'))",
    "st.dbus_policy('io.github.nfuaos.Fake1')",
    "st.polkit('io.github.nfuaos.fake', source=os.path.join(HERE, 'polkit', 'x.policy'))",
    "st.system_unit('nfua-fake-x.service', '[Service]\\nExecStart=/usr/libexec/nfua/nfua-fake-helper\\n')",
    "st.system_defaults('settings.json', '{}\\n')",
    "st.cc(st.app_dir() + '/client', ['client.c'], defines={'RUN_PY': st.app_dir() + '/run.py'})",
    "print('CONFFILES', st.conffiles())",
    "print('SCRATCH', st.scratch())",
]


def stage_env(extra=None):
    bin_dir = os.path.join(TMP, "stub-bin")
    w(os.path.join(bin_dir, "cc"), STUB_CC, 0o755)
    env = {"PATH": bin_dir + ":/usr/bin:/bin", "NFUA_COMMON": ROOT}
    env.update(extra or {})
    return env


def test_stage_ext():
    app = fake_app("nfua-fake", GOOD)
    old_env = dict(os.environ)
    try:
        os.environ.update(stage_env())
        run = tstage.run(os.path.join(app, "install.py"), env={"SECRET_TOKEN_X": "must-not-reach-the-compiler"})
    finally:
        os.environ.clear()
        os.environ.update(old_env)
    t.eq(run.rc, 0, "a staged install with every K1 helper runs (python3 -I -B, clean environment)", run.err[-500:])
    want = sorted([
        "usr/lib/nfua/nfua-fake/run.py", "usr/lib/nfua/nfua-fake/install.py", "usr/lib/nfua/nfua-fake/client.c",
        "usr/lib/nfua/nfua-fake/service/helper.py", "usr/lib/nfua/nfua-fake/polkit/x.policy",
        "usr/lib/nfua/nfua-fake/client", "usr/bin/nfua-fake", "usr/share/applications/nfua-fake.desktop",
        "etc/xdg/xdg-nfua/autostart/nfua-fake-daemon.desktop", "usr/lib/systemd/user/nfua-fake.service",
        "usr/libexec/nfua/nfua-fake-helper", "usr/share/dbus-1/system-services/io.github.nfuaos.Fake1.service",
        "usr/share/dbus-1/system.d/io.github.nfuaos.Fake1.conf", "usr/share/polkit-1/actions/io.github.nfuaos.fake.policy",
        "usr/lib/systemd/system/nfua-fake-x.service", "etc/xdg/nfua/fake/settings.json"])
    t.eq(run.files, want, "the K1 layout: session autostart, helper in /usr/libexec/nfua, bus files in /usr/share, "
         "units, defaults in /etc/xdg/nfua/<app>; no tests, *.md, shots, scratch")
    auto = open(os.path.join(run.dest, "etc/xdg/xdg-nfua/autostart/nfua-fake-daemon.desktop")).read()
    t.ok("OnlyShowIn=XFCE;\n" in auto and "NoDisplay=true\n" in auto and "StartupNotify=false\n" in auto,
         "autostart keys: OnlyShowIn=XFCE; NoDisplay, StartupNotify as before", auto)
    svc = open(os.path.join(run.dest, "usr/share/dbus-1/system-services/io.github.nfuaos.Fake1.service")).read()
    t.eq(svc, "[D-BUS Service]\nName=io.github.nfuaos.Fake1\nExec=/usr/libexec/nfua/nfua-fake-helper\nUser=root\n",
         "the system bus activation file")
    t.ok(os.access(os.path.join(run.dest, "usr/libexec/nfua/nfua-fake-helper"), os.X_OK), "the helper is executable")
    t.ok("'/etc/xdg/nfua/fake/settings.json', '/etc/xdg/xdg-nfua/autostart/nfua-fake-daemon.desktop'" in run.out,
         "st.conffiles(): every staged /etc file", run.out[-400:])
    t.ok(not os.path.exists(os.path.join(run.dest, ".nfua-build")), "the build scratch folder is gone after system(st)")
    log = [json.loads(x) for x in open(os.path.join(TMP, "stub-bin", "cc.log"))]
    t.ok(log and '-DRUN_PY="/usr/lib/nfua/nfua-fake/run.py"' in log[-1]["argv"], "st.cc(): the installed path baked in as a C string",
         log[-1]["argv"] if log else None)
    t.ok(log and "SECRET_TOKEN_X" not in log[-1]["keys"] and log[-1]["home"].startswith(run.dest + "/.nfua-build"),
         "a build step gets a clean environment (no inherited variables) with HOME in the scratch folder", log[-1] if log else None)
    rep = tstage.check(t, run, arch="amd64", must=["/usr/bin/nfua-fake", "/usr/libexec/nfua/nfua-fake-helper"],
                       autostart=["nfua-fake-daemon"])
    t.eq(rep["elf"], ["/usr/lib/nfua/nfua-fake/client"], "the lint finds the compiled part")
    t.ok(any("architecture all" in p for p in packaging.stage_problems(run.dest, "all")),
         "the same tree as architecture all: the ELF file is a problem")
    r = subprocess.run([sys.executable, "-m", "nfua_common.packaging", "stage-check", run.dest, "--arch", "amd64"],
                       capture_output=True, text=True, timeout=120, cwd=ROOT, env={"PATH": "/usr/bin:/bin", "PYTHONPATH": ROOT})
    t.eq(r.returncode, 0, "python3 -m nfua_common.packaging stage-check DIR --arch amd64: exit 0 on the clean tree", r.stdout[-300:])
    r = subprocess.run([sys.executable, "-m", "nfua_common.testing.stage", os.path.join(app, "install.py"), "--arch", "amd64",
                        "--autostart", "nfua-fake-daemon"], capture_output=True, text=True, timeout=300, cwd=ROOT,
                       env=dict(stage_env(), PYTHONPATH=ROOT, NFUA_HARNESS=os.environ.get("NFUA_HARNESS", "noscreen")))
    t.ok(r.returncode == 0 and " 0 failed" in r.stdout, "the bash face: python3 -m nfua_common.testing.stage INSTALL_PY", r.stdout[-400:])
    run.cleanup()
    t.ok(not os.path.exists(run.base), "run.cleanup() removes the run's own folder")

    # refusals inside a Stage
    st = installer.Stage("nfua-fake", os.path.join(TMP, "refusals"), here=app, quiet=True)
    cases = [
        ("autostart OnlyShowIn without XFCE", lambda: st.autostart("nfua-x", Name="x", Exec="x", OnlyShowIn="NFUA;")),
        ("autostart NotShowIn=XFCE", lambda: st.autostart("nfua-x", Name="x", Exec="x", NotShowIn="XFCE;")),
        ("a /usr/local path", lambda: st.write("/usr/local/bin/x", "x")),
        ("a helper name without nfua-", lambda: st.helper("fake-helper", text="x")),
        ("a helper name leading out", lambda: st.helper("nfua-x/../../../bin/sh", text="x")),
        ("a bad D-Bus name", lambda: st.dbus_system_service("not a name", "/x")),
        ("a bus policy that is not XML", lambda: st.dbus_policy("io.github.nfuaos.Fake1", text="<busconfig>")),
        ("a bus policy for another name", lambda: st.dbus_policy("io.github.nfuaos.Fake1", text='<busconfig><policy user="root"><allow own="io.github.nfuaos.Other1"/></policy></busconfig>')),
        ("a polkit file that is not XML", lambda: st.polkit("io.github.nfuaos.fake", text="<policyconfig>")),
        ("text and source together", lambda: st.user_unit("a.service", text="x", source="/dev/null")),
        ("system_defaults leading out", lambda: st.system_defaults("../../passwd", text="x")),
        ("a failing build step", lambda: st.cc("/usr/lib/nfua/nfua-fake/c2", ["--fail"])),
    ]
    old_env = dict(os.environ)
    try:
        os.environ.update(stage_env())
        for what, fn in cases:
            t.raises(SystemExit, fn, "Stage refuses %s" % what)
    finally:
        os.environ.clear()
        os.environ.update(old_env)
    t.ok(not os.path.exists(os.path.join(TMP, "refusals", "usr", "local")), "nothing was written for the refused /usr/local path")
    t.eq(st.short, "fake", "Stage.short: the app's name without nfua- (its /etc/xdg/nfua folder)")


def test_lint_bad():
    """A staged tree with every mistake the lint knows, written by hand: each is reported."""
    d = os.path.join(TMP, "bad-tree")
    w(os.path.join(d, "etc/xdg/autostart/nfua-x.desktop"), "[Desktop Entry]\nType=Application\nName=X\nExec=nfua-x\n")
    w(os.path.join(d, "etc/xdg/xdg-nfua/autostart/nfua-y.desktop"), "[Desktop Entry]\nType=Application\nName=Y\nExec=nfua-y\nOnlyShowIn=NFUA;\n")
    w(os.path.join(d, "usr/lib/nfua/nfua-x/tests/t.py"), "x")
    w(os.path.join(d, "usr/lib/nfua/nfua-x/README.md"), "x")
    w(os.path.join(d, "usr/lib/nfua/nfua-x/a.pyc"), b"x")
    w(os.path.join(d, "usr/local/bin/x"), "x")
    w(os.path.join(d, "var/lib/nfua-x/state"), "x")
    w(os.path.join(d, ".nfua-build/tmp/x"), "x")
    w(os.path.join(d, "usr/bin/nfua-x"), "#!/bin/sh\nexec /usr/bin/python3 /usr/lib/nfua/nfua-x/run.py \"$@\"\n", 0o755)
    w(os.path.join(d, "usr/share/applications/nfua-x.desktop"), "[Desktop Entry]\nType=Application\nName=X\nExec=/usr/lib/nfua/nfua-x/missing --go\n")
    w(os.path.join(d, "usr/share/dbus-1/system-services/io.github.nfuaos.X1.service"), "[D-BUS Service]\nName=io.github.nfuaos.Y1\nExec=/usr/libexec/nfua/nfua-x-helper\n")
    w(os.path.join(d, "etc/dbus-1/system.d/io.github.nfuaos.X1.conf"), "<busconfig/>\n")
    w(os.path.join(d, "usr/share/polkit-1/actions/io.github.nfuaos.x.policy"), "<policyconfig>")
    w(os.path.join(d, "usr/lib/systemd/user/default.target.wants/nfua-x.service"), "x")
    w(os.path.join(d, "usr/lib/nfua/nfua-x/client"), b"\x7fELF\x02\x01" + b"\0" * 12 + b"\x28\x00" + b"\0" * 44)   # ARM
    os.symlink("/usr/lib/nfua/nfua-x/nowhere", os.path.join(d, "usr/lib/nfua/nfua-x/dangling"))
    probs = "\n".join(packaging.stage_problems(d, "amd64"))
    for what, needle in (("plain /etc/xdg/autostart", "/etc/xdg/autostart/nfua-x.desktop: NFUA autostart entries live in"),
                         ("OnlyShowIn without XFCE", "nfua-y.desktop: OnlyShowIn must list XFCE"),
                         ("tests folder", "/usr/lib/nfua/nfua-x/tests: not shipped"),
                         ("*.md outside /usr/share/doc", "README.md: a repo doc"),
                         ("byte code", "a.pyc: byte code"),
                         ("/usr/local", "/usr/local/bin/x: never under /usr/local"),
                         ("/var", "/var: a package stages only /usr and /etc"),
                         ("build scratch", "build scratch left behind"),
                         ("wrapper target missing", "/usr/bin/nfua-x: runs /usr/lib/nfua/nfua-x/run.py, which is not staged"),
                         (".desktop Exec missing", "Exec /usr/lib/nfua/nfua-x/missing is not staged"),
                         ("D-Bus Name vs file name", "Name=io.github.nfuaos.Y1"),
                         ("D-Bus Exec missing", "Exec /usr/libexec/nfua/nfua-x-helper is not staged"),
                         ("system service without User", "names its User"),
                         ("no policy in /usr/share", "no bus policy /usr/share/dbus-1/system.d/io.github.nfuaos.X1.conf"),
                         ("policy in /etc", "/etc/dbus-1/system.d/io.github.nfuaos.X1.conf: bus policy belongs in"),
                         ("polkit XML", "io.github.nfuaos.x.policy: not well-formed XML"),
                         ("enabled unit", "a unit is enabled"),
                         ("ELF machine", "ELF machine 40 is not x86-64"),
                         ("dangling link", "dangling: a dangling link")):
        t.ok(needle in probs, "lint: %s" % what, needle)
    r = subprocess.run([sys.executable, "-m", "nfua_common.packaging", "stage-check", d], capture_output=True, text=True,
                       timeout=120, cwd=ROOT, env={"PATH": "/usr/bin:/bin", "PYTHONPATH": ROOT})
    t.eq(r.returncode, 1, "stage-check on the bad tree: exit 1")


def test_stage_helper_catches():
    """The test helper itself: a staging install.py that writes into HOME is caught."""
    app = os.path.join(TMP, "nfua-leaky")
    w(os.path.join(app, "run.py"), "x\n")
    w(os.path.join(app, "install.py"), "\n".join([
        "import os, sys", "sys.path.insert(0, os.environ['NFUA_COMMON'])",
        "from nfua_common.installer import main_flags",
        "def system(st):",
        "    st.code()",
        "    p = os.path.join(os.environ['HOME'], '.config', 'leak')",
        "    os.makedirs(os.path.dirname(p), exist_ok=True); open(p, 'w').write('x')",
        "sys.exit(main_flags(sys.argv[1:], lambda: 0, lambda: 0, system=system))", ""]))
    old_env = dict(os.environ)
    try:
        os.environ["NFUA_COMMON"] = ROOT
        run = tstage.run(os.path.join(app, "install.py"))
    finally:
        os.environ.clear()
        os.environ.update(old_env)
    t.eq((run.rc, run.home_files), (0, [".config/leak"]), "testing.stage: a write into HOME shows in run.home_files")
    t.eq(run.real_changed, [], "... and the real places stay unchanged")
    run.cleanup()


# ----------------------------------------------------------------------------- K2 package.toml
D = 'description = "x"\n'
READER_CASES = {     # 0.2.42 follow-up: the reader's rules (nfua-iso nfua_iso/pkgtoml.py 1a72f5d)
    "missing description": ('[package]\nname = "nfua-x"\nsummary = "x"\n', "description is required"),
    "empty description": ('[package]\nname = "nfua-x"\nsummary = "x"\ndescription = "  "\n', "description is empty"),
    "summary over 80": ('[package]\nname = "nfua-x"\nsummary = "%s"\n%s' % ("y" * 81, D), "longer than 80"),
    "main leading out": ('[package]\nname = "nfua-x"\nsummary = "x"\n%smain = "../x.py"\n' % D, "main '../x.py'"),
    "main absolute": ('[package]\nname = "nfua-x"\nsummary = "x"\n%smain = "/run.py"\n' % D, "main '/run.py'"),
    "main type": ('[package]\nname = "nfua-x"\nsummary = "x"\n%smain = 1\n' % D, "main: must be a string"),
    "version with an epoch": ('[package]\nname = "nfua-x"\nsummary = "x"\n%sversion = "1:2.0"\n' % D, "version '1:2.0'"),
    "version with a revision": ('[package]\nname = "nfua-x"\nsummary = "x"\n%sversion = "1.0-1"\n' % D, "version '1.0-1'"),
    "section not in the list": ('[package]\nname = "nfua-x"\nsummary = "x"\n%ssection = "contrib/x11"\n' % D, "not a Debian section"),
    "arch restriction": ('[package]\nname = "nfua-x"\nsummary = "x"\n%sdepends = ["a1 [amd64]"]\n' % D, "not one Debian relation"),
    "arch qualifier other than any": ('[package]\nname = "nfua-x"\nsummary = "x"\n%sdepends = ["a1:amd64"]\n' % D, "not one Debian relation"),
    "alternatives in conflicts": ('[package]\nname = "nfua-x"\nsummary = "x"\n%sconflicts = ["a1 | b1"]\n' % D, "conflicts: 'a1 | b1'"),
    "provides with >=": ('[package]\nname = "nfua-x"\nsummary = "x"\n%sprovides = ["a1 (>= 1)"]\n' % D, "provides: 'a1 (>= 1)'"),
    "relation version not a digit": ('[package]\nname = "nfua-x"\nsummary = "x"\n%sdepends = ["a1 (>= x1)"]\n' % D, "not one Debian relation"),
    "a package twice": ('[package]\nname = "nfua-x"\nsummary = "x"\n%sdepends = ["a1", "a1"]\n' % D, "lists a package twice"),
    "lower-case modifier": ('[package]\nname = "nfua-x"\nsummary = "x"\n%s[[hotkey]]\nkey = "<super>r"\ncommand = "x"\n' % D, "not xfconf accelerator"),
    "Ctrl modifier": ('[package]\nname = "nfua-x"\nsummary = "x"\n%s[[hotkey]]\nkey = "<Ctrl>r"\ncommand = "x"\n' % D, "not xfconf accelerator"),
    "command with a tab": ('[package]\nname = "nfua-x"\nsummary = "x"\n%s[[hotkey]]\nkey = "<Super>r"\ncommand = "a\\tb"\n' % D, "command must be one line"),
    "command starting with -": ('[package]\nname = "nfua-x"\nsummary = "x"\n%s[[hotkey]]\nkey = "<Super>r"\ncommand = "-x"\n' % D, "command must be one line"),
}
# accepted by both (each also checked against the reader when its file is beside this library)
READER_OK = {
    "alternatives in depends": '[package]\nname = "nfua-x"\nsummary = "x"\n%sdepends = ["a1 | b1 (>= 2.0~rc1)", "c1:any"]\n' % D,
    "provides with =": '[package]\nname = "nfua-x"\nsummary = "x"\n%sprovides = ["a1 (= 1.0)"]\n' % D,
    "main and version": '[package]\nname = "nfua-x"\nsummary = "x"\n%smain = "src/run.py"\nversion = "1.2+git~3"\n' % D,
    "every modifier": '[package]\nname = "nfua-x"\nsummary = "x"\n%s[[hotkey]]\nkey = "<Primary><Control><Shift><Alt><Super><Mod4><Hyper><Meta>F1"\ncommand = "/usr/bin/x --y"\n' % D,
}


def _reader():
    """The ISO pipeline's reader (nfua_iso/pkgtoml.py) when its repo sits beside this library, else None."""
    from nfua_common import legacy
    for n in ("nfua-iso-dev", "nfua-iso"):
        p = os.path.join(legacy.apps_dir({}), n, "nfua_iso", "pkgtoml.py")
        if os.path.isfile(p):
            spec = importlib.util.spec_from_file_location("pkgtoml_reader", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod, p
    return None, None


def test_package_toml():
    from nfua_common import brand
    BANNED = brand.load(local=False).banned
    data, probs, warns = packaging.load(packaging.TEMPLATE)
    t.eq((probs, warns), ([], []), "the K2 template (data/templates/package.toml) validates clean")
    t.eq(data and (data["name"], data["section"], data["architecture"], data["version"], data["hotkey"]),
         ("nfua-example", "misc", "all", "auto", []), "the template's values; defaults filled")
    good = "\n".join(['[package]', 'name = "nfua-run"', 'summary = "Run box"', 'description = "Opens programs."', 'depends = ["python3", "gir1.2-gtk-3.0 (>= 3.24)", "python3-pil | python3-imaging"]',
                      '[[hotkey]]', 'key = "<Super>r"', 'command = "nfua-run"', 'startup_notify = true', ''])
    d, p, _w = packaging.validate(packaging.parse_text(good)[0])
    t.eq((p, d["section"], d["description"], d["recommends"], d["hotkey"]),
         ([], "misc", "Opens programs.", [], [{"key": "<Super>r", "command": "nfua-run", "startup_notify": True}]),
         "a minimal file: clean, defaults filled (section misc, empty lists)")
    bad = {
        "missing name": ('[package]\nsummary = "x"\n', "name is required"),
        "missing summary": ('[package]\nname = "nfua-x"\n', "summary is required"),
        "no [package]": ('x = 1\n', "[package] is missing"),
        "unknown top key": ('[package]\nname = "nfua-x"\nsummary = "x"\n[extra]\n', "unknown top-level key 'extra'"),
        "unknown package key": ('[package]\nname = "nfua-x"\nsummary = "x"\npriority = "optional"\n', "unknown key 'priority'"),
        "bad name": ('[package]\nname = "NFUA_X"\nsummary = "x"\n', "Debian names"),
        "two-line summary": ('[package]\nname = "nfua-x"\nsummary = """a\nb"""\n', "one line"),
        "empty summary": ('[package]\nname = "nfua-x"\nsummary = " "\n', "summary is empty"),
        # the planted terms come from the brand rules themselves (this file names none)
        "brand term in the summary": ('[package]\nname = "nfua-x"\nsummary = "A %s style taskbar"\n' % BANNED[0],
                                      "brand term %r" % BANNED[0]),
        "brand term in the description": ('[package]\nname = "nfua-x"\nsummary = "x"\ndescription = "Like %s"\n' % BANNED[-1],
                                          "brand term %r" % BANNED[-1]),
        "architecture": ('[package]\nname = "nfua-x"\nsummary = "x"\narchitecture = "i386"\n', "architecture 'i386'"),
        "version": ('[package]\nname = "nfua-x"\nsummary = "x"\nversion = "v1"\n', "version 'v1'"),
        "section": ('[package]\nname = "nfua-x"\nsummary = "x"\nsection = "X 11"\n', "section 'X 11'"),
        "relation": ('[package]\nname = "nfua-x"\nsummary = "x"\ndepends = ["python3, python3-gi"]\n', "is not one Debian relation"),
        "relation type": ('[package]\nname = "nfua-x"\nsummary = "x"\ndepends = "python3"\n', "depends: must be a list of strings"),
        "summary type": ('[package]\nname = "nfua-x"\nsummary = 3\n', "summary: must be a string"),
        "hotkey key syntax": ('[package]\nname = "nfua-x"\nsummary = "x"\n[[hotkey]]\nkey = "Super+R"\ncommand = "x"\n', "not xfconf accelerator"),
        "hotkey modifier": ('[package]\nname = "nfua-x"\nsummary = "x"\n[[hotkey]]\nkey = "<Win>r"\ncommand = "x"\n', "not xfconf accelerator"),
        "hotkey command": ('[package]\nname = "nfua-x"\nsummary = "x"\n[[hotkey]]\nkey = "<Super>r"\n', "command is required"),
        "hotkey unknown key": ('[package]\nname = "nfua-x"\nsummary = "x"\n[[hotkey]]\nkey = "<Super>r"\ncommand = "x"\nwhen = 1\n', "unknown key 'when'"),
        "hotkey startup_notify": ('[package]\nname = "nfua-x"\nsummary = "x"\n[[hotkey]]\nkey = "<Super>r"\ncommand = "x"\nstartup_notify = "no"\n', "true or false"),
        "duplicate hotkey": ('[package]\nname = "nfua-x"\nsummary = "x"\n[[hotkey]]\nkey = "<Control><Alt>Delete"\ncommand = "a"\n'
                             '[[hotkey]]\nkey = "<Control><Alt>Delete"\ncommand = "b"\n', "already bound by [[hotkey]] 1"),
        "not TOML": ('[package\nname = 1\n', "not valid TOML"),
    }
    bad.update(READER_CASES)
    for what, (text, needle) in bad.items():
        p = os.path.join(TMP, "toml", what.replace(" ", "-") + ".toml")
        w(p, text)
        _d, probs, _w = packaging.load(p)
        t.ok(any(needle in x for x in probs), "K2 validator: %s" % what, probs)
    _d, p2, warns = packaging.validate(packaging.parse_text(
        '[package]\nname = "other-x"\nsummary = "Ends with a stop."\ndescription = "x"\n'
        '[[hotkey]]\nkey = "<Control><Alt>Delete"\ncommand = "a"\n[[hotkey]]\nkey = "<Alt><Primary>Delete"\ncommand = "b"\n')[0])
    t.ok(p2 == [] and any("does not start with nfua-" in x for x in warns) and any("full stop" in x for x in warns)
         and any("same chord as [[hotkey]] 1" in x for x in warns),
         "style points (name, full stop, one chord spelled two ways) are warnings, not problems: the reader accepts them", (p2, warns))
    for what, text in READER_OK.items():
        _d, probs, _w = packaging.validate(packaging.parse_text(text)[0])
        t.eq(probs, [], "K2 validator accepts: %s" % what)
    reader, where = _reader()
    if reader is None:
        t.ok(True, "the pipeline's reader is not beside this library: the cross-check with it is skipped")
    else:
        rows = []
        for what, (text, _needle) in list(bad.items()) + [(k, (v, None)) for k, v in READER_OK.items()]:
            try:
                reader.parse(text, what, brand_check=lambda s: [x for x, _p in __import__("nfua_common.brand", fromlist=["x"]).terms_in(
                    s, __import__("nfua_common.brand", fromlist=["x"]).load(local=False))])
                ok_reader = True
            except reader.PackageTomlError:
                ok_reader = False
            data = packaging.parse_text(text)[0]
            ok_mine = data is not None and not packaging.validate(data)[1]
            rows.append((what, ok_reader, ok_mine))
        t.ok(all(a == b for _w2, a, b in rows), "the pipeline's reader (%s) accepts and refuses exactly the same %d files"
             % (os.path.relpath(where, os.path.dirname(os.path.dirname(where))), len(rows)),
             [r for r in rows if r[1] != r[2]])
        tpl = reader.load(packaging.TEMPLATE)
        t.eq((tpl["name"], tpl["section"], tpl["version"], tpl["main"]), ("nfua-example", "misc", "auto", None),
             "the reader reads the template")
    t.eq(packaging.hotkey_id("<Control><Alt>Delete"), "<Alt><Primary>Delete", "hotkey_id(): one spelling per key")
    t.eq(packaging.hotkey_id("Print"), "Print", "hotkey_id(): a key without modifiers")
    # a repo's packaging folder
    repo = os.path.join(TMP, "repo-ok")
    w(os.path.join(repo, "packaging", "package.toml"), good)
    w(os.path.join(repo, "packaging", "postinst"), 'if [ "$1" = configure ]; then\n    true\nfi\n')
    rep = packaging.check_repo(repo)
    t.eq((rep["problems"], rep["scripts"]), ([], ["postinst"]), "check_repo(): package.toml + a POSIX sh postinst fragment: clean")
    w(os.path.join(repo, "packaging", "prerm"), "if [[ $1 == x ]]; then\n  echo a\n")
    w(os.path.join(repo, "packaging", "notes.txt"), "x")
    w(os.path.join(repo, "packaging", "preinst"), "#!/bin/sh\ntrue\n")
    os.symlink(os.path.join(repo, "packaging", "postinst"), os.path.join(repo, "packaging", "postrm"))
    rep = packaging.check_repo(repo)
    t.ok(any("prerm: not POSIX sh" in x for x in rep["problems"]) and any("notes.txt: unknown file" in x for x in rep["problems"]),
         "check_repo(): a broken fragment and an unknown file are problems", rep["problems"])
    t.ok(any("preinst: a fragment has no #! line" in x for x in rep["problems"])
         and any("postrm: must be a regular file" in x for x in rep["problems"]),
         "check_repo(): a #! line and a linked fragment are problems (as in the reader)", rep["problems"])
    for n in ("prerm", "notes.txt", "preinst", "postrm"):
        os.remove(os.path.join(repo, "packaging", n))
    cmd = [sys.executable, "-m", "nfua_common.packaging"]
    e = {"PATH": "/usr/bin:/bin", "PYTHONPATH": ROOT}
    rc = [subprocess.run(cmd + a, capture_output=True, text=True, timeout=60, cwd=ROOT, env=e).returncode
          for a in (["check", packaging.TEMPLATE], ["check", os.path.join(TMP, "toml", "missing-name.toml")], ["bogus"], ["template"])]
    t.eq(rc, [0, 1, 2, 0], "the command: check clean 0 / problems 1 / usage 2; template prints 0")
    tpl = subprocess.run(cmd + ["template"], capture_output=True, text=True, timeout=60, cwd=ROOT, env=e).stdout
    t.eq(tpl, open(packaging.TEMPLATE).read(), "`template` prints the template file")


# ----------------------------------------------------------------------------- wire.py template
def test_wire_template():
    text = open(packaging.WIRE_TEMPLATE, encoding="utf-8").read()
    t.ok("pwd" not in text and "Claude" not in text and "expanduser" not in text and "HOME" not in text,
         "the wire.py template has no home-folder fallback and names no folder of one PC")
    apps = os.path.join(TMP, "apps")
    w(os.path.join(apps, "nfua-x", "wire.py"), text)
    probe = "import sys; sys.path.insert(0, sys.argv[1]); import wire; print(wire.library_dir()); print(sys.path[0] == sys.argv[1])"

    def go(env):
        r = subprocess.run([sys.executable, "-I", "-c", probe, os.path.join(apps, "nfua-x")], capture_output=True, text=True,
                           timeout=60, cwd=TMP, env=dict({"PATH": "/usr/bin:/bin"}, **env))
        return r.stdout.split(), r.stderr[-200:]
    t.eq(go({})[0], ["None", "True"], "no library beside it and no $NFUA_COMMON: nothing put on sys.path (the installed one is used)")
    os.symlink(ROOT, os.path.join(apps, "nfua-common"))
    t.eq(go({})[0][0], os.path.join(apps, "nfua-common"), "a checkout: the nfua-common folder beside the app")
    t.eq(go({"NFUA_COMMON": ROOT})[0][0], ROOT, "$NFUA_COMMON wins")
    t.eq(go({"NFUA_COMMON": os.path.join(TMP, "nothing")})[0][0], os.path.join(apps, "nfua-common"),
         "a $NFUA_COMMON without the library is skipped")


# ----------------------------------------------------------------------------- Q5 fonts
def _real_choice(role):
    """The real account's choice for ROLE, read only: its roles file, else its desktop xsettings file."""
    from nfua_common import signin
    for folder in (os.path.join(REAL_HOME, ".config", "nfua", "shell"),):
        try:
            with open(os.path.join(folder, fonts.ROLES_FILE), encoding="utf-8") as f:
                fam = fonts._entry(json.load(f).get(role))[0]
            if fam:
                return fam
        except (OSError, ValueError, AttributeError):
            pass
    key = fonts.DESKTOP_KEYS.get(role)
    if not key:
        return None
    v = signin.xml_value("xsettings", key, folder=os.path.join(REAL_HOME, ".config", "xfce4", "xfconf", "xfce-perchannel-xml"))
    return fonts.parse_font_name((v[1] if v else "") or "")[0]


def test_fonts_q5():
    t.eq(fonts.FREE["ui"][0], "Liberation Sans", "Q5: Liberation Sans is the ui role's first free default")
    t.eq(fonts.FREE["mono"][0], "Noto Mono", "R19: Noto Mono is the mono role's first free default")
    t.eq(fonts.FREE["mono"], ("Noto Mono", "Liberation Mono"), "R19: mono free fallback order is Noto Mono then Liberation Mono")
    old_free = dict(fonts.FREE, ui=("Selawik", "Liberation Sans"))
    new_free = dict(fonts.FREE)
    real = {}
    try:
        for which, table in (("old", old_free), ("new", new_free)):
            fonts.FREE.clear(); fonts.FREE.update(table); fonts.refresh()
            got = [(r, fonts.resolve(r, chosen=_real_choice(r) or "")) for r in fonts.ROLES]
            real[which] = [(r, g["family"], g["how"]) for r, g in got]
    finally:
        fonts.FREE.clear(); fonts.FREE.update(new_free); fonts.refresh()
    t.eq(real["new"], real["old"], "this PC's real state (read only: its xsettings file, fontconfig): every role resolves as with "
         "0.2.41's order: %s" % real["new"])
    ui = dict((r, (f, h)) for r, f, h in real["new"])["ui"]
    if _real_choice("ui") == "Arial" and fonts.installed("Arial"):
        t.eq(ui, ("Arial", "chosen"), "this PC: the ui role stays the desktop's Arial")
    # a distro stand-in: nothing chosen, both free faces "installed" (fontconfig answers stood in)
    try:
        fonts.refresh()
        for fam, have in (("liberation sans", True), ("selawik", True), ("noto mono", True), ("liberation mono", True)):
            fonts._fc_cache[("have", fam)] = have
        new = fonts.resolve("ui", chosen="")
        mono_noto = fonts.resolve("mono", chosen="")
        fonts._fc_cache[("have", "noto mono")] = False
        mono_fallback = fonts.resolve("mono", chosen="")
        fonts.FREE.clear(); fonts.FREE.update(old_free)
        old = fonts.resolve("ui", chosen="")
    finally:
        fonts.FREE.clear(); fonts.FREE.update(new_free); fonts.refresh()
    t.eq((new["family"], new["how"], old["family"]), ("Liberation Sans", "free", "Selawik"),
         "a fresh distro user with both faces present: Liberation Sans now (0.2.41 took Selawik)")
    t.eq((mono_noto["family"], mono_noto["how"]), ("Noto Mono", "free"),
         "R19: fresh distro user with Noto Mono installed resolves mono to Noto Mono")
    t.eq((mono_fallback["family"], mono_fallback["how"]), ("Liberation Mono", "free"),
         "R19: without Noto Mono, mono falls back to Liberation Mono")


def test_resolve_version():
    reader, _where = _reader()
    repo = os.path.join(TMP, "ver-repo")
    os.makedirs(repo)
    cases = []

    def case(what, data, want, files=None):
        for n in ("VERSION", "run.py", "src/app.py"):
            p = os.path.join(repo, n)
            if os.path.exists(p):
                os.remove(p)
        for n, text in (files or {}).items():
            w(os.path.join(repo, n), text)
        try:
            got = packaging.resolve_version(repo, data)
        except packaging.VersionError as e:
            got = ("error", str(e))
        ok = got == want if want != "error" else isinstance(got, tuple)
        t.ok(ok, "resolve_version: %s" % what, got)
        if reader is not None:
            try:
                theirs = reader.base_version(repo, data.get("name", "nfua-x"), data.get("version", "auto"), data.get("main"))
            except reader.PackageTomlError:
                theirs = "error"
            cases.append((what, theirs if theirs == "error" else theirs, "error" if isinstance(got, tuple) else got))
    case("an explicit version wins", {"version": "2.5", "main": "run.py"}, "2.5", {"VERSION": "9\n"})
    case("auto: the VERSION file", {"version": "auto", "main": "run.py"}, "1.4.2", {"VERSION": "1.4.2\n", "run.py": '__version__ = "3"\n'})
    case("auto: __version__ in main", {"main": "run.py"}, "0.7", {"run.py": 'import os\n__version__ = "0.7"\n'})
    case("auto: VERSION = in main", {"main": "src/app.py"}, "2.0", {"src/app.py": "VERSION = '2.0'\n"})
    case("auto without main: 0", {}, "0")
    case("main missing: error", {"main": "run.py"}, "error")
    case("main without a version line: error", {"main": "run.py"}, "error", {"run.py": "    __version__ = '1'\n"})
    case("a VERSION file that is not a version: error", {}, "error", {"VERSION": "v1\n"})
    case("main's value not a version: error", {"main": "run.py"}, "error", {"run.py": '__version__ = "dev"\n'})
    t.eq(packaging.resolve_version(repo, {"package": {"version": "3.1"}}), "3.1", "resolve_version takes the whole parsed file too")
    if reader is not None:
        t.ok(all(a == b for _w2, a, b in cases), "resolve_version = the reader's base_version on all %d cases" % len(cases),
             [c for c in cases if c[1] != c[2]])
    w(os.path.join(repo, "packaging", "package.toml"), '[package]\nname = "nfua-x"\nsummary = "x"\n%smain = "run.py"\n' % D)
    w(os.path.join(repo, "run.py"), '__version__ = "4.2"\n')
    t.eq(packaging.check_repo(repo)["version"], "4.2", "check_repo() reports the resolved version")
    os.remove(os.path.join(repo, "run.py"))
    t.ok(any("main run.py is not in the repo" in x for x in packaging.check_repo(repo)["problems"]),
         "check_repo(): a main the version needs but that is missing is a problem")



# ----------------------------------------------------------------------------- 0.2.43 Stage.code / link / session service
def _old_code():
    spec = importlib.util.spec_from_file_location("stage_code_0242", os.path.join(ROOT, "tests", "fixtures", "stage_code_0242.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _tree(root):
    out = []
    for d, dirs, names in os.walk(root):
        dirs.sort()
        for n in sorted(names):
            p = os.path.join(d, n)
            out.append((os.path.relpath(p, root), os.readlink(p) if os.path.islink(p) else open(p, "rb").read(),
                        os.lstat(p).st_mode & 0o777))
    return sorted(out)


def _staged(app_src, fn, tag, **kw):
    dest = os.path.join(TMP, "code043", tag)
    st = installer.Stage("nfua-fake", dest, here=app_src, quiet=True)
    fn(st, **kw)
    return st, _tree(os.path.join(dest, "usr/lib/nfua/nfua-fake"))


def _not_new(rel):
    """What 0.2.43+0.2.45 no longer copy by default: a .git file anywhere, the top-level packaging/ folder, root LICENSE."""
    return os.path.basename(rel) == ".git" or rel.startswith("packaging/") or rel == "LICENSE"


def test_stage_043():
    old = _old_code()
    new = installer.Stage.code
    app = os.path.join(TMP, "app043")
    for rel, text, mode in [("run.py", "print(1)\n", 0o755), ("lib/run.py", "x\n", 0o644), ("lib/x.py", "y\n", 0o644),
                            (".git", "gitdir: /nonexistent/repo/.git/worktrees/app\n", 0o644),
                            ("sub/.git", "gitdir: ../.git/modules/sub\n", 0o644), ("sub/a.py", "a\n", 0o644),
                            ("packaging/package.toml", '[package]\nname = "nfua-fake"\n', 0o644),
                            ("packaging/postinst", "#!/bin/sh\n", 0o755),
                            ("vendor/packaging/__init__.py", "VENDORED = 1\n", 0o644),
                            ("install.py", "x\n", 0o644), ("LICENSE", "licence\n", 0o644), ("README.md", "# d\n", 0o644),
                            ("icons/src/a.svg", "<svg/>\n", 0o644), ("icons/a.png", b"\x89PNG", 0o644),
                            ("shots/a.png", b"\x89PNG", 0o644), ("tests/t.py", "t\n", 0o644)]:
        w(os.path.join(app, rel), text, mode)
    git_dir = os.path.join(app, "plain", ".git")            # a .git FOLDER (a full clone below the app) as before
    w(os.path.join(git_dir, "HEAD"), "ref: refs/heads/main\n")

    _st, before = _staged(app, old.code, "old-default")
    st, after = _staged(app, new, "new-default")
    names_b, names_a = [r for r, _d, _m in before], [r for r, _d, _m in after]
    t.ok(".git" in names_b and "packaging/package.toml" in names_b,
         "0.2.42 (frozen copy) shipped the worktree's .git file and packaging/ (the gap four wave-1 groups reported)", names_b)
    t.eq([(r, d) for r, d, _m in after], [(r, d) for r, d, _m in before if not _not_new(r)],
         "0.2.43/0.2.45 defaults: same files & bytes as 0.2.42 except .git files, top-level packaging/, root LICENSE")
    t.ok(".git" not in names_a and "sub/.git" not in names_a and not any(r.startswith("packaging/") for r in names_a)
         and "LICENSE" not in names_a,
         "no .git file, no packaging/, and no root LICENSE staged", names_a)
    t.ok("vendor/packaging/__init__.py" in names_a, "a deeper folder named packaging (a vendored Python package) is kept")
    t.ok(not any(r.startswith("plain/.git") for r in names_a + names_b), "a .git folder is skipped (as before)")
    t.ok(not [p for p in tstage_problems(st.destdir) if ".git" in p or "packaging" in p],
         "the lint finds no .git / packaging entry in the 0.2.43 stage")

    # extra_skip / skip_globs keep working; "./name" = one top-level file
    _s, a2 = _staged(app, new, "extra", extra_skip=("./install.py", "./LICENSE", "./run.py", "icons/src", "shots"))
    n2 = [r for r, _d, _m in a2]
    t.ok("install.py" not in n2 and "LICENSE" not in n2 and "run.py" not in n2 and "lib/run.py" in n2,
         "extra_skip \"./name\" drops only that top-level file (lib/run.py stays)", n2)
    t.ok(not any(r.startswith(("icons/src/", "shots/")) for r in n2) and "icons/a.png" in n2,
         "extra_skip: a sub path and a bare folder name as before", n2)
    _s, a3 = _staged(app, old.code, "extra-old", extra_skip=("./install.py", "./LICENSE", "./run.py", "icons/src", "shots"))
    t.eq([(r, d) for r, d, _m in a2], [(r, d) for r, d, _m in a3 if not _not_new(r)],
         "with extra_skip: same files as 0.2.42 minus .git / packaging / root LICENSE")
    # what the wave-1 apps pass today (their own .git / packaging skips) gives the same as the defaults alone
    _s, a4 = _staged(app, new, "apps-own", extra_skip=("packaging", "./.git"),
                     skip_globs=installer.CODE_SKIP_GLOBS + (".git",))
    _s, a5 = _staged(app, new, "apps-own-0", extra_skip=())
    t.eq([x for x in a4 if not x[0].startswith("vendor/packaging/")], [x for x in a5 if not x[0].startswith("vendor/packaging/")],
         "an app's own (\"packaging\", \"./.git\") skips still work and change nothing else")
    _s, a6 = _staged(app, new, "globs", skip_globs=installer.CODE_SKIP_GLOBS + ("LICENSE",))
    t.ok("LICENSE" not in [r for r, _d, _m in a6] and ".git" not in [r for r, _d, _m in a6],
         "skip_globs = CODE_SKIP_GLOBS + (...) keeps the new .git rule")
    _s, a7 = _staged(app, new, "skip-given", skip=("tests",))
    t.ok("packaging/package.toml" in [r for r, _d, _m in a7],
         "skip= given in full replaces the defaults (the top-level packaging/ then ships, as any SKIP-replacing call did)")
    t.ok("./packaging" in installer.CODE_SKIP and ".git" in installer.CODE_SKIP_GLOBS, "CODE_SKIP / CODE_SKIP_GLOBS carry the new defaults")

    # real apps beside the library (read only; their -dev worktrees have a .git FILE): same files except .git / packaging
    from nfua_common import legacy
    real_base = legacy.apps_dir({})                      # the apps' folder beside this library (as _reader())
    seen = 0
    for name in ("nfua-taskbar", "nfua-filedialog", "nfua-cursors", "nfua-run"):
        src = next((p for p in (os.path.join(real_base, name + "-dev"), os.path.join(real_base, name)) if os.path.isdir(p)), None)
        if not src:
            continue
        seen += 1
        big = ("shots", "design", "backup", "spike", "docs", "build")
        _s, rb = _staged(src, old.code, "real-old-" + name, extra_skip=big)
        _s, ra = _staged(src, new, "real-new-" + name, extra_skip=big)
        gone = sorted(set(r for r, _d, _m in rb) - set(r for r, _d, _m in ra))
        t.ok([(r, d) for r, d, _m in ra] == [(r, d) for r, d, _m in rb if not _not_new(r)] and all(_not_new(r) for r in gone),
             "%s (%s): the default stage files match 0.2.42 except %s" % (name, os.path.basename(src), gone or "nothing"),
             gone)
    if not seen:
        t.ok(True, "no real app folder beside the library (the real-app comparison is skipped)")

    # Stage.link (0.2.43): relative links inside DESTDIR
    dest = os.path.join(TMP, "link043")
    st = installer.Stage("nfua-fake", dest, quiet=True)
    st.write("/usr/share/icons/T/cursors/pointer", b"shape")
    out = st.link("/usr/share/icons/T/cursors/hand", "pointer")
    t.ok(os.path.islink(out) and os.readlink(out) == "pointer" and open(out, "rb").read() == b"shape",
         "link(): a relative alias inside the theme folder")
    st.write("/usr/lib/nfua/nfua-fake/run", "#!/bin/sh\n", 0o755)
    out2 = st.link("/usr/bin/nfua-fake-x", "../lib/nfua/nfua-fake/run")
    t.ok(os.readlink(out2) == "../lib/nfua/nfua-fake/run" and os.path.realpath(out2) == os.path.join(st.destdir, "usr/lib/nfua/nfua-fake/run"),
         "link(): \"..\" that stays inside DESTDIR is allowed (/usr/bin -> ../lib/nfua)")
    st.link("/usr/share/icons/T/cursors/later", "not-yet")
    t.ok("/usr/share/icons/T/cursors/later" in st.files and os.path.islink(os.path.join(st.destdir, "usr/share/icons/T/cursors/later")),
         "link(): the target may be staged later (a dangling link while staging)")
    t.ok(any("later: a dangling link" in p for p in packaging.stage_problems(st.destdir)), "the lint flags it while it still dangles")
    st.write("/usr/share/icons/T/cursors/not-yet", b"shape2")
    t.ok(not [p for p in packaging.stage_problems(st.destdir) if "dangling" in p], "staged afterwards: no dangling link left")
    st.write("/usr/share/icons/T/cursors/was-file", b"old")
    st.link("/usr/share/icons/T/cursors/was-file", "pointer")
    st.link("/usr/share/icons/T/cursors/hand", "not-yet")
    t.ok(os.readlink(os.path.join(st.destdir, "usr/share/icons/T/cursors/was-file")) == "pointer"
         and os.readlink(os.path.join(st.destdir, "usr/share/icons/T/cursors/hand")) == "not-yet",
         "link(): replaces a staged file or an earlier link")
    t.eq(sorted(st.files).count("/usr/share/icons/T/cursors/hand"), 1, "link(): listed once in files")
    st.link("/usr/share/a/top", "../../..")                 # resolves to DESTDIR's own root: still inside
    refused = [
        ("an absolute target", lambda: st.link("/usr/share/icons/T/cursors/x", "/usr/share/icons/T/cursors/pointer")),
        ("a target climbing above /", lambda: st.link("/usr/share/icons/T/cursors/x", "../../../../../../etc/passwd")),
        ("a target leaving through a staged link", lambda: st.link("/usr/share/a/out", "top/../escape")),
        ("an empty target", lambda: st.link("/usr/share/icons/T/cursors/x", "")),
        ("a path outside /usr and /etc", lambda: st.link("/home/x/link", "y")),
        ("a /usr/local path", lambda: st.link("/usr/local/bin/x", "y")),
        ("a folder at the path", lambda: st.link("/usr/share/icons/T", "x")),
    ]
    for what, fn in refused:
        t.raises(SystemExit, fn, "Stage.link refuses %s" % what)
    t.ok(not os.path.lexists(os.path.join(st.destdir, "usr/share/icons/T/cursors/x"))
         and not os.path.lexists(os.path.join(st.destdir, "usr/share/a/out")), "nothing was made for a refused link")
    # the cursors package's own _stage_link (a copy of its rule): every link it accepts is made the same way
    def cursors_link(st2, abs_path, target):
        if not target or os.path.isabs(target) or ".." in target.split("/"):
            raise SystemExit("leaves")
        o = st2.path(abs_path)
        os.makedirs(os.path.dirname(o), exist_ok=True)
        if os.path.lexists(o):
            os.unlink(o)
        os.symlink(target, o)
        if abs_path not in st2.files:
            st2.files.append(abs_path)
        return o
    sa = installer.Stage("nfua-cursors", os.path.join(TMP, "link-cur-a"), quiet=True)
    sb = installer.Stage("nfua-cursors", os.path.join(TMP, "link-cur-b"), quiet=True)
    for s_ in (sa, sb):
        s_.write("/usr/share/icons/N/cursors/left_ptr", b"x")
        s_.write("/usr/share/icons/N/cursors/sub/f", b"y")
    for ap, tg in (("/usr/share/icons/N/cursors/default", "left_ptr"), ("/usr/share/icons/N/cursors/arrow", "./left_ptr"),
                   ("/usr/share/icons/N/cursors/deep", "sub/f"), ("/usr/share/icons/N/cursors/default", "sub/f")):
        cursors_link(sa, ap, tg)
        sb.link(ap, tg)
    t.eq((_tree(sa.destdir), sa.files), (_tree(sb.destdir), sb.files),
         "Stage.link = the cursors package's _stage_link on every link that one accepts (same tree, same files list)")

    # a staged install that uses link(): the stage helper lists the link, the lint is clean
    lapp = fake_app("nfua-linked", ["st.code()", "st.launcher('nfua-linked')", "st.link('/usr/bin/nfua-linked-alias', 'nfua-linked')",
                                    "st.write('/usr/share/icons/hicolor/48x48/apps/nfua-linked.png', b'\\x89PNG')",
                                    "st.link('/usr/share/icons/hicolor/48x48/apps/nfua-linked-old.png', 'nfua-linked.png')"])
    run = tstage.run(os.path.join(lapp, "install.py"), env={"NFUA_COMMON": ROOT})
    t.eq(run.rc, 0, "a staged install with st.link() runs", run.err[-400:])
    t.ok("usr/bin/nfua-linked-alias" in run.files and os.path.islink(os.path.join(run.dest, "usr/bin/nfua-linked-alias")),
         "the stage helper lists the staged link", run.files)
    t.eq(packaging.stage_problems(run.dest), [], "the lint is clean on a stage with links")
    run.cleanup()

    # Stage.dbus_session_service(bus, exec, systemd_service=None)
    st = installer.Stage("nfua-fake", os.path.join(TMP, "sess043"), quiet=True)
    plain = open(st.dbus_session_service("io.github.nfuaos.Plain1", "/usr/bin/nfua-fake --serve")).read()
    t.eq(plain, "[D-BUS Service]\nName=io.github.nfuaos.Plain1\nExec=/usr/bin/nfua-fake --serve\n",
         "without systemd_service: the 0.2.42 text, byte for byte")
    exe = "/usr/bin/python3 /usr/lib/nfua/nfua-filedialog/run.py --serve"
    bus = "org.freedesktop.impl.portal.desktop.nfua"
    got = open(st.dbus_session_service(bus, exe, systemd_service="nfua-filedialog.service")).read()
    t.eq(got, "[D-BUS Service]\nName=%s\nExec=%s\nSystemdService=%s.service\n" % (bus, exe, "nfua-filedialog"),
         "systemd_service: SystemdService= after Exec (= the filedialog package's own ACTIVATION_TEXT)")
    t.ok(got.endswith("SystemdService=nfua-filedialog.service\n"), "the unit name is written as given (with .service)")
    for bad in ("nfua-x.socket", "../nfua-x.service", "a/b.service", "", "nfua x.service", ".service"):
        t.raises(SystemExit, lambda b=bad: st.dbus_session_service("io.github.nfuaos.Bad1", "/usr/bin/x", systemd_service=b),
                 "dbus_session_service refuses systemd_service %r" % bad)
    t.ok(not os.path.exists(os.path.join(st.destdir, "usr/share/dbus-1/services/io.github.nfuaos.Bad1.service")),
         "nothing written for a refused unit name")
    rep = packaging.stage_report(st.destdir)
    t.ok(any("SystemdService=nfua-filedialog.service is not staged" in x for x in rep["warnings"]),
         "the lint warns while the named user unit is not staged", rep["warnings"])
    st.user_unit("nfua-filedialog.service", "[Service]\nExecStart=%s\n" % exe)
    rep = packaging.stage_report(st.destdir)
    t.ok(not any("SystemdService" in x for x in rep["warnings"]), "the unit staged: no warning", rep["warnings"])


# ----------------------------------------------------------------------------- 0.2.43 the library's own K1 stage
STUB_XFCONF = r"""#!/usr/bin/python3
import json, os, sys
store, log = os.environ["XFCONF_STORE"], os.environ["XFCONF_LOG"]
a = sys.argv[1:]
with open(log, "a") as f:
    f.write(json.dumps(a) + "\n")
d = json.load(open(store)) if os.path.exists(store) else {}
key = a[a.index("-c") + 1] + ":" + a[a.index("-p") + 1]
if "-r" in a:
    d.pop(key, None)
elif "-s" in a:
    d[key] = a[a.index("-s") + 1]
else:
    if key not in d:
        sys.exit(1)
    print(d[key])
    sys.exit(0)
json.dump(d, open(store, "w"))
"""
STUB_DBUS_SEND = "#!/bin/sh\necho '   boolean true'\n"
SYS_LIB = "usr/lib/python3/dist-packages"
# the ISO pipeline's copy staging of the library until 0.2.43 (nfua-iso nfua_iso/packages.py stage_copy +
# config/repos.toml at c761a3b): the K1 stage must ship the same package files
COPY_SKIP_DIRS = {"tests", "test", "shots", "design", "scratch", "packaging", ".git", ".github", "__pycache__"}
COPY_SKIP_FILES = {".gitignore", ".gitattributes", "LICENSE"}


def _copy_rule_files(base):
    out = set()
    for d, dirs, files in os.walk(base):
        dirs[:] = [x for x in dirs if x not in COPY_SKIP_DIRS]
        rel = os.path.relpath(d, base)
        for n in files:
            if n in COPY_SKIP_FILES and rel == "." or n.endswith((".md", ".pyc")):
                continue
            out.add(os.path.normpath(os.path.join(rel, n)))
    out.discard("data/legacy-names.txt")                  # the pipeline's excludes
    out.discard("data/brand-banned.txt")
    return out


def test_library_stage():
    run = tstage.run(os.path.join(ROOT, "install-library.py"))
    t.eq(run.rc, 0, "install-library.py --system --destdir DIR runs (python3 -I -B, fresh HOME)", run.err[-500:])
    pkg = os.path.join(run.dest, SYS_LIB, "nfua_common")
    wrappers = ["usr/bin/nfua-common", "usr/bin/nfua-fonts", "usr/bin/nfua-scale-signin"]
    t.ok(all(w_ in run.files for w_ in wrappers), "the three commands in /usr/bin", [f for f in run.files if f.startswith("usr/bin")])
    t.ok(all(f.startswith((SYS_LIB + "/nfua_common/", "usr/bin/")) for f in run.files),
         "nothing else: the package folder in dist-packages and /usr/bin", [f for f in run.files if not f.startswith((SYS_LIB, "usr/bin"))])
    texts = {w_: open(os.path.join(run.dest, w_)).read() for w_ in wrappers}
    t.eq(texts, {
        "usr/bin/nfua-common": '#!/bin/sh\nexec /usr/bin/python3 -P -m nfua_common "$@"\n',
        "usr/bin/nfua-fonts": '#!/bin/sh\nexec /usr/bin/env NFUA_FONTS_LAUNCHER=1 /usr/bin/python3 -P -m nfua_common.fonts "$@"\n',
        "usr/bin/nfua-scale-signin": '#!/bin/sh\nexec /usr/bin/env NFUA_SCALE_LAUNCHER=1 /usr/bin/python3 -P -m nfua_common.signin "$@"\n'},
        "the wrappers: the user install's module + launcher mark, the installed package (no PYTHONPATH, -P)")
    t.ok(all(os.access(os.path.join(run.dest, w_), os.X_OK) for w_ in wrappers), "the wrappers are executable")
    have = set(os.path.relpath(os.path.join(d, n), pkg) for d, _x, ns in os.walk(pkg) for n in ns)
    want = _copy_rule_files(os.path.join(ROOT, "nfua_common"))
    t.eq((sorted(have - want), sorted(want - have)), ([], []),
         "the package files = the ISO's copy staging of nfua_common (%d files; no legacy-names.txt or brand-banned.txt)" % len(want))
    t.ok(not os.path.exists(os.path.join(pkg, "data", "legacy-names.txt"))
         and not os.path.exists(os.path.join(pkg, "data", "brand-banned.txt"))
         and os.path.isfile(os.path.join(pkg, "data", "slots.json")),
         "data/legacy-names.txt and data/brand-banned.txt left out, the other data kept")
    same = all(open(os.path.join(pkg, r), "rb").read() == open(os.path.join(ROOT, "nfua_common", r), "rb").read() for r in sorted(have))
    t.ok(same, "every staged file is the checkout's file, byte for byte")
    rep = tstage.check(t, run, arch="all", must=["/usr/bin/nfua-scale-signin", "/" + SYS_LIB + "/nfua_common/signin.py"])
    t.eq(rep["problems"], [], "the lint is clean (architecture all)")

    # the staged commands run from the staged tree (PYTHONPATH = the staged dist-packages, a fake HOME)
    home = os.path.join(TMP, "libstage-home")
    stub = os.path.join(TMP, "libstage-bin")
    w(os.path.join(stub, "xfconf-query"), STUB_XFCONF, 0o755)
    w(os.path.join(stub, "dbus-send"), STUB_DBUS_SEND, 0o755)
    for theme in ("NFUA", "NFUA-150"):
        w(os.path.join(home, ".local", "share", "themes", theme, "xfwm4", "themerc"), "button_offset=0\n")
    store = os.path.join(TMP, "libstage-xfconf.json")
    with open(store, "w") as f:
        json.dump({"xfwm4:/general/theme": "NFUA"}, f)
    w(os.path.join(home, ".config", "xfce4", "xfconf", "xfce-perchannel-xml", "xfwm4.xml"),
      '<?xml version="1.0" encoding="UTF-8"?>\n<channel name="xfwm4" version="1.0">\n  <property name="general" type="empty">\n'
      '    <property name="theme" type="string" value="NFUA"/>\n  </property>\n</channel>\n')
    os.makedirs(os.path.join(TMP, "libstage-no-cursors"), exist_ok=True)
    env = {"PATH": stub + ":/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8", "PYTHONPATH": os.path.join(run.dest, SYS_LIB),
           "XDG_CONFIG_HOME": os.path.join(home, ".config"), "XDG_DATA_HOME": os.path.join(home, ".local", "share"),
           "XDG_STATE_HOME": os.path.join(home, ".local", "state"), "XDG_CACHE_HOME": os.path.join(home, ".cache"),
           "XDG_DATA_DIRS": os.path.join(TMP, "libstage-share"), "XCURSOR_PATH": os.path.join(TMP, "libstage-no-cursors"),
           "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent/libstage-bus", "XFCONF_STORE": store,
           "XFCONF_LOG": os.path.join(TMP, "libstage-xfconf.log")}

    def cmd(name, *args):
        return subprocess.run([os.path.join(run.dest, "usr", "bin", name)] + list(args), capture_output=True, text=True,
                              timeout=60, env=env, cwd=TMP)
    r = cmd("nfua-common", "--where")
    t.eq((r.returncode, r.stdout.strip()), (0, os.path.join(run.dest, SYS_LIB)),
         "nfua-common --where: the staged dist-packages (the wrapper imports the installed package)", r.stderr[-300:])
    import nfua_common
    ver = nfua_common.__version__
    r = cmd("nfua-common", "--version")
    t.ok(r.returncode == 0 and ver in r.stdout, "nfua-common --version: " + ver, r.stdout + r.stderr[-200:])
    w(os.path.join(TMP, "nfua_common", "__init__.py"), "raise SystemExit('the folder the command was started in was imported')\n")
    r = cmd("nfua-common", "--version")
    t.ok(r.returncode == 0 and ver in r.stdout, "-P: a nfua_common folder in the current folder is not imported", r.stdout + r.stderr[-200:])
    r = cmd("nfua-fonts", "--help")
    t.ok(r.returncode == 0 and "nfua-fonts" in r.stdout, "nfua-fonts --help", r.stdout[-300:] + r.stderr[-300:])
    r = cmd("nfua-scale-signin", "--help")
    t.ok(r.returncode == 0 and "nfua-scale-signin --sh" in r.stdout, "nfua-scale-signin --help", r.stdout[-300:] + r.stderr[-300:])
    scale_json = os.path.join(home, ".config", "nfua", "shell", "scale.json")
    w(scale_json, '{"scale": 1.5}\n')
    r = cmd("nfua-scale-signin", "--dry-run")
    try:
        dry = json.loads(r.stdout)
    except ValueError:
        dry = {}
    t.ok(r.returncode == 0 and dry.get("scale") == 1.5 and dry.get("theme_for_scale") == "NFUA-150",
         "nfua-scale-signin --dry-run: the plan for 1.5 (NFUA-150), nothing written", r.stdout[-400:] + r.stderr[-300:])
    t.eq(json.load(open(store)), {"xfwm4:/general/theme": "NFUA"}, "--dry-run wrote nothing through xfconf")
    for sc, exports, values in (
            (1.5, "export QT_SCREEN_SCALE_FACTORS='1.5;1.5;1.5;1.5;1.5;1.5;1.5;1.5'\nexport XCURSOR_SIZE=48\nexport WINIT_X11_SCALE_FACTOR=1.5\nexport QT_FONT_DPI=96\n",
             {"xfwm4:/general/theme": "NFUA-150", "xsettings:/Xft/DPI": "144", "xsettings:/Gdk/WindowScalingFactor": "1",
              "xsettings:/Gtk/CursorThemeSize": "48"}),
            (2.0, "export QT_SCREEN_SCALE_FACTORS='2;2;2;2;2;2;2;2'\nexport XCURSOR_SIZE=64\nexport WINIT_X11_SCALE_FACTOR=2\n",
             {"xfwm4:/general/theme": "NFUA", "xsettings:/Gdk/WindowScalingFactor": "2", "xsettings:/Gtk/CursorThemeSize": "64"})):
        w(scale_json, '{"scale": %s}\n' % sc)
        r = cmd("nfua-scale-signin", "--sh")
        t.eq((r.returncode, r.stdout), (0, exports),
             "nfua-scale-signin --sh at %s from the staged tree: the exports for ~/.xsessionrc" % sc, r.stderr[-300:])
        t.eq(json.load(open(store)), values, "...and through the xfconf stand-in: %s" % (
            "/Xft/DPI 144, frame theme NFUA-150, scaling factor 1, cursor 48" if sc == 1.5 else
            "frame theme NFUA, the own /Xft/DPI removed again, scaling factor 2, cursor 64"))
    log = [json.loads(x) for x in open(env["XFCONF_LOG"])]
    t.ok(["-c", "xsettings", "-p", "/Xft/DPI", "-n", "-t", "int", "-s", "144"] in log
         and ["-c", "xsettings", "-p", "/Xft/DPI", "-r"] in log, "the DPI was written as an int (1.5) and removed (2.0)")
    t.ok(not os.path.exists(os.path.join(home, ".local", "bin")), "no command went into the fake HOME")
    run.cleanup()

    # K2: the library's own packaging/package.toml (the pipeline's overlay until now)
    import nfua_common
    rr = packaging.check_repo(ROOT)
    t.eq((rr["problems"], rr["version"]), ([], nfua_common.__version__), "packaging/package.toml: valid, version auto = __version__", rr)
    data = packaging.load(os.path.join(ROOT, "packaging", "package.toml"))[0]
    t.eq((data["name"], data["architecture"], data["depends"]), ("python3-nfua-common", "all", ["python3"]),
         "python3-nfua-common, architecture all, Depends python3 (PyQt6 / gi only in the qt / gtk parts: Recommends)")
    reader, _p = _reader()
    if reader is not None:
        try:
            reader.load(os.path.join(ROOT, "packaging", "package.toml"))
            t.ok(True, "the ISO pipeline's reader accepts it")
        except reader.PackageTomlError as e:
            t.ok(False, "the ISO pipeline's reader accepts it", str(e))


def tstage_problems(dest):
    return packaging.stage_problems(dest)


def test_stage_045():
    """0.2.45 (Handover #8): Stage.code skips root ./LICENSE, keeps third_party/LICENSE, normalises exec bits."""
    app = os.path.join(TMP, "app045")
    elf = b"\x7fELF" + b"\x00" * 60
    w(os.path.join(app, "LICENSE"), "unlicense\n", 0o644)
    w(os.path.join(app, "third_party", "LICENSE"), "mit\n", 0o644)
    w(os.path.join(app, "stray_x.py"), "x = 1\n", 0o755)
    w(os.path.join(app, "shebang_nox.py"), "#!/usr/bin/python3\nprint(1)\n", 0o644)
    w(os.path.join(app, "bintool"), elf, 0o755)
    w(os.path.join(app, "libfast.so"), elf, 0o755)
    _st, got = _staged(app, installer.Stage.code, "stage045")
    modes = {r: m for r, _d, m in got}
    t.ok("LICENSE" not in modes and "third_party/LICENSE" in modes,
         "Stage.code skips root LICENSE and preserves nested third_party/LICENSE", sorted(modes))
    t.eq((modes.get("stray_x.py"), modes.get("shebang_nox.py"), modes.get("bintool"), modes.get("libfast.so")),
         (0o644, 0o755, 0o755, 0o644),
         "Stage.code normalises exec bits: stray +x -> 0o644, shebang -> 0o755, ELF bin -> 0o755, .so -> 0o644", modes)


def test_automation_uid_boundary_0247():
    """0.2.47 (M-126): non-root in_tree stops cleanly (None) on cross-UID PermissionError, while
    root (euid == 0), same-UID PermissionError, and other OSErrors still fail closed (-1)."""
    import types
    marker = automation.prefixes()[0]
    proc = os.path.join(TMP, "fake-proc-m126")

    def node(pid, ppid, env, comm="sh"):
        w(os.path.join(proc, str(pid), "environ"), b"".join(b"%s\0" % e.encode() for e in env))
        w(os.path.join(proc, str(pid), "stat"), "%d (%s) S %d 1 1 0\n" % (pid, comm, ppid))

    node(3000, 1, ["HOME=/"], "lightdm")
    node(3001, 3000, ["HOME=" + REAL_HOME], "xfce4-session")
    node(3002, 3001, ["HOME=" + REAL_HOME], "nfua-search")
    node(3012, 3000, [marker + "AGENT=1"], "agent-child")
    node(3020, 1, ["HOME=" + REAL_HOME], "same-uid-locked")
    node(3030, 1, ["HOME=/"], "missing-env")
    os.unlink(os.path.join(proc, "3030", "environ"))

    uid_map = {
        os.path.realpath(os.path.join(proc, "3000")): 0,
        os.path.realpath(os.path.join(proc, "3001")): 1000,
        os.path.realpath(os.path.join(proc, "3002")): 1000,
        os.path.realpath(os.path.join(proc, "3012")): 1000,
        os.path.realpath(os.path.join(proc, "3020")): 1000,
        os.path.realpath(os.path.join(proc, "3030")): 0,
    }
    locked_envs = {
        os.path.realpath(os.path.join(proc, "3000", "environ")),
        os.path.realpath(os.path.join(proc, "3020", "environ")),
    }
    orig_geteuid = os.geteuid
    orig_stat = os.stat
    orig_open = open
    state = {"euid": 1000}

    def fake_stat(path, *a, **kw):
        real = os.path.realpath(path)
        if real in uid_map:
            return types.SimpleNamespace(st_uid=uid_map[real])
        return orig_stat(path, *a, **kw)

    def fake_open(path, *a, **kw):
        if isinstance(path, (str, bytes, os.PathLike)) and os.path.realpath(path) in locked_envs:
            raise PermissionError(13, "Permission denied", path)
        return orig_open(path, *a, **kw)

    import builtins
    try:
        os.geteuid = lambda: state["euid"]
        os.stat = fake_stat
        builtins.open = fake_open

        # 1. Non-root (euid 1000) hitting PermissionError on UID-0 ancestor -> None / False
        state["euid"] = 1000
        t.eq(automation.in_tree(3002, proc=proc), None,
             "M-126: non-root in_tree stops cleanly (None) at UID-0 ancestor PermissionError")
        res_nonroot = automation.agent_in_tree(3002, proc=proc)
        t.ok(res_nonroot is None and not bool(res_nonroot),
             "M-126: non-root agent_in_tree returns None (falsy) at UID-0 ancestor", res_nonroot)
        t.eq(automation.in_tree(3012, proc=proc), 3012,
             "M-126: non-root in_tree still detects marked same-UID child before UID-0 ancestor")

        # 2. Root (euid 0) hitting PermissionError -> -1 / True
        state["euid"] = 0
        t.eq(automation.in_tree(3002, proc=proc), -1,
             "M-126: root (euid 0) in_tree still fails closed (-1) on PermissionError")
        res_root = automation.agent_in_tree(3002, proc=proc)
        t.ok(res_root == -1 and bool(res_root) is True,
             "M-126: root agent_in_tree fails closed (-1, truthy) on PermissionError", res_root)

        # 3. Same-UID (euid 1000) hitting PermissionError -> -1
        state["euid"] = 1000
        t.eq(automation.in_tree(3020, proc=proc), -1,
             "M-126: non-root same-UID PermissionError still fails closed (-1)")
        # 4. Non-PermissionError (FileNotFoundError) on UID-0 process -> -1
        t.eq(automation.in_tree(3030, proc=proc), -1,
             "M-126: non-PermissionError OSError on UID-0 process still fails closed (-1)")
    finally:
        builtins.open = orig_open
        os.stat = orig_stat
        os.geteuid = orig_geteuid


def test_enhances_0247():
    """0.2.47 (M-139): packaging.RELATIONS includes 'enhances' and validates it like other relation fields."""
    t.ok("enhances" in packaging.RELATIONS, "M-139: 'enhances' is in packaging.RELATIONS", packaging.RELATIONS)
    good = '[package]\nname = "nfua-x"\nsummary = "x"\ndescription = "x"\nenhances = ["nfua-desktop (>= 0.1)", "nfua-explorer:any"]\n'
    d, probs, _w = packaging.validate(packaging.parse_text(good)[0])
    t.eq((probs, d["enhances"]), ([], ["nfua-desktop (>= 0.1)", "nfua-explorer:any"]),
         "M-139: valid enhances list accepted")
    d_def, probs_def, _w = packaging.validate(packaging.parse_text('[package]\nname = "nfua-x"\nsummary = "x"\ndescription = "x"\n')[0])
    t.eq((probs_def, d_def["enhances"]), ([], []), "M-139: enhances defaults to []")
    for label, text, needle in (
        ("wrong type", '[package]\nname = "nfua-x"\nsummary = "x"\ndescription = "x"\nenhances = "nfua-desktop"\n', "enhances: must be a list of strings"),
        ("bad relation", '[package]\nname = "nfua-x"\nsummary = "x"\ndescription = "x"\nenhances = ["bad pkg"]\n', "enhances: 'bad pkg' is not one Debian relation"),
        ("alternatives", '[package]\nname = "nfua-x"\nsummary = "x"\ndescription = "x"\nenhances = ["a1 | b1"]\n', "enhances: 'a1 | b1' is not one Debian relation"),
        ("duplicate", '[package]\nname = "nfua-x"\nsummary = "x"\ndescription = "x"\nenhances = ["a1", "a1"]\n', "enhances lists a package twice"),
    ):
        _d, p, _w = packaging.validate(packaging.parse_text(text)[0])
        t.ok(any(needle in x for x in p), "M-139: enhances rejects %s" % label, p)


def test_breaks_b0():
    """Wave B0 (P0-4): packaging.RELATIONS includes 'breaks' and validates it via RELATION_RX without alternatives."""
    t.ok("breaks" in packaging.RELATIONS, "B0: 'breaks' is in packaging.RELATIONS", packaging.RELATIONS)
    t.ok("breaks" not in packaging.ALTERNATIVES, "B0: 'breaks' does not allow alternatives", packaging.ALTERNATIVES)
    t.eq(packaging.PACKAGE_KEYS.get("breaks"), ("list", False, []), "B0: 'breaks' registered in PACKAGE_KEYS")
    good = '[package]\nname = "nfua-x"\nsummary = "x"\ndescription = "x"\nbreaks = ["other-pkg (<< 1.2)"]\n'
    d, probs, _w = packaging.validate(packaging.parse_text(good)[0])
    t.eq((probs, d["breaks"]), ([], ["other-pkg (<< 1.2)"]), "B0: valid breaks = ['other-pkg (<< 1.2)'] accepted")
    good2 = '[package]\nname = "nfua-x"\nsummary = "x"\ndescription = "x"\nbreaks = ["other-pkg (<< 1.2)", "another-pkg:any (>= 0.1)", "third-pkg"]\n'
    d2, probs2, _w = packaging.validate(packaging.parse_text(good2)[0])
    t.eq((probs2, d2["breaks"]), ([], ["other-pkg (<< 1.2)", "another-pkg:any (>= 0.1)", "third-pkg"]),
         "B0: valid multi-entry breaks list accepted")
    d_def, probs_def, _w = packaging.validate(packaging.parse_text('[package]\nname = "nfua-x"\nsummary = "x"\ndescription = "x"\n')[0])
    t.eq((probs_def, d_def["breaks"]), ([], []), "B0: breaks defaults to []")
    for label, text, needle in (
        ("wrong type", '[package]\nname = "nfua-x"\nsummary = "x"\ndescription = "x"\nbreaks = "other-pkg"\n', "breaks: must be a list of strings"),
        ("bad relation", '[package]\nname = "nfua-x"\nsummary = "x"\ndescription = "x"\nbreaks = ["bad pkg"]\n', "breaks: 'bad pkg' is not one Debian relation"),
        ("bad operator", '[package]\nname = "nfua-x"\nsummary = "x"\ndescription = "x"\nbreaks = ["other-pkg (== 1.2)"]\n', "breaks: 'other-pkg (== 1.2)' is not one Debian relation"),
        ("bad version", '[package]\nname = "nfua-x"\nsummary = "x"\ndescription = "x"\nbreaks = ["other-pkg (<< v1)"]\n', "breaks: 'other-pkg (<< v1)' is not one Debian relation"),
        ("alternatives", '[package]\nname = "nfua-x"\nsummary = "x"\ndescription = "x"\nbreaks = ["a1 | b1"]\n', "no alternatives"),
        ("duplicate", '[package]\nname = "nfua-x"\nsummary = "x"\ndescription = "x"\nbreaks = ["a1", "a1"]\n', "breaks lists a package twice"),
    ):
        _d, p, _w = packaging.validate(packaging.parse_text(text)[0])
        t.ok(any(needle in x for x in p), "B0: breaks rejects %s" % label, p)


def test_triggers_b0():
    """Wave B0/B4: packaging/triggers is accepted in SCRIPTS without shebang/+x and validates directives."""
    t.ok("triggers" in packaging.SCRIPTS, "B0: 'triggers' is in packaging.SCRIPTS", packaging.SCRIPTS)
    repo = os.path.join(TMP, "repo-triggers")
    w(os.path.join(repo, "packaging", "package.toml"),
      '[package]\nname = "nfua-trig"\nsummary = "Trigger test"\ndescription = "Tests triggers."\n')
    w(os.path.join(repo, "packaging", "triggers"),
      "# watch xorg input modules\n\ninterest-noawait /usr/lib/xorg/modules/input\n"
      "activate-noawait ldconfig # inline comment\n", mode=0o644)
    rep = packaging.check_repo(repo)
    t.eq((rep["problems"], rep["scripts"]), ([], ["triggers"]),
         "B0: check_repo accepts valid non-executable packaging/triggers without shebang", rep)
    r = subprocess.run([sys.executable, "-m", "nfua_common.packaging", "check", repo],
                       capture_output=True, text=True, timeout=60, cwd=ROOT,
                       env={"PATH": "/usr/bin:/bin", "PYTHONPATH": ROOT})
    t.eq(r.returncode, 0, "B0: packaging check CLI exits 0 on repo with packaging/triggers", r.stdout + r.stderr)
    for label, content in (
        ("unknown directive", "watch /usr/lib/xorg/modules\n"),
        ("missing trigger name", "interest-noawait\n"),
        ("extra argument", "interest /a /b\n"),
    ):
        w(os.path.join(repo, "packaging", "triggers"), content, mode=0o644)
        bad_rep = packaging.check_repo(repo)
        t.ok(any("packaging/triggers:" in x for x in bad_rep["problems"]),
             "B0: packaging/triggers rejects %s" % label, bad_rep["problems"])


def test_automation_systemd_user_0248():
    """0.2.48 (M-126 follow-up): non-root in_tree stops cleanly (None) at PID-1-parented
    `systemd --user` with unreadable environ, while arbitrary same-UID unreadable processes,
    spoofed comm, and root (euid == 0) still fail closed (-1)."""
    import types
    marker = automation.prefixes()[0]
    proc = os.path.join(TMP, "fake-proc-m126-systemd")

    def node(pid, ppid, env, comm="sh", cmdline=b""):
        w(os.path.join(proc, str(pid), "environ"), b"".join(b"%s\0" % e.encode() for e in env))
        w(os.path.join(proc, str(pid), "stat"), "%d (%s) S %d 1 1 0\n" % (pid, comm, ppid))
        w(os.path.join(proc, str(pid), "cmdline"), cmdline)

    # 1. Clean daemon under systemd --user (uid 1000, ppid 1, environ chmod 000)
    node(4000, 1, ["HOME=" + REAL_HOME], "systemd", b"/usr/lib/systemd/systemd\x00--user\x00--deserialize\x0011\x00")
    node(4001, 4000, ["HOME=" + REAL_HOME], "nfua-phonelink", b"python3\x00phonelink.py\x00")
    # /lib/systemd/systemd variant
    node(4005, 1, ["HOME=" + REAL_HOME], "systemd", b"/lib/systemd/systemd\x00--user\x00")
    node(4006, 4005, ["HOME=" + REAL_HOME], "nfua-app", b"nfua-app\x00")
    # 2. Arbitrary same-UID ppid == 1 unreadable process (evil comm or non-systemd cmdline)
    node(4010, 1, ["HOME=" + REAL_HOME], "evil", b"/usr/lib/systemd/systemd\x00--user\x00")
    node(4011, 4010, ["HOME=" + REAL_HOME], "app", b"app\x00")
    node(4012, 1, ["HOME=" + REAL_HOME], "systemd", b"/tmp/fake-systemd\x00--user\x00")
    node(4013, 1, ["HOME=" + REAL_HOME], "systemd", b"/usr/lib/systemd/systemd\x00--system\x00")
    node(4014, 1, ["HOME=" + REAL_HOME], "systemd", b"/usr/lib/systemd/systemd\x00--user-evil\x00")
    # Spoofed comm containing ") S 1" and ppid 999
    node(4015, 999, ["HOME=" + REAL_HOME], "systemd) S 1 1 1 0 (", b"/usr/lib/systemd/systemd\x00--user\x00")
    # 3. Agent-marked child under systemd --user
    node(4020, 4000, [marker + "CODE=1"], "agent", b"agent\x00")
    node(4021, 4020, ["HOME=" + REAL_HOME], "nfua-phonelink", b"python3\x00phonelink.py\x00")

    unreadable_pids = (4000, 4005, 4010, 4012, 4013, 4014, 4015)
    for p in unreadable_pids:
        os.chmod(os.path.join(proc, str(p), "environ"), 0o000)

    uid_map = {os.path.realpath(os.path.join(proc, str(p))): 1000 for p in (
        4000, 4001, 4005, 4006, 4010, 4011, 4012, 4013, 4014, 4015, 4020, 4021)}
    orig_geteuid = os.geteuid
    orig_stat = os.stat
    state = {"euid": 1000}

    def fake_stat(path, *a, **kw):
        real = os.path.realpath(path)
        if real in uid_map:
            return types.SimpleNamespace(st_uid=uid_map[real])
        return orig_stat(path, *a, **kw)

    try:
        os.geteuid = lambda: state["euid"]
        os.stat = fake_stat

        # Only test real chmod PermissionError when running non-root (root ignores 000)
        if orig_geteuid() != 0:
            state["euid"] = 1000
            t.eq(automation.in_tree(4001, proc=proc), None,
                 "M-126 systemd --user: non-root in_tree stops cleanly (None) at /usr/lib/systemd/systemd --user")
            res = automation.agent_in_tree(4001, proc=proc)
            t.ok(res is None and not bool(res),
                 "M-126 systemd --user: agent_in_tree returns None (falsy)", res)
            t.eq(automation.in_tree(4006, proc=proc), None,
                 "M-126 systemd --user: /lib/systemd/systemd --user also accepted")

            for bad_pid, why in (
                (4011, "comm != systemd"),
                (4012, "non-systemd binary path"),
                (4013, "not --user"),
                (4014, "--user-evil suffix"),
                (4015, "spoofed comm with parens and ppid != 1"),
            ):
                t.eq(automation.in_tree(bad_pid, proc=proc), -1,
                     "M-126 fail-closed: same-UID unreadable (%s) returns -1" % why)

            t.eq(automation.in_tree(4021, proc=proc), 4020,
                 "M-126 systemd --user: marked agent child under systemd --user still detected")

            state["euid"] = 0
            t.eq(automation.in_tree(4001, proc=proc), -1,
                 "M-126 systemd --user: root (euid == 0) hitting unreadable systemd --user fails closed (-1)")
    finally:
        os.geteuid = orig_geteuid
        os.stat = orig_stat
        for p in unreadable_pids:
            os.chmod(os.path.join(proc, str(p), "environ"), 0o644)


def test_automation_nondumpable_ssh_0249():
    """0.2.49 (N-07): non-root in_tree continues walking past non-dumpable same-UID ancestors (such as
    `sshd-session`) when ppid > 1, stopping cleanly at root-owned ancestors while catching agent ancestors
    above or failing closed when ppid <= 1 or root (euid == 0)."""
    import types
    marker = automation.prefixes()[0]
    proc = os.path.join(TMP, "fake-proc-n07")

    def node(pid, ppid, env, comm="sh"):
        w(os.path.join(proc, str(pid), "environ"), b"".join(b"%s\0" % e.encode() for e in env))
        w(os.path.join(proc, str(pid), "stat"), "%d (%s) S %d 1 1 0\n" % (pid, comm, ppid))

    # Clean SSH login chain: python3 (5003) -> bash (5002) -> sshd-session uid 1000 (5001, non-dumpable) -> sshd-session root (5000)
    node(5000, 1, ["HOME=/root"], "sshd-session")
    node(5001, 5000, ["HOME=" + REAL_HOME], "sshd-session")
    node(5002, 5001, ["HOME=" + REAL_HOME], "bash")
    node(5003, 5002, ["HOME=" + REAL_HOME], "python3")
    # Agent spawning a non-dumpable same-UID child: python3 (5012) -> non-dumpable (5011, uid 1000) -> bash (5010, marked)
    node(5010, 1, ["HOME=" + REAL_HOME, marker + "CODE=1"], "bash")
    node(5011, 5010, ["HOME=" + REAL_HOME], "wrapper")
    node(5012, 5011, ["HOME=" + REAL_HOME], "python3")
    # Orphaned same-UID unreadable (ppid == 1) still fails closed (-1)
    node(5020, 1, ["HOME=" + REAL_HOME], "orphan")

    uid_map = {
        os.path.realpath(os.path.join(proc, "5000")): 0,
        os.path.realpath(os.path.join(proc, "5001")): 1000,
        os.path.realpath(os.path.join(proc, "5002")): 1000,
        os.path.realpath(os.path.join(proc, "5003")): 1000,
        os.path.realpath(os.path.join(proc, "5010")): 1000,
        os.path.realpath(os.path.join(proc, "5011")): 1000,
        os.path.realpath(os.path.join(proc, "5012")): 1000,
        os.path.realpath(os.path.join(proc, "5020")): 1000,
    }
    locked = {
        os.path.realpath(os.path.join(proc, "5000", "environ")),
        os.path.realpath(os.path.join(proc, "5001", "environ")),
        os.path.realpath(os.path.join(proc, "5011", "environ")),
        os.path.realpath(os.path.join(proc, "5020", "environ")),
    }
    orig_geteuid, orig_stat, orig_open = os.geteuid, os.stat, open
    state = {"euid": 1000}

    def fake_stat(path, *a, **kw):
        real = os.path.realpath(path)
        if real in uid_map:
            return types.SimpleNamespace(st_uid=uid_map[real])
        return orig_stat(path, *a, **kw)

    def fake_open(path, *a, **kw):
        if isinstance(path, (str, bytes, os.PathLike)) and os.path.realpath(path) in locked:
            raise PermissionError(13, "Permission denied", path)
        return orig_open(path, *a, **kw)

    import builtins
    try:
        os.geteuid = lambda: state["euid"]
        os.stat = fake_stat
        builtins.open = fake_open

        t.eq(automation.in_tree(5003, proc=proc), None,
             "N-07: clean SSH chain (same-UID non-dumpable sshd-session -> root sshd-session) returns None")
        t.eq(automation.in_tree(5012, proc=proc), 5010,
             "N-07: same-UID non-dumpable child under agent-marked ancestor still returns agent pid")
        t.eq(automation.in_tree(5020, proc=proc), -1,
             "N-07: same-UID non-dumpable process with ppid == 1 still fails closed (-1)")
        state["euid"] = 0
        t.eq(automation.in_tree(5003, proc=proc), -1,
             "N-07: root (euid == 0) still fails closed (-1) on unreadable ancestor")
    finally:
        builtins.open = orig_open
        os.stat = orig_stat
        os.geteuid = orig_geteuid


for fn in (test_automation, test_automation_uid_boundary_0247, test_automation_systemd_user_0248,
           test_automation_nondumpable_ssh_0249, test_helper_path, test_is_live, test_stage_ext, test_lint_bad,
           test_stage_helper_catches, test_package_toml, test_enhances_0247, test_breaks_b0, test_triggers_b0, test_resolve_version, test_wire_template, test_fonts_q5,
           test_stage_043, test_stage_045, test_library_stage):
    t.section(fn)
shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(t.finish())
