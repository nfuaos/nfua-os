"""The real system's files of the sharing app (old root names and the new ones of install.py --root-rename),
before and after a test run: they must not change.

    python3 tests/host_guard.py snapshot FILE     write the fingerprints
    python3 tests/host_guard.py check FILE        PASS / FAIL lines (nfua_count reads them)

Read-only: hashes of world-readable files, mode / owner / mtime of the rest, listings of folders."""

import hashlib
import json
import os
import pwd
import sys

HOME = pwd.getpwuid(os.getuid()).pw_dir
PATHS = ["/usr/local/libexec/win10sharing", "/usr/local/libexec/win10sharing/win10sharing-service",
         "/usr/share/dbus-1/system-services/org.win10shell.Sharing1.service",
         "/etc/dbus-1/system.d/org.win10shell.Sharing1.conf",
         "/usr/share/polkit-1/actions/org.win10shell.sharing.policy",
         "/etc/samba/smb.conf", "/etc/samba/win10sharing.conf",
         "/etc/systemd/system/wsdd-server.service.d",
         "/etc/systemd/system/wsdd-server.service.d/win10sharing.conf",
         "/etc/systemd/system/wsdd-server.service.d/win10sharing.env",
         "/var/lib/win10sharing", "/var/lib/samba/usershares",
         # the new root names (rename wave 3) and the step's record
         "/usr/local/libexec/nfua-sharing", "/usr/local/libexec/nfua-sharing/nfua-sharing-service",
         "/usr/share/dbus-1/system-services/io.github.nfuaos.Sharing1.service",
         "/etc/dbus-1/system.d/io.github.nfuaos.Sharing1.conf",
         "/usr/share/polkit-1/actions/io.github.nfuaos.sharing.policy", "/etc/samba/nfua-sharing.conf",
         "/etc/systemd/system/wsdd-server.service.d/nfua-sharing.conf",
         "/etc/systemd/system/wsdd-server.service.d/nfua-sharing.env",
         "/var/lib/nfua-sharing", "/var/backups/nfua-sharing-root-rename", "/var/lib",
         "/var/backups/nfua-sharing-retire-old-names",      # --retire-old-names (H-02): backups + record
         HOME + "/.local/share/win10sharing/install-root.json", HOME + "/.local/bin/win10sharing",
         HOME + "/.local/share/applications/win10sharing.desktop",
         HOME + "/.config/win10sharing/install-state.json",
         HOME + "/.local/share/nfua/sharing/install-root.json", HOME + "/.local/bin/nfua-sharing",
         HOME + "/.local/share/applications/nfua-sharing.desktop", HOME + "/.config/nfua/sharing/install-state.json"]


def finger(p):
    try:
        st = os.lstat(p)
    except OSError:
        return None
    f = {"mode": st.st_mode, "uid": st.st_uid, "mtime": st.st_mtime_ns}
    if os.path.isdir(p):
        try:
            f["list"] = sorted(os.listdir(p))
        except OSError:
            f["list"] = "unreadable"
        if p == "/var/lib":                # only our names in it (other services' folders come and go)
            f["list"] = [n for n in f["list"] if "sharing" in n] if isinstance(f["list"], list) else f["list"]
            f.pop("mtime")
        if p in ("/var/lib/win10sharing", "/var/lib/nfua-sharing") and isinstance(f["list"], list):
            for n in f["list"]:          # changes.log may grow only from a real user's click: none in tests
                q = os.path.join(p, n)
                f[n] = finger(q)
    else:
        try:
            with open(p, "rb") as fh:
                f["sha"] = hashlib.sha256(fh.read()).hexdigest()
        except OSError:
            f["sha"] = "unreadable"
    return f


def main():
    what, path = sys.argv[1], sys.argv[2]
    now = {p: finger(p) for p in PATHS}
    if what == "snapshot":
        json.dump(now, open(path, "w"))
        return 0
    before = json.load(open(path))
    bad = [p for p in PATHS if json.dumps(before.get(p), sort_keys=True) != json.dumps(now[p], sort_keys=True)]
    for p in PATHS:
        print("%s real %s unchanged" % ("FAIL" if p in bad else "PASS", p))
    print("%d passed, %d failed" % (len(PATHS) - len(bad), len(bad)))     # the result line runners count
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
