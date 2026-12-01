#!/usr/bin/env python3
"""The move to NFUA OS, win10shell's part: new folder names with the old ones accepted
(legacy-names.txt), the nfua-shell name, and --brand-check (stand-in library; one real-library check)."""
import contextlib, io, json, os, shutil, subprocess, sys, tempfile, tomllib, types
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import snapshot
import nfua_shell as S

fails = total = 0


def check(name, ok, detail=""):
    global fails, total
    total += 1
    fails += not ok
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "  (%s)" % detail if not ok else ""))


# ---- the transition table and apps.toml
table = snapshot.legacy_names()
with open(os.path.join(os.path.dirname(HERE), "apps.toml"), "rb") as f:
    _apps = tomllib.load(f)["app"]
declared = [a["dir"] for a in _apps if not a.get("nfua_native")]
native = [a["dir"] for a in _apps if a.get("nfua_native")]
KEEP = {"snip", "linux-gamecapture"}                  # neutral names: no move (NFUA Commander, NFUA Startup: 2026-11-19; window-memory moved 2026-11-27)
odd = [d for d in declared if not d.startswith("nfua-") and d not in KEEP]
check("apps.toml names every app's new folder (nfua-<app>; snip stays)", not odd, odd)
check("every new folder of apps.toml with an old name has its row in legacy-names.txt",
      all(d in table for d in declared if d.startswith("nfua-")), [d for d in declared if d.startswith("nfua-") and d not in table])
check("programs born NFUA (nfua_native) have nfua- folders (or neutral KEEP names) and no old name",
      all((d.startswith("nfua-") or d in KEEP) and d not in table for d in native), native)
check("no old name in apps.toml's dirs any more", not [d for d in declared if d.startswith(("win10", "win7"))])
check("legacy-names.txt: the shell's own command row", snapshot.legacy_names("command").get("nfua-shell") == ["win10shell"])

# ---- which folder is used
base = tempfile.mkdtemp(prefix="w10nfua-")
try:
    t = {"nfua-calc": ["win10calc"], "nfua-paint": ["win10paint"], "nfua-run": ["win10run"]}
    os.makedirs(os.path.join(base, "win10calc"))
    os.makedirs(os.path.join(base, "win10paint"))
    os.makedirs(os.path.join(base, "nfua-paint"))
    check("only the old folder exists: it is used (before the live switch)", snapshot.folder_name("nfua-calc", base, t) == "win10calc")
    check("both exist: the new one wins (after the switch)", snapshot.folder_name("nfua-paint", base, t) == "nfua-paint")
    check("neither exists: the new name", snapshot.folder_name("nfua-run", base, t) == "nfua-run")
    check("an old name given resolves the same way", snapshot.folder_name("win10paint", base, t) == "nfua-paint"
          and snapshot.folder_name("win10calc", base, t) == "win10calc")
    check("a name with no row is itself", snapshot.folder_name("twincmd", base, t) == "twincmd")
finally:
    shutil.rmtree(base)

apps = S.load_apps()
by = {a["id"]: a for a in apps}
check("load_apps: every app's folder is one that exists (old or new)",
      all(os.path.isdir(a["path"]) for a in apps), [a["id"] for a in apps if not os.path.isdir(a["path"])])
check("load_apps keeps the declared new name and the old ones", by["calc"]["new_dir"] == "nfua-calc"
      and "win10calc" in by["calc"]["old_dirs"], (by["calc"].get("new_dir"), by["calc"].get("old_dirs")))
got = S.pick(apps, ["calc", "nfua-paint", "win10taskbar:all", "win7startmenu"], "--test")
check("app names on the command line: id, new folder, old folder (with :suite)",
      [a["id"] for a in got] == ["calc", "paint", "taskbar", "startmenu"], [a["id"] for a in got])
try:
    with contextlib.redirect_stderr(io.StringIO()):
        S.pick(apps, ["win10nothing"], "--test")
    check("an unknown name is still refused, listing the ids", False)
except SystemExit as e:
    check("an unknown name is still refused, listing the ids", "unknown app" in str(e) and "calc" in str(e)
          and "win10calc" not in str(e).split("known:")[1], str(e)[:200])

check("one app named twice by two of its names is listed once",
      [a["id"] for a in S.pick(apps, ["twincmd", "nfua-commander", "twincmd:all"], "--status")] == ["twincmd"])

w = S.wanted_suites(apps, ["win10calc:all", "nfua-commander", "twincmd:real-look"])
check("--test OLDNAME:SUITE picks that suite of the app (not all of them)", w == {"calc": {"all"}, "twincmd": {"real-look"}}, w)

su = by["autoruns"]
check("NFUA Startup: folder + command rows (autorunstuner -> nfua-startup), display name, folder that exists",
      table.get("nfua-startup") == ["autorunstuner"] and snapshot.legacy_names("command").get("nfua-startup") == ["autorunstuner"]
      and su["name"] == "NFUA Startup" and os.path.isfile(os.path.join(su["path"], "run.py")), su["dir"])

# ---- commands and paths inside apps.toml entries
check("NFUA Commander: folder and command rows (twincmd -> nfua-commander)", table.get("nfua-commander") == ["twincmd"]
      and snapshot.legacy_names("command").get("nfua-commander") == ["twincmd"])
tc = by["twincmd"]
check("NFUA Commander: display name, the id stays twincmd, the folder that exists now", tc["name"] == "NFUA Commander"
      and os.path.isdir(tc["path"]) and tc["dir"] in ("nfua-commander", "twincmd"), (tc["name"], tc["dir"]))
bindir = tempfile.mkdtemp(prefix="w10nfua-bin-")
try:
    ct = {"nfua-commander": ["twincmd"]}
    open(os.path.join(bindir, "twincmd"), "w").close()
    check("a command: only the old one installed -> the old name", snapshot.command_name("nfua-commander", bindir, ct) == "twincmd")
    open(os.path.join(bindir, "nfua-commander"), "w").close()
    check("a command: the new one installed -> the new name (also when asked by the old)",
          snapshot.command_name("nfua-commander", bindir, ct) == "nfua-commander" and snapshot.command_name("twincmd", bindir, ct) == "nfua-commander")
finally:
    shutil.rmtree(bindir)
real = S.path("nfua-commander/twincmd.py")
check("a relative apps.toml path: its first folder is the one that exists now",
      os.path.isfile(real) and os.path.basename(os.path.dirname(real)) == tc["dir"], real)
st = S.path("~/.local/bin/nfua-commander")
check("~/.local/bin/<command> in apps.toml: the installed name (old until the switch)",
      os.path.basename(st) == snapshot.command_name("nfua-commander") and st.startswith(os.path.expanduser("~/.local/bin/")), st)
check("load_apps: the launcher is the installed name", tc.get("launcher") == snapshot.command_name("nfua-commander"), tc.get("launcher"))

# ---- the command name
check("called as nfua-shell: help says nfua-shell", "nfua-shell --test" in S.usage_text("/x/nfua-shell")
      and S.prog_name("/x/nfua-shell") == "nfua-shell")
check("called as win10shell: the help names nfua-shell and says win10shell is its old name",
      S.prog_name("/x/win10shell") == "win10shell" and "nfua-shell --test" in S.usage_text("/x/win10shell")
      and "old name of nfua-shell" in S.usage_text("/x/win10shell"))
check("called as nfua_shell.py / nfua-shell: no alias line", not S.usage_text("/x/nfua_shell.py").startswith("(win10shell"))
alias = os.path.join(os.path.dirname(HERE), "win10shell.py")
check("win10shell.py in the folder is a link to nfua_shell.py (the old ~/.local/bin link still works)",
      os.path.islink(alias) and os.path.realpath(alias) == os.path.realpath(os.path.join(os.path.dirname(HERE), "nfua_shell.py")))
link = os.path.join(os.path.dirname(HERE), "nfua-shell")
check("the nfua-shell link in the folder runs the same file", os.path.islink(link)
      and os.path.realpath(link) == os.path.realpath(os.path.join(os.path.dirname(HERE), "nfua_shell.py")))
check("--help lists --brand-check", "--brand-check" in S.usage_text())

# ---- --brand-check with a stand-in library
def stub_report(root, hits=0, personal=0):
    return {"root": root, "files": 3, "hits": [{"file": "a", "line": 1, "term": "win10", "where": "text", "text": "x"}] * hits,
            "counts": {"win10": hits} if hits else {}, "clean": hits == 0,
            "personal": [{"file": "a", "line": 1, "label": "home", "where": "text", "text": "x"}] * personal,
            "personal_counts": {"home": personal} if personal else {}, "personal_clean": personal == 0}


scanned = []
brand = types.SimpleNamespace(
    scan_repo=lambda p: (scanned.append(p), stub_report(p, hits=2 if p.endswith("dirty") else 0))[1],
    report_text=lambda rep, limit=200, only=None: "%s\n  brand: %d hits" % (rep["root"], len(rep["hits"])))
assets = types.SimpleNamespace(check=lambda p: {"problems": [], "warnings": ["w"], "counts": {"slots": 4, "ours": 3, "microsoft": 1}})
work = tempfile.mkdtemp(prefix="w10nfua-")
try:
    clean, dirty = os.path.join(work, "clean"), os.path.join(work, "dirty")
    os.makedirs(os.path.join(clean, "assets"))
    os.makedirs(dirty)
    open(os.path.join(clean, "assets", "slots.json"), "w").write("{}")
    fake = [{"id": "c", "dir": "clean", "path": clean}, {"id": "d", "dir": "dirty", "path": dirty},
            {"id": "d2", "dir": "dirty", "path": dirty}]
    rows = S.brand_scan(S.brand_targets(fake, []), brand, assets)
    check("brand check: once per repo (two apps of one folder = one repo)", [r["repo"] for r in rows] == ["clean", "dirty"], rows)
    line = S.brand_line(rows[0])
    check("brand line: files, clean, slot manifest counts", "3 files" in line and "brand clean" in line and "slots 4 (ours 3, microsoft 1" in line, line)
    line = S.brand_line(rows[1])
    check("brand line: hits with the top terms; no manifest said so", "brand 2" in line and "win10 2" in line and "no slot manifest" in line, line)
    real_lib = S.brand_library
    S.brand_library = lambda: (brand, assets, "/stub/lib")
    try:
        args = types.SimpleNamespace(all=False, names=["c"], tree=None, json=False, detail=False)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc_clean = S.cmd_brand(fake, args)
        args.names = []
        with contextlib.redirect_stdout(io.StringIO()):
            rc_all = S.cmd_brand(fake, args)
        check("--brand-check APP: exit 0 when clean, details shown for one repo", rc_clean == 0 and "brand: 0 hits" in buf.getvalue(), buf.getvalue())
        check("--brand-check (all): exit 1 when a repo has hits", rc_all == 1)
        args.json, args.names = True, ["d"]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            S.cmd_brand(fake, args)
        check("--brand-check --json: the library's report per repo", json.loads(buf.getvalue())[0]["report"]["counts"] == {"win10": 2})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            got = S.run_brand_step(fake[:2], types.SimpleNamespace(tree=None, tree_dirs=()))
        check("every run's brand step: report only, one line per repo, rows for --json",
              "report only" in buf.getvalue() and len(got) == 2 and got[1]["brand"] == 2 and got[0]["slots"]["slots"] == 4, buf.getvalue())
        scanned.clear()
        with contextlib.redirect_stdout(io.StringIO()):
            S.run_brand_step(fake[1:2], types.SimpleNamespace(tree="/x/worktree", tree_dirs={"dirty"}))
        check("--tree: the brand step scans the tested worktree, not the live folder", scanned == ["/x/worktree"], scanned)
        S.brand_library = lambda: (types.SimpleNamespace(scan_repo=lambda p: 1 / 0), assets, "/stub/lib")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            got = S.run_brand_step(fake[:1], types.SimpleNamespace(tree=None, tree_dirs=()))
        check("a broken brand check never stops a run (report only)", got == [] and "failed: ZeroDivisionError" in buf.getvalue(), buf.getvalue())
        S.brand_library = lambda: (None, None, "the library at /old has no nfua_common")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = S.cmd_brand(fake, types.SimpleNamespace(all=True, names=[], tree=None, json=False, detail=False))
            got = S.run_brand_step(fake[:1], types.SimpleNamespace(tree=None, tree_dirs=()))
        check("an older library: --brand-check says why (exit 2), the run's step says so and goes on",
              rc == 2 and got == [] and buf.getvalue().count("no nfua_common") == 2, buf.getvalue())
        # nfua_common 0.2.39: the local rules file's state and skipped bad rule lines, said ONCE per check
        loc = {"path": "~/.config/nfua/shell/brand-personal.txt", "state": "absent", "lines": 0, "why": "no local rules file"}
        bad = [{"source": "local", "line": 3, "text": "x (", "why": "bad regular expression"}]
        brand39 = types.SimpleNamespace(
            scan_repo=lambda p: dict(stub_report(p), local_rules=loc, rule_problems=bad),
            report_text=lambda rep, limit=200, only=None: "%s\n  local rules: %s (absent)\n  bad rule line (skipped): local:3\n  brand: 0 hits"
            % (rep["root"], loc["path"]),
            local_line=lambda l: "local rules: %s (%s: %s)" % (l["path"], l["state"], l["why"]))
        S.brand_library = lambda: (brand39, assets, "/stub/lib")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = S.cmd_brand(fake, types.SimpleNamespace(all=True, names=[], tree=None, json=False, detail=True))
        out = buf.getvalue()
        check("0.2.39 library: the header says the local rules file is absent, once; a bad rule line is listed once; exit unchanged",
              out.count("local rules: ~/.config/nfua/shell/brand-personal.txt (absent") == 1 and out.count("bad rule line") == 1
              and rc == 0 and out.index("local rules") < out.index("TOTAL"), out)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            got = S.run_brand_step(fake[:2], types.SimpleNamespace(tree=None, tree_dirs=()))
        check("every run's brand step: the local rules line once, its state in the rows",
              buf.getvalue().count("local rules:") == 1 and [g["local_rules"] for g in got] == ["absent", "absent"], buf.getvalue())
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            S.cmd_brand(fake, types.SimpleNamespace(all=False, names=["d"], tree=None, json=True, detail=False))
        check("--brand-check --json: each report carries local_rules", json.loads(buf.getvalue())[0]["report"]["local_rules"]["state"] == "absent")
        check("an older library (no local_rules in its reports): no rules line", S.brand_rules_lines([{"report": stub_report("/x")}], brand) == [])
    finally:
        S.brand_library = real_lib
finally:
    shutil.rmtree(work)

# ---- the real library: a working brand module or a clear reason (0.1.x has none)
brand_mod, assets_mod, where = S.brand_library()
if brand_mod is None:
    check("real library: no nfua_common yet, a clear reason", "no nfua_common" in where, where)
else:
    repo = tempfile.mkdtemp(prefix="w10nfua-repo-")
    try:
        subprocess.run(["git", "init", "-q", repo], check=True)
        open(os.path.join(repo, "a.txt"), "w").write("a Windows 10 look\nplain text\n")
        subprocess.run(["git", "-C", repo, "add", "a.txt"], check=True)
        rows = S.brand_scan([("repo", repo)], brand_mod, assets_mod)
        check("real library: a tracked file with a banned word is one hit", len(rows[0]["report"]["hits"]) == 1
              and rows[0]["report"]["hits"][0]["term"] == "windows", rows[0]["report"]["hits"])
        if hasattr(brand_mod, "local_line"):            # nfua_common 0.2.39 and up
            st = (rows[0]["report"].get("local_rules") or {}).get("state")
            check("real library (0.2.39+): the report says what became of the local rules file", st in
                  ("loaded", "absent", "unreadable", "refused"), st)
    finally:
        shutil.rmtree(repo)

# ---- Key Binder rebinds: the doctor reads `nfua-keybinder --changed-keys` (read only)
kb = tempfile.mkdtemp(prefix="w10shell-kb-")
try:
    exe = os.path.join(kb, "nfua-keybinder")
    with open(exe, "w") as f:
        f.write('#!/bin/sh\n[ "$1" = --changed-keys ] && printf "%s\\n" "/commands/custom/<Alt>x" '
                '"/commands/custom/<Primary><Shift>Escape" "/xfwm4/custom/<Super>Up"\n')
    os.chmod(exe, 0o755)
    got = S.rebound_keys(exe)
    check("rebound_keys: the custom commands Key Binder changed, nothing else",
          got == {"<Alt>x", "<Primary><Shift>Escape"}, sorted(got))
    check("rebound_keys: no Key Binder installed = nothing rebound", S.rebound_keys(os.path.join(kb, "none")) == set())
finally:
    shutil.rmtree(kb)

# ---- a plain run on the live folders names the library for programs born NFUA (Devices: 2026-11-19)
_saved = {k: os.environ.pop(k) for k in ("NFUA_COMMON", "WIN10COMMON") if k in os.environ}
try:
    _args = types.SimpleNamespace(live_tree=False, tree_dirs=())
    _cwd, _env, _sh, _sn = S.suite_place({"id": "devices", "dir": "nfua-devices"}, {"cmd": "tests/all.sh"}, _args, None)
    _lib = os.path.join(S.ROOT, snapshot.folder_name("nfua-common"))
    check("plain live run: NFUA_COMMON and WIN10COMMON name the live library",
          bool(_env) and _env.get("NFUA_COMMON") == _lib == _env.get("WIN10COMMON") and os.path.isdir(_lib), _env and _env.get("NFUA_COMMON"))
    _cwd, _env, _sh, _sn = S.suite_place({"id": "shell", "dir": "win10shell"}, {"cmd": "x", "snapshots": True}, _args, None)
    check("plain live run: a suite that snapshots the others keeps its own environment", _env is None)
    os.environ["NFUA_COMMON"] = "/elsewhere/lib"
    _cwd, _env, _sh, _sn = S.suite_place({"id": "devices", "dir": "nfua-devices"}, {"cmd": "tests/all.sh"}, _args, None)
    check("plain live run: a library already named by the caller wins", _env is None)
finally:
    os.environ.pop("NFUA_COMMON", None)
    os.environ.update(_saved)

# the library folder -> its packages, under either folder name (the doctor imported "nfua-common" after the switch)
with tempfile.TemporaryDirectory(prefix="w10nfua-lib-") as d:
    for folder in ("nfua-common", "win10common"):
        root = os.path.join(d, folder)
        for pkg in ("nfua_common", "win10common"):
            os.makedirs(os.path.join(root, pkg))
            open(os.path.join(root, pkg, "__init__.py"), "w").write("__version__ = '9.9'\n")
        check("library folder %s: packages nfua_common + the alias" % folder,
              S.library_packages(root) == ["nfua_common", "win10common"], S.library_packages(root))
    only = os.path.join(d, "nfua-common-new")
    os.makedirs(os.path.join(only, "nfua_common"))
    open(os.path.join(only, "nfua_common", "__init__.py"), "w").close()
    check("without the alias: nfua_common alone", S.library_packages(only) == ["nfua_common"], S.library_packages(only))
    bare = os.path.join(d, "some-lib")
    os.makedirs(bare)
    check("a folder with neither: its name as a module name (dash -> underscore)", S.library_packages(bare) == ["some_lib"])
    env = {k: v for k, v in os.environ.items() if k not in ("NFUA_COMMON", "WIN10COMMON", "PYTHONPATH")}
    r = subprocess.run(["/usr/bin/python3", "-c", S.LIBRARY_PROBE, os.path.join(d, "nfua-common"), "nfua_common"],
                       capture_output=True, text=True, env=env, cwd="/")
    got = json.loads(r.stdout.split("@@", 1)[1]) if "@@" in r.stdout else {}
    check("the import probe imports nfua_common from a folder named nfua-common", got.get("version") == "9.9"
          and not got.get("failed"), (r.stdout[-200:], r.stderr[-200:]))

# ---- phase 4: the cache folder moves once (old name left as a link), the config is read new-first
with tempfile.TemporaryDirectory(prefix="w10nfua-cache-") as d:
    old, new = os.path.join(d, "win10shell"), os.path.join(d, "nfua-shell")
    check("cache: nothing there -> no old", S.move_cache(new, old) == "no old" and not os.path.lexists(new))
    os.makedirs(os.path.join(old, "test-slots"))
    lock = open(os.path.join(old, "test-slots", "slot-0.lock"), "a+")       # a running run's open slot file
    import fcntl
    fcntl.flock(lock, fcntl.LOCK_EX)
    check("cache: the old folder is moved", S.move_cache(new, old) == "moved" and os.path.isdir(new))
    check("cache: the old name is a link to the new folder", os.path.islink(old)
          and os.path.realpath(old) == os.path.realpath(new))
    other = open(os.path.join(old, "test-slots", "slot-0.lock"), "a+")      # an older run, by the old path
    try:
        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        still = False
    except BlockingIOError:
        still = True
    check("cache: a slot lock held during the move still blocks a run that uses the old path", still)
    lock.close(); other.close()
    check("cache: a second call -> new exists, nothing changed", S.move_cache(new, old) == "new exists" and os.path.islink(old))
    os.remove(old)
    check("cache: the link comes back when it was removed", S.move_cache(new, old) == "new exists" and os.path.islink(old))
with tempfile.TemporaryDirectory(prefix="w10nfua-cfg-") as d:
    newc, oldc = os.path.join(d, "nfua", "shell", "config.toml"), os.path.join(d, "win10shell", "config.toml")
    os.makedirs(os.path.dirname(oldc))
    open(oldc, "w").write('keep_displays = [":99"]\n')
    saved = (S.USER_CONFIG, S.OLD_USER_CONFIG)
    S.USER_CONFIG, S.OLD_USER_CONFIG = newc, oldc
    try:
        check("config: only the old file -> read from it", S.user_config() == {"keep_displays": [":99"]})
        check("config: nothing copied (the library moves that folder itself)", not os.path.exists(os.path.dirname(newc)))
        os.makedirs(os.path.dirname(newc))
        open(newc, "w").write('keep_displays = [":98"]\n')
        check("config: the new file wins once it is there", S.user_config() == {"keep_displays": [":98"]})
    finally:
        S.USER_CONFIG, S.OLD_USER_CONFIG = saved
check("cache folder name is nfua-shell", os.path.basename(S.CACHE) in ("nfua-shell", "win10shell"), S.CACHE)

# ---- --brand-check imports the library it names, from that folder only (Wave B1 G13): before, a folder
#      already on sys.path further back, or a copy imported earlier, won; and with no library folder at all
#      (a packaged system) the installed nfua_common on sys.path was not used. Two stand-in libraries A / B.
def stand_in_library(d, where):
    os.makedirs(os.path.join(d, "nfua_common"))
    for n in ("__init__", "brand", "assets"):
        with open(os.path.join(d, "nfua_common", n + ".py"), "w") as f:
            f.write("WHERE = %r\n" % where)


def drop_library_modules():
    for n in [n for n in sys.modules if n == "nfua_common" or n.startswith("nfua_common.")]:
        del sys.modules[n]


libs = tempfile.mkdtemp(prefix="w10nfua-libs-")
saved_path, saved_env, saved_root = list(sys.path), {k: os.environ.get(k) for k in ("NFUA_COMMON", "WIN10COMMON")}, S.ROOT
saved_mods = {n: m for n, m in sys.modules.items() if n == "nfua_common" or n.startswith("nfua_common.")}
try:
    A, B = os.path.join(libs, "a"), os.path.join(libs, "b")
    stand_in_library(A, "A")
    stand_in_library(B, "B")
    os.environ.pop("WIN10COMMON", None)
    drop_library_modules()
    sys.path[:0] = [B]                         # e.g. PYTHONPATH or an installed package, before the named one
    sys.path.append(A)                         # the named library is on sys.path, but further back
    os.environ["NFUA_COMMON"] = A
    brand, assets, where = S.brand_library()
    check("NFUA_COMMON=A with B earlier on sys.path: A's brand module is used",
          getattr(brand, "WHERE", None) == "A" and getattr(assets, "WHERE", None) == "A" and where == A,
          repr((getattr(brand, "WHERE", None), where)))
    drop_library_modules()
    import importlib
    importlib.import_module("nfua_common.brand")      # B's copy imported earlier in the process
    sys.path.remove(B)
    sys.path.insert(0, B)
    brand, assets, where = S.brand_library()
    check("NFUA_COMMON=A with B's copy already imported: A's module, not the cached one",
          getattr(brand, "WHERE", None) == "A", getattr(brand, "WHERE", None))
    os.environ["NFUA_COMMON"] = os.path.join(libs, "missing")
    brand, assets, where = S.brand_library()
    check("a named library folder that is missing: no fallback to another, a clear reason",
          brand is None and "missing" in where, where)
    # a packaged system: no NFUA_COMMON, no <apps>/nfua-common; the installed package on sys.path (B)
    os.environ.pop("NFUA_COMMON", None)
    while A in sys.path:                       # A was a dev folder; on the packaged system only B is there
        sys.path.remove(A)
    S.ROOT = os.path.join(libs, "apps")
    os.makedirs(S.ROOT)
    drop_library_modules()
    brand, assets, where = S.brand_library()
    check("no library folder at all: the installed nfua_common on sys.path is checked (and named)",
          getattr(brand, "WHERE", None) == "B" and where == B, repr((getattr(brand, "WHERE", None), where)))
    sys.path[:] = [d for d in sys.path if not os.path.isdir(os.path.join(d or ".", "nfua_common"))]   # none at all
    drop_library_modules()
    brand, assets, where = S.brand_library()
    check("no library folder and none installed: a clear reason", brand is None and "no library" in where, where)
finally:
    sys.path[:] = saved_path
    S.ROOT = saved_root
    for k, v in saved_env.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    drop_library_modules()
    sys.modules.update(saved_mods)
    shutil.rmtree(libs, ignore_errors=True)

print("%d passed, %d failed" % (total - fails, fails))
sys.exit(1 if fails else 0)
