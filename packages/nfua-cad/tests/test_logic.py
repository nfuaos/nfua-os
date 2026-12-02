#!/usr/bin/python3
"""nfua-cad logic without a screen: model, culprit order, SHOW parsing, processes (fake /proc),
protected list vs Task Manager, the command table and its test-mode guard."""
import json
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
from nfua_cad import lib  # noqa: E402,F401  (finds nfua_common)
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from nfua_common import testing                       # noqa: E402
from nfua_common.testing.check import Checks          # noqa: E402

testing.require_harness()
from nfua_cad import actions, hang, procs             # noqa: E402
from nfua_cad.model import XK, Model                  # noqa: E402

t = Checks("nfua-cad logic")

# ---------------------------------------------------------------- model
d0 = Model()
t.eq((d0.W, d0.H, d0.s), (1920, 1080, 1.0), "Model() defaults: a 1080p screen at 100 % (no 4K / 200 % constants)")
m = Model(3840, 2160, 2.0)
ids = [it.id for it in m.layout()]
t.eq(ids, ["lock", "switch", "signout", "password", "taskmgr", "troubleshoot", "cancel", "power"],
     "main page items in focus order")
t.eq(m.key(XK["Return"]), None, "Enter with no visible focus only shows the focus (classic behaviour)")
t.ok(m.focus_visible and m.focus == "lock", "focus frame now on Lock")
m.key(XK["Down"]); m.key(XK["Down"])
t.eq(m.focus, "signout", "Down Down -> Sign out")
t.eq(m.key(XK["Return"]), "signout", "Enter activates")
m.mods = {XK["Shift_L"]}
m.key(XK["Tab"])
t.eq(m.focus, "switch", "Shift+Tab goes back")
m.mods = set()
t.eq(m.key(ord("t")), "taskmgr", "T = Task Manager")
t.eq(m.key(ord("L")), "lock", "upper-case keysym works too")
m.key(XK["Control_L"], True); m.key(XK["Alt_L"], True)
t.eq(m.key(XK["Delete"]), None, "the chord itself does nothing on the page")
t.eq(m.key(ord("l")), None, "no combinations while Ctrl / Alt are held")
m.key(XK["Control_L"], False); m.key(XK["Alt_L"], False)
t.eq(m.key(XK["Escape"]), "cancel", "Esc = Cancel")
t.eq(m.key(ord("r")), "troubleshoot", "R = Troubleshoot")
t.eq(m.key(ord("u")), "power", "U = power menu")
m.power_open = True
t.eq([it.id for it in m.focusable()], ["power:shutdown", "power:restart", "power:dialog"], "power menu takes the focus")
t.eq(m.key(XK["Escape"]), None, "Esc closes the menu first")
t.ok(not m.power_open and m.focus == "power", "focus back on the power icon")
m.page = "troubleshoot"
t.eq([it.id for it in m.layout() if it.kind == "link"][:3], ["ts:taskbar", "ts:desktop", "ts:explorer"], "troubleshoot links")
t.eq(m.key(XK["Escape"]), "back", "Esc in Troubleshoot = Back")
t.eq(m.key(ord("w")), "ts:wm", "W = restart the window manager")
m.page = "main"
# clicks
lock = [it for it in m.layout() if it.id == "lock"][0]
x, y = lock.rect[0] + 10, lock.rect[1] + 10
m.press(x, y)
t.eq(m.release(x, y), "lock", "press + release on the same link activates")
m.press(x, y)
t.eq(m.release(x, y + m.px(46)), None, "release on another item does nothing")
t.ok(m.motion(x, y) and m.hover == "lock", "hover follows the pointer")
# rows, raw mode default focus
m.reset()
m.raw_kbd = True
m.set_rows([{"win": 1, "pid": 0, "culprit": False, "kind": "focused", "protection": None, "group": []}])
t.eq((m.focus, m.focus_visible), ("lock", False), "raw mode without a confirmed hung culprit: focus on Lock, not drawn")
m.key(XK["Down"]); m.key(XK["Down"])
f = m.focus
m.set_rows([{"win": 1, "pid": 0, "culprit": False, "kind": "focused", "protection": None, "group": []}])
t.eq(m.focus, f, "rows arriving every round keep the focus the user moved")
m.reset()
m.set_rows([{"win": 9, "pid": 0, "culprit": True, "kind": "hung", "protection": None, "group": []}])
t.eq((m.focus, m.focus_visible), ("lock", False), "grab mode: a confirmed hung row never takes the focus")
rows = [{"win": 1, "pid": 0, "culprit": True, "kind": "hung", "protection": None},
        {"win": 2, "pid": 0, "culprit": False, "kind": "hung", "protection": "critical", "group": []}]
m.reset()
m.raw_kbd = True
m.set_rows(rows)
t.eq(m.focus, "force:0", "raw mode: culprit's Force kill focused")
t.ok(m.focus_visible, "and visible")
t.ok(all(not it.enabled for it in m.layout() if it.row == 1), "protected row: buttons disabled")
t.eq(m.key(ord("f")), "force:0", "F = Force kill of the focused row")
t.eq(m.key(ord("e")), "end:0", "E = End task")
f0 = m.focus
m.key(ord("2"))
t.eq(m.focus, f0, "digit of a protected row does not move the focus")
pr = m.panel_rect()
lk = [it for it in m.layout() if it.id == "lock"][0]
t.ok(lk.rect[1] > pr[1] + pr[3], "list moves below the Not responding panel")
wr = m.warning_rect()
t.ok(wr and wr[1] > lk.rect[1], "raw warning sits under the list (not red-on-blue at the bottom)")
m.reset()
m.set_rows(rows)
t.eq(m.focus, "lock", "grab mode with hung rows: focus stays on Lock (the classic default)")

# ---------------------------------------------------------------- short screens: nothing overlaps
def page_boxes(m):
    """Everything drawn on the page that must not touch something else: (name, rect)."""
    lay = m.layout()
    mx, my, mw, mh = m.mon
    boxes = [(it.id, it.rect) for it in lay if it.kind in ("link", "corner", "icon") or it.id == "cancel"]
    links = [it for it in lay if it.kind == "link"]
    if m.page == "troubleshoot" and links:
        x, y, _w, _h = links[0].rect
        boxes.append(("title", (x, y - m.px(60), m.px(600), m.px(40))))     # page.py paints it there
    for name, r in (("panel", m.panel_rect()), ("warning", m.warning_rect()),
                    ("status", m.status_rect() if m.status else None)):
        if r:
            boxes.append((name, r))
    fw = m.px(560)                                     # the footer line: centred text, about this wide
    boxes.append(("footer", (mx + (mw - fw) // 2, my + mh - m.px(30), fw, m.px(20))))
    return boxes


def overlaps(m):
    bad = []
    mx, my, mw, mh = m.mon
    boxes = page_boxes(m)
    for i, (a, ra) in enumerate(boxes):
        if not (mx <= ra[0] and my <= ra[1] and ra[0] + ra[2] <= mx + mw and ra[1] + ra[3] <= my + mh):
            bad.append((a, "off screen", ra))
        for b, rb in boxes[i + 1:]:
            if ra[0] < rb[0] + rb[2] and rb[0] < ra[0] + ra[2] and ra[1] < rb[1] + rb[3] and rb[1] < ra[1] + ra[3]:
                bad.append((a, b))
    if m.power_open:              # a popup: it may lie over the raw note / status text, never over a control
        mr = m.power_menu_rect()
        for b, rb in boxes:
            if b not in ("power", "footer", "warning", "status") and mr[0] < rb[0] + rb[2] and rb[0] < mr[0] + mr[2] \
                    and mr[1] < rb[1] + rb[3] and rb[1] < mr[1] + mr[3]:
                bad.append(("power menu", b))
    return bad


def short_states(W, H, sc):
    import itertools
    for page, n, raw, status, power in itertools.product(("main", "troubleshoot"), (0, 1, 2, 3, 5, 8),
                                                         (False, True), ("", "Signing out…"), (False, True)):
        m = Model(W, H, sc)
        m.page = page
        m.set_rows([{"win": i + 1, "pid": 0, "culprit": i == 0, "kind": "hung", "protection": None,
                     "group": [5, 6] if i == 0 else []} for i in range(n)])
        m.raw_kbd, m.status, m.power_open = raw, status, power and page == "main"
        yield (page, n, raw, bool(status), power), m


for W, H, sc in ((1366, 768, 1.0), (1280, 800, 1.0), (1280, 720, 1.0), (3840, 2160, 2.0), (1920, 1080, 1.0)):
    bad = [(st, overlaps(m)) for st, m in short_states(W, H, sc) if overlaps(m)]
    t.eq(bad[:3], [], "%dx%d at %d %%: no two things on the page overlap (main / Troubleshoot, 0-8 rows, raw note, "
         "status line, power menu)" % (W, H, sc * 100))
m = Model(1366, 768, 1.0)
m.set_rows([{"win": i + 1, "pid": 0, "culprit": False, "kind": "hung", "protection": None, "group": []}
            for i in range(5)])
cancel = [it for it in m.layout() if it.id == "cancel"][0]
tm = [it for it in m.layout() if it.id == "taskmgr"][0]
t.ok(tm.rect[1] + tm.rect[3] < cancel.rect[1], "1366x768: Task Manager ends above Cancel with five rows listed",
     (tm.rect, cancel.rect))
t.eq(len(m.visible()), 5, "1366x768: all five rows fit when nothing else is drawn")
m.raw_kbd = True
t.ok(1 <= len(m.visible()) < 5 and m.rows_fit() == len(m.visible()), "1366x768 + raw note: fewer rows on screen",
     len(m.visible()))
fit = m.rows_fit()
m.focus_to("force:0")
for _ in range(4 * fit):
    m.key(XK["Tab"])
    if m.top:
        break
t.ok(m.top >= 1 and m.focus.startswith(("end:", "force:", "game:")) and int(m.focus.split(":")[1]) in m.visible(),
     "Tab past the last row on screen scrolls the list", (m.top, m.focus))
t.eq(m.key(ord("%d" % (fit + 1))), None, "a digit beyond the rows on screen does nothing")
m.reset()
m.raw_kbd = True
late = [{"win": i + 1, "pid": 0, "culprit": i == 4, "kind": "hung", "protection": None, "group": []} for i in range(5)]
m.set_rows(late)
t.ok(m.focus == "force:4" and 4 in m.visible(), "short screen: the culprit's row is brought on screen and preselected",
     (m.focus, list(m.visible())))
m = Model(3840, 2160, 2.0)
m.set_rows([{"win": i + 1, "pid": 0, "culprit": False, "kind": "hung", "protection": None, "group": []}
            for i in range(8)])
m.raw_kbd, m.status = True, "Signing out…"
lay = {it.id: it.rect for it in m.layout()}
t.eq((len(m.visible()), m.panel_rect(), lay["lock"], lay["taskmgr"], lay["cancel"], m.warning_rect(), m.status_rect()),
     (5, (1100, 140, 1640, 688), (1560, 924, 720, 80), (1560, 1292, 720, 80), (1800, 1728, 240, 68),
      (1160, 1428, 1520, 112), (80, 1556, 3680, 56)),
     "4K at 200 %: the classic layout, unchanged (5 rows, same places)")

# ---------------------------------------------------------------- culprit order
mon = (0, 0, 3840, 2160)
full = {"x": 0, "y": 0, "w": 3840, "h": 2160, "viewable": True}
small = {"x": 10, "y": 10, "w": 300, "h": 200, "viewable": True}


def c(win, pid, hung=False, geo=small, override=False):
    return {"win": win, "pid": pid, "sure": True, "title": "w%d" % win, "class": "c%d" % win, "name": "",
            "hung": hung, "answered": not hung, "pinged": True, "geo": geo, "override": override,
            "covers": hang.covers(geo, mon), "hint": ""}


none = lambda p: None                                 # noqa: E731
nog = lambda p: (None, [])                            # noqa: E731
cands = [c(1, 101), c(2, 102, hung=True), c(3, 103, hung=True, geo=full), c(4, 104)]
rows = hang.build_rows(cands, [2, 4], raw=False, own_pid=1, protect=none, group=nog)
t.eq([(r["win"], r["kind"]) for r in rows], [(2, "hung"), (3, "hung"), (4, "window"), (1, "window")],
     "hung + last focused first, then hung full screen; then every other program, top first")
rows = hang.build_rows(cands, [4, 1], raw=False, own_pid=1, protect=none, group=nog)
t.eq([r["win"] for r in rows][:2], [3, 2], "hung full-screen before other hung")
rows = hang.build_rows([c(1, 101), c(5, 105, geo=full), c(6, 106, override=True)], [1], raw=True, own_pid=1,
                       protect=none, group=nog)
t.eq([(r["win"], r["kind"]) for r in rows], [(1, "focused"), (5, "fullscreen"), (6, "popup")],
     "raw mode, nothing hung: last focused, full screen, popup")
rows = hang.build_rows([c(1, 101), c(6, 666, override=True)], [1], raw=True, own_pid=1,
                       protect=lambda p: "critical" if p == 666 else None, group=nog)
t.eq([r["win"] for r in rows], [1], "raw mode: a protected process's popup is not offered as a guess")
rows = hang.build_rows([c(1, 666, hung=True)], [], raw=False, own_pid=1,
                       protect=lambda p: "critical" if p == 666 else None, group=nog)
t.eq(len(rows), 1, "a hung protected window is still shown (buttons off)")
rows = hang.build_rows([c(1, 101), c(2, 101, hung=True)], [], raw=False, own_pid=1, protect=none, group=nog)
t.eq(len(rows), 1, "one row per process")
rows = hang.build_rows([c(1, 7, hung=True)], [], raw=False, own_pid=7, protect=none, group=nog)
t.eq(rows, [], "never our own process")
t.ok(hang.covers(full, mon) and not hang.covers(small, mon), "covers()")
hc = dict(c(3, 103, hung=True, geo=full))
rows = hang.build_rows([hc], [], raw=True, own_pid=1, protect=none, group=nog)
t.ok(rows[0]["culprit"], "confirmed hung + full screen = culprit")
rows = hang.build_rows([c(3, 103, hung=False, geo=full)], [3], raw=True, own_pid=1, protect=none, group=nog)
t.ok(rows and not rows[0]["culprit"], "not confirmed hung: offered, never the culprit")
rows = hang.build_rows([c(2, 102, hung=True)], [], raw=True, own_pid=1, protect=none, group=nog)
t.ok(rows and not rows[0]["culprit"], "hung but neither active nor full screen: not preselected")
# considered()
sess = lambda p: "session" if p == 5 else None          # noqa: E731
ok_ = {"viewable": True, "state": "normal", "type": "normal"}
for info, want, what in ((ok_, True, "normal viewable"), (dict(ok_, type="dialog"), True, "dialog"),
                         (dict(ok_, type="desktop"), False, "desktop type"), (dict(ok_, type="dock"), False, "dock"),
                         (dict(ok_, type="splash"), False, "splash"), (dict(ok_, type="notification"), False, "notification"),
                         (dict(ok_, viewable=False), False, "unmapped"), (dict(ok_, state="iconic"), False, "iconic"),
                         (dict(ok_, state="withdrawn"), False, "withdrawn"), (None, False, "gone")):
    t.eq(hang.considered(info, 1, False, none), want, "considered: %s" % what)
t.eq(hang.considered(ok_, 5, False, sess), False, "session-part window not considered")
t.eq(hang.considered(ok_, 5, True, sess), True, "... unless it is the active window")


# Monitor: the 5 s rule with a fake X
class FakeX:
    def __init__(self):
        self.answer = {1: True, 2: False}
        self.pongs = None
    def active(self): return 1
    def clients(self): return [1, 2]
    def info(self, w): return {"viewable": True, "state": "normal", "type": "normal"}
    def pid(self, w): return (0, False)
    def ping(self, w, tok):
        if self.answer.get(w):
            self.pongs.add(w, tok)
        return True
    def text(self, w): return ("w%d" % w, "", "")
    def geometry(self, w): return small
    def sync(self): pass
    def overrides(self, skip=0): return []


fx = FakeX()
pg = hang.Pongs()
fx.pongs = pg
mo = hang.Monitor(fx, pg, mon, ping_ms=60, hung_after=0.35, protect=none)
r1 = {c["win"]: c for c in mo.round()}
t.ok(r1[1]["answered"] and not r1[1]["hung"], "answering window: fine")
t.ok(r1[2]["checking"] and not r1[2]["hung"], "first miss: checking, not Not responding")
import time as _t                                       # noqa: E402
_t.sleep(0.35)
r2 = {c["win"]: c for c in mo.round()}
t.ok(r2[2]["hung"] and r2[2]["miss_age"] >= 0.35, "missed for the whole limit: Not responding (age %.2f)" % r2[2]["miss_age"])
fx.answer[2] = True
r3 = {c["win"]: c for c in mo.round()}
t.ok(not r3[2]["hung"] and not r3[2]["checking"], "an answer clears the record")

# a window that answers only now and then (a stuck Wine game pumping messages rarely): it must
# not stay "checking" for ever (GTA IV, 2026-11-20)
class RareX(FakeX):
    def __init__(self):
        super().__init__()
        self.n = 0
    def clients(self): return [3]
    def ping(self, w, tok):
        self.n += 1
        if self.n % 3 == 0:
            self.pongs.add(w, tok)
        return True


rx = RareX()
pg2 = hang.Pongs()
rx.pongs = pg2
mo2 = hang.Monitor(rx, pg2, mon, ping_ms=20, hung_after=0.4, protect=none)
seen, first_hung = [], None
t0_ = _t.monotonic()
while _t.monotonic() - t0_ < 1.6:
    rr = mo2.round()[0]
    seen.append(("H" if rr["hung"] else "c" if rr["checking"] else "-") + ("a" if rr["answered"] else "m"))
    if rr["hung"] and first_hung is None:
        first_hung = _t.monotonic() - t0_
    _t.sleep(0.06)
t.ok(first_hung is not None and first_hung < 1.0,
     "answers 1 ping in 3: Not responding once it has mostly missed for the limit (%s)" % first_hung, seen)
t.ok(seen[-1].startswith("H") and seen[-2].startswith("H"), "... and it stays Not responding even after a rare answer", seen)
t.ok(all(x_[0] in "cH" for x_ in seen[3:]), "... and from its third miss on it is checking (offered) or Not responding", seen)

# rows: a checking window is offered as "slow" (End task / Force kill), never preselected
sl = dict(c(4, 104), checking=True, miss_age=2.0)
rows = hang.build_rows([c(1, 101), sl], [1], raw=False, own_pid=1, protect=none, group=nog)
t.eq([(r["win"], r["kind"], r["culprit"]) for r in rows], [(4, "slow", False), (1, "window", False)],
     "grab mode: a window still being checked gets a row at once (not only 'Waiting…')")
rows = hang.build_rows([sl, c(2, 102, hung=True)], [], raw=False, own_pid=1, protect=none, group=nog)
t.eq([r["kind"] for r in rows], ["hung", "slow"], "hung first, then the slow ones")
slow_row = rows[1]
# a game's override-redirect full-screen window is a program too; a menu / tooltip is not
ov_full = dict(c(7, 107, geo=full, override=True))
ov_menu = dict(c(8, 108, geo=small, override=True))
rows = hang.build_rows([c(1, 101), ov_menu, ov_full], [1], raw=False, own_pid=1, protect=none, group=nog, mon=mon)
t.eq([(r["win"], r["kind"]) for r in rows], [(1, "window"), (7, "fullscreen")],
     "grab mode: big override-redirect window listed, a small popup not")
many = [c(w, 200 + w) for w in range(1, 13)]
rows = hang.build_rows(many, [], raw=False, own_pid=1, protect=none, group=nog)
t.eq(len(rows), 12, "12 programs: 12 rows (the list scrolls)")
mm = Model(3840, 2160, 2.0)
mm.set_rows(rows)
t.eq(list(mm.visible()), [0, 1, 2, 3, 4], "five rows on screen")
t.eq(len([it for it in mm.layout() if it.row is not None]), 10, "buttons only for the rows on screen")
mm.focus_to("end:4")
mm.move_focus(1)
t.eq((mm.focus, mm.top), ("force:4", 0), "Tab inside a row (End task, Force kill)")
mm.move_focus(1)
t.eq((mm.focus, mm.top), ("end:5", 1), "Tab past the last row on screen scrolls to the next program")
for _ in range(20):
    mm.move_focus(1)
t.eq(mm.top, 7, "... down to the last one (rows 8-12 shown)", (mm.focus, mm.top))
mm.focus_to("end:7")
mm.move_focus(-1)
t.eq((mm.focus, mm.top), ("force:6", 6), "Shift+Tab before the first row on screen scrolls back")
t.ok(mm.scroll(-10) and mm.top == 0 and mm.focus in ("end:4", "force:4"), "wheel up: the focused button stays on screen",
     (mm.focus, mm.top))
mm.key(0x33)
t.eq(mm.focus, "force:2", "digit 3 = the third row on screen")
mm.scroll(3)
mm.key(0x31)
t.eq(mm.focus, "force:3", "after scrolling, 1 = the first row on screen")
rows2 = [rows[-1]] + rows[:-1]                     # a new round moves the focused program
mm.focus_to("force:3")
mm.set_rows(rows2)
t.eq(mm.focus, "force:4", "a new round: the focus follows its program")
t.ok(4 in mm.visible(), "... and stays on screen")
from nfua_cad.page import row_detail                  # noqa: E402
t.ok("Not answering for 2 s" in row_detail(dict(slow_row, age=2.0)), "slow row says how long", row_detail(slow_row))
t.ok("Last active window" in row_detail({"kind": "focused", "pid": 5, "sure": True}), "kind texts all present (focused)")

# ---------------------------------------------------------------- SHOW line
from nfua_cad.app import parse_show                   # noqa: E402  (Qt imported, no screen used)
t.eq(parse_show("keys mono=123456 wait=300"), ("keys", 123456.0, 300.0), "SHOW keys mono= wait=")
t.eq(parse_show("keys"), ("keys", None, None), "old-style SHOW keys")
t.eq(parse_show(""), ("cli", None, None), "bare SHOW")

# ---------------------------------------------------------------- protected list
from nfua_common import protected as shared            # noqa: E402
names = set(shared.names())
t.eq(procs.protected_file(), shared.FILE, "the shell-wide list is the one in use (%s)" % shared.FILE)
t.ok("Xorg" in names, "library list read (%d names)" % len(names))
t.ok(not os.path.exists(os.path.join(HERE, "protected.txt")), "nfua-cad keeps no list of its own")
from nfua_common import apps as apps_                 # noqa: E402
apps_cpp = os.path.join(apps_.folder("nfua-taskmgr") or "/nonexistent", "src", "apps.cpp")
try:
    src = open(apps_cpp).read()
    body = src[src.index("criticalNames()"):]
    body = body[body.index("{"):body.index("};")]
    crit = set(re.findall(r'"([^"]+)"', body))
    t.ok(crit and crit <= names, "Task Manager's criticalNames() are all in the shared list", crit - names)
except (OSError, ValueError):
    t.ok(False, "Task Manager's apps.cpp readable for the coverage check", apps_cpp)
for n in ("nfua-power", "xsecurelock", "nfua-lockscreen", "nfua-keys-watch", "nfua-cad", "win10cad"):
    t.ok(n in names, "%s is protected" % n)
t.ok(procs.is_protected(1) and procs.protection(1) == "critical", "pid 1 (library rule)")
t.eq(procs.protection(os.getpid()), "critical", "our own process")

# ---------------------------------------------------------------- fake /proc
with tempfile.TemporaryDirectory() as root:
    def mk(pid, comm, ppid, argv, env=None, state="S"):
        d = os.path.join(root, str(pid))
        os.makedirs(os.path.join(d, "task", str(pid)))
        stat = "%d (%s) %s %d 0 0 0 0 0 0 0 0 0 100 50 0 0 20 0 1 0 1000 0 0" % (pid, comm, state, ppid)
        open(os.path.join(d, "stat"), "w").write(stat)
        open(os.path.join(d, "task", str(pid), "stat"), "w").write(stat)
        open(os.path.join(d, "cmdline"), "wb").write(b"\0".join(a.encode() for a in argv) + b"\0")
        open(os.path.join(d, "environ"), "wb").write(b"\0".join(("%s=%s" % kv).encode() for kv in (env or {}).items()))
    mk(1, "systemd", 0, ["/sbin/init"])
    mk(500, "steam", 1, ["steam"])
    mk(600, "reaper", 500, ["reaper", "SteamLaunch", "AppId=730", "--", "x"])
    mk(601, "pv-adverb", 600, ["pv-adverb"])
    mk(602, "game.exe", 601, ["Z:\\game.exe"], {"WINEPREFIX": "/g/pfx"})
    mk(603, "wineserver", 1, ["wineserver"], {"WINEPREFIX": "/g/pfx"})
    mk(604, "explorer.exe", 1, ["explorer.exe"], {"STEAM_COMPAT_DATA_PATH": "/g"})
    mk(700, "python3", 1, ["/usr/bin/python3", "/opt/apps/nfua-power/run.py", "--daemon"])
    mk(701, "xfsettingsd", 1, ["xfsettingsd"])
    mk(702, "Xorg", 1, ["/usr/lib/xorg/Xorg"])
    mk(703, "firefox", 1, ["firefox"])
    mk(704, "python3", 1, ["python3", "/x/y/notepad.py"])
    mk(705, "busy", 1, ["busy"], state="D")
    mk(706, "python3", 1, ["python3", os.path.join(procs.APPS_ROOT, "nfua-power", "sub", "helper.py")])
    mk(606, "xsecurelock", 1, ["xsecurelock"], {"WINEPREFIX": "/g/pfx"})        # a protected member in the prefix
    # a Proton game started from a script (no Steam): proton -> wine loader (X client) -> GTAIV.exe
    gp = {"STEAM_COMPAT_DATA_PATH": "/games/gta/pfx"}
    wp = {"WINEPREFIX": "/games/gta/pfx/pfx"}
    mk(800, "proton", 1, ["python3", "/x/proton", "run", "GTAIV.exe"], gp)
    mk(801, "steam.exe", 800, ["C:\\windows\\system32\\steam.exe", "Z:\\games\\GTAIV.exe"], wp)
    mk(802, "GTAIV.exe", 801, ["Z:\\home\\u\\Downloads\\Grand Theft Auto IV\\GTAIV.exe"], wp)
    mk(803, "wineserver", 1, ["/opt/proton/files/bin/wineserver"], wp)
    mk(804, "services.exe", 1, ["C:\\windows\\system32\\services.exe"], wp)
    mk(805, "winedevice.exe", 804, ["C:\\windows\\system32\\winedevice.exe"], wp)
    mk(806, "explorer.exe", 1, ["C:\\windows\\system32\\explorer.exe", "/desktop"], wp)
    mk(810, "wineserver", 1, ["wineserver"], {"WINEPREFIX": "/other/pfx"})       # another prefix
    mk(811, "Launcher.exe", 1, ["Z:\\o\\Launcher.exe"], {"WINEPREFIX": "/other/pfx"})
    mk(812, "Game2.exe", 1, ["Z:\\o\\Game2.exe"], {"WINEPREFIX": "/other/pfx"})
    os.environ["NFUA_CAD_PROC"] = root
    try:
        root_, grp = procs.game_group(602)
        t.eq(root_, 600, "Steam's reaper is the game's root")
        t.eq(grp, [600, 601, 602, 603, 604, 606], "group: reaper's descendants + same prefix (wineserver, compat path); not Steam")
        t.eq(procs.protection(606), "critical", "a protected member of the prefix group is marked")
        t.ok(not procs.send(606, 0), "... listed but never signalled")
        t.eq(procs.game_group(703), (None, []), "an ordinary program has no game group")
        t.eq(procs.exe_name(802), "GTAIV.exe", "a Wine program's .exe name from its Z:\\ path")
        t.eq(procs.exe_name(703), "", "an ordinary program has no .exe name")
        t.eq(procs.resolve(801, 802), (802, 801), "_NET_WM_PID naming a child of the X client: the child is the program")
        t.eq(procs.resolve(802, 802), (802, 802), "same pid both ways")
        t.eq(procs.resolve(802, 703), (802, 802), "a claim that is no child of the X client is ignored")
        t.eq(procs.resolve(0, 802), (802, 0), "no XRes: the claim")
        t.eq(procs.wine_helpers(802, [801]), [804, 805, 806, 803],
             "the game's own prefix: its Wine helpers end with it, wineserver last; never the proton script")
        t.eq(procs.wine_helpers(802), [801, 804, 805, 806, 803], "Proton's steam.exe stub is a helper too")
        t.eq(procs.wine_helpers(812), [], "another Wine program (Launcher.exe) still uses that prefix: helpers kept")
        t.eq(procs.wine_helpers(703), [], "no prefix, no helpers")
        t.eq(hang.app_name({"pid": 802, "class": "gtaiv.exe"}), "GTAIV.exe", "the row names the Wine program")
        t.eq(procs.protection(700), "critical", "a Python resident is matched by its project folder (nfua-power)")
        t.eq(procs.protection(701), "session", "xfsettingsd is a session part (warned)")
        t.eq(procs.protection(702), "critical", "Xorg is critical")
        t.eq(procs.protection(1), "critical", "pid 1")
        t.eq(procs.protection(703), None, "firefox may be ended")
        t.eq(procs.protection(704), None, "a script outside the apps folder may be ended")
        t.eq(procs.hint(705), "waiting for the disk", "D state hint")
        t.ok("nfua-power" in procs.names_of(706), "a deeper script is matched by its folder under the apps folder (any home name)",
             procs.names_of(706))
        t.ok(not procs.send(702, 0), "send() refuses a critical process")
        # a stand-in shared list: a name added there is never offered
        stand = os.path.join(root, "protected.txt")
        open(stand, "w").write("# stand-in\nfirefox   # added for the test\n")
        os.environ["NFUA_CAD_PROTECTED_FILE"] = stand
        t.eq(procs.protection(703), None, "outside test mode the stand-in file is ignored")
        os.environ["NFUA_CAD_TEST"] = "1"
        t.eq(procs.protection(703), "critical", "a name added to a stand-in protected.txt is protected")
        t.eq(procs.protection(702), None, "... and the stand-in file is the whole list (Xorg not in it)")
        del os.environ["NFUA_CAD_PROTECTED_FILE"]
        del os.environ["NFUA_CAD_TEST"]
    finally:
        del os.environ["NFUA_CAD_PROC"]

# ---------------------------------------------------------------- commands
tab = actions.table({"lock": "my-locker --now"})
t.eq(tab["lock"], ["my-locker", "--now"], "config overrides a command")
t.eq(tab["ts:wm"], ["xfwm4", "--replace"], "window manager restart command")
with tempfile.TemporaryDirectory() as d:
    os.makedirs(os.path.join(d, "nfua", "taskbar"))
    json.dump({"power": {"shutdown": "/x/shutdown-countdown --fast", "restart": "reboot-it"}},
              open(os.path.join(d, "nfua", "taskbar", "config.json"), "w"))
    old = os.environ.get("XDG_CONFIG_HOME")
    os.environ["XDG_CONFIG_HOME"] = d
    try:
        tp = actions.taskbar_power()
        t.eq(tp, {"power:shutdown": ["/x/shutdown-countdown", "--fast"], "power:restart": ["reboot-it"]},
             "Shut down / Restart follow the taskbar's own power commands (~/.config/nfua/taskbar)")
    finally:
        if old is None:
            os.environ.pop("XDG_CONFIG_HOME")
        else:
            os.environ["XDG_CONFIG_HOME"] = old
# ---------------------------------------------------------------- names after the rename (phase 4, wave 1)
from nfua_cad import wire                              # noqa: E402
t.eq((wire.APP, wire.CONFIG, wire.OLD), ("nfua-cad", "cad", "win10cad"), "app / settings / old names")
saved = {k: os.environ.pop(k, None) for k in ("NFUA_CAD_SERVER", "WIN10CAD_SERVER", "NFUA_CAD_CONFIG", "WIN10CAD_CONFIG",
                                              "HOME", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR")}
with tempfile.TemporaryDirectory() as fh:
    os.environ.update(HOME=fh, XDG_RUNTIME_DIR=os.path.join(fh, "run"))
    try:
        t.ok(os.path.basename(wire._socket()).startswith("nfua-cad-%d-" % os.getuid()), "socket: nfua-cad-<uid>-<display>.sock",
             wire._socket())
        t.ok(os.path.basename(wire._old_socket()).startswith("win10cad-%d-" % os.getuid()), "old socket name (read only: an old copy during a switch-over)")
        os.environ["NFUA_CAD_SERVER"] = os.path.join(fh, "new.sock")
        t.eq((wire._socket(), wire._old_socket()), (os.path.join(fh, "new.sock"), None),
             "$NFUA_CAD_SERVER moves the socket (no old-name link then)")
        del os.environ["NFUA_CAD_SERVER"]
        new_cfg = os.path.join(fh, ".config", "nfua", "cad", "config.json")
        t.eq(wire.config_file(), new_cfg, "fresh account: ~/.config/nfua/cad/config.json")
        t.eq(wire.migrate()["why"], "no old", "nothing to migrate: nothing made")
        os.makedirs(os.path.join(fh, ".config", "win10cad"))
        json.dump({"ping_ms": 900}, open(os.path.join(fh, ".config", "win10cad", "config.json"), "w"))
        t.eq(wire.config_file(), os.path.join(fh, ".config", "win10cad", "config.json"),
             "before the copy the old settings are read (not the defaults)")
        r = wire.migrate()
        t.ok(r["done"] and json.load(open(new_cfg)) == {"ping_ms": 900}, "migrate(): the old folder is copied once", r)
        t.ok(os.path.isdir(os.path.join(fh, ".config", "win10cad")), "... the old one stays (copy, never move)")
        json.dump({"ping_ms": 1000}, open(new_cfg, "w"))
        t.eq(wire.migrate()["why"], "new exists", "a second start copies nothing")
        t.eq((wire.config_file(), wire.settings()["ping_ms"]), (new_cfg, 1000), "afterwards only the new file counts")
        os.environ["NFUA_CAD_CONFIG"] = os.path.join(fh, "x.json")
        t.eq(wire.config_file(), os.path.join(fh, "x.json"), "$NFUA_CAD_CONFIG override works")
        del os.environ["NFUA_CAD_CONFIG"]
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
os.environ["NFUA_CAD_PROC"] = "/new/proc"
t.eq(procs.proc_root(), "/new/proc", "$NFUA_CAD_PROC override works")
del os.environ["NFUA_CAD_PROC"]
with tempfile.TemporaryDirectory() as bd:            # both names installed: the new one is started
    for n in ("nfua-taskmgr", "win10taskmgr", "win10accounts"):
        open(os.path.join(bd, n), "w").write("#!/bin/sh\n")
        os.chmod(os.path.join(bd, n), 0o755)
    oldpath, oldhome = os.environ["PATH"], os.environ.get("HOME")
    os.environ.update(PATH=bd, HOME=bd)
    try:
        t.eq(actions.resolve("nfua-taskmgr"), os.path.join(bd, "nfua-taskmgr"), "a shell app: its new command first")
        t.eq(actions.resolve("nfua-accounts"), os.path.join(bd, "win10accounts"),
             "... the old command only when the new one is not installed (library fallback)")
    finally:
        os.environ["PATH"] = oldpath
        if oldhome is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = oldhome
t.ok(all(not a[0].startswith("win10") for a in actions.DEFAULTS.values()), "no old command name in the action table")

os.environ.update(NFUA_CAD_TEST="1", NFUA_CAD_STANDINS="/nonexistent")
ok, detail = actions.start("lock", ["true"])
t.ok(not ok and "refused" in detail, "test mode refuses a real program (not a stand-in)", detail)

# ---------------------------------------------------------------- session lock guards + crash hook (AUD-02, AUD-04)
from nfua_cad import app as cadapp, cadx                # noqa: E402
saved_locked = {k: os.environ.pop(k, None) for k in ("NFUA_CAD_LOCKED", "XDG_RUNTIME_DIR", "XDG_SESSION_ID")}
try:
    os.environ["NFUA_CAD_LOCKED"] = "1"
    t.eq(cadapp.is_session_locked(), True, "is_session_locked: NFUA_CAD_LOCKED=1 -> True")
    os.environ["NFUA_CAD_LOCKED"] = "true"
    t.eq(cadapp.is_session_locked(), True, "is_session_locked: NFUA_CAD_LOCKED=true -> True")
    os.environ["NFUA_CAD_LOCKED"] = "0"
    t.eq(cadapp.is_session_locked(), False, "is_session_locked: NFUA_CAD_LOCKED=0 -> False")
    os.environ["NFUA_CAD_LOCKED"] = "false"
    t.eq(cadapp.is_session_locked(), False, "is_session_locked: NFUA_CAD_LOCKED=false -> False")
    del os.environ["NFUA_CAD_LOCKED"]
    with tempfile.TemporaryDirectory() as rt:
        os.environ["XDG_RUNTIME_DIR"] = rt
        ldir = os.path.join(rt, "nfua", "lockscreen")
        os.makedirs(ldir, mode=0o700)
        marker = os.path.join(ldir, "locked-%d" % os.getpid())
        open(marker, "w").close()
        t.eq(cadapp.is_session_locked(), True, "is_session_locked: live nfua-lockscreen marker -> True")
        os.environ["NFUA_CAD_LOCKED"] = "0"
        t.eq(cadapp.is_session_locked(), False, "is_session_locked: NFUA_CAD_LOCKED=0 overrides marker")
        del os.environ["NFUA_CAD_LOCKED"]
        os.unlink(marker)

    # /tmp fallback marker directory (UID-owned only)
    tmp_ldir = "/tmp/nfua-lockscreen-%d" % os.getuid()
    tmp_created = not os.path.exists(tmp_ldir)
    os.makedirs(tmp_ldir, mode=0o700, exist_ok=True)
    tmp_marker = os.path.join(tmp_ldir, "locked-%d" % os.getpid())
    open(tmp_marker, "w").close()
    try:
        t.eq(cadapp._lockscreen_marker_up(), True, "_lockscreen_marker_up: /tmp/nfua-lockscreen-<uid> marker -> True")
    finally:
        os.unlink(tmp_marker)
        if tmp_created:
            try:
                os.rmdir(tmp_ldir)
            except OSError:
                pass

    # busctl error/timeout -> gdbus fallback; harness vs real-session failure handling
    import subprocess as _sub
    import time as _time
    orig_run = _sub.run
    try:
        os.environ["XDG_SESSION_ID"] = "1"
        calls_seen = []

        def fake_busctl_fail_gdbus_true(argv, **_kw):
            calls_seen.append(argv[0])
            if argv[0] == "busctl":
                return _sub.CompletedProcess(argv, 1, stdout="", stderr="busctl failed")
            return _sub.CompletedProcess(argv, 0, stdout="(<true>,)\n", stderr="")

        _sub.run = fake_busctl_fail_gdbus_true
        t.eq(cadapp._query_logind_locked(in_harness=False), True,
             "_query_logind_locked: gdbus fallback runs on non-zero busctl exit -> True")
        t.eq(calls_seen, ["busctl", "gdbus"], "busctl failure falls back to gdbus")

        calls_seen.clear()

        def fake_busctl_timeout_gdbus_false(argv, **_kw):
            calls_seen.append(argv[0])
            if argv[0] == "busctl":
                raise _sub.TimeoutExpired(argv, 0.15)
            return _sub.CompletedProcess(argv, 0, stdout="(<false>,)\n", stderr="")

        _sub.run = fake_busctl_timeout_gdbus_false
        t.eq(cadapp._query_logind_locked(in_harness=False), False,
             "_query_logind_locked: gdbus fallback runs on busctl timeout -> False")
        t.eq(calls_seen, ["busctl", "gdbus"], "busctl timeout falls back to gdbus")

        def fake_both_fail(argv, **_kw):
            raise _sub.TimeoutExpired(argv, 0.15)

        _sub.run = fake_both_fail
        t.eq(cadapp._query_logind_locked(in_harness=True), False,
             "_query_logind_locked: test harness fails open to False on D-Bus failure")
        t.eq(cadapp._query_logind_locked(in_harness=False), False,
             "_query_logind_locked: real session fails open to False on D-Bus failure when no marker exists")
        with tempfile.TemporaryDirectory() as rt2:
            os.environ["XDG_RUNTIME_DIR"] = rt2
            t.eq(cadapp.is_session_locked(refresh=True), False,
                 "is_session_locked: fails open when logind unavailable and no lock-screen marker exists")
            ldir2 = os.path.join(rt2, "nfua", "lockscreen")
            os.makedirs(ldir2, mode=0o700)
            m2 = os.path.join(ldir2, "locked-%d" % os.getpid())
            open(m2, "w").close()
            try:
                t.eq(cadapp.is_session_locked(refresh=True), True,
                     "is_session_locked: returns True when lock-screen marker exists even if logind fails")
            finally:
                os.unlink(m2)
        os.environ.pop("XDG_RUNTIME_DIR", None)
    finally:
        _sub.run = orig_run
        os.environ.pop("XDG_SESSION_ID", None)

    class _StubPage:
        def __init__(self):
            self.shown = 0
            self.raised = 0
            self.hidden = 0
            self.updated = 0
            self.paint_hooks = []
            self.pointer = None

        def show(self): self.shown += 1
        def raise_(self): self.raised += 1
        def hide(self): self.hidden += 1
        def winId(self): return 123
        def update(self): self.updated += 1

    class _StubBanner:
        def __init__(self):
            self.hidden = 0

        def hide(self): self.hidden += 1

    class _StubInput:
        def __init__(self):
            self.cmds = []

        def send(self, *cmd):
            self.cmds.append(cmd)

    class _StubModel(Model):
        def __init__(self):
            super().__init__()
            self.key_calls = 0

        def key(self, keysym, down=True):
            self.key_calls += 1
            return super().key(keysym, down=down)

    cad_obj = cadapp.Cad.__new__(cadapp.Cad)
    cad_obj.app = None
    cad_obj.model = _StubModel()
    cad_obj.page = _StubPage()
    cad_obj.banner = _StubBanner()
    cad_obj.input = _StubInput()
    cad_obj.ui_x = type("_UX", (), {"sync": lambda self: None})()
    cad_obj.shown = False
    cad_obj.picking = False
    cad_obj.cands = []
    cad_obj.keylog = []
    cad_obj.generation = 0
    cad_obj.stats = {"shows": 0, "already": 0, "late": 0, "blocked_locked": 0, "sources": {},
                     "show_ms": [], "end_to_end_ms": [], "actions": 0, "kills": 0, "raw_shows": 0,
                     "last_action": "", "last_error": ""}
    do_calls = []
    cad_obj.do = lambda act: do_calls.append(act)

    os.environ["NFUA_CAD_LOCKED"] = "1"
    r = cad_obj.show("keys")
    t.eq(r, "REFUSED locked", "Cad.show while locked returns REFUSED locked")
    t.eq(cad_obj.stats["blocked_locked"], 1, "Cad.show while locked increments blocked_locked")
    t.eq((cad_obj.shown, cad_obj.page.shown, cad_obj.input.cmds), (False, 0, []),
         "Cad.show while locked never maps page or sends show to Input")

    # EV_MOTION uses cached lock state and NEVER blocks UI thread on subprocess.run
    del os.environ["NFUA_CAD_LOCKED"]
    with cadapp._logind_lock:
        cadapp._logind_cache.update(locked=False, ts=0.0, inflight=False)

    def slow_dbus(*_a, **_kw):
        _time.sleep(0.6)
        return _sub.CompletedProcess([], 0, stdout="b false\n", stderr="")

    _sub.run = slow_dbus
    try:
        cad_obj.shown = True
        t0_m = _time.monotonic()
        for idx in range(10):
            cad_obj.on_event(cadx.EV_MOTION, [0, 100 + idx, 200])
        dt_m = _time.monotonic() - t0_m
        t.ok(dt_m < 0.05, "Cad.on_event(EV_MOTION) never blocks UI thread on D-Bus (%.3f s)" % dt_m)
    finally:
        _sub.run = orig_run

    # painted() re-checks is_session_locked() and refuses/hides if locked during paint
    os.environ["NFUA_CAD_LOCKED"] = "0"
    cad_obj.shown = False
    cad_obj.page.paint_hooks.clear()
    cad_obj.start_probe = lambda _gen: None
    later_obj = cad_obj.show("keys")
    t.eq(len(cad_obj.page.paint_hooks), 1, "Cad.show registers painted hook")
    os.environ["NFUA_CAD_LOCKED"] = "1"
    b_before = cad_obj.stats["blocked_locked"]
    cad_obj.page.paint_hooks[0]()
    t.eq((later_obj._early and later_obj._early[0], cad_obj.shown, cad_obj.stats["blocked_locked"]),
         ("REFUSED locked", False, b_before + 1),
         "painted() re-checks lock state, hides page, and replies REFUSED locked")

    # do("power:dialog"): skips _power_fallback when show("fallback") returns REFUSED locked
    sched_calls = []
    orig_single_shot = cadapp.QTimer.singleShot
    orig_run_cmd = cad_obj.run_cmd
    orig_later = cad_obj.later
    try:
        cadapp.QTimer.singleShot = staticmethod(lambda ms, fn: sched_calls.append((ms, fn)))
        captured_cb = []
        cad_obj.run_cmd = lambda act, timeout=None, on_exit=None, unit=None: (captured_cb.append(on_exit), (True, ""))[1]
        cad_obj.later = lambda fn: fn
        cadapp.Cad.do(cad_obj, "power:dialog")
        t.eq(len(captured_cb), 1, "power:dialog registered on_exit callback")
        os.environ["NFUA_CAD_LOCKED"] = "1"
        captured_cb[0](1, "")
        t.eq(sched_calls, [], "power:dialog skips _power_fallback QTimer when show('fallback') returns REFUSED locked")
    finally:
        cadapp.QTimer.singleShot = orig_single_shot
        cad_obj.run_cmd = orig_run_cmd
        cad_obj.later = orig_later

    os.environ["NFUA_CAD_LOCKED"] = "1"
    cad_obj.shown = True
    cad_obj.on_event(cadx.EV_KEY_DOWN, [0, 0, ord("o")])
    t.eq((cad_obj.shown, cad_obj.model.key_calls, do_calls), (False, 0, []),
         "Cad.on_event while locked drops 'o' (signout) and hides immediately")
    cad_obj.shown = True
    cad_obj.on_event(cadx.EV_KEY_DOWN, [0, 0, ord("f")])
    t.eq((cad_obj.shown, cad_obj.model.key_calls, do_calls), (False, 0, []),
         "Cad.on_event while locked drops 'f' (force kill) and hides immediately")

    # Input re-raise loop & grab guards: never grab or raise when locked, ungrab/hide on lock
    import queue
    import threading

    class _FakeInputX:
        def __init__(self):
            self.raises = 0
            self.grabs = 0
            self.ungrabs = 0
            self.selects = []

        def next(self, timeout):
            _time.sleep(0.02)
            return cadx.EV_NONE, []

        def top(self):
            return 999

        def raise_(self, w):
            self.raises += 1

        def cursor(self, s):
            return 1

        def grab(self, target, kbd=True, ptr=True, cursor=0):
            self.grabs += 1
            return 0, 0

        def ungrab(self, kbd=True, ptr=True):
            self.ungrabs += 1

        def select(self, on):
            self.selects.append(on)

        def keys_down(self):
            return 0

    def _make_test_input(locked_fn):
        inp = cadapp.Input.__new__(cadapp.Input)
        threading.Thread.__init__(inp, name="test-input", daemon=True)
        inp.x = _FakeInputX()
        inp.bridge = cadapp.Bridge()
        inp.pongs = hang.Pongs()
        inp.settle_ms = 0
        inp.q = queue.Queue()
        inp.rfd, inp.wfd = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        inp.selected = threading.Event()
        inp.win = 100
        inp.shown = True
        inp.pick = 0
        inp.kbd = inp.ptr = True
        inp.raw_kbd = inp.raw_ptr = False
        inp.settling = False
        inp.stop = False
        inp.core_keys = 0
        inp.raised = 0
        inp.grab_tries = 0
        inp.cross = 1
        inp.shown_at = _time.monotonic()
        inp.keys_up_at = None
        inp.is_locked = locked_fn
        return inp

    def _run_input_tick(locked_flag):
        inp = _make_test_input(lambda: locked_flag)
        inp.start()
        _time.sleep(0.32)
        inp.stop = True
        inp.join(timeout=2.0)
        os.close(inp.rfd)
        os.close(inp.wfd)
        return inp.raised, inp.x.raises

    t.eq(_run_input_tick(True), (0, 0), "Input re-raise loop never calls x.raise_ when locked")
    r_cnt, x_cnt = _run_input_tick(False)
    t.ok(r_cnt >= 1 and x_cnt >= 1, "Input re-raise loop raises normally when unlocked", (r_cnt, x_cnt))

    # Input._try_grabs() and _command("regrab") while locked
    inp_l = _make_test_input(lambda: True)
    locked_emits = []
    inp_l.bridge.locked.connect(lambda: locked_emits.append(True))
    inp_l.kbd = inp_l.ptr = False
    inp_l._try_grabs()
    t.eq((inp_l.x.grabs, inp_l.kbd, inp_l.ptr, inp_l.shown, len(locked_emits)),
         (0, False, False, False, 1),
         "Input._try_grabs never grabs when locked and clears shown + emits locked")
    inp_l.shown = True
    inp_l.kbd = inp_l.ptr = True
    inp_l._command(("regrab",))
    t.eq((inp_l.x.grabs, inp_l.x.ungrabs, inp_l.kbd, inp_l.ptr, inp_l.shown, len(locked_emits)),
         (0, 1, False, False, False, 2),
         "Input._command('regrab') ungrabs, hides, and emits locked when locked")

    # LockWatch wired into Cad: firing lock signal proactively triggers Input._drop_on_lock() + Cad.hide()
    import select as _select
    from PyQt6.QtCore import QCoreApplication, QObject, Qt
    from nfua_common import lockwatch as _lw
    qapp = QCoreApplication.instance() or QCoreApplication([])

    class _WakeInputX(_FakeInputX):
        def __init__(self, rfd):
            super().__init__()
            self._rfd = rfd

        def next(self, timeout):
            ms = 20 if timeout < 0 or timeout > 20 else timeout
            r, _, _ = _select.select([self._rfd], [], [], ms / 1000.0)
            if r:
                return cadx.EV_WAKE, []
            return cadx.EV_NONE, []

    inp_lw = _make_test_input(lambda: False)
    inp_lw.x = _WakeInputX(inp_lw.rfd)
    inp_lw.selected.set()
    cad_lw = cadapp.Cad.__new__(cadapp.Cad)
    QObject.__init__(cad_lw)
    cad_lw.app = qapp
    cad_lw.model = _StubModel()
    cad_lw.page = _StubPage()
    cad_lw.banner = _StubBanner()
    cad_lw.input = inp_lw
    cad_lw.bridge = inp_lw.bridge
    cad_lw.shown = True
    cad_lw.picking = False
    cad_lw.cands = []
    cad_lw.keylog = []
    cad_lw.generation = 1
    cad_lw.lockwatch = _lw.LockWatch(on_lock=cad_lw._emit_lock_signal, auto_start=False)
    inp_lw.is_locked = cad_lw._is_locked
    cad_lw.bridge.locked.connect(cad_lw.hide)
    cad_lw.bridge.lock_signal.connect(cad_lw._on_lock_signal, Qt.ConnectionType.QueuedConnection)
    inp_lw.start()
    try:
        cad_lw.lockwatch.alive = True
        cad_lw.lockwatch._emit_lock("Session.Lock")
        deadline = _time.monotonic() + 1.5
        while _time.monotonic() < deadline and (inp_lw.kbd or inp_lw.ptr or cad_lw.shown):
            qapp.processEvents()
            _time.sleep(0.01)
        t.eq((cad_lw.lockwatch.locked, inp_lw.kbd, inp_lw.ptr, inp_lw.shown, inp_lw.x.ungrabs >= 1,
              cad_lw.shown, cad_lw.page.hidden >= 1),
             (True, False, False, False, True, False, True),
             "LockWatch lock signal immediately triggers Input._drop_on_lock() + Cad.hide()")
        t.eq(cad_lw._is_locked(), True, "Cad._is_locked() reflects LockWatch.locked")
        # P0-1: with lockwatch attached, _is_locked(refresh=True) and _check_lock_timer never fork busctl
        os.environ.pop("NFUA_CAD_LOCKED", None)
        orig_is_sess = cadapp.is_session_locked
        cadapp.is_session_locked = lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("must not fork busctl"))
        try:
            cad_lw.lockwatch._set_locked(False, from_signal=True)
            t.eq(cad_lw._is_locked(refresh=True), False, "Cad._is_locked(refresh=True) uses cached LockWatch.is_locked() with zero busctl")
            cad_lw.shown = True
            cad_lw._check_lock_timer()
            t.eq(cad_lw.shown, True, "Cad._check_lock_timer stays open using cached LockWatch.is_locked()")
            cad_lw.lockwatch._set_locked(True, from_signal=True)
            t.eq(cad_lw._is_locked(refresh=True), True, "Cad._is_locked(refresh=True) sees cached LockWatch True")
        finally:
            cadapp.is_session_locked = orig_is_sess
        cad_lw.close()
        t.eq((cad_lw.lockwatch._closed, cad_lw.lockwatch.alive), (True, False),
             "Cad.close() cleanly closes LockWatch")
    finally:
        inp_lw.stop = True
        try:
            os.write(inp_lw.wfd, b"x")
        except OSError:
            pass
        inp_lw.join(timeout=2.0)
        os.close(inp_lw.rfd)
        os.close(inp_lw.wfd)

    os.close(inp_l.rfd)
    os.close(inp_l.wfd)

    import inspect
    t.ok("install_crash_hook" in inspect.getsource(cadapp.main), "app.main wires qt.install_crash_hook")
finally:
    for k, v in saved_locked.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v

# ---------------------------------------------------------------- G-13: --list [--json] without a display
from nfua_cad import cadx as _cadx  # noqa: E402
_nodisp_env = {k: v for k, v in os.environ.items() if k != "DISPLAY"}
_saved_disp = os.environ.pop("DISPLAY", None)
try:
    try:
        _cadx.X()
        t.ok(False, "cadx.X() without DISPLAY raises DisplayError")
    except _cadx.DisplayError as e:
        t.ok(isinstance(e, RuntimeError) and "DISPLAY" in str(e), "cadx.X() without DISPLAY raises DisplayError", str(e))
    try:
        _cadx.X(":999")
        t.ok(False, "cadx.X(':999') raises DisplayError")
    except _cadx.DisplayError as e:
        t.ok(isinstance(e, RuntimeError) and ":999" in str(e), "cadx.X(':999') raises DisplayError", str(e))
finally:
    if _saved_disp is not None:
        os.environ["DISPLAY"] = _saved_disp

for _argv in (["--list", "--json"], ["--list"]):
    _r = subprocess.run([sys.executable, os.path.join(HERE, "run.py")] + _argv, env=_nodisp_env,
                        capture_output=True, text=True, timeout=30)
    _lines = _r.stderr.strip().splitlines()
    t.ok(_r.returncode == 2 and _r.stdout == "" and len(_lines) == 1 and "Traceback" not in _r.stderr,
         "G-13: %s without DISPLAY exits 2 with a one-line message on stderr" % " ".join(_argv),
         (_r.returncode, _r.stdout, _r.stderr))
_bad_disp_env = dict(_nodisp_env, DISPLAY=":999")
_r2 = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--list", "--json"], env=_bad_disp_env,
                     capture_output=True, text=True, timeout=30)
t.ok(_r2.returncode == 2 and _r2.stdout == "" and len(_r2.stderr.strip().splitlines()) == 1 and "Traceback" not in _r2.stderr,
     "G-13: --list --json with unreachable DISPLAY exits 2 with a one-line message on stderr",
     (_r2.returncode, _r2.stdout, _r2.stderr))

# ---------------------------------------------------------------- R25: withdrawn / unmapped games via /proc
from nfua_cad import listing as _listing  # noqa: E402
from nfua_common import automation as _auto  # noqa: E402

with tempfile.TemporaryDirectory() as r25_root:
    def mk25(pid, comm, ppid, argv, env=None, state="S", start=1000):
        d = os.path.join(r25_root, str(pid))
        os.makedirs(os.path.join(d, "task", str(pid)), exist_ok=True)
        st_line = "%d (%s) %s %d 0 0 0 0 0 0 0 0 0 100 50 0 0 20 0 1 0 %d 0 0" % (pid, comm, state, ppid, start)
        open(os.path.join(d, "stat"), "w").write(st_line)
        open(os.path.join(d, "task", str(pid), "stat"), "w").write(st_line)
        open(os.path.join(d, "cmdline"), "wb").write(b"\0".join(a.encode() for a in argv) + b"\0")
        open(os.path.join(d, "environ"), "wb").write(b"\0".join(("%s=%s" % kv).encode() for kv in (env or {}).items()))

    mk25(1, "systemd", 0, ["/sbin/init"], start=1)
    # Protected / session / NFUA / Steam client processes (MUST NEVER be misclassified as killable games)
    mk25(100, "Xorg", 1, ["/usr/lib/xorg/Xorg"], start=10)
    mk25(101, "xfce4-session", 1, ["xfce4-session"], start=11)
    mk25(102, "xfwm4", 101, ["xfwm4"], start=12)
    mk25(103, "lightdm", 1, ["/usr/sbin/lightdm"], start=13)
    mk25(104, "python3", 101, ["python3", "/opt/apps/nfua-taskbar/run.py", "--daemon"], {"STEAM_GAME": "4850"}, start=14)
    mk25(105, "python3", 101, ["python3", "/opt/apps/nfua-power/run.py", "--daemon"], start=15)
    mk25(106, "xfsettingsd", 101, ["xfsettingsd"], {"STEAM_GAME": "4850"}, start=16)
    mk25(107, "xsecurelock", 1, ["xsecurelock"], {"WINEPREFIX": "/games/4850/pfx"}, start=17)
    mk25(110, "steam", 101, ["/usr/lib/steam/steam"], {"STEAM_GAME": "0", "SteamAppId": "0"}, start=20)
    mk25(111, "steamwebhelper", 110, ["/usr/lib/steam/steamwebhelper"], {"STEAM_GAME": "4850"}, start=21)
    mk25(112, "srt-logger", 110, ["srt-logger"], {"SteamAppId": "4850"}, start=22)
    mk25(113, "bash", 101, ["/bin/bash", "/usr/bin/steam.sh"], start=23)
    mk25(120, "firefox", 101, ["firefox"], {"STEAM_GAME": "0", "SteamAppId": "0"}, start=30)
    mk25(121, "reaper", 101, ["/usr/bin/reaper", "/tmp/song.rpp"], start=31)       # DAW, not Steam reaper
    mk25(122, "wineserver", 1, ["wineserver"], {"WINEPREFIX": "/idle/pfx"}, start=32)  # bare idle wineserver

    # Case 1: Withdrawn Steam reaper AppId=4850 (without SteamLaunch) + child .exe + wineserver + helper
    mk25(200, "reaper", 110, ["reaper", "AppId=4850", "--", "pv-adverb"], {"DISPLAY": ":0"}, start=2000)
    mk25(201, "pv-adverb", 200, ["pv-adverb", "--", "proton"], {"DISPLAY": ":0"}, start=2001)
    mk25(202, "Game4850.exe", 201, ["Z:\\games\\Game4850.exe"],
         {"WINEPREFIX": "/games/4850/pfx", "STEAM_GAME": "4850", "DISPLAY": ":0"}, start=2002)
    mk25(203, "wineserver", 1, ["wineserver"], {"WINEPREFIX": "/games/4850/pfx"}, start=2003)
    mk25(204, "services.exe", 1, ["C:\\windows\\system32\\services.exe"], {"WINEPREFIX": "/games/4850/pfx"}, start=2004)

    # Case 2: Standalone process with STEAM_GAME / SteamAppId env (no reaper parent)
    mk25(300, "space_sim", 1, ["/games/space_sim"], {"STEAM_GAME": "9999", "DISPLAY": ":0"}, start=3000)
    mk25(301, "space_worker", 300, ["/games/space_worker"], {"SteamAppId": "9999", "DISPLAY": ":0"}, start=3001)

    # Case 3: Withdrawn gamescope session (root on :0, child on nested :1)
    mk25(400, "gamescope", 101, ["gamescope", "-f", "--", "Hollow.exe"], {"DISPLAY": ":0"}, start=4000)
    mk25(401, "Hollow.exe", 400, ["Z:\\games\\Hollow.exe"], {"WINEPREFIX": "/games/hollow/pfx", "DISPLAY": ":1"}, start=4001)

    # Case 4: Reaper left stuck after game .exe exited (only reaper + wineserver remain)
    mk25(500, "reaper", 110, ["reaper", "SteamLaunch", "AppId=7777", "--", "x"],
         {"STEAM_COMPAT_DATA_PATH": "/compat/7777", "DISPLAY": ":0"}, start=5000)
    mk25(501, "wineserver", 1, ["wineserver"], {"WINEPREFIX": "/compat/7777/pfx"}, start=5001)

    # Case 5: Zombie reaper (already exited, must NOT be detected)
    mk25(550, "reaper", 110, ["reaper", "AppId=8888"], state="Z", start=5500)

    os.environ["NFUA_CAD_PROC"] = r25_root
    try:
        hg = procs.hidden_games(display=":0")
        by_pid = {g["pid"]: g for g in hg}
        t.eq(set(by_pid), {202, 300, 401, 500},
             "R25 hidden_games: finds reaper AppId=4850, STEAM_GAME=9999, gamescope, and stuck reaper 7777; ignores Steam/protected/session/nfua/DAW/idle/zombie",
             by_pid)
        t.eq((by_pid[202]["title"], by_pid[202]["appid"], by_pid[202]["root"], by_pid[202]["members"]),
             ("Game4850.exe (AppId 4850)", "4850", 200, [200, 201, 202, 203, 204]),
             "R25 reaper AppId=4850: title, appid, root, and full killable tree (excluding xsecurelock/steam/nfua/session)")
        t.eq((by_pid[300]["title"], by_pid[300]["appid"], by_pid[300]["members"]),
             ("space_sim (AppId 9999)", "9999", [300, 301]),
             "R25 STEAM_GAME/SteamAppId env: native game without reaper detected and grouped")
        t.eq((by_pid[401]["title"], by_pid[401]["root"], by_pid[401]["members"]),
             ("Hollow.exe", 400, [400, 401]),
             "R25 gamescope: root + nested DISPLAY=:1 child merged into one group")
        t.eq((by_pid[500]["title"], by_pid[500]["appid"], by_pid[500]["members"]),
             ("Game (AppId 7777)", "7777", [500, 501]),
             "R25 stuck reaper without .exe: labeled Game (AppId 7777) with wineserver included")

        # Never misclassify Steam client, protected, session, or nfua-* processes
        all_members = {p for g in hg for p in g["members"]}
        for bad_pid in (100, 101, 102, 103, 104, 105, 106, 107, 110, 111, 112, 113, 120, 121, 122, 550):
            t.ok(bad_pid not in all_members, "R25: pid %d never included in hidden_games targets" % bad_pid)

        # Display isolation: hidden test display :100 skips :0 games
        t.eq(procs.hidden_games(display=":100"), [], "R25: display :100 ignores host :0 games")

        # Mapped window suppresses duplicate hidden_game entry; a critical process (107) in the
        # prefix is excluded from members and must NOT suppress the hidden game
        hg_mapped = procs.hidden_games(mapped_pids={202}, display=":0")
        t.eq({g["pid"] for g in hg_mapped}, {300, 401, 500},
             "R25: game with mapped window (pid 202) is not duplicated as hidden")
        hg_crit_mapped = procs.hidden_games(mapped_pids={107}, display=":0")
        t.ok(202 in {g["pid"] for g in hg_crit_mapped},
             "R25: mapped critical process (107) excluded from members does not hide game 202")

        # Session parts (106 xfsettingsd) must NEVER be classified as a game or included in game_group
        t.eq(procs.game_group(106), (None, []), "R25 game_group: session part (106) returns (None, [])")
        t.ok(106 not in procs.game_group(202)[1], "R25 game_group: session part (106) excluded from game 202's group")
        t.eq(procs.game_group(107), (None, []), "R25 game_group: critical process (107) returns (None, [])")

        # Cad.kill_hard with mismatched pid_start on a Wine PID must collect 0 helpers and send 0 signals
        kh_cad = cadapp.Cad.__new__(cadapp.Cad)
        kh_cad.act_lock = threading.Lock()
        kh_cad.act_x = type("_AX", (), {"kill_client": lambda self, w: None})()
        kh_cad.stats = {}
        kh_sent = []
        orig_send = procs.send

        def spy_send(p, sig, expected_start=None):
            res = orig_send(p, sig, expected_start=expected_start)
            if res:
                kh_sent.append((p, sig, expected_start))
            return res

        procs.send = spy_send
        try:
            kh_gone = kh_cad.kill_hard(0, 202, 0, pid_start=99999)
            t.eq((kh_gone, kh_cad.stats.get("last_kill", {}).get("helpers"), kh_sent),
                 (True, [], []),
                 "R25 kill_hard: mismatched pid_start on Wine pid collects 0 helpers and sends 0 signals")
        finally:
            procs.send = orig_send

        # terminate_group enforces root_start even when root is absent from starts dict
        rs_calls = []
        res_rs = procs.terminate_group(
            [200], starts={}, root=200, root_start=99999, grace=0.0, wait=0.0,
            signal_fn=lambda p, s, st: (rs_calls.append((p, s, st)), True)[1],
        )
        t.eq((res_rs["signaled"], res_rs["killed"], rs_calls), ([], [], []),
             "R25 terminate_group: enforces root_start when root not in starts dict")

        # listing.snapshot (--list --json) with a FakeX where pid 202 has a WITHDRAWN window and pid 120 (firefox) is normal
        class R25FakeX:
            xres = True
            xi2 = True
            def select(self, on): pass
            def clients(self): return [0x10, 0x20]
            def ping(self, w, tok): return False
            def sync(self): pass
            def next(self, ms): return _cadx.EV_NONE, []
            def active(self): return 0x10
            def pid(self, w): return (120, True) if w == 0x10 else (202, True)
            def claimed_pid(self, w): return 120 if w == 0x10 else 202
            def text(self, w): return ("Firefox", "firefox", "Firefox") if w == 0x10 else ("Game4850", "game4850", "steam_app_4850")
            def info(self, w):
                if w == 0x10:
                    return {"viewable": True, "state": "normal", "type": "normal"}
                return {"viewable": False, "state": "withdrawn", "type": "normal"}
            def geometry(self, w): return small
            def overrides(self, skip=0): return []

        snap = _listing.snapshot(ping_ms=10, x=R25FakeX(), display=":0")
        h_pids = {g["pid"]: g for g in snap["hidden_games"]}
        t.eq(set(h_pids), {202, 300, 401, 500},
             "R25 --list --json: withdrawn X11 game (202) + windowless games appear in hidden_games")
        t.eq((h_pids[202]["window"], h_pids[202]["window_hidden"], h_pids[202]["label"], h_pids[202]["appid"]),
             (0, True, "Window hidden", "4850"),
             "R25 --list --json: hidden_games entry carries Window hidden label and AppId")
        t.eq(h_pids[202]["game_group"], [200, 201, 202, 203, 204],
             "R25 --list --json: hidden_games entry carries full Kill game group")

        # Monitor.round() + build_rows() + row_detail() + Model.set_rows() with multiple win=0 games
        pg_r25 = hang.Pongs()
        mo_r25 = hang.Monitor(R25FakeX(), pg_r25, mon, ping_ms=10, hung_after=5.0, display=":0")
        cands_r25 = mo_r25.round(raw=False)
        rows_r25 = hang.build_rows(cands_r25, [0x10], raw=False, own_pid=1)
        hidden_rows = [r for r in rows_r25 if r["kind"] == "hidden_game"]
        t.eq(len(hidden_rows), 4, "R25 build_rows: all 4 withdrawn/windowless games get distinct rows (no win=0 collision)")
        t.ok(all(r["window_hidden"] and r["group"] and not r["culprit"] for r in hidden_rows),
             "R25 build_rows: every hidden_game has Kill game group and is never preselected as culprit")
        t.eq(rows_r25[-1]["pid"], 120, "R25 build_rows: hidden games appear before ordinary answering windows (firefox last)")
        r202 = next(r for r in hidden_rows if r["pid"] == 202)
        det202 = row_detail(r202)
        t.ok("Window hidden" in det202 and "game: 5 processes" in det202 and "Game4850.exe (AppId 4850)" == r202["title"],
             "R25 row_detail: labels withdrawn game with AppId, Window hidden, and process count", (r202["title"], det202))
        m25 = Model(3840, 2160, 2.0)
        m25.set_rows(rows_r25)
        t.ok(any(it.id == "game:0" and it.enabled for it in m25.layout()),
             "R25 Model: Kill game button enabled for withdrawn game row")
        m25.focus_to("game:2")
        # Re-order hidden rows: focus must follow the exact win=0 row by its pid/root key!
        pid_focused = rows_r25[2]["pid"]
        reordered = [rows_r25[2], rows_r25[0], rows_r25[1], rows_r25[3], rows_r25[4]]
        m25.set_rows(reordered)
        t.eq((m25.focus, reordered[0]["pid"]), ("game:0", pid_focused),
             "R25 Model.set_rows: focus follows a windowless game across ping rounds without win=0 collision")

        # PID identity (start time) verification + nfua_common.automation gate + terminate_group()
        t.eq(procs.same_process(202, 2002), True, "R25 same_process: matching starttime -> True")
        t.eq(procs.same_process(202, 9999), False, "R25 same_process: mismatched starttime (recycled PID) -> False")
        t.eq(procs.send(202, 0, expected_start=9999), False, "R25 send: refuses signaling when starttime changed")

        # Automation gate: marker variable in os.environ blocks send() and terminate_group()
        mark_key = _auto.prefixes()[0] + "TEST_GUARD"
        os.environ[mark_key] = "1"
        try:
            t.eq(procs.automation_blocked(), True, "R25 automation_blocked: True when automation marker is set")
            t.eq(procs.send(202, 0, expected_start=2002), False, "R25 send: refused in automation session")
            sig_calls = []
            res_auto = procs.terminate_group([200, 201, 202, 203], starts={200: 2000, 201: 2001, 202: 2002, 203: 2003},
                                             root=200, root_start=2000, grace=0.0, wait=0.0,
                                             signal_fn=lambda p, s, st: (sig_calls.append((p, s, st)), True)[1])
            t.ok(res_auto["refused"] and not sig_calls, "R25 terminate_group: refused with 0 signals in automation session", res_auto)
        finally:
            os.environ.pop(mark_key, None)

        # terminate_group() cleanly sends SIGTERM then SIGKILL to survivors, skips protected/Steam/nfua/recycled PIDs
        calls_tg = []

        def fake_signal(p, sig, st_val):
            calls_tg.append((p, sig, st_val))
            # 201 exits cleanly on SIGTERM; 200/202/203/204 ignore SIGTERM and die on SIGKILL
            if sig == procs.SIGTERM and p == 201:
                mk25(201, "pv-adverb", 200, ["pv-adverb"], state="Z", start=2001)
            elif sig == procs.SIGKILL:
                mk25(p, "gone", 1, ["gone"], state="Z", start=st_val)
            return True

        # Include protected (107), session part (106), Steam client (110), nfua-taskbar (104), and a recycled PID (204 with wrong expected start)
        res_tg = procs.terminate_group(
            [107, 106, 110, 104, 200, 201, 202, 203, 204],
            starts={200: 2000, 201: 2001, 202: 2002, 203: 2003, 204: 99999},
            root=200, root_start=2000, grace=0.0, wait=0.0, signal_fn=fake_signal,
        )
        t.eq(res_tg["refused"], False, "R25 terminate_group: runs outside automation session")
        t.eq(res_tg["signaled"], [200, 201, 202, 203],
             "R25 terminate_group: SIGTERM sent to verified game tree only (wineserver last; protected/session/Steam/nfua/recycled skipped)",
             res_tg)
        t.eq(res_tg["killed"], [200, 202, 203],
             "R25 terminate_group: SIGKILL sent only to surviving verified targets (201 already exited on SIGTERM)",
             res_tg)
        t.ok(res_tg["gone"], "R25 terminate_group: reports gone=True after all verified targets end")
        signaled_pids = {p for p, _s, _st in calls_tg}
        t.ok(not (signaled_pids & {107, 106, 110, 104, 204}),
             "R25 terminate_group: never signaled protected (107), session (106), steam (110), nfua-taskbar (104), or recycled pid (204)",
             calls_tg)
        t.ok(106 in res_tg["skipped"], "R25 terminate_group: session part (106) recorded in skipped", res_tg)
    finally:
        del os.environ["NFUA_CAD_PROC"]

testing.qt_exit(t) if hasattr(testing, "qt_exit") else sys.exit(t.finish())
