#!/usr/bin/python3
"""Commit snapshots: run a project from its last commit while its chat edits the working tree.

A "source tree" is a folder that looks like <apps>: one entry per entry of the real folder.
A project that has uncommitted changes (or is named with --always) is a real folder holding
its last commit (`git archive HEAD`); everything else is a link to the real folder.  Nothing
is ever written to a real working tree, index or stash: the only git commands used are
`status`, `rev-parse`, `ls-files` and `archive`.

A snapshot = the tracked files of HEAD + the files git ignores (build results, which no commit
holds), copied from the working tree up to IGNORED_LIMIT per project; __pycache__ is left out.
New files that are neither committed nor ignored are work in progress and are left out.

  snapshot.py tree DEST [--live-tree] [--always DIR…] [--bin BINDIR]
      build DEST; print one line per snapshot.  --bin: re-point the launchers in BINDIR
      (links or compiled starters of a snapshotted project) into DEST.
  snapshot.py remove DEST
"""
import os
import re
import shutil
import stat
import subprocess
import sys
import tomllib

HERE = os.path.dirname(os.path.realpath(__file__))
HOME = os.path.expanduser("~") if not os.environ.get("REAL_HOME") else os.environ["REAL_HOME"]


LEGACY = os.path.join(HERE, "legacy-names.txt")
_LEGACY_CACHE = {}


def _read_legacy(kind, path):
    out = {}
    try:
        with open(path or LEGACY, encoding="utf-8") as f:
            for line in f:
                words = line.split("#", 1)[0].split()
                if len(words) >= 3 and words[0] == kind:
                    out.setdefault(words[1], []).extend(words[2:])
    except OSError:
        pass
    return out


def legacy_names(kind="folder", path=None):
    """{new: [old, ...]} of one kind of row of legacy-names.txt (the move to NFUA OS; read once)."""
    key = (kind, path or LEGACY)
    if key not in _LEGACY_CACHE:
        _LEGACY_CACHE[key] = _read_legacy(kind, path)
    return _LEGACY_CACHE[key]


def apps_root(here=HERE):
    """The folder holding every app: $NFUA_SHELL_ROOT (or a compat root variable named in
    legacy-names.txt), else $NFUA_APPS_DIR (the library's name), else the parent of nfua-shell's
    own folder.  Inside a commit export (~/.cache/nfua-shell/committed-N/<tree>/nfua-shell, run
    without a root variable) the export's links lead back to the real folder."""
    legacy_root = next((os.environ.get(o.upper() + "_ROOT")
                        for o in legacy_names("command").get("nfua-shell", ())), None)
    env = os.environ.get("NFUA_SHELL_ROOT") or legacy_root or os.environ.get("NFUA_APPS_DIR")
    if env:
        return os.path.expanduser(env)
    parent = os.path.dirname(here)
    if re.search(r"/committed-\d+$", os.path.dirname(parent)):
        try:
            for n in sorted(os.listdir(parent)):
                p = os.path.join(parent, n)
                if os.path.islink(p) and os.path.isdir(p):
                    return os.path.dirname(os.path.realpath(p))
        except OSError:
            pass
    return parent


ROOT = apps_root()
IGNORED_LIMIT = 20 * 1024 * 1024
LIST = ".snapshots"             # DEST/.snapshots: dir <tab> commit <tab> changed, one line per snapshot


def git(repo, *args, text=True):
    # GIT_OPTIONAL_LOCKS=0: not even the index refresh that `git status` would do
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=text, timeout=120,
                          env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))


def folder_name(name, base=None, table=None):
    """The folder an app really has under BASE (default: the apps folder): its new name when that
    exists, else the first old name that exists, else the new name.  An old name is turned into the
    new one first, so either may be given."""
    table = legacy_names() if table is None else table
    new = next((n for n, olds in table.items() if name in olds), name)
    base = ROOT if base is None else base
    for cand in [new] + table.get(new, []):
        if os.path.lexists(os.path.join(base, cand)):
            return cand
    return new


def command_name(name, bindir=None, table=None):
    """A command's name as it exists now in BINDIR (default ~/.local/bin): its new name when that
    is installed, else the first old name that is, else the new name (old names map to new first)."""
    table = legacy_names("command") if table is None else table
    new = next((n for n, olds in table.items() if name in olds), name)
    bindir = os.path.join(HOME, ".local", "bin") if bindir is None else bindir
    for cand in [new] + table.get(new, []):
        if os.path.lexists(os.path.join(bindir, cand)):
            return cand
    return new


def project_dirs():
    """Folders named in apps.toml (as they exist now), except this project (it runs the test)."""
    with open(os.path.join(HERE, "apps.toml"), "rb") as f:
        dirs = {folder_name(a["dir"]) for a in tomllib.load(f)["app"]}
    return sorted(dirs - {os.path.basename(HERE)})


def changed(repo):
    """Number of uncommitted changes, or None when it is not a git repo with a commit."""
    if git(repo, "rev-parse", "--verify", "-q", "HEAD").returncode != 0:
        return None
    r = git(repo, "status", "--porcelain")
    return None if r.returncode != 0 else len([l for l in r.stdout.splitlines() if l.strip()])


def size_of(p):
    if os.path.islink(p) or not os.path.isdir(p):
        return os.lstat(p).st_size
    total = 0
    for root, _dirs, files in os.walk(p):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def _not_copied(folder, names):
    """copytree's ignore: __pycache__ and anything that is not a file, folder or link (a socket or
    FIFO a test left in an ignored log folder, e.g. edge-grab's testlogs-*/run/snap.sock)."""
    out = set()
    for n in names:
        if n == "__pycache__":
            out.add(n)
            continue
        try:
            m = os.lstat(os.path.join(folder, n)).st_mode
        except OSError:
            out.add(n)
            continue
        if not (stat.S_ISREG(m) or stat.S_ISDIR(m) or stat.S_ISLNK(m)):
            out.add(n)
    return out


def snapshot(repo, dest):
    """HEAD of `repo` into the new folder `dest`.  Returns (short commit, [left-out notes])."""
    os.makedirs(dest)
    commit = git(repo, "rev-parse", "--short", "HEAD").stdout.strip()
    a = subprocess.Popen(["git", "-C", repo, "archive", "--format=tar", "HEAD"], stdout=subprocess.PIPE)
    t = subprocess.run(["tar", "-x", "-C", dest], stdin=a.stdout)
    a.stdout.close()
    if a.wait() != 0 or t.returncode != 0:
        raise RuntimeError("git archive of %s failed" % repo)
    left, used = [], 0
    out = git(repo, "ls-files", "-z", "-o", "-i", "--exclude-standard", "--directory").stdout
    for rel in [r for r in out.split("\0") if r]:
        name = rel.rstrip("/")
        if os.path.basename(name) == "__pycache__" or name.endswith((".pyc", ".pyo")):
            continue
        src, dst = os.path.join(repo, name), os.path.join(dest, name)
        if os.path.lexists(dst) or not os.path.lexists(src):
            continue
        size = size_of(src)
        if used + size > IGNORED_LIMIT:
            left.append("%s (%d MB, ignored by git)" % (name, size // 1048576))
            continue
        used += size
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.isdir(src) and not os.path.islink(src):
            shutil.copytree(src, dst, symlinks=True, ignore=_not_copied)
        elif os.path.islink(src) or stat.S_ISREG(os.lstat(src).st_mode):
            shutil.copy2(src, dst, follow_symlinks=False)
    return commit, left


def build_tree(dest, live=False, always=(), sources=None):
    """Returns [{"dir", "commit", "changed", "left"}] for the projects that are snapshots.
    sources: {project dir: another worktree of it} — that worktree's HEAD is exported instead
    (`nfua-shell --test APP --tree <apps>/APP-dev`)."""
    sources = sources or {}
    if os.path.lexists(dest):
        raise RuntimeError("%s exists already" % dest)
    os.makedirs(dest)
    projects = set(project_dirs())
    done = []
    for name in sorted(os.listdir(ROOT)):
        real = os.path.join(ROOT, name)
        if name in sources:
            commit, left = snapshot(sources[name], os.path.join(dest, name))
            done.append({"dir": name, "commit": commit, "changed": changed(sources[name]) or 0, "left": left,
                         "from": sources[name]})
            continue
        n = changed(real) if (name in projects and not live and os.path.isdir(real)) else None
        if n is not None and (n or name in always):
            commit, left = snapshot(real, os.path.join(dest, name))
            done.append({"dir": name, "commit": commit, "changed": n, "left": left})
        else:
            os.symlink(real, os.path.join(dest, name))
    for name in sorted(set(sources) - {d["dir"] for d in done}):      # a source with no folder under <apps>
        if not os.path.lexists(os.path.join(dest, name)):
            commit, left = snapshot(sources[name], os.path.join(dest, name))
            done.append({"dir": name, "commit": commit, "changed": changed(sources[name]) or 0, "left": left,
                         "from": sources[name]})
    with open(os.path.join(dest, LIST), "w") as f:
        for d in done:
            f.write("%s\t%s\t%d\n" % (d["dir"], d["commit"], d["changed"]))
    return done


def read_list(dest):
    try:
        with open(os.path.join(dest, LIST)) as f:
            return [dict(zip(("dir", "commit", "changed"), l.rstrip("\n").split("\t"))) for l in f if l.strip()]
    except OSError:
        return []


def describe(done):
    return ", ".join("%s %s (%s uncommitted change%s left out)" % (
        d["dir"], d["commit"], d["changed"], "" if str(d["changed"]) == "1" else "s") for d in done)


def repoint_launchers(bindir, dest, done):
    """Launchers in the sandbox's bin folder that start a snapshotted project start the snapshot.
    Returns notes about launchers that cannot be re-pointed (compiled programs)."""
    notes = []
    names = {d["dir"] for d in done}
    for b in sorted(os.listdir(bindir)):
        p = os.path.join(bindir, b)
        target = os.path.realpath(p)
        m = re.match(re.escape(ROOT) + r"/([^/]+)/(.+)$", target)
        if m:                                           # a link into the project folder
            if m[1] in names:
                os.remove(p)
                os.symlink(os.path.join(dest, m[1], m[2]), p)
            continue
        try:
            with open(target, "rb") as f:
                data = f.read(4 * 1024 * 1024)
        except OSError:
            continue
        hits = set(re.findall(re.escape(ROOT.encode()) + rb"/([A-Za-z0-9_.-]+)/([A-Za-z0-9_./-]+\.py)", data))
        hits = {(d.decode(), s.decode()) for d, s in hits if d.decode() in names}
        if len(hits) == 1:                              # a small compiled starter of one script
            d, script = hits.pop()
            os.remove(p)
            with open(p, "w") as f:
                f.write('#!/bin/sh\nexec /usr/bin/python3 "%s" "$@"\n' % os.path.join(dest, d, script))
            os.chmod(p, 0o755)
        elif data[:4] == b"\x7fELF" and any(b == n or b.startswith(n + "-") for n in names):
            # the project's name, or it plus a suffix (nfua-taskmgr, nfua-paint-gpu): a dash inside the
            # name does not end the match
            notes.append("%s is a compiled program: its installed build is used as it is" % b)
    return notes


START_FILES = (".service", ".desktop")


def repoint_files(dest, done):
    """Start files inside the snapshots (D-Bus activation and .desktop files) that name a path in
    the real workspace folder name the same path in the tree.  A test that installs them into its
    sandbox then starts the snapshot's program, not the working tree's.  Only real folders of
    the tree are written (links to working trees are never followed).  Returns the number of
    files changed."""
    n = 0
    old, new = ROOT + "/", os.path.abspath(dest) + "/"
    for d in done:
        top = os.path.join(dest, d["dir"])
        if os.path.islink(top):
            continue
        for root, dirs, files in os.walk(top):
            dirs[:] = [x for x in dirs if not os.path.islink(os.path.join(root, x))]
            for f in files:
                p = os.path.join(root, f)
                if not f.endswith(START_FILES) or os.path.islink(p):
                    continue
                try:
                    with open(p) as fh:
                        text = fh.read()
                except (OSError, UnicodeDecodeError):
                    continue
                if old in text:
                    os.chmod(p, os.stat(p).st_mode | stat.S_IWUSR)
                    with open(p, "w") as fh:
                        fh.write(text.replace(old, new))
                    n += 1
    return n


def remove_tree(dest):
    """Remove a tree built here.  Links are removed, never followed."""
    dest = os.path.abspath(dest)
    if os.path.islink(dest) or not os.path.isfile(os.path.join(dest, LIST)):
        raise RuntimeError("%s is not a snapshot tree" % dest)
    if dest == ROOT or dest.startswith(ROOT + os.sep) or dest in (HOME, "/"):
        raise RuntimeError("refusing to remove %s" % dest)

    def writable(func, path, _exc):                      # read-only files of a snapshot
        os.chmod(path, stat.S_IRWXU)
        func(path)
    shutil.rmtree(dest, onerror=writable)


def main(argv):
    if len(argv) >= 2 and argv[0] == "tree":
        dest, live, always, bindir = argv[1], False, [], None
        rest = argv[2:]
        while rest:
            a = rest.pop(0)
            if a == "--live-tree":
                live = True
            elif a == "--bin":
                bindir = rest.pop(0)
            elif a == "--always":
                while rest and not rest[0].startswith("--"):
                    always.append(rest.pop(0))
            else:
                sys.exit("unknown argument %s" % a)
        done = build_tree(dest, live, always)
        for d in done:
            print("from a snapshot: %s at commit %s (%d uncommitted change%s left out)" % (
                d["dir"], d["commit"], d["changed"], "" if d["changed"] == 1 else "s"))
            for l in d["left"]:
                print("   not copied: %s" % l)
        if bindir:
            for n in repoint_launchers(bindir, dest, done):
                print("   " + n)
        if not done:
            print("every project runs from its working tree (%s)" % (
                "--live-tree" if live else "none has uncommitted changes"))
        return 0
    if len(argv) == 2 and argv[0] == "remove":
        remove_tree(argv[1])
        return 0
    print(__doc__.strip())
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
