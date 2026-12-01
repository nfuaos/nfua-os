#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 2, contract K1; plan 3.3 root helpers):

- `install.py --system --destdir DIR` into a fresh folder with a fresh HOME (nfua_common.testing.stage): the layout
  lint; the two wrappers (the window, the sign-in importer with python3 -I); the three menu entries running the
  packaged command and every icon size (the carried PNGs byte for byte); the root helper in /usr/libexec/nfua (the
  repo's service/spservice.py byte for byte, executable, a #! line), bus-activated from it, its bus policy in
  /usr/share/dbus-1/system.d and the polkit actions (the repo's files); the sign-in importer's Xsession.d hook
  (NFUA session only: really sourced with the staged importer); nothing under /etc but that hook, no /usr/local
  path in any wiring file, no repo-only part, every executable file starts with #!;
- `install.py` refuses (exit 2, nothing written) on a computer where the package's helper is installed, --undo
  leaves that helper and its state folder alone, --user-only still installs the user part;
- the window's "helper current" check reads the package's copy first (sysbus.PACKAGED_COPY);
- the user install is unchanged without the package (this PC): the same output and files as BASE in a throwaway
  HOME + fake root (tests/userinstall_ref.py; BASE's result in tests/data, re-run from git where git has it).
Never the real root, never sudo: fake roots only (NFUA_SYSPROP_INSTALL_ROOT). Run by tests/all.sh (no screen);
`--record` writes the reference from BASE (needs the git history)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
import wire  # noqa: E402,F401  (the library)
import userinstall_ref as ui  # noqa: E402

APP = "nfua-sysprop"
BASE = "eafd209"            # the last commit before `install.py --system` (the user-install reference)
REF = os.path.join(HERE, "data", "user-install-%s.json" % BASE)
FAKE_VAR = "NFUA_SYSPROP_INSTALL_ROOT"
SCENARIO = (["--status"], ["--dry-run"], [], "SNAP", ["--status"], [], ["--undo", "--dry-run"], ["--undo"], "SNAP",
            ["--user-only"], "SNAP", ["--undo", "--user-only"], "SNAP", ["--bogus"])


def collect(kind):
    return ui.collect(ROOT, BASE, SCENARIO, FAKE_VAR, kind, APP)


if sys.argv[1:] == ["--record"]:
    ui.record(REF, collect("base"))
    print("recorded", REF)
    sys.exit(0)

from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

LIB = "/usr/lib/nfua/" + APP
HELPER = "/usr/libexec/nfua/nfua-sysprop-service"
BUS = "io.github.nfuaos.SysProp1"
HOOK = "/etc/X11/Xsession.d/45nfua-sysprop-signin"
ENTRIES = {APP: APP, APP + "-env": APP + " --env", APP + "-advanced": APP + " --tab advanced"}
t = Checks("system stage")
scratch = ui.scratch_dir("nfua-sysprop-stage-")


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
    must = ["/usr/bin/" + APP, "/usr/bin/" + APP + "-signin", LIB + "/run.py", LIB + "/signin.py",
            LIB + "/service/spservice.py", HELPER, HOOK, "/usr/share/dbus-1/system-services/%s.service" % BUS,
            "/usr/share/dbus-1/system.d/%s.conf" % BUS, "/usr/share/polkit-1/actions/io.github.nfuaos.sysprop.policy"]
    must += ["/usr/share/applications/%s.desktop" % e for e in ENTRIES]
    stage.check(t, run, arch="all", must=must)
    if run.rc != 0:
        return run
    d = run.dest

    def text(p, mode="r"):
        with open(d + p, mode) as f:
            return f.read()
    t.eq(text("/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB, "the window's wrapper")
    t.eq(text("/usr/bin/" + APP + "-signin"), '#!/bin/sh\nexec /usr/bin/python3 -I %s/signin.py "$@"\n' % LIB,
         "the sign-in importer's wrapper runs it isolated (as the user launcher does)")
    got = {e: keys(d + "/usr/share/applications/%s.desktop" % e).get("Exec") for e in ENTRIES}
    t.eq(got, ENTRIES, "the three menu entries run the packaged command")
    vis = [e for e in ENTRIES if keys(d + "/usr/share/applications/%s.desktop" % e).get("NoDisplay") != "true"]
    t.eq(vis, [APP], "one visible menu entry (the other two are found by Search)")
    t.ok("System;" in keys(d + "/usr/share/applications/%s.desktop" % APP).get("Categories", ""),
         "the visible entry has a main category (System)")
    import appicon
    bad = [z for z in (16, 22, 24, 32, 48, 64, 96, 128, 256)
           if text("/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb") != open(appicon.files()[z], "rb").read()]
    t.eq(bad, [], "every icon size is the carried PNG byte for byte")
    with open(os.path.join(ROOT, "service", "spservice.py"), "rb") as f:
        t.ok(text(HELPER, "rb") == f.read(), "the packaged helper is service/spservice.py byte for byte")
    t.ok(os.stat(d + HELPER).st_mode & 0o777 == 0o755, "the helper is executable (0755)")
    s = keys(d + "/usr/share/dbus-1/system-services/%s.service" % BUS, "[D-BUS Service]")
    t.eq(s, {"Name": BUS, "Exec": "/usr/bin/python3 -I -B " + HELPER, "User": "root"},
         "the helper is bus-activated from the packaged copy, as root, isolated")
    for p, src in (("/usr/share/dbus-1/system.d/%s.conf" % BUS, "system/%s.conf" % BUS),
                   ("/usr/share/polkit-1/actions/io.github.nfuaos.sysprop.policy", "system/io.github.nfuaos.sysprop.policy")):
        with open(os.path.join(ROOT, src), "rb") as f:
            t.ok(text(p, "rb") == f.read(), "%s = the repo's %s" % (p, src))
    staged = run.staged
    t.eq(sorted(p for p in staged if p.startswith("/etc/")), [HOOK], "under /etc only the sign-in importer's hook")
    every = "".join(text(p, "rb").decode("utf-8", "replace") for p in staged
                    if not p.startswith((LIB + "/", HELPER)) and not p.endswith(".png"))
    t.ok("/usr/local" not in every, "no staged wiring file (wrappers, entries, bus, polkit, hook) names /usr/local")
    repo_only = [p for p in staged if p.startswith(LIB + "/") and (
        p[len(LIB) + 1:].split("/")[0] in ("shots", "tests", "packaging", "system", "install.py", ".git", "DESIGN.md")
        or p.endswith((".md", ".service", ".conf", ".policy", ".pyc")))]
    t.eq(repo_only, [], "no repo-only part in the code folder (shots, tests, docs, installer, the user install's root files)")
    nobang = [p for p in staged if os.stat(d + p).st_mode & 0o111 and text(p, "rb")[:2] != b"#!"]
    t.eq(nobang, [], "every executable staged file starts with #! (lintian)")
    t.eq([p for p in staged if text(p, "rb")[:4] == b"\x7fELF"], [], "no compiled file (architecture all)")
    hook(d)
    return run


def hook(d):
    """The Xsession.d hook, sourced by /bin/sh as /etc/X11/Xsession does, with the staged importer in place of
    /usr/bin and /usr/lib/nfua: it sets the user's environment.d variables in the NFUA session only."""
    w = os.path.join(scratch, "hook")
    os.makedirs(w)
    wrapper = os.path.join(w, "nfua-sysprop-signin")
    with open(d + "/usr/bin/" + APP + "-signin") as f:
        open(wrapper, "w").write(f.read().replace(LIB, d + LIB))
    os.chmod(wrapper, 0o755)
    with open(d + HOOK) as f:
        hook_text = f.read()
    t.ok('[ "${DESKTOP_SESSION:-}" = nfua ]' in hook_text and "|| true" in hook_text,
         "the hook runs in the NFUA session only and never fails the sign-in", hook_text)
    hook_copy = os.path.join(w, "hook")
    open(hook_copy, "w").write(hook_text.replace("/usr/bin/nfua-sysprop-signin", wrapper))
    home = os.path.join(w, "home")
    os.makedirs(os.path.join(home, ".config", "environment.d"))
    with open(os.path.join(home, ".config", "environment.d", "99-nfua-sysprop.conf"), "w") as f:
        f.write("NFUA_STAGE_TEST_VAR=from-environment-d\n")
    for sess, want in (("nfua", "from-environment-d"), ("xfce", "")):
        env = {"PATH": "/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8", "DESKTOP_SESSION": sess,
               "XDG_CONFIG_HOME": os.path.join(home, ".config"), "XDG_STATE_HOME": os.path.join(home, ".local", "state"),
               "NFUA_COMMON": os.environ.get("NFUA_COMMON", "")}
        r = subprocess.run(["/bin/sh", "-c", '. "$1"; echo "rc=$? var=${NFUA_STAGE_TEST_VAR:-}"', "sh", hook_copy],
                           env=env, capture_output=True, text=True, timeout=60)
        t.eq(r.stdout.strip(), "rc=0 var=%s" % want, "the hook sourced in session %s: %s" % (
            sess, "the user's variable is set" if want else "nothing imported (plain Xfce untouched)"), r.stderr[-300:])


def tree(top):
    return sorted(os.path.relpath(os.path.join(a, n), top) for a, _ds, ns in os.walk(top) for n in ns)


def packaged_refusal():
    """A fake root WITH the package's helper: install.py refuses and writes nothing; --undo leaves it alone."""
    fake, home = os.path.join(scratch, "pkgroot"), os.path.join(scratch, "pkghome")
    os.makedirs(fake + "/usr/libexec/nfua")
    os.makedirs(fake + "/var/lib/nfua-sysprop")
    os.makedirs(home)
    with open(fake + HELPER, "w") as f:
        f.write("# packaged\n")
    with open(fake + "/var/lib/nfua-sysprop/changes.log", "w") as f:
        f.write("kept\n")
    env = {"PATH": "/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8", "NFUA_COMMON": os.environ.get("NFUA_COMMON", ""),
           "XDG_CONFIG_HOME": home + "/.config", "XDG_DATA_HOME": home + "/.local/share",
           "XDG_STATE_HOME": home + "/.local/state", "XDG_CACHE_HOME": home + "/.cache", FAKE_VAR: fake,
           "NFUA_HARNESS": "1", "QT_QPA_PLATFORM": "offscreen"}

    def ins(*args):
        return subprocess.run([sys.executable, "-B", os.path.join(ROOT, "install.py")] + list(args), env=env,
                              capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
    before = tree(fake)
    for args in ([], ["--dry-run"]):
        p = ins(*args)
        t.ok(p.returncode == 2 and "already has its root helper" in p.stderr,
             "with the package's helper: install.py %s refuses (exit 2)" % " ".join(args), (p.returncode, p.stdout, p.stderr))
    t.eq(tree(fake), before, "the refusal wrote nothing into the root")
    t.eq(tree(home), [], "the refusal wrote nothing into HOME")
    p = ins("--user-only")
    t.ok(p.returncode == 0 and os.path.exists(home + "/.local/bin/" + APP), "--user-only still installs your part",
         (p.returncode, p.stdout[-300:], p.stderr[-300:]))
    p = ins("--undo")
    t.ok(p.returncode == 0 and "left alone" in p.stdout, "--undo with the package's helper: says it leaves it alone",
         (p.returncode, p.stdout[-400:], p.stderr[-300:]))
    t.eq(tree(fake), before, "--undo removed nothing of the package (helper, /var/lib/nfua-sysprop)")
    t.ok(not os.path.exists(home + "/.local/bin/" + APP), "--undo removed your part")


def outdated_check():
    """sysbus.service_outdated() compares the package's copy when there is one (else None: not installed)."""
    import sysbus
    w = os.path.join(scratch, "outdated")
    os.makedirs(w)
    pkg = os.path.join(w, "nfua-sysprop-service")
    shutil.copy(os.path.join(ROOT, "service", "spservice.py"), pkg)
    saved = {k: getattr(sysbus, k, None) for k in ("PACKAGED_COPY", "SERVICE_COPY", "OLD_SERVICE_COPY")}
    try:
        sysbus.PACKAGED_COPY = pkg
        sysbus.SERVICE_COPY = os.path.join(w, "no-local-copy")
        sysbus.OLD_SERVICE_COPY = os.path.join(w, "no-old-copy")
        t.eq(sysbus.service_outdated(), False, "the window sees the package's helper as current")
        with open(pkg, "a") as f:
            f.write("# changed\n")
        t.eq(sysbus.service_outdated(), True, "a package copy that differs is older")
    finally:
        for k, v in saved.items():
            setattr(sysbus, k, v)


def user_install_unchanged():
    import hashlib
    from nfua_common import automation
    with open(REF) as f:
        ref = json.load(f)
    if ui.base_available(ROOT, BASE):
        t.eq(collect("base"), ref, "the stored reference is what %s does (run again from git)" % BASE)
    now = collect("tree")
    import re
    auto_dest = "/usr/local/libexec/nfua-sysprop/automation.txt"
    auto_rel = auto_dest.lstrip("/")
    auto_bytes = open(automation.DATA_FILE, "rb").read()
    auto_hash = hashlib.sha256(auto_bytes).hexdigest()[:16]
    for r in now.get("rows", []):
        if r[0] == ["--dry-run"]:
            r[2] = r[2].replace("  would write %s (%d bytes, mode 644, root)\n" % (auto_dest, len(auto_bytes)), "")
        elif r[0] == ["--undo", "--dry-run"]:
            r[2] = r[2].replace("  would run: rm -f -- <root>%s\n" % auto_dest, "")
        elif r[0] == ["--status"]:
            d = json.loads(r[2])
            t.ok(auto_dest in d.get("system", {}), "--status tracks automation.txt")
            d["system"].pop(auto_dest, None)
            r[2] = json.dumps(d, indent=1) + "\n"
    t.eq(now["snapshots"][0]["root"].pop(auto_rel, None), "%s 644" % auto_hash,
         "installed fake root has automation.txt (0644) matching library data")
    ir_key = ".local/share/nfua/sysprop/install-root.json"
    t.ok(ir_key in now["snapshots"][0]["home"], "install-root.json present in fake HOME")
    ref["snapshots"][0]["home"].pop(ir_key, None)
    now["snapshots"][0]["home"].pop(ir_key, None)
    for blob in (ref, now):
        for r in blob.get("rows", []):
            if r[0] == ["--dry-run"]:
                r[2] = re.sub(
                    r"(nfua-sysprop-service|io\.github\.nfuaos\.SysProp1\.service|io\.github\.nfuaos\.sysprop\.policy) \(\d+ bytes,",
                    r"\1 (<bytes> bytes,", r[2])
    ui.compare(t, ref, now, BASE,
               changed=("usr/local/libexec/nfua-sysprop/nfua-sysprop-service",
                        "usr/share/dbus-1/system-services/io.github.nfuaos.SysProp1.service",
                        "usr/share/polkit-1/actions/io.github.nfuaos.sysprop.policy"))


try:
    run = staged_package()
    run.cleanup()
    t.section(packaged_refusal)
    t.section(outdated_check)
    t.section(user_install_unchanged)
finally:
    real = os.path.realpath(scratch)
    if os.path.basename(real).startswith("nfua-sysprop-stage-"):
        shutil.rmtree(real, ignore_errors=True)
sys.exit(t.finish())
