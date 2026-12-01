"""Focus assist holds (HoldFocusAssist / ReleaseFocusAssist on io.github.nfuaos.ActionCenter1 and the old net.local.ActionCenter, for Game
Mode) against a real daemon on the harness's private bus: hold -> toasts held back; release ->
the summary toast as today; two holders; a holder killed -> its hold is gone; only the holder can
release; the user's own setting is never changed.  Run inside w10_hidden (see all.sh)."""
import json
import os
import signal
import subprocess
import sys
import time

import common  # noqa: F401
from common import check, done, TMP, ROOT

if os.environ.get("DBUS_SESSION_BUS_ADDRESS", "") in ("", f"unix:path=/run/user/{os.getuid()}/bus"):
    print("run me on a private bus (never on the real session bus)")
    sys.exit(2)

sys.path.insert(0, ROOT)
import run as runmod  # noqa: E402

ENV = dict(os.environ, XDG_CURRENT_DESKTOP="XFCE", QT_QPA_PLATFORM="offscreen")
ENV.pop("NFUA_AC_NO_DBUS", None)
CFG = os.environ["NFUA_AC_CONFIG"]
err = open(os.path.join(TMP, "daemon-stderr.log"), "a")
p = subprocess.Popen([sys.executable, "-X", "faulthandler", os.path.join(ROOT, "run.py"), "--daemon"],
                     env=ENV, stderr=err)

# a holder: its own bus connection, kept open; commands on stdin, answers on stdout
HOLDER = r"""
import os, sys
DEST = os.environ.get("AC_DEST", "io.github.nfuaos.ActionCenter1")
OPATH = os.environ.get("AC_PATH", "/io/github/nfuaos/ActionCenter1")
import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib
c = Gio.DBusConnection.new_for_address_sync(
    Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None),
    Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
def call(m, args, sig):
    try:
        r = c.call_sync(DEST, OPATH, DEST, m, args,
                        GLib.VariantType(sig) if sig else None, Gio.DBusCallFlags.NONE, 3000, None)
        return r.unpack()
    except GLib.Error as e:
        return "ERR " + e.message
print("ready", flush=True)
for line in sys.stdin:
    cmd, _, arg = line.strip().partition(" ")
    if cmd == "hold":
        print(call("HoldFocusAssist", GLib.Variant("(s)", (arg,)), "(u)")[0], flush=True)
    elif cmd == "release":
        print(call("ReleaseFocusAssist", GLib.Variant("(u)", (int(arg),)), None), flush=True)
"""


class Holder:
    def __init__(self):
        self.p = subprocess.Popen([sys.executable, "-c", HOLDER], env=ENV, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)
        self.p.stdout.readline()

    def ask(self, line):
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()
        return self.p.stdout.readline().strip()

    def hold(self, who):
        return int(self.ask("hold " + who))

    def release(self, c):
        return self.ask(f"release {c}")

    def close(self):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        self.p.wait(5)


def stats():
    r = runmod.ask("STATS", timeout=3)
    try:
        return json.loads(r) if r else {}
    except ValueError:
        return {}


def wait_for(fn, t=6.0):
    end = time.time() + t
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.03)
    return fn()


def notify(summary):
    subprocess.run(["notify-send", "-a", "Tester", summary, "body"], env=ENV, timeout=5)


def prop_holds():
    r = subprocess.run(["gdbus", "call", "--session", "--dest", "net.local.ActionCenter", "--object-path",
                        "/ActionCenter", "--method", "org.freedesktop.DBus.Properties.Get",
                        "net.local.ActionCenter", "FocusAssistHolds"], env=ENV, capture_output=True, text=True, timeout=5)
    return r.stdout.strip()


def own():
    try:
        return json.load(open(CFG)).get("dnd")
    except (OSError, ValueError):
        return None


st = wait_for(lambda: stats().get("dbus") and stats())
check(st and st.get("dbus") and st.get("registered"), "daemon on the private bus")
own0 = own()
check(not st.get("dnd") and st.get("focus_holds") == [], "no holds at start", st and st.get("focus_holds"))

# ---------------------------------------------------------------- one hold
a = Holder()
ca = a.hold("Game Mode")
st = wait_for(lambda: stats().get("dnd") and stats())
check(ca > 0 and st and st["dnd"] and st["focus_holds"] == ["Game Mode"] and st["dnd_own"] is False,
      "hold: focus assist on, own setting off", (ca, st and st.get("focus_holds")))
check("Game Mode" in prop_holds(), "FocusAssistHolds property", prop_holds())
n0 = stats()["entries"]
notify("while gaming 1")
notify("while gaming 2")
st = wait_for(lambda: stats().get("entries") == n0 + 2 and stats())
check(st and st["toasts"] == [] and st["focus_missed"] == 2, "held: in the history, no toast",
      st and (st["toasts"], st["focus_missed"]))
check(st and st["tiles"].get("dnd", {}).get("on") in (True, None), "tile state not off", st and st.get("tiles", {}).get("dnd"))

# only the holder releases
b = Holder()
check(b.release(ca) in ("()", "None", "") and stats()["focus_holds"] == ["Game Mode"], "another caller cannot release it")

# ---------------------------------------------------------------- release: summary toast as today
a.release(ca)
st = wait_for(lambda: not stats().get("dnd") and stats())
check(st and not st["dnd"] and st["focus_holds"] == [] and st["focus_missed"] == 0, "release: off")
check(st and -2 in st["toasts"], "release: summary toast", st and st["toasts"])
notify("after")
st = wait_for(lambda: len(stats().get("toasts") or []) >= 2 and stats())
check(st and len(st["toasts"]) >= 2, "toasts show again", st and st["toasts"])

# ---------------------------------------------------------------- two holders
ca = a.hold("Game Mode")
cb = b.hold("Presentation")
st = wait_for(lambda: len(stats().get("focus_holds") or []) == 2 and stats())
check(st and sorted(st["focus_holds"]) == ["Game Mode", "Presentation"], "two holds", st and st["focus_holds"])
a.release(ca)
st = wait_for(lambda: stats().get("focus_holds") == ["Presentation"] and stats())
check(st and st["dnd"], "one of two released: still on")

# ---------------------------------------------------------------- holder killed
b.p.send_signal(signal.SIGKILL)
b.p.wait(5)
st = wait_for(lambda: not stats().get("dnd") and stats())
check(st and st["focus_holds"] == [] and not st["dnd"], "killed holder: hold gone", st and st.get("focus_holds"))

# a holder that quits normally (connection closed) loses its holds too
c = Holder()
c.hold("Game Mode")
wait_for(lambda: stats().get("dnd"))
c.close()
check(wait_for(lambda: stats().get("focus_holds") == []), "holder quit: hold gone")

# ---------------------------------------------------------------- the user's own setting is independent
r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--set", "focus_assist", "on"],
                   env=ENV, capture_output=True, text=True, timeout=10)
check(r.returncode == 0 and wait_for(lambda: stats().get("dnd_own")), "user turns own focus assist on", r.stderr)
ca = a.hold("Game Mode")
a.release(ca)
st = wait_for(lambda: stats().get("focus_holds") == [] and stats())
check(st and st["dnd"] and st["dnd_own"] and own() is True, "hold + release leave the user's own setting on")
r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--set", "focus_assist", "off"],
                   env=ENV, capture_output=True, text=True, timeout=10)
ca = a.hold("Game Mode")
wait_for(lambda: stats().get("dnd"))
check(own() is False, "a hold never writes the setting", own())
check(json.loads(subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--get", "focus_assist"], env=ENV,
                                capture_output=True, text=True, timeout=10).stdout)["on"] is False,
      "--get focus_assist reports the user's own setting while held")
a.close()
check(wait_for(lambda: not stats().get("dnd")), "last holder gone: off")

# ---------------------------------------------------------------- the tile (unit, fake daemon)
os.environ.pop("NFUA_AC_STUB", None)
import tiles  # noqa: E402


class Ctx:
    def __init__(self, own, holds):
        self.settings, self.holds, self.calls = {"dnd": own, "dnd_until": 0}, holds, []

    def dnd_active(self):
        return bool(self.settings["dnd"] or self.holds)

    def focus_holds(self):
        return self.holds

    def set_dnd(self, on, until=0):
        self.calls.append(on)
        self.settings["dnd"] = on


x = Ctx(False, ["Game Mode"])
t = tiles.Dnd(x)
st = t.read()
check(st["on"] and st.get("sub") == "On (Game Mode)", "tile: On (Game Mode)", st)
t.activate(True)
check(x.calls == [True], "tile click while held toggles the user's own setting (off -> on)", x.calls)
check("sub" not in t.read(), "own on: no Game Mode line")
check("sub" not in tiles.Dnd(Ctx(False, [])).read() and tiles.Dnd(Ctx(False, [])).read()["on"] is False, "no hold: off")

runmod.ask("QUIT", timeout=3)
try:
    p.wait(5)
except subprocess.TimeoutExpired:
    p.kill()
check(p.returncode == 0, "daemon quits cleanly", repr(p.returncode))
err.close()
e = open(os.path.join(TMP, "daemon-stderr.log")).read()
check("Traceback" not in e and "Fatal Python" not in e, "no tracebacks in daemon stderr", e[-800:])
sys.exit(done("holds"))
