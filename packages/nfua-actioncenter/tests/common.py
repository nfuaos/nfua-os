"""Test setup: everything private and offscreen.  Import first in every test.

The Claude shell exports QT_QPA_PLATFORM=xcb and DISPLAY=:0, so the platform is set
unconditionally and DISPLAY dropped (else "offscreen" tests open on the real desktop)."""

import os
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("DISPLAY", None)
os.environ.setdefault("QT_SCALE_FACTOR", "2")
os.environ.pop("CLAUDECODE", None)
os.environ["XDG_CURRENT_DESKTOP"] = "XFCE"

TMP = tempfile.mkdtemp(prefix="w10ac-test-", dir=os.environ.get("NFUA_AC_TEST_TMP") or os.path.expanduser("~/.cache"))
os.environ["NFUA_AC_STUB"] = os.path.join(TMP, "stub")
os.environ["NFUA_AC_DATA"] = os.path.join(TMP, "data")
os.environ["NFUA_AC_CONFIG"] = os.path.join(TMP, "config.json")
os.environ["NFUA_AC_LOG"] = os.path.join(TMP, "ac.log")
os.environ["NFUA_AC_SERVER"] = os.path.join(TMP, "ac.sock")
os.environ["NFUA_AC_NO_TRAY"] = "1"
os.environ["NFUA_AC_NO_DBUS"] = "1"
os.environ["XDG_CONFIG_HOME"] = os.path.join(TMP, "cfg")     # config and switch file stay private
os.environ["XDG_DATA_HOME"] = os.path.join(TMP, "share")
os.makedirs(os.environ["XDG_CONFIG_HOME"], exist_ok=True)
os.makedirs(os.path.join(os.environ["XDG_DATA_HOME"], "applications"), exist_ok=True)
os.makedirs(os.environ["NFUA_AC_STUB"], exist_ok=True)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

FAILS = []
PASSES = [0]


def check(cond, name, detail=""):
    if cond:
        PASSES[0] += 1
    else:
        FAILS.append(name)
        print(f"FAIL {name} {detail}", flush=True)


def done(label):
    import shutil
    print(f"{label}: {PASSES[0]} passed, {len(FAILS)} failed", flush=True)
    if not FAILS:
        if "PyQt6.QtCore" in sys.modules:
            from PyQt6.QtCore import QCoreApplication
            if QCoreApplication.instance() is not None:
                from nfua_common.qt import leave
                leave.at_exit(shutil.rmtree, TMP, True)
                return 0
        shutil.rmtree(TMP, ignore_errors=True)
    else:
        print("kept", TMP)
    return 1 if FAILS else 0


def notif(nid, app="Telegram", summary="Alice", body="Hello", actions=(), hints=None, owner=":1.7", replaces=0):
    h = {"desktop-entry": "org.telegram.desktop"} if app == "Telegram" else {}
    h.update(hints or {})
    return {"nid": nid, "app": app, "replaces": replaces, "icon": "", "summary": summary, "body": body,
            "actions": list(actions), "hints": h, "timeout": -1, "owner": owner}
