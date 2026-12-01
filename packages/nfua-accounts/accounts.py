"""Read side of User Accounts (no Qt): the accounts as AccountsService sees them, signed-in
sessions from logind, groups from the group database. Nothing here changes anything.

    bus = Bus()                       # the system bus (or the test's private one)
    st = read_state(bus)              # State: users, groups, sessions, me, autologin, notes
    st.user("alice").admin             # True

AccountsService: org.freedesktop.Accounts (ListCachedUsers, FindUserByName, properties).
logind: org.freedesktop.login1 (ListSessions + each session's Class / State), read-only.
Groups: grp/pwd (the same files `getent` reads)."""

import grp
import os
import pwd
import time

ACC = "org.freedesktop.Accounts"
ACC_PATH = "/org/freedesktop/Accounts"
USER_IFACE = "org.freedesktop.Accounts.User"
LOGIN1 = "org.freedesktop.login1"
STANDIN_NAME = "io.github.nfuaos.AccountsStandIn"      # owned only by the tests' stand-in AccountsService
REAL_SYSTEM_BUS = ("unix:path=/run/dbus/system_bus_socket", "unix:path=/var/run/dbus/system_bus_socket")
ADMIN_GROUPS = ("sudo", "admin")                   # polkit's admin identities (49-ubuntu-admin.rules)
UID_MIN, UID_MAX = 1000, 60000
STANDARD, ADMINISTRATOR = 0, 1
TYPE_NAMES = {STANDARD: "Standard user", ADMINISTRATOR: "Administrator"}
MODE_REGULAR, MODE_AT_LOGIN, MODE_NONE = 0, 1, 2

# Plain words for groups (lusrmgr's Description column).
GROUP_WORDS = {
    "sudo": "Administrators: members can run anything as root (sudo) and approve administrator prompts",
    "admin": "Administrators (old name): members approve administrator prompts",
    "users": "Users: ordinary accounts",
    "adm": "Can read the system logs",
    "lpadmin": "Printer administrators: can add and change printers",
    "sambashare": "Can share folders on the network (Samba usershares)",
    "plugdev": "Can use removable devices",
    "dialout": "Can use serial ports and modems",
    "cdrom": "Can use CD and DVD drives",
    "dip": "Can start dial-up connections",
    "audio": "Can use sound devices directly",
    "video": "Can use video devices directly",
    "render": "Can use the graphics card for computing",
    "input": "Can read keyboards and mice directly",
    "netdev": "Can change network devices",
    "bluetooth": "Can use Bluetooth",
    "scanner": "Can use scanners",
    "kvm": "Can run virtual machines (KVM)",
    "libvirt": "Can manage virtual machines (libvirt)",
    "docker": "Can control Docker (as powerful as root)",
    "lxd": "Can control LXD containers (as powerful as root)",
    "shadow": "Can read password hashes",
    "disk": "Can read and write whole disks directly",
    "root": "The root account's group",
    "systemd-journal": "Can read the whole system journal",
    "nopasswdlogin": "Can sign in without a password",
}
# Groups whose members gain root-equivalent or secret access: adding someone is a red warning.
POWERFUL_GROUPS = ("sudo", "admin", "adm", "shadow", "disk", "root", "docker", "lxd", "libvirt", "kvm")


class AccountsError(Exception):
    pass


def _gi():
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
    return Gio, GLib


def system_bus_address():
    return os.environ.get("DBUS_SYSTEM_BUS_ADDRESS") or REAL_SYSTEM_BUS[0]


def is_real_bus(address=None):
    a = address or system_bus_address()
    return a.split(",")[0] in REAL_SYSTEM_BUS


class Bus:
    """One system bus connection (thread-safe, as Gio connections are). `stand_in` is True only
    on a private bus where the tests' stand-in AccountsService owns its marker name."""

    def __init__(self, address=None):
        self.address = address or system_bus_address()
        self._conn = None
        self._stand_in = None

    @property
    def conn(self):
        if self._conn is None:
            Gio, _GLib = _gi()
            try:
                if os.environ.get("DBUS_SYSTEM_BUS_ADDRESS") or not is_real_bus(self.address):
                    self._conn = Gio.DBusConnection.new_for_address_sync(
                        self.address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                        Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
                else:
                    self._conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            except Exception as e:                                      # noqa: BLE001
                raise AccountsError("the system bus cannot be reached: %s" % _short(e))
        return self._conn

    @property
    def stand_in(self):
        if self._stand_in is None:
            self._stand_in = (not is_real_bus(self.address)) and self.has_owner(STANDIN_NAME)
        return self._stand_in

    def has_owner(self, name):
        _Gio, GLib = _gi()
        try:
            r = self.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                          GLib.Variant("(s)", (name,)), "(b)", timeout=3000)
            return bool(r[0])
        except AccountsError:
            return False

    def call(self, dest, path, iface, method, params=None, reply=None, interactive=False, timeout=10000):
        """Blocking call; returns the unpacked reply tuple. interactive=True lets polkit ask."""
        Gio, GLib = _gi()
        flags = Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION if interactive else Gio.DBusCallFlags.NONE
        try:
            r = self.conn.call_sync(dest, path, iface, method, params, GLib.VariantType(reply) if reply else None,
                                    flags, timeout, None)
        except Exception as e:                                          # noqa: BLE001
            raise AccountsError(dbus_error_text(e)) from e
        return r.unpack() if r is not None else ()

    def props(self, dest, path, iface):
        _Gio, GLib = _gi()
        return self.call(dest, path, "org.freedesktop.DBus.Properties", "GetAll", GLib.Variant("(s)", (iface,)),
                         "(a{sv})")[0]


def _short(e):
    return str(e).split(": ", 1)[-1].strip() if ": " in str(e) else str(e)


def dbus_error_text(e):
    """'NotAuthorized: …' / 'Dismissed: …' / 'Failed: …' from a GLib error."""
    s = str(e)
    name = ""
    try:
        Gio, _GLib = _gi()
        name = Gio.DBusError.get_remote_error(e) or ""
    except Exception:                                                   # noqa: BLE001
        pass
    msg = s.split("GDBus.Error:")[-1]
    if ":" in msg and not name:
        name = msg.split(":", 1)[0].strip()
    text = msg.split(":", 1)[1].strip() if ":" in msg else msg.strip()
    short = name.rsplit(".", 1)[-1] if name else ""
    low = s.lower()
    if short in ("PermissionDenied", "NotAuthorized", "AccessDenied") or "not authorized" in low:
        short = "NotAuthorized"
    if "dismissed" in low or "cancel" in low:
        short = "Dismissed"
    if "timeout" in low or "timed out" in low or short == "NoReply":
        short = "NoReply"
    if "serviceunknown" in low or "was not provided by any .service" in low:
        short = "ServiceUnknown"
    return "%s: %s" % (short or "Failed", text)


class User:
    """One account. `raw` = AccountsService's properties (when it knows the account)."""

    def __init__(self, raw=None, pw=None, path=None):
        raw = raw or {}
        self.raw = raw
        self.path = path
        self.name = raw.get("UserName") or (pw.pw_name if pw else "")
        self.uid = int(raw.get("Uid", pw.pw_uid if pw else -1))
        gecos = (pw.pw_gecos.split(",")[0] if pw else "")
        self.real_name = raw.get("RealName", gecos) or ""
        self.home = raw.get("HomeDirectory") or (pw.pw_dir if pw else "")
        self.shell = raw.get("Shell") or (pw.pw_shell if pw else "")
        self.account_type = int(raw.get("AccountType", STANDARD))
        self.icon = raw.get("IconFile", "") or ""
        self.locked = bool(raw.get("Locked", False))
        self.password_mode = int(raw.get("PasswordMode", MODE_REGULAR))
        self.hint_set = bool(raw.get("PasswordHint", ""))
        self.autologin = bool(raw.get("AutomaticLogin", False))
        self.system = bool(raw.get("SystemAccount", False)) if raw else not (UID_MIN <= self.uid <= UID_MAX)
        self.local = bool(raw.get("LocalAccount", True))
        self.login_time = int(raw.get("LoginTime", 0) or 0)
        self.groups = []                 # names, filled by read_state
        self.signed_in = False           # an open user session (logind)
        self.me = False                  # the account this process runs as
        self.known = bool(raw)           # AccountsService knows it

    @property
    def display(self):
        return self.real_name or self.name

    @property
    def admin(self):
        return self.account_type == ADMINISTRATOR or any(g in ADMIN_GROUPS for g in self.groups)

    @property
    def usable_admin(self):
        """Can approve an administrator prompt today: an admin that is not disabled."""
        return self.admin and not self.locked

    @property
    def password_text(self):
        if self.locked:
            return "Disabled"
        if self.password_mode == MODE_NONE:
            return "No password"
        if self.password_mode == MODE_AT_LOGIN:
            return "Password set at next sign-in"
        return "Password protected"

    def to_json(self):
        return {"name": self.name, "real_name": self.real_name, "display": self.display, "uid": self.uid,
                "type": "administrator" if self.admin else "standard", "account_type": self.account_type,
                "picture": self.icon, "locked": self.locked, "password_mode": self.password_mode,
                "password": self.password_text, "hint_set": self.hint_set, "autologin": self.autologin,
                "home": self.home, "shell": self.shell, "groups": list(self.groups), "signed_in": self.signed_in,
                "is_current_user": self.me, "system": self.system, "known_to_accountsservice": self.known}


class Group:
    def __init__(self, g, primary_of=()):
        self.name = g.gr_name
        self.gid = g.gr_gid
        self.members = sorted(set(g.gr_mem) | set(primary_of))
        self.listed_members = list(g.gr_mem)      # members named in /etc/group (gpasswd can remove these)
        self.primary_of = list(primary_of)
        self.description = GROUP_WORDS.get(g.gr_name, "")

    @property
    def builtin(self):
        return self.gid < UID_MIN

    @property
    def personal(self):
        """A user's private group (USERGROUPS_ENAB): same name as its one primary user."""
        return self.primary_of == [self.name] and not self.listed_members

    def to_json(self):
        return {"name": self.name, "gid": self.gid, "members": self.members, "description": self.description,
                "builtin": self.builtin, "personal": self.personal}


class State:
    def __init__(self):
        self.users = []           # human accounts (AccountsService's list + passwd uid range)
        self.system_users = []    # uid outside the range (lusrmgr View > system accounts), read-only
        self.groups = []
        self.me = None
        self.errors = []          # what could not be read (text)
        self.accounts_ok = False
        self.stand_in = False
        self.read_at = time.time()

    def user(self, name):
        for u in self.users + self.system_users:
            if u.name == name:
                return u
        return None

    def group(self, name):
        for g in self.groups:
            if g.name == name:
                return g
        return None

    def admins(self, usable=True):
        return [u for u in self.users if (u.usable_admin if usable else u.admin)]

    def to_json(self):
        return {"users": [u.to_json() for u in self.users], "me": self.me.name if self.me else None,
                "accountsservice": self.accounts_ok, "stand_in": self.stand_in, "errors": list(self.errors)}


def _list_paths(bus):
    paths = list(bus.call(ACC, ACC_PATH, ACC, "ListCachedUsers", None, "(ao)")[0])
    return paths


def find_user_path(bus, name):
    _Gio, GLib = _gi()
    return bus.call(ACC, ACC_PATH, ACC, "FindUserByName", GLib.Variant("(s)", (name,)), "(o)")[0]


def user_props(bus, path):
    return bus.props(ACC, path, USER_IFACE)


def signed_in_uids(bus, errors=None):
    """uids with an open user session (Class user, State online/active), from logind."""
    out = set()
    try:
        sessions = bus.call(LOGIN1, "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "ListSessions",
                            None, "(a(susso))")[0]
    except AccountsError as e:
        if errors is not None:
            errors.append("logind: %s" % e)
        return out
    for sid, uid, _name, _seat, path in sessions:
        try:
            p = bus.props(LOGIN1, path, "org.freedesktop.login1.Session")
        except AccountsError:
            out.add(int(uid))
            continue
        if p.get("Class", "user") in ("user", "user-early", "user-incomplete") and p.get("State") != "closing":
            out.add(int(uid))
    return out


def read_state(bus=None):
    """Everything the windows show. Never raises: what failed is in State.errors."""
    bus = bus or Bus()
    st = State()
    myuid = os.getuid()
    try:
        st.stand_in = bus.stand_in
    except AccountsError:
        st.stand_in = False
    by_name = {}
    try:
        for path in _list_paths(bus):
            try:
                raw = user_props(bus, path)
            except AccountsError as e:
                st.errors.append("AccountsService %s: %s" % (path, e))
                continue
            u = User(raw, path=path)
            by_name[u.name] = u
        st.accounts_ok = True
    except AccountsError as e:
        st.errors.append("AccountsService: %s" % e)
    pw_all = {p.pw_name: p for p in db_passwd(st)}
    for name, p in sorted(pw_all.items(), key=lambda kv: kv[1].pw_uid):
        if name in by_name:
            continue
        if UID_MIN <= p.pw_uid <= UID_MAX and st.accounts_ok:
            try:
                path = find_user_path(bus, name)
                u = User(user_props(bus, path), pw=p, path=path)
                by_name[u.name] = u
                continue
            except AccountsError:
                pass
        u = User(None, pw=p)
        if UID_MIN <= p.pw_uid <= UID_MAX:
            by_name[name] = u
        else:
            st.system_users.append(u)
    st.users = sorted((u for u in by_name.values() if not u.system or UID_MIN <= u.uid <= UID_MAX),
                      key=lambda u: (u.uid != myuid, u.display.lower()))
    st.system_users += [u for u in by_name.values() if u not in st.users]
    # groups
    groups = read_groups(st)
    st.groups = groups
    member_of = {}
    for g in groups:
        for m in g.members:
            member_of.setdefault(m, []).append(g.name)
    for u in st.users + st.system_users:
        u.groups = sorted(set(member_of.get(u.name, [])))
    # sessions
    uids = signed_in_uids(bus, st.errors)
    for u in st.users:
        u.signed_in = u.uid in uids
        u.me = u.uid == myuid
        if u.me:
            st.me = u
    if st.me is None:
        me = pwd.getpwuid(myuid)
        u = st.user(me.pw_name)
        if u is not None:
            u.me = True
            st.me = u
    return st


def _stand_in_file(st, var):
    import wire
    return wire.env(var) if st.stand_in else None


def db_passwd(st):
    """passwd entries: the real database, or the stand-in's file (tests: $NFUA_ACCOUNTS_PASSWD_FILE)."""
    path = _stand_in_file(st, "PASSWD_FILE")
    if not path:
        return pwd.getpwall()
    out = []
    try:
        with open(path) as f:
            for line in f:
                p = line.rstrip("\n").split(":")
                if len(p) >= 7:
                    out.append(pwd.struct_passwd((p[0], "x", int(p[2]), int(p[3]), p[4], p[5], p[6])))
    except (OSError, ValueError) as e:
        st.errors.append("passwd: %s" % e)
    return out


def db_group(st):
    """group entries: the real database, or the stand-in's file (tests: $NFUA_ACCOUNTS_GROUP_FILE)."""
    path = _stand_in_file(st, "GROUP_FILE")
    if not path:
        return grp.getgrall()
    out = []
    try:
        with open(path) as f:
            for line in f:
                p = line.rstrip("\n").split(":")
                if len(p) >= 4:
                    out.append(grp.struct_group((p[0], "x", int(p[2]), [m for m in p[3].split(",") if m])))
    except (OSError, ValueError) as e:
        st.errors.append("groups: %s" % e)
    return out


def read_groups(st):
    primary = {}
    for p in db_passwd(st):
        primary.setdefault(p.pw_gid, []).append(p.pw_name)
    return sorted((Group(g, primary.get(g.gr_gid, [])) for g in db_group(st)), key=lambda g: g.name)


def interesting_groups(groups, show_all=False):
    """lusrmgr's Groups folder: by default no personal groups and no daemon-only groups."""
    if show_all:
        return list(groups)
    out = []
    for g in groups:
        if g.personal:
            continue
        if g.builtin and g.name not in GROUP_WORDS:
            continue
        out.append(g)
    return out
