#!/usr/bin/python3
"""The release checks on EXPORTED trees (M3 wave 0b): `--copyright APP --tree DIR [--json]` and
`--brand-check --tree DIR… [--shipped] [--release] [--json]` on a `git archive` export with no .git
(the ISO pipeline's build/src/<repo>), also one lying inside another repo's work tree; the shipped-file
rule; the root LICENSE field. Throwaway repos in a temp folder only."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
os.environ.setdefault("NFUA_SHELL_NO_CACHE_MOVE", "1")
import licences  # noqa: E402
import nfua_shell as S  # noqa: E402

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok    " + name)
    else:
        failed += 1
        print("FAIL  %s  %s" % (name, str(detail)[:600]))


GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
TERM = "win" + "10"                       # a banned term, built at run time (this file stays clean)


def make_repo(repo, files):
    for rel, text in files.items():
        p = os.path.join(repo, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb" if isinstance(text, bytes) else "w") as f:
            f.write(text)
    subprocess.run(["git", "init", "-q", repo], check=True, env=GIT_ENV)
    subprocess.run(["git", "-C", repo, "add", "-A"], check=True, env=GIT_ENV)
    subprocess.run(["git", "-C", repo, "commit", "-q", "-m", "x"], check=True, env=GIT_ENV)


def export(repo, dest):
    os.makedirs(dest)
    a = subprocess.run(["git", "-C", repo, "archive", "HEAD"], capture_output=True, check=True, env=GIT_ENV)
    subprocess.run(["tar", "-x", "-C", dest], input=a.stdout, check=True)


def quiet(fn, *a):
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = fn(*a)
    except SystemExit as e:
        rc = e.code
    return rc, out.getvalue(), err.getvalue()


def args(**kw):
    base = dict(all=False, names=[], tree=None, trees=[], json=False, detail=False, release=False, shipped=False, write=None)
    base.update(kw)
    if base["tree"] and not base["trees"]:
        base["trees"] = [base["tree"]]
    return types.SimpleNamespace(**base)


tmp = tempfile.mkdtemp(prefix="nfua-release-tree-")
try:
    repo = os.path.join(tmp, "apps", "nfua-demo")
    make_repo(repo, {
        "LICENSE": licences.UNLICENSE_TEXT + "\n",
        "run.py": "print('a %s look')\n" % TERM,             # shipped code: 1 hit
        "lib/util.py": "X = 1\n",
        "tests/test_x.py": "# %s %s\n" % (TERM, TERM),      # tests: not shipped (2 hits)
        "README.md": "# demo %s\n" % TERM,                  # repo doc: not shipped
        "packaging/package.toml": "[package]\nname = \"nfua-demo\"\nsummary = \"x\"\n",
        "tools/bench.py": "# %s\n" % TERM,                  # an app's own not_shipped entry
        "assets/logo/nfua.svg": "<svg/>",
    })
    exp = os.path.join(tmp, "build", "src", "nfua-demo")
    export(repo, exp)
    check("the export has no .git", not os.path.exists(os.path.join(exp, ".git")))

    # an export INSIDE another repo's work tree (git would answer for that repo there)
    outer = os.path.join(tmp, "outer")
    make_repo(outer, {".gitignore": "build/\n", "a.txt": "a\n"})
    inner = os.path.join(outer, "build", "src", "nfua-demo")
    export(repo, inner)

    # ---- the file list and the work-tree test
    check("worktree_top: the repo itself", licences.worktree_top(repo))
    check("worktree_top: an export is not a work tree", not licences.worktree_top(exp))
    check("worktree_top: an export inside another repo is not that repo's work tree", not licences.worktree_top(inner))
    tracked = licences.tracked(repo)
    check("repo_files of an export = the repo's tracked files", licences.repo_files(exp) == tracked,
          (licences.repo_files(exp), tracked))
    check("repo_files of an export inside another repo = its own files (not the outer repo's answer)",
          licences.repo_files(inner) == tracked, licences.repo_files(inner))
    os.makedirs(os.path.join(exp, "__pycache__"))
    open(os.path.join(exp, "__pycache__", "run.cpython-312.pyc"), "wb").close()
    check("repo_files of an export leaves byte code out", licences.repo_files(exp) == tracked)

    # ---- the shipped rule
    ship = licences.shipped(tracked, ["tools/"])
    check("shipped: no tests/, *.md, packaging/, LICENSE, the app's not_shipped folder",
          ship == ["assets/logo/nfua.svg", "lib/util.py", "run.py"], ship)
    check("shipped: a nested -dev folder, docs/ and a glob are left out too",
          licences.shipped(["a/b-dev/x.py", "docs/x.txt", "x.py", "y.orig", "k.txt"], ["k.*"]) == ["x.py"])

    # ---- the root LICENSE
    lf = licences.root_licence_file(exp)
    check("licence_file: the Unlicense found", lf == {"present": True, "file": "LICENSE", "spdx": "Unlicense", "unlicense": True}, lf)
    bare = os.path.join(tmp, "bare")
    os.makedirs(bare)
    check("licence_file: missing", licences.root_licence_file(bare)["present"] is False)
    open(os.path.join(bare, "COPYING"), "w").write("Permission is hereby granted, free of charge, to any person\n")
    lf = licences.root_licence_file(bare)
    check("licence_file: another licence is named, not the Unlicense", lf["spdx"] == "MIT" and not lf["unlicense"], lf)

    # ---- --copyright on the export (before: "not a git repo")
    demo = [{"id": "demo", "dir": "nfua-demo", "new_dir": "nfua-demo", "path": repo, "kind": "ondemand"}]
    rc_g, text_g, _ = quiet(S.cmd_copyright, demo, args(names=["demo"]))
    rc, so, se = quiet(S.cmd_copyright, demo, args(names=["demo"], tree=exp))
    check("--copyright APP --tree EXPORT: exit 0, a DEP-5 text", rc == 0 and so.startswith("Format: "), (rc, so[:200], se[-300:]))
    check("--copyright on the export = the same text as on the git repo", rc_g == 0 and so == text_g)
    rc, so, se = quiet(S.cmd_copyright, demo, args(names=["demo"], tree=exp, json=True))
    try:
        d = json.loads(so)
    except ValueError:
        d = {}
    check("--copyright --json: the fields the pipeline reads",
          rc == 0 and d.get("exported") is True and d.get("upstream_name") == "nfua-demo" and d.get("root_licence") == "Unlicense"
          and d.get("text") == text_g and d.get("counts", {}).get("unknown") == 0 and d.get("unknown") == []
          and d.get("licence_file", {}).get("unlicense") is True and d.get("written") is None, (rc, so[:400], se[-200:]))
    rc, so, se = quiet(S.cmd_copyright, demo, args(names=["demo"], tree=inner, json=True))
    check("--copyright on an export inside another repo: its own files", rc == 0 and json.loads(so or "{}").get("text") == text_g,
          (rc, se[-300:]))
    odd = os.path.join(tmp, "elsewhere", "x123")
    export(repo, odd)
    rc, so, se = quiet(S.cmd_copyright, demo, args(names=["demo"], tree=odd))
    check("--copyright APP --tree EXPORT with another folder name: the named app", rc == 0 and so == text_g, (rc, se[-200:]))
    out = os.path.join(tmp, "out", "copyright")
    rc, so, se = quiet(S.cmd_copyright, demo, args(names=["demo"], tree=exp, json=True, write=out))
    check("--copyright --write --json: written and said in the JSON", rc == 0 and json.loads(so).get("written") == out
          and open(out).read() == text_g, (rc, so[:200]))

    # ---- --brand-check on exports, with the real library
    brand, assets, where = S.brand_library()
    if brand is None:
        check("the library for --brand-check: " + where, False)
    else:
        two = demo + [{"id": "other", "dir": "nfua-other", "new_dir": "nfua-other",
                       "path": os.path.join(tmp, "apps", "nfua-other"), "kind": "ondemand", "not_shipped": []}]
        demo[0]["not_shipped"] = ["tools/"]
        real_lib = S.brand_library
        S.brand_library = lambda: (brand, assets, where)
        try:
            rc, so, se = quiet(S.cmd_brand, two, args(trees=[exp], tree=exp, json=True, shipped=True))
            rows = json.loads(so) if so.strip().startswith("[") else []
            check("--brand-check --tree EXPORT (no app named): only that repo", [r.get("repo") for r in rows] == ["nfua-demo"],
                  (rc, so[:300], se[-300:]))
            r = rows[0] if rows else {}
            check("--shipped: 1 hit in shipped code; all files: 5 (tests, README, tools too)",
                  r.get("shipped", {}).get("brand") == 1 and r.get("all", {}).get("brand") == 5 and r.get("brand") == 1
                  and r.get("scope") == "shipped" and r.get("counts") == {TERM: 1}, {k: r.get(k) for k in ("all", "shipped", "brand", "counts")})
            check("--shipped: the shipped file count", r.get("shipped", {}).get("files") == 3 and r.get("files") == 3, r.get("shipped"))
            check("rows say exported, the LICENSE, personal 0", r.get("exported") is True and r.get("licence_file", {}).get("unlicense")
                  and r.get("personal") == 0, r)
            check("exit 1 while a shipped file has a hit", rc == 1, rc)
            rc, so, se = quiet(S.cmd_brand, two, args(trees=[exp], tree=exp, json=True))
            rows = json.loads(so)
            check("without --shipped: every file counted (scope tracked), shipped block still there",
                  rows[0]["scope"] == "tracked" and rows[0]["brand"] == 5 and rows[0]["shipped"]["brand"] == 1, rows[0]["scope"])
            rc, so, se = quiet(S.cmd_brand, two, args(trees=[exp], tree=exp, json=True, shipped=True, release=True))
            rows = json.loads(so)
            check("--release --shipped on the export: the release list (no licence problem)", rows[0]["release"] == [], rows[0]["release"])
            rc, so, se = quiet(S.cmd_brand, two, args(trees=[inner], tree=inner, json=True, shipped=True))
            rows = json.loads(so) if so.strip().startswith("[") else []
            check("--brand-check on an export inside another repo: its own files", rows and rows[0]["all"]["files"] == len(tracked),
                  (so[:200], se[-200:]))
            rc, so, se = quiet(S.cmd_brand, two, args(trees=[odd], tree=odd))
            check("an export whose folder names no app (none named): refused with the reason",
                  isinstance(rc, str) and "exported tree" in rc and "no app in apps.toml" in rc, rc)
            rc, so, se = quiet(S.cmd_brand, two, args(names=["demo"], trees=[odd], tree=odd, shipped=True))
            check("one app named and one export of any name: that app", rc == 1 and "nfua-demo" in so and "LICENSE ok" in so, so[-400:])
            check("text: the LICENSE line", "LICENSE: 1 of 1 repos have the Unlicense" in so, so[-300:])
            # an export without a LICENSE: the release gate fails, the row says missing
            nolic = os.path.join(tmp, "build2", "src", "nfua-demo")
            export(repo, nolic)
            os.remove(os.path.join(nolic, "LICENSE"))
            rc, so, se = quiet(S.cmd_brand, two, args(trees=[nolic], tree=nolic, json=True, shipped=True, release=True))
            rows = json.loads(so)
            check("no LICENSE: licence_file missing and the release gate says so",
                  rows[0]["licence_file"]["present"] is False and any("no LICENSE file" in p for p in rows[0]["release"]), rows[0]["release"])
        finally:
            S.brand_library = real_lib

    # ---- the real command on this repo's own tree (a git work tree in a dev checkout, an export in an official run)
    env = dict(os.environ, NFUA_SHELL_NO_CACHE_MOVE="1")
    r = subprocess.run([sys.executable, os.path.join(HERE, "nfua_shell.py"), "--copyright", "shell", "--tree", HERE, "--json"],
                       capture_output=True, text=True, env=env, timeout=120)
    try:
        d = json.loads(r.stdout)
    except ValueError:
        d = {}
    check("nfua-shell --copyright shell --tree <this tree> --json: exit 0, the shell's own DEP-5",
          r.returncode == 0 and d.get("upstream_name") == "nfua-shell" and d.get("exported") == (not licences.worktree_top(HERE))
          and d.get("text", "").startswith("Format: "), (r.returncode, r.stdout[:300], r.stderr[-300:]))
    check("the shell's own root LICENSE is the Unlicense", licences.root_licence_file(HERE)["unlicense"])
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
