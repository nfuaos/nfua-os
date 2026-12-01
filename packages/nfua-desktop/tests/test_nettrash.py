"""Recycle Bin and network shares (audit H-10): the desktop's bin icon, its menu's Empty Recycle
Bin state and the Recycle Bin's Properties never look at a network share on the UI thread, so a
stalled share (stand-in: every look under it waits) never freezes the desktop; the share's bin is
still counted once it answers.  Needs the Explorer's code from H-10 on (extras.trash_full).
Offscreen, private HOME, fake mount table and drive roots inside the sandbox; nothing real is
looked at or changed.        python3 tests/test_nettrash.py"""
import json, os, shutil, sys, tempfile, threading, time
SB = tempfile.mkdtemp(prefix="w10d-nt-", dir=os.path.expanduser("~/.cache"))
H = SB + "/home"
for d in (".local/share/Trash/files", ".local/share/Trash/info", ".config", ".cache", "Desktop"):
    os.makedirs(H + "/" + d)
for k in ("DISPLAY", "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER"):
    os.environ.pop(k, None)
CFG = SB + "/cfg.json"
os.environ.update(HOME=H, XDG_DATA_HOME=H + "/.local/share", XDG_CONFIG_HOME=H + "/.config",
                  XDG_CACHE_HOME=H + "/.cache", XDG_RUNTIME_DIR=SB, QT_QPA_PLATFORM="offscreen",
                  NFUA_EXPLORER_CONFIG=CFG, NFUA_EXPLORER_SERVER=SB + "/ex.sock", NFUA_DESKTOP_FENCE=H)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import wire  # noqa: E402
wire.setup()
json.dump({"view": "details"}, open(CFG, "w"))
import bridge, menus                                  # noqa: E402
from bridge import core, XT                           # noqa: E402
from PyQt6.QtWidgets import QApplication              # noqa: E402
app = QApplication([])
core.init_async()
fails, count = [], [0]


def check(name, cond, extra=""):
    count[0] += 1
    if not cond or os.environ.get("V"):
        print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  " + repr(extra)), flush=True)
    if not cond:
        fails.append(name)


def pump(sec, cond=None):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents(); time.sleep(0.01)
        if cond and cond():
            break


def finish():
    STALL.set()
    shutil.rmtree(SB, ignore_errors=True)
    print("%d checks, %d failed -> %s" % (count[0], len(fails), "ALL OK" if not fails else "FAILED: " + "; ".join(fails)),
          flush=True)
    os._exit(1 if fails else 0)


STALL = threading.Event()
if not hasattr(XT, "trash_full"):
    check("the Explorer's code has extras.trash_full (audit H-10)", False, XT.__file__)
    finish()

# ---- a local drive and a network share, each with a bin; one item on the share
MNT = SB + "/mnt"; DATA = MNT + "/data"; SHARE = MNT + "/share"; UID = os.getuid()
for r in (DATA, SHARE):
    os.makedirs(r + "/.Trash-%d/files" % UID); os.makedirs(r + "/.Trash-%d/info" % UID)
SHARE_BIN = "%s/.Trash-%d" % (SHARE, UID)
open(SHARE_BIN + "/files/onshare.txt", "w").write("x")
open(SHARE_BIN + "/info/onshare.txt.trashinfo", "w").write("[Trash Info]\nPath=onshare.txt\nDeletionDate=2026-11-26T10:00:00\n")
open(SB + "/mounts", "w").write("/dev/sdz1 %s ext4 rw 0 0\nsystemd-1 %s autofs rw 0 0\n//server/share %s cifs rw 0 0\n"
                                % (DATA, SHARE, SHARE))
XT.MOUNTS, XT.DRIVE_ROOTS, XT.NET_TIMEOUT = SB + "/mounts", (MNT + "/",), 0.5

UI_TOUCH = []
_real = {n: getattr(os, n) for n in ("stat", "lstat", "scandir", "listdir", "statvfs")}


def _stalled(name):
    real = _real[name]

    def f(path=".", *a, **k):
        if isinstance(path, str) and (path == SHARE or path.startswith(SHARE + "/")):
            if threading.current_thread() is threading.main_thread():
                UI_TOUCH.append((name, path))
            STALL.wait(6)                    # a sleeping server (bounded: an old build cannot hang the suite)
        return real(path, *a, **k)
    return f


for n in _real:
    setattr(os, n, _stalled(n))

# ---- the share stalls: icon, menu state and the watch list come at once, without the share
t0 = time.time()
ent = bridge.make_special("::trash")
full = bridge.EF.FeatureMixin._trash_full()
watched = XT.trash_dirs()                   # what desktop.py's watch_paths watches
dt = time.time() - t0
check("bin icon / Empty Recycle Bin state with a stalled share: nothing under the share looked at on the UI thread",
      not UI_TOUCH, UI_TOUCH[:3])
check("... and they answer at once (%.2f s)" % dt, dt < 0.5, dt)
check("... the desktop's watch list has the local bins, not the share's", SHARE_BIN not in watched
      and "%s/.Trash-%d" % (DATA, UID) in watched, watched)
check("desktop.py follows the shares' part through the Explorer's announcement + a slow poll",
      "XT.on_trash_full_change(host.refresh_trash_icon)" in open(os.path.join(ROOT, "desktop.py")).read())


class FakeHost:
    def __init__(self):
        self.said = []

    def message(self, title, text, kind="warning", buttons=None):
        self.said.append((title, text, kind))


class FakeView:
    host = FakeHost()


view = FakeView()
t0 = time.time()
menus.special_properties(view, "::trash")
dt = time.time() - t0
check("Recycle Bin Properties with a stalled share: the call returns at once (%.2f s), no look on the UI thread" % dt,
      dt < 0.3 and not UI_TOUCH, (dt, UI_TOUCH[:3]))
gap, last, end = 0.0, time.time(), time.time() + 5
while time.time() < end and not view.host.said:
    app.processEvents(); time.sleep(0.01); now = time.time(); gap = max(gap, now - last); last = now
said = view.host.said[-1][1] if view.host.said else ""
check("... the box comes after the share's time limit, the desktop answering meanwhile (gap %.2f s)" % gap,
      said and gap < 0.5 and SHARE_BIN not in said and "Contains: 0 items" in said, (gap, said))

# ---- the share answers again: its bin counts (Properties, icon state through the announcement)
STALL.set(); pump(0.3)
view.host.said.clear()
menus.special_properties(view, "::trash")
pump(5, lambda: view.host.said)
said = view.host.said[-1][1] if view.host.said else ""
check("once the share answers, Properties counts the item on it and lists its bin", SHARE_BIN in said
      and "Contains: 1 item\n" in said, said)
calls = []
XT.on_trash_full_change(lambda: calls.append(1))
XT.trash_changed()
pump(5, lambda: calls)
check("the shares' part of the bin state is announced on the UI thread, and the icon state follows",
      calls and bridge.EF.FeatureMixin._trash_full() and bridge.make_special("::trash").icon == "trash_full",
      (calls, bridge.make_special("::trash").icon))
check("bridge.all_trash_dirs (worker threads) includes the share's bin", SHARE_BIN in bridge.all_trash_dirs())
finish()
