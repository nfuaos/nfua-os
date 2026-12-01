"""Audit wave B0 / H5 for the root service's logic (fwservice.Firewall) with a STAND-IN ufw (a Python
function, no ufw program runs, no sandbox, no D-Bus, no screen): a profile's ports may not be empty or
"any", a failed `ufw app update` puts the profile back, a failed import after `ufw --force reset` puts
ufw's rules and settings back byte for byte, the parent walk fails closed past MAX_DEPTH. Everything in a
throwaway folder; the host's ufw files are compared before and after."""

import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "service"))
sys.path.insert(0, ROOT)
import wire                                            # noqa: E402,F401  (finds the library)
from nfua_common.testing.check import Checks          # noqa: E402

import fwservice as fs                                 # noqa: E402
import sandbox                                         # noqa: E402

t = Checks("hardening")
before = sandbox.host_checks()
work = tempfile.mkdtemp(prefix="nfua-fw-hard-", dir=os.environ.get("W") or None)
RULES = ("before.rules", "before6.rules", "after.rules", "after6.rules", "user.rules", "user6.rules")


def rd(p, mode="r"):
    with open(p, mode) as f:
        return f.read()


def wr(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)


class StandInUfw:
    """Plays /usr/sbin/ufw on the throwaway files: reset (moves *.rules away, writes templates, turns it
    off), enable / disable / logging (ufw.conf), app update, status; any other command is a rule and is
    appended to user.rules. `fail` = the first word of the next command that fails (once: exit 1, ERROR)."""

    def __init__(self, paths):
        self.paths = paths
        self.calls = []
        self.fail = None
        self.n = 0

    def conf(self, key, value):
        p = os.path.join(self.paths.etc_ufw, "ufw.conf")          # in place, as ufw does
        lines = rd(p).splitlines()
        new = ["%s=%s" % (key, value) if ln.startswith(key + "=") else ln for ln in lines]
        if new == lines and not any(ln.startswith(key + "=") for ln in lines):
            new.append("%s=%s" % (key, value))
        wr(p, "\n".join(new) + "\n")

    def __call__(self, argv):
        assert argv[0] == fs.UFW, argv
        args = argv[1:]
        self.calls.append(args)
        word = [a for a in args if a != "--force"][0]
        if self.fail == word:
            self.fail = None                     # once: the rollback's own commands work
            return 1, "", "ERROR: stand-in failure of %s" % word
        top = self.paths.etc_ufw
        if word == "reset":
            self.n += 1
            for n in RULES:
                p = os.path.join(top, n)
                if os.path.exists(p):
                    os.rename(p, "%s.2026112%d_000000" % (p, self.n))
                wr(p, "# template %s\n" % n)
            self.conf("ENABLED", "no")
            return 0, "Backing up ...", ""
        if word == "enable":
            self.conf("ENABLED", "yes")
            return 0, "Firewall is active and enabled on system startup", ""
        if word == "disable":
            self.conf("ENABLED", "no")
            return 0, "Firewall stopped and disabled on system startup", ""
        if word == "logging":
            self.conf("LOGLEVEL", args[-1])
            return 0, "Logging enabled", ""
        if word == "status":
            on = "ENABLED=yes" in rd(os.path.join(top, "ufw.conf"))
            return 0, "Status: %s" % ("active" if on else "inactive"), ""
        if word == "app":
            return 0, "Rules updated for profile '%s'" % args[-1], ""
        with open(os.path.join(top, "user.rules"), "a") as f:
            f.write("# stand-in rule: %s\n" % " ".join(args))
        return 0, "Rule added", ""


def layout(name, enabled=True):
    w = os.path.join(work, name)
    p = fs.Paths(etc_ufw=os.path.join(w, "etc/ufw"), default_ufw=os.path.join(w, "etc/default/ufw"),
                 state_dir=os.path.join(w, "var/lib/nfua-firewall"), sys_net=os.path.join(w, "sys/class/net"))
    for n in RULES:
        wr(os.path.join(p.etc_ufw, n), "# the user's %s\n### tuple ### allow tcp 22 0.0.0.0/0 any 0.0.0.0/0 in\n" % n)
    wr(os.path.join(p.etc_ufw, "ufw.conf"), "ENABLED=%s\nLOGLEVEL=medium\n" % ("yes" if enabled else "no"))
    wr(p.default_ufw, "IPV6=yes\nDEFAULT_INPUT_POLICY=\"DROP\"\n")
    wr(os.path.join(p.apps_dir, "nfua-fw-test"), "[Test App]\ntitle=Test App\ndescription=a test\nports=51413/tcp|51413/udp\n")
    wr(os.path.join(p.apps_dir, "package-profile"), "[Package]\ntitle=Package\ndescription=x\nports=631/tcp\n")
    kept = dict(fs.validate_rule({"name": "Kept", "protocol": "tcp", "local_ports": "22"}, set()), applied=[])
    wr(p.state_file, json.dumps({"version": 1, "networks": {}, "rules": {"keep-me": kept}, "order": ["keep-me"]}) + "\n")
    os.makedirs(os.path.join(p.sys_net, "enp1s0"))
    wr(os.path.join(p.sys_net, "enp1s0", "operstate"), "up\n")
    ufw = StandInUfw(p)
    return p, ufw, fs.Firewall(p, runner=ufw, subnets=lambda: {"enp1s0": ["10.1.2.0/24"]})


def tree(p):
    """Every file under the layout's etc/ufw, /etc/default/ufw and the state file: {path: bytes} (ufw's own
    reset copies *.rules.<time> left out: ufw keeps those by itself)."""
    out = {}
    for d, _dirs, files in os.walk(p.etc_ufw):
        for n in files:
            if ".rules." not in n:
                out[os.path.join(d, n)] = rd(os.path.join(d, n), "rb")
    out[p.default_ufw] = rd(p.default_ufw, "rb")
    out[p.state_file] = rd(p.state_file, "rb")
    return out


def profile_ports():
    p, ufw, fw = layout("profile")
    prof = os.path.join(p.apps_dir, "nfua-fw-test")
    orig = rd(prof, "rb")
    for bad in ("any/tcp", "/tcp", "any/tcp|51413/udp", "51413/tcp|/udp", "", "any", " any /udp"):
        t.raises(fs.Invalid, lambda b=bad: fw.update_app_profile("Test App", b), "profile ports %r refused" % bad)
    t.eq(rd(prof, "rb"), orig, "refused port lists changed nothing")
    t.eq([c for c in ufw.calls if c[:1] == ["app"]], [], "no ufw app update for a refused list")
    fw.update_app_profile("Test App", "52146/tcp|52146/udp")
    t.ok("ports=52146/tcp|52146/udp" in rd(prof), "a real port list is written", rd(prof))
    t.eq(ufw.calls[-1], ["app", "update", "Test App"], "then ufw app update runs")
    os.chmod(prof, 0o640)
    good = rd(prof, "rb")
    ufw.fail = "app"
    try:
        fw.update_app_profile("Test App", "6000/tcp")
        t.ok(False, "a failed ufw app update must fail the change")
    except fs.Failed as e:
        t.ok("put back" in str(e), "a failed ufw app update says the profile was put back", str(e))
    t.eq(rd(prof, "rb"), good, "a failed ufw app update puts the profile back byte for byte")
    t.eq(oct(os.stat(prof).st_mode & 0o777), "0o640", "... with its mode")
    ufw.fail = None
    t.raises(fs.Invalid, lambda: fw.update_app_profile("Package", "1/tcp"), "a package's profile still not changed")


def import_rollback():
    pol = {"format": fs.POLICY_FORMAT, "logging": "high", "enabled": True,
           "rules": [{"name": "Web in", "direction": "in", "action": "allow", "protocol": "tcp", "local_ports": "8080",
                      "profiles": ["private", "public"], "enabled": True}]}
    for was_on in (True, False):
        for step in ("logging", "allow", "enable", "reset"):
            p, ufw, fw = layout("import-%s-%s" % (step, was_on), enabled=was_on)
            snap = tree(p)
            ufw.fail = step
            try:
                fw.import_policy(json.dumps(pol))
                t.ok(False, "the import must fail when ufw %s fails" % step)
            except fs.Failed as e:
                t.ok("import was undone" in str(e) and "back as they were" in str(e),
                     "on%s, ufw %s fails: the error says the import was undone" % ("" if was_on else "off", step), str(e))
            ufw.fail = None
            t.eq(tree(p), snap, "firewall %s, ufw %s fails: every rules file, ufw.conf, /etc/default/ufw and "
                 "state.json back byte for byte" % ("on" if was_on else "off", step))
            last = ufw.calls[-1]
            t.eq(last, ["--force", "enable"] if was_on else ["disable"],
                 "firewall %s, ufw %s fails: ufw loads the old rules (%s)" % ("on" if was_on else "off", step,
                                                                              "enable" if was_on else "disable"), last)
    p, ufw, fw = layout("import-ok")
    fw.import_policy(json.dumps(pol))
    t.ok(["--force", "reset"] in ufw.calls and "LOGLEVEL=high" in rd(os.path.join(p.etc_ufw, "ufw.conf")),
         "a good import still resets and applies the policy")
    t.ok("8080" in rd(os.path.join(p.etc_ufw, "user.rules")) and "keep-me" not in rd(p.state_file),
         "... its rule in, the old rules out")


def depth():
    proc = os.path.join(work, "proc")

    def chain(start, n):
        for i in range(n):
            pid = start + i
            wr(os.path.join(proc, str(pid), "environ"), "HOME=/x\0")
            wr(os.path.join(proc, str(pid), "stat"), "%d (sh) S %d 0 0\n" % (pid, pid + 1 if i < n - 1 else 1))
    chain(1000, 50)
    t.eq(fs.agent_in_tree(1000, 1, proc=proc), None, "a clean chain of 50 parents passes")
    chain(5000, fs.MAX_DEPTH + 20)
    t.eq(fs.agent_in_tree(5000, 1, proc=proc), -1, "a chain deeper than MAX_DEPTH is refused (fail closed)")
    chain(9000, fs.MAX_DEPTH)
    t.eq(fs.agent_in_tree(9000, 1, proc=proc), None, "exactly MAX_DEPTH clean parents still pass")
    t.eq(fs.MAX_CALLS, 16, "16 calls at once at most (Busy beyond)")


def log_clipping_and_rotation():
    """X-2: _short / _clip_log_value bound strings/collections without tuple-slicing bugs, sanitize
    newlines, and Service.log caps/rotates changes.log at LOG_MAX_BYTES."""
    p, _ufw, fw = layout("log-x2")
    s1 = "A" * 120 + "\nB\rC"
    clipped = fs._short(s1, 40)
    t.eq(len(clipped), 43, "_short slices string to 40 + '...' (no tuple slice bug)", clipped)
    t.ok("\n" not in clipped and "\r" not in clipped, "_short strips CR/LF")

    args = [{"name": "N" * 200, "extra": ["X" * 200] * 30, "k" * 100: "V" * 200}]
    cv = fs._clip_log_value(args)
    t.eq(len(cv[0]["name"]), 83, "_clip_log_value caps string values at 80 + '...'")
    t.eq(len(cv[0]["extra"]), 17, "_clip_log_value caps lists at 16 + summary")
    t.ok(("k" * 40 + "...") in cv[0], "_clip_log_value caps dict keys at 40 + '...'")

    class FakeConn:
        def register_object(self, *a):
            return 1

    saved_cap = fs.LOG_MAX_BYTES
    fs.LOG_MAX_BYTES = 200
    try:
        svc = fs.Service(FakeConn(), fw, None)
        for i in range(6):
            svc.log(1000, 42, "AddRule\nINJECT", [{"name": "R" * 150}], "done\nFAKE")
        log_text = rd(p.log_file)
        rot_text = rd(p.log_file + ".1")
        t.ok(os.path.getsize(p.log_file) < 400 and len(rot_text) >= 200,
             "Service.log rotates changes.log to changes.log.1 once LOG_MAX_BYTES is reached")
        t.ok(not any(ln.startswith(("INJECT", "FAKE")) for ln in (log_text + rot_text).splitlines()),
             "Service.log sanitizes newlines in method and result")
    finally:
        fs.LOG_MAX_BYTES = saved_cap


for fn in (profile_ports, import_rollback, depth, log_clipping_and_rotation):
    t.section(fn)
t.eq(sandbox.host_checks(), before, "the host's ufw files did not change")
sys.exit(t.finish())
