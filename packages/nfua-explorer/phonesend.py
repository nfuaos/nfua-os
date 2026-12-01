"""Send to > Phone (2026-11-20): files go to the phone through Phone Link (nfua-phonelink, its own
app; found through nfua_common.apps, the item is left out while it is not installed).

    nfua-phonelink --send FILE... [--to DEVICE_ID]     exit 1: no phone connected, or several
    nfua-phonelink --status --json                      {"devices": [{"id", "name", "paired",
                                                         "reachable", ...}], ...}

Folders are never sent (Phone Link sends files only)."""
import json
import os
import subprocess


def argv(*args):
    try:
        from nfua_common import apps
        return apps.run_args("nfua-phonelink", *args)
    except Exception:
        return None


def available():
    return bool(argv("--status"))


def phones(timeout=2.0):
    """[(id, name)] of the phones paired and connected right now ([] when unknown)."""
    a = argv("--status", "--json")
    if not a:
        return []
    try:
        r = subprocess.run(a, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        devs = json.loads(r.stdout).get("devices") or []
    except Exception:
        return []
    return [(d["id"], d.get("name") or d["id"]) for d in devs
            if isinstance(d, dict) and d.get("id") and d.get("paired") and d.get("reachable")]


def send(paths, to=None, timeout=60):
    """Hand the files to Phone Link.  Returns None, or the message to show (its stderr)."""
    files = [p for p in paths if os.path.isfile(p)]
    if not files:
        return "Only files can be sent to a phone."
    a = argv("--send", *files, *(["--to", to] if to else []))
    if not a:
        return "Phone Link is not installed."
    try:
        r = subprocess.run(a, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return "Phone Link did not answer."
    if r.returncode == 0:
        return None
    lines = [l for l in (r.stderr or r.stdout).strip().splitlines() if l.strip()]
    return lines[-1] if lines else "The files could not be sent."
