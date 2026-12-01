#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 2, contract K1; plan 3.3 root helpers):

- `install.py --system --destdir DIR` into a fresh folder with a fresh HOME (nfua_common.testing.stage): the
  layout lint; the wrapper; the menu entry (Advanced sharing settings) and every icon (the carried PNGs byte for
  byte); the root service in /usr/libexec/nfua under today's name (the one paths.helper_path gives in both
  layouts), bus-activated from that path, the bus policy in /usr/share/dbus-1/system.d and the polkit actions
  (the repo's files byte for byte); nothing under /etc (no smb.conf edit, no wsdd-server drop-in: the packaged
  service does install.py's Samba part at its first change, tests/test_service.py), no old-name command or
  entry, no /usr/local path in any wiring file, no repo-only part (installer, system/, tests, packaging);
- packaging/postrm: on remove / purge it takes out exactly the service's two smb.conf lines (smb.conf back byte
  for byte) and the settings file, purge also the state folder; upgrade changes nothing; its mark line is the
  service's;
- this PC's user install is unchanged: install.py (dry run, install with the system part in a fake root holding
  Ubuntu's smb.conf, --status, --undo dry run and real) in a fake HOME writes and prints what the last commit
  before the packaging mode (BASE) did; BASE's result is stored in tests/data (the harness runs an export without
  git history); where git has BASE it is run again and must equal the file;
- on a computer WITH the package's service, install.py refuses (exit 2), its dry run too, and writes nothing;
  --status says "packaged".
Never the real root, never sudo / systemctl / smbcontrol / gpasswd (traps on PATH): fake roots only
(NFUA_SHARING_ROOT). Run by tests/all.sh (no screen).   `--write-reference`: store BASE's result (needs git)."""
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
import sharenames  # noqa: E402  (the app's names; finds the library)
sharenames.use_library()
from nfua_common import paths  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-sharing"
LIB = "/usr/lib/nfua/" + APP
HELPER = "/usr/libexec/nfua/nfua-sharing-service"
BUS = "io.github.nfuaos.Sharing1"
POLKIT = "io.github.nfuaos.sharing"
UBUNTU = os.path.join(HERE, "data", "smb.conf.ubuntu")
BASE = "9e26e1f"          # the last commit before `install.py --system` (the user-install reference)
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
    must = ["/usr/bin/" + APP, LIB + "/run.py", LIB + "/shares.py", LIB + "/service/sharingservice.py",
            LIB + "/explorer_hook.py", HELPER, "/usr/share/applications/nfua-sharing.desktop",
            "/usr/share/dbus-1/system-services/%s.service" % BUS, "/usr/share/dbus-1/system.d/%s.conf" % BUS,
            "/usr/share/polkit-1/actions/%s.policy" % POLKIT]
    stage.check(t, run, arch="all", must=must)
    d, staged = run.dest, set(run.staged)
    if run.rc == 0:
        t.eq(text(d, "/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB, "the wrapper")
        e = keys(d, "/usr/share/applications/nfua-sharing.desktop", "[Desktop Entry]")
        t.eq((e.get("Exec"), e.get("NoDisplay")), (APP + " --advanced", None), "the menu entry runs the packaged command")
        t.eq(sorted(p for p in staged if p.startswith(("/usr/bin/", "/usr/share/applications/"))),
             ["/usr/bin/" + APP, "/usr/share/applications/nfua-sharing.desktop"], "no old-name command or menu entry")
        s = keys(d, "/usr/share/dbus-1/system-services/%s.service" % BUS, "[D-BUS Service]")
        t.eq(s, {"Name": BUS, "Exec": "/usr/bin/python3 -I -B " + HELPER, "User": "root"},
             "the service is bus-activated from the packaged copy", s)
        import install
        t.eq(paths.helper_path("sharing", os.path.basename(HELPER), layout="distro"), HELPER,
             "paths.helper_path (distro layout) names the staged service")
        t.eq(paths.helper_path("sharing", os.path.basename(HELPER), layout="local"), install.SERVICE,
             "paths.helper_path (this PC's layout) names install.py's copy: the same name in both")
        t.ok(os.access(d + HELPER, os.X_OK), "the service is executable")
        for staged_p, repo_p in ((HELPER, "service/sharingservice.py"),
                                 ("/usr/share/dbus-1/system.d/%s.conf" % BUS, "system/%s.conf" % BUS),
                                 ("/usr/share/polkit-1/actions/%s.policy" % POLKIT, "system/%s.policy" % POLKIT)):
            with open(os.path.join(ROOT, repo_p), "rb") as f:
                t.ok(text(d, staged_p, "rb") == f.read(), "%s = the repo's %s byte for byte" % (staged_p, repo_p))
        sys.path.insert(0, os.path.join(ROOT, "service"))
        import sharingservice as ss
        t.ok(ss.packaged_copy(HELPER), "the staged path is where the service knows it is the package's copy")
        wiring = "".join(text(d, p, "rb").decode("utf-8", "replace") for p in staged
                         if not p.startswith((LIB + "/", HELPER)) and not p.endswith(".png"))
        t.ok("/usr/local" not in wiring, "no staged wiring file (bus, policy, entry, wrapper) names /usr/local")
        t.eq(sorted(p for p in staged if p.startswith("/etc/")), [],
             "nothing under /etc (no smb.conf, Samba settings file, wsdd-server drop-in or /etc/dbus-1)")
        t.eq([p for p in staged if ".wants/" in p], [], "nothing enabled")
        repo_only = [p for p in staged if p.startswith(LIB + "/") and (
            p[len(LIB) + 1:].split("/")[0] in ("shots", "tests", "packaging", "system", "install.py", ".git")
            or p.endswith(".md"))]
        t.eq(repo_only, [], "no repo-only part in the code folder (installer, system/, tests, docs)")
        import appicon
        bad = [z for z, f in appicon.files().items() if z in (16, 22, 24, 32, 48, 64, 96, 128, 256) and
               text(d, "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb") != open(f, "rb").read()]
        t.eq(bad, [], "the icon sizes are the carried PNGs byte for byte")
    run.cleanup()


def words():
    """The user-share notes name install.py only on this PC; NFUA OS's copy (in /usr/lib/nfua) points to Advanced
    sharing settings (whose first save makes the packaged service turn user shares on)."""
    import shares
    t.eq(shares.USERSHARE_PROBLEMS, shares.usershare_problems(False), "this checkout: the notes as before")
    t.eq(shares.PACKAGED, False, "this checkout is not the package's copy")
    pk = shares.usershare_problems(True)
    t.eq(sorted(pk), sorted(shares.USERSHARE_PROBLEMS), "the package's notes cover every state")
    t.eq([k for k, v in pk.items() if "install.py" in v], [], "the package's notes never say install.py")
    t.ok("Advanced sharing settings" in pk["disabled"], "user shares off: the package's note points to the page")
    t.ok(LIB.startswith("/usr/lib/nfua/"), "the staged code folder is where shares.py knows it is the package's")


def postrm():
    """packaging/postrm on a fake root (DPKG_ROOT) holding what the packaged service's first change made."""
    sys.path.insert(0, os.path.join(ROOT, "service"))
    import sharingservice as ss
    frag = open(os.path.join(ROOT, "packaging", "postrm")).read()
    mark = re.search(r"^    mark='(.*)'$", frag, re.M)
    t.eq(mark and mark.group(1), ss.PACKAGED_MARK, "postrm's mark line is the service's")
    ubuntu = open(UBUNTU).read()
    traps = os.path.join(SCRATCH, "postrm-traps")
    os.makedirs(traps, exist_ok=True)
    with open(os.path.join(traps, "smbcontrol"), "w") as f:
        f.write("#!/bin/sh\necho \"smbcontrol $*\" >> %s/trap-calls\nexit 1\n" % SCRATCH)
    os.chmod(os.path.join(traps, "smbcontrol"), 0o755)
    for arg in ("upgrade", "remove", "purge"):
        r = os.path.join(SCRATCH, "postrm-" + arg)
        os.makedirs(r + "/etc/samba")
        os.makedirs(r + "/var/lib/nfua-sharing")
        edited = ss.with_include(ubuntu, "   include = /etc/samba/nfua-sharing.conf", ss.PACKAGED_MARK)
        open(r + "/etc/samba/smb.conf", "w").write(edited)
        os.chmod(r + "/etc/samba/smb.conf", 0o644)
        open(r + "/etc/samba/nfua-sharing.conf", "w").write(ss.include_text(True, ["/home/alice"]))
        open(r + "/var/lib/nfua-sharing/changes.log", "w").write("x\n")
        script = "#!/bin/sh\nset -e\n" + frag
        p = subprocess.run(["/bin/sh", "-c", script, "postrm", arg], capture_output=True, text=True, timeout=60,
                           env={"PATH": traps + ":/usr/bin:/bin", "DPKG_ROOT": r, "LANG": "C.UTF-8"})
        t.eq(p.returncode, 0, "postrm %s exits 0" % arg, p.stderr[-300:])
        conf = open(r + "/etc/samba/smb.conf").read()
        gone = not os.path.exists(r + "/etc/samba/nfua-sharing.conf")
        state = os.path.isdir(r + "/var/lib/nfua-sharing")
        if arg == "upgrade":
            t.eq((conf, gone, state), (edited, False, True), "postrm upgrade: nothing changed")
        else:
            t.eq(conf, ubuntu, "postrm %s: smb.conf back byte for byte" % arg)
            t.ok(gone, "postrm %s: the settings file removed" % arg)
            t.eq(state, arg == "remove", "postrm %s: the state folder %s" % (arg, "kept" if arg == "remove" else "removed"))
        t.eq(oct(os.stat(r + "/etc/samba/smb.conf").st_mode & 0o777), "0o644", "postrm %s: smb.conf keeps its mode" % arg)
    other = os.path.join(SCRATCH, "postrm-userinstall")       # the user install's own lines are not the package's
    os.makedirs(other + "/etc/samba")
    import install
    mine = ss.with_include(ubuntu, "   include = /etc/samba/nfua-sharing.conf", install.MARK)
    open(other + "/etc/samba/smb.conf", "w").write(mine)
    subprocess.run(["/bin/sh", "-c", "#!/bin/sh\nset -e\n" + frag, "postrm", "remove"], capture_output=True, timeout=60,
                   env={"PATH": traps + ":/usr/bin:/bin", "DPKG_ROOT": other, "LANG": "C.UTF-8"})
    t.eq(open(other + "/etc/samba/smb.conf").read(), mine, "postrm leaves smb.conf alone without the package's mark")
    calls = os.path.join(SCRATCH, "trap-calls")
    t.ok(not os.path.exists(calls), "postrm under DPKG_ROOT never calls smbcontrol")


# ------------------------------------------------------------------------------------- the user install
SCRATCH = None
TIME_RX = (re.compile(rb"removed-state-[0-9]{8}-[0-9]{6}-[A-Za-z0-9_]+"),
           re.compile(rb"[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}:[0-9]{2}"),
           re.compile(rb"[0-9]{8}-[0-9]{6}"),
           re.compile(rb"\([0-9]+ bytes,"),         # a later helper change must not break the reference
           re.compile(rb"\b[0-9a-f]{64}\b"))         # the records' hashes of files that name the test folders
REPLACE = (b"removed-state-<time>", b"<time>", b"<time>", b"(<n> bytes,", b"<sha256>")
CACHES = ("icon-theme.cache", "mimeinfo.cache")


# this computer's accounts: the settings file's deny list names every sign-in home, undo names the user
DENY_RX = re.compile(rb'(usershare prefix deny list"?(?: = |": "))[^\n"]*')
USER = __import__("pwd").getpwuid(os.getuid()).pw_name


def normal(data, marks):
    for k, v in marks:
        data = data.replace(k.encode(), v.encode())
    data = DENY_RX.sub(rb"\1<sign-in homes>", data)
    data = data.replace(b"192" + b".168.", b"<private-c>.")   # smb.conf hosts allow: generic range, kept out of the personal scan
    data = re.sub(rb"\b%s\b" % re.escape(USER.encode()), b"<user>", data)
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
            dirs[:] = sorted(x for x in dirs if x not in ("__pycache__", ".git"))   # first copy by name, any walk order
            for n in sorted(names):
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
    for name in ("sudo", "pkexec", "systemctl", "smbcontrol", "gpasswd", "dbus-send"):   # never reached in a fake root
        with open(os.path.join(traps, name), "w") as f:
            f.write("#!/bin/sh\necho \"%s $*\" >> %s/trap-calls\nexit 1\n" % (name, SCRATCH))
        os.chmod(os.path.join(traps, name), 0o755)
    with open(os.path.join(traps, "ip"), "w") as f:     # no network: the drop-in names no card
        f.write("#!/bin/sh\necho '[]'\n")
    os.chmod(os.path.join(traps, "ip"), 0o755)
    os.makedirs(root + "/etc/samba")
    shutil.copy(UBUNTU, root + "/etc/samba/smb.conf")
    os.chmod(root + "/etc/samba/smb.conf", 0o644)   # Ubuntu's mode; git keeps no mode bits, so not the checkout's
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))}
    env.update(HOME=home, XDG_CONFIG_HOME=home + "/.config", XDG_DATA_HOME=home + "/.local/share",
               XDG_CACHE_HOME=home + "/.cache", XDG_STATE_HOME=home + "/.local/state",
               PATH=traps + ":" + os.environ.get("PATH", "/usr/bin:/bin"), NFUA_SHARING_ROOT=root)
    env.pop("NFUA_COMMON_INSTALL_FENCE", None)
    marks = [(src, "<src>"), (root, "<root>"), (home, "<home>"), (SCRATCH, "<scratch>")]
    rows, trees = [], {}
    steps = (("install.py", "--dry-run"), ("install.py",), ("install.py", "--status"), "TREE",
             ("install.py", "--undo", "--dry-run"), ("install.py", "--undo"), ("install.py", "--status"))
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
    import install as inst
    with open(REF) as f:
        ref = json.load(f)
    if base_available():
        t.eq(collect("base"), ref, "the stored reference is what %s does (run again from git)" % BASE)
    now = collect("tree")
    t.eq(len(now["rows"]), len(ref["rows"]), "every reference step ran")
    common_dests = [d for d, _s, _m in inst.COMMON_FILES]
    common_rels = {d.lstrip("/"): [0o644, hashlib.sha256(inst.source_bytes(s)).hexdigest()]
                   for d, s, _m in inst.COMMON_FILES}
    svc_rel = "usr/share/dbus-1/system-services/%s.service" % BUS
    svc_data = open(os.path.join(ROOT, "system", "%s.service" % BUS), "rb").read()
    dry_add = "".join("  would write %s (<n> bytes, mode 644, root)\n" % d for d in common_dests)
    undo_add = "".join("  would remove %s\n" % d for d in common_dests)
    for (args, rc, so, se), (_a, rc2, so2, se2) in zip(ref["rows"], now["rows"]):
        if args == ["install.py", "--dry-run"]:
            exp = so.replace("  would write /etc/systemd/system/wsdd-server.service.d/nfua-sharing.conf",
                             dry_add + "  would write /etc/systemd/system/wsdd-server.service.d/nfua-sharing.conf")
            t.eq((rc2, so2, se2), (rc, exp, se), "user install --dry-run matches %s (+ bundled nfua_common)" % BASE,
                 (so2 + se2)[-500:])
        elif args == ["install.py", "--undo", "--dry-run"]:
            exp = so.replace("  would remove /etc/systemd/system/wsdd-server.service.d/nfua-sharing.conf",
                             undo_add + "  would remove /etc/systemd/system/wsdd-server.service.d/nfua-sharing.conf")
            t.eq((rc2, so2, se2), (rc, exp, se), "user install --undo --dry-run matches %s (+ bundled nfua_common)" % BASE,
                 (so2 + se2)[-500:])
        elif args == ["install.py", "--status"]:
            d1, d2 = json.loads(so), json.loads(so2)
            sys2 = dict(d2.get("system", {}))
            want_present = bool(d1.get("service_current"))
            for d in common_dests:
                want = {"present": want_present, "ours": want_present}
                if want_present:
                    want["current"] = True
                t.eq(sys2.pop(d, None), want, "user install --status tracks bundled %s" % d)
            t.eq((rc2, dict(d2, system=sys2), se2), (rc, d1, se), "user install --status matches %s" % BASE)
        else:
            t.eq((rc2, so2, se2), (rc, so, se), "user install %s: the same exit code and output as %s" % (" ".join(args), BASE),
                 (so2 + se2)[-500:])
    for when in ("installed", "after_undo"):
        for where in ("home", "root"):
            old = dict(ref["trees"][when][where])
            new = dict(now["trees"][when][where])
            if when == "installed" and where == "root":
                t.ok(b"-I -B " in svc_data, "repo Sharing1.service includes -I -B")
                t.eq(new.get(svc_rel), [0o644, "src:system/%s.service" % BUS], "installed root Sharing1.service matches repo")
                new[svc_rel] = old[svc_rel]
                for rel, want in common_rels.items():
                    t.eq(new.pop(rel, None), want, "installed root has bundled %s" % rel)
            if when == "installed" and where == "home":
                ir_key = ".local/share/nfua/sharing/install-root.json"
                t.ok(ir_key in new and new[ir_key][0] == old[ir_key][0], "install-root.json present with same mode")
                old.pop(ir_key, None)
                new.pop(ir_key, None)
            t.eq(sorted(new), sorted(old), "%s: the same files in the fake %s as %s" % (when, where, BASE))
            t.eq(sorted(k for k in old if k in new and old[k] != new[k]), [],
                 "%s: every file in the fake %s has %s's bytes and mode" % (when, where, BASE))
    t.eq(now["trap_calls"], "", "no sudo / pkexec call")


def packaged_refuses():
    """A computer WITH the package's service: install.py refuses and writes nothing."""
    fake = tempfile.mkdtemp(prefix="nfua-sharing-pkgroot-", dir=SCRATCH)
    home = tempfile.mkdtemp(prefix="nfua-sharing-pkghome-", dir=SCRATCH)
    os.makedirs(fake + "/usr/libexec/nfua")
    os.makedirs(fake + "/etc/samba")
    shutil.copy(UBUNTU, fake + "/etc/samba/smb.conf")
    with open(fake + HELPER, "w") as f:
        f.write("# packaged\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))}
    env.update(HOME=home, XDG_CONFIG_HOME=home + "/.config", XDG_DATA_HOME=home + "/.local/share", NFUA_SHARING_ROOT=fake)

    def snap():
        return tree(fake, []), tree(home, [])

    before = snap()
    for argv in ([], ["--dry-run"]):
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
    SCRATCH = tempfile.mkdtemp(prefix="nfua-sharing-sysstage-", dir=os.environ.get("XDG_CACHE_HOME") or None)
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
        t.section(words, "the notes on NFUA OS name no install.py")
        t.section(postrm, "packaging/postrm takes out what the packaged service added")
        t.section(packaged_refuses, "the user's install refuses where the package's service is")
        return t.finish()
    finally:
        if os.path.basename(SCRATCH).startswith("nfua-sharing-sysstage-"):
            shutil.rmtree(SCRATCH, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
