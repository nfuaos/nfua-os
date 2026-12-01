"""Client of the stage 2 root helper io.github.nfuaos.Accounts1 (groups, Keep Files copy,
"must change password at next sign-in", descriptions). The helper is installed only by the
user's own `install.py --helper` run (or moved to its new names by `install.py --root-rename`);
until then `installed()` is False and the windows grey those controls with "needs the accounts
helper (install.py)".

Only the new name is called: the old one, a fallback for one release after the rename, is retired
(`install.py --retire-old-names`)."""

import json

import accounts as A

NAME = "io.github.nfuaos.Accounts1"
PATH = "/io/github/nfuaos/Accounts1"
IFACE = "io.github.nfuaos.Accounts1"


def _present(bus, name):
    if bus.has_owner(name):
        return True
    try:
        names = bus.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                         "ListActivatableNames", None, "(as)", timeout=3000)[0]
    except A.AccountsError:
        return False
    return name in names


def target(bus):
    """(name, path, interface) to call (a missing helper: the call fails with the bus's own words)."""
    return NAME, PATH, IFACE


def installed(bus):
    """True when the helper owns its name or the bus can start it."""
    return _present(bus, NAME)


def descriptions(bus):
    """{"users": {name: text}, "groups": {name: text}} from the helper's world-readable file, else empty."""
    try:
        r = bus.call(*target(bus), "GetDescriptions", None, "(s)", timeout=5000)[0]
        d = json.loads(r)
        return {"users": dict(d.get("users", {})), "groups": dict(d.get("groups", {}))}
    except (A.AccountsError, ValueError, AttributeError):
        return {"users": {}, "groups": {}}
