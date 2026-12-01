"""What root reads and writes on a user's behalf (Part 1 hardening H-1 / H-2 / M-1 / M-9 / M-10): the timer's
read of the active seat user's Game Mode file (FIFO, a link to /dev/zero, oversize, links on the way, another
owner: real kernel ownership in a private user namespace), games only of the seat's user, the seat itself
(a stand-in loginctl answer), the CLAUDE* ancestor walk failing closed at depth 128, and the .deb staging
copy (a short os.write loop, no .part left after an error). No bus, no real root: a throwaway folder only."""
import errno
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
sys.path.insert(1, os.path.join(REPO, "service"))
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.testing.check import Checks       # noqa: E402

from nfua_install import autocfg, debfile          # noqa: E402

t = Checks("rootsafety")
W = tempfile.mkdtemp(prefix="nfua-install-rs-")
R = os.path.join(W, "root")
ME = os.getuid()


def state_dir(uid=ME):
    d = os.path.join(R, "run/user/%d/nfua/gamemode" % uid)
    os.makedirs(d, exist_ok=True)
    return d


def clear():
    shutil.rmtree(os.path.join(R, "run"), ignore_errors=True)


def within(fn, seconds=5):
    """fn() in a thread; (finished, result). A read that hangs (a FIFO opened without O_NONBLOCK) does not
    finish."""
    box = {}
    th = threading.Thread(target=lambda: box.update(r=fn()), daemon=True)
    th.start()
    th.join(seconds)
    return not th.is_alive(), box.get("r")


def s_state_file():
    clear()
    d = state_dir()
    with open(os.path.join(d, "state.json"), "w") as f:
        json.dump({"on": True}, f)
    t.eq(autocfg.read_user_state(ME, root=R), {"on": True}, "a plain state file of the seat user is read")
    t.eq(autocfg.gamemode_on(R, ME), True, "Game Mode on for the seat user")
    t.eq(autocfg.gamemode_on(R, None), False, "no seat: nothing holds back a run")
    t.eq(autocfg.gamemode_on(R, ME + 1), False, "another seat user: this user's file does not count")
    os.unlink(os.path.join(d, "state.json"))
    os.mkfifo(os.path.join(d, "state.json"))
    done, got = within(lambda: autocfg.gamemode_on(R, ME))
    t.ok(done and got is False, "a FIFO as the state file: answered at once (not hung), not on", (done, got))
    os.unlink(os.path.join(d, "state.json"))
    os.symlink("/dev/zero", os.path.join(d, "state.json"))
    done, got = within(lambda: autocfg.read_user_state(ME, root=R))
    t.ok(done and got is None, "a link to /dev/zero: refused at once (no endless read)", (done, got))
    os.unlink(os.path.join(d, "state.json"))
    with open(os.path.join(d, "state.json"), "w") as f:
        f.write(json.dumps({"on": True}) + " " * (autocfg.STATE_MAX + 10))
    t.eq(autocfg.read_user_state(ME, root=R), None, "a state file over %d bytes: not read" % autocfg.STATE_MAX)
    with open(os.path.join(d, "state.json"), "w") as f:
        f.write(json.dumps({"on": True}).ljust(autocfg.STATE_MAX))
    t.eq(autocfg.read_user_state(ME, root=R), {"on": True}, "exactly %d bytes: read" % autocfg.STATE_MAX)
    # links anywhere on the way
    real = os.path.join(W, "elsewhere")
    os.makedirs(os.path.join(real, "gamemode"), exist_ok=True)
    with open(os.path.join(real, "gamemode", "state.json"), "w") as f:
        json.dump({"on": True}, f)
    os.symlink(os.path.join(real, "gamemode", "state.json"), os.path.join(W, "link.json"))
    os.unlink(os.path.join(d, "state.json"))
    os.symlink(os.path.join(W, "link.json"), os.path.join(d, "state.json"))
    t.eq(autocfg.read_user_state(ME, root=R), None, "a symlinked state file: not followed")
    clear()
    top = os.path.join(R, "run/user/%d" % ME)
    os.makedirs(top)
    os.symlink(real, os.path.join(top, "nfua"))
    t.eq(autocfg.read_user_state(ME, root=R), None, "a symlinked folder on the way: not followed")
    clear()
    os.makedirs(os.path.join(R, "run/user"))
    os.symlink(os.path.join(W, "elsewhere-top"), os.path.join(R, "run/user/%d" % ME))
    os.makedirs(os.path.join(W, "elsewhere-top/nfua/gamemode"), exist_ok=True)
    with open(os.path.join(W, "elsewhere-top/nfua/gamemode/state.json"), "w") as f:
        json.dump({"on": True}, f)
    t.eq(autocfg.read_user_state(ME, root=R), None, "/run/user/<uid> itself a link: not followed")
    clear()
    d = state_dir(ME + 1)
    with open(os.path.join(d, "state.json"), "w") as f:
        json.dump({"on": True}, f)
    t.eq(autocfg.read_user_state(ME + 1, root=R), None, "a folder /run/user/<uid> that uid does not own: not read")
    for bad in (None, -1, True, "1000"):
        t.eq(autocfg.read_user_state(bad, root=R), None, "a uid that is not a number: %r" % (bad,))
    clear()


def s_state_other_owner():
    """Real ownership: as root of a private user namespace, files of another account (nobody)."""
    probe = subprocess.run(["unshare", "--user", "--map-auto", "--map-root-user", "--", "true"],
                           capture_output=True, text=True, timeout=30)
    t.ok(probe.returncode == 0, "a private user namespace can be made here (unshare --map-auto)", probe.stderr)
    if probe.returncode != 0:
        return
    base = tempfile.mkdtemp(prefix="nfua-install-ns-", dir="/tmp")
    os.chmod(base, 0o755)
    try:
        r = subprocess.run(["unshare", "--user", "--map-auto", "--map-root-user", "--", sys.executable, "-I",
                            os.path.join(HERE, "ns_state.py"), base], capture_output=True, text=True, timeout=120)
        try:
            rows = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            rows = []
        t.ok(rows, "the namespace run answered", (r.returncode, r.stdout[-300:], r.stderr[-500:]))
        for name, ok, detail in rows:
            t.ok(ok, "owners: " + name, detail)
        t.ok(len(rows) >= 6, "every namespace case ran (%d)" % len(rows))
    finally:
        if os.path.basename(base).startswith("nfua-install-ns-") and os.path.dirname(base) == "/tmp":
            subprocess.run(["unshare", "--user", "--map-auto", "--map-root-user", "--", "rm", "-rf", "--", base],
                           capture_output=True, timeout=60)     # files of the namespace's other uids
            shutil.rmtree(base, ignore_errors=True)


def s_games_of_the_seat():
    shutil.rmtree(os.path.join(R, "proc"), ignore_errors=True)
    pd = os.path.join(R, "proc/4242")
    os.makedirs(pd)
    with open(os.path.join(pd, "comm"), "w") as f:
        f.write("Game.exe\n")
    with open(os.path.join(pd, "environ"), "wb") as f:
        f.write(b"HOME=/x\0WINEPREFIX=/x/pfx\0")
    t.eq(autocfg.game_running(R, ME), "Game.exe", "a game of the seat user is found")
    t.eq(autocfg.game_running(R, ME + 1), None, "another user's game does not hold back a run")
    t.eq(autocfg.game_running(R, None), None, "no seat: no game holds back a run")
    shutil.rmtree(os.path.join(R, "proc"))


class Loginctl:
    """A stand-in for subprocess.run(["loginctl", ...]): answers from a table, records the calls."""

    def __init__(self, seat="c2", user="1000", rc=0, boom=False):
        self.seat, self.user, self.rc, self.boom, self.calls = seat, user, rc, boom, []

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        if self.boom:
            raise OSError(errno.ENOENT, "no loginctl")
        out = self.seat if "show-seat" in argv else self.user
        return subprocess.CompletedProcess(argv, self.rc, out + "\n", "")


def s_seat():
    lc = Loginctl()
    t.eq(autocfg.active_seat_uid(lc), 1000, "the active seat's user from logind")
    t.eq(lc.calls[0][0], ["loginctl", "show-seat", "seat0", "--property=ActiveSession", "--value"], "asks seat0")
    t.eq(lc.calls[1][0], ["loginctl", "show-session", "c2", "--property=User", "--value"], "then its session's user")
    t.ok(all(k.get("timeout") == 5 for _a, k in lc.calls), "every question has a 5 s limit")
    for what, lc in (("no active session", Loginctl(seat="")), ("a session name with a slash", Loginctl(seat="../x")),
                     ("a user that is not a number", Loginctl(user="root")), ("loginctl fails", Loginctl(rc=1)),
                     ("no loginctl", Loginctl(boom=True))):
        t.eq(autocfg.active_seat_uid(lc), None, "no seat user: %s" % what)


def s_ancestor_depth():
    import install_helper as ih
    proc = os.path.join(W, "proc")

    def chain(n, claude_at=None):
        shutil.rmtree(proc, ignore_errors=True)
        first = 5000
        for i in range(n):
            pid = first + i
            parent = pid + 1 if i < n - 1 else 1
            d = os.path.join(proc, str(pid))
            os.makedirs(d)
            with open(os.path.join(d, "environ"), "wb") as f:
                f.write(b"HOME=/x\0" + (b"CLAUDE_X=1\0" if i == claude_at else b""))
            with open(os.path.join(d, "stat"), "wb") as f:
                f.write(b"%d (a b) S %d 0 0" % (pid, parent))
        return first
    t.eq(ih.agent_in_tree(chain(10), proc=proc), None, "a short clean chain: no CLAUDE*")
    t.eq(ih.agent_in_tree(chain(10, claude_at=6), proc=proc), 5006, "CLAUDE* in an ancestor: its pid")
    t.eq(ih.agent_in_tree(chain(128), proc=proc), None, "exactly 128 levels to init: walked to the end")
    t.eq(ih.agent_in_tree(chain(140), proc=proc), -1, "deeper than 128 levels: fail closed (-1), not None")
    t.eq(ih.agent_in_tree(chain(140, claude_at=135), proc=proc), -1, "... even when the CLAUDE* is above level 128")
    t.eq(ih.agent_in_tree("x", proc=proc), -1, "a pid that is not a number: fail closed")
    for bad_pid in (0, -5, True):
        t.eq(ih.agent_in_tree(bad_pid, proc=proc), -1, "non-positive/bool pid %r fails closed" % (bad_pid,))
    shutil.rmtree(proc, ignore_errors=True)
    os.makedirs(os.path.join(proc, "7000"))
    with open(os.path.join(proc, "7000", "environ"), "wb") as f:
        f.write(b"HOME=/x\0")
    with open(os.path.join(proc, "7000", "stat"), "wb") as f:
        f.write(b"7000 (a) S 0 0 0")
    t.eq(ih.agent_in_tree(7000, proc=proc), -1, "ppid <= 0 in stat fails closed")
    t.eq(ih.agent_words(-1), ih.UNREADABLE_WORDS, "who == -1 uses UNREADABLE_WORDS (not 'process -1')")
    for label, var in (("ANTIGRAVITY_*", b"ANTIGRAVITY_AGENT=1\0"), ("AGY_*", b"AGY_SESSION=1\0")):
        shutil.rmtree(proc, ignore_errors=True)
        for i in range(6):
            pid = 6000 + i
            parent = pid + 1 if i < 5 else 1
            d = os.path.join(proc, str(pid))
            os.makedirs(d)
            with open(os.path.join(d, "environ"), "wb") as f:
                f.write(b"HOME=/x\0" + (var if i == 3 else b""))
            with open(os.path.join(d, "stat"), "wb") as f:
                f.write(b"%d (a b) S %d 0 0" % (pid, parent))
        t.eq(ih.agent_in_tree(6000, proc=proc), 6003, "M-110: %s in ancestor tree is detected" % label)
    shutil.rmtree(proc, ignore_errors=True)


def s_stage_short_writes():
    src = os.path.join(W, "pkg.deb")
    data = b"!<arch>\n" + os.urandom(300 * 1024)
    with open(src, "wb") as f:
        f.write(data)
    sha = hashlib.sha256(data).hexdigest()
    dest = os.path.join(W, "staging")
    real = os.write
    os.write = lambda fd, b: real(fd, bytes(memoryview(b)[:777]))      # a write that takes only part
    try:
        got = debfile.stage(src, sha, dest, ME)
    finally:
        os.write = real
    t.ok(got and hashlib.sha256(open(got, "rb").read()).hexdigest() == sha, "short writes: the staged copy is the "
         "whole file (every byte written)", got and os.path.getsize(got))
    debfile.unstage(dest, got)
    calls = {"n": 0}

    def full(fd, b):
        calls["n"] += 1
        if calls["n"] > 1:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(fd, bytes(memoryview(b)[:4096]))     # a little lands, then the disk is full
    os.write = full
    try:
        t.raises(OSError, lambda: debfile.stage(src, sha, dest, ME), "a full disk while copying: the error comes back")
    finally:
        os.write = real
    t.eq([n for n in os.listdir(dest) if n.endswith(".part")], [], "... and no .part is left behind")
    os.write = lambda fd, b: 0
    try:
        t.raises(OSError, lambda: debfile.stage(src, sha, dest, ME), "a write that makes no progress: an error, "
                 "not an endless loop")
    finally:
        os.write = real
    t.eq(os.listdir(dest), [], "no .part after that either")
    t.raises(debfile.Refused, lambda: debfile.stage(src, "0" * 64, dest, ME), "checksum differs: refused")
    t.eq(os.listdir(dest), [], "no .part after a checksum refusal")


def s_isolated_helper_bundle():
    """Dev --helper installs a minimal stdlib-only nfua_common.automation bundle so `python3 -I -B`
    works with no PYTHONPATH and no NFUA_COMMON, allows clean real-user trees, catches marked
    ancestors, and fails closed (-1) if the bundled files are removed."""
    fr = os.path.join(W, "helper-fakeroot")
    home = os.path.join(W, "helper-home")
    os.makedirs(fr, exist_ok=True)
    os.makedirs(home, exist_ok=True)
    ins_env = {"PATH": "/usr/bin:/bin", "HOME": home, "XDG_DATA_HOME": os.path.join(home, ".local/share"),
               "XDG_CONFIG_HOME": os.path.join(home, ".config"), "NFUA_INSTALL_INSTALL_ROOT": fr,
               "NFUA_COMMON": os.environ.get("NFUA_COMMON", ""), "NFUA_HARNESS": "1"}
    r = subprocess.run([sys.executable, "-B", os.path.join(REPO, "install.py"), "--helper"],
                       env=ins_env, capture_output=True, text=True, timeout=60)
    t.eq(r.returncode, 0, "dev --helper installs into fake root", r.stderr)
    libexec = os.path.join(fr, "usr/local/libexec/nfua-install")
    for rel in ("nfua_common/__init__.py", "nfua_common/automation.py", "nfua_common/data/automation.txt"):
        p = os.path.join(libexec, rel)
        t.ok(os.path.isfile(p) and (os.stat(p).st_mode & 0o777) == 0o644, "bundled %s (0644)" % rel)

    proc = os.path.join(W, "isolated-proc")
    for name, marked in (("clean", False), ("marked", True)):
        pdir = os.path.join(proc, name)
        for pid, parent, has_mark in ((2001, 2000, False), (2000, 1, marked)):
            d = os.path.join(pdir, str(pid))
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "environ"), "wb") as f:
                f.write(b"HOME=/x\0" + (b"CLAUDE_TEST=1\0" if has_mark else b""))
            with open(os.path.join(d, "stat"), "wb") as f:
                f.write(b"%d (sh) S %d 0 0" % (pid, parent))

    probe = (
        "import importlib.machinery, importlib.util, json, os, sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "loader = importlib.machinery.SourceFileLoader('install_helper', os.path.join(sys.argv[1], 'nfua-install-helper'))\n"
        "spec = importlib.util.spec_from_loader('install_helper', loader)\n"
        "ih = importlib.util.module_from_spec(spec)\n"
        "loader.exec_module(ih)\n"
        "from nfua_install import names\n"
        "print(json.dumps({\n"
        "  'prefixes': list(names.agent_env_prefixes()),\n"
        "  'bprefixes': [b.decode() for b in names.AGENT_ENV_BPREFIXES],\n"
        "  'clean': ih.agent_in_tree(2001, proc=sys.argv[2]),\n"
        "  'marked': ih.agent_in_tree(2001, proc=sys.argv[3]),\n"
        "}))\n"
    )
    iso_env = {"PATH": "/usr/bin:/bin"}
    p_ok = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", probe, libexec,
                           os.path.join(proc, "clean"), os.path.join(proc, "marked")],
                          cwd="/", env=iso_env, capture_output=True, text=True, timeout=30)
    t.eq(p_ok.returncode, 0, "python3 -I -B runs without PYTHONPATH or NFUA_COMMON", p_ok.stderr)
    d_ok = json.loads(p_ok.stdout) if p_ok.returncode == 0 else {}
    t.ok(bool(d_ok.get("prefixes")) and d_ok.get("prefixes") == d_ok.get("bprefixes"),
         "isolated helper loads non-empty agent prefixes", d_ok)
    t.eq(d_ok.get("clean"), None, "isolated helper allows clean real-user process chain", d_ok)
    t.eq(d_ok.get("marked"), 2000, "isolated helper catches marked ancestor pid", d_ok)

    # Remove bundled data file -> must fail closed (-1), never None
    os.unlink(os.path.join(libexec, "nfua_common/data/automation.txt"))
    p_missing = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", probe, libexec,
                                os.path.join(proc, "clean"), os.path.join(proc, "marked")],
                               cwd="/", env=iso_env, capture_output=True, text=True, timeout=30)
    t.eq(p_missing.returncode, 0, "missing bundle data file handled cleanly", p_missing.stderr)
    d_miss = json.loads(p_missing.stdout) if p_missing.returncode == 0 else {}
    t.eq((d_miss.get("prefixes"), d_miss.get("clean"), d_miss.get("marked")), ([], -1, -1),
         "missing bundled automation data fails closed (-1)", d_miss)

    # --status detects missing bundled file as stale; re-install + --undo removes cleanly
    st = subprocess.run([sys.executable, "-B", os.path.join(REPO, "install.py"), "--status"],
                        env=ins_env, capture_output=True, text=True, timeout=60)
    t.ok(st.returncode == 0 and '"state": "stale"' in st.stdout, "--status flags missing bundled file as stale")
    subprocess.run([sys.executable, "-B", os.path.join(REPO, "install.py"), "--helper"],
                   env=ins_env, capture_output=True, text=True, timeout=60, check=True)
    un = subprocess.run([sys.executable, "-B", os.path.join(REPO, "install.py"), "--undo"],
                        env=ins_env, capture_output=True, text=True, timeout=60)
    t.eq(un.returncode, 0, "--undo succeeds after restoring helper", un.stderr)
    t.ok(not os.path.exists(libexec), "--undo removes libexec including bundled nfua_common")


for name, fn in list(globals().items()):
    if name.startswith("s_"):
        t.section(fn, name)
if os.path.basename(W).startswith("nfua-install-rs-"):
    shutil.rmtree(W, ignore_errors=True)
sys.exit(t.finish())
