"""M-110 agent-session guard and test fencing for System Check (standard library + nfua_common)."""
import os
import pwd

from nfua_common import automation, legacy, paths


def agent_session(env=None):
    """True when running inside any AI agent session (marker variables from nfua_common.automation)."""
    return automation.in_environ(env)


def in_harness(env=None):
    if env is None:
        return any(legacy.getenv(k) for k in ("NFUA_TEST_NO_ROOT", "NFUA_TEST_SUDO_SHIM"))
    return any(env.get(k) for k in ("NFUA_TEST_NO_ROOT", "NFUA_TEST_SUDO_SHIM"))


def gate(env=None, root=False, proc="/proc"):
    """None when user-confirmed fixes / mutations are permitted, else human-readable refusal reason.

    When `root=True` (for privileged system-action guards), also walks `/proc` ancestors via
    `automation.in_tree(os.getpid(), proc=proc)` and fails closed (-1) if the tree cannot be read.
    """
    e = os.environ if env is None else env
    if agent_session(e):
        return ("Started from an agent session (%s): system fixes, restarts, timer toggles, "
                "and boot-test triggers are disabled." % ", ".join(automation.keys(e)))
    if e.get("NFUA_SYSCHECK_READONLY"):
        return "Read-only mode ($NFUA_SYSCHECK_READONLY): nothing is changed."
    if in_harness(e):
        return "Test harness mode: system mutations are disabled."
    if root:
        hit = automation.in_tree(os.getpid(), proc=proc)
        if hit == -1:
            return "Could not verify process ancestor chain (/proc): refusing privileged action (fail closed)."
        if hit is not None:
            return "Ancestor process %d runs inside an agent session: refusing privileged action." % hit
    return None


def gate_pid(pid):
    """Inspect caller PID environment on socket requests (fail closed)."""
    if not pid:
        return None
    try:
        with open("/proc/%d/environ" % int(pid), "rb") as f:
            found = automation.env_keys(f.read())
    except (OSError, ValueError):
        return "Could not verify caller process %s: refusing system change." % pid
    if found:
        return "Caller process %s runs inside an agent session (%s): refused." % (pid, ", ".join(found))
    return None


def can_write_config(target_path, env=None):
    """Allow writing config/state in normal user runs, or inside an isolated test HOME / XDG_CACHE_HOME."""
    e = os.environ if env is None else env
    if gate(e) is None:
        return True
    real_home = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir).rstrip(os.sep)
    tp = os.path.realpath(os.path.abspath(target_path))
    if not (tp == real_home or tp.startswith(real_home + os.sep)):
        return True
    cache = os.path.join(real_home, ".cache")
    if tp.startswith(cache + os.sep):
        rel = os.path.relpath(tp, cache)
        if "test" in rel.split(os.sep)[0].lower():
            return True
    return False


def test_root(env=None):
    e = os.environ if env is None else env
    v = (e.get("NFUA_SYSCHECK_TEST_ROOT") or "").strip()
    return int(v) if v.isdigit() else None


def may_signal_pid(pid, env=None):
    """True when signaling PID (SIGTERM only) is allowed: normal user session, or test with NFUA_SYSCHECK_TEST_ROOT."""
    tr = test_root(env)
    if tr is not None:
        return _descends(int(pid), tr)
    return gate(env) is None


def _descends(pid, root_pid):
    seen = set()
    cur = int(pid)
    while cur > 1 and cur not in seen and len(seen) < 512:
        if cur == root_pid:
            return True
        seen.add(cur)
        try:
            with open("/proc/%d/stat" % cur, encoding="utf-8", errors="replace") as f:
                s = f.read()
            ppid = int(s[s.rindex(")") + 2:].split()[1])
        except (OSError, ValueError, IndexError):
            return False
        cur = ppid
    return False
