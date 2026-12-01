#!/usr/bin/python3
"""pkexec stand-in for the tests: first on the PATH of every test session (next to the sudo stand-in), so
neither the app nor a test ever reaches the real pkexec, polkit or its password dialog. It records each
call (one JSON list per line in $TM_FAKE_PKEXEC_LOG) and answers as the word in $TM_FAKE_PKEXEC_MODE_FILE
says (read at every call):
  run       runs the command as the same user (what pkexec does after the password: exec it)
  dismiss   the password dialog was closed: pkexec's message, exit 126
  refuse    polkit's policy said no: pkexec's message, exit 127 (the default: nothing is ever run)
  noagent   no polkit agent in the session: pkexec's message, exit 127"""
import json
import os
import sys

argv = sys.argv[1:]
log = os.environ.get("TM_FAKE_PKEXEC_LOG")
if log:
    with open(log, "a") as f:
        f.write(json.dumps(argv) + "\n")
mode = "refuse"
try:
    with open(os.environ.get("TM_FAKE_PKEXEC_MODE_FILE", "")) as f:
        mode = f.read().strip() or mode
except OSError:
    pass
if mode == "run" and argv:
    os.execvp(argv[0], argv)
msg = {"dismiss": "Request dismissed", "noagent": "No authentication agent found."}.get(mode, "Not authorized\n\nThis incident has been reported.")
sys.stderr.write("Error executing command as another user: " + msg + "\n")
sys.exit(126 if mode == "dismiss" else 127)
