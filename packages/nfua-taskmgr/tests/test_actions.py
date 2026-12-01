#!/usr/bin/env python3
"""Row actions and list rules of Wave B1 (2026-11-27):

  * Options > Minimize on use: "Switch to" minimizes Task Manager (Bring to front does not)
  * "Service Host: NAME" for a system unit's .scope as well as its .service
  * Power usage trend: seeded with a group's first real reading, keys of ended groups dropped
  * Open file location: xdg-open opens the folder when no file manager answers on the bus
  * Search online: the address of Options key searchUrl ({q}), else the built-in default
  * Performance > network: VPN / tunnel adapters (operstate "unknown", switched on, carrier) are shown

Everything runs on the test's private X screen and bus; xdg-open and the file manager are stand-ins
(tests/fakefilemanager.py); "system unit" processes are the test's own dummies, put into a stand-in
cgroup by the test hook NFUA_TASKMGR_TEST_CGROUP (no root); the network adapters of the last part are a
stand-in tree ($NFUA_SYSROOT with proc/net/dev and sys/class/net), plus a read-only look at this PC's."""
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *  # noqa: E402,F403

FAKE_FM = os.path.join(HERE, "fakefilemanager.py")


def row(s, key):
    rows = find_rows(s.dump(), lambda r: r["key"] == key)
    return rows[0] if rows else None


def wait_row(s, key, timeout=10):
    return wait_for(lambda: (s.refresh(), row(s, key))[1], timeout)


def context(s, key, entry):
    """Right-click the Processes row KEY and choose ENTRY, as the user does (the test hook's menu camera)."""
    r = s.tm("context", os.path.join(s.tmp, "menu.png"), entry, key)
    if not (r and r.get("ok")):
        return False
    res = wait_for(lambda: (s.tm("contextresult", quiet=True) or {}).get("menu"), 5) or {}
    return bool(res.get("picked"))


def active_title(s):
    out = subprocess.run(["xprop", "-root", "_NET_ACTIVE_WINDOW"], env=s.env, capture_output=True, text=True).stdout
    wid = out.split("#")[-1].split(",")[0].strip() if "#" in out else ""      # "window id # 0x800007, 0x0"
    if not wid.startswith("0x") or int(wid, 16) == 0:
        return ""
    name = subprocess.run(["xprop", "-id", wid, "_NET_WM_NAME"], env=s.env, capture_output=True, text=True).stdout
    return name.split("=", 1)[1].strip().strip('"') if "=" in name else ""


def stand_in_xdg_open(s):
    """A stand-in xdg-open first on the app's PATH: notes its arguments, opens nothing."""
    d = os.path.join(s.tmp, "openbin")
    os.makedirs(d, exist_ok=True)
    log = os.path.join(s.tmp, "xdg-open.log")
    with open(os.path.join(d, "xdg-open"), "w") as f:
        f.write("#!/bin/sh\nprintf '%s\\n' \"$*\" >> " + log + "\n")
    os.chmod(os.path.join(d, "xdg-open"), 0o755)
    return d, log


def lines(path):
    try:
        with open(path) as f:
            return [l.rstrip("\n") for l in f if l.strip()]
    except OSError:
        return []


def own_unit_dummy(s, name, busy):
    """The test's own dummy NAME (a copy of tm-dummies), detached: one parent (+ one busy child)."""
    exe = os.path.join(s.tmp, "units", name)
    os.makedirs(os.path.dirname(exe), exist_ok=True)
    shutil.copy(DUMMIES, exe)
    out = subprocess.run([exe, "1" if busy else "0", "detach"] + (["busy"] if busy else []), env=s.env,
                         capture_output=True, text=True).stdout
    pid = int(out.split()[1])
    wait_for(lambda: open(f"/proc/{pid}/comm").read().strip() == name[:15], 4)
    return pid, exe


def kill_unit_dummy(pid, name):
    """SIGKILL our own dummy parent (its children die with it), by PID after checking its name."""
    try:
        with open(f"/proc/{pid}/comm") as f:
            if f.read().strip() == name[:15]:
                os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


# ------------------------------------------------------------------------------------------------
def test_minimize_on_use():
    s = Session()
    try:
        s.start()
        win = s.window("Switch target window", "tmswitch")
        g = wait_for(lambda: (s.refresh(), next(iter(find_rows(s.dump(), lambda r: r["type"] == "group" and "tmswitch" in r["name"])), None))[1], 10)
        check("minimize on use: the test window's app row", g is not None)
        if not g:
            return
        key = g["key"]
        check("Minimize on use is off by default", (s.tm("checked", "minimizeOnUse") or {}).get("checked") is False)
        check("Switch to (option off): chosen from the row's menu", context(s, key, "Switch to"))
        check("Switch to (option off): the window is activated", wait_for(lambda: active_title(s) == "Switch target window", 4), active_title(s))
        time.sleep(0.6)
        check("Switch to (option off): Task Manager stays open", s.dump().get("visible") is True)

        s.client("--show")
        wait_for(lambda: s.dump().get("visible") and active_title(s) != "Switch target window", 4)
        s.tm("option", "minimizeOnUse", 1)
        check("Minimize on use: the menu check is on", (s.tm("checked", "minimizeOnUse") or {}).get("checked") is True)
        # Bring to front (a window row) is not "Switch to": Task Manager stays
        s.tm("tabcmd", "expand", key)
        wrow = wait_for(lambda: (s.refresh(), next(iter(find_rows(s.dump(), lambda r: r["type"] == "window" and r["name"] == "Switch target window")), None))[1], 6)
        check("the app row opens to its window", wrow is not None)
        if wrow:
            check("Bring to front: chosen", context(s, wrow["key"], "Bring to front"))
            check("Bring to front: the window is activated", wait_for(lambda: active_title(s) == "Switch target window", 4), active_title(s))
            time.sleep(0.6)
            check("Bring to front (option on): Task Manager stays open", s.dump().get("visible") is True)
            s.client("--show")
            wait_for(lambda: s.dump().get("visible") and active_title(s) != "Switch target window", 4)
        check("Switch to (option on): chosen", context(s, key, "Switch to"))
        check("Switch to (option on): the window is activated", wait_for(lambda: active_title(s) == "Switch target window", 4), active_title(s))
        check("Switch to (option on): Task Manager is minimized", wait_for(lambda: s.dump().get("visible") is False, 4), s.dump().get("visible"))
        st = json.loads(s.client("--status")[1] or "{}")
        check("minimized, still running: --status says minimizeOnUse true, not visible", st.get("minimizeOnUse") is True and st.get("visible") is False, st)
        s.client("--show")
        check("--show brings it back after Minimize on use", wait_for(lambda: s.dump().get("visible") is True, 4))
        win.terminate()
    finally:
        s.close()


# ------------------------------------------------------------------------------------------------
def test_units_trends_open_search():
    cg = "tm-unitscope=/system.slice/tm-unitscope.scope;tm-unitsvc=/system.slice/tm-unitsvc.service"
    s = Session(wm=False, extra_env={"NFUA_TASKMGR_TEST_CGROUP": cg})
    openbin, openlog = stand_in_xdg_open(s)
    s.env["PATH"] = openbin + os.pathsep + s.env["PATH"]
    scope_pid = svc_pid = 0
    fm = None
    try:
        s.start()
        scope_pid, _ = own_unit_dummy(s, "tm-unitscope", busy=True)
        svc_pid, svc_exe = own_unit_dummy(s, "tm-unitsvc", busy=False)
        # ---------------------------------------------------------------- Service Host names
        scope = wait_row(s, "g:svc:tm-unitscope.scope")
        svc = wait_row(s, "g:svc:tm-unitsvc.service")
        check("a system unit's .scope: \"Service Host: NAME\" with the whole name",
              scope is not None and scope["name"].split(" (")[0] == "Service Host: tm-unitscope", scope and scope["name"])
        check("a system unit's .service: \"Service Host: NAME\" as before",
              svc is not None and svc["name"] == "Service Host: tm-unitsvc", svc and svc["name"])

        # ---------------------------------------------------------------- Power usage trend
        busy = wait_for(lambda: (lambda r: r if r and r["power"] > 1 else None)((s.refresh(), row(s, "g:svc:tm-unitscope.scope"))[1]), 8)
        check("the busy unit has a power reading", busy is not None, busy)
        if busy:
            for _ in range(2):
                s.refresh()
            r = row(s, "g:svc:tm-unitscope.scope")
            # a trend that started at 0 would be ~power x seconds / 60 here (under 0.1 of it)
            check("power usage trend: seeded with the first real reading (not climbing from 0 over minutes)",
                  r and r["trend"] >= 0.5 * r["power"], r and (r["power"], r["trend"]))
        keys = s.dump().get("data", {}).get("trendKeys", [])
        check("trend kept for the unit's group while it runs", "svc:tm-unitscope.scope" in keys, len(keys))
        kill_unit_dummy(scope_pid, "tm-unitscope")
        gone = wait_for(lambda: (s.refresh(), row(s, "g:svc:tm-unitscope.scope") is None)[1], 8)
        check("the ended unit's row is gone", gone)
        s.refresh()
        keys = s.dump().get("data", {}).get("trendKeys", [])
        check("its trend is dropped too (no key of an ended group is kept)", "svc:tm-unitscope.scope" not in keys and "svc:tm-unitsvc.service" in keys, keys)

        # ---------------------------------------------------------------- Open file location
        # 1. nobody owns org.freedesktop.FileManager1 (the private bus's stand-in service refuses to start)
        rt = s.env.get("XDG_RUNTIME_DIR", "")
        svcfile = os.path.join(rt, "dbus-1", "services", "org.freedesktop.FileManager1.service")
        if rt and os.path.isdir(os.path.dirname(svcfile)) and not os.path.exists(svcfile):
            stub = os.path.join(rt, "refused-service")
            if os.path.exists(stub):
                with open(svcfile, "w") as f:
                    f.write(f"[D-BUS Service]\nName=org.freedesktop.FileManager1\nExec={stub} org.freedesktop.FileManager1\n")
                subprocess.run(["dbus-send", "--session", "--type=method_call", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
                                "org.freedesktop.DBus.ReloadConfig"], env=s.env, capture_output=True)
        owner = subprocess.run(["dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
                                "org.freedesktop.DBus.NameHasOwner", "string:org.freedesktop.FileManager1"], env=s.env, capture_output=True, text=True).stdout
        check("open file location: no file manager on the test's bus", "boolean false" in owner, owner)
        folder = os.path.dirname(svc_exe)
        n = len(lines(openlog))
        check("Open file location (no file manager): chosen", context(s, "g:svc:tm-unitsvc.service", "Open file location"))
        check("Open file location (no file manager): the folder opens through xdg-open",
              wait_for(lambda: lines(openlog)[n:] == [folder], 10), lines(openlog)[n:])
        acts = lines(os.path.join(rt, "activations.log")) if rt else []
        check("  (the bus only asked its refusing stand-in, nothing real was started)", all(a.startswith("org.") for a in acts), acts)
        # 2. a file manager that answers: it shows the file, xdg-open is not used
        fmlog = os.path.join(s.tmp, "fm.log")
        fm = s.spawn(["python3", FAKE_FM, fmlog, "answer"], stdout=subprocess.PIPE, env={"GIO_USE_VFS": "local"})
        check("stand-in file manager owns the name", fm.stdout.readline().strip() == b"ready")
        n = len(lines(openlog))
        check("Open file location (file manager answers): chosen", context(s, "g:svc:tm-unitsvc.service", "Open file location"))
        got = wait_for(lambda: lines(fmlog), 6)
        uri = "file://" + urllib.parse.quote(svc_exe)
        check("the file manager is asked to show the program's file", got and json.loads(got[-1]) == {"method": "ShowItems", "args": [uri], "mode": "answer"}, got)
        time.sleep(1.0)
        check("  and xdg-open is not used", lines(openlog)[n:] == [], lines(openlog)[n:])
        fm.terminate()
        fm.wait(4)
        # 3. a file manager that returns an error: the folder opens through xdg-open
        fm = s.spawn(["python3", FAKE_FM, fmlog, "fail"], stdout=subprocess.PIPE, env={"GIO_USE_VFS": "local"})
        check("stand-in failing file manager owns the name", fm.stdout.readline().strip() == b"ready")
        n, m = len(lines(openlog)), len(lines(fmlog))
        check("Open file location (file manager fails): chosen", context(s, "g:svc:tm-unitsvc.service", "Open file location"))
        check("Open file location (file manager fails): asked, then the folder through xdg-open",
              wait_for(lambda: len(lines(fmlog)) > m and lines(openlog)[n:] == [folder], 10), (lines(fmlog)[m:], lines(openlog)[n:]))
        fm.terminate()
        fm.wait(4)
        fm = None

        # ---------------------------------------------------------------- Search online
        def search(key):
            k = len(lines(openlog))
            ok = context(s, key, "Search online")
            got = wait_for(lambda: lines(openlog)[k:], 6) or []
            return ok, (got[0] if got else "")
        ok, url = search("g:svc:tm-unitsvc.service")
        u = urllib.parse.urlsplit(url)
        words = " ".join(v for vals in urllib.parse.parse_qs(u.query).values() for v in vals)
        check("Search online (default): an https address with the program's name as the words",
              ok and u.scheme == "https" and u.hostname and words.startswith("tm-unitsvc"), url)
        check("Search online (default): the template's {q} is replaced", "{q}" not in url, url)
        rc, out, _ = s.client("--set", "searchUrl", "https://search.example/find?words={q}&lang=en")
        check("--set searchUrl: an https address with {q}", rc == 0 and out == "https://search.example/find?words={q}&lang=en", (rc, out))
        ok, url = search("g:svc:tm-unitsvc.service")
        check("Search online (searchUrl set): that address, the words percent-encoded",
              ok and url.startswith("https://search.example/find?words=tm-unitsvc%20Service%20Host%3A%20tm-unitsvc&lang=en"), url)
        for bad in ("ftp://search.example/{q}", "https://search.example/", "https://search example/{q}", "search.example/?q={q}", "javascript:x({q})"):
            rc, out, err = s.client("--set", "searchUrl", bad)
            check(f"--set searchUrl {bad!r} is refused", rc != 0 and not out, (rc, out))
        check("refused addresses leave the saved one", s.client("--get", "searchUrl")[1] == "https://search.example/find?words={q}&lang=en")
        rc, out, _ = s.client("--set", "searchUrl", "")
        check("--set searchUrl \"\": back to the built-in default", rc == 0 and out == "")
        ok, url2 = search("g:svc:tm-unitsvc.service")
        check("Search online after the reset: the default address again", ok and urllib.parse.urlsplit(url2).hostname == u.hostname, (url2, u.hostname))
        # every UI text / doc of this app names no search engine (the default lives in one constant)
        rc, out, _ = s.client("--keys", "--json")
        d = json.loads(out or "{}").get("searchUrl", {})
        check("--keys --json: searchUrl is text, empty by default (= the built-in default)",
              d.get("kind") == "text" and d.get("default") == "" and d.get("empty") is True, d)
        host = (u.hostname or "").split(".")
        brand = host[-2] if len(host) >= 2 else ""
        texts = out + open(os.path.join(ROOT, "README.md")).read()
        check("the default engine's name is in no UI text and not in the README", brand and brand not in texts.lower(), brand)

        # ---------------------------------------------------------------- Processes quick actions (M-122 #4)
        s.tm("context", os.path.join(s.tmp, "proc-menu.png"), "", "g:svc:tm-unitsvc.service")
        mres = wait_for(lambda: (s.tm("contextresult", quiet=True) or {}).get("menu"), 5) or {}
        labels = [r.get("text") for r in mres.get("rows", []) if not r.get("sep")]
        check("Processes menu exposes Set priority, Open file location, Copy path/command",
              {"Set priority", "Open file location", "Copy path/command"} <= set(labels), labels)
        check("Processes Copy path/command: chosen", context(s, "g:svc:tm-unitsvc.service", "Copy path/command"))
        copied = (s.tm("clipboard") or {}).get("text", "")
        check("Processes Copy path/command: clipboard matches dummy's command line",
              copied.startswith(svc_exe) and "detach" in copied, copied)
        check("Processes Set priority -> Below normal: chosen",
              context(s, "g:svc:tm-unitsvc.service", "Set priority/Below normal"))
        def proc_nice(pid):
            return int(open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[16])
        check("Processes Set priority -> Below normal: kernel nice becomes 5",
              wait_for(lambda: proc_nice(svc_pid) == 5, 5), proc_nice(svc_pid))

        # Exited process renice error: cleanly says it ended (never blames administrator rights)
        exited = subprocess.Popen(["sleep", "30"], env=s.env)
        try:
            s.tm("filter", str(exited.pid))
            erow = wait_for(lambda: (s.refresh(), (lambda rs: rs[0] if rs else None)(find_rows(s.dump(), lambda r: r.get("pid") == exited.pid)))[1], 6)
            check("exited dummy appears in Processes tab", erow is not None, erow)
            if erow:
                s.client("--set", "updateSpeed", "3")
                s.tm("context", os.path.join(s.tmp, "exited-menu.png"), "Set priority/Below normal", erow["key"])
                exited.terminate()
                exited.wait(3)
                d = wait_for(lambda: next((x for x in s.dialogs() if x.get("title") == "Unable to change priority"), None), 5)
                check("exited process renice error says already ended (not administrator rights)",
                      d is not None and "already ended" in d.get("text", "") and "administrator rights" not in d.get("text", ""), d)
                if d:
                    s.tm("answer", d["name"], "close")
                    wait_for(lambda: not s.dialogs(), 3)
                s.client("--set", "updateSpeed", "1")
            s.tm("filter", "")
        finally:
            if exited.poll() is None:
                exited.terminate()
                exited.wait(3)
    finally:
        if fm and fm.poll() is None:
            fm.terminate()
        kill_unit_dummy(scope_pid, "tm-unitscope") if scope_pid else None
        kill_unit_dummy(svc_pid, "tm-unitsvc") if svc_pid else None
        s.close()


# ------------------------------------------------------------------------------------------------
NET = {   # name: (operstate, flags, carrier) of a stand-in adapter
    "eth-a": ("up", "0x1003", "1"),
    "eth-b": ("down", "0x1003", None),          # cable out
    "vpn0": ("unknown", "0x1091", "1"),         # a VPN tunnel: no link state of its own, switched on
    "tun-off": ("unknown", "0x1090", None),     # a tunnel that is switched off (no IFF_UP)
    "tun-nocarrier": ("unknown", "0x1091", "0"),
    "loopish": ("unknown", "0x9", "1"),         # loopback flag
}


def net_tree(root):
    os.makedirs(os.path.join(root, "proc", "net"))
    rows = ["Inter-|   Receive                                                |  Transmit",
            " face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed",
            "    lo: 1000 10 0 0 0 0 0 0 1000 10 0 0 0 0 0 0"]
    for name in NET:
        rows.append(f"{name:>8}: 123456 100 0 0 0 0 0 0 65432 90 0 0 0 0 0 0")
    with open(os.path.join(root, "proc", "net", "dev"), "w") as f:
        f.write("\n".join(rows) + "\n")
    for name, (state, flags, carrier) in dict(NET, lo=("unknown", "0x9", "1")).items():
        d = os.path.join(root, "sys", "class", "net", name)
        os.makedirs(d)
        for fname, val in (("operstate", state), ("flags", flags), ("carrier", carrier), ("address", "02:00:00:00:00:01"), ("speed", "1000" if name.startswith("eth") else None)):
            if val is not None:
                with open(os.path.join(d, fname), "w") as f:
                    f.write(val + "\n")


def real_net_rule():
    """This PC's adapters by the rule, read here independently (read only): (up ones, tunnels)."""
    up, tunnels = [], []
    for name in sorted(os.listdir("/sys/class/net")):
        if name == "lo":
            continue

        def rd(f):
            try:
                with open(f"/sys/class/net/{name}/{f}") as fh:
                    return fh.read().strip()
            except OSError:
                return ""
        st = rd("operstate")
        if st == "up":
            up.append(name)
        elif st == "unknown":
            fl = int(rd("flags") or "0", 16)
            if fl & 1 and not fl & 8 and rd("carrier") == "1":
                tunnels.append(name)
    return up, tunnels


def test_network_adapters():
    s = Session(wm=False, extra_env={"NFUA_TASKMGR_NO_GPU": "1"})
    root = os.path.join(s.tmp, "sysroot")
    net_tree(root)
    try:
        s.start("--show", "performance", env={"NFUA_SYSROOT": root, "NFUA_GPU_ROOT": os.path.join(s.tmp, "nogpu")})
        s.tab("performance")
        ids = wait_for(lambda: (lambda i: i if any(x.startswith("net:") for x in i) else None)(
            [d["id"] for d in s.dump().get("data", {}).get("devices", [])]), 8) or []
        nets = [i[4:] for i in ids if i.startswith("net:")]
        check("network: an adapter that is up is shown", "eth-a" in nets, nets)
        check("network: a VPN tunnel (operstate unknown, switched on, carrier) is shown", "vpn0" in nets, nets)
        check("network: down, switched-off, carrier-less tunnels, loopback and lo are not", not set(nets) & {"eth-b", "tun-off", "tun-nocarrier", "loopish", "lo"}, nets)
        check("network: in the kernel's order", nets == ["eth-a", "vpn0"], nets)
        s.tm("tabcmd", "select", "net:vpn0")
        wait_for(lambda: s.dump().get("data", {}).get("current") == "net:vpn0", 3)
        s.refresh()
        texts = " ".join(t for t in ((s.tm("texts") or {}).get("texts") or []) if isinstance(t, str))
        check("the VPN page shows its adapter name", "vpn0" in texts, texts[:300])
        s.client("--quit")
        s.app.wait(6)
        # smart /sys/class/net/<dev>/ classification + model lookup + numbering (M-47 #5)
        smart_root = os.path.join(s.tmp, "sysroot-smart")
        smart_devs = [
            ("eth0",   {"operstate": "up", "flags": "0x1003", "carrier": "1", "type": "1", "speed": "2500", "address": "aa:bb:cc:dd:ee:01",
                        "pci": ("0x10ec", "0x8125", "r8169")}),
            ("eth1",   {"operstate": "up", "flags": "0x1003", "carrier": "1", "type": "1", "speed": "1000", "address": "aa:bb:cc:dd:ee:02"}),
            ("wlan0",  {"operstate": "up", "flags": "0x1003", "carrier": "1", "type": "1", "wireless": True, "address": "aa:bb:cc:dd:ee:03",
                        "pci": ("0x8086", "0x2723", "iwlwifi")}),
            ("wg0",    {"operstate": "unknown", "flags": "0x1091", "carrier": "1", "type": "65534", "devtype": "wireguard"}),
            ("tun0",   {"operstate": "unknown", "flags": "0x1091", "carrier": "1", "type": "65534", "tun_flags": "0x1"}),
            ("tailscale0", {"operstate": "unknown", "flags": "0x1091", "carrier": "1", "type": "65534"}),
            ("bnep0",  {"operstate": "up", "flags": "0x1003", "carrier": "1", "type": "1", "devtype": "bluetooth"}),
            ("wwan0",  {"operstate": "up", "flags": "0x1003", "carrier": "1", "type": "1", "devtype": "wwan"}),
            ("enx001122334455", {"operstate": "up", "flags": "0x1003", "carrier": "1", "type": "1", "speed": "1000",
                                 "usb": ("0bda", "8153", "Realtek", "USB 10/100/1000 LAN", "r8152")}),
            ("br0",    {"operstate": "up", "flags": "0x1003", "carrier": "1", "type": "1", "bridge": True}),
        ]
        os.makedirs(os.path.join(smart_root, "proc", "net"))
        os.makedirs(os.path.join(smart_root, "usr", "share", "hwdata"))
        with open(os.path.join(smart_root, "usr", "share", "hwdata", "pci.ids"), "w") as f:
            f.write("10ec  Realtek Semiconductor Co., Ltd.\n\t8125  RTL8125 2.5GbE Controller\n"
                    "8086  Intel Corporation\n\t2723  Wi-Fi 6 AX200\n")
        rows = ["Inter-|   Receive |  Transmit", " face |bytes packets errs drop fifo frame compressed multicast|bytes packets errs drop fifo colls carrier compressed"]
        for dname, _ in smart_devs:
            rows.append(f"{dname:>16}: 1000 10 0 0 0 0 0 0 1000 10 0 0 0 0 0 0")
        for bad_dev in ("../escape", "bad/name", "..", ".", "bad name"):
            rows.append(f"{bad_dev}: 1000 10 0 0 0 0 0 0 1000 10 0 0 0 0 0 0")
        with open(os.path.join(smart_root, "proc", "net", "dev"), "w") as f:
            f.write("\n".join(rows) + "\n")
        for dname, spec in smart_devs:
            d = os.path.join(smart_root, "sys", "class", "net", dname)
            os.makedirs(d, exist_ok=True)
            for fn in ("operstate", "flags", "carrier", "type", "speed", "address", "tun_flags"):
                if fn in spec:
                    with open(os.path.join(d, fn), "w") as f:
                        f.write(spec[fn] + "\n")
            if "devtype" in spec:
                with open(os.path.join(d, "uevent"), "w") as f:
                    f.write(f"INTERFACE={dname}\nDEVTYPE={spec['devtype']}\n")
            if spec.get("wireless"):
                os.makedirs(os.path.join(d, "wireless"), exist_ok=True)
            if spec.get("bridge"):
                os.makedirs(os.path.join(d, "bridge"), exist_ok=True)
            if "pci" in spec:
                ven, devid, drv = spec["pci"]
                os.makedirs(os.path.join(d, "device"), exist_ok=True)
                with open(os.path.join(d, "device", "vendor"), "w") as f:
                    f.write(ven + "\n")
                with open(os.path.join(d, "device", "device"), "w") as f:
                    f.write(devid + "\n")
                with open(os.path.join(d, "device", "uevent"), "w") as f:
                    f.write(f"DRIVER={drv}\nSUBSYSTEM=pci\n")
            if "usb" in spec:
                vid, pid, mfg, prod, drv = spec["usb"]
                usbdev = os.path.join(smart_root, "sys", "devices", "usb1", dname)
                os.makedirs(os.path.join(usbdev, "netif"), exist_ok=True)
                for fn, val in (("idVendor", vid), ("idProduct", pid), ("manufacturer", mfg), ("product", prod)):
                    with open(os.path.join(usbdev, fn), "w") as f:
                        f.write(val + "\n")
                os.symlink(os.path.join(usbdev, "netif"), os.path.join(d, "device"))
                with open(os.path.join(d, "device", "uevent"), "w") as f:
                    f.write(f"DRIVER={drv}\nSUBSYSTEM=usb\n")
        s.start("--show", "performance", env={"NFUA_SYSROOT": smart_root, "NFUA_GPU_ROOT": os.path.join(s.tmp, "nogpu")})
        s.tab("performance")
        devs = wait_for(lambda: (lambda l: l if len([x for x in l if x["id"].startswith("net:")]) == len(smart_devs) else None)(
            s.dump().get("data", {}).get("devices", [])), 8) or []
        titles = {i["id"][4:]: i["title"] for i in devs if i["id"].startswith("net:")}
        want_titles = {
            "eth0": "Ethernet", "eth1": "Ethernet 2", "wlan0": "Wi-Fi",
            "wg0": "VPN", "tun0": "VPN 2", "tailscale0": "VPN 3",
            "bnep0": "Bluetooth", "wwan0": "Cellular",
            "enx001122334455": "USB Ethernet", "br0": "Virtual / Bridge",
        }
        check("smart net classification & numbering: all 7 categories", titles == want_titles, titles)
        for dname, want_conn, want_model in (
            ("eth0", "Ethernet", "Realtek RTL8125 2.5GbE Controller"),
            ("wlan0", "802.11", "Intel Wi-Fi 6 AX200"),
            ("wg0", "WireGuard", "WireGuard"),
            ("tun0", "TUN/TAP", "TUN/TAP"),
            ("enx001122334455", "USB Ethernet", "Realtek USB 10/100/1000 LAN"),
            ("br0", "Bridge", "Bridge"),
        ):
            s.tm("tabcmd", "select", "net:" + dname)
            wait_for(lambda: s.dump().get("data", {}).get("current") == "net:" + dname, 3)
            pg = s.dump().get("data", {}).get("page", {})
            st = pg.get("stats", {})
            check(f"net:{dname}: Connection type '{want_conn}' and model '{want_model}'",
                  st.get("Connection type:") == want_conn and want_model in pg.get("model", ""), (st, pg.get("model")))
        s.client("--quit")
        s.app.wait(6)
        # this PC (real /proc and /sys, read only): every adapter that is up as before, plus switched-on tunnels
        s.start("--show", "performance")
        s.tab("performance")
        up, tunnels = real_net_rule()
        want = set(up) | set(tunnels)
        ids = wait_for(lambda: (lambda i: i if {x[4:] for x in i if x.startswith("net:")} >= want else None)(
            [d["id"] for d in s.dump().get("data", {}).get("devices", [])]), 8) or [d["id"] for d in s.dump().get("data", {}).get("devices", [])]
        nets = {i[4:] for i in ids if i.startswith("net:")}
        check("this PC: the adapters that are up, plus the switched-on tunnels, nothing else",
              nets == want, (sorted(nets), up, tunnels))
        print(f"   this PC: {len(up)} adapter(s) up as before, {len(tunnels)} switched-on tunnel(s) now shown too")
    finally:
        s.close()


def main():
    which = sys.argv[1:] or ["minimize", "units", "network"]
    if "minimize" in which:
        test_minimize_on_use()
    if "units" in which:
        test_units_trends_open_search()
    if "network" in which:
        test_network_adapters()
    return summary("actions")


if __name__ == "__main__":
    sys.exit(main())
