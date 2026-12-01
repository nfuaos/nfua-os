#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 2, contract K1; plan 3.3 root helpers):

- `install.py --system --destdir DIR` into a fresh folder with a fresh HOME (nfua_common.testing.stage): the layout
  lint; the wrapper; the menu entry running the packaged command with the .deb / AppImage types; the icon sizes
  (the user's set byte for byte); the code with catalog/, icons/ and tools/ (Components & Extras runs
  tools/vkcapture-build.sh: executable, #!); the helper folder /usr/libexec/nfua/nfua-install (the helper and its
  stdlib modules byte for byte, the helper 0644: no #! line, the bus and the timer run it through python3; it loads
  its own copy and refuses to run as a user); nfua-update.timer / .service in /usr/lib/systemd/system running the
  packaged helper, NOT enabled; bus activation, policy in /usr/share/dbus-1/system.d, polkit; nothing under /etc,
  no /usr/local in any wiring file, every executable file starts with #!;
- the window reads the package's helper version (client.helper_version) and the package's timer counts as
  installed (autocfg.timer_installed: the helper's SetAuto and `--updates auto` state); this PC's places as before;
- `install.py --helper` refuses (exit 2, nothing written) where the package's helper is installed, `--undo` leaves
  the package's system part alone; `--system` runs before the root refusal (the build may run as root);
- the user install is unchanged without the package (this PC): the same output and files as BASE in a throwaway
  HOME + fake root (tests/userinstall_ref.py; BASE's result in tests/data, re-run from git where git has it).
Never the real root, never sudo or systemctl: fake roots and stand-ins only. Run by tests/all.sh (no screen);
`--record` writes the reference from BASE (needs the git history)."""
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
import userinstall_ref as ui  # noqa: E402

APP = "nfua-install"
BASE = "c351911"            # the last commit before `install.py --system` (the user-install reference)
REF = os.path.join(HERE, "data", "user-install-%s.json" % BASE)
FAKE_VAR = "NFUA_INSTALL_INSTALL_ROOT"
SCENARIO = (["--status"], ["--dry-run"], [], "SNAP", ["--helper", "--dry-run"], ["--helper"], "SNAP", ["--status"],
            ["--default-opener", "--dry-run"], ["--undo", "--dry-run"], ["--undo"], "SNAP", ["--bogus"])
# the helper files this wave changed (the package's timer counts as installed): the user install's --helper copies
# them as before, with the new content (this PC's helper is then "older" until --helper)
CHANGED_ROOT = ["usr/local/libexec/nfua-install/nfua-install-helper",
                "usr/local/libexec/nfua-install/nfua_install/aptplan.py",
                "usr/local/libexec/nfua-install/nfua_install/aptread.py",
                "usr/local/libexec/nfua-install/nfua_install/autocfg.py",
                "usr/local/libexec/nfua-install/nfua_install/names.py",
                "usr/local/libexec/nfua-install/nfua_install/rollback.py"]


def collect(kind):
    return ui.collect(ROOT, BASE, SCENARIO, FAKE_VAR, kind, APP)


if sys.argv[1:] == ["--record"]:
    ui.record(REF, collect("base"))
    print("recorded", REF)
    sys.exit(0)

import libpath  # noqa: E402,F401  (the library)
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

LIB = "/usr/lib/nfua/" + APP
X = "/usr/libexec/nfua/nfua-install"
HELPER = X + "/nfua-install-helper"
OLD = "/usr/local/libexec/nfua-install"
BUS = "io.github.nfuaos.Install1"
UNITS = ("nfua-update.timer", "nfua-update.service")
MODULES = ("__init__", "names", "aptplan", "debfile", "aptread", "autocfg", "rollback", "locales")
t = Checks("system stage")
scratch = ui.scratch_dir("nfua-install-stage-")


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


def repo(rel, mode="r"):
    with open(os.path.join(ROOT, rel), mode) as f:
        return f.read()


def staged_package():
    run = stage.run(os.path.join(ROOT, "install.py"))
    must = ["/usr/bin/" + APP, LIB + "/run.py", LIB + "/nfua_install/ui/app.py", LIB + "/catalog/programs.json",
            LIB + "/tools/vkcapture-build.sh", LIB + "/tools/gamecapture-build.sh",
            LIB + "/icons/app/png-full/app-installer_48.png", HELPER,
            "/usr/share/applications/%s.desktop" % APP, "/usr/share/dbus-1/system-services/%s.service" % BUS,
            "/usr/share/dbus-1/system.d/%s.conf" % BUS, "/usr/share/polkit-1/actions/io.github.nfuaos.install.policy"]
    must += [X + "/nfua_install/%s.py" % m for m in MODULES] + ["/usr/lib/systemd/system/" + u for u in UNITS]
    stage.check(t, run, arch="all", must=must)
    if run.rc != 0:
        return run
    d = run.dest

    def text(p, mode="r"):
        with open(d + p, mode) as f:
            return f.read()
    t.eq(text("/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB, "the wrapper")
    e = keys(d + "/usr/share/applications/%s.desktop" % APP)
    t.eq((e.get("Exec"), e.get("Icon")), (APP + " %f", APP), "the menu entry runs the packaged command")
    t.ok("System;" in e.get("Categories", "") and "application/vnd.debian.binary-package" in e.get("MimeType", ""),
         "the menu entry has a main category and the package file types", e)
    bad = [z for z in (16, 24, 32, 48, 64, 128, 256) if text("/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb")
           != repo("icons/app/png-full/app-installer_%d.png" % z, "rb")]
    t.eq(bad, [], "every icon size is the user's picture byte for byte")
    t.ok(text(HELPER, "rb") == repo("service/install_helper.py", "rb"), "the helper is service/install_helper.py byte for byte")
    bad = [m for m in MODULES if text(X + "/nfua_install/%s.py" % m, "rb") != repo("nfua_install/%s.py" % m, "rb")]
    t.eq(bad, [], "the helper's nfua_install/ modules are the repo's byte for byte")
    t.eq(sorted(p for p in run.staged if p.startswith(X + "/")),
         sorted([HELPER] + [X + "/nfua_install/%s.py" % m for m in MODULES]),
         "the helper folder holds only the helper and its stdlib modules (no window code)")
    t.ok(os.stat(d + HELPER).st_mode & 0o777 == 0o644,
         "the helper has no #! line, so no exec bit (0644): the bus and the timer run it through /usr/bin/python3")
    t.ok(os.stat(d + LIB + "/tools/vkcapture-build.sh").st_mode & 0o111, "tools/vkcapture-build.sh stays executable")
    t.ok(os.stat(d + LIB + "/tools/gamecapture-build.sh").st_mode & 0o111, "tools/gamecapture-build.sh stays executable")
    r = subprocess.run([sys.executable, "-I", d + HELPER, "--auto-run"], capture_output=True, text=True, timeout=60, cwd="/",
                       stdin=subprocess.DEVNULL)
    t.ok(r.returncode != 0 and "root" in (r.stdout + r.stderr).lower(),
         "the staged helper loads its own copy and refuses to run as a user", (r.returncode, (r.stdout + r.stderr)[-300:]))
    for u in UNITS:
        t.eq(text("/usr/lib/systemd/system/" + u),
             repo("system/" + u).replace(OLD, X).replace("Shipped DISABLED by install.py --helper;",
                                                         "Shipped DISABLED by the nfua-install package;"),
             "%s: the repo's unit with the packaged helper" % u)
    t.ok("ExecStart=/usr/bin/python3 -I -B %s --auto-run" % HELPER in text("/usr/lib/systemd/system/nfua-update.service"),
         "the automatic-updates run uses the packaged helper")
    staged = run.staged
    t.eq([p for p in staged if ".wants/" in p or ".requires/" in p], [], "the timer is NOT enabled (no .wants link)")
    s = keys(d + "/usr/share/dbus-1/system-services/%s.service" % BUS, "[D-BUS Service]")
    t.eq(s, {"Name": BUS, "Exec": "/usr/bin/python3 -I -B " + HELPER, "User": "root"},
         "the helper is bus-activated from the packaged copy, as root, isolated")
    for p, src in (("/usr/share/dbus-1/system.d/%s.conf" % BUS, "system/%s.conf" % BUS),
                   ("/usr/share/polkit-1/actions/io.github.nfuaos.install.policy", "system/io.github.nfuaos.install.policy")):
        t.ok(text(p, "rb") == repo(src, "rb"), "%s = the repo's %s" % (p, src))
    t.eq([p for p in staged if p.startswith("/etc/")], [], "nothing under /etc (no settings: automatic updates off)")
    every = "".join(text(p, "rb").decode("utf-8", "replace") for p in staged
                    if not p.startswith((LIB + "/", X + "/")) and not p.endswith(".png"))
    t.ok("/usr/local" not in every, "no staged wiring file (wrapper, entry, units, bus, polkit) names /usr/local")
    repo_only = [p for p in staged if p.startswith(LIB + "/") and (
        p[len(LIB) + 1:].split("/")[0] in ("shots", "tests", "packaging", "system", "service", "install.py", ".git")
        or p.endswith((".md", ".pyc")))]
    t.eq(repo_only, [], "no repo-only part in the code folder (tests, docs, installer, root files, the helper's source)")
    nobang = [p for p in staged if os.stat(d + p).st_mode & 0o111 and text(p, "rb")[:2] != b"#!"]
    t.eq(nobang, [], "every executable staged file starts with #! (lintian)")
    t.eq([p for p in staged if text(p, "rb")[:4] == b"\x7fELF"], [], "no compiled file (architecture all)")
    return run


def packaged_places():
    """The window and the helper find the package's helper version and timer (fake roots)."""
    from nfua_install import autocfg, client
    pkg, local, none = (os.path.join(scratch, x) for x in ("pk", "local", "none"))
    for r, helper, unit_dir in ((pkg, client.PACKAGED_HELPER_FILE, autocfg.PACKAGED_UNIT_DIR),
                                (local, client.HELPER_FILE, autocfg.UNIT_DIR)):
        os.makedirs(r + os.path.dirname(helper))
        with open(r + helper, "w") as f:
            f.write('VERSION = "1.2"\n')
        os.makedirs(r + unit_dir)
        open(r + unit_dir + "/" + autocfg.TIMER, "w").close()
    os.makedirs(none)
    t.eq(client.helper_version(pkg), "1.2", "the package's helper version is read (features not greyed as Outdated)")
    t.eq(client.helper_version(local), "1.2", "this PC's /usr/local helper version, as before")
    t.eq(client.helper_version(none), None, "no helper: None, as before")
    t.ok(autocfg.timer_installed(pkg), "the package's timer in /usr/lib/systemd/system counts as installed")
    t.ok(autocfg.timer_installed(local), "this PC's timer in /etc/systemd/system, as before")
    t.ok(not autocfg.timer_installed(none), "no timer: not installed")
    src = repo("service/install_helper.py")
    t.ok("autocfg.timer_installed(self.root)" in src and "autocfg.UNIT_DIR + \"/\" + autocfg.TIMER" not in src,
         "the helper's SetAuto takes the package's timer as installed")
    src = repo("install.py")
    t.ok(src.index('if "--system" in sys.argv[1:]:') < src.index("    if root_refusal():"),
         "install.py: --system is handled before the root refusal")


def tree(top):
    return sorted(os.path.relpath(os.path.join(a, n), top) for a, _ds, ns in os.walk(top) for n in ns)


def packaged_refusal():
    fake, home = os.path.join(scratch, "pkgroot"), os.path.join(scratch, "pkghome")
    os.makedirs(fake + X)
    os.makedirs(fake + "/var/lib/nfua-install")
    with open(fake + HELPER, "w") as f:
        f.write('VERSION = "1.2"\n')
    with open(fake + "/var/lib/nfua-install/changes.log", "w") as f:
        f.write("kept\n")
    os.makedirs(home)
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
    p = ins("--undo")
    t.ok(p.returncode == 0 and "left alone" in p.stdout, "--undo with the package: leaves its system part alone",
         (p.returncode, p.stdout[-400:], p.stderr[-300:]))
    t.eq(tree(fake), before, "--undo removed nothing of the package (helper, /var/lib/nfua-install)")


BUNDLE_ROOT = [
    "usr/local/libexec/nfua-install/nfua_common/__init__.py",
    "usr/local/libexec/nfua-install/nfua_common/automation.py",
    "usr/local/libexec/nfua-install/nfua_common/data/automation.txt",
]


def _strip_bundle(now):
    """Verify the dev --helper nfua_common bundle entries are present in NOW, then strip them so
    ui.compare() checks every other output line and file against the pre-package reference BASE."""
    cleaned = json.loads(json.dumps(now))
    for row in cleaned["rows"]:
        args, _rc, out = row
        if args == ["--status"]:
            st = json.loads(out)
            h = st.get("helper", {})
            for rel in BUNDLE_ROOT:
                h.pop("/" + rel, None)
            row[2] = json.dumps(st, indent=1) + "\n"
        elif any(a in args for a in ("--helper", "--undo")):
            lines = [ln for ln in out.splitlines() if "/nfua_common/" not in ln]
            row[2] = ("\n".join(lines) + "\n") if out.endswith("\n") else "\n".join(lines)
    snap2 = cleaned["snapshots"][1]
    for rel in BUNDLE_ROOT:
        t.ok(snap2["root"].get(rel, "").endswith(" 644"),
             "dev --helper installs %s (0644)" % rel, snap2["root"].get(rel))
        snap2["root"].pop(rel, None)
    rec = ".local/share/nfua-install/install-root.json"
    t.ok(snap2["home"].get(rec, "").endswith(" 664"), "install-root.json recorded (0664)")
    return cleaned


def user_install_unchanged():
    with open(REF) as f:
        ref = json.load(f)
    if ui.base_available(ROOT, BASE):
        t.eq(collect("base"), ref, "the stored reference is what %s does (run again from git)" % BASE)
    now = _strip_bundle(collect("tree"))
    rec = ".local/share/nfua-install/install-root.json"
    if rec in ref["snapshots"][1]["home"] and rec in now["snapshots"][1]["home"]:
        now["snapshots"][1]["home"][rec] = ref["snapshots"][1]["home"][rec]
    ui.compare(t, ref, now, BASE, changed=CHANGED_ROOT)
    t.eq(sorted(p for p in CHANGED_ROOT if p in now["snapshots"][1]["root"]), sorted(CHANGED_ROOT),
         "the changed helper files are among the files --helper copies (snapshot 2)")


try:
    run = staged_package()
    run.cleanup()
    t.section(packaged_places)
    t.section(packaged_refusal)
    t.section(user_install_unchanged)
finally:
    real = os.path.realpath(scratch)
    if os.path.basename(real).startswith("nfua-install-stage-"):
        shutil.rmtree(real, ignore_errors=True)
sys.exit(t.finish())
