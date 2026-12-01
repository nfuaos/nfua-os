"""Stand-ins for apt-get, journalctl, snap, flatpak, dpkg-query and nfua-restore in the tests. They act ONLY on the
fake tree in $NFUA_CLEANUP_ROOT (never "/"), and append every call to $STANDIN_LOG.
# nfua-harness: exempt (started by the tests with their own environment; writes only under $NFUA_CLEANUP_ROOT)
"""
import fnmatch
import json
import os
import re
import sys
import time

name, args = sys.argv[1], sys.argv[2:]
R = os.environ.get("NFUA_CLEANUP_ROOT", "")
if not R or os.path.realpath(R) == "/" or not os.path.isdir(os.path.join(R, "standin")):
    sys.stderr.write("%s stand-in: refused, no fake root\n" % name)
    sys.exit(3)
if os.environ.get("STANDIN_LOG"):
    with open(os.environ["STANDIN_LOG"], "a") as f:
        f.write(json.dumps({"cmd": name, "args": args, "uid": os.getuid(), "t": time.time()}) + "\n")


def at(p):
    return os.path.join(R, p.lstrip("/"))


def human(n):
    for u in "BKMGT":
        if n < 1024 or u == "T":
            return ("%d%s" % (n, u)) if u == "B" else ("%.1f%s" % (n, u))
        n /= 1024.0


def size_of(t):
    m = re.fullmatch(r"(\d+)([KMG]?)", t)
    return int(m.group(1)) * {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}[m.group(2)]


def journals():
    out = []
    for top, _d, files in os.walk(at("/var/log/journal")):
        for f in files:
            p = os.path.join(top, f)
            out.append((os.path.getmtime(p), os.path.getsize(p), p))
    return sorted(out)


def dpkg_rows():
    rows = []
    with open(at("/standin/dpkg.tsv")) as f:
        for line in f:
            if line.strip():
                rows.append(line.rstrip("\n").split("\t"))
    return rows


def dpkg_write(rows):
    with open(at("/standin/dpkg.tsv"), "w") as f:
        f.write("".join("\t".join(r) + "\n" for r in rows))


if name == "journalctl":
    if args == ["--disk-usage"]:
        tot = sum(s for _m, s, _p in journals())
        print("Archived and active journals take up %s in the file system." % human(tot))
        sys.exit(0)
    if len(args) == 1 and args[0].startswith("--vacuum-size="):
        limit = size_of(args[0].split("=", 1)[1])
        js = journals()
        tot = sum(s for _m, s, _p in js)
        for _m, s, p in js:
            if tot <= limit:
                break
            os.unlink(p)
            tot -= s
        sys.exit(0)
    if len(args) == 1 and args[0].startswith("--vacuum-time="):
        days = {"2weeks": 14, "1month": 30, "3months": 90, "6months": 180}[args[0].split("=", 1)[1]]
        for m, _s, p in journals():
            if time.time() - m > days * 86400:
                os.unlink(p)
        sys.exit(0)
    sys.exit(2)

if name == "apt-get":
    if args == ["clean"]:
        d = at("/var/cache/apt/archives")
        for sub in ("", "partial"):
            for f in os.listdir(os.path.join(d, sub)):
                p = os.path.join(d, sub, f)
                if f.endswith(".deb") and os.path.isfile(p):
                    os.unlink(p)
        sys.exit(0)
    clean_args = [a for a in args if a != "--no-install-recommends"]
    if clean_args[:2] == ["-s", "purge"]:
        pk = clean_args[2:]
        extra = []
        if os.path.exists(at("/standin/apt-extra")):
            extra = open(at("/standin/apt-extra")).read().split()
        inst = []
        if os.path.exists(at("/standin/apt-inst")):
            inst = open(at("/standin/apt-inst")).read().split()
        for p in inst:
            print("Inst %s [1.0]" % p)
        for p in pk + extra:
            print("Purg %s [1.0]" % p)
        sys.exit(0)
    if clean_args[:3] == ["purge", "-y", "-q"]:
        pk = set(clean_args[3:])
        dpkg_write([r for r in dpkg_rows() if r[0] not in pk])
        sys.exit(0)
    sys.exit(100)

if name == "dpkg-query":
    pats = [a for a in args if not a.startswith("-")]
    for r in dpkg_rows():
        if any(fnmatch.fnmatch(r[0], p) for p in pats):
            print("\t".join(r))
    sys.exit(0)

if name == "snap":
    rows = [l.split("\t") for l in open(at("/standin/snaps.tsv")).read().splitlines() if l.strip()]
    if args == ["list", "--all"]:
        print("Name    Version  Rev  Tracking  Publisher  Notes")
        for n, rev, notes in rows:
            print("%s  1.0  %s  latest/stable  canonical  %s" % (n, rev, notes if notes != "-" else "base"))
        sys.exit(0)
    if len(args) == 3 and args[0] == "remove" and args[2].startswith("--revision="):
        rev = args[2].split("=", 1)[1]
        keep = [r for r in rows if not (r[0] == args[1] and r[1] == rev)]
        if len(keep) == len(rows):
            sys.stderr.write("error: no such revision\n")
            sys.exit(1)
        with open(at("/standin/snaps.tsv"), "w") as f:
            f.write("".join("\t".join(r) + "\n" for r in keep))
        try:
            os.unlink(at("/var/lib/snapd/snaps/%s_%s.snap" % (args[1], rev)))
        except OSError:
            pass
        sys.exit(0)
    sys.exit(1)

if name == "flatpak":
    if not os.path.exists(at("/standin/flatpak.tsv")):
        sys.exit(127)                      # "not installed"
    rows = [l.split("\t") for l in open(at("/standin/flatpak.tsv")).read().splitlines() if l.strip()]
    if args[:3] == ["list", "--system", "--runtime"]:
        for kind, ref, size, uses in rows:
            if kind == "runtime":
                print("%s\t%s" % (ref, size))
        sys.exit(0)
    if args[:3] == ["list", "--system", "--app"]:
        for kind, ref, size, uses in rows:
            if kind == "app":
                print(uses)
        sys.exit(0)
    if args[:2] == ["uninstall", "--unused"]:
        used = {r[3] for r in rows if r[0] == "app"}
        keep = [r for r in rows if r[0] == "app" or r[1] in used]
        with open(at("/standin/flatpak.tsv"), "w") as f:
            f.write("".join("\t".join(r) + "\n" for r in keep))
        sys.exit(0)
    sys.exit(1)
if name == "notify-send":
    sys.exit(0)
if name == "systemctl":
    sp = at("/standin/systemctl.json")
    st = json.load(open(sp)) if os.path.exists(sp) else {"enabled": False, "active": False, "fail": ""}
    if args[:1] != ["--user"]:
        sys.exit(2)
    sub = args[1:]
    if st.get("fail") and sub and sub[0] in ("daemon-reload", "enable", "disable"):
        sys.stderr.write(st["fail"] + "\n")
        sys.exit(1)
    if sub == ["daemon-reload"]:
        sys.exit(0)
    if sub[:2] == ["enable", "--now"] and len(sub) == 3:
        st["enabled"] = True
        st["active"] = True
        json.dump(st, open(sp, "w"))
        sys.exit(0)
    if sub[:2] == ["disable", "--now"] and len(sub) == 3:
        st["enabled"] = False
        st["active"] = False
        json.dump(st, open(sp, "w"))
        sys.exit(0)
    if sub[:1] == ["is-enabled"] and len(sub) == 2:
        print("enabled" if st.get("enabled") else "disabled")
        sys.exit(0 if st.get("enabled") else 1)
    if sub[:1] == ["is-active"] and len(sub) == 2:
        print("active" if st.get("active") else "inactive")
        sys.exit(0 if st.get("active") else 3)
    sys.exit(2)
if name == "nfua-restore":
    # Restore points' command line: state in <root>/standin/restore.json {"enabled", "points" (newest first),
    # "used_bytes", "delete": "ok" | "NotAuthorized" | "Dismissed" | "Failed"}
    sp = at("/standin/restore.json")
    st = json.load(open(sp)) if os.path.exists(sp) else {"enabled": False, "points": []}
    if args == ["--status", "--json"]:
        print(json.dumps({"app": "nfua-restore", "protection": st["enabled"], "enabled": st["enabled"],
                          "points": len(st["points"]), "used_bytes": st.get("used_bytes"),
                          "last_point": st["points"][0]["id"] if st["points"] else None}, indent=1))
        sys.exit(0)
    if args == ["--list", "--json"]:
        print(json.dumps({"protection": st["enabled"], "enabled": st["enabled"], "points": st["points"]}, indent=1))
        sys.exit(0)
    if args[:1] == ["--delete"] and args[-1:] == ["--yes"]:
        ids = args[1:-1]
        how = st.get("delete", "ok")
        if not st["enabled"]:
            sys.stderr.write("nfua-restore: System protection is turned off.\n")
            sys.exit(4)
        if how != "ok":
            sys.stderr.write("nfua-restore: stand-in refusal %s\n" % how)
            sys.exit(4 if how in ("NotAuthorized", "Dismissed") else 1)
        have = [p["id"] for p in st["points"]]
        gone = [i for i in ids if i in have]
        st["points"] = [p for p in st["points"] if p["id"] not in gone]
        json.dump(st, open(sp, "w"))
        print("Deleting ...")
        print(json.dumps({"deleted": gone, "missing": [i for i in ids if i not in have]}, indent=1))
        sys.exit(0 if len(gone) == len(ids) else 1)
    sys.exit(2)
sys.exit(127)
