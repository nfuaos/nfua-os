#!/usr/bin/python3 -I
"""Snapshot of the REAL keyboard settings before the suite, compared after it (read-only):
the real Xfce shortcut channel files and the real screen's XKB names. Proves no test reached them.
  realstate.py snap FILE | compare FILE"""
import hashlib
import json
import os
import pwd
import subprocess
import sys

HOME = pwd.getpwuid(os.getuid()).pw_dir
FILES = [os.path.join(HOME, ".config/xfce4/xfconf/xfce-perchannel-xml", f)
         for f in ("xfce4-keyboard-shortcuts.xml", "keyboard-layout.xml", "keyboards.xml")] + \
        [os.path.join(HOME, ".config/nfua/keybinder", f) for f in ("changes.jsonl", "remaps.json")] + \
        [os.path.join(HOME, ".config/autostart/nfua-keybinder-remaps.desktop"),
         os.path.join(HOME, ".local/bin/nfua-keybinder"),
         os.path.join(HOME, ".local/share/applications/nfua-keybinder.desktop")]


def backups():
    d = os.path.join(HOME, ".config/nfua/keybinder/backups")
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def snap():
    out = {"backups": backups()}
    for p in FILES:
        try:
            with open(p, "rb") as f:
                out[p] = hashlib.sha256(f.read()).hexdigest()
        except OSError:
            out[p] = None
    xauth = os.environ.get("XAUTHORITY") or os.path.join(HOME, ".Xauthority")
    try:
        r = subprocess.run(["setxkbmap", "-display", ":0", "-query"], capture_output=True, text=True, timeout=5,
                           env={"PATH": "/usr/bin:/bin", "XAUTHORITY": xauth, "HOME": HOME})
        out["xkb"] = r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        out["xkb"] = None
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
    for p in FILES:
        same = before.get(p) == now.get(p)
        print("%s real %s unchanged" % ("PASS" if same else "FAIL", os.path.basename(p)))
        bad += not same
        good += same
    same = before.get("backups") == now.get("backups")
    print("%s no backup written to the real config folder" % ("PASS" if same else "FAIL"))
    bad += not same
    good += same
    if before.get("xkb") is None or now.get("xkb") is None:
        print("note: the real screen's keyboard map could not be read (no access); files only")
    else:
        same = before["xkb"] == now["xkb"]
        print("%s real keyboard map (setxkbmap -query, read only) unchanged" % ("PASS" if same else "FAIL"))
        bad += not same
        good += same
    print("realstate: %d passed, %d failed" % (good, bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
