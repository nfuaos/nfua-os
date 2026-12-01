"""Monitor brightness over DDC/CI (VCP 0x10): reading and writing. No Qt; every call can take a
few tenths of a second, so callers run it in a worker.

Writing goes through `brightness-toggle N` when installed, else `nfua-osd brightness N --device ddc:BUS`,
falling back to `ddcutil --bus N setvcp 10 N` under $XDG_RUNTIME_DIR/brightness-toggle.lock.
Reading is `ddcutil --bus N --skip-ddc-checks --brief --terse getvcp 10` on the cached bus under the same lock.
"""
import fcntl
import os
import re
import time

import store

LOCK_WAIT = 3.0
PANEL_MIN = 5
NO_ANSWER = "The monitor does not answer over DDC/CI, so its brightness cannot be read or changed here."


def _runtime():
    return os.environ.get("XDG_RUNTIME_DIR") or "/tmp"


def _bus():
    path = os.path.join(_runtime(), "brightness-toggle.bus")
    try:
        with open(path) as f:
            bus = f.read().strip()
        if bus.isdigit():
            return bus
    except OSError:
        pass
    exe = store.which("ddcutil")
    if not exe:
        return ""
    rc, out, _err = store.run_split([exe, "detect", "--brief"], timeout=10)
    m = re.search(r"I2C bus:\s*/dev/i2c-(\d+)", out)
    if not m:
        return ""
    try:
        with open(path, "w") as f:           # the same cache the script keeps
            f.write(m.group(1) + "\n")
    except OSError:
        pass
    return m.group(1)


def panel():
    """The laptop panel the OSD sets (nfua-osd --get-brightness --json: its default device when that is a
    backlight), as {"id", "level", "min"}, or None (a desktop: the DDC/CI path below)."""
    import json
    exe = store.tool("nfua-osd")
    if not exe:
        return None
    rc, out, _err = store.run_split([exe, "--get-brightness", "--json"], timeout=4)
    try:
        d = json.loads(out)
    except ValueError:
        return None
    dev = next((x for x in d.get("devices") or [] if x.get("id") == d.get("default")), None)
    if rc != 0 or not dev or dev.get("kind") != "internal":
        return None
    try:
        mn = max(0, min(100, int(dev["min"]))) if dev.get("min") is not None else PANEL_MIN
    except (TypeError, ValueError):
        mn = PANEL_MIN
    return {"id": dev["id"], "level": dev.get("level", d.get("level")), "min": mn}


def _with_ddc_lock(fn):
    try:
        fd = os.open(os.path.join(_runtime(), "brightness-toggle.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        return None
    try:
        end = time.time() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.time() > end:
                    return None
                time.sleep(0.05)
        return fn()
    finally:
        os.close(fd)


def _read_ddc():
    exe = store.which("ddcutil")
    bus = _bus() if exe else ""
    if not bus:
        return None
    res = _with_ddc_lock(lambda: store.run_split(
        [exe, "--bus", bus, "--skip-ddc-checks", "--brief", "--terse", "getvcp", "10"], timeout=4))
    if res is None:
        return None
    rc, out, _err = res
    m = re.search(r"^VCP\s+\S+\s+\S+\s+(\d+)", out, re.M)
    return max(0, min(100, int(m.group(1)))) if (rc == 0 and m) else None


def read_state():
    """(level_or_None, panel_dict_or_None) in one probe."""
    p = panel()
    if p is not None:
        lvl = None if p["level"] is None else max(0, min(100, int(p["level"])))
        return lvl, p
    return _read_ddc(), None


def read():
    """The brightness now (0..100), or None when the monitor does not answer."""
    return read_state()[0]


def _ddc_id_from_osd(exe):
    import json
    rc, out, _err = store.run_split([exe, "--get-brightness", "--json"], timeout=4)
    if rc != 0:
        return ""
    try:
        d = json.loads(out)
    except ValueError:
        return ""
    for dev in d.get("devices") or []:
        did = str(dev.get("id") or "")
        if did.startswith("ddc:"):
            return did
    return ""


def _write_ddc(pct):
    exe = store.tool("brightness-toggle")
    if exe:
        return store.run_split([exe, str(pct)], timeout=15)
    osd = store.tool("nfua-osd")
    if osd:
        bus = _bus()
        dev_id = ("ddc:" + bus) if bus else _ddc_id_from_osd(osd)
        if dev_id:
            return store.run_split([osd, "brightness", str(pct), "--device", dev_id, "--no-show"], timeout=15)
    ddc = store.which("ddcutil")
    bus = _bus() if ddc else ""
    if not bus:
        return (1, "", "no ddcutil")
    res = _with_ddc_lock(lambda: store.run_split(
        [ddc, "--bus", bus, "--skip-ddc-checks", "setvcp", "10", str(pct)], timeout=15))
    return res if res is not None else (1, "", "lock timeout")


def write(pct, verify=False):
    """Set the brightness. True when the command ran without an error; with verify=True also
    read back, and send once more when the monitor reports another value. False = no answer."""
    pct = max(0, min(100, int(pct)))
    p = panel()
    if p is not None:                         # a laptop panel: the OSD's own command, without its panel
        min_pct = p.get("min", PANEL_MIN)
        rc, _out, _err = store.run_split([store.tool("nfua-osd"), "brightness", str(pct), "--device", p["id"], "--no-show"],
                                         timeout=10)
        if rc != 0:
            return False
        if not verify:
            return True
        now = read()
        return now is not None and abs(now - max(min_pct, pct)) <= 1
    rc, _out, _err = _write_ddc(pct)
    if rc != 0:
        return False
    if not verify:
        return True
    now = read()
    if now is None:
        return False
    if now != pct:                            # another brightness command stepped aside or raced
        time.sleep(0.2)
        rc, _out, _err = _write_ddc(pct)
        return rc == 0 and read() == pct
    return True
