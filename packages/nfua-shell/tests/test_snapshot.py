#!/usr/bin/python3
"""Commit snapshots (snapshot.py): a dirty project is run from its last commit, its working
tree is neither used nor touched.  Works on throwaway git repos in a temp folder only; no
screen, no real project is read.  Run: python3 tests/test_snapshot.py"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
T = tempfile.mkdtemp(prefix="w10snap-", dir=os.path.join(os.path.expanduser("~"), ".cache"))
FAKE = os.path.join(T, "projects")
os.makedirs(FAKE)
os.environ["NFUA_SHELL_ROOT"] = os.environ["WIN10SHELL_ROOT"] = FAKE     # both: the new name is read first
sys.path.insert(0, os.path.dirname(HERE))
import snapshot as S

n_fail = n_pass = 0


def check(name, ok, why=""):
    global n_pass, n_fail
    n_pass, n_fail = n_pass + bool(ok), n_fail + (not ok)
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "  (%s)" % why if why else ""), flush=True)


def git(repo, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_GLOBAL="/dev/null", GIT_OPTIONAL_LOCKS="0")
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, env=env).stdout


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def read(path):
    with open(path) as f:
        return f.read()


def make_repo(name, files, ignore=""):
    repo = os.path.join(FAKE, name)
    os.makedirs(repo)
    git(repo, "init", "-q")
    for rel, text in files.items():
        write(os.path.join(repo, rel), text)
    if ignore:
        write(os.path.join(repo, ".gitignore"), ignore)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "first")
    return repo


def fingerprint(folder):
    """Every file under `folder` (the .git folder too): path, size, mtime, content hash."""
    h = hashlib.sha256()
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        for f in sorted(files):
            p = os.path.join(root, f)
            st = os.lstat(p)
            h.update(("%s %d %d " % (os.path.relpath(p, folder), st.st_size, st.st_mtime_ns)).encode())
            if not os.path.islink(p):
                with open(p, "rb") as fh:
                    h.update(hashlib.sha256(fh.read()).digest())
    return h.hexdigest()


try:
    # project names must be ones apps.toml knows; the repos are fakes
    dirty = make_repo("nfua-paint", {"run.py": "committed\n", "lib/old.py": "old\n", "gone.py": "still here\n"},
                      ignore="build/\n*.log\n__pycache__/\nbig/\n")
    clean = make_repo("nfua-calc", {"run.py": "calc\n"})
    always = make_repo("nfua-notepad", {"notepad.py": "note\n"})
    other = make_repo("somethingelse", {"a.txt": "a\n"})
    write(os.path.join(FAKE, "loose.txt"), "a loose file\n")
    # the chat is editing: a changed file, a new file, a deleted file, a staged change
    write(os.path.join(dirty, "run.py"), "EDITED, not committed\n")
    write(os.path.join(dirty, "new_feature.py"), "work in progress\n")
    os.remove(os.path.join(dirty, "gone.py"))
    write(os.path.join(dirty, "lib/old.py"), "staged edit\n")
    git(dirty, "add", "lib/old.py")
    # files git ignores: build results (kept), caches (left out), something huge (left out, named)
    write(os.path.join(dirty, "build/app.bin"), "built\n")
    write(os.path.join(dirty, "trace.log"), "log\n")
    write(os.path.join(dirty, "__pycache__/run.cpython-313.pyc"), "x")
    write(os.path.join(dirty, "build/__pycache__/x.pyc"), "x")
    with open(os.path.join(dirty, "big.tmp"), "w") as f:
        pass
    os.makedirs(os.path.join(dirty, "big"))
    with open(os.path.join(dirty, "big/blob"), "wb") as f:
        f.truncate(S.IGNORED_LIMIT + 1)
    write(os.path.join(other, "a.txt"), "changed\n")            # dirty, but no project of the shell
    time.sleep(0.05)
    status_before = git(dirty, "status", "--porcelain")
    head = git(dirty, "rev-parse", "--short", "HEAD").strip()
    before = {r: fingerprint(r) for r in (dirty, clean, always, other)}

    # 1 the tree
    dest = os.path.join(T, "tree")
    done = S.build_tree(dest)
    by = {d["dir"]: d for d in done}
    check("only the dirty project is a snapshot", sorted(by) == ["nfua-paint"], str(sorted(by)))
    check("it names the commit and the number of changes left out",
          by.get("nfua-paint", {}).get("commit") == head and by["nfua-paint"]["changed"] == 5, str(by))
    snap = os.path.join(dest, "nfua-paint")
    check("the snapshot is a real folder, not a link", os.path.isdir(snap) and not os.path.islink(snap))
    check("a changed file has its committed text", read(os.path.join(snap, "run.py")) == "committed\n")
    check("a staged change is not in it", read(os.path.join(snap, "lib/old.py")) == "old\n")
    check("a deleted file is back", os.path.isfile(os.path.join(snap, "gone.py")))
    check("a new uncommitted file is not in it", not os.path.exists(os.path.join(snap, "new_feature.py")))
    check("it has no .git folder", not os.path.exists(os.path.join(snap, ".git")))
    check("ignored build results are copied", read(os.path.join(snap, "build/app.bin")) == "built\n"
          and os.path.isfile(os.path.join(snap, "trace.log")))
    check("__pycache__ is left out", not os.path.exists(os.path.join(snap, "__pycache__"))
          and not os.path.exists(os.path.join(snap, "build/__pycache__")))
    check("a huge ignored folder is left out and named", not os.path.exists(os.path.join(snap, "big"))
          and any(l.startswith("big ") for l in by["nfua-paint"]["left"]), str(by["nfua-paint"]["left"]))
    for name in ("nfua-calc", "nfua-notepad"):
        p = os.path.join(dest, name)
        check("clean project %s is a link to its folder" % name,
              os.path.islink(p) and os.readlink(p) == os.path.join(FAKE, name))
    p = os.path.join(dest, "somethingelse")
    check("a dirty folder that is no shell project stays a link", os.path.islink(p))
    check("loose files of the folder are linked too", os.path.islink(os.path.join(dest, "loose.txt")))
    check("the tree lists its snapshots", S.read_list(dest) == [
        {"dir": "nfua-paint", "commit": head, "changed": "5"}], str(S.read_list(dest)))

    # 2 nothing real was touched
    for r in (dirty, clean, always, other):
        check("working tree and .git of %s are byte-identical (size, time, content)" % os.path.basename(r),
              fingerprint(r) == before[r])
    check("git status of the dirty project is as before", git(dirty, "status", "--porcelain") == status_before)
    check("nothing was stashed, no worktree added", git(dirty, "stash", "list") == ""
          and len(git(dirty, "worktree", "list").splitlines()) == 1)
    # writing into the snapshot does not reach the working tree
    write(os.path.join(snap, "run.py"), "scribble\n")
    check("a write into the snapshot does not reach the working tree",
          read(os.path.join(dirty, "run.py")) == "EDITED, not committed\n")

    # 3 launchers of the sandbox
    bindir = os.path.join(T, "bin")
    os.makedirs(bindir)
    os.symlink(os.path.join(FAKE, "nfua-paint", "run.py"), os.path.join(bindir, "paint"))
    os.symlink(os.path.join(FAKE, "nfua-calc", "run.py"), os.path.join(bindir, "calc"))
    starter = os.path.join(T, "starter")                    # stands for a small compiled starter
    with open(starter, "wb") as f:
        f.write(b"\x7fELF\0\0" + os.path.join(FAKE, "nfua-paint", "run.py").encode() + b"\0more")
    os.symlink(starter, os.path.join(bindir, "nfua-paint"))
    program = os.path.join(T, "program")                    # stands for a compiled app (no script inside)
    with open(program, "wb") as f:
        f.write(b"\x7fELF\0\0nothing to see")
    os.symlink(program, os.path.join(bindir, "nfua-paint-gpu"))
    notes = S.repoint_launchers(bindir, dest, done)
    check("a launcher link of the snapshotted project starts the snapshot",
          os.readlink(os.path.join(bindir, "paint")) == os.path.join(snap, "run.py"))
    check("a launcher of a clean project is left alone",
          os.readlink(os.path.join(bindir, "calc")) == os.path.join(FAKE, "nfua-calc", "run.py"))
    w = os.path.join(bindir, "nfua-paint")
    check("a compiled starter is replaced by a starter of the snapshot's script",
          not os.path.islink(w) and os.path.join(snap, "run.py") in read(w) and os.access(w, os.X_OK))
    check("the real starter file is untouched", open(starter, "rb").read().startswith(b"\x7fELF"))
    check("a compiled app of the project is named as used as it is",
          len(notes) == 1 and notes[0].startswith("nfua-paint-gpu is a compiled program"), str(notes))

    # 3b start files inside a snapshot name the snapshot
    svc = os.path.join(snap, "dbus", "org.example.Paint.service")
    write(svc, "[D-BUS Service]\nName=org.example.Paint\nExec=/usr/bin/python3 %s/nfua-paint/proxy.py\n" % FAKE)
    os.chmod(svc, 0o444)
    write(os.path.join(snap, "notes.txt"), "see %s/nfua-paint\n" % FAKE)
    outside = os.path.join(T, "outside")
    write(os.path.join(outside, "x.desktop"), "Exec=%s/nfua-paint/run.py\n" % FAKE)
    os.symlink(outside, os.path.join(snap, "linked"))
    n = S.repoint_files(dest, done)
    check("a D-Bus activation file in the snapshot starts the snapshot's program (also a read-only one)",
          n == 1 and "Exec=/usr/bin/python3 %s/nfua-paint/proxy.py" % dest in read(svc), "%d %s" % (n, read(svc)))
    check("other files and folders behind a link are not rewritten",
          FAKE in read(os.path.join(snap, "notes.txt")) and FAKE in read(os.path.join(outside, "x.desktop")))
    check("a second pass changes nothing", S.repoint_files(dest, done) == 0)
    os.remove(os.path.join(snap, "linked"))

    # 4 removing the tree
    S.remove_tree(dest)
    check("the tree is removed", not os.path.exists(dest))
    for r in (clean, always, other):
        check("…and %s, which was only linked, is still whole" % os.path.basename(r), fingerprint(r) == before[r])
    check("…and the dirty working tree too", fingerprint(dirty) == before[dirty])
    for bad in (FAKE, dirty, T):
        try:
            S.remove_tree(bad)
            refused = False
        except RuntimeError:
            refused = True
        check("remove refuses %s" % os.path.relpath(bad, T), refused and os.path.isdir(bad))

    # 5 options
    dest2 = os.path.join(T, "tree2")
    done2 = S.build_tree(dest2, always={"nfua-notepad"})
    check("--always snapshots a clean project too", sorted(d["dir"] for d in done2) == ["nfua-notepad", "nfua-paint"]
          and read(os.path.join(dest2, "nfua-notepad", "notepad.py")) == "note\n"
          and not os.path.islink(os.path.join(dest2, "nfua-notepad")))
    S.remove_tree(dest2)
    dest3 = os.path.join(T, "tree3")
    done3 = S.build_tree(dest3, live=True)
    check("--live-tree: no snapshot, every project a link", done3 == []
          and os.path.islink(os.path.join(dest3, "nfua-paint")))
    out = subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "snapshot.py"), "tree",
                          os.path.join(T, "tree4")], capture_output=True, text=True)
    check("the command prints project, commit and changes left out",
          "from a snapshot: nfua-paint at commit %s (5 uncommitted changes left out)" % head in out.stdout
          and "not copied: big" in out.stdout and out.returncode == 0, out.stdout + out.stderr)
    try:
        S.build_tree(dest3)
        again = False
    except RuntimeError:
        again = True
    check("building over an existing folder is refused", again)

    # 6 the watcher of the whole-shell test: a sandbox program running a working-tree file is seen
    w = os.path.join(T, "w")
    os.makedirs(os.path.join(w, "home"))
    env = dict(os.environ, W=w, C=os.path.join(T, "tree4"), REALC=FAKE, TOKEN="t", HOME=os.path.join(w, "home"),
               DISPLAY=":987", XDG_RUNTIME_DIR=os.path.join(w, "run"))
    code = r'''
import subprocess, sys, threading, time, os
sys.argv = ["x"]
import shell_inner as I
stop = threading.Event()
threading.Thread(target=I.watch_strays, args=(stop,), daemon=True).start()
run = lambda path: subprocess.Popen(["/bin/sh", "-c", "sleep 20; :", "sh", path])
ok = run(os.path.join(I.C, "nfua-paint", "run.py"))         # the snapshot: fine
bad = run(os.path.join(I.REALC, "nfua-paint", "run.py"))    # the working tree
calc = run(os.path.join(I.REALC, "nfua-calc", "run.py"))    # clean project: fine
time.sleep(2.2); stop.set()
for p in (ok, bad, calc): p.kill()
print(sorted(set(I.strays.values())), len(I.strays))
'''
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=HERE, timeout=60)
    check("the shell test's watcher sees a program run from the working tree, and only that one",
          r.stdout.strip() == "['nfua-paint'] 1", (r.stdout + r.stderr)[-300:])
    # the apps folder, as seen by a copy of win10shell inside a commit export
    real = os.path.join(T, "real-apps")
    os.makedirs(os.path.join(real, "nfua-paint"))
    exp = os.path.join(T, "committed-5", "tree")
    os.makedirs(os.path.join(exp, "win10shell"))
    os.symlink(os.path.join(real, "nfua-paint"), os.path.join(exp, "nfua-paint"))
    saved = {k: os.environ.pop(k) for k in ("NFUA_SHELL_ROOT", "WIN10SHELL_ROOT", "NFUA_APPS_DIR") if k in os.environ}
    try:
        check("apps folder: the parent of win10shell's folder", S.apps_root(os.path.join(real, "win10shell")) == real)
        check("apps folder inside a commit export: found through the export's links",
              S.apps_root(os.path.join(exp, "win10shell")) == os.path.realpath(real), S.apps_root(os.path.join(exp, "win10shell")))
        os.environ["NFUA_APPS_DIR"] = "/x/apps"
        check("apps folder: $NFUA_APPS_DIR overrides", S.apps_root(os.path.join(real, "win10shell")) == "/x/apps")
        os.environ["WIN10SHELL_ROOT"] = "/y/apps"
        check("apps folder: $WIN10SHELL_ROOT (the old name) comes before $NFUA_APPS_DIR",
              S.apps_root(os.path.join(real, "win10shell")) == "/y/apps")
        os.environ["NFUA_SHELL_ROOT"] = "/z/apps"
        check("apps folder: $NFUA_SHELL_ROOT (set by nfua-shell for its suites) comes first",
              S.apps_root(os.path.join(real, "win10shell")) == "/z/apps")
    finally:
        for k in ("NFUA_APPS_DIR", "WIN10SHELL_ROOT", "NFUA_SHELL_ROOT"):
            os.environ.pop(k, None)
        os.environ.update(saved)
    # an ignored log folder with a socket and a FIFO a test left behind (edge-grab's testlogs-*/run/snap.sock)
    import socket as _socket
    sock_repo = make_repo("sockrepo", {"a.py": "x = 1\n"}, ignore="logs/\n")
    os.makedirs(os.path.join(sock_repo, "logs", "run"))
    write(os.path.join(sock_repo, "logs", "kept.txt"), "kept\n")
    os.mkfifo(os.path.join(sock_repo, "logs", "run", "pipe"))
    _s = _socket.socket(_socket.AF_UNIX)
    _s.bind(os.path.join(sock_repo, "logs", "run", "snap.sock"))
    try:
        _commit, _left = S.snapshot(sock_repo, os.path.join(T, "sockcopy"))
        ok = os.path.exists(os.path.join(T, "sockcopy", "logs", "kept.txt")) and \
            not os.path.lexists(os.path.join(T, "sockcopy", "logs", "run", "snap.sock")) and \
            not os.path.lexists(os.path.join(T, "sockcopy", "logs", "run", "pipe"))
        check("a socket / FIFO in an ignored folder is left out, the rest copied", ok)
    except Exception as e:
        check("a socket / FIFO in an ignored folder is left out, the rest copied", False, repr(e)[:200])
    finally:
        _s.close()
finally:
    assert T.startswith(os.path.join(os.path.expanduser("~"), ".cache", "w10snap-"))
    shutil.rmtree(T)

print("\n%d checks passed, %d failed" % (n_pass, n_fail))
sys.exit(1 if n_fail else 0)
