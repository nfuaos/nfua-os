"""Wave B1: app profiles that carried other products' names get generic names; the rules that used
them follow (fwservice.rename_apps / rename_app_lines), against REAL ufw in the unshare sandbox.
The old names appear here only as the data being migrated (tests/legacy-profiles)."""

import glob
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "service"))
sys.path.insert(0, ROOT)
import wire                                            # noqa: E402,F401  (finds the library)
from nfua_common.testing.check import Checks          # noqa: E402

import fwservice as fs                                 # noqa: E402
import sandbox                                         # noqa: E402

t = Checks("app rename")
OLD = dict(fs.APP_RENAMES)                             # old name -> new name
OLD_T, OLD_S, OLD_L = [o for o, _n in fs.APP_RENAMES]
NEW_T, NEW_S, NEW_L = [n for _o, n in fs.APP_RENAMES]


def lines_unit():
    e = lambda s: s.replace(" ", "%20")                # noqa: E731
    hx = lambda s: s.encode().hex()                    # noqa: E731
    text = "\n".join([
        "*filter", "### RULES ###",
        "### tuple ### allow tcp 51413 0.0.0.0/0 any 0.0.0.0/0 %s - in_enp1s0 comment=%s" % (e(OLD_T), hx(OLD_T)),
        "-A ufw-user-input -i enp1s0 -p tcp --dport 51413 -j ACCEPT -m comment --comment 'dapp_%s'" % e(OLD_T),
        "### tuple ### allow udp 27036 0.0.0.0/0 any 10.1.2.0/24 %s - in comment=%s" % (e(OLD_L), hx("my own words")),
        "-A ufw-user-input -p udp --dport 27036 -s 10.1.2.0/24 -j ACCEPT -m comment --comment 'dapp_%s'" % e(OLD_L),
        "### tuple ### allow any any 0.0.0.0/0 27036 10.1.2.0/24 - %s in" % e(OLD_L),
        "-A ufw-user-input -s 10.1.2.0/24 --sport 27036 -j ACCEPT -m comment --comment 'sapp_%s'" % e(OLD_L),
        "### tuple ### allow tcp 22 0.0.0.0/0 any 0.0.0.0/0 in",
        "-A ufw-user-input -p tcp --dport 22 -j ACCEPT",
        "### tuple ### allow tcp 80 0.0.0.0/0 any 0.0.0.0/0 Other%20App - in comment=" + hx(OLD_T),
        "### END RULES ###", ""])
    out, n = fs.rename_app_lines(text, OLD, dict(fs.TITLE_RENAMES))
    want = "\n".join([
        "*filter", "### RULES ###",
        "### tuple ### allow tcp 51413 0.0.0.0/0 any 0.0.0.0/0 %s - in_enp1s0 comment=%s" % (e(NEW_T), hx(NEW_T)),
        "-A ufw-user-input -i enp1s0 -p tcp --dport 51413 -j ACCEPT -m comment --comment 'dapp_%s'" % e(NEW_T),
        "### tuple ### allow udp 27036 0.0.0.0/0 any 10.1.2.0/24 %s - in comment=%s" % (e(NEW_L), hx("my own words")),
        "-A ufw-user-input -p udp --dport 27036 -s 10.1.2.0/24 -j ACCEPT -m comment --comment 'dapp_%s'" % e(NEW_L),
        "### tuple ### allow any any 0.0.0.0/0 27036 10.1.2.0/24 - %s in" % e(NEW_L),
        "-A ufw-user-input -s 10.1.2.0/24 --sport 27036 -j ACCEPT -m comment --comment 'sapp_%s'" % e(NEW_L),
        "### tuple ### allow tcp 22 0.0.0.0/0 any 0.0.0.0/0 in",
        "-A ufw-user-input -p tcp --dport 22 -j ACCEPT",
        "### tuple ### allow tcp 80 0.0.0.0/0 any 0.0.0.0/0 Other%20App - in comment=" + hx(OLD_T),
        "### END RULES ###", ""])
    t.eq(out, want, "rename_app_lines: dapp / sapp fields, the comment when it is the old name, ufw's dapp_ / sapp_ "
         "comments; another app's rule (even with that comment) and every other byte unchanged")
    t.eq(n, 3, "three tuples renamed")
    t.eq(fs.rename_app_lines(out, OLD), (out, 0), "a second pass changes nothing")
    t.ok(all(o in fs.LAN_ONLY for o, nw in fs.APP_RENAMES if nw in fs.LAN_ONLY) and NEW_T not in fs.LAN_ONLY,
         "LAN-only: the new game store names, and their old names while a profile still has them; not the torrent client")


def tuples(paths):
    out = []
    for n in ("user.rules", "user6.rules"):
        with open(os.path.join(paths.etc_ufw, n)) as f:
            out += [x for x in f.read().splitlines() if x.startswith("### tuple ###")]
    return out


def read(paths, n):
    with open(os.path.join(paths.etc_ufw, n), "rb") as f:
        return f.read()


def live():
    work = tempfile.mkdtemp(prefix="nfua-fw-rename-", dir=os.environ.get("W") or None)
    sb = sandbox.Sandbox(work, profiles=False)
    sandbox.fake_ifaces(work)
    paths = sb.paths()
    for f in glob.glob(os.path.join(ROOT, "profiles", "nfua-fw-*")):
        shutil.copy(f, paths.apps_dir)
    # this PC before the rename: the old profiles under their installed names, rules that use them
    shutil.copy(os.path.join(HERE, "legacy-profiles", "win10fw-qbittorrent"), os.path.join(paths.apps_dir, "nfua-fw-qbittorrent"))
    shutil.copy(os.path.join(HERE, "legacy-profiles", "win10fw-steam"), os.path.join(paths.apps_dir, "nfua-fw-steam"))
    fails = set()

    def runner(argv):
        if any(a in fails for a in argv):
            return 1, "", "ERROR: stand-in failure of %s" % " ".join(argv[1:])
        return sb.run(argv)
    fw = fs.Firewall(paths, runner=runner, subnets=lambda: {"enp1s0": ["10.1.2.0/24"]})
    try:
        fw.set_network_category("enp1s0", "private")
        fw.set_allowed_app("app:" + OLD_T, True, False)
        fw.set_allowed_app("app:" + OLD_L, True, False)
        sb.run(["/usr/sbin/ufw", "deny", "from", "10.1.2.99", "to", "any", "app", OLD_T])     # made with the ufw command
        sb.run(["/usr/sbin/ufw", "allow", "22/tcp"])
        rc, out, err = sb.run(["/usr/sbin/ufw", "--force", "enable"])
        t.eq(rc, 0, "ufw on (sandbox)", err[-300:])
        before = {n: read(paths, n) for n in ("user.rules", "user6.rules")}
        with open(paths.state_file, "rb") as f:
            state_before = f.read()
        t.ok(any(OLD_T.replace(" ", "%20") + " - in_enp1s0" in x for x in tuples(paths)), "the old-name rules are there")

        t.eq(fw.rename_apps(), [], "the new profiles are not installed yet: nothing renamed")
        t.ok(all(read(paths, n) == b for n, b in before.items()), "... and ufw's files untouched")

        for f in glob.glob(os.path.join(HERE, "app-profiles", "nfua-fw-*")):          # install.py's new files
            shutil.copy(f, paths.apps_dir)
        dry = fw.rename_apps(dry=True)
        t.ok(any("%s -> %s" % (OLD_T, NEW_T) in x for x in dry) and any("user.rules" in x for x in dry)
             and any("state.json: 2 rule(s)" in x for x in dry), "dry run says what it would rename", dry)
        t.ok(all(read(paths, n) == b for n, b in before.items()), "dry run: ufw's files untouched")
        with open(paths.state_file, "rb") as f:
            t.eq(f.read(), state_before, "dry run: state.json untouched")

        said = fw.rename_apps()
        t.ok(said and any(x.startswith("backup: ") for x in said), "renamed, with a backup first", said)
        for n, b in before.items():
            want, _c = fs.rename_app_lines(b.decode(), dict(fs.APP_RENAMES), dict(fs.TITLE_RENAMES))
            t.eq(read(paths, n).decode(), want, "%s: exactly the old file with the names renamed (order, ports, "
                 "interfaces, addresses kept)" % n)
        tp = tuples(paths)
        t.ok(not any(o.replace(" ", "%20") in x for x in tp for o in OLD), "no rule uses an old name", tp)
        rc, out, _e = sb.run(["/usr/sbin/ufw", "status"])
        t.ok("%s on enp1s0" % NEW_T in out and "%s on enp1s0" % NEW_L in out and "# %s" % NEW_T in out and
             not any(o in out for o in list(OLD) + [o for o, _n in fs.TITLE_RENAMES]),
             "ufw status (reloaded, still on): the generic names, the comments (the rule names) too", out)
        t.ok("Status: active" in out, "ufw still on")
        st = fw.state()
        mine = {r["name"]: r for r in st["rules"] if not r["id"].startswith("ufw-")}
        t.ok(NEW_T in mine and mine[NEW_T]["app"] == NEW_T and mine[NEW_T]["status"] == "active" and
             mine[NEW_T]["group"] == "Allowed apps", "state.json: the rule is renamed and still this app's own", sorted(mine))
        lan = [r for r in mine.values() if r.get("app") == NEW_L]
        t.ok(len(lan) == 1 and lan[0]["remote_addresses"] == ["10.1.2.0/24"] and lan[0]["status"] == "active" and
             lan[0]["name"] == dict(fs.TITLE_RENAMES)[[o for o, _n in fs.TITLE_RENAMES][0]],
             "the LAN-only rule keeps its subnet; its name (the old profile title) is the new title", lan)
        foreign = [r for r in st["rules"] if r["id"].startswith("ufw-") and r.get("app")]
        t.ok(len(foreign) == 1 and foreign[0]["app"] == NEW_T and foreign[0]["action"] == "deny",
             "the rule made with the ufw command is renamed too (still a deny, still first)", foreign)
        t.ok(os.path.isdir(paths.backups) and [f for f in os.listdir(paths.backups) if "before-app-rename" in f],
             "the export backup is in backups/")
        t.eq(fw.rename_apps(), [], "a second run renames nothing")

        # install.py then removes the old files: the window still manages the rules by the new names
        for n in ("nfua-fw-qbittorrent", "nfua-fw-steam"):
            os.unlink(os.path.join(paths.apps_dir, n))
        fw.update_app_profile(NEW_T, "52146/tcp|52146/udp")
        t.ok(any("allow tcp 52146 0.0.0.0/0 any 0.0.0.0/0 %s - in_enp1s0" % NEW_T.replace(" ", "%20") in x
                 for x in tuples(paths)), "ufw app update on the new name moves its rules to the new port")
        fw.set_allowed_app("app:" + NEW_T, False, False)
        t.ok(not any(NEW_T.replace(" ", "%20") + " - in_enp1s0" in x for x in tuples(paths)),
             "Allowed apps: unticking the renamed app removes its rule")
        fw.set_allowed_app("app:" + NEW_T, True, False)
        t.ok(any(NEW_T.replace(" ", "%20") + " - in_enp1s0" in x for x in tuples(paths)), "... and ticking it adds it again")

        # a failing step puts everything back: old names again, a reload that fails
        shutil.copy(os.path.join(HERE, "legacy-profiles", "win10fw-qbittorrent"), os.path.join(paths.apps_dir, "nfua-fw-qbittorrent"))
        sb.run(["/usr/sbin/ufw", "allow", "in", "on", "enp2s0", "to", "any", "app", OLD_T])
        snap = {n: read(paths, n) for n in ("user.rules", "user6.rules")}
        with open(paths.state_file, "rb") as f:
            state_snap = f.read()
        fails.add("reload")
        t.raises(fs.Failed, fw.rename_apps, "a failing ufw reload: the rename fails ...")
        fails.discard("reload")
        t.ok(all(read(paths, n) == b for n, b in snap.items()), "... and ufw's files are back byte for byte")
        with open(paths.state_file, "rb") as f:
            t.eq(f.read(), state_snap, "... state.json too")
        t.ok(fw.rename_apps() and not any(OLD_T.replace(" ", "%20") in x for x in tuples(paths)), "then it renames fine")

        # the service's command line as install.py runs it, on a fake root (no ufw program there)
        fake = tempfile.mkdtemp(prefix="nfua-fw-fakeroot-", dir=os.environ.get("W") or None)
        os.makedirs(os.path.join(fake, "etc/ufw/applications.d"))
        os.makedirs(os.path.join(fake, "var/lib/nfua-firewall"))
        with open(os.path.join(fake, "etc/ufw/ufw.conf"), "w") as f:
            f.write("ENABLED=no\n")
        for n, b in before.items():
            with open(os.path.join(fake, "etc/ufw", n), "wb") as f:
                f.write(b)
        with open(os.path.join(fake, "var/lib/nfua-firewall/state.json"), "wb") as f:
            f.write(state_before)
        for f in glob.glob(os.path.join(HERE, "app-profiles", "nfua-fw-*")):
            shutil.copy(f, os.path.join(fake, "etc/ufw/applications.d"))
        import subprocess
        svc = os.path.join(ROOT, "service", "fwservice.py")
        r = subprocess.run([sys.executable, "-I", svc, "--rename-apps", "--dry-run", "--root", fake], capture_output=True, text=True)
        t.ok(r.returncode == 0 and "would rename" in r.stdout and read_f(fake, "etc/ufw/user.rules") == before["user.rules"],
             "service --rename-apps --dry-run --root: says it, changes nothing", r.stdout + r.stderr)
        r = subprocess.run([sys.executable, "-I", svc, "--rename-apps", "--root", fake], capture_output=True, text=True)
        t.ok(r.returncode == 0 and OLD_T.encode() not in read_f(fake, "etc/ufw/user.rules").replace(
            OLD_T.encode().hex().encode(), b""), "service --rename-apps --root: the fake root's rules renamed", r.stdout + r.stderr)
        d = json.loads(read_f(fake, "var/lib/nfua-firewall/state.json"))
        t.ok(all(x.get("app") not in OLD for x in d["rules"].values()) and
             any(x.get("app") == NEW_T for x in d["rules"].values()), "... and its state.json")
        r = subprocess.run([sys.executable, "-I", svc, "--rename-apps", "--root", "/"], capture_output=True, text=True)
        t.ok(r.returncode == 2, "--root / is refused (only a fake root)", r.stderr)
        if os.geteuid() != 0:
            r = subprocess.run([sys.executable, "-I", svc, "--rename-apps"], capture_output=True, text=True)
            t.ok(r.returncode == 2 and "runs as root" in r.stderr, "the real run needs root (refused as a user)", r.stderr)
    finally:
        sb.close()


def read_f(root, rel):
    with open(os.path.join(root, rel), "rb") as f:
        return f.read()


before_host = sandbox.host_checks()
for fn in (lines_unit, live):
    t.section(fn)
t.eq(sandbox.host_checks(), before_host, "host untouched: /etc/ufw, the real install, sysctls, netns")
sys.exit(t.finish())
