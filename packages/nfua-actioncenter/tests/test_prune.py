"""Leftover app entries in notifyrc (notifyprune.py): Seen-only entries of apps that are gone are
dropped, entries with a real choice are kept and marked Installed=false, the mark goes when the app
comes back, other sections stay byte for byte, one backup before the first change, prune at start
and on a new app only.  Stand-in XDG data dir and PATH; the real notifyrc is never read.

    python3 tests/test_prune.py"""
import common
from common import check
from nfua_common import testing
import os
import sys

XDG = os.path.join(common.TMP, "xdg")
APPS = os.path.join(XDG, "applications")
BIN = os.path.join(common.TMP, "bin")
os.makedirs(os.path.join(APPS, "kde4"))
os.makedirs(BIN)
for name in ("google-chrome.desktop", "com.anthropic.Claude.desktop", "kde4/okular.desktop"):
    open(os.path.join(APPS, name), "w").write("[Desktop Entry]\nName=x\n")
open(os.path.join(BIN, "antigravity"), "w").write("#!/bin/sh\n")
os.chmod(os.path.join(BIN, "antigravity"), 0o755)
open(os.path.join(BIN, "notexec"), "w").write("x")          # not executable: does not count
os.environ["XDG_DATA_HOME"] = XDG
os.environ["XDG_DATA_DIRS"] = os.path.join(common.TMP, "nothing")
os.environ["PATH"] = BIN + ":/usr/bin:/bin"
RC = os.path.join(common.TMP, "notifyrc")
os.environ["NFUA_AC_NOTIFYRC"] = RC

import notifyprune as N  # noqa: E402

SAMPLE = """[Applications][antigravity]
Seen=true

[Applications][com.anthropic.Claude]
Seen=true

[Applications][google-chrome]
Seen=true

[Applications][org.kde.konsole]
Seen=true

[Applications][org.kde.dolphin]
Seen=true
ShowPopups=false
ShowInHistory=false

[Applications][kde4-okular]
Seen=true

[Applications][notexec]
Seen=true

[Applications][/opt/gone/app.exe]
Seen=true

[Services][org.kde.konsole]
Seen=true

[DoNotDisturb]
Until=2026,11,13,10,40,4

[Notifications]
CriticalInDndMode=false
PopupTimeout=1000
"""

ex = N.make_exists()
check(ex("antigravity") and ex("google-chrome") and ex("com.anthropic.Claude") and ex("kde4-okular"),
      "present: executable on PATH, .desktop, .desktop in a subfolder")
check(not ex("org.kde.konsole") and not ex("notexec") and not ex("/opt/gone/app.exe") and not ex(""),
      "gone: no .desktop, not executable, missing path, empty")
check(ex("org.example.Google-Chrome") is True, "last dotted part, any case")
check(ex(BIN + "/antigravity"), "a path that exists")

new, rep = N.prune_text(SAMPLE, ex)
check(sorted(rep["dropped"]) == ["/opt/gone/app.exe", "notexec", "org.kde.konsole"], "Seen-only, gone: dropped", rep)
check(rep["marked"] == ["org.kde.dolphin"] and rep["kept_gone"] == ["org.kde.dolphin"], "a real choice, gone: kept, marked")
check("[Applications][org.kde.dolphin]\nSeen=true\nShowPopups=false\nShowInHistory=false\nInstalled=false\n" in new,
      "the mark is one line at the end of its section", new)
check("[Services][org.kde.konsole]\nSeen=true\n" in new and new.endswith(
      "[DoNotDisturb]\nUntil=2026,11,13,10,40,4\n\n[Notifications]\nCriticalInDndMode=false\nPopupTimeout=1000\n"),
      "other sections kept byte for byte")
check("\n\n\n" not in new and not new.startswith("\n"), "no double blank lines left")
for k in ("antigravity", "com.anthropic.Claude", "google-chrome", "kde4-okular"):
    check(f"[Applications][{k}]\nSeen=true\n" in new, f"present app kept: {k}")
again, rep2 = N.prune_text(new, ex)
check(again == new and not rep2["dropped"] and not rep2["marked"] and rep2["kept_gone"] == ["org.kde.dolphin"],
      "a second pass changes nothing")
open(os.path.join(APPS, "org.kde.dolphin.desktop"), "w").write("[Desktop Entry]\n")
back, rep3 = N.prune_text(new, N.make_exists())
check(rep3["unmarked"] == ["org.kde.dolphin"] and "Installed" not in back
      and "[Applications][org.kde.dolphin]\nSeen=true\nShowPopups=false\nShowInHistory=false\n" in back,
      "the app is back: the mark goes, the choice stays", back)
os.remove(os.path.join(APPS, "org.kde.dolphin.desktop"))
only_mark, rep4 = N.prune_text("[Applications][gone.app]\nInstalled=false\n", ex)
check(only_mark == "" and rep4["dropped"] == ["gone.app"], "a section left with only the mark is dropped")
check(N.prune_text("", ex)[0] == "" and N.prune_text("no sections\n", ex)[0] == "no sections\n", "odd files unchanged")

# ---------------------------------------------------------------- the file: backup once, atomic
open(RC, "w").write(SAMPLE)
os.chmod(RC, 0o600)
r = N.prune_file(RC, ex)
bak = RC + N.BACKUP_SUFFIX
check(r and open(RC).read() == new and open(bak).read() == SAMPLE and (os.stat(RC).st_mode & 0o777) == 0o600,
      "file pruned, backup of the original, mode kept")
open(RC, "a").write("\n[Applications][org.kde.kate]\nSeen=true\n")
N.prune_file(RC, ex)
check(open(bak).read() == SAMPLE and "kate" not in open(RC).read(), "the backup is made once only (first prune)")
check(N.prune_file(os.path.join(common.TMP, "missing"), ex) is None, "missing file: nothing")
check(not [f for f in os.listdir(common.TMP) if f.endswith(".tmp")], "no temp file left")

# ---------------------------------------------------------------- the daemon: at start, on a new app
from PyQt6.QtWidgets import QApplication  # noqa: E402
app = QApplication(sys.argv[:1])
open(RC, "w").write(SAMPLE)
import actioncenter  # noqa: E402
d = actioncenter.Daemon(app)
check(open(RC).read() == new and d.prunes and d.prunes[0]["why"] == "start", "pruned at start", d.prunes)
check("prunes" in d.stats(), "stats show the prunes")
open(RC, "a").write("\n[Applications][org.kde.kwrite]\nSeen=true\n")
n0 = len(d.prunes)


def note(app_name, desktop=""):
    d.on_notify({"nid": 1, "owner": ":1.9", "replaces": 0, "app": app_name, "icon": "", "summary": "s", "body": "b",
                 "actions": [], "hints": {"desktop-entry": desktop} if desktop else {}})


note("Some App", "google-chrome")
check(len(d.prunes) == n0 + 1 and "kwrite" not in open(RC).read(), "a new app seen: pruned once")
open(RC, "a").write("\n[Applications][org.kde.kmail]\nSeen=true\n")
note("Some App", "google-chrome")
check(len(d.prunes) == n0 + 1 and "kmail" in open(RC).read(), "the same app again: no prune (not on every notification)")
check(not d._poll.isActive() or d.panel.isVisible(), "no timer of its own")
testing.qt_exit(common.done("prune"))
