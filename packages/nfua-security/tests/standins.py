"""A fake machine for the checks: stand-in commands (the owning apps' `--list --json`, lsblk,
fwupdmgr, systemctl, mokutil, clamscan) and a fake system root ($NFUA_SYSROOT: mounts, swaps,
EFI variables, TPM, lockdown, ClamAV's database folder). Nothing here reads the real system.

    w = World(folder)                    # inside the test's own folder
    env = w.build(SCENARIOS["mixed"])    # PATH = only the stand-in folder, NFUA_SYSROOT, HOME
    w.calls()                            # every stand-in call: [[name, args...], ...]

A stand-in answers from `<folder>/fake/<name>.json`: {"<args joined by space>" | "*":
{"rc", "out" (text or JSON value), "err", "sleep"}}; a missing name = not installed.
"""
import json
import os
import shutil
import stat
import time

HERE = os.path.dirname(os.path.realpath(__file__))
FAKECMD = os.path.join(HERE, "fakecmd.py")
EFI = "8be4df61-93ca-11d2-aa0d-00e098032b8c"
DAY = 86400

# Every command a check may run, as (name, first args). Anything else is a test failure: the
# checks only read.
READ_ONLY = {
    ("nfua-firewall", "--list --json"),
    ("nfua-install", "--updates list --json"), ("nfua-install", "--show clamav --json"),
    ("nfua-restore", "--list --json"),
    ("nfua-backup", "--list --json"),
    ("nfua-devmgr", "--drivers --firmware --json"),
    ("nfua-accounts", "--list --json"),
    ("lsblk", "-J -s -o NAME,TYPE,FSTYPE"),
    ("fwupdmgr", "get-updates --json --no-unreported-check --no-metadata-check --no-remote-check"),
    ("fwupdmgr", "get-remotes --json"), ("fwupdmgr", "security --json --no-unreported-check"),
    ("systemctl", "is-active"), ("mokutil", "--sb-state"),
}
# Apps a button may open (stand-ins that only exist; a test never runs them).
OPENERS = ("nfua-settings", "nfua-sysprop", "nfua-diskmgmt", "nfua-msinfo", "nfua-devmgr")


def is_read_only(call):
    name, args = call[0], " ".join(call[1:])
    for n, pre in READ_ONLY:
        if name == n and (args == pre or args.startswith(pre + " ")):
            return True
    return False


def lsblk_tree(chain):
    """lsblk -s JSON for a device and its ancestors: chain = [(name, type, fstype), ...] from the
    device down to the disk."""
    node = None
    for name, typ, fs in reversed(chain):
        n = {"name": name, "type": typ, "fstype": fs}
        if node:
            n["children"] = [node]
        node = n
    return {"blockdevices": [node]}


def scenario_mixed(now):
    """Close to a fresh desktop: firewall off, security updates waiting, no backup, nothing
    encrypted, Secure Boot off, automatic sign-in on, one firmware update, no virus scanner."""
    return {
        "cmd": {
            "nfua-firewall": {"*": {"out": {"service": "1.0", "enabled": False, "status": "inactive",
                                            "defaults": {"incoming": "deny", "outgoing": "allow"},
                                            "networks": [{"name": "Wired connection 1", "category": "private"}],
                                            "block_all": {"private": False, "public": False}}}},
            "nfua-install": {"--updates list --json": {"out": {
                "counts": {"total": 22, "security": 14}, "last_checked": now - 3600,
                "auto": {"enabled": False}, "errors": [], "updates": []}},
                "--show clamav --json": {"out": {"name": "clamav", "version": "1.5.4", "installed": None}}},
            "nfua-backup": {"*": {"out": {"settings": {"target": ""}, "last": None, "last_ok": None,
                                          "schedule": {"setting": "off", "text": "Off"},
                                          "target_missing": "No backup location chosen yet."}}},
            "nfua-accounts": {"*": {"out": {"me": "jdoe", "users": [
                {"name": "jdoe", "type": "administrator", "password_mode": 0, "password": "Password protected",
                 "is_current_user": True}],
                "autologin": {"effective_user": "jdoe", "from": "/etc/lightdm/lightdm.conf"}}}},
            "nfua-devmgr": {"--drivers --firmware --json": {"out": {"present": True, "error": None, "devices": [
                {"id": "a1", "name": "System firmware", "version": "1.0.2", "updatable": True,
                 "updates": [{"version": "1.0.4", "summary": "", "size": 0, "urgency": "high"}]},
                {"id": "b2", "name": "SSD", "version": "3B2QGXA7", "updatable": True, "updates": []}]}}},
            "lsblk": {"*": {"out": lsblk_tree([("nvme0n1p2", "part", "ext4"), ("nvme0n1", "disk", None)])}},
            "fwupdmgr": {
                "get-updates --json --no-unreported-check --no-metadata-check --no-remote-check": {"out": {
                    "Devices": [{"Name": "System firmware", "Version": "1.0.2",
                                 "Releases": [{"Version": "1.0.4", "Flags": ["is-upgrade"]}]}]}},
                "get-remotes --json": {"out": {"Remotes": [{"Id": "lvfs", "Enabled": True, "Kind": "download",
                                                            "Mtime": now - 3 * DAY}]}},
                "security --json --no-unreported-check": {"out": {"SecurityAttributes": [
                    {"HsiLevel": 1, "Flags": ["success"]}, {"HsiLevel": 2, "Flags": []}]}}},
            "systemctl": {"*": {"rc": 3, "out": "inactive"}},
            "mokutil": {"*": {"out": "SecureBoot disabled"}},
        },
        "openers": list(OPENERS),
        "files": {
            "/proc/self/mounts": "/dev/nvme0n1p2 / ext4 rw,noatime 0 0\n"
                                 "/dev/nvme0n1p1 /boot/efi vfat rw 0 0\n",
            "/proc/swaps": "Filename\tType\tSize\tUsed\tPriority\n/swapfile file 524284 0 -1\n"
                           "/dev/zram0 partition 16777212 216 100\n",
            "/sys/firmware/efi/efivars/SecureBoot-" + EFI: b"\x06\x00\x00\x00\x00",
            "/sys/firmware/efi/efivars/SetupMode-" + EFI: b"\x06\x00\x00\x00\x00",
            "/sys/kernel/security/lockdown": "[none] integrity confidentiality\n",
            "/proc/cmdline": "BOOT_IMAGE=/vmlinuz root=/dev/nvme0n1p2 ro quiet splash\n",
            "/sys/devices/system/cpu/vulnerabilities/spectre_v2": "Mitigation: Retpolines\n",
        },
        "dirs": ["/sys/class/tpm"],
    }


def scenario_good(now):
    """Everything protected."""
    s = scenario_mixed(now)
    c = s["cmd"]
    c["nfua-firewall"]["*"]["out"].update(enabled=True, status="active")
    c["nfua-install"]["--updates list --json"]["out"].update(counts={"total": 0, "security": 0},
                                                             last_checked=now - 600, auto={"enabled": True})
    c["nfua-restore"] = {"*": {"out": {"protection": True, "points": [
        {"id": "20261118-120000", "time": now - 2 * DAY, "type": "Update"},
        {"id": "20261119-090000", "time": now - DAY, "type": "Manual"}]}}}
    c["nfua-backup"]["*"]["out"].update(settings={"target": "/media/jdoe/Backup"},
                                         last={"done": True, "finished": now - DAY},
                                         last_ok={"done": True, "finished": now - DAY},
                                         schedule={"setting": "daily", "text": "Every day at 19:00"},
                                         target_missing=None)
    c["nfua-accounts"]["*"]["out"]["autologin"] = {"effective_user": ""}
    c["lsblk"]["*"]["out"] = lsblk_tree([("root", "crypt", "ext4"), ("nvme0n1p3", "part", "crypto_LUKS"),
                                        ("nvme0n1", "disk", None)])
    c["fwupdmgr"]["get-updates --json --no-unreported-check --no-metadata-check --no-remote-check"] = {
        "rc": 2, "out": "", "err": "No updates available"}
    del c["nfua-devmgr"]                      # an older Device Manager: fwupd itself is asked
    c["systemctl"] = {"is-active clamav-freshclam.service": {"out": "active"},
                      "is-active clamav-daemon.service": {"out": "active"},
                      "*": {"rc": 3, "out": "inactive"}}
    c["clamscan"] = {"*": {"out": "ClamAV 1.5.4"}}
    f = s["files"]
    f["/proc/self/mounts"] = "/dev/mapper/root / ext4 rw 0 0\n"
    f["/proc/swaps"] = "Filename\tType\tSize\tUsed\tPriority\n/dev/zram0 partition 16777212 216 100\n"
    f["/sys/firmware/efi/efivars/SecureBoot-" + EFI] = b"\x06\x00\x00\x00\x01"
    f["/sys/class/tpm/tpm0/tpm_version_major"] = "2\n"
    f["/var/lib/clamav/daily.cld"] = ("", now - 3600)
    f["/var/lib/clamav/main.cvd"] = ("", now - 40 * DAY)
    return s


def scenario_broken(now):
    """Nothing answers well: every check must still give a tile (unknown / off), never raise."""
    return {
        "cmd": {
            "nfua-firewall": {"*": {"rc": 1, "out": "not json at all", "err": "boom"}},
            "nfua-install": {"*": {"sleep": 30, "out": "{}"}},          # hangs: the time limit stops it
            "nfua-backup": {"*": {"rc": 0, "out": "[1, 2"}},
            "fwupdmgr": {"*": {"rc": 1, "out": "", "err": "Failed to connect to daemon"}},
            "systemctl": {"*": {"rc": 1, "out": ""}},
        },
        "openers": [],
        "files": {"/proc/self/mounts": "overlay /x overlay rw 0 0\n"},
        "dirs": [],
    }


SCENARIOS = {"mixed": scenario_mixed, "good": scenario_good, "broken": scenario_broken}


class World:
    def __init__(self, folder):
        self.folder = os.path.realpath(folder)
        self.place("mixed")

    def place(self, name):
        """Each scenario in its own sub-folder, so environments of two worlds never mix."""
        base = os.path.join(self.folder, name)
        self.bin = os.path.join(base, "bin")
        self.fake = os.path.join(base, "fake")
        self.root = os.path.join(base, "root")
        self.home = os.path.join(base, "home")

    def _fresh(self, d):
        if os.path.isdir(d):
            assert os.path.realpath(d).startswith(self.folder + os.sep), d
            shutil.rmtree(d)
        os.makedirs(d)

    def build(self, scenario, name="mixed"):
        """Lay the scenario out; returns the environment changes for the checks."""
        for d in (self.bin, self.fake, self.root):
            self._fresh(d)
        os.makedirs(os.path.join(self.home, ".local", "bin"), exist_ok=True)
        for cmd, spec in scenario["cmd"].items():
            with open(os.path.join(self.fake, cmd + ".json"), "w") as f:
                json.dump(spec, f)
            self._stand_in(cmd)
        for cmd in scenario.get("openers", []):
            self._stand_in(cmd)
        for p, v in scenario["files"].items():
            dst = os.path.join(self.root, p.lstrip("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            t = None
            if isinstance(v, tuple):
                v, t = v
            with open(dst, "wb") as f:
                f.write(v if isinstance(v, bytes) else v.encode())
            if t:
                os.utime(dst, (t, t))
        for d in scenario.get("dirs", []):
            os.makedirs(os.path.join(self.root, d.lstrip("/")), exist_ok=True)
        self.name = name
        h = self.home
        return {"PATH": self.bin, "NFUA_SYSROOT": self.root, "SEC_FAKE": self.fake, "HOME": h,
                "XDG_CONFIG_HOME": os.path.join(h, ".config"), "XDG_DATA_HOME": os.path.join(h, ".local", "share"),
                "XDG_CACHE_HOME": os.path.join(h, ".cache"), "XDG_STATE_HOME": os.path.join(h, ".local", "state")}

    def _stand_in(self, cmd):
        p = os.path.join(self.bin, cmd)
        with open(p, "w") as f:
            f.write("#!/bin/sh\nexec /usr/bin/python3 -I %s \"$0\" \"$@\"\n" % FAKECMD)
        os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    def calls(self):
        out = []
        try:
            with open(os.path.join(self.fake, "calls.log")) as f:
                for line in f:
                    out.append(json.loads(line))
        except OSError:
            pass
        return out

    def env(self, scenario_name, base=None):
        from nfua_common import automation
        e = dict(os.environ if base is None else base)
        e = {k: v for k, v in e.items() if not automation.is_marker(k)}
        self.place(scenario_name)
        e.update(self.build(SCENARIOS[scenario_name](time.time()), scenario_name))
        return e
