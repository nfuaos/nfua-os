"""N quick starts and quits of the app (nfua_common.testing.startquit) against the stand-in, so a crash
at exit that shows only some of the time is found. Run inside nfua_hidden."""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
if os.environ.get("DISPLAY", "") in ("", ":0", ":0.0") or not os.environ.get("W"):
    sys.exit("FAIL not on a hidden screen")
import sandbox   # noqa: E402
from nfua_common.testing import startquit   # noqa: E402

args = sys.argv[1:]
n = int(args[args.index("-n") + 1]) if "-n" in args else 20
hold = float(args[args.index("--hold") + 1]) if "--hold" in args else 0.0
SB = sandbox.Sandbox(os.path.join(os.environ["W"], "acc-quick"))
try:
    kw = {"hold": hold} if hold else {}
    r = startquit.run([sys.executable, os.path.join(HERE, "run.py")], app="nfua-accounts", n=n, **kw)
    ok = not r["crashed"] and not r["stuck"]
    print(startquit.text(r))
    print("%s %d quick starts%s" % ("PASS" if ok else "FAIL", n, " (hold %.1f s)" % hold if hold else ""))
    print("%d passed, %d failed" % (1 if ok else 0, 0 if ok else 1))
finally:
    SB.stop()
