#!/usr/bin/env python3
"""A stand-in for systemctl in the Services tab tests: units live in a JSON file
($FAKE_UNITS), every call is logged ($FAKE_UNITS.log). Nothing real is ever touched."""
import json
import os
import sys

state_f = os.environ["FAKE_UNITS"]
args = sys.argv[1:]
with open(state_f + ".log", "a") as f:
    f.write(json.dumps(args) + "\n")
scope = "user" if "--user" in args else "system"
args = [a for a in args if not a.startswith("--") or a.startswith("--property")]
st = json.load(open(state_f))
units = st[scope]
if args and args[0] == "show":
    for name, u in units.items():
        print(f"Id={name}")
        print(f"Description={u.get('desc', name)}")
        print("LoadState=loaded")
        print(f"ActiveState={u.get('active', 'inactive')}")
        print(f"SubState={u.get('sub', 'dead')}")
        print(f"MainPID={u.get('pid', 0)}")
        print(f"UnitFileState={u.get('file', 'enabled')}")
        print()
    sys.exit(0)
if args and args[0] in ("start", "stop", "restart"):
    name = args[1]
    if name not in units:
        print(f"Unit {name} not found.", file=sys.stderr)
        sys.exit(5)
    if units[name].get("refuse"):
        print(f"Failed to {args[0]} {name}: Access denied", file=sys.stderr)
        sys.exit(4)
    if args[0] == "stop":
        units[name].update(active="inactive", sub="dead", pid=0)
    else:
        units[name].update(active="active", sub="running", pid=4242)
        units[name]["starts"] = units[name].get("starts", 0) + 1
    json.dump(st, open(state_f, "w"))
    sys.exit(0)
sys.exit(1)
