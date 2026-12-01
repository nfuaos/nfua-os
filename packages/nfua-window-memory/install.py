#!/usr/bin/env python3
"""User-space install of nfua-window-memory (no root part, no unit, no autostart: the recorder is
started by the user's own launchers, one per window).

    install.py             ~/.local/bin/nfua-window-memory -> this folder's program, the old command
                           name ~/.local/bin/window-memory pointed at it too (compat alias until phase 4),
                           and the spots moved from the old folder (nfua-window-memory --migrate)
    install.py --dry-run   prints what it would do, changes nothing
    install.py --status    JSON: the two links, where the spots are; exit 0 when installed
    install.py --undo      puts back what the two links were before the install (the record in
                           $XDG_STATE_HOME/nfua/window-memory/install.json); the spots stay in the new
                           folder, the old path stays a link to it, which older builds read and write too
    install.py --system --destdir DIR
                           the package layout for the distro (nfua_common Stage, contract K1):
                             DIR/usr/lib/nfua/nfua-window-memory/nfua-window-memory
                             DIR/usr/lib/nfua/nfua-window-memory/LICENSE
                             DIR/usr/bin/nfua-window-memory
                           No home folder, no examples, no autostart, no systemd unit.

A plain file (not a link) at either path is the user's own and is left alone (reported).
Refused as root (user space only), inside a test harness with the account's real home, and
from an AI agent session against the real home (M-110/M-126).
"""
import json
import os
import pwd
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
NAME = "nfua-window-memory"
OLD_NAMES = ("window-memory",)
PROG = os.path.join(HERE, NAME)


def _library():
    """nfua_common: $NFUA_COMMON (if valid), the library repo next to this one, or installed."""
    for d in (os.environ.get("NFUA_COMMON"), os.path.join(os.path.dirname(HERE), "nfua-common")):
        if d and os.path.isdir(os.path.join(d, "nfua_common")):
            if d not in sys.path:
                sys.path.insert(0, d)
            break


def _inside(path, top):
    p, t = os.path.realpath(path), os.path.realpath(top)
    return p == t or p.startswith(t.rstrip(os.sep) + os.sep)


def paths(environ=None):
    e = os.environ if environ is None else environ
    home = e.get("HOME") or os.path.expanduser("~")
    state_home = e.get("XDG_STATE_HOME") or os.path.join(home, ".local", "state")
    bindir = os.path.join(home, ".local", "bin")
    return {"home": home, "bin": bindir,
            "links": [os.path.join(bindir, n) for n in (NAME,) + OLD_NAMES],
            "record": os.path.join(state_home, "nfua", "window-memory", "install.json"),
            "spots": os.path.join(state_home, "nfua", "window-memory", "spots"),
            "old_spots": os.path.join(state_home, "window-memory")}


def refusal(environ=None, euid=None, real_home=None):
    """Why this install must not run here, or None."""
    e = os.environ if environ is None else environ
    if (os.geteuid() if euid is None else euid) == 0:
        return "user space only: run it as the user, not as root"
    real = real_home or pwd.getpwuid(os.getuid()).pw_dir
    real_rp = os.path.realpath(real)
    home = e.get("HOME") or ""
    home_rp = os.path.realpath(home) if home else ""
    targets_real = (
        not home_rp
        or home_rp == real_rp
        or any(
            _inside(p, top)
            for p, top in (
                (e.get("XDG_STATE_HOME") or (os.path.join(home, ".local", "state") if home else ""), os.path.join(real, ".local")),
                (e.get("XDG_CONFIG_HOME") or (os.path.join(home, ".config") if home else ""), os.path.join(real, ".config")),
                (os.path.join(home, ".local", "bin") if home else "", os.path.join(real, ".local")),
            )
            if p
        )
    )
    if targets_real:
        if any(e.get(m) for m in ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY", "NFUA_COMMON_HIDDEN",
                                  "NFUA_COMMON_INSTALL_FENCE", "NFUA_SHELL_INSIDE_TEST")):
            return "inside a test harness with the account's real home: use a throwaway HOME"
        _library()
        try:
            from nfua_common import automation
        except ImportError:
            return "nfua_common.automation is required to verify non-agent session before changing the real home"
        marked = automation.keys(e)
        if marked:
            return "from a %s (%s set) with the real home: use a throwaway HOME or deploy with env -i" % (
                automation.label(), marked[0]
            )
    return None


def read_record(p):
    try:
        with open(p["record"]) as f:
            r = json.load(f)
        return r if isinstance(r, dict) else {}
    except (OSError, ValueError):
        return {}


def status(p):
    links = {}
    for link in p["links"]:
        if os.path.islink(link):
            links[link] = os.readlink(link)
        elif os.path.exists(link):
            links[link] = "(a plain file: the user's own)"
        else:
            links[link] = None
    ok = all(os.path.islink(l) and os.path.realpath(l) == os.path.realpath(PROG) for l in p["links"])
    old = p["old_spots"]
    return {"installed": ok, "program": PROG, "links": links, "spots": p["spots"],
            "spots_exist": os.path.isdir(p["spots"]),
            "old_path": old, "old_path_link": os.readlink(old) if os.path.islink(old) else None,
            "old_path_folder": os.path.isdir(old) and not os.path.islink(old)}


def plan(p):
    """[(action, link, target)]: what install() does."""
    out = []
    for link in p["links"]:
        if os.path.islink(link):
            if os.readlink(link) == PROG:
                out.append(("keep", link, PROG))
            else:
                out.append(("replace", link, PROG))
        elif os.path.exists(link):
            out.append(("leave (plain file)", link, None))
        else:
            out.append(("create", link, PROG))
    return out


def install(p, dry):
    rec = read_record(p)
    before = rec.get("before", {})
    for action, link, target in plan(p):
        print("%s %s%s" % (action, link, " -> " + target if target else ""))
        if dry or action in ("keep", "leave (plain file)"):
            continue
        if link not in before:
            before[link] = os.readlink(link) if os.path.islink(link) else None
        os.makedirs(os.path.dirname(link), exist_ok=True)
        tmp = "%s.tmp%d" % (link, os.getpid())
        os.symlink(PROG, tmp)
        os.replace(tmp, link)
    if os.path.isdir(p["old_spots"]) and not os.path.islink(p["old_spots"]) and not os.path.exists(p["spots"]):
        print("move the spots %s -> %s (a link stays at the old path)" % (p["old_spots"], p["spots"]))
    if dry:
        print("(dry run: nothing changed)")
        return 0
    os.makedirs(os.path.dirname(p["record"]), mode=0o700, exist_ok=True)
    tmp = p["record"] + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"program": PROG, "before": before}, f, indent=1)
    os.replace(tmp, p["record"])
    r = subprocess.run([sys.executable, PROG, "--migrate"], capture_output=True, text=True, timeout=30)
    print("spots:", (r.stdout.strip() or r.stderr.strip() or "?"))
    return 0 if r.returncode == 0 and r.stdout.strip() != "failed" else 1


def undo(p, dry):
    rec = read_record(p)
    before = rec.get("before", {})
    for link in p["links"]:
        if not (os.path.islink(link) and os.readlink(link) == PROG):
            print("leave %s (not this install's link)" % link)
            continue
        old = before.get(link)
        if old:
            print("restore %s -> %s" % (link, old))
            if not dry:
                tmp = "%s.tmp%d" % (link, os.getpid())
                os.symlink(old, tmp)
                os.replace(tmp, link)
        else:
            print("remove %s" % link)
            if not dry:
                os.unlink(link)
    print("the spots stay in %s (the old path is a link to it)" % p["spots"])
    if dry:
        print("(dry run: nothing changed)")
    elif os.path.exists(p["record"]):
        os.unlink(p["record"])
    return 0


def system(st):
    """install.py --system --destdir DIR (nfua_common.installer.Stage): the package layout."""
    app = st.app_dir()
    st.file(app + "/" + NAME, PROG, 0o755)
    st.file(app + "/LICENSE", os.path.join(HERE, "LICENSE"))
    st.launcher(NAME, script=NAME)
    return 0


def _no_user_step():
    return 2


def main(argv):
    if "--system" in argv:
        _library()
        from nfua_common import installer
        return installer.main_flags(argv, _no_user_step, _no_user_step, system=system, app=NAME)
    p = paths()
    if "--status" in argv:
        st = status(p)
        print(json.dumps(st, indent=1))
        return 0 if st["installed"] else 1
    dry = "--dry-run" in argv
    if not dry:
        why = refusal()
        if why:
            print("install.py: refused: " + why, file=sys.stderr)
            return 3
    if "--undo" in argv:
        return undo(p, dry)
    return install(p, dry)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
