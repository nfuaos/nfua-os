#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 2, contract K1 / K2 of nfua_common 0.2.42; plan 3.3 root
helpers):

- `install.py --system --destdir DIR` into a fresh folder with a fresh HOME and a clean environment
  (nfua_common.testing.stage, exactly as the ISO pipeline runs it): exit 0, nothing in HOME, the
  real /usr, /etc and home install folders unchanged, the layout lint; the file list (only the
  package's own files, no repo-only part: the user install's root files, the root rename / retire
  steps, the icon tool), the wrapper, the menu entry, the icons (the user install's pictures byte
  for byte); the root helper in /usr/libexec/nfua (service/devservice.py byte for byte, mode 755: #!/usr/bin/python3 -I;
  the bus runs it with python3 -I -B), its bus activation (Exec = the packaged helper), bus policy in
  /usr/share/dbus-1/system.d and polkit actions (the repo's XML, only the comment differs); no
  /usr/local path, nothing under /etc, nothing enabled; packaging/package.toml (K2) with nothing
  essential in Depends / Recommends and its maintainer parts; the staged copy answers --status from
  its own folder; --system without --destdir is a usage error;
- the helper run as the package's copy writes udev rules that run the package's copy (own_path), the
  user install's copy keeps /usr/local; the window's and the recovery note's helper paths follow the
  layout (nfua_common.paths.helper_path); the maintainer parts: prerm enables every disabled device
  only on remove, postrm purges the state;
- the user install is unchanged: install / --status / a second install / --undo, then --helper
  (dry run and into a fake root), --status, --undo in a throwaway HOME print and leave exactly what
  BASE (the last commit before the package mode) did; BASE's reference is stored in tests/data (the
  harness runs an export without git history); where git has BASE it is run again and must equal
  the stored file; a trap sudo is first in PATH and never called; on a computer WITH the package's
  helper `install.py --helper` refuses (exit 2) and writes nothing (dpkg owns it).
Never the real root, never sudo: fake roots only (NFUA_DEVMGR_INSTALL_ROOT).

`python3 tests/system_stage_test.py --write-reference` writes the reference from git (by hand,
offscreen, never on a screen). Prints PASS / FAIL lines and "N passed, M failed"."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import wire  # noqa: E402,F401  (the library)
sys.path.insert(0, os.path.join(ROOT, "service"))
import devservice as ds  # noqa: E402
sys.path.insert(0, HERE)
import userinstall  # noqa: E402
from nfua_common import packaging  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

PKG = "nfua-devmgr"
APP_DIR = "/usr/lib/nfua/" + PKG
BASE = "689f83a"                 # the last commit before the package mode
REF = os.path.join(HERE, "data", "user-install-%s.json" % BASE)
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)
X = "/usr/libexec/nfua/nfua-devmgr-helper"
SVC = "/usr/share/dbus-1/system-services/io.github.nfuaos.DevMgr1.service"
CONF = "/usr/share/dbus-1/system.d/io.github.nfuaos.DevMgr1.conf"
POLICY = "/usr/share/polkit-1/actions/io.github.nfuaos.devmgr.policy"
ROOT_PARTS = [X, SVC, CONF, POLICY]
MUST = ["/usr/bin/" + PKG, "/usr/share/applications/%s.desktop" % PKG, APP_DIR + "/assets/slots.json",
        APP_DIR + "/service/devservice.py"] + ROOT_PARTS + [APP_DIR + "/%s.py" % n for n in (
            "run", "wire", "app", "appicon", "icons", "look", "props", "hw", "devctl", "disable", "drivers", "drvjob",
            "drvui")]
ALLOWED = (APP_DIR + "/", "/usr/bin/" + PKG, "/usr/share/applications/%s.desktop" % PKG, "/usr/share/icons/hicolor/") \
    + tuple(ROOT_PARTS)
NOT_SHIPPED = tuple(APP_DIR + "/" + n for n in (
    "packaging/", ".git", "tests/", "shots/", "system/", "tools/", "README.md", "DESIGN-disable.md", "install.py",
    "rootrename.py", "retirenames.py", "LICENSE", ".gitignore"))
DESKTOP = {"Exec": PKG, "Icon": PKG, "Name": "Device Manager", "Categories": "System;Settings;HardwareSettings;",
           "StartupWMClass": PKG, "StartupNotify": "false", "Terminal": "false"}
DEPENDS = {"python3", "python3-nfua-common", "python3-pyqt6", "python3-gi", "gir1.2-glib-2.0", "polkitd", "udev",
           "kmod"}
# the user install's runs after RUNS: the root part into a fake root (never sudo)
EXTRA = (["--helper", "--dry-run"], ["--helper"], ["--status"], ["--undo", "--dry-run"], ["--undo"], ["--status"])
# essential packages (always installed; lintian: depends-on-essential-package-without-using-version)
ESSENTIAL = {"base-files", "base-passwd", "bash", "bsdutils", "coreutils", "dash", "debianutils", "diffutils",
             "dpkg", "findutils", "grep", "gzip", "hostname", "init-system-helpers", "libc-bin", "login",
             "ncurses-bin", "perl-base", "sed", "sysvinit-utils", "tar", "util-linux"}


def desktop_keys(path, section="[Desktop Entry]"):
    keys, sect = {}, None
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("["):
                sect = line
            elif sect == section and "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                keys[k] = v
    return keys


def fresh_env(top):
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": os.path.join(top, "home"),
           "XDG_RUNTIME_DIR": os.path.join(top, "run"), "NFUA_COMMON": os.environ.get("NFUA_COMMON", ""),
           "QT_QPA_PLATFORM": "offscreen", "DBUS_SESSION_BUS_ADDRESS": "unix:path=" + os.path.join(top, "no-bus"),
           "DBUS_SYSTEM_BUS_ADDRESS": "unix:path=" + os.path.join(top, "no-bus")}
    for d in (env["HOME"], env["XDG_RUNTIME_DIR"]):
        os.makedirs(d, mode=0o700, exist_ok=True)
    return env


def scratch_base():
    cache = os.environ.get("XDG_CACHE_HOME")
    return cache if cache and os.path.isdir(cache) else None


def names(rel):
    return [x.split("|")[0].split("(")[0].split("[")[0].strip() for x in rel]


def staged_checks(t, user_icons):
    run = stage.run(os.path.join(ROOT, "install.py"))
    try:
        stage.check(t, run, arch="all", must=MUST)
        staged = set(run.staged)
        t.eq(sorted(p for p in staged if not p.startswith(ALLOWED)), [],
             "every staged file is the package's own (code folder, command, menu entry, icons, root helper parts)")
        t.eq(sorted(p for p in staged if p.startswith(NOT_SHIPPED)), [], "no repo-only part is shipped")
        t.eq(sorted(p for p in staged if p.startswith("/etc/")), [],
             "nothing under /etc (no /etc/dbus-1, no udev rule: the helper writes its rules file at the first disable)")
        t.eq([p for p in staged if ".wants/" in p or "/systemd/" in p], [], "no unit, nothing enabled")
        root_checks(t, run)
        p = run.dest + "/usr/share/applications/%s.desktop" % PKG
        got = desktop_keys(p) if os.path.isfile(p) else {}
        t.eq({k: got.get(k) for k in DESKTOP}, DESKTOP, "the menu entry runs the packaged command")
        w = run.dest + "/usr/bin/" + PKG
        text = open(w, encoding="utf-8").read() if os.path.isfile(w) else ""
        t.eq(text, '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % APP_DIR, "the wrapper runs the packaged run.py")
        t.ok(os.access(w, os.X_OK), "the wrapper is executable")
        import hashlib
        pkg = {}
        for s in SIZES:
            f = run.dest + "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (s, s, PKG)
            pkg[s] = ("644 " + hashlib.sha256(open(f, "rb").read()).hexdigest()[:16]) if os.path.isfile(f) else None
        t.eq(pkg, user_icons, "every hicolor size is the user install's picture byte for byte (drawn by the same code)")
        execs = sorted(p for p in staged if os.access(run.dest + p, os.X_OK))
        no_bang = [p for p in execs if open(run.dest + p, "rb").read(2) != b"#!"]
        t.eq(no_bang, [], "every executable staged file starts with #! (lintian)")
        rep = packaging.check_repo(ROOT)
        t.eq(rep["problems"], [], "packaging/package.toml passes the K2 check")
        data = rep["data"] or {}
        t.eq((data.get("name"), data.get("architecture")), (PKG, "all"), "package name and architecture")
        t.ok(DEPENDS <= set(names(data.get("depends", []))), "Depends: %s" % ", ".join(sorted(DEPENDS)),
             data.get("depends"))
        ess = sorted(set(names(data.get("depends", []) + data.get("recommends", []))) & ESSENTIAL)
        t.eq(ess, [], "no essential package in Depends / Recommends")
        t.eq(data.get("hotkey", []), [], "no hotkey row (the user installer writes none)")
        with tempfile.TemporaryDirectory(prefix="nfua-stage-run-", dir=scratch_base()) as top:
            env = fresh_env(top)
            r = subprocess.run(["/usr/bin/python3", "-B", run.dest + APP_DIR + "/run.py", "--status"], env=env, cwd=top,
                               capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
            try:
                js = json.loads(r.stdout)
            except ValueError:
                js = None
            t.ok(r.returncode == 0 and isinstance(js, dict) and js.get("running") is False,
                 "the staged copy answers --status (JSON) from its own folder", (r.stderr or r.stdout)[-300:])
            left = [os.path.join(d, n) for d, _x, ns in os.walk(env["HOME"]) for n in ns]
            t.eq(left, [], "--status of the staged copy writes nothing into HOME")
        with tempfile.TemporaryDirectory(prefix="nfua-stage-usage-", dir=scratch_base()) as top:
            env = fresh_env(top)
            r = subprocess.run(["/usr/bin/python3", "-I", "-B", os.path.join(ROOT, "install.py"), "--system"], env=env,
                               cwd=top, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
            t.eq(r.returncode, 2, "--system without --destdir: usage error (exit 2)", r.stderr[-200:])
            left = [os.path.join(d, n) for d, _x, ns in os.walk(env["HOME"]) for n in ns]
            t.eq(left, [], "--system without --destdir writes nothing into HOME")
    finally:
        run.cleanup()


def no_comments(path):
    import xml.etree.ElementTree as ET
    return ET.tostring(ET.parse(path).getroot())          # the parser drops comments


def root_checks(t, run):
    """The root helper parts (plan 3.3)."""
    d = run.dest
    with open(os.path.join(ROOT, "service", "devservice.py"), "rb") as f:
        repo = f.read()
    t.ok(open(d + X, "rb").read() == repo, "the helper is service/devservice.py byte for byte")
    mode = os.stat(d + X).st_mode & 0o777
    t.eq(mode, 0o755, "the helper is mode 755 (starts with #! line, lintian clean)")
    t.ok(repo.startswith(b"#!/usr/bin/python3 -I\n"), "... and indeed the helper starts with #!/usr/bin/python3 -I")
    t.eq(desktop_keys(d + SVC, "[D-BUS Service]"), {"Name": ds.BUS_NAME, "Exec": "/usr/bin/python3 -I -B " + X, "User": "root"},
         "bus activation runs the packaged helper as root with python3 -I -B")
    with open(os.path.join(ROOT, "system", ds.BUS_NAME + ".service")) as f:
        t.eq(open(d + SVC).read(), f.read().replace(ds.LOCAL_HELPER, X),
             "bus activation = the user install's file with the packaged helper path")
    for staged_p, src in ((CONF, "system/%s.conf" % ds.BUS_NAME), (POLICY, "system/io.github.nfuaos.devmgr.policy")):
        t.eq(no_comments(d + staged_p), no_comments(os.path.join(ROOT, src)),
             "%s = the repo's %s (only the comment differs)" % (os.path.basename(staged_p), src))
        t.ok("install.py" not in open(d + staged_p).read(), "%s names no user installer" % os.path.basename(staged_p))
    wiring = "".join(open(d + p, encoding="utf-8").read() for p in ROOT_PARTS[1:] + ["/usr/bin/" + PKG,
                                                                                  "/usr/share/applications/%s.desktop" % PKG])
    t.ok("/usr/local" not in wiring, "no staged wiring file (bus, policy, polkit, wrapper, entry) names /usr/local")


def helper_path_checks(t):
    """The helper writes rules that run the copy that wrote them; the client and the recovery note follow the
    layout. Fails without own_path / helper_path (both were fixed /usr/local paths)."""
    with open(os.path.join(ROOT, "service", "devservice.py")) as f:
        src = f.read()
    for where, want in ((X, X), (ds.LOCAL_HELPER, ds.LOCAL_HELPER)):
        g = {"__file__": where, "__name__": "devmgr_helper_at_" + os.path.basename(os.path.dirname(where))}
        exec(compile(src, where, "exec"), g)          # the helper's module text as it runs from WHERE (no gi import)
        t.eq(g["HELPER"], want, "the helper run from %s names %s" % (where, want))
        entry = {"/devices/pci0000:00/0000:00:1f.3": {"bus": "pci", "kernel": "0000:00:1f.3", "name": "Stand-in card",
                                                      "method": "pci", "ids": {"vendor": "0x8086"}, "when": "now"}}
        rules = g["rule_lines"](entry)
        t.ok('RUN+="/usr/bin/python3 -I %s --boot-apply %%p"' % want in rules,
             "its udev rule runs %s" % want, rules[-300:])
    t.eq(ds.HELPER, ds.LOCAL_HELPER, "the repo's helper file (the user install's source) still names /usr/local")
    import devctl
    import drivers
    old = os.environ.get("NFUA_HELPER_LAYOUT")
    try:
        os.environ["NFUA_HELPER_LAYOUT"] = "distro"
        t.eq(devctl.helper_copy(), X, "the window looks for the package's helper on an installed system")
        t.eq(drivers.restore_helper(), "/usr/libexec/nfua/nfua-restore-helper",
             "the recovery note names restore's packaged helper on an installed system")
        t.ok("sudo /usr/libexec/nfua/nfua-restore-helper --restore rp-9" in drivers.recovery_note(
            {"family": "nvidia", "install": [], "remove": []}, restore_id="rp-9"), "... in the note itself")
        os.environ["NFUA_HELPER_LAYOUT"] = "local"
        t.eq(devctl.helper_copy(), ds.LOCAL_HELPER, "this PC's layout: the user install's /usr/local helper")
        t.ok("sudo /usr/local/libexec/nfua-restore/nfua-restore-helper --restore rp-9" in drivers.recovery_note(
            {"family": "nvidia", "install": [], "remove": []}, restore_id="rp-9"), "this PC's note is unchanged")
    finally:
        if old is None:
            os.environ.pop("NFUA_HELPER_LAYOUT", None)
        else:
            os.environ["NFUA_HELPER_LAYOUT"] = old


def maintainer_checks(t):
    """packaging/prerm and postrm in a fake root: the absolute paths moved under it, python3 a stand-in."""
    import shutil
    pk = os.path.join(ROOT, "packaging")
    for n in ("postinst", "prerm", "postrm"):
        r = subprocess.run(["sh", "-n", os.path.join(pk, n)], capture_output=True, text=True)
        t.ok(r.returncode == 0 and not open(os.path.join(pk, n)).read().startswith("#!"),
             "packaging/%s is a POSIX sh fragment without #!" % n, r.stderr)
    with tempfile.TemporaryDirectory(prefix="nfua-devmgr-maint-", dir=scratch_base()) as top:
        fr = os.path.join(top, "root")
        bin_ = os.path.join(top, "bin")
        os.makedirs(bin_)
        with open(os.path.join(bin_, "python3"), "w") as f:
            f.write('#!/bin/sh\necho "$*" >> "%s/calls"\n' % top)
        os.chmod(os.path.join(bin_, "python3"), 0o755)

        def script(n):
            text = open(os.path.join(pk, n)).read()
            for p in ("/var/lib/nfua-devmgr", "/usr/libexec/nfua/", "/etc/udev/rules.d/"):
                text = text.replace(p, fr + p)
            sp = os.path.join(top, n)
            with open(sp, "w") as f:
                f.write("#!/bin/sh\nset -e\n" + text)       # as the pipeline wraps it
            return sp

        def calls():
            try:
                with open(os.path.join(top, "calls")) as f:
                    return f.read().splitlines()
            except OSError:
                return []

        def reset(state):
            shutil.rmtree(fr, ignore_errors=True)
            os.makedirs(fr + "/var/lib/nfua-devmgr")
            os.makedirs(fr + "/usr/libexec/nfua")
            os.makedirs(fr + "/etc/udev/rules.d")
            open(fr + X, "w").close()
            with open(fr + "/var/lib/nfua-devmgr/disabled.json", "w") as f:
                f.write(state)
            with open(fr + "/etc/udev/rules.d/61-nfua-devmgr-disabled.rules", "w") as f:
                f.write("# rules\n")
            if os.path.exists(os.path.join(top, "calls")):
                os.unlink(os.path.join(top, "calls"))
        env = {"PATH": bin_ + ":/usr/bin:/bin", "LANG": "C"}
        state = '{"disabled": {"/devices/x": {}}}\n'
        for arg, want in (("remove", ["-I %s --enable-all" % (fr + X)]), ("upgrade", []), ("deconfigure", [])):
            reset(state)
            r = subprocess.run(["sh", script("prerm"), arg], env=env, capture_output=True, text=True)
            t.eq((r.returncode, calls()), (0, want), "prerm %s: %s" % (arg, "every disabled device enabled" if want else "nothing"))
        reset("")
        r = subprocess.run(["sh", script("prerm"), "remove"], env=env, capture_output=True, text=True)
        t.eq((r.returncode, calls()), (0, []), "prerm remove with nothing disabled: the helper is not run")
        reset(state)
        r = subprocess.run(["sh", script("postrm"), "remove"], env=env, capture_output=True, text=True)
        t.ok(r.returncode == 0 and os.path.exists(fr + "/var/lib/nfua-devmgr/disabled.json"), "postrm remove keeps the state")
        r = subprocess.run(["sh", script("postrm"), "purge"], env=env, capture_output=True, text=True)
        t.ok(r.returncode == 0 and not os.path.exists(fr + "/var/lib/nfua-devmgr")
             and not os.path.exists(fr + "/etc/udev/rules.d/61-nfua-devmgr-disabled.rules"),
             "postrm purge removes the state folder and the rules file", r.stderr)
        t.ok(os.path.isdir(fr + "/etc/udev/rules.d") and os.path.exists(fr + X), "... and nothing else")


def refusal_checks(t):
    """install.py --helper on a computer with the package's helper: refused, nothing written; without it
    (this PC) the dry run plans today's /usr/local copies."""
    with tempfile.TemporaryDirectory(prefix="nfua-devmgr-pkgroot-", dir=scratch_base()) as top:
        home, fake = os.path.join(top, "home"), os.path.join(top, "root")
        os.makedirs(home)
        os.makedirs(fake)
        env = {"PATH": "/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8", "XDG_CONFIG_HOME": home + "/.config",
               "XDG_DATA_HOME": home + "/.local/share", "NFUA_COMMON": os.environ.get("NFUA_COMMON", ""),
               "NFUA_COMMON_INSTALL_FENCE": home, "NFUA_DEVMGR_INSTALL_ROOT": fake, "QT_QPA_PLATFORM": "offscreen"}
        r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "install.py"), "--helper", "--dry-run"], env=env,
                           capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        t.ok(r.returncode == 0 and "would write %s" % ds.LOCAL_HELPER in r.stdout,
             "without the package: --helper --dry-run plans the /usr/local helper", r.stdout + r.stderr)
        os.makedirs(fake + os.path.dirname(X))
        with open(fake + X, "w") as f:
            f.write("# packaged\n")

        def tree(d):
            return sorted(os.path.relpath(os.path.join(a, n), d) for a, _ds, ns in os.walk(d) for n in ns)
        before = (tree(fake), tree(home))
        for args in (["--helper"], ["--helper", "--dry-run"]):
            r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "install.py")] + args, env=env,
                               capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
            t.ok(r.returncode == 2 and "already has its root helper" in r.stderr,
                 "with the package's helper: install.py %s refuses (exit 2)" % " ".join(args),
                 (r.returncode, r.stdout[-300:], r.stderr[-300:]))
        t.eq((tree(fake), tree(home)), before, "the refusal wrote nothing (fake root, HOME)")


def user_install_checks(t):
    import hashlib
    import install as inst
    with open(REF) as f:
        ref = json.load(f)
    with tempfile.TemporaryDirectory(prefix="nfua-userinstall-", dir=scratch_base()) as s:
        trap = trap_sudo(s)
        if userinstall.base_available(ROOT, BASE):
            t.eq(collect(BASE, s, trap), ref, "the stored reference is what %s does (run again from git)" % BASE)
        else:
            print("INFO no git history here (the harness's export): the stored reference of %s is used" % BASE)
        now = collect(None, s, trap)
        t.eq(open(os.path.join(s, "sudo-calls")).read() if os.path.exists(os.path.join(s, "sudo-calls")) else "", "",
             "the user install never called sudo (fake root, trap sudo first in PATH)")
    common_dests = [d for d, _s, _m in inst.COMMON_FILES]
    common_rels = {d.lstrip("/"): "644 " + hashlib.sha256(inst._source_bytes(s)).hexdigest()[:16]
                   for d, s, _m in inst.COMMON_FILES}
    svc_rel = "usr/share/dbus-1/system-services/%s.service" % ds.BUS_NAME
    svc_hash = "644 " + hashlib.sha256(open(os.path.join(ROOT, "system", "%s.service" % ds.BUS_NAME), "rb").read()).hexdigest()[:16]
    ir_rel = ".local/share/nfua/devmgr/install-root.json"
    for idx, (snap_now, snap_ref) in enumerate(zip(now["files"], ref["files"])):
        rt = snap_now.get("root", {})
        if rt:
            t.eq(rt.get(svc_rel), svc_hash, "user install snapshot %d: DevMgr1.service includes -B" % idx)
            rt[svc_rel] = snap_ref["root"][svc_rel]
            for rel, want in common_rels.items():
                t.eq(rt.pop(rel, None), want, "user install snapshot %d: bundled %s" % (idx, rel))
        hm = snap_now.get("home", {})
        if ir_rel in hm and ir_rel in snap_ref.get("home", {}):
            t.ok(hm[ir_rel].startswith("664 "), "user install snapshot %d: install-root.json mode 664" % idx)
            hm[ir_rel] = snap_ref["home"][ir_rel]
    for row in now["rows"]:
        args = row[0]
        if args == ["--status"]:
            js = json.loads(row[2])
            want_state = "current" if js.get("helper_installed_by") else "missing"
            for d in common_dests:
                t.eq(js["helper"].pop(d, None), want_state, "--status tracks bundled %s (%s)" % (d, want_state))
            row[2] = json.dumps(js, indent=1) + "\n"
        elif args == ["--helper", "--dry-run"]:
            mig = "  would run: /usr/bin/python3 -I -B %s --migrate\n" % ds.LOCAL_HELPER
            t.ok(mig in row[2], "--helper --dry-run runs helper --migrate with -I -B")
            row[2] = row[2].replace(" -I -B %s --migrate" % ds.LOCAL_HELPER, " -I %s --migrate" % ds.LOCAL_HELPER, 1)
            for d in common_dests:
                line = "  would write %s (644)\n" % d
                t.ok(line in row[2], "--helper --dry-run plans %s" % d)
                row[2] = row[2].replace(line, "", 1)
        elif args == ["--helper"]:
            for d in common_dests:
                line = "  %s (644)\n" % d
                t.ok(line in row[2], "--helper writes %s" % d)
                row[2] = row[2].replace(line, "", 1)
        elif args == ["--undo", "--dry-run"]:
            for d in common_dests:
                line = "  would run: rm -f -- <root>%s\n" % d
                t.ok(line in row[2], "--undo --dry-run plans removal of %s" % d)
                row[2] = row[2].replace(line, "", 1)
        elif args == ["--undo"] and "System part (sudo)" in row[2]:
            for d in common_dests:
                line = "  rm -f -- <root>%s\n" % d
                t.ok(line in row[2], "--undo removes %s" % d)
                row[2] = row[2].replace(line, "", 1)
            for sub in (inst.HELPER_DIR + "/nfua_common/data", inst.HELPER_DIR + "/nfua_common"):
                line = "  rmdir -- <root>%s\n" % sub
                t.ok(line in row[2], "--undo removes empty %s" % sub)
                row[2] = row[2].replace(line, "", 1)
    userinstall.compare(t, ref, now, BASE)
    home = now["files"][1]["home"]          # after the first install
    return {s: home.get(".local/share/icons/hicolor/%dx%d/apps/%s.png" % (s, s, PKG)) for s in SIZES}


def trap_sudo(s):
    """A sudo that only records its arguments (in S/sudo-calls) and fails; first in the user install's PATH."""
    d = os.path.join(s, "trap")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "sudo"), "w") as f:
        f.write('#!/bin/sh\necho "$*" >> "%s/sudo-calls"\nexit 1\n' % s)
    os.chmod(os.path.join(d, "sudo"), 0o755)
    return d


def collect(base, s, trap):
    """The user install with every root path in a fake root (NFUA_DEVMGR_INSTALL_ROOT: --status reads it too,
    so the reference never depends on this computer's real helper)."""
    out = userinstall.collect(ROOT, base, s, extra=EXTRA, roots=("root",),
                              env_extra={"NFUA_DEVMGR_INSTALL_ROOT": "<scratch>/root", "PATH": trap + ":/usr/bin:/bin"})
    # the helper --helper copies is that copy's service/devservice.py (its text may change between commits): named,
    # not hashed, when it is that file byte for byte
    import hashlib
    copy = os.path.join(s, "apps", PKG)
    with open(os.path.join(copy, "service", "devservice.py"), encoding="utf-8") as f:
        text = userinstall.norm(f.read(), copy, os.path.join(s, "uhome"))      # as userinstall.tree lists it
    mine = "755 " + hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    key = ds.LOCAL_HELPER.lstrip("/")
    for snap in out["files"]:
        if snap.get("root", {}).get(key) == mine:
            snap["root"][key] = "= service/devservice.py of the same commit"
    for row in out["rows"]:              # the old names the undo lists (its own constants) as words, not names
        row[2] = row[2].replace(ds.OLD_APP, "<old app>").replace(ds.OLD_PREFIX, "<old prefix>")
    return out


def main():
    if sys.argv[1:] == ["--write-reference"]:
        os.makedirs(os.path.dirname(REF), exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="nfua-userinstall-") as s:
            ref = collect(BASE, s, trap_sudo(s))
        with open(REF, "w") as f:
            json.dump(ref, f, indent=1, sort_keys=True)
            f.write("\n")
        print("wrote", REF)
        return 0
    t = Checks("system stage " + PKG)
    icons = user_install_checks(t)
    staged_checks(t, icons)
    helper_path_checks(t)
    maintainer_checks(t)
    refusal_checks(t)
    return t.finish()


if __name__ == "__main__":
    sys.exit(main())
