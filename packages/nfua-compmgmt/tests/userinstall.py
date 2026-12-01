"""The user install of THIS tree against BASE's, the last commit before the package mode (NFUA OS M3
wave 2; standard library only).

`collect(root, base_or_none, scratch)` copies the tree (or, with a base, `git archive BASE`) into
SCRATCH/apps/<repo folder name>, then runs, in a throwaway fenced HOME with no display and no bus:
`install.py --status`, `install.py`, `--status`, `install.py` again, `--undo`, `--status` (and the
extra runs the caller names). Each row is [args, exit code, stdout] with the copy's folder written
as <repo> and the HOME as <home>; after each run the HOME's files are listed with the sha256 of
their content (the same replacements made; the icon / menu caches, which carry a time, only by
name; the hashes in an install record as <sha256>, since a launcher names the copy's folder). The harness runs an export without git history, so the reference of BASE is stored in
tests/data/user-install-<BASE>.json; where git has BASE, the test runs BASE again and the stored
file must be what it prints (tests/system_stage_test.py --write-reference makes the file).
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

TIME_RE = re.compile(r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d(\.\d+)?")
STAMP_RE = re.compile(r"\b\d{8}(-\d{6})?\b")
SHA_RE = re.compile(r"\b[0-9a-f]{64}\b")         # an install record's hash of a file that names the copy's folder
BY_NAME_ONLY = ("icon-theme.cache", "mimeinfo.cache")
RUNS = (["--status"], [], ["--status"], [], ["--undo"], ["--status"])


def norm(text, repo, home):
    text = text.replace(repo, "<repo>").replace(home, "<home>")
    return SHA_RE.sub("<sha256>", STAMP_RE.sub("<stamp>", TIME_RE.sub("<time>", text)))


def tree(top, repo, home):
    """{relative path: sha256 of the normalised content | -> link target} under TOP."""
    out = {}
    for d, dirs, names in os.walk(top):
        for n in sorted(names) + sorted(x for x in dirs if os.path.islink(os.path.join(d, x))):
            p = os.path.join(d, n)
            rel = norm(os.path.relpath(p, top), repo, home)
            if os.path.islink(p):
                out[rel] = "-> " + norm(os.readlink(p), repo, home)
            elif n in BY_NAME_ONLY:
                out[rel] = "(cache)"
            else:
                with open(p, "rb") as f:
                    data = f.read()
                try:
                    data = norm(data.decode("utf-8"), repo, home).encode("utf-8")
                except UnicodeDecodeError:
                    pass
                out[rel] = "%o %s" % (os.lstat(p).st_mode & 0o777, hashlib.sha256(data).hexdigest()[:16])
    return out


def base_available(root, base):
    return subprocess.run(["git", "-C", root, "cat-file", "-e", base + "^{commit}"], capture_output=True).returncode == 0


def collect(root, base, scratch, extra=(), env_extra=None, roots=()):
    """BASE's (a commit id) or this tree's (BASE None) user install. EXTRA: further [args] rows after
    RUNS; ENV_EXTRA: more variables ({name: value with <scratch>}); ROOTS: folders under SCRATCH whose
    files are listed after each run too (a fake root)."""
    name = os.path.basename(os.path.realpath(root))
    name = name[:-len("-dev")] if name.endswith("-dev") else name        # the worktree's folder: the repo's name
    d = os.path.join(scratch, "apps", name)
    home, rt = os.path.join(scratch, "uhome"), os.path.join(scratch, "urt")
    for x in (os.path.join(scratch, "apps"), home, rt) + tuple(os.path.join(scratch, r) for r in roots):
        shutil.rmtree(x, ignore_errors=True)
    if base:
        os.makedirs(d)
        arc = subprocess.run(["git", "-C", root, "archive", base], capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", d], input=arc, check=True)
    else:
        shutil.copytree(root, d, ignore=shutil.ignore_patterns("__pycache__", ".git", "shots"))
    os.makedirs(home)
    os.makedirs(rt, mode=0o700)
    for r in roots:
        os.makedirs(os.path.join(scratch, r))
    env = {"PATH": "/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8", "XDG_RUNTIME_DIR": rt,
           "XDG_CONFIG_HOME": home + "/.config", "XDG_DATA_HOME": home + "/.local/share",
           "XDG_STATE_HOME": home + "/.local/state", "XDG_CACHE_HOME": home + "/.cache",
           "NFUA_COMMON": os.environ.get("NFUA_COMMON", ""), "NFUA_COMMON_INSTALL_FENCE": home,
           "QT_QPA_PLATFORM": "offscreen", "QT_NO_XDG_DESKTOP_PORTAL": "1",
           "DBUS_SESSION_BUS_ADDRESS": "unix:path=" + os.path.join(scratch, "no-bus"),
           "DBUS_SYSTEM_BUS_ADDRESS": "unix:path=" + os.path.join(scratch, "no-bus")}
    for k, v in (env_extra or {}).items():
        env[k] = v.replace("<scratch>", scratch)
    rows, files = [], []
    for args in list(RUNS) + [list(a) for a in extra]:
        r = subprocess.run([sys.executable, "-B", os.path.join(d, "install.py")] + list(args), env=env, cwd=scratch,
                           capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
        so = norm(r.stdout, d, home)
        for x in roots:
            so = so.replace(os.path.join(scratch, x), "<%s>" % x)
        rows.append([list(args), r.returncode, so])
        snap = {"home": tree(home, d, home)}
        for x in roots:
            snap[x] = tree(os.path.join(scratch, x), d, home)
        files.append(snap)
    return {"base": base, "rows": rows, "files": files}


def compare(t, ref, now, base):
    """Checks (nfua_common.testing.check.Checks T): every row's exit code, output and files equal."""
    t.eq(len(now["rows"]), len(ref["rows"]), "user install: every reference run made (%d)" % len(ref["rows"]))
    for (args, rc, so), (_a, rc2, so2), fa, fb in zip(ref["rows"], now["rows"], ref["files"], now["files"]):
        what = "install.py " + (" ".join(args) or "(install)")
        t.eq((rc2, so2), (rc, so), "%s: same exit code and output as %s" % (what, base), so2[-600:])
        t.eq(fb, fa, "%s: the same files afterwards as %s" % (what, base))

