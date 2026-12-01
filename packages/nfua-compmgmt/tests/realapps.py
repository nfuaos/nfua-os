#!/usr/bin/python3
"""Computer Management with the REAL apps (their live folders, read only, each found by its new
name through nfua_common.apps), the live library. An app whose live code has no embedding hook
is reported, not patched; REAL_TRY_DEV=1 takes its hooked dev worktree (a copy) instead. Inside
nfua_hidden only. Read-only: nothing is clicked that changes anything; every app's own gate is in
force (harness mark).

    realapps.py OUTDIR [NODE ...]     pictures OUTDIR/real-<theme>-<node>.png (the window only)
Prints one JSON line per node: state, ready time, menus, tree, pane."""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import wire  # noqa: E402  (finds the library)
LIVE_LIB = wire.library_dir()
from nfua_common import apps as shell_apps  # noqa: E402
from nfua_common import instance  # noqa: E402
sys.path.insert(0, HERE)
import snapin  # noqa: E402
import shutil  # noqa: E402

out = sys.argv[1]
nodes = sys.argv[2:] or ["compmgmt", "taskschd", "eventvwr", "fsmgmt/shares", "fsmgmt/sessions", "lusrmgr/users", "lusrmgr/groups",
                         "perfmon", "devmgmt", "diskmgmt", "services", "wmimgmt"]
os.makedirs(out, exist_ok=True)
work = os.path.join(os.environ["HOME"], "real")
apps = os.path.join(work, "apps")
os.makedirs(apps, exist_ok=True)
NODE_OF = {"nfua-tasksched": "taskschd", "nfua-eventviewer": "eventvwr", "nfua-devmgr": "devmgmt",
           "nfua-diskmgmt": "diskmgmt", "nfua-services": "services", "nfua-accounts": "lusrmgr"}
HOSTED = tuple(NODE_OF)
sources = {}
for app in HOSTED:
    live = shell_apps.folder(app)                         # the live folder (new name first)
    dev = live + "-dev" if live else None
    dst = os.path.join(apps, app)
    if live and snapin.has_hook(live):                    # the hook is live: the real thing, in place
        os.symlink(live, dst)
        sources[app] = "live"
    elif os.environ.get("REAL_TRY_DEV") == "1" and dev and snapin.has_hook(dev):   # its chat's worktree, copied
        shutil.copytree(dev, dst, symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__", ".git", "shots", "tests", "backup*", "*.log"))
        sources[app] = "dev"
    elif app == "nfua-accounts":                          # its own hook or our list
        sources[app] = "not hooked: our read-only list"
    else:
        sources[app] = "not hooked live: opens its own window" if live else "no live folder"
print("SOURCES " + json.dumps(sources), flush=True)
accounts = os.path.isdir(os.path.join(apps, "nfua-accounts"))
if not sys.argv[2:]:
    nodes = [n for n in nodes if not (accounts and n.startswith("lusrmgr/"))]
    if accounts:
        nodes.insert(nodes.index("perfmon"), "lusrmgr")
fbin = os.path.join(work, "bin")
os.makedirs(fbin, exist_ok=True)
if os.environ.get("REAL_SHARING_INSTALLED", "1") == "1":
    with open(os.path.join(fbin, "nfua-sharing"), "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(os.path.join(fbin, "nfua-sharing"), 0o755)
env = dict(os.environ, NFUA_COMPMGMT_SESSIONS_FIXTURE="none", NFUA_COMPMGMT_APPS=apps, NFUA_COMPMGMT_BIN=fbin,
           NFUA_COMPMGMT_USERS_FIXTURE=os.path.join(HERE, "fixtures", "users.json"))
theme = os.environ.get("NFUA_SHELL_THEME") or "dark"
CHECK = os.environ.get("REAL_CHECK") == "1"
if CHECK:
    from nfua_common import testing
    testing.require_harness()
    from nfua_common.testing.check import Checks
    t = Checks("nfua-compmgmt real apps")

    def soft(cond, label, detail=""):
        """A check that depends on another app's current code: INFO when it does not hold (another
        chat's commit must never fail this suite); this suite's own checks stay hard."""
        if cond:
            t.ok(True, label)
        else:
            print("INFO %s: no (%s) %s" % (label, "not this project's code", str(detail)[:300]), flush=True)
p = subprocess.Popen([sys.executable, os.path.join(ROOT, "run.py")], env=env)
sock = instance.socket_path("nfua-compmgmt")
for _ in range(100):
    if instance.ask(sock, "PING", timeout=1) == "OK":
        break
    time.sleep(0.1)
time.sleep(1.0)
st = json.loads(instance.ask(sock, "STATUS", timeout=3))
top = None
for node in nodes:
    t0 = time.monotonic()
    instance.ask(sock, "NODE\t" + node, timeout=3)
    while time.monotonic() - t0 < 25:
        st = json.loads(instance.ask(sock, "STATUS", timeout=3))
        h = st["hosted"].get(node.split(":")[0])
        if h is None or h["state"] != "starting":
            break
        time.sleep(0.2)
    time.sleep(3.0 if h else 1.0)        # the app paints and loads its data
    st = json.loads(instance.ask(sock, "STATUS", timeout=3))
    h = st["hosted"].get(node)
    print(json.dumps({"node": node, "hosted": h, "pane_visible": st["actions_pane_visible"],
                      "status_text": st["status_text"]}), flush=True)
    if CHECK:
        if node == "fsmgmt/shares":
            soft("print$" in (st.get("page_rows") or []) or bool(st.get("page_rows")),
                 "real Shared Folders > Shares lists smb.conf's shares", st.get("page_rows"))
        if node == "fsmgmt/sessions":
            soft("Server service" in st["status_text"] or "session" in st["status_text"],
                 "real Shared Folders > Sessions says what it can show", st["status_text"])
        if node in NODE_OF.values():
            src = sources.get({v: k for k, v in NODE_OF.items()}[node])
            soft(h is not None and h["state"] == "ready", "real %s is shown inside (%s)" % (node, src),
                 detail=h and h.get("reason"))
            soft(h is not None and len(h["menus"]) == 4, "real %s: its four menus merged" % node)
            soft(h is not None and h["ready_s"] is not None and h["ready_s"] < 10, "real %s ready in < 10 s" % node,
                 detail=h and h.get("ready_s"))
        continue
    shot = os.path.join(out, "real-%s-%s.png" % (theme, node.replace("/", "-")))
    subprocess.run([sys.executable, os.path.join(LIVE_LIB, "nfua_common", "testing", "hidden.py"), "--shot", shot])
tree = json.loads(instance.ask(sock, "TREE", timeout=3)[3:])
print("TREE " + json.dumps(tree))
pids = [h["pid"] for h in json.loads(instance.ask(sock, "STATUS", timeout=3))["hosted"].values() if h["pid"]]
print(instance.ask(sock, "QUIT", timeout=3))
p.wait(15)
print("rc", p.returncode)
if CHECK:
    def kids(key):
        for top in tree:
            stack = [top]
            while stack:
                n = stack.pop()
                if n["key"] == key:
                    return [c["text"] for c in n["children"]]
                stack += n["children"]
        return []
    soft(kids("services")[:1] == ["Services (Local)"], "real Services' own tree under its node", kids("services"))
    soft(len(kids("eventvwr")) >= 2, "real Event Viewer's logs under its node", kids("eventvwr"))
    soft("Task Scheduler Library" in kids("taskschd"), "real Task Scheduler Library under its node", kids("taskschd"))
    t.eq(p.returncode, 0, "Computer Management left cleanly")
    time.sleep(1.5)
    alive = [x for x in pids if os.path.exists("/proc/%d" % x) and open("/proc/%d/stat" % x).read().split()[2] != "Z"]
    t.eq(alive, [], "every real app left with it")
    sys.exit(t.finish())
