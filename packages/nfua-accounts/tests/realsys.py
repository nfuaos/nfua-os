#!/usr/bin/env python3
"""The REAL system files User Accounts' installer could touch (old and new root names, the rename's
renamed / moved-aside folders), for before / after comparisons in tests:

    realsys.py snapshot FILE      stat of each (mode, owner, size, mtime, inode, sha256 of a readable file)
                                  or "missing", JSON
    realsys.py compare FILE       PASS / FAIL line per path + "N passed, M failed"; exit 1 when anything changed

Only stat calls, reads of the world-readable files and listings of the state folders (0755): nothing is written there.
Note: a real use of User Accounts during a test run (the live helper logging a change) would show here."""
import hashlib
import json
import os
import stat
import sys

PATHS = ("/usr/local/libexec/win10accounts", "/usr/local/libexec/win10accounts/win10accounts-helper",
         "/usr/share/dbus-1/system-services/org.win10shell.Accounts1.service",
         "/etc/dbus-1/system.d/org.win10shell.Accounts1.conf",
         "/usr/share/polkit-1/actions/org.win10shell.accounts.policy",
         "/var/lib/win10accounts",
         "/usr/local/libexec/nfua-accounts", "/usr/local/libexec/nfua-accounts/nfua-accounts-helper",
         "/usr/share/dbus-1/system-services/io.github.nfuaos.Accounts1.service",
         "/etc/dbus-1/system.d/io.github.nfuaos.Accounts1.conf",
         "/usr/share/polkit-1/actions/io.github.nfuaos.accounts.policy",
         "/var/lib/nfua-accounts", "/var/backups/nfua-accounts-retire-old-names",
         "/var/backups/nfua-accounts-retire-old-names/record.json")
GLOBS = ("/var/lib/win10accounts.migrated-*", "/var/lib/nfua-accounts.undone-*")
STATE_DIRS = ("/var/lib/win10accounts", "/var/lib/nfua-accounts")


def entry(path):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return "missing"
    except OSError as e:
        return "unreadable: %s" % e.strerror
    out = [st.st_mode, st.st_uid, st.st_gid, st.st_size, st.st_mtime_ns, st.st_ino]
    if stat.S_ISREG(st.st_mode):
        try:
            with open(path, "rb") as f:                      # read only; a root-only file keeps its stat
                out.append(hashlib.sha256(f.read()).hexdigest())
        except OSError:
            out.append("unreadable")
    return out


def snapshot():
    import glob
    out = {p: entry(p) for p in PATHS}
    for g in GLOBS:
        for p in sorted(glob.glob(g)):
            out[p] = entry(p)
    for d in STATE_DIRS:
        try:
            for n in sorted(os.listdir(d)):
                out[os.path.join(d, n)] = entry(os.path.join(d, n))
        except OSError:
            pass
    return out


def main(argv):
    if len(argv) != 2 or argv[0] not in ("snapshot", "compare"):
        print("usage: realsys.py snapshot|compare FILE", file=sys.stderr)
        return 2
    if argv[0] == "snapshot":
        with open(argv[1], "w") as f:
            json.dump(snapshot(), f)
        return 0
    with open(argv[1]) as f:
        before = json.load(f)
    now = snapshot()
    bad = [p for p in sorted(set(before) | set(now)) if before.get(p, "missing") != now.get(p, "missing")]
    for p in sorted(before):
        if p not in bad:
            print("PASS real %s unchanged (%s)" % (p, "missing" if before[p] == "missing" else "present"))
    for p in bad:
        print("FAIL real %s CHANGED: %r -> %r" % (p, before.get(p, "missing"), now.get(p, "missing")))
    print("realsys: %d passed, %d failed" % (len([p for p in before if p not in bad]), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
