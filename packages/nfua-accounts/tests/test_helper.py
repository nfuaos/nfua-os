#!/usr/bin/env python3
"""The REAL stage 2 helper code (helper/accounts_helper.py) on a private bus with the stand-in polkit and
stand-in group tools (tests/helper_main.py, tests/fakedb.py): groups, members, descriptions, must-change,
Keep Files, the hard blocks repeated in the helper, polkit no / cancel / keep, the CLAUDE* gate, the log,
and the same through changes.py. Never root, never /etc, never the real system bus."""

import ast
import json
import os
import pwd
import subprocess
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
OLD_PREFIX = "org.win10shell"       # the retired names (checked to be gone)
sys.path[:0] = [ROOT, HERE]
import wire  # noqa: E402,F401  (finds the library)
try:
    from nfua_common.testing import require_harness
    require_harness()
except ImportError:
    if not os.environ.get("NFUA_HARNESS"):
        sys.exit("run through tests/all.sh")
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("nfua-accounts helper")
WORK = tempfile.mkdtemp(prefix="nfua-acc-helper-")
REAL = {f: os.stat(f).st_mtime_ns for f in ("/etc/passwd", "/etc/group")}


def main():
    from sandbox import Sandbox
    sb = Sandbox(WORK, helper=True)
    try:
        import accounts as A
        import changes as C
        import helperclient
        from gi.repository import GLib
        bus = A.Bus()
        sb.add_user("anna", 1001, "Anna")
        sb.add_user("bob", 1002, "Bob", signed_in=True)
        H = (helperclient.NAME, helperclient.PATH, helperclient.IFACE)

        def call(method, sig=None, args=(), reply=None):
            return bus.call(*H, method, GLib.Variant(sig, tuple(args)) if sig else None, reply, interactive=True,
                            timeout=30000)

        def err(method, sig, args):
            try:
                call(method, sig, args)
                return None
            except A.AccountsError as e:
                return str(e)

        def section_basic():
            t.ok(helperclient.installed(bus), "the helper is found on the bus")
            t.eq(helperclient.descriptions(bus), {"users": {}, "groups": {}}, "GetDescriptions: empty at first")
            call("CreateGroup", "(ss)", ["gamers", "Game players"])
            db = sb.db()
            t.ok("gamers" in db["groups"], "CreateGroup: groupadd ran (stand-in)")
            t.eq(helperclient.descriptions(bus)["groups"].get("gamers"), "Game players", "description stored")
            t.ok("Invalid" in (err("CreateGroup", "(ss)", ["gamers", ""]) or ""), "an existing group: Invalid")
            t.ok("Invalid" in (err("CreateGroup", "(ss)", ["Bad Name", ""]) or ""), "a bad name: Invalid")
            t.ok("Invalid" in (err("CreateGroup", "(ss)", ["anna", ""]) or ""), "a user's name: Invalid")
            call("SetMembers", "(sasas)", ["gamers", ["anna", "alice"], []])
            t.eq(sorted(sb.db()["groups"]["gamers"]["members"]), ["alice", "anna"], "SetMembers add")
            call("SetMembers", "(sasas)", ["gamers", [], ["alice"]])
            t.eq(sb.db()["groups"]["gamers"]["members"], ["anna"], "SetMembers remove")
            t.ok("Invalid" in (err("SetMembers", "(sasas)", ["gamers", ["nobody"], []]) or ""), "an unknown user: Invalid")
            call("RenameGroup", "(ss)", ["gamers", "players"])
            t.ok("players" in sb.db()["groups"] and "gamers" not in sb.db()["groups"], "RenameGroup")
            call("DeleteGroup", "(s)", ["players"])
            t.ok("players" not in sb.db()["groups"], "DeleteGroup")
            for g in ("sudo", "adm", "users"):
                t.ok("built-in" in (err("DeleteGroup", "(s)", [g]) or ""), "built-in %s can't be deleted" % g)
            t.ok("built-in" in (err("RenameGroup", "(ss)", ["lpadmin", "printers"]) or ""), "built-in can't be renamed")
            t.ok("primary group" in (err("DeleteGroup", "(s)", ["anna"]) or ""), "a user's primary group can't go")
            t.ok("personal group" in (err("RenameGroup", "(ss)", ["anna", "annas"]) or "") or
                 "built-in" in (err("RenameGroup", "(ss)", ["anna", "annas"]) or ""), "a personal group can't be renamed")

        def section_admins():
            t.ok("last administrator" in (err("SetMembers", "(sasas)", ["sudo", [], ["alice"]]) or ""),
                 "never the last administrator out of sudo")
            call("SetMembers", "(sasas)", ["sudo", ["anna"], []])
            call("SetMembers", "(sasas)", ["sudo", [], ["anna"]])
            t.ok("anna" not in sb.db()["groups"]["sudo"]["members"], "another admin can come and go")

        def section_flags():
            t.ok("own account" in (err("ExpirePassword", "(sb)", ["alice", True]) or ""), "must-change: never the caller")
            conf = os.path.join(sb.sb, "lightdm", "lightdm.conf")
            before = open(conf).read()
            with open(conf, "w") as f:
                f.write("[Seat:*]\nautologin-user=anna\n")
            t.ok("signs in automatically" in (err("ExpirePassword", "(sb)", ["anna", True]) or ""),
                 "must-change: the automatic sign-in account is refused")
            with open(conf, "w") as f:
                f.write(before)
            call("ExpirePassword", "(sb)", ["anna", True])
            t.eq(sb.db()["users"]["anna"]["last_change"], 0, "must-change on anna: chage -d 0")
            call("ExpirePassword", "(sb)", ["anna", False])
            t.eq(sb.db()["users"]["anna"]["last_change"], 20000, "must-change off: chage -d today")
            call("SetDescription", "(sss)", ["user", "anna", "Kitchen PC user"])
            t.eq(helperclient.descriptions(bus)["users"].get("anna"), "Kitchen PC user", "user description")
            t.ok("Invalid" in (err("SetDescription", "(sss)", ["user", "anna", "two\nlines"]) or ""), "one line only")

        def section_keep():
            sb.clear_calls()
            dest = call("KeepFiles", "(ss)", ["anna", "alice"], "(s)")[0]
            alice_home = sb.db()["users"]["alice"]["home"]
            t.eq(dest, os.path.join(alice_home, "Desktop", "Anna's files"), "KeepFiles: Desktop/Anna's files")
            t.ok(os.path.isfile(os.path.join(dest, "notes.txt")), "KeepFiles: the files are there")
            t.eq(oct(os.stat(dest).st_mode & 0o777), "0o700", "KeepFiles: final folder stays 0700")
            t.ok(sum("keep-files" in c for c in sb.calls()) == 1, "keep-files asked polkit")
            dest2 = call("KeepFiles", "(ss)", ["anna", "alice"], "(s)")[0]
            t.ok(dest2.endswith("Anna's files (2)"), "a second copy gets (2)")
            t.ok(sum("keep-files" in c for c in sb.calls()) == 2, "keep-files asks every time (auth_admin)")
            t.ok("account asking" in (err("KeepFiles", "(ss)", ["anna", "bob"]) or ""), "only the caller's desktop")
            t.ok(not [n for n in os.listdir(os.path.join(alice_home, "Desktop"))
                      if n.startswith((".nfua-accounts-keep", ".nfua-keep-stage-"))],
                 "no half copy or staging folder left")

        def section_keep_links():
            """Root never follows a link the caller (or the deleted account) controls."""
            alice_home = sb.db()["users"]["alice"]["home"]
            desk = os.path.join(alice_home, "Desktop")
            outside = os.path.join(WORK, "outside")
            os.makedirs(outside, exist_ok=True)
            # 1. Desktop is a link before the call
            os.rename(desk, desk + ".real")
            os.symlink(outside, desk)
            e = err("KeepFiles", "(ss)", ["anna", "alice"])
            t.ok(e is not None and "not a plain folder" in e, "Desktop as a link to elsewhere: refused", e)
            t.eq(os.listdir(outside), [], "nothing written through the link")
            os.remove(desk)
            os.rename(desk + ".real", desk)
            # 2. Desktop swapped for a link AFTER the helper opened and checked it
            with open(os.path.join(sb.sb, "swap-desktop"), "w") as f:
                f.write(outside)
            before = set(os.listdir(desk))
            dest = call("KeepFiles", "(ss)", ["anna", "alice"], "(s)")[0]
            t.ok(os.path.islink(desk), "the swap happened during the call (Desktop is now a link)")
            t.eq(os.listdir(outside), [], "swapped after the check: nothing written where the link points")
            new = set(os.listdir(desk + ".real")) - before
            t.ok(len(new) == 1 and os.path.isfile(os.path.join(desk + ".real", list(new)[0], "notes.txt")),
                 "the copy landed in the folder that was checked (by its fd)", new)
            t.ok(dest.startswith(desk + ".real" + os.sep), "the reply names where the copy really is", dest)
            os.remove(desk)
            os.rename(desk + ".real", desk)
            # 3. the deleted account's home is a link
            anna_home = sb.db()["users"]["anna"]["home"]
            os.rename(anna_home, anna_home + ".real")
            os.symlink(desk, anna_home)
            e = err("KeepFiles", "(ss)", ["anna", "alice"])
            t.ok(e is not None and "not a plain folder" in e, "a home folder that is a link: refused", e)
            os.remove(anna_home)
            os.rename(anna_home + ".real", anna_home)
            # 4. no Desktop yet: made as the owner's folder
            os.rename(desk, desk + ".away")
            dest = call("KeepFiles", "(ss)", ["anna", "alice"], "(s)")[0]
            t.ok(os.path.isdir(desk) and not os.path.islink(desk) and dest.startswith(desk + os.sep),
                 "a missing Desktop is made, then used", dest)
            import shutil
            shutil.rmtree(desk)
            os.rename(desk + ".away", desk)
            t.ok(not [n for n in os.listdir(desk) if n.startswith(".nfua-accounts-keep")], "no half copy left")

        def section_keep_order():
            """H5: KeepFiles gives the new folder itself to the owner LAST, after root's chown walk of its
            children and the count (while root walks the tree, the staging dir and copy stay 0700, and
            setuid/setgid bits are stripped before chown). The real helper code in this process with
            recording wrappers."""
            sys.path.insert(0, os.path.join(ROOT, "helper"))
            import accounts_helper as HH
            import fakedb
            anna_home = sb.db()["users"]["anna"]["home"]
            suid_file = os.path.join(anna_home, "suid-bin")
            sgid_dir = os.path.join(anna_home, "sgid-dir")
            with open(suid_file, "w") as f:
                f.write("x")
            os.chmod(suid_file, 0o4755)
            os.makedirs(sgid_dir, exist_ok=True)
            os.chmod(sgid_dir, 0o2755)

            paths = HH.Paths()
            paths.passwd, paths.group, paths.shadow = (os.path.join(sb.sb, n) for n in ("passwd", "group", "shadow"))
            paths.lightdm = os.path.join(sb.sb, "lightdm")
            paths.state_dir = os.path.join(sb.sb, "helper-state")
            paths.home_owner_check = False
            paths.tools.update(fakedb.write_tools(sb.sb, HERE))
            acc = HH.Accounts(paths)
            events = []
            cp_calls = []
            real = (HH.os.fchown, HH.os.chown, HH._tree_size, acc.run)
            desk = os.path.join(sb.db()["users"]["alice"]["home"], "Desktop")

            def fchown(fd, uid, gid):
                st = os.fstat(fd)
                events.append(("fchown", st.st_ino, st.st_mode & 0o777))
                return real[0](fd, uid, gid)

            def chown(path, uid, gid, *a, **k):
                stages = [n for n in os.listdir(desk) if n.startswith(".nfua-keep-stage-")]
                stage_mode = os.stat(os.path.join(desk, stages[0])).st_mode & 0o777 if stages else None
                copy_p = os.path.join(desk, stages[0], "copy") if stages else ""
                copy_mode = os.stat(copy_p).st_mode & 0o777 if copy_p and os.path.isdir(copy_p) else None
                entry_mode = os.stat(path, dir_fd=k.get("dir_fd"), follow_symlinks=False).st_mode
                events.append(("chown", path, stage_mode, copy_mode, entry_mode & 0o6000))
                return real[1](path, uid, gid, *a, **k)

            def size(fd):
                events.append(("size", os.fstat(fd).st_ino))
                return real[2](fd)

            def run_wrap(tool, *args, **kw):
                if tool == "cp":
                    cp_calls.append(list(args))
                return real[3](tool, *args, **kw)

            HH.os.fchown, HH.os.chown, HH._tree_size, acc.run = fchown, chown, size, run_wrap
            try:
                dest = acc.keep_files("anna", "alice", "alice")
            finally:
                HH.os.fchown, HH.os.chown, HH._tree_size = real[:3]
                os.chmod(suid_file, 0o644)
                os.remove(suid_file)
                os.chmod(sgid_dir, 0o755)
                os.rmdir(sgid_dir)
            ino = os.stat(dest).st_ino
            t.ok(os.path.isfile(os.path.join(dest, "notes.txt")), "keep order: the copy is complete", dest)
            t.ok(cp_calls and "-x" in cp_calls[0], "keep order: cp uses -x (--one-file-system)", cp_calls)
            tops = [i for i, e in enumerate(events) if e[0] == "fchown" and e[1] == ino]
            walk = [i for i, e in enumerate(events) if e[0] == "chown"]
            sizes = [i for i, e in enumerate(events) if e[0] == "size" and e[1] == ino]
            t.ok(len(tops) == 1 and walk and sizes and tops[0] > max(walk) and tops[0] > max(sizes),
                 "keep order: the new folder is given to the owner once, after the child walk and the count", events)
            t.ok(tops and events[tops[0]][2] == 0o700, "keep order: given away with 0700 mode", events[tops[0]:])
            t.eq(oct(os.stat(dest).st_mode & 0o777), "0o700", "keep order: final Desktop folder mode is 0700")
            t.ok(walk and all(events[i][2] == 0o700 and events[i][3] == 0o700 for i in walk),
                 "keep order: while root walks the copy both staging dir and copy dir are 0700",
                 [events[i] for i in walk])
            t.ok(walk and all(events[i][4] == 0 for i in walk),
                 "keep order: setuid/setgid bits stripped BEFORE _chown_tree",
                 [events[i] for i in walk if events[i][4] != 0])
            t.eq(oct(os.stat(os.path.join(dest, "suid-bin")).st_mode & 0o7777), "0o755",
                 "keep order: copied file has setuid bit stripped (0755)")
            t.eq(oct(os.stat(os.path.join(dest, "sgid-dir")).st_mode & 0o7777), "0o755",
                 "keep order: copied dir has setgid bit stripped (0755)")

        def section_busy():
            """H5: at most MAX_REQUESTS calls are worked at once; one more is answered Busy at once (no flood of
            root threads), and every slot comes back."""
            sys.path.insert(0, os.path.join(ROOT, "helper"))
            import threading
            import time as _time
            import accounts_helper as HH
            t.eq(HH.MAX_REQUESTS, 16, "busy: 16 calls in work at once")
            svc = HH.Service.__new__(HH.Service)
            svc.busy, svc.last, svc.slots = 0, _time.monotonic(), threading.BoundedSemaphore(HH.MAX_REQUESTS)
            gate, started = threading.Event(), []
            svc._work = lambda sender, method, args, inv: (started.append(method), gate.wait(20))

            class Inv:
                def __init__(self):
                    self.errors = []

                def return_dbus_error(self, name, text):
                    self.errors.append((name, text))

            class Params:
                def unpack(self):
                    return ("g",)
            invs = [Inv() for _ in range(HH.MAX_REQUESTS + 3)]
            for inv in invs:
                svc._call(None, ":1.9", HH.OBJ, HH.IFACE, "DeleteGroup", Params(), inv)
            busy = [inv for inv in invs if inv.errors]
            t.ok(len(busy) == 3 and all(e[0][0] == HH.ERR + "Busy" for e in (b.errors for b in busy)),
                 "busy: the calls past 16 are answered Busy at once", [i.errors for i in invs])
            t.ok(all(not inv.errors for inv in invs[:HH.MAX_REQUESTS]), "busy: the first 16 are worked")
            gate.set()
            ok = False
            for _ in range(100):
                if svc.slots.acquire(blocking=False):
                    svc.slots.release()
                    if all(svc.slots.acquire(blocking=False) for _ in range(HH.MAX_REQUESTS)):
                        for _ in range(HH.MAX_REQUESTS):
                            svc.slots.release()
                        ok = True
                        break
                _time.sleep(0.05)
            t.ok(ok and len(started) == HH.MAX_REQUESTS, "busy: every slot comes back when the work ends", len(started))

        def section_polkit():
            log_path = os.path.join(sb.sb, "helper-state", "changes.log")
            before_log = open(log_path).read() if os.path.exists(log_path) else ""
            sb.set_polkit("deny")
            t.ok("NotAuthorized" in (err("CreateGroup", "(ss)", ["nope", ""]) or ""), "polkit no: NotAuthorized")
            sb.set_polkit("cancel")
            t.ok("Dismissed" in (err("CreateGroup", "(ss)", ["nope", ""]) or ""), "polkit cancel: Dismissed")
            t.ok("nope" not in sb.db()["groups"], "nothing made")
            t.ok(err("BogusMethod", None, ()) is not None, "unknown method refused")
            after_preauth = open(log_path).read() if os.path.exists(log_path) else ""
            t.eq(after_preauth, before_log, "X-2: pre-auth refusals (polkit deny/cancel, unknown method) do not append to changes.log")
            sb.set_polkit("allow")
            call("CreateGroup", "(ss)", ["kept1", ""])
            sb.set_polkit("deny", forget=False)
            call("CreateGroup", "(ss)", ["kept2", ""])
            t.ok("kept2" in sb.db()["groups"], "auth_admin_keep: a second change within 5 min needs no new prompt")
            sb.set_polkit("allow")
            calls = open(os.path.join(sb.sb, "calls.log")).read()
            t.ok("polkit io.github.nfuaos.accounts.groups" in calls and "polkit %s." % OLD_PREFIX not in calls,
                 "the helper asks polkit for the new action ids")

        def section_admin_groups():
            """C-2: root-equivalent / privileged groups route to non-cached .admin-groups, ordinary groups to .groups."""
            import fakedb
            db = sb.db()
            next_gid = 900
            for g in ("disk", "shadow", "docker", "admin", "lxd", "libvirt", "kvm"):
                if g not in db["groups"]:
                    db["groups"][g] = {"gid": next_gid, "members": []}
                    next_gid += 1
            if "ordinary" not in db["groups"]:
                db["groups"]["ordinary"] = {"gid": 1500, "members": []}
            sb.put_db(db)
            fakedb.save(sb.sb, db)

            # Ordinary group uses cached .groups
            sb.clear_calls()
            sb.set_polkit("allow")
            call("SetMembers", "(sasas)", ["ordinary", ["anna"], []])
            t.ok(any("polkit io.github.nfuaos.accounts.groups" in c for c in sb.calls()),
                 "C-2: ordinary group SetMembers uses .groups")
            sb.set_polkit("deny", forget=False)
            call("SetMembers", "(sasas)", ["ordinary", [], ["anna"]])
            t.ok("anna" not in sb.db()["groups"]["ordinary"]["members"],
                 "C-2: ordinary group SetMembers uses cached .groups")

            # While .groups is still cached, SetMembers on sudo/disk/shadow/docker/root must ask .admin-groups and fail under deny!
            for g in ("sudo", "disk", "shadow", "docker", "root"):
                sb.clear_calls()
                e = err("SetMembers", "(sasas)", [g, ["anna"], []])
                t.ok("NotAuthorized" in (e or ""), "C-2: %s does not reuse cached .groups grant" % g, e)
                t.ok(any("polkit io.github.nfuaos.accounts.admin-groups" in c for c in sb.calls()),
                     "C-2: %s routed to io.github.nfuaos.accounts.admin-groups" % g, sb.calls())

            # Allowing once on docker must NOT cache .admin-groups for a second call
            sb.clear_calls()
            sb.set_polkit("allow")
            call("SetMembers", "(sasas)", ["docker", ["anna"], []])
            t.ok("anna" in sb.db()["groups"]["docker"]["members"], "C-2: docker add allowed with auth")
            sb.set_polkit("deny", forget=False)
            e = err("SetMembers", "(sasas)", ["docker", [], ["anna"]])
            t.ok("NotAuthorized" in (e or ""), "C-2: docker remove asks again (auth_admin, not cached)", e)
            sb.set_polkit("allow")
            call("SetMembers", "(sasas)", ["docker", [], ["anna"]])

        def section_newline_and_log():
            """X-3: trailing newline rejection; X-2: truncation, newline escaping, log rotation."""
            sys.path.insert(0, os.path.join(ROOT, "helper"))
            import accounts_helper as HH
            sb.set_polkit("allow")
            for bad in ("anna\n", "gamers\n", "sudo\n", "alice\n"):
                try:
                    HH.Accounts(HH.Paths()).name(bad)
                    t.ok(False, "X-3: Accounts.name rejected %r" % bad)
                except HH.Invalid:
                    t.ok(True, "X-3: Accounts.name rejected %r" % bad)
            t.ok("Invalid" in (err("CreateGroup", "(ss)", ["badgrp\n", ""]) or ""), "X-3: CreateGroup rejects trailing newline")
            t.ok("badgrp\n" not in sb.db()["groups"], "X-3: badgrp\\n not created")
            t.ok("Invalid" in (err("SetMembers", "(sasas)", ["gamers\n", ["anna"], []]) or ""), "X-3: SetMembers group rejects trailing newline")
            t.ok("Invalid" in (err("SetMembers", "(sasas)", ["sudo", ["anna\n"], []]) or ""), "X-3: SetMembers user rejects trailing newline")
            t.ok("Invalid" in (err("DeleteGroup", "(s)", ["gamers\n"]) or ""), "X-3: DeleteGroup rejects trailing newline")
            t.ok("Invalid" in (err("RenameGroup", "(ss)", ["gamers", "newgrp\n"]) or ""), "X-3: RenameGroup rejects trailing newline")
            t.ok("Invalid" in (err("ExpirePassword", "(sb)", ["anna\n", True]) or ""), "X-3: ExpirePassword rejects trailing newline")
            t.ok("Invalid" in (err("KeepFiles", "(ss)", ["anna\n", "alice"]) or ""), "X-3: KeepFiles rejects trailing newline")

            # X-2: Accounts.name error truncates caller input to 40 chars
            huge = "A" * 200
            try:
                HH.Accounts(HH.Paths()).name(huge)
                t.ok(False, "X-2: Accounts.name rejected huge string")
            except HH.Invalid as exc:
                t.ok("A" * 40 in str(exc) and "A" * 41 not in str(exc),
                     "X-2: Accounts.name error truncates caller value to 40 chars", str(exc))

            # X-2: Service.log truncates caller values (no tuple slicing bug), escapes newlines, and rotates
            import threading
            svc = HH.Service.__new__(HH.Service)
            paths = HH.Paths()
            paths.state_dir = os.path.join(WORK, "log-test-state")
            svc.acc = HH.Accounts(paths)
            svc._log_lock = threading.Lock()
            svc.gate = False
            svc.authority = types.SimpleNamespace(check=lambda s, a: ("no", "not authorized"))
            svc._finish = lambda inv, value=None, error=None: error
            svc._caller = lambda s: (1234, 1000)
            svc._work(None, "BogusMethod", ("x" * 100,), None)
            svc._work(None, "CreateGroup", ("x" * 100, ""), None)
            t.ok(not os.path.exists(paths.log_file), "X-2: direct pre-auth refusals do not create or append to changes.log")
            svc.log(1000, 42, "CreateGroup", ["X" * 150, "line1\nline2\rline3"], "bad\nresult")
            lines = open(paths.log_file, encoding="utf-8").read().splitlines()
            t.eq(len(lines), 1, "X-2: one log call writes exactly one line even with newlines in args/result")
            t.ok("X" * 40 in lines[0] and "X" * 41 not in lines[0],
                 "X-2: Service.log truncates caller arg to 40 chars", lines[0])
            t.ok("\\n" in lines[0] and "bad\\nresult" in lines[0],
                 "X-2: Service.log escapes newlines in result", lines[0])

            # Rotation at LOG_MAX_BYTES
            with open(paths.log_file, "w", encoding="utf-8") as f:
                f.write("z" * HH.LOG_MAX_BYTES)
            svc.log(1000, 42, "CreateGroup", ["short", ""], "done")
            t.ok(os.path.isfile(paths.log_file + ".1"), "X-2: changes.log rotates to changes.log.1 at LOG_MAX_BYTES")
            t.ok(os.path.getsize(paths.log_file) < 500, "X-2: new changes.log starts small after rotation")

        def section_old_name():
            old_name = OLD_PREFIX + ".Accounts1"
            t.ok(bus.has_owner(helperclient.NAME) and not bus.has_owner(old_name),
                 "the helper owns the new name only (the old one is retired)")
            t.eq(helperclient.target(bus), (helperclient.NAME, helperclient.PATH, helperclient.IFACE),
                 "the client calls the new name")
            t.ok(not hasattr(helperclient, "OLD"), "the client has no old-name fallback")
            old_path = "/" + OLD_PREFIX.replace(".", "/") + "/Accounts1"
            t.raises(A.AccountsError, lambda: bus.call(helperclient.NAME, old_path, old_name, "GetDescriptions", None,
                                                       "(s)", timeout=5000),
                     "the old object path / interface is not served any more")

        def section_gate():
            log_path = os.path.join(sb.sb, "helper-state", "changes.log")
            before_log = open(log_path).read() if os.path.exists(log_path) else ""
            code = ("import sys; sys.path[:0]=%r; import accounts as A; from gi.repository import GLib\n"
                    "b=A.Bus()\n"
                    "try:\n b.call('io.github.nfuaos.Accounts1','/io/github/nfuaos/Accounts1','io.github.nfuaos.Accounts1',"
                    "'CreateGroup',GLib.Variant('(ss)',('fromclaude','')),None,True,30000); print('SENT')\n"
                    "except A.AccountsError as e: print(e)\n" % [ROOT, HERE])
            for k, v in (("CLAUDE_TEST_GATE", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
                p = subprocess.run([sys.executable, "-c", code], env=dict(os.environ, **{k: v}),
                                   capture_output=True, text=True, timeout=60)
                t.ok("AutomationSession" in p.stdout, "a caller with %s is refused by the helper itself" % k,
                     p.stdout + p.stderr[-200:])
            t.ok("fromclaude" not in sb.db()["groups"], "nothing made for it")
            after_log = open(log_path).read() if os.path.exists(log_path) else ""
            t.eq(after_log, before_log, "X-2: pre-auth automation refusals are not appended to changes.log")

        def section_changes():
            ch = C.Changes(bus)
            t.ok(ch.helper_installed(), "changes.py sees the helper")
            ch.create_group("family", "Family")
            ch.set_members("family", add=["anna"])
            t.eq(sb.db()["groups"]["family"]["members"], ["anna"], "changes.set_members")
            r = ch.delete("anna", "keep")
            alice_home = sb.db()["users"]["alice"]["home"]
            t.ok("anna" not in sb.db()["users"], "Keep Files: then the account is deleted")
            t.ok(r.note and "Anna's files" in r.note, "the result says where the files went", r.note)
            t.ok(os.path.isdir(os.path.join(alice_home, "Desktop", "Anna's files")), "the copy stays")
            t.raises(C.Refused, lambda: ch.delete_group("sudo"), "changes: built-in group refused before the helper")
            t.raises(C.Refused, lambda: ch.must_change("alice", True), "changes: must-change on alice refused")

        for fn in (section_basic, section_admins, section_flags, section_keep, section_keep_links, section_keep_order,
                   section_busy, section_polkit, section_admin_groups, section_newline_and_log,
                   section_old_name, section_gate,
                   section_changes):
            t.section(fn)
    finally:
        sb.stop()

    def section_static():
        src = open(os.path.join(ROOT, "helper", "accounts_helper.py")).read()
        tree = ast.parse(src)
        mods = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                mods.add((n.module or "").split(".")[0])
        allowed = {"json", "os", "re", "shutil", "stat", "subprocess", "sys", "tempfile", "threading", "time", "gi",
                   "configparser", "glob"}
        t.eq(sorted(mods - allowed), [], "the helper imports only the standard library and gi")
        t.ok("shell=True" not in src and "os.system" not in src and "os.popen" not in src, "the helper has no shell")
        t.ok(src.startswith("#!/usr/bin/python3 -I"), "the helper runs with python3 -I")
        exe = "Exec=/usr/bin/python3 -I -B /usr/local/libexec/nfua-accounts/nfua-accounts-helper"
        t.ok(not os.path.exists(os.path.join(ROOT, "system", "compat")), "no old name's activation file in the repo")
        t.ok(OLD_PREFIX not in src, "the helper names no old bus name, path, interface or action id")
        conf = open(os.path.join(ROOT, "system", "io.github.nfuaos.Accounts1.conf")).read()
        t.ok('own="io.github.nfuaos.Accounts1"' in conf and OLD_PREFIX not in conf,
             "the bus policy lets root own the new name only")
        # the helper's own main(): which names it asks the bus for (stand-in bus and loop, nothing runs)
        from gi.repository import Gio as _Gio, GLib as _GLib
        sys.path.insert(0, os.path.join(ROOT, "helper"))
        import accounts_helper as HH
        asked, saved = [], {}

        class _Loop:
            def run(self):
                pass

            def quit(self):
                pass
        stubs = [(_Gio, "bus_get_sync", lambda *a: object()),
                 (_Gio, "bus_own_name_on_connection", lambda conn, name, *a: asked.append(name) or len(asked)),
                 (_GLib, "MainLoop", _Loop), (_GLib, "timeout_add_seconds", lambda *a: 1),
                 (HH, "Service", lambda *a, **k: types.SimpleNamespace(idle_check=lambda: False)),
                 (HH, "Accounts", lambda *a, **k: None), (HH, "PolkitAuthority", lambda *a, **k: None),
                 (HH.os, "geteuid", lambda: 0)]
        try:
            for obj, name, fn in stubs:
                saved[(obj, name)] = getattr(obj, name)
                setattr(obj, name, fn)
            rc = HH.main()
        finally:
            for (obj, name), fn in saved.items():
                setattr(obj, name, fn)
        t.eq((rc, asked), (0, ["io.github.nfuaos.Accounts1"]), "the helper's main() requests only the new bus name")
        import xml.etree.ElementTree as ET
        pol_path = os.path.join(ROOT, "system", "io.github.nfuaos.accounts.policy")
        pol = open(pol_path).read()
        t.ok(all('action id="io.github.nfuaos.accounts.%s"' % a in pol
                 for a in ("groups", "admin-groups", "user-flags", "keep-files")),
             "the polkit file defines the new action ids")
        tree_pol = ET.parse(pol_path)
        actions_xml = {}
        for act in tree_pol.findall(".//action"):
            defs = act.find("defaults")
            actions_xml[act.attrib.get("id")] = {
                tag: (defs.findtext(tag) if defs is not None else None)
                for tag in ("allow_any", "allow_inactive", "allow_active")
            }
        want_xml = {
            "io.github.nfuaos.accounts.groups": {"allow_any": "auth_admin", "allow_inactive": "auth_admin", "allow_active": "auth_admin_keep"},
            "io.github.nfuaos.accounts.admin-groups": {"allow_any": "auth_admin", "allow_inactive": "auth_admin", "allow_active": "auth_admin"},
            "io.github.nfuaos.accounts.user-flags": {"allow_any": "auth_admin", "allow_inactive": "auth_admin", "allow_active": "auth_admin_keep"},
            "io.github.nfuaos.accounts.keep-files": {"allow_any": "auth_admin", "allow_inactive": "auth_admin", "allow_active": "auth_admin"},
        }
        t.eq(actions_xml, want_xml, "C-2: policy XML actions and non-cached auth_admin defaults verified")
        svc = open(os.path.join(ROOT, "system", "io.github.nfuaos.Accounts1.service")).read()
        t.ok(exe in svc and "User=root" in svc,
             "activation file runs the root-owned copy, not the repo")
    def section_depth():
        """H5: the CLAUDE* walk fails closed when the parent chain is deeper than 128 (it used to say "clean")."""
        sys.path.insert(0, os.path.join(ROOT, "helper"))
        import accounts_helper as HH
        P = os.path.join(WORK, "fakeproc")

        def proc(pid, ppid, env=b"PATH=/bin"):
            d = os.path.join(P, str(pid))
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "environ"), "wb") as f:
                f.write(env)
            with open(os.path.join(d, "stat"), "wb") as f:
                f.write(b"%d (a b) S %d 0 0" % (pid, ppid))
        for pid in range(2, 400):                       # 399 -> 398 -> ... -> 2 -> 1: 398 levels, no CLAUDE*
            proc(pid, pid - 1)
        t.eq(HH.automation_in_tree(399, 1, P), -1, "depth: a chain deeper than 128 refuses (-1)")
        t.eq(HH.automation_in_tree(100, 1, P), None, "depth: a clean chain of 99 levels passes")
        t.eq(HH.automation_in_tree(129, 1, P), None, "depth: 128 levels exactly is walked to the end")
        t.eq(HH.automation_in_tree(130, 1, P), -1, "depth: 129 levels refuses")
        t.eq(HH.automation_in_tree(399, 300, P), None, "depth: the walk stops at stop_pid (the test bus)")
        proc(50, 49, b"CLAUDE_X=1")
        t.eq(HH.automation_in_tree(120, 1, P), 50, "depth: a CLAUDE* parent within reach is found")
        proc(51, 49, b"ANTIGRAVITY_AGENT=1")
        t.eq(HH.automation_in_tree(51, 1, P), 51, "depth: an ANTIGRAVITY_* process is found")
        proc(52, 49, b"AGY_ACCOUNT=x")
        t.eq(HH.automation_in_tree(52, 1, P), 52, "depth: an AGY_* process is found")
        t.eq(HH.automation_in_tree(0, 1, P), -1, "fail closed: pid=0")
        t.eq(HH.automation_in_tree(-5, 1, P), -1, "fail closed: pid=-5")
        t.eq(HH.automation_in_tree(True, 1, P), -1, "fail closed: pid=True")
        proc(60, 61, b"PATH=/bin")
        proc(61, 60, b"PATH=/bin")
        t.eq(HH.automation_in_tree(60, 1, P), -1, "fail closed: parent cycle")
        proc(62, 0, b"PATH=/bin")
        t.eq(HH.automation_in_tree(62, 1, P), -1, "fail closed: ppid=0")
        proc(63, -2, b"PATH=/bin")
        t.eq(HH.automation_in_tree(63, 1, P), -1, "fail closed: ppid=-2")

    def section_isolated_helper():
        """Dev-PC --helper under /usr/bin/python3 -I -B as root (euid == 0): finds sibling automation.txt,
        allows clean chains, catches marked ancestors, and fails closed if automation.txt is removed."""
        fake = os.path.join(WORK, "isolated-root")
        home = os.path.join(WORK, "isolated-home")
        os.makedirs(fake, exist_ok=True)
        os.makedirs(home, exist_ok=True)
        clean_env = {k: v for k, v in os.environ.items()
                     if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_", "PYTHONPATH", "NFUA_COMMON"))}
        clean_env.update(HOME=home, XDG_CONFIG_HOME=home + "/.config", XDG_DATA_HOME=home + "/.local/share",
                         NFUA_ACCOUNTS_ROOT=fake)
        r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "install.py"), "--helper"],
                           env=clean_env, capture_output=True, text=True, timeout=60)
        t.eq(r.returncode, 0, "fake-root --helper installs cleanly", r.stdout + r.stderr)
        helper_copy = os.path.join(fake, "usr/local/libexec/nfua-accounts/nfua-accounts-helper")
        auto_copy = os.path.join(fake, "usr/local/libexec/nfua-accounts/automation.txt")
        t.ok(os.path.isfile(helper_copy) and os.path.isfile(auto_copy),
             "fake-root --helper installs helper and automation.txt side by side")
        t.eq(os.stat(auto_copy).st_mode & 0o777, 0o644, "installed automation.txt mode is 0644")

        proc_dir = os.path.join(WORK, "isolated-proc")
        for pid, ppid, env_b in ((10, 1, b"PATH=/bin"), (11, 10, b"LANG=C"),
                                 (20, 1, b"ANTIGRAVITY_AGENT=1"), (21, 20, b"PATH=/bin")):
            d = os.path.join(proc_dir, str(pid))
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "environ"), "wb") as f:
                f.write(env_b)
            with open(os.path.join(d, "stat"), "wb") as f:
                f.write(b"%d (sh) S %d 0 0" % (pid, ppid))

        probe = (
            "import importlib.machinery, importlib.util, json, os\n"
            "loader = importlib.machinery.SourceFileLoader('installed_helper', %r)\n"
            "spec = importlib.util.spec_from_loader('installed_helper', loader)\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "loader.exec_module(mod)\n"
            "mod.os.geteuid = lambda: 0\n"
            "_real_isfile = mod.os.path.isfile\n"
            "mod.os.path.isfile = lambda p: False if p.startswith('/usr/') else _real_isfile(p)\n"
            "prefixes = [x.decode() for x in mod._agent_prefixes()]\n"
            "print(json.dumps({'prefixes': prefixes, "
            "'clean': mod.automation_in_tree(11, 1, %r), "
            "'marked': mod.automation_in_tree(21, 1, %r)}))\n"
        ) % (helper_copy, proc_dir, proc_dir)

        res1 = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", probe],
                              env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=30)
        t.eq(res1.returncode, 0, "python3 -I -B runs installed helper cleanly", res1.stderr)
        d1 = json.loads(res1.stdout.strip() or "{}")
        t.ok(bool(d1.get("prefixes")), "euid=0 under -I -B loads prefixes from sibling automation.txt", d1)
        t.eq(d1.get("clean"), None, "euid=0 allows clean process chain when automation.txt is present", d1)
        t.eq(d1.get("marked"), 20, "euid=0 catches marked ancestor when automation.txt is present", d1)

        os.remove(auto_copy)
        res2 = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", probe],
                              env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=30)
        t.eq(res2.returncode, 0, "python3 -I -B runs when automation.txt is missing", res2.stderr)
        d2 = json.loads(res2.stdout.strip() or "{}")
        t.eq(d2.get("prefixes"), [], "missing automation.txt returns empty prefixes", d2)
        t.eq(d2.get("clean"), -1, "missing automation.txt fails closed (-1) even on clean chain", d2)

    t.section(section_depth)
    t.section(section_static)
    t.section(section_isolated_helper)
    t.eq({f: os.stat(f).st_mtime_ns for f in REAL}, REAL, "the real passwd and group are untouched")
    import shutil
    shutil.rmtree(WORK, ignore_errors=True)
    return t.finish()


if __name__ == "__main__":
    sys.exit(main())
