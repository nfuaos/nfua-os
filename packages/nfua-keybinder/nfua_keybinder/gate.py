"""The write gate: an automation session only reads (shell rule). Every writer asks here first.

Outside an automation session the user may write (full control with warnings). Inside one
a write is refused unless EVERY target is a stand-in, as in the tests: a
private session bus (not the real /run/user/<uid>/bus, not the harness's dead-end address), a
hidden X server (:100 and up) for keyboard map writes, and a config folder outside the real
home's ~/.config. So a test may write its stand-ins, an automation session never the real desktop."""
import os
import pwd

from nfua_common import automation


def agent_vars(environ=None):
    return automation.keys(environ)


def _real_home():
    return pwd.getpwuid(os.getuid()).pw_dir


def stand_in_problems(environ=None, needs_display=False):
    """[why a target is real] for this environment ([] = every target is a stand-in)."""
    env = os.environ if environ is None else environ
    out = []
    bus = env.get("DBUS_SESSION_BUS_ADDRESS", "")
    real_bus = "/run/user/%d/bus" % os.getuid()
    if not bus or real_bus in bus or "nonexistent" in bus:
        out.append("the session bus is the real one (or none)")
    cfg = os.path.realpath(env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME") or _real_home(), ".config"))
    if cfg == os.path.realpath(os.path.join(_real_home(), ".config")):
        out.append("the config folder is the real one")
    if needs_display:
        disp = env.get("DISPLAY", "")
        num = disp.split(":")[-1].split(".")[0] if ":" in disp else ""
        if not num.isdigit() or int(num) < 100:
            out.append("the X display %r is not a hidden test screen" % disp)
    return out


def writes_allowed(environ=None, needs_display=False):
    """(allowed, why)."""
    found = agent_vars(environ)
    if not found:
        return True, ""
    bad = stand_in_problems(environ, needs_display)
    if bad:
        return False, ("started from an automation session (%s): Key Binder only reads here (%s); "
                       "the user makes changes in the window" % (", ".join(found[:3]), "; ".join(bad)))
    return True, ""
