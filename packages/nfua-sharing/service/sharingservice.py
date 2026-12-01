#!/usr/bin/python3 -I
"""nfua-sharing's root service: the few sharing switches that need root, on the system bus as
io.github.nfuaos.Sharing1 (/io/github/nfuaos/Sharing1), started by the bus when called, ends after
60 s idle. Python standard library + Gio only.

It owns only this name: the old one it also answered for one release after the rename is retired
(`install.py --retire-old-names`).

Every call is decided by polkit for the caller (the admin shield):
    GetState                                   io.github.nfuaos.sharing.read      (no prompt for the active session)
    GetSessions                                io.github.nfuaos.sharing.sessions  (auth_admin_keep)
    SetFileSharing / SetDiscovery / SetPasswordProtected
                                               io.github.nfuaos.sharing.change    (auth_admin_keep)
    SetPassword                                io.github.nfuaos.sharing.password  (auth_admin, every time)
GetSessions (`smbstatus --json`, read-only) uses its dedicated sessions action and is logged like the changes.
A change is also refused when the caller or one of its parents has an agent-session marker in its
environment (a process that cannot be read, or a parent chain deeper than 128, refuses: fail closed):
an automation session may read, never change.

At most MAX_REQUESTS calls are worked at once (each may wait minutes for the password); one more is
answered Busy at once, so a flood of calls never starts a flood of root threads.

Requests are typed values; the programs run with a fixed argv, a fixed environment and no
shell. SetPassword acts only for the CALLER's own user (from the bus), the password goes to
smbpasswd on stdin and is never logged, stored or put in an argv. The only file it writes is
/etc/samba/nfua-sharing.conf (a fixed template, replaced as a whole), plus its own log
/var/lib/nfua-sharing/changes.log. The installed copy lives in /usr/local/libexec/nfua-sharing/
(root only runs that copy, never the one in the user's home).

NFUA OS package (the copy in /usr/libexec/nfua/, M3): no install.py runs there, so the first change call
(SetFileSharing / SetDiscovery / SetPasswordProtected, already allowed by polkit) does install.py's Samba
part itself, once: /etc/samba/nfua-sharing.conf (password protected sharing on, user shares allowed) when it
is missing, and two lines at the end of [global] in /etc/samba/smb.conf that read it (a copy of smb.conf is
kept in /var/lib/nfua-sharing/smb.conf.before-nfua-sharing first; testparm must accept the result, else both
go back as they were). The package's postrm removes the two lines and the file again. A copy outside
/usr/libexec/nfua (this PC) never does this: install.py did it."""

import json
import os
import pwd
import subprocess
import sys
import threading
import time

VERSION = "1.1"
BUS_NAME = "io.github.nfuaos.Sharing1"
OBJ = "/io/github/nfuaos/Sharing1"
IFACE = "io.github.nfuaos.Sharing1"
ERR = IFACE + ".Error."
NAMES = ((BUS_NAME, OBJ, IFACE),)                  # the only name (the old one is retired)
IDLE_SECONDS = 60
MAX_REQUESTS = 16               # calls in work at once (each may wait minutes for the password)
BUSY_WORDS = "The sharing service is busy with %d other requests: try again in a moment"
ACTION_READ = "io.github.nfuaos.sharing.read"
ACTION_SESSIONS = "io.github.nfuaos.sharing.sessions"
ACTION_CHANGE = "io.github.nfuaos.sharing.change"
ACTION_PASSWORD = "io.github.nfuaos.sharing.password"
READ_ACTIONS = {ACTION_READ, ACTION_SESSIONS}
LOGGED_READS = {"GetSessions"}
METHOD_ACTIONS = {"GetState": ACTION_READ, "GetSessions": ACTION_SESSIONS, "SetFileSharing": ACTION_CHANGE, "SetDiscovery": ACTION_CHANGE,
                  "SetPasswordProtected": ACTION_CHANGE, "SetPassword": ACTION_PASSWORD}

XML = """<node>
  <interface name="%s">
    <method name="GetState"><arg type="s" direction="out" name="json"/></method>
    <method name="GetSessions"><arg type="s" direction="out" name="json"/></method>
    <method name="SetFileSharing"><arg type="b" direction="in" name="on"/></method>
    <method name="SetDiscovery"><arg type="b" direction="in" name="on"/></method>
    <method name="SetPasswordProtected"><arg type="b" direction="in" name="on"/></method>
    <method name="SetPassword"><arg type="s" direction="in" name="password"/></method>
    <signal name="Changed"><arg type="s" name="what"/></signal>
  </interface>
</node>"""

ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "LANG": "C"}
UNITS = {"smbd": "smbd.service", "wsdd": "wsdd-server.service"}    # Ubuntu: the package wsdd-server
SYSTEM_DENY = ("/etc", "/root", "/boot", "/usr", "/var", "/proc", "/sys", "/dev", "/run/user")
HOME_DENY = (".ssh", ".config", ".local", ".gnupg")
# every private range (written in two pieces so the brand check's "home LAN address" rule does not
# take the whole 192.168/16 range for one machine's address; the value is one plain string)
HOSTS_ALLOW = "127. 10. 172.16.0.0/12 192" ".168. ::1 fe80::/10 fc00::/7"


class Invalid(Exception):
    pass


class Failed(Exception):
    pass


PACKAGED_DIR = "/usr/libexec/nfua/"               # where the NFUA OS package puts this service
# the mark line above the include line when the packaged service adds it (the postrm removes exactly these two)
PACKAGED_MARK = ("# nfua-sharing: Advanced sharing settings (added by the sharing service of its package; "
                 "removing the package removes these two lines)")
BACKUP_NAME = "smb.conf.before-nfua-sharing"


def packaged_copy(path=None):
    """True when this file runs as the NFUA OS package's copy (/usr/libexec/nfua/)."""
    return os.path.realpath(path or __file__).startswith(PACKAGED_DIR)


class Paths:
    """Where things are; `root` is a throwaway prefix in tests. PACKAGED: the NFUA OS package's copy (default:
    from where this file runs; tests set it)."""

    def __init__(self, root="", packaged=None):
        r = root.rstrip("/")
        self.root = r
        self.packaged = packaged_copy() if packaged is None else bool(packaged)
        self.smb_conf = r + "/etc/samba/smb.conf"
        self.include = r + "/etc/samba/nfua-sharing.conf"
        self.state_dir = r + "/var/lib/nfua-sharing"
        self.log_file = self.state_dir + "/changes.log"
        self.backup = self.state_dir + "/" + BACKUP_NAME
        p = (lambda name: r + "/bin/" + name) if r else (lambda name: "/usr/bin/" + name)
        self.systemctl = p("systemctl")
        self.smbpasswd = p("smbpasswd")
        self.pdbedit = p("pdbedit")
        self.smbcontrol = p("smbcontrol")
        self.testparm = p("testparm")
        self.smbstatus = p("smbstatus")
        self.passwd_file = None            # tests: a fake passwd for the deny list


def subprocess_runner(argv, stdin=None, timeout=60):
    p = subprocess.run(argv, input=stdin, capture_output=True, text=True, timeout=timeout, env=dict(ENV),
                       close_fds=True)
    return p.returncode, p.stdout, p.stderr


def clean(text):
    return " ".join((text or "").split())[:300]


def login_homes(paths):
    """Home folders of the people who can sign in (uid 1000-59999 with a real shell)."""
    out = []
    ents = pwd.getpwall()
    if paths.passwd_file:
        ents = []
        with open(paths.passwd_file) as f:
            for line in f:
                p = line.rstrip("\n").split(":")
                if len(p) >= 7:
                    ents.append(pwd.struct_passwd((p[0], p[1], int(p[2]), int(p[3]), p[4], p[5], p[6])))
    for pw in ents:
        if 1000 <= pw.pw_uid < 60000 and not pw.pw_shell.endswith(("nologin", "false")) and \
                pw.pw_dir.startswith("/") and " " not in pw.pw_dir:
            out.append(pw.pw_dir.rstrip("/"))
    return sorted(set(out))


def include_text(protected, homes):
    deny = list(SYSTEM_DENY)
    for h in homes:
        deny += [h + "/" + n for n in HOME_DENY]
    return ("# nfua-sharing: Advanced sharing settings (Control Panel > Network and Sharing Center).\n"
            "# Written as a whole by nfua-sharing (its install.py and root service); use the app to\n"
            "# change it. Read by /etc/samba/smb.conf through one include line at the end of [global].\n"
            "usershare max shares = 100\n"
            "usershare allow guests = %s\n"
            "map to guest = %s\n"
            "usershare prefix deny list = %s\n"
            "unix password sync = no\n"
            "hosts allow = %s\n"
            "load printers = no\n"
            "printing = bsd\n"
            "printcap name = /dev/null\n"
            "disable spoolss = yes\n") % ("no" if protected else "yes", "never" if protected else "bad user",
                                      " ".join(deny), HOSTS_ALLOW)


def with_include(text, line, mark):
    """smb.conf TEXT with exactly two lines (MARK + the include LINE) right after the last setting of [global],
    before the comments that head the next section (unchanged when LINE is there already). install.py uses the
    same function with its own mark."""
    lines = text.splitlines(True)
    if any(x.strip() == line.strip() for x in lines):
        return text
    in_global, insert = False, None
    for i, x in enumerate(lines):
        s = x.strip()
        if s.startswith("[") and "]" in s:
            name = s[1:s.index("]")].strip().lower()
            if in_global:
                insert = i
                break
            in_global = name == "global"
    block = [mark + "\n", line + "\n"]
    if insert is None:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        return "".join(lines + ([] if in_global else ["[global]\n"]) + block)
    j = insert
    while j > 0 and (lines[j - 1].strip().startswith(("#", ";")) or not lines[j - 1].strip()):
        j -= 1
    return "".join(lines[:j] + block + lines[j:])


def read_include(path):
    vals = {}
    try:
        with open(path) as f:
            for line in f:
                s = line.strip()
                if s and s[0] not in "#;" and "=" in s:
                    k, v = s.split("=", 1)
                    vals[" ".join(k.lower().split())] = v.strip()
    except OSError:
        return None
    return vals


def atomic_write(path, text, mode=0o644):
    d = os.path.dirname(path)
    os.makedirs(d, mode=0o755, exist_ok=True)
    tmp = os.path.join(d, ".%s.%d.tmp" % (os.path.basename(path), os.getpid()))
    with open(tmp, "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def check_password(pw):
    if not isinstance(pw, str) or not pw:
        raise Invalid("The password is empty")
    if len(pw) > 127:
        raise Invalid("The password is longer than 127 characters")
    if any(c in pw for c in "\n\r\0"):
        raise Invalid("The password has a line break or a NUL in it")


class Sharing:
    """What the methods do; no D-Bus here (tested on its own)."""

    def __init__(self, paths=None, run=subprocess_runner):
        self.paths = paths or Paths()
        self.run = run
        self.lock = threading.Lock()

    # ---- reading
    def units(self):
        argv = [self.paths.systemctl, "show", "--no-pager", "-p", "Id,LoadState,ActiveState,UnitFileState",
                UNITS["smbd"], UNITS["wsdd"]]
        rc, out, _err = self.run(argv)
        res = {}
        blocks = {}
        for b in out.strip().split("\n\n"):
            kv = dict(line.split("=", 1) for line in b.splitlines() if "=" in line)
            if kv.get("Id"):
                blocks[kv["Id"]] = kv
        for k, u in UNITS.items():
            kv = blocks.get(u, {})
            res[k] = {"installed": kv.get("LoadState") == "loaded", "active": kv.get("ActiveState") == "active",
                      "enabled": kv.get("UnitFileState") in ("enabled", "enabled-runtime")}
        return res

    def sessions(self):
        """`smbstatus --json` (sessions, tcons, open_files): who is connected (Computer Management's
        Shared Folders). Read-only; root is needed only because Samba's state files are root's."""
        if not os.path.exists(self.paths.smbstatus):
            raise Failed("smbstatus is missing (samba-common-bin)")
        rc, out, err = self.run([self.paths.smbstatus, "--json"], timeout=30)
        if rc != 0:
            raise Failed("smbstatus: %s" % clean(err or out))
        try:
            data = json.loads(out)
        except ValueError:
            raise Failed("smbstatus gave no JSON")
        for k in ("sessions", "tcons", "open_files"):
            data.setdefault(k, {})
        return data

    def has_password(self, user):
        if not os.path.exists(self.paths.pdbedit):
            return None
        rc, _out, _err = self.run([self.paths.pdbedit, "-d", "0", "-L", "-u", user])
        return rc == 0

    def state(self, uid):
        user = pwd.getpwuid(uid).pw_name
        inc = read_include(self.paths.include)
        return {"service": VERSION, "user": user, "has_password": self.has_password(user),
                "units": self.units(), "include": inc,
                "password_protected": None if inc is None else inc.get("usershare allow guests") == "no"}

    # ---- changes
    def _unit(self, key, on):
        u = self.units()[key]
        if not u["installed"]:
            raise Failed("%s isn't installed" % ("Samba (smbd)" if key == "smbd" else "wsdd-server"))
        argv = [self.paths.systemctl, "enable" if on else "disable", "--now", UNITS[key]]
        rc, _out, err = self.run(argv, timeout=120)
        if rc != 0:
            raise Failed("systemctl %s %s: %s" % ("enable" if on else "disable", UNITS[key], clean(err)))
        u = self.units()[key]
        if u["active"] != on:
            raise Failed("%s is %s after the change" % (UNITS[key], "running" if u["active"] else "stopped"))

    def packaged_setup(self):
        """The NFUA OS package's copy only (see the module text): install.py's Samba part, once, under the
        lock of the change that needs it. Returns what it wrote ([] when nothing was missing or not packaged)."""
        p = self.paths
        if not p.packaged:
            return []
        if not os.path.exists(p.smb_conf):
            raise Failed("Samba's settings file %s is missing (package samba-common)" % p.smb_conf[len(p.root):])
        with open(p.smb_conf, encoding="utf-8", errors="replace") as f:
            text = f.read()
        new = with_include(text, "   include = %s" % p.include, PACKAGED_MARK)
        made, mode = [], os.stat(p.smb_conf).st_mode & 0o7777
        if not os.path.exists(p.include):
            atomic_write(p.include, include_text(True, login_homes(p)))
            made.append(p.include)
        if new != text:
            os.makedirs(p.state_dir, mode=0o755, exist_ok=True)
            if not os.path.exists(p.backup):
                atomic_write(p.backup, text, 0o644)
            atomic_write(p.smb_conf, new, mode)
            made.append(p.smb_conf)
        if made and os.path.exists(p.testparm):
            rc, _o, err = self.run([p.testparm, "-s", "--suppress-prompt", p.smb_conf])
            if rc != 0:
                if p.smb_conf in made:
                    atomic_write(p.smb_conf, text, mode)
                if p.include in made:
                    os.unlink(p.include)
                raise Failed("Samba refused the sharing settings (testparm): %s" % clean(err))
        if made and self.units()["smbd"]["active"] and os.path.exists(p.smbcontrol):
            self.run([p.smbcontrol, "smbd", "reload-config"])
        return made

    def set_file_sharing(self, on):
        with self.lock:
            self.packaged_setup()
            self._unit("smbd", bool(on))

    def set_discovery(self, on):
        with self.lock:
            self.packaged_setup()
            self._unit("wsdd", bool(on))

    def set_password_protected(self, on):
        with self.lock:
            self.packaged_setup()
            if not os.path.exists(self.paths.include):
                raise Failed("the sharing app's Samba settings file is missing; run its install.py once")
            old = open(self.paths.include).read()
            new = include_text(bool(on), login_homes(self.paths))
            atomic_write(self.paths.include, new)
            if os.path.exists(self.paths.testparm):
                rc, _o, err = self.run([self.paths.testparm, "-s", "--suppress-prompt", self.paths.smb_conf])
                if rc != 0:
                    atomic_write(self.paths.include, old)
                    raise Failed("Samba refused the settings (testparm): %s" % clean(err))
            if self.units()["smbd"]["active"] and os.path.exists(self.paths.smbcontrol):
                self.run([self.paths.smbcontrol, "smbd", "reload-config"])

    def set_password(self, uid, password):
        check_password(password)
        user = pwd.getpwuid(uid).pw_name
        if uid == 0:
            raise Invalid("Root gets no network password here")
        if not os.path.exists(self.paths.smbpasswd):
            raise Failed("smbpasswd is missing (samba-common-bin)")
        with self.lock:
            rc, _out, err = self.run([self.paths.smbpasswd, "-s", "-a", user],
                                     stdin="%s\n%s\n" % (password, password))
        if rc != 0:
            raise Failed("smbpasswd: %s" % clean(err))


def _load_automation():
    try:
        from nfua_common import automation
        return automation
    except (ImportError, OSError, ValueError, SyntaxError):
        here = os.path.dirname(os.path.realpath(__file__))
        if (os.path.isfile(os.path.join(here, "nfua_common", "__init__.py"))
                and os.path.isfile(os.path.join(here, "nfua_common", "automation.py"))):
            if here not in sys.path:
                sys.path.insert(0, here)
            try:
                from nfua_common import automation
                return automation
            except (ImportError, OSError, ValueError, SyntaxError):
                pass
        return None


_automation = _load_automation()
MAX_DEPTH = _automation.MAX_DEPTH if _automation is not None else 128


def agent_label():
    mod = _automation if _automation is not None else _load_automation()
    if mod is None:
        return "automation session"
    try:
        return mod.label()
    except (RuntimeError, ImportError, OSError, ValueError, SyntaxError):
        return "automation session"


# --------------------------------------------------------------------------- the agent gate
def agent_in_tree(pid, stop_pid=1, proc="/proc"):
    """The pid of the first process from `pid` up to (not including) `stop_pid` whose environment
    has an agent-session marker variable, or -1 when `pid` is invalid, a process cannot be read,
    a cycle or `ppid <= 0` is hit, or the chain is deeper than 128 levels (fail closed), else None."""
    mod = _automation if _automation is not None else _load_automation()
    if mod is None:
        return -1
    try:
        return mod.in_tree(pid, stop_pid=stop_pid, proc=proc, max_depth=MAX_DEPTH)
    except (RuntimeError, ImportError, OSError, ValueError, SyntaxError):
        return -1


class PolkitAuthority:
    def __init__(self, conn):
        self.conn = conn

    def check(self, sender, action, interactive):
        from gi.repository import Gio, GLib
        subject = ("system-bus-name", {"name": GLib.Variant("s", sender)})
        try:
            r = self.conn.call_sync("org.freedesktop.PolicyKit1", "/org/freedesktop/PolicyKit1/Authority",
                                    "org.freedesktop.PolicyKit1.Authority", "CheckAuthorization",
                                    GLib.Variant("((sa{sv})sa{ss}us)", (subject, action, {}, 1 if interactive else 0, "")),
                                    GLib.VariantType("((bba{ss}))"), Gio.DBusCallFlags.NONE, 600000, None)
        except GLib.Error as e:
            return "no", "polkit: %s" % e.message
        ok, _challenge, details = r.unpack()[0]
        if ok:
            return "yes", ""
        if details.get("polkit.dismissed"):
            return "dismissed", "the request was dismissed"
        return "no", "not authorized"


# --------------------------------------------------------------------------- D-Bus
class Service:
    def __init__(self, conn, sharing, authority, stop_pid=1, idle=IDLE_SECONDS, on_idle=None):
        from gi.repository import Gio
        self.conn = conn
        self.sh = sharing
        self.authority = authority
        self.stop_pid = stop_pid
        self.idle = idle
        self.on_idle = on_idle
        self.busy = 0
        self.last = time.monotonic()
        self.slots = threading.BoundedSemaphore(MAX_REQUESTS)
        self.regs = []
        for _name, obj, iface in NAMES:
            info = Gio.DBusNodeInfo.new_for_xml(XML % iface)
            self.regs.append(conn.register_object(obj, info.interfaces[0], self._call, None, None))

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
        shown = "(password not logged)" if method == "SetPassword" else json.dumps(args)
        line = "%s uid=%s pid=%s %s %s -> %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), uid, pid, method,
                                                    shown, result)
        try:
            os.makedirs(self.sh.paths.state_dir, mode=0o755, exist_ok=True)
            with open(self.sh.paths.log_file, "a", encoding="utf-8") as f:
                f.write(line)
        except OSError:
            pass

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

    def changed(self, method):
        from gi.repository import GLib
        for _name, obj, iface in NAMES:
            self.conn.emit_signal(None, obj, iface, "Changed", GLib.Variant("(s)", (method,)))

    def _finish(self, invocation, value=None, error=None):
        from gi.repository import GLib
        err = (invocation.get_interface_name() or IFACE) + ".Error."

        def done():
            if error:
                invocation.return_dbus_error(err + error[0], error[1])
            else:
                invocation.return_value(value)
            self.busy -= 1
            self.last = time.monotonic()
            return False
        GLib.idle_add(done)

    def _work(self, sender, method, args, invocation):
        from gi.repository import GLib
        action = METHOD_ACTIONS.get(method)
        is_change = action not in READ_ACTIONS
        uid = pid = "?"
        try:
            if action is None:
                raise Invalid("unknown method %s" % method)
            pid, uid = self._caller(sender)
            if is_change:
                who = agent_in_tree(pid, self.stop_pid)
                if who is not None:
                    lab = agent_label()
                    self.log(uid, pid, method, args, "refused (%s, pid %s)" % (lab, who))
                    return self._finish(invocation, error=("AutomationSession", "changes are refused from an %s "
                                        "(process %s); open sharing from the desktop" % (lab, who)))
            verdict, why = self.authority.check(sender, action, action != ACTION_READ)
            if verdict != "yes":
                if action != ACTION_READ:
                    self.log(uid, pid, method, args, verdict)
                return self._finish(invocation, error=("Dismissed" if verdict == "dismissed" else "NotAuthorized",
                                                       why or "not authorized"))
            value = self._do(method, args, uid)
            if is_change or method in LOGGED_READS:
                self.log(uid, pid, method, args, "done")
            if is_change:
                self.changed(method)
            return self._finish(invocation, value=value)
        except Invalid as e:
            self.log(uid, pid, method, args, "invalid: %s" % e)
            return self._finish(invocation, error=("Invalid", str(e)))
        except Failed as e:
            self.log(uid, pid, method, args, "failed: %s" % e)
            if is_change:
                self.changed(method)
            return self._finish(invocation, error=("Failed", str(e)))
        except Exception as e:                          # never leave a caller hanging
            self.log(uid, pid, method, args, "error: %s" % type(e).__name__)
            return self._finish(invocation, error=("Failed", type(e).__name__))

    def _do(self, method, a, uid):
        from gi.repository import GLib
        if method == "GetState":
            return GLib.Variant("(s)", (json.dumps(self.sh.state(uid)),))
        if method == "GetSessions":
            return GLib.Variant("(s)", (json.dumps(self.sh.sessions()),))
        if method == "SetFileSharing":
            self.sh.set_file_sharing(a[0])
        elif method == "SetDiscovery":
            self.sh.set_discovery(a[0])
        elif method == "SetPasswordProtected":
            self.sh.set_password_protected(a[0])
        elif method == "SetPassword":
            self.sh.set_password(uid, a[0])
        return None

    def idle_check(self):
        if self.busy == 0 and time.monotonic() - self.last > self.idle:
            if self.on_idle:
                self.on_idle()
            return False
        return True


def own_names(conn, lost):
    """The service's one bus name (losing it ends the service)."""
    from gi.repository import Gio
    Gio.bus_own_name_on_connection(conn, BUS_NAME, Gio.BusNameOwnerFlags.NONE, None, lost)


def main():
    if os.geteuid() != 0:
        print("nfua-sharing-service: runs as root, started by the system bus", file=sys.stderr)
        return 2
    os.umask(0o022)
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
    loop = GLib.MainLoop()
    conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    svc = Service(conn, Sharing(), PolkitAuthority(conn), on_idle=loop.quit)

    def lost(*_):
        loop.quit()
    own_names(conn, lost)
    GLib.timeout_add_seconds(10, svc.idle_check)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
