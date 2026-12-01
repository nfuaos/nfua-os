#!/usr/bin/env python3
"""Offscreen tests of the emoji and symbol picker (no X server).  With $SHOTS set it also saves
the look sheet (tabs, search, light mode) there.  all.sh runs it through nfua_offscreen."""

import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("DISPLAY", None)
os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
os.environ.setdefault("QT_SCALE_FACTOR", "2")

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtCore import QEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

app = QApplication(sys.argv[:1])

import emojidata
import emojipicker as ep
import popup as P
import symbolsdata

results = []
TMP = tempfile.mkdtemp(prefix="nfuaclip-emoji-", dir=os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"))


def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if not ok and detail != "" else ""), flush=True)


def key(w, k, text="", mods=Qt.KeyboardModifier.NoModifier):
    for typ in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QApplication.sendEvent(w, QKeyEvent(typ, k, mods, text))


def typed(w, s):
    for ch in s:
        key(w, 0, ch)


def click(w, pos):
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)


def new_picker(name):
    d = os.path.join(TMP, name)
    os.makedirs(d, exist_ok=True)
    return ep.EmojiPicker(d), d


# ------------------------------------------------------------------ data
cats = emojidata.CATEGORIES
check("emoji data: every category filled", all(len(v) > 50 for v in cats.values()), {k: len(v) for k, v in cats.items()})
check("emoji data: 1500+ emoji, flags included", sum(len(v) for v in cats.values()) > 1500 and len(cats["Flags"]) > 200)
check("emoji data: grinning face first in Smileys", cats["Smileys"][0][0] == "😀" and cats["Smileys"][0][1] == "grinning face")
check("emoji data: waving hand takes a skin tone", any(t.startswith("👋") and k for t, n, k in cats["People"]))
check("emoji data: BMP emoji carry the emoji selector", any(t == "☀️" for t, *_ in cats["Animals & nature"]) or
      any(t.endswith("️") for v in cats.values() for t, *_ in v))
check("emoji data: no skin-tone modifier as a cell", not any(t and 0x1F3FB <= ord(t[0]) <= 0x1F3FF for v in cats.values() for t, *_ in v))
check("symbols: Cyrillic has Ukrainian letters", all(c in [t for t, _ in symbolsdata.SYMBOLS["Cyrillic"]] for c in "іїєґ"))
check("symbols: currency has euro and hryvnia", all(c in [t for t, _ in symbolsdata.SYMBOLS["Currency"]] for c in "€₴"))
check("kaomoji: shrug is there", any("ツ" in t for t, _ in symbolsdata.KAOMOJI))
check("with_tone: hand + tone 3, selector dropped", ep.with_tone("👋", 3) == "👋\U0001F3FD" and ep.with_tone("☝️", 2) == "☝\U0001F3FC"
      and ep.with_tone("👋", 0) == "👋")
check("colour emoji font found by its own name", "emoji" in ep.emoji_family().casefold(), ep.emoji_family())

# ------------------------------------------------------------------ picker behaviour
pk, d = new_picker("a")
got = []
pk.insertRequested.connect(got.append)
pk.show()
check("opens on Emoji, first real category (no recents yet)", pk.tab == 0 and pk.cats()[pk.cat[0]][0] == "Smileys")
key(pk, Qt.Key.Key_Return)
check("Enter inserts the first emoji", got == ["😀"], got)
check("the choice is remembered (recents file)", json.load(open(os.path.join(d, "emoji.json")))["recent"] == ["😀"])
pk2 = ep.EmojiPicker(d)
check("a new picker starts on Recent with it", pk2.recent == ["😀"])
key(pk, Qt.Key.Key_Right); key(pk, Qt.Key.Key_Down)
check("arrows move one cell / one row", pk.sel == 1 + ep.COLS, pk.sel)
typed(pk, "heart")
check("typing searches all categories by name", pk.filter == "heart" and len(pk.items) > 10
      and all("heart" in n or "heart" in t for t, n, _ in pk.items), len(pk.items))
key(pk, Qt.Key.Key_Backspace)
check("Backspace edits the search", pk.filter == "hear")
typed(pk, "zzzzqq")
check("no match gives an empty grid", pk.items == [])
key(pk, Qt.Key.Key_Return)
check("Enter on an empty grid inserts nothing", len(got) == 1)
pk.filter = ""; pk._rebuild()
key(pk, Qt.Key.Key_Tab)
check("Tab goes to Kaomoji", pk.tab == 1 and len(pk.items) == len(symbolsdata.KAOMOJI))
key(pk, Qt.Key.Key_Down)
key(pk, Qt.Key.Key_Return)
check("Kaomoji insert the chosen face", got[-1] == symbolsdata.KAOMOJI[1][0], got[-1])
key(pk, Qt.Key.Key_Tab)
check("Tab goes to Symbols", pk.tab == 2)
pk.set_cat(2); key(pk, Qt.Key.Key_Return)
check("Symbols: Currency's first sign is inserted", got[-1] == symbolsdata.SYMBOLS["Currency"][0][0], got[-1])
key(pk, Qt.Key.Key_Backtab)
key(pk, Qt.Key.Key_Backtab)
check("Shift+Tab goes back to Emoji", pk.tab == 0)
pk.set_cat(2)
n0 = len(got)
t0 = pk.tone
key(pk, Qt.Key.Key_T, "t", Qt.KeyboardModifier.ControlModifier)
check("Ctrl+T cycles the skin tone and saves it", pk.tone == (t0 + 1) % 6 and json.load(open(os.path.join(d, "emoji.json")))["tone"] == pk.tone)
pk.tone = 2
hand = next(i for i, (t, n, k) in enumerate(pk.items) if k)
pk.sel = hand; key(pk, Qt.Key.Key_Return)
check("a tone-capable emoji is inserted with the tone", got[-1].endswith("\U0001F3FC") and len(got) == n0 + 1, got[-1].encode("unicode_escape"))
pk.tone = 0
pk.sel = 0
check("Esc closes", (key(pk, Qt.Key.Key_Escape), not pk.isVisible())[1])

# mouse
pk.show()
n0 = len(got)
click(pk, pk._tab_rect(2).center())
check("click on the Symbols tab", pk.tab == 2)
click(pk, pk._cat_rect(3).center())
check("click on a category", pk.cat[2] == 3 and pk.cats()[3][0] == "Math")
click(pk, pk._cell_rect(1).center())
check("click on a cell inserts it", len(got) == n0 + 1 and got[-1] == symbolsdata.SYMBOLS["Math"][1][0], got[-1])
pk.show()
click(pk, QPoint(-30, 40))
check("a click outside closes the picker", not pk.isVisible())
pk.show()
QTest.mouseClick(pk, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, QPoint(pk.width() + 30, 10))
check("a right click outside closes it too", not pk.isVisible())
pk.show()
click(pk, pk._tab_rect(2).center())
check("a click inside does not close it", pk.isVisible())
pk.set_tab(0); pk.set_cat(1)
before = pk.scroll
QTest.mouseMove(pk, pk._view().center())
from PyQt6.QtGui import QWheelEvent
from PyQt6.QtCore import QPointF
ev = QWheelEvent(QPointF(100, 300), QPointF(100, 300), QPoint(0, 0), QPoint(0, -120), Qt.MouseButton.NoButton,
                 Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
QApplication.sendEvent(pk, ev)
check("wheel scrolls the grid", pk.scroll > before, pk.scroll)
for _ in range(40):
    QApplication.sendEvent(pk, ev)
check("scroll stops at the end", pk.scroll == pk._max_scroll())
pk.set_cat(9)
check("Flags category lists countries", len(pk.items) > 200 and any("ukraine" in n for _, n, _ in pk.items))
typed(pk, "ukraine")
check("search finds the Ukrainian flag", [t for t, n, _ in pk.items][:1] == ["🇺🇦"], [t for t, n, _ in pk.items][:3])
pk.close()

# recents ordering, cap, damaged file
pk3, d3 = new_picker("b")
for i in range(40):
    pk3.remember(chr(0x2600 + i))
pk3.remember(chr(0x2600))
check("recents: newest first, no duplicates, capped", pk3.recent[0] == chr(0x2600) and len(pk3.recent) == ep.RECENT_MAX
      and len(set(pk3.recent)) == len(pk3.recent))
open(os.path.join(d3, "emoji.json"), "w").write("{nonsense")
pk4 = ep.EmojiPicker(d3)
check("a damaged emoji.json is ignored", pk4.recent == [] and pk4.tone == 0)
open(os.path.join(d3, "emoji.json"), "w").write(json.dumps({"recent": [1, "ab", "x" * 99], "tone": 77}))
pk4 = ep.EmojiPicker(d3)
check("hostile emoji.json values are dropped", pk4.recent == ["ab"] and pk4.tone == 0, (pk4.recent, pk4.tone))

# ------------------------------------------------------------------ look sheet
shots = os.environ.get("SHOTS")
if shots:
    os.makedirs(shots, exist_ok=True)
    pk5, _ = new_picker("c")
    for text in ("😀", "🇺🇦", "👋", "€"):
        pk5.remember(text)
    pk5.show()
    for mode in ("dark", "light"):
        P.restyle(P.table(mode), mode)
        pk5.tab = 0; pk5.filter = ""; pk5.cat[0] = 2; pk5.tone = 2; pk5.sel = 3; pk5._rebuild()
        pk5.grab().save(os.path.join(shots, f"emoji-{mode}-emoji.png"))
        pk5.cat[0] = 0; pk5._rebuild(); pk5.grab().save(os.path.join(shots, f"emoji-{mode}-recent.png"))
        pk5.filter = "cat"; pk5._rebuild(); pk5.grab().save(os.path.join(shots, f"emoji-{mode}-search.png"))
        pk5.filter = ""; pk5.tab = 1; pk5._rebuild(); pk5.grab().save(os.path.join(shots, f"emoji-{mode}-kaomoji.png"))
        pk5.tab = 2; pk5.cat[2] = 2; pk5._rebuild(); pk5.grab().save(os.path.join(shots, f"emoji-{mode}-symbols.png"))
    P.restyle(P.table("dark"), "dark")
    pk5.close()

shutil.rmtree(TMP, ignore_errors=True)
print(f"{sum(results)}/{len(results)}")
import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
testing.qt_exit(0 if all(results) else 1)
