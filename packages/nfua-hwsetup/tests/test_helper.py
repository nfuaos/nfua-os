"""The Wi-Fi country helper io.github.nfuaos.HwSetup1 (nfua_hwsetup/helper.py) on a PRIVATE dbus-daemon in
the test's folder: GetInfo, SetRegdomain into a fake root (modprobe file + a stand-in iw that records the
call), the checks before the password (bad codes never reach polkit), a stand-in polkit saying no or
dismissed, a caller with CLAUDE* refused, "00" back to the world rules, the change log. Never the real
system bus, polkit, iw or /etc."""
import ast
import json
import os
import subprocess
import sys
import threading

from common import REPO, check, env_for, read, run, summary, workdir
import fakesys

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from nfua_common import dbus as ndbus  # noqa: E402
from nfua_hwsetup import helper  # noqa: E402

D = workdir("helper")

# ---------------------------------------------------------------- names and files
check((helper.BUS_NAME, helper.OBJ, helper.ACTION) ==
      (ndbus.bus_name("HwSetup"), ndbus.object_path("HwSetup"), ndbus.polkit_action("HwSetup", "regdomain")),
      "bus name, object path and polkit action follow nfua_common.dbus")
sysd = os.path.join(REPO, "system")
check(all(helper.BUS_NAME in (read(os.path.join(sysd, n)) or "") for n in
          ("io.github.nfuaos.HwSetup1.conf", "io.github.nfuaos.HwSetup1.service")), "the bus files name the bus")
check(('id="%s"' % helper.ACTION) in (read(os.path.join(sysd, "io.github.nfuaos.hwsetup.policy")) or ""),
      "the polkit file names the action")
mods = set()
for n in ast.walk(ast.parse(read(os.path.join(REPO, "nfua_hwsetup", "helper.py")))):
    if isinstance(n, ast.Import):
        mods |= {a.name.split(".")[0] for a in n.names}
    elif isinstance(n, ast.ImportFrom):
        mods.add((n.module or "").split(".")[0])
check(mods <= {"json", "os", "re", "shutil", "struct", "subprocess", "sys", "threading", "time", "gi", "nfua_common"},
      "the helper imports only the standard library, gi and nfua_common", mods)

# ---------------------------------------------------------------- a fake root + stand-in iw
R = os.path.join(D, "root")
fakesys.w(os.path.join(R, "usr/share/zoneinfo/iso3166.tab"), "UA\tUkraine\nDE\tGermany\nAQ\tAntarctica")
fakesys.w(os.path.join(R, "usr/share/zoneinfo/zone.tab"), "UA\t+5026+03031\tEurope/Kyiv")
fakesys.w(os.path.join(R, "etc/timezone"), "Europe/Kyiv")
fakesys.w(os.path.join(R, "etc/default/locale"), "LANG=en_US.UTF-8")
import struct  # noqa: E402
db = struct.pack(">II", 0x52474442, 20) + b"".join(c + struct.pack(">H", 99) for c in (b"00", b"DE", b"UA")) + b"\0" * 8
os.makedirs(os.path.join(R, "lib/firmware"))
with open(os.path.join(R, "lib/firmware/regulatory.db"), "wb") as fh:
    fh.write(db)
IWLOG = os.path.join(D, "iw-calls")
IW = os.path.join(D, "iw")
IWRC = os.path.join(D, "iw-rc")
fakesys.w(IW, "#!/bin/sh\necho \"$*\" >> '%s'\nrc=$(cat '%s' 2>/dev/null || echo 0)\n[ \"$rc\" = 0 ] || echo 'stand-in iw: "
          "refused' >&2\nexit $rc" % (IWLOG, IWRC))
os.chmod(IW, 0o755)


class Authority:
    def __init__(self):
        self.verdict = "yes"
        self.asked = []
        self.gate = None             # a threading.Event: the stand-in password dialog stays open until it is set

    def check(self, sender, action, interactive):
        self.asked.append(action)
        if self.gate is not None:
            self.gate.wait(30)
        return self.verdict, {"yes": "", "no": "not authorized", "dismissed": "the request was dismissed"}[self.verdict]


bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--nopidfile",
                        "--address=unix:path=" + os.path.join(D, "bus.sock"), "--print-address=1"],
                       stdout=subprocess.PIPE, text=True)
addr = bus.stdout.readline().strip()
check(D in addr, "a private bus in the test's folder", addr)


def connect():
    return Gio.DBusConnection.new_for_address_sync(addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                                                   Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)


auth = Authority()
sconn = connect()
ctx = helper.Ctx(R, iw=IW)
loop = GLib.MainLoop()
svc = helper.Service(sconn, ctx, auth, stop_pid=os.getpid())     # the walk stops at this test
owned = threading.Event()
Gio.bus_own_name_on_connection(sconn, helper.BUS_NAME, Gio.BusNameOwnerFlags.NONE, lambda *a: owned.set(), None)
th = threading.Thread(target=loop.run, daemon=True)
th.start()
owned.wait(5)
cconn = connect()


def call(method, args=None, conn=None):
    try:
        r = (conn or cconn).call_sync(helper.BUS_NAME, helper.OBJ, helper.IFACE, method, args, GLib.VariantType("(s)"),
                                      Gio.DBusCallFlags.NONE, 10000, None)
        return json.loads(r.unpack()[0]), None
    except GLib.Error as e:
        return None, Gio.DBusError.get_remote_error(e) or e.message


def iw_calls():
    return [x for x in (read(IWLOG) or "").splitlines() if x]


FILE = os.path.join(R, helper.MODPROBE.lstrip("/"))
try:
    info, err = call("GetInfo")
    check(info and info["configured"] is None and info["derived"]["country"] == "UA" and
          "Europe/Kyiv" in info["derived"]["source"] and info["countries"] == ["DE", "UA"] and info["iw"],
          "GetInfo: nothing set yet, UA derived from the time zone, the database's countries, iw found", (info, err))
    check(not auth.asked, "GetInfo asks no password")

    res, err = call("SetRegdomain", GLib.Variant("(s)", ("ua",)))
    check(res and res["applied"] == "UA" and res["applied_now"] and res["previous"] is None and res["file"] == helper.MODPROBE,
          "SetRegdomain ua: UA kept and applied now", (res, err))
    check("options cfg80211 ieee80211_regdom=UA\n" in (read(FILE) or ""), "the modprobe file says UA", read(FILE))
    check(oct(os.stat(FILE).st_mode & 0o777) == "0o644", "the file is 644")
    check(iw_calls() == ["reg set UA"], "iw reg set UA (stand-in)", iw_calls())
    check(auth.asked == [helper.ACTION], "polkit was asked for io.github.nfuaos.hwsetup.regdomain", auth.asked)
    info, _e = call("GetInfo")
    check(info["configured"] == "UA" and info["configured_in"] == helper.MODPROBE, "GetInfo reads UA back", info)

    for bad, why in (("XX", "not a country"), ("U1", "not a two-letter"), ("", "not a two-letter"), ("AQ", "not a country"),
                     ("UKR", "not a two-letter")):
        n = len(auth.asked)
        res, err = call("SetRegdomain", GLib.Variant("(s)", (bad,)))
        check(err == helper.ERR + "Invalid" and len(auth.asked) == n and "regdom=UA" in read(FILE),
              "invalid %r: refused before any password, nothing changed" % bad, err)

    auth.verdict = "no"
    res, err = call("SetRegdomain", GLib.Variant("(s)", ("DE",)))
    check(err == helper.ERR + "NotAuthorized" and "regdom=UA" in read(FILE), "polkit says no: nothing changed", err)
    auth.verdict = "dismissed"
    res, err = call("SetRegdomain", GLib.Variant("(s)", ("DE",)))
    check(err == helper.ERR + "Dismissed" and "regdom=UA" in read(FILE), "password dialog dismissed: nothing changed", err)
    auth.verdict = "yes"

    with open(IWRC, "w") as fh:
        fh.write("1")
    res, err = call("SetRegdomain", GLib.Variant("(s)", ("DE",)))
    check(res and res["applied"] == "DE" and not res["applied_now"] and "next start" in res["detail"] and
          "regdom=DE" in read(FILE) and res["previous"] == "UA", "iw refusing: kept for the next start, said", (res, err))
    os.unlink(IWRC)

    res, err = call("SetRegdomain", GLib.Variant("(s)", ("00",)))
    check(res and res["applied"] == "00" and not os.path.exists(FILE) and iw_calls()[-1] == "reg set 00",
          "00: the file removed, the world rules applied", (res, err))

    # a caller with CLAUDE* in its environment (a child of this test, so the walk reaches it before stop_pid)
    code = ("import sys\nfrom gi.repository import Gio, GLib\nc = Gio.DBusConnection.new_for_address_sync(sys.argv[1], "
            "Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)\n"
            "try:\n    c.call_sync(%r, %r, %r, 'SetRegdomain', GLib.Variant('(s)', ('UA',)), None, 0, 10000, None)\n"
            "    print('ok')\nexcept GLib.Error as e:\n    print(Gio.DBusError.get_remote_error(e))\n"
            % (helper.BUS_NAME, helper.OBJ, helper.IFACE))
    n = len(auth.asked)
    for k, v in (("CLAUDE_STANDIN", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
        p = subprocess.run([sys.executable, "-c", code, addr], capture_output=True, text=True, timeout=30,
                           env=dict(os.environ, **{k: v}))
        check(p.stdout.strip() == helper.ERR + "AutomationSession" and len(auth.asked) == n and not os.path.exists(FILE),
              "a caller with %s in its environment: refused before polkit" % k, p.stdout + p.stderr)
    p = subprocess.run([sys.executable, "-c", code, addr], capture_output=True, text=True, timeout=30,
                       env={k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))})
    check(p.stdout.strip() == "ok" and "regdom=UA" in (read(FILE) or ""), "the same call without agent markers: done",
          p.stdout + p.stderr)

    lg = read(os.path.join(R, "var/lib/nfua-hwsetup", helper.LOG_FILE)) or ""
    check("SetRegdomain" in lg and "refused (automation session" in lg and "invalid" in lg and "set UA" in lg,
          "every request is in the change log", lg[-600:])
    res, err = call("Nope")
    check(err is not None, "an unknown method fails cleanly", err)

    # at most MAX_REQUESTS requests at once: while that many wait for their password dialog, the next one is
    # answered Busy at once (no thread per request without a bound); afterwards the slots are free again
    auth.gate = threading.Event()
    answers = []
    all_done = threading.Event()

    def got(conn, res, _data):
        try:
            conn.call_finish(res)
            answers.append("ok")
        except GLib.Error as e:
            answers.append(Gio.DBusError.get_remote_error(e) or e.message)
        if len(answers) == helper.MAX_REQUESTS:
            all_done.set()
    n = len(auth.asked)
    for _i in range(helper.MAX_REQUESTS):
        cconn.call(helper.BUS_NAME, helper.OBJ, helper.IFACE, "SetRegdomain", GLib.Variant("(s)", ("DE",)),
                   GLib.VariantType("(s)"), Gio.DBusCallFlags.NONE, 20000, None, got, None)
    import time as _t
    t0 = _t.monotonic()
    while len(auth.asked) < n + helper.MAX_REQUESTS and _t.monotonic() - t0 < 10:
        _t.sleep(0.05)
    t0 = _t.monotonic()
    try:
        cconn.call_sync(helper.BUS_NAME, helper.OBJ, helper.IFACE, "GetInfo", None, GLib.VariantType("(s)"),
                        Gio.DBusCallFlags.NONE, 3000, None)
        extra = "ok"
    except GLib.Error as e:
        extra = Gio.DBusError.get_remote_error(e) or e.message
    took = _t.monotonic() - t0
    check(len(auth.asked) == n + helper.MAX_REQUESTS and extra == helper.ERR + "Busy" and took < 2,
          "%d requests waiting for a password: one more is answered Busy at once" % helper.MAX_REQUESTS,
          (extra, took, len(auth.asked) - n))
    auth.gate.set()
    all_done.wait(15)
    auth.gate = None
    check(answers == ["ok"] * helper.MAX_REQUESTS and svc.busy == 0, "... the waiting ones finish", (answers, svc.busy))
    info, err = call("GetInfo")
    check(info and info["version"] == helper.VERSION, "... and the slots are free again", err)
finally:
    loop.quit()
    bus.terminate()
    bus.wait(5)

# ---------------------------------------------------------------- the rules without a bus
check(helper.territory("uk_UA.\ninstall cfg80211 /bin/false") is None and helper.territory("uk_UA.UTF-8 x") is None
      and helper.territory("uk_UA.UTF-8@euro\n") == "UA" and helper.territory("de_DE\rx") is None,
      "territory(): the whole name is checked (nothing after it, no line break inside)")
r3 = os.path.join(D, "inject")
fakesys.w(os.path.join(r3, "etc/default/locale"), "LANG=C")
d3 = helper.derive(r3, locale="uk_UA.\ninstall cfg80211 /bin/false")
check(d3["country"] is None, "derive(): a locale with a line break inside gives no country", d3)
txt = helper.modprobe_text("UA", "locale LANG=uk_UA.\ninstall cfg80211 /bin/false\r\nblacklist cfg80211")
lines = [l for l in txt.splitlines() if l and not l.startswith("#")]
check(lines == ["options cfg80211 ieee80211_regdom=UA"] and "\r" not in txt,
      "modprobe_text(): line breaks in the source never start a modprobe line", txt)
try:
    helper.modprobe_text("U\nA", "x")
    bad_code = False
except ValueError:
    bad_code = True
check(bad_code, "modprobe_text(): a code that is not two letters is refused")

P = os.path.join(D, "proc")
def fake_proc(pid, ppid, env=b"HOME=/x\0"):
    fakesys.w(os.path.join(P, str(pid), "stat"), "%d (stand in) S %d 0 0" % (pid, ppid))
    with open(os.path.join(P, str(pid), "environ"), "wb") as fh:
        fh.write(env)
for i in range(1000, 1000 + helper.MAX_DEPTH + 5):        # a chain deeper than the walk's limit
    fake_proc(i, i + 1)
fake_proc(1000 + helper.MAX_DEPTH + 5, 1)
check(helper.agent_in_tree(1000, proc=P) == -1, "agent_in_tree(): deeper than %d parents: -1 (fail closed)"
      % helper.MAX_DEPTH, helper.agent_in_tree(1000, proc=P))
fake_proc(3000, 3001)
fake_proc(3001, 3000)
check(helper.agent_in_tree(3000, proc=P) == -1, "agent_in_tree(): a parent loop: -1")
fake_proc(4000, 4001)
fake_proc(4001, 1, b"CLAUDE_STANDIN=1\0")
fake_proc(4010, 4011)
fake_proc(4011, 1, b"ANTIGRAVITY_AGENT=1\0")
fake_proc(4020, 4021)
fake_proc(4021, 1, b"AGY_ACCOUNT=x\0")
fake_proc(5000, 5001)
fake_proc(5001, 1)
check(helper.agent_in_tree(4000, proc=P) == 4001 and helper.agent_in_tree(4010, proc=P) == 4011
      and helper.agent_in_tree(4020, proc=P) == 4021 and helper.agent_in_tree(5000, proc=P) is None,
      "agent_in_tree(): a short tree: CLAUDE*/ANTIGRAVITY_*/AGY_* parent found / none")
fake_proc(6000, 0)
fake_proc(6001, -2)
check(helper.agent_in_tree(0, proc=P) == -1 and helper.agent_in_tree(-5, proc=P) == -1
      and helper.agent_in_tree(True, proc=P) == -1 and helper.agent_in_tree(6000, proc=P) == -1
      and helper.agent_in_tree(6001, proc=P) == -1,
      "agent_in_tree(): pid<=0, bool, and ppid<=0 fail closed (-1)")
check(helper.check("de", {"DE"}) == "DE" and helper.check("00", set()) == "00", "check(): upper case; 00 always valid")
check(helper.main(["--anything"]) == 2, "the helper takes no arguments")
r2 = os.path.join(D, "other")
fakesys.w(os.path.join(r2, "etc/modprobe.d/zz-own.conf"), "options cfg80211 ieee80211_regdom=de")
check(helper.configured(r2) == ("DE", "/etc/modprobe.d/zz-own.conf"), "configured(): another file's option is found")

# ---- dev --system bundle under /usr/bin/python3 -I -B (no PYTHONPATH / NFUA_COMMON)
from nfua_hwsetup import plan as hwplan  # noqa: E402
fr = os.path.join(D, "dev-bundle-root")
dev_env = env_for(os.path.join(D, "dev-bundle"), sysroot=fakesys.build(os.path.join(D, "dev-bundle-sys"), "one-nic-laptop"),
                  fake=fr)
rc_ins, out_ins = run(["--system"], dev_env)
check(rc_ins == 0, "dev --system installs helper + bundle into fake root", out_ins)
libexec = os.path.join(fr, hwplan.HELPER_DIR.lstrip("/"))
for rel in ("nfua_common/__init__.py", "nfua_common/automation.py", "nfua_common/data/automation.txt"):
    bp = os.path.join(libexec, rel)
    check(os.path.isfile(bp) and (os.stat(bp).st_mode & 0o777) == 0o644,
          "dev --system bundles %s (0644)" % rel)
iproc = os.path.join(D, "isolated-proc")
for name, marked in (("clean", False), ("marked", True)):
    for pid, parent, has_mark in ((2001, 2000, False), (2000, 1, marked)):
        pd = os.path.join(iproc, name, str(pid))
        os.makedirs(pd, exist_ok=True)
        with open(os.path.join(pd, "environ"), "wb") as fh:
            fh.write(b"HOME=/x\0" + (b"CLAUDE_TEST=1\0" if has_mark else b""))
        with open(os.path.join(pd, "stat"), "wb") as fh:
            fh.write(b"%d (sh) S %d 0 0" % (pid, parent))
probe = (
    "import importlib.machinery, importlib.util, json, os, sys\n"
    "loader = importlib.machinery.SourceFileLoader('hw_helper', os.path.join(sys.argv[1], 'nfua-hwsetup-helper'))\n"
    "spec = importlib.util.spec_from_loader('hw_helper', loader)\n"
    "mod = importlib.util.module_from_spec(spec)\n"
    "loader.exec_module(mod)\n"
    "print(json.dumps({'clean': mod.agent_in_tree(2001, proc=sys.argv[2]), "
    "'marked': mod.agent_in_tree(2001, proc=sys.argv[3])}))\n"
)
iso_env = {"PATH": "/usr/bin:/bin"}
p_iso = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", probe, libexec,
                        os.path.join(iproc, "clean"), os.path.join(iproc, "marked")],
                       cwd="/", env=iso_env, capture_output=True, text=True, timeout=30)
d_iso = json.loads(p_iso.stdout) if p_iso.returncode == 0 else {}
check(p_iso.returncode == 0 and d_iso.get("clean") is None and d_iso.get("marked") == 2000,
      "python3 -I -B with bundled nfua_common: clean chain returns None, marked ancestor caught",
      (p_iso.returncode, p_iso.stdout, p_iso.stderr))
os.unlink(os.path.join(libexec, "nfua_common/data/automation.txt"))
p_miss = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", probe, libexec,
                         os.path.join(iproc, "clean"), os.path.join(iproc, "marked")],
                        cwd="/", env=iso_env, capture_output=True, text=True, timeout=30)
d_miss = json.loads(p_miss.stdout) if p_miss.returncode == 0 else {}
check(p_miss.returncode == 0 and d_miss.get("clean") == -1 and d_miss.get("marked") == -1,
      "python3 -I -B with missing automation.txt fails closed (-1)", (p_miss.returncode, p_miss.stdout, p_miss.stderr))
raise SystemExit(summary())
