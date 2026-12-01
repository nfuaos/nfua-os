"""The console tree of Computer Management and where each node comes from.

kind:  folder   - a list of its children (Computer Management (Local), System Tools, Storage,
                  Services and Applications)
       hosted   - another shell app, shown inside the middle pane (snapin.py) when it has the
                  --embed-into hook, else a page with a button that opens its own window
       users    - Local Users and Groups, built in, read-only (users.py); hosted instead when
                  User Accounts (nfua-accounts) has the hook (its lusrmgr view), the list stays the fallback
       shares   - Shared Folders, built in, read-only (shares.py): Shares, Sessions, Open Files;
                  greyed until folder sharing (nfua-sharing) is installed
       perf     - Performance, built in: a short summary + Task Manager's Performance tab
       absent   - WMI Control: greyed, "not available on this PC"

Paths: the apps' folders and commands are found by their new names through wire (nfua_common.apps:
the new name first, an old one during the move); NFUA_COMPMGMT_APPS / NFUA_COMPMGMT_BIN for tests.
Nothing here starts anything."""

import os
import sys

import snapin
import wire

NODES = [
    # id, name, parent, kind, icon, description (the folder pages' Description column)
    ("compmgmt", "Computer Management (Local)", None, "folder", "computer", ""),
    ("systemtools", "System Tools", "compmgmt", "folder", "tools",
     "Tools for scheduling tasks, viewing events, shared folders, local users and groups, performance and devices"),
    ("taskschd", "Task Scheduler", "systemtools", "hosted", "taskschd",
     "Create and manage tasks that the computer runs at given times"),
    ("eventvwr", "Event Viewer", "systemtools", "hosted", "eventvwr",
     "Shows the system's and the programs' log messages"),
    ("fsmgmt", "Shared Folders", "systemtools", "shares", "fsmgmt",
     "Shows the folders this computer shares on the network"),
    ("fsmgmt/shares", "Shares", "fsmgmt", "shares", "fsmgmt", "The folders and printers shared on the network"),
    ("fsmgmt/sessions", "Sessions", "fsmgmt", "shares", "users", "Who is connected to this computer's shares"),
    ("fsmgmt/openfiles", "Open Files", "fsmgmt", "shares", "eventvwr", "Files opened over the network"),
    ("lusrmgr", "Local Users and Groups", "systemtools", "users", "lusrmgr",
     "The local user accounts and groups (read-only)"),
    ("lusrmgr/users", "Users", "lusrmgr", "users", "users", "The local user accounts"),
    ("lusrmgr/groups", "Groups", "lusrmgr", "users", "groups", "The local groups"),
    ("perfmon", "Performance", "systemtools", "perf", "perfmon",
     "A summary of the processor and memory; Task Manager shows the full picture"),
    ("devmgmt", "Device Manager", "systemtools", "hosted", "devmgmt",
     "Shows the hardware of this computer and its drivers"),
    ("storage", "Storage", "compmgmt", "folder", "storage", "Disks and volumes"),
    ("diskmgmt", "Disk Management", "storage", "hosted", "diskmgmt",
     "Shows the disks and volumes; mounts and unmounts data volumes"),
    ("servicesapps", "Services and Applications", "compmgmt", "folder", "servicesapps",
     "The system's and this session's services"),
    ("services", "Services", "servicesapps", "hosted", "services",
     "Starts, stops and configures the system's and this session's services"),
    ("wmimgmt", "WMI Control", "servicesapps", "absent", "wmimgmt",
     "A management service this computer does not have: not available on this PC"),
]

# hosted apps: the app (its new name: folder and command), the file to run, its usual arguments,
# whether its command must be installed, the window's own name
APPS = {
    "taskschd": {"app": "nfua-tasksched", "run": "run.py", "args": [], "title": "Task Scheduler"},
    "eventvwr": {"app": "nfua-eventviewer", "run": "eventviewer.py", "args": [], "title": "Event Viewer"},
    # Local Users and Groups by User Accounts once it has the hook (its own lusrmgr view)
    "lusrmgr": {"app": "nfua-accounts", "run": "run.py", "args": ["--lusrmgr"], "title": "Local Users and Groups"},
    "devmgmt": {"app": "nfua-devmgr", "run": "run.py", "args": [], "title": "Device Manager"},
    "diskmgmt": {"app": "nfua-diskmgmt", "run": "run.py", "args": [], "title": "Disk Management"},
    "services": {"app": "nfua-services", "run": "run.py", "args": [], "title": "Services"},
}
SHARING = "nfua-sharing"

# command-line words (classic .msc names, with or without .msc, and a few plain ones)
ALIASES = {
    "compmgmt": "compmgmt", "systemtools": "systemtools", "storage": "storage", "servicesapps": "servicesapps",
    "taskschd": "taskschd", "tasks": "taskschd", "eventvwr": "eventvwr", "events": "eventvwr",
    "fsmgmt": "fsmgmt", "shares": "fsmgmt/shares", "sessions": "fsmgmt/sessions", "openfiles": "fsmgmt/openfiles",
    "lusrmgr": "lusrmgr", "users": "lusrmgr/users",
    "groups": "lusrmgr/groups", "perfmon": "perfmon", "performance": "perfmon", "devmgmt": "devmgmt",
    "devices": "devmgmt", "diskmgmt": "diskmgmt", "disks": "diskmgmt", "services": "services",
    "wmimgmt": "wmimgmt",
}

BY_ID = {n[0]: {"id": n[0], "name": n[1], "parent": n[2], "kind": n[3], "icon": n[4], "desc": n[5]}
         for n in NODES}


home = wire.home
apps_dir = wire.apps_dir
bin_dir = wire.bin_dir


def python():
    return wire.env("PYTHON") or "/usr/bin/python3"


def resolve(word):
    """Node id for a command-line word ('devmgmt', 'devmgmt.msc', 'Device Manager'), or None."""
    w = (word or "").strip().lower()
    if w.endswith(".msc"):
        w = w[:-4]
    if w in ALIASES:
        return ALIASES[w]
    for n in BY_ID.values():
        if n["name"].lower() == w or n["id"] == w:
            return n["id"]
    return None


def children(node_id):
    return [n for n in BY_ID.values() if n["parent"] == node_id]


def app_info(node_id):
    """Where a hosted app is and what state it is in (nothing is started).

    state: missing (no folder), not_installed (needs_install and its command is not there),
           embed (has the hook), window (no hook yet: opens its own window)."""
    a = APPS.get(node_id)
    if a is None:
        return None
    folder = wire.folder(a["app"]) or os.path.join(apps_dir(), a["app"])
    run = os.path.join(folder, a["run"])
    out = {"id": node_id, "app": a["app"], "folder": folder, "run": run, "args": list(a["args"]),
           "title": a["title"], "launcher": wire.command(a["app"])}
    if not os.path.isfile(run):
        out["state"] = "missing"
    elif a.get("needs_install") and not out["launcher"]:
        out["state"] = "not_installed"
    elif snapin.has_hook(folder):
        out["state"] = "embed"
    else:
        out["state"] = "window"
    out["command"] = [python(), run] + list(a["args"])
    return out


def sharing_installed():
    return wire.command(SHARING) is not None


def accounts_hosted():
    """True when User Accounts is there with the hook: it shows Local Users and Groups."""
    return app_info("lusrmgr")["state"] == "embed"


def node_state(node_id):
    n = BY_ID[node_id]
    if n["kind"] == "hosted":
        return app_info(node_id)["state"]
    if n["kind"] == "absent":
        return "absent"
    if n["kind"] == "shares":
        return "builtin" if sharing_installed() else "not_installed"
    if node_id == "lusrmgr" and accounts_hosted():
        return "embed"
    return "builtin" if n["kind"] in ("users", "perf") else "folder"


def listing():
    out = []
    hosted_accounts = accounts_hosted()
    for n in NODES:
        node = BY_ID[n[0]]
        if hosted_accounts and node["parent"] == "lusrmgr":
            continue                      # User Accounts brings its own Users / Groups
        row = {"id": node["id"], "name": node["name"], "parent": node["parent"], "kind": node["kind"],
               "state": node_state(node["id"])}
        info = app_info(node["id"]) if node["kind"] == "hosted" or row["state"] == "embed" else None
        if info:
            row.update({"folder": info["folder"], "command": info["command"]})
        out.append(row)
    return out


if __name__ == "__main__":
    for r in listing():
        print(r, file=sys.stdout)
