#!/usr/bin/env python3
"""--test APP --tree PATH: the worktree's HEAD commit is what the sandbox runs (throwaway repos only)."""
import os, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nfua_shell as S
import snapshot

fails = total = 0


def check(name, ok, detail=""):
    global fails, total
    total += 1
    fails += not ok
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "  (%s)" % detail if not ok else ""))


def git(cwd, *a):
    return subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@t", *a],
                          capture_output=True, text=True, check=True).stdout.strip()


with tempfile.TemporaryDirectory() as d:
    main = os.path.join(d, "w10treeapp")
    os.makedirs(main)
    git(main, "init", "-q", "-b", "main")
    open(os.path.join(main, "which.txt"), "w").write("live\n")
    git(main, "add", "."); git(main, "commit", "-qm", "live")
    dev = os.path.join(d, "w10treeapp-dev")
    git(main, "worktree", "add", "-q", "-b", "dev", dev)
    open(os.path.join(dev, "which.txt"), "w").write("dev commit\n")
    git(dev, "commit", "-qam", "dev")
    open(os.path.join(dev, "which.txt"), "w").write("uncommitted dev edit\n")      # never exported
    app = {"id": "w10treeapp", "dir": "w10treeapp", "path": main}
    src = S.tree_sources(dev, [app])
    check("tree_sources maps the worktree to its app", src == {"w10treeapp": os.path.realpath(dev)}, src)
    other = {"id": "other", "dir": "other", "path": d}
    try:
        S.tree_sources(dev, [other])
        check("a worktree of another app is refused", False)
    except SystemExit as e:
        check("a worktree of another app is refused", "none of the named apps" in str(e), e)
    dest = os.path.join(d, "tree", "projects")
    done = snapshot.build_tree(dest, live=True, sources=src)
    got = open(os.path.join(dest, "w10treeapp", "which.txt")).read().strip()
    check("the export holds the worktree's HEAD commit (not its edit, not the live folder)", got == "dev commit", got)
    row = [x for x in done if x["dir"] == "w10treeapp"]
    check("the run report names the commit and the worktree", row and row[0]["commit"] == git(dev, "rev-parse", "--short", "HEAD")
          and row[0].get("from") == os.path.realpath(dev), row)
    check("the live folder is untouched", open(os.path.join(main, "which.txt")).read().strip() == "live")
    check("other projects are links to their folders", os.path.islink(os.path.join(dest, "win10shell")))
# a suite that snapshots the others itself (snapshots = true) still runs its own files from the export
import io, contextlib, types
work = tempfile.mkdtemp(prefix="w10shell-tree-")
try:
    exp = os.path.join(work, "projects", "w10treeapp")
    os.makedirs(os.path.join(exp, "tests"))
    open(os.path.join(exp, "tests", "where.sh"), "w").write("echo \"cwd=$PWD\"; echo '1 passed, 0 failed'\n")
    app = {"id": "w10treeapp", "dir": "w10treeapp", "path": "/nonexistent-live-folder", "test": []}
    t = {"name": "self", "cmd": "bash tests/where.sh", "timeout": 30, "snapshots": True}
    args = types.SimpleNamespace(live_tree=False, force=True, tree_dirs={"w10treeapp"}, first_slot=None, json=False)
    S.CACHE = os.path.join(work, "cache")
    os.makedirs(S.CACHE)
    res, skipped = [], []
    with contextlib.redirect_stdout(io.StringIO()):
        S.run_all([app], {"w10treeapp": set()}, [(app, t)], args, work, res, skipped, os.path.join(work, "projects"))
    log = open(res[0]["log"]).read() if res else ""
    check("--tree: a snapshots suite of the tested app runs from the export, not the live folder",
          res and res[0]["ok"] and ("cwd=" + os.path.realpath(exp)) in log, log[-200:])
finally:
    shutil.rmtree(work, ignore_errors=True)
# repeated --tree: one worktree per repo; the library's tree counts without the library being named
with tempfile.TemporaryDirectory() as d:
    made = {}
    for name in ("w10lib", "w10appx"):
        m = os.path.join(d, name)
        os.makedirs(m)
        git(m, "init", "-q", "-b", "main")
        open(os.path.join(m, "f"), "w").write("x\n")
        git(m, "add", "."); git(m, "commit", "-qm", "c")
        w = os.path.join(d, name + "-dev")
        git(m, "worktree", "add", "-q", "-b", "dev", w)
        w2 = os.path.join(d, name + "-dev2")
        git(m, "worktree", "add", "-q", "-b", "dev2", w2)
        made[name] = (m, w, w2)
    lib = {"id": "common", "dir": "w10lib", "path": made["w10lib"][0], "kind": "library"}
    appx = {"id": "appx", "dir": "w10appx", "path": made["w10appx"][0], "kind": "ondemand"}
    got = S.trees_sources([made["w10lib"][1], made["w10appx"][1]], [appx], [lib, appx])
    check("two --tree: library + app, each to its own repo",
          got == {"w10lib": os.path.realpath(made["w10lib"][1]), "w10appx": os.path.realpath(made["w10appx"][1])}, got)
    try:
        S.trees_sources([made["w10appx"][1], made["w10appx"][2]], [appx], [lib, appx])
        check("two worktrees of one repo are refused", False)
    except SystemExit as e:
        check("two worktrees of one repo are refused", "two worktrees" in str(e), str(e))
    got = S.brand_targets([lib, appx], ["appx"], {"w10appx": "/x"})
    check("brand targets use each repo's tree", got == [("w10appx", "/x")], got)
    import io, contextlib
    orig = S.load_apps
    S.load_apps = lambda: [lib, appx]
    try:
        seen = {}
        def fake(apps, a):
            seen["trees"] = list(a.trees)
            return 0
        old = S.cmd_test
        S.cmd_test = fake
        try:
            S.main(["--test", "appx", "--tree", "/p1", "--tree=/p2"])
        finally:
            S.cmd_test = old
    finally:
        S.load_apps = orig
    check("--tree is repeatable on the command line", seen.get("trees") == ["/p1", "/p2"], seen)

print("%d passed, %d failed" % (total - fails, fails))
sys.exit(1 if fails else 0)
