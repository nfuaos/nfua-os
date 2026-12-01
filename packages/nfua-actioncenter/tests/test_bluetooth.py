"""Bluetooth quick action + Connect pane (2026-11-19) on a stand-in BlueZ (tests/fake_bluez.py) on
its OWN private bus: the real adapter, the real system bus and real pairings are never reached.

    python3 tests/test_bluetooth.py        # picture shots/connect-dark.png

Checks: no adapter = tiles hidden (and not offered by "+ Add"), the BlueZ reader (paired only,
connected first, battery), the change gate (a test or a Claude session never changes the real
adapter), the Connect pane (rows, one-click connect / disconnect, a failing device, battery by
event), the Bluetooth tile on / off + "Turn on", "Pair a new device" -> nfua-devices, an adapter
that goes away and comes back, the pinned order kept while hidden."""
import common
from common import check
from nfua_common import testing
import json
import os
import subprocess
import sys
import time

STUB = os.environ["NFUA_AC_STUB"]
TMP = common.TMP
# a stand-in nfua-devices on PATH: "Pair a new device" must find it through the app table
BIN = os.path.join(TMP, "bin")
os.makedirs(BIN, exist_ok=True)
with open(os.path.join(BIN, "nfua-devices"), "w") as f:
    f.write("#!/bin/sh\nexit 0\n")
os.chmod(os.path.join(BIN, "nfua-devices"), 0o755)
os.environ["PATH"] = BIN + os.pathsep + os.environ.get("PATH", "")

import bluetooth  # noqa: E402
import tiles as T  # noqa: E402
import options  # noqa: E402

# ---------------------------------------------------------------- no adapter (nothing reachable)
os.environ.pop(bluetooth.ENV, None)
st = bluetooth.state()
check(st["present"] is False and st["devices"] == [] and not bluetooth.present(), "test without a stand-in: absent", st)
check(T.Bluetooth(None).present() is False and T.Connect(None).present() is False, "both tiles absent")
check(bluetooth.check_change() is not None, "a test never changes the real adapter")
try:
    bluetooth.set_powered(False)
    check(False, "set_powered refused on the real bus")
except bluetooth.Refused:
    check(True, "set_powered refused on the real bus")
check(options.TILE_IDS == [c.id for c in T.ALL] and options.DEFAULT_TILES == T.DEFAULT_ORDER
      and {"bluetooth", "connect"} <= set(T.DEFAULT_ORDER), "pinned by default, options table matches")
src = open(os.path.join(common.ROOT, "bluetooth.py")).read()
check("Pair\"" not in src and "RemoveDevice" not in src and "StartDiscovery" not in src,
      "the Action Center never pairs / removes / searches itself (Devices and Printers does)")

# ---------------------------------------------------------------- the private bus + stand-in BlueZ
import tempfile  # noqa: E402
# a socket path must be short (108 bytes): the harness's private runtime folder, else /tmp
_rt = os.environ.get("XDG_RUNTIME_DIR") or ""
SOCKDIR = tempfile.mkdtemp(prefix="acbt-", dir=_rt if _rt and len(_rt) < 60 and os.path.isdir(_rt) else "/tmp")
conf = os.path.join(TMP, "bus.conf")
with open(conf, "w") as f:
    f.write('<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN" '
            '"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">\n<busconfig><type>session</type>'
            '<listen>unix:dir=%s</listen><auth>EXTERNAL</auth><policy context="default">'
            '<allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/>'
            '</policy></busconfig>\n' % SOCKDIR)
busd = subprocess.Popen(["dbus-daemon", "--config-file=" + conf, "--nofork", "--print-address=1"],
                        stdout=subprocess.PIPE, text=True, env=dict(os.environ))   # the harness's private runtime folder
addr = busd.stdout.readline().strip()
check(addr.startswith("unix:") and SOCKDIR in addr, "private bus in the test's own folder", addr)
fake = subprocess.Popen([sys.executable, os.path.join(common.HERE, "fake_bluez.py"), addr], stdout=subprocess.PIPE,
                        text=True)
check(fake.stdout.readline().strip() == "ready", "stand-in BlueZ ready")
os.environ[bluetooth.ENV] = addr


def ctl(method, *args):
    import dbus
    b = dbus.bus.BusConnection(addr)
    try:
        return b.call_blocking("org.bluez", "/test", "test.Control", method,
                               {"DropAdapter": "", "AddAdapter": "", "Calls": "", "Battery": "sy"}[method], args)
    finally:
        b.close()


def stop():
    if bluetooth._conn is not None:    # our Gio connection goes before its bus does
        bluetooth._conn.close_sync(None)
        bluetooth._conn = None
    for pr in (fake, busd):            # our own children, by pid
        pr.kill()
        pr.wait(5)
    import shutil
    shutil.rmtree(SOCKDIR, ignore_errors=True)


try:
    # ------------------------------------------------------------ reader
    st = bluetooth.state()
    names = [d["name"] for d in st["devices"]]
    check(st["present"] and st["powered"] and st["adapter"] == "/org/bluez/hci0" and bluetooth.present(),
          "adapter found, powered", st)
    check(names == ["WH-1000XM4", "Kitchen Speaker", "Xbox Controller"],
          "paired only (the unpaired phone is not listed), connected first, then by name", names)
    dA, dC, dB = st["devices"]
    check(dA["battery"] == 80 and dB["battery"] is None and dA["kind"] == "headset" and dB["kind"] == "gamepad"
          and dC["kind"] == "speaker_box", "battery + kinds", st["devices"])
    check(bluetooth.device_line(dA) == "Connected · 80 %" and bluetooth.device_line(dB) == "Paired"
          and bluetooth.device_line(dB, "connect") == "Connecting…", "second lines")
    check(bluetooth.check_change() is None, "changes allowed on the stand-in")
    for marker in ("CLAUDE_TEST_MARK", "ANTIGRAVITY_TEST_MARK", "AGY_TEST_MARK"):
        os.environ[marker] = "1"
        check(bluetooth.agent_in_chain() is not None, "agent marker %s is found" % marker)
        del os.environ[marker]

    # ------------------------------------------------------------ the daemon
    json.dump({"v": 3, "tiles": T.DEFAULT_ORDER}, open(os.environ["NFUA_AC_CONFIG"], "w"))
    from PyQt6.QtCore import QEvent, QPointF, Qt
    from PyQt6.QtGui import QMouseEvent
    from PyQt6.QtWidgets import QApplication
    app = QApplication(sys.argv[:1])
    import actioncenter
    import panel as P

    def spin(sec, until=None):
        end = time.time() + sec
        while time.time() < end:
            app.processEvents()
            if until and until():
                return True
            time.sleep(0.01)
        return until() if until else True

    def click(p, pos):
        for k in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            b = Qt.MouseButton.LeftButton
            QApplication.sendEvent(p, QMouseEvent(k, QPointF(pos), QPointF(p.mapToGlobal(pos)), b,
                                                  b if k == QEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton,
                                                  Qt.KeyboardModifier.NoModifier))
        app.processEvents()

    def dev(path_end):
        return next((x for x in (p.bt or {}).get("devices", []) if x["path"].endswith(path_end)), None)

    def rect(tid):
        return next(r for t, r in p._tile_rects() if t is not None and t.id == tid)

    def actions_log():
        try:
            return open(os.path.join(STUB, "actions.log")).read()
        except OSError:
            return ""

    d = actioncenter.Daemon(app)
    p = d.panel
    check(spin(5, lambda: p.bt is not None and p.bt.get("present")), "daemon read BlueZ at start")
    check(d.events.bus_ok.get("bluez") is True, "BlueZ signals matched on the stand-in's bus", d.events.bus_ok)
    p.open()
    p.resize(396, 1040)
    p.relayout()
    d._shown()
    shown = [t.id for t in p.shown_tiles()]
    check("bluetooth" in shown and "connect" in shown, "both tiles shown with an adapter", shown)
    check(spin(5, lambda: (p.tile_states.get("bluetooth") or {}).get("on") is True), "Bluetooth tile lit (powered)",
          p.tile_states.get("bluetooth"))
    check(T.Bluetooth(d).settings and T.Bluetooth(d).settings[0].endswith("/nfua-devices"),
          "right-click > settings = Devices and Printers", T.Bluetooth(d).settings)

    # ------------------------------------------------------------ the Connect pane
    start0 = p.bottom()["start"]
    click(p, rect("connect").center())
    check(p.isVisible() and p.connect_open and p.connect_shown(), "Connect opens the pane, the panel stays open")
    kinds = [k for k, _d, _r in p._connect_rects()]
    check(kinds == ["title", "dev", "dev", "dev", "pair"], "title, 3 devices, pair link", kinds)
    B = p.bottom()
    rs = p._connect_rects()
    check(B["start"] < start0 and rs[0][2].top() > B["start"] and rs[-1][2].bottom() < B["coll"],
          "pane between the list and Collapse; the list shrinks", (B, start0))
    check(p.view_rect().bottom() <= B["start"], "list ends above the pane")
    p.grab().save(os.path.join(common.ROOT, "shots", "connect-dark.png"))

    pB = dev("dev_AA_00_00_00_00_02")["path"]
    btn = next(p._bt_btn_rect(r) for k, dd, r in p._connect_rects() if k == "dev" and dd["path"] == pB)
    check(p.hit(btn.center()) == ("btbtn", pB), "Connect button hit")
    click(p, btn.center())
    check(p.bt_busy.get(pB) == "connect", "Connecting… at once")
    check(spin(5, lambda: dev("_02") and dev("_02")["connected"] and pB not in p.bt_busy),
          "controller connected (one click)", p.bt_busy)
    check("Connect " + pB in ctl("Calls"), "Device1.Connect sent to the stand-in")
    check(p.bt["devices"][0]["connected"] and p.bt["devices"][1]["connected"], "connected ones first")

    pA = dev("_01")["path"]
    btn = next(p._bt_btn_rect(r) for k, dd, r in p._connect_rects() if k == "dev" and dd["path"] == pA)
    click(p, btn.center())
    check(spin(5, lambda: not dev("_01")["connected"] and pA not in p.bt_busy), "headphones disconnected")

    pC = dev("_03")["path"]
    btn = next(p._bt_btn_rect(r) for k, dd, r in p._connect_rects() if k == "dev" and dd["path"] == pC)
    click(p, btn.center())
    check(spin(5, lambda: str(p.bt_busy.get(pC, "")).startswith("error:")), "failing speaker: error kept", p.bt_busy)
    check("Couldn't connect" in bluetooth.device_line(dev("_03"), p.bt_busy[pC]) and not dev("_03")["connected"],
          "plain error line", p.bt_busy.get(pC))

    n_ev = d.events.counts["bluez"]
    ctl("Battery", pA, 55)
    check(spin(5, lambda: dev("_01")["battery"] == 55), "battery level by event", dev("_01"))
    check(d.events.counts["bluez"] > n_ev, "the change came as a BlueZ signal")

    # ------------------------------------------------------------ Bluetooth on / off
    click(p, rect("bluetooth").center())
    check(spin(5, lambda: p.bt and not p.bt["powered"]), "tile turns the adapter off")
    check("Set Powered False" in ctl("Calls"), "Adapter1.Powered = false on the stand-in")
    check(spin(3, lambda: (p.tile_states.get("bluetooth") or {}).get("on") is False), "tile dark")
    kinds = [k for k, _d, _r in p._connect_rects()]
    check(kinds == ["title", "off", "pair"], "pane says Bluetooth is off", kinds)
    r_off = next(r for k, _d, r in p._connect_rects() if k == "off")
    check(p.hit(p._bt_btn_rect(r_off).center()) == ("bton",), "Turn on hit")
    click(p, p._bt_btn_rect(r_off).center())
    check(spin(5, lambda: p.bt["powered"] and (p.tile_states.get("bluetooth") or {}).get("on") is True),
          "Turn on: adapter and tile on again")

    # ------------------------------------------------------------ Pair a new device
    r_pair = next(r for k, _d, r in p._connect_rects() if k == "pair")
    lr = p._bt_link_rect(r_pair, "Pair a new device")
    check(p.hit(lr.center()) == ("btpair",), "pair link hit")
    click(p, lr.center())
    check(not p.isVisible() and ("spawn " + os.path.join(BIN, "nfua-devices")) in actions_log(),
          "Pair a new device opens Devices and Printers (nfua-devices) and closes the panel", actions_log())

    # ------------------------------------------------------------ the pane is closed on the next open
    p.open()
    p.resize(396, 1040)
    p.relayout()
    d._shown()
    check(not p.connect_open and not p._connect_rects(), "fresh open: no pane")

    # ------------------------------------------------------------ adapter gone / back
    click(p, rect("connect").center())
    ctl("DropAdapter")
    check(spin(5, lambda: p.bt and not p.bt["present"]), "adapter removed: read as absent")
    shown = [t.id for t in p.shown_tiles()]
    check("bluetooth" not in shown and "connect" not in shown and not p.connect_shown(),
          "tiles and pane hidden without an adapter", shown)
    check(all(t is not None and t.id not in ("bluetooth", "connect") for t, _r in p._tile_rects()), "no rect for them")
    p.toggle_edit()
    check(all(t.id not in ("bluetooth", "connect") for t in p.hidden_tiles()), "+ Add does not offer them")
    order = [t.id for t in p.tiles if t.present()]
    first = next(r for t, r in p._tile_rects() if t is not None and t.id == order[0])
    last = next(r for t, r in p._tile_rects() if t is not None and t.id == order[-1])
    p._drag_tile_to(order[0], last.center())
    check([t.id for t in p.shown_tiles()][-1] == order[0], "reorder works with hidden pinned tiles")
    p.toggle_edit()
    check(spin(2, lambda: "bluetooth" in d.settings["tiles"] and "connect" in d.settings["tiles"]),
          "hidden tiles stay pinned in the saved order", d.settings["tiles"])
    ctl("AddAdapter")
    check(spin(5, lambda: p.bt and p.bt["present"] and "connect" in [t.id for t in p.shown_tiles()]),
          "adapter back: tiles back")

    # ------------------------------------------------------------ M-126 UID-0 ancestor boundary
    import types
    from nfua_common import automation
    fake_proc = os.path.join(TMP, "m126_proc")

    def _write_proc(proc_pid, ppid, comm, env_bytes, mode=0o444):
        pdir = os.path.join(fake_proc, str(proc_pid))
        os.makedirs(pdir, exist_ok=True)
        with open(os.path.join(pdir, "stat"), "wb") as f:
            f.write(b"%d (%s) S %d 1 1 0 -1 0 0 0 0 0 0 0 0 20 0 1 0 1 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 17 0 0 0 0 0 0\n"
                    % (proc_pid, comm.encode(), ppid))
        epath = os.path.join(pdir, "environ")
        with open(epath, "wb") as f:
            f.write(env_bytes)
        os.chmod(epath, mode)

    _write_proc(3000, 1, "lightdm", b"PATH=/usr/sbin:/usr/bin\0", mode=0o000)
    _write_proc(3001, 3000, "xfce4-session", b"HOME=/home/user\0DISPLAY=:0\0")
    _write_proc(3002, 3001, "nfua-actioncenter", b"HOME=/home/user\0DISPLAY=:0\0")
    _write_proc(3010, 3001, "agent-host", (automation.prefixes()[0] + "_SESSION=1\0HOME=/home/user\0").encode())
    _write_proc(3011, 3010, "nfua-actioncenter", b"HOME=/home/user\0DISPLAY=:0\0")
    _write_proc(3020, 3001, "same-uid-locked", b"HOME=/home/user\0", mode=0o000)
    _write_proc(3021, 3020, "nfua-actioncenter", b"HOME=/home/user\0DISPLAY=:0\0")
    _write_proc(3022, 3010, "same-uid-locked-agent", b"HOME=/home/user\0", mode=0o000)
    _write_proc(3023, 3022, "nfua-actioncenter", b"HOME=/home/user\0DISPLAY=:0\0")
    _write_proc(3030, 1, "same-uid-root-child", b"HOME=/home/user\0", mode=0o000)
    _write_proc(3031, 3030, "nfua-actioncenter", b"HOME=/home/user\0DISPLAY=:0\0")

    fake_sys = os.path.join(TMP, "m126_sys")
    os.makedirs(os.path.join(fake_sys, "class", "power_supply", "BAT0"), exist_ok=True)
    with open(os.path.join(fake_sys, "class", "power_supply", "BAT0", "type"), "w") as f:
        f.write("Battery\n")
    pp_state = os.path.join(TMP, "m126_profile")
    with open(os.path.join(BIN, "powerprofilesctl"), "w") as f:
        f.write('#!/bin/sh\ncase "$1" in get) cat "%s" 2>/dev/null || echo balanced;; set) echo "$2" > "%s";; esac\n'
                % (pp_state, pp_state))
    os.chmod(os.path.join(BIN, "powerprofilesctl"), 0o755)

    saved_env = dict(os.environ)
    orig_in_tree = automation.in_tree
    orig_geteuid = os.geteuid
    orig_stat = os.stat
    orig_getpid = os.getpid
    orig_getppid = os.getppid
    orig_connection = bluetooth._connection
    orig_stub, orig_sysfs = T.STUB, T.SYSFS
    lightdm_dir = os.path.realpath(os.path.join(fake_proc, "3000"))
    cur_tree = {"pid": 3002, "ppid": 3001}

    def _standin_conn():
        from gi.repository import Gio
        if bluetooth._conn is not None and not bluetooth._conn.is_closed():
            return bluetooth._conn
        flags = (Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                 Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION)
        bluetooth._conn = Gio.DBusConnection.new_for_address_sync(addr, flags, None, None)
        return bluetooth._conn

    try:
        for k in list(os.environ):
            if k == bluetooth.ENV or k in bluetooth.HARNESS_VARS or k.endswith("_STUB") or automation.is_marker(k):
                os.environ.pop(k, None)
        T.STUB = ""
        T.SYSFS = fake_sys
        bluetooth._connection = _standin_conn
        automation.in_tree = lambda pid, stop_pid=1, proc="/proc", max_depth=automation.MAX_DEPTH: (
            orig_in_tree(pid, stop_pid=stop_pid, proc=fake_proc, max_depth=max_depth)
        )
        os.geteuid = lambda: 1000
        os.stat = lambda path, *a, **kw: (
            types.SimpleNamespace(st_uid=0)
            if isinstance(path, (str, bytes, os.PathLike)) and os.path.realpath(path) == lightdm_dir
            else orig_stat(path, *a, **kw)
        )
        os.getpid = lambda: cur_tree["pid"]
        os.getppid = lambda: cur_tree["ppid"]

        # 1. Non-root desktop session: app(1000) -> xfce4-session(1000) -> lightdm(0, chmod 000 environ)
        cur_tree.update(pid=3002, ppid=3001)
        check(not bluetooth.fake() and not bluetooth.in_test(),
              "M-126: real automation gate active (stand-in/harness env cleared)")
        check(bluetooth.agent_in_chain() is None,
              "M-126: non-root desktop session stops cleanly at UID-0 ancestor", bluetooth.agent_in_chain())
        check(bluetooth.check_change() is None,
              "M-126: Bluetooth check_change ALLOWED in non-root desktop session")
        st_off = T.Bluetooth(None).activate(True)
        check(st_off and st_off["on"] is False, "M-126: Bluetooth tile off ALLOWED in desktop session", st_off)
        st_on = T.Bluetooth(None).activate(False)
        check(st_on and st_on["on"] is True, "M-126: Bluetooth tile on ALLOWED in desktop session", st_on)
        bs = T.BatterySaver(None)
        check(bs.present() and bs.activate(False)["on"] is True and bs.activate(True)["on"] is False,
              "M-126: Battery Saver ALLOWED in non-root desktop session")

        # 2. Same-UID agent ancestor in /proc (even with own environ stripped)
        cur_tree.update(pid=3011, ppid=3010)
        check(bluetooth.agent_in_chain() == "3010",
              "M-126: same-UID agent ancestor detected in /proc", bluetooth.agent_in_chain())
        why_agent = bluetooth.check_change()
        check(why_agent is not None and "3010" in why_agent,
              "M-126: Bluetooth check_change BLOCKED with same-UID agent ancestor", why_agent)
        try:
            bluetooth.set_powered(False)
            check(False, "M-126: set_powered refused with same-UID agent ancestor")
        except bluetooth.Refused:
            check(True, "M-126: set_powered refused with same-UID agent ancestor")
        check(T.Bluetooth(None).activate(True) is None and bluetooth.state()["powered"] is True,
              "M-126: Bluetooth tile blocked and adapter unchanged with same-UID agent ancestor")

        # 3. Same-UID non-dumpable ancestor (N-07 SSH): valid parent walks past it; ppid <= 1 fails closed
        cur_tree.update(pid=3021, ppid=3020)
        check(bluetooth.agent_in_chain() is None and bluetooth.check_change() is None,
              "M-126/N-07: same-UID non-dumpable ancestor with clean parent walks to None",
              bluetooth.agent_in_chain())
        cur_tree.update(pid=3023, ppid=3022)
        check(bluetooth.agent_in_chain() == "3010",
              "M-126/N-07: same-UID non-dumpable ancestor still catches agent parent", bluetooth.agent_in_chain())
        cur_tree.update(pid=3031, ppid=3030)
        why_locked = bluetooth.check_change()
        check(why_locked is not None and "fail closed" in why_locked,
              "M-126: same-UID unreadable environ with ppid<=1 still fails closed", why_locked)
    finally:
        T.STUB, T.SYSFS = orig_stub, orig_sysfs
        bluetooth._connection = orig_connection
        os.getpid = orig_getpid
        os.getppid = orig_getppid
        os.stat = orig_stat
        os.geteuid = orig_geteuid
        automation.in_tree = orig_in_tree
        os.environ.clear()
        os.environ.update(saved_env)
        for locked in (3000, 3020, 3022, 3030):
            try:
                os.chmod(os.path.join(fake_proc, str(locked), "environ"), 0o600)
            except OSError:
                pass

    # ------------------------------------------------------------ STATS
    s = d.stats()
    check(s["bt"]["present"] and "bluetooth" in s["shown_tiles"] and "connect" in s["geom"], "STATS carries Bluetooth")
    p.close()
    calls = ctl("Calls")
    check(not any(c.startswith(("Pair", "Remove")) for c in calls), "nothing paired or removed", list(calls))
finally:
    stop()
testing.qt_exit(common.done("bluetooth"))
