"""Put this test process into its own user + network namespace (no privileges, no real network).

Must run before any thread exists (first thing in a test, before importing gi). Inside, only the
loopback interface exists; the real LAN, the real phone and every real port are out of reach.
The process keeps its own user id (mapped 1:1), so files it writes belong to the user as usual.
"""
import fcntl
import os
import socket
import struct

SIOCGIFFLAGS, SIOCSIFFLAGS, IFF_UP = 0x8913, 0x8914, 0x1


class NotIsolated(RuntimeError):
    """A namespace was made but is not private: a real failure."""


class Unavailable(NotIsolated):
    """This system does not allow unprivileged user namespaces (for example
    kernel.apparmor_restrict_unprivileged_userns=1): the network tests are NOT TESTED, not failed."""


MARK = "NFUA_PHONELINK_NETNS_REEXEC"


def isolate(reexec=False, drop_prefixes=()):
    """reexec=True: after making the namespace, start this script again inside it (same arguments),
    so the process itself belongs to the namespace (its children can then read its /proc files).
    `drop_prefixes`: environment variables left out of the new start. A started-again process only
    checks the isolation (it never skips it: check() fails anywhere but inside a private one)."""
    if reexec and os.environ.get(MARK) == "1":
        os.environ.pop(MARK, None)
        check()
        return
    uid, gid = os.getuid(), os.getgid()
    if os.environ.get("NFUA_PHONELINK_FAKE_NO_USERNS"):         # tests of this very rule
        raise Unavailable("user namespaces blocked (simulated)")
    try:
        os.unshare(os.CLONE_NEWUSER | os.CLONE_NEWNET)
        with open("/proc/self/setgroups", "w") as f:
            f.write("deny")
        with open("/proc/self/uid_map", "w") as f:
            f.write("%d %d 1" % (uid, uid))
        with open("/proc/self/gid_map", "w") as f:
            f.write("%d %d 1" % (gid, gid))
    except (OSError, AttributeError) as e:
        raise Unavailable("unprivileged user namespaces are not allowed here: %s" % e)
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            ifr = struct.pack("16sh14x", b"lo", 0)
            flags = struct.unpack("16sh14x", fcntl.ioctl(s, SIOCGIFFLAGS, ifr))[1]
            fcntl.ioctl(s, SIOCSIFFLAGS, struct.pack("16sh14x", b"lo", flags | IFF_UP))
        finally:
            s.close()
    except (OSError, AttributeError) as e:
        raise NotIsolated("cannot make a private network namespace: %s" % e)
    check()
    if reexec:
        import sys
        env = {k: v for k, v in os.environ.items() if not k.startswith(tuple(drop_prefixes))} \
            if drop_prefixes else dict(os.environ)
        env[MARK] = "1"
        os.execve(sys.executable, [sys.executable] + sys.argv, env)


def check():
    names = [n for _i, n in socket.if_nameindex()]
    if names != ["lo"]:
        raise NotIsolated("network namespace has %s" % names)
    s = socket.socket()
    try:
        s.settimeout(1)
        if s.connect_ex(("192.0.2.1", 9)) not in (101, 113):     # ENETUNREACH / EHOSTUNREACH
            raise NotIsolated("an outside address looks reachable")
    finally:
        s.close()
    return True
