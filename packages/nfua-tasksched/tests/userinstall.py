#!/usr/bin/env python3
"""The user install before and after the package staging (NFUA OS M3): `install.py`, `--status`, `--undo`
in a fresh throwaway HOME, every written file (sha256 of its text with the tree, HOME and library paths
replaced by placeholders) and every output line. The reference of BASE (the last commit before
`install.py --system`) is stored in tests/data/ because the harness tests an export without git history;
where git has BASE, the reference is made again from it and must equal the stored file.

    python3 tests/userinstall.py --record      write tests/data/user-install-<BASE>.json from git BASE
    import userinstall; userinstall.collect(tree) / userinstall.reference()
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
BASE = "ff58dae"                           # the last commit before install.py --system
REF = os.path.join(HERE, "data", "user-install-%s.json" % BASE)
STEPS = ([], ["--status"], ["--undo"], ["--status"])
VOLATILE = ("install-state.json",)         # times inside: only that it is there counts
CACHE_SUFFIX = (".cache",)                 # icon / desktop caches: only that they are there counts


def _lib():
    return os.environ.get("NFUA_COMMON") or ""


def _norm(text, tree, home):
    for a, b in ((tree, "<tree>"), (os.path.realpath(tree), "<tree>"), (home, "<home>"),
                 (os.path.realpath(home), "<home>")):
        text = text.replace(a, b)
    lib = _lib()
    if lib:
        text = text.replace(os.path.realpath(lib), "<lib>").replace(lib, "<lib>")
    return text


def _files(home, tree):
    out = {}
    for d, dirs, names in os.walk(home):
        dirs.sort()
        for n in sorted(names) + [x for x in dirs if os.path.islink(os.path.join(d, x))]:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, home)
            if os.path.islink(p):
                out[rel] = "link " + _norm(os.readlink(p), tree, home)
            elif n in VOLATILE or n.endswith(CACHE_SUFFIX):
                out[rel] = "present"
            else:
                with open(p, "rb") as f:
                    raw = f.read()
                try:
                    raw = _norm(raw.decode("utf-8"), tree, home).encode("utf-8")
                except UnicodeDecodeError:
                    pass
                mode = "x" if os.access(p, os.X_OK) else "-"
                out[rel] = mode + " " + hashlib.sha256(raw).hexdigest()
    return out


def collect(tree):
    """The user install's steps run from TREE in a fresh HOME: [[args, rc, output, files after]]."""
    top = tempfile.mkdtemp(prefix="nfua-userinstall-")
    try:
        home = os.path.join(top, "home")
        os.makedirs(home)
        env = {"PATH": os.environ.get("PATH") or "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": home,
               "XDG_CONFIG_HOME": os.path.join(home, ".config"), "XDG_DATA_HOME": os.path.join(home, ".local", "share"),
               "XDG_CACHE_HOME": os.path.join(home, ".cache"), "XDG_STATE_HOME": os.path.join(home, ".local", "state"),
               "XDG_RUNTIME_DIR": os.path.join(top, "run"), "NFUA_COMMON_INSTALL_FENCE": home,
               "QT_QPA_PLATFORM": "offscreen", "QT_NO_XDG_DESKTOP_PORTAL": "1"}
        os.makedirs(env["XDG_RUNTIME_DIR"], mode=0o700)
        if _lib():
            env["NFUA_COMMON"] = _lib()
        rows = []
        for args in STEPS:
            r = subprocess.run([sys.executable, "-B", os.path.join(tree, "install.py")] + list(args), cwd=tree, env=env,
                               capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
            rows.append([list(args), r.returncode, _norm(r.stdout + r.stderr, tree, home), _files(home, tree)])
        return rows
    finally:
        shutil.rmtree(top, ignore_errors=True)


def have_base():
    if not os.path.isdir(os.path.join(ROOT, ".git")) and not os.path.isfile(os.path.join(ROOT, ".git")):
        return False
    return subprocess.run(["git", "-C", ROOT, "cat-file", "-e", BASE + "^{commit}"], capture_output=True).returncode == 0


def collect_base():
    """The steps run from an export of BASE (needs the git history)."""
    arc = subprocess.run(["git", "-C", ROOT, "archive", BASE], capture_output=True, check=True).stdout
    top = tempfile.mkdtemp(prefix="nfua-userinstall-base-")
    try:
        tree = os.path.join(top, os.path.basename(ROOT.rstrip("/")).replace("-dev", ""))
        os.makedirs(tree)
        with tarfile.open(fileobj=io.BytesIO(arc)) as t:
            t.extractall(tree, filter="data")
        return collect(tree)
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
