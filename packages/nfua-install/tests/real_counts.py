"""One line that changes if anything real changed during the suite: the dpkg status file, the apt lists
folder, the real helper folder and the real history file (sizes and times only, nothing is read inside).
# nfua-harness: exempt (reads file times only)"""
import os
import pwd

HOME = pwd.getpwuid(os.getuid()).pw_dir
out = []
for p in ("/var/lib/dpkg/status", "/var/lib/apt/lists", "/usr/local/libexec/nfua-install", "/var/lib/nfua-install",
          os.path.join(HOME, ".local/state/nfua/install/history.jsonl"), os.path.join(HOME, ".config/nfua/install"), os.path.join(HOME, ".config/mimeapps.list"),
          os.path.join(HOME, "Applications"), os.path.join(HOME, ".local/share/nfua/install")):
    try:
        st = os.stat(p)
        out.append("%s:%d:%d" % (p, st.st_size, int(st.st_mtime)))
    except OSError:
        out.append("%s:-" % p)
print(" ".join(out))
