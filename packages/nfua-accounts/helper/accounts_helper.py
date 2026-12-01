#!/usr/bin/python3 -I
"""User Accounts helper (stage 2): the root D-Bus service for what AccountsService cannot do.

    io.github.nfuaos.Accounts1 at /io/github/nfuaos/Accounts1 on the system bus, bus-activated as
    root, exits after 60 s idle. Installed by the USER's `install.py --helper` (or moved from the
    old names by `install.py --root-rename`) as a root-owned copy in /usr/local/libexec/nfua-accounts/;
    root never runs code from the user's home.

    It owns only this name: the old one it also answered for one release after the rename is
    retired (`install.py --retire-old-names`).

Methods (typed values, never command text):
    GetDescriptions() -> s                        JSON {"users": {...}, "groups": {...}} (no prompt)
    CreateGroup(s name, s description)            groupadd                  .groups
    DeleteGroup(s name)                           groupdel                  .groups
    RenameGroup(s old, s new)                     groupmod -n               .groups
    SetMembers(s group, as add, as remove)        gpasswd -a / -d           .groups / .admin-groups
    SetDescription(s kind, s name, s text)        descriptions.json         .groups / .user-flags
    ExpirePassword(s user, b on)                  chage -d 0 / -d today     .user-flags
    KeepFiles(s user, s owner) -> s path          copy the home folder to the CALLER's Desktop  .keep-files

At most MAX_REQUESTS calls are worked at once (each may wait minutes for the password); one more is
answered Busy at once, so a flood of calls never starts a flood of root threads.

Every change: the caller (and its parents) must not carry an automation-session marker variable (a process that cannot be
read, or a parent chain deeper than 128, refuses: fail closed); polkit decides
(auth_admin_keep, privileged groups and Keep Files auth_admin); the arguments are checked; argv is built here and run
without a shell and with a fixed environment; the outcome goes to
/var/lib/nfua-accounts/changes.log. Hard blocks repeated here: no change to built-in groups
(gid < 1000) except membership, never the last usable administrator out of sudo/admin, never
expire the caller's own password or the automatic sign-in account's.

Standard library + gi only."""

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time

BUS_NAME = "io.github.nfuaos.Accounts1"
OBJ = "/io/github/nfuaos/Accounts1"
IFACE = "io.github.nfuaos.Accounts1"
ERR = "io.github.nfuaos.Accounts1.Error."
POLKIT = "io.github.nfuaos.accounts."
IDLE_SECONDS = 60
NAME_RE = re.compile(r"\A[a-z][a-z0-9_-]{0,31}\Z")
ADMIN_GROUPS = ("sudo", "admin")
PRIVILEGED_GROUPS = frozenset(("sudo", "admin", "adm", "shadow", "disk", "root", "docker", "lxd", "libvirt", "kvm"))
LOG_MAX_BYTES = 1024 * 1024
REFUSAL_LOG_INTERVAL = 1.0
VALUE_LOG_LIMIT = 40
UID_MIN, UID_MAX = 1000, 60000
MAX_REQUESTS = 16               # calls in work at once (each may wait minutes for the password)
BUSY_WORDS = "The accounts helper is busy with %d other requests: try again in a moment"
AUTOMATION_WORDS = ("Changes are refused for a program started from an automation session (pid %s). Start User Accounts "
                    "from the desktop to change accounts.")


def _agent_prefixes():
    """Load automation-session env prefixes from automation.txt (fail closed if absent)."""
    candidates = [
        os.path.join(os.path.dirname(os.path.realpath(__file__)), "automation.txt"),
        "/usr/lib/python3/dist-packages/nfua_common/data/automation.txt",
        "/usr/local/lib/python3/dist-packages/nfua_common/data/automation.txt",
        "/usr/share/nfua/automation.txt",
    ]
    if os.geteuid() != 0:
        env_lib = os.environ.get("NFUA_COMMON")
        if env_lib:
            candidates.insert(0, os.path.join(env_lib, "nfua_common", "data", "automation.txt"))
        apps_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
        for sub in ("nfua-common", "nfua-common-dev"):
            candidates.append(os.path.join(apps_dir, sub, "nfua_common", "data", "automation.txt"))
    for path in candidates:
        if not os.path.isfile(path):
            continue
        prefixes = []
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    body = line.split("#", 1)[0].strip()
                    word, _sep, rest = body.partition(" ")
                    if word == "prefix" and rest.strip():
                        prefixes.append(rest.strip().encode())
        except OSError:
            continue
        if prefixes:
            return tuple(prefixes)
    return ()
ACTIONS = {"CreateGroup": POLKIT + "groups", "DeleteGroup": POLKIT + "groups",
           "RenameGroup": POLKIT + "groups", "SetMembers": None,
           "SetDescription": None, "ExpirePassword": POLKIT + "user-flags",
           "KeepFiles": POLKIT + "keep-files", "GetDescriptions": None}


def polkit_action(method, args):
    """Choose the polkit action on the root side; privileged group changes never share the cached tier."""
    if method in ("SetMembers", "CreateGroup", "DeleteGroup"):
        group = args[0] if args else ""
        return POLKIT + ("admin-groups" if group in PRIVILEGED_GROUPS else "groups")
    if method == "RenameGroup":
        old = args[0] if len(args) > 0 else ""
        new = args[1] if len(args) > 1 else ""
        return POLKIT + ("admin-groups" if (old in PRIVILEGED_GROUPS or new in PRIVILEGED_GROUPS) else "groups")
    if method == "SetDescription":
        kind = args[0] if args else ""
        return POLKIT + ("groups" if kind == "group" else "user-flags")
    return ACTIONS[method]

XML = """<node>
 <interface name="%s">
  <method name="GetDescriptions"><arg type="s" direction="out"/></method>
  <method name="CreateGroup"><arg type="s" direction="in"/><arg type="s" direction="in"/></method>
  <method name="DeleteGroup"><arg type="s" direction="in"/></method>
  <method name="RenameGroup"><arg type="s" direction="in"/><arg type="s" direction="in"/></method>
  <method name="SetMembers"><arg type="s" direction="in"/><arg type="as" direction="in"/><arg type="as" direction="in"/></method>
  <method name="SetDescription"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/></method>
  <method name="ExpirePassword"><arg type="s" direction="in"/><arg type="b" direction="in"/></method>
  <method name="KeepFiles"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="out"/></method>
  <signal name="Changed"><arg type="s"/></signal>
  <property name="Version" type="s" access="read"/>
 </interface>
</node>"""
VERSION = "1"


def xml(iface):
    return XML % iface


class Invalid(Exception):
    pass


class Failed(Exception):
    pass


class Paths:
    """Where the helper reads and writes. The real ones; tests pass their own (never from the environment:
    dbus-daemon starts the helper with a clean environment anyway)."""

    def __init__(self, root=""):
        self.passwd = root + "/etc/passwd"
        self.group = root + "/etc/group"
        self.shadow = root + "/etc/shadow"
        self.lightdm = root + "/etc/lightdm"
        self.state_dir = root + "/var/lib/nfua-accounts"
        self.home_owner_check = True        # tests: their homes all belong to the test user
        self.after_open = None              # tests only: called once the Desktop is open (to swap it for a link)
        self.tools = {"groupadd": "/usr/sbin/groupadd", "groupdel": "/usr/sbin/groupdel",
                      "groupmod": "/usr/sbin/groupmod", "gpasswd": "/usr/bin/gpasswd", "chage": "/usr/bin/chage",
                      "cp": "/usr/bin/cp", "chown": "/usr/bin/chown"}

    @property
    def descriptions(self):
        return os.path.join(self.state_dir, "descriptions.json")

    @property
    def log_file(self):
        return os.path.join(self.state_dir, "changes.log")


# --------------------------------------------------------------------------- the account database
def _rows(path):
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.rstrip("\n")
                if line and not line.startswith("#"):
                    out.append(line.split(":"))
    except OSError:
        pass
    return out


class Db:
    def __init__(self, paths):
        self.users = {}     # name -> {"uid", "gid", "gecos", "home"}
        self.groups = {}    # name -> {"gid", "members"}
        self.locked = set()
        for r in _rows(paths.passwd):
            if len(r) >= 7:
                self.users[r[0]] = {"uid": int(r[2]), "gid": int(r[3]), "gecos": r[4], "home": r[5]}
        for r in _rows(paths.group):
            if len(r) >= 4:
                self.groups[r[0]] = {"gid": int(r[2]), "members": [m for m in r[3].split(",") if m]}
        for r in _rows(paths.shadow):
            if len(r) >= 2 and r[1].startswith("!"):
                self.locked.add(r[0])

    def primary_of(self, group):
        g = self.groups.get(group)
        return [n for n, u in self.users.items() if g and u["gid"] == g["gid"]]

    def name_of_uid(self, uid):
        for n, u in self.users.items():
            if u["uid"] == uid:
                return n
        return None

    def admins(self):
        out = set()
        for g in ADMIN_GROUPS:
            if g in self.groups:
                out |= set(self.groups[g]["members"]) | set(self.primary_of(g))
        return {n for n in out if n in self.users and n not in self.locked}


def autologin_user(paths):
    """LightDM's effective autologin-user: conf.d in name order, then lightdm.conf (read last, wins)."""
    import configparser
    import glob
    files = sorted(glob.glob(os.path.join(paths.lightdm, "lightdm.conf.d", "*.conf"))) + \
        [os.path.join(paths.lightdm, "lightdm.conf")]
    user = ""
    for f in files:
        cp = configparser.RawConfigParser(strict=False, interpolation=None)
        cp.optionxform = str
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                cp.read_file(fh)
        except (OSError, configparser.Error):
            continue
        for sec in ("Seat:*", "SeatDefaults"):
            if cp.has_section(sec) and cp.has_option(sec, "autologin-user"):
                user = cp.get(sec, "autologin-user").strip()
    return user


# --------------------------------------------------------------------------- the work
class Accounts:
    def __init__(self, paths=None):
        self.paths = paths or Paths()
        self.lock = threading.Lock()

    def run(self, tool, *args, pass_fds=()):
        argv = [self.paths.tools[tool]] + list(args)
        env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
        p = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL,
                           pass_fds=tuple(pass_fds))
        if p.returncode != 0:
            raise Failed("%s failed (%d): %s" % (tool, p.returncode, (p.stderr or p.stdout).strip()[:300]))
        return p.stdout

    def name(self, n, what="name"):
        if not isinstance(n, str) or not NAME_RE.fullmatch(n):
            raise Invalid("not a valid %s: %r" % (what, str(n)[:VALUE_LOG_LIMIT]))
        return n

    # descriptions
    def descriptions(self):
        try:
            with open(self.paths.descriptions, encoding="utf-8") as f:
                d = json.load(f)
            if not isinstance(d, dict):
                raise ValueError
        except (OSError, ValueError):
            d = {}
        return {"users": dict(d.get("users", {})), "groups": dict(d.get("groups", {}))}

    def set_description(self, kind, name, text):
        if kind not in ("user", "group"):
            raise Invalid("kind must be user or group")
        self.name(name)
        if not isinstance(text, str) or len(text) > 200 or any(ord(c) < 32 for c in text):
            raise Invalid("a description is one line of at most 200 characters")
        db = Db(self.paths)
        if (kind == "user" and name not in db.users) or (kind == "group" and name not in db.groups):
            raise Invalid("no %s called %s" % (kind, name))
        d = self.descriptions()
        table = d[kind + "s"]
        if text:
            table[name] = text
        else:
            table.pop(name, None)
        self._write_descriptions(d)

    def _write_descriptions(self, d):
        os.makedirs(self.paths.state_dir, mode=0o755, exist_ok=True)
        tmp = self.paths.descriptions + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=1, ensure_ascii=False)
        os.chmod(tmp, 0o644)
        os.replace(tmp, self.paths.descriptions)

    # groups
    def create_group(self, name, description):
        self.name(name, "group name")
        db = Db(self.paths)
        if name in db.groups or name in db.users:
            raise Invalid("the name %s is already used" % name)
        self.run("groupadd", "--", name)
        if description:
            self.set_description("group", name, description)

    def delete_group(self, name):
        self.name(name, "group name")
        db = Db(self.paths)
        g = db.groups.get(name)
        if g is None:
            raise Invalid("no group called %s" % name)
        if g["gid"] < UID_MIN or name in ADMIN_GROUPS:
            raise Invalid("Cannot perform this operation on built-in groups.")
        if db.primary_of(name):
            raise Invalid("%s is the primary group of %s" % (name, ", ".join(db.primary_of(name))))
        self.run("groupdel", "--", name)
        d = self.descriptions()
        if d["groups"].pop(name, None) is not None:
            self._write_descriptions(d)

    def rename_group(self, old, new):
        self.name(old, "group name")
        self.name(new, "new group name")
        db = Db(self.paths)
        g = db.groups.get(old)
        if g is None:
            raise Invalid("no group called %s" % old)
        if g["gid"] < UID_MIN or old in ADMIN_GROUPS:
            raise Invalid("Cannot perform this operation on built-in groups.")
        if old in db.users and db.users[old]["gid"] == g["gid"]:
            raise Invalid("%s is %s's personal group" % (old, old))
        if new in db.groups or new in db.users:
            raise Invalid("the name %s is already used" % new)
        self.run("groupmod", "-n", new, "--", old)

    def set_members(self, group, add, remove):
        self.name(group, "group name")
        db = Db(self.paths)
        g = db.groups.get(group)
        if g is None:
            raise Invalid("no group called %s" % group)
        add, remove = list(add), list(remove)
        if len(add) + len(remove) > 64:
            raise Invalid("too many members at once")
        for n in add + remove:
            self.name(n, "user name")
            if n not in db.users:
                raise Invalid("no user called %s" % n)
        if group in ADMIN_GROUPS and remove:
            left = db.admins() - set(remove)
            if not left:
                raise Invalid("%s is the last administrator of this PC" % ", ".join(remove))
        for n in remove:
            if n not in g["members"]:
                if n in db.primary_of(group):
                    raise Invalid("%s is %s's primary group" % (group, n))
                continue
            self.run("gpasswd", "-d", n, group)
        for n in add:
            if n not in g["members"]:
                self.run("gpasswd", "-a", n, group)

    # user flags
    def expire_password(self, user, on, caller):
        self.name(user, "user name")
        db = Db(self.paths)
        u = db.users.get(user)
        if u is None or not (UID_MIN <= u["uid"] <= UID_MAX):
            raise Invalid("no account called %s" % user)
        if on:
            if user == caller:
                raise Invalid("Not for your own account: an expired password stops automatic sign-in and a change "
                              "at the sign-in screen would change the keyring's password too.")
            if user == autologin_user(self.paths):
                raise Invalid("Not for %s: it signs in automatically, and an expired password stops that." % user)
            if user in db.admins() and len(db.admins()) <= 1:
                raise Invalid("%s is the only administrator of this PC" % user)
        self.run("chage", "-d", "0" if on else time.strftime("%Y-%m-%d"), "--", user)

    # keep files
    def keep_files(self, user, owner, caller):
        """Copy USER's home folder to the CALLER's Desktop as "<Name>'s files". Root never follows a path the
        caller or USER controls: the caller's home, its Desktop, the source home and the new folder are opened
        with O_NOFOLLOW and checked with fstat; mkdir / rename work relative to the Desktop's fd, cp gets only
        /proc/self/fd/N paths, the chown walks by fd without following links."""
        self.name(user, "user name")
        self.name(owner, "owner name")
        if owner != caller:
            raise Invalid("the files can only be kept on the desktop of the account asking")
        db = Db(self.paths)
        u, o = db.users.get(user), db.users.get(owner)
        if u is None or not (UID_MIN <= u["uid"] <= UID_MAX):
            raise Invalid("no account called %s" % user)
        if o is None or user == owner:
            raise Invalid("not a valid owner")
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        fds = []

        def opendir(path, what, dir_fd=None):
            try:
                fd = os.open(path, flags, dir_fd=dir_fd)
            except OSError as e:
                raise Invalid("%s is not a plain folder (%s)" % (what, os.strerror(e.errno)))
            fds.append(fd)
            return fd
        try:
            if os.path.realpath(u["home"]) in ("/", "/home") or not os.path.isabs(u["home"]):
                raise Invalid("%s's home folder %s can't be copied" % (user, u["home"]))
            sfd = opendir(u["home"], "%s's home folder %s" % (user, u["home"]))
            sst = os.fstat(sfd)
            if self.paths.home_owner_check and sst.st_uid != u["uid"]:
                raise Invalid("%s's home folder %s is not owned by %s" % (user, u["home"], user))
            hfd = opendir(o["home"], "%s's home folder %s" % (owner, o["home"]))
            hst = os.fstat(hfd)
            if hst.st_uid != o["uid"]:
                raise Invalid("%s's home folder is not owned by %s" % (owner, owner))
            try:
                dfd = opendir("Desktop", "%s's Desktop" % owner, dir_fd=hfd)
            except Invalid:
                try:
                    os.stat("Desktop", dir_fd=hfd, follow_symlinks=False)
                    raise                                   # it exists and is a link or a file: refuse
                except FileNotFoundError:
                    os.mkdir("Desktop", 0o755, dir_fd=hfd)
                    os.chown("Desktop", o["uid"], o["gid"], dir_fd=hfd, follow_symlinks=False)
                    dfd = opendir("Desktop", "%s's Desktop" % owner, dir_fd=hfd)
            dst = os.fstat(dfd)
            if dst.st_uid != o["uid"] or dst.st_dev != hst.st_dev:
                raise Invalid("%s's Desktop is not %s's own folder on the home disk" % (owner, owner))
            if self.paths.after_open:
                self.paths.after_open()
            display = (u["gecos"].split(",")[0] or user).replace("/", "_").strip() or user
            base = "%s's files" % display
            name, n = base, 2
            while _exists(name, dfd):
                name = "%s (%d)" % (base, n)
                n += 1
            files, size = _tree_size(sfd)
            st = os.fstatvfs(dfd)
            if st.f_bavail * st.f_frsize < size + 64 * 1024 * 1024:
                raise Failed("not enough free space on the Desktop's disk for %d MB" % (size // (1024 * 1024) + 1))
            stage = tempfile.mkdtemp(dir="/proc/self/fd/%d" % dfd, prefix=".nfua-keep-stage-")
            stage_name = os.path.basename(stage)
            stage_fd = None
            tfd = None
            try:
                stage_fd = opendir(stage_name, "the staging folder", dir_fd=dfd)
                stage_st = os.fstat(stage_fd)
                if stage_st.st_uid != os.geteuid() or stage_st.st_mode & 0o777 != 0o700:
                    raise Failed("the staging folder on the Desktop was replaced")
                os.mkdir("copy", 0o700, dir_fd=stage_fd)
                tfd = opendir("copy", "the new folder", dir_fd=stage_fd)
                tst = os.fstat(tfd)
                if tst.st_uid != os.geteuid() or tst.st_mode & 0o777 != 0o700:
                    raise Failed("the new folder on the Desktop was replaced")
                self.run("cp", "-a", "-x", "--no-preserve=ownership", "--", "/proc/self/fd/%d/." % sfd,
                         "/proc/self/fd/%d/." % tfd, pass_fds=(sfd, tfd))
                os.fchmod(tfd, 0o700)                           # cp -a gave it the source's mode: root's only again
                _strip_setuid_tree(tfd)                         # strip setuid/setgid before giving away ownership
                _chown_tree(tfd, o["uid"], o["gid"])            # the children only: the top stays root's 0700
                files2, size2 = _tree_size(tfd)
                if (files2, size2) != (files, size):
                    raise Failed("the copy differs from %s (%d files / %d bytes, copied %d / %d)"
                                 % (u["home"], files, size, files2, size2))
                os.fchown(tfd, o["uid"], o["gid"])  # LAST: the owner gets in only after root's walk and count (keep 0700)
                os.rename("copy", name, src_dir_fd=stage_fd, dst_dir_fd=dfd)
                if os.stat(name, dir_fd=dfd, follow_symlinks=False).st_ino != tst.st_ino:
                    raise Failed("the Desktop changed during the copy")
                os.rmdir(stage_name, dir_fd=dfd)
            except BaseException:
                try:                    # remove our half copy, only if the name still is our folder
                    if stage_fd is not None and _exists(stage_name, dfd) and \
                            os.stat(stage_name, dir_fd=dfd, follow_symlinks=False).st_ino == os.fstat(stage_fd).st_ino:
                        shutil.rmtree(stage_name, dir_fd=dfd)
                    elif stage_fd is None and _exists(stage_name, dfd):
                        shutil.rmtree(stage_name, dir_fd=dfd)
                except OSError:
                    pass
                raise
            return os.path.join(os.readlink("/proc/self/fd/%d" % dfd), name)
        finally:
            for fd in fds:
                try:
                    os.close(fd)
                except OSError:
                    pass


def _exists(name, dir_fd):
    try:
        os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        return True
    except FileNotFoundError:
        return False


def _tree_size(top_fd):
    """(entries, bytes of regular files) under a folder fd, never following links."""
    files = size = 0
    for _root, dirs, names, rfd in os.fwalk(".", dir_fd=top_fd, follow_symlinks=False):
        for n in names + dirs:
            try:
                st = os.stat(n, dir_fd=rfd, follow_symlinks=False)
            except OSError:
                continue
            files += 1
            if stat.S_ISREG(st.st_mode):
                size += st.st_size
    return files, size


def _strip_setuid_tree(top_fd):
    """Strip setuid and setgid bits from every non-symlink file/dir under top_fd."""
    for _root, dirs, names, rfd in os.fwalk(".", dir_fd=top_fd, follow_symlinks=False):
        for n in names + dirs:
            try:
                st = os.stat(n, dir_fd=rfd, follow_symlinks=False)
            except OSError:
                continue
            if not stat.S_ISLNK(st.st_mode) and (st.st_mode & 0o6000):
                os.chmod(n, stat.S_IMODE(st.st_mode) & ~0o6000, dir_fd=rfd)


def _chown_tree(top_fd, uid, gid):
    """Give everything UNDER the folder fd to uid:gid, never following links. Not the folder itself: the
    caller gives it away last (KeepFiles), so the owner cannot change the tree while root walks it."""
    for _root, dirs, names, rfd in os.fwalk(".", dir_fd=top_fd, follow_symlinks=False):
        for n in names + dirs:
            os.chown(n, uid, gid, dir_fd=rfd, follow_symlinks=False)


# --------------------------------------------------------------------------- caller checks
def automation_in_tree(pid, stop_pid=1, proc="/proc"):
    """The pid of the first process from `pid` up to (not including) `stop_pid` whose environment
    has an automation-session marker variable, or -1 when `pid` is invalid, prefixes cannot be
    loaded, a process cannot be read, a cycle or `ppid <= 0` is hit, or the chain is deeper than
    128 levels (fail closed), else None."""
    prefixes = _agent_prefixes()
    if not prefixes:
        return -1
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return -1
    seen = set()
    while pid > 1 and pid != stop_pid:
        if pid in seen or len(seen) >= 128:
            return -1
        seen.add(pid)
        try:
            with open("%s/%d/environ" % (proc, pid), "rb") as f:
                env = f.read()
            with open("%s/%d/stat" % (proc, pid), "rb") as f:
                stat = f.read()
        except OSError:
            return -1
        for item in env.split(b"\0"):
            if item.startswith(prefixes):
                return pid
        try:
            ppid = int(stat[stat.rindex(b")") + 2:].split()[1])
        except (ValueError, IndexError):
            return -1
        if ppid <= 0:
            return -1
        pid = ppid
    return None


class PolkitAuthority:
    def __init__(self, conn):
        self.conn = conn

    def check(self, sender, action):
        from gi.repository import Gio, GLib
        subject = ("system-bus-name", {"name": GLib.Variant("s", sender)})
        try:
            r = self.conn.call_sync("org.freedesktop.PolicyKit1", "/org/freedesktop/PolicyKit1/Authority",
                                    "org.freedesktop.PolicyKit1.Authority", "CheckAuthorization",
                                    GLib.Variant("((sa{sv})sa{ss}us)", (subject, action, {}, 1, "")),
                                    GLib.VariantType("((bba{ss}))"), Gio.DBusCallFlags.NONE, 600000, None)
        except GLib.Error as e:
            return "no", "polkit: %s" % e.message
        ok, _challenge, details = r.unpack()[0]
        if ok:
            return "yes", ""
        if details.get("polkit.dismissed"):
            return "dismissed", "the request was dismissed"
        return "no", "not authorized"


class _NoLock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


_NULL_LOCK = _NoLock()


def _short_arg(val, limit=VALUE_LOG_LIMIT):
    if isinstance(val, (list, tuple)):
        return [_short_arg(v, limit) for v in val[:16]]
    return str(val)[:limit]


# --------------------------------------------------------------------------- D-Bus
class Service:
    def __init__(self, conn, accounts, authority, stop_pid=1, idle=IDLE_SECONDS, on_idle=None, gate=True):
        from gi.repository import Gio
        self.conn = conn
        self.acc = accounts
        self.authority = authority
        self.stop_pid = stop_pid
        self.gate = gate
        self.idle = idle
        self.on_idle = on_idle
        self.busy = 0
        self.last = time.monotonic()
        self.slots = threading.BoundedSemaphore(MAX_REQUESTS)
        self._log_lock = threading.Lock()
        self._last_refusal_log = 0.0
        self._suppressed_refusals = 0
        info = Gio.DBusNodeInfo.new_for_xml(xml(IFACE))
        self.reg = conn.register_object(OBJ, info.interfaces[0], self._call, self._prop, None)

    def _prop(self, conn, sender, path, iface, name):
        from gi.repository import GLib
        return GLib.Variant("s", VERSION)

    def _caller(self, sender):
        from gi.repository import GLib
        r = self.conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                "GetConnectionUnixProcessID", GLib.Variant("(s)", (sender,)),
                                GLib.VariantType("(u)"), 0, 5000, None)
        pid = r.unpack()[0]
        r = self.conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                "GetConnectionUnixUser", GLib.Variant("(s)", (sender,)),
                                GLib.VariantType("(u)"), 0, 5000, None)
        return pid, r.unpack()[0]

    def log(self, uid, pid, method, args, result):
        safe_method = str(method)[:VALUE_LOG_LIMIT]
        safe_args = json.dumps(_short_arg(args), default=str, ensure_ascii=False)[:400]
        safe_result = str(result).replace("\r", "\\r").replace("\n", "\\n")[:240]
        line = "%s uid=%s pid=%s %s %s -> %s\n" % (
            time.strftime("%Y-%m-%dT%H:%M:%S"), uid, pid, safe_method, safe_args, safe_result)
        lock = getattr(self, "_log_lock", None)
        with lock if lock is not None else _NULL_LOCK:
            try:
                os.makedirs(self.acc.paths.state_dir, mode=0o755, exist_ok=True)
                log_file = self.acc.paths.log_file
                try:
                    if os.path.getsize(log_file) >= LOG_MAX_BYTES:
                        os.replace(log_file, log_file + ".1")
                except OSError:
                    pass
                with open(log_file, "a", encoding="utf-8") as f:
                    f.write(line)
            except OSError:
                pass

    def _log_refusal(self, uid, pid, method, reason):
        """Rate-limited stderr (journal) log for pre-auth refusals; never writes to changes.log."""
        now = time.monotonic()
        lock = getattr(self, "_log_lock", None)
        with lock if lock is not None else _NULL_LOCK:
            last = getattr(self, "_last_refusal_log", 0.0)
            if now - last < REFUSAL_LOG_INTERVAL:
                self._suppressed_refusals = getattr(self, "_suppressed_refusals", 0) + 1
                return
            suppressed = getattr(self, "_suppressed_refusals", 0)
            self._last_refusal_log = now
            self._suppressed_refusals = 0
        extra = " (+%d suppressed)" % suppressed if suppressed else ""
        safe_method = str(method)[:VALUE_LOG_LIMIT]
        safe_reason = str(reason).replace("\r", "\\r").replace("\n", "\\n")[:120]
        print("nfua-accounts-helper: refused uid=%s pid=%s %s: %s%s" % (uid, pid, safe_method, safe_reason, extra),
              file=sys.stderr, flush=True)

    def _call(self, conn, sender, path, iface, method, params, invocation):
        if not self.slots.acquire(blocking=False):           # at most MAX_REQUESTS worker threads, never a flood
            invocation.return_dbus_error(ERR + "Busy", BUSY_WORDS % MAX_REQUESTS)
            return
        self.busy += 1
        self.last = time.monotonic()
        try:
            threading.Thread(target=self._slot, args=(sender, method, params.unpack(), invocation), daemon=True,
                             name="call-" + method).start()
        except Exception as e:                               # no thread: the slot back, the caller answered
            self.slots.release()
            self.busy -= 1
            invocation.return_dbus_error(ERR + "Failed", "could not start the request: %s" % e)

    def _slot(self, sender, method, args, invocation):
        try:
            self._work(sender, method, args, invocation)
        finally:
            self.slots.release()

    def _finish(self, invocation, value=None, error=None):
        from gi.repository import GLib

        def done():
            if error:
                invocation.return_dbus_error(ERR + error[0], error[1])
            else:
                invocation.return_value(value)
            self.busy -= 1
            self.last = time.monotonic()
            return False
        GLib.idle_add(done)

    def _work(self, sender, method, args, invocation):
        from gi.repository import GLib
        uid = pid = "?"
        authorized = False
        try:
            if method not in ACTIONS:
                raise Invalid("unknown method %s" % str(method)[:VALUE_LOG_LIMIT])
            if method == "GetDescriptions":
                return self._finish(invocation, GLib.Variant("(s)", (json.dumps(self.acc.descriptions(),
                                                                                ensure_ascii=False),)))
            pid, uid = self._caller(sender)
            if self.gate:
                who = automation_in_tree(pid, self.stop_pid)
                if who is not None:
                    self._log_refusal(uid, pid, method, "automation session pid %s" % who)
                    return self._finish(invocation, error=("AutomationSession", AUTOMATION_WORDS % who))
            action = polkit_action(method, args)
            verdict, why = self.authority.check(sender, action)
            if verdict != "yes":
                self._log_refusal(uid, pid, method, verdict)
                return self._finish(invocation, error=("Dismissed" if verdict == "dismissed" else "NotAuthorized",
                                                       why or "not authorized"))
            authorized = True
            caller = Db(self.acc.paths).name_of_uid(uid)
            with self.acc.lock:
                value = self._do(method, args, caller)
            self.log(uid, pid, method, args, "done")
            self.conn.emit_signal(None, OBJ, IFACE, "Changed", GLib.Variant("(s)", (method,)))
            return self._finish(invocation, value=value)
        except Invalid as e:
            if authorized:
                self.log(uid, pid, method, args, "invalid: %s" % e)
            else:
                self._log_refusal(uid, pid, method, "invalid: %s" % e)
            return self._finish(invocation, error=("Invalid", str(e)))
        except Failed as e:
            if authorized:
                self.log(uid, pid, method, args, "failed: %s" % e)
            else:
                self._log_refusal(uid, pid, method, "failed: %s" % e)
            return self._finish(invocation, error=("Failed", str(e)))
        except Exception as e:                         # never leave a caller hanging
            if authorized:
                self.log(uid, pid, method, args, "error: %r" % e)
            else:
                self._log_refusal(uid, pid, method, "error: %s" % type(e).__name__)
            return self._finish(invocation, error=("Failed", "%s: %s" % (type(e).__name__, e)))

    def _do(self, method, a, caller):
        from gi.repository import GLib
        acc = self.acc
        if method == "CreateGroup":
            acc.create_group(a[0], a[1])
        elif method == "DeleteGroup":
            acc.delete_group(a[0])
        elif method == "RenameGroup":
            acc.rename_group(a[0], a[1])
        elif method == "SetMembers":
            acc.set_members(a[0], a[1], a[2])
        elif method == "SetDescription":
            acc.set_description(a[0], a[1], a[2])
        elif method == "ExpirePassword":
            acc.expire_password(a[0], a[1], caller)
        elif method == "KeepFiles":
            return GLib.Variant("(s)", (acc.keep_files(a[0], a[1], caller),))
        return None

    def idle_check(self):
        if self.busy == 0 and time.monotonic() - self.last > self.idle:
            if self.on_idle:
                self.on_idle()
            return False
        return True


def main():
    if os.geteuid() != 0:
        print("nfua-accounts-helper: runs as root, started by the system bus", file=sys.stderr)
        return 2
    os.umask(0o022)
    from gi.repository import Gio, GLib
    loop = GLib.MainLoop()
    conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    svc = Service(conn, Accounts(), PolkitAuthority(conn), on_idle=loop.quit)
    Gio.bus_own_name_on_connection(conn, BUS_NAME, Gio.BusNameOwnerFlags.NONE, None, lambda *_: loop.quit())
    GLib.timeout_add_seconds(10, svc.idle_check)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
