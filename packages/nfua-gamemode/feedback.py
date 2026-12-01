"""On-screen feedback when Game Mode turns on or off (option "Show what Game Mode did",
default on): the OSD's text panel (`nfua-osd text`, found through nfua_common.apps; shows over
full-screen games), else a short transient notification. Never fails, never waits long."""

import subprocess

import core

_PROBE = {}


def osd_command():
    """The OSD command when it has the text panel (probed once), else None."""
    if "cmd" not in _PROBE:
        cmd = None
        try:
            c = core.shell_apps.command("nfua-osd")
            if c:
                r = subprocess.run([c, "text", "--help"], capture_output=True, timeout=3)
                cmd = c if r.returncode == 0 else None
        except Exception:                       # noqa: BLE001
            cmd = None
        _PROBE["cmd"] = cmd
    return _PROBE["cmd"]


def summary(r):
    """The second line for a result of core.on() / off()."""
    if r.get("on"):
        parts = []
        if r.get("apps"):
            parts.append("%d app%s frozen" % (len(r["apps"]), "" if len(r["apps"]) == 1 else "s"))
        if r.get("lowered"):
            parts.append("%d lowered" % len(r["lowered"]))
        st = core.read_state()
        if st.get("split"):
            parts.append("game on CPUs %s" % core.topo.span(st.get("game_cpus") or []))
        return " · ".join(parts) or "nothing to free up"
    return r.get("reason") or "everything runs normally again"


def show(r, settings=None):
    """Feedback for a result of on() / off(); returns how it was shown ("osd", "notification",
    "" for nothing)."""
    settings = settings if settings is not None else core.read_settings()
    if not settings.get("osd", True) or r.get("dry_run") or not r.get("ok"):
        return ""
    title = "Game Mode on" if r.get("on") else "Game Mode off"
    sub = summary(r)
    cmd = osd_command()
    if cmd:
        try:
            p = subprocess.run([cmd, "text", title, "--sub", sub, "--icon", core.APP],
                               capture_output=True, timeout=3)
            if p.returncode == 0:
                return "osd"
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        subprocess.run(["notify-send", "--app-name=Game Mode", "--icon=" + core.APP, "--expire-time=2500",
                        "--hint=int:transient:1", title, sub], capture_output=True, timeout=5)
        return "notification"
    except (OSError, subprocess.TimeoutExpired):
        return ""
