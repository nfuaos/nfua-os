#!/usr/bin/env python3
"""Stand-in system services on a test's PRIVATE bus (never the real system bus):

  org.freedesktop.Accounts        AccountsService 23.13.9's manager and user objects, the methods
                                  User Accounts uses, with a JSON user database in the sandbox
  org.freedesktop.login1          ListSessions + Session Class/State (signed-in accounts)
  io.github.nfuaos.AccountsStandIn  the marker name: User Accounts allows changes only where it exists
  org.freedesktop.PolicyKit1      a stand-in polkit authority for the helper (tests/helper_main.py runs the
                                  REAL helper code next to this when the sandbox asks for it)

A stand-in polkit decides every call that AccountsService would authorize: the file SB/polkit
holds "allow" (default), "deny" or "cancel". auth_admin_keep is remembered for 300 s, as polkit
does; a call without the interactive flag gets NotAuthorized when it would need a prompt.

Every call is appended to SB/calls.log: method, account, arguments (a hash only as its method),
the polkit action and the outcome. The database mirrors itself to SB/passwd and SB/group
($NFUA_ACCOUNTS_PASSWD_FILE / _GROUP_FILE) and autologin to SB/lightdm/lightdm.conf.

    fake_system.py SANDBOX BUS-ADDRESS      (runs until killed by its pid)
"""
import configparser
import json
import os
import shutil
import sys
import time

import warnings
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import fakedb  # noqa: E402
import gi
gi.require_version("Gio", "2.0")
warnings.filterwarnings("ignore", category=DeprecationWarning)
from gi.repository import Gio, GLib  # noqa: E402

SB = sys.argv[1]
ADDR = sys.argv[2]
DB = os.path.join(SB, "db.json")
ME_UID = os.getuid()

ACC_XML = """<node>
 <interface name="org.freedesktop.Accounts">
  <method name="ListCachedUsers"><arg name="users" type="ao" direction="out"/></method>
  <method name="FindUserById"><arg name="id" type="x" direction="in"/><arg name="user" type="o" direction="out"/></method>
  <method name="FindUserByName"><arg name="name" type="s" direction="in"/><arg name="user" type="o" direction="out"/></method>
  <method name="CreateUser"><arg name="name" type="s" direction="in"/><arg name="fullname" type="s" direction="in"/>
   <arg name="accountType" type="i" direction="in"/><arg name="user" type="o" direction="out"/></method>
  <method name="DeleteUser"><arg name="id" type="x" direction="in"/><arg name="removeFiles" type="b" direction="in"/></method>
  <signal name="UserAdded"><arg name="user" type="o"/></signal>
  <signal name="UserDeleted"><arg name="user" type="o"/></signal>
  <property name="DaemonVersion" type="s" access="read"/>
  <property name="HasMultipleUsers" type="b" access="read"/>
 </interface>
 <interface name="org.freedesktop.Accounts.User">
  <method name="SetUserName"><arg type="s" direction="in"/></method>
  <method name="SetRealName"><arg type="s" direction="in"/></method>
  <method name="SetIconFile"><arg type="s" direction="in"/></method>
  <method name="SetLocked"><arg type="b" direction="in"/></method>
  <method name="SetAccountType"><arg type="i" direction="in"/></method>
  <method name="SetPasswordMode"><arg type="i" direction="in"/></method>
  <method name="SetPassword"><arg type="s" direction="in"/><arg type="s" direction="in"/></method>
  <method name="SetPasswordHint"><arg type="s" direction="in"/></method>
  <method name="SetAutomaticLogin"><arg type="b" direction="in"/></method>
  <method name="GetPasswordExpirationPolicy"><arg type="x" direction="out"/><arg type="x" direction="out"/>
   <arg type="x" direction="out"/><arg type="x" direction="out"/><arg type="x" direction="out"/><arg type="x" direction="out"/></method>
  <method name="SetPasswordExpirationPolicy"><arg type="x" direction="in"/><arg type="x" direction="in"/>
   <arg type="x" direction="in"/><arg type="x" direction="in"/></method>
  <signal name="Changed"/>
  <property name="Uid" type="t" access="read"/>
  <property name="UserName" type="s" access="read"/>
  <property name="RealName" type="s" access="read"/>
  <property name="AccountType" type="i" access="read"/>
  <property name="HomeDirectory" type="s" access="read"/>
  <property name="Shell" type="s" access="read"/>
  <property name="IconFile" type="s" access="read"/>
  <property name="Locked" type="b" access="read"/>
  <property name="PasswordMode" type="i" access="read"/>
  <property name="PasswordHint" type="s" access="read"/>
  <property name="AutomaticLogin" type="b" access="read"/>
  <property name="SystemAccount" type="b" access="read"/>
  <property name="LocalAccount" type="b" access="read"/>
  <property name="LoginTime" type="x" access="read"/>
 </interface>
</node>"""

LOGIN_XML = """<node>
 <interface name="org.freedesktop.login1.Manager">
  <method name="ListSessions"><arg type="a(susso)" direction="out"/></method>
 </interface>
 <interface name="org.freedesktop.login1.Session">
  <property name="Class" type="s" access="read"/>
  <property name="State" type="s" access="read"/>
 </interface>
</node>"""

KEEP = {}          # action -> time of the last allowed prompt (auth_admin_keep)
OWN_FREE = {"SetRealName", "SetIconFile", "SetPasswordHint", "GetPasswordExpirationPolicy"}
CONN = None
REGISTERED = {}    # uid -> registration id


def load():
    with open(DB) as f:
        return json.load(f)


def save(db):
    fakedb.save(SB, db)


def log(text):
    with open(os.path.join(SB, "calls.log"), "a") as f:
        f.write(text + "\n")


def polkit_answer():
    try:
        with open(os.path.join(SB, "polkit")) as f:
            return f.read().strip() or "allow"
    except OSError:
        return "allow"


def authorize(inv, action, keep):
    """None when allowed, else the error already returned."""
    now = time.time()
    forget = os.path.join(SB, "forget")
    if os.path.exists(forget):          # the test asks polkit to forget its kept grants
        KEEP.clear()
        os.remove(forget)
    if keep and now - KEEP.get(action, 0) < 300:
        return None
    interactive = bool(inv.get_message().get_flags() & Gio.DBusMessageFlags.ALLOW_INTERACTIVE_AUTHORIZATION)
    if not interactive:
        inv.return_dbus_error("org.freedesktop.Accounts.Error.PermissionDenied", "Not authorized")
        return "no-interaction"
    ans = polkit_answer()
    if ans == "allow":
        if keep:
            KEEP[action] = now
        return None
    inv.return_dbus_error("org.freedesktop.Accounts.Error.PermissionDenied", "Not authorized")
    return ans


def lightdm_conf():
    return os.path.join(os.environ["NFUA_ACCOUNTS_LIGHTDM_DIR"], "lightdm.conf")


def auto_user():
    cp = configparser.RawConfigParser(strict=False, interpolation=None)
    cp.optionxform = str
    cp.read(lightdm_conf())
    return cp.get("Seat:*", "autologin-user", fallback="") if cp.has_section("Seat:*") else ""


def write_auto(name):
    """Like accounts-daemon: [Seat:*] autologin-user=<name or empty> in lightdm.conf only."""
    try:
        with open(lightdm_conf()) as f:
            lines = f.read().splitlines()
    except OSError:
        lines = []
    out, seat, done = [], False, False
    for ln in lines:
        s = ln.strip()
        if s.startswith("["):
            if seat and not done:
                out.append("autologin-user=%s" % name)
                done = True
            seat = s == "[Seat:*]"
        if seat and s.startswith("autologin-user="):
            if not done:
                out.append("autologin-user=%s" % name)
                done = True
            continue
        out.append(ln)
    if not done:
        if not any(x.strip() == "[Seat:*]" for x in out):
            out.append("[Seat:*]")
        out.append("autologin-user=%s" % name)
    with open(lightdm_conf(), "w") as f:
        f.write("\n".join(out) + "\n")


def upath(uid):
    return "/org/freedesktop/Accounts/User%d" % uid


def by_uid(db, uid):
    for n, u in db["users"].items():
        if u["uid"] == uid:
            return n, u
    return None, None


def props(name, u):
    return {"Uid": GLib.Variant("t", u["uid"]), "UserName": GLib.Variant("s", name),
            "RealName": GLib.Variant("s", u["real_name"]), "AccountType": GLib.Variant("i", u["type"]),
            "HomeDirectory": GLib.Variant("s", u["home"]), "Shell": GLib.Variant("s", u["shell"]),
            "IconFile": GLib.Variant("s", u.get("icon", "")), "Locked": GLib.Variant("b", u["locked"]),
            "PasswordMode": GLib.Variant("i", u["mode"]), "PasswordHint": GLib.Variant("s", u.get("hint", "")),
            "AutomaticLogin": GLib.Variant("b", auto_user() == name),
            "SystemAccount": GLib.Variant("b", u["uid"] < 1000), "LocalAccount": GLib.Variant("b", True),
            "LoginTime": GLib.Variant("x", u.get("login_time", 0))}


def changed(uid):
    CONN.emit_signal(None, upath(uid), "org.freedesktop.Accounts.User", "Changed", None)


def set_admin(db, name, on):
    for g in ("sudo",):
        mem = db["groups"].setdefault(g, {"gid": 27, "members": []})["members"]
        if on and name not in mem:
            mem.append(name)
        if not on and name in mem:
            mem.remove(name)
    if not on and "admin" in db["groups"] and name in db["groups"]["admin"]["members"]:
        db["groups"]["admin"]["members"].remove(name)
    db["users"][name]["type"] = 1 if on else 0


def register_user(uid):
    if uid not in REGISTERED:
        node = Gio.DBusNodeInfo.new_for_xml(ACC_XML)
        REGISTERED[uid] = CONN.register_object(upath(uid), node.interfaces[1], user_call, user_prop, None)


def mgr_call(conn, sender, path, iface, method, params, inv):
    args = params.unpack()
    db = load()
    if method == "ListCachedUsers":
        for u in db["users"].values():
            register_user(u["uid"])
        inv.return_value(GLib.Variant("(ao)", ([upath(u["uid"]) for u in db["users"].values() if u["uid"] >= 1000],)))
        return
    if method == "FindUserByName":
        u = db["users"].get(args[0])
        if not u:
            inv.return_dbus_error("org.freedesktop.Accounts.Error.Failed", "no such user")
            return
        register_user(u["uid"])
        inv.return_value(GLib.Variant("(o)", (upath(u["uid"]),)))
        return
    if method == "FindUserById":
        n, u = by_uid(db, args[0])
        if not u:
            inv.return_dbus_error("org.freedesktop.Accounts.Error.Failed", "no such user")
            return
        register_user(u["uid"])
        inv.return_value(GLib.Variant("(o)", (upath(u["uid"]),)))
        return
    if method == "CreateUser":
        name, full, typ = args
        why = authorize(inv, "user-administration", True)
        log("CreateUser %s %r type=%d action=user-administration result=%s" % (name, full, typ, why or "ok"))
        if why:
            return
        if name in db["users"] or name in db["groups"]:
            inv.return_dbus_error("org.freedesktop.Accounts.Error.UserExists", "A user with name '%s' already exists" % name)
            return
        used = {u["uid"] for u in db["users"].values()} | {g["gid"] for g in db["groups"].values()}
        uid = 1000
        while uid in used:
            uid += 1
        home = os.path.join(SB, "home", name)
        os.makedirs(home, exist_ok=True)
        with open(os.path.join(home, "notes.txt"), "w") as f:
            f.write("files of %s\n" % name)
        db["groups"][name] = {"gid": uid, "members": []}
        db["users"][name] = {"uid": uid, "gid": uid, "real_name": full, "home": home, "shell": "/bin/bash",
                             "type": 0, "icon": "", "locked": True, "mode": 0, "hint": "", "hash": "!",
                             "min": 0, "max": 99999, "warn": 7, "inactive": -1, "expires": -1,
                             "last_change": 20000}
        if typ == 1:
            set_admin(db, name, True)
        save(db)
        register_user(uid)
        conn.emit_signal(None, "/org/freedesktop/Accounts", "org.freedesktop.Accounts", "UserAdded",
                         GLib.Variant("(o)", (upath(uid),)))
        inv.return_value(GLib.Variant("(o)", (upath(uid),)))
        return
    if method == "DeleteUser":
        uid, remove = args
        why = authorize(inv, "user-administration", True)
        n, u = by_uid(db, uid)
        log("DeleteUser %s remove=%s action=user-administration result=%s" % (n, remove, why or "ok"))
        if why:
            return
        if uid == 0:
            inv.return_dbus_error("org.freedesktop.Accounts.Error.Failed", "Refuse to delete root user")
            return
        if not u:
            inv.return_dbus_error("org.freedesktop.Accounts.Error.UserDoesNotExist", "No user with uid %d found" % uid)
            return
        if remove and os.path.isdir(u["home"]) and u["home"].startswith(SB):
            shutil.rmtree(u["home"])
        del db["users"][n]
        for g in list(db["groups"]):
            if n in db["groups"][g]["members"]:
                db["groups"][g]["members"].remove(n)
            if g == n and db["groups"][g]["gid"] == u["gid"] and not db["groups"][g]["members"]:
                del db["groups"][g]
        save(db)
        if uid in REGISTERED:
            conn.unregister_object(REGISTERED.pop(uid))
        conn.emit_signal(None, "/org/freedesktop/Accounts", "org.freedesktop.Accounts", "UserDeleted",
                         GLib.Variant("(o)", (upath(uid),)))
        inv.return_value(None)
        return
    inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)


def mgr_prop(conn, sender, path, iface, name):
    if name == "DaemonVersion":
        return GLib.Variant("s", "23.13.9 (stand-in)")
    return GLib.Variant("b", len(load()["users"]) > 1)


def caller_uid(conn, sender):
    try:
        r = conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                           "GetConnectionUnixUser", GLib.Variant("(s)", (sender,)), GLib.VariantType("(u)"),
                           Gio.DBusCallFlags.NONE, 2000, None)
        return r.unpack()[0]
    except Exception:                                               # noqa: BLE001
        return -1


def user_call(conn, sender, path, iface, method, params, inv):
    db = load()
    uid = int(path.rsplit("User", 1)[1])
    name, u = by_uid(db, uid)
    if not u:
        inv.return_dbus_error("org.freedesktop.Accounts.Error.UserDoesNotExist", "gone")
        return
    args = params.unpack() if params is not None else ()
    own = caller_uid(conn, sender) == uid
    if method == "SetPassword" and own:
        action, keep = "change-own-password", False
    elif method == "SetAutomaticLogin":
        action, keep = "set-login-option", True
    elif own and method in OWN_FREE:
        action, keep = "change-own-user-data", None
    else:
        action, keep = "user-administration", True
    if keep is None:
        why = None
    else:
        why = authorize(inv, action, keep)
    shown = args
    if method == "SetPassword":
        shown = ("yescrypt hash" if args[0].startswith("$y$") else "OTHER hash %r" % args[0][:3],
                 "hint set" if args[1] else "no hint")
    elif method == "SetPasswordHint":
        shown = ("hint set" if args[0] else "no hint",)
    log("%s %s %s action=%s result=%s" % (method, name, shown, action, why or "ok"))
    if why:
        return
    if method == "GetPasswordExpirationPolicy":
        inv.return_value(GLib.Variant("(xxxxxx)", (u["expires"], u["last_change"], u["min"], u["max"], u["warn"],
                                                   u["inactive"])))
        return
    if method == "SetRealName":
        u["real_name"] = args[0]
    elif method == "SetUserName":
        new = args[0]
        if new in db["users"]:
            inv.return_dbus_error("org.freedesktop.Accounts.Error.Failed", "usermod: user '%s' already exists" % new)
            return
        db["users"][new] = db["users"].pop(name)
        for g in db["groups"].values():
            g["members"] = [new if m == name else m for m in g["members"]]
        if auto_user() == name:
            write_auto(new)
    elif method == "SetIconFile":
        if args[0]:
            d = os.path.join(SB, "icons")
            os.makedirs(d, exist_ok=True)
            dst = os.path.join(d, name)
            shutil.copyfile(args[0], dst)
            u["icon"] = dst
        else:
            u["icon"] = ""
    elif method == "SetLocked":
        u["locked"] = bool(args[0])
    elif method == "SetAccountType":
        set_admin(db, name, args[0] == 1)
    elif method == "SetPasswordMode":
        m = args[0]
        u["mode"] = m
        if m in (1, 2):
            u["hash"] = ""
            u["locked"] = False
        if m == 1:
            u["last_change"] = 0
    elif method == "SetPassword":
        u["hash"], u["hint"] = args
        u["mode"] = 0
        u["locked"] = False
        u["last_change"] = 20000
    elif method == "SetPasswordHint":
        u["hint"] = args[0]
    elif method == "SetAutomaticLogin":
        if args[0]:
            write_auto(name)
        elif auto_user() == name:
            write_auto("")
    elif method == "SetPasswordExpirationPolicy":
        u["min"], u["max"], u["warn"], u["inactive"] = args
    else:
        inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)
        return
    save(db)
    changed(uid)
    inv.return_value(None)


def user_prop(conn, sender, path, iface, pname):
    db = load()
    uid = int(path.rsplit("User", 1)[1])
    name, u = by_uid(db, uid)
    if not u:
        return None
    return props(name, u)[pname]


def login_call(conn, sender, path, iface, method, params, inv):
    db = load()
    out = []
    for i, uid in enumerate(db.get("sessions", [])):
        n, _u = by_uid(db, uid)
        out.append(("c%d" % (i + 1), uid, n or "?", "seat0", "/org/freedesktop/login1/session/c%d" % (i + 1)))
    inv.return_value(GLib.Variant("(a(susso))", (out,)))


def session_prop(conn, sender, path, iface, pname):
    return GLib.Variant("s", "user" if pname == "Class" else "active")


# ------------------------------------------------------------------ polkit
POLKIT_XML = """<node>
 <interface name="org.freedesktop.PolicyKit1.Authority">
  <method name="CheckAuthorization">
   <arg type="(sa{sv})" direction="in"/><arg type="s" direction="in"/><arg type="a{ss}" direction="in"/>
   <arg type="u" direction="in"/><arg type="s" direction="in"/><arg type="(bba{ss})" direction="out"/>
  </method>
 </interface>
</node>"""
PK_KEEP = {}


def polkit_call(conn, sender, path, iface, method, params, inv):
    """The stand-in polkit authority for the helper: SB/polkit decides; *.keep-files and *.admin-groups are asked every time."""
    subject, action, details, flags, cancel = params.unpack()
    now = time.time()
    forget = os.path.join(SB, "forget-pk")
    if os.path.exists(forget):
        PK_KEEP.clear()
        os.remove(forget)
    keep = not action.endswith(("keep-files", "admin-groups"))
    if keep and now - PK_KEEP.get(action, 0) < 300:
        ans = "kept"
    else:
        ans = polkit_answer() if flags & 1 else "no-interaction"
        if ans == "allow" and keep:
            PK_KEEP[action] = now
    log("polkit %s -> %s" % (action, ans))
    ok = ans in ("allow", "kept")
    d = {"polkit.dismissed": "true"} if ans == "cancel" else {}
    inv.return_value(GLib.Variant("((bba{ss}))", ((ok, False, d),)))


def main():
    global CONN
    CONN = Gio.DBusConnection.new_for_address_sync(
        ADDR, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    acc = Gio.DBusNodeInfo.new_for_xml(ACC_XML)
    CONN.register_object("/org/freedesktop/Accounts", acc.interfaces[0], mgr_call, mgr_prop, None)
    db = load()
    save(db)
    for u in db["users"].values():
        register_user(u["uid"])
    lg = Gio.DBusNodeInfo.new_for_xml(LOGIN_XML)
    CONN.register_object("/org/freedesktop/login1", lg.interfaces[0], login_call, None, None)
    for i in range(1, 9):
        CONN.register_object("/org/freedesktop/login1/session/c%d" % i, lg.interfaces[1], None, session_prop, None)
    pk = Gio.DBusNodeInfo.new_for_xml(POLKIT_XML)
    CONN.register_object("/org/freedesktop/PolicyKit1/Authority", pk.interfaces[0], polkit_call, None, None)
    names = ["org.freedesktop.Accounts", "org.freedesktop.login1", "io.github.nfuaos.AccountsStandIn",
             "org.freedesktop.PolicyKit1"]
    for n in names:
        CONN.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                       GLib.Variant("(su)", (n, 4)), GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, 5000, None)
    print("ready", flush=True)
    GLib.MainLoop().run()


if __name__ == "__main__":
    main()
