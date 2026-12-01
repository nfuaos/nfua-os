"""Start the real program on the stand-in machine (tests/standins.py, "mixed"): for the quick
starts of the suite, which must not read the real system either.

    world_run.py FOLDER [run.py arguments...]
"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tests"))
sys.path.insert(0, HERE)
from nfua_security import wire   # noqa: E402,F401
from nfua_common import testing   # noqa: E402

testing.require_harness()
import standins   # noqa: E402

folder = sys.argv[1]
os.makedirs(folder, exist_ok=True)
env = standins.World(folder).env("mixed")
env["PATH"] = env["PATH"] + ":/usr/bin:/bin"
env.update(NFUA_SECURITY_TEST="1", NFUA_SECURITY_OPENED=os.path.join(folder, "opened.jsonl"))
os.execve(sys.executable, [sys.executable, os.path.join(HERE, "run.py")] + sys.argv[2:], env)
