"""Agent sessions are read-only: every clean is refused when an agent marker variable is in the
environment (the window and the command line). The root helper checks the caller's whole process
tree as well."""

import os

from nfua_common import automation

WORDS = ("Started from an automation session (agent-session variables): Disk Cleanup only "
         "scans here (--scan --json, --plan). Open Disk Cleanup from the Start menu to delete files.")


def refusal(env=None):
    return WORDS if automation.in_environ(os.environ if env is None else env) else None
