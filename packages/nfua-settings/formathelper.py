"""Region > "Add a format…": the client of the formats helper (planned root step, 2026-11-20).

The helper is a system D-Bus service io.github.nfuaos.Locale1 (bus-activated as root, polkit action
io.github.nfuaos.locale.add, auth_admin_keep) with AddLocale(s name): it generates one locale glibc lists in
/usr/share/i18n/SUPPORTED. It is installed by `install.py --helper` (a root step: a Desktop launcher for the user).

    why_not()          None, or one plain line why Add cannot run now (an automation session; the helper not installed)
    add(name, done)    ask the helper (polkit may ask for the password); done(error text or None) on the main loop
"""
import os

import sysdbus

BUS_NAME = "io.github.nfuaos.Locale1"
OBJ = "/io/github/nfuaos/Locale1"
IFACE = "io.github.nfuaos.Locale1"
SERVICE_FILE = "/usr/share/dbus-1/system-services/io.github.nfuaos.Locale1.service"


def installed():
    """Is the helper there? (its bus activation file; a test's private bus may name its own stand-in)"""
    if os.environ.get("NFUA_SETTINGS_LOCALE_HELPER"):
        return os.environ["NFUA_SETTINGS_LOCALE_HELPER"] == "1"
    return os.path.isfile(os.environ.get("NFUA_SETTINGS_ROOT", "") + SERVICE_FILE)


def why_not():
    import wire  # noqa: F401
    from nfua_common import automation
    if automation.in_environ():
        return "Formats are added only from Settings opened on the desktop."
    if not installed():
        return "Adding a format needs the formats helper (one install step for Settings)."
    gate = sysdbus.gate()
    if gate:
        return gate[:1].upper() + gate[1:] + "."
    return None


def add(name, done):
    why = why_not()
    if why:
        done(why)
        return
    sysdbus.call_async(BUS_NAME, OBJ, IFACE, "AddLocale", "(s)", (name,),
                       lambda err, _res: done(err), timeout=600000)
