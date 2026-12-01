"""The root allow-list for tests: what a suite's sudo calls may do, by profile (apps.toml `root`).
Used by the sudo shim (tools/test-sudo/sudo) and by `win10shell --doctor` (sudo records this boot).
CLAUDE.md: tests never use real sudo to change anything; only read-only sudo is allowed. Exact
argument shapes only; anything wider is refused.
  read     smartctl -j -n standby -i -H -A /dev/disk/by-id/* | /dev/sdX | /dev/nvmeNnN
           dmidecode -t 17
           cat /var/log/lightdm/*.log* (one or more)
           journalctl … (no --vacuum / --rotate / --flush / --sync / --relinquish / --setup-keys / --update-catalog)
No profile allows a mount, a kill, a chown, a debugger attach or running a program as root: the
tmpfs, gdb and taskmgr profiles were retired by the user on 2026-11-16 ("retire them").
"The suite's own process tree": the pid's parent chain reaches $W10_TEST_ANCESTOR (the runner that
started the suite). Without it (or on a past call the doctor reads) pid rules are judged by form only."""
import os
import re

PROFILES = ("read",)
JOURNAL_WRITES = ("--vacuum", "--rotate", "--flush", "--sync", "--relinquish", "--setup-keys", "--update-catalog")
SYSTEM_BIN = ("/usr/bin/", "/usr/sbin/", "/bin/", "/sbin/")


def _name(cmd):
    """/usr/bin/cat -> cat (sudo's journal records full paths; tests call names)."""
    tools = os.environ.get("NFUA_TEST_TOOLS")     # --profile: a link in the stand-in tool folder = its target
    if tools and os.path.dirname(cmd) == tools.rstrip("/") and os.path.islink(cmd):
        cmd = os.path.realpath(cmd)
    for d in SYSTEM_BIN:
        if cmd.startswith(d) and "/" not in cmd[len(d):]:
            return cmd[len(d):]
    return cmd


def _under(p, root):
    if not root:
        return False
    return os.path.realpath(p).startswith(os.path.realpath(root).rstrip("/") + "/")


def _descends(pid, ancestor):
    """True when the parent chain of `pid` reaches `ancestor`."""
    try:
        pid, ancestor = int(pid), int(ancestor)
    except (TypeError, ValueError):
        return False
    for _ in range(64):
        if pid == ancestor:
            return True
        if pid <= 1:
            return False
        try:
            with open("/proc/%d/stat" % pid) as f:
                pid = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            return False
    return False


def allowed(argv, profiles, w="", ancestor=None, check_pids=True):
    """True when `argv` (the command after sudo and its options) fits the allow-list of `profiles`.
    w: the suite's work folder ($W); ancestor: the runner's pid ($W10_TEST_ANCESTOR).
    check_pids=False: pids and $W judged by form only (the doctor reads past calls)."""
    if not argv:
        return False
    a = [_name(argv[0])] + list(argv[1:])
    if any(".." in x for x in a):
        return False
    if check_pids:
        own = lambda p: bool(ancestor) and _descends(p, ancestor)       # noqa: E731
        in_w = lambda p: _under(p, w)                                    # noqa: E731
    else:
        own = lambda p: str(p).isdigit()                                # noqa: E731
        in_w = lambda p: os.path.isabs(p)                                # noqa: E731
    if "read" in profiles:
        if a[:7] == ["smartctl", "-j", "-n", "standby", "-i", "-H", "-A"] and len(a) == 8 and \
                (a[7].startswith("/dev/disk/by-id/") or re.fullmatch(r"/dev/(sd[a-z]+|nvme\d+n\d+)", a[7])):
            return True
        if a == ["dmidecode", "-t", "17"]:
            return True
        if a[0] == "cat" and len(a) >= 2 and all(re.fullmatch(r"/var/log/lightdm/[\w.-]*\.log[\w.-]*", x) for x in a[1:]):
            return True
        if a[0] == "journalctl" and not any(x.startswith(JOURNAL_WRITES) for x in a[1:]):
            return True
    return False


def kind(argv):
    """A short name of an allowed command for the doctor's per-suite counts ("smartctl", "mount tmpfs" …)."""
    a = [_name(argv[0])] + list(argv[1:]) if argv else ["?"]
    if a[0] == "mount":
        return "mount tmpfs"
    if a[0] == "cat" and a[1:2] and a[1].startswith("/proc/"):
        return "cat /proc/…/syscall"
    if a[0] == "cat":
        return "cat lightdm logs"
    return os.path.basename(a[0])
