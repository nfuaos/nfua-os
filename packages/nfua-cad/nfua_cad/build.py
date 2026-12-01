"""Keep build/libnfuacadx.so in step with src/cadx.c (build/ is not in git: a fast-forward or a
fresh clone brings new C source and an old or missing library).

ensure() builds into a temporary file and renames it over the old one, so a running copy keeps
its loaded library and a failed build leaves the old file alone. Standard library only.

The packaged copy (/usr/lib/nfua/nfua-cad, `install.py --system`) ships the library built at package
time and no src/: with the library there and no source to build from, nothing is stale (the folder is
read-only for the user; a rebuild there could only fail and refuse --restart / --list)."""
import os
import subprocess
from nfua_cad import env as cadenv  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SRC = os.path.join(HERE, "src", "cadx.c")
LIB = os.path.join(HERE, "build", "libnfuacadx.so")
CMD = ["cc", "-O2", "-fPIC", "-shared", "-fvisibility=hidden", "-Wall", "-Wextra"]
LIBS = ["-lX11", "-lXi", "-lXRes"]


def stale():
    """None when the library is current, else the reason it must be built."""
    if cadenv("LIBX"):
        return None                                     # a test points at its own copy
    if not os.path.exists(LIB):
        return "build/libnfuacadx.so is missing"
    if not os.path.exists(SRC):
        return None                                     # the packaged copy: built at package time
    try:
        if os.path.getmtime(SRC) > os.path.getmtime(LIB):
            return "src/cadx.c is newer than build/libnfuacadx.so"
    except OSError as e:
        return str(e)
    return None


def ensure():
    """(ok, message). Builds only when stale(); ok=False leaves everything as it was."""
    why = stale()
    if why is None:
        return True, "library current"
    os.makedirs(os.path.dirname(LIB), exist_ok=True)
    tmp = "%s.tmp%d" % (LIB, os.getpid())
    try:
        r = subprocess.run(CMD + ["-o", tmp, SRC] + LIBS, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        return False, "%s, and building it failed: %s" % (why, e)
    if r.returncode != 0 or not os.path.exists(tmp):
        try:
            os.unlink(tmp)
        except OSError:
            pass
        err = (r.stderr or r.stdout).strip().splitlines()
        return False, "%s, and building it failed:\n  %s" % (why, "\n  ".join(err[-8:]))
    os.replace(tmp, LIB)
    return True, "%s: built" % why
