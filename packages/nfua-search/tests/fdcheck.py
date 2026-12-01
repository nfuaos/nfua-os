"""Checks for an app's Open / Save / folder dialogs on nfua_common.qt.filedialog (the FileChooser portal =
the shell's own Explorer-look dialog; Qt's QFileDialog only as the fallback). A stand-in portal (the
library's tests/portal_standin.py) on the hidden session's PRIVATE bus records every call and answers
from a script (Cancel by default), so no real dialog opens and no real file is read or written.
Copied into each app's tests/ by the file-dialog sweep (2026-11-20); the test that uses it runs inside
nfua_hidden / nfua_hidden with --allow org.freedesktop.portal.Desktop.

    import fdcheck
    portal = fdcheck.Portal()                     # Cancel to every call; Portal([{"code": 0, "uris": [...]}])
                                                  # BEFORE QApplication: Qt asks the portal for its settings at
                                                  # start, and without the stand-in the bus would start the real one
    n = len(portal.calls())
    widget.browse()                               # the app's own method
    fdcheck.expect(check, portal.calls()[n:], "Browse", mode="open", title="Open", folder=d, filters="...")
    fdcheck.no_qfiledialog(check, ROOT)            # no direct QFileDialog use left in the app
    portal.stop()
"""
import json
import os
import re
import subprocess
import sys
import time

SERVICE = "org.freedesktop.portal.Desktop"


def library():
    return (os.environ.get("NFUA_COMMON") or os.environ.get("WIN10COMMON")
            or os.path.join(os.path.expanduser("~"), "Claude", "nfua-common"))


class Portal:
    def __init__(self, answers=(), delay=0.1):
        bus = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
        if not bus or "/run/user/" in bus or not os.environ.get("W"):
            sys.exit("fdcheck: refusing: not inside the hidden session's private bus")
        os.environ["NFUA_COMMON_FILEDIALOG"] = "portal"        # never Qt's own dialog (it would wait for a person)
        w = os.environ["W"]
        self.log = os.path.join(w, "fdcheck-portal.log")
        self.script = os.path.join(w, "fdcheck-portal.script")
        self._block()
        with open(self.script, "w") as f:
            f.write("".join(json.dumps(a) + "\n" for a in answers))
        open(self.log, "w").close()
        env = dict(os.environ, PORTAL_LOG=self.log, PORTAL_SCRIPT=self.script, PORTAL_DELAY=str(delay))
        standin = os.path.join(library(), "tests", "portal_standin.py")
        self.p = subprocess.Popen([sys.executable, standin], env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True)
        self.ready = self.p.stdout.readline().strip() == "READY"

    @staticmethod
    def _block():
        """--allow lets the private bus start the portal: a refusing activation file instead, so only the
        stand-in can ever own the name (never the real xdg-desktop-portal)."""
        d = os.path.join(os.environ["W"], "share", "dbus-1", "services")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, SERVICE + ".service"), "w") as f:
            f.write("[D-BUS Service]\nName=%s\nExec=/bin/false\n" % SERVICE)
        subprocess.run(["dbus-send", "--session", "--type=method_call", "--dest=org.freedesktop.DBus",
                        "/org/freedesktop/DBus", "org.freedesktop.DBus.ReloadConfig"], capture_output=True)
        time.sleep(0.2)

    def calls(self):
        with open(self.log) as f:
            return [json.loads(line) for line in f if line.strip()]

    def stop(self):
        self.p.kill()
        self.p.wait()


def portal_filters(filters):
    """The portal's filters for a Qt filter string / list, as the stand-in logs them."""
    from nfua_common.qt import filedialog
    return [[n, [[1 if "/" in p else 0, p] for p in pats]] for n, pats in filedialog.parse_filters(filters)]


def expect(check, new_calls, label, mode, title, folder=None, name=None, filters=None, multiple=False):
    """One call of MODE (open / save / folder) with these options, as the stand-in recorded it."""
    ok = len(new_calls) == 1
    check("%s: one call reaches the file chooser portal (%d)" % (label, len(new_calls)), ok, new_calls)
    if not ok:
        return
    c = new_calls[0]
    o = c["options"]
    want = ("SaveFile" if mode == "save" else "OpenFile", title, mode == "folder", bool(multiple))
    got = (c["method"], c["title"], bool(o.get("directory")), bool(o.get("multiple")))
    check("%s: %s %r%s" % (label, want[0], title, " (a folder)" if want[2] else " (several)" if multiple else ""),
          got == want, got)
    if folder is not None:
        check("%s: starts in %s" % (label, folder), o.get("current_folder") == os.path.abspath(os.path.expanduser(folder)),
              o.get("current_folder"))
    if mode == "save":
        check("%s: file name %r" % (label, name), o.get("current_name") == name, o.get("current_name"))
    if filters is not None:
        check("%s: filters %s" % (label, filters), o.get("filters") == (portal_filters(filters) or None), o.get("filters"))


def no_qfiledialog(check, root):
    """No module of the app (tests left out) opens QFileDialog itself any more."""
    hits = []
    for dp, ds, fs in os.walk(root):
        ds[:] = [d for d in ds if d not in (".git", "tests", "__pycache__")]
        for f in fs:
            if f.endswith(".py"):
                p = os.path.join(dp, f)
                for i, line in enumerate(open(p, errors="replace"), 1):
                    code = line.split("#", 1)[0]
                    if re.search(r"\bQFileDialog\s*[.(]", code):
                        hits.append("%s:%d" % (os.path.relpath(p, root), i))
    check("no direct QFileDialog call left (nfua_common.qt.filedialog instead)", not hits, hits)
