#!/usr/bin/python3
"""sudo stand-in for the tests: first on the PATH of every test session, so neither the app nor a
test ever reaches real root. It records each call (one JSON list per line in $TM_FAKE_SUDO_LOG)
and answers from $TM_FAKE_SUDO_ANSWERS ({"cat /proc/…/syscall": "text", …}, keyed by the
command after sudo's own options). Anything else is refused the way `sudo -n` refuses:
exit 1, "a password is required". Nothing is ever run."""
import json
import os
import sys

argv = sys.argv[1:]
log = os.environ.get("TM_FAKE_SUDO_LOG")
if log:
    with open(log, "a") as f:
        f.write(json.dumps(argv) + "\n")
cmd = list(argv)
while cmd and cmd[0].startswith("-"):        # -n, -E, --
    if cmd.pop(0) == "--":
        break
answers = {}
try:
    with open(os.environ.get("TM_FAKE_SUDO_ANSWERS", "")) as f:
        answers = json.load(f)
except (OSError, ValueError):
    pass
key = " ".join(cmd)
if key in answers:
    sys.stdout.write(answers[key])
    sys.exit(0)
sys.stderr.write("sudo: a password is required\n")
sys.exit(1)
