"""Local Users and Groups, read-only: the accounts and groups this computer knows (the password
and group databases through NSS, as `getent` reads them). Nothing is written; no root.

A test sets NFUA_COMPMGMT_USERS_FIXTURE to a JSON file {"passwd": [lines], "group": [lines],
"login_defs": {"UID_MIN": 1000, ...}} so no real account appears in a test."""

import grp
import json
import os
import pwd

import wire

NO_LOGIN = ("/usr/sbin/nologin", "/sbin/nologin", "/bin/false", "/usr/bin/false", "")

# Classic descriptions for the groups the OS creates (lusrmgr shows one per group)
GROUP_TEXT = {
    "root": "The superuser's group",
    "sudo": "Members can run programs as an administrator (sudo)",
    "admin": "Members can run programs as an administrator (older Ubuntu)",
    "adm": "Members can read the system logs",
    "lpadmin": "Members can manage printers",
    "sambashare": "Members can share folders on the network",
    "plugdev": "Members can use removable devices",
    "dialout": "Members can use serial ports and modems",
    "audio": "Direct access to sound devices",
    "video": "Direct access to video devices",
    "render": "Direct access to the GPU's render nodes",
    "input": "Direct access to input devices",
    "cdrom": "Direct access to optical drives",
    "disk": "Raw access to disks",
    "docker": "Members can use Docker",
    "users": "Ordinary users",
    "nogroup": "No group (unprivileged)",
    "systemd-journal": "Members can read every log of the journal",
    "netdev": "Members can manage network devices",
    "bluetooth": "Members can use Bluetooth",
    "kvm": "Members can run virtual machines (KVM)",
    "libvirt": "Members can manage virtual machines",
    "vboxusers": "Members can use VirtualBox USB devices",
    "shadow": "Can read the password hashes",
    "tty": "Terminals",
    "lp": "Printing",
    "mail": "Mail",
    "staff": "Can change /usr/local (historic)",
}

USER_TEXT = {
    "root": "Built-in account for administering the computer (the superuser)",
    "nobody": "Built-in account with no rights (used by services)",
}


def _fixture():
    path = wire.env("USERS_FIXTURE")
    if not path:
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def login_defs():
    fx = _fixture()
    if fx is not None:
        return dict({"UID_MIN": 1000, "UID_MAX": 60000}, **fx.get("login_defs", {}))
    out = {"UID_MIN": 1000, "UID_MAX": 60000}
    try:
        with open("/etc/login.defs", encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2 and parts[0] in out and parts[1].isdigit():
                    out[parts[0]] = int(parts[1])
    except OSError:
        pass
    return out


def _passwd():
    fx = _fixture()
    if fx is None:
        return [(p.pw_name, p.pw_uid, p.pw_gid, p.pw_gecos, p.pw_dir, p.pw_shell) for p in pwd.getpwall()]
    rows = []
    for line in fx.get("passwd", []):
        f = line.split(":")
        if len(f) >= 7:
            rows.append((f[0], int(f[2]), int(f[3]), f[4], f[5], f[6]))
    return rows


def _group():
    fx = _fixture()
    if fx is None:
        return [(g.gr_name, g.gr_gid, list(g.gr_mem)) for g in grp.getgrall()]
    rows = []
    for line in fx.get("group", []):
        f = line.split(":")
        if len(f) >= 4:
            rows.append((f[0], int(f[2]), [m for m in f[3].split(",") if m]))
    return rows


class Account:
    def __init__(self, name, uid, gid, gecos, home, shell):
        self.name = name
        self.uid = uid
        self.gid = gid
        g = (gecos or "").split(",")
        self.full = g[0] if g and g[0] != name else ""
        self.gecos = gecos or ""
        self.home = home
        self.shell = shell
        self.groups = []
        self.primary = ""
        self.kind = "user"
        self.admin = False

    @property
    def can_sign_in(self):
        return self.shell not in NO_LOGIN and not self.shell.endswith("/nologin")

    @property
    def description(self):
        if self.name in USER_TEXT:
            return USER_TEXT[self.name]
        if self.kind == "user":
            return "Administrator" if self.admin else "Standard user"
        what = self.full or self.name
        return "System account for %s" % what

    def as_json(self):
        return {"name": self.name, "full_name": self.full, "description": self.description, "uid": self.uid,
                "gid": self.gid, "primary_group": self.primary, "home": self.home, "shell": self.shell,
                "kind": self.kind, "administrator": self.admin, "can_sign_in": self.can_sign_in,
                "member_of": sorted(self.groups)}


class Group:
    def __init__(self, name, gid, members):
        self.name = name
        self.gid = gid
        self.members = list(members)       # explicit members
        self.primary_of = []               # accounts whose primary group this is

    @property
    def description(self):
        return GROUP_TEXT.get(self.name, "")

    def all_members(self):
        return sorted(set(self.members) | set(self.primary_of))

    def as_json(self):
        return {"name": self.name, "gid": self.gid, "description": self.description,
                "members": self.all_members()}


class Snapshot:
    def __init__(self):
        defs = login_defs()
        lo, hi = defs["UID_MIN"], defs["UID_MAX"]
        self.accounts = [Account(*r) for r in _passwd()]
        self.groups = [Group(*r) for r in _group()]
        by_gid = {}
        for g in self.groups:
            by_gid.setdefault(g.gid, g)
        names = {g.name: g for g in self.groups}
        for a in self.accounts:
            a.kind = "user" if lo <= a.uid <= hi else ("superuser" if a.uid == 0 else "system")
            pg = by_gid.get(a.gid)
            if pg is not None:
                a.primary = pg.name
                pg.primary_of.append(a.name)
        for g in self.groups:
            for m in g.all_members():
                for a in self.accounts:
                    if a.name == m:
                        a.groups.append(g.name)
        for a in self.accounts:
            a.groups = sorted(set(a.groups))
            a.admin = a.uid == 0 or any(n in a.groups for n in ("sudo", "admin", "wheel"))
        self.accounts.sort(key=lambda a: (a.kind != "user", a.name.lower()))
        self.groups.sort(key=lambda g: g.name.lower())
        self.names = names

    def account(self, name):
        for a in self.accounts:
            if a.name == name:
                return a
        return None

    def group(self, name):
        return self.names.get(name)

    def counts(self):
        return {"users": sum(1 for a in self.accounts if a.kind == "user"),
                "accounts": len(self.accounts), "groups": len(self.groups)}
