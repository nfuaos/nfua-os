"""Agent sessions are read-only: every change is refused when automation markers are in the
environment (the windows and the command line). The root helper checks the caller's whole process tree as well."""

from nfua_common import automation

WORDS = ("Started from an automation session: "
         "restore points can only be looked at here (--list, --status, --scan, --plan). Open System Protection from "
         "the Start menu to create, delete or restore points.")


def refusal(env=None):
    return WORDS if automation.in_environ(env) else None
