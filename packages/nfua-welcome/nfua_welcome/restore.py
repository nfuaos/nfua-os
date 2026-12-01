"""Initial restore point helper for Welcome's completion card (`nfua-restore`).

Welcome never creates a restore point automatically: when `nfua-restore` is installed and has
`0` restore points (`nfua-restore --status --json`), Welcome offers a button on the final summary
card so the user can opt in to create the first initial restore point. All actions pass
`safety.require()` and `safety.check_program()` so automation sessions stay read-only and tests
use stand-ins only.
"""
import json

from . import safety

RESTORE_APP = "nfua-restore"


def command():
    """Path of Restore points (`nfua-restore`), or None when not installed."""
    from nfua_common import apps
    return apps.command(RESTORE_APP)


def now():
    """Read Restore points status:
    {"available": bool, "points": int | None, "enabled": bool, "helper_installed": bool, "offer": bool, "error"?}."""
    cmd = command()
    d = {"available": False, "points": None, "enabled": False, "helper_installed": False, "offer": False}
    if not cmd:
        d["error"] = "Restore points is not installed."
        return d
    rc, out, err = safety.run([cmd, "--status", "--json"], read_only=True, timeout=15)
    try:
        if rc != 0:
            raise ValueError(err.strip() or "exit %d" % rc)
        j = json.loads(out)
        points = j.get("points")
        if not isinstance(points, int) or isinstance(points, bool):
            points = None
        enabled = bool(j["enabled"] if "enabled" in j else j.get("protection"))
        helper = j.get("helper")
        helper_installed = bool(helper.get("installed", True)) if isinstance(helper, dict) else True
        d.update(available=True, points=points, enabled=enabled, helper_installed=helper_installed,
                 offer=(points == 0 and helper_installed))
    except (ValueError, AttributeError) as e:
        d["error"] = "Restore points gave no status: %s" % str(e)[:200]
    return d


def _last_json(text):
    for line in reversed((text or "").splitlines()):
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                return json.loads(s)
            except ValueError:
                pass
    return None


def create(reason="Initial setup"):
    """Enable protection if off and create an initial manual restore point (gated)."""
    safety.require()
    cmd = command()
    if not cmd:
        return {"ok": False, "error": "Restore points is not installed."}
    safety.check_program(cmd)
    st = now()
    if not st.get("available"):
        return {"ok": False, "error": st.get("error") or "Restore points did not answer."}
    if not st.get("helper_installed"):
        return {"ok": False, "error": "System protection helper is not installed yet."}
    if not st.get("enabled"):
        rc, out, err = safety.run([cmd, "--configure", "enabled=true"], read_only=False, timeout=120)
        if rc != 0:
            return {"ok": False, "error": (err or out).strip() or "Could not enable system protection."}
    rc, out, err = safety.run([cmd, "--create", "--type", "manual", "--reason", str(reason), "--json"],
                              read_only=False, timeout=600)
    j = _last_json(out)
    if rc == 0 and (j is None or j.get("ok") is True):
        return {"ok": True, "id": (j or {}).get("id"), "description": (j or {}).get("description") or reason}
    msg = (j or {}).get("message") if isinstance(j, dict) else None
    return {"ok": False, "error": msg or (err or out).strip() or "Could not create restore point."}
