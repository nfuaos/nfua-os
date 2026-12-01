"""Who may do what: agent-session gate for external app launches, settings writes, and real history."""
import os

from nfua_common import automation, paths


def gate_message(keys=()):
    """Human-readable refusal message built from nfua_common.automation metadata."""
    label = automation.label()
    if keys:
        return ("Started from an %s (%s): external apps are not launched "
                "and live settings are read-only here." % (label, ", ".join(keys)))
    return ("Started from an %s: external apps are not launched "
            "and live settings are read-only here." % label)


AGENT_GATE = gate_message()


def dry_run_message(label, cmd):
    """Human-readable dry-run notice when an agent session clicks an external launcher."""
    return "%s dry-run: would open %s (%s)." % (automation.label().capitalize(), label, cmd)


class Refused(Exception):
    pass


def gate(env=None):
    """None when launching external apps / saving live settings may run, else the refusal reason."""
    env = os.environ if env is None else env
    if automation.in_environ(env):
        return gate_message(automation.keys(env))
    if env.get("NFUA_BENCH_READONLY"):
        return "Read-only mode ($NFUA_BENCH_READONLY): nothing is changed."
    return None


def can_save_history(history_path, env=None):
    """True when saving history is allowed (always True outside agent sessions, or outside real home)."""
    if gate(env) is None:
        return True
    real = paths._real_home().rstrip(os.sep)
    hp = os.path.realpath(os.path.abspath(history_path))
    in_real_home = hp == real or hp.startswith(real + os.sep)
    if not in_real_home:
        return True
    # Only allow under ~/.cache/*test* when explicitly running inside a test harness
    cache = os.path.join(real, ".cache")
    if hp.startswith(cache + os.sep):
        rel = os.path.relpath(hp, cache)
        if "test" in rel.split(os.sep)[0].lower():
            return True
    return False


def gate_pid(pid):
    """Check /proc/<pid>/environ for socket callers (fail closed)."""
    if not pid:
        return "Could not tell who asked (missing process id): nothing is changed."
    try:
        with open("/proc/%d/environ" % int(pid), "rb") as f:
            raw = f.read()
    except (OSError, ValueError):
        return "Could not tell who asked (process %s): nothing is changed." % pid
    found = automation.env_keys(raw)
    return gate_message(found) if found else None


def require():
    why = gate()
    if why:
        raise Refused(why)
