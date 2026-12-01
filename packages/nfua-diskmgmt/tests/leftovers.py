"""Exit 1 (and list them) when a stand-in pid from tests/fixture.py's log still runs as a stand-in
(dbus-daemon / standin_udisks.py / dmservice.py). A reused pid running something else is ignored.
Never kills anything: a leftover is a test bug to fix."""
import os
import sys

left = []
try:
    pids = sorted({int(x) for x in open(sys.argv[1]) if x.strip()})
except (OSError, IndexError, ValueError) as e:
    print("cannot read the pid log: %s" % e)
    sys.exit(1)
for pid in pids:
    try:
        cmd = open("/proc/%d/cmdline" % pid, "rb").read()
    except OSError:
        continue
    if (b"dbus-daemon" in cmd and b"nfua-diskmgmt" in cmd) or b"standin_udisks.py" in cmd or b"dmservice.py" in cmd:
        left.append("%d %s" % (pid, cmd.replace(b"\0", b" ").decode(errors="replace")[:160]))
print("\n".join(left) if left else "none of %d left" % len(pids))
sys.exit(1 if left else 0)
