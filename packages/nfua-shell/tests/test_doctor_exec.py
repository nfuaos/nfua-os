#!/usr/bin/env python3
"""Doctor: start files' Exec lines (programs_of) and the Autoruns Tuner catalog's name matching
(name_variants / catalog_has), on stand-in files in a throwaway folder (2026-11-26: edge-grab's
`sh -c 'exec "$HOME/..."'` start file was reported as "starts missing exec" and its old file name
as "not in the catalog")."""
import os, stat, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nfua_shell as S

fails = total = 0


def check(name, ok, detail=""):
    global fails, total
    total += 1
    fails += not ok
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "  (%s)" % (detail,) if not ok else ""))


def exe(path, text="#!/bin/sh\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path


def missing(cmd):
    return [p for p, found in S.programs_of(cmd) if not found]


with tempfile.TemporaryDirectory(prefix="nfua-doctor-exec-") as home:
    real_home = S.HOME
    S.HOME = home                          # the doctor's $HOME / ~ / $B expand to the stand-in home
    os.environ["HOME"] = home              # os.path.expanduser follows it
    try:
        start = exe(os.path.join(home, ".local", "bin", "edge-grab-start"))
        exe(os.path.join(home, "bin", "tool"))
        with open(os.path.join(home, "bin", "plain.py"), "w") as f:
            f.write("print(1)\n")
        edge = "sh -c 'exec \"$HOME/.local/bin/edge-grab-start\" --start'"     # edge-grab's real start line
        got = S.programs_of(edge)
        check("sh -c 'exec \"$HOME/...\"': the inner program is checked, exec is a shell word (not 'missing exec')",
              got == [("sh", True), ("$HOME/.local/bin/edge-grab-start", True)], got)
        os.remove(start)
        check("...a really missing program behind exec is still reported", missing(edge) == ["$HOME/.local/bin/edge-grab-start"],
              missing(edge))
        exe(start)
        cases = [
            ("env FOO=1 BAR=x $HOME/bin/tool --a", [], "env + VAR=value prefixes skipped"),
            ("env -u DISPLAY -i sh -c 'FOO=1 exec ~/bin/tool'", [], "env options, ~ inside sh -c"),
            ("bash -c \"exec -a name ${HOME}/bin/tool --x\"", [], "${HOME}, exec -a NAME"),
            ("dash -c 'command -p ~/bin/tool; nosuchprog-xyz'", [], "command -p; only the first command of the text"),
            ("sh -c 'cd /tmp && exec ~/bin/tool'", [], "the first command is cd (a shell word? no: the doctor checks it)"),
            ("/usr/bin/env python3 ~/bin/plain.py", [], "env python3 SCRIPT: the script file is checked"),
            ("python3 -u ~/bin/gone.py", ["~/bin/gone.py"], "a missing python script is reported"),
            ("sh -c 'exec /nonexistent/nfua-prog --start'", ["/nonexistent/nfua-prog"], "a missing absolute program in sh -c"),
            ("sh ~/bin/gone.sh", ["~/bin/gone.sh"], "sh SCRIPT: a missing script"),
            ("nosuchprog-xyz --start", ["nosuchprog-xyz"], "a missing program on PATH"),
            ("FOO=1 ~/bin/tool", [], "VAR=value then ~/..."),
            ("sh -c 'unterminated", ["sh -c 'unterminated"], "bad quoting: the line itself is reported"),
        ]
        for cmd, want, why in cases:
            if why.startswith("the first command is cd"):
                got = S.programs_of(cmd)
                check("sh -c 'cd ... && exec X': the first command (cd, not a file) decides; no crash",
                      got[0] == ("sh", True) and len(got) == 2 and got[1][0] == "cd", got)
                continue
            check("%s: %r" % (why, cmd), missing(cmd) == want, missing(cmd))
        desk = os.path.join(home, "edge-grab.desktop")
        with open(desk, "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=x\nExec=%s %%U\n" % edge)
        check("desktop_exec + programs_of on a start file like the real one: nothing missing",
              missing(S.desktop_exec(desk) or "") == [], (S.desktop_exec(desk), missing(S.desktop_exec(desk) or "")))
    finally:
        S.HOME = real_home
        os.environ["HOME"] = real_home

# the catalog: written with the new names; the old file name of the same app counts (as the catalog's own matching)
with tempfile.TemporaryDirectory(prefix="nfua-doctor-keys-") as home:
    real_home = S.HOME
    S.HOME = home
    os.environ["HOME"] = home
    try:
        cad = exe(os.path.join(home, ".local", "bin", "nfua-cad"))
        for cmd in ('$HOME/.local/bin/nfua-cad --show', '${HOME}/.local/bin/nfua-cad --show',
                    '~/.local/bin/nfua-cad --show', '$B/nfua-cad --show', cad + ' --show'):
            check("starts_program: %s -> the launcher" % cmd.split()[0], S.starts_program(cmd) == cad, S.starts_program(cmd))
        check("starts_program: another program is not the launcher", S.starts_program('$HOME/.local/bin/other') != cad)
        check("starts_program: an empty command starts nothing", S.starts_program('') is None)
    finally:
        S.HOME = real_home
        os.environ["HOME"] = real_home

table = {"nfua-edge-grab": ["edge-grab"], "nfua-x": ["x"], "nfua-x-y": ["xy-old"]}
check("name_variants: old name -> [itself, new]", S.name_variants("edge-grab.desktop", table) == ["edge-grab.desktop", "nfua-edge-grab.desktop"],
      S.name_variants("edge-grab.desktop", table))
check("name_variants: new name -> [itself, old]", S.name_variants("nfua-edge-grab.desktop", table) == ["nfua-edge-grab.desktop", "edge-grab.desktop"])
check("name_variants: the longest app name decides", S.name_variants("nfua-x-y-watch.desktop", table) == ["nfua-x-y-watch.desktop", "xy-old-watch.desktop"],
      S.name_variants("nfua-x-y-watch.desktop", table))
check("name_variants: a name of no app is itself", S.name_variants("other.desktop", table) == ["other.desktop"])
files = {"nfua-edge-grab.desktop", "nfua-taskbar.desktop"}
check("catalog_has: edge-grab.desktop is the catalog's nfua-edge-grab.desktop", S.catalog_has("edge-grab.desktop", files, table))
check("catalog_has: a file of no catalog item is still missing", not S.catalog_has("edge-grabber.desktop", files, table)
      and not S.catalog_has("other.desktop", files, table))
check("catalog_has: the shell's own legacy table maps edge-grab", S.catalog_has("edge-grab.desktop", {"nfua-edge-grab.desktop"}),
      S.name_variants("edge-grab.desktop"))
# ---- packaged installs (Wave B1 G13): /usr/bin commands, /usr/lib/nfua app folders, /etc/xdg/autostart files
#      stand-in folders for all of them (NFUA_SHELL_PACKAGED_ROOT / SYSTEM_BIN / XDG_CONFIG_DIRS), a throwaway HOME
with tempfile.TemporaryDirectory(prefix="nfua-doctor-pkg-") as w:
    home, pkg, sysbin, xdg, apps_dir = (os.path.join(w, n) for n in ("home", "usr-lib-nfua", "usr-bin", "etc-xdg", "apps"))
    for d in (home, apps_dir, os.path.join(xdg, "autostart"), os.path.join(pkg, "nfua-pkgapp")):
        os.makedirs(d, exist_ok=True)
    saved = (S.HOME, S.AUTOSTART, S.ROOT, getattr(S, "PACKAGED_ROOT", None), getattr(S, "SYSTEM_BIN", None),
             os.environ.get("XDG_CONFIG_DIRS"))
    nothing = lambda *a: None             # a doctor without packaged support has none of these
    S.HOME, S.AUTOSTART, S.ROOT = home, os.path.join(home, ".config", "autostart"), apps_dir
    S.PACKAGED_ROOT, S.SYSTEM_BIN = pkg, (sysbin,)
    os.environ["HOME"], os.environ["XDG_CONFIG_DIRS"] = home, xdg
    try:
        packaged = exe(os.path.join(sysbin, "nfua-pkgapp"))
        check("packaged_command finds a /usr/bin command", getattr(S, "packaged_command", nothing)("nfua-pkgapp") == packaged,
              getattr(S, "packaged_command", nothing)("nfua-pkgapp"))
        check("launcher_path: only packaged -> the /usr/bin one", getattr(S, "launcher_path", nothing)("nfua-pkgapp") == packaged)
        check("path('~/.local/bin/X'): none in ~/.local/bin -> the packaged command",
              S.path("~/.local/bin/nfua-pkgapp") == packaged, S.path("~/.local/bin/nfua-pkgapp"))
        check("path('X/run.py'): no <apps>/X -> /usr/lib/nfua/X",
              S.path("nfua-pkgapp/run.py") == os.path.join(pkg, "nfua-pkgapp", "run.py"), S.path("nfua-pkgapp/run.py"))
        check("path: neither -> <apps>/X as before", S.path("nfua-nowhere/run.py") == os.path.join(apps_dir, "nfua-nowhere", "run.py"))
        sysfile = os.path.join(xdg, "autostart", "nfua-pkgapp.desktop")
        with open(sysfile, "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=x\nExec=%s --start\n" % packaged)
        check("autostart: only /etc/xdg/autostart has it -> that file, on",
              getattr(S, "autostart_file", nothing)("nfua-pkgapp.desktop") == sysfile and S.autostart_state("nfua-pkgapp.desktop") == "on")
        app = {"id": "pkgapp", "kind": "resident", "autostart": ["nfua-pkgapp.desktop"], "launcher": "nfua-pkgapp",
               "path": S.path("nfua-pkgapp")}
        bad, _ = S.start_file_findings([app], None)
        check("start files: a packaged app (command, folder, system start file) has no problem", bad == [], bad)
        # the user's own copy wins: a dev checkout's link, a start file that hides the system one
        user = exe(os.path.join(home, ".local", "bin", "nfua-pkgapp"))
        exe(os.path.join(apps_dir, "nfua-pkgapp", "run.py"))
        check("launcher_path: ~/.local/bin wins over /usr/bin", getattr(S, "launcher_path", nothing)("nfua-pkgapp") == user)
        check("path: the <apps> checkout wins over /usr/lib/nfua",
              S.path("nfua-pkgapp/run.py") == os.path.join(apps_dir, "nfua-pkgapp", "run.py"))
        os.makedirs(S.AUTOSTART)
        with open(os.path.join(S.AUTOSTART, "nfua-pkgapp.desktop"), "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=x\nExec=/bin/true\nHidden=true\n")
        check("autostart: a user file with Hidden=true hides the system one (XDG rule) -> off",
              S.autostart_state("nfua-pkgapp.desktop") == "off")
        os.remove(user)
        os.remove(packaged)
        os.remove(os.path.join(S.AUTOSTART, "nfua-pkgapp.desktop"))
        os.remove(sysfile)
        bad, _ = S.start_file_findings([app], None)
        check("start files: nothing anywhere -> still reported (start file missing, launcher missing)",
              len(bad) == 2 and "autostart nfua-pkgapp.desktop is missing" in bad[0]
              and "~/.local/bin/nfua-pkgapp missing" in bad[1], bad)
    finally:
        S.HOME, S.AUTOSTART, S.ROOT, S.PACKAGED_ROOT, S.SYSTEM_BIN, xcd = saved
        os.environ["HOME"] = S.HOME
        if xcd is None:
            os.environ.pop("XDG_CONFIG_DIRS", None)
        else:
            os.environ["XDG_CONFIG_DIRS"] = xcd

# ---- --doctor --installed (Wave B1 G13): the dev-only checks are not run, each listed once as skipped,
#      the others run; every system reader is a stand-in (nothing real is asked)
calls = []


def spy(name, value):
    def f(*a, **k):
        calls.append(name)
        return value
    return f


stubs = {
    "startup_profile": lambda *a, **k: None, "rebound_keys": lambda *a, **k: frozenset(),
    "run": lambda *a, **k: (1, "", ""), "scan": lambda: [], "coredumps": lambda *a, **k: [],
    "user_x_servers": lambda *a, **k: [], "hotkeys_overlay_check": lambda *a, **k: ("overlay", [], "ok"),
    "helper_copies_check": lambda *a, **k: ("helpers", [], "ok"), "sysprop_signin_checks": lambda *a, **k: [],
    "root_calls_of_tests": lambda *a, **k: ([], []), "filedialog_checks": lambda *a, **k: [],
    "test_running": lambda: True, "library_state": lambda *a, **k: None,
    "idle_wakeups": lambda *a, **k: [], "idle_check": lambda rows: ("idle", [], "ok", False, ""),
    "git_info": spy("git_info", {"dirty": 0}), "unlisted_tests": spy("unlisted_tests", (0, [])),
    "summary_count_without_status": spy("w10_count", {}), "code_files": spy("code_files", []),
    "kill_guard": spy("kill_guard", []), "qfiledialog_findings": spy("qfiledialog", ([], 0)),
    "repo_dirs": spy("repo_dirs", []),
}
saved = {k: getattr(S, k) for k in stubs}
saved_units, saved_list = S.UNITS, S.fixed_units.list_units
with tempfile.TemporaryDirectory(prefix="nfua-doctor-inst-") as root:
    os.makedirs(os.path.join(root, "nfua-x", ".git"))
    saved_root = S.ROOT
    try:
        for k, v in stubs.items():
            setattr(S, k, v)
        S.UNITS, S.fixed_units.list_units, S.ROOT = [], lambda *a, **k: {}, root
        try:
            got = S.doctor_checks([], prof=None, installed=True)
        except TypeError as e:              # a doctor without the installed mode
            got = [{"check": "TypeError: %s" % e}]
        names = [c["check"] for c in got]
        skipped = [c["check"] for c in got if c.get("skipped")]
        check("--installed: every dev-only check is listed once as skipped",
              sorted(skipped) == sorted(getattr(S, "DEV_ONLY_CHECKS", ("?",))), skipped)
        check("--installed: no dev-only check ran (git, tests/, code scans, the kill guard)", calls == [], calls)
        check("--installed: the skipped ones do not fail the doctor", all(c["ok"] for c in got if c.get("skipped")))
        check("--installed: the other checks still run (failed user units, resident apps, test X servers)",
              {"no failed user units", "every resident app is running",
               "login start files and launchers of every app exist"} <= set(names), names)
        calls.clear()
        got = S.doctor_checks([], prof=None)
        check("dev PC (default): nothing skipped", not [c for c in got if c.get("skipped")])
        check("dev PC (default): the repo / tests / code checks ran",
              {"git_info", "w10_count", "kill_guard", "qfiledialog", "repo_dirs"} <= set(calls), calls)
        # the text output and the flag
        import contextlib, io
        out = io.StringIO()
        real_dc = S.doctor_checks
        S.doctor_checks = lambda apps, prof=False, installed=False: real_dc(apps, prof=None, installed=installed)
        try:
            args = S.Args()
            args.json, args.installed = False, True
            with contextlib.redirect_stdout(out):
                rc = S.cmd_doctor([], args)
        finally:
            S.doctor_checks = real_dc
        text = out.getvalue()
        check("--installed text: SKIPPED lines and the count in the summary",
              "SKIPPED  every project repo is clean" in text and "skipped (development PC only)" in text, text[-400:])
        check("the flag --installed is known to the command line", "--installed" in S.usage_text())
    finally:
        for k, v in saved.items():
            setattr(S, k, v)
        S.UNITS, S.fixed_units.list_units, S.ROOT = saved_units, saved_list, saved_root
check("installed_system(): this checkout is not the packaged folder", not getattr(S, "installed_system", lambda: True)())

print("%d passed, %d failed" % (total - fails, fails))
sys.exit(1 if fails else 0)
