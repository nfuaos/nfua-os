#!/usr/bin/env python3
"""A stand-in shell app CLI for the Registry Editor tests: `fakeapp.py ID --status` prints the
JSON in $NFUA_REGEDIT_APPS_DIR/ID.json; `fakeapp.py ID --set KEY VALUE` (or KEY=VALUE for the
photoviewer stand-in, as the real Photo Viewer) checks and stores it. Every call is logged to
calls.log in the same folder. Never touches a real app."""

import json
import os
import sys

app = sys.argv[1]
args = sys.argv[2:]
folder = os.environ["NFUA_REGEDIT_APPS_DIR"]
path = os.path.join(folder, app + ".json")
with open(os.path.join(folder, "calls.log"), "a") as f:
    f.write(json.dumps([app] + args) + "\n")
if app == "broken":
    print("Traceback: broken stand-in", file=sys.stderr)
    sys.exit(1)
with open(path) as f:
    data = json.load(f)
settings = data.get("settings", data)
if args[:1] == ["--status"]:
    print(json.dumps(dict(data, running=False)))
    sys.exit(0)
if args[:1] != ["--set"]:
    sys.exit(2)
rest = args[1:]
if app == "photoviewer":
    if len(rest) != 1 or "=" not in rest[0]:
        print("%s: usage --set KEY=VALUE" % app, file=sys.stderr)
        sys.exit(2)
    key, value = rest[0].split("=", 1)
else:
    if len(rest) != 2:
        print("%s: usage --set KEY VALUE" % app, file=sys.stderr)
        sys.exit(2)
    key, value = rest
if key not in settings or key in ("pid", "rssKb"):
    print("%s: unknown key %r" % (app, key), file=sys.stderr)
    sys.exit(1)
old = settings[key]
try:
    if isinstance(old, bool):
        if value not in ("true", "false"):
            raise ValueError("takes true or false")
        new = value == "true"
    elif isinstance(old, int):
        new = int(value)
        if key == "height" and not 30 <= new <= 80:
            raise ValueError("height takes 30 to 80")
    elif isinstance(old, float):
        new = float(value)
    elif isinstance(old, list):
        new = json.loads(value)
        if not isinstance(new, list):
            raise ValueError("takes a JSON list")
    elif isinstance(old, dict):
        raise ValueError("is read-only")
    else:
        new = value
except ValueError as e:
    print("%s: %s: %s" % (app, key, e), file=sys.stderr)
    sys.exit(1)
settings[key] = new
with open(path + ".tmp", "w") as f:
    json.dump(data, f)
os.replace(path + ".tmp", path)
sys.exit(0)
