"""Firewall status of listening ports, read only, from the firewall app's `--list --json`.

The command is `nfua-firewall`, found by `nfua_common.apps.command` (the new name, else the
installed old name). `$NFUA_RESMON_FIREWALL` names another command (tests use a stand-in).
Nothing here changes the firewall.
"""
import json
import os
import shutil
import subprocess

from nfua_common import apps

COMMAND = "nfua-firewall"


def command(environ=None):
    env = (os.environ if environ is None else environ).get("NFUA_RESMON_FIREWALL")
    if env:
        return env if os.path.isabs(env) or shutil.which(env) else None
    return apps.command(COMMAND, environ)


def read(timeout=5.0):
    """The firewall's JSON, or {"error": why}."""
    cmd = command()
    if not cmd:
        return {"error": "the firewall program is not installed"}
    try:
        r = subprocess.run([cmd, "--list", "--json"], capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        return json.loads(r.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return {"error": "the firewall did not answer (%s)" % e.__class__.__name__}


def _port_in(spec, port):
    spec = str(spec or "").strip()
    if not spec or spec.lower() == "any":
        return True
    for part in spec.replace(" ", "").split(","):
        if "-" in part or ":" in part:
            a, _, b = part.replace(":", "-").partition("-")
            try:
                if int(a) <= port <= int(b):
                    return True
            except ValueError:
                continue
        else:
            try:
                if int(part) == port:
                    return True
            except ValueError:
                continue
    return False


def _proto_in(spec, proto):
    s = str(spec or "any").upper()
    return s in ("ANY", "") or proto.upper() in s.replace("+", " ").split()


def status_of(fw, port, proto):
    """The text of the Firewall Status column for one listening port."""
    if not isinstance(fw, dict) or fw.get("error"):
        return "Unknown"
    if not fw.get("enabled"):
        return "Firewall off"
    allowed = blocked = False
    for r in fw.get("inbound") or []:
        if str(r.get("enabled", "Yes")).lower() not in ("yes", "true", "1"):
            continue
        if not _proto_in(r.get("protocol"), proto) or not _port_in(r.get("local_port"), port):
            continue
        act = str(r.get("action", "")).lower()
        if act.startswith("block") or act.startswith("deny"):
            blocked = True
        elif act.startswith("allow"):
            allowed = True
    if blocked:
        return "Blocked"
    if allowed:
        return "Allowed, not restricted"
    default = str((fw.get("defaults") or {}).get("incoming", "drop")).lower()
    return "Allowed, not restricted" if default in ("allow", "accept") else "Not allowed"
