"""The processes no shell tool may end or offer to end (0.1.28).

One shared list, `nfua_common/data/protected.txt` (plain text on purpose: nfua-keys (C) and Task
Manager (C++) read the file directly; its top says how). This module is the Python reader:

    from nfua_common import protected
    protected.names()                    # frozenset of the names in the file
    protected.matches(comm, argv)        # True for a protected process (comm + a Python resident's script folder)
    protected.is_protected(pid)          # the same for a running pid; also pid 1 and kernel threads
    python3 -m nfua_common.protected     # the names, one per line (--json: a JSON list; --path: the file)

Standard library only. The file is read once per process (and again when its mtime changes).
"""
import json
import os
import sys

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "protected.txt")
COMM_LEN = 15                        # /proc/<pid>/comm keeps 15 bytes
PF_KTHREAD = 0x00200000
_cache = {}


def parse(text):
    """The names in the file's text, in order, without duplicates (first wins)."""
    out = []
    for line in text.splitlines():
        word = line.split("#", 1)[0].split()
        if word and word[0] not in out:
            out.append(word[0])
    return out


def names(path=None):
    """frozenset of the protected names (as written; see `matches` for comm's 15 bytes)."""
    p = path or FILE
    try:
        m = os.stat(p).st_mtime_ns
    except OSError:
        return frozenset()
    key = (p, path is None)
    if _cache.get(key, (None,))[0] != m:
        with open(p, encoding="utf-8") as f:
            ns = parse(f.read())
        if path is None or os.path.realpath(p) == os.path.realpath(FILE):
            # 0.2.0: the old process names while apps move (also when an app passes FILE itself)
            from nfua_common import legacy
            ns += [o for n in ns for o in legacy.old("name", n)]
        _cache[key] = (m, frozenset(ns))
    return _cache[key][1]


def matches(comm, argv=None, path=None):
    """True when a process with this comm (and, for a Python resident, this argv) is protected:
    comm equals a name or the first 15 bytes of a longer one, or argv[1]'s folder name (the
    project of `python3 .../<project>/run.py`) is a name."""
    ns = names(path)
    if comm in ns or any(len(n) > COMM_LEN and n[:COMM_LEN] == comm for n in ns):
        return True
    if argv and len(argv) > 1 and os.path.basename(argv[0] or "").startswith("python"):
        script = argv[1]
        if script.startswith("-"):
            return False
        folder = os.path.basename(os.path.dirname(os.path.abspath(script)))
        if folder in ns or os.path.splitext(os.path.basename(script))[0] in ns:
            return True
    return False


def is_kernel_thread(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            flags = int(f.read().rsplit(")", 1)[1].split()[6])
        return bool(flags & PF_KTHREAD)
    except (OSError, ValueError, IndexError):
        return False


def is_protected(pid, path=None):
    """True for pid 1, a kernel thread, or a process `matches` names. A pid that is gone: False."""
    if pid == 1 or is_kernel_thread(pid):
        return True
    try:
        with open("/proc/%d/comm" % pid) as f:
            comm = f.read().rstrip("\n")
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            argv = [os.fsdecode(a) for a in f.read().split(b"\0") if a]
    except OSError:
        return False
    return matches(comm, argv, path)


def main(argv=None):
    a = sys.argv[1:] if argv is None else argv
    if a == ["--path"]:
        print(FILE)
    elif a == ["--json"]:
        print(json.dumps(sorted(names())))
    elif not a:
        print("\n".join(sorted(names())))
    else:
        print("usage: python3 -m nfua_common.protected [--json | --path]", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
