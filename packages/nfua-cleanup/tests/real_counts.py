"""Counts (never names, never contents) of the real Recycle Bin, thumbnails, caches and the user's
temporary files, to show a run changed nothing real. Read only.
# nfua-harness: exempt (reads only, writes nothing)"""
import os
import pwd

home = pwd.getpwuid(os.getuid()).pw_dir


def count(p):
    n = 0
    for _t, _d, f in os.walk(p):
        n += len(f)
    return n


out = []
for rel in (".local/share/Trash/files", ".local/share/Trash/info", ".cache/thumbnails", ".cache/pip",
            ".cache/fontconfig", ".cache/mesa_shader_cache", ".cache/google-chrome", "Desktop"):
    out.append("%s=%d" % (rel.split("/")[-1], count(os.path.join(home, rel))))
mine = 0
for d in ("/tmp", "/var/tmp"):
    try:
        for e in os.scandir(d):
            try:
                if e.stat(follow_symlinks=False).st_uid == os.getuid() and not e.name.startswith(("nfua-", "tmp")):
                    mine += 1
            except OSError:
                pass
    except OSError:
        pass
print(" ".join(out))
