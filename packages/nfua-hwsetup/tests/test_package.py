"""The package nfua-hwsetup (contract K1: install.py --system --destdir DIR) and what the package changes for the
other modes, on stand-ins only (fresh DESTDIR, fake HOME, fake roots / targets below the test's fence):

  * the stage as the image build runs it (nfua_common.testing.stage: fresh HOME, clean environment, python3 -I -B,
    the layout lint, nothing outside DIR, the real system unchanged): the code folder = the repo's shipped files
    byte for byte (what the image's copy staging carried), the helper and the first-boot script in
    /usr/libexec/nfua, the D-Bus activation file running the packaged helper, the bus policy in
    /usr/share/dbus-1/system.d, the polkit action; nothing under /usr/local or /etc; also under euid 0 (the image
    build is root of its own user namespace) and DIR "/" refused;
  * the staged copy's own `--distro` (as the installer runs it, python3 -I -B, cwd elsewhere) into a fake target
    that has the package: the first-boot unit runs /usr/libexec/nfua/nfua-gpu-firstboot and nothing is written
    under /usr/local; a target without the package: the old copy, as before;
  * `--system` on a Wi-Fi laptop stand-in where the packaged helper exists: the helper part plans nothing (dpkg's
    files), the other parts unchanged;
  * this PC's modes unchanged against BASELINE (the commit before the package stage): --plan --json, --system
    --dry-run, --system --status, --user --dry-run on this PC's stand-in and a Wi-Fi laptop stand-in, and --distro
    into a target without the package: the same output and the same files (needs git; else NOT TESTED)."""
import io
import json
import os
import subprocess
import sys
import tarfile

from common import LIB, REPO, check, env_for, read, run, summary, workdir
import fakesys

from nfua_hwsetup import distro, plan

if LIB not in sys.path:
    sys.path.insert(1, LIB)
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

D = workdir("package")
BASELINE = "f7768e9"           # main before boot-time quirks and staged autostart/unit wiring
BUS = "io.github.nfuaos.HwSetup1"
OTHER = {"/usr/libexec/nfua/nfua-hwsetup-helper", "/usr/libexec/nfua/nfua-gpu-firstboot", "/usr/bin/prime-run",
         "/usr/share/dbus-1/system-services/%s.service" % BUS, "/usr/share/dbus-1/system.d/%s.conf" % BUS,
         "/usr/share/polkit-1/actions/io.github.nfuaos.hwsetup.policy",
         "/usr/lib/systemd/system/nfua-gpu-firstboot.service",
         "/etc/xdg/xdg-nfua/autostart/nfua-hwsetup-user.desktop"}


def shipped_repo_files():
    """The repo files the package carries in /usr/lib/nfua/nfua-hwsetup (what the image's copy staging took: no
    tests/, packaging/, docs, LICENSE, git files)."""
    out = []
    for top, dirs, files in os.walk(REPO):
        dirs[:] = sorted(x for x in dirs if x not in (".git", "tests", "packaging", "__pycache__"))
        for n in files:
            rel = os.path.relpath(os.path.join(top, n), REPO)
            if n.endswith((".md", ".pyc")) or n in (".git", ".gitignore", "LICENSE"):
                continue
            out.append(rel)
    return sorted(out)


# ---------------------------------------------------------------- the stage
t = Checks("stage", out=io.StringIO())
must = sorted(OTHER | {"/usr/lib/nfua/nfua-hwsetup/" + r for r in shipped_repo_files()})
r = stage.run(os.path.join(REPO, "install.py"), base=D)
stage.check(t, r, arch="all", must=must, allow_warnings=False)
check(not t.failures, "the stage as the image build runs it: exit 0, nothing in HOME, the real system unchanged, the "
      "layout lint clean, every expected file", t.out.getvalue()[-900:])
check(sorted(r.staged) == must, "exactly the code folder and the five helper / D-Bus / polkit / first-boot files",
      sorted(set(r.staged) ^ set(must))[:6])
same = [rel for rel in shipped_repo_files()
        if read(os.path.join(r.dest, "usr/lib/nfua/nfua-hwsetup", rel), "rb") != read(os.path.join(REPO, rel), "rb")]
check(r.rc == 0 and not same, "the code folder = the repo's shipped files byte for byte (the installer's --distro "
      "runs from it)", same[:5])
check(read(os.path.join(r.dest, "usr/libexec/nfua/nfua-hwsetup-helper"), "rb") ==
      read(os.path.join(REPO, "nfua_hwsetup/helper.py"), "rb") and
      os.stat(os.path.join(r.dest, "usr/libexec/nfua/nfua-hwsetup-helper")).st_mode & 0o777 == 0o755 and
      read(os.path.join(r.dest, "usr/libexec/nfua/nfua-hwsetup-helper"), "rb").startswith(b"#!/usr/bin/python3 -I\n"),
      "the helper is a 755 copy of nfua_hwsetup/helper.py in /usr/libexec/nfua with its #! line")
fb = os.path.join(r.dest, "usr/libexec/nfua/nfua-gpu-firstboot")
check(read(fb, "rb") == read(os.path.join(REPO, "system/nfua-gpu-firstboot"), "rb")
      and os.stat(fb).st_mode & 0o777 == 0o755 and read(fb, "rb").startswith(b"#!/bin/sh\n"),
      "the first-boot script is the repo's, 755 with its #! line (run directly)")
pr = os.path.join(r.dest, "usr/bin/prime-run")
check(read(pr, "rb") == read(os.path.join(REPO, "system/prime-run"), "rb")
      and os.stat(pr).st_mode & 0o777 == 0o755 and read(pr, "rb").startswith(b"#!/bin/sh\n")
      and b"__NV_PRIME_RENDER_OFFLOAD=1" in (read(pr, "rb") or b"")
      and b'-- "$@"' in (read(pr, "rb") or b""),
      "prime-run is staged at /usr/bin/prime-run, mode 755 with its #! line and -- separator")
bare = []
for d, _x, ns in os.walk(r.dest):
    for n in ns:
        p = os.path.join(d, n)
        if not os.path.islink(p) and os.stat(p).st_mode & 0o111:
            head = read(p, "rb")[:4]
            if head != b"\x7fELF" and head[:2] != b"#!":
                bare.append(os.path.relpath(p, r.dest))
check(not bare, "every staged file with an executable bit is ELF or starts with #! (lintian)", bare)
svc = read(os.path.join(r.dest, "usr/share/dbus-1/system-services/%s.service" % BUS)) or ""
check("Name=%s\n" % BUS in svc and "Exec=/usr/bin/python3 -I -B /usr/libexec/nfua/nfua-hwsetup-helper\n" in svc
      and "User=root\n" in svc, "D-Bus activation: the packaged helper as root with python3 -I -B", svc)
check(read(os.path.join(r.dest, "usr/share/dbus-1/system.d/%s.conf" % BUS), "rb") ==
      read(os.path.join(REPO, "system/%s.conf" % BUS), "rb"), "the bus policy in /usr/share/dbus-1/system.d (Q13)")
unit_pkg = read(os.path.join(r.dest, "usr/lib/systemd/system/nfua-gpu-firstboot.service")) or ""
check("Before=display-manager.service" in unit_pkg
      and "ExecStart=-/bin/sh /usr/libexec/nfua/nfua-gpu-firstboot\n" in unit_pkg
      and "ConditionPathExists=/usr/bin/gpu-manager" in unit_pkg,
      "packaged systemd unit runs /usr/libexec/nfua/nfua-gpu-firstboot before display-manager", unit_pkg)
auto_pkg = read(os.path.join(r.dest, "etc/xdg/xdg-nfua/autostart/nfua-hwsetup-user.desktop")) or ""
check("OnlyShowIn=XFCE;" in auto_pkg and "install.py --user --auto" in auto_pkg and "NoDisplay=true" in auto_pkg,
      "packaged autostart entry runs --user --auto in NFUA XFCE sessions only", auto_pkg)
check(not [p for p in r.staged if p.startswith("/usr/local/")], "nothing under /usr/local")
check([p for p in r.staged if p.startswith("/etc/")] == ["/etc/xdg/xdg-nfua/autostart/nfua-hwsetup-user.desktop"],
      "/etc stages only the NFUA session autostart entry", [p for p in r.staged if p.startswith("/etc/")])

# staged first-boot script resolves staged install.py (--boot) inside DESTDIR
fb_root = fakesys.build(os.path.join(D, "staged-fb"), "older-hybrid-laptop")
fakesys.w(os.path.join(fb_root, "usr/bin/gpu-manager"), "#!/bin/sh\nexit 0")
os.chmod(os.path.join(fb_root, "usr/bin/gpu-manager"), 0o755)
fb_p = subprocess.run(["/bin/sh", fb, "--root", fb_root],
                      env={"PATH": "/usr/bin:/bin", "NFUA_COMMON": LIB},
                      capture_output=True, text=True, timeout=60)
check(fb_p.returncode == 0
      and os.path.isfile(os.path.join(fb_root, "etc/udev/rules.d/80-nfua-hybrid-gpu-bridge-pm.rules"))
      and os.path.isfile(os.path.join(fb_root, "etc/X11/xorg.conf.d/31-nfua-hybrid-gpu-sleep.conf"))
      and os.path.isfile(os.path.join(fb_root, "etc/NetworkManager/dispatcher.d/90-nfua-route-heal"))
      and os.path.isfile(os.path.join(fb_root, "etc/skel/.config/chromium-flags.conf")),
      "staged nfua-gpu-firstboot invokes staged install.py --boot and applies laptop quirks", fb_p.stdout + fb_p.stderr)
r.cleanup()

env = env_for(os.path.join(D, "root-stage"))
dest = os.path.join(D, "root-stage", "dest")
sys.path.insert(0, REPO)
import install  # noqa: E402
rc = install.main(["--system", "--destdir", dest], euid=0)
check(rc == 0 and os.path.isfile(os.path.join(dest, "usr/libexec/nfua/nfua-hwsetup-helper")),
      "the stage also runs under euid 0 (the image build: root of its own user namespace)", rc)
rc, out = run(["--system", "--destdir", "/"], env)
check(rc != 0 and "refusing" in out, "DIR / is refused", out[-200:])
rc, out = run(["--system", "--destdir", dest, "--dry-run"], env)
check(rc == 2, "another word next to --system --destdir: usage (exit 2)", out[-200:])


# ---------------------------------------------------------------- --distro from the staged copy
def gm_target(name, packaged):
    tg = os.path.join(D, name, "target")
    fakesys.w(os.path.join(tg, "etc/hostname"), "stand-in")
    fakesys.w(os.path.join(tg, "usr/bin/gpu-manager"), "#!/bin/sh\nexit 0")
    if packaged:
        fakesys.w(os.path.join(tg, plan.PACKAGED_FIRSTBOOT.lstrip("/")), "#!/bin/sh\nexit 0")
    return tg


staged_install = os.path.join(dest, "usr/lib/nfua/nfua-hwsetup/install.py")
for packaged in (True, False):
    name = "distro-packaged" if packaged else "distro-plain"
    tg = gm_target(name, packaged)
    env = env_for(os.path.join(D, name), sysroot=fakesys.build(os.path.join(D, name), "this-pc"))
    p = subprocess.run([sys.executable, "-I", "-B", staged_install, "--distro", "--target", tg], env=env,
                       capture_output=True, text=True, cwd="/", timeout=120)
    unit = read(os.path.join(tg, distro.FIRSTBOOT_UNIT.lstrip("/"))) or ""
    if packaged:
        check(p.returncode == 0 and "ExecStart=-/bin/sh /usr/libexec/nfua/nfua-gpu-firstboot\n" in unit
              and not os.path.exists(os.path.join(tg, "usr/local")),
              "--distro (staged copy) into a target with the package: the unit runs the packaged script, nothing in "
              "/usr/local", (p.stdout + p.stderr)[-300:] + unit[-200:])
        rec = json.loads(read(os.path.join(tg, distro.RECORD.lstrip("/"))) or "{}")
        check(distro.FIRSTBOOT_SCRIPT not in rec.get("files", {}) and distro.FIRSTBOOT_UNIT in rec.get("files", {}),
              "the record lists the unit, not the package's script", rec.get("files", {}).keys())
    else:
        check(p.returncode == 0 and "ExecStart=-/bin/sh %s\n" % distro.FIRSTBOOT_SCRIPT in unit and
              os.path.isfile(os.path.join(tg, distro.FIRSTBOOT_SCRIPT.lstrip("/"))),
              "--distro into a target without the package: the script copy and unit as before",
              (p.stdout + p.stderr)[-300:])

# ---------------------------------------------------------------- --system next to a packaged helper
d = os.path.join(D, "wifi-packaged")
os.makedirs(d)
root = fakesys.build(d, "one-nic-laptop")
fakesys.w(os.path.join(root, plan.PACKAGED_HELPER.lstrip("/")), "# the package's helper")
env = env_for(d, sysroot=root, fake=root)
rc, out = run(["--plan", "--json"], env)
try:
    parts = {p["id"]: p for p in json.loads(out)["system"]}
except (ValueError, KeyError):
    parts = {}
check(rc == 0 and parts.get("regdomain", {}).get("install") is False and "package nfua-hwsetup ships" in
      parts.get("regdomain", {}).get("why", ""), "Wi-Fi laptop with the packaged helper: the helper part plans "
      "nothing (dpkg's files)", parts.get("regdomain"))
rc, out = run(["--system", "--dry-run"], env)
check(rc == 0 and plan.HELPER not in out and plan.HELPER_SERVICE not in out,
      "--system --dry-run there writes no helper file", out[-400:])


# ---------------------------------------------------------------- this PC's modes against BASELINE
def baseline():
    try:
        a = subprocess.run(["git", "-C", REPO, "archive", "--format=tar", BASELINE], capture_output=True)
    except OSError:
        return None
    if a.returncode != 0:
        return None
    folder = os.path.join(D, "baseline")
    with tarfile.open(fileobj=io.BytesIO(a.stdout)) as tf:
        tf.extractall(folder, filter="data")
    return folder


def both(args, env, folder):
    out = []
    for repo in (folder, REPO):
        p = subprocess.run([sys.executable, os.path.join(repo, "install.py")] + args, env=env, capture_output=True,
                           text=True, cwd=repo, timeout=120)
        out.append((p.returncode, (p.stdout + p.stderr).replace(repo, "<repo>")))
    return out


old = baseline()
if old is None:
    print("NOT TESTED this PC's modes against %s (no git history here)" % BASELINE)
else:
    def norm_baseline(args, text):
        return text

    for profile in ("this-pc", "one-nic-laptop", "older-hybrid-laptop"):
        d = os.path.join(D, "same-" + profile)
        os.makedirs(d)
        root = fakesys.build(d, profile)
        env = env_for(d, sysroot=root, fake=root)
        for args in (["--plan", "--json"], ["--system", "--dry-run"], ["--system", "--status"], ["--user", "--dry-run"]):
            a, b = both(args, env, old)
            a_norm = (a[0], norm_baseline(args, a[1]))
            b_norm = (b[0], norm_baseline(args, b[1]))
            check(a_norm == b_norm, "%s, install.py %s: the same as %s" % (profile, " ".join(args), BASELINE),
                  "%s\n---\n%s" % (a[1][-300:], b[1][-300:]))
            if profile != "this-pc" and args == ["--system", "--dry-run"]:
                check(all(p in b[1] for p in plan.HELPER_BUNDLE),
                      "%s, --system --dry-run includes bundled nfua_common files" % profile)
    trees = []
    for i, repo in enumerate((old, REPO)):
        d = os.path.join(D, "same-distro-%d" % i)
        tg = gm_target("same-distro-%d" % i, packaged=False)
        fakesys.w(os.path.join(tg, "etc/default/locale"), "LANG=uk_UA.UTF-8")
        env = env_for(d, sysroot=fakesys.build(d, "this-pc"))
        p = subprocess.run([sys.executable, "-I", "-B", os.path.join(repo, "install.py"), "--distro", "--target", tg],
                           env=env, capture_output=True, text=True, cwd="/", timeout=120)
        tr = {k: v for k, v in fakesys.tree(tg).items()
              if "distro-record.json" not in k and "/var/backups/" not in k
              and k != distro.FIRSTBOOT_SCRIPT.lstrip("/")}
        trees.append((p.returncode, tr, (p.stdout + p.stderr).replace(tg, "<target>").replace(repo, "<repo>")))
    check(trees[0][0] == 0 and trees[0][1] == trees[1][1] and trees[0][2] == trees[1][2]
          and read(os.path.join(D, "same-distro-1/target", distro.FIRSTBOOT_SCRIPT.lstrip("/")), "rb")
          == read(os.path.join(REPO, "system/nfua-gpu-firstboot"), "rb"),
          "--distro into a target without the package: the same files and output as %s (firstboot script current)"
          % BASELINE, sorted(set(trees[0][1]) ^ set(trees[1][1]))[:5])

sys.exit(summary())
