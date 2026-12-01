#!/usr/bin/env python3
"""The whole Settings window, page by page (brief part 3, 2026-11-20), on a private screen with the stand-ins of
tests/fixtures.py: every page opened (its Advanced sections too), every visible text read (labels, buttons, dropdown
entries, boxes, the side bar, Home tiles): no Windows / Win7 / Win10 / Win11 / Microsoft word nor any other word of the brand
check's banned list (nfua_common.brand: proprietary font names too), no command
name like win10<app>, no "Stored in" / "Applied by" / "Default …" / "Saved." line while "Show technical details" is
off, and they come back when it is on. Tooltips are read too, except the technical one (file paths) on labels.
WHOLEAPP_LIST=1 prints every hit instead of the first few per page."""
import os
import re
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import fixtures  # noqa: E402
fixtures.seed(W)
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QAbstractButton, QComboBox, QLabel, QLineEdit, QListWidget, QPlainTextEdit  # noqa: E402
import app as appmod  # noqa: E402
import pages  # noqa: E402
import tidy  # noqa: E402

RX = re.compile(r"\bWindows\b|\bWindows'|\bWin ?(7|8|10|11)\b|\bwin(7|10|11)|Microsoft|\bWinXP\b")
import wire  # noqa: E402,F401  (the library)
from nfua_common import brand, testing  # noqa: E402
RULES = brand.load(machine=False, local=False)      # the brand check's own banned words (proprietary font names too)


class BANNED:                                       # noqa: N801  (used like the regex it replaces)
    @staticmethod
    def search(text):
        return RX.search(text) or next(iter(brand.terms_in(text, RULES)), None)

RAW = re.compile(r"^Stored in|Applied by:|^Default .*Values|^Saved\.$")
fails, checks = 0, 0
LIST = os.environ.get("WHOLEAPP_LIST") == "1"


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


qapp = appmod.make_app()
reg = pages.registry()
win = appmod.SettingsWindow(reg)
win.resize(1130, 900)
win.show()
QTest.qWaitForWindowExposed(win)


def texts(root, tips=True):
    out = []
    for w in root.findChildren(QLabel) + root.findChildren(QAbstractButton):
        if w.isVisibleTo(win):
            out.append(w.text())
            if tips and w.toolTip() and not w.property("technical"):
                out.append(w.toolTip())
    for c in root.findChildren(QComboBox):
        if c.isVisibleTo(win) and not c.property("data"):
            out += [c.itemText(i) for i in range(c.count())]
    for e in root.findChildren(QLineEdit):
        if e.isVisibleTo(win):
            out += [e.placeholderText()]
    for lw in root.findChildren(QListWidget):
        if lw.isVisibleTo(win):
            out += [lw.item(i).text() for i in range(lw.count())]
    for t in root.findChildren(QPlainTextEdit):
        if t.isVisibleTo(win):
            out.append(t.placeholderText())
    return [t for t in out if t]


def visit(details):
    tidy.set_details(details)
    hits, raw = {}, {}
    win.go_home()
    QTest.qWait(50)
    hits["(home)"] = [t for t in texts(win) if BANNED.search(t)]
    for c in reg.categories:
        for p in c.pages:
            win.open_page(p.id)
            QTest.qWait(30)
            for w in list(win.item_widgets):
                if w.item.kind == "expander" and not win.expanded(w.item.key):
                    win.set_expanded(w.item.key, True)
            QTest.qWait(20)
            body = win.page_scroll.widget()
            tx = texts(body) + texts(win.nav_list.parentWidget() if win.nav_list.parentWidget() else win)
            hits[p.id] = sorted({t for t in tx if BANNED.search(t)})
            raw[p.id] = sorted({t for t in texts(body, tips=False) if RAW.search(t)})
    return hits, raw


hits, raw = visit(False)
bad = {k: v for k, v in hits.items() if v}
check("no banned word or command name in any visible text (%d pages with hits)" % len(bad), not bad,
      "\n".join("  %s: %s" % (k, v if LIST else v[:3]) for k, v in sorted(bad.items())))
bad = {k: v for k, v in raw.items() if v}
check("no technical line in the normal view (%d pages)" % len(bad), not bad,
      "\n".join("  %s: %s" % (k, v if LIST else v[:2]) for k, v in sorted(bad.items())))
_h, raw_on = visit(True)
check("Show technical details on: the Stored in lines come back", sum(len(v) for v in raw_on.values()) > 20,
      str(sum(len(v) for v in raw_on.values())))
tidy.set_details(False)
win.close()
print("wholeapp: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
testing.qt_exit(1 if fails else 0, threads=appmod.page_workers())
