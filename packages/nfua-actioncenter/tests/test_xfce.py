"""Desktop-dependent paths on Xfce: turn an app off and on (with a desktop entry), focus
assist on/off, the compositor and settings tiles against a fake xfconf-query, clean quit.
python3 tests/test_xfce.py"""
import common
from common import check, notif
from nfua_common import testing
import os
import stat
import sys
import time

os.environ["XDG_CURRENT_DESKTOP"] = "XFCE"      # before tiles/actioncenter are imported
BIN = os.path.join(common.TMP, "fakebin")
LOG = os.path.join(common.TMP, "calls.log")
os.makedirs(BIN, exist_ok=True)
XFCONF = os.path.join(common.TMP, "xfconf-state")
p = os.path.join(BIN, "xfconf-query")
open(p, "w").write(f"""#!/bin/sh
echo "xfconf-query $*" >> "{LOG}.xfconf"
for a; do last=$a; done
case " $* " in *" -s "*) echo "$last" > "{XFCONF}";; *) cat "{XFCONF}" 2>/dev/null || echo false;; esac
""")
os.chmod(p, 0o755)
os.environ["PATH"] = BIN + os.pathsep + os.environ["PATH"]

from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv[:1])
import tiles
import actioncenter


class FakeServer:              # what notifserver.Server looks like to the daemon
    owner = ":1.7"          # common.notif() sends from :1.7
    is_registered = True
    rejected = 0

    def __init__(self):
        self.calls = []

    def close_notification(self, nid):
        self.calls.append(("close", nid))

    def invoke_action(self, nid, key="default"):
        self.calls.append(("invoke", nid, key))

    def inhibit(self, reason="x"):
        return 0

    def uninhibit(self, c):
        pass

    def inhibited(self):
        return False

    def unregister(self):
        pass


d = actioncenter.Daemon(app)
d.watcher = FakeServer()
apps = os.path.join(os.environ["XDG_DATA_HOME"], "applications")
open(os.path.join(apps, "org.test.chatty.desktop"), "w").write("[Desktop Entry]\nName=Chatty\nExec=true\nType=Application\n")
d.on_notify(notif(1, app="Chatty", summary="hi", hints={"desktop-entry": "org.test.chatty"}))
d.mute_source("org.test.chatty", "Chatty")
check("org.test.chatty" in dict(d.muted_list()), "turn off works (own list)")
d.on_notify(notif(2, app="Chatty", summary="again", hints={"desktop-entry": "org.test.chatty"}))
check(not any(e["summary"] == "again" for e in d.store.entries) and ("close", 2) in d.watcher.calls,
      "muted app: kept out, popup closed")
d.unmute_source("org.test.chatty")
check("org.test.chatty" not in dict(d.muted_list()), "turn on again")
d.set_dnd(True)
check(d.dnd_active(), "focus assist on")
d.set_dnd(False)
check(not d.dnd_active(), "focus assist off")
# tiles that branch on the desktop, real code paths (not the test stubs)
tiles.STUB = ""
comp = next(t for t in d.panel.all_tiles.values() if t.id == "compositor")
st = comp.read()
check(st["on"] is False and st["available"], "compositor tile reads xfwm4's switch", st)
st = comp.activate(False)
check(st["on"] is True and "-s true" in open(LOG + ".xfconf").read(), "compositor tile sets xfwm4's switch", st)
check(comp.settings == ["xfwm4-tweaks-settings"], "compositor settings = xfwm4 tweaks")
check(next(t for t in d.panel.all_tiles.values() if t.id == "dnd").settings[1:] == ["--page", "notifications"], "focus assist → Notifications settings page")
check(next(t for t in d.panel.all_tiles.values() if t.id == "settings").args[0].endswith("/nfua-settings"),
      "All settings = nfua-settings")
tiles.STUB = os.environ["NFUA_AC_STUB"]
d.quit()
check(not d.panel.isVisible(), "quit closes the panel")
testing.qt_exit(common.done("xfce"))
