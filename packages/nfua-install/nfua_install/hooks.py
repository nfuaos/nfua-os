"""After every package change: the post-change hooks, run as the user, their output shown in the window.

1. `check-patches` when it is on PATH or in ~/.local/bin (this PC re-applies its local patches to packaged
   files with it: the report runs here; "Fix" runs `check-patches --fix` on the user's click).
2. Every executable file in ~/.config/nfua/install/post-change.d/ in name order (no links out of it).
Each gets 5 minutes; nothing here runs as root."""

import os
import pwd
import shutil
import subprocess

TIMEOUT = 300
CHECK_PATCHES = "check-patches"


def folder():
    try:
        from nfua_common import paths
        return os.path.join(paths.config_dir("install"), "post-change.d")
    except Exception:
        return os.path.join(os.path.expanduser("~"), ".config", "nfua", "install", "post-change.d")


def check_patches():
    p = shutil.which(CHECK_PATCHES)
    if p:
        return p
    try:
        home = os.environ.get("HOME") or pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return None
    p = os.path.join(home, ".local", "bin", CHECK_PATCHES)
    return p if os.path.isfile(p) and os.access(p, os.X_OK) else None


def scripts():
    d = folder()
    out = []
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return out
    real = os.path.realpath(d)
    for n in names:
        p = os.path.join(d, n)
        if n.startswith(".") or not os.path.isfile(p) or not os.access(p, os.X_OK):
            continue
        if os.path.dirname(os.path.realpath(p)) != real:
            continue                                     # a link that leads out of the folder
        out.append(p)
    return out


def planned():
    """The hooks that would run now: [(label, argv)]."""
    out = []
    cp = check_patches()
    if cp:
        out.append(("check-patches", [cp]))
    for p in scripts():
        out.append((os.path.basename(p), [p]))
    return out


def _env():
    try:
        from nfua_common import scale
        return scale.child_env()
    except Exception:
        from nfua_common import automation
        return {k: v for k, v in os.environ.items() if not automation.is_marker(k)}


def run_one(label, argv, timeout=TIMEOUT):
    try:
        r = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, timeout=timeout, env=_env())
        return {"name": label, "rc": r.returncode, "output": (r.stdout or "").strip()[-8000:]}
    except subprocess.TimeoutExpired:
        return {"name": label, "rc": 124, "output": "did not finish in %d s" % timeout}
    except OSError as e:
        return {"name": label, "rc": 127, "output": str(e)}


def run_all():
    """Run every hook; [{"name", "rc", "output"}]. check-patches exits 1 when a patch needs fixing."""
    return [run_one(label, argv) for label, argv in planned()]


PASSWORD_WORDS = ("a password is required", "a terminal is required", "no tty present")
NEEDS_TERMINAL = ("Fix patches needs your password, which only a terminal can ask for: run check-patches --fix "
                  "in a terminal.")


def fix_patches():
    """`check-patches --fix` (the user's click). It changes system files through `sudo -n`: where sudo wants a
    password the run fails, and the result then says so in plain words (`needs_terminal`, X1: never a silent
    failure) instead of only an exit code."""
    cp = check_patches()
    if not cp:
        return {"name": "check-patches --fix", "rc": 127, "output": "check-patches was not found"}
    r = run_one("check-patches --fix", [cp, "--fix"])
    if r["rc"] != 0 and any(w in (r.get("output") or "").lower() for w in PASSWORD_WORDS):
        r["needs_terminal"] = NEEDS_TERMINAL
    return r
