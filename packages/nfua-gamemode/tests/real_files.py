#!/usr/bin/env python3
"""Read-only fingerprint of Game Mode's REAL files (the account's own HOME from the password
database, default XDG folders): the suite takes it before and after and fails when anything
changed. Imports nothing of the app; never writes. Prints one line per file: sha256 path."""
import hashlib, os, pwd, sys

home = pwd.getpwuid(os.getuid()).pw_dir
names = ["nfua/gamemode"] + [a for a in sys.argv[1:] if a]          # new folder + old name(s)
out = []
for base in (".config", ".local/state", ".local/share"):
    for n in names:
        top = os.path.join(home, base, n)
        for root, dirs, files in os.walk(top):
            dirs.sort()
            for f in sorted(files):
                p = os.path.join(root, f)
                try:
                    with open(p, "rb") as fh:
                        out.append("%s %s" % (hashlib.sha256(fh.read()).hexdigest(), p))
                except OSError as e:
                    out.append("unreadable %s %s" % (p, e.strerror))
auto = os.path.join(home, ".config", "autostart", "nfua-gamemode-auto.desktop")
out.append("%s %s" % ("present" if os.path.exists(auto) else "absent", auto))
print("\n".join(out))
