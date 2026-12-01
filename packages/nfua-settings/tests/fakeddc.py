"""Stand-in for ddcutil in the test sandbox: a monitor whose brightness lives in $W/ddc.json
({"v": 60}). Every call is logged to $NFUA_SETTINGS_CALLS as "ddcutil <args> [locked|NOLOCK]":
locked = the caller held $XDG_RUNTIME_DIR/brightness-toggle.lock while talking to the monitor.
$W/ddc.fail = the monitor does not answer."""
import fcntl
import json
import os
import sys
import time


def main(args):
    w = os.environ["W"]
    held = "locked"
    try:
        fd = os.open(os.path.join(os.environ["XDG_RUNTIME_DIR"], "brightness-toggle.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            held = "NOLOCK"
        except OSError:
            pass
        os.close(fd)
    except OSError:
        held = "NOLOCK"
    with open(os.environ["NFUA_SETTINGS_CALLS"], "a") as f:
        f.write("ddcutil %s [%s]\n" % (" ".join(args), held if "detect" not in args else "-"))
    if "detect" in args:
        print("Display 1\n   I2C bus:  /dev/i2c-7\n   Monitor:  TST:Test monitor:1")
        return 0
    if os.path.exists(os.path.join(w, "ddc.fail")):
        print("DDC communication failed", file=sys.stderr)
        return 1
    path = os.path.join(w, "ddc.json")
    with open(path) as f:
        st = json.load(f)
    time.sleep(0.08)                              # DDC is slow
    if "getvcp" in args:
        print("VCP 10 C %d 100" % st["v"])
        return 0
    if "setvcp" in args:
        st["v"] = int(args[-1])
        st["writes"] = st.get("writes", 0) + 1
        tmp = path + ".%d" % os.getpid()
        with open(tmp, "w") as f:
            json.dump(st, f)
        os.replace(tmp, path)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
