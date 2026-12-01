"""The pill on a hidden screen: when the daemon ends (stdin closed) right after a command, the
result stays visible for its full time and then the pill process quits by itself."""
from nfua_common.testing import require_harness; require_harness()  # noqa: E702

import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("voice osd")
assert os.environ.get("DISPLAY") not in ("", ":0", ":0.0"), "only on the hidden screen"
env = dict(os.environ, QT_LOGGING_RULES="qt.qpa.*=false")


def pill():
    return subprocess.Popen(["/usr/bin/python3", os.path.join(os.path.dirname(HERE), "osd.py")],
                            stdin=subprocess.PIPE, text=True, env=env)


p = pill()
p.stdin.write('ok "Open Dota"  Opening Dota 2\n')
p.stdin.flush()
time.sleep(0.8)
p.stdin.close()                                     # the daemon exits right after the command
time.sleep(1.0)
t.ok(p.poll() is None, "the result is still shown after the daemon ended")
try:
    p.wait(timeout=5)
except subprocess.TimeoutExpired:
    p.kill()
t.ok(p.returncode is not None and p.returncode == 0, "the pill quits by itself after its 3 s", p.returncode)

p = pill()
p.stdin.write("listening\nhide\n")
p.stdin.flush()
time.sleep(0.8)
t0 = time.monotonic()
p.stdin.close()
try:
    p.wait(timeout=3)
except subprocess.TimeoutExpired:
    p.kill()
t.ok(p.returncode == 0 and time.monotonic() - t0 < 1.5, "nothing shown: it quits at once")
sys.exit(t.finish())
