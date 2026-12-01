"""A real, private smbd and smbclient prove that what the sharing app writes really works.

Run inside a private user + network namespace (all.sh does this):
    prlimit --core=1 unshare --net --map-root-user --map-auto --setgroups allow python3 tests/smbd_test.py
The namespace has only its own loopback; this user is root there, so smbd can switch users. The
sandbox lives in a short /tmp folder (Samba's socket paths must fit 108 bytes), with its own
smb.conf, passdb, usershare folder and logs. Never the real smbd, smb.conf, usershares or passdb.
smbd makes its own session and is ended by its process group id at the end; its RPC helpers
(samba-dcerpcd, rpcd_*) are found by our private config path and ended by pid."""

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "service"))
import sharenames                                      # noqa: E402
sharenames.use_library()
from nfua_common.testing.check import Checks          # noqa: E402

t = Checks("smbd")
if not os.path.exists("/usr/sbin/smbd"):
    print("SKIP smbd: samba is not installed")
    sys.exit(0)
if os.getuid() != 0 or open("/proc/self/uid_map").read().split()[:2] == ["0", "0"]:
    print("smbd_test.py: run me inside `unshare --net --map-root-user --map-auto --setgroups allow`", file=sys.stderr)
    sys.exit(2)
p = subprocess.run(["ip", "-o", "link"], capture_output=True, text=True)
if [l for l in p.stdout.splitlines() if ": lo:" not in l]:
    print("smbd_test.py: refused, this network namespace has more than loopback", file=sys.stderr)
    sys.exit(2)
subprocess.run(["ip", "link", "set", "lo", "up"], check=True)

import fixture                                         # noqa: E402
import sharingservice as ss                            # noqa: E402

W = tempfile.mkdtemp(prefix="nfsh-", dir="/tmp")
os.chmod(W, 0o755)
HOME = os.path.join(W, "home")
os.makedirs(HOME)
os.chmod(HOME, 0o755)
os.environ["HOME"] = HOME
os.environ["XDG_DATA_HOME"] = os.path.join(HOME, ".local", "share")
PW = "Test-Only-pw1"
extra = ("   smb ports = 445\n   passdb backend = tdbsam:%s/private/passdb.tdb\n"
         "   server role = standalone server\n" % W)
env = fixture.setup(W)
conf = fixture.make_conf(W, True, True, extra)        # same sandbox, with the smbd lines
fr = os.path.join(W, "root", "etc/samba")
shutil.copy2(os.path.join(W, "nfua-sharing.conf"), os.path.join(fr, "nfua-sharing.conf"))
text = open(conf).read().replace("include = %s/nfua-sharing.conf" % W, "include = %s/nfua-sharing.conf" % fr)
open(conf, "w").write(text)
shutil.copy2(conf, os.path.join(fr, "smb.conf"))
fixture.apply(env)
import shares as S                                     # noqa: E402

ME_SID = S.sid_of_user(S.me())
smbd = None


def smbclient(share, cmd, user="root", pw=PW, anon=False):
    argv = ["smbclient", "-s", conf, "//127.0.0.1/%s" % share, "-c", cmd]
    argv += ["-N"] if anon else ["-U", "%s%%%s" % (user, pw)]
    r = subprocess.run(argv, capture_output=True, text=True, timeout=30, cwd=W)
    return r.returncode, (r.stdout + r.stderr)


def start_smbd():
    global smbd
    log = open(os.path.join(W, "smbd.out"), "w")
    # smbd makes its own session (no --no-process-group): its exit signals reach only its own group
    smbd = subprocess.Popen(["/usr/sbin/smbd", "-F", "--debug-stdout", "-s", conf, "-d", "1"],
                            stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    end = time.time() + 20
    while time.time() < end:
        r = subprocess.run(["smbclient", "-s", conf, "-N", "-L", "//127.0.0.1"], capture_output=True, text=True)
        if "IPC$" in r.stdout:
            return True
        start_smbd.last = r.stdout + r.stderr
        time.sleep(0.3)
    return False


def folder(name, mode=0o755):
    p = os.path.join(HOME, name)
    os.makedirs(p, exist_ok=True)
    os.chmod(p, mode)
    with open(os.path.join(p, "hello.txt"), "w") as f:
        f.write("hello\n")
    return p


def password_through_service():
    """SetPassword's code with the REAL smbpasswd (pointed at the private config by a wrapper)."""
    b = os.path.join(W, "realbin")
    os.makedirs(b)
    for name, real in (("smbpasswd", "/usr/bin/smbpasswd"), ("pdbedit", "/usr/bin/pdbedit")):
        with open(os.path.join(b, name), "w") as f:
            f.write("#!/bin/sh\nexec %s -c %s \"$@\"\n" % (real, conf) if name == "smbpasswd" else
                    "#!/bin/sh\nexec %s -s %s \"$@\"\n" % (real, conf))
        os.chmod(os.path.join(b, name), 0o755)
    paths = ss.Paths(os.path.join(W, "root"))
    paths.smbpasswd = os.path.join(b, "smbpasswd")
    paths.pdbedit = os.path.join(b, "pdbedit")
    sh = ss.Sharing(paths)
    t.eq(sh.has_password("root"), False, "no network password before")
    sh.set_password(0 if False else 1, PW) if False else None
    # the service refuses uid 0 (root has no network password there); here root IS this user, so
    # call the step it runs, with the same argv and stdin
    rc, _o, err = sh.run([paths.smbpasswd, "-s", "-a", "root"], stdin="%s\n%s\n" % (PW, PW))
    t.eq(rc, 0, "smbpasswd -s -a with the password on stdin (the service's call)", err)
    t.eq(sh.has_password("root"), True, "has_password after it (real pdbedit)")
    w = os.path.join(b, "smbstatus")
    with open(w, "w") as f:
        f.write("#!/bin/sh\nexec /usr/bin/smbstatus -s %s \"$@\"\n" % conf)
    os.chmod(w, 0o755)
    paths.smbstatus = w
    data = sh.sessions()
    t.ok(isinstance(data.get("sessions"), dict) and "version" in data, "GetSessions with the real smbstatus --json",
         sorted(data))


def run_all():
    up = start_smbd()
    if not up:                      # seen 3 times in ~12 runs on 2026-11-16: hung before listening; once more
        print("NOTE smbd did not answer in 20 s; starting it once more")
        stop_smbd()
        up = start_smbd()
    t.ok(up, "private smbd answers on 127.0.0.1:445",
         None if up else (getattr(start_smbd, "last", ""), subprocess.run(["ss", "-ltnp"], capture_output=True,
                                                                          text=True).stdout))
    if not up:
        print("---- smbd.out\n" + open(os.path.join(W, "smbd.out"), errors="replace").read()[-4000:])
        return
    password_through_service()
    ro, rw, deny, mixed = folder("ReadOnly"), folder("ReadWrite"), folder("Denied"), folder("Mixed")
    S.add_share("ReadOnly", ro, [(S.EVERYONE, "R")])
    S.add_share("ReadWrite", rw, [(ME_SID, "F"), (S.EVERYONE, "R")])
    S.add_share("Denied", deny, [(S.EVERYONE, "D"), (ME_SID, "F")])
    S.add_share("Mixed", mixed, [(ME_SID, "R"), (S.EVERYONE, "F")])
    open(os.path.join(W, "up.txt"), "w").write("up\n")
    rc, out = smbclient("ReadOnly", "get hello.txt got.txt")
    t.ok(rc == 0 and os.path.exists(os.path.join(W, "got.txt")), "Read: the file can be read", out)
    rc, out = smbclient("ReadOnly", "put up.txt up.txt")
    t.ok("NT_STATUS_ACCESS_DENIED" in out, "Read: writing is refused", out)
    t.ok(not os.path.exists(os.path.join(ro, "up.txt")), "Read: nothing was written")
    rc, out = smbclient("ReadWrite", "put up.txt up.txt")
    t.ok(os.path.exists(os.path.join(rw, "up.txt")), "owner Read/Write (Unix user SID S-1-22-1-uid) can write", out)
    rc, out = smbclient("Denied", "ls")
    t.ok("NT_STATUS_ACCESS_DENIED" in out, "Deny wins over the owner's Full", out)
    rc, out = smbclient("Mixed", "put up.txt up.txt")
    t.ok(os.path.exists(os.path.join(mixed, "up.txt")), "user Read + Everyone Read/Write: write (allows add up)", out)
    rc, out = smbclient("ReadOnly", "ls", pw="wrong-pw")
    t.ok("NT_STATUS_LOGON_FAILURE" in out, "a wrong password fails at sign-in (Windows then asks again)", out)
    rc, out = smbclient("ReadOnly", "ls", user="nosuchuser")
    t.ok("NT_STATUS_LOGON_FAILURE" in out, "an unknown name is NOT made a guest (map to guest = never)", out)
    rc, out = smbclient("ReadOnly", "ls", anon=True)
    t.ok("NT_STATUS_ACCESS_DENIED" in out or "LOGON_FAILURE" in out, "anonymous: no share opens", out)
    r = subprocess.run(["smbclient", "-s", conf, "-U", "root%" + PW, "-L", "//127.0.0.1"], capture_output=True,
                       text=True)
    t.ok(all(n in r.stdout for n in ("ReadOnly", "ReadWrite", "Denied")), "the shares are listed", r.stdout)
    # Samba's own fence: the prefix deny list (from the include file) stops ~/.ssh even past our checks
    ssh = folder(".ssh", 0o700)
    r = subprocess.run(["/usr/bin/net", "-s", conf, "usershare", "add", "Keys", ssh, "", "S-1-1-0:r", "guest_ok=n"],
                       capture_output=True, text=True)
    rc, out = smbclient("Keys", "ls")
    t.ok("NT_STATUS_BAD_NETWORK_NAME" in out, "a ~/.ssh share made behind our back is not served by smbd "
         "(usershare prefix deny list)", (r.returncode, r.stderr, out))
    subprocess.run(["/usr/bin/net", "-s", conf, "usershare", "delete", "Keys"], capture_output=True)
    # password protection off: guests
    inc = os.path.join(fr, "nfua-sharing.conf")
    open(inc, "w").write(ss.include_text(False, [HOME]))
    subprocess.run(["/usr/bin/smbcontrol", "-s", conf, "smbd", "reload-config"], capture_output=True)
    S.set_guest_flags(True)
    time.sleep(0.5)
    rc, out = smbclient("ReadOnly", "get hello.txt guest.txt", anon=True)
    t.ok(os.path.exists(os.path.join(W, "guest.txt")), "protection off: a guest reads a world-readable share", out)
    rc, out = smbclient("ReadOnly", "put up.txt up2.txt", anon=True)
    t.ok("NT_STATUS_ACCESS_DENIED" in out, "protection off: a guest still can't write to Read", out)
    private = folder("Private", 0o700)
    S.add_share("Private", private, [(ME_SID, "F"), (S.EVERYONE, "F")], guest_ok=True)
    rc, out = smbclient("Private", "get hello.txt p.txt", anon=True)
    t.ok(not os.path.exists(os.path.join(W, "p.txt")), "a guest (nobody) can't open a folder only you can read "
         "(why guests can't use folders inside your home)", out)
    open(inc, "w").write(ss.include_text(True, [HOME]))
    S.set_guest_flags(False)
    subprocess.run(["/usr/bin/smbcontrol", "-s", conf, "smbd", "reload-config"], capture_output=True)
    time.sleep(0.5)
    rc, out = smbclient("ReadOnly", "ls", anon=True)
    t.ok("NT_STATUS_ACCESS_DENIED" in out or "LOGON_FAILURE" in out, "protection on again: guests out", out)
    # stop sharing
    S.stop_sharing(rw)
    rc, out = smbclient("ReadWrite", "ls")
    t.ok("NT_STATUS_BAD_NETWORK_NAME" in out, "after Stop sharing the share is gone", out)


def own_helpers():
    """Pids of Samba helpers started for THIS sandbox (samba-dcerpcd and its rpcd_* workers put
    themselves in their own session, outside smbd's group): matched by our private config path."""
    out = []
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            cmd = open("/proc/%s/cmdline" % d, "rb").read().split(b"\0")
        except OSError:
            continue
        if cmd and cmd[0].startswith(b"/usr/libexec/samba/") and \
                any(a == ("--configfile=%s" % conf).encode() for a in cmd):
            out.append(int(d))
    return out


def stop_smbd():
    for pid in own_helpers():
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    if smbd is not None:
        try:
            os.killpg(smbd.pid, signal.SIGTERM)       # smbd's own session: its pid is the group
            smbd.wait(10)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            try:
                os.killpg(smbd.pid, signal.SIGKILL)
                smbd.wait(5)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                pass


try:
    t.section(run_all)
finally:
    stop_smbd()
    time.sleep(0.5)
    left = own_helpers()
    for pid in left:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    t.eq(left, [], "no Samba helper outlives the test")
    t.eq(fixture.trap_calls(W), [], "no trap was run")
    if os.environ.get("NFUA_SHARING_KEEP"):
        print("kept", W)
    else:
        shutil.rmtree(W, ignore_errors=True)
sys.exit(t.finish())
