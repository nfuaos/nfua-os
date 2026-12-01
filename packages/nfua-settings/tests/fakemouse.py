"""Stand-ins for the tools the mouse back end drives, in the test sandbox: xinput, xfconf-query,
xsetroot, xrdb, udevadm, xset, dbus-update-activation-environment, nfua-devmgr.
State lives in $W/mouse-state.json ({"xinput": {id: {"name", "props"}}, "xfconf": {channel: {prop:
{"t": [types], "v": [values]}}}}); every call is logged to $NFUA_SETTINGS_CALLS as "<tool> args"."""
import json
import os
import sys

STATE = lambda: os.path.join(os.environ["W"], "mouse-state.json")   # noqa: E731


def load():
    with open(STATE(), encoding="utf-8") as f:
        return json.load(f)


def save(st):
    tmp = "%s.%d.tmp" % (STATE(), os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
    os.replace(tmp, STATE())


def xinput(args):
    st = load()
    devs = st["xinput"]
    if args[:1] == ["list"]:
        if "--id-only" in args:
            print("\n".join(["2", "4"] + sorted(devs, key=int)))
            return 0
        print("⎡ Virtual core pointer                    \tid=2\t[master pointer  (3)]")
        print("⎜   ↳ Virtual core XTEST pointer              \tid=4\t[slave  pointer  (2)]")
        off = lambda i: str(devs[i]["props"].get("Device Enabled", "1")).strip() == "0"   # noqa: E731
        for i in sorted(devs, key=int):
            if not off(i):
                print("⎜   ↳ %-40s\tid=%s\t[slave  pointer  (2)]" % (devs[i]["name"], i))
        print("⎣ Virtual core keyboard                   \tid=3\t[master keyboard (2)]")
        print("    ↳ Some Keyboard                           \tid=11\t[slave  keyboard (3)]")
        for i in sorted(devs, key=int):      # as the real X server: a device with "Device Enabled" 0 floats (H-27)
            if off(i):
                print("∼ %-40s\tid=%s\t[floating slave]" % (devs[i]["name"], i))
        return 0
    if args[:1] == ["list-props"] and len(args) == 2:
        d = devs.get(args[1])
        if not d:
            print("unable to find device %s" % args[1], file=sys.stderr)
            return 1
        print("Device '%s':" % d["name"])
        for n, (k, v) in enumerate(d["props"].items()):
            print("\t%s (%d):\t%s" % (k, 270 + n, v))
        return 0
    if args[:1] == ["set-prop"] and len(args) >= 4:
        d = devs.get(args[1])
        if not d or args[2] not in d["props"] or os.path.exists(os.path.join(os.environ["W"], "xinput.fail")):
            print("X Error of failed request:  BadValue", file=sys.stderr)
            return 1
        vals = args[3:]
        if args[2] == "libinput Accel Speed":
            vals = ["%.6f" % float(vals[0])]
        d["props"][args[2]] = ", ".join(vals)
        save(st)
        return 0
    if args[:1] == ["watch-props"] and len(args) == 2:
        return watch_props(args[1], devs)
    return 1


def watch_props(dev, devs):
    """As the real `xinput watch-props`: the whole property list at once, then one block per change;
    it ends when the device is gone. (The stand-in looks at its state file 10 times a second; the
    real one waits on X events. The guard must not wake on the first list: 2026-11-16.)"""
    import time
    if dev not in devs:
        print("unable to find device %s" % dev, file=sys.stderr)
        return 1
    cur = dict(devs[dev]["props"])
    print("Device '%s':" % devs[dev]["name"])
    for n, (k, v) in enumerate(cur.items()):
        print("\t%s (%d):\t%s" % (k, 270 + n, v))
    sys.stdout.flush()
    while True:
        time.sleep(0.1)
        try:
            new = load()["xinput"].get(dev)
        except (OSError, ValueError):
            continue
        if new is None:
            return 0
        for n, (k, v) in enumerate(new["props"].items()):
            if cur.get(k) != v:
                print("Property '%s' changed." % k)
                print("\t%s (%d):\t%s" % (k, 270 + n, v))
                sys.stdout.flush()
        cur = dict(new["props"])


def xfconf(args):
    st = load()
    ch = prop = None
    types, vals, flags = [], [], set()
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-c", "-p", "-t", "-s"):
            v = args[i + 1]
            i += 1
            if a == "-c":
                ch = v
            elif a == "-p":
                prop = v
            elif a == "-t":
                types.append(v)
            else:
                vals.append(v)
        else:
            flags.add(a)
        i += 1
    chan = st["xfconf"].setdefault(ch, {})
    if "-l" in flags and "-v" in flags or "-lv" in flags:     # path and value, as xfconf-query -lv
        for k in sorted(chan):
            rec = chan[k]
            print("%-40s %s" % (k, " ".join("true" if v is True else "false" if v is False else str(v) for v in rec["v"])))
        return 0
    if "-l" in flags:
        print("\n".join(sorted(chan)))
        return 0
    if "-r" in flags:
        chan.pop(prop, None)
        save(st)
        return 0
    if vals:
        if prop not in chan and "-n" not in flags:
            print('Property "%s" does not exist on channel "%s".' % (prop, ch), file=sys.stderr)
            return 1
        if len(types) != len(vals):
            print("types and values differ", file=sys.stderr)
            return 1
        out = []
        for t, v in zip(types, vals):
            if t == "int":
                out.append(int(v))
            elif t == "double":
                out.append(float(v))
            elif t == "bool":
                if v not in ("true", "false"):
                    print("bad bool", file=sys.stderr)
                    return 1
                out.append(v == "true")
            else:
                out.append(v)
        chan[prop] = {"t": types, "v": out}
        save(st)
        return 0
    rec = chan.get(prop)
    if rec is None:
        print('Property "%s" does not exist on channel "%s".' % (prop, ch), file=sys.stderr)
        return 1

    def show(t, v):
        if t == "bool":
            return "true" if v else "false"
        if t == "double":      # the real tool prints the session's decimal comma unless LC_ALL=C
            return ("%f" % v) if os.environ.get("LC_ALL") == "C" else ("%f" % v).replace(".", ",")
        return str(v)
    if len(rec["v"]) > 1:
        print("Value is an array with %d items:\n" % len(rec["v"]))
    for t, v in zip(rec["t"], rec["v"]):
        print(show(t, v))
    return 0


def main(name, args):
    extra = ""
    if name == "xsetroot":
        extra = " [XCURSOR_THEME=%s XCURSOR_SIZE=%s]" % (os.environ.get("XCURSOR_THEME"), os.environ.get("XCURSOR_SIZE"))
    with open(os.environ["NFUA_SETTINGS_CALLS"], "a") as f:
        f.write("%s %s%s\n" % (name, " ".join(args), extra))
    if name == "xinput" and args[:1] == ["watch-props"] and len(args) == 2:
        return watch_props(args[1], load()["xinput"])        # long-lived, reads only: outside the lock
    if name in ("xinput", "xfconf-query"):
        # one call at a time on the shared state: the guard script runs xinput in the background while
        # the page writes xfconf, and an unlocked load-change-save lost the other one's write (2026-11-16)
        import fcntl
        with open(STATE() + ".lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            return xinput(args) if name == "xinput" else xfconf(args)
    if name == "udevadm":
        os.execvp("sleep", ["sleep", "600"])
    if name == "xrdb" and args[:1] == ["-merge"]:
        with open(args[1]) as src, open(os.path.join(os.environ["W"], "xrdb.txt"), "a") as dst:
            dst.write(src.read())
    return 0
