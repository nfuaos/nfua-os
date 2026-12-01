#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 2, contract K1; plan 3.3 root helpers):

- `install.py --system --destdir DIR` into a fresh folder with a fresh HOME (nfua_common.testing.stage): the layout
  lint; the wrapper; the menu entry running the packaged command; the icon sizes (drawn from the slot as the user
  install draws them); the root helper in its own folder /usr/libexec/nfua/nfua-cleanup (the user install's helper
  files byte for byte, 0644: no #! line, the bus runs it through python3; loading its own nfua_cleanup/ copy: run as
  a user it refuses), bus-activated from it, its bus policy in /usr/share/dbus-1/system.d and the polkit action (the repo's
  files); nothing under /etc, no /usr/local path in any wiring file, no window code next to the helper, no repo-only
  part, every executable file starts with #!;
- `install.py --helper` refuses (exit 2, nothing written) where the package's helper is installed, `--undo` leaves
  it and /var/lib/nfua-cleanup alone (the user part still goes);
- the user install is unchanged without the package (this PC): the same output and files as BASE in a throwaway
  HOME + fake root (tests/userinstall_ref.py; BASE's result in tests/data, re-run from git where git has it).
Never the real root, never sudo: fake roots only (NFUA_CLEANUP_INSTALL_ROOT). Run by tests/all.sh (no screen);
`--record` writes the reference from BASE (needs the git history)."""
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(1, os.environ.get("NFUA_COMMON") or "")
import userinstall_ref as ui  # noqa: E402

APP = "nfua-cleanup"
BASE = "cd6ef18"            # the last commit before `install.py --system` (the user-install reference)
REF = os.path.join(HERE, "data", "user-install-%s.json" % BASE)
FAKE_VAR = "NFUA_CLEANUP_INSTALL_ROOT"
SCENARIO = (["--status"], ["--dry-run"], [], "SNAP", ["--helper", "--dry-run"], ["--helper"], "SNAP", ["--status"],
            ["--helper"], ["--undo", "--dry-run"], ["--undo"], "SNAP", ["--bogus"])


def collect(kind):
    return ui.collect(ROOT, BASE, SCENARIO, FAKE_VAR, kind, APP)


if sys.argv[1:] == ["--record"]:
    ui.record(REF, collect("base"))
    print("recorded", REF)
    sys.exit(0)

from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

LIB = "/usr/lib/nfua/" + APP
X = "/usr/libexec/nfua/nfua-cleanup"
HELPER = X + "/nfua-cleanup-helper"
BUS = "io.github.nfuaos.Cleanup1"
HELPER_FILES = {HELPER: "service/cleanup_helper.py", X + "/nfua_cleanup/__init__.py": "nfua_cleanup/__init__.py",
                X + "/nfua_cleanup/guard.py": "nfua_cleanup/guard.py", X + "/nfua_cleanup/base.py": "nfua_cleanup/base.py",
                X + "/nfua_cleanup/system.py": "nfua_cleanup/system.py"}
t = Checks("system stage")
scratch = ui.scratch_dir("nfua-cleanup-stage-")


def keys(path, section="[Desktop Entry]"):
    out, inside = {}, False
    with open(path, encoding="utf-8") as f:
        for line in f.read().splitlines():
            if line.startswith("["):
                inside = line.strip() == section
            elif inside and "=" in line:
                k, v = line.split("=", 1)
                out[k] = v
    return out


def staged_package():
    run = stage.run(os.path.join(ROOT, "install.py"))
    must = ["/usr/bin/" + APP, LIB + "/run.py", LIB + "/nfua_cleanup/ui/app.py", "/usr/share/applications/%s.desktop" % APP,
            "/usr/share/dbus-1/system-services/%s.service" % BUS, "/usr/share/dbus-1/system.d/%s.conf" % BUS,
            "/usr/share/polkit-1/actions/io.github.nfuaos.cleanup.policy"] + list(HELPER_FILES)
    must += ["/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP) for z in (16, 24, 32, 48, 64, 128, 256)]
    stage.check(t, run, arch="all", must=must)
    if run.rc != 0:
        return run
    d = run.dest

    def text(p, mode="r"):
        with open(d + p, mode) as f:
            return f.read()
    t.eq(text("/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB, "the wrapper")
    e = keys(d + "/usr/share/applications/%s.desktop" % APP)
    t.eq((e.get("Exec"), e.get("Icon"), e.get("Name")), (APP, APP, "Disk Cleanup"), "the menu entry runs the packaged command")
    t.ok("System;" in e.get("Categories", ""), "the menu entry has a main category (System)")
    for p, src in HELPER_FILES.items():
        with open(os.path.join(ROOT, src), "rb") as f:
            t.ok(text(p, "rb") == f.read(), "%s is the repo's %s byte for byte" % (p, src))
    t.ok(os.stat(d + HELPER).st_mode & 0o777 == 0o644,
         "the helper has no #! line, so no exec bit (0644): the bus runs it through /usr/bin/python3 -I -B")
    t.eq(sorted(p for p in run.staged if p.startswith(X + "/")), sorted(HELPER_FILES),
         "next to the helper only its own stdlib modules (no window code, nothing else)")
    s = keys(d + "/usr/share/dbus-1/system-services/%s.service" % BUS, "[D-BUS Service]")
    t.eq(s, {"Name": BUS, "Exec": "/usr/bin/python3 -I -B " + HELPER, "User": "root"},
         "the helper is bus-activated from the packaged copy, as root, isolated")
    for p, src in (("/usr/share/dbus-1/system.d/%s.conf" % BUS, "system/%s.conf" % BUS),
                   ("/usr/share/polkit-1/actions/io.github.nfuaos.cleanup.policy", "system/io.github.nfuaos.cleanup.policy")):
        with open(os.path.join(ROOT, src), "rb") as f:
            t.ok(text(p, "rb") == f.read(), "%s = the repo's %s" % (p, src))
    r = subprocess.run([sys.executable, "-I", d + HELPER], capture_output=True, text=True, timeout=60, cwd="/",
                       stdin=subprocess.DEVNULL)
    t.ok(r.returncode == 2 and "runs as root" in r.stdout + r.stderr,
         "the staged helper loads its own nfua_cleanup/ copy and refuses to run as a user",
         (r.returncode, (r.stdout + r.stderr)[-300:]))
    staged = run.staged
    t.eq([p for p in staged if p.startswith("/etc/")], [], "nothing under /etc (no /etc/dbus-1: the bus policy is in /usr/share)")
    every = "".join(text(p, "rb").decode("utf-8", "replace") for p in staged
                    if not p.startswith((LIB + "/", X + "/")) and not p.endswith(".png"))
    t.ok("/usr/local" not in every, "no staged wiring file (wrapper, entry, bus, polkit) names /usr/local")
    repo_only = [p for p in staged if p.startswith(LIB + "/") and (
        p[len(LIB) + 1:].split("/")[0] in ("shots", "tests", "packaging", "system", "service", "install.py", ".git")
        or p.endswith((".md", ".service", ".conf", ".policy", ".pyc")))]
    t.eq(repo_only, [], "no repo-only part in the code folder (tests, docs, installer, the user install's root files)")
    nobang = [p for p in staged if os.stat(d + p).st_mode & 0o111 and text(p, "rb")[:2] != b"#!"]
    t.eq(nobang, [], "every executable staged file starts with #! (lintian)")
    t.eq([p for p in staged if text(p, "rb")[:4] == b"\x7fELF"], [], "no compiled file (architecture all)")
    return run


def tree(top):
    return sorted(os.path.relpath(os.path.join(a, n), top) for a, _ds, ns in os.walk(top) for n in ns)


def packaged_refusal():
    """A fake root WITH the package's helper: --helper refuses and writes nothing; --undo leaves it alone."""
    fake, home = os.path.join(scratch, "pkgroot"), os.path.join(scratch, "pkghome")
    os.makedirs(fake + X)
    os.makedirs(fake + "/var/lib/nfua-cleanup")
    os.makedirs(home)
    with open(fake + HELPER, "w") as f:
        f.write("# packaged\n")
    with open(fake + "/var/lib/nfua-cleanup/changes.log", "w") as f:
        f.write("kept\n")
    env = {"PATH": "/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8", "NFUA_COMMON": os.environ.get("NFUA_COMMON", ""),
           "XDG_CONFIG_HOME": home + "/.config", "XDG_DATA_HOME": home + "/.local/share",
           "XDG_STATE_HOME": home + "/.local/state", "XDG_CACHE_HOME": home + "/.cache", FAKE_VAR: fake,
           "NFUA_HARNESS": "1", "QT_QPA_PLATFORM": "offscreen"}

    def ins(*args):
        return subprocess.run([sys.executable, "-B", os.path.join(ROOT, "install.py")] + list(args), env=env,
                              capture_output=True, text=True, timeout=180, stdin=subprocess.DEVNULL)
    before = tree(fake)
    for args in (["--helper"], ["--helper", "--dry-run"]):
        p = ins(*args)
        t.ok(p.returncode == 2 and "already has its root helper" in p.stderr,
             "with the package's helper: install.py %s refuses (exit 2)" % " ".join(args), (p.returncode, p.stdout, p.stderr))
    t.eq(tree(fake), before, "the refusal wrote nothing into the root")
    t.eq(tree(home), [], "the refusal wrote nothing into HOME")
    p = ins()
    t.ok(p.returncode == 0 and os.path.exists(home + "/.local/bin/" + APP), "the user part still installs",
         (p.returncode, p.stdout[-300:], p.stderr[-300:]))
    p = ins("--undo")
    t.ok(p.returncode == 0 and "left alone" in p.stdout, "--undo with the package's helper: says it leaves it alone",
         (p.returncode, p.stdout[-400:], p.stderr[-300:]))
    t.eq(tree(fake), before, "--undo removed nothing of the package (helper, /var/lib/nfua-cleanup)")
    t.ok(not os.path.exists(home + "/.local/bin/" + APP), "--undo removed your part")


def user_install_unchanged():
    with open(REF) as f:
        ref = json.load(f)
    if ui.base_available(ROOT, BASE):
        t.eq(collect("base"), ref, "the stored reference is what %s does (run again from git)" % BASE)
    now = collect("tree")
    auto_dest = "/usr/local/libexec/nfua-cleanup/automation.txt"
    auto_rel = auto_dest.lstrip("/")
    for row in now["rows"]:
        args = row[0]
        if args == ["--status"]:
            st = json.loads(row[2])
            val = st.get("helper", {}).pop(auto_dest, None)
            t.ok(val in ("missing", "current"), "--status tracks automation.txt (%r)" % (val,))
            row[2] = json.dumps(st, indent=1) + "\n"
        elif args == ["--helper", "--dry-run"]:
            line = "  would write %s (644)\n" % auto_dest
            t.ok(line in row[2], "--helper --dry-run includes automation.txt")
            row[2] = row[2].replace(line, "", 1)
        elif args == ["--helper"]:
            line = "  %s (644)\n" % auto_dest
            t.ok(line in row[2], "--helper installs automation.txt")
            row[2] = row[2].replace(line, "", 1)
        elif args == ["--undo", "--dry-run"]:
            line = "  would run: rm -f <root>%s\n" % auto_dest
            t.ok(line in row[2], "--undo --dry-run removes automation.txt")
            row[2] = row[2].replace(line, "", 1)
        elif args == ["--undo"]:
            line = "  rm -f <root>%s\n" % auto_dest
            t.ok(line in row[2], "--undo removes automation.txt")
            row[2] = row[2].replace(line, "", 1)
    if len(now["snapshots"]) >= 2:
        t.ok(now["snapshots"][1]["root"].pop(auto_rel, "").endswith(" 644"),
             "installed root snapshot has automation.txt (mode 644)")
        ir_key = ".local/share/nfua-cleanup/install-root.json"
        t.ok(ir_key in now["snapshots"][1]["home"], "installed home snapshot has install-root.json")
        now["snapshots"][1]["home"].pop(ir_key, None)
        ref["snapshots"][1]["home"].pop(ir_key, None)
    ui.compare(t, ref, now, BASE, changed=("usr/local/libexec/nfua-cleanup/nfua-cleanup-helper",
                                           "usr/local/libexec/nfua-cleanup/nfua_cleanup/system.py"))


try:
    run = staged_package()
    run.cleanup()
    t.section(packaged_refusal)
    t.section(user_install_unchanged)
finally:
    real = os.path.realpath(scratch)
    if os.path.basename(real).startswith("nfua-cleanup-stage-"):
        shutil.rmtree(real, ignore_errors=True)
sys.exit(t.finish())
