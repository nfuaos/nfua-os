"""More Options > System Restore: "Clean up..." deletes every restore point but the newest one.

Everything goes through Restore points' own command line (`nfua-restore`): its `--status --json` and
`--list --json` to read, its `--delete ID... --yes` to delete (its root helper asks for the password with its
own polkit prompt). Disk Cleanup never touches /var/lib/nfua-restore itself.

    st = restore.state()      # {"installed", "enabled", "points", "newest", "delete", "pinned", "used_bytes",
                              #  "available", "reason"}
    ok, text = restore.delete_all_but_newest(st["delete"])
"""

import json
import os
import shutil
import subprocess

COMMAND = "nfua-restore"
TIMEOUT = 20                  # reading
DELETE_TIMEOUT = 3 * 3600     # deleting large points (and the password prompt) can take a while


def command():
    """The program's path, or None. $NFUA_CLEANUP_RESTORE names another one (tests: a stand-in)."""
    return shutil.which(os.environ.get("NFUA_CLEANUP_RESTORE") or COMMAND)


def _json(cmd, *args):
    p = subprocess.run([cmd] + list(args), capture_output=True, text=True, timeout=TIMEOUT)
    if p.returncode != 0:
        raise RuntimeError(_why(p.stderr) or "%s %s failed (%d)" % (COMMAND, " ".join(args), p.returncode))
    return json.loads(p.stdout)


def _why(stderr):
    lines = [x.strip() for x in (stderr or "").splitlines() if x.strip()]
    if not lines:
        return ""
    last = lines[-1]
    return last[len(COMMAND) + 2:] if last.startswith(COMMAND + ": ") else last


def state():
    st = {"installed": False, "enabled": False, "points": [], "newest": None, "delete": [], "pinned": [],
          "used_bytes": None, "available": False, "reason": ""}
    cmd = command()
    if not cmd:
        st["reason"] = "Restore points is not installed."
        return st
    st["installed"] = True
    try:
        s = _json(cmd, "--status", "--json")
        lst = _json(cmd, "--list", "--json")
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as e:
        st["reason"] = "Restore points did not answer: %s" % e
        return st
    st["enabled"] = bool(s.get("enabled", s.get("protection")))
    st["used_bytes"] = s.get("used_bytes")
    pts = [p for p in (lst.get("points") or []) if isinstance(p, dict) and p.get("id")]
    st["points"] = pts
    if pts:
        st["newest"] = pts[0]
        st["delete"] = [p["id"] for p in pts[1:]]
        st["pinned"] = [p for p in pts[1:] if p.get("pinned")]
    if not st["enabled"]:
        st["reason"] = "System protection is turned off."
    elif not st["delete"]:
        st["reason"] = "There is no older restore point to delete."
    else:
        st["available"] = True
    return st


def delete_all_but_newest(ids):
    """Delete `ids` through `nfua-restore --delete ... --yes`; (ok, text for the user). The helper asks for the
    password; refusals (no permission, prompt closed, protection off, automation session) come back as its words."""
    cmd = command()
    if not cmd:
        return False, "Restore points is not installed."
    if not ids:
        return True, "There was no older restore point to delete."
    try:
        p = subprocess.run([cmd, "--delete"] + list(ids) + ["--yes"], capture_output=True, text=True,
                           timeout=DELETE_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, "Restore points did not finish: %s" % e
    res = _last_json(p.stdout)
    if p.returncode != 0 or res is None:
        why = _why(p.stderr) or "Restore points stopped (%d)." % p.returncode
        if res and res.get("missing"):
            why = "%d restore point(s) were already gone." % len(res["missing"])
        return False, why
    n = len(res.get("deleted") or [])
    return True, "%d older restore point%s deleted." % (n, "" if n == 1 else "s")


def _last_json(out):
    """The result printed last (progress lines may come before it)."""
    lines = (out or "").splitlines()
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].startswith("{"):
            try:
                return json.loads("\n".join(lines[i:]))
            except ValueError:
                continue
    return None
