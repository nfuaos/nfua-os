"""shares.py with the real `net usershare` against a private smb.conf: reading Samba's settings,
making / changing / removing shares, names, ACLs, the safety rules, the write gate, guest flags,
unit states (stand-in systemctl) and the read-only command line. No screen."""

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
import sharenames                                      # noqa: E402
sharenames.use_library()
from nfua_common.testing.check import Checks          # noqa: E402

import fixture                                         # noqa: E402

t = Checks("shares")
work = tempfile.mkdtemp(prefix="nfsh-shares-", dir=os.environ.get("W") or None)
HOME = os.path.join(work, "home")
os.makedirs(HOME, exist_ok=True)
os.environ["HOME"] = HOME
os.environ["XDG_DATA_HOME"] = os.path.join(HOME, ".local", "share")
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    del os.environ[k]
env = fixture.setup(work)
fixture.apply(env)
import shares as S                                     # noqa: E402

ME = S.me()
ME_SID = S.sid_of_user(ME)


def mk(*parts):
    p = os.path.join(HOME, *parts)
    os.makedirs(p, exist_ok=True)
    return p


def conf_reading():
    c = S.Conf()
    t.ok(c.exists, "private smb.conf found")
    t.eq(c.usershare_dir, os.path.join(work, "usershares"), "usershare path from the private conf")
    t.eq((c.max_shares, c.allow_guests, c.map_to_guest), (100, False, "never"),
         "include file values win over Ubuntu's (end of [global])")
    t.ok(c.password_protected, "password protected sharing = on")
    t.ok("printers" in c.sections and "print$" in c.sections, "share sections of smb.conf", c.sections)
    t.ok(any(d.endswith("/.ssh") for d in c.deny_list), "prefix deny list has ~/.ssh", c.deny_list)
    t.eq(S.usershare_dir_state(c), "ok", "usershares usable")
    real = S.Conf(os.path.join(HERE, "data", "smb.conf.ubuntu"))
    t.eq((real.max_shares, real.allow_guests, real.map_to_guest), (0, True, "bad user"),
         "Ubuntu's packaged smb.conf: user shares OFF (max 0), guests yes, bad user")
    t.eq(S.usershare_dir_state(real), "disabled" if os.path.isdir("/var/lib/samba/usershares") else "missing",
         "packaged conf: user shares disabled (or the folder missing without samba)")
    # continuation lines and comments
    p = os.path.join(work, "cont.conf")
    open(p, "w").write("[global]\n ; usershare max shares = 5\n usershare max \\\n shares = 7\n[x]\n path=/tmp\n")
    t.eq(S.Conf(p).max_shares, 7, "continuation line read, ; comment skipped")


def names():
    t.eq(S.name_problem("Documents"), None, "plain name ok")
    t.ok(S.name_problem("a/b") is not None, "slash refused")
    t.ok(S.name_problem("a:b") is not None, "colon refused")
    t.ok(S.name_problem("print$") is not None, "print$ reserved")
    t.ok(S.name_problem("PRINTERS") is not None, "smb.conf section names taken (any case)")
    t.ok(S.name_problem("x" * 81) is not None, "81 characters refused")
    t.ok(S.name_problem(" lead") is not None, "leading space refused")
    t.eq(S.clean_name('My "Stuff": 1/2'), "My Stuff 12", "forbidden characters dropped from a folder name")
    t.eq(S.unique_name(mk("Фото")), "Фото", "Ukrainian folder name kept")


def make_and_change():
    docs = mk("Documents")
    S.add_share("Documents", docs, [(ME_SID, "F"), (S.EVERYONE, "R")], comment="My docs")
    sh = S.shares_for(docs)
    t.eq(len(sh), 1, "share made with the real net usershare")
    s = sh[0]
    t.eq((s.name, s.path, s.comment, s.guest_ok), ("Documents", docs, "My docs", False), "share fields read back")
    t.eq(s.acl, [(ME_SID, "F"), (S.EVERYONE, "R")], "ACL stored as SIDs")
    t.eq(S.network_path("Documents"), "\\\\EXAMPLE-PC\\Documents", "network path")
    t.eq(S.unique_name(mk("Documents")), "Documents2", "next share of the same name gets 2")
    t.raises(S.Refused, lambda: S.add_share("documents", mk("Other"), [(ME_SID, "F")]),
             "a taken name (other case) is refused")
    S.add_share("Documents", docs, [(S.EVERYONE, "D"), (ME_SID, "F")], comment="changed", replace=True)
    s = S.shares_for(docs)[0]
    t.eq((s.comment, s.acl), ("changed", [(S.EVERYONE, "D"), (ME_SID, "F")]), "replace changes the share; deny first")
    raw = open(s.file).read()
    t.ok(("usershare_acl=S-1-1-0:d,%s:f" % ME_SID).lower() in raw.lower(), "file on disk: deny first", raw)
    S.add_share("Docs2", docs, [(ME_SID, "R")])
    t.eq(sorted(x.name for x in S.shares_for(docs)), ["Docs2", "Documents"], "two names for one folder")
    ukr = mk("Фото")
    S.add_share("Фото", ukr, [(ME_SID, "F")])
    t.eq([x.name for x in S.shares_for(ukr)], ["Фото"], "Ukrainian share name works with net")
    S.stop_sharing(ukr)
    t.eq(S.stop_sharing(docs), ["Docs2", "Documents"], "stop sharing removes every share of the folder")
    t.eq(S.shares_for(docs), [], "nothing left for the folder")
    t.raises(S.Refused, lambda: S.delete_share("nothere"), "delete of an unknown share refused")
    t.raises(S.Refused, lambda: S.add_share("x", mk("x"), []), "an empty ACL is refused")
    t.raises(S.Refused, lambda: S.add_share("y", mk("y"), [("S-1-1-0", "Q")]), "a bad letter is refused")
    t.raises(S.Refused, lambda: S.add_share("z", mk("z"), [("Everyone", "R")]), "names (not SIDs) refused in writes")
    t.raises(S.Refused, lambda: S.add_share("g", mk("g"), [(S.EVERYONE, "R")], guest_ok=True),
             "guest share refused while password protected sharing is on")
    log = open(os.path.join(HOME, ".local", "share", "nfua", "sharing", "changes.log")).read()
    t.ok("share Documents" in log and "stop Documents" in log and "[test]" in log, "changes logged (marked test)")


def safety():
    v = S.check_folder("/")
    t.eq(v.level, "refuse", "/ refused")
    t.eq(S.check_folder(HOME).level, "refuse", "home itself refused")
    t.eq(S.check_folder(os.path.dirname(HOME)).level, "refuse", "the folder holding home refused")
    for n in (".ssh", ".config", ".local"):
        t.eq(S.check_folder(mk(n)).level, "refuse", "~/%s refused" % n)
    t.eq(S.check_folder(mk(".config", "chrome")).level, "refuse", "a folder inside ~/.config refused")
    t.eq(S.check_folder("/etc").level, "refuse", "/etc refused")
    t.eq(S.check_folder("/usr/share").level, "refuse", "/usr/share refused")
    for n in (".gnupg", ".password-store", ".cache", "Projects", ".hidden-app"):
        v = S.check_folder(mk(n))
        t.eq(v.level, "warn", "~/%s warned" % n, v.reasons)
    saved = os.environ["NFUA_SHARING_CONFIG"]
    os.environ["NFUA_SHARING_CONFIG"] = os.path.join(work, "no-settings.json")
    t.eq(S.check_folder(mk("Projects")).level, "ok", "no warn_folders setting: ~/Projects is an ordinary folder")
    os.environ["NFUA_SHARING_CONFIG"] = saved
    mk("Backup", "old", "home", "alice", ".ssh")
    v = S.check_folder(mk("Backup", "old"))
    t.eq(v.level, "warn", "a folder holding .ssh (depth 3) is warned", v.reasons)
    t.ok(any("home/alice/.ssh" in r for r in v.reasons), "the warning names where", v.reasons)
    deep = mk("Deep", "a", "b", "c", "d", ".ssh")
    t.eq(S.check_folder(mk("Deep")).level, "ok", "deeper than 3 levels is not scanned", deep)
    big = mk("Big")
    for i in range(60):
        os.makedirs(os.path.join(big, "d%02d" % i), exist_ok=True)
    hits, complete = S.scan_sensitive(big, entries=30)
    t.eq((hits, complete), ([], False), "scan stops at its entry limit")
    v = S.check_folder(mk("Pictures"))
    t.eq((v.level, v.reasons), ("ok", []), "an ordinary folder is ok")
    t.raises(S.Refused, lambda: S.add_share("Projects", mk("Projects"), [(ME_SID, "F")]),
             "a warned folder is refused without allow_warned")
    S.add_share("ProjectsX", mk("Projects"), [(ME_SID, "F")], allow_warned=True)
    t.eq(len(S.shares_for(mk("Projects"))), 1, "a warned folder can be shared with allow_warned")
    S.stop_sharing(mk("Projects"))
    t.raises(S.Refused, lambda: S.add_share("ssh", mk(".ssh"), [(ME_SID, "F")], allow_warned=True),
             "a refused folder stays refused with allow_warned")
    v = S.check_folder("/nonexistent/x")
    t.eq(v.level, "refuse", "a missing folder refused")


def gate():
    t.eq(S.write_gate(), None, "test paths are writable")
    saved = dict(os.environ)
    try:
        del os.environ["NFUA_SHARING_SMBCONF"]
        t.ok(S.is_real(), "without the variable: the real smb.conf")
        for k, v in (("CLAUDE_TEST_MARK", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
            os.environ[k] = v
            t.ok("automation session" in (S.write_gate() or ""), "real paths + %s variable: refused" % k)
            del os.environ[k]
        os.environ["CLAUDE_TEST_MARK"] = "1"
        n_before = len(open(os.path.join(work, "net.log")).read().splitlines())
        t.raises(S.Refused, lambda: S.add_share("Real", mk("Real"), [(ME_SID, "F")]), "add_share refused (real)")
        t.raises(S.Refused, lambda: S.delete_share("Real"), "delete_share refused (real)")
        del os.environ["CLAUDE_TEST_MARK"]
        t.ok("sandbox" in (S.write_gate() or ""), "real paths inside a sandbox HOME: refused")
        os.environ["NFUA_SHARING_READONLY"] = "1"
        t.ok("Read-only" in (S.write_gate() or ""), "NFUA_SHARING_READONLY=1: refused")
        n_after = len(open(os.path.join(work, "net.log")).read().splitlines())
        t.eq(n_after, n_before, "no net call was made")
    finally:
        os.environ.clear()
        os.environ.update(saved)


def guests():
    pub = mk("Public")
    S.add_share("Public", pub, [(ME_SID, "F"), (S.EVERYONE, "F")])
    ro = mk("RO")
    S.add_share("RO", ro, [(ME_SID, "R")])
    # password protection off: the include says so, then the shares get guest_ok=y
    inc = os.environ["NFUA_SHARING_INCLUDE"]
    old = open(inc).read()
    sys.path.insert(0, os.path.join(ROOT, "service"))
    import sharingservice as ss
    open(inc, "w").write(ss.include_text(False, [HOME]))
    c = S.Conf()
    t.ok(not c.password_protected and c.map_to_guest == "bad user", "include file: protection off")
    done = S.set_guest_flags(True)
    t.eq(sorted(done), ["Public", "RO"], "every share made guest-ok")
    ro_s = S.shares_for(ro)[0]
    t.ok(ro_s.guest_ok and (S.EVERYONE, "R") in ro_s.acl, "a share without Everyone gets Everyone Read for guests",
         ro_s.acl)
    open(inc, "w").write(old)
    done = S.set_guest_flags(False)
    t.eq(sorted(done), ["Public", "RO"], "protection back on: guest_ok=n everywhere")
    t.ok(not any(s.guest_ok for s in S.read_shares()), "no guest share left")
    S.stop_sharing(pub)
    S.stop_sharing(ro)


def disabled_and_missing():
    w2 = tempfile.mkdtemp(prefix="nfsh-off-", dir=work)
    e2 = fixture.setup(w2, max_shares=False)
    saved = dict(os.environ)
    try:
        fixture.apply(e2)
        c = S.Conf()
        t.eq(S.usershare_dir_state(c), "disabled", "max shares 0 = disabled")
        t.raises(S.Refused, lambda: S.add_share("X", mk("X"), [(ME_SID, "F")]), "sharing refused while disabled")
        w3 = tempfile.mkdtemp(prefix="nfsh-miss-", dir=work)
        fixture.apply(fixture.setup(w3, usershares=False))
        t.eq(S.usershare_dir_state(), "missing", "no usershare folder = samba missing")
    finally:
        os.environ.clear()
        os.environ.update(saved)


def units_and_state():
    u = S.unit_states()
    t.eq((u["smbd"]["installed"], u["smbd"]["active"], u["wsdd"]["installed"]), (True, False, True),
         "unit states from the stand-in systemctl")
    t.eq(u["nmbd"]["installed"], False, "nmbd not there (not-found)")
    fixture.set_units(work, {"smbd.service": {"active": True, "enabled": True}})
    u = S.unit_states()
    t.eq((u["smbd"]["active"], u["smbd"]["enabled"], u["wsdd"]["installed"]), (True, True, False), "states follow")
    fixture.set_units(work, {"smbd.service": {"active": False, "enabled": False},
                             "wsdd-server.service": {"active": False, "enabled": False}})
    st = S.state()
    t.eq((st["real"], st["host"], st["addresses"], st["usershares"]), (False, "EXAMPLE-PC", ["10.0.0.11"], "ok"),
         "state(): test paths, host, address")
    t.ok(st["include"], "state(): include line seen")


def cli():
    run = os.path.join(ROOT, "run.py")
    pics = mk("Pics")
    S.add_share("Pics", pics, [(ME_SID, "F"), (S.EVERYONE, "R")])
    p = subprocess.run([sys.executable, run, "--list", "--json"], capture_output=True, text=True)
    t.eq(p.returncode, 0, "--list --json exit 0", p.stderr)
    data = json.loads(p.stdout)
    t.eq([s["name"] for s in data["shares"]], ["Pics"], "--list --json shows the share")
    t.eq([x["name"] for x in data["shares"][0]["people"]], [ME, "Everyone"], "people by name")
    p = subprocess.run([sys.executable, run, "--list"], capture_output=True, text=True)
    t.ok("\\\\EXAMPLE-PC\\Pics" in p.stdout and "Password protected sharing: on" in p.stdout, "--list text", p.stdout)
    p = subprocess.run([sys.executable, run, "--check", os.path.join(HOME, ".ssh")], capture_output=True, text=True)
    t.eq(p.returncode, 1, "--check of ~/.ssh: exit 1")
    p = subprocess.run([sys.executable, run, "--check", pics, "--json"], capture_output=True, text=True)
    t.eq((p.returncode, json.loads(p.stdout)["level"]), (0, "ok"), "--check --json of an ordinary folder")
    for bad in (["--share"], ["--list", "--x"], ["--advanced", "zzz"], ["--nope"]):
        p = subprocess.run([sys.executable, run] + bad, capture_output=True, text=True)
        t.eq(p.returncode, 2, "usage error exit 2: %s" % " ".join(bad))
    p = subprocess.run([sys.executable, run, "--share", os.path.join(HOME, "nothere")], capture_output=True, text=True)
    t.eq(p.returncode, 1, "--share of a missing folder: exit 1")
    S.stop_sharing(pics)


def names_and_migration():
    """NFUA phase 4: new env names first, the old WIN10SHARING_* read when the new one is not set;
    the settings file and folder copy (sharenames.migrate) in this sandbox HOME."""
    import sharenames as N
    t.eq(N.env("X", environ={"WIN10SHARING_X": "old"}), "old", "env: old name read when the new one is missing")
    t.eq(N.env("X", environ={"WIN10SHARING_X": "old", "NFUA_SHARING_X": "new"}), "new", "env: new name wins")
    t.eq(N.env("X", "d", environ={}), "d", "env: default")
    t.eq(sorted(N.env_items({"NFUA_SHARING_A": "1", "WIN10SHARING_B": "2", "OTHER": "3"})),
         ["NFUA_SHARING_A", "WIN10SHARING_B"], "env_items: both prefixes handed to child windows")
    saved = os.environ.pop("NFUA_SHARING_CONFIG", None)
    cfg = os.path.join(work, "cfghome")
    os.environ["XDG_CONFIG_HOME"] = cfg
    try:
        os.makedirs(os.path.join(cfg, "win10sharing"))
        with open(os.path.join(cfg, "win10sharing", "settings.json"), "w") as f:
            json.dump({"warn_folders": ["Old"]}, f)
        t.eq(S.settings_file(), os.path.join(cfg, "win10sharing", "settings.json"),
             "before the copy: the old settings file is read")
        os.environ["HOME"] = HOME
        oldp = os.path.join(cfg, "win10sharing")
        from nfua_common import paths
        r = paths.migrate(N.ID, oldp)
        t.ok(r["done"], "migrate copies the old config folder", r)
        t.eq(S.settings_file(), os.path.join(cfg, "nfua", "sharing", "settings.json"), "after the copy: the new file")
        t.eq(S.warn_folders(), ("Old",),
             "the copied setting is used", S.warn_folders())
        t.ok(os.path.isdir(oldp), "the old folder stays (a copy, never a move)")
    finally:
        os.environ.pop("XDG_CONFIG_HOME", None)
        if saved is not None:
            os.environ["NFUA_SHARING_CONFIG"] = saved


t.section(names_and_migration)
t.section(conf_reading)
t.section(names)
t.section(make_and_change)
t.section(safety)
t.section(gate)
t.section(guests)
t.section(disabled_and_missing)
t.section(units_and_state)
t.section(cli)
t.eq(fixture.trap_calls(work), [], "no trap was run (sudo, real systemctl, real net...)")
if not os.environ.get("NFUA_SHARING_KEEP"):
    __import__("shutil").rmtree(work, ignore_errors=True)
sys.exit(t.finish())
