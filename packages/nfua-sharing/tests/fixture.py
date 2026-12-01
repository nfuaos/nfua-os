"""Test sandbox of the sharing app: a work folder with a private smb.conf (Ubuntu's packaged one plus
private paths), a usershare folder, the stand-in programs (copied, so their state stays in the work
folder), traps for programs that must never run for real, and the environment that points
the sharing app at all of it. Optionally a private dbus-daemon with the root service's code running
as this user (stand-in polkit). Never the real smb.conf, usershares, systemd, polkit or system bus.

    python3 tests/fixture.py WORK      prints `export K=V` lines (for bash suites)
"""

import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "service"))
import sharingservice as svc                          # noqa: E402

TRAPS = ("sudo", "pkexec", "systemctl", "smbpasswd", "pdbedit", "smbcontrol", "smbstatus", "smbd", "nmbd", "wsdd",
         "dbus-send", "busctl", "gdbus")


def make_conf(work, protected=True, max_shares=True, extra=""):
    """The private smb.conf: Ubuntu's file, private folders, and the app's include file."""
    tpl = open(os.path.join(HERE, "data", "smb.conf.ubuntu")).read()
    private = ("   usershare path = %(w)s/usershares\n   private dir = %(w)s/private\n"
               "   lock directory = %(w)s/lock\n   state directory = %(w)s/state\n"
               "   cache directory = %(w)s/cache\n   pid directory = %(w)s/run\n"
               "   ncalrpc dir = %(w)s/run/ncalrpc\n   log file = %(w)s/log.%%m\n"
               "   interfaces = 127.0.0.1/8\n   bind interfaces only = yes\n%(x)s") % {"w": work, "x": extra}
    text = tpl.replace("[global]\n", "[global]\n" + private, 1)
    inc = os.path.join(work, "nfua-sharing.conf")
    body = svc.include_text(protected, [os.environ.get("HOME", "/nonexistent")])
    if not max_shares:
        body = body.replace("usershare max shares = 100", "usershare max shares = 0")
    with open(inc, "w") as f:
        f.write(body)
    # the include line where install.py puts it: end of [global]
    sys.path.insert(0, ROOT)
    import install
    old = install.FAKE_ROOT
    install.FAKE_ROOT = work + "/fakeroot-unused"
    text = install.with_include(text).replace(install.include_line().strip(), "include = %s" % inc)
    install.FAKE_ROOT = old
    with open(os.path.join(work, "smb.conf"), "w") as f:
        f.write(text)
    return os.path.join(work, "smb.conf")


def setup(work, units=None, protected=True, max_shares=True, usershares=True):
    """Make the sandbox; returns the environment (dict) for the sharing app in it."""
    work = os.path.realpath(work)
    for d in ("private", "lock", "state", "cache", "run", "bin", "traps", "home"):
        os.makedirs(os.path.join(work, d), exist_ok=True)
    if usershares:
        os.makedirs(os.path.join(work, "usershares"), exist_ok=True)
        os.chmod(os.path.join(work, "usershares"), 0o1770)
    for name in os.listdir(os.path.join(HERE, "bin")):
        if name != "trap":
            shutil.copy2(os.path.join(HERE, "bin", name), os.path.join(work, "bin", name))
    for name in TRAPS:
        shutil.copy2(os.path.join(HERE, "bin", "trap"), os.path.join(work, "traps", name))
    # the service's fake root: its programs are the same stand-ins
    froot = os.path.join(work, "root")
    os.makedirs(froot + "/etc/samba", exist_ok=True)
    if os.path.lexists(froot + "/bin"):
        os.unlink(froot + "/bin")
    os.symlink(os.path.join(work, "bin"), froot + "/bin")
    json.dump(units if units is not None else {"smbd.service": {"active": False, "enabled": False},
                                               "wsdd-server.service": {"active": False, "enabled": False}},
              open(os.path.join(work, "bin", "units.json"), "w"))
    conf = make_conf(work, protected, max_shares)
    # the service writes the include at root/etc/samba/nfua-sharing.conf; point smb.conf's include there
    shutil.copy2(os.path.join(work, "nfua-sharing.conf"), froot + "/etc/samba/nfua-sharing.conf")
    text = open(conf).read().replace("include = %s/nfua-sharing.conf" % work,
                                     "include = %s/etc/samba/nfua-sharing.conf" % froot)
    open(conf, "w").write(text)
    shutil.copy2(conf, froot + "/etc/samba/smb.conf")
    # the app's settings: one own folder marked private (the warn_folders setting)
    settings = os.path.join(work, "settings.json")
    if not os.path.exists(settings):
        json.dump({"warn_folders": ["Projects"]}, open(settings, "w"))
    env = {"NFUA_SHARING_SMBCONF": conf, "NFUA_SHARING_WORK": work,
           "NFUA_SHARING_NET": os.path.join(work, "bin", "net"),
           "NFUA_SHARING_SYSTEMCTL": os.path.join(work, "bin", "systemctl"),
           "NFUA_SHARING_SMBD": os.path.join(work, "no-smbd"), "NFUA_SHARING_WSDD": os.path.join(work, "no-wsdd"),
           "NFUA_SHARING_INCLUDE": froot + "/etc/samba/nfua-sharing.conf",
           "NFUA_SHARING_SERVICE_FILE": os.path.join(work, "no-service-file"),
           "NFUA_SHARING_ADDRESSES": "10.0.0.11", "NFUA_SHARING_HOSTNAME": "example-pc",
           "NFUA_SHARING_CONFIG": settings,
           "NFUA_SHARING_TRAP_LOG": os.path.join(work, "trap.log"),
           "NFUA_SHARING_NO_SYSTEM_BUS": "1",
           "PATH": os.path.join(work, "traps") + ":" + os.path.join(work, "bin") + ":" + os.environ.get("PATH", "")}
    return env


def apply(env):
    os.environ.update(env)


def trap_calls(work):
    try:
        return open(os.path.join(work, "trap.log")).read().strip().splitlines()
    except OSError:
        return []


def calls(work):
    try:
        return open(os.path.join(work, "bin", "calls.log")).read().strip().splitlines()
    except OSError:
        return []


def units(work):
    return json.load(open(os.path.join(work, "bin", "units.json")))


def set_units(work, u):
    json.dump(u, open(os.path.join(work, "bin", "units.json"), "w"))


# --------------------------------------------------------------------------- private bus + service
DBUS_CONF = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>session</type>
  <listen>unix:dir=%s</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
    <allow own="*"/>
  </policy>
</busconfig>
"""


class Bus:
    """A private dbus-daemon and the root service's code on it (as this user, stand-in polkit)."""

    def __init__(self, work):
        self.work = work
        d = os.path.join(work, "bus")
        os.makedirs(d, exist_ok=True)
        cfg = os.path.join(d, "bus.conf")
        open(cfg, "w").write(DBUS_CONF % d)
        self.daemon = subprocess.Popen(["dbus-daemon", "--config-file=" + cfg, "--nofork", "--print-address=1"],
                                       stdout=subprocess.PIPE, text=True, env={"PATH": "/usr/bin:/bin"})
        self.address = self.daemon.stdout.readline().strip()
        if not self.address.startswith("unix:"):
            raise RuntimeError("private dbus-daemon gave no address")
        self.service = None

    def start_service(self, idle=3600, stop_pid=0):
        """The service on this private bus, under its one name (the old one is retired)."""
        names_owned = [svc.BUS_NAME]
        self.service = subprocess.Popen([sys.executable, os.path.join(HERE, "svc_main.py"), "--bus", self.address,
                                         "--work", self.work, "--idle", str(idle), "--stop-pid", str(stop_pid)],
                                        env=dict(os.environ, PATH="/usr/bin:/bin"))
        end = time.time() + 10
        while time.time() < end:
            p = subprocess.run(["dbus-send", "--bus=" + self.address, "--print-reply", "--dest=org.freedesktop.DBus",
                                "/org/freedesktop/DBus", "org.freedesktop.DBus.NameHasOwner",
                                "string:" + names_owned[0]], capture_output=True, text=True,
                               env={"PATH": "/usr/bin:/bin"})
            if "boolean true" in p.stdout:
                return True
            time.sleep(0.1)
        return False

    def start_firewall(self, allowed=False, answer="yes"):
        """The stand-in firewall hook (tests/fake_firewall.py) on this private bus."""
        self.set_firewall(allowed=allowed, answer=answer)
        self.firewall = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_firewall.py"), "--bus",
                                          self.address, "--work", self.work], env=dict(os.environ, PATH="/usr/bin:/bin"))
        end = time.time() + 10
        while time.time() < end:
            p = subprocess.run(["dbus-send", "--bus=" + self.address, "--print-reply", "--dest=org.freedesktop.DBus",
                                "/org/freedesktop/DBus", "org.freedesktop.DBus.NameHasOwner",
                                "string:io.github.nfuaos.Firewall1"], capture_output=True, text=True,
                               env={"PATH": "/usr/bin:/bin"})
            if "boolean true" in p.stdout:
                return True
            time.sleep(0.1)
        return False

    def set_firewall(self, **kw):
        path = os.path.join(self.work, "firewall.json")
        try:
            st = json.load(open(path))
        except (OSError, ValueError):
            st = {"allowed": False, "answer": "yes"}
        st.update(kw)
        json.dump(st, open(path, "w"))

    def firewall_state(self):
        return json.load(open(os.path.join(self.work, "firewall.json")))

    def firewall_calls(self):
        try:
            return [json.loads(l) for l in open(os.path.join(self.work, "firewall-calls.jsonl"))]
        except OSError:
            return []

    def stop_firewall(self):
        p = getattr(self, "firewall", None)
        if p is not None and p.poll() is None:
            p.terminate()
            p.wait(5)
        self.firewall = None

    def polkit(self, **verdicts):
        json.dump(verdicts, open(os.path.join(self.work, "polkit.json"), "w"))

    def polkit_calls(self):
        try:
            return [json.loads(l) for l in open(os.path.join(self.work, "polkit-calls.jsonl"))]
        except OSError:
            return []

    def stop(self):
        self.stop_firewall()
        for p in (self.service, self.daemon):
            if p is not None and p.poll() is None:
                p.terminate()
                try:
                    p.wait(5)
                except subprocess.TimeoutExpired:
                    p.kill()


if __name__ == "__main__":
    env = setup(sys.argv[1])
    for k, v in env.items():
        print("export %s='%s'" % (k, v))
