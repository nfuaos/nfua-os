"""Open the window on a private hidden screen and save a screenshot: shot.py OUT.png
Uses whatever HOME/env it is given (tests pass a sandbox).
NOT A TEST: manual screenshot tool, not run by tests/all.sh (test_gui.py SHOTS_DIR saves the suite's own shots)."""
import os
import pwd
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import wire  # noqa: E402,F401  (finds the library)
from nfua_common.testing import hidden  # noqa: E402

out = sys.argv[1]
here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
keep = {k: v for k, v in os.environ.items() if k in ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME")
        or k.startswith(("NFUA_STARTUP_", "FAKE_"))}
keep["NFUA_STARTUP_TIMING"] = "1"
with hidden.Session(app="nfua-startup", wm=False, env=keep, quiet=True) as ses:
    p = ses.popen(["python3", os.path.join(here, "run.py")])
    time.sleep(float(os.environ.get("SHOT_WAIT", "2.5")))
    subprocess.run(["python3", os.path.expanduser("~/.local/bin/hidden-shot"), out, ses.display], env=ses.env)
