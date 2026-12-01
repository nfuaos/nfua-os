#!/usr/bin/env python3
"""install.py's automation-session gate (audit H-03): the library's automation.refuse() refuses
--trial, the switch and --undo with exit 3 when ANY automation-session variable is set and HOME is the
real home (before: only one variable was checked, and --undo had no gate at all). --dry-run, --status
and a test HOME pass.

Safe by construction: every action runs in a child process whose first step after the gate
(preflight / the install record) is replaced by a stub that raises, so nothing past the gate can
ever run, whatever the gate does. No screen, no bus, nothing written."""
import os
import pwd
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import lockscreen  # noqa: E402,F401  (first: finds the library)
from nfua_common import automation  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("nfua-lockscreen install gate")
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
AGENT_LABEL = automation.label()

CHILD = r"""
import sys
sys.path.insert(0, sys.argv[1])
import install
class Reached(Exception):
    pass
def stub(*a, **k):
    raise Reached()
install.preflight = install.record = install.kill_lock = install.ss_pids = stub
try:
    rc = install.main(sys.argv[2:])
    print("RC", rc)
except Reached:
    print("REACHED")
except SystemExit as e:
    print("EXIT", e.code)
"""


def action(args, home, extra=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))}
    env.update(HOME=home, **(extra or {}))
    r = subprocess.run([sys.executable, "-c", CHILD, ROOT] + args, env=env, capture_output=True, text=True,
                       timeout=30)
    return r.stdout.strip().splitlines()[-1:] or [r.stderr.strip()[-200:]], r.stderr


CLAUDE = {"CLAUDE_TEST_GATE": "1"}          # a CLAUDE* variable that is not CLAUDECODE
for args in (["--trial"], [], ["--force"], ["--undo"], ["--undo", "--kill-lock"]):
    out, err = action(args, REAL_HOME, CLAUDE)
    t.eq(out, ["EXIT 3"], "real HOME + CLAUDE_TEST_GATE: %s refused with exit 3" % (" ".join(args) or "(switch)"))
    t.ok(AGENT_LABEL in err, "  ... and says why", err[-200:])
out, _ = action(["--undo"], REAL_HOME, {"CLAUDECODE": "1"})
t.eq(out, ["EXIT 3"], "real HOME + CLAUDECODE: --undo refused with exit 3")
for k, v in (("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
    for args in (["--trial"], [], ["--undo"]):
        out, err = action(args, REAL_HOME, {k: v})
        t.eq(out, ["EXIT 3"], "real HOME + %s: %s refused with exit 3" % (k, " ".join(args) or "(switch)"))
        t.ok(AGENT_LABEL in err, "  ... and says why (%s)" % k, err[-200:])

for args in (["--trial", "--dry-run"], ["--dry-run"], ["--undo", "--dry-run"], ["--status"]):
    out, _ = action(args, REAL_HOME, CLAUDE)
    t.eq(out, ["REACHED"], "real HOME + CLAUDE*: %s passes the gate (changes nothing)" % " ".join(args))

with tempfile.TemporaryDirectory(prefix="nfua-lockscreen-gate-") as home:
    for args in (["--trial"], [], ["--undo"]):
        out, _ = action(args, home, CLAUDE)
        t.eq(out, ["REACHED"], "test HOME + CLAUDE*: %s passes the gate" % (" ".join(args) or "(switch)"))
for args in (["--trial"], [], ["--undo"]):
    out, _ = action(args, REAL_HOME)
    t.eq(out, ["REACHED"], "the user's own session (no CLAUDE*): %s passes the gate" % (" ".join(args) or "(switch)"))
sys.exit(t.finish())
