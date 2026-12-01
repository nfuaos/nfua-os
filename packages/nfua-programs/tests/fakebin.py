#!/usr/bin/env python3
"""Stand-in package tools for the test sandbox: apt-get, apt-cache, apt-mark, dpkg-query, snap,
flatpak, pkexec, sudo, steam, check-patches, gio, git. One file; the name it is called by decides.

They work on a small fake package database ($NFUA_PROGRAMS_ROOT/fakedb.json) and on files
below $NFUA_PROGRAMS_ROOT only. Output formats follow the real tools (apt 3.2). Every call is
written to $NFUA_PROGRAMS_ROOT/calls.log (one JSON object per line). A changing call works
only "as root", which here means: started through the stand-in pkexec (polkit; the app's way
since Wave B2) or the stand-in sudo (kept only to prove the app never calls it).

They refuse to run outside a sandbox (no $NFUA_PROGRAMS_ROOT)."""

import fcntl
import json
import os
import re
import sys
import time

ROOT = os.environ.get("NFUA_PROGRAMS_ROOT") or ""
if not ROOT or not os.path.isfile(os.path.join(ROOT, "fakedb.json")):
    sys.stderr.write("fakebin: not in a test sandbox\n")
    sys.exit(97)
DB = os.path.join(ROOT, "fakedb.json")
NAME = os.path.basename(sys.argv[0])
ARGS = sys.argv[1:]
AS_ROOT = os.environ.get("FAKE_ROOT") == "1"
STEP = float(os.environ.get("FAKE_STEP_DELAY") or 0.03)


def load():
    with open(DB, encoding="utf-8") as f:
        return json.load(f)


def save(db):
    tmp = DB + ".tmp%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(db, f, indent=1)
    os.replace(tmp, DB)


def record():
    with open(os.path.join(ROOT, "calls.log"), "a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps({"tool": NAME, "argv": ARGS, "root": AS_ROOT}) + "\n")


def out(text=""):
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def err(text):
    sys.stderr.write(text + "\n")
    sys.stderr.flush()


def installed(db):
    return {n: p for n, p in db["packages"].items() if p.get("status", "ii") == "ii"}


# ------------------------------------------------------------------ sudo
def sudo():
    if ARGS[:2] != ["-n", "--"] or len(ARGS) < 3:
        err("sudo: stand-in accepts only: sudo -n -- command")
        return 1
    if load().get("sudo_denies"):
        err("sudo: a password is required")
        return 1
    env = dict(os.environ, FAKE_ROOT="1")
    os.execve(ARGS[2], ARGS[2:], env)


# ------------------------------------------------------------------ pkexec (polkit)
def pkexec():
    """pkexec --disable-internal-agent /absolute/program args...; the fake database's
    "pkexec_answer" plays polkit: "yes" (default), "dismissed" (the user closed the password
    window: 126) or "denied" (wrong password / not allowed / no agent: 127), with pkexec's own
    messages. The real pkexec and polkit are never involved."""
    if ARGS[:1] != ["--disable-internal-agent"] or len(ARGS) < 2 or not ARGS[1].startswith("/"):
        err("pkexec stand-in accepts only: pkexec --disable-internal-agent /absolute/program ...")
        return 2
    answer = load().get("pkexec_answer") or "yes"
    if answer == "dismissed":
        err("Error executing command as another user: Request dismissed")
        return 126
    if answer == "denied":
        err("Error executing command as another user: Not authorized\n\n"
            "This incident has been reported.")
        return 127
    env = dict(os.environ, FAKE_ROOT="1")
    os.execve(ARGS[1], ARGS[1:], env)


# ------------------------------------------------------------------ dpkg-query, apt-mark, apt-cache
FIELDS = {"binary:Package": lambda n, p: n, "Version": lambda n, p: p["version"],
          "Installed-Size": lambda n, p: str(p.get("size_kb", "")), "Priority": lambda n, p: p.get("priority", "optional"),
          "Essential": lambda n, p: "yes" if p.get("essential") else "no",
          "Section": lambda n, p: p.get("section", "misc"),
          "db:Status-Abbrev": lambda n, p: ("h" + p.get("status", "ii")[1:] if p.get("hold") else p.get("status", "ii")) + " ",
          "Maintainer": lambda n, p: p.get("maintainer", "Ubuntu Developers <ubuntu-devel-discuss@lists.ubuntu.com>"),
          "Homepage": lambda n, p: p.get("homepage", ""), "binary:Summary": lambda n, p: p.get("summary", ""),
          "source:Package": lambda n, p: p.get("source", n.split(":")[0]),
          "Architecture": lambda n, p: p.get("arch", "amd64")}


def dpkg_query():
    db = load()
    if ARGS[:1] == ["-W"]:
        fmt = next((a[3:] for a in ARGS if a.startswith("-f=")), "${binary:Package}\\t${Version}\\n")
        fmt = fmt.replace("\\t", "\t").replace("\\n", "\n")
        for n in sorted(db["packages"]):
            p = db["packages"][n]
            sys.stdout.write(re.sub(r"\$\{([^}]+)\}", lambda m: FIELDS.get(m.group(1), lambda n, p: "")(n, p), fmt))
        return 0
    if ARGS[:1] == ["-S"]:
        rc = 0
        for path in ARGS[1:]:
            owners = [n for n, p in sorted(installed(db).items())
                      if any(x == path or x.startswith(path.rstrip("/") + "/") for x in p.get("files", []))]
            if owners:
                out("%s: %s" % (", ".join(owners), path))
            else:
                err("dpkg-query: no path found matching pattern %s" % path)
                rc = 1
        return rc
    err("dpkg-query stand-in: unsupported " + " ".join(ARGS))
    return 2


def apt_mark():
    db = load()
    if ARGS == ["showmanual"]:
        for n, p in sorted(installed(db).items()):
            if not p.get("auto"):
                out(n.split(":")[0])
        return 0
    if ARGS == ["showhold"]:
        for n, p in sorted(installed(db).items()):
            if p.get("hold"):
                out(n)
        return 0
    err("apt-mark stand-in: read-only (showmanual, showhold)")
    return 2


def apt_cache():
    db = load()
    if ARGS[:1] != ["policy"]:
        return 2
    sites = {}
    for p in db["packages"].values():
        o = p.get("origin")
        if o:
            sites.setdefault(o, "https://repo.example/%s stable/main" % re.sub(r"\W+", "-", o).lower())
    if len(ARGS) == 1:
        out("Package files:")
        out(" 100 /var/lib/dpkg/status")
        out("     release a=now")
        for o, s in sorted(sites.items()):
            out(" 500 %s amd64 Packages" % s)
            out("     release v=26.04,o=%s,a=stable,n=stable,l=%s,c=main,b=amd64" % (o, o))
        out("Pinned packages:")
        return 0
    for n in ARGS[1:]:
        p = installed(db).get(n)
        if not p:
            continue
        out("%s:" % n)
        out("  Installed: %s" % p["version"])
        out("  Candidate: %s" % p["version"])
        out("  Version table:")
        out(" *** %s 500" % p["version"])
        if p.get("origin"):
            out("        500 %s amd64 Packages" % sites[p["origin"]])
        out("        100 /var/lib/dpkg/status")
    return 0


# ------------------------------------------------------------------ apt-get
def closure(db, names):
    """names plus every installed package that depends on one of them."""
    inst = installed(db)
    gone = set(names)
    changed = True
    while changed:
        changed = False
        for n, p in inst.items():
            if n not in gone and any(d in gone for d in p.get("depends", [])):
                gone.add(n)
                changed = True
    return gone


def orphans(db, gone):
    inst = {n: p for n, p in installed(db).items() if n not in gone}
    drop = set()
    changed = True
    while changed:
        changed = False
        for n, p in inst.items():
            if n in drop or not p.get("auto"):
                continue
            if not any(n in q.get("depends", []) for m, q in inst.items() if m not in drop):
                drop.add(n)
                changed = True
    return sorted(drop)


def wrap(names):
    line, lines = " ", []
    for n in names:
        if len(line) + len(n) + 1 > 78:
            lines.append(line)
            line = " "
        line += " " + n
    lines.append(line)
    return lines


def apt_get():
    db = load()
    sim = "-s" in ARGS or "--simulate" in ARGS
    flat = " ".join(ARGS)
    if "autoremove" in ARGS or "--auto-remove" in ARGS or "--autoremove" in ARGS or \
            "AutomaticRemove=true" in flat or any(a in ARGS for a in ("upgrade", "dist-upgrade", "full-upgrade", "update")):
        with open(os.path.join(ROOT, "FORBIDDEN-CALL"), "a") as f:
            f.write(flat + "\n")
        err("E: stand-in: a forbidden apt-get call was made: " + flat)
        return 99
    words, i = [], 0
    while i < len(ARGS):
        a = ARGS[i]
        if a == "-o":
            i += 2
            continue
        if not a.startswith("-"):
            words.append(a)
        i += 1
    verb, names = (words[0] if words else ""), words[1:]
    if verb not in ("remove", "purge", "install"):
        err("E: Invalid operation %s" % verb)
        return 100
    if sim:
        out("NOTE: This is only a simulation!")
        out("      apt-get needs root privileges for real execution.")
        out("      Keep also in mind that locking is deactivated,")
        out("      so don't depend on the relevance to the real current situation!")
    elif not AS_ROOT:
        err("E: Could not open lock file /var/lib/dpkg/lock-frontend - open (13: Permission denied)")
        err("E: Unable to acquire the dpkg frontend lock (/var/lib/dpkg/lock-frontend), are you root?")
        return 100
    elif db.get("lock"):
        err("E: Could not get lock /var/lib/dpkg/lock-frontend. It is held by process 4242 (apt-get)")
        err("E: Unable to acquire the dpkg frontend lock (/var/lib/dpkg/lock-frontend), is another process using it?")
        return 100
    out("Reading package lists...")
    out("Building dependency tree...")
    out("Reading state information...")
    if verb == "install":
        return apt_install(db, sim, names)
    out("Solving dependencies...")
    known = db["packages"]
    for n in names:
        if n not in known:
            err("E: Unable to locate package %s" % n)
            return 100
    inst = installed(db)
    targets = [n for n in names if n in inst]
    rc_only = [n for n in names if n not in inst]              # only configuration files left
    gone = sorted(closure(db, targets))
    left = orphans(db, set(gone))
    if left:
        out("The following package%s automatically installed and %s no longer required:"
            % (" was" if len(left) == 1 else "s were", "is" if len(left) == 1 else "are"))
        for l in wrap(left):
            out(l)
        out("Use 'apt autoremove' to remove %s." % ("it" if len(left) == 1 else "them"))
    installs = sorted({known[n]["replaced_by"] for n in gone if known[n].get("replaced_by")})
    if installs:
        out("The following NEW packages will be installed:")
        for l in wrap(installs):
            out(l)
    held = [n for n in gone if known[n].get("hold")]
    if held:
        out("The following held packages will be changed:")
        for l in wrap(held):
            out(l)
    star = "*" if verb == "purge" else ""
    todo = gone + [n for n in rc_only if verb == "purge"]
    if todo:
        out("The following packages will be REMOVED:")
        for l in wrap([n + star for n in todo]):
            out(l)
    out("0 upgraded, %d newly installed, %d to remove and 7 not upgraded." % (len(installs), len(todo)))
    if sim:
        for n in todo:
            out("%s %s [%s]" % ("Purg" if verb == "purge" else "Remv", n, known[n]["version"]))
        for n in installs:
            out("Inst %s (1.0 Ubuntu:26.04/resolute [amd64])" % n)
        return 0
    if held:
        err("E: Held packages were changed and -y was used without --allow-change-held-packages.")
        return 100
    if "--yes" not in ARGS and "-y" not in ARGS:
        err("E: stand-in: no --yes")
        return 100
    out("(Reading database ... 123456 files and directories currently installed.)")
    for n in todo:
        p = known[n]
        time.sleep(STEP)
        if n in inst:
            out("Removing %s (%s) ..." % (n, p["version"]))
            hold = os.environ.get("FAKE_HOLD")          # a test holds the run here until the file exists
            waited = 0.0
            while hold and not os.path.exists(hold) and waited < 120:
                time.sleep(0.05)
                waited += 0.05
            if p.get("fail"):
                out("dpkg: error processing package %s (--remove):" % n)
                out(" installed %s package pre-removal script subprocess returned error exit status 1" % n)
                out("Errors were encountered while processing:")
                out(" %s" % n)
                save(db)
                err("E: Sub-process /usr/bin/dpkg returned an error code (1)")
                return 100
            for f in p.get("files", []):
                try:
                    os.unlink(ROOT + f)
                except OSError:
                    pass
            try:
                os.unlink(ROOT + "/var/lib/dpkg/info/%s.list" % n)
            except OSError:
                pass
            if p.get("conffiles") and verb != "purge":
                p["status"] = "rc"
            else:
                if p.get("conffiles"):
                    out("Purging configuration files for %s (%s) ..." % (n, p["version"]))
                del known[n]
        else:
            out("Purging configuration files for %s (%s) ..." % (n, p["version"]))
            del known[n]
        save(db)
    out("Processing triggers for desktop-file-utils (0.28-1) ...")
    return 0


def apt_install(db, sim, names):
    if "--reinstall" not in ARGS or "--no-download" not in ARGS or len(names) != 1 or "=" not in names[0]:
        with open(os.path.join(ROOT, "FORBIDDEN-CALL"), "a") as f:
            f.write(" ".join(ARGS) + "\n")
        err("E: stand-in: install is only allowed as --reinstall --no-download name=version")
        return 99
    n, v = names[0].split("=", 1)
    p = installed(db).get(n)
    if not p or p["version"] != v:
        err("E: Version '%s' for '%s' was not found" % (v, n))
        return 100
    deb = ROOT + "/var/cache/apt/archives/%s_%s_%s.deb" % (n.split(":")[0], v.replace(":", "%3a"), p.get("arch", "amd64"))
    out("0 upgraded, 0 newly installed, 1 reinstalled, 0 to remove and 7 not upgraded.")
    if not os.path.isfile(deb):
        err("E: Unable to fetch some archives, maybe run apt update or try with --fix-missing?")
        return 100
    if sim:
        out("Inst %s [%s] (%s Ubuntu:26.04/resolute [amd64])" % (n, v, v))
        out("Conf %s (%s Ubuntu:26.04/resolute [amd64])" % (n, v))
        return 0
    time.sleep(STEP)
    out("Preparing to unpack .../%s ..." % os.path.basename(deb))
    out("Unpacking %s (%s) over (%s) ..." % (n, v, v))
    out("Setting up %s (%s) ..." % (n, v))
    p["repaired"] = p.get("repaired", 0) + 1
    save(db)
    return 0


# ------------------------------------------------------------------ snap, flatpak, others
def snap():
    db = load()
    if ARGS[:1] == ["list"]:
        out("Name        Version  Rev    Tracking       Publisher    Notes")
        for n, s in sorted(db.get("snaps", {}).items()):
            out("%-11s %-8s %-6s %-14s %-12s %s" % (n, s["version"], s["rev"], "latest/stable", s["publisher"], s.get("notes", "-")))
        return 0
    if ARGS[:1] == ["remove"]:
        names = [a for a in ARGS[1:] if not a.startswith("-")]
        if not AS_ROOT:
            err("error: access denied (try with sudo)")
            return 1
        for n in names:
            if n not in db.get("snaps", {}):
                err('error: snap "%s" is not installed' % n)
                return 1
            time.sleep(STEP)
            rev = db["snaps"][n]["rev"]
            del db["snaps"][n]
            for f in ("/var/lib/snapd/snaps/%s_%s.snap" % (n, rev),):
                try:
                    os.unlink(ROOT + f)
                except OSError:
                    pass
            for f in os.listdir(ROOT + "/var/lib/snapd/desktop/applications"):
                if f.startswith(n + "_"):
                    os.unlink(ROOT + "/var/lib/snapd/desktop/applications/" + f)
            out("%s removed%s" % (n, " (snapshot data purged)" if "--purge" in ARGS else ""))
        save(db)
        return 0
    return 2


def flatpak():
    db = load()
    if ARGS[:1] == ["list"]:
        runtime = "--runtime" in ARGS
        for f in db.get("flatpaks", []):
            if bool(f.get("runtime")) == runtime:
                out("\t".join([f["application"], f["name"], f["version"], f["size"], f["origin"], f["installation"], f["ref"]]))
        return 0
    if ARGS[:1] == ["uninstall"]:
        if "--unused" in ARGS or "--all" in ARGS:
            with open(os.path.join(ROOT, "FORBIDDEN-CALL"), "a") as fh:
                fh.write("flatpak " + " ".join(ARGS) + "\n")
            return 99
        ref = ARGS[-1]
        hit = [f for f in db.get("flatpaks", []) if f["ref"] == ref]
        if not hit:
            err("error: %s not installed" % ref)
            return 1
        if hit[0]["installation"] == "system" and not AS_ROOT:
            err("error: Flatpak system operation Uninstall not allowed for user")
            return 1
        time.sleep(STEP)
        db["flatpaks"].remove(hit[0])
        save(db)
        out("Uninstalling %s%s" % (ref, " (data deleted)" if "--delete-data" in ARGS else ""))
        out("Uninstall complete.")
        return 0
    return 2


def check_patches():
    for pkg, what in sorted(load().get("patches", {}).items()):
        out("OK          %-19s %s" % (pkg + "-patch", what))
        out("             OK          /usr/bin/%s  [%s 1.0]" % (pkg, pkg))
    return 0


def passthrough(real):
    os.execv(real, [real] + ARGS)


def main():
    record()
    if NAME == "sudo":
        return sudo()
    if NAME == "pkexec":
        return pkexec()
    if NAME == "dpkg-query":
        return dpkg_query()
    if NAME == "apt-mark":
        return apt_mark()
    if NAME == "apt-cache":
        return apt_cache()
    if NAME == "apt-get":
        return apt_get()
    if NAME == "snap":
        return snap()
    if NAME == "flatpak":
        return flatpak()
    if NAME == "check-patches":
        return check_patches()
    if NAME == "steam":
        out("steam stand-in: " + " ".join(ARGS))
        return 0
    if NAME == "gio":                       # the real Trash tool, inside the throwaway HOME only
        home = os.environ.get("HOME", "")
        for a in ARGS[2:] if ARGS[:2] == ["trash", "--"] else ["/"]:
            if not (a.startswith(home + "/") or a.startswith(ROOT + "/")) or home in ("", "/") or \
                    home == os.environ.get("REAL_HOME") or __import__("pwd").getpwuid(os.getuid()).pw_dir == home:
                err("gio stand-in: refusing %s (outside the sandbox)" % a)
                return 98
        return passthrough("/usr/bin/gio")
    if NAME == "git":
        return passthrough("/usr/bin/git")
    err("fakebin: unknown tool " + NAME)
    return 96


if __name__ == "__main__":
    sys.exit(main())
