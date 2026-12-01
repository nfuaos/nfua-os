"""Every change User Accounts can make (no Qt). Each verb: read the state fresh, check the
rules (hard blocks), build the D-Bus calls, then either return them (plan mode) or make them
with interactive authorization (polkit asks the password), log the outcome and keep an undo
entry where the change can be undone.

The warning and its confirmation are the caller's job (the windows, or the CLI's --yes); the
hard blocks are checked here again, so no caller can skip them.

Never here: `passwd`, `chpasswd` without -e, PAM chauthtok, anything that reads or writes
~/.local/bin/keyring-autounlock. Passwords become a yescrypt hash in this process
(hashing.py) and go to AccountsService.SetPassword, which runs `chpasswd -e` (no PAM, so the
login keyring keeps its own password).

Automation sessions stay read-only: gate() refuses on the real system bus when this process or a
parent has an automation-session variable, inside a test harness, or with $NFUA_ACCOUNTS_READONLY."""

import contextlib
import json
import os
import shutil
import threading
import time

import accounts as A
import autologin as AL
import hashing
import helperclient
import names
import rules
import wire
from nfua_common import automation

APP = wire.APP
HARNESS_MARKERS = ("NFUA_COMMON_RESTART_TEST", "NFUA_HIDDEN_DISPLAY", "NFUA_HARNESS", "NFUA_COMMON_HIDDEN")
WAIT_MS = 600000          # a polkit prompt may stay open a long time


class Refused(Exception):
    """A hard block, a gate, a bad value: nothing was sent."""


class Failed(Exception):
    """A call was sent and failed (kind = NotAuthorized / Dismissed / Failed / NoReply / ...)."""

    def __init__(self, kind, text, done=()):
        super().__init__("%s: %s" % (kind, text))
        self.kind = kind
        self.text = text
        self.done = list(done)      # calls that had succeeded before this one


def config_dir():
    """~/.config/nfua/accounts (the change journal and changes.log)."""
    return wire.config_dir()


def in_harness():
    from nfua_common import legacy       # reads the harness's old marker names too, while they exist
    return any(legacy.getenv(m) for m in HARNESS_MARKERS)


def automation_in_tree(pid=None, proc="/proc"):
    """True when this process or one of its parents carries an automation-session marker variable, or
    when the tree cannot be verified (fail closed; root-owned unreadable parents are skipped when euid != 0)."""
    if automation.in_environ():
        return True
    pid = os.getppid() if pid is None else pid
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return True
    uid = os.geteuid()
    seen = set()
    while pid > 1:
        if pid in seen or len(seen) >= 64:
            return True
        seen.add(pid)
        base = os.path.join(proc, str(pid))
        try:
            with open(os.path.join(base, "environ"), "rb") as f:
                env = f.read()
            if automation.env_keys(env):
                return True
        except OSError:
            if uid == 0:
                return True
            try:
                if os.stat(base).st_uid == uid:
                    return True
            except OSError:
                return True
        try:
            with open(os.path.join(base, "stat")) as f:
                stat = f.read()
            ppid = int(stat.rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            return True
        if ppid <= 0:
            return True
        pid = ppid
    return False


def gate(bus):
    """None when a change may be sent on this bus, else the reason (shown in the windows)."""
    if wire.env("READONLY"):
        return "Read-only mode ($NFUA_ACCOUNTS_READONLY): nothing is changed."
    try:
        if bus.stand_in:
            return None
    except A.AccountsError:
        pass
    if not A.is_real_bus(bus.address):
        return "Only the real system bus or the tests' stand-in AccountsService can be changed."
    if in_harness():
        return "Inside a test harness only the stand-in AccountsService may be changed."
    if automation_in_tree():
        return ("Started from an %s: accounts are only shown here. Start User Accounts from the "
                "desktop (Start menu, Control Panel, Run box netplwiz) to change them." % automation.label())
    return None


def log_line(verb, user, result, detail=""):
    os.makedirs(config_dir(), exist_ok=True)
    line = "%s\t%s\t%s\t%s%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), verb, user or "-", result,
                                   ("\t" + detail.replace("\n", " ").replace("\t", " ")) if detail else "")
    with open(os.path.join(config_dir(), "changes.log"), "a") as f:
        f.write(line)
    return line


def journal_path():
    return os.path.join(config_dir(), "journal.json")


def read_journal():
    try:
        with open(journal_path()) as f:
            j = json.load(f)
        return j if isinstance(j, list) else []
    except (OSError, ValueError):
        return []


def _write_journal(entries):
    os.makedirs(config_dir(), exist_ok=True)
    tmp = journal_path() + ".tmp"
    with open(tmp, "w") as f:
        json.dump(entries[-200:], f, indent=1)
    os.replace(tmp, journal_path())


class Call:
    """One planned D-Bus call; `shown` is what may be printed or logged (never a password or hash)."""

    def __init__(self, target, method, sig, args, shown=None, reply=None, iface=None):
        self.target = target          # ("user", name) | ("manager",) | ("helper",)
        self.method = method
        self.sig = sig
        self.args = args
        self.shown = shown if shown is not None else repr(tuple(args))
        self.reply = reply
        self.iface = iface

    def text(self):
        who = self.target[1] if self.target[0] == "user" else self.target[0]
        return "%s %s%s" % (who, self.method, self.shown)


class Result:
    def __init__(self, verb, user, calls, planned=False, undo_id=None, note=None):
        self.verb = verb
        self.user = user
        self.calls = calls
        self.planned = planned
        self.undo_id = undo_id
        self.note = note

    def to_json(self):
        return {"verb": self.verb, "user": self.user, "planned": self.planned, "calls": [c.text() for c in self.calls],
                "undo_id": self.undo_id, "note": self.note}


class Changes:
    def __init__(self, bus=None, plan=False):
        self.bus = bus or A.Bus()
        self.plan = plan
        self.sent = []                # [(verb, user, call text, outcome)] this run (tests, --status)
        self._local = threading.local()   # .expect: the accounts the running change was confirmed for

    @contextlib.contextmanager
    def expecting(self, target):
        """While a change runs in this thread: its first fresh read (state()) must still show the accounts
        of TARGET ([(name, uid)], uid None = the name must be free) as the ones the user confirmed, else
        the change is refused before anything is sent (rules.target_problem). Checked once, at the first
        read: the later steps of the same change (create, then lock it; a rename last) see the change's
        own effects."""
        old = getattr(self._local, "expect", None)
        self._local.expect = list(target or [])
        try:
            yield
        finally:
            self._local.expect = old

    # ------------------------------------------------------------------ plumbing
    def gate(self):
        return gate(self.bus)

    def state(self):
        """A fresh read; for a real change the gate comes first, so a refused caller reads nothing."""
        if not self.plan:
            why = self.gate()
            if why:
                raise Refused(why)
        st = A.read_state(self.bus)
        expect = getattr(self._local, "expect", None)
        if expect:
            why = rules.target_problem(st, expect)
            if why:
                raise Refused(why)
            self._local.expect = None             # bound once: the later steps see this change's own effects
        return st

    def helper_installed(self):
        try:
            return helperclient.installed(self.bus)
        except A.AccountsError:
            return False

    def _check(self, verdict):
        if not verdict.ok:
            raise Refused(verdict.reason)
        return verdict

    def _user(self, st, name):
        u = st.user(name)
        if u is None:
            raise Refused("There is no account called %s." % name)
        return u

    def _path(self, name):
        try:
            return A.find_user_path(self.bus, name)
        except A.AccountsError as e:
            raise Failed("Failed", "AccountsService doesn't know %s (%s)" % (name, e))

    def _run(self, verb, user, calls, undo=None, note=None):
        """Plan, or send the calls in order (stop at the first failure); log; keep the undo entry."""
        if self.plan:
            return Result(verb, user, calls, planned=True, note=note)
        why = self.gate()
        if why:
            raise Refused(why)
        from gi.repository import GLib
        done = []
        reply = None
        replies = []
        for c in calls:
            try:
                if c.target[0] == "manager":
                    dest, path, iface = A.ACC, A.ACC_PATH, A.ACC
                elif c.target[0] == "helper":
                    dest, path, iface = helperclient.target(self.bus)
                else:
                    dest, path, iface = A.ACC, self._path(c.target[1]), A.USER_IFACE
                params = GLib.Variant(c.sig, tuple(c.args)) if c.sig else None
                reply = self.bus.call(dest, path, c.iface or iface, c.method, params, c.reply, interactive=True,
                                      timeout=WAIT_MS)
            except (A.AccountsError, Failed) as e:
                text = str(e)
                kind = text.split(":", 1)[0] if ":" in text else "Failed"
                self.sent.append((verb, user, c.text(), kind))
                log_line(verb, user, kind, "; ".join([x.text() for x in done] + [c.text() + " -> " + text]))
                raise Failed(kind, text.split(":", 1)[1].strip() if ":" in text else text, done)
            done.append(c)
            replies.append(reply)
            self.sent.append((verb, user, c.text(), "ok"))
        uid = None
        if undo:
            entries = read_journal()
            uid = (max([e.get("id", 0) for e in entries]) + 1) if entries else 1
            entries.append(dict(undo, id=uid, time=time.strftime("%Y-%m-%d %H:%M:%S"), verb=verb, user=user,
                                undone=False))
            _write_journal(entries)
        log_line(verb, user, "ok", "; ".join(c.text() for c in calls) + (" (undo %d)" % uid if uid else ""))
        r = Result(verb, user, calls, undo_id=uid, note=note)
        r.reply = reply
        r.replies = replies
        return r

    # ------------------------------------------------------------------ accounts
    def create(self, display, login, account_type=A.STANDARD, password=None, hint="", picture=None):
        st = self.state()
        taken = [u.name for u in st.users + st.system_users]
        p = names.display_problem(display) or names.problem(login, taken, [g.name for g in st.groups])
        if p:
            raise Refused(p)
        if account_type not in (A.STANDARD, A.ADMINISTRATOR):
            raise Refused("unknown account type %r" % account_type)
        calls = [Call(("manager",), "CreateUser", "(ssi)", [login, display, int(account_type)],
                      reply="(o)")]
        if password:
            h = hashing.make_hash(password)
            calls.append(Call(("user", login), "SetPassword", "(ss)", [h, hint or ""],
                              shown="(%s, hint %s)" % (hashing.describe(h), "set" if hint else "none")))
        else:
            calls.append(Call(("user", login), "SetPasswordMode", "(i)", [A.MODE_NONE]))
            if hint:
                calls.append(Call(("user", login), "SetPasswordHint", "(s)", [hint], shown="(hint set)"))
        if picture:
            calls.append(Call(("user", login), "SetIconFile", "(s)", [picture]))
        return self._run("create", login, calls,
                         note="Created as %s." % A.TYPE_NAMES[account_type])

    def delete(self, login, files="delete"):
        """files: "delete" (Delete Files), "leave" (leave the home folder), "keep" (copy to the desktop, stage 2)."""
        st = self.state()
        u = self._user(st, login)
        if files == "keep":
            v = self._check(rules.keep_files(st, u, self.helper_installed()))
            me = st.me.name if st.me else ""
            calls = [Call(("helper",), "KeepFiles", "(ss)", [login, me], reply="(s)"),
                     Call(("manager",), "DeleteUser", "(xb)", [u.uid, True])]
            r = self._run("delete", login, calls, note=v.warning)
            kept = (getattr(r, "replies", None) or [None])[0]
            if kept:
                r.note = "%s's files were copied to %s." % (u.display, kept[0])
                log_line("keep-files", login, "ok", "copied to %s" % kept[0])
            return r
        self._check(rules.delete(st, u, files == "delete"))
        return self._run("delete", login, [Call(("manager",), "DeleteUser", "(xb)", [u.uid, files == "delete"])],
                         note="Files deleted." if files == "delete" else "Home folder left at %s." % u.home)

    def set_real_name(self, login, display):
        st = self.state()
        u = self._user(st, login)
        p = names.display_problem(display)
        if p:
            raise Refused(p)
        self._check(rules.set_real_name(st, u))
        return self._run("name", login, [Call(("user", login), "SetRealName", "(s)", [display])],
                         undo={"undo": {"verb": "set_real_name", "args": [login, u.real_name]},
                               "before": u.real_name, "after": display})

    def set_user_name(self, login, new):
        st = self.state()
        u = self._user(st, login)
        p = names.problem(new, [x.name for x in st.users + st.system_users if x.name != login],
                          [g.name for g in st.groups if g.name != login])
        if p:
            raise Refused(p)
        self._check(rules.rename(st, u))
        return self._run("rename", login, [Call(("user", login), "SetUserName", "(s)", [new])],
                         undo={"undo": {"verb": "set_user_name", "args": [new, login]}, "before": login, "after": new})

    def set_account_type(self, login, account_type):
        st = self.state()
        u = self._user(st, login)
        self._check(rules.set_type(st, u, account_type))
        before = A.ADMINISTRATOR if u.admin else A.STANDARD
        return self._run("type", login, [Call(("user", login), "SetAccountType", "(i)", [int(account_type)])],
                         undo={"undo": {"verb": "set_account_type", "args": [login, before]},
                               "before": A.TYPE_NAMES[before], "after": A.TYPE_NAMES[account_type]})

    def set_password(self, login, password, hint=""):
        """password '' or None = no password (SetPasswordMode 2)."""
        st = self.state()
        u = self._user(st, login)
        self._check(rules.password(st, u, empty=not password))
        if password:
            h = hashing.make_hash(password)
            calls = [Call(("user", login), "SetPassword", "(ss)", [h, hint or ""],
                          shown="(%s, hint %s)" % (hashing.describe(h), "set" if hint else "none"))]
        else:
            calls = [Call(("user", login), "SetPasswordMode", "(i)", [A.MODE_NONE])]
            if hint:
                calls.append(Call(("user", login), "SetPasswordHint", "(s)", [hint], shown="(hint set)"))
        note = rules.KEYRING_TEXT if u.me else None
        return self._run("password", login, calls, note=note)

    def set_hint(self, login, hint):
        st = self.state()
        self._user(st, login)
        return self._run("hint", login, [Call(("user", login), "SetPasswordHint", "(s)", [hint or ""],
                                              shown="(hint %s)" % ("set" if hint else "removed"))])

    def set_locked(self, login, locked):
        st = self.state()
        u = self._user(st, login)
        self._check(rules.set_locked(st, u, locked))
        return self._run("disable" if locked else "enable", login,
                         [Call(("user", login), "SetLocked", "(b)", [bool(locked)])],
                         undo={"undo": {"verb": "set_locked", "args": [login, u.locked]},
                               "before": u.locked, "after": bool(locked)})

    def set_picture(self, login, png_path):
        """png_path: a prepared square PNG (pictures.py) or "" for no picture. The own account also gets
        ~/.face (the lock screen reads it); the previous picture is kept for undo."""
        st = self.state()
        u = self._user(st, login)
        if png_path and not os.path.isfile(png_path):
            raise Refused("The picture %s doesn't exist." % png_path)
        backup = self._backup_picture(u) if not self.plan else None
        target = png_path
        calls = []
        if u.me and not png_path and not self.plan:
            why = self.gate()
            if why:
                raise Refused(why)
            face = os.path.join(os.path.expanduser("~"), ".face")
            if os.path.exists(face):         # the default picture again: ~/.face goes to the backups
                keep = os.path.join(config_dir(), "pictures", "face-%s.png" % time.strftime("%Y%m%d-%H%M%S"))
                os.makedirs(os.path.dirname(keep), exist_ok=True)
                shutil.move(face, keep)
        if u.me and png_path and not self.plan:
            why = self.gate()
            if why:
                raise Refused(why)
            face = os.path.join(os.path.expanduser("~"), ".face")
            if os.path.exists(face):
                keep = os.path.join(config_dir(), "pictures", "face-%s.png" % time.strftime("%Y%m%d-%H%M%S"))
                os.makedirs(os.path.dirname(keep), exist_ok=True)
                shutil.copy2(face, keep)
            tmp = face + ".nfua-accounts.tmp"
            shutil.copyfile(png_path, tmp)
            os.chmod(tmp, 0o644)
            os.replace(tmp, face)
            target = face
        calls.append(Call(("user", login), "SetIconFile", "(s)", [target]))
        return self._run("picture", login, calls,
                         undo={"undo": {"verb": "set_picture", "args": [login, backup or ""]},
                               "before": backup or "", "after": target})

    def _backup_picture(self, u):
        src = u.icon
        if not src or not os.path.isfile(src):
            return None
        d = os.path.join(config_dir(), "pictures")
        os.makedirs(d, exist_ok=True)
        dst = os.path.join(d, "%s-%s.png" % (u.name, time.strftime("%Y%m%d-%H%M%S")))
        try:
            shutil.copyfile(src, dst)
        except OSError:
            return None
        return dst

    def get_expiry(self, login, interactive=False):
        """{"min", "max", "warn", "inactive", "expires", "last_change", "never_expires", "cannot_change"} or
        Failed (an administrator's permission may be needed to read another account's policy)."""
        path = self._path(login)
        try:
            r = self.bus.call(A.ACC, path, A.USER_IFACE, "GetPasswordExpirationPolicy", None, "(xxxxxx)",
                              interactive=interactive, timeout=WAIT_MS if interactive else 5000)
        except A.AccountsError as e:
            t = str(e)
            raise Failed(t.split(":", 1)[0], t.split(":", 1)[-1].strip())
        expires, last, mn, mx, warn, inactive = (int(x) for x in r)
        return {"expires": expires, "last_change": last, "min": mn, "max": mx, "warn": warn, "inactive": inactive,
                "never_expires": mx < 0 or mx >= 99999, "cannot_change": mn >= 99999,
                "must_change": last == 0}

    def set_expiry(self, login, never_expires=None, cannot_change=None, current=None):
        st = self.state()
        u = self._user(st, login)
        if never_expires is False:
            self._check(rules.force_change(st, u))
        cur = current or (None if self.plan else self.get_expiry(login, interactive=True))
        cur = cur or {"min": 0, "max": -1, "warn": 7, "inactive": -1}
        mn = (99999 if cannot_change else 0) if cannot_change is not None else cur["min"]
        mx = (-1 if never_expires else 42) if never_expires is not None else cur["max"]
        warn = cur["warn"] if cur["warn"] >= 0 else 7
        return self._run("expiry", login, [Call(("user", login), "SetPasswordExpirationPolicy", "(xxxx)",
                                                [mn, mx, warn, cur["inactive"]])],
                         undo={"undo": {"verb": "set_expiry_raw", "args": [login, cur["min"], cur["max"], cur["warn"],
                                                                          cur["inactive"]]},
                               "before": [cur["min"], cur["max"]], "after": [mn, mx]})

    def set_expiry_raw(self, login, mn, mx, warn, inactive):
        st = self.state()
        u = self._user(st, login)
        if 0 <= mx < 99999:
            self._check(rules.force_change(st, u))
        return self._run("expiry", login, [Call(("user", login), "SetPasswordExpirationPolicy", "(xxxx)",
                                                [int(mn), int(mx), int(warn), int(inactive)])])

    def set_autologin(self, login):
        """login = an account to sign in automatically, or None/"" = ask for a password at start."""
        st = self.state()
        eff = AL.effective()
        before = eff["user"] or ""
        if login:
            u = self._user(st, login)
            self._check(rules.autologin(st, u, True))
            calls = [Call(("user", login), "SetAutomaticLogin", "(b)", [True])]
        else:
            ok, why = AL.can_turn_off()
            if not ok:
                raise Refused(why)
            on = [x.name for x in st.users if x.autologin]
            if before and before not in on and st.user(before) is not None:
                on.append(before)
            if not on:
                return Result("autologin", None, [], planned=self.plan, note="Automatic sign-in is already off.")
            calls = [Call(("user", n), "SetAutomaticLogin", "(b)", [False]) for n in on]
        return self._run("autologin", login or "-", calls,
                         undo={"undo": {"verb": "set_autologin", "args": [before or None]},
                               "before": before, "after": login or ""})

    # ------------------------------------------------------------------ helper (stage 2)
    def _need_helper(self, verdict):
        self._check(verdict)

    def set_members(self, group, add=(), remove=()):
        st = self.state()
        hi = self.helper_installed()
        for name in list(add) + list(remove):
            u = self._user(st, name)
            self._check(rules.group_member(st, u, group, name in add, hi))
        return self._run("members", group, [Call(("helper",), "SetMembers", "(sasas)", [group, list(add), list(remove)])],
                         undo={"undo": {"verb": "set_members", "args": [group, list(remove), list(add)]},
                               "before": {"removed": list(remove)}, "after": {"added": list(add)}})

    def create_group(self, name, description=""):
        st = self.state()
        self._check(rules.group_create(st, self.helper_installed()))
        p = names.group_problem(name, [g.name for g in st.groups], [u.name for u in st.users])
        if p:
            raise Refused(p)
        return self._run("group-create", name, [Call(("helper",), "CreateGroup", "(ss)", [name, description or ""])])

    def delete_group(self, name):
        st = self.state()
        self._check(rules.group_delete(st, name, self.helper_installed()))
        return self._run("group-delete", name, [Call(("helper",), "DeleteGroup", "(s)", [name])])

    def rename_group(self, name, new):
        st = self.state()
        self._check(rules.group_rename(st, name, self.helper_installed()))
        p = names.group_problem(new, [g.name for g in st.groups if g.name != name], [])
        if p:
            raise Refused(p)
        return self._run("group-rename", name, [Call(("helper",), "RenameGroup", "(ss)", [name, new])],
                         undo={"undo": {"verb": "rename_group", "args": [new, name]}, "before": name, "after": new})

    def set_description(self, kind, name, text):
        if not self.helper_installed():
            raise Refused("Descriptions " + rules.HELPER_NEEDED + ".")
        if len(text) > 200 or any(ord(c) < 32 for c in text):
            raise Refused("A description is one line of at most 200 characters.")
        return self._run("description", name, [Call(("helper",), "SetDescription", "(sss)", [kind, name, text])])

    def must_change(self, login, on):
        st = self.state()
        u = self._user(st, login)
        self._check(rules.must_change(st, u, self.helper_installed()))
        return self._run("must-change", login, [Call(("helper",), "ExpirePassword", "(sb)", [login, bool(on)])])

    # ------------------------------------------------------------------ undo
    def undo(self, entry_id):
        if not self.plan:
            why = self.gate()
            if why:
                raise Refused(why)
        entries = read_journal()
        for e in entries:
            if e.get("id") == entry_id:
                if e.get("undone"):
                    raise Refused("Change %d was already undone." % entry_id)
                u = e.get("undo") or {}
                fn = getattr(self, u.get("verb", ""), None)
                if fn is None:
                    raise Refused("Change %d can't be undone." % entry_id)
                r = fn(*u.get("args", []))
                if not self.plan:
                    entries = read_journal()
                    for x in entries:
                        if x.get("id") == entry_id:
                            x["undone"] = True
                    _write_journal(entries)
                return r
        raise Refused("There is no change %d (see --changes)." % entry_id)
