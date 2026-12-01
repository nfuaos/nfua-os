"""Stand-in for /usr/sbin/update-grub (tests only). Makes ROOT/boot/grub/grub.cfg from the fixture
template and ROOT/etc/default/grub as grub-mkconfig would for the four keys System Properties
writes. Never touches the real /boot.

    python3 stand_in_update_grub.py ROOT

ROOT/update-grub.mode: "ok" (default), "fail" (writes half a file, exit 1), "bad" (a menu without
operating systems, exit 0), "nodefault" (forgets the default line, exit 0), "keepprober" (keeps
the os-prober entries whatever GRUB_DISABLE_OS_PROBER says, exit 0). The os-prober block is left
out as Ubuntu's 30_os-prober does: "true", or "auto" / unset while the old menu had no os-prober entry. Every run is appended
to ROOT/update-grub.calls."""

import glob
import os
import re
import shlex
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))


def _strip_comment(line):
    in_sq = in_dq = esc = False
    for i, ch in enumerate(line):
        if esc:
            esc = False
            continue
        if not in_sq and ch == "\\":
            esc = True
            continue
        if not in_dq and ch == "'":
            in_sq = not in_sq
            continue
        if not in_sq and ch == '"':
            in_dq = not in_dq
            continue
        if not in_sq and not in_dq and ch == "#" and (i == 0 or line[i - 1].isspace()):
            return line[:i]
    return line


def _is_reg(path):
    try:
        return (os.lstat(path).st_mode & 0o170000) == 0o100000
    except OSError:
        return False


def values(root):
    vals = {}
    files = []
    dg = os.path.join(root, "etc", "default", "grub")
    if _is_reg(dg):
        files.append(dg)
    gd = os.path.join(root, "etc", "default", "grub.d")
    if os.path.isdir(gd):
        for f in sorted(glob.glob(os.path.join(gd, "*.cfg"))):
            if _is_reg(f):
                files.append(f)
    for path in files:
        with open(path) as f:
            for raw in f:
                line = _strip_comment(raw).strip()
                if line.startswith("GRUB_") and "=" in line:
                    k, v = line.split("=", 1)
                    try:
                        w = shlex.split(v) if v else [""]
                    except ValueError:
                        w = v.split()
                    raw_val = w[0] if w else ""
                    vals[k] = re.sub(r"\$\{(GRUB_[A-Z0-9_]+)\}|\$(GRUB_[A-Z0-9_]+)\b",
                                     lambda m: vals.get(m.group(1) or m.group(2), ""), raw_val)
    return vals


def main():
    root = sys.argv[1]
    if root in ("", "/") or not os.path.isdir(os.path.join(root, "boot", "grub")):
        print("stand-in update-grub: bad root %r" % root, file=sys.stderr)
        return 2
    try:
        mode = open(os.path.join(root, "update-grub.mode")).read().strip() or "ok"
    except OSError:
        mode = "ok"
    with open(os.path.join(root, "update-grub.calls"), "a") as f:
        f.write("%f %s\n" % (time.time(), mode))
    v = values(root)
    with open(os.path.join(HERE, "fixtures", "grub.cfg")) as f:
        text = f.read()
    style = v.get("GRUB_TIMEOUT_STYLE", "menu") or "menu"
    cmdline = " ".join(x for x in (v.get("GRUB_CMDLINE_LINUX", ""), v.get("GRUB_CMDLINE_LINUX_DEFAULT", "quiet splash")) if x.strip())
    text = (text.replace("@DEFAULT@", v.get("GRUB_DEFAULT", "0"))
            .replace("@RECORDFAIL@", v.get("GRUB_RECORDFAIL_TIMEOUT", "30") or "30")
            .replace("@STYLE@", style).replace("@TIMEOUT@", v.get("GRUB_TIMEOUT", "5") or "5")
            .replace("ro  quiet splash mitigations=off", "ro  " + (cmdline or "quiet splash")))
    out = os.path.join(root, "boot", "grub", "grub.cfg")
    try:
        old = open(out).read()
    except OSError:
        old = None
    dis = v.get("GRUB_DISABLE_OS_PROBER", "auto") or "auto"
    prober = not (dis == "true" or (dis == "auto" and old is not None and "osprober" not in old))
    if not prober and mode != "keepprober":
        a = text.index("### BEGIN /etc/grub.d/30_os-prober ###")
        b = text.index("### END /etc/grub.d/30_os-prober ###")
        text = text[:a] + "### BEGIN /etc/grub.d/30_os-prober ###\n" + text[b:]
    print("Sourcing file `/etc/default/grub'")
    print("Generating grub configuration file ...")
    if mode == "fail":
        with open(out, "w") as f:
            f.write(text[: len(text) // 3])
        print("error: syntax error (stand-in)", file=sys.stderr)
        return 1
    if mode == "bad":
        text = "\n".join(ln for ln in text.splitlines() if "menuentry" not in ln and "submenu" not in ln)
    if mode == "nodefault":
        text = text.replace('set default="%s"' % v.get("GRUB_DEFAULT", "0"), "")
    if mode == "dropmit":
        text = text.replace(" mitigations=off", "")
    with open(out, "w") as f:
        f.write(text)
    if prober:
        print("Found Windows Boot Manager on /dev/sdc3@/efi/Microsoft/Boot/bootmgfw.efi")
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
