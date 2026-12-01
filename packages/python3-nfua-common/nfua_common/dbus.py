"""D-Bus and polkit names of NFUA OS (0.2.0): `io.github.nfuaos.<Name><version>`.

    from nfua_common import dbus
    dbus.bus_name("Firewall")          'io.github.nfuaos.Firewall1'
    dbus.object_path("Firewall")       '/io/github/nfuaos/Firewall1'
    dbus.interface("Firewall")         'io.github.nfuaos.Firewall1'
    dbus.interface("Firewall", "Rules")  'io.github.nfuaos.Firewall1.Rules'
    dbus.polkit_action("Firewall", "set-rule")   'io.github.nfuaos.firewall.set-rule'
    dbus.all_bus_names("Firewall")     [new name, old names while the move runs]

NAME is CamelCase letters and digits ("DevMgr", "SysProp"), as the existing helpers use it; the
version is the API generation (1 until an incompatible change). A service that must answer to
both names during the move owns every name of `all_bus_names` (the old prefixes come from the
alias package's table, kind "name", new "io.github.nfuaos"). Standard library only.
"""
import re

PREFIX = "io.github.nfuaos"
_NAME = re.compile(r"^[A-Z][A-Za-z0-9]*$")
_ELEMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ACTION = re.compile(r"^[a-z0-9][a-z0-9-]*(\.[a-z0-9][a-z0-9-]*)*$")


def _check(name, version):
    if not isinstance(name, str) or not _NAME.match(name):
        raise ValueError("dbus: name %r must be CamelCase letters and digits (e.g. Firewall)" % (name,))
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ValueError("dbus: version must be a whole number >= 1")


def bus_name(name, version=1, prefix=PREFIX):
    _check(name, version)
    full = "%s.%s%d" % (prefix, name, version)
    if not valid_bus_name(full):
        raise ValueError("dbus: %r is not a valid bus name" % full)
    return full


def interface(name, sub=None, version=1):
    base = bus_name(name, version)
    if sub is None:
        return base
    if not _ELEMENT.match(sub):
        raise ValueError("dbus: interface part %r is not valid" % (sub,))
    return base + "." + sub


def object_path(name, version=1, prefix=PREFIX):
    return "/" + bus_name(name, version, prefix).replace(".", "/")


def polkit_action(name, action):
    """`io.github.nfuaos.<name lower case>.<action>` (polkit ids are lower case by custom)."""
    _check(name, 1)
    if not isinstance(action, str) or not _ACTION.match(action):
        raise ValueError("dbus: polkit action %r must be lower case words with - and ." % (action,))
    return "%s.%s.%s" % (PREFIX, name.lower(), action)


def valid_bus_name(s):
    """A well-known bus name by the D-Bus rules (two or more elements, 255 bytes at most)."""
    if not isinstance(s, str) or len(s) > 255 or s.startswith(":"):
        return False
    parts = s.split(".")
    return len(parts) >= 2 and all(p and re.match(r"^[A-Za-z_-][A-Za-z0-9_-]*$", p) for p in parts)


def all_bus_names(name, version=1):
    """[the new bus name] + the same name under every old prefix (while the move runs)."""
    from nfua_common import legacy
    out = [bus_name(name, version)]
    for old_prefix in legacy.old("name", PREFIX):
        out.append(bus_name(name, version, old_prefix))
    return out


def all_object_paths(name, version=1):
    from nfua_common import legacy
    return [object_path(name, version)] + [object_path(name, version, p) for p in legacy.old("name", PREFIX)]
