"""Who may change the network (notes/full-control-rule.md applied to NetworkManager).

    gate()          None when this process may send a change, else the reason (shown greyed in the windows,
                    printed by the command line).
    test_bus()      True when the system bus of this process is a test's private one with the stand-in
                    NetworkManager (then every change goes there and nowhere else).
    in_harness()    True inside a test harness (nfua_noscreen / nfua_offscreen / nfua_hidden).
    real_bus_refused()  the reason the REAL system bus may not even be read here (inside a harness), or None.

The user is in full control: there are no hard blocks in this program, only warnings and the keep-or-revert
countdown. An automation session (any marker variable in this process or a parent) only reads.
"""
import os

from nfua_common import automation

AUTOMATION_GATE = ("Started from an %s: Network Settings only "
                   "shows the network here. To change something, open Network Settings from the Start menu, the taskbar "
                   "or the Run box." % automation.label())
HARNESS_GATE = "inside a test harness only the stand-in NetworkManager may be changed"
READONLY_GATE = "read-only mode ($NFUA_NETWORK_READONLY): nothing is changed"


def in_harness(env=None):
    e = os.environ if env is None else env
    if e.get("NFUA_HARNESS") or e.get("NFUA_HIDDEN_DISPLAY") or e.get("NFUA_COMMON_RESTART_TEST"):
        return True
    try:
        from nfua_common import legacy
        return bool(legacy.getenv("NFUA_HARNESS", None, e))
    except Exception:
        return False


def test_bus(env=None):
    """The test says so ($NFUA_NETWORK_TEST_BUS=1) AND the system bus address lies inside its own work
    folder ($W): both, so neither a stray variable nor a copied address can point a change at the real bus."""
    e = os.environ if env is None else env
    w = e.get("W", "")
    addr = e.get("DBUS_SYSTEM_BUS_ADDRESS", "")
    return bool(e.get("NFUA_NETWORK_TEST_BUS") == "1" and len(w) > 4 and ("path=" + w + "/") in addr)


def automation_session(env=None, parents=True):
    """True when this process (or an ancestor when checking the live process) runs in an automation session."""
    if env is not None:
        return automation.in_environ(env)
    if automation.in_environ():
        return True
    return bool(parents and automation.in_tree(os.getpid()) is not None)


def gate(env=None, parents=True):
    e = os.environ if env is None else env
    if test_bus(e):
        return None
    if e.get("NFUA_NETWORK_READONLY"):
        return READONLY_GATE
    if in_harness(e):
        return HARNESS_GATE
    if automation_session(env, parents):
        return AUTOMATION_GATE
    return None


def real_bus_refused(env=None):
    e = os.environ if env is None else env
    if in_harness(e) and not test_bus(e):
        return "inside a test harness the real NetworkManager is never asked (not even read)"
    return None
