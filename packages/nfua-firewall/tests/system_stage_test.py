#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 2, contract K1; plan 3.3 root helpers):

- `install.py --system --destdir DIR` into a fresh folder with a fresh HOME (nfua_common.testing.stage): the
  layout lint; the wrapper; both menu entries (firewall.cpl, wf.msc) and every icon (the carried PNGs byte for
  byte); the root service in /usr/libexec/nfua under today's name (the one paths.helper_path gives in both
  layouts), bus-activated from that path, the bus policy in /usr/share/dbus-1/system.d and the polkit actions
  (the repo's files byte for byte); the app's two ufw profiles in /etc/ufw/applications.d (conffiles, the repo's
  bytes) and nothing else under /etc; no /usr/local path in any wiring file; no repo-only part (installer, its
  rename steps, system/, tests, shots, packaging);
- the window finds the packaged service: model.SERVICE_COPY is /usr/libexec/nfua/nfua-firewall-service in the
  distro layout and today's /usr/local copy on this PC; the staged service equals the staged code's copy (no
  "older" note on NFUA OS);
- this PC's user install is unchanged: install.py (dry run, your part, --helper dry run and real, --status,
  --undo dry run and real) in a fake HOME and a fake root writes and prints what the last commit before the
  packaging mode (BASE) did; BASE's result is stored in tests/data (the harness runs an export without git
  history); where git has BASE it is run again and must equal the file;
- on a computer WITH the package's service, install.py --helper refuses (exit 2), its dry run too, and writes
  nothing; --status says "packaged".
Never the real root, never sudo / ufw (traps on PATH): fake roots only (NFUA_FIREWALL_ROOT). Run by
tests/all.sh (no screen).   `--write-reference`: store BASE's result (needs git)."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import wire  # noqa: E402,F401  (the library)
from nfua_common import paths  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-firewall"
LIB = "/usr/lib/nfua/" + APP
HELPER = "/usr/libexec/nfua/nfua-firewall-service"
BUS = "io.github.nfuaos.Firewall1"
POLKIT = "io.github.nfuaos.firewall"
PROFILES = ("nfua-fw-sharing", "nfua-fw-phonelink")
BASE = "eee024f"          # the last commit before `install.py --system` (the user-install reference)
REF = os.path.join(HERE, "data", "user-install-%s.json" % BASE)
t = Checks("system stage")


def text(dest, p, mode="r"):
    with open(dest + p, mode) as f:
        return f.read()


def keys(dest, p, section):
    out, inside = {}, False
    for line in text(dest, p).splitlines():
        if line.startswith("["):
            inside = line.strip() == section
        elif inside and "=" in line:
            k, v = line.split("=", 1)
            out[k] = v
    return out


def staged_layout():
    run = stage.run(os.path.join(ROOT, "install.py"))
    must = ["/usr/bin/" + APP, LIB + "/run.py", LIB + "/model.py", LIB + "/service/fwservice.py",
            LIB + "/profiles/nfua-fw-sharing", HELPER, "/usr/share/applications/nfua-firewall.desktop",
            "/usr/share/applications/nfua-firewall-advanced.desktop",
            "/usr/share/dbus-1/system-services/%s.service" % BUS, "/usr/share/dbus-1/system.d/%s.conf" % BUS,
            "/usr/share/polkit-1/actions/%s.policy" % POLKIT] + ["/etc/ufw/applications.d/" + p for p in PROFILES]
    stage.check(t, run, arch="all", must=must)
    d, staged = run.dest, set(run.staged)
    if run.rc == 0:
        t.eq(text(d, "/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB, "the wrapper")
        got = {e: keys(d, "/usr/share/applications/%s.desktop" % e, "[Desktop Entry]").get("Exec")
               for e in (APP, APP + "-advanced")}
        t.eq(got, {APP: APP, APP + "-advanced": APP + " --page advanced"}, "the menu entries run the packaged command")
        s = keys(d, "/usr/share/dbus-1/system-services/%s.service" % BUS, "[D-BUS Service]")
        t.eq(s, {"Name": BUS, "Exec": "/usr/bin/python3 -I -B " + HELPER, "User": "root"},
             "the service is bus-activated from the packaged copy", s)
        t.ok(os.access(d + HELPER, os.X_OK), "the service is executable")
        for staged_p, repo_p in [(HELPER, "service/fwservice.py"),
                                 ("/usr/share/dbus-1/system.d/%s.conf" % BUS, "system/%s.conf" % BUS),
                                 ("/usr/share/polkit-1/actions/%s.policy" % POLKIT, "system/%s.policy" % POLKIT)] + \
                [("/etc/ufw/applications.d/" + p, "profiles/" + p) for p in PROFILES]:
            with open(os.path.join(ROOT, repo_p), "rb") as f:
                t.ok(text(d, staged_p, "rb") == f.read(), "%s = the repo's %s byte for byte" % (staged_p, repo_p))
        wiring = "".join(text(d, p, "rb").decode("utf-8", "replace") for p in staged
                         if not p.startswith((LIB + "/", HELPER)) and not p.endswith(".png"))
        t.ok("/usr/local" not in wiring, "no staged wiring file (bus, policy, entries, wrapper) names /usr/local")
        t.eq(sorted(p for p in staged if p.startswith("/etc/")), ["/etc/ufw/applications.d/" + p for p in sorted(PROFILES)],
             "under /etc only the app's ufw profiles (no /etc/dbus-1)")
        t.eq([p for p in staged if ".wants/" in p], [], "nothing enabled")
        repo_only = [p for p in staged if p.startswith(LIB + "/") and (
            p[len(LIB) + 1:].split("/")[0] in ("shots", "tests", "packaging", "system", "mockups", "install.py",
                                               "rootrename.py", "retirenames.py", ".git") or p.endswith(".md"))]
        t.eq(repo_only, [], "no repo-only part in the code folder (installer, rename steps, system/, tests, docs)")
        import appicon
        bad = [z for z, f in appicon.files().items() if z in (16, 22, 24, 32, 48, 64, 96, 128, 256) and
               text(d, "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb") != open(f, "rb").read()]
        t.eq(bad, [], "the icon sizes are the carried PNGs byte for byte")
        layouts = subprocess.run([sys.executable, "-B", "-c", "import json, os, sys; sys.path.insert(0, %r); out = {}\n"
                                  "for lay in ('distro', 'local'):\n    os.environ['NFUA_HELPER_LAYOUT'] = lay\n"
                                  "    sys.modules.pop('model', None)\n    import model\n    out[lay] = model.SERVICE_COPY\n"
                                  "import install\nout['installer'] = install.SERVICE\n"
                                  "out['outdated'] = model.service_outdated(%r, %r)\nprint(json.dumps(out))"
                                  % (ROOT, d + HELPER, d + LIB + "/service/fwservice.py")],
                                 capture_output=True, text=True, timeout=60, cwd=ROOT,
                                 env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
        try:
            lay = json.loads(layouts.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            lay = {}
        t.eq(lay.get("distro"), HELPER, "the window looks for the packaged service on NFUA OS (model.SERVICE_COPY)",
             layouts.stderr[-400:])
        t.eq(lay.get("local"), lay.get("installer"), "on this PC it looks where install.py --helper puts it (unchanged)")
        t.eq(lay.get("outdated"), False, "the staged service equals the staged code's copy (no 'older' note)")
    run.cleanup()


# ------------------------------------------------------------------------------------- the user install
SCRATCH = None
TIME_RX = (re.compile(rb"removed-state-[0-9]{8}-[0-9]{6}-[A-Za-z0-9_]+"),
           re.compile(rb"[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}:[0-9]{2}"),
           re.compile(rb"[0-9]{8}-[0-9]{6}"),
           re.compile(rb"\([0-9]+ bytes,"),         # a later helper change must not break the reference
           re.compile(rb"\b[0-9a-f]{64}\b"))         # the records' hashes of files that name the test folders
REPLACE = (b"removed-state-<time>", b"<time>", b"<time>", b"(<n> bytes,", b"<sha256>")
CACHES = ("icon-theme.cache", "mimeinfo.cache")


def normal(data, marks):
    for k, v in marks:
        data = data.replace(k.encode(), v.encode())
    for rx, rep in zip(TIME_RX, REPLACE):
        data = rx.sub(rep, data)
    return data


def tree(top, marks, src=None):
    """{relative path: [mode, sha256]} of TOP's files (placeholders for the test folders and times); a file that
    is a copy of a file of SRC (the installed tree's own source) is named by that file instead of its sha, so a
    later change of the copied file (the helper, an icon) leaves the reference as it is."""
    own = {}
    if src:
        for d, dirs, names in os.walk(src):
            dirs[:] = [x for x in dirs if x not in ("__pycache__", ".git")]
            for n in names:
                with open(os.path.join(d, n), "rb") as f:
                    own.setdefault(hashlib.sha256(f.read()).hexdigest(), os.path.relpath(os.path.join(d, n), src))
    out = {}
    for d, dirs, names in os.walk(top):
        dirs[:] = sorted(x for x in dirs if x != "__pycache__")
        for n in sorted(names):
            p = os.path.join(d, n)
            rel = normal(os.path.relpath(p, top).encode(), marks).decode()
            if n in CACHES:
                out[rel] = "<cache>"
                continue
            with open(p, "rb") as f:
                raw = f.read()
            h = hashlib.sha256(raw).hexdigest()
            out[rel] = [os.lstat(p).st_mode & 0o777, "src:" + own[h] if h in own else
                        hashlib.sha256(normal(raw, marks)).hexdigest()]
    return out


def collect(kind):
    """The user install of BASE ("base", from git) or of this tree ("tree") in a fake HOME and a fake root."""
    src, home, root, traps = (os.path.join(SCRATCH, n) for n in ("src", "home", "root", "traps"))
    for x in (src, home, root, traps):
        shutil.rmtree(x, ignore_errors=True)
    if kind == "base":
        os.makedirs(src)
        arc = subprocess.run(["git", "-C", ROOT, "archive", BASE], capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", src], input=arc, check=True)
    else:                                       # this tree as it is (also the harness's export without .git)
        shutil.copytree(ROOT, src, ignore=shutil.ignore_patterns("__pycache__", ".git", "shots"))
    for x in (home, root, traps):
        os.makedirs(x)
    for name in ("sudo", "pkexec", "ufw"):      # never reached below a fake root; logged when it is
        with open(os.path.join(traps, name), "w") as f:
            f.write("#!/bin/sh\necho \"%s $*\" >> %s/trap-calls\nexit 1\n" % (name, SCRATCH))
        os.chmod(os.path.join(traps, name), 0o755)
    with open(os.path.join(traps, "ip"), "w") as f:     # no network: the first state names no interface
        f.write("#!/bin/sh\necho '[]'\n")
    os.chmod(os.path.join(traps, "ip"), 0o755)
    os.makedirs(root + "/etc/ufw/applications.d")
    with open(root + "/etc/ufw/ufw.conf", "w") as f:
        f.write("ENABLED=no\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))}
    env.update(HOME=home, XDG_CONFIG_HOME=home + "/.config", XDG_DATA_HOME=home + "/.local/share",
               XDG_CACHE_HOME=home + "/.cache", XDG_STATE_HOME=home + "/.local/state",
               PATH=traps + ":" + os.environ.get("PATH", "/usr/bin:/bin"), NFUA_FIREWALL_ROOT=root)
    env.pop("NFUA_COMMON_INSTALL_FENCE", None)
    marks = [(src, "<src>"), (root, "<root>"), (home, "<home>"), (SCRATCH, "<scratch>")]
    rows, trees = [], {}
    steps = (("install.py", "--dry-run"), ("install.py",), ("install.py", "--status"), ("install.py", "--helper", "--dry-run"),
             ("install.py", "--helper"), ("install.py", "--status"), "TREE", ("install.py", "--undo", "--dry-run"),
             ("install.py", "--undo"), ("install.py", "--status"))
    for args in steps:
        if args == "TREE":
            trees["installed"] = {"home": tree(home, marks, src), "root": tree(root, marks, src)}
            continue
        r = subprocess.run([sys.executable, "-B", os.path.join(src, args[0])] + list(args[1:]), capture_output=True,
                           env=env, timeout=180, stdin=subprocess.DEVNULL, cwd=SCRATCH)
        rows.append([list(args), r.returncode, normal(r.stdout, marks).decode("utf-8", "replace"),
                     normal(r.stderr, marks).decode("utf-8", "replace")])
    trees["after_undo"] = {"home": tree(home, marks, src), "root": tree(root, marks, src)}
    calls = os.path.join(SCRATCH, "trap-calls")
    trapped = open(calls).read() if os.path.exists(calls) else ""
    if os.path.exists(calls):
        os.remove(calls)
    return {"base": BASE, "rows": rows, "trees": trees, "trap_calls": trapped}


def base_available():
    return subprocess.run(["git", "-C", ROOT, "cat-file", "-e", BASE + "^{commit}"], capture_output=True).returncode == 0


def user_install_unchanged():
    from nfua_common import automation
    with open(REF) as f:
        ref = json.load(f)
    if base_available():
        t.eq(collect("base"), ref, "the stored reference is what %s does (run again from git)" % BASE)
    now = collect("tree")
    t.eq(len(now["rows"]), len(ref["rows"]), "every reference step ran")
    auto_dest = "/usr/local/libexec/nfua-firewall/automation.txt"
    auto_rel = auto_dest.lstrip("/")
    auto_bytes = open(automation.DATA_FILE, "rb").read()
    auto_hash = hashlib.sha256(auto_bytes).hexdigest()
    for (args, rc, so, se), (_a, rc2, so2, se2) in zip(ref["rows"], now["rows"]):
        if args == ["install.py", "--helper", "--dry-run"]:
            exp = so.replace("  would make the state folder",
                             "  would write %s (<n> bytes, mode 644, root)\n  would make the state folder"
                             % auto_dest)
            t.eq((rc2, so2, se2), (rc, exp, se), "user install --helper --dry-run matches %s (+ automation.txt)" % BASE,
                 (so2 + se2)[-500:])
        elif args == ["install.py", "--undo", "--dry-run"]:
            exp = so.replace("  would run: rmdir --ignore-fail-on-non-empty",
                             "  would run: rm -f -- <root>%s\n  would run: rmdir --ignore-fail-on-non-empty" % auto_dest)
            t.eq((rc2, so2, se2), (rc, exp, se), "user install --undo --dry-run matches %s (+ automation.txt)" % BASE,
                 (so2 + se2)[-500:])
        elif args == ["install.py", "--status"]:
            d1, d2 = json.loads(so), json.loads(so2)
            sys2 = dict(d2.get("system", {}))
            if d1.get("service_current") is not None:
                t.eq(sys2.pop(auto_dest, None), {"present": True, "ours": True, "current": True},
                     "user install --status tracks automation.txt when helper installed")
            else:
                t.eq(sys2.pop(auto_dest, None), {"present": False, "ours": False},
                     "user install --status tracks automation.txt when helper absent")
            t.eq((rc2, dict(d2, system=sys2), se2), (rc, d1, se), "user install --status matches %s" % BASE)
        else:
            t.eq((rc2, so2, se2), (rc, so, se), "user install %s: the same exit code and output as %s" % (" ".join(args), BASE),
                 (so2 + se2)[-500:])
    for when in ("installed", "after_undo"):
        for where in ("home", "root"):
            old = dict(ref["trees"][when][where])
            new = dict(now["trees"][when][where])
            if when == "installed" and where == "root":
                t.eq(new.pop(auto_rel, None), [0o644, auto_hash],
                     "installed root has automation.txt matching library data")
            if when == "installed" and where == "home":
                ir_key = ".local/share/nfua/firewall/install-root.json"
                t.ok(ir_key in new and new[ir_key][0] == old[ir_key][0], "install-root.json present with same mode")
                old.pop(ir_key, None)
                new.pop(ir_key, None)
            t.eq(sorted(new), sorted(old), "%s: the same files in the fake %s as %s" % (when, where, BASE))
            t.eq(sorted(k for k in old if k in new and old[k] != new[k]), [],
                 "%s: every file in the fake %s has %s's bytes and mode" % (when, where, BASE))
    t.eq(now["trap_calls"], "", "no sudo / pkexec call")


def packaged_refuses():
    """A computer WITH the package's service: install.py --helper refuses and writes nothing."""
    fake = tempfile.mkdtemp(prefix="nfua-firewall-pkgroot-", dir=SCRATCH)
    home = tempfile.mkdtemp(prefix="nfua-firewall-pkghome-", dir=SCRATCH)
    os.makedirs(fake + "/usr/libexec/nfua")
    os.makedirs(fake + "/etc/ufw")
    with open(fake + "/etc/ufw/ufw.conf", "w") as f:
        f.write("ENABLED=no\n")
    with open(fake + HELPER, "w") as f:
        f.write("# packaged\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))}
    env.update(HOME=home, XDG_CONFIG_HOME=home + "/.config", XDG_DATA_HOME=home + "/.local/share", NFUA_FIREWALL_ROOT=fake)

    def snap():
        return tree(fake, []), tree(home, [])

    before = snap()
    for argv in (["--helper"], ["--helper", "--dry-run"]):
        p = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "install.py")] + argv, env=env, capture_output=True,
                           text=True, timeout=120, stdin=subprocess.DEVNULL)
        t.ok(p.returncode == 2 and "already has its root service" in p.stderr,
             "with the package's service: install.py %s refuses (exit 2)" % " ".join(argv), (p.returncode, p.stdout, p.stderr))
    t.eq(snap(), before, "the refusals wrote nothing (fake root, HOME)")
    p = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "install.py"), "--status"], env=env,
                       capture_output=True, text=True, timeout=120)
    try:
        st = json.loads(p.stdout)
    except ValueError:
        st = {}
    t.eq(st.get("packaged"), HELPER, "--status names the package's service", p.stdout[-300:])


def main():
    global SCRATCH
    SCRATCH = tempfile.mkdtemp(prefix="nfua-firewall-sysstage-", dir=os.environ.get("XDG_CACHE_HOME") or None)
    try:
        if sys.argv[1:] == ["--write-reference"]:
            os.makedirs(os.path.dirname(REF), exist_ok=True)
            with open(REF, "w") as f:
                json.dump(collect("base"), f, indent=1, sort_keys=True)
                f.write("\n")
            print("wrote", REF)
            return 0
        t.section(staged_layout, "the package's staged layout")
        t.section(user_install_unchanged, "this PC's user install is unchanged (against %s)" % BASE)
        t.section(packaged_refuses, "the user's service install refuses where the package's service is")
        return t.finish()
    finally:
        if os.path.basename(SCRATCH).startswith("nfua-firewall-sysstage-"):
            shutil.rmtree(SCRATCH, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
