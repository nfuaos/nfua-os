#!/usr/bin/python3 -I
"""Snapshot of the REAL power state before the suite, compared after it (read-only, outside the
hidden session): who holds the real power key / lid inhibitor (logind's list via busctl), the real
handler unit's pid, the real power plan (powerprofilesctl get), the real settings / battery saver /
guard files and xfce4-power-manager's processes. Proves no test reached the real system.
  realstate.py snap FILE | compare FILE"""
import hashlib
import json
import os
import pwd
import subprocess
import sys

HOME = pwd.getpwuid(os.getuid()).pw_dir
OLD = "win10power"            # the folders / entries before the rename (2026-11-20) are checked too
FILES = [os.path.join(HOME, ".config/nfua/power/config.json"),
         os.path.join(HOME, ".config/nfua/power/install-state.json"),
         os.path.join(HOME, ".cache/nfua/power/saver.json"),
         os.path.join(HOME, ".cache/nfua/power/guard.log"),
         os.path.join(HOME, ".config/autostart/nfua-power.desktop"),
         os.path.join(HOME, ".config", OLD, "config.json"),
         os.path.join(HOME, ".config", OLD, "install-state.json"),
         os.path.join(HOME, ".cache", OLD, "saver.json"),
         os.path.join(HOME, ".cache", OLD, "guard.log"),
         os.path.join(HOME, ".config/autostart", OLD + ".desktop"),
         os.path.join(HOME, ".config/autostart/xfce4-power-manager.desktop")]
ENV = {"PATH": "/usr/bin:/bin", "HOME": HOME, "XDG_RUNTIME_DIR": "/run/user/%d" % os.getuid()}


def run(argv):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=5, env=ENV, stdin=subprocess.DEVNULL)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def inhibitors():
    out = run(["busctl", "--system", "--json=short", "call", "org.freedesktop.login1", "/org/freedesktop/login1",
               "org.freedesktop.login1.Manager", "ListInhibitors"])
    if out is None:
        return None
    rows = json.loads(out)["data"][0]
    return sorted("%s|%s|%s|%d" % (r[1], r[0], r[3], r[5]) for r in rows
                  if "handle-power-key" in r[0] or "handle-lid-switch" in r[0])


def xfpm():
    pids = []
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                if open("/proc/%s/comm" % d).read().strip() == "xfce4-power-man":
                    pids.append(int(d))
            except OSError:
                pass
    return sorted(pids)


def snap():
    out = {"files": {}}
    for p in FILES:
        try:
            with open(p, "rb") as f:
                out["files"][p] = hashlib.sha256(f.read()).hexdigest()
        except OSError:
            out["files"][p] = None
    out["inhibitors"] = inhibitors()
    out["plan"] = run(["powerprofilesctl", "get"])
    out["unit_pid"] = run(["systemctl", "--user", "show", "-p", "MainPID", "--value", "nfua-power.service",
                           OLD + ".service"])
    out["xfpm"] = xfpm()
    return out


def main():
    cmd, path = sys.argv[1], sys.argv[2]
    now = snap()
    if cmd == "snap":
        with open(path, "w") as f:
            json.dump(now, f)
        return 0
    before = json.load(open(path))
    bad = good = 0

    def check(same, text):
        nonlocal bad, good
        print("%s %s" % ("PASS" if same else "FAIL", text))
        bad += not same
        good += same
    for p in FILES:
        check(before["files"].get(p) == now["files"].get(p), "real %s unchanged" % p.replace(HOME, "~"))
    if before["inhibitors"] is None or now["inhibitors"] is None:
        print("note: the real logind list could not be read; inhibitors not compared")
    else:
        check(before["inhibitors"] == now["inhibitors"],
              "real power key / lid inhibitors unchanged (%s)" % "; ".join(now["inhibitors"]))
    check(before["plan"] == now["plan"], "real power plan unchanged (%s)" % now["plan"])
    check(before["unit_pid"] == now["unit_pid"], "real handler unit pid unchanged (%s)" % now["unit_pid"])
    check(before["xfpm"] == now["xfpm"], "real xfce4-power-manager processes unchanged (%s)" % (now["xfpm"] or "none"))
    print("realstate: %d passed, %d failed" % (good, bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
