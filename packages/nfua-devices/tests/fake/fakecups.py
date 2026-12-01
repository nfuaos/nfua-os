#!/usr/bin/env python3
"""Stand-in CUPS commands (lpstat, lpoptions, lpq, lpadmin, lp, cancel, cupsenable, cupsdisable,
lpinfo): one script, called through links of those names in tests/fake/bin. The print service
lives in the JSON file $FAKESYS_CUPS_STATE; every call is logged there under "calls". Output
follows real CUPS 2.4 in the C locale (recorded 2026-11-19 from a private cupsd)."""

import fcntl
import json
import os
import sys

ST = os.environ["FAKESYS_CUPS_STATE"]
DATE = "Thu Nov 19 05:52:14 2026"


def load():
    with open(ST) as f:
        return json.load(f)


def save(d):
    with open(ST + ".tmp", "w") as f:
        json.dump(d, f, indent=1)
    os.replace(ST + ".tmp", ST)


def q(v):
    return "'%s'" % v if (" " in v or not v) else v


def main():
    name = os.path.basename(sys.argv[0])
    args = sys.argv[1:]
    d = load()
    d.setdefault("calls", []).append([name] + args)
    save(d)
    P = d["printers"]
    running = d.get("running", False)
    if name == "lpstat" and args == ["-r"]:
        print("scheduler is running" if running else "scheduler is not running")
        return 0
    if not running:
        print("%s: Scheduler is not running." % name, file=sys.stderr)
        return 1
    fail = d.get("fail", {}).get(name)
    if fail:
        print("%s: %s" % (name, fail), file=sys.stderr)
        return 1
    if name == "lpstat":
        if args == ["-d"]:
            print("system default destination: %s" % d["default"] if d.get("default") else
                  "no system default destination")
        elif args == ["-e"]:
            for n in P:
                print(n)
        elif args == ["-l", "-o"]:
            for j in d["jobs"]:
                print("%-23s %-17s %-6d %s" % ("%s-%d" % (j["queue"], j["id"]), j["user"], j["size"], DATE))
                print("\tAlerts: %s" % ("job-hold-until-specified" if j.get("held") else "none"))
                print("\tqueued for %s" % j["queue"])
        else:
            print("lpstat: unknown option %s" % " ".join(args), file=sys.stderr)
            return 1
        return 0
    if name == "lpoptions":
        if args[:1] == ["-d"]:
            d["default"] = args[1]
            save(d)
            return 0
        if args[:1] == ["-p"] and len(args) == 2:
            p = P.get(args[1])
            if p is None:
                print("lpoptions: The printer or class does not exist.", file=sys.stderr)
                return 1
            print("copies=1 device-uri=%s printer-info=%s printer-is-accepting-jobs=true printer-is-shared=false "
                  "printer-location%s printer-make-and-model=%s printer-state=%d printer-state-reasons=%s "
                  "printer-uri-supported=ipp://localhost/printers/%s" % (
                      p["uri"], q(p.get("info", args[1])), ("=" + q(p["location"])) if p.get("location") else "",
                      q(p.get("model", "")), 5 if p.get("paused") else (4 if any(
                          j["queue"] == args[1] and j.get("printing") for j in d["jobs"]) else 3),
                      "paused" if p.get("paused") else "none", args[1]))
            return 0
        if args[:1] == ["-p"] and args[2:] == ["-l"]:
            opts = P[args[1]].get("options", {})
            ps, cm = opts.get("PageSize", "A4"), opts.get("ColorModel", "Gray")
            print("PageSize/Media Size: " + " ".join(("*" if v == ps else "") + v for v in ("A4", "Letter", "Legal")))
            print("ColorModel/Color Mode: " + " ".join(("*" if v == cm else "") + v for v in ("Gray", "RGB")))
            return 0
        if args[:1] == ["-p"] and "-o" in args:
            for i, a in enumerate(args):            # every -o NAME=VALUE (lpoptions takes several)
                if a == "-o" and i + 1 < len(args):
                    P[args[1]].setdefault("options", {}).update(dict([args[i + 1].split("=", 1)]))
            save(d)
            return 0
    if name == "lpq":
        n = args[1]
        print("%s is %s" % (n, "not ready" if P[n].get("paused") else "ready"))
        print("Rank    Owner   Job     File(s)                         Total Size")
        for i, j in enumerate([j for j in d["jobs"] if j["queue"] == n]):
            rank = "active" if j.get("printing") else ["1st", "2nd", "3rd"][min(i, 2)]
            print("%-7s %-7s %-7d %-31s %d bytes" % (rank, j["user"][:7], j["id"], j["title"], j["size"]))
        return 0
    if name == "lpadmin":
        if args[:1] == ["-x"]:
            if args[1] not in P:
                print("lpadmin: The printer or class does not exist.", file=sys.stderr)
                return 1
            del P[args[1]]
            d["jobs"] = [j for j in d["jobs"] if j["queue"] != args[1]]
            if d.get("default") == args[1]:
                d["default"] = None
        elif args[:1] == ["-p"]:
            n = args[1]
            uri = args[args.index("-v") + 1]
            P[n] = {"uri": uri, "info": args[args.index("-D") + 1] if "-D" in args else n, "model": "IPP Everywhere" if "everywhere" in args else ""}
        save(d)
        return 0
    if name == "cancel":
        if args[:1] == ["-a"]:
            d["jobs"] = [j for j in d["jobs"] if j["queue"] != args[1]]
        else:
            d["jobs"] = [j for j in d["jobs"] if "%s-%d" % (j["queue"], j["id"]) != args[0]]
        save(d)
        return 0
    if name == "lp" and args[:1] == ["-d"]:
        n = args[1]
        if n not in P:
            print("lp: The printer or class does not exist.", file=sys.stderr)
            return 1
        jid = max([j["id"] for j in d["jobs"]] + [100]) + 1
        d["jobs"].append({"queue": n, "id": jid, "user": "jdoe", "size": 4096,
                          "title": args[args.index("-t") + 1] if "-t" in args else os.path.basename(args[-1])})
        save(d)
        print("request id is %s-%d (1 file(s))" % (n, jid))
        return 0
    if name == "lp" and args[:1] == ["-i"]:
        for j in d["jobs"]:
            if "%s-%d" % (j["queue"], j["id"]) == args[1]:
                j["held"] = args[3] == "hold"
        save(d)
        return 0
    if name in ("cupsenable", "cupsdisable"):
        P[args[0]]["paused"] = name == "cupsdisable"
        save(d)
        return 0
    if name == "lpinfo":
        for dev in d.get("discover", []):
            print("Device: uri = %s\n        class = network\n        info = %s\n        make-and-model = %s\n"
                  "        device-id = \n        location = " % (dev["uri"], dev["info"], dev["make"]))
        return 0
    print("%s: not in the stand-in: %s" % (name, " ".join(args)), file=sys.stderr)
    return 1


if __name__ == "__main__":
    with open(ST + ".lock", "a") as _lk:      # one change at a time (fakesys.py takes it too)
        fcntl.flock(_lk, fcntl.LOCK_EX)
        sys.exit(main())
