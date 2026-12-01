#!/usr/bin/python3
"""Stand-in for systemctl, journalctl, crontab, systemd-run and dpkg-query (called through links
of those names in $NFUA_TASKSCHED_BIN). systemd-run only runs Task Scheduler's root helper
(/bin/sh + its script) as the test user, with the /etc path moved under $NFUA_TASKSCHED_ETC;
state["polkit"] = "deny" makes every system change fail as polkit's refusal would. Reads and writes the JSON state in $NFUA_TASKSCHED_FAKE; never runs a
real tool. Every call is recorded in state["calls"]."""

import glob
import json
import os
import sys
import time

STATE = os.environ.get("NFUA_TASKSCHED_FAKE")


def load():
    with open(STATE) as f:
        return json.load(f)


def save(st):
    tmp = "%s.%d.tmp" % (STATE, os.getpid())
    with open(tmp, "w") as f:
        json.dump(st, f, indent=1)
    os.replace(tmp, STATE)


def unit_dir():
    return os.environ.get("NFUA_TASKSCHED_UNIT_DIR") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "systemd", "user")


def units(st, scope):
    u = st[scope]["units"]
    if scope == "user":
        for p in glob.glob(os.path.join(unit_dir(), "*.timer")) + glob.glob(os.path.join(unit_dir(), "*.service")):
            n = os.path.basename(p)
            u.setdefault(n, {"UnitFileState": "disabled", "ActiveState": "inactive", "SubState": "dead"})
            u[n]["FragmentPath"] = p
        for n in list(u):
            fp = u[n].get("FragmentPath", "")
            if fp.startswith(unit_dir()) and not os.path.exists(fp):
                del u[n]
    return u


def dropins(scope, n):
    if scope == "user":
        d = os.path.join(unit_dir(), n + ".d")
        return sorted(glob.glob(os.path.join(d, "*.conf")))
    etc = os.environ.get("NFUA_TASKSCHED_ETC", "")
    d = os.path.join(etc, "systemd", "system", n + ".d")
    return ["/etc/systemd/system/%s.d/%s" % (n, os.path.basename(p)) for p in sorted(glob.glob(os.path.join(d, "*.conf")))]


def systemctl(args, st):
    scope = "user" if "--user" in args else "system"
    a = [x for x in args if x not in ("--user", "--no-pager", "--no-block", "--plain", "--no-legend")]
    u = units(st, scope)
    if scope == "system":
        etc = os.environ.get("NFUA_TASKSCHED_ETC", "")
        for n in list(u):
            fp = u[n].get("FragmentPath", "")
            if fp.startswith("/etc/") and etc and not os.path.exists(os.path.join(etc, fp[5:])):
                del u[n]
    now = time.time()
    if not a:
        return 1
    verb = a[0]
    if verb == "list-unit-files":
        print(json.dumps([{"unit_file": n, "state": p.get("UnitFileState", "disabled"), "preset": "enabled"}
                          for n, p in sorted(u.items()) if n.endswith(".timer")]))
        return 0
    if verb == "list-timers":
        out = []
        for n, p in sorted(u.items()):
            if n.endswith(".timer") and p.get("ActiveState") == "active":
                out.append({"next": p.get("Next"), "left": p.get("Next"), "last": p.get("Last"),
                            "passed": 0, "unit": n, "activates": n[:-6] + ".service"})
        print(json.dumps(out))
        return 0
    if verb == "show":
        props = None
        names = []
        i = 1
        while i < len(a):
            if a[i] == "-p":
                props = a[i + 1].split(",")
                i += 2
                continue
            if a[i].startswith("--"):
                i += 1
                continue
            names.append(a[i])
            i += 1
        blocks = []
        for n in names:
            p = dict(u.get(n, {"LoadState": "not-found", "ActiveState": "inactive"}))
            p["Id"] = n
            p["DropInPaths"] = " ".join(dropins(scope, n))
            if n.endswith(".timer"):
                p.setdefault("Unit", n[:-6] + ".service")
                p.setdefault("Description", n)
                if p.get("Next") and p.get("ActiveState") == "active":
                    p["NextElapseUSecRealtime"] = "@%d" % (p["Next"] // 1000000)
                if p.get("Last"):
                    p["LastTriggerUSec"] = "@%d" % (p["Last"] // 1000000)
            lines = []
            for k in (props or sorted(p)):
                if k in ("Next", "Last"):
                    continue
                lines.append("%s=%s" % (k, p.get(k, "")))
            blocks.append("\n".join(lines))
        print("\n\n".join(blocks))
        return 0
    if verb in ("start", "stop", "enable", "disable", "restart", "daemon-reload", "mask", "unmask"):
        if scope != "user" and st.get("polkit", "allow") != "allow":
            print("Access denied (stand-in polkit: not authorized)", file=sys.stderr)
            return 4
        if verb == "daemon-reload":
            return 0
        names = [x for x in a[1:] if not x.startswith("--")]
        for n in names:
            if n not in u:
                print("Unit %s not found." % n, file=sys.stderr)
                return 5
            p = u[n]
            if verb == "start" and n.endswith(".service"):
                p.update(ActiveState="activating", SubState="start", ExecMainStartTimestamp="@%d" % now)
            elif verb == "stop" and n.endswith(".service"):
                p.update(ActiveState="inactive", SubState="dead", Result="signal", ExecMainStatus="15")
            elif verb == "enable":
                p["UnitFileState"] = "enabled"
                if "--now" in args:
                    p.update(ActiveState="active", SubState="waiting", Next=int((now + 3600) * 1e6))
            elif verb == "disable":
                p["UnitFileState"] = "disabled"
                if "--now" in args:
                    p.update(ActiveState="inactive", SubState="dead")
                    p.pop("Next", None)
            elif verb == "restart":
                p.update(ActiveState="active", SubState="waiting", Next=int((now + 3600) * 1e6))
            elif verb == "mask":
                p["UnitFileState"] = "masked"
                if "--now" in args:
                    p.update(ActiveState="inactive", SubState="dead")
                    p.pop("Next", None)
            elif verb == "unmask":
                p["UnitFileState"] = "disabled"
        return 0
    print("stand-in systemctl: %s not supported" % verb, file=sys.stderr)
    return 1


def journalctl(args, st):
    scope = "user" if "--user" in args else "system"
    entries = list(st.get("journal", {}).get(scope, []))
    unitsel, ids, n, rev, since = [], [], None, False, None
    i = 0
    while i < len(args):
        x = args[i]
        if x == "-u":
            unitsel.append(args[i + 1])
            i += 2
            continue
        if x == "-n":
            n = int(args[i + 1])
            i += 2
            continue
        if x == "-r":
            rev = True
        elif x.startswith("--since=-") and x.endswith("s"):
            since = time.time() - float(x[len("--since=-"):-1])
        elif x.startswith("--since=-") and x.endswith("d"):
            since = time.time() - float(x[len("--since=-"):-1]) * 86400
        elif x.startswith("MESSAGE_ID="):
            ids.append(x.split("=", 1)[1])
        i += 1

    def unit_of(e):
        return {e.get("USER_UNIT"), e.get("UNIT"), e.get("_SYSTEMD_UNIT"), e.get("_SYSTEMD_USER_UNIT")}
    out = []
    for e in sorted(entries, key=lambda e: int(e["__REALTIME_TIMESTAMP"])):
        if unitsel and not (unit_of(e) & set(unitsel)):
            continue
        if ids and e.get("MESSAGE_ID") not in ids:
            continue
        if since and int(e["__REALTIME_TIMESTAMP"]) / 1e6 < since:
            continue
        out.append(e)
    if rev:
        out.reverse()
    if n is not None:
        out = out[:n] if rev else out[-n:]
    for e in out:
        print(json.dumps(e))
    return 0


def crontab(args, st):
    if len(args) == 1 and args[0] != "-l" and not args[0].startswith("-"):
        with open(args[0]) as f:
            st["crontab"] = f.read()
        return 0
    if args != ["-l"]:
        print("stand-in crontab: only -l and FILE", file=sys.stderr)
        return 1
    text = st.get("crontab")
    if text is None:
        print("no crontab for tester", file=sys.stderr)
        return 1
    sys.stdout.write(text)
    return 0


def systemd_run(args, st):
    import subprocess
    if st.get("polkit", "allow") != "allow":
        print("Failed to start transient service unit: Access denied", file=sys.stderr)
        return 1
    i = args.index("/bin/sh")
    argv = list(args[i:])
    etc = os.environ.get("NFUA_TASKSCHED_ETC", "")
    if argv[1] != "-c" or len(argv) < 6 or not argv[5].startswith("/etc/") or not etc or "--wait" not in args:
        print("stand-in systemd-run: only the root helper on /etc paths, with --wait", file=sys.stderr)
        return 2
    argv[5] = os.path.join(etc, argv[5][5:])
    argv[2] = argv[2].replace("/etc/systemd/system/*.d)", os.path.join(etc, "systemd", "system") + "/*.d)")
    if st.get("root_fail"):
        return 1
    return subprocess.run(argv).returncode


def dpkg_query(args, st):
    pk = st.get("packages", {})
    if args[:1] == ["-S"]:
        hits = [p for p in args[1:] if p in pk]
        for p in hits:
            print("%s: %s" % (pk[p], p))
        return 0 if hits else 1
    return 1


def main():
    import fcntl
    name = os.path.basename(sys.argv[0])
    lock = open(STATE + ".lock", "a")
    fcntl.flock(lock, fcntl.LOCK_EX)              # one stand-in call at a time (the app runs some in parallel)
    st = load()
    st.setdefault("calls", []).append([name] + sys.argv[1:])
    fn = {"systemctl": systemctl, "journalctl": journalctl, "crontab": crontab, "systemd-run": systemd_run,
          "dpkg-query": dpkg_query}.get(name)
    rc = fn(sys.argv[1:], st) if fn else 127
    save(st)
    return rc


if __name__ == "__main__":
    sys.exit(main())
