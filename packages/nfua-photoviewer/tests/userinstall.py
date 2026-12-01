"""The user install of this tree against the base commit's (NFUA OS M3 wave 3, standard library only).

The packaging mode (`install.py --system --destdir DIR`) must leave this PC's user install exactly as it
was. `collect(root, kind)` runs the user installer of BASE (kind "base": `git archive`, only where the
git history is there) or of this tree (kind "tree": a copy of the folder as it is, also the harness's
export without .git) in the same throwaway folder and HOME, one step after the other (install, its
status, a second install over the first, undo, status again), and records each step's exit code and
output and every file in HOME afterwards (path, mode, sha256; text with the folder, HOME and library
paths replaced by <here> / <home> / <lib> and the recorded hashes and dates of the install state left
out; icon / MIME caches only by name). BASE's record is stored in tests/data/user-install-<BASE>.json
(`--record` writes it from git), so the comparison also runs where there is no git history."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

STEPS = ([], ["--status"], [], ["--undo"], ["--status"])
IGNORE = ("__pycache__", ".git", "shots", "*.pyc", "_fastops.so.*.tmp", "backup")   # backup/: git-ignored runtime files of this PC
CACHES = ("icon-theme.cache", "mimeinfo.cache")
PASS_ENV = ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY", "NFUA_SHELL_REGION", "NFUA_LANGUAGE", "NFUA_SHELL_THEME",
            "NFUA_SHELL_SCALE_DEFAULT", "NFUA_SHELL_FONT_SMOOTHING", "NFUA_COMMON_RESTART_TEST")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?")
_SHA = re.compile(r'("ours": )"[0-9a-f]{16,}"')


def library():
    lib = os.environ.get("NFUA_COMMON") or ""
    return os.path.realpath(lib) if lib else ""


def base_available(root, base):
    if not os.path.isdir(os.path.join(root, ".git")) and not os.path.isfile(os.path.join(root, ".git")):
        return False
    try:
        return subprocess.run(["git", "-C", root, "cat-file", "-e", base + "^{commit}"],
                              capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _norm(text, here, home, lib):
    for a, b in ((here, "<here>"), (home, "<home>")) + (((lib, "<lib>"),) if lib else ()):
        text = text.replace(a, b)
    return _DATE.sub("<date>", _SHA.sub(r'\1"<sha>"', text))


def snapshot(home, here, lib):
    out = {}
    for d, dirs, names in os.walk(home):
        dirs.sort()
        for n in sorted(names) + sorted(x for x in dirs if os.path.islink(os.path.join(d, x))):
            p = os.path.join(d, n)
            rel = os.path.relpath(p, home)
            if os.path.islink(p):
                out[rel] = ["link", _norm(os.readlink(p), here, home, lib)]
                continue
            if n in CACHES:
                out[rel] = ["cache"]
                continue
            with open(p, "rb") as f:
                data = f.read()
            try:
                data = _norm(data.decode("utf-8"), here, home, lib).encode("utf-8")
            except UnicodeDecodeError:
                pass
            out[rel] = ["file", "%o" % (os.stat(p).st_mode & 0o777), hashlib.sha256(data).hexdigest()]
    return out


def collect(root, kind, base, app, scratch=None, steps=STEPS, extra_env=None, timeout=300, data_dirs=None):
    """[[args, exit code, output, HOME files]] of the user installer of BASE or of this tree. DATA_DIRS
    (e.g. ("mime",)): XDG_DATA_DIRS is a private folder holding only these /usr/share folders (as links),
    so other programs' menu entries on this PC do not change what an installer that asks xdg-mime sees."""
    top = tempfile.mkdtemp(prefix="nfua-userinstall-", dir=scratch)
    try:
        here = os.path.join(top, "apps", app)
        home = os.path.join(top, "home")
        os.makedirs(home)
        os.makedirs(os.path.join(top, "runtime"), mode=0o700)
        if kind == "base":
            os.makedirs(here)
            arc = subprocess.run(["git", "-C", root, "archive", base], capture_output=True, check=True,
                                 timeout=120).stdout
            subprocess.run(["tar", "-x", "-C", here], input=arc, check=True, timeout=120)
        else:
            shutil.copytree(root, here, symlinks=True, ignore=shutil.ignore_patterns(*IGNORE))
        lib = library()
        env = {"PATH": "/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8", "XDG_RUNTIME_DIR": os.path.join(top, "runtime"),
               "XDG_CONFIG_HOME": home + "/.config", "XDG_DATA_HOME": home + "/.local/share",
               "XDG_STATE_HOME": home + "/.local/state", "XDG_CACHE_HOME": home + "/.cache",
               "QT_QPA_PLATFORM": "offscreen", "QT_NO_XDG_DESKTOP_PORTAL": "1",
               "NFUA_COMMON_INSTALL_FENCE": home,
               "DBUS_SESSION_BUS_ADDRESS": "unix:path=" + os.path.join(top, "no-bus"),
               "DBUS_SYSTEM_BUS_ADDRESS": "unix:path=" + os.path.join(top, "no-bus")}
        if lib:
            env["NFUA_COMMON"] = lib
        if data_dirs is not None:
            share = os.path.join(top, "share")
            os.makedirs(share)
            for n in data_dirs:
                os.symlink(os.path.join("/usr/share", n), os.path.join(share, n))
            env["XDG_DATA_DIRS"] = share
        for k in PASS_ENV:
            if os.environ.get(k):
                env[k] = os.environ[k]
        env.update(extra_env or {})
        rows = []
        for args in steps:
            try:
                r = subprocess.run([sys.executable, "-B", os.path.join(here, "install.py")] + list(args), env=env,
                                   capture_output=True, text=True, timeout=timeout, cwd=top, stdin=subprocess.DEVNULL)
                rc, text = r.returncode, r.stdout + r.stderr
            except subprocess.TimeoutExpired:
                rc, text = "timeout", ""
            rows.append([list(args), rc, _norm(text, here, home, lib), snapshot(home, here, lib)])
        return {"base": base, "rows": rows}
    finally:
        shutil.rmtree(top, ignore_errors=True)


def ref_path(tests_dir, base):
    return os.path.join(tests_dir, "data", "user-install-%s.json" % base)


def record(root, tests_dir, base, app, **kw):
    path = ref_path(tests_dir, base)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(collect(root, "base", base, app, **kw), f, indent=1, sort_keys=True)
        f.write("\n")
    return path


def check(t, root, tests_dir, base, app, **kw):
    """Add the checks to T (a nfua_common.testing.check.Checks): the stored record is BASE's (where git
    has BASE), and this tree's user install prints and leaves the same as BASE's, step by step."""
    with open(ref_path(tests_dir, base)) as f:
        ref = json.load(f)
    if base_available(root, base):
        again = collect(root, "base", base, app, **kw)
        t.eq(again == ref, True, "the stored user-install record is what %s does (run again from git)" % base,
             [r[:3] for r in again["rows"]])
    else:
        print("note: no git history here, the stored record of %s is used as it is" % base)
    now = collect(root, "tree", base, app, **kw)
    t.eq(len(now["rows"]), len(ref["rows"]), "user install: every step of the record was run")
    for (args, rc, out, files), (_a, rc2, out2, files2) in zip(ref["rows"], now["rows"]):
        what = "install.py %s" % (" ".join(args) or "(install)")
        t.eq((rc2, out2), (rc, out), "user %s: the same exit code and output as %s" % (what, base), out2[-400:])
        diff = sorted(set(files) ^ set(files2)) + sorted(k for k in files if k in files2 and files[k] != files2[k])
        t.eq(diff, [], "user %s: the same files in HOME, byte for byte, as %s" % (what, base))
    return now
