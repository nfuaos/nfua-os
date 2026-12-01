#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 1, contract K1): `install.py --system --destdir DIR`
into a fresh folder with a fresh HOME (nfua_common.testing.stage): the layout lint, the client built
with the INSTALLED run.py baked in, the launchers, the two NFUA-session autostart entries, searchd's
user unit WITHOUT an [Install] section (never on default.target, decision Q3), the icons, no repo-only
part. The user install keeps its own texts (the key functions' defaults are the checkout's paths).

    tests/all.sh install        (runs this with the other installer suites)
"""
import os
import pwd
import sys

TESTS = os.path.dirname(os.path.realpath(__file__))
W = os.path.dirname(TESTS)
sys.path.insert(0, os.environ.get("NFUA_COMMON") or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "Claude", "nfua-common"))
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-search"
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 24, 32, 48, 64, 128, 256)
UNIT = "/usr/lib/systemd/user/nfua-search.service"
t = Checks("")

run = stage.run(os.path.join(W, "install.py"))
must = ["/usr/bin/" + APP, "/usr/share/applications/%s.desktop" % APP, "/usr/share/applications/%s-settings.desktop" % APP,
        LIB + "/run.py", LIB + "/searchd.py", LIB + "/settings.py", UNIT]
must += ["/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP) for z in SIZES]
rep = stage.check(t, run, arch="amd64", must=must, autostart=[APP + "-flyout", APP + "-service"])
staged = set(run.staged)


def text(p, mode="r"):
    with open(run.dest + p, mode) as f:
        return f.read()


def keys(p, section="[Desktop Entry]"):
    out, inside = {}, False
    for line in text(p).splitlines():
        if line.startswith("["):
            inside = line.strip() == section
        elif inside and "=" in line:
            k, v = line.split("=", 1)
            out[k] = v
    return out


if run.rc == 0:
    client = text("/usr/bin/" + APP, "rb")
    t.ok(client[:4] == b"\x7fELF", "the command is the compiled client (ELF)")
    t.ok((LIB + "/run.py").encode() in client, "the client has the installed run.py baked in")
    t.ok(os.path.realpath(W).encode() not in client and W.encode() not in client, "the client names no checkout folder")
    t.eq(rep["elf"], ["/usr/bin/" + APP], "the client is the only ELF file")
    unit = text(UNIT)
    t.ok("[Install]" not in unit and "WantedBy" not in unit and "default.target" not in unit.replace(
        "never enabled for default.target", ""), "searchd's user unit has no [Install] section (never on default.target)", unit)
    t.ok("ExecStart=/usr/bin/python3 %s/searchd.py\n" % LIB in unit, "the unit starts the installed searchd", unit)
    t.ok("Restart=on-failure" in unit and "KillMode=mixed" in unit, "the unit keeps the user unit's service keys")
    t.ok("README" not in unit and W not in unit, "the unit names no repo doc or checkout folder")
    t.eq([p for p in staged if ".wants/" in p or p.startswith("/usr/lib/systemd/system/")], [],
         "nothing enabled, no system unit")
    s = keys("/etc/xdg/xdg-nfua/autostart/%s-service.desktop" % APP)
    t.eq(s.get("Exec"), "systemctl --user start nfua-search.service", "the NFUA session's autostart entry starts searchd", s)
    f = keys("/etc/xdg/xdg-nfua/autostart/%s-flyout.desktop" % APP)
    t.eq(f.get("Exec"), "/usr/bin/python3 %s/run.py --daemon" % LIB, "the flyout's autostart entry runs the installed flyout", f)
    for e in (s, f):
        t.eq((e.get("OnlyShowIn"), e.get("NoDisplay")), ("XFCE;", "true"), "autostart keys of the NFUA session folder", e)
    m = keys("/usr/share/applications/%s.desktop" % APP)
    t.eq((m.get("Exec"), m.get("Icon"), m.get("Categories")), (APP + " --show", APP, "Utility;"), "Search launcher", m)
    g = keys("/usr/share/applications/%s-settings.desktop" % APP)
    t.eq(g.get("Exec"), APP + "-settings", "Search settings launcher runs the package's wrapper (lintian: no python3 path)", g)
    t.ok("/usr/bin/%s-settings" % APP in staged and text("/usr/bin/%s-settings" % APP).startswith("#!/bin/sh\n")
         and "exec /usr/bin/python3 %s/settings.py \"$@\"" % LIB in text("/usr/bin/%s-settings" % APP)
         and os.stat(run.dest + "/usr/bin/%s-settings" % APP).st_mode & 0o111,
         "/usr/bin/nfua-search-settings: an executable wrapper that runs the installed settings window")
    for z in SIZES:
        with open(os.path.join(W, "icons", "app", "app-search_%d.png" % z), "rb") as fh:
            src = fh.read()
        if text("/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb") != src:
            t.ok(False, "icon %d px is the carried PNG byte for byte" % z)
            break
    else:
        t.ok(True, "every icon size is the carried PNG byte for byte")
    repo_only = [p for p in staged if p.startswith(LIB + "/") and p[len(LIB) + 1:].split("/")[0] in
                 ("shots", "tools", "tests", "packaging", "install.py", "client.c", ".git", "README.md")]
    t.eq(repo_only, [], "no repo-only part is staged (shots, the icon maker, tests, installers, docs)")
    t.eq([p for p in staged if p.startswith("/etc/xdg/autostart/")], [], "nothing in the plain autostart folder")
run.cleanup()

# K2 Depends / Recommends name no Essential package (lintian depends-on-essential-package-without-using-version)
import subprocess  # noqa: E402
import tomllib  # noqa: E402
ESSENTIAL = {"base-files", "base-passwd", "bash", "bsdutils", "coreutils", "dash", "debianutils", "diffutils", "dpkg",
             "findutils", "grep", "gzip", "hostname", "init-system-helpers", "libc-bin", "login", "ncurses-base",
             "ncurses-bin", "perl-base", "sed", "sysvinit-utils", "tar", "util-linux"}
try:
    q = subprocess.run(["dpkg-query", "-W", "-f", "${Package} ${Essential}\\n"], capture_output=True, text=True, timeout=30)
    ESSENTIAL |= {ln.split()[0] for ln in q.stdout.splitlines() if ln.endswith(" yes")}
except (OSError, subprocess.SubprocessError):
    pass
with open(os.path.join(W, "packaging", "package.toml"), "rb") as f:
    pkg = tomllib.load(f)["package"]
named = [d.split()[0] for k in ("depends", "recommends") for d in pkg.get(k, [])]
t.eq(sorted(set(named) & ESSENTIAL), [], "package.toml lists no Essential package in depends / recommends")

# the user install's texts are unchanged: the key functions' defaults are the checkout's own paths
sys.path.insert(0, W)
import install  # noqa: E402
t.eq(install.autostart_keys()["Exec"], "/usr/bin/python3 %s/run.py --daemon" % install.HERE, "user autostart: checkout run.py")
t.eq(install.launcher_keys()["Exec"], "%s --show" % install.CLIENT, "user launcher: ~/.local/bin command")
t.eq(install.settings_keys()["Exec"], "/usr/bin/python3 %s/settings.py" % install.HERE, "user settings launcher: checkout")
t.ok("WantedBy=default.target" in install.UNIT_TEXT, "the user install's unit keeps its [Install] section (this PC enables it)")

# AUD-26: packaged /usr/lib/nfua/nfua-startmenu + /usr/bin/nfua-startmenu detection + Pin/Unpin
import tempfile  # noqa: E402
import shutil  # noqa: E402
_pkg_tmp = tempfile.mkdtemp(prefix="nfua-search-aud26-")
try:
    _usr_lib = os.path.join(_pkg_tmp, "usr", "lib", "nfua")
    _sm_dir = os.path.join(_usr_lib, "nfua-startmenu")
    _sm_bin = os.path.join(_pkg_tmp, "bin", "nfua-startmenu")
    _fake_home = os.path.join(_pkg_tmp, "home")
    os.makedirs(_sm_dir, exist_ok=True)
    os.makedirs(os.path.dirname(_sm_bin), exist_ok=True)
    os.makedirs(_fake_home, exist_ok=True)
    with open(_sm_bin, "w") as _f:
        _f.write("#!/bin/sh\nexit 0\n")
    os.chmod(_sm_bin, 0o755)
    _script = (
        "import json, os, sys; sys.path.insert(0, %r); import libpath, others, launch; "
        "others.HOME = %r; others.APPS = os.path.join(%r, 'Claude'); "
        "launch.HOME = %r; launch.DRYRUN = True; "
        "item = {'desktop': '/usr/share/applications/demo.desktop'}; "
        "ok = (others.folder('startmenu') == %r and others.command('startmenu') == %r "
        "and launch.start_pinned(item) is not None and launch.start_pin(item, True) "
        "and launch.LAUNCHED[-1] == [%r, '--pin', '/usr/share/applications/demo.desktop']); "
        "print('OK' if ok else 'FAIL')"
        % (W, _fake_home, _fake_home, _fake_home, _sm_dir, _sm_bin, _sm_bin)
    )
    _env = dict(os.environ, PATH=os.path.dirname(_sm_bin) + ":" + os.environ.get("PATH", ""),
                HOME=_fake_home, XDG_CONFIG_HOME=os.path.join(_fake_home, ".config"),
                NFUA_APPS_DIR=_usr_lib)
    _r = subprocess.run([sys.executable, "-c", _script], capture_output=True, text=True, env=_env, timeout=20)
    t.ok(_r.returncode == 0 and _r.stdout.strip().splitlines()[-1:] == ["OK"],
         "AUD-26: packaged /usr/lib/nfua/nfua-startmenu enables Pin/Unpin to Start", (_r.stdout, _r.stderr))
finally:
    shutil.rmtree(_pkg_tmp, ignore_errors=True)

for _fn in ("flyout.py", "settings.py"):
    with open(os.path.join(W, _fn), encoding="utf-8") as _fh:
        t.ok("crash.install(app, C.NAME)" in _fh.read(), "AUD-04: crash.install wired in " + _fn)

t.finish()
print("%d checks passed, %d failed" % (t.passed, t.failed))
sys.exit(0 if t.failed == 0 else 1)
