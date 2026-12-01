"""The stand-in world for tests: a throwaway root with copies of the files System Properties
changes, a stand-in update-grub, a private dbus-daemon (no service directories: nothing is ever
activated on it) with the helper on it (tests/svc_main.py, stand-in polkit) and stand-ins for
hostnamed and systemd. Never the real /etc, /boot, system bus or session bus.

Python:   f = fixture.start(work); ...; f.stop()        (f.env has NFUA_SYSPROP_BUS_ADDRESS)
bash:     eval "$(python3 tests/fixture.py "$W/sp")"    (exports the variables and the pids)
"""

import hashlib
import json
import os
import pwd
import shlex
import shutil
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
FIX = os.path.join(HERE, "fixtures")
BUS_CONF = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>nfua-sysprop-test</type>
  <listen>unix:path=%s</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow user="*"/>
    <allow own="*"/>
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
  </policy>
</busconfig>
"""
REAL_FILES = ("/etc/environment", "/etc/default/grub", "/etc/hostname", "/etc/hosts", "/boot/grub/grub.cfg",
              "/boot/grub/grubenv", "/etc/machine-info",
              # the user's real install (install.py): the root helper, its D-Bus and polkit files
              "/usr/local/libexec/nfua-sysprop/nfua-sysprop-service",
              "/usr/share/dbus-1/system-services/io.github.nfuaos.SysProp1.service",
              "/etc/dbus-1/system.d/io.github.nfuaos.SysProp1.conf",
              "/usr/share/polkit-1/actions/io.github.nfuaos.sysprop.policy",
              # ... and under the names before the root rename (wave 3)
              "/usr/local/libexec/win10sysprop/win10sysprop-service",
              "/usr/share/dbus-1/system-services/org.win10shell.SysProp1.service",
              "/etc/dbus-1/system.d/org.win10shell.SysProp1.conf",
              "/usr/share/polkit-1/actions/org.win10shell.sysprop.policy")
REAL_DIRS = ("/usr/local/libexec/nfua-sysprop", "/var/lib/nfua-sysprop",
             "/var/backups/nfua-sysprop",
             "/usr/local/libexec/win10sysprop", "/var/lib/win10sysprop",
             "/var/backups/nfua-sysprop-retire-old-names")      # --retire-old-names (H-02)
OLD_NAMES = ("win10sysprop",)          # the real install under the app's old name (until wave 2): unchanged too
USER_INSTALL = (".local/bin/nfua-sysprop", ".local/bin/nfua-sysprop-signin",
                ".local/share/applications/nfua-sysprop.desktop", ".local/share/applications/nfua-sysprop-env.desktop",
                ".local/share/applications/nfua-sysprop-advanced.desktop", ".local/share/nfua/sysprop/install-root.json",
                ".config/nfua/sysprop/install-state.json") + tuple(
    p for o in OLD_NAMES for p in (".local/bin/%s" % o, ".local/bin/%s-signin" % o,
                                   ".local/share/applications/%s.desktop" % o,
                                   ".local/share/applications/%s-env.desktop" % o,
                                   ".local/share/applications/%s-advanced.desktop" % o,
                                   ".local/share/%s/install-root.json" % o, ".config/%s/install-state.json" % o))


def make_root(work):
    """ROOT with etc/environment, etc/default/grub, boot/grub/grub.cfg, etc/hostname, etc/hosts,
    proc/sys/kernel/{hostname,random/boot_id}, var/lib; and the update-grub stand-in."""
    root = os.path.join(work, "root")
    for d in ("etc/default/grub.d", "boot/grub", "proc/sys/kernel/random",
              "sys/devices/system/cpu/vulnerabilities", "var/lib", "var/backups/nfua-sysprop",
              "usr/sbin", "usr/bin"):
        os.makedirs(os.path.join(root, d), exist_ok=True)
    with open(os.path.join(root, "proc/cmdline"), "w") as f:
        f.write("BOOT_IMAGE=/boot/vmlinuz-7.0.0-42-generic root=UUID=test ro quiet splash\n")
    for vname, vtxt in (
        ("meltdown", "Not affected\n"),
        ("spectre_v1", "Mitigation: usercopy/swapgs barriers and __user pointer sanitization\n"),
        ("spectre_v2", "Mitigation: Retpolines; IBPB: conditional; STIBP: always-on\n"),
    ):
        with open(os.path.join(root, "sys/devices/system/cpu/vulnerabilities", vname), "w") as f:
            f.write(vtxt)
    shutil.copy(os.path.join(FIX, "environment"), os.path.join(root, "etc/environment"))
    shutil.copy(os.path.join(FIX, "default-grub"), os.path.join(root, "etc/default/grub"))
    shutil.copy(os.path.join(FIX, "hostname"), os.path.join(root, "etc/hostname"))
    shutil.copy(os.path.join(FIX, "hosts"), os.path.join(root, "etc/hosts"))
    for f in ("etc/environment", "etc/default/grub", "etc/hostname", "etc/hosts"):
        os.chmod(os.path.join(root, f), 0o644)          # as in /etc, whatever the checkout's umask gave
    with open(os.path.join(root, "proc/sys/kernel/hostname"), "w") as f:
        f.write("example-pc\n")
    with open(os.path.join(root, "proc/sys/kernel/random/boot_id"), "w") as f:
        f.write("11111111-0000-0000-0000-000000000001\n")
    with open(os.path.join(root, "boot/grub/grubenv"), "w") as f:
        f.write("# GRUB Environment Block\n" + "#" * 900 + "\n")
    ug = os.path.join(root, "usr/sbin/update-grub")
    with open(ug, "w") as f:
        f.write("#!/bin/sh\nexec /usr/bin/python3 -I %s %s \"$@\"\n"
                % (shlex.quote(os.path.join(HERE, "stand_in_update_grub.py")), shlex.quote(root)))
    os.chmod(ug, 0o755)
    op = os.path.join(root, "usr/bin/os-prober")       # stand-in: prints ROOT/os-prober.out, logs each run
    with open(op, "w") as f:
        f.write("#!/bin/sh\necho run >> %s\ncat %s 2>/dev/null\nexit 0\n"
                % (shlex.quote(os.path.join(root, "os-prober.calls")), shlex.quote(os.path.join(root, "os-prober.out"))))
    os.chmod(op, 0o755)
    with open(os.path.join(root, "os-prober.out"), "w") as f:
        f.write("/dev/sdc3@/efi/Microsoft/Boot/bootmgfw.efi:Windows Boot Manager:Windows:efi\n"
                "/dev/sdb2:Ubuntu 26.04 LTS:Ubuntu:linux\n")
    subprocess.run([ug], capture_output=True)          # the first grub.cfg, as update-grub made it
    os.unlink(os.path.join(root, "update-grub.calls"))
    return root


def paths(root):
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "service"))
    import spservice as sp
    return sp.Paths.under(root, os.path.join(root, "usr/sbin/update-grub"))


def host_checks():
    """Fingerprint of the real files (content where readable, else size + mtime) and the real
    user environment.d folder: equal before and after every suite."""
    out = {}
    for p in REAL_FILES:
        try:
            st = os.stat(p)
            try:
                with open(p, "rb") as f:
                    out[p] = hashlib.sha256(f.read()).hexdigest()
            except PermissionError:
                out[p] = "%d %d" % (st.st_size, st.st_mtime_ns)
        except FileNotFoundError:
            out[p] = None
    for d in REAL_DIRS:                               # the folder itself and what a user may read in it
        try:
            st = os.stat(d)
            out[d] = "%o %d %d" % (st.st_mode, st.st_uid, st.st_mtime_ns)
            for name in sorted(os.listdir(d)):
                p = os.path.join(d, name)
                st = os.lstat(p)
                out[p] = "%o %d %d %d" % (st.st_mode, st.st_uid, st.st_size, st.st_mtime_ns)
        except FileNotFoundError:
            out[d] = None
        except PermissionError:
            pass
    home = pwd.getpwuid(os.getuid()).pw_dir
    for rel in USER_INSTALL:
        p = os.path.join(home, rel)
        try:
            with open(p, "rb") as f:
                out[p] = hashlib.sha256(f.read()).hexdigest()
        except FileNotFoundError:
            out[p] = None
    d = os.path.join(home, ".config", "environment.d")
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        p = os.path.join(d, name)
        with open(p, "rb") as f:
            out[p] = hashlib.sha256(f.read()).hexdigest()
    for p in (os.path.join(home, ".xsessionrc"), os.path.join(home, ".config", "nfua", "sysprop")) + \
            tuple(os.path.join(home, ".config", o) for o in OLD_NAMES):
        try:
            out[p] = os.stat(p).st_mtime_ns
        except FileNotFoundError:
            out[p] = None
    return out


class Fixture:
    def __init__(self, work, stop_pid=None, idle=3600, polkit=None, extra_services=True):
        self.work = work
        os.makedirs(work, exist_ok=True)
        self.root = make_root(work)
        sock = os.path.join(work, "bus")
        conf = os.path.join(work, "bus.conf")
        with open(conf, "w") as f:
            f.write(BUS_CONF % sock)
        if polkit is not None:
            self.polkit(**polkit)
        self.bus, self.address = self._bus(conf)
        uconf = os.path.join(work, "user-bus.conf")
        with open(uconf, "w") as f:
            f.write(BUS_CONF % os.path.join(work, "user-bus"))
        self.user_bus, self.user_address = self._bus(uconf)
        self.env = {"NFUA_SYSPROP_BUS_ADDRESS": self.address, "NFUA_SYSPROP_USER_BUS_ADDRESS": self.user_address,
                    "NFUA_SYSPROP_ROOT": self.root}
        self.svc = None
        self.others = None
        self.start_service(stop_pid, idle)
        if extra_services:
            self.others = subprocess.Popen([sys.executable, os.path.join(HERE, "stand_ins.py"), "--bus", self.address,
                                            "--user-bus", self.user_address, "--work", work], stdout=subprocess.PIPE, text=True)
            line = self.others.stdout.readline().strip()
            if not line.startswith("READY"):
                raise RuntimeError("stand-in hostnamed / systemd did not start: %r" % line)

    @staticmethod
    def _bus(conf):
        p = subprocess.Popen(["dbus-daemon", "--config-file=" + conf, "--nofork", "--nopidfile", "--print-address=1"],
                             stdout=subprocess.PIPE, text=True, env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")})
        return p, p.stdout.readline().strip()

    def start_service(self, stop_pid=None, idle=3600):
        self.svc = subprocess.Popen([sys.executable, os.path.join(HERE, "svc_main.py"), "--bus", self.address,
                                     "--work", self.work, "--root", self.root,
                                     "--stop-pid", str(stop_pid or os.getpid()), "--idle", str(idle)],
                                    stdout=subprocess.PIPE, text=True)
        line = self.svc.stdout.readline().strip()
        if not line.startswith("READY"):
            raise RuntimeError("stand-in service did not start: %r" % line)
        return self.svc

    def polkit(self, **kw):
        with open(os.path.join(self.work, "polkit.json"), "w") as f:
            json.dump(kw, f)

    def polkit_calls(self):
        try:
            with open(os.path.join(self.work, "polkit-calls.jsonl")) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def stand_in_calls(self):
        try:
            with open(os.path.join(self.work, "stand-in-calls.jsonl")) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def stop(self):
        for p in (self.others, self.svc, self.bus, self.user_bus):
            if p is None:
                continue
            if p.poll() is None:
                p.send_signal(signal.SIGTERM)
                try:
                    p.wait(5)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()


def start(work, **kw):
    return Fixture(work, **kw)


if __name__ == "__main__" and sys.argv[1:2] == ["--host-checks"]:
    print(json.dumps(host_checks(), sort_keys=True, indent=0))
    sys.exit(0)

if __name__ == "__main__":
    f = Fixture(sys.argv[1], stop_pid=int(os.environ.get("NFUA_SP_STOP_PID") or os.getppid()))
    print("export NFUA_SYSPROP_BUS_ADDRESS=%s" % shlex.quote(f.address))
    print("export NFUA_SYSPROP_USER_BUS_ADDRESS=%s" % shlex.quote(f.user_address))
    print("export NFUA_SYSPROP_ROOT=%s" % shlex.quote(f.root))
    print("export NFUA_SP_FIXTURE_PIDS=%s" % shlex.quote(" ".join(str(p.pid) for p in (f.svc, f.others, f.bus, f.user_bus)
                                                                if p)))
    print("export NFUA_SP_WORK=%s" % shlex.quote(f.work))
    sys.stdout.flush()
    time.sleep(0)
    os._exit(0)
