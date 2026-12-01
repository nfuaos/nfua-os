#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 1, contract K1; plan 3.3 root helpers):

- `install.py --system --destdir DIR` into a fresh folder with a fresh HOME (nfua_common.testing.stage): the layout
  lint; the wrapper; the four menu entries and every icon (the carried PNGs byte for byte); the Display switcher's
  entry in the NFUA session's autostart folder; the three root helpers in /usr/libexec/nfua with their bus
  activation files (Exec = the packaged helper), bus policies in /usr/share/dbus-1/system.d and polkit actions; the
  charge-limit boot unit in /usr/lib/systemd/system, NOT enabled, running the packaged helper; no /usr/local path,
  nothing under /etc but the autostart entry, no repo-only part (shots, tests, the user install's root files);
- the same package on every computer: staging reads no battery / GPU state (a stand-in root with a charge limit
  file stages the same file list as this PC);
- the user install is unchanged: `install.py --helper` on a computer WITHOUT the package (this PC: a fake root)
  works as before (dry run lists the /usr/local files); on one WITH the package's helpers it refuses (exit 2)
  and writes nothing (plan 3.3: dpkg owns them).
Never the real root, never sudo: fake roots only (NFUA_SETTINGS_INSTALL_ROOT). Run by tests/all.sh (no screen)."""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import wire  # noqa: E402,F401  (the library)
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-settings"
LIB = "/usr/lib/nfua/" + APP
X = "/usr/libexec/nfua/"
BUSES = (("io.github.nfuaos.Gpu1", "nfua-settings-gpu-helper", "io.github.nfuaos.gpu"),
         ("io.github.nfuaos.Locale1", "nfua-settings-locale-helper", "io.github.nfuaos.locale"),
         ("io.github.nfuaos.ChargeLimit1", "nfua-settings-chargelimit-helper", "io.github.nfuaos.chargelimit"))
UNIT = "/usr/lib/systemd/system/nfua-settings-charge-limit.service"
ENTRIES = ("nfua-settings", "nfua-settings-system", "nfua-settings-mouse", "nfua-settings-control")
t = Checks("system stage")

run = stage.run(os.path.join(ROOT, "install.py"))
must = ["/usr/bin/" + APP, LIB + "/run.py", LIB + "/app.py", LIB + "/system/mouse-flat-guard", LIB + "/service/chargelimit_helper.py",
        LIB + "/assets/tiers/tiers.json",
        UNIT] + [LIB + "/assets/tiers/png256/%s.png" % t for t in (
            "potato-pc", "wooden-pc", "toaster", "office-pc", "gaming-pc", "esports-pc", "supercomputer"
        )] + ["/usr/share/applications/%s.desktop" % e for e in ENTRIES]
for bus, helper, action in BUSES:
    must += [X + helper, "/usr/share/dbus-1/system-services/%s.service" % bus, "/usr/share/dbus-1/system.d/%s.conf" % bus,
             "/usr/share/polkit-1/actions/%s.policy" % action]
rep = stage.check(t, run, arch="all", must=must, autostart=["nfua-settings-project"])
staged = set(run.staged)


def text(p, mode="r", dest=None):
    with open((dest or run.dest) + p, mode) as f:
        return f.read()


def keys(p, section):
    out, inside = {}, False
    for line in text(p).splitlines():
        if line.startswith("["):
            inside = line.strip() == section
        elif inside and "=" in line:
            k, v = line.split("=", 1)
            out[k] = v
    return out


if run.rc == 0:
    t.eq(text("/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB, "the wrapper")
    want_exec = {"nfua-settings": APP + " %u", "nfua-settings-system": APP + " --system",
                 "nfua-settings-mouse": APP + " --mouse", "nfua-settings-control": APP + " --control"}
    got = {e: keys("/usr/share/applications/%s.desktop" % e, "[Desktop Entry]").get("Exec") for e in ENTRIES}
    t.eq(got, want_exec, "the four menu entries run the packaged command")
    for bus, helper, action in BUSES:
        s = keys("/usr/share/dbus-1/system-services/%s.service" % bus, "[D-BUS Service]")
        t.eq(s, {"Name": bus, "Exec": "/usr/bin/python3 -I -B " + X + helper, "User": "root"},
             "%s is bus-activated from the packaged helper" % bus, s)
        t.eq(os.stat(run.dest + X + helper).st_mode & 0o777, 0o644,
             "%s is mode 644: python3 -I -B runs it (no exec bit without a #! line, lintian)" % helper)
        with open(os.path.join(ROOT, "service", helper.replace("nfua-settings-", "").replace("-helper", "_helper") + ".py"), "rb") as f:
            t.ok(text(X + helper, "rb") == f.read(), "%s is the repo's helper byte for byte" % helper)
        with open(os.path.join(ROOT, "system", bus + ".conf"), "rb") as f:
            t.ok(text("/usr/share/dbus-1/system.d/%s.conf" % bus, "rb") == f.read(), "%s policy = the repo's file" % bus)
    unit = text(UNIT)
    t.ok("ExecStart=/usr/bin/python3 -I -B %snfua-settings-chargelimit-helper --boot\n" % X in unit,
         "the charge-limit boot unit runs the packaged helper", unit)
    t.ok("ConditionPathExists=/var/lib/nfua-settings/charge-limit.json" in unit,
         "the boot unit does nothing where no limit was kept (ConditionPathExists kept)")
    t.eq([p for p in staged if ".wants/" in p or ".requires/" in p], [], "no unit is enabled (no .wants link)")
    every = "".join(text(p, "rb").decode("utf-8", "replace") for p in staged
                    if not p.startswith((LIB + "/", X)) and not p.endswith(".png"))
    t.ok("/usr/local" not in every, "no staged wiring file (bus, policy, unit, entries, wrapper) names /usr/local")
    t.eq(sorted(p for p in staged if p.startswith("/etc/")), ["/etc/xdg/xdg-nfua/autostart/nfua-settings-project.desktop"],
         "under /etc only the NFUA session's autostart entry (no /etc/dbus-1, /etc/systemd, /etc/geoclue)")
    a = keys("/etc/xdg/xdg-nfua/autostart/nfua-settings-project.desktop", "[Desktop Entry]")
    t.eq((a.get("Exec"), a.get("OnlyShowIn"), a.get("NoDisplay")), ("nfua-settings --project --resident", "XFCE;", "true"),
         "the Display switcher starts in the NFUA session only", a)
    repo_only = [p for p in staged if p.startswith(LIB + "/") and (
        p[len(LIB) + 1:].split("/")[0] in ("shots", "tests", "packaging", "install.py", ".git")
        or p.endswith((".md", ".service", ".conf", ".policy")))]
    t.eq(repo_only, [], "no repo-only part in the code folder (shots, tests, docs, the user install's root files)")
    import appicon
    bad = [z for z, f in appicon.files().items() if z in appicon.LAUNCHER_SIZES and
           text("/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb") != open(f, "rb").read()]
    t.eq(bad, [], "the Settings icon sizes are the carried PNGs byte for byte")

# the same package on a laptop: a stand-in root with a charge limit file stages the same files (nothing is read
# from the computer at build time)
lap = tempfile.mkdtemp(prefix="nfua-settings-laproot-", dir=os.environ.get("XDG_CACHE_HOME") or None)
os.makedirs(lap + "/sys/class/power_supply/BAT0")
for n, v in (("type", "Battery\n"), ("scope", "System\n"), ("charge_control_end_threshold", "100\n")):
    with open(lap + "/sys/class/power_supply/BAT0/" + n, "w") as f:
        f.write(v)
run2 = stage.run(os.path.join(ROOT, "install.py"), env={"NFUA_SETTINGS_INSTALL_ROOT": lap, "NFUA_SETTINGS_ROOT": lap})
t.eq(run2.files, run.files, "a computer with a battery charge limit stages the same file list (one package for all)")
run2.cleanup()
run.cleanup()

# K2 Depends / Recommends name no Essential package (lintian depends-on-essential-package-without-using-version)
import tomllib  # noqa: E402
ESSENTIAL = {"base-files", "base-passwd", "bash", "bsdutils", "coreutils", "dash", "debianutils", "diffutils", "dpkg",
             "findutils", "grep", "gzip", "hostname", "init-system-helpers", "libc-bin", "login", "ncurses-base",
             "ncurses-bin", "perl-base", "sed", "sysvinit-utils", "tar", "util-linux"}
try:
    q = subprocess.run(["dpkg-query", "-W", "-f", "${Package} ${Essential}\\n"], capture_output=True, text=True, timeout=30)
    ESSENTIAL |= {ln.split()[0] for ln in q.stdout.splitlines() if ln.endswith(" yes")}
except (OSError, subprocess.SubprocessError):
    pass
with open(os.path.join(ROOT, "packaging", "package.toml"), "rb") as f:
    pkg = tomllib.load(f)["package"]
named = [d.split()[0] for k in ("depends", "recommends") for d in pkg.get(k, [])]
t.eq(sorted(set(named) & ESSENTIAL), [], "package.toml lists no Essential package in depends / recommends")

# the user install's --helper: unchanged without the package; refused where the package's helpers are
env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))}
fake = tempfile.mkdtemp(prefix="nfua-settings-fakeroot-", dir=os.environ.get("XDG_CACHE_HOME") or None)
env["NFUA_SETTINGS_INSTALL_ROOT"] = fake
p = subprocess.run([sys.executable, os.path.join(ROOT, "install.py"), "--helper", "--dry-run"], env=env,
                   capture_output=True, text=True, timeout=120)
t.ok(p.returncode == 0 and "would write /usr/local/libexec/nfua-settings/nfua-settings-gpu-helper" in p.stdout,
     "without the package: install.py --helper --dry-run plans today's /usr/local copies", p.stdout + p.stderr)
os.makedirs(fake + X)
with open(fake + X + "nfua-settings-gpu-helper", "w") as f:
    f.write("# packaged\n")


def tree(d):
    return sorted(os.path.relpath(os.path.join(a, n), d) for a, _ds, ns in os.walk(d) for n in ns)


before = tree(fake)
for args in (["--helper"], ["--helper", "--dry-run"]):
    p = subprocess.run([sys.executable, os.path.join(ROOT, "install.py")] + args, env=env, capture_output=True,
                       text=True, timeout=120)
    t.ok(p.returncode == 2 and "already has its root helpers" in p.stderr,
         "with the package's helpers: install.py %s refuses (exit 2)" % " ".join(args), (p.returncode, p.stdout, p.stderr))
t.eq(tree(fake), before, "the refusal wrote nothing into the root")
for d in (fake, lap):
    if os.path.basename(d).startswith(("nfua-settings-fakeroot-", "nfua-settings-laproot-")):
        shutil.rmtree(d, ignore_errors=True)
sys.exit(t.finish())
