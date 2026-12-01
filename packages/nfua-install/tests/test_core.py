"""The parts without a bus or a window: request checks, the apt command lines, the plan parser on REAL
apt-get -s outputs (tests/samples, captured on Ubuntu 26.04), package files (inspect, the helper's verified
copy), the post-change hooks, the history file."""
import hashlib
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.testing.check import Checks       # noqa: E402

import fixture                                     # noqa: E402
from nfua_install import aptplan, debfile, names   # noqa: E402

t = Checks("core")
W = tempfile.mkdtemp(prefix="nfua-install-core-")
fx = fixture.build(W)
fx.apply_env()
SAMPLES = os.path.join(HERE, "samples")


def sample(name, rc=0):
    return aptplan.parse(open(os.path.join(SAMPLES, name)).read(), rc)


def base(op, pkgs=(), **kw):
    r = {"op": op, "packages": list(pkgs), "token": "a" * 32, "accept": {"remove": [], "downgrade": []}}
    r.update(kw)
    return r


def s_requests():
    ok = names.check_request(base("install", ["obs-studio", "libfoo1:i386", "g++"]))
    t.eq(ok["packages"], ["obs-studio", "libfoo1:i386", "g++"], "package names with arch and +")
    for r, what in ((base("dist-upgrade"), "dist-upgrade"), (base("full-upgrade", ["vlc"]), "full-upgrade with names"),
                    (base("full-upgrade", accept={"remove": ["python3"], "downgrade": []}), "full-upgrade critical"),
                    (base("hold", ["x"]), "a hold"), (base("install", ["--force-yes"]), "an option"),
                    (base("install", ["a b"]), "a space"), (base("install", ["x"] * 2), "a name twice"),
                    (base("install", ["n%d" % i for i in range(501)]), "too many"),
                    (base("refresh", ["x"]), "refresh with names"), (base("remove", ["lightdm"]), "lightdm"),
                    (base("purge", ["xfwm4"]), "the window manager"), (base("remove", ["dbus"]), "dbus"),
                    (base("deb", deb="/a/b.deb", sha256="Z" * 64), "a bad checksum form"),
                    (base("install", ["x"], accept={"remove": [], "downgrade": [], "hold": []}), "accept: hold"),
                    ("text", "not an object")):
        t.raises(names.Invalid, lambda r=r: names.check_request(r), "refused: " + what)
    t.eq(names.critical(["python3:amd64", "vlc"]), ["python3:amd64"], "session-critical with an arch")


def s_commands():
    sim = aptplan.command(names.check_request(base("install", ["vlc"])), simulate=True)
    real = aptplan.command(names.check_request(base("install", ["vlc"])), simulate=False, status_fd=7)
    t.eq(sim, ["apt-get", "-s", "install", "vlc"], "simulation command line")
    t.ok("--no-remove" in real and "--yes" in real and "APT::Status-Fd=7" in real, "real run: --yes --no-remove", real)
    t.ok("Dpkg::Options::=--force-confold" in real, "the user's changed settings files are kept")
    acc = names.check_request(base("install", ["vlc"], accept={"remove": ["old"], "downgrade": ["d"]}))
    real = aptplan.command(acc, simulate=False)
    t.ok("--no-remove" not in real and "--allow-downgrades" in real, "accepted removals / downgrades", real)
    t.eq(aptplan.command(names.check_request(base("update-all")), True)[-2:], ["upgrade", "--with-new-pkgs"],
         "update all = upgrade --with-new-pkgs")
    fu_sim = aptplan.command(names.check_request(base("full-upgrade")), True)
    fu_real = aptplan.command(names.check_request(base("full-upgrade")), False)
    fu_acc = aptplan.command(names.check_request(base("full-upgrade", accept={"remove": ["old"], "downgrade": []})), False)
    t.eq(fu_sim[-1], "full-upgrade", "full-upgrade simulation command")
    t.ok("full-upgrade" in fu_real and "--no-remove" in fu_real, "guarded full-upgrade keeps --no-remove without accepted removals", fu_real)
    t.ok("full-upgrade" in fu_acc and "--no-remove" not in fu_acc, "guarded full-upgrade drops --no-remove when removal accepted", fu_acc)
    t.eq(aptplan.command(names.check_request(base("update", ["a"])), True)[-3:], ["install", "--only-upgrade", "a"],
         "update by name = install --only-upgrade")
    t.eq(aptplan.command(names.check_request(base("refresh")), False)[-1], "update", "refresh = apt-get update")
    every = []
    for op in names.OPS:
        r = base(op, ["x"] if op in names.NEEDS_PACKAGES + ("change",) else [])
        if op == "change":
            r["remove"] = ["y", "z:i386"]
        if op == "deb":
            r.update(deb="/a/b.deb", sha256="0" * 64)
        for s in (True, False):
            every += aptplan.command(names.check_request(r), s)
    t.eq([a for a in every if a in aptplan.FORBIDDEN], [], "no forbidden word in any command line")
    up = {"upgrade": [{"name": "p%d" % i} for i in range(20)], "install": [{"name": "n1"}, {"name": "n2"}]}
    t.eq(names.restore_label("update-all", up), ("Update", "Update: 22 packages"), "restore label: an update of many")
    t.eq(names.restore_label("change", {"remove": [{"name": "a"}]}, ["b"], "Driver: 595 to 615"),
         (None, "Driver: 595 to 615"), "restore label: the caller's reason")
    t.eq(names.restore_label("install", {}, ["x%d" % i for i in range(6)])[1], "Install: x0, x1, x2, x3 and 2 more",
         "restore label: a long list is cut")
    ch = aptplan.command(names.check_request(dict(base("change", ["a", "b:i386"]), remove=["c", "d:i386"])), True)
    t.eq(ch[-5:], ["install", "a", "b:i386", "c-", "d:i386-"], "change = one install with the removals as name-")
    t.ok(not any("release" in a for a in every), "nothing about a release upgrade")


def s_parser():
    p = sample("upgrade-all.txt")
    t.ok(p["ok"] and len(p["upgrade"]) == 22 and p["counts"]["upgraded"] == 22, "upgrade: 22 updates", len(p["upgrade"]))
    t.eq(p["phased"], ["distro-info", "python3-distro-info", "ubuntu-drivers-common"], "phased updates listed")
    t.ok(any(e["security"] for e in p["upgrade"]), "security updates marked")
    e = [x for x in p["upgrade"] if x["name"] == "fwupd"][0]
    t.eq((e["from"], e["version"]), ("2.1.1-1ubuntu3.1", "2.1.6-3ubuntu4~26.04.1"), "versions of a line with [] after")
    t.eq(len(p["autoremovable"]), 4, "unneeded packages")
    p = sample("remove.txt")
    t.eq([(e["name"], e["purge"]) for e in p["remove"]], [("xfce4-panel", False)], "remove")
    t.eq(aptplan.red_lines(p)[0][:2], ("remove", "xfce4-panel"), "a removal is a red line")
    p = sample("deb-downgrade.txt")
    t.eq([e["name"] for e in p["downgrade"]], ["hplip-data"], "downgrade from the DOWNGRADED section")
    t.eq(p["downgrade"][0]["origin"], "local-deb", "from a local file")
    t.eq([e["name"] for e in p["remove"]], ["hplip"], "... with the removal it causes")
    t.eq(p["upgrade"], [], "a downgrade is not an update")
    t.eq(len(aptplan.red_lines(p)), 2, "two red lines")
    p = sample("install.txt")
    t.eq([e["name"] for e in p["install"]], ["hello"], "install")
    t.eq(p["already"][0]["name"], "obs-studio", "already the newest version")
    p = sample("error.txt", 100)
    t.ok(not p["ok"] and "Unable to locate package" in p["errors"][0], "an error line")
    p = sample("remove-essential.txt", 100)
    t.ok(not p["ok"] and p["errors"], "removing libc6: apt refuses")
    p = sample("autoremove.txt")
    t.eq(aptplan.names(p["remove"]), ["qttranslations5-l10n"], "autoremove list")
    p = sample("purge-not-installed.txt")
    t.ok(p["ok"] and not p["remove"], "purge of a package that is not there: nothing")
    r = names.check_request(base("install", ["vlc"], accept={"remove": ["hplip"], "downgrade": []}))
    t.eq(aptplan.unaccepted(sample("deb-downgrade.txt"), r), {"remove": [], "downgrade": ["hplip-data"]},
         "unaccepted: the downgrade only")
    r = names.check_request(base("autoremove", accept={"remove": ["qttranslations5-l10n"], "downgrade": []}))
    t.eq(aptplan.unaccepted(sample("autoremove.txt"), r), {"remove": [], "downgrade": []}, "autoremove: exact list")
    r = names.check_request(base("autoremove", accept={"remove": ["qttranslations5-l10n", "x"], "downgrade": []}))
    t.ok(aptplan.unaccepted(sample("autoremove.txt"), r).get("autoremove_list_differs"), "a different list is noticed")


def s_simulate_standin():
    p = aptplan.simulate(names.check_request(base("install", ["editor-new"])))
    t.eq(aptplan.names(p["remove"]), ["editor-classic"], "simulation shows the removal a conflict causes")
    t.ok(p["command"][:2] == ["apt-get", "--yes"] and "--no-remove" in p["command"], "and the real command", p["command"])
    t.ok(all("-s" in c["args"] for c in fx.calls("apt-get")), "only simulations ran (-s)")


def s_debfile():
    deb = fx.deb("localtool", "1.0-1", depends="libstream0")
    info = debfile.inspect(deb)
    t.eq(info["problems"], [], "a real .deb is read")
    t.eq((info["fields"]["Package"], info["fields"]["Version"]), ("localtool", "1.0-1"), "its fields")
    t.eq(info["sha256"], hashlib.sha256(open(deb, "rb").read()).hexdigest(), "its sha256")
    bad = os.path.join(W, "fake.deb")
    open(bad, "w").write("not a package")
    t.ok(debfile.inspect(bad)["problems"], "a text file named .deb is not a package")
    t.ok(debfile.inspect(os.path.join(W, "missing.deb"))["problems"], "a missing file")
    dest = os.path.join(W, "staging")
    sha = info["sha256"]
    got = debfile.stage(deb, sha, dest, os.getuid())
    t.ok(os.path.dirname(got) == dest and open(got, "rb").read() == open(deb, "rb").read(), "staged copy")
    t.eq(oct(os.stat(dest).st_mode & 0o777), "0o700", "the staging folder is private")
    t.raises(debfile.Refused, lambda: debfile.stage(deb, "0" * 64, dest, os.getuid()), "checksum differs")
    os.symlink(deb, os.path.join(W, "l.deb"))
    t.raises(debfile.Refused, lambda: debfile.stage(os.path.join(W, "l.deb"), sha, dest, os.getuid()), "a link")
    os.makedirs(os.path.join(W, "real-dir"))
    shutil.copy(deb, os.path.join(W, "real-dir", "x.deb"))
    os.symlink(os.path.join(W, "real-dir"), os.path.join(W, "dir-link"))
    t.raises(debfile.Refused, lambda: debfile.stage(os.path.join(W, "dir-link", "x.deb"), sha, dest, os.getuid()),
             "a link in the middle of the path")
    priv = os.path.join(W, "priv.deb")
    shutil.copy(deb, priv)
    os.chmod(priv, 0o600)
    t.raises(debfile.Refused, lambda: debfile.stage(priv, sha, dest, os.getuid() + 12345),
             "not root: another caller's file is never opened (the helper cannot act as them)")
    t.raises(names.Invalid, lambda: debfile.stage("rel.deb", sha, dest, os.getuid()), "a relative path")
    debfile.unstage(dest, got)
    t.ok(not os.path.exists(got), "unstage removes the copy")


def ns_base():
    """A fresh 0755 folder every account can reach (each folder above it has o+x), for the user-namespace
    run; None when there is none."""
    for cand in (os.environ.get("TMPDIR"), "/tmp", "/var/tmp"):
        if not cand or not os.path.isdir(cand):
            continue
        cand = os.path.realpath(cand)
        parts, ok = cand, True
        while parts != "/":
            if not os.stat(parts).st_mode & 0o001:
                ok = False
                break
            parts = os.path.dirname(parts)
        if ok and cand in ("/tmp", "/var/tmp"):
            d = tempfile.mkdtemp(prefix="nfua-install-ns-", dir=cand)
            os.chmod(d, 0o755)
            return d
    return None


def s_debfile_as_caller():
    """H-05: root opens the caller's file only as the caller could. Real kernel checks inside a private user
    namespace (its root is this user, 'nobody' is a subordinate id); never real root or sudo."""
    import subprocess
    probe = subprocess.run(["unshare", "--user", "--map-auto", "--map-root-user", "--", "true"],
                           capture_output=True, text=True, timeout=30)
    t.ok(probe.returncode == 0, "a private user namespace can be made here (unshare --map-auto)", probe.stderr)
    if probe.returncode != 0:
        return
    base = ns_base()
    t.ok(base, "a folder every account can reach for the namespace run")
    if not base:
        return
    try:
        r = subprocess.run(["unshare", "--user", "--map-auto", "--map-root-user", "--", sys.executable, "-I",
                            os.path.join(HERE, "ns_stage.py"), base], capture_output=True, text=True, timeout=120)
        try:
            rows = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            rows = []
        t.ok(rows, "the namespace run answered", (r.returncode, r.stdout[-300:], r.stderr[-500:]))
        for name, ok, detail in rows:
            t.ok(ok, "as the caller: " + name, detail)
        t.ok(len(rows) >= 12, "every namespace case ran (%d)" % len(rows))
    finally:
        if os.path.basename(base).startswith("nfua-install-ns-") and os.path.dirname(base) in ("/tmp", "/var/tmp"):
            shutil.rmtree(base, ignore_errors=True)


def s_hooks():
    from nfua_install import hooks
    t.ok(hooks.check_patches() and hooks.check_patches().startswith(fixture.STANDINS), "the stand-in check-patches is found")
    d = hooks.folder()
    t.ok(d.startswith(fx.home), "hook folder in the throwaway HOME", d)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "10-hello"), "w") as f:
        f.write("#!/bin/sh\necho hello from a hook\n")
    os.chmod(os.path.join(d, "10-hello"), 0o755)
    open(os.path.join(d, "20-not-executable"), "w").write("#!/bin/sh\necho no\n")
    os.symlink("/bin/true", os.path.join(d, "30-link-out"))
    t.eq([x[0] for x in hooks.planned()], ["check-patches", "10-hello"], "check-patches, then the folder (no links out)")
    res = hooks.run_all()
    t.eq([(r["name"], r["rc"]) for r in res], [("check-patches", 0), ("10-hello", 0)], "hooks run")
    t.ok("hello from a hook" in res[1]["output"], "their output is kept")
    fx.set(patches="overwritten")
    r = hooks.run_all()[0]
    t.eq(r["rc"], 1, "check-patches says a patch needs fixing")
    t.eq(hooks.fix_patches()["rc"], 0, "Fix patches runs check-patches --fix")
    t.eq(fx.world()["patches"], "ok", "... which fixed it (stand-in)")
    fx.set(patches="overwritten", patches_fix="needs-password")
    r = hooks.fix_patches()
    t.ok(r["rc"] == 1 and "terminal" in (r.get("needs_terminal") or ""),
         "X1: check-patches --fix whose sudo -n wants a password: the result says it needs a terminal", r)
    fx.set(patches="ok", patches_fix=None)


def s_history():
    from nfua_install import history
    t.ok(history.path().startswith(fx.home), "history in the throwaway HOME")
    history.add("install", ["vlc"], {"ok": True, "rc": 0})
    history.add("update-all", [], {"ok": False, "rc": 100})
    rows = history.read()
    t.eq([(r["op"], r["ok"]) for r in rows], [("install", True), ("update-all", False)], "history rows")


def s_m186_lists_and_missing_candidate():
    from nfua_install import aptplan, aptread
    fx.reset()
    t.eq(aptread.lists_empty(), False, "M-186: lists_empty is False when standin_Packages exists")
    lists_dir = os.path.join(fx.root, "var", "lib", "apt", "lists")
    os.remove(os.path.join(lists_dir, "standin_Packages"))
    t.eq(aptread.lists_empty(), True, "M-186: lists_empty is True when no *_Packages* index exists")
    open(os.path.join(lists_dir, "lock"), "w").close()
    open(os.path.join(lists_dir, "example_InRelease"), "w").close()
    t.eq(aptread.lists_empty(), True, "M-186: lock/InRelease files alone still count as empty lists")
    open(os.path.join(lists_dir, "example_Packages"), "w").close()
    t.eq(aptread.lists_empty(), False, "M-186: *_Packages file marks lists populated")
    t.eq(aptplan.has_missing_candidate({"ok": False, "errors": ["Package 'obs-studio' has no installation candidate"]}),
         True, "M-186: detects 'has no installation candidate'")
    t.eq(aptplan.has_missing_candidate({"ok": False, "errors": ["Unable to locate package gamemode"]}),
         True, "M-186: detects 'Unable to locate package'")
    t.eq(aptplan.has_missing_candidate({"ok": False, "errors": ["Broken packages"]}),
         False, "M-186: ignores unrelated apt errors")
    t.eq(aptplan.has_missing_candidate({"ok": True, "errors": []}),
         False, "M-186: False when plan is ok")
    fx.reset()


for name, fn in list(globals().items()):
    if name.startswith("s_"):
        t.section(fn, name)
fixture.remove(W)
sys.exit(t.finish())
