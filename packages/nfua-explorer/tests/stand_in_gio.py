#!/usr/bin/env python3
"""Stand-in `gio` for the phone / camera tests (tests/devices_test.py): never a real device.

State: $GIO_FAKE/state.json {"devices": [{"uri", "label", "monitor", "mounted", "locked", "tree"}]}
where "tree" is a folder on disk that plays the device's storage.  Every call is written to
$GIO_FAKE/calls.log.  Commands other than the device ones go to the real /usr/bin/gio."""
import json
import os
import sys
import urllib.parse

FAKE = os.environ["GIO_FAKE"]
STATE = os.path.join(FAKE, "state.json")
argv = sys.argv[1:]
with open(os.path.join(FAKE, "calls.log"), "a") as f:
    f.write(json.dumps(argv) + "\n")
state = json.load(open(STATE))


def save():
    json.dump(state, open(STATE, "w"))


def device_of(uri):
    for d in state["devices"]:
        if uri.rstrip("/") + "/" == d["uri"] or uri.startswith(d["uri"]):
            return d
    return None


def local(uri):
    d = device_of(uri)
    if d is None:
        sys.exit(f"gio: {uri}: Operation not supported")
    rest = uri[len(d["uri"]):].strip("/")
    return d, os.path.join(d["tree"], *[urllib.parse.unquote(p) for p in rest.split("/") if p])


def need_mounted(d, uri):
    if d.get("locked"):
        print(f"gio: {uri}: The device is password protected", file=sys.stderr)
        sys.exit(1)
    if not d["mounted"]:
        print(f"gio: {uri}: The specified location is not mounted", file=sys.stderr)
        sys.exit(1)


if argv[:2] == ["mount", "-li"]:
    print("Error creating proxy: Error calling StartServiceByName for org.gtk.vfs.GoaVolumeMonitor: "
          "Unit gvfs-goa-volume-monitor.service is masked. (g-io-error-quark, 36)", file=sys.stderr)
    print("Drive(0): Fake SSD\n  Type: GProxyDrive (GProxyVolumeMonitorUDisks2)\n"
          "  Volume(0): Data\n    Type: GProxyVolume (GProxyVolumeMonitorUDisks2)\n"
          "    Mount(0): Data -> file:///media/Data\n      Type: GProxyMount (GProxyVolumeMonitorUDisks2)\n"
          "      default_location=file:///media/Data")
    for i, d in enumerate(state["devices"]):
        print(f"Volume({i}): {d['label']}\n  Type: GProxyVolume (GProxyVolumeMonitor{d['monitor']})\n"
              f"  ids:\n   unix-device: '/dev/bus/usb/001/00{i + 2}'\n  activation_root={d['uri']}\n"
              "  themed icons:  [phone]  [phone-symbolic]\n  can_mount=1\n  should_automount=1")
        if d["mounted"]:
            print(f"  Mount({i}): {d['label']} -> {d['uri']}\n    Type: GProxyMount (GProxyVolumeMonitor{d['monitor']})\n"
                  f"    default_location={d['uri']}")
    sys.exit(0)
if argv[:1] == ["mount"] and len(argv) == 2:
    d = device_of(argv[1])
    if d is None:
        sys.exit(f"gio: {argv[1]}: Operation not supported")
    if d.get("locked"):
        print(f"gio: {argv[1]}: Device Locked: The device \"{d['label']}\" is locked. Enter the passcode "
              "on the device and click \"Try again\".", file=sys.stderr)
        sys.exit(2)
    d["mounted"] = True
    save()
    sys.exit(0)
if argv[:1] == ["list"]:
    uri = argv[-1]
    d, path = local(uri)
    need_mounted(d, uri)
    if not os.path.isdir(path):
        sys.exit(f"gio: {uri}: No such file or directory")
    for n in sorted(os.listdir(path)):
        p = os.path.join(path, n)
        st = os.stat(p)
        isdir = os.path.isdir(p)
        print(f"{uri.rstrip('/')}/{urllib.parse.quote(n)}\t{0 if isdir else st.st_size}\t"
              f"({'directory' if isdir else 'regular'})\tstandard::display-name={n} "
              f"standard::content-type={'inode/directory' if isdir else 'image/jpeg'} time::modified={int(st.st_mtime)}")
    sys.exit(0)
if argv[:1] == ["cat"]:
    d, path = local(argv[1])
    need_mounted(d, argv[1])
    try:
        sys.stdout.buffer.write(open(path, "rb").read())
    except OSError as ex:
        sys.exit(f"gio: {argv[1]}: {ex.strerror}")
    sys.exit(0)
if argv[:1] == ["remove"]:
    d, path = local(argv[-1])
    need_mounted(d, argv[-1])
    try:
        os.rmdir(path) if os.path.isdir(path) else os.remove(path)
    except OSError as ex:
        sys.exit(f"gio: {argv[-1]}: {ex.strerror}")
    sys.exit(0)
os.execv("/usr/bin/gio", ["gio"] + argv)
