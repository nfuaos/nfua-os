"""Accounts > Sign-in options: automatic sign-in (no Qt).

    effective()        what LightDM will do at its next start: [Seat:*] autologin-user / -session from
                       lightdm.conf.d/*.conf (in name order) then lightdm.conf (read last, it wins), and which file says so
    blockers()         conf.d files that set autologin-user: AccountsService only reads and writes lightdm.conf, so
                       while one of these holds the line it cannot turn automatic sign-in off (the migration notice)
    migration_command()   the one command the user runs once to comment those lines out (never run here)
    accounts_auto()    AccountsService's own view: org.freedesktop.Accounts.User.AutomaticLogin of this user
    set_auto(on, done) SetAutomaticLogin(on) on the system bus, asynchronously, with interactive authorization:
                       polkit asks for the password (org.freedesktop.accounts.set-login-option = auth_admin_keep).
                       Only from the user's click; no root code of ours.

The LightDM folder is /etc/lightdm, or $NFUA_SETTINGS_LIGHTDM_DIR (tests: a throwaway copy). In a test run
($NFUA_SETTINGS_CALLS set) the system bus must be the test's private one ($DBUS_SYSTEM_BUS_ADDRESS pointing into
the sandbox), else nothing is asked.
"""
import configparser
import glob
import os
import pwd
import shlex

ACCOUNTS = ("org.freedesktop.Accounts", "/org/freedesktop/Accounts", "org.freedesktop.Accounts")
USER_IFACE = "org.freedesktop.Accounts.User"
SEATS = ("Seat:*", "SeatDefaults")


class SigninError(Exception):
    pass


def lightdm_dir():
    return os.environ.get("NFUA_SETTINGS_LIGHTDM_DIR") or "/etc/lightdm"


def me():
    return pwd.getpwuid(os.getuid()).pw_name


def _read(path):
    """[(key, value)] of the seat sections of one file, in order (later lines win)."""
    cp = configparser.RawConfigParser(strict=False, interpolation=None, comment_prefixes=("#", ";"))
    cp.optionxform = str
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            cp.read_file(f)
    except (OSError, configparser.Error):
        return []
    out = []
    for sec in SEATS:
        if cp.has_section(sec):
            out += [(k, v.strip()) for k, v in cp.items(sec)]
    return out


def files():
    d = lightdm_dir()
    return sorted(glob.glob(os.path.join(d, "lightdm.conf.d", "*.conf"))) + [os.path.join(d, "lightdm.conf")]


def effective():
    """{"user": str|"", "session": str|"", "from": path|None}: LightDM's view at its next start."""
    res = {"user": "", "session": "", "from": None}
    for path in files():
        for k, v in _read(path):
            if k == "autologin-user":
                res["user"], res["from"] = v, path
            elif k == "autologin-session":
                res["session"] = v
    return res


def blockers():
    """conf.d files that set a non-empty autologin-user."""
    return [p for p in files()[:-1] if any(k == "autologin-user" and v for k, v in _read(p))]


def migration_command():
    paths = blockers()
    if not paths:
        return ""
    return "sudo sed -i 's/^autologin-/#autologin-/' " + " ".join(shlex.quote(p) for p in paths)


def _bus():
    if os.environ.get("NFUA_SETTINGS_CALLS"):
        addr = os.environ.get("DBUS_SYSTEM_BUS_ADDRESS", "")
        w = os.environ.get("W", "")
        if not w or w not in addr:
            raise SigninError("a test run asks only its own private system bus")
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio
    try:
        addr = os.environ.get("DBUS_SYSTEM_BUS_ADDRESS")
        if addr:
            return Gio, Gio.DBusConnection.new_for_address_sync(
                addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                None, None)
        return Gio, Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    except Exception as e:                                              # noqa: BLE001
        raise SigninError("the system bus cannot be reached: %s" % e)


def _user_path(Gio, bus):
    from gi.repository import GLib
    try:
        r = bus.call_sync(ACCOUNTS[0], ACCOUNTS[1], ACCOUNTS[2], "FindUserByName", GLib.Variant("(s)", (me(),)),
                          GLib.VariantType("(o)"), Gio.DBusCallFlags.NONE, 5000, None)
        return r.unpack()[0]
    except Exception as e:                                              # noqa: BLE001
        raise SigninError("AccountsService does not answer (%s)" % str(e).split(":")[-1].strip())


def accounts_auto():
    """AutomaticLogin as AccountsService sees it (bool); SigninError when it cannot be asked."""
    from gi.repository import GLib
    Gio, bus = _bus()
    path = _user_path(Gio, bus)
    try:
        r = bus.call_sync(ACCOUNTS[0], path, "org.freedesktop.DBus.Properties", "Get",
                          GLib.Variant("(ss)", (USER_IFACE, "AutomaticLogin")), GLib.VariantType("(v)"),
                          Gio.DBusCallFlags.NONE, 5000, None)
        return bool(r.unpack()[0])
    except Exception as e:                                              # noqa: BLE001
        raise SigninError("AccountsService does not answer (%s)" % str(e).split(":")[-1].strip())


def set_auto(on, done):
    """SetAutomaticLogin(on), async (polkit may ask for the password). done(error text or None) on the main loop."""
    from gi.repository import GLib
    import netedit                                    # the same gate as every change path (full-control rule)
    why = netedit.gate()
    if why:
        done(why.replace("the network settings", "the sign-in options"))
        return
    try:
        Gio, bus = _bus()
        path = _user_path(Gio, bus)
    except SigninError as e:
        done(str(e))
        return

    def finished(conn, res):
        try:
            conn.call_finish(res)
        except Exception as e:                                          # noqa: BLE001
            msg = str(e)
            if "NotAuthorized" in msg or "not authorized" in msg.lower() or "dismissed" in msg.lower():
                done("Not changed: the password was not given (polkit).")
            else:
                done("Not changed: %s" % msg.split(":")[-1].strip())
            return
        done(None)
    bus.call(ACCOUNTS[0], path, USER_IFACE, "SetAutomaticLogin", GLib.Variant("(b)", (bool(on),)), None,
             Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION, 120000, None, finished)
