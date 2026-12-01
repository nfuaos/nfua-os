#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 2, contract K1; plan 3.3 root helpers):

- `install.py --system --destdir DIR` into a fresh folder with a fresh HOME (nfua_common.testing.stage): the layout
  lint; the wrapper; the two menu entries and the sign-in result check (NFUA session autostart) running the
  packaged command; the icon sizes; the helper folder /usr/libexec/nfua/nfua-restore (the helper and its stdlib
  modules byte for byte, the apt hook script naming the packaged helper; the staged helper loads its own copy and
  refuses to run as a user); the five units in /usr/lib/systemd/system running the packaged helper, none enabled;
  the conffiles /etc/apt/apt.conf.d/80nfua-restore and /etc/grub.d/45_nfua-restore (run with a stand-in GRUB
  library: the entry appears for the packaged helper, not for this PC's /usr/local copy); bus activation, policy
  in /usr/share/dbus-1/system.d, polkit; nothing else under /etc (no settings file: protection stays off), no
  /usr/local anywhere outside the code, every executable file starts with #!;
- the boot step: the package's unit is enabled at the first scheduled restore (stand-in systemctl, fake root),
  never twice, never on this PC's layout (its own enabled unit in /etc/systemd/system), and a failed enable
  schedules nothing; the packaged paths are kept on a restore; the helper folder follows where the code lives;
- `install.py --helper` / `--grub-entry` refuse (exit 2, nothing written) where the package's helper is installed,
  `--undo` leaves the package's system part and the points alone; `--system` runs before the root refusal (the
  package build may run as root in its own namespace);
- the user install is unchanged without the package (this PC): the same output and files as BASE in a throwaway
  HOME + fake root (tests/userinstall_ref.py; BASE's result in tests/data, re-run from git where git has it).
Never the real root, never sudo, systemctl or update-grub: fake roots and stand-ins only. Run by tests/all.sh (no
screen); `--record` writes the reference from BASE (needs the git history)."""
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

APP = "nfua-restore"
BASE = "b9f1fc9"            # the last commit before `install.py --system` (the user-install reference)
REF = os.path.join(HERE, "data", "user-install-%s.json" % BASE)
FAKE_VAR = "NFUA_RESTORE_INSTALL_ROOT"
SCENARIO = (["--status"], ["--dry-run"], [], "SNAP", ["--helper", "--dry-run"], ["--helper"], "SNAP",
            ["--grub-entry", "--dry-run"], ["--grub-entry"], "SNAP", ["--status"], ["--undo", "--dry-run"], ["--undo"],
            "SNAP", ["--helper"], ["--undo", "--purge"], "SNAP", ["--bogus"])

# the helper modules this wave changed (packaged helper folder, kept paths, the boot step's enable): the user
# install's --helper copies them as before, with the new content (this PC's helper is then "older" until --helper)
CHANGED_ROOT = ["usr/local/libexec/nfua-restore/nfua-restore-helper", "etc/apt/apt.conf.d/80nfua-restore"] + [
    "usr/local/libexec/nfua-restore/nfua_restore/%s.py" % m
    for m in ("boot", "config", "console", "engine", "excludes", "names", "packages")
]


def collect(kind):
    return ui.collect(ROOT, BASE, SCENARIO, FAKE_VAR, kind, APP)


if sys.argv[1:] == ["--record"]:
    ui.record(REF, collect("base"))
    print("recorded", REF)
    sys.exit(0)

import libpath  # noqa: E402,F401  (the library)
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
import fixture  # noqa: E402
from fixture import put  # noqa: E402

LIB = "/usr/lib/nfua/" + APP
X = "/usr/libexec/nfua/nfua-restore"
HELPER = X + "/nfua-restore-helper"
OLD = "/usr/local/libexec/nfua-restore"
BUS = "io.github.nfuaos.Restore1"
UNITS = ("nfua-restore-boot.service", "nfua-restore-scheduled.service", "nfua-restore-scheduled.timer",
         "nfua-restore-console.service", "nfua-restore-console.target")
MODULES = ("__init__", "names", "config", "excludes", "packages", "engine", "boot", "auto", "console")
ETC = ["/etc/apt/apt.conf.d/80nfua-restore", "/etc/grub.d/45_nfua-restore",
       "/etc/xdg/xdg-nfua/autostart/nfua-restore-result.desktop"]
t = Checks("system stage")
scratch = ui.scratch_dir("nfua-restore-stage-")
quiet = lambda *a: None  # noqa: E731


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
    must = ["/usr/bin/" + APP, LIB + "/run.py", LIB + "/nfua_restore/ui/app.py", HELPER, X + "/nfua-restore-apt-hook",
            "/usr/share/applications/%s.desktop" % APP, "/usr/share/applications/%s-create.desktop" % APP,
            "/usr/share/dbus-1/system-services/%s.service" % BUS, "/usr/share/dbus-1/system.d/%s.conf" % BUS,
            "/usr/share/polkit-1/actions/io.github.nfuaos.restore.policy"] + ETC
    must += [X + "/nfua_restore/%s.py" % m for m in MODULES] + ["/usr/lib/systemd/system/" + u for u in UNITS]
    stage.check(t, run, arch="all", must=must, autostart=["nfua-restore-result"])
    if run.rc != 0:
        return run
    d = run.dest

    def text(p, mode="r"):
        with open(d + p, mode) as f:
            return f.read()
    t.eq(text("/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB, "the wrapper")
    got = {e: keys(d + "/usr/share/applications/%s.desktop" % e).get("Exec") for e in (APP, APP + "-create")}
    t.eq(got, {APP: APP + " --wizard", APP + "-create": APP + " --create-dialog"}, "the menu entries run the packaged command")
    t.ok("System;" in keys(d + "/usr/share/applications/%s.desktop" % APP).get("Categories", ""),
         "the visible entry has a main category (System)")
    a = keys(d + ETC[2])
    t.eq((a.get("Exec"), a.get("OnlyShowIn")), (APP + " --after-sign-in", "XFCE;"),
         "the sign-in result check starts in the NFUA session", a)
    t.ok(text(HELPER, "rb") == repo("service/restore_helper.py", "rb"), "the helper is service/restore_helper.py byte for byte")
    bad = [m for m in MODULES if text(X + "/nfua_restore/%s.py" % m, "rb") != repo("nfua_restore/%s.py" % m, "rb")]
    t.eq(bad, [], "the helper's nfua_restore/ modules are the repo's byte for byte")
    t.eq(sorted(p for p in run.staged if p.startswith(X + "/")),
         sorted([HELPER, X + "/nfua-restore-apt-hook"] + [X + "/nfua_restore/%s.py" % m for m in MODULES]),
         "the helper folder holds only the helper, its stdlib modules and the apt hook (no window code)")
    hook = text(X + "/nfua-restore-apt-hook")
    t.eq(hook, repo("system/nfua-restore-apt-hook").replace(OLD, X), "the apt hook script runs the packaged helper")
    t.ok(os.stat(d + HELPER).st_mode & 0o777 == 0o755 and os.stat(d + X + "/nfua-restore-apt-hook").st_mode & 0o777 == 0o755,
         "the helper and the apt hook are executable")
    conf = text(ETC[0])
    t.ok(conf.count(X + "/nfua-restore-apt-hook") == 3
         and ("\"%s/nfua-restore-apt-hook || [ ! -x %s/nfua-restore-apt-hook ]\"" % (X, X)) in conf
         and OLD not in conf,
         "80nfua-restore: guard, Pre-Install-Pkgs (first token = hook) and its protocol version name the packaged hook", conf)
    postinst = repo("packaging/postinst")
    t.ok(not postinst.startswith("#!") and "chmod 0700" in postinst and "chown 0:0" in postinst,
         "packaging/postinst: valid fragment enforcing 0700 / 0:0 on snapshots")
    r_sh = subprocess.run(["sh", "-n", os.path.join(ROOT, "packaging", "postinst")], capture_output=True, text=True)
    t.eq(r_sh.returncode, 0, "packaging/postinst passes sh -n", r_sh.stderr)
    dpkg_root = os.path.join(scratch, "postinst-root")
    snap_d = os.path.join(dpkg_root, "var", "lib", "nfua-restore", "snapshots")
    os.makedirs(snap_d, mode=0o755, exist_ok=True)
    os.chmod(snap_d, 0o755)
    r_pi = subprocess.run(["sh", "-e", os.path.join(ROOT, "packaging", "postinst"), "configure"],
                          env={"PATH": "/usr/bin:/bin", "DPKG_ROOT": dpkg_root},
                          capture_output=True, text=True)
    t.eq(r_pi.returncode, 0, "packaging/postinst configure exits 0", r_pi.stderr)
    t.eq(os.stat(snap_d).st_mode & 0o777, 0o700, "packaging/postinst configure tightens snapshots/ to 0700")
    r = subprocess.run([sys.executable, "-I", d + HELPER, "--list"], capture_output=True, text=True, timeout=60, cwd="/",
                       stdin=subprocess.DEVNULL)
    t.ok(r.returncode == 2 and "runs as root" in r.stdout + r.stderr,
         "the staged helper loads its own copy and refuses to run as a user", (r.returncode, (r.stdout + r.stderr)[-300:]))
    for u in UNITS:
        u_text = text("/usr/lib/systemd/system/" + u)
        want = repo("system/" + u).replace(OLD, X)
        t.ok(OLD not in u_text and u_text.split("\n[", 1)[-1] == want.split("\n[", 1)[-1],
             "%s: the repo's unit with the packaged helper" % u, u_text[-300:])
    t.ok("ExecStart=/usr/bin/python3 -I -B %s --boot" % HELPER in text("/usr/lib/systemd/system/nfua-restore-boot.service"),
         "the boot step runs the packaged helper")
    staged = run.staged
    t.eq([p for p in staged if ".wants/" in p or ".requires/" in p], [], "no unit is enabled (no .wants link)")
    s = keys(d + "/usr/share/dbus-1/system-services/%s.service" % BUS, "[D-BUS Service]")
    t.eq(s, {"Name": BUS, "Exec": "/usr/bin/python3 -I -B " + HELPER, "User": "root"},
         "the helper is bus-activated from the packaged copy, as root, isolated")
    for p, src in (("/usr/share/dbus-1/system.d/%s.conf" % BUS, "system/%s.conf" % BUS),
                   ("/usr/share/polkit-1/actions/io.github.nfuaos.restore.policy", "system/io.github.nfuaos.restore.policy")):
        t.ok(text(p, "rb") == repo(src, "rb"), "%s = the repo's %s" % (p, src))
    t.eq(sorted(p for p in staged if p.startswith("/etc/")), sorted(ETC),
         "under /etc only the apt hook, the boot menu entry and the NFUA session autostart (no settings: protection off)")
    every = "".join(text(p, "rb").decode("utf-8", "replace") for p in staged
                    if not p.startswith((LIB + "/", X + "/")) and not p.endswith(".png"))
    every += text(X + "/nfua-restore-apt-hook")
    t.ok("/usr/local" not in every, "no staged wiring file (units, apt hook, entry, bus, polkit) names /usr/local")
    repo_only = [p for p in staged if p.startswith(LIB + "/") and (
        p[len(LIB) + 1:].split("/")[0] in ("shots", "tests", "packaging", "system", "service", "install.py", ".git")
        or p.endswith((".md", ".service", ".conf", ".policy", ".pyc", ".timer", ".target")))]
    t.eq(repo_only, [], "no repo-only part in the code folder (tests, docs, installer, the root files)")
    nobang = [p for p in staged if os.stat(d + p).st_mode & 0o111 and text(p, "rb")[:2] != b"#!"]
    t.eq(nobang, [], "every executable staged file starts with #! (lintian)")
    t.eq([p for p in staged if text(p, "rb")[:4] == b"\x7fELF"], [], "no compiled file (architecture all)")
    grub_entry(d)
    return run


def grub_entry(d):
    """The staged /etc/grub.d/45_nfua-restore with a stand-in GRUB library: an entry for the packaged helper only."""
    w = os.path.join(scratch, "grub")
    lib, stub, root = os.path.join(w, "lib"), os.path.join(w, "grub-probe"), os.path.join(w, "root")
    put(os.path.join(lib, "grub-mkconfig_lib"),
        'make_system_path_relative_to_its_root() { echo "/@$1" | sed "s#//#/#; s#/@/\\$#/@#"; }\n'
        'prepare_grub_to_access_device() { echo "insmod btrfs"; echo "search --no-floppy --fs-uuid --set=root 1111"; }\n')
    put(stub, "#!/bin/sh\necho /dev/vda2\n")
    os.chmod(stub, 0o755)
    put(root + "/boot/vmlinuz", "k")
    put(root + "/boot/initrd.img", "i")
    env = {"PATH": "/usr/bin:/bin", "pkgdatadir": lib, "grub_probe": stub, "GRUB_DEVICE_UUID": "1111",
           "GRUB_FS": "btrfs", "NFUA_RESTORE_GRUB_ROOT": root}
    script = d + "/etc/grub.d/45_nfua-restore"
    t.ok(os.stat(script).st_mode & 0o777 == 0o755, "the boot menu entry script is executable (update-grub runs it)")
    put(root + OLD + "/nfua-restore-helper", "this PC's copy")
    os.chmod(root + OLD + "/nfua-restore-helper", 0o755)
    r = subprocess.run(["sh", script], env=env, capture_output=True, text=True, timeout=30)
    t.ok(r.returncode == 0 and r.stdout == "", "the package's entry script: no entry for a /usr/local helper", r.stdout)
    put(root + HELPER, "packaged")
    os.chmod(root + HELPER, 0o755)
    r = subprocess.run(["sh", script], env=env, capture_output=True, text=True, timeout=30)
    t.ok(r.returncode == 0 and "menuentry 'NFUA OS: restore points'" in r.stdout
         and "rootflags=subvol=@ systemd.unit=nfua-restore-console.target" in r.stdout,
         "the package's entry script: the entry for the packaged helper (btrfs @ by name, console target)", r.stdout + r.stderr)


def boot_step():
    """boot.schedule() enables the package's boot unit (stand-in systemctl, fake root)."""
    from nfua_restore import boot, engine
    fx = fixture.build(os.path.join(scratch, "boot"))
    c = fx.ctx()
    e = engine.engine_for(c)
    m1 = e.create("Before", "Manual", log=quiet)
    unit, link = fx.r(boot.PACKAGED_BOOT_UNIT), fx.r(boot.BOOT_UNIT_LINK)

    def enables():
        return [x["args"] for x in fx.calls() if x["cmd"] == "systemctl" and "enable" in x["args"]]
    # this PC's layout: its own unit in /etc/systemd/system, enabled by install.py --helper: nothing is called
    put(fx.r("/etc/systemd/system/nfua-restore-boot.service"), "[Unit]\n")
    os.makedirs(os.path.dirname(link), exist_ok=True)
    os.symlink("/etc/systemd/system/nfua-restore-boot.service", link)
    with engine.Lock(c):
        boot.schedule(c, e, m1["id"], 1000)
    t.eq(enables(), [], "this PC's layout (own unit, enabled): scheduling calls no systemctl enable")
    boot.cancel(c, e)
    os.unlink(link)
    os.unlink(fx.r("/etc/systemd/system/nfua-restore-boot.service"))
    with engine.Lock(c):
        boot.schedule(c, e, m1["id"], 1000)
    t.eq(enables(), [], "no packaged unit (a fake root without it): nothing enabled")
    boot.cancel(c, e)
    # the package: the unit in /usr/lib/systemd/system, not enabled
    put(unit, repo("system/nfua-restore-boot.service"))
    c_fail = fx.ctx(env=fx.env(STANDIN_SYSTEMCTL_RC="1"))
    with engine.Lock(c_fail):
        t.raises(engine.Failure, lambda: boot.schedule(c_fail, e, m1["id"], 1000),
                 "the package's unit cannot be enabled: the restore is refused")
    t.ok(boot.pending(c) is None, "a failed enable schedules nothing (no pending.json)")
    with engine.Lock(c):
        boot.schedule(c, e, m1["id"], 1000)
    t.eq(enables()[-1:], [["--root=" + fx.root, "enable", "nfua-restore-boot.service"]],
         "the package's unit: the first scheduled restore enables it", enables())
    t.ok(boot.pending(c) and boot.pending(c)["id"] == m1["id"], "and the restore is scheduled")
    os.symlink("/usr/lib/systemd/system/nfua-restore-boot.service", link)   # what systemctl enable makes
    n = len(enables())
    boot.cancel(c, e)
    with engine.Lock(c):
        boot.schedule(c, e, m1["id"], 1000)
    t.eq(len(enables()), n, "once enabled it is never enabled again")


def names_and_kept():
    from nfua_restore import excludes, names
    t.eq(names.libexec_for("/usr/lib/nfua/nfua-restore/nfua_restore/names.py"), X, "the window's packaged copy: the package's helper")
    t.eq(names.libexec_for(X + "/nfua_restore/names.py"), X, "the helper's packaged copy: the package's helper")
    t.eq(names.libexec_for(OLD + "/nfua_restore/names.py"), OLD, "this PC's helper copy: /usr/local")
    t.eq(names.libexec_for(os.path.join(ROOT, "nfua_restore", "names.py")), OLD, "a checkout: /usr/local")
    t.eq(names.HELPER, OLD + "/nfua-restore-helper", "loaded from this repo: the console command names /usr/local")
    rules = excludes.restore_rules()
    want = [X + "/*", "/usr/share/dbus-1/system.d/%s.conf" % BUS, "/usr/lib/systemd/system/nfua-restore-*",
            OLD + "/*", "/etc/systemd/system/nfua-restore-*", "/etc/apt/apt.conf.d/80nfua-restore"]
    t.eq([w for w in want if w not in rules], [], "a restore keeps the restore system in both layouts (package + this PC)")
    t.ok(not any(r.startswith(X) or r.startswith("/usr/lib/systemd") for r in excludes.create_rules()),
         "the packaged restore system is still IN every point (kept only on a restore)")


def tree(top):
    return sorted(os.path.relpath(os.path.join(a, n), top) for a, _ds, ns in os.walk(top) for n in ns)


def packaged_refusal():
    fake, home = os.path.join(scratch, "pkgroot"), os.path.join(scratch, "pkghome")
    put(fake + HELPER, "# packaged\n")
    put(fake + "/var/lib/nfua-restore/points/x/point.json", "{}")
    os.makedirs(home)
    env = {"PATH": "/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8", "NFUA_COMMON": os.environ.get("NFUA_COMMON", ""),
           "XDG_CONFIG_HOME": home + "/.config", "XDG_DATA_HOME": home + "/.local/share",
           "XDG_STATE_HOME": home + "/.local/state", "XDG_CACHE_HOME": home + "/.cache", FAKE_VAR: fake,
           "NFUA_HARNESS": "1", "QT_QPA_PLATFORM": "offscreen"}

    def ins(*args):
        return subprocess.run([sys.executable, "-B", os.path.join(ROOT, "install.py")] + list(args), env=env,
                              capture_output=True, text=True, timeout=180, stdin=subprocess.DEVNULL)
    before = tree(fake)
    for args in (["--helper"], ["--helper", "--dry-run"], ["--grub-entry"], ["--grub-entry", "--dry-run"]):
        p = ins(*args)
        t.ok(p.returncode == 2 and "already has its system part" in p.stderr,
             "with the package's helper: install.py %s refuses (exit 2)" % " ".join(args), (p.returncode, p.stdout, p.stderr))
    t.eq(tree(fake), before, "the refusals wrote nothing into the root")
    t.eq(tree(home), [], "the refusals wrote nothing into HOME")
    p = ins()
    t.ok(p.returncode == 0 and os.path.exists(home + "/.local/bin/" + APP), "the user part still installs",
         (p.returncode, p.stdout[-300:], p.stderr[-300:]))
    for args in (["--undo", "--purge"],):
        p = ins(*args)
        t.ok(p.returncode == 0 and "left alone" in p.stdout, "install.py %s with the package: leaves its system part alone"
             % " ".join(args), (p.returncode, p.stdout[-400:], p.stderr[-300:]))
    t.eq(tree(fake), before, "--undo --purge removed nothing of the package (helper, points)")
    # --system comes before the root refusal (the package build may run as root in its own namespace)
    src = repo("install.py")
    t.ok(src.index('if "--system" in argv:') < src.index("why = root_refusal(argv, euid)"),
         "install.py: --system is handled before the root refusal")


AUTO_REL = "usr/local/libexec/nfua-restore/automation.txt"
AUTO_DEST = "/" + AUTO_REL


def _strip_automation(now, ref):
    """Verify dev --helper bundles automation.txt next to the helper and --undo removes it, then strip
    it from NOW so ui.compare() checks every other output line and file against BASE."""
    cleaned = json.loads(json.dumps(now))
    for row in cleaned["rows"]:
        args, _rc, out = row
        if args == ["--status"]:
            st = json.loads(out)
            h = st.get("helper", {})
            t.ok(AUTO_DEST in h, "user install --status tracks automation.txt", h)
            h.pop(AUTO_DEST, None)
            row[2] = json.dumps(st, indent=1) + "\n"
        elif any(a in args for a in ("--helper", "--undo")):
            lines = [ln for ln in out.splitlines() if AUTO_DEST not in ln]
            row[2] = ("\n".join(lines) + "\n") if out.endswith("\n") else "\n".join(lines)
    rec = ".local/share/nfua-restore/install-root.json"
    for idx in (1, 2):
        snap = cleaned["snapshots"][idx]
        t.ok(snap["root"].get(AUTO_REL, "").endswith(" 644"),
             "dev --helper snapshot %d installs %s (0644)" % (idx, AUTO_REL), snap["root"].get(AUTO_REL))
        snap["root"].pop(AUTO_REL, None)
        if rec in ref["snapshots"][idx]["home"] and rec in snap["home"]:
            t.ok(snap["home"][rec].endswith(" 664"), "snapshot %d install-root.json mode 0664" % idx)
            snap["home"][rec] = ref["snapshots"][idx]["home"][rec]
    return cleaned


def user_install_unchanged():
    with open(REF) as f:
        ref = json.load(f)
    if ui.base_available(ROOT, BASE):
        t.eq(collect("base"), ref, "the stored reference is what %s does (run again from git)" % BASE)
    now = _strip_automation(collect("tree"), ref)
    ui.compare(t, ref, now, BASE, changed=CHANGED_ROOT)
    t.eq(sorted(p for p in CHANGED_ROOT if p in now["snapshots"][1]["root"]), sorted(CHANGED_ROOT),
         "the changed helper modules are among the files --helper copies (snapshot 2)")


try:
    run = staged_package()
    run.cleanup()
    t.section(boot_step)
    t.section(names_and_kept)
    t.section(packaged_refusal)
    t.section(user_install_unchanged)
finally:
    real = os.path.realpath(scratch)
    if os.path.basename(real).startswith("nfua-restore-stage-"):
        shutil.rmtree(real, ignore_errors=True)
sys.exit(t.finish())
