#!/usr/bin/env python3
"""The user install before and after the package staging (NFUA OS M3): `install.py --no-build --dry-run`,
`--no-build`, `--status`, `--switch`, `--undo` in a fresh throwaway HOME with a stand-in xfconf-query (its values
in a file, no bus) and the test build linked as the tree's build/ (as test_install.py does). Recorded: exit code,
output, every file of HOME (sha256 of its text with the tree, HOME and build paths replaced; the two programs as
"elf" + mode, they come from whichever build the run has) and the stand-in's hotkeys. The reference of BASE (the
last commit before `install.py --system`) is stored in tests/data/ because the harness tests an export without
git history; where git has BASE, the reference is made again from it and must equal the stored file.

    python3 tests/userinstall.py --record      write tests/data/user-install-<BASE>.json from git BASE
"""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
BASE = "1d0a4e5"                           # the last commit before install.py --system
REF = os.path.join(HERE, "data", "user-install-%s.json" % BASE)
STEPS = (["--no-build", "--dry-run"], ["--no-build"], ["--status"], ["--switch"], ["--undo"])
TREE_FILES = ("install.py", "libpath.py", "appicon.py")
VOLATILE = ("install-state.json",)
CACHE_SUFFIX = (".cache",)
FAKE_XFCONF = r'''#!/usr/bin/env python3
import json, os, sys
db = os.environ["FAKE_XFCONF"]
a = sys.argv[1:]
d = json.load(open(db)) if os.path.exists(db) else {}
p = a[a.index("-p") + 1] if "-p" in a else ""
if "-r" in a:
    d.pop(p, None)
elif "-s" in a:
    if p not in d and "-n" not in a:
        sys.exit(1)
    d[p] = a[a.index("-s") + 1]
else:
    if p not in d:
        sys.exit(1)
    print(d[p])
    sys.exit(0)
json.dump(d, open(db, "w"), sort_keys=True)
'''


def _build():
    return os.path.dirname(os.path.realpath(os.environ.get("TM_BIN") or os.path.join(
        os.environ.get("TM_BUILD") or os.path.join(ROOT, "build"), "nfua-taskmgr")))


def _norm(text, subs):
    for a, b in subs:
        text = text.replace(a, b)
    return text


def _files(home, subs):
    out = {}
    for d, dirs, names in os.walk(home):
        dirs.sort()
        for n in sorted(names) + [x for x in dirs if os.path.islink(os.path.join(d, x))]:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, home)
            mode = "x" if os.access(p, os.X_OK) else "-"
            if os.path.islink(p):
                out[rel] = "link " + _norm(os.readlink(p), subs)
                continue
            with open(p, "rb") as f:
                raw = f.read()
            if raw[:4] == b"\x7fELF":
                out[rel] = mode + " elf"
            elif n in VOLATILE or n.endswith(CACHE_SUFFIX):
                out[rel] = "present"
            else:
                try:
                    raw = _norm(raw.decode("utf-8"), subs).encode("utf-8")
                except UnicodeDecodeError:
                    pass
                out[rel] = mode + " " + hashlib.sha256(raw).hexdigest()
    return out


def collect(src):
    """The steps run from a tree made of SRC's installer files + the test build: [[args, rc, output, files, keys]]."""
    top = tempfile.mkdtemp(prefix="nfua-tm-userinstall-")
    try:
        tree = os.path.join(top, "tree")
        os.makedirs(tree)
        for f in TREE_FILES:
            shutil.copy2(os.path.join(src, f), tree)
        shutil.copytree(os.path.join(src, "icons"), os.path.join(tree, "icons"))
        build = _build()
        os.symlink(build, os.path.join(tree, "build"))
        home = os.path.join(top, "home")
        fake = os.path.join(top, "bin")
        os.makedirs(home)
        os.makedirs(fake)
        with open(os.path.join(fake, "xfconf-query"), "w") as f:
            f.write(FAKE_XFCONF)
        os.chmod(os.path.join(fake, "xfconf-query"), 0o755)
        db = os.path.join(top, "xfconf.json")
        with open(db, "w") as f:      # the two keys as a fresh Xfce has them (not this app)
            json.dump({"/commands/custom/<Alt>x": "xfce4-appfinder", "/commands/custom/<Primary><Shift>Escape":
                       "xfce4-taskmanager"}, f, sort_keys=True)
        run_dir = os.path.join(top, "run")
        os.makedirs(run_dir, mode=0o700)
        env = {"PATH": fake + ":" + (os.environ.get("PATH") or "/usr/bin:/bin"), "LANG": "C.UTF-8", "HOME": home,
               "XDG_CONFIG_HOME": os.path.join(home, ".config"), "XDG_DATA_HOME": os.path.join(home, ".local", "share"),
               "XDG_CACHE_HOME": os.path.join(home, ".cache"), "XDG_RUNTIME_DIR": run_dir,
               "NFUA_COMMON_INSTALL_FENCE": home, "FAKE_XFCONF": db, "NFUA_TASKMGR_INSTANCE": "userinstall-ref",
               "QT_QPA_PLATFORM": "offscreen", "QT_NO_XDG_DESKTOP_PORTAL": "1", "NFUA_TASKMGR_TEST": "1"}
        if os.environ.get("NFUA_COMMON"):
            env["NFUA_COMMON"] = os.environ["NFUA_COMMON"]
        subs = [(os.path.realpath(build), "<build>"), (build, "<build>"), (tree, "<tree>"), (home, "<home>"),
                (top, "<top>")]
        rows = []
        for args in STEPS:
            r = subprocess.run([sys.executable, "-B", os.path.join(tree, "install.py")] + list(args), cwd=tree, env=env,
                               capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
            # --status asks the (not running) program itself last: its own JSON is not the installer's
            out = "\n".join(l for l in (r.stdout + r.stderr).splitlines() if not l.startswith("running:"))
            with open(db) as f:
                keys = json.load(f)
            rows.append([list(args), r.returncode, _norm(out, subs), _files(home, subs), _norm(json.dumps(keys, sort_keys=True), subs)])
        return rows
    finally:
        shutil.rmtree(top, ignore_errors=True)


def have_base():
    if not os.path.exists(os.path.join(ROOT, ".git")):
        return False
    return subprocess.run(["git", "-C", ROOT, "cat-file", "-e", BASE + "^{commit}"], capture_output=True).returncode == 0


def collect_base():
    arc = subprocess.run(["git", "-C", ROOT, "archive", BASE], capture_output=True, check=True).stdout
    top = tempfile.mkdtemp(prefix="nfua-tm-userinstall-base-")
    try:
        with tarfile.open(fileobj=io.BytesIO(arc)) as t:
            t.extractall(top, filter="data")
        return collect(top)
    finally:
        shutil.rmtree(top, ignore_errors=True)


def reference():
    with open(REF) as f:
        return json.load(f)["rows"]


if __name__ == "__main__":
    if sys.argv[1:] == ["--record"]:
        os.makedirs(os.path.dirname(REF), exist_ok=True)
        with open(REF, "w") as f:
            json.dump({"base": BASE, "rows": collect_base()}, f, indent=1, sort_keys=True)
            f.write("\n")
        print("wrote", REF)
        sys.exit(0)
    print(__doc__.strip())
    sys.exit(2)
