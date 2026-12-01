"""Stand-in for App Installer's update engine (`nfua-install --updates …`), installed by the Update test as
$W/bin/nfua-install. It prints what nfua-install-dev's nfua_install/updates.py documents: `list --json` (state),
`history --json`, and with --json-progress one JSON line per step {"phase", "package", "percent", "message",
"overall", …}; exit 0 done, 1 failed, 3 needs confirmation, 4 refused. auto / undo / clean follow the
shapes Settings proposed to App Installer (2026-11-19).

State in $W/install.json:
    {"state": <what list prints>, "history": {"sets": [...], "apt": []}, "clean": {"items": [...], "bytes": N},
     "step_s": seconds per progress line, "check_fail": text, "confirm": {"remove": [..], "downgrade": [..]},
     "refuse": "AutomationSession" (every change refused)}
Every call is logged to $NFUA_SETTINGS_CALLS as "nfua-install <args>". Nothing real is asked or changed.
"""
import json
import os
import signal
import sys
import time

W = os.environ["W"]
STATE = W + "/install.json"
PHASE = {"start": (0, 0), "plan": (0, 2), "confirm": (2, 2), "authorize": (2, 4), "check": (4, 6),
         "download": (6, 46), "install": (46, 94), "hooks": (94, 99), "done": (100, 100), "error": (100, 100)}


def load():
    with open(STATE) as f:
        return json.load(f)


def save(st):
    tmp = STATE + ".%d" % os.getpid()
    with open(tmp, "w") as f:
        json.dump(st, f, indent=1)
    os.replace(tmp, STATE)


def line(phase, package="", percent=None, message="", **extra):
    lo, hi = PHASE[phase]
    d = {"phase": phase, "package": package, "percent": percent, "message": message,
         "overall": round(lo + (hi - lo) * (percent or 0) / 100.0, 1)}
    d.update(extra)
    print(json.dumps(d), flush=True)


def stopped(*_a):
    line("error", "", None, "Stopped before anything was installed", kind="Cancelled")
    sys.exit(1)


def wait(st):
    time.sleep(st.get("step_s", 0.05))


def refused(st):
    if st.get("refuse"):
        line("error", "", None, "refused: %s" % st["refuse"], kind=st["refuse"])
        return True
    return False


def updates(argv):
    st = load()
    s = st["state"]
    act, rest = argv[0], argv[1:]
    if act == "list":
        print(json.dumps(s, indent=1))
        return 0
    if act == "history":
        print(json.dumps(st.get("history", {"sets": [], "apt": []}), indent=1))
        return 0
    if act == "check":
        if refused(st):
            return 4
        line("start", "", None, "Checking for updates")
        line("authorize", "", 50, "Waiting for the password")
        for p in (20, 60, 100):
            wait(st)
            line("check", "", p, "Reading package lists")
        if st.get("check_fail"):
            line("error", "", None, st["check_fail"], kind="Failed")
            return 1
        new = st.get("after_check")
        if new is not None:
            s["updates"] = new
            s["sections"][0]["updates"] = [u for u in new if u["channel"] == "nfua"]
            s["sections"][1]["updates"] = [u for u in new if u["channel"] == "ubuntu"]
            s["counts"] = {"total": len(new), "security": sum(1 for u in new if u["security"]),
                           "nfua": len(s["sections"][0]["updates"]), "ubuntu": len(s["sections"][1]["updates"])}
        s["last_checked"] = st.get("now", 1763560000)
        save(st)
        line("done", "", 100, "%d update(s) waiting" % s["counts"]["total"], ok=True, state=s)
        return 0
    if act == "install":
        if refused(st):
            return 4
        acc = {"remove": [], "downgrade": []}
        for i, a in enumerate(rest):
            if a == "--accept-remove":
                acc["remove"] += rest[i + 1].split(",")
            if a == "--accept-downgrade":
                acc["downgrade"] += rest[i + 1].split(",")
        names = [u["name"] for u in s["updates"]]
        line("plan", "", 0, "Checking what will change")
        line("plan", "", 100, "%d to update" % len(names))
        need = st.get("confirm") or {}
        bad = {k: [n for n in need.get(k, []) if n not in acc[k]] for k in ("remove", "downgrade")}
        if bad["remove"] or bad["downgrade"]:
            line("confirm", "", None, "These changes remove or downgrade packages; confirm them first",
                 kind="NeedsConfirmation", unaccepted=bad,
                 red=["Remove: %s" % n for n in bad["remove"]] + ["Downgrade: %s" % n for n in bad["downgrade"]])
            return 3
        line("start", "", None, "Updating %d package(s)" % len(names))
        for i, n in enumerate(names):
            wait(st)
            line("download", n, 100.0 * (i + 1) / len(names), "Downloading %s" % n)
        for i, n in enumerate(names):
            wait(st)
            line("install", n, 100.0 * (i + 1) / len(names), "Unpacking %s" % n)
        line("hooks", "", 100, "check-patches: done")
        sid = "set-%d" % (len(st.get("history", {}).get("sets", [])) + 1)
        st.setdefault("history", {"sets": [], "apt": []})["sets"].insert(0, {
            "id": sid, "time": st.get("now", 1763560000), "source": "Settings",
            "changes": [{"name": u["name"], "from": u.get("from"), "to": u["version"]} for u in s["updates"]],
            "undoable": True})
        for x in st["history"]["sets"][1:]:
            x["undoable"] = False
        s["updates"] = []
        for sec in s["sections"]:
            sec["updates"] = []
        s["counts"] = {"total": 0, "security": 0, "nfua": 0, "ubuntu": 0}
        save(st)
        line("done", "", 100, "Finished", ok=True, set=sid, hooks=[])
        return 0
    if act == "undo":
        if refused(st):
            return 4
        sid = [a for a in rest if not a.startswith("-")][0]
        if "--plan" in rest:
            line("done", "", 100, "Plan only", ok=True, plan={"downgrade": [c["name"] for c in st["history"]["sets"][0]["changes"]]})
            return 0
        if "--accept-downgrade" not in rest:
            sets = [x for x in st["history"]["sets"] if x["id"] == sid]
            line("confirm", "", None, "Undo puts the older versions back", kind="NeedsConfirmation",
                 unaccepted={"remove": [], "downgrade": [c["name"] for c in sets[0]["changes"]] if sets else []},
                 red=["Downgrade: %s %s → %s" % (c["name"], c["to"], c["from"]) for c in (sets[0]["changes"] if sets else [])])
            return 3
        line("start", "", None, "Undoing %s" % sid)
        wait(st)
        line("install", "", 100, "Older versions back")
        for x in st["history"]["sets"]:
            if x["id"] == sid:
                x["undoable"], x["undone"] = False, True
        save(st)
        line("done", "", 100, "Undone", ok=True)
        return 0
    if act == "clean":
        if "--plan" in rest:
            print(json.dumps(st.get("clean", {"items": [], "bytes": 0})))
            return 0
        if refused(st):
            return 4
        auto_rm = [i["name"] for i in st.get("clean", {}).get("items", []) if i.get("kind") == "autoremove"]
        acc = rest[rest.index("--accept-remove") + 1].split(",") if "--accept-remove" in rest else []
        if [n for n in auto_rm if n not in acc]:
            line("confirm", "", None, "Removing packages nothing needs any more; confirm the list first",
                 kind="NeedsConfirmation", unaccepted={"remove": auto_rm, "downgrade": []},
                 red=["Remove: %s" % n for n in auto_rm])
            return 3
        line("start", "", None, "Removing old updates")
        wait(st)
        line("install", "", 100, "Removed")
        freed = st.get("clean", {}).get("bytes", 0)
        st["clean"] = {"items": [], "bytes": 0}
        save(st)
        line("done", "", 100, "Freed", ok=True, freed=freed)
        return 0
    if act == "auto":
        if refused(st):
            return 4
        a = s.setdefault("auto", {"enabled": False, "installed": True})
        if rest[:1] == ["on"]:
            a["enabled"] = True
        elif rest[:1] == ["off"]:
            a["enabled"] = False
        elif rest[:1] == ["set"]:
            for kv in rest[1:]:
                k, _, v = kv.partition("=")
                if k not in ("schedule", "day", "time", "what", "mode"):
                    print("unknown automatic-update key: %s" % k, file=sys.stderr)
                    return 2
                a[k] = int(v) if k == "day" else v
        save(st)
        print(json.dumps(a))
        return 0
    return 2


def main(argv):
    with open(os.environ["NFUA_SETTINGS_CALLS"], "a") as f:
        f.write("nfua-install %s\n" % " ".join(argv))
    signal.signal(signal.SIGTERM, stopped)
    args = [a for a in argv if a not in ("--json-progress", "--json")]
    if args[:1] == ["--updates"]:
        return updates(args[1:])
    return 0                                            # --page …: the window (nothing here)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
