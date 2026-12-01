"""Automation sessions are read-only: every change is refused when a session marker from
`nfua_common.automation` is in the environment (the window and the command line). The root helper checks
the caller's whole process tree as well."""

from nfua_common import automation

WORDS = ("Started from an %s: "
         "App Installer only looks here (--list, --search, --show, --plan). Open App Installer from the Start menu "
         "to install, remove or update." % automation.label())


def refusal(env=None):
    return WORDS if automation.in_environ(env) else None
