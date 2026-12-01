"""Stand-ins for apt-get, apt-cache, dpkg-query and check-patches in the tests. They act ONLY on the fake
package world $NFUA_INSTALL_ROOT/standin/world.json (never "/"), print what the real tools print (LC_ALL=C
form, the parts App Installer reads), and append every call to $STANDIN_LOG.
# nfua-harness: exempt (started by the tests with their own environment; writes only under $NFUA_INSTALL_ROOT)

world.json: {"packages": {name: {"installed": ver|null, "candidate": ver|null, "summary", "description",
  "depends": [...], "new_depends": [...] (added by its update), "conflicts": [...], "size", "isize" (KB),
  "section", "held", "auto", "essential", "security", "phased", "snap", "homepage"}},
  "pending": {name: version} (become candidates at the next `apt-get update`),
  "update_fail": true (apt-get update cannot reach the mirror: exit 100),
  "slow": seconds per downloaded package, "fail": name (dpkg fails on it), "patches": "ok"|"overwritten"}
"""
import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import time

sys.stdout.reconfigure(line_buffering=True)            # like apt: each line as it happens
name, args = os.path.basename(sys.argv[1]), sys.argv[2:]
R = os.environ.get("NFUA_INSTALL_ROOT", "")
if not R or os.path.realpath(R) == "/" or not os.path.isdir(os.path.join(R, "standin")):
    sys.stderr.write("%s stand-in: refused, no fake root\n" % name)
    sys.exit(3)
WORLD = os.path.join(R, "standin", "world.json")
if os.environ.get("STANDIN_LOG"):
    with open(os.environ["STANDIN_LOG"], "a") as f:
        f.write(json.dumps({"cmd": name, "args": args, "uid": os.getuid(), "t": time.time(),
                            "restore": {k: v for k, v in os.environ.items() if k.startswith("NFUA_RESTORE_")}}) + "\n")


def load():
    with open(WORLD) as f:
        return json.load(f)


def save(w):
    tmp = WORLD + ".tmp"
    with open(tmp, "w") as f:
        json.dump(w, f, indent=1)
    os.replace(tmp, WORLD)


def vkey(v):
    v = v or ""
    epoch, _c, rest = v.rpartition(":")
    parts = re.findall(r"\d+|[A-Za-z]+|~|[^\dA-Za-z~]", rest)
    out = [int(epoch or 0)]
    for p in parts:
        out.append((2, int(p), "") if p.isdigit() else ((0, 0, "") if p == "~" else (1, 0, p)))
    return out


def newer(a, b):
    return vkey(a) > vkey(b)


def origin(p):
    if p.get("origin"):
        return p["origin"]
    return "Standin:1.0/test-security, Standin:1.0/test-updates" if p.get("security") else "Standin:1.0/test"


# ------------------------------------------------------------------------------------------- apt-cache
if name == "apt-cache":
    w = load()["packages"]
    a = [x for x in args if x != "--"]
    if a[:1] == ["search"]:
        pats = [x for x in a[1:] if not x.startswith("--")]
        names_only = "--names-only" in a
        for n in sorted(w):
            p = w[n]
            if not p.get("candidate"):
                continue
            hay = n if names_only else n + " " + p.get("summary", "") + " " + p.get("description", "")
            if all(re.search(x, hay, re.I) for x in pats):
                print("%s - %s" % (n, p.get("summary", "")))
        sys.exit(0)
    if a[:1] == ["show"]:
        found = False
        for n in [x for x in a[1:] if not x.startswith("--")]:
            p = w.get(n)
            if not p or not p.get("candidate"):
                sys.stderr.write("N: Unable to locate package %s\n" % n)
                continue
            found = True
            deps = list(p.get("depends", [])) + (["snapd"] if p.get("snap") else [])
            print("Package: %s" % n)
            print("Version: %s" % p["candidate"])
            print("Section: %s" % p.get("section", "misc"))
            print("Installed-Size: %d" % p.get("isize", 100))
            print("Maintainer: Test Maintainers <maint@example.invalid>")
            print("Architecture: amd64")
            if deps:
                print("Depends: %s" % ", ".join(deps))
            if p.get("essential"):
                print("Essential: yes")
            print("Size: %d" % p.get("size", 1000))
            if p.get("homepage"):
                print("Homepage: %s" % p["homepage"])
            print("Description: %s" % p.get("summary", ""))
            for line in (p.get("description") or "").split("\n"):
                print(" " + (line or "."))
            print()
        sys.exit(0 if found else 100)
    if a[:1] == ["policy"]:
        for n in a[1:]:
            p = w.get(n, {})
            print("%s:\n  Installed: %s\n  Candidate: %s" % (n, p.get("installed") or "(none)",
                                                              p.get("candidate") or "(none)"))
        sys.exit(0)
    if a[:1] == ["madison"]:
        for n in [x for x in a[1:] if not x.startswith("--")]:
            p = w.get(n)
            if not p:
                continue
            vers = []
            if p.get("candidate"):
                vers.append(p["candidate"])
            for v in p.get("archive", []):
                if v not in vers:
                    vers.append(v)
            for v in vers:
                print("%10s | %10s | http://archive.example.invalid/standin test/main amd64 Packages" % (n, v))
        sys.exit(0)
    sys.stderr.write("apt-cache stand-in: unsupported %s\n" % a)
    sys.exit(2)

# ------------------------------------------------------------------------------------------- dpkg
if name == "dpkg":
    if args[:1] == ["--compare-versions"]:
        os.execv("/usr/bin/dpkg", ["/usr/bin/dpkg"] + args)
    if args == ["--print-architecture"]:
        print("amd64")
        sys.exit(0)
    if args == ["--print-foreign-architectures"]:
        for arch in load().get("foreign_arches", []):
            print(arch)
        sys.exit(0)
    if len(args) == 2 and args[0] == "--add-architecture" and re.match(r"^[a-z0-9-]+$", args[1]):
        if os.environ.get("NFUA_STANDIN_AS_ROOT") != "1":
            sys.stderr.write("dpkg: error: requested operation requires superuser privilege\n")
            sys.exit(2)
        w = load()
        arches = w.setdefault("foreign_arches", [])
        if args[1] not in arches:
            arches.append(args[1])
            save(w)
        sys.exit(0)
    sys.stderr.write("dpkg stand-in: unsupported %s\n" % args)
    sys.exit(2)

# ------------------------------------------------------------------------------------------- dpkg-query
if name == "dpkg-query":
    if args[:2] != ["-W", "-f"] or len(args) < 3:
        sys.stderr.write("dpkg-query stand-in: unsupported %s\n" % args)
        sys.exit(2)
    import fnmatch
    fmt = args[2].replace("\\n", "\n").replace("\\t", "\t")
    pats = args[3:]
    w = load()["packages"]
    for n in sorted(w):
        p = w[n]
        if not p.get("installed") or (pats and not any(fnmatch.fnmatch(n, x) for x in pats)):
            continue
        base_, _c, arch_ = n.partition(":")              # like dpkg: libfoo:i386 is libfoo, architecture i386
        vals = {"Package": base_, "Architecture": arch_ or "amd64", "Version": p["installed"],
                "db:Status-Want": "hold" if p.get("held") else "install",
                "db:Status-Status": p.get("state", "installed"),
                "Installed-Size": str(p.get("isize", 400))}
        sys.stdout.write(re.sub(r"\$\{([^}]+)\}", lambda m: vals.get(m.group(1), ""), fmt))
    sys.exit(0)

# ------------------------------------------------------------------------------------------- nfua-restore (read only)
if name == "nfua-restore":
    try:
        with open(os.path.join(R, "standin", "restore.json")) as f:
            pts = json.load(f)
    except (OSError, ValueError):
        pts = []
    if args[:1] == ["--status"]:
        print(json.dumps({"enabled": True, "protection": True, "last_point": pts[-1] if pts else None}))
        sys.exit(0)
    print(json.dumps({"ok": False, "error": "Invalid", "message": "stand-in: only --status"}))
    sys.exit(2)

# ------------------------------------------------------------------------------------------- browsers
if name in ("xdg-open", "chromium-standin", "notify-send"):
    sys.exit(0)                                          # the call is in STANDIN_LOG; nothing opens

# ------------------------------------------------------------------------------------------- locales
if name in ("locale", "locale-gen", "localedef", "check-language-support"):
    LP = os.path.join(R, "standin", "locales.json")
    try:
        with open(LP) as f:
            lc = json.load(f)
    except (OSError, ValueError):
        lc = {"generated": ["en_US.utf8"], "langsupport": {}}
    if name == "locale":
        if args != ["-a"]:
            sys.exit(2)
        print("\n".join(["C", "C.utf8", "POSIX"] + lc["generated"]))
        sys.exit(0)
    if name == "check-language-support":
        lang = args[args.index("-l") + 1]
        inst = {n for n, p in load()["packages"].items() if p.get("installed")}
        pk = lc["langsupport"].get(lang, [])
        print(" ".join(p for p in pk if "--show-installed" in args or p not in inst))
        sys.exit(0)
    if os.environ.get("NFUA_STANDIN_AS_ROOT") != "1":
        print("%s: Permission denied (stand-in: not root)" % name)
        sys.exit(1)
    gen_path = os.path.join(R, "etc", "locale.gen")
    if name == "locale-gen":
        loc = args[0]
        with open(os.path.join(R, "usr/share/i18n/SUPPORTED")) as f:
            line = [l.strip() for l in f if l.split()[:1] == [loc]]
        if not line:
            print("Error: '%s' is not a supported language or locale" % loc)
            sys.exit(1)
        text = open(gen_path).read() if os.path.exists(gen_path) else ""
        if line[0] not in [l.strip() for l in text.splitlines()]:
            text += line[0] + "\n"
        with open(gen_path, "w") as f:
            f.write(text)
        print("Generating locales (this might take a while)...\n  %s... done\nGeneration complete." % loc)
        an = loc.replace(".UTF-8", ".utf8")
        if an not in lc["generated"]:
            lc["generated"].append(an)
    if name == "localedef":
        if args[:1] != ["--delete-from-archive"]:
            sys.exit(2)
        for an in args[1:]:
            if an in lc["generated"]:
                lc["generated"].remove(an)
    with open(LP, "w") as f:
        json.dump(lc, f)
    sys.exit(0)

# ------------------------------------------------------------------------------------------- systemctl
if name == "systemctl":
    SD = os.path.join(R, "standin", "systemd.json")
    try:
        with open(SD) as f:
            sd = json.load(f)
    except (OSError, ValueError):
        sd = {"enabled": [], "active": [], "reloads": 0}
    words = [a for a in args if not a.startswith("-")]
    cmd = words[0] if words else ""
    if "--user" in args:                              # the user's own systemd: no root needed
        ud = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"),
                          "systemd", "user")
        u_ = sd.setdefault("user", {"enabled": [], "active": [], "reloads": 0})
        if cmd == "daemon-reload":
            u_["reloads"] += 1
        elif cmd in ("enable", "disable"):
            for u in words[1:]:
                if cmd == "enable" and not os.path.isfile(os.path.join(ud, u)):
                    print("Failed to enable unit: Unit %s does not exist." % u)
                    sys.exit(1)
                for key in ("enabled",) + (("active",) if "--now" in args else ()):
                    if cmd == "enable" and u not in u_[key]:
                        u_[key].append(u)
                    if cmd == "disable" and u in u_[key]:
                        u_[key].remove(u)
        else:
            sys.stderr.write("systemctl stand-in: unsupported --user %s\n" % args)
            sys.exit(2)
        with open(SD, "w") as f:
            json.dump(sd, f)
        sys.exit(0)
    if cmd in ("enable", "disable", "daemon-reload") and os.environ.get("NFUA_STANDIN_AS_ROOT") != "1":
        print("Failed: Access denied (stand-in: not root)")
        sys.exit(1)
    if cmd == "daemon-reload":
        sd["reloads"] += 1
    elif cmd in ("enable", "disable"):
        for u in words[1:]:
            if not os.path.isfile(os.path.join(R, "etc/systemd/system", u)):
                print("Failed to %s unit: Unit %s does not exist." % (cmd, u))
                sys.exit(1)
            for key in ("enabled",) + (("active",) if "--now" in args else ()):
                lst = sd[key]
                if cmd == "enable" and u not in lst:
                    lst.append(u)
                if cmd == "disable" and u in lst:
                    lst.remove(u)
    elif cmd == "is-enabled":
        on = words[1] in sd["enabled"]
        print("enabled" if on else "disabled")
        sys.exit(0 if on else 1)
    elif cmd == "is-active":
        on = words[1] in sd["active"]
        print("active" if on else "inactive")
        sys.exit(0 if on else 3)
    else:
        sys.stderr.write("systemctl stand-in: unsupported %s\n" % args)
        sys.exit(2)
    with open(SD, "w") as f:
        json.dump(sd, f)
    sys.exit(0)

# ------------------------------------------------------------------------------------------- check-patches
if name == "check-patches":
    st = load()
    if "--fix" in args and st.get("patches_fix") == "needs-password":
        print("sudo: a password is required")
        sys.exit(1)
    if "--fix" in args:
        st["patches"] = "ok"
        save(st)
        print("fixed: /usr/lib/example/patched-file (stand-in)")
        sys.exit(0)
    if st.get("patches") == "overwritten":
        print("OVERWRITTEN  example-patch  /usr/lib/example/patched-file")
        sys.exit(1)
    print("OK  example-patch")
    sys.exit(0)

# ------------------------------------------------------------------------------------------- zsync
if name == "zsync":
    a = list(args)
    old = a[a.index("-i") + 1] if "-i" in a else None
    out = a[a.index("-o") + 1]
    url = a[-1]
    try:
        with open(os.path.join(R, "standin", "zsync.json")) as f:
            src = json.load(f).get(url)
    except (OSError, ValueError):
        src = None
    if not src:
        print("zsync: could not read control file from URL %s" % url)
        sys.exit(3)
    print("reading seed file %s" % old)
    with open(src, "rb") as f, open(out, "wb") as g:
        g.write(f.read())
    print("verifying download...checksum matches OK")
    sys.exit(0)

# ------------------------------------------------------------------------------------------- flatpak
if name == "flatpak":
    w = load()
    if not (w["packages"].get("flatpak") or {}).get("installed"):
        sys.stderr.write("flatpak: command not found (stand-in: the package is not installed)\n")
        sys.exit(127)
    FP = os.path.join(R, "standin", "flatpak.json")
    try:
        with open(FP) as f:
            fp = json.load(f)
    except (OSError, ValueError):
        fp = {"remotes": {}, "catalog": {}, "installed": {}}
    def fsave():
        with open(FP, "w") as f:
            json.dump(fp, f, indent=1)
    a = list(args)
    if a == ["--version"]:
        print("Flatpak 1.16.6")
        sys.exit(0)
    if "--user" in a:
        scope = "user"
        a.remove("--user")
    elif "--system" in a:
        scope = "system"
        a.remove("--system")
    else:
        sys.stderr.write("flatpak stand-in: refused, explicit --user or --system required\n")
        sys.exit(2)
    rems = fp.setdefault("remotes" if scope == "user" else "system_remotes", {})
    inst = fp.setdefault("installed" if scope == "user" else "system_installed", {})
    words = [x for x in a if not x.startswith("-")]
    cmd = words[0] if words else ""
    if cmd == "remotes":
        for n, u in rems.items():
            print("%s\t%s" % (n, u))
        sys.exit(0)
    if cmd == "remote-add":
        n, u = words[1], words[2]
        if u != "https://dl.flathub.org/repo/flathub.flatpakrepo":
            print("error: stand-in knows only Flathub")
            sys.exit(1)
        rems[n] = "https://dl.flathub.org/repo/"
        fsave()
        sys.exit(0)
    if "flathub" not in rems and cmd in ("search", "remote-info", "install", "remote-ls", "update"):
        print("error: No remote refs found for 'flathub'" if cmd != "search" else "")
        sys.exit(1 if cmd != "search" else 0)
    if cmd == "list":
        for i, v in sorted(inst.items()):
            print("%s\t%s\t%s\tflathub" % (i, fp["catalog"].get(i, {}).get("name", i), v))
        sys.exit(0)
    if cmd == "search":
        q = " ".join(words[1:]).lower()
        for i, c in sorted(fp["catalog"].items()):
            if q in (i + " " + c["name"] + " " + c["desc"]).lower():
                print("%s\t%s\t%s\t%s\tflathub" % (i, c["name"], c["desc"], c["version"]))
        sys.exit(0)
    if cmd == "remote-info":
        c = fp["catalog"].get(words[2])
        if not c:
            print("error: %s not found" % words[2])
            sys.exit(1)
        print("        ID: %s\n%s" % (words[2], c.get("metadata", "[Application]\nname=%s\n" % words[2])))
        sys.exit(0)
    if cmd == "install":
        i = words[2]
        if i not in fp["catalog"]:
            print("error: Nothing matches %s in remote flathub" % i)
            sys.exit(1)
        print("Installing %s" % i)
        inst[i] = fp["catalog"][i]["version"]
        fsave()
        print("Installation complete.")
        sys.exit(0)
    if cmd == "uninstall":
        i = words[1]
        if i not in inst:
            print("error: %s not installed" % i)
            sys.exit(1)
        del inst[i]
        fsave()
        print("Uninstall complete.")
        sys.exit(0)
    if cmd == "remote-ls":
        for i, v in sorted(inst.items()):
            nv = fp["catalog"].get(i, {}).get("version")
            if nv and nv != v:
                print("%s\t%s" % (i, nv))
        sys.exit(0)
    if cmd == "update":
        todo = words[1:] or list(inst)
        for i in todo:
            nv = fp["catalog"].get(i, {}).get("version")
            if i in inst and nv and nv != inst[i]:
                print("Updating %s" % i)
                inst[i] = nv
        fsave()
        print("Updates complete.")
        sys.exit(0)
    sys.stderr.write("flatpak stand-in: unsupported %s\n" % args)
    sys.exit(2)

# ------------------------------------------------------------------------------------------- gio (trash only)
if name == "gio":
    if args[:2] != ["trash", "--"] or len(args) != 3:
        sys.stderr.write("gio stand-in: only `gio trash -- PATH`\n")
        sys.exit(2)
    path = os.path.realpath(args[2]) if not os.path.islink(args[2]) else args[2]
    top = os.path.dirname(os.path.realpath(R))
    if not os.path.abspath(args[2]).startswith(top + os.sep):
        sys.stderr.write("gio stand-in: refused, outside the test folder\n")
        sys.exit(3)
    d = os.path.join(os.environ["HOME"], ".local", "share", "Trash", "files")
    os.makedirs(d, exist_ok=True)
    dest = os.path.join(d, os.path.basename(args[2]))
    n = 1
    while os.path.lexists(dest):
        n += 1
        dest = os.path.join(d, "%s.%d" % (os.path.basename(args[2]), n))
    os.rename(args[2], dest)
    sys.exit(0)

if name != "apt-get":
    sys.stderr.write("stand-in: unknown tool %s\n" % name)
    sys.exit(2)

# ------------------------------------------------------------------------------------------- apt-get
KNOWN_FLAGS = {"-s", "--yes", "--no-remove", "--allow-downgrades", "--only-upgrade", "--with-new-pkgs", "--reinstall"}
opts, words, status_fd = {}, [], None
flags = set()
it = iter(args)
for x in it:
    if x == "-o":
        k, _e, v = next(it).partition("=")
        opts[k] = v
        if k == "APT::Status-Fd":
            status_fd = int(v)
    elif x.startswith("-"):
        if x not in KNOWN_FLAGS:
            print("E: stand-in: refused option %s" % x)
            sys.exit(100)
        flags.add(x)
    else:
        words.append(x)
sim = "-s" in flags
cmd, targets = (words[0] if words else ""), words[1:]
if cmd == "download":
    # `apt-get download name=version` into the current folder: a real (tiny) .deb when the fake archive still
    # has that version (package's "archive": [versions]); never as anything but the test's own user
    for t_ in targets:
        n, _e, v = t_.partition("=")
        p = (load()["packages"].get(n) or {})
        if v not in p.get("archive", []) and v != p.get("candidate"):
            print("E: Version '%s' for '%s' was not found" % (v, n))
            sys.exit(100)
        import tempfile
        src = tempfile.mkdtemp(prefix="dl-", dir=os.path.join(R, "standin"))
        os.makedirs(os.path.join(src, "DEBIAN"))
        base_, _c, arch_ = n.partition(":")
        arch_ = arch_ or "amd64"
        with open(os.path.join(src, "DEBIAN", "control"), "w") as f:
            f.write("Package: %s\nVersion: %s\nArchitecture: %s\nMaintainer: T <t@example.invalid>\n"
                    "Description: downloaded %s\n x\n" % (base_, v, arch_, n))
        out = os.path.join(os.getcwd(), "%s_%s_%s.deb" % (base_, v.replace(":", "%3a"), arch_))
        subprocess.run(["dpkg-deb", "--build", "--root-owner-group", src, out], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print("Get:1 http://archive.example.invalid/standin %s amd64 %s [1000 B]" % (n, v))
    sys.exit(0)
if cmd not in ("install", "remove", "purge", "upgrade", "full-upgrade", "autoremove", "update"):
    print("E: stand-in: refused command %r" % cmd)
    sys.exit(100)
if not sim and os.environ.get("NFUA_STANDIN_AS_ROOT") != "1":
    print("E: Could not open lock file /var/lib/dpkg/lock-frontend - open (13: Permission denied)")
    sys.exit(100)
status = os.fdopen(status_fd, "w", buffering=1) if status_fd is not None else None


def st(kind, what, pct, text):
    if status:
        status.write("%s:%s:%.4f:%s\n" % (kind, what, pct, text))


stop = {"now": False}
signal.signal(signal.SIGINT, lambda *_: stop.__setitem__("now", True))

world = load()
P = world["packages"]
if sim:
    print("NOTE: This is only a simulation!\n      apt-get needs root privileges for real execution.")
print("Reading package lists...")
if cmd == "update" and world.get("update_fail"):          # a mirror that cannot be reached
    print("Err:1 http://archive.example.invalid/standin test InRelease\n  Could not connect")
    print("E: Failed to fetch http://archive.example.invalid/standin/dists/test/InRelease")
    sys.exit(100)
if cmd == "update":
    lists = os.path.join(R, "var", "lib", "apt", "lists")
    os.makedirs(lists, exist_ok=True)
    for i, src in enumerate(("test", "test-updates", "test-security"), 1):
        if stop["now"]:
            print("E: interrupted")
            sys.exit(100)
        st("dlstatus", str(i), i * 33.0, "Retrieving file %d of 3" % i)
        print("Get:%d http://archive.example.invalid/standin %s InRelease" % (i, src))
        time.sleep(world.get("slow", 0))
    if stop["now"]:
        print("E: interrupted")
        sys.exit(100)
    for n, v in world.pop("pending", {}).items():
        P.setdefault(n, {"installed": None, "summary": n})["candidate"] = v
    # packages of an archive component appear once the component is on in the (fake) sources
    on = set()
    sd = os.path.join(R, "etc/apt/sources.list.d")
    for fn in (os.listdir(sd) if os.path.isdir(sd) else []):
        for line in open(os.path.join(sd, fn)):
            if line.startswith("Components:"):
                on |= set(line.split(":", 1)[1].split())
    for comp, pk in world.get("components", {}).items():
        for n, q in pk.items():
            if comp in on:
                P.setdefault(n, dict(q, installed=None))
    save(world)
    with open(os.path.join(lists, "standin_Packages"), "w") as f:
        f.write("updated %f\n" % time.time())
    vendor = world.get("update_fail_vendor")
    if vendor:
        print("Err:4 %s resolute InRelease\n  Could not connect" % vendor)
        print("E: Failed to fetch %s/dists/resolute/InRelease  Could not connect" % vendor.rstrip("/"))
        print("E: Some index files failed to download. They have been ignored, or old ones used instead.")
        sys.exit(100)
    print("Reading package lists... Done")
    sys.exit(0)
print("Building dependency tree...\nReading state information...")

inst, remv, downs, msgs, errors = [], [], [], [], []   # inst: (name, old, new, origin)
deb_fields = None


def need(n, why_new=True):
    p = P.get(n)
    if not p or not p.get("candidate"):
        errors.append("Unable to locate package %s" % n)
        return
    if p.get("needs_i386") and "i386" not in world.get("foreign_arches", []):
        errors.append("Package '%s' has no installation candidate (missing i386 architecture)" % n)
        return
    if any(i[0] == n for i in inst):
        return
    if p.get("installed") == p["candidate"]:
        return
    inst.append((n, p.get("installed"), p["candidate"], origin(p)))
    for d in p.get("depends", []):
        if not (P.get(d) or {}).get("installed"):
            need(d)
    for c in p.get("conflicts", []):
        if (P.get(c) or {}).get("installed") and c not in [r[0] for r in remv]:
            remv.append((c, P[c]["installed"]))


def rdeps(n, acc):
    for m, q in P.items():
        if q.get("installed") and n in q.get("depends", []) and m not in acc:
            acc.append(m)
            rdeps(m, acc)
    return acc


def autoremovable(after_remove=()):
    gone = set(after_remove) | {r[0] for r in remv}
    out = []
    for n, p in P.items():
        if p.get("installed") and p.get("auto") and n not in gone:
            if not any(q.get("installed") and m not in gone and n in q.get("depends", []) for m, q in P.items()):
                out.append(n)
    return sorted(out)


def new_conflicts(p):
    for c in p.get("new_conflicts", []):
        if (P.get(c) or {}).get("installed") and c not in [r[0] for r in remv]:
            remv.append((c, P[c]["installed"]))


kept, phased = [], []
if cmd == "install" and "--only-upgrade" in flags:
    for n in targets:
        p = P.get(n)
        if not p or not p.get("installed"):
            msgs.append("Skipping %s, it is not installed and only upgrades are requested." % n)
        elif p.get("candidate") and newer(p["candidate"], p["installed"]):
            if p.get("held"):
                msgs.append("%s is held; it stays as it is." % n)
                kept.append(n)
            else:
                inst.append((n, p["installed"], p["candidate"], origin(p)))
                for d in p.get("new_depends", []):
                    if not (P.get(d) or {}).get("installed"):
                        need(d)
                new_conflicts(p)
        else:
            msgs.append("%s is already the newest version (%s)." % (n, p["installed"]))
elif cmd == "install" and "--reinstall" in flags:
    for n in targets:
        p = P.get(n)
        if not p or not p.get("installed"):
            errors.append("Unable to locate package %s" % n)
        else:
            inst.append((n, p["installed"], p["installed"], origin(p)))
elif cmd == "install":
    for n in targets:
        if n.endswith("-") and not n.startswith("/"):        # apt's "remove this one in the same go"
            q = P.get(n[:-1])
            if q and q.get("installed") and n[:-1] not in [r[0] for r in remv]:
                remv.append((n[:-1], q["installed"]))
            continue
        if n.startswith("/"):
            r = subprocess.run(["dpkg-deb", "-f", n, "Package", "Version", "Depends", "Architecture"],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            if r.returncode != 0:
                errors.append("Invalid archive %s" % n)
                continue
            f = dict(l.split(": ", 1) for l in r.stdout.splitlines() if ": " in l)
            deb_fields = f
            pn, pv = f["Package"], f["Version"]
            if f.get("Architecture") not in (None, "amd64", "all"):
                pn = "%s:%s" % (pn, f["Architecture"])      # a foreign-architecture copy is its own package
            old = (P.get(pn) or {}).get("installed")
            inst.append((pn, old, pv, "local-deb"))
            if old and newer(old, pv):
                downs.append(pn)
            for d in [x.strip().split()[0] for x in f.get("Depends", "").split(",") if x.strip()]:
                if not (P.get(d) or {}).get("installed"):
                    need(d)
            continue
        p = P.get(n)
        if p and p.get("installed") and p.get("installed") == p.get("candidate"):
            msgs.append("%s is already the newest version (%s)." % (n, p["installed"]))
            continue
        if p and p.get("held") and p.get("installed"):
            errors.append("Held packages were changed and -y was used without --allow-change-held-packages.")
            continue
        need(n)
elif cmd in ("remove", "purge"):
    for n in targets:
        p = P.get(n)
        if not p or not p.get("installed"):
            msgs.append("Package '%s' is not installed, so not removed" % n)
            continue
        if p.get("essential"):
            errors.append("Unable to satisfy dependencies. Reached two conflicting assignments:")
            continue
        for m in [n] + rdeps(n, []):
            if m not in [r[0] for r in remv]:
                remv.append((m, P[m]["installed"]))
elif cmd in ("upgrade", "full-upgrade"):
    for n in sorted(P):
        p = P[n]
        if p.get("installed") and p.get("candidate") and newer(p["candidate"], p["installed"]):
            if p.get("held"):
                kept.append(n)
            elif p.get("phased"):
                phased.append(n)
            elif cmd == "upgrade" and (p.get("needs_full_upgrade") or (p.get("new_depends") and "--with-new-pkgs" not in flags)):
                kept.append(n)
            else:
                inst.append((n, p["installed"], p["candidate"], origin(p)))
                for d in p.get("new_depends", []):
                    if not (P.get(d) or {}).get("installed"):
                        need(d)
                new_conflicts(p)
elif cmd == "autoremove":
    remv = [(n, P[n]["installed"]) for n in autoremovable()]

for m in msgs:
    print(m)
if errors:
    for e in errors:
        print("E: " + e)
    sys.exit(100)
print("Solving dependencies...")
ar = autoremovable() if cmd != "autoremove" else []
if ar:
    print("The following packages were automatically installed and are no longer required:\n  " + " ".join(ar))
    print("Use 'apt autoremove' to remove them.")
if kept:
    print("The following packages have been kept back:\n  " + " ".join(kept))
if phased:
    print("The following upgrades have been deferred due to phasing:\n  " + " ".join(phased))
if remv:
    print("The following packages will be REMOVED:\n  " + " ".join(r[0] for r in remv))
new = [i for i in inst if not i[1]]
ups = [i for i in inst if i[1] and i[0] not in downs]
if new:
    print("The following NEW packages will be installed:\n  " + " ".join(i[0] for i in new))
if ups:
    print("The following packages will be upgraded:\n  " + " ".join(i[0] for i in ups))
if downs:
    print("The following packages will be DOWNGRADED:\n  " + " ".join(downs))
print("%d upgraded, %d newly installed, %s%d to remove and %d not upgraded." % (
    len(ups), len(new), ("%d downgraded, " % len(downs)) if downs else "", len(remv), len(kept) + len(phased)))
if remv and "--no-remove" in flags:
    print("E: Packages need to be removed but remove is disabled.")
    sys.exit(100)
if downs and not sim and "--allow-downgrades" not in flags:
    print("E: Packages were downgraded and -y was used without --allow-downgrades.")
    sys.exit(100)
if not sim and (inst or remv) and "--yes" not in flags:
    print("Do you want to continue? [Y/n] Abort.")
    sys.exit(1)
purge = cmd == "purge"
if sim:
    for n, v in remv:
        print("%s %s [%s]" % ("Purg" if purge else "Remv", n, v))
    for n, old, newv, org in inst:
        print("Inst %s %s(%s %s [amd64])" % (n, "[%s] " % old if old else "", newv, org))
    for n, old, newv, org in inst:
        print("Conf %s (%s %s [amd64])" % (n, newv, org))
    sys.exit(0)

# the real run, on the fake world only
lock = open(os.path.join(R, "standin", "dpkg.lock"), "w")
fcntl.flock(lock, fcntl.LOCK_EX)
if world.get("restore_hook") and os.environ.get("NFUA_RESTORE_SKIP") != "1":
    rp = os.path.join(R, "standin", "restore.json")
    try:
        with open(rp) as f:
            pts = json.load(f)
    except (OSError, ValueError):
        pts = []
    if not pts or time.time() - pts[-1]["time"] > world.get("restore_rate", 1800):
        pts.append({"id": "20261120-%06d" % (len(pts) + 1), "time": time.time(),
                    "type": os.environ.get("NFUA_RESTORE_TYPE", "Install"),
                    "description": os.environ.get("NFUA_RESTORE_DESCRIPTION", "apt")})
        with open(rp, "w") as f:
            json.dump(pts, f)
        print("nfua-restore: restore point %s made" % pts[-1]["id"])
dl = [i for i in inst if i[3] != "local-deb"]
for k, (n, _o, v, _org) in enumerate(dl, 1):
    if stop["now"]:
        print("E: interrupted while downloading; nothing was changed")
        sys.exit(100)
    st("dlstatus", str(k), 100.0 * k / max(1, len(dl)), "Retrieving file %d of %d" % (k, len(dl)))
    print("Get:%d http://archive.example.invalid/standin %s amd64 %s [%d B]" % (k, n, v, P[n].get("size", 1000)))
    for _ in range(int(world.get("slow", 0) * 10)):
        if stop["now"]:
            break
        time.sleep(0.1)
if stop["now"]:
    print("E: interrupted while downloading; nothing was changed")
    sys.exit(100)
signal.signal(signal.SIGINT, signal.SIG_IGN)            # dpkg is not stopped half-way
steps = len(inst) + len(remv)
k = 0
for n, v in remv:
    k += 1
    st("pmstatus", n + ":amd64", 100.0 * k / steps, "Removing %s (amd64)" % n)
    print("Removing %s (%s) ..." % (n, v))
    if world.get("fail") == n:
        print("E: Sub-process /usr/bin/dpkg returned an error code (1)")
        sys.exit(100)
    P[n]["installed"] = None
    P[n].pop("state", None)
    if not P[n].get("candidate"):
        del P[n]
def debconf_ask(n, qs):
    """A package's questions the way debconf's passthrough frontend sends them (DEBCONF_PIPE), or debconf's
    defaults when the frontend is noninteractive. Returns {name: value}."""
    vals = {q["name"]: q.get("default", "") for q in qs}
    if os.environ.get("DEBIAN_FRONTEND") != "passthrough":
        return vals
    import socket
    c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    c.connect(os.environ["DEBCONF_PIPE"])
    f = c.makefile("rwb")

    def talk(*parts):
        f.write((" ".join(parts) + "\n").encode())
        f.flush()
        tag, _s, val = f.readline().decode().rstrip("\n").partition(" ")
        return tag, val
    talk("CAPB", "backup")
    for q in qs:
        talk("DATA", q["name"], "type", q["type"])
        talk("DATA", q["name"], "description", q["description"])
        if q.get("extended"):
            talk("DATA", q["name"], "extended_description", q["extended"].replace("\n", "\\n"))
        if q.get("choices"):
            talk("DATA", q["name"], "choices", q["choices"])
        if q.get("default"):
            talk("SET", q["name"], q["default"])
        talk("INPUT", "critical", q["name"])
    talk("GO")
    for q in qs:
        r, v = talk("GET", q["name"])
        if r == "0":
            vals[q["name"]] = v
    c.close()
    return vals


# like dpkg: a dependency is set up before the package that needs it
needed = {d for i in inst for d in (P.get(i[0]) or {}).get("depends", [])}
inst.sort(key=lambda i: 0 if i[0] in needed else 1)
for n, _o, v, org in inst:
    k += 1
    st("pmstatus", n + ":amd64", 100.0 * k / steps, "Installing %s (amd64)" % n)
    print("Unpacking %s (%s) ..." % (n, v))
    if P.get(n, {}).get("debconf") and P[n].get("answers", {}).get(P[n].get("needs_true", "")) != "true":
        got = debconf_ask(n, P[n]["debconf"])           # like debconf: an accepted question is not asked again
        need_ = P[n].get("needs_true")
        if need_ and got.get(need_) != "true" and P[n].get("decline_exit", 1) != 0:
            P[n]["installed"] = v
            P[n]["state"] = "half-configured"
            save(world)
            print("dpkg: error processing package %s (--configure):\n installed %s package post-installation "
                  "script subprocess returned error exit status 1" % (n, n))
            print("E: Sub-process /usr/bin/dpkg returned an error code (1)")
            sys.exit(100)
        P[n].setdefault("answers", {}).update(got)
        if need_ and got.get(need_) != "true":           # the real installer: exit 0, a README, no files
            P[n]["installed"] = v
            P[n].pop("state", None)
            print("user did not accept the licence")
            continue
    dd = P.get(n, {}).get("data_download")
    if dd:                                               # like update-notifier's downloader (a dpkg trigger)
        res_ = (dd.get("results") or ["ok"]).pop(0) if dd.get("results") else dd.get("result", "ok")
        save(world)
        print("Processing triggers for update-notifier-common ...")
        folder = R + dd["folder"]
        os.makedirs(folder, exist_ok=True)
        if res_ == "timeout":
            time.sleep(dd.get("seconds", 2))             # silence: nothing arrives, then the timeout
            print("Download failed: timed out")
            want = 0
        else:
            want = dd["count"] if res_ == "ok" else dd["count"] // 2
            if res_ != "ok":
                print("Download failed: connection reset")
        for i in range(want):
            open(os.path.join(folder, "Font%02d.ttf" % i), "w").write("x")
    if world.get("fail") == n:
        print("E: Sub-process /usr/bin/dpkg returned an error code (1)")
        save(world)
        sys.exit(100)
    p = P.setdefault(n, {"summary": (deb_fields or {}).get("Package", n), "candidate": None})
    p["installed"] = v
    if org != "local-deb":
        p["depends"] = sorted(set(p.get("depends", []) + p.pop("new_depends", [])))
    print("Setting up %s (%s) ..." % (n, v))
save(world)
sys.exit(0)
