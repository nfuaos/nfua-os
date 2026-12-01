#!/usr/bin/env python3
"""Stand-in `gio mount -li` (link tests/fake/bin/gio): prints the volumes in $FAKESYS_GIO_STATE
(a JSON list of {"name", "monitor": "MTP" | "Afc" | "GPhoto2" | "UDisks2", "unix_device", "uri",
"mounted"}) in gio's own layout (recorded 2026-11-19 from gvfs 1.60). Anything else fails."""
import json
import os
import sys

if sys.argv[1:] != ["mount", "-li"]:
    print("gio: not in the stand-in: %s" % " ".join(sys.argv[1:]), file=sys.stderr)
    sys.exit(1)
try:
    with open(os.environ["FAKESYS_GIO_STATE"]) as f:
        vols = json.load(f)
except (KeyError, OSError, ValueError):
    vols = []
print("Drive(0): TESTDISK 500GB\n  Type: GProxyDrive (GProxyVolumeMonitorUDisks2)\n  ids:\n   unix-device: '/dev/sda'")
print("  Volume(0): Data\n    Type: GProxyVolume (GProxyVolumeMonitorUDisks2)\n    ids:\n     unix-device: '/dev/sda1'")
for i, v in enumerate(vols):
    print("Volume(%d): %s" % (i, v["name"]))
    print("  Type: GProxyVolume (GProxyVolumeMonitor%s)" % v["monitor"])
    if v.get("unix_device"):
        print("  ids:\n   unix-device: '%s'" % v["unix_device"])
    print("  activation_root=%s" % v["uri"])
    print("  themed icons:  [phone]  [multimedia-player]\n  can_mount=1\n  can_eject=0\n  should_automount=1")
for i, v in enumerate([v for v in vols if v.get("mounted")]):
    print("Mount(%d): %s -> %s" % (i, v["name"], v["uri"]))
    print("  Type: GProxyMount (GProxyVolumeMonitor%s)" % v["monitor"])
    print("  default_location=%s" % v["uri"])
