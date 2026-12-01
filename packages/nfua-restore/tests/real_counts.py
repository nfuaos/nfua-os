"""What the real system's restore point parts look like (names and counts only, never contents), to show a
run changed nothing real. Read only.
# nfua-harness: exempt (reads only, writes nothing)"""
import os

out = []
for label, p in (("state", "/var/lib/nfua-restore"), ("points", "/var/lib/nfua-restore/points"),
                 ("conf", "/etc/nfua-restore"), ("libexec", "/usr/local/libexec/nfua-restore"),
                 ("aptconf", "/etc/apt/apt.conf.d/80nfua-restore"),
                 ("boot", "/etc/systemd/system/nfua-restore-boot.service"),
                 ("grub", "/etc/grub.d/45_nfua-restore")):
    if not os.path.lexists(p):
        out.append("%s=absent" % label)
        continue
    try:
        st = os.stat(p)
        n = len(os.listdir(p)) if os.path.isdir(p) else st.st_size
        out.append("%s=%d@%d" % (label, n, int(st.st_mtime)))
    except OSError:
        out.append("%s=unreadable" % label)
for name in ("pending.json", "running.json", "last-result.json", "changes.log", "usage.json"):
    p = os.path.join("/var/lib/nfua-restore", name)
    out.append("%s=%s" % (name, ("%d" % int(os.stat(p).st_mtime)) if os.path.exists(p) else "absent"))
print(" ".join(out))
