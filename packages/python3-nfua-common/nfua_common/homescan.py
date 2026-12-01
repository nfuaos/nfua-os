"""Code that takes the account's home from the password database or a fixed name (0.2.2; report
only, for the doctor).

A test sandbox moves `$HOME` and the `XDG_*_HOME` folders; code that asks the password database
for the home (the pw_dir field through the pwd module, or field 6 of getent passwd in a shell
script) or expands a fixed user name (a tilde followed by a name) still reaches the user's REAL files from inside a test
(Game Mode's old tests wrote into the real `~/.local/state` that way, 2026-11-19).

    python3 -m nfua_common.homescan [--json] [--all] [DIR...]      # default: every project in <apps>

A hit is skipped when the same line also honours `$HOME` (`os.environ.get("HOME") or pwd...`,
`${HOME:-...}`), builds the library's own path (the "Finding the library" lines: `NFUA_COMMON` /
`nfua-common` on the line), or carries `home-scan: ok` with the reason (a guard that needs the
real home on purpose). Files: tracked files of a git checkout (else every file), `*.py`, `*.sh`
and files with a python / sh / bash first line. `--all` also scans `*-dev` worktrees.
Exit status: 0 no hit, 1 hits (report only: nothing is changed).
"""
import json
import os
import re
import subprocess
import sys

from nfua_common import legacy

PATTERNS = (
    ("pwd", re.compile(r"\bget(?:pwuid|pwnam)\s*\([^()]*(?:\([^()]*\)[^()]*)*\)\s*(?:\.\s*pw_dir|\[5\])")),
    ("getent", re.compile(r"getent\s+passwd\b.*(?:cut\s+-d\s*:?\s*-f\s*6|-f6|\$6)")),
    ("fixed name", re.compile(r"""(?:expanduser\(\s*["']~[A-Za-z_][\w.-]*|(?<![\w$])~[a-z_][a-z0-9_.-]*/)""")),
)
SKIP_LINE = re.compile(r"""home-scan:\s*ok|NFUA_COMMON|nfua-common|environ(?:\.get)?\s*[\[(]\s*["']HOME["']|\$\{HOME:-|\$HOME\b""")
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv"}


def _is_code(path):
    if path.endswith((".py", ".sh")):
        return True
    try:
        with open(path, "rb") as f:
            first = f.readline(200)
    except OSError:
        return False
    return first.startswith(b"#!") and any(w in first for w in (b"python", b"sh"))


def files(folder):
    """The code files of FOLDER (git-tracked ones when it is a checkout)."""
    try:
        r = subprocess.run(["git", "-C", folder, "ls-files", "-z"], capture_output=True, timeout=60,
                           env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
        names = [n for n in r.stdout.decode("utf-8", "replace").split("\0") if n] if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        names = None
    if names is None:
        names = []
        for d, dirs, fs in os.walk(folder):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
            names += [os.path.relpath(os.path.join(d, f), folder) for f in fs]
    out = []
    for n in sorted(names):
        p = os.path.join(folder, n)
        if os.path.isfile(p) and not os.path.islink(p) and _is_code(p):
            out.append(n)
    return out


def _library_names():
    """The library's folder and variable names, old ones too (the "Finding the library" lines)."""
    olds = legacy.old("folder", "nfua-common") + legacy.old("env", "NFUA_COMMON")
    return re.compile("|".join(re.escape(o) for o in olds)) if olds else None


def scan_text(text):
    """[(line number, kind, line)] of the hits in TEXT."""
    hits, lib = [], _library_names()
    for i, line in enumerate(text.splitlines(), 1):
        if SKIP_LINE.search(line) or (lib is not None and lib.search(line)):
            continue
        for kind, rx in PATTERNS:
            if rx.search(line):
                hits.append((i, kind, line.strip()[:200]))
                break
    return hits


def scan(folders):
    """{"hits": [{"project", "file", "line", "kind", "test", "text"}], "files": n, "projects": [...]}"""
    out, count = [], 0
    for folder in folders:
        project = os.path.basename(os.path.normpath(folder))
        for rel in files(folder):
            try:
                with open(os.path.join(folder, rel), encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            count += 1
            for n, kind, line in scan_text(text):
                parts = rel.split(os.sep)
                out.append({"project": project, "file": rel, "line": n, "kind": kind,
                            "test": "tests" in parts or os.path.basename(rel).startswith("test"), "text": line})
    return {"hits": out, "files": count, "projects": [os.path.basename(os.path.normpath(f)) for f in folders]}


def projects(apps_dir=None, dev=False):
    """Every project folder in <apps> (no `*-dev` worktrees unless DEV)."""
    base = apps_dir or legacy.apps_dir()
    out = []
    for n in sorted(os.listdir(base)):
        p = os.path.join(base, n)
        if os.path.isdir(p) and not n.startswith(".") and (dev or not n.endswith("-dev")):
            out.append(p)
    return out


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="python3 -m nfua_common.homescan",
                                 description="report code that takes the home from the password database")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--all", action="store_true", help="also the *-dev worktrees")
    ap.add_argument("dirs", nargs="*")
    a = ap.parse_args(argv)
    folders = [os.path.abspath(d) for d in a.dirs] or projects(dev=a.all)
    rep = scan(folders)
    if a.json:
        print(json.dumps(rep, indent=1))
    else:
        for h in rep["hits"]:
            print("%s/%s:%d  [%s%s]  %s" % (h["project"], h["file"], h["line"], h["kind"], ", test" if h["test"] else "", h["text"]))
        print("%d hit(s) in %d file(s) of %d project(s)" % (len(rep["hits"]), rep["files"], len(rep["projects"])))
    return 1 if rep["hits"] else 0


if __name__ == "__main__":
    sys.exit(main())
