"""Runs INSIDE `unshare -rnm` (own user, network and mount namespaces). Puts throwaway copies
over ufw's files, checks that it really is in a private network namespace with the throwaway
files in place, then runs ufw commands it is sent (one JSON line each) and answers.

Never started directly: tests/sandbox.py starts it. It refuses to run anything when a check
fails, and it only runs /usr/sbin/ufw (and iptables-save / ip6tables-save for reading)."""

import json
import os
import subprocess
import sys

ALLOWED = ("/usr/sbin/ufw", "/usr/sbin/iptables-save", "/usr/sbin/ip6tables-save")


def say(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def main():
    work, host_netns = sys.argv[1], sys.argv[2]
    if os.getuid() != 0:
        say({"ready": False, "why": "not root inside the user namespace"})
        return 2
    if os.readlink("/proc/self/ns/net") == host_netns:
        say({"ready": False, "why": "still in the host network namespace"})
        return 2
    binds = ((os.path.join(work, "etc_ufw"), "/etc/ufw"),
             (os.path.join(work, "default_ufw"), "/etc/default/ufw"),
             (os.path.join(work, "lib_ufw"), "/usr/lib/ufw"))
    for src, dst in binds:
        r = subprocess.run(["mount", "--bind", src, dst], capture_output=True, text=True)
        if r.returncode != 0:
            say({"ready": False, "why": "mount %s: %s" % (dst, r.stderr.strip())})
            return 2
    r = subprocess.run(["mount", "-t", "tmpfs", "tmpfs", "/run"], capture_output=True, text=True)
    if r.returncode != 0:
        say({"ready": False, "why": "tmpfs /run: %s" % r.stderr.strip()})
        return 2
    for src, dst in binds:                      # the throwaway files really are in place
        a, b = os.stat(src), os.stat(dst)
        if (a.st_dev, a.st_ino) != (b.st_dev, b.st_ino):
            say({"ready": False, "why": "%s is not the throwaway copy" % dst})
            return 2
    subprocess.run(["ip", "link", "set", "lo", "up"], capture_output=True)
    say({"ready": True, "netns": os.readlink("/proc/self/ns/net"), "pid": os.getpid()})
    for line in sys.stdin:
        try:
            req = json.loads(line)
            argv = req["argv"]
        except (ValueError, KeyError, TypeError):
            say({"rc": 2, "out": "", "err": "bad request"})
            continue
        if not isinstance(argv, list) or not argv or argv[0] not in ALLOWED or \
                not all(isinstance(a, str) for a in argv):
            say({"rc": 2, "out": "", "err": "refused: %r" % (argv[:1],)})
            continue
        p = subprocess.run(argv, capture_output=True, text=True,
                           env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"})
        say({"rc": p.returncode, "out": p.stdout, "err": p.stderr})
    return 0


if __name__ == "__main__":
    sys.exit(main())
