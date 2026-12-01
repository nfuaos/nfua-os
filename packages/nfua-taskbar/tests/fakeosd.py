#!/usr/bin/env python3
"""A stand-in nfua-osd for the battery flyout tests: only the two brightness commands a slider uses.
    fakeosd.py --get-brightness --json        prints $FAKE_OSD_DIR/devices.json ({"devices", "default", "level"})
    fakeosd.py brightness N --device ID --no-show
                                              a line "brightness N --device ID --no-show" in $FAKE_OSD_DIR/osd.log,
                                              and N becomes the level of devices.json
Every call is a line in osd.log. Never touches a real screen or /sys."""
import json
import os
import sys

D = os.environ["FAKE_OSD_DIR"]
args = sys.argv[1:]
with open(os.path.join(D, "osd.log"), "a") as f:
    f.write(" ".join(args) + "\n")
path = os.path.join(D, "devices.json")
try:
    with open(path) as f:
        data = json.load(f)
except (OSError, ValueError):
    data = {"devices": [], "default": None, "level": None}
if args == ["--get-brightness", "--json"]:
    print(json.dumps(data))
    sys.exit(0)
if len(args) == 2 and args[0] == "brightness" and args[1] in ("up", "down"):
    cur = data.get("level")
    cur = 50 if cur is None else int(cur)
    data["level"] = min(100, cur + 5) if args[1] == "up" else max(5, cur - 5)
    with open(path, "w") as f:
        json.dump(data, f)
    sys.exit(0)
if len(args) == 5 and args[0] == "brightness" and args[2] == "--device" and args[4] == "--no-show":
    data["level"] = int(args[1])
    with open(path, "w") as f:
        json.dump(data, f)
    sys.exit(0)
sys.exit(2)
