"""The NFUA OS channel client against a stand-in SIGNED apt repository: a throwaway GPG key, a file: repository
with Origin "NFUA OS" (dpkg-scanpackages + a clearsigned InRelease), and the REAL apt-get on a private
configuration (APT_CONFIG: own lists, cache, sources, no system keys) and a private dpkg database
(DPKG_ADMINDIR). Checks: NFUA updates land in the NFUA OS section by origin, apt refuses a repository signed by
another key (nothing offered), the section's version / message for a development install, no releases yet, a
repository without its key. Nothing is published, nothing outside the test folder is read or written by apt.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.testing.check import Checks       # noqa: E402

import fixture                                     # noqa: E402
from nfua_install import channel, names            # noqa: E402

t = Checks("channel")
W = tempfile.mkdtemp(prefix="nfua-install-chan-")
fx = fixture.build(W)
ROOT = fx.root
GNUPG = os.path.join(W, "gnupg")
APT = os.path.join(W, "apt")
REPO_DIR = os.path.join(W, "repo")
CLEAN_PATH = "/usr/bin:/bin"                        # the real apt-get / dpkg-query, not the stand-ins


def sh(argv, **kw):
    env = {"PATH": CLEAN_PATH, "HOME": fx.home, "GNUPGHOME": GNUPG, "LC_ALL": "C"}
    env.update(kw.pop("env", {}))
    return subprocess.run(argv, capture_output=True, text=True, env=env, timeout=120, **kw)


def gen_key(uid):
    r = sh(["gpg", "--batch", "--pinentry-mode", "loopback", "--passphrase", "", "--quick-gen-key", uid, "ed25519",
            "sign", "never"])
    t.eq(r.returncode, 0, "test key made: %s" % uid, r.stderr[-300:])
    return uid


def build_repo(signer):
    shutil.rmtree(REPO_DIR, ignore_errors=True)
    pool = os.path.join(REPO_DIR, "pool")
    os.makedirs(pool)
    for pkg, ver in (("nfua-shell", "1.1-1"), ("nfua-release", "1.1")):
        shutil.copy(fx.deb(pkg, ver), pool)
    bdir = os.path.join(REPO_DIR, "dists/stable/main/binary-amd64")
    os.makedirs(bdir)
    r = sh(["dpkg-scanpackages", "--multiversion", "pool", "/dev/null"], cwd=REPO_DIR)
    with open(os.path.join(bdir, "Packages"), "w") as f:
        f.write(r.stdout)
    data = open(os.path.join(bdir, "Packages"), "rb").read()
    rel = ("Origin: %s\nLabel: NFUA OS\nSuite: stable\nCodename: stable\nDate: %s\nArchitectures: amd64 all\n"
           "Components: main\nSHA256:\n %s %d main/binary-amd64/Packages\n" %
           (names.NFUA_ORIGIN, time.strftime("%a, %d %b %Y %H:%M:%S UTC", time.gmtime()),
            hashlib.sha256(data).hexdigest(), len(data)))
    with open(os.path.join(REPO_DIR, "dists/stable/Release"), "w") as f:
        f.write(rel)
    r = sh(["gpg", "--batch", "--yes", "--pinentry-mode", "loopback", "--passphrase", "", "--local-user", signer,
            "--clearsign", "-o", os.path.join(REPO_DIR, "dists/stable/InRelease"),
            os.path.join(REPO_DIR, "dists/stable/Release")])
    t.eq(r.returncode, 0, "repository signed by %s" % signer, r.stderr[-300:])


def setup_apt(trusted_uid, signed_by=True):
    shutil.rmtree(APT, ignore_errors=True)
    for d in ("etc/apt/sources.list.d", "etc/apt/trusted.gpg.d", "etc/apt/preferences.d", "etc/apt/apt.conf.d",
              "var/lib/apt/lists/partial", "var/cache/apt/archives/partial", "var/lib/dpkg/updates",
              "var/lib/dpkg/info"):
        os.makedirs(os.path.join(APT, d), exist_ok=True)
    kr = ROOT + names.NFUA_KEYRING
    os.makedirs(os.path.dirname(kr), exist_ok=True)
    with open(kr, "wb") as f:
        f.write(subprocess.run(["gpg", "--export", trusted_uid], capture_output=True,
                               env={"PATH": CLEAN_PATH, "GNUPGHOME": GNUPG}).stdout)
    src = ("Types: deb\nURIs: file:%s\nSuites: stable\nComponents: main\n%s" %
           (REPO_DIR, ("Signed-By: %s\n" % names.NFUA_KEYRING) if signed_by else ""))
    for p in (ROOT + names.NFUA_SOURCES, os.path.join(APT, "etc/apt/sources.list.d/nfuaos.sources")):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(src.replace("Signed-By: %s" % names.NFUA_KEYRING, "Signed-By: %s" % kr)
                    if p.startswith(APT) else src)
    status = ""
    for pkg, ver in (("nfua-shell", "1.0-1"), ("nfua-release", "1.0"), ("plainpkg", "3.0-1")):
        status += ("Package: %s\nStatus: install ok installed\nPriority: optional\nSection: misc\n"
                   "Installed-Size: 10\nMaintainer: T <t@example.invalid>\nArchitecture: all\nVersion: %s\n"
                   "Description: test\n test\n\n" % (pkg, ver))
    with open(os.path.join(APT, "var/lib/dpkg/status"), "w") as f:
        f.write(status)
    conf = os.path.join(APT, "apt.conf")
    with open(conf, "w") as f:
        f.write('Dir "%s/";\nDir::State::status "%s/var/lib/dpkg/status";\nDir::Etc::main "/dev/null";\n'
                'Dir::Etc::sourcelist "/dev/null";\nDir::Etc::parts "%s/etc/apt/apt.conf.d";\n'
                'Debug::NoLocking "true";\nAPT::Get::List-Cleanup "false";\nAcquire::Languages "none";\n'
                'APT::Architecture "amd64";\nAPT::Architectures { "amd64"; };\n' % (APT, APT, APT))
    return {"APT_CONFIG": conf, "DPKG_ADMINDIR": os.path.join(APT, "var/lib/dpkg")}


def updates_list(env):
    e = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
    e.update(env)
    e.update({"PATH": CLEAN_PATH, "NFUA_INSTALL_ROOT": ROOT, "HOME": fx.home, "NFUA_INSTALL_DEV_INSTALL": "0"})
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--updates", "list", "--json"],
                       capture_output=True, text=True, env=e, timeout=120)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"_out": r.stdout, "_err": r.stderr}


def apt_update(env):
    e = dict(env)
    return sh(["apt-get", "update"], env=e)


os.makedirs(GNUPG, mode=0o700)
try:
    good = gen_key("NFUA OS test signing <sign@example.invalid>")
    other = gen_key("Somebody else <else@example.invalid>")

    build_repo(good)
    env = setup_apt(good)
    r = apt_update(env)
    t.ok(r.returncode == 0 and "NFUA" not in r.stderr, "real apt-get update accepts the signed repository",
         r.stdout[-400:] + r.stderr[-400:])
    d = updates_list(env)
    nf = [s for s in d.get("sections", []) if s["id"] == "nfua"]
    ub = [s for s in d.get("sections", []) if s["id"] == "ubuntu"]
    t.eq(names.NFUA_RELEASE_PACKAGE, "nfua-release", "NFUA_RELEASE_PACKAGE is nfua-release")
    t.ok(nf and sorted(x["name"] for x in nf[0]["updates"]) == ["nfua-release", "nfua-shell"],
         "the NFUA OS section holds the repository's updates (by origin)", d)
    t.ok(ub and ub[0]["updates"] == [], "nothing NFUA in the Ubuntu section")
    if nf:
        u = [x for x in nf[0]["updates"] if x["name"] == "nfua-shell"][0]
        t.ok(u["origin"].startswith("NFUA OS:") and (u["from"], u["version"]) == ("1.0-1", "1.1-1"),
             "origin and versions as apt reports them", u)
        t.eq((nf[0]["version"], nf[0]["message"], nf[0]["read_only"]), ("1.0", "", False),
             "installed NFUA version from the release package; no message; installable")
        t.eq(nf[0]["repo"], {"configured": True, "signed": True}, "repository configured and signed")

    # a repository signed by a key the system does not trust: apt refuses it, nothing is offered
    build_repo(other)
    env = setup_apt(good)
    r = apt_update(env)
    t.ok(r.returncode != 0 or "NO_PUBKEY" in r.stdout + r.stderr or "not signed" in r.stdout + r.stderr,
         "apt-get update refuses a repository signed by another key", r.stdout[-300:] + r.stderr[-300:])
    d = updates_list(env)
    nf = [s for s in d.get("sections", []) if s["id"] == "nfua"]
    t.ok(nf and nf[0]["updates"] == [], "... and no NFUA update is offered from it", nf)

    # a sources file without Signed-By: said on the page
    build_repo(good)
    setup_apt(good, signed_by=False)
    os.environ.update({"NFUA_INSTALL_ROOT": ROOT, "NFUA_INSTALL_DEV_INSTALL": "0"})
    i = channel.info()
    t.ok(i["repo"] == {"configured": True, "signed": False} and "signing key" in i["message"],
         "a repository set up without its key: said so", i)
    # symlink / legacy keyring path /usr/share/keyrings/nfuaos.gpg is also accepted
    legacy_kr = ROOT + "/usr/share/keyrings/nfuaos.gpg"
    if not os.path.lexists(legacy_kr):
        os.symlink(os.path.basename(names.NFUA_KEYRING), legacy_kr)
    with open(ROOT + names.NFUA_SOURCES, "w") as f:
        f.write("Types: deb\nURIs: file:%s\nSuites: stable\nComponents: main\nSigned-By: /usr/share/keyrings/nfuaos.gpg\n"
                % REPO_DIR)
    i_sym = channel.info()
    t.eq(i_sym["repo"], {"configured": True, "signed": True},
         "N-01: nfuaos.gpg symlink to nfuaos-archive-keyring.gpg accepted", i_sym)
    with open(ROOT + names.NFUA_SOURCES, "w") as f:
        f.write("Types: deb\nURIs: file:%s\nSuites: stable\nComponents: main\nSigned-By: /usr/share/keyrings/other.gpg\n"
                % REPO_DIR)
    t.eq(channel.info()["repo"], {"configured": True, "signed": False},
         "N-01: unrelated keyring is not accepted as NFUA signing key")
    # no repository yet
    os.unlink(ROOT + names.NFUA_SOURCES)
    i = channel.info()
    t.eq(i["message"], channel.NONE_WORDS, "no repository: 'No NFUA releases published yet'")
    t.eq(i["read_only"], False, "an installed system (not a development one) is not read-only")
    # development install
    os.environ["NFUA_INSTALL_DEV_INSTALL"] = "1"
    i = channel.info()
    t.ok(i["message"] == channel.DEV_WORDS and i["read_only"] and i["dev_install"] and i["version"].startswith(
        "development"), "development install: read-only, updated by the coordinator", i)
    del os.environ["NFUA_INSTALL_DEV_INSTALL"]
    t.eq(channel.dev_install(), os.path.exists(os.path.join(REPO, ".git")),
         "a git checkout counts as a development install (the official run's copy has no .git)")
    # --only nfua on a development install is refused
    e = fx.env(NFUA_INSTALL_DEV_INSTALL="1", NFUA_INSTALL_BUS_ADDRESS="unix:path=%s/no-bus" % W)
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--updates", "install", "--only", "nfua",
                        "--json-progress"], capture_output=True, text=True, env=e, timeout=120)
    last = json.loads(r.stdout.splitlines()[-1]) if r.stdout.strip() else {}
    t.ok(r.returncode == 4 and last.get("kind") == "ReadOnly", "install --only nfua on a development install: "
         "refused (the coordinator updates it)", r.stdout[-300:])
finally:
    for a in (["--kill", "all"], ["--remove-socketdir"]):        # the agent and its socket folder go
        subprocess.run(["gpgconf", "--homedir", GNUPG] + a, capture_output=True,
                       env={"PATH": CLEAN_PATH, "GNUPGHOME": GNUPG})
    fixture.remove(W)
sys.exit(t.finish())
