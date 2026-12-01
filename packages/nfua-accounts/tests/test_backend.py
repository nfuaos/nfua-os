#!/usr/bin/env python3
"""Backend tests (no screen): hashing, names, autologin, the read model, the gate, the hard blocks
and every change verb against the stand-in AccountsService on a PRIVATE bus (tests/sandbox.py).
Never the real system bus, /etc/passwd, /etc/shadow, /etc/lightdm or the keyring."""

import ast
import glob
import json
import os
import pwd
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds the library)
try:
    from nfua_common.testing import require_harness
    require_harness()
except ImportError:
    if not os.environ.get("NFUA_HARNESS"):
        sys.exit("run through tests/all.sh")
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("nfua-accounts backend")
WORK = tempfile.mkdtemp(prefix="nfua-acc-test-")
REAL = {"passwd": os.stat("/etc/passwd").st_mtime_ns, "group": os.stat("/etc/group").st_mtime_ns,
        "lightdm": os.stat("/etc/lightdm/lightdm.conf").st_mtime_ns if os.path.exists("/etc/lightdm/lightdm.conf") else 0,
        "face": os.stat(os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".face")).st_mtime_ns
        if os.path.exists(os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".face")) else 0}

import hashing  # noqa: E402
import names  # noqa: E402


def test_hashing():
    h = hashing.make_hash("correct horse")
    t.ok(h.startswith("$y$"), "yescrypt hash", h[:4])
    t.ok(hashing.verify("correct horse", h), "the hash verifies")
    t.ok(not hashing.verify("wrong", h), "a wrong password does not verify")
    t.ok(hashing.make_hash("correct horse") != h, "a new salt every time")
    t.ok(hashing.make_hash("пароль ї") .startswith("$y$"), "non-ASCII passwords hash")
    t.raises(hashing.HashError, lambda: hashing.make_hash(""), "an empty password has no hash")
    t.raises(hashing.HashError, lambda: hashing.make_hash("a\0b"), "NUL refused")
    t.eq(hashing.describe(h), "yescrypt hash", "describe never shows the hash")


def test_names():
    t.eq(names.transliterate("Олена"), "olena", "Олена -> olena")
    t.eq(names.transliterate("Юрій"), "yurii", "Юрій -> yurii")
    t.eq(names.transliterate("Євген"), "yevhen", "Євген -> yevhen")
    t.eq(names.transliterate("Згорани"), "zghorany", "Згорани -> zghorany")
    t.eq(names.transliterate("Щастя"), "shchastia", "Щастя -> shchastia")
    t.eq(names.login_from("Олена Петренко"), "olena", "login from the first word")
    t.eq(names.login_from("Anna", ["anna"]), "anna2", "a taken name gets a number")
    t.eq(names.login_from("Root"), "root1", "a reserved name is avoided")
    t.eq(names.login_from("123"), "user", "digits only -> user")
    t.eq(names.problem("olena", ["alice"]), None, "olena is fine")
    t.ok(names.problem("Olena") is not None, "capital letters refused")
    t.ok(names.problem("1abc") is not None, "a digit first refused")
    t.ok(names.problem("alice", ["alice"]) is not None, "an existing account refused")
    t.ok(names.problem("sudo") is not None, "a reserved name refused")
    t.ok(names.problem("empower") is not None, "empower is reserved and refused")
    t.eq(names.login_from("Empower"), "empower1", "reserved empower avoided for generated login")
    t.ok(names.problem("lpadmin", [], ["lpadmin"]) is not None, "an existing group name refused")
    t.ok(names.problem("a" * 33) is not None, "33 characters refused")
    t.ok(names.problem("olena\n") is not None, "X-3: trailing newline in sign-in name refused")
    t.ok(names.group_problem("gamers\n") is not None, "X-3: trailing newline in group name refused")
    t.ok(names.display_problem("Anna: K") is not None, "':' refused in a display name")
    t.eq(names.display_problem("Олена Петренко"), None, "Cyrillic display name fine")


def _cpl_note():
    """cpl.NEW_ACCOUNT_NOTE read from the source (cpl imports Qt)."""
    src = open(os.path.join(ROOT, "cpl.py"), encoding="utf-8").read()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Assign) and any(getattr(x, "id", "") == "NEW_ACCOUNT_NOTE" for x in node.targets):
            return ast.literal_eval(node.value)
    return ""


cpl_note = None


def main():
    global cpl_note
    cpl_note = _cpl_note()
    t.section(test_hashing, "hashing")
    t.section(test_names, "names")
    from sandbox import Sandbox
    sb = Sandbox(WORK)
    try:
        import accounts as A
        import autologin as AL
        import changes as C
        import rules
        bus = A.Bus()

        def section_read():
            t.ok(bus.stand_in, "the private bus is the stand-in")
            t.ok(not A.is_real_bus(bus.address), "not the real system bus")
            st = A.read_state(bus)
            t.eq(st.errors, [], "read without errors")
            t.eq([u.name for u in st.users], ["alice"], "one account")
            t.ok(st.me is not None and st.me.name == "alice" and st.me.admin and st.me.signed_in, "alice: me, admin, signed in")
            t.ok("sudo" in st.me.groups and "lpadmin" in st.me.groups, "alice's groups read", st.me.groups)
            g = st.group("sudo")
            t.ok(g is not None and g.builtin and "alice" in g.members, "sudo group")
            shown = [x.name for x in A.interesting_groups(st.groups)]
            t.ok("alice" not in shown and "messagebus" not in shown and "sudo" in shown, "personal/daemon groups hidden",
                 shown)
            t.ok("alice" in [x.name for x in A.interesting_groups(st.groups, True)], "Show all groups shows them")

        def section_autologin():
            e = AL.effective()
            t.eq(e["user"], "alice", "effective autologin from 50-local.conf")
            t.eq(len(AL.blockers()), 1, "50-local.conf is a blocker")
            t.ok("sed -i" in AL.migration_command() and "50-local.conf" in AL.migration_command(), "migration command")
            ok, why = AL.can_turn_off()
            t.ok(not ok and "terminal" in why, "can't turn off while 50-local.conf sets it")

        def section_gate():
            t.eq(C.gate(bus), None, "changes allowed on the stand-in")
            os.environ["NFUA_ACCOUNTS_READONLY"] = "1"
            t.ok(C.gate(bus) is not None, "read-only variable refuses")
            del os.environ["NFUA_ACCOUNTS_READONLY"]
            real = A.Bus(A.REAL_SYSTEM_BUS[0])
            why = C.gate(real)
            t.ok(why is not None, "the real system bus is refused in a test", why)
            t.ok(real._conn is None, "the gate did not even connect to the real system bus")
            t.ok(C.automation_in_tree(), "this test runs below an automation session (parents carry CLAUDE*)")
            fp = os.path.join(sb.sb, "fakeproc-changes")
            def mkp(pid, ppid, env=b"PATH=/bin\0"):
                d = os.path.join(fp, str(pid)); os.makedirs(d, exist_ok=True)
                open(os.path.join(d, "environ"), "wb").write(env)
                open(os.path.join(d, "stat"), "wb").write(b"%d (sh) S %d 0 0" % (pid, ppid))
            mkp(10, 1, b"PATH=/bin\0")
            t.eq(C.automation_in_tree(10, proc=fp), False, "changes.automation_in_tree: clean tree -> False")
            mkp(11, 10, b"ANTIGRAVITY_AGENT=1\0")
            t.eq(C.automation_in_tree(11, proc=fp), True, "changes.automation_in_tree: ANTIGRAVITY_* -> True")
            t.eq(C.automation_in_tree(0, proc=fp), True, "changes.automation_in_tree: pid=0 fails closed")
            t.eq(C.automation_in_tree(-5, proc=fp), True, "changes.automation_in_tree: pid=-5 fails closed")
            mkp(12, 13); mkp(13, 12)
            t.eq(C.automation_in_tree(12, proc=fp), True, "changes.automation_in_tree: cycle fails closed")
            mkp(14, 0)
            t.eq(C.automation_in_tree(14, proc=fp), True, "changes.automation_in_tree: ppid=0 fails closed")
            for p in range(200, 270):
                mkp(p, p - 1 if p > 200 else 1)
            t.eq(C.automation_in_tree(269, proc=fp), True, "changes.automation_in_tree: depth >= 64 fails closed")
            mkp(15, 1)
            os.chmod(os.path.join(fp, "15", "environ"), 0)
            try:
                t.eq(C.automation_in_tree(15, proc=fp), True, "changes.automation_in_tree: own-uid unreadable environ fails closed")
            finally:
                os.chmod(os.path.join(fp, "15", "environ"), 0o600)

        def section_rules():
            sb.add_user("anna", 1001, "Anna", admin=False)
            sb.add_user("bob", 1002, "Bob", admin=False, signed_in=True)
            st = A.read_state(bus)
            me, anna, bob = st.user("alice"), st.user("anna"), st.user("bob")
            t.ok(not rules.delete(st, me, True), "delete the signed-in account: blocked")
            t.ok(not rules.delete(st, bob, True) and "Sign out of Bob first" in rules.delete(st, bob, True).reason,
                 "delete a signed-in other account: 'Sign out of Bob first'")
            t.ok(not rules.rename(st, bob), "rename a signed-in account: blocked")
            v = rules.delete(st, anna, True)
            t.ok(v.ok and v.level == "typed" and v.typed == "anna", "Delete Files: typed name")
            t.eq(rules.delete(st, anna, False).level, "red", "leave the files: red warning")
            t.ok(not rules.keep_files(st, anna, False).ok, "Keep Files without the helper: greyed")
            t.ok("install.py" in rules.keep_files(st, anna, False).reason, "says: needs the accounts helper (install.py)")
            t.ok(not rules.set_type(st, me, A.STANDARD), "the last administrator can't become standard")
            t.ok(not rules.set_locked(st, me, True), "disable the signed-in account: blocked")
            t.ok(not rules.force_change(st, me), "force a password change on alice: blocked")
            t.eq(rules.set_type(st, anna, A.ADMINISTRATOR).level, "typed", "make an administrator: typed name")
            t.eq(rules.password(st, me).level, "red", "own password: red warning + confirm")
            t.ok("keyring keeps its own password" in rules.password(st, me).warning, "own password: the keyring sentence")
            # X2: no brand names, no file of one PC in the warnings
            texts = [rules.KEYRING_TEXT, rules.password(st, me).warning, rules.password(st, me, empty=True).warning,
                     rules.rename(st, anna).warning or ""]
            texts += [cpl_note]
            bad = [w for w in ("Chrome", "Claude", "Windows", "antigravity") if any(w in x for x in texts)]
            t.eq(bad, [], "warnings and notes: no brand / PC-specific words")
            t.eq(rules.password(st, anna, empty=True, admin_after=True).level, "red", "empty password on an admin: red")
            auto_v = rules.autologin(st, anna, True)
            t.eq(auto_v.level, "red", "automatic sign-in: red")
            t.ok("local app keyring" in auto_v.warning and "unlocked" in auto_v.warning,
                 "automatic sign-in warning: includes keyring unlock honesty note")
            t.ok(not rules.group_member(st, anna, "lpadmin", True, False), "group edit without the helper: greyed")
            t.ok(not rules.group_delete(st, "sudo", True), "built-in group can't be deleted")

        def section_changes():
            ch = C.Changes(bus)
            sb.clear_calls()
            r = ch.create("Олена Петренко", "olena", A.STANDARD, "s3cret-pass", "my hint")
            calls = sb.calls()
            t.ok(len(calls) == 2 and calls[0].startswith("CreateUser olena") and "yescrypt hash" in calls[1],
                 "create: CreateUser then SetPassword with a yescrypt hash", calls)
            db = sb.db()
            t.ok(hashing.verify("s3cret-pass", db["users"]["olena"]["hash"]), "the stand-in got the right hash")
            t.eq(db["users"]["olena"]["real_name"], "Олена Петренко", "display name kept")
            t.ok(not db["users"]["olena"]["locked"], "the new account is usable (not locked)")
            sb.clear_calls()
            ch.create("Kid", "kid", A.STANDARD, None)
            t.ok(any(c.startswith("SetPasswordMode kid (2,)") for c in sb.calls()), "no password: SetPasswordMode 2")
            t.raises(C.Refused, lambda: ch.create("Olena", "olena", A.STANDARD, "x"), "an existing sign-in name refused")
            # own password
            sb.clear_calls()
            ch.set_password("alice", "new-own-pass", "")
            c = sb.calls()
            t.ok(len(c) == 1 and c[0].startswith("SetPassword alice") and "action=change-own-password" in c[0],
                 "own password: SetPassword, polkit change-own-password (no passwd, no PAM)", c)
            # other password, denied
            sb.set_polkit("deny")
            before = sb.db()["users"]["anna"]["hash"]
            try:
                ch.set_password("anna", "x1")
                t.ok(False, "denied call raises")
            except C.Failed as e:
                t.eq(e.kind, "NotAuthorized", "polkit 'no': NotAuthorized")
            t.eq(sb.db()["users"]["anna"]["hash"], before, "nothing changed after 'no'")
            sb.set_polkit("allow")
            ch.set_password("anna", "x1")
            t.ok(hashing.verify("x1", sb.db()["users"]["anna"]["hash"]), "reset anna's password")
            # name, type, lock, undo
            r = ch.set_real_name("anna", "Anna K")
            t.eq(sb.db()["users"]["anna"]["real_name"], "Anna K", "display name changed")
            t.ok(r.undo_id is not None, "an undo entry kept")
            ch.undo(r.undo_id)
            t.eq(sb.db()["users"]["anna"]["real_name"], "Anna", "undo puts the old name back")
            t.raises(C.Refused, lambda: ch.undo(r.undo_id), "an undone change can't be undone twice")
            ch.set_account_type("anna", A.ADMINISTRATOR)
            t.ok("anna" in sb.db()["groups"]["sudo"]["members"], "anna is an administrator (sudo)")
            ch.set_account_type("alice", A.STANDARD)
            t.ok("alice" not in sb.db()["groups"]["sudo"]["members"], "alice standard while anna is admin (allowed)")
            t.raises(C.Refused, lambda: ch.set_account_type("anna", A.STANDARD), "now anna is the last admin: refused")
            ch.set_account_type("alice", A.ADMINISTRATOR)
            ch.set_locked("anna", True)
            t.ok(sb.db()["users"]["anna"]["locked"], "anna disabled")
            t.raises(C.Refused, lambda: ch.set_locked("alice", True), "disable alice: refused")
            ch.set_locked("anna", False)
            # rename
            ch.set_user_name("kid", "kiddo")
            t.ok("kiddo" in sb.db()["users"] and "kid" not in sb.db()["users"], "rename kid -> kiddo")
            t.raises(C.Refused, lambda: ch.set_user_name("bob", "robert"), "rename a signed-in account: refused")
            t.raises(C.Refused, lambda: ch.set_user_name("anna", "Bad Name"), "a bad new name: refused")
            # expiry
            sb.clear_calls()
            ch.set_expiry("anna", never_expires=False)
            t.eq(sb.db()["users"]["anna"]["max"], 42, "password expires (42 days)")
            ch.set_expiry("anna", never_expires=True)
            t.eq(sb.db()["users"]["anna"]["max"], -1, "password never expires")
            t.raises(C.Refused, lambda: ch.set_expiry("alice", never_expires=False), "expiry on alice: refused")
            exp = ch.get_expiry("anna", interactive=False)
            t.ok(exp["never_expires"], "expiry read back (kept polkit grant)")

        def section_picture():
            ch = C.Changes(bus)
            pic = os.path.join(WORK, "pic.png")
            with open(pic, "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\nfake")
            ch.set_picture("alice", pic)
            face = os.path.join(os.environ["HOME"], ".face")
            t.ok(os.path.isfile(face) and open(face, "rb").read().endswith(b"fake"), "own picture: ~/.face in the test HOME")
            t.ok(sb.db()["users"]["alice"]["icon"].endswith("/icons/alice"), "own picture: SetIconFile")
            ch.set_picture("anna", pic)
            t.ok(sb.db()["users"]["anna"]["icon"].endswith("/icons/anna"), "other picture: SetIconFile")

        def section_autologin_change():
            ch = C.Changes(bus)
            t.raises(C.Refused, lambda: ch.set_autologin(None), "turn off: refused while 50-local.conf sets it")
            ch.set_autologin("anna")
            t.eq(AL.effective()["user"], "anna", "lightdm.conf wins: anna signs in automatically")
            os.remove(os.path.join(os.environ["NFUA_ACCOUNTS_LIGHTDM_DIR"], "lightdm.conf.d", "50-local.conf"))
            ch.set_autologin(None)
            t.eq(AL.effective()["user"], "", "after the migration: turned off")

        def swap(old, new):
            """What a background refresh may bring: OLD is gone and NEW is renamed to OLD's name (a different
            account, a different user number, under the name the user typed)."""
            db = sb.db()
            del db["users"][old]
            db["users"][old] = db["users"].pop(new)
            db["groups"].pop(old, None)
            db["groups"][old] = db["groups"].pop(new)
            sb.put_db(db)
            sb._refresh()

        def section_target_swap():
            """E3: a confirmation is bound to the account (name AND user number) it was given for."""
            sb.add_user("carl", 1010, "Carl")
            sb.add_user("dina", 1011, "Dina")
            st = A.read_state(bus)
            carl = st.user("carl")
            v = rules.delete(st, carl, True)
            t.eq((v.level, v.typed, v.target), ("typed", "carl", [("carl", 1010)]),
                 "the typed delete warning names carl and his user number")
            t.eq(rules.confirm_problem(st, v, "carl"), None, "confirmed against the same state: fine")
            t.ok("Type carl" in (rules.confirm_problem(st, v, "carl2") or ""), "a wrong typed name: refused")
            for w in (rules.delete(st, carl, False), rules.keep_files(st, carl, True), rules.rename(st, carl),
                      rules.set_type(st, carl, A.ADMINISTRATOR), rules.password(st, carl),
                      rules.autologin(st, carl, True)):
                t.eq(w.target, [("carl", 1010)], "every warning about carl is bound to him (%s)" % w.level)
            dina_home = sb.db()["users"]["dina"]["home"]
            swap("carl", "dina")                     # the background refresh: "carl" is now uid 1011
            st2 = A.read_state(bus)
            t.eq(st2.user("carl").uid, 1011, "after the swap the name carl means another account")
            why = rules.confirm_problem(st2, v, "carl")
            t.ok(why and "no longer the account you confirmed" in why, "the same typed name, a new account: refused",
                 why)
            ch = C.Changes(bus)
            sb.clear_calls()
            with ch.expecting(v.target):
                t.raises(C.Refused, lambda: ch.delete("carl", "delete"),
                         "the change's own fresh read refuses the swapped account")
            t.ok("carl" in sb.db()["users"] and sb.db()["users"]["carl"]["uid"] == 1011 and os.path.isdir(dina_home),
                 "the other account and its files are untouched")
            t.eq([c for c in sb.calls() if c.startswith("DeleteUser")], [], "no DeleteUser was sent")
            with ch.expecting([("carl", 1011)]):
                ch.set_real_name("carl", "Carl Two")      # the account as it is now: allowed
            t.eq(sb.db()["users"]["carl"]["real_name"], "Carl Two", "bound to the current account: the change runs")
            with ch.expecting([("ghost", 4242)]):
                t.raises(C.Refused, lambda: ch.set_real_name("carl", "x"), "a confirmed account that is gone: refused")
            # a name that must still be free; the binding is checked once (the later steps see the change's effects)
            sb.add_user("newbie", 1012, "Newbie")
            with ch.expecting(rules.create("Newbie", "newbie", True, False).target):
                t.raises(C.Refused, lambda: ch.create("Newbie", "newbie", A.ADMINISTRATOR, "pw-n"),
                         "create: the name was taken while the warning was open: refused")
            with ch.expecting([("fresh", None)]):
                ch.create("Fresh", "fresh", A.STANDARD, "pw-f")
                ch.set_locked("fresh", True)
            t.ok("fresh" in sb.db()["users"] and sb.db()["users"]["fresh"]["locked"],
                 "create, then a second step on the new account: the binding is checked once")
            t.eq(getattr(ch._local, "expect", None), None, "the binding ends with the change")
            for n in ("carl", "newbie", "fresh"):
                ch.delete(n, "delete")

        def section_delete():
            ch = C.Changes(bus)
            home = sb.db()["users"]["olena"]["home"]
            ch.delete("olena", "delete")
            t.ok("olena" not in sb.db()["users"] and not os.path.exists(home), "Delete Files: account and home gone")
            home = sb.db()["users"]["kiddo"]["home"]
            ch.delete("kiddo", "leave")
            t.ok("kiddo" not in sb.db()["users"] and os.path.exists(home), "leave the files: home left in place")
            t.raises(C.Refused, lambda: ch.delete("anna", "keep"), "Keep Files without the helper: refused")
            t.raises(C.Refused, lambda: ch.delete("alice", "delete"), "delete alice: refused")
            t.raises(C.Refused, lambda: ch.delete("bob", "delete"), "delete signed-in bob: refused")

        def section_plan_and_log():
            ch = C.Changes(bus, plan=True)
            sb.clear_calls()
            r = ch.create("Zed", "zed", A.STANDARD, "pw")
            t.ok(r.planned and sb.calls() == [], "plan mode sends nothing")
            log = open(os.path.join(C.config_dir(), "changes.log")).read()
            t.ok("s3cret" not in log and "new-own-pass" not in log and "$y$" not in log and "my hint" not in log,
                 "the change log has no password, hash or hint text")
            t.ok(C.config_dir().startswith(WORK), "the log is in the test HOME")

        def section_cli():
            env = dict(os.environ)
            p = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--list", "--json"], env=env,
                               capture_output=True, text=True, timeout=30)
            t.eq(p.returncode, 0, "--list --json exit 0", p.stderr[-300:])
            d = json.loads(p.stdout)
            t.ok({"users", "groups", "autologin", "helper_installed", "read_only"} <= set(d), "--list --json fields")
            t.ok(not d["read_only"], "stand-in: not read-only")
            p = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--plan", "delete", "alice"], env=env,
                               capture_output=True, text=True, timeout=30)
            t.eq(p.returncode, 1, "--plan delete alice: refused (exit 1)")
            p = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--plan", "type", "anna", "administrator"],
                               env=env, capture_output=True, text=True, timeout=30)
            t.ok(p.returncode == 0 and '"planned": true' in p.stdout, "--plan type: planned only", p.stdout[-300:])
            env2 = dict(env, DBUS_SYSTEM_BUS_ADDRESS=A.REAL_SYSTEM_BUS[0])
            p = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--autologin", "off", "--yes"],
                               env=env2, capture_output=True, text=True, timeout=30)
            t.ok(p.returncode == 1 and "harness" in p.stderr.lower(),
                 "--autologin off aimed at the real bus inside the harness: refused before any read", p.stderr[-300:])
            p = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--undo", "1", "--yes"],
                               env=env2, capture_output=True, text=True, timeout=30)
            t.ok(p.returncode == 1 and "harness" in p.stderr.lower(), "--undo aimed at the real bus: refused",
                 p.stderr[-300:])

        for fn in (section_read, section_autologin, section_gate, section_rules, section_changes, section_picture,
                   section_autologin_change, section_target_swap, section_delete, section_plan_and_log, section_cli):
            t.section(fn)
    finally:
        sb.stop()

    def section_static():
        """Never passwd / chpasswd / PAM chauthtok / keyring-autounlock / sudo / pkexec run by the program
        (docstrings and plain group names like "sudo" may appear; started programs may not be these)."""
        bad = []
        runners = {"run", "Popen", "call", "check_call", "check_output", "execv", "execvp", "execvpe", "launch",
                   "spawn", "startDetached", "start"}
        for f in sorted(glob.glob(os.path.join(ROOT, "*.py"))):
            tree = ast.parse(open(f).read())
            docs = set()
            for node in ast.walk(tree):
                if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body and \
                        isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant):
                    docs.add(id(node.body[0].value))
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                    for word in ("/usr/bin/passwd", "chpasswd", "pam_chauthtok", "keyring-autounlock", "pkexec"):
                        if word in node.value:
                            bad.append("%s: %r" % (os.path.basename(f), node.value[:60]))
                if isinstance(node, ast.Call):
                    fn = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
                    if fn in runners:
                        for a in ast.walk(node):
                            if isinstance(a, ast.Constant) and isinstance(a.value, str) and \
                                    os.path.basename(a.value) in ("passwd", "sudo", "chpasswd", "usermod", "useradd",
                                                                  "userdel", "gpasswd", "chage", "pkexec", "su"):
                                if os.path.basename(f) == "install.py" and a.value == "sudo":
                                    continue        # the installer the USER runs in a terminal may use sudo
                                bad.append("%s: runs %r" % (os.path.basename(f), a.value))
        t.eq(bad, [], "no passwd / chpasswd / chauthtok / keyring-autounlock / sudo / pkexec run by the program")
        src = "".join(open(f).read() for f in glob.glob(os.path.join(ROOT, "*.py")))
        t.ok("shell=True" not in src and "os.system" not in src, "no shell")

    t.section(section_static)
    after = {"passwd": os.stat("/etc/passwd").st_mtime_ns, "group": os.stat("/etc/group").st_mtime_ns,
             "lightdm": REAL["lightdm"] and os.stat("/etc/lightdm/lightdm.conf").st_mtime_ns,
             "face": REAL["face"] and os.stat(os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".face")).st_mtime_ns}
    t.eq(after, REAL, "the real passwd, group, lightdm.conf and ~/.face are untouched")
    import shutil
    shutil.rmtree(WORK, ignore_errors=True)
    return t.finish()


if __name__ == "__main__":
    sys.exit(main())
