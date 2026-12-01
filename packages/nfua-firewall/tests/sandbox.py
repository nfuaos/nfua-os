"""A throwaway ufw for tests: real ufw, real iptables-nft, but in a private user + network +
mount namespace (`unshare -rnm`) with copies of ufw's files built from the package's
world-readable templates (/usr/share/ufw). The host's /etc/ufw, its netfilter and its sysctls
are never reached; `host_checks()` proves it before and after a suite.

    sb = Sandbox(work)            # builds work/etc_ufw, work/default_ufw, work/lib_ufw
    rc, out, err = sb.run(["/usr/sbin/ufw", "status"])
    sb.close()
"""

import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
RUNNER = os.path.join(HERE, "sandbox_runner.py")
HOST_FILES = ("/etc/ufw/ufw.conf", "/etc/default/ufw", "/etc/ufw/sysctl.conf",
              # the user's REAL install (present or missing, it must stay as it is): old and new root names
              "/usr/local/libexec/win10firewall/win10firewall-service",
              "/usr/share/dbus-1/system-services/org.win10shell.Firewall1.service",
              "/etc/dbus-1/system.d/org.win10shell.Firewall1.conf",
              "/usr/share/polkit-1/actions/org.win10shell.firewall.policy",
              "/etc/ufw/applications.d/win10fw-qbittorrent", "/etc/ufw/applications.d/win10fw-steam",
              "/etc/ufw/applications.d/win10fw-sharing", "/etc/ufw/applications.d/win10fw-phonelink",
              "/usr/local/libexec/nfua-firewall/nfua-firewall-service",
              "/usr/share/dbus-1/system-services/io.github.nfuaos.Firewall1.service",
              "/etc/dbus-1/system.d/io.github.nfuaos.Firewall1.conf",
              "/usr/share/polkit-1/actions/io.github.nfuaos.firewall.policy",
              "/etc/ufw/applications.d/nfua-fw-qbittorrent", "/etc/ufw/applications.d/nfua-fw-steam",
              "/etc/ufw/applications.d/nfua-fw-torrent-client", "/etc/ufw/applications.d/nfua-fw-game-store-client",
              "/etc/ufw/applications.d/nfua-fw-sharing", "/etc/ufw/applications.d/nfua-fw-phonelink",
              "/var/lib/win10firewall/state.json", "/var/lib/nfua-firewall/state.json",
              "/var/backups/nfua-firewall-root-rename/manifest.json")
HOST_DIRS = ("/usr/local/libexec/win10firewall", "/var/lib/win10firewall", "/etc/ufw/applications.d",
             "/usr/local/libexec/nfua-firewall", "/var/lib/nfua-firewall", "/var/backups/nfua-firewall-root-rename")
HOST_SYSCTLS = ("net/ipv4/conf/all/accept_redirects", "net/ipv4/conf/default/accept_redirects",
                "net/ipv6/conf/all/accept_redirects", "net/ipv4/icmp_echo_ignore_broadcasts")


def host_checks():
    """What must never change on the host: ufw's world-readable files and the sysctls ufw sets."""
    out = {}
    for f in HOST_FILES:
        try:
            st = os.stat(f)
            with open(f, "rb") as fh:
                out[f] = (hashlib.sha1(fh.read()).hexdigest(), st.st_mtime_ns)
        except OSError as e:
            out[f] = repr(e)
    for k in HOST_SYSCTLS:
        try:
            with open("/proc/sys/" + k) as fh:
                out[k] = fh.read().strip()
        except OSError as e:
            out[k] = repr(e)
    for d in HOST_DIRS:
        try:
            out[d] = sorted(os.listdir(d))
        except OSError as e:
            out[d] = type(e).__name__
    out["var_lib"] = sorted(glob.glob("/var/lib/*firewall*"))       # e.g. a <old>.migrated-<date> folder
    out["netns"] = os.readlink("/proc/self/ns/net")
    return out


if __name__ == "__main__":          # print the host's state (tests compare it before and after)
    import json as _json
    print(_json.dumps(host_checks(), sort_keys=True))


def build(work, profiles=True):
    """Throwaway ufw files from the package templates (no sudo, nothing of the host's /etc/ufw
    except the world-readable sysctl.conf and application profiles)."""
    e = os.path.join(work, "etc_ufw")
    os.makedirs(os.path.join(e, "applications.d"), exist_ok=True)
    for f in glob.glob("/usr/share/ufw/iptables/*.rules"):
        shutil.copy(f, e)
    for f in ("/usr/share/ufw/before.init", "/usr/share/ufw/after.init", "/usr/share/ufw/ufw.conf"):
        shutil.copy(f, e)
    shutil.copy("/etc/ufw/sysctl.conf", e)
    for f in glob.glob("/etc/ufw/applications.d/*"):
        if not os.path.basename(f).startswith(("win10fw-", "nfua-fw-")):   # the distro's profiles; never this PC's own
            shutil.copy(f, os.path.join(e, "applications.d"))
    if profiles:              # the shipped profiles + two stand-in user profiles (torrent client, game store client)
        for f in glob.glob(os.path.join(ROOT, "profiles", "nfua-fw-*")) + \
                glob.glob(os.path.join(HERE, "app-profiles", "nfua-fw-*")):
            shutil.copy(f, os.path.join(e, "applications.d"))
    for f in glob.glob(os.path.join(e, "*.rules")):
        os.chmod(f, 0o640)
    shutil.copy("/etc/default/ufw", os.path.join(work, "default_ufw"))
    lib = os.path.join(work, "lib_ufw")
    os.makedirs(lib, exist_ok=True)
    for f in glob.glob("/usr/lib/ufw/*"):
        shutil.copy(f, lib)
    os.makedirs(os.path.join(work, "state"), exist_ok=True)
    return work


class Sandbox:
    def __init__(self, work, profiles=True):
        self.work = build(work, profiles)
        self.host_netns = os.readlink("/proc/self/ns/net")
        self.lock = threading.Lock()
        self.calls = []
        self.p = subprocess.Popen(["unshare", "-rnm", sys.executable, "-I", RUNNER, self.work, self.host_netns],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        line = self.p.stdout.readline()
        info = json.loads(line) if line else {"ready": False, "why": "the runner said nothing"}
        if not info.get("ready"):
            self.close()
            raise RuntimeError("sandbox not ready: %s" % info.get("why"))
        if info["netns"] == self.host_netns:
            self.close()
            raise RuntimeError("sandbox shares the host's network namespace")
        self.netns = info["netns"]
        self.pid = info["pid"]

    def run(self, argv):
        with self.lock:
            self.calls.append(list(argv))
            self.p.stdin.write(json.dumps({"argv": list(argv)}) + "\n")
            self.p.stdin.flush()
            line = self.p.stdout.readline()
        if not line:
            return 99, "", "sandbox runner gone"
        r = json.loads(line)
        return r["rc"], r["out"], r["err"]

    def close(self):
        try:
            self.p.stdin.close()
        except Exception:
            pass
        try:
            self.p.wait(5)
        except Exception:
            self.p.kill()
            self.p.wait()

    def paths(self):
        sys.path.insert(0, os.path.join(ROOT, "service"))
        import fwservice
        return fwservice.Paths(etc_ufw=os.path.join(self.work, "etc_ufw"),
                               default_ufw=os.path.join(self.work, "default_ufw"),
                               state_dir=os.path.join(self.work, "state"),
                               sys_net=os.path.join(self.work, "sys_net"))


def fake_ifaces(work, ifaces=(("enp1s0", "up"), ("enp2s0", "down"))):
    """A stand-in /sys/class/net with two network cards (one up, one down)."""
    base = os.path.join(work, "sys_net")
    shutil.rmtree(base, ignore_errors=True)
    for name, state in ifaces:
        os.makedirs(os.path.join(base, name), exist_ok=True)
        with open(os.path.join(base, name, "operstate"), "w") as f:
            f.write(state + "\n")
    os.makedirs(os.path.join(base, "lo"), exist_ok=True)
    with open(os.path.join(base, "lo", "operstate"), "w") as f:
        f.write("unknown\n")
    return base
