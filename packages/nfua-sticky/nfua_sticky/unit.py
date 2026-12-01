"""The resident copy runs as ONE fixed user unit with a plain description (coordinator brief
`fixed-unit-names`, 2026-11-20): `nfua-sticky-tray`, "Sticky Notes (tray)".

`nfua-sticky --restore` (the sign-in autostart) does not keep running itself: it starts the
unit through the library's restart helper and ends. The copy inside the unit (started by us,
or by `nfua-shell --restart sticky`) knows it is there from the marker variable we pass or from
its own cgroup, and runs the notes itself. Tests: the harness puts nfua_common.restart in its
test mode (the call is recorded, the copy starts detached), never the real unit.
"""
import os

UNIT = "nfua-sticky-tray"
DESCRIPTION = "Sticky Notes (tray)"
MARKER = "NFUA_STICKY_UNIT"     # set in the unit's environment: "run the notes here"


def in_unit_cgroup(text):
    """True when /proc/self/cgroup text puts us in our unit (or its `-<digits>` fallback name)."""
    for line in text.splitlines():
        last = line.rsplit("/", 1)[-1]
        if not last.endswith(".service"):
            continue
        name = last[:-len(".service")]
        if name == UNIT or (name.startswith(UNIT + "-") and name[len(UNIT) + 1:].isdigit()):
            return True
    return False


def inside(env=None, cgroup="/proc/self/cgroup"):
    """True when this process is the unit's own copy."""
    if (env if env is not None else os.environ).get(MARKER):
        return True
    try:
        with open(cgroup, encoding="utf-8", errors="replace") as f:
            return in_unit_cgroup(f.read())
    except OSError:
        return False


def start(argv):
    """Start `argv` as the fixed unit with the session's environment. (ok, detail)."""
    from nfua_common import restart
    env, _donor = restart.session_env()
    if env is None:
        return False, "no desktop session found to take the environment from"
    env = dict(env)
    env[MARKER] = UNIT
    return restart.start_unit(argv, UNIT, env, description=DESCRIPTION)
