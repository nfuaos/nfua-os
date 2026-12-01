#!/usr/bin/python3
"""0.2.34: nfua_common.airplane, the shell's one Airplane mode, on a stand-in /sys tree with a stand-in
command runner and NetworkManager. No display, no real radio read or changed, everything in a throwaway
folder."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702
import json
import os
import shutil
import sys
import tempfile

BASE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "airplane-test")
os.makedirs(BASE, exist_ok=True)
TMP = tempfile.mkdtemp(prefix="ap-", dir=BASE)
for name, sub in (("HOME", "home"), ("XDG_CONFIG_HOME", "home/.config"), ("XDG_DATA_HOME", "home/.local/share"),
                  ("XDG_CACHE_HOME", "home/.cache"), ("XDG_STATE_HOME", "home/.local/state")):
    os.makedirs(os.path.join(TMP, sub), exist_ok=True)
    os.environ[name] = os.path.join(TMP, sub)
os.environ.pop("NFUA_SYSROOT", None)

from nfua_common import airplane, paths  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("airplane")
SYS = os.path.join(TMP, "sys")


def put(rel, text):
    p = os.path.join(SYS, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)


def radio(idx, typ, name, soft):
    for k, v in (("type", typ), ("name", name), ("soft", soft), ("hard", "0")):
        put("class/rfkill/rfkill%s/%s" % (idx, k), v + "\n")


def soft():
    base = os.path.join(SYS, "class/rfkill")
    return {d[6:]: open(os.path.join(base, d, "soft")).read().strip() for d in sorted(os.listdir(base))}


class Fake:
    """A stand-in for rfkill + nmcli as a command runner: it writes the stand-in sysfs."""

    def __init__(self):
        self.calls, self.nm, self.rfkill_fails = [], {"wifi": "enabled", "wwan": "disabled"}, False

    def __call__(self, argv, timeout=5):
        self.calls.append(" ".join(argv))
        base = os.path.join(SYS, "class/rfkill")
        if argv[0] == "rfkill":
            if self.rfkill_fails:
                return 1, ""
            what, arg = argv[1], argv[2]
            val = "1" if what == "block" else "0"
            dirs = sorted(os.listdir(base)) if arg == "all" else ["rfkill" + arg]
            for d in dirs:
                with open(os.path.join(base, d, "soft"), "w") as f:
                    f.write(val + "\n")
            return 0, ""
        if argv[:3] == ["nmcli", "-t", "radio"]:
            return 0, self.nm[argv[3]] + "\n"
        if argv[:2] == ["nmcli", "radio"]:
            v = "enabled" if argv[3] == "on" else "disabled"
            for k in (("wifi", "wwan") if argv[2] == "all" else (argv[2],)):
                self.nm[k] = v
            return 0, ""
        return 127, ""


def fresh():
    shutil.rmtree(SYS, ignore_errors=True)
    radio(0, "wlan", "phy0", "0")
    radio(1, "bluetooth", "hci0", "0")
    radio(2, "bluetooth", "hci1", "1")            # off before airplane mode: must stay off
    try:
        os.unlink(airplane.snapshot_path())
    except OSError:
        pass
    return Fake()


def test_read():
    t.eq(airplane.snapshot_path(), os.path.join(os.environ["XDG_DATA_HOME"], "nfua", "shell", "airplane.json"),
         "one snapshot for the whole shell: ~/.local/share/nfua/shell/airplane.json")
    t.eq(airplane.snapshot_path("/x/y"), "/x/y/airplane.json", "data_dir= moves it")
    empty = os.path.join(TMP, "empty-sys")
    os.makedirs(empty, exist_ok=True)
    t.eq((airplane.radios(empty), airplane.state(empty)), ([], None), "no radios: state unknown (None)")

    class NM:
        def __init__(self, w, m):
            self.v = {"wifi": w, "wwan": m}

        def get(self, k):
            return self.v[k]
    t.eq(airplane.state(empty, nm=NM("disabled", "disabled")), True, "no kernel radios: both switches off = on")
    t.eq(airplane.state(empty, nm=NM("enabled", "disabled")), False, "no kernel radios: Wi-Fi switch on = off")
    t.eq(airplane.state(empty, nm=NM(None, None)), None, "no kernel radios, no NetworkManager: None")
    fresh()
    put("class/rfkill/rfkill7/soft", "junk\n")      # not a radio line: skipped
    put("class/rfkill/notaradio/soft", "0\n")
    t.eq([(r["idx"], r["type"], r["name"], r["soft"], r["hard"]) for r in airplane.radios(SYS)],
         [(0, "wlan", "phy0", False, False), (1, "bluetooth", "hci0", False, False), (2, "bluetooth", "hci1", True, False)],
         "radios(): index, type, name, soft / hard block")
    t.eq(airplane.state(SYS), False, "some radios on: airplane mode off")
    os.environ["NFUA_SYSROOT"] = TMP                # the hw convention: $NFUA_SYSROOT/sys
    try:
        t.eq(len(airplane.radios()), 3, "default sysfs = $NFUA_SYSROOT/sys in tests")
    finally:
        os.environ.pop("NFUA_SYSROOT", None)


def test_on_off():
    f = fresh()
    r = airplane.on(sysfs=SYS, run=f)
    t.eq(r["on"], True, "on(): airplane mode reads on", r)
    t.ok(r["rfkill"] and "rfkill block all" in f.calls, "on(): rfkill block all", f.calls)
    t.eq(soft(), {"0": "1", "1": "1", "2": "1"}, "on(): Wi-Fi AND Bluetooth soft-blocked")
    t.ok("nmcli radio all off" in f.calls and f.nm == {"wifi": "disabled", "wwan": "disabled"} and r["nm"] is True,
         "on(): NetworkManager's switches off too (it would unblock Wi-Fi again)", f.calls)
    snap = json.load(open(airplane.snapshot_path()))
    t.eq((r["snapshot"], snap["v"], snap["nm"], [x["soft"] for x in snap["rfkill"]]),
         (airplane.snapshot_path(), 1, {"wifi": "enabled", "wwan": "disabled"}, [False, False, True]),
         "on(): the radios' state saved first (kernel radios + NetworkManager's switches)")
    f.calls.clear()
    r = airplane.off(sysfs=SYS, run=f)
    t.eq(soft(), {"0": "0", "1": "0", "2": "1"}, "off(): Wi-Fi + hci0 back on, hci1 (off before) stays off")
    t.eq((r["on"], r["from"], r["unblocked"], r["nm"]), (False, "snapshot", [0, 1], ["wifi"]), "off(): the result", r)
    t.ok(f.nm == {"wifi": "enabled", "wwan": "disabled"} and "nmcli radio wifi on" in f.calls
         and "nmcli radio all on" not in f.calls and "rfkill unblock all" not in f.calls,
         "off(): NetworkManager's Wi-Fi back, WWAN (off before) stays off", f.calls)
    t.ok(not os.path.exists(airplane.snapshot_path()), "off(): the snapshot is used up")
    # a radio got another index while airplane mode was on (replugged adapter): found by type + name
    airplane.on(sysfs=SYS, run=f)
    os.rename(os.path.join(SYS, "class/rfkill/rfkill1"), os.path.join(SYS, "class/rfkill/rfkill5"))
    f.calls.clear()
    airplane.off(sysfs=SYS, run=f)
    t.ok(soft() == {"0": "0", "2": "1", "5": "0"} and "rfkill unblock 5" in f.calls,
         "off() after a replug: hci0 (now rfkill5) back on by its name", (soft(), f.calls))
    # neither the index nor the name is found any more: by type (the Action Center's rule since H-26)
    airplane.on(sysfs=SYS, run=f)
    shutil.rmtree(os.path.join(SYS, "class/rfkill/rfkill5"))
    radio(6, "bluetooth", "hci9", "1")
    f.calls.clear()
    airplane.off(sysfs=SYS, run=f)
    t.ok("rfkill unblock 6" in f.calls, "off(): a radio found by neither index nor name comes back by its type", f.calls)
    # turned on elsewhere (no snapshot): everything back on
    f = fresh()
    for i in ("0", "1", "2"):
        put("class/rfkill/rfkill%s/soft" % i, "1\n")
    f.nm = {"wifi": "disabled", "wwan": "disabled"}
    t.eq(airplane.state(SYS), True, "airplane on from elsewhere, nothing saved")
    r = airplane.off(sysfs=SYS, run=f)
    t.ok(r["from"] == "all" and "rfkill unblock all" in f.calls and "nmcli radio all on" in f.calls
         and soft() == {"0": "0", "1": "0", "2": "0"} and r["on"] is False, "no snapshot: every radio back on", (r, f.calls))


def test_rfkill_refused():
    f = fresh()
    f.rfkill_fails = True
    bt = {"powered": True, "sets": []}

    def bluez(on):
        was = bt["powered"]
        if was != on:
            bt["sets"].append(on)
            bt["powered"] = on
        return was
    r = airplane.on(sysfs=SYS, run=f, bluez=bluez)
    t.ok(r["rfkill"] is False and f.nm["wifi"] == "disabled" and bt["sets"] == [False] and r["bluez"] is True,
         "rfkill refused: Wi-Fi off through NetworkManager, Bluetooth off through the BlueZ hook", (r, bt))
    r = airplane.off(sysfs=SYS, run=f, bluez=bluez)
    t.ok(f.nm == {"wifi": "enabled", "wwan": "disabled"} and bt["sets"] == [False, True] and r["bluez"] is True,
         "rfkill refused: off brings Wi-Fi and Bluetooth back, WWAN stays off", (r, bt))
    bt.update(powered=False, sets=[])
    airplane.on(sysfs=SYS, run=f, bluez=bluez)
    airplane.off(sysfs=SYS, run=f, bluez=bluez)
    t.eq(bt["sets"], [], "Bluetooth that was off stays off (no change either way)")
    f = fresh()
    r = airplane.on(sysfs=SYS, run=f, bluez=bluez)
    t.eq(r["bluez"], None, "rfkill works: the BlueZ hook is not used")


def test_nm_backend():
    """An app's own NetworkManager plumbing (Network Settings passes its D-Bus client)."""
    f = fresh()

    class NM:
        def __init__(self):
            self.v, self.log = {"wifi": "enabled", "wwan": "enabled"}, []

        def get(self, k):
            return self.v[k]

        def set(self, k, on):
            self.log.append((k, on))
            self.v[k] = "enabled" if on else "disabled"

        def all(self, on):
            self.log.append(("all", on))
            for k in self.v:
                self.v[k] = "enabled" if on else "disabled"
            return True
    nm = NM()
    airplane.on(sysfs=SYS, run=f, nm=nm)
    t.ok(nm.log == [("all", False)] and not any(c.startswith("nmcli") for c in f.calls),
         "nm=: the app's own switches are used, nmcli is never run", (nm.log, f.calls))
    airplane.off(sysfs=SYS, run=f, nm=nm)
    t.eq(nm.log[1:], [("wifi", True), ("wwan", True)], "nm=: off turns back on the switches that were on")

    class Denied(Exception):
        pass

    class NoAuth(NM):
        def all(self, on):
            raise Denied("password not given")
    fresh()
    try:
        airplane.on(sysfs=SYS, run=f, nm=NoAuth())
        t.ok(False, "an nm= error reaches the caller")
    except Denied:
        t.ok(os.path.exists(airplane.snapshot_path()), "an nm= error reaches the caller, after the snapshot is saved")


def test_adopt():
    fresh()
    old = paths.data_dir("actioncenter", "airplane.json")
    t.eq(airplane.old_paths(), [old], "the Action Center's old file is the default old path")
    os.makedirs(os.path.dirname(old), exist_ok=True)
    json.dump({"v": 1, "rfkill": [{"idx": 0, "type": "wlan", "name": "phy0", "soft": False}], "nm": {}}, open(old, "w"))
    for i in ("0", "1", "2"):
        put("class/rfkill/rfkill%s/soft" % i, "1\n")
    f = Fake()
    r = airplane.off(sysfs=SYS, run=f)
    t.ok(not os.path.exists(old) and r["from"] == "snapshot" and soft() == {"0": "0", "1": "1", "2": "1"},
         "off(): the Action Center's old snapshot is moved and used (only phy0 was on)", (r, soft()))
    json.dump({"v": 1}, open(old, "w"))
    t.eq(airplane.adopt(), old, "adopt(): moved once")
    t.ok(not os.path.exists(old) and os.path.exists(airplane.snapshot_path()), "adopt(): now at the shared place")
    json.dump({"v": 1, "stale": True}, open(old, "w"))
    t.eq(airplane.adopt(), None, "adopt(): an old file next to a shared one is not moved")
    t.ok(not os.path.exists(old) and not airplane.load().get("stale"), "... it is removed, the shared one kept")
    own = os.path.join(TMP, "own-data")
    alt = os.path.join(TMP, "elsewhere.json")
    json.dump({"v": 1}, open(alt, "w"))
    t.eq(airplane.adopt(old=alt, data_dir=own), alt, "adopt(old=, data_dir=): both injectable")
    t.ok(os.path.exists(os.path.join(own, "airplane.json")), "... moved into data_dir")
    t.eq(airplane.adopt(data_dir=own), None, "data_dir= given, no old=: the default old path is not touched")


def test_default_run():
    t.ok(paths.in_test(), "this file runs inside a harness")
    t.eq(airplane.default_run(["no-such-tool-xyz"]), (127, ""), "a missing program: 127")
    real = shutil.which("true")
    if real:
        t.eq(airplane.default_run(["true"])[0], 126, "inside a harness a real system program is refused (126)", real)
    stand = os.path.join(TMP, "bin")
    os.makedirs(stand, exist_ok=True)
    with open(os.path.join(stand, "rfkill"), "w") as f:
        f.write("#!/bin/sh\necho \"stand-in $*\"\n")
    os.chmod(os.path.join(stand, "rfkill"), 0o755)
    path = os.environ.get("PATH", "")
    os.environ["PATH"] = stand + os.pathsep + path
    try:
        t.eq(airplane.default_run(["rfkill", "block", "all"]), (0, "stand-in block all\n"),
             "a test's stand-in on PATH runs")
    finally:
        os.environ["PATH"] = path
    t.ok(airplane._system_tool("/usr/sbin/rfkill") and airplane._system_tool("/bin/sh")
         and not airplane._system_tool(os.path.join(stand, "rfkill")), "system folders are recognised")


def test_sbin_and_dev_rfkill_0244():
    """0.2.44 (M-70): /usr/sbin/rfkill fallback lookup + pure-Python /dev/rfkill fallback when binary missing."""
    import struct
    f = fresh()
    # 1. _find_tool finds /usr/sbin/rfkill even if /usr/sbin is omitted from PATH
    fake_sbin = os.path.join(TMP, "fake_sbin")
    os.makedirs(fake_sbin, exist_ok=True)
    saved_extra = airplane.EXTRA_TOOL_DIRS
    saved_path = os.environ.get("PATH", "")
    rf_bin = os.path.join(fake_sbin, "rfkill")
    with open(rf_bin, "w") as fh:
        fh.write("#!/bin/sh\necho \"sbin $*\"\n")
    os.chmod(rf_bin, 0o755)
    airplane.EXTRA_TOOL_DIRS = (fake_sbin,)
    os.environ["PATH"] = "/nonexistent"
    try:
        t.eq(airplane._find_tool("rfkill", include_sbin=True), rf_bin,
             "_find_tool locates rfkill in sbin dirs when missing from user PATH")
        t.eq(airplane.default_run(["rfkill", "block", "all"]), (127, ""),
             "inside a test harness, stripping PATH still returns 127 without leaking sbin")
    finally:
        airplane.EXTRA_TOOL_DIRS = saved_extra
        os.environ["PATH"] = saved_path

    # 2. When rfkill binary is missing (rc=127), /dev/rfkill fallback writes the 8-byte rfkill_event struct
    dev_fifo = os.path.join(TMP, "fake_dev_rfkill")
    open(dev_fifo, "wb").close()

    def no_rfkill_run(argv, timeout=5):
        if argv[0] == "rfkill":
            return 127, ""
        return f(argv, timeout)

    r_on = airplane.on(sysfs=SYS, run=no_rfkill_run, dev_rfkill=dev_fifo)
    raw = open(dev_fifo, "rb").read()
    t.ok(r_on["rfkill"] is True and len(raw) == 8,
         "dev_rfkill fallback writes 8-byte event when rfkill binary is missing (127)", (r_on, len(raw)))
    t.eq(struct.unpack("=IBBBB", raw), (0, airplane.RFKILL_TYPE_ALL, airplane.RFKILL_OP_CHANGE_ALL, 1, 0),
         "on() writes RFKILL_OP_CHANGE_ALL soft=1")

    # 3. Real /dev/rfkill is refused inside a test harness when dev_rfkill=None or ""
    t.eq(airplane._dev_rfkill(airplane.RFKILL_OP_CHANGE_ALL, True), False,
         "test harness refuses touching real /dev/rfkill")
    t.eq(airplane._dev_rfkill(airplane.RFKILL_OP_CHANGE_ALL, True, dev_rfkill=""), False,
         "test harness refuses empty dev_rfkill=''")

    # 4. off() unblocks via /dev/rfkill fallback per-index when binary is missing
    open(dev_fifo, "wb").close()
    r_off = airplane.off(sysfs=SYS, run=no_rfkill_run, dev_rfkill=dev_fifo)
    raw_off = open(dev_fifo, "rb").read()
    events = [struct.unpack("=IBBBB", raw_off[i:i + 8]) for i in range(0, len(raw_off), 8)]
    t.eq(r_off["unblocked"], [0, 1], "off() unblocks previously-on Wi-Fi + Bluetooth via /dev/rfkill", r_off)
    t.eq(events, [(0, 0, airplane.RFKILL_OP_CHANGE, 0, 0), (1, 0, airplane.RFKILL_OP_CHANGE, 0, 0)],
         "off() writes RFKILL_OP_CHANGE soft=0 for each previously active radio")


for fn in (test_read, test_on_off, test_rfkill_refused, test_nm_backend, test_adopt, test_default_run, test_sbin_and_dev_rfkill_0244):
    t.section(fn)
rc = t.finish()
if rc == 0 and os.path.realpath(TMP).startswith(os.path.realpath(BASE) + os.sep):
    shutil.rmtree(TMP, ignore_errors=True)
else:
    print("kept:", TMP)
sys.exit(rc)
