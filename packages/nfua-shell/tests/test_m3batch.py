#!/usr/bin/python3
"""M3 shell batch (2026-11-28): the apps.toml rows (backgrounds, session --with-x, frames / edge-grab stage
suites, not_shipped lists of startmenu / taskbar / frames checked against what their install.py really
stages), the packaged names of snip / edge-grab / desktop (stand-in /usr/lib/nfua, /usr/bin and
/etc/xdg folders, a throwaway HOME; this PC's own names win, so every row resolves as before), the
licence records (SOURCE.txt holders, derived shipped paths: throwaway folders) and the doctor's
report-only check for Qt test files that end in a bare sys.exit (throwaway git repos).
Never touches the real HOME, /usr or /etc (the stages run through nfua_common.testing.stage)."""
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import tomllib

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
        print("PASS " + name)
    else:
        failed += 1
        print("FAIL %s  (%s)" % (name, str(detail)[:600]))


def exe(path, text="#!/bin/sh\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path


with open(os.path.join(HERE, "apps.toml"), "rb") as f:
    ROWS = {a["id"]: a for a in tomllib.load(f)["app"]}


def tests_of(app):
    return {t["name"]: t for t in ROWS.get(app, {}).get("test", [])}


# ---------------------------------------------------------------- 1-4: apps.toml rows
bg = ROWS.get("backgrounds", {})
check("backgrounds row: id, name, folder, data, NFUA native, install.py not shipped",
      (bg.get("name"), bg.get("dir"), bg.get("kind"), bg.get("nfua_native"), bg.get("not_shipped"))
      == ("NFUA Backgrounds", "nfua-backgrounds", "data", True, ["install.py"]), bg)
t = tests_of("backgrounds").get("all", {})
check("backgrounds:all = bash tests/all.sh, 600 s, light",
      (t.get("cmd"), t.get("timeout"), t.get("light")) == ("bash tests/all.sh", 600, True), t)
check("backgrounds: the derived JPEGs and avatars are declared (licence.derived)",
      bg.get("licence", {}).get("derived") == {
          "usr/share/backgrounds/nfua/*.jpg": "artwork/*.png",
          "usr/share/nfua/avatars/*.png": "avatars/default/*.png",
          "usr/share/nfua/avatars/gallery/*.png": "avatars/gallery/*.png",
          "usr/share/pixmaps/nfua-default-avatar.png": "avatars/default/nfua-default-avatar.png",
      }, bg.get("licence"))
st = tests_of("session")
check("session: two rows, all (light) and with-x (tests/all.sh --with-x, not light)",
      set(st) == {"all", "with-x"} and st["all"].get("light") is True and st["with-x"].get("cmd") == "tests/all.sh --with-x"
      and not st["with-x"].get("light"), st)
ft = tests_of("frames").get("stage", {})
check("frames:stage = python3 tests/system_stage.py, 120 s", (ft.get("cmd"), ft.get("timeout")) == ("python3 tests/system_stage.py", 120), ft)
check("frames: xfwm4-patch/ is not shipped", "xfwm4-patch/" in ROWS["frames"].get("not_shipped", []))
et = tests_of("edge-grab").get("stage", {})
check("edge-grab:stage = python3 tests/system_stage.py (builds with cc: not light)",
      et.get("cmd") == "python3 tests/system_stage.py" and not et.get("light"), et)
check("explorer: no own system_stage row (regress.py runs system_stage_test.py: it would count twice)",
      not any("system_stage" in t["cmd"] for t in ROWS["explorer"]["test"]))
regress = os.path.join(S.ROOT, S.snapshot.folder_name("nfua-explorer"), "tests", "regress.py")
if os.path.isfile(regress):
    check("...and regress.py does run it", "system_stage_test.py" in open(regress, encoding="utf-8").read())
check("startmenu not_shipped: tools/, bin/, install.py, audit.py, CREDITS.txt, the old-name stub",
      set(ROWS["startmenu"].get("not_shipped", [])) == {"tools/", "bin/", "install.py", "audit.py", "CREDITS.txt", "????startmenu.py"})
check("taskbar not_shipped: backup/, tools_make_*.py, install.py",
      set(ROWS["taskbar"].get("not_shipped", [])) == {"backup/", "tools_make_*.py", "install.py"})
for app in ("backgrounds", "frames", "edge-grab", "startmenu", "taskbar", "session"):
    for t in ROWS[app]["test"]:
        script = next(iter(re.findall(r"\btests/[\w./-]*\w", t["cmd"])), None)
        folder = os.path.join(S.ROOT, S.snapshot.folder_name(ROWS[app]["dir"]))
        if script and os.path.isdir(folder):
            check("%s:%s: %s exists in the repo" % (app, t["name"], script), os.path.isfile(os.path.join(folder, script)))

# the not_shipped lists against what install.py --system really stages into the app's code folder
lib = os.environ.get("NFUA_COMMON") or os.path.join(S.ROOT, S.snapshot.folder_name("nfua-common"))
sys.path.insert(0, lib)
try:
    from nfua_common.testing import stage
except ImportError as e:
    stage = None
    check("the library has nfua_common.testing.stage (0.2.42+): %s" % e, False)
for app, code_dir in (("startmenu", "nfua-startmenu"), ("taskbar", "nfua-taskbar"), ("frames", "nfua-frames")):
    repo = os.path.join(S.ROOT, S.snapshot.folder_name(ROWS[app]["dir"]))
    if stage is None or not os.path.isfile(os.path.join(repo, "install.py")):
        print("SKIP %s: no repo with install.py at %s" % (app, repo))
        continue
    before = subprocess.run(["git", "-C", repo, "status", "--porcelain"], capture_output=True, text=True).stdout
    run = stage.run(os.path.join(repo, "install.py"))
    try:
        pre = "usr/lib/nfua/%s/" % code_dir
        staged = {f[len(pre):] for f in run.files if f.startswith(pre)} - {"LICENSE"}   # LICENSE: the copyright file's
        ship = set(licences.shipped(licences.repo_files(repo), ROWS[app].get("not_shipped", ())))
        check("%s: install.py --system exits 0 and touches nothing real" % app, run.rc == 0 and not run.real_changed,
              (run.rc, run.real_changed, run.err[-300:]))
        check("%s: --shipped counts exactly what the package stages into %s (not_shipped)" % (app, pre.rstrip("/")),
              staged == ship, {"shipped, not staged": sorted(ship - staged)[:20], "staged, not counted": sorted(staged - ship)[:20]})
        bare = set(licences.shipped(licences.repo_files(repo)))
        check("%s: ...without the list the count would be wrong (the list is needed)" % app, bare != staged, len(bare))
    finally:
        run.cleanup()
    after = subprocess.run(["git", "-C", repo, "status", "--porcelain"], capture_output=True, text=True).stdout
    check("%s: the stage left the repo as it was" % app, before == after, after)

# ---------------------------------------------------------------- 5: packaged names (distro paths)
apps_real = S.load_apps()


def resolved(apps):
    """Everything a row resolves to: status / restart / unit commands, launcher, folder, process scripts, start files."""
    out = {}
    for a in apps:
        r = a.get("restart") or {}
        out[a["id"]] = (S.argv_of(a["status"]) if a.get("status") else None,
                        S.argv_of(r["cmd"]) if r.get("cmd") else None,
                        S.launcher_path(a["launcher"]) if a.get("launcher") else None,
                        S.path(a["dir"]), [S.path(p["script"]) for p in a["procs"] if p.get("script")],
                        [S.autostart_file(n) for n in a["autostart"]])
    for u in S.UNITS:
        out["unit:" + u["name"]] = S.argv_of(u["exec"]) if u.get("exec") else None
    return out


with_maps = resolved(apps_real)
saved_maps = [dict(m) for m in (S.PACKAGED_DIRS, S.PACKAGED_COMMANDS, S.PACKAGED_LAUNCHERS, S.PACKAGED_AUTOSTART)]
check("the packaged maps are filled from apps.toml (snip folder, edge-grab command / start file)",
      S.PACKAGED_DIRS.get("snip") == "nfua-snip" and S.PACKAGED_LAUNCHERS.get("edge-grab") == "nfua-edge-grab"
      and S.PACKAGED_COMMANDS.get("snip") == "nfua-snip" and S.PACKAGED_AUTOSTART.get("edge-grab.desktop") == "nfua-edge-grab.desktop",
      saved_maps)
for m in (S.PACKAGED_DIRS, S.PACKAGED_COMMANDS, S.PACKAGED_LAUNCHERS, S.PACKAGED_AUTOSTART):
    m.clear()
without = resolved(apps_real)
for m, v in zip((S.PACKAGED_DIRS, S.PACKAGED_COMMANDS, S.PACKAGED_LAUNCHERS, S.PACKAGED_AUTOSTART), saved_maps):
    m.update(v)
diff = {k: (without[k], with_maps[k]) for k in without if without[k] != with_maps.get(k)}
check("this PC: every row (status, restart, launcher, folder, processes, start files, units) resolves as without the maps",
      not diff, diff)

with tempfile.TemporaryDirectory(prefix="nfua-m3batch-pkg-") as w:
    home, pkg, sysbin, xdg, apps_dir = (os.path.join(w, n) for n in ("home", "usr-lib-nfua", "usr-bin", "etc-xdg", "apps"))
    for d in (home, apps_dir, os.path.join(xdg, "autostart")):
        os.makedirs(d, exist_ok=True)
    saved = (S.HOME, S.AUTOSTART, S.ROOT, S.PACKAGED_ROOT, S.SYSTEM_BIN, os.environ.get("XDG_CONFIG_DIRS"), os.environ["HOME"])
    S.HOME, S.AUTOSTART, S.ROOT = home, os.path.join(home, ".config", "autostart"), apps_dir
    S.PACKAGED_ROOT, S.SYSTEM_BIN = pkg, (sysbin,)
    os.environ["HOME"], os.environ["XDG_CONFIG_DIRS"] = home, xdg
    try:
        # the distro layout of the three packages (install.py --system of desktop, snip, edge-grab)
        desk = exe(os.path.join(sysbin, "nfua-desktop"))
        exe(os.path.join(pkg, "nfua-desktop", "launch"))
        snip = exe(os.path.join(sysbin, "nfua-snip"))
        exe(os.path.join(pkg, "nfua-snip", "snip.py"))
        exe(os.path.join(pkg, "nfua-snip", "snip-print-watch"))
        eg = exe(os.path.join(sysbin, "nfua-edge-grab"))
        egbin = exe(os.path.join(pkg, "nfua-edge-grab", "edge-grab"))
        exe(os.path.join(pkg, "nfua-edge-grab", "edge-grab-start"))
        egstart = os.path.join(xdg, "autostart", "nfua-edge-grab.desktop")
        with open(egstart, "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=x\nExec=%s --start\n" % eg)   # /usr/bin/nfua-edge-grab there
        apps = S.load_apps()
        A = {a["id"]: a for a in apps}
        d = A["desktop"]
        check("distro desktop: --status runs /usr/bin/nfua-desktop", S.argv_of(d["status"]) == [desk, "--status"], S.argv_of(d["status"]))
        check("distro desktop: --restart runs /usr/bin/nfua-desktop", S.argv_of(d["restart"]["cmd"]) == [desk, "--restart"],
              S.argv_of(d["restart"]["cmd"]))
        s = A["snip"]
        check("distro snip: --status is nfua-snip --status", S.argv_of(s["status"]) == [snip, "--status"], S.argv_of(s["status"]))
        check("distro snip: --restart is nfua-snip --restart", S.argv_of(s["restart"]["cmd"]) == [snip, "--restart"])
        check("distro snip: launcher check finds nfua-snip", S.launcher_path(s["launcher"]) == snip, S.launcher_path(s["launcher"]))
        check("distro snip: its folder is /usr/lib/nfua/nfua-snip", s["path"] == os.path.join(pkg, "nfua-snip"), s["path"])
        check("distro snip: the processes are recognised by the packaged scripts",
              [S.path(p["script"]) for p in s["procs"]] == [os.path.join(pkg, "nfua-snip", "snip.py"),
                                                            os.path.join(pkg, "nfua-snip", "snip-print-watch")],
              [S.path(p["script"]) for p in s["procs"]])
        e = A["edge-grab"]
        check("distro edge-grab: the launcher check finds /usr/bin/nfua-edge-grab (not a missing edge-grab)",
              S.launcher_path(e["launcher"]) == eg, S.launcher_path(e["launcher"]))
        check("distro edge-grab: the start file is the package's nfua-edge-grab.desktop",
              S.autostart_file("edge-grab.desktop") == egstart and S.autostart_state("edge-grab.desktop") == "on")
        unit = next(u for u in S.UNITS if u["name"] == "nfua-edge-grab")
        check("distro edge-grab: the unit runs the packaged binary, not the --start wrapper",
              S.argv_of(unit["exec"]) == [egbin], S.argv_of(unit["exec"]))
        check("distro edge-grab: its process script is the packaged binary", S.path(e["procs"][0]["script"]) == egbin)
        bad, _ = S.start_file_findings([e], None)
        check("distro edge-grab: no start-file / launcher problem", bad == [], bad)
        # without the maps (the code before this batch): the same stand-ins give problems
        keep = [dict(m) for m in (S.PACKAGED_DIRS, S.PACKAGED_COMMANDS, S.PACKAGED_LAUNCHERS, S.PACKAGED_AUTOSTART)]
        for m in (S.PACKAGED_DIRS, S.PACKAGED_COMMANDS, S.PACKAGED_LAUNCHERS, S.PACKAGED_AUTOSTART):
            m.clear()
        old = (S.argv_of(s["status"])[0], S.launcher_path(e["launcher"]), S.autostart_file("edge-grab.desktop"))
        check("without the maps: snip status, edge-grab launcher and start file are all missing", old[0] != snip and old[1] is None
              and old[2] is None, old)
        for m, v in zip((S.PACKAGED_DIRS, S.PACKAGED_COMMANDS, S.PACKAGED_LAUNCHERS, S.PACKAGED_AUTOSTART), keep):
            m.update(v)
        # this PC's own names win over the packaged ones
        udesk = exe(os.path.join(home, ".local", "bin", "nfua-desktop"))
        usnip = exe(os.path.join(home, ".local", "bin", "snip"))
        ueg = exe(os.path.join(home, ".local", "bin", "edge-grab"))
        exe(os.path.join(apps_dir, "snip", "snip.py"))
        os.makedirs(S.AUTOSTART, exist_ok=True)
        with open(os.path.join(S.AUTOSTART, "edge-grab.desktop"), "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=x\nExec=/bin/true\n")
        apps = S.load_apps()
        A = {a["id"]: a for a in apps}
        check("dev PC: desktop status = ~/.local/bin/nfua-desktop", S.argv_of(A["desktop"]["status"])[0] == udesk)
        check("dev PC: snip status = ~/.local/bin/snip, folder <apps>/snip",
              S.argv_of(A["snip"]["status"])[0] == usnip and A["snip"]["path"] == os.path.join(apps_dir, "snip"))
        check("dev PC: edge-grab launcher = ~/.local/bin/edge-grab, its own start file, the unit runs it",
              S.launcher_path("edge-grab") == ueg and S.autostart_file("edge-grab.desktop") == os.path.join(S.AUTOSTART, "edge-grab.desktop")
              and S.argv_of(unit["exec"]) == [ueg])
    finally:
        S.HOME, S.AUTOSTART, S.ROOT, S.PACKAGED_ROOT, S.SYSTEM_BIN, xcd, os.environ["HOME"] = saved
        if xcd is None:
            os.environ.pop("XDG_CONFIG_DIRS", None)
        else:
            os.environ["XDG_CONFIG_DIRS"] = xcd
        S.load_apps()                       # the maps of the real apps.toml again

# ---------------------------------------------------------------- 6: licence records
NOTICE = ("Copyright 2006-2008 Example Org, Inc.; 2007 A. Person: the stock pictures of an example theme.\n"
          "Licence: GPL-2.0-or-later\n\nWhat: frame-0001.png .. frame-0003.png, copied unchanged.\n")
with tempfile.TemporaryDirectory(prefix="nfua-m3batch-lic-") as repo:
    files = {"theme/spinner/SOURCE.txt": NOTICE, "theme/spinner/frame-0001.png": "x", "artwork/a.png": "x",
             "artwork/b.png": "x", "install.py": "print(1)\n", "LICENSE": licences.UNLICENSE_TEXT}
    for rel, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(repo, rel)) or repo, exist_ok=True)
        with open(os.path.join(repo, rel), "w") as f:
            f.write(text)
    res = licences.classify(repo, files=sorted(files))
    third = res["third"].get("theme/spinner", {})
    check("SOURCE.txt: the holders come from its notice", third.get("copyright") == "2006-2008 Example Org, Inc.; 2007 A. Person",
          third.get("copyright"))
    text = licences.dep5("nfua-x", res)
    check("DEP-5: the third-party stanza names the holders, one per line (not 'the upstream authors')",
          "Copyright: 2006-2008 Example Org, Inc.\n           2007 A. Person\nLicense: GPL-2.0-or-later" in text
          and "the upstream authors" not in text, text)
    check("DEP-5: its Comment is the first line that is not the notice / licence", "Comment: What: frame-0001.png" in text, text)
    with open(os.path.join(repo, "theme/spinner/COPYING"), "w") as f:
        f.write("Copyright (C) 1999 Other Holder\n\nGNU GENERAL PUBLIC LICENSE\nVersion 2\n")
    res2 = licences.classify(repo, files=sorted(files) + ["theme/spinner/COPYING"])
    check("a licence file next to SOURCE.txt (before or after it): the SOURCE.txt holders win",
          res2["third"]["theme/spinner"]["copyright"] == "2006-2008 Example Org, Inc.; 2007 A. Person"
          and licences.classify(repo, files=["theme/spinner/COPYING"] + sorted(files))["third"]["theme/spinner"]["copyright"]
          == "2006-2008 Example Org, Inc.; 2007 A. Person", res2["third"]["theme/spinner"])
    os.remove(os.path.join(repo, "theme/spinner/SOURCE.txt"))
    res3 = licences.classify(repo, files=["theme/spinner/COPYING", "theme/spinner/frame-0001.png"])
    check("a licence file alone: its own notice as before", res3["third"]["theme/spinner"]["copyright"] == "(C) 1999 Other Holder"
          or res3["third"]["theme/spinner"]["copyright"] == "1999 Other Holder", res3["third"]["theme/spinner"])
    with open(os.path.join(repo, "theme/spinner/SOURCE.txt"), "w") as f:
        f.write(NOTICE)
    check("source_holders: no Copyright line -> None", licences.source_holders("Licence: MIT\n") is None)
    derived = {"usr/share/backgrounds/nfua/*.jpg": "artwork/*.png"}
    text = licences.dep5("nfua-x", res, derived=derived)
    art = text.split("License: CC0-1.0")[0].rsplit("Files: ", 1)[1]
    check("derived: the staged JPEGs are in the CC0 art stanza, after the PNGs",
          "artwork/a.png" in art and "usr/share/backgrounds/nfua/*.jpg" in art, text)
    check("derived: without the declaration they are in no stanza (they would fall under Files: * = Unlicense)",
          "usr/share/backgrounds" not in licences.dep5("nfua-x", res))
    dv = licences.derived_classes(res, {"usr/a/*.jpg": "nothing/*.png", "usr/lib/x/i.py": "install.py",
                                        "usr/share/t/*.png": "theme/spinner/*.png", "usr/mixed": ["artwork/*.png", "install.py"]})
    check("derived: a source glob with no file -> unknown", any(p == "usr/a/*.jpg" for p, _ in dv["unknown"]), dv)
    check("derived: from code -> covered by Files: * (code)", dv["code"] == ["usr/lib/x/i.py"], dv)
    check("derived: from a third-party folder -> that folder's stanza",
          dv["third"] == {"theme/spinner": ["usr/share/t/*.png"]}
          and "Files: theme/spinner/*\n       usr/share/t/*.png" in licences.dep5("nfua-x", res, derived={"usr/share/t/*.png": "theme/spinner/*.png"}), dv)
    check("derived: sources of different licences -> unknown", any(p == "usr/mixed" for p, _ in dv["unknown"]), dv)

bgrepo = os.path.join(S.ROOT, "nfua-backgrounds")
if os.path.isdir(os.path.join(bgrepo, "artwork")):
    r = subprocess.run([sys.executable, "-B", os.path.join(HERE, "nfua_shell.py"), "--copyright", "backgrounds", "--json"],
                       capture_output=True, text=True, timeout=120,
                       env={k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")})
    try:
        j = json.loads(r.stdout)
    except ValueError:
        j = {}
    check("--copyright backgrounds --json: exit 0, no unknown, the JPEGs and avatars derived as CC0-1.0",
          r.returncode == 0 and j.get("counts", {}).get("unknown") == 0
          and j.get("derived") == [
              {"path": "usr/share/backgrounds/nfua/*.jpg", "from": "artwork/*.png", "licence": "CC0-1.0"},
              {"path": "usr/share/nfua/avatars/*.png", "from": "avatars/default/*.png", "licence": "CC0-1.0"},
              {"path": "usr/share/nfua/avatars/gallery/*.png", "from": "avatars/gallery/*.png", "licence": "CC0-1.0"},
              {"path": "usr/share/pixmaps/nfua-default-avatar.png", "from": "avatars/default/nfua-default-avatar.png", "licence": "CC0-1.0"},
          ],
          (r.returncode, r.stderr[-300:], j.get("derived"), j.get("counts")))
    check("--copyright backgrounds: the CC0 stanza lists the shipped JPEGs",
          "usr/share/backgrounds/nfua/*.jpg\nCopyright: " in j.get("text", ""), j.get("text", "")[:800])
else:
    print("SKIP --copyright backgrounds: no %s" % bgrepo)

# ---------------------------------------------------------------- 7: doctor, Qt tests that end in sys.exit
BAD = "import sys\nfrom PyQt6.QtWidgets import QApplication\napp = QApplication([])\nsys.exit(0)\n"
cases = [
    (BAD, 4, "PyQt6 import, last statement sys.exit"),
    ("import sys\nfrom nfua_common import qt\n\ndef main():\n    return 0\n\nif __name__ == '__main__':\n    sys.exit(main())\n", 8,
     "the library's qt package, sys.exit inside the closing __main__ block"),
    ("import sys\nfrom nfua_common.qt import offscreen\nfrom nfua_common import testing\ntesting.qt_exit(t)\n", None, "ends with testing.qt_exit"),
    ("import sys\nfrom PyQt6 import QtCore\nfrom nfua_common.qt import leave\nleave.leave(0)\nsys.exit(1)\n", None, "uses leave.leave"),
    ("import os, sys\nimport PySide6\nsys.stdout.flush()\nos._exit(0)\n", None, "os._exit"),
    ("import sys\nprint('no Qt')\nsys.exit(0)\n", None, "no Qt import"),
    ("import sys\nfrom PyQt6 import QtCore\nsys.exit(0)\nprint('after')\n", None, "last statement is not sys.exit"),
    ("from PyQt6 import (\n", None, "a file that does not parse"),
    ("import subprocess, sys\nsubprocess.run(['python3', '-c', 'import PyQt6'])\nsys.exit(0)\n", None, "Qt only in a child's text"),
]
for text, want, what in cases:
    got = S.qt_exit_text(text)
    check("qt_exit_text: %s -> %s" % (what, want), got == want, got)
with tempfile.TemporaryDirectory(prefix="nfua-m3batch-qt-") as root:
    def repo_with(name, files):
        d = os.path.join(root, name)
        for rel, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
            with open(os.path.join(d, rel), "w") as f:
                f.write(text)
        subprocess.run(["git", "init", "-q", d], check=True)
        subprocess.run(["git", "-C", d, "add", "-A"], check=True)
    repo_with("nfua-qa", {"tests/a_test.py": BAD, "tests/ok_test.py": BAD.replace("sys.exit(0)", "testing.qt_exit(0)"),
                          "app.py": BAD, "tests/untracked_later.py": "x = 1\n"})
    repo_with("nfua-qb", {"tests/sub/tests/b_test.py": BAD, "tests/plain.py": "import sys\nsys.exit(0)\n"})
    with open(os.path.join(root, "nfua-qa", "tests", "untracked.py"), "w") as f:
        f.write(BAD)
    saved_root = S.ROOT
    S.ROOT = root
    try:
        apps = [{"dir": "nfua-qa"}, {"dir": "nfua-qb"}, {"dir": "nfua-qa"}, {"dir": "nfua-missing"}]
        found, n = S.qt_exit_findings(apps)
        check("qt_exit_findings: tracked tests/ files only (not app code, not untracked), each repo once",
              found == ["nfua-qa/tests/a_test.py:4", "nfua-qb/tests/sub/tests/b_test.py:4"] and n == 3, (found, n))
        name, bad, detail, known = S.qt_exit_check(apps)
        check("the doctor check: one line per repo, report only (known), named in DEV_ONLY_CHECKS",
              bad == ["nfua-qa (1): tests/a_test.py:4", "nfua-qb (1): tests/sub/tests/b_test.py:4"]
              and known.startswith("report only: 2 files in 2 repos") and name in S.DEV_ONLY_CHECKS, (bad, known))
        name, bad, detail, known = S.qt_exit_check([{"dir": "nfua-missing"}])
        check("the doctor check: nothing found -> ok, no known text", bad == [] and known == "" and "0 Qt test files" in detail, detail)
    finally:
        S.ROOT = saved_root

print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
